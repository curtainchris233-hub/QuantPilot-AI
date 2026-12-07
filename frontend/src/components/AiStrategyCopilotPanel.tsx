"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  Code2,
  FlaskConical,
  Layers,
  Play,
  Rocket,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  deployCopilotStrategyToShadow,
  fetchCopilotPresets,
  synthesizeCopilotStrategy,
  type EngineCopilotPresetItem,
  type EngineCopilotSynthesizeResponse,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import { saveVisitorShadowStrategy } from "@/lib/visitorSandbox";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import { DslRuleBuilderPanel, type DslRuleSeed } from "@/features/strategy/DslRuleBuilderPanel";
import { PythonSandboxPanel, type PythonSandboxSeed } from "@/features/strategy/PythonSandboxPanel";
import { ChevronToggle, Collapsible, InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  Notice,
  Pill,
  SegmentedTabs,
  type PillTone,
} from "@/components/ui";

export type StrategyCreateMode = "nl" | "dsl" | "sandbox";

const UNIVERSE_OPTIONS = [
  { value: "", label: "自动根据描述识别标的池（推荐）" },
  { value: "pool:US", label: "美股核心池" },
  { value: "pool:CN", label: "A 股核心池" },
  { value: "pool:HK", label: "港股重点池" },
  { value: "pool:CRYPTO", label: "加密现货池" },
  { value: "theme:semiconductor", label: "半导体与晶圆设备主线" },
  { value: "theme:ai_infra", label: "AI 算力基础设施主线" },
  { value: "theme:optical", label: "光通信与高速互联主线" },
  { value: "theme:power", label: "电力电网与核能基荷主线" },
];

const DEFAULT_PRESETS: EngineCopilotPresetItem[] = [
  {
    id: "us_pullback_leaders",
    title_zh: "美股趋势回踩低吸",
    badge_zh: "趋势回踩",
    prompt:
      "构建美股核心池趋势回踩策略：要求价格站稳 50 日均线、RSI 未过热（低于 72），每周调仓持有前 5 只标的，按低波动率加权配置，最大回撤止损线设为 15%。",
  },
  {
    id: "ai_semi_breakout",
    title_zh: "半导体动量轮动",
    badge_zh: "行业动量",
    prompt:
      "聚焦半导体与 AI 算力标的，筛选站上 20 日均线且成交量放大、短期动量靠前的标的，每周调仓持有前 4 只，按综合得分加权，回撤控制线 18%。",
  },
  {
    id: "cn_lowvol_steady",
    title_zh: "A 股低波质量轮动",
    badge_zh: "低波防守",
    prompt:
      "在 A 股核心池中筛选中期趋势向上、20 日波动率较低且非高位过热的标的，每周调仓持有 5 只，采用低波动风险平价权重，组合最大回撤上限 12%。",
  },
  {
    id: "hk_tech_rebound",
    title_zh: "港股超跌企稳反转",
    badge_zh: "均值回归",
    prompt:
      "在港股重点池中筛选经历阶段回调后缩量企稳、资金流开始转正的标的，每周调仓持有前 4 只，等权配置，最大回撤控制 15%。",
  },
];

function readinessTone(verdict?: string): PillTone {
  if (verdict === "PASS") return "positive";
  if (verdict === "REJECT") return "negative";
  return "caution";
}

