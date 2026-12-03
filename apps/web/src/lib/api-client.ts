import type {
  AgentResult,
  ErrorEnvelope,
  EvidenceRef,
  GuardianDecision,
  PaymentProposal,
  PaymentStatus,
  SseEvent,
} from "@trustpay/contracts";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly request_id: string;
  readonly details?: Record<string, unknown> | unknown[] | null;

  constructor(
    status: number,
    envelope: Partial<ErrorEnvelope> & { message?: string },
  ) {
    super(envelope.message || `Lỗi API (${status})`);
    this.name = "ApiClientError";
    this.status = status;
    this.code = envelope.code || `HTTP_${status}`;
    this.request_id = envelope.request_id || "unknown";
    this.details = envelope.details ?? null;
  }
}

export interface HealthStatus {
  status: "ok";
  service: string;
  timestamp: string;
}

export interface ReadinessStatus {
  status: "ready" | "degraded";
  payment_mode: "mock" | "sepay_sandbox";
  ai_provider_mode: "mock" | "live";
  storage_backend: "memory" | "postgres" | "unknown";
  storage_backend_configured?: "memory" | "postgres";
  degraded: boolean;
  dependencies: Record<string, string>;
  presence?: Record<string, boolean>;
}

export interface CreateChatRunRequest {
  thread_id?: string | null;
  message: string;
  media_ids?: string[];
  preferred_agents?: string[];
}

export interface ChatRunHandle {
  run_id: string;
  thread_id: string;
  status: "running" | "waiting_clarification" | "completed" | "failed";
}

export interface ChatRunEvaluation {
  verdict: "pass" | "repair" | "abstain" | "review";
  deterministic_passed: boolean;
  reason_codes: string[];
  repair_attempts_used: number;
  provider_mode?: string;
}

export interface ChatRunState {
  run_id: string;
  thread_id: string;
  status: "running" | "waiting_clarification" | "completed" | "failed";
  final_answer_vi?: string | null;
  degraded?: boolean;
  evaluation?: ChatRunEvaluation | null;
  clarification_prompt?: string | null;
  agent_results: AgentResult[];
  citations: EvidenceRef[];
  proposals: PaymentProposal[];
}

export interface ClarificationRequest {
  answers: Record<string, string>;
}

export interface CatalogProduct {
  sku: string;
  name: string;
  tenant_id: string;
  merchant_ref: string;
  unit_price_vnd: number;
  fee_vnd: number;
  stock_available: number;
  currency: "VND";
  category?: string;
}

export interface WebProductResult {
  title: string;
  url: string;
  domain?: string;
  snippet?: string;
  price_hint_vnd?: number | null;
  source_type?: string;
  trust_class?: string;
}

export interface WebProductSearchResponse {
  query?: string;
  items: WebProductResult[];
  google_shopping_url?: string | null;
  count?: number;
  status?: string;
}

export interface CreateOrderDraftRequest {
  quote_ref: string;
  sku: string;
  quantity: number;
  note?: string | null;
}

export interface OrderRecord {
  order_id: string;
  version: number;
  tenant_id: string;
  user_id: string;
  merchant_ref: string;
  status: "DRAFT" | "CONFIRMED" | "CANCELLED" | "PAID";
  subtotal_vnd: number;
  fee_vnd: number;
  total_vnd: number;
  currency: "VND";
  customer_reply_preview_vi?: string | null;
  created_at: string;
}

export interface TaskRecord {
  task_id: string;
  version: number;
  user_id: string;
  tenant_id: string;
  title: string;
  due_at: string;
  timezone: string;
  status: "DRAFT" | "CONFIRMED" | "COMPLETED" | "CANCELLED";
}

export interface ReminderRecord {
  reminder_id: string;
  user_id: string;
  tenant_id: string;
  title: string;
  remind_at: string;
  order_ref?: string | null;
  payment_id?: string | null;
  status: "SCHEDULED" | "SENT" | "CANCELLED";
}

export interface FinanceSummary {
  tenant_id: string;
  user_id: string;
  currency: "VND";
  budget_vnd: number;
  spent_vnd: number;
  reserved_vnd: number;
  available_vnd: number;
  per_tx_cap_vnd: number;
  category_totals_vnd: Record<string, number>;
  affordability_verdict?:
    | "AFFORDABLE"
    | "EXCEEDS_AVAILABLE"
    | "EXCEEDS_PER_TX_CAP"
    | "INSUFFICIENT_DATA"
    | null;
  is_empty_ledger: boolean;
  as_of: string;
}

