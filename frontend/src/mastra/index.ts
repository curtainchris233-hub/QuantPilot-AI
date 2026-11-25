import { Mastra } from "@mastra/core/mastra";
import { z } from "zod";
import {
  createBearAnalystAgent,
  createBullAnalystAgent,
  createRiskAnalystAgent,
  createSynthesizerAgent,
  getLlmConfig,
  isLlmConfigured,
} from "@/mastra/agents/research-agents";
import { fetchQuantEngineJson } from "@/mastra/tools/quant-tools";

export { isLlmConfigured, getLlmConfig };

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
    disclaimer: string;
  };
  risks: {
    risk_warnings: string[];
    invalidation_conditions: string[];
    risk_verdict: string;
    data_limitations: string[];
  };
  bull_thesis: string;
  bear_thesis: string;
  risk_verdict: string;
  synthesis_markdown: string;
  model_name: string;
};

export async function runMultiAgentResearch(rawSymbol: string): Promise<MultiAgentResearchResult> {
  const symbol = rawSymbol.trim().toUpperCase();
  const market = detectMarketFromSymbol(symbol);
  const { modelId } = getLlmConfig();

  // 1. Always gather deterministic facts from the Python Quant Engine first.
  const [quoteRes, scoreRes, barsRes] = await Promise.all([
    fetchQuantEngineJson<Record<string, unknown>>(`/api/market/quote/${encodeURIComponent(symbol)}`),
    fetchQuantEngineJson<Record<string, unknown>>(
      `/api/scoring/evaluate/${encodeURIComponent(symbol)}`,
    ),
    fetchQuantEngineJson<Array<Record<string, unknown>>>(
      `/api/market/bars/${encodeURIComponent(symbol)}?period=3mo`,
    ),
  ]);

  const quote = quoteRes.ok ? quoteRes.data : null;
  const score = scoreRes.ok ? scoreRes.data : null;
  const bars = barsRes.ok && Array.isArray(barsRes.data) ? barsRes.data : [];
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

  // 2. Run Bull, Bear, and Risk Mastra agents in parallel.
  const bullAgent = createBullAnalystAgent();
  const bearAgent = createBearAnalystAgent();
  const riskAgent = createRiskAnalystAgent();
  const synthesizerAgent = createSynthesizerAgent();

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

  // 3. Synthesize strictly separated structured thesis.
  const synthPrompt = [
    `标的: ${symbol} (${market})`,
    `客观事实快照:\n${contextBlock}`,
    `看多分析师观点:\n${bullThesis}`,
    `看空分析师观点:\n${bearThesis}`,
    `风控官观点:\n${riskVerdict}`,
    "请生成结构化投研综合结论，严格区分客观事实与 AI 推演，并给出明确的失效条件。",
  ].join("\n\n");

  const synthOut = await synthesizerAgent.generate(synthPrompt, {
    maxSteps: 1,
    structuredOutput: {
      schema: SynthesisSchema,
      jsonPromptInjection: "auto",
    },
  });

  const parsed = synthOut.object ?? {
    stance: "NEUTRAL" as const,
    confidence: 0.4,
    key_interpretations: [synthOut.text?.trim() || "AI 综合分析已生成，请核对上方三方观点。"],
    risk_warnings: ["请以右侧客观事实中的行情质量与评分局限为准。"],
    invalidation_conditions: ["若核心报价或趋势结构跌破止损/风控阈值，则当前研究结论失效。"],
    synthesis_markdown: synthOut.text?.trim() || "### AI 综合观点\n\n请结合三方独立视角与客观事实复核。",
  };

  const dataLimitations: string[] = [];
  if (!facts.quote_available) dataLimitations.push("实时/有效报价不可用");
  if (!facts.score_available) dataLimitations.push("3D 量化评分不可用");
  if (bars.length < 20) dataLimitations.push("近 3 月历史日线不足 20 根");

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
      disclaimer: "以下内容为 Mastra 多视角 AI 模型基于引擎输入生成的推演观点，不构成投资建议，亦非客观财报事实。",
    },
    risks: {
      risk_warnings: parsed.risk_warnings,
      invalidation_conditions: parsed.invalidation_conditions,
      risk_verdict: riskVerdict,
      data_limitations: dataLimitations,
    },
    bull_thesis: bullThesis,
    bear_thesis: bearThesis,
    risk_verdict: riskVerdict,
    synthesis_markdown: parsed.synthesis_markdown,
    model_name: modelId,
  };
}
