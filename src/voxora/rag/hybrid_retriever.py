"""Zero-dependency Hybrid RAG: Okapi BM25 + TF-IDF Cosine + Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from typing import Callable

from voxora.domain.models import RetrievalHit
from voxora.rag.chunker import KBChunk, KBDocument, chunk_document

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
        "in", "is", "it", "its", "of", "on", "or", "that", "the", "to", "was", "were",
        "will", "with", "this", "my", "me", "i", "we", "you", "can", "not", "do", "does",
    }
)

# Light domain synonym expansion for e-commerce customer support queries
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "where": ("track", "tracking", "status", "wismo", "delivery"),
    "package": ("order", "shipment", "delivery", "parcel"),
    "laptop": ("order", "electronics", "delivery"),
    "address": ("shipping", "delivery", "reroute", "destination", "modify"),
    "change": ("update", "modify", "edit", "reroute"),
    "refund": ("return", "money", "reimbursement", "cancellation"),
    "broken": ("damaged", "defective", "warranty", "replacement"),
    "damaged": ("broken", "defective", "replacement", "claim"),
    "cancel": ("cancellation", "stop", "refund"),
    "verify": ("authentication", "identity", "pin", "otp"),
    "otp": ("authentication", "pin", "verify"),
    "human": ("escalate", "agent", "representative", "handoff"),
    "charged": ("billing", "payment", "invoice", "card"),
}


def tokenize(text: str, *, expand: bool = False) -> list[str]:
    base = [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS and len(tok) > 1]
    if not expand:
        return base
    expanded = list(base)
    for tok in base:
        if tok in _SYNONYMS:
            expanded.extend(_SYNONYMS[tok])
    return expanded


def _with_bigrams(tokens: list[str]) -> list[str]:
    if len(tokens) < 2:
        return tokens
    return tokens + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]


class HybridRetriever:
    """Thread-safe hybrid lexical + vector-space retriever fused with RRF."""

    def __init__(
        self,
        *,
        k1: float = 1.5,
        b: float = 0.75,
        rrf_k: int = 60,
        dense_scorer: Callable[[str, list[KBChunk]], dict[str, float]] | None = None,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.rrf_k = rrf_k
        self.dense_scorer = dense_scorer
        self._lock = threading.RLock()
        self._documents: dict[str, KBDocument] = {}
        self._chunks: list[KBChunk] = []
        self._doc_freqs: Counter[str] = Counter()
        self._chunk_tf: list[Counter[str]] = []
        self._chunk_lens: list[int] = []
        self._avgdl: float = 1.0
        self._tfidf_norms: list[float] = []
        self._tfidf_vecs: list[dict[str, float]] = []

    def index_documents(self, docs: list[KBDocument]) -> None:
        with self._lock:
            self._documents = {d.doc_id: d for d in docs}
            self._rebuild_unlocked()

    def upsert_document(self, doc: KBDocument) -> None:
        with self._lock:
            self._documents[doc.doc_id] = doc
            self._rebuild_unlocked()

    def list_documents(self, tenant_id: str | None = None) -> list[KBDocument]:
        with self._lock:
            docs = list(self._documents.values())
        if tenant_id is None:
            return docs
        return [d for d in docs if d.tenant_id in ("*", tenant_id)]

    def _rebuild_unlocked(self) -> None:
        chunks: list[KBChunk] = []
        for doc in self._documents.values():
            chunks.extend(chunk_document(doc))
        self._chunks = chunks

        n_docs = max(1, len(chunks))
        df: Counter[str] = Counter()
        tfs: list[Counter[str]] = []
        lens: list[int] = []
        raw_vecs: list[Counter[str]] = []

        for chunk in chunks:
            # Weight title and tags higher for precision on IT topics & error codes
            weighted_text = f"{chunk.title} {chunk.title} {chunk.section} {' '.join(chunk.tags)} {' '.join(chunk.tags)} {chunk.text}"
            toks = tokenize(weighted_text, expand=False)
            tf = Counter(toks)
            tfs.append(tf)
            lens.append(len(toks))
            vec_tf = Counter(_with_bigrams(toks))
            raw_vecs.append(vec_tf)
            for term in set(vec_tf.keys()):
                df[term] += 1

        self._doc_freqs = df
        self._chunk_tf = tfs
        self._chunk_lens = lens
        self._avgdl = sum(lens) / max(1, len(lens)) if lens else 1.0

        tfidf_vecs: list[dict[str, float]] = []
        tfidf_norms: list[float] = []
        for vec_tf in raw_vecs:
            vec: dict[str, float] = {}
            sq_sum = 0.0
            for term, freq in vec_tf.items():
                idf = math.log((n_docs + 1) / (df[term] + 1)) + 1.0
                w = (1.0 + math.log(freq)) * idf
                vec[term] = w
                sq_sum += w * w
            tfidf_vecs.append(vec)
            tfidf_norms.append(math.sqrt(sq_sum) or 1.0)
        self._tfidf_vecs = tfidf_vecs
        self._tfidf_norms = tfidf_norms

    def search(
        self,
        query: str,
        *,
        top_k: int = 4,
        tenant_id: str | None = None,
        category: str | None = None,
    ) -> list[RetrievalHit]:
        q_tokens = tokenize(query, expand=True)
        if not q_tokens:
            return []

        with self._lock:
            n_docs = len(self._chunks)
            if n_docs == 0:
                return []

            eligible: list[int] = []
            for i, chunk in enumerate(self._chunks):
                if tenant_id and chunk.tenant_id not in ("*", tenant_id):
                    continue
                if category and chunk.category != category.lower():
                    continue
                eligible.append(i)
            if not eligible:
                return []

            # 1) Okapi BM25 scores
            bm25_scores: dict[int, float] = {}
            q_tf = Counter(q_tokens)
            for i in eligible:
                tf_map = self._chunk_tf[i]
                dl = self._chunk_lens[i] or 1
                score = 0.0
                for term in q_tf.keys():
                    f = tf_map.get(term, 0)
                    if f == 0:
                        continue
                    df_t = self._doc_freqs.get(term, 0)
                    idf = math.log(1.0 + (n_docs - df_t + 0.5) / (df_t + 0.5))
                    denom = f + self.k1 * (1.0 - self.b + self.b * (dl / self._avgdl))
                    score += idf * (f * (self.k1 + 1.0)) / denom
                bm25_scores[i] = score

            # 2) Sublinear TF-IDF cosine similarity (with bigrams)
            q_vec_tf = Counter(_with_bigrams(q_tokens))
            q_vec: dict[str, float] = {}
            q_sq = 0.0
            for term, freq in q_vec_tf.items():
                if term not in self._doc_freqs:
                    continue
                idf = math.log((n_docs + 1) / (self._doc_freqs[term] + 1)) + 1.0
                w = (1.0 + math.log(freq)) * idf
                q_vec[term] = w
                q_sq += w * w
            q_norm = math.sqrt(q_sq) or 1.0

            tfidf_scores: dict[int, float] = {}
            for i in eligible:
                d_vec = self._tfidf_vecs[i]
                dot = sum(w * d_vec.get(t, 0.0) for t, w in q_vec.items())
                tfidf_scores[i] = dot / (q_norm * self._tfidf_norms[i]) if dot > 0 else 0.0

            # 3) Optional dense scorer hook (e.g., gemini-embedding-001 in production)
            dense_scores: dict[str, float] = {}
            if self.dense_scorer is not None:
                dense_scores = self.dense_scorer(query, [self._chunks[i] for i in eligible])

            # 4) Reciprocal Rank Fusion (RRF)
            bm25_ranked = sorted(eligible, key=lambda idx: bm25_scores[idx], reverse=True)
            tfidf_ranked = sorted(eligible, key=lambda idx: tfidf_scores[idx], reverse=True)
            bm25_rank = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked) if bm25_scores[idx] > 0}
            tfidf_rank = {idx: rank + 1 for rank, idx in enumerate(tfidf_ranked) if tfidf_scores[idx] > 0}

            rrf_scores: dict[int, float] = {}
            for i in eligible:
                s = 0.0
                if i in bm25_rank:
                    s += 1.0 / (self.rrf_k + bm25_rank[i])
                if i in tfidf_rank:
                    s += 1.0 / (self.rrf_k + tfidf_rank[i])
                if dense_scores and self._chunks[i].chunk_id in dense_scores:
                    s += 0.015 * dense_scores[self._chunks[i].chunk_id]
                if s > 0:
                    rrf_scores[i] = s

            # Deduplicate by doc_id keeping the highest-scoring section chunk
            ranked_indices = sorted(rrf_scores.keys(), key=lambda idx: rrf_scores[idx], reverse=True)
            seen_docs: set[str] = set()
            hits: list[RetrievalHit] = []
            for idx in ranked_indices:
                chunk = self._chunks[idx]
                if chunk.doc_id in seen_docs:
                    continue
                seen_docs.add(chunk.doc_id)
                snippet = " ".join(chunk.text.split())
                if len(snippet) > 320:
                    snippet = snippet[:317] + "..."
                hits.append(
                    RetrievalHit(
                        doc_id=chunk.doc_id,
                        title=chunk.title,
                        section=chunk.section,
                        category=chunk.category,
                        tags=chunk.tags,
                        snippet=snippet,
                        bm25_score=bm25_scores[idx],
                        tfidf_score=tfidf_scores[idx],
                        rrf_score=rrf_scores[idx],
                        source_path=chunk.source_path,
                    )
                )
                if len(hits) >= top_k:
                    break
            return hits
