"""
LangGraph StateGraph — FinQuery Agent
--------------------------------------
This is the heart of the application.  A compiled LangGraph StateGraph defines
the multi-turn conversational analytics pipeline with:

  Nodes:
    assess_intent    — Classify question as clear / ambiguous / out_of_scope
    ask_clarification — Pause and return clarifying questions to the UI (HITL)
    out_of_scope     — Return a polite "can't help with that" response
    generate_sql     — LLM writes SQL grounded in catalog.yaml
    validate_sql     — sqlglot AST Guardrail; routes to retry or execute
    execute_sql      — Run validated SQL against DuckDB / BigQuery
    synthesize_report — LLM writes Executive Report from query results

  Edges (conditional routing):
    After assess_intent  → ask_clarification | out_of_scope | generate_sql
    After validate_sql   → execute_sql (pass) | generate_sql (retry) | END (max retries)
    After execute_sql    → synthesize_report (success) | generate_sql (SQL error retry) | END

  Persistence:
    MemorySaver checkpoint — conversation history survives across API calls
    within the same session_id.
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from finquery.agent.prompts import (
    assess_intent_prompt,
    generate_sql_prompt,
    synthesize_report_prompt,
)
from finquery.agent.schemas import ExecutiveReport, IntentAssessment, IntentStatus, SQLPlan
from finquery.agent.state import AgentState
from finquery.config import settings
from finquery.guardrails.sql_validator import validate_sql
from finquery.warehouse.factory import get_warehouse

# ---------------------------------------------------------------------------
# LLM factory helpers
# ---------------------------------------------------------------------------

_FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.7-flash", "gemini-3.1-flash-lite"]


def _make_llm(model_name: str | None = None) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model_name or settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=0,
        max_retries=1,
    )


def _make_structured_llm(schema: type) -> Any:
    """Create a structured-output runnable with automatic fallback models on 503."""
    primary = _make_llm(settings.gemini_model).with_structured_output(schema)
    fallbacks = [
        _make_llm(m).with_structured_output(schema)
        for m in _FALLBACK_MODELS
        if m != settings.gemini_model
    ]
    return primary.with_fallbacks(fallbacks) if fallbacks else primary


def _conversation_text(state: AgentState) -> str:
    """Render message history as a readable transcript for prompt injection."""
    lines = []
    for msg in state.get("messages", []):
        role = "User" if isinstance(msg, HumanMessage) else "Assistant"
        lines.append(f"{role}: {msg.content}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Node: assess_intent
# ---------------------------------------------------------------------------

def node_assess_intent(state: AgentState) -> dict[str, Any]:
    llm = _make_structured_llm(IntentAssessment)
    prompt = assess_intent_prompt(_conversation_text(state))
    result: IntentAssessment = llm.invoke(prompt)
    return {
        "intent": result.status.value,
        "clarifying_questions": result.clarifying_questions,
        "suggested_options": result.suggested_options,
        "report": {
            "out_of_scope_message": result.out_of_scope_message,
            "reasoning": result.reasoning,
        },
    }


# ---------------------------------------------------------------------------
# Node: ask_clarification (Human-in-the-Loop pause)
# ---------------------------------------------------------------------------

def node_ask_clarification(state: AgentState) -> dict[str, Any]:
    questions = state.get("clarifying_questions", [])
    options = state.get("suggested_options", [])
    reply = "I need a few more details to answer this accurately:\n"
    for i, q in enumerate(questions, 1):
        reply += f"\n{i}. {q}"
    if options:
        reply += "\n\nQuick options: " + " · ".join(f"**{o}**" for o in options)
    return {"messages": [AIMessage(content=reply)]}


# ---------------------------------------------------------------------------
# Node: out_of_scope
# ---------------------------------------------------------------------------

def node_out_of_scope(state: AgentState) -> dict[str, Any]:
    msg = state.get("report", {}).get(
        "out_of_scope_message",
        "I can only answer questions about the bank's data (branches, customers, accounts, transactions, loans). Please try a different question.",
    )
    return {"messages": [AIMessage(content=msg)]}


# ---------------------------------------------------------------------------
# Node: generate_sql
# ---------------------------------------------------------------------------

def node_generate_sql(state: AgentState) -> dict[str, Any]:
    previous_error = state.get("guardrail_error", "") or state.get("execution_error", "")
    llm = _make_structured_llm(SQLPlan)
    prompt = generate_sql_prompt(_conversation_text(state), previous_error=previous_error)
    plan: SQLPlan = llm.invoke(prompt)
    return {
        "sql": plan.sql,
        "tables_used": plan.tables_used,
        "guardrail_error": "",
        "execution_error": "",
    }


# ---------------------------------------------------------------------------
# Node: validate_sql
# ---------------------------------------------------------------------------

def node_validate_sql(state: AgentState) -> dict[str, Any]:
    sql = state.get("sql", "")
    result = validate_sql(sql, dialect="duckdb")
    if result.passed:
        return {"sql": result.safe_sql, "guardrail_error": ""}
    else:
        error_msg = "SQL GUARDRAIL VIOLATION:\n" + "\n".join(f"  - {e}" for e in result.errors)
        return {"guardrail_error": error_msg}


# ---------------------------------------------------------------------------
# Node: execute_sql
# ---------------------------------------------------------------------------

def node_execute_sql(state: AgentState) -> dict[str, Any]:
    sql = state.get("sql", "")
    warehouse = get_warehouse()
    try:
        result = warehouse.execute_query(sql)
        return {
            "query_result": {
                "columns": result.columns,
                "rows": result.rows,
                "row_count": result.row_count,
                "execution_time_ms": result.execution_time_ms,
                "sql": result.sql,
            },
            "execution_error": "",
        }
    except Exception as e:
        return {"execution_error": str(e)}


# ---------------------------------------------------------------------------
# Node: synthesize_report
# ---------------------------------------------------------------------------

def node_synthesize_report(state: AgentState) -> dict[str, Any]:
    qr = state.get("query_result", {})
    rows = qr.get("rows", [])
    sql = qr.get("sql", state.get("sql", ""))
    row_count = qr.get("row_count", 0)
    # Send a preview of the first 10 rows to keep prompt token-efficient
    preview_rows = rows[:10]
    result_preview = json.dumps(preview_rows, default=str, indent=2)

    llm = _make_structured_llm(ExecutiveReport)
    prompt = synthesize_report_prompt(
        conversation_history=_conversation_text(state),
        sql=sql,
        result_preview=result_preview,
        row_count=row_count,
    )
    report: ExecutiveReport = llm.invoke(prompt)

    # Persist the final AI message in the conversation history
    ai_msg = f"**{report.headline}**\n\n{report.summary}"
    return {
        "report": report.model_dump(),
        "messages": [AIMessage(content=ai_msg)],
    }


# ---------------------------------------------------------------------------
# Conditional edge routers
# ---------------------------------------------------------------------------

def route_after_intent(state: AgentState) -> str:
    intent = state.get("intent", "")
    if intent == IntentStatus.AMBIGUOUS.value:
        return "ask_clarification"
    if intent == IntentStatus.OUT_OF_SCOPE.value:
        return "out_of_scope"
    return "generate_sql"


def route_after_validate(state: AgentState) -> str:
    guardrail_error = state.get("guardrail_error", "")
    retry_count = state.get("retry_count", 0)
    if not guardrail_error:
        return "execute_sql"
    if retry_count < settings.api_max_retries:
        return "generate_sql"
    return END


def route_after_execute(state: AgentState) -> str:
    execution_error = state.get("execution_error", "")
    retry_count = state.get("retry_count", 0)
    if not execution_error:
        return "synthesize_report"
    if retry_count < settings.api_max_retries:
        return "generate_sql"
    return END


def increment_retry(state: AgentState) -> dict[str, Any]:
    """Thin pass-through node that bumps the retry counter."""
    return {"retry_count": state.get("retry_count", 0) + 1}


# ---------------------------------------------------------------------------
# Graph assembly & compilation
# ---------------------------------------------------------------------------

def build_graph() -> Any:
    """Construct and compile the LangGraph StateGraph."""
    workflow = StateGraph(AgentState)

    # Register nodes
    workflow.add_node("assess_intent", node_assess_intent)
    workflow.add_node("ask_clarification", node_ask_clarification)
    workflow.add_node("out_of_scope", node_out_of_scope)
    workflow.add_node("generate_sql", node_generate_sql)
    workflow.add_node("validate_sql", node_validate_sql)
    workflow.add_node("execute_sql", node_execute_sql)
    workflow.add_node("synthesize_report", node_synthesize_report)

    # Entry point
    workflow.set_entry_point("assess_intent")

    # Edges
    workflow.add_conditional_edges("assess_intent", route_after_intent)
    workflow.add_edge("ask_clarification", END)
    workflow.add_edge("out_of_scope", END)
    workflow.add_edge("generate_sql", "validate_sql")
    workflow.add_conditional_edges("validate_sql", route_after_validate)
    workflow.add_conditional_edges("execute_sql", route_after_execute)
    workflow.add_edge("synthesize_report", END)

    # Compile with SQLite-backed memory checkpointer for session persistence
    memory = MemorySaver()
    return workflow.compile(checkpointer=memory)


# Module-level compiled graph (singleton)
graph = build_graph()
