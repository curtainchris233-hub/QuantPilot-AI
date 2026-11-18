"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { TrendingUp, Filter, Sliders, ArrowUpRight, RotateCcw, Shield } from "lucide-react";
import { fetchScreener } from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";

export default function ScreenerPage() {
  const [minInv, setMinInv] = useState(60);
  const [minTim, setMinTim] = useState(55);
  const [maxRisk, setMaxRisk] = useState(60);
  const [maxPe, setMaxPe] = useState(80);
  const [sortBy, setSortBy] = useState("composite_score");
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedPlan, setSelectedPlan] = useState<any>(null);

  const runScan = async () => {
    setLoading(true);
    try {
      const data = await fetchScreener({
        min_investment_score: minInv,
        min_timing_score: minTim,
        max_risk_score: maxRisk,
        max_pe: maxPe,
        sort_by: sortBy,
        sort_desc: true,
      });
      setResults(data.items || []);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runScan();
  }, []);

  const handleApplyPreset = (preset: string) => {
    if (preset === "l2") {
      setMinInv(75);
      setMinTim(68);
      setMaxRisk(45);
      setMaxPe(70);
    } else if (preset === "value") {
      setMinInv(80);
      setMinTim(50);
      setMaxRisk(40);
      setMaxPe(30);
    } else if (preset === "momentum") {
      setMinInv(60);
      setMinTim(75);
      setMaxRisk(60);
      setMaxPe(100);
    } else {
      setMinInv(0);
      setMinTim(0);
      setMaxRisk(100);
      setMaxPe(999);
    }
  };

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <TrendingUp className="w-5 h-5 text-accent" />
            <h1 className="text-xl font-bold text-white font-mono">多因子选股雷达 (Stock Screener)</h1>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            横截面多因子扫描：基本面投资价值 × 技术时机突破 × 严格风险敞口过滤
          </p>
        </div>

        <div className="flex items-center space-x-2">
          <button
            onClick={() => handleApplyPreset("all")}
            className="px-3 py-1.5 rounded-lg bg-surfaceLight hover:bg-slate-700 text-xs font-mono text-slate-300"
          >
            全部
          </button>
          <button
            onClick={() => handleApplyPreset("l2")}
            className="px-3 py-1.5 rounded-lg bg-emerald-500/20 text-emerald-400 hover:bg-emerald-500/30 text-xs font-mono font-bold"
          >
            L2 机会精选
          </button>
          <button
            onClick={() => handleApplyPreset("value")}
            className="px-3 py-1.5 rounded-lg bg-cyan-500/20 text-cyan-400 hover:bg-cyan-500/30 text-xs font-mono"
          >
            深度价值
          </button>
          <button
            onClick={() => handleApplyPreset("momentum")}
            className="px-3 py-1.5 rounded-lg bg-amber-500/20 text-amber-400 hover:bg-amber-500/30 text-xs font-mono"
          >
            右侧动量
          </button>
        </div>
      </div>

      {/* Filter Toolbar */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <div className="flex items-center space-x-2 text-xs font-mono text-slate-300 border-b border-borderDark/60 pb-3">
          <Filter className="w-4 h-4 text-accent" />
          <span>多因子筛选条件调整</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs font-mono">
          <div>
            <div className="flex justify-between text-slate-400 mb-1">
              <span>最低投资评分:</span>
              <span className="text-emerald-400 font-bold">{minInv}</span>
            </div>
            <input
              type="range"
              min="0"
              max="90"
              step="5"
              value={minInv}
              onChange={(e) => setMinInv(Number(e.target.value))}
              className="w-full accent-emerald-500 cursor-pointer"
            />
          </div>

          <div>
            <div className="flex justify-between text-slate-400 mb-1">
              <span>最低时机评分:</span>
              <span className="text-cyan-400 font-bold">{minTim}</span>
            </div>
            <input
              type="range"
              min="0"
              max="90"
              step="5"
              value={minTim}
              onChange={(e) => setMinTim(Number(e.target.value))}
              className="w-full accent-cyan-500 cursor-pointer"
            />
          </div>

          <div>
            <div className="flex justify-between text-slate-400 mb-1">
              <span>最高风险阈值:</span>
              <span className="text-rose-400 font-bold">{maxRisk}</span>
            </div>
            <input
              type="range"
              min="20"
              max="100"
              step="5"
              value={maxRisk}
              onChange={(e) => setMaxRisk(Number(e.target.value))}
              className="w-full accent-rose-500 cursor-pointer"
            />
          </div>

          <div>
            <div className="flex justify-between text-slate-400 mb-1">
              <span>最高市盈率 (P/E):</span>
              <span className="text-amber-400 font-bold">{maxPe}x</span>
            </div>
            <input
              type="range"
              min="15"
              max="120"
              step="5"
              value={maxPe}
              onChange={(e) => setMaxPe(Number(e.target.value))}
              className="w-full accent-amber-500 cursor-pointer"
            />
          </div>
        </div>

        <div className="flex justify-end pt-2">
          <button
            onClick={runScan}
            disabled={loading}
            className="px-5 py-2 rounded-xl bg-gradient-to-r from-accent to-emerald-500 text-black font-bold text-xs font-mono shadow-lg shadow-accent/20 hover:opacity-95 transition-all disabled:opacity-50"
          >
            {loading ? "正在扫描标的池..." : "应用条件 · 运行筛选"}
          </button>
        </div>
      </div>

      {/* Results Table */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <div className="flex justify-between items-center">
          <span className="text-xs font-mono text-slate-400">
            筛选结果：共命中 <strong className="text-accent">{results.length}</strong> 只符合条件的优质标的
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs font-mono">
            <thead className="bg-background/80 text-slate-400 border-b border-borderDark">
              <tr>
                <th className="py-2.5 px-3">代码 / 名称</th>
                <th className="py-2.5 px-3">现价</th>
                <th className="py-2.5 px-3">涨跌幅</th>
                <th className="py-2.5 px-3">P/E</th>
                <th className="py-2.5 px-3">投资价值</th>
                <th className="py-2.5 px-3">技术时机</th>
                <th className="py-2.5 px-3">风险控制</th>
                <th className="py-2.5 px-3">综合评分</th>
                <th className="py-2.5 px-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-borderDark/40">
              {results.map((item) => (
                <tr key={item.symbol} className="hover:bg-surfaceLight/50 transition-colors">
                  <td className="py-2.5 px-3">
                    <Link href={`/stock/${item.symbol}`} className="font-bold text-white hover:text-accent">
                      {item.symbol}
                    </Link>
                    <span className="block text-[10px] text-slate-400 font-sans">{item.name}</span>
                  </td>
                  <td className="py-2.5 px-3 font-bold text-white">${item.price?.toFixed(2)}</td>
                  <td className="py-2.5 px-3">
                    <span
                      className={`px-1.5 py-0.5 rounded text-[11px] ${
                        item.change_percent >= 0 ? "bg-emerald-500/20 text-bullish" : "bg-rose-500/20 text-bearish"
                      }`}
                    >
                      {item.change_percent >= 0 ? "+" : ""}{item.change_percent?.toFixed(2)}%
                    </span>
                  </td>
                  <td className="py-2.5 px-3 text-slate-300">{item.pe_ratio ? `${item.pe_ratio}x` : "---"}</td>
                  <td className="py-2.5 px-3 text-emerald-400">{item.investment_score}</td>
                  <td className="py-2.5 px-3 text-cyan-400">{item.timing_score}</td>
                  <td className="py-2.5 px-3 text-amber-400">{item.risk_score}</td>
                  <td className="py-2.5 px-3 font-bold text-accent">{item.composite_score}</td>
                  <td className="py-2.5 px-3 text-right space-x-2">
                    <Link
                      href={`/stock/${item.symbol}`}
                      className="text-xs text-slate-300 hover:text-white bg-surfaceLight px-2 py-1 rounded"
                    >
                      详情
                    </Link>
                    <Link
                      href={`/strategy?symbol=${item.symbol}`}
                      className="text-xs text-cyan-300 hover:text-white bg-cyan-950/40 border border-cyan-800/40 px-2 py-1 rounded"
                    >
                      回测
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
