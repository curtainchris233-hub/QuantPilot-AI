import { createOpenAI } from "@ai-sdk/openai";
import { Agent } from "@mastra/core/agent";
import { quantTools } from "@/mastra/tools/quant-tools";

export type DeskRole = "bull" | "bear" | "risk" | "synthesizer" | "judge";

const ROLE_MODEL_ENV_KEYS: Record<DeskRole, string> = {
  bull: "LLM_MODEL_BULL",
  bear: "LLM_MODEL_BEAR",
  risk: "LLM_MODEL_RISK",
  synthesizer: "LLM_MODEL_SYNTHESIZER",
  judge: "LLM_MODEL_JUDGE",
};

// Published per-1M-token USD reference list rates (used for transparent per-stage cost estimation).
const KNOWN_MODEL_PRICING_PER_1M: Record<string, { inUsd: number; outUsd: number }> = {
  "gpt-4o-mini": { inUsd: 0.15, outUsd: 0.6 },
  "gpt-4o": { inUsd: 2.5, outUsd: 10.0 },
  "gpt-4.1-mini": { inUsd: 0.4, outUsd: 1.6 },
  "gpt-4.1": { inUsd: 2.0, outUsd: 8.0 },
  "deepseek-chat": { inUsd: 0.27, outUsd: 1.1 },
  "deepseek-reasoner": { inUsd: 0.55, outUsd: 2.19 },
  "gemini-2.5-flash": { inUsd: 0.3, outUsd: 2.5 },
  "gemini-2.5-pro": { inUsd: 1.25, outUsd: 10.0 },
  "gemini-4-hydrogen": { inUsd: 1.5, outUsd: 7.5 },
  "gemini-4-argon": { inUsd: 2.0, outUsd: 10.0 },
  "gemini-4-neon": { inUsd: 3.0, outUsd: 15.0 },
  "gemini-4-carbon": { inUsd: 2.0, outUsd: 10.0 },
};

export function isLlmConfigured(): boolean {
  const key = process.env.LLM_API_KEY?.trim();
  return Boolean(key && !key.includes("your_") && !key.includes("<"));
}

export function getLlmConfig(role?: DeskRole) {
  const apiKey = process.env.LLM_API_KEY?.trim() || "";
  // Compatible with OpenAI, DeepSeek, OpenRouter, and Gemini OpenAI endpoint
  // (https://generativelanguage.googleapis.com/v1beta/openai/)
  const baseURL = process.env.LLM_BASE_URL?.trim() || "https://api.openai.com/v1";
  const defaultModel = process.env.LLM_MODEL?.trim() || "gpt-4o-mini";
  const roleEnvKey = role ? ROLE_MODEL_ENV_KEYS[role] : undefined;
  const roleModel = roleEnvKey ? process.env[roleEnvKey]?.trim() : undefined;
  const modelId = roleModel || defaultModel;
  return { apiKey, baseURL, modelId };
}

export function getRoleModelMap(): Record<DeskRole, string> {
  return {
    bull: getLlmConfig("bull").modelId,
    bear: getLlmConfig("bear").modelId,
    risk: getLlmConfig("risk").modelId,
    synthesizer: getLlmConfig("synthesizer").modelId,
    judge: getLlmConfig("judge").modelId,
  };
}

export function estimateStageCostUsd(
  modelId: string,
  inputTokens: number,
  outputTokens: number,
): { estimated_usd: number | null; pricing_known: boolean } {
  const norm = modelId.trim().toLowerCase();
  const rate = KNOWN_MODEL_PRICING_PER_1M[norm];
  if (!rate) {
    return { estimated_usd: null, pricing_known: false };
  }
  const usd = (inputTokens / 1_000_000) * rate.inUsd + (outputTokens / 1_000_000) * rate.outUsd;
  return { estimated_usd: Number(usd.toFixed(6)), pricing_known: true };
}

export function createResearchModel(role?: DeskRole) {
  const { apiKey, baseURL, modelId } = getLlmConfig(role);
  const provider = createOpenAI({
    baseURL,
    apiKey,
  });
  return provider.chat(modelId);
}

