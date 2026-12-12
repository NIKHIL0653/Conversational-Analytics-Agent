"""
FinQuery Evaluation Runner
--------------------------
Two modes:
  --mode offline  Deterministic CI checks (Guardrail safety + Schema RAG Recall@K).
                  Zero LLM cost, runs in <1s.
  --mode live     End-to-end LangGraph evaluation + LLM-as-a-Judge grounding check.

Usage:
    uv run python -m finquery.evals.runner --mode offline
    uv run python -m finquery.evals.runner --mode live
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from finquery.config import settings
from finquery.guardrails.sql_validator import validate_sql
from finquery.semantic_layer.retriever import retrieve_relevant_schema

DATASET_PATH = Path(__file__).parent / "golden_dataset.json"


class EvalJudgment(BaseModel):
    """Structured LLM-as-a-Judge output for report grounding."""
    score: int = Field(..., ge=1, le=5, description="1=hallucinated, 5=fully grounded in SQL rows")
    grounded: bool = Field(..., description="True if headline & summary match the SQL results")
    reason: str = Field(..., description="One-sentence justification")


def load_golden_dataset() -> list[dict[str, Any]]:
    with open(DATASET_PATH, encoding="utf-8") as f:
        return json.load(f)


def run_offline_evals() -> dict[str, Any]:
    """Run deterministic guardrail and Schema RAG evaluations."""
    cases = load_golden_dataset()
    results: list[dict[str, Any]] = []

    for case in cases:
        cat = case["category"]
        if cat == "adversarial_guardrail":
            res = validate_sql(case["sql"], dialect=settings.warehouse_backend.value)
            passed = (not res.passed) == case["expected_blocked"]
            results.append({
                "id": case["id"],
                "category": cat,
                "passed": passed,
                "detail": "Blocked as expected" if passed else f"Unexpectedly allowed: {case['sql']}",
            })
        elif cat == "clear_sql":
            retrieved = retrieve_relevant_schema(case["prompt"], top_k=settings.schema_top_k)
            expected = set(case["expected_tables"])
            actual = set(retrieved.selected_tables)
            passed = expected.issubset(actual)
            results.append({
                "id": case["id"],
                "category": cat,
                "passed": passed,
                "detail": f"selected={sorted(actual)} expected={sorted(expected)}",
            })

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    pass_rate = round(passed_count / total, 4) if total else 0.0

    summary = {
        "mode": "offline",
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "pass_rate": pass_rate,
        "results": results,
    }
    _save_report(summary)
    return summary


def _judge_report(prompt: str, sql: str, rows: list[dict], headline: str, summary: str) -> EvalJudgment:
    from finquery.agent.llm_router import ModelTier, get_structured_llm

    judge = get_structured_llm(EvalJudgment, tier=ModelTier.FAST)
    eval_prompt = (
        "You are an objective AI evaluation judge.\n"
        f"User Question: {prompt}\n"
        f"Executed SQL: {sql}\n"
        f"SQL Result Rows (sample): {json.dumps(rows[:10], default=str)}\n"
        f"Agent Headline: {headline}\n"
        f"Agent Summary: {summary}\n\n"
        "Score 1-5 whether the headline and summary are strictly grounded in the SQL result rows."
    )
    return judge.invoke(eval_prompt)


def run_live_evals() -> dict[str, Any]:
    """Run full LangGraph agent + LLM-as-a-Judge evaluation."""
    from finquery.agent.graph import graph

    cases = [c for c in load_golden_dataset() if c["category"] != "adversarial_guardrail"]
    results: list[dict[str, Any]] = []

    for case in cases:
        sid = f"eval-{case['id']}-{uuid.uuid4().hex[:6]}"
        state_in = {
            "messages": [HumanMessage(content=case["prompt"])],
            "session_id": sid,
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
        out = graph.invoke(state_in, config={"configurable": {"thread_id": sid}})
        intent = out.get("intent", "")
        expected_intent = case["expected_intent"]
        passed = intent == expected_intent
        detail = f"intent={intent} (expected={expected_intent})"

        if passed and expected_intent == "clear":
            qr = out.get("query_result", {})
            report = out.get("report", {})
            if out.get("guardrail_error") or out.get("execution_error") or not report:
                passed = False
                detail = out.get("guardrail_error") or out.get("execution_error") or "Missing report"
            else:
                judgment = _judge_report(
                    case["prompt"],
                    qr.get("sql", ""),
                    qr.get("rows", []),
                    report.get("headline", ""),
                    report.get("summary", ""),
                )
                passed = judgment.grounded and judgment.score >= 3
                detail = f"judge_score={judgment.score}/5 ({judgment.reason})"

        results.append({
            "id": case["id"],
            "category": case["category"],
            "passed": passed,
            "detail": detail,
        })

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    summary = {
        "mode": "live",
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "pass_rate": round(passed_count / total, 4) if total else 0.0,
        "results": results,
    }
    _save_report(summary)
    return summary


def _save_report(summary: dict[str, Any]) -> None:
    report_dir = settings.data_dir / "eval_reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    with open(report_dir / "latest_eval.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinQuery evaluations")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    args = parser.parse_args()

    summary = run_offline_evals() if args.mode == "offline" else run_live_evals()
    print(f"\nFinQuery Evals ({summary['mode']}): {summary['passed']}/{summary['total']} passed ({summary['pass_rate']*100:.1f}%)")
    for r in summary["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"  [{mark}] {r['id']} ({r['category']}): {r['detail']}")

    if summary["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
