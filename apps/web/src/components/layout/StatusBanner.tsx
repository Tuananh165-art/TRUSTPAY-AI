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

  const paymentMode =
    readiness?.payment_mode ||
    (process.env.NEXT_PUBLIC_PAYMENT_MODE as "mock" | "sepay_sandbox" | undefined) ||
    "mock";
  const aiMode =
    readiness?.ai_provider_mode ||
    (process.env.NEXT_PUBLIC_AI_PROVIDER_MODE as "mock" | "live" | undefined) ||
    "mock";
  const isDegraded = Boolean(degradedOverride || readiness?.degraded || isError);

  return (
    <div
      role="region"
      aria-label="Trạng thái môi trường và chế độ an toàn"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-subtle bg-elevated/80 px-4 py-2 text-xs"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warn">
          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
          {paymentMode === "mock" ? "DEMO · MOCK MODE" : "SANDBOX MODE"}
        </Badge>
        <Badge variant={aiMode === "mock" ? "neutral" : "trust"}>
          AI: {aiMode === "mock" ? "Mô phỏng nội bộ (Mock)" : "Live Model"}
        </Badge>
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
        {user ? (
          <span className="text-secondary">
            Tenant: <strong className="text-primary">{user.tenant_id}</strong> · Vai
            trò: <strong className="text-primary">{user.role}</strong>
          </span>
        ) : null}
      </div>
      <p className="text-secondary">
        Môi trường trình diễn độc lập — không liên kết MoMo chính thức và không
        chuyển tiền thật.
      </p>
    </div>
  );
}
