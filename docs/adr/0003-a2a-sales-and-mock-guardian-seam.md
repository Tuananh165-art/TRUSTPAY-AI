# ADR-0003: Two-Process Sales A2A Server & `GuardianClient` Port Seam

- **Status:** Accepted
- **Date:** 2026-11-28
- **Owners:** M1 (`A07`, `A09`) + M2 (`B02`, `B04`) · **Interface with:** M3 (`C01–C04`)
- **Context:** `PLAN.md v2.0` requires (1) at least one real two-process A2A SDK integration in the primary shopping flow (`Orchestrator -> Sales Agent`), and (2) an independent `AgentPay Guardian` (`M3`) in Go (`:8080`) that M1/M2 must not block on during Days 1–3.

---

## Decisions

1. **Two-Process Sales A2A Server (`app.sales_a2a_server` on `:8002`):**
   - Rather than duplicating business logic into a second repository, the Sales A2A server resides inside `services/ai/app/sales_a2a_server.py` (with `app/a2a/{auth,sales_executor}.py`), imports shared `app.core` contracts and `app.storage`, and runs as an **independent OS process / Docker service** (`127.0.0.1:8002`).
   - Built with official `a2a-sdk[http-server]` exposing an Agent Card and skill `merchant_catalog_quote`, returning typed `QuoteSnapshot` + `EvidenceRef` (`trust_class = UNTRUSTED_A2A_PEER` until validated against internal catalog/merchant rules).
   - **Security (`T08`):** `SalesA2AClient` (`app/clients/sales_a2a_client.py`) enforces `A2A_TRUSTED_PEERS` host allowlist (SSRF defense), attaches signed peer credentials (`A2A_SHARED_SECRET`), and applies strict request timeouts. Untrusted agent cards or peer URLs cannot expand tool permissions or trigger arbitrary fetches.

2. **`GuardianClient` Port Seam (`services/ai/app/clients/guardian_client.py`):**
   - M1/M2 never reaches directly into M3's database tables or payment provider secrets. All proposal submissions, evaluations, approvals, checkout initiations, status polls, and authorization revocations traverse `GuardianClient`:
     - `MockGuardianClient` (default when `PAYMENT_MODE=mock` and Guardian service is absent/local): enforces exact `worked_example.json` rules (`per_tx_cap_vnd=1,500,000`, `available_vnd=2,300,000`), `canonical_terms_hash` integrity, state FSM (`DRAFT -> PROPOSED -> REVIEW_REQUIRED -> APPROVED -> AUTHORIZED -> CHECKOUT_PENDING -> PAID | DENIED | UNKNOWN`), reservation math, and `provider_call_count` invariants (`0` on deny/unapproved).
     - `HttpGuardianClient`: speaks the frozen `/api/v1/guardian/*` HTTP contract (`packages/contracts/openapi.yaml`) to M3's Go service (`GUARDIAN_INTERNAL_URL=http://127.0.0.1:8080`).

## Consequences

- **Positive:** M1 and M2 can complete and test `A07`, `A09`, `B02`, `B04`, `B06`, `B07`, and `B08` end-to-end before M3 finishes `C04/C05`; swapping `MockGuardianClient -> HttpGuardianClient` requires zero changes to UI or LangGraph orchestration logic.
- **Negative / Trade-offs:** `MockGuardianClient` simulates Guardian policy without real AP2 cryptographic verification; therefore integration reports MUST label mock-Guardian runs as `MOCK` and never claim `C04` AP2 proof verification is complete until tested against M3's live service.
- **Revisit Condition:** Any schema change to `PaymentProposal`, `GuardianDecision`, or `PaymentStatus` requires updating `packages/contracts/` and running cross-language fixture validation across Python, TypeScript, and Go.
