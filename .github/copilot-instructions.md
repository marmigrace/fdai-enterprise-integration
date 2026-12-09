# Repository instructions

Read [AGENTS.md](../AGENTS.md) first, starting with its Start here section.

Review architecture, ADRs, event/API schemas and threat model before writing application code. Implement only a reviewed vertical slice. Keep Python domain logic behind typed adapters; use Azure Functions and Azure SDKs only in infrastructure edges. Use `uv`, FastAPI, Pydantic, SQLAlchemy 2/Alembic, httpx, pytest, Ruff, mypy, structlog and OpenTelemetry.

Use CloudEvents 1.0 and JSON Schema. Model at-least-once delivery with inbox/outbox, deduplication by event ID and document version, optimistic concurrency, retry with jitter, dead-letter inspection/replay, correlation/causation IDs, and explicit audit history. Batch and real-time processing must call the same application service. Confidence failures route to manual review. Synthetic data only; no secrets or document contents in logs.