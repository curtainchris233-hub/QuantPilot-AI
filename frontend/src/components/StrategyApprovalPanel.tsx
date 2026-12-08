"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import {
  Ban,
  CheckCircle2,
  KeySquare,
  Plus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  createStrategyApprovalApi,
  fetchStrategyApprovals,
  fetchStrategyLabOverview,
  revokeStrategyApprovalApi,
  type BrokerAccountItem,
  type StrategyApprovalItem,
  type StrategyLeaderboardRow,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import { resolveTradingWriteCapabilities } from "@/lib/tradingWritePolicy";
import { Collapsible, ConfirmDialog, InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  formatDateTime,
} from "@/components/ui";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export default function StrategyApprovalPanel({
  accounts,
  onChanged,
}: {
  accounts: BrokerAccountItem[];
  onChanged?: () => void;
}) {
  const { toast } = useToast();
  const { runtimeMode } = useViewer();
  const writeCaps = resolveTradingWriteCapabilities(runtimeMode);
  const [approvals, setApprovals] = useState<StrategyApprovalItem[]>([]);
  const [eligibleVersions, setEligibleVersions] = useState<StrategyLeaderboardRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokeTarget, setRevokeTarget] = useState<StrategyApprovalItem | null>(null);
  const [revoking, setRevoking] = useState(false);

  const [form, setForm] = useState({
    strategy_version_id: "",
    account_id: "",
    allowed_symbols: "NVDA, AAPL",
    max_capital: "50000",
    max_risk_per_trade_pct: "1.0",
    approved_by: "admin",
    expires_in_days: "30",
    approval_note: "",
  });

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const [appRes, labRes] = await Promise.all([
        fetchStrategyApprovals(),
        fetchStrategyLabOverview().catch(() => null),
      ]);
      setApprovals(appRes.items || []);
      const versions = (labRes?.leaderboard || []).filter((v) =>
        ["APPROVED_LIVE", "SHADOW_PASSED", "VALIDATED"].includes(v.lifecycle_state),
      );
      setEligibleVersions(versions);
      setForm((prev) => ({
        ...prev,
        strategy_version_id:
          prev.strategy_version_id ||
          (versions.find((v) => v.lifecycle_state === "APPROVED_LIVE")?.id
            ? String(versions.find((v) => v.lifecycle_state === "APPROVED_LIVE")!.id)
            : versions[0]
              ? String(versions[0].id)
              : ""),
        account_id: prev.account_id || (accounts[0] ? String(accounts[0].id) : ""),
      }));
    } catch (e) {
      setErr((e as ApiError)?.message || "加载策略实盘授权列表失败");
    } finally {
      setLoading(false);
    }
  }, [accounts]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writeCaps.canMutateApprovals) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    const verId = Number(form.strategy_version_id);
    const acctId = Number(form.account_id);
    if (!Number.isFinite(verId) || verId <= 0) {
      toast({
        tone: "warn",
        title: "请先选择已通过实盘准入的策略版本",
        description: "仅 APPROVED_LIVE 状态的策略版本可签发实盘账户授权凭据。",
      });
      return;
    }
    if (!Number.isFinite(acctId) || acctId <= 0) {
      toast({ tone: "warn", title: "请选择目标交易账户" });
      return;
    }
    setCreating(true);
    try {
      const res = await createStrategyApprovalApi({
        strategy_version_id: verId,
        account_id: acctId,
        allowed_symbols: form.allowed_symbols,
        max_capital: Number(form.max_capital) || 50000,
        max_risk_per_trade_pct: Number(form.max_risk_per_trade_pct) || 1.0,
        approved_by: form.approved_by.trim() || "admin",
        expires_in_days: Number(form.expires_in_days) || 30,
        approval_note: form.approval_note.trim() || undefined,
      });
      toast({
        tone: "success",
        title: `已签发策略实盘授权 ${res.approval.approval_uid}`,
        description: `绑定账户 #${res.approval.account_id} · 资金上限 ${fmtMoney(res.approval.max_capital, 0, "USD")}`,
      });
      setShowCreate(false);
      await loadAll();
      onChanged?.();
    } catch (ex) {
      toast({
        tone: "danger",
        title: "签发实盘授权被风控拒绝",
        description: (ex as ApiError)?.message || "请确认策略已完成 12 阶段验真与影子盘准入。",
      });
    } finally {
      setCreating(false);
    }
  };

  const handleConfirmRevoke = async () => {
    if (!revokeTarget) return;
    if (!writeCaps.canMutateApprovals) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setRevoking(true);
    try {
      const res = await revokeStrategyApprovalApi(revokeTarget.id, {
        revoked_by: "admin",
        reason: "管理员手动吊销实盘授权",
      });
      toast({
        tone: "warn",
        title: `已吊销实盘授权 ${res.approval.approval_uid}`,
        description: res.approval.halted_bots
          ? `已同步暂停 ${res.approval.halted_bots} 个关联实盘机器人。`
          : "该授权凭据已立即失效，任何新实盘开仓将被硬拦截。",
      });
      setRevokeTarget(null);
      await loadAll();
      onChanged?.();
    } catch (ex) {
      toast({
        tone: "danger",
        title: "吊销授权失败",
        description: (ex as ApiError)?.message || "请稍后重试",
      });
    } finally {
      setRevoking(false);
    }
  };

  const activeCount = approvals.filter((a) => a.is_active).length;

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-2">
            <KeySquare className="h-4 w-4 text-accent" aria-hidden />
            <span>单策略级实盘授权凭据（M4 · StrategyApproval）</span>
            <Pill tone={activeCount > 0 ? "positive" : "neutral"}>生效中 {activeCount} 项</Pill>
            <InfoTip text="即使全局开启 LIVE_AUTO，未持有有效单策略授权凭据（精确绑定策略版本、账户、白名单标的、资金上限与有效期）的策略一律硬拦截实盘开仓；策略退役或漂移超限将自动吊销凭据。" />
          </span>
        }
        description="防越权双保险：全局安全档位 + 单策略版本实盘授权书（绑定账户、标的池、资本上限、单笔风险与到期时间）。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void loadAll()}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={() => setShowCreate((v) => !v)}
              disabled={!writeCaps.canMutateApprovals}
              title={!writeCaps.canMutateApprovals ? writeCaps.frozenAdminReasonZh : undefined}
              icon={
                <Plus
                  className={clsx(
                    "h-3.5 w-3.5 transition-transform duration-fast",
                    showCreate && "rotate-45",
                  )}
                  aria-hidden
                />
              }
            >
              {showCreate ? "收起签发表单" : "签发策略实盘授权"}
            </Button>
          </div>
        }
      />

      {!writeCaps.canMutateApprovals ? (
        <div className="px-3 pb-2">
          <Notice tone="info" title="本地研究模式已禁用策略实盘授权签发与吊销">
            {writeCaps.frozenAdminReasonZh}
          </Notice>
        </div>
      ) : null}

      <Collapsible open={showCreate && writeCaps.canMutateApprovals}>
        <form
          onSubmit={handleCreate}
          className="mx-3 mb-3 space-y-3 rounded-control border border-accent/35 bg-panelAlt p-3"
        >
          <Notice tone="info">
            仅生命周期为 <code>APPROVED_LIVE</code>（已完成 12 阶段验真 + 影子盘考核 + 人工审批）的策略版本可签发实盘授权；若选择未达标版本，后端闸门将直接拦截。
          </Notice>

          <div className="grid gap-3 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">
                已验真策略版本 ID
              </label>
              {eligibleVersions.length > 0 ? (
                <select
                  value={form.strategy_version_id}
                  onChange={(e) => setForm((p) => ({ ...p, strategy_version_id: e.target.value }))}
                  className={INPUT}
                >
                  {eligibleVersions.map((v) => (
                    <option key={v.id} value={v.id}>
                      #{v.id} · {v.strategy_name} ({v.version_tag} · {v.lifecycle_state})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="number"
                  min={1}
                  value={form.strategy_version_id}
                  onChange={(e) => setForm((p) => ({ ...p, strategy_version_id: e.target.value }))}
                  placeholder="输入 APPROVED_LIVE 策略版本 ID"
                  className={clsx(INPUT, "num")}
                />
              )}
            </div>

            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">授权目标账户</label>
              <select
                value={form.account_id}
                onChange={(e) => setForm((p) => ({ ...p, account_id: e.target.value }))}
                className={INPUT}
              >
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    #{a.id} · {a.name} ({a.environment})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">
                允许交易标的白名单（逗号分隔）
              </label>
              <input
                value={form.allowed_symbols}
                onChange={(e) => setForm((p) => ({ ...p, allowed_symbols: e.target.value }))}
                placeholder="NVDA, AAPL, BTC-USDT"
                className={clsx(INPUT, "num uppercase")}
                required
              />
            </div>

            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">
                策略分配资金上限
              </label>
              <input
                type="number"
                min={100}
                step="1000"
                value={form.max_capital}
                onChange={(e) => setForm((p) => ({ ...p, max_capital: e.target.value }))}
                className={clsx(INPUT, "num")}
                required
              />
            </div>

            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">
                单笔风险上限（% 净值）
              </label>
              <input
                type="number"
                min={0.1}
                max={5}
                step="0.1"
                value={form.max_risk_per_trade_pct}
                onChange={(e) =>
                  setForm((p) => ({ ...p, max_risk_per_trade_pct: e.target.value }))
                }
                className={clsx(INPUT, "num")}
                required
              />
            </div>

            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">
                授权有效期（天）
              </label>
              <input
                type="number"
                min={1}
                max={365}
                value={form.expires_in_days}
                onChange={(e) => setForm((p) => ({ ...p, expires_in_days: e.target.value }))}
                className={clsx(INPUT, "num")}
                required
              />
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">审批人签名</label>
              <input
                value={form.approved_by}
                onChange={(e) => setForm((p) => ({ ...p, approved_by: e.target.value }))}
                placeholder="admin"
                className={INPUT}
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">审批备注（可选）</label>
              <input
                value={form.approval_note}
                onChange={(e) => setForm((p) => ({ ...p, approval_note: e.target.value }))}
                placeholder="例如：完成 30 日影子盘无漂移考核，批准小资金试运行"
                className={INPUT}
              />
            </div>
          </div>

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => setShowCreate(false)}
            >
              取消
            </Button>
            <Button
              type="submit"
              size="sm"
              variant="primary"
              loading={creating}
              icon={<ShieldCheck className="h-3.5 w-3.5" aria-hidden />}
            >
              确认签发授权书
            </Button>
          </div>
        </form>
      </Collapsible>

      {loading ? (
        <LoadingBlock label="正在读取单策略实盘授权台账…" rows={3} />
      ) : err ? (
        <ErrorBlock title="读取策略实盘授权失败" message={err} onRetry={() => void loadAll()} />
      ) : approvals.length === 0 ? (
        <EmptyBlock
          title="当前尚无已签发的单策略实盘授权"
          description="所有策略默认仅允许在模拟盘或影子盘运行；完成策略中心 12 阶段验真与影子盘晋级后，可在此签发细粒度实盘授权书。"
        />
      ) : (
        <TableWrap>
          <thead>
            <tr>
              <Th>授权编号 / 策略版本</Th>
              <Th>绑定账户</Th>
              <Th>允许标的</Th>
              <Th align="right">资金上限 / 单笔风险</Th>
              <Th>有效期与审批人</Th>
              <Th>状态</Th>
              <Th align="right">操作</Th>
            </tr>
          </thead>
          <tbody>
            {approvals.map((ap) => (
              <tr key={ap.id} className="hover:bg-panelAlt">
                <Td>
                  <div className="num text-micro font-semibold text-ink">{ap.approval_uid}</div>
                  <div className="text-nano text-muted">
                    {ap.strategy_id} · 版本 #{ap.strategy_version_id}
                    {ap.version_tag ? ` (${ap.version_tag})` : ""}
                  </div>
                </Td>
                <Td className="text-micro">
                  <span className="font-medium text-ink">
                    {ap.account_name || `账户 #${ap.account_id}`}
                  </span>
                </Td>
                <Td>
                  <div className="flex flex-wrap gap-1">
                    {(ap.allowed_symbols || []).slice(0, 4).map((s) => (
                      <Badge key={s} tone="neutral">
                        {s}
                      </Badge>
                    ))}
                    {(ap.allowed_symbols || []).length > 4 ? (
                      <span className="text-nano text-muted">
                        +{ap.allowed_symbols.length - 4}
                      </span>
                    ) : null}
                  </div>
                </Td>
                <Td align="right" className="num text-micro">
                  <div className="font-semibold text-ink">{fmtMoney(ap.max_capital, 0, "USD")}</div>
                  <div className="text-nano text-muted">
                    单笔 ≤ {ap.max_risk_per_trade_pct.toFixed(2)}%
                  </div>
                </Td>
                <Td className="num text-nano text-muted">
                  <div>到期：{formatDateTime(ap.expires_at) || "长期"}</div>
                  <div>审批：{ap.approved_by}</div>
                </Td>
                <Td>
                  {ap.is_active ? (
                    <Pill tone="positive">
                      <CheckCircle2 className="mr-0.5 inline h-3 w-3" aria-hidden />
                      生效中
                    </Pill>
                  ) : (
                    <Pill tone={ap.status === "REVOKED" ? "negative" : "neutral"}>
                      {ap.status === "REVOKED" ? "已吊销" : "已过期"}
                    </Pill>
                  )}
                  {ap.revoke_reason ? (
                    <div className="mt-0.5 max-w-[180px] truncate text-nano text-negative" title={ap.revoke_reason}>
                      {ap.revoke_reason}
                    </div>
                  ) : null}
                </Td>
                <Td align="right">
                  {ap.is_active ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setRevokeTarget(ap)}
                      disabled={!writeCaps.canMutateApprovals}
                      title={!writeCaps.canMutateApprovals ? writeCaps.frozenAdminReasonZh : undefined}
                      icon={<Ban className="h-3.5 w-3.5 text-negative" aria-hidden />}
                    >
                      立即吊销
                    </Button>
                  ) : (
                    <span className="text-nano text-muted">—</span>
                  )}
                </Td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}

      <ConfirmDialog
        open={Boolean(revokeTarget)}
        tone="danger"
        title={`确认吊销策略实盘授权 ${revokeTarget?.approval_uid || ""}？`}
        description="吊销后该授权凭据立即作废，所有关联的实盘自动机器人将同步暂停，禁止继续提交新开仓委托。"
        confirmLabel="确认立即吊销"
        loading={revoking}
        onConfirm={handleConfirmRevoke}
        onCancel={() => setRevokeTarget(null)}
      />
    </Card>
  );
}
