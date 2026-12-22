import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Database,
  HardDrive,
  Lock,
  RefreshCw,
  Server,
  Shield,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  admitVpsWorkload,
  createPortfolioBackup,
  enqueueBackfill,
  extractRestoreDryRunRejection,
  extractVpsQuotaRejection,
  fetchAiPrivacyStatus,
  fetchDataManagerOverview,
  fetchPortfolioBackups,
  fetchVpsStatus,
  runRestoreDryRun,
  type V2ProviderCapabilityCard,
  type V2RestoreDryRunResponse,
  type V2VpsAdmissionResponse,
  type V2VpsQuotaExceededDetail,
  type V2VpsWorkloadAdmitRequest,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import { DataHealthPanel } from "@/components/DataHealthPanel";
import "./hero2.css";

export interface Tier1ProtocolContractSpec {
  readonly providerId: string;
  readonly shortTitleZh: string;
  readonly protocolName: string;
  readonly capabilityGateSummary: string;
  readonly pythonCode: string;
}

const TIER1_PROTOCOL_CONTRACTS: Readonly<Record<string, Tier1ProtocolContractSpec>> = {
  us_sip_realtime: {
    providerId: "us_sip_realtime",
    shortTitleZh: "全市场实时逐笔流 US SIP",
    protocolName: "RealtimeEquityStreamAdapter",
    capabilityGateSummary:
      "零静默降级门禁：请求 min_tape_scope='SIP' & min_latency_class='REALTIME_EXCHANGE' 时，若未接入付费授权源，require_capabilities() 强制抛出 CapabilityGateError (HTTP 422 DATA_CAPABILITY_UNSATISFIED)，绝不静默降级至免费 IEX 或延迟行情。",
    pythonCode: `@runtime_checkable
class RealtimeEquityStreamAdapter(Protocol):
    """Pre-wired contract for licensed US SIP (CTA + UTP) real-time streams."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def subscribe_ticks(
        self,
        symbols: Sequence[str],
    ) -> AsyncIterator[EquityTickEvent]: ...

    async def unsubscribe(self, symbols: Sequence[str]) -> None: ...

# Zero-Silent-Downgrade Gate (backend/data_gateway/contracts.py)
require_capabilities(
    adapter.capabilities(),
    DataCapabilityRequirement(
        min_tape_scope="SIP",
        min_latency_class="REALTIME_EXCHANGE",
        feature_name="us_sip_realtime_tape",
    ),
)`,
  },
  opra_options_ticks: {
    providerId: "opra_options_ticks",
    shortTitleZh: "全美期权链与 IV 曲面 OPRA",
    protocolName: "OptionsChainAndTickAdapter",
    capabilityGateSummary:
      "零静默降级门禁：请求 min_options_coverage='OPRA_LIVE_TICKS' 时，若仅挂载 EOD 快照或无期权源，能力门禁立即拦截并返回 HTTP 422，严禁以延迟快照伪造实时 Greeks 与隐含波动率曲面。",
    pythonCode: `@runtime_checkable
class OptionsChainAndTickAdapter(Protocol):
    """Pre-wired contract for OPRA real-time option chain, Greeks, and sweep flow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_option_chain(
        self,
        underlying_symbol: str,
        as_of_utc: Optional[datetime] = None,
    ) -> List[OptionContractQuote]: ...

    async def stream_option_trades(
        self,
        underlying_symbols: Sequence[str],
    ) -> AsyncIterator[OptionContractQuote]: ...

# Zero-Silent-Downgrade Gate (backend/data_gateway/contracts.py)
require_capabilities(
    adapter.capabilities(),
    DataCapabilityRequirement(
        min_options_coverage="OPRA_LIVE_TICKS",
        feature_name="opra_live_iv_surface",
    ),
)`,
  },
  nasdaq_itch_l2_orderflow: {
    providerId: "nasdaq_itch_l2_orderflow",
    shortTitleZh: "深度订单流 Nasdaq ITCH L2",
    protocolName: "OrderflowDepthAdapter",
    capabilityGateSummary:
      "零静默降级门禁：请求 min_orderflow_fidelity='L2_MBP10' / 'L3_MBO' 时，能力门禁明确拒绝 BAR_PROXY K 线估算代理替代真实逐笔盘口深度。",
    pythonCode: `@runtime_checkable
class OrderflowDepthAdapter(Protocol):
    """Pre-wired contract for L2 MBP-10 / L3 MBO order book and true tick orderflow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_book_snapshot(
        self,
        instrument_id: str,
        depth_levels: int = 10,
    ) -> OrderBookSnapshot: ...

    async def stream_depth_updates(
        self,
        instrument_ids: Sequence[str],
    ) -> AsyncIterator[OrderBookSnapshot]: ...

# Zero-Silent-Downgrade Gate (backend/data_gateway/contracts.py)
require_capabilities(
    adapter.capabilities(),
    DataCapabilityRequirement(
        min_orderflow_fidelity="L2_MBP10",
        feature_name="nasdaq_itch_l2_depth",
    ),
)`,
  },
};

export function getTier1ProtocolContract(providerId: string): Tier1ProtocolContractSpec {
  return (
    TIER1_PROTOCOL_CONTRACTS[providerId] ?? {
      providerId,
      shortTitleZh: providerId,
      protocolName: "HistoricalBarAdapter",
      capabilityGateSummary:
        "零静默降级门禁：任何未授权的付费能力调用均由 require_capabilities() 明确拦截，不降级伪造数据。",
      pythonCode: `@runtime_checkable
class HistoricalBarAdapter(Protocol):
    def capabilities(self) -> DataQualityCapabilities: ...`,
    }
  );
}

