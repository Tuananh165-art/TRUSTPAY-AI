"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  HelpCircle,
  Loader2,
  XCircle,
} from "lucide-react";
import type { AgentId, AgentResult, SseEvent } from "@trustpay/contracts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const AGENT_LABELS: Record<AgentId, string> = {
  orchestrator: "Điều phối viên (Orchestrator)",
  shopping: "Trợ lý Mua sắm (Shopping)",
  finance: "Trợ lý Tài chính (Finance)",
  sales: "Trợ lý Bán hàng (Sales A2A)",
  personal: "Trợ lý Cá nhân (Personal)",
  payment: "Trợ lý Thanh toán (Payment)",
  evaluator: "Kiểm định chất lượng (Evaluator)",
};

export interface AgentTimelineProps {
  events: SseEvent[];
  agentResults: AgentResult[];
  isRunning: boolean;
}

export function AgentTimeline({
  events,
  agentResults,
  isRunning,
}: AgentTimelineProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  // Auto-expand when a new run begins, allow user to collapse anytime
  useEffect(() => {
    if (isRunning) {
      setIsExpanded(true);
    }
  }, [isRunning]);

  const activeAgents = new Map<
    string,
    {
      agentId: AgentId;
      state: "running" | "completed" | "clarify_required" | "degraded" | "failed" | "abstained";
      summary?: string;
      latencyMs?: number;
      toolCalls?: number;
    }
  >();

  for (const ev of events) {
    if (!ev.agent_id) continue;
    if (ev.event_type === "agent.started") {
      activeAgents.set(ev.agent_id, {
        agentId: ev.agent_id,
        state: "running",
      });
    } else if (ev.event_type === "agent.completed") {
      const payloadSummary =
        typeof ev.payload.summary === "string" ? ev.payload.summary : undefined;
      activeAgents.set(ev.agent_id, {
        agentId: ev.agent_id,
        state: "completed",
        summary: payloadSummary,
      });
    } else if (ev.event_type === "clarification.required") {
      activeAgents.set(ev.agent_id, {
        agentId: ev.agent_id,
        state: "clarify_required",
      });
    }
  }

  for (const res of agentResults) {
    activeAgents.set(res.agent_id, {
      agentId: res.agent_id,
      state: res.status,
      summary: res.summary,
      latencyMs: res.metrics.latency_ms,
      toolCalls: res.metrics.tool_calls,
    });
  }

  const rows = Array.from(activeAgents.values());

  if (rows.length === 0 && !isRunning) {
    return null;
  }

  const completedCount = rows.filter((r) => r.state === "completed").length;

  return (
    <Card className="border-subtle/80 bg-surface/90 shadow-sm overflow-hidden transition-all">
      <CardHeader
        onClick={() => setIsExpanded((prev) => !prev)}
        className="py-2.5 px-3 md:px-4 cursor-pointer hover:bg-elevated/40 select-none transition-colors"
      >
        <CardTitle className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-trust/15 text-trust shrink-0">
              <Bot className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="font-medium text-primary truncate">
              Tiến trình 5 Trợ lý & Kiểm định (SSE)
            </span>
            {rows.length > 0 && (
              <span className="text-[11px] text-secondary hidden sm:inline">
                ({completedCount}/{rows.length} hoàn thành)
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {isRunning ? (
              <Badge variant="warn" className="animate-pulse text-[11px]">
                <Loader2 className="h-3 w-3 animate-spin mr-1" aria-hidden="true" />
                Đang xử lý...
              </Badge>
            ) : (
              <Badge variant="pass" className="text-[11px]">
                Hoàn tất
              </Badge>
            )}
            <button
              type="button"
              aria-label={isExpanded ? "Thu gọn tiến trình" : "Mở rộng tiến trình"}
              className="p-1 text-secondary hover:text-primary transition-transform"
            >
              {isExpanded ? (
                <ChevronUp className="h-4 w-4" aria-hidden="true" />
              ) : (
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </CardTitle>
      </CardHeader>

      {isExpanded && (
        <CardContent className="pt-2 pb-3 px-3 md:px-4 border-t border-subtle/40">
          <div aria-live="polite" className="space-y-2">
            {rows.length === 0 ? (
              <div className="flex items-center gap-2 text-xs text-secondary py-1">
                <Clock className="h-3.5 w-3.5 animate-pulse text-trust" aria-hidden="true" />
                <span>Đang kết nối đồ thị điều phối đa tác tử (LangGraph)...</span>
              </div>
            ) : (
              <ul className="space-y-1.5">
                {rows.map((row) => {
                  const label = AGENT_LABELS[row.agentId] || row.agentId;
                  return (
                    <li
                      key={row.agentId}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-subtle/60 bg-elevated/40 px-2.5 py-1.5 text-xs transition-colors"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {row.state === "running" ? (
                          <Loader2
                            className="h-3.5 w-3.5 animate-spin text-status-warn shrink-0"
                            aria-hidden="true"
                          />
                        ) : row.state === "completed" ? (
                          <CheckCircle2
                            className="h-3.5 w-3.5 text-status-pass shrink-0"
                            aria-hidden="true"
                          />
                        ) : row.state === "clarify_required" ? (
                          <HelpCircle
                            className="h-3.5 w-3.5 text-status-warn shrink-0"
                            aria-hidden="true"
                          />
                        ) : row.state === "degraded" || row.state === "abstained" ? (
                          <AlertTriangle
                            className="h-3.5 w-3.5 text-status-warn shrink-0"
                            aria-hidden="true"
                          />
                        ) : (
                          <XCircle
                            className="h-3.5 w-3.5 text-status-danger shrink-0"
                            aria-hidden="true"
                          />
                        )}
                        <span className="font-medium text-primary truncate">
                          {label}
                        </span>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {row.latencyMs !== undefined ? (
                          <span className="text-[10px] text-secondary font-mono">
                            {row.latencyMs}ms · {row.toolCalls ?? 0} tool
                          </span>
                        ) : null}
                        <Badge
                          variant={
                            row.state === "completed"
                              ? "pass"
                              : row.state === "failed"
                                ? "danger"
                                : "warn"
                          }
                          className="text-[10px] px-1.5 py-0"
                        >
                          {row.state === "running"
                            ? "Đang chạy"
                            : row.state === "completed"
                              ? "Xong"
                              : row.state === "clarify_required"
                                ? "Cần làm rõ"
                                : row.state === "degraded"
                                  ? "Giảm cấp"
                                  : row.state === "abstained"
                                    ? "Từ chối suy đoán"
                                    : "Lỗi"}
                        </Badge>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </CardContent>
      )}
    </Card>
  );
}
