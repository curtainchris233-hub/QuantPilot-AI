"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ClipboardCheck,
  Compass,
  FileText,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  fetchActiveSignals,
  fetchDailyBrief,
  type ActiveSignals,
  type DailyBrief,
  type SignalItem,
} from "@/lib/api";
import { BriefMarkdown } from "@/components/BriefMarkdown";
import TradePlanModal from "@/components/TradePlanModal";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  PageHead,
  QualityBadge,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type Tab = "risk" | "plans" | "watch" | "brief";
const TABS: { id: Tab; label: string; icon: typeof ShieldAlert }[] = [
  { id: "risk", label: "风险提醒", icon: ShieldAlert },
  { id: "plans", label: "待复核计划", icon: ClipboardCheck },
  { id: "watch", label: "观察池", icon: Compass },
  { id: "brief", label: "投研日报", icon: FileText },
];

function readTab(): Tab {
  if (typeof window === "undefined") return "plans";
  const t = new URLSearchParams(window.location.search).get("tab");
  return t === "risk" || t === "plans" || t === "watch" || t === "brief" ? t : "plans";
}

type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

export default function SignalCenterPage() {
  const [tab, setTab] = useState<Tab>("plans");
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    setTab(readTab());
  }, []);

  const loadSignals = useCallback(async () => {
    setSignals({ state: "loading" });
    try {
      setSignals({ state: "ready", data: await fetchActiveSignals() });
    } catch (e) {
      const err = e as ApiError;
      setSignals({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  const loadBrief = useCallback(async (force = false) => {
    setBrief({ state: "loading" });
    try {
      setBrief({ state: "ready", data: await fetchDailyBrief(force) });
    } catch (e) {
      const err = e as ApiError;
      setBrief({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    loadSignals();
    loadBrief(false);
  }, [loadSignals, loadBrief]);

  const switchTab = (next: Tab) => {
    setTab(next);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", next);
      window.history.replaceState(null, "", url.toString());
    }
  };

  const l1 = signals.state === "ready" ? signals.data.l1_risk_exits : [];
  const l2 = signals.state === "ready" ? signals.data.l2_trade_opportunities : [];
  const l3 = signals.state === "ready" ? signals.data.l3_watchlist : [];

  const counts = useMemo(
    () => ({ risk: l1.length, plans: l2.length, watch: l3.length }),
    [l1.length, l2.length, l3.length],
  );

  const generateBrief = async () => {
    setGenerating(true);
    await loadBrief(true);
    setGenerating(false);
  };

  return (
    <div className="space-y-5">
      <PageHead
        title="提醒中心"
        subtitle="按处置紧急度分层。L2 只是规则触发的待复核计划，不是买入指令。"
        meta={
          signals.state === "ready" ? (
            <span className="text-label text-muted">
              规则评估 {signals.data.evaluated_count}/{signals.data.total_count} 只 ·{" "}
              {formatDateTime(signals.data.as_of) || "—"}
              {signals.data.account_equity != null
                ? ` · 账户权益 ${fmtMoney(signals.data.account_equity)}`
                : ""}
            </span>
          ) : null
        }
        action={
          <Button
            variant="secondary"
            size="sm"
            onClick={loadSignals}
            loading={signals.state === "loading"}
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            重新评估
          </Button>
        }
      />

      {signals.state === "error" ? (
        <Card>
          <ErrorBlock
            title="无法获取提醒"
            message={`${signals.error}${signals.code ? `（${signals.code}）` : ""}。此时不能认为「今日无风险提醒」。`}
            onRetry={loadSignals}
          />
        </Card>
      ) : null}

      {signals.state === "ready" && signals.data.failed_count > 0 ? (
        <Notice
          tone="warn"
          title={`${signals.data.failed_count} 只标的数据缺失，未参与本次评估`}
        >
          {signals.data.errors.map((e) => e.symbol).join("、")} 缺少有效行情或历史数据，
          下方结论不覆盖这些标的。
        </Notice>
      ) : null}

      <div role="tablist" aria-label="提醒分类" className="flex gap-1 border-b border-line">
        {TABS.map((t) => {
          const active = tab === t.id;
          const count =
            t.id === "risk" ? counts.risk : t.id === "plans" ? counts.plans : t.id === "watch" ? counts.watch : null;
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              role="tab"
              aria-selected={active}
              aria-controls={`panel-${t.id}`}
              id={`tab-${t.id}`}
              onClick={() => switchTab(t.id)}
              className={
                "flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-label font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus " +
                (active
                  ? "border-accent text-accent"
                  : "border-transparent text-muted hover:text-inkSoft")
              }
            >
              <Icon className="h-3.5 w-3.5" aria-hidden />
              {t.label}
              {count != null ? (
                <span className="num rounded-full bg-canvas px-1.5 text-micro text-muted">{count}</span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "risk" ? (
          <Card>
            <CardHeader
              title="L1 风险提醒"
              description="需要优先处理：止损条件、逻辑失效或持仓风险异常。"
            />
            {signals.state === "loading" ? <LoadingBlock label="正在评估风险条件…" rows={3} /> : null}
            {signals.state === "ready" ? (
              l1.length === 0 ? (
                <EmptyBlock
                  title="本次评估未触发 L1 风险提醒"
                  description={
                    signals.data.failed_count > 0
                      ? `但 ${signals.data.failed_count} 只标的数据缺失未参与评估，不构成「无风险」结论。`
                      : `已完整评估 ${signals.data.evaluated_count} 只标的。`
                  }
                />
              ) : (
                <ul className="divide-y divide-line border-t border-line">
                  {l1.map((item) => (
                    <SignalRow key={item.symbol} item={item} tone="negative" />
                  ))}
                </ul>
              )
            ) : null}
          </Card>
        ) : null}

        {tab === "plans" ? (
          <Card>
            <CardHeader
              title="L2 待复核交易计划"
              description="规则触发了入场条件。请人工核对价格、仓位与风险预算后再决定是否模拟下单。"
            />
            {signals.state === "loading" ? (
              <LoadingBlock label="正在按三维评分筛选候选…" rows={3} />
            ) : null}
            {signals.state === "ready" ? (
              l2.length === 0 ? (
                <EmptyBlock
                  title="本次评估没有标的满足 L2 条件"
                  description="这代表没有触发规则，不代表建议买入任何标的。可在「股票筛选」中放宽条件自行研究。"
                  action={
                    <Button href="/screener" size="sm" variant="secondary">
                      去筛选股票
                    </Button>
                  }
                />
              ) : (
                <ul className="divide-y divide-line border-t border-line">
                  {l2.map((item) => (
                    <SignalRow
                      key={item.symbol}
                      item={item}
                      tone="accent"
                      onOpenPlan={() => setActivePlan(item)}
                    />
                  ))}
                </ul>
              )
            ) : null}
          </Card>
        ) : null}

        {tab === "watch" ? (
          <Card>
            <CardHeader
              title="L3 观察池"
              description="评分或趋势发生变化，仅作跟踪，无需立即行动。"
            />
            {signals.state === "loading" ? <LoadingBlock label="读取观察池…" rows={3} /> : null}
            {signals.state === "ready" ? (
              l3.length === 0 ? (
                <EmptyBlock title="观察池为空" description="本次评估没有产生需要跟踪的变化。" />
              ) : (
                <ul className="divide-y divide-line border-t border-line">
                  {l3.map((item) => (
                    <SignalRow key={item.symbol} item={item} tone="neutral" />
                  ))}
                </ul>
              )
            ) : null}
          </Card>
        ) : null}

        {tab === "brief" ? (
          <Card>
            <CardHeader
              title="投研日报"
              description="每个美股交易日按规则生成并归档。仅展示已生成内容，不自动编造结论。"
              aside={
                <Button
                  variant="primary"
                  size="sm"
                  onClick={generateBrief}
                  loading={generating}
                >
                  <Sparkles className="h-3.5 w-3.5" aria-hidden />
                  生成本期日报
                </Button>
              }
            />
            {brief.state === "loading" ? <LoadingBlock label="读取日报…" rows={4} /> : null}
            {brief.state === "error" ? (
              <ErrorBlock title="日报读取失败" message={brief.error} onRetry={() => loadBrief(false)} />
            ) : null}
            {brief.state === "ready" ? (
              !brief.data.markdown ? (
                <EmptyBlock
                  title="今日日报尚未生成"
                  description={brief.data.message || "点击右上角「生成本期日报」按当前数据生成。"}
                />
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2 border-t border-line px-5 py-2.5 text-label text-muted">
                    <Badge tone="neutral">{brief.data.date || "日期未知"}</Badge>
                    <Badge tone={brief.data.status === "CACHED" ? "neutral" : "accent"}>
                      {brief.data.status === "CACHED" ? "已归档内容" : "本次生成"}
                    </Badge>
                    {(brief.data.failed_count ?? 0) > 0 ? (
                      <Badge tone="caution">{brief.data.failed_count} 只标的数据缺失</Badge>
                    ) : null}
                    {brief.data.generated_at ? (
                      <span className="ml-auto">生成于 {formatDateTime(brief.data.generated_at)}</span>
                    ) : null}
                  </div>
                  {(brief.data.failed_count ?? 0) > 0 && brief.data.data_note ? (
                    <div className="px-5 pt-3">
                      <Notice tone="warn" title="数据完整性提示">
                        {brief.data.data_note}
                      </Notice>
                    </div>
                  ) : null}
                  <div className="px-5 py-4">
                    <BriefMarkdown markdown={brief.data.markdown} />
                  </div>
                </>
              )
            ) : null}
          </Card>
        ) : null}
      </div>

      {activePlan?.trade_plan ? (
        <TradePlanModal
          plan={activePlan.trade_plan}
          open={!!activePlan}
          onClose={() => setActivePlan(null)}
          onExecuted={() => {
            loadSignals();
          }}
        />
      ) : null}
    </div>
  );
}

function SignalRow({
  item,
  tone,
  onOpenPlan,
}: {
  item: SignalItem;
  tone: "negative" | "accent" | "neutral";
  onOpenPlan?: () => void;
}) {
  const level = item.decision.level;
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={tone === "neutral" ? "neutral" : tone}>
              {level === "L1" ? "L1 风险" : level === "L2" ? "L2 待复核" : "L3 观察"}
            </Badge>
            <Link
              href={`/stock/${item.symbol}`}
              className="num text-lead font-semibold text-ink hover:text-accent"
            >
              {item.symbol}
            </Link>
            <span className="num text-label text-muted">{fmtMoney(item.price)}</span>
            <DeltaText value={item.change_percent} />
            {item.data_quality?.quote_quality ? (
              <QualityBadge quality={item.data_quality.quote_quality} asOf={item.price_as_of} />
            ) : null}
          </div>
          <div className="mt-1.5 text-label font-medium text-inkSoft">{item.decision.title}</div>
          <p className="mt-0.5 max-w-2xl text-label text-muted">{item.decision.rationale}</p>
          <div className="mt-1.5 flex flex-wrap gap-3 text-micro text-muted">
            <span>投资 {fmtNumber(item.scores.investment, 0)}</span>
            <span>时机 {fmtNumber(item.scores.timing, 0)}</span>
            <span>风险 {fmtNumber(item.scores.risk, 0)}</span>
            <span>综合 {fmtNumber(item.scores.composite, 0)}</span>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button href={`/stock/${item.symbol}`} size="sm" variant="secondary">
            查看研究
          </Button>
          {onOpenPlan && item.trade_plan ? (
            <Button size="sm" variant="primary" onClick={onOpenPlan}>
              复核计划
            </Button>
          ) : null}
          {level === "L1" ? (
            <Button href={`/stock/${item.symbol}`} size="sm" variant="secondary">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
              风险明细
            </Button>
          ) : null}
        </div>
      </div>
    </li>
  );
}
