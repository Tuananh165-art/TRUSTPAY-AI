"use client";

import React, { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, MessageSquareQuote, ShieldOff, Store } from "lucide-react";
import {
  ApiClientError,
  confirmOrder,
  getCatalogProducts,
  getOrder,
  OrderRecord,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatVnd } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";

export function SalesPanel() {
  const { token, user } = useAuth();
  const [orderLookupId, setOrderLookupId] = useState("");
  const [loadedOrder, setLoadedOrder] = useState<OrderRecord | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const isTenantAMerchant =
    user?.role === "merchant" && user?.tenant_id === "tenant-a";

  const catalogQuery = useQuery({
    queryKey: ["sales", "catalog", user?.tenant_id, user?.role],
    queryFn: () => getCatalogProducts(token!, { limit: 10 }),
    enabled: Boolean(token && user?.tenant_id === "tenant-a"),
  });

  const lookupOrderMutation = useMutation({
    mutationFn: (orderId: string) => getOrder(token!, orderId),
    onSuccess: (order) => {
      setLoadedOrder(order);
      setStatusError(null);
    },
    onError: (err) => {
      setLoadedOrder(null);
      if (err instanceof ApiClientError) {
        setStatusError(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setStatusError("Không thể truy vấn đơn hàng.");
      }
    },
  });

  const confirmOrderMutation = useMutation({
    mutationFn: ({
      orderId,
      version,
    }: {
      orderId: string;
      version: number;
    }) => confirmOrder(token!, orderId, version),
    onSuccess: (updated) => {
      setLoadedOrder(updated);
      setStatusError(null);
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setStatusError(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setStatusError("Không thể xác nhận đơn hàng.");
      }
    },
  });

  if (!token || !user) return null;

  if (user.tenant_id !== "tenant-a" || user.role !== "merchant") {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldOff className="h-4 w-4 text-status-warn" aria-hidden="true" />
            Bảng điều khiển Shop (Chỉ dành cho Chủ shop Tenant A)
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-xs text-secondary">
          <p>
            Tài khoản hiện tại (<strong>{user.user_id}</strong> · tenant{" "}
            <strong>{user.tenant_id}</strong> · vai trò{" "}
            <strong>{user.role}</strong>) không có quyền thao tác quản lý đơn
            của Shop TechVN (Tenant A).
          </p>
          <p>
            Chuyển sang tài khoản <strong>Shop TechVN · Chủ shop (Tenant A)</strong>{" "}
            để quản lý tồn kho và xác nhận đơn nháp một lần.
          </p>
        </CardContent>
      </Card>
    );
  }

  const products = catalogQuery.data?.items || [];

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <Store className="h-4 w-4 text-trust" aria-hidden="true" />
          Shop TechVN · Quản lý bán hàng
        </CardTitle>
        <Badge variant="pass">Chủ shop Tenant A</Badge>
      </CardHeader>
      <CardContent className="space-y-4 text-xs">
        <div className="space-y-2">
          <div className="font-semibold text-secondary">
            Tồn kho hiện có ({products.length})
          </div>
          <div className="space-y-1.5">
            {products.map((p) => (
              <div
                key={p.sku}
                className="flex items-center justify-between rounded-lg border border-subtle bg-elevated/50 px-3 py-2"
              >
                <div>
                  <div className="font-medium text-primary">{p.name}</div>
                  <div className="text-[11px] font-mono text-secondary">
                    {p.sku} · Tồn: {p.stock_available}
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-semibold text-trust">
                    {formatVnd(p.unit_price_vnd)}
                  </div>
                  <div className="text-[11px] text-secondary">
                    Phí: {formatVnd(p.fee_vnd)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-2 border-t border-subtle pt-3">
          <Label htmlFor="merchant-order-lookup">
            Kiểm tra & Xác nhận đơn nháp một lần
          </Label>
          <div className="flex gap-2">
            <Input
              id="merchant-order-lookup"
              placeholder="Nhập mã đơn (vd: ord-...)"
              value={orderLookupId}
              onChange={(e) => setOrderLookupId(e.target.value)}
            />
            <Button
              size="md"
              variant="secondary"
              disabled={!orderLookupId.trim()}
              loading={lookupOrderMutation.isPending}
              onClick={() => lookupOrderMutation.mutate(orderLookupId.trim())}
            >
              Tra cứu
            </Button>
          </div>
        </div>

        {statusError ? (
          <div
            role="alert"
            className="rounded-lg border border-red-600/30 bg-red-500/10 p-2.5 text-status-danger"
          >
            {statusError}
          </div>
        ) : null}

        {loadedOrder ? (
          <div className="rounded-lg border border-subtle bg-elevated/60 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono font-semibold text-primary">
                {loadedOrder.order_id} (v{loadedOrder.version})
              </span>
              <Badge
                variant={loadedOrder.status === "CONFIRMED" || loadedOrder.status === "PAID" ? "pass" : "warn"}
              >
                {loadedOrder.status}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-secondary">Tổng giá trị đơn</span>
              <span className="font-semibold text-trust">
                {formatVnd(loadedOrder.total_vnd)}
              </span>
            </div>
            {loadedOrder.customer_reply_preview_vi ? (
              <div className="rounded-md border border-subtle bg-surface p-2 space-y-1">
                <div className="flex items-center gap-1 font-medium text-secondary">
                  <MessageSquareQuote className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Xem trước tin nhắn khách hàng (Chưa tự động gửi)</span>
                </div>
                <p className="text-primary">{loadedOrder.customer_reply_preview_vi}</p>
              </div>
            ) : null}
            {isTenantAMerchant && loadedOrder.status === "DRAFT" ? (
              <Button
                size="sm"
                variant="primary"
                loading={confirmOrderMutation.isPending}
                onClick={() =>
                  confirmOrderMutation.mutate({
                    orderId: loadedOrder.order_id,
                    version: loadedOrder.version,
                  })
                }
              >
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Xác nhận đơn hàng (1 lần)</span>
              </Button>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
