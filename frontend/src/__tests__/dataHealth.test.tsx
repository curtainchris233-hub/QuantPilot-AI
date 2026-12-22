import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import { DataHealthTable } from "@/components/DataHealthPanel";
import {
  fetchDataHealth,
  fetchDataHealthSummary,
  type V2DatasetHealth,
  type V2DataHealthResponse,
  type V2DataHealthSummaryResponse,
} from "@/lib/dataHealth";
import { resetApiOriginCache } from "@/lib/apiV2";

const report: V2DatasetHealth = {
  dataset_id: "sec_xbrl_pit", label_zh: "美股财报", semantics: "report_period",
  status: "missing", as_of: null, expected_as_of: "2025-03-31", lag_units: null,
  symbol_count: 0, row_count: 0, reason_zh: "缺少可核验的报告期。",
};
const summary: V2DataHealthSummaryResponse = {
  overall_status: "missing", summary_zh: "1 项缺失。", computing: false, stale: false,
  last_success_at: "2025-05-19T00:00:00Z", last_error: null, recent_job_summary: null,
  survivorship_coverage_ratio: null, survivorship_warning: true,
  validity_tag: "EXPLORATORY_SURVIVORSHIP_BIASED",
};
const response: V2DataHealthResponse = { ...summary, datasets: [report] };

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiOriginCache();
});

describe("本地数据状态", () => {
  it("沿用接口类型，日期缺失时仍区分报告期和交易日", () => {
    expectTypeOf<V2DatasetHealth["as_of"]>().toEqualTypeOf<string | null>();
    expectTypeOf<V2DatasetHealth["lag_units"]>().toEqualTypeOf<number | null>();
    expectTypeOf<V2DatasetHealth["semantics"]>().toEqualTypeOf<"trade_date" | "report_period">();
    expectTypeOf<V2DataHealthResponse["overall_status"]>().toEqualTypeOf<"ok" | "missing" | "degraded" | "computing">();
    const html = renderToStaticMarkup(<DataHealthTable datasets={response.datasets} />);
    expect(html).toContain("报告期");
    expect(html).toContain("—");
    expect(html).toContain("应有 2025-03-31");
    expect(html).toContain(report.reason_zh);
    expect(html).not.toMatch(/NaN|None|null|1970-/);
  });

  it.each([
    ["ok", "已更新"], ["stale", "滞后"], ["missing", "缺失"], ["computing", "处理中"], ["error", "失败"],
  ] as const)("给 %s 提供可读文字，不依赖颜色", (status, label) => {
    const row: V2DatasetHealth = { ...report, semantics: "trade_date", status, reason_zh: "本机行情" };
    const html = renderToStaticMarkup(<DataHealthTable datasets={[row]} />);
    expect(html).toContain("交易日");
    expect(html).toContain(`>${label}<`);
  });

  it("详情刷新与普通读取共用缓存，计算中和失败结果不会覆盖成功快照", async () => {
    const saved = new Map<string, string>();
    vi.stubGlobal("window", { localStorage: {
      getItem: (key: string) => saved.get(key) ?? null,
      setItem: (key: string, value: string) => saved.set(key, value),
    } });
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json(response))
      .mockResolvedValueOnce(Response.json(summary))
      .mockResolvedValueOnce(Response.json({ ...response, computing: true, datasets: [] }))
      .mockResolvedValueOnce(Response.json({ ...summary, stale: true, last_error: "检查失败" }))
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(new Response("", { status: 503 }));
    vi.stubGlobal("fetch", fetch);
    await fetchDataHealth({ refresh: true });
    await fetchDataHealthSummary();
    expect(fetch.mock.calls[0][0]).toBe("/api/v2/data-health?refresh=true");
    expect(fetch.mock.calls[1][0]).toBe("/api/v2/data-health/summary");
    expect((await fetchDataHealth()).data.computing).toBe(true);
    expect((await fetchDataHealthSummary()).data.last_error).toBeTruthy();
    expect(await fetchDataHealth()).toMatchObject({ data: response, fromCache: true });
    expect(await fetchDataHealthSummary()).toMatchObject({ data: summary, fromCache: true });
    expect(saved.size).toBe(2);
  });
});
