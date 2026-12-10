"use client";

import clsx from "clsx";
import {
  ClipboardList,
  Eye,
  EyeOff,
  History,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  StepBack,
  StepForward,
  Square,
} from "lucide-react";
import { Badge, Button, Pill, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";
import { IconSwap } from "@/components/motion";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { outcomeMeta } from "./trendHelpers";

/** 「历史复盘」页签：零未来函数回放控制 + 信号后验统计 + 方向记分卡入口。 */
export function TrendReplayPanel({ tw }: { tw: TrendWorkbenchState }) {
  const {
    matchedAnalysis,
    ccy,
    isReplayActive,
    cutoffIndex,
    sliderDraft,
    setSliderDraft,
    playing,
    setPlaying,
    revealOutcome,
    setRevealOutcome,
    enterReplay,
    exitReplay,
    stepReplay,
    jumpBookmark,
    setScorecardDrawerOpen,
    setBottomTab,
  } = tw;

  if (!matchedAnalysis) {
    return <div className="px-3 py-4 text-micro text-muted">正在准备回放视图…</div>;
  }

  const replay = matchedAnalysis.replay;
  const stats = matchedAnalysis.chanlun.signal_stats;
  const bookmarks = replay.signal_bookmarks || [];
  const maxIdx = Math.max(10, replay.total_bars - 2);
  const currentIdx = sliderDraft ?? replay.cutoff_index;

  const fmtOptPct = (v: number | null | undefined) =>
    v == null || !Number.isFinite(v) ? "不可用" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;

  return (
    <div className="min-h-0 overflow-y-auto p-2">
      {isReplayActive ? (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone="caution">回放中 · 下单已锁定</Pill>
              <Badge tone="accent">
                截点 #{replay.cutoff_index + 1} / {replay.total_bars}
              </Badge>
              <span className="num text-nano text-ink">{replay.cutoff_label}</span>
              <span className="num text-nano text-inkSoft">
                收盘 {fmtMoney(replay.cutoff_close, 2, ccy)}
              </span>
              <span className="num text-nano text-muted">
                未知未来 {replay.remaining_future_bars} 根
              </span>
            </div>
            <Button size="sm" variant="secondary" onClick={exitReplay} icon={<Square className="h-3 w-3" aria-hidden />}>
              退出回放
            </Button>
          </div>

          <div className="flex items-center gap-2">
            <label htmlFor="trend-replay-slider" className="sr-only">
              历史回放 K 线位置
            </label>
            <input
              id="trend-replay-slider"
              type="range"
              min={10}
              max={maxIdx}
              value={currentIdx}
              onChange={(e) => {
                setPlaying(false);
                setSliderDraft(Number(e.target.value));
              }}
              className="h-1.5 w-full cursor-pointer accent-accent"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <div className="flex flex-wrap items-center gap-1">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => jumpBookmark(-1)}
                title="跳至前一个缠论买卖点"
                icon={<SkipBack className="h-3 w-3" aria-hidden />}
              >
                上一信号
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => stepReplay(-1)}
                icon={<StepBack className="h-3 w-3" aria-hidden />}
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
                    className="h-3 w-3"
                    onIcon={<Pause className="h-3 w-3" />}
                    offIcon={<Play className="h-3 w-3" />}
                  />
                }
              >
                {playing ? "暂停推演" : "逐根推演"}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => stepReplay(1)}
                icon={<StepForward className="h-3 w-3" aria-hidden />}
              >
                进一根
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => jumpBookmark(1)}
                title="跳至后一个缠论买卖点"
                icon={<SkipForward className="h-3 w-3" aria-hidden />}
              >
                下一信号
              </Button>
            </div>
            <Button
              size="sm"
              variant={revealOutcome ? "primary" : "secondary"}
              onClick={() => setRevealOutcome((r) => !r)}
              icon={
                <IconSwap
                  active={revealOutcome}
                  className="h-3 w-3"
                  onIcon={<EyeOff className="h-3 w-3" />}
                  offIcon={<Eye className="h-3 w-3" />}
                />
              }
            >
              {revealOutcome ? "隐藏后续走势" : "揭晓后续走势"}
            </Button>
          </div>

          {revealOutcome && replay.outcome ? (
            <div className="rounded-control border border-line bg-panelSolid p-2">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <Pill tone={outcomeMeta(replay.outcome).tone}>{outcomeMeta(replay.outcome).label}</Pill>
                <div className="flex flex-wrap items-center gap-2 text-nano">
                  {replay.outcome.mfe_pct !== undefined ? (
                    <span className="num text-positive">MFE {fmtPct(replay.outcome.mfe_pct)}</span>
                  ) : null}
                  {replay.outcome.mae_pct !== undefined ? (
                    <span className="num text-negative">
                      MAE -{Math.abs(replay.outcome.mae_pct).toFixed(2)}%
                    </span>
                  ) : null}
                  {replay.outcome.forward_return_pct !== undefined ? (
                    <span className="num text-inkSoft">
                      后续区间 {fmtPct(replay.outcome.forward_return_pct)}
                    </span>
                  ) : null}
                </div>
              </div>
              <p className="mt-0.5 line-clamp-2 text-nano text-inkSoft">{replay.outcome.summary}</p>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-1.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="primary"
              onClick={() => enterReplay()}
              disabled={replay.total_bars < 15}
              icon={<History className="h-3 w-3" aria-hidden />}
            >
              进入历史回放
            </Button>
            <span className="text-nano text-muted">
              严格以截断切片重算笔/中枢/共振与风控计划，杜绝事后重绘；支持 ← / → 单步、Space 播放、Esc 退出。
            </span>
          </div>
          <button
            type="button"
            onClick={() => {
              setBottomTab("replay");
              setScorecardDrawerOpen(true);
            }}
            className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
          >
            <ClipboardList className="h-3 w-3" aria-hidden />
            方向记分卡（历史判断复盘）
          </button>
        </div>
      )}

      {bookmarks.length > 0 ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-1 border-t border-line/60 pt-1.5 text-nano">
          <span className="text-muted">一键穿越至历史买卖点：</span>
          {bookmarks.slice(-6).map((bm) => {
            const selected = isReplayActive && cutoffIndex === bm.bar_idx;
            return (
              <button
                key={`${bm.code}-${bm.bar_idx}`}
                type="button"
                aria-pressed={selected}
                title={selected ? "再次点击退出回放" : `穿越至 ${bm.label} ${bm.code}`}
                onClick={() => {
                  if (selected) exitReplay();
                  else enterReplay(bm.bar_idx);
                }}
                className={clsx(
                  "pressable num inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-medium",
                  selected
                    ? "border-accent bg-accent text-onAccent"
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

      {stats ? (
        <div className="mt-1.5 border-t border-line/60 pt-1.5">
          <div className="mb-1 flex flex-wrap items-center justify-between gap-1">
            <span className="text-nano font-semibold text-ink">
              买卖点后验统计（{stats.entry_basis_label_zh}，已扣双边成本 {stats.roundtrip_cost_pct.toFixed(2)}%）
            </span>
            <Pill tone={stats.small_sample ? "caution" : "positive"}>
              已结案样本 {stats.settled_count} 笔{stats.small_sample ? " · 小样本仅作观察" : ""}
            </Pill>
          </div>
          {stats.settled_count === 0 ? (
            <p className="text-nano text-muted">
              检测到 {stats.total_detected} 个买卖点，尚无满足后续观察窗口的已结案样本。
            </p>
          ) : (
            <div className="grid grid-cols-2 gap-1 sm:grid-cols-4">
              {[
                { label: "5 根胜率 / 均值", win: stats.overall.win_rate_5b_pct, avg: stats.overall.avg_net_ret_5b_pct },
                { label: "10 根胜率 / 均值", win: stats.overall.win_rate_10b_pct, avg: stats.overall.avg_net_ret_10b_pct },
                { label: "20 根胜率 / 均值", win: stats.overall.win_rate_20b_pct, avg: stats.overall.avg_net_ret_20b_pct },
                { label: "先达 2R 占比", win: stats.overall.hit_2r_before_stop_pct, avg: null },
              ].map((item) => (
                <div key={item.label} className="rounded-control border border-line bg-panelAlt/50 px-1.5 py-1">
                  <div className="text-nano text-muted">{item.label}</div>
                  <div className="num text-nano font-semibold text-ink">
                    {formatWinRateText(item.win, stats.settled_count) ??
                      `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
                    {item.avg !== null ? (
                      <span className={clsx("ml-1", (item.avg ?? 0) >= 0 ? "text-up" : "text-down")}>
                        {fmtOptPct(item.avg)}
                      </span>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
