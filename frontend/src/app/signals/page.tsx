"use client";

import { useCallback, useEffect, useState } from "react";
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
  Notice,
  PageHead,
  Pill,
  QualityBadge,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

/* 共享 CardHeader 现在的默认值已是 px-3 pt-3 pb-2。这里用 ! 覆盖只因本页密度更紧：
   把 pt-3 再压到 2.5（标题离卡片顶边只留 10px）。px/pb 与默认值一致，! 在这里冗余但无害。 */
const CARD_HEAD = "!px-3 !pb-2 !pt-2.5";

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

const LEVEL_LABEL: Record<SignalItem["decision"]["level"], string> = {
  L1: "L1 风险",
  L2: "L2 待复核",
  L3: "L3 观察",
};

const LEVEL_TONE: Record<SignalItem["decision"]["level"], "negative" | "caution" | "neutral"> = {
  L1: "negative",
  L2: "caution",
  L3: "neutral",
};

/* 后端 decision/matrix.py 的 action_required / urgency 是枚举 token。
   这里只做展示层的中文标注，映射表没命中时原样显示 token —— 宁可露出原始枚举，
   也不能因为「不认识」就把它藏起来。 */
const ACTION_LABEL: Record<string, string> = {
  REVIEW_REDUCE_OR_EXIT: "复核减仓或退出",
  REVIEW_EXIT_DEFENSIVE: "复核防御性退出",
  REVIEW_CANDIDATE: "复核候选计划",
  GENERATE_PLAN: "生成待复核计划",
  WATCH: "仅跟踪观察",
  HOLD_OR_OBSERVE: "持有或继续观察",
};

const URGENCY_LABEL: Record<string, string> = {
  IMMEDIATE: "立即",
  NEXT_SESSION: "下一交易时段",
  ACTIVE_SETUP: "近期可行动",
  ROUTINE: "常规",
  LOW: "低",
};

