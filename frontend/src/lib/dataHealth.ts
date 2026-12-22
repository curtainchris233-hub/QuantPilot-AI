import { openapiClient, type ApiResult } from "./openapiClient";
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
  return openapiClient.GET(path, {
    query: { refresh: params?.refresh || undefined },
    signal,
    cacheKey: path,
    shouldPersist: (data) => completedHealth(data) && Array.isArray(data.datasets),
  });
}

export function fetchDataHealthSummary(signal?: AbortSignal): Promise<ApiResult<V2DataHealthSummaryResponse>> {
  return openapiClient.GET("/api/v2/data-health/summary", {
    signal,
    shouldPersist: completedHealth,
  });
}
