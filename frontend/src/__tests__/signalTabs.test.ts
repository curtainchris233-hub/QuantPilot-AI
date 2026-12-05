import { describe, expect, it } from "vitest";
import {
  MIN_WIN_RATE_SAMPLES,
  SIGNAL_DETAIL_INTERVALS,
  SIGNAL_LEDGER_LIMIT,
  SIGNAL_PAGE_SIZES,
  SIGNAL_TABS,
  classificationQueryForScope,
  clampPage,
  deriveOverviewStats,
  deriveStrategyOptions,
  describeQuoteLag,
  filterSignalsByDirection,
  formatSignalTriggerTime,
  formatWinRateText,
  labelClassificationZh,
  labelDeliveryStatusZh,
  hasDeliveryReceipt,
  labelExecutionStatusZh,
  labelOpportunityStatusZh,
  labelOpportunityStatusShortZh,
  matchesSignalScope,
  resolvePrimarySignalTab,
  resolveSignalDirection,
  resolveSignalScope,
  signalScopeToParam,
  totalPagesFor,
} from "../features/signals/signalTabs";

/**
 * 05 信号中心 · 页签/口径/状态文案的回归测试。
 * 这些断言守住三条不能退让的事实：
 * 1. 既有 ?tab= 深链仍然落到原页签（不许改语义）。
 * 2. 正式交易信号与研究观察只按后端 classification 区分，风险提醒只按后端 action=RISK_STOP。
 * 3. 邮件/通知状态只显示后端真实回执，未知一律「未发送」，样本不足 10 笔不给胜率百分比。
 */
describe("信号中心 · 深链与页签映射", () => {
  it("四个既有页签连同文案固定，顺序与设计稿一致", () => {
    expect(SIGNAL_TABS.map((tab) => tab.label)).toEqual([
      "今日买卖机会",
      "实战早晚报",
      "盘中异动与扫描",
      "历史胜率账本",
    ]);
  });

  it("既有深链保持原页签（brief / weekly / monitor / alerts / hub / risk / ledger / calibration）", () => {
    expect(resolvePrimarySignalTab("brief", null)).toBe("brief");
    expect(resolvePrimarySignalTab("weekly", null)).toBe("brief");
    expect(resolvePrimarySignalTab(null, "weekly")).toBe("brief");
    expect(resolvePrimarySignalTab("monitor", null)).toBe("monitor");
    expect(resolvePrimarySignalTab("alerts", null)).toBe("monitor");
    expect(resolvePrimarySignalTab("risk", null)).toBe("monitor");
    expect(resolvePrimarySignalTab("hub", null)).toBe("monitor");
    expect(resolvePrimarySignalTab("ledger", null)).toBe("ledger");
    expect(resolvePrimarySignalTab("calibration", null)).toBe("ledger");
  });

  it("新增正式/研究观察深链落到今日买卖机会，默认页签为空参或未知值时仍可打开", () => {
    expect(resolvePrimarySignalTab("formal", null)).toBe("opportunities");
    expect(resolvePrimarySignalTab("FORMAL", null)).toBe("opportunities");
    expect(resolvePrimarySignalTab("research", null)).toBe("opportunities");
    expect(resolvePrimarySignalTab("opportunities", null)).toBe("opportunities");
    expect(resolvePrimarySignalTab(null, null)).toBe("opportunities");
    expect(resolvePrimarySignalTab("nonsense-param", null)).toBe("opportunities");
  });

  it("?tab=risk 同时把列表口径定位到风险提醒，?tab=formal 定位到正式信号", () => {
    expect(resolveSignalScope("risk", null)).toBe("RISK");
    expect(resolveSignalScope("formal", null)).toBe("FORMAL");
    expect(resolveSignalScope("research", null)).toBe("RESEARCH_OBSERVE");
    expect(resolveSignalScope("monitor", null)).toBe("ALL");
    expect(resolveSignalScope(null, null)).toBe("ALL");
    // 显式 scope 参数优先于页签推断
    expect(resolveSignalScope("risk", "formal")).toBe("FORMAL");
    expect(resolveSignalScope("brief", "research")).toBe("RESEARCH_OBSERVE");
    expect(resolveSignalScope("ledger", "bogus")).toBe("ALL");
  });

  it("口径与 URL 参数可往返，且分类查询参数不做前端改写", () => {
    expect(signalScopeToParam("FORMAL")).toBe("formal");
    expect(signalScopeToParam("RESEARCH_OBSERVE")).toBe("research");
    expect(signalScopeToParam("RISK")).toBe("risk");
    expect(signalScopeToParam("ALL")).toBeNull();

    expect(classificationQueryForScope("FORMAL")).toBe("FORMAL");
    expect(classificationQueryForScope("RESEARCH_OBSERVE")).toBe("RESEARCH_OBSERVE");
    // 风险口径交给真实 action 精确筛，不冒充一个后端分类
    expect(classificationQueryForScope("RISK")).toBe("ALL");
    expect(classificationQueryForScope("ALL")).toBe("ALL");
  });
});

