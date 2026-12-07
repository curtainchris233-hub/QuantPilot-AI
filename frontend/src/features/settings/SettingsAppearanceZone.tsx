"use client";

import clsx from "clsx";
import { Check, Eye, EyeOff, Monitor, Save } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button, Pill } from "@/components/ui";
import type { DisplayCurrency } from "@/lib/format";
import {
  resolveMarketColorPalette,
  type ClarityMode,
  type MarketColorScheme,
  type ThemeMode,
} from "@/lib/marketColors";
import {
  settingsPanelId,
  settingsTabId,
} from "@/features/settings/SettingsCategoryNav";

/** 已落盘的外观偏好集合：全部走既有机制（localStorage + <html> 数据属性）。 */
export type SettingsAppearanceValues = {
  theme: ThemeMode;
  marketColorScheme: MarketColorScheme;
  clarity: ClarityMode;
  baseCurrency: DisplayCurrency;
  privacyMasked: boolean;
};

const VALUE_KEYS = [
  "theme",
  "marketColorScheme",
  "clarity",
  "baseCurrency",
  "privacyMasked",
] as const satisfies readonly (keyof SettingsAppearanceValues)[];

function sameValues(a: SettingsAppearanceValues, b: SettingsAppearanceValues): boolean {
  return VALUE_KEYS.every((key) => a[key] === b[key]);
}

/* ------------------------------- 单选控件 ------------------------------- */

function RadioDot({ checked }: { checked: boolean }) {
  return (
    <span
      aria-hidden
      className={clsx(
        "relative flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border-2 transition-colors duration-fast",
        checked ? "border-accent" : "border-lineStrong bg-panelSolid",
      )}
    >
      {checked ? <span className="h-2 w-2 rounded-full bg-accent" /> : null}
    </span>
  );
}

function RadioOption({
  name,
  checked,
  label,
  onSelect,
  disabled,
  hint,
}: {
  name: string;
  checked: boolean;
  label: ReactNode;
  onSelect: () => void;
  disabled?: boolean;
  hint?: string;
}) {
  return (
    <label
      className={clsx(
        "group relative flex min-h-[30px] cursor-pointer items-center gap-2 rounded-control pr-1 text-label",
        disabled ? "cursor-not-allowed opacity-70" : "hover:text-ink",
      )}
      title={hint}
    >
      <input
        type="radio"
        name={name}
        checked={checked}
        disabled={disabled}
        onChange={onSelect}
        className="peer absolute inset-0 h-full w-full cursor-pointer opacity-0"
      />
      <span className="pointer-events-none rounded-pill peer-focus-visible:ring-2 peer-focus-visible:ring-focus/45 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-panelSolid">
        <RadioDot checked={checked} />
      </span>
      <span className={clsx("pointer-events-none text-ink", checked ? "font-semibold" : "font-normal")}>
        {label}
      </span>
    </label>
  );
}

/* ------------------------------- 主题预览 ------------------------------- */

/**
 * 主题缩略预览：只用于示意「浅色/深色」视觉差异。
 * 灰色为示意画布底色（浅色 #FFFFFF / 深色 #0E1B2E，与 globals.css 的 --qp-canvas 家族一致），
 * 涨跌折线取真实语义色，随当前用户配色偏好变化。
 */
