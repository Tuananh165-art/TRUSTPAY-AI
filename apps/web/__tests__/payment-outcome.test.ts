import { describe, expect, it } from "vitest";
import { paymentOutcome } from "../src/lib/payment-outcome";

describe("payment outcome", () => {
  it("does not treat an UNKNOWN server response as settled", () => {
    expect(paymentOutcome({ state: "UNKNOWN", receipt_ref: null })).toEqual({
      settled: false,
      message: "Chưa đối soát được thanh toán.",
    });
  });

  it("reports canonical PAID with its receipt", () => {
    expect(paymentOutcome({ state: "PAID", receipt_ref: "demo-01" })).toEqual({
      settled: true,
      message: "Đã đối soát thanh toán. Biên lai: demo-01.",
    });
  });

  it("reports canonical PAID without inventing a receipt", () => {
    expect(paymentOutcome({ state: "PAID", receipt_ref: null })).toEqual({
      settled: true,
      message: "Đã đối soát thanh toán.",
    });
  });
});
