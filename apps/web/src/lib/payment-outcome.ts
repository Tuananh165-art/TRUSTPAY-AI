export function paymentOutcome(status: {
  state: string;
  receipt_ref?: string | null;
}): { settled: boolean; message: string } {
  if (status.state !== "PAID") {
    return { settled: false, message: "Chưa đối soát được thanh toán." };
  }
  return status.receipt_ref
    ? {
        settled: true,
        message: `Đã đối soát thanh toán. Biên lai: ${status.receipt_ref}.`,
      }
    : { settled: true, message: "Đã đối soát thanh toán." };
}
