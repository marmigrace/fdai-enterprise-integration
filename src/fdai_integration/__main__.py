"""Local command line: submit JSON-lines events, list dead letters, replay by event ID."""

import argparse
import json
import sys
from pathlib import Path

from fdai_integration.processor import Processor, UnknownEventError
from fdai_integration.store import Store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fdai_integration")
    parser.add_argument("--db", default="local-state.sqlite3", help="SQLite state file")
    sub = parser.add_subparsers(dest="command", required=True)
    submit = sub.add_parser("submit", help="queue and process a JSON-lines file")
    submit.add_argument("file", type=Path)
    sub.add_parser("dead-letters", help="list open dead letters")
    sub.add_parser("destination", help="show simulated destination records")
    replay = sub.add_parser("replay", help="replay one stored event by ID")
    replay.add_argument("event_id")
    args = parser.parse_args(argv)

    store = Store(args.db)
    processor = Processor(store)
    try:
        if args.command == "submit":
            for line in args.file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    processor.submit(line)
            for result in processor.drain():
                print(json.dumps({"event_id": result.event_id, "outcome": result.outcome}))
        elif args.command == "dead-letters":
            print(json.dumps(store.open_dead_letters(), indent=2))
        elif args.command == "destination":
            print(json.dumps(store.destination_records(), indent=2))
        else:
            try:
                result = processor.replay(args.event_id)
            except UnknownEventError:
                print(
                    json.dumps({"error": "unknown_event_id", "event_id": args.event_id}),
                    file=sys.stderr,
                )
                return 2
            print(
                json.dumps(
                    {
                        "event_id": result.event_id,
                        "outcome": result.outcome,
                        "original_outcome": result.original_outcome,
                    }
                )
            )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
