import { openapiClient } from "../openapiClient";
import type { PageResult, Schema } from "./types";

export function fetchRiskAnalytics(body: Schema<"V2RiskRequest">, signal?: AbortSignal): PageResult<Schema<"V2RiskResponse">> {
  return openapiClient.POST("/api/v2/analytics/risk", { body, signal });
}

export function fetchBreadthAnalytics(body: Schema<"V2BreadthRequest">, signal?: AbortSignal): PageResult<Schema<"V2BreadthResponse">> {
  return openapiClient.POST("/api/v2/analytics/breadth", { body, signal });
}

export function fetchFamaMacBeth(body: Schema<"V2FamaMacBethRequest">, signal?: AbortSignal): PageResult<Schema<"V2FamaMacBethResponse">> {
  return openapiClient.POST("/api/v2/analytics/attribution/fama-macbeth", { body, signal });
}
