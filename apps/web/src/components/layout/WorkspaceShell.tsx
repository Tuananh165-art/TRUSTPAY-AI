"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  FileCheck2,
  LayoutDashboard,
  LogOut,
  Moon,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sun,
  UserCheck,
} from "lucide-react";
import { DEMO_PERSONAS, useAuth } from "@/lib/auth-context";
import { StatusBanner } from "@/components/layout/StatusBanner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

interface NavItem {
  href: string;
  label: string;
  shortLabel: string;
  icon: React.ComponentType<{ className?: string }>;
  match: (pathname: string) => boolean;
}

const NAV_ITEMS: NavItem[] = [
  {
    href: "/",
    label: "Workspace",
    shortLabel: "Workspace",
    icon: LayoutDashboard,
    match: (p) => p === "/" || p === "/workspace",
  },
  {
    href: "/review/latest",
    label: "Payment Review",
    shortLabel: "Thanh toán",
    icon: FileCheck2,
    match: (p) => p.startsWith("/review"),
  },
  {
    href: "/audit",
    label: "Guardian Audit",
    shortLabel: "Audit",
    icon: ShieldAlert,
    match: (p) => p.startsWith("/audit"),
  },
  {
    href: "/settings",
    label: "Cài đặt & Quyền riêng tư",
    shortLabel: "Cài đặt",
    icon: Settings,
    match: (p) => p.startsWith("/settings"),
  },
];

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, token, isAuthenticated, isLoading, loginWithDemoToken, logout } = useAuth();
  const [dark, setDark] = useState(false);
  const [logoError, setLogoError] = useState(false);

  useEffect(() => {
    const isDark = document.documentElement.classList.contains("dark");
    setDark(isDark);
  }, []);

  useEffect(() => {
    if (!isLoading && !isAuthenticated && pathname !== "/login") router.replace("/login");
  }, [isAuthenticated, isLoading, pathname, router]);

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
  };

  const handlePersonaChange = (nextToken: string) => {
    if (!nextToken) return;
    void loginWithDemoToken(nextToken);
  };

  const showDemoControls =
    process.env.NEXT_PUBLIC_TRUSTPAY_PROFILE !== "production" &&
    user?.auth_source === "demo_session";

  const handleLogout = () => {
    logout();
    router.push("/login");
  };

  if (pathname === "/login") {
    return (
      <div className="min-h-screen bg-canvas text-primary flex flex-col">
        <StatusBanner />
        <main className="flex-1">{children}</main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-canvas text-primary flex flex-col">
      <StatusBanner />

      <div className="flex flex-1 min-h-0">
        {/* Desktop Sidebar */}
        <aside
          aria-label="Điều hướng chính"
          className="hidden md:flex md:w-64 md:flex-col border-r border-subtle bg-surface"
        >
          <div className="flex items-center gap-2.5 border-b border-subtle px-4 py-4">
            {!logoError ? (
              <img
                src="/logo-team.png"
                alt="Logo đội TD26-TEFAMP"
                className="h-9 w-9 shrink-0 rounded-xl object-cover ring-1 ring-trust/25 bg-elevated"
                onError={() => setLogoError(true)}
              />
            ) : (
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-trust text-trust-fg">
                <ShieldCheck className="h-5 w-5" aria-hidden="true" />
              </div>
            )}
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="text-sm font-bold tracking-tight text-primary">
                  TRUSTPAY AI
                </span>
              </div>
              <div className="mt-0.5 flex items-center gap-1.5">
                <span className="rounded-full bg-trust/10 px-1.5 py-0.5 text-[10px] font-semibold text-trust">
                  TD26-TEFAMP
                </span>
                <span className="text-[11px] text-secondary truncate">
                  Trợ lý Tài chính
                </span>
              </div>
            </div>
          </div>

          <nav className="flex-1 space-y-1 p-3">
            {NAV_ITEMS.map((item) => {
              const active = item.match(pathname);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={[
                    "flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus",
                    active
                      ? "bg-trust/10 text-trust border border-trust/25 shadow-xs"
                      : "text-secondary hover:bg-elevated hover:text-primary border border-transparent",
                  ].join(" ")}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>

          <div className="border-t border-subtle p-3 space-y-3">
            {isAuthenticated && user ? (
              <div className="rounded-xl border border-subtle bg-elevated/70 p-2.5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-primary">
                    <UserCheck className="h-3.5 w-3.5 text-trust" aria-hidden="true" />
                    {user.auth_source === "demo_session" ? "Tài khoản Demo" : "Đã xác minh"}
                  </span>
                  <Badge variant="neutral">{user.tenant_id}</Badge>
                </div>
                {showDemoControls ? (
                  <label className="block">
                    <span className="sr-only">Chuyển đổi tài khoản demo</span>
                    <select
                      aria-label="Chuyển đổi tài khoản demo"
                      value={token || ""}
                      onChange={(e) => handlePersonaChange(e.target.value)}
                      className="w-full rounded-lg border border-subtle bg-surface px-2 py-1.5 text-xs text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                    >
                      {DEMO_PERSONAS.map((persona) => (
                        <option key={persona.token} value={persona.token}>
                          {persona.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
                <div className="flex items-center justify-between gap-2 pt-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={toggleTheme}
                    aria-label={dark ? "Chuyển giao diện sáng" : "Chuyển giao diện tối"}
                  >
                    {dark ? (
                      <Sun className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <Moon className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>{dark ? "Sáng" : "Tối"}</span>
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleLogout}
                  >
                    <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Đăng xuất</span>
                  </Button>
                </div>
              </div>
            ) : (
              <Link
                href="/login"
                className="flex w-full items-center justify-center rounded-lg bg-trust px-3 py-2 text-sm font-medium text-trust-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
              >
                {process.env.NEXT_PUBLIC_TRUSTPAY_PROFILE !== "production" ? "Đăng nhập Demo" : "Đăng nhập"}
              </Link>
            )}
          </div>
        </aside>

        {/* Main Content */}
        <div className="flex-1 flex flex-col min-w-0 pb-16 md:pb-0">
          {/* Mobile Header */}
          <header className="flex md:hidden items-center justify-between gap-2 border-b border-subtle bg-surface px-3 py-2.5">
            <div className="flex items-center gap-2">
              {!logoError ? (
                <img
                  src="/logo-team.png"
                  alt="Logo đội TD26-TEFAMP"
                  className="h-8 w-8 rounded-lg object-cover ring-1 ring-trust/25"
                  onError={() => setLogoError(true)}
                />
              ) : (
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-trust text-trust-fg">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </div>
              )}
              <span className="text-sm font-bold text-primary">TRUSTPAY AI</span>
            </div>
            <div className="flex items-center gap-1.5">
              {showDemoControls ? (
                <select
                  aria-label="Chuyển đổi tài khoản demo"
                  value={token || ""}
                  onChange={(e) => handlePersonaChange(e.target.value)}
                  className="max-w-[165px] rounded-md border border-subtle bg-elevated px-2 py-1 text-xs text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                >
                  {DEMO_PERSONAS.map((persona) => (
                    <option key={persona.token} value={persona.token}>
                      {persona.shortLabel}
                    </option>
                  ))}
                </select>
              ) : null}
              <Button
                variant="ghost"
                size="sm"
                onClick={toggleTheme}
                aria-label={dark ? "Chuyển giao diện sáng" : "Chuyển giao diện tối"}
              >
                {dark ? (
                  <Sun className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Moon className="h-4 w-4" aria-hidden="true" />
                )}
              </Button>
              {isAuthenticated ? (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleLogout}
                  aria-label="Đăng xuất"
                >
                  <LogOut className="h-4 w-4" aria-hidden="true" />
                </Button>
              ) : null}
            </div>
          </header>

          <main className="flex-1 min-h-0">{children}</main>
        </div>
      </div>

      {/* Mobile Bottom Nav */}
      <nav
        aria-label="Điều hướng di động"
        className="fixed bottom-0 inset-x-0 z-40 grid grid-cols-4 border-t border-subtle bg-surface md:hidden"
      >
        {NAV_ITEMS.map((item) => {
          const active = item.match(pathname);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={[
                "flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-medium",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus",
                active ? "text-trust" : "text-secondary",
              ].join(" ")}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              <span className="truncate">{item.shortLabel}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
