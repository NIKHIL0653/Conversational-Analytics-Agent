"""
Warehouse Abstraction — Base Class
-----------------------------------
Every warehouse adapter (DuckDB, BigQuery) must implement this interface.
Keeps the LangGraph agent backend-agnostic.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class QueryResult:
    """Returned by every successful adapter.execute_query() call."""
    columns: list[str]
    rows: list[dict]
    row_count: int
    execution_time_ms: float
    sql: str

    @property
    def is_empty(self) -> bool:
        return self.row_count == 0


@dataclass
class DryRunResult:
    """Returned by adapter.dry_run() — cost estimation before execution."""
    bytes_processed: int
    estimated_cost_usd: float | None = None
    error: str | None = None


class WarehouseAdapter(ABC):
    """Abstract base for all warehouse backends."""

    @abstractmethod
    def execute_query(self, sql: str) -> QueryResult:
        """Execute a validated read-only SQL query and return results."""
        ...

    @abstractmethod
    def dry_run(self, sql: str) -> DryRunResult:
        """Estimate bytes/cost without executing (BigQuery) or validate (DuckDB)."""
        ...

    @abstractmethod
    def health_check(self) -> bool:
        """Return True if the warehouse is reachable and the schema is present."""
        ...