export interface CreateProposalRequest {
  order_ref: string;
  quote_ref: string;
  agent_ref?: string;
}

export interface ProposalReviewDetail {
  proposal: PaymentProposal;
  decision: GuardianDecision;
  payment_status?: PaymentStatus | null;
  payment_id?: string | null;
  authorization_id?: string | null;
  guardian_mode?: string;
  provider_mode?: "mock" | "sepay_sandbox";
}

export interface ApprovalActionRequest {
  expected_version: number;
  canonical_terms_hash: string;
  nonce: string;
  reason?: string | null;
}

export interface ProposalDecisionResponse {
  proposal: PaymentProposal;
  decision: GuardianDecision;
  payment_status?: PaymentStatus | null;
  payment_id?: string | null;
  authorization_id?: string | null;
  guardian_mode?: string;
  provider_mode?: "mock" | "sepay_sandbox";
}

export interface MockPaymentEventRequest {
  target_state: "PAID" | "FAILED" | "CANCELLED" | "UNKNOWN";
  reason_code?: string | null;
  event_id?: string;
  amount_vnd?: number;
}

export interface RevocationOutcome {
  authorization_id: string;
  revoked: boolean;
  blocked_future_checkout: boolean;
  revoked_at: string;
}

export interface AuditEvent {
  audit_id: string;
  tenant_id?: string;
  actor_ref: string;
  correlation_id: string;
  action: string;
  outcome: string;
  reason_codes?: string[];
  timestamp: string;
  provider_mode?: string;
  authorization_id?: string | null;
  proposal_id?: string | null;
  details?: Record<string, unknown>;
}

export interface UserMemory {
  id: string;
  tenant_id: string;
  user_id: string;
  key: string;
  value: string;
  scope: "session" | "user_preference";
  consent_recorded_at: string;
  expires_at?: string | null;
}

export interface CreateMemoryRequest {
  key: string;
  value: string;
  consent_granted: true;
  ttl_days?: number;
}

export interface DeleteOutcome {
  deleted: boolean;
  resource_id: string;
  cache_invalidated: boolean;
}

export interface MediaExtractedField {
  field_name: string;
  value: string;
  field_value?: string;
  amount_vnd?: number | null;
  confidence: number;
  provenance?: string;
  user_corrected_value?: string | null;
  reviewed_at?: string | null;
}

export interface MediaExtractionResult {
  media_id: string;
  media_type: "audio" | "image";
  image_category?: "invoice" | "general_image" | null;
  ai_description?: string | null;
  ai_assessment?: string | null;
  trust_class: "UNTRUSTED_USER_MEDIA";
  transcript?: string | null;
  raw_transcript?: string | null;
  engine_mode?: string;
  duration_seconds?: number | null;
  confidence?: number | null;
  amount_vnd_hint?: number | null;
  mime_type?: string;
  byte_size?: number;
  width?: number;
  height?: number;
  raw_snippet?: string | null;
  extracted_fields: MediaExtractedField[];
  mismatch_flags?: string[];
  ocr?: Record<string, unknown> | null;
  vietqr?: Record<string, unknown> | null;
  demo_label?: string | null;
  expires_at: string;
  requires_user_review: boolean;
}

const API_BASE = "/api/v1";
export const COOKIE_SESSION_TOKEN = "cookie-session";

export function buildAuthHeaders(
  token?: string | null,
  method = "GET",
): Record<string, string> {
  if (!token) return {};
  if (token === COOKIE_SESSION_TOKEN) {
    if (["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase()) || typeof document === "undefined") {
      return {};
    }
    const csrfCookie = document.cookie
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith("__Host-trustpay_csrf=") || part.startsWith("trustpay_csrf="));
    return csrfCookie ? { "X-CSRF-Token": csrfCookie.slice(csrfCookie.indexOf("=") + 1) } : {};
  }
  if (token.startsWith("demo-token-")) {
    return { "X-Demo-Token": token };
  }
  return { Authorization: `Bearer ${token}` };
}

