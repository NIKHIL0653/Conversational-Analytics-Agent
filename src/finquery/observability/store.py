"""
Audit & Session Store — SQLite backed
--------------------------------------
Two responsibilities:
  1. Session history: persistent conversation messages per session_id
     (supplements LangGraph's in-memory MemorySaver for the API layer).
  2. Audit log: every query attempt is recorded with its outcome, SQL,
     guardrail result, row count, and latency.

Using plain SQLite (via stdlib `sqlite3`) keeps the dependency footprint
minimal and makes the audit trail easy to demonstrate in interviews.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DB_PATH = Path("./data/finquery_audit.db")

CREATE_SESSIONS = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,  -- 'user' or 'assistant'
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);"""

CREATE_AUDIT = """
CREATE TABLE IF NOT EXISTS audit_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    user_prompt     TEXT NOT NULL,
    status          TEXT NOT NULL,  -- 'completed' | 'clarification_needed' | 'blocked' | 'error'
    sql_generated   TEXT,
    guardrail_pass  INTEGER,        -- 1=pass, 0=fail, NULL=not reached
    row_count       INTEGER,
    latency_ms      REAL,
    created_at      TEXT NOT NULL
);"""


@contextmanager
def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    try:
        con.execute(CREATE_SESSIONS)
        con.execute(CREATE_AUDIT)
        con.commit()
        yield con
        con.commit()
    finally:
        con.close()


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ── Session history ──────────────────────────────────────────────────────────

def append_message(session_id: str, role: str, content: str) -> None:
    with _db() as con:
        con.execute(
            "INSERT INTO sessions (session_id, role, content, created_at) VALUES (?,?,?,?)",
            (session_id, role, content, _now()),
        )


def get_history(session_id: str) -> list[dict[str, str]]:
    with _db() as con:
        rows = con.execute(
            "SELECT role, content, created_at FROM sessions WHERE session_id=? ORDER BY rowid",
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


# ── Audit log ────────────────────────────────────────────────────────────────

def log_query(
    session_id: str,
    user_prompt: str,
    status: str,
    sql_generated: str | None = None,
    guardrail_pass: bool | None = None,
    row_count: int | None = None,
    latency_ms: float | None = None,
) -> None:
    gp = None if guardrail_pass is None else int(guardrail_pass)
    with _db() as con:
        con.execute(
            """INSERT INTO audit_logs
               (session_id, user_prompt, status, sql_generated, guardrail_pass, row_count, latency_ms, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (session_id, user_prompt, status, sql_generated, gp, row_count, latency_ms, _now()),
        )


def get_audit_logs(limit: int = 50) -> list[dict[str, Any]]:
    with _db() as con:
        rows = con.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]
