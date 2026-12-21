"""VectorStore abstraction: Qdrant REST backend with embedded Hybrid BM25+TF-IDF+RRF fallback."""

from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod
from collections import Counter

import httpx

from voxora.domain.models import RetrievalHit
from voxora.rag.hybrid_retriever import HybridRetriever

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")


def hashed_embedding(text: str, dims: int = 128) -> list[float]:
    """Deterministic lightweight bag-of-tokens hash vector (used when Qdrant dense model isn't attached)."""
    vec = [0.0] * dims
    tokens = _TOKEN_RE.findall(text.lower())
    for tok, cnt in Counter(tokens).items():
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        idx = h % dims
        sign = 1.0 if ((h >> 8) & 1) else -1.0
        vec[idx] += sign * (1.0 + math.log(cnt))
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class VectorStore(ABC):
    backend_name: str

    @abstractmethod
    async def search(self, query: str, *, top_k: int = 4, tenant_id: str | None = None, category: str | None = None) -> list[RetrievalHit]:
        ...


class EmbeddedVectorStore(VectorStore):
    """Zero-dependency local vector/hybrid store using Okapi BM25 + TF-IDF cosine + RRF."""

    backend_name = "embedded-hybrid-rrf"

    def __init__(self, retriever: HybridRetriever) -> None:
        self.retriever = retriever

    async def search(self, query: str, *, top_k: int = 4, tenant_id: str | None = None, category: str | None = None) -> list[RetrievalHit]:
        return self.retriever.search(query, top_k=top_k, tenant_id=tenant_id, category=category)


class QdrantVectorStore(VectorStore):
    """Production Qdrant REST adapter (`/collections/{collection}/points/search`) with safe fallback."""

    backend_name = "qdrant"

    def __init__(self, url: str, collection: str, fallback: HybridRetriever, *, api_key: str = "") -> None:
        self.url = url.rstrip("/")
        self.collection = collection
        self.api_key = api_key
        self.fallback = fallback
        self._qdrant_available = True

    async def search(self, query: str, *, top_k: int = 4, tenant_id: str | None = None, category: str | None = None) -> list[RetrievalHit]:
        if not self.url or not self._qdrant_available:
            return self.fallback.search(query, top_k=top_k, tenant_id=tenant_id, category=category)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["api-key"] = self.api_key

        payload: dict = {
            "vector": hashed_embedding(query),
            "limit": top_k,
            "with_payload": True,
        }
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    f"{self.url}/collections/{self.collection}/points/search",
                    headers=headers,
                    json=payload,
                )
                if resp.status_code >= 400:
                    raise RuntimeError(f"Qdrant HTTP {resp.status_code}")
                data = resp.json()
                hits: list[RetrievalHit] = []
                for item in data.get("result", []):
                    pl = item.get("payload") or {}
                    hits.append(
                        RetrievalHit(
                            doc_id=str(pl.get("doc_id", item.get("id", "unknown"))),
                            title=str(pl.get("title", "Policy Document")),
                            section=str(pl.get("section", "Overview")),
                            category=str(pl.get("category", "general")),
                            tags=list(pl.get("tags", [])),
                            snippet=str(pl.get("snippet", ""))[:320],
                            bm25_score=0.0,
                            tfidf_score=float(item.get("score", 0.0)),
                            rrf_score=float(item.get("score", 0.0)),
                            source_path=str(pl.get("source_path", "qdrant")),
                        )
                    )
                if hits:
                    return hits
        except Exception:
            # Graceful failover to embedded Hybrid RRF engine
            return self.fallback.search(query, top_k=top_k, tenant_id=tenant_id, category=category)

        return self.fallback.search(query, top_k=top_k, tenant_id=tenant_id, category=category)


def create_vector_store(retriever: HybridRetriever, *, qdrant_url: str = "", collection: str = "voxora_policies", api_key: str = "") -> VectorStore:
    if qdrant_url.strip():
        return QdrantVectorStore(qdrant_url.strip(), collection, retriever, api_key=api_key)
    return EmbeddedVectorStore(retriever)
