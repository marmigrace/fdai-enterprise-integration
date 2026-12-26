<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.svg">
  <img src="assets/readme/hero-light.svg" width="100%" alt="Enterprise Integration, part of the Forward-Deployed AI Lab: event-driven enterprise integration using classic integration patterns. A source publishes to a channel, a content-based router and a message translator pass it to an idempotent receiver, failures go to a dead-letter channel, and every step is written to an audit trail.">
</picture>

<h1 align="center">Enterprise Integration</h1>

<p align="center">
  <img src="https://img.shields.io/badge/lab-Forward--Deployed%20AI-14202B?style=flat-square" alt="Forward-Deployed AI Lab">
  <img src="https://img.shields.io/badge/status-first%20slice%2C%20local%20only-2B6A8F?style=flat-square" alt="Status: first slice, local only">
  <img src="https://img.shields.io/badge/data-synthetic%20only-5B6773?style=flat-square" alt="Data: synthetic only">
</p>

**Classic enterprise integration patterns for events, routing, transformation and reliable delivery, with an audit trail.**

**Status:** Active. The first slice works locally: it takes synthetic contract events through validation, deduplication, review and delivery, with retry, replay and an audit trail. The extraction step is a stub and the destination is simulated. Service Bus, PostgreSQL, transformation and Azure are not built.

*Where it's heading:* a reference implementation of event-driven enterprise integration (channels, routers, translators, idempotent receivers and dead-letter handling) for a contract workflow. Since 2009 I've been the person who gets called when two systems refuse to talk to each other. This is me writing the patterns down.

## Contents

