"""Fail-closed validation of events against the published CloudEvent schema.

The schema file in contracts/ is protected and only read. No jsonschema package is
approved, so this validates the subset of JSON Schema that file uses. Any keyword
it does not understand makes validation fail closed instead of being ignored.
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "cloudevent.schema.json"

_TYPES: dict[str, type] = {"string": str, "object": dict}
_ANNOTATIONS = {"$schema", "title"}
_KEYWORDS = _ANNOTATIONS | {"format", "type", "required", "properties", "const", "minLength"}
_FORMATS = {"date-time", "uri-reference"}
# RFC 3339 date-time: a timezone is mandatory, so naive and basic-format values fail.
_DATE_TIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$", re.ASCII
)


class SchemaError(ValueError):
    """The event does not satisfy the contract."""


def load_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    schema = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(schema, dict):
        raise SchemaError("schema root must be an object")
    return schema


def validate(instance: Any, schema: dict[str, Any], where: str = "$") -> None:
    unknown = set(schema) - _KEYWORDS
    if unknown:
        raise SchemaError(f"{where}: unsupported schema keywords {sorted(unknown)}")
    if "format" in schema and schema["format"] not in _FORMATS:
        raise SchemaError(f"{where}: unsupported format {schema['format']!r}")
    if "const" in schema and instance != schema["const"]:
        raise SchemaError(f"{where}: must equal {schema['const']!r}")
    if "type" in schema:
        expected = _TYPES.get(schema["type"])
        if expected is None:
            raise SchemaError(f"{where}: unsupported type {schema['type']!r}")
        if not isinstance(instance, expected):
            raise SchemaError(f"{where}: must be {schema['type']}")
    if isinstance(instance, str):
        try:
            instance.encode("utf-8")  # a lone surrogate cannot be stored or sent on
        except UnicodeEncodeError as exc:
            raise SchemaError(f"{where}: not valid Unicode text") from exc
        if len(instance) < schema.get("minLength", 0):
            raise SchemaError(f"{where}: too short")
        if schema.get("format") == "date-time":
            try:
                if not _DATE_TIME.match(instance):
                    raise ValueError(instance)
                datetime.fromisoformat(instance)
            except ValueError as exc:
                raise SchemaError(f"{where}: not a date-time") from exc
    if isinstance(instance, dict):
        for name in schema.get("required", []):
            if name not in instance:
                raise SchemaError(f"{where}: missing required {name!r}")
        for name, sub in schema.get("properties", {}).items():
            if name in instance:
                validate(instance[name], sub, f"{where}.{name}")
