"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity,
  CheckCircle2,
  Clock,
  Cpu,
  Play,
  RefreshCw,
  StopCircle,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  cancelLocalJob,
  fetchLocalJobs,
  submitLocalJob,
  type LocalJobRecord,
  type LocalJobType,
} from "@/lib/api";
import { queryKeys } from "@/lib/queryClient";
import { relativeTimeZh } from "@/lib/format";
import { Badge, Button, EmptyBlock, Pill, type PillTone } from "@/components/ui";
import { MotionBar, useToast } from "@/components/motion";

const JOB_TYPE_LABEL: Record<LocalJobType, string> = {
  backtest: "单股深度回测",
  parameter_sweep: "参数网格扫描",
  screener_scan: "跨市场选股扫描",
  ml_evaluate: "ML 概率推演",
  portfolio_backtest: "多标组合回测",
  strategy_evolution: "参数防过拟合进化",
};

function jobStatusMeta(status: string): { label: string; tone: PillTone } {
  switch (status) {
    case "QUEUED":
      return { label: "排队中", tone: "neutral" };
    case "RUNNING":
      return { label: "计算中", tone: "accent" };
    case "SUCCEEDED":
      return { label: "执行完成", tone: "positive" };
    case "CANCELLED":
      return { label: "已取消", tone: "caution" };
    case "FAILED":
      return { label: "执行失败", tone: "negative" };
    default:
      return { label: status, tone: "neutral" };
  }
}

