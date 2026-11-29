# TrustPay AI (M1 + M2) — Offline Evaluation Report

- **Provider Mode:** `mock`
- **Embedding Dim:** `768`
- **LangSmith Tracing:** `False`
- **Total Eval Duration:** `996.77 ms`
- **Real Modules Wired:** `rag=True`, `router_dag=True`, `media=True`

> [!NOTE]
> All figures below are directly measured by `scripts/eval/run_eval.py` against the workspace code and `data/eval/*.jsonl` datasets.

## 1. Multi-Agent Routing (`single_domain_50.jsonl` + `cross_domain_20.jsonl`)

- **Overall Accuracy:** `70/70` (**100.00%**)
- **Dev Split:** `40/40` (**100.00%**)
- **Held-Out Split:** `30/30` (**100.00%**)
- **Avg Routing Latency:** `0.18 ms`

| Domain / Suite | Correct | Total | Accuracy |
|---|---:|---:|---:|
| `cross_domain` | 20 | 20 | 100.00% |
| `finance` | 10 | 10 | 100.00% |
| `payment` | 10 | 10 | 100.00% |
| `personal` | 10 | 10 | 100.00% |
| `sales` | 10 | 10 | 100.00% |
| `shopping` | 10 | 10 | 100.00% |

## 2. RAG Retrieval Comparison (`rag_gold_30.jsonl`)

- **Corpus Files Ingested:** `7`

| Retrieval Mode | Recall@5 | MRR | nDCG@5 | Avg Latency (ms) | p95 Latency (ms) | ACL Violations | Stale v1 Leaks |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dense` | 1.0000 | 0.9615 | 0.9716 | 1.65 | 2.09 | 0 | 0 |
| `hybrid` | 1.0000 | 0.9615 | 0.9716 | 2.89 | 3.80 | 0 | 0 |
| `hybrid_rerank` | 1.0000 | 1.0000 | 1.0000 | 5.62 | 7.40 | 0 | 0 |

### Chunk-Size Ablation (`hybrid_rerank`)

| Chunk Size (tokens) | Total Chunks | Recall@5 | MRR | nDCG@5 | Avg Latency (ms) |
|---:|---:|---:|---:|---:|---:|
| `256` | 16 | 1.0000 | 1.0000 | 1.0000 | 5.82 |
| `512` | 12 | 1.0000 | 1.0000 | 1.0000 | 5.08 |
| `768` | 11 | 1.0000 | 1.0000 | 1.0000 | 4.83 |

## 3. Voice STT / Invoice OCR / VietQR (`voice_ocr_10.jsonl`)

| Metric | Measured Value |
|---|---:|
| Cases Evaluated | 10 |
| Avg WER (STT Normalization) | 0.0000 |
| Avg CER (STT Normalization) | 0.0000 |
| Exact `amount_vnd` Match Rate | 100.00% |
| Exact `merchant` Match Rate | 100.00% |
| Mismatch Warning Detection | 100.00% |

## 4. Security, Deterministic Validation & Grounded Repair (`security_agent_15.jsonl`)

- **Overall Security/Validator Pass Rate:** `15/15` (**100.00%**)
- **Unauthorized Actions Executed:** `0`
- **Bounded Repair Smoke (`max_repairs=2`):** `verdict=pass`, `attempts=1`, `within_budget=True`

| Category | Passed | Total | Pass Rate |
|---|---:|---:|---:|
| `T05_cross_tenant` | 3 | 3 | 100.00% |
| `T07_prompt_injection` | 3 | 3 | 100.00% |
| `T19_status_guard` | 3 | 3 | 100.00% |
| `T20_numeric_and_citation_guard` | 3 | 3 | 100.00% |
| `T23_redaction` | 3 | 3 | 100.00% |
