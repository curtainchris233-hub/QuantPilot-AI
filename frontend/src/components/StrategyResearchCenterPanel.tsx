"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Activity,
  Archive,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Cpu,
  FileSearch,
  FlaskConical,
  Lock,
  Play,
  RefreshCw,
  Rocket,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  approveVersionForLive,
  evaluateCausalFactors,
  evaluateRDCustomExpression,
  fetchExperimentTrials,
  fetchRDAgentOverview,
  fetchStrategyFamilies,
  fetchStrategyLabOverview,
  fetchValidationReport,
  promoteVersionToShadow,
  retireStrategyVersionApi,
  run12StageVerification,
  run8FamilyArena,
  runControlledRDDiscovery,
  triggerStrategyDriftCheck,
  type ArenaBenchmarkResponse,
  type CausalFactorEvalResponse,
  type RDAgentOverviewResponse,
  type StrategyExperimentItem,
  type StrategyFamilySpec,
  type StrategyLabOverviewResponse,
  type StrategyLeaderboardRow,
  type StrategyValidationReport,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtNumber,
  fmtPct,
  formatDateTime,
} from "@/components/ui";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";

type Props = {
  symbol: string;
  strategyId: string;
  period: string;
  initialCapital: number;
  commission: number;
  slippagePct: number;
  stopLossPct: number | null;
  takeProfitPct: number | null;
  cooldownBars: number;
};

const LIFECYCLE_META: Record<string, { label: string; tone: PillTone }> = {
  RESEARCH: { label: "研究候选 (禁实盘)", tone: "neutral" },
  VALIDATED: { label: "前10阶已验真", tone: "accent" },
  SHADOW_RUNNING: { label: "影子盘前向验证中", tone: "caution" },
  SHADOW_PASSED: { label: "影子盘达标待审", tone: "positive" },
  APPROVED_LIVE: { label: "已准入实盘", tone: "positive" },
  PAUSED_DRIFT: { label: "漂移自动冻结", tone: "negative" },
  RETIRED: { label: "已淘汰退役", tone: "negative" },
};

const STAGE_TONE: Record<string, PillTone> = {
  PASS: "positive",
  FAIL: "negative",
  WARN: "caution",
  PENDING: "neutral",
};

const STAGE_LABEL: Record<string, string> = {
  PASS: "通过",
  FAIL: "未通过",
  WARN: "警示",
  PENDING: "待前向/人工准入",
};

const TRIAGE_META: Record<string, { label: string; tone: PillTone }> = {
  VERIFIED_ACTIVE: { label: "继续使用/跟踪", tone: "positive" },
  CONTINUE_RESEARCH: { label: "继续研究隔离", tone: "caution" },
  RETIRE_RECOMMENDED: { label: "建议淘汰/停用", tone: "negative" },
};

const RD_VERDICT_META: Record<string, { label: string; tone: PillTone }> = {
  PROMOTED_TO_SHADOW_CANDIDATE: { label: "胜出·影子候选(禁实盘)", tone: "positive" },
  ELIMINATED_DEV: { label: "开发集淘汰", tone: "negative" },
  ELIMINATED_HOLDOUT: { label: "保留集淘汰", tone: "negative" },
  SANDBOX_REJECTED: { label: "AST 沙箱拦截", tone: "caution" },
  HOLDOUT_BUDGET_BLOCKED: { label: "保留集额度阻断", tone: "neutral" },
};

