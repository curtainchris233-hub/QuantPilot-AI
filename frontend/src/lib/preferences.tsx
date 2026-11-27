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

export const THEME_KEY = "qp.theme";
export const PRIVACY_KEY = "qp.privacyMask";

export type PreferencesContextValue = {
  theme: ThemeMode;
  isDark: boolean;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
  privacyMasked: boolean;
  setPrivacyMasked: (masked: boolean) => void;
  togglePrivacy: () => void;
};

const DEFAULT_PREFERENCES: PreferencesContextValue = {
  theme: "light",
  isDark: false,
  setTheme: () => {},
  toggleTheme: () => {},
  privacyMasked: false,
  setPrivacyMasked: () => {},
  togglePrivacy: () => {},
};

const PreferencesContext = createContext<PreferencesContextValue>(DEFAULT_PREFERENCES);

function applyDomTheme(mode: ThemeMode) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = mode;
  root.classList.toggle("dark", mode === "dark");
}

function applyDomPrivacy(masked: boolean) {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.privacy = masked ? "masked" : "visible";
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const [theme, setThemeState] = useState<ThemeMode>("light");
  const [privacyMasked, setPrivacyState] = useState<boolean>(false);

  // Hydrate persisted preferences on mount without SSR mismatch
  useEffect(() => {
    try {
      const savedTheme = window.localStorage.getItem(THEME_KEY);
      const initialTheme: ThemeMode = savedTheme === "dark" ? "dark" : "light";
      setThemeState(initialTheme);
      applyDomTheme(initialTheme);

      const savedPrivacy = window.localStorage.getItem(PRIVACY_KEY);
      const initialMasked = savedPrivacy === "1" || savedPrivacy === "true";
      setPrivacyState(initialMasked);
      applyDomPrivacy(initialMasked);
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
        title: next === "dark" ? "已切换为 Glacier Dark 极地暗夜主题" : "已切回 Glacier Light 冰川晨光主题",
        description:
          next === "dark"
            ? "深海冰蓝低眩光护眼配色已同步至 K 线、缠论与订单流图表。"
            : "恢复清透冰川晨光磨砂界面。",
        durationMs: 2400,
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
        title: next ? "已开启禅意金额脱敏（¥••••••）" : "已恢复账户真实金额显示",
        description: next
          ? "账户净值、持仓市值与盈亏金额已隐藏，股票现价与涨跌幅正常展示，可安心截图分享（快捷键 ⌘+Shift+H）。"
          : "所有组合净值与盈亏金额已恢复可见。",
        durationMs: 2600,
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

  const value = useMemo<PreferencesContextValue>(
    () => ({
      theme,
      isDark: theme === "dark",
      setTheme,
      toggleTheme,
      privacyMasked,
      setPrivacyMasked,
      togglePrivacy,
    }),
    [theme, setTheme, toggleTheme, privacyMasked, setPrivacyMasked, togglePrivacy],
  );

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}

export function usePreferences(): PreferencesContextValue {
  return useContext(PreferencesContext);
}