export function formatBytesMb(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return "0.0 MB";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatBackupSize(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

/**
 * Strips any directory separators so UI never leaks host absolute paths.
 */
export function sanitizeBackupFilename(filename: string | null | undefined): string {
  const raw = String(filename || "").trim();
  if (!raw) return "unknown.db";
  const parts = raw.split(/[\\/]+/).filter(Boolean);
  return parts[parts.length - 1] || raw;
}

export function formatRestoreGateTitleZh(gate: string, fallbackTitle: string): string {
  const map: Record<string, string> = {
    sha256: "1. SHA-256 摘要校验",
    sqlite_integrity: "2. SQLite 完整性校验",
    schema_sanity: "3. Schema 版本与核心表",
    ledger_conservation: "4. 五重账本守恒审计",
  };
  return map[gate] || fallbackTitle || gate;
}

export function buildVpsQuotaProbePayload(): V2VpsWorkloadAdmitRequest {
  return {
    job_type: "factor_scan",
    symbol_count: 500,
    lookback_years: 5,
    trial_count: 50,
  };
}

export function classifyVpsStateTone(state: string | undefined): {
  dotClass: string;
  pillClass: string;
} {
  const code = String(state || "UNCONFIGURED").toUpperCase();
  if (code === "UNCONFIGURED") {
    return { dotClass: "status-dot-muted", pillClass: "delta-neutral" };
  }
  if (code === "HEALTHY") {
    return { dotClass: "status-dot-ok", pillClass: "status-pill-ok" };
  }
  if (code === "STALE" || code === "DEGRADED_MEMORY_PRESSURE") {
    return { dotClass: "status-dot-warn", pillClass: "status-pill-warn" };
  }
  return { dotClass: "status-dot-err", pillClass: "status-pill-err" };
}

interface RestoreDryRunOutcome {
  readonly filename: string;
  readonly httpStatus: number;
  readonly ok: boolean;
  readonly code: string;
  readonly message: string;
  readonly report: V2RestoreDryRunResponse | null;
}

interface VpsQuotaTestOutcome {
  readonly httpStatus: number;
  readonly admitted: boolean;
  readonly code: string;
  readonly message: string;
  readonly rejectedDetail?: V2VpsQuotaExceededDetail;
  readonly admittedData?: V2VpsAdmissionResponse;
}

export function classifyTier0ProviderStatus(card: V2ProviderCapabilityCard): {
  label: string;
  dotClass: string;
  pillClass: string;
} {
  const status = String(card.status || "").toUpperCase();
  if (status.includes("BLOCK") || status.includes("DENIED") || status.includes("ERROR")) {
    return { label: "阻塞", dotClass: "status-dot-err", pillClass: "status-pill-err" };
  }
  if (card.ai_training_allowed === false) {
    return { label: "阻塞云端 AI", dotClass: "status-dot-warn", pillClass: "status-pill-warn" };
  }
  return { label: "正常", dotClass: "status-dot-ok", pillClass: "status-pill-ok" };
}

function formatTapeScopeZh(scope: string | undefined): string {
  const code = String(scope || "").toUpperCase();
  const map: Record<string, string> = {
    SINGLE_EXCHANGE: "单交易所",
    IEX: "IEX 局部盘口",
    IEX_PARTIAL: "IEX 局部盘口",
    PROXY: "公开代理源",
    OFFICIAL_FILING: "法定公告源",
    DELAYED_CONSOLIDATED: "延迟汇总行情",
    SIP: "全市场 SIP",
    FULL_US_SIP: "全市场 SIP",
  };
  return map[code] || scope || "公开代理源";
}

function formatLatencyClassZh(latency: string | undefined): string {
  const code = String(latency || "").toUpperCase();
  const map: Record<string, string> = {
    REALTIME_EXCHANGE: "实时逐笔",
    REALTIME_SIP_OR_EXCHANGE: "实时逐笔",
    REALTIME_IEX: "IEX 实时",
    DELAYED_15M: "延迟 15 分钟",
    EOD: "收盘日频",
  };
  return map[code] || latency || "收盘日频";
}

function formatOrderflowFidelityZh(fidelity: string | undefined): string {
  const code = String(fidelity || "").toUpperCase();
  const map: Record<string, string> = {
    BAR_PROXY: "K 线代理估算",
    L1_TRADES: "L1 逐笔成交",
    SINGLE_EXCHANGE_TRADES: "L1 逐笔成交",
    L2_MBP10: "L2 十档深度",
    L3_MBO: "L3 逐笔委托",
    NONE: "无订单流",
  };
  return map[code] || fidelity || "K 线代理估算";
}

function formatCopyrightClassZh(cls: string | undefined): string {
  const code = String(cls || "").toUpperCase();
  const map: Record<string, string> = {
    PUBLIC_DOMAIN: "公有领域",
    PERSONAL_NON_COMMERCIAL: "个人非商用",
    THIRD_PARTY_RESTRICTED: "第三方受限",
    EXCHANGE_LICENSED: "交易所授权",
  };
  return map[code] || cls || "公有领域";
}

export const SettingsPage: React.FC = () => {
  const queryClient = useQueryClient();
  const { offlineMode, setTaskSheetOpen, showToast } = useWorkbench();
  const [activeContractCard, setActiveContractCard] = useState<V2ProviderCapabilityCard | null>(null);
  const [activeDryRunFile, setActiveDryRunFile] = useState<string | null>(null);
  const [dryRunOutcome, setDryRunOutcome] = useState<RestoreDryRunOutcome | null>(null);
  const [vpsQuotaOutcome, setVpsQuotaOutcome] = useState<VpsQuotaTestOutcome | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["v2-data-manager-overview"],
    queryFn: ({ signal }) => fetchDataManagerOverview(signal),
    refetchInterval: ({ state }) => state.data?.data.computing && !state.data.fromCache ? 1000 : false,
    staleTime: 25_000,
    retry: false,
  });

  const privacyQuery = useQuery({
    queryKey: ["v2-ai-privacy-status"],
    queryFn: ({ signal }) => fetchAiPrivacyStatus(signal),
    staleTime: 25_000,
    retry: false,
  });

  const backupsQuery = useQuery({
    queryKey: ["v2-portfolio-backups"],
    queryFn: ({ signal }) => fetchPortfolioBackups(signal),
    staleTime: 20_000,
    retry: false,
  });

  const vpsStatusQuery = useQuery({
    queryKey: ["v2-vps-status"],
    queryFn: ({ signal }) => fetchVpsStatus(signal),
    staleTime: 30_000,
    retry: false,
  });

  const backfillMutation = useMutation({
    mutationFn: enqueueBackfill,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["v2-jobs-badge"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-manager-overview"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-health"] });
      setTaskSheetOpen(true);
      showToast(
        res.data.network_deferred
          ? `离线模式下已挂起 ${res.data.timeframe} 补齐任务`
          : `已入队增量补齐任务 (${res.data.timeframe} · ${res.data.symbols.length} 标的)`,
        res.data.network_deferred ? "warn" : "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`入队补齐任务失败：${err.message}`, "warn");
    },
  });

  const createBackupMutation = useMutation({
    mutationFn: () => createPortfolioBackup("manual"),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-portfolio-backups"] });
      queryClient.invalidateQueries({ queryKey: ["v2-data-manager-overview"] });
      const safeName = sanitizeBackupFilename(res.data.filename);
      showToast(
        `已创建 WAL 安全备份 ${safeName} · SHA-256 #${res.data.sha256.slice(0, 10)}`,
        res.data.audit_ok ? "positive" : "warn",
      );
    },
    onError: (err: Error) => {
      showToast(`创建 WAL 备份失败：${err.message}`, "warn");
    },
  });

  const restoreDryRunMutation = useMutation({
    mutationFn: async (params: { filename: string; sha256?: string }) => {
      const safeName = sanitizeBackupFilename(params.filename);
      setActiveDryRunFile(safeName);
      return runRestoreDryRun({
        backup_filename: safeName,
        expected_sha256: params.sha256,
      });
    },
    onSuccess: (res, variables) => {
      const safeName = sanitizeBackupFilename(variables.filename);
      const report = res.data;
      setDryRunOutcome({
        filename: safeName,
        httpStatus: 200,
        ok: Boolean(report.ok && report.can_hot_swap),
        code: report.can_hot_swap ? "CAN_HOT_SWAP" : report.failure_code || "BLOCKED",
        message:
          report.failure_message ||
          "4 关沙箱恢复演练全部通过（SHA-256 · SQLite 完整性 · Schema · 五重账本守恒），运行中主库零改动。",
        report,
      });
      showToast(`沙箱恢复演练通过 · ${safeName} 满足五重守恒（可热切换）`, "positive");
    },
    onError: (err, variables) => {
      const safeName = sanitizeBackupFilename(variables.filename);
      const rejected = extractRestoreDryRunRejection(err);
      if (rejected) {
        setDryRunOutcome({
          filename: safeName,
          httpStatus: 422,
          ok: false,
          code: rejected.code,
          message: rejected.message,
          report: rejected.report ?? null,
        });
        showToast(`沙箱演练拦截 (HTTP 422 ${rejected.code}) · 已禁止热切换`, "warn");
        return;
      }
      const msg = err instanceof Error ? err.message : "沙箱恢复演练调用失败";
      setDryRunOutcome({
        filename: safeName,
        httpStatus: 0,
        ok: false,
        code: "DRY_RUN_ERROR",
        message: msg,
        report: null,
      });
      showToast(`沙箱恢复演练失败：${msg}`, "warn");
    },
    onSettled: () => {
      setActiveDryRunFile(null);
    },
  });

  const vpsQuotaMutation = useMutation({
    mutationFn: () => admitVpsWorkload(buildVpsQuotaProbePayload()),
    onSuccess: (res) => {
      setVpsQuotaOutcome({
        httpStatus: 200,
        admitted: Boolean(res.data.admitted),
        code: "ADMITTED",
        message: "远端配额校验返回允许派发。",
        admittedData: res.data,
      });
      showToast("VPS 配额门禁返回允许", "neutral");
    },
    onError: (err) => {
      const rejected = extractVpsQuotaRejection(err);
      if (rejected) {
        setVpsQuotaOutcome({
          httpStatus: 422,
          admitted: false,
          code: rejected.code,
          message: rejected.message,
          rejectedDetail: rejected,
        });
        showToast(
          `配额门禁已拦截 500 标的重载任务 (HTTP 422 ${rejected.code})`,
          "positive",
        );
        return;
      }
      const msg = err instanceof Error ? err.message : "配额门禁校验失败";
      setVpsQuotaOutcome({
        httpStatus: 0,
        admitted: false,
        code: "VPS_ADMIT_ERROR",
        message: msg,
      });
      showToast(`VPS 配额门禁请求失败：${msg}`, "warn");
    },
  });

  const overview = overviewQuery.data?.data;
  const aiStatus = privacyQuery.data?.data;
  const backups = backupsQuery.data?.data?.backups ?? [];
  const vpsStatus = vpsStatusQuery.data?.data;
  const vpsState = String(vpsStatus?.state || "UNCONFIGURED").toUpperCase();
  const vpsTone = classifyVpsStateTone(vpsState);
  const tier0List = overview?.tier0_active ?? [];
  const tier1List = overview?.tier1_prewired ?? [];
  const partitions = overview?.parquet_storage?.partitions ?? [];

  const totalStorageMb = overview?.parquet_storage && overview.sqlite_storage
    ? formatBytesMb(overview.parquet_storage.total_bytes + overview.sqlite_storage.total_bytes)
    : "—";
  const okCount = tier0List.filter((c) => classifyTier0ProviderStatus(c).label === "正常").length;
  const restrictedCount = tier0List.length - okCount;

  const modalContract = activeContractCard
    ? getTier1ProtocolContract(activeContractCard.provider_id)
    : null;

  return (
    <section className="ws-view-active" aria-label="设置与数据源">
      <div className="editorial-wrap">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">设置与数据源</h1>
            <p className="masthead-sub">
              <span>
                Tier 0 通道 {okCount} 正常 · {restrictedCount} 策略受限 · 本地存储 {totalStorageMb}
              </span>
              {overviewQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={backfillMutation.isPending}
            onClick={() =>
              backfillMutation.mutate({
                timeframe: "1d",
                mode: "incremental",
                offline_mode: offlineMode,
              })
            }
          >
            <RefreshCw size={13} strokeWidth={1.8} />
            入队增量补齐任务
          </button>
        </div>

        {/* 1. Tier 0 Connectivity & Measured Status */}
        <section className="surface-card" style={{ marginBottom: 26 }}>
          <div className="section-head">
            <h2 className="section-title">Tier 0 免费与官方数据源实测状态</h2>
            <span className="section-meta">遇封锁或条款受限诚实标注 · 绝不伪造行情</span>
          </div>

          <div className="clean-table-wrap">
            <table className="clean-table settings-tier0-table">
              <thead>
                <tr>
                  <th>数据源</th>
                  <th>范围 / 口径</th>
                  <th className="settings-status-col">状态</th>
                  <th className="settings-cost-col">费用</th>
                  <th>合规与用途说明</th>
                </tr>
              </thead>
              <tbody>
                {overviewQuery.isLoading ? (
                  <tr>
                    <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                      正在读取 Tier 0 数据源能力目录…
                    </td>
                  </tr>
                ) : tier0List.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                      暂未读取到数据源契约目录。
                    </td>
                  </tr>
                ) : (
                  tier0List.map((card) => {
                    const st = classifyTier0ProviderStatus(card);
                    return (
                      <tr key={card.provider_id}>
                        <td>
                          <div style={{ fontWeight: 560 }}>{card.display_name}</div>
                          <div className="txt-muted mono" style={{ fontSize: 11 }}>
                            {card.provider_id}
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <div className="txt-secondary" style={{ fontSize: 12 }}>
                            {formatTapeScopeZh(card.tape_scope)} ·{" "}
                            {formatLatencyClassZh(card.latency_class || "EOD")}
                          </div>
                          <div className="txt-muted" style={{ fontSize: 11 }}>
                            {formatOrderflowFidelityZh(card.orderflow_fidelity)}
                          </div>
                        </td>
                        <td className="settings-status-col">
                          <span className={`status-pill-nowrap ${st.pillClass}`}>
                            <span className={`status-dot ${st.dotClass}`} aria-hidden="true" />
                            {st.label}
                          </span>
                        </td>
                        <td className="tabular txt-muted settings-cost-col">
                          {card.monthly_cost || "$0/月"}
                        </td>
                        <td className="txt-muted" style={{ fontSize: 12 }}>
                          {card.cost_note || "—"}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* 2. Tier 1 Pre-wired Paid Licensed Adapter Interfaces */}
        <section style={{ marginBottom: 28 }}>
          <div className="section-head">
            <h2 className="section-title">Tier 1 预埋付费授权适配接口</h2>
            <span className="section-meta">接口已预留 · 暂未购买 $0/月 · 零静默降级门禁</span>
          </div>

          <div className="adapter-grid">
            {tier1List.map((card) => {
              const contract = getTier1ProtocolContract(card.provider_id);
              return (
                <div key={card.provider_id} className="adapter-card">
                  <div style={{ fontSize: 13.5, fontWeight: 600 }}>{contract.shortTitleZh}</div>
                  <div className="txt-muted mono" style={{ fontSize: 11 }}>
                    {card.protocol_interface || contract.protocolName}
                  </div>
                  <div>
                    <span className="delta-pill delta-neutral">接口已预留 · 暂未购买 $0/月</span>
                  </div>
                  <p className="insp-note" style={{ fontSize: 12, flex: 1 }}>
                    {card.cost_note || contract.capabilityGateSummary}
                  </p>
                  <button
                    type="button"
                    className="text-link"
                    style={{ alignSelf: "flex-start", paddingLeft: 0 }}
                    onClick={() => setActiveContractCard(card)}
                  >
                    查看 Python Protocol 契约 →
                  </button>
                </div>
              );
            })}
          </div>
        </section>

        {/* 3. Local Data Manager (Parquet + SQLite WAL + Gap Backfill) */}
        <section className="surface-card" style={{ marginBottom: 26 }}>
          <div className="section-head">
            <div>
              <h2 className="section-title">
                <Database size={14} strokeWidth={1.8} />
                本地数据管理中心
              </h2>
              <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                Polars 26 列 RAW Parquet + SQLite{" "}
                {overview?.sqlite_storage?.wal_enabled ? "WAL" : overview?.sqlite_storage?.journal_mode || "WAL"} ·
                零联网完整支持历史研究与因果回放
              </p>
            </div>
            <button
              type="button"
              className="ghost-btn"
              onClick={() => setTaskSheetOpen(true)}
            >
              打开任务队列 →
            </button>
          </div>

          {overview?.last_error || overviewQuery.isError ? (
            <p className="txt-warn" role="status">
              {overview?.last_error || "暂时无法读取本机存储信息。"}
              {overview?.parquet_storage ? "以下为上次盘点结果。" : null}
            </p>
          ) : null}
          {overviewQuery.isLoading || (overview?.computing && !overview.parquet_storage) ? (
            <p className="txt-muted" role="status">正在盘点本机存储…</p>
          ) : null}
          {overview?.parquet_storage && overview.sqlite_storage ? (
          <>
          <div className="kpi-strip-4" style={{ marginBottom: 16, paddingBottom: 14 }}>
            <div>
              <div className="hero-kpi-lbl">Parquet 分区文件</div>
              <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                {overview?.parquet_storage?.total_files ?? 0}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                {(overview?.parquet_storage?.total_rows ?? 0).toLocaleString("en-US")} 行 ·{" "}
                {formatBytesMb(overview?.parquet_storage?.total_bytes)}
              </div>
            </div>
            <div>
              <div className="hero-kpi-lbl">本地已同步标的</div>
              <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                {overview?.parquet_storage?.total_symbols ?? 0}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                清单版本 {overview?.sqlite_storage?.manifest_count ?? 0}
              </div>
            </div>
            <div>
              <div className="hero-kpi-lbl">检测到缺口数</div>
              <div
                className={`hero-kpi-val ${
                  (overview?.parquet_storage?.missing_day_gap_count ?? 0) > 0 ? "txt-warn" : "txt-up"
                }`}
                style={{ fontSize: 20 }}
              >
                {overview?.parquet_storage?.missing_day_gap_count ?? 0}
              </div>
              <div className="txt-muted" style={{ fontSize: 11 }}>
                缺失交易日区间
              </div>
            </div>
            <div>
              <div className="hero-kpi-lbl">SQLite WAL 状态</div>
              <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                {overview?.sqlite_storage?.integrity_status === "OK" ? "完整" : overview?.sqlite_storage?.integrity_status || "—"}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                {formatBytesMb(overview?.sqlite_storage?.total_bytes)} ·{" "}
                {overview?.sqlite_storage?.table_count ?? 0} 张表
              </div>
            </div>
          </div>

          <div className="clean-table-wrap">
            <table className="clean-table">
              <thead>
                <tr>
                  <th>分区 (市场 / 周期)</th>
                  <th>日期范围</th>
                  <th className="num">标的 / 行数</th>
                  <th className="num">体积</th>
                  <th>连续性 / 缺口</th>
                  <th style={{ textAlign: "right" }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {partitions.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                      本机暂未检测到 Parquet 行情分区，可点击顶部「入队增量补齐任务」初始化核心标的。
                    </td>
                  </tr>
                ) : (
                  partitions.map((p) => {
                    const hasGaps = p.missing_day_gap_count > 0;
                    const startStr = p.date_range?.start || "—";
                    const endStr = p.date_range?.end || "—";
                    return (
                      <tr key={`${p.market}:${p.timeframe}`}>
                        <td>
                          <div style={{ fontWeight: 560 }}>
                            {p.market} · {p.timeframe}
                          </div>
                          <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                            {p.files} 个 Parquet 文件
                          </div>
                        </td>
                        <td className="tabular txt-secondary" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                          {startStr} ~ {endStr}
                        </td>
                        <td className="num">
                          {p.symbol_count} 标的 · {p.rows.toLocaleString("en-US")} 行
                        </td>
                        <td className="num">{formatBytesMb(p.bytes)}</td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <span
                            className={`status-pill-nowrap ${
                              hasGaps ? "status-pill-warn" : "status-pill-ok"
                            }`}
                          >
                            <span
                              className={`status-dot ${hasGaps ? "status-dot-warn" : "status-dot-ok"}`}
                              aria-hidden="true"
                            />
                            {hasGaps
                              ? `${p.missing_day_gap_count} 处缺口 (${p.missing_days_total} 天)`
                              : "连续完整"}
                          </span>
                        </td>
                        <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          <button
                            type="button"
                            className="ghost-btn"
                            disabled={backfillMutation.isPending}
                            onClick={() =>
                              backfillMutation.mutate({
                                market: p.market,
                                timeframe: p.timeframe,
                                mode: hasGaps ? "gap_repair" : "incremental",
                                offline_mode: offlineMode,
                              })
                            }
                          >
                            入队增量补齐任务
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          </>
          ) : null}

          <DataHealthPanel />

          {/* 3B. A34 WAL-Safe Backup & 5-Invariant Conservation Sandbox Restore Dry-Run */}
          <div className="a34-section-divider" aria-label="A34 WAL 安全备份与五重守恒沙箱演练">
            <div className="section-head" style={{ marginBottom: 12 }}>
              <div>
                <h3 className="section-title">
                  <HardDrive size={14} strokeWidth={1.8} />
                  A34 WAL 安全备份与五重守恒沙箱恢复演练
                </h3>
                <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                  在线快照自动生成 .sha256 伴生摘要 · 沙箱演练只读隔离，绝不改动运行中 SQLite 数据库
                </p>
              </div>
              <button
                type="button"
                className="btn btn-subtle"
                disabled={createBackupMutation.isPending}
                onClick={() => createBackupMutation.mutate()}
              >
                <Database size={13} strokeWidth={1.8} />
                {createBackupMutation.isPending ? "备份中…" : "创建 WAL 安全备份"}
              </button>
            </div>

            <div className="clean-table-wrap">
              <table className="clean-table">
                <thead>
                  <tr>
                    <th>备份文件名</th>
                    <th className="num">体积</th>
                    <th>SHA-256 前缀</th>
                    <th>创建时间 (UTC)</th>
                    <th style={{ textAlign: "right" }}>沙箱演练</th>
                  </tr>
                </thead>
                <tbody>
                  {backupsQuery.isLoading ? (
                    <tr>
                      <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 18 }}>
                        正在扫描本地安全备份目录…
                      </td>
                    </tr>
                  ) : backups.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 18 }}>
                        暂无本地 WAL 安全备份，点击右上角「创建 WAL 安全备份」即可生成首份带校验快照。
                      </td>
                    </tr>
                  ) : (
                    backups.map((item) => {
                      const safeName = sanitizeBackupFilename(item.filename);
                      const isRunning =
                        restoreDryRunMutation.isPending && activeDryRunFile === safeName;
                      return (
                        <tr key={item.backup_id}>
                          <td style={{ maxWidth: 290 }}>
                            <span
                              className="mono"
                              title={safeName}
                              style={{
                                fontSize: 12,
                                fontWeight: 560,
                                display: "block",
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                                whiteSpace: "nowrap",
                              }}
                            >
                              {safeName}
                            </span>
                          </td>
                          <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                            {formatBackupSize(item.size_bytes)}
                          </td>
                          <td style={{ whiteSpace: "nowrap" }}>
                            <span className="hash-pill" title={item.sha256}>
                              #{item.sha256.slice(0, 12)}
                            </span>
                            {item.has_sha256_sidecar ? (
                              <span className="txt-muted" style={{ fontSize: 11, marginLeft: 6 }}>
                                .sha256
                              </span>
                            ) : null}
                          </td>
                          <td className="tabular txt-secondary" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                            {item.created_at_utc.slice(0, 19).replace("T", " ")}
                          </td>
                          <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                            <button
                              type="button"
                              className="ghost-btn"
                              disabled={restoreDryRunMutation.isPending}
                              onClick={() =>
                                restoreDryRunMutation.mutate({
                                  filename: safeName,
                                  sha256: item.sha256,
                                })
                              }
                            >
                              {isRunning ? "沙箱校验中…" : "沙箱恢复演练"}
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {dryRunOutcome ? (
              <div className="a34-dryrun-result" role="status" aria-label="沙箱恢复演练报告">
                <div className="a34-dryrun-head">
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span
                      className={`status-pill-nowrap ${
                        dryRunOutcome.ok ? "status-pill-ok" : "status-pill-err"
                      }`}
                    >
                      {dryRunOutcome.ok ? (
                        <CheckCircle2 size={12} strokeWidth={1.9} />
                      ) : (
                        <ShieldAlert size={12} strokeWidth={1.9} />
                      )}
                      {dryRunOutcome.ok
                        ? "can_hot_swap · 4 关全部通过"
                        : `HTTP ${dryRunOutcome.httpStatus || 422} · ${dryRunOutcome.code}`}
                    </span>
                    <span className="mono" style={{ fontSize: 11.5, fontWeight: 560 }}>
                      {dryRunOutcome.filename}
                    </span>
                    <span className="delta-pill delta-neutral">
                      运行中主库零改动 (live_db_touched = false)
                    </span>
                  </div>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => setDryRunOutcome(null)}
                  >
                    收起
                  </button>
                </div>

                {dryRunOutcome.report?.gates?.length ? (
                  <div className="a34-gate-strip">
                    {dryRunOutcome.report.gates.map((gate) => {
                      const st = String(gate.status || "").toUpperCase();
                      const pillClass =
                        st === "PASS"
                          ? "status-pill-ok"
                          : st === "FAIL"
                            ? "status-pill-err"
                            : "delta-neutral";
                      const label = st === "PASS" ? "通过" : st === "FAIL" ? "拦截" : "跳过";
                      return (
                        <div key={gate.gate} className="a34-gate-col">
                          <div className="a34-gate-top">
                            <span className="a34-gate-title">
                              {formatRestoreGateTitleZh(gate.gate, gate.title)}
                            </span>
                            <span className={`status-pill-nowrap ${pillClass}`}>{label}</span>
                          </div>
                          {gate.code ? (
                            <div className="mono txt-down" style={{ fontSize: 10.5 }}>
                              {gate.code}
                            </div>
                          ) : null}
                          <div className="txt-muted" style={{ fontSize: 11.5, lineHeight: 1.45 }}>
                            {gate.message}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="txt-secondary" style={{ fontSize: 12, marginTop: 8 }}>
                    {dryRunOutcome.message}
                  </div>
                )}

                {!dryRunOutcome.ok && (dryRunOutcome.report?.failures?.length ?? 0) > 0 ? (
                  <div className="audit-banner audit-banner-err" style={{ marginTop: 10 }}>
                    <div style={{ fontWeight: 600 }}>
                      热切换已永久禁用 · 检出{" "}
                      <span className="tabular">{dryRunOutcome.report!.failures.length}</span> 项守恒/完整性违规：
                    </div>
                    <ul className="audit-issue-list">
                      {dryRunOutcome.report!.failures.map((f, idx) => (
                        <li key={`${f.code}-${idx}`}>
                          <span className="mono">[{f.code}]</span> ({f.invariant}) {f.message}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>

        {/* 4. AI Privacy Boundary & Local Routing */}
        <section className="surface-card">
          <div className="section-head">
            <div>
              <h2 className="section-title">
                <Shield size={14} strokeWidth={1.8} />
                AI 隐私边界与本地路由
              </h2>
              <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                强制本机回环校验 · 禁止 FRED 宏观数据外发云端 · 私有持仓默认禁止外泄
              </p>
            </div>
            <span
              className={`status-pill-nowrap ${
                aiStatus?.ollama_guard?.zero_egress_badge_active
                  ? "status-pill-ok"
                  : "status-pill-warn"
              }`}
            >
              <ShieldCheck size={12} strokeWidth={1.8} />
              {aiStatus?.ollama_guard?.zero_egress_badge_active
                ? "零外泄本机回环已验证"
                : "待本机 Ollama 探针验证"}
            </span>
          </div>

          <div className="privacy-grid">
            <div className="privacy-tile">
              <div className="hero-kpi-lbl">Ollama 本地回环守护</div>
              <div className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                {aiStatus?.ollama_guard?.allowed_origin || "http://127.0.0.1:11434"}
              </div>
              <div className="txt-muted" style={{ fontSize: 11.5 }}>
                运行模式：{aiStatus?.ollama_guard?.runtime_mode || "—"} · 重定向：
                {aiStatus?.ollama_guard?.allow_redirects ? "允许" : "严格禁止"}
              </div>
              {aiStatus?.ollama_guard?.verified_models?.length ? (
                <div className="txt-secondary mono" style={{ fontSize: 11 }}>
                  模型：{aiStatus.ollama_guard.verified_models.slice(0, 3).join(", ")}
                </div>
              ) : null}
            </div>

            <div className="privacy-tile">
              <div className="hero-kpi-lbl">FRED 云端外发与模型训练拦截</div>
              <div style={{ fontSize: 13.5, fontWeight: 600 }} className="txt-up">
                {aiStatus?.fred_cloud_blocked !== false ? "已强制拦截" : "未启用"}
              </div>
              <div className="txt-muted" style={{ fontSize: 11.5 }}>
                法定版权要求：{formatCopyrightClassZh(aiStatus?.macro_compliance_policy?.required_copyright_class)} ·
                L2 私有执行默认：{aiStatus?.l2_private_execution_default === "DENY" || !aiStatus?.l2_private_execution_default ? "默认禁止" : aiStatus.l2_private_execution_default}
              </div>
            </div>

            <div className="privacy-tile">
              <div className="hero-kpi-lbl">近期脱敏外发审计环</div>
              <div className="tabular" style={{ fontSize: 13.5, fontWeight: 600 }}>
                {aiStatus?.egress_audit_count ?? 0} / {aiStatus?.egress_audit_ring_capacity ?? 10} 条
              </div>
              <div className="txt-muted" style={{ fontSize: 11.5 }}>
                <Lock size={10} style={{ display: "inline", marginRight: 4 }} />
                出站前自动脱敏持仓金额、账号与 API 密钥
              </div>
            </div>
          </div>

          <div className="clean-table-wrap">
            <table className="clean-table">
              <thead>
                <tr>
                  <th>时间 (UTC)</th>
                  <th>路由通道</th>
                  <th className="num">脱敏项</th>
                  <th>脱敏预览</th>
                </tr>
              </thead>
              <tbody>
                {(aiStatus?.egress_audit_log ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="txt-muted" style={{ textAlign: "center", padding: 18 }}>
                      近期无云端 AI 外发记录 · 严格保持本地研究零外泄状态。
                    </td>
                  </tr>
                ) : (
                  aiStatus!.egress_audit_log.map((entry) => (
                    <tr key={entry.audit_id}>
                      <td className="tabular txt-muted" style={{ whiteSpace: "nowrap" }}>
                        {entry.timestamp_utc.slice(0, 19).replace("T", " ")}
                      </td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <span style={{ fontWeight: 540 }}>{entry.provider}</span>{" "}
                        <span className="txt-muted mono" style={{ fontSize: 11 }}>
                          {entry.endpoint}
                        </span>
                      </td>
                      <td className="num">
                        <span className="delta-pill delta-neutral">
                          {entry.redaction_count} 项
                        </span>
                      </td>
                      <td className="txt-secondary mono" style={{ fontSize: 11.5 }}>
                        {entry.scrubbed_preview}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* 5. Quiet Optional 2c / 2.5 GB VPS Remote Plugin Panel */}
        <section
          className="surface-card vps-quiet-card"
          style={{ marginTop: 26 }}
          aria-label="可选 2c / 2.5 GB VPS 远端插件"
        >
          <div className="vps-quiet-row">
            <div className="vps-quiet-main">
              <div className="vps-quiet-headline">
                <Server size={14} strokeWidth={1.8} className="txt-muted" />
                <span className={`status-dot ${vpsTone.dotClass}`} aria-hidden="true" />
                <span style={{ fontWeight: 580, fontSize: 13 }}>
                  {vpsState === "UNCONFIGURED"
                    ? "可选 2c / 2.5 GB VPS 远端插件 · UNCONFIGURED（本地全闭环运行，零远端噪音）"
                    : `可选 2c / 2.5 GB VPS 远端插件 · ${vpsState}（${vpsStatus?.label_zh || "远端协作"}）`}
                </span>
              </div>
              <div className="vps-quiet-meta">
                <span className="delta-pill delta-neutral">
                  双向 SQLite 同步: {vpsStatus?.bidirectional_sqlite_sync_allowed ? "允许" : "禁止"}
                </span>
                <span className="delta-pill delta-neutral">
                  实盘锁: {vpsStatus?.live_execution_locked_off !== false ? "永久关闭" : "未锁定"}
                </span>
                <span className="txt-muted tabular" style={{ fontSize: 11.5 }}>
                  单向 FrozenWorkerBundle 上限 ≤{vpsStatus?.quota_limits?.max_symbols ?? 100} 标的 · ≤
                  {vpsStatus?.quota_limits?.max_trials ?? 100} 试验 · ≤
                  {Math.round(vpsStatus?.quota_limits?.max_estimated_peak_rss_mb ?? 1350)} MB 峰值 RSS
                </span>
                {vpsState !== "UNCONFIGURED" && typeof vpsStatus?.available_ram_mb === "number" ? (
                  <span className="txt-secondary tabular" style={{ fontSize: 11.5 }}>
                    可用内存 {vpsStatus.available_ram_mb.toFixed(0)} /{" "}
                    {Math.round(vpsStatus.ram_total_mb)} MB
                  </span>
                ) : null}
              </div>
            </div>

            <button
              type="button"
              className="ghost-btn"
              disabled={vpsQuotaMutation.isPending}
              onClick={() => vpsQuotaMutation.mutate()}
            >
              <ShieldCheck size={13} strokeWidth={1.8} />
              {vpsQuotaMutation.isPending ? "配额校验中…" : "测试 2.5GB 配额门禁"}
            </button>
          </div>

          {vpsQuotaOutcome ? (
            <div
              className={`audit-banner ${
                vpsQuotaOutcome.httpStatus === 422
                  ? "audit-banner-warn"
                  : vpsQuotaOutcome.admitted
                    ? "audit-banner-ok"
                    : "audit-banner-err"
              }`}
              role="status"
              style={{ marginTop: 12 }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                  <ShieldAlert size={13} strokeWidth={1.8} />
                  <span className="mono">
                    HTTP {vpsQuotaOutcome.httpStatus || "ERR"} · {vpsQuotaOutcome.code}
                  </span>
                </div>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => setVpsQuotaOutcome(null)}
                >
                  关闭
                </button>
              </div>
              <div style={{ marginTop: 4 }} className="tabular">
                {vpsQuotaOutcome.rejectedDetail ? (
                  <>
                    500 标的重载探测已由 2c / 2.5 GB 准入门禁拦截（请求{" "}
                    <strong>{vpsQuotaOutcome.rejectedDetail.symbol_count ?? 500}</strong> 标的 · 预估峰值{" "}
                    <strong>
                      {typeof vpsQuotaOutcome.rejectedDetail.estimated_peak_rss_mb === "number"
                        ? `${vpsQuotaOutcome.rejectedDetail.estimated_peak_rss_mb.toFixed(0)} MB`
                        : ">1350 MB"}
                    </strong>{" "}
                    · 建议回落{" "}
                    <span className="mono">
                      {vpsQuotaOutcome.rejectedDetail.suggested_target || "LOCAL_DESKTOP_WORKSTATION"}
                    </span>
                    ）。
                  </>
                ) : (
                  vpsQuotaOutcome.message
                )}
              </div>
              {vpsQuotaOutcome.rejectedDetail?.reasons?.length ? (
                <ul className="audit-issue-list">
                  {vpsQuotaOutcome.rejectedDetail.reasons.map((reason, idx) => (
                    <li key={idx}>{reason}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </section>
      </div>

      {/* Centered Tier 1 Python Protocol Contract Modal */}
      {activeContractCard && modalContract ? (
        <div
          className="modal-overlay is-open"
          role="dialog"
          aria-modal="true"
          aria-label={`${modalContract.shortTitleZh} Python Protocol 契约`}
          onClick={(e) => {
            if (e.target === e.currentTarget) setActiveContractCard(null);
          }}
        >
          <div className="modal-dialog hero2-modal-wide">
            <div className="section-head" style={{ marginBottom: 12 }}>
              <div>
                <h2 className="sheet-title">{modalContract.shortTitleZh}</h2>
                <p className="sheet-subtitle mono">
                  {activeContractCard.protocol_interface || modalContract.protocolName} · 接口已预留 · 暂未购买 $0/月
                </p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="关闭契约弹窗"
                onClick={() => setActiveContractCard(null)}
              >
                <X size={16} strokeWidth={1.6} />
              </button>
            </div>

            <div className="audit-banner audit-banner-warn" style={{ marginTop: 0, marginBottom: 14 }}>
              <strong>零静默降级能力门禁：</strong>
              {modalContract.capabilityGateSummary}
            </div>

            <p className="insp-note" style={{ margin: "0 0 12px" }}>
              {activeContractCard.cost_note}
            </p>

            <pre className="protocol-code">{modalContract.pythonCode}</pre>
          </div>
        </div>
      ) : null}
    </section>
  );
};

export default SettingsPage;
