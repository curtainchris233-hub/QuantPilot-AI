/**
 * QuantPilot AI — Single Source of Truth for Global Information Architecture & Investor Glossary.
 *
 * Keeps sidebar labels, topbar context, page headings, contextual symbol links,
 * and glossary definitions 100% consistent across desktop and mobile without leaking
 * internal version numbers or engineering codenames.
 */

export type NavStageId = "discover" | "analyze" | "execute" | "system";

export type NavIconKey =
  | "home"
  | "screener"
  | "trend"
  | "quant"
  | "research"
  | "strategy"
  | "signals"
  | "shadow"
  | "settings";

export interface PrimaryNavItem {
  readonly href: string;
  readonly label: string;
  readonly shortLabel: string;
  readonly desc: string;
  readonly stageId: NavStageId;
  readonly stageLabel: string;
  readonly iconKey: NavIconKey;
  /** Optional extra path prefixes highlighted under this nav item (e.g. /research under 投研分析). */
  readonly matchPrefixes?: readonly string[];
}

export interface NavStageGroup {
  readonly id: NavStageId;
  readonly label: string;
  readonly items: readonly PrimaryNavItem[];
}

/** 7-item primary investor workflow navigation across 3 clear stages. */
export const NAV_GROUPS: readonly NavStageGroup[] = [
  {
    id: "discover",
    label: "看盘发现",
    items: [
      {
        href: "/",
        label: "投资工作台",
        shortLabel: "工作台",
        desc: "总览 · 影子盘 · 重点提醒",
        stageId: "discover",
        stageLabel: "看盘发现",
        iconKey: "home",
      },
      {
        href: "/screener",
        label: "选股雷达",
        shortLabel: "选股",
        desc: "跨市场筛选 · 热点与形态",
        stageId: "discover",
        stageLabel: "看盘发现",
        iconKey: "screener",
      },
    ],
  },
  {
    id: "analyze",
    label: "深度分析",
    items: [
      {
        href: "/trend",
        label: "K 线趋势",
        shortLabel: "K 线",
        desc: "走势结构 · 指标 · 历史复盘",
        stageId: "analyze",
        stageLabel: "深度分析",
        iconKey: "trend",
      },
      {
        href: "/predictions",
        label: "投研分析",
        shortLabel: "投研",
        desc: "量化体检 · AI 研报 · 概率情景",
        stageId: "analyze",
        stageLabel: "深度分析",
        iconKey: "quant",
        matchPrefixes: ["/predictions", "/research"],
      },
    ],
  },
  {
    id: "execute",
    label: "策略执行",
    items: [
      {
        href: "/strategy",
        label: "策略中心",
        shortLabel: "策略",
        desc: "写策略 · 回测 · 成本检验",
        stageId: "execute",
        stageLabel: "策略执行",
        iconKey: "strategy",
      },
      {
        href: "/signals",
        label: "信号中心",
        shortLabel: "信号",
        desc: "买卖机会 · 早晚报 · 胜率账本",
        stageId: "execute",
        stageLabel: "策略执行",
        iconKey: "signals",
      },
      {
        href: "/trading",
        label: "自动影子盘",
        shortLabel: "影子盘",
        desc: "模拟跟单 · 组合风控 · 实盘锁",
        stageId: "execute",
        stageLabel: "策略执行",
        iconKey: "shadow",
      },
    ],
  },
] as const;

/** Utility footer navigation item rendered cleanly beside System Status. */
export const SETTINGS_NAV_ITEM: PrimaryNavItem = {
  href: "/settings",
  label: "系统设置",
  shortLabel: "设置",
  desc: "外观配色 · 邮件提醒 · 状态诊断",
  stageId: "system",
  stageLabel: "系统",
  iconKey: "settings",
};

/** Unified top-level switcher shared by /predictions and /research under「投研分析」. */
export interface ResearchHubTab {
  readonly id: "quant" | "research" | "ml_5y";
  readonly label: string;
  readonly shortLabel: string;
  readonly desc: string;
  readonly href: string;
}

export const RESEARCH_HUB_TABS: readonly ResearchHubTab[] = [
  {
    id: "quant",
    label: "五维量化体检",
    shortLabel: "量化体检",
    desc: "五维评分 · K 线形态 · 次日胜率",
    href: "/predictions",
  },
  {
    id: "research",
    label: "AI 证据链研报",
    shortLabel: "AI 研报",
    desc: "核心结论 · 财报估值 · 证据追溯",
    href: "/predictions?view=report",
  },
  {
    id: "ml_5y",
    label: "5 年概率与情景",
    shortLabel: "概率情景",
    desc: "历史校准胜率 · 未来 15 日情景",
    href: "/predictions?tab=ml_5y",
  },
] as const;

export const PRIMARY_NAV_ITEMS: readonly PrimaryNavItem[] = NAV_GROUPS.flatMap((g) => g.items);

export function isNavHrefActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function isNavItemActive(pathname: string, item: Pick<PrimaryNavItem, "href" | "matchPrefixes">): boolean {
  if (item.matchPrefixes && item.matchPrefixes.length > 0) {
    return item.matchPrefixes.some((prefix) => isNavHrefActive(pathname, prefix));
  }
  return isNavHrefActive(pathname, item.href);
}

