"""SQLite state: inbox, dedup, destination, reviews, dead letters and audit.

Every state change that must happen together runs in one transaction, so a crash
leaves either all of it or none of it.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_DDL = """
CREATE TABLE IF NOT EXISTS inbox (
    event_id TEXT PRIMARY KEY, raw TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processed (
    event_id TEXT NOT NULL, document_version INTEGER NOT NULL, source TEXT NOT NULL,
    document_id TEXT NOT NULL, payload_hash TEXT NOT NULL, outcome TEXT NOT NULL,
    PRIMARY KEY (event_id, document_version));
CREATE TABLE IF NOT EXISTS destination (
    document_id TEXT PRIMARY KEY, document_version INTEGER NOT NULL,
    event_id TEXT NOT NULL, writes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS dead_letters (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, raw TEXT NOT NULL,
    reason TEXT NOT NULL, attempts INTEGER NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
    document_version INTEGER NOT NULL, source TEXT NOT NULL, document_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL, raw TEXT NOT NULL, fields TEXT NOT NULL, confidence REAL,
    status TEXT NOT NULL DEFAULT 'open', UNIQUE (event_id, document_version));
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, step TEXT NOT NULL,
    detail TEXT NOT NULL);
"""


@dataclass(frozen=True)
class EventKey:
    """What identifies one delivery: ID plus version, with source, document and payload hash."""

    event_id: str
    version: int
    source: str
    document_id: str
    payload_hash: str


def payload_hash(event: Any) -> str:
    return hashlib.sha256(dumps(event).encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(path), isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_DDL)

    def close(self) -> None:
        self._db.close()

    def _tx(self) -> "_Tx":
        return _Tx(self._db)

    def audit(self, event_id: str | None, step: str, detail: str = "") -> None:
        self._db.execute(
            "INSERT INTO audit (event_id, step, detail) VALUES (?, ?, ?)",
            (event_id, step, detail),
        )

    def remember_raw(self, event_id: str, raw: str) -> None:
        self._db.execute("INSERT OR IGNORE INTO inbox VALUES (?, ?)", (event_id, raw))

    def raw_for(self, event_id: str) -> str | None:
        row = self._db.execute("SELECT raw FROM inbox WHERE event_id = ?", (event_id,)).fetchone()
        return None if row is None else str(row["raw"])

    def processed_row(self, event_id: str, version: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self._db.execute(
            "SELECT outcome, source, document_id, payload_hash FROM processed"
            " WHERE event_id = ? AND document_version = ?",
            (event_id, version),
        ).fetchone()
        return row

    def processed_outcome(self, event_id: str, version: int) -> str | None:
        row = self.processed_row(event_id, version)
        return None if row is None else str(row["outcome"])

    def destination_version(self, document_id: str) -> int | None:
        row = self._db.execute(
            "SELECT document_version FROM destination WHERE document_id = ?", (document_id,)
        ).fetchone()
        return None if row is None else int(row["document_version"])

    def _mark(self, key: "EventKey", outcome: str, detail: str) -> None:
        self._db.execute(
            "INSERT INTO processed VALUES (?, ?, ?, ?, ?, ?)",
            (key.event_id, key.version, key.source, key.document_id, key.payload_hash, outcome),
        )
        self.audit(key.event_id, outcome, detail)

    def apply(self, key: "EventKey") -> str:
        """Write destination, dedup mark and audit row atomically; returns applied or stale.

        The version rule is enforced inside the write itself, so a newer version that landed
        after the caller's own check can never be overwritten by an older one.
        """
        with self._tx():
            cur = self._db.execute(
                "INSERT INTO destination VALUES (?, ?, ?, 1) ON CONFLICT(document_id) DO UPDATE"
                " SET document_version = excluded.document_version,"
                " event_id = excluded.event_id, writes = writes + 1"
                " WHERE excluded.document_version > destination.document_version",
                (key.document_id, key.version, key.event_id),
            )
            if cur.rowcount == 1:
                self._mark(key, "applied", f"{key.document_id}@{key.version}")
                return "applied"
            self._mark(key, "stale", f"{key.document_id}@{key.version} behind stored version")
            return "stale"

    def skip_stale(self, key: "EventKey", current: int) -> None:
        with self._tx():
            self._mark(key, "stale", f"{key.document_id}@{key.version} behind {current}")

    # reviews ---------------------------------------------------------------
    def hold(
        self,
        key: "EventKey",
        raw: str,
        fields: dict[str, str],
        confidence: float | None,
        threshold: float,
    ) -> None:
        shown = "invalid" if confidence is None else f"{confidence:.6g}"
        with self._tx():
            self._db.execute(
                "INSERT INTO reviews (event_id, document_version, source, document_id,"
                " payload_hash, raw, fields, confidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key.event_id,
                    key.version,
                    key.source,
                    key.document_id,
                    key.payload_hash,
                    raw,
                    dumps(fields),
                    confidence,
                ),
            )
            self.audit(key.event_id, "held", f"confidence={shown} threshold={threshold:g}")

    def review(self, review_id: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self._db.execute(
            "SELECT * FROM reviews WHERE review_id = ?", (review_id,)
        ).fetchone()
        return row

    def review_for(self, event_id: str, version: int) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self._db.execute(
            "SELECT * FROM reviews WHERE event_id = ? AND document_version = ?",
            (event_id, version),
        ).fetchone()
        return row

    def open_reviews(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT review_id, event_id, document_id, document_version, fields, confidence"
            " FROM reviews WHERE status = 'open' ORDER BY review_id"
        ).fetchall()
        return [{**dict(r), "fields": json.loads(r["fields"])} for r in rows]

    def _close_review(self, review_id: int, status: str) -> sqlite3.Row | None:
        """Close an open review and return it, or return None if it was not open."""
        cur = self._db.execute(
            "UPDATE reviews SET status = ? WHERE review_id = ? AND status = 'open'",
            (status, review_id),
        )
        return self.review(review_id) if cur.rowcount == 1 else None

    def approve_review(self, review_id: int, reviewer: str) -> None:
        """Record the approval. Does nothing if the review is not open."""
        with self._tx():
            row = self._close_review(review_id, "approved")
            if row is not None:
                self.audit(row["event_id"], "approved", f"reviewer={reviewer}")

    def reject_review(self, review_id: int, reviewer: str) -> bool:
        """Reject and mark the event processed, so no path can deliver it later."""
        with self._tx():
            row = self._close_review(review_id, "rejected")
            if row is None:
                return False
            key = EventKey(
                row["event_id"],
                row["document_version"],
                row["source"],
                row["document_id"],
                row["payload_hash"],
            )
            self._mark(key, "rejected", f"reviewer={reviewer}")
            return True

    def dead_letter(self, event_id: str | None, raw: str, reason: str, attempts: int) -> None:
        with self._tx():
            self._db.execute(
                "INSERT INTO dead_letters (event_id, raw, reason, attempts) VALUES (?, ?, ?, ?)",
                (event_id, raw, reason, attempts),
            )
            self.audit(event_id, "dead_lettered", reason)

    def latest_open_dead_letter(self, event_id: str) -> tuple[int, str] | None:
        row = self._db.execute(
            "SELECT seq, raw FROM dead_letters WHERE event_id = ? AND resolved = 0"
            " ORDER BY seq DESC LIMIT 1",
            (event_id,),
        ).fetchone()
        return None if row is None else (int(row["seq"]), str(row["raw"]))

    def open_dead_letters_for(self, event_id: str, raw: str) -> list[int]:
        rows = self._db.execute(
            "SELECT seq FROM dead_letters WHERE event_id = ? AND raw = ? AND resolved = 0",
            (event_id, raw),
        ).fetchall()
        return [int(r["seq"]) for r in rows]

    def resolve_dead_letter(self, seq: int) -> None:
        self._db.execute("UPDATE dead_letters SET resolved = 1 WHERE seq = ?", (seq,))

    def open_dead_letters(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT seq, event_id, reason, attempts FROM dead_letters"
            " WHERE resolved = 0 ORDER BY seq"
        ).fetchall()
        return [dict(r) for r in rows]

    def destination_records(self) -> dict[str, dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM destination ORDER BY document_id").fetchall()
        return {r["document_id"]: dict(r) for r in rows}

    def audit_steps(self, event_id: str) -> list[str]:
        rows = self._db.execute(
            "SELECT step FROM audit WHERE event_id = ? ORDER BY seq", (event_id,)
        ).fetchall()
        return [str(r["step"]) for r in rows]


class _Tx:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def __enter__(self) -> None:
        self._db.execute("BEGIN IMMEDIATE")

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self._db.execute("ROLLBACK" if exc_type else "COMMIT")


def dumps(event: Any) -> str:
    return json.dumps(event, sort_keys=True, separators=(",", ":"))
