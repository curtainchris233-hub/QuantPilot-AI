"use client";

import { useEffect, useState } from "react";
import { Database, Lock, ShieldAlert, ShieldCheck } from "lucide-react";
import {
  fetchDataSourceCatalog,
  type DataSourceCatalogResponse,
  type DataSourceRegistryEntry,
} from "@/lib/api";
import { Badge, Card, CardHeader, LoadingBlock, Notice, Pill, type PillTone } from "@/components/ui";

function authorizationTone(status: string): PillTone {
  if (status === "VERIFIED_PUBLIC" || status === "LICENSED" || status === "USER_AUTHORIZED") {
    return "positive";
  }
  if (status === "PROHIBITED") {
    return "negative";
  }
  if (status === "LOCAL_PRIVATE") {
    return "accent";
  }
  return "caution";
}

function SourceCard({ source, local = false }: { source: DataSourceRegistryEntry; local?: boolean }) {
  return (
    <div className="space-y-1.5 rounded-subcard border border-line bg-panelSolid p-3">
      <div className="flex items-start justify-between gap-2">
        <span className="font-semibold text-ink">{source.name_zh}</span>
        <Pill tone={local ? "accent" : authorizationTone(source.authorization_status)}>
          {source.access_scope_label_zh || source.authorization_label_zh}
        </Pill>
      </div>
      <p className="text-nano text-inkSoft">{source.plain_summary_zh}</p>
      <div className="flex items-start gap-1.5 rounded-control bg-panelAlt/60 px-2 py-1.5 text-nano text-muted">
        <ShieldAlert className="mt-0.5 h-3 w-3 shrink-0 text-caution" aria-hidden />
        <span>
          {source.public_display_allowed ? "公开展示授权已登记。" : "不可公开展示。"}
          {source.authorization_note_zh ? ` ${source.authorization_note_zh}` : ""}
        </span>
      </div>
      <div className="text-nano text-muted">{source.delay_label_zh}</div>
    </div>
  );
}

export function DataSourceCatalogCard() {
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState<DataSourceCatalogResponse | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchDataSourceCatalog({ signal: ctrl.signal })
      .then((res) => {
        if (!ctrl.signal.aborted) {
          setData(res);
          setLoading(false);
        }
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, []);

  const displayAuthorized = (data?.sources || []).filter((s) => s.public_display_allowed);
  const restrictedSources = (data?.sources || []).filter(
    (s) => !s.public_display_allowed && !["LOCAL_PRIVATE", "UNLICENSED"].includes(s.access_scope),
  );
  const localSources = (data?.sources || []).filter((s) => s.access_scope === "LOCAL_PRIVATE");
  const paidUnlicensed = (data?.sources || []).filter((s) => s.entitlement === "UNAVAILABLE");

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Database className="h-4 w-4 text-accent" aria-hidden />
            <span>数据来源授权透明清单（公开展示 vs 研究受限）</span>
            {data ? (
              <Pill tone={data.counts.display_authorized > 0 ? "positive" : "caution"}>
                公开展示授权 {data.counts.display_authorized} 类
              </Pill>
            ) : null}
          </span>
        }
        description="接口是否连通、是否配置密钥、是否允许生产使用、是否允许公开展示，分开说明，绝不把连通成功写成已授权。"
      />

      {loading ? (
        <div className="border-t border-line p-4">
          <LoadingBlock label="正在加载数据源透明度清单…" rows={3} />
        </div>
      ) : !data ? null : (
        <div className="space-y-4 border-t border-line p-4 text-micro">
          <Notice tone="info" title="我们的透明承诺">
            <div className="flex items-start gap-2">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
              <span>
                {data.honesty_pledge_zh}
                {data.view_scope === "public" ? " 当前为匿名视图，系统不会显示任何用户导入数据。" : " 当前为管理员/本机视图。"}
              </span>
            </div>
          </Notice>

          <div className="space-y-2">
            <div className="text-nano font-semibold text-ink">已登记的公开可展示数据</div>
            {displayAuthorized.length > 0 ? (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {displayAuthorized.map((src) => <SourceCard key={src.source_id} source={src} />)}
              </div>
            ) : (
              <div className="rounded-subcard border border-dashed border-line bg-panelAlt/40 px-3 py-2 text-nano text-muted">
                当前没有远程数据源通过公开展示授权。接口连通或历史调用成功不会被当作授权。
              </div>
            )}
          </div>

          <div className="space-y-2">
            <div className="text-nano font-semibold text-ink">
              研究受限、明确禁止或仅官方外链（不能当作已授权、实时或可直接展示）
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {restrictedSources.map((src) => <SourceCard key={src.source_id} source={src} />)}
            </div>
          </div>

          {localSources.length > 0 ? (
            <div className="space-y-2">
              <div className="text-nano font-semibold text-ink">仅管理员 / 本机可见</div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {localSources.map((src) => <SourceCard key={src.source_id} source={src} local />)}
              </div>
            </div>
          ) : null}

          {/* Honest Unlicensed Paid Sources */}
          <div className="space-y-2">
            <div className="text-nano font-semibold text-ink">暂未接入的付费专业数据（如实留空，绝不伪造）</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {paidUnlicensed.map((src) => (
                <div
                  key={src.source_id}
                  className="space-y-1.5 rounded-subcard border border-line/80 bg-panelAlt/60 p-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-semibold text-ink">{src.name_zh}</span>
                    <Badge tone="neutral">
                      <Lock className="mr-1 inline h-3 w-3" aria-hidden />
                      {src.access_scope_label_zh || "未接入"}
                    </Badge>
                  </div>
                  <p className="text-nano text-muted">{src.plain_summary_zh}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
