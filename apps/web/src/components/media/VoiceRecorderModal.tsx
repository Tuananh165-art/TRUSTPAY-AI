"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Mic,
  MicOff,
  Radio,
  RotateCcw,
  ShieldAlert,
  Square,
  Upload,
  Volume2,
} from "lucide-react";
import {
  ApiClientError,
  MediaExtractionResult,
  uploadAudio,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatDateTimeVN, TRUST_CLASS_LABELS } from "@/lib/format";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label, Textarea } from "@/components/ui/input";

// Web Speech API TypeScript Interfaces
interface SpeechRecognitionEventLike extends Event {
  resultIndex: number;
  results: {
    length: number;
    item(index: number): {
      isFinal: boolean;
      length: number;
      item(subIndex: number): { transcript: string; confidence: number };
      [subIndex: number]: { transcript: string; confidence: number };
    };
    [index: number]: {
      isFinal: boolean;
      length: number;
      item(subIndex: number): { transcript: string; confidence: number };
      [subIndex: number]: { transcript: string; confidence: number };
    };
  };
}

interface SpeechRecognitionInstanceLike extends EventTarget {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onstart: ((this: SpeechRecognitionInstanceLike, ev: Event) => void) | null;
  onresult:
    | ((this: SpeechRecognitionInstanceLike, ev: SpeechRecognitionEventLike) => void)
    | null;
  onerror:
    | ((this: SpeechRecognitionInstanceLike, ev: { error: string; message?: string }) => void)
    | null;
  onend: ((this: SpeechRecognitionInstanceLike, ev: Event) => void) | null;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionInstanceLike;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MB

export interface VoiceRecorderModalProps {
  open: boolean;
  onClose: () => void;
  onUseTranscript: (transcript: string, mediaId: string) => void;
}

export function VoiceRecorderModal({
  open,
  onClose,
  onUseTranscript,
}: VoiceRecorderModalProps) {
  const { token } = useAuth();

  // Mode: "realtime" (Web Speech API) vs "upload" (File Upload Fallback)
  const [activeTab, setActiveTab] = useState<"realtime" | "upload">("realtime");

  // Realtime Web Speech API States
  const [isListening, setIsListening] = useState(false);
  const [interimText, setInterimText] = useState("");
  const [speechSupported, setSpeechSupported] = useState(true);

  // Common Transcript & Result States
  const [editedTranscript, setEditedTranscript] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<MediaExtractionResult | null>(null);
  const [selectedFileName, setSelectedFileName] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionInstanceLike | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const isStoppingRef = useRef(false);

  // Check Web Speech API support
  useEffect(() => {
    const ctor = getSpeechRecognitionCtor();
    setSpeechSupported(Boolean(ctor));
    if (!ctor) {
      setActiveTab("upload");
    }
  }, []);

  // Cleanup when modal closes
  useEffect(() => {
    if (!open) {
      stopListeningCleanly();
      setIsListening(false);
      setInterimText("");
      setErrorMsg(null);
      setUploading(false);
      setResult(null);
      setEditedTranscript("");
      setSelectedFileName(null);
    }
  }, [open]);

  const stopListeningCleanly = () => {
    isStoppingRef.current = true;
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
      recognitionRef.current = null;
    }
    setIsListening(false);
    setInterimText("");
  };

