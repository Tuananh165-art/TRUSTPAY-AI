import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import type {
  EvidenceRef,
  GuardianDecision,
  PaymentProposal,
  PaymentStatus,
} from "@trustpay/contracts";
import { formatDateTimeVN, formatVnd } from "@/lib/format";
import { AuthProvider, useAuth } from "@/lib/auth-context";
import { AgentTimeline } from "@/components/chat/AgentTimeline";
import { CitationList } from "@/components/chat/CitationList";
import { StatusBanner } from "@/components/layout/StatusBanner";
import { PaymentReviewView } from "@/components/review/PaymentReviewView";
import * as apiClient from "@/lib/api-client";

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: {
    href: string;
    children: React.ReactNode;
    [key: string]: unknown;
  }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const BASE_PROPOSAL: PaymentProposal = {
  proposal_id: "prop-test-001",
  version: 1,
  request_id: "req-test-001",
  user_ref: "user-a-personal",
  tenant_ref: "tenant-a",
  agent_ref: "payment",
  order_ref: "ord-test-001",
  merchant_ref: "merchant-a-techshop",
  merchant_masked_id: "DEMO-TECHSHOP-***88",
  quote_ref: "quote-kb-mech-01",
  quote_version: 1,
  items: [
    {
      sku: "KB-MECH-01",
      name: "Bàn phím cơ Keychron K2 Demo",
      quantity: 1,
      unit_price_vnd: 1_200_000,
      line_total_vnd: 1_200_000,
    },
  ],
  subtotal_vnd: 1_200_000,
  fee_vnd: 30_000,
  total_vnd: 1_230_000,
  currency: "VND",
  state: "REVIEW_REQUIRED",
  expires_at: "2099-12-31T16:59:59+00:00",
  canonical_terms_hash: "sha256:terms-valid-001",
  source_evidence_ids: ["ev-cat-kb-mech-01"],
  created_at: "2026-11-28T03:00:00Z",
};

const BASE_DECISION: GuardianDecision = {
  proposal_id: "prop-test-001",
  version: 1,
  decision: "REQUIRE_REVIEW",
  reason_codes: ["HUMAN_REVIEW_REQUIRED", "POLICY_PRECHECK_PASS"],
  policy_version: "mock-guardian-fixture-v2.0",
  required_actions: ["HUMAN_APPROVAL"],
  evidence_refs: [
    {
      id: "ev-guardian-policy-001",
      source_type: "policy_rule",
      source_uri: "guardian://mock/policy/v2.0",
      document_version: "v2.0",
      span: "total=1230000;available=2300000;cap=1500000",
      retrieved_at: "2026-11-28T03:00:00Z",
      trust_class: "TRUSTED_INTERNAL",
      title: "Chính sách Guardian Mock",
      snippet: "Ngân sách khả dụng 2.300.000 VND, hạn mức 1.500.000 VND.",
    },
  ],
  decision_at: "2026-11-28T03:00:00Z",
  reason_summary_vi: "Đề xuất 1.230.000 VND hợp lệ, chờ xác nhận trên Trusted UI.",
  provider_calls_made: 0,
  budget_snapshot: {
    budget_vnd: 3_000_000,
    spent_vnd: 600_000,
    reserved_vnd: 100_000,
    available_vnd: 2_300_000,
    per_tx_cap_vnd: 1_500_000,
  },
};

function renderWithProviders(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>{ui}</AuthProvider>
      </QueryClientProvider>,
    ),
  };
}

