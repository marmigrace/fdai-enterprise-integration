import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fdai_integration.processor import Processor, RetryPolicy, TransientError, UnknownEventError
from fdai_integration.store import Store
from tests.conftest import FIXTURES, make_event, raw

Build = Callable[..., Processor]


def test_same_event_twice_has_one_effect(store: Store, build: Build) -> None:
    p = build(store)
    first = p.process(raw(make_event()))
    second = p.process(raw(make_event()))
    assert first.outcome == "applied"
    assert (second.outcome, second.original_outcome) == ("duplicate", "applied")
    assert store.destination_records()["doc-1"]["writes"] == 1
    assert store.audit_steps("evt-1") == ["applied", "duplicate"]


def test_newer_version_applies_and_older_or_equal_is_stale(store: Store, build: Build) -> None:
    p = build(store)
    assert p.process(raw(make_event("e3", version="3"))).outcome == "applied"
    assert p.process(raw(make_event("e2", version="2"))).outcome == "stale"
    assert p.process(raw(make_event("e3b", version="3"))).outcome == "stale"
    assert p.process(raw(make_event("e10", version="10"))).outcome == "applied"  # numeric order
    record = store.destination_records()["doc-1"]
    assert (record["document_version"], record["event_id"], record["writes"]) == (10, "e10", 2)


def test_versions_are_tracked_per_document(store: Store, build: Build) -> None:
    p = build(store)
    p.process(raw(make_event("a", doc="A", version="5")))
    assert p.process(raw(make_event("b", doc="B", version="1"))).outcome == "applied"


def test_retry_is_bounded_with_capped_backoff(
    store: Store, build: Build, sleeps: list[float]
) -> None:
    calls: list[str] = []

    def always_fail(event: dict[str, Any]) -> None:
        calls.append(event["id"])
        raise TransientError("destination down")

    p = build(store, always_fail, max_attempts=4, base_delay=1.0, max_delay=2.0)
    result = p.process(raw(make_event()))
    assert (result.outcome, result.attempts) == ("dead_lettered", 4)
    assert len(calls) == 4
    assert len(sleeps) == 3  # no sleep after the last attempt
    assert all(0 <= s <= c for s, c in zip(sleeps, [1.0, 2.0, 2.0], strict=True))
    assert store.destination_records() == {}
    assert store.open_dead_letters()[0]["reason"] == "retries_exhausted"


def test_retry_recovers_after_transient_failure(store: Store, build: Build) -> None:
    failures = iter([True, True, False])

    def flaky(_event: dict[str, Any]) -> None:
        if next(failures):
            raise TransientError("blip")

    result = build(store, flaky).process(raw(make_event()))
    assert (result.outcome, result.attempts) == ("applied", 3)
    assert store.destination_records()["doc-1"]["writes"] == 1
    assert store.open_dead_letters() == []


def test_backoff_is_deterministic_for_a_seed(store: Store) -> None:
    def run() -> list[float]:
        got: list[float] = []
        p = Processor(
            Store(),
            lambda _e: (_ for _ in ()).throw(TransientError("x")),
            RetryPolicy(max_attempts=3),
            got.append,
        )
        p.process(raw(make_event()))
        return got

    assert run() == run()


def test_invalid_max_attempts_rejected(store: Store) -> None:
    with pytest.raises(ValueError):
        Processor(store, retry=RetryPolicy(max_attempts=0))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e.pop("id"),
        lambda e: e.update(id=""),
        lambda e: e.update(id=7),
        lambda e: e.update(specversion="0.3"),
        lambda e: e.pop("data"),
        lambda e: e.update(data=[]),
        lambda e: e["data"].pop("document_version"),
        lambda e: e["data"].update(document_version=2),
        lambda e: e["data"].update(document_version="v2"),
        lambda e: e["data"].update(document_version="-1"),
        lambda e: e["data"].update(document_version="²"),
        lambda e: e.update(time="yesterday"),
        lambda e: e.update(type=""),
    ],
)
def test_schema_validation_fails_closed(store: Store, build: Build, mutate: Any) -> None:
    event = make_event()
    mutate(event)
    result = build(store).process(raw(event))
    assert result.outcome == "dead_lettered"
    assert store.destination_records() == {}
    assert len(store.open_dead_letters()) == 1


@pytest.mark.parametrize("text", ["", "not json", "[]", "null", "42", '"str"', "{"])
def test_non_event_input_is_dead_lettered(store: Store, build: Build, text: str) -> None:
    assert build(store).process(text).outcome == "dead_lettered"
    assert store.destination_records() == {}


def test_unknown_schema_keyword_fails_closed(tmp_path: Path) -> None:
    from fdai_integration.schema import SchemaError, validate

    with pytest.raises(SchemaError):
        validate({}, {"type": "object", "pattern": "x"})
    with pytest.raises(SchemaError):
        validate({}, {"type": "array"})


def test_special_characters_are_data_not_code(store: Store, build: Build) -> None:
    event = make_event("e'; DROP TABLE inbox;--", doc="doc-\u00e9\U0001f600")
    assert build(store).process(raw(event)).outcome == "applied"
    assert "doc-\u00e9\U0001f600" in store.destination_records()


def test_poison_events_never_block_the_queue(store: Store, build: Build) -> None:
    p = build(store)
    for text in [
        "{",
        raw(make_event("bad", version="x")),
        raw(make_event("ok-1")),
        raw(make_event("ok-2", doc="doc-2")),
    ]:
        p.submit(text)
    outcomes = [r.outcome for r in p.drain()]
    assert outcomes == ["dead_lettered", "dead_lettered", "applied", "applied"]
    assert len(store.open_dead_letters()) == 2


