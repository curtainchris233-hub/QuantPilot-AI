"use client";

import { memo, useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import clsx from "clsx";
import { useQueryClient } from "@tanstack/react-query";
import {
  Award,
  Flame,
  Mail,
  RefreshCw,
  Scissors,
  Send,
  ShieldAlert,
  Sparkles,
  Trophy,
} from "lucide-react";
import {
  ApiError,
  autoPruneShadowArena,
  fetchShadowArena,
  sendShadowArenaDigestEmail,
  type EngineShadowArenaResponse,
  type ShadowArenaLeaderboardItem,
} from "@/lib/api";
import { labelUniversePoolZh } from "@/lib/copy";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useViewer } from "@/lib/viewer";
import { useResource } from "@/hooks/useResource";
import { useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  type PillTone,
} from "@/components/ui";

const ShadowParityAndAuditPanel = dynamic(
  () =>
    import("@/features/signals/ShadowParityAndAuditPanel").then(
      (m) => m.ShadowParityAndAuditPanel,
    ),
  { ssr: false },
);

const SHADOW_ARENA_QUERY_KEY = buildCompositeQueryKey({ domain: "shadow.arena" });

function tierTone(tier: string): PillTone {
  switch (tier) {
    case "CHAMPION_CANDIDATE":
      return "positive";
    case "PROVING_GROUND":
      return "accent";
    case "WATCH_WARNING":
      return "caution";
    case "ELIMINATION_CANDIDATE":
      return "negative";
    default:
      return "neutral";
  }
}

function fmtPriceSimple(price?: number | null, market?: string | null): string {
  if (price == null || !Number.isFinite(price) || price <= 0) return "—";
  const prefix = market === "CN" ? "¥" : market === "HK" ? "HK$" : "$";
  return `${prefix}${price >= 1 ? price.toFixed(2) : price.toFixed(4)}`;
}

