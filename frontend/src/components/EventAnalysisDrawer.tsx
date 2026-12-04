"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertTriangle,
  BookOpenText,
  ExternalLink,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { type EventAnalysis, type NewsItem } from "@/lib/api";
import {
  Badge,
  Button,
  DeltaText,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  fmtMoney,
  fmtNumber,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { useLatestDefined, usePresence } from "@/lib/motion";

export type EventAnalysisState =
  | { state: "idle" }
  | { state: "loading"; item: NewsItem }
  | { state: "ready"; item: NewsItem; data: EventAnalysis }
  | { state: "error"; item: NewsItem; error: string; code?: string };

export function EventAnalysisDrawer({
  analysis,
  onClose,
  onRefresh,
}: {
  analysis: EventAnalysisState;
  onClose: () => void;
  onRefresh: (item: NewsItem, force: boolean) => void;
}) {
  const open = analysis.state !== "idle";
  const { mounted, state } = usePresence(open, 240);
  const lastActive = useLatestDefined(open ? analysis : null);
  const lastReadyData = useLatestDefined(analysis.state === "ready" ? analysis.data : null);

  const [focusedEvidence, setFocusedEvidence] = useState<string | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const activeTitle = lastActive ? lastActive.item.title : "";
  useEffect(() => {
    setFocusedEvidence(null);
  }, [activeTitle]);

  // Accessible Escape + Focus Trap + Focus Restore + Scroll Lock (reads drawerRef lazily after portal mount)
  useEffect(() => {
    if (!open || !mounted) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusables = () =>
      Array.from(
        drawerRef.current?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) || [],
      ).filter((el) => el.offsetParent !== null);

    const timer = window.setTimeout(() => closeBtnRef.current?.focus(), 25);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const items = focusables();
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(timer);
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", onKey);
      previouslyFocused?.focus?.();
    };
  }, [open, mounted]);

  if (!mounted || !lastActive || typeof document === "undefined") return null;

  const activeState = analysis.state !== "idle" ? analysis : lastActive;
  const item = activeState.item;
  const isVisible = state === "open";
  const isRefreshing = activeState.state === "loading";
  const readyData =
    activeState.state === "ready"
      ? activeState.data
      : activeState.state === "loading" && lastReadyData && lastReadyData.event_fact.title === item.title
        ? lastReadyData
        : null;

  const jumpToEvidence = (evId: string) => {
    const clean = evId.replace(/^\[|\]$/g, "");
    setFocusedEvidence((prev) => (prev === clean ? null : clean));
    const el = document.getElementById(`event-ev-${clean}`);
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      <div
        className={clsx(
          "absolute inset-0 bg-[#112440]/40 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
          isVisible ? "opacity-100" : "opacity-0",
        )}
        onClick={onClose}
        aria-hidden
      />
      <div
        ref={drawerRef}
        role="dialog"
        aria-modal="true"
        aria-label="事件影响分析"
        className={clsx(
          "glass-card-dense relative z-10 flex h-full w-full max-w-2xl flex-col rounded-none shadow-raised sm:rounded-l-card",
          "transition-transform duration-gentle ease-out-expo",
          isVisible ? "translate-x-0" : "translate-x-full",
        )}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="accent">{item.category || "市场动态"}</Badge>
              <span className="text-micro text-muted">{item.source}</span>
              <span className="num text-micro text-muted">· {formatDateTime(item.published_at)}</span>
            </div>
            <h2 className="mt-1 text-lead font-semibold leading-snug text-ink">{item.title}</h2>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              loading={isRefreshing}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
              onClick={() => onRefresh(item, true)}
              title="重新生成影响分析"
              ariaLabel="重新生成影响分析"
            >
              刷新
            </Button>
            <button
              ref={closeBtnRef}
              type="button"
              onClick={onClose}
              aria-label="关闭影响分析"
              className="pressable rounded-control p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
          {isRefreshing && !readyData ? (
            <LoadingBlock label="正在关联实时行情、持仓敞口与证据链分析…" rows={5} />
          ) : null}

          {activeState.state === "error" ? (
            <ErrorBlock
              title="事件影响分析失败"
              message={`${activeState.error}${activeState.code ? `（${activeState.code}）` : ""}`}
              onRetry={() => onRefresh(item, true)}
            />
          ) : null}

          {readyData ? (
            <div
              className={clsx(
                "animate-qp-fade-up space-y-4 transition-opacity duration-fast",
                isRefreshing && "opacity-65",
              )}
            >
              {/* Mode & Honesty bar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/90 px-3 py-2 text-micro">
                <div className="flex flex-wrap items-center gap-1.5">
                  {readyData.generation_mode === "llm_synthesized" ? (
                    <Pill tone="positive">
                      AI 证据链解读 · {readyData.llm_provider}/{readyData.llm_model}
                    </Pill>
                  ) : (
                    <Pill tone="neutral">规则化证据链简报（零费用本地模式）</Pill>
                  )}
                  {readyData.cache_hit ? <Pill tone="neutral">缓存命中</Pill> : null}
                </div>
                {!readyData.llm_configured ? (
                  <Link
                    href="/settings"
                    className="font-medium text-accentStrong hover:underline"
                    onClick={onClose}
                  >
                    配置大模型 Key →
                  </Link>
                ) : null}
              </div>

              {readyData.llm_status === "error_fallback" && readyData.llm_error ? (
                <Notice tone="warn" title="AI 解读暂不可用，已降级为规则化证据简报">
                  上游模型调用异常（{readyData.llm_error}），以下事实与量化数据不受影响。
                </Notice>
              ) : null}

              {/* 1. Original Fact */}
              <section className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="text-micro font-semibold uppercase tracking-wide text-muted">
                    ① 新闻原文事实
                  </span>
                  {readyData.event_fact.url ? (
                    <a
                      href={readyData.event_fact.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="group inline-flex items-center gap-1 text-micro font-medium text-accentStrong hover:underline"
                    >
                      查看原文
                      <ExternalLink className="qp-icon-nudge-ur h-3 w-3" aria-hidden />
                    </a>
                  ) : null}
                </div>
                <p className="text-body text-inkSoft">
                  {readyData.event_fact.summary || readyData.event_fact.title}
                </p>
              </section>

              {/* 2. Optional AI Interpretation (strictly separated, clickable evidence anchors) */}
              {readyData.ai_interpretation ? (
                <section className="rounded-subcard border border-accent/30 bg-accentSoft/45 p-3">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 text-label font-semibold text-accentStrong">
                      <Sparkles className="h-3.5 w-3.5" aria-hidden />
                      ② AI 深度影响解读（非投资建议）
                    </span>
                    <div className="flex flex-wrap items-center gap-1">
                      {readyData.ai_interpretation.evidence_refs.map((ref) => (
                        <button
                          key={ref}
                          type="button"
                          onClick={() => jumpToEvidence(ref)}
                          className="num pressable rounded bg-panelSolid px-1.5 py-0.5 text-nano font-semibold text-accentStrong hover:bg-accent hover:text-onAccent"
                          title="点击定位对应原始证据"
                        >
                          [{ref.replace(/^\[|\]$/g, "")}]
                        </button>
                      ))}
                    </div>
                  </div>
                  <p className="whitespace-pre-line text-body leading-relaxed text-ink">
                    {readyData.ai_interpretation.content}
                  </p>
                </section>
              ) : null}

              {/* 3. Affected Assets Snapshot */}
              <section className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-micro font-semibold uppercase tracking-wide text-muted">
                    ③ 关联标的实盘与你的敞口
                  </span>
                  <span className="text-nano text-muted">
                    {readyData.deterministic_analysis.exposure_summary}
                  </span>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {readyData.affected_assets.map((asset) => {
                    const assetCcy = inferCurrencyFromSymbol(asset.symbol, asset.currency);
                    return (
                      <div
                        key={asset.symbol}
                        className="pressable-tile rounded-subcard border border-line bg-panelAlt/90 p-2.5"
                      >
                        <div className="flex items-center justify-between gap-1">
                          <Link
                            href={`/stock/${encodeURIComponent(asset.symbol)}`}
                            onClick={onClose}
                            className="num text-label font-semibold text-ink hover:text-accentStrong"
                          >
                            {asset.symbol}
                          </Link>
                          <div className="flex items-center gap-1">
                            {asset.in_portfolio ? <Pill tone="accent">持仓 {asset.holding_quantity}</Pill> : null}
                            {!asset.in_portfolio && asset.in_watchlist ? <Pill tone="neutral">自选</Pill> : null}
                          </div>
                        </div>
                        <div className="mt-1 flex items-baseline gap-1.5">
                          <span className="num text-body font-semibold text-ink">
                            {asset.price !== null ? fmtMoney(asset.price, 2, assetCcy) : "不可用"}
                          </span>
                          {asset.price !== null ? <DeltaText value={asset.change_percent} /> : null}
                        </div>
                        <div className="mt-1.5 flex items-center justify-between text-nano text-muted">
                          <span>
                            综合 <strong className="num text-inkSoft">{fmtNumber(asset.composite_score, 1)}</strong>
                          </span>
                          <span>
                            风险 <strong className="num text-inkSoft">{fmtNumber(asset.risk_score, 1)}</strong>
                          </span>
                        </div>
                        <div className="mt-2 flex items-center gap-2 border-t border-line/60 pt-1.5 text-nano">
                          <Link
                            href={`/stock/${encodeURIComponent(asset.symbol)}`}
                            onClick={onClose}
                            className="font-medium text-accentStrong hover:underline"
                          >
                            看 K 线
                          </Link>
                          <Link
                            href={`/predictions?view=report&symbol=${encodeURIComponent(asset.symbol)}`}
                            onClick={onClose}
                            className="inline-flex items-center gap-0.5 font-medium text-inkSoft hover:text-accentStrong"
                          >
                            <BookOpenText className="h-3 w-3" aria-hidden />
                            AI 研报
                          </Link>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* 4. Deterministic Inference & Falsification */}
              <section className="space-y-2.5 rounded-subcard border border-line bg-panelSolid p-3">
                <div className="text-micro font-semibold uppercase tracking-wide text-muted">
                  ④ 规则化推演与证伪观察点
                </div>
                <div>
                  <div className="text-micro font-medium text-inkSoft">核心传导维度</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {readyData.deterministic_analysis.impact_dimensions.map((dim) => (
                      <Badge key={dim} tone="neutral">
                        {dim}
                      </Badge>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-micro font-medium text-inkSoft">后续跟踪要点</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-label text-inkSoft">
                    {readyData.deterministic_analysis.watch_triggers.map((t, i) => (
                      <li key={i}>{t}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-subcard border border-caution/25 bg-cautionSoft/65 p-2.5">
                  <div className="flex items-center gap-1 text-micro font-semibold text-caution">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                    证伪条件（何时判断逻辑失效）
                  </div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-micro text-inkSoft">
                    {readyData.deterministic_analysis.falsification_conditions.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                </div>
              </section>

              {/* 5. Evidence Chain Anchors */}
              <section className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="mb-2 flex items-center gap-1.5 text-micro font-semibold uppercase tracking-wide text-muted">
                  <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                  ⑤ 可核验证据链（{readyData.evidences.length} 条）
                </div>
                <ul className="space-y-1.5">
                  {readyData.evidences.map((ev) => {
                    const isFocused = focusedEvidence === ev.id;
                    return (
                      <li
                        id={`event-ev-${ev.id}`}
                        key={ev.id}
                        className={clsx(
                          "rounded-control border px-2.5 py-2 text-micro transition-colors duration-fast",
                          isFocused
                            ? "qp-evidence-flash border-accent/55 bg-accentSoft/60"
                            : "border-line/70 bg-panelAlt/85",
                        )}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                          <span>
                            <strong className="num text-accentStrong">[{ev.id}]</strong> {ev.category}
                          </span>
                          <span className="num">
                            {ev.source} · {formatDateTime(ev.as_of)}
                          </span>
                        </div>
                        <p className="mt-0.5 text-label text-inkSoft">{ev.fact}</p>
                      </li>
                    );
                  })}
                </ul>
              </section>

              {readyData.unavailable_metrics.length > 0 ? (
                <div className="text-nano text-muted">
                  数据缺口披露：{readyData.unavailable_metrics.join("；")}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* Footer */}
        <div className="border-t border-line bg-panelAlt/85 px-4 py-2.5 text-nano text-muted">
          本分析严格分离新闻原文事实、实盘数据、规则推断与 AI 解读，仅作研究参考，不构成任何投资建议。
        </div>
      </div>
    </div>,
    document.body,
  );
}
