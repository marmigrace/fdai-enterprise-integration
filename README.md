<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.svg">
  <img src="assets/readme/hero-light.svg" width="100%" alt="Enterprise Integration, part of the Forward-Deployed AI Lab: event-driven enterprise integration using classic integration patterns. A source publishes to a channel, a content-based router and a message translator pass it to an idempotent receiver, failures go to a dead-letter channel, and every step is written to an audit trail.">
</picture>

<h1 align="center">Enterprise Integration</h1>

<p align="center">
  <img src="https://img.shields.io/badge/lab-Forward--Deployed%20AI-2B6A8F?style=flat-square" alt="Forward-Deployed AI Lab">
  <img src="https://img.shields.io/badge/status-first%20slice%2C%20local%20only-B26B00?style=flat-square" alt="Status: first slice, local only">
  <img src="https://img.shields.io/badge/data-synthetic%20only-A0473A?style=flat-square" alt="Data: synthetic only">
  <img src="https://img.shields.io/badge/project-Enterprise%20Integration-5B6773?style=flat-square" alt="Project: Enterprise Integration">
</p>

**Classic enterprise integration patterns for events, routing, transformation and reliable delivery, with an audit trail.**

It's heading towards a reference implementation of event-driven enterprise integration (channels, routers, translators, idempotent receivers and dead-letter handling) for a contract workflow. For 20-odd years I've been the person who gets called when two systems refuse to talk to each other. This is me writing the patterns down.

**Status:** Active. The architecture and contracts are a proposal. One local slice is implemented and tested: reliable processing and replay of synthetic contract events (FDAI-06). Extraction, manual review, transformation, Service Bus, PostgreSQL and Azure are not built.

The target organisation is `forward-deployed-ai-lab` and the current owner is `marmigrace`. Everything below, except the slice described under Getting started, is a plan.

## Contents