export function createIdempotencyKey(prefix = "web"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

async function apiFetch<T>(
  path: string,
  options: {
    method?: string;
    token?: string | null;
    body?: unknown;
    formData?: FormData;
    idempotencyKey?: string;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const {
    method = "GET",
    token,
    body,
    formData,
    idempotencyKey,
    signal,
  } = options;

  const headers: Record<string, string> = {
    Accept: "application/json",
    ...buildAuthHeaders(token, method),
  };

  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }

  let fetchBody: BodyInit | undefined;
  if (formData) {
    fetchBody = formData;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    fetchBody = JSON.stringify(body);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: fetchBody,
    signal,
    cache: "no-store",
    credentials: "same-origin",
  });

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { message: text };
    }
  }

  if (!res.ok) {
    const errObj =
      parsed && typeof parsed === "object"
        ? (parsed as Partial<ErrorEnvelope>)
        : {};
    throw new ApiClientError(res.status, {
      code: errObj.code || `HTTP_${res.status}`,
      message:
        errObj.message || `Yêu cầu thất bại với mã trạng thái ${res.status}.`,
      request_id:
        errObj.request_id || res.headers.get("x-request-id") || "unknown",
      details: errObj.details ?? null,
    });
  }

  return parsed as T;
}

// --- Health & Readiness ---

export function getHealthz(signal?: AbortSignal): Promise<HealthStatus> {
  return apiFetch<HealthStatus>("/healthz", { signal });
}

export function getReadyz(signal?: AbortSignal): Promise<ReadinessStatus> {
  return apiFetch<ReadinessStatus>("/readyz", { signal });
}

// --- Chat & Orchestration ---

export function createChatRun(
  token: string,
  payload: CreateChatRunRequest,
  idempotencyKey = createIdempotencyKey("chat"),
): Promise<ChatRunHandle> {
  return apiFetch<ChatRunHandle>("/chat/runs", {
    method: "POST",
    token,
    body: payload,
    idempotencyKey,
  });
}

export function getChatRun(
  token: string,
  runId: string,
  signal?: AbortSignal,
): Promise<ChatRunState> {
  return apiFetch<ChatRunState>(`/chat/runs/${encodeURIComponent(runId)}`, {
    token,
    signal,
  });
}

export function submitClarification(
  token: string,
  runId: string,
  payload: ClarificationRequest,
  idempotencyKey = createIdempotencyKey("clarify"),
): Promise<ChatRunHandle> {
  return apiFetch<ChatRunHandle>(
    `/chat/runs/${encodeURIComponent(runId)}/clarifications`,
    {
      method: "POST",
      token,
      body: payload,
      idempotencyKey,
    },
  );
}

// --- Commerce & Sales ---

export function getCatalogProducts(
  token: string,
  params?: { q?: string; max_price_vnd?: number; limit?: number },
): Promise<{ items: CatalogProduct[] }> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.max_price_vnd !== undefined) {
    qs.set("max_price_vnd", String(Math.trunc(params.max_price_vnd)));
  }
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiFetch<{ items: CatalogProduct[] }>(`/catalog/products${suffix}`, {
    token,
  });
}

