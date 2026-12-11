"""Hybrid semantic retrieval for memory and diary records."""
from __future__ import annotations

import logging
import time
from typing import Any, Iterable

from .embedding_engine import EmbeddingEngine

logger = logging.getLogger(__name__)


class RAGRetriever:
    """In-memory local vector index over memory and diary records."""

    def __init__(
        self,
        embedding_engine: EmbeddingEngine,
        *,
        records: Iterable[dict[str, Any]] = (),
        min_score: float = 0.1,
    ) -> None:
        if not 0.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between 0 and 1")
        self.engine = embedding_engine
        self.min_score = min_score
        self._records: list[dict[str, Any]] = []
        self.replace_records(records)

    def replace_records(self, records: Iterable[dict[str, Any]]) -> None:
        self._records = []
        for record in records:
            if record.get("content") or record.get("text"):
                item = dict(record)
                item["content"] = str(item.get("content", item.get("text", "")))
                item["embedding"] = item.get("embedding") or self.engine.embed(item["content"])
                self._records.append(item)
        logger.debug("RAG local index refreshed: records=%d", len(self._records))

    def add_record(self, record: dict[str, Any]) -> None:
        self.replace_records([*self._records, record])

    def retrieve(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        started = time.monotonic()
        logger.debug(
            "RAG retrieval started: query_chars=%d limit=%d local_records=%d",
            len(query), limit, len(self._records),
        )
        vector = self.engine.embed(query)
        scored = []
        for record in self._records:
            score = self.engine.cosine_similarity(vector, record["embedding"])
            if score >= self.min_score:
                item = {key: value for key, value in record.items() if key != "embedding"}
                item["score"] = score
                scored.append(item)
        scored.sort(key=lambda item: item["score"], reverse=True)
        results = scored[:limit]
        logger.info(
            "RAG retrieval complete: backend=local results=%d duration_ms=%.1f",
            len(results), (time.monotonic() - started) * 1000,
        )
        return results

    def retrieve_local(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Retrieve only from the local index (alias kept for fast-path callers)."""
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        vector = self.engine.embed(query)
        scored = []
        for record in self._records:
            score = self.engine.cosine_similarity(vector, record["embedding"])
            if score >= self.min_score:
                item = {key: value for key, value in record.items() if key != "embedding"}
                item["score"] = score
                scored.append(item)
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:limit]
