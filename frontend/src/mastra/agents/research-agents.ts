import { createOpenAI } from "@ai-sdk/openai";
import { Agent } from "@mastra/core/agent";
import { quantTools } from "@/mastra/tools/quant-tools";

export function isLlmConfigured(): boolean {
  const key = process.env.LLM_API_KEY?.trim();
  return Boolean(key && !key.includes("your_") && !key.includes("<"));
}

export function getLlmConfig() {
  const apiKey = process.env.LLM_API_KEY?.trim() || "";
  const baseURL = process.env.LLM_BASE_URL?.trim() || "https://api.openai.com/v1";
  const modelId = process.env.LLM_MODEL?.trim() || "gpt-4o-mini";
  return { apiKey, baseURL, modelId };
}

export function createResearchModel() {
  const { apiKey, baseURL, modelId } = getLlmConfig();
  const provider = createOpenAI({
    baseURL,
    apiKey,
  });
  return provider.chat(modelId);
}

export function createBullAnalystAgent() {
  const model = createResearchModel();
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
  const model = createResearchModel();
  return new Agent({
    id: "bear-analyst",
    name: "Bear Analyst",
    instructions: [
      "你是 QuantPilot AI 的看空与反方质疑分析师（Bear Analyst）。",
      "只基于真实市场数据、评分局限性（heuristic_components / unavailable_inputs）和趋势波动特征提出反方逻辑。",
      "禁止捏造利空新闻或虚构财务指标。清楚区分「已知事实缺陷」与「AI 推断风险」。",
      "输出简洁的中文反方要点：估值/趋势压力、逻辑脆弱点与证伪证据。",
    ].join("\n"),
    model,
    tools: quantTools,
  });
}

export function createRiskAnalystAgent() {
  const model = createResearchModel();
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
  const model = createResearchModel();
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
