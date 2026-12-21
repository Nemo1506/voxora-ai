# Evaluation Framework — Voxora AI

Voxora AI evaluates performance empirically via [`evals/run_evals.py`](../evals/run_evals.py) across **8 core metrics**, outputting reproducible artifacts to `evals/report.json` and `evals/report.md` (gated in GitHub Actions CI via `--strict`).

| # | Metric | Definition / Formula | How It Is Measured |
|---|---|---|---|
| 1 | **WER (Word Error Rate)** | $\text{WER} = \frac{S + D + I}{N}$ (Levenshtein word edit distance / reference words) | `evals/stt_samples.json` reference vs. hypothesis transcripts |
| 2 | **Response Latency** | End-to-end turn duration (P50 / P95 / P99 / Avg ms) | Timed across live `VoiceSessionOrchestrator` turns |
| 3 | **Task Completion Rate** | Fraction of multi-turn business flows reaching correct DB/escalation state | 4 end-to-end flows (auth gate, Maya address update, Rohan intercept escalation, injection block) |
| 4 | **RAG Retrieval Quality** | `Recall@1`, `Recall@3`, `MRR` | `evals/golden_dataset.json` against policy corpus |
| 5 | **Tool Success Rate** | Fraction of authorized backend tool calls succeeding | Real `ToolRegistry` executions (KB search, auth, orders, policy, update, ticket) |
| 6 | **Hallucination Rate** | Fraction of responses fabricating unknown order IDs or leaking unauthenticated data | Automated assertion over every emitted reply |
| 7 | **Throughput** | Concurrent voice turns/sec & async Kafka events/sec | 10 concurrent sessions + full worker queue drain |
| 8 | **API Cost / Conversation** | Token usage × provider rate per conversation | Persisted `token_usage` table (local actual + projected cloud estimate) |

## Running the Evaluation

```bash
python evals/run_evals.py --strict
```
