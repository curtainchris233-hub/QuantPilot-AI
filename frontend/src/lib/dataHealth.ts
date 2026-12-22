import { requestV2, type ApiResult } from "./apiV2";
import type { components } from "./generated/openapi";

export type V2DatasetHealth = components["schemas"]["V2DatasetHealth"];
export type V2DataHealthResponse = components["schemas"]["V2DataHealthResponse"];
export type V2DataHealthSummaryResponse = components["schemas"]["V2DataHealthSummaryResponse"];

function completedHealth(data: V2DataHealthSummaryResponse): boolean {
  return !!data?.last_success_at && !data.computing && !data.last_error && !data.stale;
}

export function fetchDataHealth(
  params?: { refresh?: boolean },
  signal?: AbortSignal,
): Promise<ApiResult<V2DataHealthResponse>> {
  const path = "/api/v2/data-health";
  return requestV2<V2DataHealthResponse>(params?.refresh ? `${path}?refresh=true` : path, {
    signal,
    cacheKey: path,
    shouldPersist: (data) => completedHealth(data) && Array.isArray(data.datasets),
  });
}

export function fetchDataHealthSummary(signal?: AbortSignal): Promise<ApiResult<V2DataHealthSummaryResponse>> {
  return requestV2<V2DataHealthSummaryResponse>("/api/v2/data-health/summary", {
    signal,
    shouldPersist: completedHealth,
  });
}
