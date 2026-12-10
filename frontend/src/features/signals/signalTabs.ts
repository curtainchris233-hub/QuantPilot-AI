/**
 * 信号中心 · 页签与列表口径的唯一来源（纯函数，便于单测）。
 *
 * 真实性边界（本文件是这条边界的唯一实现，其它组件不得自行改写）：
 * - 「正式交易信号 / 研究观察」只按后端 `classification` 字段区分（FORMAL / RESEARCH_OBSERVE）。
 * - 「风险提醒」不是新造的分类，而是后端真实字段 `action === "RISK_STOP"`（风控止损退出）的信号，
 *   分类字段仍然照实展示，不把研究观察伪装成正式信号，也不把正式信号降级成观察。
 * - 缺失或后端新增的未知枚举一律显示「未标注」，不猜、不填默认值。
 */

export type PrimarySignalTab = "opportunities" | "brief" | "monitor" | "ledger";

/** 列表口径：正式信号 / 研究观察来自后端 classification；风险提醒来自后端 action=RISK_STOP。 */
export type SignalScope = "ALL" | "FORMAL" | "RESEARCH_OBSERVE" | "RISK";

export type SignalMarketFilter = "ALL" | "US" | "HK" | "CN" | "CRYPTO";

export type SignalDirectionFilter = "ALL" | "LONG" | "REDUCE" | "EXIT" | "RISK";

export type SignalStatusFilter = "ALL" | "ACTIVE_OR_NEW" | "NEW" | "ACTIVE" | "EXPIRED" | "SUPERSEDED";

export type Tone = "positive" | "negative" | "caution" | "accent" | "neutral";

export const RISK_STOP_ACTION = "RISK_STOP";

export const SIGNAL_TABS: { id: PrimarySignalTab; label: string }[] = [
  { id: "opportunities", label: "交易机会" },
  { id: "monitor", label: "风险预警" },
  { id: "brief", label: "每日早报" },
  { id: "ledger", label: "历史验证" },
];

export const SIGNAL_SCOPE_OPTIONS: { id: SignalScope; label: string }[] = [
  { id: "ALL", label: "全部信号" },
  { id: "FORMAL", label: "正式交易信号" },
  { id: "RESEARCH_OBSERVE", label: "研究观察" },
  { id: "RISK", label: "风险提醒" },
];

export const SIGNAL_MARKET_OPTIONS: { id: SignalMarketFilter; label: string }[] = [
  { id: "ALL", label: "全部市场" },
  { id: "US", label: "美股" },
  { id: "HK", label: "港股" },
  { id: "CN", label: "A股" },
  { id: "CRYPTO", label: "加密" },
];

export const SIGNAL_DIRECTION_OPTIONS: { id: SignalDirectionFilter; label: string }[] = [
  { id: "ALL", label: "全部方向" },
  { id: "LONG", label: "做多（建仓/加仓）" },
  { id: "REDUCE", label: "减仓" },
  { id: "EXIT", label: "清仓退出" },
  { id: "RISK", label: "风控止损" },
];

export const SIGNAL_STATUS_OPTIONS: { id: SignalStatusFilter; label: string }[] = [
  { id: "ACTIVE_OR_NEW", label: "有效期内 + 新触发" },
  { id: "NEW", label: "新触发" },
  { id: "ACTIVE", label: "有效期内" },
  { id: "EXPIRED", label: "已过有效期" },
  { id: "SUPERSEDED", label: "已被新调仓取代" },
  { id: "ALL", label: "全部状态" },
];

/** 每页条数：只提供真实可行的分页档位。 */
export const SIGNAL_PAGE_SIZES = [10, 20, 50] as const;

/**
 * 详情 K 线周期：全部走 /api/market/bars 的真实日/周/月线（收盘价口径与信号 K 线一致）。
 * 未提供 1 小时/30 分钟，是因为行情接口的分钟线返回的是未闭合盘中数据，无法与「收盘价触发」的信号口径对齐。
 */
