"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { BellPlus, FlaskConical, Pause, Play, RefreshCw, RotateCcw, Save, SlidersHorizontal, Sparkles, Trash2 } from "lucide-react";
import {
  ApiError,
  backtestEngineSignal,
  createEngineSubscription,
  deleteEngineSubscription,
  fetchEngineSignalsCatalog,
  fetchEngineSubscriptions,
  fetchEngineUniverses,
  optimizeEngineSignal,
  resetEngineSignalConfig,
  saveEngineSignalConfig,
  scanEngineSignals,
  testEngineSubscription,
  updateEngineSubscription,
  type EngineSignalBacktestResponse,
  type EngineSignalConfigItem,
  type EngineSignalOptimizeResponse,
  type EngineSignalScanResponse,
  type EngineSignalSubscriptionItem,
  type EngineSubscriptionsListResponse,
  type EngineUniverseGroup,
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
  formatDateTime,
  fmtNumber,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";

function subscriptionScheduleMeta(sub: EngineSignalSubscriptionItem): {
  label: string;
  tone: "neutral" | "accent" | "positive" | "negative";
} {
  if (sub.last_run_status === "RUNNING") return { label: "正在扫描", tone: "accent" };
  if (sub.last_run_status === "SUCCEEDED") return { label: "上次成功", tone: "positive" };
  if (sub.last_run_status === "FAILED") return { label: "上次失败", tone: "negative" };
  return { label: "等待首次运行", tone: "neutral" };
}

export function UnifiedSignalHubPanel() {
  const { toast } = useToast();
  const { canMutate } = useViewer();

  const [catalog, setCatalog] = useState<EngineSignalConfigItem[]>([]);
  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);
  const [universeRef, setUniverseRef] = useState("group:00｜核心投资池");
  const [selectedSignalId, setSelectedSignalId] = useState("vol_squeeze");
  const [draftParams, setDraftParams] = useState<Record<string, number | boolean | string>>({});

  // Live Scan
  const [scanning, setScanning] = useState(false);
  const [scanRes, setScanRes] = useState<EngineSignalScanResponse | null>(null);
  const [scanErr, setScanErr] = useState<string | null>(null);

  // Historical Win-Rate Backtest & Walk-Forward Optimizer
  const [btLoading, setBtLoading] = useState(false);
  const [btRes, setBtRes] = useState<EngineSignalBacktestResponse | null>(null);
  const [optLoading, setOptLoading] = useState(false);
  const [optRes, setOptRes] = useState<EngineSignalOptimizeResponse | null>(null);
  const [savingCfg, setSavingCfg] = useState(false);

  // Signal-only Alert Subscriptions
  const [subsData, setSubsData] = useState<EngineSubscriptionsListResponse | null>(null);
  const [testingSubId, setTestingSubId] = useState<number | null>(null);

  const loadCatalog = useCallback(async () => {
    try {
      const res = await fetchEngineSignalsCatalog();
      setCatalog(res.signals || []);
      const cur = (res.signals || []).find((s) => s.signal_id === selectedSignalId) || res.signals?.[0];
      if (cur) {
        setSelectedSignalId(cur.signal_id);
        setDraftParams({ ...cur.params });
      }
    } catch {
      /* optional */
    }
  }, [selectedSignalId]);

  const loadSubs = useCallback(async () => {
    if (!canMutate) return;
    try {
      setSubsData(await fetchEngineSubscriptions());
    } catch {
      /* optional */
    }
  }, [canMutate]);

  useEffect(() => {
    loadCatalog();
    fetchEngineUniverses()
      .then((u) => {
        setGroups(u.watchlist_groups || []);
        if (u.watchlist_groups && u.watchlist_groups.length > 0) {
          setUniverseRef(u.watchlist_groups[0].id);
        }
      })
      .catch(() => {});
  }, [loadCatalog]);

  useEffect(() => {
    loadSubs();
  }, [loadSubs]);

  const activeSignal = catalog.find((s) => s.signal_id === selectedSignalId) || null;

  const handleSelectSignal = (sig: EngineSignalConfigItem) => {
    setSelectedSignalId(sig.signal_id);
    setDraftParams({ ...sig.params });
    setBtRes(null);
    setOptRes(null);
  };

  const handleScanAll = async (singleOnly = false) => {
    setScanning(true);
    setScanErr(null);
    try {
      const res = await scanEngineSignals({
        universe_ref: universeRef,
        signal_ids: singleOnly ? [selectedSignalId] : undefined,
        recent_bars: 2,
        max_symbols: 40,
      });
      setScanRes(res);
    } catch (e) {
      setScanErr((e as ApiError).message || "信号扫描失败");
    } finally {
      setScanning(false);
    }
  };

  const handleBacktest = async () => {
    setBtLoading(true);
    try {
      const res = await backtestEngineSignal({
        signal_id: selectedSignalId,
        universe_ref: universeRef,
        param_overrides: draftParams,
        primary_horizon: 10,
        period: "2y",
        max_symbols: 15,
      });
      setBtRes(res);
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "信号历史胜率验证失败" });
    } finally {
      setBtLoading(false);
    }
  };

  const handleOptimize = async () => {
    if (!canMutate) {
      toast({ tone: "danger", title: "滚动窗口参数寻优需要管理员或本地研究模式权限" });
      return;
    }
    setOptLoading(true);
    try {
      const res = await optimizeEngineSignal({
        signal_id: selectedSignalId,
        universe_ref: universeRef,
        primary_horizon: 10,
        auto_apply: false,
        max_symbols: 12,
      });
      setOptRes(res);
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "参数寻优失败" });
    } finally {
      setOptLoading(false);
    }
  };

  const handleSaveConfig = async (paramsToSave: Record<string, unknown>, source = "manual_override", note?: string) => {
    if (!canMutate) {
      toast({ tone: "danger", title: "请先登录管理员或本地研究模式" });
      return;
    }
    setSavingCfg(true);
    try {
      const updated = await saveEngineSignalConfig(selectedSignalId, {
        params: paramsToSave,
        source,
        note_zh: note,
      });
      setCatalog((prev) => prev.map((c) => (c.signal_id === updated.signal_id ? updated : c)));
      setDraftParams({ ...updated.params });
      toast({ tone: "success", title: "参数已全站生效：今日扫描、历史回测与监控订阅已同步更新！" });
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "保存阈值失败" });
    } finally {
      setSavingCfg(false);
    }
  };

  const handleResetConfig = async () => {
    if (!canMutate) return;
    try {
      const updated = await resetEngineSignalConfig(selectedSignalId);
      setCatalog((prev) => prev.map((c) => (c.signal_id === updated.signal_id ? updated : c)));
      setDraftParams({ ...updated.params });
      toast({ tone: "success", title: "已恢复代码默认阈值" });
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "恢复默认失败" });
    }
  };

  const handleCreateSub = async () => {
    if (!canMutate || !activeSignal) {
      toast({ tone: "danger", title: "请先登录管理员或本地研究模式后再创建信号订阅" });
      return;
    }
    try {
      await createEngineSubscription({
        name_zh: `${activeSignal.name_zh} · ${groups.find((g) => g.id === universeRef)?.label_zh || universeRef}`,
        source_kind: "builtin_signal",
        source_ref: activeSignal.signal_id,
        universe_ref: universeRef,
        timeframe: "1d",
      });
      toast({ tone: "success", title: "已创建纯信号订阅（绝不自动下单）" });
      loadSubs();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "创建订阅失败" });
    }
  };

  const handleTestSub = async (id: number) => {
    setTestingSubId(id);
    try {
      const res = await testEngineSubscription(id);
      toast({ tone: "success", title: res.summary_plain_zh, durationMs: 4000 });
      loadSubs();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "试跑诊断失败" });
    } finally {
      setTestingSubId(null);
    }
  };

  return (
    <div className="space-y-3">
      <Notice tone="info" title="统一信号扫描中枢">
        所有内置信号共用同一套参数阈值：通过历史验证或滚动窗口寻优并点击<strong>「保存并全站生效」</strong>后，
        <strong>主题分组扫描、历史胜率验证、信号订阅提醒</strong>将同步生效。
      </Notice>

      {/* Top Universe Bar + One-Click Group Signal Scan */}
      <Card>
        <CardHeader
          title="1. 按主题分组扫描最新实战信号（近 2 个交易日）"
          description="一次扫描 6 类量价与趋势信号，附带触发依据与止损失效参考价。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <select
                aria-label="信号扫描范围"
                value={universeRef}
                onChange={(e) => setUniverseRef(e.target.value)}
                className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1 text-micro text-ink"
              >
                {groups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.label_zh} ({g.count} 只)
                  </option>
                ))}
                <option value="watchlist:all">全部自选池（前 40 只）</option>
                <option value="pool:US">美股核心池</option>
                <option value="pool:CN">A 股核心池</option>
                <option value="pool:HK">港股重点池</option>
              </select>
              <Button size="sm" variant="primary" loading={scanning} onClick={() => handleScanAll(false)} icon={<RefreshCw className="h-3.5 w-3.5" />}>
                扫描全部 6 类信号
              </Button>
            </div>
          }
        />

        {scanErr ? <div className="px-4 pb-3"><ErrorBlock title="扫描失败" message={scanErr} /></div> : null}

        {scanRes ? (
          <div className="border-t border-line px-4 py-3">
            {scanRes.hits.length === 0 ? (
              <EmptyBlock
                title={`已扫描 ${scanRes.universe_label_zh} 共 ${scanRes.symbols_scanned} 只，近 2 日暂无新触发信号`}
                description="可切换其他主题分组，或在下方「信号胜率实验室」调整信号灵敏度阈值。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th>信号类型</Th>
                    <Th>触发日</Th>
                    <Th>最新价 / 涨跌</Th>
                    <Th>参考失效底线</Th>
                    <Th>触发大白话依据</Th>
                  </tr>
                </thead>
                <tbody>
                  {scanRes.hits.map((h, idx) => (
                    <tr key={`${h.symbol}-${h.signal_id}-${idx}`} className="border-t border-line/70">
                      <Td>
                        <Link href={`/stock/${encodeURIComponent(h.symbol)}`} className="font-semibold text-accent hover:underline">
                          {h.symbol}
                        </Link>
                        <div className="text-nano text-muted">{h.name}</div>
                      </Td>
                      <Td>
                        <Pill tone={h.direction === "EXIT_RISK" ? "negative" : "positive"}>
                          {h.signal_name_zh}
                        </Pill>
                        {h.config_source !== "default" ? (
                          <div className="mt-0.5 text-nano text-accentStrong">已用寻优/自定义参数</div>
                        ) : null}
                      </Td>
                      <Td className="num">{h.trigger_date}</Td>
                      <Td className="num">
                        <div>{fmtNumber(h.price, 2)}</div>
                        <DeltaText value={h.change_pct} />
                      </Td>
                      <Td className="num text-muted">{fmtNumber(h.invalidation_ref_price, 2)}</Td>
                      <Td className="max-w-md text-micro text-inkSoft">
                        <div>{h.rule_plain_zh}</div>
                        <div className="mt-0.5 text-nano text-muted">失效条件：{h.invalidation_hint_zh}</div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </div>
        ) : null}
      </Card>

      {/* Signal Parameter Lab: Historical Win-Rate Backtest + Walk-Forward Optimizer */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <SlidersHorizontal className="h-4 w-4 text-accent" aria-hidden />
              2. 信号胜率实验室与 Walk-Forward 参数寻优（一处调参、三处同步）
            </span>
          }
          description="先看某个信号在你选的分组里过去 2 年到底准不准，再决定要不要用它盯盘。"
          aside={
            <div className="flex flex-wrap gap-1.5">
              <Button size="sm" variant="secondary" loading={btLoading} onClick={handleBacktest} icon={<FlaskConical className="h-3.5 w-3.5" />}>
                测近2年胜率
              </Button>
              <Button size="sm" variant="secondary" loading={optLoading} onClick={handleOptimize} icon={<Sparkles className="h-3.5 w-3.5" />}>
                样本外自动寻优
              </Button>
              <Button size="sm" variant="ghost" onClick={handleCreateSub} icon={<BellPlus className="h-3.5 w-3.5" />}>
                订阅此信号
              </Button>
            </div>
          }
        />

        <div className="space-y-3 border-t border-line px-4 py-3 text-micro">
          {/* Signal Selector Pills */}
          <div className="flex flex-wrap gap-1.5">
            {catalog.map((sig) => (
              <button
                key={sig.signal_id}
                type="button"
                onClick={() => handleSelectSignal(sig)}
                className={clsx(
                  "pressable rounded-pill border px-3 py-1 text-micro font-medium transition-colors",
                  selectedSignalId === sig.signal_id
                    ? sig.direction === "EXIT_RISK"
                      ? "border-negative bg-negative text-onSolid"
                      : "border-accent bg-accent text-onAccent"
                    : "border-lineStrong bg-panelSolid text-inkSoft hover:border-accent/50",
                )}
              >
                {sig.name_zh}
                {sig.config_source !== "default" ? " ★" : ""}
              </button>
            ))}
          </div>

          {activeSignal ? (
            <div className="space-y-3">
              <div className="rounded-control bg-panelAlt/70 p-3 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-ink">
                    当前生效规则（{activeSignal.config_source === "default" ? "代码默认" : "已应用寻优/自定义配置"}）
                  </span>
                  <div className="flex gap-1.5">
                    <Button
                      size="sm"
                      variant="primary"
                      loading={savingCfg}
                      onClick={() => handleSaveConfig(draftParams, "manual_override", "手动微调保存全站生效")}
                      icon={<Save className="h-3.5 w-3.5" />}
                    >
                      保存参数全站生效
                    </Button>
                    {activeSignal.config_source !== "default" ? (
                      <Button size="sm" variant="ghost" onClick={handleResetConfig} icon={<RotateCcw className="h-3.5 w-3.5" />}>
                        恢复默认
                      </Button>
                    ) : null}
                  </div>
                </div>
                <p className="text-inkSoft">{activeSignal.rule_plain_zh}</p>
                <p className="text-nano text-muted">原理：{activeSignal.summary_plain_zh}</p>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {activeSignal.param_specs.map((p) => (
                  <div key={p.name} className="rounded-control border border-line bg-panelSolid p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-ink">{p.label_zh}</span>
                      <span className="num font-semibold text-accentStrong">{String(draftParams[p.name] ?? p.default)}</span>
                    </div>
                    {p.min_val !== null && p.min_val !== undefined && p.max_val !== null && p.max_val !== undefined ? (
                      <input
                        type="range"
                        className="mt-1.5 w-full accent-accent"
                        min={p.min_val}
                        max={p.max_val}
                        step={p.step || (p.param_type === "int" ? 1 : 0.05)}
                        value={Number(draftParams[p.name] ?? p.default)}
                        onChange={(e) =>
                          setDraftParams((prev) => ({
                            ...prev,
                            [p.name]: p.param_type === "int" ? parseInt(e.target.value, 10) : parseFloat(e.target.value),
                          }))
                        }
                      />
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {btRes ? (
            <Notice
              tone={btRes.grade === "STRONG_EDGE" ? "success" : btRes.grade === "NO_EDGE" ? "warn" : "info"}
              title={`历史信号胜率体检结果（${btRes.universe_label_zh} · ${btRes.total_events} 次真实触发，次日开盘成交扣摩擦）`}
            >
              <div className="space-y-1.5">
                <p>{btRes.verdict_plain_zh}</p>
                <div className="flex flex-wrap gap-1.5">
                  {(["1d", "5d", "10d", "20d"] as const).map((h) => {
                    const st = btRes.horizons[h];
                    if (!st) return null;
                    const winRateText = formatWinRateText(st.win_rate_pct, st.sample_count);
                    return (
                      <Badge key={h} tone="neutral">
                        持仓 {st.horizon_days}日：胜率{" "}
                        {winRateText ?? `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`} · 均值{" "}
                        {st.avg_return_pct !== null ? `${st.avg_return_pct > 0 ? "+" : ""}${st.avg_return_pct}%` : "—"} · 盈亏比{" "}
                        {st.profit_factor ?? "—"}
                      </Badge>
                    );
                  })}
                </div>
              </div>
            </Notice>
          ) : null}

          {optRes ? (
            <Notice
              tone={optRes.improved_oos ? "success" : "info"}
              title={`Walk-Forward 样本外寻优报告（已检验 ${optRes.trials_evaluated} 组参数）`}
            >
              <div className="space-y-2">
                <p>{optRes.summary_plain_zh}</p>
                {optRes.best_candidate ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-panelSolid/80 p-2">
                    <div className="text-nano text-inkSoft">
                      <div>
                        <strong>盲测（OOS）最优规则：</strong>
                        {optRes.best_candidate.rule_plain_zh}
                      </div>
                      <div className="mt-0.5 text-muted">
                        样本外胜率{" "}
                        {formatWinRateText(
                          optRes.best_candidate.oos_win_rate_pct,
                          optRes.best_candidate.oos_samples,
                        ) ?? `样本不足（<${optRes.min_oos_samples_for_improvement} 笔）`}{" "}
                        · 平均净收益{" "}
                        {optRes.best_candidate.oos_avg_return_pct ?? "—"}% · 盈亏比 {optRes.best_candidate.oos_profit_factor ?? "—"}
                      </div>
                    </div>
                    {optRes.improved_oos &&
                    optRes.best_candidate.oos_samples >= optRes.min_oos_samples_for_improvement ? (
                      <Button
                        size="sm"
                        variant="primary"
                        loading={savingCfg}
                        disabled={!canMutate}
                        onClick={() =>
                          handleSaveConfig(
                            optRes.best_candidate!.params,
                            "optimized_override",
                            `Walk-Forward 寻优写回（OOS 样本 ${optRes.best_candidate!.oos_samples} 笔 · 胜率 ${formatWinRateText(optRes.best_candidate!.oos_win_rate_pct, optRes.best_candidate!.oos_samples) ?? "不可用"}）`,
                          )
                        }
                        icon={<Save className="h-3.5 w-3.5" />}
                      >
                        一键应用最优参数全站生效
                      </Button>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </Notice>
          ) : null}
        </div>
      </Card>

      {/* Signal-Only Alert Subscriptions */}
      <Card>
        <CardHeader
          title={`3. 我的信号与指标订阅任务 (${subsData?.count ?? 0})`}
          description="纯信号监控提醒（绝不触发实盘自动下单），支持一键暂停、恢复和立即试跑诊断。"
        />
        {!canMutate ? (
          <div className="border-t border-line px-4 py-3 text-micro text-muted">
            登录后可管理个人信号订阅任务并查看触发审计记录。
          </div>
        ) : !subsData || subsData.subscriptions.length === 0 ? (
          <EmptyBlock
            title="暂未创建信号订阅任务"
            description="可在上方点击「订阅此信号」，或在选股雷达的「36 种形态雷达」中一键订阅。"
          />
        ) : (
          <div className="divide-y divide-line">
            {subsData.subscriptions.map((sub) => {
              const schedule = subscriptionScheduleMeta(sub);
              return (
              <div key={sub.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-micro">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Pill tone={sub.status === "RUNNING" ? "positive" : "neutral"}>
                      {sub.status === "RUNNING" ? "监控中" : "已暂停"}
                    </Pill>
                    <Pill tone={schedule.tone}>{schedule.label}</Pill>
                    <span
                      className="min-w-0 whitespace-normal break-words font-semibold leading-snug text-ink"
                      title={sub.name_zh}
                    >
                      {sub.name_zh}
                    </span>
                    <Badge tone="neutral">{sub.timeframe}</Badge>
                  </div>
                  <div className="mt-0.5 whitespace-normal break-words text-nano leading-snug text-muted">
                    {sub.last_summary_zh || `目标池：${sub.universe_ref} · 累计运行 ${sub.total_runs} 次，触发 ${sub.total_triggers} 条`}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-nano text-muted">
                    <span>
                      最近成功：
                      <span className="num text-inkSoft">
                        {sub.last_success_at ? formatDateTime(sub.last_success_at) : "尚未成功"}
                      </span>
                    </span>
                    <span>
                      最近失败：
                      <span className="num text-inkSoft">
                        {sub.last_failure_at ? formatDateTime(sub.last_failure_at) : "无"}
                      </span>
                    </span>
                    <span>
                      下次计划：
                      <span className="num text-inkSoft">
                        {sub.status === "PAUSED"
                          ? "任务已暂停"
                          : sub.next_run_at
                            ? formatDateTime(sub.next_run_at)
                            : "首次运行时间待调度"}
                      </span>
                    </span>
                  </div>
                  {sub.last_run_status === "FAILED" ? (
                    <div className="mt-1 rounded-control border border-negative/30 bg-negativeSoft/30 px-2 py-1 text-nano text-negative">
                      上次运行失败
                      {(sub.consecutive_failures || 0) > 1
                        ? `（连续 ${sub.consecutive_failures} 次）`
                        : ""}
                      ：{sub.last_error_zh || "未返回错误摘要"}
                    </div>
                  ) : null}
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={testingSubId === sub.id}
                    onClick={() => handleTestSub(sub.id)}
                    icon={<Play className="h-3.5 w-3.5" />}
                  >
                    立即试跑
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      await updateEngineSubscription(sub.id, {
                        status: sub.status === "RUNNING" ? "PAUSED" : "RUNNING",
                      });
                      loadSubs();
                    }}
                    icon={sub.status === "RUNNING" ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                  >
                    {sub.status === "RUNNING" ? "暂停" : "恢复"}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      await deleteEngineSubscription(sub.id);
                      loadSubs();
                    }}
                    icon={<Trash2 className="h-3.5 w-3.5" />}
                  >
                    删除
                  </Button>
                </div>
              </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
