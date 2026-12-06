"""Tests for the Semantic Cache."""
import tempfile
from pathlib import Path

from finquery.cache.semantic_cache import SemanticCache, normalize_query


def _make_cache(ttl: int = 3600, threshold: float = 0.85) -> SemanticCache:
    tmp = Path(tempfile.mkdtemp()) / "test_cache.db"
    return SemanticCache(db_path=tmp, ttl_seconds=ttl, similarity_threshold=threshold)


class TestSemanticCache:
    def test_normalize_query(self):
        assert normalize_query("  What is our Q3 delinquency rate?! ") == "what is our q3 delinquency rate"

    def test_exact_normalized_hit(self):
        cache = _make_cache()
        payload = {"status": "completed", "headline": "Q3 delinquency is 12.4%"}
        cache.store("What is our Q3 delinquency rate?", "duckdb", payload)

        hit = cache.lookup("what is our q3 delinquency rate", "duckdb")
        assert hit is not None
        assert hit["headline"] == "Q3 delinquency is 12.4%"
        assert cache.stats()["total_hits"] == 1

    def test_semantic_jaccard_hit(self):
        cache = _make_cache(threshold=0.75)
        payload = {"status": "completed", "headline": "Delinquency by loan type"}
        cache.store("What is our Q3 delinquency rate", "duckdb", payload)

        hit = cache.lookup("What is the Q3 delinquency rate?", "duckdb")
        assert hit is not None
        assert hit["headline"] == "Delinquency by loan type"

    def test_backend_isolation(self):
        cache = _make_cache()
        cache.store("total loans", "duckdb", {"headline": "DuckDB"})
        assert cache.lookup("total loans", "bigquery") is None

    def test_ttl_expiration(self):
        cache = _make_cache(ttl=-1)
        cache.store("total loans", "duckdb", {"headline": "Expired"})
        assert cache.lookup("total loans", "duckdb") is None

    def test_clear(self):
        cache = _make_cache()
        cache.store("total loans", "duckdb", {"headline": "Cached"})
        assert cache.stats()["entries"] == 1
        cache.clear()
        assert cache.stats()["entries"] == 0
