"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useToast } from "@/components/motion";

export type ThemeMode = "light" | "dark";
export type ClarityMode = "glass" | "crisp";
export type MarketColorScheme = "cn" | "us";

export const THEME_KEY = "qp.theme";
export const CLARITY_KEY = "qp.glacierClarity";
export const PRIVACY_KEY = "qp.privacyMask";
export const MARKET_COLORS_KEY = "qp.marketColors";

export type MarketColorPalette = {
  /** Hex color for rising prices / positive returns */
  up: string;
  /** Hex color for falling prices / negative returns */
  down: string;
  /** Soft fill hex for rising badges/zones */
  upSoft: string;
  /** Soft fill hex for falling badges/zones */
  downSoft: string;
  /** Semi-transparent RGBA for rising volume/area fills */
  upAlpha: string;
  /** Semi-transparent RGBA for falling volume/area fills */
  downAlpha: string;
};

export function resolveMarketColorPalette(
  theme: ThemeMode,
  scheme: MarketColorScheme,
): MarketColorPalette {
  const isDark = theme === "dark";
  const red = isDark
    ? { hex: "#F45C70", soft: "#401622", alpha: "rgba(244, 92, 112, 0.34)" }
    : { hex: "#CF304A", soft: "#FDECEF", alpha: "rgba(207, 48, 74, 0.28)" };
  const green = isDark
    ? { hex: "#2CD488", soft: "#0E3628", alpha: "rgba(44, 212, 136, 0.32)" }
    : { hex: "#13834F", soft: "#DFF5EA", alpha: "rgba(19, 131, 79, 0.26)" };
  const up = scheme === "cn" ? red : green;
  const down = scheme === "cn" ? green : red;
  return {
    up: up.hex,
    down: down.hex,
    upSoft: up.soft,
    downSoft: down.soft,
    upAlpha: up.alpha,
    downAlpha: down.alpha,
  };
}

export type PreferencesContextValue = {
  theme: ThemeMode;
  isDark: boolean;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
  clarity: ClarityMode;
  crispMode: boolean;
  setClarity: (next: ClarityMode) => void;
  toggleClarity: () => void;
  privacyMasked: boolean;
  setPrivacyMasked: (masked: boolean) => void;
  togglePrivacy: () => void;
  marketColorScheme: MarketColorScheme;
  setMarketColorScheme: (next: MarketColorScheme) => void;
  toggleMarketColorScheme: () => void;
  marketColors: MarketColorPalette;
};

const DEFAULT_PREFERENCES: PreferencesContextValue = {
  theme: "light",
  isDark: false,
  setTheme: () => {},
  toggleTheme: () => {},
  clarity: "glass",
  crispMode: false,
  setClarity: () => {},
  toggleClarity: () => {},
  privacyMasked: false,
  setPrivacyMasked: () => {},
  togglePrivacy: () => {},
  marketColorScheme: "cn",
  setMarketColorScheme: () => {},
  toggleMarketColorScheme: () => {},
  marketColors: resolveMarketColorPalette("light", "cn"),
};

const PreferencesContext = createContext<PreferencesContextValue>(DEFAULT_PREFERENCES);

function applyDomTheme(mode: ThemeMode) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = mode;
  root.classList.toggle("dark", mode === "dark");
}

function applyDomClarity(mode: ClarityMode) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  if (mode === "crisp") {
    root.setAttribute("data-clarity", "crisp");
  } else {
    root.removeAttribute("data-clarity");
  }
}

function applyDomPrivacy(masked: boolean) {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.privacy = masked ? "masked" : "visible";
}

