"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import type { UserRole } from "@trustpay/contracts";
import { COOKIE_SESSION_TOKEN } from "@/lib/api-client";

export interface DemoPersona {
  token: string;
  user_id: string;
  tenant_id: string;
  role: UserRole;
  label: string;
  shortLabel: string;
  description: string;
}

export const DEMO_PERSONAS: DemoPersona[] = [
  {
    token: "demo-token-personal-a",
    user_id: "user-a-personal",
    tenant_id: "tenant-a",
    role: "personal",
    label: "Minh Anh · Cá nhân (Tenant A)",
    shortLabel: "Minh Anh (Personal A)",
    description:
      "Ngân sách 3.000.000 ₫ · Đã chi 600.000 ₫ · Tạm giữ 100.000 ₫ · Khả dụng 2.300.000 ₫",
  },
  {
    token: "demo-token-empty-a",
    user_id: "user-a-empty",
    tenant_id: "tenant-a",
    role: "personal",
    label: "Tài khoản mới · Sổ trống (Tenant A)",
    shortLabel: "Sổ trống (Empty A)",
    description:
      "Kiểm thử trạng thái chưa có dữ liệu giao dịch tháng này (empty ledger).",
  },
  {
    token: "demo-token-merchant-a",
    user_id: "user-a-merchant",
    tenant_id: "tenant-a",
    role: "merchant",
    label: "Shop TechVN · Chủ shop (Tenant A)",
    shortLabel: "Shop TechVN (Merchant A)",
    description: "Quản lý tồn kho, xác nhận đơn hàng nháp và xem trước tin nhắn khách.",
  },
  {
    token: "demo-token-reviewer-a",
    user_id: "user-a-reviewer",
    tenant_id: "tenant-a",
    role: "reviewer",
    label: "Kiểm duyệt viên · Read-only (Tenant A)",
    shortLabel: "Kiểm duyệt (Reviewer A)",
    description: "Chỉ đọc nhật ký Guardian Audit & kiểm tra lý do chính sách.",
  },
  {
    token: "demo-token-personal-b",
    user_id: "user-b-personal",
    tenant_id: "tenant-b",
    role: "personal",
    label: "Người dùng Tenant B · Kiểm thử cách ly",
    shortLabel: "Tenant B (Isolation)",
    description: "Cô lập dữ liệu đa tenant — bị chặn truy cập tài nguyên Tenant A.",
  },
];

export interface AuthUser {
  user_id: string;
  tenant_id: string;
  role: UserRole;
  label: string;
  auth_source: "demo_session" | "supabase_jwt";
}

interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  loginWithDemoToken: (demoToken: string) => Promise<void>;
  loginWithJwt: (jwt: string) => Promise<void>;
  loginWithPassword: (email: string, password: string) => Promise<void>;
  logout: () => void;
  registerStreamCleanup: (cleanup: () => void) => () => void;
}

const STORAGE_TOKEN_KEY = "trustpay.auth.token";
const STORAGE_USER_KEY = "trustpay.auth.user";
const SESSION_LOCK = "trustpay-supabase-session";
const SESSION_CHANNEL = "trustpay-auth-session";
const SESSION_SOURCE_ID = Math.random().toString(36).slice(2);

function withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
  // shortcut: browsers without Web Locks do not serialize cross-tab auth operations; require modern browser support for hosted sessions.
  if (typeof navigator === "undefined" || !navigator.locks) return operation();
  return navigator.locks.request(
    SESSION_LOCK,
    { mode: "exclusive" },
    operation as unknown as (lock: Lock | null) => T,
  ) as unknown as Promise<T>;
}

function createSessionChannel(): BroadcastChannel | null {
  if (typeof window === "undefined") return null;
  const Channel = window.BroadcastChannel;
  if (!Channel || !(Channel.prototype instanceof window.EventTarget)) return null;
  return new Channel(SESSION_CHANNEL);
}

function broadcastSessionEnd(): void {
  const channel = createSessionChannel();
  if (!channel) return;
  channel.postMessage({ type: "session-ended", source: SESSION_SOURCE_ID });
  channel.close();
}

const AuthContext = createContext<AuthContextValue | null>(null);

