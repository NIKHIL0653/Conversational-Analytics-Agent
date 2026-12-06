"""Tests for Model Tiering & Multi-Provider Free-Tier Failover."""
from unittest.mock import patch

import pytest

from finquery.agent.llm_router import (
    ModelTier,
    _build_candidates,
    get_routing_summary,
    get_structured_llm,
)
from finquery.agent.schemas import IntentAssessment, SQLPlan


class TestLLMRouter:
    def test_fast_vs_reasoning_tier_models(self):
        with (
            patch("finquery.agent.llm_router.settings.gemini_api_key", "AIzaTestKey"),
            patch("finquery.agent.llm_router.settings.gemini_fast_model", "gemini-3.1-flash-lite"),
            patch("finquery.agent.llm_router.settings.gemini_reasoning_model", "gemini-3.7-flash"),
            patch("finquery.agent.llm_router.settings.groq_api_key", None),
            patch("finquery.agent.llm_router.settings.openrouter_api_key", None),
        ):
            fast = _build_candidates(ModelTier.FAST)
            reasoning = _build_candidates(ModelTier.REASONING)
            assert fast[0].model == "gemini-3.1-flash-lite"
            assert reasoning[0].model == "gemini-3.7-flash"

    def test_multi_provider_failover_chain(self):
        with (
            patch("finquery.agent.llm_router.settings.gemini_api_key", "AIzaTestKey"),
            patch("finquery.agent.llm_router.settings.groq_api_key", "gsk_test"),
            patch("finquery.agent.llm_router.settings.openrouter_api_key", "sk-or-test"),
        ):
            summary = get_routing_summary()
            assert summary["active_providers"] == ["gemini", "groq", "openrouter"]
            runnable = get_structured_llm(SQLPlan, tier=ModelTier.REASONING)
            assert runnable is not None
            fast_runnable = get_structured_llm(IntentAssessment, tier=ModelTier.FAST)
            assert fast_runnable is not None

    def test_no_provider_raises_clear_error(self):
        with (
            patch("finquery.agent.llm_router.settings.gemini_api_key", ""),
            patch("finquery.agent.llm_router.settings.groq_api_key", None),
            patch("finquery.agent.llm_router.settings.openrouter_api_key", None),
        ):
            with pytest.raises(ValueError, match="No LLM provider configured"):
                _build_candidates(ModelTier.FAST)
