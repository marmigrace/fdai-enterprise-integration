"""Event processing: validate, deduplicate, order, retry, dead-letter, replay.

Delivery is at-least-once. The effect on the destination is idempotent, which is
not the same thing as exactly-once delivery.
"""

import json
import queue
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fdai_integration.schema import SchemaError, load_schema, validate
from fdai_integration.store import Store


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
        try:
            event = json.loads(raw)
        except ValueError:
            return self._reject(None, raw, "malformed_json")
        event_id = event.get("id") if isinstance(event, dict) else None
        known_id = event_id if isinstance(event_id, str) and event_id else None
        try:
            validate(event, self._schema)
            version = _version(event["data"]["document_version"])
        except SchemaError as exc:
            return self._reject(known_id, raw, f"schema:{exc}")
        assert known_id is not None  # validate() guarantees a non-empty string id
        event_id = known_id
        self.store.remember_raw(event_id, raw)
        document_id = event["data"]["document_id"]

        seen = self.store.processed_outcome(event_id, version)
        if seen is not None:
            self.store.audit(event_id, "duplicate", f"original={seen}")
            return Result("duplicate", event_id, original_outcome=seen)

        current = self.store.destination_version(document_id)
        if current is not None and version <= current:
            self.store.skip_stale(event_id, document_id, version, current)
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
            self.store.apply(event_id, document_id, version)
            self.store.resolve_dead_letters(event_id)
            return Result("applied", event_id, attempt)
        raise AssertionError("unreachable")  # max_attempts < 1 is rejected below

    def _delay(self, attempt: int) -> float:
        ceiling = min(self._retry.max_delay, self._retry.base_delay * 2 ** (attempt - 1))
        return self._rng.uniform(0, ceiling)  # full jitter, bounded by max_delay

    def _reject(self, event_id: str | None, raw: str, reason: str, attempts: int = 1) -> Result:
        if event_id is not None:
            self.store.remember_raw(event_id, raw)
        self.store.dead_letter(event_id, raw, reason, attempts)
        return Result("dead_lettered", event_id, attempts)

    # replay --------------------------------------------------------------
    def replay(self, event_id: str) -> Result:
        """Re-run a stored event by ID. Dedup guarantees an applied event is not applied twice."""
        raw = self.store.raw_for(event_id)
        if raw is None:
            raise UnknownEventError(event_id)
        self.store.audit(event_id, "replay_requested")
        result = self.process(raw)
        if result.outcome != "dead_lettered":
            self.store.resolve_dead_letters(event_id)
        return result


def _version(value: Any) -> int:
    """Versions are strings in the contract; this slice orders them as non-negative integers."""
    if not isinstance(value, str) or not (value.isascii() and value.isdecimal()):
        raise SchemaError("data.document_version: must be a non-negative integer string")
    return int(value)
