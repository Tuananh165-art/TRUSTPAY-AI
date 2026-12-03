"use client";

import React from "react";
import { Globe, Link2, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export interface QrLinkCardProps {
  url: string;
  title?: string;
  onDismiss?: () => void;
}

export function QrLinkCard({ url, title = "Kết quả quét liên kết QR", onDismiss }: QrLinkCardProps) {
  return (
    <Card className="border-sky-500/40 bg-sky-950/10">
      <CardHeader className="flex-row items-center justify-between py-3">
        <CardTitle className="flex items-center gap-2 text-sm text-sky-400">
          <Globe className="h-4 w-4" aria-hidden="true" />
          <span>{title}</span>
        </CardTitle>
        <div className="flex items-center gap-2">
          <Badge variant="neutral">URL / Web Link</Badge>
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="text-secondary hover:text-primary p-1"
              aria-label="Đóng thẻ liên kết"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <div className="flex items-center gap-2 rounded-lg border border-subtle bg-elevated/70 p-2.5">
          <Link2 className="h-4 w-4 text-sky-400 shrink-0" />
          <span className="font-mono text-primary break-all select-all flex-1">
            {url}
          </span>
        </div>
        <p className="text-secondary">Liên kết QR chỉ được hiển thị để xem xét; không tự mở hoặc dùng làm thanh toán.</p>
      </CardContent>
    </Card>
  );
}
