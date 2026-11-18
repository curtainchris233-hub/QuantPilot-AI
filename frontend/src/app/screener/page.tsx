"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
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
  TableWrap,
  Td,
  Th,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

/* 共享 Td/Th 默认已是 px-3 py-1.5（组件负责行高），这里只把表头 py 再压到 1，
   让 10 列表格的数据区占比更高。不需要 !important。 */
const DENSE_TABLE = "[&_th]:py-1";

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
  "num w-full rounded-control border border-lineStrong bg-white px-2 py-1 text-label text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus/30";

export default function ScreenerPage() {
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [universe, setUniverse] = useState<{ symbols: string[]; count: number } | null>(null);
  // 股票池元信息本身也可能拉不到；此时必须说「不可用」，不能什么都不显示（那会被读成 0 只）。
  const [universeFailed, setUniverseFailed] = useState(false);
  const [result, setResult] = useState<LoadState>({ state: "idle" });

  const loadUniverse = useCallback(async () => {
    try {
      setUniverse(await fetchScreenerUniverse());
      setUniverseFailed(false);
    } catch {
      setUniverse(null);
      setUniverseFailed(true);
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
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="股票筛选"
        subtitle="按投资价值、交易时机与风险三个独立维度筛选，不构成买入建议。"
        meta={
          universe ? (
            <span className="text-micro text-muted">
              股票池 <span className="num text-inkSoft">{universe.count}</span> 只 ·{" "}
              {universe.symbols.slice(0, 8).join("、")}
              {universe.count > 8 ? " 等" : ""}
            </span>
          ) : universeFailed ? (
            <span className="text-micro text-muted">
              股票池元信息不可用
              <button
                type="button"
                onClick={loadUniverse}
                className="ml-1.5 text-accent underline-offset-2 hover:underline"
              >
                重试
              </button>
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
            <span className="flex items-center gap-1.5 text-body">
              <Filter className="h-3.5 w-3.5 text-accent" aria-hidden />
              筛选条件
            </span>
          }
          description={
            <span className="text-micro text-muted">
              留空表示不限制。数值门槛会直接排除不满足条件的标的，排除数量在结果中逐项列出。
            </span>
          }
        />
        <form
          className="grid gap-2 border-t border-line px-3 py-2.5 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            scan(form);
          }}
        >
          <GroupLabel>评分门槛</GroupLabel>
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
          <Field label="最高风险评分" hint="越高越危险">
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

          <GroupLabel>估值与排序</GroupLabel>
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
          description={
            <span className="text-micro text-muted">
              列表仅代表符合条件，请到个股研究页核对证据后再决定是否行动；结果是筛选结果，不构成买入建议。
            </span>
          }
          aside={
            result.state === "ready" ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill
                  tone={result.data.status === "OK" ? "positive" : "caution"}
                  title={
                    result.data.status === "OK"
                      ? "股票池内全部标的都完成了评估"
                      : "部分标的评分失败，结论不覆盖它们"
                  }
                >
                  {result.data.status === "OK" ? "评估完整" : "评估不完整"}
                </Pill>
                <span className="text-micro text-muted">
                  命中 <span className="num text-ink">{result.data.matches_count}</span>
                </span>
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
              <div className="px-3 pb-2">
                <Notice
                  tone="warn"
                  title={`${result.data.failed_count} 只标的评分失败，未纳入本次筛选`}
                >
                  <div className="text-micro">
                    <span className="num text-inkSoft">
                      {(result.data.errors || []).slice(0, 8).map((e) => e.symbol).join("、")}
                    </span>
                    {(result.data.errors?.length ?? 0) > 8
                      ? ` 等共 ${result.data.errors?.length ?? 0} 只`
                      : ""}
                    ：{(result.data.errors || [])[0]?.message || "数据源未返回有效行情"}
                  </div>
                  <div className="mt-1 text-micro text-muted">
                    因此「命中 {result.data.matches_count} 只」只覆盖评估成功的{" "}
                    <span className="num">{result.data.evaluated_count}</span> 只，
                    <span className="text-caution">
                      上述结论不覆盖这 {result.data.failed_count} 只标的
                    </span>
                    。
                  </div>
                </Notice>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-3 py-1.5 text-micro text-muted">
              <Stat label="股票池" value={result.data.total_scanned} />
              <Stat label="已评估" value={result.data.evaluated_count} />
              <Stat label="失败" value={result.data.failed_count} />
              <Stat label="命中" value={result.data.matches_count} />
              <span className="num ml-auto">更新于 {formatDateTime(result.data.as_of) || "—"}</span>
            </div>

            {excludedRows.length > 0 ? (
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line px-3 py-1.5 text-micro text-muted">
                <span className="text-inkSoft">被排除</span>
                {excludedRows.map((r) => (
                  <span key={r.key}>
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
              <div className="border-t border-line px-3 py-2">
                <Notice tone="info" title="评分口径说明">
                  <span className="text-micro">{result.data.score_note}</span>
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
  // 评分不可用的行：后端字段可能带 0，但 0 分不是真实结论，必须显示为「—」。
  const unavailable = item.score_status === "UNAVAILABLE";
  const scoreTitle = unavailable ? "数据源未返回足够输入，该标的没有可用评分" : undefined;

  return (
    <tr className="group transition-colors hover:bg-panelAlt">
      <Td>
        <Link href={`/stock/${item.symbol}`} className="inline-flex items-baseline gap-1.5">
          <span className="num text-label font-semibold text-ink group-hover:text-accent">
            {item.symbol}
          </span>
          <span className="max-w-[14rem] truncate text-micro text-muted">{item.name}</span>
          {unavailable ? (
            <Pill tone="negative" title={scoreTitle}>
              <AlertTriangle className="h-2.5 w-2.5" aria-hidden />
              无评分
            </Pill>
          ) : null}
        </Link>
      </Td>
      <Td align="right" className="num text-ink">
        {item.price ? fmtMoney(item.price) : "—"}
      </Td>
      <Td align="right">
        <DeltaText value={item.price ? item.change_percent : null} />
      </Td>
      <Td align="right" className="num text-muted">
        {fmtCompact(item.market_cap)}
      </Td>
      <Td align="right" className="num text-muted">
        {item.pe_ratio ? fmtNumber(item.pe_ratio, 1) : "—"}
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.investment_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.timing_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.risk_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num font-semibold text-ink">
        <Score value={item.composite_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right">
        <QualityBadge quality={item.price_quality} asOf={item.price_as_of} />
      </Td>
    </tr>
  );
}

/** 评分不可用的标的绝不渲染 0 分——0 是「没有评分」，不是「评分为 0」。 */
function Score({
  value,
  unavailable,
  title,
}: {
  value: number;
  unavailable: boolean;
  title?: string;
}) {
  if (unavailable) {
    return (
      <span className="text-muted" title={title}>
        —
      </span>
    );
  }
  return <>{fmtNumber(value, 0)}</>;
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <span>
      {label} <span className="num text-label font-semibold text-ink">{value}</span>
    </span>
  );
}

function GroupLabel({ children }: { children: ReactNode }) {
  return (
    <div className="col-span-full mt-1 flex items-center gap-2 text-label font-medium text-inkSoft first:mt-0">
      {children}
    </div>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="flex items-baseline justify-between gap-1">
        <span className="text-label font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-micro text-muted">{hint}</span> : null}
      </span>
      <div className="mt-0.5">{children}</div>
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
