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
  const { loginWithDemoToken, loginWithJwt } = useAuth();
  const [jwtToken, setJwtToken] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSelectDemo = (token: string) => {
    loginWithDemoToken(token);
    router.push("/");
  };

  const handleJwtSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!jwtToken.trim()) {
      setErrorMsg("Vui lòng nhập token JWT hợp lệ.");
      return;
    }
    setErrorMsg(null);
    loginWithJwt(jwtToken);
    router.push("/");
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 space-y-6">
      <div className="space-y-2 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-trust text-trust-fg shadow-sm">
          <ShieldCheck className="h-6 w-6" aria-hidden="true" />
        </div>
        <h1 className="text-2xl font-bold tracking-tight text-primary">
          Đăng nhập TRUSTPAY AI (Chế độ Trình diễn)
        </h1>
        <p className="text-sm text-secondary max-w-2xl mx-auto">
          Chọn một tài khoản mẫu theo đúng vai trò và phạm vi Tenant để kiểm thử
          luồng đa trợ lý, cách ly dữ liệu và quy trình phê duyệt Guardian. Không
          lưu mật khẩu cứng trên trình duyệt.
        </p>
      </div>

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
                onClick={() => handleSelectDemo(persona.token)}
              >
                Vào Workspace
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-sm">
            <KeyRound className="h-4 w-4 text-trust" aria-hidden="true" />
            Đăng nhập bằng Supabase Bearer JWT (Tùy chọn)
          </CardTitle>
          <CardDescription>
            Danh tính người dùng và Tenant luôn được backend xác thực từ header
            Authorization.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleJwtSubmit} className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="jwt-token-input">Bearer JWT Token</Label>
              <Input
                id="jwt-token-input"
                type="password"
                placeholder="eyJhbGciOiJIUzI1NiIs..."
                value={jwtToken}
                onChange={(e) => setJwtToken(e.target.value)}
              />
            </div>
            {errorMsg ? (
              <p role="alert" className="text-xs text-status-danger">
                {errorMsg}
              </p>
            ) : null}
            <Button type="submit" variant="outline" size="md">
              Đăng nhập bằng Token
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
