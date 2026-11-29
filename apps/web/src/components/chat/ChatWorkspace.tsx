"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  Camera,
  HelpCircle,
  Mic,
  Send,
  Sparkles,
} from "lucide-react";
import type {
  EvidenceRef,
  PaymentProposal,
  QuoteSnapshot,
  SseEvent,
} from "@trustpay/contracts";
import {
  ApiClientError,
  CatalogProduct,
  ChatRunState,
  createChatRun,
  getCatalogProducts,
  submitClarification,
  subscribeRunEvents,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { AgentTimeline } from "@/components/chat/AgentTimeline";
import { CitationList } from "@/components/chat/CitationList";
import { ShoppingCards } from "@/components/cards/ShoppingCards";
import { FinancePanel } from "@/components/cards/FinancePanel";
import { PersonalPanel } from "@/components/cards/PersonalPanel";
import { SalesPanel } from "@/components/cards/SalesPanel";
import { PaymentProposalCard } from "@/components/cards/PaymentProposalCard";
import { VoiceRecorderModal } from "@/components/media/VoiceRecorderModal";
import { OcrQrUploadModal } from "@/components/media/OcrQrUploadModal";

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  degraded?: boolean;
}

const QUICK_CHIPS = [
  {
    id: "north-star",
    label: "Mua bàn phím < 1,5tr + kiểm tra ngân sách",
    prompt:
      "Tìm bàn phím cơ dưới 1,5 triệu, kiểm tra ngân sách khả dụng và lập đề xuất thanh toán.",
  },
  {
    id: "finance",
    label: "Kiểm tra ngân sách tháng",
    prompt: "Kiểm tra ngân sách chi tiêu tháng này, phần tạm giữ và hạn mức giao dịch.",
  },
  {
    id: "personal",
    label: "Nhắc lịch đơn hàng",
    prompt: "Tạo nháp nhắc lịch kiểm tra đơn hàng lúc 18:00 ngày mai.",
  },
  {
    id: "sales",
    label: "Shop TechVN · Tồn kho & khách",
    prompt: "Kiểm tra tồn kho bàn phím của Shop TechVN và soạn xem trước trả lời khách.",
  },
  {
    id: "rag",
    label: "Chính sách đổi trả & VietQR",
    prompt: "Chính sách đổi trả hiện hành và lưu ý an toàn VietQR là gì?",
  },
] as const;

