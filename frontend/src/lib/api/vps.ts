import { openapiClient, ApiV2Error } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";
import type { components } from "../generated/openapi";

export type VpsHeartbeatState = components["schemas"]["VpsHeartbeatState"];

export type V2VpsQuotaLimits = WithDefaults<"V2VpsQuotaLimits">;

export type V2VpsStatusResponse = Replace<DefaultedExcept<
  "V2VpsStatusResponse",
  "available_ram_mb" | "rss_mb" | "heartbeat_age_seconds" | "last_heartbeat_utc"
  | "active_job_id"
>, {
  state: string;
  quota_limits: V2VpsQuotaLimits;
}>;

export type V2VpsWorkloadAdmitRequest = Schema<"V2VpsWorkloadAdmitRequest">;

export type V2VpsAdmissionResponse = Replace<DefaultedExcept<"V2VpsAdmissionResponse", "available_ram_mb">, {
  vps_state: string;
  quota_limits: V2VpsQuotaLimits;
}>;

export interface V2VpsQuotaExceededDetail {
  code: string;
  message: string;
  suggested_target?: string;
  guidance?: string;
  job_type?: string;
  symbol_count?: number;
  lookback_years?: number;
  trial_count?: number;
  estimated_peak_rss_mb?: number;
  available_ram_mb?: number | null;
  vps_state?: string | null;
  reasons?: string[];
  limits?: V2VpsQuotaLimits;
}

export function fetchVpsStatus(signal?: AbortSignal): PageResult<V2VpsStatusResponse> {
  return pageResult(openapiClient.GET("/api/v2/vps/status", { signal }));
}

/**
 * Checks whether a remote workload fits the optional 2c / 2.5 GB VPS quota.
 * On HTTP 422 (`WORKLOAD_EXCEEDS_VPS_QUOTA`), throws `ApiV2Error` preserving
 * `status === 422`, `code`, and full structured quota detail in `err.detail`.
 */
export function admitVpsWorkload(req: V2VpsWorkloadAdmitRequest): PageResult<V2VpsAdmissionResponse> {
  return pageResult(openapiClient.POST("/api/v2/vps/workload/admit", { body: req }));
}

/**
 * Extracts structured HTTP 422 `WORKLOAD_EXCEEDS_VPS_QUOTA` detail from an
 * `ApiV2Error` thrown by `admitVpsWorkload`.
 */
export function extractVpsQuotaRejection(err: unknown): V2VpsQuotaExceededDetail | null {
  if (!(err instanceof ApiV2Error) || !err.detail || typeof err.detail !== "object") {
    return null;
  }
  const d = err.detail as Record<string, unknown>;
  const code = typeof d.code === "string" ? d.code : err.code || "WORKLOAD_EXCEEDS_VPS_QUOTA";
  const message = typeof d.message === "string" ? d.message : err.message;
  return {
    code,
    message,
    suggested_target: typeof d.suggested_target === "string" ? d.suggested_target : undefined,
    guidance: typeof d.guidance === "string" ? d.guidance : undefined,
    job_type: typeof d.job_type === "string" ? d.job_type : undefined,
    symbol_count: typeof d.symbol_count === "number" ? d.symbol_count : undefined,
    lookback_years: typeof d.lookback_years === "number" ? d.lookback_years : undefined,
    trial_count: typeof d.trial_count === "number" ? d.trial_count : undefined,
    estimated_peak_rss_mb:
      typeof d.estimated_peak_rss_mb === "number" ? d.estimated_peak_rss_mb : undefined,
    available_ram_mb:
      typeof d.available_ram_mb === "number" || d.available_ram_mb === null
        ? (d.available_ram_mb as number | null)
        : undefined,
    vps_state:
      typeof d.vps_state === "string" || d.vps_state === null
        ? (d.vps_state as string | null)
        : undefined,
    reasons: Array.isArray(d.reasons)
      ? d.reasons.filter((item): item is string => typeof item === "string")
      : undefined,
    limits:
      d.limits && typeof d.limits === "object" ? (d.limits as V2VpsQuotaLimits) : undefined,
  };
}