describe("信号中心 · 正式信号与研究观察绝不混淆", () => {
  it("正式口径只接受后端 classification=FORMAL，研究观察不会被改名成正式信号", () => {
    expect(matchesSignalScope("FORMAL", "ENTRY", "FORMAL")).toBe(true);
    expect(matchesSignalScope("RESEARCH_OBSERVE", "ENTRY", "FORMAL")).toBe(false);
    expect(matchesSignalScope("RESEARCH_OBSERVE", "ENTRY", "RESEARCH_OBSERVE")).toBe(true);
    expect(matchesSignalScope("FORMAL", "ENTRY", "RESEARCH_OBSERVE")).toBe(false);
    // 未触发/未标注级别不得落进正式口径
    expect(matchesSignalScope(null, "ENTRY", "FORMAL")).toBe(false);
    expect(matchesSignalScope("unexpected_level", "ENTRY", "FORMAL")).toBe(false);
  });

  it("风险提醒口径只认后端 action=RISK_STOP，分类字段不参与改写", () => {
    expect(matchesSignalScope("FORMAL", "RISK_STOP", "RISK")).toBe(true);
    expect(matchesSignalScope("RESEARCH_OBSERVE", "RISK_STOP", "RISK")).toBe(true);
    expect(matchesSignalScope("FORMAL", "ENTRY", "RISK")).toBe(false);
    expect(matchesSignalScope("RESEARCH_OBSERVE", "EXIT", "RISK")).toBe(false);
  });

  it("未知分类显示「级别未标注」，不会默认说成正式交易信号", () => {
    expect(labelClassificationZh("FORMAL")).toEqual({ label: "正式交易信号", tone: "accent" });
    expect(labelClassificationZh("RESEARCH_OBSERVE")).toEqual({
      label: "研究观察",
      tone: "caution",
    });
    expect(labelClassificationZh(null).label).toBe("级别未标注");
    expect(labelClassificationZh("SOMETHING_NEW").label).toBe("级别未标注");
    expect(labelClassificationZh("SOMETHING_NEW").label).not.toContain("正式");
  });

  it("方向只按真实 action 翻译，减仓/清仓不被写成做空", () => {
    expect(resolveSignalDirection("ENTRY").label).toBe("做多");
    expect(resolveSignalDirection("INCREASE").label).toBe("加仓");
    expect(resolveSignalDirection("REDUCE").label).toBe("减仓");
    expect(resolveSignalDirection("EXIT").label).toBe("清仓");
    expect(resolveSignalDirection("RISK_STOP").label).toBe("止损");
    expect(resolveSignalDirection(undefined).label).toBe("动作未标注");
    expect(resolveSignalDirection("ENTRY").label).not.toBe("做空");
  });

  it("机会状态未知值显示「状态未标注」，不猜成有效期内", () => {
    expect(labelOpportunityStatusZh("NEW").label).toBe("新触发");
    expect(labelOpportunityStatusZh("ACTIVE").label).toBe("有效期内");
    expect(labelOpportunityStatusZh("EXPIRED").label).toBe("已过有效期");
    expect(labelOpportunityStatusZh("SUPERSEDED").label).toBe("已被新调仓取代");
    expect(labelOpportunityStatusZh("REVOKED").label).toBe("已撤销");
    expect(labelOpportunityStatusZh("WHATEVER").label).toBe("状态未标注");
  });
});

