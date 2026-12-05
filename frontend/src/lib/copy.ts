/**
 * QuantPilot AI — Single Source of Truth for Plain-Chinese User-Facing Copy.
 *
 * Ensures every button, status pill, empty state, error recovery cue, and financial term
 * passes the "ordinary investor understands within 3 seconds" check without leaking
 * internal version tags, backend enum codes, or academic jargon.
 */

import { resolveDeliveryTruth } from "@/lib/deliveryTruth";

export const COPY_COMMON = {
  loading: "正在读取最新数据…",
  refreshing: "正在刷新…",
  retry: "重新加载",
  emptyWatchlistTitle: "还没有关注的标的",
  emptyWatchlistDesc: "在顶部搜索任意美股、港股、A 股或加密现货代码，或前往选股雷达一键加入自选。",
  emptySignalsTitle: "当前暂无新的交易机会提醒",
  emptySignalsDesc: "系统会在行情收盘或盘中异动触发规则时自动生成提醒，也可以先去策略中心验证新思路。",
  emptyOrdersTitle: "当前没有成交或委托记录",
  emptyOrdersDesc: "默认处于虚拟影子盘自动模拟模式；当策略产生信号并满足风控规则后会自动记录。",
  networkErrorTitle: "暂时无法获取最新数据",
  networkErrorDesc: "请检查网络连接或后端服务状态，点击下方按钮即可重新加载。",
  researchOnlyBadge: "仅供研究参考 · 不构成投资建议",
  shadowSafeBadge: "虚拟资金自动模拟 · 零真金风险",
  liveLockedBadge: "实盘通道已锁定",
} as const;

export const COPY_PERMISSIONS = {
  publicReadOnlyTitle: "当前为公开浏览模式",
  publicReadOnlyDesc:
    "所有看盘、多维量化体检、历史回测、AI 研报与站内早晚报均可免登录直接使用；邮件外发配置、共享模拟盘管理、模型更新与实盘风控变更需要管理员登录。",
  localResearchTitle: "当前为本地研究工作站模式",
  localResearchDesc:
    "本地自选、策略实验与模拟交易（影子盘）均可自由操作；真实券商下单与云端定时任务仍受独立安全锁保护。",
  adminLoginCta: "管理员登录",
} as const;

/** Plain-Chinese labels for backend ML quality gate codes (never show raw WEAK_EDGE / FAILED_VALIDATION). */
export function labelModelGateZh(code?: string | null): {
  label: string;
  desc: string;
  tone: "positive" | "caution" | "negative";
} {
  const upper = String(code || "").toUpperCase();
  if (upper === "PASS" || upper === "PASSED" || upper === "VALIDATED" || upper === "READY") {
    return {
      label: "校验通过 · 可供参考",
      desc: "历史验证区分度与概率校准误差均达到观察标准。",
      tone: "positive",
    };
  }
  if (upper === "FAILED_VALIDATION" || upper === "FAIL" || upper === "REJECTED") {
    return {
      label: "未通过验证 · 仅作历史研究",
      desc: "历史区分度不足或校准偏差偏大，系统已自动拦截，不会推送为正式买卖计划。",
      tone: "negative",
    };
  }
  return {
    label: "历史优势偏弱 · 仅作研究参考",
    desc: "当前历史样本外区分度偏弱，系统已自动隔离，不会生成正式买入提醒或进入自动执行。",
    tone: "caution",
  };
}

/** Plain-Chinese label for ablation decision codes (never show PROMOTE_28F / KEEP_24F). */
export function labelAblationDecisionZh(code?: string | null): {
  label: string;
  tone: "positive" | "caution" | "neutral";
} {
  const upper = String(code || "").toUpperCase();
  if (upper.includes("PROMOTE") || upper.includes("ADOPT")) {
    return { label: "建议启用资金流增强版", tone: "positive" };
  }
  if (upper.includes("KEEP") || upper.includes("BASE")) {
    return { label: "保持精简基础版更稳健", tone: "caution" };
  }
  return { label: "待进一步样本验证", tone: "neutral" };
}

/** Plain-Chinese labels for portfolio allocation engine methods. */
export function labelAllocationMethodZh(method?: string | null): string {
  const key = String(method || "").toLowerCase();
  if (key.includes("hrp")) return "风险分散配权（按相关性分层）";
  if (key.includes("cvar")) return "防大跌控回撤配权（极端损失最小化）";
  if (key.includes("min_var") || key.includes("minvar")) return "低波动稳健配权";
  if (key.includes("equal")) return "等权重平均分配";
  return "均衡风险配权";
}

