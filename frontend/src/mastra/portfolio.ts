import { Agent } from "@mastra/core/agent";
import { z } from "zod";
import {
  createResearchModel,
  estimateStageCostUsd,
  getLlmConfig,
  isLlmConfigured,
} from "@/mastra/agents/research-agents";
import { fetchQuantEngineJson, postQuantEngineJson } from "@/mastra/tools/quant-tools";

export const PortfolioAdvisorSchema = z.object({
  risk_posture: z.enum(["BALANCED", "ELEVATED_CROWDING", "DEFENSIVE_TRIM_NEEDED"]),
  executive_summary: z.string().min(1),
  crowding_diagnosis: z.array(z.string()).min(1).max(5),
  rebalance_priorities: z.array(z.string()).min(1).max(5),
  hedge_tradeoffs: z.array(z.string()).min(1).max(4),
  invalidation_conditions: z.array(z.string()).min(1).max(4),
});

export type PortfolioAdvisorVerdict = z.infer<typeof PortfolioAdvisorSchema>;

export type MastraPortfolioAdvisorResult = {
  generated_at: string;
  model_name: string;
  source_mode: string;
  symbols: string[];
  verdict: PortfolioAdvisorVerdict;
  token_usage: {
    input_tokens: number;
    output_tokens: number;
    estimated_usd: number | null;
    pricing_known: boolean;
  };
  disclaimer: string;
};

function extractTokens(rawUsage: unknown): { input: number; output: number } {
  if (!rawUsage || typeof rawUsage !== "object") return { input: 0, output: 0 };
  const u = rawUsage as Record<string, unknown>;
  return {
    input: Math.max(0, Number(u.inputTokens ?? u.promptTokens ?? 0) || 0),
    output: Math.max(0, Number(u.outputTokens ?? u.completionTokens ?? 0) || 0),
  };
}

export async function runPortfolioAdvisorWorkflow(params: {
  base_currency?: string;
  items?: Array<{ symbol: string; weight_pct: number }>;
}): Promise<MastraPortfolioAdvisorResult> {
  if (!isLlmConfigured()) {
    throw new Error("LLM_UNCONFIGURED: LLM_API_KEY is required to run Mastra portfolio advisor.");
  }

  const baseCcy = (params.base_currency || "CNY").toUpperCase();
  const diagRes =
    params.items && params.items.length >= 2
      ? await postQuantEngineJson<Record<string, unknown>>("/api/trading/portfolio/diagnostics", {
          base_currency: baseCcy,
          items: params.items,
        })
      : await fetchQuantEngineJson<Record<string, unknown>>(
          `/api/trading/portfolio/diagnostics?base_currency=${encodeURIComponent(baseCcy)}`,
        );

  if (!diagRes.ok || !diagRes.data.available) {
    throw new Error("当前组合相关性与情景冲击数据暂不可用，无法运行跨标的 AI 顾问。");
  }

  const d = diagRes.data;
  const compactContext = JSON.stringify(
    {
      source_mode: d.source_mode,
      display_currency: d.display_currency,
      summary: d.summary,
      crowding_pairs: d.crowding_pairs,
      positions: d.positions,
      stress_scenarios: d.stress_scenarios,
      hedge_candidates: d.hedge_candidates,
    },
    null,
    2,
  );

  const cfg = getLlmConfig("risk");
  const advisorAgent = new Agent({
    id: "portfolio-risk-advisor",
    name: "Portfolio Risk & Hedge Advisor",
    instructions: [
      "你是 QuantPilot AI 的跨标的组合首席风控顾问（Portfolio Risk & Hedge Copilot）。",
      "严格基于给定的 Ledoit-Wolf 收缩相关性矩阵、有效独立押注数 N_eff、多币种极端情景冲击与 skfolio HRP/Min-CVaR 目标配权输出结构化中文诊断。",
      "严禁编造任何未出现在 JSON 输入中的相关性数字、情景亏损或财报数据。",
      "若 hedge_candidates 中某只反向 ETF 存在 mirror_mutex_warning（镜像互斥拦截提示），必须在 hedge_tradeoffs 中明确指出优先减仓拥挤多头或停泊 BIL/GLD，严禁建议违规对锁。",
    ].join("\n"),
    model: createResearchModel("risk"),
  });

  const out = await advisorAgent.generate(
    `以下是 QuantPilot 量化引擎实测的跨标的组合相关性、情景压测与 skfolio 目标配权数据：\n\n${compactContext}\n\n请输出结构化组合拥挤度诊断、调仓优先级、对冲工具取舍与证伪条件。`,
    {
      maxSteps: 1,
      structuredOutput: {
        schema: PortfolioAdvisorSchema,
        jsonPromptInjection: "auto",
      },
    },
  );

  const fallbackVerdict: PortfolioAdvisorVerdict = {
    risk_posture: "BALANCED",
    executive_summary: out.text?.trim() || "已完成跨标的组合相关性与情景冲击复核，请对照上方确定性矩阵调整仓位。",
    crowding_diagnosis: ["请优先关注相关系数 ρ ≥ 0.72 的高联动持仓对。"],
    rebalance_priorities: ["参考 skfolio HRP / Min-CVaR 目标权重适度平滑单一高波动敞口。"],
    hedge_tradeoffs: ["短债停泊（BIL）零久期回撤低，黄金（GLD）提供跨资产低相关缓冲。"],
    invalidation_conditions: ["若市场波动率体制切换或持仓结构变更，请重新运行组合诊断。"],
  };

  const verdict = PortfolioAdvisorSchema.parse(out.object ?? fallbackVerdict);
  const rawUsage = (out as unknown as Record<string, unknown>).usage;
  const tok = extractTokens(rawUsage);
  const cost = estimateStageCostUsd(cfg.modelId, tok.input, tok.output);

  return {
    generated_at: new Date().toISOString(),
    model_name: cfg.modelId,
    source_mode: String(d.source_mode || "HOLDINGS"),
    symbols: Array.isArray(d.symbols) ? (d.symbols as string[]) : [],
    verdict,
    token_usage: {
      input_tokens: tok.input,
      output_tokens: tok.output,
      estimated_usd: cost.estimated_usd,
      pricing_known: cost.pricing_known,
    },
    disclaimer:
      "以上诊断由 Mastra 组合风控智能体基于确定性相关性与压测结果生成，仅供仓位管理参考，不构成自动交易指令。",
  };
}
