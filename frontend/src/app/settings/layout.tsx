import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "系统设置 · 外观偏好、邮件提醒与系统体检",
  description: "管理外观偏好、交易机会邮件提醒、数据源状态与系统体检。",
  robots: { index: false, follow: false },
};

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