  const handleStartRealtimeSpeech = () => {
    const SpeechCtor = getSpeechRecognitionCtor();
    if (!SpeechCtor) {
      setErrorMsg(
        "Trình duyệt của bạn không hỗ trợ Web Speech API trực tiếp. Vui lòng sử dụng Chrome, Edge hoặc Safari, hoặc chuyển sang tab Tải tệp âm thanh bên cạnh.",
      );
      return;
    }

    setErrorMsg(null);
    isStoppingRef.current = false;

    try {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }

      const recognition = new SpeechCtor();
      recognition.lang = "vi-VN"; // Tiếng Việt
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;

      recognition.onstart = () => {
        setIsListening(true);
        setErrorMsg(null);
      };

      recognition.onresult = (event: SpeechRecognitionEventLike) => {
        let finalChunk = "";
        let currentInterim = "";

        for (let i = event.resultIndex; i < event.results.length; ++i) {
          const item = event.results[i];
          const transcriptStr = item[0]?.transcript || "";
          if (item.isFinal) {
            finalChunk += transcriptStr + " ";
          } else {
            currentInterim += transcriptStr;
          }
        }

        if (finalChunk) {
          setEditedTranscript((prev) => {
            const trimmed = prev.trim();
            return trimmed ? `${trimmed} ${finalChunk.trim()}` : finalChunk.trim();
          });
        }
        setInterimText(currentInterim);
      };

      recognition.onerror = (event: { error: string; message?: string }) => {
        if (event.error === "no-speech") {
          // Normal when user pauses, ignore
          return;
        }
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          setErrorMsg(
            "Trình duyệt chưa được cấp quyền micro. Vui lòng cho phép quyền truy cập micro trên thanh địa chỉ URL.",
          );
        } else if (event.error === "network") {
          setErrorMsg(
            "Lỗi kết nối mạng của bộ nhận dạng giọng nói. Vui lòng kiểm tra kết nối internet.",
          );
        } else {
          setErrorMsg(`Lỗi nhận dạng giọng nói: ${event.error}`);
        }
        setIsListening(false);
      };

      recognition.onend = () => {
        // If not manually stopped and continuous is desired, check state
        if (!isStoppingRef.current) {
          setIsListening(false);
          setInterimText("");
        }
      };

