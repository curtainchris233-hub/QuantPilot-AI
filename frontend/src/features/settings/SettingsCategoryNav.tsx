"use client";

import clsx from "clsx";
import { Activity, Database, Mail, Monitor, ShieldCheck, Users } from "lucide-react";
import type { KeyboardEvent, ReactNode } from "react";

/** 系统设置左侧「设置分类」导航：与 pages.json 08 的必需区域「设置分类」一一对应。 */
export type SettingsCategoryKey =
  | "appearance"
  | "data"
  | "notifications"
  | "trading_risk"
  | "account"
  | "system";

type CategoryMeta = {
  id: SettingsCategoryKey;
  label: string;
  hint: string;
  icon: ReactNode;
};

export const SETTINGS_CATEGORIES: CategoryMeta[] = [
  {
    id: "appearance",
    label: "外观与显示",
    hint: "界面主题、涨跌配色、默认币种与金额隐私遮罩",
    icon: <Monitor className="h-4 w-4" aria-hidden />,
  },
  {
    id: "data",
    label: "数据与行情",
    hint: "行情数据来源说明、本地数据集导入导出",
    icon: <Database className="h-4 w-4" aria-hidden />,
  },
  {
    id: "notifications",
    label: "消息与邮件",
    hint: "交易机会邮件提醒、每日早报、外部推送",
    icon: <Mail className="h-4 w-4" aria-hidden />,
  },
  {
    id: "trading_risk",
    label: "模拟交易与风控",
    hint: "三维评分权重、L1/L2 决策阈值与资金安全模式",
    icon: <ShieldCheck className="h-4 w-4" aria-hidden />,
  },
  {
    id: "account",
    label: "账户与权限",
    hint: "当前身份、访问级别与管理员入口",
    icon: <Users className="h-4 w-4" aria-hidden />,
  },
  {
    id: "system",
    label: "系统状态",
    hint: "子系统健康、连通性自检、数据源实测与诊断导出",
    icon: <Activity className="h-4 w-4" aria-hidden />,
  },
];

export function settingsTabId(id: SettingsCategoryKey): string {
  return `settings-cat-${id}`;
}

export function settingsPanelId(id: SettingsCategoryKey): string {
  return `settings-panel-${id}`;
}

export function SettingsCategoryNav({
  value,
  onChange,
}: {
  value: SettingsCategoryKey;
  onChange: (next: SettingsCategoryKey) => void;
}) {
  const focusTab = (id: SettingsCategoryKey) => {
    if (typeof document === "undefined") return;
    document.getElementById(settingsTabId(id))?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = SETTINGS_CATEGORIES.length - 1;
    const index = SETTINGS_CATEGORIES.findIndex((item) => item.id === value);
    let nextIndex: number | null = null;
    if (event.key === "ArrowDown" || event.key === "ArrowRight") {
      nextIndex = index >= last ? 0 : index + 1;
    } else if (event.key === "ArrowUp" || event.key === "ArrowLeft") {
      nextIndex = index <= 0 ? last : index - 1;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = last;
    }
    if (nextIndex === null) return;
    event.preventDefault();
    const next = SETTINGS_CATEGORIES[nextIndex];
    onChange(next.id);
    focusTab(next.id);
  };

  return (
    <nav
      data-design-region="设置分类"
      aria-label="设置分类"
      className="glass-card min-w-0 p-1.5 xl:h-full"
    >
      <div
        role="tablist"
        aria-label="设置分类导航"
        aria-orientation="vertical"
        onKeyDown={handleKeyDown}
        className="-mx-0.5 flex gap-1 overflow-x-auto px-0.5 pb-0.5 xl:mx-0 xl:block xl:overflow-visible xl:pb-0"
      >
        {SETTINGS_CATEGORIES.map((item) => {
          const active = item.id === value;
          return (
            <button
              key={item.id}
              id={settingsTabId(item.id)}
              type="button"
              role="tab"
              aria-selected={active}
              aria-controls={settingsPanelId(item.id)}
              tabIndex={active ? 0 : -1}
              title={item.hint}
              onClick={() => onChange(item.id)}
              className={clsx(
                "pressable flex shrink-0 items-center gap-2 rounded-control px-2.5 py-3.5 text-left text-label transition-colors duration-fast",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/35",
                "xl:w-full",
                active
                  ? "bg-accentSoft font-semibold text-accentStrong"
                  : "text-inkSoft hover:bg-accent/8 hover:text-ink",
              )}
            >
              <span className={active ? "text-accent" : "text-muted"}>{item.icon}</span>
              <span className="whitespace-nowrap">{item.label}</span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}
