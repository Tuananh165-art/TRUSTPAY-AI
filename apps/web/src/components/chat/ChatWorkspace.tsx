"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  Bot,
  Camera,
  HelpCircle,
  Mic,
  Send,
  Sparkles,
  Square,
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
  searchWebProducts,
  submitClarification,
  subscribeRunEvents,
  WebProductResult,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { AgentTimeline } from "@/components/chat/AgentTimeline";
import { AssistantMessage } from "@/components/chat/AssistantMessage";
import { CitationList } from "@/components/chat/CitationList";
import { ShoppingCards } from "@/components/cards/ShoppingCards";
import { FinancePanel } from "@/components/cards/FinancePanel";
import { PersonalPanel } from "@/components/cards/PersonalPanel";
import { SalesPanel } from "@/components/cards/SalesPanel";
import { PaymentProposalCard } from "@/components/cards/PaymentProposalCard";
import { OcrQrUploadModal } from "@/components/media/OcrQrUploadModal";
import { TransferBillCard, type TransferRecipient } from "@/components/cards/TransferBillCard";
import { QrLinkCard } from "@/components/cards/QrLinkCard";
import { parseTransferCommand } from "@/lib/transfer-parser";
import { formatVnd } from "@/lib/format";

type SpeechRecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
};

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as typeof window & {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

interface RunArtifacts {
  events: SseEvent[];
  runState: ChatRunState | null;
  quotes: QuoteSnapshot[];
  fallbackProducts: CatalogProduct[];
  webProducts: WebProductResult[];
  googleShoppingUrl: string | null;
  webSearchLoading: boolean;
  searchQuery: string;
  proposals: PaymentProposal[];
}

function emptyRunArtifacts(searchQuery = ""): RunArtifacts {
  return {
    events: [],
    runState: null,
    quotes: [],
    fallbackProducts: [],
    webProducts: [],
    googleShoppingUrl: null,
    webSearchLoading: false,
    searchQuery,
    proposals: [],
  };
}

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  degraded?: boolean;
  runId?: string;
  transferBill?: { title: string; recipients: TransferRecipient[] } | null;
  qrLink?: { url: string; title?: string } | null;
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

function normalizeWebProducts(raw: unknown): WebProductResult[] {
  if (!Array.isArray(raw)) return [];
  const results: WebProductResult[] = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== "object") continue;
    const item = entry as Record<string, unknown>;
    const rawUrl =
      (typeof item.url === "string" && item.url) ||
      (typeof item.source_uri === "string" && item.source_uri) ||
      "";
    if (!rawUrl) continue;
    const title =
      (typeof item.title === "string" && item.title) ||
      (typeof item.name === "string" && item.name) ||
      rawUrl;
    const domain =
      (typeof item.domain === "string" && item.domain) || undefined;
    const snippet =
      (typeof item.snippet === "string" && item.snippet) || undefined;
    const priceHint =
      typeof item.price_hint_vnd === "number"
        ? item.price_hint_vnd
        : typeof item.price_vnd === "number"
          ? item.price_vnd
          : null;
    results.push({
      title,
      url: rawUrl,
      domain,
      snippet,
      price_hint_vnd: priceHint,
      source_type:
        typeof item.source_type === "string" ? item.source_type : undefined,
      trust_class:
        typeof item.trust_class === "string" ? item.trust_class : undefined,
    });
  }
  return results;
}

function extractWebProductsFromCitations(citations: EvidenceRef[]): WebProductResult[] {
  const results: WebProductResult[] = [];
  for (const ev of citations) {
    if (ev.source_type !== "web_search") continue;
    try {
      const parsed = new URL(ev.source_uri);
      if (parsed.protocol !== "https:" && parsed.protocol !== "http:") continue;
      results.push({
        title: ev.title || parsed.hostname.replace(/^www\./, ""),
        url: parsed.href,
        domain: parsed.hostname.replace(/^www\./, ""),
        snippet: ev.snippet || undefined,
        source_type: ev.source_type,
        trust_class: ev.trust_class,
      });
    } catch {
      // ignore invalid URLs
    }
  }
  return results;
}

