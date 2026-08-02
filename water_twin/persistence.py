"""基于 SQLite 的会商与执行票持久化仓库。"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class LedgerStore:
    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        self._lock = threading.RLock()
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.database, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    meeting_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    scenario TEXT NOT NULL,
                    attendees_json TEXT NOT NULL,
                    conclusion TEXT NOT NULL,
                    scheme_id TEXT NOT NULL,
                    scheme_name TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    forecast_peak REAL NOT NULL,
                    status TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    signed_by TEXT,
                    signed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS execution_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    meeting_id TEXT,
                    scheme_id TEXT NOT NULL,
                    scheme_name TEXT NOT NULL,
                    state TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    current_step INTEGER NOT NULL DEFAULT 0,
                    operator TEXT NOT NULL,
                    reviewer TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(meeting_id) REFERENCES meetings(meeting_id)
                );
                CREATE INDEX IF NOT EXISTS idx_meetings_created_at ON meetings(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_tickets_updated_at ON execution_tickets(updated_at DESC);
                """
            )

    @staticmethod
    def _meeting(row: sqlite3.Row) -> dict[str, Any]:
        payload = dict(row)
        payload["attendees"] = json.loads(payload.pop("attendees_json"))
        return payload

    @staticmethod
    def _ticket(row: sqlite3.Row) -> dict[str, Any]:
        payload = dict(row)
        payload["steps"] = json.loads(payload.pop("steps_json"))
        return payload

    def create_meeting(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO meetings (
                    meeting_id,title,scenario,attendees_json,conclusion,scheme_id,scheme_name,
                    risk_score,forecast_peak,status,created_by,created_at,signed_by,signed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    payload["meeting_id"], payload["title"], payload["scenario"],
                    json.dumps(payload["attendees"], ensure_ascii=False), payload["conclusion"],
                    payload["scheme_id"], payload["scheme_name"], payload["risk_score"],
                    payload["forecast_peak"], payload["status"], payload["created_by"],
                    payload["created_at"], None, None,
                ),
            )
        return self.get_meeting(str(payload["meeting_id"]))

    def get_meeting(self, meeting_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM meetings WHERE meeting_id = ?", (meeting_id,)
            ).fetchone()
        if row is None:
            raise KeyError(meeting_id)
        return self._meeting(row)

    def list_meetings(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM meetings ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 100)),)
            ).fetchall()
        return [self._meeting(row) for row in rows]

    def sign_meeting(self, meeting_id: str, signer: str) -> dict[str, Any]:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connection:
            current = self._connection.execute(
                "SELECT status FROM meetings WHERE meeting_id = ?", (meeting_id,)
            ).fetchone()
            if current is None:
                raise KeyError(meeting_id)
            if current["status"] != "draft":
                raise RuntimeError("会商记录已签发")
            self._connection.execute(
                "UPDATE meetings SET status='signed', signed_by=?, signed_at=? WHERE meeting_id=?",
                (signer, now, meeting_id),
            )
        return self.get_meeting(meeting_id)

    def create_ticket(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO execution_tickets (
                    ticket_id,meeting_id,scheme_id,scheme_name,state,steps_json,current_step,
                    operator,reviewer,created_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    payload["ticket_id"], payload.get("meeting_id"), payload["scheme_id"],
                    payload["scheme_name"], payload["state"],
                    json.dumps(payload["steps"], ensure_ascii=False), payload.get("current_step", 0),
                    payload["operator"], payload.get("reviewer"), payload["created_at"], payload["updated_at"],
                ),
            )
        return self.get_ticket(str(payload["ticket_id"]))

    def get_ticket(self, ticket_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM execution_tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
        if row is None:
            raise KeyError(ticket_id)
        return self._ticket(row)

    def list_tickets(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM execution_tickets ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 100)),)
            ).fetchall()
        return [self._ticket(row) for row in rows]

    def transition_ticket(
        self,
        ticket_id: str,
        state: str,
        operator: str,
        current_step: int | None = None,
    ) -> dict[str, Any]:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connection:
            ticket = self.get_ticket(ticket_id)
            step = ticket["current_step"] if current_step is None else current_step
            reviewer = operator if state == "reviewed" else ticket.get("reviewer")
            self._connection.execute(
                "UPDATE execution_tickets SET state=?,current_step=?,reviewer=?,updated_at=? WHERE ticket_id=?",
                (state, step, reviewer, now, ticket_id),
            )
        return self.get_ticket(ticket_id)

    def close(self) -> None:
        with self._lock:
            self._connection.close()
