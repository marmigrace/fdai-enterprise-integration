"""Local command line: submit JSON-lines events, review held ones, list dead letters, replay."""

import argparse
import json
import sys
from pathlib import Path

from fdai_integration.processor import (
    SAMPLE_REVIEW_THRESHOLD,
    InvalidReviewerError,
    Processor,
    Result,
    UnknownEventError,
    UnknownReviewError,
)
from fdai_integration.store import Store


def _threshold(text: str) -> float:
    value = float(text)
    if not 0 <= value <= 1:
        raise ValueError(text)
    return value


def _print_result(result: Result) -> None:
    print(
        json.dumps(
            {
                "event_id": result.event_id,
                "outcome": result.outcome,
                "original_outcome": result.original_outcome,
            }
        )
    )


def _error(**fields: object) -> int:
    print(json.dumps(fields), file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fdai_integration")
    parser.add_argument("--db", default="local-state.sqlite3", help="SQLite state file")
    parser.add_argument(
        "--review-threshold",
        type=_threshold,
        default=SAMPLE_REVIEW_THRESHOLD,
        help="hold events scored below this, from 0 to 1 (default: %(default)s, a sample value)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    submit = sub.add_parser("submit", help="queue and process a JSON-lines file")
    submit.add_argument("file", type=Path)
    sub.add_parser("dead-letters", help="list open dead letters")
    sub.add_parser("destination", help="show simulated destination records")
    replay = sub.add_parser("replay", help="replay one stored event by ID")
    replay.add_argument("event_id")
    sub.add_parser("reviews", help="list events held for review")
    for name in ("approve", "reject"):
        decide = sub.add_parser(name, help=f"{name} one held event")
        decide.add_argument("review_id", type=int)
        decide.add_argument("--reviewer", required=True, help="recorded, not authenticated")
    args = parser.parse_args(argv)

    store = Store(args.db)
    processor = Processor(store, review_threshold=args.review_threshold)
    try:
        if args.command == "submit":
            for line in args.file.read_text(encoding="utf-8").split("\n"):
                if line.strip():
                    processor.submit(line)
            for result in processor.drain():
                print(json.dumps({"event_id": result.event_id, "outcome": result.outcome}))
        elif args.command == "dead-letters":
            print(json.dumps(store.open_dead_letters(), indent=2))
        elif args.command == "destination":
            print(json.dumps(store.destination_records(), indent=2))
        elif args.command == "reviews":
            print(json.dumps(store.open_reviews(), indent=2))
        elif args.command in ("approve", "reject"):
            action = processor.approve if args.command == "approve" else processor.reject
            try:
                _print_result(action(args.review_id, args.reviewer))
            except UnknownReviewError:
                return _error(error="unknown_review_id", review_id=args.review_id)
            except InvalidReviewerError as exc:
                return _error(error="invalid_reviewer", detail=str(exc))
        else:
            try:
                _print_result(processor.replay(args.event_id))
            except UnknownEventError:
                return _error(error="unknown_event_id", event_id=args.event_id)
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
