"use client";

import clsx from "clsx";
import Link from "next/link";
import { ArrowLeftRight, Binoculars, Info, Radio, ShieldAlert } from "lucide-react";
import type { NotificationChannelState, SignalScope } from "./signalTabs";

type StatsInput = {
  formalActive: number | null;
  researchActive: number | null;
  formalNew: number | null;
  researchNew: number | null;
  riskActive: number | null;
  guardianBlocked: number | null;
  virtualTrades: number | null;
  rejectedOrders: number | null;
  latestWatermarkDate: string | null;
  /** 账本触达加载上限时派生计数不完整，副标题降级为口径说明。 */
  truncated: boolean;
  loading: boolean;
  ledgerError: string | null;
  autopilotError: string | null;
  notification: NotificationChannelState;
  scope: SignalScope;
  onSelectScope: (scope: SignalScope) => void;
};

function StatValue({ value, loading }: { value: number | null; loading: boolean }) {
  if (loading) {
    return <span className="num text-[26px] font-bold leading-none text-muted">…</span>;
  }
  if (value === null || !Number.isFinite(value)) {
    return <span className="text-h3 font-semibold leading-none text-muted">不可用</span>;
  }
  return (
    <span className="num text-[26px] font-bold leading-none tracking-tight text-ink">
      {value.toLocaleString("zh-CN")}
    </span>
  );
}

function StatCard({
  region,
  label,
  icon,
  hint,
  value,
  sub,
  loading,
  selected,
  onSelect,
}: {
  region: string;
  label: string;
  icon: React.ReactNode;
  hint: string;
  value: React.ReactNode;
  sub: React.ReactNode;
  loading: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      data-design-region={region}
      aria-pressed={selected}
      title={hint}
      onClick={onSelect}
      className={clsx(
        "pressable flex min-w-0 flex-col justify-between gap-2.5 px-3.5 py-3 text-left transition-colors",
        "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        selected ? "bg-accentSoft" : "bg-panel hover:bg-panelAlt",
        loading && "opacity-90",
      )}
    >
      <span className="flex min-w-0 items-center gap-2">
        {/* 图标只做扫读辅助，不再占一个彩色方块（icons.md：图标必须挣得位置） */}
        <span
          aria-hidden
          className={clsx("shrink-0", selected ? "text-accentStrong" : "text-mutedSoft")}
        >
          {icon}
        </span>
        <span className="truncate text-label font-semibold text-ink">{label}</span>
        <Info className="h-3.5 w-3.5 shrink-0 text-muted/70" aria-hidden />
      </span>
      <span className="flex min-w-0 items-end justify-between gap-2">
        {value}
        <span className="min-w-0 truncate text-right text-nano leading-tight text-muted">{sub}</span>
      </span>
    </button>
  );
}

/**
 * 四类计数卡：数值全部来自真实接口。
 * - 正式 / 研究观察：后端账本的 formal_active_count / research_active_count。
 * - 风险提醒：真实 action = RISK_STOP 的有效信号数（不是新造分类）。
 * - 模拟成交：影子盘累计模拟成交笔数。
 * 数据缺失一律显示「不可用」，不显示 0。
 */
export function SignalStatsCards({
  formalActive,
  researchActive,
  formalNew,
  researchNew,
  riskActive,
  guardianBlocked,
  virtualTrades,
  rejectedOrders,
  latestWatermarkDate,
  truncated,
  loading,
  ledgerError,
  autopilotError,
  notification,
  scope,
  onSelectScope,
}: StatsInput) {
  const newSub = (count: number | null) => {
    if (loading) return "正在读取账本";
    if (ledgerError) return "账本读取失败";
    if (truncated) return "账本已按上限加载";
    if (count === null) return "新触发数不可用";
    return count > 0 ? `其中新触发 ${count} 条` : "暂无新触发";
  };

  const riskSub = () => {
    if (loading) return "正在读取账本";
    if (ledgerError) return "账本读取失败";
    if (truncated) return "账本已按上限加载";
    if (guardianBlocked === null) return "风控止损退出信号";
    return `另有 ${guardianBlocked} 条被守护拦截`;
  };

  const tradeSub = () => {
    if (autopilotError) return "影子盘状态不可用";
    const day = latestWatermarkDate ? `至 ${latestWatermarkDate}` : "评估日不可用";
    return rejectedOrders === null ? day : `${day} · 拦截 ${rejectedOrders} 笔`;
  };

  return (
    <div className="glass-card min-w-0 overflow-hidden">
      <div className="grid min-w-0 grid-cols-2 gap-px bg-line xl:grid-cols-4">
      <StatCard
        region="正式交易信号"
        label="正式交易信号"
        icon={<Radio className="h-4 w-4" aria-hidden />}
        hint="后端分类为正式策略信号（classification = FORMAL）且处于有效期内或新触发的条数。"
        value={<StatValue value={formalActive} loading={loading} />}
        sub={newSub(formalNew)}
        loading={loading}
        selected={scope === "FORMAL"}
        onSelect={() => onSelectScope(scope === "FORMAL" ? "ALL" : "FORMAL")}
      />
      <StatCard
        region="研究观察"
        label="研究观察"
        icon={<Binoculars className="h-4 w-4" aria-hidden />}
        hint="后端分类为研究观察（classification = RESEARCH_OBSERVE）的条数，未达到正式信号标准，不构成交易机会。"
        value={<StatValue value={researchActive} loading={loading} />}
        sub={newSub(researchNew)}
        loading={loading}
        selected={scope === "RESEARCH_OBSERVE"}
        onSelect={() => onSelectScope(scope === "RESEARCH_OBSERVE" ? "ALL" : "RESEARCH_OBSERVE")}
      />
      <StatCard
        region="风险提醒"
        label="风险提醒"
        icon={<ShieldAlert className="h-4 w-4" aria-hidden />}
        hint="后端动作字段为风控止损退出（action = RISK_STOP）的有效信号数；分类字段仍按正式/研究观察如实标注。"
        value={<StatValue value={riskActive} loading={loading} />}
        sub={riskSub()}
        loading={loading}
        selected={scope === "RISK"}
        onSelect={() => onSelectScope(scope === "RISK" ? "ALL" : "RISK")}
      />
      <div
        data-design-region="通知状态"
        className="flex min-w-0 flex-col justify-between gap-2.5 bg-panel px-3.5 py-3"
      >
        <Link
          href="/settings?tab=notifications"
          title={`${notification.detail || "查看通知通道状态"}；点击前往系统设置管理通知通道。`}
          className="flex min-w-0 items-center gap-2 rounded-[8px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <span
            aria-hidden
            className="grid h-7 w-7 shrink-0 place-items-center rounded-[9px] bg-accentSoft text-accentStrong"
          >
            <ArrowLeftRight className="h-4 w-4" aria-hidden />
          </span>
          <span className="truncate text-label font-semibold text-ink">通知状态</span>
          <Info className="h-3.5 w-3.5 shrink-0 text-muted/70" aria-hidden />
        </Link>
        <div className="flex min-w-0 items-end justify-between gap-2">
          <span className="text-[20px] font-bold leading-none text-ink">
            {notification.label}
          </span>
          <span className="min-w-0 truncate text-right text-nano leading-tight text-muted">
            {latestWatermarkDate ? `水位 ${latestWatermarkDate}` : tradeSub()}
          </span>
        </div>
      </div>
      </div>
    </div>
  );
}
