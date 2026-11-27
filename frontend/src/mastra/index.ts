import { Mastra } from "@mastra/core/mastra";
import { z } from "zod";
import {
  createBearAnalystAgent,
  createBullAnalystAgent,
  createDeskJudgeAgent,
  createRiskAnalystAgent,
  createSynthesizerAgent,
  type DeskRole,
  estimateStageCostUsd,
  getLlmConfig,
  getRoleModelMap,
  isLlmConfigured,
} from "@/mastra/agents/research-agents";
import { fetchQuantEngineJson, postQuantEngineJson } from "@/mastra/tools/quant-tools";

export { isLlmConfigured, getLlmConfig, getRoleModelMap };

export function detectMarketFromSymbol(symbol: string): "CN_A" | "CRYPTO" | "US" {
  const upper = symbol.trim().toUpperCase();
  if (
    upper.endsWith(".SH") ||
    upper.endsWith(".SZ") ||
    upper.endsWith(".SS") ||
    /^\d{6}$/.test(upper)
  ) {
    return "CN_A";
  }
  if (upper.endsWith("-USD") || upper.endsWith("-USDT")) {
    return "CRYPTO";
  }
  return "US";
}

export function createQuantMastra() {
  if (!isLlmConfigured()) {
    return null;
  }
  return new Mastra({
    agents: {
      bullAnalyst: createBullAnalystAgent(),
      bearAnalyst: createBearAnalystAgent(),
      riskAnalyst: createRiskAnalystAgent(),
      synthesizer: createSynthesizerAgent(),
      deskJudge: createDeskJudgeAgent(),
    },
  });
}

const SynthesisSchema = z.object({
  stance: z.enum(["BULLISH_BIAS", "NEUTRAL", "CAUTIOUS", "BEARISH_BIAS"]),
  confidence: z.number().min(0).max(1),
  key_interpretations: z.array(z.string()).min(1).max(6),
  risk_warnings: z.array(z.string()).min(1).max(6),
  invalidation_conditions: z.array(z.string()).min(1).max(5),
  synthesis_markdown: z.string().min(1),
});

// Frozen-limits Judge Schema: Zod strips any unknown / limit-mutating fields automatically.
export const JudgeVerdictSchema = z.object({
  decision: z.enum(["long", "short", "flat"]),
  verdict: z.enum(["GO", "GO_SMALLER", "NO_GO"]),
  entry: z.number().nullable(),
  stop: z.number().nullable(),
  target_1: z.number().nullable(),
  target_2: z.number().nullable(),
  p_win: z.number().min(0.01).max(0.99),
  thesis: z.string().min(1),
  edge: z.string().min(1),
  other_side: z.string().min(1),
  invalidation: z.string().min(1),
  unpaid_risks: z.array(z.string()).max(6),
});

export type DeskJudgeVerdict = z.infer<typeof JudgeVerdictSchema>;

export type StageTokenCostRow = {
  stage: DeskRole;
  model: string;
  input_tokens: number;
  output_tokens: number;
  estimated_usd: number | null;
  pricing_known: boolean;
};

export function hasSubstantiveBearCase(bearText: string): boolean {
  const txt = (bearText || "").trim();
  if (!txt || txt.includes("未返回文本结论")) {
    return false;
  }
  const cjk = (txt.match(/[\u4e00-\u9fff]/g) || []).length;
  const words = (txt.match(/[A-Za-z0-9%$.]+/g) || []).length;
  return cjk >= 24 || words >= 15;
}

function extractUsageTokens(rawUsage: unknown): { input: number; output: number } {
  if (!rawUsage || typeof rawUsage !== "object") {
    return { input: 0, output: 0 };
  }
  const u = rawUsage as Record<string, unknown>;
  const inp = Number(u.inputTokens ?? u.promptTokens ?? 0) || 0;
  const out = Number(u.outputTokens ?? u.completionTokens ?? 0) || 0;
  return { input: Math.max(0, inp), output: Math.max(0, out) };
}

function stricterVerdict(
  a: "GO" | "GO_SMALLER" | "NO_GO",
  b: "GO" | "GO_SMALLER" | "NO_GO",
): "GO" | "GO_SMALLER" | "NO_GO" {
  const rank = { NO_GO: 0, GO_SMALLER: 1, GO: 2 } as const;
  return rank[a] <= rank[b] ? a : b;
}

