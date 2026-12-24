import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fdai_integration.processor import Processor, RetryPolicy, TransientError, UnknownEventError
from fdai_integration.store import EventKey, Store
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
    assert store.open_dead_letters()[0]["reason"] == "deliver_error:RuntimeError"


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


# --- corrective cycle 1 ----------------------------------------------------


@pytest.mark.parametrize("version", ["9" * 19, "9" * 5000, "9223372036854775808", "0" * 19])
def test_oversized_version_is_dead_lettered_not_raised(
    store: Store, build: Build, version: str
) -> None:
    result = build(store).process(raw(make_event(version=version)))
    assert (result.outcome, result.event_id) == ("dead_lettered", "evt-1")
    assert store.destination_records() == {}


def test_largest_accepted_version_applies(store: Store, build: Build) -> None:
    assert build(store).process(raw(make_event(version="9" * 18))).outcome == "applied"


@pytest.mark.parametrize("bad_id", ["a\nb", "a\x00b", "tab\there", "x\x7f", "\x1b[31m"])
def test_control_characters_in_event_id_rejected(store: Store, build: Build, bad_id: str) -> None:
    assert build(store).process(raw(make_event(bad_id))).outcome == "dead_lettered"
    assert store.destination_records() == {}


def test_non_transient_destination_error_is_dead_lettered_with_real_id_and_replayable(
    store: Store, build: Build
) -> None:
    broken = {"on": True}

    def deliver(_e: dict[str, Any]) -> None:
        if broken["on"]:
            raise RuntimeError("bug")

    p = build(store, deliver)
    result = p.process(raw(make_event("evt-x")))  # direct call: must not raise
    assert (result.outcome, result.event_id, result.attempts) == ("dead_lettered", "evt-x", 1)
    assert store.open_dead_letters()[0]["reason"] == "deliver_error:RuntimeError"
    broken["on"] = False
    assert p.replay("evt-x").outcome == "applied"
    assert store.open_dead_letters() == []


def test_invalid_event_cannot_pin_payload_for_later_valid_event(store: Store, build: Build) -> None:
    p = build(store)
    p.process(raw(make_event("same", version="oops")))  # invalid first
    assert p.process(raw(make_event("same", version="1"))).outcome == "applied"
    assert len(store.open_dead_letters()) == 1
    # replay uses the dead letter's own payload, and resolves only that row
    assert p.replay("same").outcome == "dead_lettered"
    open_rows = store.open_dead_letters()
    assert len(open_rows) == 1 and open_rows[0]["reason"].startswith("schema:")
    assert store.destination_records()["doc-1"]["writes"] == 1


def test_replay_resolves_only_the_replayed_dead_letter(store: Store, build: Build) -> None:
    p = build(store)
    p.process(raw(make_event("a", version="bad")))
    p.process(raw(make_event("b", version="bad")))
    p.replay("a")
    assert sorted(r["event_id"] for r in store.open_dead_letters()) == ["a", "b"]
    assert len(store.open_dead_letters()) == 2  # a's old row resolved, new row added


def test_same_id_different_payload_is_a_conflict_not_a_duplicate(
    store: Store, build: Build
) -> None:
    p = build(store)
    p.process(raw(make_event("e", doc="doc-1")))
    result = p.process(raw(make_event("e", doc="doc-2")))
    assert result.outcome == "dead_lettered"
    assert store.open_dead_letters()[0]["reason"] == "id_payload_conflict"
    assert list(store.destination_records()) == ["doc-1"]
    assert "dead_lettered" in store.audit_steps("e")
    changed_source = make_event("e", doc="doc-1")
    changed_source["source"] = "/other"
    assert p.process(raw(changed_source)).outcome == "dead_lettered"
    assert p.process(raw(make_event("e", doc="doc-1"))).outcome == "duplicate"


def test_destination_write_enforces_version_itself(store: Store) -> None:
    newer = EventKey("n", 5, "/s", "d", "h1")
    older = EventKey("o", 3, "/s", "d", "h2")
    assert store.apply(newer) == "applied"
    assert store.apply(older) == "stale"  # no pre-check was done: the write guards itself
    assert store.destination_records()["d"]["document_version"] == 5
    assert store.destination_records()["d"]["writes"] == 1
    assert store.processed_outcome("o", 3) == "stale"
    assert store.audit_steps("o") == ["stale"]
    assert store.apply(EventKey("same", 5, "/s", "d", "h3")) == "stale"


def test_newer_version_landing_during_delivery_is_not_overwritten(
    store: Store, build: Build
) -> None:
    def deliver(event: dict[str, Any]) -> None:
        if event["id"] == "old":
            store.apply(EventKey("new", 9, "/synthetic/source", "doc-1", "h"))

    result = build(store, deliver).process(raw(make_event("old", version="2")))
    assert result.outcome == "stale"
    assert store.destination_records()["doc-1"]["document_version"] == 9


