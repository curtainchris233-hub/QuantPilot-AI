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
    enabled: Boolean(symbol),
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
        title: `已冻结 ${symbol} (${timeframe}) 12-Bar 方向判断`,
        description: "不可篡改入库，满 12 根完整后续 K 线后自动进入客观评估。",
      });
      void qc.invalidateQueries({ queryKey: queryKeys.scorecard({ symbol, timeframe }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "冻结方向判断失败",
        description: apiErr?.message || "请确认当前会话具备本地研究或管理员权限。",
      });
    },
  });

  const evalMutation = useMutation({
    mutationFn: () => evaluateDirectionScorecard({ symbol, timeframe }),
    onSuccess: () => {
      toast({
        tone: "info",
        title: "已完成 12-Bar 方向记分卡滚动评估",
        description: "保留全部未命中与 NEUTRAL 记录，严格按完整闭合 K 线计分。",
      });
      void qc.invalidateQueries({ queryKey: queryKeys.scorecard({ symbol, timeframe }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "评估记分卡失败",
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
            <span>12-Bar 冻结方向记分卡（/api/trend/scorecard · {timeframe}）</span>
            {summary ? (
              <Pill tone="accent">
                已到期 {summary.matured_count} · 待满 12K {summary.pending_count}
              </Pill>
            ) : null}
          </span>
        }
        description="发布当刻不可篡改冻结方向、锚价与止损/目标位；严格等待 12 根完整 K 线后客观评估命中率、MFE/MAE 与先触止盈/止损，支持双向一键跳回历史截点。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <select
              value={direction}
              onChange={(e) => setDirection(e.target.value as ScorecardDirection)}
              aria-label="冻结方向选择"
              className="h-7 rounded-control border border-lineStrong bg-panelSolid px-2 text-nano text-ink"
            >
              <option value="UP">看多 UP</option>
              <option value="DOWN">看空 DOWN</option>
              <option value="NEUTRAL">震荡 NEUTRAL</option>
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
              冻结当前判断
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={!canMutate}
              loading={evalMutation.isPending}
              onClick={() => evalMutation.mutate()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              评估到期记录
            </Button>
          </div>
        }
      />

      {summary ? (
        <div className="grid grid-cols-2 gap-2 border-t border-line bg-panelAlt/45 px-3 py-2.5 text-micro sm:grid-cols-4">
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">12-Bar 方向命中率</div>
            <div className="num mt-0.5 font-semibold text-ink">
              {summary.hit_rate != null ? `${(summary.hit_rate * 100).toFixed(1)}%` : "—"}
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">朴素基线对照</div>
            <div className="num mt-0.5 font-semibold text-inkSoft">
              {summary.naive_baseline_hit_rate != null
                ? `${(summary.naive_baseline_hit_rate * 100).toFixed(1)}%`
                : "50.0%"}
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelSolid p-2">
            <div className="text-nano text-muted">平均 MFE / MAE</div>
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
            <div className="text-nano text-muted">中性 NEUTRAL / 总记录</div>
            <div className="num mt-0.5 font-semibold text-ink">
              {summary.neutral_count} / {summary.total_count}
            </div>
          </div>
        </div>
      ) : null}

      {scorecardQuery.isLoading ? (
        <div className="border-t border-line px-4 py-4 text-center text-micro text-muted">
          正在读取 {symbol} ({timeframe}) 冻结方向记分卡…
        </div>
      ) : items.length === 0 ? (
        <div className="border-t border-line">
          <EmptyBlock
            title="暂无冻结方向判断记录"
            description="点击右上角「冻结当前判断」将当前缠论结构锚价与止损/目标位不可篡改归档，12 根 K 线后验证胜率。"
          />
        </div>
      ) : (
        <TableWrap>
          <thead>
            <tr>
              <Th>发布时刻 (UTC)</Th>
              <Th>方向</Th>
              <Th align="right">锚价 / SL / TP</Th>
              <Th>评估状态</Th>
              <Th align="right">命中 / MFE / MAE</Th>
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
              return (
                <tr key={String(item.id)} className="border-t border-line/60 hover:bg-panelAlt/60">
                  <Td className="num text-nano text-muted">
                    {String(item.published_at_utc || "").slice(0, 16).replace("T", " ")}
                  </Td>
                  <Td>
                    <Pill tone={dirTone}>{item.direction}</Pill>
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
