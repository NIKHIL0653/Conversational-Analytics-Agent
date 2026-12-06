"""
LLM Router — Model Tiering & Free Multi-Provider Failover
----------------------------------------------------------
Right-sizes models per LangGraph node and chains free-tier providers:

  ModelTier.FAST       → assess_intent, synthesize_report
    1. Google Gemini   (gemini-3.1-flash-lite → gemini-3.5-flash-lite)
    2. Groq Free Tier  (llama-3.1-8b-instant)           [if GROQ_API_KEY set]
    3. OpenRouter Free (llama-3.1-8b-instruct:free)     [if OPENROUTER_API_KEY set]

  ModelTier.REASONING  → generate_sql & self-correction retries
    1. Google Gemini   (gemini-3.7-flash → gemini-3.5-flash → gemini-3.1-flash-lite)
    2. Groq Free Tier  (llama-3.3-70b-versatile)        [if GROQ_API_KEY set]
    3. OpenRouter Free (llama-3.3-70b-instruct:free)    [if OPENROUTER_API_KEY set]
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI

from finquery.config import settings


class ModelTier(str, Enum):
    FAST = "fast"
    REASONING = "reasoning"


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
                    max_retries=1,
                )
            )

    # 2. Groq (Free tier failover)
    if _is_valid_key(settings.groq_api_key):
        from langchain_groq import ChatGroq

        groq_model = (
            settings.groq_reasoning_model
            if tier == ModelTier.REASONING
            else settings.groq_fast_model
        )
        candidates.append(
            ChatGroq(
                model=groq_model,
                api_key=settings.groq_api_key,
                temperature=0,
                max_retries=1,
            )
        )

    # 3. OpenRouter (:free models failover)
    if _is_valid_key(settings.openrouter_api_key):
        from langchain_openai import ChatOpenAI

        or_model = (
            settings.openrouter_reasoning_model
            if tier == ModelTier.REASONING
            else settings.openrouter_fast_model
        )
        candidates.append(
            ChatOpenAI(
                model=or_model,
                api_key=settings.openrouter_api_key,
                base_url="https://openrouter.ai/api/v1",
                temperature=0,
                max_retries=1,
            )
        )

    if not candidates:
        raise ValueError(
            "No LLM provider configured. Set GEMINI_API_KEY (or GROQ_API_KEY / OPENROUTER_API_KEY) in .env."
        )

    return candidates


def get_structured_llm(schema: type, tier: ModelTier = ModelTier.FAST) -> Any:
    """
    Build a structured-output runnable for `tier` with automatic
    multi-model & multi-provider failover.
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
    if _is_valid_key(settings.groq_api_key):
        providers.append("groq")
    if _is_valid_key(settings.openrouter_api_key):
        providers.append("openrouter")

    return {
        "active_providers": providers,
        "tiers": {
            "fast": settings.gemini_fast_model,
            "reasoning": settings.gemini_reasoning_model,
        },
    }