export function AsyncJobsDrawer({
  open,
  onClose,
  canMutate = true,
  scope = "LOCAL_RESEARCH",
}: {
  open: boolean;
  onClose: () => void;
  canMutate?: boolean;
  scope?: string;
}) {
  const { toast } = useToast();
  const qc = useQueryClient();
  const [quickSymbol, setQuickSymbol] = useState("NVDA");
  const [quickType, setQuickType] = useState<LocalJobType>("backtest");

  const jobsQuery = useQuery({
    queryKey: queryKeys.jobs({ scope }),
    queryFn: ({ signal }) => fetchLocalJobs({ limit: 30 }, { signal }),
    enabled: open,
    refetchInterval: (query) => {
      const items = query.state.data?.items || [];
      const hasActive = items.some((j) => j.status === "QUEUED" || j.status === "RUNNING");
      return hasActive ? 1500 : false;
    },
  });

  const submitMutation = useMutation({
    mutationFn: () => {
      const sym = quickSymbol.trim().toUpperCase() || "NVDA";
      const payload: Record<string, unknown> =
        quickType === "parameter_sweep"
          ? {
              symbol: sym,
              strategy_id: "ma_trend_cross",
              period: "1y",
              param_grid: { fast_period: [5, 10, 15], slow_period: [25, 35, 45] },
            }
          : quickType === "screener_scan"
            ? { custom_symbols: [sym, "AAPL", "MSFT", "0700.HK", "BTC-USDT"] }
            : quickType === "ml_evaluate"
              ? { symbol: sym }
              : { symbol: sym, strategy_id: "ma_trend_cross", period: "1y" };
      return submitLocalJob({ job_type: quickType, payload });
    },
    onSuccess: (created) => {
      toast({
        tone: "success",
        title: `已提交异步研究任务（${JOB_TYPE_LABEL[created.job_type] || created.job_type}）`,
        description: `任务号 ${created.job_id.slice(0, 12)} · 状态 ${created.status}`,
      });
      void qc.invalidateQueries({ queryKey: queryKeys.jobs({ scope }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "异步任务提交失败",
        description: apiErr?.message || "请确认当前会话允许本地研究计算。",
      });
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: string) => cancelLocalJob(jobId),
    onSuccess: (res) => {
      toast({
        tone: "info",
        title: `任务 ${res.job_id.slice(0, 10)} 已安全取消`,
        description: "未算完的结果已自动清理，不会留下半截数据。",
      });
      void qc.invalidateQueries({ queryKey: queryKeys.jobs({ scope }) });
    },
    onError: (err) => {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "取消任务失败",
        description: apiErr?.message || "任务可能已经运行结束。",
      });
    },
  });

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;

  const items: LocalJobRecord[] = jobsQuery.data?.items || [];
  const activeCount = items.filter((j) => j.status === "QUEUED" || j.status === "RUNNING").length;

  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      <div
        className="absolute inset-0 bg-[#112440]/45 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="后台任务中心"
        className="glass-sidebar relative z-10 flex h-full w-full max-w-[440px] flex-col border-l border-lineStrong bg-panelSolid shadow-raised"
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-accent" aria-hidden />
            <div>
              <h2 className="text-body font-semibold text-ink">后台任务中心（回测与扫描队列）</h2>
              <p className="text-nano text-muted">
                耗时的回测与选股扫描在这里排队运行，可随时取消，不会卡住页面也不会留下半截数据
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void jobsQuery.refetch()}
              aria-label="刷新任务队列"
              className="pressable rounded-pill border border-line bg-panelAlt p-1.5 text-inkSoft hover:text-accentStrong"
            >
              <RefreshCw
                className={clsx("h-3.5 w-3.5", jobsQuery.isFetching && "qp-spinner")}
                aria-hidden
              />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭异步任务抽屉"
              className="pressable rounded-pill p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>

        {/* Quick Async Job Launcher */}
        {canMutate ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submitMutation.mutate();
            }}
            className="space-y-2 border-b border-line bg-panelAlt/70 px-4 py-3 text-micro"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold text-ink">快速提交异步研究任务</span>
              {activeCount > 0 ? (
                <Pill tone="accent">进行中 {activeCount} 项</Pill>
              ) : (
                <Pill tone="neutral">队列空闲</Pill>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <select
                value={quickType}
                onChange={(e) => setQuickType(e.target.value as LocalJobType)}
                aria-label="异步任务类型"
                className="h-8 rounded-control border border-lineStrong bg-panelSolid px-2 text-micro text-ink"
              >
                <option value="backtest">单股深度回测</option>
                <option value="parameter_sweep">参数网格扫描</option>
                <option value="screener_scan">跨市场选股</option>
                <option value="ml_evaluate">ML 概率评估</option>
              </select>
              <input
                value={quickSymbol}
                onChange={(e) => setQuickSymbol(e.target.value)}
                placeholder="标的如 NVDA"
                aria-label="研究标的代码"
                className="num h-8 w-24 rounded-control border border-lineStrong bg-panelSolid px-2 text-micro text-ink"
              />
              <Button
                type="submit"
                size="sm"
                variant="primary"
                loading={submitMutation.isPending}
                icon={<Play className="h-3 w-3" aria-hidden />}
              >
                入队执行
              </Button>
            </div>
          </form>
        ) : (
          <div className="border-b border-line bg-panelAlt/70 px-4 py-2.5 text-micro text-muted">
            当前为公开只读会话，可查看队列说明；本地研究工作站或管理员登录后可提交并取消异步研究任务。
          </div>
        )}

        {/* Jobs Feed */}
        <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-4">
          {jobsQuery.isLoading ? (
            <div className="py-8 text-center text-micro text-muted">正在读取本地研究任务队列…</div>
          ) : jobsQuery.isError ? (
            <div className="rounded-subcard border border-caution/30 bg-cautionSoft/40 p-3 text-micro text-inkSoft">
              <div className="font-semibold text-ink">暂未读取到任务记录</div>
              <p className="mt-1 text-nano text-muted">
                {(jobsQuery.error as ApiError)?.message || "接口需要本地研究令牌或管理员权限。"}
              </p>
            </div>
          ) : items.length === 0 ? (
            <EmptyBlock
              title="暂无异步研究任务"
              description="在上方或策略中心点击「提交异步队列」，即可在后台运行参数扫描、回测或选股而不阻塞主图。"
            />
          ) : (
            items.map((job) => {
              const meta = jobStatusMeta(job.status);
              const pct =
                job.progress_total > 0
                  ? Math.min(100, Math.round((job.progress_done / job.progress_total) * 100))
                  : job.status === "SUCCEEDED"
                    ? 100
                    : 0;
              const isActive = job.status === "QUEUED" || job.status === "RUNNING";
              return (
                <div
                  key={job.job_id}
                  className="rounded-subcard border border-line bg-panelSolid p-3 text-micro shadow-sm"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-ink">
                          {JOB_TYPE_LABEL[job.job_type] || job.job_type}
                        </span>
                        <Pill tone={meta.tone}>{meta.label}</Pill>
                        {job.validation_verdict ? (
                          <Badge
                            tone={
                              job.validation_verdict === "PASS" ||
                              job.validation_verdict === "EXPECTANCY_PASS"
                                ? "positive"
                                : "caution"
                            }
                            title="策略有效性裁决（独立于计算任务成功与否）"
                          >
                            裁决: {job.validation_verdict}
                          </Badge>
                        ) : null}
                      </div>
                      <div className="num mt-0.5 text-nano text-muted">
                        ID {job.job_id.slice(0, 14)} · {relativeTimeZh(job.created_at_utc)}
                      </div>
                    </div>
                    {isActive && canMutate ? (
                      <button
                        type="button"
                        disabled={cancelMutation.isPending}
                        onClick={() => cancelMutation.mutate(job.job_id)}
                        className="pressable inline-flex items-center gap-1 rounded-pill border border-negative/35 bg-negativeSoft/70 px-2 py-0.5 text-nano font-medium text-negative hover:bg-negative hover:text-onSolid"
                      >
                        <StopCircle className="h-3 w-3" aria-hidden />
                        取消
                      </button>
                    ) : job.status === "SUCCEEDED" ? (
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-positive" aria-hidden />
                    ) : job.status === "FAILED" ? (
                      <XCircle className="h-4 w-4 shrink-0 text-negative" aria-hidden />
                    ) : (
                      <Clock className="h-4 w-4 shrink-0 text-muted" aria-hidden />
                    )}
                  </div>

                  <div className="mt-2">
                    <div className="flex items-center justify-between text-nano text-muted">
                      <span className="inline-flex items-center gap-1">
                        <Activity className="h-3 w-3 text-accent" aria-hidden />
                        阶段：{job.stage || "—"}
                      </span>
                      <span className="num font-medium text-inkSoft">
                        {job.progress_done} / {job.progress_total} ({pct}%)
                      </span>
                    </div>
                    <MotionBar
                      percent={pct}
                      trackClassName="mt-1 h-1.5 bg-line"
                      barClassName={clsx(
                        job.status === "FAILED"
                          ? "bg-negative"
                          : job.status === "CANCELLED"
                            ? "bg-caution"
                            : "bg-gradient-to-r from-[#45B9F5] to-[#2474E9]",
                      )}
                    />
                  </div>

                  <div className="num mt-2 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                    <span>输入指纹 {job.frozen_input_sha256.slice(0, 12)}</span>
                    {job.result_sha256 ? <span>输出指纹 {job.result_sha256.slice(0, 12)}</span> : null}
                  </div>

                  {job.error_code || job.error_message ? (
                    <div className="mt-1.5 rounded-control border border-negative/25 bg-negativeSoft/50 px-2 py-1 text-nano text-negative">
                      {job.error_code ? `[${job.error_code}] ` : ""}
                      {job.error_message || "任务执行异常"}
                    </div>
                  ) : null}
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>,
    document.body,
  );
}