      recognitionRef.current = recognition;
      recognition.start();
      setIsListening(true);
    } catch (err: unknown) {
      setIsListening(false);
      const msg = err instanceof Error ? err.message : String(err);
      setErrorMsg(`Không thể kích hoạt micro: ${msg}`);
    }
  };

  const handleStopRealtimeSpeech = () => {
    stopListeningCleanly();
  };

  // Submit recorded/uploaded audio file to backend STT service (Fallback)
  const submitAudioBlob = async (blob: Blob, filename: string) => {
    if (!token) {
      setErrorMsg("Vui lòng đăng nhập phiên demo trước khi tải lên âm thanh.");
      return;
    }
    if (blob.size <= 0) {
      setErrorMsg("Tệp âm thanh rỗng, vui lòng thử lại.");
      return;
    }
    if (blob.size > MAX_UPLOAD_BYTES) {
      setErrorMsg("Kích thước tệp vượt quá giới hạn 10 MB.");
      return;
    }

    setErrorMsg(null);
    setUploading(true);
    setSelectedFileName(filename);

    try {
      const res = await uploadAudio(token, blob, filename, "vi-VN");
      setResult(res);
      setEditedTranscript(res.transcript || "");
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể xử lý tệp âm thanh. Vui lòng kiểm tra định dạng.");
      }
    } finally {
      setUploading(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    void submitAudioBlob(file, file.name);
    e.target.value = "";
  };

  const handleConfirmUse = () => {
    const cleaned = editedTranscript.trim();
    if (!cleaned) return;
    stopListeningCleanly();
    // If we have a backend media_id from uploaded file, pass it; otherwise pass empty for Web Speech
    onUseTranscript(cleaned, result?.media_id || "");
    onClose();
  };

  const handleResetTranscript = () => {
    setEditedTranscript("");
    setInterimText("");
    setErrorMsg(null);
    setResult(null);
    setSelectedFileName(null);
  };

  const trustMeta = TRUST_CLASS_LABELS.UNTRUSTED_USER_MEDIA;

  return (
    <Dialog
      open={open}
      onClose={() => {
        stopListeningCleanly();
        onClose();
      }}
      title="Nhận dạng giọng nói tiếng Việt (Realtime STT)"
      description="Nói trực tiếp tại trình duyệt bằng Web Speech API hoặc tải tệp âm thanh ghi sẵn."
      maxWidthClass="max-w-xl"
    >
      <div className="space-y-4">
        {/* Safety notice T06 */}
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-600/30 bg-amber-500/10 p-3 text-xs text-primary">
          <ShieldAlert
            className="h-4 w-4 shrink-0 text-status-warn mt-0.5"
            aria-hidden="true"
          />
          <div className="space-y-1">
            <p className="font-semibold text-status-warn">
              Rà soát bắt buộc trước khi gửi (T06)
            </p>
            <p className="text-secondary">
              Nội dung nhận dạng giọng nói được gắn nhãn{" "}
              <strong>{trustMeta.label}</strong>. Bạn có thể kiểm tra và chỉnh sửa
              văn bản trực tiếp trước khi đưa vào chat — hệ thống KHÔNG bao giờ tự thực
              hiện giao dịch tài chính từ giọng nói.
            </p>
          </div>
        </div>

        {/* Tab selection */}
        <div className="flex rounded-lg border border-subtle bg-surface p-1">
          <button
            type="button"
            onClick={() => {
              stopListeningCleanly();
              setActiveTab("realtime");
            }}
            className={[
              "flex-1 flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-medium transition-colors",
              activeTab === "realtime"
                ? "bg-trust text-trust-fg shadow-sm"
                : "text-secondary hover:text-primary",
            ].join(" ")}
          >
            <Radio className="h-3.5 w-3.5" />
            <span>Nói Realtime (Web Speech API)</span>
          </button>
          <button
            type="button"
            onClick={() => {
              stopListeningCleanly();
              setActiveTab("upload");
            }}
            className={[
              "flex-1 flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-medium transition-colors",
              activeTab === "upload"
                ? "bg-trust text-trust-fg shadow-sm"
                : "text-secondary hover:text-primary",
            ].join(" ")}
          >
            <Upload className="h-3.5 w-3.5" />
            <span>Tải tệp âm thanh (.wav/.mp3)</span>
          </button>
        </div>

        {/* Realtime Web Speech Tab */}
        {activeTab === "realtime" ? (
          <div className="rounded-xl border border-subtle bg-elevated/60 p-4 space-y-4">
            <div className="flex items-center justify-between text-xs">
              <div className="flex items-center gap-1.5 font-medium text-primary">
                <Volume2 className="h-4 w-4 text-trust" />
                <span>Nhận dạng tiếng Việt (vi-VN)</span>
              </div>
              <Badge variant={speechSupported ? "pass" : "warn"}>
                {speechSupported ? "Web Speech API Hỗ Trợ" : "Không Hỗ Trợ"}
              </Badge>
            </div>

            {/* Mic Action Control */}
            <div className="flex flex-col items-center justify-center py-2 space-y-3">
              {!isListening ? (
                <button
                  type="button"
                  onClick={handleStartRealtimeSpeech}
                  disabled={!speechSupported}
                  className="group relative flex h-16 w-16 items-center justify-center rounded-full bg-trust text-trust-fg shadow-lg hover:scale-105 active:scale-95 transition-all duration-200 focus:outline-none focus:ring-4 focus:ring-trust/30 disabled:opacity-50"
                  aria-label="Bắt đầu nhận diện giọng nói"
                >
                  <Mic className="h-7 w-7 transition-transform group-hover:scale-110" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleStopRealtimeSpeech}
                  className="relative flex h-16 w-16 items-center justify-center rounded-full bg-status-danger text-white shadow-lg animate-pulse hover:scale-105 active:scale-95 transition-all duration-200 focus:outline-none focus:ring-4 focus:ring-red-500/30"
                  aria-label="Dừng nhận diện giọng nói"
                >
                  <Square className="h-6 w-6" />
                </button>
              )}

              <div className="text-center">
                <p className="text-sm font-medium text-primary">
                  {isListening ? (
                    <span className="flex items-center justify-center gap-1.5 text-status-danger font-semibold">
                      <span className="inline-block h-2 w-2 rounded-full bg-status-danger animate-ping" />
                      Đang lắng nghe trực tiếp... Hãy nói câu lệnh của bạn!
                    </span>
                  ) : (
                    <span>Bấm vào micro để bắt đầu nói</span>
                  )}
                </p>
                <p className="text-xs text-secondary mt-0.5">
                  Ví dụ: &quot;Tìm bàn phím cơ Keychron dưới 1 triệu rưỡi và kiểm tra ngân sách&quot;
                </p>
              </div>
            </div>

            {/* Live Interim Streaming Bubble */}
            {isListening && interimText ? (
              <div className="rounded-lg border border-trust/30 bg-trust/5 p-3 text-sm text-trust italic animate-fade-in">
                <span className="font-semibold not-italic text-xs text-secondary block mb-1">
                  Đang nhận diện theo thời gian thực:
                </span>
                &quot;{interimText}&quot;...
              </div>
            ) : null}
          </div>
        ) : (
          /* File Upload Fallback Tab */
          <div className="rounded-xl border border-subtle bg-elevated/60 p-4 space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-primary">Tải tệp âm thanh có sẵn</span>
              <span className="text-secondary">.wav, .webm, .mp3, .m4a (tối đa 10 MB)</span>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".wav,.webm,.mp3,.m4a,audio/wav,audio/webm,audio/mpeg,audio/mp4"
              onChange={handleFileChange}
              className="sr-only"
              aria-label="Chọn tệp âm thanh để chuyển thành văn bản"
            />
            <Button
              variant="outline"
              size="md"
              className="w-full"
              loading={uploading}
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload className="h-4 w-4" aria-hidden="true" />
              <span>
                {uploading ? "Đang xử lý âm thanh trên server..." : "Chọn tệp từ máy tính"}
              </span>
            </Button>
            {selectedFileName ? (
              <p className="text-xs text-secondary">
                Tệp đã chọn: <span className="font-mono text-primary">{selectedFileName}</span>
              </p>
            ) : null}
          </div>
        )}

        {/* Error Alert */}
        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        {/* Live Editable Transcript Area */}
        <div className="space-y-2 rounded-xl border border-subtle bg-surface p-3.5">
          <div className="flex items-center justify-between">
            <Label htmlFor="stt-transcript-editor" className="font-medium text-xs text-primary">
              Văn bản nhận dạng (có thể sửa trực tiếp):
            </Label>
            {editedTranscript ? (
              <button
                type="button"
                onClick={handleResetTranscript}
                className="flex items-center gap-1 text-[11px] text-secondary hover:text-status-danger transition-colors"
                title="Xóa văn bản để nói lại"
              >
                <RotateCcw className="h-3 w-3" />
                <span>Xóa làm lại</span>
              </button>
            ) : null}
          </div>

          <Textarea
            id="stt-transcript-editor"
            rows={4}
            value={editedTranscript}
            onChange={(e) => setEditedTranscript(e.target.value)}
            placeholder={
              isListening
                ? "Văn bản sẽ xuất hiện tại đây theo thời gian thực khi bạn nói..."
                : "Bấm micro phía trên và nói, hoặc gõ/sửa văn bản trực tiếp tại đây..."
            }
            className="text-sm font-sans"
          />

          {/* Badges & Meta */}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Badge variant="neutral">
              Engine: {activeTab === "realtime" ? "Web Speech API (Trình duyệt)" : result?.engine_mode || "Server STT"}
            </Badge>
            <Badge variant="neutral">Ngôn ngữ: Tiếng Việt (vi-VN)</Badge>
            {result?.confidence ? (
              <Badge variant={result.confidence >= 0.75 ? "pass" : "warn"}>
                Độ tin cậy: {Math.round(result.confidence * 100)}%
              </Badge>
            ) : null}
            {editedTranscript ? (
              <span className="text-[11px] text-secondary ml-auto">
                {editedTranscript.trim().split(/\s+/).filter(Boolean).length} từ · {editedTranscript.length} ký tự
              </span>
            ) : null}
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-2 border-t border-subtle pt-3">
          <Button
            variant="outline"
            size="md"
            onClick={() => {
              stopListeningCleanly();
              onClose();
            }}
          >
            Hủy
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={!editedTranscript.trim() || uploading}
            onClick={handleConfirmUse}
          >
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            <span>Gửi vào khung chat</span>
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
