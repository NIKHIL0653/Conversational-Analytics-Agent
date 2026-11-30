"""Tests for the Semantic Layer catalog loader."""
from finquery.semantic_layer.loader import load_catalog


class TestCatalogLoading:
    def setup_method(self):
        load_catalog.cache_clear()
        self.catalog = load_catalog()

    def test_five_tables_loaded(self):
        assert len(self.catalog.tables) == 5

    def test_expected_tables_present(self):
        names = {t.name for t in self.catalog.tables}
        assert names == {"branches", "customers", "accounts", "transactions", "loans"}

    def test_all_tables_allowed(self):
        for t in self.catalog.tables:
            assert t.allowed, f"Table {t.name} should be allowed"

    def test_pii_columns_flagged(self):
        customers = self.catalog.get_table("customers")
        assert "full_name" in customers.pii_columns
        assert "email" in customers.pii_columns

    def test_non_pii_columns_not_flagged(self):
        customers = self.catalog.get_table("customers")
        assert "segment" not in customers.pii_columns
        assert "credit_score" not in customers.pii_columns

    def test_metrics_loaded(self):
        assert len(self.catalog.metrics) >= 4

    def test_delinquency_rate_metric_exists(self):
        names = [m.name for m in self.catalog.metrics]
        assert "Delinquency Rate" in names

    def test_schema_context_contains_tables(self):
        ctx = self.catalog.format_schema_context()
        for table in ["branches", "customers", "accounts", "transactions", "loans"]:
            assert table in ctx

    def test_schema_context_flags_pii(self):
        ctx = self.catalog.format_schema_context()
        assert "PII" in ctx

    def test_allowed_tables_set(self):
        allowed = self.catalog.allowed_tables
        assert "loans" in allowed
        assert "transactions" in allowed
