"use client";

import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle, Clock, Compass, Layers, Play, RefreshCw } from "lucide-react";
import { GlacierHeroBackdrop } from "@/components/GlacierArtwork";
import { MotionPanel, PriceFlash } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  DeltaText,
  ErrorBlock,
  LoadingBlock,
  Pill,
  SegmentedTabs,
  Sparkline,
  formatDateTime,
} from "@/components/ui";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { RefreshCountdownBadge } from "./RefreshCountdownBadge";
import type { WorkbenchState } from "./useWorkbenchState";
import {
  closeSeries,
  formatPulsePrice,
  normSymbol,
  qualityMeta,
  realPointCount,
  type RefreshRhythm,
} from "./workbenchHelpers";

export function WorkbenchHeroAndPulse({ wb }: { wb: WorkbenchState }) {
  const {
    pulse,
    bars,
    marketTab,
    setMarketTab,
    rhythm,
    setRhythm,
    countdownResetNonce,
    refreshing,
    macroRates,
    liveClocks,
    sseConnected,
    overviewCards,
    l1Items,
    oppCountSuffix,
    riskCountSuffix,
    loadPulse,
    handleAutoPulseTick,
    refreshAll,
  } = wb;

  return (
    <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-stretch">
      {/* Today's Investment Workbench Summary */}
      <section className="glass-card relative flex min-h-[176px] flex-col justify-between overflow-hidden px-5 py-4 xl:col-span-7">
        <GlacierHeroBackdrop />

        <div className="relative z-10 max-w-[680px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-nano font-bold uppercase tracking-[0.1em] text-accentStrong">
              今日投资工作台
            </span>
            {liveClocks.map((clk) => (
              <Pill
                key={clk.code}
                tone={clk.tone}
                title={`${clk.label} 当地时间 ${clk.localTime} · ${clk.countdownText}`}
              >
                <span suppressHydrationWarning>
                  {clk.label} {clk.phaseLabel}
                </span>
                <span className="num" suppressHydrationWarning>
                  · {clk.countdownText}
                </span>
              </Pill>
            ))}
          </div>

          <h1 className="mt-2 text-[22px] font-bold leading-snug tracking-tight text-ink sm:text-[25px]">
            看清跨市场行情、重点机会与风险
          </h1>
          <p className="mt-1 text-body text-inkSoft">
            覆盖美股、港股、A 股与加密现货，所有评分、研报与模拟交易（影子盘）均基于真实行情可核验计算，缺数直接明示。
          </p>
        </div>

        <div className="relative z-10 mt-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" size="sm" href="/signals" className="rounded-pill px-4">
              <Play className="h-3.5 w-3.5 fill-current" aria-hidden />
              今日买卖机会 ({oppCountSuffix})
            </Button>
            <Button variant="secondary" size="sm" href="/screener" className="rounded-pill">
              <Compass className="h-3.5 w-3.5 text-accent" aria-hidden />
              选股雷达
            </Button>
            <Button variant="secondary" size="sm" href="/predictions?view=report" className="rounded-pill">
              <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
              AI 研报
            </Button>
            <Button variant="secondary" size="sm" href="/signals?tab=risk" className="rounded-pill">
              <AlertTriangle
                className={clsx("h-3.5 w-3.5", l1Items.length > 0 ? "text-negative" : "text-caution")}
                aria-hidden
              />
              风险提醒 ({riskCountSuffix})
            </Button>
          </div>

          {/* Live Stream Indicator + Refresh Rhythm Pill */}
          <div className="flex flex-wrap items-center gap-1.5">
            {sseConnected ? (
              <Pill tone="positive" title="跨市场实时报价推送已连接">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-positive" aria-hidden />
                行情自动更新中
              </Pill>
            ) : null}
            <div className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid/85 p-0.5 text-nano shadow-sm">
              <Clock className="ml-1.5 h-3 w-3 text-muted" aria-hidden />
              <SegmentedTabs
                ariaLabel="自动刷新频率"
                size="xs"
                value={String(rhythm) as "0" | "60" | "300"}
                onChange={(v) => setRhythm(Number(v) as RefreshRhythm)}
                className="border-0 bg-transparent p-0 shadow-none"
                items={[
                  { id: "0", label: "手动" },
                  { id: "60", label: "60s" },
                  { id: "300", label: "5m" },
                ]}
              />
              <RefreshCountdownBadge
                rhythm={rhythm}
                resetNonce={countdownResetNonce}
                onTriggerRefresh={handleAutoPulseTick}
              />
              <button
                type="button"
                onClick={() => void refreshAll()}
                disabled={refreshing}
                aria-label="立即刷新全部"
                title="立即刷新全部行情与信号"
                className="pressable flex h-6 w-6 items-center justify-center rounded-pill text-inkSoft hover:bg-accentSoft hover:text-accentStrong"
              >
                <RefreshCw className={clsx("h-3 w-3", refreshing && "qp-spinner")} aria-hidden />
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Market Overview: Top-Right 3 Frosted Mini Cards with Lazy Sparklines */}
      <Card className="flex min-h-[176px] flex-col justify-between xl:col-span-5">
        <CardHeader
          title="市场概览"
          aside={
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedTabs
                ariaLabel="切换市场概览区域"
                value={marketTab}
                onChange={setMarketTab}
                size="xs"
                items={[
                  { id: "us", label: "美股" },
                  { id: "hk", label: "港股" },
                  { id: "cn", label: "A 股" },
                  { id: "crypto", label: "加密" },
                  { id: "macro", label: "跨资产" },
                ]}
              />
            </div>
          }
        />

        {pulse.state === "loading" ? (
          <LoadingBlock label="正在加载全球主要市场风向标…" rows={2} />
        ) : pulse.state === "error" ? (
          <ErrorBlock
            title="市场概览加载失败"
            message={pulse.error}
            retrying={refreshing}
            onRetry={() => void loadPulse(true)}
          />
        ) : (
          <MotionPanel panelKey={marketTab} className="px-4 pb-3.5">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              {overviewCards.map((card) => {
                const qm = qualityMeta(card.quality_status);
                const symKey = normSymbol(card.symbol);
                const barState = bars[symKey];
                const series = barState?.state === "ready" ? closeSeries(barState.data) : [];
                const hasSpark = realPointCount(series) >= 2;
                const sparkTone =
                  (card.change_percent ?? 0) > 0
                    ? "positive"
                    : (card.change_percent ?? 0) < 0
                      ? "negative"
                      : "accent";
                const clickable = !card.symbol.startsWith("^");
                const tile = (
                  <div className="glass-subcard pressable-tile flex h-full flex-col justify-between p-3 hover:border-accent/35">
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-micro font-medium text-inkSoft" title={card.name}>
                        {card.name}
                      </span>
                      <Pill tone={qm.tone} title={qm.hint}>
                        {qm.short}
                      </Pill>
                    </div>
                    <div className="mt-1">
                      <PriceFlash value={card.price}>
                        <div className="num text-[20px] font-bold leading-tight tracking-tight text-ink">
                          {formatPulsePrice(card)}
                        </div>
                      </PriceFlash>
                      <div className="mt-0.5 flex items-center justify-between gap-1 text-micro">
                        {card.price !== null ? (
                          <DeltaText value={card.change_percent} />
                        ) : (
                          <span className="text-muted">—</span>
                        )}
                        <span className="num text-nano text-muted">{card.label}</span>
                      </div>
                    </div>
                    <div className="mt-2 h-8 w-full">
                      {hasSpark ? (
                        <Sparkline
                          data={series}
                          width={140}
                          height={30}
                          tone={sparkTone}
                          className="h-full w-full"
                        />
                      ) : (
                        <div className="flex h-full items-center text-nano text-muted">
                          {card.symbol.startsWith("^") ? "指数快照" : "按需加载走势"}
                        </div>
                      )}
                    </div>
                  </div>
                );

                return clickable ? (
                  <Link
                    key={card.symbol}
                    href={`/stock/${encodeURIComponent(card.symbol)}`}
                    onClick={() => rememberSymbol(card.symbol)}
                  >
                    {tile}
                  </Link>
                ) : (
                  <div key={card.symbol}>{tile}</div>
                );
              })}
            </div>

            {marketTab === "macro" && macroRates?.available ? (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-line bg-panelAlt/75 px-3 py-2 text-nano">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-semibold text-accentStrong">Fed H.15 美债曲线</span>
                  {macroRates.yields["2Y"] != null ? (
                    <span className="num text-inkSoft">
                      2Y <strong className="text-ink">{macroRates.yields["2Y"].toFixed(2)}%</strong>
                    </span>
                  ) : null}
                  {macroRates.yields["10Y"] != null ? (
                    <span className="num text-inkSoft">
                      10Y <strong className="text-ink">{macroRates.yields["10Y"].toFixed(2)}%</strong>
                    </span>
                  ) : null}
                  {macroRates.spread_10y_2y != null ? (
                    <span
                      className={clsx(
                        "num font-semibold",
                        macroRates.spread_10y_2y < 0 ? "text-negative" : "text-positive",
                      )}
                    >
                      10Y-2Y {macroRates.spread_10y_2y >= 0 ? "+" : ""}
                      {macroRates.spread_10y_2y.toFixed(2)}%
                    </span>
                  ) : null}
                  {macroRates.sofr?.rate != null ? (
                    <span className="num text-inkSoft">
                      SOFR <strong className="text-ink">{macroRates.sofr.rate.toFixed(2)}%</strong>
                    </span>
                  ) : null}
                </div>
                <Pill
                  tone={
                    macroRates.inverted ? "negative" : macroRates.curve_signal === "FLAT" ? "caution" : "positive"
                  }
                >
                  {macroRates.curve_label_zh}
                </Pill>
              </div>
            ) : null}

            <div className="mt-2 flex items-center justify-between text-nano text-muted">
              <span>
                {marketTab === "us"
                  ? "美股采用 SPY / QQQ / DIA 真实 ETF 报价（非期货虚标）"
                  : marketTab === "hk"
                    ? "港股核心 ETF：盈富基金 2800.HK · 恒生科技 3033.HK"
                    : marketTab === "cn"
                      ? "A 股核心指数：沪深 300 · 创业板指"
                      : marketTab === "crypto"
                        ? "加密现货 7×24h 连续报价：BTC-USDT · ETH-USDT · SOL-USDT"
                        : "跨资产：美联储 H.15 利率曲线 · 黄金 GLD · 波动率 VIX"}
              </span>
              {pulse.data.as_of ? <span className="num">更新 {formatDateTime(pulse.data.as_of)}</span> : null}
            </div>
          </MotionPanel>
        )}
      </Card>
    </div>
  );
}
