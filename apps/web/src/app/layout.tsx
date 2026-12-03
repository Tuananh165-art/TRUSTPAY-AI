import type { Metadata } from "next";
import "./globals.css";
import { AppProviders } from "@/lib/auth-context";
import { WorkspaceShell } from "@/components/layout/WorkspaceShell";

export const metadata: Metadata = {
  title: "TRUSTPAY AI · Trợ lý Tài chính & Thanh toán An toàn",
  description:
    "Nền tảng đa tác tử tiếng Việt hỗ trợ mua sắm thông minh, quản lý ngân sách VND, nhắc lịch và kiểm duyệt thanh toán qua Guardian — Đội TD26-TEFAMP.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="vi">
      <body className="min-h-screen antialiased selection:bg-trust/20 selection:text-primary">
        <AppProviders>
          <WorkspaceShell>{children}</WorkspaceShell>
        </AppProviders>
      </body>
    </html>
  );
}
