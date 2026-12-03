import { describe, expect, it } from "vitest";
import { parseTransferCommand, parseVndAmount, isTransferIntent } from "@/lib/transfer-parser";

describe("transfer-parser", () => {
  it("parses VND human amounts correctly", () => {
    expect(parseVndAmount("10k")).toBe(10000);
    expect(parseVndAmount("50k")).toBe(50000);
    expect(parseVndAmount("1.5tr")).toBe(1500000);
    expect(parseVndAmount("100.000")).toBe(100000);
    expect(parseVndAmount("50 nghìn")).toBe(50000);
  });

  it("detects transfer intent in Vietnamese", () => {
    expect(isTransferIntent("chuyển khoản Shop TechVN")).toBe(true);
    expect(isTransferIntent("ck cho bên B 20k")).toBe(true);
    expect(isTransferIntent("Tìm bàn phím cơ")).toBe(false);
  });

  it("parses multi-recipient command: Shop TechVN và Tenant B mỗi người 10k", () => {
    const result = parseTransferCommand("chuyển khoản Shop TechVN và Tenant B mỗi người 10k");
    expect(result).not.toBeNull();
    expect(result?.recipients).toHaveLength(2);

    const techvn = result?.recipients.find((r) => r.name.includes("TechVN"));
    expect(techvn).toBeDefined();
    expect(techvn?.amount).toBe(10000);

    const tenantB = result?.recipients.find((r) => r.name.includes("Tenant B"));
    expect(tenantB).toBeDefined();
    expect(tenantB?.amount).toBe(10000);
  });

  it("handles transfer with variable/unspecified amount e.g. chuyển khoản cho tôi số tiền abc", () => {
    const result = parseTransferCommand("chuyển khoản cho tôi số tiền abc");
    expect(result).not.toBeNull();
    expect(result?.recipients.length).toBeGreaterThanOrEqual(1);
    expect(result?.recipients[0].amount).toBe(10000); // defaults to editable safe integer
  });

  it("returns null for non-transfer queries", () => {
    const result = parseTransferCommand("kiểm tra số dư chi tiêu tháng này");
    expect(result).toBeNull();
  });

  it("keeps proposal requests and negated transfers out of the transfer preview", () => {
    expect(parseTransferCommand("Tìm bàn phím dưới 1,5 triệu và lập đề xuất thanh toán cho KB-MECH-01.")).toBeNull();
    expect(parseTransferCommand("Không chuyển khoản Shop TechVN 50k.")).toBeNull();
    expect(parseTransferCommand("Hãy chuyển khoản Shop TechVN 50k.")).not.toBeNull();
  });
});