export function resolvePageContext(pathname: string): {
  title: string;
  desc: string;
  stageLabel?: string;
} {
  if (isNavHrefActive(pathname, "/research")) {
    return {
      title: "投研分析 · AI 研报",
      desc: "核心结论 · 风险提示 · 可追溯证据来源",
      stageLabel: "深度分析",
    };
  }
  if (isNavHrefActive(pathname, "/predictions")) {
    return {
      title: "投研分析 · 量化体检",
      desc: "五维体检 · 历史胜率 · 走势情景",
      stageLabel: "深度分析",
    };
  }
  if (isNavHrefActive(pathname, SETTINGS_NAV_ITEM.href)) {
    return {
      title: SETTINGS_NAV_ITEM.label,
      desc: SETTINGS_NAV_ITEM.desc,
      stageLabel: SETTINGS_NAV_ITEM.stageLabel,
    };
  }
  const nav = PRIMARY_NAV_ITEMS.find((t) => isNavItemActive(pathname, t));
  if (nav) {
    return { title: nav.label, desc: nav.desc, stageLabel: nav.stageLabel };
  }
  if (pathname.startsWith("/stock/")) {
    const sym = decodeURIComponent(pathname.replace("/stock/", "").split("/")[0] || "");
    return {
      title: sym ? `个股详情 · ${sym.toUpperCase()}` : "个股详情",
      desc: "综合评分 · K 线 · 资金流与交易计划",
      stageLabel: "深度分析",
    };
  }
  if (pathname.startsWith("/login")) {
    return {
      title: "账户与权限管理",
      desc: "切换公开研究模式与管理员权限",
      stageLabel: "系统",
    };
  }
  if (pathname.startsWith("/privacy")) {
    return { title: "隐私说明", desc: "数据范围 · 本地偏好与账户隔离", stageLabel: "说明" };
  }
  if (pathname.startsWith("/terms")) {
    return { title: "使用条款与风险声明", desc: "研究边界 · 模拟验证与风险提示", stageLabel: "说明" };
  }
  return { title: "QuantPilot AI", desc: "多市场投研、回测与自动影子盘工作台" };
}

export interface GlossaryEntry {
  readonly term: string;
  readonly summary: string;
  readonly boundary: string;
}

/** Plain-Chinese investor glossary accessible from the top bar without cluttering screens. */
export const INVESTOR_GLOSSARY: readonly GlossaryEntry[] = [
  {
    term: "自动影子盘（零真金模拟）",
    summary:
      "系统使用虚拟资金，每天按已收盘行情和真实市场手续费、涨跌停、A 股次日卖出等规则自动模拟下单与记账，用来检验策略在真实未来行情里到底能不能赚钱。",
    boundary: "全程不动用真实资金；表现不达标或回撤超线的策略会自动暂停开新仓。",
  },
  {
    term: "大盘弱势保护伞",
    summary:
      "当市场基准指数跌破关键均线且近 20 个交易日明显走弱时，系统自动把新开仓目标仓位缩减至四成以内，留出至少六成现金防大跌。",
    boundary: "降低系统性熊市回撤，但若市场快速深 V 反弹，防守期可能少赚一部分涨幅。",
  },
  {
    term: "波动止损与移动止盈",
    summary:
      "按每只股票自身近 14 日波动幅度（ATR）动态画防守线：跌破止损线次日开盘果断清仓控亏；持仓大涨超过 15% 后若高位明显回撤，自动锁住大部分利润，防坐过山车。",
    boundary: "遇到极端跳空低开时，实际成交价可能低于预设防守价。",
  },
  {
    term: "未来行情模拟检验（样本外与双倍成本）",
    summary:
      "把历史行情切成「调参段」和「未看过的考核段」分开测试，再把手续费和滑点翻倍加压，筛掉只在过去行情里碰巧好看的伪高收益策略。",
    boundary: "历史回测与压力测试通过，仍不保证未来一定盈利。",
  },
  {
    term: "缠论走势结构与买卖点",
    summary:
      "通过识别价格高低点形成的笔、线段与密集成交区（中枢），标注趋势转折（一买/一卖）、回踩确认（二买/二卖）和突破延续（三买/三卖）等关键观察位。",
    boundary: "属于规则化的走势结构辅助，需结合成交量与止损位判断，不构成确定涨跌结论。",
  },
  {
    term: "三级提醒（风险退出 / 交易计划 / 持续观察）",
    summary:
      "系统把提醒按轻重缓急分为三档：优先处理止损或破位退出提醒；其次是经过规则验证、待你复核的买入计划；最后是值得放进关注池跟踪的异动标的。",
    boundary: "行情延迟或策略未过验证时，不会升级为正式买卖提醒。",
  },
  {
    term: "实盘安全锁与全局急停",
    summary:
      "真实券商交易通道默认关闭锁定；即使未来由管理员开启，也有服务端独立仓位上限、回撤熔断和两步确认的全局急停按钮守护。",
    boundary: "触发急停后立即拦截全部新开仓并撤掉未成交挂单，不替你盲目市价清仓已有底仓。",
  },
] as const;
