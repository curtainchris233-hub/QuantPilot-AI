import { describe, expect, it, vi } from "vitest";
import {
  computeAnchoredVwapSeries,
  computeBarVolumeProfile,
  sliceBarsAtReplayCutoff,
} from "@/components/QuantChartEngine";
import type { V2ResearchBar } from "@/lib/apiV2";
import {
  STANDARD_DESKTOP_SHORTCUTS,
  createKeyboardRegistry,
  eventToCombo,
  normalizeCombo,
} from "@/lib/keyboardRegistry";
import {
  MAX_CLOSED_TABS_STACK,
  closeResearchTabItem,
  normalizeResearchTabs,
  reopenLastClosedResearchTab,
  reorderResearchTabs,
  togglePinResearchTab,
  upsertResearchTab,
  type ResearchTabItem,
} from "@/lib/workbenchContext";

function makeBars(count: number, startDayIso = "2026-03-01"): V2ResearchBar[] {
  const startMs = Date.parse(`${startDayIso}T14:30:00Z`);
  const bars: V2ResearchBar[] = [];
  let px = 100;
  for (let i = 0; i < count; i += 1) {
    const tMs = startMs + i * 86_400_000;
    const dateStr = new Date(tMs).toISOString().slice(0, 10);
    const delta = Math.sin(i * 0.35) * 2.2 + 0.4;
    const open = Number(px.toFixed(4));
    const close = Number(Math.max(5, px + delta).toFixed(4));
    const high = Number((Math.max(open, close) + 1.5).toFixed(4));
    const low = Number((Math.min(open, close) - 1.3).toFixed(4));
    px = close;
    bars.push({
      date: dateStr,
      session_date: dateStr,
      bar_start_utc: `${dateStr}T14:30:00Z`,
      bar_end_utc: `${dateStr}T21:00:00Z`,
      available_at_utc: `${dateStr}T21:00:00Z`,
      open,
      high,
      low,
      close,
      volume: 500_000 + i * 40_000,
    });
  }
  return bars;
}

describe("computeAnchoredVwapSeries — causal prefix-invariance & safety", () => {
  it("computes exact sum(typicalPrice * volume) / sum(volume) from anchorIndex forward and null before anchor", () => {
    const bars: V2ResearchBar[] = [
      { date: "2026-04-01", open: 98, high: 102, low: 96, close: 100, volume: 100 },
      { date: "2026-04-02", open: 100, high: 108, low: 99, close: 105, volume: 200 }, // tp = 104
      { date: "2026-04-03", open: 105, high: 114, low: 102, close: 111, volume: 300 }, // tp = 109
      { date: "2026-04-04", open: 111, high: 120, low: 108, close: 114, volume: 500 }, // tp = 114
    ];

    const avwap = computeAnchoredVwapSeries(bars, 1);
    expect(avwap).toHaveLength(4);
    expect(avwap[0]).toBeNull();
    expect(avwap[1]).toBeCloseTo(104, 10);
    // (104*200 + 109*300) / 500 = (20800 + 32700) / 500 = 107
    expect(avwap[2]).toBeCloseTo(107, 10);
    // (53500 + 114*500) / 1000 = 110.5
    expect(avwap[3]).toBeCloseTo(110.5, 10);
  });

  it("is strictly prefix-invariant: appending future bars NEVER alters earlier AVWAP values", () => {
    const prefixBars = makeBars(25, "2026-01-01");
    const anchorIndex = 5;
    const avwapPrefix = computeAnchoredVwapSeries(prefixBars, anchorIndex);

    // Append extreme future bars with huge volume spikes
    const futureShock: V2ResearchBar[] = [
      {
        date: "2026-02-01",
        available_at_utc: "2026-02-01T21:00:00Z",
        open: 500,
        high: 900,
        low: 450,
        close: 880,
        volume: 999_000_000,
      },
      {
        date: "2026-02-02",
        available_at_utc: "2026-02-02T21:00:00Z",
        open: 880,
        high: 920,
        low: 10,
        close: 12,
        volume: 888_000_000,
      },
    ];
    const avwapExtended = computeAnchoredVwapSeries([...prefixBars, ...futureShock], anchorIndex);

    expect(avwapExtended.length).toBe(prefixBars.length + futureShock.length);
    for (let i = 0; i < prefixBars.length; i += 1) {
      expect(avwapExtended[i]).toBe(avwapPrefix[i]);
    }
  });

  it("safely handles zero-volume, non-finite inputs, empty arrays, and out-of-range anchorIndex", () => {
    expect(computeAnchoredVwapSeries([], 0)).toEqual([]);

    const messyBars: V2ResearchBar[] = [
      { date: "2026-04-01", open: 10, high: 12, low: 9, close: 11, volume: 0 },
      { date: "2026-04-02", open: 11, high: Number.NaN, low: 10, close: 12, volume: 500 },
      { date: "2026-04-03", open: 12, high: 15, low: 12, close: 15, volume: 100 }, // tp = 14
      { date: "2026-04-04", open: 15, high: 18, low: 14, close: 16, volume: 0 }, // carries forward 14
    ];
    const res = computeAnchoredVwapSeries(messyBars, 0);
    expect(res[0]).toBeNull();
    expect(res[1]).toBeNull();
    expect(res[2]).toBeCloseTo(14, 10);
    expect(res[3]).toBeCloseTo(14, 10);

    expect(computeAnchoredVwapSeries(messyBars, 99)).toEqual([null, null, null, null]);
  });
});

