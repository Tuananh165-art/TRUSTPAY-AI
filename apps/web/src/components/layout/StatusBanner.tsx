"use client";

import React, { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, ShieldCheck, WifiOff } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { getReadyz } from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { Badge } from "@/components/ui/badge";

export function StatusBanner({ degradedOverride = false }: { degradedOverride?: boolean }) {
  const { user } = useAuth();
  const [showTech, setShowTech] = useState(false);

  const { data: readiness, isError } = useQuery({
    queryKey: ["system", "readyz"],
    queryFn: ({ signal }) => getReadyz(signal),
    retry: 1,
    refetchInterval: 30_000,
  });

  const paymentMode = readiness?.payment_mode;
  const aiMode = readiness?.ai_provider_mode;
  const isDegraded = Boolean(degradedOverride || readiness?.degraded || isError);

  const dotColor = isError
    ? "bg-status-danger"
    : isDegraded
      ? "bg-status-warn"
      : "bg-status-pass";

  const statusText = isError
    ? "API OFFLINE"
    : !readiness
      ? "Đang kết nối..."
      : isDegraded
        ? "Chế độ dự phòng"
        : "Hệ thống sẵn sàng";

  return (
    <div
      role="region"
      aria-label="Trạng thái môi trường và chế độ an toàn"
      className="border-b border-subtle bg-surface/90 backdrop-blur-sm px-4 py-1.5 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {isError ? (
            <Badge variant="danger" className="py-0.5">
              <WifiOff className="h-3 w-3" aria-hidden="true" />
              <span>API OFFLINE</span>
            </Badge>
          ) : (
            <span className="inline-flex items-center gap-1.5 font-medium text-primary">
              <span className={`h-2 w-2 rounded-full ${dotColor}`} aria-hidden="true" />
              <span>{statusText}</span>
            </span>
          )}

          {paymentMode ? (
            <Badge variant={paymentMode === "mock" ? "neutral" : "trust"} className="py-0.5">
              <ShieldCheck className="h-3 w-3 text-trust" aria-hidden="true" />
              <span>
                {paymentMode === "mock" ? "Chế độ Sandbox (Mock)" : "SePay Sandbox"}
              </span>
            </Badge>
          ) : null}
        </div>

        <div className="flex items-center gap-2">
          {user ? (
            <span className="rounded bg-elevated px-1.5 py-0.5 text-[11px] font-mono text-secondary">
              {user.tenant_id}
            </span>
          ) : null}
          <button
            type="button"
            onClick={() => setShowTech((prev) => !prev)}
            aria-expanded={showTech}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-secondary hover:bg-elevated hover:text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
          >
            <span>Thông số kỹ thuật</span>
            {showTech ? (
              <ChevronUp className="h-3 w-3" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3 w-3" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {showTech ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-2 border-t border-subtle/70 pt-1.5 text-[11px]">
          {paymentMode ? (
            <Badge variant="warn">
              {paymentMode === "mock" ? "DEMO · MOCK MODE" : "SANDBOX MODE"}
            </Badge>
          ) : null}
          {aiMode ? (
            <Badge variant={aiMode === "mock" ? "neutral" : "trust"}>
              AI: {aiMode === "mock" ? "Mô phỏng nội bộ (Mock)" : "Cấu hình model thật"}
            </Badge>
          ) : null}
          {isDegraded ? (
            <Badge variant="danger">
              {isError ? (
                <WifiOff className="h-3 w-3" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              )}
              <span>DEGRADED</span>
            </Badge>
          ) : null}
          {user ? (
            <span className="text-secondary">
              Tenant: <strong className="text-primary">{user.tenant_id}</strong> · Vai trò:{" "}
              <strong className="text-primary">{user.role}</strong>
            </span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
