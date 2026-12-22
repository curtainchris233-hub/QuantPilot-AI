import { openapiClient, ApiV2Error } from "../openapiClient";
import { pageResult, type PageResult, type Replace, type Schema, type WithDefaults } from "./types";

export type V2LedgerAuditFinding = Schema<"V2LedgerAuditFinding">;

export type V2RestoreGateResult = WithDefaults<"V2RestoreGateResult", "details">;

export type V2BackupItem = WithDefaults<"V2BackupItem">;

export type V2BackupCreateRequest = Schema<"V2BackupCreateRequest">;

export type V2BackupCreateResponse = WithDefaults<"V2BackupCreateResponse">;

export type V2BackupListResponse = Replace<WithDefaults<"V2BackupListResponse">, {
  backups: V2BackupItem[];
}>;

export type V2RestoreDryRunRequest = Schema<"V2RestoreDryRunRequest">;

export type V2RestoreDryRunResponse = Replace<WithDefaults<
  "V2RestoreDryRunResponse",
  "size_bytes" | "detected_tables" | "audit_summary" | "live_db_touched"
  | "live_execution_locked_off"
>, {
  gates: V2RestoreGateResult[];
  failures: V2LedgerAuditFinding[];
  warnings: V2LedgerAuditFinding[];
}>;

export interface V2RestoreDryRunRejectedDetail {
  code: string;
  message: string;
  report?: V2RestoreDryRunResponse;
}

export function fetchPortfolioBackups(signal?: AbortSignal): PageResult<V2BackupListResponse> {
  return pageResult(openapiClient.GET("/api/v2/portfolio/backups", { signal }));
}

export function createPortfolioBackup(label?: string): PageResult<V2BackupCreateResponse> {
  return pageResult(openapiClient.POST("/api/v2/portfolio/backup/create", {
    body: { label: label?.trim() || "manual" },
  }));
}

/**
 * Runs the 4-gate A34 sandbox restore dry-run without touching the live DB.
 * On HTTP 422 (e.g. `LEDGER_CONSERVATION_FAILED`, `SHA256_MISMATCH`), throws
 * `ApiV2Error` with `status === 422`, `code === detail.code`, and full
 * structured `detail` (`{ code, message, report }`) intact for UI diagnostics.
 */
export function runRestoreDryRun(req: V2RestoreDryRunRequest): PageResult<V2RestoreDryRunResponse> {
  return pageResult(openapiClient.POST("/api/v2/portfolio/backup/restore-dry-run", {
    body: req,
  }));
}

/**
 * Extracts structured HTTP 422 `{ code, message, report }` details from an
 * `ApiV2Error` thrown by `runRestoreDryRun`.
 */
export function extractRestoreDryRunRejection(
  err: unknown,
): V2RestoreDryRunRejectedDetail | null {
  if (!(err instanceof ApiV2Error) || !err.detail || typeof err.detail !== "object") {
    return null;
  }
  const d = err.detail as Record<string, unknown>;
  const code = typeof d.code === "string" ? d.code : err.code || "RESTORE_DRY_RUN_FAILED";
  const message = typeof d.message === "string" ? d.message : err.message;
  const rawReport = d.report;
  const report =
    rawReport && typeof rawReport === "object"
      ? (rawReport as V2RestoreDryRunResponse)
      : undefined;
  return { code, message, report };
}
