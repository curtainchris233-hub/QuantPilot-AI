"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchSymbolSearch } from "@/lib/api";
import {
  parseSymbolSearchResponse,
  type GlobalSearchResult,
} from "@/lib/globalSearch";

export const GLOBAL_SEARCH_DEBOUNCE_MS = 250;

export type GlobalSymbolSearchState = {
  items: GlobalSearchResult[];
  loading: boolean;
  debouncing: boolean;
  error: string | null;
  partial: boolean;
  total: number | null;
  warnings: string[];
  retry: () => void;
};

const EMPTY_STATE: Omit<GlobalSymbolSearchState, "retry"> = {
  items: [],
  loading: false,
  debouncing: false,
  error: null,
  partial: false,
  total: null,
  warnings: [],
};

export function useGlobalSymbolSearch(query: string): GlobalSymbolSearchState {
  const [state, setState] = useState<Omit<GlobalSymbolSearchState, "retry">>(EMPTY_STATE);
  const [retryNonce, setRetryNonce] = useState(0);
  const sequenceRef = useRef(0);

  useEffect(() => {
    const trimmed = query.trim();
    const sequence = ++sequenceRef.current;
    if (!trimmed) {
      setState(EMPTY_STATE);
      return;
    }

    const controller = new AbortController();
    setState((prev) => ({
      ...prev,
      items: [],
      loading: false,
      debouncing: true,
      error: null,
      partial: false,
      total: null,
      warnings: [],
    }));

    const timer = window.setTimeout(() => {
      if (sequence !== sequenceRef.current) return;
      setState((prev) => ({ ...prev, loading: true, debouncing: false }));
      void fetchSymbolSearch(trimmed, { signal: controller.signal, limit: 20 })
        .then((raw) => {
          if (sequence !== sequenceRef.current) return;
          const parsed = parseSymbolSearchResponse(raw);
          if (!parsed.recognized) {
            setState({
              items: [],
              loading: false,
              debouncing: false,
              error:
                "搜索服务返回了无法识别的响应格式；空响应不会被当作“没有匹配结果”。",
              partial: false,
              total: null,
              warnings: [],
            });
            return;
          }
          setState({
            items: parsed.items,
            loading: false,
            debouncing: false,
            error: null,
            partial: parsed.partial,
            total: parsed.total,
            warnings: parsed.warnings,
          });
        })
        .catch((err: unknown) => {
          if (sequence !== sequenceRef.current) return;
          const apiErr = err as ApiError;
          if (apiErr?.code === "ABORTED") return;
          const isTimeout = apiErr?.code === "TIMEOUT";
          setState({
            items: [],
            loading: false,
            debouncing: false,
            error: isTimeout
              ? "搜索请求超时，未返回结果。当前不会用本地列表冒充搜索结果。"
              : apiErr?.message || "搜索服务请求失败。",
            partial: false,
            total: null,
            warnings: [],
          });
        });
    }, GLOBAL_SEARCH_DEBOUNCE_MS);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, retryNonce]);

  const retry = useCallback(() => setRetryNonce((value) => value + 1), []);
  return { ...state, retry };
}
