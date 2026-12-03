"use client";

import React from "react";
import Link from "next/link";
import { ArrowRight, ChevronDown, FileCheck2, ShieldCheck } from "lucide-react";
import type { PaymentProposal } from "@trustpay/contracts";
import {
  formatDateTimeVN,
  formatTimeRemaining,
  formatVnd,
  PAYMENT_STATE_LABELS,
} from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export function PaymentProposalCard({
  proposal,
}: {
  proposal: PaymentProposal;
}) {
  const stateMeta = PAYMENT_STATE_LABELS[proposal.state] || {
    label: proposal.state,
    tone: "neutral" as const,
    description: "",
  };
  const expiry = formatTimeRemaining(proposal.expires_at);

  return (
    <Card className="border-trust/35 overflow-hidden">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 bg-trust/5">
        <CardTitle className="flex items-center gap-2">
          <FileCheck2 className="h-4 w-4 text-trust" aria-hidden="true" />
          <span>Đề xuất thanh toán</span>
        </CardTitle>
        <Badge variant={stateMeta.tone}>{stateMeta.label}</Badge>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <span className="text-secondary">Đơn vị bán đã xác minh:</span>{" "}
            <span className="font-semibold text-primary">
              {proposal.merchant_masked_id || proposal.merchant_ref}
            </span>
          </div>
          <div>
            <span className="text-secondary">Hiệu lực:</span>{" "}
            <span className={expiry.expired ? "text-status-danger font-medium" : "text-primary font-medium"}>
              {expiry.label}
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-subtle bg-elevated/50 p-3 space-y-1.5 tabular-nums">
          {proposal.items.map((item) => (
            <div key={item.sku} className="flex justify-between gap-2">
              <span className="text-primary font-medium">
                {item.name} × {item.quantity}
              </span>
              <span className="font-medium text-primary shrink-0">
                {formatVnd(item.line_total_vnd)}
              </span>
            </div>
          ))}
          <div className="flex justify-between text-secondary pt-1.5 border-t border-subtle">
            <span>Tạm tính</span>
            <span>{formatVnd(proposal.subtotal_vnd)}</span>
          </div>
          <div className="flex justify-between text-secondary">
            <span>Phí giao dịch</span>
            <span>{formatVnd(proposal.fee_vnd)}</span>
          </div>
          <div className="flex justify-between font-bold text-sm text-trust pt-1.5 border-t border-subtle">
            <span>Tổng thanh toán</span>
            <span>{formatVnd(proposal.total_vnd)}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-status-pass">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Điều khoản đã niêm phong bảo mật ✓</span>
          </span>
          <Link
            href={`/review/${encodeURIComponent(proposal.proposal_id)}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-trust px-3 py-2 text-xs font-medium text-trust-fg hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
          >
            <span>Mở Payment Review (Trusted UI)</span>
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        <details className="rounded-lg border border-subtle/80 bg-elevated/40 px-3 py-2">
          <summary className="flex cursor-pointer items-center justify-between text-[11px] font-medium text-secondary hover:text-primary">
            <span>Chi tiết xác thực &amp; kiểm toán</span>
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          </summary>
          <div className="mt-2 space-y-1 border-t border-subtle/70 pt-2 font-mono text-[11px] text-secondary break-all">
            <div>proposal_id: {proposal.proposal_id}</div>
            <div>order_ref: {proposal.order_ref}</div>
            <div>
              quote_ref: {proposal.quote_ref} (v{proposal.quote_version})
            </div>
            <div>version: v{proposal.version}</div>
            <div>canonical_terms_hash: {proposal.canonical_terms_hash}</div>
            <div>Tạo lúc: {formatDateTimeVN(proposal.created_at)}</div>
          </div>
        </details>
      </CardContent>
    </Card>
  );
}