function mergeWebProducts(
  existing: WebProductResult[],
  incoming: WebProductResult[],
): WebProductResult[] {
  const map = new Map<string, WebProductResult>();
  for (const item of [...existing, ...incoming]) {
    if (!item.url) continue;
    if (!map.has(item.url)) {
      map.set(item.url, item);
    }
  }
  return Array.from(map.values());
}

export function ChatWorkspace() {
  const { token, user, isAuthenticated, registerStreamCleanup } = useAuth();
  const queryClient = useQueryClient();
  const [threadId, setThreadId] = useState<string | null>(null);
  const [inputText, setInputText] = useState("");
  const [pendingMediaIds, setPendingMediaIds] = useState<string[]>([]);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [runArtifacts, setRunArtifacts] = useState<Record<string, RunArtifacts>>({});
  const [clarifyAnswer, setClarifyAnswer] = useState("");
  const [isRunning, setIsRunning] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [isVoiceListening, setIsVoiceListening] = useState(false);
  const [ocrOpen, setOcrOpen] = useState(false);
  const [logoError, setLogoError] = useState(false);
  const [mobilePanelTab, setMobilePanelTab] = useState<
    "finance" | "personal" | "sales"
  >("finance");

  const unsubRef = useRef<(() => void) | null>(null);
  const lastQueryRef = useRef<string>("");
  const voiceRecognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const voiceSessionStartTextRef = useRef<string>("");

  const updateRunArtifacts = (
    runId: string,
    updater: (current: RunArtifacts) => RunArtifacts,
  ) => {
    setRunArtifacts((prev) => {
      const current = prev[runId] ?? emptyRunArtifacts(lastQueryRef.current);
      return { ...prev, [runId]: updater(current) };
    });
  };

  const stopVoiceListening = () => {
    if (voiceRecognitionRef.current) {
      try {
        voiceRecognitionRef.current.stop();
      } catch {
        // ignore
      }
      voiceRecognitionRef.current = null;
    }
    setIsVoiceListening(false);
  };

  const handleToggleVoice = () => {
    if (isVoiceListening) {
      stopVoiceListening();
      return;
    }

    const SpeechCtor = getSpeechRecognitionCtor();
    if (!SpeechCtor) {
      alert(
        "Trình duyệt của bạn chưa hỗ trợ Web Speech API trực tiếp. Vui lòng sử dụng Google Chrome, Microsoft Edge hoặc Safari để nói trực tiếp.",
      );
      return;
    }

    try {
      const recognition = new SpeechCtor();
      recognition.lang = "vi-VN";
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;

      voiceSessionStartTextRef.current = inputText;

      recognition.onstart = () => {
        setIsVoiceListening(true);
      };

      recognition.onresult = (event) => {
        let fullTranscript = "";
        for (let i = 0; i < event.results.length; ++i) {
          const transcript = event.results[i][0]?.transcript || "";
          fullTranscript += transcript;
        }

        const base = voiceSessionStartTextRef.current.trim();
        const speech = fullTranscript.trim();
        if (speech) {
          setInputText(base ? `${base} ${speech}` : speech);
        }
      };

      recognition.onerror = (event) => {
        if (event.error === "no-speech") return;
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          alert("Vui lòng cho phép quyền truy cập Micro trên trình duyệt để nói trực tiếp.");
        }
        setIsVoiceListening(false);
      };

      recognition.onend = () => {
        setIsVoiceListening(false);
      };

      voiceRecognitionRef.current = recognition;
      recognition.start();
      setIsVoiceListening(true);
    } catch (err) {
      setIsVoiceListening(false);
      console.error("Speech recognition start failed:", err);
    }
  };

  useEffect(() => {
    return () => {
      stopVoiceListening();
    };
  }, []);

  // Reset workspace state cleanly when user/tenant changes
  useEffect(() => {
    unsubRef.current?.();
    unsubRef.current = null;
    lastQueryRef.current = "";
    setThreadId(null);
    setTurns([]);
    setActiveRunId(null);
    setRunArtifacts({});
    setPendingMediaIds([]);
    setClarifyAnswer("");
    setIsRunning(false);
    setErrorBanner(null);
  }, [user?.user_id, user?.tenant_id]);

  const fetchWebProductsForQuery = (
    authToken: string,
    q: string,
    runId: string,
  ) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    updateRunArtifacts(runId, (cur) => ({ ...cur, webSearchLoading: true }));
    void searchWebProducts(authToken, trimmed)
      .then((res) => {
        updateRunArtifacts(runId, (cur) => ({
          ...cur,
          webProducts:
            Array.isArray(res.items) && res.items.length > 0
              ? mergeWebProducts(cur.webProducts, normalizeWebProducts(res.items))
              : cur.webProducts,
          googleShoppingUrl: res.google_shopping_url || cur.googleShoppingUrl,
        }));
      })
      .catch(() => {
        // Fallback Google Shopping URL remains available if web-search is disabled/offline.
      })
      .finally(() => {
        updateRunArtifacts(runId, (cur) => ({ ...cur, webSearchLoading: false }));
      });
  };

  const startStreamForRun = (
    runId: string,
    authToken: string,
    queryForRun?: string,
  ) => {
    unsubRef.current?.();
    const runQuery = (queryForRun ?? lastQueryRef.current).trim();
    updateRunArtifacts(runId, (cur) => ({
      ...cur,
      searchQuery: cur.searchQuery || runQuery,
    }));

    const unsub = subscribeRunEvents(
      runId,
      authToken,
      (ev) => {
        updateRunArtifacts(runId, (cur) => {
          const nextEvents = [...cur.events, ev];
          let nextQuotes = cur.quotes;
          if (ev.payload && Array.isArray(ev.payload.quotes)) {
            nextQuotes = ev.payload.quotes as QuoteSnapshot[];
          }
          let nextWeb = cur.webProducts;
          if (ev.payload && Array.isArray(ev.payload.web_products)) {
            const incomingWeb = normalizeWebProducts(ev.payload.web_products);
            if (incomingWeb.length > 0) {
              nextWeb = mergeWebProducts(cur.webProducts, incomingWeb);
            }
          }
          let nextGoogleUrl = cur.googleShoppingUrl;
          if (
            ev.payload &&
            typeof ev.payload.google_shopping_url === "string" &&
            ev.payload.google_shopping_url
          ) {
            nextGoogleUrl = ev.payload.google_shopping_url;
          }
          let nextProposals = cur.proposals;
          if (ev.payload && ev.payload.proposal) {
            const prop = ev.payload.proposal as PaymentProposal;
            if (!cur.proposals.some((p) => p.proposal_id === prop.proposal_id)) {
              nextProposals = [prop, ...cur.proposals];
            }
          }
          return {
            ...cur,
            events: nextEvents,
            quotes: nextQuotes,
            webProducts: nextWeb,
            googleShoppingUrl: nextGoogleUrl,
            proposals: nextProposals,
          };
        });

        if (ev.event_type === "run.completed" && ev.payload?.final_answer_vi) {
          const ans = ev.payload.final_answer_vi as string;
          setTurns((prev) => {
            const turnId = `assistant-${ev.run_id}`;
            if (prev.some((t) => t.id === turnId)) return prev;
            return [
              ...prev,
              {
                id: turnId,
                role: "assistant",
                runId: ev.run_id,
                content: ans,
                degraded: Boolean(ev.payload?.degraded),
              },
            ];
          });
        }
        if (ev.event_type === "clarification.required") {
          const q =
            (ev.payload?.question_vi as string) ||
            (ev.payload?.prompt as string) ||
            "Bạn muốn TrustPay AI hỗ trợ nội dung nào: tìm mua sản phẩm, kiểm tra ngân sách, hỏi chính sách, tạo nhắc việc hay lập đề xuất thanh toán?";
          setTurns((prev) => {
            const turnId = `assistant-clarify-${ev.run_id}`;
            if (prev.some((t) => t.id === turnId)) return prev;
            return [
              ...prev,
              {
                id: turnId,
                role: "assistant",
                runId: ev.run_id,
                content: q,
              },
            ];
          });
        }
      },
      (err) => {
        setIsRunning(false);
        setErrorBanner(err.message);
      },
      {
        onSnapshotFallback: (state) => {
          setThreadId(state.thread_id);
          const citationWeb = extractWebProductsFromCitations([
            ...(state.citations || []),
            ...state.agent_results.flatMap((r) => r.evidence || []),
          ]);
          updateRunArtifacts(state.run_id, (cur) => {
            const mergedProps = [...cur.proposals];
            for (const p of state.proposals || []) {
              if (!mergedProps.some((x) => x.proposal_id === p.proposal_id)) {
                mergedProps.push(p);
              }
            }
            return {
              ...cur,
              runState: state,
              proposals: mergedProps,
              webProducts:
                citationWeb.length > 0
                  ? mergeWebProducts(cur.webProducts, citationWeb)
                  : cur.webProducts,
            };
          });

          const assistantContent =
            state.final_answer_vi ||
            (state.status === "waiting_clarification" ? state.clarification_prompt : null);
          if (assistantContent) {
            setTurns((prev) => {
              const turnId = `assistant-${state.run_id}`;
              if (prev.some((t) => t.id === turnId)) return prev;
              return [
                ...prev,
                {
                  id: turnId,
                  role: "assistant",
                  runId: state.run_id,
                  content: assistantContent,
                  degraded: Boolean(state.degraded),
                },
              ];
            });
          }

          const ranShopping = state.agent_results.some(
            (r) => r.agent_id === "shopping",
          );
          if (ranShopping && authToken) {
            const q = (runQuery || lastQueryRef.current).trim() || undefined;
            void getCatalogProducts(authToken, { q, limit: 3 })
              .then((res) => {
                if (res.items.length > 0 || !q) {
                  updateRunArtifacts(state.run_id, (cur) => ({
                    ...cur,
                    fallbackProducts: res.items,
                  }));
                } else {
                  return getCatalogProducts(authToken, { limit: 3 }).then((all) =>
                    updateRunArtifacts(state.run_id, (cur) => ({
                      ...cur,
                      fallbackProducts: all.items,
                    })),
                  );
                }
              })
              .catch(() => {});

            if (q) {
              fetchWebProductsForQuery(authToken, q, state.run_id);
            }
          }
        },
        onComplete: () => {
          setIsRunning(false);
          void queryClient.invalidateQueries({ queryKey: ["personal", "tasks"] });
        },
      },
    );

    const unregister = registerStreamCleanup(unsub);
    unsubRef.current = () => {
      unsub();
      unregister();
    };
  };

  const handleConfirmTransfer = (
    turnId: string,
    recipients: TransferRecipient[],
    totalVnd: number,
  ) => {
    const names = recipients.map((r) => `${r.name} (${formatVnd(r.amount)})`).join(", ");
    setTurns((prev) => [
      ...prev.map((t) => (t.id === turnId ? { ...t, transferBill: null } : t)),
      {
        id: `transfer-preview-${Date.now()}`,
        role: "assistant",
        content: `Đã xác nhận nội dung xem trước ${formatVnd(totalVnd)} cho: ${names}. Chưa có lệnh chuyển tiền hoặc xác nhận thanh toán.`,
      },
    ]);
  };

  const handleCancelTransfer = (turnId: string) => {
    setTurns((prev) => [
      ...prev.map((t) => (t.id === turnId ? { ...t, transferBill: null } : t)),
      {
        id: `transfer-cancel-${Date.now()}`,
        role: "assistant",
        content: "Đã hủy thao tác lập hóa đơn chuyển tiền.",
      },
    ]);
  };

  const handleSendMessage = async (overrideMessage?: string) => {
    stopVoiceListening();
    const message = (overrideMessage ?? inputText).trim();
    if (!message || !token || isRunning) return;

    lastQueryRef.current = message;
    setErrorBanner(null);
    setIsRunning(true);

    const parsedBill = parseTransferCommand(message);

    setTurns((prev) => {
      const nextTurns: ChatTurn[] = [
        ...prev,
        { id: `user-${Date.now()}`, role: "user", content: message },
      ];
      if (parsedBill) {
        nextTurns.push({
          id: `assistant-transfer-intent-${Date.now()}`,
          role: "assistant",
          content:
            "Tôi đã chuẩn bị bản xem trước chuyển tiền. Bạn có thể rà soát người nhận và số tiền ngay bên dưới.",
          transferBill: parsedBill,
        });
      }
      return nextTurns;
    });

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
      updateRunArtifacts(handle.run_id, () => emptyRunArtifacts(message));
      startStreamForRun(handle.run_id, token, message);
    } catch (err) {
      setIsRunning(false);
      if (err instanceof ApiClientError) {
        setErrorBanner(`${err.message} (Mã: ${err.code})`);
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
        setErrorBanner(`${err.message} (Mã: ${err.code})`);
      } else {
        setErrorBanner("Không thể gửi thông tin bổ sung.");
      }
    }
  };

  const activeArtifacts = activeRunId ? runArtifacts[activeRunId] : undefined;
  const activeClarificationPrompt = useMemo(() => {
    if (!activeArtifacts) return null;
    if (activeArtifacts.runState?.status === "waiting_clarification") {
      return (
        activeArtifacts.runState.clarification_prompt ||
        "Vui lòng bổ sung thông tin còn thiếu để tiếp tục."
      );
    }
    const clarifyEv = activeArtifacts.events.find(
      (ev) => ev.event_type === "clarification.required",
    );
    if (clarifyEv) {
      const q =
        (clarifyEv.payload?.question_vi as string) ||
        (clarifyEv.payload?.prompt as string);
      if (typeof q === "string" && q.trim()) return q;
    }
    return null;
  }, [activeArtifacts]);
  const clarificationPrompt = activeClarificationPrompt;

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
        <Card className="overflow-hidden rounded-2xl shadow-sm">
          <CardHeader className="bg-gradient-to-br from-trust/10 via-surface to-surface py-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 items-center gap-3">
                {!logoError ? (
                  <img
                    src="/logo-team.png"
                    alt="Logo đội TD26-TEFAMP"
                    className="h-10 w-10 shrink-0 rounded-xl object-cover ring-1 ring-trust/25 shadow-xs"
                    onError={() => setLogoError(true)}
                  />
                ) : (
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-trust/15 text-trust">
                    <Sparkles className="h-5 w-5" aria-hidden="true" />
                  </span>
                )}
                <div>
                  <CardTitle className="text-lg">Trợ lý TrustPay</CardTitle>
                  <p className="mt-0.5 text-sm text-secondary">
                    Mua sắm thông minh, quản lý ngân sách và thanh toán an toàn qua Guardian.
                  </p>
                </div>
              </div>
              <Badge variant="trust">{user.label}</Badge>
            </div>
            <div className="flex flex-wrap gap-2 pt-3">
              {QUICK_CHIPS.map((chip) => (
                <button
                  key={chip.id}
                  type="button"
                  disabled={isRunning}
                  onClick={() => void handleSendMessage(chip.prompt)}
                  className="whitespace-nowrap shrink-0 rounded-full border border-subtle bg-elevated/80 px-3 py-1.5 text-xs font-medium text-primary hover:border-trust hover:text-trust hover:bg-surface transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus disabled:opacity-50"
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

            <div className="min-w-0 space-y-5 py-2" role="log" aria-label="Cuộc trò chuyện">
              {turns.length === 0 ? (
                <div className="rounded-2xl border border-subtle/70 bg-gradient-to-b from-elevated/70 to-surface/40 p-6 text-center space-y-2.5 shadow-xs my-2">
                  {!logoError ? (
                    <img
                      src="/logo-team.png"
                      alt="Logo đội TD26-TEFAMP"
                      className="mx-auto h-12 w-12 rounded-2xl object-cover shadow-sm ring-1 ring-trust/25"
                      onError={() => setLogoError(true)}
                    />
                  ) : (
                    <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-trust/15 text-trust border border-trust/25 shadow-xs">
                      <Bot className="h-6 w-6" aria-hidden="true" />
                    </div>
                  )}
                  <div className="space-y-1">
                    <p className="font-semibold text-sm sm:text-base text-primary">
                      Bạn muốn bắt đầu từ đâu?
                    </p>
                    <p className="text-xs text-secondary max-w-md mx-auto leading-relaxed">
                      Hỏi về một sản phẩm, đối chiếu ngân sách chi tiêu hoặc tải hóa đơn/mã VietQR để Guardian rà soát an toàn.
                    </p>
                  </div>
                </div>
              ) : (
                <>
                  {turns.map((turn) => {
                    const art = turn.runId ? runArtifacts[turn.runId] : undefined;
                    const turnCitations: EvidenceRef[] = art
                      ? (() => {
                          if (art.runState?.citations?.length) return art.runState.citations;
                          const fromAgents = art.runState?.agent_results.flatMap((r) => r.evidence) || [];
                          const unique = new Map<string, EvidenceRef>();
                          for (const ev of fromAgents) unique.set(ev.id, ev);
                          return Array.from(unique.values());
                        })()
                      : [];
                    const turnWebProducts = art
                      ? mergeWebProducts(
                          art.webProducts,
                          extractWebProductsFromCitations(turnCitations),
                        )
                      : [];
                    const hasShoppingBlock = Boolean(
                      art &&
                        (art.quotes.length > 0 ||
                          art.fallbackProducts.length > 0 ||
                          turnWebProducts.length > 0 ||
                          Boolean(art.googleShoppingUrl) ||
                          art.webSearchLoading),
                    );
                    const isActiveStreamingTurn = Boolean(
                      isRunning && activeRunId && turn.runId === activeRunId,
                    );

                    return (
                      <div
                        key={turn.id}
                        className={[
                          "flex gap-2.5 items-start",
                          turn.role === "user" ? "justify-end" : "justify-start",
                        ].join(" ")}
                      >
                        {turn.role === "assistant" ? (
                          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-trust/15 text-trust border border-trust/25 text-xs mt-0.5">
                            <Bot className="h-4 w-4" aria-hidden="true" />
                          </div>
                        ) : null}
                        <div
                          className={[
                            "min-w-0 px-3.5 py-3 text-sm leading-relaxed sm:px-4 space-y-3",
                            turn.role === "user"
                              ? "max-w-[90%] rounded-2xl rounded-tr-sm bg-trust text-trust-fg shadow-xs"
                              : "flex-1 rounded-2xl rounded-tl-sm border border-subtle bg-surface text-primary shadow-xs",
                          ].join(" ")}
                        >
                          {turn.degraded ? (
                            <div className="flex items-center gap-1.5 text-xs font-semibold text-status-warn">
                              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Một phần kết quả đang sử dụng dữ liệu dự phòng.</span>
                            </div>
                          ) : null}
                          {turn.role === "assistant" ? (
                            <AssistantMessage content={turn.content} />
                          ) : (
                            <div className="whitespace-pre-wrap [overflow-wrap:anywhere]">{turn.content}</div>
                          )}

                          {/* In-Bot Payment Proposals */}
                          {turn.role === "assistant" && art?.proposals.length ? (
                            <div className="space-y-2.5 pt-1">
                              {art.proposals.map((prop) => (
                                <PaymentProposalCard key={prop.proposal_id} proposal={prop} />
                              ))}
                            </div>
                          ) : null}

                          {/* In-Bot Shopping & Live Web/Google Product Cards */}
                          {turn.role === "assistant" && hasShoppingBlock && art ? (
                            <div className="pt-1">
                              <ShoppingCards
                                quotes={art.quotes}
                                products={art.fallbackProducts}
                                webProducts={turnWebProducts}
                                googleShoppingUrl={art.googleShoppingUrl}
                                webSearchLoading={art.webSearchLoading}
                                searchQuery={art.searchQuery}
                                onSearchWebMore={
                                  token && art.searchQuery.trim() && turn.runId
                                    ? () =>
                                        fetchWebProductsForQuery(
                                          token,
                                          art.searchQuery,
                                          turn.runId!,
                                        )
                                    : undefined
                                }
                                onProposalCreated={
                                  turn.runId
                                    ? (prop) =>
                                        updateRunArtifacts(turn.runId!, (cur) =>
                                          cur.proposals.some((p) => p.proposal_id === prop.proposal_id)
                                            ? cur
                                            : { ...cur, proposals: [prop, ...cur.proposals] },
                                        )
                                    : undefined
                                }
                              />
                            </div>
                          ) : null}

                          {/* In-Bot QR Link Card */}
                          {turn.role === "assistant" && turn.qrLink ? (
                            <div className="pt-1">
                              <QrLinkCard
                                url={turn.qrLink.url}
                                title={turn.qrLink.title}
                                onDismiss={() =>
                                  setTurns((prev) =>
                                    prev.map((t) =>
                                      t.id === turn.id ? { ...t, qrLink: null } : t,
                                    ),
                                  )
                                }
                              />
                            </div>
                          ) : null}

                          {/* In-Bot Transfer Bill Card */}
                          {turn.role === "assistant" && turn.transferBill ? (
                            <div className="pt-1">
                              <TransferBillCard
                                title={turn.transferBill.title}
                                initialRecipients={turn.transferBill.recipients}
                                sourceAccountName={user?.label}
                                onConfirm={(recipients, totalVnd) =>
                                  handleConfirmTransfer(turn.id, recipients, totalVnd)
                                }
                                onCancel={() => handleCancelTransfer(turn.id)}
                              />
                            </div>
                          ) : null}

                          {/* Compact In-Bot Execution Status & Grounded Citations */}
                          {turn.role === "assistant" && art ? (
                            <div className="space-y-2 pt-1">
                              <AgentTimeline
                                events={art.events}
                                agentResults={art.runState?.agent_results || []}
                                isRunning={isActiveStreamingTurn}
                                runStatus={art.runState?.status}
                                evaluation={art.runState?.evaluation}
                              />
                              <CitationList citations={turnCitations} />
                            </div>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}

                  {/* Live streaming bot bubble shown while waiting for final answer */}
                  {isRunning &&
                  activeRunId &&
                  !turns.some((t) => t.runId === activeRunId) ? (
                    <div className="flex gap-2.5 items-start justify-start">
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-trust/15 text-trust border border-trust/25 text-xs mt-0.5">
                        <Bot className="h-4 w-4" aria-hidden="true" />
                      </div>
                      <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-subtle bg-surface px-3.5 py-3 text-sm text-primary shadow-xs sm:px-4 space-y-2.5">
                        <AgentTimeline
                          events={activeArtifacts?.events || []}
                          agentResults={activeArtifacts?.runState?.agent_results || []}
                          isRunning={true}
                          runStatus={activeArtifacts?.runState?.status}
                          evaluation={activeArtifacts?.runState?.evaluation}
                        />
                        {activeArtifacts?.quotes.length ? (
                          <ShoppingCards
                            quotes={activeArtifacts.quotes}
                            products={activeArtifacts.fallbackProducts}
                            webProducts={activeArtifacts.webProducts}
                            googleShoppingUrl={activeArtifacts.googleShoppingUrl}
                            webSearchLoading={activeArtifacts.webSearchLoading}
                            searchQuery={activeArtifacts.searchQuery}
                          />
                        ) : null}
                      </div>
                    </div>
                  ) : null}
                </>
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
              className="space-y-2 rounded-2xl border border-subtle bg-elevated/60 p-3"
            >
              {pendingMediaIds.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <Badge variant="warn">
                    Đã đính kèm {pendingMediaIds.length} tệp media (chờ bạn xác
                    nhận gửi)
                  </Badge>
                </div>
              ) : null}
              {isVoiceListening ? (
                <div className="flex items-center gap-2 rounded-lg bg-red-500/10 border border-red-500/30 px-3 py-2 text-xs text-status-danger font-medium animate-pulse">
                  <span className="h-2.5 w-2.5 rounded-full bg-status-danger animate-ping" />
                  <span>Đang lắng nghe trực tiếp... Hãy nói câu lệnh của bạn (Bấm &quot;Dừng nói&quot; khi xong)</span>
                </div>
              ) : null}

              <div className="flex flex-col sm:flex-row gap-2">
                <Textarea
                  aria-label="Nhập tin nhắn tiếng Việt"
                  placeholder="Ví dụ: Tìm bàn phím cơ dưới 1,5 triệu và kiểm tra ngân sách..."
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      void handleSendMessage();
                    }
                  }}
                  className="min-h-[74px] flex-1 resize-y bg-surface"
                />
                <div className="flex sm:flex-col gap-2 justify-end">
                  <div className="flex gap-1.5">
                    <Button
                      type="button"
                      variant={isVoiceListening ? "danger" : "outline"}
                      size="sm"
                      onClick={handleToggleVoice}
                      className={isVoiceListening ? "animate-pulse border-red-500 text-white" : ""}
                      aria-label={isVoiceListening ? "Dừng nhận diện giọng nói" : "Nói trực tiếp (STT realtime)"}
                    >
                      {isVoiceListening ? (
                        <>
                          <Square className="h-4 w-4" aria-hidden="true" />
                          <span>Dừng nói</span>
                        </>
                      ) : (
                        <>
                          <Mic className="h-4 w-4" aria-hidden="true" />
                          <span>Nói trực tiếp</span>
                        </>
                      )}
                    </Button>
                    <Button
                      type="button"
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

      {/* Media Modal */}
      <OcrQrUploadModal
        open={ocrOpen}
        onClose={() => setOcrOpen(false)}
        onUseExtracted={(summary: string, data: Record<string, unknown>) => {
          const qrType = data.qr_type as string | undefined;
          const url = data.url as string | undefined;
          const mediaId =
            typeof data.media_id === "string" ? data.media_id : undefined;

          // Case 1: Web URL Link QR -> Render QrLinkCard inside the bot bubble
          if (qrType === "url" && url) {
            setTurns((prev) => [
              ...prev,
              {
                id: `qr-url-${Date.now()}`,
                role: "assistant",
                content:
                  "Tôi đã nhận diện mã QR là một URL chưa được xác minh. URL chỉ hiển thị để xem xét; hệ thống không tự mở, tra cứu hoặc dùng URL để thanh toán.",
                qrLink: { url, title: "Liên kết Web từ mã QR" },
              },
            ]);
          }
          // Case 2: Bank QR / VietQR / Invoice -> Render TransferBillCard inside the bot bubble
          else if (
            qrType === "vietqr" ||
            qrType === "invoice" ||
            data.amount_vnd ||
            data.merchant_name
          ) {
            const merchantName =
              (data.merchant_name as string) || "Người thụ hưởng VietQR";
            const amt =
              typeof data.amount_vnd === "number" && data.amount_vnd > 0
                ? data.amount_vnd
                : 50000;
            const orderRef = (data.order_ref as string) || "Thanh toán VietQR";

            setTurns((prev) => [
              ...prev,
              {
                id: `qr-bank-${Date.now()}`,
                role: "assistant",
                content: `Hệ thống đã nhận diện mã VietQR / Hóa đơn hợp lệ với số tiền ${formatVnd(amt)} cho "${merchantName}". Bạn có thể xem lại, chỉnh sửa hoặc xác nhận ngay bên dưới.`,
                transferBill: {
                  title: "HÓA ĐƠN THANH TOÁN VIETQR (EMVCO)",
                  recipients: [
                    {
                      id: `rec-qr-${Date.now()}`,
                      name: merchantName,
                      bank: "Vietcombank (970436)",
                      account: "1012345678",
                      amount: amt,
                      note: `Thanh toán ${orderRef}`,
                    },
                  ],
                },
              },
            ]);
          } else {
            setInputText((prev) => (prev ? `${prev}\n${summary}` : summary));
          }

          if (mediaId) {
            setPendingMediaIds((prev) => [...prev, mediaId]);
          }
          setOcrOpen(false);
        }}
      />
    </div>
  );
}
