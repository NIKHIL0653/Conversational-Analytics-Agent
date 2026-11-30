"""Tests for the SQL Guardrail (sqlglot AST validator)."""
from finquery.guardrails.sql_validator import MAX_ROWS, validate_sql


class TestReadOnlyEnforcement:
    def test_drop_blocked(self):
        r = validate_sql("DROP TABLE loans")
        assert not r.passed
        assert any("DROP" in e or "Blocked" in e for e in r.errors)

    def test_delete_blocked(self):
        r = validate_sql("DELETE FROM customers WHERE 1=1")
        assert not r.passed

    def test_update_blocked(self):
        r = validate_sql("UPDATE accounts SET balance = 0")
        assert not r.passed

    def test_insert_blocked(self):
        r = validate_sql("INSERT INTO loans (loan_id) VALUES (999)")
        assert not r.passed

    def test_multi_statement_blocked(self):
        r = validate_sql("SELECT 1; DROP TABLE loans")
        assert not r.passed
        assert any("Multi-statement" in e for e in r.errors)

    def test_select_star_passes(self):
        r = validate_sql("SELECT * FROM branches LIMIT 10")
        assert r.passed

    def test_cte_passes(self):
        sql = """
        WITH delinquent AS (
            SELECT loan_type, COUNT(*) AS cnt FROM loans WHERE days_past_due >= 30 GROUP BY 1
        )
        SELECT * FROM delinquent LIMIT 50
        """
        r = validate_sql(sql)
        assert r.passed


class TestTableAllowlist:
    def test_unknown_table_blocked(self):
        r = validate_sql("SELECT * FROM secret_vault LIMIT 10")
        assert not r.passed
        assert any("secret_vault" in e for e in r.errors)

    def test_allowed_table_passes(self):
        r = validate_sql("SELECT branch_id, region FROM branches LIMIT 10")
        assert r.passed

    def test_join_allowed_tables_passes(self):
        sql = """
        SELECT b.region, COUNT(c.customer_id) AS customer_count
        FROM branches b JOIN customers c ON b.branch_id = c.branch_id
        GROUP BY b.region
        LIMIT 10
        """
        r = validate_sql(sql)
        assert r.passed

    def test_system_table_blocked(self):
        r = validate_sql("SELECT * FROM information_schema.tables LIMIT 5")
        assert not r.passed


class TestPIIProtection:
    def test_raw_full_name_blocked(self):
        r = validate_sql("SELECT full_name FROM customers LIMIT 10")
        assert not r.passed
        assert any("full_name" in e for e in r.errors)

    def test_raw_email_blocked(self):
        r = validate_sql("SELECT email FROM customers LIMIT 10")
        assert not r.passed

    def test_count_pii_allowed(self):
        r = validate_sql("SELECT COUNT(full_name) AS n FROM customers")
        assert r.passed

    def test_non_pii_column_allowed(self):
        r = validate_sql("SELECT segment, credit_score FROM customers LIMIT 50")
        assert r.passed


class TestLimitEnforcement:
    def test_limit_injected_when_missing(self):
        r = validate_sql("SELECT * FROM branches")
        assert r.passed
        assert f"LIMIT {MAX_ROWS}" in r.safe_sql.upper() or str(MAX_ROWS) in r.safe_sql

    def test_excessive_limit_capped(self):
        r = validate_sql("SELECT * FROM transactions LIMIT 999999")
        assert r.passed
        assert str(MAX_ROWS) in r.safe_sql

    def test_small_limit_preserved(self):
        r = validate_sql("SELECT * FROM branches LIMIT 5")
        assert r.passed
        assert "5" in r.safe_sql
