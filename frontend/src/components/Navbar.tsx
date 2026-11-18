"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart2,
  TrendingUp,
  Sliders,
  ShieldAlert,
  Settings as SettingsIcon,
  Radio,
  Cpu
} from "lucide-react";
import { fetchMarketOverview } from "@/lib/api";

export default function Navbar() {
  const pathname = usePathname();
  const [overview, setOverview] = useState<any>(null);

  useEffect(() => {
    fetchMarketOverview()
      .then((data) => setOverview(data))
      .catch(() => {});
    const interval = setInterval(() => {
      fetchMarketOverview()
        .then((data) => setOverview(data))
        .catch(() => {});
    }, 60000);
    return () => clearInterval(interval);
  }, []);

  const indices = overview?.indices || {};
  const spy = indices["SPY"];
  const qqq = indices["QQQ"];
  const dia = indices["DIA"];
  const vix = indices["^VIX"];

  const navItems = [
    { name: "总览看板", href: "/", icon: Activity },
    { name: "个股深挖", href: "/stock/NVDA", icon: BarChart2 },
    { name: "选股雷达", href: "/screener", icon: TrendingUp },
    { name: "策略回测", href: "/strategy", icon: Sliders },
    { name: "信号中心", href: "/signals", icon: ShieldAlert },
    { name: "系统配置", href: "/settings", icon: SettingsIcon },
  ];

  return (
    <header className="border-b border-borderDark bg-surface/95 backdrop-blur sticky top-0 z-50">
      {/* Top Ticker Ribbon */}
      <div className="bg-background/90 px-4 py-1.5 border-b border-borderDark/60 flex items-center justify-between text-xs font-mono">
        <div className="flex items-center space-x-6 overflow-x-auto">
          <div className="flex items-center space-x-1 text-slate-400">
            <Radio className="w-3.5 h-3.5 text-bullish animate-pulse" />
            <span className="font-semibold text-slate-300">MARKET PULSE:</span>
          </div>

          {spy && (
            <div className="flex items-center space-x-1.5">
              <span className="text-slate-400">SPY</span>
              <span className="font-bold text-white">${spy.price?.toFixed(2)}</span>
              <span className={spy.change_percent >= 0 ? "text-bullish" : "text-bearish"}>
                {spy.change_percent >= 0 ? "+" : ""}{spy.change_percent?.toFixed(2)}%
              </span>
            </div>
          )}

          {qqq && (
            <div className="flex items-center space-x-1.5">
              <span className="text-slate-400">QQQ</span>
              <span className="font-bold text-white">${qqq.price?.toFixed(2)}</span>
              <span className={qqq.change_percent >= 0 ? "text-bullish" : "text-bearish"}>
                {qqq.change_percent >= 0 ? "+" : ""}{qqq.change_percent?.toFixed(2)}%
              </span>
            </div>
          )}

          {dia && (
            <div className="flex items-center space-x-1.5">
              <span className="text-slate-400">DIA</span>
              <span className="font-bold text-white">${dia.price?.toFixed(2)}</span>
              <span className={dia.change_percent >= 0 ? "text-bullish" : "text-bearish"}>
                {dia.change_percent >= 0 ? "+" : ""}{dia.change_percent?.toFixed(2)}%
              </span>
            </div>
          )}

          {vix && (
            <div className="flex items-center space-x-1.5">
              <span className="text-slate-400">VIX</span>
              <span className="font-bold text-amber-400">{vix.price?.toFixed(2)}</span>
              <span className="text-slate-500">[{overview?.market_regime || "NORMAL"}]</span>
            </div>
          )}
        </div>

        <div className="hidden md:flex items-center space-x-3 text-slate-400">
          <span className="flex items-center space-x-1">
            <Cpu className="w-3.5 h-3.5 text-accent" />
            <span>Engines: VR / VT / UZI Active</span>
          </span>
          <span className="bg-bullish/20 text-bullish px-2 py-0.5 rounded text-[10px] font-bold">
            LIVE v2.1
          </span>
        </div>
      </div>

      {/* Main Navbar */}
      <div className="max-w-7xl mx-auto px-4 h-14 flex items-center justify-between">
        <div className="flex items-center space-x-8">
          <Link href="/" className="flex items-center space-x-2.5">
            <div className="w-8 h-8 rounded bg-gradient-to-tr from-accent to-emerald-500 flex items-center justify-center font-bold text-black font-mono shadow-lg shadow-accent/20">
              QP
            </div>
            <div>
              <span className="font-bold text-base tracking-wider bg-clip-text text-transparent bg-gradient-to-r from-white via-slate-100 to-slate-400">
                QuantPilot
              </span>
              <span className="text-[10px] ml-1.5 px-1.5 py-0.2 bg-accent/20 text-accent font-mono rounded">
                AI 2.1
              </span>
            </div>
          </Link>

          <nav className="hidden lg:flex items-center space-x-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const isActive = pathname === item.href || (item.href !== "/" && pathname?.startsWith(item.href.split("/")[1] ? `/${item.href.split("/")[1]}` : "none"));
              return (
                <Link
                  key={item.name}
                  href={item.href}
                  className={`flex items-center space-x-2 px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
                    isActive
                      ? "bg-accent/15 text-accent border border-accent/30 font-semibold"
                      : "text-slate-300 hover:text-white hover:bg-surfaceLight"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  <span>{item.name}</span>
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center space-x-3">
          <div className="text-right hidden sm:block">
            <div className="text-[11px] text-slate-400 font-mono">BJT 08:00 DAILY BRIEF</div>
            <div className="text-xs font-semibold text-emerald-400">CLOSED-LOOP READY</div>
          </div>
        </div>
      </div>
    </header>
  );
}
