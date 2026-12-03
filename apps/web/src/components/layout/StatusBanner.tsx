"use client";

import React from "react";
import { AlertTriangle, ShieldCheck, WifiOff } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { getReadyz } from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { Badge } from "@/components/ui/badge";

export function StatusBanner({ degradedOverride = false }: { degradedOverride?: boolean }) {
  const { user } = useAuth();
  const { data: readiness, isError } = useQuery({
    queryKey: ["system", "readyz"],
    queryFn: ({ signal }) => getReadyz(signal),
    retry: 1,
    refetchInterval: 30_000,
  });

  const paymentMode = readiness?.payment_mode;
  const aiMode = readiness?.ai_provider_mode;
  const isDegraded = Boolean(degradedOverride || readiness?.degraded || isError);

  return (
    <div
      role="region"
      aria-label="Trạng thái môi trường và chế độ an toàn"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-subtle bg-elevated/80 px-4 py-2 text-xs"
    >
      <div className="flex flex-wrap items-center gap-2">
        {paymentMode ? (
          <Badge variant="warn">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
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
              <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            DEGRADED
          </Badge>
        ) : null}
        {isError || !readiness ? (
          <Badge variant={isError ? "danger" : "neutral"}>
            {isError ? <WifiOff className="h-3.5 w-3.5" aria-hidden="true" /> : null}
            {isError ? "API OFFLINE" : "Đang kiểm tra trạng thái"}
          </Badge>
        ) : null}
        {user ? (
          <span className="text-secondary">
            Tenant: <strong className="text-primary">{user.tenant_id}</strong> · Vai
            trò: <strong className="text-primary">{user.role}</strong>
          </span>
        ) : null}
      </div>
    </div>
  );
}