function labelOrRaw(map: Record<string, string>, raw?: string) {
  if (!raw) return "";
  return map[raw] ? `${map[raw]}（${raw}）` : raw;
}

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

  // 只有拿到真实评估结果时才显示计数；加载中/失败时显示 0 会被误读为「本次没有触发」。
  const counts =
    signals.state === "ready" ? { risk: l1.length, plans: l2.length, watch: l3.length } : null;

  const generateBrief = async () => {
    setGenerating(true);
    await loadBrief(true);
    setGenerating(false);
  };

  return (
    <div className="space-y-4">
      <PageHead
        title="提醒中心"
        subtitle="按处置紧急度分层。L2 只是规则触发的待复核计划，不是买入指令。"
        meta={
          signals.state === "ready" ? (
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-micro text-muted">
              <span>
                规则评估{" "}
                <span className="num text-inkSoft">
                  {signals.data.evaluated_count}/{signals.data.total_count}
                </span>{" "}
                只
              </span>
              <span className="text-mutedSoft">·</span>
              <span className="num">{formatDateTime(signals.data.as_of) || "—"}</span>
              {signals.data.account_equity != null ? (
                <>
                  <span className="text-mutedSoft">·</span>
                  <span>
                    账户权益 <span className="num text-inkSoft">{fmtMoney(signals.data.account_equity)}</span>
                  </span>
                </>
              ) : null}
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

      <div role="tablist" aria-label="提醒分类" className="flex flex-wrap items-center gap-0.5 border-b border-line">
        {TABS.map((t) => {
          const active = tab === t.id;
          const count =
            !counts ? null : t.id === "risk" ? counts.risk : t.id === "plans" ? counts.plans : t.id === "watch" ? counts.watch : null;
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              role="tab"
              aria-selected={active}
              aria-controls={active ? `panel-${t.id}` : undefined}
              id={`tab-${t.id}`}
              onClick={() => switchTab(t.id)}
              className={
                "-mb-px flex items-center gap-1 border-b-2 px-2.5 py-1.5 text-micro font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus " +
                (active
                  ? "border-accent text-accent"
                  : "border-transparent text-muted hover:text-inkSoft")
              }
            >
              <Icon className="h-3.5 w-3.5" aria-hidden />
              {t.label}
              {count != null ? (
                <span
                  className={
                    "num rounded-pill px-1.5 py-px text-nano " + (active ? "bg-accentSoft text-accent" : "bg-canvas text-muted")
                  }
                  aria-label={`${count} 条`}
                >
                  {count}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "risk" ? (
          <Card>
            <CardHeader className={CARD_HEAD}
              title="L1 风险提醒"
              description="需要优先处理：止损条件、逻辑失效或持仓风险异常。"
              aside={<Pill tone="negative">优先处置</Pill>}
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
                    <SignalRow key={item.symbol} item={item} />
                  ))}
                </ul>
              )
            ) : null}
          </Card>
        ) : null}

        {tab === "plans" ? (
          <Card>
            <CardHeader className={CARD_HEAD}
              title="L2 待复核交易计划"
              description="规则触发了入场条件。请人工核对价格、仓位与风险预算后再决定是否模拟下单。"
              aside={
                <span className="flex items-center gap-1">
                  <Pill tone="caution">待复核</Pill>
                  <span className="text-nano text-muted">非买入指令</span>
                </span>
              }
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
            <CardHeader className={CARD_HEAD}
              title="L3 观察池"
              description="评分或趋势发生变化，仅作跟踪，无需立即行动。"
              aside={<Pill tone="neutral">仅跟踪</Pill>}
            />
            {signals.state === "loading" ? <LoadingBlock label="读取观察池…" rows={3} /> : null}
            {signals.state === "ready" ? (
              l3.length === 0 ? (
                <EmptyBlock title="观察池为空" description="本次评估没有产生需要跟踪的变化。" />
              ) : (
                <ul className="divide-y divide-line border-t border-line">
                  {l3.map((item) => (
                    <SignalRow key={item.symbol} item={item} />
                  ))}
                </ul>
              )
            ) : null}
          </Card>
        ) : null}

        {tab === "brief" ? (
          <Card>
            <CardHeader className={CARD_HEAD}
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
                  <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-panelAlt px-3 py-2 text-micro text-muted">
                    <Badge tone="neutral">{brief.data.date || "日期未知"}</Badge>
                    <Pill tone={brief.data.status === "CACHED" ? "neutral" : "accent"}>
                      {brief.data.status === "CACHED" ? "已归档内容" : "本次生成"}
                    </Pill>
                    {(brief.data.failed_count ?? 0) > 0 ? (
                      <Pill tone="caution">{brief.data.failed_count} 只标的数据缺失</Pill>
                    ) : null}
                    {brief.data.generated_at ? (
                      <span className="num ml-auto">
                        生成于 {formatDateTime(brief.data.generated_at)}
                      </span>
                    ) : null}
                  </div>
                  {(brief.data.failed_count ?? 0) > 0 && brief.data.data_note ? (
                    <div className="px-3 pt-2.5">
                      <Notice tone="warn" title="数据完整性提示">
                        {brief.data.data_note}
                      </Notice>
                    </div>
                  ) : null}
                  <div className="px-3 py-3">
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
  onOpenPlan,
}: {
  item: SignalItem;
  onOpenPlan?: () => void;
}) {
  const level = item.decision.level;
  const [showDetail, setShowDetail] = useState(false);
  // 后端把报价标记为 UNAVAILABLE 时，价格与涨跌都不是真实读数，不能展示数字。
  const quoteOk = item.data_quality?.quote_quality !== "UNAVAILABLE";
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 px-3 py-1.5 hover:bg-panelAlt">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <Pill tone={LEVEL_TONE[level]}>{LEVEL_LABEL[level]}</Pill>
          <Link
            href={`/stock/${item.symbol}`}
            className="num text-body font-semibold leading-tight text-ink hover:text-accent"
          >
            {item.symbol}
          </Link>
          <span className="truncate text-micro text-muted">{item.name}</span>
          {item.data_quality?.quote_quality ? (
            <QualityBadge quality={item.data_quality.quote_quality} asOf={item.price_as_of} />
          ) : null}
        </div>
        <div className="mt-0.5 text-label font-medium text-inkSoft">{item.decision.title}</div>
        <p className="mt-0.5 max-w-3xl text-micro text-muted">{item.decision.rationale}</p>
        {level === "L1" ? (
          <div className="mt-1">
            <button
              type="button"
              onClick={() => setShowDetail((prev) => !prev)}
              aria-expanded={showDetail}
              aria-controls={showDetail ? `risk-detail-${item.symbol}` : undefined}
              className="inline-flex items-center gap-1 rounded-control px-1 py-0.5 text-nano font-medium text-negative hover:bg-negativeSoft"
            >
              <AlertTriangle className="h-3 w-3" aria-hidden />
              {showDetail ? "收起风险明细" : "风险明细"}
            </button>
            {showDetail ? (
              <dl
                id={`risk-detail-${item.symbol}`}
                className="mt-1 space-y-0.5 rounded-control border border-line bg-panelAlt px-2 py-1.5 text-micro"
              >
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">处置要求</dt>
                  <dd className="text-inkSoft">
                    {labelOrRaw(ACTION_LABEL, item.decision.action_required) || "后端未返回处置要求"}
                  </dd>
                </div>
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">紧急度</dt>
                  <dd className="text-inkSoft">
                    {labelOrRaw(URGENCY_LABEL, item.decision.urgency) || "未标注"}
                  </dd>
                </div>
                <div className="flex gap-2">
                  <dt className="shrink-0 text-muted">评估时间</dt>
                  <dd className="num text-inkSoft">{formatDateTime(item.decision.evaluated_at) || "—"}</dd>
                </div>
              </dl>
            ) : null}
          </div>
        ) : null}
        <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-micro text-muted">
          <span>
            投资 <span className="num text-inkSoft">{fmtNumber(item.scores.investment, 0)}</span>
          </span>
          <span>
            时机 <span className="num text-inkSoft">{fmtNumber(item.scores.timing, 0)}</span>
          </span>
          <span>
            风险 <span className="num text-inkSoft">{fmtNumber(item.scores.risk, 0)}</span>
          </span>
          <span>
            综合 <span className="num text-inkSoft">{fmtNumber(item.scores.composite, 0)}</span>
          </span>
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        <div className="flex items-baseline justify-end gap-2">
          {quoteOk ? (
            <>
              <span className="num text-body font-semibold text-ink">{fmtMoney(item.price)}</span>
              <DeltaText value={item.change_percent} />
            </>
          ) : (
            <span className="text-nano text-muted">价格不可用</span>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-1">
          <Button href={`/stock/${item.symbol}`} size="sm" variant="secondary">
            查看研究
          </Button>
          {onOpenPlan && item.trade_plan ? (
            <Button size="sm" variant="primary" onClick={onOpenPlan}>
              复核计划
            </Button>
          ) : null}
        </div>
      </div>
    </li>
  );
}
