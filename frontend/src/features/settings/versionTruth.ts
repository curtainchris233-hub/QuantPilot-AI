/**
 * SET-04 前端/后端构建版本一致性（纯函数）。
 * 缺少构建标识时必须显示"无法比对"，不能默认判为一致。
 */

export type VersionConsistencyInput = {
  frontendSha?: string | null;
  backendSha?: string | null;
  backendVersion?: string | null;
  dbSchemaVersion?: string | null;
};

export type VersionConsistency = {
  state: "MATCH" | "MISMATCH" | "UNKNOWN";
  label: string;
  tone: "positive" | "negative" | "neutral" | "caution";
  frontendSha: string | null;
  backendSha: string | null;
  backendVersion: string | null;
  dbSchemaVersion: string | null;
  detail: string;
};

function normalizeSha(value?: string | null): string | null {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const lower = raw.toLowerCase();
  if (lower === "local" || lower === "unknown" || lower === "none") return null;
  return raw.slice(0, 12);
}

export function evaluateVersionConsistency(input: VersionConsistencyInput): VersionConsistency {
  const frontendSha = normalizeSha(input.frontendSha);
  const backendSha = normalizeSha(input.backendSha);
  const backendVersion = String(input.backendVersion ?? "").trim() || null;
  const dbSchemaVersion = String(input.dbSchemaVersion ?? "").trim() || null;
  const base = { frontendSha, backendSha, backendVersion, dbSchemaVersion };
  if (!frontendSha || !backendSha) {
    return {
      ...base,
      state: "UNKNOWN",
      label: "无法比对",
      tone: "caution",
      detail: "前端或后端缺少构建提交标识；此时不能认为前后端版本一致。",
    };
  }
  if (frontendSha === backendSha || backendSha.startsWith(frontendSha) || frontendSha.startsWith(backendSha)) {
    return {
      ...base,
      state: "MATCH",
      label: "版本一致",
      tone: "positive",
      detail: "前端与后端来自同一提交。",
    };
  }
  return {
    ...base,
    state: "MISMATCH",
    label: "版本不一致",
    tone: "negative",
    detail: "前端与后端不是同一提交：新功能或修复可能尚未同时生效，请先核对发布记录。",
  };
}
