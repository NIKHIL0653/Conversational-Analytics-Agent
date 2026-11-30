"""
Semantic Layer Loader
---------------------
Reads catalog.yaml and exposes structured Pydantic models + helper methods
used by the LangGraph agent to ground every LLM prompt in real schema metadata.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

CATALOG_PATH = Path(__file__).parent / "catalog.yaml"


# ---------------------------------------------------------------------------
# Pydantic models mirroring catalog.yaml structure
# ---------------------------------------------------------------------------


class ColumnSpec(BaseModel):
    name: str
    type: str
    description: str
    primary_key: bool = False
    pii: bool = False


class TableSpec(BaseModel):
    name: str
    description: str
    allowed: bool = True
    columns: list[ColumnSpec] = Field(default_factory=list)

    @property
    def pii_columns(self) -> set[str]:
        return {c.name for c in self.columns if c.pii}

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


class MetricSpec(BaseModel):
    name: str
    description: str
    sql_template: str


class Catalog(BaseModel):
    tables: list[TableSpec]
    metrics: list[MetricSpec]

    # --- Convenience accessors ---

    @property
    def allowed_tables(self) -> set[str]:
        return {t.name for t in self.tables if t.allowed}

    @property
    def all_pii_columns(self) -> dict[str, set[str]]:
        """Returns {table_name: {pii_col, ...}} for all tables."""
        return {t.name: t.pii_columns for t in self.tables if t.pii_columns}

    def get_table(self, name: str) -> TableSpec | None:
        return next((t for t in self.tables if t.name == name), None)

    def format_schema_context(self) -> str:
        """
        Renders a compact, LLM-friendly schema summary.
        Included verbatim in every LLM prompt to ground SQL generation.
        """
        lines: list[str] = ["### DATABASE SCHEMA (Banking Data Warehouse)", ""]

        for table in self.tables:
            lines.append(f"**Table: {table.name}**")
            lines.append(f"Description: {table.description.strip()}")
            lines.append("Columns:")
            for col in table.columns:
                pii_note = " ⚠️ PII" if col.pii else ""
                pk_note = " (PK)" if col.primary_key else ""
                lines.append(f"  - {col.name} ({col.type}){pk_note}{pii_note}: {col.description}")
            lines.append("")

        lines.append("### BUSINESS METRICS / KPI DEFINITIONS")
        for metric in self.metrics:
            lines.append(f"**{metric.name}**: {metric.description.strip()}")
            lines.append(f"  SQL: `{metric.sql_template.strip()}`")
        lines.append("")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Cached loader — parse catalog.yaml exactly once per process
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    with open(CATALOG_PATH, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return Catalog(**raw)
