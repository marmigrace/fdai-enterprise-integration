<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.svg">
  <img src="assets/readme/hero-light.svg" width="100%" alt="Enterprise Integration, part of the Forward-Deployed AI Lab: event-driven enterprise integration using classic integration patterns. A source publishes to a channel, a content-based router and a message translator pass it to an idempotent receiver, failures go to a dead-letter channel, and every step is written to an audit trail.">
</picture>

<h1 align="center">Enterprise Integration</h1>

<p align="center">
  <img src="https://img.shields.io/badge/lab-Forward--Deployed%20AI-2B6A8F?style=flat-square" alt="Forward-Deployed AI Lab">
  <img src="https://img.shields.io/badge/status-proposal%2C%20no%20code%20yet-B26B00?style=flat-square" alt="Status: proposal, no code yet">
  <img src="https://img.shields.io/badge/data-synthetic%20only-A0473A?style=flat-square" alt="Data: synthetic only">
  <img src="https://img.shields.io/badge/project-Enterprise%20Integration-5B6773?style=flat-square" alt="Project: Enterprise Integration">
</p>

<p align="center">
  <a href="#why-this-exists">Why</a> ·
  <a href="#how-it-will-work">How it works</a> ·
  <a href="#guardrails">Guardrails</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#repository-map">Map</a> ·
  <a href="#part-of-the-forward-deployed-ai-lab">The lab</a>
</p>

**Enterprise integration, done properly: classic integration patterns for events, routing, transformation and reliable delivery, with an audit trail.**

*Where it's heading:* a reference implementation of event-driven enterprise integration (channels, routers, translators, idempotent receivers and dead-letter handling) for a contract workflow.

> **Status:** architecture and contract proposal; nothing is implemented yet. Target organisation `forward-deployed-ai-lab`; current owner `marmigrace`. Everything below is the plan, not a result.

## Why this exists

Integration demos usually pretend messages arrive exactly once and in order. Real ones don't: events repeat, arrive late, and fail halfway, and the extraction step is sometimes simply unsure.

This project is built for the real world. It assumes at-least-once delivery, makes every consumer idempotent, routes low-confidence extraction to a person, and keeps a complete audit trail from inbox to destination.

## How it will work

```mermaid
flowchart LR
    A["Validate<br/>CloudEvent"]
    B["Persist inbox,<br/>publish to Service Bus"]
    C["Extract and<br/>validate"]
    D["Low confidence?<br/>manual review"]
    E["Transform"]
    F(["Delivered idempotently,<br/>audited"])
    A --> B --> C --> D --> E --> F
    classDef step fill:#E3EEF5,stroke:#2B6A8F,color:#14202B
    classDef ok fill:#E2F2EA,stroke:#2E7D5B,color:#14202B
    class A,B,C,D,E step
    class F ok
```

**First slice:** One synthetic contract event through inbox, extraction, confidence review, transformation, destination API and audit, plus duplicate, out-of-order, dead-letter and destination-failure tests.

## Guardrails

- Delivery is at-least-once with idempotent consumers; never claim exactly-once.
- Deduplicate by event ID plus document version; optimistic concurrency.
- Bounded exponential retry with jitter, dead-letter inspection and replay.
- Correlation and causation IDs on every record.
- Synthetic contract records only; Entra ID and managed identities in Azure, secrets in Key Vault.

## Planned stack

Python 3.12 · Azure Functions · FastAPI simulators · Service Bus · PostgreSQL · CloudEvents 1.0 · JSON Schema · Bicep · Docker Compose

Review the architecture, ADRs, contracts, threat model and milestones before implementing.

## Under the hood

Five design decisions are already written down as proposed ADRs:

