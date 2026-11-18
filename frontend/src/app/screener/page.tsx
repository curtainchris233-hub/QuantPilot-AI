"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Filter, RefreshCw } from "lucide-react";
import {
  ApiError,
  fetchScreener,
  fetchScreenerUniverse,
  type ScreenerFilters,
  type ScreenerItem,
  type ScreenerResult,
} from "@/lib/api";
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
  QualityBadge,
  TableWrap,
  Td,
  Th,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type LoadState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: ScreenerResult }
  | { state: "error"; error: string; code?: string };

const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "composite_score", label: "综合评分" },
  { value: "investment_score", label: "投资价值评分" },
  { value: "timing_score", label: "交易时机评分" },
  { value: "risk_score", label: "风险评分（越低越安全）" },
  { value: "market_cap", label: "市值" },
];

const EXCLUDED_LABEL: Record<string, string> = {
  investment: "投资评分未达标",
  timing: "时机评分未达标",
  risk: "风险评分过高",
  composite: "综合评分未达标",
  pe: "估值（PE）超出上限",
  no_price: "缺少价格数据",
};

type FormState = {
  min_investment_score: string;
  min_timing_score: string;
  max_risk_score: string;
  min_composite_score: string;
  max_pe: string;
  sort_by: string;
  sort_desc: boolean;
};

const DEFAULT_FORM: FormState = {
  min_investment_score: "60",
  min_timing_score: "50",
  max_risk_score: "65",
  min_composite_score: "60",
  max_pe: "",
  sort_by: "composite_score",
  sort_desc: true,
};

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-body text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

