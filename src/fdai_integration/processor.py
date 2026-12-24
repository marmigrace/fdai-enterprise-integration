"""Event processing: validate, deduplicate, order, retry, dead-letter, replay.

Delivery is at-least-once. The effect on the destination is idempotent, which is
not the same thing as exactly-once delivery.
"""

import json
import queue
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fdai_integration.schema import SchemaError, load_schema, validate
from fdai_integration.store import EventKey, Store, payload_hash


class TransientError(Exception):
    """A destination failure worth retrying."""


class UnknownEventError(KeyError):
    """No stored event has this ID."""


@dataclass(frozen=True)
class Result:
    outcome: str  # applied | duplicate | stale | dead_lettered
    event_id: str | None
    attempts: int = 0
    original_outcome: str | None = None  # set when outcome is duplicate


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    base_delay: float = 0.1
    max_delay: float = 2.0


class Processor:
    def __init__(
        self,
        store: Store,
        deliver: Callable[[dict[str, Any]], None] | None = None,
        retry: RetryPolicy = RetryPolicy(),
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.store = store
        self._deliver = deliver or (lambda _event: None)
        self._retry = retry
        self._sleep = sleep
        self._rng = rng or random.Random(0)
        if retry.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._schema = load_schema()
        self._queue: queue.Queue[str] = queue.Queue()

    # queue ---------------------------------------------------------------
    def submit(self, raw: str) -> None:
        self._queue.put(raw)

    def drain(self) -> list[Result]:
        """Process everything queued. A bad event is dead-lettered and the loop goes on."""
        results: list[Result] = []
        while True:
            try:
                raw = self._queue.get_nowait()
            except queue.Empty:
                return results
            try:
                results.append(self.process(raw))
            except Exception as exc:  # poison must never block the queue
                self.store.dead_letter(None, raw, f"unexpected:{type(exc).__name__}", 1)
                results.append(Result("dead_lettered", None, 1))

    # processing ----------------------------------------------------------
    def process(self, raw: str) -> Result:
        if len(raw.encode("utf-8", "replace")) > MAX_RAW_BYTES:
            # Keep only a prefix: the full payload is exactly what we refuse to hold.
            return self._reject(None, raw[:TRUNCATED_CHARS], "schema:message too large")
        try:
            event = json.loads(raw)
        except RecursionError:
            return self._reject(_find_id(raw), raw, "schema:nesting too deep")
        except ValueError:
            return self._reject(None, raw, "malformed_json")
        event_id = event.get("id") if isinstance(event, dict) else None
        known_id = event_id if isinstance(event_id, str) and event_id else None
        try:
            validate(event, self._schema)
            assert known_id is not None  # validate() guarantees a non-empty string id
            _check_id(known_id)
            version = _version(event["data"]["document_version"])
        except SchemaError as exc:
            return self._reject(known_id, raw, f"schema:{exc}")
        event_id = known_id
        document_id = event["data"]["document_id"]
        key = EventKey(event_id, version, event["source"], document_id, payload_hash(event))
        try:
            return self._handle(event, raw, key)
        except Exception as exc:  # unexpected store failure: keep the real ID so it is replayable
            return self._reject(event_id, raw, f"store_error:{type(exc).__name__}")

    def _handle(self, event: dict[str, Any], raw: str, key: EventKey) -> Result:
        event_id, version, document_id = key.event_id, key.version, key.document_id
        self.store.remember_raw(event_id, raw)  # only valid events: invalid ones cannot pin it

        seen = self.store.processed_row(event_id, version)
        if seen is not None:
            if (seen["source"], seen["document_id"], seen["payload_hash"]) != (
                key.source,
                key.document_id,
                key.payload_hash,
            ):
                return self._reject(event_id, raw, "id_payload_conflict")
            outcome = str(seen["outcome"])
            self.store.audit(event_id, "duplicate", f"original={outcome}")
            return Result("duplicate", event_id, original_outcome=outcome)

        current = self.store.destination_version(document_id)
        if current is not None and version <= current:
            self.store.skip_stale(key, current)
            return Result("stale", event_id)

        for attempt in range(1, self._retry.max_attempts + 1):
            try:
                self._deliver(event)
            except TransientError as exc:
                self.store.audit(event_id, "retry", f"attempt={attempt}:{exc}")
                if attempt == self._retry.max_attempts:
                    return self._reject(event_id, raw, "retries_exhausted", attempt)
                self._sleep(self._delay(attempt))
                continue
            except Exception as exc:  # not retryable: dead-letter with the real ID, replayable
                return self._reject(event_id, raw, f"deliver_error:{type(exc).__name__}", attempt)
            return Result(self.store.apply(key), event_id, attempt)
        raise AssertionError("unreachable")  # max_attempts < 1 is rejected in __init__

    def _delay(self, attempt: int) -> float:
        ceiling = min(self._retry.max_delay, self._retry.base_delay * 2 ** (attempt - 1))
        return self._rng.uniform(0, ceiling)  # full jitter, bounded by max_delay

    def _reject(self, event_id: str | None, raw: str, reason: str, attempts: int = 1) -> Result:
        if event_id is not None and not _storable(event_id):
            event_id = None  # an ID that cannot be stored cannot be replayed by ID either
        if not _storable(raw):
            raw = raw.encode("utf-8", "backslashreplace").decode("utf-8")
        self.store.dead_letter(event_id, raw, reason, attempts)
        return Result("dead_lettered", event_id, attempts)

    # replay --------------------------------------------------------------
    def replay(self, event_id: str) -> Result:
        """Re-run a stored event by ID. Dedup guarantees an applied event is not applied twice.

        With an open dead letter, replay uses that dead letter's own payload and resolves only
        that row (a new failure adds a new row). Otherwise it uses the first valid stored copy.
        """
        dead = self.store.latest_open_dead_letter(event_id)
        raw = dead[1] if dead else self.store.raw_for(event_id)
        if raw is None:
            raise UnknownEventError(event_id)
        self.store.audit(event_id, "replay_requested")
        result = self.process(raw)
        if dead:
            self.store.resolve_dead_letter(dead[0])
        return result


MAX_RAW_BYTES = 1024 * 1024
TRUNCATED_CHARS = 1024
MAX_ID_CHARS = 256
MAX_VERSION_DIGITS = 18  # keeps the value inside SQLite's signed 64-bit integer
_ID_IN_TEXT = re.compile(r'"id"\s*:\s*"([^"\\\x00-\x1f]{1,200})"')


def _find_id(raw: str) -> str | None:
    """Best-effort event ID from text that would not parse, so the dead letter is replayable."""
    match = _ID_IN_TEXT.search(raw)
    return match.group(1) if match else None


def _storable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _check_id(event_id: str) -> None:
    if len(event_id) > MAX_ID_CHARS:
        raise SchemaError(f"id: longer than {MAX_ID_CHARS} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in event_id):
        raise SchemaError("id: control characters are not allowed")


def _version(value: Any) -> int:
    """Order versions as non-negative integers of at most 18 digits.

    The contract types document_version as a free string. Numeric ordering is this slice's own
    interpretation of it, for the owner to confirm. Anything else is rejected, never guessed.
    """
    if (
        not isinstance(value, str)
        or not (value.isascii() and value.isdecimal())
        or len(value) > MAX_VERSION_DIGITS
    ):
        raise SchemaError("data.document_version: must be an integer string of 1-18 digits")
    return int(value)
