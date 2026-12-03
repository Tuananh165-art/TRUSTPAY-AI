"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, KeyRound, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { DEMO_PERSONAS, useAuth } from "@/lib/auth-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";

const ROLE_LABELS: Record<string, string> = {
  personal: "Cá nhân",
  merchant: "Chủ shop",
  reviewer: "Kiểm duyệt",
};

export default function LoginPage() {
  const router = useRouter();
  const { loginWithDemoToken, loginWithPassword } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [logoError, setLogoError] = useState(false);

  const handleSelectDemo = async (token: string) => {
    await loginWithDemoToken(token);
    router.push("/");
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) {
      setErrorMsg("Vui lòng nhập email và mật khẩu.");
      return;
    }
    setErrorMsg(null);
    setPending(true);
    try {
      await loginWithPassword(email.trim(), password);
      setPassword("");
      router.push("/");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể tạo phiên đăng nhập.");
    } finally {
      setPending(false);
    }
  };

  const showDemoPersonas = process.env.NEXT_PUBLIC_TRUSTPAY_PROFILE !== "production";

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 md:py-10 space-y-7">
      <div className="rounded-2xl border border-subtle bg-gradient-to-br from-trust/10 via-surface to-surface p-6 md:p-8 text-center shadow-sm space-y-3">
        <div className="flex justify-center">
          {!logoError ? (
            <img
              src="/logo-team.png"
              alt="Logo đội TD26-TEFAMP"
              className="h-16 w-16 rounded-2xl object-cover shadow-md ring-2 ring-trust/25 bg-surface"
              onError={() => setLogoError(true)}
            />
          ) : (
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-trust text-trust-fg shadow-md">
              <ShieldCheck className="h-8 w-8" aria-hidden="true" />
            </div>
          )}
        </div>

        <div className="flex justify-center">
          <Badge variant="trust" className="gap-1.5 px-3 py-1">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>MoMo Tech Contest 2026 · TD26-TEFAMP</span>
          </Badge>
        </div>

        <h1 className="text-2xl md:text-3xl font-bold tracking-tight text-primary">
          Đăng nhập TRUSTPAY AI
        </h1>
        <p className="text-sm text-secondary max-w-xl mx-auto leading-relaxed">
          Trợ lý tài chính &amp; mua sắm đa tác tử bảo vệ bởi Guardian. Chọn nhanh tài khoản trải nghiệm hoặc đăng nhập bằng email của bạn.
        </p>
      </div>

      {showDemoPersonas ? (
        <section aria-label="Tài khoản trải nghiệm nhanh" className="space-y-3">
          <div className="flex items-center justify-between gap-2 px-1">
            <h2 className="text-sm font-semibold text-primary">
              Trải nghiệm nhanh 1 chạm (Demo)
            </h2>
            <span className="text-xs text-secondary">
              Dữ liệu được cô lập theo từng không gian riêng
            </span>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {DEMO_PERSONAS.map((persona) => (
              <Card
                key={persona.token}
                className="flex flex-col justify-between transition-all hover:border-trust/50 hover:shadow-md"
              >
                <CardHeader className="pb-2 border-b-0">
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle className="flex items-center gap-2 text-sm">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-trust/15 text-trust">
                        <UserCheck className="h-4 w-4" aria-hidden="true" />
                      </span>
                      <span>{persona.label}</span>
                    </CardTitle>
                    <Badge variant="neutral">
                      {ROLE_LABELS[persona.role] || persona.role}
                    </Badge>
                  </div>
                  <CardDescription className="pt-1">
                    {persona.description}
                  </CardDescription>
                </CardHeader>
                <CardContent className="pt-0 flex items-center justify-between gap-2">
                  <span className="text-[11px] text-secondary">
                    Không gian {persona.tenant_id === "tenant-a" ? "A" : "B"}
                  </span>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => void handleSelectDemo(persona.token)}
                  >
                    <span>Vào Workspace</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      ) : null}

      <Card className="overflow-hidden">
        <CardHeader className="bg-elevated/40">
          <CardTitle className="flex items-center gap-2 text-sm">
            <KeyRound className="h-4 w-4 text-trust" aria-hidden="true" />
            <span>Đăng nhập bằng email</span>
          </CardTitle>
          <CardDescription>
            Sử dụng email và mật khẩu tài khoản TRUSTPAY AI đã đăng ký.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleLoginSubmit} className="grid gap-3 sm:grid-cols-2 sm:items-end">
            <div className="space-y-1">
              <Label htmlFor="email-input">Email</Label>
              <Input
                id="email-input"
                type="email"
                autoComplete="username"
                placeholder="ban@trustpay.vn"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="password-input">Mật khẩu</Label>
              <Input
                id="password-input"
                type="password"
                autoComplete="current-password"
                placeholder="••••••••"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            {errorMsg ? (
              <p role="alert" className="sm:col-span-2 text-xs text-status-danger">
                {errorMsg}
              </p>
            ) : null}
            <div className="sm:col-span-2 flex justify-end pt-1">
              <Button type="submit" variant="primary" size="md" disabled={pending}>
                {pending ? "Đang đăng nhập…" : "Đăng nhập"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
