"use client";

/**
 * 06 模拟交易 — 中部两张卡：运行中策略 / 风险预警。
 * 策略行全部来自 `/api/engine/autopilot/status` 真实部署；预警来自实时巡检 + 真实回撤读数。
 */

import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle, ChevronRight, ShieldCheck } from "lucide-react";
import { Pill, Sparkline } from "@/components/ui";
import { pct, type FleetAggregate, type RiskAlertRow, type StrategyRow } from "./paperTradingHelpers";

const ROW_LIMIT = 4;

const TYPE_TONE: Record<string, "accent" | "positive" | "caution" | "neutral"> = {
  US: "accent",
  CN: "positive",
  HK: "caution",
  CRYPTO: "neutral",
};

function typeTone(universeRef: string): "accent" | "positive" | "caution" | "neutral" {
  const key = String(universeRef || "").toLowerCase();
  if (key.includes("crypto")) return TYPE_TONE.CRYPTO;
  if (key.includes("pool:hk") || key.includes("hk")) return TYPE_TONE.HK;
  if (key.includes("pool:cn") || key.includes("cn")) return TYPE_TONE.CN;
  return TYPE_TONE.US;
}

const STATUS_TONE: Record<string, "positive" | "caution" | "negative" | "neutral"> = {
  RUNNING: "positive",
  PAUSED: "caution",
  DATA_BLOCKED: "negative",
  STOPPED: "neutral",
};

function statusTone(status: string): "positive" | "caution" | "negative" | "neutral" {
  return STATUS_TONE[status] ?? "neutral";
}

export function RunningStrategiesCard({
  aggregate,
  loading,
  onOpenAll,
}: {
  aggregate: FleetAggregate | null;
  loading: boolean;
  onOpenAll: () => void;
}) {
  const strategies = aggregate?.strategies ?? [];
  const rows = strategies.slice(0, ROW_LIMIT);
  const totalLabel = aggregate ? `${aggregate.totalCount} 套` : "不可用";

  return (
    <section
      data-design-region="运行中策略"
      aria-label="运行中策略"
      className="glass-card flex min-w-0 flex-col p-3.5"
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <h2 className="flex min-w-0 items-center gap-1.5 text-lead font-semibold tracking-tight text-ink">
          <span className="truncate">
            运行中策略（{aggregate ? (aggregate.runningCount > 0 ? aggregate.runningCount : aggregate.totalCount) : "…"}）
          </span>
          <Pill tone="accent">虚拟模拟账本</Pill>
        </h2>
        <button
          type="button"
          onClick={onOpenAll}
          className="pressable inline-flex shrink-0 items-center gap-0.5 text-nano font-semibold text-accentStrong hover:underline"
        >
          全部 {totalLabel}
          <ChevronRight className="h-3 w-3" aria-hidden />
        </button>
      </div>

      {rows.length > 0 ? (
        <div
          tabIndex={0}
          role="region"
          aria-label="策略排行表（可横向滚动查看全部列）"
          className="mt-1 min-w-0 overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
        >
          <table className="w-full min-w-[620px] border-collapse">
            <thead>
              <tr className="border-b border-line text-nano text-muted">
                <th scope="col" className="py-1.5 pr-2 text-left font-medium">
                  策略名称
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-left font-medium">
                  策略类型
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-right font-medium">
                  运行收益（全部）
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-right font-medium">
                  近20日
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-center font-medium">
                  净值曲线（运行以来）
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-center font-medium">
                  当前状态
                </th>
                <th scope="col" className="whitespace-nowrap px-1 py-1.5 text-right font-medium">
                  资金分配
                </th>
                <th scope="col" className="whitespace-nowrap py-1.5 pl-1 text-right font-medium">
                  最大回撤
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <StrategyRowView key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="mt-2 rounded-subcard border border-line bg-panelAlt px-3 py-5 text-center text-nano leading-relaxed text-muted">
          {loading ? "正在读取影子策略部署…" : "暂无运行中的模拟策略账本。"}
          <br />
          组合净值与持仓只统计已存在的真实虚拟账本，不预置策略或收益。
        </div>
      )}

      <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-nano text-muted">
        <span>按资金分配降序 · 共 {strategies.length} 套可统计账本</span>
        <span className="inline-flex items-center gap-1">
          <ShieldCheck className="h-3 w-3 text-positive" aria-hidden />
          仅模拟盘 / 虚拟资金，不连接实盘
        </span>
      </div>
    </section>
  );
}