export const SIGNAL_DETAIL_INTERVALS = [
  { id: "1h", label: "1小时", period: "3mo" },
  { id: "4h", label: "4小时", period: "3mo" },
  { id: "1d", label: "日线", period: "6mo" },
  { id: "1wk", label: "周线", period: "2y" },
  { id: "1mo", label: "月线", period: "5y" },
] as const;

export type SignalDetailInterval = (typeof SIGNAL_DETAIL_INTERVALS)[number]["id"];

/* --------------------------------- 深链 --------------------------------- */

const TAB_ALIASES: Record<string, PrimarySignalTab> = {
  opportunities: "opportunities",
  opportunity: "opportunities",
  formal: "opportunities",
  signal: "opportunities",
  signals: "opportunities",
  brief: "brief",
  briefs: "brief",
  report: "brief",
  weekly: "brief",
  monitor: "monitor",
  alerts: "monitor",
  risk: "monitor",
  hub: "monitor",
  ledger: "ledger",
  calibration: "ledger",
  winrate: "ledger",
  history: "ledger",
};

const SCOPE_ALIASES: Record<string, SignalScope> = {
  all: "ALL",
  formal: "FORMAL",
  research: "RESEARCH_OBSERVE",
  observe: "RESEARCH_OBSERVE",
  "research-observe": "RESEARCH_OBSERVE",
  research_observe: "RESEARCH_OBSERVE",
  risk: "RISK",
  alerts: "RISK",
};

/**
 * URL → 页签。既有深链（brief / weekly / monitor / alerts / hub / risk / ledger / calibration）
 * 全部保持原语义，新增 formal / research 等别名不会把这些链接指向错误页签。
 */
export function resolvePrimarySignalTab(
  rawTab?: string | null,
  rawReport?: string | null,
): PrimarySignalTab {
  const clean = String(rawTab || "").trim().toLowerCase();
  if (clean && TAB_ALIASES[clean]) return TAB_ALIASES[clean];
  const report = String(rawReport || "").trim().toLowerCase();
  if (report && TAB_ALIASES[report]) return TAB_ALIASES[report];
  return "opportunities";
}

/** URL → 列表口径。显式 `scope` 参数优先，其次由页签语义推断（风险深链默认看风险信号）。 */
export function resolveSignalScope(
  rawTab?: string | null,
  rawScope?: string | null,
): SignalScope {
  const explicit = String(rawScope || "").trim().toLowerCase();
  if (explicit && SCOPE_ALIASES[explicit]) return SCOPE_ALIASES[explicit];
  const clean = String(rawTab || "").trim().toLowerCase();
  if (clean && SCOPE_ALIASES[clean]) return SCOPE_ALIASES[clean];
  return "ALL";
}

/** 口径 → URL `scope` 参数（ALL 时不写参数，保持链接简洁）。 */
export function signalScopeToParam(scope: SignalScope): string | null {
  switch (scope) {
    case "FORMAL":
      return "formal";
    case "RESEARCH_OBSERVE":
      return "research";
    case "RISK":
      return "risk";
    default:
      return null;
  }
}

/** 口径 → 后端 classification 查询参数（风险口径取 ALL，再用真实 action 精确筛）。 */
export function classificationQueryForScope(
  scope: SignalScope,
): "ALL" | "FORMAL" | "RESEARCH_OBSERVE" {
  if (scope === "FORMAL") return "FORMAL";
  if (scope === "RESEARCH_OBSERVE") return "RESEARCH_OBSERVE";
  return "ALL";
}

/** 单条信号是否落在当前口径内。classification / action 全部按后端原值比较。 */
export function matchesSignalScope(
  classification: string | null | undefined,
  action: string | null | undefined,
  scope: SignalScope,
): boolean {
  const cls = String(classification || "").trim().toUpperCase();
  const act = String(action || "").trim().toUpperCase();
  switch (scope) {
    case "FORMAL":
      return cls === "FORMAL";
    case "RESEARCH_OBSERVE":
      return cls === "RESEARCH_OBSERVE";
    case "RISK":
      return act === RISK_STOP_ACTION;
    default:
      return true;
  }
}

