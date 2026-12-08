import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "AML 预警证据组装",
  description: "可审计的预警证据组装原型",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