export type MultiAgentResearchResult = {
  symbol: string;
  market: "CN_A" | "CRYPTO" | "US";
  stance: string;
  confidence: number;
  facts: Record<string, unknown>;
  interpretations: {
    stance: string;
    confidence: number;
    key_interpretations: string[];
    bull_thesis: string;
    bear_thesis: string;
    bear_case_substantive: boolean;
    desk_judge: DeskJudgeVerdict;
    final_desk_verdict: "GO" | "GO_SMALLER" | "NO_GO";
    role_models: Record<DeskRole, string>;
    cost_breakdown: {
      stages: StageTokenCostRow[];
      total_input_tokens: number;
      total_output_tokens: number;
      total_estimated_usd: number | null;
    };
    disclaimer: string;
  };
  risks: {
    risk_warnings: string[];
    invalidation_conditions: string[];
    risk_verdict: string;
    data_limitations: string[];
    laws_evaluation: Record<string, unknown> | null;
  };
  bull_thesis: string;
  bear_thesis: string;
  risk_verdict: string;
  desk_judge: DeskJudgeVerdict;
  final_desk_verdict: "GO" | "GO_SMALLER" | "NO_GO";
  laws_evaluation: Record<string, unknown> | null;
  role_models: Record<DeskRole, string>;
  cost_breakdown: {
    stages: StageTokenCostRow[];
    total_input_tokens: number;
    total_output_tokens: number;
    total_estimated_usd: number | null;
  };
  synthesis_markdown: string;
  model_name: string;
};