/* ------------------------------- 文案与语气 ------------------------------ */

/** 信号级别文案：只允许来自后端 classification，未知值显示未标注而不是猜一个。 */
export function labelClassificationZh(classification?: string | null): {
  label: string;
  tone: Tone;
} {
  const cls = String(classification || "").trim().toUpperCase();
  if (cls === "FORMAL") return { label: "正式交易信号", tone: "accent" };
  if (cls === "RESEARCH_OBSERVE") return { label: "研究观察", tone: "caution" };
  return { label: "级别未标注", tone: "neutral" };
}

/** 方向：来自后端 action，不把减仓/清仓说成做空（模拟盘只做多空仓调整）。 */
export function resolveSignalDirection(action?: string | null): {
  id: SignalDirectionFilter;
  label: string;
  tone: Tone;
} {
  const act = String(action || "").trim().toUpperCase();
  if (act === "ENTRY") return { id: "LONG", label: "做多", tone: "positive" };
  if (act === "INCREASE") return { id: "LONG", label: "加仓", tone: "positive" };
  if (act === "REDUCE") return { id: "REDUCE", label: "减仓", tone: "caution" };
  if (act === "EXIT") return { id: "EXIT", label: "清仓", tone: "negative" };
  if (act === RISK_STOP_ACTION) return { id: "RISK", label: "止损", tone: "negative" };
  return { id: "ALL", label: "动作未标注", tone: "neutral" };
}

export function labelActionZh(action?: string | null): string {
  const act = String(action || "").trim().toUpperCase();
  if (act === "ENTRY") return "新建建仓";
  if (act === "INCREASE") return "调升目标仓位";
  if (act === "REDUCE") return "调降目标仓位";
  if (act === "EXIT") return "退出清仓";
  if (act === RISK_STOP_ACTION) return "风控止损退出";
  return "动作未标注";
}

export function labelOpportunityStatusZh(status?: string | null): {
  label: string;
  tone: Tone;
} {
  const st = String(status || "").trim().toUpperCase();
  if (st === "NEW") return { label: "新触发", tone: "accent" };
  if (st === "ACTIVE") return { label: "有效期内", tone: "positive" };
  if (st === "EXPIRED") return { label: "已过有效期", tone: "neutral" };
  if (st === "SUPERSEDED") return { label: "已被新调仓取代", tone: "neutral" };
  if (st === "REVOKED") return { label: "已撤销", tone: "negative" };
  return { label: "状态未标注", tone: "neutral" };
}

/** 通知（邮件）投递状态：只显示后端真实回执，绝不补一个“已发送”。 */
/** 列表内的紧凑状态文案（详情面板保留完整措辞）。 */
export function labelOpportunityStatusShortZh(status?: string | null): {
  label: string;
  tone: Tone;
} {
  const st = String(status || "").trim().toUpperCase();
  if (st === "NEW") return { label: "新触发", tone: "accent" };
  if (st === "ACTIVE") return { label: "有效期内", tone: "positive" };
  if (st === "EXPIRED") return { label: "已过期", tone: "neutral" };
  if (st === "SUPERSEDED") return { label: "已取代", tone: "neutral" };
  if (st === "REVOKED") return { label: "已撤销", tone: "negative" };
  return { label: "未标注", tone: "neutral" };
}

