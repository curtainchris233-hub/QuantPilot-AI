"use client";

/**
 * 07 个股详情 · 评分口径与数据溯源（财务数据页签底部）
 *
 * 与旧版个股页完全一致的披露口径，只是搬到了页签里：
 * 每项实测输入、缺失项、经验代理项与假设全部列出，方便核对「这个分数凭什么」。
 */

import { Card, CardHeader, Pill, fmtNumber, formatDateTime } from "@/components/ui";
import { labelMetricKey } from "@/lib/format";
import type { ScoreProvenance, ScoreResult } from "@/lib/api";

function formatMethodLabel(method?: string | null): string {
  if (!method) return "未标明";
  if (method === "measured_v2") return "内置综合评分体系";
  if (method === "heuristic_v1" || method === "heuristic") return "经验代理口径";
  if (method === "unavailable") return "数据缺失停算";
  return "综合评估口径";
}

function statusLabel(status?: string) {
  if (status === "OK") return "数据完整";
  if (status === "PARTIAL" || status === "PARTIAL_INPUTS") return "数据部分缺失";
  if (status === "STALE_INPUT") return "使用缓存行情";
  if (status === "UNAVAILABLE") return "无法计算";
  return "状态未知";
}

function statusTone(status?: string): "positive" | "caution" | "negative" | "neutral" {
  if (status === "OK") return "positive";
  if (status === "PARTIAL" || status === "STALE_INPUT" || status === "PARTIAL_INPUTS") return "caution";
  if (status === "UNAVAILABLE") return "negative";
  return "neutral";
}

