"""Low-confidence events wait for a person before delivery (issue 29)."""

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fdai_integration.__main__ import main
from fdai_integration.extraction import Extraction, stub_extract
from fdai_integration.processor import (
    Processor,
    RetryPolicy,
    TransientError,
    UnknownReviewError,
)
from fdai_integration.store import Store
from tests.conftest import FIXTURES, make_event, raw

CLEAR = "Title: Supply\nParty: Example\nEffective: 2026-07-01"
UNSURE = "Title: Supply"


def event(text: Any = UNSURE, event_id: str = "evt-1", version: str = "1") -> dict[str, Any]:
    e = make_event(event_id, version=version)
    e["data"]["text"] = text
    return e


class Destination:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.up = True

    def __call__(self, e: dict[str, Any]) -> None:
        self.calls.append(e["id"])
        if not self.up:
            raise TransientError("down")


@pytest.fixture
def dest() -> Destination:
    return Destination()


def processor(store: Store, dest: Destination, **kw: Any) -> Processor:
    return Processor(store, dest, RetryPolicy(max_attempts=2), lambda _s: None, **kw)


def scored(value: Any) -> Callable[[dict[str, Any]], Extraction]:
    return lambda _e: Extraction({}, value)


def only_review(store: Store) -> int:
    (row,) = store.open_reviews()
    return int(row["review_id"])


# extraction ---------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "confidence"),
    [(CLEAR, 1.0), (UNSURE, 1 / 3), ("nothing here", 0.0), ("", 0.0), (5, 0.0), ("Title:   ", 0.0)],
)
def test_stub_scores_the_share_of_fields_it_finds(text: Any, confidence: float) -> None:
    first, second = stub_extract(event(text)), stub_extract(event(text))
    assert first == second
    assert first.confidence == pytest.approx(confidence)


def test_event_without_text_has_nothing_to_extract_and_is_delivered(
    store: Store, dest: Destination
) -> None:
    assert processor(store, dest).process(raw(make_event())).outcome == "applied"


# hold ---------------------------------------------------------------------
def test_low_confidence_is_held_and_never_reaches_the_destination(
    store: Store, dest: Destination
) -> None:
    p = processor(store, dest)
    assert p.process(raw(event())).outcome == "held"
    assert p.process(raw(event())).outcome == "held"  # redelivery does not add a second review
    assert p.replay("evt-1").outcome == "held"
    assert dest.calls == [] and store.destination_records() == {}
    (row,) = store.open_reviews()
    assert (row["event_id"], row["fields"]) == ("evt-1", {"title": "Supply"})
    assert row["confidence"] == pytest.approx(1 / 3)


@pytest.mark.parametrize(("score", "outcome"), [(0.79, "held"), (0.8, "applied"), (1, "applied")])
def test_threshold_is_inclusive(
    store: Store, dest: Destination, score: float, outcome: str
) -> None:
    assert processor(store, dest, extract=scored(score)).process(raw(event())).outcome == outcome


@pytest.mark.parametrize("score", [None, "0.9", True, math.nan, math.inf, -0.1, 1.1])
def test_missing_or_invalid_score_is_held(store: Store, dest: Destination, score: Any) -> None:
    assert processor(store, dest, extract=scored(score)).process(raw(event())).outcome == "held"
    assert dest.calls == []
    assert store.open_reviews()[0]["confidence"] is None


def test_failing_extractor_is_dead_lettered_not_delivered(store: Store, dest: Destination) -> None:
    def boom(_e: dict[str, Any]) -> Extraction:
        raise RuntimeError("SECRET")

    assert processor(store, dest, extract=boom).process(raw(event())).outcome == "dead_lettered"
    assert dest.calls == []
    assert store.open_dead_letters()[0]["reason"] == "extract_error:RuntimeError"


@pytest.mark.parametrize("bad", [-0.1, 1.1, math.nan])
def test_threshold_outside_zero_to_one_is_rejected(
    store: Store, dest: Destination, bad: float
) -> None:
    with pytest.raises(ValueError):
        processor(store, dest, review_threshold=bad)


def test_held_id_and_version_with_other_content_is_a_conflict(
    store: Store, dest: Destination
) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    assert p.process(raw(event(CLEAR))).outcome == "dead_lettered"
    assert store.open_dead_letters()[0]["reason"] == "id_payload_conflict"
    assert dest.calls == []


# decide -------------------------------------------------------------------
def test_approval_delivers_once(store: Store, dest: Destination) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    review = only_review(store)
    assert p.approve(review, "Sam").outcome == "applied"
    again = p.approve(review, "Alex")
    assert (again.outcome, again.original_outcome) == ("already_decided", "applied")
    assert p.replay("evt-1").outcome == "duplicate"
    assert dest.calls == ["evt-1"]
    assert store.destination_records()["doc-1"]["writes"] == 1
    assert store.open_reviews() == []


def test_rejection_is_final_including_on_replay(store: Store, dest: Destination) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    review = only_review(store)
    assert p.reject(review, "Sam").outcome == "rejected"
    for r in (p.replay("evt-1"), p.process(raw(event()))):
        assert (r.outcome, r.original_outcome) == ("duplicate", "rejected")
    for decide in (p.approve, p.reject):
        assert decide(review, "Alex").original_outcome == "rejected"
    assert dest.calls == [] and store.destination_records() == {}


def test_approving_an_older_version_than_delivered_is_stale(
    store: Store, dest: Destination
) -> None:
    p = processor(store, dest)
    p.process(raw(event(event_id="old", version="1")))
    p.process(raw(event(CLEAR, event_id="new", version="2")))
    review = only_review(store)
    assert p.approve(review, "Sam").outcome == "stale"
    assert p.approve(review, "Sam").original_outcome == "stale"
    assert dest.calls == ["new"]
    assert store.open_reviews() == []


