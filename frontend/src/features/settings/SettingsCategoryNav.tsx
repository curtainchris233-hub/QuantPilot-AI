"use client";

import clsx from "clsx";
import { Database, Mail, Monitor, Plug, ShieldCheck } from "lucide-react";
import type { KeyboardEvent, ReactNode } from "react";

/** 07 系统设置 5 个顶部横向页签（07-系统设置.png）：服务接入 | 数据与任务 | 邮件与提醒 | 账户与安全 | 外观偏好。 */
export type SettingsCategoryKey =
  | "integrations"
  | "data"
  | "notifications"
  | "account"
  | "appearance"
  | "trading_risk"
  | "system";

type CategoryMeta = {
  id: SettingsCategoryKey;
  label: string;
  hint: string;
  icon: ReactNode;
};

export const SETTINGS_CATEGORIES: CategoryMeta[] = [
  {
    id: "integrations",
    label: "服务接入",
    hint: "行情源、AI 模型、Resend 邮件与 TradingView Webhook 云端密钥接入与免费额度",
    icon: <Plug className="h-4 w-4" aria-hidden />,
  },
  {
    id: "data",
    label: "数据与任务",
    hint: "行情源健康探针、云端后台任务记录与本地数据集导入导出",
    icon: <Database className="h-4 w-4" aria-hidden />,
  },
  {
    id: "notifications",
    label: "邮件与提醒",
    hint: "每日 08:00 早报、正式信号提醒与投递回执配置",
    icon: <Mail className="h-4 w-4" aria-hidden />,
  },
  {
    id: "account",
    label: "账户与安全",
    hint: "当前身份权限、实盘关闭安全锁、评分权重与风控参数",
    icon: <ShieldCheck className="h-4 w-4" aria-hidden />,
  },
  {
    id: "appearance",
    label: "外观偏好",
    hint: "深浅主题、涨跌配色、默认币种与金额隐私遮罩",
    icon: <Monitor className="h-4 w-4" aria-hidden />,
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
    <div
      role="tablist"
      aria-label="设置分类"
      data-design-region="设置分类"
      onKeyDown={handleKeyDown}
      className="flex flex-wrap items-center gap-1 border-b border-line pb-1"
    >
      {SETTINGS_CATEGORIES.map((item) => {
        const active = value === item.id || (item.id === "data" && value === "system") || (item.id === "account" && value === "trading_risk");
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
              "pressable inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-label font-medium transition-colors",
              active
                ? "border-[#1664FF] font-semibold text-[#1664FF] dark:border-accent dark:text-accent"
                : "border-transparent text-inkSoft hover:text-ink",
            )}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        );
      })}
    </div>
  );
}
