# Solution overview

## Goal and first slice
Process one synthetic contract event from source webhook to simulated legal destination, extracting structured metadata and routing low-confidence results to review.

## Flow
Validate CloudEvent -> persist inbox -> publish to Service Bus -> extraction worker -> validate schema/confidence -> manual-review queue when uncertain -> transform -> destination API -> outbox/audit. Batch migration invokes the same application service as real-time processing.

## Reliability/security
Assume at-least-once delivery. Deduplicate by event ID plus document version; use optimistic concurrency, bounded exponential retry with jitter, dead-letter inspection/replay, correlation/causation IDs, and complete audit records. Synthetic data only. Entra ID/managed identities in Azure; secrets in Key Vault.