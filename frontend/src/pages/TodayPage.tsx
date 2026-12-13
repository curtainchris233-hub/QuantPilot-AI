import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { Sparkline } from "@/components/Sparkline";
import {
  fetchJobs,
  fetchTodayBrief,
  type V2JobRecord,
  type V2LedgerBookBucket,
  type V2MacroPulseItem,
  type V2TodayDeltaItem,
} from "@/lib/apiV2";
import { useRouter } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import "./hero1.css";

const READ_DELTAS_STORAGE_KEY = "qp_today_read_deltas_v2";

function loadReadDeltaIds(): Set<string> {
  if (typeof window === "undefined" || !window.localStorage) return new Set();
  try {
    const raw = window.localStorage.getItem(READ_DELTAS_STORAGE_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return new Set(parsed.filter((x): x is string => typeof x === "string").slice(0, 200));
    }
  } catch {
    // Ignore storage read errors
  }
  return new Set();
}

function saveReadDeltaIds(ids: Set<string>): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    window.localStorage.setItem(READ_DELTAS_STORAGE_KEY, JSON.stringify(Array.from(ids).slice(-200)));
  } catch {
    // Ignore storage quota errors
  }
}

function formatMoney(value: number | null | undefined, currency: string): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const prefix =
    currency === "CNY" ? "¥" : currency === "HKD" ? "HK$" : currency === "MULTI" ? "" : "$";
  return `${prefix}${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatMacroValue(item: V2MacroPulseItem): string {
  if (typeof item.value !== "number" || !Number.isFinite(item.value)) return "—";
  if (item.key === "US10Y") {
    return `${item.value.toFixed(2)}%`;
  }
  return item.value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatBriefDateZh(asOfDate: string | null | undefined, asOfUtc: string | undefined): string {
  const iso = asOfDate || (asOfUtc ? asOfUtc.slice(0, 10) : "");
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (m) {
    return `${m[1]}年${Number(m[2])}月${Number(m[3])}日`;
  }
  return "本地收盘快照";
}

function dotToneForDelta(delta: V2TodayDeltaItem): string {
  const prio = (delta.priority || "").toUpperCase();
  const cat = (delta.category || "").toUpperCase();
  if (
    prio === "P0" ||
    prio === "HIGH" ||
    cat.includes("RISK") ||
    cat.includes("INVALIDATION") ||
    cat.includes("DRIFT") ||
    cat.includes("REJECTED")
  ) {
    return "status-dot-warn";
  }
  if (prio === "POSITIVE" || cat.includes("TARGET_HIT")) {
    return "status-dot-ok";
  }
  if (prio === "P1" || cat.includes("SIGNAL")) {
    return "status-dot-accent";
  }
  return "status-dot-muted";
}

const JOB_TYPE_LABELS: Readonly<Record<string, string>> = Object.freeze({
  screener_scan: "市场横截面扫描",
  backtest: "策略因果回测",
  parameter_sweep: "参数稳健性扫描",
  ml_evaluate: "模型前向评估",
  portfolio_backtest: "组合历史回测",
  strategy_evolution: "策略家族演进评估",
});

function summarizeJobLabel(job: V2JobRecord): string {
  const mode = job.payload_summary?.mode;
  const market = job.payload_summary?.market;
  const tf = job.payload_summary?.timeframe;
  if (mode === "scan_inventory") return "本机 Parquet 与 SQLite 分区盘点";
  if (mode === "gap_repair") return `${market || "全市场"} ${tf || "1d"} 缺口补齐`;
  const normalizedType = String(job.job_type || "").trim().toLowerCase();
  if (normalizedType.includes("backfill")) {
    return `${market || "核心标的"} ${tf || "1d"} 增量数据补齐`;
  }
  return JOB_TYPE_LABELS[normalizedType] ?? job.job_type;
}

function computeJobPct(job: V2JobRecord): number {
  const s = (job.status || "").toUpperCase();
  if (s === "SUCCEEDED" || s === "COMPLETED") return 100;
  if (job.progress_total > 0) {
    return Math.max(4, Math.min(100, Math.round((job.progress_done / job.progress_total) * 100)));
  }
  return s === "RUNNING" ? 35 : 0;
}

function renderBookMeta(bucket: V2LedgerBookBucket | undefined, emptyLabel: string): React.ReactNode {
  if (!bucket || bucket.status === "EMPTY" || bucket.account_count === 0) {
    return (
      <span className="summary-val txt-muted" style={{ fontWeight: 480 }}>
        {emptyLabel}
      </span>
    );
  }
  if (bucket.total_equity === null) {
    return (
      <span className="summary-val txt-muted" style={{ fontWeight: 480 }}>
        {bucket.currency === "MULTI" ? "多币种未合并" : "待同步快照"}
      </span>
    );
  }
  const pnl = bucket.unrealized_pnl;
  return (
    <span className="summary-val">
      <span>{formatMoney(bucket.total_equity, bucket.currency)}</span>
      {typeof pnl === "number" && Number.isFinite(pnl) && pnl !== 0 ? (
        <span className={`delta-pill ${pnl > 0 ? "delta-up" : "delta-down"}`}>
          {pnl > 0 ? "+" : ""}
          {formatMoney(pnl, bucket.currency)}
        </span>
      ) : typeof bucket.available_cash === "number" ? (
        <span className="txt-muted" style={{ fontWeight: 450, fontSize: 11.5 }}>
          现金 {formatMoney(bucket.available_cash, bucket.currency)}
        </span>
      ) : null}
    </span>
  );
}

export const TodayPage: React.FC = () => {
  const { navigate, openSymbol, openWorkspace } = useRouter();
  const { offlineMode, setUnreadDeltaCount, setTaskSheetOpen } = useWorkbench();

  const [readIds, setReadIds] = useState<Set<string>>(() => loadReadDeltaIds());

  const briefQuery = useQuery({
    queryKey: ["v2-today-brief"],
    queryFn: ({ signal }) => fetchTodayBrief(signal),
    staleTime: 20_000,
    retry: false,
  });

  const jobsQuery = useQuery({
    queryKey: ["v2-today-jobs"],
    queryFn: ({ signal }) => fetchJobs({ limit: 8 }, signal),
    staleTime: 12_000,
    refetchInterval: offlineMode ? false : 15_000,
    retry: false,
  });

  const brief = briefQuery.data?.data;
  const fromCache = Boolean(briefQuery.data?.fromCache);
  const deltas = useMemo(() => brief?.deltas ?? [], [brief?.deltas]);

  const isDeltaRead = useCallback(
    (delta: V2TodayDeltaItem) => Boolean(delta.read) || readIds.has(delta.id),
    [readIds],
  );

  const unreadCount = useMemo(
    () => deltas.filter((d) => !isDeltaRead(d)).length,
    [deltas, isDeltaRead],
  );

  useEffect(() => {
    setUnreadDeltaCount(unreadCount);
  }, [unreadCount, setUnreadDeltaCount]);

  const toggleReadOne = useCallback((id: string) => {
    setReadIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      saveReadDeltaIds(next);
      return next;
    });
  }, []);

  const toggleAllRead = useCallback(() => {
    setReadIds((prev) => {
      const allIds = deltas.map((d) => d.id);
      const next = new Set(prev);
      if (unreadCount > 0) {
        allIds.forEach((id) => next.add(id));
      } else {
        allIds.forEach((id) => next.delete(id));
      }
      saveReadDeltaIds(next);
      return next;
    });
  }, [deltas, unreadCount]);

  const handleOpenDelta = useCallback(
    (delta: V2TodayDeltaItem) => {
      setReadIds((prev) => {
        if (prev.has(delta.id)) return prev;
        const next = new Set(prev);
        next.add(delta.id);
        saveReadDeltaIds(next);
        return next;
      });
      const target = (delta.target_workspace || "").trim();
      if (target.startsWith("/")) {
        navigate(target);
        return;
      }
      if (delta.symbol) {
        openSymbol(delta.symbol);
        return;
      }
      if (target === "strategy") {
        openWorkspace("strategy");
      } else if (target === "market") {
        openWorkspace("market");
      } else if (target === "settings") {
        openWorkspace("settings");
      } else {
        openWorkspace("portfolio", { portfolioTab: "opportunities" });
      }
    },
    [navigate, openSymbol, openWorkspace],
  );

  const jobs = jobsQuery.data?.data?.items ?? [];
  const primaryJob = useMemo(
    () =>
      jobs.find((j) => {
        const s = (j.status || "").toUpperCase();
        return s === "RUNNING" || s === "QUEUED" || s === "QUEUED_OFFLINE_WAITING_NETWORK";
      }) ?? jobs[0] ?? null,
    [jobs],
  );

  const macroItems = brief?.macro_pulse ?? [];
  const strategyHealth = brief?.strategy_health;
  const ledger = brief?.ledger_summary;

  return (
    <section className="ws-view-active" aria-label="今日简报">
      <div className="editorial-wrap">
        {/* Editorial Masthead */}
        <header className="masthead">
          <div>
            <h1 className="masthead-h1">今日简报</h1>
            <p className="masthead-sub">
              <span>{formatBriefDateZh(brief?.market_regime?.as_of_date, brief?.as_of_utc)}</span>
              <span aria-hidden="true">·</span>
              <span>
                客观体制：{brief?.market_regime?.label_zh || (briefQuery.isLoading ? "本地收盘计算中…" : "待同步收盘基准")}
              </span>
              {brief?.market_regime?.benchmark_symbol ? (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="tabular">基准 {brief.market_regime.benchmark_symbol}</span>
                </>
              ) : null}
              {fromCache ? <span className="cache-banner">离线缓存快照</span> : null}
            </p>
          </div>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => openSymbol("NVDA")}
          >
            进入 NVDA 研究 →
          </button>
        </header>

        {briefQuery.isError && !brief ? (
          <div className="empty-panel" style={{ marginBottom: 28 }}>
            <div style={{ fontWeight: 600, color: "var(--text-primary)", marginBottom: 6 }}>
              本地量化引擎暂未响应
            </div>
            <p className="insp-note" style={{ margin: "0 auto 14px", maxWidth: 420 }}>
              当前无法读取今日简报数据，且本机尚无历史缓存快照。请确认本地计算引擎服务已启动。
            </p>
            <div style={{ display: "inline-flex", gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => briefQuery.refetch()}
              >
                重新连接
              </button>
              <button
                type="button"
                className="btn btn-subtle"
                onClick={() => setTaskSheetOpen(true)}
              >
                查看任务与数据
              </button>
            </div>
          </div>
        ) : null}

        {/* Frameless 4-Column Macro Strip */}
        <section className="macro-strip" aria-label="宏观晴雨表">
          {briefQuery.isLoading && macroItems.length === 0 ? (
            Array.from({ length: 4 }).map((_, idx) => (
              <div key={idx} className="macro-col" aria-hidden="true">
                <div className="hero-skeleton" style={{ width: 96, height: 12 }} />
                <div className="macro-main" style={{ marginTop: 8 }}>
                  <div>
                    <div className="hero-skeleton" style={{ width: 78, height: 22, marginBottom: 6 }} />
                    <div className="hero-skeleton" style={{ width: 52, height: 12 }} />
                  </div>
                  <div className="hero-skeleton" style={{ width: 72, height: 24 }} />
                </div>
              </div>
            ))
          ) : macroItems.length > 0 ? (
            macroItems.slice(0, 4).map((item) => {
              const hasValue = typeof item.value === "number" && Number.isFinite(item.value);
              const pct = item.change_pct;
              const hasPct = typeof pct === "number" && Number.isFinite(pct);
              const isUp = hasPct ? pct >= 0 : true;
              const isNavigable =
                hasValue && !item.symbol.startsWith("^") && item.key !== "VIX" && item.key !== "US10Y";

              const content = (
                <>
                  <div className="macro-top">
                    <span className="macro-name">
                      {item.key} · {item.label_zh || item.label}
                    </span>
                  </div>
                  <div className="macro-main">
                    <div>
                      <div className="macro-val tabular">{formatMacroValue(item)}</div>
                      <div
                        className={`macro-chg tabular ${
                          hasPct ? (pct > 0 ? "txt-up" : pct < 0 ? "txt-down" : "txt-muted") : "txt-muted"
                        }`}
                      >
                        {hasValue
                          ? hasPct
                            ? `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`
                            : "收盘已就绪"
                          : "本地未缓存"}
                      </div>
                    </div>
                    <Sparkline
                      values={hasValue ? item.sparkline : []}
                      positive={isUp}
                      tone={hasValue ? undefined : "muted"}
                    />
                  </div>
                </>
              );

              return (
                <div key={item.key} className="macro-col">
                  {isNavigable ? (
                    <button
                      type="button"
                      className="macro-col-btn"
                      onClick={() => openSymbol(item.symbol)}
                      title={`在证券研究中打开 ${item.symbol}`}
                    >
                      {content}
                    </button>
                  ) : (
                    content
                  )}
                </div>
              );
            })
          ) : (
            <div className="txt-muted" style={{ gridColumn: "1 / -1", fontSize: 12.5 }}>
              本地 Parquet 暂未缓存宏观晴雨表收盘序列，可从任务与数据中心补齐美股宽基分区。
            </div>
          )}
        </section>

        {/* Clean Hairline-Only 今日待关注 Feed */}
        <section aria-label="今日待关注">
          <div className="section-head">
            <h2 className="section-title">
              今日待关注
              <span className="section-meta tabular">· {unreadCount}</span>
            </h2>
            {deltas.length > 0 ? (
              <button type="button" className="text-link" onClick={toggleAllRead}>
                {unreadCount > 0 ? "全部已读" : "恢复未读"}
              </button>
            ) : null}
          </div>

          <div className="feed-list">
            {briefQuery.isLoading && deltas.length === 0 ? (
              Array.from({ length: 3 }).map((_, idx) => (
                <div key={idx} className="feed-row" aria-hidden="true">
                  <div className="feed-row-main">
                    <span className="feed-dot status-dot-muted" />
                    <div className="feed-body">
                      <div className="hero-skeleton" style={{ width: "48%", height: 14, marginBottom: 7 }} />
                      <div className="hero-skeleton" style={{ width: "76%", height: 12 }} />
                    </div>
                  </div>
                  <div className="hero-skeleton" style={{ width: 54, height: 18 }} />
                </div>
              ))
            ) : deltas.length > 0 ? (
              deltas.map((delta) => {
                const read = isDeltaRead(delta);
                return (
                  <article
                    key={delta.id}
                    className={`feed-row ${read ? "is-read" : ""}`}
                  >
                    <button
                      type="button"
                      className="feed-row-main"
                      onClick={() => handleOpenDelta(delta)}
                    >
                      <span className={`feed-dot ${dotToneForDelta(delta)}`} aria-hidden="true" />
                      <span className="feed-body">
                        <span className="feed-headline">{delta.title}</span>
                        <span className="feed-sub">{delta.summary}</span>
                      </span>
                    </button>
                    <div className="feed-right">
                      {delta.symbol || delta.as_of_date ? (
                        <div className="feed-quote">
                          {delta.symbol ? <span className="feed-sym">{delta.symbol}</span> : null}
                          {delta.as_of_date ? (
                            <span className="feed-pct txt-muted">{delta.as_of_date}</span>
                          ) : null}
                        </div>
                      ) : null}
                      <div className="feed-actions">
                        <button
                          type="button"
                          className="ghost-btn"
                          onClick={() => handleOpenDelta(delta)}
                        >
                          查看 →
                        </button>
                        <button
                          type="button"
                          className="icon-btn"
                          title={read ? "恢复未读" : "标为已读"}
                          aria-label={read ? "恢复未读" : "标为已读"}
                          onClick={() => toggleReadOne(delta.id)}
                        >
                          <Check size={14} strokeWidth={1.7} aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })
            ) : (
              <div className="today-empty-feed">
                今日已收盘数据暂无新增异常增量或风险触发。
                <div style={{ marginTop: 10, display: "inline-flex", gap: 12 }}>
                  <button
                    type="button"
                    className="text-link"
                    onClick={() => openWorkspace("market")}
                  >
                    浏览市场发现 →
                  </button>
                  <button
                    type="button"
                    className="text-link"
                    onClick={() => openSymbol("NVDA")}
                  >
                    打开 K 线研究 →
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>

        {/* Airy 2-Card Bottom Summary */}
        <section className="today-bottom-grid" aria-label="账本与引擎摘要">
          {/* Card 1: Strictly Isolated 3 Books — ZERO cross-book total */}
          <div className="surface-card">
            <div className="section-head" style={{ marginBottom: 4 }}>
              <h3 className="section-title">资产账本总览</h3>
              <button
                type="button"
                className="text-link"
                onClick={() => openWorkspace("portfolio", { portfolioTab: "books" })}
              >
                进入账本 →
              </button>
            </div>
            <div className="summary-list">
              <div className="summary-row">
                <span className="summary-label">本地模拟盘</span>
                {renderBookMeta(ledger?.local_paper, "暂未建账")}
              </div>
              <div className="summary-row">
                <span className="summary-label">手工导入账本</span>
                {renderBookMeta(ledger?.manual_imported, "暂未导入")}
              </div>
              <div className="summary-row">
                <span className="summary-label">券商只读快照</span>
                <span className="summary-val">
                  {ledger?.broker_readonly?.total_equity != null ? (
                    <span>
                      {formatMoney(
                        ledger.broker_readonly.total_equity,
                        ledger.broker_readonly.currency,
                      )}
                    </span>
                  ) : null}
                  <span className="delta-pill delta-neutral">实盘已锁闭</span>
                </span>
              </div>
            </div>
            <p className="today-book-footnote">
              三类账本严格物理隔离，严禁跨账本资产加总；真实资金委托永久锁闭。
            </p>
          </div>

          {/* Card 2: Strategy Library & Local Engine */}
          <div className="surface-card">
            <div className="section-head" style={{ marginBottom: 4 }}>
              <h3 className="section-title">策略库与本机引擎</h3>
              <button
                type="button"
                className="text-link"
                onClick={() => openWorkspace("strategy")}
              >
                策略对比库 →
              </button>
            </div>
            <p className="insp-note" style={{ marginTop: 8 }}>
              当前{" "}
              <strong className="tabular">
                {strategyHealth?.validated_count ?? 0}/{strategyHealth?.total_families ?? 6}
              </strong>{" "}
              通过样本外门禁 ·{" "}
              <span className="tabular">{strategyHealth?.eliminated_count ?? 0}</span> 项已淘汰 ·{" "}
              <span className="tabular">{strategyHealth?.revoked_count ?? 0}</span> 项已撤销/降权。
            </p>

            <button
              type="button"
              className="mini-task-btn"
              onClick={() => setTaskSheetOpen(true)}
            >
              {primaryJob ? (
                <>
                  <div className="mini-task-top">
                    <span>{summarizeJobLabel(primaryJob)}</span>
                    <span className="tabular" style={{ fontWeight: 580 }}>
                      {computeJobPct(primaryJob)}%
                    </span>
                  </div>
                  <div className="progress-track">
                    <div
                      className="progress-fill"
                      style={{ width: `${computeJobPct(primaryJob)}%` }}
                    />
                  </div>
                </>
              ) : (
                <>
                  <div className="mini-task-top">
                    <span>
                      {offlineMode
                        ? "离线研究模式 · 本地计算就绪"
                        : "本机 Parquet / SQLite 引擎空闲就绪"}
                    </span>
                    <span className="txt-accent" style={{ fontWeight: 560 }}>
                      管理分区 →
                    </span>
                  </div>
                  <div className="progress-track">
                    <div className="progress-fill" style={{ width: "100%" }} />
                  </div>
                </>
              )}
            </button>
          </div>
        </section>
      </div>
    </section>
  );
};

export default TodayPage;