function resolveDemoPersona(token: string): DemoPersona | undefined {
  return DEMO_PERSONAS.find((p) => p.token === token);
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const streamCleanupsRef = useRef<Set<() => void>>(new Set());
  const authGenerationRef = useRef(0);

  const closeAllActiveStreams = useCallback(() => {
    for (const cleanup of streamCleanupsRef.current) {
      try {
        cleanup();
      } catch {
        // Ignore stream cleanup errors
      }
    }
    streamCleanupsRef.current.clear();
  }, []);

  useEffect(() => {
    const channel = createSessionChannel();
    if (!channel) return;
    channel.onmessage = ({ data }) => {
      if (data === "session-ended") return;
      if (data?.type !== "session-ended" || data.source === SESSION_SOURCE_ID) return;
      authGenerationRef.current += 1;
      closeAllActiveStreams();
      queryClient.clear();
      try {
        window.sessionStorage.removeItem(STORAGE_TOKEN_KEY);
        window.sessionStorage.removeItem(STORAGE_USER_KEY);
        window.localStorage.removeItem(STORAGE_TOKEN_KEY);
        window.localStorage.removeItem(STORAGE_USER_KEY);
      } catch { /* Ignore storage errors; the HttpOnly session cookie is authoritative. */ }
      setToken(null);
      setUser(null);
    };
    return () => channel.close();
  }, [closeAllActiveStreams, queryClient]);

  useEffect(() => {
    let active = true;
    const generation = authGenerationRef.current;
    const restore = async () => {
      try {
        const savedToken = window.sessionStorage.getItem(STORAGE_TOKEN_KEY);
        window.localStorage.removeItem(STORAGE_TOKEN_KEY);
        window.localStorage.removeItem(STORAGE_USER_KEY);
        if (savedToken) {
          const persona = resolveDemoPersona(savedToken);
          if (persona) {
            setToken(persona.token);
            setUser({
              user_id: persona.user_id,
              tenant_id: persona.tenant_id,
              role: persona.role,
              label: persona.label,
              auth_source: "demo_session",
            });
            void fetch("/api/auth/session", {
              method: "DELETE",
              credentials: "same-origin",
            }).catch(() => undefined);
            return;
          }
        }
        window.sessionStorage.removeItem(STORAGE_TOKEN_KEY);
        window.sessionStorage.removeItem(STORAGE_USER_KEY);
        await withSessionLock(async () => {
          if (!active || generation !== authGenerationRef.current) return;
          let response = await fetch("/api/auth/session", {
            cache: "no-store",
            credentials: "same-origin",
          });
          if (response.status === 401) {
            const refreshed = await fetch("/api/auth/session", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              credentials: "same-origin",
              cache: "no-store",
              body: JSON.stringify({ refresh_session: true }),
            });
            if (refreshed.ok) {
              response = await fetch("/api/auth/session", {
                cache: "no-store",
                credentials: "same-origin",
              });
            }
          }
          if (!response.ok || !active || generation !== authGenerationRef.current) return;
          const payload = (await response.json()) as {
            user?: Omit<AuthUser, "label">;
          };
          const hostedUser = payload.user;
          if (
            active && generation === authGenerationRef.current &&
            hostedUser?.auth_source === "supabase_jwt" &&
            hostedUser.user_id && hostedUser.tenant_id &&
            ["personal", "merchant", "reviewer"].includes(hostedUser.role)
          ) {
            setToken(COOKIE_SESSION_TOKEN);
            setUser({ ...hostedUser, label: `${hostedUser.user_id} · ${hostedUser.role}` });
          }
        });
      } catch {
        // A missing or invalid cookie session leaves the app logged out.
      } finally {
        if (active) setIsLoading(false);
      }
    };
    void restore();
    return () => {
      active = false;
    };
  }, []);

  const loginWithDemoToken = useCallback(
    async (demoToken: string) => {
      const persona = resolveDemoPersona(demoToken);
      if (!persona) {
        throw new Error(`Không tìm thấy persona demo: ${demoToken}`);
      }
      const generation = ++authGenerationRef.current;
      broadcastSessionEnd();
      closeAllActiveStreams();
      queryClient.clear();
      try {
        await withSessionLock(() => fetch("/api/auth/session", {
          method: "DELETE",
          credentials: "same-origin",
        }).then(() => undefined));
      } catch {
        // Demo credentials remain local even if stale cookie cleanup is unavailable.
      }
      if (generation !== authGenerationRef.current) return;

      const nextUser: AuthUser = {
        user_id: persona.user_id,
        tenant_id: persona.tenant_id,
        role: persona.role,
        label: persona.label,
        auth_source: "demo_session",
      };

      try {
        window.sessionStorage.setItem(STORAGE_TOKEN_KEY, persona.token);
        window.sessionStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
        window.localStorage.removeItem(STORAGE_TOKEN_KEY);
        window.localStorage.removeItem(STORAGE_USER_KEY);
      } catch {
        // Ignore storage quota issues
      }

      setToken(persona.token);
      setUser(nextUser);
    },
    [closeAllActiveStreams, queryClient],
  );

  const loginWithCredentials = useCallback(
    async (credentials: { access_token: string } | { email: string; password: string }) => {
      const generation = ++authGenerationRef.current;
      const response = await withSessionLock(async () => {
        if (generation !== authGenerationRef.current) return null;
        return fetch("/api/auth/session", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          cache: "no-store",
          body: JSON.stringify(credentials),
        });
      });
      if (!response || generation !== authGenerationRef.current) return;
      const payload = (await response.json()) as {
        user?: Omit<AuthUser, "label">;
        message?: string;
      };
      if (generation !== authGenerationRef.current) return;
      const hostedUser = payload.user;
      if (
        !response.ok || hostedUser?.auth_source !== "supabase_jwt" ||
        !hostedUser.user_id || !hostedUser.tenant_id ||
        !["personal", "merchant", "reviewer"].includes(hostedUser.role)
      ) {
        throw new Error(payload.message || "Đăng nhập không thành công hoặc tài khoản chưa có quyền truy cập.");
      }
      closeAllActiveStreams();
      queryClient.clear();

      const nextUser: AuthUser = {
        ...hostedUser,
        label: `${hostedUser.user_id} · ${hostedUser.role}`,
        auth_source: "supabase_jwt",
      };

      try {
        try {
          window.sessionStorage.removeItem(STORAGE_TOKEN_KEY);
          window.sessionStorage.removeItem(STORAGE_USER_KEY);
          window.localStorage.removeItem(STORAGE_TOKEN_KEY);
          window.localStorage.removeItem(STORAGE_USER_KEY);
        } catch { /* Ignore storage errors; the HttpOnly session cookie is authoritative. */ }
      } catch {
        // Ignore storage quota issues
      }

      broadcastSessionEnd();
      setToken(COOKIE_SESSION_TOKEN);
      setUser(nextUser);
    },
    [closeAllActiveStreams, queryClient],
  );

  const loginWithJwt = useCallback((jwt: string) => loginWithCredentials({ access_token: jwt.trim() }), [loginWithCredentials]);
  const loginWithPassword = useCallback((email: string, password: string) => loginWithCredentials({ email, password }), [loginWithCredentials]);

  const logout = useCallback(() => {
    authGenerationRef.current += 1;
    broadcastSessionEnd();
    closeAllActiveStreams();
    queryClient.clear();
    try {
      void withSessionLock(() => fetch("/api/auth/session", {
        method: "DELETE",
        credentials: "same-origin",
      }).then(() => undefined)).catch(() => undefined);
    } catch {
      // Keep client logout effective when the local session endpoint is unavailable.
    }
    try {
      window.sessionStorage.removeItem(STORAGE_TOKEN_KEY);
      window.sessionStorage.removeItem(STORAGE_USER_KEY);
      window.localStorage.removeItem(STORAGE_TOKEN_KEY);
      window.localStorage.removeItem(STORAGE_USER_KEY);
    } catch {
      // Ignore storage errors
    }
    setToken(null);
    setUser(null);
  }, [closeAllActiveStreams, queryClient]);

  const registerStreamCleanup = useCallback((cleanup: () => void) => {
    streamCleanupsRef.current.add(cleanup);
    return () => {
      streamCleanupsRef.current.delete(cleanup);
    };
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isAuthenticated: Boolean(token && user),
      isLoading,
      loginWithDemoToken,
      loginWithJwt,
      loginWithPassword,
      logout,
      registerStreamCleanup,
    }),
    [
      user,
      token,
      isLoading,
      loginWithDemoToken,
      loginWithJwt,
      loginWithPassword,
      logout,
      registerStreamCleanup,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth phải được sử dụng bên trong AuthProvider.");
  }
  return ctx;
}

export function AppProviders({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 10_000,
            refetchOnWindowFocus: false,
            retry: 1,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}
