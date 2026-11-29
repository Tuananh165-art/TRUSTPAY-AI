import type { Metadata } from "next";
import "./globals.css";
import { AppProviders } from "@/lib/auth-context";
import { WorkspaceShell } from "@/components/layout/WorkspaceShell";

export const metadata: Metadata = {
  title: "TRUSTPAY AI · Không gian Trợ lý Tài chính An toàn",
  description:
    "Nền tảng đa tác tử tiếng Việt hỗ trợ mua sắm, quản lý ngân sách VND, nhắc lịch và kiểm duyệt thanh toán qua Guardian.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="vi">
      <body className="min-h-screen antialiased">
        <AppProviders>
          <WorkspaceShell>{children}</WorkspaceShell>
        </AppProviders>
      </body>
    </html>
  );
}
