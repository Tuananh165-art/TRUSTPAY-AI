"use client";

import React, { useState } from "react";
import { AlertTriangle, BookOpen, ChevronDown, ChevronUp } from "lucide-react";
import type { EvidenceRef } from "@trustpay/contracts";
import { formatDateTimeVN, TRUST_CLASS_LABELS } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function CitationList({
  citations,
  defaultOpen = false,
}: {
  citations: EvidenceRef[];
  defaultOpen?: boolean;
}) {
  const [isCardExpanded, setIsCardExpanded] = useState(defaultOpen);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (citations.length === 0) return null;

  return (
    <Card className="border-subtle/80 bg-surface/95 shadow-sm overflow-hidden transition-all">
      <CardHeader
        onClick={() => setIsCardExpanded((prev) => !prev)}
        className="py-2.5 px-3 md:px-4 cursor-pointer hover:bg-elevated/40 select-none transition-colors"
      >
        <CardTitle className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-trust/15 text-trust shrink-0">
              <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="font-medium text-primary truncate">
              Nguồn trích dẫn &amp; Chứng cứ ({citations.length})
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Badge variant="neutral" className="text-[11px]">
              {citations.length} nguồn tham khảo
            </Badge>
            <button
              type="button"
              aria-label={isCardExpanded ? "Thu gọn nguồn trích dẫn" : "Mở rộng nguồn trích dẫn"}
              className="p-1 text-secondary hover:text-primary transition-transform"
            >
              {isCardExpanded ? (
                <ChevronUp className="h-4 w-4" aria-hidden="true" />
              ) : (
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </CardTitle>
      </CardHeader>

      {isCardExpanded && (
        <CardContent className="space-y-2 pt-2 pb-3 px-3 md:px-4 border-t border-subtle/40">
          {citations.map((ev) => {
            const trustMeta = TRUST_CLASS_LABELS[ev.trust_class];
            const isOpen = expandedId === ev.id;
            let safeSourceUrl: string | null = null;
            try {
              const parsedUrl = new URL(ev.source_uri);
              if (parsedUrl.protocol === "https:") safeSourceUrl = parsedUrl.href;
            } catch {
              // Non-URL evidence identifiers remain plain text.
            }
            return (
              <div
                key={ev.id}
                className="rounded-xl border border-subtle/70 bg-elevated/40 p-3 text-xs space-y-1.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-primary">
                      {ev.title || ev.id}
                    </span>
                    <Badge variant={trustMeta.tone}>{trustMeta.label}</Badge>
                    {ev.stale ? (
                      <Badge variant="danger">
                        <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                        Tài liệu cũ (Stale)
                      </Badge>
                    ) : null}
                  </div>
                  {ev.snippet ? (
                    <button
                      type="button"
                      onClick={() => setExpandedId(isOpen ? null : ev.id)}
                      aria-expanded={isOpen}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-trust hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus rounded"
                    >
                      <span>{isOpen ? "Thu gọn" : "Xem đoạn trích"}</span>
                      {isOpen ? (
                        <ChevronUp className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <ChevronDown className="h-3 w-3" aria-hidden="true" />
                      )}
                    </button>
                  ) : null}
                </div>

                <div className="text-[11px] text-secondary break-all">
                  <span>
                    Nguồn:{" "}
                    {safeSourceUrl ? (
                      <a
                        href={safeSourceUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-trust underline"
                      >
                        {ev.source_uri}
                      </a>
                    ) : (
                      ev.source_uri
                    )}
                  </span>
                  <span> · Phiên bản: {ev.document_version}</span>
                  <span> · Truy xuất: {formatDateTimeVN(ev.retrieved_at)}</span>
                </div>

                {isOpen && ev.snippet ? (
                  <blockquote className="rounded-lg border border-subtle/60 bg-surface p-2.5 text-xs text-primary whitespace-pre-wrap">
                    {ev.snippet}
                  </blockquote>
                ) : null}
              </div>
            );
          })}
        </CardContent>
      )}
    </Card>
  );
}
