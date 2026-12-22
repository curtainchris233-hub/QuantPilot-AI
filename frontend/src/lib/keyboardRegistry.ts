/**
 * QuantPilot AI 2.0 — Zero-Conflict Global Keyboard Registry
 *
 * Manages every desktop shortcut (`⌘K`/`/`, `⌘1–6`, `⌘\`, `⌘[`, `⌘]`, `⌘⇧T`, `⌘W`, `1–5`,
 * `R`, `←/→`, `F`, `?`, `ESC`, `⌘,`) with strict scope guards, editable-field
 * skipping, IME composition protection, and duplicate-binding detection.
 */

import type { WorkspaceId } from "./router";

export type ShortcutScope = "global" | WorkspaceId;

export interface KeyboardEventLike {
  readonly key: string;
  readonly metaKey?: boolean;
  readonly ctrlKey?: boolean;
  readonly altKey?: boolean;
  readonly shiftKey?: boolean;
  readonly isComposing?: boolean;
  readonly keyCode?: number;
  readonly defaultPrevented?: boolean;
  readonly target?: EventTarget | {
    tagName?: string;
    isContentEditable?: boolean;
    getAttribute?: (name: string) => string | null;
  } | null;
  preventDefault?: () => void;
}

export interface ShortcutBinding {
  readonly id: string;
  /** Canonical combo such as `mod+k`, `mod+1`, `mod+\\`, `mod+[`, `mod+]`, `/`, `?`, `escape`, `1`, `r`, `f`, `arrowleft`, `arrowright`. */
  readonly combo: string;
  readonly scope: ShortcutScope;
  readonly description: string;
  /** If true, fires even when focus is inside an input/textarea/select (e.g. `mod+k`, `escape`). */
  readonly allowInInput?: boolean;
  /** Optional predicate (e.g. only when Replay mode is active for ArrowLeft/ArrowRight). */
  readonly when?: () => boolean;
  readonly handler: (event: KeyboardEventLike) => void;
}

export interface ShortcutGroupDoc {
  readonly group: string;
  readonly items: ReadonlyArray<{
    readonly desc: string;
    readonly keys: readonly string[];
  }>;
}

export function isMacPlatform(): boolean {
  if (typeof navigator === "undefined") return false;
  const { userAgentData, platform, userAgent } = navigator as Navigator & {
    userAgentData?: { platform?: string };
  };
  return /mac/i.test(userAgentData?.platform || platform || userAgent || "");
}

export function formatModShortcut(key: string): string {
  return isMacPlatform() ? `⌘${key.replace(/^Shift\+/, "⇧")}` : `Ctrl+${key}`;
}

export const SHORTCUT_CHEATSHEET_GROUPS: readonly ShortcutGroupDoc[] = Object.freeze([
  {
    group: "全局导航与搜索",
    items: [
      { desc: "打开 / 关闭 Spotlight 搜索与命令面板", keys: [formatModShortcut("K"), "/"] },
      { desc: "切换 6 大工作区（今日 / 证券 / 策略 / 发现 / 复盘 / 设置）", keys: [formatModShortcut("1"), "…", formatModShortcut("6")] },
      { desc: "收起 / 展开左侧导航栏", keys: [formatModShortcut("\\")] },
      { desc: "打开设置与数据源", keys: [formatModShortcut(",")] },
      { desc: "打开键盘快捷键速查", keys: ["?"] },
      { desc: "关闭当前弹层、抽屉、画线模式或退出专注全屏", keys: ["ESC"] },
      { desc: "重新打开最近关闭的研究标签", keys: [formatModShortcut("Shift+T")] },
    ],
  },
  {
    group: "证券研究工作台",
    items: [
      { desc: "切换主图周期（15m / 1h / 4h / 1d / 1w）", keys: ["1", "…", "5"] },
      { desc: "开启 / 退出防前视历史回放模式", keys: ["R"] },
      { desc: "回放模式下逐根后退 / 前进 K 线", keys: ["←", "→"] },
      { desc: "切换 K 线专注全屏模式", keys: ["F"] },
      { desc: "关闭当前未固定研究标签（固定标签受保护）", keys: [formatModShortcut("W")] },
      { desc: "收起 / 展开左侧自选标的栏", keys: [formatModShortcut("[")] },
      { desc: "收起 / 展开右侧深度检视面板", keys: [formatModShortcut("]")] },
    ],
  },
]);

