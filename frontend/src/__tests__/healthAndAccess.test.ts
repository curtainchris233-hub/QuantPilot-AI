import { describe, expect, it } from "vitest";
import type { SystemHealth } from "../lib/api";
import {
  classifyHealthStatus,
  isConfirmedHealthyStatus,
  isHealthyProbeStatus,
  normalizeProbeStatus,
} from "../lib/healthPresentation";
import {
  closedAccessCapabilities,
  resolveAccessCapabilities,
} from "../lib/accessCapabilities";
import { deriveHealthStatus } from "../lib/healthStatus";

function subsystem(status: string) {
  return { status };
}

function healthyV2() {
  return {
    auth: subsystem("OK"),
    local_engine: subsystem("OK"),
    data_feeds: subsystem("OK"),
    cloud_api: subsystem("OK"),
    background_scan: subsystem("OK"),
    daily_report_scheduler: subsystem("OK"),
    notification_channels: subsystem("OK"),
    broker_execution: subsystem("OK"),
    database: subsystem("OK"),
  };
}

function health(overrides: Record<string, unknown> = {}): SystemHealth {
  return {
    app_name: "QuantPilot",
    version: "test",
    environment: "test",
    database_connected: true,
    cache_type: "memory",
    status: "HEALTHY",
    checked_at: "2026-12-05T00:00:00Z",
    subsystems_v2: healthyV2(),
    ...overrides,
  } as unknown as SystemHealth;
}

describe("health presentation never treats readiness or roles as healthy", () => {
  it("keeps READY, ACTIVE and ADMIN semantically separate from OK", () => {
    expect(classifyHealthStatus("READY")).toMatchObject({ kind: "ready", tone: "neutral" });
    expect(classifyHealthStatus("ACTIVE")).toMatchObject({ kind: "active", tone: "neutral" });
    expect(classifyHealthStatus("ADMIN")).toMatchObject({ kind: "role", tone: "neutral" });
    expect(classifyHealthStatus("OK")).toMatchObject({ kind: "ok", tone: "positive" });
    expect(isConfirmedHealthyStatus("READY")).toBe(false);
    expect(isConfirmedHealthyStatus("ACTIVE")).toBe(false);
    expect(isConfirmedHealthyStatus("ADMIN")).toBe(false);
  });

  it("does not mark missing or partial health payloads as normal", () => {
    const base = health();
    expect(
      deriveHealthStatus(null, 0, false, null, false),
    ).toMatchObject({ state: "checking" });
    expect(
      deriveHealthStatus(base, 1, false, null, false),
    ).toMatchObject({ state: "stale" });
    expect(
      deriveHealthStatus(base, 2, false, null, false),
    ).toMatchObject({ state: "offline" });
    expect(
      deriveHealthStatus({ ...base, status: "STALE" }, 0, false, null, false),
    ).toMatchObject({ state: "stale" });
    expect(
      deriveHealthStatus({ ...base, status: "OFFLINE" }, 0, false, null, false),
    ).toMatchObject({ state: "offline" });
    expect(
      deriveHealthStatus({ ...base, status: "DEGRADED" }, 0, false, null, false),
    ).toMatchObject({ state: "degraded" });
    expect(
      deriveHealthStatus({ ...base, status: "READY" }, 0, false, null, false),
    ).toMatchObject({ state: "unknown" });

    const missingDatabase = health();
    delete (missingDatabase as unknown as Record<string, unknown>).database_connected;
    expect(
      deriveHealthStatus(missingDatabase, 0, false, null, false),
    ).toMatchObject({ state: "unknown" });

    expect(
      deriveHealthStatus(health({ database_connected: false }), 0, false, null, false),
    ).toMatchObject({ state: "degraded" });
    expect(
      deriveHealthStatus(
        health({
          environment: "cloud_public_showcase",
          database_connected: false,
          status: "DEGRADED",
          subsystems_v2: {
            ...healthyV2(),
            database: subsystem("NOT_CONNECTED"),
          },
        }),
        0,
        false,
        null,
        false,
      ),
    ).toMatchObject({ state: "restricted", label: "公开快照模式" });
    expect(
      deriveHealthStatus(health({ subsystems_v2: undefined }), 0, false, null, false),
    ).toMatchObject({ state: "unknown" });

    const missingCritical = healthyV2() as Record<string, unknown>;
    delete missingCritical.data_feeds;
    expect(
      deriveHealthStatus(
        health({ subsystems_v2: missingCritical }),
        0,
        false,
        null,
        false,
      ),
    ).toMatchObject({ state: "unknown" });

    const optionalDegraded = healthyV2();
    optionalDegraded.notification_channels = subsystem("DEGRADED");
    expect(
      deriveHealthStatus(
        health({ subsystems_v2: optionalDegraded }),
        0,
        false,
        null,
        false,
      ),
    ).toMatchObject({ state: "degraded" });
  });

  it("returns ok only when overall health and every required status are explicitly healthy", () => {
    const result = deriveHealthStatus(health(), 0, false, null, false);
    expect(result.state).toBe("ok");
    expect(deriveHealthStatus(health(), 0, true, null, false).state).toBe("restricted");
    expect(deriveHealthStatus(health(), 0, false, null, true).state).toBe("offline");
  });
});

