import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "账户与访问控制",
  description: "QuantPilot AI 公开只读与管理员授权访问控制。",
  robots: { index: false, follow: false },
};

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return children;
}