export function ChatWorkspace() {
  const { token, user, isAuthenticated, registerStreamCleanup } = useAuth();
  const [threadId, setThreadId] = useState<string | null>(null);
  const [inputText, setInputText] = useState("");
  const [pendingMediaIds, setPendingMediaIds] = useState<string[]>([]);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [events, setEvents] = useState<SseEvent[]>([]);
  const [runState, setRunState] = useState<ChatRunState | null>(null);
  const [quotes, setQuotes] = useState<QuoteSnapshot[]>([]);
  const [fallbackProducts, setFallbackProducts] = useState<CatalogProduct[]>([]);
  const [proposals, setProposals] = useState<PaymentProposal[]>([]);
  const [clarifyAnswer, setClarifyAnswer] = useState("");
  const [isRunning, setIsRunning] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [ocrOpen, setOcrOpen] = useState(false);
  const [mobilePanelTab, setMobilePanelTab] = useState<
    "finance" | "personal" | "sales"
  >("finance");

  const unsubRef = useRef<(() => void) | null>(null);
  const lastQueryRef = useRef<string>("");

  // Reset workspace state cleanly when user/tenant changes
  useEffect(() => {
    unsubRef.current?.();
    unsubRef.current = null;
    lastQueryRef.current = "";
    setThreadId(null);
    setTurns([]);
    setActiveRunId(null);
    setEvents([]);
    setRunState(null);
    setQuotes([]);
    setFallbackProducts([]);
    setProposals([]);
    setPendingMediaIds([]);
    setClarifyAnswer("");
    setIsRunning(false);
    setErrorBanner(null);
  }, [user?.user_id, user?.tenant_id]);

  const startStreamForRun = (runId: string, authToken: string) => {
    unsubRef.current?.();
    const unsub = subscribeRunEvents(
      runId,
      authToken,
      (ev) => {
        setEvents((prev) => [...prev, ev]);
        if (ev.payload && Array.isArray(ev.payload.quotes)) {
          setQuotes(ev.payload.quotes as QuoteSnapshot[]);
        }
        if (ev.payload && ev.payload.proposal) {
          const prop = ev.payload.proposal as PaymentProposal;
          setProposals((prev) =>
            prev.some((p) => p.proposal_id === prop.proposal_id)
              ? prev
              : [prop, ...prev],
          );
        }
      },
      (err) => {
        setIsRunning(false);
        setErrorBanner(err.message);
      },
      {
        onSnapshotFallback: (state) => {
          setRunState(state);
          setThreadId(state.thread_id);
          if (state.proposals?.length > 0) {
            setProposals(state.proposals);
          }
          if (state.final_answer_vi) {
            setTurns((prev) => {
              const turnId = `assistant-${state.run_id}`;
              if (prev.some((t) => t.id === turnId)) return prev;
              return [
                ...prev,
                {
                  id: turnId,
                  role: "assistant",
                  content: state.final_answer_vi || "",
                  degraded: Boolean(state.degraded),
                },
              ];
            });
          }
          const ranShopping = state.agent_results.some(
            (r) => r.agent_id === "shopping",
          );
          if (ranShopping && authToken) {
            const q = lastQueryRef.current.trim() || undefined;
            void getCatalogProducts(authToken, { q, limit: 3 })
              .then((res) => {
                if (res.items.length > 0 || !q) {
                  setFallbackProducts(res.items);
                } else {
                  return getCatalogProducts(authToken, { limit: 3 }).then(
                    (all) => setFallbackProducts(all.items),
                  );
                }
              })
              .catch(() => {});
          }
        },
        onComplete: () => {
          setIsRunning(false);
        },
      },
    );

    const unregister = registerStreamCleanup(unsub);
    unsubRef.current = () => {
      unsub();
      unregister();
    };
  };

  const handleSendMessage = async (overrideMessage?: string) => {
    const message = (overrideMessage ?? inputText).trim();
    if (!message || !token || isRunning) return;

    lastQueryRef.current = message;
    setErrorBanner(null);
    setIsRunning(true);
    setEvents([]);
    setRunState(null);
    setQuotes([]);
    setFallbackProducts([]);
    setTurns((prev) => [
      ...prev,
      { id: `user-${Date.now()}`, role: "user", content: message },
    ]);
    if (!overrideMessage) {
      setInputText("");
    }

    try {
      const handle = await createChatRun(token, {
        thread_id: threadId,
        message,
        media_ids: pendingMediaIds.length > 0 ? pendingMediaIds : undefined,
      });
      setPendingMediaIds([]);
      setActiveRunId(handle.run_id);
      setThreadId(handle.thread_id);
      startStreamForRun(handle.run_id, token);
    } catch (err) {
      setIsRunning(false);
      if (err instanceof ApiClientError) {
        setErrorBanner(
          `${err.message} (Mã: ${err.code}, Req: ${err.request_id})`,
        );
      } else {
        setErrorBanner("Không thể gửi yêu cầu tới trợ lý AI.");
      }
    }
  };

  const handleSubmitClarification = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !activeRunId || !clarifyAnswer.trim()) return;
    setErrorBanner(null);
    setIsRunning(true);
    const answerText = clarifyAnswer.trim();
    setClarifyAnswer("");
    setTurns((prev) => [
      ...prev,
      { id: `clarify-${Date.now()}`, role: "user", content: answerText },
    ]);
    try {
      await submitClarification(token, activeRunId, {
        answers: { response: answerText },
      });
      startStreamForRun(activeRunId, token);
    } catch (err) {
      setIsRunning(false);
      if (err instanceof ApiClientError) {
        setErrorBanner(
          `${err.message} (Mã: ${err.code}, Req: ${err.request_id})`,
        );
      } else {
        setErrorBanner("Không thể gửi thông tin bổ sung.");
      }
    }
  };

  const citations = useMemo<EvidenceRef[]>(() => {
    if (runState?.citations?.length) return runState.citations;
    const fromAgents = runState?.agent_results.flatMap((r) => r.evidence) || [];
    const unique = new Map<string, EvidenceRef>();
    for (const ev of fromAgents) unique.set(ev.id, ev);
    return Array.from(unique.values());
  }, [runState]);

  const clarificationPrompt = useMemo(() => {
    if (runState?.status === "waiting_clarification") {
      return (
        runState.clarification_prompt ||
        "Vui lòng bổ sung thông tin còn thiếu để tiếp tục."
      );
    }
    const clarifyEv = events.find(
      (ev) => ev.event_type === "clarification.required",
    );
    if (clarifyEv && typeof clarifyEv.payload.prompt === "string") {
      return clarifyEv.payload.prompt;
    }
    return null;
  }, [runState, events]);

  if (!isAuthenticated || !user) {
    return (
      <div className="mx-auto max-w-2xl p-6">
        <Card>
          <CardHeader>
            <CardTitle>Chào mừng đến với TRUSTPAY AI Workspace</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm text-secondary">
            <p>
              Vui lòng đăng nhập bằng một trong các tài khoản demo (Cá nhân
              Tenant A, Sổ trống, Chủ shop TechVN, Kiểm duyệt viên, hoặc Tenant
              B) để bắt đầu.
            </p>
            <Link
              href="/login"
              className="inline-flex items-center justify-center rounded-lg bg-trust px-4 py-2 text-sm font-medium text-trust-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
            >
              Đi tới trang Đăng nhập Demo
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1440px] p-3 md:p-5 grid gap-4 lg:grid-cols-12">
      {/* Main Chat + Cards Column */}
      <section
        aria-label="Không gian trò chuyện đa trợ lý"
        className="lg:col-span-8 flex flex-col gap-4 min-w-0"
      >
        <Card>
          <CardHeader className="py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4 text-trust" aria-hidden="true" />
                <span>Trợ lý Tài chính & Mua sắm Hợp nhất</span>
              </CardTitle>
              <Badge variant="trust">{user.label}</Badge>
            </div>
            <div className="flex flex-wrap gap-1.5 pt-2">
              {QUICK_CHIPS.map((chip) => (
                <button
                  key={chip.id}
                  type="button"
                  disabled={isRunning}
                  onClick={() => void handleSendMessage(chip.prompt)}
                  className="rounded-full border border-subtle bg-elevated px-3 py-1 text-xs text-primary hover:border-trust hover:text-trust transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus disabled:opacity-50"
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </CardHeader>

          <CardContent className="space-y-4">
            {errorBanner ? (
              <div
                role="alert"
                className="flex items-start justify-between gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
              >
                <div className="flex items-start gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{errorBanner}</span>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setErrorBanner(null)}
                >
                  Đóng
                </Button>
              </div>
            ) : null}

            {/* Conversation Turns */}
            <div className="space-y-3 max-h-[380px] overflow-y-auto pr-1">
              {turns.length === 0 ? (
                <div className="rounded-xl border border-dashed border-subtle bg-elevated/40 p-5 text-center text-xs text-secondary space-y-1">
                  <p className="font-medium text-primary">
                    Nhập yêu cầu bằng tiếng Việt, chọn gợi ý nhanh hoặc tải lên
                    giọng nói / hóa đơn VietQR.
                  </p>
                  <p>
                    AI chỉ tổng hợp chứng cứ và lập đề xuất — mọi xác nhận thanh
                    toán phải qua Guardian Trusted UI.
                  </p>
                </div>
              ) : (
                turns.map((turn) => (
                  <div
                    key={turn.id}
                    className={[
                      "rounded-xl px-4 py-3 text-sm leading-relaxed",
                      turn.role === "user"
                        ? "ml-auto max-w-[85%] bg-trust text-trust-fg"
                        : "mr-auto max-w-[95%] border border-subtle bg-elevated/70 text-primary",
                    ].join(" ")}
                  >
                    {turn.degraded ? (
                      <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-status-warn">
                        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          Chế độ giảm cấp (DEGRADED) — chỉ hiển thị dữ liệu xác
                          định.
                        </span>
                      </div>
                    ) : null}
                    <div className="whitespace-pre-wrap">{turn.content}</div>
                  </div>
                ))
              )}
            </div>

            {/* Inline Clarification Prompt */}
            {clarificationPrompt ? (
              <form
                onSubmit={handleSubmitClarification}
                className="rounded-xl border border-amber-600/35 bg-amber-500/10 p-3.5 space-y-2.5"
              >
                <div className="flex items-center gap-2 text-xs font-semibold text-status-warn">
                  <HelpCircle className="h-4 w-4" aria-hidden="true" />
                  <span>Cần bạn bổ sung thông tin để tiếp tục</span>
                </div>
                <p className="text-xs text-primary">{clarificationPrompt}</p>
                <div className="flex gap-2">
                  <Input
                    aria-label="Nhập thông tin bổ sung"
                    placeholder="Ví dụ: ngày mai 18:00 hoặc chọn gói dưới 1,5 triệu..."
                    value={clarifyAnswer}
                    onChange={(e) => setClarifyAnswer(e.target.value)}
                  />
                  <Button
                    type="submit"
                    size="md"
                    disabled={!clarifyAnswer.trim() || isRunning}
                    loading={isRunning}
                  >
                    Gửi bổ sung
                  </Button>
                </div>
              </form>
            ) : null}

            {/* Composer */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void handleSendMessage();
              }}
              className="space-y-2 border-t border-subtle pt-3"
            >
              {pendingMediaIds.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <Badge variant="warn">
                    Đã đính kèm {pendingMediaIds.length} tệp media (chờ bạn xác
                    nhận gửi)
                  </Badge>
                </div>
              ) : null}
              <div className="flex flex-col sm:flex-row gap-2">
                <Textarea
                  aria-label="Nhập tin nhắn tiếng Việt"
                  placeholder="Ví dụ: Tìm bàn phím cơ dưới 1,5 triệu và kiểm tra ngân sách..."
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void handleSendMessage();
                    }
                  }}
                  className="min-h-[56px] flex-1 resize-none"
                />
                <div className="flex sm:flex-col gap-2 justify-end">
                  <div className="flex gap-1.5">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setVoiceOpen(true)}
                      aria-label="Ghi âm hoặc tải tệp thoại (STT)"
                    >
                      <Mic className="h-4 w-4" aria-hidden="true" />
                      <span>Thoại</span>
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setOcrOpen(true)}
                      aria-label="Tải ảnh hóa đơn hoặc mã VietQR"
                    >
                      <Camera className="h-4 w-4" aria-hidden="true" />
                      <span>Hóa đơn/QR</span>
                    </Button>
                  </div>
                  <Button
                    type="submit"
                    variant="primary"
                    size="md"
                    disabled={!inputText.trim() || isRunning}
                    loading={isRunning}
                  >
                    <Send className="h-4 w-4" aria-hidden="true" />
                    <span>Gửi</span>
                  </Button>
                </div>
              </div>
            </form>
          </CardContent>
        </Card>

        {/* Live 5-Agent SSE Timeline */}
        <AgentTimeline
          events={events}
          agentResults={runState?.agent_results || []}
          isRunning={isRunning}
        />

        {/* Contextual Payment Proposals */}
        {proposals.map((prop) => (
          <PaymentProposalCard key={prop.proposal_id} proposal={prop} />
        ))}

        {/* Contextual Shopping Cards */}
        {(quotes.length > 0 || fallbackProducts.length > 0) && (
          <ShoppingCards
            quotes={quotes}
            products={fallbackProducts}
            onProposalCreated={(prop) =>
              setProposals((prev) =>
                prev.some((p) => p.proposal_id === prop.proposal_id)
                  ? prev
                  : [prop, ...prev],
              )
            }
          />
        )}

        {/* Grounded Citations */}
        <CitationList citations={citations} />
      </section>

      {/* Domain Panels Column (Desktop right column / Mobile tabbed) */}
      <aside
        aria-label="Bảng thông tin 3 miền nghiệp vụ"
        className="lg:col-span-4 space-y-4"
      >
        <div className="flex gap-1 rounded-xl border border-subtle bg-surface p-1 lg:hidden">
          {(
            [
              { id: "finance", label: "Tài chính" },
              { id: "personal", label: "Nhắc lịch" },
              { id: "sales", label: "Shop" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setMobilePanelTab(tab.id)}
              className={[
                "flex-1 rounded-lg py-1.5 text-xs font-medium transition-colors",
                mobilePanelTab === tab.id
                  ? "bg-trust text-trust-fg"
                  : "text-secondary hover:text-primary",
              ].join(" ")}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className={mobilePanelTab === "finance" ? "block" : "hidden lg:block"}>
          <FinancePanel />
        </div>
        <div className={mobilePanelTab === "personal" ? "block" : "hidden lg:block"}>
          <PersonalPanel />
        </div>
        <div className={mobilePanelTab === "sales" ? "block" : "hidden lg:block"}>
          <SalesPanel />
        </div>
      </aside>

      {/* Media Modals owned by web-media-review-lead */}
      <VoiceRecorderModal
        open={voiceOpen}
        onClose={() => setVoiceOpen(false)}
        onUseTranscript={(transcript: string, mediaId: string) => {
          setInputText((prev) =>
            prev ? `${prev}\n${transcript}` : transcript,
          );
          if (mediaId) {
            setPendingMediaIds((prev) => [...prev, mediaId]);
          }
          setVoiceOpen(false);
        }}
      />

      <OcrQrUploadModal
        open={ocrOpen}
        onClose={() => setOcrOpen(false)}
        onUseExtracted={(summary: string, data: Record<string, unknown>) => {
          setInputText((prev) => (prev ? `${prev}\n${summary}` : summary));
          const mediaId =
            typeof data.media_id === "string" ? data.media_id : undefined;
          if (mediaId) {
            setPendingMediaIds((prev) => [...prev, mediaId]);
          }
          setOcrOpen(false);
        }}
      />
    </div>
  );
}
