"use client";

import React from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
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

  return (
    <Card>
      <CardHeader className="py-2.5">
        <CardTitle className="flex items-center justify-between text-xs">
          <span className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-trust" aria-hidden="true" />
            Tiến trình 5 Trợ lý & Kiểm định (SSE)
          </span>
          {isRunning ? (
            <Badge variant="warn">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
              Đang tổng hợp dữ liệu...
            </Badge>
          ) : (
            <Badge variant="pass">Hoàn tất lượt chạy</Badge>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent className="pt-3 pb-3">
        <div aria-live="polite" className="space-y-2">
          {rows.length === 0 ? (
            <div className="flex items-center gap-2 text-xs text-secondary">
              <Clock className="h-3.5 w-3.5 animate-pulse" aria-hidden="true" />
              <span>Đang khởi tạo đồ thị điều phối đa tác tử...</span>
            </div>
          ) : (
            <ul className="space-y-1.5">
              {rows.map((row) => {
                const label = AGENT_LABELS[row.agentId] || row.agentId;
                return (
                  <li
                    key={row.agentId}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-subtle bg-elevated/50 px-3 py-2 text-xs"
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

                    <div className="flex items-center gap-2">
                      {row.latencyMs !== undefined ? (
                        <span className="text-[11px] text-secondary">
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
    </Card>
  );
}
