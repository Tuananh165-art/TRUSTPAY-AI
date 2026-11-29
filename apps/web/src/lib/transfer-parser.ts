import type { TransferRecipient } from "@/components/cards/TransferBillCard";

function foldVietnamese(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase();
}

/**
 * Parse human numbers like "10k", "50 nghìn", "1,5 triệu", "100000" into integer VND
 */
export function parseVndAmount(text: string): number | null {
  const normalized = foldVietnamese(text).trim();

  // Pattern: "10k", "10 k"
  const kMatch = normalized.match(/(\d+(?:[.,]\d+)?)\s*k\b/);
  if (kMatch) {
    const num = parseFloat(kMatch[1].replace(",", "."));
    if (!isNaN(num) && num > 0) return Math.round(num * 1000);
  }

  // Pattern: "10 nghin", "10 ngan", "10 nguyen"
  const nghinMatch = normalized.match(/(\d+(?:[.,]\d+)?)\s*(?:nghin|ngan)\b/);
  if (nghinMatch) {
    const num = parseFloat(nghinMatch[1].replace(",", "."));
    if (!isNaN(num) && num > 0) return Math.round(num * 1000);
  }

  // Pattern: "1 trieu", "1.5 tr", "1,5 tr"
  const trMatch = normalized.match(/(\d+(?:[.,]\d+)?)\s*(?:tr|trieu)\b/);
  if (trMatch) {
    const num = parseFloat(trMatch[1].replace(",", "."));
    if (!isNaN(num) && num > 0) return Math.round(num * 1000000);
  }

  // Pattern: plain digits with dots/commas e.g. "100.000", "100,000", "50000"
  const plainMatch = normalized.match(/\b(\d{1,3}(?:[.,]\d{3})+|\d{4,9})\b/);
  if (plainMatch) {
    const cleanDigits = plainMatch[1].replace(/[.,]/g, "");
    const num = parseInt(cleanDigits, 10);
    if (!isNaN(num) && num > 0) return num;
  }

  return null;
}

/**
 * Detects if the prompt contains transfer or money sending intent
 */
export function isTransferIntent(text: string): boolean {
  const norm = foldVietnamese(text);
  const transferKeywords = [
    "chuyen khoan",
    "chuyen tien",
    "gui tien",
    "banh tien",
    "ban tien",
    "ck ",
    "ck cho",
    "transfer",
    "thanh toan cho",
  ];
  return transferKeywords.some((kw) => norm.includes(kw));
}

export interface ParsedTransferBill {
  title: string;
  recipients: TransferRecipient[];
  note?: string;
}

/**
 * Intelligent parser that extracts recipients, amounts and banks from Vietnamese transfer commands
 * Example inputs:
 * - "chuyển khoản Shop TechVN và Tenant B mỗi người 10k"
 * - "chuyển khoản cho tôi số tiền abc"
 * - "ck cho Shop TechVN 50k"
 * - "chuyển tiền Tenant B 100.000đ mua hàng"
 */
export function parseTransferCommand(text: string): ParsedTransferBill | null {
  if (!isTransferIntent(text)) {
    return null;
  }

  const norm = foldVietnamese(text);

  // Check shared amount: "mỗi người 10k", "mỗi bên 50k", etc.
  let sharedAmount: number | null = null;
  const eachMatch = norm.match(/moi\s+(?:nguoi|ben|tai khoan|shop)\s+([^\s,]+(?:\s*(?:k|nghin|ngan|tr|trieu|vnd|d))?)/);
  if (eachMatch) {
    sharedAmount = parseVndAmount(eachMatch[1]);
  }

  // If no "mỗi người", check general amount in the text
  const generalAmount = sharedAmount ?? parseVndAmount(text) ?? 10000;

  const recipients: TransferRecipient[] = [];

  const hasShopTechVn = norm.includes("shop techvn") || norm.includes("techvn") || norm.includes("shop tech");
  const hasTenantB = norm.includes("tenant b") || norm.includes("hai nam") || norm.includes("ban b");
  const hasTenantA = norm.includes("tenant a") || norm.includes("minh anh");
  const hasSelf = norm.includes("cho toi") || norm.includes("vao tk toi") || norm.includes("vao vi toi");

  if (hasShopTechVn) {
    recipients.push({
      id: "rec-techvn",
      name: "Shop TechVN",
      bank: "Vietcombank (970436)",
      account: "1012345678",
      amount: sharedAmount ?? generalAmount,
      note: "Chuyển tiền mua hàng",
    });
  }

  if (hasTenantB) {
    recipients.push({
      id: "rec-tenant-b",
      name: "Tenant B (Hải Nam)",
      bank: "MB Bank (970422)",
      account: "0987654321",
      amount: sharedAmount ?? generalAmount,
      note: "Chuyển tiền theo yêu cầu",
    });
  }

  if (hasTenantA && !hasShopTechVn && !hasTenantB) {
    recipients.push({
      id: "rec-tenant-a",
      name: "Tenant A (Minh Anh)",
      bank: "Techcombank (970407)",
      account: "1903456789",
      amount: sharedAmount ?? generalAmount,
      note: "Chuyển tiền",
    });
  }

  if (hasSelf && recipients.length === 0) {
    recipients.push({
      id: "rec-self",
      name: "Tài khoản của tôi (Minh Anh)",
      bank: "Vietcombank (970436)",
      account: "1012345678",
      amount: generalAmount,
      note: "Chuyển khoản nạp tiền",
    });
  }

  // If transfer keyword was found but no known named contact matched:
  if (recipients.length === 0) {
    // Try to extract name after "cho" or "den"
    const nameMatch = text.match(/(?:cho|đến|tới)\s+([^,0-9\n]{2,30}?)(?:\s+(?:số tiền|\d|mỗi|lúc|vào)|$)/i);
    const customName = nameMatch ? nameMatch[1].trim() : "Người nhận thanh toán";

    recipients.push({
      id: `rec-${Date.now()}`,
      name: customName,
      bank: "Ngân hàng liên kết (Napas)",
      account: "1012345678",
      amount: generalAmount,
      note: "Chuyển khoản theo yêu cầu",
    });
  }

  return {
    title: recipients.length > 1 ? `HÓA ĐƠN CHUYỂN TIỀN (${recipients.length} NGƯỜI NHẬN)` : "HÓA ĐƠN CHUYỂN TIỀN (FINTECH BILL)",
    recipients,
  };
}
