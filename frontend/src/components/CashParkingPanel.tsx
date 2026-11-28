"use client";

import { useEffect, useState } from "react";
import {
  Area,
  ComposedChart,
  CartesianGrid,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Layers, Play, TrendingUp } from "lucide-react";
import {
  ApiError,
  runCashParkingBacktest,
  type CashParkingResponse,
} from "@/lib/api";
import { inferCurrencyFromSymbol, normalizeSymbolInput } from "@/lib/format";
import { InfoTip } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Pill,
  SegmentedTabs,
  fmtMoney,
  fmtPct,
} from "@/components/ui";

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function defaultParkingForSymbol(sym: string): string {
  const s = normalizeSymbolInput(sym).toUpperCase();
  if (s.endsWith(".HK")) return "2800.HK";
  if (/\.(SH|SS|SZ|BJ)$/.test(s)) return "510300.SH";
  if (s.includes("-USDT") || s.includes("-USD")) return "BTC-USDT";
  return "QQQ";
}

export function CashParkingPanel({
  symbol,
  strategyId,
  period,
  execPayload,
}: {
  symbol: string;
  strategyId: string;
  period: string;
  execPayload: {
    initial_capital: number;
    commission: number;
    slippage_pct: number;
    stop_loss_pct: number | null;
    take_profit_pct: number | null;
    cooldown_bars: number;
    trailing_stop_pct: number | null;
    partial_tp_pct: number | null;
    closed_bars_only: boolean;
  };
}) {
  const [mode, setMode] = useState<"single" | "rotation">("single");
  const [parkingSymbol, setParkingSymbol] = useState(() => defaultParkingForSymbol(symbol));
  const [parkingManuallySet, setParkingManuallySet] = useState(false);
  const [smaWindow, setSmaWindow] = useState("200");
  const [rfAnnual, setRfAnnual] = useState("2.0");
  const [satSymbols, setSatSymbols] = useState("NVDA, AAPL, MSFT, META, AMZN");
  const [topK, setTopK] = useState("2");
  const [rebalanceDays, setRebalanceDays] = useState("10");

  useEffect(() => {
    if (!parkingManuallySet && mode === "single") {
      setParkingSymbol(defaultParkingForSymbol(symbol));
    }
  }, [symbol, mode, parkingManuallySet]);

  const [state, setState] = useState<
    | { status: "idle" }
    | { status: "loading" }
    | { status: "ready"; data: CashParkingResponse }
    | { status: "error"; message: string }
  >({ status: "idle" });

  const handleRun = async () => {
    setState({ status: "loading" });
    try {
      const cleanSym = normalizeSymbolInput(symbol) || "NVDA";
      const cleanPark = normalizeSymbolInput(parkingSymbol) || "QQQ";
      const data = await runCashParkingBacktest({
        mode,
        symbol: cleanSym,
        satellite_symbols: mode === "rotation" ? satSymbols : undefined,
        parking_symbol: cleanPark,
        strategy_id: strategyId,
        period,
        sma_window: Number(smaWindow) || 200,
        top_k: Number(topK) || 2,
        rebalance_days: Number(rebalanceDays) || 10,
        risk_free_annual_pct: Number(rfAnnual) || 0,
        ...execPayload,
      });
      setState({ status: "ready", data });
    } catch (err) {
      const e = err as ApiError;
      setState({ status: "error", message: e.message || "底仓停泊模拟执行失败" });
    }
  };

  const ccy = inferCurrencyFromSymbol(mode === "rotation" ? parkingSymbol : symbol);

  return (
    <div className="space-y-3">
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>SMA200 动态底仓停泊与卫星轮动</span>
              <InfoTip text="严格依据 t-1 日收盘判据（parking_close[t-1] > SMA200[t-1]）在卫星策略空仓期将闲置现金停泊至同市场宽基 ETF（如美股 QQQ/SPY、港股 2800.HK、A 股 510300.SH），跌破均线自动退守现金池，零未来函数。" />
            </span>
          }
          description="消除择时策略空仓期资金闲置拖累，精确拆解「卫星本身收益」与「底仓停泊增量贡献」。"
          aside={
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedTabs
                ariaLabel="底仓停泊模式"
                size="xs"
                value={mode}
                onChange={setMode}
                items={[
                  { id: "single", label: "单卫星 + 底仓停泊" },
                  { id: "rotation", label: "多卫星 Top-K 轮动" },
                ]}
              />
              <Button
                size="sm"
                variant="primary"
                loading={state.status === "loading"}
                onClick={handleRun}
                icon={<Play className="h-3.5 w-3.5" aria-hidden />}
              >
                运行底仓停泊对比
              </Button>
            </div>
          }
        />

        <div className="grid gap-2.5 border-t border-line px-3.5 py-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="text-label font-medium text-inkSoft">底仓停泊基准资产</span>
            <select
              className={`${INPUT} mt-0.5`}
              value={parkingSymbol}
              onChange={(e) => {
                setParkingManuallySet(true);
                setParkingSymbol(e.target.value);
              }}
            >
              <option value="QQQ">QQQ · 美股纳指 100 ETF</option>
              <option value="SPY">SPY · 美股标普 500 ETF</option>
              <option value="2800.HK">2800.HK · 港股盈富基金</option>
              <option value="510300.SH">510300.SH · A 股沪深 300 ETF</option>
              <option value="000300.SH">000300.SH · 沪深 300 指数</option>
              <option value="BTC-USDT">BTC-USDT · 加密现货核心锚</option>
            </select>
          </label>

          <label className="block">
            <span className="text-label font-medium text-inkSoft">牛熊趋势均线窗口</span>
            <select
              className={`${INPUT} mt-0.5`}
              value={smaWindow}
              onChange={(e) => setSmaWindow(e.target.value)}
            >
              <option value="200">SMA 200（经典长牛防线）</option>
              <option value="150">SMA 150（中周期过滤）</option>
              <option value="100">SMA 100（敏捷趋势线）</option>
            </select>
          </label>

          <label className="block">
            <span className="text-label font-medium text-inkSoft">防御现金年化利率 (%)</span>
            <input
              className={`${INPUT} mt-0.5`}
              inputMode="decimal"
              value={rfAnnual}
              onChange={(e) => setRfAnnual(e.target.value)}
              placeholder="如 2.0 或 0.0"
            />
          </label>

          {mode === "rotation" ? (
            <div className="grid grid-cols-2 gap-2">
              <label className="block">
                <span className="text-label font-medium text-inkSoft">持仓槽位 Top-K</span>
                <select className={`${INPUT} mt-0.5`} value={topK} onChange={(e) => setTopK(e.target.value)}>
                  <option value="1">Top 1</option>
                  <option value="2">Top 2</option>
                  <option value="3">Top 3</option>
                </select>
              </label>
              <label className="block">
                <span className="text-label font-medium text-inkSoft">调仓周期(日)</span>
                <select
                  className={`${INPUT} mt-0.5`}
                  value={rebalanceDays}
                  onChange={(e) => setRebalanceDays(e.target.value)}
                >
                  <option value="5">5 日</option>
                  <option value="10">10 日</option>
                  <option value="20">20 日</option>
                </select>
              </label>
            </div>
          ) : (
            <div className="flex flex-col justify-end rounded-subcard border border-line bg-panelAlt/60 px-3 py-1.5 text-micro text-muted">
              <div>
                当前卫星：<span className="font-semibold text-ink">{normalizeSymbolInput(symbol) || "NVDA"}</span>
              </div>
              <div>复用上方所选策略与风控止损规则</div>
            </div>
          )}

          {mode === "rotation" ? (
            <label className="block sm:col-span-2 lg:col-span-4">
              <span className="text-label font-medium text-inkSoft">
                卫星轮动股票池（逗号分隔，最多 10 只；空余槽位自动执行 SMA 底仓停泊）
              </span>
              <input
                className={`${INPUT} mt-0.5`}
                value={satSymbols}
                onChange={(e) => setSatSymbols(e.target.value)}
                placeholder="NVDA, AAPL, MSFT, META, AMZN"
              />
            </label>
          ) : null}
        </div>
      </Card>

      {state.status === "idle" ? (
        <Card>
          <EmptyBlock
            title="双轨底仓停泊待运行"
            description="点击右上角「运行底仓停泊对比」，检验空仓期停泊 QQQ/SPY（站上 SMA200 时）相比闲置现金的真实净值增益与回撤对比。"
            action={
              <Button variant="primary" size="sm" onClick={handleRun}>
                立即运行双轨对比
              </Button>
            }
          />
        </Card>
      ) : state.status === "loading" ? (
        <Card>
          <LoadingBlock label="正在对齐底仓 ETF 均线状态并逐日因果回放双轨净值…" rows={5} />
        </Card>
      ) : state.status === "error" ? (
        <Card>
          <ErrorBlock title="底仓停泊模拟失败" message={state.message} onRetry={handleRun} />
        </Card>
      ) : (
        <CashParkingResultView data={state.data} ccy={ccy} />
      )}
    </div>
  );
}

