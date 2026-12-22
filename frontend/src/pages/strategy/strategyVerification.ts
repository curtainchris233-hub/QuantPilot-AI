import {
  ApiV2Error,
  type V2BacktestResponse,
  type V2SpecAuditIssue,
  type V2TwelveStageVerifyResponse,
} from "@/lib/apiV2";

export type PlateauCellTone = "plateau-pos-strong" | "plateau-pos-mild" | "plateau-flat" | "plateau-neg";

export function classifyPlateauCellTone(oosReturnPct: number, oosTradeCount: number): PlateauCellTone {
  if (!Number.isFinite(oosReturnPct) || oosTradeCount <= 0) return "plateau-flat";
  if (oosReturnPct >= 5.0) return "plateau-pos-strong";
  if (oosReturnPct > 0.0) return "plateau-pos-mild";
  if (oosReturnPct === 0.0) return "plateau-flat";
  return "plateau-neg";
}

export function formatPlateauVerdictZh(verdict: string): { label: string; pillClass: string } {
  const code = String(verdict || "").toUpperCase();
  if (code === "ROBUST_PLATEAU") {
    return { label: "稳健高原", pillClass: "status-pill-ok" };
  }
  if (code === "FRAGILE_PEAK") {
    return { label: "脆弱孤峰", pillClass: "status-pill-warn" };
  }
  return { label: "样本外承压", pillClass: "status-pill-err" };
}

export function formatTwelveStageStatusZh(status: string): { label: string; pillClass: string } {
  const code = String(status || "").toUpperCase();
  if (code === "PASS") {
    return { label: "通过", pillClass: "status-pill-ok" };
  }
  if (code === "FAIL") {
    return { label: "未通过", pillClass: "status-pill-err" };
  }
  if (code === "WARN") {
    return { label: "警告", pillClass: "status-pill-warn" };
  }
  return { label: "待前向", pillClass: "status-pill-neutral" };
}

export function summarizeTwelveStageBadge(
  report:
    | Pick<
        V2TwelveStageVerifyResponse,
        "overall_status" | "core_10_passed" | "passed_stages_count" | "total_stages" | "persisted"
      >
    | null
    | undefined,
): { label: string; pillClass: string; sealTag: string } {
  if (!report) {
    return { label: "尚未验证", pillClass: "status-pill-neutral", sealTag: "待运行 S1–S12" };
  }
  const total = report.total_stages || 12;
  const passed = report.passed_stages_count ?? 0;
  const overall = String(report.overall_status || "").toUpperCase();
  const sealTag = report.persisted ? "已密封入库" : "预演未拆封";

  if (overall === "HOLDOUT_CONTAMINATED") {
    return { label: `保留集污染 (${passed}/${total})`, pillClass: "status-pill-err", sealTag };
  }
  if (report.core_10_passed) {
    return {
      label: `S1-10 通过·待前向 (${passed}/${total})`,
      pillClass: "status-pill-ok",
      sealTag,
    };
  }
  if (overall === "REJECTED" || overall === "REJECTED_PREVIEW") {
    return {
      label: `未过核心门禁 (${passed}/${total})`,
      pillClass: "status-pill-err",
      sealTag,
    };
  }
  return {
    label: `阶段检验 ${passed}/${total}`,
    pillClass: "status-pill-warn",
    sealTag,
  };
}

