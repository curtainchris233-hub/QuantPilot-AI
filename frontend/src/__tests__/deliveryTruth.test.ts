import { describe, expect, it } from "vitest";
import { resolveDeliveryTruth } from "@/lib/deliveryTruth";

describe("delivery truth", () => {
  it("only marks explicit DELIVERED as delivered", () => {
    const accepted = resolveDeliveryTruth({
      statuses: ["PROVIDER_ACCEPTED"],
      providerMessageId: "provider_42",
    });
    expect(accepted.kind).toBe("PROVIDER_ACCEPTED");
    expect(accepted.accepted).toBe(true);
    expect(accepted.delivered).toBe(false);
    expect(accepted.label).toBe("服务商已受理");

    const delivered = resolveDeliveryTruth({
      statuses: ["DELIVERED"],
      providerMessageId: "provider_42",
    });
    expect(delivered.kind).toBe("DELIVERED");
    expect(delivered.delivered).toBe(true);
    expect(delivered.label).toBe("已送达");
  });

  it("makes failures win over a stale delivery or provider message id", () => {
    const truth = resolveDeliveryTruth({
      statuses: ["DELIVERED", "SENT", "FAILED"],
      providerMessageId: "provider_stale",
      errorDetail: "provider rejected the request",
    });
    expect(truth.kind).toBe("FAILED");
    expect(truth.failed).toBe(true);
    expect(truth.delivered).toBe(false);
    expect(truth.detail).toBe("provider rejected the request");
    expect(truth.providerMessageId).toBe("provider_stale");
  });

  it("does not promote a provider message id without an explicit status", () => {
    const truth = resolveDeliveryTruth({ providerMessageId: "provider_only" });
    expect(truth.kind).toBe("UNVERIFIED");
    expect(truth.accepted).toBe(false);
    expect(truth.delivered).toBe(false);
    expect(truth.detail).toContain("受理号");
  });

  it("keeps legacy or unknown status unverified even with an id", () => {
    for (const status of ["LEGACY_SENT_UNVERIFIED", "LEGACY_SENT", "SENT", "UNKNOWN"]) {
      const truth = resolveDeliveryTruth({
        statuses: [status],
        providerMessageId: "legacy_id",
      });
      expect(truth.kind).toBe("UNVERIFIED");
      expect(truth.accepted).toBe(false);
      expect(truth.delivered).toBe(false);
    }
  });

  it("shows an explicit dedupe result as deduped", () => {
    const byStatus = resolveDeliveryTruth({
      statuses: ["DEDUPED"],
      providerMessageId: "dedupe_id",
    });
    expect(byStatus.kind).toBe("DEDUPED");
    expect(byStatus.label).toBe("已去重");
    expect(byStatus.delivered).toBe(false);

    const byFlag = resolveDeliveryTruth({
      statuses: ["SENT"],
      deduped: true,
    });
    expect(byFlag.kind).toBe("DEDUPED");
  });

  it("keeps a pending queue state ahead of a coarse provider-accepted status", () => {
    const truth = resolveDeliveryTruth({
      statuses: ["PENDING", "PROVIDER_ACCEPTED"],
      providerMessageId: "provider_still_queued",
    });
    expect(truth.kind).toBe("PENDING");
    expect(truth.label).toBe("等待发送");
    expect(truth.accepted).toBe(false);
  });
});
