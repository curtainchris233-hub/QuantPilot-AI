"use client";

import React, { useEffect, useState } from "react";
import {
  Settings as SettingsIcon,
  Cpu,
  Database,
  Sliders,
  CheckCircle2,
  AlertTriangle,
  Save,
  Key,
  Server
} from "lucide-react";
import { fetchAdaptersStatus, fetchHealth, fetchConfig, updateConfig } from "@/lib/api";

export default function SettingsPage() {
  const [adapters, setAdapters] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [config, setConfig] = useState<any>(null);
  const [savedSuccess, setSavedSuccess] = useState(false);

  useEffect(() => {
    fetchAdaptersStatus().then(setAdapters).catch(() => {});
    fetchHealth().then(setHealth).catch(() => {});
    fetchConfig().then(setConfig).catch(() => {});
  }, []);

  const handleSave = async () => {
    try {
      await updateConfig(config);
      setSavedSuccess(true);
      setTimeout(() => setSavedSuccess(false), 2000);
    } catch (e) {
      console.error(e);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between bg-surface border border-borderDark rounded-2xl p-5 shadow-xl gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <SettingsIcon className="w-5 h-5 text-accent" />
            <h1 className="text-xl font-bold text-white font-mono">系统配置与引擎诊断 (Settings)</h1>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            数据源健康度 · 上游引擎适配器挂载 · 3D 评分权重定制 · 决策矩阵阈值
          </p>
        </div>

        <button
          onClick={handleSave}
          className="flex items-center space-x-1.5 px-4 py-2 bg-gradient-to-r from-accent to-emerald-500 hover:opacity-95 text-black font-bold text-xs font-mono rounded-xl shadow-lg shadow-accent/20 transition-all"
        >
          <Save className="w-4 h-4" />
          <span>保存配置变更</span>
        </button>
      </div>

      {savedSuccess && (
        <div className="p-3 bg-emerald-500/20 border border-emerald-500/40 text-emerald-400 text-xs font-mono rounded-xl flex items-center space-x-2">
          <CheckCircle2 className="w-4 h-4" />
          <span>配置已成功更新并生效！</span>
        </div>
      )}

      {/* Upstream Adapters Grid */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <div className="flex items-center justify-between border-b border-borderDark/60 pb-3">
          <div className="flex items-center space-x-2">
            <Cpu className="w-5 h-5 text-accent" />
            <h2 className="font-bold text-sm text-white font-mono">上游引擎适配器检测 (Engine Adapters)</h2>
          </div>
          <span className="text-xs text-slate-400 font-mono">三位一体投研矩阵</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Vibe-Research */}
          <div className="bg-background/80 border border-borderDark rounded-xl p-4 space-y-2 text-xs font-mono">
            <div className="flex justify-between items-center">
              <span className="font-bold text-white">Vibe-Research</span>
              <span
                className={`text-[10px] px-2 py-0.5 rounded font-bold ${
                  adapters?.vibe_research?.available
                    ? "bg-emerald-500/20 text-emerald-400"
                    : "bg-amber-500/20 text-amber-400"
                }`}
              >
                {adapters?.vibe_research?.status || "DETECTING"}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 font-sans">
              168 个金融数据端点、确定性计算函数库 (calc/) 与六阶段个股研报框架。
            </p>
            <div className="text-[10px] text-slate-500 truncate">
              路径: {adapters?.vibe_research?.path}
            </div>
          </div>

          {/* Vibe-Trading */}
          <div className="bg-background/80 border border-borderDark rounded-xl p-4 space-y-2 text-xs font-mono">
            <div className="flex justify-between items-center">
              <span className="font-bold text-white">Vibe-Trading</span>
              <span
                className={`text-[10px] px-2 py-0.5 rounded font-bold ${
                  adapters?.vibe_trading?.available
                    ? "bg-emerald-500/20 text-emerald-400"
                    : "bg-amber-500/20 text-amber-400"
                }`}
              >
                {adapters?.vibe_trading?.status || "DETECTING"}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 font-sans">
              28 个数据源 Fallback 链、15+ 券商连接器矩阵与日线 Paper Trading 引擎。
            </p>
            <div className="text-[10px] text-slate-500 truncate">
              路径: {adapters?.vibe_trading?.path}
            </div>
          </div>

          {/* UZI-Skill */}
          <div className="bg-background/80 border border-borderDark rounded-xl p-4 space-y-2 text-xs font-mono">
            <div className="flex justify-between items-center">
              <span className="font-bold text-white">UZI-Skill</span>
              <span
                className={`text-[10px] px-2 py-0.5 rounded font-bold ${
                  adapters?.uzi_skill?.available
                    ? "bg-emerald-500/20 text-emerald-400"
                    : "bg-amber-500/20 text-amber-400"
                }`}
              >
                {adapters?.uzi_skill?.status || "DETECTING"}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 font-sans">
              66 位投资大师评审团、22 维数据分析、242 条量化规则与行业资金轮动。
            </p>
            <div className="text-[10px] text-slate-500 truncate">
              路径: {adapters?.uzi_skill?.path}
            </div>
          </div>
        </div>
      </div>

      {/* Database & System Infrastructure Diagnostics */}
      <div className="bg-surface border border-borderDark rounded-2xl p-5 shadow-xl space-y-4">
        <div className="flex items-center space-x-2 border-b border-borderDark/60 pb-3">
          <Server className="w-5 h-5 text-accent" />
          <h2 className="font-bold text-sm text-white font-mono">系统基础设施与数据库 (Dual Mode)</h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs font-mono">
          <div className="bg-background/80 p-3.5 rounded-xl border border-borderDark/50">
            <span className="text-slate-400 block mb-1">数据库模式</span>
            <span className="text-white font-bold">{health?.database_url_masked}</span>
            <span className="text-[10px] text-emerald-400 block mt-1">SQLite 零配置自包含直跑</span>
          </div>

          <div className="bg-background/80 p-3.5 rounded-xl border border-borderDark/50">
            <span className="text-slate-400 block mb-1">缓存架构</span>
            <span className="text-white font-bold">{health?.cache_type}</span>
            <span className="text-[10px] text-slate-500 block mt-1">支持无缝挂载 Redis / Docker</span>
          </div>

          <div className="bg-background/80 p-3.5 rounded-xl border border-borderDark/50">
            <span className="text-slate-400 block mb-1">系统环境状态</span>
            <span className="text-emerald-400 font-bold">{health?.status}</span>
            <span className="text-[10px] text-slate-500 block mt-1">FastAPI + Next.js 15 全闭环</span>
          </div>
        </div>
      </div>
    </div>
  );
}
