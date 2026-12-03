"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { Rocket, Sparkles } from "lucide-react";
import { LoadingBlock, PageHead } from "@/components/ui";
import { getLastSymbol, isValidNavigableSymbol, rememberSymbolGlobal } from "@/lib/format";
import { ResearchHubSwitch } from "@/components/ResearchHubSwitch";
import { QuantAnalysisWorkbenchPanel } from "@/components/QuantAnalysisWorkbenchPanel";
import type { ResearchHubTab } from "@/features/predictions/predictionHelpers";

const AiResearchBriefView = dynamic(
  () => import("@/features/research/AiResearchBriefView").then((m) => m.AiResearchBriefView),
  { ssr: false, loading: () => <LoadingBlock label="正在加载 AI 证据链研报…" rows={5} /> },
);

const Ml5YearWorkbenchPanel = dynamic(
  () => import("@/features/predictions/Ml5YearWorkbenchPanel").then((m) => m.Ml5YearWorkbenchPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载 5 年历史概率与 15 日情景工作台…" rows={5} /> },
);

type WorkbenchTab = ResearchHubTab;

function resolveInitialTab(tab: string, view: string): WorkbenchTab {
  if (view === "report" || tab === "report" || tab === "research") return "research";
  if (tab === "ml_5y") return "ml_5y";
  return "quant";
}

function PredictionsWorkbenchInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const querySym = searchParams.get("symbol")?.trim() || "";
  const queryTab = searchParams.get("tab")?.trim() || "";
  const queryView = searchParams.get("view")?.trim() || "";

  const [activeTab, setActiveTab] = useState<WorkbenchTab>(() =>
    resolveInitialTab(queryTab, queryView),
  );

  const [selectedSymbol, setSelectedSymbol] = useState<string>(() => {
    if (querySym) {
      const check = isValidNavigableSymbol(querySym);
      if (check.valid) return check.normalized;
    }
    return getLastSymbol("NVDA");
  });

  const syncUrlParams = useCallback(
    (next: { symbol?: string; tab?: WorkbenchTab }) => {
      const params = new URLSearchParams(searchParams.toString());
      let changed = false;
      if (next.symbol) {
        const curSym = params.get("symbol")?.trim().toUpperCase() || "";
        if (curSym !== next.symbol.toUpperCase()) {
          params.set("symbol", next.symbol);
          changed = true;
        }
      }
      if (next.tab) {
        if (next.tab === "research") {
          if (params.get("view") !== "report") {
            params.set("view", "report");
            changed = true;
          }
          if (params.has("tab")) {
            params.delete("tab");
            changed = true;
          }
        } else if (next.tab === "ml_5y") {
          if (params.get("tab") !== "ml_5y") {
            params.set("tab", "ml_5y");
            changed = true;
          }
          if (params.has("view")) {
            params.delete("view");
            changed = true;
          }
        } else {
          if (params.has("view")) {
            params.delete("view");
            changed = true;
          }
          if (params.get("tab") && params.get("tab") !== "quant") {
            params.delete("tab");
            changed = true;
          }
        }
      }
      if (!changed) return;
      const qs = params.toString();
      router.replace(qs ? `/predictions?${qs}` : "/predictions", { scroll: false });
    },
    [router, searchParams],
  );

  const handleTabChange = useCallback(
    (nextTab: WorkbenchTab) => {
      setActiveTab(nextTab);
      syncUrlParams({ tab: nextTab });
    },
    [syncUrlParams],
  );

  useEffect(() => {
    const target = resolveInitialTab(queryTab, queryView);
    if (target !== activeTab) {
      setActiveTab(target);
    }
  }, [queryTab, queryView, activeTab]);

  useEffect(() => {
    if (!querySym) return;
    const check = isValidNavigableSymbol(querySym);
    if (!check.valid) return;
    if (check.normalized !== selectedSymbol) {
      setSelectedSymbol(check.normalized);
    }
  }, [querySym, selectedSymbol]);

  const handleSelectSymbol = useCallback(
    (sym: string) => {
      const check = isValidNavigableSymbol(sym);
      if (!check.valid) return;
      setSelectedSymbol(check.normalized);
      rememberSymbolGlobal(check.normalized);
      syncUrlParams({ symbol: check.normalized });
    },
    [syncUrlParams],
  );

  if (activeTab === "research") {
    return (
      <AiResearchBriefView
        onSelectHubTab={handleTabChange}
        onSymbolChange={handleSelectSymbol}
      />
    );
  }

  if (activeTab === "ml_5y") {
    return (
      <Ml5YearWorkbenchPanel
        selectedSymbol={selectedSymbol}
        onSelectSymbol={handleSelectSymbol}
        onSelectHubTab={handleTabChange}
      />
    );
  }

  return (
    <div className="space-y-3.5">
      <PageHead
        stage="深度分析 · 投研分析"
        title="五维量化体检"
        subtitle="五维量化体检、K 线形态与近 2 年次日开盘价信号胜率验证，支持一键生成策略投入模拟交易（影子盘）。"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/trading"
              className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-panelSolid px-3 text-micro font-medium text-inkSoft transition-colors hover:border-accent/50 hover:text-ink"
            >
              <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
              前往自动影子盘
            </Link>
            <Link
              href="/strategy?tab=copilot"
              className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-accent/40 bg-accentSoft px-3 text-micro font-semibold text-accentStrong transition-colors hover:bg-accentSoft/80"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden />
              用大白话写策略
            </Link>
          </div>
        }
      />

      <div data-testid="predictions-mode-tabs">
        <ResearchHubSwitch
          active="quant"
          symbol={selectedSymbol}
          onSelectLocalTab={handleTabChange}
        />
      </div>

      <QuantAnalysisWorkbenchPanel
        selectedSymbol={selectedSymbol}
        onSelectSymbol={handleSelectSymbol}
      />
    </div>
  );
}

export default function PredictionsPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <PageHead
            stage="深度分析 · 投研分析"
            title="五维量化体检"
            subtitle="五维量化体检、AI 证据链研报与 5 年历史概率情景参考，支持一键投入模拟交易（影子盘）。"
          />
          <LoadingBlock label="正在加载投研分析工作台…" rows={5} />
        </div>
      }
    >
      <PredictionsWorkbenchInner />
    </Suspense>
  );
}