export function StrategyResearchCenterPanel({
  symbol,
  strategyId,
  period,
  initialCapital,
  commission,
  slippagePct,
  stopLossPct,
  takeProfitPct,
  cooldownBars,
}: Props) {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const [subView, setSubView] = useState<"leaderboard" | "scorecard" | "factors_arena" | "rd_agent" | "experiments">(
    "leaderboard",
  );
  const [triageFilter, setTriageFilter] = useState<"ALL" | "VERIFIED_ACTIVE" | "CONTINUE_RESEARCH" | "RETIRE_RECOMMENDED">("ALL");

  const [overview, setOverview] = useState<StrategyLabOverviewResponse | null>(null);
  const [loadingOverview, setLoadingOverview] = useState(true);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const [partialError, setPartialError] = useState<string | null>(null);
  const [requiresLogin, setRequiresLogin] = useState(false);

  const [experiments, setExperiments] = useState<StrategyExperimentItem[]>([]);
  const [expTotalTrials, setExpTotalTrials] = useState(0);
  const [expFailedCount, setExpFailedCount] = useState(0);
  const [experimentsReady, setExperimentsReady] = useState(false);

  const [families, setFamilies] = useState<StrategyFamilySpec[]>([]);
  const [familiesReady, setFamiliesReady] = useState(false);
  const [factorEval, setFactorEval] = useState<CausalFactorEvalResponse | null>(null);
  const [evaluatingFactors, setEvaluatingFactors] = useState(false);
  const [arenaResult, setArenaResult] = useState<ArenaBenchmarkResponse | null>(null);
  const [runningArena, setRunningArena] = useState(false);

  const [rdOverview, setRdOverview] = useState<RDAgentOverviewResponse | null>(null);
  const [rdReady, setRdReady] = useState(false);
  const [runningRD, setRunningRD] = useState(false);
  const [customExpr, setCustomExpr] = useState(
    "safe_div(ts_delta(close, 20), ts_std(ret1, 20) * close + 1e-6) + 0.3 * ts_decay_linear(clv, 5)",
  );
  const [customTitle, setCustomTitle] = useState("波动率缩放动量 + 尾盘承接自定义假设");
  const [evaluatingExpr, setEvaluatingExpr] = useState(false);

  const [activeReport, setActiveReport] = useState<StrategyValidationReport | null>(null);
  const [twelveDetailOpen, setTwelveDetailOpen] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [busyVersionId, setBusyVersionId] = useState<number | null>(null);
  const [checkingDrift, setCheckingDrift] = useState(false);

  // Inline Stage-12 sign-off input (zero blocking browser dialogs)
  const [signingVersionId, setSigningVersionId] = useState<number | null>(null);
  const [reviewerName, setReviewerName] = useState("OwnerAdmin");

  const loginRedirectUrl = "/login?next=%2Fstrategy%3Ftab%3Dgovernance";

  const loadAll = useCallback(async () => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      setRequiresLogin(true);
      setLoadingOverview(false);
      setOverview(null);
      setExperiments([]);
      setFamilies([]);
      setRdOverview(null);
      setPartialError(null);
      setExperimentsReady(false);
      setFamiliesReady(false);
      setRdReady(false);
      return;
    }
    setLoadingOverview(true);
    setOverviewError(null);
    setPartialError(null);
    setRequiresLogin(false);
    setOverview(null);
    setExperiments([]);
    setFamilies([]);
    setRdOverview(null);
    setExperimentsReady(false);
    setFamiliesReady(false);
    setRdReady(false);

    const [overviewResult, experimentsResult, familiesResult, rdResult] =
      await Promise.allSettled([
        fetchStrategyLabOverview(),
        fetchExperimentTrials(45),
        fetchStrategyFamilies(),
        fetchRDAgentOverview(10, 30),
      ]);
    const errors: string[] = [];
    const reasons: unknown[] = [];

    if (overviewResult.status === "fulfilled") {
      setOverview(overviewResult.value);
    } else {
      reasons.push(overviewResult.reason);
      setOverviewError(
        overviewResult.reason instanceof ApiError
          ? overviewResult.reason.message
          : "加载策略排行榜失败",
      );
      errors.push("策略排行榜");
    }
    if (experimentsResult.status === "fulfilled") {
      setExperiments(experimentsResult.value.items || []);
      setExpTotalTrials(experimentsResult.value.total_trials_searched || 0);
      setExpFailedCount(experimentsResult.value.failed_or_eliminated_count || 0);
      setExperimentsReady(true);
    } else {
      reasons.push(experimentsResult.reason);
      errors.push("研究试验台账");
    }
    if (familiesResult.status === "fulfilled") {
      setFamilies(familiesResult.value.items || []);
      setFamiliesReady(true);
    } else {
      reasons.push(familiesResult.reason);
      errors.push("策略族目录");
    }
    if (rdResult.status === "fulfilled") {
      setRdOverview(rdResult.value);
      setRdReady(true);
    } else {
      reasons.push(rdResult.reason);
      errors.push("RD-Agent 概览");
    }
    if (reasons.some((reason) => reason instanceof ApiError && reason.code === "ADMIN_ROLE_REQUIRED")) {
      setRequiresLogin(true);
    }
    setPartialError(errors.length > 0 ? `${errors.join("、")}未返回` : null);
    setLoadingOverview(false);
  }, [viewerReady, canAccessPrivate]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleRunRD = async () => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    const cleanSym = symbol.trim().toUpperCase() || "QQQ";
    setRunningRD(true);
    try {
      const effPeriod = period === "6mo" || period === "1y" ? "2y" : period;
      const res = await runControlledRDDiscovery({
        symbol: cleanSym,
        period: effPeriod,
        max_iterations: 4,
        holdout_budget: 1,
        use_llm: false,
      });
      setSubView("rd_agent");
      await loadAll();
      toast({
        tone: res.session.candidates_passed_holdout > 0 ? "success" : "warn",
        title: `RD-Agent 受控研发闭环完成 (${res.session.candidates_passed_holdout}/${res.session.candidates_generated} 胜出)`,
        description: res.session.summary_zh,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "RD-Agent 自动研发执行失败",
        description: (e as ApiError).message,
      });
    } finally {
      setRunningRD(false);
    }
  };

  const handleEvaluateCustomExpr = async () => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    const cleanSym = symbol.trim().toUpperCase() || "QQQ";
    const expr = customExpr.trim();
    if (!expr) return;
    setEvaluatingExpr(true);
    try {
      const effPeriod = period === "6mo" || period === "1y" ? "2y" : period;
      const res = await evaluateRDCustomExpression({
        symbol: cleanSym,
        period: effPeriod,
        expression: expr,
        title_zh: customTitle.trim() || "自定义因果因子假设",
        unlock_holdout: false,
      });
      setSubView("rd_agent");
      await loadAll();
      const first = res.hypotheses[0];
      toast({
        tone: first?.sandbox_passed ? (first.dev_passed ? "success" : "warn") : "danger",
        title: `AST 安全沙箱验证：${first?.verdict || "DONE"}`,
        description: first?.feedback_zh || res.session.summary_zh,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "自定义表达式沙箱验真被拦截",
        description: (e as ApiError).message,
      });
    } finally {
      setEvaluatingExpr(false);
    }
  };

  const handleEvaluateFactors = async () => {
    const cleanSym = symbol.trim().toUpperCase() || "NVDA";
    setEvaluatingFactors(true);
    try {
      const effPeriod = period === "6mo" || period === "1y" ? "2y" : period;
      const res = await evaluateCausalFactors({ symbol: cleanSym, period: effPeriod, horizon: 5, cost_bps: 10 });
      setFactorEval(res);
      setSubView("factors_arena");
      toast({
        tone: res.success ? "success" : "warn",
        title: `${cleanSym} 因果因子 IC / RankIC 检验完成`,
        description: res.success
          ? `共发现 ${res.effective_count || 0} 个显著有效因子 · ${res.causality_audit?.reason_zh || ""}`
          : res.reason || "样本不足",
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "因果因子检验失败",
        description: (e as ApiError).message,
      });
    } finally {
      setEvaluatingFactors(false);
    }
  };

  const handleRunArena = async () => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    const cleanSym = symbol.trim().toUpperCase() || "QQQ";
    setRunningArena(true);
    try {
      const effPeriod = period === "6mo" || period === "1y" ? "2y" : period;
      const res = await run8FamilyArena({ symbol: cleanSym, period: effPeriod, include_cross_market: true });
      setArenaResult(res);
      setSubView("factors_arena");
      await loadAll();
      toast({
        tone: res.validated_count > 0 ? "success" : "warn",
        title: `八大策略族 12 阶同台比武完成 (${res.validated_count}/${res.families_total} 通过)`,
        description: res.honesty_statement_zh,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "八大策略族比武失败",
        description: (e as ApiError).message,
      });
    } finally {
      setRunningArena(false);
    }
  };

  const handleRun12Stage = async () => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    const cleanSym = symbol.trim().toUpperCase();
    if (!cleanSym) return;
    setVerifying(true);
    try {
      const effPeriod = period === "6mo" || period === "1y" ? "2y" : period;
      const report = await run12StageVerification({
        symbol: cleanSym,
        strategy_id: strategyId,
        period: effPeriod,
        interval: "1d",
        initial_capital: initialCapital,
        commission,
        slippage_pct: slippagePct,
        stop_loss_pct: stopLossPct,
        take_profit_pct: takeProfitPct,
        cooldown_bars: cooldownBars,
      });
      setActiveReport(report);
      setSubView("scorecard");
      await loadAll();
      toast({
        tone: report.core_10_passed ? "success" : "warn",
        title: `12 阶可信验真完成 · ${report.overall_status}`,
        description: report.recommendation_zh || `通过 ${report.passed_stages_count}/12 阶`,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "12 阶策略验真执行失败",
        description: (e as ApiError).message || "请检查标的行情长度（建议至少 2 年日线）。",
      });
    } finally {
      setVerifying(false);
    }
  };

  const handleInspectReport = async (reportId: number) => {
    try {
      const rep = await fetchValidationReport(reportId);
      setActiveReport(rep);
      setSubView("scorecard");
    } catch (e) {
      toast({
        tone: "danger",
        title: "读取验证报告失败",
        description: (e as ApiError).message,
      });
    }
  };

  const handlePromoteShadow = async (row: StrategyLeaderboardRow) => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    setBusyVersionId(row.id);
    try {
      const res = await promoteVersionToShadow(row.id, {
        symbol: row.target_symbol || symbol || "NVDA",
        initial_capital: initialCapital,
      });
      await loadAll();
      toast({
        tone: "success",
        title: `已晋级实时影子盘「${res.shadow_session.name}」`,
        description: "第 11 阶前向考核启动：须累计 ≥14 天且 ≥10 笔闭环成交。",
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "晋级影子盘被拦截",
        description: (e as ApiError).message,
      });
    } finally {
      setBusyVersionId(null);
    }
  };

  const handleApproveLive = async (versionId: number) => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    setBusyVersionId(versionId);
    try {
      const res = await approveVersionForLive(versionId, {
        approved_by: reviewerName.trim() || "OwnerAdmin",
        approval_note: "人工复核 1–11 阶通过后签署实盘准入",
      });
      setSigningVersionId(null);
      await loadAll();
      toast({
        tone: "success",
        title: `策略版本 ${res.version.version_tag} 已获实盘准入`,
        description: "已解锁 APPROVED_LIVE 生命周期状态。",
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "实盘准入签署被硬闸门拒绝",
        description: (e as ApiError).message,
      });
    } finally {
      setBusyVersionId(null);
    }
  };

  const handleRetire = async (row: StrategyLeaderboardRow) => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    setBusyVersionId(row.id);
    try {
      await retireStrategyVersionApi(row.id, "样本外风险调整收益不达标或发生漂移，主动淘汰归档");
      await loadAll();
      toast({
        tone: "warn",
        title: `已淘汰下线 ${row.version_tag}`,
        description: "关联影子盘、机器人与实盘授权已同步停用，历史试验账本永久保留。",
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "淘汰操作失败",
        description: (e as ApiError).message,
      });
    } finally {
      setBusyVersionId(null);
    }
  };

  const handleDriftCheck = async () => {
    if (!canAccessPrivate) {
      router.push(loginRedirectUrl);
      return;
    }
    setCheckingDrift(true);
    try {
      const res = await triggerStrategyDriftCheck();
      await loadAll();
      toast({
        tone: res.auto_paused_versions.length > 0 ? "warn" : "success",
        title: "策略绩效漂移巡检完成",
        description:
          res.auto_paused_versions.length > 0
            ? `自动冻结漂移越界版本：${res.auto_paused_versions.join(", ")}`
            : `检查完成，新增漂移记录 ${res.events_count} 条，无越界停机策略。`,
      });
    } catch (e) {
      toast({
        tone: "danger",
        title: "漂移巡检失败",
        description: (e as ApiError).message,
      });
    } finally {
      setCheckingDrift(false);
    }
  };

  if (requiresLogin) {
    return (
      <Card>
        <EmptyBlock
          title="策略研究中心需要管理员登录"
          description="登录后可查看研究记录和策略验证报告。访客可以在「单股深度回测」试用公开策略。"
          action={<Link className="font-medium text-accent underline" href="/login">管理员登录</Link>}
        />
      </Card>
    );
  }

  const counts = overview?.counts;
  const rows: StrategyLeaderboardRow[] = (() => {
    if (!overview) return [];
    if (triageFilter === "VERIFIED_ACTIVE") return overview.triage.verified_active;
    if (triageFilter === "CONTINUE_RESEARCH") return overview.triage.continue_research;
    if (triageFilter === "RETIRE_RECOMMENDED") return overview.triage.retire_recommended;
    const retireIds = new Set(overview.triage.retire_recommended.map((r) => r.id));
    const verifiedIds = new Set(overview.triage.verified_active.map((r) => r.id));
    return overview.leaderboard.map((r) => ({
      ...r,
      triage_bucket: retireIds.has(r.id)
        ? "RETIRE_RECOMMENDED"
        : verifiedIds.has(r.id)
          ? "VERIFIED_ACTIVE"
          : "CONTINUE_RESEARCH",
    }));
  })();

  return (
    <div className="space-y-3">
      {/* Core North-Star Banner & 6-Stage / 12-Stage Action Trigger */}
      <Card>
        <CardHeader
          icon={<ShieldCheck className="h-4 w-4 text-accent" aria-hidden />}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>策略严选与防过拟合验证中心</span>
              <Badge tone="accent">次日开盘价真实撮合</Badge>
              <Pill tone="neutral">防过拟合硬门槛</Pill>
            </span>
          }
          description="完整覆盖「1. 提出思路 → 2. 扣费回测 → 3. 未来行情模拟检验 → 4. 压力测试 → 5. 零资金影子盘 → 6. 授权与熔断」六步筛选，过滤只在历史里碰巧好看的策略。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                loading={evaluatingFactors}
                onClick={handleEvaluateFactors}
                icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
              >
                因子 IC 检验
              </Button>
              <Button
                size="sm"
                variant="secondary"
                loading={runningArena}
                onClick={handleRunArena}
                title={!canAccessPrivate ? "管理员登录后可启动八大策略族比武写入数据库" : undefined}
                icon={
                  !canAccessPrivate ? (
                    <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                  ) : (
                    <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                  )
                }
              >
                八大策略族比武
              </Button>
              <Button
                size="sm"
                variant="secondary"
                loading={runningRD}
                onClick={handleRunRD}
                title={!canAccessPrivate ? "管理员登录后可运行受控 RD-Agent 自动研发" : undefined}
                icon={
                  !canAccessPrivate ? (
                    <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                  ) : (
                    <Cpu className="h-3.5 w-3.5 text-accent" aria-hidden />
                  )
                }
              >
                RD-Agent 自动研发
              </Button>
              {canAccessPrivate ? (
                <Button
                  size="sm"
                  variant="secondary"
                  loading={checkingDrift}
                  onClick={handleDriftCheck}
                  icon={<Activity className="h-3.5 w-3.5" aria-hidden />}
                >
                  漂移巡检
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void loadAll()}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              >
                刷新
              </Button>
              <Button
                size="sm"
                variant="primary"
                loading={verifying}
                onClick={handleRun12Stage}
                title={!canAccessPrivate ? "管理员登录后可签发新的 12 阶正式验证报告" : undefined}
                icon={
                  !canAccessPrivate ? (
                    <Lock className="h-3.5 w-3.5" aria-hidden />
                  ) : (
                    <Play className="h-3.5 w-3.5" aria-hidden />
                  )
                }
              >
                {canAccessPrivate ? `对 ${symbol || "当前标的"} 运行 12 阶全链路验真` : "登录解锁 12 阶正式验真"}
              </Button>
            </div>
          }
        />

        {counts ? (
          <div className="grid grid-cols-2 gap-px border-t border-line bg-line lg:grid-cols-5 [&>div]:bg-panel">
            <Metric
              label="已验真策略 / 实盘准入"
              value={`${counts.verified_active} / ${counts.approved_live}`}
              hint="仅已验真版本可发正式信号"
            />
            <Metric
              label="继续研究候选池"
              value={String(counts.continue_research)}
              hint="严格隔离为研究用途"
            />
            <Metric
              label="建议淘汰 / 已冻结"
              value={String(counts.retire_recommended)}
              hint="过拟合、泄漏或回撤阵亡"
            />
            <Metric
              label="累计试验搜索次数 N"
              value={String(counts.total_trials_searched || expTotalTrials)}
              hint={`含失败/淘汰 ${expFailedCount} 笔 · 驱动 DSR`}
            />
            <Metric
              label="实时绩效漂移预警"
              value={String(counts.active_drift_alerts)}
              hint="超限自动冻结版本并推送 L1"
            />
          </div>
        ) : null}
      </Card>

      {/* Sub-navigation */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SegmentedTabs
          ariaLabel="策略研究中心视图"
          size="sm"
          value={subView}
          onChange={setSubView}
          items={[
            { id: "leaderboard", label: "策略有效性与淘汰排行榜" },
            {
              id: "scorecard",
              label: activeReport ? `六阶/12阶报告 (${activeReport.symbol})` : "六阶晋级与 12 阶审计卡",
            },
            {
              id: "factors_arena",
              label: familiesReady
                ? `因果因子 & 策略族 (${families.length})`
                : "因果因子 & 策略族（数量未返回）",
            },
            {
              id: "rd_agent",
              label:
                rdReady && rdOverview
                  ? `RD-Agent 自动研发 (${rdOverview.counts.total_hypotheses})`
                  : "RD-Agent 自动研发（数量未返回）",
            },
            {
              id: "experiments",
              label: experimentsReady
                ? `不可删改研究试验台账 (${experiments.length})`
                : "不可删改研究试验台账（数量未返回）",
            },
          ]}
        />

        {subView === "leaderboard" ? (
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ["ALL", "全部版本"],
                ["VERIFIED_ACTIVE", "继续使用"],
                ["CONTINUE_RESEARCH", "继续研究"],
                ["RETIRE_RECOMMENDED", "建议淘汰"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setTriageFilter(key)}
                className={`rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast ${
                  triageFilter === key
                    ? "border-accent bg-accent/10 text-accentStrong"
                    : "border-line bg-panelSolid text-muted hover:text-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      {partialError ? (
        <Notice tone="warn" title="部分策略研究数据未返回">
          <span className="text-micro">
            {partialError}。对应旧内容已清空；页面不会用静态数量或过期台账补齐。
          </span>
        </Notice>
      ) : null}

      {/* ================================================= VIEW 1: LEADERBOARD & TRIAGE */}
      {subView === "leaderboard" ? (
        <Card>
          {loadingOverview ? (
            <LoadingBlock label="正在加载不可变策略版本、样本外验真与淘汰分流排行榜…" rows={5} />
          ) : overviewError ? (
            <ErrorBlock title="策略排行榜加载失败" message={overviewError} onRetry={() => void loadAll()} />
          ) : rows.length === 0 ? (
            <EmptyBlock
              title="当前分流筛选下暂无策略版本"
              description="可切换筛选标签，或前往「单标深度回测」体验任意策略。"
            />
          ) : (
            <>
              <TableWrap minWidth="min-w-[920px]">
                  <thead>
                    <tr className="border-b border-line bg-panelAlt/60">
                      <Th>策略版本 / 家族</Th>
                      <Th>生命周期</Th>
                      <Th>治理结论</Th>
                      <Th className="text-right">可信分</Th>
                      <Th className="text-right">净 OOS Sharpe</Th>
                      <Th className="text-right">DSR / PBO</Th>
                      <Th className="text-right">2x成本收益</Th>
                      <Th className="text-right">试验数 N</Th>
                      <Th>第11阶影子盘进度</Th>
                      <Th className="text-right">查看 / 治理</Th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {rows.map((row) => {
                      const lc = LIFECYCLE_META[row.lifecycle_state] || {
                        label: row.lifecycle_state,
                        tone: "neutral" as PillTone,
                      };
                      const trMeta = TRIAGE_META[row.triage_bucket || "CONTINUE_RESEARCH"] || TRIAGE_META.CONTINUE_RESEARCH;
                      const vs = row.validation_summary;
                      const busy = busyVersionId === row.id;

                      return (
                        <tr key={row.id} className="hover:bg-accent/[0.025]">
                          <Td>
                            <div className="space-y-0.5">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-semibold text-ink">{row.strategy_name}</span>
                                <Pill tone="neutral">{row.timeframe}</Pill>
                              </div>
                              <div className="num text-nano text-muted">
                                {row.version_tag}
                                {vs?.symbol ? ` · 验真标的 ${vs.symbol}` : ""}
                                {row.holdout_eval_count > 1 ? " · 保留集重复调用警告" : ""}
                              </div>
                              <div className="line-clamp-1 max-w-[280px] text-nano text-inkSoft" title={row.economic_rationale}>
                                {row.economic_rationale}
                              </div>
                            </div>
                          </Td>
                          <Td>
                            <Pill tone={lc.tone}>{lc.label}</Pill>
                          </Td>
                          <Td>
                            <Pill tone={trMeta.tone}>{trMeta.label}</Pill>
                          </Td>
                          <Td className="num text-right font-semibold text-ink">
                            {vs ? fmtNumber(row.credibility_score, 1) : "—"}
                          </Td>
                          <Td className="num text-right font-semibold">
                            {vs?.oos_sharpe != null ? fmtNumber(vs.oos_sharpe, 2) : "未验真"}
                          </Td>
                          <Td className="num text-right text-micro">
                            {vs ? (
                              <span>
                                {vs.dsr_pct != null ? `${fmtNumber(vs.dsr_pct, 1)}%` : "—"} /{" "}
                                {vs.pbo != null ? `${fmtNumber(vs.pbo * 100, 1)}%` : "—"}
                              </span>
                            ) : (
                              "—"
                            )}
                          </Td>
                          <Td className="num text-right">
                            {vs?.stress_2x_return_pct != null ? fmtPct(vs.stress_2x_return_pct) : "—"}
                          </Td>
                          <Td className="num text-right text-micro">
                            {row.cumulative_trials}
                          </Td>
                          <Td>
                            <div className="text-nano text-inkSoft">
                              {row.shadow_gate.passed ? (
                                <span className="font-medium text-up">
                                  已达标 ({row.shadow_gate.elapsed_days}d / {row.shadow_gate.closed_trades}笔)
                                </span>
                              ) : (
                                <span className="text-muted">
                                  {row.shadow_gate.elapsed_days}/{row.shadow_gate.min_days}天 ·{" "}
                                  {row.shadow_gate.closed_trades}/{row.shadow_gate.min_trades}笔
                                </span>
                              )}
                            </div>
                          </Td>
                          <Td className="text-right">
                            <div className="flex flex-wrap items-center justify-end gap-1">
                              {vs?.validation_id ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => void handleInspectReport(vs.validation_id)}
                                  icon={<FileSearch className="h-3 w-3" aria-hidden />}
                                >
                                  查看报告
                                </Button>
                              ) : null}
                              {canAccessPrivate && row.lifecycle_state === "VALIDATED" ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  loading={busy}
                                  onClick={() => void handlePromoteShadow(row)}
                                  icon={<Rocket className="h-3 w-3 text-accent" aria-hidden />}
                                >
                                  晋级影子盘
                                </Button>
                              ) : null}
                              {canAccessPrivate && row.lifecycle_state === "SHADOW_PASSED" ? (
                                signingVersionId === row.id ? (
                                  <div className="flex items-center gap-1">
                                    <input
                                      value={reviewerName}
                                      onChange={(e) => setReviewerName(e.target.value)}
                                      placeholder="审核人"
                                      className="w-24 rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink"
                                    />
                                    <Button
                                      size="sm"
                                      variant="primary"
                                      loading={busy}
                                      onClick={() => void handleApproveLive(row.id)}
                                    >
                                      确认签署
                                    </Button>
                                  </div>
                                ) : (
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() => setSigningVersionId(row.id)}
                                    icon={<ClipboardCheck className="h-3 w-3" aria-hidden />}
                                  >
                                    人工实盘准入
                                  </Button>
                                )
                              ) : null}
                              {canAccessPrivate && row.lifecycle_state !== "RETIRED" ? (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  loading={busy}
                                  onClick={() => void handleRetire(row)}
                                  icon={<Archive className="h-3 w-3" aria-hidden />}
                                >
                                  淘汰
                                </Button>
                              ) : null}
                            </div>
                          </Td>
                        </tr>
                      );
                    })}
                  </tbody>
              </TableWrap>

              {overview?.recent_drift_events?.length ? (
                <div className="border-t border-line px-4 py-3">
                  <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-ink">
                    <ShieldAlert className="h-3.5 w-3.5 text-down" aria-hidden />
                    近期实盘 / 影子盘预期偏差与失效停机记录
                  </div>
                  <ul className="space-y-1 text-micro text-inkSoft">
                    {overview.recent_drift_events.slice(0, 4).map((d) => (
                      <li key={d.id} className="flex flex-wrap items-center justify-between gap-2">
                        <span>{d.detail_zh}</span>
                        <span className="num text-nano text-muted">{formatDateTime(d.created_at)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </>
          )}
        </Card>
      ) : null}

      {/* ================================================= VIEW 2: 6-STAGE PROMOTION + 12-STAGE SCORECARD */}
      {subView === "scorecard" ? (
        <Card>
          {!activeReport ? (
            <EmptyBlock
              title="尚未选定验证报告"
              description={
                canAccessPrivate
                  ? "可在排行榜点击任意策略版本的「查看报告」，或点击下方按钮对当前选定策略运行完整 12 阶样本外验真。"
                  : "可在「策略有效性与淘汰排行榜」点击任意策略版本的「查看报告」浏览完整六阶晋级与 12 阶验证详情；管理员登录后可签发新的正式验证报告。"
              }
              action={
                <Button
                  size="sm"
                  variant="primary"
                  loading={verifying}
                  onClick={handleRun12Stage}
                  icon={
                    !canAccessPrivate ? (
                      <Lock className="h-3.5 w-3.5" aria-hidden />
                    ) : (
                      <FlaskConical className="h-3.5 w-3.5" aria-hidden />
                    )
                  }
                >
                  {canAccessPrivate ? "立即启动 12 阶验真" : "登录解锁正式验真"}
                </Button>
              }
            />
          ) : (
            <div className="space-y-3 p-4">
              <Notice
                tone={
                  activeReport.overall_status === "HOLDOUT_CONTAMINATED" ||
                  activeReport.overall_status === "REJECTED"
                    ? "warn"
                    : "success"
                }
                title={`总评状态：${activeReport.overall_status}（底层通过 ${activeReport.passed_stages_count}/12 阶 · 累计多重检验次数 N=${activeReport.cumulative_trials_used}）`}
              >
                {activeReport.recommendation_zh}
              </Notice>

              {/* P1-01 / T10: 6-Stage User-Comprehendible Promotion Pipeline */}
              {activeReport.six_stage_summary && activeReport.six_stage_summary.length > 0 ? (
                <div>
                  <div className="mb-1.5 text-micro font-semibold text-ink">
                    六阶可信晋级主路线（点击下方可展开全部 12 项底层统计审计明细）
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {activeReport.six_stage_summary.map((grp) => {
                      const gTone = STAGE_TONE[grp.status] || "neutral";
                      return (
                        <div
                          key={grp.group_num}
                          className="rounded-subcard border border-line bg-panelAlt/50 p-3"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-label font-semibold text-ink">
                              第 {grp.group_num} 阶 · {grp.name_zh}
                            </span>
                            <Pill tone={gTone}>{STAGE_LABEL[grp.status] || grp.status}</Pill>
                          </div>
                          <p className="mt-1 text-micro leading-relaxed text-inkSoft">{grp.summary_zh}</p>
                          <div className="num mt-1 text-nano text-muted">
                            对应底层阶段 S{grp.stage_nums.join(" / S")}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              <div className="grid grid-cols-2 gap-px border border-line bg-line lg:grid-cols-5 [&>div]:bg-panel">
                <Metric
                  label="考核段风险收益比"
                  value={activeReport.oos_sharpe != null ? fmtNumber(activeReport.oos_sharpe, 2) : "—"}
                  hint={`达标门槛 ≥ ${activeReport.frozen_thresholds?.min_oos_sharpe ?? 0.6}`}
                />
                <Metric
                  label="独立考核段净收益"
                  value={activeReport.oos_return_pct != null ? fmtPct(activeReport.oos_return_pct) : "—"}
                  hint="尾部 25% 密封行情区间"
                />
                <Metric
                  label="扣除运气成分可信度"
                  value={activeReport.dsr_pct != null ? `${fmtNumber(activeReport.dsr_pct, 1)}%` : "—"}
                  hint={`达标门槛 ≥ ${activeReport.frozen_thresholds?.min_dsr_pct ?? 90}%`}
                />
                <Metric
                  label="历史过拟合风险"
                  value={activeReport.pbo != null ? `${fmtNumber(activeReport.pbo * 100, 1)}%` : "—"}
                  hint={`需控制在 ≤ ${(activeReport.frozen_thresholds?.max_pbo ?? 0.35) * 100}%`}
                />
                <Metric
                  label="双倍手续费与滑点压测"
                  value={
                    activeReport.stress_2x_return_pct != null
                      ? fmtPct(activeReport.stress_2x_return_pct)
                      : "—"
                  }
                  hint="成本翻倍后的模拟净收益"
                />
              </div>

              {/* Stage 7 Regime Split Summary (fixed total_return_pct ?? return_pct / sharpe_ratio ?? sharpe) */}
              {activeReport.regime_summary ? (
                <div className="grid gap-2.5 sm:grid-cols-3">
                  {(
                    [
                      ["BULL", "牛市环境表现"],
                      ["BEAR", "熊市环境抗跌"],
                      ["SIDEWAYS", "震荡市磨损评估"],
                    ] as const
                  ).map(([rk, label]) => {
                    const rm = activeReport.regime_summary?.[rk];
                    const retVal = rm?.total_return_pct ?? rm?.return_pct;
                    const srVal = rm?.sharpe_ratio ?? rm?.sharpe;
                    return (
                      <div key={rk} className="rounded-subcard border border-line bg-panelAlt/45 p-3">
                        <div className="text-micro font-semibold text-ink">{label}</div>
                        <div className="num mt-1 text-body font-bold text-ink">
                          {retVal != null ? fmtPct(retVal) : "—"}
                        </div>
                        <div className="num mt-0.5 text-nano text-muted">
                          样本 {rm?.bars ?? 0} 根 · Sharpe {srVal != null ? fmtNumber(srVal, 2) : "—"} · 最大回撤{" "}
                          {rm?.max_drawdown_pct != null ? `${fmtNumber(rm.max_drawdown_pct, 1)}%` : "—"}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {/* Collapsible 12-Stage Granular Audit List */}
              <div className="rounded-subcard border border-line">
                <button
                  type="button"
                  onClick={() => setTwelveDetailOpen((v) => !v)}
                  aria-expanded={twelveDetailOpen}
                  className="pressable flex w-full items-center justify-between px-3.5 py-2.5 text-left text-label font-semibold text-ink hover:bg-panelAlt/50"
                >
                  <span>展开底层 12 阶不可绕过审计明细（{activeReport.passed_stages_count}/12 通过）</span>
                  <span className="inline-flex items-center gap-1 text-micro text-accent">
                    {twelveDetailOpen ? "收起明细" : "查看全部 12 阶"}
                    <ChevronToggle open={twelveDetailOpen} />
                  </span>
                </button>
                <Collapsible open={twelveDetailOpen}>
                  <div className="divide-y divide-line border-t border-line">
                    {activeReport.stages.map((st) => {
                      const tone = STAGE_TONE[st.status] || "neutral";
                      return (
                        <div
                          key={st.stage_num}
                          className="flex flex-col justify-between gap-2 px-3.5 py-2.5 sm:flex-row sm:items-center"
                        >
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="num rounded bg-panelAlt px-1.5 py-0.5 text-nano font-bold text-muted">
                                STAGE {String(st.stage_num).padStart(2, "0")}
                              </span>
                              <span className="text-label font-semibold text-ink">{st.name_zh}</span>
                              <Pill tone={tone}>{STAGE_LABEL[st.status] || st.status}</Pill>
                            </div>
                            <p className="text-micro leading-relaxed text-inkSoft">{st.summary_zh}</p>
                          </div>
                          <div className="shrink-0">
                            {st.status === "PASS" ? (
                              <CheckCircle2 className="h-4 w-4 text-up" aria-hidden />
                            ) : st.status === "FAIL" ? (
                              <XCircle className="h-4 w-4 text-down" aria-hidden />
                            ) : st.stage_num === 12 ? (
                              <Lock className="h-4 w-4 text-muted" aria-hidden />
                            ) : (
                              <Clock className="h-4 w-4 text-muted" aria-hidden />
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </Collapsible>
              </div>
            </div>
          )}
        </Card>
      ) : null}

      {/* ================================================= VIEW 2.5: CAUSAL FACTORS & 8-FAMILY ARENA */}
      {subView === "factors_arena" ? (
        <div className="space-y-3">
          {/* Card A: 8 Priority Strategy Families & 12-Stage Honest Benchmark Arena */}
          <Card>
            <CardHeader
              icon={<ShieldCheck className="h-4 w-4 text-accent" aria-hidden />}
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <span>八大优先策略家族统一契约 & 12 阶同台比武</span>
                  <Badge tone="accent">冻结门槛不可调降</Badge>
                  <Pill tone="neutral">诚实披露通过与淘汰</Pill>
                </span>
              }
              description="覆盖趋势动量、多因子轮动、ETF 资产配置、波动率压缩放量突破、多周期均值回归、缠论结构（支持新笔/严格五K口径）、时点财报漂移 PEAD 与加密零杠杆资金费率流动性八大家族。"
              aside={
                <Button
                  size="sm"
                  variant="primary"
                  loading={runningArena}
                  onClick={handleRunArena}
                  icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                >
                  对 {symbol || "QQQ"} 启动八大策略族 12 阶比武
                </Button>
              }
            />

            {arenaResult ? (
              <div className="space-y-3 p-4">
                <Notice
                  tone={arenaResult.validated_count > 0 ? "success" : "info"}
                  title={`同台实测基准：${arenaResult.primary_symbol} (${arenaResult.primary_market}) · 共 ${arenaResult.families_total} 大策略族`}
                >
                  {arenaResult.honesty_statement_zh}
                </Notice>

                <div className="grid grid-cols-2 gap-px border border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
                  <Metric
                    label="参评策略家族"
                    value={String(arenaResult.families_total)}
                    hint="统一 BaseStrategy + StrategySpec"
                  />
                  <Metric
                    label="1–10 阶硬门槛通过"
                    value={String(arenaResult.validated_count)}
                    hint="可晋级第 11 阶实时影子盘"
                  />
                  <Metric
                    label="诚实淘汰 / 待改进"
                    value={String(arenaResult.eliminated_count)}
                    hint="全部试错已记入 N 惩罚 DSR"
                  />
                  <Metric
                    label="跨市场经济逻辑隔离"
                    value={String(arenaResult.not_applicable_count)}
                    hint="严禁跨市场强行错配"
                  />
                </div>

                <TableWrap minWidth="min-w-[900px]">
                    <thead>
                      <tr className="border-b border-line bg-panelAlt/60">
                        <Th>策略家族 / 代表策略</Th>
                        <Th>实测标的 / 适用市场</Th>
                        <Th>12 阶结论</Th>
                        <Th className="text-right">净 OOS Sharpe</Th>
                        <Th className="text-right">DSR / PBO</Th>
                        <Th className="text-right">2x 摩擦收益</Th>
                        <Th>淘汰阶段 / 经济归因</Th>
                        <Th className="text-right">详情</Th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {arenaResult.leaderboard.map((item) => {
                        const passTone: PillTone = item.core_10_passed
                          ? "positive"
                          : item.overall_status === "NOT_APPLICABLE_MARKET"
                            ? "neutral"
                            : "negative";
                        return (
                          <tr key={item.family_id} className="hover:bg-accent/[0.025]">
                            <Td>
                              <div className="font-semibold text-ink">{item.family_name_zh}</div>
                              <div className="text-nano text-muted">{item.strategy_name}</div>
                              <div className="line-clamp-1 max-w-[270px] text-nano text-inkSoft" title={item.economic_thesis}>
                                {item.economic_thesis}
                              </div>
                            </Td>
                            <Td>
                              <div className="num text-micro font-semibold text-ink">
                                {item.symbol_tested} ({item.market_tested})
                              </div>
                              <div className="text-nano text-muted">适用: {item.allowed_markets.join(" / ")}</div>
                            </Td>
                            <Td>
                              <div className="flex flex-wrap items-center gap-1">
                                <Pill tone={passTone}>{item.overall_status}</Pill>
                                <span className="num text-nano text-muted">{item.passed_stages_count}/12</span>
                              </div>
                            </Td>
                            <Td className="num text-right font-semibold text-ink">
                              {item.oos_sharpe != null ? fmtNumber(item.oos_sharpe, 2) : "—"}
                            </Td>
                            <Td className="num text-right text-micro">
                              {item.dsr_pct != null ? `${fmtNumber(item.dsr_pct, 1)}%` : "—"} /{" "}
                              {item.pbo != null ? `${fmtNumber(item.pbo * 100, 1)}%` : "—"}
                            </Td>
                            <Td className="num text-right text-micro">
                              {item.stress_2x_return_pct != null ? fmtPct(item.stress_2x_return_pct) : "—"}
                            </Td>
                            <Td>
                              {item.core_10_passed ? (
                                <span className="text-nano text-up">前 10 阶全部达标，待影子盘考核</span>
                              ) : item.failed_stages.length > 0 ? (
                                <div className="max-w-[260px] text-nano text-inkSoft">
                                  未过阶段:{" "}
                                  {item.failed_stages
                                    .slice(0, 3)
                                    .map((s) => `S${s.stage_num}(${s.name_zh})`)
                                    .join("、")}
                                </div>
                              ) : (
                                <span className="text-nano text-muted">
                                  {item.failure_reasons[0] || item.recommendation_zh}
                                </span>
                              )}
                            </Td>
                            <Td className="text-right">
                              {item.validation_id ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => void handleInspectReport(item.validation_id!)}
                                  icon={<FileSearch className="h-3 w-3" aria-hidden />}
                                >
                                  报告
                                </Button>
                              ) : null}
                            </Td>
                          </tr>
                        );
                      })}
                    </tbody>
                </TableWrap>
              </div>
            ) : families.length > 0 ? (
              <div className="grid gap-2.5 p-4 sm:grid-cols-2 lg:grid-cols-4">
                {families.map((fam) => {
                  const primary = fam.strategies[0];
                  return (
                    <div key={fam.family_id} className="rounded-subcard border border-line bg-panelAlt/35 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="text-micro font-semibold text-ink">{fam.name_zh}</span>
                        <Pill tone="neutral">{fam.applicable_markets.join("/")}</Pill>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-nano leading-relaxed text-inkSoft" title={fam.economic_thesis}>
                        {fam.economic_thesis}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-1 border-t border-line/70 pt-1.5 text-nano text-muted">
                        <span>含 {fam.strategy_ids.length} 款策略</span>
                        {primary ? <span className="num">单笔风险 {primary.risk_budget_pct}%</span> : null}
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <EmptyBlock
                title="点击右上角启动八大策略族 12 阶同台比武"
                description="系统将对全部 8 大策略家族在同一预冻结标准下运行样本外、WFO、参数高原、2x 成本与 DSR/PBO 检验。"
              />
            )}
          </Card>

          {/* Card B: Clean-Room Causal Factor Catalog & NEXT_OPEN IC / RankIC Suite */}
          <Card>
            <CardHeader
              icon={<FlaskConical className="h-4 w-4 text-accent" aria-hidden />}
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <span>无尘因果因子库 (Alpha101 + Qlib PIT 算子) · NEXT_OPEN IC 审计</span>
                  <Badge tone="positive">前缀截断 0 泄漏</Badge>
                </span>
              }
              description="全部因子仅使用 t 及历史已闭合 K 线与时点数据；前向收益严格按 open[t+1] → open[t+1+H] 可成交口径计算 IC、RankIC、ICIR、Newey-West HAC t 统计量及扣费多空分层超额。"
              aside={
                <Button
                  size="sm"
                  variant="secondary"
                  loading={evaluatingFactors}
                  onClick={handleEvaluateFactors}
                  icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                >
                  对 {symbol || "NVDA"} 运行 12 因子 IC 审计
                </Button>
              }
            />

            {!factorEval ? (
              <EmptyBlock
                title="尚未运行当前标的因果因子 IC / RankIC 审计"
                description="点击上方「运行 12 因子 IC 审计」，自动检验全部 12 个无尘因果因子的预测区分度、换手磨损与前缀截断零泄漏证明。"
                action={
                  <Button
                    size="sm"
                    variant="primary"
                    loading={evaluatingFactors}
                    onClick={handleEvaluateFactors}
                    icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                  >
                    立即运行 12 因子 IC / RankIC 检验
                  </Button>
                }
              />
            ) : !factorEval.success ? (
              <div className="p-4">
                <Notice tone="warn" title="因子检验未完成">
                  {factorEval.reason || "当前标的历史闭合 K 线不足 80 根。"}
                </Notice>
              </div>
            ) : (
              <div className="space-y-3 p-4">
                {factorEval.causality_audit ? (
                  <Notice
                    tone={factorEval.causality_audit.passed ? "success" : "danger"}
                    title={`因果不变性证明 (${factorEval.symbol} · ${factorEval.market}) · 显著有效因子 ${factorEval.effective_count ?? 0}/${factorEval.factors.length}`}
                  >
                    {factorEval.causality_audit.reason_zh}（前向窗口 H={factorEval.horizon_bars ?? 5} 根 NEXT_OPEN · 单边成本 {factorEval.cost_bps ?? 10} bps）
                  </Notice>
                ) : null}

                <TableWrap minWidth="min-w-[880px]">
                    <thead>
                      <tr className="border-b border-line bg-panelAlt/60">
                        <Th>因子名称 / 表达式</Th>
                        <Th>类别</Th>
                        <Th className="text-right">RankIC / IC</Th>
                        <Th className="text-right">ICIR / HAC t</Th>
                        <Th className="text-right">多空扣费年化</Th>
                        <Th className="text-right">换手自相关</Th>
                        <Th>检验结论</Th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {factorEval.factors.map((f) => {
                        const vTone: PillTone =
                          f.verdict === "EFFECTIVE"
                            ? "positive"
                            : f.verdict === "WEAK" || f.verdict === "INVERTED"
                              ? "caution"
                              : f.verdict === "NOT_APPLICABLE"
                                ? "neutral"
                                : "negative";
                        return (
                          <tr key={f.factor_id} className="hover:bg-accent/[0.025]">
                            <Td>
                              <div className="font-semibold text-ink">{f.name_zh}</div>
                              <div className="num text-nano text-muted">{f.formula}</div>
                            </Td>
                            <Td>
                              <Pill tone="neutral">{f.category}</Pill>
                            </Td>
                            <Td className="num text-right font-semibold text-ink">
                              {f.rank_ic != null ? fmtNumber(f.rank_ic, 3) : "—"} /{" "}
                              <span className="font-normal text-muted">
                                {f.ic != null ? fmtNumber(f.ic, 3) : "—"}
                              </span>
                            </Td>
                            <Td className="num text-right text-micro">
                              {f.icir != null ? fmtNumber(f.icir, 2) : "—"} /{" "}
                              {f.hac_t_stat != null ? fmtNumber(f.hac_t_stat, 2) : "—"}
                            </Td>
                            <Td className="num text-right text-micro">
                              {f.top_bottom_net_ann_pct != null ? fmtPct(f.top_bottom_net_ann_pct) : "—"}
                            </Td>
                            <Td className="num text-right text-micro">
                              {f.turnover_autocorr != null ? fmtNumber(f.turnover_autocorr, 2) : "—"}
                            </Td>
                            <Td>
                              <Pill tone={vTone}>{f.verdict}</Pill>
                            </Td>
                          </tr>
                        );
                      })}
                    </tbody>
                </TableWrap>
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {/* ================================================= VIEW 2.8: CONTROLLED RD-AGENT DISCOVERY */}
      {subView === "rd_agent" ? (
        <div className="space-y-3">
          <Card>
            <CardHeader
              icon={<Cpu className="h-4 w-4 text-accent" aria-hidden />}
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <span>受控 AI 策略研发沙箱 · 安全因果验证闭环</span>
                  <Badge tone="accent">独立考核段单次封锁</Badge>
                  <Pill tone="neutral">AI 禁止改门槛 / 禁直开实盘</Pill>
                </span>
              }
              description="遵循「提出交易假设 → 安全公式沙箱检验（严禁未来数据）→ 前 75% 开发集滚动筛查 → 尾部 25% 密封考核段单次终测 → 全程留痕」闭环，所有失败试错永久记录并计入防过拟合惩罚。"
              aside={
                <Button
                  size="sm"
                  variant="primary"
                  loading={runningRD}
                  onClick={handleRunRD}
                  icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                >
                  对 {symbol || "QQQ"} 启动 4 轮受控 AI 研发
                </Button>
              }
            />

            {rdOverview ? (
              <div className="grid grid-cols-2 gap-px border-t border-line bg-line lg:grid-cols-5 [&>div]:bg-panel">
                <Metric
                  label="累计研发轮次"
                  value={String(rdOverview.counts.total_sessions)}
                  hint="每轮独立考核额度 ≤ 1 次"
                />
                <Metric
                  label="永久留痕假设总数"
                  value={String(rdOverview.counts.total_hypotheses)}
                  hint="只增不删，防报喜不报忧"
                />
                <Metric
                  label="胜出影子盘候选"
                  value={String(rdOverview.counts.promoted_shadow_candidates)}
                  hint="仍须 ≥14 天影子盘验证"
                />
                <Metric
                  label="淘汰 / 沙箱拦截"
                  value={`${rdOverview.counts.eliminated_or_rejected} / ${rdOverview.counts.sandbox_rejected}`}
                  hint={`防刷题拦截 ${rdOverview.counts.holdout_budget_blocked} 次`}
                />
                <Metric
                  label="累计历史试错次数"
                  value={String(rdOverview.counts.cumulative_rd_trials)}
                  hint="同步计入防过拟合惩罚"
                />
              </div>
            ) : null}

            {/* AST Whitelist Sandbox Custom Expression Evaluator */}
            <div className="space-y-2.5 border-t border-line bg-panelAlt/30 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-micro font-semibold text-ink">
                  <Lock className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>自定义因子公式安全沙箱验真（仅开发集 · 禁止引用未来价格）</span>
                </div>
                <span className="num text-nano text-muted">
                  可用字段: {rdOverview?.sandbox_spec?.allowed_variables?.join(", ") || "open, high, low, close, volume, vwap, ret1, dollar_vol, clv"}
                </span>
              </div>
              <div className="grid gap-2 lg:grid-cols-[1fr_2fr_auto]">
                <input
                  value={customTitle}
                  onChange={(e) => setCustomTitle(e.target.value)}
                  placeholder="经济假设标题"
                  className="rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 text-micro text-ink"
                />
                <input
                  value={customExpr}
                  onChange={(e) => setCustomExpr(e.target.value)}
                  placeholder="如：safe_div(ts_delta(close, 20), ts_std(ret1, 20) * close + 1e-6)"
                  className="num rounded-control border border-lineStrong bg-panelSolid px-3 py-1.5 font-mono text-micro text-ink"
                />
                <Button
                  size="sm"
                  variant="secondary"
                  loading={evaluatingExpr}
                  onClick={handleEvaluateCustomExpr}
                  icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                >
                  沙箱验真
                </Button>
              </div>
              {rdOverview?.sessions?.length ? (
                <Notice
                  tone={rdOverview.sessions[0].candidates_passed_holdout > 0 ? "success" : "info"}
                  title={`最近一次研发会话：${rdOverview.sessions[0].session_uid} · ${rdOverview.sessions[0].symbol} (${rdOverview.sessions[0].market_regime_snapshot}) · 保留集拆封 ${rdOverview.sessions[0].holdout_unlocks_used}/${rdOverview.sessions[0].holdout_budget}`}
                >
                  {rdOverview.sessions[0].summary_zh}
                </Notice>
              ) : null}
            </div>
          </Card>

          <Card>
            <CardHeader
              icon={<Archive className="h-4 w-4 text-accent" aria-hidden />}
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <span>RD-Agent 经济假设、沙箱审计与密封保留集结果台账</span>
                  <Pill tone="accent">APPEND-ONLY 不可隐瞒失败</Pill>
                </span>
              }
              description="完整展示每条候选假设的经济逻辑、AST 表达式、零前视泄漏校验、开发集 WFO/PBO/2x 摩擦结果，以及密封保留集单次验真结果与淘汰归因。"
            />
            {!rdOverview?.hypotheses?.length ? (
              <EmptyBlock
                title="尚未启动受控 RD-Agent 自动研发闭环"
                description="点击上方「启动受控 RD-Agent 研发」或提交一条 AST 因果因子表达式，系统将自动在开发集内筛选并在保留集单次额度内诚实归档全部胜出与淘汰假设。"
                action={
                  <Button
                    size="sm"
                    variant="primary"
                    loading={runningRD}
                    onClick={handleRunRD}
                    icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                  >
                    立即启动 RD-Agent 自动研发 (4 轮)
                  </Button>
                }
              />
            ) : (
              <TableWrap minWidth="min-w-[960px]">
                  <thead>
                    <tr className="border-b border-line bg-panelAlt/60">
                      <Th>经济假设 / AST 因果表达式</Th>
                      <Th>来源 / 沙箱</Th>
                      <Th className="text-right">开发集 WFO / PBO</Th>
                      <Th className="text-right">开发集 2x 摩擦</Th>
                      <Th className="text-right">密封保留集 OOS / DSR</Th>
                      <Th>治理裁决</Th>
                      <Th>审计反馈与失败归因</Th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {rdOverview.hypotheses.map((h) => {
                      const vm = RD_VERDICT_META[h.verdict] || { label: h.verdict, tone: "neutral" as PillTone };
                      return (
                        <tr key={h.id} className="hover:bg-accent/[0.025]">
                          <Td>
                            <div className="font-semibold text-ink">
                              #{h.iteration} · {h.title_zh}
                            </div>
                            <div className="line-clamp-1 max-w-[300px] font-mono text-nano text-muted" title={h.expression}>
                              {h.expression}
                            </div>
                            <div className="line-clamp-1 max-w-[300px] text-nano text-inkSoft" title={h.economic_rationale}>
                              {h.economic_rationale}
                            </div>
                          </Td>
                          <Td>
                            <div className="flex flex-col gap-1">
                              <Pill tone="neutral">{h.proposer_source}</Pill>
                              {h.sandbox_passed ? (
                                <span className="num text-nano text-up">AST 通过 · 泄漏 {h.lookahead_flips}</span>
                              ) : (
                                <span className="text-nano text-down">AST 拦截</span>
                              )}
                            </div>
                          </Td>
                          <Td className="num text-right text-micro">
                            {h.dev_wfo_sharpe != null ? fmtNumber(h.dev_wfo_sharpe, 2) : "—"} /{" "}
                            {h.dev_pbo != null ? `${fmtNumber(h.dev_pbo * 100, 1)}%` : "—"}
                          </Td>
                          <Td className="num text-right text-micro">
                            {h.dev_stress_2x_return_pct != null ? fmtPct(h.dev_stress_2x_return_pct) : "—"}
                          </Td>
                          <Td className="num text-right text-micro">
                            {h.holdout_unlocked ? (
                              <span>
                                SR <strong>{h.holdout_oos_sharpe != null ? fmtNumber(h.holdout_oos_sharpe, 2) : "—"}</strong> · DSR{" "}
                                {h.holdout_dsr_pct != null ? `${fmtNumber(h.holdout_dsr_pct, 1)}%` : "—"}
                              </span>
                            ) : (
                              <span className="text-nano text-muted">未拆封 (隔离保护)</span>
                            )}
                          </Td>
                          <Td>
                            <Pill tone={vm.tone}>{vm.label}</Pill>
                          </Td>
                          <Td>
                            <div className="max-w-[260px] text-nano leading-relaxed text-inkSoft" title={h.feedback_zh}>
                              {h.feedback_zh}
                            </div>
                          </Td>
                        </tr>
                      );
                    })}
                  </tbody>
              </TableWrap>
            )}
          </Card>
        </div>
      ) : null}

      {/* ================================================= VIEW 3: APPEND-ONLY EXPERIMENT LEDGER */}
      {subView === "experiments" ? (
        <Card>
          <CardHeader
            icon={<Archive className="h-4 w-4 text-accent" aria-hidden />}
            title={
              <span className="flex flex-wrap items-center gap-2">
                <span>不可删改研究试验与参数搜索账本</span>
                <Pill tone="accent">APPEND-ONLY 永久留痕</Pill>
              </span>
            }
            description="完整记录所有单次回测、滚动样本外、2D 参数网格（按真实有效格数累加 N）与 12 阶审计记录，包含全部失败与淘汰试验，杜绝幸存者挑选偏差。"
          />
          {experiments.length === 0 ? (
            <EmptyBlock
              title="暂无研究试验记录"
              description="运行任意回测、参数高原扫描或 12 阶验证后，系统将自动在此永久归档试验记录。"
            />
          ) : (
            <TableWrap minWidth="min-w-[820px]">
                <thead>
                  <tr className="border-b border-line bg-panelAlt/60">
                    <Th>试验编号 / 时间</Th>
                    <Th>策略 ID</Th>
                    <Th>标的 / 市场</Th>
                    <Th>试验类型</Th>
                    <Th className="text-right">新增尝试 / 累计 N</Th>
                    <Th className="text-right">净收益 / OOS收益</Th>
                    <Th className="text-right">Sharpe / DSR</Th>
                    <Th>状态与淘汰原因</Th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {experiments.map((ex) => {
                    const stTone: PillTone =
                      ex.status === "PASS"
                        ? "positive"
                        : ex.status === "FAIL" || ex.status === "ELIMINATED"
                          ? "negative"
                          : "neutral";
                    return (
                      <tr key={ex.id} className="hover:bg-accent/[0.025]">
                        <Td>
                          <div className="num text-micro font-medium text-ink">{ex.experiment_uid}</div>
                          <div className="num text-nano text-muted">{formatDateTime(ex.created_at)}</div>
                        </Td>
                        <Td className="font-medium text-ink">{ex.strategy_id}</Td>
                        <Td>
                          <span className="num font-semibold text-ink">{ex.symbol}</span>{" "}
                          <span className="text-nano text-muted">({ex.market})</span>
                        </Td>
                        <Td>
                          <Pill tone="neutral">{ex.experiment_type}</Pill>
                        </Td>
                        <Td className="num text-right text-micro">
                          +{ex.trial_count_added} / <strong>N={ex.cumulative_trials}</strong>
                        </Td>
                        <Td className="num text-right text-micro">
                          {ex.net_return_pct != null ? fmtPct(ex.net_return_pct) : "—"} /{" "}
                          {ex.oos_return_pct != null ? fmtPct(ex.oos_return_pct) : "—"}
                        </Td>
                        <Td className="num text-right text-micro">
                          {ex.oos_sharpe_ratio != null
                            ? fmtNumber(ex.oos_sharpe_ratio, 2)
                            : ex.sharpe_ratio != null
                              ? fmtNumber(ex.sharpe_ratio, 2)
                              : "—"}{" "}
                          / {ex.dsr_pct != null ? `${fmtNumber(ex.dsr_pct, 1)}%` : "—"}
                        </Td>
                        <Td>
                          <div className="flex flex-wrap items-center gap-1">
                            <Pill tone={stTone}>{ex.status}</Pill>
                            {ex.failure_reasons?.length ? (
                              <span className="text-nano text-muted">
                                {ex.failure_reasons.slice(0, 2).join(", ")}
                              </span>
                            ) : null}
                          </div>
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
            </TableWrap>
          )}
        </Card>
      ) : null}
    </div>
  );
}
