SHELL := /bin/bash
.PHONY: bootstrap lint typecheck test test-integration eval up down build security-scan
bootstrap:
	uv sync --all-extras
lint:
	uv run ruff check .
typecheck:
	uv run mypy src
test:
	uv run pytest tests/unit tests/contract
test-integration:
	uv run pytest tests/integration
eval:
	uv run pytest tests/evals
up:
	docker compose up --build
down:
	docker compose down --remove-orphans
build:
	docker build -t fdai-enterprise-integration:local .
security-scan:
	uv run pip-audit