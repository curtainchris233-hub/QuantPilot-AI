"use client";

import React, { useState } from "react";
import { CheckCircle2, AlertTriangle, X, Shield, ArrowUpRight, TrendingUp } from "lucide-react";
import { confirmOrder } from "@/lib/api";

interface TradePlanModalProps {
  plan: any;
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: () => void;
}

export default function TradePlanModal({ plan, isOpen, onClose, onSuccess }: TradePlanModalProps) {
  const [loading, setLoading] = useState(false);
  const [successMsg, setSuccessMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  if (!isOpen || !plan) return null;

  const handleExecute = async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      await confirmOrder({
        symbol: plan.symbol,
        side: plan.side || "BUY",
        shares: plan.suggested_shares || 10,
        price: plan.entry_price || 100.0,
      });
      setSuccessMsg(`已成功模拟下单 ${plan.suggested_shares} 股 ${plan.symbol}！`);
      setTimeout(() => {
        if (onSuccess) onSuccess();
        onClose();
      }, 1500);
    } catch (err: any) {
      setErrorMsg(err.message || "下单执行失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
      <div className="bg-surface border border-borderDark rounded-2xl max-w-lg w-full p-6 shadow-2xl relative">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-slate-400 hover:text-white"
        >
          <X className="w-5 h-5" />
        </button>

        {/* Modal Header */}
        <div className="flex items-center space-x-3 mb-4">
          <div className="w-10 h-10 rounded-xl bg-accent/20 flex items-center justify-center text-accent">
            <Shield className="w-5 h-5" />
          </div>
          <div>
            <h3 className="font-bold text-lg text-white font-mono flex items-center space-x-2">
              <span>{plan.symbol} 交易执行计划</span>
              <span className="text-xs bg-emerald-500/20 text-emerald-400 px-2 py-0.5 rounded font-sans">
                盈亏比 1:{plan.risk_reward_ratio}
              </span>
            </h3>
            <p className="text-xs text-slate-400">严格遵守 1.5% 账户风险预算与止损纪律</p>
          </div>
        </div>

        {/* Parameters Grid */}
        <div className="grid grid-cols-2 gap-3 mb-4 text-xs font-mono">
          <div className="bg-background/80 p-3 rounded-lg border border-borderDark/60">
            <span className="text-slate-400 block mb-1">建议入场参考价</span>
            <span className="text-base font-bold text-white">${plan.entry_price?.toFixed(2)}</span>
          </div>

          <div className="bg-background/80 p-3 rounded-lg border border-rose-950/40">
            <span className="text-rose-400 block mb-1">防守止损位 (SL)</span>
            <span className="text-base font-bold text-rose-400">${plan.stop_loss?.toFixed(2)}</span>
          </div>

          <div className="bg-background/80 p-3 rounded-lg border border-emerald-950/40">
            <span className="text-emerald-400 block mb-1">第一目标止盈 (TP1)</span>
            <span className="text-base font-bold text-emerald-400">${plan.target_1?.toFixed(2)}</span>
          </div>

          <div className="bg-background/80 p-3 rounded-lg border border-cyan-950/40">
            <span className="text-cyan-400 block mb-1">第二延伸目标 (TP2)</span>
            <span className="text-base font-bold text-cyan-400">${plan.target_2?.toFixed(2)}</span>
          </div>
        </div>

        {/* Sizing & Invalidation Card */}
        <div className="bg-surfaceLight/50 p-3.5 rounded-xl border border-borderDark/60 mb-4 text-xs space-y-2">
          <div className="flex justify-between items-center text-slate-300 font-mono">
            <span>建议下单股数:</span>
            <span className="font-bold text-white text-sm">{plan.suggested_shares} 股</span>
          </div>
          <div className="flex justify-between items-center text-slate-300 font-mono">
            <span>预计动用本金:</span>
            <span className="font-bold text-slate-200">${plan.estimated_allocation?.toFixed(2)}</span>
          </div>
          <div className="flex justify-between items-center text-slate-300 font-mono">
            <span>单笔最大风险敞口:</span>
            <span className="font-bold text-rose-300">${plan.max_risk_dollars?.toFixed(2)} (1.5%)</span>
          </div>
          <div className="pt-2 border-t border-borderDark/60">
            <span className="text-slate-400 block mb-1 font-semibold">投资逻辑:</span>
            <p className="text-slate-300 text-[11px] leading-relaxed">{plan.thesis}</p>
          </div>
          <div>
            <span className="text-rose-400 block mb-1 font-semibold">失效与平仓条件:</span>
            <p className="text-slate-400 text-[11px] leading-relaxed">{plan.invalidation_condition}</p>
          </div>
        </div>

        {successMsg && (
          <div className="p-3 mb-4 rounded-lg bg-emerald-500/20 text-emerald-400 text-xs flex items-center space-x-2">
            <CheckCircle2 className="w-4 h-4" />
            <span>{successMsg}</span>
          </div>
        )}

        {errorMsg && (
          <div className="p-3 mb-4 rounded-lg bg-rose-500/20 text-rose-400 text-xs flex items-center space-x-2">
            <AlertTriangle className="w-4 h-4" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Action Buttons */}
        <div className="flex items-center space-x-3">
          <button
            onClick={onClose}
            className="w-1/3 py-2.5 rounded-lg border border-borderDark text-xs text-slate-300 hover:text-white hover:bg-surfaceLight transition-all"
          >
            取消
          </button>
          <button
            onClick={handleExecute}
            disabled={loading}
            className="w-2/3 py-2.5 rounded-lg bg-gradient-to-r from-accent to-emerald-500 text-black font-bold text-xs flex items-center justify-center space-x-1.5 shadow-lg shadow-accent/25 hover:opacity-95 transition-all disabled:opacity-50"
          >
            <ArrowUpRight className="w-4 h-4" />
            <span>{loading ? "执行中..." : "人工复核无误 · 模拟下单"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
