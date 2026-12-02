"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { Activity, AlertCircle, Eye, RefreshCw } from "lucide-react";
import {
  ApiError,
  fetchAnomalyRadar,
  type AnomalyRadarResponse,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
} from "@/components/ui";

function AnomalyRadarCardImpl({
  symbols,
  limit = 8,
  title = "今日放量与异动观察",
}: {
  symbols?: string[];
  limit?: number;
  title?: string;
}) {
  const [onlyNotable, setOnlyNotable] = useState(false);
  const [fetching, setFetching] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const [state, setState] = useState<
    | { status: "loading" }
    | { status: "ready"; data: AnomalyRadarResponse }
    | { status: "error"; message: string }
  >({ status: "loading" });

  const symKey = (symbols || []).join(",");

  const load = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setFetching(true);
    setState((prev) => (prev.status === "ready" ? prev : { status: "loading" }));
    try {
      const data = await fetchAnomalyRadar(
        {
          symbols: symKey ? symKey.split(",") : undefined,
          only_notable: onlyNotable,
          limit,
        },
        { signal: ctrl.signal },
      );
      if (ctrl.signal.aborted) return;
      setState({ status: "ready", data });
    } catch (err) {
      if ((err as ApiError)?.code === "ABORTED" || ctrl.signal.aborted) return;
      setState({
        status: "error",
        message: (err as { message?: string })?.message || "暂时没拉到放量异动数据，请稍后重试。",
      });
    } finally {
      if (!ctrl.signal.aborted) setFetching(false);
    }
  }, [symKey, onlyNotable, limit]);

  useEffect(() => {
    void load();
    return () => abortRef.current?.abort();
  }, [load]);

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Activity className="h-4 w-4 text-accent" aria-hidden />
            <span>{title}</span>
            <Pill tone="accent">仅观察提醒 · 不是买卖指令</Pill>
          </span>
        }
        description="帮你第一时间发现哪只股票突然放量、跳空或涨跌幅超出平时节奏；所有提醒都只供观察研究，绝不直接下单。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setOnlyNotable((v) => !v)}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-1 text-nano font-medium transition-colors",
                onlyNotable
                  ? "border-accent bg-accentSoft text-accentStrong"
                  : "border-line bg-panelSolid text-muted hover:text-ink",
              )}
            >
              {onlyNotable ? "只看明显异动" : "显示全部扫描结果"}
            </button>
            <Button
              size="sm"
              variant="secondary"
              loading={fetching}
              onClick={() => void load()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新
            </Button>
          </div>
        }
      />

      {state.status === "loading" ? (
        <div className="border-t border-line p-4">
          <LoadingBlock label="正在检查成交量倍数与跳空异动…" rows={3} />
        </div>
      ) : state.status === "error" ? (
        <div className="border-t border-line p-4">
          <ErrorBlock
            title="异动观察读取失败"
            message={state.message}
            retrying={fetching}
            onRetry={() => void load()}
          />
        </div>
      ) : (
        <div className="space-y-3 border-t border-line p-4 text-micro">
          <div className="flex flex-wrap items-center justify-between gap-2 text-nano text-inkSoft">
            <span>{state.data.plain_summary_zh}</span>
            <span className="text-muted">已扫 {state.data.evaluated_count} 只</span>
          </div>

          {state.data.items.length === 0 ? (
            <EmptyBlock
              title="当前没有触发明显放量或大幅波动"
              description="市场整体节奏比较平稳。你可以关闭「只看明显异动」查看全部扫描记录。"
            />
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {state.data.items.map((item) => {
                const ret = item.return_1d_pct ?? 0;
                const rvol = item.technical_metrics?.rvol;
                return (
                  <div
                    key={item.event_id}
                    className="flex flex-col justify-between gap-2 rounded-subcard border border-line bg-panelSolid p-3"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="num font-semibold text-ink hover:text-accentStrong"
                        >
                          {item.symbol}
                        </Link>
                        <div className="flex flex-wrap items-center gap-1">
                          {(item.tags_zh && item.tags_zh.length > 0 ? item.tags_zh : ["平稳"]).map((tg) => (
                            <Badge
                              key={tg}
                              tone={
                                tg.includes("上涨") || tg.includes("向上")
                                  ? "positive"
                                  : tg.includes("下跌") || tg.includes("向下")
                                    ? "negative"
                                    : tg === "放量"
                                      ? "accent"
                                      : "neutral"
                              }
                            >
                              {tg}
                            </Badge>
                          ))}
                        </div>
                      </div>
                      <p className="text-nano text-inkSoft">{item.plain_summary_zh}</p>
                      {item.caveats_zh.length > 0 ? (
                        <div className="flex items-start gap-1 text-[11px] text-caution">
                          <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
                          <span>{item.caveats_zh[0]}</span>
                        </div>
                      ) : null}
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2 text-nano">
                      <div className="flex items-center gap-2">
                        <span className={clsx("num font-semibold", ret >= 0 ? "text-positive" : "text-negative")}>
                          {ret >= 0 ? `+${ret.toFixed(2)}%` : `${ret.toFixed(2)}%`}
                        </span>
                        {rvol !== null && rvol !== undefined ? (
                          <span className="num text-muted">量比 {rvol.toFixed(1)} 倍</span>
                        ) : null}
                      </div>
                      <Link
                        href={`/predictions?view=report&symbol=${encodeURIComponent(item.symbol)}`}
                        className="inline-flex items-center gap-1 font-medium text-accent hover:underline"
                      >
                        <Eye className="h-3 w-3" aria-hidden />
                        看详情与公告
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className="text-nano text-muted">{state.data.honesty_note_zh}</div>
        </div>
      )}
    </Card>
  );
}

export const AnomalyRadarCard = memo(AnomalyRadarCardImpl);