export function labelDeliveryStatusZh(status?: string | null): {
  label: string;
  tone: Tone;
  configured: boolean;
} {
  const st = String(status || "").trim().toUpperCase();
  if (st === "SENT" || st === "DELIVERED") {
    return { label: "邮件已发送", tone: "positive", configured: true };
  }
  if (st === "FAILED" || st === "BOUNCED" || st === "REJECTED") {
    return { label: "邮件发送失败", tone: "negative", configured: true };
  }
  if (st === "PENDING" || st === "QUEUED") {
    return { label: "邮件等待发送", tone: "accent", configured: true };
  }
  if (st === "SKIPPED") return { label: "已跳过外发", tone: "neutral", configured: true };
  if (st === "NOT_CONFIGURED" || st === "UNCONFIGURED" || st === "NOT_SENT") {
    return { label: "邮件未配置", tone: "caution", configured: false };
  }
  return { label: "邮件未发送", tone: "neutral", configured: false };
}

export function labelExecutionStatusZh(status?: string | null): {
  label: string;
  tone: Tone;
} {
  const st = String(status || "").trim().toUpperCase();
  if (st === "VIRTUAL_FILLED" || st === "FILLED") {
    return { label: "模拟已成交", tone: "positive" };
  }
  if (st === "VIRTUAL_PENDING" || st === "PENDING" || st === "SUBMITTED") {
    return { label: "待下次开盘模拟成交", tone: "accent" };
  }
  if (st === "VIRTUAL_REJECTED" || st === "REJECTED") {
    return { label: "模拟下单被拒绝", tone: "negative" };
  }
  if (st === "BLOCKED_BY_GUARDIAN") {
    return { label: "守护已拦截新开仓", tone: "caution" };
  }
  if (st === "NOT_REQUESTED") return { label: "未请求模拟执行", tone: "neutral" };
  return { label: "执行状态未标注", tone: "neutral" };
}

export function labelOutcomeStatusZh(status?: string | null): {
  label: string;
  tone: Tone;
} {
  const st = String(status || "").trim().toUpperCase();
  if (st === "EVALUATED") return { label: "已完成后验评估", tone: "positive" };
  if (st === "PARTIAL") return { label: "部分完成后验评估", tone: "accent" };
  if (st === "PENDING_WINDOW") return { label: "等待后验结算窗口", tone: "neutral" };
  if (st === "MISSING_DATA") return { label: "缺少后验评估数据", tone: "caution" };
  return { label: "后验状态未标注", tone: "neutral" };
}

export function labelDataQualityZh(quality?: string | null): { label: string; tone: Tone } {
  const q = String(quality || "").trim().toUpperCase();
  if (q === "VERIFIED") return { label: "数据已校验", tone: "positive" };
  if (q === "SERVER_MARKET_DATA") return { label: "服务端行情 · 已核验", tone: "positive" };
  if (q === "CLIENT_OVERRIDE") return { label: "客户端测试行情 · 仅供研究", tone: "caution" };
  if (q === "PARTIAL") return { label: "数据部分可用", tone: "caution" };
  if (q === "MISSING" || q === "UNAVAILABLE") return { label: "数据不可用", tone: "negative" };
  return { label: "数据质量未标注", tone: "neutral" };
}

/** 参考价口径（后端 price_kind 原值 → 人话）。 */
export function labelPriceKindZh(kind?: string | null): string {
  const k = String(kind || "").trim().toUpperCase();
  if (k === "CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN") {
    return "收盘价触发，等下一可用交易日开盘执行";
  }
  if (k === "INTRADAY_REALTIME") return "盘中实时价触发";
  if (!k) return "参考价口径未标注";
  return "参考价口径见后端字段";
}

/* ------------------------------- 展示规则 ------------------------------- */

export const MIN_WIN_RATE_SAMPLES = 10;

/**
 * 胜率展示规则（全站一致）：样本不足 10 笔不显示百分比，只说明样本量。
 * 返回 null 表示「不可用」，调用方必须显示不可用而不是 0%。
 */
export function formatWinRateText(
  winRatePct: number | null | undefined,
  sampleCount: number | null | undefined,
): string | null {
  const samples = typeof sampleCount === "number" && Number.isFinite(sampleCount) ? sampleCount : 0;
  if (samples < MIN_WIN_RATE_SAMPLES) return null;
  if (typeof winRatePct !== "number" || !Number.isFinite(winRatePct)) return null;
  return `${winRatePct.toFixed(1)}%`;
}

