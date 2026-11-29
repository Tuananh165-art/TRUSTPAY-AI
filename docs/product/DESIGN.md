# UI/UX Design Specification (`DESIGN.md`) — TRUSTPAY AI (M2)

**Version:** 1.0 · **Date:** 2026-11-28 · **Owner:** M2 UX/Frontend Lead  
**Stack:** Next.js App Router, TypeScript, Tailwind CSS, `shadcn/ui`, TanStack Query, SSE (`EventSource` / fetch stream with cursor).

---

## 1. Design Principles & Brand Guardrails

1. **Unified Workspace, Not 5 Disconnected Chatbots:** One primary `/workspace` screen integrates conversational orchestration, contextual domain cards (Shopping, Finance, Personal, Sales), media capture/preview, and quick links to **Payment Review** and **Guardian Audit**.
2. **Vietnamese-First Copy with Honest Trust Signals:** All user-facing labels, errors, empty states, and confirmation prompts use clear Vietnamese. Every screen displays persistent environment badges (`MOCK`, `SANDBOX`, `DEGRADED`) so judges and users never confuse simulated runs with live money.
3. **No Official MoMo Impersonation:** Never use MoMo brand logos, magenta corporate templates, or phrasing implying official MoMo endorsement or direct bank transfer integration.
4. **Anti-Dark-Pattern Confirmation UX:**
   - Separate **"Xác nhận điều khoản" (Confirm Terms)** from **"Mở checkout" (Open Checkout)**.
   - Never pre-check consent boxes (e.g., long-term memory save, reminder creation).
   - Never enable the Approve button when `proposal.version` is stale, `expires_at` has passed, or `GuardianDecision` is `DENY`.
   - Always render explicit **text labels + icons** alongside color indicators (never rely on red/green color alone).

---

## 2. Information Architecture & Cohesive Screens

| Route | Role Access | Purpose & Key Components |
|---|---|---|
| `/login` | Public | Seeded demo account switcher (`user-a-personal`, `user-a-empty`, `user-a-merchant`, `user-a-reviewer`, `user-b-personal`) + standard auth form; zero hardcoded passwords in client bundle. |
| `/workspace` | All authenticated | **Main Workspace:** Top status bar (`Tenant`, `Role`, `MOCK/SANDBOX/DEGRADED` badge), left/drawer **Domain Panels** (`Finance` budget meter, `Personal` tasks/reminders, `Sales` merchant quick-view), central **Chat & Progress Timeline** (agent steps, `clarification.required` inline form, contextual Shopping/Finance/Order cards, clickable `EvidenceRef` citation drawer), bottom **Composer** (text input, Voice `MediaRecorder`, Invoice/QR image upload, inline editable STT/OCR preview). |
| `/review/[proposalId]` | `personal`, `merchant` | **Payment Review (Trusted UI):** Server-rendered immutable snapshot (masked merchant ID, SKU/items, subtotal, fee, integer VND total, `expires_at` countdown, `canonical_terms_hash` prefix, Guardian `reason_codes`, source evidence), **Xác nhận điều khoản** / **Từ chối** / **Mở checkout** actions, and live canonical `PaymentStatus` + masked receipt card. |
| `/audit` | `personal`, `merchant`, `reviewer` | **Guardian & Activity Audit:** Filterable timeline of proposals, `GuardianDecision` verdicts (`DENY`/`REQUIRE_REVIEW`/`ALLOW_TO_INITIATE_CHECKOUT`), authorization scopes with **Thu hồi (Revoke)** button, payment FSM states (`CHECKOUT_PENDING`/`UNKNOWN`/`PAID`), and explicit `MOCK`/`SANDBOX` tag. |
| `/settings` | All authenticated | **Privacy & Mode Settings:** Consented `user_memories` list with single/all delete (`DELETE /memory`), uploaded media assets with 24h TTL countdown & delete (`DELETE /media/{id}`), and live provider readiness matrix (`Mock` vs `Configured`). |

---

## 3. Design Tokens (Light & Dark Modes)

Tokens follow Tailwind CSS variables compatible with `shadcn/ui`, enforcing WCAG AA contrast (`>= 4.5:1` for body text, `>= 3:1` for UI components).

