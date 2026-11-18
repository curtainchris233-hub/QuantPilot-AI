"use client";

import React from "react";

interface ScoreGaugeProps {
  title: string;
  score: number;
  type: "investment" | "timing" | "risk";
  subtext?: string;
}

export default function ScoreGauge({ title, score, type, subtext }: ScoreGaugeProps) {
  // Determine color scheme based on dimension
  let color = "text-emerald-400";
  let strokeColor = "#10b981";
  let bgStroke = "#064e3b";

  if (type === "timing") {
    color = "text-cyan-400";
    strokeColor = "#06b6d4";
    bgStroke = "#0e3a47";
  } else if (type === "risk") {
    // For risk, high is bad
    if (score >= 70) {
      color = "text-rose-500";
      strokeColor = "#f43f5e";
      bgStroke = "#4c0519";
    } else if (score >= 45) {
      color = "text-amber-400";
      strokeColor = "#f59e0b";
      bgStroke = "#451a03";
    } else {
      color = "text-emerald-400";
      strokeColor = "#10b981";
      bgStroke = "#064e3b";
    }
  }

  const radius = 38;
  const circumference = 2 * Math.PI * radius;
  const progress = Math.min(100, Math.max(0, score));
  const strokeDashoffset = circumference - (progress / 100) * circumference;

  return (
    <div className="bg-surface/80 border border-borderDark/80 rounded-xl p-4 flex flex-col items-center justify-center text-center shadow-lg relative overflow-hidden">
      <div className="text-xs font-medium text-slate-300 mb-2 uppercase tracking-wider">
        {title}
      </div>

      <div className="relative w-24 h-24 flex items-center justify-center my-1">
        <svg className="w-full h-full -rotate-90 transform" viewBox="0 0 100 100">
          <circle
            cx="50"
            cy="50"
            r={radius}
            stroke={bgStroke}
            strokeWidth="8"
            fill="transparent"
          />
          <circle
            cx="50"
            cy="50"
            r={radius}
            stroke={strokeColor}
            strokeWidth="8"
            strokeDasharray={circumference}
            strokeDashoffset={strokeDashoffset}
            strokeLinecap="round"
            fill="transparent"
            className="transition-all duration-1000 ease-out"
          />
        </svg>

        <div className="absolute flex flex-col items-center justify-center">
          <span className={`text-2xl font-mono font-bold ${color}`}>
            {score.toFixed(0)}
          </span>
          <span className="text-[10px] text-slate-400 font-mono">/ 100</span>
        </div>
      </div>

      {subtext && (
        <span className="text-[11px] text-slate-400 mt-2 font-mono">{subtext}</span>
      )}
    </div>
  );
}
