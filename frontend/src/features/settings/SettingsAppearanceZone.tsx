"use client";

import { Eye, EyeOff, Moon, Sparkles, Sun } from "lucide-react";
import type { DisplayCurrency } from "@/lib/format";
import type { ClarityMode, MarketColorScheme, ThemeMode } from "@/lib/marketColors";
import { Button, Card, Pill, SegmentedTabs } from "@/components/ui";

export function SettingsAppearanceZone({
  theme,
  onThemeChange,
  marketColorScheme,
  onMarketColorSchemeChange,
  crispMode,
  onClarityChange,
  baseCurrency,
  onBaseCurrencyChange,
  privacyMasked,
  onTogglePrivacy,
}: {
  theme: ThemeMode;
  onThemeChange: (next: ThemeMode) => void;
  marketColorScheme: MarketColorScheme;
  onMarketColorSchemeChange: (next: MarketColorScheme) => void;
  crispMode: boolean;
  onClarityChange: (next: ClarityMode) => void;
  baseCurrency: DisplayCurrency;
  onBaseCurrencyChange: (next: DisplayCurrency) => void;
  privacyMasked: boolean;
  onTogglePrivacy: () => void;
}) {
  return (
    <section aria-labelledby="zone-preferences-heading" className="space-y-2.5">
      <div className="flex items-center gap-2 px-0.5">
        <span className="glacier-accent-bar" aria-hidden />
        <h2 id="zone-preferences-heading" className="text-body font-semibold text-ink">
          1. 个人偏好（当前浏览器实时生效）
        </h2>
        <Pill tone="accent">无需登录 · 即改即存</Pill>
      </div>
      <Card>
        <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-5">
          <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex items-center justify-between text-micro font-semibold text-ink">
              <span>外观主题</span>
              {theme === "dark" ? (
                <Moon className="h-3.5 w-3.5 text-accent" aria-hidden />
              ) : (
                <Sun className="h-3.5 w-3.5 text-accent" aria-hidden />
              )}
            </div>
            <p className="text-nano text-muted">切换冰川日间浅色或深海夜间护眼配色。</p>
            <SegmentedTabs<ThemeMode>
              ariaLabel="切换浅色与深色主题"
              size="xs"
              value={theme}
              onChange={onThemeChange}
              items={[
                { id: "light", label: "浅色 Light" },
                { id: "dark", label: "深色 Dark" },
              ]}
            />
          </div>

          <div
            className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3"
            data-testid="market-color-scheme-card"
          >
            <div className="flex items-center justify-between text-micro font-semibold text-ink">
              <span>涨跌配色习惯</span>
              <span className="inline-flex items-center gap-1 text-nano font-semibold">
                <span className="text-up">涨</span>
                <span className="text-muted">/</span>
                <span className="text-down">跌</span>
              </span>
            </div>
            <p className="text-nano text-muted">
              默认红涨绿跌；仅作用于行情与 K 线，系统状态灯保持绿正常/红异常。
            </p>
            <SegmentedTabs<MarketColorScheme>
              ariaLabel="切换行情涨跌配色"
              size="xs"
              value={marketColorScheme}
              onChange={onMarketColorSchemeChange}
              items={[
                { id: "cn", label: "红涨绿跌" },
                { id: "us", label: "绿涨红跌" },
              ]}
            />
          </div>

          <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex items-center justify-between text-micro font-semibold text-ink">
              <span>材质清晰度</span>
              <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
            </div>
            <p className="text-nano text-muted">
              「实心高对比」关闭半透明毛玻璃，适合长时间盯盘阅读密集表格。
            </p>
            <SegmentedTabs<ClarityMode>
              ariaLabel="切换毛玻璃与高对比实心模式"
              size="xs"
              value={crispMode ? "crisp" : "glass"}
              onChange={onClarityChange}
              items={[
                { id: "glass", label: "冰川毛玻璃" },
                { id: "crisp", label: "实心高对比" },
              ]}
            />
          </div>

          <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex items-center justify-between text-micro font-semibold text-ink">
              <span>默认折算币种</span>
              <Pill tone="neutral">{baseCurrency}</Pill>
            </div>
            <p className="text-nano text-muted">用于影子盘净值、组合压测与周报汇总，默认人民币。</p>
            <SegmentedTabs<DisplayCurrency>
              ariaLabel="默认折算币种"
              size="xs"
              value={baseCurrency}
              onChange={onBaseCurrencyChange}
              items={[
                { id: "CNY", label: "¥ CNY" },
                { id: "USD", label: "$ USD" },
                { id: "HKD", label: "HK$" },
              ]}
            />
          </div>

          <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex items-center justify-between text-micro font-semibold text-ink">
              <span>金额隐私遮罩</span>
              {privacyMasked ? (
                <EyeOff className="h-3.5 w-3.5 text-caution" aria-hidden />
              ) : (
                <Eye className="h-3.5 w-3.5 text-positive" aria-hidden />
              )}
            </div>
            <p className="text-nano text-muted">
              快捷键 <code>⌘/Ctrl + Shift + H</code>，截图或演示时隐藏账户绝对金额。
            </p>
            <Button
              size="sm"
              variant={privacyMasked ? "primary" : "secondary"}
              onClick={onTogglePrivacy}
              className="w-full"
            >
              {privacyMasked ? "已隐藏金额（点击显示）" : "显示真实金额（点击遮罩）"}
            </Button>
          </div>
        </div>
      </Card>
    </section>
  );
}
