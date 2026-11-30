"""
SQL Guardrails — AST-Level Validation via sqlglot
---------------------------------------------------
Every LLM-generated SQL query passes through this validator BEFORE reaching
the warehouse.  It enforces four security/governance rules:

  Rule 1 — Read-Only Enforcement:
    Only SELECT / WITH statements are allowed.  Any DDL or DML (DROP, DELETE,
    UPDATE, INSERT, ALTER, CREATE, TRUNCATE, CALL, etc.) is immediately rejected.

  Rule 2 — Table Allowlist:
    Only tables declared in catalog.yaml may be referenced.  Prevents prompt
    injection attacks that try to query internal/system tables.

  Rule 3 — PII Column Protection:
    Raw PII columns (full_name, email) may not appear as bare column references
    in the SELECT clause.  They are permitted only inside aggregate functions
    (e.g., COUNT(full_name)) so individual records can never be leaked.

  Rule 4 — Row Limit Enforcement:
    If the query has no LIMIT clause, one is injected automatically (500 rows).
    If the query has LIMIT > 500, it is capped at 500.

Returns a GuardrailResult dataclass with:
  - passed: bool
  - safe_sql: str  (the validated / transformed SQL)
  - errors: list[str]  (human-readable rejection reasons)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
import sqlglot.expressions as exp

from finquery.semantic_layer.loader import load_catalog

MAX_ROWS = 500

# DDL / DML node types that must never appear in read-only queries
_BLOCKED_NODE_TYPES = (
    exp.Drop,
    exp.Delete,
    exp.Update,
    exp.Insert,
    exp.Create,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,        # catches raw CALL, EXECUTE, etc.
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
)


@dataclass
class GuardrailResult:
    passed: bool
    safe_sql: str
    errors: list[str] = field(default_factory=list)


def validate_sql(sql: str, dialect: str = "duckdb") -> GuardrailResult:
    """
    Validate and potentially transform a SQL string.
    Returns GuardrailResult.  If passed=False, the agent should self-correct.
    """
    catalog = load_catalog()
    errors: list[str] = []

    # ── Parse ──────────────────────────────────────────────────────────────
    try:
        statements = sqlglot.parse(sql, dialect=dialect)
    except Exception as e:
        return GuardrailResult(passed=False, safe_sql=sql, errors=[f"SQL parse error: {e}"])

    if not statements:
        return GuardrailResult(passed=False, safe_sql=sql, errors=["Empty SQL statement."])

    # ── Rule 1: Single-statement + read-only ───────────────────────────────
    if len(statements) > 1:
        errors.append(
            f"Multi-statement queries are not allowed. Got {len(statements)} statements."
        )
        return GuardrailResult(passed=False, safe_sql=sql, errors=errors)

    stmt = statements[0]

    for blocked_type in _BLOCKED_NODE_TYPES:
        if isinstance(stmt, blocked_type):
            errors.append(
                f"Blocked: {type(stmt).__name__} statements are not permitted. "
                "Only SELECT / WITH queries are allowed."
            )
            return GuardrailResult(passed=False, safe_sql=sql, errors=errors)

    # Must be SELECT or WITH (CTE)
    if not isinstance(stmt, (exp.Select, exp.With)):
        errors.append(
            f"Blocked: Only SELECT / WITH statements are allowed. Got: {type(stmt).__name__}."
        )
        return GuardrailResult(passed=False, safe_sql=sql, errors=errors)

    # ── Rule 2: Table allowlist ────────────────────────────────────────────
    # Collect all CTE alias names so we don't flag them as unknown tables
    cte_names: set[str] = set()
    for cte in stmt.find_all(exp.CTE):
        if cte.alias:
            cte_names.add(cte.alias.lower())

    referenced_tables: set[str] = set()
    for table_node in stmt.find_all(exp.Table):
        tname = table_node.name.lower() if table_node.name else ""
        if tname and tname not in cte_names:
            referenced_tables.add(tname)

    allowed = {t.lower() for t in catalog.allowed_tables}
    unknown = referenced_tables - allowed
    if unknown:
        errors.append(
            f"Table(s) not in the allowed catalog: {sorted(unknown)}. "
            f"Allowed tables: {sorted(allowed)}."
        )

    # ── Rule 3: PII column protection ─────────────────────────────────────
    all_pii = catalog.all_pii_columns  # {table: {col, ...}}
    flat_pii: set[str] = {col for cols in all_pii.values() for col in cols}

    # Walk every Column node in the SELECT clause (not inside aggregates)
    for col_node in stmt.find_all(exp.Column):
        col_name = col_node.name.lower() if col_node.name else ""
        if col_name not in flat_pii:
            continue
        # Check if the column is wrapped in an aggregate function
        parent = col_node.parent
        is_aggregated = False
        while parent:
            if isinstance(parent, exp.AggFunc):
                is_aggregated = True
                break
            parent = getattr(parent, "parent", None)
        if not is_aggregated:
            errors.append(
                f"PII column `{col_name}` cannot be selected without aggregation. "
                "Only COUNT/SUM/AVG of PII columns is allowed."
            )

    # ── If validation errors, return early ────────────────────────────────
    if errors:
        return GuardrailResult(passed=False, safe_sql=sql, errors=errors)

    # ── Rule 4: Row limit enforcement ─────────────────────────────────────
    limit_node = stmt.find(exp.Limit)
    if limit_node is None:
        # Inject LIMIT
        stmt = stmt.limit(MAX_ROWS)
    else:
        limit_val = limit_node.expression
        try:
            numeric = int(limit_val.this)
            if numeric > MAX_ROWS:
                # Cap at MAX_ROWS
                limit_node.set("expression", exp.Literal.number(MAX_ROWS))
        except (AttributeError, ValueError):
            pass  # Non-literal LIMIT — leave as-is

    safe_sql = stmt.sql(dialect=dialect)
    return GuardrailResult(passed=True, safe_sql=safe_sql, errors=[])