function ThemePreview({
  variant,
  accent,
  up,
  down,
}: {
  variant: "light" | "dark";
  accent: string;
  up: string;
  down: string;
}) {
  const dark = variant === "dark";
  return (
    <span
      aria-hidden
      className={clsx(
        "flex h-[62px] w-full flex-col gap-1 overflow-hidden rounded-[6px] p-1.5",
        dark ? "bg-[#0E1B2E]" : "bg-[#F3F6FC]",
      )}
    >
      <span className="flex items-center gap-1">
        <span
          className="h-1.5 w-1.5 rounded-full"
          style={{ backgroundColor: dark ? "rgba(148,196,245,0.55)" : "rgba(49,92,245,0.45)" }}
        />
        <span
          className="h-1.5 w-6 rounded-pill"
          style={{ backgroundColor: dark ? "rgba(148,196,245,0.22)" : "rgba(17,24,39,0.10)" }}
        />
      </span>
      <span className="flex items-end gap-1">
        <span className="h-3 w-1.5 rounded-sm" style={{ backgroundColor: accent }} />
        <span className="h-5 w-1.5 rounded-sm" style={{ backgroundColor: accent, opacity: 0.72 }} />
        <span className="h-2.5 w-1.5 rounded-sm" style={{ backgroundColor: accent, opacity: 0.5 }} />
        <svg viewBox="0 0 72 22" className="ml-1 h-[22px] flex-1" preserveAspectRatio="none">
          <polyline
            points="0,14 12,9 20,16 30,7 40,12 50,5 62,13 72,8"
            fill="none"
            stroke={up}
            strokeWidth="1.6"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
          <polyline
            points="0,18 12,14 20,20 30,13 40,17 50,11 62,19 72,15"
            fill="none"
            stroke={down}
            strokeWidth="1.6"
            strokeLinejoin="round"
            strokeLinecap="round"
            opacity="0.85"
          />
        </svg>
      </span>
      <span className="mt-auto flex flex-col gap-1">
        <span
          className="h-1.5 w-full rounded-pill"
          style={{ backgroundColor: dark ? "rgba(148,196,245,0.16)" : "rgba(17,24,39,0.07)" }}
        />
        <span
          className="h-1.5 w-3/5 rounded-pill"
          style={{ backgroundColor: dark ? "rgba(148,196,245,0.16)" : "rgba(17,24,39,0.07)" }}
        />
      </span>
    </span>
  );
}

/* --------------------------------- 行容器 -------------------------------- */