describe("信号中心 · 通知状态与统计口径真实性", () => {
  it("邮件状态只映射后端真实回执，未知不会显示成成功", () => {
    expect(labelDeliveryStatusZh("SENT")).toMatchObject({
      label: "邮件投递状态未返回/未验证",
      configured: false,
    });
    expect(labelDeliveryStatusZh("PROVIDER_ACCEPTED")).toMatchObject({
      label: "服务商已受理",
      tone: "accent",
      configured: true,
    });
    expect(labelDeliveryStatusZh("DELIVERED")).toMatchObject({
      label: "已送达",
      tone: "positive",
      configured: true,
    });
    expect(labelDeliveryStatusZh("FAILED")).toMatchObject({
      label: "邮件发送失败",
      configured: true,
    });
    expect(labelDeliveryStatusZh("NOT_CONFIGURED")).toMatchObject({
      label: "邮件未配置",
      configured: false,
    });
    expect(labelDeliveryStatusZh(null).configured).toBe(false);
    expect(labelDeliveryStatusZh(undefined).label).toBe("邮件投递状态未返回/未验证");
    expect(labelDeliveryStatusZh("SOME_NEW_STATE").label).toBe("邮件投递状态未返回/未验证");
    expect(labelDeliveryStatusZh("LEGACY_SENT_UNVERIFIED")).toMatchObject({
      label: "邮件投递状态未返回/未验证",
      configured: false,
    });
    expect(hasDeliveryReceipt("PROVIDER_ACCEPTED", "om_real_receipt")).toBe(true);
    expect(hasDeliveryReceipt("DELIVERED", "om_real_receipt")).toBe(true);
    expect(hasDeliveryReceipt("FAILED", "om_real_receipt")).toBe(false);
    expect(hasDeliveryReceipt("LEGACY_SENT_UNVERIFIED", "om_real_receipt")).toBe(false);
    expect(hasDeliveryReceipt("PROVIDER_ACCEPTED", null)).toBe(true);
    expect(hasDeliveryReceipt("FAILED", null)).toBe(false);
  });

  it("执行状态覆盖守护拦截与未请求执行，不冒充已成交", () => {
    expect(labelExecutionStatusZh("VIRTUAL_FILLED").label).toBe("模拟已成交");
    expect(labelExecutionStatusZh("BLOCKED_BY_GUARDIAN").label).toBe("守护已拦截新开仓");
    expect(labelExecutionStatusZh("NOT_REQUESTED").label).toBe("未请求模拟执行");
    expect(labelExecutionStatusZh("VIRTUAL_REJECTED").label).toBe("模拟下单被拒绝");
    expect(labelExecutionStatusZh("UNKNOWN_STATE").label).toBe("执行状态未标注");
  });

  it("胜率：样本 < 10 笔不给百分比（返回 null 由调用方显示不可用）", () => {
    expect(MIN_WIN_RATE_SAMPLES).toBe(10);
    expect(formatWinRateText(66.7, 3)).toBeNull();
    expect(formatWinRateText(100, 9)).toBeNull();
    expect(formatWinRateText(66.7, 10)).toBe("66.7%");
    expect(formatWinRateText(null, 30)).toBeNull();
    expect(formatWinRateText(undefined, 30)).toBeNull();
    expect(formatWinRateText(50, null)).toBeNull();
  });

  it("触发时间用 K 线日期 + 账本写入时刻，缺时刻不编造时间", () => {
    expect(formatSignalTriggerTime("2026-12-03", "2026-12-04T00:36:29.549503+00:00")).toBe(
      "2026-12-03 00:36",
    );
    expect(formatSignalTriggerTime("2026-12-03", null)).toBe("2026-12-03");
    expect(formatSignalTriggerTime("2026-12-03", "not-a-date")).toBe("2026-12-03");
    expect(formatSignalTriggerTime(null, "2026-12-04T00:36:29")).toBe("触发时间不可用");
    expect(formatSignalTriggerTime("2026-12-03T15:00:00", null)).toBe("2026-12-03");
  });

  it("行情时间与信号 K 线不同日时必须能被识别，避免拿错时间口径", () => {
    expect(describeQuoteLag("2026-12-03", "2026-12-03T21:00:15+00:00")).toBe("SAME_DAY");
    expect(describeQuoteLag("2026-12-02", "2026-12-03T21:00:15+00:00")).toBe("QUOTE_NEWER");
    expect(describeQuoteLag("2026-12-04", "2026-12-03T21:00:15+00:00")).toBe("SIGNAL_NEWER");
    expect(describeQuoteLag("2026-12-03", null)).toBe("UNKNOWN");
  });

  it("统计卡派生计数只认真实字段，触达 200 条上限时停止给出派生数字", () => {
    const rows = [
      {
        signal_uid: "a",
        classification: "FORMAL",
        action: "ENTRY",
        opportunity_status: "NEW",
        execution_status: "VIRTUAL_PENDING",
        deployment_id: 1,
        strategy_name_zh: "趋势增强策略",
      },
      {
        signal_uid: "b",
        classification: "RESEARCH_OBSERVE",
        action: "RISK_STOP",
        opportunity_status: "ACTIVE",
        execution_status: "BLOCKED_BY_GUARDIAN",
        deployment_id: 2,
        strategy_name_zh: "波动率风控策略",
      },
      {
        signal_uid: "c",
        classification: "RESEARCH_OBSERVE",
        action: "ENTRY",
        opportunity_status: "NEW",
        execution_status: "VIRTUAL_FILLED",
        deployment_id: 1,
        strategy_name_zh: "趋势增强策略",
      },
    ];
    const stats = deriveOverviewStats({
      items: rows,
      formal_active_count: 42,
      research_active_count: 40,
    });
    expect(stats).not.toBeNull();
    expect(stats!.formalActive).toBe(42);
    expect(stats!.researchActive).toBe(40);
    expect(stats!.formalNew).toBe(1);
    expect(stats!.researchNew).toBe(1);
    expect(stats!.riskActive).toBe(1);
    expect(stats!.guardianBlocked).toBe(1);
    expect(stats!.truncated).toBe(false);

    const many = Array.from({ length: SIGNAL_LEDGER_LIMIT }, (_, i) => ({
      signal_uid: `s${i}`,
      classification: "FORMAL",
      action: "ENTRY",
      opportunity_status: "NEW",
    }));
    const capped = deriveOverviewStats({ items: many, formal_active_count: 42 });
    expect(capped!.truncated).toBe(true);
    expect(capped!.formalNew).toBeNull();
    expect(capped!.riskActive).toBeNull();
    expect(capped!.formalActive).toBe(42);
    expect(deriveOverviewStats(undefined)).toBeNull();
  });

  it("过期信号不再显示为有效期内，统计与列表使用同一服务端生效状态", () => {
    const rows = [
      {
        signal_uid: "formal-active",
        classification: "FORMAL",
        action: "ENTRY",
        opportunity_status: "ACTIVE",
        execution_status: "VIRTUAL_PENDING",
      },
      {
        signal_uid: "formal-new",
        classification: "FORMAL",
        action: "ENTRY",
        opportunity_status: "NEW",
        execution_status: "VIRTUAL_PENDING",
      },
      {
        signal_uid: "formal-stale",
        classification: "FORMAL",
        action: "ENTRY",
        opportunity_status: "EXPIRED",
        execution_status: "NOT_REQUESTED",
      },
      {
        signal_uid: "research-new",
        classification: "RESEARCH_OBSERVE",
        action: "ENTRY",
        opportunity_status: "NEW",
        execution_status: "NOT_REQUESTED",
      },
    ];
    const stats = deriveOverviewStats({
      items: rows,
      formal_active_count: 2,
      research_active_count: 1,
    });

    expect(stats).toMatchObject({
      formalActive: 2,
      researchActive: 1,
      formalNew: 1,
      researchNew: 1,
    });
    expect(rows.map((row) => labelOpportunityStatusShortZh(row.opportunity_status).label)).toEqual([
      "有效期内",
      "新触发",
      "已过期",
      "新触发",
    ]);
  });

  it("方向筛选与来源策略下拉都基于真实字段，未知字段不造选项", () => {
    const rows = [
      { signal_uid: "a", action: "ENTRY", deployment_id: 3, strategy_name_zh: "行业轮动策略" },
      { signal_uid: "b", action: "RISK_STOP", deployment_id: 1, strategy_name_zh: "波动率风控策略" },
      { signal_uid: "c", action: "EXIT", deployment_id: 3, strategy_name_zh: "行业轮动策略" },
      { signal_uid: "d", action: null, deployment_id: null, strategy_name_zh: null },
    ];
    expect(filterSignalsByDirection(rows, "ALL")).toHaveLength(4);
    expect(filterSignalsByDirection(rows, "RISK").map((r) => r.signal_uid)).toEqual(["b"]);
    expect(filterSignalsByDirection(rows, "EXIT").map((r) => r.signal_uid)).toEqual(["c"]);
    expect(filterSignalsByDirection(rows, "LONG").map((r) => r.signal_uid)).toEqual(["a"]);
    expect(filterSignalsByDirection(null, "LONG")).toEqual([]);

    expect(deriveStrategyOptions(rows)).toEqual([
      { id: 1, label: "波动率风控策略" },
      { id: 3, label: "行业轮动策略" },
    ]);
    expect(deriveStrategyOptions(undefined)).toEqual([]);
  });

  it("分页边界：页码夹在 1..总页数，空列表按 1 页处理", () => {
    expect(totalPagesFor(0, 10)).toBe(1);
    expect(totalPagesFor(80, 10)).toBe(8);
    expect(totalPagesFor(81, 10)).toBe(9);
    expect(clampPage(5, 10, 80)).toBe(5);
    expect(clampPage(99, 10, 80)).toBe(8);
    expect(clampPage(0, 10, 80)).toBe(1);
    expect(clampPage(Number.NaN, 10, 80)).toBe(1);
    expect(SIGNAL_PAGE_SIZES).toEqual([10, 20, 50]);
    expect(SIGNAL_DETAIL_INTERVALS.map((item) => item.id)).toEqual(["1d", "1wk", "1mo"]);
  });
});
