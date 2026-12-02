"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  getLastSymbol,
  isValidNavigableSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";

/**
 * Shared hook synchronizing `?symbol=` URL query param with local last-viewed symbol memory.
 */
export function useSymbolParam(
  routePath: string,
  defaultSymbol = "NVDA",
): {
  symbol: string;
  setSymbol: (next: string, extraParams?: Record<string, string | undefined>) => boolean;
} {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rawQuerySym = searchParams.get("symbol")?.trim() || "";

  const [symbol, setSymbolState] = useState<string>(() =>
    rawQuerySym ? normalizeSymbolInput(rawQuerySym) : defaultSymbol,
  );

  useEffect(() => {
    if (rawQuerySym) {
      const check = isValidNavigableSymbol(rawQuerySym);
      const resolved = check.normalized || normalizeSymbolInput(rawQuerySym);
      if (resolved) {
        setSymbolState(resolved);
        if (check.valid) rememberSymbolGlobal(resolved);
      }
      return;
    }
    const last = getLastSymbol(defaultSymbol);
    if (last) {
      setSymbolState(last);
      rememberSymbolGlobal(last);
    }
  }, [rawQuerySym, defaultSymbol]);

  const setSymbol = useCallback(
    (next: string, extraParams?: Record<string, string | undefined>): boolean => {
      const check = isValidNavigableSymbol(next);
      if (!check.valid || !check.normalized) return false;
      setSymbolState(check.normalized);
      rememberSymbolGlobal(check.normalized);
      const params = new URLSearchParams();
      params.set("symbol", check.normalized);
      if (extraParams) {
        for (const [k, v] of Object.entries(extraParams)) {
          if (v) params.set(k, v);
        }
      }
      router.replace(`${routePath}?${params.toString()}`, { scroll: false });
      return true;
    },
    [routePath, router],
  );

  return { symbol, setSymbol };
}
