"""Pin the behaviour we rely on from the protected, read-only CloudEvent schema."""

import json

from fdai_integration.schema import SCHEMA_PATH, load_schema, validate
from tests.conftest import make_event


def test_schema_file_is_the_published_contract() -> None:
    schema = load_schema()
    assert schema["required"] == ["specversion", "id", "source", "type", "time", "data"]
    assert schema["properties"]["data"]["required"] == ["document_id", "document_version"]
    assert json.loads(SCHEMA_PATH.read_text())["title"] == "ContractEvent"


def test_valid_event_passes() -> None:
    validate(make_event(), load_schema())
