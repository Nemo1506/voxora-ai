# Voxora AI — 8-Metric Evaluation Report

| # | Metric | Measured Result | Evidence / Notes |
|---|---|---|---|
| 1 | **WER (Word Error Rate)** | **3.64%** | Levenshtein DP across 5 STT ref/hyp pairs |
| 2 | **Response Latency** | **P50 132.64 ms / P95 153.61 ms** | Avg 126.4 ms (local pipeline, TTS disabled) |
| 3 | **Task Completion Rate** | **100.0% (4/4)** | Auth gate, Maya update, Rohan escalation, injection block |
| 4 | **RAG Retrieval Quality** | **R@1 90.0% · R@3 100.0% · MRR 0.950** | Avg 0.07 ms on 12 golden queries |
| 5 | **Tool Success Rate** | **100.0% (6/6)** | Real `ToolRegistry` executions against SQLite |
| 6 | **Hallucination Rate** | **0.0% (0/16)** | Checked unknown order IDs & unauthenticated leaks |
| 7 | **Throughput** | **68.08 turns/sec · 9763.49 events/sec** | 10 concurrent sessions + 67 Kafka events drained |
| 8 | **API Cost / Conversation** | **$0.000000 local · ~$0.000141 cloud** | Avg 282.4 tokens/conversation |

**Integrity Check:** SHA-256 Audit Hash Chain `valid = True` · Intent Accuracy `100.0%` · Guardrail Accuracy `100.0%` · PII Detection `100.0%`

> **Transparency Note:** WER above is computed on `evals/stt_samples.json` (representative e-commerce ref/hyp transcripts) rather than live microphone audio; live acoustic WER varies by microphone quality, accent, background noise, and Whisper model size (`tiny.en` vs `base.en` / `small.en`).