function ProvenanceBlock({ title, provenance }: { title: string; provenance?: ScoreProvenance | null }) {
  if (!provenance) {
    return (
      <div className="rounded-control border border-line bg-panelAlt px-2.5 py-1.5 text-micro text-muted">
        {title}：后端未返回该模块的来源说明。
      </div>
    );
  }
  const measuredInputs = provenance.measured_inputs || {};
  const heuristic = provenance.heuristic_components || [];
  const unavailable = provenance.unavailable_inputs || [];
  const assumptions = provenance.assumptions || [];
  return (
    <div className="rounded-control border border-line bg-panelAlt px-2.5 py-2 text-micro">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-ink">{title}</span>
        <span className="num text-nano text-muted">口径 {formatMethodLabel(provenance.method)}</span>
      </div>
      {provenance.limitations ? <p className="mt-1 text-inkSoft">{provenance.limitations}</p> : null}
      <div className="mt-1.5 space-y-1">
        {Object.keys(measuredInputs).length > 0 ? (
          <div>
            <span className="text-muted">实测输入：</span>
            <span className="num text-inkSoft">
              {Object.entries(measuredInputs)
                .map(([k, v]) => `${labelMetricKey(k)} ${v == null ? "不可用" : v}`)
                .join(" · ")}
            </span>
          </div>
        ) : null}
        {heuristic.length > 0 ? (
          <div>
            <span className="text-muted">经验代理项：</span>
            <span className="text-caution">{heuristic.join("、")}</span>
          </div>
        ) : null}
        {unavailable.length > 0 ? (
          <div>
            <span className="text-muted">缺失项：</span>
            <span className="text-muted">{unavailable.map((u) => labelMetricKey(u)).join("、")}</span>
          </div>
        ) : null}
        {assumptions.length > 0 ? (
          <div>
            <span className="text-muted">假设：</span>
            <span className="text-muted">{assumptions.join("；")}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

const COMPONENT_LABEL: Record<string, string> = {
  quality: "基本面质量",
  profitability: "盈利能力",
  growth: "成长性",
  health: "财务健康",
  valuation: "估值合理性",
  cash_flow: "现金流质量",
  trend: "趋势",
  ma_alignment: "均线排列",
  rsi_macd: "RSI / MACD",
  volume_surge: "成交量变化",
  breakout: "突破与回踩",
  momentum: "动量与相对强弱",
  rsi: "RSI",
  macd: "MACD",
  volume: "成交量",
  volatility: "波动率风险",
  max_drawdown: "最大回撤风险",
  valuation_risk: "估值风险",
  event_risk: "事件风险",
  systemic_risk: "大盘系统性风险",
  relative_strength: "相对强弱",
};

function Breakdown({
  title,
  data,
  method,
}: {
  title: string;
  data?: Record<string, number>;
  method?: string;
}) {
  const entries = Object.entries(data || {});
  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-2 border-b border-line pb-1">
        <span className="text-label font-semibold text-ink">{title}</span>
        {method ? <span className="num text-nano text-muted">{formatMethodLabel(method)}</span> : null}
      </div>
      {entries.length === 0 ? (
        <p className="text-micro text-muted">无明细</p>
      ) : (
        <ul className="space-y-0.5">
          {entries.map(([k, v]) => (
            <li key={k} className="flex items-baseline justify-between gap-2 text-micro">
              <span className="truncate text-muted">{COMPONENT_LABEL[k] || k}</span>
              <span className="num shrink-0 text-right text-ink">{fmtNumber(v, 1)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function StockScoreProvenanceCard({ score }: { score: ScoreResult | null }) {
  const unavailable = score?.data_quality?.score_status === "UNAVAILABLE";
  return (
    <Card className="min-w-0">
      <CardHeader
        className="!px-3.5 !pb-2 !pt-3"
        title="评分口径与数据溯源"
        description="严格披露每项实测输入、缺失项与模型限制；评分不可用时整块不显示数字。"
        aside={
          <Pill tone={statusTone(score?.data_quality?.score_status)}>
            {statusLabel(score?.data_quality?.score_status)}
          </Pill>
        }
      />
      {!score ? (
        <p className="border-t border-line px-3.5 py-3 text-micro text-muted">评分不可用，无口径可披露。</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
            <StatCell
              label="综合评分"
              value={unavailable ? "不可用" : fmtNumber(score.composite_score, 1)}
              sub="投资与时机加权后按风险扣减"
            />
            <StatCell
              label="价格时间"
              value={formatDateTime(score.price_as_of) || "不可用"}
              sub={`行情质量 ${score.data_quality?.quote_quality || "未知"}`}
            />
            <StatCell
              label="历史K线"
              value={
                score.data_quality?.bars_count == null ? "不可用" : `${score.data_quality.bars_count} 根`
              }
              sub="用于时机与波动率计算"
            />
            <StatCell
              label="VIX 恐慌指数"
              value={score.data_quality?.vix_level == null ? "不可用" : fmtNumber(score.data_quality.vix_level, 1)}
              sub={score.data_quality?.vix_available ? "真实指数读数" : "未取到，使用中性假设"}
            />
          </div>
          <div className="space-y-2 px-3.5 py-3">
            <ProvenanceBlock title="投资价值评分" provenance={score.provenance?.investment} />
            <ProvenanceBlock title="交易时机评分" provenance={score.provenance?.timing} />
            <ProvenanceBlock title="风险评分" provenance={score.provenance?.risk} />
          </div>
        </>
      )}
    </Card>
  );
}

function StatCell({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="bg-panel px-2.5 py-1.5">
      <div className="text-nano text-muted">{label}</div>
      <div className="num mt-0.5 text-lead font-semibold leading-tight tabular-nums text-ink">{value}</div>
      {sub ? <div className="mt-0.5 text-nano text-muted">{sub}</div> : null}
    </div>
  );
}

export function StockScoreBreakdownCard({
  score,
  dimensions = ["investment", "timing", "risk"],
  title = "分项数值明细",
  description = "按实际评分方法（实测因子 / 经验代理）标注口径。",
}: {
  score: ScoreResult | null;
  dimensions?: ("investment" | "timing" | "risk")[];
  title?: string;
  description?: string;
}) {
  const unavailable = score?.data_quality?.score_status === "UNAVAILABLE";
  const labels: Record<"investment" | "timing" | "risk", string> = {
    investment: "投资价值",
    timing: "交易时机",
    risk: "风险",
  };
  return (
    <Card className="min-w-0">
      <CardHeader className="!px-3.5 !pb-2 !pt-3" title={title} description={description} />
      {!score || unavailable ? (
        <p className="border-t border-line px-3.5 py-3 text-micro text-muted">
          评分整体不可用，因此不展示任何分项数值。
        </p>
      ) : (
        <div className="grid gap-3 border-t border-line px-3.5 py-3 sm:grid-cols-3">
          {dimensions.map((dim) => (
            <Breakdown
              key={dim}
              title={labels[dim]}
              data={score.breakdown?.[dim]}
              method={score.provenance?.[dim]?.method}
            />
          ))}
        </div>
      )}
    </Card>
  );
}
