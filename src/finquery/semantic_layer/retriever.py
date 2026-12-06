"""
Schema RAG — Prompt & Schema Pruning
------------------------------------
At scale (100+ warehouse tables), dumping the entire semantic catalog into
every LLM prompt wastes input tokens and degrades SQL accuracy.

This lightweight, deterministic retriever scores tables and business metrics
against the user query, expands 1-hop foreign-key join bridges, and formats
only the top-k relevant tables into the prompt context.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from finquery.semantic_layer.loader import Catalog, MetricSpec, TableSpec, load_catalog

# Canonical FK join bridges so pruned schemas remain joinable
_FK_BRIDGES: dict[tuple[str, str], str] = {
    ("branches", "loans"): "customers",
    ("loans", "branches"): "customers",
    ("branches", "accounts"): "customers",
    ("accounts", "branches"): "customers",
    ("branches", "transactions"): "customers",
    ("transactions", "branches"): "customers",
    ("customers", "transactions"): "accounts",
    ("transactions", "customers"): "accounts",
}


def _tokenize(text: str) -> set[str]:
    """Lowercase alphanumeric tokens with naive plural stemming."""
    raw = re.findall(r"[a-z0-9_]+", text.lower())
    tokens: set[str] = set()
    for tok in raw:
        tokens.add(tok)
        if len(tok) > 3 and tok.endswith("ies"):
            tokens.add(tok[:-3] + "y")
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tokens.add(tok[:-1])
    return tokens


@dataclass
class RetrievedSchema:
    tables: list[TableSpec]
    metrics: list[MetricSpec]
    formatted_context: str
    total_tables: int
    selected_tables: list[str]


def _score_table(table: TableSpec, query_tokens: set[str], catalog: Catalog) -> float:
    score = 0.0
    t_tokens = _tokenize(table.name)
    score += 5.0 * len(query_tokens & t_tokens)

    desc_tokens = _tokenize(table.description)
    score += 2.0 * len(query_tokens & desc_tokens)

    table_col_names: set[str] = set()
    for col in table.columns:
        c_tokens = _tokenize(col.name)
        table_col_names.add(col.name.lower())
        score += 3.0 * len(query_tokens & c_tokens)
        score += 1.0 * len(query_tokens & _tokenize(col.description))

    # Boost table if a matching KPI metric uses its columns
    for metric in catalog.metrics:
        m_tokens = _tokenize(metric.name + " " + metric.description)
        if query_tokens & m_tokens:
            sql_tokens = set(re.findall(r"[a-z0-9_]+", metric.sql_template.lower()))
            if sql_tokens & table_col_names:
                score += 4.0

    return score


def _score_metric(metric: MetricSpec, query_tokens: set[str]) -> float:
    m_tokens = _tokenize(metric.name + " " + metric.description)
    return float(len(query_tokens & m_tokens))


def retrieve_relevant_schema(
    query: str,
    top_k: int = 3,
    catalog: Catalog | None = None,
) -> RetrievedSchema:
    """
    Retrieve the top-k most relevant tables (plus FK join bridges) and
    matching KPI definitions for `query`.
    """
    cat = catalog or load_catalog()
    query_tokens = _tokenize(query)

    scored_tables = [
        (t, _score_table(t, query_tokens, cat))
        for t in cat.tables
    ]
    scored_tables.sort(key=lambda item: item[1], reverse=True)

    # If no table matched at all (e.g. "How are we doing?"), keep top_k default tables
    top_tables = [t for t, _ in scored_tables[: max(1, top_k)]]
    selected_names = {t.name for t in top_tables}

    # Expand 1-hop FK bridges if needed to keep selected tables joinable
    names_snapshot = list(selected_names)
    for a in names_snapshot:
        for b in names_snapshot:
            bridge = _FK_BRIDGES.get((a, b))
            if bridge and bridge not in selected_names:
                bridge_spec = cat.get_table(bridge)
                if bridge_spec:
                    top_tables.append(bridge_spec)
                    selected_names.add(bridge)

    # Prune metrics to those relevant to the query (or keep up to 3)
    scored_metrics = [(m, _score_metric(m, query_tokens)) for m in cat.metrics]
    scored_metrics.sort(key=lambda item: item[1], reverse=True)
    relevant_metrics = [m for m, s in scored_metrics if s > 0]
    if not relevant_metrics:
        relevant_metrics = [m for m, _ in scored_metrics[:3]]

    # Format compact schema context
    lines: list[str] = [
        f"### DATABASE SCHEMA (Top-{len(top_tables)} of {len(cat.tables)} tables via Schema RAG)",
        "",
    ]
    for table in top_tables:
        lines.append(f"**Table: {table.name}**")
        lines.append(f"Description: {table.description.strip()}")
        lines.append("Columns:")
        for col in table.columns:
            pii_note = " ⚠️ PII" if col.pii else ""
            pk_note = " (PK)" if col.primary_key else ""
            lines.append(f"  - {col.name} ({col.type}){pk_note}{pii_note}: {col.description}")
        lines.append("")

    if relevant_metrics:
        lines.append("### RELEVANT BUSINESS METRICS / KPI DEFINITIONS")
        for metric in relevant_metrics:
            lines.append(f"**{metric.name}**: {metric.description.strip()}")
            lines.append(f"  SQL: `{metric.sql_template.strip()}`")
        lines.append("")

    return RetrievedSchema(
        tables=top_tables,
        metrics=relevant_metrics,
        formatted_context="\n".join(lines),
        total_tables=len(cat.tables),
        selected_tables=[t.name for t in top_tables],
    )