/** Plain-Chinese execution timing label (replaces bare NEXT_OPEN). */
export function labelExecutionFillZh(mode?: string | null): string {
  const key = String(mode || "").toUpperCase();
  if (key === "NEXT_OPEN") return "次日开盘价成交（防未来函数）";
  if (key === "SAME_CLOSE") return "当日收盘价参考";
  return "次日开盘价成交";
}

/** Plain-Chinese execution status label (never pass raw VIRTUAL_REJECTED / VIRTUAL_FILLED / VIRTUAL_PENDING). */
export function labelExecutionStatusZh(status?: string | null): {
  label: string;
  tone: "positive" | "caution" | "negative" | "accent" | "neutral";
} {
  const upper = String(status || "").trim().toUpperCase();
  if (upper === "VIRTUAL_FILLED" || upper === "FILLED") {
    return { label: "模拟已成交", tone: "positive" };
  }
  if (upper === "VIRTUAL_PENDING" || upper === "PENDING" || upper === "SUBMITTED") {
    return { label: "待开盘模拟成交", tone: "accent" };
  }
  if (upper === "VIRTUAL_REJECTED" || upper === "REJECTED" || upper === "RISK_BLOCKED") {
    return { label: "风控拦截，未模拟下单", tone: "caution" };
  }
  if (upper === "VIRTUAL_EXPIRED" || upper === "CANCELLED_EXPIRED") {
    return { label: "信号已过期，未模拟成交", tone: "neutral" };
  }
  if (upper === "CANCELLED" || upper === "EXPIRED") {
    return { label: "已撤销", tone: "neutral" };
  }
  if (upper === "FAILED" || upper === "ERROR") {
    return { label: "执行失败", tone: "negative" };
  }
  return { label: "状态更新中", tone: "neutral" };
}

/** Plain-Chinese theme label (replaces raw theme:* keys). */
export function labelThemeZh(raw?: string | null): string {
  const key = String(raw || "").trim().toLowerCase();
  const map: Record<string, string> = {
    "theme:semiconductor": "半导体主线",
    "theme:ai_infra": "AI 算力主线",
    "theme:big_tech": "美股科技龙头主线",
    "theme:china_tech": "中概科技主线",
    "theme:hk_tech": "港股科技主线",
    "theme:clean_energy": "新能源与电力主线",
    "theme:healthcare": "医药健康主线",
    "theme:consumer": "核心消费主线",
    "theme:finance": "金融蓝筹主线",
    "theme:crypto_major": "主流加密主线",
    "theme:dividend": "高股息防御主线",
    semiconductor: "半导体主线",
    ai_infra: "AI 算力主线",
    big_tech: "美股科技龙头主线",
    china_tech: "中概科技主线",
  };
  if (map[key]) return map[key];
  if (key.startsWith("theme:")) return "精选主题池";
  return raw ? String(raw) : "精选主题池";
}

/** Plain-Chinese market pool label (replaces raw pool:US / pool:CN / pool:HK / pool:CRYPTO / theme:*). */
export function labelUniversePoolZh(raw?: string | null): string {
  const s = String(raw || "").trim();
  const key = s.toLowerCase();
  const poolMap: Record<string, string> = {
    "pool:us": "美股核心池",
    "pool:us_broad": "美股跨行业均衡池",
    "pool:us_candidate": "美股标普500/纳指100候选池",
    "pool:us_etf": "美股股债金 ETF 池",
    "pool:cn": "A 股核心池",
    "pool:hk": "港股核心池",
    "pool:crypto": "主流加密现货池",
    "pool:all": "跨市场核心池",
    "pool:global": "跨市场核心池",
    "pool:watchlist": "当前观察池",
    us: "美股核心池",
    us_broad: "美股跨行业均衡池",
    us_etf: "美股股债金 ETF 池",
    cn: "A 股核心池",
    hk: "港股核心池",
    crypto: "主流加密现货池",
  };
  if (poolMap[key]) return poolMap[key];
  if (key.startsWith("theme:")) return labelThemeZh(s);
  if (key.startsWith("pool:")) return "核心股票池";
  return s || "核心股票池";
}

