import { openapiClient, getOfflineRequestMode } from "../openapiClient";
import { pageResult, type DefaultedExcept, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type V2ParquetPartitionItem = WithDefaults<"V2ParquetPartitionItem">;

export type V2ParquetStorageSummary = Replace<DefaultedExcept<"V2ParquetStorageSummary", "scanned_at_utc">, {
  partitions: V2ParquetPartitionItem[];
}>;

export type V2SqliteStorageSummary = WithDefaults<"V2SqliteStorageSummary">;

export type V2ProviderCapabilityCard = Schema<"V2ProviderCapabilityCard">;

export type V2DataManagerOverviewResponse = Replace<WithDefaults<"V2DataManagerOverviewResponse">, {
  parquet_storage: V2ParquetStorageSummary | null;
  sqlite_storage: V2SqliteStorageSummary | null;
  tier0_active: V2ProviderCapabilityCard[];
  tier1_prewired: V2ProviderCapabilityCard[];
  provider_contracts: Replace<WithDefaults<"V2ProviderContractsBundle">, {
    tier0_active: V2ProviderCapabilityCard[];
    tier1_prewired: V2ProviderCapabilityCard[];
  }>;
}>;

export type DataBackfillRequest = Schema<"DataBackfillRequest">;

export type V2JobPayloadSummary = Schema<"V2JobPayloadSummary">;

export type V2JobRecord = Replace<WithDefaults<"V2JobRecord", "progress_done" | "progress_total">, {
  payload_summary?: V2JobPayloadSummary | null;
}>;

export type V2DataBackfillJobResponse = V2JobRecord & Required<Pick<Schema<"V2DataBackfillJobResponse">,
  "reused" | "offline_mode" | "network_deferred" | "symbols" | "timeframe"
>>;

export type V2JobListResponse = Replace<WithDefaults<"V2JobListResponse">, {
  items: V2JobRecord[];
}>;

export type V2JobCancelResponse = Schema<"V2JobCancelResponse">;

export function fetchDataManagerOverview(signal?: AbortSignal): PageResult<V2DataManagerOverviewResponse> {
  return pageResult(openapiClient.GET("/api/v2/data-manager/overview", {
    signal,
    shouldPersist: (data) => !data.computing && !data.last_error && !!data.parquet_storage && !!data.sqlite_storage,
  }));
}

export function enqueueBackfill(body: DataBackfillRequest): PageResult<V2DataBackfillJobResponse> {
  return pageResult(openapiClient.POST("/api/v2/data-manager/backfill", {
    body: { offline_mode: getOfflineRequestMode(), ...body },
  }));
}

export function fetchJobs(
  params?: { status?: string; job_type?: string; limit?: number },
  signal?: AbortSignal,
): PageResult<V2JobListResponse> {
  return pageResult(openapiClient.GET("/api/v2/jobs", {
    query: { status: params?.status, job_type: params?.job_type, limit: params?.limit ?? 50 },
    signal,
  }));
}

export function cancelJob(id: string): PageResult<V2JobCancelResponse> {
  return openapiClient.POST("/api/v2/jobs/{job_id}/cancel", {
    path: { job_id: id },
  });
}
