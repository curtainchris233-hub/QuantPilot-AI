"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import clsx from "clsx";
import {
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  History,
  Layers,
  Link2,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  Sparkles,
} from "lucide-react";
import type { ChanlunPreset } from "@/lib/api";
import { DynamicChanlunChart as ChanlunChart } from "@/components/charts/dynamicCharts";
import { Collapsible, IconSwap, InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtMoney,
  fmtPct,
} from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { INTERVAL_OPTIONS, LAYER_META, PRESET_OPTIONS, outcomeMeta } from "./trendHelpers";

const ChanlunEventStudyCard = dynamic(
  () => import("./ChanlunEventStudyCard").then((m) => m.ChanlunEventStudyCard),
  { loading: () => <div className="glass-card min-h-[160px] p-4" /> },
);
const ChanlunPendingCard = dynamic(
  () => import("@/components/ChanlunPendingCard").then((m) => m.ChanlunPendingCard),
  { loading: () => <div className="glass-card min-h-[160px] p-4" /> },
);
const DirectionScorecardPanel = dynamic(
  () => import("@/components/DirectionScorecardPanel").then((m) => m.DirectionScorecardPanel),
  { loading: () => <div className="glass-card min-h-[180px] p-4" /> },
);

export function TrendCenterStage({ tw }: { tw: TrendWorkbenchState }) {
  const {
    canAccessPrivate,
    canMutateLocalResearch,
    symbol,
    interval,
    linkedMtf,
    setLinkedMtf,
    linkedCrosshairTime,
    setLinkedCrosshairTime,
    preset,
    setPreset,
    maFilter,
    setMaFilter,
    sliderDraft,
    setSliderDraft,
    playing,
    setPlaying,
    revealOutcome,
    setRevealOutcome,
    layers,
    loading,
    refreshing,
    error,
    matchedAnalysis,
    isReplayActive,
    companionSpec,
    linkedMtfQuery,
    matchedLinkedAnalysis,
    selectedIndicatorRef,
    setSelectedIndicatorRef,
    showLedgerSignals,
    setShowLedgerSignals,
    indicatorLibQuery,
    customIndicatorsQuery,
    indicatorOverlayQuery,
    symbolLedgerSignalsQuery,
    ccy,
    confirmedStrokeCount,
    loadAnalysis,
    handleIntervalChange,
    toggleLayer,
    enterReplay,
    exitReplay,
    stepReplay,
    handleJumpToScorecardCutoff,
    jumpBookmark,
  } = tw;

  return (
    <div className="order-1 min-w-0 space-y-3 xl:order-2">
      <Card>
        {/* Chart Toolbar: Timeframes + Chanlun Pro Presets + Layer Toggles */}
        <div className="space-y-2 border-b border-line px-3 py-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedTabs
                ariaLabel="K 线周期切换"
                size="xs"
                value={interval}
                onChange={handleIntervalChange}
                items={INTERVAL_OPTIONS.map((opt) => ({ id: opt.id, label: opt.label }))}
              />

              <SegmentedTabs
                ariaLabel="缠论成笔口径切换"
                size="xs"
                variant="frosted"
                value={preset}
                onChange={(next) => setPreset(next as ChanlunPreset)}
                items={PRESET_OPTIONS.map((opt) => ({ id: opt.id, label: opt.label }))}
              />

              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  aria-pressed={maFilter}
                  onClick={() => setMaFilter((v) => !v)}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                    maFilter
                      ? "border-caution/45 bg-cautionSoft text-caution"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  MA60 逆势标注
                </button>
                <InfoTip text="开启后不隐藏逆势买卖点，仅对低于 MA60 的买点或高于 MA60 的卖点附加逆势风险标签，兼顾抄底一买与顺势风控。" />
              </div>

              <button
                type="button"
                aria-pressed={linkedMtf}
                onClick={() => {
                  setLinkedMtf((v) => !v);
                  setLinkedCrosshairTime(null);
                }}
                className={clsx(
                  "pressable inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                  linkedMtf
                    ? "border-accent/45 bg-accentSoft text-accentStrong"
                    : "border-line bg-panelSolid text-muted hover:text-ink",
                )}
                title="开启 1d / 4h / 1h 双周期因果联动十字准星对比"
              >
                <Link2 className="h-3 w-3" aria-hidden />
                MTF 联动 ({companionSpec.label})
              </button>
            </div>

            {matchedAnalysis ? (
              <span className="num inline-flex items-center gap-1 text-nano text-muted">
                <span>
                  确认笔 {confirmedStrokeCount} · 中枢 {matchedAnalysis.chanlun.zhongshu.length} · 信号{" "}
                  {matchedAnalysis.chanlun.signals.length}
                </span>
                <InfoTip text="中枢是连续三笔价格重叠形成的多空筹码密集区 [ZD, ZG]。实用新笔需 4 合并 K 成笔，严格五K采用经典 5 合并 K 两阶段扫描并过滤孤立噪点。" />
              </span>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-1" aria-label="缠论画线图层开关">
            <Layers className="mr-0.5 h-3.5 w-3.5 text-muted" aria-hidden />
            {LAYER_META.map((l) => {
              const on = layers[l.key];
              return (
                <button
                  key={l.key}
                  type="button"
                  title={l.hint}
                  aria-pressed={on}
                  onClick={() => toggleLayer(l.key)}
                  className={clsx(
                    "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors duration-fast",
                    on
                      ? "border-accent/40 bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-muted hover:text-ink",
                  )}
                >
                  {l.label}
                </button>
              );
            })}
          </div>

          <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-nano">
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 font-medium text-inkSoft">
                <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                叠加趋势指标
              </span>
              <select
                aria-label="选择要叠加到 K 线的趋势指标"
                value={selectedIndicatorRef}
                onChange={(e) => setSelectedIndicatorRef(e.target.value)}
                className="h-9 sm:h-7 w-full min-w-0 max-w-full rounded-control border border-lineStrong bg-panelSolid px-2 text-nano text-ink outline-none focus:border-accent sm:w-auto sm:max-w-[260px]"
              >
                <option value="">不叠加额外指标（仅看走势结构 + MACD）</option>
                <optgroup label="内置常用指标">
                  {(indicatorLibQuery.data?.indicators || []).map((ind) => (
                    <option key={ind.id} value={`tpl:${ind.id}`}>
                      {ind.name_zh}
                    </option>
                  ))}
                </optgroup>
                {(customIndicatorsQuery.data?.items || []).length > 0 ? (
                  <optgroup label="我保存的自定义指标">
                    {(customIndicatorsQuery.data?.items || []).map((src) => (
                      <option key={src.id} value={`src:${src.id}`}>
                        {src.name_zh}
                      </option>
                    ))}
                  </optgroup>
                ) : null}
              </select>
              {selectedIndicatorRef ? (
                <button
                  type="button"
                  onClick={() => setSelectedIndicatorRef("")}
                  className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-muted hover:text-ink"
                >
                  清除指标
                </button>
              ) : null}
              {indicatorOverlayQuery.isFetching ? (
                <Badge tone="neutral">计算指标中…</Badge>
              ) : indicatorOverlayQuery.data ? (
                <Badge tone="accent">
                  已叠：{indicatorOverlayQuery.data.name_zh}（历史点位 {indicatorOverlayQuery.data.signals.length}）
                </Badge>
              ) : null}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {canAccessPrivate ? (
                <>
                  <button
                    type="button"
                    aria-pressed={showLedgerSignals}
                    onClick={() => setShowLedgerSignals((v) => !v)}
                    className={clsx(
                      "pressable inline-flex items-center gap-1 rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                      showLedgerSignals
                        ? "border-positive/45 bg-positiveSoft/70 text-positive"
                        : "border-line bg-panelSolid text-muted hover:text-ink",
                    )}
                    title="在 K 线上标注当前标的已入账的正式或影子策略买卖点，与指标预览点位严格分色区分"
                  >
                    策略账本信号
                    {symbolLedgerSignalsQuery.data ? ` (${symbolLedgerSignalsQuery.data.items.length})` : ""}
                  </button>
                  {(symbolLedgerSignalsQuery.data?.items.length || 0) > 0 ? (
                    <Link href="/signals?tab=formal" className="pressable text-accent hover:underline">
                      查看信号账本 →
                    </Link>
                  ) : null}
                </>
              ) : (
                <span className="text-muted">圆点=指标历史回溯预览</span>
              )}
            </div>
          </div>
        </div>

        {isReplayActive && matchedAnalysis ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-caution/40 bg-cautionSoft/45 px-3 py-2 text-micro">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone="caution">历史回放模式生效中 · 下单已锁定</Pill>
              <span className="font-semibold text-ink">
                当前截断日期：<span className="num">{matchedAnalysis.replay.cutoff_label}</span>
              </span>
              <span className="num text-inkSoft">
                截点收盘 {fmtMoney(matchedAnalysis.replay.cutoff_close, 2, ccy)} · 隐藏后续{" "}
                {matchedAnalysis.replay.remaining_future_bars} 根 K 线（零未来函数重算）
              </span>
            </div>
            <Button size="sm" variant="secondary" onClick={exitReplay}>
              退出回放返回最新 K 线
            </Button>
          </div>
        ) : null}

        {matchedAnalysis?.degraded_interval_note ? (
          <div className="border-b border-line px-3 py-2">
            <Notice tone="info">{matchedAnalysis.degraded_interval_note}</Notice>
          </div>
        ) : null}

        {loading && !matchedAnalysis ? (
          <LoadingBlock label={`正在计算 ${symbol} 缠论分型/笔/中枢与三周期共振…`} rows={8} />
        ) : error ? (
          <ErrorBlock
            title="趋势结构计算失败"
            message={error}
            onRetry={() => loadAnalysis({ forceRefresh: true })}
          />
        ) : matchedAnalysis ? (
          <div className={clsx("space-y-3 p-2.5 transition-opacity duration-fast", refreshing && "opacity-75")}>
            <ChanlunChart
              bars={matchedAnalysis.chanlun.bars}
              symbol={matchedAnalysis.canonical_symbol}
              ghostFutureBars={matchedAnalysis.replay.ghost_future_bars}
              fractals={matchedAnalysis.chanlun.fractals}
              strokes={matchedAnalysis.chanlun.strokes}
              segments={matchedAnalysis.chanlun.segments}
              zhongshu={matchedAnalysis.chanlun.zhongshu}
              signals={matchedAnalysis.chanlun.signals}
              pending={matchedAnalysis.chanlun.pending || []}
              plan={matchedAnalysis.plan}
              layers={layers}
              currency={ccy}
              intervalLabel={matchedAnalysis.interval_label}
              isIntraday={
                matchedAnalysis.effective_interval === "60m" ||
                matchedAnalysis.effective_interval === "4h" ||
                matchedAnalysis.effective_interval === "240m"
              }
              replayMode={isReplayActive}
              replayCutoffLabel={matchedAnalysis.replay.cutoff_label}
              linkedCrosshairTime={linkedMtf ? linkedCrosshairTime : null}
              onCrosshairTimeChange={linkedMtf ? setLinkedCrosshairTime : undefined}
              indicatorOverlay={selectedIndicatorRef ? indicatorOverlayQuery.data || null : null}
              ledgerSignals={
                canAccessPrivate && showLedgerSignals ? symbolLedgerSignalsQuery.data?.items || [] : []
              }
              height={420}
            />

            {linkedMtf ? (
              <div className="rounded-subcard border border-accent/30 bg-panelAlt/40 p-2.5">
                <div className="mb-2 flex items-center justify-between text-nano">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-accentStrong">
                    <Link2 className="h-3.5 w-3.5" aria-hidden />
                    联动次周期（{companionSpec.label} · {companionSpec.id}）因果十字准星对齐
                  </span>
                  <span className="text-muted">仅对齐已闭合完成 K 线，杜绝高周期前视</span>
                </div>
                {linkedMtfQuery.isLoading ? (
                  <LoadingBlock label={`正在同步 ${symbol} ${companionSpec.label} 结构…`} rows={3} />
                ) : matchedLinkedAnalysis ? (
                  <ChanlunChart
                    bars={matchedLinkedAnalysis.chanlun.bars}
                    symbol={matchedLinkedAnalysis.canonical_symbol}
                    fractals={matchedLinkedAnalysis.chanlun.fractals}
                    strokes={matchedLinkedAnalysis.chanlun.strokes}
                    segments={matchedLinkedAnalysis.chanlun.segments}
                    zhongshu={matchedLinkedAnalysis.chanlun.zhongshu}
                    signals={matchedLinkedAnalysis.chanlun.signals}
                    pending={matchedLinkedAnalysis.chanlun.pending || []}
                    plan={matchedLinkedAnalysis.plan}
                    layers={layers}
                    currency={ccy}
                    intervalLabel={matchedLinkedAnalysis.interval_label}
                    isIntraday={
                      matchedLinkedAnalysis.effective_interval === "60m" ||
                      matchedLinkedAnalysis.effective_interval === "4h" ||
                      matchedLinkedAnalysis.effective_interval === "240m"
                    }
                    replayMode={isReplayActive}
                    linkedCrosshairTime={linkedCrosshairTime}
                    onCrosshairTimeChange={setLinkedCrosshairTime}
                    height={280}
                  />
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}
      </Card>

      {matchedAnalysis?.chanlun.signal_stats ? (
        <ChanlunEventStudyCard
          stats={matchedAnalysis.chanlun.signal_stats}
          intervalLabel={matchedAnalysis.interval_label}
        />
      ) : null}

      {matchedAnalysis ? (
        <ChanlunPendingCard
          pending={matchedAnalysis.chanlun.pending || []}
          divergences={matchedAnalysis.chanlun.divergences || []}
          diagnostics={matchedAnalysis.chanlun.diagnostics}
          currency={ccy}
          onJumpBar={enterReplay}
          totalBars={matchedAnalysis.replay.total_bars}
        />
      ) : null}

      {matchedAnalysis ? (
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <History className="h-4 w-4 text-accent" aria-hidden />
                历史回放检验台 · 「当时到底能不能看出来？」
              </span>
            }
            description="严格以截断切片重算笔/中枢、共振与风控计划，杜绝事后重绘；支持键盘 ← / → 单步、Space 播放、Esc 退出。"
            aside={
              isReplayActive ? (
                <Button size="sm" variant="secondary" onClick={exitReplay}>
                  退出回放返回最新
                </Button>
              ) : (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => enterReplay()}
                  disabled={matchedAnalysis.replay.total_bars < 15}
                  icon={<History className="h-3.5 w-3.5" aria-hidden />}
                >
                  进入历史回放
                </Button>
              )
            }
          />

          {(matchedAnalysis.replay.signal_bookmarks || []).length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-3 py-2 text-nano">
              <span className="text-muted">一键穿越至历史买卖点：</span>
              {(matchedAnalysis.replay.signal_bookmarks || []).slice(-6).map((bm) => {
                const selected = isReplayActive && matchedAnalysis.replay.cutoff_index === bm.bar_idx;
                return (
                  <button
                    key={`${bm.code}-${bm.bar_idx}`}
                    type="button"
                    aria-pressed={selected}
                    title={selected ? "再次点击退出回放" : `穿越至 ${bm.label} ${bm.code}`}
                    onClick={() => (selected ? exitReplay() : enterReplay(bm.bar_idx))}
                    className={clsx(
                      "pressable num inline-flex items-center gap-1 rounded border px-2 py-0.5 font-medium transition-colors duration-fast",
                      selected
                        ? "border-accent bg-accent text-white"
                        : bm.side === "BUY"
                          ? "border-positive/30 bg-positiveSoft text-positive hover:border-positive"
                          : "border-negative/30 bg-negativeSoft text-negative hover:border-negative",
                    )}
                  >
                    <span>{bm.code}</span>
                    <span className="opacity-85">{bm.label}</span>
                  </button>
                );
              })}
            </div>
          ) : null}

          <Collapsible open={isReplayActive}>
            <div className="space-y-2.5 border-t border-line bg-panelAlt/60 px-3 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">
                    截点 #{matchedAnalysis.replay.cutoff_index + 1} / {matchedAnalysis.replay.total_bars}
                  </Badge>
                  <span className="num font-semibold text-ink">{matchedAnalysis.replay.cutoff_label}</span>
                  <span className="num text-inkSoft">
                    收盘 {fmtMoney(matchedAnalysis.replay.cutoff_close, 2, ccy)}
                  </span>
                </div>
                <span className="num text-nano text-muted">
                  截点后还有 {matchedAnalysis.replay.remaining_future_bars} 根未知 K 线
                </span>
              </div>

              <div className="flex items-center gap-2">
                <label htmlFor="replay-cutoff-slider" className="sr-only">
                  历史回放 K 线位置滑块
                </label>
                <input
                  id="replay-cutoff-slider"
                  type="range"
                  min={10}
                  max={Math.max(10, matchedAnalysis.replay.total_bars - 2)}
                  value={sliderDraft ?? matchedAnalysis.replay.cutoff_index}
                  onChange={(e) => {
                    setPlaying(false);
                    setSliderDraft(Number(e.target.value));
                  }}
                  className="h-1.5 w-full cursor-pointer accent-accent"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => jumpBookmark(-1)}
                    title="跳至前一个缠论买卖点"
                    icon={<SkipBack className="h-3.5 w-3.5" aria-hidden />}
                  >
                    上一信号
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => stepReplay(-1)}
                    icon={<ChevronLeft className="h-3.5 w-3.5" aria-hidden />}
                  >
                    退一根
                  </Button>
                  <Button
                    size="sm"
                    variant={playing ? "secondary" : "primary"}
                    onClick={() => setPlaying((p) => !p)}
                    icon={
                      <IconSwap
                        active={playing}
                        className="h-3.5 w-3.5"
                        onIcon={<Pause className="h-3.5 w-3.5" />}
                        offIcon={<Play className="h-3.5 w-3.5" />}
                      />
                    }
                  >
                    {playing ? "暂停推演" : "逐根推演"}
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => stepReplay(1)}>
                    进一根
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden />
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => jumpBookmark(1)}
                    title="跳至后一个缠论买卖点"
                  >
                    下一信号
                    <SkipForward className="h-3.5 w-3.5" aria-hidden />
                  </Button>
                </div>

                <Button
                  size="sm"
                  variant={revealOutcome ? "primary" : "secondary"}
                  onClick={() => setRevealOutcome((r) => !r)}
                  icon={
                    <IconSwap
                      active={revealOutcome}
                      className="h-3.5 w-3.5"
                      onIcon={<EyeOff className="h-3.5 w-3.5" />}
                      offIcon={<Eye className="h-3.5 w-3.5" />}
                    />
                  }
                >
                  {revealOutcome ? "隐藏后续走势" : "揭晓后续走势与胜负"}
                </Button>
              </div>

              <Collapsible open={Boolean(revealOutcome && matchedAnalysis.replay.outcome)}>
                {matchedAnalysis.replay.outcome ? (
                  <div className="rounded-control border border-lineStrong bg-panelSolid p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Pill tone={outcomeMeta(matchedAnalysis.replay.outcome).tone}>
                          {outcomeMeta(matchedAnalysis.replay.outcome).label}
                        </Pill>
                        {matchedAnalysis.replay.outcome.outcome_label ? (
                          <span className="num text-nano text-muted">
                            结果发生于 {matchedAnalysis.replay.outcome.outcome_label}
                          </span>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-3 text-nano">
                        {matchedAnalysis.replay.outcome.mfe_pct !== undefined ? (
                          <span className="num inline-flex items-center gap-1 text-positive">
                            <span>最大顺向 MFE {fmtPct(matchedAnalysis.replay.outcome.mfe_pct)}</span>
                            <InfoTip text="MFE（最大顺向浮盈）为入场后曾经达到过的最高有利涨幅；MAE（最大逆向浮亏）为曾经承受过的最大不利回撤。" />
                          </span>
                        ) : null}
                        {matchedAnalysis.replay.outcome.mae_pct !== undefined ? (
                          <span className="num text-negative">
                            最大逆向 MAE -{Math.abs(matchedAnalysis.replay.outcome.mae_pct).toFixed(2)}%
                          </span>
                        ) : null}
                        {matchedAnalysis.replay.outcome.forward_return_pct !== undefined ? (
                          <span className="num text-inkSoft">
                            后续区间涨跌 {fmtPct(matchedAnalysis.replay.outcome.forward_return_pct)}
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <p className="mt-1.5 text-label text-inkSoft">
                      {matchedAnalysis.replay.outcome.summary}
                    </p>
                  </div>
                ) : null}
              </Collapsible>
            </div>
          </Collapsible>
        </Card>
      ) : null}

      {matchedAnalysis ? (
        <DirectionScorecardPanel
          symbol={matchedAnalysis.canonical_symbol}
          interval={matchedAnalysis.effective_interval || interval}
          anchorPrice={matchedAnalysis.replay.cutoff_close}
          stopPrice={matchedAnalysis.plan.stop_loss}
          targetPrice={matchedAnalysis.plan.target_1}
          defaultDirection={
            matchedAnalysis.resonance.stance === "BULLISH"
              ? "UP"
              : matchedAnalysis.resonance.stance === "BEARISH"
                ? "DOWN"
                : "NEUTRAL"
          }
          currency={ccy}
          canMutate={canMutateLocalResearch}
          onJumpToCutoffUtc={handleJumpToScorecardCutoff}
        />
      ) : null}
    </div>
  );
}