function applyDomMarketColors(scheme: MarketColorScheme) {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.marketColors = scheme;
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const [theme, setThemeState] = useState<ThemeMode>("light");
  const [clarity, setClarityState] = useState<ClarityMode>("glass");
  const [privacyMasked, setPrivacyState] = useState<boolean>(false);
  const [marketColorScheme, setMarketColorSchemeState] = useState<MarketColorScheme>("cn");

  // Hydrate persisted preferences on mount without SSR mismatch
  useEffect(() => {
    try {
      const savedTheme = window.localStorage.getItem(THEME_KEY);
      const initialTheme: ThemeMode = savedTheme === "dark" ? "dark" : "light";
      setThemeState(initialTheme);
      applyDomTheme(initialTheme);

      const savedClarity = window.localStorage.getItem(CLARITY_KEY);
      const initialClarity: ClarityMode = savedClarity === "crisp" ? "crisp" : "glass";
      setClarityState(initialClarity);
      applyDomClarity(initialClarity);

      const savedPrivacy = window.localStorage.getItem(PRIVACY_KEY);
      const initialMasked = savedPrivacy === "1" || savedPrivacy === "true";
      setPrivacyState(initialMasked);
      applyDomPrivacy(initialMasked);

      const savedMarketColors = window.localStorage.getItem(MARKET_COLORS_KEY);
      const initialMarketColors: MarketColorScheme = savedMarketColors === "us" ? "us" : "cn";
      setMarketColorSchemeState(initialMarketColors);
      applyDomMarketColors(initialMarketColors);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const setTheme = useCallback((next: ThemeMode) => {
    setThemeState(next);
    applyDomTheme(next);
    try {
      window.localStorage.setItem(THEME_KEY, next);
    } catch {
      /* ignore */
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => {
      const next: ThemeMode = prev === "dark" ? "light" : "dark";
      applyDomTheme(next);
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch {
        /* ignore */
      }
      toast({
        tone: "info",
        title: next === "dark" ? "已切换为极地暗夜主题" : "已切回冰川晨光主题",
        description:
          next === "dark"
            ? "深海低眩光配色已同步至卡片、弹窗与全站图表。"
            : "恢复清透冰川浅色界面。",
        durationMs: 2200,
      });
      return next;
    });
  }, [toast]);

  const setClarity = useCallback((next: ClarityMode) => {
    setClarityState(next);
    applyDomClarity(next);
    try {
      window.localStorage.setItem(CLARITY_KEY, next);
    } catch {
      /* ignore */
    }
  }, []);

  const toggleClarity = useCallback(() => {
    setClarityState((prev) => {
      const next: ClarityMode = prev === "crisp" ? "glass" : "crisp";
      applyDomClarity(next);
      try {
        window.localStorage.setItem(CLARITY_KEY, next);
      } catch {
        /* ignore */
      }
      toast({
        tone: "info",
        title: next === "crisp" ? "已切换为高清晰读数模式" : "已切回冰川通透模式",
        description:
          next === "crisp"
            ? "已降低背景半透明感，提升密集金融表格与读数对比度。"
            : "恢复冰川磨砂层次展示。",
        durationMs: 2200,
      });
      return next;
    });
  }, [toast]);

  const setPrivacyMasked = useCallback((masked: boolean) => {
    setPrivacyState(masked);
    applyDomPrivacy(masked);
    try {
      window.localStorage.setItem(PRIVACY_KEY, masked ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, []);

  const togglePrivacy = useCallback(() => {
    setPrivacyState((prev) => {
      const next = !prev;
      applyDomPrivacy(next);
      try {
        window.localStorage.setItem(PRIVACY_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      toast({
        tone: "info",
        title: next ? "已开启金额隐私脱敏（¥••••••）" : "已恢复账户真实金额显示",
        description: next
          ? "账户净值、持仓市值与盈亏金额已隐藏，标的价格与涨跌幅正常展示（快捷键 ⌘+Shift+H）。"
          : "所有组合净值与盈亏金额已恢复可见。",
        durationMs: 2400,
      });
      return next;
    });
  }, [toast]);

  const setMarketColorScheme = useCallback(
    (next: MarketColorScheme) => {
      setMarketColorSchemeState(next);
      applyDomMarketColors(next);
      try {
        window.localStorage.setItem(MARKET_COLORS_KEY, next);
      } catch {
        /* ignore */
      }
      toast({
        tone: "info",
        title: next === "cn" ? "涨跌配色已设为「红涨绿跌」" : "涨跌配色已设为「绿涨红跌」",
        description: "全站涨跌幅、收益与 K 线图已实时同步；系统状态灯仍保持绿健康/红异常。",
        durationMs: 2200,
      });
    },
    [toast],
  );

  const toggleMarketColorScheme = useCallback(() => {
    setMarketColorSchemeState((prev) => {
      const next: MarketColorScheme = prev === "cn" ? "us" : "cn";
      applyDomMarketColors(next);
      try {
        window.localStorage.setItem(MARKET_COLORS_KEY, next);
      } catch {
        /* ignore */
      }
      toast({
        tone: "info",
        title: next === "cn" ? "涨跌配色已切换为「红涨绿跌」" : "涨跌配色已切换为「绿涨红跌」",
        description: "全站涨跌幅与 K 线图已实时更新。",
        durationMs: 2200,
      });
      return next;
    });
  }, [toast]);

  // Global shortcut: Cmd+Shift+H / Ctrl+Shift+H toggles Zen Amount Privacy Masking
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTyping =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (isTyping) return;
      if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "h") {
        e.preventDefault();
        togglePrivacy();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [togglePrivacy]);

  const marketColors = useMemo(
    () => resolveMarketColorPalette(theme, marketColorScheme),
    [theme, marketColorScheme],
  );

  const value = useMemo<PreferencesContextValue>(
    () => ({
      theme,
      isDark: theme === "dark",
      setTheme,
      toggleTheme,
      clarity,
      crispMode: clarity === "crisp",
      setClarity,
      toggleClarity,
      privacyMasked,
      setPrivacyMasked,
      togglePrivacy,
      marketColorScheme,
      setMarketColorScheme,
      toggleMarketColorScheme,
      marketColors,
    }),
    [
      theme,
      setTheme,
      toggleTheme,
      clarity,
      setClarity,
      toggleClarity,
      privacyMasked,
      setPrivacyMasked,
      togglePrivacy,
      marketColorScheme,
      setMarketColorScheme,
      toggleMarketColorScheme,
      marketColors,
    ],
  );

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}

export function usePreferences(): PreferencesContextValue {
  return useContext(PreferencesContext);
}
