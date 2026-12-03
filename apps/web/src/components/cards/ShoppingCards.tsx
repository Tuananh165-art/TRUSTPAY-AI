"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  ExternalLink,
  Globe,
  Loader2,
  PackageCheck,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
} from "lucide-react";
import type { PaymentProposal, QuoteSnapshot } from "@trustpay/contracts";
import {
  ApiClientError,
  CatalogProduct,
  createOrderDraft,
  createProposal,
  WebProductResult,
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
  webProducts?: WebProductResult[];
  googleShoppingUrl?: string | null;
  webSearchLoading?: boolean;
  searchQuery?: string;
  onSearchWebMore?: () => void;
  budgetCapVnd?: number;
  onProposalCreated?: (proposal: PaymentProposal) => void;
}

function toSafeHttpUrl(raw?: string | null): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

function extractDomain(url: string, explicitDomain?: string): string {
  if (explicitDomain && explicitDomain.trim()) return explicitDomain.trim();
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "web";
  }
}

export function ShoppingCards({
  quotes = [],
  products = [],
  webProducts = [],
  googleShoppingUrl = null,
  webSearchLoading = false,
  searchQuery = "",
  onSearchWebMore,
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

  const safeWebProducts = webProducts
    .map((item) => {
      const safeUrl = toSafeHttpUrl(item.url);
      if (!safeUrl) return null;
      return {
        ...item,
        safeUrl,
        displayDomain: extractDomain(safeUrl, item.domain),
      };
    })
    .filter((item): item is NonNullable<typeof item> => item !== null);

  const safeGoogleUrl =
    toSafeHttpUrl(googleShoppingUrl) ||
    (searchQuery.trim()
      ? `https://www.google.com/search?tbm=shop&q=${encodeURIComponent(searchQuery.trim())}`
      : null);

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
        setErrorMsg(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorMsg("Không thể tạo đơn nháp và đề xuất thanh toán.");
      }
    } finally {
      setBusySku(null);
    }
  };

  if (
    normalizedItems.length === 0 &&
    safeWebProducts.length === 0 &&
    !safeGoogleUrl &&
    !webSearchLoading
  ) {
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
    <div className="space-y-4">
      {normalizedItems.length > 0 ? (
        <Card className="overflow-hidden">
          <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 bg-elevated/35">
            <div className="space-y-0.5">
              <CardTitle className="flex items-center gap-2">
                <ShoppingBag className="h-4 w-4 text-trust" aria-hidden="true" />
                <span>Báo giá sản phẩm ({normalizedItems.length}/3)</span>
              </CardTitle>
              <p className="flex items-center gap-1 text-[11px] font-medium text-trust">
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Sản phẩm có sẵn (Bảo vệ Guardian)</span>
              </p>
            </div>
            <Badge variant="neutral" className="tabular-nums">
              Hạn mức/giao dịch: {formatVnd(budgetCapVnd)}
            </Badge>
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
                    className="flex flex-col justify-between rounded-xl border border-subtle bg-elevated/40 p-3.5 space-y-3 transition-colors hover:border-trust/40"
                  >
                    <div className="space-y-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <span className="rounded-md bg-surface px-1.5 py-0.5 text-[11px] font-mono text-secondary border border-subtle/70">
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
                        <Badge variant={item.isA2A ? "warn" : "trust"}>
                          {item.isA2A ? "Đối tác A2A" : "Đơn vị bán đã xác minh"}
                        </Badge>
                        <Badge variant={item.stockAvailable > 0 ? "neutral" : "danger"}>
                          Còn {item.stockAvailable} sp
                        </Badge>
                      </div>

                      <dl className="space-y-1 border-t border-subtle pt-2 text-xs tabular-nums">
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

                      <div className="space-y-0.5 text-[11px] text-secondary">
                        <div>Đơn vị bán: {item.merchantMasked}</div>
                        {item.expiresAt && expiry ? (
                          <div>Hiệu lực báo giá: {expiry.label}</div>
                        ) : null}
                      </div>

                      <details className="rounded-lg border border-subtle/70 bg-surface/70 px-2.5 py-1.5 text-[11px]">
                        <summary className="cursor-pointer font-medium text-secondary hover:text-primary">
                          Chi tiết xác thực &amp; kiểm toán
                        </summary>
                        <div className="mt-1.5 space-y-1 border-t border-subtle/60 pt-1.5 font-mono text-[10px] text-secondary break-all">
                          <div>Mã báo giá: {item.quoteId}</div>
                          {item.evidenceId ? <div>Chứng cứ: {item.evidenceId}</div> : null}
                          {item.expiresAt ? (
                            <div>Hạn: {formatDateTimeVN(item.expiresAt)}</div>
                          ) : null}
                        </div>
                      </details>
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
      ) : null}

      {(safeWebProducts.length > 0 || safeGoogleUrl || webSearchLoading) ? (
        <Card className="overflow-hidden border-subtle">
          <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 bg-elevated/35">
            <div className="space-y-0.5">
              <CardTitle className="flex items-center gap-2">
                <Globe className="h-4 w-4 text-trust" aria-hidden="true" />
                <span>Sản phẩm tìm thấy trên Web / Google</span>
              </CardTitle>
              <p className="text-[11px] text-secondary">
                Liên kết tham khảo từ các sàn &amp; cửa hàng trực tuyến — mở trang sản phẩm để xem chi tiết.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {onSearchWebMore ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={webSearchLoading || !token}
                  onClick={onSearchWebMore}
                >
                  {webSearchLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <span>Tìm thêm trên Web/Google</span>
                </Button>
              ) : null}
              {safeGoogleUrl ? (
                <a
                  href={safeGoogleUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex h-8 items-center gap-1.5 rounded-md bg-trust px-3 text-xs font-medium text-trust-fg shadow-sm hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                >
                  <span>Tìm thêm trên Google Shopping ↗</span>
                </a>
              ) : null}
            </div>
          </CardHeader>
          <CardContent>
            {webSearchLoading && safeWebProducts.length === 0 ? (
              <div className="grid gap-3 md:grid-cols-3">
                {[1, 2, 3].map((idx) => (
                  <div
                    key={idx}
                    className="h-32 animate-pulse rounded-xl border border-subtle bg-elevated/50"
                  />
                ))}
              </div>
            ) : safeWebProducts.length === 0 ? (
              <p className="text-xs text-secondary">
                Chưa có liên kết sản phẩm web trực tiếp. Bạn có thể bấm{" "}
                <strong>Tìm thêm trên Web/Google</strong> hoặc mở Google Shopping để so sánh giá thị trường.
              </p>
            ) : (
              <div className="grid gap-3 md:grid-cols-3">
                {safeWebProducts.map((item) => (
                  <a
                    key={item.safeUrl}
                    href={item.safeUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="group flex flex-col justify-between rounded-xl border border-subtle bg-surface p-3.5 space-y-2.5 transition-all hover:border-trust hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                  >
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <Badge variant="neutral" className="text-[11px]">
                          {item.displayDomain}
                        </Badge>
                        {item.price_hint_vnd && item.price_hint_vnd > 0 ? (
                          <Badge variant="trust" className="tabular-nums text-[11px]">
                            ~{formatVnd(item.price_hint_vnd)}
                          </Badge>
                        ) : null}
                      </div>
                      <h4 className="text-sm font-semibold text-primary leading-snug group-hover:text-trust transition-colors">
                        {item.title}
                      </h4>
                      {item.snippet ? (
                        <p className="text-xs text-secondary line-clamp-2 leading-relaxed">
                          {item.snippet}
                        </p>
                      ) : null}
                    </div>
                    <div className="flex items-center justify-between border-t border-subtle/60 pt-2 text-xs font-medium text-trust">
                      <span>Mở trang sản phẩm ↗</span>
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    </div>
                  </a>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