def test_unexpected_crash_in_destination_is_dead_lettered_not_fatal(
    store: Store, build: Build
) -> None:
    def boom(event: dict[str, Any]) -> None:
        if event["id"] == "boom":
            raise RuntimeError("bug")

    p = build(store, boom)
    p.submit(raw(make_event("boom")))
    p.submit(raw(make_event("fine", doc="d2")))
    assert [r.outcome for r in p.drain()] == ["dead_lettered", "applied"]
    assert store.open_dead_letters()[0]["reason"] == "unexpected:RuntimeError"


def test_large_batch_with_duplicates(store: Store, build: Build) -> None:
    p = build(store)
    for i in range(10_000):
        p.submit(raw(make_event(f"e{i % 5000}", doc=f"d{i % 5000}")))
    results = p.drain()
    assert sum(r.outcome == "applied" for r in results) == 5000
    assert sum(r.outcome == "duplicate" for r in results) == 5000


def test_fixture_file_end_to_end(store: Store, build: Build) -> None:
    p = build(store)
    for line in (FIXTURES / "events.jsonl").read_text().splitlines():
        p.submit(line)
    outcomes = [(r.event_id, r.outcome) for r in p.drain()]
    assert outcomes == [
        ("evt-001", "applied"),
        ("evt-001", "duplicate"),
        ("evt-bad", "dead_lettered"),
        ("evt-003", "applied"),
        ("evt-002", "stale"),
    ]
    assert store.destination_records()["doc-A"]["document_version"] == 3


def test_replay_of_applied_event_does_not_double_apply(store: Store, build: Build) -> None:
    p = build(store)
    p.process(raw(make_event()))
    before = store.destination_records()
    again = p.replay("evt-1")
    assert (again.outcome, again.original_outcome) == ("duplicate", "applied")
    assert store.destination_records() == before


def test_replay_of_dead_lettered_event_applies_once_then_is_idempotent(
    store: Store, build: Build
) -> None:
    healthy = {"up": False}

    def deliver(_e: dict[str, Any]) -> None:
        if not healthy["up"]:
            raise TransientError("down")

    p = build(store, deliver, max_attempts=2)
    assert p.process(raw(make_event())).outcome == "dead_lettered"
    assert p.replay("evt-1").outcome == "dead_lettered"  # still down, still no effect
    assert store.destination_records() == {}
    assert len(store.open_dead_letters()) == 1  # superseded, not duplicated
    healthy["up"] = True
    assert p.replay("evt-1").outcome == "applied"
    assert store.open_dead_letters() == []
    snapshot = store.destination_records()
    assert p.replay("evt-1").outcome == "duplicate"
    assert (
        store.destination_records()
        == snapshot
        == {
            "doc-1": {
                "document_id": "doc-1",
                "document_version": 1,
                "event_id": "evt-1",
                "writes": 1,
            }
        }
    )
    assert store.audit_steps("evt-1").count("replay_requested") == 3


def test_replay_of_invalid_event_stays_dead_lettered(store: Store, build: Build) -> None:
    p = build(store)
    p.process(raw(make_event("bad", version="x")))
    assert p.replay("bad").outcome == "dead_lettered"
    assert store.destination_records() == {}


def test_replay_unknown_id(store: Store, build: Build) -> None:
    with pytest.raises(UnknownEventError):
        build(store).replay("nope")


def test_failure_mid_apply_rolls_back_everything(
    store: Store, build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_audit = store.audit

    def fail(event_id: str | None, step: str, detail: str = "") -> None:
        if step == "applied":
            raise RuntimeError("disk")
        real_audit(event_id, step, detail)

    monkeypatch.setattr(store, "audit", fail)
    p = build(store)
    p.submit(raw(make_event()))
    assert p.drain()[0].outcome == "dead_lettered"
    monkeypatch.undo()
    assert store.destination_records() == {}
    assert store.processed_outcome("evt-1", 1) is None  # nothing half-recorded
    assert p.replay("evt-1").outcome == "applied"


def test_restart_keeps_dedup_state(tmp_path: Path, build: Build) -> None:
    db = tmp_path / "state.sqlite3"
    s1 = Store(db)
    build(s1).process(raw(make_event()))
    s1.close()
    s2 = Store(db)
    try:
        result = build(s2).process(raw(make_event()))
        assert (result.outcome, result.original_outcome) == ("duplicate", "applied")
        assert s2.destination_records()["doc-1"]["writes"] == 1
        assert build(s2).replay("evt-1").outcome == "duplicate"
    finally:
        s2.close()


def test_restart_keeps_dead_letters_for_replay(tmp_path: Path, build: Build) -> None:
    db = tmp_path / "state.sqlite3"
    s1 = Store(db)
    build(s1, lambda _e: (_ for _ in ()).throw(TransientError("x")), max_attempts=1).process(
        raw(make_event())
    )
    s1.close()
    s2 = Store(db)
    try:
        assert len(s2.open_dead_letters()) == 1
        assert build(s2).replay("evt-1").outcome == "applied"
    finally:
        s2.close()


def test_state_contains_only_what_was_sent(store: Store, build: Build) -> None:
    build(store).process(raw(make_event()))
    assert json.dumps(store.destination_records()).count("synthetic") == 0
