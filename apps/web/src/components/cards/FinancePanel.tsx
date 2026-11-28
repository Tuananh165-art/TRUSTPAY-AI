"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw, Wallet } from "lucide-react";
import { ApiClientError, getFinanceSummary } from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatDateTimeVN, formatVnd } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function FinancePanel({
  proposedAmountVnd,
}: {
  proposedAmountVnd?: number;
}) {
  const { token, user } = useAuth();

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["finance", "summary", user?.user_id, proposedAmountVnd],
    queryFn: () =>
      getFinanceSummary(token!, { proposed_amount_vnd: proposedAmountVnd }),
    enabled: Boolean(token),
  });

  if (!token) return null;

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <Wallet className="h-4 w-4 text-trust" aria-hidden="true" />
          Ngân sách & Sổ chi tiêu (VND)
        </CardTitle>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => void refetch()}
          loading={isFetching}
          aria-label="Làm mới dữ liệu tài chính"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading ? (
          <div className="space-y-2 animate-pulse" aria-label="Đang tổng hợp dữ liệu tài chính">
            <div className="h-4 w-3/4 rounded bg-elevated" />
            <div className="h-16 w-full rounded bg-elevated" />
          </div>
        ) : isError ? (
          <div role="alert" className="space-y-2 rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs">
            <p className="font-medium text-status-danger">
              {error instanceof ApiClientError
                ? `${error.message} (Req: ${error.request_id})`
                : "Không thể tải dữ liệu ngân sách."}
            </p>
            <Button variant="outline" size="sm" onClick={() => void refetch()}>
              Thử lại (chỉ đọc)
            </Button>
          </div>
        ) : data?.is_empty_ledger ? (
          <div className="rounded-lg border border-amber-600/30 bg-amber-500/10 p-3 space-y-1.5">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-status-warn">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />
              <span>Chưa có dữ liệu giao dịch tháng này</span>
            </div>
            <p className="text-xs text-secondary">
              Hệ thống không tự suy đoán số dư khả dụng khi sổ chi tiêu trống.
              Mọi đề xuất thanh toán sẽ yêu cầu xác minh dữ liệu nguồn trước.
            </p>
          </div>
        ) : data ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded-lg border border-subtle bg-elevated/60 p-2.5">
                <div className="text-secondary">Ngân sách tháng</div>
                <div className="mt-0.5 text-sm font-bold text-primary">
                  {formatVnd(data.budget_vnd)}
                </div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/60 p-2.5">
                <div className="text-secondary">Khả dụng thực tế</div>
                <div className="mt-0.5 text-sm font-bold text-trust">
                  {formatVnd(data.available_vnd)}
                </div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/60 p-2.5">
                <div className="text-secondary">Đã chi</div>
                <div className="mt-0.5 font-semibold text-primary">
                  {formatVnd(data.spent_vnd)}
                </div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/60 p-2.5">
                <div className="text-secondary">Đang tạm giữ</div>
                <div className="mt-0.5 font-semibold text-status-warn">
                  {formatVnd(data.reserved_vnd)}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-subtle px-3 py-2 text-xs">
              <span className="text-secondary">Hạn mức tối đa / giao dịch</span>
              <Badge variant="trust">{formatVnd(data.per_tx_cap_vnd)}</Badge>
            </div>

            {data.affordability_verdict ? (
              <div className="flex items-center justify-between text-xs">
                <span className="text-secondary">Đánh giá khả năng chi trả</span>
                <Badge
                  variant={
                    data.affordability_verdict === "AFFORDABLE" ? "pass" : "danger"
                  }
                >
                  {data.affordability_verdict}
                </Badge>
              </div>
            ) : null}

            {Object.keys(data.category_totals_vnd).length > 0 ? (
              <div className="space-y-1.5 border-t border-subtle pt-2">
                <div className="text-xs font-medium text-secondary">
                  Phân bổ theo danh mục
                </div>
                <ul className="space-y-1 text-xs">
                  {Object.entries(data.category_totals_vnd).map(([cat, amount]) => (
                    <li key={cat} className="flex justify-between">
                      <span className="text-secondary">{cat}</span>
                      <span className="font-medium text-primary">
                        {formatVnd(amount)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <p className="text-[11px] text-secondary">
              Cập nhật lúc: {formatDateTimeVN(data.as_of)}
            </p>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
