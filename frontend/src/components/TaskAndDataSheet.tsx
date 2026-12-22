import React, { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import {
  cancelJob,
  enqueueBackfill,
  fetchDataManagerOverview,
  fetchJobs,
  type V2JobRecord,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import { DataHealthPanel } from "./DataHealthPanel";

export interface TaskAndDataSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

function formatBytesMb(bytes: number | undefined): string {
  if (!bytes || !Number.isFinite(bytes)) return "0.0 MB";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function jobStatusMeta(status: string): { label: string; dotClass: string; cancellable: boolean } {
  const s = (status || "").toUpperCase();
  if (s === "RUNNING") return { label: "运行中", dotClass: "status-dot-accent", cancellable: true };
  if (s === "QUEUED") return { label: "排队中", dotClass: "status-dot-accent", cancellable: true };
  if (s === "QUEUED_OFFLINE_WAITING_NETWORK") {
    return { label: "离线排队", dotClass: "status-dot-warn", cancellable: true };
  }
  if (s === "SUCCEEDED" || s === "COMPLETED") {
    return { label: "已完成", dotClass: "status-dot-ok", cancellable: false };
  }
  if (s === "FAILED") return { label: "失败", dotClass: "status-dot-err", cancellable: false };
  if (s === "CANCELLED") return { label: "已取消", dotClass: "status-dot-muted", cancellable: false };
  return { label: status || "未知", dotClass: "status-dot-muted", cancellable: false };
}

function jobTitleZh(job: V2JobRecord): string {
  const mode = job.payload_summary?.mode;
  const market = job.payload_summary?.market;
  const tf = job.payload_summary?.timeframe;
  if (mode === "scan_inventory") return "本机 Parquet 与 SQLite 盘点扫描";
  if (mode === "gap_repair") return `${market || "全市场"} ${tf || "1d"} 缺口补齐`;
  if (job.job_type.toLowerCase().includes("backfill")) {
    return `${market || "核心标的"} ${tf || "1d"} 增量数据补齐`;
  }
  return job.job_type;
}

function jobProgressPct(job: V2JobRecord): number {
  const s = (job.status || "").toUpperCase();
  if (s === "SUCCEEDED" || s === "COMPLETED") return 100;
  if (job.progress_total > 0) {
    return Math.max(4, Math.min(100, Math.round((job.progress_done / job.progress_total) * 100)));
  }
  return s === "RUNNING" ? 35 : 0;
}

export const TaskAndDataSheet: React.FC<TaskAndDataSheetProps> = ({ open, onClose }) => {
  const queryClient = useQueryClient();
  const { offlineMode, setActiveJobCount, showToast } = useWorkbench();

  const jobsQuery = useQuery({
    queryKey: ["v2-jobs"],
    queryFn: ({ signal }) => fetchJobs({ limit: 30 }, signal),
    enabled: open,
    refetchInterval: open ? 4000 : false,
    retry: false,
  });

  const dataQuery = useQuery({
    queryKey: ["v2-data-manager-overview"],
    queryFn: ({ signal }) => fetchDataManagerOverview(signal),
    enabled: open,
    refetchInterval: ({ state }) => open && state.data?.data.computing && !state.data.fromCache ? 1000 : false,
    staleTime: 15_000,
    retry: false,
  });

  useEffect(() => {
    const active = jobsQuery.data?.data?.active_count;
    if (typeof active === "number") {
      setActiveJobCount(active);
    }
  }, [jobsQuery.data, setActiveJobCount]);

  const backfillMutation = useMutation({
    mutationFn: enqueueBackfill,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-manager-overview"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-health"] });
      if (res.data.network_deferred) {
        showToast("当前为离线研究模式，补齐任务已安全挂起待联网", "warn");
      } else {
        showToast(`已提交本地任务 (${res.data.timeframe})`, "positive");
      }
    },
    onError: (err: Error) => {
      showToast(`提交任务失败：${err.message}`, "warn");
    },
  });

  const cancelMutation = useMutation({
    mutationFn: cancelJob,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["v2-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-health"] });
      showToast("任务已取消");
    },
    onError: (err: Error) => {
      showToast(`取消任务失败：${err.message}`, "warn");
    },
  });

  const jobs = jobsQuery.data?.data?.items ?? [];
  const overview = dataQuery.data?.data;
  const partitions = overview?.parquet_storage?.partitions ?? [];

  return (
    <>
      <div
        className={`scrim scrim-sheet ${open ? "is-open" : ""}`}
        aria-hidden={!open}
        onClick={onClose}
      />
      <aside
        className={`slide-sheet ${open ? "is-open" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label="本地任务与数据中心"
        aria-hidden={!open}
        inert={!open}
      >
        <div className="sheet-header">
          <div>
            <h2 className="sheet-title">本地任务与数据中心</h2>
            <p className="sheet-subtitle">
              {offlineMode
                ? "离线研究模式 · 本地计算立即执行，联网拉取自动排队"
                : "本机后台进程 · SQLite WAL & Parquet 分区"}
            </p>
          </div>
          <button type="button" className="icon-btn" aria-label="关闭任务中心" onClick={onClose}>
            <X size={15} strokeWidth={1.6} />
          </button>
        </div>

        <div className="sheet-body">
          <div style={{ display: "flex", gap: 8, marginBottom: 14 }}>
            <button
              type="button"
              className="btn btn-primary"
              style={{ flex: 1 }}
              disabled={backfillMutation.isPending}
              onClick={() =>
                backfillMutation.mutate({
                  timeframe: "4h",
                  mode: "incremental",
                  offline_mode: offlineMode,
                })
              }
            >
              + 4h 增量补齐
            </button>
            <button
              type="button"
              className="btn btn-subtle"
              style={{ flex: 1 }}
              disabled={backfillMutation.isPending}
              onClick={() =>
                backfillMutation.mutate({
                  timeframe: "1d",
                  mode: "scan_inventory",
                  offline_mode: true,
                })
              }
            >
              + 本地分区盘点
            </button>
          </div>

          {(jobsQuery.data?.fromCache || dataQuery.data?.fromCache) ? (
            <div className="cache-banner" style={{ marginBottom: 12 }}>
              显示本地缓存快照（本地后端暂未连接）
            </div>
          ) : null}

          {open ? <DataHealthPanel compact /> : null}
          <div className="insp-kicker">后台任务队列</div>
          {jobsQuery.isLoading ? (
            <div className="txt-muted" style={{ padding: "12px 0", fontSize: 12 }}>
              正在读取本机任务队列…
            </div>
          ) : jobs.length === 0 ? (
            <div className="txt-muted" style={{ padding: "12px 0", fontSize: 12 }}>
              当前暂无本地后台任务
            </div>
          ) : (
            <div>
              {jobs.map((job) => {
                const meta = jobStatusMeta(job.status);
                const pct = jobProgressPct(job);
                return (
                  <div key={job.job_id} className="task-item">
                    <div className="task-top">
                      <span className="task-name">{jobTitleZh(job)}</span>
                      <span className="status-inline" style={{ fontSize: 11.5 }}>
                        <span className={`status-dot ${meta.dotClass}`} />
                        {meta.label}
                      </span>
                    </div>
                    <div className="txt-muted tabular" style={{ fontSize: 11.5, margin: "2px 0 8px" }}>
                      {job.stage} · {job.progress_done}/{Math.max(1, job.progress_total)} · #
                      {job.frozen_input_sha256.slice(0, 8)}
                    </div>
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${pct}%` }} />
                    </div>
                    {job.error_message ? (
                      <div className="txt-down" style={{ fontSize: 11.5, marginTop: 6 }}>
                        {job.error_message}
                      </div>
                    ) : null}
                    {meta.cancellable ? (
                      <div className="task-controls">
                        <button
                          type="button"
                          className="ghost-btn"
                          disabled={cancelMutation.isPending}
                          onClick={() => cancelMutation.mutate(job.job_id)}
                        >
                          取消任务
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}

          <div className="insp-kicker" style={{ marginTop: 22 }}>
            本机 Parquet &amp; SQLite 分区
          </div>

          {overview?.sqlite_storage ? (
            <div className="summary-row" style={{ padding: "9px 0" }}>
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 540 }}>SQLite 主账本与索引</div>
                <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                  {formatBytesMb(overview.sqlite_storage.total_bytes)} ·{" "}
                  {overview.sqlite_storage.wal_enabled ? "WAL 已开启" : overview.sqlite_storage.journal_mode} ·{" "}
                  {overview.sqlite_storage.table_count} 张表
                </div>
              </div>
              <span className="txt-up" style={{ fontSize: 11.5 }}>
                {overview.sqlite_storage.integrity_status === "OK" ? "完整" : overview.sqlite_storage.integrity_status}
              </span>
            </div>
          ) : null}

          {overview?.last_error || dataQuery.isError ? (
            <div className="txt-warn" role="status">
              {overview?.last_error || "暂时无法读取本机存储信息。"}
              {overview?.parquet_storage ? "以下为上次盘点结果。" : null}
            </div>
          ) : null}
          {dataQuery.isLoading || (overview?.computing && !overview.parquet_storage) ? (
            <div className="txt-muted" style={{ padding: "10px 0", fontSize: 12 }}>
              正在盘点本机存储…
            </div>
          ) : !overview?.parquet_storage ? null : partitions.length === 0 ? (
            <div className="txt-muted" style={{ padding: "10px 0", fontSize: 12 }}>
              本机暂无已写入的 Parquet 分区，可点击上方增量补齐。
            </div>
          ) : (
            <div>
              {partitions.map((p) => (
                <div key={`${p.market}:${p.timeframe}`} className="summary-row" style={{ padding: "9px 0" }}>
                  <div>
                    <div style={{ fontSize: 12.5, fontWeight: 540 }}>
                      {p.market} · {p.timeframe}
                    </div>
                    <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                      {formatBytesMb(p.bytes)} · {p.symbol_count} 标的 · {p.rows.toLocaleString("en-US")} 行
                      {p.missing_day_gap_count > 0 ? ` · ${p.missing_day_gap_count} 处缺口` : " · 连续"}
                    </div>
                  </div>
                  {p.missing_day_gap_count > 0 ? (
                    <button
                      type="button"
                      className="ghost-btn"
                      disabled={backfillMutation.isPending}
                      onClick={() =>
                        backfillMutation.mutate({
                          market: p.market,
                          timeframe: p.timeframe,
                          mode: "gap_repair",
                          offline_mode: offlineMode,
                        })
                      }
                    >
                      补齐
                    </button>
                  ) : (
                    <span className="txt-up" style={{ fontSize: 11.5 }}>
                      ✓
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </aside>
    </>
  );
};
