"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, CalendarCheck2, CheckCircle2, RefreshCw } from "lucide-react";
import {
  ApiClientError,
  confirmTask,
  getReminders,
  getTasks,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatDateTimeVN } from "@/lib/format";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const TASK_STATUS_LABELS: Record<string, string> = {
  DRAFT: "Bản nháp",
  CONFIRMED: "Đã xác nhận",
  COMPLETED: "Hoàn thành",
  CANCELLED: "Đã hủy",
};

const REMINDER_STATUS_LABELS: Record<string, string> = {
  SCHEDULED: "Đã lên lịch",
  SENT: "Đã nhắc",
  CANCELLED: "Đã hủy",
};

export function PersonalPanel() {
  const { token, user } = useAuth();
  const queryClient = useQueryClient();
  const [confirmError, setConfirmError] = useState<string | null>(null);

  const tasksQuery = useQuery({
    queryKey: ["personal", "tasks", user?.user_id],
    queryFn: () => getTasks(token!),
    enabled: Boolean(token),
  });

  const remindersQuery = useQuery({
    queryKey: ["personal", "reminders", user?.user_id],
    queryFn: () => getReminders(token!),
    enabled: Boolean(token),
  });

  const confirmMutation = useMutation({
    mutationFn: ({ taskId, version }: { taskId: string; version: number }) =>
      confirmTask(token!, taskId, version),
    onSuccess: () => {
      setConfirmError(null);
      void queryClient.invalidateQueries({ queryKey: ["personal", "tasks"] });
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setConfirmError(`${err.message} (Mã: ${err.code})`);
      } else {
        setConfirmError("Không thể xác nhận công việc.");
      }
    },
  });

  if (!token) return null;

  const tasks = tasksQuery.data?.items || [];
  const reminders = remindersQuery.data?.items || [];

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex-row items-center justify-between bg-elevated/35">
        <CardTitle className="flex items-center gap-2">
          <CalendarCheck2 className="h-4 w-4 text-trust" aria-hidden="true" />
          <span>Công việc &amp; Nhắc lịch</span>
        </CardTitle>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            void tasksQuery.refetch();
            void remindersQuery.refetch();
          }}
          aria-label="Làm mới công việc và nhắc lịch"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        {confirmError ? (
          <div
            role="alert"
            className="rounded-lg border border-red-600/30 bg-red-500/10 p-2.5 text-xs text-status-danger"
          >
            {confirmError}
          </div>
        ) : null}

        <div className="space-y-2">
          <div className="text-xs font-semibold text-secondary">
            Bản nháp công việc ({tasks.length})
          </div>
          {tasks.length === 0 ? (
            <p className="text-xs text-secondary">
              Chưa có công việc nào được tạo.
            </p>
          ) : (
            <ul className="space-y-2">
              {tasks.map((task) => {
                const isDraft = task.status === "DRAFT";
                return (
                  <li
                    key={task.task_id}
                    className="rounded-xl border border-subtle bg-elevated/45 p-2.5 space-y-2 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-medium text-primary">
                        {task.title}
                      </span>
                      <Badge variant={isDraft ? "warn" : "pass"}>
                        {TASK_STATUS_LABELS[task.status] || task.status}
                      </Badge>
                    </div>
                    <div className="text-[11px] text-secondary">
                      {task.due_at ? `Hạn: ${formatDateTimeVN(task.due_at)}` : "Chưa đặt thời gian"}
                    </div>
                    {isDraft ? (
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={
                          user?.role === "reviewer" || confirmMutation.isPending
                        }
                        loading={
                          confirmMutation.isPending &&
                          confirmMutation.variables?.taskId === task.task_id
                        }
                        onClick={() =>
                          confirmMutation.mutate({
                            taskId: task.task_id,
                            version: task.version,
                          })
                        }
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Xác nhận bản nháp</span>
                      </Button>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="space-y-2 border-t border-subtle pt-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-secondary">
            <BellRing className="h-3.5 w-3.5 text-trust" aria-hidden="true" />
            <span>Nhắc lịch cá nhân ({reminders.length})</span>
          </div>
          {reminders.length === 0 ? (
            <p className="text-xs text-secondary leading-relaxed">
              Chỉ tạo lịch nhắc khi bạn đồng ý và chọn thời điểm; thanh toán PAID
              không tự đặt lịch.
            </p>
          ) : (
            <ul className="space-y-2">
              {reminders.map((r) => (
                <li
                  key={r.reminder_id}
                  className="rounded-xl border border-subtle bg-elevated/40 p-2.5 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-primary">{r.title}</span>
                    <Badge variant="pass">
                      {REMINDER_STATUS_LABELS[r.status] || r.status}
                    </Badge>
                  </div>
                  <div className="text-[11px] text-secondary">
                    Thời điểm: {formatDateTimeVN(r.remind_at)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