export interface StandardShortcutSpec {
  readonly id: string;
  readonly combo: string;
  readonly scope: ShortcutScope;
  readonly description: string;
  readonly allowInInput?: boolean;
}

/**
 * Canonical desktop shortcut table shared by AppShell and zero-collision unit tests.
 */
export const STANDARD_DESKTOP_SHORTCUTS: readonly StandardShortcutSpec[] = Object.freeze([
  { id: "cmd-palette-mod-k", combo: "mod+k", scope: "global", description: "打开或关闭命令面板", allowInInput: true },
  { id: "cmd-palette-slash", combo: "/", scope: "global", description: "打开命令面板" },
  { id: "sidebar-toggle", combo: "mod+\\", scope: "global", description: "收起或展开侧栏", allowInInput: true },
  { id: "settings-comma", combo: "mod+,", scope: "global", description: "打开设置与数据源", allowInInput: true },
  { id: "ws-switch-1", combo: "mod+1", scope: "global", description: "切换至今日简报", allowInInput: true },
  { id: "ws-switch-2", combo: "mod+2", scope: "global", description: "切换至证券研究", allowInInput: true },
  { id: "ws-switch-3", combo: "mod+3", scope: "global", description: "切换至策略库", allowInInput: true },
  { id: "ws-switch-4", combo: "mod+4", scope: "global", description: "切换至市场发现", allowInInput: true },
  { id: "ws-switch-5", combo: "mod+5", scope: "global", description: "切换至机会与复盘", allowInInput: true },
  { id: "ws-switch-6", combo: "mod+6", scope: "global", description: "切换至设置与数据源", allowInInput: true },
  { id: "reopen-closed-tab", combo: "Mod+Shift+T", scope: "global", description: "重新打开最近关闭的研究标签", allowInInput: true },
  { id: "shortcuts-modal", combo: "?", scope: "global", description: "打开键盘快捷键速查" },
  { id: "escape-dismiss", combo: "escape", scope: "global", description: "关闭当前弹层或退出全屏", allowInInput: true },
  { id: "research-watchlist-toggle", combo: "mod+[", scope: "research", description: "收起或展开左侧自选列表", allowInInput: true },
  { id: "research-inspector-toggle", combo: "mod+]", scope: "research", description: "收起或展开右侧深度检视面板", allowInInput: true },
  { id: "research-close-tab", combo: "mod+w", scope: "research", description: "关闭当前未固定研究标签", allowInInput: true },
  { id: "research-tf-15m", combo: "1", scope: "research", description: "切换周期至 15m" },
  { id: "research-tf-1h", combo: "2", scope: "research", description: "切换周期至 1h" },
  { id: "research-tf-4h", combo: "3", scope: "research", description: "切换周期至 4h" },
  { id: "research-tf-1d", combo: "4", scope: "research", description: "切换周期至 1d" },
  { id: "research-tf-1w", combo: "5", scope: "research", description: "切换周期至 1w" },
  { id: "research-replay-toggle", combo: "r", scope: "research", description: "开启或退出防前视历史回放" },
  { id: "research-fullscreen-toggle", combo: "f", scope: "research", description: "切换 K 线专注全屏模式" },
  { id: "research-replay-step-back", combo: "arrowleft", scope: "research", description: "回放后退一根 K 线" },
  { id: "research-replay-step-forward", combo: "arrowright", scope: "research", description: "回放前进一根 K 线" },
]);

export function normalizeCombo(combo: string): string {
  const parts = combo
    .trim()
    .toLowerCase()
    .split("+")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return "";
  const mods: string[] = [];
  let key = "";
  for (const part of parts) {
    if (part === "mod" || part === "cmd" || part === "meta" || part === "ctrl" || part === "cmdorctrl") {
      if (!mods.includes("mod")) mods.push("mod");
    } else if (part === "shift") {
      if (!mods.includes("shift")) mods.push("shift");
    } else if (part === "alt" || part === "option") {
      if (!mods.includes("alt")) mods.push("alt");
    } else {
      key = part === "esc" ? "escape" : part;
    }
  }
  mods.sort();
  return [...mods, key].filter(Boolean).join("+");
}

