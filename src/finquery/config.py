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

    # --- LLM ---
    gemini_api_key: str = Field(..., description="Google Gemini API key")
    gemini_model: str = Field("gemini-3.1-flash-lite", description="Gemini model name")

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
