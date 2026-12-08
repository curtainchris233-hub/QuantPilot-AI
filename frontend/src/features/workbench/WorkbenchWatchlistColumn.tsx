"use client";

import Link from "next/link";
import clsx from "clsx";
import { Download, Plus, RefreshCw, Search, Trash2, X } from "lucide-react";
import { AnimatedNumber, InfoTip, MotionBar, MotionPanel, PriceFlash } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  ScoreGauge,
  SegmentedTabs,
  fmtMoney,
} from "@/components/ui";
import { inferCurrencyFromSymbol, rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import type { WorkbenchState } from "./useWorkbenchState";
import { scoreBadgeTone, signalLevelMeta, usablePrice } from "./workbenchHelpers";

export function WorkbenchWatchlistColumn({ wb }: { wb: WorkbenchState }) {
  const {
    viewerReady,
    canAccessPrivate,
    isVisitor,
    pulse,
    signals,
    oppTab,
    setOppTab,
    newWatchSym,
    setNewWatchSym,
    watchBusy,
    watchErr,
    setWatchErr,
    watchGroups,
    activeGroupId,
    setActiveGroupId,
    showAllGroups,
    setShowAllGroups,
    watchSearch,
    setWatchSearch,
    setWatchVisibleCount,
    loadingGroupQuotes,
    importingCatalog,
    creatingGroup,
    setCreatingGroup,
    newGroupName,
    setNewGroupName,
    setGroupToDelete,
    localWatchSymbols,
    visitorWatchTab,
    setVisitorWatchTab,
    watchInputRef,
    rawWatchItems,
    totalWatchCount,
    watchlistHydrating,
    watchlistHydrateError,
    retryWatchlistHydration,
    localWatchSet,
    allWatchItems,
    activeCustomGroup,
    watchItems,
    filteredWatchItems,
    visibleWatchItems,
    displayedWatchGroups,
    l2Items,
    allEvaluatedSignals,
    aggregateScores,
    filteredOpps,
    loadSignals,
    loadDeferredQuotes,
    handleImportCatalog,
    handleAddWatch,
    handleRemoveWatch,
    handleCreateGroup,
  } = wb;

  return (
    <div className="flex flex-col gap-3.5 xl:col-span-4">
      {/* AI Investment Score */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5">
              <span>AI 投资评分</span>
              <span className="text-micro font-normal text-muted">
                {isVisitor ? "(跨市场三维体系)" : "(观察池总评)"}
              </span>
            </span>
          }
          aside={
            <Link href="/screener" className="text-micro font-medium text-accentStrong hover:underline">
              选股雷达 →
            </Link>
          }
        />
        {!viewerReady ? (
          <LoadingBlock label="正在初始化三维评分模块…" rows={2} />
        ) : isVisitor ? (
          <div className="space-y-2.5 px-4 pb-3.5 text-micro">
            <p className="leading-relaxed text-inkSoft">
              三维实测模型独立评估<strong>投资价值</strong>（毛利/ROE/增速/估值）、<strong>交易时机</strong>
              （均线/动能/结构）与<strong>风险折算</strong>（波动/回撤/财报窗口），加密现货自动豁免公司财报指标。
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="primary" href="/screener">
                浏览全市场实时评分榜
              </Button>
              <Button size="sm" variant="secondary" href="/predictions?view=report&symbol=NVDA">
                查看 NVDA 评分拆解
              </Button>
            </div>
          </div>
        ) : signals.state === "loading" ? (
          <LoadingBlock label="正在计算三维实测评分…" rows={2} />
        ) : signals.state === "error" ? (
          <ErrorBlock title="评分暂不可用" message={signals.error} onRetry={() => void loadSignals()} />
        ) : (
          <div className="px-4 pb-3.5">
            <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center">
              <ScoreGauge score={aggregateScores?.composite ?? null} label="三维综合分" size={112} />
              <div className="w-full min-w-0 flex-1 space-y-2">
                {[
                  {
                    label: "投资价值",
                    tip: "基于真实毛利率、ROE、营收增速、现金流与估值计算，越高越优。",
                    value: aggregateScores?.investment ?? null,
                    gradient: "bg-gradient-to-r from-[#35C9C1] to-[#2486EC]",
                  },
                  {
                    label: "技术时机",
                    tip: "基于趋势均线排列、RSI/MACD 动能与突破结构计算，越高越佳。",
                    value: aggregateScores?.timing ?? null,
                    gradient: "bg-gradient-to-r from-[#45B9F5] to-[#2474E9]",
                  },
                  {
                    label: "风控安全分",
                    tip: "由 100 减去风险指数换算（越高越稳健），与右侧「风险指数（越高越险）」互为镜像。",
                    value: aggregateScores?.riskControl ?? null,
                    gradient: "bg-gradient-to-r from-[#26C9BF] to-[#13834F]",
                  },
                ].map((dim) => (
                  <div key={dim.label} className="flex items-center gap-2">
                    <span className="inline-flex w-[74px] shrink-0 items-center gap-0.5 text-micro font-medium text-inkSoft">
                      <span className="truncate">{dim.label}</span>
                      <InfoTip text={dim.tip} />
                    </span>
                    <div className="flex-1">
                      <MotionBar percent={dim.value} barClassName={dim.gradient} />
                    </div>
                    <span className="w-7 shrink-0 text-right text-micro font-semibold text-ink">
                      <AnimatedNumber
                        value={dim.value}
                        format={(n) => String(Math.round(n))}
                        duration={440}
                      />
                    </span>
                  </div>
                ))}
                <div className="pt-0.5 text-nano text-muted">
                  覆盖 {signals.data.evaluated_count}/{signals.data.total_count} 标的 · 真实财报与量价多因子实测口径
                </div>
              </div>
            </div>
          </div>
        )}
      </Card>

      {/* Compact Opportunities & Personal/Core Watchlist Table */}
      <Card variant="dense" className="flex flex-1 flex-col overflow-hidden">
        <CardHeader
          title={
            <span className="flex items-center gap-1.5">
              <span>
                {isVisitor
                  ? visitorWatchTab === "local"
                    ? "本地自选"
                    : "核心观察池"
                  : "投资机会观察"}
              </span>
              <span className="num text-micro font-normal text-muted">
                ({oppTab === "watch" || isVisitor ? filteredWatchItems.length : allEvaluatedSignals.length})
              </span>
            </span>
          }
          aside={
            isVisitor ? (
              <SegmentedTabs
                ariaLabel="切换核心观察池与本地自选"
                value={visitorWatchTab}
                onChange={setVisitorWatchTab}
                size="xs"
                items={[
                  { id: "core", label: `核心观察池 (${rawWatchItems.length})` },
                  { id: "local", label: `本地自选 (${localWatchSymbols.length})` },
                ]}
              />
            ) : (
              <SegmentedTabs
                ariaLabel="筛选机会与自选池"
                value={oppTab}
                onChange={setOppTab}
                size="xs"
                items={[
                  { id: "all", label: "全部" },
                  { id: "l2", label: `待复核 (${l2Items.length})` },
                  { id: "l3", label: "观察池" },
                  {
                    id: "watch",
                    label: totalWatchCount > 0 ? `自选 (${totalWatchCount})` : "自选池",
                  },
                ]}
              />
            )
          }
        />

        <MotionPanel panelKey={isVisitor ? `watch-${visitorWatchTab}` : oppTab} className="flex flex-col">
          {oppTab === "watch" || isVisitor ? (
            <div className="flex flex-col px-4 pb-3.5">
              {canAccessPrivate && pulse.state === "ready" && totalWatchCount < 50 ? (
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-accent/25 bg-accentSoft/45 px-2.5 py-2 text-nano">
                  <span className="text-inkSoft">
                    当前仅 <strong className="num text-ink">{totalWatchCount}</strong> 只关注标的，可一键补齐内置跨市场自选清单（708 只标的）
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    loading={importingCatalog}
                    icon={<Download className="h-3 w-3" />}
                    onClick={() => void handleImportCatalog()}
                    className="h-7 px-2 text-nano"
                  >
                    一键补齐 708 只自选
                  </Button>
                </div>
              ) : null}

              {canAccessPrivate ? (
                <div
                  className={clsx(
                    "mb-2 flex flex-wrap items-center gap-1",
                    showAllGroups && "max-h-[126px] overflow-y-auto pr-0.5",
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setActiveGroupId("all")}
                    className={clsx(
                      "pressable rounded-pill border px-2.5 py-0.5 text-nano font-medium",
                      activeGroupId === "all"
                        ? "border-accent/40 bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid/80 text-muted hover:text-ink",
                    )}
                  >
                    全部 ({totalWatchCount})
                  </button>
                  {displayedWatchGroups.map((g) => {
                    const active = activeGroupId === g.id;
                    return (
                      <span
                        key={g.id}
                        className={clsx(
                          "inline-flex max-w-full items-center gap-1 rounded-pill border py-0.5 pl-2.5 pr-1.5 text-nano font-medium",
                          active
                            ? "border-accent/40 bg-accentSoft text-accentStrong"
                            : "border-line bg-panelSolid/80 text-muted hover:text-ink",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => setActiveGroupId(g.id)}
                          className="pressable max-w-[180px] truncate leading-none"
                          title={`${g.name} (${g.count} 只)`}
                        >
                          {g.name} ({g.count})
                        </button>
                        {active ? (
                          <button
                            type="button"
                            aria-label={`删除分组 ${g.name}`}
                            title="删除此分组"
                            onClick={() => setGroupToDelete(g)}
                            className="pressable rounded-full p-0.5 text-muted hover:bg-negativeSoft hover:text-negative"
                          >
                            <Trash2 className="h-2.5 w-2.5" aria-hidden />
                          </button>
                        ) : null}
                      </span>
                    );
                  })}
                  {watchGroups.length > 5 ? (
                    <button
                      type="button"
                      onClick={() => setShowAllGroups((v) => !v)}
                      className="pressable rounded-pill border border-lineStrong bg-panelAlt/85 px-2 py-0.5 text-nano font-medium text-accentStrong hover:border-accent/40"
                    >
                      {showAllGroups ? "收起分组" : `展开全部 ${watchGroups.length} 个分组`}
                    </button>
                  ) : null}
                  {creatingGroup ? (
                    <form onSubmit={handleCreateGroup} className="inline-flex items-center gap-1">
                      <input
                        autoFocus
                        aria-label="新建自选分组名称"
                        value={newGroupName}
                        onChange={(e) => setNewGroupName(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Escape") {
                            setCreatingGroup(false);
                            setNewGroupName("");
                          }
                        }}
                        placeholder="分组名如 半导体"
                        className="h-6 w-24 rounded-pill border border-accent/50 bg-panelSolid px-2 text-nano text-ink focus:outline-none"
                      />
                      <button
                        type="submit"
                        disabled={watchBusy}
                        className="pressable rounded-pill bg-accent px-2 py-0.5 text-nano font-medium text-onAccent"
                      >
                        保存
                      </button>
                    </form>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setCreatingGroup(true)}
                      className="pressable inline-flex items-center gap-0.5 rounded-pill border border-dashed border-lineStrong px-2 py-0.5 text-nano text-muted hover:border-accent/40 hover:text-accentStrong"
                    >
                      <Plus className="h-2.5 w-2.5" aria-hidden />
                      新分组
                    </button>
                  )}
                </div>
              ) : null}

              <form onSubmit={handleAddWatch} className="mb-2 flex items-center gap-1.5">
                <input
                  ref={watchInputRef}
                  aria-label="添加关注标的"
                  value={newWatchSym}
                  onChange={(e) => {
                    setNewWatchSym(e.target.value);
                    if (watchErr) setWatchErr(null);
                  }}
                  placeholder={
                    !canAccessPrivate
                      ? "添加自选代码（如 TSLA / 0700.HK / 600519.SH · 存于本地）"
                      : activeCustomGroup
                        ? `连续添加至「${activeCustomGroup.name}」（如 TSLA / 腾讯）`
                        : "输入代码或名称（TSLA / 腾讯 / 600519）"
                  }
                  autoComplete="off"
                  spellCheck={false}
                  className="h-8 min-w-0 flex-1 rounded-control border border-lineStrong bg-panelSolid px-2.5 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none"
                />
                <Button
                  type="submit"
                  size="sm"
                  variant="primary"
                  loading={watchBusy}
                  icon={<Plus className="h-3.5 w-3.5" />}
                  className="h-8 shrink-0 px-2.5"
                >
                  添加
                </Button>
              </form>
              {watchErr ? <p className="animate-qp-shake mb-1.5 text-nano text-negative">{watchErr}</p> : null}

              {watchItems.length > 10 ? (
                <div className="mb-2 flex items-center gap-1.5">
                  <div className="relative min-w-0 flex-1">
                    <Search
                      className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                      aria-hidden
                    />
                    <input
                      value={watchSearch}
                      onChange={(e) => setWatchSearch(e.target.value)}
                      placeholder={`在当前 ${watchItems.length} 只标的中搜代码或公司名…`}
                      aria-label="在关注列表中筛选标的"
                      autoComplete="off"
                      spellCheck={false}
                      className="h-7 w-full rounded-control border border-line bg-panelAlt/70 pl-7 pr-6 text-nano text-ink placeholder:text-mutedSoft focus:border-accent focus:bg-panelSolid focus:outline-none"
                    />
                    {watchSearch ? (
                      <button
                        type="button"
                        onClick={() => setWatchSearch("")}
                        aria-label="清空筛选"
                        className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                      >
                        <X className="h-3 w-3" aria-hidden />
                      </button>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    disabled={loadingGroupQuotes || visibleWatchItems.length === 0}
                    onClick={() =>
                      void loadDeferredQuotes(
                        visibleWatchItems.slice(0, 30).map((it) => it.canonical_symbol),
                        true,
                      )
                    }
                    title="拉取当前可见列表前 30 只标的的最新实时报价"
                    className="pressable inline-flex h-7 shrink-0 items-center gap-1 rounded-control border border-line bg-panelSolid px-2 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong disabled:opacity-50"
                  >
                    <RefreshCw className={clsx("h-3 w-3", loadingGroupQuotes && "animate-spin")} aria-hidden />
                    <span>{loadingGroupQuotes ? "拉取中" : "刷本组行情"}</span>
                  </button>
                </div>
              ) : null}

              {pulse.state === "loading" && watchItems.length === 0 ? (
                <LoadingBlock label="正在读取跨市场核心观察池…" rows={3} />
              ) : filteredWatchItems.length === 0 ? (
                <EmptyBlock
                  title={
                    watchSearch.trim()
                      ? `未找到匹配「${watchSearch.trim()}」的标的`
                      : isVisitor && visitorWatchTab === "local"
                        ? "本地自选暂无标的"
                        : activeCustomGroup
                          ? `分组「${activeCustomGroup.name}」暂无标的`
                          : "暂无观察标的"
                  }
                  description={
                    watchSearch.trim()
                      ? "可清空筛选关键词，或直接在上方输入框把它加入关注池。"
                      : isVisitor && visitorWatchTab === "local"
                        ? "在上方输入代码（如 NVDA / 0700.HK / 600519.SH）即可免登录保存至本机浏览器，同时不影响核心观察池。"
                        : "可在上方输入代码或中文名归档美/港/A 股与加密现货。"
                  }
                />
              ) : (
                <>
                  <div className="max-h-[290px] overflow-y-auto">
                    <table className="w-full table-fixed border-collapse text-micro">
                      <thead className="sr-only">
                        <tr>
                          <th scope="col">标的</th>
                          <th scope="col">最新价</th>
                          <th scope="col">涨跌幅</th>
                          {canAccessPrivate || visitorWatchTab === "local" ? <th scope="col">操作</th> : null}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line/70">
                        {visibleWatchItems.map((it) => {
                          const wCcy = inferCurrencyFromSymbol(it.canonical_symbol, it.currency);
                          const isDeferred = Boolean(it.quote_deferred) && it.price === null;
                          const showRemoveCol = canAccessPrivate || visitorWatchTab === "local";
                          return (
                            <tr
                              key={it.canonical_symbol}
                              className="group transition-colors duration-fast hover:bg-accent/[0.04]"
                            >
                              <td className="min-w-0 py-1.5 pr-2">
                                <div className="flex min-w-0 items-baseline gap-1.5">
                                  <Link
                                    href={`/stock/${encodeURIComponent(it.canonical_symbol)}`}
                                    onClick={() => rememberSymbol(it.canonical_symbol)}
                                    className="num shrink-0 font-semibold text-ink hover:text-accentStrong"
                                  >
                                    {it.canonical_symbol}
                                  </Link>
                                  <span className="min-w-0 truncate text-nano text-muted" title={it.name}>
                                    {it.name}
                                  </span>
                                </div>
                              </td>
                              <td className="num w-[86px] whitespace-nowrap py-1.5 text-right font-medium text-ink">
                                {it.price !== null ? (
                                  <PriceFlash value={it.price}>{fmtMoney(it.price, 2, wCcy)}</PriceFlash>
                                ) : isDeferred ? (
                                  <button
                                    type="button"
                                    onClick={() => void loadDeferredQuotes([it.canonical_symbol], true)}
                                    className="pressable text-nano font-normal text-muted hover:text-accentStrong"
                                    title="点击单独拉取最新报价"
                                  >
                                    {loadingGroupQuotes ? "加载中…" : "点此查价"}
                                  </button>
                                ) : (
                                  <span className="text-muted">暂不可用</span>
                                )}
                              </td>
                              <td className="w-[64px] whitespace-nowrap py-1.5 pl-1.5 text-right">
                                {it.price !== null ? <DeltaText value={it.change_percent} /> : "—"}
                              </td>
                              {showRemoveCol ? (
                                <td className="w-[28px] py-1.5 pl-1 text-right">
                                  {canAccessPrivate || localWatchSet.has(it.canonical_symbol.toUpperCase()) ? (
                                    <button
                                      type="button"
                                      onClick={() => void handleRemoveWatch(it.canonical_symbol)}
                                      aria-label={`移除 ${it.canonical_symbol}`}
                                      title={
                                        !canAccessPrivate
                                          ? "从本地关注移除"
                                          : activeCustomGroup
                                            ? `从「${activeCustomGroup.name}」移出`
                                            : "移除自选（支持 5 秒撤销）"
                                      }
                                      className="pressable rounded p-1 text-mutedSoft opacity-75 transition-opacity hover:bg-negativeSoft hover:text-negative sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100"
                                    >
                                      <Trash2 className="h-3 w-3" aria-hidden />
                                    </button>
                                  ) : null}
                                </td>
                              ) : null}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {filteredWatchItems.length > visibleWatchItems.length ? (
                    <div className="mt-2 flex items-center justify-between gap-2 border-t border-line/60 pt-2 text-nano text-muted">
                      <span className="num">
                        已显示 {visibleWatchItems.length} / {filteredWatchItems.length} 只
                        {watchlistHydrating ? `（后台补全至 ${totalWatchCount} 只…）` : ""}
                      </span>
                      <button
                        type="button"
                        onClick={() => setWatchVisibleCount((n) => n + 40)}
                        className="pressable rounded-pill border border-lineStrong bg-panelSolid px-2.5 py-0.5 font-medium text-accentStrong hover:border-accent/40"
                      >
                        再展开 {Math.min(40, filteredWatchItems.length - visibleWatchItems.length)} 只
                      </button>
                    </div>
                  ) : watchlistHydrating || watchlistHydrateError ? (
                    <div className="mt-2 flex items-center justify-between gap-2 border-t border-line/60 pt-2 text-nano text-muted">
                      <span className="num">
                        {watchlistHydrateError
                          ? `${watchlistHydrateError}（当前已加载 ${rawWatchItems.length} / ${totalWatchCount} 只）`
                          : `已就绪首屏 ${rawWatchItems.length} / ${totalWatchCount} 只，正在后台补全完整清单…`}
                      </span>
                      {watchlistHydrateError ? (
                        <button
                          type="button"
                          onClick={retryWatchlistHydration}
                          className="pressable rounded-pill border border-lineStrong bg-panelSolid px-2.5 py-0.5 font-medium text-accentStrong hover:border-accent/40"
                        >
                          重试补全
                        </button>
                      ) : null}
                    </div>
                  ) : filteredWatchItems.length > 10 ? (
                    <div className="mt-1.5 flex items-center justify-between border-t border-line/50 pt-1.5 text-nano text-muted">
                      <span>共 {filteredWatchItems.length} 只标的</span>
                      <span>点代码进入个股深挖与 K 线分析</span>
                    </div>
                  ) : null}
                </>
              )}
            </div>
          ) : signals.state === "loading" ? (
            <LoadingBlock label="正在扫描机会排行…" rows={3} />
          ) : signals.state === "error" ? (
            <ErrorBlock title="机会列表加载失败" message={signals.error} onRetry={() => void loadSignals()} />
          ) : filteredOpps.length === 0 ? (
            <EmptyBlock
              title={oppTab === "l2" ? "当前无满足 L2 阈值的标的" : "暂无可展示标的"}
              description="L2 为严苛量化初筛待复核候选（非买入指令），可前往「选股雷达」扩展扫描范围。"
            />
          ) : (
            <div className="overflow-x-auto px-2 pb-3">
              <table className="w-full border-collapse text-micro">
                <thead>
                  <tr className="border-b border-line text-nano text-muted">
                    <th className="px-1.5 py-1.5 text-left font-semibold">代码</th>
                    <th className="px-1.5 py-1.5 text-center font-semibold">评分</th>
                    <th className="px-1.5 py-1.5 text-right font-semibold">最新价</th>
                    <th className="px-1.5 py-1.5 text-right font-semibold">涨跌幅</th>
                    <th className="px-1.5 py-1.5 text-right font-semibold">等级</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/65">
                  {filteredOpps.map((item) => {
                    const p = usablePrice(item);
                    const itemCcy = inferCurrencyFromSymbol(item.symbol);
                    const lv = signalLevelMeta(item.decision?.level);
                    const shortLv =
                      item.decision?.level === "L1"
                        ? "L1 风险"
                        : item.decision?.level === "L2"
                          ? "L2 复核"
                          : "L3 观察";
                    return (
                      <tr key={item.symbol} className="transition-colors duration-fast hover:bg-accent/[0.04]">
                        <td className="px-1.5 py-2">
                          <Link
                            href={`/stock/${encodeURIComponent(item.symbol)}`}
                            onClick={() => rememberSymbol(item.symbol)}
                            title={`${item.symbol} · ${item.name}`}
                            className="flex items-center gap-1"
                          >
                            <span className="num font-bold text-ink hover:text-accentStrong">{item.symbol}</span>
                            <span className="hidden max-w-[68px] truncate text-nano text-muted 2xl:inline">
                              {item.name}
                            </span>
                          </Link>
                        </td>
                        <td className="px-1.5 py-2 text-center">
                          <Pill tone={scoreBadgeTone(item.scores?.composite)}>
                            <span className="num font-semibold">
                              {item.scores?.composite !== undefined ? Math.round(item.scores.composite) : "—"}
                            </span>
                          </Pill>
                        </td>
                        <td className="num whitespace-nowrap px-1.5 py-2 text-right font-semibold text-ink">
                          {p !== null ? fmtMoney(p, 2, itemCcy) : "不可用"}
                        </td>
                        <td className="whitespace-nowrap px-1.5 py-2 text-right">
                          {p !== null ? <DeltaText value={item.change_percent} /> : "—"}
                        </td>
                        <td className="px-1.5 py-2 text-right">
                          <Pill tone={lv.tone} title={lv.text}>
                            {shortLv}
                          </Pill>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </MotionPanel>
      </Card>
    </div>
  );
}
