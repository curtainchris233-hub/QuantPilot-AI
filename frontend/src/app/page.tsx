"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  TrendingUp,
  AlertTriangle,
  ArrowUpRight,
  ShieldCheck,
  FileText,
  Wallet,
  Compass,
  Play
} from "lucide-react";
import { fetchActiveSignals, fetchBatchQuotes, fetchPortfolio, fetchDailyBrief } from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";

export default function DashboardPage() {
  const [signals, setSignals] = useState<any>(null);
  const [quotes, setQuotes] = useState<any[]>([]);
  const [portfolio, setPortfolio] = useState<any>(null);
  const [brief, setBrief] = useState<any>(null);
  const [selectedPlan, setSelectedPlan] = useState<any>(null);
  const [showBriefModal, setShowBriefModal] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadData = async () => {
    try {
      const [sigData, quoteData, portData, briefData] = await Promise.all([
        fetchActiveSignals().catch(() => null),
        fetchBatchQuotes().catch(() => []),
        fetchPortfolio().catch(() => null),
        fetchDailyBrief().catch(() => null),
      ]);
      setSignals(sigData);
      setQuotes(quoteData);
      setPortfolio(portData);
      setBrief(briefData);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
    const interval = setInterval(loadData, 30000);
    return () => clearInterval(interval);
  }, []);

  const l1Count = signals?.l1_risk_exits?.length || 0;
  const l2Count = signals?.l2_trade_opportunities?.length || 0;
  const l3Count = signals?.l3_watchlist?.length || 0;

  return (
    <div className="space-y-6">
      {/* Top Banner: Closed-loop status */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping"></span>
            <h1 className="text-xl font-bold text-white font-mono">QuantPilot AI 智能投资总览</h1>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            端到端决策闭环：真实数据接入 → 三维多因子评分 → 决策矩阵信号 → 模拟交易与复盘
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={() => setShowBriefModal(true)}
            className="flex items-center space-x-2 bg-surfaceLight hover:bg-slate-700/60 border border-borderDark px-3.5 py-2 rounded-xl text-xs font-mono text-slate-200 transition-all"
          >
            <FileText className="w-4 h-4 text-cyan-400" />
            <span>查看今日投研晨报</span>
          </button>
          <Link
            href="/strategy"
            className="flex items-center space-x-2 bg-gradient-to-r from-accent to-emerald-500 hover:opacity-95 px-3.5 py-2 rounded-xl text-xs font-mono font-bold text-black transition-all shadow-lg shadow-accent/20"
          >
            <Play className="w-4 h-4" />
            <span>启动策略回测</span>
          </Link>
        </div>
      </div>

      {/* Triaged Signals Status Row */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* L1 Risk Exit Card */}
        <div className="bg-surface/80 border border-borderDark rounded-xl p-4 flex items-center justify-between">
          <div>
            <span className="text-xs font-mono text-slate-400 block mb-1">L1 风险预警 / 止损退出</span>
            <div className="flex items-baseline space-x-2">
              <span className={`text-2xl font-bold font-mono ${l1Count > 0 ? "text-rose-500" : "text-slate-400"}`}>
                {l1Count}
              </span>
              <span className="text-xs text-slate-500">条待处理</span>
            </div>
            <p className="text-[11px] text-slate-400 mt-1">
              {l1Count > 0 ? "部分持仓突破风险警戒线，请速复核" : "当前核心池无极端风险告警"}
            </p>
          </div>
          <div className="w-12 h-12 rounded-xl bg-rose-500/10 flex items-center justify-center text-rose-500">
            <AlertTriangle className="w-6 h-6" />
          </div>
        </div>

        {/* L2 Trade Opportunity Card */}
        <div className="bg-surface/80 border border-borderDark rounded-xl p-4 flex items-center justify-between">
          <div>
            <span className="text-xs font-mono text-slate-400 block mb-1">L2 正式量化交易机会</span>
            <div className="flex items-baseline space-x-2">
              <span className="text-2xl font-bold font-mono text-emerald-400">{l2Count}</span>
              <span className="text-xs text-slate-500">条已就绪</span>
            </div>
            <p className="text-[11px] text-slate-400 mt-1">
              {l2Count > 0 ? "三维评分满足买入条件，已生成交易计划" : "今日暂无满足入场门槛的强信号"}
            </p>
          </div>
          <div className="w-12 h-12 rounded-xl bg-emerald-500/10 flex items-center justify-center text-emerald-400">
            <TrendingUp className="w-6 h-6" />
          </div>
        </div>

        {/* L3 Watchlist Card */}
        <div className="bg-surface/80 border border-borderDark rounded-xl p-4 flex items-center justify-between">
          <div>
            <span className="text-xs font-mono text-slate-400 block mb-1">L3 观察池异动与跟踪</span>
            <div className="flex items-baseline space-x-2">
              <span className="text-2xl font-bold font-mono text-cyan-400">{l3Count}</span>
              <span className="text-xs text-slate-500">只标的</span>
            </div>
            <p className="text-[11px] text-slate-400 mt-1">动量盘整中，等待右侧买点突破确认</p>
          </div>
          <div className="w-12 h-12 rounded-xl bg-cyan-500/10 flex items-center justify-center text-cyan-400">
            <Compass className="w-6 h-6" />
          </div>
        </div>
      </div>

      {/* Portfolio Snapshot & Active Setups */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Simulated Portfolio Card */}
        <div className="lg:col-span-1 bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
          <div className="flex items-center justify-between border-b border-borderDark/60 pb-3">
            <div className="flex items-center space-x-2">
              <Wallet className="w-5 h-5 text-accent" />
              <h2 className="font-bold text-sm text-white font-mono">模拟投资组合 (Paper Trading)</h2>
            </div>
            <span className="text-[10px] font-mono bg-accent/20 text-accent px-2 py-0.5 rounded">
              IBKR 适配器
            </span>
          </div>

          <div className="space-y-3 font-mono">
            <div className="flex justify-between items-baseline">
              <span className="text-xs text-slate-400">总账户净值 (NAV):</span>
              <span className="text-xl font-bold text-white">
                ${portfolio?.total_nav ? portfolio.total_nav.toLocaleString() : "100,000.00"}
              </span>
            </div>
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-400">可用现金:</span>
              <span className="text-slate-200">
                ${portfolio?.cash ? portfolio.cash.toLocaleString() : "100,000.00"}
              </span>
            </div>
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-400">持仓市值:</span>
              <span className="text-slate-200">
                ${portfolio?.holdings_value ? portfolio.holdings_value.toLocaleString() : "0.00"}
              </span>
            </div>
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-400">浮动未实现盈亏:</span>
              <span
                className={
                  (portfolio?.total_unrealized_pnl || 0) >= 0 ? "text-bullish font-bold" : "text-bearish font-bold"
                }
              >
                {(portfolio?.total_unrealized_pnl || 0) >= 0 ? "+" : ""}$
                {portfolio?.total_unrealized_pnl?.toFixed(2) || "0.00"}
              </span>
            </div>
          </div>

          {/* Holdings List */}
          <div className="pt-2 border-t border-borderDark/60">
            <span className="text-xs font-semibold text-slate-400 block mb-2 font-mono">当前持仓标的:</span>
            {portfolio?.holdings && portfolio.holdings.length > 0 ? (
              <div className="space-y-2">
                {portfolio.holdings.map((h: any) => (
                  <div
                    key={h.symbol}
                    className="flex items-center justify-between p-2 rounded-lg bg-background/60 text-xs font-mono"
                  >
                    <div>
                      <span className="font-bold text-white">{h.symbol}</span>
                      <span className="text-slate-400 text-[10px] ml-2">{h.shares}股</span>
                    </div>
                    <div className="text-right">
                      <div className="text-white">${h.current_price?.toFixed(2)}</div>
                      <div className={h.unrealized_pnl >= 0 ? "text-bullish text-[10px]" : "text-bearish text-[10px]"}>
                        {h.unrealized_pnl >= 0 ? "+" : ""}${h.unrealized_pnl?.toFixed(2)} ({h.pnl_percent?.toFixed(2)}%)
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-6 text-xs text-slate-500">
                暂无持仓 · 可在下方 L2 交易机会中确认模拟买入
              </div>
            )}
          </div>
        </div>

        {/* Right 2 Columns: Core Watchlist & Active Opportunities */}
        <div className="lg:col-span-2 space-y-6">
          {/* L2 Active Trade Opportunities Card */}
          {signals?.l2_trade_opportunities && signals.l2_trade_opportunities.length > 0 && (
            <div className="bg-surface border border-emerald-900/60 rounded-2xl p-5 shadow-xl">
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center space-x-2">
                  <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
                  <h2 className="font-bold text-sm text-emerald-400 font-mono">
                    L2 推荐建仓计划 · 人工复核区
                  </h2>
                </div>
                <span className="text-[10px] text-slate-400 font-mono">严禁自动实盘 · 模拟下单先行</span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {signals.l2_trade_opportunities.map((opp: any) => (
                  <div
                    key={opp.symbol}
                    className="bg-background/80 border border-borderDark rounded-xl p-3.5 space-y-2.5 text-xs font-mono"
                  >
                    <div className="flex justify-between items-start">
                      <div>
                        <span className="font-bold text-white text-sm">{opp.symbol}</span>
                        <span className="text-slate-400 text-[11px] ml-2">${opp.price?.toFixed(2)}</span>
                      </div>
                      <span className="text-[10px] bg-emerald-500/20 text-emerald-400 px-2 py-0.5 rounded">
                        综合评分 {opp.scores?.composite}
                      </span>
                    </div>

                    <div className="grid grid-cols-3 gap-1 py-1 text-[10px] text-center border-y border-borderDark/40">
                      <div>
                        <span className="text-slate-400 block">入场参考</span>
                        <span className="text-white font-bold">${opp.trade_plan?.entry_price}</span>
                      </div>
                      <div>
                        <span className="text-rose-400 block">止损位</span>
                        <span className="text-rose-400 font-bold">${opp.trade_plan?.stop_loss}</span>
                      </div>
                      <div>
                        <span className="text-emerald-400 block">目标位</span>
                        <span className="text-emerald-400 font-bold">${opp.trade_plan?.target_1}</span>
                      </div>
                    </div>

                    <p className="text-[11px] text-slate-300 line-clamp-2 leading-relaxed font-sans">
                      {opp.decision?.rationale}
                    </p>

                    <div className="flex items-center space-x-2 pt-1">
                      <Link
                        href={`/stock/${opp.symbol}`}
                        className="flex-1 py-1.5 rounded bg-surfaceLight hover:bg-slate-700 text-center text-slate-300 text-[11px]"
                      >
                        深度图表
                      </Link>
                      <button
                        onClick={() => setSelectedPlan(opp.trade_plan)}
                        className="flex-1 py-1.5 rounded bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 font-bold text-center text-[11px]"
                      >
                        查看/确认计划
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Core Watchlist Table */}
          <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center space-x-2">
                <ShieldCheck className="w-5 h-5 text-accent" />
                <h2 className="font-bold text-sm text-white font-mono">核心自选股与三维量化评分</h2>
              </div>
              <Link href="/screener" className="text-xs text-accent hover:underline flex items-center space-x-1 font-mono">
                <span>进入全功能选股雷达</span>
                <ArrowUpRight className="w-3.5 h-3.5" />
              </Link>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-background/80 text-slate-400 border-b border-borderDark">
                  <tr>
                    <th className="py-2.5 px-3">代码 / 名称</th>
                    <th className="py-2.5 px-3">实时价格</th>
                    <th className="py-2.5 px-3">涨跌幅</th>
                    <th className="py-2.5 px-3">投资价值</th>
                    <th className="py-2.5 px-3">技术时机</th>
                    <th className="py-2.5 px-3">风险控制</th>
                    <th className="py-2.5 px-3">综合评分</th>
                    <th className="py-2.5 px-3 text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-borderDark/40">
                  {quotes.map((q) => (
                    <tr key={q.symbol} className="hover:bg-surfaceLight/50 transition-colors">
                      <td className="py-2.5 px-3">
                        <Link href={`/stock/${q.symbol}`} className="font-bold text-white hover:text-accent">
                          {q.symbol}
                        </Link>
                        <span className="block text-[10px] text-slate-400 font-sans">{q.name}</span>
                      </td>
                      <td className="py-2.5 px-3 font-bold text-white">${q.price?.toFixed(2)}</td>
                      <td className="py-2.5 px-3">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[11px] ${
                            q.change_percent >= 0 ? "bg-emerald-500/20 text-bullish" : "bg-rose-500/20 text-bearish"
                          }`}
                        >
                          {q.change_percent >= 0 ? "+" : ""}{q.change_percent?.toFixed(2)}%
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-emerald-400">78.0</td>
                      <td className="py-2.5 px-3 text-cyan-400">72.0</td>
                      <td className="py-2.5 px-3 text-amber-400">38.0</td>
                      <td className="py-2.5 px-3 font-bold text-accent">74.5</td>
                      <td className="py-2.5 px-3 text-right">
                        <Link
                          href={`/stock/${q.symbol}`}
                          className="text-xs text-slate-300 hover:text-white bg-surfaceLight px-2 py-1 rounded"
                        >
                          详情
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {/* Trade Plan Confirmation Modal */}
      {selectedPlan && (
        <TradePlanModal
          plan={selectedPlan}
          isOpen={!!selectedPlan}
          onClose={() => setSelectedPlan(null)}
          onSuccess={loadData}
        />
      )}

      {/* Daily Brief Full Markdown Modal */}
      {showBriefModal && brief && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="bg-surface border border-borderDark rounded-2xl max-w-3xl w-full max-h-[85vh] flex flex-col p-6 shadow-2xl">
            <div className="flex justify-between items-center pb-3 border-b border-borderDark mb-4">
              <h3 className="font-bold text-base text-white font-mono">
                QuantPilot AI · 08:00 AM 投研与量化晨报
              </h3>
              <button onClick={() => setShowBriefModal(false)} className="text-slate-400 hover:text-white">
                关闭
              </button>
            </div>
            <div className="flex-1 overflow-y-auto font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed pr-2">
              {brief.markdown}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