| Decision | What was chosen |
|---|---|
| [Language and framework](docs/adr/0001-language-framework.md) | Python 3.12, Azure Functions current programming model, FastAPI simulators, Pydantic and `uv` |
| [Persistence](docs/adr/0002-persistence.md) | PostgreSQL 16+ for inbox/outbox, contract versions, attempts, reviews and audit |
| [Deployment](docs/adr/0003-deployment.md) | Docker Compose with local PostgreSQL and broker abstraction |
| [Observability](docs/adr/0004-observability.md) | OpenTelemetry and structured logs with event, correlation, causation and trace IDs, attempt/outcome metadata |
| [Event/API contracts](docs/adr/0005-contracts.md) | CloudEvents 1.0, JSON Schema, OpenAPI 3.1 |

**Quality gates already in `.github/workflows/`:** CI, CodeQL code scanning, container image scanning and a release workflow; most jobs only do real work once code exists. A dev container, Docker Compose file and `.env.example` are ready for local development.

**Engineering on show:** event-driven integration, CloudEvents, inbox and outbox, idempotency, dead-letter replay, confidence-based human review.

## Roadmap

| | Milestone |
|---|---|
| **M1** | Review architecture/contracts: approve CloudEvent schema, database records, idempotency/version rules, trust boundaries, and ADRs |
| **M2** | Local foundation: configure Functions, Compose, PostgreSQL, broker abstraction, CI/security gates, synthetic fixtures, and runbooks |
| **M3** | First slice: receive one event; persist inbox; extract/validate; route confidence failure; transform; deliver idempotently; audit. Add duplicate, out-of-order, DLQ/replay, and destination-failure tests |
| **M4** | Azure deployment: Service Bus/Bicep, identity, telemetry, historical batch migration, and operational procedures. Report limits honestly |

Full breakdown: [milestones](docs/roadmap/milestones.md).

## Repository map

| Read | Why |
|---|---|
| [Solution overview](docs/architecture/solution-overview.md) | Goal, components, data flow and boundaries |
| [Architecture decisions](docs/adr/) | Language, persistence, deployment, observability, contracts |
| Contracts | [`cloudevent.schema.json`](contracts/cloudevent.schema.json), [`openapi.yaml`](contracts/openapi.yaml) |
| [Threat model](docs/threat-model/README.md) | Trust boundaries and risks |
| [Case study requirements](docs/case-study/README.md) | What a published case study must show |
| Runbooks | [local development](docs/runbooks/local-development.md) |
| [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) | How to propose changes and report issues |

## Part of the Forward-Deployed AI Lab

Nine small, honest projects that show how AI gets deployed inside an enterprise: governed, measured and safe to run.

| | Project | What it shows |
|---|---|---|
|  | [Enterprise RAG](https://github.com/marmigrace/fdai-enterprise-rag) | Policy answers with verified citations |
|  | [Agentic Workflows](https://github.com/marmigrace/fdai-agentic-workflows) | Durable investigations, human-approved writes |
|  | [Multi-Agent Research](https://github.com/marmigrace/fdai-multi-agent-research) | Cited reports; does more agents help? |
|  | [LLM Evaluation](https://github.com/marmigrace/fdai-llm-evaluation) | Reproducible evals for RAG and agents |
|  | [AI Gateway](https://github.com/marmigrace/fdai-ai-gateway) | One governed front door to model APIs |
|  | [AI FinOps](https://github.com/marmigrace/fdai-ai-finops) | What AI costs, and what it delivered |
|  | [Incident Investigator](https://github.com/marmigrace/fdai-incident-investigator) | Read-only, evidence-backed incident analysis |
| ⭐ | **Enterprise Integration** | Event-driven contract processing |
|  | [FDAI Portfolio](https://github.com/marmigrace/fdai-portfolio) | The catalogue and case studies for all nine |

---

<p align="center"><a href="https://github.com/marmigrace"><img src="assets/readme/avatar.png" height="120" alt="Marmi's avatar, a marker caricature"></a><br><sub>Built by <a href="https://github.com/marmigrace">Marmi</a>: AI does the heavy lifting, plain code says pass or fail, and a person signs off.</sub></p>
