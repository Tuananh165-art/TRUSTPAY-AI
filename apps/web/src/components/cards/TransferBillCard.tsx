"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  Building2,
  CreditCard,
  Plus,
  Trash2,
  UserCheck,
  Wallet,
  X,
} from "lucide-react";
import { formatVnd } from "@/lib/format";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";

export interface TransferRecipient {
  id: string;
  name: string;
  bank?: string;
  account?: string;
  amount: number;
  note?: string;
}

export interface TransferBillCardProps {
  title?: string;
  initialRecipients: TransferRecipient[];
  sourceAccountName?: string;
  availableBalanceVnd?: number;
  onConfirm: (recipients: TransferRecipient[], totalVnd: number) => void;
  onCancel: () => void;
}

export function TransferBillCard({
  title = "HÓA ĐƠN CHUYỂN TIỀN (XEM TRƯỚC)",
  initialRecipients,
  sourceAccountName,
  availableBalanceVnd,
  onConfirm,
  onCancel,
}: TransferBillCardProps) {
  const [recipients, setRecipients] = useState<TransferRecipient[]>(
    initialRecipients,
  );

  // Compute total VND dynamically
  const totalAmountVnd = recipients.reduce((sum, r) => sum + (Number(r.amount) || 0), 0);
  const isOverBalance = availableBalanceVnd !== undefined && totalAmountVnd > availableBalanceVnd;
  const isValidAmount = Number.isSafeInteger(totalAmountVnd) && totalAmountVnd > 0 &&
    recipients.every((recipient) => Number.isSafeInteger(recipient.amount) && recipient.amount > 0);

  const handleUpdateAmount = (id: string, newAmtStr: string) => {
    const cleanNum = Number.parseInt(newAmtStr.replace(/[^\d]/g, ""), 10) || 0;
    setRecipients((prev) =>
      prev.map((r) => (r.id === id ? { ...r, amount: cleanNum } : r)),
    );
  };

  const handleUpdateName = (id: string, newName: string) => {
    setRecipients((prev) =>
      prev.map((r) => (r.id === id ? { ...r, name: newName } : r)),
    );
  };

  const handleUpdateNote = (id: string, newNote: string) => {
    setRecipients((prev) =>
      prev.map((r) => (r.id === id ? { ...r, note: newNote } : r)),
    );
  };

  const handleDeleteRecipient = (id: string) => {
    if (recipients.length <= 1) return;
    setRecipients((prev) => prev.filter((r) => r.id !== id));
  };

  const handleAddRecipient = () => {
    const nextIdx = recipients.length + 1;
    setRecipients((prev) => [
      ...prev,
      {
        id: `rec-${Date.now()}`,
        name: `Người nhận mới ${nextIdx}`,
        amount: 0,
        note: `Chuyển tiền ${nextIdx}`,
      },
    ]);
  };

  const handleConfirmPayment = () => {
    if (isOverBalance || !isValidAmount) return;
    onConfirm(recipients, totalAmountVnd);
  };

  return (
    <Card className="border-trust/40 bg-surface shadow-lg overflow-hidden">
      {/* Top Header - Sleek Emerald-Teal Vietnamese Fintech Style */}
      <div className="bg-gradient-to-r from-trust/15 via-emerald-500/10 to-surface p-4 border-b border-trust/25 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-trust text-trust-fg shadow-sm">
            <CreditCard className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h3 className="font-semibold text-sm text-primary flex items-center gap-2">
              <span>{title}</span>
              <Badge variant="pass" className="text-[10px] py-0 px-1.5 uppercase">
                Xem trước
              </Badge>
            </h3>
            <p className="text-[11px] text-secondary">
              Xem xét và chỉnh sửa thông tin. Chưa thực hiện chuyển tiền.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="text-secondary hover:text-primary transition-colors p-1 rounded"
          aria-label="Đóng hóa đơn"
        >
          <X className="h-5 w-5" aria-hidden="true" />
        </button>
      </div>

      <CardContent className="p-4 space-y-4 tabular-nums">
        {/* Source Account Info */}
        {(sourceAccountName || availableBalanceVnd !== undefined) && (
          <div className="flex items-center justify-between rounded-xl bg-elevated/70 border border-subtle p-3 text-xs">
            <div className="flex items-center gap-2">
              <Wallet className="h-4 w-4 text-trust shrink-0" aria-hidden="true" />
              <div>
                <span className="text-secondary block text-[11px]">Tài khoản hiện tại</span>
                <span className="font-medium text-primary">{sourceAccountName}</span>
              </div>
            </div>
            {availableBalanceVnd !== undefined && (
              <div className="text-right">
                <span className="text-secondary block text-[11px]">Số dư khả dụng</span>
                <span className="font-bold text-trust">{formatVnd(availableBalanceVnd)}</span>
              </div>
            )}
          </div>
        )}

        {/* Recipients List Section */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-primary flex items-center gap-1.5">
              <UserCheck className="h-4 w-4 text-trust" aria-hidden="true" />
              <span>Danh sách người nhận ({recipients.length})</span>
            </span>
            <span className="text-secondary text-[11px]">Có thể chỉnh sửa tên &amp; số tiền</span>
          </div>

          <div className="space-y-2">
            {recipients.map((rec, index) => (
              <div
                key={rec.id}
                className="rounded-xl border border-subtle bg-surface p-3 space-y-2 hover:border-trust/40 transition-colors"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 flex-1">
                    <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-trust/15 text-trust font-bold text-xs shrink-0">
                      {index + 1}
                    </div>
                    <div className="flex-1 space-y-1">
                      <Input
                        value={rec.name}
                        onChange={(e) => handleUpdateName(rec.id, e.target.value)}
                        placeholder="Tên người nhận"
                        className="h-7 text-xs font-semibold py-0 px-2"
                      />
                      {rec.bank ? (
                        <p className="text-[11px] text-secondary flex items-center gap-1 pl-1">
                          <Building2 className="h-3 w-3" aria-hidden="true" />
                          <span>{rec.bank} {rec.account ? `· ${rec.account}` : ""}</span>
                        </p>
                      ) : null}
                    </div>
                  </div>

                  {/* Amount Editor */}
                  <div className="w-32 shrink-0">
                    <div className="relative">
                      <Input
                        value={rec.amount ? rec.amount.toLocaleString("vi-VN") : "0"}
                        onChange={(e) => handleUpdateAmount(rec.id, e.target.value)}
                        className="h-8 text-right font-bold text-trust text-xs pr-7"
                      />
                      <span className="absolute right-2 top-2 text-xs font-medium text-secondary pointer-events-none">
                        ₫
                      </span>
                    </div>
                  </div>

                  {recipients.length > 1 ? (
                    <button
                      type="button"
                      onClick={() => handleDeleteRecipient(rec.id)}
                      className="text-secondary hover:text-status-danger p-1 transition-colors"
                      title="Xóa người nhận này"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  ) : null}
                </div>

                {/* Transfer Note */}
                <div className="flex items-center gap-2 pl-9">
                  <span className="text-[11px] text-secondary shrink-0">Lời nhắn:</span>
                  <Input
                    value={rec.note || ""}
                    onChange={(e) => handleUpdateNote(rec.id, e.target.value)}
                    placeholder="Nội dung chuyển tiền..."
                    className="h-6 text-[11px] py-0 px-2 flex-1 bg-transparent"
                  />
                </div>
              </div>
            ))}
          </div>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleAddRecipient}
            className="w-full border-dashed text-secondary hover:text-primary gap-1.5"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Thêm người nhận vào danh sách chuyển tiền</span>
          </Button>
        </div>

        {/* Bill Total & Breakdown */}
        <div className="rounded-xl border border-trust/30 bg-trust/5 p-3.5 space-y-2 text-xs">
          <div className="flex justify-between text-secondary">
            <span>Số người nhận</span>
            <span className="font-medium text-primary">{recipients.length} người nhận</span>
          </div>
          <div className="flex justify-between text-secondary">
            <span>Phí chuyển tiền</span>
            <span>Chưa xác định</span>
          </div>
          <div className="flex justify-between items-center pt-2 border-t border-subtle">
            <span className="font-bold text-sm text-primary">TỔNG TIỀN DỰ KIẾN:</span>
            <span className="font-black text-lg text-trust tracking-tight">
              {formatVnd(totalAmountVnd)}
            </span>
          </div>
        </div>

        {/* Balance Warning if over */}
        {isOverBalance && availableBalanceVnd !== undefined ? (
          <div className="flex items-center gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-2.5 text-xs text-status-danger font-medium">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              Tổng số tiền ({formatVnd(totalAmountVnd)}) vượt quá số dư khả dụng ({formatVnd(availableBalanceVnd)}).
            </span>
          </div>
        ) : null}

        {/* Confirming edits does not execute or approve a payment. */}
        <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-subtle">
          <Button variant="outline" size="md" onClick={onCancel}>
            Hủy bỏ
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={isOverBalance || !isValidAmount}
            onClick={handleConfirmPayment}
            className="gap-2 shadow-sm"
          >
            <span>Xác nhận nội dung ({formatVnd(totalAmountVnd)})</span>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
