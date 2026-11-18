"use client";

import React, { useEffect, useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import {
  Sliders,
  Play,
  TrendingUp,
  AlertCircle,
  CheckCircle2,
  DollarSign,
  Activity,
  Layers
} from "lucide-react";
import { fetchStrategies, runBacktest } from "@/lib/api";

function StrategyContent() {
  const searchParams = useSearchParams();
  const initSymbol = searchParams.get("symbol") || "NVDA";

  const [symbol, setSymbol] = useState(initSymbol);
  const [strategies, setStrategies] = useState<any[]>([]);
  const [selectedStrategy, setSelectedStrategy] = useState("3d_multi_factor");
  const [initialCapital, setInitialCapital] = useState(100000);
  const [period, setPeriod] = useState("1y");
  const [stopLossPct, setStopLossPct] = useState(0.06);
  const [takeProfitPct, setTakeProfitPct] = useState(0.15);

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    fetchStrategies()
      .then((data) => {
        setStrategies(data);
        if (data.length > 0) setSelectedStrategy(data[0].id);
      })
      .catch(() => {});
  }, []);

  const handleRun = async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const data = await runBacktest({
        symbol: symbol.toUpperCase().trim(),
        strategy_id: selectedStrategy,
        initial_capital: initialCapital,
        period,
        stop_loss_pct: stopLossPct,
        take_profit_pct: takeProfitPct,
      });
      setResult(data);
    } catch (err: any) {
      setErrorMsg(err.message || "回测运行失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    handleRun();
  }, [selectedStrategy]);

  const metrics = result?.metrics;
  const equityCurve = result?.equity_curve || [];
  const trades = result?.trades || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <Sliders className="w-5 h-5 text-accent" />
            <h1 className="text-xl font-bold text-white font-mono">量化策略实验室 (Strategy & Backtest Lab)</h1>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            严谨事件驱动回测 · 前置闸口校验 · 费前/费后摩擦损耗测算 · SPY 基准对照
          </p>
        </div>
      </div>

      {/* Control Panel Grid */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4 text-xs font-mono">
          <div>
            <label className="text-slate-400 block mb-1">选择策略模型:</label>
            <select
              value={selectedStrategy}
              onChange={(e) => setSelectedStrategy(e.target.value)}
              className="w-full bg-background border border-borderDark rounded-lg px-3 py-2 text-white font-mono text-xs focus:outline-none focus:border-accent"
            >
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-slate-400 block mb-1">标的代码 (Ticker):</label>
            <input
              type="text"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              className="w-full bg-background border border-borderDark rounded-lg px-3 py-2 text-white font-mono text-xs focus:outline-none focus:border-accent"
            />
          </div>

          <div>
            <label className="text-slate-400 block mb-1">初始资金 ($):</label>
            <input
              type="number"
              value={initialCapital}
              onChange={(e) => setInitialCapital(Number(e.target.value))}
              className="w-full bg-background border border-borderDark rounded-lg px-3 py-2 text-white font-mono text-xs focus:outline-none focus:border-accent"
            />
          </div>

          <div>
            <label className="text-slate-400 block mb-1">历史回测周期:</label>
            <select
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              className="w-full bg-background border border-borderDark rounded-lg px-3 py-2 text-white font-mono text-xs focus:outline-none focus:border-accent"
            >
              <option value="6mo">最近 6 个月</option>
              <option value="1y">最近 1 年</option>
              <option value="2y">最近 2 年</option>
            </select>
          </div>

          <div className="flex items-end">
            <button
              onClick={handleRun}
              disabled={loading}
              className="w-full py-2.5 rounded-xl bg-gradient-to-r from-accent to-emerald-500 text-black font-bold text-xs font-mono shadow-lg shadow-accent/20 hover:opacity-95 transition-all disabled:opacity-50 flex items-center justify-center space-x-1.5"
            >
              <Play className="w-4 h-4 fill-current" />
              <span>{loading ? "回测计算中..." : "启动历史回测"}</span>
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="p-3 rounded-lg bg-rose-500/20 text-rose-400 text-xs font-mono flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}
      </div>

      {/* Metrics Scorecard */}
      {metrics && (
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3 text-xs font-mono">
          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">累计策略收益率</span>
            <span
              className={`text-xl font-bold ${
                metrics.total_return_pct >= 0 ? "text-bullish" : "text-bearish"
              }`}
            >
              {metrics.total_return_pct >= 0 ? "+" : ""}{metrics.total_return_pct}%
            </span>
            <span className="text-[10px] text-slate-500 block mt-1">
              年化 CAGR: {metrics.annualized_return_pct}%
            </span>
          </div>

          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">夏普比率 (Sharpe)</span>
            <span className="text-xl font-bold text-accent">{metrics.sharpe_ratio}</span>
            <span className="text-[10px] text-slate-500 block mt-1">Sortino: {metrics.sortino_ratio}</span>
          </div>

          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">最大回撤 (MaxDD)</span>
            <span className="text-xl font-bold text-rose-400">-{metrics.max_drawdown_pct}%</span>
            <span className="text-[10px] text-slate-500 block mt-1">Calmar: {metrics.calmar_ratio}</span>
          </div>

          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">胜率 (Win Rate)</span>
            <span className="text-xl font-bold text-white">{metrics.win_rate_pct}%</span>
            <span className="text-[10px] text-slate-500 block mt-1">盈亏比: {metrics.profit_factor}</span>
          </div>

          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">总交易次数</span>
            <span className="text-xl font-bold text-white">{metrics.trade_count} 笔</span>
            <span className="text-[10px] text-emerald-400 block mt-1">
              胜:{metrics.winning_trades} / 负:{metrics.losing_trades}
            </span>
          </div>

          <div className="bg-surface p-4 rounded-xl border border-borderDark shadow-lg">
            <span className="text-slate-400 block mb-1">费后摩擦损耗</span>
            <span className="text-xl font-bold text-amber-400">-{metrics.cost_drag_pct}%</span>
            <span className="text-[10px] text-slate-500 block mt-1">
              费前总收益: {metrics.gross_return_pct}%
            </span>
          </div>
        </div>
      )}

      {/* Equity & Drawdown Visual Curves */}
      {equityCurve.length > 0 && (
        <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
          <div className="flex items-center justify-between border-b border-borderDark/60 pb-3">
            <div className="flex items-center space-x-2">
              <TrendingUp className="w-5 h-5 text-accent" />
              <h2 className="font-bold text-sm text-white font-mono">
                资金净值增长曲线 (对比标普500基准)
              </h2>
            </div>
            <div className="flex items-center space-x-4 text-xs font-mono">
              <span className="flex items-center space-x-1">
                <span className="w-3 h-0.5 bg-emerald-400 inline-block"></span>
                <span className="text-emerald-400">策略净值</span>
              </span>
              <span className="flex items-center space-x-1">
                <span className="w-3 h-0.5 bg-slate-500 inline-block"></span>
                <span className="text-slate-400">标的基准</span>
              </span>
            </div>
          </div>

          {/* SVG Multi-curve Chart */}
          <div className="w-full h-64 overflow-hidden relative">
            {(() => {
              const width = 800;
              const height = 240;
              const maxVal = Math.max(...equityCurve.map((e: any) => Math.max(e.equity, e.benchmark)));
              const minVal = Math.min(...equityCurve.map((e: any) => Math.min(e.equity, e.benchmark))) * 0.95;
              const range = maxVal - minVal || 1;

              const stratPoints = equityCurve.map((e: any, idx: number) => {
                const x = (idx / (equityCurve.length - 1)) * (width - 40) + 20;
                const y = height - ((e.equity - minVal) / range) * (height - 30) - 15;
                return `${x},${y}`;
              });

              const benchPoints = equityCurve.map((e: any, idx: number) => {
                const x = (idx / (equityCurve.length - 1)) * (width - 40) + 20;
                const y = height - ((e.benchmark - minVal) / range) * (height - 30) - 15;
                return `${x},${y}`;
              });

              return (
                <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-full">
                  <line x1="0" y1={height / 2} x2={width} y2={height / 2} stroke="#1e293b" strokeDasharray="3 3" />
                  {/* Benchmark line */}
                  <polyline
                    points={benchPoints.join(" ")}
                    fill="none"
                    stroke="#64748b"
                    strokeWidth="1.5"
                    strokeDasharray="4 4"
                  />
                  {/* Strategy line */}
                  <polyline
                    points={stratPoints.join(" ")}
                    fill="none"
                    stroke="#10b981"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                  />
                </svg>
              );
            })()}
          </div>
        </div>
      )}

      {/* Trades Log */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <h2 className="font-bold text-sm text-white font-mono">策略交易记录清单 (Trade Audit Log)</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="bg-background/80 text-slate-400 border-b border-borderDark">
              <tr>
                <th className="py-2.5 px-3">开仓时间</th>
                <th className="py-2.5 px-3">平仓时间</th>
                <th className="py-2.5 px-3">买入价</th>
                <th className="py-2.5 px-3">卖出价</th>
                <th className="py-2.5 px-3">数量</th>
                <th className="py-2.5 px-3">盈亏金额 ($)</th>
                <th className="py-2.5 px-3">盈亏百分比</th>
                <th className="py-2.5 px-3">手续费+滑点</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-borderDark/40">
              {trades.length > 0 ? (
                trades.map((t: any, idx: number) => (
                  <tr key={idx} className="hover:bg-surfaceLight/50">
                    <td className="py-2.5 px-3 text-slate-300">{t.entry_date}</td>
                    <td className="py-2.5 px-3 text-slate-300">{t.exit_date}</td>
                    <td className="py-2.5 px-3 text-white">${t.entry_price}</td>
                    <td className="py-2.5 px-3 text-white">${t.exit_price}</td>
                    <td className="py-2.5 px-3 text-white">{t.shares}</td>
                    <td
                      className={`py-2.5 px-3 font-bold ${
                        t.pnl >= 0 ? "text-bullish" : "text-bearish"
                      }`}
                    >
                      {t.pnl >= 0 ? "+" : ""}${t.pnl}
                    </td>
                    <td
                      className={`py-2.5 px-3 font-bold ${
                        t.pnl_pct >= 0 ? "text-bullish" : "text-bearish"
                      }`}
                    >
                      {t.pnl_pct >= 0 ? "+" : ""}{t.pnl_pct}%
                    </td>
                    <td className="py-2.5 px-3 text-slate-400">${t.commission + t.slippage}</td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={8} className="py-6 text-center text-slate-500">
                    当前策略在所选周期内未触发成交或持续持仓中
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export default function StrategyPage() {
  return (
    <Suspense fallback={<div className="p-8 text-center text-slate-400">正在载入策略实验室...</div>}>
      <StrategyContent />
    </Suspense>
  );
}
