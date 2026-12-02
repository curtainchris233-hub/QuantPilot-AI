"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  CheckCircle2,
  ClipboardList,
  Compass,
  Lock,
  RefreshCw,
  Snowflake,
} from "lucide-react";
import {
  ApiError,
  evaluateDirectionScorecard,
  fetchDirectionScorecard,
  freezeDirectionScorecard,
  type DirectionScorecardItem,
  type ScorecardDirection,
} from "@/lib/api";
import { queryKeys } from "@/lib/queryClient";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtPct,
  type PillTone,
} from "@/components/ui";
import { useToast } from "@/components/motion";

function normalizeScorecardTimeframe(iv: string): string {
  const s = (iv || "1d").trim().toLowerCase();
  if (s === "60m") return "1h";
  if (s === "240m") return "4h";
  return s;
}

function evalStatusTone(st?: string): PillTone {
  switch (st) {
    case "MATURED":
      return "positive";
    case "PENDING":
      return "accent";
    case "INSUFFICIENT_DATA":
    case "NON_TRADING":
      return "caution";
    case "INVALIDATED":
      return "negative";
    default:
      return "neutral";
  }
}

export function DirectionScorecardPanel({
  symbol,
  interval,
  anchorPrice,
  stopPrice,
  targetPrice,
  defaultDirection = "UP",
  currency = "USD",
  canMutate = true,
  onJumpToCutoffUtc,
}: {
  symbol: string;
  interval: string;
  anchorPrice: number;
  stopPrice?: number | null;
  targetPrice?: number | null;
  defaultDirection?: ScorecardDirection;
  currency?: string | null;
  canMutate?: boolean;
  onJumpToCutoffUtc?: (cutoffUtc: string, timeframe: string) => void;
}) {
  const { toast } = useToast();
  const qc = useQueryClient();
  const timeframe = normalizeScorecardTimeframe(interval);
  const [direction, setDirection] = useState<ScorecardDirection>(defaultDirection);

  const scorecardQuery = useQuery({
    queryKey: queryKeys.scorecard({ symbol, timeframe }),
    queryFn: ({ signal }) => fetchDirectionScorecard({ symbol, timeframe, limit: 30 }, { signal }),
    enabled: Boolean(symbol) && canMutate,
  });

  const freezeMutation = useMutation({
    mutationFn: () =>
      freezeDirectionScorecard({
        symbol,
        timeframe,
        direction,
        anchor_price: anchorPrice,
        stop_price: stopPrice ?? undefined,
        target_price: targetPrice ?? undefined,
        rule_version: "chanlun_v45_mtf",
        published_at_utc: new Date().toISOString(),
      }),
    onSuccess: () => {
      toast({
        tone: "success",
        title: `已记下 ${symbol}（${timeframe}）方向判断`,
        description: "已锁定不可修改，满 12 根完整 K 线后会自动复盘对错。",
      });
      void qc.invalidateQueries({ queryKey: queryKeys.scorecard({ symbol, timeframe }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "记录方向判断失败",
        description: apiErr?.message || "请确认当前处于本地研究或管理员模式。",
      });
    },
  });

  const evalMutation = useMutation({
    mutationFn: () => evaluateDirectionScorecard({ symbol, timeframe }),
    onSuccess: () => {
      toast({
        tone: "info",
        title: "已完成到期判断的复盘核对",
        description: "无论猜对还是猜错都会如实保留记录，方便以后总结经验。",
      });
      void qc.invalidateQueries({ queryKey: queryKeys.scorecard({ symbol, timeframe }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "复盘核对失败",
        description: apiErr?.message || "请稍后重试。",
      });
    },
  });

  const data = scorecardQuery.data;
  const items: DirectionScorecardItem[] = data?.items || data?.judgments || [];
  const summary = data?.summary;

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5 text-body">
            <ClipboardList className="h-4 w-4 text-accent" aria-hidden />
            <span>趋势判断复盘本（满 12 根 K 线自动验证 · {timeframe}）</span>
            {summary ? (
              <Pill tone="accent">
                已出结果 {summary.matured_count} · 等待复盘 {summary.pending_count}
              </Pill>
            ) : null}
          </span>
        }
        description="把你现在看涨或看跌的判断锁定记下来，不能事后修改；等市场再走完 12 根完整 K 线后，系统自动对比实际涨跌和最大盈利/回撤，点一下还能跳回当时的 K 线位置复盘。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <select
              value={direction}
              onChange={(e) => setDirection(e.target.value as ScorecardDirection)}
              aria-label="判断方向选择"
              className="h-8 rounded-control border border-lineStrong bg-panelSolid px-2 text-nano text-ink"
            >
              <option value="UP">看涨</option>
              <option value="DOWN">看跌</option>
              <option value="NEUTRAL">震荡观望</option>
            </select>
            <Button
              size="sm"
              variant="primary"
              disabled={!canMutate || !Number.isFinite(anchorPrice) || anchorPrice <= 0}
              loading={freezeMutation.isPending}
              onClick={() => freezeMutation.mutate()}
              icon={
                canMutate ? (
                  <Snowflake className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <Lock className="h-3.5 w-3.5" aria-hidden />
                )
              }
            >
              记下当前判断
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={!canMutate}
              loading={evalMutation.isPending}
              onClick={() => evalMutation.mutate()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              检查已到期记录
            </Button>
          </div>
        }
      />

      {summary ? (
        <div className="grid grid-cols-2 gap-2 border-t border-line bg-panelAlt/45 px-3 py-2.5 text-micro sm:grid-cols-4">
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">历史判断准确度</div>
            <div className="num mt-0.5 font-semibold text-ink">
              {summary.hit_rate != null ? `${(summary.hit_rate * 100).toFixed(1)}%` : "—"}
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">随机猜对参考线</div>
            <div className="num mt-0.5 font-semibold text-inkSoft">
              {summary.naive_baseline_hit_rate != null
                ? `${(summary.naive_baseline_hit_rate * 100).toFixed(1)}%`
                : "50.0%"}
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">平均最大浮盈 / 最大浮亏</div>
            <div className="num mt-0.5 font-semibold text-ink">
              <span className="text-positive">
                {summary.avg_mfe != null ? fmtPct(summary.avg_mfe) : "—"}
              </span>{" "}
              /{" "}
              <span className="text-negative">
                {summary.avg_mae != null ? fmtPct(summary.avg_mae) : "—"}
              </span>
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">观望记录 / 总记录</div>
            <div className="num mt-0.5 font-semibold text-ink">
              {summary.neutral_count} / {summary.total_count}
            </div>
          </div>
        </div>
      ) : null}

      {!canMutate ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/35 px-4 py-3 text-micro text-inkSoft">
          <span>
            趋势判断复盘本属于私人记录账本，登录后可记下看涨/看跌判断并由系统自动跟踪 12 根 K 线后的胜率与回撤。
          </span>
          <Button size="sm" variant="primary" href="/login?next=/trend">
            管理员登录
          </Button>
        </div>
      ) : scorecardQuery.isLoading ? (
        <div className="border-t border-line px-4 py-4 text-center text-micro text-muted">
          正在读取 {symbol}（{timeframe}）趋势判断复盘记录…
        </div>
      ) : items.length === 0 ? (
        <div className="border-t border-line">
          <EmptyBlock
            title="暂无趋势判断复盘记录"
            description="点击右上角「记下当前判断」把当前价位与止损/目标位归档，等市场走完 12 根 K 线后自动核对胜率。"
          />
        </div>
      ) : (
        <TableWrap>
          <thead>
            <tr>
              <Th>记录时间</Th>
              <Th>判断方向</Th>
              <Th align="right">锚价 / 止损 / 目标</Th>
              <Th>验证状态</Th>
              <Th align="right">命中 / 最大浮盈 / 最大浮亏</Th>
              <Th align="right">跳图回放</Th>
            </tr>
          </thead>
          <tbody>
            {items.slice(0, 12).map((item) => {
              const st = item.eval_status || item.status || "PENDING";
              const dirTone: PillTone =
                item.direction === "UP"
                  ? "positive"
                  : item.direction === "DOWN"
                    ? "negative"
                    : "caution";
              const dirLabel =
                item.direction === "UP" ? "看涨" : item.direction === "DOWN" ? "看跌" : "震荡观望";
              return (
                <tr key={String(item.id)} className="border-t border-line/60 hover:bg-panelAlt/60">
                  <Td className="num text-nano text-muted">
                    {String(item.published_at_utc || "").slice(0, 16).replace("T", " ")}
                  </Td>
                  <Td>
                    <Pill tone={dirTone}>{dirLabel}</Pill>
                  </Td>
                  <Td align="right" className="num text-nano text-inkSoft">
                    {fmtMoney(item.anchor_price, 2, currency)}
                    {item.stop_price != null ? ` / ${fmtMoney(item.stop_price, 2, currency)}` : ""}
                    {item.target_price != null ? ` / ${fmtMoney(item.target_price, 2, currency)}` : ""}
                  </Td>
                  <Td>
                    <Badge tone={evalStatusTone(st)}>
                      {st}
                      {item.bars_elapsed != null && st === "PENDING"
                        ? ` (${item.bars_elapsed}/${item.eval_horizon_bars || 12})`
                        : ""}
                    </Badge>
                  </Td>
                  <Td align="right" className="num text-nano">
                    {st === "MATURED" ? (
                      <span className="inline-flex items-center gap-1">
                        {item.hit === true ? (
                          <CheckCircle2 className="h-3 w-3 text-positive" aria-hidden />
                        ) : null}
                        <span
                          className={clsx(
                            "font-semibold",
                            item.hit === true
                              ? "text-positive"
                              : item.hit === false
                                ? "text-negative"
                                : "text-muted",
                          )}
                        >
                          {item.hit === true ? "命中" : item.hit === false ? "未命中" : "中性"}
                        </span>
                        {item.mfe != null ? ` · ${fmtPct(item.mfe)}` : ""}
                      </span>
                    ) : (
                      <span className="text-muted">待满 {item.eval_horizon_bars || 12}K</span>
                    )}
                  </Td>
                  <Td align="right">
                    {item.replay_cutoff_utc && onJumpToCutoffUtc ? (
                      <button
                        type="button"
                        onClick={() => onJumpToCutoffUtc(item.replay_cutoff_utc, item.timeframe)}
                        className="pressable inline-flex items-center gap-1 text-nano font-medium text-accentStrong hover:underline"
                        title={`跳转至回放截点 ${item.replay_cutoff_utc}`}
                      >
                        <Compass className="h-3 w-3" aria-hidden />
                        跳图定位
                      </button>
                    ) : (
                      <span className="text-nano text-muted">—</span>
                    )}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </TableWrap>
      )}
    </Card>
  );
}
