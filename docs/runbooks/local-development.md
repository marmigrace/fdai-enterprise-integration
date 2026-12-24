# Local development runbook

Use only synthetic events. Nothing here touches a network, a cloud service or a real endpoint. Delivery is at-least-once: the destination effect is idempotent, which is not exactly-once delivery.

## Setup

```sh
uv sync          # Python 3.12, pinned by uv.lock; dev tools: pytest, ruff, mypy
python3 scripts/check.py
```

`scripts/check.py` runs the Markdown link check, ruff, mypy and pytest. The slice has no runtime dependencies. `make up` and `make down` (PostgreSQL) are not used by this slice.

## Run and replay (FDAI-06)

State lives in one SQLite file (inbox, dedup marks, simulated destination, dead letters, audit). Run from the repository root:

```sh
export PYTHONPATH=src
DB=local-state.sqlite3
uv run python -m fdai_integration --db $DB submit tests/fixtures/events.jsonl
uv run python -m fdai_integration --db $DB dead-letters
uv run python -m fdai_integration --db $DB destination
uv run python -m fdai_integration --db $DB replay evt-001   # already applied: reports duplicate, no new effect
uv run python -m fdai_integration --db $DB replay evt-bad   # still invalid: stays dead-lettered
```

Expected from the sample file: `evt-001` applied then duplicate, `evt-bad` dead-lettered (missing `document_version`), `evt-003` applied, `evt-002` stale (version 2 arrives after 3). Run `submit` again after a restart and every event reports duplicate or stale.

Replay re-runs the stored original message by event ID through the same path as first delivery, so an applied event is never applied twice. A dead letter caused by a transient failure succeeds on replay once the destination recovers. Replay of an invalid event fails again; fixing and resubmitting a corrected message is not built. Events with no usable ID (for example malformed JSON) are dead-lettered but cannot be replayed by ID.

## Rules the code enforces

- Schema: events are validated against `contracts/cloudevent.schema.json` (read only). Anything invalid, or any schema keyword the validator does not support, is rejected, never accepted.
- Dedup: key is event ID plus document version. A repeat has no effect and is audited as `duplicate`.
- Ordering: `document_version` must be a non-negative integer string and is compared numerically per document. A version equal to or lower than the stored one is `stale` and skipped. Events for one document must still arrive in some order, so a lost newer version is not detected.
- Retry: transient destination errors retry up to 4 attempts with exponential backoff, full jitter and a 2 s cap, then dead-letter. Other errors dead-letter at once. The queue keeps draining.
- Atomicity: destination write, dedup mark and audit row commit in one SQLite transaction.

## Cleanup

```sh
rm -f local-state.sqlite3 local-state.sqlite3-*
```

## Tests

`make test` or `uv run pytest`. Tests use a fixed random seed, an in-memory or temporary SQLite database and an injected sleep, so no test waits or depends on the clock.
