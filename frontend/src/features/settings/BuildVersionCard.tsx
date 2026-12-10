"use client";

import { GitCommitHorizontal, ShieldQuestion } from "lucide-react";
import { Badge, Card, CardHeader, Pill } from "@/components/ui";
import type { SystemHealth } from "@/lib/api";
import { evaluateVersionConsistency } from "./versionTruth";

/**
 * SET-04：实际构建版本核对。
 * 只展示可知的事实；缺少构建标识时显示"无法比对"，不默认正常。
 */
export function BuildVersionCard({ health }: { health: SystemHealth | null }) {
  const frontendSha = process.env.NEXT_PUBLIC_BUILD_SHA || null;
  const consistency = evaluateVersionConsistency({
    frontendSha,
    backendSha: health?.build?.backend_git_sha ?? null,
    backendVersion: health?.build?.backend_version ?? health?.version ?? null,
    dbSchemaVersion: health?.build?.db_schema_version ?? null,
  });
  const row = (label: string, value: string | null) => (
    <div className="flex items-start justify-between gap-3 py-0.5 text-micro">
      <span className="shrink-0 text-muted">{label}</span>
      <span className="num min-w-0 break-all text-right font-medium text-ink">{value || "未提供"}</span>
    </div>
  );

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <GitCommitHorizontal className="h-4 w-4 text-accent" aria-hidden />
            <span>构建版本核对</span>
            <Pill tone={consistency.tone}>{consistency.label}</Pill>
          </span>
        }
        description="前端、后端与数据库 schema 的实际版本；缺少构建标识时明确显示无法比对。"
      />
      <div className="space-y-1 border-t border-line px-4 py-3">
        {row("前端构建提交", consistency.frontendSha)}
        {row("后端构建提交", consistency.backendSha)}
        {row("后端版本", consistency.backendVersion)}
        {row("数据库 schema", consistency.dbSchemaVersion)}
        <div className="mt-2 flex items-start gap-1.5 rounded-control bg-panelAlt/60 px-2.5 py-2 text-nano text-muted">
          <ShieldQuestion className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
          <span>{consistency.detail}</span>
        </div>
        {health === null ? (
          <div className="pt-1 text-nano text-caution">
            健康接口未读取成功：后端版本与数据库 schema 均为未知，不代表运行正常。
          </div>
        ) : null}
      </div>
    </Card>
  );
}