export function formatBacktestErrorZh(err: unknown, symbol: string, interval: string): string {
  const code =
    err instanceof ApiV2Error && err.detail && typeof err.detail === "object"
      ? String((err.detail as Record<string, unknown>).code || "").toUpperCase()
      : "";
  const rawMsg = err instanceof Error ? err.message : String(err || "");

  if (code === "LOCAL_BARS_NOT_FOUND" || /no local parquet bars found/i.test(rawMsg)) {
    return `本机暂无 ${symbol} (${interval}) 已收盘行情，请切换已同步标的（如 NVDA）或在任务中心补齐`;
  }
  if (code === "INSUFFICIENT_CLOSED_BARS" || /at least 30 closed bars/i.test(rawMsg)) {
    return `${symbol} (${interval}) 本地已收盘 K 线不足 30 根，暂无法运行因果回测`;
  }
  if (code === "INVALID_SYMBOL") {
    return `标的代号「${symbol}」格式无效，请输入标准代码（如 NVDA、AAPL）`;
  }
  if (code === "SPEC_AUDIT_FAILED" || code === "SPEC_PARSE_OR_SCHEMA_ERROR") {
    return "策略规则未通过静态编译审计，请检查左侧明细";
  }
  if (code === "INVALID_MARKET_BARS") {
    return `${symbol} 本地行情质量校验未通过，请先在任务中心修复分区`;
  }
  if (code === "UNKNOWN_STRATEGY_ID") {
    return "未识别的策略模板，请重新选择内置策略家族";
  }
  if (/failed to fetch|networkerror|load failed/i.test(rawMsg)) {
    return "无法连接本地量化计算服务，请确认后台服务已启动";
  }
  if (/[\u4e00-\u9fff]/.test(rawMsg) && rawMsg.length <= 72) {
    return rawMsg;
  }
  return `因果回测暂无法完成（${symbol} · ${interval}），请检查本机行情与参数`;
}

/**
 * Computes honest annualized CAGR (%) from a date range `"YYYY-MM-DD..YYYY-MM-DD"` and total net return (%).
 * Returns `null` if span < 60 calendar days (avoids misleading annualization of short windows).
 */
export function computeAnnualizedCagrPct(netReturnPct: number, dateRange: string): number | null {
  if (!Number.isFinite(netReturnPct) || !dateRange.includes("..")) return null;
  const [startRaw, endRaw] = dateRange.split("..");
  const t0 = Date.parse(startRaw.trim().slice(0, 10));
  const t1 = Date.parse(endRaw.trim().slice(0, 10));
  if (!Number.isFinite(t0) || !Number.isFinite(t1) || t1 <= t0) return null;
  const days = (t1 - t0) / 86_400_000;
  if (days < 60) return null;
  const growth = 1 + netReturnPct / 100;
  if (growth <= 0) return -100;
  const cagr = (Math.pow(growth, 365.25 / days) - 1) * 100;
  return Number.isFinite(cagr) ? Number(cagr.toFixed(2)) : null;
}

export interface ValidationViewState {
  readonly ok: boolean;
  readonly snapshotHash?: string | null;
  readonly lifecycleStage?: string;
  readonly formalEligible?: boolean;
  readonly violations: V2SpecAuditIssue[];
  readonly warnings: V2SpecAuditIssue[];
  readonly message?: string;
}

export function parseValidationError(err: unknown): ValidationViewState {
  if (err instanceof ApiV2Error && err.detail && typeof err.detail === "object") {
    const d = err.detail as Record<string, unknown>;
    const violations = Array.isArray(d.violations) ? (d.violations as V2SpecAuditIssue[]) : [];
    const warnings = Array.isArray(d.warnings) ? (d.warnings as V2SpecAuditIssue[]) : [];
    return {
      ok: false,
      lifecycleStage: typeof d.effective_lifecycle_stage === "string" ? d.effective_lifecycle_stage : undefined,
      formalEligible: false,
      violations:
        violations.length > 0
          ? violations
          : [
              {
                code: typeof d.code === "string" ? d.code : "SPEC_AUDIT_FAILED",
                severity: "ERROR",
                field: "spec",
                message: typeof d.message === "string" ? d.message : err.message,
              },
            ],
      warnings,
      message: typeof d.message === "string" ? d.message : err.message,
    };
  }
  const msg = err instanceof Error ? err.message : "规则校验失败";
  return {
    ok: false,
    violations: [{ code: "VALIDATION_ERROR", severity: "ERROR", field: "spec", message: msg }],
    warnings: [],
    message: msg,
  };
}

export interface BacktestBundle {
  readonly primary: V2BacktestResponse;
  readonly secondary4h: V2BacktestResponse | null;
  readonly secondary4hNote: string | null;
  readonly ranAtUtc: string;
}
