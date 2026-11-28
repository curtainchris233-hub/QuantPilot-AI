import { describe, expect, it } from "vitest";
import {
  buildResolvedDraftPayload,
  computeDraftFieldDiff,
  evaluateReplayOrderLock,
  extractSyncConflictFromError,
  type SyncConflictState,
} from "../lib/syncConflict";

describe("Replay live-order lock & HTTP 409 sync conflict diff helpers (F15, F17)", () => {
  it("hard-locks order intents whenever Replay mode or cutoffIndex is active", () => {
    const byFlag = evaluateReplayOrderLock({
      isReplayActive: true,
      cutoffIndex: null,
      canExecuteLive: true,
      runtimeMode: "cloud_connected",
      accountEnvironment: "PAPER",
    });
    expect(byFlag.locked).toBe(true);
    expect(byFlag.reason).toContain("回放");

    const byCutoff = evaluateReplayOrderLock({
      isReplayActive: false,
      cutoffIndex: 120,
      canExecuteLive: true,
      runtimeMode: "cloud_connected",
      accountEnvironment: "PAPER",
    });
    expect(byCutoff.locked).toBe(true);
  });

  it("blocks LIVE orders in local_research mode while allowing live-chart PAPER simulation", () => {
    const localLive = evaluateReplayOrderLock({
      isReplayActive: false,
      cutoffIndex: null,
      canExecuteLive: false,
      runtimeMode: "local_research",
      accountEnvironment: "LIVE",
    });
    expect(localLive.locked).toBe(true);
    expect(localLive.reason).toContain("local_research");

    const liveChartPaper = evaluateReplayOrderLock({
      isReplayActive: false,
      cutoffIndex: null,
      canExecuteLive: false,
      runtimeMode: "local_research",
      accountEnvironment: "PAPER",
    });
    expect(liveChartPaper.locked).toBe(false);
    expect(liveChartPaper.reason).toBeNull();
  });

  it("extracts HTTP 409 SYNC_VERSION_CONFLICT payloads and computes field-level diffs", () => {
    const conflict = extractSyncConflictFromError({
      status: 409,
      code: "SYNC_VERSION_CONFLICT",
      details: {
        code: "SYNC_VERSION_CONFLICT",
        object_type: "strategy_draft",
        object_id: "draft-chanlun-nvda",
        base_version: 2,
        cloud_version: 3,
        local_draft: { symbol: "NVDA", stop_loss_pct: 5, cooldown_bars: 3, local_note: "tighter stop" },
        cloud_draft: { symbol: "NVDA", stop_loss_pct: 6, cooldown_bars: 3, cloud_tag: "v3-cloud" },
      },
    });

    expect(conflict).not.toBeNull();
    expect(conflict?.cloud_version).toBe(3);

    const rows = computeDraftFieldDiff(conflict?.local_draft, conflict?.cloud_draft);
    const byField = Object.fromEntries(rows.map((r) => [r.field, r.status]));
    expect(byField).toEqual({
      cloud_tag: "cloud_only",
      cooldown_bars: "same",
      local_note: "local_only",
      stop_loss_pct: "changed",
      symbol: "same",
    });
  });

  it("builds deterministic resolved draft payloads for all 3 conflict resolution strategies", () => {
    const conflict: SyncConflictState = {
      code: "SYNC_VERSION_CONFLICT",
      object_type: "strategy_draft",
      object_id: "draft-1",
      base_version: 1,
      cloud_version: 2,
      local_draft: { stop_loss_pct: 4.5, local_only: true },
      cloud_draft: { stop_loss_pct: 6.0, cloud_only: "kept" },
    };

    expect(buildResolvedDraftPayload(conflict, "keep_local")).toEqual({
      base_version: 2,
      payload: { stop_loss_pct: 4.5, local_only: true },
    });

    expect(buildResolvedDraftPayload(conflict, "accept_cloud")).toEqual({
      base_version: 2,
      payload: { stop_loss_pct: 6.0, cloud_only: "kept" },
    });

    expect(buildResolvedDraftPayload(conflict, "merge_local_over_cloud")).toEqual({
      base_version: 2,
      payload: { stop_loss_pct: 4.5, cloud_only: "kept", local_only: true },
    });
  });
});
