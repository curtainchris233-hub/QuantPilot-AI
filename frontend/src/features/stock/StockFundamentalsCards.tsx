"use client";

/**
 * 07 个股详情 · 「关键基本面」与财务卡片
 *
 * 数据全部来自 `/api/market/fundamentals/{symbol}`（与 01 选股雷达、03 投研分析同一个财务快照接口）：
 * - 营业收入 / 净利润 / 经营现金流的「同比」用后端 `revenue_growth_yoy` / `earnings_growth_yoy`；
 * - 毛利率同比 = 后端未提供 → 显示「不可用」，不用绝对值凑成同比；
 * - 分季度营业收入序列 = 后端不提供 → 卡片保留位置并说明原因，不画假柱形。
 */

import clsx from "clsx";
import { BarChart3, Info } from "lucide-react";
import { Card, CardHeader, EmptyBlock, LoadingBlock, Pill, fmtCompact } from "@/components/ui";
import { formatPe } from "@/lib/financialSemantics";
import type { StockFundamentals } from "./useStockDetail";
import {
  currencyUnitZh,
  fmtGrowthPct,
  fmtRatioPct,
  fmtYi,
  growthTone,
  qualityLabel,
  qualityTone,
} from "./stockHelpers";

type Row = { label: string; value: string; yoy: string; yoyNote?: string; hint?: string };

function fundamentalsRows(data: StockFundamentals | null): Row[] {
  const currency = data?.financial_currency || data?.currency || "USD";
  return [
    {
      label: "营业收入",
      value: fmtYi(data?.total_revenue, currency),
      yoy: fmtGrowthPct(data?.revenue_growth_yoy),
      hint: "后端「营业总收入（最近一期 TTM）」与「营业收入同比」",
    },
    {
      label: "毛利率",
      value: fmtRatioPct(data?.gross_margin),
      yoy: "不可用",
      yoyNote: "后端未提供毛利率同比（百分点）",
      hint: "后端 gross_margin",
    },
    {
      label: "净利润",
      value: fmtYi(data?.net_income, currency),
      yoy: fmtGrowthPct(data?.earnings_growth_yoy),
      hint: "后端 net_income 与 earnings_growth_yoy",
    },
    {
      label: "经营现金流",
      value: fmtYi(data?.operating_cash_flow, currency),
      yoy: "不可用",
      yoyNote: "后端未提供经营现金流同比",
      hint: "后端 operating_cash_flow",
    },
  ];
}

function YahooValue({ value }: { value: string }) {
  if (value === "不可用") return <span className="num text-muted">不可用</span>;
  return <span className="num text-ink">{value}</span>;
}

