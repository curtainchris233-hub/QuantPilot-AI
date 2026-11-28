import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "系统配置与服务健康",
  description: "个人偏好、通知投递、交易风控与服务健康状态。",
  robots: { index: false, follow: false },
};

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
