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
  loginWithDemoToken: (demoToken: string) => void;
  loginWithJwt: (jwt: string, meta?: Partial<AuthUser>) => void;
  logout: () => void;
  registerStreamCleanup: (cleanup: () => void) => () => void;
}

const STORAGE_TOKEN_KEY = "trustpay.auth.token";
const STORAGE_USER_KEY = "trustpay.auth.user";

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
    try {
      const savedToken =
        window.sessionStorage.getItem(STORAGE_TOKEN_KEY) ||
        window.localStorage.getItem(STORAGE_TOKEN_KEY);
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
        } else {
          const savedUserJson =
            window.sessionStorage.getItem(STORAGE_USER_KEY) ||
            window.localStorage.getItem(STORAGE_USER_KEY);
          if (savedUserJson) {
            const parsed = JSON.parse(savedUserJson) as AuthUser;
            setToken(savedToken);
            setUser(parsed);
          }
        }
      }
    } catch {
      // Corrupt storage is ignored cleanly
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loginWithDemoToken = useCallback(
    (demoToken: string) => {
      const persona = resolveDemoPersona(demoToken);
      if (!persona) {
        throw new Error(`Không tìm thấy persona demo: ${demoToken}`);
      }
      closeAllActiveStreams();
      queryClient.clear();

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
        window.localStorage.setItem(STORAGE_TOKEN_KEY, persona.token);
        window.localStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
      } catch {
        // Ignore storage quota issues
      }

      setToken(persona.token);
      setUser(nextUser);
    },
    [closeAllActiveStreams, queryClient],
  );

  const loginWithJwt = useCallback(
    (jwt: string, meta?: Partial<AuthUser>) => {
      const trimmed = jwt.trim();
      if (!trimmed) return;
      closeAllActiveStreams();
      queryClient.clear();

      const nextUser: AuthUser = {
        user_id: meta?.user_id || "jwt-user",
        tenant_id: meta?.tenant_id || "tenant-a",
        role: meta?.role || "personal",
        label: meta?.label || "Phiên đăng nhập JWT",
        auth_source: "supabase_jwt",
      };

      try {
        window.sessionStorage.setItem(STORAGE_TOKEN_KEY, trimmed);
        window.sessionStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
        window.localStorage.setItem(STORAGE_TOKEN_KEY, trimmed);
        window.localStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
      } catch {
        // Ignore storage quota issues
      }

      setToken(trimmed);
      setUser(nextUser);
    },
    [closeAllActiveStreams, queryClient],
  );

  const logout = useCallback(() => {
    closeAllActiveStreams();
    queryClient.clear();
    try {
      window.sessionStorage.clear();
      window.localStorage.clear();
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
      logout,
      registerStreamCleanup,
    }),
    [
      user,
      token,
      isLoading,
      loginWithDemoToken,
      loginWithJwt,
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
