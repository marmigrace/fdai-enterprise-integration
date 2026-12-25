# ADR 0005: Event/API contracts
Status: Proposed. CloudEvents 1.0, JSON Schema, OpenAPI 3.1. Delivery is at-least-once; consumer idempotency is mandatory. Version schemas compatibly and preserve original source records.

Note (2026-12-26, owner-confirmed): the local slice orders `document_version` numerically, so version 10 is newer than 9. The same event ID at a different document version is treated as a new event. The contract still types `document_version` as a free string. See the [local development runbook](../runbooks/local-development.md).