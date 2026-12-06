"""
Central configuration for FinQuery.
Loaded once at startup from .env (or environment variables).
"""
from enum import Enum
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class WarehouseBackend(str, Enum):
    DUCKDB = "duckdb"
    BIGQUERY = "bigquery"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- LLM & Model Tiering (Free-Tier Multi-Provider Failover) ---
    gemini_api_key: str = Field("", description="Google Gemini API key (free tier)")
    gemini_model: str = Field("gemini-3.1-flash-lite", description="Default/fast Gemini model")
    gemini_fast_model: str = Field("gemini-3.1-flash-lite", description="Fast tier for intent & report")
    gemini_reasoning_model: str = Field("gemini-3.7-flash", description="Reasoning tier for SQL gen")

    # Optional free-tier failover providers
    groq_api_key: str | None = Field(None, description="Groq API key (free tier failover)")
    groq_fast_model: str = Field("llama-3.1-8b-instant")
    groq_reasoning_model: str = Field("llama-3.3-70b-versatile")

    openrouter_api_key: str | None = Field(None, description="OpenRouter API key (:free models)")
    openrouter_fast_model: str = Field("meta-llama/llama-3.1-8b-instruct:free")
    openrouter_reasoning_model: str = Field("meta-llama/llama-3.3-70b-instruct:free")

    # --- Schema RAG & Semantic Caching ---
    schema_top_k: int = Field(3, description="Top-k tables retrieved per query")
    semantic_cache_enabled: bool = Field(True)
    semantic_cache_ttl_seconds: int = Field(3600)
    semantic_cache_threshold: float = Field(0.88)
    redis_url: str | None = Field(None, description="Optional Redis URL; defaults to SQLite")

    # --- Warehouse ---
    warehouse_backend: WarehouseBackend = Field(WarehouseBackend.DUCKDB)
    duckdb_path: Path = Field(Path("./data/finquery.duckdb"))

    # --- BigQuery (optional) ---
    google_application_credentials: str | None = Field(None)
    bq_project_id: str | None = Field(None)
    bq_dataset: str = Field("finquery_banking")
    bq_max_bytes_billed: int = Field(1_073_741_824)  # 1 GB

    # --- API ---
    api_base_url: str = Field("http://localhost:8000")
    api_max_retries: int = Field(2, description="Max SQL self-correction retries")


# Singleton — import settings from here everywhere
settings = Settings()
