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
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  Notice,
  Pill,
  type PillTone,
} from "@/components/ui";

const UNIVERSE_OPTIONS = [
  { value: "", label: "自动按大白话识别标的池（推荐）" },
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
    title_zh: "美股强势股回踩低吸",
    badge_zh: "胜率优先",
    prompt:
      "帮我做一个美股核心龙头策略：只买站稳 50 日均线、回调不追高（RSI 别过热）的强势股，每周调仓拿前 5 只，按低波动分配仓位，最大回撤超 15% 就停。",
  },
  {
    id: "ai_semi_breakout",
    title_zh: "AI 半导体主升浪先锋",
    badge_zh: "高弹性进攻",
    prompt:
      "聚焦半导体和 AI 芯片龙头，捕捉站上 20 日线且放量走强的主升浪动量股，每周换仓拿最强的 4 只，按得分加权，回撤红线 18%。",
  },
  {
    id: "cn_lowvol_steady",
    title_zh: "A 股稳健低波轮动",
    badge_zh: "控制回撤",
    prompt:
      "做一个 A 股核心池稳健策略：要求趋势向上、波动率低、别买高位过热股，每周调仓选 5 只，按低波风险平价配置，最大回撤控制 12%。",
  },
  {
    id: "hk_tech_rebound",
    title_zh: "港股科技超跌企稳反弹",
    badge_zh: "左侧性价比",
    prompt:
      "在港股重点科技池里找跌到低位缩量企稳、资金开始回流的标的，每周调仓选前 4 只，等权持有，最大回撤 15%。",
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
  onSendToPortfolio,
}: {
  initialPrompt?: string;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
}) {
  const { toast } = useToast();
  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;
  const [presets, setPresets] = useState<EngineCopilotPresetItem[]>(DEFAULT_PRESETS);
  const [llmConfigured, setLlmConfigured] = useState(false);
  const [prompt, setPrompt] = useState(() => initialPrompt?.trim() || DEFAULT_PRESETS[0].prompt);
  const [universeOverride, setUniverseOverride] = useState("");
  const [period, setPeriod] = useState<"1y" | "2y">("1y");
  const [synthesizing, setSynthesizing] = useState(false);
  const [draft, setDraft] = useState<EngineCopilotSynthesizeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialPrompt && initialPrompt.trim()) {
      setPrompt(initialPrompt.trim());
    }
  }, [initialPrompt]);
  const [showDsl, setShowDsl] = useState(false);
  const [deploying, setDeploying] = useState(false);
  const [deployedBanner, setDeployedBanner] = useState<string | null>(null);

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
          title: "请先写一句你的策略想法",
          description: "例如：「美股站稳 50 日均线、回调不追高的强势股，每周选 5 只，最大回撤 15%」",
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
          title: `已生成并验真「${res.name_zh}」`,
          description: res.readiness?.label_zh || "已完成安全语法编译与历史回测检验",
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
        action: { label: "去模拟盘竞技场看战绩 →", href: "/trading" },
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

  const handleSendToEvolution = () => {
    if (!draft || !onSendToPortfolio) return;
    onSendToPortfolio({
      sourceMode: "inline",
      kind: "dsl_cross_section",
      nameZh: draft.name_zh,
      sourceCode: draft.source_code,
      universeRef: draft.universe_ref,
      benchmarkSymbol: draft.benchmark_symbol,
      autoAction: "evolution",
    });
  };

  const bt = draft?.backtest;
  const stress = bt?.cost_stress_2x;

  return (
    <div className="space-y-4" data-testid="ai-strategy-copilot-panel">
      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Bot className="h-4 w-4 text-accent" aria-hidden />
              <span>AI 一句话写策略 · 自动回测 & 一键投入影子盘</span>
              <Pill tone="positive">安全 AST 编译 · 零代码门槛</Pill>
              <Badge tone={llmConfigured ? "accent" : "neutral"}>
                {llmConfigured ? "大模型精调 + 确定性引擎双保底" : "确定性量化合成引擎（免 Key 即用）"}
              </Badge>
            </span>
          }
          description="用大白话说出你想怎么赚钱（市场、买点、持股数、回撤底线），系统自动翻译为严格风控的 Strategy DSL，立刻按真实手续费 + 双倍滑点压测，合格后一键投入自动影子虚拟盘实测跟踪！"
        />

        <div className="space-y-3.5 border-t border-line p-4">
          {/* Curated 1-click Plain-Chinese Prompts */}
          <div>
            <div className="mb-1.5 text-nano font-medium text-muted">
              高频赚钱思路一键填入（点击即可体验）：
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
                  <span className="rounded-pill bg-panelAlt px-1.5 py-0.5 text-[10px] text-muted">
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
                用一句大白话描述你的交易策略
              </span>
              <textarea
                rows={3}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="例如：聚焦美股半导体和 AI 龙头，只买站稳 50 日均线、回调不追高的强势股，每周换仓拿最强的 4 只，回撤红线 15%。"
                className="mt-1.5 w-full rounded-subcard border border-lineStrong bg-panelSolid p-3 text-label leading-relaxed text-ink outline-none transition-colors focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30"
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="目标标的池"
                  value={universeOverride}
                  onChange={(e) => setUniverseOverride(e.target.value)}
                  className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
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
            <Notice tone="danger" title="合成或回测遇到问题">
              <span className="text-micro">{error}</span>
            </Notice>
          ) : null}

          {deployedBanner ? (
            <Notice tone="success" title="策略已成功投入自动影子虚拟盘！">
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                <span>{deployedBanner}</span>
                <Link
                  href="/trading"
                  className="inline-flex items-center gap-1 font-semibold text-accentStrong underline"
                >
                  去影子盘竞技场看实时排名与交易机会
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
              <div className="flex flex-wrap items-center gap-2">
                {onSendToPortfolio ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                    onClick={handleSendToEvolution}
                  >
                    送去三段防过拟合进化
                  </Button>
                ) : null}
                <Button
                  variant="primary"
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
                      跑赢基准 {fmtSignedPct(bt.metrics.excess_return_pct)}
                    </div>
                  </div>

                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="text-nano text-muted">风险收益比（夏普）</div>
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
                      影子守护红线 -{draft.max_allowed_dd_pct.toFixed(0)}%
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
                      {stress?.survives_2x_cost ? "2x 摩擦依然稳健" : "需关注高频换手磨损"}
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
                    <strong className="text-ink">大白话回测结论：</strong>
                    {bt.plain_summary_zh}
                    {stress?.summary_plain_zh ? ` ${stress.summary_plain_zh}` : ""}
                  </p>
                ) : null}

                {bt.current_holdings && bt.current_holdings.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1.5 text-micro">
                    <span className="font-semibold text-ink">最新一期模拟持仓预览：</span>
                    {bt.current_holdings.map((h) => (
                      <Link
                        key={h.symbol}
                        href={`/trend?symbol=${encodeURIComponent(h.symbol)}`}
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
              <Notice tone="warn" title="已完成语法安全编译，即时回测暂被行情源限流跳过">
                <span className="text-micro">
                  {draft.backtest_error}（你仍可将策略直接投入自动影子虚拟盘或送去「多标组合回测」继续验证。）
                </span>
              </Notice>
            ) : null}

            {/* 4-Part Plain-Chinese Strategy Rule Breakdown */}
            <div className="grid gap-2.5 md:grid-cols-2">
              <div className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <CheckCircle2 className="h-3.5 w-3.5 text-positive" aria-hidden />
                  <span>为什么这么买（入场硬过滤）</span>
                </div>
                <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                  {draft.explanation.buy_rule_plain_zh}
                </p>
              </div>
              <div className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>怎么挑最强的（截面排序打分）</span>
                </div>
                <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                  {draft.explanation.ranking_rule_plain_zh}
                </p>
              </div>
              <div className="rounded-subcard border border-line bg-panelSolid p-3">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
                  <span>仓位分配与回撤红线</span>
                </div>
                <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                  {draft.explanation.risk_control_plain_zh}
                </p>
              </div>
              <div className="rounded-subcard border border-caution/30 bg-caution/5 p-3">
                <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
                  <span>诚实风险提示（什么行情容易亏）</span>
                </div>
                <p className="mt-1 text-micro leading-relaxed text-inkSoft">
                  {draft.explanation.weak_regime_warning_zh}
                </p>
              </div>
            </div>

            {/* Collapsible AST-Verified Strategy DSL Code Preview */}
            <div className="rounded-subcard border border-line bg-panelAlt/35 p-3">
              <button
                type="button"
                onClick={() => setShowDsl((v) => !v)}
                className="flex w-full items-center justify-between gap-2 text-left text-micro font-semibold text-ink"
              >
                <span className="inline-flex items-center gap-1.5">
                  <Code2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span>查看已通过安全 AST 编译的 Strategy DSL 规则源码</span>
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
    </div>
  );
}
