/**
 * QuantPilot AI — Single Source of Truth for Plain-Chinese User-Facing Copy.
 *
 * Ensures every button, status pill, empty state, error recovery cue, and financial term
 * passes the "ordinary investor understands within 3 seconds" check without leaking
 * internal version tags, backend enum codes, or academic jargon.
 */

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
    "所有看盘、量化体检、历史回测、AI 研报与交易机会邮件订阅均可直接使用；仅账户保存、模型重训与实盘风控变更需要管理员登录。",
  localResearchTitle: "当前为本地研究工作站模式",
  localResearchDesc:
    "本地自选、策略实验与模拟影子盘均可自由操作；真实券商下单与云端定时任务仍受独立安全锁保护。",
  adminLoginCta: "前往登录",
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
  return method || "均衡风险配权";
}

/** Plain-Chinese execution timing label (replaces bare NEXT_OPEN). */
export function labelExecutionFillZh(mode?: string | null): string {
  const key = String(mode || "").toUpperCase();
  if (key === "NEXT_OPEN") return "次日开盘价成交（防未来函数）";
  if (key === "SAME_CLOSE") return "当日收盘价参考";
  return mode || "次日开盘价成交";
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