- [Why this exists](#why-this-exists)
- [How it works](#how-it-works)
- [Guardrails](#guardrails)
- [Stack](#stack)
- [Roadmap](#roadmap)
- [Getting started](#getting-started)
- [Repository map](#repository-map)
- [Checks](#checks)
- [Contributing](#contributing)
- [Security](#security)
- [Licence](#licence)
- [Part of the Forward-Deployed AI Lab](#part-of-the-forward-deployed-ai-lab)

## Why this exists

I started in integration in 2009 with no integration experience. One of the first shared parts I built sorted errors into two piles: worth trying again, and not worth trying again.

The tools have changed since then. The question hasn't. This project is that question, with an audit trail.

Integration demos usually pretend messages arrive exactly once and in order. Real ones don't. Events repeat, arrive late and fail halfway. The extraction step is sometimes unsure.

This project assumes every event can arrive more than once, and makes sure a repeat has no further effect. When extraction is unsure, a person decides. An audit trail records what happened to each event.

**What it shows:** event-driven design, safe repeats, retries and replay.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/diagrams/readme-flow-dark.excalidraw.svg">
  <img alt="Flow from left to right: validate the CloudEvent, persist it to the inbox and publish to Service Bus, then extract and validate. If confidence is low, a person reviews it before transform. If not, it goes straight to transform. Then it is delivered idempotently with an audit record." src="./docs/diagrams/readme-flow-light.excalidraw.svg">
</picture>

The diagram shows the full design. This is what exists today:

| Step | Today | Planned |
|---|---|---|
| Receive | JSON events from a file, checked against the contract | A webhook |
| Queue | In process | Azure Service Bus |
| Store | One SQLite file | PostgreSQL |
| Duplicates and order | A repeat has no effect. An older version never replaces a newer one | |
| Extract | A stub that looks for three labelled lines and scores what it finds | Real extraction |
| Review | A low score waits for someone to approve or reject it on the command line | A review screen, with reviewers who sign in |
| Transform | | Mapping to the destination's format |
| Deliver | To a simulated destination, with up to four attempts | A destination API |
| Failures | Kept in a dead-letter list and replayed by event ID | |

## Guardrails

- Delivery is at-least-once with idempotent consumers. Never claim exactly-once.
- An event is identified by its ID and document version. Versions compare as numbers, so 10 is newer than 9.
- An event that scores below the threshold is never delivered without approval. The 0.80 default is a sample value.
- An event with no document text skips review, because there is nothing to score.
- The reviewer's name is typed, not checked. It doesn't prove who decided.
- Synthetic contract records only.

## Stack

**In use:** Python 3.12, uv, SQLite, pytest, Ruff and mypy. The slice has no runtime dependencies. Events follow CloudEvents 1.0 and JSON Schema.

**Planned:** Azure Functions, FastAPI simulators, Service Bus, PostgreSQL, OpenTelemetry, Entra ID, Key Vault, Bicep and Docker Compose.

## Roadmap

| | Milestone | State |
|---|---|---|
| **M1** | Event schema, database records, idempotency rules, trust boundaries and ADRs | Written. The ADRs are still marked Proposed |
| **M2** | Local foundation: Functions, PostgreSQL, broker, CI gates, fixtures and runbooks | CI, the fixtures and the runbook are built. The rest is planned |
| **M3** | First slice: one event from inbox to audited delivery, with failure tests | Built with a stub extractor and a simulated destination. Transformation is planned |
| **M4** | Azure deployment, identity, telemetry and batch migration | Planned |

The full breakdown is in the [milestones](docs/roadmap/milestones.md).

## Getting started

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the pinned dependencies for you. After that, the slice runs offline and keeps its state in one local file, `local-state.sqlite3`.

```sh
uv sync --all-extras
export PYTHONPATH=src
uv run python -m fdai_integration submit tests/fixtures/events.jsonl
```

The five sample events show each path: applied, duplicate, dead-lettered, applied and stale.

Next, send two events with document text, then approve the one that is held:

```sh
uv run python -m fdai_integration submit tests/fixtures/review-events.jsonl
uv run python -m fdai_integration reviews
uv run python -m fdai_integration approve 1 --reviewer "Sample Reviewer"
```

The [local development runbook](docs/runbooks/local-development.md) covers replay, rejection, the review threshold, the known limits and cleanup.

## Repository map

| Read | Why |
|---|---|
| [`src/fdai_integration/`](src/fdai_integration/) and [`tests/`](tests/) | The processor, the command line and their tests |
| [`tests/fixtures/`](tests/fixtures/) | The synthetic events |
| [Solution overview](docs/architecture/solution-overview.md) | Goal, components, data flow and boundaries |
| [Architecture decisions](docs/adr/) | Proposed decisions on language, persistence, deployment, observability and contracts |
| Contracts | [`cloudevent.schema.json`](contracts/cloudevent.schema.json), which every event is checked against, and [`openapi.yaml`](contracts/openapi.yaml), a proposal |
| [Threat model](docs/threat-model/README.md) | Trust boundaries and risks |
| [Case study requirements](docs/case-study/README.md) | What a published case study must show |
| [Local development](docs/runbooks/local-development.md) | How to run the slice, and its limits |
| [Contributing](CONTRIBUTING.md) and [Security](SECURITY.md) | How to propose changes and report issues |

## Checks

```sh
python3 scripts/check.py
```

This checks local Markdown links, lint, types and tests. CI repeats the lint, type and test steps on every pull request, and adds a dependency audit and a secret scan. CodeQL and container scanning are started by hand.

## Contributing

This is a solo-maintained repository. Raise an issue first, then open a pull request that closes it. Read [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md) before you start.

## Security

Report a suspected vulnerability privately, as [SECURITY.md](SECURITY.md) describes.

## Licence

The code and documentation are released under the [MIT License](LICENSE).

The artwork is not. The portrait (`assets/readme/avatar.png`, and where it appears in the two hero banners) and the picture of the dogs (`assets/readme/obie-and-yuki.jpg`) are all rights reserved, so please leave them out of anything you reuse.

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

<p align="center">
  <img src="assets/readme/obie-and-yuki.jpg" width="420" alt="Watercolour: Yuki, cream with red speckles, and Obie, black and tan, pass parcels along a blue conveyor, with a torn one set aside in a crate.">
  <br><sub>Good parcels go through once. The torn one waits for a person. Illustration AI-generated with Gemini.</sub>
</p>

<p align="center"><a href="https://github.com/marmigrace"><img src="assets/readme/avatar.png" height="120" alt="Marmi's avatar, a marker caricature"></a><br><sub>Built by <a href="https://github.com/marmigrace">Marmi</a>: AI does the heavy lifting, plain code says pass or fail, and a person signs off.</sub></p>
