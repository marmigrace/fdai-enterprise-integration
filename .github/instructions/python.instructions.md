---
applyTo: "**/*.py"
---
Python 3.12, typed boundaries, Ruff, mypy, pytest. Keep business logic independent of Azure Functions and SDKs. Consumers must be idempotent; use bounded retries with jitter, explicit failures, and synthetic fixtures.