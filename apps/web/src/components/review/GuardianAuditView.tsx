"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  ChevronDown,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
} from "lucide-react";
import {
  ApiClientError,
  AuditEvent,
  getAuditEvents,
  revokeAuthorization,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatDateTimeVN } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

interface ExtendedAuditEvent extends AuditEvent {
  tenant_id?: string;
  details?: Record<string, unknown>;
}

interface AuthSummary {
  authorization_id: string;
  proposal_id: string;
  revoked: boolean;
  settled: boolean;
  last_outcome: string;
  last_timestamp: string;
}

function getOutcomeVariant(outcome: string): "pass" | "warn" | "danger" | "neutral" {
  const up = outcome.toUpperCase();
  if (up.includes("PAID") || up.includes("ALLOW")) return "pass";
  if (up.includes("DENY") || up.includes("REJECT") || up.includes("FAIL") || up.includes("MISMATCH")) {
    return "danger";
  }
  if (
    up.includes("REQUIRE") ||
    up.includes("PENDING") ||
    up.includes("UNKNOWN") ||
    up.includes("REVOKED") ||
    up.includes("STALE") ||
    up.includes("EXPIRED")
  ) {
    return "warn";
  }
  return "neutral";
}

export function GuardianAuditView() {
  const { token, user, isAuthenticated } = useAuth();
  const queryClient = useQueryClient();
  const [events, setEvents] = useState<ExtendedAuditEvent[]>([]);
  const [guardianMode, setGuardianMode] = useState<string>("MOCK_GUARDIAN_FIXTURE");
  const [loading, setLoading] = useState(true);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [manualAuthId, setManualAuthId] = useState("");
  const [filterText, setFilterText] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<string>("ALL");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  const loadAudit = useCallback(async () => {
    if (!token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = (await getAuditEvents(token, 100)) as {
        items: ExtendedAuditEvent[];
        guardian_mode?: string;
      };
      setEvents(res.items || []);
      if (res.guardian_mode) setGuardianMode(res.guardian_mode);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể tải nhật ký kiểm toán Guardian.");
      }
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  const authorizations = useMemo<AuthSummary[]>(() => {
    const map = new Map<string, AuthSummary>();
    for (const ev of events) {
      if (!ev.authorization_id) continue;
      const existing = map.get(ev.authorization_id);
      const isRevoked =
        ev.action === "AUTHORIZATION_REVOKED" ||
        ev.action === "PROPOSAL_REJECTED" ||
        ev.outcome === "REVOKED";
      const isSettled = ev.outcome === "PAID" || ev.outcome === "CHECKOUT_PENDING";
      if (!existing) {
        map.set(ev.authorization_id, {
          authorization_id: ev.authorization_id,
          proposal_id: ev.proposal_id || ev.correlation_id,
          revoked: isRevoked,
          settled: isSettled,
          last_outcome: ev.outcome,
          last_timestamp: ev.timestamp,
        });
      } else {
        if (isRevoked) existing.revoked = true;
        if (isSettled) existing.settled = true;
      }
    }
    return Array.from(map.values());
  }, [events]);

  const filteredEvents = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    return events.filter((ev) => {
      if (outcomeFilter !== "ALL" && !ev.outcome.toUpperCase().includes(outcomeFilter)) {
        return false;
      }
      if (!q) return true;
      return (
        ev.audit_id.toLowerCase().includes(q) ||
        ev.action.toLowerCase().includes(q) ||
        ev.outcome.toLowerCase().includes(q) ||
        ev.correlation_id.toLowerCase().includes(q) ||
        (ev.authorization_id || "").toLowerCase().includes(q) ||
        (ev.reason_codes || []).some((c) => c.toLowerCase().includes(q))
      );
    });
  }, [events, filterText, outcomeFilter]);

  const handleRevoke = async (authOrProposalId: string) => {
    if (!token || !authOrProposalId.trim() || revokingId) return;
    setRevokingId(authOrProposalId);
    setErrorMsg(null);
    setNoticeMsg(null);

    try {
      const outcome = await revokeAuthorization(token, authOrProposalId.trim());
      setNoticeMsg(
        `Đã thu hồi quyền ${outcome.authorization_id} lúc ${formatDateTimeVN(outcome.revoked_at)} — mọi lượt mở checkout sau này đã bị chặn.`,
      );
      setManualAuthId("");
      await queryClient.invalidateQueries({ queryKey: ["finance"] });
      await loadAudit();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể thu hồi quyền ủy quyền.");
      }
    } finally {
      setRevokingId(null);
    }
  };

  if (!isAuthenticated || !user) {
    return (
      <div className="mx-auto max-w-3xl p-4 md:p-6">
        <Card>
          <CardHeader>
            <CardTitle>Yêu cầu đăng nhập</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm text-secondary">
            <p>Vui lòng đăng nhập tài khoản demo để xem nhật ký Guardian Audit.</p>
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

  return (
    <div className="mx-auto max-w-6xl p-4 md:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-primary">
            Nhật ký kiểm toán &amp; Ủy quyền Guardian (Audit Trail)
          </h1>
          <p className="text-xs text-secondary">
            Theo dõi toàn bộ dấu vết xác thực, lý do phê duyệt/từ chối và thu hồi quyền ủy quyền chưa thanh toán.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge
            variant="trust"
            title={guardianMode === "MOCK_GUARDIAN_FIXTURE" ? "Guardian mô phỏng" : guardianMode}
          >
            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
            <span>Bảo vệ Guardian</span>
          </Badge>
          <Badge variant="neutral">{user.tenant_id}</Badge>
          <Button
            variant="outline"
            size="sm"
            loading={loading}
            onClick={() => void loadAudit()}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Làm mới</span>
          </Button>
        </div>
      </div>

      <div aria-live="polite" className="space-y-2">
        {noticeMsg ? (
          <div className="flex items-start gap-2 rounded-xl border border-emerald-600/30 bg-emerald-500/10 p-3 text-xs text-status-pass">
            <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{noticeMsg}</span>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}
      </div>

      {/* Authorization Scopes & Revocation (T22) */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-trust" aria-hidden="true" />
            <span>Phạm vi ủy quyền &amp; Thu hồi quyền (Revoke)</span>
          </CardTitle>
          <CardDescription>
            Thu hồi quyền ủy quyền chưa thanh toán để giải phóng ngân sách tạm giữ và
            chặn mọi lần mở checkout tiếp theo.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          {authorizations.length === 0 ? (
            <p className="text-secondary">
              Chưa ghi nhận mã ủy quyền nào trong phạm vi tài khoản hiện tại.
            </p>
          ) : (
            <div className="grid gap-2.5 sm:grid-cols-2">
              {authorizations.map((auth) => (
                <div
                  key={auth.authorization_id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-subtle bg-elevated/50 p-3"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-semibold text-primary truncate">
                        {auth.authorization_id}
                      </span>
                      <Badge
                        variant={
                          auth.revoked
                            ? "warn"
                            : auth.settled
                              ? "pass"
                              : "trust"
                        }
                      >
                        {auth.revoked
                          ? "Đã thu hồi"
                          : auth.settled
                            ? auth.last_outcome
                            : "Đang cấp quyền"}
                      </Badge>
                    </div>
                    <div className="text-[11px] text-secondary">
                      Đề xuất:{" "}
                      <Link
                        href={`/review/${encodeURIComponent(auth.proposal_id)}`}
                        className="font-mono text-trust hover:underline"
                      >
                        {auth.proposal_id}
                      </Link>
                    </div>
                  </div>
                  <Button
                    variant="danger"
                    size="sm"
                    disabled={
                      auth.revoked ||
                      auth.settled ||
                      revokingId === auth.authorization_id
                    }
                    loading={revokingId === auth.authorization_id}
                    onClick={() => void handleRevoke(auth.authorization_id)}
                  >
                    <Ban className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Thu hồi quyền (Revoke)</span>
                  </Button>
                </div>
              ))}
            </div>
          )}

          {/* Direct Revoke by ID helper */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleRevoke(manualAuthId);
            }}
            className="flex flex-wrap items-center gap-2 border-t border-subtle pt-3"
          >
            <Input
              aria-label="Nhập authorization_id hoặc proposal_id để thu hồi"
              placeholder="Nhập mã ủy quyền hoặc mã đề xuất (vd: auth-...)"
              value={manualAuthId}
              onChange={(e) => setManualAuthId(e.target.value)}
              className="max-w-sm font-mono text-xs"
            />
            <Button
              type="submit"
              variant="outline"
              size="md"
              disabled={!manualAuthId.trim() || Boolean(revokingId)}
            >
              <ShieldOff className="h-4 w-4" aria-hidden="true" />
              <span>Thu hồi theo mã</span>
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* Redacted Audit Timeline */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle>Dòng thời gian sự kiện (Đã che dữ liệu nhạy cảm)</CardTitle>
              <CardDescription>
                Hiển thị {filteredEvents.length} / {events.length} sự kiện kiểm toán hợp lệ.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                aria-label="Tìm kiếm nhật ký kiểm toán"
                placeholder="Lọc theo mã đề xuất, hành động, lý do..."
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                className="w-64 text-xs"
              />
              <select
                aria-label="Lọc theo kết quả"
                value={outcomeFilter}
                onChange={(e) => setOutcomeFilter(e.target.value)}
                className="h-10 rounded-lg border border-subtle bg-surface px-2.5 text-xs text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
              >
                <option value="ALL">Tất cả kết quả</option>
                <option value="ALLOW">ALLOW / Phê duyệt</option>
                <option value="DENY">DENY / Từ chối</option>
                <option value="PAID">PAID / Đã đối soát</option>
                <option value="UNKNOWN">UNKNOWN / Timeout</option>
                <option value="REVOKED">REVOKED / Thu hồi</option>
              </select>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="space-y-2">
              <div className="h-14 animate-pulse rounded-lg bg-elevated" />
              <div className="h-14 animate-pulse rounded-lg bg-elevated" />
            </div>
          ) : filteredEvents.length === 0 ? (
            <div className="rounded-xl border border-dashed border-subtle bg-elevated/40 p-6 text-center text-xs text-secondary">
              Chưa có sự kiện kiểm toán nào khớp bộ lọc. Hãy thử chạy luồng mua sắm /
              duyệt thanh toán ở Workspace.
            </div>
          ) : (
            <div className="space-y-2.5">
              {filteredEvents.map((ev) => (
                <div
                  key={ev.audit_id}
                  className="rounded-xl border border-subtle bg-elevated/40 p-3 text-xs space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-primary">
                        {ev.action}
                      </span>
                      <Badge variant={getOutcomeVariant(ev.outcome)}>
                        {ev.outcome}
                      </Badge>
                      {ev.reason_codes?.map((code) => (
                        <Badge key={code} variant="neutral">
                          {code}
                        </Badge>
                      ))}
                    </div>
                    <span className="text-[11px] text-secondary">
                      {formatDateTimeVN(ev.timestamp)}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-secondary">
                    <span>
                      Audit: <code className="text-primary">{ev.audit_id}</code>
                    </span>
                    <span>
                      Actor: <code className="text-primary">{ev.actor_ref}</code>
                    </span>
                    <span>
                      Correlation:{" "}
                      {ev.correlation_id.startsWith("prop-") ? (
                        <Link
                          href={`/review/${encodeURIComponent(ev.correlation_id)}`}
                          className="font-mono text-trust hover:underline"
                        >
                          {ev.correlation_id}
                        </Link>
                      ) : (
                        <code className="text-primary">{ev.correlation_id}</code>
                      )}
                    </span>
                    {ev.authorization_id ? (
                      <span>
                        Auth:{" "}
                        <code className="text-primary">{ev.authorization_id}</code>
                      </span>
                    ) : null}
                  </div>

                  {ev.details && Object.keys(ev.details).length > 0 ? (
                    <details className="rounded-lg border border-subtle/80 bg-surface px-2.5 py-1.5">
                      <summary className="flex cursor-pointer items-center justify-between text-[11px] font-medium text-secondary hover:text-primary">
                        <span>Chi tiết kỹ thuật</span>
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      </summary>
                      <pre className="mt-1.5 overflow-x-auto border-t border-subtle/60 pt-1.5 font-mono text-[11px] text-secondary">
                        {JSON.stringify(ev.details, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