/** 「信号触发：YYYY-MM-DD HH:mm」——日期用 K 线口径，时刻用账本写入时刻；缺数据就不编时刻。 */
export function formatSignalTriggerTime(
  barDate?: string | null,
  createdAt?: string | null,
): string {
  const day = String(barDate || "").trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return "触发时间不可用";
  const raw = String(createdAt || "").trim();
  const match = raw.match(/T(\d{2}):(\d{2})/);
  if (!match) return day;
  return `${day} ${match[1]}:${match[2]}`;
}

/** 行情时间是否与信号 K 线同一天；不同日时必须提示「行情晚于/早于信号」。 */
export function describeQuoteLag(
  barDate?: string | null,
  quoteUpdatedAt?: string | null,
): "SAME_DAY" | "QUOTE_NEWER" | "SIGNAL_NEWER" | "UNKNOWN" {
  const bar = String(barDate || "").trim().slice(0, 10);
  const raw = String(quoteUpdatedAt || "").trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(bar) || !/^\d{4}-\d{2}-\d{2}$/.test(raw)) return "UNKNOWN";
  if (raw === bar) return "SAME_DAY";
  return raw > bar ? "QUOTE_NEWER" : "SIGNAL_NEWER";
}

/** 分页安全边界：页码夹在 1..总页数内，空列表页数按 1 处理。 */
export function clampPage(page: number, pageSize: number, total: number): number {
  const size = Math.max(1, Math.floor(pageSize) || 1);
  const pages = Math.max(1, Math.ceil(Math.max(0, total) / size));
  if (!Number.isFinite(page)) return 1;
  return Math.min(Math.max(1, Math.floor(page)), pages);
}

export function totalPagesFor(total: number, pageSize: number): number {
  const size = Math.max(1, Math.floor(pageSize) || 1);
  return Math.max(1, Math.ceil(Math.max(0, total) / size));
}

/* ---------------------------- 通知通道真实状态 ---------------------------- */

export type NotificationChannelState = {
  /** 顶部卡片上的短结论，只允许三种：已配置外发 / 仅站内归档 / 状态未知。 */
  label: string;
  detail: string | null;
  /** true=确有外发通道；false=确认未配置；null=本次未读取。 */
  configured: boolean | null;
};

/**
 * 通知状态只认后端 `subsystems_v2.notification_channels`：
 * 没读到健康数据时是「状态未知」，不能把影子盘接口连通当成「云端就绪」。
 */
export function resolveNotificationChannelState(
  subsystem:
    | {
        status?: string | null;
        label_zh?: string | null;
        details?: unknown;
      }
    | null
    | undefined,
  healthError?: string | null,
): NotificationChannelState {
  if (healthError || !subsystem) {
    return { label: "状态未知", detail: healthError || "本次未读取通知通道状态", configured: null };
  }
  const status = String(subsystem.status || "").trim().toLowerCase();
  if (status === "unconfigured") {
    return { label: "仅站内归档", detail: "未配置邮件或推送通道，不虚报外发", configured: false };
  }
  if (status === "healthy" || status === "ready") {
    return {
      label: "已配置外发",
      detail: String(subsystem.label_zh || "").trim() || "外发通道已配置",
      configured: true,
    };
  }
  if (status === "degraded" || status === "error") {
    return {
      label: "通道异常",
      detail: String(subsystem.label_zh || "").trim() || "外发通道异常，查看设置",
      configured: true,
    };
  }
  return { label: "状态未知", detail: "通知通道状态无法确认", configured: null };
}

/* ------------------------------ 账本派生纯函数 ---------------------------- */

/** 账本一次最多取 200 条（后端上限）；触达上限时必须如实标注「只加载了上限部分」。 */
export const SIGNAL_LEDGER_LIMIT = 200;