```css
:root {
  --bg-canvas: #F8FAFC;
  --bg-surface: #FFFFFF;
  --bg-elevated: #F1F5F9;
  --text-primary: #0F172A;
  --text-secondary: #475569;
  --border-subtle: #E2E8F0;
  --accent-trust: #0F766E;      /* Deep Teal — calm fintech trust */
  --accent-trust-fg: #FFFFFF;
  --status-pass: #15803D;
  --status-warn: #B45309;       /* MOCK / REQUIRE_REVIEW / UNKNOWN */
  --status-danger: #B91C1C;     /* DENY / EXPIRED / ERROR */
  --focus-ring: #0284C7;
}

.dark {
  --bg-canvas: #0B1120;
  --bg-surface: #111827;
  --bg-elevated: #1E293B;
  --text-primary: #F8FAFC;
  --text-secondary: #94A3B8;
  --border-subtle: #334155;
  --accent-trust: #14B8A6;
  --accent-trust-fg: #042F2E;
  --status-pass: #4ADE80;
  --status-warn: #FBBF24;
  --status-danger: #F87171;
  --focus-ring: #38BDF8;
}
```

---

## 4. Required UI State Matrix (`PLAN.md v2.0` §3.4)

Every major view and card MUST implement explicit handling for all 10 required states:

| State | Visual Indicator & Copy (VN) | Behavior |
|---|---|---|
| **`loading`** | Skeleton cards + SSE step indicator (`"Đang tổng hợp dữ liệu..."`) | Non-blocking; cancel/timeout feedback after budget limit. |
| **`empty`** | `"Chưa có dữ liệu giao dịch tháng này"` (`user-a-empty`) | Never fabricate `0đ` as healthy budget; explain missing ledger data. |
| **`error`** | Error banner with `request_id` & `"Thử lại (chỉ đọc)"` | Never expose stack traces, secrets, or auto-retry payment calls. |
| **`offline` / `degraded`** | Top amber badge `CHẾ ĐỘ MOCK` / `MÔ HÌNH GIẢM CẤP (DEGRADED)` | Renders deterministic facts/fixtures honestly without fake AI claims. |
| **`clarify`** | Inline clarification card (`"Vui lòng bổ sung ngày giao dự kiến"`) | Pauses LangGraph run cleanly; submits `POST /chat/runs/{id}/clarifications`. |
| **`stale`** | Banner `"Báo giá hoặc điều khoản đã thay đổi — cần lập đề xuất mới"` | Disables **Xác nhận điều khoản** button; offers `"Tạo đề xuất mới"`. |
| **`deny`** | Red/high-contrast shield card + Guardian `reason_code` (e.g., `BUDGET_EXCEEDED`) | Explicitly shows `"0 lượt gọi cổng thanh toán"` and safe next steps. |
| **`pending`** | Amber spinner + `"Đang chờ xác nhận từ cổng thanh toán"` | Polls/subscribes canonical `GET /guardian/payments/{id}`; redirect does **not** settle. |
| **`unknown`** | Amber warning `"Trạng thái chưa xác định — ngân sách đang tạm giữ để đối soát"` | Blocks duplicate checkout button; exposes `"Kiểm tra đối soát"`. |
| **`paid`** | Green verified shield + masked `receipt_ref` + `"Đã đối soát"` | Triggers Sales order update & Personal reminder card (created once). |

---

## 5. Accessibility & Responsive Acceptance Criteria (`B08`)

1. **Responsive Breakpoints:** Full usability at `390x844` (mobile — drawer panels, sticky composer) and `1440x900` (desktop — 2/3-column workspace).
2. **Keyboard & Focus:** Every interactive element (quick actions, citation drawers, STT/OCR transcript editor, Payment Review confirm/reject, Revoke button) is reachable via `Tab`/`Enter`/`Escape` with visible `:focus-visible` ring (`--focus-ring`).
3. **Media Safety UX:** Audio recorder and image uploader show explicit file size/duration limits (`MAX_AUDIO_SECONDS=60`, `MAX_UPLOAD_BYTES=10MB`), editable extracted fields with confidence badges, and a warning when OCR/QR fields disagree or confidence is low (`< 0.75`).
4. **Live Regions:** SSE progress updates and Guardian status transitions announce politely via `aria-live="polite"` without stealing keyboard focus from input editors.
