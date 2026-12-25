# Local development runbook

Use only synthetic events. Nothing here touches a network, a cloud service or a real endpoint. Delivery is at-least-once: the destination effect is idempotent, which is not exactly-once delivery.

## Setup

```sh
uv sync          # Python 3.12, pinned by uv.lock; dev tools: pytest, ruff, mypy
python3 scripts/check.py
```

`scripts/check.py` runs the Markdown link check, ruff, mypy and pytest. The slice has no runtime dependencies. `make up` and `make down` (PostgreSQL) are not used by this slice.

## Run and replay (FDAI-06)

State lives in one SQLite file (inbox, dedup marks, simulated destination, reviews, dead letters, audit). Run from the repository root:

```sh
export PYTHONPATH=src
DB=local-state.sqlite3
uv run python -m fdai_integration --db $DB submit tests/fixtures/events.jsonl
uv run python -m fdai_integration --db $DB dead-letters
uv run python -m fdai_integration --db $DB destination
uv run python -m fdai_integration --db $DB replay evt-001   # already applied: reports duplicate, no new effect
uv run python -m fdai_integration --db $DB replay evt-bad   # still invalid: stays dead-lettered
```

Output is one JSON object per line. Expected from the sample file: `evt-001` applied then duplicate, `evt-bad` dead-lettered (missing `document_version`), `evt-003` applied, `evt-002` stale (version 2 arrives after 3). Run `submit` again after a restart and every event reports duplicate or stale.

Replay re-runs a stored message by event ID through the same path as first delivery, so an applied event is never applied twice. If the ID has an open dead letter, replay uses that dead letter's own payload and resolves only that row; otherwise it uses the first valid copy stored for the ID. A dead letter caused by a transient failure succeeds on replay once the destination recovers. Replay of an invalid event fails again; fixing and resubmitting a corrected message is not built. Events with no usable ID (for example malformed JSON) are dead-lettered but cannot be replayed by ID.

## Review a low-confidence event

An event can carry synthetic document text in `data.text`. A local stub reads the `Title:`, `Party:` and `Effective:` lines from it. Its confidence score is the share of those three fields it finds. No model is called. An event that scores below the threshold is held and is not delivered until someone approves it.

```sh
uv run python -m fdai_integration --db $DB submit tests/fixtures/review-events.jsonl
uv run python -m fdai_integration --db $DB reviews
uv run python -m fdai_integration --db $DB approve 1 --reviewer "Sample Reviewer"
uv run python -m fdai_integration --db $DB reject 1 --reviewer "Sample Reviewer"   # already decided: no effect
```

Expected from a new state file: `evt-clear` applied and `evt-unsure` held as review 1. The approval reports applied, and the rejection reports `already_decided`.

- The default threshold is 0.80. It is a sample value, not advice. To change it, put `--review-threshold` before the command, with a value from 0 to 1. A score equal to the threshold is delivered.
- A score that is missing, not a number or outside 0 to 1 is held. If the extractor itself fails, the event is dead-lettered.
- An event with no `data.text` has nothing to extract, so it is delivered without a review.
- An approval is final and is stored before delivery. If delivery then fails, approve again or replay the event. It does not need a second review.
- A rejection is final. Sending or replaying the event again reports a duplicate with the original outcome `rejected`.
- If a newer version was delivered while the event was held, approving it reports `stale` and delivers nothing.
- The audit trail records the hold with its score and threshold, the decision with the reviewer's name, and the result. The name is whatever was typed. It is not checked, so it does not prove who made the decision.

## Rules the code enforces

- Schema: `date-time` needs a timezone (RFC 3339) and only the `date-time` and `uri-reference` formats are supported. Events are validated against `contracts/cloudevent.schema.json` (read only). Anything invalid, or any schema keyword the validator does not support, is rejected, never accepted.
- Dedup: key is event ID plus document version. A repeat with the same source, document and payload hash has no effect and is audited as `duplicate`. The same key with a different source, document or payload is dead-lettered as `id_payload_conflict`, never reported as a duplicate.
- Ordering: `document_version` must be a non-negative integer string of at most 18 digits and is compared numerically per document. The contract types it as a free string. The owner confirmed numeric ordering on 2026-12-26 (version 10 is newer than 9). A version equal to or lower than the stored one is `stale` and skipped, and the destination write itself refuses to move a document backwards. Events for one document must still arrive in some order, so a lost newer version is not detected.
- Retry: transient destination errors retry up to 4 attempts with exponential backoff, full jitter and a 2 s cap, then dead-letter. Any other error from the destination dead-letters at once with the real event ID, so it can be replayed. Messages over 1 MiB, nesting too deep to parse, and event IDs with control characters or over 256 characters, and any text that is not valid Unicode (lone surrogates) are dead-lettered too. An unexpected state-store error dead-letters the event with its real ID. The `submit` file is split on newline only, so U+2028 and similar inside a JSON string are safe. The queue keeps draining.
- Atomicity: destination write, dedup mark and audit row commit in one SQLite transaction.

## Not proven and known limits

- A crash between the destination call and the SQLite commit means the event is delivered again on restart or replay. This is at-least-once delivery. The destination effect is idempotent, but the call itself can repeat.
- No multi-process or multi-thread concurrency. One process owns the SQLite file.
- `reviews`, `dead_letters`, `audit` and `inbox` grow without limit: no retention, no cap. Delete the SQLite file to reset.
- The same event ID reused at a different document version is treated as a new event. The owner confirmed this rule on 2026-12-26. It is looser than CloudEvents, where `id` plus `source` is unique.
- The contract does not define numeric version ordering. The owner confirmed it for this slice on 2026-12-26.
- A lost newer version is not detected, corrected-message replay is not built, and events with no usable ID cannot be replayed by ID.

## Data kept

`dead_letters.raw` stores the full original event text (synthetic only here), except that a message over 1 MiB keeps only its first 1,024 characters. `reviews` stores the full event text and the extracted fields, and keeps them after the decision. The audit trail stores reviewer names but no document text. Dead-letter reasons hold the validation message, not event content. Delete the SQLite file to remove everything.

## Cleanup

```sh
rm -f local-state.sqlite3 local-state.sqlite3-*
```

## Tests

`make test` or `uv run pytest`. Tests use a fixed random seed, an in-memory or temporary SQLite database and an injected sleep, so no test waits or depends on the clock.
