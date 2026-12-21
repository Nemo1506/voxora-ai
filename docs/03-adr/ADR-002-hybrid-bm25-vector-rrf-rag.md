# ADR-002: Hybrid BM25 + TF-IDF Cosine Retrieval with Reciprocal Rank Fusion

- **Status:** Accepted
- **Date:** 2026-12-21
- **Context:** IT helpdesk queries mix exact error identifiers (`AADSTS50076`, `0x80070005`, `802.1X`) with natural-language symptoms. Pure dense embeddings require external model downloads/GPUs and often dilute exact error-code precision.

## Decision

Use a **zero-dependency hybrid retriever** combining **Okapi BM25** (exact lexical + term saturation + length normalization) and **sublinear TF-IDF cosine similarity** (normalized semantic overlap + bigram features), fused via **Reciprocal Rank Fusion (RRF, k=60)**, behind an extensible interface that accepts an optional dense embedding scorer.

## Consequences

- **Positive:** Sub-15 ms local query latency; explainable per-score breakdown (`bm25_score`, `tfidf_score`, `rrf_score`) exposed directly in the UI inspector; handles both error codes and paraphrases reliably; deterministic in CI and evaluation runs.
- **Negative:** Vocabulary mismatch on extreme synonyms compared to large neural embedders.
- **Mitigation:** Domain synonym expansion in the tokenizer + pluggable dense embedding hook (`DenseScorer`) for cloud production (e.g., `gemini-embedding-001` / `gemini-embedding-2`).