- [Why this exists](#why-this-exists)
- [How it will work](#how-it-will-work)
- [Guardrails](#guardrails)
- [Planned stack](#planned-stack)
- [Roadmap](#roadmap)
- [Getting started](#getting-started)
- [Repository map](#repository-map)
- [Under the hood](#under-the-hood)
- [Contributing](#contributing)
- [Licence](#licence)
- [Part of the Forward-Deployed AI Lab](#part-of-the-forward-deployed-ai-lab)

## Why this exists

Integration demos usually pretend messages arrive exactly once and in order. Real ones don't. Events repeat, arrive late and fail halfway. The extraction step is sometimes unsure.

This project will assume at-least-once delivery and make every consumer idempotent. It will route low-confidence extraction to a person and keep a complete audit trail from inbox to destination.

## How it will work

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/diagrams/readme-flow-dark.excalidraw.svg">
  <img alt="Flow from left to right: validate the CloudEvent, persist it to the inbox and publish to Service Bus, then extract and validate. If confidence is low, a person reviews it before transform. If not, it goes straight to transform. Then it is delivered idempotently with an audit record." src="./docs/diagrams/readme-flow-light.excalidraw.svg">
</picture>

The first slice will take one synthetic contract event through inbox, extraction, confidence review, transformation, destination API and audit. It will add duplicate, out-of-order, dead-letter and destination-failure tests.

## Guardrails

- Delivery is at-least-once with idempotent consumers. Never claim exactly-once.
- Deduplicate by event ID plus document version. The local slice also refuses to write an older version over a newer one inside the destination write (a version check, not full optimistic concurrency).
- Document versions compare as numbers, so version 10 is newer than 9. The same event ID at a different version is a new event. The owner confirmed both rules on 2026-12-26.
- Bounded exponential retry with jitter, dead-letter inspection and replay.
- Correlation and causation IDs on every record.
- Synthetic contract records only. Entra ID and managed identities in Azure, secrets in Key Vault.

## Planned stack

Python 3.12, Azure Functions, FastAPI simulators, Service Bus, PostgreSQL, CloudEvents 1.0, JSON Schema, Bicep and Docker Compose.

## Roadmap

| | Milestone |
|---|---|
| **M1** | Review architecture/contracts: approve CloudEvent schema, database records, idempotency/version rules, trust boundaries, and ADRs |
| **M2** | Local foundation: configure Functions, Compose, PostgreSQL, broker abstraction, CI/security gates, synthetic fixtures, and runbooks |
| **M3** | First slice: receive one event; persist inbox; extract/validate; route confidence failure; transform; deliver idempotently; audit. Add duplicate, out-of-order, DLQ/replay, and destination-failure tests |
| **M4** | Azure deployment: Service Bus/Bicep, identity, telemetry, historical batch migration, and operational procedures. Report limits honestly |

The full breakdown is in the [milestones](docs/roadmap/milestones.md).

## Getting started

One slice runs locally with no services: an in-process queue and a SQLite file. It validates events against the contract, deduplicates by event ID plus document version, applies newer versions only, retries a failing destination with bounded backoff, sends bad events to a dead-letter table, and replays by event ID.

```sh
uv sync
PYTHONPATH=src uv run python -m fdai_integration --db local-state.sqlite3 submit tests/fixtures/events.jsonl
PYTHONPATH=src uv run python -m fdai_integration --db local-state.sqlite3 dead-letters
PYTHONPATH=src uv run python -m fdai_integration --db local-state.sqlite3 replay evt-001
uv run pytest
```

The [local development](docs/runbooks/local-development.md) runbook has the detail, the limits and cleanup. Everything else is still a proposal, so start by reading. The repository map links the architecture, ADRs, contracts, threat model and milestones. Review them before implementing.

Run focused tests with `make test`. The Compose and PostgreSQL parts are for later milestones.

## Repository map

| Read | Why |
|---|---|
| [Solution overview](docs/architecture/solution-overview.md) | Goal, components, data flow and boundaries |
| [Architecture decisions](docs/adr/) | Language, persistence, deployment, observability, contracts |
| Contracts | [`cloudevent.schema.json`](contracts/cloudevent.schema.json), [`openapi.yaml`](contracts/openapi.yaml) |
| [Threat model](docs/threat-model/README.md) | Trust boundaries and risks |
| [Case study requirements](docs/case-study/README.md) | What a published case study must show |
| Runbooks | [local development](docs/runbooks/local-development.md) |
| [Contributing](CONTRIBUTING.md) and [Security](SECURITY.md) | How to propose changes and report issues |

## Under the hood

Five design decisions are already written down as proposed ADRs:

| Decision | What was chosen |
|---|---|
| [Language and framework](docs/adr/0001-language-framework.md) | Python 3.12, Azure Functions current programming model, FastAPI simulators, Pydantic and `uv` |
| [Persistence](docs/adr/0002-persistence.md) | PostgreSQL 16+ for inbox/outbox, contract versions, attempts, reviews and audit |
| [Deployment](docs/adr/0003-deployment.md) | Docker Compose with local PostgreSQL and broker abstraction |
| [Observability](docs/adr/0004-observability.md) | OpenTelemetry and structured logs with event, correlation, causation and trace IDs, attempt/outcome metadata |
| [Event/API contracts](docs/adr/0005-contracts.md) | CloudEvents 1.0, JSON Schema, OpenAPI 3.1 |

The quality gates already in `.github/workflows/` are CI, CodeQL code scanning, container image scanning and a release workflow. Most jobs only do real work once code exists. A dev container, Docker Compose file and `.env.example` are ready for local development.

## Contributing

Changes start with an issue. Open a pull request that closes it, and run `make lint typecheck test` before you push. Read [AGENTS.md](AGENTS.md) for the agent instructions and [CONTRIBUTING.md](CONTRIBUTING.md) for the contribution rules. To report a suspected vulnerability, follow [SECURITY.md](SECURITY.md).

## Licence

No licence is granted. All rights reserved.

## Part of the Forward-Deployed AI Lab

Nine small, honest projects that show how AI gets deployed inside an enterprise.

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

<p align="center"><img src="assets/readme/obie-and-yuki.png" width="120" alt="Cartoon sticker of two long-haired dachshunds peeking over a laptop that shows a green tick: Yuki, cream with red speckles, on the left and Obie, black and tan, on the right. AI-generated with Gemini."><br><sub>Code review by Yuki (left) and Obie (right). Their approval process is mostly snacks. Illustration AI-generated with Gemini.</sub></p>

<p align="center"><a href="https://github.com/marmigrace"><img src="assets/readme/avatar.png" height="120" alt="Marmi's avatar, a marker caricature"></a><br><sub>Built by <a href="https://github.com/marmigrace">Marmi</a>: AI does the heavy lifting, plain code says pass or fail, and a person signs off.</sub></p>
