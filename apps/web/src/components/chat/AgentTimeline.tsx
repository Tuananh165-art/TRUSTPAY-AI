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
import type { ChatRunEvaluation, ChatRunState } from "@/lib/api-client";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

type TimelineId = AgentId | "retrieval";
const AGENT_LABELS: Record<TimelineId, string> = {
  orchestrator: "Điều phối viên",
  shopping: "Trợ lý Mua sắm",
  finance: "Trợ lý Tài chính",
  sales: "Trợ lý Bán hàng",
  personal: "Trợ lý Cá nhân",
  payment: "Trợ lý Thanh toán",
  evaluator: "Kiểm định chất lượng",
  retrieval: "Tra cứu tài liệu",
};

function timelineId(agentId: AgentId, stepId?: string | null): TimelineId {
  return agentId === "orchestrator" && stepId?.endsWith("_rag_faq") ? "retrieval" : agentId;
}

export interface AgentTimelineProps {
  events: SseEvent[];
  agentResults: AgentResult[];
  isRunning: boolean;
  runStatus?: ChatRunState["status"];
  evaluation?: ChatRunEvaluation | null;
}

export function AgentTimeline({
  events,
  agentResults,
  isRunning,
  runStatus,
  evaluation,
}: AgentTimelineProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  // Auto-expand while streaming, auto-collapse into compact status bar on completion
  useEffect(() => {
    if (isRunning) {
      setIsExpanded(true);
    } else if (runStatus === "completed" || runStatus === "failed") {
      setIsExpanded(false);
    }
  }, [isRunning, runStatus]);

  const activeAgents = new Map<
    TimelineId,
    {
      agentId: TimelineId;
      state: "running" | "completed" | "clarify_required" | "degraded" | "failed" | "abstained";
      summary?: string;
      latencyMs?: number;
      toolCalls?: number;
    }
  >();

  let evaluationResult: Pick<ChatRunEvaluation, "verdict" | "deterministic_passed" | "repair_attempts_used"> | null = evaluation ?? null;
  for (const ev of events) {
    if (!ev.agent_id) continue;
    const agentId = timelineId(ev.agent_id, ev.step_id);
    if (ev.event_type === "run.started" || ev.event_type === "agent.started") {
      activeAgents.set(agentId, {
        agentId,
        state: "running",
      });
    } else if (ev.event_type === "agent.completed") {
      const status = ev.payload.status;
      activeAgents.set(agentId, {
        agentId,
        state: status === "failed" || status === "degraded" || status === "abstained" || status === "clarify_required" ? status : "completed",
      });
    } else if (ev.event_type === "evaluation.completed") {
      const { verdict, deterministic_passed, repair_attempts_used } = ev.payload;
      if (verdict === "pass" || verdict === "abstain" || verdict === "repair" || verdict === "review") {
        evaluationResult = { verdict, deterministic_passed: deterministic_passed === true, repair_attempts_used: typeof repair_attempts_used === "number" ? repair_attempts_used : 0 };
      }
    } else if (ev.event_type === "run.completed" || ev.event_type === "run.failed") {
      activeAgents.set("orchestrator", { agentId: "orchestrator", state: ev.event_type === "run.completed" ? "completed" : "failed" });
    } else if (ev.event_type === "clarification.required") {
      activeAgents.set(ev.agent_id, {
        agentId: ev.agent_id,
        state: "clarify_required",
      });
    }
  }

  for (const res of agentResults) {
    const agentId = timelineId(res.agent_id, res.step_id);
    activeAgents.set(agentId, {
      agentId,
      state: res.status,
      summary: res.summary,
      latencyMs: res.metrics.latency_ms,
      toolCalls: res.metrics.tool_calls,
    });
  }

  if (runStatus === "completed" || runStatus === "failed") {
    activeAgents.set("orchestrator", { agentId: "orchestrator", state: runStatus });
  }
  if (evaluationResult) {
    activeAgents.set("evaluator", {
      agentId: "evaluator",
      state: evaluationResult.verdict === "pass" ? "completed" : evaluationResult.verdict === "abstain" ? "abstained" : "degraded",
      summary: `${evaluationResult.deterministic_passed ? "Đã qua kiểm tra bằng quy tắc" : "Kiểm tra bằng quy tắc phát hiện sai lệch"} · ${evaluationResult.repair_attempts_used} lần thử sửa`,
    });
  }

  const rows = Array.from(activeAgents.values());

  if (rows.length === 0 && !isRunning) {
    return null;
  }

  const completedCount = rows.filter((r) => r.state === "completed").length;
  const finalStatus = isRunning
    ? "Đang xử lý..."
    : rows.some((row) => row.state === "failed")
      ? "Có lỗi"
      : rows.some((row) => row.state === "clarify_required")
        ? "Cần làm rõ"
        : rows.some((row) => row.state === "degraded" || row.state === "abstained")
          ? "Hoàn tất · có giới hạn"
          : rows.some((row) => row.state === "running")
            ? "Đang xử lý..."
            : "Hoàn tất";

  return (
    <Card className="border-subtle/80 bg-surface/95 shadow-sm overflow-hidden transition-all">
      <CardHeader className="py-2.5 px-3 md:px-4">
        <CardTitle className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-trust/15 text-trust shrink-0">
              <Bot className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="font-medium text-primary truncate">
              Tiến trình 5 Trợ lý &amp; Kiểm định (SSE)
            </span>
            {rows.length > 0 && (
              <span className="text-[11px] text-secondary hidden sm:inline tabular-nums">
                ({completedCount}/{rows.length} bước)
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
              <Badge variant={finalStatus === "Hoàn tất" ? "pass" : "warn"} className="text-[11px]">
                {finalStatus}
              </Badge>
            )}
            <button
              type="button"
              onClick={() => setIsExpanded((prev) => !prev)}
              aria-expanded={isExpanded}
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
                <span>Đang kết nối các trợ lý AI...</span>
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
                          <span className="text-[10px] text-secondary tabular-nums">
                            {row.latencyMs}ms · {row.toolCalls ?? 0} công cụ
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
                                    ? "Thiếu bằng chứng"
                                    : "Lỗi"}
                        </Badge>
                      </div>
                      {row.agentId === "evaluator" && row.summary ? (
                        <p className="basis-full pl-6 text-secondary">{row.summary}</p>
                      ) : null}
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
