"use client";

import { useEffect } from "react";
import Link from "next/link";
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
} from "@/components/ui";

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

  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  const item = analysis.item;

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      <div
        className="absolute inset-0 bg-ink/45 backdrop-blur-[1px]"
        onClick={onClose}
        aria-hidden
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="事件影响分析"
        className="relative z-10 flex h-full w-full max-w-2xl flex-col bg-panel shadow-raised"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="accent">{item.category || "市场动态"}</Badge>
              <span className="text-micro text-muted">{item.source}</span>
              <span className="num text-micro text-muted">
                · {formatDateTime(item.published_at)}
              </span>
            </div>
            <h2 className="mt-1 text-lead font-semibold leading-snug text-ink">
              {item.title}
            </h2>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onRefresh(item, true)}
              disabled={analysis.state === "loading"}
              title="重新生成影响分析"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${analysis.state === "loading" ? "animate-spin" : ""}`}
                aria-hidden
              />
            </Button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭影响分析"
              className="rounded-control p-1.5 text-muted hover:bg-canvas hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
          {analysis.state === "loading" ? (
            <LoadingBlock label="正在关联实时行情、持仓敞口与证据链分析…" rows={5} />
          ) : null}

          {analysis.state === "error" ? (
            <ErrorBlock
              title="事件影响分析失败"
              message={`${analysis.error}${analysis.code ? `（${analysis.code}）` : ""}`}
              onRetry={() => onRefresh(item, true)}
            />
          ) : null}

          {analysis.state === "ready" ? (
            <>
              {/* Mode & Honesty bar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt px-3 py-2 text-micro">
                <div className="flex flex-wrap items-center gap-1.5">
                  {analysis.data.generation_mode === "llm_synthesized" ? (
                    <Pill tone="positive">
                      AI 证据链解读 · {analysis.data.llm_provider}/{analysis.data.llm_model}
                    </Pill>
                  ) : (
                    <Pill tone="neutral">规则化证据链简报（零费用本地模式）</Pill>
                  )}
                  {analysis.data.cache_hit ? <Pill tone="neutral">缓存命中</Pill> : null}
                </div>
                {!analysis.data.llm_configured ? (
                  <Link
                    href="/settings"
                    className="font-medium text-accent hover:underline"
                    onClick={onClose}
                  >
                    配置大模型 Key →
                  </Link>
                ) : null}
              </div>

              {analysis.data.llm_status === "error_fallback" && analysis.data.llm_error ? (
                <Notice tone="warn" title="AI 解读暂不可用，已降级为规则化证据简报">
                  上游模型调用异常（{analysis.data.llm_error}），以下事实与量化数据不受影响。
                </Notice>
              ) : null}

              {/* 1. Original Fact */}
              <section className="rounded-control border border-line bg-panel p-3">
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="text-micro font-semibold uppercase tracking-wide text-muted">
                    ① 新闻原文事实
                  </span>
                  {analysis.data.event_fact.url ? (
                    <a
                      href={analysis.data.event_fact.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-micro font-medium text-accent hover:underline"
                    >
                      查看原文
                      <ExternalLink className="h-3 w-3" aria-hidden />
                    </a>
                  ) : null}
                </div>
                <p className="text-body text-inkSoft">
                  {analysis.data.event_fact.summary || analysis.data.event_fact.title}
                </p>
              </section>

              {/* 2. Optional AI Interpretation (strictly separated) */}
              {analysis.data.ai_interpretation ? (
                <section className="rounded-control border border-accent/30 bg-accentSoft/40 p-3">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 text-label font-semibold text-accentStrong">
                      <Sparkles className="h-3.5 w-3.5" aria-hidden />
                      ② AI 深度影响解读（非投资建议）
                    </span>
                    <span className="num text-nano text-accentStrong/80">
                      引用证据：{analysis.data.ai_interpretation.evidence_refs.join(", ")}
                    </span>
                  </div>
                  <p className="whitespace-pre-line text-body leading-relaxed text-ink">
                    {analysis.data.ai_interpretation.content}
                  </p>
                </section>
              ) : null}

              {/* 3. Affected Assets Snapshot */}
              <section className="rounded-control border border-line bg-panel p-3">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-micro font-semibold uppercase tracking-wide text-muted">
                    ③ 关联标的实盘与你的敞口
                  </span>
                  <span className="text-nano text-muted">
                    {analysis.data.deterministic_analysis.exposure_summary}
                  </span>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {analysis.data.affected_assets.map((asset) => (
                    <div
                      key={asset.symbol}
                      className="rounded-control border border-line bg-panelAlt p-2.5"
                    >
                      <div className="flex items-center justify-between gap-1">
                        <Link
                          href={`/stock/${encodeURIComponent(asset.symbol)}`}
                          onClick={onClose}
                          className="num text-label font-semibold text-ink hover:text-accent"
                        >
                          {asset.symbol}
                        </Link>
                        <div className="flex items-center gap-1">
                          {asset.in_portfolio ? <Pill tone="accent">持仓 {asset.holding_quantity}</Pill> : null}
                          {!asset.in_portfolio && asset.in_watchlist ? (
                            <Pill tone="neutral">自选</Pill>
                          ) : null}
                        </div>
                      </div>
                      <div className="mt-1 flex items-baseline gap-1.5">
                        <span className="num text-body font-semibold text-ink">
                          {asset.price !== null
                            ? fmtMoney(asset.price, 2, asset.currency)
                            : "不可用"}
                        </span>
                        {asset.price !== null ? (
                          <DeltaText value={asset.change_percent} />
                        ) : null}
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
                          className="font-medium text-accent hover:underline"
                        >
                          看 K 线
                        </Link>
                        <Link
                          href={`/research?symbol=${encodeURIComponent(asset.symbol)}`}
                          onClick={onClose}
                          className="inline-flex items-center gap-0.5 font-medium text-inkSoft hover:text-accent"
                        >
                          <BookOpenText className="h-3 w-3" aria-hidden />
                          AI 研报
                        </Link>
                      </div>
                    </div>
                  ))}
                </div>
              </section>

              {/* 4. Deterministic Inference & Falsification */}
              <section className="rounded-control border border-line bg-panel p-3 space-y-2.5">
                <div className="text-micro font-semibold uppercase tracking-wide text-muted">
                  ④ 规则化推演与证伪观察点
                </div>
                <div>
                  <div className="text-micro font-medium text-inkSoft">核心传导维度</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {analysis.data.deterministic_analysis.impact_dimensions.map((dim) => (
                      <Badge key={dim} tone="neutral">
                        {dim}
                      </Badge>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-micro font-medium text-inkSoft">后续跟踪要点</div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-label text-inkSoft">
                    {analysis.data.deterministic_analysis.watch_triggers.map((t, i) => (
                      <li key={i}>{t}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-control border border-caution/25 bg-cautionSoft/50 p-2.5">
                  <div className="flex items-center gap-1 text-micro font-semibold text-caution">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                    证伪条件（何时判断逻辑失效）
                  </div>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-micro text-inkSoft">
                    {analysis.data.deterministic_analysis.falsification_conditions.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                </div>
              </section>

              {/* 5. Evidence Chain Anchors */}
              <section className="rounded-control border border-line bg-panel p-3">
                <div className="mb-2 flex items-center gap-1.5 text-micro font-semibold uppercase tracking-wide text-muted">
                  <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                  ⑤ 可核验证据链（{analysis.data.evidences.length} 条）
                </div>
                <ul className="space-y-1.5">
                  {analysis.data.evidences.map((ev) => (
                    <li
                      key={ev.id}
                      className="rounded border border-line/70 bg-panelAlt px-2.5 py-1.5 text-micro"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                        <span>
                          <strong className="num text-accent">[{ev.id}]</strong> {ev.category}
                        </span>
                        <span className="num">
                          {ev.source} · {formatDateTime(ev.as_of)}
                        </span>
                      </div>
                      <p className="mt-0.5 text-label text-inkSoft">{ev.fact}</p>
                    </li>
                  ))}
                </ul>
              </section>

              {analysis.data.unavailable_metrics.length > 0 ? (
                <div className="text-nano text-muted">
                  数据缺口披露：{analysis.data.unavailable_metrics.join("；")}
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div className="border-t border-line bg-panelAlt px-4 py-2.5 text-nano text-muted">
          本分析严格分离新闻原文事实、实盘数据、规则推断与 AI 解读，仅作研究参考，不构成任何投资建议。
        </div>
      </div>
    </div>
  );
}