export default function ScreenerPage() {
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [universe, setUniverse] = useState<{ symbols: string[]; count: number } | null>(null);
  const [result, setResult] = useState<LoadState>({ state: "idle" });

  const loadUniverse = useCallback(async () => {
    try {
      setUniverse(await fetchScreenerUniverse());
    } catch {
      setUniverse(null);
    }
  }, []);

  useEffect(() => {
    loadUniverse();
  }, [loadUniverse]);

  const scan = useCallback(async (f: FormState) => {
    setResult({ state: "loading" });
    const filters: ScreenerFilters = {
      min_investment_score: num(f.min_investment_score),
      min_timing_score: num(f.min_timing_score),
      max_risk_score: num(f.max_risk_score),
      min_composite_score: num(f.min_composite_score),
      max_pe: num(f.max_pe),
      sort_by: f.sort_by,
      sort_desc: f.sort_desc,
    };
    try {
      const data = await fetchScreener(compact(filters));
      setResult({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setResult({ state: "error", error: err.message, code: err.code });
    }
  }, []);

  useEffect(() => {
    scan(DEFAULT_FORM);
  }, [scan]);

  const patch = (next: Partial<FormState>) => setForm((prev) => ({ ...prev, ...next }));

  const excludedRows = useMemo(() => {
    if (result.state !== "ready") return [];
    const ex = result.data.excluded || {};
    return Object.entries(ex)
      .filter(([, v]) => v > 0)
      .map(([k, v]) => ({ key: k, label: EXCLUDED_LABEL[k] || k, count: v }));
  }, [result]);

  const busy = result.state === "loading";

  return (
    <div className="space-y-5">
      <PageHead
        title="股票筛选"
        subtitle="按投资价值、交易时机与风险三个独立维度筛选，不构成买入建议。"
        meta={
          universe ? (
            <span className="text-label text-muted">
              股票池 {universe.count} 只 · {universe.symbols.slice(0, 8).join("、")}
              {universe.count > 8 ? " 等" : ""}
            </span>
          ) : null
        }
        action={
          <Button variant="primary" size="sm" onClick={() => scan(form)} loading={busy}>
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
            重新筛选
          </Button>
        }
      />

      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-2">
              <Filter className="h-4 w-4 text-accent" aria-hidden />
              筛选条件
            </span>
          }
          description="留空表示不限制。数值门槛会直接排除不满足条件的标的，排除数量在结果中逐项列出。"
        />
        <form
          className="grid gap-4 border-t border-line px-5 py-4 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            scan(form);
          }}
        >
          <Field label="最低投资价值评分" hint="0–100">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.min_investment_score}
              onChange={(e) => patch({ min_investment_score: e.target.value })}
            />
          </Field>
          <Field label="最低交易时机评分" hint="0–100">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.min_timing_score}
              onChange={(e) => patch({ min_timing_score: e.target.value })}
            />
          </Field>
          <Field label="最高风险评分" hint="风险分越高越危险">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.max_risk_score}
              onChange={(e) => patch({ max_risk_score: e.target.value })}
            />
          </Field>
          <Field label="最低综合评分" hint="0–100">
            <input
              className={INPUT}
              inputMode="decimal"
              value={form.min_composite_score}
              onChange={(e) => patch({ min_composite_score: e.target.value })}
            />
          </Field>
          <Field label="最高市盈率 PE" hint="留空不限制">
            <input
              className={INPUT}
              inputMode="decimal"
              placeholder="不限"
              value={form.max_pe}
              onChange={(e) => patch({ max_pe: e.target.value })}
            />
          </Field>
          <Field label="排序字段">
            <select
              className={INPUT}
              value={form.sort_by}
              onChange={(e) => patch({ sort_by: e.target.value })}
            >
              {SORT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="排序方向">
            <select
              className={INPUT}
              value={form.sort_desc ? "desc" : "asc"}
              onChange={(e) => patch({ sort_desc: e.target.value === "desc" })}
            >
              <option value="desc">从高到低</option>
              <option value="asc">从低到高</option>
            </select>
          </Field>
          <div className="flex items-end">
            <Button type="submit" variant="primary" loading={busy} className="w-full">
              应用筛选
            </Button>
          </div>
        </form>
      </Card>

      <Card>
        <CardHeader
          title="筛选结果"
          description="列表仅代表符合条件，请到个股研究页核对证据后再决定是否行动。"
          aside={
            result.state === "ready" ? (
              <div className="flex flex-wrap gap-1.5">
                <Badge tone={result.data.status === "OK" ? "positive" : "caution"}>
                  {result.data.status === "OK" ? "评估完整" : "部分标的评估失败"}
                </Badge>
                <Badge tone="neutral">命中 {result.data.matches_count}</Badge>
              </div>
            ) : null
          }
        />

        {result.state === "idle" || result.state === "loading" ? (
          <LoadingBlock label="正在拉取行情并按规则评分，首次执行可能需要十余秒…" rows={5} />
        ) : null}

        {result.state === "error" ? (
          <ErrorBlock
            title="筛选失败"
            message={`${result.error}${result.code ? `（${result.code}）` : ""}。此时「0 个结果」不代表没有符合条件的股票。`}
            onRetry={() => scan(form)}
          />
        ) : null}

        {result.state === "ready" ? (
          <>
            {result.data.status === "PARTIAL" ? (
              <div className="px-5 pb-3">
                <Notice
                  tone="warn"
                  title={`${result.data.failed_count} 只标的评分失败，未纳入筛选`}
                >
                  {(result.data.errors || []).slice(0, 6).map((e) => e.symbol).join("、")}
                  {(result.data.errors?.length ?? 0) > 6 ? " 等" : ""}：
                  {(result.data.errors || [])[0]?.message || "数据源未返回有效行情"}
                  <div className="mt-1 text-muted">
                    因此本次「命中 {result.data.matches_count} 只」只覆盖评估成功的{" "}
                    {result.data.evaluated_count} 只。
                  </div>
                </Notice>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 border-t border-line px-5 py-2.5 text-label text-muted">
              <span>
                股票池 <strong className="num text-ink">{result.data.total_scanned}</strong>
              </span>
              <span>
                已评估 <strong className="num text-ink">{result.data.evaluated_count}</strong>
              </span>
              <span>
                失败 <strong className="num text-ink">{result.data.failed_count}</strong>
              </span>
              <span>
                命中 <strong className="num text-ink">{result.data.matches_count}</strong>
              </span>
              <span className="ml-auto">更新于 {formatDateTime(result.data.as_of) || "—"}</span>
            </div>

            {excludedRows.length > 0 ? (
              <div className="border-t border-line px-5 py-2.5 text-label text-muted">
                <span className="mr-2">被排除：</span>
                {excludedRows.map((r) => (
                  <span key={r.key} className="mr-3 inline-block">
                    {r.label} <span className="num text-inkSoft">{r.count}</span>
                  </span>
                ))}
              </div>
            ) : null}

            {result.data.items.length === 0 ? (
              <EmptyBlock
                title="没有标的满足当前条件"
                description={
                  result.data.failed_count > 0
                    ? `另有 ${result.data.failed_count} 只标的数据缺失未参与筛选，放宽条件或稍后重试。`
                    : "可适当放宽评分门槛，或清空 PE 限制后重试。"
                }
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setForm(DEFAULT_FORM);
                      scan(DEFAULT_FORM);
                    }}
                  >
                    恢复默认条件
                  </Button>
                }
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th align="right">价格</Th>
                    <Th align="right">涨跌</Th>
                    <Th align="right">市值</Th>
                    <Th align="right">PE</Th>
                    <Th align="right">投资</Th>
                    <Th align="right">时机</Th>
                    <Th align="right">风险</Th>
                    <Th align="right">综合</Th>
                    <Th align="right">数据</Th>
                  </tr>
                </thead>
                <tbody>
                  {result.data.items.map((item) => (
                    <ScreenerRow key={item.symbol} item={item} />
                  ))}
                </tbody>
              </TableWrap>
            )}

            {result.data.score_note ? (
              <div className="border-t border-line px-5 py-2.5">
                <Notice tone="info" title="评分口径说明">
                  {result.data.score_note}
                </Notice>
              </div>
            ) : null}
          </>
        ) : null}
      </Card>
    </div>
  );
}

