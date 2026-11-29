/**
 * TRUSTPAY-AI Shared TypeScript Contracts
 * Matches packages/contracts/schemas/*.schema.json and openapi.yaml (v1).
 * Money values are ALWAYS integer VND in the safe JS integer range [0, 9007199254740991].
 */

export const MAX_SAFE_VND = 9_007_199_254_740_991;

export type UserRole = "personal" | "merchant" | "reviewer" | "service";

export type AuthSource = "supabase_jwt" | "demo_session" | "service_token";

export interface RequestContext {
  request_id: string;
  user_id: string;
  tenant_id: string;
  session_id: string;
  thread_id?: string | null;
  role: UserRole;
  locale: string;
  timezone: string;
  auth_source?: AuthSource;
  issued_at?: string;
}

export type EvidenceSourceType =
  | "knowledge_chunk"
  | "catalog_product"
  | "a2a_quote"
  | "ledger_entry"
  | "order_record"
  | "task_record"
  | "web_search"
  | "media_ocr"
  | "media_stt"
  | "media_qr"
  | "policy_rule";

export type TrustClass =
  | "TRUSTED_INTERNAL"
  | "UNTRUSTED_WEB"
  | "UNTRUSTED_A2A_PEER"
  | "UNTRUSTED_USER_MEDIA";

export interface EvidenceRef {
  id: string;
  source_type: EvidenceSourceType;
  source_uri: string;
  document_version: string;
  span: string;
  retrieved_at: string;
  trust_class: TrustClass;
  title?: string | null;
  snippet?: string | null;
  confidence?: number | null;
  stale?: boolean;
}

export interface ErrorEnvelope {
  code: string;
  message: string;
  request_id: string;
  details?: Record<string, unknown> | unknown[] | null;
}

export type AgentId =
  | "shopping"
  | "personal"
  | "sales"
  | "finance"
  | "payment"
  | "orchestrator"
  | "evaluator";

export type AgentStatus =
  | "completed"
  | "clarify_required"
  | "degraded"
  | "failed"
  | "abstained";

export interface AgentFact {
  key: string;
  value: string | number | boolean;
  unit: string;
  evidence_ids: string[];
}

export type AgentProposalType =
  | "order_draft"
  | "task_draft"
  | "payment_proposal"
  | "memory_preference";

export interface AgentProposalRef {
  type: AgentProposalType;
  resource_ref: string;
  version: number;
  requires_confirmation: boolean;
}

export interface AgentMetrics {
  latency_ms: number;
  tool_calls: number;
  model_id?: string | null;
  token_count?: number | null;
  fallback_used?: boolean;
}

export interface AgentResult {
  request_id: string;
  step_id: string;
  agent_id: AgentId;
  status: AgentStatus;
  summary: string;
  facts: AgentFact[];
  evidence: EvidenceRef[];
  proposals: AgentProposalRef[];
  missing_fields: string[];
  warnings: string[];
  errors: ErrorEnvelope[];
  metrics: AgentMetrics;
}

export interface QuoteSnapshot {
  quote_id: string;
  quote_version: number;
  tenant_id: string;
  merchant_ref: string;
  merchant_display_name: string;
  merchant_masked_id: string;
  sku: string;
  product_name: string;
  quantity: number;
  unit_price_vnd: number;
  fee_vnd: number;
  total_vnd: number;
  currency: "VND";
  stock_available: number;
  expires_at: string;
  source_evidence_id: string;
  a2a_task_id?: string | null;
  quote_hash: string;
}

export type PaymentLifecycleState =
  | "DRAFT"
  | "PROPOSED"
  | "REVIEW_REQUIRED"
  | "APPROVED"
  | "AUTHORIZED"
  | "CHECKOUT_PENDING"
  | "PAID"
  | "FAILED"
  | "CANCELLED"
  | "UNKNOWN"
  | "DENIED"
  | "EXPIRED";

export interface ProposalLineItem {
  sku: string;
  name: string;
  quantity: number;
  unit_price_vnd: number;
  line_total_vnd: number;
}

export interface PaymentProposal {
  proposal_id: string;
  version: number;
  request_id: string;
  user_ref: string;
  tenant_ref: string;
  agent_ref: string;
  order_ref: string;
  merchant_ref: string;
  merchant_masked_id?: string | null;
  quote_ref: string;
  quote_version: number;
  items: ProposalLineItem[];
  subtotal_vnd: number;
  fee_vnd: number;
  total_vnd: number;
  currency: "VND";
  state: PaymentLifecycleState;
  expires_at: string;
  canonical_terms_hash: string;
  source_evidence_ids: string[];
  created_at: string;
}

export type ApprovalAction = "APPROVE" | "REJECT";

export interface Approval {
  approval_id: string;
  proposal_id: string;
  expected_version: number;
  canonical_terms_hash: string;
  user_ref: string;
  tenant_ref: string;
  action: ApprovalAction;
  nonce: string;
  idempotency_key: string;
  ui_session_ref?: string | null;
  reason?: string | null;
  decided_at: string;
}

export type GuardianDecisionVerdict =
  | "ALLOW_TO_INITIATE_CHECKOUT"
  | "REQUIRE_REVIEW"
  | "DENY";

export interface BudgetSnapshot {
  budget_vnd: number;
  spent_vnd: number;
  reserved_vnd: number;
  available_vnd: number;
  per_tx_cap_vnd: number;
}

export interface GuardianDecision {
  proposal_id: string;
  version: number;
  decision: GuardianDecisionVerdict;
  reason_codes: string[];
  policy_version: string;
  required_actions: string[];
  evidence_refs: EvidenceRef[];
  decision_at: string;
  reason_summary_vi: string;
  provider_calls_made?: number;
  budget_snapshot?: BudgetSnapshot | null;
}

export type PaymentExecutionState =
  | "AUTHORIZED"
  | "CHECKOUT_PENDING"
  | "PAID"
  | "FAILED"
  | "CANCELLED"
  | "UNKNOWN"
  | "DENIED"
  | "EXPIRED";

export type ProviderMode = "mock" | "sepay_sandbox";

export interface PaymentStatus {
  payment_id: string;
  proposal_id?: string | null;
  order_ref: string;
  state: PaymentExecutionState;
  provider_mode: ProviderMode;
  amount_vnd: number;
  currency: "VND";
  updated_at: string;
  receipt_ref?: string | null;
  reason_code?: string | null;
  provider_calls_count?: number;
  reconciled_at?: string | null;
}

export type SseEventType =
  | "run.started"
  | "agent.started"
  | "agent.completed"
  | "evidence.ready"
  | "clarification.required"
  | "proposal.ready"
  | "approval.required"
  | "payment.pending"
  | "payment.paid"
  | "payment.denied"
  | "payment.unknown"
  | "evaluation.completed"
  | "run.completed"
  | "run.failed";

export interface SseEvent {
  event_id: string;
  cursor: number;
  run_id: string;
  event_type: SseEventType;
  timestamp: string;
  agent_id?: AgentId | null;
  step_id?: string | null;
  payload: Record<string, unknown>;
}
