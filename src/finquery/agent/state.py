"""
Agent State — LangGraph TypedDict
-----------------------------------
AgentState is the single shared mutable object that flows through every node
in the LangGraph StateGraph.  Keeping state explicit (instead of hidden in
class attributes) makes the agent's decision flow easy to inspect, debug, and
test at each step.
"""
from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """
    LangGraph agent state.  Every node reads from and writes to this TypedDict.

    Key fields:
      messages         - Full conversation history (Human + AI turns).
                         Uses LangGraph's add_messages reducer for safe appending.
      session_id       - Stable browser session identifier for multi-turn memory.
      intent           - Latest intent assessment: "clear" | "ambiguous" | "out_of_scope"
      clarifying_questions - Questions the agent needs the user to answer.
      suggested_options    - Quick-reply chip options for the UI.
      sql              - LLM-generated SQL string (before guardrail transform).
      tables_used      - Tables the LLM said it referenced.
      guardrail_error  - Rejection reason from SQL validator (if any).
      execution_error  - DB error from the warehouse (if any).
      retry_count      - Number of SQL self-correction attempts so far.
      query_result     - Raw result rows + metadata from the warehouse.
      report           - Final structured Executive Report dict.
    """
    messages: Annotated[list[BaseMessage], add_messages]
    session_id: str
    intent: str
    clarifying_questions: list[str]
    suggested_options: list[str]
    sql: str
    tables_used: list[str]
    guardrail_error: str
    execution_error: str
    retry_count: int
    query_result: dict
    report: dict
