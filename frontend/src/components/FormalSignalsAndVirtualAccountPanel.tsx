"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Archive,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Layers,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ApiError,
  createEngineDeployment,
  fetchEngineDeployments,
  fetchEngineDeviationAudit,
  fetchEngineFormalSignals,
  fetchEngineVersions,
  fetchEngineVirtualAccount,
  stepEngineDeployment,
  updateEngineDeployment,
  type EngineDeploymentItem,
  type EngineDeviationOwnershipAuditResponse,
  type EngineFormalSignalItem,
  type EngineFormalSignalsListResponse,
  type EngineStrategyVersionItem,
  type EngineVirtualAccountResponse,
} from "@/lib/api";
import { labelExecutionStatusZh, labelUniversePoolZh } from "@/lib/copy";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtNumber,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";

type SubView = "signals" | "virtual_accounts" | "audit";

function guardianMeta(state: string): { label: string; tone: PillTone } {
  switch ((state || "").toUpperCase()) {
    case "HEALTHY":
      return { label: "守护正常", tone: "positive" };
    case "WATCH":
      return { label: "重点观察", tone: "caution" };
    case "PAUSED_BY_GUARDIAN":
      return { label: "守护已暂停新开仓", tone: "negative" };
    case "RETIRED":
      return { label: "已退役", tone: "neutral" };
    default:
      return { label: state, tone: "neutral" };
  }
}

function actionMeta(action: string): { label: string; tone: PillTone } {
  switch ((action || "").toUpperCase()) {
    case "ENTRY":
      return { label: "新纳入建仓", tone: "positive" };
    case "INCREASE":
      return { label: "调升目标仓位", tone: "positive" };
    case "REDUCE":
      return { label: "调降目标仓位", tone: "caution" };
    case "EXIT":
      return { label: "退出清仓", tone: "negative" };
    case "RISK_STOP":
      return { label: "风险止损退出", tone: "negative" };
    default:
      return { label: action, tone: "neutral" };
  }
}

function oppStatusMeta(st: string): { label: string; tone: PillTone } {
  switch ((st || "").toUpperCase()) {
    case "NEW":
      return { label: "新触发", tone: "accent" };
    case "ACTIVE":
      return { label: "有效期内", tone: "positive" };
    case "EXPIRED":
      return { label: "已过有效期", tone: "neutral" };
    case "SUPERSEDED":
      return { label: "已被新调仓取代", tone: "neutral" };
    default:
      return { label: st, tone: "neutral" };
  }
}

function compactMoney(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toFixed(0);
}