describe("reachability probes accept only explicitly healthy statuses", () => {
  it("normalizes strings but does not broaden the healthy set", () => {
    expect(normalizeProbeStatus(" reachable ")).toBe("REACHABLE");
    expect(normalizeProbeStatus("ok")).toBe("OK");
    expect(normalizeProbeStatus(undefined)).toBe("");
    expect(normalizeProbeStatus(200)).toBe("");

    expect(isHealthyProbeStatus("REACHABLE")).toBe(true);
    expect(isHealthyProbeStatus(" ok ")).toBe(true);
    expect(isHealthyProbeStatus("HEALTHY")).toBe(false);
    expect(isHealthyProbeStatus("READY")).toBe(false);
    expect(isHealthyProbeStatus("DEGRADED")).toBe(false);
    expect(isHealthyProbeStatus("UNAVAILABLE")).toBe(false);
    expect(isHealthyProbeStatus("")).toBe(false);
    expect(isHealthyProbeStatus(null)).toBe(false);
    expect(isHealthyProbeStatus(200)).toBe(false);
  });
});

describe("access capabilities are independent and fail closed", () => {
  it("does not infer live or paper management from an admin role", () => {
    const caps = resolveAccessCapabilities(null, {
      role: "admin",
      authenticated: true,
    });
    expect(caps).toMatchObject({
      canManageCloud: false,
      canManagePaperAccount: false,
      liveChannelEnabled: false,
      canExecuteLive: false,
      canSubmitLiveOrder: false,
      requiresSecondConfirmation: true,
    });
    expect(closedAccessCapabilities().canExecuteLive).toBe(false);
  });

  it("requires every explicitly reported live gate", () => {
    expect(
      resolveAccessCapabilities({
        live_channel_enabled: true,
        can_submit_live_order: true,
      }),
    ).toMatchObject({
      liveChannelEnabled: true,
      canSubmitLiveOrder: true,
      canExecuteLive: false,
    });

    expect(
      resolveAccessCapabilities({
        live_channel_enabled: true,
        can_submit_live_order: true,
        can_execute_live: true,
      }),
    ).toMatchObject({
      liveChannelEnabled: true,
      canSubmitLiveOrder: true,
      canExecuteLive: true,
    });
  });

  it("keeps cloud and paper management separate from live permissions", () => {
    const caps = resolveAccessCapabilities({
      can_manage_cloud: true,
      can_manage_paper_account: true,
      live_channel_enabled: false,
      can_submit_live_order: false,
      can_execute_live: false,
      requires_second_confirmation: false,
      live_restriction_reason: "KILL_SWITCH_ACTIVE",
    });
    expect(caps.canManageCloud).toBe(true);
    expect(caps.canManagePaperAccount).toBe(true);
    expect(caps.canExecuteLive).toBe(false);
    expect(caps.requiresSecondConfirmation).toBe(false);
    expect(caps.liveRestrictionReason).toBe("KILL_SWITCH_ACTIVE");
  });
});
