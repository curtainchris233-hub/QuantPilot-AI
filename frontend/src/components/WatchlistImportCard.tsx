"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  FileJson,
  ListChecks,
  RefreshCw,
  ShieldCheck,
  Upload,
} from "lucide-react";
import {
  ApiError,
  fetchWatchlistImportRuns,
  importWatchlistSource,
  previewWatchlistImport,
  type WatchlistImportItem,
  type WatchlistImportPreview,
  type WatchlistImportRun,
  type WatchlistImportRunSummary,
} from "@/lib/api";
import { Badge, Button, Card, CardHeader, Notice, Pill } from "@/components/ui";
import { useToast } from "@/components/motion";
import {
  watchlistImportCountEntries,
  watchlistImportStatusLabel,
  watchlistImportStatusTone,
} from "@/features/workbench/watchlistImport";

const MAX_IMPORT_FILE_BYTES = 5 * 1024 * 1024;
const VISIBLE_ITEM_LIMIT = 80;

function fileFingerprint(value: string | null | undefined): string {
  return value ? value.slice(0, 12) : "未记录";
}

function itemReason(item: WatchlistImportItem): string {
  return String(item.reason_zh || item.reason || "").trim();
}

function summaryRunId(run: WatchlistImportRunSummary): string {
  return String(run.run_id || "");
}

function summaryStatus(run: WatchlistImportRunSummary): string {
  return watchlistImportStatusLabel(run.status);
}