export function searchWebProducts(
  token: string,
  q: string,
  maxPriceVnd?: number,
): Promise<WebProductSearchResponse> {
  const qs = new URLSearchParams();
  if (q.trim()) qs.set("q", q.trim());
  if (maxPriceVnd !== undefined && Number.isFinite(maxPriceVnd) && maxPriceVnd > 0) {
    qs.set("max_price_vnd", String(Math.trunc(maxPriceVnd)));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiFetch<WebProductSearchResponse>(`/commerce/web-search${suffix}`, {
    token,
  });
}

export function createOrderDraft(
  token: string,
  payload: CreateOrderDraftRequest,
  idempotencyKey = createIdempotencyKey("order"),
): Promise<OrderRecord> {
  return apiFetch<OrderRecord>("/orders/drafts", {
    method: "POST",
    token,
    body: payload,
    idempotencyKey,
  });
}

export function confirmOrder(
  token: string,
  orderId: string,
  expectedVersion: number,
  idempotencyKey = createIdempotencyKey("confirm-order"),
): Promise<OrderRecord> {
  return apiFetch<OrderRecord>(
    `/orders/${encodeURIComponent(orderId)}/confirm`,
    {
      method: "POST",
      token,
      body: { expected_version: expectedVersion },
      idempotencyKey,
    },
  );
}

export function getOrder(token: string, orderId: string): Promise<OrderRecord> {
  return apiFetch<OrderRecord>(`/orders/${encodeURIComponent(orderId)}`, {
    token,
  });
}

// --- Finance, Tasks & Reminders ---

export function getFinanceSummary(
  token: string,
  params?: { month?: string; proposed_amount_vnd?: number },
): Promise<FinanceSummary> {
  const qs = new URLSearchParams();
  if (params?.month) qs.set("month", params.month);
  if (params?.proposed_amount_vnd !== undefined) {
    qs.set(
      "proposed_amount_vnd",
      String(Math.trunc(params.proposed_amount_vnd)),
    );
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiFetch<FinanceSummary>(`/finance/summary${suffix}`, { token });
}

export function getTasks(token: string): Promise<{ items: TaskRecord[] }> {
  return apiFetch<{ items: TaskRecord[] }>("/tasks", { token });
}

export function confirmTask(
  token: string,
  taskId: string,
  expectedVersion: number,
  idempotencyKey = createIdempotencyKey("confirm-task"),
): Promise<TaskRecord> {
  return apiFetch<TaskRecord>(`/tasks/${encodeURIComponent(taskId)}/confirm`, {
    method: "POST",
    token,
    body: { expected_version: expectedVersion },
    idempotencyKey,
  });
}

export function getReminders(
  token: string,
): Promise<{ items: ReminderRecord[] }> {
  return apiFetch<{ items: ReminderRecord[] }>("/reminders", { token });
}

// --- Guardian Proposals, Checkout & Audit ---

export function createProposal(
  token: string,
  payload: CreateProposalRequest,
  idempotencyKey = createIdempotencyKey("proposal"),
): Promise<PaymentProposal> {
  return apiFetch<PaymentProposal>("/guardian/proposals", {
    method: "POST",
    token,
    body: payload,
    idempotencyKey,
  });
}

export function getProposal(
  token: string,
  proposalId: string,
): Promise<ProposalReviewDetail> {
  return apiFetch<ProposalReviewDetail>(
    `/guardian/proposals/${encodeURIComponent(proposalId)}`,
    { token },
  );
}

export function approveProposal(
  token: string,
  proposalId: string,
  payload: ApprovalActionRequest,
  idempotencyKey = createIdempotencyKey("approve"),
): Promise<ProposalDecisionResponse> {
  return apiFetch<ProposalDecisionResponse>(
    `/guardian/proposals/${encodeURIComponent(proposalId)}/approve`,
    {
      method: "POST",
      token,
      body: payload,
      idempotencyKey,
    },
  );
}

export function rejectProposal(
  token: string,
  proposalId: string,
  payload: ApprovalActionRequest,
  idempotencyKey = createIdempotencyKey("reject"),
): Promise<ProposalDecisionResponse> {
  return apiFetch<ProposalDecisionResponse>(
    `/guardian/proposals/${encodeURIComponent(proposalId)}/reject`,
    {
      method: "POST",
      token,
      body: payload,
      idempotencyKey,
    },
  );
}

export function evaluateProposal(
  token: string,
  proposalId: string,
): Promise<GuardianDecision> {
  return apiFetch<GuardianDecision>(
    `/guardian/proposals/${encodeURIComponent(proposalId)}/evaluate`,
    {
      method: "POST",
      token,
    },
  );
}

export function initiateCheckout(
  token: string,
  paymentOrProposalId: string,
  idempotencyKey = createIdempotencyKey("checkout"),
  options?: { simulate_timeout?: boolean },
): Promise<PaymentStatus> {
  return apiFetch<PaymentStatus>(
    `/guardian/payments/${encodeURIComponent(paymentOrProposalId)}/checkout`,
    {
      method: "POST",
      token,
      body: options?.simulate_timeout ? { simulate_timeout: true } : undefined,
      idempotencyKey,
    },
  );
}

export function getPaymentStatus(
  token: string,
  paymentId: string,
): Promise<PaymentStatus> {
  return apiFetch<PaymentStatus>(
    `/guardian/payments/${encodeURIComponent(paymentId)}`,
    { token },
  );
}

export function sendMockProviderEvent(
  token: string,
  paymentId: string,
  payload: MockPaymentEventRequest,
  idempotencyKey = createIdempotencyKey("mock-event"),
): Promise<PaymentStatus> {
  return apiFetch<PaymentStatus>(
    `/guardian/payments/${encodeURIComponent(paymentId)}/mock-event`,
    {
      method: "POST",
      token,
      body: payload,
      idempotencyKey,
    },
  );
}

export function revokeAuthorization(
  token: string,
  authorizationId: string,
  idempotencyKey = createIdempotencyKey("revoke"),
): Promise<RevocationOutcome> {
  return apiFetch<RevocationOutcome>(
    `/guardian/authorizations/${encodeURIComponent(authorizationId)}/revoke`,
    {
      method: "POST",
      token,
      idempotencyKey,
    },
  );
}

export function getAuditEvents(
  token: string,
  limit = 50,
): Promise<{ items: AuditEvent[]; count?: number; guardian_mode?: string }> {
  return apiFetch<{ items: AuditEvent[]; count?: number; guardian_mode?: string }>(
    `/audit?limit=${limit}`,
    { token },
  );
}

// --- Memory ---

export function listMemories(token: string): Promise<{ items: UserMemory[] }> {
  return apiFetch<{ items: UserMemory[] }>("/memory", { token });
}

export function createMemory(
  token: string,
  payload: CreateMemoryRequest,
): Promise<UserMemory> {
  return apiFetch<UserMemory>("/memory", {
    method: "POST",
    token,
    body: payload,
  });
}

export function deleteMemory(
  token: string,
  memoryId?: string,
): Promise<DeleteOutcome> {
  const qs = memoryId ? `?id=${encodeURIComponent(memoryId)}` : "";
  return apiFetch<DeleteOutcome>(`/memory${qs}`, {
    method: "DELETE",
    token,
  });
}

// --- Media (STT / OCR / VietQR) ---

export function uploadAudio(
  token: string,
  file: Blob,
  filename = "voice.webm",
  locale = "vi-VN",
): Promise<MediaExtractionResult> {
  const formData = new FormData();
  formData.append("file", file, filename);
  formData.append("locale", locale);
  return apiFetch<MediaExtractionResult>("/media/audio", {
    method: "POST",
    token,
    formData,
  });
}

export function uploadImage(
  token: string,
  file: Blob,
  options?: {
    filename?: string;
    parseQr?: boolean;
    qrOnly?: boolean;
    qrPayloadOverride?: string;
    expectedAmountVnd?: number;
    expectedMerchant?: string;
  },
): Promise<MediaExtractionResult> {
  const formData = new FormData();
  formData.append("file", file, options?.filename || "receipt.png");
  formData.append("parse_qr", String(options?.parseQr ?? true));
  if (options?.qrOnly) formData.append("qr_only", "true");
  if (options?.qrPayloadOverride) {
    formData.append("qr_payload_override", options.qrPayloadOverride);
  }
  if (options?.expectedAmountVnd !== undefined) {
    formData.append(
      "expected_amount_vnd",
      String(Math.trunc(options.expectedAmountVnd)),
    );
  }
  if (options?.expectedMerchant) {
    formData.append("expected_merchant", options.expectedMerchant);
  }
  return apiFetch<MediaExtractionResult>("/media/image", {
    method: "POST",
    token,
    formData,
  });
}

export function cleanupExpiredMedia(
  token: string,
): Promise<{ purged_count: number; cleaned_at: string }> {
  return apiFetch<{ purged_count: number; cleaned_at: string }>(
    "/media/cleanup-expired",
    {
      method: "POST",
      token,
    },
  );
}

// --- SSE Streaming with Cursor, Deduplication, and Run Snapshot Fallback ---

export interface SubscribeRunEventsOptions {
  initialCursor?: number;
  onSnapshotFallback?: (state: ChatRunState) => void;
  onComplete?: () => void;
  maxReconnects?: number;
}

export function subscribeRunEvents(
  runId: string,
  token: string,
  onEvent: (event: SseEvent) => void,
  onError?: (err: Error) => void,
  options: SubscribeRunEventsOptions = {},
): () => void {
  const maxReconnects = options.maxReconnects ?? 3;
  const seenEventIds = new Set<string>();
  let lastCursor = options.initialCursor ?? 0;
  let unsubscribed = false;
  let closed = false;
  let reconnectCount = 0;
  let activeController: AbortController | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  const isTerminal = (eventType: string) =>
    eventType === "run.completed" ||
    eventType === "run.failed" ||
    eventType === "clarification.required";

  const triggerSnapshotFallback = async () => {
    try {
      const state = await getChatRun(token, runId);
      if (!unsubscribed) {
        options.onSnapshotFallback?.(state);
        if (
          state.status === "completed" ||
          state.status === "failed" ||
          state.status === "waiting_clarification"
        ) {
          closed = true;
          options.onComplete?.();
        }
      }
    } catch (err) {
      if (!unsubscribed) {
        onError?.(err instanceof Error ? err : new Error(String(err)));
      }
    }
  };

  const connect = async () => {
    if (closed) return;
    activeController = new AbortController();

    const headers: Record<string, string> = {
      Accept: "text/event-stream",
      ...buildAuthHeaders(token),
    };
    if (lastCursor > 0) {
      headers["Last-Event-ID"] = String(lastCursor);
    }

    try {
      const url = `${API_BASE}/chat/runs/${encodeURIComponent(runId)}/events?cursor=${lastCursor}`;
      const response = await fetch(url, {
        method: "GET",
        headers,
        signal: activeController.signal,
        cache: "no-store",
      });

      if (!response.ok || !response.body) {
        throw new Error(`SSE stream trả về mã ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let reachedTerminal = false;

      const processBlock = (rawBlock: string) => {
        const lines = rawBlock.split(/\r?\n/);
        const dataLines: string[] = [];
        let frameId: string | undefined;

        for (const line of lines) {
          if (!line || line.startsWith(":")) continue;
          if (line.startsWith("id:")) {
            frameId = line.slice(3).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trimStart());
          }
        }

        if (dataLines.length === 0) return;
        const jsonText = dataLines.join("\n");
        let parsed: SseEvent;
        try {
          parsed = JSON.parse(jsonText) as SseEvent;
        } catch {
          return;
        }

        const dedupeKey = parsed.event_id || frameId || `${parsed.cursor}:${parsed.event_type}`;
        if (seenEventIds.has(dedupeKey)) {
          return;
        }
        seenEventIds.add(dedupeKey);

        if (typeof parsed.cursor === "number" && parsed.cursor > lastCursor) {
          lastCursor = parsed.cursor;
        } else if (frameId && /^\d+$/.test(frameId)) {
          lastCursor = Math.max(lastCursor, Number(frameId));
        }

        onEvent(parsed);
        if (isTerminal(parsed.event_type)) {
          reachedTerminal = true;
        }
      };

      while (!closed) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary = buffer.indexOf("\n\n");
        let crlfBoundary = buffer.indexOf("\r\n\r\n");
        while (boundary !== -1 || crlfBoundary !== -1) {
          let splitIdx: number;
          let sepLen: number;
          if (boundary !== -1 && (crlfBoundary === -1 || boundary < crlfBoundary)) {
            splitIdx = boundary;
            sepLen = 2;
          } else {
            splitIdx = crlfBoundary;
            sepLen = 4;
          }
          const block = buffer.slice(0, splitIdx);
          buffer = buffer.slice(splitIdx + sepLen);
          if (block.trim()) {
            processBlock(block);
          }
          boundary = buffer.indexOf("\n\n");
          crlfBoundary = buffer.indexOf("\r\n\r\n");
        }
      }

      if (buffer.trim() && !closed) {
        processBlock(buffer);
      }

      if (closed) return;

      if (reachedTerminal) {
        closed = true;
        await triggerSnapshotFallback();
        options.onComplete?.();
        return;
      }

      // Stream closed without terminal event — fallback to canonical GET /chat/runs/{id} and reconnect if still running
      await triggerSnapshotFallback();
      if (!closed && reconnectCount < maxReconnects) {
        reconnectCount += 1;
        reconnectTimer = setTimeout(() => {
          void connect();
        }, 750 * reconnectCount);
      }
    } catch (err) {
      if (closed || activeController?.signal.aborted) {
        return;
      }
      await triggerSnapshotFallback();
      if (!closed && reconnectCount < maxReconnects) {
        reconnectCount += 1;
        reconnectTimer = setTimeout(() => {
          void connect();
        }, 1000 * reconnectCount);
      } else if (!closed) {
        onError?.(err instanceof Error ? err : new Error(String(err)));
      }
    }
  };

  void connect();

  return () => {
    unsubscribed = true;
    closed = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
    }
    activeController?.abort();
  };
}
