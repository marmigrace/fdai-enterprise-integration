# Solution overview

## Goal and first slice
Process one synthetic contract event from source webhook to simulated legal destination, extracting structured metadata and routing low-confidence results to review.

## Flow
Validate CloudEvent -> persist inbox -> publish to Service Bus -> extraction worker -> validate schema/confidence -> manual-review queue when uncertain -> transform -> destination API -> outbox/audit. Batch migration invokes the same application service as real-time processing.

## Implemented slice (FDAI-06, local, simulated destination)
`src/fdai_integration/`: `schema.py` (fail-closed contract validation), `store.py` (SQLite inbox, dedup, destination, reviews, dead letters, audit), `extraction.py` (a deterministic stub, no model), `processor.py` (in-process queue, confidence review, retry, dead-letter, replay by event ID), `__main__.py` (command line). Flow: queue -> validate -> dedup (event ID + version) -> stale check -> extract with the stub and hold low confidence for review -> deliver with bounded retry -> atomic, version-guarded apply -> audit; failures -> dead letter. Not built: Service Bus, PostgreSQL, real extraction, a review screen, reviewer authentication, transformation, webhook, correlation/causation IDs, full optimistic concurrency (only a version-guarded destination write exists).

## Reliability/security
Assume at-least-once delivery. Deduplicate by event ID plus document version; use optimistic concurrency, bounded exponential retry with jitter, dead-letter inspection/replay, correlation/causation IDs, and complete audit records. Synthetic data only. Entra ID/managed identities in Azure; secrets in Key Vault.