function Row({
  title,
  description,
  children,
  aside,
}: {
  title: string;
  description: string;
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <div className="grid gap-x-4 gap-y-1.5 border-t border-line/70 px-4 py-2.5 md:grid-cols-[minmax(0,11rem)_minmax(0,1fr)] md:items-start 2xl:grid-cols-[minmax(0,13.5rem)_minmax(0,1fr)]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <h3 className="text-label font-semibold text-ink">{title}</h3>
          {aside}
        </div>
        <p className="mt-1 text-micro leading-relaxed text-muted">{description}</p>
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/* --------------------------------- 主组件 -------------------------------- */

export function SettingsAppearanceZone({
  values,
  onSave,
}: {
  values: SettingsAppearanceValues;
  onSave: (next: SettingsAppearanceValues) => void;
}) {
  const [draft, setDraft] = useState<SettingsAppearanceValues>(values);
  const appliedRef = useRef<SettingsAppearanceValues>(values);

  // 外部改动（账号菜单切换主题、⌘+Shift+H 隐私快捷键）会改变已生效值：
  // 未被用户编辑的项跟随最新生效值，已编辑的项保留用户选择，避免静默覆盖。
  useEffect(() => {
    const prev = appliedRef.current;
    appliedRef.current = values;
    setDraft((current) => {
      const next = { ...current };
      let changed = false;
      for (const key of VALUE_KEYS) {
        if (current[key] === prev[key] && next[key] !== values[key]) {
          // @ts-expect-error 同名字段按 key 逐项赋值，联合类型在循环里无法收窄
          next[key] = values[key];
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [values]);

  const dirty = useMemo(() => !sameValues(draft, values), [draft, values]);
  const preview = useMemo(
    () => resolveMarketColorPalette(draft.theme, draft.marketColorScheme),
    [draft.theme, draft.marketColorScheme],
  );
  const patch = <K extends keyof SettingsAppearanceValues>(
    key: K,
    next: SettingsAppearanceValues[K],
  ) => setDraft((current) => ({ ...current, [key]: next }));

  return (
    <section
      data-design-region="外观与显示"
      id={settingsPanelId("appearance")}
      role="tabpanel"
      aria-labelledby={settingsTabId("appearance")}
      tabIndex={-1}
      className="glass-card min-w-0"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-1 pt-4">
        <h2 className="text-lead font-semibold tracking-tight text-ink">外观与显示</h2>
        {dirty ? <Pill tone="caution">有未保存修改</Pill> : null}
      </div>

      {/* 界面主题 */}
      <Row title="界面主题" description="选择显示主题，调整界面外观风格">
        <div className="flex flex-wrap items-start gap-2.5">
          {(
            [
              { id: "light" as const, label: "浅色" },
              { id: "dark" as const, label: "深色" },
            ]
          ).map((item) => {
            const selected = draft.theme === item.id;
            return (
              <label
                key={item.id}
                className="group relative flex w-[116px] shrink-0 cursor-pointer flex-col items-center 2xl:w-[148px]"
              >
                <input
                  type="radio"
                  name="settings-theme"
                  checked={selected}
                  onChange={() => patch("theme", item.id)}
                  className="peer absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
                />
                <span
                  className={clsx(
                    "pointer-events-none relative block w-full rounded-[10px] border-2 p-1 transition-all duration-fast peer-focus-visible:ring-2 peer-focus-visible:ring-focus/45",
                    selected
                      ? "border-accent bg-panelSolid shadow-subcard"
                      : "border-line bg-panelAlt/45 group-hover:border-lineStrong",
                  )}
                >
                  <ThemePreview
                    variant={item.id}
                    accent="rgb(var(--qp-accent-rgb))"
                    up={preview.up}
                    down={preview.down}
                  />
                  {selected ? (
                    <span className="absolute right-1.5 top-1.5 flex h-[18px] w-[18px] items-center justify-center rounded-full bg-accent text-onAccent">
                      <Check className="h-3 w-3" aria-hidden />
                    </span>
                  ) : null}
                </span>
                <span className="pointer-events-none mt-1.5 flex items-center gap-1.5">
                  <RadioDot checked={selected} />
                  <span className="text-label text-ink">{item.label}</span>
                </span>
              </label>
            );
          })}

          {/* 跟随系统：真实监听系统 prefers-color-scheme 自动切换深浅主题 */}
          <label className="group relative flex w-[116px] shrink-0 cursor-pointer flex-col items-center 2xl:w-[148px]">
            <input
              type="radio"
              name="settings-theme"
              checked={draft.theme === "system"}
              onChange={() => patch("theme", "system")}
              className="peer absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
            />
            <span
              className={clsx(
                "pointer-events-none relative block w-full rounded-[10px] border-2 p-1 transition-all duration-fast peer-focus-visible:ring-2 peer-focus-visible:ring-focus/45",
                draft.theme === "system"
                  ? "border-accent bg-panelSolid shadow-subcard"
                  : "border-line bg-panelAlt/45 group-hover:border-lineStrong",
              )}
            >
              <span
                aria-hidden
                className="flex h-[62px] w-full flex-col items-center justify-center gap-1 rounded-[6px] bg-gradient-to-r from-[#F3F6FC] via-[#E5EEF9] to-[#0E1B2E] text-ink"
              >
                <Monitor className="h-5 w-5 text-accent" aria-hidden />
              </span>
              {draft.theme === "system" ? (
                <span className="absolute right-1.5 top-1.5 flex h-[18px] w-[18px] items-center justify-center rounded-full bg-accent text-onAccent">
                  <Check className="h-3 w-3" aria-hidden />
                </span>
              ) : null}
            </span>
            <span className="pointer-events-none mt-1.5 flex items-center gap-1.5">
              <RadioDot checked={draft.theme === "system"} />
              <span className="text-label text-ink">跟随系统</span>
            </span>
          </label>
        </div>
      </Row>

      {/* 涨跌配色 */}
      <Row
        title="涨跌配色"
        description="只改变行情与 K 线的涨跌颜色，不改变系统状态语义；正常、降级、过期、异常和未知各有独立状态。"
      >
        <div
          data-testid="market-color-scheme-card"
          className="flex flex-wrap items-center gap-x-5 gap-y-2"
        >
          <RadioOption
            name="settings-market-colors"
            checked={draft.marketColorScheme === "us"}
            onSelect={() => patch("marketColorScheme", "us")}
            label="绿涨红跌（推荐）"
          />
          <RadioOption
            name="settings-market-colors"
            checked={draft.marketColorScheme === "cn"}
            onSelect={() => patch("marketColorScheme", "cn")}
            label="红涨绿跌"
          />
          <span className="ml-auto flex items-center gap-1.5" aria-live="polite">
            <span
              className="rounded-control px-2 py-0.5 text-label font-semibold"
              style={{ color: preview.upInk, backgroundColor: preview.upSoft }}
            >
              +2.31%
            </span>
            <span
              className="rounded-control px-2 py-0.5 text-label font-semibold"
              style={{ color: preview.downInk, backgroundColor: preview.downSoft }}
            >
              -1.08%
            </span>
          </span>
        </div>
      </Row>

      {/* 默认币种 */}
      <Row title="默认币种" description="金额与估值的默认显示币种">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          {(
            [
              { id: "CNY" as const, label: "CNY（人民币）" },
              { id: "USD" as const, label: "USD（美元）" },
              { id: "HKD" as const, label: "HKD（港币）" },
            ]
          ).map((item) => (
            <RadioOption
              key={item.id}
              name="settings-base-currency"
              checked={draft.baseCurrency === item.id}
              onSelect={() => patch("baseCurrency", item.id)}
              label={item.label}
            />
          ))}
        </div>
        <p className="mt-1 text-nano text-muted">
          用于组合净值、压测与周报的折算口径；行情原始报价币种不变。
        </p>
      </Row>

      {/* 金额隐私遮罩 */}
      <Row title="金额隐私遮罩" description="开启后，敏感的资金与资产金额以遮罩显示">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            type="button"
            role="switch"
            aria-checked={draft.privacyMasked}
            aria-label="金额隐私遮罩"
            onClick={() => patch("privacyMasked", !draft.privacyMasked)}
            className={clsx(
              "pressable relative inline-flex h-6 w-11 shrink-0 items-center rounded-pill border transition-colors duration-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/45",
              draft.privacyMasked
                ? "border-accent bg-accent"
                : "border-lineStrong bg-panelAlt",
            )}
          >
            <span
              aria-hidden
              className={clsx(
                "absolute h-[18px] w-[18px] rounded-full bg-white shadow-sm transition-all duration-fast",
                draft.privacyMasked ? "left-[22px]" : "left-[3px]",
              )}
            />
          </button>
          <span className="text-label text-inkSoft">
            {draft.privacyMasked ? "已开启" : "已关闭"}
          </span>
          <span className="ml-auto flex items-center gap-2 rounded-control border border-line bg-panelAlt/60 px-2.5 py-1.5">
            <span className="text-micro text-muted">账户资产</span>
            <span className="num text-label font-semibold text-ink">
              {draft.privacyMasked ? "******" : "显示真实金额"}
            </span>
            <span className="text-micro text-muted">{draft.baseCurrency}</span>
            {draft.privacyMasked ? (
              <EyeOff className="h-3.5 w-3.5 text-muted" aria-hidden />
            ) : (
              <Eye className="h-3.5 w-3.5 text-positive" aria-hidden />
            )}
          </span>
        </div>
        <p className="mt-1 text-nano text-muted">
          快捷键 <code>⌘/Ctrl + Shift + H</code> 可随时切换；截图或演示时建议开启。
        </p>
      </Row>

      {/* 界面材质（真实能力：毛玻璃 / 实心高对比） */}
      <Row
        title="界面材质"
        description="毛玻璃半透明或实心高对比；阅读密集表格建议实心"
      >
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <RadioOption
            name="settings-clarity"
            checked={draft.clarity === "glass"}
            onSelect={() => patch("clarity", "glass")}
            label="冰川毛玻璃"
          />
          <RadioOption
            name="settings-clarity"
            checked={draft.clarity === "crisp"}
            onSelect={() => patch("clarity", "crisp")}
            label="实心高对比（推荐阅读）"
          />
        </div>
      </Row>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 px-4 py-3">
        <span className="text-nano text-muted">
          偏好保存在本机浏览器，点击保存后立即生效；刷新或重开页面后保持。
        </span>
        <Button
          variant="primary"
          size="sm"
          icon={<Save className="h-3.5 w-3.5" aria-hidden />}
          onClick={() => onSave(draft)}
        >
          保存设置
        </Button>
      </div>
    </section>
  );
}
