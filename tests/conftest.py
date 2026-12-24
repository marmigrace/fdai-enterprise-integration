import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from fdai_integration.processor import Processor, RetryPolicy
from fdai_integration.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def make_event(event_id: str = "evt-1", doc: str = "doc-1", version: str = "1") -> dict[str, Any]:
    return {
        "specversion": "1.0",
        "id": event_id,
        "source": "/synthetic/source",
        "type": "contract.received",
        "time": "2026-12-25T09:00:00Z",
        "data": {"document_id": doc, "document_version": version},
    }


def raw(event: dict[str, Any]) -> str:
    return json.dumps(event)


@pytest.fixture
def store() -> Iterator[Store]:
    s = Store()
    yield s
    s.close()


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def build(sleeps: list[float]) -> Callable[..., Processor]:
    def _build(
        store: Store, deliver: Callable[[dict[str, Any]], None] | None = None, **policy: Any
    ) -> Processor:
        return Processor(store, deliver, RetryPolicy(**policy), sleeps.append)

    return _build
