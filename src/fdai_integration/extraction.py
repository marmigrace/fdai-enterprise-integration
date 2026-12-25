"""A deterministic stand-in for document extraction. No model and no network call."""

import re
from dataclasses import dataclass
from typing import Any

_FIELDS = ("title", "party", "effective")


@dataclass(frozen=True)
class Extraction:
    fields: dict[str, str]
    confidence: Any  # untrusted: the processor checks it is a number from 0 to 1


def stub_extract(event: dict[str, Any]) -> Extraction | None:
    """Read `Title:`, `Party:` and `Effective:` lines from `data.text`.

    Confidence is the share of those fields found. It is a sample rule, not a real measure.
    An event with no `text` has nothing to extract, so the result is None.
    """
    data = event["data"]
    if "text" not in data:
        return None
    text = data["text"] if isinstance(data["text"], str) else ""
    found = {}
    for name in _FIELDS:
        match = re.search(rf"^{name}:[ \t]*(\S.*)$", text, re.IGNORECASE | re.MULTILINE)
        if match:
            found[name] = match.group(1).strip()
    return Extraction(found, len(found) / len(_FIELDS))