describe("computeBarVolumeProfile — BAR_APPROXIMATION tagging, POC/VA bounds & causality", () => {
  it("returns BAR_APPROXIMATION tag, valid POC/VAL/VAH inside [minLow, maxHigh], and normalized ratios", () => {
    const bars = makeBars(40, "2026-02-01");
    // Inject a distinct volume cluster around $110
    bars.push(
      { date: "2026-03-20", open: 109.5, high: 110.5, low: 109.2, close: 110.0, volume: 50_000_000 },
      { date: "2026-03-21", open: 109.8, high: 110.4, low: 109.5, close: 110.1, volume: 50_000_000 },
    );

    const vp = computeBarVolumeProfile(bars, 24);
    expect(vp.approximationTag).toBe("BAR_APPROXIMATION");
    expect(vp.minLow).not.toBeNull();
    expect(vp.maxHigh).not.toBeNull();
    expect(vp.pocPrice).not.toBeNull();
    expect(vp.val).not.toBeNull();
    expect(vp.vah).not.toBeNull();

    expect(vp.pocPrice!).toBeGreaterThanOrEqual(vp.minLow!);
    expect(vp.pocPrice!).toBeLessThanOrEqual(vp.maxHigh!);
    expect(vp.val!).toBeGreaterThanOrEqual(vp.minLow! - 1e-4);
    expect(vp.vah!).toBeLessThanOrEqual(vp.maxHigh! + 1e-4);
    expect(vp.val!).toBeLessThanOrEqual(vp.pocPrice!);
    expect(vp.pocPrice!).toBeLessThanOrEqual(vp.vah!);

    // Heavy volume around $110 must pull POC close to $110
    expect(Math.abs(vp.pocPrice! - 110)).toBeLessThan(2.5);

    expect(vp.buckets).toHaveLength(24);
    const maxRatio = Math.max(...vp.buckets.map((b) => b.ratio));
    expect(maxRatio).toBeCloseTo(1, 10);
    for (const bucket of vp.buckets) {
      expect(bucket.ratio).toBeGreaterThanOrEqual(0);
      expect(bucket.ratio).toBeLessThanOrEqual(1 + 1e-12);
    }
  });

  it("handles empty, single-bar, flat-price, and zero-volume bars gracefully", () => {
    const emptyRes = computeBarVolumeProfile([], 24);
    expect(emptyRes.approximationTag).toBe("BAR_APPROXIMATION");
    expect(emptyRes.pocPrice).toBeNull();
    expect(emptyRes.buckets).toEqual([]);

    const flatBar: V2ResearchBar[] = [
      { date: "2026-05-01", open: 50, high: 50, low: 50, close: 50, volume: 10_000 },
    ];
    const flatRes = computeBarVolumeProfile(flatBar, 24);
    expect(flatRes.approximationTag).toBe("BAR_APPROXIMATION");
    expect(flatRes.pocPrice).toBe(50);
    expect(flatRes.val).toBe(50);
    expect(flatRes.vah).toBe(50);
    expect(flatRes.buckets).toHaveLength(1);
    expect(flatRes.buckets[0].ratio).toBe(1);

    const zeroVolBars: V2ResearchBar[] = [
      { date: "2026-05-01", open: 50, high: 55, low: 48, close: 52, volume: 0 },
      { date: "2026-05-02", open: 52, high: 56, low: 51, close: 54, volume: 0 },
    ];
    const zeroRes = computeBarVolumeProfile(zeroVolBars, 16);
    expect(zeroRes.approximationTag).toBe("BAR_APPROXIMATION");
    expect(zeroRes.pocPrice).toBeNull();
    expect(zeroRes.buckets).toEqual([]);
  });

  it("remains strictly causal when composed with Replay cutoff slicing", () => {
    const bars = makeBars(20, "2026-05-01");
    const cutoff = "2026-05-10T21:00:00Z";
    const beforeFutureMutation = computeBarVolumeProfile(sliceBarsAtReplayCutoff(bars, cutoff), 24);

    // Mutate post-cutoff bars heavily
    const mutated = bars.map((b, idx) =>
      idx >= 12 ? { ...b, high: 999, low: 950, close: 980, volume: 999_999_999 } : b,
    );
    const afterFutureMutation = computeBarVolumeProfile(sliceBarsAtReplayCutoff(mutated, cutoff), 24);

    expect(afterFutureMutation.pocPrice).toBe(beforeFutureMutation.pocPrice);
    expect(afterFutureMutation.vah).toBe(beforeFutureMutation.vah);
    expect(afterFutureMutation.val).toBe(beforeFutureMutation.val);
  });
});

