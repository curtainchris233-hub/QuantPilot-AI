"use client";

/**
 * 07 个股详情 · 策略记录页签
 *
 * 保留原版个股页的「交易计划」能力（真实接口 `/api/engine/trade-plan`，需要登录后按账户权益算仓位），
 * 并把该标的的正式策略信号完整列出（与 05 信号中心同源）。交易计划不是 AI 研报结论，页面上明确写清。
 */

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, generateTradePlan, type TradePlan } from "@/lib/api";
import { useToast } from "@/components/motion";
import { Button, Card, CardHeader, EmptyBlock, Notice, Pill, QualityBadge, fmtMoney } from "@/components/ui";
import { fmtRiskReward } from "@/lib/format";
import TradePlanModal from "@/components/TradePlanModal";
import type { StockDetail } from "./useStockDetail";
import { StockSignalsCard } from "./StockSignalsCard";

const PLAN_STATUS_LABEL: Record<string, string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

function PlanRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-0.5">
      <dt className="text-muted">{label}</dt>
      <dd className="num shrink-0 text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

export function StockStrategyTab({
  detail,
  canAccessPrivate,
  viewerReady,
}: {
  detail: StockDetail;
  canAccessPrivate: boolean;
  viewerReady: boolean;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const { symbol, currency, quote } = detail;
  const [plan, setPlan] = useState<TradePlan | null>(null);
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planOpen, setPlanOpen] = useState(false);

  const priceAvailable = Boolean(quote.data && typeof quote.data.price === "number" && quote.data.price > 0);

  // 换标的立刻清空上一只票的计划，避免把旧价位当成本标的的计划。
  useEffect(() => {
    setPlan(null);
    setPlanError(null);
    setPlanOpen(false);
  }, [symbol]);

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/stock/${encodeURIComponent(symbol)}`)}`;

  const makePlan = useCallback(async () => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setPlanLoading(true);
    setPlanError(null);
    try {
      const result = await generateTradePlan(symbol);
      if ((result.symbol || "").toUpperCase() !== symbol) return;
      setPlan(result);
      if (result.status === "PENDING") {
        setPlanOpen(true);
      } else {
        toast({
          tone: "warn",
          title: "交易计划暂无法执行",
          description: result.reason || "下方已列出原因",
        });
      }
    } catch (error) {
      const err = error as ApiError;
      const message = `${err.message}${err.code ? `（${err.code}）` : ""}`;
      setPlanError(message);
      toast({ tone: "danger", title: "生成交易计划失败", description: message });
    } finally {
      setPlanLoading(false);
    }
  }, [canAccessPrivate, nextLoginUrl, router, symbol, toast, viewerReady]);

  const signals = detail.signals.data;
  const safePlan = priceAvailable ? plan : null;

  return (
    <div className="min-w-0 space-y-3">
      <StockSignalsCard
        symbol={symbol}
        items={signals?.items ?? []}
        loading={detail.signals.loading}
        error={detail.signals.error}
        formalCount={signals?.formalCount ?? 0}
        researchCount={signals?.researchCount ?? 0}
        limit={12}
        footer="full"
      />

      <Card className="min-w-0">
        <CardHeader
          className="!px-3.5 !pb-2 !pt-3"
          title="交易计划（按账户权益计算仓位与止损）"
          description="由固定风控规则生成，不是 AI 研报结论；行情不可用时直接说明原因，不填假价位。"
          aside={
            <Button variant="primary" size="sm" onClick={makePlan} loading={planLoading}>
              {plan ? "重新生成" : canAccessPrivate ? "生成交易计划" : "登录后生成"}
            </Button>
          }
        />

        {planError ? (
          <div className="border-t border-line px-3.5 py-2.5">
            <Notice tone="warn" title="无法生成交易计划">
              {planError}
            </Notice>
          </div>
        ) : null}

        {!safePlan ? (
          <div className="border-t border-line px-3.5 py-3">
            {plan && !priceAvailable ? (
              <Notice tone="danger" title="行情不可用，不展示计划价位">
                当前报价不可用，页面不再显示入场价、止损价与股数，以免被当成仍然有效的价位。
              </Notice>
            ) : (
              <EmptyBlock
                title={canAccessPrivate ? "尚未生成交易计划" : "登录后可结合账户权益生成交易计划"}
                description={
                  canAccessPrivate
                    ? "点击右上「生成交易计划」。缺少有效价格时系统会说明原因，不会填入假价格。"
                    : "访客可以完整浏览行情、K 线、评分与风险；登录后按模拟账户权益计算建议仓位与止损。"
                }
                action={
                  <Button variant="secondary" size="sm" onClick={makePlan} loading={planLoading}>
                    {canAccessPrivate ? "立即生成" : "登录解锁交易计划"}
                  </Button>
                }
              />
            )}
          </div>
        ) : (
          <div className="space-y-2 border-t border-line px-3.5 py-3">
            <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
              <Pill tone={safePlan.status === "PENDING" ? "accent" : "negative"}>
                {PLAN_STATUS_LABEL[safePlan.status] || safePlan.status}
              </Pill>
              <Pill tone="neutral">{safePlan.horizon}</Pill>
              <Pill tone="neutral">固定风控规则</Pill>
              {safePlan.price_quality ? (
                <QualityBadge quality={safePlan.price_quality} asOf={safePlan.price_as_of} />
              ) : null}
            </div>
            {safePlan.reason ? <Notice tone="warn">{safePlan.reason}</Notice> : null}
            {safePlan.status === "PENDING" ? (
              <>
                <dl className="grid gap-x-5 gap-y-1 text-label sm:grid-cols-2 xl:grid-cols-3">
                  <PlanRow label="入场参考价" value={fmtMoney(safePlan.entry_price, 2, currency)} />
                  <PlanRow label="止损价" value={fmtMoney(safePlan.stop_loss, 2, currency)} />
                  <PlanRow label="第一目标价" value={fmtMoney(safePlan.target_1, 2, currency)} />
                  <PlanRow label="第二目标价" value={fmtMoney(safePlan.target_2, 2, currency)} />
                  <PlanRow label="风险收益比" value={fmtRiskReward(safePlan.risk_reward_ratio)} />
                  <PlanRow
                    label="建议股数"
                    value={safePlan.suggested_shares == null ? "不可用" : `${safePlan.suggested_shares} 股`}
                  />
                  <PlanRow label="预计占用资金" value={fmtMoney(safePlan.estimated_allocation, 2, currency)} />
                  <PlanRow label="单笔风险预算" value={fmtMoney(safePlan.max_risk_dollars, 2, "USD")} />
                  <PlanRow label="账户权益" value={fmtMoney(safePlan.account_equity, 2, "USD")} />
                  <PlanRow label="可用现金" value={fmtMoney(safePlan.cash_available, 2, "USD")} />
                  <PlanRow label="计划有效期" value={safePlan.expiry_date || "不可用"} />
                </dl>
                {safePlan.thesis ? (
                  <Notice tone="info" title="计划说明（规则生成）">
                    {safePlan.thesis}
                  </Notice>
                ) : null}
                {safePlan.invalidation_condition ? (
                  <Notice tone="warn" title="失效条件">
                    {safePlan.invalidation_condition}
                  </Notice>
                ) : null}
                <div>
                  <Button variant="primary" size="sm" onClick={() => setPlanOpen(true)}>
                    复核并模拟下单
                  </Button>
                </div>
              </>
            ) : (
              <p className="text-micro text-muted">
                当前计划状态为「{PLAN_STATUS_LABEL[safePlan.status] || safePlan.status}」，没有可执行的股数与价位，
                因此不提供下单入口。
              </p>
            )}
          </div>
        )}
      </Card>

      <TradePlanModal
        plan={safePlan}
        open={Boolean(safePlan && planOpen)}
        onClose={() => setPlanOpen(false)}
        onExecuted={() => void detail.refreshAll()}
      />
    </div>
  );
}
