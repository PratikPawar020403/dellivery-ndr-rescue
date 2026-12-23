"""SQLite storage layer for write intents, conversations, messages, and events.
Never stores TMS API keys."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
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


@dataclass
class Conversation:
    cid: str
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    state: str
    mode: str
    language: str
    city: str = ""
    customer_name: str = ""
    opted_out: bool = False
    rto_confirmed: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0
    resolved_at: float | None = None
    last_customer_at: float | None = None
    reminder_sent_at: float | None = None
    pending_action: str | None = None
    pending_payload: dict[str, Any] | None = None
    draft: dict[str, Any] = field(default_factory=dict)
    refused_once: bool = False
    resolved_action: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    needs_attention: bool = False
    unhelpful_streak: int = 0
    operator: str | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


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

                CREATE TABLE IF NOT EXISTS conversations (
                    cid TEXT PRIMARY KEY,
                    ndr_id TEXT UNIQUE NOT NULL,
                    awb TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    state TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    language TEXT NOT NULL,
                    city TEXT NOT NULL DEFAULT '',
                    customer_name TEXT NOT NULL DEFAULT '',
                    opted_out INTEGER NOT NULL DEFAULT 0,
                    rto_confirmed INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    resolved_at REAL,
                    last_customer_at REAL,
                    reminder_sent_at REAL,
                    pending_action TEXT,
                    pending_payload TEXT,
                    draft TEXT NOT NULL DEFAULT '{}',
                    refused_once INTEGER NOT NULL DEFAULT 0,
                    resolved_action TEXT,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    needs_attention INTEGER NOT NULL DEFAULT 0,
                    unhelpful_streak INTEGER NOT NULL DEFAULT 0,
                    operator TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_conversations_awb ON conversations (awb);

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cid TEXT NOT NULL,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_cid ON messages (cid);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cid TEXT NOT NULL,
                    at REAL NOT NULL,
                    type TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_cid ON events (cid);
                """
            )
            self._conn.commit()

    # ---- write_intents ------------------------------------------------------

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
            if row is not None:
                return True
            row2 = self._conn.execute(
                "SELECT 1 FROM conversations WHERE awb = ? AND (opted_out = 1 OR rto_confirmed = 1) LIMIT 1",
                (awb,),
            ).fetchone()
        return row2 is not None

    def count_mismatches(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM write_intents WHERE status = 'MISMATCH'"
            ).fetchone()
        return int(row["cnt"]) if row else 0

    # ---- conversations, messages, events ------------------------------------

    def _row_to_conversation(self, row: sqlite3.Row, load_children: bool = True) -> Conversation:
        cid = row["cid"]
        msgs: list[dict[str, Any]] = []
        evts: list[dict[str, Any]] = []
        if load_children:
            msg_rows = self._conn.execute(
                "SELECT role, text, at FROM messages WHERE cid = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
            msgs = [{"role": r["role"], "text": r["text"], "at": r["at"]} for r in msg_rows]
            evt_rows = self._conn.execute(
                "SELECT at, type, detail FROM events WHERE cid = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
            evts = [{"at": r["at"], "type": r["type"], "detail": r["detail"]} for r in evt_rows]
        return Conversation(
            cid=cid,
            ndr_id=row["ndr_id"],
            awb=row["awb"],
            brand=row["brand"],
            reason_code=row["reason_code"],
            state=row["state"],
            mode=row["mode"],
            language=row["language"],
            city=row["city"],
            customer_name=row["customer_name"],
            opted_out=bool(row["opted_out"]),
            rto_confirmed=bool(row["rto_confirmed"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            resolved_at=row["resolved_at"],
            last_customer_at=row["last_customer_at"],
            reminder_sent_at=row["reminder_sent_at"],
            pending_action=row["pending_action"],
            pending_payload=json.loads(row["pending_payload"]) if row["pending_payload"] else None,
            draft=json.loads(row["draft"]) if row["draft"] else {},
            refused_once=bool(row["refused_once"]),
            resolved_action=row["resolved_action"],
            input_tokens=int(row["input_tokens"]),
            output_tokens=int(row["output_tokens"]),
            needs_attention=bool(row["needs_attention"]),
            unhelpful_streak=int(row["unhelpful_streak"]) if "unhelpful_streak" in row.keys() else 0,
            operator=row["operator"],
            messages=msgs,
            events=evts,
        )

    def create_conversation(self, conv: Conversation) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO conversations (
                    cid, ndr_id, awb, brand, reason_code, state, mode, language,
                    city, customer_name, opted_out, rto_confirmed, created_at, updated_at,
                    resolved_at, last_customer_at, reminder_sent_at, pending_action, pending_payload,
                    draft, refused_once, resolved_action, input_tokens, output_tokens, needs_attention, unhelpful_streak, operator
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conv.cid, conv.ndr_id, conv.awb, conv.brand, conv.reason_code,
                    conv.state, conv.mode, conv.language, conv.city, conv.customer_name,
                    int(conv.opted_out), int(conv.rto_confirmed), conv.created_at, conv.updated_at,
                    conv.resolved_at, conv.last_customer_at, conv.reminder_sent_at,
                    conv.pending_action,
                    json.dumps(conv.pending_payload) if conv.pending_payload is not None else None,
                    json.dumps(conv.draft or {}),
                    int(conv.refused_once), conv.resolved_action,
                    conv.input_tokens, conv.output_tokens, int(conv.needs_attention), conv.unhelpful_streak, conv.operator,
                ),
            )
            self._conn.commit()

    def update_conversation(self, cid: str, **fields: Any) -> None:
        if not fields:
            return
        cols: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k in ("opted_out", "rto_confirmed", "refused_once", "needs_attention"):
                v = int(bool(v))
            elif k == "pending_payload":
                v = json.dumps(v) if v is not None else None
            elif k == "draft":
                v = json.dumps(v or {})
            cols.append(f"{k} = ?")
            vals.append(v)
        vals.append(cid)
        with self._lock:
            self._conn.execute(f"UPDATE conversations SET {', '.join(cols)} WHERE cid = ?", vals)
            self._conn.commit()

    def get_conversation(self, cid: str) -> Conversation | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM conversations WHERE cid = ?", (cid,)).fetchone()
            if row is None:
                return None
            return self._row_to_conversation(row, load_children=True)

    def get_conversation_by_ndr_id(self, ndr_id: str) -> Conversation | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM conversations WHERE ndr_id = ?", (ndr_id,)).fetchone()
            if row is None:
                return None
            return self._row_to_conversation(row, load_children=True)

    def list_conversations(self, **filters: Any) -> list[Conversation]:
        clauses: list[str] = []
        vals: list[Any] = []
        mapping = {
            "status": "state",
            "state": "state",
            "reason_code": "reason_code",
            "brand": "brand",
            "language": "language",
            "mode": "mode",
        }
        for k, v in filters.items():
            if v is None or v == "":
                continue
            if k == "needs_attention":
                clauses.append("needs_attention = ?")
                vals.append(1 if str(v).lower() in ("1", "true", "yes") else 0)
            elif k in mapping:
                clauses.append(f"{mapping[k]} = ?")
                vals.append(v)
        sql = "SELECT * FROM conversations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, vals).fetchall()
            return [self._row_to_conversation(r, load_children=True) for r in rows]

    def add_message(self, cid: str, role: str, text: str, at: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (cid, role, text, at) VALUES (?, ?, ?, ?)",
                (cid, role, text, at),
            )
            self._conn.commit()

    def add_event(self, cid: str, at: float, event_type: str, detail: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (cid, at, type, detail) VALUES (?, ?, ?, ?)",
                (cid, at, event_type, detail),
            )
            self._conn.commit()
