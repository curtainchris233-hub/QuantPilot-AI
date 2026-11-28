"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Database, Lock, ShieldCheck } from "lucide-react";
import {
  fetchDataSourceCatalog,
  type DataSourceCatalogResponse,
} from "@/lib/api";
import { Badge, Card, CardHeader, LoadingBlock, Notice, Pill } from "@/components/ui";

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

  const activeSources = (data?.sources || []).filter((s) => s.entitlement !== "UNAVAILABLE");
  const paidUnlicensed = (data?.sources || []).filter((s) => s.entitlement === "UNAVAILABLE");

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Database className="h-4 w-4 text-accent" aria-hidden />
            <span>数据来源说明（免费可用 vs 未接入付费数据）</span>
            {data ? (
              <Pill tone="positive">
                免费已接通 {data.counts.free_active} 类
              </Pill>
            ) : null}
          </span>
        }
        description="把每一项行情、财报和公告从哪来、延迟多久、哪些需要花钱所以没开，明明白白告诉你。"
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
              <span>{data.honesty_pledge_zh}</span>
            </div>
          </Notice>

          {/* Free & Active Sources */}
          <div className="space-y-2">
            <div className="text-nano font-semibold text-ink">现在免费就能直接用的数据（无需额外付费）</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {activeSources.map((src) => (
                <div
                  key={src.source_id}
                  className="space-y-1.5 rounded-subcard border border-line bg-panelSolid p-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-semibold text-ink">{src.name_zh}</span>
                    <Pill tone={src.available ? "positive" : "neutral"}>
                      {src.available ? "可用" : "可选未配"}
                    </Pill>
                  </div>
                  <p className="text-nano text-inkSoft">{src.plain_summary_zh}</p>
                  <div className="flex flex-wrap items-center gap-1 text-[11px] text-muted">
                    <CheckCircle2 className="h-3 w-3 text-positive" aria-hidden />
                    <span>{src.delay_label_zh}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>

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
                      未接入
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