function ScreenerRow({ item }: { item: ScreenerItem }) {
  const unavailable = item.score_status === "UNAVAILABLE";
  return (
    <tr className="hover:bg-panelAlt">
      <Td>
        <Link href={`/stock/${item.symbol}`} className="group inline-flex items-baseline gap-2">
          <span className="num font-semibold text-ink group-hover:text-accent">{item.symbol}</span>
          <span className="max-w-[16rem] truncate text-label text-muted">{item.name}</span>
          {unavailable ? (
            <Badge tone="negative" title="该标的评分不可用">
              <AlertTriangle className="h-3 w-3" aria-hidden />
              无评分
            </Badge>
          ) : null}
        </Link>
      </Td>
      <Td align="right" className="num text-ink">
        {item.price ? fmtMoney(item.price) : "—"}
      </Td>
      <Td align="right">
        <DeltaText value={item.price ? item.change_percent : null} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        {fmtCompact(item.market_cap)}
      </Td>
      <Td align="right" className="num text-inkSoft">
        {item.pe_ratio ? fmtNumber(item.pe_ratio, 1) : "—"}
      </Td>
      <Td align="right" className="num text-ink">
        {fmtNumber(item.investment_score, 0)}
      </Td>
      <Td align="right" className="num text-ink">
        {fmtNumber(item.timing_score, 0)}
      </Td>
      <Td align="right" className="num text-ink">
        {fmtNumber(item.risk_score, 0)}
      </Td>
      <Td align="right" className="num font-semibold text-ink">
        {fmtNumber(item.composite_score, 0)}
      </Td>
      <Td align="right">
        <QualityBadge quality={item.price_quality} asOf={item.price_as_of} />
      </Td>
    </tr>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="text-label font-medium text-inkSoft">{label}</span>
      {hint ? <span className="ml-1 text-micro text-muted">（{hint}）</span> : null}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function num(raw: string): number | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
}

function compact(f: ScreenerFilters): ScreenerFilters {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(f)) {
    if (v !== undefined && v !== null) out[k] = v;
  }
  return out as ScreenerFilters;
}
