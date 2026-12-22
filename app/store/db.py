"""SQLite storage layer for write intents and terminal shipment flags."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class WriteIntent:
    key: str
    awb: str
    action: str
    payload: dict[str, Any]
    status: str
    error_code: str | None
    created_at: float
    updated_at: float


class Database:
    """Thread-safe SQLite database wrapper."""

    def __init__(self, path_or_memory: str = ":memory:") -> None:
        self._path = path_or_memory
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path_or_memory, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS write_intents (
                    key TEXT PRIMARY KEY,
                    awb TEXT NOT NULL,
                    action TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_code TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_write_intents_awb ON write_intents (awb);
                """
            )
            self._conn.commit()

    def save_intent(
        self,
        key: str,
        awb: str,
        action: str,
        payload: dict[str, Any],
        status: str,
        error_code: str | None = None,
        now: float | None = None,
    ) -> None:
        ts = now if now is not None else time.time()
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO write_intents (key, awb, action, payload, status, error_code, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    status = excluded.status,
                    error_code = excluded.error_code,
                    updated_at = excluded.updated_at
                """,
                (key, awb, action, payload_json, status, error_code, ts, ts),
            )
            self._conn.commit()

    def update_intent(
        self,
        key: str,
        status: str,
        error_code: str | None = None,
        now: float | None = None,
    ) -> None:
        ts = now if now is not None else time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE write_intents
                SET status = ?, error_code = ?, updated_at = ?
                WHERE key = ?
                """,
                (status, error_code, ts, key),
            )
            self._conn.commit()

    def get_intent(self, key: str) -> WriteIntent | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT key, awb, action, payload, status, error_code, created_at, updated_at "
                "FROM write_intents WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return WriteIntent(
            key=row["key"],
            awb=row["awb"],
            action=row["action"],
            payload=json.loads(row["payload"]),
            status=row["status"],
            error_code=row["error_code"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_intents_for_payload(self, awb: str, action: str, payload: dict[str, Any]) -> list[WriteIntent]:
        """All intents recorded for the exact (awb, action, canonical payload), oldest first."""
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT key, awb, action, payload, status, error_code, created_at, updated_at
                FROM write_intents
                WHERE awb = ? AND action = ? AND payload = ?
                ORDER BY rowid ASC
                """,
                (awb, action, payload_json),
            ).fetchall()
        return [
            WriteIntent(
                key=row["key"],
                awb=row["awb"],
                action=row["action"],
                payload=json.loads(row["payload"]),
                status=row["status"],
                error_code=row["error_code"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def is_shipment_terminal(self, awb: str) -> bool:
        """True if this shipment already has a confirmed RTO, opt-out, or 409 OPTED_OUT."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM write_intents
                WHERE awb = ?
                  AND (
                    (action IN ('rto', 'opt_out') AND status = 'DONE')
                    OR error_code = 'OPTED_OUT'
                  )
                LIMIT 1
                """,
                (awb,),
            ).fetchone()
        return row is not None
