"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  QrCode,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Upload,
  Utensils,
  Video,
  VideoOff,
} from "lucide-react";
import {
  ApiClientError,
  MediaExtractionResult,
  uploadImage,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import {
  formatDateTimeVN,
  formatVnd,
  TRUST_CLASS_LABELS,
} from "@/lib/format";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input, Label } from "@/components/ui/input";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

const MINIMAL_1X1_PNG_BYTES = Uint8Array.from([
  137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 1, 0,
  0, 0, 1, 8, 6, 0, 0, 0, 31, 21, 196, 137, 0, 0, 0, 13, 73, 68, 65, 84, 120,
  156, 99, 96, 96, 96, 96, 0, 0, 0, 5, 0, 1, 165, 246, 69, 64, 0, 0, 0, 0, 73,
  69, 78, 68, 174, 66, 96, 130,
]);

interface VietQRData {
  detected?: boolean;
  valid_tlv?: boolean;
  crc_valid?: boolean;
  expected_crc?: string | null;
  provided_crc?: string | null;
  point_of_initiation?: string | null;
  qr_kind?: string;
  napas_aid?: string | null;
  is_vietqr_napas?: boolean;
  bank_bin?: string | null;
  masked_beneficiary_account?: string | null;
  service_code?: string | null;
  currency_code?: string | null;
  is_vnd_currency?: boolean;
  amount_vnd?: number | null;
  merchant_name?: string | null;
  merchant_city?: string | null;
  order_ref?: string | null;
  raw_tags?: Record<string, string>;
  warnings?: string[];
  demo_label?: string;
  engine_mode?: string;
}

export interface InvoiceItemData {
  name: string;
  quantity: number;
  unit_price_vnd?: number | null;
  line_total_vnd?: number | null;
}

interface OCRData {
  engine_mode?: string;
  image_category?: "invoice" | "general_image" | null;
  ai_description?: string | null;
  ai_assessment?: string | null;
  merchant_name?: string | null;
  merchant_address?: string | null;
  merchant_phone?: string | null;
  amount_vnd?: number | null;
  order_ref?: string | null;
  invoice_date?: string | null;
  table_number?: string | null;
  guest_count?: number | null;
  items?: InvoiceItemData[];
  raw_snippet?: string;
  mismatch_warnings?: string[];
}

export interface OcrQrUploadModalProps {
  open: boolean;
  onClose: () => void;
  expectedAmountVnd?: number;
  expectedMerchant?: string;
  onUseExtracted: (summary: string, data: Record<string, unknown>) => void;
}

function foldVietnamese(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase()
    .trim();
}

