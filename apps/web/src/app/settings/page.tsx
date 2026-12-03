"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Database,
  Plus,
  RefreshCw,
  Server,
  Trash2,
  UserCheck,
} from "lucide-react";
import {
  ApiClientError,
  buildAuthHeaders,
  cleanupExpiredMedia,
  createMemory,
  deleteMemory,
  getReadyz,
  listMemories,
  ReadinessStatus,
  UserMemory,
} from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import { formatDateTimeVN } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input, Label } from "@/components/ui/input";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

interface ExtendedReadiness extends ReadinessStatus {
  presence?: Record<string, boolean>;
}

export default function SettingsPage() {
  const { token, user, isAuthenticated } = useAuth();
  const queryClient = useQueryClient();

  const [memories, setMemories] = useState<UserMemory[]>([]);
  const [memoriesLoading, setMemoriesLoading] = useState(true);
  const [memKey, setMemKey] = useState("");
  const [memValue, setMemValue] = useState("");
  const [memTtlDays, setMemTtlDays] = useState("30");
  // Anti-dark-pattern: consent checkbox MUST start unchecked
  const [consentChecked, setConsentChecked] = useState(false);
  const [memBusy, setMemBusy] = useState(false);

  const [mediaBusy, setMediaBusy] = useState(false);
  const [mediaIdToDelete, setMediaIdToDelete] = useState("");
  const [readiness, setReadiness] = useState<ExtendedReadiness | null>(null);
  const [readyzLoading, setReadyzLoading] = useState(true);

  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadMemories = useCallback(async () => {
    if (!token) {
      setMemoriesLoading(false);
      return;
    }
    setMemoriesLoading(true);
    try {
      const res = await listMemories(token);
      setMemories(res.items || []);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể tải danh sách bộ nhớ người dùng.");
      }
    } finally {
      setMemoriesLoading(false);
    }
  }, [token]);

  const loadReadiness = useCallback(async () => {
    setReadyzLoading(true);
    try {
      const res = (await getReadyz()) as ExtendedReadiness;
      setReadiness(res);
    } catch {
      setReadiness(null);
    } finally {
      setReadyzLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  useEffect(() => {
    void loadReadiness();
  }, [loadReadiness]);

  const handleAddMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !consentChecked || !memKey.trim() || !memValue.trim() || memBusy) {
      return;
    }
    setMemBusy(true);
    setErrorMsg(null);
    setNoticeMsg(null);

    const ttlNum = Number.parseInt(memTtlDays, 10);
    try {
      await createMemory(token, {
        key: memKey.trim(),
        value: memValue.trim(),
        consent_granted: true,
        ttl_days: Number.isFinite(ttlNum) && ttlNum > 0 ? ttlNum : undefined,
      });
      setMemKey("");
      setMemValue("");
      setConsentChecked(false);
      setNoticeMsg("Đã lưu sở thích bộ nhớ dài hạn với sự đồng ý tường minh.");
      await queryClient.invalidateQueries({ queryKey: ["memories"] });
      await loadMemories();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể lưu bộ nhớ người dùng.");
      }
    } finally {
      setMemBusy(false);
    }
  };

  const handleDeleteMemory = async (memoryId?: string) => {
    if (!token || memBusy) return;
    setMemBusy(true);
    setErrorMsg(null);
    setNoticeMsg(null);

    try {
      await deleteMemory(token, memoryId);
      setNoticeMsg(
        memoryId
          ? `Đã xóa mục bộ nhớ ${memoryId} và vô hiệu hóa cache tức thì (T28).`
          : "Đã xóa toàn bộ bộ nhớ cá nhân và vô hiệu hóa cache tức thì (T28).",
      );
      await queryClient.invalidateQueries({ queryKey: ["memories"] });
      await loadMemories();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể xóa bộ nhớ.");
      }
    } finally {
      setMemBusy(false);
    }
  };

  const handleCleanupExpiredMedia = async () => {
    if (!token || mediaBusy) return;
    setMediaBusy(true);
    setErrorMsg(null);
    setNoticeMsg(null);

    try {
      const res = await cleanupExpiredMedia(token);
      setNoticeMsg(
        `Đã dọn dẹp ${res.purged_count} tệp media quá hạn 24 giờ khỏi kho lưu trữ.`,
      );
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể dọn dẹp media quá hạn.");
      }
    } finally {
      setMediaBusy(false);
    }
  };

  const handleDeleteMediaById = async (e: React.FormEvent) => {
    e.preventDefault();
    const target = mediaIdToDelete.trim();
    if (!token || !target || mediaBusy) return;
    setMediaBusy(true);
    setErrorMsg(null);
    setNoticeMsg(null);

    try {
      const headers: Record<string, string> = {
        Accept: "application/json",
        ...buildAuthHeaders(token, "DELETE"),
      };
      const resp = await fetch(`/api/v1/media/${encodeURIComponent(target)}`, {
        method: "DELETE",
        headers,
      });
      const data = await resp.json();
      if (!resp.ok) {
        throw new ApiClientError(resp.status, data);
      }
      setMediaIdToDelete("");
      setNoticeMsg(`Đã xóa ngay tệp media ${target} và các trường trích xuất.`);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.message} (Mã: ${err.code}, Req: ${err.request_id})`);
      } else {
        setErrorMsg("Không thể xóa tệp media.");
      }
    } finally {
      setMediaBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl p-4 md:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-bold text-primary">
            Cài đặt, Quyền riêng tư & Trạng thái Hệ thống
          </h1>
          <p className="text-xs text-secondary">
            Quản lý bộ nhớ dài hạn theo đồng thuận (opt-in), vòng đời media 24h và
            trạng thái các provider từ /api/v1/readyz.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void loadMemories();
            void loadReadiness();
          }}
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Làm mới</span>
        </Button>
      </div>

      <div aria-live="polite" className="space-y-2">
        {noticeMsg ? (
          <div className="flex items-start gap-2 rounded-xl border border-emerald-600/30 bg-emerald-500/10 p-3 text-xs text-status-pass">
            <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{noticeMsg}</span>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-600/30 bg-red-500/10 p-3 text-xs text-status-danger"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
        ) : null}
      </div>

      {/* Current Persona & Tenant Info */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <UserCheck className="h-4 w-4 text-trust" aria-hidden="true" />
            <span>Thông tin Phiên & Tenant hiện tại</span>
          </CardTitle>
        </CardHeader>
        <CardContent className="text-xs">
          {isAuthenticated && user ? (
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                <div className="text-secondary">Người dùng (user_id)</div>
                <div className="font-mono font-semibold text-primary">
                  {user.user_id}
                </div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                <div className="text-secondary">Tenant (tenant_id)</div>
                <div className="font-mono font-semibold text-primary">
                  {user.tenant_id}
                </div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                <div className="text-secondary">Vai trò (role)</div>
                <div className="font-semibold text-primary">{user.role}</div>
              </div>
              <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                <div className="text-secondary">Nguồn xác thực</div>
                <div className="font-mono text-primary">{user.auth_source}</div>
              </div>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2 text-secondary">
              <span>Bạn chưa đăng nhập phiên demo.</span>
              <Link
                href="/login"
                className="rounded-lg bg-trust px-3 py-1.5 font-medium text-trust-fg"
              >
                Đăng nhập Demo
              </Link>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Consent-Based User Memories */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Brain className="h-4 w-4 text-trust" aria-hidden="true" />
                <span>Bộ nhớ sở thích người dùng (user_memories · Opt-in)</span>
              </CardTitle>
              <CardDescription>
                Chỉ lưu khi bạn chủ động đánh dấu đồng thuận. Xóa bộ nhớ sẽ vô hiệu
                hóa cache ngay lập tức (T28).
              </CardDescription>
            </div>
            {memories.length > 0 ? (
              <Button
                variant="danger"
                size="sm"
                disabled={memBusy || !isAuthenticated}
                onClick={() => void handleDeleteMemory()}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Xóa tất cả bộ nhớ</span>
              </Button>
            ) : null}
          </div>
        </CardHeader>
        <CardContent className="space-y-4 text-xs">
          {/* Opt-in Add Form */}
          <form
            onSubmit={handleAddMemory}
            className="rounded-xl border border-subtle bg-elevated/40 p-3.5 space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="memory-key-input">Khóa sở thích (key)</Label>
                <Input
                  id="memory-key-input"
                  placeholder="Ví dụ: switch_preference"
                  value={memKey}
                  onChange={(e) => setMemKey(e.target.value)}
                  disabled={!isAuthenticated || memBusy}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="memory-value-input">Giá trị (value)</Label>
                <Input
                  id="memory-value-input"
                  placeholder="Ví dụ: Thích switch Brown êm tay, dưới 1,5tr"
                  value={memValue}
                  onChange={(e) => setMemValue(e.target.value)}
                  disabled={!isAuthenticated || memBusy}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="memory-ttl-input">Hạn lưu (ngày)</Label>
                <Input
                  id="memory-ttl-input"
                  inputMode="numeric"
                  value={memTtlDays}
                  onChange={(e) => setMemTtlDays(e.target.value)}
                  disabled={!isAuthenticated || memBusy}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={consentChecked}
                  onChange={(e) => setConsentChecked(e.target.checked)}
                  disabled={!isAuthenticated || memBusy}
                  className="h-4 w-4 rounded border-subtle accent-teal-600 focus-visible:ring-2 focus-visible:ring-focus"
                />
                <span className="text-primary font-medium">
                  Tôi đồng ý lưu sở thích này vào bộ nhớ dài hạn (opt-in)
                </span>
              </label>

              <Button
                type="submit"
                variant="primary"
                size="sm"
                loading={memBusy}
                disabled={
                  !isAuthenticated ||
                  !consentChecked ||
                  !memKey.trim() ||
                  !memValue.trim() ||
                  memBusy
                }
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Lưu bộ nhớ</span>
              </Button>
            </div>
          </form>

          {/* Memories List */}
          {memoriesLoading ? (
            <div className="h-16 animate-pulse rounded-lg bg-elevated" />
          ) : memories.length === 0 ? (
            <div className="rounded-xl border border-dashed border-subtle bg-elevated/30 p-5 text-center text-secondary">
              Chưa có mục bộ nhớ dài hạn nào được lưu cho tài khoản này.
            </div>
          ) : (
            <div className="space-y-2">
              {memories.map((mem) => (
                <div
                  key={mem.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-subtle bg-surface p-3"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono font-semibold text-primary">
                        {mem.key}
                      </span>
                      <Badge variant="trust">{mem.scope}</Badge>
                    </div>
                    <p className="text-primary">{mem.value}</p>
                    <p className="text-[11px] text-secondary">
                      Đồng thuận lúc: {formatDateTimeVN(mem.consent_recorded_at)}
                      {mem.expires_at
                        ? ` · Hết hạn: ${formatDateTimeVN(mem.expires_at)}`
                        : ""}
                    </p>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={memBusy}
                    onClick={() => void handleDeleteMemory(mem.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-status-danger" aria-hidden="true" />
                    <span>Xóa</span>
                  </Button>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Ephemeral 24h Media Lifecycle */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="h-4 w-4 text-trust" aria-hidden="true" />
            <span>Vòng đời Media 24 giờ (Audio / Ảnh Hóa đơn / QR)</span>
          </CardTitle>
          <CardDescription>
            Media người dùng tải lên tự động hết hạn sau 24 giờ (MEDIA_RETENTION_HOURS=24)
            và trả về HTTP 410 khi truy cập sau khi xóa/hết hạn (T28).
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-secondary">
              Kích hoạt dọn dẹp ngay toàn bộ tệp media đã quá hạn 24 giờ trong kho
              lưu trữ.
            </p>
            <Button
              variant="outline"
              size="md"
              loading={mediaBusy}
              disabled={!isAuthenticated || mediaBusy}
              onClick={() => void handleCleanupExpiredMedia()}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
              <span>Dọn dẹp media quá hạn 24h</span>
            </Button>
          </div>

          <form
            onSubmit={handleDeleteMediaById}
            className="flex flex-wrap items-center gap-2 border-t border-subtle pt-3"
          >
            <Input
              aria-label="Nhập media_id cần xóa ngay"
              placeholder="Nhập media_id cần xóa ngay (ví dụ: med-aud-...)"
              value={mediaIdToDelete}
              onChange={(e) => setMediaIdToDelete(e.target.value)}
              disabled={!isAuthenticated || mediaBusy}
              className="max-w-sm font-mono text-xs"
            />
            <Button
              type="submit"
              variant="outline"
              size="md"
              disabled={!isAuthenticated || !mediaIdToDelete.trim() || mediaBusy}
            >
              <span>Xóa media theo ID</span>
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* /api/v1/readyz Provider Availability Table */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Server className="h-4 w-4 text-trust" aria-hidden="true" />
                <span>Bảng sẵn sàng Provider & Hạ tầng (/api/v1/readyz)</span>
              </CardTitle>
              <CardDescription>
                Phân biệt mock, đã cấu hình nhưng chưa xác minh, và kết nối đã xác minh;
                chỉ hiển thị cờ hiện diện, không lộ API key hay secret.
              </CardDescription>
            </div>
            {readiness ? (
              <Badge variant={readiness.degraded ? "warn" : "pass"}>
                {readiness.status.toUpperCase()}
              </Badge>
            ) : null}
          </div>
        </CardHeader>
        <CardContent className="text-xs">
          {readyzLoading ? (
            <div className="h-24 animate-pulse rounded-lg bg-elevated" />
          ) : !readiness ? (
            <div className="rounded-lg border border-red-600/30 bg-red-500/10 p-3 text-status-danger">
              Không thể truy vấn /api/v1/readyz từ dịch vụ backend.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid gap-2 sm:grid-cols-3">
                <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                  <span className="text-secondary">Payment Mode:</span>{" "}
                  <strong className="text-primary">{readiness.payment_mode}</strong>
                </div>
                <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                  <span className="text-secondary">AI Provider Mode:</span>{" "}
                  <strong className="text-primary">
                    {readiness.ai_provider_mode}
                  </strong>
                </div>
                <div className="rounded-lg border border-subtle bg-elevated/50 p-2.5">
                  <span className="text-secondary">Storage Backend đang dùng:</span>{" "}
                  <strong className="text-primary">
                    {readiness.storage_backend}
                  </strong>
                  {readiness.storage_backend_configured ? (
                    <span className="ml-2 text-secondary">
                      (cấu hình: {readiness.storage_backend_configured})
                    </span>
                  ) : null}
                </div>
              </div>

              <div className="overflow-hidden rounded-xl border border-subtle">
                <table className="w-full text-left text-xs">
                  <thead className="bg-elevated text-secondary">
                    <tr>
                      <th className="px-3 py-2 font-medium">Thành phần</th>
                      <th className="px-3 py-2 font-medium">Trạng thái</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-subtle">
                    {Object.entries(readiness.dependencies || {}).map(
                      ([name, state]) => (
                        <tr key={name}>
                          <td className="px-3 py-2 font-mono text-primary">
                            {name}
                          </td>
                          <td className="px-3 py-2">
                            <Badge
                              variant={/degraded|unverified|missing/i.test(state) ? "warn" : "pass"}
                            >
                              {state}
                            </Badge>
                          </td>
                        </tr>
                      ),
                    )}
                    {readiness.presence
                      ? Object.entries(readiness.presence).map(([key, present]) => (
                          <tr key={`presence-${key}`}>
                            <td className="px-3 py-2 font-mono text-secondary">
                              env.{key}
                            </td>
                            <td className="px-3 py-2">
                              <Badge variant={present ? "pass" : "neutral"}>
                                {present ? "Đã cấu hình (Configured)" : "Chưa đặt (Mock)"}
                              </Badge>
                            </td>
                          </tr>
                        ))
                      : null}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