def test_apply_rollback_leaves_no_partial_state(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_audit = store.audit

    def fail(event_id: str | None, step: str, detail: str = "") -> None:
        raise RuntimeError("disk")

    monkeypatch.setattr(store, "audit", fail)
    with pytest.raises(RuntimeError):
        store.apply(EventKey("e", 1, "/s", "d", "h"))
    monkeypatch.setattr(store, "audit", real_audit)
    assert store.destination_records() == {}  # fails if ROLLBACK is replaced by COMMIT
    assert store.processed_outcome("e", 1) is None


@pytest.mark.parametrize(
    "stamp",
    [
        "2026-12-25",
        "20261225",
        "2026-12-25T09:00:00",
        "2026-12-25 09:00:00Z",
        "2026-12-25T09:00Z",
        "2026-13-40T00:00:00Z",
    ],
)
def test_date_time_requires_timezone(store: Store, build: Build, stamp: str) -> None:
    event = make_event()
    event["time"] = stamp
    assert build(store).process(raw(event)).outcome == "dead_lettered"


@pytest.mark.parametrize("stamp", ["2026-12-25T09:00:00Z", "2026-12-25T09:00:00.123+01:00"])
def test_date_time_with_timezone_accepted(store: Store, build: Build, stamp: str) -> None:
    event = make_event()
    event["time"] = stamp
    assert build(store).process(raw(event)).outcome == "applied"


def test_unsupported_format_fails_closed() -> None:
    from fdai_integration.schema import SchemaError, validate

    with pytest.raises(SchemaError):
        validate("x", {"type": "string", "format": "email"})


def test_oversized_message_rejected_before_parsing(store: Store, build: Build) -> None:
    event = make_event()
    event["data"]["padding"] = "x" * (1024 * 1024)
    result = build(store).process(raw(event))
    assert result.outcome == "dead_lettered"
    assert len(store.open_dead_letters()) == 1
    assert store.destination_records() == {}


def test_deeply_nested_input_is_dead_lettered_with_event_id(store: Store, build: Build) -> None:
    text = '{"id":"deep-1","x":' + "[" * 100_000 + "]" * 100_000 + "}"
    result = build(store).process(text)
    assert (result.outcome, result.event_id) == ("dead_lettered", "deep-1")
    assert build(store).replay("deep-1").outcome == "dead_lettered"


def test_cli_prints_json_lines_and_escapes_ids(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from fdai_integration.__main__ import main

    events = tmp_path / "e.jsonl"
    events.write_text(raw(make_event("ev\u2028il\ttab")) + "\n" + raw(make_event("ok")) + "\n")
    assert main(["--db", str(tmp_path / "s.db"), "submit", str(events)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(line)["outcome"] for line in lines] == ["dead_lettered", "applied"]
    assert len(lines) == 2  # the id could not inject extra lines
    assert main(["--db", str(tmp_path / "s.db"), "replay", "missing"]) == 2
    assert json.loads(capsys.readouterr().err)["error"] == "unknown_event_id"


# --- corrective cycle 2 ----------------------------------------------------


@pytest.mark.parametrize("field", ["id", "document_id", "source"])
def test_lone_surrogate_is_dead_lettered_before_delivery(
    store: Store, build: Build, field: str
) -> None:
    delivered: list[str] = []
    event = make_event()
    text = raw(event).replace(
        {"id": '"evt-1"', "document_id": '"doc-1"', "source": '"/synthetic/source"'}[field],
        '"bad\\ud800"',
    )
    assert "\\ud800" in text
    result = build(store, lambda e: delivered.append(e["id"])).process(text)
    assert result.outcome == "dead_lettered"
    assert delivered == []  # rejected before deliver ran
    assert store.destination_records() == {}


def test_unexpected_store_error_is_dead_lettered_with_event_id(
    store: Store, build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "destination_version", boom)
    result = build(store).process(raw(make_event("evt-s")))
    assert (result.outcome, result.event_id) == ("dead_lettered", "evt-s")
    assert store.open_dead_letters()[0]["reason"] == "store_error:OSError"
    monkeypatch.undo()
    assert build(store).replay("evt-s").outcome == "applied"


def test_event_id_length_is_capped(store: Store, build: Build) -> None:
    p = build(store)
    assert p.process(raw(make_event("x" * 256))).outcome == "applied"
    assert p.process(raw(make_event("x" * 257))).outcome == "dead_lettered"


def test_cli_does_not_split_lines_on_unicode_separators(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from fdai_integration.__main__ import main

    event = make_event("sep")
    event["data"]["note"] = "a\u2028b\u0085c\x0bd\x0ce\x1cf"
    events = tmp_path / "e.jsonl"
    events.write_text(json.dumps(event, ensure_ascii=False).replace("\\u2028", "\u2028") + "\n")
    assert "\u2028" in events.read_text()
    assert main(["--db", str(tmp_path / "s.db"), "submit", str(events)]) == 0
    assert [json.loads(x)["outcome"] for x in capsys.readouterr().out.splitlines()] == ["applied"]
