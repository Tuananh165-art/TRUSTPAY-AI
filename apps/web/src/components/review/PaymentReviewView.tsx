"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  Clock,
  ExternalLink,
  FileCheck2,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  XCircle,
} from "lucide-react";
import type {
  GuardianDecision,
  PaymentProposal,
  PaymentStatus,
} from "@trustpay/contracts";
import {
  ApiClientError,
  approveProposal,
  createIdempotencyKey,
  getAuditEvents,
  getPaymentStatus,
  getProposal,
  initiateCheckout,
  rejectProposal,
  sendMockProviderEvent,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import {
  formatDateTimeVN,
  formatTimeRemaining,
  formatVnd,
  GUARDIAN_DECISION_LABELS,
  PAYMENT_STATE_LABELS,
  TRUST_CLASS_LABELS,
} from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { paymentOutcome } from "@/lib/payment-outcome";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export interface PaymentReviewViewProps {
  proposalId: string;
}

export function PaymentReviewView({ proposalId }: PaymentReviewViewProps) {
  const { token, user, isAuthenticated } = useAuth();
  const queryClient = useQueryClient();
  const [resolvedId, setResolvedId] = useState<string>(proposalId);
  const [recentProposalIds, setRecentProposalIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [staleConflictMsg, setStaleConflictMsg] = useState<string | null>(null);

  const [proposal, setProposal] = useState<PaymentProposal | null>(null);
  const [decision, setDecision] = useState<GuardianDecision | null>(null);
  const [paymentStatus, setPaymentStatus] = useState<PaymentStatus | null>(null);
  const [paymentId, setPaymentId] = useState<string | null>(null);
  const [authorizationId, setAuthorizationId] = useState<string | null>(null);
  const [guardianMode, setGuardianMode] = useState<string>("MOCK_GUARDIAN_FIXTURE");
  const [providerMode, setProviderMode] = useState<string>("mock");
  const checkoutLabel = providerMode === "sepay_sandbox" ? "Yêu cầu checkout (SePay Sandbox)" : "Mở checkout (Mock)";
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [statusNotice, setStatusNotice] = useState<string | null>(null);

  // Tick every second for authoritative expires_at countdown
  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const loadSnapshot = useCallback(
    async (targetId: string) => {
      if (!token) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setErrorMsg(null);
      setStaleConflictMsg(null);

      try {
        let activeId = targetId;
        if (targetId === "latest") {
          const audit = await getAuditEvents(token, 50);
          const propIds = Array.from(
            new Set(
              audit.items
                .map((ev) => ev.proposal_id || ev.correlation_id)
                .filter((id): id is string => Boolean(id && id.startsWith("prop-"))),
            ),
          );
          setRecentProposalIds(propIds);
          if (propIds.length === 0) {
            setProposal(null);
            setDecision(null);
            setPaymentStatus(null);
            setLoading(false);
            return;
          }
          activeId = propIds[0];
          setResolvedId(activeId);
        }

        const detail = await getProposal(token, activeId);

        setProposal(detail.proposal);
        setDecision(detail.decision);
        const ps = detail.payment_status ?? null;
        setPaymentStatus(ps);
        setPaymentId(detail.payment_id ?? ps?.payment_id ?? null);
        setAuthorizationId(detail.authorization_id ?? null);
        if (detail.guardian_mode) setGuardianMode(detail.guardian_mode);
        if (detail.provider_mode) setProviderMode(detail.provider_mode);
      } catch (err) {
        if (err instanceof ApiClientError) {
          setErrorMsg(`${err.message} (Mã: ${err.code})`);
        } else {
          setErrorMsg("Không thể tải thông tin đề xuất thanh toán từ Guardian.");
        }
      } finally {
        setLoading(false);
      }
    },
    [token],
  );

  useEffect(() => {
    setResolvedId(proposalId);
    void loadSnapshot(proposalId);
  }, [proposalId, loadSnapshot]);

  const handleApprove = async () => {
    if (!token || !proposal || actionBusy) return;
    setActionBusy(true);
    setErrorMsg(null);
    setStaleConflictMsg(null);
    setStatusNotice(null);

    try {
      const res = await approveProposal(token, proposal.proposal_id, {
        expected_version: proposal.version,
        canonical_terms_hash: proposal.canonical_terms_hash,
        nonce: createIdempotencyKey("nonce"),
        reason: "Người dùng xác nhận điều khoản trên Trusted UI",
      });

      setProposal(res.proposal);
      setDecision(res.decision);
      const ps = res.payment_status ?? null;
      if (ps) setPaymentStatus(ps);
      if (res.payment_id ?? ps?.payment_id) {
        setPaymentId(res.payment_id ?? ps?.payment_id ?? null);
      }
      if (res.authorization_id) setAuthorizationId(res.authorization_id);
      await queryClient.invalidateQueries({ queryKey: ["finance"] });
      setStatusNotice(
        `Đã xác nhận điều khoản và cấp quyền tạm giữ ngân sách. Bạn có thể bấm “${checkoutLabel}” để tiếp tục.`,
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (
          err.status === 409 &&
          (err.code === "STALE_VERSION" ||
            err.code === "TERMS_CHANGED" ||
            err.code === "PROPOSAL_EXPIRED")
        ) {
          setStaleConflictMsg(
            "Báo giá hoặc điều khoản đã thay đổi / hết hạn — cần tải lại hoặc lập đề xuất mới (0 lượt gọi cổng thanh toán).",
          );
        } else {
          setErrorMsg(`${err.message} (Mã: ${err.code})`);
        }
      } else {
        setErrorMsg("Xác nhận điều khoản thất bại.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  const handleReject = async () => {
    if (!token || !proposal || actionBusy) return;
    setActionBusy(true);
    setErrorMsg(null);
    setStatusNotice(null);

    try {
      const res = await rejectProposal(token, proposal.proposal_id, {
        expected_version: proposal.version,
        canonical_terms_hash: proposal.canonical_terms_hash,
        nonce: createIdempotencyKey("nonce"),
        reason: "Người dùng từ chối đề xuất thanh toán",
      });
      setProposal(res.proposal);
      setDecision(res.decision);
      await queryClient.invalidateQueries({ queryKey: ["finance"] });
      setStatusNotice(
        "Đã từ chối đề xuất thanh toán. Đã khóa checkout (0 lượt gọi cổng thanh toán).",
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể từ chối đề xuất.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  const handleCheckout = async (simulateTimeout = false) => {
    if (!token || !proposal || actionBusy) return;
    const targetId = paymentId || paymentStatus?.payment_id || proposal.proposal_id;
    setActionBusy(true);
    setErrorMsg(null);
    setStatusNotice(null);

    try {
      const updatedPayment = await initiateCheckout(
        token,
        targetId,
        createIdempotencyKey(simulateTimeout ? "checkout-timeout" : "checkout"),
        simulateTimeout ? { simulate_timeout: true } : undefined,
      );
      setPaymentStatus(updatedPayment);
      setPaymentId(updatedPayment.payment_id);
      setProposal((prev) =>
        prev ? { ...prev, state: updatedPayment.state } : prev,
      );
      setStatusNotice(
        simulateTimeout
          ? "Cổng thanh toán gặp timeout giả lập -> trạng thái UNKNOWN. Ngân sách đang tạm giữ để đối soát."
          : `Guardian ghi nhận trạng thái ${updatedPayment.state} sau yêu cầu checkout.`,
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể mở checkout.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  const handleMockProviderEvent = async (
    targetState: "PAID" | "UNKNOWN" | "FAILED" | "CANCELLED",
    reasonCode?: string,
  ) => {
    if (!token || !paymentStatus || actionBusy) return;
    setActionBusy(true);
    setErrorMsg(null);
    setStatusNotice(null);

    try {
      const updated = await sendMockProviderEvent(token, paymentStatus.payment_id, {
        target_state: targetState,
        amount_vnd: paymentStatus.amount_vnd,
        reason_code: reasonCode ?? null,
        event_id: createIdempotencyKey(`evt-${targetState.toLowerCase()}`),
      });
      setPaymentStatus(updated);
      setProposal((prev) => (prev ? { ...prev, state: updated.state } : prev));
      const outcome = paymentOutcome(updated);
      await queryClient.invalidateQueries({ queryKey: ["finance"] });
      if (outcome.settled) {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ["personal"] }),
          queryClient.invalidateQueries({ queryKey: ["sales"] }),
        ]);
      }
      setStatusNotice(outcome.message);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể gửi sự kiện đối soát giả lập.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  const handleReconcile = async () => {
    if (!token || !paymentStatus || actionBusy) return;
    setActionBusy(true);
    setErrorMsg(null);
    try {
      const latest = await getPaymentStatus(token, paymentStatus.payment_id);
      setPaymentStatus(latest);
      await loadSnapshot(resolvedId);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["finance"] }),
        queryClient.invalidateQueries({ queryKey: ["personal"] }),
      ]);
      setStatusNotice("Đã kiểm tra đối soát trạng thái mới nhất từ Guardian.");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể đối soát trạng thái thanh toán.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  if (!isAuthenticated || !user) {
    return (
      <div className="mx-auto max-w-3xl p-4 md:p-6">
        <Card>
          <CardHeader>
            <CardTitle>Yêu cầu đăng nhập Trusted UI</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm text-secondary">
            <p>Vui lòng đăng nhập phiên demo để xem và duyệt đề xuất thanh toán.</p>
            <Link
              href="/login"
              className="inline-flex items-center rounded-lg bg-trust px-4 py-2 text-sm font-medium text-trust-fg"
            >
              Đi tới trang Đăng nhập
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-4xl p-4 md:p-6 space-y-4">
        <div className="h-8 w-64 animate-pulse rounded-lg bg-elevated" />
        <div className="h-64 animate-pulse rounded-xl border border-subtle bg-surface" />
      </div>
    );
  }

  if (!proposal || !decision) {
    return (
      <div className="mx-auto max-w-3xl p-4 md:p-6 space-y-4">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileCheck2 className="h-5 w-5 text-trust" aria-hidden="true" />
              <span>Chưa có đề xuất thanh toán đang chọn</span>
            </CardTitle>
            <CardDescription>
              Tạo báo giá &amp; đề xuất thanh toán từ Workspace, hoặc chọn một đề xuất
              từ Guardian Audit.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {errorMsg ? (
              <div
                role="alert"
                className="rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
              >
                {errorMsg}
              </div>
            ) : null}
            {recentProposalIds.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs font-medium text-secondary">
                  Đề xuất gần đây:
                </p>
                <div className="flex flex-wrap gap-2">
                  {recentProposalIds.map((pid, idx) => (
                    <Link
                      key={pid}
                      href={`/review/${encodeURIComponent(pid)}`}
                      className="rounded-lg border border-subtle bg-elevated px-3 py-1.5 text-xs font-medium text-primary hover:border-trust"
                    >
                      Đề xuất #{idx + 1}
                    </Link>
                  ))}
                </div>
              </div>
            ) : null}
            <div className="flex flex-wrap gap-2">
              <Link
                href="/"
                className="inline-flex items-center gap-1.5 rounded-lg bg-trust px-4 py-2 text-xs font-medium text-trust-fg"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Quay lại Workspace</span>
              </Link>
              <Link
                href="/audit"
                className="inline-flex items-center gap-1.5 rounded-lg border border-subtle bg-surface px-4 py-2 text-xs font-medium text-primary hover:bg-elevated"
              >
                <span>Xem Guardian Audit</span>
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    );
  }

  const expiry = formatTimeRemaining(proposal.expires_at, nowMs);
  const stateMeta = PAYMENT_STATE_LABELS[proposal.state] || {
    label: proposal.state,
    tone: "neutral" as const,
    description: "",
  };
  const decisionMeta = GUARDIAN_DECISION_LABELS[decision.decision];
  const providerCallsCount =
    paymentStatus?.provider_calls_count ?? decision.provider_calls_made ?? 0;

  const isReviewer = user.role === "reviewer";
  const isDeniedOrExpired =
    proposal.state === "DENIED" ||
    proposal.state === "EXPIRED" ||
    proposal.state === "CANCELLED" ||
    decision.decision === "DENY" ||
    expiry.expired;

  const canApproveOrReject =
    !isReviewer &&
    !actionBusy &&
    !staleConflictMsg &&
    !isDeniedOrExpired &&
    proposal.state === "REVIEW_REQUIRED";

  const canInitiateCheckout =
    !isReviewer &&
    !actionBusy &&
    !staleConflictMsg &&
    !isDeniedOrExpired &&
    (proposal.state === "APPROVED" || proposal.state === "AUTHORIZED") &&
    (!paymentStatus || paymentStatus.state === "AUTHORIZED");

  const activePaymentStateMeta = paymentStatus
    ? PAYMENT_STATE_LABELS[paymentStatus.state]
    : null;

  return (
    <div className="mx-auto max-w-5xl p-4 md:p-6 space-y-4">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/"
              className="inline-flex items-center gap-1 text-xs font-medium text-secondary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus rounded"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Workspace</span>
            </Link>
            <span className="text-secondary">/</span>
            <h1 className="text-lg font-bold text-primary">
              Payment Review (Trusted UI)
            </h1>
          </div>
          <p className="text-xs text-secondary">
            Điều khoản được bảo vệ niêm phong · Tách biệt hoàn toàn bước{" "}
            <strong>Xác nhận điều khoản</strong> và{" "}
            <strong>{checkoutLabel}</strong>.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="trust">
            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
            <span>{providerMode === "sepay_sandbox" ? "SePay Sandbox" : "Guardian Sandbox"}</span>
          </Badge>
          <Badge variant={stateMeta.tone}>{stateMeta.label}</Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadSnapshot(resolvedId)}
            disabled={actionBusy}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Làm mới</span>
          </Button>
        </div>
      </div>

      {/* Live region for status transitions */}
      <div aria-live="polite" className="space-y-2">
        {statusNotice ? (
          <div className="flex items-start gap-2 rounded-xl border border-teal-600/30 bg-teal-500/10 p-3 text-xs text-primary">
            <CheckCircle2
              className="h-4 w-4 shrink-0 text-trust mt-0.5"
              aria-hidden="true"
            />
            <span>{statusNotice}</span>
          </div>
        ) : null}

        {staleConflictMsg ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border-2 border-amber-600/50 bg-amber-500/10 p-3.5 text-xs text-status-warn"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
              <div>
                <p className="font-bold">
                  Báo giá hoặc điều khoản đã thay đổi — cần lập đề xuất mới
                </p>
                <p>{staleConflictMsg}</p>
              </div>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void loadSnapshot(resolvedId)}
            >
              Tải lại thông tin
            </Button>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <XCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}
      </div>

      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left: Immutable Terms Summary + Collapsible Audit Details */}
        <div className="lg:col-span-7 space-y-4">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2">
                  <Lock className="h-4 w-4 text-trust" aria-hidden="true" />
                  <span>Thông tin đơn hàng &amp; điều khoản</span>
                </CardTitle>
                <Badge variant={expiry.expired ? "danger" : "neutral"}>
                  <Clock className="h-3 w-3" aria-hidden="true" />
                  {expiry.label}
                </Badge>
              </div>
              <CardDescription>
                Tạo lúc {formatDateTimeVN(proposal.created_at)} · Phiên bản {proposal.version}
              </CardDescription>
            </CardHeader>

            <CardContent className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-subtle bg-elevated/50 p-3.5">
                <div>
                  <div className="text-secondary">Đơn vị bán đã xác minh</div>
                  <div className="mt-0.5 font-semibold text-primary">
                    {proposal.merchant_masked_id || proposal.merchant_ref}
                  </div>
                </div>
                <div>
                  <div className="text-secondary">Toàn vẹn điều khoản</div>
                  <div className="mt-0.5 font-semibold text-status-pass">
                    Điều khoản đã niêm phong bảo mật ✓
                  </div>
                </div>
                <div>
                  <div className="text-secondary">Hiệu lực đến</div>
                  <div
                    className={
                      expiry.expired
                        ? "mt-0.5 font-semibold text-status-danger"
                        : "mt-0.5 font-medium text-primary"
                    }
                  >
                    {formatDateTimeVN(proposal.expires_at)}
                  </div>
                </div>
                <div>
                  <div className="text-secondary">Phương thức bảo vệ</div>
                  <div className="mt-0.5 font-medium text-primary">
                    Xác thực 2 bước Guardian
                  </div>
                </div>
              </div>

              {/* Itemized Line Items & Integer VND Breakdown */}
              <div className="rounded-xl border border-subtle overflow-hidden tabular-nums">
                <table className="w-full text-left text-xs">
                  <thead className="bg-elevated text-secondary">
                    <tr>
                      <th className="px-3 py-2.5 font-medium">Sản phẩm</th>
                      <th className="px-3 py-2.5 font-medium text-right">SL</th>
                      <th className="px-3 py-2.5 font-medium text-right">Đơn giá</th>
                      <th className="px-3 py-2.5 font-medium text-right">Thành tiền</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle">
                    {proposal.items.map((item) => (
                      <tr key={item.sku}>
                        <td className="px-3 py-2.5">
                          <div className="font-medium text-primary">{item.name}</div>
                          <div className="font-mono text-[11px] text-secondary">
                            {item.sku}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-right">{item.quantity}</td>
                        <td className="px-3 py-2.5 text-right">
                          {formatVnd(item.unit_price_vnd)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-medium text-primary">
                          {formatVnd(item.line_total_vnd)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-elevated/60 border-t border-subtle">
                    <tr>
                      <td colSpan={3} className="px-3 py-2 text-right text-secondary">
                        Tạm tính
                      </td>
                      <td className="px-3 py-2 text-right font-medium text-primary">
                        {formatVnd(proposal.subtotal_vnd)}
                      </td>
                    </tr>
                    <tr>
                      <td colSpan={3} className="px-3 py-2 text-right text-secondary">
                        Phí giao dịch
                      </td>
                      <td className="px-3 py-2 text-right font-medium text-primary">
                        {formatVnd(proposal.fee_vnd)}
                      </td>
                    </tr>
                    <tr className="border-t border-subtle">
                      <td
                        colSpan={3}
                        className="px-3 py-2.5 text-right text-sm font-bold text-primary"
                      >
                        Tổng thanh toán
                      </td>
                      <td className="px-3 py-2.5 text-right text-sm font-bold text-trust">
                        {formatVnd(proposal.total_vnd)}
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>

              {/* Human-friendly Evidence Summary */}
              {decision.evidence_refs.length > 0 ? (
                <div className="space-y-2">
                  <div className="font-semibold text-primary">
                    Căn cứ kiểm tra chính sách ({decision.evidence_refs.length})
                  </div>
                  {decision.evidence_refs.map((ev) => {
                    const tMeta = TRUST_CLASS_LABELS[ev.trust_class];
                    return (
                      <div
                        key={ev.id}
                        className="rounded-xl border border-subtle bg-elevated/40 p-3 space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-primary">
                            {ev.title || "Quy tắc kiểm soát Guardian"}
                          </span>
                          <Badge variant={tMeta.tone}>{tMeta.label}</Badge>
                        </div>
                        {ev.snippet ? (
                          <p className="text-secondary leading-relaxed">{ev.snippet}</p>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {/* Collapsible Cryptographic & Audit Verification Details */}
              <details className="rounded-xl border border-subtle bg-elevated/40 px-3.5 py-2.5">
                <summary className="flex cursor-pointer items-center justify-between font-medium text-primary hover:text-trust">
                  <span>Chi tiết xác thực &amp; kiểm toán</span>
                  <ChevronDown className="h-4 w-4 text-secondary" aria-hidden="true" />
                </summary>
                <div className="mt-3 space-y-1.5 border-t border-subtle pt-2.5 font-mono text-[11px] text-secondary break-all">
                  <div>
                    <span className="text-primary font-semibold">canonical_terms_hash:</span>{" "}
                    {proposal.canonical_terms_hash}
                  </div>
                  <div>
                    <span className="text-primary font-semibold">proposal_id:</span>{" "}
                    {proposal.proposal_id} (v{proposal.version})
                  </div>
                  <div>
                    <span className="text-primary font-semibold">order_ref:</span>{" "}
                    {proposal.order_ref}
                  </div>
                  <div>
                    <span className="text-primary font-semibold">quote_ref:</span>{" "}
                    {proposal.quote_ref} (v{proposal.quote_version})
                  </div>
                  {authorizationId ? (
                    <div>
                      <span className="text-primary font-semibold">authorization_id:</span>{" "}
                      {authorizationId}
                    </div>
                  ) : null}
                  {paymentStatus?.payment_id ? (
                    <div>
                      <span className="text-primary font-semibold">payment_id:</span>{" "}
                      {paymentStatus.payment_id}
                    </div>
                  ) : null}
                  <div>
                    <span className="text-primary font-semibold">policy_version:</span>{" "}
                    {decision.policy_version} ({guardianMode})
                  </div>
                  {proposal.source_evidence_ids.length > 0 ? (
                    <div>
                      <span className="text-primary font-semibold">source_evidence_ids:</span>{" "}
                      {proposal.source_evidence_ids.join(", ")}
                    </div>
                  ) : null}
                  {decision.evidence_refs.map((ev) => (
                    <div key={`audit-${ev.id}`}>
                      <span className="text-primary font-semibold">source_uri ({ev.id}):</span>{" "}
                      {ev.source_uri} · v{ev.document_version} · {ev.span}
                    </div>
                  ))}
                  <div className="pt-1 font-sans">
                    <Link href="/audit" className="text-trust font-medium hover:underline">
                      Xem toàn bộ nhật ký tại Guardian Audit →
                    </Link>
                  </div>
                </div>
              </details>
            </CardContent>
          </Card>
        </div>

        {/* Right: Guardian Decision + Two Separate Actions + Canonical PaymentStatus */}
        <div className="lg:col-span-5 space-y-4">
          {/* Guardian Decision Card */}
          <Card
            className={
              decision.decision === "DENY"
                ? "border-red-600/40"
                : decision.decision === "ALLOW_TO_INITIATE_CHECKOUT"
                  ? "border-emerald-600/40"
                  : "border-amber-600/40"
            }
          >
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2">
                  {decision.decision === "DENY" ? (
                    <ShieldOff
                      className="h-4 w-4 text-status-danger"
                      aria-hidden="true"
                    />
                  ) : (
                    <ShieldCheck
                      className="h-4 w-4 text-trust"
                      aria-hidden="true"
                    />
                  )}
                  <span>Quyết định Guardian</span>
                </CardTitle>
                <Badge variant={decisionMeta.tone}>{decisionMeta.label}</Badge>
              </div>
              <CardDescription>
                Kiểm tra tự động theo ngân sách &amp; hạn mức giao dịch cá nhân
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <p className="text-primary leading-relaxed">
                {decision.reason_summary_vi}
              </p>

              <div className="flex flex-wrap gap-1.5">
                {decision.reason_codes.map((code) => (
                  <Badge
                    key={code}
                    variant={decision.decision === "DENY" ? "danger" : "neutral"}
                  >
                    {code}
                  </Badge>
                ))}
              </div>

              {decision.budget_snapshot ? (
                <div className="rounded-xl border border-subtle bg-elevated/60 p-3 grid grid-cols-2 gap-2.5 tabular-nums">
                  <div>
                    <span className="text-secondary">Khả dụng:</span>{" "}
                    <strong className="text-primary">
                      {formatVnd(decision.budget_snapshot.available_vnd)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-secondary">Hạn mức/GD:</span>{" "}
                    <strong className="text-primary">
                      {formatVnd(decision.budget_snapshot.per_tx_cap_vnd)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-secondary">Đang tạm giữ:</span>{" "}
                    <span>{formatVnd(decision.budget_snapshot.reserved_vnd)}</span>
                  </div>
                  <div>
                    <span className="text-secondary">Tổng ngân sách:</span>{" "}
                    <span>{formatVnd(decision.budget_snapshot.budget_vnd)}</span>
                  </div>
                </div>
              ) : null}

              <div className="flex items-center justify-between rounded-xl border border-subtle bg-surface px-3 py-2">
                <span className="text-secondary">Lượt gọi cổng thanh toán</span>
                <Badge variant={providerCallsCount === 0 ? "neutral" : "warn"}>
                  {providerCallsCount} lượt gọi
                </Badge>
              </div>
              {decision.decision === "DENY" ? (
                <p className="font-semibold text-status-danger">
                  Đã chặn thanh toán — 0 lượt gọi cổng thanh toán.
                </p>
              ) : null}
            </CardContent>
          </Card>

          {/* Strictly Separated Two-Step Actions */}
          <Card>
            <CardHeader>
              <CardTitle>Xác nhận thanh toán an toàn (2 bước)</CardTitle>
              <CardDescription>
                Bước 1 xác nhận điều khoản đã niêm phong; Bước 2 mở cổng thanh toán riêng biệt.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              {isReviewer ? (
                <div className="rounded-lg border border-subtle bg-elevated p-2.5 text-secondary">
                  Vai trò <strong>Kiểm duyệt viên</strong> chỉ có quyền xem,
                  không thể phê duyệt hoặc mở checkout.
                </div>
              ) : null}

              {/* Step 1: Confirm Terms or Reject */}
              <div className="space-y-2 rounded-xl border border-subtle bg-elevated/40 p-3">
                <div className="font-semibold text-primary">
                  Bước 1: Xác nhận điều khoản &amp; tạm giữ ngân sách
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="primary"
                    size="md"
                    disabled={!canApproveOrReject}
                    loading={actionBusy && proposal.state === "REVIEW_REQUIRED"}
                    onClick={() => void handleApprove()}
                  >
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    <span>Xác nhận điều khoản</span>
                  </Button>
                  <Button
                    variant="danger"
                    size="md"
                    disabled={!canApproveOrReject}
                    onClick={() => void handleReject()}
                  >
                    <XCircle className="h-4 w-4" aria-hidden="true" />
                    <span>Từ chối</span>
                  </Button>
                </div>
              </div>

              {/* Step 2: Open Checkout */}
              <div className="space-y-2 rounded-xl border border-subtle bg-elevated/40 p-3">
                <div className="font-semibold text-primary">
                  Bước 2: Mở cổng thanh toán
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="primary"
                    size="md"
                    disabled={!canInitiateCheckout}
                    onClick={() => void handleCheckout(false)}
                  >
                    <ExternalLink className="h-4 w-4" aria-hidden="true" />
                    <span>{checkoutLabel}</span>
                  </Button>
                  {providerMode === "mock" ? (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!canInitiateCheckout}
                      onClick={() => void handleCheckout(true)}
                    >
                      Giả lập Timeout → UNKNOWN
                    </Button>
                  ) : null}
                </div>
                {authorizationId ? (
                  <p className="text-[11px] font-medium text-status-pass">
                    Đã cấp quyền tạm giữ ngân sách hợp lệ ✓
                  </p>
                ) : null}
              </div>
            </CardContent>
          </Card>

          {/* Canonical PaymentStatus + T19 Warning + Mock Reconciliation Controls */}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Trạng thái đối soát thanh toán</CardTitle>
                {activePaymentStateMeta ? (
                  <Badge variant={activePaymentStateMeta.tone}>
                    {activePaymentStateMeta.label}
                  </Badge>
                ) : (
                  <Badge variant="neutral">Chưa mở checkout</Badge>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {/* Mandatory T19 rule */}
              <div className="flex items-start gap-2 rounded-xl border border-amber-600/35 bg-amber-500/10 p-3 text-primary">
                <ShieldAlert
                  className="h-4 w-4 shrink-0 text-status-warn mt-0.5"
                  aria-hidden="true"
                />
                <p className="font-medium leading-relaxed">
                  Redirect / ảnh chụp màn hình KHÔNG xác nhận thanh toán — chỉ sự
                  kiện đối soát từ Guardian mới chuyển PAID
                </p>
              </div>

              {paymentStatus ? (
                <div className="space-y-2.5 rounded-xl border border-subtle bg-elevated/50 p-3 tabular-nums">
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <span className="text-secondary">Trạng thái:</span>{" "}
                      <strong className="text-primary">{paymentStatus.state}</strong>
                    </div>
                    <div>
                      <span className="text-secondary">Số tiền:</span>{" "}
                      <strong className="text-trust">
                        {formatVnd(paymentStatus.amount_vnd)}
                      </strong>
                    </div>
                    <div className="col-span-2">
                      <span className="text-secondary">Cập nhật:</span>{" "}
                      <span>{formatDateTimeVN(paymentStatus.updated_at)}</span>
                    </div>
                    {paymentStatus.receipt_ref ? (
                      <div className="col-span-2">
                        <span className="text-secondary">Biên lai đối soát:</span>{" "}
                        <span className="font-mono font-bold text-status-pass">
                          {paymentStatus.receipt_ref} (Đã đối soát)
                        </span>
                      </div>
                    ) : null}
                    {paymentStatus.reason_code ? (
                      <div className="col-span-2">
                        <span className="text-secondary">Mã lý do:</span>{" "}
                        <Badge variant="warn">{paymentStatus.reason_code}</Badge>
                      </div>
                    ) : null}
                  </div>

                  {/* Mock Event Demo Buttons */}
                  {providerMode === "mock" &&
                  (paymentStatus.state === "CHECKOUT_PENDING" ||
                    paymentStatus.state === "UNKNOWN") ? (
                    <div className="space-y-2 border-t border-subtle pt-2.5">
                      <div className="font-medium text-secondary">
                        Mô phỏng sự kiện đối soát cổng thanh toán (Mock):
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={actionBusy || isReviewer}
                          onClick={() => void handleMockProviderEvent("PAID")}
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Sự kiện PAID</span>
                        </Button>
                        {paymentStatus.state === "CHECKOUT_PENDING" ? (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={actionBusy || isReviewer}
                            onClick={() =>
                              void handleMockProviderEvent(
                                "UNKNOWN",
                                "PROVIDER_TIMEOUT",
                              )
                            }
                          >
                            <span>TIMEOUT → UNKNOWN</span>
                          </Button>
                        ) : null}
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={actionBusy}
                          onClick={() => void handleReconcile()}
                        >
                          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>Kiểm tra đối soát (Reconcile)</span>
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={actionBusy || isReviewer}
                          onClick={() =>
                            void handleMockProviderEvent(
                              "FAILED",
                              "MOCK_BANK_DECLINED",
                            )
                          }
                        >
                          <span>Sự kiện FAILED</span>
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : (
                <p className="text-secondary">
                  Chưa phát sinh giao dịch checkout. Sau khi bấm{" "}
                  <strong>Xác nhận điều khoản</strong> và{" "}
                  <strong>{checkoutLabel}</strong>, trạng thái đối soát sẽ hiển
                  thị tại đây.
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
