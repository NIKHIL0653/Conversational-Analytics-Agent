"""Tests for the Evals Suite and Observability Layer."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from finquery.config import WarehouseBackend
from finquery.evals.runner import run_offline_evals
from finquery.observability.store import emit_turn_log, get_metrics_summary, log_query


class TestOfflineEvals:
    def test_offline_evals_pass_100_percent(self):
        tmp_dir = Path(tempfile.mkdtemp())
        with (
            patch("finquery.evals.runner.settings.data_dir", tmp_dir),
            patch("finquery.evals.runner.settings.warehouse_backend", WarehouseBackend.DUCKDB),
            patch("finquery.evals.runner.settings.schema_top_k", 3),
        ):
            summary = run_offline_evals()
        assert summary["total"] == 10
        assert summary["failed"] == 0
        assert summary["pass_rate"] == 1.0
        assert (tmp_dir / "eval_reports" / "latest_eval.json").exists()


class TestObservability:
    def test_emit_turn_log_cloud_logging_format(self, capsys):
        record = emit_turn_log(
            trace_id="abc123trace",
            session_id="sess-1",
            status="completed",
            latency_ms=42.5,
            cache_hit=False,
            guardrail_pass=True,
            row_count=5,
            project_id="my-gcp-project",
        )
        captured = capsys.readouterr().out.strip()
        parsed = json.loads(captured)
        assert parsed["severity"] == "INFO"
        assert parsed["trace_id"] == "abc123trace"
        assert parsed["logging.googleapis.com/trace"] == "projects/my-gcp-project/traces/abc123trace"
        assert record["latency_ms"] == 42.5

    def test_metrics_summary_and_endpoint(self):
        tmp_dir = Path(tempfile.mkdtemp())
        with (
            patch("finquery.observability.store.settings.data_dir", tmp_dir),
            patch("finquery.config.settings.data_dir", tmp_dir),
            patch("finquery.config.settings.warehouse_backend", WarehouseBackend.DUCKDB),
            patch("finquery.config.settings.duckdb_path", tmp_dir / "test.duckdb"),
            patch("finquery.config.settings.gemini_api_key", "test-key"),
        ):
            log_query("s1", "q1", "completed", guardrail_pass=True, row_count=3, latency_ms=100.0)
            log_query("s1", "q2", "cache_hit", guardrail_pass=True, row_count=3, latency_ms=5.0)
            log_query("s1", "DROP TABLE loans", "blocked", guardrail_pass=False, latency_ms=12.0)

            summary = get_metrics_summary()
            assert summary["total_queries"] == 3
            assert summary["cache_hit_rate"] == round(1 / 3, 4)
            assert summary["guardrail_block_rate"] == round(1 / 3, 4)

            from finquery.api.main import app
            client = TestClient(app)
            resp = client.get("/api/v1/metrics")
            assert resp.status_code == 200
            body = resp.json()
            assert body["total_queries"] == 3
            assert "cache" in body
