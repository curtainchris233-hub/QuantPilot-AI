"use client";

import React, { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  TrendingUp,
  Search,
  Sliders,
  Shield,
  Activity,
  ArrowUpRight,
  Database,
  Layers,
  FileCheck
} from "lucide-react";
import { fetchQuote, fetchBars, fetchScore } from "@/lib/api";
import StockChart from "@/components/StockChart";
import ScoreGauge from "@/components/ScoreGauge";
import TradePlanModal from "@/components/TradePlanModal";

export default function StockDetailPage() {
  const params = useParams();
  const router = useRouter();
  const rawSymbol = (params?.symbol as string) || "NVDA";
  const symbol = rawSymbol.toUpperCase();

  const [searchInput, setSearchInput] = useState(symbol);
  const [quote, setQuote] = useState<any>(null);
  const [bars, setBars] = useState<any[]>([]);
  const [scoreData, setScoreData] = useState<any>(null);
  const [period, setPeriod] = useState("1y");
  const [activeTab, setActiveTab] = useState<"breakdown" | "trace" | "thesis">("breakdown");
  const [selectedPlan, setSelectedPlan] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      fetchQuote(symbol).catch(() => null),
      fetchBars(symbol, period).catch(() => []),
      fetchScore(symbol).catch(() => null),
    ]).then(([qData, bData, sData]) => {
      setQuote(qData);
      setBars(bData);
      setScoreData(sData);
      setLoading(false);
    });
  }, [symbol, period]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (searchInput.trim()) {
      router.push(`/stock/${searchInput.trim().toUpperCase()}`);
    }
  };

  const handleOpenPlan = () => {
    if (!scoreData || !quote) return;
    const price = quote.price || 100.0;
    const plan = {
      symbol,
      side: "BUY",
      entry_price: price,
      stop_loss: Number((price * 0.945).toFixed(2)),
      target_1: Number((price * 1.11).toFixed(2)),
      target_2: Number((price * 1.19).toFixed(2)),
      risk_reward_ratio: 2.0,
      suggested_shares: Math.max(1, Math.floor(1500 / (price * 0.055))),
      estimated_allocation: Number((price * Math.max(1, Math.floor(1500 / (price * 0.055)))).toFixed(2)),
      max_risk_dollars: 1500.0,
      thesis: `${symbol} 投资价值评分 ${scoreData.investment_score}，时机评分 ${scoreData.timing_score}。均线处于右侧上行通道，基本面与技术突破共振。`,
      invalidation_condition: `日线收盘价跌破防守止损位 $${(price * 0.945).toFixed(2)}，或大盘系统性风险激增，该多头计划作废。`
    };
    setSelectedPlan(plan);
  };

  return (
    <div className="space-y-6">
      {/* Symbol Search & Header Ribbon */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div className="flex flex-wrap items-center gap-4">
          <div>
            <div className="flex items-center space-x-2">
              <h1 className="text-2xl font-bold text-white font-mono">{symbol}</h1>
              <span className="text-xs bg-surfaceLight border border-borderDark px-2 py-0.5 rounded text-slate-300">
                {quote?.exchange || "US"}
              </span>
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400">
                {quote?.quality_status || "REALTIME"}
              </span>
            </div>
            <p className="text-xs text-slate-400 font-sans mt-0.5">{quote?.name || symbol}</p>
          </div>

          <div className="border-l border-borderDark pl-4 flex items-baseline space-x-3 font-mono">
            <span className="text-3xl font-bold text-white">
              ${quote?.price ? quote.price.toFixed(2) : "---"}
            </span>
            <span
              className={`text-sm font-bold ${
                (quote?.change_percent || 0) >= 0 ? "text-bullish" : "text-bearish"
              }`}
            >
              {(quote?.change_percent || 0) >= 0 ? "+" : ""}{quote?.change_percent?.toFixed(2)}%
            </span>
          </div>
        </div>

        {/* Quick Actions & Ticker Switcher */}
        <div className="flex items-center space-x-3 w-full md:w-auto">
          <form onSubmit={handleSearch} className="relative flex-1 md:w-48">
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="搜索股票代码..."
              className="w-full bg-background border border-borderDark rounded-xl pl-8 pr-3 py-1.5 text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:border-accent"
            />
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
          </form>

          <button
            onClick={handleOpenPlan}
            className="bg-gradient-to-r from-accent to-emerald-500 hover:opacity-95 text-black font-bold text-xs px-3.5 py-2 rounded-xl flex items-center space-x-1.5 font-mono shadow-lg shadow-accent/20"
          >
            <Shield className="w-4 h-4" />
            <span>生成交易计划</span>
          </button>

          <Link
            href={`/strategy?symbol=${symbol}`}
            className="bg-surfaceLight hover:bg-slate-700 border border-borderDark text-slate-200 text-xs px-3 py-2 rounded-xl flex items-center space-x-1 font-mono"
          >
            <Sliders className="w-4 h-4" />
            <span>回测</span>
          </Link>
        </div>
      </div>

      {/* Main Grid: Chart on Left, 3D Gauges on Right */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Interactive K-Line Chart */}
        <div className="lg:col-span-2 space-y-6">
          <StockChart
            bars={bars}
            symbol={symbol}
            activePeriod={period}
            onPeriodChange={(p) => setPeriod(p)}
          />

          {/* Key Fundamentals Card */}
          <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl">
            <h3 className="font-bold text-xs text-slate-400 font-mono uppercase tracking-wider mb-3">
              基本面与核心财务指标
            </h3>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
              <div className="bg-background/60 p-3 rounded-lg border border-borderDark/40">
                <span className="text-slate-400 block mb-1">总市值 (Market Cap)</span>
                <span className="text-white font-bold">
                  {quote?.market_cap ? `$${(quote.market_cap / 1e9).toFixed(2)}B` : "---"}
                </span>
              </div>
              <div className="bg-background/60 p-3 rounded-lg border border-borderDark/40">
                <span className="text-slate-400 block mb-1">市盈率 (P/E TTM)</span>
                <span className="text-white font-bold">{quote?.pe_ratio?.toFixed(1) || "---"}</span>
              </div>
              <div className="bg-background/60 p-3 rounded-lg border border-borderDark/40">
                <span className="text-slate-400 block mb-1">市净率 (P/B)</span>
                <span className="text-white font-bold">{quote?.pb_ratio?.toFixed(2) || "---"}</span>
              </div>
              <div className="bg-background/60 p-3 rounded-lg border border-borderDark/40">
                <span className="text-slate-400 block mb-1">成交量 (Volume)</span>
                <span className="text-white font-bold">
                  {quote?.volume ? `${(quote.volume / 1e6).toFixed(2)}M` : "---"}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Right Column: 3D Score Dashboard & Deep Dive Tabs */}
        <div className="lg:col-span-1 space-y-6">
          {/* 3D Score Gauges */}
          <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-borderDark/60 pb-3">
              <h2 className="font-bold text-sm text-white font-mono flex items-center space-x-2">
                <Activity className="w-4 h-4 text-accent" />
                <span>三维多因子量化评分</span>
              </h2>
              <span className="text-xs font-bold text-accent font-mono">
                综合: {scoreData?.composite_score?.toFixed(1) || "---"}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <ScoreGauge
                title="投资价值"
                score={scoreData?.investment_score || 0}
                type="investment"
                subtext="基本面质量"
              />
              <ScoreGauge
                title="技术时机"
                score={scoreData?.timing_score || 0}
                type="timing"
                subtext="动量与趋势"
              />
              <ScoreGauge
                title="风险控制"
                score={scoreData?.risk_score || 0}
                type="risk"
                subtext="波动与回撤"
              />
            </div>
          </div>

          {/* Deep Dive Sub-tabs */}
          <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
            {/* Tab navigation */}
            <div className="flex border-b border-borderDark/60 text-xs font-mono">
              <button
                onClick={() => setActiveTab("breakdown")}
                className={`flex-1 py-2 text-center border-b-2 transition-all ${
                  activeTab === "breakdown" ? "border-accent text-accent font-bold" : "border-transparent text-slate-400"
                }`}
              >
                细项得分
              </button>
              <button
                onClick={() => setActiveTab("trace")}
                className={`flex-1 py-2 text-center border-b-2 transition-all ${
                  activeTab === "trace" ? "border-accent text-accent font-bold" : "border-transparent text-slate-400"
                }`}
              >
                计算溯源
              </button>
              <button
                onClick={() => setActiveTab("thesis")}
                className={`flex-1 py-2 text-center border-b-2 transition-all ${
                  activeTab === "thesis" ? "border-accent text-accent font-bold" : "border-transparent text-slate-400"
                }`}
              >
                AI 研报论点
              </button>
            </div>

            {/* Tab Contents */}
            {activeTab === "breakdown" && (
              <div className="space-y-3 text-xs font-mono">
                {scoreData?.breakdown?.investment && (
                  <div>
                    <span className="text-[11px] text-emerald-400 font-semibold block mb-1.5">
                      投资价值子项 (Investment):
                    </span>
                    <div className="space-y-1 bg-background/50 p-2.5 rounded-lg">
                      {Object.entries(scoreData.breakdown.investment).map(([k, v]: any) => (
                        <div key={k} className="flex justify-between text-slate-300">
                          <span className="capitalize">{k}:</span>
                          <span className="text-white font-bold">{v}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {scoreData?.breakdown?.timing && (
                  <div>
                    <span className="text-[11px] text-cyan-400 font-semibold block mb-1.5">
                      技术时机子项 (Timing):
                    </span>
                    <div className="space-y-1 bg-background/50 p-2.5 rounded-lg">
                      {Object.entries(scoreData.breakdown.timing).map(([k, v]: any) => (
                        <div key={k} className="flex justify-between text-slate-300">
                          <span className="capitalize">{k}:</span>
                          <span className="text-white font-bold">{v}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeTab === "trace" && (
              <div className="text-xs font-mono space-y-2 text-slate-300 bg-background/60 p-3 rounded-xl border border-borderDark/40">
                <span className="text-slate-400 block font-semibold mb-1">综合评分公式:</span>
                <code className="text-accent text-[11px] block bg-surface p-2 rounded">
                  {scoreData?.calculation_trace?.composite_formula || "(Inv * 0.5 + Tim * 0.5) * Risk_Factor"}
                </code>
                <div className="pt-2 text-[11px] space-y-1">
                  <div>RSI-14: <strong className="text-white">{scoreData?.calculation_trace?.timing_trace?.rsi14}</strong></div>
                  <div>20D 成交量放大倍数: <strong className="text-white">{scoreData?.calculation_trace?.timing_trace?.volume_ratio_20d}x</strong></div>
                  <div>年化历史波动率: <strong className="text-white">{scoreData?.calculation_trace?.risk_trace?.annualized_volatility}%</strong></div>
                  <div>观测最大回撤: <strong className="text-rose-400">{scoreData?.calculation_trace?.risk_trace?.max_drawdown_observed}%</strong></div>
                </div>
              </div>
            )}

            {activeTab === "thesis" && (
              <div className="text-xs space-y-3 font-sans text-slate-300 leading-relaxed">
                <div className="p-3 bg-surfaceLight/40 rounded-xl border border-borderDark/40">
                  <span className="font-semibold text-emerald-400 block mb-1 font-mono">1. 护城河与竞争格局</span>
                  <p className="text-slate-300 text-[11px]">
                    {symbol} 在核心业务领域保持显著的规模优势与技术研发壁垒，自由现金流充沛。
                  </p>
                </div>
                <div className="p-3 bg-surfaceLight/40 rounded-xl border border-borderDark/40">
                  <span className="font-semibold text-cyan-400 block mb-1 font-mono">2. 业绩预期差与催化剂</span>
                  <p className="text-slate-300 text-[11px]">
                    市场普遍预期下季度营业收入维持稳健增长，机构一致预期上修动量良好。
                  </p>
                </div>
                <div className="p-3 bg-surfaceLight/40 rounded-xl border border-rose-950/40">
                  <span className="font-semibold text-rose-400 block mb-1 font-mono">3. 投资逻辑证伪条件</span>
                  <p className="text-slate-300 text-[11px]">
                    若核心业务单季毛利率出现持续两个季度滑坡，或日线收盘价跌破重要均线支撑，多头逻辑证伪。
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Trade Plan Modal */}
      {selectedPlan && (
        <TradePlanModal
          plan={selectedPlan}
          isOpen={!!selectedPlan}
          onClose={() => setSelectedPlan(null)}
        />
      )}
    </div>
  );
}