export async function runMultiAgentResearch(rawSymbol: string): Promise<MultiAgentResearchResult> {
  const symbol = rawSymbol.trim().toUpperCase();
  const market = detectMarketFromSymbol(symbol);
  const roleModels = getRoleModelMap();

  // 1. Always gather deterministic facts & structural trend plan from the Python Quant Engine first.
  const [quoteRes, scoreRes, barsRes, trendRes] = await Promise.all([
    fetchQuantEngineJson<Record<string, unknown>>(`/api/market/quote/${encodeURIComponent(symbol)}`),
    fetchQuantEngineJson<Record<string, unknown>>(
      `/api/scoring/evaluate/${encodeURIComponent(symbol)}`,
    ),
    fetchQuantEngineJson<Array<Record<string, unknown>>>(
      `/api/market/bars/${encodeURIComponent(symbol)}?period=3mo`,
    ),
    fetchQuantEngineJson<Record<string, unknown>>(
      `/api/trend/analyze/${encodeURIComponent(symbol)}?interval=1d`,
    ),
  ]);

  const quote = quoteRes.ok ? quoteRes.data : null;
  const score = scoreRes.ok ? scoreRes.data : null;
  const bars = barsRes.ok && Array.isArray(barsRes.data) ? barsRes.data : [];
  const trendPlan =
    trendRes.ok && trendRes.data && typeof trendRes.data.plan === "object"
      ? (trendRes.data.plan as Record<string, unknown>)
      : null;
  const recentBars = bars.slice(-20);

  const facts: Record<string, unknown> = {
    symbol,
    market,
    captured_at: new Date().toISOString(),
    quote_available: Boolean(quote && quote.quality_status !== "UNAVAILABLE"),
    quote: quote ?? { quality_status: "UNAVAILABLE", error: quoteRes.ok ? null : quoteRes.error },
    score_available: Boolean(score),
    score: score
      ? {
          investment_score: score.investment_score,
          timing_score: score.timing_score,
          risk_score: score.risk_score,
          composite_score: score.composite_score,
          data_quality: score.data_quality,
          provenance: score.provenance,
        }
      : { error: scoreRes.ok ? "UNAVAILABLE" : scoreRes.error },
    trend_plan: trendPlan,
    bars_count_3mo: bars.length,
    latest_bar: recentBars.length ? recentBars[recentBars.length - 1] : null,
  };

  const contextBlock = JSON.stringify(
    {
      symbol,
      market,
      facts,
      recent_closes: recentBars.map((b) => ({ date: b.date, close: b.close, volume: b.volume })),
    },
    null,
    2,
  );

  // 2. Run Bull, Bear, and Risk Mastra agents in parallel (each using its per-role model).
  const bullAgent = createBullAnalystAgent();
  const bearAgent = createBearAnalystAgent();
  const riskAgent = createRiskAnalystAgent();
  const synthesizerAgent = createSynthesizerAgent();
  const judgeAgent = createDeskJudgeAgent();

  const [bullOut, bearOut, riskOut] = await Promise.all([
    bullAgent.generate(
      `请基于以下来自 QuantPilot 量化引擎的真实数据，对 ${symbol} (${market}) 输出看多角度研究要点（严禁编造未提供的数字）：\n\n${contextBlock}`,
      { maxSteps: 2 },
    ),
    bearAgent.generate(
      `请基于以下来自 QuantPilot 量化引擎的真实数据，对 ${symbol} (${market}) 输出看空与反方质疑要点（指出启发式评分限制或缺失数据，严禁编造事实）：\n\n${contextBlock}`,
      { maxSteps: 2 },
    ),
    riskAgent.generate(
      `请基于以下来自 QuantPilot 量化引擎的真实数据，对 ${symbol} (${market}) 输出风控评估与明确的失效条件：\n\n${contextBlock}`,
      { maxSteps: 2 },
    ),
  ]);

  const bullThesis = bullOut.text?.trim() || "看多分析师未返回文本结论。";
  const bearThesis = bearOut.text?.trim() || "看空分析师未返回文本结论。";
  const riskVerdict = riskOut.text?.trim() || "风控官未返回文本结论。";
  const bearSubstantive = hasSubstantiveBearCase(bearThesis);

  // 3. Run Synthesizer and Structured Desk Judge in parallel.
  const committeePrompt = [
    `标的: ${symbol} (${market})`,
    `客观事实与缠论结构计划快照:\n${contextBlock}`,
    `看多分析师观点:\n${bullThesis}`,
    `看空分析师观点:\n${bearThesis}`,
    `风控官观点:\n${riskVerdict}`,
  ].join("\n\n");

  const [synthOut, judgeOut] = await Promise.all([
    synthesizerAgent.generate(
      `${committeePrompt}\n\n请生成结构化投研综合结论，严格区分客观事实与 AI 推演，并给出明确的失效条件。`,
      {
        maxSteps: 1,
        structuredOutput: {
          schema: SynthesisSchema,
          jsonPromptInjection: "auto",
        },
      },
    ),
    judgeAgent.generate(
      `${committeePrompt}\n\n请作为交易台首席裁判输出结构化裁决（thesis、不超过 5 句的 edge、other_side 对手方审视、invalidation 证伪条件、unpaid_risks 与 p_win）。严禁提议放宽任何风控限额。`,
      {
        maxSteps: 1,
        structuredOutput: {
          schema: JudgeVerdictSchema,
          jsonPromptInjection: "auto",
        },
      },
    ),
  ]);

  const parsed = synthOut.object ?? {
    stance: "NEUTRAL" as const,
    confidence: 0.4,
    key_interpretations: [synthOut.text?.trim() || "AI 综合分析已生成，请核对上方三方观点。"],
    risk_warnings: ["请以右侧客观事实中的行情质量与评分局限为准。"],
    invalidation_conditions: ["若核心报价或趋势结构跌破止损/风控阈值，则当前研究结论失效。"],
    synthesis_markdown: synthOut.text?.trim() || "### AI 综合观点\n\n请结合三方独立视角与客观事实复核。",
  };

  const fallbackPrice =
    quote && typeof quote.price === "number" && quote.price > 0 ? quote.price : null;
  const rawJudge = judgeOut.object ?? {
    decision: "flat" as const,
    verdict: "NO_GO" as const,
    entry: fallbackPrice,
    stop: trendPlan && typeof trendPlan.stop_loss === "number" ? trendPlan.stop_loss : null,
    target_1: trendPlan && typeof trendPlan.target_1 === "number" ? trendPlan.target_1 : null,
    target_2: trendPlan && typeof trendPlan.target_2 === "number" ? trendPlan.target_2 : null,
    p_win: Math.max(0.05, Math.min(0.85, parsed.confidence || 0.45)),
    thesis: parsed.key_interpretations[0] || "缺少结构化裁判输出，默认保守观望。",
    edge: "当前未形成足够确定性的风险收益比优势。",
    other_side: "短期趋势追随者或流动性做市商。",
    invalidation: parsed.invalidation_conditions[0] || "跌破关键支撑位即失效。",
    unpaid_risks: parsed.risk_warnings.slice(0, 3),
  };
  // Re-parse through JudgeVerdictSchema so any unexpected LLM keys are strictly stripped.
  const deskJudge = JudgeVerdictSchema.parse(rawJudge);

  // 4. Run post-LLM stricter-only Python `trade_laws` check when Judge proposes a trade.
  const committeeDir =
    parsed.stance === "BULLISH_BIAS"
      ? "long"
      : parsed.stance === "BEARISH_BIAS"
        ? "short"
        : "neutral";

  let lawsEvaluation: Record<string, unknown> | null = null;
  let finalDeskVerdict: "GO" | "GO_SMALLER" | "NO_GO" = bearSubstantive
    ? deskJudge.verdict
    : stricterVerdict(deskJudge.verdict, "GO_SMALLER");

  if (deskJudge.decision !== "flat") {
    const lawsRes = await postQuantEngineJson<Record<string, unknown>>(
      "/api/trading/laws/evaluate",
      {
        symbol,
        side: deskJudge.decision === "short" ? "SELL" : "BUY",
        entry_price: deskJudge.entry,
        stop_loss_price: deskJudge.stop,
        target_1_price: deskJudge.target_1,
        target_2_price: deskJudge.target_2,
        p_win: deskJudge.p_win,
        thesis: deskJudge.thesis,
        edge: deskJudge.edge,
        other_side: deskJudge.other_side,
        invalidation: deskJudge.invalidation,
        unpaid_risks: deskJudge.unpaid_risks,
        committee_direction: committeeDir,
        bear_thesis: bearThesis,
        has_bear_case: bearSubstantive,
        judge_verdict: deskJudge,
      },
    );
    if (lawsRes.ok) {
      lawsEvaluation = lawsRes.data;
      const pyVerdict = String(lawsRes.data.verdict || "NO_GO") as "GO" | "GO_SMALLER" | "NO_GO";
      if (pyVerdict === "GO" || pyVerdict === "GO_SMALLER" || pyVerdict === "NO_GO") {
        finalDeskVerdict = stricterVerdict(finalDeskVerdict, pyVerdict);
      }
    } else {
      finalDeskVerdict = "NO_GO";
    }
  } else {
    finalDeskVerdict = "NO_GO";
  }

  // 5. Build per-stage token & cost audit table.
  const rawStages: Array<{ stage: DeskRole; usage: unknown }> = [
    { stage: "bull", usage: (bullOut as unknown as Record<string, unknown>).usage },
    { stage: "bear", usage: (bearOut as unknown as Record<string, unknown>).usage },
    { stage: "risk", usage: (riskOut as unknown as Record<string, unknown>).usage },
    { stage: "synthesizer", usage: (synthOut as unknown as Record<string, unknown>).usage },
    { stage: "judge", usage: (judgeOut as unknown as Record<string, unknown>).usage },
  ];

  const stageRows: StageTokenCostRow[] = rawStages.map(({ stage, usage }) => {
    const model = roleModels[stage];
    const tok = extractUsageTokens(usage);
    const est = estimateStageCostUsd(model, tok.input, tok.output);
    return {
      stage,
      model,
      input_tokens: tok.input,
      output_tokens: tok.output,
      estimated_usd: est.estimated_usd,
      pricing_known: est.pricing_known,
    };
  });

  const totalIn = stageRows.reduce((s, r) => s + r.input_tokens, 0);
  const totalOut = stageRows.reduce((s, r) => s + r.output_tokens, 0);
  const knownCosts = stageRows.filter((r) => r.estimated_usd !== null);
  const totalUsd =
    knownCosts.length > 0
      ? Number(knownCosts.reduce((s, r) => s + (r.estimated_usd ?? 0), 0).toFixed(6))
      : null;

  const costBreakdown = {
    stages: stageRows,
    total_input_tokens: totalIn,
    total_output_tokens: totalOut,
    total_estimated_usd: totalUsd,
  };

  const dataLimitations: string[] = [];
  if (!facts.quote_available) dataLimitations.push("实时/有效报价不可用");
  if (!facts.score_available) dataLimitations.push("3D 量化评分不可用");
  if (bars.length < 20) dataLimitations.push("近 3 月历史日线不足 20 根");
  if (!bearSubstantive) dataLimitations.push("看空反方论据偏短，已触发防橡皮图章缩仓保护");

  const uniqueModels = Array.from(new Set(Object.values(roleModels)));
  const modelSummary = uniqueModels.join(" / ");

  return {
    symbol,
    market,
    stance: parsed.stance,
    confidence: parsed.confidence,
    facts,
    interpretations: {
      stance: parsed.stance,
      confidence: parsed.confidence,
      key_interpretations: parsed.key_interpretations,
      bull_thesis: bullThesis,
      bear_thesis: bearThesis,
      bear_case_substantive: bearSubstantive,
      desk_judge: deskJudge,
      final_desk_verdict: finalDeskVerdict,
      role_models: roleModels,
      cost_breakdown: costBreakdown,
      disclaimer: "以下内容为 Mastra 多视角 AI 模型基于引擎输入生成的推演观点，不构成投资建议，亦非客观财报事实。",
    },
    risks: {
      risk_warnings: parsed.risk_warnings,
      invalidation_conditions: parsed.invalidation_conditions,
      risk_verdict: riskVerdict,
      data_limitations: dataLimitations,
      laws_evaluation: lawsEvaluation,
    },
    bull_thesis: bullThesis,
    bear_thesis: bearThesis,
    risk_verdict: riskVerdict,
    desk_judge: deskJudge,
    final_desk_verdict: finalDeskVerdict,
    laws_evaluation: lawsEvaluation,
    role_models: roleModels,
    cost_breakdown: costBreakdown,
    synthesis_markdown: parsed.synthesis_markdown,
    model_name: modelSummary,
  };
}