function YoyValue({ value, note }: { value: string; note?: string }) {
  if (value === "不可用") {
    return (
      <span className="num text-muted" title={note}>
        不可用
      </span>
    );
  }
  const tone = growthTone(Number.parseFloat(value.replace(/[+%]/g, "")));
  return (
    <span className={clsx("num font-medium", tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-ink")}>
      {value}
    </span>
  );
}

export function StockFundamentalsCard({ fundamentals }: { fundamentals: StockFundamentals | null }) {
  const rows = fundamentalsRows(fundamentals);
  const provision = (fundamentals?.provenance || {}) as Record<string, unknown>;
  const quality = typeof provision.quality_status === "string" ? provision.quality_status : null;
  const source = typeof provision.source === "string" ? provision.source : null;

  return (
    <section data-design-region="关键基本面" className="glass-card flex min-w-0 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pt-2.5">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">关键基本面（最新财年 TTM）</h2>
          <Pill tone={qualityTone(quality)} title={source ? `财务数据来源 ${source}` : "后端未标注来源"}>
            {quality ? qualityLabel(quality) : "质量未标注"}
          </Pill>
        </div>
        <span
          className="text-nano text-muted"
          title={`数据可用时间 ${fundamentals?.available_at_utc?.slice(0, 10) || "不可用"}；来源 ${source || "后端未标注"}`}
        >
          财务币种 {fundamentals?.financial_currency || fundamentals?.currency || "不可用"}
        </span>
      </div>

      {!fundamentals ? (
        <div className="px-3.5 pb-3 pt-2">
          <p className="text-micro text-muted">财务快照不可用，本卡不显示任何估值或利润数字。</p>
        </div>
      ) : (
        <div className="px-3.5 pb-2.5 pt-1.5">
          <table className="w-full border-collapse text-micro">
            <thead>
              <tr className="text-nano text-muted">
                <th scope="col" className="pb-1 text-left font-medium">
                  指标
                </th>
                <th scope="col" className="pb-1 text-right font-medium">
                  数值
                </th>
                <th scope="col" className="pb-1 text-right font-medium">
                  同比
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.label} title={row.hint} className="border-t border-line/60">
                  <th scope="row" className="py-[4px] text-left font-normal text-inkSoft">
                    {row.label}
                  </th>
                  <td className="py-[4px] text-right">
                    <YahooValue value={row.value} />
                  </td>
                  <td className="py-[4px] text-right">
                    <YoyValue value={row.yoy} note={row.yoyNote} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

        </div>
      )}
    </section>
  );
}

/** 分季度营业收入：后端只有 TTM 快照，没有分季度序列 —— 如实说明，不画假柱子。 */
export function StockQuarterlyRevenueCard({
  fundamentals,
  unavailableReason,
}: {
  fundamentals: StockFundamentals | null;
  unavailableReason: string | null;
}) {
  const currency = fundamentals?.financial_currency || fundamentals?.currency || "USD";
  return (
    <section className="glass-card flex min-w-0 flex-col">
      <CardHeader
        className="!px-3.5 !pb-1.5 !pt-3"
        title={`季度营业收入（亿${currencyUnitZh(currency)}）`}
        accentBar={false}
        aside={<Pill tone="neutral">分季度序列不可用</Pill>}
      />
      <div className="flex flex-1 flex-col px-3.5 pb-3">
        {fundamentals ? (
          <div className="flex flex-1 flex-col justify-between gap-2">
            <div className="rounded-subcard border border-dashed border-line bg-panelAlt/60 px-3 py-2.5">
              <div className="flex items-center gap-1.5 text-micro font-medium text-ink">
                <Info className="h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                后端不提供分季度营业收入序列
              </div>
              <p className="mt-1 text-nano leading-relaxed text-muted">
                财务接口只返回最近一期 TTM 快照，没有 FY24 Q4–FY25 Q4 这类单季数据；为避免编造柱形，这里留空。
                需要季度趋势请以原始财报为准。
              </p>
            </div>
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-micro">
              <div className="min-w-0">
                <dt className="text-nano text-muted">最近一期营业收入（TTM）</dt>
                <dd className="num mt-0.5 truncate font-semibold text-ink">
                  {fmtYi(fundamentals.total_revenue, currency)}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-nano text-muted">营收同比（后端口径）</dt>
                <dd className="num mt-0.5 truncate font-semibold text-ink">
                  {fmtGrowthPct(fundamentals.revenue_growth_yoy)}
                </dd>
              </div>
            </dl>
          </div>
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-1 py-6 text-center">
            <BarChart3 className="h-5 w-5 text-muted" aria-hidden />
            <p className="text-micro text-muted">不可用</p>
            <p className="max-w-[240px] text-nano text-muted">
              {unavailableReason || "财务快照不可用，因此没有季度收入可展示"}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

/* ----------------------------- 财务数据页签 ---------------------------- */

type SnapshotField = {
  label: string;
  value: string;
  hint?: string;
};

type SnapshotGroup = { title: string; fields: SnapshotField[] };

function ratio(data: StockFundamentals | null, getter: (d: StockFundamentals) => number | null | undefined): string {
  if (!data) return "不可用";
  const raw = getter(data);
  if (typeof raw !== "number" || !Number.isFinite(raw)) return "不可用";
  return fmtRatioPct(raw);
}

function money(data: StockFundamentals | null, getter: (d: StockFundamentals) => number | null | undefined): string {
  if (!data) return "不可用";
  const raw = getter(data);
  if (typeof raw !== "number" || !Number.isFinite(raw)) return "不可用";
  return fmtCompact(raw, data.financial_currency || data.currency);
}

function multiple(data: StockFundamentals | null, getter: (d: StockFundamentals) => number | null | undefined, digits = 2): string {
  if (!data) return "不可用";
  const raw = getter(data);
  if (typeof raw !== "number" || !Number.isFinite(raw)) return "不可用";
  return raw.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** 完整财务快照：只有后端真的返回了才会出现数字，缺一项就是「不可用」。 */
export function StockFinanceSnapshotCard({ fundamentals }: { fundamentals: StockFundamentals | null }) {
  const groups: SnapshotGroup[] = [
    {
      title: "规模与估值",
      fields: [
        { label: "总市值", value: money(fundamentals, (d) => d.market_cap), hint: "后端 market_cap" },
        {
          label: "市盈率（TTM）",
          value: formatPe(fundamentals?.pe_ttm, fundamentals?.net_income, fundamentals?.asset_class),
          hint: "亏损或零利润时 PE 不适用",
        },
        {
          label: "前瞻市盈率",
          value:
            fundamentals?.forward_pe != null && fundamentals.forward_pe > 0
              ? multiple(fundamentals, (d) => d.forward_pe)
              : "数据暂缺",
          hint: "后端 forward_pe（仅正数可比）",
        },
        { label: "市净率", value: multiple(fundamentals, (d) => d.pb), hint: "后端 pb" },
        { label: "市销率（TTM）", value: multiple(fundamentals, (d) => d.ps_ttm), hint: "后端 ps_ttm" },
        { label: "EV / EBITDA", value: multiple(fundamentals, (d) => d.ev_ebitda), hint: "后端 ev_ebitda" },
        { label: "PEG", value: multiple(fundamentals, (d) => d.peg_ratio), hint: "后端 peg_ratio" },
        { label: "股息率", value: ratio(fundamentals, (d) => d.dividend_yield), hint: "后端 dividend_yield" },
      ],
    },
    {
      title: "盈利能力",
      fields: [
        { label: "毛利率", value: ratio(fundamentals, (d) => d.gross_margin), hint: "后端 gross_margin" },
        { label: "营业利润率", value: ratio(fundamentals, (d) => d.operating_margin), hint: "后端 operating_margin" },
        { label: "ROE", value: ratio(fundamentals, (d) => d.roe), hint: "后端 roe" },
        { label: "ROIC", value: ratio(fundamentals, (d) => d.roic), hint: "后端 roic" },
      ],
    },
    {
      title: "成长性",
      fields: [
        { label: "营业收入同比", value: growthAsPct(fundamentals, (d) => d.revenue_growth_yoy), hint: "后端「营业收入同比」" },
        { label: "净利润同比", value: growthAsPct(fundamentals, (d) => d.earnings_growth_yoy), hint: "后端 earnings_growth_yoy" },
      ],
    },
    {
      title: "财务健康与波动",
      fields: [
        { label: "负债 / 权益", value: multiple(fundamentals, (d) => d.debt_to_equity), hint: "后端 debt_to_equity" },
        { label: "流动比率", value: multiple(fundamentals, (d) => d.current_ratio), hint: "后端 current_ratio" },
        { label: "Beta", value: multiple(fundamentals, (d) => d.beta), hint: "后端 beta" },
        { label: "总资产", value: money(fundamentals, (d) => d.total_assets), hint: "后端 total_assets" },
        { label: "总负债", value: money(fundamentals, (d) => d.total_liabilities), hint: "后端 total_liabilities" },
        { label: "股东权益", value: money(fundamentals, (d) => d.shareholders_equity), hint: "后端 shareholders_equity" },
      ],
    },
    {
      title: "现金流",
      fields: [
        { label: "经营活动现金流", value: money(fundamentals, (d) => d.operating_cash_flow), hint: "后端 operating_cash_flow" },
        { label: "自由现金流", value: money(fundamentals, (d) => d.free_cash_flow), hint: "后端 free_cash_flow" },
        { label: "自由现金流 / 营收", value: ratio(fundamentals, (d) => d.fcf_to_revenue), hint: "后端「自由现金流 / 营收」" },
      ],
    },
  ];

  return (
    <Card className="min-w-0">
      <CardHeader
        className="!px-3.5 !pb-2 !pt-3"
        title="财务快照全字段"
        description="逐项来自同一次财务快照请求；没有值的字段显示「不可用」，不补 0、不借用其它财报期数据。"
      />
      {fundamentals ? null : (
        <div className="border-t border-line px-3.5 py-3">
          <EmptyBlock
            title="财务数据不可用"
            description="后端未返回该标的的财务快照（加密资产没有财报口径，或数据源暂不可用）。"
          />
        </div>
      )}
      <div className="grid gap-0 border-t border-line sm:grid-cols-2 xl:grid-cols-3">
        {groups.map((group) => (
          <div key={group.title} className="min-w-0 border-b border-line/70 px-3.5 py-2.5 last:border-b-0">
            <h3 className="text-micro font-semibold text-ink">{group.title}</h3>
            <dl className="mt-1 space-y-0.5">
              {group.fields.map((field) => (
                <div key={field.label} className="flex items-baseline justify-between gap-2 text-micro" title={field.hint}>
                  <dt className="min-w-0 truncate text-muted">{field.label}</dt>
                  <dd
                    className={clsx(
                      "num shrink-0 text-right",
                      field.value === "不可用" ? "text-muted" : "font-medium text-ink",
                    )}
                  >
                    {field.value}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </div>
    </Card>
  );
}

function growthAsPct(
  data: StockFundamentals | null,
  getter: (d: StockFundamentals) => number | null | undefined,
): string {
  if (!data) return "不可用";
  const raw = getter(data);
  if (typeof raw !== "number" || !Number.isFinite(raw)) return "不可用";
  return fmtGrowthPct(raw);
}

export function FundamentalsLoading() {
  return (
    <div className="glass-card min-w-0 p-3.5">
      <LoadingBlock label="正在读取财务快照…" rows={4} />
    </div>
  );
}
