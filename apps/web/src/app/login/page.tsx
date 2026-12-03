"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound, ShieldCheck, UserCheck } from "lucide-react";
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

export default function LoginPage() {
  const router = useRouter();
  const { loginWithDemoToken, loginWithPassword } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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

  const showDemoPersonas = process.env.NEXT_PUBLIC_TRUSTPAY_PROFILE === "demo";

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 space-y-6">
      <div className="space-y-2 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-trust text-trust-fg shadow-sm">
          <ShieldCheck className="h-6 w-6" aria-hidden="true" />
        </div>
        <h1 className="text-2xl font-bold tracking-tight text-primary">
          Đăng nhập TRUSTPAY AI
        </h1>
        <p className="text-sm text-secondary max-w-2xl mx-auto">
          Đăng nhập bằng tài khoản của bạn để vào workspace.
        </p>
      </div>

      {showDemoPersonas ? (
        <div className="grid gap-3 md:grid-cols-2">
          {DEMO_PERSONAS.map((persona) => (
            <Card key={persona.token} className="flex flex-col justify-between">
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="flex items-center gap-1.5 text-sm">
                    <UserCheck className="h-4 w-4 text-trust" aria-hidden="true" />
                    <span>{persona.label}</span>
                  </CardTitle>
                  <Badge variant="neutral">{persona.role}</Badge>
                </div>
                <CardDescription>{persona.description}</CardDescription>
              </CardHeader>
              <CardContent className="pt-2 flex items-center justify-between gap-2">
                <span className="text-[11px] font-mono text-secondary">
                  {persona.user_id} · {persona.tenant_id}
                </span>
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => void handleSelectDemo(persona.token)}
                >
                  Vào Workspace
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <KeyRound className="h-4 w-4 text-trust" aria-hidden="true" />
            Đăng nhập bằng email
          </CardTitle>
          <CardDescription>
            Sử dụng email và mật khẩu đã đăng ký.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleLoginSubmit} className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="email-input">Email</Label>
              <Input
                id="email-input"
                type="email"
                autoComplete="username"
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
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            {errorMsg ? (
              <p role="alert" className="text-xs text-status-danger">
                {errorMsg}
              </p>
            ) : null}
            <Button type="submit" variant="primary" size="md" disabled={pending}>
              {pending ? "Đang đăng nhập…" : "Đăng nhập"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
