---
name: idempotent-consumer
description: "Use for idempotent consumer work in this repository. Assume at-least-once delivery."
---

# Idempotent consumer
Assume at-least-once delivery. Deduplicate using event ID plus document version, persist inbox/processing state transactionally, enforce optimistic concurrency, and test duplicates/out-of-order versions. Never claim exactly-once.
