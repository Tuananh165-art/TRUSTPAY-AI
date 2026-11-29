"use client";

import React, { useState } from "react";
import Link from "next/link";
import { PackageCheck, ShoppingBag, ArrowRight, AlertCircle } from "lucide-react";
import type { PaymentProposal, QuoteSnapshot } from "@trustpay/contracts";
import {
  ApiClientError,
  CatalogProduct,
  createOrderDraft,
  createProposal,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import {
  formatDateTimeVN,
  formatTimeRemaining,
  formatVnd,
} from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export interface ShoppingCardsProps {
  quotes?: QuoteSnapshot[];
  products?: CatalogProduct[];
  budgetCapVnd?: number;
  onProposalCreated?: (proposal: PaymentProposal) => void;
}

export function ShoppingCards({
  quotes = [],
  products = [],
  budgetCapVnd = 1_500_000,
  onProposalCreated,
}: ShoppingCardsProps) {
  const { token, user } = useAuth();
  const [busySku, setBusySku] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [createdProposals, setCreatedProposals] = useState<
    Record<string, PaymentProposal>
  >({});

  const normalizedItems: Array<{
    sku: string;
    name: string;
    merchantMasked: string;
    unitPriceVnd: number;
    feeVnd: number;
    totalVnd: number;
    stockAvailable: number;
    expiresAt?: string;
    quoteId: string;
    evidenceId?: string;
    isA2A: boolean;
  }> =
    quotes.length > 0
      ? quotes.slice(0, 3).map((q) => ({
          sku: q.sku,
          name: q.product_name,
          merchantMasked: q.merchant_masked_id || q.merchant_display_name,
          unitPriceVnd: q.unit_price_vnd,
          feeVnd: q.fee_vnd,
          totalVnd: q.total_vnd,
          stockAvailable: q.stock_available,
          expiresAt: q.expires_at,
          quoteId: q.quote_id,
          evidenceId: q.source_evidence_id,
          isA2A: Boolean(q.a2a_task_id),
        }))
      : products.slice(0, 3).map((p) => ({
          sku: p.sku,
          name: p.name,
          merchantMasked: p.merchant_ref,
          unitPriceVnd: p.unit_price_vnd,
          feeVnd: p.fee_vnd,
          totalVnd: p.unit_price_vnd + p.fee_vnd,
          stockAvailable: p.stock_available,
          quoteId: `quote-${p.sku.toLowerCase()}`,
          isA2A: false,
        }));

  const handleCreateOrderAndProposal = async (item: (typeof normalizedItems)[number]) => {
    if (!token) return;
    setBusySku(item.sku);
    setErrorMsg(null);
    try {
      const order = await createOrderDraft(token, {
        quote_ref: item.quoteId,
        sku: item.sku,
        quantity: 1,
      });
      const proposal = await createProposal(token, {
        order_ref: order.order_id,
        quote_ref: item.quoteId,
        agent_ref: "shopping",
      });
      setCreatedProposals((prev) => ({ ...prev, [item.sku]: proposal }));
      onProposalCreated?.(proposal);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể tạo đơn nháp và đề xuất thanh toán.");
      }
    } finally {
      setBusySku(null);
    }
  };

  if (normalizedItems.length === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-trust" aria-hidden="true" />
            Gợi ý mua sắm (Tối đa 3 báo giá)
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-secondary">
            Chưa có báo giá sản phẩm nào trong phiên này. Hãy hỏi trợ lý mua sắm
            để tìm kiếm và đối chiếu giá theo ngân sách VND.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-trust" aria-hidden="true" />
          Báo giá sản phẩm ({normalizedItems.length}/3)
        </CardTitle>
        <Badge variant="neutral">Hạn mức/giao dịch: {formatVnd(budgetCapVnd)}</Badge>
      </CardHeader>
      <CardContent className="space-y-3">
        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-2.5 text-xs text-status-danger"
          >
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        <div className="grid gap-3 md:grid-cols-3">
          {normalizedItems.map((item) => {
            const exceedsCap = item.totalVnd > budgetCapVnd;
            const expiry = item.expiresAt
              ? formatTimeRemaining(item.expiresAt)
              : null;
            const created = createdProposals[item.sku];

            return (
              <div
                key={item.sku}
                className="flex flex-col justify-between rounded-xl border border-subtle bg-elevated/50 p-3 space-y-3"
              >
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-[11px] font-mono text-secondary">
                      {item.sku}
                    </span>
                    <Badge variant={exceedsCap ? "danger" : "pass"}>
                      {exceedsCap ? "Vượt hạn mức GD" : "Trong hạn mức"}
                    </Badge>
                  </div>

                  <h4 className="text-sm font-semibold text-primary leading-snug">
                    {item.name}
                  </h4>

                  <div className="flex flex-wrap gap-1.5">
                    <Badge variant={item.isA2A ? "warn" : "neutral"}>
                      {item.isA2A ? "Báo giá A2A Peer" : "Danh mục nội bộ"}
                    </Badge>
                    <Badge variant={item.stockAvailable > 0 ? "neutral" : "danger"}>
                      Tồn kho: {item.stockAvailable}
                    </Badge>
                  </div>

                  <dl className="space-y-1 border-t border-subtle pt-2 text-xs">
                    <div className="flex justify-between">
                      <dt className="text-secondary">Đơn giá</dt>
                      <dd className="font-medium text-primary">
                        {formatVnd(item.unitPriceVnd)}
                      </dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-secondary">Phí dự kiến</dt>
                      <dd className="font-medium text-primary">
                        {formatVnd(item.feeVnd)}
                      </dd>
                    </div>
                    <div className="flex justify-between border-t border-subtle pt-1 font-semibold">
                      <dt className="text-primary">Tổng cộng</dt>
                      <dd className="text-trust">{formatVnd(item.totalVnd)}</dd>
                    </div>
                  </dl>

                  {item.expiresAt && expiry ? (
                    <p className="text-[11px] text-secondary">
                      Hiệu lực báo giá: {expiry.label} (
                      {formatDateTimeVN(item.expiresAt)})
                    </p>
                  ) : null}
                  <p className="text-[11px] text-secondary">
                    NCC: {item.merchantMasked}
                    {item.evidenceId ? ` · Chứng cứ: ${item.evidenceId}` : ""}
                  </p>
                </div>

                {created ? (
                  <Link
                    href={`/review/${encodeURIComponent(created.proposal_id)}`}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-trust px-3 py-2 text-xs font-medium text-trust-fg hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                  >
                    <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Mở Payment Review</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                ) : (
                  <Button
                    size="sm"
                    variant={exceedsCap ? "outline" : "primary"}
                    disabled={
                      !token ||
                      user?.role === "reviewer" ||
                      item.stockAvailable <= 0 ||
                      Boolean(expiry?.expired)
                    }
                    loading={busySku === item.sku}
                    onClick={() => void handleCreateOrderAndProposal(item)}
                  >
                    Lập đơn & Đề xuất thanh toán
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}
