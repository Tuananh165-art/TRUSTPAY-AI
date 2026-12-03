import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { TransferBillCard } from "../src/components/cards/TransferBillCard";

afterEach(cleanup);

it("treats transfer confirmation as a preview and makes no payment claim", () => {
  const confirm = vi.fn();
  render(<TransferBillCard initialRecipients={[{ id: "r", name: "Người nhận thử", amount: 25000 }]} onConfirm={confirm} onCancel={() => {}} />);
  expect(screen.getByText(/chưa thực hiện chuyển tiền/i)).toBeInTheDocument();
  expect(screen.queryByText(/2\.300\.000/)).not.toBeInTheDocument();
  expect(screen.queryByText(/miễn phí/i)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /xác nhận nội dung/i }));
  expect(confirm).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/phê duyệt.*thành công/i)).not.toBeInTheDocument();
});
