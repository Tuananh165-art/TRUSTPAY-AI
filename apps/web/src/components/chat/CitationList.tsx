"use client";

import React, { useState } from "react";
import { AlertTriangle, BookOpen, ChevronDown, ChevronUp } from "lucide-react";
import type { EvidenceRef } from "@trustpay/contracts";
import { formatDateTimeVN, TRUST_CLASS_LABELS } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function CitationList({ citations }: { citations: EvidenceRef[] }) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (citations.length === 0) return null;

  return (
    <Card>
      <CardHeader className="py-2.5">
        <CardTitle className="flex items-center gap-2 text-xs">
          <BookOpen className="h-4 w-4 text-trust" aria-hidden="true" />
          Nguồn trích dẫn & Chứng cứ ({citations.length})
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 pt-3 pb-3">
        {citations.map((ev) => {
          const trustMeta = TRUST_CLASS_LABELS[ev.trust_class];
          const isOpen = expandedId === ev.id;
          return (
            <div
              key={ev.id}
              className="rounded-lg border border-subtle bg-elevated/50 p-2.5 text-xs space-y-1.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono font-semibold text-primary">
                    [{ev.id}]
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
                <span>Nguồn: {ev.source_uri}</span>
                <span> · Phiên bản: {ev.document_version}</span>
                <span> · Truy xuất: {formatDateTimeVN(ev.retrieved_at)}</span>
              </div>

              {isOpen && ev.snippet ? (
                <blockquote className="rounded-md border border-subtle bg-surface p-2 text-xs text-primary whitespace-pre-wrap">
                  {ev.snippet}
                </blockquote>
              ) : null}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
