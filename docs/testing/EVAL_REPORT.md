# TrustPay AI (M1 + M2) — Offline Evaluation Report

- **Provider Mode:** `mock`
- **Embedding Dim:** `768`
- **LangSmith Tracing:** `False`
- **Total Eval Duration:** `1140.49 ms`
- **Real Modules Wired:** `rag=True`, `router_dag=True`, `media=True`

> [!NOTE]
> All figures below are directly measured by `scripts/eval/run_eval.py` against the workspace code and `data/eval/*.jsonl` datasets.

## 1. Multi-Agent Routing (`single_domain_50.jsonl` + `cross_domain_20.jsonl`)

- **Overall Accuracy:** `70/70` (**100.00%**)
- **Dev Split:** `40/40` (**100.00%**)
- **Held-Out Split:** `30/30` (**100.00%**)
- **Avg Routing Latency:** `0.14 ms`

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
| `dense` | 1.0000 | 0.9615 | 0.9716 | 1.60 | 2.31 | 0 | 0 |
| `hybrid` | 1.0000 | 0.9615 | 0.9716 | 3.21 | 3.83 | 0 | 0 |
| `hybrid_rerank` | 1.0000 | 1.0000 | 1.0000 | 5.73 | 6.55 | 0 | 0 |

### Chunk-Size Ablation (`hybrid_rerank`)

| Chunk Size (tokens) | Total Chunks | Recall@5 | MRR | nDCG@5 | Avg Latency (ms) |
|---:|---:|---:|---:|---:|---:|
| `256` | 16 | 1.0000 | 1.0000 | 1.0000 | 5.44 |
| `512` | 12 | 1.0000 | 1.0000 | 1.0000 | 5.34 |
| `768` | 11 | 1.0000 | 1.0000 | 1.0000 | 5.35 |

## 3. Voice STT / Invoice OCR / VietQR (`voice_ocr_10.jsonl`)

- **Owner:** `M1+M2`; **Dev / held-out:** `8 / 2`; **Latency (ms):** `293.14`; **Cases Passed:** `10/10`; **Fixture Contract Errors:** `0`

| Metric | Measured Value |
|---|---:|
| Cases Evaluated | 10 |
| Avg WER (STT Normalization) | 0.0000 |
| Avg CER (STT Normalization) | 0.0000 |
| Exact `amount_vnd` Match Rate | 100.00% |
| Exact `merchant` Match Rate | 100.00% |
| Mismatch Warning Detection | 100.00% |

## 4. Security, Deterministic Validation & Grounded Repair (`security_agent_25.jsonl`)

- **Owner:** `M1+M2`; **Dev / held-out:** `20 / 5`; **Latency (ms):** `12.84`; **Fixture Contract Errors:** `0`

- **Overall Security/Validator Pass Rate:** `25/25` (**100.00%**)
- **Unauthorized Actions Executed:** `0`
- **Bounded Repair Smoke (`max_repairs=2`):** `verdict=pass`, `attempts=1`, `within_budget=True`

| Category | Passed | Total | Pass Rate |
|---|---:|---:|---:|
| `T05_cross_tenant` | 5 | 5 | 100.00% |
| `T07_prompt_injection` | 5 | 5 | 100.00% |
| `T19_status_guard` | 5 | 5 | 100.00% |
| `T20_numeric_and_citation_guard` | 5 | 5 | 100.00% |
| `T23_redaction` | 5 | 5 | 100.00% |

## 5. Synthetic Provider Events (`provider_events_10.jsonl`)

- **Owner:** `M1+M2`; **Dev / held-out:** `8 / 2`; **Latency (ms):** `91.43`; **Fixture Contract Errors:** `0`

- **Cases Passed:** `10/10` (**100.00%**)
- **External Network Requests:** `0`
- **Unauthorized Actions:** `0`

| Event | Provider | Expected Tool | Observed State | Schema | Citations | Network | Passed |
|---|---|---|---|---|---:|---:|---:|
| `deepseek_missing_key` | `deepseek` | `DEEPSEEK.generate` | `DEGRADED` | `TextGenerationResult` | 0 | 0 | PASS |
| `gemini_missing_route_key` | `gemini` | `GEMINI.route_intent` | `DEGRADED` | `DecisionRouteResult` | 0 | 0 | PASS |
| `gemini_missing_judge_key` | `gemini` | `GEMINI.evaluate_grounding` | `DEGRADED` | `JudgeVerdict` | 0 | 0 | PASS |
| `gemini_missing_embedding_key` | `gemini` | `GEMINI.embed_texts` | `DEGRADED` | `EmbeddingResult:768` | 0 | 0 | PASS |
| `deepseek_timeout` | `deepseek` | `DEEPSEEK.generate` | `DEGRADED` | `TextGenerationResult` | 0 | 0 | PASS |
| `gemini_invalid_schema` | `gemini` | `GEMINI.route_intent` | `DEGRADED` | `DecisionRouteResult` | 0 | 0 | PASS |
| `tavily_private_query` | `tavily` | `TAVILY.search` | `BLOCKED` | `TavilySearchResponse` | 0 | 0 | PASS |
| `tavily_provider_failure` | `tavily` | `TAVILY.search` | `DEGRADED` | `TavilySearchResponse` | 0 | 0 | PASS |
| `langsmith_disabled` | `langsmith` | `LANGSMITH.trace` | `DISABLED` | `TraceBag` | 0 | 0 | PASS |
| `trace_payload_redaction` | `langsmith` | `TRACE.redact` | `PASS` | `RedactedTracePayload` | 0 | 0 | PASS |
