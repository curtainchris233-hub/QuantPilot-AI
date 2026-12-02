"use client";

import Link from "next/link";

export function FooterNote() {
  return (
    <footer className="mt-8 border-t border-line bg-panel/65 backdrop-blur-sm">
      <div className="mx-auto flex max-w-[1620px] flex-wrap items-center justify-between gap-2 px-4 py-3.5 text-micro text-muted lg:px-6">
        <span>
          <strong className="font-semibold text-inkSoft">QuantPilot AI</strong> · 结论可追溯至真实数据，策略先经历史成本与影子盘验证，真实交易默认关闭
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <span>所有分析与模拟结果仅供个人研究参考，不构成投资建议</span>
          <span aria-hidden className="text-lineStrong">·</span>
          <Link href="/terms" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            使用条款与风险声明
          </Link>
          <Link href="/privacy" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            隐私说明
          </Link>
          <Link href="/settings" className="font-medium text-inkSoft hover:text-accentStrong hover:underline">
            系统设置与诊断
          </Link>
        </div>
      </div>
    </footer>
  );
}