export function WatchlistImportCard({ canMutate = false }: { canMutate?: boolean }) {
  const { toast } = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const previewSeqRef = useRef(0);
  const [fileName, setFileName] = useState<string | null>(null);
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [preview, setPreview] = useState<WatchlistImportPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [lastRun, setLastRun] = useState<WatchlistImportRun | null>(null);
  const [runs, setRuns] = useState<WatchlistImportRunSummary[]>([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [runsError, setRunsError] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    if (!canMutate) return;
    setRunsLoading(true);
    setRunsError(null);
    try {
      const response = await fetchWatchlistImportRuns(10);
      setRuns(response.runs || []);
    } catch (error) {
      setRunsError((error as ApiError)?.message || "读取导入记录失败");
    } finally {
      setRunsLoading(false);
    }
  }, [canMutate]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const runPreview = useCallback(
    async (nextPayload: Record<string, unknown>) => {
      const seq = ++previewSeqRef.current;
      setPreviewing(true);
      setPreview(null);
      setImportError(null);
      setConfirmed(false);
      try {
        const response = await previewWatchlistImport(nextPayload, 100);
        if (seq === previewSeqRef.current) setPreview(response);
      } catch (error) {
        if (seq !== previewSeqRef.current) return;
        const apiError = error as ApiError;
        setImportError(
          `${apiError.message || "预检失败"}${apiError.code ? `（${apiError.code}）` : ""}`,
        );
      } finally {
        if (seq === previewSeqRef.current) setPreviewing(false);
      }
    },
    [],
  );

  const handleFile = async (file: File | null) => {
    previewSeqRef.current += 1;
    setPreviewing(false);
    setFileName(file?.name || null);
    setPayload(null);
    setPreview(null);
    setLastRun(null);
    setParseError(null);
    setImportError(null);
    setConfirmed(false);
    if (!file) return;
    if (file.size > MAX_IMPORT_FILE_BYTES) {
      setParseError("文件超过 5 MB，请确认选择的是个人自选清单 JSON，而不是行情数据文件。");
      return;
    }
    try {
      const text = await file.text();
      const parsed: unknown = JSON.parse(text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("JSON 顶层必须是对象，并包含 items 数组。");
      }
      const record = parsed as Record<string, unknown>;
      if (!Array.isArray(record.items)) {
        throw new Error("JSON 中缺少 items 数组，无法逐条核对自选身份。");
      }
      setPayload(record);
      await runPreview(record);
    } catch (error) {
      setParseError(error instanceof Error ? error.message : "无法读取 JSON 文件。");
    }
  };

  const handleImport = async () => {
    if (!payload || !preview || !confirmed || importing) return;
    setImporting(true);
    setImportError(null);
    try {
      const response = await importWatchlistSource(payload, 100);
      setLastRun(response);
      toast({
        tone: response.status === "FAILED" ? "danger" : "success",
        title:
          response.status === "APPLIED"
            ? `自选已增量导入（新增 ${response.will_add} 条）`
            : `自选无需变更（${watchlistImportStatusLabel(response.status)}）`,
        description: `导入记录 ${response.run_id} 已保存；刷新和重新登录后可继续核对。`,
      });
      setConfirmed(false);
      await loadRuns();
    } catch (error) {
      const apiError = error as ApiError;
      setImportError(
        `${apiError.message || "导入失败"}${apiError.code ? `（${apiError.code}）` : ""}`,
      );
    } finally {
      setImporting(false);
    }
  };

  const counts = watchlistImportCountEntries(preview?.counts);
  const items = preview?.items || [];
  const blockedCount =
    Number(preview?.counts?.invalid || 0) + Number(preview?.counts?.duplicate || 0);
  const unresolvedCount =
    Number(preview?.counts?.unresolved || 0) +
    Number(preview?.counts?.pending_quote_permission || 0);
  const previewBadge =
    blockedCount > 0
      ? { tone: "negative" as const, label: "预检完成 · 含无效或重复项" }
      : unresolvedCount > 0
        ? { tone: "caution" as const, label: "预检完成 · 含待处理项" }
        : { tone: "positive" as const, label: "预检完成 · 可导入" };

  const downloadPreviewItems = () => {
    if (!preview?.items?.length) return;
    const blob = new Blob([JSON.stringify(preview.items, null, 2)], {
      type: "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "自选预检明细.json";
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <ListChecks className="h-4 w-4 text-accent" aria-hidden />
            <span>导入完整个人自选清单</span>
            <Pill tone="positive">先预检 · 再说清新增与待处理</Pill>
          </span>
        }
        description="选择个人自选 JSON 后，系统只做读取和预检；确认后才会原子合并。原有自选、分组与置顶不会被覆盖，重复导入不会重复新增。"
      />

      <div className="space-y-3 border-t border-line p-4 text-micro">
        {!canMutate ? (
          <Notice tone="warn" title="当前为公开只读">
            登录本地研究模式或管理员账号后，才可预检并导入个人自选。
          </Notice>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/70 p-3">
          <div className="min-w-0">
            <label htmlFor="watchlist-import-file" className="sr-only">
              选择个人自选清单 JSON
            </label>
            <input
              id="watchlist-import-file"
              ref={inputRef}
              type="file"
              accept="application/json,.json"
              disabled={!canMutate || importing}
              onChange={(event) => void handleFile(event.target.files?.[0] || null)}
              className="max-w-full text-nano text-inkSoft file:mr-2 file:rounded-pill file:border file:border-line file:bg-panelSolid file:px-2.5 file:py-1 file:text-nano file:font-medium file:text-ink"
            />
            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-nano text-muted">
              <FileJson className="h-3.5 w-3.5" aria-hidden />
              <span>{fileName || "仅接受不超过 5 MB 的 JSON 清单；文件内容不会保存到浏览器"}</span>
            </div>
          </div>
          <Button
            size="sm"
            variant="secondary"
            disabled={!canMutate || !payload || previewing || importing}
            loading={previewing}
            onClick={() => payload && void runPreview(payload)}
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
          >
            重新预检
          </Button>
        </div>

        {parseError ? (
          <Notice tone="danger" title="文件无法预检">
            {parseError}
          </Notice>
        ) : null}

        {importError ? (
          <Notice tone="danger" title="预检或导入未通过">
            {importError}
          </Notice>
        ) : null}

        {previewing ? (
          <div className="flex items-center gap-2 rounded-control border border-line bg-panelSolid px-3 py-2 text-muted">
            <RefreshCw className="h-4 w-4 animate-spin" aria-hidden />
            正在逐条核对身份、重复项与行情权限状态…
          </div>
        ) : null}

        {preview && !previewing ? (
          <div className="space-y-3 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={previewBadge.tone}>{previewBadge.label}</Badge>
                <span className="font-medium text-ink">
                  计划新增 {preview.will_add} 条
                </span>
                <span className="text-muted">
                  共 {preview.counts?.total ?? items.length} 条源记录 · {preview.batch_count} 批
                </span>
              </div>
              <span className="num text-nano text-muted">
                文件指纹 {fileFingerprint(preview.source_sha256)}
              </span>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {counts.map(([status, count]) => (
                <Pill key={status} tone={watchlistImportStatusTone(status)}>
                  {watchlistImportStatusLabel(status)} {count}
                </Pill>
              ))}
            </div>

            {unresolvedCount > 0 ? (
              <Notice tone="warn" title="待处理项会保留，不会静默丢弃">
                其中 {unresolvedCount} 条身份或行情权限尚未确认；导入后仍会出现在「待处理」自选并保留原始代码与原因。
              </Notice>
            ) : null}

            {blockedCount > 0 ? (
              <Notice tone="danger" title="有无效或源内重复行">
                共 {blockedCount} 条不会进入自选，原因已逐条列在下方导入核对记录中。
              </Notice>
            ) : null}

            {items.length > 0 ? (
              <details className="rounded-control border border-line bg-panelAlt/50">
                <summary className="cursor-pointer px-3 py-2 font-medium text-ink">
                  查看逐条预检结果（显示前 {Math.min(items.length, VISIBLE_ITEM_LIMIT)} 条）
                </summary>
                {items.length > VISIBLE_ITEM_LIMIT ? (
                  <div className="border-t border-line px-3 py-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={downloadPreviewItems}
                    >
                      下载全部 {items.length} 条明细
                    </Button>
                  </div>
                ) : null}
                <div className="max-h-72 overflow-auto border-t border-line">
                  <table className="min-w-full text-left text-nano">
                    <thead className="sticky top-0 bg-panelSolid text-muted">
                      <tr>
                        <th className="px-2 py-1.5 font-medium">源代码</th>
                        <th className="px-2 py-1.5 font-medium">规范代码</th>
                        <th className="px-2 py-1.5 font-medium">状态</th>
                        <th className="px-2 py-1.5 font-medium">原因</th>
                      </tr>
                    </thead>
                    <tbody>
                      {items.slice(0, VISIBLE_ITEM_LIMIT).map((item, index) => (
                        <tr
                          key={`${String(item.source_code || item.canonical || "item")}-${index}`}
                          className="border-t border-line/70"
                        >
                          <td className="num px-2 py-1.5 text-inkSoft">{item.source_code || "—"}</td>
                          <td className="num px-2 py-1.5 text-ink">{item.canonical || "—"}</td>
                          <td className="px-2 py-1.5">
                            <Pill tone={watchlistImportStatusTone(item.status)}>
                              {watchlistImportStatusLabel(item.status)}
                            </Pill>
                          </td>
                          <td className="max-w-[28rem] px-2 py-1.5 text-muted">
                            {itemReason(item) || "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            ) : null}

            <div className="rounded-control border border-caution/30 bg-cautionSoft/25 p-3">
              <label className="flex cursor-pointer items-start gap-2 text-nano text-inkSoft">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                  disabled={importing}
                  className="mt-0.5 h-3.5 w-3.5"
                />
                <span>
                  我已核对新增、已存在、待处理与无效行数量，确认按此预检结果增量合并；不覆盖现有自选分组和置顶。
                </span>
              </label>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  disabled={!confirmed || importing}
                  loading={importing}
                  onClick={() => void handleImport()}
                  icon={<Upload className="h-3.5 w-3.5" aria-hidden />}
                >
                  确认增量导入
                </Button>
                <span className="inline-flex items-center gap-1 text-nano text-muted">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden />
                  原子提交；失败时自选与分组保持原样
                </span>
              </div>
            </div>
          </div>
        ) : null}

        {lastRun ? (
          <div
            className={`rounded-control border px-3 py-2 ${
              lastRun.status === "FAILED"
                ? "border-negative/30 bg-negativeSoft/25"
                : "border-positive/30 bg-positiveSoft/25"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                {lastRun.status === "FAILED" ? (
                  <AlertTriangle className="h-4 w-4 text-negative" aria-hidden />
                ) : (
                  <CheckCircle2 className="h-4 w-4 text-positive" aria-hidden />
                )}
                {watchlistImportStatusLabel(lastRun.status)} · 记录 {lastRun.run_id}
              </span>
              <span className="num text-nano text-muted">
                新增 {lastRun.will_add} · 用时 {Math.round(lastRun.duration_ms)} ms · 指纹{" "}
                {fileFingerprint(lastRun.source_sha256)}
              </span>
            </div>
          </div>
        ) : null}

        <div className="rounded-subcard border border-line bg-panelAlt/50">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
            <span className="inline-flex items-center gap-1.5 font-medium text-ink">
              <Clock3 className="h-3.5 w-3.5 text-muted" aria-hidden />
              最近导入记录
            </span>
            <Button
              size="sm"
              variant="ghost"
              disabled={!canMutate || runsLoading}
              loading={runsLoading}
              onClick={() => void loadRuns()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新记录
            </Button>
          </div>
          <div className="max-h-52 overflow-auto p-2">
            {runsError ? (
              <div className="p-2 text-negative">{runsError}</div>
            ) : runsLoading && runs.length === 0 ? (
              <div className="p-2 text-muted">正在读取导入记录…</div>
            ) : !canMutate ? (
              <div className="p-2 text-muted">登录本地研究模式后，可查看真实导入记录。</div>
            ) : runs.length === 0 ? (
              <div className="p-2 text-muted">还没有已保存的个人自选导入记录。</div>
            ) : (
              <ul className="space-y-1">
                {runs.map((run) => {
                  const runId = summaryRunId(run);
                  return (
                    <li
                      key={runId || `${run.started_at || "run"}-${String(run.status || "")}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded px-1.5 py-1 text-nano"
                    >
                      <span className="min-w-0 truncate text-inkSoft">
                        {String(run.source_filename || "个人自选清单")} ·{" "}
                        <span className="num">{runId || "未记录编号"}</span>
                      </span>
                      <span className="flex items-center gap-1.5">
                        <Pill tone={watchlistImportStatusTone(run.status)}>{summaryStatus(run)}</Pill>
                        <span className="num text-muted">新增 {Number(run.will_add || 0)}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        <div className="flex items-start gap-1.5 text-nano text-muted">
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <span>导入只修改个人自选与分组；不会新增持仓、订单、实盘权限或任何外发消息。</span>
        </div>
      </div>
    </Card>
  );
}