function CashParkingResultView({ data, ccy }: { data: CashParkingResponse; ccy: string }) {
  const attr = data.attribution;
  const gainTone =
    attr.parking_alpha_contribution_pct > 0
      ? "positive"
      : attr.parking_alpha_contribution_pct < 0
        ? "negative"
        : "neutral";

  return (
    <div className="space-y-3">
      <Card className="overflow-hidden">
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <TrendingUp className="h-4 w-4 text-accent" aria-hidden />
              <span>
                双轨归因结果 · 停泊锚{" "}
                <span className="num font-semibold">{data.parking.symbol}</span>（SMA
                {data.parking.sma_window_used}）
              </span>
              <Pill tone={gainTone}>
                停泊增益 {fmtPct(attr.parking_alpha_contribution_pct)}
              </Pill>
            </span>
          }
          aside={
            <span className="text-micro text-muted">
              切换次数 {data.parking.parking_switches} 次 · 切换摩擦{" "}
              {fmtMoney(data.parking.switching_cost_total, 2, ccy)}
            </span>
          }
        />

        <div className="grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
          <Metric
            label="双轨停泊总收益"
            value={fmtPct(attr.parked_total_return_pct)}
            tone={attr.parked_total_return_pct >= 0 ? "positive" : "negative"}
            sub={`夏普 ${attr.parked_sharpe?.toFixed(2) ?? "—"} · 最大回撤 -${attr.parked_max_dd_pct.toFixed(2)}%`}
          />
          <Metric
            label="未停泊纯卫星收益"
            value={fmtPct(attr.unparked_return_pct)}
            tone={attr.unparked_return_pct >= 0 ? "positive" : "negative"}
            sub={`夏普 ${attr.unparked_sharpe?.toFixed(2) ?? "—"} · 最大回撤 -${attr.unparked_max_dd_pct.toFixed(2)}%`}
          />
          <Metric
            label="底仓停泊净增量"
            value={fmtPct(attr.parking_alpha_contribution_pct)}
            tone={gainTone}
            sub={`停泊宽基 ${attr.parked_etf_days} 日 · 防御现金 ${attr.defensive_cash_days} 日`}
          />
          <Metric
            label="期末双轨净值"
            value={
              data.equity_curve.length
                ? fmtMoney(data.equity_curve[data.equity_curve.length - 1].equity, 2, ccy)
                : "—"
            }
            sub={`未停泊期末 ${
              data.equity_curve.length
                ? fmtMoney(data.equity_curve[data.equity_curve.length - 1].unparked_equity, 2, ccy)
                : "—"
            }`}
          />
        </div>

        {/* 3-Sleeve Exposure Allocation Bar */}
        <div className="border-b border-line px-4 py-3">
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-micro">
            <span className="font-medium text-inkSoft">全周期三态仓位时间分布</span>
            <div className="flex flex-wrap items-center gap-3 text-muted">
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-accent" />
                卫星进攻 {attr.satellite_exposure_pct}%（{attr.satellite_active_days}日）
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-positive" />
                停泊 {data.parking.symbol} {attr.parked_etf_exposure_pct}%（{attr.parked_etf_days}日）
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-mutedSoft" />
                防御现金 {attr.defensive_cash_exposure_pct}%（{attr.defensive_cash_days}日）
              </span>
            </div>
          </div>
          <div className="flex h-2.5 w-full overflow-hidden rounded-pill bg-line">
            <div style={{ width: `${attr.satellite_exposure_pct}%` }} className="bg-accent" />
            <div style={{ width: `${attr.parked_etf_exposure_pct}%` }} className="bg-positive" />
            <div style={{ width: `${attr.defensive_cash_exposure_pct}%` }} className="bg-mutedSoft/60" />
          </div>
        </div>

        {/* 3-Line Equity Curve Comparison */}
        <div className="h-[300px] w-full px-3 pt-3 pb-2">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data.equity_curve} margin={{ top: 8, right: 14, left: 4, bottom: 4 }}>
              <defs>
                <linearGradient id="cpParkedGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#2486EC" stopOpacity={0.22} />
                  <stop offset="100%" stopColor="#2486EC" stopOpacity={0.01} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(98, 132, 169, 0.16)" />
              <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#536C8A" }} minTickGap={36} />
              <YAxis
                tick={{ fontSize: 11, fill: "#536C8A" }}
                width={68}
                tickFormatter={(v: number) => `${(v / 1000).toFixed(0)}k`}
              />
              <Tooltip
                contentStyle={{
                  borderRadius: 12,
                  border: "1px solid rgba(98,132,169,0.25)",
                  backgroundColor: "var(--glacier-surface-dense)",
                  color: "var(--ink)",
                  fontSize: 12,
                }}
                formatter={(val: number, name: string) => [fmtMoney(val, 2, ccy), name]}
              />
              <Area
                type="monotone"
                dataKey="equity"
                name={`双轨停泊组合 (+${data.parking.symbol})`}
                stroke="#2486EC"
                strokeWidth={2.2}
                fill="url(#cpParkedGrad)"
              />
              <Line
                type="monotone"
                dataKey="unparked_equity"
                name="未停泊纯卫星（空仓闲置）"
                stroke="#18A99F"
                strokeWidth={1.7}
                dot={false}
              />
              <Line
                type="monotone"
                dataKey="benchmark"
                name={`${data.parking.symbol} 买入持有`}
                stroke="#7A93B0"
                strokeDasharray="4 4"
                strokeWidth={1.4}
                dot={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {data.rebalance_log && data.rebalance_log.length > 0 ? (
          <div className="border-t border-line px-4 py-2.5">
            <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-inkSoft">
              <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
              最近调仓快照（严格使用 t-1 收盘因果排名）
            </div>
            <div className="flex flex-wrap gap-1.5">
              {data.rebalance_log.slice(-8).map((row) => (
                <span
                  key={row.date}
                  className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelAlt/80 px-2.5 py-0.5 text-nano text-inkSoft"
                >
                  <span className="num font-medium text-ink">{row.date}</span>
                  <span>→</span>
                  <span>
                    {row.selected_symbols.length > 0 ? row.selected_symbols.join("+") : "全空仓"}
                  </span>
                  {row.idle_weight > 0 ? (
                    <span className={row.parked_in_etf ? "text-positive" : "text-muted"}>
                      ({row.parked_in_etf ? `停泊${data.parking.symbol}` : "现金"} {Math.round(row.idle_weight * 100)}%)
                    </span>
                  ) : null}
                </span>
              ))}
            </div>
          </div>
        ) : null}
      </Card>
    </div>
  );
}
