"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";

/**
 * Extract the canonical stock ticker directly from a `/stock/<symbol>` pathname.
 *
 * When Cloudflare Workers serves a pre-rendered `/stock/NVDA/index.html` shell for
 * `/stock/SOXL`, Next.js `useParams()` initially hydrates from the static Flight
 * payload (`"NVDA"`). Reading the real browser pathname first guarantees `/stock/SOXL`
 * never flashes or fetches `NVDA` data (QPR-001).
 */
export function extractStockSymbolFromPathname(pathname: string | null | undefined): string {
  if (!pathname) return "";
  const match = pathname.match(/^\/stock\/([^/?#]+)/i);
  if (!match || !match[1]) return "";
  try {
    return decodeURIComponent(match[1]).trim().toUpperCase();
  } catch {
    return match[1].trim().toUpperCase();
  }
}

export function resolveStockRouteSymbol(
  paramsSymbol: string | string[] | undefined,
  pathname?: string | null,
): string {
  const fromPath = extractStockSymbolFromPathname(pathname);
  if (fromPath) return fromPath;
  const raw = Array.isArray(paramsSymbol) ? paramsSymbol[0] : paramsSymbol;
  if (!raw) return "";
  try {
    return decodeURIComponent(raw).trim().toUpperCase();
  } catch {
    return raw.trim().toUpperCase();
  }
}

/**
 * Resolve `/stock/[symbol]` reliably across SSR, client navigation, and Cloudflare static shell fallback.
 */
export function useResolvedStockSymbol(paramsSymbol: string | string[] | undefined): {
  symbol: string;
  ready: boolean;
} {
  const nextPathname = usePathname();
  // Keep initial render identical across SSR static export (/stock/NVDA) and client hydration
  // so Cloudflare's static fallback shell for /stock/<symbol> never triggers React #418 mismatch.
  const [browserPath, setBrowserPath] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sync = () => setBrowserPath(window.location.pathname);
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [nextPathname]);

  const effectivePath = browserPath ?? nextPathname;
  const symbol = browserPath !== null ? resolveStockRouteSymbol(paramsSymbol, effectivePath) : "";
  const ready = browserPath !== null && Boolean(symbol);
  return { symbol, ready };
}
