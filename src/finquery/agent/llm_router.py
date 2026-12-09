"""
LLM Router — Model Tiering & Free-Tier Failover (Gemini + NVIDIA NIM)
---------------------------------------------------------------------
Routes each LangGraph step to an appropriately sized free-tier model and
fails over automatically between Google Gemini and NVIDIA NIM (Nemotron 3.5):

  ModelTier.FAST (small/fast)
    - Used for: assess_intent, synthesize_report, and simple single-metric SQL
    - Primary:  Gemini  (gemini-3.1-flash-lite → gemini-3.5-flash-lite)
    - Failover: NVIDIA  (nvidia/nemotron-3.5-lightning-30b-a3b)

  ModelTier.REASONING (medium/large)
    - Used for: complex analytical SQL generation & self-correction retries
    - Primary:  Gemini  (gemini-3.7-flash → gemini-3.5-flash → gemini-3.1-flash-lite)
    - Failover: NVIDIA  (nvidia/nemotron-3.5-super-vl-120b-a12b)
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI

from finquery.config import settings

_COMPLEX_SQL_KEYWORDS = {
    "average", "avg", "between", "branch", "by", "compare", "comparison",
    "delinquency", "delinquent", "exposure", "growth", "monthly", "npl",
    "per", "quarterly", "rate", "ratio", "region", "segment", "top",
    "trend", "versus", "vs", "yearly",
}


class ModelTier(str, Enum):
    FAST = "fast"
    REASONING = "reasoning"


def select_sql_tier(query: str, retry_count: int = 0) -> ModelTier:
    """
    Route SQL generation to FAST for simple lookups or REASONING for
    multi-dimensional analytics and self-correction retries.
    """
    if retry_count > 0:
        return ModelTier.REASONING
    tokens = set(re.findall(r"[a-z0-9_]+", query.lower()))
    if tokens & _COMPLEX_SQL_KEYWORDS:
        return ModelTier.REASONING
    return ModelTier.FAST


def _is_valid_key(key: str | None) -> bool:
    if not key:
        return False
    cleaned = key.strip()
    return bool(cleaned) and not cleaned.startswith("your-")


def _gemini_models_for_tier(tier: ModelTier) -> list[str]:
    if tier == ModelTier.REASONING:
        raw = [settings.gemini_reasoning_model, "gemini-3.5-flash", settings.gemini_fast_model]
    else:
        raw = [settings.gemini_fast_model, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

    seen: set[str] = set()
    ordered: list[str] = []
    for m in raw:
        if m and m not in seen:
            seen.add(m)
            ordered.append(m)
    return ordered


_LLM_TIMEOUT_SECONDS = 12


def _build_candidates(tier: ModelTier) -> list[Any]:
    candidates: list[Any] = []

    # 1. Google Gemini (Primary free tier)
    if _is_valid_key(settings.gemini_api_key):
        for model_name in _gemini_models_for_tier(tier):
            candidates.append(
                ChatGoogleGenerativeAI(
                    model=model_name,
                    google_api_key=settings.gemini_api_key,
                    temperature=0,
                    max_retries=0,
                    timeout=_LLM_TIMEOUT_SECONDS,
                )
            )

    # 2. NVIDIA NIM (Free-tier Nemotron failover via OpenAI-compatible endpoint)
    if _is_valid_key(settings.nvidia_api_key):
        from langchain_openai import ChatOpenAI

        nvidia_model = (
            settings.nvidia_reasoning_model
            if tier == ModelTier.REASONING
            else settings.nvidia_fast_model
        )
        candidates.append(
            ChatOpenAI(
                model=nvidia_model,
                api_key=settings.nvidia_api_key,
                base_url=settings.nvidia_base_url,
                temperature=0,
                max_retries=0,
                timeout=_LLM_TIMEOUT_SECONDS,
            )
        )

    if not candidates:
        raise ValueError(
            "No LLM provider configured. Set GEMINI_API_KEY or NVIDIA_API_KEY in .env."
        )

    return candidates


def get_structured_llm(schema: type, tier: ModelTier = ModelTier.FAST) -> Any:
    """
    Build a structured-output runnable for `tier` with automatic
    multi-model & cross-provider failover.
    """
    candidates = _build_candidates(tier)
    structured = [llm.with_structured_output(schema) for llm in candidates]
    if len(structured) == 1:
        return structured[0]
    return structured[0].with_fallbacks(structured[1:])


def get_routing_summary() -> dict[str, Any]:
    """Return active free-tier providers & model tiers (safe for /health)."""
    providers: list[str] = []
    if _is_valid_key(settings.gemini_api_key):
        providers.append("gemini")
    if _is_valid_key(settings.nvidia_api_key):
        providers.append("nvidia")

    return {
        "active_providers": providers,
        "tiers": {
            "fast": {
                "gemini": settings.gemini_fast_model,
                "nvidia": settings.nvidia_fast_model,
            },
            "reasoning": {
                "gemini": settings.gemini_reasoning_model,
                "nvidia": settings.nvidia_reasoning_model,
            },
        },
    }
