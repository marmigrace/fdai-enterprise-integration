"""SQLite state: inbox, dedup, destination, dead letters and audit.

Every state change that must happen together runs in one transaction, so a crash
leaves either all of it or none of it.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

_DDL = """
CREATE TABLE IF NOT EXISTS inbox (
    event_id TEXT PRIMARY KEY, raw TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processed (
    event_id TEXT NOT NULL, document_version INTEGER NOT NULL, outcome TEXT NOT NULL,
    PRIMARY KEY (event_id, document_version));
CREATE TABLE IF NOT EXISTS destination (
    document_id TEXT PRIMARY KEY, document_version INTEGER NOT NULL,
    event_id TEXT NOT NULL, writes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS dead_letters (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, raw TEXT NOT NULL,
    reason TEXT NOT NULL, attempts INTEGER NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, step TEXT NOT NULL,
    detail TEXT NOT NULL);
"""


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

    def processed_outcome(self, event_id: str, version: int) -> str | None:
        row = self._db.execute(
            "SELECT outcome FROM processed WHERE event_id = ? AND document_version = ?",
            (event_id, version),
        ).fetchone()
        return None if row is None else str(row["outcome"])

    def destination_version(self, document_id: str) -> int | None:
        row = self._db.execute(
            "SELECT document_version FROM destination WHERE document_id = ?", (document_id,)
        ).fetchone()
        return None if row is None else int(row["document_version"])

    def apply(self, event_id: str, document_id: str, version: int) -> None:
        """Write the destination record, dedup mark and audit row atomically."""
        with self._tx():
            self._db.execute(
                "INSERT INTO destination VALUES (?, ?, ?, 1) ON CONFLICT(document_id) DO UPDATE"
                " SET document_version = excluded.document_version,"
                " event_id = excluded.event_id, writes = writes + 1",
                (document_id, version, event_id),
            )
            self._db.execute("INSERT INTO processed VALUES (?, ?, 'applied')", (event_id, version))
            self.audit(event_id, "applied", f"{document_id}@{version}")

    def skip_stale(self, event_id: str, document_id: str, version: int, current: int) -> None:
        with self._tx():
            self._db.execute("INSERT INTO processed VALUES (?, ?, 'stale')", (event_id, version))
            self.audit(event_id, "stale", f"{document_id}@{version} behind {current}")

    def dead_letter(self, event_id: str | None, raw: str, reason: str, attempts: int) -> None:
        with self._tx():
            if event_id is not None:  # a newer failure supersedes older open entries
                self._db.execute(
                    "UPDATE dead_letters SET resolved = 1 WHERE event_id = ?", (event_id,)
                )
            self._db.execute(
                "INSERT INTO dead_letters (event_id, raw, reason, attempts) VALUES (?, ?, ?, ?)",
                (event_id, raw, reason, attempts),
            )
            self.audit(event_id, "dead_lettered", reason)

    def resolve_dead_letters(self, event_id: str) -> None:
        self._db.execute("UPDATE dead_letters SET resolved = 1 WHERE event_id = ?", (event_id,))

    def open_dead_letters(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT event_id, reason, attempts FROM dead_letters WHERE resolved = 0 ORDER BY seq"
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
