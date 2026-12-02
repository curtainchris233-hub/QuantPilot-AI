"use client";

import { useCallback } from "react";
import { useQuery, type QueryKey } from "@tanstack/react-query";
import { ApiError } from "../lib/api";
import { COPY_COMMON } from "../lib/copy";

export type ResourceFreshness = "realtime" | "standard" | "slow";

/** Semantic staleTime tiers aligned with FinTech quote & research lifecycles. */
export const RESOURCE_STALE_MS: Record<ResourceFreshness, number> = {
  realtime: 15_000,
  standard: 45_000,
  slow: 5 * 60_000,
};

export interface UseResourceOptions<T> {
  /** Deterministic TanStack Query cache key (prefer `buildCompositeQueryKey` or `queryKeys.*`). */
  queryKey: QueryKey;
  /** Async fetcher receiving an optional AbortSignal. */
  queryFn: (ctx: { signal?: AbortSignal }) => Promise<T>;
  /** Freshness tier governing staleTime cache reuse across tab/route switches. */
  freshness?: ResourceFreshness;
  /** Disable fetching until prerequisites (e.g. viewerReady, symbol) are resolved. */
  enabled?: boolean;
  /** Optional predicate to distinguish loaded-but-empty responses from populated data. */
  isEmpty?: (data: T) => boolean;
  /** Optional fallback message when a non-ApiError is thrown. */
  errorFallback?: string;
}

export interface UseResourceResult<T> {
  data: T | undefined;
  /** True only on initial load before cached or fresh data is available. */
  loading: boolean;
  /** True during background revalidation or manual refresh when stale data is already visible. */
  refreshing: boolean;
  error: Error | null;
  errorMessage: string | null;
  isEmpty: boolean;
  refetch: () => Promise<T | undefined>;
}

/**
 * Unified typed data-fetching hook built on TanStack Query.
 * Eliminates repeated `useState + useEffect` boilerplate, deduplicates concurrent
 * requests, and preserves cached data smoothly across tab and route switches.
 */
export function useResource<T>({
  queryKey,
  queryFn,
  freshness = "standard",
  enabled = true,
  isEmpty: isEmptyCheck,
  errorFallback = COPY_COMMON.networkErrorTitle,
}: UseResourceOptions<T>): UseResourceResult<T> {
  const query = useQuery<T, Error>({
    queryKey,
    queryFn: ({ signal }) => queryFn({ signal }),
    staleTime: RESOURCE_STALE_MS[freshness],
    enabled,
  });

  const refresh = useCallback(async () => {
    const res = await query.refetch();
    return res.data;
  }, [query]);

  const errorMessage = query.error
    ? query.error instanceof ApiError
      ? query.error.message
      : query.error.message || errorFallback
    : null;

  const isEmpty =
    !query.isPending &&
    !query.error &&
    query.data !== undefined &&
    (isEmptyCheck ? isEmptyCheck(query.data) : false);

  return {
    data: query.data,
    loading: query.isPending && query.data === undefined,
    refreshing: query.isFetching && query.data !== undefined,
    error: query.error ?? null,
    errorMessage,
    isEmpty,
    refetch: refresh,
  };
}