function ShadowAlphaArenaPanelImpl({
  refreshKey = 0,
  compactConsensusOnly = false,
  onAfterPrune,
}: {
  refreshKey?: number;
  compactConsensusOnly?: boolean;
  onAfterPrune?: () => void;
}) {
  const { toast } = useToast();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;
  const queryClient = useQueryClient();
  const [pruning, setPruning] = useState(false);
  const [sendingDigest, setSendingDigest] = useState(false);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const {
    data: arena = null,
    loading,
    errorMessage: error,
    refetch,
  } = useResource<EngineShadowArenaResponse>({
    queryKey: SHADOW_ARENA_QUERY_KEY,
    queryFn: () => fetchShadowArena(),
    freshness: "realtime",
    errorFallback: "暂未能读取影子盘竞技场数据",
  });

  const loadArena = useCallback(
    async (_silent = false) => {
      await refetch();
    },
    [refetch],
  );

  useEffect(() => {
    if (refreshKey > 0) {
      void refetch();
    }
  }, [refetch, refreshKey]);

  const handleAutoPrune = async () => {
    if (!canMutate) return;
    setPruning(true);
    setActionBanner(null);
    try {
      const res = await autoPruneShadowArena({ dry_run: false });
      queryClient.setQueryData(SHADOW_ARENA_QUERY_KEY, res.arena);
      setActionBanner(res.message_plain_zh);
      toast({
        tone: res.pruned_count > 0 ? "success" : "info",
        title: res.pruned_count > 0 ? `已淘汰暂停 ${res.pruned_count} 套落后模拟盘` : "无需淘汰",
        description: res.message_plain_zh,
      });
      onAfterPrune?.();
    } catch (err) {
      toast({
        tone: "danger",
        title: "优胜劣汰操作失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setPruning(false);
    }
  };

  const handleSendDigest = async () => {
    if (!canMutate) return;
    setSendingDigest(true);
    setActionBanner(null);
    try {
      const res = await sendShadowArenaDigestEmail({});
      setActionBanner(res.message_plain_zh);
      toast({
        tone: res.ok ? "success" : "warn",
        title: res.ok ? "模拟盘精选速报已提交发送" : `速报未发出 (${res.status})`,
        description: res.message_plain_zh,
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "发送精选速报失败",
        description: err instanceof ApiError ? err.message : "请检查网络或发信邮箱设置",
      });
    } finally {
      setSendingDigest(false);
    }
  };

  if (loading && !arena) {
    return (
      <Card>
        <LoadingBlock label="正在计算模拟盘竞技场优胜劣汰排名与多策略共识焦点…" rows={3} />
      </Card>
    );
  }

  if (error && !arena) {
    return (
      <Card>
        <ErrorBlock message={error} onRetry={() => void loadArena()} />
      </Card>
    );
  }

  if (!arena) return null;

  const consensusPicks = Array.isArray(arena.consensus_picks) ? arena.consensus_picks : [];
  const defensiveCashParking = Array.isArray(arena.defensive_cash_parking_signals)
    ? arena.defensive_cash_parking_signals
    : [];
  const leaderboard = Array.isArray(arena.leaderboard) ? arena.leaderboard : [];
  const championsCount = Number(arena.champions_count ?? 0);
  const watchCount = Number(arena.watch_count ?? 0);
  const eliminationCount = Number(arena.elimination_candidates_count ?? 0);
  const hasEliminations = eliminationCount > 0;

  return (
    <div className="space-y-4" data-testid="shadow-alpha-arena-panel">
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Trophy className="h-4 w-4 text-accent" aria-hidden />
              <span>影子盘竞技场 · 多策略共识焦点与优胜劣汰</span>
              <Pill tone="positive">领跑主力 {championsCount}</Pill>
              {watchCount > 0 ? <Pill tone="caution">偏弱预警 {watchCount}</Pill> : null}
              {hasEliminations ? (
                <Pill tone="negative">建议淘汰 {eliminationCount}</Pill>
              ) : null}
            </span>
          }
          description={arena.arena_headline_zh}
          aside={
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void loadArena(true)}
              >
                刷新榜单
              </Button>
              {!compactConsensusOnly && canMutate ? (
                <Button
                  variant={hasEliminations ? "primary" : "secondary"}
                  size="sm"
                  loading={pruning}
                  icon={<Scissors className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void handleAutoPrune()}
                >
                  一键淘汰触线落后模拟盘
                </Button>
              ) : null}
            </div>
          }
        />

        <div className="space-y-4 border-t border-line p-4">
          {actionBanner ? (
            <Notice tone="info" title="竞技场调度与发信回执">
              <span className="text-micro">{actionBanner}</span>
            </Notice>
          ) : null}

          {/* Section 1: Cross-Strategy Consensus Alpha Picks */}
          <div>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-label font-semibold text-ink">
                <Flame className="h-4 w-4 text-positive" aria-hidden />
                <span>独立策略家族共振焦点（同家族重复实例只计一次）</span>
                <Badge tone="neutral">{consensusPicks.length} 只</Badge>
              </div>
              {canMutate ? (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={sendingDigest}
                  icon={<Send className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void handleSendDigest()}
                >
                  发送精选速报邮件
                </Button>
              ) : (
                <Link
                  href="/login?next=/trading"
                  className="text-micro font-medium text-accentStrong hover:underline"
                >
                  管理员登录后可管理淘汰与邮件速报 →
                </Link>
              )}
            </div>

            {consensusPicks.length === 0 ? (
              <EmptyBlock
                title="暂无多策略共识持仓或新机会"
                description="点击上方「立即推演最新行情并模拟下单」，自动影子盘建仓后会在此自动汇总高共识核心标的。"
              />
            ) : (
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {consensusPicks.slice(0, compactConsensusOnly ? 6 : 9).map((pick) => (
                  <div
                    key={pick.symbol}
                    className="rounded-subcard border border-line bg-panelSolid p-3 transition-colors hover:border-accent/45"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Link
                          href={`/trend?symbol=${encodeURIComponent(pick.symbol)}`}
                          className="text-body font-bold text-ink hover:text-accentStrong hover:underline"
                        >
                          {pick.symbol}
                        </Link>
                        <Pill tone={Number(pick.strategies_count ?? 0) >= 2 ? "positive" : "accent"}>
                          {pick.status_label_zh}
                        </Pill>
                      </div>
                      <span className="num text-nano font-semibold text-accentStrong">
                        共振分 {Number(pick.conviction_score ?? 0).toFixed(0)}
                      </span>
                    </div>

                    <div className="mt-2 grid grid-cols-3 gap-1.5 rounded-control bg-panelAlt/45 px-2.5 py-1.5 text-nano">
                      <div>
                        <span className="text-muted">参考价</span>
                        <div className="num font-semibold text-ink">
                          {fmtPriceSimple(pick.latest_price, pick.market)}
                        </div>
                      </div>
                      <div>
                        <span className="text-muted">均仓权重</span>
                        <div className="num font-semibold text-ink">
                          {Number(pick.avg_target_weight_pct ?? 0).toFixed(1)}%
                        </div>
                      </div>
                      <div>
                        <span className="text-muted">止损参考</span>
                        <div className="num font-semibold text-negative">
                          {pick.invalidation_price
                            ? fmtPriceSimple(pick.invalidation_price, pick.market)
                            : "随调仓"}
                        </div>
                      </div>
                    </div>

                    <p className="mt-2 line-clamp-2 text-nano leading-relaxed text-inkSoft">
                      {pick.plain_summary_zh}
                    </p>
                    {pick.contributions && pick.contributions.length > 0 ? (
                      <details className="mt-2 rounded-control border border-line/80 bg-panelAlt/35 px-2 py-1.5 text-nano text-inkSoft">
                        <summary className="cursor-pointer font-medium text-ink">
                          共振贡献明细（{pick.strategies_count} 个家族 /{" "}
                          {pick.strategy_instance_count ?? pick.contributions.length} 个实例）
                        </summary>
                        <ul className="mt-1.5 space-y-1">
                          {pick.contributions.map((item) => (
                            <li key={`${pick.symbol}-${item.deployment_id}`}>
                              <span className="font-medium text-ink">{item.strategy_name_zh}</span>
                              <span className="text-muted">
                                {" "}· {item.strategy_family_zh} · {item.actions.join("/")} · 均仓{" "}
                                {Number(item.avg_weight_pct ?? 0).toFixed(1)}%
                                {item.deduplicated_into_family ? " · 同家族已去重" : ""}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                  </div>
                ))}
              </div>
            )}

            {defensiveCashParking.length > 0 ? (
              <div className="mt-3 rounded-control border border-line bg-panelAlt/35 px-3 py-2">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <ShieldAlert className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>防御性现金停泊（不计入主动多头共振）</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {defensiveCashParking.map((item) => (
                    <Badge key={item.symbol} tone="neutral">
                      {item.symbol} · {item.family_count} 个家族 / {item.instance_count} 个实例 · 均仓{" "}
                      {Number(item.avg_target_weight_pct ?? 0).toFixed(1)}%
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}
          </div>

          {/* Section 2: Fitness Leaderboard & Dynamic Virtual Capital Allocation */}
          {!compactConsensusOnly ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-label font-semibold text-ink">
                  <Award className="h-4 w-4 text-accent" aria-hidden />
                  <span>影子盘综合战绩排行 & 建议虚拟资金配权（优胜劣汰一目了然）</span>
                </div>
                <Button
                  href="/strategy?tab=copilot"
                  variant="ghost"
                  size="sm"
                  icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
                >
                  AI 一句话孵化新策略加入竞技场 →
                </Button>
              </div>

              {leaderboard.length === 0 ? (
                <EmptyBlock
                  title="竞技场暂无影子策略"
                  description="去「AI 一句话写策略」生成你的第一套策略并一键投入自动影子虚拟盘。"
                />
              ) : (
                <TableWrap minWidth="min-w-[680px]" tableClassName="text-left text-micro">
                  <thead>
                      <tr className="border-b border-line bg-panelAlt/45">
                        <Th>排名 / 影子策略</Th>
                        <Th align="right">综合分（结算信号/成交各≥10）</Th>
                        <Th align="right">前向模拟收益</Th>
                        <Th align="right">回撤 / 红线</Th>
                        <Th align="right">5日胜率</Th>
                        <Th align="right">建议虚拟配权</Th>
                        <Th>竞技场评级与动作</Th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {leaderboard.map((row: ShadowArenaLeaderboardItem) => {
                        const fitness =
                          row.fitness_score != null && Number.isFinite(Number(row.fitness_score))
                            ? Number(row.fitness_score)
                            : null;
                        const retPct = Number(row.total_return_pct ?? 0);
                        const ddPct = Number(row.max_drawdown_pct ?? 0);
                        const ddLimit = Number(row.max_allowed_dd_pct ?? 15);
                        const ddBudget = Number(row.drawdown_budget_used_pct ?? 0);
                        const allocPct = Number(row.recommended_allocation_pct ?? 0);
                        return (
                        <tr key={row.id} className="hover:bg-panelAlt/35">
                          <Td>
                            <div className="flex items-center gap-1.5 font-semibold text-ink">
                              <span className="num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-pill bg-panelAlt text-nano font-bold">
                                {row.rank != null ? `#${row.rank}` : "—"}
                              </span>
                              <span>{row.name_zh}</span>
                            </div>
                            <div className="mt-0.5 text-nano text-muted">
                              {labelUniversePoolZh(row.universe_ref)} · 持仓 {Number(row.open_positions_count ?? 0)} 只 · 累计成交{" "}
                              {Number(row.total_virtual_trades ?? 0)} 笔
                              {row.avg_slippage_bps != null
                                ? ` · 均滑点 ${Number(row.avg_slippage_bps).toFixed(1)} bps`
                                : ""}
                            </div>
                          </Td>
                          <Td align="right">
                            {fitness != null ? (
                              <>
                                <div className="num font-bold text-ink">{fitness.toFixed(1)}</div>
                                <div className="ml-auto mt-1 h-1.5 w-16 overflow-hidden rounded-pill bg-panelAlt">
                                  <div
                                    className={clsx(
                                      "h-full rounded-pill",
                                      fitness >= 65
                                        ? "bg-positive"
                                        : fitness >= 45
                                          ? "bg-accent"
                                          : "bg-negative",
                                    )}
                                    style={{ width: `${Math.min(100, Math.max(4, fitness))}%` }}
                                  />
                                </div>
                              </>
                            ) : (
                              <>
                                <div className="num font-semibold text-muted">待样本</div>
                                <div className="mt-0.5 text-nano text-muted">
                                  {row.fitness_evidence_status_zh || "样本不足，暂不计分"}
                                </div>
                              </>
                            )}
                          </Td>
                          <Td
                            align="right"
                            className={clsx(
                              "num font-semibold",
                              retPct >= 0 ? "text-positive" : "text-negative",
                            )}
                          >
                            {retPct >= 0 ? "+" : ""}
                            {retPct.toFixed(2)}%
                          </Td>
                          <Td align="right" className="num">
                            <span
                              className={clsx(
                                "font-medium",
                                ddBudget >= 80
                                  ? "text-negative"
                                  : ddBudget >= 50
                                    ? "text-caution"
                                    : "text-ink",
                              )}
                            >
                              -{ddPct.toFixed(1)}%
                            </span>
                            <span className="text-nano text-muted">
                              {" "}
                              / -{ddLimit.toFixed(0)}%
                            </span>
                          </Td>
                          <Td align="right" className="num text-inkSoft">
                            {row.win_rate_5d_pct != null && row.fitness_evidence_ready
                              ? `${Number(row.win_rate_5d_pct).toFixed(0)}%`
                              : "样本不足"}
                          </Td>
                          <Td align="right">
                            <span className="num font-bold text-accentStrong">
                              {fitness != null ? `${allocPct.toFixed(1)}%` : "暂不配权"}
                            </span>
                          </Td>
                          <Td>
                            <div className="flex flex-wrap items-center gap-1">
                              <Pill tone={tierTone(row.arena_tier)}>{row.arena_tier_label_zh}</Pill>
                              {row.status !== "RUNNING" ? (
                                <Badge tone="neutral">{row.status}</Badge>
                              ) : null}
                            </div>
                            <div className="mt-0.5 max-w-[260px] text-nano text-muted">
                              {row.arena_advice_zh}
                            </div>
                          </Td>
                        </tr>
                        );
                      })}
                  </tbody>
                </TableWrap>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt/40 px-3 py-2 text-nano text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <ShieldAlert className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>
                    淘汰操作仅暂停 <code>VIRTUAL_PAPER</code> 自动影子虚拟盘的新开仓，保留至少 1 套策略运行，绝不触碰任何真实券商资金。
                  </span>
                </span>
                <span className="inline-flex items-center gap-1">
                  <Mail className="h-3 w-3" aria-hidden />
                  <span>精选速报邮件支持一键直发收件箱</span>
                </span>
              </div>
            </div>
          ) : null}
        </div>
      </Card>

      <ShadowParityAndAuditPanel
        leaderboard={leaderboard}
        compactMode={compactConsensusOnly}
        onAfterGovernance={() => {
          void loadArena(true);
          onAfterPrune?.();
        }}
      />
    </div>
  );
}

export const ShadowAlphaArenaPanel = memo(ShadowAlphaArenaPanelImpl);
