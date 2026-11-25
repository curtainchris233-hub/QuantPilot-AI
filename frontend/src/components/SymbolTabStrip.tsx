"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { Plus, X } from "lucide-react";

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
      .map((s) => String(s || "").trim().toUpperCase())
      .filter(Boolean)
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
 * Browser-style Multi-Symbol Workspace Tab Strip (OpenStock TabBar inspired).
 * Persists recently opened symbols (up to 10) for instant cross-symbol switching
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
  const normalizedActive = activeSymbol.trim().toUpperCase();
  const [tabs, setTabs] = useState<string[]>([]);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");

  useEffect(() => {
    if (!normalizedActive) return;
    setTabs((prev) => {
      const base = prev.length > 0 ? prev : loadStoredTabs();
      const next = base.includes(normalizedActive)
        ? base
        : [...base, normalizedActive].slice(-MAX_TABS);
      saveStoredTabs(next);
      return next;
    });
  }, [normalizedActive]);

  const navigateTo = useCallback(
    (sym: string) => {
      const clean = sym.trim().toUpperCase();
      if (!clean) return;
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
    const clean = draft.trim().toUpperCase();
    if (!clean) {
      setAdding(false);
      return;
    }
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
        "flex items-center gap-1 overflow-x-auto rounded-[14px] border border-white/85 bg-white/65 px-2 py-1.5 backdrop-blur-md shadow-[0_2px_10px_rgba(50,96,150,0.05)]",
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
                ? "border-accent/35 bg-gradient-to-r from-[#45B9F5]/18 to-[#2474E9]/16 font-semibold text-accentStrong shadow-[0_1px_4px_rgba(36,116,233,0.12)]"
                : "border-transparent bg-white/60 text-inkSoft hover:border-lineStrong hover:bg-white hover:text-ink",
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
                className="pressable inline-flex h-4 w-4 items-center justify-center rounded-full text-muted opacity-65 hover:bg-panelAlt hover:text-ink group-hover:opacity-100"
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
            className="num h-6 w-28 rounded-pill border border-accent/50 bg-white px-2.5 text-micro text-ink placeholder:text-mutedSoft focus:outline-none"
          />
        </form>
      ) : (
        <button
          type="button"
          onClick={() => setAdding(true)}
          title="新开一个标的标签"
          className="pressable inline-flex h-6 shrink-0 items-center gap-1 rounded-pill border border-dashed border-lineStrong px-2 text-[11px] font-medium text-muted hover:border-accent/50 hover:bg-white hover:text-accentStrong"
        >
          <Plus className="h-3 w-3" aria-hidden />
          <span className="hidden sm:inline">新标签</span>
        </button>
      )}
    </div>
  );
}
