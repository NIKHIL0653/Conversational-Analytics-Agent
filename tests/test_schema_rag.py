"""Tests for Schema RAG (prompt & schema pruning)."""
from finquery.semantic_layer.loader import load_catalog
from finquery.semantic_layer.retriever import retrieve_relevant_schema


class TestSchemaRAG:
    def test_prunes_to_relevant_tables(self):
        res = retrieve_relevant_schema("What is the delinquency rate by loan type?", top_k=2)
        assert "loans" in res.selected_tables
        assert len(res.selected_tables) <= 3
        assert len(res.formatted_context) < len(load_catalog().format_schema_context())

    def test_expands_fk_bridge_for_branch_and_loans(self):
        res = retrieve_relevant_schema("Top branches by total loan principal_amount", top_k=2)
        assert "branches" in res.selected_tables
        assert "loans" in res.selected_tables
        # customers is the FK bridge between branches and loans
        assert "customers" in res.selected_tables

    def test_relevant_metrics_included(self):
        res = retrieve_relevant_schema("Show delinquency rate across loans", top_k=2)
        metric_names = {m.name for m in res.metrics}
        assert "Delinquency Rate" in metric_names