export function OcrQrUploadModal({
  open,
  onClose,
  expectedAmountVnd,
  expectedMerchant,
  onUseExtracted,
}: OcrQrUploadModalProps) {
  const { token } = useAuth();
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [qrPayloadInput, setQrPayloadInput] = useState("");
  const [expectedAmtInput, setExpectedAmtInput] = useState(
    expectedAmountVnd !== undefined ? String(expectedAmountVnd) : "",
  );
  const [expectedMerchantInput, setExpectedMerchantInput] = useState(
    expectedMerchant || "",
  );
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<
    (Omit<MediaExtractionResult, "ocr" | "vietqr"> & {
      raw_snippet?: string | null;
      ocr?: OCRData | null;
      vietqr?: VietQRData | null;
      demo_label?: string | null;
    }) | null
  >(null);

  const [merchantName, setMerchantName] = useState("");
  const [amountVndStr, setAmountVndStr] = useState("");
  const [orderRef, setOrderRef] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [tableNumber, setTableNumber] = useState("");
  const [guestCount, setGuestCount] = useState<number | null>(null);
  const [items, setItems] = useState<InvoiceItemData[]>([]);
  const [imageCategory, setImageCategory] = useState<"invoice" | "general_image" | null>(null);
  const [aiDescription, setAiDescription] = useState<string>("");
  const [aiAssessment, setAiAssessment] = useState<string>("");
  const [detectedUrl, setDetectedUrl] = useState<string | null>(null);

  // Camera Scanner states
  const [isCameraActive, setIsCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [showTestControls, setShowTestControls] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const scanLoopRef = useRef<number | null>(null);

  // Start Camera Stream
  const startCamera = async () => {
    setCameraError(null);
    try {
      if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
        setCameraError("Trình duyệt không hỗ trợ truy cập Camera trực tiếp.");
        return;
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "environment",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      mediaStreamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setIsCameraActive(true);
      startLiveBarcodeDetection();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      console.warn("Camera start failed:", msg);
      setCameraError(
        "Không thể mở camera (vui lòng cấp quyền truy cập hoặc bấm nút Tải ảnh bên cạnh).",
      );
      setIsCameraActive(false);
    }
  };

  // Stop Camera Stream
  const stopCamera = () => {
    if (scanLoopRef.current) {
      cancelAnimationFrame(scanLoopRef.current);
      scanLoopRef.current = null;
    }
    if (mediaStreamRef.current) {
      for (const track of mediaStreamRef.current.getTracks()) {
        track.stop();
      }
      mediaStreamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setIsCameraActive(false);
  };

  // Live Barcode Detection using Native Browser API if available
  const startLiveBarcodeDetection = () => {
    if (typeof window === "undefined") {
      return;
    }

    const BarcodeDetector = (
      window as typeof window & {
        BarcodeDetector?: new (options: { formats: string[] }) => {
          detect(source: HTMLVideoElement): Promise<Array<{ rawValue: string }>>;
        };
      }
    ).BarcodeDetector;
    if (!BarcodeDetector) return;

    try {
      const detector = new BarcodeDetector({
        formats: ["qr_code"],
      });

      const detectFrame = async () => {
        if (!videoRef.current || videoRef.current.readyState < 2) {
          scanLoopRef.current = requestAnimationFrame(detectFrame);
          return;
        }

        try {
          const codes = await detector.detect(videoRef.current);
          if (codes && codes.length > 0) {
            const rawValue = codes[0].rawValue;
            if (rawValue) {
              stopCamera();
              handleDetectedPayload(rawValue);
              return;
            }
          }
        } catch {
          // ignore detection frame errors
        }

        scanLoopRef.current = requestAnimationFrame(detectFrame);
      };

      scanLoopRef.current = requestAnimationFrame(detectFrame);
    } catch {
      // BarcodeDetector not supported or failed to init
    }
  };

  // Capture frame from live video and analyze via backend OCR/QR API
  const handleCaptureSnapshot = async () => {
    if (!videoRef.current || videoRef.current.videoWidth === 0) return;

    try {
      const video = videoRef.current;
      const canvas = canvasRef.current || document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      stopCamera();

      canvas.toBlob(
        (blob) => {
          if (blob) {
            void handleAnalyze(blob, "camera-snapshot.png");
          }
        },
        "image/png",
        0.95,
      );
    } catch (err) {
      setErrorMsg("Không thể chụp hình từ camera: " + String(err));
    }
  };

  // Open/Close Lifecycle
  useEffect(() => {
    if (open) {
      void startCamera();
      setExpectedAmtInput(
        expectedAmountVnd !== undefined ? String(expectedAmountVnd) : "",
      );
      setExpectedMerchantInput(expectedMerchant || "");
    } else {
      stopCamera();
      setSelectedFile(null);
      setQrPayloadInput("");
      setUploading(false);
      setErrorMsg(null);
      setResult(null);
      setMerchantName("");
      setAmountVndStr("");
      setOrderRef("");
      setInvoiceDate("");
      setTableNumber("");
      setGuestCount(null);
      setItems([]);
      setImageCategory(null);
      setAiDescription("");
      setAiAssessment("");
      setDetectedUrl(null);
      setShowTestControls(false);
    }
    return () => {
      stopCamera();
    };
  }, [open, expectedAmountVnd, expectedMerchant]);

  const parsedExpectedAmt = useMemo(() => {
    const trimmed = expectedAmtInput.replace(/[^\d]/g, "");
    if (!trimmed) return undefined;
    const val = Number.parseInt(trimmed, 10);
    return Number.isSafeInteger(val) && val >= 0 ? val : undefined;
  }, [expectedAmtInput]);

  // Handle QR payload detected directly
  const handleDetectedPayload = (payload: string) => {
    const trimmed = payload.trim();
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
      setDetectedUrl(trimmed);
      setResult({
        media_id: `qr-url-${Date.now()}`,
        media_type: "image",
        trust_class: "UNTRUSTED_USER_MEDIA",
        mime_type: "image/png",
        byte_size: 0,
        requires_user_review: false,
        raw_snippet: `QR Link: ${trimmed}`,
        extracted_fields: [],
        expires_at: new Date(Date.now() + 86400000).toISOString(),
      });
      return;
    }

    setQrPayloadInput(trimmed);
    const mockBlob = new Blob([MINIMAL_1X1_PNG_BYTES], { type: "image/png" });
    void handleAnalyze(mockBlob, "qr-payload.png", trimmed);
  };

  const handleAnalyze = async (
    fileToUpload?: Blob | File,
    overrideFilename?: string,
    overrideQrPayload?: string,
  ) => {
    if (!token) {
      setErrorMsg("Vui lòng đăng nhập phiên demo trước khi tải ảnh.");
      return;
    }

    const targetPayload = overrideQrPayload || qrPayloadInput.trim();
    let blob: Blob | undefined = fileToUpload || selectedFile || undefined;
    let filename =
      overrideFilename ||
      (fileToUpload instanceof File ? fileToUpload.name : undefined) ||
      selectedFile?.name ||
      "uploaded-invoice.png";

    if (!blob && targetPayload) {
      blob = new Blob([MINIMAL_1X1_PNG_BYTES], { type: "image/png" });
      filename = "qr-payload-input.png";
    }

    if (!blob) {
      setErrorMsg("Vui lòng chụp ảnh từ camera, chọn ảnh từ máy, hoặc dán chuỗi VietQR.");
      return;
    }

    setErrorMsg(null);
    setUploading(true);
    stopCamera();

    try {
      const res = await uploadImage(token, blob, {
        filename,
        qrOnly: !fileToUpload && !selectedFile && Boolean(targetPayload),
        qrPayloadOverride: targetPayload || undefined,
        expectedAmountVnd:
          parsedExpectedAmt !== undefined ? parsedExpectedAmt : undefined,
        expectedMerchant: expectedMerchantInput.trim() || undefined,
      });

      setResult(res);

      const nextMerchant =
        res.vietqr?.merchant_name ||
        res.ocr?.merchant_name ||
        expectedMerchantInput.trim() ||
        "";
      const nextAmount =
        res.vietqr?.amount_vnd ?? res.ocr?.amount_vnd ?? parsedExpectedAmt ?? null;
      const nextOrderRef = res.vietqr?.order_ref || res.ocr?.order_ref || "";
      const nextDate = res.ocr?.invoice_date || "";
      const nextTable = res.ocr?.table_number || "";
      const nextGuests = typeof res.ocr?.guest_count === "number" ? res.ocr.guest_count : null;
      const nextItems = Array.isArray(res.ocr?.items) ? (res.ocr.items as InvoiceItemData[]) : [];

      setMerchantName(String(nextMerchant || ""));
      setAmountVndStr(
        nextAmount !== null && Number.isFinite(nextAmount)
          ? String(nextAmount)
          : "",
      );
      setOrderRef(String(nextOrderRef || ""));
      setInvoiceDate(String(nextDate || ""));
      setTableNumber(String(nextTable || ""));
      setGuestCount(nextGuests);
      setItems(nextItems);

      const isGen = !res.vietqr?.detected && (
        res.image_category === "general_image" ||
        res.ocr?.image_category === "general_image" ||
        (nextAmount === null && nextItems.length === 0 && !nextMerchant)
      );
      setImageCategory(isGen ? "general_image" : "invoice");
      setAiDescription(
        String(res.ai_description || res.ocr?.ai_description || (isGen ? res.raw_snippet || "" : "")),
      );
      setAiAssessment(
        String(res.ai_assessment || res.ocr?.ai_assessment || ""),
      );

      // Check if URL
      if (res.raw_snippet && (res.raw_snippet.startsWith("http://") || res.raw_snippet.startsWith("https://"))) {
        setDetectedUrl(res.raw_snippet);
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể phân tích ảnh hóa đơn hoặc mã VietQR.");
      }
    } finally {
      setUploading(false);
    }
  };

  const liveMismatchWarnings = useMemo(() => {
    const deduped = new Map<string, string>();
    const editedAmt = amountVndStr.trim()
      ? Number.parseInt(amountVndStr.replace(/[^\d]/g, ""), 10)
      : undefined;

    const hasLiveAmountMismatch =
      parsedExpectedAmt !== undefined &&
      editedAmt !== undefined &&
      Number.isFinite(editedAmt) &&
      editedAmt !== parsedExpectedAmt;

    const expMerchant = expectedMerchantInput.trim();
    const hasLiveMerchantMismatch = Boolean(
      expMerchant &&
        merchantName.trim() &&
        !foldVietnamese(expMerchant).includes(foldVietnamese(merchantName)) &&
        !foldVietnamese(merchantName).includes(foldVietnamese(expMerchant)),
    );

    const hasOcrQrAmountMismatch = Boolean(
      result?.ocr?.amount_vnd != null &&
        result?.vietqr?.detected &&
        result.vietqr.amount_vnd != null &&
        result.ocr.amount_vnd !== result.vietqr.amount_vnd,
    );

    if (hasLiveAmountMismatch && editedAmt !== undefined && parsedExpectedAmt !== undefined) {
      deduped.set(
        "amount",
        `Lệch số tiền: Trích xuất ${formatVnd(editedAmt)} khác với số tiền dự kiến ${formatVnd(parsedExpectedAmt)}.`,
      );
    }

    if (hasOcrQrAmountMismatch && result?.ocr?.amount_vnd != null && result?.vietqr?.amount_vnd != null) {
      deduped.set(
        "ocr_qr_amount",
        `Lệch giữa hóa đơn và VietQR: Hóa đơn ghi ${formatVnd(result.ocr.amount_vnd)} nhưng mã QR ghi ${formatVnd(result.vietqr.amount_vnd)}.`,
      );
    }

    if (hasLiveMerchantMismatch) {
      deduped.set(
        "merchant",
        `Lệch đơn vị thụ hưởng: "${merchantName.trim()}" không khớp với "${expMerchant}".`,
      );
    }

    for (const rawFlag of result?.mismatch_flags || []) {
      const cleaned = rawFlag
        .replace(/^(?:AMOUNT_MISMATCH|MERCHANT_MISMATCH|OCR_QR_AMOUNT_MISMATCH|QR_CRC_INVALID|UNVERIFIED_QR)\s*:\s*/i, "")
        .replace(/(\d),(\d{3})(?=(?:[.,]\d{3})*\s*(?:₫|đ|VND))/gi, "$1.$2")
        .trim();
      if (!cleaned) continue;

      if (/^AMOUNT_MISMATCH\b/i.test(rawFlag) || /lệch.*số tiền|số tiền.*lệch|khác.*số tiền/i.test(cleaned)) {
        if (!deduped.has("amount")) {
          deduped.set("amount", `Lệch số tiền: ${cleaned}`);
        }
        continue;
      }
      if (/^MERCHANT_MISMATCH\b/i.test(rawFlag) || /thụ hưởng|cửa hàng|merchant/i.test(cleaned)) {
        if (!deduped.has("merchant")) {
          deduped.set("merchant", `Lệch đơn vị thụ hưởng: ${cleaned}`);
        }
        continue;
      }
      if (/^OCR_QR_AMOUNT_MISMATCH\b/i.test(rawFlag)) {
        if (!deduped.has("ocr_qr_amount")) {
          deduped.set("ocr_qr_amount", cleaned);
        }
        continue;
      }
      if (!deduped.has(cleaned)) {
        deduped.set(cleaned, cleaned);
      }
    }

    return Array.from(deduped.values());
  }, [result, amountVndStr, parsedExpectedAmt, expectedMerchantInput, merchantName]);

  const handleConfirmUse = () => {
    if (!result) return;

    // Case 1: Web URL Link
    if (detectedUrl) {
      onUseExtracted(`Đã quét mã QR liên kết: ${detectedUrl}`, {
        qr_type: "url",
        url: detectedUrl,
        media_id: result.media_id,
      });
      return;
    }

    // Case 2: General Image (Not a receipt/QR)
    if (imageCategory === "general_image") {
      const desc =
        aiDescription ||
        result.ai_description ||
        result.ocr?.ai_description ||
        result.raw_snippet ||
        "Ảnh chụp thông thường";
      const assess = aiAssessment || result.ai_assessment || result.ocr?.ai_assessment || "";
      const textSummary = `Ảnh đính kèm: ${desc}${assess ? ` (Đánh giá AI: ${assess})` : ""}`;
      onUseExtracted(textSummary, {
        image_type: "general_image",
        media_id: result.media_id,
        ai_description: desc,
        ai_assessment: assess || null,
        raw_snippet: result.raw_snippet || null,
      });
      return;
    }

    // Case 3: Bank VietQR or Invoice
    const cleanAmt = amountVndStr.replace(/[^\d]/g, "");
    const amtInt = cleanAmt ? Number.parseInt(cleanAmt, 10) : null;
    const summaryParts = [
      merchantName ? `Cửa hàng: ${merchantName}` : null,
      tableNumber ? `Bàn: ${tableNumber}` : null,
      guestCount ? `Số khách: ${guestCount}` : null,
      amtInt !== null && Number.isFinite(amtInt) ? `Số tiền: ${formatVnd(amtInt)}` : null,
      items.length > 0 ? `${items.length} món ăn` : null,
      orderRef ? `Mã đơn: ${orderRef}` : null,
      invoiceDate ? `Ngày: ${invoiceDate}` : null,
    ].filter(Boolean);

    const summary =
      summaryParts.length > 0
        ? `Thông tin hóa đơn/VietQR đã rà soát — ${summaryParts.join(" · ")}`
        : `Đã rà soát tệp media ${result.media_id}`;

    onUseExtracted(summary, {
      qr_type: result.vietqr?.detected ? "vietqr" : "invoice",
      media_id: result.media_id,
      merchant_name: merchantName.trim() || null,
      amount_vnd: amtInt,
      order_ref: orderRef.trim() || null,
      invoice_date: invoiceDate.trim() || null,
      table_number: tableNumber.trim() || null,
      guest_count: guestCount,
      items: items.length > 0 ? items : null,
      vietqr: result.vietqr || null,
      mismatch_warnings: liveMismatchWarnings,
    });
  };

  const trustMeta = TRUST_CLASS_LABELS.UNTRUSTED_USER_MEDIA;
  const vietqr = result?.vietqr;
  const ocrUnavailable = result?.engine_mode === "unavailable" || result?.ocr?.engine_mode === "unavailable";

  return (
    <Dialog
      open={open}
      onClose={() => {
        stopCamera();
        onClose();
      }}
      title="Tải ảnh Hóa đơn (OCR) & Giải mã VietQR (EMVCo)"
      maxWidthClass="max-w-2xl"
    >
      <div className="space-y-4">
        {/* Hidden Canvas for Camera Frame Capture */}
        <canvas ref={canvasRef} className="hidden" />

        {/* Compact Banner */}
        <div className="flex items-center justify-between gap-2 rounded-lg border border-trust/30 bg-trust/5 px-3 py-2 text-xs text-secondary">
          <div className="flex items-center gap-1.5 text-trust font-medium">
            <QrCode className="h-4 w-4 shrink-0" />
            <span>Quét trực tiếp qua Camera hoặc Tải ảnh hóa đơn / VietQR</span>
          </div>
          <Badge variant="pass" className="text-[10px] py-0 px-1.5 uppercase">
            MoMo / Zalo Scanner
          </Badge>
        </div>

        {/* Live Camera Scanner View (MoMo / ZaloPay style) */}
        {!result && (
          <div className="relative rounded-2xl overflow-hidden bg-slate-950 border border-subtle shadow-inner">
            {/* Camera Video Stream */}
            <div className="relative w-full aspect-[4/3] sm:aspect-[16/9] flex items-center justify-center overflow-hidden bg-black">
              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                className={`w-full h-full object-cover transition-opacity duration-300 ${isCameraActive ? "opacity-100" : "opacity-0"}`}
              />

              {!isCameraActive && (
                <div className="absolute inset-0 flex flex-col items-center justify-center p-4 text-center space-y-2 bg-slate-900/90 text-slate-300">
                  <VideoOff className="h-8 w-8 text-secondary" />
                  <p className="text-xs max-w-xs text-secondary">
                    {cameraError || "Đang mở camera trực tiếp..."}
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void startCamera()}
                    className="text-xs"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>Thử bật lại Camera</span>
                  </Button>
                </div>
              )}

              {/* Viewfinder Target Reticle (MoMo style 4-corner brackets) */}
              {isCameraActive && (
                <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
                  {/* Darkened overlay outside viewfinder */}
                  <div className="relative w-56 h-56 sm:w-64 sm:h-64 rounded-2xl border-2 border-trust/60 shadow-[0_0_0_9999px_rgba(0,0,0,0.5)]">
                    {/* Corner Reticles */}
                    <div className="absolute -top-1 -left-1 w-6 h-6 border-t-4 border-l-4 border-trust rounded-tl-lg" />
                    <div className="absolute -top-1 -right-1 w-6 h-6 border-t-4 border-r-4 border-trust rounded-tr-lg" />
                    <div className="absolute -bottom-1 -left-1 w-6 h-6 border-b-4 border-l-4 border-trust rounded-bl-lg" />
                    <div className="absolute -bottom-1 -right-1 w-6 h-6 border-b-4 border-r-4 border-trust rounded-br-lg" />

                    {/* Animated Laser Scanning Line */}
                    <div className="absolute left-0 right-0 h-0.5 bg-gradient-to-r from-transparent via-red-500 to-transparent shadow-[0_0_8px_#ef4444] animate-bounce duration-1000 top-1/2" />
                  </div>
                </div>
              )}

              {/* Viewfinder Top Hint */}
              {isCameraActive && (
                <div className="absolute top-3 left-0 right-0 text-center pointer-events-none">
                  <span className="inline-block px-3 py-1 rounded-full bg-black/60 backdrop-blur-md text-white text-xs font-medium shadow-md">
                    Căn chỉnh mã VietQR hoặc hóa đơn vào giữa khung hình
                  </span>
                </div>
              )}

              {/* Floating Side Action: Upload Image from device */}
              <div className="absolute right-3 top-1/2 -translate-y-1/2 flex flex-col gap-2 z-10">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) {
                      setSelectedFile(file);
                      void handleAnalyze(file);
                    }
                    e.target.value = "";
                  }}
                  className="sr-only"
                  aria-label="Chọn ảnh hóa đơn hoặc mã VietQR"
                />
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="flex flex-col items-center justify-center h-14 w-14 rounded-2xl bg-black/70 hover:bg-black/90 backdrop-blur-md text-white border border-white/20 shadow-xl transition-transform active:scale-95"
                  title="Tải ảnh từ máy tính hoặc điện thoại"
                >
                  <Upload className="h-5 w-5 text-trust" />
                  <span className="text-[10px] font-medium mt-0.5">Tải ảnh</span>
                </button>
              </div>

              {/* Bottom Camera Action Bar */}
              {isCameraActive && (
                <div className="absolute bottom-3 inset-x-0 flex items-center justify-center gap-3 z-10 pointer-events-auto">
                  <Button
                    type="button"
                    variant="primary"
                    size="md"
                    loading={uploading}
                    disabled={uploading}
                    onClick={() => void handleCaptureSnapshot()}
                    className="shadow-2xl rounded-full px-5 py-2.5 bg-trust hover:bg-trust/90 gap-2 text-white font-medium text-xs"
                  >
                    <Camera className="h-4 w-4" />
                    <span>Chụp &amp; Quét ngay</span>
                  </Button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Collapsible Test / Manual Payload Controls (Ensures Playwright Scenario 4 & Dev testing pass) */}
        <div className="rounded-xl border border-subtle bg-elevated/40 p-3">
          <button
            type="button"
            onClick={() => setShowTestControls(!showTestControls)}
            className="flex items-center justify-between w-full text-xs font-medium text-secondary hover:text-primary transition-colors"
          >
            <span className="flex items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 text-trust" />
              <span>Dán chuỗi VietQR hoặc nhập thông tin đối chiếu (Tùy chọn)</span>
            </span>
            {showTestControls ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>

          {showTestControls && (
            <div className="space-y-3 pt-3 mt-2 border-t border-subtle">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="ocr-expected-amount" className="text-xs">
                    Số tiền dự kiến (VND)
                  </Label>
                  <Input
                    id="ocr-expected-amount"
                    inputMode="numeric"
                    placeholder="Ví dụ: 1230000"
                    value={expectedAmtInput}
                    onChange={(e) => setExpectedAmtInput(e.target.value)}
                    className="h-8 text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="ocr-expected-merchant" className="text-xs">
                    Tên cửa hàng dự kiến
                  </Label>
                  <Input
                    id="ocr-expected-merchant"
                    placeholder="Ví dụ: TechVN Gear Shop"
                    value={expectedMerchantInput}
                    onChange={(e) => setExpectedMerchantInput(e.target.value)}
                    className="h-8 text-xs"
                  />
                </div>
              </div>

              <div className="space-y-1">
                <Label htmlFor="qr-payload-test-input" className="text-xs">
                  Chuỗi payload VietQR EMVCo kiểm thử
                </Label>
                <Input
                  id="qr-payload-test-input"
                  placeholder="00020101021238570010A00000072701270006970436011110123456780208QRIBFTTA530370454071230000..."
                  value={qrPayloadInput}
                  onChange={(e) => setQrPayloadInput(e.target.value)}
                  className="font-mono text-xs h-8"
                />
              </div>

              <div className="flex justify-end pt-1">
                <Button
                  variant="primary"
                  size="sm"
                  loading={uploading}
                  disabled={uploading || (!selectedFile && !qrPayloadInput.trim())}
                  onClick={() => void handleAnalyze()}
                >
                  <Camera className="h-3.5 w-3.5" />
                  <span>Phân tích OCR &amp; VietQR</span>
                </Button>
              </div>
            </div>
          )}
        </div>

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

        {/* Result View: URL vs Bank Transfer vs Invoice */}
        {result ? (
          <div className="space-y-4 rounded-xl border border-trust/30 bg-surface p-4 animate-fade-in">
            {ocrUnavailable ? (
              <div data-testid="ocr-unavailable" role="alert" className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-primary">
                OCR is unavailable. Image content was not extracted or verified. Upload again or close.
              </div>
            ) : null}
            {(!ocrUnavailable || vietqr?.detected) && (detectedUrl ? (
              <div className="space-y-3 rounded-xl border border-trust/30 bg-trust/5 p-4 text-xs">
                <div className="flex items-center gap-2 font-bold text-sm text-primary">
                  <ExternalLink className="h-4 w-4 text-trust" aria-hidden="true" />
                  <span>Đã phát hiện liên kết trang web từ mã QR:</span>
                </div>
                <div className="rounded-lg bg-surface border border-subtle p-3 font-mono text-trust break-all">
                  {detectedUrl}
                </div>
                <p className="text-secondary text-[11px]">
                  Đây là URL chưa được xác minh, không phải mã thanh toán ngân hàng. URL chỉ được hiển thị để xem xét; hệ thống không tự mở hoặc tra cứu.
                </p>
              </div>
            ) : imageCategory === "general_image" && !vietqr?.detected ? (
              /* Case B: General Image Evaluated by AI */
              <div className="space-y-3.5 rounded-xl border border-trust/30 bg-trust/5 p-4 text-xs">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 font-bold text-sm text-primary">
                    <Sparkles className="h-4 w-4 text-trust" />
                    <span>Hình ảnh thông thường (AI đã nhận diện & đánh giá)</span>
                  </div>
                  <Badge variant="pass" className="text-[10px]">Ảnh chung</Badge>
                </div>

                <div className="space-y-2.5">
                  <div className="space-y-1">
                    <Label className="text-xs font-semibold text-secondary">Nội dung bức ảnh:</Label>
                    <div className="rounded-xl bg-surface border border-subtle p-3 text-xs text-primary leading-relaxed shadow-sm">
                      {aiDescription || result.raw_snippet || "Ảnh chụp thông thường, không chứa hóa đơn hoặc mã QR thanh toán."}
                    </div>
                  </div>

                  {aiAssessment && (
                    <div className="space-y-1">
                      <Label className="text-xs font-semibold text-secondary">Đánh giá &amp; Gợi ý của AI:</Label>
                      <div className="rounded-xl bg-surface border border-subtle p-3 text-xs text-secondary leading-relaxed shadow-sm">
                        {aiAssessment}
                      </div>
                    </div>
            )}
                </div>

                <p className="text-secondary text-[11px]">
                  Hệ thống không phát hiện mã thanh toán ngân hàng hay hóa đơn trên ảnh. Bạn có thể đưa bức ảnh này vào cuộc trò chuyện để trao đổi cùng trợ lý AI.
                </p>

                <div className="flex gap-2 justify-end pt-2 border-t border-subtle">
                  <Button
                    type="button"
                    variant="primary"
                    size="sm"
                    data-testid="ocr-use-extracted"
                    onClick={handleConfirmUse}
                  >
                    <Sparkles className="h-3 w-3" />
                    <span>Đưa ảnh và đánh giá vào trò chuyện</span>
                  </Button>
                </div>
              </div>
            ) : (
              /* Case C: VietQR / Invoice Details */
              <div className="space-y-3.5">
                {/* Mismatch Warning Banner */}
                {liveMismatchWarnings.length > 0 ? (
                  <div
                    role="alert"
                    className="rounded-xl border-2 border-red-600/50 bg-red-500/10 p-3 space-y-1 text-xs text-status-danger"
                  >
                    <div className="flex items-center gap-2 font-bold">
                      <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>Cảnh báo lệch số tiền / merchant hoặc lỗi mã VietQR</span>
                    </div>
                    <ul className="list-disc pl-5 space-y-0.5">
                      {liveMismatchWarnings.map((w, idx) => (
                        <li key={idx}>{w}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {/* Status Badges */}
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  {vietqr?.detected ? (
                    <Badge variant={vietqr.crc_valid ? "pass" : "danger"}>
                      CRC-16: {vietqr.crc_valid ? "Hợp lệ" : "Lỗi"}
                    </Badge>
                  ) : null}
                  {vietqr?.is_vietqr_napas ? (
                    <Badge variant="pass">VietQR Napas Chuẩn</Badge>
                  ) : null}
                </div>

                {/* Editable Fields (MoMo Bill style) */}
                <div className="rounded-xl border border-subtle bg-elevated/40 p-3.5 space-y-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <Label htmlFor="ocr-edit-merchant" className="text-xs font-semibold">
                        Tên Cửa hàng / Người nhận:
                      </Label>
                      <Input
                        id="ocr-edit-merchant"
                        value={merchantName}
                        onChange={(e) => setMerchantName(e.target.value)}
                        placeholder="Tên cửa hàng hoặc người nhận"
                        className="text-xs"
                      />
                    </div>

                    <div className="space-y-1">
                      <Label htmlFor="ocr-edit-amount" className="text-xs font-semibold">
                        Số tiền chuyển khoản (VND):
                      </Label>
                      <Input
                        id="ocr-edit-amount"
                        inputMode="numeric"
                        value={amountVndStr}
                        onChange={(e) => setAmountVndStr(e.target.value)}
                        placeholder="Số tiền VND"
                        className="text-xs font-bold text-trust"
                      />
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <Label htmlFor="ocr-edit-order-ref" className="text-xs">
                        Mã đơn hàng / Lời nhắn:
                      </Label>
                      <Input
                        id="ocr-edit-order-ref"
                        value={orderRef}
                        onChange={(e) => setOrderRef(e.target.value)}
                        placeholder="Mã đơn hàng hoặc lời nhắn..."
                        className="text-xs"
                      />
                    </div>
                    {invoiceDate ? (
                      <div className="space-y-1">
                        <Label htmlFor="ocr-edit-date" className="text-xs">
                          Ngày hóa đơn:
                        </Label>
                        <Input
                          id="ocr-edit-date"
                          value={invoiceDate}
                          onChange={(e) => setInvoiceDate(e.target.value)}
                          className="text-xs"
                        />
                      </div>
                    ) : null}
                  </div>

                  {/* Line Items Table if extracted from bill */}
                  {items.length > 0 && (
                    <div className="rounded-xl border border-subtle bg-surface p-3 space-y-2 mt-2">
                      <div className="flex items-center justify-between text-xs font-semibold text-primary">
                        <div className="flex items-center gap-1.5">
                          <Utensils className="h-3.5 w-3.5 text-trust" />
                          <span>Chi tiết món ăn / hàng hóa ({items.length} món):</span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {tableNumber && (
                            <Badge variant="neutral" className="text-[10px] py-0 px-1.5">
                              Bàn: {tableNumber}
                            </Badge>
                          )}
                          {guestCount && (
                            <Badge variant="neutral" className="text-[10px] py-0 px-1.5">
                              {guestCount} khách
                            </Badge>
                          )}
                        </div>
                      </div>
                      <div className="max-h-52 overflow-y-auto rounded-lg border border-subtle divide-y divide-subtle text-[11px]">
                        <div className="grid grid-cols-12 gap-1 bg-elevated/80 px-2.5 py-1.5 font-medium text-secondary sticky top-0">
                          <span className="col-span-6">Tên món</span>
                          <span className="col-span-2 text-center">SL</span>
                          <span className="col-span-4 text-right">Thành tiền</span>
                        </div>
                        {items.map((it, idx) => (
                          <div key={idx} className="grid grid-cols-12 gap-1 px-2.5 py-1.5 items-center hover:bg-elevated/40">
                            <span className="col-span-6 font-medium text-primary truncate" title={it.name}>
                              {it.name}
                            </span>
                            <span className="col-span-2 text-center text-secondary">
                              {it.quantity}
                            </span>
                            <span className="col-span-4 text-right font-semibold text-trust">
                              {it.line_total_vnd != null ? formatVnd(it.line_total_vnd) : "-"}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            ))}

            {/* Re-scan button */}
            <div className="flex justify-start">
              <button
                type="button"
                onClick={() => {
                  setResult(null);
                  void startCamera();
                }}
                className="flex items-center gap-1.5 text-xs text-secondary hover:text-primary transition-colors"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Quét lại hình ảnh / mã khác</span>
              </button>
            </div>
          </div>
        ) : null}

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-2 border-t border-subtle pt-3">
          <Button
            variant="outline"
            size="md"
            onClick={() => {
              stopCamera();
              onClose();
            }}
          >
            Đóng
          </Button>
          {result ? (
            <Button
              variant="primary"
              size="md"
              onClick={() => {
                stopCamera();
                handleConfirmUse();
                onClose();
              }}
              className="gap-1.5"
            >
              <CheckCircle2 className="h-4 w-4" />
              <span>Dùng dữ liệu đã rà soát vào chat</span>
            </Button>
          ) : null}
        </div>
      </div>
    </Dialog>
  );
}
