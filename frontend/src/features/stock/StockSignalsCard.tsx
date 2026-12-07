"use client";

/**
 * 07 个股详情 · 「近期策略信号」
 *
 * 数据来自 `/api/engine/formal-signals?symbol=`（与 05 信号中心同一份正式信号表）。
 * 正式信号与研究观察必须分开标注：`classification` 不是 FORMAL 的行会额外打「研究观察」，
 * 不允许把未触发/研究观察当成正式交易机会。
 */

import Link from "next/link";
import { ArrowUpRight, Signal } from "lucide-react";
import { Pill } from "@/components/ui";
import type { EngineFormalSignalItem } from "@/lib/api";
import {
  shortDateTime,
  signalActionLabel,
  signalActionTone,
  signalClassLabel,
} from "./stockHelpers";

export function StockSignalsCard({
  symbol,
  items,
  loading,
  error,
  formalCount,
  researchCount,
  limit = 3,
  footer,
}: {
  symbol: string;
  items: EngineFormalSignalItem[];
  loading: boolean;
  error: string | null;
  formalCount: number;
  researchCount: number;
  limit?: number;
  footer?: "overview" | "full";
}) {
  const rows = items.slice(0, limit);

  return (
    <section data-design-region="近期策略信号" className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pt-3">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">近期策略信号</h2>
          {items.length > 0 ? (
            <Pill tone="accent" title="只统计正式信号（FORMAL）">
              正式 {formalCount}
            </Pill>
          ) : null}
          {researchCount > 0 ? (
            <Pill tone="caution" title="研究观察不等于正式交易信号">
              研究观察 {researchCount}
            </Pill>
          ) : null}
        </div>
        <Link
          href="/signals"
          className="inline-flex items-center gap-0.5 rounded-control px-1 py-0.5 text-micro font-medium text-accentStrong hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          更多信号
          <ArrowUpRight className="h-3 w-3" aria-hidden />
        </Link>
      </div>

      {loading ? (
        <p className="px-3.5 py-5 text-center text-micro text-muted">正在读取该标的的策略信号…</p>
      ) : error ? (
        <p className="px-3.5 py-5 text-center text-micro text-muted">信号不可用：{error}</p>
      ) : rows.length === 0 ? (
        <div className="flex flex-col items-center gap-1 px-3.5 py-5 text-center">
          <Signal className="h-4 w-4 text-muted" aria-hidden />
          <p className="text-micro font-medium text-inkSoft">{symbol} 暂无正式策略信号记录</p>
          <p className="text-nano text-muted">
            当收盘触发已启用的正式策略规则时，记录将自动归档于此并同步至「信号与提醒」；下方可查看当前周期的技术结构观察点。
          </p>
        </div>
      ) : (
        <ul className="mt-2 space-y-1.5 px-3.5 pb-3">
          {rows.map((item) => {
            const cls = signalClassLabel(item.classification);
            return (
              <li key={item.signal_uid} className="flex min-w-0 items-baseline gap-2 text-micro">
                <Pill tone={signalActionTone(item.action)} className="shrink-0">
                  {signalActionLabel(item.action)}
                </Pill>
                <span className="min-w-0 flex-1 truncate">
                  <span className="font-medium text-ink" title={item.strategy_name_zh}>
                    {item.strategy_name_zh}
                  </span>
                  <span className="ml-1.5 text-muted" title={item.reason_zh}>
                    {item.reason_zh || "规则已触发"}
                  </span>
                </span>
                {cls.label !== "正式信号" ? (
                  <Pill tone={cls.tone} className="shrink-0" title="研究观察，不等于正式交易机会">
                    {cls.label}
                  </Pill>
                ) : null}
                <span className="num shrink-0 text-nano text-muted" title={item.bar_date}>
                  {shortDateTime(item.created_at)}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {footer === "full" ? (
        <div className="border-t border-line/70 px-3.5 py-2 text-nano text-muted">
          口径：信号来自不可变策略版本的收盘确认记录，参考价为收盘价，不代表当前可成交价；模拟与实盘均不自动下单。
        </div>
      ) : null}
    </section>
  );
}
