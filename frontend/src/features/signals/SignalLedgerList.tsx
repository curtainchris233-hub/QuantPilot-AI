"use client";

import clsx from "clsx";
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  RefreshCw,
} from "lucide-react";
import type { EngineFormalSignalItem } from "@/lib/api";
import {
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  TableWrap,
  Td,
  Th,
} from "@/components/ui";
import {
  SIGNAL_DIRECTION_OPTIONS,
  SIGNAL_MARKET_OPTIONS,
  SIGNAL_PAGE_SIZES,
  SIGNAL_STATUS_OPTIONS,
  formatSignalTriggerTime,
  labelClassificationZh,
  labelOpportunityStatusShortZh,
  resolveSignalDirection,
  totalPagesFor,
  type SignalDirectionFilter,
  type SignalMarketFilter,
  type SignalScope,
  type SignalStatusFilter,
} from "./signalTabs";

export type SignalLedgerListProps = {
  items: EngineFormalSignalItem[];
  total: number;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  onRetry: () => void;
  scope: SignalScope;
  onScopeChange: (scope: SignalScope) => void;
  market: SignalMarketFilter;
  onMarketChange: (market: SignalMarketFilter) => void;
  direction: SignalDirectionFilter;
  onDirectionChange: (direction: SignalDirectionFilter) => void;
  status: SignalStatusFilter;
  onStatusChange: (status: SignalStatusFilter) => void;
  deploymentId: number | null;
  onDeploymentChange: (id: number | null) => void;
  strategyOptions: { id: number; label: string }[];
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
  selectedUid: string | null;
  onSelect: (signal: EngineFormalSignalItem) => void;
  truncated: boolean;
  updatedAt: string | null;
};

const SELECT_CLASS =
  "h-8 max-w-[152px] truncate rounded-[8px] border border-line bg-panelSolid px-2 text-nano font-medium text-ink " +
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus";

function FilterField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="inline-flex items-center gap-1.5 text-nano text-muted">
      <span className="whitespace-nowrap">{label}</span>
      {children}
    </label>
  );
}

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
      return market ? "其他市场" : "市场未标注";
  }
}

function pageWindow(page: number, pages: number): (number | "gap")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const out: (number | "gap")[] = [1];
  const start = Math.max(2, page - 1);
  const end = Math.min(pages - 1, page + 1);
  if (start > 2) out.push("gap");
  for (let i = start; i <= end; i += 1) out.push(i);
  if (end < pages - 1) out.push("gap");
  out.push(pages);
  return out;
}

/**
 * 中左信号列表：筛选 + 账本表 + 分页。
 * 每一列都直接取后端账本字段（分类、动作、状态、来源策略），前端只做中文标签映射。
 */