def test_same_event_id_held_at_two_versions_is_decided_separately(
    store: Store, dest: Destination
) -> None:
    p = processor(store, dest)
    p.process(raw(event(version="1")))
    p.process(raw(event(version="2")))
    first, second = (int(r["review_id"]) for r in store.open_reviews())
    assert p.reject(first, "Sam").outcome == "rejected"
    assert p.approve(second, "Sam").outcome == "applied"
    assert store.destination_records()["doc-1"]["document_version"] == 2


def test_approved_event_that_fails_delivery_is_replayed_without_a_new_review(
    store: Store, dest: Destination
) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    review = only_review(store)
    dest.up = False
    assert p.approve(review, "Sam").outcome == "dead_lettered"
    assert p.approve(review, "Sam").outcome == "dead_lettered"
    assert len(store.open_dead_letters()) == 1  # superseded, not duplicated
    assert p.reject(review, "Alex").original_outcome == "approved"
    dest.up = True
    assert p.replay("evt-1").outcome == "applied"
    assert store.open_dead_letters() == []


def test_approval_can_be_resumed_after_a_crash_before_delivery(tmp_path: Path) -> None:
    db = tmp_path / "s.db"

    class Crash(BaseException):
        pass

    def crash(_e: dict[str, Any]) -> None:
        raise Crash

    s1 = Store(db)
    p = Processor(s1, crash)
    p.process(raw(event()))
    review = only_review(s1)
    with pytest.raises(Crash):
        p.approve(review, "Sam")
    s1.close()
    s2 = Store(db)
    try:
        assert Processor(s2).approve(review, "Sam").outcome == "applied"
        assert s2.audit_steps("evt-1") == ["held", "approved", "applied"]
    finally:
        s2.close()


def test_held_event_survives_a_restart(tmp_path: Path, dest: Destination) -> None:
    db = tmp_path / "s.db"
    s1 = Store(db)
    processor(s1, dest).process(raw(event()))
    s1.close()
    s2 = Store(db)
    try:
        assert processor(s2, dest).approve(only_review(s2), "Sam").outcome == "applied"
    finally:
        s2.close()


def test_failed_rejection_leaves_the_event_held(
    store: Store, dest: Destination, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    review = only_review(store)

    def fail(*_a: Any) -> None:
        raise RuntimeError("disk")

    monkeypatch.setattr(store, "audit", fail)
    with pytest.raises(RuntimeError):
        p.reject(review, "Sam")
    monkeypatch.undo()
    assert only_review(store) == review
    assert store.processed_outcome("evt-1", 1) is None


def test_audit_shows_hold_decision_reviewer_and_result(store: Store, dest: Destination) -> None:
    p = processor(store, dest)
    p.process(raw(event(event_id="a")))
    p.approve(only_review(store), "Sam Reviewer")
    p.process(raw(event(event_id="b", version="2")))
    p.reject(only_review(store), "Alex")
    assert store.audit_steps("a") == ["held", "approved", "applied"]
    assert store.audit_steps("b") == ["held", "rejected"]
    details = [str(r["detail"]) for r in store._db.execute("SELECT detail FROM audit")]
    assert "confidence=0.333333 threshold=0.8" in details
    assert "reviewer=Sam Reviewer" in details and "reviewer=Alex" in details
    assert "Supply" not in " ".join(details)  # no document content


@pytest.mark.parametrize("name", ["", "   ", "a\nb", "x" * 101, "\ud800"])
def test_unusable_reviewer_name_decides_nothing(store: Store, dest: Destination, name: str) -> None:
    p = processor(store, dest)
    p.process(raw(event()))
    review = only_review(store)
    for decide in (p.approve, p.reject):
        with pytest.raises(ValueError):
            decide(review, name)
    assert only_review(store) == review and dest.calls == []


def test_unknown_review(store: Store, dest: Destination) -> None:
    p = processor(store, dest)
    for decide in (p.approve, p.reject):
        with pytest.raises(UnknownReviewError):
            decide(99, "Sam")


# command line -------------------------------------------------------------
def test_cli_lists_approves_and_rejects(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = ["--db", str(tmp_path / "s.db")]

    def run(*args: str) -> tuple[int, str]:
        code = main([*db, *args])
        out = capsys.readouterr()
        return code, out.out + out.err

    code, out = run("submit", str(FIXTURES / "review-events.jsonl"))
    outcomes = [json.loads(line)["outcome"] for line in out.splitlines()]
    assert (code, outcomes) == (0, ["applied", "held"])
    (row,) = json.loads(run("reviews")[1])
    assert row["event_id"] == "evt-unsure"
    review = str(row["review_id"])
    assert run("approve", review, "--reviewer", " ")[0] == 2
    assert run("approve", "99", "--reviewer", "Sam")[0] == 2
    assert json.loads(run("approve", review, "--reviewer", "Sam")[1])["outcome"] == "applied"
    assert json.loads(run("reject", review, "--reviewer", "Sam")[1])["original_outcome"] == (
        "applied"
    )
    assert json.loads(run("reviews")[1]) == []


def test_cli_threshold_is_configurable_and_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    events = str(FIXTURES / "review-events.jsonl")
    db = ["--db", str(tmp_path / "s.db")]
    assert main([*db, "--review-threshold", "0.3", "submit", events]) == 0
    assert "held" not in capsys.readouterr().out
    with pytest.raises(SystemExit) as err:
        main([*db, "--review-threshold", "2", "submit", events])
    assert err.value.code == 2
