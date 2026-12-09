"""
LangGraph StateGraph — FinQuery Agent
--------------------------------------
Compiled LangGraph StateGraph implementing the conversational analytics pipeline:

  Nodes:
    plan_or_clarify   — Single LLM call to classify intent AND generate SQL when clear
                        (falls back to SQLPlan repair on self-correction retries)
    ask_clarification — Pause and return clarifying questions to the UI (HITL)
    out_of_scope      — Return polite guidance for non-banking questions
    validate_sql      — sqlglot AST Guardrail; routes to retry or execute
    execute_sql       — Run validated SQL against DuckDB / BigQuery
    increment_retry   — Bounded retry counter before self-correction
    synthesize_report — Deterministic fast summary for small results (<=5 rows),
                        or LLM Executive Report synthesis for larger result sets
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from finquery.agent.llm_router import ModelTier, get_structured_llm, select_sql_tier
from finquery.agent.prompts import (
    generate_sql_prompt,
    plan_or_clarify_prompt,
    synthesize_report_prompt,
)
from finquery.agent.schemas import (
    ChartSpec,
    ChartType,
    ExecutiveReport,
    IntentStatus,
    KeyMetric,
    QueryDecision,
    SQLPlan,
)
from finquery.agent.state import AgentState
from finquery.config import settings
from finquery.guardrails.sql_validator import validate_sql
from finquery.warehouse.factory import get_warehouse


def _conversation_text(state: AgentState) -> str:
    """Render message history as a readable transcript for prompt injection."""
    lines = []
    for msg in state.get("messages", []):
        role = "User" if isinstance(msg, HumanMessage) else "Assistant"
        lines.append(f"{role}: {msg.content}")
    return "\n".join(lines)


def _format_metric_value(val: Any) -> str:
    if isinstance(val, float):
        return f"{val:,.2f}"
    if isinstance(val, int):
        return f"{val:,}"
    return str(val)


# ---------------------------------------------------------------------------
# Node: plan_or_clarify (Single-call Intent + SQL)
# ---------------------------------------------------------------------------

def node_plan_or_clarify(state: AgentState) -> dict[str, Any]:
    previous_error = state.get("guardrail_error", "") or state.get("execution_error", "")
    transcript = _conversation_text(state)

    # Self-correction retry path: repair SQL using the reasoning tier
    if previous_error:
        llm = get_structured_llm(SQLPlan, tier=ModelTier.REASONING)
        plan: SQLPlan = llm.invoke(generate_sql_prompt(transcript, previous_error=previous_error))
        return {
            "intent": IntentStatus.CLEAR.value,
            "sql": plan.sql,
            "tables_used": plan.tables_used,
            "guardrail_error": "",
            "execution_error": "",
            "report": {"sql_explanation": plan.explanation},
        }

    # Initial pass: classify intent + generate SQL in 1 LLM call
    tier = select_sql_tier(transcript, retry_count=0)
    llm = get_structured_llm(QueryDecision, tier=tier)
    decision: QueryDecision = llm.invoke(plan_or_clarify_prompt(transcript))

    if decision.status == IntentStatus.CLEAR and decision.sql_plan:
        return {
            "intent": IntentStatus.CLEAR.value,
            "clarifying_questions": [],
            "suggested_options": [],
            "sql": decision.sql_plan.sql,
            "tables_used": decision.sql_plan.tables_used,
            "guardrail_error": "",
            "execution_error": "",
            "report": {
                "sql_explanation": decision.sql_plan.explanation,
                "reasoning": decision.reasoning,
            },
        }

    return {
        "intent": decision.status.value,
        "clarifying_questions": decision.clarifying_questions,
        "suggested_options": decision.suggested_options,
        "report": {
            "out_of_scope_message": decision.out_of_scope_message,
            "reasoning": decision.reasoning,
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
# Node: validate_sql
# ---------------------------------------------------------------------------

def node_validate_sql(state: AgentState) -> dict[str, Any]:
    sql = state.get("sql", "")
    result = validate_sql(sql, dialect=settings.warehouse_backend.value)
    if result.passed:
        return {"sql": result.safe_sql, "guardrail_error": ""}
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
# Node: increment_retry
# ---------------------------------------------------------------------------

def node_increment_retry(state: AgentState) -> dict[str, Any]:
    return {"retry_count": state.get("retry_count", 0) + 1}


# ---------------------------------------------------------------------------
# Node: synthesize_report
# ---------------------------------------------------------------------------

def _build_fast_report(
    columns: list[str],
    rows: list[dict[str, Any]],
    row_count: int,
    sql_explanation: str,
) -> ExecutiveReport:
    """Deterministic report builder for small result sets (avoids a 2nd LLM call)."""
    metrics: list[KeyMetric] = []
    if row_count == 1 and rows:
        for col in columns[:4]:
            metrics.append(KeyMetric(label=col.replace("_", " ").title(), value=_format_metric_value(rows[0][col])))
    elif rows and len(columns) >= 2:
        label_col, val_col = columns[0], columns[1]
        for r in rows[:4]:
            metrics.append(KeyMetric(label=str(r.get(label_col, "")), value=_format_metric_value(r.get(val_col, ""))))

    headline = (
        f"Retrieved {row_count} {'record' if row_count == 1 else 'records'} from the banking warehouse"
        if row_count > 0
        else "No matching records found"
    )
    summary = sql_explanation or f"Query completed successfully and returned {row_count} rows."

    return ExecutiveReport(
        headline=headline,
        summary=summary,
        key_metrics=metrics,
        chart_spec=ChartSpec(chart_type=ChartType.NONE),
        follow_up_questions=[],
        sql_explanation=sql_explanation,
    )


def node_synthesize_report(state: AgentState) -> dict[str, Any]:
    qr = state.get("query_result", {})
    columns = qr.get("columns", [])
    rows = qr.get("rows", [])
    sql = qr.get("sql", state.get("sql", ""))
    row_count = qr.get("row_count", 0)
    sql_explanation = state.get("report", {}).get("sql_explanation", "")

    # Fast deterministic path for small tables (1 LLM call total end-to-end)
    if row_count <= 5 and len(columns) <= 4:
        report = _build_fast_report(columns, rows, row_count, sql_explanation)
    else:
        preview_rows = rows[:10]
        result_preview = json.dumps(preview_rows, default=str, indent=2)
        llm = get_structured_llm(ExecutiveReport, tier=ModelTier.FAST)
        prompt = synthesize_report_prompt(
            conversation_history=_conversation_text(state),
            sql=sql,
            result_preview=result_preview,
            row_count=row_count,
        )
        report = llm.invoke(prompt)
        if not report.sql_explanation and sql_explanation:
            report.sql_explanation = sql_explanation

    ai_msg = f"**{report.headline}**\n\n{report.summary}"
    return {
        "report": report.model_dump(),
        "messages": [AIMessage(content=ai_msg)],
    }


# ---------------------------------------------------------------------------
# Conditional edge routers
# ---------------------------------------------------------------------------

def route_after_plan(state: AgentState) -> str:
    intent = state.get("intent", "")
    if intent == IntentStatus.AMBIGUOUS.value:
        return "ask_clarification"
    if intent == IntentStatus.OUT_OF_SCOPE.value:
        return "out_of_scope"
    return "validate_sql"


def route_after_validate(state: AgentState) -> str:
    if not state.get("guardrail_error", ""):
        return "execute_sql"
    if state.get("retry_count", 0) < settings.api_max_retries:
        return "increment_retry"
    return END


def route_after_execute(state: AgentState) -> str:
    if not state.get("execution_error", ""):
        return "synthesize_report"
    if state.get("retry_count", 0) < settings.api_max_retries:
        return "increment_retry"
    return END


# ---------------------------------------------------------------------------
# Graph assembly & compilation
# ---------------------------------------------------------------------------

def build_graph() -> Any:
    """Construct and compile the LangGraph StateGraph."""
    workflow = StateGraph(AgentState)

    workflow.add_node("plan_or_clarify", node_plan_or_clarify)
    workflow.add_node("ask_clarification", node_ask_clarification)
    workflow.add_node("out_of_scope", node_out_of_scope)
    workflow.add_node("validate_sql", node_validate_sql)
    workflow.add_node("execute_sql", node_execute_sql)
    workflow.add_node("increment_retry", node_increment_retry)
    workflow.add_node("synthesize_report", node_synthesize_report)

    workflow.set_entry_point("plan_or_clarify")

    workflow.add_conditional_edges("plan_or_clarify", route_after_plan)
    workflow.add_edge("ask_clarification", END)
    workflow.add_edge("out_of_scope", END)
    workflow.add_conditional_edges("validate_sql", route_after_validate)
    workflow.add_conditional_edges("execute_sql", route_after_execute)
    workflow.add_edge("increment_retry", "plan_or_clarify")
    workflow.add_edge("synthesize_report", END)

    return workflow.compile(checkpointer=MemorySaver())


graph = build_graph()
