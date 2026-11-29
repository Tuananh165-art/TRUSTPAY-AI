"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Mic,
  ShieldAlert,
  Square,
  Upload,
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

const MAX_AUDIO_SECONDS = 60;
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
  const [recording, setRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<MediaExtractionResult | null>(null);
  const [editedTranscript, setEditedTranscript] = useState("");
  const [selectedFileName, setSelectedFileName] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const stopTracksAndTimer = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaStreamRef.current) {
      for (const track of mediaStreamRef.current.getTracks()) {
        track.stop();
      }
      mediaStreamRef.current = null;
    }
  };

  useEffect(() => {
    if (!open) {
      if (
        mediaRecorderRef.current &&
        mediaRecorderRef.current.state !== "inactive"
      ) {
        try {
          mediaRecorderRef.current.stop();
        } catch {
          // ignore
        }
      }
      stopTracksAndTimer();
      setRecording(false);
      setElapsedSeconds(0);
      setUploading(false);
      setErrorMsg(null);
      setResult(null);
      setEditedTranscript("");
      setSelectedFileName(null);
    }
    return () => {
      stopTracksAndTimer();
    };
  }, [open]);

  const submitAudioBlob = async (blob: Blob, filename: string) => {
    if (!token) {
      setErrorMsg("Vui lòng đăng nhập phiên demo trước khi tải lên giọng nói.");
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

  const handleStartRecording = async () => {
    if (
      typeof window === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setErrorMsg(
        "Trình duyệt không hỗ trợ ghi âm trực tiếp (MediaRecorder). Bạn có thể tải tệp .wav / .webm / .mp3 / .m4a ở bên dưới.",
      );
      return;
    }

    setErrorMsg(null);
    setResult(null);
    setEditedTranscript("");
    setElapsedSeconds(0);

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;

      const preferredTypes = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/mp4",
      ];
      const mimeType =
        preferredTypes.find((t) => MediaRecorder.isTypeSupported(t)) || "";

      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };
      recorder.onstop = () => {
        stopTracksAndTimer();
        setRecording(false);
        const outMime = recorder.mimeType || "audio/webm";
        const ext = outMime.includes("mp4") ? "m4a" : "webm";
        const recordedBlob = new Blob(chunksRef.current, { type: outMime });
        if (recordedBlob.size > 0) {
          void submitAudioBlob(recordedBlob, `voice-recording.${ext}`);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start(250);
      setRecording(true);

      timerRef.current = setInterval(() => {
        setElapsedSeconds((prev) => {
          const next = prev + 1;
          if (next >= MAX_AUDIO_SECONDS) {
            if (
              mediaRecorderRef.current &&
              mediaRecorderRef.current.state !== "inactive"
            ) {
              mediaRecorderRef.current.stop();
            }
          }
          return next;
        });
      }, 1000);
    } catch {
      stopTracksAndTimer();
      setRecording(false);
      setErrorMsg(
        "Không thể truy cập micro (chưa cấp quyền hoặc không có thiết bị). Vui lòng tải lên tệp âm thanh thay thế.",
      );
    }
  };

  const handleStopRecording = () => {
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== "inactive"
    ) {
      mediaRecorderRef.current.stop();
    } else {
      stopTracksAndTimer();
      setRecording(false);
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
    if (!cleaned || !result) return;
    onUseTranscript(cleaned, result.media_id);
  };

  const trustMeta = TRUST_CLASS_LABELS.UNTRUSTED_USER_MEDIA;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Nhập lệnh bằng giọng nói (STT tiếng Việt)"
      description={`Ghi âm micro hoặc tải tệp .wav, .webm, .mp3, .m4a (tối đa ${MAX_AUDIO_SECONDS} giây / 10 MB). Lưu trữ tạm 24 giờ.`}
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
              <strong>{trustMeta.label}</strong>. Bạn phải kiểm tra và chỉnh sửa
              văn bản trước khi đưa vào chat — hệ thống KHÔNG bao giờ tự thực
              hiện thanh toán từ giọng nói.
            </p>
          </div>
        </div>

        {/* Recording & Upload Controls */}
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-subtle bg-elevated/60 p-3 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-primary">Ghi âm trực tiếp</span>
              <span className="font-mono text-secondary" aria-live="polite">
                {String(elapsedSeconds).padStart(2, "0")}s / {MAX_AUDIO_SECONDS}s
              </span>
            </div>
            {!recording ? (
              <Button
                variant="primary"
                size="md"
                className="w-full"
                onClick={() => void handleStartRecording()}
                disabled={uploading}
              >
                <Mic className="h-4 w-4" aria-hidden="true" />
                <span>Bắt đầu ghi âm</span>
              </Button>
            ) : (
              <Button
                variant="danger"
                size="md"
                className="w-full"
                onClick={handleStopRecording}
              >
                <Square className="h-4 w-4" aria-hidden="true" />
                <span>Dừng & Nhận dạng</span>
              </Button>
            )}
          </div>

          <div className="rounded-xl border border-subtle bg-elevated/60 p-3 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-primary">Tải tệp âm thanh</span>
              <span className="text-secondary">.wav, .webm, .mp3, .m4a</span>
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
              disabled={recording || uploading}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload className="h-4 w-4" aria-hidden="true" />
              <span>
                {uploading ? "Đang chuyển văn bản..." : "Chọn tệp âm thanh"}
              </span>
            </Button>
          </div>
        </div>

        {selectedFileName ? (
          <div className="text-xs text-secondary">
            Tệp đã xử lý: <span className="font-mono text-primary">{selectedFileName}</span>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        {/* STT Result + Editable Transcript */}
        {result ? (
          <div className="space-y-3 rounded-xl border border-subtle bg-surface p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="warn">
                Engine: {result.engine_mode || "mock_stt"}
              </Badge>
              {typeof result.confidence === "number" ? (
                <Badge
                  variant={result.confidence >= 0.75 ? "pass" : "warn"}
                >
                  Độ tin cậy: {Math.round(result.confidence * 100)}%
                </Badge>
              ) : null}
              {typeof result.duration_seconds === "number" ? (
                <Badge variant="neutral">
                  Thời lượng: {result.duration_seconds.toFixed(1)}s
                </Badge>
              ) : null}
              <Badge variant="neutral">ID: {result.media_id}</Badge>
            </div>

            {result.mismatch_flags && result.mismatch_flags.length > 0 ? (
              <div className="rounded-lg border border-amber-600/30 bg-amber-500/10 p-2.5 text-xs text-status-warn">
                {result.mismatch_flags.map((flag, idx) => (
                  <p key={idx}>{flag}</p>
                ))}
              </div>
            ) : null}

            <div className="space-y-1.5">
              <Label htmlFor="stt-transcript-editor">
                Nội dung tiếng Việt (có thể chỉnh sửa trước khi gửi):
              </Label>
              <Textarea
                id="stt-transcript-editor"
                rows={4}
                value={editedTranscript}
                onChange={(e) => setEditedTranscript(e.target.value)}
                placeholder="Kiểm tra và chỉnh sửa nội dung văn bản đã nhận dạng..."
              />
              <p className="text-[11px] text-secondary">
                Hết hạn tự động: {formatDateTimeVN(result.expires_at)}
              </p>
            </div>
          </div>
        ) : null}

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-2 border-t border-subtle pt-3">
          <Button variant="outline" size="md" onClick={onClose}>
            Hủy
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={!result || !editedTranscript.trim() || uploading}
            onClick={handleConfirmUse}
          >
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            <span>Gửi vào chat</span>
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
