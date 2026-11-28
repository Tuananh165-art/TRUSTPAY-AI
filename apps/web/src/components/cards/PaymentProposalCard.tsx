"use client";

import React from "react";
import Link from "next/link";
import { ArrowRight, FileCheck2, Lock } from "lucide-react";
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
    <Card className="border-trust/35">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <FileCheck2 className="h-4 w-4 text-trust" aria-hidden="true" />
          Đề xuất thanh toán #{proposal.proposal_id}
        </CardTitle>
        <Badge variant={stateMeta.tone}>{stateMeta.label}</Badge>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <div className="grid grid-cols-2 gap-2">
          <div>
            <span className="text-secondary">Đơn hàng:</span>{" "}
            <span className="font-mono text-primary">{proposal.order_ref}</span>
          </div>
          <div>
            <span className="text-secondary">Phiên bản:</span>{" "}
            <span className="font-medium text-primary">v{proposal.version}</span>
          </div>
          <div>
            <span className="text-secondary">Nhà cung cấp:</span>{" "}
            <span className="font-medium text-primary">
              {proposal.merchant_masked_id || proposal.merchant_ref}
            </span>
          </div>
          <div>
            <span className="text-secondary">Hiệu lực:</span>{" "}
            <span className={expiry.expired ? "text-status-danger font-medium" : "text-primary"}>
              {expiry.label}
            </span>
          </div>
        </div>

        <div className="rounded-lg border border-subtle bg-elevated/60 p-2.5 space-y-1">
          {proposal.items.map((item) => (
            <div key={item.sku} className="flex justify-between">
              <span className="text-primary">
                {item.name} × {item.quantity}
              </span>
              <span className="font-medium text-primary">
                {formatVnd(item.line_total_vnd)}
              </span>
            </div>
          ))}
          <div className="flex justify-between text-secondary pt-1 border-t border-subtle">
            <span>Phí giao dịch</span>
            <span>{formatVnd(proposal.fee_vnd)}</span>
          </div>
          <div className="flex justify-between font-bold text-sm text-trust pt-1 border-t border-subtle">
            <span>Tổng thanh toán</span>
            <span>{formatVnd(proposal.total_vnd)}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[11px] text-secondary">
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="font-mono">
              Hash: {proposal.canonical_terms_hash.slice(0, 18)}…
            </span>
            <span>· Tạo lúc {formatDateTimeVN(proposal.created_at)}</span>
          </div>
          <Link
            href={`/review/${encodeURIComponent(proposal.proposal_id)}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-trust px-3 py-2 text-xs font-medium text-trust-fg hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
          >
            <span>Mở Payment Review (Trusted UI)</span>
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