function StrategyRowView({ row }: { row: StrategyRow }) {
  const tone = statusTone(row.status);
  return (
    <tr className="border-b border-line/60 last:border-0">
      <td className="max-w-[230px] py-[3px] pr-2">
        <div className="min-w-0">
          <span
            className="block truncate text-[12.5px] font-semibold leading-[17px] text-ink"
            title={`${row.name} · ${row.instanceLabel}${row.rank !== null ? ` · 竞技场 #${row.rank}` : ""} · 评估 ${row.evaluations} 次 · 成交 ${row.trades} 笔`}
          >
            {row.name}
          </span>
          <span
            className="num block truncate text-nano leading-[15px] text-muted"
            title={`${row.instanceLabel} · 版本标签 ${row.versionTag}`}
            data-strategy-instance={row.instanceLabel}
          >
            {row.instanceLabel}
          </span>
        </div>
      </td>
      <td className="px-1 py-[3px]">
        <Pill tone={typeTone(row.typeLabel)} className="max-w-[118px] truncate">
          {row.typeLabel}
        </Pill>
      </td>
      <td className="px-1 py-[3px] text-right">
        <span
          className={clsx(
            "num text-micro font-semibold",
            row.returnPct > 0 ? "text-up" : row.returnPct < 0 ? "text-down" : "text-inkSoft",
          )}
        >
          {pct(row.returnPct)}
        </span>
      </td>
      <td className="px-1 py-[3px] text-right">
        {row.windowPct === null ? (
          <span className="text-nano text-muted" title="后端未返回该账本逐日净值">
            历史不足
          </span>
        ) : (
          <span
            className={clsx(
              "num text-micro font-medium",
              row.windowPct > 0 ? "text-up" : row.windowPct < 0 ? "text-down" : "text-inkSoft",
            )}
          >
            {pct(row.windowPct)}
          </span>
        )}
      </td>
      <td className="px-1 py-[3px]">
        <div className="flex justify-center">
          <Sparkline
            data={row.hasCurve ? row.spark : []}
            width={74}
            height={22}
            tone={row.windowPct === null ? "accent" : row.windowPct >= 0 ? "positive" : "negative"}
            label={`${row.name} 净值曲线`}
          />
        </div>
      </td>
      <td className="px-1 py-[3px] text-center">
        <Pill tone={tone}>
          <span
            className={clsx(
              "mr-0.5 inline-block h-1.5 w-1.5 rounded-full",
              tone === "positive"
                ? "bg-positive"
                : tone === "caution"
                  ? "bg-caution"
                  : tone === "negative"
                    ? "bg-negative"
                    : "bg-muted",
            )}
            aria-hidden
          />
          {row.statusLabel}
        </Pill>
      </td>
      <td className="px-1 py-[3px] text-right">
        <span className="num text-micro font-medium text-inkSoft">{row.allocationPct.toFixed(2)}%</span>
      </td>
      <td className="py-[3px] pl-1 text-right">
        <span className="num text-micro text-down">
          {row.maxDrawdownPct === null
            ? "历史不足"
            : pct(-Math.abs(row.maxDrawdownPct), 2, false)}
        </span>
      </td>
    </tr>
  );
}

/* ------------------------------ 风险预警 ------------------------------ */

const SEVERITY_TONE: Record<RiskAlertRow["severity"], "negative" | "caution" | "accent"> = {
  高: "negative",
  中: "caution",
  低: "accent",
};

export function RiskAlertsCard({
  alerts,
  loading,
  feedHeadline,
  generatedAt,
  levelCounts,
}: {
  alerts: RiskAlertRow[];
  loading: boolean;
  feedHeadline: string | null;
  generatedAt: string | null;
  levelCounts: { L1: number; L2: number; L3: number } | null;
}) {
  return (
    <section aria-label="风险预警" className="glass-card flex min-w-0 flex-col p-3.5">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <h2 className="flex min-w-0 items-center gap-1.5 text-lead font-semibold tracking-tight text-ink">
          风险预警
          <Pill tone="neutral">实时巡检</Pill>
        </h2>
        <Link
          href="/signals?tab=alerts"
          className="inline-flex shrink-0 items-center gap-0.5 text-nano font-semibold text-accentStrong hover:underline"
        >
          全部预警
          <ChevronRight className="h-3 w-3" aria-hidden />
        </Link>
      </div>

      {alerts.length > 0 ? (
        <ul className="mt-1 min-w-0 flex-1 divide-y divide-line/60">
          {alerts.slice(0, 4).map((alert) => (
            <li key={alert.key} className="flex items-start gap-2 py-[3px]">
              <Pill tone={SEVERITY_TONE[alert.severity]} className="shrink-0">
                {alert.severity}
              </Pill>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[12.5px] font-medium leading-[17px] text-ink" title={alert.title}>
                  {alert.title}
                </div>
                <div className="truncate text-[12px] leading-[16px] text-muted" title={alert.detail}>
                  {alert.detail}
                </div>
              </div>
              <span className="num shrink-0 pt-0.5 text-nano text-muted">{alert.timeLabel}</span>
            </li>
          ))}
        </ul>
      ) : (
        <div className="mt-2 flex flex-1 flex-col items-center justify-center gap-1.5 rounded-subcard border border-line bg-panelAlt px-3 py-5 text-center">
          <ShieldCheck className="h-5 w-5 text-positive" aria-hidden />
          <div className="text-micro font-medium text-ink">暂无风险预警</div>
          <div className="text-nano leading-relaxed text-muted">
            {loading ? "正在读取实时巡检结果…" : "实时巡检未命中风控离场或异常波动条目；不伪造告警。"}
          </div>
        </div>
      )}

      <div className="mt-1 flex min-w-0 items-start gap-1 text-[12px] leading-[16px] text-muted">
        <AlertTriangle className="mt-[2px] h-3 w-3 shrink-0" aria-hidden />
        <span className="min-w-0 truncate" title={feedHeadline ?? undefined}>
          {levelCounts
            ? `巡检 L1 ${levelCounts.L1} · L3 ${levelCounts.L3}${alerts.length > 4 ? ` · 另有 ${alerts.length - 4} 条` : ""}`
            : feedHeadline || "实时巡检覆盖影子盘调仓与量价异动；L2 调仓机会不计入风险预警。"}
          {generatedAt ? ` · ${generatedAt}` : ""}
        </span>
      </div>
    </section>
  );
}
