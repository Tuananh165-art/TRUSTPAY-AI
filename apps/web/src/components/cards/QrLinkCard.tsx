"use client";

import React, { useState } from "react";
import { ExternalLink, Copy, Check, Globe, Link2, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

export interface QrLinkCardProps {
  url: string;
  title?: string;
  onDismiss?: () => void;
}

export function QrLinkCard({ url, title = "Kết quả quét liên kết QR", onDismiss }: QrLinkCardProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore
    }
  };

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
        <div className="flex items-center justify-end gap-2 pt-1">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleCopy}
            className="flex items-center gap-1.5"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span className="text-emerald-400 font-medium">Đã sao chép</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                <span>Sao chép liên kết</span>
              </>
            )}
          </Button>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 transition-colors"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            <span>Mở liên kết</span>
          </a>
        </div>
      </CardContent>
    </Card>
  );
}