/** Plain-Chinese financial & risk metric names (replaces raw snake_case keys like revenue_growth_yoy). */
export function labelMetricKeyZh(raw?: string | null): string {
  const key = String(raw || "").trim().toLowerCase();
  const dict: Record<string, string> = {
    revenue_growth_yoy: "营收同比增长",
    revenue_growth: "营收同比增速",
    net_income_growth_yoy: "净利润同比增长",
    earnings_growth_yoy: "盈利同比增长",
    eps_growth_yoy: "每股收益同比增长",
    fcf_to_revenue: "自由现金流占比",
    free_cash_flow_margin: "自由现金流利润率",
    fcf_yield: "自由现金流收益率",
    gross_margin: "毛利率",
    operating_margin: "营业利润率",
    net_margin: "净利率",
    roe: "净资产收益率",
    roa: "总资产收益率",
    roic: "投入资本回报率",
    pe_ttm: "市盈率（滚动）",
    forward_pe: "预期市盈率",
    pb: "市净率",
    ps: "市销率",
    peg: "市盈增长比",
    debt_to_equity: "资产负债比",
    current_ratio: "流动比率",
    dividend_yield: "股息率",
    market_cap: "总市值",
    max_adv_pct: "单日成交额占比上限",
    max_drawdown_pct: "最大回撤",
    sharpe: "夏普比率",
    sortino: "下行风险收益比",
    win_rate: "胜率",
    profit_factor: "盈亏比",
    volatility_20d: "近 20 日波动率",
    ret_20d: "近 20 日涨跌幅",
    ret_60d: "近 60 日涨跌幅",
    rsi_14: "14 日强弱指标",
    atr_14: "14 日平均波幅",
    measured_v2: "内置综合评分体系",
  };
  if (dict[key]) return dict[key];
  // Never leak raw snake_case metric identifiers directly to end users
  if (/^[a-z0-9_]+$/.test(key) && key.includes("_")) {
    return "财务与量化指标";
  }
  return raw ? String(raw) : "指标";
}

/** Plain-Chinese daily brief / alert email delivery stage taxonomy (MAIL-01). */
export function labelDeliveryStageZh(status?: string | null): {
  label: string;
  desc: string;
  tone: "positive" | "accent" | "caution" | "negative" | "neutral";
} {
  const truth = resolveDeliveryTruth({ statuses: [status] });
  if (truth.kind === "DELIVERED") {
    return { label: "已送达", desc: "收件方邮件服务器已返回明确签收回执。", tone: "positive" };
  }
  if (truth.kind === "PROVIDER_ACCEPTED") {
    return {
      label: "服务商已受理",
      desc: "已交由发信服务商受理，尚未收到最终送达回执；受理不等于送达。",
      tone: "accent",
    };
  }
  if (truth.kind === "PENDING") {
    return { label: "等待发送", desc: "内容已进入外发队列，尚未取得受理或送达结果。", tone: "accent" };
  }
  if (truth.kind === "FAILED") {
    return { label: "退信 / 发送失败", desc: truth.detail, tone: "negative" };
  }
  if (truth.kind === "DEDUPED") {
    return { label: "已去重", desc: truth.detail, tone: "neutral" };
  }
  if (truth.kind === "NOT_CONFIGURED") {
    return {
      label: "未配置外发（仅站内生成）",
      desc: "后端未返回可用的外发通道配置。",
      tone: "neutral",
    };
  }
  if (truth.kind === "GENERATED_ONLY") {
    return { label: "仅站内生成", desc: "内容已保存在站内，没有提交外部通道。", tone: "neutral" };
  }
  return {
    label: "投递状态未返回/未验证",
    desc: "后端没有返回明确投递状态，不能确认已发送或已送达。",
    tone: "caution",
  };
}

/** Plain-Chinese alert priority tier labels (replaces bare L1/L2/L3). */
export const ALERT_TIER_COPY = {
  L1: {
    label: "风控退出提醒",
    short: "优先风控",
    desc: "触发止损、止盈或急停熔断时第一时间提醒，优先保护本金。",
  },
  L2: {
    label: "交易计划提醒",
    short: "交易计划",
    desc: "策略通过历史与成本检验后触发的候选买卖机会，需人工复核。",
  },
  L3: {
    label: "盘中观察提醒",
    short: "观察线索",
    desc: "值得加入自选继续跟踪的价格异动或走势形态信号。",
  },
} as const;
