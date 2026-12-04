"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { BellPlus, FlaskConical, Search, Sparkles } from "lucide-react";
import {
  ApiError,
  backtestEngineSignal,
  createEngineSubscription,
  fetchEnginePatterns,
  scanEnginePatterns,
  type EnginePatternCatalogResponse,
  type EnginePatternScanResponse,
  type EngineSignalBacktestResponse,
  type ScreenerPoolSpec,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtNumber,
  LoadingBlock,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import {
  PATTERN_BACKTEST_MAX_SYMBOLS,
  PATTERN_SELECTION_LIMIT,
  PATTERN_SCAN_MAX_SYMBOLS,
  analyzePatternScanCoverage,
  patternSelectionSummary,
  resolvePatternUniverseScope,
  togglePatternSelection,
} from "@/features/screener/patternRadarHelpers";

type Props = {
  watchlistGroups: ScreenerPoolSpec[];
  defaultUniverseRef?: string;
  watchlistTotal?: number | null;
};

const QUICK_COMBOS: { label: string; keys: string[]; mode: "AND" | "OR"; desc: string }[] = [
  { label: "蓄势突破雷达", keys: ["vol_contraction_squeeze", "bollinger_squeeze_break", "vol_confirmed_breakout"], mode: "OR", desc: "缩量挤压蓄势 / 布林收口突破 / 放量创20日新高" },
  { label: "回踩均线低吸", keys: ["pullback_ma20_hold", "rsi_oversold_turn", "hammer_reversal"], mode: "OR", desc: "多头回踩20日线止跌 / 超卖拐头 / 低位锤头" },
  { label: "强势形态共振", keys: ["breakout_20d_high", "price_volume_resonance"], mode: "AND", desc: "同时满足突破20日前高且量价资金齐升" },
  { label: "高位风险预警", keys: ["high_vol_stalling", "shooting_star", "supertrend_flip_bear"], mode: "OR", desc: "高位放量滞涨 / 流星线 / 超级趋势翻空" },
];

export function PatternRadarPanel({
  watchlistGroups,
  defaultUniverseRef,
  watchlistTotal = null,
}: Props) {
  const { toast } = useToast();
  const { canMutate } = useViewer();
  const [catalog, setCatalog] = useState<EnginePatternCatalogResponse | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [catalogReloadNonce, setCatalogReloadNonce] = useState(0);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([
    "vol_contraction_squeeze",
    "breakout_20d_high",
    "pullback_ma20_hold",
  ]);
  const [matchMode, setMatchMode] = useState<"OR" | "AND">("OR");
  const [universeRef, setUniverseRef] = useState<string>(
    defaultUniverseRef || (watchlistGroups[0]?.id ?? "pool:US"),
  );
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<EnginePatternScanResponse | null>(null);
  const [scanScopeTotal, setScanScopeTotal] = useState<number | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  const [btLoading, setBtLoading] = useState(false);
  const [btResult, setBtResult] = useState<EngineSignalBacktestResponse | null>(null);
  const [btError, setBtError] = useState<string | null>(null);
  const [subscribing, setSubscribing] = useState(false);

  useEffect(() => {
    setCatalogLoading(true);
    setCatalogError(null);
    fetchEnginePatterns()
      .then((data) => {
        setCatalog(data);
        setCatalogError(null);
      })
      .catch((e) => {
        setCatalog(null);
        setCatalogError((e as ApiError)?.message || "形态目录读取失败");
      })
      .finally(() => setCatalogLoading(false));
  }, [catalogReloadNonce]);

  useEffect(() => {
    if (!universeRef && watchlistGroups.length > 0) {
      setUniverseRef(watchlistGroups[0].id);
    }
  }, [universeRef, watchlistGroups]);

  const patternTotal = useMemo(() => {
    if (!catalog) return null;
    const counted = catalog.groups.reduce(
      (total, group) => total + group.patterns.length,
      0,
    );
    return Math.max(0, catalog.total_patterns || counted);
  }, [catalog]);

  const scope = useMemo(
    () =>
      resolvePatternUniverseScope({
        universeRef,
        watchlistGroups,
        watchlistTotal,
        scanLimit: PATTERN_SCAN_MAX_SYMBOLS,
      }),
    [universeRef, watchlistGroups, watchlistTotal],
  );

  const toggleKey = (key: string) => {
    const next = togglePatternSelection(selectedKeys, key);
    if (next.limitReached) {
      toast({
        tone: "warn",
        title: `最多选择 ${PATTERN_SELECTION_LIMIT} 个形态`,
        description: `已选 ${selectedKeys.length} 个；请先取消一个已选形态。`,
      });
      return;
    }
    setSelectedKeys(next.keys);
  };

  const handleScan = async () => {
    if (selectedKeys.length === 0) {
      toast({ tone: "danger", title: "请至少勾选 1 个 K 线或结构形态" });
      return;
    }
    setScanning(true);
    setScanError(null);
    setScanResult(null);
    setScanScopeTotal(scope.knownTotal);
    try {
      const res = await scanEnginePatterns({
        universe_ref: universeRef,
        pattern_keys: selectedKeys,
        match_mode: matchMode,
        max_symbols: PATTERN_SCAN_MAX_SYMBOLS,
      });
      setScanResult(res);
    } catch (e) {
      setScanError((e as ApiError).message || "形态扫描失败");
    } finally {
      setScanning(false);
    }
  };

  const handleBacktestCombo = async () => {
    if (selectedKeys.length === 0) {
      toast({ tone: "danger", title: "请至少勾选 1 个 K 线或结构形态" });
      return;
    }
    setBtLoading(true);
    setBtError(null);
    setBtResult(null);
    try {
      const res = await backtestEngineSignal({
        pattern_keys: selectedKeys,
        match_mode: matchMode,
        universe_ref: universeRef,
        primary_horizon: 10,
        period: "2y",
        max_symbols: PATTERN_BACKTEST_MAX_SYMBOLS,
      });
      setBtResult(res);
    } catch (e) {
      const message = (e as ApiError)?.message || "形态历史胜率检验失败";
      setBtError(message);
      toast({ tone: "danger", title: message });
    } finally {
      setBtLoading(false);
    }
  };

  const scanCoverage = useMemo(
    () => (scanResult ? analyzePatternScanCoverage(scanResult, scanScopeTotal) : null),
    [scanResult, scanScopeTotal],
  );

  const retryCatalog = useCallback(() => {
    setCatalogReloadNonce((value) => value + 1);
  }, []);

  const handleSubscribe = async () => {
    if (!canMutate) {
      toast({ tone: "danger", title: "请先登录管理员或本地研究模式后再保存订阅" });
      return;
    }
    if (selectedKeys.length === 0) return;
    setSubscribing(true);
    try {
      await createEngineSubscription({
        source_kind: "pattern_combo",
        source_ref: selectedKeys.join(","),
        universe_ref: universeRef,
        timeframe: "1d",
        params: { match_mode: matchMode },
      });
      toast({ tone: "success", title: "已加入每日信号订阅，可在「信号中心 → 实战信号中枢」随时测试或暂停" });
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "创建订阅失败" });
    } finally {
      setSubscribing(false);
    }
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5 text-body">
            <Sparkles className="h-4 w-4 shrink-0 text-accent" aria-hidden />
            <span>
              K 线与量价结构形态雷达（
              {catalogLoading
                ? "目录加载中"
                : patternTotal === null
                  ? "形态总数未知"
                  : `共 ${patternTotal} 个形态`}
              ）
            </span>
          </span>
        }
        description={`按单根 K 线、多根组合、趋势突破、量价动能自由勾选形态；当前 ${watchlistGroups.length} 个自选主题分组可用。扫描与回测均有明确的单次标的数量上限，不会把部分范围写成全量结果。`}
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button size="sm" variant="secondary" loading={btLoading} onClick={handleBacktestCombo} icon={<FlaskConical className="h-3.5 w-3.5" />}>
              验近2年胜率
            </Button>
            <Button size="sm" variant="ghost" loading={subscribing} onClick={handleSubscribe} icon={<BellPlus className="h-3.5 w-3.5" />}>
              订阅收盘提醒
            </Button>
            <Button size="sm" variant="primary" loading={scanning} onClick={handleScan} icon={<Search className="h-3.5 w-3.5" />}>
              扫描今日命中
            </Button>
          </div>
        }
      />

      <div className="space-y-3 border-t border-line px-4 py-3">
        {/* Target Universe & Match Mode */}
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-micro font-medium text-muted">扫描范围：</label>
          <select
            aria-label="形态雷达扫描范围"
            value={universeRef}
            onChange={(e) => setUniverseRef(e.target.value)}
            className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1 text-micro text-ink outline-none focus:border-accent"
          >
            <optgroup label="长桥主题自选分组">
              {watchlistGroups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.label_zh} ({g.count ?? g.symbols.length} 只)
                </option>
              ))}
              <option value="watchlist:all">
                全部自选池（共 {watchlistTotal ?? "未返回"} 只；单次最多 {PATTERN_SCAN_MAX_SYMBOLS} 只）
              </option>
            </optgroup>
            <optgroup label="经典市场池">
              <option value="pool:US">美股核心池</option>
              <option value="pool:CN">A 股核心池</option>
              <option value="pool:HK">港股重点池</option>
              <option value="pool:CRYPTO">加密现货池</option>
            </optgroup>
          </select>

          <div className="flex items-center gap-1 rounded-pill border border-lineStrong bg-panelAlt p-0.5 text-micro">
            <button
              type="button"
              aria-pressed={matchMode === "OR"}
              onClick={() => setMatchMode("OR")}
              className={clsx(
                "rounded-pill px-2.5 py-0.5 font-medium transition-colors",
                matchMode === "OR" ? "bg-accent text-onAccent" : "text-muted hover:text-ink",
              )}
            >
              满足任一形态 (OR)
            </button>
            <button
              type="button"
              aria-pressed={matchMode === "AND"}
              onClick={() => setMatchMode("AND")}
              className={clsx(
                "rounded-pill px-2.5 py-0.5 font-medium transition-colors",
                matchMode === "AND" ? "bg-accent text-onAccent" : "text-muted hover:text-ink",
              )}
            >
              同时满足全部 (AND)
            </button>
          </div>

          <span className="text-micro text-muted" aria-live="polite">
            {patternSelectionSummary(selectedKeys.length, patternTotal)}
          </span>
        </div>

        <div className="flex flex-wrap gap-x-3 gap-y-1 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano text-muted">
          <span className="min-w-0 break-words">
            当前范围：<strong className="text-inkSoft">{scope.rangeText}</strong>
          </span>
          <span className="min-w-0 break-words">{scope.scanLimitText}</span>
          <span>胜率回测单次最多 {PATTERN_BACKTEST_MAX_SYMBOLS} 只；超出范围不会被当作全量结果。</span>
        </div>

        {/* Quick Preset Combos */}
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-micro font-medium text-muted">常用实战组合：</span>
          {QUICK_COMBOS.map((combo) => (
            <button
              key={combo.label}
              type="button"
              title={combo.desc}
              aria-pressed={
                matchMode === combo.mode &&
                selectedKeys.length === combo.keys.length &&
                combo.keys.every((key) => selectedKeys.includes(key))
              }
              onClick={() => {
                setSelectedKeys(combo.keys);
                setMatchMode(combo.mode);
              }}
              className="pressable rounded-pill border border-lineStrong/80 bg-panelSolid px-2.5 py-0.5 text-micro font-medium text-inkSoft hover:border-accent/60 hover:text-accentStrong"
            >
              {combo.label}
            </button>
          ))}
        </div>

        {/* 4 Pattern Groups */}
        {catalogLoading ? (
          <LoadingBlock label="正在读取完整形态目录…" rows={3} />
        ) : catalogError ? (
          <ErrorBlock
            title="形态目录加载失败"
            message={`${catalogError}。此时不显示预置形态或默认正常状态。`}
            onRetry={retryCatalog}
          />
        ) : catalog && catalog.groups.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
            {catalog.groups.map((grp) => (
              <div key={grp.id} className="rounded-control border border-line bg-panelAlt/50 p-2.5">
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-micro font-semibold text-ink">{grp.label_zh}</span>
                  <span className="text-nano text-muted">{grp.patterns.length} 项</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {grp.patterns.map((p) => {
                    const active = selectedKeys.includes(p.key);
                    return (
                      <button
                        key={p.key}
                        type="button"
                        title={p.desc_zh}
                        onClick={() => toggleKey(p.key)}
                        aria-pressed={active}
                        className={clsx(
                          "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                          active
                            ? p.bias === "BEAR"
                              ? "border-negative bg-negative text-onSolid"
                              : "border-accent bg-accent text-onAccent"
                            : "border-line bg-panelSolid text-inkSoft hover:border-accent/50",
                        )}
                      >
                        {p.label_zh}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EmptyBlock
            title="形态目录为空"
            description="后端明确返回了空目录；当前没有可勾选形态，也不会显示占位规则。"
            action={
              <Button size="sm" variant="secondary" onClick={retryCatalog}>
                重新读取目录
              </Button>
            }
          />
        )}

        {/* Backtest Verdict Banner if run */}
        {btResult ? (
          <Notice
            tone={btResult.grade === "STRONG_EDGE" ? "success" : btResult.grade === "NO_EDGE" ? "warn" : "info"}
            title={`近 2 年形态胜率体检（${btResult.universe_label_zh} · 请求 ${btResult.symbols_requested} 只 / 实际评估 ${btResult.symbols_evaluated} 只 · ${btResult.total_events} 次历史触发）`}
          >
            <div className="space-y-1.5">
              <p>{btResult.verdict_plain_zh}</p>
              <p className="text-nano text-muted">
                胜率回测按单次最多 {PATTERN_BACKTEST_MAX_SYMBOLS} 只执行；实际评估数量少于范围总数时，结论只代表已评估范围。
              </p>
              <div className="flex flex-wrap gap-2 text-micro">
                {(["1d", "5d", "10d", "20d"] as const).map((h) => {
                  const st = btResult.horizons[h];
                  if (!st) return null;
                  return (
                    <Badge key={h} tone="neutral">
                      {st.horizon_days}日：胜率 {st.win_rate_pct ?? "—"}% · 均值{" "}
                      {st.avg_return_pct !== null ? `${st.avg_return_pct > 0 ? "+" : ""}${st.avg_return_pct}%` : "—"} · 盈亏比{" "}
                      {st.profit_factor ?? "—"}
                    </Badge>
                  );
                })}
                {btResult.avg_mfe_10d_pct !== null ? (
                  <Badge tone="positive">10日平均最大浮盈 +{btResult.avg_mfe_10d_pct}%</Badge>
                ) : null}
                {btResult.avg_mae_10d_pct !== null ? (
                  <Badge tone="negative">10日平均最大回撤 {btResult.avg_mae_10d_pct}%</Badge>
                ) : null}
              </div>
            </div>
          </Notice>
        ) : null}

        {btError ? (
          <ErrorBlock
            title="形态历史胜率检验失败"
            message={`${btError}。旧结果已清空，不会用上一次回测冒充本次结果。`}
            onRetry={handleBacktestCombo}
          />
        ) : null}

        {scanError ? <ErrorBlock title="形态扫描失败" message={scanError} onRetry={handleScan} /> : null}

        {scanResult && scanCoverage ? (
          scanResult.items.length === 0 ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2 text-micro text-muted">
                <Badge tone={scanCoverage.tone}>{scanCoverage.labelZh}</Badge>
                <span>{scanCoverage.summaryText}</span>
              </div>
              <EmptyBlock
                title={`本次扫描 ${scanResult.universe_label_zh}，已读取 ${scanCoverage.scannedCount} 只，最新收盘未返回命中`}
                description={
                  scanCoverage.partial
                    ? "本次只覆盖部分范围，不能据此判断整个范围都没有命中。可改用 OR 模式、缩小范围或提高单次评估数量。"
                    : "已返回范围内没有标的命中；可以切到「满足任一形态 (OR)」或放宽勾选组合后再扫描。"
                }
              />
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro text-muted">
                <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
                  <Badge tone={scanCoverage.tone}>{scanCoverage.labelZh}</Badge>
                  <span className="break-words">
                    扫描范围：<strong className="text-ink">{scanResult.universe_label_zh}</strong> ·{" "}
                    {scanCoverage.summaryText}
                  </span>
                </span>
                <span>按命中形态数与量比排序 · 仅作技术面观察参考</span>
              </div>
              {scanCoverage.reasons.length > 0 ? (
                <div
                  className={clsx(
                    "rounded-control border px-2.5 py-1.5 text-nano",
                    scanCoverage.partial
                      ? "border-caution/35 bg-cautionSoft/65 text-caution"
                      : "border-line bg-panelAlt/60 text-muted",
                  )}
                >
                  {scanCoverage.reasons.map((reason) => (
                    <div key={reason}>{reason}</div>
                  ))}
                </div>
              ) : null}
              <TableWrap minWidth="min-w-[820px]">
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th>最新收盘</Th>
                    <Th>日涨跌</Th>
                    <Th>量比</Th>
                    <Th>命中的目标形态</Th>
                    <Th>当日其他活跃结构</Th>
                  </tr>
                </thead>
                <tbody>
                  {scanResult.items.map((item) => (
                    <tr key={item.symbol} className="border-t border-line/70 hover:bg-panelAlt/40">
                      <Td>
                        <Link href={`/stock/${encodeURIComponent(item.symbol)}`} className="font-semibold text-accent hover:underline">
                          {item.symbol}
                        </Link>
                        <div className="text-nano text-muted">{item.name}</div>
                      </Td>
                      <Td className="num font-medium">{fmtNumber(item.close, 2)}</Td>
                      <Td>
                        <DeltaText value={item.change_pct} />
                      </Td>
                      <Td className="num">{item.volume_ratio !== null ? `${item.volume_ratio}x` : "—"}</Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          {item.matched_labels_zh.map((lbl) => (
                            <Pill key={lbl} tone="accent">
                              {lbl}
                            </Pill>
                          ))}
                        </div>
                      </Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          {item.all_active_patterns.slice(0, 4).map((ap) => (
                            <Badge key={ap.key} tone={ap.bias === "BEAR" ? "negative" : ap.bias === "BULL" ? "positive" : "neutral"}>
                              {ap.label_zh}
                            </Badge>
                          ))}
                        </div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </div>
          )
        ) : null}
      </div>
    </Card>
  );
}
