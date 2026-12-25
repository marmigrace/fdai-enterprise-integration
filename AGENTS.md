# Agent instructions

Shared instructions for coding agents in this repository. Tool-specific files (`CLAUDE.md`, `.github/copilot-instructions.md`) point here. Thanks for reading the instructions first. Plenty of humans skip this step, me included.

## Start here

Read [Start here](https://marmigrace.github.io/engineering-standards/start-here/) before you change anything. In short:

1. Intake first. No work starts without an open issue raised through intake (the `intake` skill, or the [intake steps](https://marmigrace.github.io/engineering-standards/delivery/linked-issues/#raising-issues-through-intake)). Related issues share a `bundle:<name>` label.
2. One ready issue at a time. Take a `status:ready` issue with the `work-an-issue` skill, or claim it by hand. Branch from the default branch.
3. Names and code. Follow [naming](https://marmigrace.github.io/engineering-standards/delivery/naming-and-versioning/) and the [language profiles](https://marmigrace.github.io/engineering-standards/delivery/language-profiles/) for Python.
4. Check before you push. Run `python3 scripts/check.py`. CI runs the baseline check on every pull request.
5. Pull request. Draft PR into the default branch, fill in the template, one `Closes #n` line per issue. Never merge your own PR.
6. Private layer. The private [engineering guide](https://github.com/marmigrace/engineering-guide) adds or tightens rules on top of the public standard. Read it after the public standard. The `intake` and `work-an-issue` skills come from the public [`core` skill group](https://marmigrace.github.io/engineering-standards/ai/shared-skills/), not from the guide.
7. Skills. The shared [skill groups](https://marmigrace.github.io/engineering-standards/ai/shared-skills/) for this repository's type are turned on in `.claude/settings.json`. Install them once per clone.

## Project facts

- Repository type and level: AI or agent, level 1 (Standard shell). See [repository structure](https://marmigrace.github.io/engineering-standards/delivery/repository-structure/).

## Commands

- Setup: `uv sync --all-extras` once `pyproject.toml` exists (proposal stage: none yet)
- Check: `python3 scripts/check.py` (everything that runs offline; CI adds the baseline check)
- Test: `uv run pytest tests/unit tests/contract` (`make test`)

## Do not touch without approval

Ask a person before changing these, even when the issue seems to need it:

- CI and deploy workflows (`.github/workflows/`)
- Published contracts (`contracts/`)
- Authentication, authorisation, cryptography, identity and network policy, wherever they appear
- Generated or vendored files

Add no new third-party dependency without approval.