export function SignalLedgerList(props: SignalLedgerListProps) {
  const {
    items,
    total,
    loading,
    refreshing,
    error,
    onRetry,
    scope,
    onScopeChange,
    market,
    onMarketChange,
    direction,
    onDirectionChange,
    status,
    onStatusChange,
    deploymentId,
    onDeploymentChange,
    strategyOptions,
    page,
    pageSize,
    onPageChange,
    onPageSizeChange,
    selectedUid,
    onSelect,
    truncated,
    updatedAt,
  } = props;

  const pages = totalPagesFor(total, pageSize);
  const onlyFormal = scope === "FORMAL";

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line/80 px-3.5 py-2.5">
        <FilterField label="市场">
          <select
            aria-label="按市场筛选信号"
            className={SELECT_CLASS}
            value={market}
            onChange={(e) => onMarketChange(e.target.value as SignalMarketFilter)}
          >
            {SIGNAL_MARKET_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </FilterField>
        <FilterField label="方向">
          <select
            aria-label="按动作方向筛选信号"
            className={SELECT_CLASS}
            value={direction}
            onChange={(e) => onDirectionChange(e.target.value as SignalDirectionFilter)}
          >
            {SIGNAL_DIRECTION_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </FilterField>
        <FilterField label="信号状态">
          <select
            aria-label="按信号状态筛选"
            className={SELECT_CLASS}
            value={status}
            onChange={(e) => onStatusChange(e.target.value as SignalStatusFilter)}
          >
            {SIGNAL_STATUS_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </FilterField>
        <FilterField label="来源策略">
          <select
            aria-label="按来源策略筛选"
            className={SELECT_CLASS}
            value={deploymentId === null ? "ALL" : String(deploymentId)}
            onChange={(e) =>
              onDeploymentChange(e.target.value === "ALL" ? null : Number(e.target.value))
            }
          >
            <option value="ALL">全部策略</option>
            {strategyOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </FilterField>

        <button
          type="button"
          role="switch"
          aria-checked={onlyFormal}
          aria-label="仅看正式交易信号"
          onClick={() => onScopeChange(onlyFormal ? "ALL" : "FORMAL")}
          className="ml-auto inline-flex items-center gap-2 rounded-pill px-1 py-0.5 text-nano font-medium text-inkSoft focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <span
            aria-hidden
            className={clsx(
              "relative inline-flex h-[18px] w-[32px] items-center rounded-pill transition-colors duration-fast",
              onlyFormal ? "bg-accent" : "bg-lineStrong",
            )}
          >
            <span
              className={clsx(
                "absolute h-[14px] w-[14px] rounded-full bg-white shadow-sm transition-transform duration-fast",
                onlyFormal ? "translate-x-[16px]" : "translate-x-[2px]",
              )}
            />
          </span>
          仅看正式交易信号
        </button>
      </div>

      <div className="min-h-0 flex-1">
        {error ? (
          <div className="p-3.5">
            <ErrorBlock title="信号账本读取失败" message={error} onRetry={onRetry} />
          </div>
        ) : loading ? (
          <div className="p-3.5">
            <LoadingBlock label="正在读取正式信号账本…" rows={6} />
          </div>
        ) : items.length === 0 ? (
          <div className="p-3.5">
            <EmptyBlock
              title="当前筛选下没有信号"
              description={
                truncated
                  ? "账本已按 200 条上限加载，可能是筛选条件过窄。可放宽市场或状态筛选后重试。"
                  : "放宽市场、方向或信号状态筛选后可继续查看；未触发的机会不会被当作正式信号。"
              }
            />
          </div>
        ) : (
          <TableWrap minWidth="min-w-[680px]" tableClassName="table-fixed">
            <thead>
              <tr>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[17%]">标的</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[12%]">信号级别</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[18%]">触发时间</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[9%]">方向</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[20%]">触发原因</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[13%]">来源策略</Th>
                <Th className="!px-2 !py-1.5 !text-inkSoft w-[11%]" align="right">
                  状态
                </Th>
              </tr>
            </thead>
            <tbody>
              {items.map((signal) => {
                const cls = labelClassificationZh(signal.classification);
                const dir = resolveSignalDirection(signal.action);
                const st = labelOpportunityStatusShortZh(signal.opportunity_status);
                const selected = signal.signal_uid === selectedUid;
                const name = String(signal.symbol_name || "").trim();
                const showName = name && name.toUpperCase() !== signal.symbol.toUpperCase();
                return (
                  <tr
                    key={signal.signal_uid}
                    tabIndex={0}
                    role="row"
                    aria-selected={selected}
                    data-testid="signal-ledger-row"
                    data-signal-uid={signal.signal_uid}
                    onClick={() => onSelect(signal)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect(signal);
                      }
                    }}
                    className={clsx(
                      "cursor-pointer border-l-2 transition-colors duration-fast focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus",
                      selected
                        ? "border-l-accent bg-accent/8"
                        : "border-l-transparent hover:bg-panelAlt/60",
                    )}
                  >
                    <Td className="!px-2 !py-2">
                      <div className="num truncate text-micro font-bold text-ink" title={signal.symbol}>
                        {signal.symbol}
                      </div>
                      <div className="mt-0.5 flex items-center gap-1">
                        <span className="shrink-0 rounded bg-panelAlt px-1 py-0.5 text-[10px] leading-none text-muted">
                          {marketLabel(signal.market)}
                        </span>
                        {showName ? (
                          <span className="min-w-0 truncate text-nano text-muted" title={name}>
                            {name}
                          </span>
                        ) : null}
                      </div>
                    </Td>
                    <Td className="!px-2 !py-2">
                      <Pill tone={cls.tone}>{cls.label}</Pill>
                    </Td>
                    <Td className="!px-2 !py-2 !pr-3 whitespace-nowrap text-nano tabular-nums">
                      <span className="num tabular-nums">
                        {formatSignalTriggerTime(signal.bar_date, signal.created_at)}
                      </span>
                    </Td>
                    <Td className="!px-2 !py-2">
                      <Pill tone={dir.tone}>{dir.label}</Pill>
                    </Td>
                    <Td className="!px-2 !py-2">
                      <span className="line-clamp-2 text-nano leading-snug text-inkSoft" title={signal.reason_zh}>
                        {signal.reason_zh || "满足策略规则触发条件"}
                      </span>
                    </Td>
                    <Td className="!px-2 !py-2">
                      <span
                        className="block truncate text-nano text-inkSoft"
                        title={signal.strategy_name_zh}
                      >
                        {signal.strategy_name_zh || "系统策略"}
                      </span>
                    </Td>
                    <Td className="!px-2 !py-2" align="right">
                      <Pill tone={st.tone}>{st.label}</Pill>
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/80 px-3.5 py-2">
        <span className="inline-flex items-center gap-1.5 text-nano text-muted">
          {refreshing ? <Loader2 className="qp-spinner h-3 w-3" aria-hidden /> : null}
          共 <b className="num font-semibold text-ink">{total}</b> 条信号
          {truncated ? "（账本已按 200 条上限加载）" : ""}
          {updatedAt ? <span className="num">· 账本至 {updatedAt}</span> : null}
          <button
            type="button"
            onClick={onRetry}
            className="pressable ml-1 inline-flex items-center gap-1 rounded-pill px-1.5 py-0.5 text-nano font-medium text-accentStrong hover:bg-accentSoft focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus"
          >
            <RefreshCw className="h-3 w-3" aria-hidden />
            刷新
          </button>
        </span>

        <span className="flex flex-wrap items-center gap-1.5">
          <label className="inline-flex items-center gap-1.5 text-nano text-muted">
            <span>每页</span>
            <select
              aria-label="每页显示条数"
              className={SELECT_CLASS}
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
            >
              {SIGNAL_PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size} 条
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            aria-label="上一页"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            className="pressable grid h-7 w-7 place-items-center rounded-[8px] border border-line text-muted disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" aria-hidden />
          </button>
          {pageWindow(page, pages).map((item, idx) =>
            item === "gap" ? (
              <span key={`gap-${idx}`} className="px-1 text-nano text-muted">
                …
              </span>
            ) : (
              <button
                key={item}
                type="button"
                aria-label={`第 ${item} 页`}
                aria-current={item === page ? "page" : undefined}
                onClick={() => onPageChange(item)}
                className={clsx(
                  "pressable num h-7 min-w-[28px] rounded-[8px] px-1.5 text-nano font-semibold",
                  item === page
                    ? "bg-accent text-onAccent"
                    : "border border-line text-inkSoft hover:border-accent/50",
                )}
              >
                {item}
              </button>
            ),
          )}
          <button
            type="button"
            aria-label="下一页"
            disabled={page >= pages}
            onClick={() => onPageChange(page + 1)}
            className="pressable grid h-7 w-7 place-items-center rounded-[8px] border border-line text-muted disabled:opacity-40"
          >
            <ChevronRight className="h-3.5 w-3.5" aria-hidden />
          </button>
        </span>
      </div>
    </div>
  );
}
