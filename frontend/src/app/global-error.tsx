"use client";

import Link from "next/link";

/**
 * 全局错误边界（App Router 最外层）。
 *
 * 注意：`global-error` 会替换根布局，**不能假设全局样式表已加载**，
 * 因此这里使用内联样式，并把色值固定为已批准的 Apple 令牌值
 * （`Apple改版方案.md` §4：地面 #F5F5F7、表面 #FFFFFF、正文 #1D1D1F、
 * 次级 #5F5F63、细线 #E8E8ED、强调 #0071E3 / 白字）。深色跟随系统偏好。
 */
const PANEL_STYLE = {
  background: "#ffffff",
  border: "1px solid #e8e8ed",
  borderRadius: 12,
  boxShadow: "0 1px 2px rgba(0,0,0,0.04), 0 8px 24px rgba(0,0,0,0.05)",
} as const;

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="zh-CN">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 24,
          background: "#f5f5f7",
          color: "#1d1d1f",
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
          WebkitFontSmoothing: "antialiased",
        }}
      >
        <main
          style={{
            ...PANEL_STYLE,
            width: "100%",
            maxWidth: 512,
            padding: 32,
            textAlign: "center",
          }}
        >
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
            QuantPilot AI 遇到意外中断
          </h1>
          <p style={{ margin: "8px 0 0", fontSize: 14.5, lineHeight: 1.65, color: "#5f5f63" }}>
            应用外壳在渲染时发生未捕获错误。您可以立即重试恢复，或返回首页重新进入工作台。
          </p>
          {error?.message ? (
            <p
              style={{
                margin: "12px 0 0",
                padding: "8px 12px",
                borderRadius: 10,
                background: "#f5f5f7",
                border: "1px solid #e8e8ed",
                fontSize: 12.5,
                lineHeight: 1.6,
                color: "#5f5f63",
                textAlign: "left",
                wordBreak: "break-word",
              }}
            >
              {error.message}
            </p>
          ) : null}
          <div
            style={{
              marginTop: 24,
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              justifyContent: "center",
              gap: 12,
            }}
          >
            <button
              type="button"
              onClick={() => reset()}
              style={{
                minHeight: 44,
                padding: "8px 22px",
                borderRadius: 999,
                border: "1px solid transparent",
                background: "#0071e3",
                color: "#ffffff",
                fontSize: 14.5,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              立即恢复
            </button>
            <Link
              href="/"
              style={{
                minHeight: 44,
                padding: "8px 22px",
                borderRadius: 999,
                border: "1px solid #d1d1d6",
                background: "#ffffff",
                color: "#1d1d1f",
                fontSize: 14.5,
                fontWeight: 500,
                display: "inline-flex",
                alignItems: "center",
              }}
            >
              返回首页
            </Link>
          </div>
        </main>
      </body>
    </html>
  );
}
