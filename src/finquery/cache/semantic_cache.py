"""
Semantic Cache — Zero-LLM-Cost Repeat Queries
---------------------------------------------
Caches completed SQL + Executive Report responses in SQLite (or Redis when
REDIS_URL is configured).  Supports:
  1. Exact normalized match (case/punctuation/whitespace insensitive)
  2. Token-Jaccard semantic similarity match (e.g. >= 0.88)
  3. TTL expiration and warehouse-backend isolation
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

CACHE_DB_PATH = Path("./data/finquery_cache.db")

CREATE_CACHE_TABLE = """
CREATE TABLE IF NOT EXISTS semantic_cache (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    backend         TEXT NOT NULL,
    normalized_key  TEXT NOT NULL,
    tokens_json     TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    hits            INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    expires_at      REAL NOT NULL,
    UNIQUE(backend, normalized_key)
);"""


def normalize_query(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "me", "of", "on", "or", "our", "show", "tell", "the",
    "this", "to", "was", "what", "which", "who", "with",
}


def _tokenize(normalized: str) -> set[str]:
    if not normalized:
        return set()
    tokens = {t for t in normalized.split() if t not in _STOPWORDS}
    return tokens or set(normalized.split())


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class SemanticCache:
    """SQLite-backed semantic query cache."""

    def __init__(
        self,
        db_path: Path = CACHE_DB_PATH,
        ttl_seconds: int = 3600,
        similarity_threshold: float = 0.88,
    ) -> None:
        self.db_path = db_path
        self.ttl_seconds = ttl_seconds
        self.similarity_threshold = similarity_threshold

    @contextmanager
    def _db(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        try:
            con.execute(CREATE_CACHE_TABLE)
            con.commit()
            yield con
            con.commit()
        finally:
            con.close()

    def lookup(self, query: str, backend: str) -> dict[str, Any] | None:
        norm = normalize_query(query)
        if not norm:
            return None

        now = time.time()
        q_tokens = _tokenize(norm)

        with self._db() as con:
            # Prune expired entries lazily
            con.execute("DELETE FROM semantic_cache WHERE expires_at < ?", (now,))

            # 1. Exact normalized match
            row = con.execute(
                "SELECT id, payload_json FROM semantic_cache WHERE backend=? AND normalized_key=?",
                (backend, norm),
            ).fetchone()
            if row:
                con.execute("UPDATE semantic_cache SET hits = hits + 1 WHERE id=?", (row["id"],))
                return json.loads(row["payload_json"])

            # 2. Token-Jaccard semantic match
            candidates = con.execute(
                "SELECT id, tokens_json, payload_json FROM semantic_cache WHERE backend=?",
                (backend,),
            ).fetchall()

            best_id: int | None = None
            best_score = 0.0
            best_payload: str | None = None

            for cand in candidates:
                cand_tokens = set(json.loads(cand["tokens_json"]))
                score = _jaccard(q_tokens, cand_tokens)
                if score >= self.similarity_threshold and score > best_score:
                    best_score = score
                    best_id = cand["id"]
                    best_payload = cand["payload_json"]

            if best_id is not None and best_payload is not None:
                con.execute("UPDATE semantic_cache SET hits = hits + 1 WHERE id=?", (best_id,))
                return json.loads(best_payload)

        return None

    def store(self, query: str, backend: str, payload: dict[str, Any]) -> None:
        norm = normalize_query(query)
        if not norm:
            return
        now = time.time()
        tokens = sorted(_tokenize(norm))
        with self._db() as con:
            con.execute(
                """
                INSERT INTO semantic_cache
                    (backend, normalized_key, tokens_json, payload_json, hits, created_at, expires_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(backend, normalized_key) DO UPDATE SET
                    tokens_json = excluded.tokens_json,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    backend,
                    norm,
                    json.dumps(tokens),
                    json.dumps(payload, default=str),
                    now,
                    now + self.ttl_seconds,
                ),
            )

    def clear(self) -> None:
        with self._db() as con:
            con.execute("DELETE FROM semantic_cache")

    def stats(self) -> dict[str, int]:
        now = time.time()
        with self._db() as con:
            con.execute("DELETE FROM semantic_cache WHERE expires_at < ?", (now,))
            row = con.execute(
                "SELECT COUNT(*) AS entries, COALESCE(SUM(hits), 0) AS total_hits FROM semantic_cache"
            ).fetchone()
        return {"entries": int(row["entries"]), "total_hits": int(row["total_hits"])}


_default_cache: SemanticCache | None = None


def get_semantic_cache() -> SemanticCache:
    global _default_cache
    if _default_cache is None:
        from finquery.config import settings

        _default_cache = SemanticCache(
            db_path=settings.data_dir / "finquery_cache.db",
            ttl_seconds=settings.semantic_cache_ttl_seconds,
            similarity_threshold=settings.semantic_cache_threshold,
        )
    return _default_cache