function fmtSignedPct(val: unknown): string {
  const n = typeof val === "number" ? val : Number(val);
  if (!Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
}

function fmtFixed(val: unknown, digits = 2): string {
  const n = typeof val === "number" ? val : Number(val);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(digits);
}

export function AiStrategyCopilotPanel({
  initialPrompt,
  createMode,
  onCreateModeChange,
  hideModeTabs = false,
  dslSeed,
  sandboxSeed,
  onSendToPortfolio,
}: {
  initialPrompt?: string;
  createMode?: StrategyCreateMode;
  onCreateModeChange?: (mode: StrategyCreateMode) => void;
  hideModeTabs?: boolean;
  dslSeed?: DslRuleSeed | null;
  sandboxSeed?: PythonSandboxSeed | null;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
}) {
  const { toast } = useToast();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;

  const [internalMode, setInternalMode] = useState<StrategyCreateMode>("nl");
  const activeMode = createMode ?? internalMode;
  const setMode = onCreateModeChange ?? setInternalMode;

  const [presets, setPresets] = useState<EngineCopilotPresetItem[]>(DEFAULT_PRESETS);
  const [llmConfigured, setLlmConfigured] = useState(false);
  const [prompt, setPrompt] = useState(() => initialPrompt?.trim() || DEFAULT_PRESETS[0].prompt);
  const [universeOverride, setUniverseOverride] = useState("");
  const [period, setPeriod] = useState<"1y" | "2y">("1y");
  const [synthesizing, setSynthesizing] = useState(false);
  const [draft, setDraft] = useState<EngineCopilotSynthesizeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showDsl, setShowDsl] = useState(false);
  const [deploying, setDeploying] = useState(false);
  const [deployedBanner, setDeployedBanner] = useState<string | null>(null);

  useEffect(() => {
    if (initialPrompt && initialPrompt.trim()) {
      setPrompt(initialPrompt.trim());
    }
  }, [initialPrompt]);

  useEffect(() => {
    let alive = true;
    fetchCopilotPresets()
      .then((res) => {
        if (!alive) return;
        if (res.presets?.length) setPresets(res.presets);
        setLlmConfigured(Boolean(res.llm_configured));
      })
      .catch(() => {
        /* fallback to curated defaults silently */
      });
    return () => {
      alive = false;
    };
  }, []);

  const handleSynthesize = useCallback(
    async (customPrompt?: string) => {
      const targetPrompt = (customPrompt ?? prompt).trim();
      if (targetPrompt.length < 3) {
        toast({
          tone: "warn",
          title: "请输入策略逻辑描述",
          description: "例如：「美股核心池站稳 50 日均线、RSI 低于 72，每周持有 5 只，最大回撤 15%」",
        });
        return;
      }
      setSynthesizing(true);
      setError(null);
      setDeployedBanner(null);
      try {
        const res = await synthesizeCopilotStrategy({
          prompt: targetPrompt,
          universe_ref: universeOverride || undefined,
          use_llm: true,
          verify_now: true,
          period,
          initial_capital: 100000,
        });
        setDraft(res);
        toast({
          tone: res.readiness?.verdict === "PASS" ? "success" : "info",
          title: `已生成并回测「${res.name_zh}」`,
          description: res.readiness?.label_zh || "已完成规则安全校验与历史回测验证",
        });
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : "策略生成或回测失败，请稍后重试";
        setError(msg);
        toast({ tone: "danger", title: "生成策略失败", description: msg });
      } finally {
        setSynthesizing(false);
      }
    },
    [prompt, universeOverride, period, toast],
  );

  const handleDeployToShadow = async () => {
    if (!draft) return;
    if (!canMutate) {
      const saved = saveVisitorShadowStrategy({
        name_zh: draft.name_zh,
        universe_ref: draft.universe_ref,
        benchmark_symbol: draft.benchmark_symbol,
        source_code: draft.source_code,
        prompt: draft.prompt,
        max_allowed_dd_pct: draft.max_allowed_dd_pct,
      });
      const msg = `已将「${saved.name_zh}」保存在当前浏览器本地模拟沙箱（不影响线上共享模拟盘）。如需写入云端持续自动跟踪，请登录管理员账号。`;
      setDeployedBanner(msg);
      toast({
        tone: "success",
        title: "已保存至浏览器本地模拟沙箱",
        description: msg,
        action: { label: "管理员登录 →", href: "/login?next=/strategy?tab=copilot" },
      });
      return;
    }
    setDeploying(true);
    setDeployedBanner(null);
    try {
      const res = await deployCopilotStrategyToShadow({
        source_code: draft.source_code,
        name_zh: draft.name_zh,
        universe_ref: draft.universe_ref,
        benchmark_symbol: draft.benchmark_symbol,
        initial_capital: 100000,
        max_allowed_dd_pct: draft.max_allowed_dd_pct,
        verdict: draft.readiness?.verdict || "WARN",
        verdict_summary_zh: draft.readiness?.summary_zh,
        metrics_full: draft.backtest?.metrics as Record<string, unknown> | undefined,
        prompt: draft.prompt,
        run_initial_step: true,
        lookback_bars: 10,
      });
      setDeployedBanner(res.summary_plain_zh);
      toast({
        tone: "success",
        title: `已投入自动影子虚拟盘 (${res.version_tag})`,
        description: res.summary_plain_zh,
        action: { label: "前往模拟交易查看 →", href: "/trading" },
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "投入模拟盘失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setDeploying(false);
    }
  };

  const handleSendToBacktest = (autoAction: "backtest" | "evolution" = "backtest") => {
    if (!draft || !onSendToPortfolio) return;
    onSendToPortfolio({
      sourceMode: "inline",
      kind: "dsl_cross_section",
      nameZh: draft.name_zh,
      sourceCode: draft.source_code,
      universeRef: draft.universe_ref,
      benchmarkSymbol: draft.benchmark_symbol,
      autoAction,
    });
  };

  const bt = draft?.backtest;
  const stress = bt?.cost_stress_2x;

  return (
    <div className="space-y-3.5" data-testid="ai-strategy-copilot-panel">
      {!hideModeTabs ? (
        <SegmentedTabs<StrategyCreateMode>
          ariaLabel="策略创建方式"
          value={activeMode}
          onChange={setMode}
          variant="underline"
          items={[
            { id: "nl", label: "自然语言生成", icon: <Bot className="h-3.5 w-3.5" aria-hidden /> },
            { id: "dsl", label: "可视化条件规则 (DSL)", icon: <Layers className="h-3.5 w-3.5" aria-hidden /> },
            { id: "sandbox", label: "Python 脚本沙箱", icon: <Code2 className="h-3.5 w-3.5" aria-hidden /> },
          ]}
        />
      ) : null}

      {activeMode === "dsl" ? (
        <DslRuleBuilderPanel initialSeed={dslSeed} onSendToPortfolio={onSendToPortfolio} />
      ) : activeMode === "sandbox" ? (
        <PythonSandboxPanel initialSeed={sandboxSeed} onSendToPortfolio={onSendToPortfolio} />
      ) : (
        <>
          <Card>
            <CardHeader
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <Bot className="h-4 w-4 text-accent" aria-hidden />
                  <span>自然语言策略生成</span>
                  <Pill tone="positive">规则安全校验</Pill>
                  <Badge tone={llmConfigured ? "accent" : "neutral"}>
                    {llmConfigured ? "大模型 + 确定性引擎" : "确定性规则合成引擎"}
                  </Badge>
                  <InfoTip text="系统将自然语言解析为结构化 Strategy DSL 草案，执行 1 倍常规交易成本与 2 倍成本压力测算；所有回测均为历史行情模拟，不触达实盘资金。" />
                </span>
              }
              description="用自然语言描述入场条件、风控规则与止盈止损，自动生成可回测的策略草案。"
            />

            <div className="space-y-3.5 border-t border-line p-4">
              {/* Restrained classic strategy example chips */}
              <div>
                <div className="mb-1.5 text-nano font-medium text-muted">
                  经典策略范例（点击填入）：
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {presets.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setPrompt(item.prompt);
                        setUniverseOverride("");
                      }}
                      className={clsx(
                        "pressable inline-flex items-center gap-1.5 rounded-pill border px-3 py-1 text-micro font-medium transition-colors duration-fast",
                        prompt === item.prompt
                          ? "border-accent bg-accentSoft/60 text-accentStrong"
                          : "border-line bg-panelSolid text-inkSoft hover:border-accent/45 hover:text-ink",
                      )}
                    >
                      <Sparkles className="h-3 w-3 text-accent" aria-hidden />
                      <span>{item.title_zh}</span>
                      <span className="rounded-pill bg-panelAlt px-1.5 py-0.5 text-nano text-muted">
                        {item.badge_zh}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Prompt Textarea + Controls */}
              <div className="space-y-2.5">
                <label className="block">
                  <span className="text-micro font-semibold text-ink">
                    策略规则描述（入场条件、调仓周期、仓位权重与风控约束）
                  </span>
                  <textarea
                    rows={3}
                    value={prompt}
                    onChange={(e) => setPrompt(e.target.value)}
                    placeholder="例如：在美股半导体标的池中筛选站稳 50 日均线、RSI 低于 72 的标的，每周调仓持有前 4 只，按低波动加权，最大回撤止损 15%。"
                    className="mt-1.5 w-full rounded-subcard border border-lineStrong bg-panelSolid p-3 text-label leading-relaxed text-ink outline-none transition-colors focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30"
                  />
                </label>

                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label="目标标的池"
                      value={universeOverride}
                      onChange={(e) => setUniverseOverride(e.target.value)}
                      className="min-w-[200px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
                    >
                      {UNIVERSE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <div className="inline-flex rounded-control border border-line bg-panelAlt/60 p-0.5 text-micro">
                      {(
                        [
                          { id: "1y", label: "近 1 年回测" },
                          { id: "2y", label: "近 2 年回测" },
                        ] as const
                      ).map((p) => (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => setPeriod(p.id)}
                          className={clsx(
                            "rounded-control px-2.5 py-1 font-medium transition-colors",
                            period === p.id
                              ? "bg-panelSolid text-ink shadow-xs"
                              : "text-muted hover:text-ink",
                          )}
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <Button
                    variant="primary"
                    size="md"
                    loading={synthesizing}
                    icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                    onClick={() => void handleSynthesize()}
                  >
                    {synthesizing ? "正在编译并运行 1x+2x 成本回测…" : "立即生成策略并跑历史回测"}
                  </Button>
                </div>
              </div>

              {error ? (
                <Notice tone="danger" title="策略合成或回测遇到问题">
                  <span className="text-micro">{error}</span>
                </Notice>
              ) : null}

              {deployedBanner ? (
                <Notice tone="success" title="策略已写入模拟影子盘">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                    <span>{deployedBanner}</span>
                    <Link
                      href="/trading"
                      className="inline-flex items-center gap-1 font-semibold text-accentStrong underline"
                    >
                      前往模拟交易查看跟踪记录
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden />
                    </Link>
                  </div>
                </Notice>
              ) : null}
            </div>
          </Card>

          {/* Synthesized Strategy Result Card */}
          {draft ? (
            <div data-testid="copilot-draft-result">
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      <TrendingUp className="h-4 w-4 text-accent" aria-hidden />
                      <span>{draft.name_zh}</span>
                      <Pill tone={readinessTone(draft.readiness?.verdict)}>
                        {draft.readiness?.label_zh || "已完成安全校验"}
                      </Pill>
                      <Badge tone="neutral">{draft.archetype_label_zh}</Badge>
                      <Badge tone="neutral">{draft.universe_label_zh}</Badge>
                    </span>
                  }
                  description={draft.readiness?.summary_zh}
                  aside={
                    <div className="flex flex-wrap items-center gap-1.5">
                      {onSendToPortfolio ? (
                        <>
                          <Button
                            variant="primary"
                            size="sm"
                            icon={<Layers className="h-3.5 w-3.5" aria-hidden />}
                            onClick={() => handleSendToBacktest("backtest")}
                          >
                            带入回测验证
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                            onClick={() => handleSendToBacktest("evolution")}
                          >
                            三段样本外进化
                          </Button>
                        </>
                      ) : null}
                      <Button
                        variant="secondary"
                        size="sm"
                        loading={deploying}
                        icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}
                        onClick={() => void handleDeployToShadow()}
                      >
                        一键固化并投入自动影子虚拟盘
                      </Button>
                    </div>
                  }
                />

                <div className="space-y-4 border-t border-line p-4">
                  {/* Backtest Real KPI Strip */}
                  {bt ? (
                    <div className="space-y-2.5">
                      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-5">
                        <div className="rounded-subcard border border-line bg-panelSolid p-3">
                          <div className="text-nano text-muted">扣费历史净收益</div>
                          <div
                            className={clsx(
                              "num mt-1 text-title font-bold",
                              Number(bt.metrics.total_return_pct ?? 0) >= 0
                                ? "text-positive"
                                : "text-negative",
                            )}
                          >
                            {fmtSignedPct(bt.metrics.total_return_pct)}
                          </div>
                          <div className="text-nano text-muted">
                            相对基准 {fmtSignedPct(bt.metrics.excess_return_pct)}
                          </div>
                        </div>

                        <div className="rounded-subcard border border-line bg-panelSolid p-3">
                          <div className="text-nano text-muted">夏普比率 / 年化</div>
                          <div className="num mt-1 text-title font-bold text-ink">
                            {fmtFixed(bt.metrics.sharpe_ratio, 2)}
                          </div>
                          <div className="text-nano text-muted">
                            年化收益 {fmtSignedPct(bt.metrics.cagr_pct)}
                          </div>
                        </div>

                        <div className="rounded-subcard border border-line bg-panelSolid p-3">
                          <div className="text-nano text-muted">历史最大回撤</div>
                          <div className="num mt-1 text-title font-bold text-negative">
                            -{Math.abs(Number(bt.metrics.max_drawdown_pct ?? 0)).toFixed(1)}%
                          </div>
                          <div className="text-nano text-muted">
                            风控红线 -{draft.max_allowed_dd_pct.toFixed(0)}%
                          </div>
                        </div>

                        <div className="rounded-subcard border border-line bg-panelSolid p-3">
                          <div className="text-nano text-muted">双倍交易成本抗压</div>
                          <div
                            className={clsx(
                              "num mt-1 text-title font-bold",
                              stress?.survives_2x_cost ? "text-positive" : "text-caution",
                            )}
                          >
                            {stress?.net_return_2x_pct != null
                              ? fmtSignedPct(stress.net_return_2x_pct)
                              : "—"}
                          </div>
                          <div className="text-nano text-muted">
                            {stress?.survives_2x_cost ? "2 倍成本仍为正收益" : "需留意换手成本磨损"}
                          </div>
                        </div>

                        <div className="rounded-subcard border border-line bg-panelSolid p-3">
                          <div className="text-nano text-muted">回测样本规模</div>
                          <div className="num mt-1 text-title font-bold text-ink">
                            {bt.symbols_evaluated ?? "—"} 只 / {bt.metrics.trade_count ?? 0} 笔
                          </div>
                          <div className="text-nano text-muted">
                            {bt.start_date || "—"} ~ {bt.end_date || "—"}
                          </div>
                        </div>
                      </div>

                      {bt.plain_summary_zh ? (
                        <p className="rounded-control border border-line bg-panelAlt/45 px-3 py-2 text-micro leading-relaxed text-inkSoft">
                          <strong className="text-ink">回测结论摘要：</strong>
                          {bt.plain_summary_zh}
                          {stress?.summary_plain_zh ? ` ${stress.summary_plain_zh}` : ""}
                        </p>
                      ) : null}

                      {bt.current_holdings && bt.current_holdings.length > 0 ? (
                        <div className="flex flex-wrap items-center gap-1.5 text-micro">
                          <span className="font-semibold text-ink">最新一期模拟持仓：</span>
                          {bt.current_holdings.map((h) => (
                            <Link
                              key={h.symbol}
                              href={`/stock/${encodeURIComponent(h.symbol)}`}
                              className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2.5 py-0.5 text-nano font-semibold text-ink hover:border-accent/50 hover:text-accentStrong"
                            >
                              <span>{h.symbol}</span>
                              <span className="num text-muted">{h.weight_pct.toFixed(1)}%</span>
                            </Link>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : draft.backtest_error ? (
                    <Notice tone="warn" title="已完成规则安全校验，即时回测暂未返回行情">
                      <span className="text-micro">
                        {draft.backtest_error}（可直接点击「带入回测验证」继续执行完整多股组合回测。）
                      </span>
                    </Notice>
                  ) : null}

                  {/* 4-Part Strategy Rule Breakdown */}
                  <div className="grid gap-2.5 md:grid-cols-2">
                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <CheckCircle2 className="h-3.5 w-3.5 text-positive" aria-hidden />
                        <span>入场过滤条件</span>
                      </div>
                      <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                        {draft.explanation.buy_rule_plain_zh}
                      </p>
                    </div>
                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>截面排序逻辑</span>
                      </div>
                      <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                        {draft.explanation.ranking_rule_plain_zh}
                      </p>
                    </div>
                    <div className="rounded-subcard border border-line bg-panelSolid p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
                        <span>仓位权重与风控约束</span>
                      </div>
                      <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                        {draft.explanation.risk_control_plain_zh}
                      </p>
                    </div>
                    <div className="rounded-subcard border border-caution/30 bg-caution/5 p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
                        <span>失效场景与风险提示</span>
                      </div>
                      <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                        {draft.explanation.weak_regime_warning_zh}
                      </p>
                    </div>
                  </div>

                  {/* Collapsible Strategy DSL Code Preview */}
                  <div className="rounded-subcard border border-line bg-panelAlt/35 p-3">
                    <button
                      type="button"
                      onClick={() => setShowDsl((v) => !v)}
                      className="flex w-full items-center justify-between gap-2 text-left text-micro font-semibold text-ink"
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <Code2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>查看生成的策略规则代码（已通过安全校验）</span>
                        <span className="num text-nano font-normal text-muted">
                          指纹 {draft.code_hash.slice(0, 10)} · 引用字段 {draft.referenced_fields.join(", ")}
                        </span>
                      </span>
                      <ChevronToggle open={showDsl} />
                    </button>
                    <Collapsible open={showDsl}>
                      <pre className="mt-2.5 overflow-x-auto rounded-control border border-line bg-panelSolid p-3 font-mono text-nano leading-relaxed text-ink">
                        {draft.source_code}
                      </pre>
                    </Collapsible>
                  </div>
                </div>
              </Card>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