export function eventToCombo(event: KeyboardEventLike): string {
  const rawKey = typeof event.key === "string" ? event.key : "";
  if (!rawKey) return "";
  const lower = rawKey.toLowerCase();
  const key = lower === "esc" ? "escape" : lower;

  const mods: string[] = [];
  if (event.metaKey || event.ctrlKey) mods.push("mod");
  if (event.altKey) mods.push("alt");
  // Ignore Shift for standalone shifted punctuation like `?`, while preserving `Mod+Shift+T` and named keys
  const hasPrimaryModifier = Boolean(event.metaKey || event.ctrlKey || event.altKey);
  if (event.shiftKey && key !== "?" && key !== "/" && (key.length > 1 || hasPrimaryModifier)) {
    mods.push("shift");
  }
  mods.sort();
  return [...mods, key].join("+");
}

export function isEditableEventTarget(target: KeyboardEventLike["target"]): boolean {
  if (!target || typeof target !== "object") return false;
  const el = target as {
    tagName?: string;
    isContentEditable?: boolean;
    getAttribute?: (name: string) => string | null;
  };
  if (el.isContentEditable) return true;
  if (typeof el.getAttribute === "function" && el.getAttribute("contenteditable") === "true") {
    return true;
  }
  const tag = typeof el.tagName === "string" ? el.tagName.toLowerCase() : "";
  return tag === "input" || tag === "textarea" || tag === "select";
}

export function isImeComposing(event: KeyboardEventLike): boolean {
  return Boolean(event.isComposing || event.keyCode === 229 || event.key === "Process");
}

export interface KeyboardRegistry {
  register(binding: ShortcutBinding): () => void;
  dispatch(event: KeyboardEventLike, activeWorkspace: WorkspaceId): boolean;
  list(scope?: ShortcutScope): ShortcutBinding[];
  clear(): void;
}

export function createKeyboardRegistry(): KeyboardRegistry {
  const bindings = new Map<string, ShortcutBinding>();

  function slotKey(scope: ShortcutScope, normalizedCombo: string): string {
    return `${scope}::${normalizedCombo}`;
  }

  return {
    register(binding: ShortcutBinding): () => void {
      const normalized = normalizeCombo(binding.combo);
      if (!normalized) {
        throw new Error(`Invalid shortcut combo for binding '${binding.id}'`);
      }
      const key = slotKey(binding.scope, normalized);
      const existing = bindings.get(key);
      if (existing && existing.id !== binding.id) {
        throw new Error(
          `Keyboard shortcut conflict on '${normalized}' in scope '${binding.scope}': '${existing.id}' vs '${binding.id}'`,
        );
      }
      const stored: ShortcutBinding = { ...binding, combo: normalized };
      bindings.set(key, stored);
      return () => {
        const cur = bindings.get(key);
        if (cur && cur.id === binding.id) {
          bindings.delete(key);
        }
      };
    },

    dispatch(event: KeyboardEventLike, activeWorkspace: WorkspaceId): boolean {
      if (event.defaultPrevented) return false;
      if (isImeComposing(event)) return false;

      const combo = eventToCombo(event);
      if (!combo) return false;

      const inEditable = isEditableEventTarget(event.target);

      // Prefer active workspace binding first, then fall back to global binding
      const candidates: Array<ShortcutBinding | undefined> = [
        bindings.get(slotKey(activeWorkspace, combo)),
        bindings.get(slotKey("global", combo)),
      ];

      for (const candidate of candidates) {
        if (!candidate) continue;
        if (inEditable && !candidate.allowInInput) continue;
        if (candidate.when && !candidate.when()) continue;
        event.preventDefault?.();
        candidate.handler(event);
        return true;
      }

      return false;
    },

    list(scope?: ShortcutScope): ShortcutBinding[] {
      const all = Array.from(bindings.values());
      return scope ? all.filter((b) => b.scope === scope) : all;
    },

    clear(): void {
      bindings.clear();
    },
  };
}
