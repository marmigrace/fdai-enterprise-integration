# Proposed milestones

## M1 — Review architecture/contracts: approve CloudEvent schema, database records, idempotency/version rules, trust boundaries, and ADRs.
## M2 — Local foundation: configure Functions, Compose, PostgreSQL, broker abstraction, CI/security gates, synthetic fixtures, and runbooks.
## M3 — First slice: receive one event; persist inbox; extract/validate; route confidence failure; transform; deliver idempotently; audit. Add duplicate, out-of-order, DLQ/replay, and destination-failure tests.
## M4 — Azure deployment: Service Bus/Bicep, identity, telemetry, historical batch migration, and operational procedures. Report limits honestly.