export function FormalSignalsAndVirtualAccountPanel() {
  const { toast } = useToast();
  const { isDark } = usePreferences();

  const [subView, setSubView] = useState<SubView>("signals");

  // Data states
  const [versions, setVersions] = useState<EngineStrategyVersionItem[]>([]);
  const [deployments, setDeployments] = useState<EngineDeploymentItem[]>([]);
  const [signalsRes, setSignalsRes] = useState<EngineFormalSignalsListResponse | null>(null);
  const [auditRes, setAuditRes] = useState<EngineDeviationOwnershipAuditResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Filters for signal ledger
  const [classFilter, setClassFilter] = useState<"FORMAL" | "RESEARCH_OBSERVE" | "ALL">("ALL");
  const [oppFilter, setOppFilter] = useState<"ACTIVE_OR_NEW" | "ALL">("ACTIVE_OR_NEW");
  const [expandedSignalId, setExpandedSignalId] = useState<number | null>(null);

  // New deployment form
  const [selectedVerId, setSelectedVerId] = useState<number | "">("");
  const [depMode, setDepMode] = useState<"VIRTUAL_PAPER" | "FORMAL_NOTIFY" | "RESEARCH_OBSERVE">("VIRTUAL_PAPER");
  const [depCap, setDepCap] = useState<number>(100000);
  const [depMaxDd, setDepMaxDd] = useState<number>(20);
  const [creatingDep, setCreatingDep] = useState(false);

  // Stepping & Selected Virtual Account Detail
  const [steppingDepId, setSteppingDepId] = useState<number | null>(null);
  const [selectedDepId, setSelectedDepId] = useState<number | null>(null);
  const [vaDetail, setVaDetail] = useState<EngineVirtualAccountResponse | null>(null);
  const [vaLoading, setVaLoading] = useState(false);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [versR, depsR, sigsR, audR] = await Promise.all([
        fetchEngineVersions({ include_archived: false }),
        fetchEngineDeployments({ include_archived: false }),
        fetchEngineFormalSignals({
          classification: classFilter,
          opportunity_status: oppFilter,
          limit: 80,
        }),
        fetchEngineDeviationAudit(),
      ]);
      setVersions(versR.items || []);
      if (!selectedVerId && versR.items && versR.items.length > 0) {
        setSelectedVerId(versR.items[0].id);
      }
      setDeployments(depsR.items || []);
      setSignalsRes(sigsR);
      setAuditRes(audR);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "加载正式信号与虚拟账户失败");
    } finally {
      setLoading(false);
    }
  }, [classFilter, oppFilter, selectedVerId]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const loadVirtualAccount = useCallback(async (depId: number) => {
    setSelectedDepId(depId);
    setVaLoading(true);
    try {
      const res = await fetchEngineVirtualAccount(depId);
      setVaDetail(res);
    } catch (err) {
      toast({
        tone: "danger",
        title: "读取虚拟账户明细失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setVaLoading(false);
    }
  }, [toast]);

  const handleCreateDeployment = async () => {
    if (!selectedVerId) {
      toast({ tone: "info", title: "请先在「策略中心 → 多标组合回测 & 进化」固化至少一个策略版本" });
      return;
    }
    setCreatingDep(true);
    try {
      const created = await createEngineDeployment({
        version_id: Number(selectedVerId),
        mode: depMode,
        initial_capital: depCap,
        max_allowed_dd_pct: depMaxDd,
      });
      toast({
        tone: "success",
        title: `已创建部署：${created.name_zh}`,
        description: `信号级别：${created.classification === "FORMAL" ? "正式策略信号 (FORMAL)" : "研究观察 (RESEARCH_OBSERVE)"}`,
      });
      await refreshAll();
      setSubView("virtual_accounts");
      await loadVirtualAccount(created.id);
    } catch (err) {
      toast({
        tone: "danger",
        title: "创建部署未通过准入校验",
        description: err instanceof ApiError ? err.message : "请检查版本评级",
      });
    } finally {
      setCreatingDep(false);
    }
  };

  const handleStepDeployment = async (dep: EngineDeploymentItem, lookbackBars = 20) => {
    setSteppingDepId(dep.id);
    try {
      const res = await stepEngineDeployment(dep.id, { lookback_bars: lookbackBars });
      const hasUniverseFreshnessGap = Boolean(res.universe_freshness?.issues.length);
      const downgradedToResearch =
        dep.classification === "FORMAL" && res.classification === "RESEARCH_OBSERVE";
      toast({
        tone: res.data_blocked ? "danger" : hasUniverseFreshnessGap ? "info" : "success",
        title: res.data_blocked
          ? "行情不足，正式信号已阻断"
          : downgradedToResearch
            ? "冻结股票池存在陈旧行情，已降级为研究观察"
            : res.already_up_to_date
              ? "水位已是最新（零重复信号）"
              : "闭合行情水位推进完成",
        description: res.summary_plain_zh,
      });
      await refreshAll();
      if (selectedDepId === dep.id) {
        await loadVirtualAccount(dep.id);
      }
    } catch (err) {
      toast({
        tone: "danger",
        title: "推进水位失败",
        description: err instanceof ApiError ? err.message : "请检查行情连接",
      });
    } finally {
      setSteppingDepId(null);
    }
  };

  const handleToggleDeploymentPause = async (dep: EngineDeploymentItem) => {
    const nextStatus = dep.status === "RUNNING" ? "PAUSED" : "RUNNING";
    try {
      await updateEngineDeployment(dep.id, { status: nextStatus });
      toast({
        tone: "info",
        title: nextStatus === "RUNNING" ? "已恢复部署运行" : "已暂停部署新信号",
      });
      await refreshAll();
    } catch (err) {
      toast({
        tone: "danger",
        title: "状态切换失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    }
  };

  const handleArchiveDeployment = async (dep: EngineDeploymentItem) => {
    try {
      await updateEngineDeployment(dep.id, { is_archived: true });
      toast({ tone: "info", title: `已归档停用：${dep.name_zh}` });
      if (selectedDepId === dep.id) {
        setSelectedDepId(null);
        setVaDetail(null);
      }
      await refreshAll();
    } catch (err) {
      toast({
        tone: "danger",
        title: "归档失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    }
  };

  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  return (
    <div className="space-y-4">
      {/* Three-Tier Information Separation Banner */}
      <Notice tone="info" title="三类信息严格分账（不把评分观察冒充正式策略信号）">
        <span className="text-micro">
          <strong>① 正式策略信号 (FORMAL)</strong>：仅限通过三段防过拟合盲测（PASS）的不可变策略版本在闭合行情水位上产生的真实仓位变动，重复扫描绝不重复发信；{" "}
          <strong>② 研究观察 (RESEARCH_OBSERVE)</strong>：尚未达到 PASS 的候选策略前向模拟记录；{" "}
          <strong>③ 市场观察</strong>：多维评分、形态雷达与新闻异动，仅供研究线索，绝不混入正式战绩统计。
        </span>
      </Notice>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <SegmentedTabs
          ariaLabel="正式信号与虚拟账户子视图"
          size="sm"
          variant="frosted"
          value={subView}
          onChange={setSubView}
          items={[
            {
              id: "signals",
              label: `权威信号账本 (${signalsRes?.formal_active_count ?? 0} 正式有效)`,
              icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "virtual_accounts",
              label: `独立多标虚拟账户 (${deployments.length})`,
              icon: <Wallet className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "audit",
              label: "持仓归属硬隔离 & 滑点偏差审计",
              icon: <Scale className="h-3.5 w-3.5" aria-hidden />,
            },
          ]}
        />

        <Button
          variant="ghost"
          size="sm"
          loading={loading}
          icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
          onClick={() => void refreshAll()}
        >
          刷新账本
        </Button>
      </div>

      {errorMsg ? <ErrorBlock message={errorMsg} /> : null}

      {/* ========================================================= 1. FORMAL SIGNAL LEDGER */}
      {subView === "signals" ? (
        <Card>
          <CardHeader
            title="唯一权威策略信号账本（闭合行情水位去重 + 普通人五段式机会详情）"
            description="点击任意一条信号可展开「为什么出现 / 策略是否可靠 / 需要怎么观察 / 虚拟账户计划 / 1-5-20日后验结果」。没有合格机会时诚实保持空白。"
            aside={
              <div className="flex flex-wrap items-center gap-2 text-micro">
                <select
                  aria-label="筛选信号级别"
                  value={classFilter}
                  onChange={(e) => setClassFilter(e.target.value as "FORMAL" | "RESEARCH_OBSERVE" | "ALL")}
                  className="rounded-lg border border-border bg-surface px-2 py-1 text-micro text-ink"
                >
                  <option value="ALL">全部级别（正式 + 研究观察）</option>
                  <option value="FORMAL">仅看正式策略信号 (FORMAL)</option>
                  <option value="RESEARCH_OBSERVE">仅看研究观察 (RESEARCH)</option>
                </select>
                <select
                  aria-label="筛选信号有效期"
                  value={oppFilter}
                  onChange={(e) => setOppFilter(e.target.value as "ACTIVE_OR_NEW" | "ALL")}
                  className="rounded-lg border border-border bg-surface px-2 py-1 text-micro text-ink"
                >
                  <option value="ACTIVE_OR_NEW">仅看有效期内机会</option>
                  <option value="ALL">含已过期 / 已取代历史</option>
                </select>
              </div>
            }
          />

          <div
            className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-border/60 bg-surface/60 px-3.5 py-2 text-micro text-muted"
            title={signalsRes?.timezone_policy_zh || "按信号所属市场本地交易日判断"}
          >
            <span>
              今日新增
              <strong className="num ml-1 text-ink">{signalsRes?.today_new_count ?? 0}</strong>
            </span>
            <span>
              当前有效
              <strong className="num ml-1 text-ink">{signalsRes?.valid_now_count ?? 0}</strong>
            </span>
            <span>
              已过期
              <strong className="num ml-1 text-ink">{signalsRes?.expired_count ?? 0}</strong>
            </span>
            <span>
              当前范围
              <strong className="num ml-1 text-ink">{signalsRes?.scope_total_count ?? signalsRes?.count ?? 0}</strong>
            </span>
            {signalsRes?.as_of ? (
              <span className="ml-auto">
                计数时点
                <time className="num ml-1 text-ink" dateTime={signalsRes.as_of}>
                  {new Date(signalsRes.as_of).toLocaleString("zh-CN", { hour12: false })}
                </time>
              </span>
            ) : null}
          </div>

          {signalsRes?.posterior_stats &&
          (signalsRes.posterior_stats.evaluated_5d_count || signalsRes.posterior_stats.evaluated_20d_count) ? (
            <div className="mb-3 flex flex-wrap gap-4 rounded-xl border border-border/60 bg-surface/60 px-3.5 py-2 text-micro text-muted">
              <span>
                5日已到期后验样本：
                <strong className="num ml-1 text-ink">
                  {signalsRes.posterior_stats.evaluated_5d_count ?? 0} 笔
                </strong>
                {formatWinRateText(
                  signalsRes.posterior_stats.win_rate_5d_pct,
                  signalsRes.posterior_stats.evaluated_5d_count,
                )
                  ? `（胜率 ${formatWinRateText(
                      signalsRes.posterior_stats.win_rate_5d_pct,
                      signalsRes.posterior_stats.evaluated_5d_count,
                    )} · 均值 ${signalsRes.posterior_stats.avg_ret_5d_pct}%）`
                  : `（样本不足 ${MIN_WIN_RATE_SAMPLES} 笔，不显示胜率）`}
              </span>
              <span>
                20日已到期后验样本：
                <strong className="num ml-1 text-ink">
                  {signalsRes.posterior_stats.evaluated_20d_count ?? 0} 笔
                </strong>
                {formatWinRateText(
                  signalsRes.posterior_stats.win_rate_20d_pct,
                  signalsRes.posterior_stats.evaluated_20d_count,
                )
                  ? `（胜率 ${formatWinRateText(
                      signalsRes.posterior_stats.win_rate_20d_pct,
                      signalsRes.posterior_stats.evaluated_20d_count,
                    )} · 均值 ${signalsRes.posterior_stats.avg_ret_20d_pct}%）`
                  : `（样本不足 ${MIN_WIN_RATE_SAMPLES} 笔，不显示胜率）`}
              </span>
            </div>
          ) : null}

          {!signalsRes || signalsRes.items.length === 0 ? (
            <EmptyBlock
              title="当前暂无满足筛选条件的策略信号（宁缺毋滥）"
              description={
                deployments.length === 0
                  ? "你还没有创建运行中的策略部署。切到上方「独立多标虚拟账户」从已固化的策略版本启动一个虚拟盘并推进水位，即可生成带完整证据链的信号。"
                  : "已启用部署在当前闭合行情下未发生新的仓位变化（持续持有不重复刷屏，数据缺失时不硬凑信号）。"
              }
            />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>级别 / 状态</Th>
                  <Th>标的</Th>
                  <Th>动作与目标仓位</Th>
                  <Th>所属策略版本</Th>
                  <Th className="text-right">收盘参考价 / 有效期</Th>
                  <Th className="text-right">5日 / 20日后验</Th>
                  <Th className="text-right">详情</Th>
                </tr>
              </thead>
              <tbody>
                {signalsRes.items.map((sig: EngineFormalSignalItem) => {
                  const isExp = expandedSignalId === sig.id;
                  const act = actionMeta(sig.action);
                  const opp = oppStatusMeta(sig.opportunity_status);
                  return (
                    <Fragment key={sig.id}>
                      <tr
                        className="cursor-pointer hover:bg-surface/70"
                        onClick={() => setExpandedSignalId(isExp ? null : sig.id)}
                      >
                        <Td>
                          <div className="flex flex-wrap items-center gap-1">
                            <Pill tone={sig.classification === "FORMAL" ? "positive" : "caution"}>
                              {sig.classification === "FORMAL" ? "正式信号" : "研究观察"}
                            </Pill>
                            <Badge tone={opp.tone}>{opp.label}</Badge>
                          </div>
                        </Td>
                        <Td>
                          <Link
                            href={`/stock/${encodeURIComponent(sig.symbol)}`}
                            onClick={(e) => e.stopPropagation()}
                            className="font-semibold text-ink hover:text-accent"
                          >
                            {sig.symbol}
                          </Link>
                          <div className="text-nano text-muted">{sig.market} · 闭合日 {sig.bar_date}</div>
                        </Td>
                        <Td>
                          <Pill tone={act.tone}>{act.label}</Pill>
                          <div className="num mt-0.5 text-nano text-muted">
                            {sig.prev_weight_pct}% → {sig.target_weight_pct}%（{labelExecutionStatusZh(sig.execution_status).label}）
                          </div>
                        </Td>
                        <Td className="text-micro">
                          <div className="font-medium text-ink">{sig.strategy_name_zh}</div>
                          <div className="text-muted">版本 {sig.version_tag}</div>
                        </Td>
                        <Td className="num text-right text-micro">
                          <div className="font-medium text-ink">{fmtNumber(sig.reference_price, 2)}</div>
                          <div className="text-muted">有效至 {sig.valid_until_date}</div>
                        </Td>
                        <Td className="num text-right text-micro">
                          {sig.ret_5d_pct != null || sig.ret_20d_pct != null ? (
                            <div>
                              <span>
                                5D{" "}
                                {sig.ret_5d_pct != null
                                  ? `${sig.ret_5d_pct >= 0 ? "+" : ""}${sig.ret_5d_pct}%`
                                  : "—"}
                              </span>
                              {" · "}
                              <span>
                                20D{" "}
                                {sig.ret_20d_pct != null
                                  ? `${sig.ret_20d_pct >= 0 ? "+" : ""}${sig.ret_20d_pct}%`
                                  : "—"}
                              </span>
                            </div>
                          ) : (
                            <span className="text-muted">待到期窗口</span>
                          )}
                        </Td>
                        <Td className="text-right">
                          {isExp ? (
                            <ChevronUp className="ml-auto h-4 w-4 text-muted" />
                          ) : (
                            <ChevronDown className="ml-auto h-4 w-4 text-muted" />
                          )}
                        </Td>
                      </tr>
                      {isExp ? (
                        <tr>
                          <Td colSpan={7} className="bg-surface/60 !p-3.5">
                            <div className="grid grid-cols-1 gap-2.5 text-micro md:grid-cols-2">
                              <div className="rounded-lg border border-border/70 bg-panel p-2.5">
                                <div className="font-semibold text-ink">1. 为什么出现这条信号</div>
                                <p className="mt-1 text-muted">{sig.detail_5part.why_triggered_zh}</p>
                              </div>
                              <div className="rounded-lg border border-border/70 bg-panel p-2.5">
                                <div className="font-semibold text-ink">2. 这条策略是否可靠（样本外与盲测证据）</div>
                                <p className="mt-1 text-muted">{sig.detail_5part.reliability_zh}</p>
                              </div>
                              <div className="rounded-lg border border-border/70 bg-panel p-2.5">
                                <div className="font-semibold text-ink">3. 需要怎么观察（成交时点与失效线）</div>
                                <p className="mt-1 text-muted">{sig.detail_5part.how_to_observe_zh}</p>
                              </div>
                              <div className="rounded-lg border border-border/70 bg-panel p-2.5">
                                <div className="font-semibold text-ink">4. 虚拟账户计划与真实资金边界</div>
                                <p className="mt-1 text-muted">{sig.detail_5part.account_plan_zh}</p>
                              </div>
                              <div className="rounded-lg border border-border/70 bg-panel p-2.5 md:col-span-2">
                                <div className="font-semibold text-ink">5. 后续跟踪与后验表现</div>
                                <p className="mt-1 text-muted">{sig.detail_5part.posterior_outcome_zh}</p>
                              </div>
                            </div>
                          </Td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </Card>
      ) : null}

      {/* ========================================================= 2. VIRTUAL ACCOUNTS & GUARDIAN */}
      {subView === "virtual_accounts" ? (
        <div className="space-y-4">
          {/* Create Deployment Card */}
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <Plus className="h-4 w-4 text-accent" aria-hidden />
                  从不可变策略版本新建部署 / 独立虚拟账户
                </span>
              }
              description="绑定已固化的策略版本（锁定规则与参数），使用虚拟资金按四市场规则在次日开盘价模拟成交，真实计入滑点费用与前向净值；回撤越线自动暂停。"
            />

            {versions.length === 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border/70 bg-surface/50 p-3 text-micro">
                <span className="text-muted">
                  当前还没有已固化的策略版本。请先前往策略中心跑完组合回测或三段防过拟合进化并点击「固化为策略版本」。
                </span>
                <Button variant="primary" size="sm" href="/strategy?tab=portfolio">
                  前往策略中心固化版本
                </Button>
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                <label className="block space-y-1 md:col-span-2">
                  <span className="text-micro font-medium text-muted">选择不可变策略版本</span>
                  <select
                    value={selectedVerId}
                    onChange={(e) => setSelectedVerId(Number(e.target.value))}
                    className="w-full rounded-lg border border-border bg-surface px-2.5 py-2 text-body text-ink"
                  >
                    {versions.map((v) => (
                      <option key={v.id} value={v.id}>
                        [{v.verdict === "PASS" ? "已通过" : "观察中"}] {v.name_zh}（{v.version_tag} · {labelUniversePoolZh(v.universe_ref)}）
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-micro font-medium text-muted">运行模式</span>
                  <select
                    value={depMode}
                    onChange={(e) =>
                      setDepMode(e.target.value as "VIRTUAL_PAPER" | "FORMAL_NOTIFY" | "RESEARCH_OBSERVE")
                    }
                    className="w-full rounded-lg border border-border bg-surface px-2.5 py-2 text-body text-ink"
                  >
                    <option value="VIRTUAL_PAPER">虚拟模拟账户 + 信号记账（推荐）</option>
                    <option value="FORMAL_NOTIFY">纯正式信号通知（仅限已通过验证版本）</option>
                    <option value="RESEARCH_OBSERVE">纯研究观察（不记正式战绩）</option>
                  </select>
                </label>

                <div className="grid grid-cols-2 gap-2">
                  <label className="block space-y-1">
                    <span className="text-micro font-medium text-muted">虚拟本金</span>
                    <input
                      type="number"
                      min={10000}
                      step={10000}
                      value={depCap}
                      onChange={(e) => setDepCap(Math.max(10000, Number(e.target.value) || 100000))}
                      className="w-full rounded-lg border border-border bg-surface px-2 py-2 text-body text-ink"
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-micro font-medium text-muted">守护回撤红线%</span>
                    <input
                      type="number"
                      min={3}
                      max={60}
                      value={depMaxDd}
                      onChange={(e) => setDepMaxDd(Math.max(3, Math.min(60, Number(e.target.value) || 20)))}
                      className="w-full rounded-lg border border-border bg-surface px-2 py-2 text-body text-ink"
                    />
                  </label>
                </div>

                <div className="md:col-span-4 flex justify-end">
                  <Button
                    variant="primary"
                    size="sm"
                    loading={creatingDep}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
                    onClick={() => void handleCreateDeployment()}
                  >
                    创建部署并启动虚拟账本
                  </Button>
                </div>
              </div>
            )}
          </Card>

          {/* Deployments List */}
          <Card>
            <CardHeader
              title="运行中的策略部署与健康守护（健康 → 警戒 → 自动暂停）"
              description="点击「推进闭合水位」可按日线水位幂等扫描最新行情并按次日开盘价模拟撮合（重复点击零重复信号）。"
            />

            {deployments.length === 0 ? (
              <EmptyBlock
                title="暂无活动策略部署"
                description="在上方选择一个已固化策略版本创建部署后，即可在此跟踪前向虚拟净值与守护状态。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>部署名称 / 版本</Th>
                    <Th>信号定级 / 水位</Th>
                    <Th className="text-right">虚拟净值 / 前向收益</Th>
                    <Th className="text-right">最大回撤 / 红线</Th>
                    <Th>守护器状态</Th>
                    <Th className="text-right">操作</Th>
                  </tr>
                </thead>
                <tbody>
                  {deployments.map((dep) => {
                    const gm = guardianMeta(dep.guardian_state);
                    return (
                      <tr
                        key={dep.id}
                        className={clsx(selectedDepId === dep.id ? "bg-accent/5" : undefined)}
                      >
                        <Td>
                          <div className="font-semibold text-ink">
                            {dep.name_zh}{" "}
                            <Badge tone="accent" className="ml-1">
                              {dep.version_tag}
                            </Badge>
                          </div>
                          <div className="text-nano text-muted">{labelUniversePoolZh(dep.universe_ref)}</div>
                        </Td>
                        <Td className="text-micro">
                          <Pill tone={dep.classification === "FORMAL" ? "positive" : "caution"}>
                            {dep.classification === "FORMAL" ? "正式策略" : "研究观察"}
                          </Pill>
                          <div className="num mt-0.5 text-muted">
                            水位：{dep.last_watermark_date || "尚未初始化"}
                          </div>
                        </Td>
                        <Td className="num text-right">
                          <div className="font-semibold text-ink">{fmtNumber(dep.current_equity, 2)}</div>
                          <div
                            className={clsx(
                              "text-micro",
                              dep.total_return_pct >= 0 ? "text-positive" : "text-negative",
                            )}
                          >
                            {dep.total_return_pct >= 0 ? "+" : ""}
                            {dep.total_return_pct}%（{dep.total_virtual_trades} 笔成交）
                          </div>
                        </Td>
                        <Td className="num text-right text-micro">
                          <div className="font-medium text-negative">-{dep.max_drawdown_pct}%</div>
                          <div className="text-muted">红线 -{dep.max_allowed_dd_pct}%</div>
                        </Td>
                        <Td>
                          <Pill tone={gm.tone}>{gm.label}</Pill>
                          {dep.guardian_reason_zh ? (
                            <div className="mt-0.5 max-w-[230px] truncate text-nano text-muted" title={dep.guardian_reason_zh}>
                              {dep.guardian_reason_zh}
                            </div>
                          ) : null}
                        </Td>
                        <Td className="text-right">
                          <div className="flex flex-wrap justify-end gap-1.5">
                            <Button
                              variant="primary"
                              size="sm"
                              loading={steppingDepId === dep.id}
                              onClick={() =>
                                void handleStepDeployment(dep, dep.last_watermark_date ? 5 : 25)
                              }
                            >
                              {dep.last_watermark_date ? "推进水位" : "初始化近25日"}
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => void loadVirtualAccount(dep.id)}
                            >
                              账本明细
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              icon={
                                dep.status === "RUNNING" ? (
                                  <Pause className="h-3.5 w-3.5" />
                                ) : (
                                  <Play className="h-3.5 w-3.5" />
                                )
                              }
                              onClick={() => void handleToggleDeploymentPause(dep)}
                            >
                              {dep.status === "RUNNING" ? "暂停" : "恢复"}
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              icon={<Archive className="h-3.5 w-3.5" />}
                              onClick={() => void handleArchiveDeployment(dep)}
                            >
                              归档
                            </Button>
                          </div>
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </TableWrap>
            )}
          </Card>

          {/* Selected Virtual Account Detail */}
          {vaDetail ? (
            <Card>
              <CardHeader
                title={`虚拟账户账本明细 · ${vaDetail.deployment.name_zh}`}
                description={`虚拟现金 ${fmtNumber(vaDetail.deployment.cash, 2)} · 虚拟总净值 ${fmtNumber(vaDetail.deployment.current_equity, 2)} · 水位 ${vaDetail.deployment.last_watermark_date || "—"}`}
                aside={
                  vaLoading ? <span className="text-micro text-muted">更新中…</span> : null
                }
              />

              {vaDetail.equity_curve.length > 1 ? (
                <div className="mb-4 h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={vaDetail.equity_curve} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />
                      <XAxis dataKey="date" tick={{ fontSize: 11, fill: tickColor }} minTickGap={32} />
                      <YAxis
                        orientation="right"
                        domain={["auto", "auto"]}
                        tickFormatter={compactMoney}
                        tick={{ fontSize: 11, fill: tickColor }}
                        width={56}
                      />
                      <Tooltip
                        formatter={(v: unknown, name: unknown) => [
                          typeof v === "number" ? fmtNumber(v, 2) : "—",
                          name === "equity" ? "虚拟账户净值" : "对照基准",
                        ]}
                      />
                      <Line type="monotone" dataKey="equity" stroke="#2563EB" strokeWidth={2} dot={false} />
                      <Line
                        type="monotone"
                        dataKey="benchmark"
                        stroke="#94A3B8"
                        strokeWidth={1.5}
                        strokeDasharray="4 4"
                        dot={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : null}

              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <div>
                  <div className="mb-2 text-micro font-semibold text-ink">
                    当前虚拟持仓 ({vaDetail.positions.length})
                  </div>
                  {vaDetail.positions.length === 0 ? (
                    <div className="rounded-lg border border-border/60 p-3 text-micro text-muted">
                      当前空仓（全部持有虚拟现金）
                    </div>
                  ) : (
                    <TableWrap>
                      <thead>
                        <tr>
                          <Th>标的</Th>
                          <Th className="text-right">虚拟数量</Th>
                          <Th className="text-right">成本 / 现价</Th>
                          <Th className="text-right">仓位占比</Th>
                          <Th className="text-right">浮盈</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {vaDetail.positions.map((p) => (
                          <tr key={p.symbol}>
                            <Td className="font-medium">{p.symbol}</Td>
                            <Td className="num text-right">{fmtNumber(p.quantity, 2)}</Td>
                            <Td className="num text-right text-micro">
                              {fmtNumber(p.avg_entry_price, 2)} / {fmtNumber(p.last_price, 2)}
                            </Td>
                            <Td className="num text-right">{p.actual_weight_pct}%</Td>
                            <Td
                              className={clsx(
                                "num text-right",
                                p.unrealized_pnl >= 0 ? "text-positive" : "text-negative",
                              )}
                            >
                              {p.unrealized_pnl >= 0 ? "+" : ""}
                              {fmtNumber(p.unrealized_pnl, 2)}
                            </Td>
                          </tr>
                        ))}
                      </tbody>
                    </TableWrap>
                  )}
                </div>

                <div>
                  <div className="mb-2 text-micro font-semibold text-ink">
                    虚拟委托与次日开盘成交记录（含滑点偏差 bps）
                  </div>
                  {vaDetail.orders.length === 0 ? (
                    <div className="rounded-lg border border-border/60 p-3 text-micro text-muted">
                      暂无虚拟订单流水
                    </div>
                  ) : (
                    <TableWrap>
                      <thead>
                        <tr>
                          <Th>信号日 → 成交日</Th>
                          <Th>标的 / 方向</Th>
                          <Th className="text-right">成交价 / 滑点</Th>
                          <Th>状态</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {vaDetail.orders.slice(0, 15).map((o) => (
                          <tr key={o.id}>
                            <Td className="num text-micro">
                              {o.signal_bar_date} → {o.filled_bar_date || "待下日开盘"}
                            </Td>
                            <Td className="text-micro">
                              <span className="font-medium text-ink">{o.symbol}</span>{" "}
                              <Pill tone={o.side === "BUY" ? "positive" : "negative"}>{o.side}</Pill>
                            </Td>
                            <Td className="num text-right text-micro">
                              {o.fill_price != null ? fmtNumber(o.fill_price, 2) : "—"}
                              {o.slippage_bps != null ? ` (${o.slippage_bps} bps)` : ""}
                            </Td>
                            <Td className="text-micro">
                              <Badge tone={o.status === "FILLED" ? "positive" : "caution"}>
                                {o.status}
                              </Badge>
                            </Td>
                          </tr>
                        ))}
                      </tbody>
                    </TableWrap>
                  )}
                </div>
              </div>
            </Card>
          ) : null}
        </div>
      ) : null}

      {/* ========================================================= 3. OWNERSHIP & SLIPPAGE AUDIT */}
      {subView === "audit" ? (
        <div className="space-y-4">
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <Layers className="h-4 w-4 text-accent" aria-hidden />
                  分策略持仓归属硬隔离账本（保护手动底仓不被自动化策略误卖）
                </span>
              }
              description="下单网关在提交任何策略卖出委托前，强制核验该策略自身归属份额（StrategyPosition）；超出自身归属数量或触及手动底仓（manual）时直接硬拦截。"
            />

            {!auditRes || auditRes.position_ownership.length === 0 ? (
              <EmptyBlock
                title="当前模拟/券商账户暂无分策略持仓记录"
                description="当模拟盘或授权账户发生成交后，系统会自动按「手动底仓 (manual)」与「各策略 ID」分桶登记可卖上限。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>账户 ID</Th>
                    <Th>标的</Th>
                    <Th>持仓归属方</Th>
                    <Th className="text-right">归属可卖数量</Th>
                    <Th className="text-right">均价</Th>
                    <Th className="text-right">已实现盈亏</Th>
                  </tr>
                </thead>
                <tbody>
                  {auditRes.position_ownership.map((row, idx) => (
                    <tr key={`${row.account_id}-${row.symbol}-${row.strategy_id}-${idx}`}>
                      <Td className="num">#{row.account_id}</Td>
                      <Td className="font-semibold">{row.symbol}</Td>
                      <Td>
                        {row.is_manual_protected ? (
                          <Pill tone="accent">🔒 手动底仓 (manual · 策略禁卖)</Pill>
                        ) : (
                          <Badge tone="neutral">策略：{row.strategy_id}</Badge>
                        )}
                      </Td>
                      <Td className="num text-right font-medium">{fmtNumber(row.quantity, 4)}</Td>
                      <Td className="num text-right">{fmtNumber(row.avg_entry_price, 3)}</Td>
                      <Td
                        className={clsx(
                          "num text-right",
                          row.realized_pnl >= 0 ? "text-positive" : "text-negative",
                        )}
                      >
                        {row.realized_pnl >= 0 ? "+" : ""}
                        {fmtNumber(row.realized_pnl, 2)}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <ShieldAlert className="h-4 w-4 text-accent" aria-hidden />
                  执行滑点偏差审计（信号参考价 vs 实际成交价 · 基点 bps）
                </span>
              }
              description="持续对比理想信号参考价与实际/虚拟成交价的损耗（100 bps = 1%）；平均正向损耗超过 25 bps 时触发摩擦预警。"
            />

            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
                <div className="text-micro text-muted">虚拟账户成交 / 规则拒单</div>
                <div className="num mt-1 text-lg font-semibold text-ink">
                  {auditRes?.virtual_execution_audit.filled_count ?? 0} 笔成交 /{" "}
                  {auditRes?.virtual_execution_audit.rejected_count ?? 0} 笔拒单
                </div>
              </div>
              <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
                <div className="text-micro text-muted">虚拟盘平均开盘滑点损耗</div>
                <div className="num mt-1 text-lg font-semibold text-ink">
                  {auditRes?.virtual_execution_audit.avg_open_slippage_bps != null
                    ? `${auditRes.virtual_execution_audit.avg_open_slippage_bps} bps`
                    : "—"}
                </div>
              </div>
              <div className="rounded-xl border border-border/70 bg-surface/60 p-3">
                <div className="text-micro text-muted">收盘信号至次日成交含跳空总偏差</div>
                <div className="num mt-1 text-lg font-semibold text-ink">
                  {auditRes?.virtual_execution_audit.avg_signal_to_fill_bps != null
                    ? `${auditRes.virtual_execution_audit.avg_signal_to_fill_bps} bps`
                    : "—"}
                </div>
              </div>
            </div>

            {auditRes && auditRes.oms_strategy_slippage.length > 0 ? (
              <div className="mt-3">
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>账户成交策略</Th>
                      <Th className="text-right">成交笔数</Th>
                      <Th className="text-right">平均逆向滑点 (bps)</Th>
                      <Th className="text-right">最差单笔滑点 (bps)</Th>
                      <Th>摩擦诊断</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {auditRes.oms_strategy_slippage.map((s) => (
                      <tr key={s.strategy_id}>
                        <Td className="font-medium">{s.strategy_id}</Td>
                        <Td className="num text-right">{s.fills_count}</Td>
                        <Td className="num text-right">{s.avg_adverse_slippage_bps} bps</Td>
                        <Td className="num text-right">{s.worst_adverse_slippage_bps} bps</Td>
                        <Td>
                          <Pill tone={s.drift_warning ? "caution" : "positive"}>
                            {s.drift_warning ? "滑点偏高 (>25bps)" : "摩擦可控"}
                          </Pill>
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}
    </div>
  );
}
