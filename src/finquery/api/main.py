"""
FastAPI Application — FinQuery API
------------------------------------
Minimal, well-documented REST API that:
  - Receives chat messages from the Streamlit frontend
  - Runs the LangGraph agent graph per session
  - Returns structured responses (clarification or executive report)
  - Exposes audit logs and schema metadata for the UI sidebars

All endpoints return JSON.  OpenAPI docs are auto-generated at /docs.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from finquery.agent.graph import graph
from finquery.config import settings
from finquery.observability.store import append_message, get_audit_logs, get_history, log_query
from finquery.semantic_layer.loader import load_catalog
from finquery.warehouse.factory import get_warehouse

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(
    title="FinQuery API",
    description="Enterprise conversational analytics agent for financial banking.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    session_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Stable session ID for multi-turn conversations.",
    )
    message: str = Field(..., description="User's plain-English question.")


class KeyMetricOut(BaseModel):
    label: str
    value: str
    delta: str = ""


class ChartSpecOut(BaseModel):
    chart_type: str
    x_col: str = ""
    y_col: str = ""
    title: str = ""


class ChatResponse(BaseModel):
    session_id: str
    status: str           # "completed" | "clarification_needed" | "blocked" | "error" | "out_of_scope"
    # Populated when status == "clarification_needed"
    clarifying_questions: list[str] = []
    suggested_options: list[str] = []
    # Populated when status == "completed"
    headline: str = ""
    summary: str = ""
    key_metrics: list[KeyMetricOut] = []
    chart_spec: ChartSpecOut | None = None
    follow_up_questions: list[str] = []
    sql: str = ""
    sql_explanation: str = ""
    columns: list[str] = []
    rows: list[dict] = []
    row_count: int = 0
    execution_time_ms: float = 0.0
    # Populated on error/blocked
    error_message: str = ""
    latency_ms: float = 0.0


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def _is_llm_configured() -> bool:
    key = (settings.gemini_api_key or "").strip()
    return bool(key) and key != "your-gemini-api-key-here"


@app.get("/api/v1/health", tags=["System"])
def health() -> dict[str, Any]:
    """Health check: confirms the API is up and the warehouse is reachable."""
    warehouse = get_warehouse()
    db_ok = warehouse.health_check()
    return {
        "status": "ok" if db_ok else "degraded",
        "warehouse_backend": settings.warehouse_backend.value,
        "warehouse_connected": db_ok,
        "gemini_model": settings.gemini_model,
        "llm_configured": _is_llm_configured(),
    }


@app.get("/api/v1/schema", tags=["Metadata"])
def schema() -> dict[str, Any]:
    """Returns the semantic catalog: tables, columns, KPI definitions."""
    catalog = load_catalog()
    return {
        "tables": [t.model_dump() for t in catalog.tables],
        "metrics": [m.model_dump() for m in catalog.metrics],
    }


@app.get("/api/v1/sessions/{session_id}", tags=["Sessions"])
def session_history(session_id: str) -> dict[str, Any]:
    """Returns the full conversation history for a session."""
    history = get_history(session_id)
    return {"session_id": session_id, "messages": history}


@app.get("/api/v1/audit", tags=["Observability"])
def audit_logs(limit: int = 50) -> dict[str, Any]:
    """Returns recent query audit logs (most recent first)."""
    logs = get_audit_logs(limit=limit)
    return {"logs": logs}


@app.post("/api/v1/chat", response_model=ChatResponse, tags=["Agent"])
def chat(req: ChatRequest) -> ChatResponse:
    """
    Main conversational endpoint.
    
    Runs the LangGraph agent and returns either:
      - Clarifying questions (status=clarification_needed)
      - An executive report + data (status=completed)
      - A blocked/error response
    """
    t0 = time.perf_counter()
    session_id = req.session_id

    # Persist user message to audit store
    append_message(session_id, "user", req.message)

    # Build initial state payload
    config = {"configurable": {"thread_id": session_id}}
    state_input = {
        "messages": [HumanMessage(content=req.message)],
        "session_id": session_id,
        "intent": "",
        "clarifying_questions": [],
        "suggested_options": [],
        "sql": "",
        "tables_used": [],
        "guardrail_error": "",
        "execution_error": "",
        "retry_count": 0,
        "query_result": {},
        "report": {},
    }

    if not _is_llm_configured():
        latency_ms = (time.perf_counter() - t0) * 1000
        msg = (
            "GEMINI_API_KEY is not configured. Open `.env`, replace `your-gemini-api-key-here` "
            "with your key from https://aistudio.google.com/app/apikey, and restart the FastAPI server."
        )
        log_query(session_id, req.message, "error", latency_ms=round(latency_ms, 2))
        return ChatResponse(
            session_id=session_id,
            status="error",
            error_message=msg,
            latency_ms=round(latency_ms, 2),
        )

    try:
        final_state = graph.invoke(state_input, config=config)
    except Exception as e:
        latency_ms = (time.perf_counter() - t0) * 1000
        err_text = str(e)
        if "API_KEY_INVALID" in err_text or "API key not valid" in err_text:
            err_text = (
                "Invalid GEMINI_API_KEY. Please check your key in `.env` "
                "(https://aistudio.google.com/app/apikey) and restart the FastAPI server."
            )
        log_query(session_id, req.message, "error", latency_ms=round(latency_ms, 2))
        return ChatResponse(
            session_id=session_id,
            status="error",
            error_message=err_text,
            latency_ms=round(latency_ms, 2),
        )

    latency_ms = (time.perf_counter() - t0) * 1000
    intent = final_state.get("intent", "")
    report = final_state.get("report", {})
    qr = final_state.get("query_result", {})

    # ── Clarification needed ──────────────────────────────────────────────
    if intent == "ambiguous":
        questions = final_state.get("clarifying_questions", [])
        options = final_state.get("suggested_options", [])
        append_message(
            session_id, "assistant",
            "Clarifying questions: " + "; ".join(questions),
        )
        log_query(session_id, req.message, "clarification_needed", latency_ms=round(latency_ms, 2))
        return ChatResponse(
            session_id=session_id,
            status="clarification_needed",
            clarifying_questions=questions,
            suggested_options=options,
            latency_ms=round(latency_ms, 2),
        )

    # ── Out of scope ──────────────────────────────────────────────────────
    if intent == "out_of_scope":
        log_query(session_id, req.message, "out_of_scope", latency_ms=round(latency_ms, 2))
        return ChatResponse(
            session_id=session_id,
            status="out_of_scope",
            error_message=report.get("out_of_scope_message", ""),
            latency_ms=round(latency_ms, 2),
        )

    # ── Blocked / max retries exhausted ──────────────────────────────────
    guardrail_error = final_state.get("guardrail_error", "")
    exec_error = final_state.get("execution_error", "")
    if guardrail_error or exec_error:
        err = guardrail_error or exec_error
        sql = final_state.get("sql", "")
        log_query(
            session_id, req.message, "blocked",
            sql_generated=sql, guardrail_pass=False, latency_ms=round(latency_ms, 2),
        )
        return ChatResponse(
            session_id=session_id,
            status="blocked",
            sql=sql,
            error_message=err,
            latency_ms=round(latency_ms, 2),
        )

    # ── Completed: executive report ───────────────────────────────────────
    sql = qr.get("sql", final_state.get("sql", ""))
    key_metrics = [KeyMetricOut(**m) for m in report.get("key_metrics", [])]
    cs_raw = report.get("chart_spec", {})
    chart_spec = ChartSpecOut(**cs_raw) if cs_raw else None

    append_message(session_id, "assistant", report.get("headline", ""))
    log_query(
        session_id, req.message, "completed",
        sql_generated=sql, guardrail_pass=True,
        row_count=qr.get("row_count", 0),
        latency_ms=round(latency_ms, 2),
    )

    return ChatResponse(
        session_id=session_id,
        status="completed",
        headline=report.get("headline", ""),
        summary=report.get("summary", ""),
        key_metrics=key_metrics,
        chart_spec=chart_spec,
        follow_up_questions=report.get("follow_up_questions", []),
        sql=sql,
        sql_explanation=report.get("sql_explanation", ""),
        columns=qr.get("columns", []),
        rows=qr.get("rows", []),
        row_count=qr.get("row_count", 0),
        execution_time_ms=qr.get("execution_time_ms", 0.0),
        latency_ms=round(latency_ms, 2),
    )
