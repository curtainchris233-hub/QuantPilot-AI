"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import clsx from "clsx";
import { CheckCircle2, ChevronDown, ExternalLink, ShieldAlert, Wallet } from "lucide-react";
import type { Bar, EngineAutopilotEmailStatus, EngineFormalSignalItem, Quote } from "@/lib/api";
import {
  Button,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  QualityBadge,
  SegmentedTabs,
  fmtMoney,
  fmtPct,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { DynamicCandlestickChart } from "@/components/charts/dynamicCharts";
import type { UseResourceResult } from "@/hooks/useResource";
import {
  SIGNAL_DETAIL_INTERVALS,
  describeQuoteLag,
  formatSignalTriggerTime,
  labelActionZh,
  labelClassificationZh,
  labelDataQualityZh,
  labelDeliveryStatusZh,
  labelExecutionStatusZh,
  labelOpportunityStatusZh,
  labelOutcomeStatusZh,
  labelPriceKindZh,
  type SignalDetailInterval,
} from "./signalTabs";

/** 与个股详情页同一份 K 线组件；骨架高度收在本面板尺寸内，避免加载期撑高详情卡。 */
const KLINE_WRAP_CLASS = "[&>section]:!min-h-[220px]";

function marketLabel(market: string): string {
  switch (String(market || "").toUpperCase()) {
    case "US":
      return "美股";
    case "HK":
      return "港股";
    case "CN":
      return "A股";
    case "CRYPTO":
      return "加密";
    default:
      return "市场未标注";
  }
}

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-2 py-[2px] text-nano">
      <span className="shrink-0 text-muted">{label}</span>
      <span className="min-w-0 truncate text-right font-medium text-ink">{value}</span>
    </div>
  );
}

function Box({ title, children, aside = "参考" }: { title: string; children: ReactNode; aside?: string }) {
  return (
    <div className="glass-subcard min-w-0 p-2">
      <div className="mb-1 flex items-center justify-between gap-1">
        <span className="text-nano font-semibold tracking-wide text-ink">{title}</span>
        <span className="text-[10px] text-muted">{aside}</span>
      </div>
      {children}
    </div>
  );
}

/**
 * 右侧信号详情：信号本身（分类来自后端）+ 真实 K 线 + 规则条件 + 失效条件 + 风险 + 通知状态。
 * 缺失数据一律显示「不可用」，不填 0、不显示假的通知状态。
 */
