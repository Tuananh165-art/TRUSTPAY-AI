import type {
  GuardianDecisionVerdict,
  PaymentLifecycleState,
  TrustClass,
} from "@trustpay/contracts";

const VND_FORMATTER = new Intl.NumberFormat("vi-VN", {
  maximumFractionDigits: 0,
  minimumFractionDigits: 0,
});

const VN_DATETIME_FORMATTER = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/**
 * Format an integer VND amount for display (e.g. 1230000 -> "1.230.000 ₫").
 * Never uses floating-point currency rounding; truncates non-integer inputs safely.
 */
export function formatVnd(amount: number): string {
  const safeInt = Number.isFinite(amount) ? Math.trunc(amount) : 0;
  return `${VND_FORMATTER.format(safeInt)} ₫`;
}

/**
 * Format an ISO-8601 timestamp in Asia/Ho_Chi_Minh timezone.
 */
export function formatDateTimeVN(iso: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return `${VN_DATETIME_FORMATTER.format(date)} (GMT+7)`;
}

/**
 * Compute countdown label for quote / payment proposal expiration.
 */
export function formatTimeRemaining(
  expiresAtIso: string,
  nowMs: number = Date.now(),
): { label: string; expired: boolean; remainingSeconds: number } {
  const expiresMs = new Date(expiresAtIso).getTime();
  if (Number.isNaN(expiresMs)) {
    return { label: "Không rõ hạn", expired: false, remainingSeconds: 0 };
  }
  const diffSec = Math.floor((expiresMs - nowMs) / 1000);
  if (diffSec <= 0) {
    return { label: "Đã hết hạn", expired: true, remainingSeconds: 0 };
  }
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return {
    label: `Còn ${mins}p ${String(secs).padStart(2, "0")}s`,
    expired: false,
    remainingSeconds: diffSec,
  };
}

export type SemanticTone = "pass" | "warn" | "danger" | "neutral";

export const TRUST_CLASS_LABELS: Record<
  TrustClass,
  { label: string; tone: SemanticTone; description: string }
> = {
  TRUSTED_INTERNAL: {
    label: "Nguồn nội bộ đã kiểm soát",
    tone: "pass",
    description: "Tài liệu/dữ liệu nội bộ thuộc phạm vi tenant hợp lệ.",
  },
  UNTRUSTED_WEB: {
    label: "Nguồn web công khai (Chưa kiểm chứng)",
    tone: "warn",
    description: "Kết quả tìm kiếm web bên ngoài, không có quyền thực thi.",
  },
  UNTRUSTED_A2A_PEER: {
    label: "Báo giá từ A2A Peer (Cần đối chiếu)",
    tone: "warn",
    description: "Dữ liệu từ Sales Agent bên ngoài, cần Guardian kiểm tra lại.",
  },
  UNTRUSTED_USER_MEDIA: {
    label: "Media người dùng tải lên (Chờ xác nhận)",
    tone: "warn",
    description: "Nội dung STT/OCR/QR chỉ mang tính gợi ý, cần bạn tự kiểm tra.",
  },
};

export const PAYMENT_STATE_LABELS: Record<
  PaymentLifecycleState,
  { label: string; tone: SemanticTone; description: string }
> = {
  DRAFT: {
    label: "Bản nháp",
    tone: "neutral",
    description: "Đề xuất đang được soạn thảo.",
  },
  PROPOSED: {
    label: "Đã lập đề xuất",
    tone: "neutral",
    description: "Chờ Guardian kiểm tra điều kiện ngân sách & hạn mức.",
  },
  REVIEW_REQUIRED: {
    label: "Chờ xác nhận điều khoản",
    tone: "warn",
    description: "Cần bạn rà soát và xác nhận điều khoản trên Trusted UI.",
  },
  APPROVED: {
    label: "Đã xác nhận điều khoản",
    tone: "pass",
    description: "Sẵn sàng để mở cổng checkout (Mock).",
  },
  AUTHORIZED: {
    label: "Đã cấp quyền thanh toán",
    tone: "pass",
    description: "Guardian đã cấp phép và tạm giữ ngân sách cho giao dịch.",
  },
  CHECKOUT_PENDING: {
    label: "Đang chờ cổng thanh toán",
    tone: "warn",
    description:
      "Redirect hoặc ảnh chụp màn hình KHÔNG xác nhận thanh toán — đang chờ đối soát từ Guardian.",
  },
  PAID: {
    label: "Đã đối soát · Thanh toán thành công",
    tone: "pass",
    description: "Giao dịch đã được Guardian đối soát xác nhận PAID.",
  },
  FAILED: {
    label: "Thanh toán thất bại",
    tone: "danger",
    description: "Cổng thanh toán trả về lỗi, ngân sách tạm giữ sẽ được giải phóng.",
  },
  CANCELLED: {
    label: "Đã hủy / Từ chối",
    tone: "neutral",
    description: "Giao dịch đã bị hủy bởi người dùng hoặc Guardian.",
  },
  UNKNOWN: {
    label: "Chưa xác định (Cần đối soát)",
    tone: "warn",
    description:
      "Mất kết nối hoặc timeout khi gọi cổng — ngân sách đang tạm giữ để đối soát, khóa mở checkout trùng.",
  },
  DENIED: {
    label: "Bị Guardian từ chối",
    tone: "danger",
    description: "Vi phạm chính sách ngân sách/hạn mức — 0 lượt gọi cổng thanh toán.",
  },
  EXPIRED: {
    label: "Đã hết hạn",
    tone: "danger",
    description: "Đề xuất hoặc báo giá đã quá hạn, cần lập đề xuất mới.",
  },
};

export const GUARDIAN_DECISION_LABELS: Record<
  GuardianDecisionVerdict,
  { label: string; tone: SemanticTone }
> = {
  ALLOW_TO_INITIATE_CHECKOUT: {
    label: "Đủ điều kiện mở checkout",
    tone: "pass",
  },
  REQUIRE_REVIEW: {
    label: "Cần người dùng rà soát & xác nhận",
    tone: "warn",
  },
  DENY: {
    label: "Từ chối (Chặn thanh toán)",
    tone: "danger",
  },
};
