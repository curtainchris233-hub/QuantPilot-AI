"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ShieldAlert,
  AlertTriangle,
  TrendingUp,
  Compass,
  FileText,
  RotateCcw,
  CheckCircle,
  ArrowUpRight
} from "lucide-react";
import { fetchActiveSignals, fetchDailyBrief } from "@/lib/api";
import TradePlanModal from "@/components/TradePlanModal";

export default function SignalCenterPage() {
  const [activeTab, setActiveTab] = useState<"l2" | "l1" | "l3" | "brief">("l2");
  const [signals, setSignals] = useState<any>(null);
  const [brief, setBrief] = useState<any>(null);
  const [selectedPlan, setSelectedPlan] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  const loadData = async () => {
    setLoading(true);
    try {
      const [sigData, briefData] = await Promise.all([
        fetchActiveSignals().catch(() => null),
        fetchDailyBrief().catch(() => null),
      ]);
      setSignals(sigData);
      setBrief(briefData);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const l1 = signals?.l1_risk_exits || [];
  const l2 = signals?.l2_trade_opportunities || [];
  const l3 = signals?.l3_watchlist || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <ShieldAlert className="w-5 h-5 text-accent" />
            <h1 className="text-xl font-bold text-white font-mono">交易信号与事件中心 (Signal Center)</h1>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            三级分流架构：L1 极高风险退出 · L2 正式买入计划 · L3 动量观察 · 08:00 AM 投研晨报
          </p>
        </div>

        <button
          onClick={loadData}
          className="flex items-center space-x-1.5 px-3.5 py-2 bg-surfaceLight hover:bg-slate-700 rounded-xl text-xs font-mono text-slate-200"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span>刷新信号</span>
        </button>
      </div>

      {/* Triage Tabs Navigation */}
      <div className="flex border-b border-borderDark/80 space-x-4 text-xs font-mono">
        <button
          onClick={() => setActiveTab("l2")}
          className={`pb-3 flex items-center space-x-2 border-b-2 font-bold transition-all ${
            activeTab === "l2"
              ? "border-emerald-400 text-emerald-400"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          <TrendingUp className="w-4 h-4" />
          <span>L2 正式交易机会 ({l2.length})</span>
        </button>

        <button
          onClick={() => setActiveTab("l1")}
          className={`pb-3 flex items-center space-x-2 border-b-2 font-bold transition-all ${
            activeTab === "l1"
              ? "border-rose-400 text-rose-400"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          <AlertTriangle className="w-4 h-4" />
          <span>L1 风险防守退出 ({l1.length})</span>
        </button>

        <button
          onClick={() => setActiveTab("l3")}
          className={`pb-3 flex items-center space-x-2 border-b-2 font-bold transition-all ${
            activeTab === "l3"
              ? "border-cyan-400 text-cyan-400"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          <Compass className="w-4 h-4" />
          <span>L3 观察池追踪 ({l3.length})</span>
        </button>

        <button
          onClick={() => setActiveTab("brief")}
          className={`pb-3 flex items-center space-x-2 border-b-2 font-bold transition-all ${
            activeTab === "brief"
              ? "border-accent text-accent"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          <FileText className="w-4 h-4" />
          <span>08:00 晨报全文</span>
        </button>
      </div>

      {/* Tab 1: L2 Opportunities */}
      {activeTab === "l2" && (
        <div className="space-y-4">
          {l2.length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {l2.map((item: any) => (
                <div
                  key={item.symbol}
                  className="bg-surface border border-emerald-950/70 rounded-2xl p-5 shadow-xl space-y-3"
                >
                  <div className="flex justify-between items-start">
                    <div>
                      <div className="flex items-center space-x-2">
                        <span className="font-bold text-lg text-white font-mono">{item.symbol}</span>
                        <span className="text-xs bg-emerald-500/20 text-emerald-400 px-2 py-0.5 rounded font-mono font-bold">
                          L2 BUY SETUP
                        </span>
                      </div>
                      <span className="text-xs text-slate-400">{item.name}</span>
                    </div>
                    <div className="text-right font-mono">
                      <span className="text-lg font-bold text-white">${item.price?.toFixed(2)}</span>
                      <span className="block text-[11px] text-bullish">
                        +{item.change_percent?.toFixed(2)}%
                      </span>
                    </div>
                  </div>

                  <div className="p-3 bg-background/80 rounded-xl border border-borderDark/50 text-xs font-mono grid grid-cols-3 gap-2 text-center">
                    <div>
                      <span className="text-slate-400 block text-[10px]">入场参考</span>
                      <strong className="text-white">${item.trade_plan?.entry_price}</strong>
                    </div>
                    <div>
                      <span className="text-rose-400 block text-[10px]">防守止损</span>
                      <strong className="text-rose-400">${item.trade_plan?.stop_loss}</strong>
                    </div>
                    <div>
                      <span className="text-emerald-400 block text-[10px]">目标获利</span>
                      <strong className="text-emerald-400">${item.trade_plan?.target_1}</strong>
                    </div>
                  </div>

                  <p className="text-xs text-slate-300 leading-relaxed font-sans">
                    {item.decision?.rationale}
                  </p>

                  <div className="flex items-center space-x-2 pt-2 border-t border-borderDark/40">
                    <Link
                      href={`/stock/${item.symbol}`}
                      className="flex-1 py-2 rounded-lg bg-surfaceLight hover:bg-slate-700 text-center text-xs font-mono text-slate-200"
                    >
                      K线深挖
                    </Link>
                    <button
                      onClick={() => setSelectedPlan(item.trade_plan)}
                      className="flex-1 py-2 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 font-bold text-center text-xs font-mono"
                    >
                      复核并执行下单
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="bg-surface p-12 rounded-2xl border border-borderDark text-center text-slate-500 text-xs font-mono">
              今日尚未触发新的 L2 交易机会，保持仓位纪律耐心等待。
            </div>
          )}
        </div>
      )}

      {/* Tab 2: L1 Risk Exits */}
      {activeTab === "l1" && (
        <div className="space-y-4">
          {l1.length > 0 ? (
            <div className="space-y-3">
              {l1.map((item: any) => (
                <div
                  key={item.symbol}
                  className="bg-surface border border-rose-950 rounded-2xl p-4 shadow-xl flex items-center justify-between"
                >
                  <div className="space-y-1">
                    <div className="flex items-center space-x-2">
                      <span className="font-bold text-white font-mono">{item.symbol}</span>
                      <span className="text-xs bg-rose-500/20 text-rose-400 px-2 py-0.5 rounded font-mono font-bold">
                        {item.decision?.title}
                      </span>
                    </div>
                    <p className="text-xs text-slate-300 font-sans">{item.decision?.rationale}</p>
                  </div>
                  <div className="text-right font-mono">
                    <span className="text-sm font-bold text-white">${item.price?.toFixed(2)}</span>
                    <span className="block text-xs text-rose-400">风险评分: {item.scores?.risk}</span>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="bg-surface p-12 rounded-2xl border border-borderDark text-center text-slate-500 text-xs font-mono">
              当前持仓与自选池均运行在正常安全边际内，未触发 L1 紧急止损。
            </div>
          )}
        </div>
      )}

      {/* Tab 3: L3 Watchlist */}
      {activeTab === "l3" && (
        <div className="space-y-3">
          {l3.map((item: any) => (
            <div
              key={item.symbol}
              className="bg-surface border border-borderDark rounded-xl p-3.5 flex items-center justify-between text-xs font-mono"
            >
              <div>
                <span className="font-bold text-white text-sm">{item.symbol}</span>
                <span className="text-slate-400 ml-2">{item.decision?.rationale}</span>
              </div>
              <div className="flex items-center space-x-4">
                <span className="text-white">${item.price?.toFixed(2)}</span>
                <span className="text-cyan-400 font-bold">综合 {item.scores?.composite}</span>
                <Link
                  href={`/stock/${item.symbol}`}
                  className="text-xs text-slate-300 hover:text-white bg-surfaceLight px-2.5 py-1 rounded"
                >
                  详情
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Tab 4: 08:00 AM Daily Brief Report */}
      {activeTab === "brief" && brief && (
        <div className="bg-surface border border-borderDark rounded-2xl p-6 shadow-xl space-y-4">
          <div className="flex justify-between items-center pb-3 border-b border-borderDark">
            <span className="font-bold text-sm text-white font-mono">
              QuantPilot 智能投研晨报 ({brief.date})
            </span>
            <span className="text-xs text-slate-400 font-mono">每日北京时间 08:00 自动归档</span>
          </div>
          <div className="font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed">
            {brief.markdown}
          </div>
        </div>
      )}

      {/* Modal */}
      {selectedPlan && (
        <TradePlanModal
          plan={selectedPlan}
          isOpen={!!selectedPlan}
          onClose={() => setSelectedPlan(null)}
          onSuccess={loadData}
        />
      )}
    </div>
  );
}
