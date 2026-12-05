"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Building2,
  ExternalLink,
  Factory,
  FileText,
  Info,
  Scale,
  ShieldAlert,
} from "lucide-react";
import {
  fetchCompanyEvents,
  fetchIndustryKpis,
  fetchShortOtc,
  type CompanyEventsResponse,
  type IndustryKpiResponse,
  type ShortOtcResponse,
} from "@/lib/api";
import {
  Badge,
  Card,
  CardHeader,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
} from "@/components/ui";

type IntelTab = "events" | "kpis" | "short_otc";

export function CompanyIntelligencePanel({ symbol }: { symbol: string }) {
  const [tab, setTab] = useState<IntelTab>("events");
  const [loading, setLoading] = useState(true);
  const [eventsData, setEventsData] = useState<CompanyEventsResponse | null>(null);
  const [kpiData, setKpiData] = useState<IndustryKpiResponse | null>(null);
  const [shortData, setShortData] = useState<ShortOtcResponse | null>(null);

  useEffect(() => {
    const clean = (symbol || "").trim().toUpperCase();
    if (!clean) return;
    const ctrl = new AbortController();
    setLoading(true);
    Promise.allSettled([
      fetchCompanyEvents(clean, { limit: 10, signal: ctrl.signal }),
      fetchIndustryKpis({ symbol: clean }, { signal: ctrl.signal }),
      fetchShortOtc(clean, { signal: ctrl.signal }),
    ]).then(([evRes, kpiRes, shRes]) => {
      if (ctrl.signal.aborted) return;
      setEventsData(evRes.status === "fulfilled" ? evRes.value : null);
      setKpiData(kpiRes.status === "fulfilled" ? kpiRes.value : null);
      setShortData(shRes.status === "fulfilled" ? shRes.value : null);
      setLoading(false);
    });
    return () => ctrl.abort();
  }, [symbol]);

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Building2 className="h-4 w-4 text-accent" aria-hidden />
            <span>公司公告、行业景气与做空真相</span>
            <Pill tone="neutral">{symbol.toUpperCase()}</Pill>
          </span>
        }
        description="官方页面入口始终可用；公告内容与具体数值只在授权允许的视图展示。这里会把“能看链接”和“获准展示数据”分开说清楚。"
        aside={
          <SegmentedTabs
            value={tab}
            onChange={(v) => setTab(v as IntelTab)}
            items={[
              { id: "events" as const, label: "公告与高管买卖" },
              { id: "kpis" as const, label: "行业景气指标" },
              { id: "short_otc" as const, label: "做空与场外说明" },
            ]}
            ariaLabel="公司市场情报标签切换"
          />
        }
      />

      {loading ? (
        <div className="border-t border-line p-4">
          <LoadingBlock label={`正在整理 ${symbol.toUpperCase()} 的官方公告与行业资料…`} rows={3} />
        </div>
      ) : (
        <div className="border-t border-line p-4 text-micro">
          {tab === "events" && eventsData ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-inkSoft">{eventsData.plain_summary_zh}</p>
                <div className="flex flex-wrap gap-1.5">
                  {eventsData.official_links.map((lk) => (
                    <a
                      key={lk.url}
                      href={lk.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="pressable inline-flex items-center gap-1 rounded-pill border border-accent/35 bg-accentSoft/40 px-2.5 py-1 text-nano font-medium text-accentStrong hover:bg-accent hover:text-onAccent"
                    >
                      <span>{lk.label_zh}</span>
                      <ExternalLink className="h-3 w-3" aria-hidden />
                    </a>
                  ))}
                </div>
              </div>

              {eventsData.public_display_allowed === false ? (
                <Notice tone="warn" title="授权状态：未核验或不可公开展示">
                  {eventsData.filings.length === 0
                    ? "当前只提供官方入口，不在系统内展示或转载公告列表；接口连通不等于获得公开展示授权。"
                    : "当前读数位于管理员 / 本机研究视图；来源仍标记为授权未核验，不得当作已授权或可公开再分发的数据。"}
                </Notice>
              ) : null}

              {eventsData.themes.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-nano text-muted">所属热门主线：</span>
                  {eventsData.themes.map((t) => (
                    <Badge key={t.theme_id} tone="accent">
                      {t.name_zh} · {t.role_zh}
                    </Badge>
                  ))}
                </div>
              ) : null}

              {/* SEC Official Filings List */}
              {eventsData.filings.length > 0 ? (
                <div className="space-y-1.5">
                  <div className="text-nano font-semibold text-ink">近期官方申报公告（点击直达原文）</div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {eventsData.filings.slice(0, 8).map((f) => (
                      <a
                        key={f.event_id}
                        href={f.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="pressable flex items-start justify-between gap-2 rounded-control border border-line bg-panelSolid px-3 py-2 hover:border-accent"
                      >
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex items-center gap-1.5">
                            <FileText className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
                            <span className="truncate font-semibold text-ink">{f.label_zh}</span>
                          </div>
                          <div className="text-nano text-muted">
                            披露日 {f.filing_date || "—"}
                            {f.report_period ? ` · 报告期 ${f.report_period}` : ""}
                          </div>
                        </div>
                        <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
                      </a>
                    ))}
                  </div>
                </div>
              ) : null}

              {/* Plain-Chinese guide on insider buying vs equity grants */}
              <Notice tone="info" title="怎么看懂“高管增减持”？">
                {eventsData.insider_reading_guide_zh}
              </Notice>

              {/* Honest Analyst Consensus Notice */}
              <div className="flex items-start gap-2 rounded-control border border-line bg-panelAlt/60 p-2.5 text-nano text-muted">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
                <span>
                  <strong className="text-ink">关于机构目标价与一致预期：</strong>
                  {eventsData.analyst_consensus.plain_note_zh}
                </span>
              </div>
            </div>
          ) : tab === "kpis" && kpiData ? (
            <div className="space-y-3">
              <p className="text-inkSoft">{kpiData.plain_summary_zh}</p>
              <div className="space-y-2.5">
                {kpiData.items.map((kpi) => (
                  <div
                    key={kpi.metric_id}
                    className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-semibold text-ink">
                        <Factory className="h-4 w-4 text-accent" aria-hidden />
                        <span>{kpi.name_zh}</span>
                      </div>
                      <Pill tone={kpi.trend_direction === "UP" ? "positive" : "caution"}>
                        {kpi.trend_label_zh}
                      </Pill>
                    </div>
                    <p className="text-ink">{kpi.plain_takeaway_zh}</p>
                    <ul className="list-disc space-y-1 pl-4 text-nano text-inkSoft">
                      {kpi.key_facts_zh.map((fact, idx) => (
                        <li key={idx}>{fact}</li>
                      ))}
                    </ul>
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2 text-nano text-muted">
                      <span>
                        口径：{kpi.unit_zh} · 更新频率：{kpi.frequency_zh}
                      </span>
                      <a
                        href={kpi.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-accent hover:underline"
                      >
                        <span>出处：{kpi.source_name}</span>
                        <ExternalLink className="h-3 w-3" aria-hidden />
                      </a>
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="text-nano text-muted">相关标的：</span>
                      {kpi.related_symbols.slice(0, 6).map((s) => (
                        <Link
                          key={s}
                          href={`/stock/${encodeURIComponent(s)}`}
                          className="num rounded-pill border border-line bg-panelAlt px-2 py-0.5 text-nano font-medium text-ink hover:border-accent"
                        >
                          {s}
                        </Link>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : tab === "short_otc" && shortData ? (
            <div className="space-y-3">
              <p className="text-inkSoft">{shortData.plain_summary_zh}</p>

              {shortData.applicable ? (
                <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                  <div className="space-y-1.5 rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-semibold text-ink">
                        {shortData.short_interest.title_zh || "做空总仓位（半月公布）"}
                      </span>
                      <Badge tone={shortData.short_interest.available ? "accent" : "neutral"}>
                        {shortData.short_interest.short_percent_of_float !== null
                          ? `${shortData.short_interest.short_percent_of_float.toFixed(1)}%`
                          : "暂未取得"}
                      </Badge>
                    </div>
                    <p className="text-nano text-inkSoft">{shortData.short_interest.plain_definition_zh}</p>
                    {shortData.short_interest.days_to_cover !== null ? (
                      <div className="num text-nano text-muted">
                        回补天数约 {shortData.short_interest.days_to_cover.toFixed(1)} 天
                      </div>
                    ) : null}
                  </div>

                  <div className="space-y-1.5 rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-semibold text-ink">
                        {shortData.short_sale_volume.title_zh || "当日卖空成交占比"}
                      </span>
                      <Badge tone="neutral">
                        {shortData.short_sale_volume.short_volume_ratio_pct !== null
                          ? `${shortData.short_sale_volume.short_volume_ratio_pct.toFixed(1)}%`
                          : "不等于加空"}
                      </Badge>
                    </div>
                    <p className="text-nano text-inkSoft">{shortData.short_sale_volume.plain_definition_zh}</p>
                  </div>

                  <div className="space-y-1.5 rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-semibold text-ink">
                        {shortData.weekly_ats.title_zh || "场外交易周报（延迟 2–4 周）"}
                      </span>
                      <Badge tone="caution">非实时暗池</Badge>
                    </div>
                    <p className="text-nano text-inkSoft">{shortData.weekly_ats.plain_definition_zh}</p>
                  </div>
                </div>
              ) : null}

              <Notice tone="warn" title="诚实提醒：别被“实时暗池大单”误导">
                <div className="flex items-start gap-2">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-caution" aria-hidden />
                  <span>{shortData.anti_misleading_warning_zh}</span>
                </div>
              </Notice>
            </div>
          ) : (
            <div className="flex items-center gap-2 text-muted">
              <Scale className="h-4 w-4" aria-hidden />
              <span>暂未获取到该标的的扩展情报。</span>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
