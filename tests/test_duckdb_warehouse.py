"""Tests for the DuckDB adapter and seed data."""
import tempfile
from pathlib import Path

from finquery.warehouse.duckdb_adapter import DuckDBAdapter


def _make_adapter() -> DuckDBAdapter:
    tmp = Path(tempfile.mkdtemp()) / "test.duckdb"
    return DuckDBAdapter(db_path=tmp)


class TestDuckDBSeed:
    def setup_method(self):
        self.adapter = _make_adapter()

    def test_health_check_passes(self):
        assert self.adapter.health_check()

    def test_branches_seeded(self):
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM branches")
        assert result.rows[0]["n"] == 8

    def test_customers_seeded(self):
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM customers")
        assert result.rows[0]["n"] == 300

    def test_accounts_seeded(self):
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM accounts")
        assert result.rows[0]["n"] == 450

    def test_transactions_seeded(self):
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM transactions")
        assert result.rows[0]["n"] == 3000

    def test_loans_seeded(self):
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM loans")
        assert result.rows[0]["n"] == 200

    def test_regions_are_four(self):
        result = self.adapter.execute_query(
            "SELECT COUNT(DISTINCT region) AS n FROM branches"
        )
        assert result.rows[0]["n"] == 4

    def test_segments_are_correct(self):
        result = self.adapter.execute_query(
            "SELECT DISTINCT segment FROM customers ORDER BY segment"
        )
        segments = {r["segment"] for r in result.rows}
        assert segments == {"Corporate", "Private", "Retail", "SME"}

    def test_delinquent_loans_exist(self):
        result = self.adapter.execute_query(
            "SELECT COUNT(*) AS n FROM loans WHERE days_past_due >= 30"
        )
        assert result.rows[0]["n"] > 0

    def test_query_result_metadata(self):
        result = self.adapter.execute_query("SELECT branch_id, region FROM branches LIMIT 3")
        assert result.row_count == 3
        assert "branch_id" in result.columns
        assert result.execution_time_ms > 0

    def test_dry_run_valid_sql(self):
        dry = self.adapter.dry_run("SELECT * FROM loans LIMIT 10")
        assert dry.error is None

    def test_dry_run_invalid_sql(self):
        dry = self.adapter.dry_run("SELECT * FROM nonexistent_table LIMIT 10")
        assert dry.error is not None

    def test_idempotent_seed(self):
        """Running seed twice should not duplicate rows."""
        from finquery.warehouse.seed import seed_database
        seed_database(self.adapter.db_path)
        result = self.adapter.execute_query("SELECT COUNT(*) AS n FROM branches")
        assert result.rows[0]["n"] == 8
