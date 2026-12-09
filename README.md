# fdai-enterprise-integration

Event-driven contract processing between a simulated contract source and legal workflow system.

**Status:** Architecture/contract proposal; no integration slice yet. Target organization: `forward-deployed-ai-lab`; current owner: `marmigrace`.

Python 3.12, Azure Functions, FastAPI simulators, Service Bus, PostgreSQL, CloudEvents 1.0, JSON Schema, Bicep, and Docker Compose. Use synthetic contract records only. Delivery is at-least-once with idempotent consumers; never claim exactly-once.

Review `docs/architecture/solution-overview.md`, `docs/adr/`, `contracts/`, and `docs/roadmap/milestones.md` before implementing. First slice is one synthetic contract event through inbox, extraction, confidence review, transformation, destination API, and audit.