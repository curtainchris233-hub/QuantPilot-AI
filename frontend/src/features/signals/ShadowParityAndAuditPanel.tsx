"use client";

import { memo, useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import {
  CheckCircle2,
  History,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  fetchShadowArenaAuditLog,
  replayDeploymentParity,
  runShadowArenaGovernanceCycle,
  type EngineArenaAuditEventItem,
  type EngineArenaAuditLogResponse,
  type EngineReplayParityResponse,
  type ShadowArenaLeaderboardItem,
} from "@/lib/api";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useResource } from "@/hooks/useResource";
import { useViewer } from "@/lib/viewer";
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
} from "@/components/ui";
import { auditEventTone } from "@/features/strategy/orthogonalHelpers";

const ARENA_AUDIT_QUERY_KEY = buildCompositeQueryKey({ domain: "shadow.arena.audit" });

function fmtShortTime(iso?: string | null): string {
  if (!iso) return "—";
  return iso.slice(0, 16).replace("T", " ");
}

function ShadowParityAndAuditPanelImpl({
  leaderboard = [],
  compactMode = false,
  onAfterGovernance,
}: {
  leaderboard?: ShadowArenaLeaderboardItem[];
  compactMode?: boolean;
  onAfterGovernance?: () => void;
}) {
  const { toast } = useToast();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;

  const runningItems = useMemo(
    () => leaderboard.filter((r) => r.status === "RUNNING"),
    [leaderboard],
  );
  const selectableItems = runningItems.length > 0 ? runningItems : leaderboard;

  const [selectedDepId, setSelectedDepId] = useState<number | null>(
    selectableItems[0]?.id ?? null,
  );
  const [lookbackBars, setLookbackBars] = useState<number>(60);
  const [replaying, setReplaying] = useState(false);
  const [parityResult, setParityResult] = useState<EngineReplayParityResponse | null>(null);

  const [runningGov, setRunningGov] = useState(false);
  const [govSummary, setGovSummary] = useState<string | null>(null);
  const [eventFilter, setEventFilter] = useState<string>("ALL");

  useEffect(() => {
    if (
      selectableItems.length > 0 &&
      (selectedDepId == null || !selectableItems.some((it) => it.id === selectedDepId))
    ) {
      setSelectedDepId(selectableItems[0].id);
    }
  }, [selectableItems, selectedDepId]);

  const {
    data: auditData = null,
    loading: auditLoading,
    errorMessage: auditError,
    refetch: refetchAudit,
  } = useResource<EngineArenaAuditLogResponse>({
    queryKey: ARENA_AUDIT_QUERY_KEY,
    queryFn: () => fetchShadowArenaAuditLog({ limit: 40 }),
    freshness: "realtime",
    errorFallback: "暂未能读取赛马守护日志",
  });

  const handleReplayParity = async () => {
    if (!canMutate || !selectedDepId) return;
    setReplaying(true);
    try {
      const res = await replayDeploymentParity(selectedDepId, { lookback_bars: lookbackBars });
      setParityResult(res);
      toast({
        tone: res.parity_verdict === "PASS" ? "success" : "warn",
        title:
          res.parity_verdict === "PASS"
            ? `同源核验通过（期末偏差 ${res.final_nav_drift_bps.toFixed(1)} 基点）`
            : `存在偏差提示（期末偏差 ${res.final_nav_drift_bps.toFixed(1)} 基点）`,
        description: res.summary_plain_zh,
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "历史加速回放核验失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setReplaying(false);
    }
  };

  const handleGovernanceCycle = async (dryRun: boolean) => {
    if (!canMutate) return;
    setRunningGov(true);
    setGovSummary(null);
    try {
      const res = await runShadowArenaGovernanceCycle({ dry_run: dryRun });
      setGovSummary(res.summary_plain_zh);
      toast({
        tone: "info",
        title: dryRun ? "赛马守护演练完成" : "赛马守护巡检完成",
        description: res.summary_plain_zh,
      });
      await refetchAudit();
      if (!dryRun) {
        onAfterGovernance?.();
      }
    } catch (err) {
      toast({
        tone: "danger",
        title: "执行守护巡检失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setRunningGov(false);
    }
  };

  const guardrails = auditData?.guardrails;
  const auditItems: EngineArenaAuditEventItem[] = useMemo(() => {
    const raw = auditData?.items ?? [];
    if (eventFilter === "ALL") return raw;
    return raw.filter((ev) => ev.event_type === eventFilter);
  }, [auditData, eventFilter]);

  if (compactMode) {
    const latest = auditData?.items?.[0];
    return (
      <div
        data-testid="shadow-governance-compact-strip"
        className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-line bg-surfaceMuted/45 px-3.5 py-2.5 text-micro"
      >
        <div className="flex flex-wrap items-center gap-2 text-inkSoft">
          <ShieldCheck className="h-4 w-4 shrink-0 text-accent" aria-hidden />
          <span className="font-medium text-ink">无人值守守护护栏：</span>
          <Badge tone="neutral">连续 {guardrails?.cooldown_days ?? 3} 日冷静期</Badge>
          <Badge tone="neutral">分市场保底 ≥{guardrails?.min_per_market_floor ?? 1} 支</Badge>
          <Badge tone="neutral">晋级相关性 &lt; {(guardrails?.max_corr_threshold ?? 0.75).toFixed(2)}</Badge>
          <Badge tone="positive">严禁触碰实盘</Badge>
        </div>
        {latest ? (
          <div className="flex items-center gap-1.5 text-nano text-muted">
            <Pill tone={auditEventTone(latest.event_type)}>{latest.event_type_label_zh}</Pill>
            <span className="max-w-[260px] truncate">{latest.strategy_name_zh}</span>
          </div>
        ) : (
          <span className="text-nano text-muted">当前舰队运行平稳，暂无淘汰或补位记录</span>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4" data-testid="shadow-parity-and-audit-panel">
      {/* Card 1: Accelerated Shadow Replay & Backtest <-> Shadow Parity Audit */}
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-accent" aria-hidden />
              <span>回测与模拟盘同源偏差核验（加速历史回放）</span>
              {parityResult ? (
                <Pill tone={parityResult.parity_verdict === "PASS" ? "positive" : "caution"}>
                  {parityResult.parity_verdict === "PASS" ? "同源一致" : "偏差提示"}
                </Pill>
              ) : null}
            </span>
          }
          description="在隔离的临时模拟账本中逐日回放最近交易日，核对历史回测与影子模拟盘的净值偏差、成交笔数、风控止损与资金账本守恒，绝不影响正在运行的正式模拟盘。"
        />
        <div className="space-y-3 border-t border-line p-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <label className="flex items-center gap-1.5 text-micro text-inkSoft">
              <span>选择策略</span>
              <select
                aria-label="选择要回放核验的模拟盘策略"
                value={selectedDepId ?? ""}
                onChange={(e) => setSelectedDepId(Number(e.target.value) || null)}
                className="min-h-[38px] rounded-[10px] border border-line bg-surface px-2.5 py-1.5 text-micro text-ink"
              >
                {selectableItems.length === 0 ? (
                  <option value="">暂无运行中的模拟盘</option>
                ) : (
                  selectableItems.map((it) => (
                    <option key={it.id} value={it.id}>
                      #{it.rank} {it.name_zh}
                    </option>
                  ))
                )}
              </select>
            </label>

            <label className="flex items-center gap-1.5 text-micro text-inkSoft">
              <span>回放区间</span>
              <select
                aria-label="选择历史加速回放天数"
                value={lookbackBars}
                onChange={(e) => setLookbackBars(Number(e.target.value) || 60)}
                className="min-h-[38px] rounded-[10px] border border-line bg-surface px-2.5 py-1.5 text-micro text-ink"
              >
                <option value={30}>近 30 个交易日</option>
                <option value={60}>近 60 个交易日</option>
                <option value={90}>近 90 个交易日</option>
              </select>
            </label>

            {canMutate ? (
              <Button
                variant="primary"
                size="sm"
                loading={replaying}
                disabled={!selectedDepId}
                icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleReplayParity()}
              >
                一键执行历史回放核验
              </Button>
            ) : (
              <span className="text-nano text-muted">
                当前为公开只读浏览模式，管理员登录后可实时发起隔离历史回放核验
              </span>
            )}
          </div>

          {parityResult ? (
            <div className="space-y-3 rounded-[12px] border border-line bg-surfaceMuted/40 p-3">
              <div className="grid grid-cols-2 gap-2.5 text-micro tabular-nums sm:grid-cols-5">
                <div>
                  <div className="text-nano text-muted">期末净值偏差</div>
                  <div
                    className={clsx(
                      "font-semibold",
                      parityResult.parity_verdict === "PASS" ? "text-positive" : "text-caution",
                    )}
                  >
                    {parityResult.final_nav_drift_bps.toFixed(1)} 基点
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">最大单日偏差</div>
                  <div className="font-semibold text-ink">
                    {parityResult.max_nav_drift_bps.toFixed(1)} 基点
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">回测 vs 模拟收益</div>
                  <div className="font-semibold text-ink">
                    {parityResult.backtest_return_pct >= 0 ? "+" : ""}
                    {parityResult.backtest_return_pct.toFixed(2)}% /{" "}
                    {parityResult.shadow_return_pct >= 0 ? "+" : ""}
                    {parityResult.shadow_return_pct.toFixed(2)}%
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">账本资金守恒误差</div>
                  <div className="font-semibold text-positive">
                    {parityResult.ledger_max_conservation_error.toFixed(4)}
                  </div>
                </div>
                <div>
                  <div className="text-nano text-muted">模拟成交 / 止损</div>
                  <div className="font-semibold text-ink">
                    {parityResult.shadow_filled_orders} 笔 / {parityResult.shadow_risk_stop_count} 次
                  </div>
                </div>
              </div>
              <p className="text-micro leading-relaxed text-inkSoft">
                {parityResult.summary_plain_zh}
              </p>
            </div>
          ) : null}
        </div>
      </Card>

      {/* Card 2: Unattended Institutional-Guardrail Arena Governance Audit Log */}
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <History className="h-4 w-4 text-accent" aria-hidden />
              <span>无人值守赛马守护日志（机构级安全护栏）</span>
              <Pill tone="positive">仅限影子虚拟盘</Pill>
            </span>
          }
          description="定时任务自动按统一纪律巡检虚拟模拟盘：连续 3 个巡检日触线才暂停淘汰，每市场至少保底 1 支不清空，晋级补位须实证通过且与在跑策略相关性低于 0.75。"
          aside={
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void refetchAudit()}
              >
                刷新日志
              </Button>
              {canMutate ? (
                <>
                  <Button
                    variant="secondary"
                    size="sm"
                    loading={runningGov}
                    onClick={() => void handleGovernanceCycle(true)}
                  >
                    演练巡检
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    loading={runningGov}
                    icon={<ShieldAlert className="h-3.5 w-3.5" aria-hidden />}
                    onClick={() => void handleGovernanceCycle(false)}
                  >
                    立即执行守护巡检
                  </Button>
                </>
              ) : null}
            </div>
          }
        />

        <div className="space-y-3 border-t border-line p-4">
          {/* Active Institutional Guardrail Summary */}
          <div className="flex flex-wrap items-center gap-2 text-nano">
            <Badge tone="accent">
              冷静期：连续 {guardrails?.cooldown_days ?? 3} 日
            </Badge>
            <Badge tone="positive">
              分市场保底：≥ {guardrails?.min_per_market_floor ?? 1} 支
            </Badge>
            <Badge tone="neutral">
              在跑上限：≤ {guardrails?.max_active_cap ?? 10} 支
            </Badge>
            <Badge tone="caution">
              晋级相关性红线：&lt; {(guardrails?.max_corr_threshold ?? 0.75).toFixed(2)}
            </Badge>
          </div>

          {govSummary ? (
            <Notice tone="info" title="本次守护巡检回执">
              <span className="text-micro">{govSummary}</span>
            </Notice>
          ) : null}

          {/* Event Type Filter */}
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="按事件类型筛选守护日志">
            {(
              [
                { id: "ALL", label: "全部记录" },
                { id: "AUTO_ELIMINATE", label: "自动淘汰" },
                { id: "AUTO_PROMOTE", label: "自动晋级" },
                { id: "COOLDOWN_TICK", label: "冷静期观察" },
                { id: "GUARDRAIL_BLOCKED", label: "护栏拦截" },
              ] as { id: string; label: string }[]
            ).map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setEventFilter(f.id)}
                className={clsx(
                  "min-h-[34px] rounded-[8px] border px-2.5 py-1 text-nano font-medium transition-colors",
                  eventFilter === f.id
                    ? "border-accent bg-accentSoft text-accent"
                    : "border-line bg-surface text-inkSoft hover:border-lineStrong",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>

          {auditLoading && !auditData ? (
            <LoadingBlock label="正在读取赛马守护审计日志…" rows={2} />
          ) : auditError && !auditData ? (
            <ErrorBlock message={auditError} onRetry={() => void refetchAudit()} />
          ) : auditItems.length === 0 ? (
            <EmptyBlock
              title="暂无符合条件的守护记录"
              description="当前模拟盘整体平稳运行，未触发淘汰、冷静期或护栏拦截事件。"
            />
          ) : (
            <div className="space-y-2">
              {auditItems.slice(0, 15).map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-col gap-1 rounded-[10px] border border-line bg-surfaceMuted/35 px-3 py-2.5 text-micro"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Pill tone={auditEventTone(ev.event_type)}>{ev.event_type_label_zh}</Pill>
                      <Badge tone="neutral">{ev.market_group_label_zh}</Badge>
                      <span className="font-semibold text-ink">{ev.strategy_name_zh}</span>
                    </div>
                    <span className="text-nano tabular-nums text-muted">
                      {fmtShortTime(ev.created_at)}
                    </span>
                  </div>
                  <p className="text-micro leading-relaxed text-inkSoft">{ev.reason_zh}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}

export const ShadowParityAndAuditPanel = memo(ShadowParityAndAuditPanelImpl);
