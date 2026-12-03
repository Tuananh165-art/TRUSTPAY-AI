import React from "react";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AssistantMessage } from "@/components/chat/AssistantMessage";
import { AgentTimeline } from "@/components/chat/AgentTimeline";
import type { SseEvent } from "@trustpay/contracts";

describe("chat message and run evidence", () => {
  it("renders a heading, bold text and table while keeping HTML and links inert", () => {
    const content = [
      "**Báo giá**",
      "| SKU | Tổng |",
      "|---|---|",
      "| KB-PRO-02 | **1.510.000 VND** |",
      "<img src=x onerror=alert(1)>",
      "[mở](javascript:alert(1))",
    ].join("\n");
    const { container } = render(<AssistantMessage content={content} />);
    expect(screen.getByRole("heading", { name: "Báo giá" })).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("1.510.000 VND").tagName).toBe("STRONG");
    expect(table.textContent).not.toContain("|---|");
    expect(container.querySelector("img, a")).toBeNull();
  });

  it("shows an SSE evaluator abstention separately from the orchestration result", () => {
    const event = (event_type: SseEvent["event_type"], agent_id: SseEvent["agent_id"], payload: SseEvent["payload"], step_id?: string): SseEvent => ({
      event_type, agent_id, payload, step_id,
      event_id: event_type, run_id: "run-demo", cursor: 1,
      timestamp: "2026-12-03T00:00:00Z",
    });
    render(<AgentTimeline isRunning={false} agentResults={[]} events={[
      event("agent.completed", "orchestrator", { status: "abstained" }, "step_2_rag_faq"),
      event("evaluation.completed", "evaluator", { verdict: "abstain", deterministic_passed: true, repair_attempts_used: 1 }),
      event("run.completed", "orchestrator", {}),
    ]} />);
    fireEvent.click(screen.getByRole("button", { name: "Mở rộng tiến trình" }));
    expect(within(screen.getByText(/Điều phối viên/).closest("li")!).getByText("Xong")).toBeInTheDocument();
    expect(within(screen.getByText(/Tra cứu tài liệu/).closest("li")!).getByText("Thiếu bằng chứng")).toBeInTheDocument();
    expect(within(screen.getByText(/Kiểm định chất lượng/).closest("li")!).getByText("Thiếu bằng chứng")).toBeInTheDocument();
  });
});
