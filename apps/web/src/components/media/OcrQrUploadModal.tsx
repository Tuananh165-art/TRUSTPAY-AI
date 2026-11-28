"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  QrCode,
  ShieldAlert,
  Upload,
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

// Minimal valid 1x1 transparent PNG so QR payload preview testing works even without choosing an image file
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

interface OCRData {
  engine_mode?: string;
  merchant_name?: string | null;
  amount_vnd?: number | null;
  order_ref?: string | null;
  invoice_date?: string | null;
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

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) {
      setSelectedFile(null);
      setQrPayloadInput("");
      setUploading(false);
      setErrorMsg(null);
      setResult(null);
      setMerchantName("");
      setAmountVndStr("");
      setOrderRef("");
      setInvoiceDate("");
    } else {
      setExpectedAmtInput(
        expectedAmountVnd !== undefined ? String(expectedAmountVnd) : "",
      );
      setExpectedMerchantInput(expectedMerchant || "");
    }
  }, [open, expectedAmountVnd, expectedMerchant]);

  const parsedExpectedAmt = useMemo(() => {
    const trimmed = expectedAmtInput.replace(/[^\d]/g, "");
    if (!trimmed) return undefined;
    const val = Number.parseInt(trimmed, 10);
    return Number.isSafeInteger(val) && val >= 0 ? val : undefined;
  }, [expectedAmtInput]);

  const handleAnalyze = async (fileOverride?: File) => {
    if (!token) {
      setErrorMsg("Vui lòng đăng nhập phiên demo trước khi tải ảnh.");
      return;
    }

    const fileToSend = fileOverride ?? selectedFile;
    const trimmedQr = qrPayloadInput.trim();
    if (!fileToSend && !trimmedQr) {
      setErrorMsg("Vui lòng chọn ảnh hóa đơn/QR hoặc nhập chuỗi payload VietQR để kiểm tra.");
      return;
    }

    if (fileToSend && fileToSend.size > MAX_UPLOAD_BYTES) {
      setErrorMsg("Kích thước ảnh vượt quá giới hạn 10 MB.");
      return;
    }

    setErrorMsg(null);
    setUploading(true);

    try {
      const blobToUpload =
        fileToSend ||
        new Blob([MINIMAL_1X1_PNG_BYTES], { type: "image/png" });
      const res = (await uploadImage(token, blobToUpload, {
        filename: fileToSend?.name || "vietqr-preview.png",
        parseQr: true,
        qrPayloadOverride: trimmedQr || undefined,
        expectedAmountVnd: parsedExpectedAmt,
        expectedMerchant: expectedMerchantInput.trim() || undefined,
      })) as Omit<MediaExtractionResult, "ocr" | "vietqr"> & {
        raw_snippet?: string | null;
        ocr?: OCRData | null;
        vietqr?: VietQRData | null;
        demo_label?: string | null;
      };

      setResult(res);

      const getFieldVal = (name: string) =>
        res.extracted_fields.find((f) => f.field_name === name)?.value;

      const nextMerchant =
        res.ocr?.merchant_name ||
        res.vietqr?.merchant_name ||
        getFieldVal("merchant_name") ||
        getFieldVal("qr_merchant_name") ||
        "";
      const nextAmount =
        res.vietqr?.amount_vnd ??
        res.ocr?.amount_vnd ??
        (getFieldVal("amount_vnd")
          ? Number.parseInt(getFieldVal("amount_vnd") || "", 10)
          : undefined);
      const nextOrderRef =
        res.ocr?.order_ref ||
        res.vietqr?.order_ref ||
        getFieldVal("order_ref") ||
        getFieldVal("qr_order_ref") ||
        "";
      const nextDate =
        res.ocr?.invoice_date || getFieldVal("invoice_date") || "";

      setMerchantName(nextMerchant);
      setAmountVndStr(
        nextAmount !== undefined && Number.isFinite(nextAmount)
          ? String(nextAmount)
          : "",
      );
      setOrderRef(nextOrderRef);
      setInvoiceDate(nextDate);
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
    const warnings = new Set<string>(result?.mismatch_flags || []);

    const editedAmt = amountVndStr.trim()
      ? Number.parseInt(amountVndStr.replace(/[^\d]/g, ""), 10)
      : undefined;

    if (
      parsedExpectedAmt !== undefined &&
      editedAmt !== undefined &&
      Number.isFinite(editedAmt) &&
      editedAmt !== parsedExpectedAmt
    ) {
      warnings.add(
        `Cảnh báo lệch số tiền: Trích xuất ${formatVnd(editedAmt)} khác với số tiền dự kiến ${formatVnd(parsedExpectedAmt)}.`,
      );
    }

    if (
      result?.ocr?.amount_vnd != null &&
      result?.vietqr?.detected &&
      result.vietqr.amount_vnd != null &&
      result.ocr.amount_vnd !== result.vietqr.amount_vnd
    ) {
      warnings.add(
        `Cảnh báo lệch OCR vs VietQR: Hóa đơn ghi ${formatVnd(result.ocr.amount_vnd)} nhưng mã QR ghi ${formatVnd(result.vietqr.amount_vnd)}.`,
      );
    }

    const expMerchant = expectedMerchantInput.trim();
    if (expMerchant && merchantName.trim()) {
      const a = foldVietnamese(expMerchant);
      const b = foldVietnamese(merchantName);
      if (!a.includes(b) && !b.includes(a)) {
        warnings.add(
          `Cảnh báo lệch merchant: "${merchantName.trim()}" không khớp với "${expMerchant}".`,
        );
      }
    }

    return Array.from(warnings);
  }, [result, amountVndStr, parsedExpectedAmt, expectedMerchantInput, merchantName]);

  const handleConfirmUse = () => {
    if (!result) return;
    const cleanAmt = amountVndStr.replace(/[^\d]/g, "");
    const amtInt = cleanAmt ? Number.parseInt(cleanAmt, 10) : null;
    const summaryParts = [
      merchantName ? `Cửa hàng: ${merchantName}` : null,
      amtInt !== null && Number.isFinite(amtInt)
        ? `Số tiền: ${formatVnd(amtInt)}`
        : null,
      orderRef ? `Mã đơn: ${orderRef}` : null,
      invoiceDate ? `Ngày: ${invoiceDate}` : null,
    ].filter(Boolean);

    const summary =
      summaryParts.length > 0
        ? `Thông tin hóa đơn/VietQR đã rà soát — ${summaryParts.join(" · ")}`
        : `Đã rà soát tệp media ${result.media_id}`;

    onUseExtracted(summary, {
      media_id: result.media_id,
      merchant_name: merchantName.trim() || null,
      amount_vnd: amtInt,
      order_ref: orderRef.trim() || null,
      invoice_date: invoiceDate.trim() || null,
      vietqr: result.vietqr || null,
      mismatch_warnings: liveMismatchWarnings,
    });
  };

  const trustMeta = TRUST_CLASS_LABELS.UNTRUSTED_USER_MEDIA;
  const vietqr = result?.vietqr;
  const rawSnippet = result?.raw_snippet || result?.ocr?.raw_snippet;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Tải ảnh Hóa đơn (OCR) & Giải mã VietQR (EMVCo)"
      description="Trích xuất trường hóa đơn tiếng Việt và kiểm tra CRC-16/CCITT-FALSE mã VietQR. Lưu trữ tạm tối đa 24 giờ."
      maxWidthClass="max-w-2xl"
    >
      <div className="space-y-4">
        {/* Safety Notice */}
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-600/30 bg-amber-500/10 p-3 text-xs">
          <ShieldAlert
            className="h-4 w-4 shrink-0 text-status-warn mt-0.5"
            aria-hidden="true"
          />
          <div className="space-y-1">
            <p className="font-semibold text-status-warn">
              Dữ liệu OCR / QR không đáng tin cậy mặc định (T06)
            </p>
            <p className="text-secondary">
              Nhãn nguồn: <strong>{trustMeta.label}</strong>. Hệ thống KHÔNG tự
              mở URL trong mã QR và KHÔNG tự động tạo giao dịch thanh toán.
            </p>
          </div>
        </div>

        {/* Upload + Expected Comparison Controls */}
        <div className="space-y-3 rounded-xl border border-subtle bg-elevated/50 p-3.5">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="ocr-expected-amount">
                Số tiền dự kiến (VND, tùy chọn để đối chiếu lệch)
              </Label>
              <Input
                id="ocr-expected-amount"
                inputMode="numeric"
                placeholder="Ví dụ: 1230000"
                value={expectedAmtInput}
                onChange={(e) => setExpectedAmtInput(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ocr-expected-merchant">
                Tên cửa hàng dự kiến (tùy chọn)
              </Label>
              <Input
                id="ocr-expected-merchant"
                placeholder="Ví dụ: TechVN Gear Shop"
                value={expectedMerchantInput}
                onChange={(e) => setExpectedMerchantInput(e.target.value)}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="qr-payload-test-input">
              Chuỗi payload VietQR EMVCo kiểm thử (tùy chọn)
            </Label>
            <Input
              id="qr-payload-test-input"
              placeholder="00020101021238570010A00000072701270006970436011110123456780208QRIBFTTA530370454071230000..."
              value={qrPayloadInput}
              onChange={(e) => setQrPayloadInput(e.target.value)}
              className="font-mono text-xs"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex items-center gap-2">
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
              <Button
                variant="outline"
                size="md"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload className="h-4 w-4" aria-hidden="true" />
                <span>
                  {selectedFile ? selectedFile.name : "Chọn ảnh (.png, .jpg, .webp)"}
                </span>
              </Button>
            </div>
            <Button
              variant="primary"
              size="md"
              loading={uploading}
              disabled={uploading || (!selectedFile && !qrPayloadInput.trim())}
              onClick={() => void handleAnalyze()}
            >
              <Camera className="h-4 w-4" aria-hidden="true" />
              <span>Phân tích OCR & VietQR</span>
            </Button>
          </div>
        </div>

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        {result ? (
          <div className="space-y-4">
            {/* Prominent Mismatch Warning Banner */}
            {liveMismatchWarnings.length > 0 ? (
              <div
                role="alert"
                className="rounded-xl border-2 border-red-600/50 bg-red-500/10 p-3.5 space-y-1.5 text-xs text-status-danger"
              >
                <div className="flex items-center gap-2 font-bold">
                  <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>
                    Cảnh báo lệch số tiền / merchant hoặc lỗi mã VietQR
                  </span>
                </div>
                <ul className="list-disc pl-5 space-y-1">
                  {liveMismatchWarnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {/* Original Snippet + Per-field Confidence */}
            <div className="rounded-xl border border-subtle bg-surface p-3.5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="warn">
                    OCR Engine: {result.engine_mode || result.ocr?.engine_mode || "mock_ocr"}
                  </Badge>
                  <Badge variant="neutral">Media: {result.media_id}</Badge>
                </div>
                <span className="text-[11px] text-secondary">
                  Hết hạn: {formatDateTimeVN(result.expires_at)}
                </span>
              </div>

              {rawSnippet ? (
                <div className="space-y-1">
                  <div className="text-xs font-medium text-secondary">
                    Đoạn văn bản gốc từ hóa đơn:
                  </div>
                  <pre className="whitespace-pre-wrap rounded-lg border border-subtle bg-elevated p-2.5 font-mono text-xs text-primary">
                    {rawSnippet}
                  </pre>
                </div>
              ) : null}

              {/* Per-field Confidence Pills */}
              {result.extracted_fields.length > 0 ? (
                <div className="space-y-1.5">
                  <div className="text-xs font-medium text-secondary">
                    Độ tin cậy từng trường trích xuất:
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {result.extracted_fields.map((f, idx) => {
                      const pct = Math.round(f.confidence * 100);
                      const low = f.confidence < 0.75;
                      return (
                        <Badge
                          key={`${f.field_name}-${idx}`}
                          variant={low ? "warn" : "pass"}
                        >
                          {f.field_name}: {pct}%{low ? " (Tin cậy thấp)" : ""}
                        </Badge>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {/* Editable Extracted Fields */}
              <div className="grid gap-3 sm:grid-cols-2 pt-1">
                <div className="space-y-1">
                  <Label htmlFor="ocr-edit-merchant">Tên cửa hàng (merchant_name)</Label>
                  <Input
                    id="ocr-edit-merchant"
                    value={merchantName}
                    onChange={(e) => setMerchantName(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="ocr-edit-amount">Số tiền VND (amount_vnd)</Label>
                  <Input
                    id="ocr-edit-amount"
                    inputMode="numeric"
                    value={amountVndStr}
                    onChange={(e) => setAmountVndStr(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="ocr-edit-order-ref">Mã đơn hàng (order_ref)</Label>
                  <Input
                    id="ocr-edit-order-ref"
                    value={orderRef}
                    onChange={(e) => setOrderRef(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="ocr-edit-date">Ngày hóa đơn (invoice_date)</Label>
                  <Input
                    id="ocr-edit-date"
                    value={invoiceDate}
                    onChange={(e) => setInvoiceDate(e.target.value)}
                  />
                </div>
              </div>
            </div>

            {/* VietQR EMVCo Details */}
            {vietqr && vietqr.detected ? (
              <div className="rounded-xl border border-subtle bg-elevated/40 p-3.5 space-y-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-primary">
                    <QrCode className="h-4 w-4 text-trust" aria-hidden="true" />
                    <span>Chi tiết phân tích VietQR EMVCo</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="warn">
                      {result.demo_label || vietqr.demo_label || "DEMO VietQR"}
                    </Badge>
                    <Badge variant={vietqr.crc_valid ? "pass" : "danger"}>
                      CRC-16:{" "}
                      {vietqr.crc_valid ? "Hợp lệ" : "Không hợp lệ"}
                    </Badge>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <span className="text-secondary">Loại QR:</span>{" "}
                    <span className="font-medium text-primary">
                      {vietqr.qr_kind === "dynamic"
                        ? "QR Động (Tag 01 = 12)"
                        : vietqr.qr_kind === "static"
                          ? "QR Tĩnh (Tag 01 = 11)"
                          : "Không xác định"}
                    </span>
                  </div>
                  <div>
                    <span className="text-secondary">NAPAS AID:</span>{" "}
                    <span className="font-mono text-primary">
                      {vietqr.napas_aid || "—"}
                    </span>
                  </div>
                  <div>
                    <span className="text-secondary">Ngân hàng BIN / TK:</span>{" "}
                    <span className="font-mono text-primary">
                      {vietqr.bank_bin || "—"} ·{" "}
                      {vietqr.masked_beneficiary_account || "—"}
                    </span>
                  </div>
                  <div>
                    <span className="text-secondary">Tiền tệ (Tag 53):</span>{" "}
                    <span className="font-medium text-primary">
                      {vietqr.currency_code || "—"}{" "}
                      {vietqr.is_vnd_currency ? "(VND)" : ""}
                    </span>
                  </div>
                  <div>
                    <span className="text-secondary">Số tiền QR (Tag 54):</span>{" "}
                    <span className="font-semibold text-trust">
                      {vietqr.amount_vnd != null
                        ? formatVnd(vietqr.amount_vnd)
                        : "Không có"}
                    </span>
                  </div>
                  <div>
                    <span className="text-secondary">CRC nhận / kỳ vọng:</span>{" "}
                    <span className="font-mono text-primary">
                      {vietqr.provided_crc || "—"} / {vietqr.expected_crc || "—"}
                    </span>
                  </div>
                </div>

                {vietqr.raw_tags && Object.keys(vietqr.raw_tags).length > 0 ? (
                  <details className="rounded-lg border border-subtle bg-surface p-2">
                    <summary className="cursor-pointer font-medium text-secondary hover:text-primary">
                      Xem các tag EMVCo TLV đã giải mã ({Object.keys(vietqr.raw_tags).length} tag)
                    </summary>
                    <div className="mt-2 grid gap-1 font-mono text-[11px]">
                      {Object.entries(vietqr.raw_tags).map(([tag, val]) => (
                        <div key={tag} className="flex gap-2 border-b border-subtle/50 pb-0.5">
                          <span className="font-semibold text-trust w-10">[{tag}]</span>
                          <span className="break-all text-primary">{val}</span>
                        </div>
                      ))}
                    </div>
                  </details>
                ) : null}
              </div>
            ) : null}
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
            disabled={!result || uploading}
            onClick={handleConfirmUse}
          >
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            <span>Dùng dữ liệu đã rà soát vào chat</span>
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
