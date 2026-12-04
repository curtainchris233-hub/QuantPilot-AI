"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertTriangle,
  CheckCircle2,
  Flame,
  Grid3X3,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  fetchPortfolioDiagnostics,
  runCustomPortfolioDiagnostics,
  runMastraPortfolioAdvisor,
  type MastraPortfolioAdvisorResponse,
  type PortfolioDiagnosticsResponse,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import { Collapsible, InfoTip, MotionBar, useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtNumber,
  fmtPct,
  fmtPrivateMoney,
} from "@/components/ui";

function corrCellClasses(rho: number, isDiag: boolean): string {
  if (isDiag) {
    return "bg-accentSoft/75 text-accentStrong font-semibold border-accent/30";
  }
  if (rho >= 0.82) {
    return "bg-negativeSoft/95 text-negative font-semibold border-negative/35";
  }
  if (rho >= 0.65) {
    return "bg-cautionSoft/90 text-caution font-medium border-caution/30";
  }
  if (rho <= -0.12) {
    return "bg-positiveSoft/90 text-positive font-semibold border-positive/30";
  }
  return "bg-panelAlt/75 text-inkSoft border-line/60";
}

function verdictMeta(verdict?: string): { tone: PillTone; label: string } {
  if (verdict === "CROWDED_CLUSTER") return { tone: "negative", label: "高拥挤共振簇" };
  if (verdict === "CONCENTRATED") return { tone: "caution", label: "单标集中偏高" };
  return { tone: "positive", label: "跨资产分散良好" };
}

function actionTone(action: string): PillTone {
  if (action === "TRIM") return "caution";
  if (action === "ADD") return "positive";
  return "neutral";
}

function parseCustomBasketText(raw: string): Array<{ symbol: string; weight_pct: number }> {
  const tokens = raw
    .replace(/，/g, ",")
    .replace(/；/g, ",")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const items: Array<{ symbol: string; weight_pct: number }> = [];
  for (const tok of tokens) {
    const parts = tok.split(/[:=]/).map((p) => p.trim());
    const sym = (parts[0] || "").toUpperCase();
    if (!sym) continue;
    const w = parts[1] !== undefined ? Number(parts[1].replace(/%/g, "")) : 1;
    items.push({
      symbol: sym,
      weight_pct: Number.isFinite(w) && w > 0 ? w : 1,
    });
  }
  return items;
}

