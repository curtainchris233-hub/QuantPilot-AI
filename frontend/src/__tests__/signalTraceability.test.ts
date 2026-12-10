import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/**
 * SIG-02：信号详情必须能追溯到策略版本、模拟委托与通知记录；
 * 链接必须指向真实存在的页面，不能编造不支持的查询参数。
 */
describe("信号详情可追溯", () => {
  const src = fs.readFileSync(
    path.resolve(__dirname, "../features/signals/SignalDetailPanel.tsx"),
    "utf-8",
  );

  it("展示信号 ID、策略名称与版本", () => {
    expect(src).toContain("signal.signal_uid");
    expect(src).toContain("signal.strategy_name_zh");
    expect(src).toContain("signal.version_tag");
  });

  it("提供策略、模拟交易、通知记录入口", () => {
    expect(src).toContain('href="/strategy"');
    expect(src).toContain('href="/trading"');
    expect(src).toContain("/settings?tab=notifications");
  });

  it("不编造模拟交易的深链参数", () => {
    expect(src).not.toMatch(/\/trading\?tab=orders/);
  });
});
