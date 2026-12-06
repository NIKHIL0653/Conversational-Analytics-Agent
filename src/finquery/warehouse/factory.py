"""
Warehouse Factory
-----------------
Returns the correct adapter based on WAREHOUSE_BACKEND env variable.
Import get_warehouse() everywhere — never instantiate adapters directly.
"""
from __future__ import annotations

from functools import lru_cache

from finquery.config import WarehouseBackend, settings
from finquery.warehouse.base import WarehouseAdapter


@lru_cache(maxsize=1)
def get_warehouse() -> WarehouseAdapter:
    if settings.warehouse_backend == WarehouseBackend.BIGQUERY:
        from finquery.warehouse.bigquery_adapter import BigQueryAdapter

        if not settings.bq_project_id:
            raise ValueError("BQ_PROJECT_ID must be set when WAREHOUSE_BACKEND=bigquery")
        return BigQueryAdapter(
            project_id=settings.bq_project_id,
            dataset=settings.bq_dataset,
            max_bytes_billed=settings.bq_max_bytes_billed,
            credentials_path=settings.google_application_credentials,
        )

    # Default: DuckDB
    from finquery.warehouse.duckdb_adapter import DuckDBAdapter

    return DuckDBAdapter(db_path=settings.duckdb_path)
