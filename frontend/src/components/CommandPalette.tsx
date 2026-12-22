import React, { useEffect, useMemo, useRef, useState } from "react";
import { formatModShortcut } from "@/lib/keyboardRegistry";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { searchLocal, type V2SearchResponse } from "@/lib/apiV2";
import { useReplayBarrier } from "@/lib/ReplayBarrierContext";
import { useRouter } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";

interface PaletteItem {
  readonly key: string;
  readonly title: string;
  readonly sub: string;
  readonly badge?: string;
  readonly run: () => void;
}

interface PaletteGroup {
  readonly group: string;
  readonly items: readonly PaletteItem[];
}

export interface CommandPaletteProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

function fmtSignedPct(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}%`;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({ open, onClose }) => {
  const { navigate, openSymbol, openWorkspace } = useRouter();
  const replay = useReplayBarrier();
  const {
    theme,
    toggleTheme,
    marketColors,
    setMarketColors,
    offlineMode,
    toggleOfflineMode,
    setTaskSheetOpen,
    setShortcutsOpen,
    activeSymbol,
    showToast,
  } = useWorkbench();

  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIdx(0);
      // Instant focus with zero open animation delay (100+/day rule)
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  const { data: searchResult, isFetching } = useQuery({
    queryKey: ["v2-search", query.trim()],
    queryFn: ({ signal }) => searchLocal(query.trim(), 10, signal),
    enabled: open,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    retry: false,
  });

  const payload: V2SearchResponse | undefined = searchResult?.data;

  const groups = useMemo<PaletteGroup[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteGroup[] = [];

    // 1. Symbols from local Parquet / catalog search
    if (payload?.symbols?.length) {
      list.push({
        group: "证券标的",
        items: payload.symbols.map((s) => {
          const pct = fmtSignedPct(s.change_pct);
          const priceStr =
            typeof s.price === "number" && Number.isFinite(s.price) ? s.price.toFixed(2) : null;
          const subParts = [s.market, s.sector, priceStr, pct].filter(Boolean);
          return {
            key: `sym:${s.symbol}`,
            title: `${s.symbol} · ${s.name_zh || s.name}`,
            sub: subParts.join(" · ") || "打开证券研究",
            badge: s.in_local_store ? "本地" : undefined,
            run: () => openSymbol(s.symbol),
          };
        }),
      });
    }

    // 2. Frontier Themes (9 canonical themes — discovery only)
    if (payload?.themes?.length) {
      list.push({
        group: "前沿主题（发现筛选）",
        items: payload.themes.map((t) => ({
          key: `theme:${t.slug}`,
          title: t.name_zh,
          sub: `${t.symbols.slice(0, 4).join(" / ")} · 仅作探索发现`,
          run: () => navigate(`/market?theme=${encodeURIComponent(t.slug)}`),
        })),
      });
    }

    // 3. Strategy Families
    if (payload?.strategies?.length) {
      list.push({
        group: "策略家族",
        items: payload.strategies.map((st) => ({
          key: `strat:${st.family_id}`,
          title: `${st.code} · ${st.name_zh}`,
          sub: `${st.representative_model} · ${st.holding_horizon}`,
          run: () => navigate(st.route || "/strategy"),
        })),
      });
    }

    // 4. Hypotheses
    if (payload?.hypotheses?.length) {
      list.push({
        group: "研究假设与观察",
        items: payload.hypotheses.map((h) => ({
          key: `hyp:${h.hypothesis_id}`,
          title: h.symbol ? `${h.symbol} · ${h.title}` : h.title,
          sub: `${h.status} · ${h.created_at_utc?.slice(0, 10) || "本地台账"}`,
          run: () => navigate(h.route || "/opportunities"),
        })),
      });
    }

    // 5. Workspaces & Quick Commands (always instant even if backend is booting)
    const builtinCommands: PaletteItem[] = [
      {
        key: "ws:today",
        title: "今日简报",
        sub: `${formatModShortcut("1")} · 宏观晴雨表与关注流`,
        run: () => openWorkspace("today"),
      },
      {
        key: "ws:research",
        title: `证券研究 (${activeSymbol})`,
        sub: `${formatModShortcut("2")} · K 线主舞台与多周期分析`,
        run: () => openSymbol(activeSymbol),
      },
      {
        key: "ws:strategy",
        title: "策略库",
        sub: `${formatModShortcut("3")} · 五维对比与因果回测工坊`,
        run: () => openWorkspace("strategy"),
      },
      {
        key: "ws:market",
        title: "市场发现",
        sub: `${formatModShortcut("4")} · 板块热力与 9 大前沿主题`,
        run: () => openWorkspace("market"),
      },
      {
        key: "ws:portfolio",
        title: "机会与复盘",
        sub: `${formatModShortcut("5")} · 四账本隔离、配置优化与复盘日志`,
        run: () => openWorkspace("portfolio", { portfolioTab: "opportunities" }),
      },
      {
        key: "ws:settings",
        title: "设置与数据源",
        sub: `${formatModShortcut("6")} · 本地存储、隐私护栏与数据源契约`,
        run: () => openWorkspace("settings"),
      },
      {
        key: "act:split",
        title: replay.splitMode ? "退出双图 1d+4h 视图" : "开启双图 1d+4h 视图",
        sub: "证券研究",
        run: () => {
          replay.setSplitMode(!replay.splitMode);
          openSymbol(activeSymbol);
        },
      },
      {
        key: "act:replay",
        title: replay.replayActive ? "退出防前视历史回放模式 (R)" : "开启防前视历史回放模式 (R)",
        sub: "证券研究 · 因果屏障",
        run: () => {
          openSymbol(activeSymbol);
          replay.toggleReplay();
        },
      },
      {
        key: "act:tasks",
        title: "打开本地任务与数据中心",
        sub: "右侧滑入抽屉",
        run: () => setTaskSheetOpen(true),
      },
      {
        key: "act:theme",
        title: theme === "light" ? "切换至深色主题" : "切换至浅色主题",
        sub: "外观设置",
        run: () => toggleTheme(),
      },
      {
        key: "act:offline",
        title: offlineMode ? "恢复本机离线就绪状态" : "开启离线研究模式",
        sub: "本地优先",
        run: () => toggleOfflineMode(),
      },
      {
        key: "act:colors",
        title: marketColors === "us" ? "切换为 A股红涨绿跌" : "切换为美股绿涨红跌",
        sub: "行情配色",
        run: () => {
          const next = marketColors === "us" ? "cn" : "us";
          setMarketColors(next);
          showToast(next === "cn" ? "已切换为 A股红涨绿跌" : "已切换为美股绿涨红跌");
        },
      },
      {
        key: "act:shortcuts",
        title: "查看键盘快捷键速查",
        sub: "快捷键 (?)",
        run: () => setShortcutsOpen(true),
      },
    ];

    const filteredCmds = q
      ? builtinCommands.filter(
          (c) => c.title.toLowerCase().includes(q) || c.sub.toLowerCase().includes(q),
        )
      : builtinCommands;

    if (filteredCmds.length) {
      list.push({ group: "工作区与快捷命令", items: filteredCmds });
    }

    // If user typed a raw ticker-like string not returned yet, allow instant direct jump
    if (q && /^[a-z0-9._-]{1,12}$/i.test(q)) {
      const upper = q.toUpperCase();
      const alreadyHas = payload?.symbols?.some((s) => s.symbol.toUpperCase() === upper);
      if (!alreadyHas) {
        list.unshift({
          group: "直达标的",
          items: [
            {
              key: `direct:${upper}`,
              title: `打开 ${upper} 证券研究`,
              sub: "读取本地 Parquet 行情与 Wilder 指标",
              run: () => openSymbol(upper),
            },
          ],
        });
      }
    }

    return list;
  }, [
    query,
    payload,
    activeSymbol,
    replay,
    theme,
    offlineMode,
    marketColors,
    openSymbol,
    openWorkspace,
    navigate,
    setTaskSheetOpen,
    toggleTheme,
    toggleOfflineMode,
    setMarketColors,
    setShortcutsOpen,
    showToast,
  ]);

  const flatItems = useMemo(() => groups.flatMap((g) => g.items), [groups]);

  useEffect(() => {
    setActiveIdx((idx) => (flatItems.length === 0 ? 0 : Math.min(idx, flatItems.length - 1)));
  }, [flatItems.length]);

  if (!open) return null;

  const executeItem = (item: PaletteItem | undefined) => {
    if (!item) return;
    onClose();
    item.run();
  };

  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIdx((prev) => Math.min(flatItems.length - 1, prev + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIdx((prev) => Math.max(0, prev - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      executeItem(flatItems[activeIdx]);
    }
  };

  let cursor = 0;

  return (
    <div
      className="cmd-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="Spotlight 搜索与命令面板"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="cmd-palette">
        <div className="cmd-input-row">
          <Search size={16} strokeWidth={1.6} aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            className="cmd-input"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIdx(0);
            }}
            onKeyDown={handleInputKeyDown}
            placeholder="输入标的（如 NVDA、0700.HK）、前沿主题、策略或命令…"
            autoComplete="off"
            spellCheck={false}
          />
          <kbd className="kbd-hint">ESC</kbd>
        </div>

        <div className="cmd-results" role="listbox" aria-label="搜索结果">
          {groups.length === 0 ? (
            <div style={{ padding: 24, textAlign: "center" }} className="txt-muted">
              {isFetching ? "正在检索本地目录…" : "未找到匹配的标的、主题或命令"}
            </div>
          ) : (
            groups.map((grp) => (
              <div key={grp.group}>
                <div className="cmd-group-label">{grp.group}</div>
                {grp.items.map((item) => {
                  const idx = cursor++;
                  const isActive = idx === activeIdx;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      className={`cmd-item ${isActive ? "is-active" : ""}`}
                      onMouseEnter={() => setActiveIdx(idx)}
                      onClick={() => executeItem(item)}
                    >
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {item.title}
                        </span>
                        {item.badge ? (
                          <span
                            className="delta-pill delta-accent"
                            style={{
                              fontSize: 10,
                              padding: "0 5px",
                              background: isActive ? "rgba(255,255,255,0.22)" : undefined,
                              color: isActive ? "#FFFFFF" : undefined,
                            }}
                          >
                            {item.badge}
                          </span>
                        ) : null}
                      </span>
                      <span className="cmd-item-sub">{item.sub}</span>
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <div className="cmd-footer">
          <span>
            <kbd>↑</kbd>
            <kbd>↓</kbd> 选择
          </span>
          <span>
            <kbd>↵</kbd> 执行
          </span>
          <span>
            <kbd>ESC</kbd> 关闭
          </span>
          {payload ? (
            <span style={{ marginLeft: "auto" }} className="tabular">
              {searchResult?.fromCache
                ? "离线缓存命中"
                : `本机索引 ${payload.elapsed_ms.toFixed(1)} ms`}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
};
