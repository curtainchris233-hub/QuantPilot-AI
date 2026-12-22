import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RiskAnalyticsCard, RiskAnalyticsPanel } from "@/components/analytics/RiskAnalyticsCard";

describe("日线风险与波动率", () => {
  it("显示独立损失指标和真实历史分位", () => {
    const html = renderToStaticMarkup(
      <RiskAnalyticsCard
        tail={{ confidence: .95, var: .019, cvar: .0278 }}
        drawdown={{ max_drawdown: -.125, ulcer_index: .042 }}
        windows={[{ window: 20, current: .235, current_percentile: 64.5 }]}
      />,
    );
    for (const text of ["VaR 95%", "CVaR 95%", "1.90%", "2.78%", "-12.50%", "4.20%", "23.50%", "64.5%", "<svg"]) {
      expect(html).toContain(text);
    }
    expect(html).not.toMatch(/NaN|Infinity|综合|评分|总分/);
  });

  it("空记录、无效浮点和空分位不生成假值", () => {
    const html = renderToStaticMarkup(
      <RiskAnalyticsCard
        tail={{ confidence: .95, var: null, cvar: null }}
        drawdown={{ max_drawdown: NaN, ulcer_index: Infinity }}
        windows={[{ window: 252, current: null, current_percentile: null }]}
      />,
    );
    expect(html).toContain("数据暂缺");
    expect(html).not.toMatch(/NaN|Infinity|0%|<svg/);
  });

  it("区分真实零值和样本不足", () => {
    const html = renderToStaticMarkup(
      <RiskAnalyticsCard
        drawdown={{ max_drawdown: 0, ulcer_index: 0 }}
        windows={[{ window: 60, current: .12, current_percentile: null }]}
      />,
    );
    expect(html).toContain("0.00%");
    expect(html).toContain("12.00%");
    expect(html).toContain("数据暂缺");
    expect(html).not.toContain("<svg");
  });

  it("初始收起，不挂载查询", () => {
    const html = renderToStaticMarkup(<RiskAnalyticsPanel symbol="NVDA" cutoff={null} />);
    expect(html).toContain("日线风险与波动率");
    expect(html).not.toMatch(/ open=|正在读取|<svg/);
  });
});
