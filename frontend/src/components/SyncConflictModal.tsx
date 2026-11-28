"use client";

import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Cloud,
  GitCompare,
  RefreshCw,
  ShieldAlert,
  Upload,
  X,
} from "lucide-react";
import {
  ApiError,
  fetchSyncPull,
  postSyncHandshake,
  postSyncPush,
  type SyncDeltaItem,
  type SyncHandshakeResponse,
} from "@/lib/api";
import {
  buildResolvedDraftPayload,
  computeDraftFieldDiff,
  extractSyncConflictFromError,
  type SyncConflictState,
} from "@/lib/syncConflict";
import { Badge, Button, Notice, Pill } from "@/components/ui";
import { useToast } from "@/components/motion";

export function SyncConflictModal({
  open,
  onClose,
  initialConflict = null,
  runtimeMode = "local_research",
}: {
  open: boolean;
  onClose: () => void;
  initialConflict?: SyncConflictState | null;
  runtimeMode?: string;
}) {
  const { toast } = useToast();
  const [handshake, setHandshake] = useState<SyncHandshakeResponse | null>(null);
  const [deltas, setDeltas] = useState<SyncDeltaItem[]>([]);
  const [cursor, setCursor] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<SyncConflictState | null>(initialConflict);
  const [resolving, setResolving] = useState(false);

  // Local draft push tester / composer for syncable research_draft objects
  const [draftId, setDraftId] = useState("draft-nvda-research");
  const [draftTitle, setDraftTitle] = useState("NVDA 多周期研究草稿");
  const [draftNote, setDraftNote] = useState("结合 4h/1d 缠论中枢与 12-Bar 方向记分卡复核。");
  const [draftBaseVersion, setDraftBaseVersion] = useState(0);
  const [pushing, setPushing] = useState(false);

  useEffect(() => {
    if (initialConflict) setConflict(initialConflict);
  }, [initialConflict]);

  const runHandshakeAndPull = async () => {
    setLoading(true);
    setError(null);
    try {
      const hs = await postSyncHandshake({
        client_version: "4.5.0",
        schema_version: "1.1",
        runtime_mode: runtimeMode,
      });
      setHandshake(hs);
      const pulled = await fetchSyncPull({ cursor, types: "watchlist,research_draft,preferences" });
      setCursor(pulled.next_cursor || "");
      setDeltas(pulled.items || []);
    } catch (err) {
      const apiErr = err as ApiError;
      setError(apiErr?.message || "云端同步握手暂不可用（本地研究功能仍完整可用）。");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    void runHandshakeAndPull();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const handlePushDraft = async () => {
    setPushing(true);
    setError(null);
    const opId = `op-ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    try {
      const res = await postSyncPush({
        operation_id: opId,
        object_type: "research_draft",
        object_id: draftId.trim() || "draft-nvda-research",
        base_version: draftBaseVersion,
        payload: {
          title: draftTitle,
          note: draftNote,
          updated_from: runtimeMode,
        },
      });
      setDraftBaseVersion(res.cloud_version);
      setConflict(null);
      toast({
        tone: "success",
        title: `研究草稿已同步（版本 v${res.cloud_version}）`,
        description: `幂等操作号 ${res.operation_id}`,
      });
      await runHandshakeAndPull();
    } catch (err) {
      const apiErr = err as ApiError;
      const parsedConflict = extractSyncConflictFromError(apiErr);
      if (parsedConflict) {
        setConflict(parsedConflict);
        toast({
          tone: "warn",
          title: "检测到版本冲突（HTTP 409 SYNC_VERSION_CONFLICT）",
          description: "已并排展示本地草稿与云端版本，请人工裁决后重新提交。",
        });
      } else {
        setError(apiErr?.message || "同步推送失败");
        toast({ tone: "danger", title: "同步推送失败", description: apiErr?.message });
      }
    } finally {
      setPushing(false);
    }
  };

  const handleResolveConflict = async (
    strategy: "keep_local" | "accept_cloud" | "merge_local_over_cloud",
  ) => {
    if (!conflict) return;
    setResolving(true);
    try {
      const resolved = buildResolvedDraftPayload(conflict, strategy);
      if (strategy === "accept_cloud") {
        setDraftBaseVersion(conflict.cloud_version);
        if (typeof resolved.payload.title === "string") setDraftTitle(resolved.payload.title);
        if (typeof resolved.payload.note === "string") setDraftNote(resolved.payload.note);
        setConflict(null);
        toast({
          tone: "info",
          title: `已采纳云端版本 v${conflict.cloud_version}`,
          description: "本地草稿已更新为云端内容。",
        });
        return;
      }
      const opId = `op-resolve-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await postSyncPush({
        operation_id: opId,
        object_type: conflict.object_type,
        object_id: conflict.object_id,
        base_version: resolved.base_version,
        payload: resolved.payload,
      });
      setDraftBaseVersion(res.cloud_version);
      setConflict(null);
      toast({
        tone: "success",
        title: `冲突已解决并提交至 v${res.cloud_version}`,
        description: "已基于最新云端基线版本完成幂等同步。",
      });
      await runHandshakeAndPull();
    } catch (err) {
      const apiErr = err as ApiError;
      const nextConflict = extractSyncConflictFromError(apiErr);
      if (nextConflict) {
        setConflict(nextConflict);
      }
      toast({
        tone: "danger",
        title: "冲突解决提交失败",
        description: apiErr?.message || "云端版本再次变更，请复核对比。",
      });
    } finally {
      setResolving(false);
    }
  };

  const diffRows = useMemo(
    () => (conflict ? computeDraftFieldDiff(conflict.local_draft, conflict.cloud_draft) : []),
    [conflict],
  );

  if (!open || typeof document === "undefined") return null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3" role="presentation">
      <div
        className="absolute inset-0 bg-[#112440]/50 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="本地-云端版本化同步与 HTTP 409 冲突对比中心"
        className="glass-card-dense relative z-10 flex max-h-[88vh] w-full max-w-[780px] flex-col overflow-hidden border border-lineStrong bg-panelSolid shadow-raised"
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2">
            <ArrowLeftRight className="h-4 w-4 text-accent" aria-hidden />
            <div>
              <h2 className="text-body font-semibold text-ink">
                本地-云端版本化同步（/api/sync · Schema v1.1）
              </h2>
              <p className="text-nano text-muted">
                仅同步自选、偏好与研究草稿；策略版本、风控规则与实盘授权为云端权威只读（403 保护）
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              loading={loading}
              onClick={() => void runHandshakeAndPull()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              增量拉取
            </Button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭同步窗口"
              className="pressable rounded-pill p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>

        <div className="space-y-3 overflow-y-auto p-4 text-micro">
          {/* Handshake Status Strip */}
          {handshake ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/70 px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Cloud className="h-4 w-4 text-accent" aria-hidden />
                <Pill tone={handshake.compatible ? "positive" : "caution"}>
                  {handshake.compatible ? "协议兼容" : "需升级客户端"}
                </Pill>
                <span className="num text-inkSoft">
                  服务端 v{handshake.server_version} · Schema {handshake.schema_version}
                </span>
                <Badge tone="neutral">游标 {cursor || "初始"}</Badge>
              </div>
              <div className="flex flex-wrap items-center gap-1 text-nano text-muted">
                <span>可同步: {handshake.allowed_sync_objects.join(", ")}</span>
              </div>
            </div>
          ) : null}

          {error ? (
            <Notice tone="warn" title="云端同步状态提示">
              {error}
            </Notice>
          ) : null}

          {/* HTTP 409 SYNC_VERSION_CONFLICT Side-by-Side Diff Panel */}
          {conflict ? (
            <div className="space-y-3 rounded-subcard border border-caution/50 bg-cautionSoft/25 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <GitCompare className="h-4 w-4 text-caution" aria-hidden />
                  <span className="text-label font-semibold text-ink">
                    HTTP 409 版本冲突对比（SYNC_VERSION_CONFLICT）
                  </span>
                </div>
                <div className="flex items-center gap-1.5 text-nano">
                  <Badge tone="caution">本地基线 v{conflict.base_version}</Badge>
                  <Badge tone="accent">云端最新 v{conflict.cloud_version}</Badge>
                </div>
              </div>

              <div className="overflow-x-auto rounded-control border border-line bg-panelSolid">
                <table className="w-full border-collapse text-left text-micro">
                  <thead>
                    <tr className="border-b border-line bg-panelAlt/80 text-nano text-muted">
                      <th className="px-2.5 py-1.5">字段</th>
                      <th className="px-2.5 py-1.5">本地草稿（Local Draft）</th>
                      <th className="px-2.5 py-1.5">云端版本（Cloud Draft v{conflict.cloud_version}）</th>
                      <th className="px-2.5 py-1.5">差异</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {diffRows.map((row) => (
                      <tr
                        key={row.field}
                        className={clsx(row.status !== "same" && "bg-cautionSoft/20")}
                      >
                        <td className="num px-2.5 py-1.5 font-semibold text-ink">{row.field}</td>
                        <td className="px-2.5 py-1.5 text-inkSoft">
                          {row.localValue === undefined ? "—" : JSON.stringify(row.localValue)}
                        </td>
                        <td className="px-2.5 py-1.5 text-inkSoft">
                          {row.cloudValue === undefined ? "—" : JSON.stringify(row.cloudValue)}
                        </td>
                        <td className="px-2.5 py-1.5">
                          <Badge
                            tone={
                              row.status === "same"
                                ? "neutral"
                                : row.status === "changed"
                                  ? "caution"
                                  : "accent"
                            }
                          >
                            {row.status === "same"
                              ? "一致"
                              : row.status === "changed"
                                ? "冲突"
                                : row.status === "local_only"
                                  ? "仅本地"
                                  : "仅云端"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={resolving}
                  onClick={() => void handleResolveConflict("accept_cloud")}
                >
                  采纳云端版本 (v{conflict.cloud_version})
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  loading={resolving}
                  onClick={() => void handleResolveConflict("merge_local_over_cloud")}
                >
                  合并字段并提交 v{conflict.cloud_version + 1}
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  loading={resolving}
                  onClick={() => void handleResolveConflict("keep_local")}
                >
                  保留本地草稿覆盖提交
                </Button>
              </div>
            </div>
          ) : null}

          {/* Syncable Research Draft Push Composer */}
          <div className="space-y-2 rounded-subcard border border-line bg-panelSolid p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-ink">同步研究草稿（幂等 operation_id · 冲突自动对比）</span>
              <span className="num text-nano text-muted">当前基线版本 v{draftBaseVersion}</span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                value={draftId}
                onChange={(e) => setDraftId(e.target.value)}
                placeholder="草稿 ID"
                aria-label="同步草稿标识"
                className="num rounded-control border border-lineStrong bg-panelAlt px-2.5 py-1.5 text-micro text-ink"
              />
              <input
                value={draftTitle}
                onChange={(e) => setDraftTitle(e.target.value)}
                placeholder="研究草稿标题"
                aria-label="研究草稿标题"
                className="rounded-control border border-lineStrong bg-panelAlt px-2.5 py-1.5 text-micro text-ink"
              />
            </div>
            <textarea
              rows={2}
              value={draftNote}
              onChange={(e) => setDraftNote(e.target.value)}
              aria-label="研究草稿内容"
              className="w-full rounded-control border border-lineStrong bg-panelAlt px-2.5 py-1.5 text-micro text-ink"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-nano text-muted">
                <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
                <span>正式策略/风控/实盘对象禁止从本地直接覆盖（HTTP 403）</span>
              </div>
              <Button
                size="sm"
                variant="primary"
                loading={pushing}
                onClick={() => void handlePushDraft()}
                icon={<Upload className="h-3.5 w-3.5" aria-hidden />}
              >
                推送至云端同步
              </Button>
            </div>
          </div>

          {/* Pulled Incremental Deltas */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-nano font-medium text-muted">
              <span>近期增量变更记录（/api/sync/pull）</span>
              <span className="num">共 {deltas.length} 条</span>
            </div>
            {deltas.length === 0 ? (
              <div className="rounded-control border border-line bg-panelAlt/60 px-3 py-2 text-nano text-muted">
                当前游标之后暂无新的云端增量变更。
              </div>
            ) : (
              <ul className="max-h-40 divide-y divide-line overflow-y-auto rounded-control border border-line">
                {deltas.map((d) => (
                  <li key={`${d.seq}-${d.operation_id}`} className="flex items-center justify-between gap-2 px-3 py-1.5 text-nano">
                    <div className="min-w-0">
                      <span className="font-semibold text-ink">{d.object_type}</span>
                      <span className="num ml-1.5 text-inkSoft">{d.object_id}</span>
                      <span className="num ml-1.5 text-muted">v{d.version}</span>
                    </div>
                    <span className="inline-flex items-center gap-1 text-positive">
                      <CheckCircle2 className="h-3 w-3" aria-hidden />
                      #{d.seq}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {handshake && !handshake.compatible ? (
            <div className="flex items-center gap-1.5 rounded-control border border-caution/40 bg-cautionSoft/40 px-3 py-2 text-nano text-caution">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>客户端协议版本低于服务端最低要求，部分同步特性已降级，但不影响本地离线研究。</span>
            </div>
          ) : null}
        </div>
      </div>
    </div>,
    document.body,
  );
}
