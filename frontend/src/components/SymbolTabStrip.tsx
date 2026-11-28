"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { Plus, X } from "lucide-react";
import { isValidNavigableSymbol } from "@/lib/format";
import { useToast } from "@/components/motion";

const STORAGE_KEY = "qp_symbol_tabs_v1";
const MAX_TABS = 10;

function loadStoredTabs(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .map((s) => String(s || "").trim())
      .filter((s) => isValidNavigableSymbol(s).valid)
      .map((s) => isValidNavigableSymbol(s).normalized)
      .slice(0, MAX_TABS);
  } catch {
    return [];
  }
}

function saveStoredTabs(tabs: string[]) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(tabs.slice(0, MAX_TABS)));
  } catch {
    /* ignore storage quota */
  }
}

/**
 * Browser-style Multi-Symbol Workspace Tab Strip.
 * Persists recently opened valid symbols (up to 10) for instant cross-symbol switching
 * across `/stock/[symbol]` and `/trend`.
 */
export function SymbolTabStrip({
  activeSymbol,
  mode = "stock",
  onSelectSymbol,
  className,
}: {
  activeSymbol: string;
  mode?: "stock" | "trend";
  onSelectSymbol?: (sym: string) => void;
  className?: string;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const checkActive = isValidNavigableSymbol(activeSymbol);
  const normalizedActive = checkActive.valid ? checkActive.normalized : activeSymbol.trim().toUpperCase();
  const [tabs, setTabs] = useState<string[]>([]);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");

  useEffect(() => {
    if (!checkActive.valid) {
      setTabs((prev) => (prev.length > 0 ? prev : loadStoredTabs()));
      return;
    }
    setTabs((prev) => {
      const base = prev.length > 0 ? prev : loadStoredTabs();
      const next = base.includes(checkActive.normalized)
        ? base
        : [...base, checkActive.normalized].slice(-MAX_TABS);
      saveStoredTabs(next);
      return next;
    });
  }, [checkActive.valid, checkActive.normalized]);

  const navigateTo = useCallback(
    (sym: string) => {
      const check = isValidNavigableSymbol(sym);
      if (!check.valid) return;
      const clean = check.normalized;
      if (onSelectSymbol) {
        onSelectSymbol(clean);
      } else if (mode === "trend") {
        router.push(`/trend?symbol=${encodeURIComponent(clean)}`);
      } else {
        router.push(`/stock/${encodeURIComponent(clean)}`);
      }
    },
    [mode, onSelectSymbol, router],
  );

  const closeTab = (sym: string, e: React.MouseEvent) => {
    e.stopPropagation();
    const next = tabs.filter((t) => t !== sym);
    saveStoredTabs(next);
    setTabs(next);
    if (sym === normalizedActive && next.length > 0) {
      navigateTo(next[next.length - 1]);
    }
  };

  const submitDraft = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed) {
      setAdding(false);
      return;
    }
    const check = isValidNavigableSymbol(trimmed);
    if (!check.valid) {
      toast({
        tone: "warn",
        title: "未识别标的代码",
        description: check.reason,
        durationMs: 3000,
      });
      return;
    }
    const clean = check.normalized;
    const next = tabs.includes(clean) ? tabs : [...tabs, clean].slice(-MAX_TABS);
    saveStoredTabs(next);
    setTabs(next);
    setDraft("");
    setAdding(false);
    navigateTo(clean);
  };

  if (tabs.length === 0 && !normalizedActive) return null;

  return (
    <div
      aria-label="多标的快速切换标签栏"
      className={clsx(
        "glass-subcard flex items-center gap-1 overflow-x-auto rounded-[14px] px-2 py-1.5",
        className,
      )}
    >
      <span className="shrink-0 px-1.5 text-[10.5px] font-medium text-muted">工作标签</span>
      {tabs.map((sym) => {
        const active = sym === normalizedActive;
        return (
          <div
            key={sym}
            className={clsx(
              "group inline-flex shrink-0 items-center gap-1 rounded-pill border pl-2.5 pr-1 py-1 text-micro transition-colors duration-fast",
              active
                ? "border-accent/40 bg-accentSoft/90 font-semibold text-accentStrong shadow-[0_1px_4px_rgba(36,116,233,0.12)]"
                : "border-line bg-panelAlt/85 text-inkSoft hover:border-lineStrong hover:bg-panelSolid hover:text-ink",
            )}
          >
            <button
              type="button"
              onClick={() => navigateTo(sym)}
              className="num pressable leading-none focus-visible:outline-none"
            >
              {sym}
            </button>
            {tabs.length > 1 ? (
              <button
                type="button"
                aria-label={`关闭 ${sym} 标签`}
                onClick={(e) => closeTab(sym, e)}
                className="pressable inline-flex h-4 w-4 items-center justify-center rounded-full text-muted opacity-75 hover:bg-panelAlt hover:text-ink group-hover:opacity-100"
              >
                <X className="h-2.5 w-2.5" aria-hidden />
              </button>
            ) : (
              <span className="w-1" aria-hidden />
            )}
          </div>
        );
      })}

      {adding ? (
        <form onSubmit={submitDraft} className="inline-flex shrink-0 items-center gap-1">
          <input
            autoFocus
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => {
              if (!draft.trim()) setAdding(false);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setDraft("");
                setAdding(false);
              }
            }}
            placeholder="输入代码如 TSLA"
            className="num h-6 w-28 rounded-pill border border-accent/50 bg-panelSolid px-2.5 text-micro text-ink placeholder:text-mutedSoft focus:outline-none"
          />
        </form>
      ) : (
        <button
          type="button"
          onClick={() => setAdding(true)}
          title="新开一个标的标签"
          className="pressable inline-flex h-6 shrink-0 items-center gap-1 rounded-pill border border-dashed border-lineStrong px-2 text-[11px] font-medium text-muted hover:border-accent/50 hover:bg-panelSolid hover:text-accentStrong"
        >
          <Plus className="h-3 w-3" aria-hidden />
          <span className="hidden sm:inline">新标签</span>
        </button>
      )}
    </div>
  );
}
