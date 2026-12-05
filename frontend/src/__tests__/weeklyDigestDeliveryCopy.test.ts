import { describe, expect, test } from "vitest";
import { describeWeeklyDigestPush } from "@/features/signals/weeklyDigestDeliveryCopy";

describe("weekly digest delivery copy", () => {
  test("provider acceptance is never described as delivered", () => {
    const copy = describeWeeklyDigestPush("2026-W49", {
      sent_count: 2,
      provider_accepted_count: 2,
      delivered_count: 0,
      deduped_count: 0,
      skipped_count: 0,
      failed_count: 0,
    });

    expect(copy.tone).toBe("warn");
    expect(copy.title).toContain("服务商受理");
    expect(copy.title).toContain("尚未确认送达");
    expect(copy.title).not.toContain("已送达");
  });

  test("dedupe is shown as idempotent interception, not delivery", () => {
    const copy = describeWeeklyDigestPush("2026-W49", {
      sent_count: 0,
      provider_accepted_count: 0,
      delivered_count: 0,
      deduped_count: 2,
      skipped_count: 0,
      failed_count: 0,
    });

    expect(copy.tone).toBe("info");
    expect(copy.title).toContain("幂等拦截");
    expect(copy.title).not.toContain("已送达");
  });

  test("only an explicit delivered count gets success tone", () => {
    const copy = describeWeeklyDigestPush("2026-W49", {
      sent_count: 2,
      provider_accepted_count: 1,
      delivered_count: 1,
      deduped_count: 0,
      skipped_count: 0,
      failed_count: 0,
    });

    expect(copy.tone).toBe("success");
    expect(copy.title).toContain("已确认送达 1 个");
    expect(copy.description).toContain("另有 1 个通道仅获服务商受理");
  });
});
