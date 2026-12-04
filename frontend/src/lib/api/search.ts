import { request } from "./core";

export type SymbolSearchApiResponse = unknown;

export function fetchSymbolSearch(
  query: string,
  opts?: { signal?: AbortSignal; limit?: number },
): Promise<SymbolSearchApiResponse> {
  const params = new URLSearchParams({
    q: query.trim(),
    limit: String(opts?.limit ?? 20),
  });
  return request<SymbolSearchApiResponse>(`/api/search?${params.toString()}`, {
    signal: opts?.signal,
    timeoutMs: 4_000,
  });
}
