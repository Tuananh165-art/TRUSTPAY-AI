"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  Building2,
  CheckCircle2,
  CreditCard,
  Plus,
  Send,
  ShieldCheck,
  Trash2,
  UserCheck,
  Wallet,
  X,
} from "lucide-react";
import { formatVnd } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input, Label } from "@/components/ui/input";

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
  title = "HÓA ĐƠN CHUYỂN TIỀN (FINTECH BILL)",
  initialRecipients,
  sourceAccountName = "Minh Anh · Cá nhân (Tenant A)",
  availableBalanceVnd = 2300000,
  onConfirm,
  onCancel,
}: TransferBillCardProps) {
  const [recipients, setRecipients] = useState<TransferRecipient[]>(
    initialRecipients.length > 0
      ? initialRecipients
      : [
          {
            id: "rec-default",
            name: "Shop TechVN",
            bank: "Vietcombank (970436)",
            account: "1012345678",
            amount: 10000,
            note: "Chuyển tiền mua hàng",
          },
        ],
  );

  const [isConfirmed, setIsConfirmed] = useState(false);
  const [confirmedTime, setConfirmedTime] = useState<string | null>(null);

  // Compute total VND dynamically
  const totalAmountVnd = recipients.reduce((sum, r) => sum + (Number(r.amount) || 0), 0);
  const isOverBalance = totalAmountVnd > availableBalanceVnd;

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
        bank: "Ngân hàng đối tác",
        amount: 10000,
        note: `Chuyển tiền ${nextIdx}`,
      },
    ]);
  };

  const handleConfirmPayment = () => {
    if (isOverBalance || totalAmountVnd <= 0) return;
    setIsConfirmed(true);
    setConfirmedTime(new Date().toLocaleTimeString("vi-VN"));
    onConfirm(recipients, totalAmountVnd);
  };

  return (
    <Card className="border-trust/40 bg-gradient-to-b from-surface via-surface to-elevated/80 shadow-xl overflow-hidden animate-fade-in">
      {/* Top Header - MoMo / ZaloPay style */}
      <div className="bg-gradient-to-r from-purple-900/40 via-indigo-900/40 to-blue-900/40 p-4 border-b border-trust/30 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-trust text-trust-fg shadow-md">
            <CreditCard className="h-5 w-5" />
          </div>
          <div>
            <h3 className="font-semibold text-sm text-primary flex items-center gap-2">
              <span>{title}</span>
              <Badge variant="pass" className="text-[10px] py-0 px-1.5 uppercase">
                Giao dịch an toàn
              </Badge>
            </h3>
            <p className="text-[11px] text-secondary">
              Xem xét &amp; tùy chỉnh danh sách nhận tiền trước khi phê duyệt
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="text-secondary hover:text-primary transition-colors p-1"
          aria-label="Đóng hóa đơn"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <CardContent className="p-4 space-y-4">
        {/* Source Account Info */}
        <div className="flex items-center justify-between rounded-xl bg-elevated/70 border border-subtle p-3 text-xs">
          <div className="flex items-center gap-2">
            <Wallet className="h-4 w-4 text-trust shrink-0" />
            <div>
              <span className="text-secondary block text-[11px]">Tài khoản nguồn (Trích tiền)</span>
              <span className="font-medium text-primary">{sourceAccountName}</span>
            </div>
          </div>
          <div className="text-right">
            <span className="text-secondary block text-[11px]">Số dư khả dụng</span>
            <span className="font-bold text-trust">{formatVnd(availableBalanceVnd)}</span>
          </div>
        </div>

        {/* Recipients List Section */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-primary flex items-center gap-1.5">
              <UserCheck className="h-4 w-4 text-trust" />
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
                    <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-trust/20 text-trust font-bold text-xs shrink-0">
                      {index + 1}
                    </div>
                    <div className="flex-1 space-y-1">
                      <Input
                        value={rec.name}
                        onChange={(e) => handleUpdateName(rec.id, e.target.value)}
                        placeholder="Tên người nhận"
                        className="h-7 text-xs font-semibold py-0 px-2"
                        disabled={isConfirmed}
                      />
                      {rec.bank ? (
                        <p className="text-[11px] text-secondary flex items-center gap-1 pl-1">
                          <Building2 className="h-3 w-3" />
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
                        disabled={isConfirmed}
                      />
                      <span className="absolute right-2 top-2 text-xs font-medium text-secondary pointer-events-none">
                        ₫
                      </span>
                    </div>
                  </div>

                  {recipients.length > 1 && !isConfirmed ? (
                    <button
                      type="button"
                      onClick={() => handleDeleteRecipient(rec.id)}
                      className="text-secondary hover:text-status-danger p-1 transition-colors"
                      title="Xóa người nhận này"
                    >
                      <Trash2 className="h-4 w-4" />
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
                    disabled={isConfirmed}
                  />
                </div>
              </div>
            ))}
          </div>

          {!isConfirmed ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleAddRecipient}
              className="w-full border-dashed text-secondary hover:text-primary gap-1.5"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Thêm người nhận vào danh sách chuyển tiền</span>
            </Button>
          ) : null}
        </div>

        {/* Bill Total & Breakdown */}
        <div className="rounded-xl border border-trust/30 bg-trust/5 p-3.5 space-y-2 text-xs">
          <div className="flex justify-between text-secondary">
            <span>Số lượng giao dịch</span>
            <span className="font-medium text-primary">{recipients.length} người nhận</span>
          </div>
          <div className="flex justify-between text-secondary">
            <span>Phí chuyển tiền</span>
            <span className="font-semibold text-status-pass">Miễn phí (0 ₫)</span>
          </div>
          <div className="flex justify-between items-center pt-2 border-t border-subtle">
            <span className="font-bold text-sm text-primary">TỔNG TIỀN CHUYỂN:</span>
            <span className="font-black text-lg text-trust tracking-tight">
              {formatVnd(totalAmountVnd)}
            </span>
          </div>
        </div>

        {/* Balance Warning if over */}
        {isOverBalance ? (
          <div className="flex items-center gap-2 rounded-lg border border-red-600/30 bg-red-500/10 p-2.5 text-xs text-status-danger font-medium">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>
              Tổng số tiền ({formatVnd(totalAmountVnd)}) vượt quá số dư khả dụng ({formatVnd(availableBalanceVnd)}).
            </span>
          </div>
        ) : null}

        {/* Success Confirmation State */}
        {isConfirmed ? (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3.5 space-y-2 text-center text-xs animate-fade-in">
            <div className="flex items-center justify-center gap-2 font-bold text-emerald-600 dark:text-emerald-400 text-sm">
              <CheckCircle2 className="h-5 w-5" />
              <span>ĐÃ PHÊ DUYỆT LỆNH CHUYỂN TIỀN THÀNH CÔNG!</span>
            </div>
            <p className="text-secondary">
              Thời gian xác nhận: {confirmedTime}. Đã ghi nhận đề xuất chuyển tiền an toàn.
            </p>
          </div>
        ) : (
          /* Action Buttons */
          <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-subtle">
            <Button variant="outline" size="md" onClick={onCancel}>
              Hủy bỏ
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={isOverBalance || totalAmountVnd <= 0}
              onClick={handleConfirmPayment}
              className="gap-2 shadow-lg"
            >
              <ShieldCheck className="h-4 w-4" />
              <span>Xác nhận chuyển tiền ({formatVnd(totalAmountVnd)})</span>
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