export default function PortfolioRiskRadarPanel() {
  const { privacyMasked } = usePreferences();
  const { toast } = useToast();

  const [activeCcy, setActiveCcy] = useState<DisplayCurrency>("CNY");
  const [data, setData] = useState<PortfolioDiagnosticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [showCustomForm, setShowCustomForm] = useState(false);
  const [customInput, setCustomInput] = useState("NVDA:40, MSFT:25, 0700.HK:20, GLD:15");
  const [customActive, setCustomActive] = useState<Array<{ symbol: string; weight_pct: number }> | null>(null);
  const [hoverPair, setHoverPair] = useState<{ r: number; c: number } | null>(null);

  const [aiLoading, setAiLoading] = useState(false);
  const [aiResult, setAiResult] = useState<MastraPortfolioAdvisorResponse | null>(null);
  const [aiNotice, setAiNotice] = useState<string | null>(null);

  useEffect(() => {
    setActiveCcy(readSavedBaseCurrency("CNY"));
  }, []);

  const handleCurrencyChange = (next: DisplayCurrency) => {
    setActiveCcy(next);
    saveBaseCurrency(next);
  };

  const loadDefault = useCallback(async (ccy: DisplayCurrency) => {
    setLoading(true);
    setErr(null);
    setCustomActive(null);
    try {
      const res = await fetchPortfolioDiagnostics(ccy);
      setData(res);
    } catch (e) {
      setErr((e as ApiError)?.message || "加载组合相关性与压力测试失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDefault(readSavedBaseCurrency("CNY"));
  }, [loadDefault]);

  const handleRunCustom = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = parseCustomBasketText(customInput);
    if (parsed.length < 2) {
      toast({
        tone: "danger",
        title: "至少需输入 2 只标的",
        description: "格式示例：NVDA:40, AAPL:30, 0700.HK:20, GLD:10",
      });
      return;
    }
    setLoading(true);
    setErr(null);
    try {
      const res = await runCustomPortfolioDiagnostics({
        base_currency: activeCcy,
        items: parsed,
      });
      setData(res);
      setCustomActive(parsed);
      setAiResult(null);
      toast({
        tone: "success",
        title: `已完成 ${parsed.length} 只标的自定义篮子风控推演`,
        description: "相关性矩阵、压力情景冲击与分散化目标权重已同步更新。",
      });
    } catch (ex) {
      setErr((ex as ApiError)?.message || "自定义组合推演失败");
    } finally {
      setLoading(false);
    }
  };

  const handleRunAiAdvisor = async () => {
    setAiLoading(true);
    setAiNotice(null);
    try {
      const res = await runMastraPortfolioAdvisor({
        base_currency: activeCcy,
        items: customActive || undefined,
      });
      setAiResult(res);
    } catch (ex) {
      const apiErr = ex as ApiError;
      setAiNotice(
        apiErr.message ||
          "未检测到有效的 LLM_API_KEY，跨标的 AI 顾问未启用；上方确定性矩阵与压测结果可直接使用。",
      );
    } finally {
      setAiLoading(false);
    }
  };

  const activeTotals = useMemo(() => {
    if (!data?.multi_fx_totals) return null;
    return data.multi_fx_totals[activeCcy] || data.multi_fx_totals.CNY || null;
  }, [data, activeCcy]);

  const summary = data?.summary;
  const cvar95 =
    summary && typeof summary.cvar_95_1d_pct === "number" && Number.isFinite(summary.cvar_95_1d_pct)
      ? summary.cvar_95_1d_pct
      : null;
  const var95 =
    summary && typeof summary.var_95_1d_pct === "number" && Number.isFinite(summary.var_95_1d_pct)
      ? summary.var_95_1d_pct
      : cvar95;
  const vMeta = verdictMeta(summary?.verdict);
  const symbols = data?.symbols || [];
  const grid = data?.correlation_grid || [];
  const symbolNameMap = useMemo(() => {
    const out: Record<string, string> = {};
    for (const p of POPULAR_SYMBOLS) {
      out[p.symbol.toUpperCase()] = p.name.split(" ")[0] || p.name;
    }
    for (const pos of data?.positions || []) {
      if (pos.symbol && pos.name) {
        out[pos.symbol.toUpperCase()] = pos.name;
      }
    }
    return out;
  }, [data]);

  return (
    <div className="space-y-3.5">
      {/* Top Control & Provenance Strip */}
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Grid3X3 className="h-4 w-4 text-accent" aria-hidden />
              <span>跨标的组合相关性热力图 & 极端情景压力测试</span>
              <InfoTip text="通过稳健收益率相关性识别同涨同跌的拥挤持仓，叠加四大跨市场压力情景的多币种冲击测算，并给出分散化与防大跌目标配仓参考。" />
              {summary ? <Pill tone={vMeta.tone}>{vMeta.label}</Pill> : null}
            </span>
          }
          description={
            data?.source_note_zh ||
            "自动读取当前聚合持仓或自选观察篮子，评估有效押注数、尾部 CVaR 与调仓对冲优先级。"
          }
          aside={
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedTabs
                ariaLabel="组合压测计价币种"
                size="xs"
                value={activeCcy}
                onChange={(v) => handleCurrencyChange(v as DisplayCurrency)}
                items={[
                  { id: "CNY", label: "¥ CNY" },
                  { id: "USD", label: "$ USD" },
                  { id: "HKD", label: "HK$" },
                ]}
              />
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setShowCustomForm((v) => !v)}
                icon={<SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />}
              >
                {showCustomForm ? "收起推演篮子" : "自定义篮子推演"}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                loading={aiLoading}
                onClick={handleRunAiAdvisor}
                icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
              >
                AI 组合顾问
              </Button>
              <Button
                size="sm"
                variant="ghost"
                loading={loading}
                onClick={() => loadDefault(activeCcy)}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              >
                刷新持仓
              </Button>
            </div>
          }
        />

        <Collapsible open={showCustomForm}>
          <form
            onSubmit={handleRunCustom}
            className="flex flex-wrap items-center gap-2 border-t border-line bg-panelAlt/65 px-4 py-3"
          >
            <label htmlFor="custom-basket-input" className="text-micro font-medium text-inkSoft">
              假设持仓配比（代码:权重）：
            </label>
            <input
              id="custom-basket-input"
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
              placeholder="如 NVDA:40, AAPL:25, 0700.HK:20, GLD:15"
              className="num min-w-[260px] flex-1 rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-label text-ink outline-none focus:border-accent"
            />
            <Button type="submit" size="sm" variant="primary" loading={loading}>
              运行假设组合压测
            </Button>
            {customActive ? (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => loadDefault(activeCcy)}
              >
                切回账户持仓/自选
              </Button>
            ) : null}
          </form>
        </Collapsible>

        {loading ? (
          <LoadingBlock label="正在对齐跨市场收盘走势并测算持仓相关性与四大压力情景…" rows={5} />
        ) : err ? (
          <ErrorBlock title="组合风控雷达加载失败" message={err} onRetry={() => loadDefault(activeCcy)} />
        ) : !data || !data.available || !summary ? (
          <EmptyBlock
            title="组合样本暂不足以生成相关性矩阵"
            description={data?.reason || "至少需要 2 只具备 20 个共同交易日收盘数据的标的。"}
          />
        ) : (
          <div className="border-t border-line">
            {/* Provenance Banner */}
            <div className="flex flex-wrap items-center justify-between gap-2 bg-panelAlt/55 px-4 py-2 text-micro">
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={data.source_mode === "HOLDINGS" ? "positive" : "accent"}>
                  {data.source_mode === "HOLDINGS"
                    ? "实盘/模拟真实持仓"
                    : data.source_mode === "CUSTOM_BASKET"
                      ? "自定义假设篮子"
                      : "自选观察池等权预演"}
                </Pill>
                <span className="text-inkSoft">{summary.verdict_label_zh}</span>
              </div>
              <div className="num flex flex-wrap items-center gap-2 text-muted">
                <span>
                  样本窗口：{data.date_range}（{data.aligned_days} 交易日）
                </span>
                <span>·</span>
                <span>截至：{data.as_of?.slice(0, 10) || "—"}</span>
                <span>·</span>
                <span>
                  汇率口径：
                  {data.fx_quality === "LIVE"
                    ? "实时交叉汇率"
                    : data.fx_quality === "PARTIAL_LIVE"
                      ? "部分实时汇率"
                      : "离线参考锚点 (STATIC_FALLBACK)"}
                </span>
              </div>
            </div>

            {/* 6 Institutional Summary KPIs */}
            <div className="grid grid-cols-2 divide-x divide-y divide-line border-t border-line sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0">
              <div className="p-3.5">
                <Metric
                  label="有效独立押注 (N_eff)"
                  value={fmtNumber(summary.effective_bets, 2)}
                  sub={`共 ${summary.symbols_count} 只标的 · 越低越集中`}
                />
              </div>
              <div className="p-3.5">
                <Metric
                  label="组合年化波动率"
                  value={`${summary.annualized_vol_pct.toFixed(2)}%`}
                  sub={`分散化降波 -${summary.diversification_benefit_pct.toFixed(1)}%`}
                />
              </div>
              <div className="p-3.5">
                <Metric
                  label="组合 Beta (vs SPY)"
                  value={fmtNumber(summary.portfolio_beta_spy, 2)}
                  sub={summary.beta_source === "MEASURED_SPY_60D" ? "60D 实测回归口径" : "混合回归/资产先验"}
                />
              </div>
              <div className="p-3.5">
                <Metric
                  label={`单日 95% VaR / CVaR (${activeCcy})`}
                  value={
                    cvar95 === null
                      ? "历史不足"
                      : `-${var95!.toFixed(2)}% / -${cvar95.toFixed(2)}%`
                  }
                  sub={
                    activeTotals && activeTotals.cvar_95_1d_amount !== null
                      ? `约 ${fmtPrivateMoney(-activeTotals.cvar_95_1d_amount, 0, activeCcy, privacyMasked)}`
                      : summary.tail_risk_status === "INSUFFICIENT_SAMPLE"
                        ? `仅 ${summary.sample_count ?? data.aligned_days ?? 0} 个收益样本，至少需 60 个`
                        : "—"
                  }
                />
              </div>
              <div className="p-3.5">
                <Metric
                  label="前三大仓位集中度"
                  value={`${summary.top3_concentration_pct.toFixed(1)}%`}
                  sub={`平均两两相关 ${summary.avg_pairwise_corr.toFixed(2)}`}
                />
              </div>
              <div className="p-3.5">
                <Metric
                  label={`评估总权益 (${activeCcy})`}
                  value={
                    activeTotals
                      ? fmtPrivateMoney(activeTotals.total_equity, 0, activeCcy, privacyMasked)
                      : "—"
                  }
                  sub={`LW 收缩系数 ${summary.ledoit_wolf_shrinkage.toFixed(3)}`}
                />
              </div>
            </div>
          </div>
        )}
      </Card>

      {/* Optional Mastra AI Advisor Output or Graceful Notice */}
      {aiNotice ? (
        <Notice tone="info" title="跨标的 AI 顾问提示">
          {aiNotice}
        </Notice>
      ) : null}

      {aiResult ? (
        <Card>
          <CardHeader
            title={
              <span className="flex flex-wrap items-center gap-2">
                <Sparkles className="h-4 w-4 text-accent" aria-hidden />
                <span>AI 跨标的组合风控与对冲建议</span>
                <Pill
                  tone={
                    aiResult.verdict.risk_posture === "DEFENSIVE_TRIM_NEEDED"
                      ? "negative"
                      : aiResult.verdict.risk_posture === "ELEVATED_CROWDING"
                        ? "caution"
                        : "positive"
                  }
                >
                  {aiResult.verdict.risk_posture === "DEFENSIVE_TRIM_NEEDED"
                    ? "建议降仓防守"
                    : aiResult.verdict.risk_posture === "ELEVATED_CROWDING"
                      ? "持仓偏拥挤"
                      : "结构均衡"}
                </Pill>
                <Pill tone="neutral">{aiResult.model_name}</Pill>
              </span>
            }
            description={aiResult.verdict.executive_summary}
          />
          <div className="grid grid-cols-1 gap-3 border-t border-line p-4 md:grid-cols-3">
            <div className="rounded-subcard border border-line bg-panelAlt/65 p-3">
              <div className="text-label font-semibold text-ink">拥挤度与脆弱点诊断</div>
              <ul className="mt-1.5 space-y-1 text-micro text-inkSoft">
                {aiResult.verdict.crowding_diagnosis.map((line, i) => (
                  <li key={i}>· {line}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-subcard border border-line bg-panelAlt/65 p-3">
              <div className="text-label font-semibold text-ink">调仓分散优先级</div>
              <ul className="mt-1.5 space-y-1 text-micro text-inkSoft">
                {aiResult.verdict.rebalance_priorities.map((line, i) => (
                  <li key={i}>· {line}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-subcard border border-line bg-panelAlt/65 p-3">
              <div className="text-label font-semibold text-ink">对冲取舍与证伪条件</div>
              <ul className="mt-1.5 space-y-1 text-micro text-inkSoft">
                {aiResult.verdict.hedge_tradeoffs.map((line, i) => (
                  <li key={`h-${i}`}>· {line}</li>
                ))}
                {aiResult.verdict.invalidation_conditions.map((line, i) => (
                  <li key={`inv-${i}`} className="text-muted">
                    失效条件：{line}
                  </li>
                ))}
              </ul>
            </div>
          </div>
          <div className="border-t border-line bg-panelAlt/40 px-4 py-2 text-nano text-muted">
            {aiResult.disclaimer}
          </div>
        </Card>
      ) : null}

      {data?.available && summary ? (
        <>
          {/* Row 2: Correlation Heatmap (7 cols) + Crowding & Hedge Candidates (5 cols) */}
          <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
            <Card className="xl:col-span-7">
              <CardHeader
                title="持仓日收益相关性矩阵（识别同涨同跌风险）"
                description={`基于共同交易日收益的相关系数 · 统计窗口 ${data.date_range || "—"}（${data.aligned_days ?? 0} 天）· 截至 ${data.as_of?.slice(0, 10) || "—"}。红框（相关性 ≥ 0.82）表示高度同向扎堆；绿框（≤ -0.12）具备自然对冲效果。`}
              />
              <div className="overflow-x-auto border-t border-line p-4">
                <table className="w-full border-separate border-spacing-1.5 text-center text-micro">
                  <thead>
                    <tr>
                      <th className="px-2 py-1 text-left font-mono text-nano text-muted">标的资产 \ 代码</th>
                      {symbols.map((sym, cIdx) => (
                        <th
                          key={sym}
                          title={symbolNameMap[sym.toUpperCase()] ? `${sym} · ${symbolNameMap[sym.toUpperCase()]}` : sym}
                          className={clsx(
                            "num px-2 py-1 font-semibold transition-colors duration-fast",
                            hoverPair?.c === cIdx ? "text-accentStrong" : "text-inkSoft",
                          )}
                        >
                          <div>{sym}</div>
                          {symbolNameMap[sym.toUpperCase()] ? (
                            <div className="truncate text-nano font-normal text-muted">
                              {symbolNameMap[sym.toUpperCase()]}
                            </div>
                          ) : null}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {grid.map((row, rIdx) => {
                      const rowSym = symbols[rIdx];
                      const rowName = symbolNameMap[rowSym?.toUpperCase() || ""];
                      return (
                        <tr key={rowSym}>
                          <td
                            className={clsx(
                              "whitespace-nowrap px-2 py-1.5 text-left transition-colors duration-fast",
                              hoverPair?.r === rIdx ? "text-accentStrong" : "text-ink",
                            )}
                          >
                            <div className="num font-semibold">{rowSym}</div>
                            {rowName ? (
                              <div className="text-nano text-muted">{rowName}</div>
                            ) : null}
                          </td>
                          {row.map((rho, cIdx) => {
                            const isDiag = rIdx === cIdx;
                            const colSym = symbols[cIdx];
                            const colName = symbolNameMap[colSym?.toUpperCase() || ""];
                            const highlighted =
                              hoverPair && (hoverPair.r === rIdx || hoverPair.c === cIdx);
                            return (
                              <td
                                key={`${rIdx}-${cIdx}`}
                                onMouseEnter={() => setHoverPair({ r: rIdx, c: cIdx })}
                                onMouseLeave={() => setHoverPair(null)}
                                title={`${rowSym}${rowName ? ` (${rowName})` : ""} × ${colSym}${colName ? ` (${colName})` : ""} 日收益率收缩相关系数 ρ = ${rho.toFixed(3)}`}
                                className={clsx(
                                  "num rounded-control border px-2 py-2 text-micro transition-transform duration-instant",
                                  corrCellClasses(rho, isDiag),
                                  highlighted && !isDiag && "scale-[1.03] ring-1 ring-accent/45",
                                )}
                              >
                                {rho.toFixed(2)}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>

            <div className="space-y-3.5 xl:col-span-5">
              {/* Crowding Pairs */}
              <Card>
                <CardHeader
                  title="同涨同跌拥挤簇预警"
                  description="识别表面持有多只代码、实则暴露于同一单一因子的共振仓位。"
                />
                <div className="border-t border-line p-3.5">
                  {data.crowding_pairs && data.crowding_pairs.length > 0 ? (
                    <div className="space-y-2">
                      {data.crowding_pairs.slice(0, 4).map((cp) => (
                        <div
                          key={`${cp.symbol_a}-${cp.symbol_b}`}
                          className={clsx(
                            "flex items-center justify-between gap-2 rounded-subcard border px-3 py-2 text-micro",
                            cp.severity === "HIGH_CROWDING"
                              ? "border-negative/35 bg-negativeSoft/80"
                              : "border-caution/35 bg-cautionSoft/80",
                          )}
                        >
                          <div>
                            <div className="num font-semibold text-ink">
                              {cp.symbol_a} × {cp.symbol_b}
                            </div>
                            <div className="text-nano text-inkSoft">
                              合计权重 {cp.combined_weight_pct.toFixed(1)}% · {cp.label_zh}
                            </div>
                          </div>
                          <Pill tone={cp.severity === "HIGH_CROWDING" ? "negative" : "caution"}>
                            ρ = {cp.correlation.toFixed(2)}
                          </Pill>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="flex items-center gap-2 rounded-subcard border border-positive/30 bg-positiveSoft/75 px-3 py-2.5 text-micro text-positive">
                      <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden />
                      <span>当前未检测到 ρ ≥ 0.72 的高度拥挤持仓对，跨标的独立性良好。</span>
                    </div>
                  )}
                </div>
              </Card>

              {/* Low-Correlation Hedge Candidates */}
              <Card>
                <CardHeader
                  title="低相关停泊与尾部对冲候选"
                  description="按与当前组合日收益序列的实测相关系数从低到高排序。"
                />
                <div className="divide-y divide-line/70 border-t border-line px-3.5 py-1">
                  {(data.hedge_candidates || []).map((hc) => (
                    <div key={hc.symbol} className="py-2.5 text-micro">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Link
                            href={`/stock/${encodeURIComponent(hc.symbol)}`}
                            className="num font-semibold text-ink hover:text-accentStrong"
                          >
                            {hc.symbol}
                          </Link>
                          <span className="text-inkSoft">{hc.name}</span>
                        </div>
                        <Pill
                          tone={
                            hc.corr_to_portfolio !== null && hc.corr_to_portfolio <= 0.05
                              ? "positive"
                              : "neutral"
                          }
                        >
                          与组合 ρ ={" "}
                          {hc.corr_to_portfolio !== null ? hc.corr_to_portfolio.toFixed(2) : "—"}
                        </Pill>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center justify-between gap-2 text-nano text-muted">
                        <span>{hc.role_zh}</span>
                        {hc.annualized_vol_pct !== null ? (
                          <span className="num">年化波动 {hc.annualized_vol_pct.toFixed(1)}%</span>
                        ) : null}
                      </div>
                      {hc.mirror_mutex_warning ? (
                        <div className="mt-1.5 flex items-start gap-1.5 rounded-control border border-caution/35 bg-cautionSoft/75 px-2.5 py-1.5 text-nano text-caution">
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                          <span>{hc.mirror_mutex_warning}</span>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          </div>

          {/* Row 3: 4 Multi-Currency Stress Scenarios */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-2">
                  <Flame className="h-4 w-4 text-negative" aria-hidden />
                  <span>四大极端行情多币种冲击推演（{activeCcy} 零残差拆解）</span>
                </span>
              }
              description="精确拆解「标的资产下跌冲击」与「避险汇率折算损益」（满足 Asset Shock + FX Shock = Total Shock 恒等式）。"
            />
            <div className="grid grid-cols-1 gap-3 border-t border-line p-4 md:grid-cols-2 xl:grid-cols-4">
              {(data.stress_scenarios || []).map((sc) => {
                const view = sc.multi_fx[activeCcy] || sc.multi_fx.CNY;
                if (!view) return null;
                return (
                  <div
                    key={sc.id}
                    className="flex flex-col justify-between rounded-subcard border border-line bg-panelAlt/65 p-3.5 shadow-subcard"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-label font-semibold text-ink">{sc.title_zh}</span>
                        <Pill tone={view.shock_pct <= -10 ? "negative" : "caution"}>
                          {fmtPct(view.shock_pct)}
                        </Pill>
                      </div>
                      <p className="mt-1 text-nano leading-relaxed text-muted">{sc.subtitle_zh}</p>
                    </div>

                    <div className="mt-3 space-y-1.5 border-t border-line/70 pt-2.5 text-micro">
                      <div className="flex items-baseline justify-between">
                        <span className="text-muted">预计总净值冲击</span>
                        <span className="num text-lead font-bold text-negative">
                          {fmtPrivateMoney(view.total_shock_pnl, 2, activeCcy, privacyMasked, true)}
                        </span>
                      </div>
                      <div className="flex items-baseline justify-between">
                        <span className="text-muted">其中：资产价格冲击</span>
                        <span className="num font-medium text-negative">
                          {fmtPrivateMoney(view.asset_shock_pnl, 2, activeCcy, privacyMasked, true)}
                        </span>
                      </div>
                      <div className="flex items-baseline justify-between">
                        <span className="text-muted">其中：汇率折算缓冲/损益</span>
                        <span
                          className={clsx(
                            "num font-medium",
                            view.fx_shock_pnl >= 0 ? "text-positive" : "text-negative",
                          )}
                        >
                          {fmtPrivateMoney(view.fx_shock_pnl, 2, activeCcy, privacyMasked, true)}
                        </span>
                      </div>
                      <div className="flex items-baseline justify-between border-t border-line/50 pt-1 text-nano">
                        <span className="text-muted">压力后预估净值</span>
                        <span className="num font-semibold text-ink">
                          {fmtPrivateMoney(view.post_stress_nav, 0, activeCcy, privacyMasked)}
                        </span>
                      </div>
                      <div className="flex items-baseline justify-between text-nano">
                        <span className="text-muted">头号拖累标的</span>
                        <span className="num text-inkSoft">
                          {sc.worst_driver_symbol}（{fmtPct(sc.worst_driver_shock_pct)}）
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          {/* Row 4: Target Weight Comparison Table */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-2">
                  <Scale className="h-4 w-4 text-accent" aria-hidden />
                  <span>风险贡献与目标调仓对比（均衡分散 vs 防大跌）</span>
                </span>
              }
              description="对比当前仓位占比、波动风险贡献度与分散化目标配比（偏差 ≥ ±4% 时提示关注再平衡）。"
            />
            <TableWrap>
              <thead>
                <tr>
                  <Th>标的</Th>
                  <Th align="right">评估市值 ({activeCcy})</Th>
                  <Th align="right">当前权重</Th>
                  <Th align="right">风险贡献占比</Th>
                  <Th align="right">分散目标配权</Th>
                  <Th align="right">防大跌配权</Th>
                  <Th align="right">建议调仓差额</Th>
                  <Th align="right">实测 Beta / 年化波幅</Th>
                  <Th align="right">诊断建议</Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/65">
                {(data.positions || []).map((pos) => {
                  const valCcy = pos.value_by_fx[activeCcy] ?? pos.value_by_fx.CNY ?? 0;
                  return (
                    <tr key={pos.symbol} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                      <Td>
                        <Link
                          href={`/stock/${encodeURIComponent(pos.symbol)}`}
                          className="num font-semibold text-ink hover:text-accentStrong"
                        >
                          {pos.symbol}
                        </Link>
                        <span className="ml-1.5 text-nano text-muted">{pos.name}</span>
                      </Td>
                      <Td align="right" className="num font-medium text-ink">
                        {fmtPrivateMoney(valCcy, 0, activeCcy, privacyMasked)}
                      </Td>
                      <Td align="right" className="num">
                        <div>{pos.current_weight_pct.toFixed(1)}%</div>
                        <MotionBar
                          percent={Math.min(100, pos.current_weight_pct)}
                          trackClassName="mt-1 h-1 w-20 ml-auto bg-line/70"
                          barClassName="bg-accent"
                        />
                      </Td>
                      <Td
                        align="right"
                        className={clsx(
                          "num font-medium",
                          pos.risk_contribution_pct > pos.current_weight_pct + 8
                            ? "text-negative"
                            : "text-inkSoft",
                        )}
                      >
                        {pos.risk_contribution_pct.toFixed(1)}%
                      </Td>
                      <Td align="right" className="num font-semibold text-accentStrong">
                        {pos.hrp_target_weight_pct.toFixed(1)}%
                      </Td>
                      <Td align="right" className="num text-inkSoft">
                        {pos.min_cvar_target_weight_pct.toFixed(1)}%
                      </Td>
                      <Td
                        align="right"
                        className={clsx(
                          "num font-semibold",
                          pos.delta_hrp_pct <= -4
                            ? "text-caution"
                            : pos.delta_hrp_pct >= 4
                              ? "text-positive"
                              : "text-muted",
                        )}
                      >
                        {pos.delta_hrp_pct >= 0 ? "+" : ""}
                        {pos.delta_hrp_pct.toFixed(1)}%
                      </Td>
                      <Td align="right" className="num text-inkSoft">
                        β {pos.beta_spy.toFixed(2)} · {pos.annualized_vol_pct.toFixed(1)}%
                      </Td>
                      <Td align="right">
                        <Pill tone={actionTone(pos.action)}>{pos.action_label_zh}</Pill>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          </Card>
        </>
      ) : null}
    </div>
  );
}