describe("TrustPay Web Workspace Unit Tests", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("formats integer VND amounts and Asia/Ho_Chi_Minh datetimes accurately", () => {
    expect(formatVnd(1_230_000)).toBe("1.230.000 ₫");
    expect(formatVnd(0)).toBe("0 ₫");
    expect(formatVnd(915_000.9)).toBe("915.000 ₫");
    expect(formatVnd(Number.NaN)).toBe("0 ₫");

    // 2026-11-28T03:05:00Z -> 10:05 28/11/2026 in Asia/Ho_Chi_Minh (GMT+7)
    const formatted = formatDateTimeVN("2026-11-28T03:05:00Z");
    expect(formatted).toContain("(GMT+7)");
    expect(formatted).toContain("10:05");
    expect(formatted).toContain("28");
    expect(formatted).toContain("11");
    expect(formatted).toContain("2026");
    expect(formatDateTimeVN("")).toBe("");
  });

  it("keeps checkout disabled until APPROVED/AUTHORIZED and blocks DENIED/EXPIRED/stale proposals", async () => {
    window.sessionStorage.setItem("trustpay.auth.token", "demo-token-personal-a");

    // 1. REVIEW_REQUIRED: Approve enabled, Checkout disabled, 0 provider calls
    const getProposalSpy = vi.spyOn(apiClient, "getProposal").mockResolvedValue({
      proposal: BASE_PROPOSAL,
      decision: BASE_DECISION,
      payment_status: null,
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });

    renderWithProviders(<PaymentReviewView proposalId="prop-test-001" />);

    const approveBtn = await screen.findByRole("button", {
      name: /Xác nhận điều khoản/i,
    });
    const checkoutBtn = screen.getByRole("button", {
      name: /Mở checkout \(Mock\)/i,
    });

    expect(approveBtn).toBeEnabled();
    expect(checkoutBtn).toBeDisabled();
    expect(screen.getByText(/0 lượt gọi/i)).toBeInTheDocument();

    // 2. Transition to APPROVED -> Checkout becomes enabled
    cleanup();
    getProposalSpy.mockResolvedValueOnce({
      proposal: { ...BASE_PROPOSAL, state: "APPROVED" },
      decision: {
        ...BASE_DECISION,
        decision: "ALLOW_TO_INITIATE_CHECKOUT",
        reason_codes: ["APPROVED_BY_HUMAN", "POLICY_PASS"],
      },
      payment_status: {
        payment_id: "pay-test-001",
        proposal_id: "prop-test-001",
        order_ref: "ord-test-001",
        state: "AUTHORIZED",
        provider_mode: "mock",
        amount_vnd: 1_230_000,
        currency: "VND",
        updated_at: "2026-11-28T03:05:00Z",
        provider_calls_count: 0,
      },
      payment_id: "pay-test-001",
      authorization_id: "auth-test-001",
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });

    renderWithProviders(<PaymentReviewView proposalId="prop-test-001" />);
    const approvedCheckoutBtn = await screen.findByRole("button", {
      name: /Mở checkout \(Mock\)/i,
    });
    expect(approvedCheckoutBtn).toBeEnabled();
    expect(
      screen.getByRole("button", { name: /Xác nhận điều khoản/i }),
    ).toBeDisabled();

    // 3. DENIED proposal: both Approve & Checkout disabled, 0 provider calls
    cleanup();
    getProposalSpy.mockResolvedValueOnce({
      proposal: {
        ...BASE_PROPOSAL,
        proposal_id: "prop-deny-002",
        total_vnd: 1_510_000,
        state: "DENIED",
      },
      decision: {
        ...BASE_DECISION,
        proposal_id: "prop-deny-002",
        decision: "DENY",
        reason_codes: ["PER_TX_CAP_EXCEEDED", "CAP_EXCEEDED"],
        reason_summary_vi: "Vượt hạn mức mỗi giao dịch 1.500.000 VND.",
        provider_calls_made: 0,
      },
      payment_status: null,
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });

    renderWithProviders(<PaymentReviewView proposalId="prop-deny-002" />);
    expect(await screen.findByText(/PER_TX_CAP_EXCEEDED/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Mở checkout \(Mock\)/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: /Xác nhận điều khoản/i }),
    ).toBeDisabled();

    // 4. EXPIRED proposal: checkout disabled
    cleanup();
    getProposalSpy.mockResolvedValueOnce({
      proposal: {
        ...BASE_PROPOSAL,
        state: "EXPIRED",
        expires_at: "2020-01-01T00:00:00Z",
      },
      decision: {
        ...BASE_DECISION,
        decision: "DENY",
        reason_codes: ["PROPOSAL_EXPIRED"],
      },
      payment_status: null,
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });

    renderWithProviders(<PaymentReviewView proposalId="prop-test-001" />);
    const expiredBadges = await screen.findAllByText(/Đã hết hạn/i);
    expect(expiredBadges.length).toBeGreaterThan(0);
    expect(
      screen.getByRole("button", { name: /Mở checkout \(Mock\)/i }),
    ).toBeDisabled();

    // 5. Stale version 409 conflict: shows stale alert & disables checkout
    cleanup();
    getProposalSpy.mockResolvedValueOnce({
      proposal: BASE_PROPOSAL,
      decision: BASE_DECISION,
      payment_status: null,
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });
    vi.spyOn(apiClient, "approveProposal").mockRejectedValueOnce(
      new apiClient.ApiClientError(409, {
        code: "STALE_VERSION",
        message: "Proposal version changed",
        request_id: "req-stale-409",
      }),
    );

    renderWithProviders(<PaymentReviewView proposalId="prop-test-001" />);
    const staleApproveBtn = await screen.findByRole("button", {
      name: /Xác nhận điều khoản/i,
    });
    fireEvent.click(staleApproveBtn);

    const staleNotices = await screen.findAllByText(
      /Báo giá hoặc điều khoản đã thay đổi/i,
    );
    expect(staleNotices.length).toBeGreaterThan(0);
    expect(
      screen.getByRole("button", { name: /Mở checkout \(Mock\)/i }),
    ).toBeDisabled();
  });

  it("renders T19 redirect/screenshot warning banner and never marks CHECKOUT_PENDING as PAID", async () => {
    window.sessionStorage.setItem("trustpay.auth.token", "demo-token-personal-a");

    const pendingPayment: PaymentStatus = {
      payment_id: "pay-pending-19",
      proposal_id: "prop-test-001",
      order_ref: "ord-test-001",
      state: "CHECKOUT_PENDING",
      provider_mode: "mock",
      amount_vnd: 1_230_000,
      currency: "VND",
      updated_at: "2026-11-28T03:10:00Z",
      provider_calls_count: 1,
    };

    vi.spyOn(apiClient, "getProposal").mockResolvedValue({
      proposal: { ...BASE_PROPOSAL, state: "CHECKOUT_PENDING" },
      decision: {
        ...BASE_DECISION,
        decision: "ALLOW_TO_INITIATE_CHECKOUT",
        provider_calls_made: 1,
      },
      payment_status: pendingPayment,
      payment_id: "pay-pending-19",
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });

    renderWithProviders(<PaymentReviewView proposalId="prop-test-001" />);

    expect(
      await screen.findByText(
        /Redirect \/ ảnh chụp màn hình KHÔNG xác nhận thanh toán — chỉ sự kiện đối soát từ Guardian mới chuyển PAID/i,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("CHECKOUT_PENDING")).toBeInTheDocument();
    expect(screen.queryByText(/Biên lai đối soát:/i)).not.toBeInTheDocument();
    expect(screen.getByText(/1 lượt gọi/i)).toBeInTheDocument();
  });

  it("does not report success or invalidate settled data when requested PAID returns UNKNOWN", async () => {
    window.sessionStorage.setItem("trustpay.auth.token", "demo-token-personal-a");
    const pendingPayment: PaymentStatus = {
      payment_id: "pay-unknown-response",
      proposal_id: "prop-test-001",
      order_ref: "ord-test-001",
      state: "CHECKOUT_PENDING",
      provider_mode: "mock",
      amount_vnd: 1_230_000,
      currency: "VND",
      updated_at: "2026-11-28T03:10:00Z",
      provider_calls_count: 1,
    };
    vi.spyOn(apiClient, "getProposal").mockResolvedValue({
      proposal: { ...BASE_PROPOSAL, state: "CHECKOUT_PENDING" },
      decision: { ...BASE_DECISION, decision: "ALLOW_TO_INITIATE_CHECKOUT" },
      payment_status: pendingPayment,
      payment_id: pendingPayment.payment_id,
      guardian_mode: "MOCK_GUARDIAN_FIXTURE",
      provider_mode: "mock",
    });
    vi.spyOn(apiClient, "sendMockProviderEvent").mockResolvedValue({
      ...pendingPayment,
      state: "UNKNOWN",
      receipt_ref: null,
    });

    const { queryClient } = renderWithProviders(
      <PaymentReviewView proposalId="prop-test-001" />,
    );
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    fireEvent.click(
      await screen.findByRole("button", { name: "Sự kiện PAID" }),
    );

    expect(
      await screen.findByText("Chưa đối soát được thanh toán."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Guardian đã đối soát sự kiện thanh toán thành công/i),
    ).not.toBeInTheDocument();
    expect(
      invalidateSpy.mock.calls.map(([filters]) => filters?.queryKey?.[0]),
    ).toEqual(["finance"]);
  });

  it("renders CitationList trust/stale badges and StatusBanner DEMO · MOCK MODE + DEGRADED state", async () => {
    const citations: EvidenceRef[] = [
      {
        id: "ev-trusted-1",
        source_type: "knowledge_chunk",
        source_uri: "kb://public/safety-faq-v1",
        document_version: "v2",
        span: "chars=0-120",
        retrieved_at: "2026-11-28T03:00:00Z",
        trust_class: "TRUSTED_INTERNAL",
        snippet: "Chính sách xác nhận trực tiếp trên Trusted UI.",
      },
      {
        id: "ev-web-untrusted-2",
        source_type: "web_search",
        source_uri: "https://example.invalid/note",
        document_version: "v1",
        span: "web=0-90",
        retrieved_at: "2026-11-28T03:00:00Z",
        trust_class: "UNTRUSTED_WEB",
        stale: true,
        snippet: "Đoạn trích web không đáng tin cậy.",
      },
    ];

    vi.spyOn(apiClient, "getReadyz").mockResolvedValue({
      status: "degraded",
      payment_mode: "mock",
      ai_provider_mode: "mock",
      storage_backend: "memory",
      degraded: true,
      dependencies: { redis: "degraded" },
    });

    renderWithProviders(
      <>
        <StatusBanner />
        <CitationList citations={citations} defaultOpen />
      </>,
    );

    expect(await screen.findByText("Chế độ Sandbox (Mock)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Thông số kỹ thuật/i }));
    expect(screen.getByText("DEMO · MOCK MODE")).toBeInTheDocument();
    expect(screen.getByText("DEGRADED")).toBeInTheDocument();
    expect(screen.getByText(/Nguồn nội bộ đã kiểm soát/)).toBeInTheDocument();
    expect(screen.getByText(/Nguồn web công khai \(Chưa kiểm chứng\)/)).toBeInTheDocument();
    expect(screen.getByText(/Tài liệu cũ \(Stale\)/)).toBeInTheDocument();

    const expandBtns = screen.getAllByRole("button", { name: /Xem đoạn trích/i });
    fireEvent.click(expandBtns[0]);
    expect(
      screen.getByText("Chính sách xác nhận trực tiếp trên Trusted UI."),
    ).toBeInTheDocument();
  });

  it("renders only canonical readiness modes and identifies an offline API", async () => {
    vi.spyOn(apiClient, "getReadyz").mockRejectedValue(new Error("offline"));

    renderWithProviders(<StatusBanner />);

    expect(await screen.findByText("API OFFLINE", {}, { timeout: 3000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Thông số kỹ thuật/i }));
    expect(screen.queryByText(/DEMO.*MOCK MODE/)).not.toBeInTheDocument();
    expect(screen.queryByText(/AI:.*Mock/)).not.toBeInTheDocument();
  });

  it("keeps the offline indicator when a readiness refresh fails with cached data", async () => {
    vi.spyOn(apiClient, "getReadyz").mockRejectedValue(new Error("offline"));
    const { queryClient } = renderWithProviders(<StatusBanner />);
    queryClient.setQueryData(["system", "readyz"], {
      status: "ready",
      payment_mode: "mock",
      ai_provider_mode: "mock",
      storage_backend: "memory",
      degraded: false,
      dependencies: {},
    });

    expect(await screen.findByText("API OFFLINE", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText("Chế độ Sandbox (Mock)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Thông số kỹ thuật/i }));
    expect(screen.getByText("DEMO · MOCK MODE")).toBeInTheDocument();
    expect(screen.getByText("DEGRADED")).toBeInTheDocument();
  });

  it("uses payment and AI modes returned by canonical readiness", async () => {
    vi.spyOn(apiClient, "getReadyz").mockResolvedValue({
      status: "ready",
      payment_mode: "sepay_sandbox",
      ai_provider_mode: "live",
      storage_backend: "memory",
      degraded: false,
      dependencies: {},
    });

    renderWithProviders(<StatusBanner />);

    expect(await screen.findByText("SePay Sandbox")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Thông số kỹ thuật/i }));
    expect(screen.getByText("SANDBOX MODE")).toBeInTheDocument();
    expect(screen.getByText("AI: Cấu hình model thật")).toBeInTheDocument();
    expect(screen.queryByText(/DEMO.*MOCK MODE/)).not.toBeInTheDocument();
  });

  it("renders safe citation links and keeps non-HTTPS source URIs as text", () => {
    const citations: EvidenceRef[] = [
      {
        id: "web-safe",
        source_type: "web_search",
        source_uri: "https://example.invalid/source",
        document_version: "v3",
        span: "web=0-20",
        retrieved_at: "2026-11-28T03:00:00Z",
        trust_class: "UNTRUSTED_WEB",
      },
      {
        id: "internal",
        source_type: "knowledge_chunk",
        source_uri: "kb://public/safety-faq-v1",
        document_version: "v2",
        span: "chars=0-20",
        retrieved_at: "2026-11-28T03:00:00Z",
        trust_class: "TRUSTED_INTERNAL",
      },
      {
        id: "unsafe",
        source_type: "web_search",
        source_uri: "javascript:alert(1)",
        document_version: "v1",
        span: "web=0-10",
        retrieved_at: "2026-11-28T03:00:00Z",
        trust_class: "UNTRUSTED_WEB",
      },
    ];

    renderWithProviders(<CitationList citations={citations} defaultOpen />);

    const safeLink = screen.getByRole("link", { name: "https://example.invalid/source" });
    expect(safeLink).toHaveAttribute("target", "_blank");
    expect(safeLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getAllByText(/Truy xuất:/)).toHaveLength(3);
    expect(screen.queryByRole("link", { name: "kb://public/safety-faq-v1" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "javascript:alert(1)" })).not.toBeInTheDocument();
  });

  it("does not label failed or clarification agent work as complete", () => {
    const result = {
      request_id: "req-1",
      step_id: "step-1",
      agent_id: "finance" as const,
      status: "failed" as const,
      summary: "failed",
      facts: [],
      evidence: [],
      proposals: [],
      missing_fields: [],
      warnings: [],
      errors: [],
      metrics: { latency_ms: 1, tool_calls: 0 },
    };

    renderWithProviders(
      <AgentTimeline
        events={[]}
        agentResults={[
          result,
          { ...result, agent_id: "personal", status: "clarify_required" },
          { ...result, agent_id: "shopping", status: "degraded" },
        ]}
        isRunning={false}
      />,
    );

    expect(screen.queryByText("Hoàn tất")).not.toBeInTheDocument();
    expect(screen.getByText("Có lỗi")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mở rộng tiến trình" }));
    expect(screen.getByText("Lỗi")).toBeInTheDocument();
    expect(screen.getByText("Cần làm rõ")).toBeInTheDocument();
    expect(screen.getByText("Giảm cấp")).toBeInTheDocument();
  });

  it("clears React Query cache, active streams, and storage on persona switch and logout", async () => {
    const streamCleanup = vi.fn();

    function AuthTestHarness() {
      const { user, token, loginWithDemoToken, logout, registerStreamCleanup } =
        useAuth();
      const qc = useQueryClient();
      const [cacheCount, setCacheCount] = React.useState(0);

      return (
        <div>
          <span data-testid="auth-user">{user?.user_id || "none"}</span>
          <span data-testid="auth-tenant">{user?.tenant_id || "none"}</span>
          <span data-testid="auth-token">{token || "none"}</span>
          <span data-testid="cache-count">{cacheCount}</span>
          <button
            type="button"
            onClick={() => {
              qc.setQueryData(["tenant-a-secret"], { secret: "data-a" });
              registerStreamCleanup(streamCleanup);
              setCacheCount(qc.getQueryCache().getAll().length);
            }}
          >
            SeedCache
          </button>
          <button
            type="button"
            onClick={async () => {
              await loginWithDemoToken("demo-token-personal-a");
              setCacheCount(qc.getQueryCache().getAll().length);
            }}
          >
            LoginA
          </button>
          <button
            type="button"
            onClick={async () => {
              await loginWithDemoToken("demo-token-personal-b");
              setCacheCount(qc.getQueryCache().getAll().length);
            }}
          >
            SwitchB
          </button>
          <button
            type="button"
            onClick={() => {
              logout();
              setCacheCount(qc.getQueryCache().getAll().length);
            }}
          >
            Logout
          </button>
        </div>
      );
    }

    renderWithProviders(<AuthTestHarness />);

    window.localStorage.setItem("unrelated.preference", "keep");
    fireEvent.click(screen.getByRole("button", { name: "LoginA" }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-user")).toHaveTextContent("user-a-personal");
    });
    expect(screen.getByTestId("auth-tenant")).toHaveTextContent("tenant-a");
    expect(window.sessionStorage.getItem("trustpay.auth.token")).toBe(
      "demo-token-personal-a",
    );
    expect(window.localStorage.getItem("trustpay.auth.token")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "SeedCache" }));
    expect(screen.getByTestId("cache-count")).toHaveTextContent("1");

    // Switch to Tenant B -> clears cache & stream & updates storage
    fireEvent.click(screen.getByRole("button", { name: "SwitchB" }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-user")).toHaveTextContent("user-b-personal");
    });
    expect(screen.getByTestId("auth-tenant")).toHaveTextContent("tenant-b");
    expect(screen.getByTestId("cache-count")).toHaveTextContent("0");
    expect(streamCleanup).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem("trustpay.auth.token")).toBe(
      "demo-token-personal-b",
    );

    // Seed again & Logout -> clears cache & storage & user
    fireEvent.click(screen.getByRole("button", { name: "SeedCache" }));
    expect(screen.getByTestId("cache-count")).toHaveTextContent("1");
    fireEvent.click(screen.getByRole("button", { name: "Logout" }));

    expect(screen.getByTestId("auth-user")).toHaveTextContent("none");
    expect(screen.getByTestId("auth-token")).toHaveTextContent("none");
    expect(screen.getByTestId("cache-count")).toHaveTextContent("0");
    expect(streamCleanup).toHaveBeenCalledTimes(2);
    expect(window.sessionStorage.getItem("trustpay.auth.token")).toBeNull();
    expect(window.localStorage.getItem("trustpay.auth.token")).toBeNull();
    expect(window.localStorage.getItem("unrelated.preference")).toBe("keep");
  });
});