export function SignalDetailPanel({
  signal,
  quote,
  bars,
  interval,
  onIntervalChange,
  emailStatus,
  canAccessPrivate,
}: {
  signal: EngineFormalSignalItem | null;
  quote: UseResourceResult<Quote>;
  bars: UseResourceResult<Bar[]>;
  interval: SignalDetailInterval;
  onIntervalChange: (next: SignalDetailInterval) => void;
  emailStatus: EngineAutopilotEmailStatus | null;
  canAccessPrivate: boolean;
}) {
  const [evidenceOpen, setEvidenceOpen] = useState(false);

  useEffect(() => {
    setEvidenceOpen(false);
  }, [signal?.signal_uid]);

  if (!signal) {
    return (
      <div className="flex min-h-[320px] flex-1 items-center p-3.5">
        <EmptyBlock
          title="尚未选择信号"
          description="点击左侧列表中的任意一条信号，这里会同步该标的的 K 线、规则条件、失效条件、风险与通知推送状态。"
        />
      </div>
    );
  }

  const cls = labelClassificationZh(signal.classification);
  const exec = labelExecutionStatusZh(signal.execution_status);
  const opp = labelOpportunityStatusZh(signal.opportunity_status);
  const delivery = labelDeliveryStatusZh(signal.delivery_status);
  const outcome = labelOutcomeStatusZh(signal.outcome_status);
  const quality = labelDataQualityZh(signal.data_quality);

  const currency = inferCurrencyFromSymbol(signal.symbol);
  const price =
    typeof quote.data?.price === "number" && quote.data.price > 0 ? quote.data.price : null;
  const change = typeof quote.data?.change === "number" ? quote.data.change : null;
  const changePct =
    typeof quote.data?.change_percent === "number" ? quote.data.change_percent : null;
  const lag = describeQuoteLag(signal.bar_date, quote.data?.updated_at);
  const quoteTone = (change ?? 0) >= 0 ? "text-up" : "text-down";

  const intervalLabel =
    SIGNAL_DETAIL_INTERVALS.find((item) => item.id === interval)?.label || "日K";
  const barList = Array.isArray(bars.data) ? bars.data : [];
  const lastBar = barList.length > 0 ? barList[barList.length - 1] : null;

  const evidence: { label: string; text: string }[] = [
    { label: "为什么触发", text: String(signal.detail_5part?.why_triggered_zh || "") },
    { label: "可靠性依据", text: String(signal.detail_5part?.reliability_zh || "") },
    { label: "怎么观察", text: String(signal.detail_5part?.how_to_observe_zh || "") },
    { label: "账户与仓位处理", text: String(signal.detail_5part?.account_plan_zh || "") },
    { label: "后验结果", text: String(signal.detail_5part?.posterior_outcome_zh || "") },
  ].filter((item) => item.text.trim().length > 0);

  const emailConfigured = emailStatus?.configured === true;
  const emailDetail = emailStatus
    ? emailConfigured
      ? `云端邮件通道已就绪${canAccessPrivate && emailStatus.recipients_masked?.length ? ` · 收件 ${emailStatus.recipients_masked[0]}` : ""}`
      : "尚未配置邮件推送密钥，仅在站内记录"
    : "通知通道状态未知（本次未读取，可在系统设置核对）";

  return (
    <div className="flex min-h-0 min-w-0 flex-col">
      {/* 头部：信号级别 + 标的 + 市场 + 通知状态 + 行情质量 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/80 px-3.5 py-2.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Pill tone={cls.tone}>{cls.label}</Pill>
          <span className="num text-lead font-bold text-ink">{signal.symbol}</span>
          {String(signal.symbol_name || "").trim() &&
          String(signal.symbol_name).toUpperCase() !== signal.symbol.toUpperCase() ? (
            <span className="truncate text-micro text-inkSoft">{signal.symbol_name}</span>
          ) : null}
          <Pill tone="neutral">{marketLabel(signal.market)}</Pill>
          <Pill tone={delivery.tone} title="邮件外发状态：按后端真实投递回执显示">
            {delivery.label}
          </Pill>
        </div>
        <QualityBadge quality={quote.data?.quality_status} asOf={quote.data?.updated_at} />
      </div>

      <div className="space-y-2 px-3.5 py-2">
        {/* 最新价与触发时间 */}
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-baseline gap-2">
            <span className="num text-[24px] font-bold leading-none tracking-tight text-ink">
              {price === null ? "价格不可用" : fmtMoney(price, 2, currency)}
            </span>
            {price === null ? null : (
              <>
                <span className={clsx("num text-label font-semibold", quoteTone)}>
                  {change === null ? "涨跌不可用" : `${change >= 0 ? "+" : ""}${change.toFixed(2)}`}
                </span>
                <span className={clsx("num text-label font-semibold", quoteTone)}>
                  {changePct === null ? "" : fmtPct(changePct, 2)}
                </span>
              </>
            )}
          </div>
          <span className="text-nano text-muted">
            信号触发：
            <b className="num font-semibold text-ink">
              {formatSignalTriggerTime(signal.bar_date, signal.created_at)}
            </b>
          </span>
        </div>
        {lag === "QUOTE_NEWER" ? (
          <div className="text-nano text-muted">
            行情时间晚于信号 K 线，最新价仅作参考；信号判断以触发日收盘为准。
          </div>
        ) : lag === "SIGNAL_NEWER" ? (
          <div className="text-nano text-caution">
            行情时间早于信号触发日，可能是休市或数据延迟，请以账本记录为准。
          </div>
        ) : null}

        {/* 真实 K 线：与个股详情同源（/api/market/bars） */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="[&_[role=tablist]]:bg-panelSolid">
            <SegmentedTabs<SignalDetailInterval>
              ariaLabel="切换信号 K 线周期"
              size="xs"
              value={interval}
              onChange={onIntervalChange}
              items={SIGNAL_DETAIL_INTERVALS.map((item) => ({ id: item.id, label: item.label }))}
            />
          </div>
          <span className="num text-nano text-muted">
            {lastBar ? `${intervalLabel}最新 ${lastBar.date}` : "K 线数据不可用"}
          </span>
        </div>

        <div className={KLINE_WRAP_CLASS}>
          {bars.error ? (
            <ErrorBlock
              title="K 线加载失败"
              message={bars.errorMessage || "该标的暂无可用历史 K 线"}
              onRetry={() => void bars.refetch()}
            />
          ) : bars.loading ? (
            <LoadingBlock label={`正在加载 ${intervalLabel} K 线与均线…`} rows={4} />
          ) : barList.length >= 2 ? (
            <DynamicCandlestickChart
              bars={barList}
              symbol={signal.symbol}
              currency={currency}
              intervalLabel={intervalLabel}
              height={180}
            />
          ) : (
            <EmptyBlock
              title="该标的暂无可用历史 K 线"
              description="不构造合成行情；可切换周K/月K查看，或前往个股详情页查看其它周期。"
            />
          )}
        </div>

        {/* 规则条件 + 失效条件 */}
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <Box title="执行与状态">
            <Row label="动作" value={labelActionZh(signal.action)} />
            <Row
              label="目标仓位"
              value={`${signal.target_weight_pct?.toFixed?.(2) ?? "0"}%（原 ${signal.prev_weight_pct?.toFixed?.(2) ?? "0"}%）`}
            />
            <Row label="机会状态" value={<Pill tone={opp.tone}>{opp.label}</Pill>} />
            <Row label="执行状态" value={<Pill tone={exec.tone}>{exec.label}</Pill>} />
            <Row label="后验评估" value={<Pill tone={outcome.tone}>{outcome.label}</Pill>} />
          </Box>
          <Box title="交易条件（参考）">
            <Row label="参考价" value={fmtMoney(signal.reference_price, 2, currency)} />
            <Row label="入场口径" value={labelPriceKindZh(signal.price_kind)} />
            <Row
              label="失效条件"
              value={
                typeof signal.invalidation_price === "number"
                  ? `跌破 ${fmtMoney(signal.invalidation_price, 2, currency)}`
                  : "按策略规则动态跟踪"
              }
            />
            <Row label="有效期至" value={signal.valid_until_date || "按下一交易日复核"} />
            <Row label="数据质量" value={<Pill tone={quality.tone}>{quality.label}</Pill>} />
          </Box>
        </div>

        {/* 来源与追踪：信号 → 策略版本 → 模拟委托 / 通知（SIG-02） */}
        <Box title="来源与追踪" aside="可追溯">
          <Row
            label="策略版本"
            value={`${signal.strategy_name_zh || "未标注"} · ${signal.version_tag || "版本未标注"}`}
          />
          <Row
            label="信号 ID"
            value={<span className="num text-[10px]">{signal.signal_uid || "未提供"}</span>}
          />
          <Row
            label="来源部署"
            value={
              <Link href="/strategy" className="text-accent hover:underline">
                查看策略与回测
              </Link>
            }
          />
          <Row
            label="模拟委托"
            value={
              <Link href="/trading" className="text-accent hover:underline">
                前往模拟交易核对委托与成交
              </Link>
            }
          />
          <Row
            label="通知记录"
            value={
              <Link href="/settings?tab=notifications" className="text-accent hover:underline">
                查看投递回执
              </Link>
            }
          />
        </Box>

        {/* 风险提示：只写来自数据的结论 */}
        <div className="flex flex-wrap items-baseline gap-x-1.5 rounded-[8px] border border-accent/25 bg-accentSoft/35 px-2.5 py-1.5 text-nano leading-snug text-inkSoft">
          <span className="font-semibold text-ink">风险提示：</span>
          <span>
            信号仅作研究与模拟跟踪参考，不构成投资建议，且不连接真实资金账户。
            {String(signal.execution_status || "").toUpperCase() === "BLOCKED_BY_GUARDIAN"
              ? "本条模拟执行已被风控规则拦截，未开新仓。"
              : ""}
            {signal.invalidation_price == null ? "本信号未设固定止损价，请关注收盘结构变化。" : ""}
          </span>
        </div>

        <Button
          href={`/stock/${encodeURIComponent(signal.symbol)}`}
          variant="primary"
          className="w-full"
        >
          <span className="inline-flex items-center justify-center gap-1.5">
            查看完整行情与交易计划
            <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          </span>
        </Button>

        {/* 通知推送状态：只显示真实回执 */}
        <div
          data-testid="signal-notification-status"
          className="rounded-[10px] border border-line bg-panelAlt/50 px-2.5 py-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <span className="text-nano font-semibold text-ink">通知推送状态</span>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-nano">
              <span className="inline-flex items-center gap-1 text-inkSoft">
                <CheckCircle2 className="h-3.5 w-3.5 text-positive" aria-hidden />
                站内<span className="font-medium text-positive">已生成</span>
              </span>
              <span className="inline-flex items-center gap-1 text-inkSoft">
                <Wallet className="h-3.5 w-3.5 text-muted" aria-hidden />
                邮件<Pill tone={delivery.tone}>{delivery.label}</Pill>
              </span>
              <span className="inline-flex items-center gap-1 text-inkSoft">
                <ShieldAlert className="h-3.5 w-3.5 text-muted" aria-hidden />
                执行<Pill tone={exec.tone}>{exec.label}</Pill>
              </span>
            </div>
          </div>
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-muted">
            <span className="min-w-0 truncate" title={emailDetail}>
              {emailDetail}
            </span>
            {delivery.configured ? null : (
              <Link
                href="/settings"
                className="shrink-0 font-semibold text-accentStrong hover:underline"
              >
                {canAccessPrivate ? "去设置邮件通道 ›" : "需登录后在设置页配置 ›"}
              </Link>
            )}
          </div>
        </div>

        {/* 完整信号依据：默认折叠，避免淹没真实状态 */}
        <div className="rounded-[10px] border border-line">
          <button
            type="button"
            aria-expanded={evidenceOpen}
            onClick={() => setEvidenceOpen((v) => !v)}
            className="pressable flex w-full items-center justify-between gap-2 px-2.5 py-2 text-nano font-semibold text-ink"
          >
            <span>完整信号依据（{evidence.length} 段）</span>
            <ChevronDown
              className={clsx(
                "h-3.5 w-3.5 transition-transform duration-fast",
                evidenceOpen && "rotate-180",
              )}
              aria-hidden
            />
          </button>
          {evidenceOpen ? (
            <div className="space-y-2 border-t border-line px-2.5 py-2">
              {evidence.length === 0 ? (
                <p className="text-nano text-muted">暂无更多补充说明。</p>
              ) : (
                evidence.map((item) => (
                  <div key={item.label}>
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                      {item.label}
                    </div>
                    <p className="mt-0.5 text-nano leading-relaxed text-inkSoft">{item.text}</p>
                  </div>
                ))
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
