import { describe, expect, it, vi } from "vitest";
import {
  SHORTCUT_CHEATSHEET_GROUPS,
  createKeyboardRegistry,
  eventToCombo,
  isEditableEventTarget,
  isImeComposing,
  normalizeCombo,
} from "@/lib/keyboardRegistry";

describe("keyboardRegistry — zero-conflict desktop shortcut routing", () => {
  it("normalizes modifier aliases and event combinations deterministically", () => {
    expect(normalizeCombo("Cmd+K")).toBe("mod+k");
    expect(normalizeCombo("Ctrl+k")).toBe("mod+k");
    expect(normalizeCombo("ESC")).toBe("escape");
    expect(normalizeCombo("CmdOrCtrl+\\")).toBe("mod+\\");
    expect(eventToCombo({ key: "k", metaKey: true })).toBe("mod+k");
    expect(eventToCombo({ key: "K", ctrlKey: true })).toBe("mod+k");
    expect(eventToCombo({ key: "?", shiftKey: true })).toBe("?");
    expect(eventToCombo({ key: "ArrowLeft" })).toBe("arrowleft");
  });

  it("rejects duplicate bindings within the same scope", () => {
    const reg = createKeyboardRegistry();
    reg.register({
      id: "first",
      combo: "mod+k",
      scope: "global",
      description: "First",
      handler: () => {},
    });
    expect(() =>
      reg.register({
        id: "second",
        combo: "Ctrl+K",
        scope: "global",
        description: "Conflict",
        handler: () => {},
      }),
    ).toThrow(/conflict/i);
  });

  it("skips non-input-allowed shortcuts inside editable inputs and contentEditable elements", () => {
    const reg = createKeyboardRegistry();
    const slashHandler = vi.fn();
    const modKHandler = vi.fn();
    const rHandler = vi.fn();

    reg.register({ id: "slash", combo: "/", scope: "global", description: "Search", handler: slashHandler });
    reg.register({
      id: "mod-k",
      combo: "mod+k",
      scope: "global",
      description: "Palette",
      allowInInput: true,
      handler: modKHandler,
    });
    reg.register({ id: "replay", combo: "r", scope: "research", description: "Replay", handler: rHandler });

    expect(isEditableEventTarget({ tagName: "INPUT" })).toBe(true);
    expect(isEditableEventTarget({ tagName: "TEXTAREA" })).toBe(true);
    expect(isEditableEventTarget({ tagName: "SELECT" })).toBe(true);
    expect(isEditableEventTarget({ tagName: "DIV", isContentEditable: true })).toBe(true);
    expect(isEditableEventTarget({ tagName: "BUTTON" })).toBe(false);

    // Inside <input>, `/` and `r` must NOT fire, while `⌘K` (allowInInput: true) MUST fire
    expect(reg.dispatch({ key: "/", target: { tagName: "INPUT" } }, "today")).toBe(false);
    expect(reg.dispatch({ key: "r", target: { tagName: "TEXTAREA" } }, "research")).toBe(false);
    expect(slashHandler).not.toHaveBeenCalled();
    expect(rHandler).not.toHaveBeenCalled();

    const preventDefault = vi.fn();
    expect(reg.dispatch({ key: "k", metaKey: true, target: { tagName: "INPUT" }, preventDefault }, "today")).toBe(true);
    expect(modKHandler).toHaveBeenCalledTimes(1);
    expect(preventDefault).toHaveBeenCalledTimes(1);
  });

  it("never fires shortcuts during IME composition", () => {
    const reg = createKeyboardRegistry();
    const handler = vi.fn();
    reg.register({ id: "mod-k", combo: "mod+k", scope: "global", description: "Palette", allowInInput: true, handler });

    expect(isImeComposing({ key: "k", isComposing: true })).toBe(true);
    expect(isImeComposing({ key: "Process", keyCode: 229 })).toBe(true);

    expect(reg.dispatch({ key: "k", metaKey: true, isComposing: true }, "today")).toBe(false);
    expect(reg.dispatch({ key: "k", metaKey: true, keyCode: 229 }, "today")).toBe(false);
    expect(handler).not.toHaveBeenCalled();
  });

  it("enforces workspace scoping and dynamic when() predicates (Replay arrows)", () => {
    const reg = createKeyboardRegistry();
    let replayActive = false;
    const stepBack = vi.fn();
    const tf1d = vi.fn();

    reg.register({ id: "tf-4", combo: "4", scope: "research", description: "1d", handler: tf1d });
    reg.register({
      id: "replay-back",
      combo: "arrowleft",
      scope: "research",
      description: "Step back",
      when: () => replayActive,
      handler: stepBack,
    });

    // Does not fire on `today` workspace
    expect(reg.dispatch({ key: "4" }, "today")).toBe(false);
    expect(tf1d).not.toHaveBeenCalled();

    // Fires on `research` workspace
    expect(reg.dispatch({ key: "4" }, "research")).toBe(true);
    expect(tf1d).toHaveBeenCalledTimes(1);

    // ArrowLeft blocked until replayActive === true
    expect(reg.dispatch({ key: "ArrowLeft" }, "research")).toBe(false);
    replayActive = true;
    expect(reg.dispatch({ key: "ArrowLeft" }, "research")).toBe(true);
    expect(stepBack).toHaveBeenCalledTimes(1);
  });

  it("publishes non-empty cheatsheet documentation groups", () => {
    expect(SHORTCUT_CHEATSHEET_GROUPS.length).toBeGreaterThanOrEqual(2);
    expect(SHORTCUT_CHEATSHEET_GROUPS.flatMap((g) => g.items).length).toBeGreaterThanOrEqual(10);
  });
});