/** 账本行的最小结构：只声明本页读取的真实字段，避免前端补造字段。 */
export type LedgerSignalLike = {
  signal_uid?: string;
  classification?: string | null;
  action?: string | null;
  execution_status?: string | null;
  opportunity_status?: string | null;
  deployment_id?: number | null;
  strategy_name_zh?: string | null;
  symbol?: string | null;
};

export type SignalOverviewStats = {
  formalActive: number | null;
  researchActive: number | null;
  formalNew: number | null;
  researchNew: number | null;
  riskActive: number | null;
  guardianBlocked: number | null;
  /** 账本只按上限加载时，派生计数不完整：调用方必须停止显示派生数字。 */
  truncated: boolean;
};

/**
 * 从真实有效信号集合派生统计（只计数，不改写 classification）。
 * 后端权威计数（formal_active_count / research_active_count）优先；派生项触达 200 条上限时置空。
 */
export function deriveOverviewStats(
  data:
    | {
        items?: LedgerSignalLike[] | null;
        formal_active_count?: number | null;
        research_active_count?: number | null;
      }
    | null
    | undefined,
): SignalOverviewStats | null {
  if (!data) return null;
  const items = Array.isArray(data.items) ? data.items : [];
  const truncated = items.length >= SIGNAL_LEDGER_LIMIT;
  const countBy = (predicate: (item: LedgerSignalLike) => boolean) =>
    truncated ? null : items.filter(predicate).length;
  const upper = (value?: string | null) => String(value || "").trim().toUpperCase();
  return {
    formalActive:
      typeof data.formal_active_count === "number" ? data.formal_active_count : null,
    researchActive:
      typeof data.research_active_count === "number" ? data.research_active_count : null,
    formalNew: countBy(
      (it) => upper(it.classification) === "FORMAL" && upper(it.opportunity_status) === "NEW",
    ),
    researchNew: countBy(
      (it) =>
        upper(it.classification) === "RESEARCH_OBSERVE" && upper(it.opportunity_status) === "NEW",
    ),
    riskActive: countBy((it) => upper(it.action) === RISK_STOP_ACTION),
    guardianBlocked: countBy((it) => upper(it.execution_status) === "BLOCKED_BY_GUARDIAN"),
    truncated,
  };
}

/** 方向筛选 → 后端 action 参数（服务端分页时必须在后端过滤）。 */
export function actionsQueryForDirection(direction: SignalDirectionFilter): string | null {
  if (direction === "LONG") return "ENTRY,INCREASE";
  if (direction === "REDUCE") return "REDUCE";
  if (direction === "EXIT") return "EXIT";
  if (direction === "RISK") return "RISK_STOP";
  return null;
}

/** 方向筛选：完全落在后端 action 字段上，不引入新的分类。 */
export function filterSignalsByDirection<T extends LedgerSignalLike>(
  items: readonly T[] | null | undefined,
  direction: SignalDirectionFilter,
): T[] {
  if (!Array.isArray(items)) return [];
  if (direction === "ALL") return [...items];
  return items.filter((item) => resolveSignalDirection(item.action).id === direction);
}

/** 来源策略下拉：从真实账本行去重，不造一个不存在的策略列表。 */
export function deriveStrategyOptions(
  items: readonly LedgerSignalLike[] | null | undefined,
): { id: number; label: string }[] {
  if (!Array.isArray(items)) return [];
  const seen = new Map<number, string>();
  for (const item of items) {
    const rawId = item.deployment_id;
    if (rawId === null || rawId === undefined) continue;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0 || seen.has(id)) continue;
    seen.set(id, String(item.strategy_name_zh || `部署 ${id}`));
  }
  return Array.from(seen.entries())
    .map(([id, label]) => ({ id, label }))
    .sort((a, b) => a.label.localeCompare(b.label, "zh-Hans-CN"));
}
