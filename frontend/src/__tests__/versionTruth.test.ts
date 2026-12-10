import { describe, expect, it } from "vitest";
import { evaluateVersionConsistency } from "../features/settings/versionTruth";

/** SET-04：只有前后端都给出构建提交且一致时才允许显示"版本一致"。 */
describe("前后端构建版本核对", () => {
  it("同一提交（含短/长哈希）判为一致", () => {
    const a = evaluateVersionConsistency({
      frontendSha: "68bac45a1b2c3d",
      backendSha: "68bac45a1b2c3d4e5f6",
      backendVersion: "4.6.0",
      dbSchemaVersion: "4.6.0#68",
    });
    expect(a.state).toBe("MATCH");
    expect(a.tone).toBe("positive");
    expect(a.frontendSha).toBe("68bac45a1b2c");
  });

  it("不同提交判为不一致", () => {
    const v = evaluateVersionConsistency({ frontendSha: "1111111", backendSha: "2222222" });
    expect(v.state).toBe("MISMATCH");
    expect(v.tone).toBe("negative");
    expect(v.detail).toContain("不是同一提交");
  });

  it("缺少构建标识时是未知，不能默认一致", () => {
    for (const input of [
      { frontendSha: null, backendSha: "2222222" },
      { frontendSha: "1111111", backendSha: "local" },
      { frontendSha: "", backendSha: "" },
    ]) {
      const v = evaluateVersionConsistency(input);
      expect(v.state).toBe("UNKNOWN");
      expect(v.tone).not.toBe("positive");
      expect(v.label).toBe("无法比对");
    }
  });

  it("缺少健康数据时仍展示可读的未知说明", () => {
    const v = evaluateVersionConsistency({
      frontendSha: "1111111",
      backendSha: null,
      backendVersion: null,
      dbSchemaVersion: null,
    });
    expect(v.detail).toContain("不能认为前后端版本一致");
  });
});