export function createBullAnalystAgent() {
  const model = createResearchModel("bull");
  return new Agent({
    id: "bull-analyst",
    name: "Bull Analyst",
    instructions: [
      "你是 QuantPilot AI 的看多视角分析师（Bull Analyst）。",
      "严格遵守金融数据诚实性准则：只允许引用工具或上下文中给出的真实报价、估值、3D评分与历史K线。",
      "严禁编造财报数字、目标价或未提供的事件。如果某项基本面数据缺失，必须明确写出「该项数据未接入」。",
      "输出简洁的中文分析要点：核心看多论据、催化因素与需验证的前提。",
    ].join("\n"),
    model,
    tools: quantTools,
  });
}

export function createBearAnalystAgent() {
  const model = createResearchModel("bear");
  return new Agent({
    id: "bear-analyst",
    name: "Bear Analyst",
    instructions: [
      "你是 QuantPilot AI 的看空与反方质疑分析师（Bear Analyst）。",
      "只基于真实市场数据、评分局限性（heuristic_components / unavailable_inputs）和趋势波动特征提出实质性反方逻辑（至少 2 条具体脆弱点，严禁走过场橡皮图章）。",
      "禁止捏造利空新闻或虚构财务指标。清楚区分「已知事实缺陷」与「AI 推断风险」。",
      "输出简洁的中文反方要点：估值/趋势压力、逻辑脆弱点与证伪证据。",
    ].join("\n"),
    model,
    tools: quantTools,
  });
}

export function createRiskAnalystAgent() {
  const model = createResearchModel("risk");
  return new Agent({
    id: "risk-analyst",
    name: "Risk Manager",
    instructions: [
      "你是 QuantPilot AI 的风控官（Risk Manager）。",
      "重点评估波动率风险、回撤风险、数据质量（REALTIME/DELAYED/STALE/UNAVAILABLE）、启发式评分假设以及流动性/市场时段约束（美股 vs A股 T+1/涨跌幅限制）。",
      "给出明确的失效条件（Invalidation Conditions）和仓位纪律提示，绝不提供确定性收益承诺或自动买入指令。",
    ].join("\n"),
    model,
    tools: quantTools,
  });
}

export function createSynthesizerAgent() {
  const model = createResearchModel("synthesizer");
  return new Agent({
    id: "research-synthesizer",
    name: "Research Synthesizer",
    instructions: [
      "你是 QuantPilot AI 的首席投研综合师（Research Synthesizer）。",
      "你需要综合 Bull、Bear、Risk 三方视角，并严格按照要求将结论拆分为三类互不混杂的模块：",
      "1) 客观事实摘要（仅复述实测报价、评分与数据源状态）；",
      "2) AI 多视角推演（明确标注为 AI 推断，非客观事实、非投资建议）；",
      "3) 风险与失效条件（明确列明何种价格/基本面/数据变化会使当前观点失效）。",
    ].join("\n"),
    model,
  });
}

export function createDeskJudgeAgent() {
  const model = createResearchModel("judge");
  return new Agent({
    id: "desk-judge",
    name: "Desk Final Judge",
    instructions: [
      "你是 QuantPilot AI 交易台首席裁判官（Desk Judge）。",
      "你审阅客观行情指标、Bull 看多论点、Bear 反方质疑与 Risk 风控官意见，输出结构化交易台裁决：",
      "- decision: 'long' | 'short' | 'flat'；verdict: 'GO' | 'GO_SMALLER' | 'NO_GO'。",
      "- 必须诚实填写 thesis（核心逻辑）、edge（不超过 5 句话讲清可验证优势）、other_side（对手方是谁、为何与你做反向交易）、invalidation（明确的价格或基本面失效条件）、unpaid_risks（财报/宏观/流动性等未补偿裸露风险列表）以及 p_win（0.05~0.90 之间的审慎胜率估计）。",
      "- 严禁提议调高任何仓位/单笔亏损风控上限，严禁提议关闭 Kill-Switch 急停开关；你的输出随后将接受服务端确定性交易法则（trade_laws）的更严复核。",
    ].join("\n"),
    model,
  });
}