describe("keyboardRegistry — zero collisions after registering Mod+Shift+T", () => {
  it("normalizes and dispatches Mod+Shift+T cleanly without colliding with any desktop shortcut", () => {
    expect(normalizeCombo("Mod+Shift+T")).toBe("mod+shift+t");
    expect(normalizeCombo("Cmd+Shift+t")).toBe("mod+shift+t");
    expect(eventToCombo({ key: "T", metaKey: true, shiftKey: true })).toBe("mod+shift+t");
    expect(eventToCombo({ key: "t", ctrlKey: true, shiftKey: true })).toBe("mod+shift+t");

    const reg = createKeyboardRegistry();
    const reopenSpy = vi.fn();

    // Register every canonical desktop shortcut — must throw 0 conflict errors
    expect(() => {
      for (const spec of STANDARD_DESKTOP_SHORTCUTS) {
        reg.register({
          ...spec,
          handler: spec.id === "reopen-closed-tab" ? reopenSpy : () => {},
        });
      }
    }).not.toThrow();

    expect(reg.list().length).toBe(STANDARD_DESKTOP_SHORTCUTS.length);

    const preventDefault = vi.fn();
    const handled = reg.dispatch(
      { key: "T", metaKey: true, shiftKey: true, preventDefault },
      "research",
    );
    expect(handled).toBe(true);
    expect(reopenSpy).toHaveBeenCalledTimes(1);
    expect(preventDefault).toHaveBeenCalledTimes(1);

    expect(reg.dispatch({ key: "T", ctrlKey: true, shiftKey: true }, "research")).toBe(true);
    expect(reopenSpy).toHaveBeenCalledTimes(2);
  });

  it.each([
    { platform: "macOS", nav: { userAgentData: { platform: "macOS" }, platform: "Win32" }, mod: "⌘", reopen: "⌘⇧T" },
    { platform: "Windows", nav: { platform: "Win32", userAgent: "Macintosh" }, mod: "Ctrl+", reopen: "Ctrl+Shift+T" },
    { platform: "Linux", nav: { platform: "Linux x86_64" }, mod: "Ctrl+", reopen: "Ctrl+Shift+T" },
    { platform: "Mac Electron", nav: { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X)" }, mod: "⌘", reopen: "⌘⇧T" },
    { platform: "SSR", nav: undefined, mod: "Ctrl+", reopen: "Ctrl+Shift+T" },
  ])("formats the shortcut cheatsheet on $platform", async ({ nav, mod, reopen }) => {
    vi.stubGlobal("navigator", nav);
    try {
      vi.resetModules();
      const { SHORTCUT_CHEATSHEET_GROUPS, formatModShortcut } = await import("@/lib/keyboardRegistry");
      const keys = SHORTCUT_CHEATSHEET_GROUPS.flatMap((group) => group.items.flatMap((item) => item.keys));
      expect(keys).toContain(reopen);
      expect(formatModShortcut("Shift+T")).toBe(reopen);
      for (const key of ["K", "1", "6", "W", "[", "]", ",", "\\"]) {
        expect(keys).toContain(mod + key);
      }
    } finally {
      vi.unstubAllGlobals();
      vi.resetModules();
    }
  });
});

describe("Desktop-native research tabs — pinning, reordering, pin-protection & reopenLastClosedTab", () => {
  it("sorts pinned tabs leftmost stably and supports unpinning", () => {
    let tabs: ResearchTabItem[] = [
      { symbol: "NVDA", pinned: false },
      { symbol: "AAPL", pinned: false },
      { symbol: "MSFT", pinned: false },
      { symbol: "0700.HK", pinned: false },
    ];

    tabs = togglePinResearchTab(tabs, "MSFT");
    expect(tabs.map((t) => `${t.symbol}:${t.pinned ? "P" : "U"}`)).toEqual([
      "MSFT:P",
      "NVDA:U",
      "AAPL:U",
      "0700.HK:U",
    ]);

    tabs = togglePinResearchTab(tabs, "0700.HK");
    expect(tabs.map((t) => `${t.symbol}:${t.pinned ? "P" : "U"}`)).toEqual([
      "MSFT:P",
      "0700.HK:P",
      "NVDA:U",
      "AAPL:U",
    ]);

    tabs = togglePinResearchTab(tabs, "MSFT");
    expect(tabs.map((t) => `${t.symbol}:${t.pinned ? "P" : "U"}`)).toEqual([
      "0700.HK:P",
      "MSFT:U",
      "NVDA:U",
      "AAPL:U",
    ]);
  });

  it("reorders tabs smoothly via drag-and-drop while enforcing pinned-leftmost invariant", () => {
    const initial: ResearchTabItem[] = normalizeResearchTabs([
      { symbol: "NVDA", pinned: true },
      { symbol: "AVGO", pinned: true },
      { symbol: "AAPL", pinned: false },
      { symbol: "MSFT", pinned: false },
      { symbol: "META", pinned: false },
    ]);

    // Reorder within unpinned group
    const movedUnpinned = reorderResearchTabs(initial, "META", "AAPL");
    expect(movedUnpinned.map((t) => t.symbol)).toEqual(["NVDA", "AVGO", "META", "AAPL", "MSFT"]);

    // Reorder within pinned group
    const movedPinned = reorderResearchTabs(movedUnpinned, "AVGO", "NVDA");
    expect(movedPinned.map((t) => t.symbol)).toEqual(["AVGO", "NVDA", "META", "AAPL", "MSFT"]);

    // Dragging an unpinned tab onto a pinned tab still keeps pinned tabs leftmost
    const crossGroup = reorderResearchTabs(movedPinned, "MSFT", "AVGO");
    expect(crossGroup.slice(0, 2).every((t) => t.pinned)).toBe(true);
    expect(crossGroup.map((t) => t.symbol)).toEqual(["AVGO", "NVDA", "MSFT", "META", "AAPL"]);
  });

  it("protects pinned tabs from accidental close and restores closed tabs LIFO via reopenLastClosedResearchTab (max 15)", () => {
    let tabs: ResearchTabItem[] = [
      { symbol: "NVDA", pinned: true },
      { symbol: "AAPL", pinned: false },
      { symbol: "MSFT", pinned: false },
    ];
    let closedStack: string[] = [];

    // Pinned tab MUST be protected from accidental ⌘W close
    const blocked = closeResearchTabItem({ tabs, closedStack, activeSymbol: "NVDA" }, "NVDA");
    expect(blocked.closed).toBe(false);
    expect(blocked.blockedByPin).toBe(true);
    expect(blocked.tabs.map((t) => t.symbol)).toEqual(["NVDA", "AAPL", "MSFT"]);

    // Closing unpinned tabs pushes onto closedStack LIFO
    const close1 = closeResearchTabItem({ tabs, closedStack, activeSymbol: "AAPL" }, "AAPL");
    expect(close1.closed).toBe(true);
    expect(close1.nextActiveSymbol).toBe("MSFT");
    expect(close1.closedStack).toEqual(["AAPL"]);
    tabs = close1.tabs;
    closedStack = close1.closedStack;

    const close2 = closeResearchTabItem({ tabs, closedStack, activeSymbol: "MSFT" }, "MSFT");
    expect(close2.closed).toBe(true);
    expect(close2.nextActiveSymbol).toBe("NVDA");
    expect(close2.closedStack).toEqual(["AAPL", "MSFT"]);
    tabs = close2.tabs;
    closedStack = close2.closedStack;

    // Reopen restores MSFT first, then AAPL, then null
    const r1 = reopenLastClosedResearchTab({ tabs, closedStack });
    expect(r1.reopenedSymbol).toBe("MSFT");
    expect(r1.tabs.map((t) => t.symbol)).toEqual(["NVDA", "MSFT"]);
    expect(r1.closedStack).toEqual(["AAPL"]);

    // If user manually reopened AAPL already, reopen skips it cleanly
    const withAapl = upsertResearchTab(r1.tabs, "AAPL");
    const rSkip = reopenLastClosedResearchTab({ tabs: withAapl, closedStack: r1.closedStack });
    expect(rSkip.reopenedSymbol).toBeNull();
    expect(rSkip.closedStack).toEqual([]);

    // Verify closedStack cap at 15
    let stack: string[] = [];
    for (let i = 0; i < 20; i += 1) {
      const sym = `SYM${i}`;
      const res = closeResearchTabItem(
        {
          tabs: [
            { symbol: "NVDA", pinned: true },
            { symbol: sym, pinned: false },
          ],
          closedStack: stack,
          activeSymbol: sym,
        },
        sym,
      );
      stack = res.closedStack;
    }
    expect(stack.length).toBe(MAX_CLOSED_TABS_STACK);
    expect(stack[stack.length - 1]).toBe("SYM19");
    expect(stack[0]).toBe("SYM5");
  });
});
