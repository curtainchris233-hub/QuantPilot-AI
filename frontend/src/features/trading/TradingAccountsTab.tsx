"use client";

import Link from "next/link";
import clsx from "clsx";
import { KeyRound, Lock, PlugZap, Plus, RefreshCw, Trash2 } from "lucide-react";
import { AnimatedNumber, Collapsible } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  fmtPrivateMoney,
  formatDateTime,
  maskMoney,
} from "@/components/ui";
import { inferCurrencyFromSymbol, relativeTimeZh } from "@/lib/format";
import type { TradingHubState } from "./useTradingHubState";
import { INPUT_CLS, envTone } from "./tradingHelpers";

export function TradingAccountsTab({ th }: { th: TradingHubState }) {
  const {
    overview,
    writeCaps,
    privacyMasked,
    currencyTotals,
    engineDeps,
    engineAudit,
    strategyPositions,
    showAddForm,
    setShowAddForm,
    catalog,
    newBroker,
    newName,
    setNewName,
    newEnv,
    setNewEnv,
    newAccess,
    setNewAccess,
    newCreds,
    setNewCreds,
    newCfg,
    setNewCfg,
    creatingAcct,
    busyAcctId,
    selectedCatalog,
    accounts,
    setConfirmState,
    handleBrokerSelect,
    handleCreateAccount,
    handleTestAccount,
    handleSyncAccount,
    handleToggleAccountAccess,
  } = th;

  if (!overview) return null;

  return (
    <div className="space-y-3">
      {/* Currency-honest aggregated totals */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {currencyTotals.length === 0 ? (
          <Card className="sm:col-span-2 lg:col-span-4">
            <EmptyBlock
              title="尚无已同步的账户资产快照"
              description="点击账户卡片的「同步资产」拉取余额与持仓。"
            />
          </Card>
        ) : (
          currencyTotals.map(([ccy, tot]) => (
            <Card key={ccy} className="p-3">
              <div className="flex items-center justify-between">
                <span className="text-micro font-medium text-muted">汇总净值（{ccy}）</span>
                <Badge tone="accent">{ccy}</Badge>
              </div>
              <div className="num mt-1 text-h2 font-semibold text-ink">
                {privacyMasked ? (
                  <span>{maskMoney(ccy)}</span>
                ) : (
                  <AnimatedNumber value={tot.total_equity} format={(v) => fmtMoney(v, 2, ccy)} />
                )}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                <span className="num">可用 {fmtPrivateMoney(tot.available_cash, 2, ccy, privacyMasked)}</span>
                <span className="num">持仓 {fmtPrivateMoney(tot.holdings_value, 2, ccy, privacyMasked)}</span>
              </div>
            </Card>
          ))
        )}
      </div>

      {/* Independent Multi-Symbol Strategy Virtual Accounts & Manual Core Position Protection */}
      <Card>
        <CardHeader
          title="独立多标策略虚拟盘 & 底仓归属保护概览"
          description="每条固化策略版本拥有独立虚拟资金账本（次日开盘成交 + 真实佣金滑点）；同时严格保护人工长期底仓（manual），禁止自动策略误卖。"
          aside={
            <Button size="sm" variant="secondary" href="/signals?tab=formal">
              管理策略虚拟盘与正式信号 →
            </Button>
          }
        />
        <div className="grid gap-2.5 border-t border-line p-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
            <div className="text-nano text-muted">运行中独立虚拟盘 / 部署</div>
            <div className="num mt-0.5 text-h3 font-semibold text-ink">
              {engineDeps.filter((d) => d.status === "RUNNING").length}
              <span className="ml-1 text-micro font-normal text-muted">/ 共 {engineDeps.length} 个</span>
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
            <div className="text-nano text-muted">人工保护底仓笔数（禁止策略平仓）</div>
            <div className="num mt-0.5 text-h3 font-semibold text-positive">
              {
                (engineAudit?.position_ownership || strategyPositions).filter(
                  (p) => p.strategy_id === "manual",
                ).length
              }
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
            <div className="text-nano text-muted">虚拟盘平均开盘滑点偏差</div>
            <div className="num mt-0.5 text-h3 font-semibold text-ink">
              {engineAudit?.virtual_execution_audit?.avg_open_slippage_bps != null
                ? `${fmtNumber(engineAudit.virtual_execution_audit.avg_open_slippage_bps, 1)} bps`
                : "—"}
            </div>
          </div>
          <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
            <div className="text-nano text-muted">策略健康守护预警 / 自动暂停</div>
            <div className="num mt-0.5 text-h3 font-semibold text-ink">
              {(engineAudit?.guardian_alerts || []).length}
            </div>
          </div>
        </div>
      </Card>

      {/* Connected Broker Accounts */}
      <Card>
        <CardHeader
          title="已接入账户（加密凭证隔离存储）"
          description="所有 API Key / Secret / Passphrase 均通过服务端静态加密存储，页面仅展示脱敏摘要。"
          aside={
            <Button
              size="sm"
              variant="primary"
              onClick={() => setShowAddForm((s) => !s)}
              disabled={!writeCaps.canMutateAccounts}
              title={!writeCaps.canMutateAccounts ? writeCaps.frozenAdminReasonZh : undefined}
              icon={
                <Plus
                  className={clsx(
                    "h-3.5 w-3.5 transition-transform duration-fast ease-snappy",
                    showAddForm && "rotate-45",
                  )}
                  aria-hidden
                />
              }
            >
              {showAddForm ? "收起接入表单" : "接入券商 / 交易所"}
            </Button>
          }
        />

        {!writeCaps.canMutateAccounts ? (
          <div className="px-3 pb-1">
            <Notice tone="info" title="本地研究模式已禁用外部券商账户变更">
              {writeCaps.frozenAdminReasonZh}
            </Notice>
          </div>
        ) : null}

        <Collapsible open={showAddForm && writeCaps.canMutateAccounts}>
          <form
            onSubmit={handleCreateAccount}
            className="mx-3 mb-3 space-y-3 rounded-control border border-accent/35 bg-panelAlt p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
                <KeyRound className="h-4 w-4 text-accent" aria-hidden />
                绑定外部交易账户（OKX / 币安 / 长桥 / IBKR）
              </div>
              <span className="text-nano text-muted">默认开启「仅只读同步」与测试/模拟环境</span>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {catalog
                .filter((c) => c.broker !== "local_paper")
                .map((c) => (
                  <button
                    key={c.broker}
                    type="button"
                    onClick={() => handleBrokerSelect(c.broker)}
                    className={clsx(
                      "pressable rounded-control border px-3 py-1.5 text-label font-medium transition-colors duration-fast",
                      newBroker === c.broker
                        ? "border-accent bg-accent text-onAccent"
                        : "border-lineStrong bg-panelSolid text-inkSoft hover:border-accent",
                    )}
                  >
                    {c.name}
                  </button>
                ))}
            </div>

            {selectedCatalog ? <Notice tone="info">{selectedCatalog.security_note}</Notice> : null}

            <div className="grid gap-3 md:grid-cols-3">
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">账户备注名</label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder={`例如：我的 ${selectedCatalog?.name || newBroker} 模拟盘`}
                  className={INPUT_CLS}
                />
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">运行环境</label>
                <select value={newEnv} onChange={(e) => setNewEnv(e.target.value)} className={INPUT_CLS}>
                  {(selectedCatalog?.environments || ["TESTNET", "LIVE"]).map((ev) => (
                    <option key={ev} value={ev}>
                      {ev === "LIVE" ? "LIVE（实盘账户）" : `${ev}（模拟 / 测试网）`}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-micro font-medium text-inkSoft">账户权限</label>
                <select
                  value={newAccess}
                  onChange={(e) => setNewAccess(e.target.value)}
                  className={INPUT_CLS}
                >
                  <option value="READ_ONLY">仅只读同步（推荐先核对资产）</option>
                  <option value="TRADE_ENABLED">允许路由下单（仍受全局三档模式与硬风控保护）</option>
                </select>
              </div>
            </div>

            {selectedCatalog && selectedCatalog.credential_fields.length > 0 ? (
              <div className="grid gap-3 md:grid-cols-3">
                {selectedCatalog.credential_fields.map((f) => (
                  <div key={f.key}>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      {f.label} {f.required ? <span className="text-negative">*</span> : null}
                    </label>
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={newCreds[f.key] || ""}
                      onChange={(e) => setNewCreds((prev) => ({ ...prev, [f.key]: e.target.value }))}
                      required={Boolean(f.required)}
                      placeholder={`输入 ${f.label}（加密保存，永不明文回显）`}
                      className={INPUT_CLS}
                    />
                  </div>
                ))}
              </div>
            ) : null}

            {selectedCatalog && selectedCatalog.config_fields.length > 0 ? (
              <div className="grid gap-3 md:grid-cols-2">
                {selectedCatalog.config_fields.map((f) => (
                  <div key={f.key}>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">{f.label}</label>
                    <input
                      value={newCfg[f.key] || ""}
                      onChange={(e) => setNewCfg((prev) => ({ ...prev, [f.key]: e.target.value }))}
                      placeholder={f.placeholder || ""}
                      className={INPUT_CLS}
                    />
                  </div>
                ))}
              </div>
            ) : null}

            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="secondary" onClick={() => setShowAddForm(false)}>
                取消
              </Button>
              <Button
                type="submit"
                size="sm"
                variant="primary"
                loading={creatingAcct}
                icon={<Lock className="h-3.5 w-3.5" aria-hidden />}
              >
                加密保存账户
              </Button>
            </div>
          </form>
        </Collapsible>

        <div className="grid gap-3 p-3 md:grid-cols-2">
          {accounts.map((acct) => {
            const snap = acct.latest_snapshot;
            const busy = busyAcctId === acct.id;
            return (
              <div
                key={acct.id}
                className="flex flex-col justify-between rounded-control border border-line bg-panelSolid p-3"
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="text-body font-semibold text-ink">{acct.name}</span>
                      <Badge tone="neutral">{acct.broker.toUpperCase()}</Badge>
                    </div>
                    <div className="flex items-center gap-1">
                      <Pill tone={envTone(acct.environment)}>
                        {acct.environment === "LIVE" ? "实盘 LIVE" : acct.environment}
                      </Pill>
                      <Pill tone={acct.access_mode === "READ_ONLY" ? "neutral" : "positive"}>
                        {acct.access_mode === "READ_ONLY" ? "仅只读" : "可交易"}
                      </Pill>
                    </div>
                  </div>

                  {snap ? (
                    <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-control bg-panelAlt p-2 text-micro">
                      <div>
                        <div className="text-nano text-muted">账户净值</div>
                        <div className="num font-semibold text-ink">
                          {fmtPrivateMoney(snap.total_equity, 2, snap.base_currency, privacyMasked)}
                        </div>
                      </div>
                      <div>
                        <div className="text-nano text-muted">可用现金</div>
                        <div className="num font-medium text-inkSoft">
                          {fmtPrivateMoney(snap.available_cash, 2, snap.base_currency, privacyMasked)}
                        </div>
                      </div>
                      <div>
                        <div className="text-nano text-muted">持仓市值</div>
                        <div className="num font-medium text-inkSoft">
                          {fmtPrivateMoney(snap.holdings_value, 2, snap.base_currency, privacyMasked)}
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="mt-2 rounded-control bg-panelAlt px-2.5 py-2 text-nano text-muted">
                      尚未同步资产快照，请点击下方「测试连通」或「同步资产」。
                    </div>
                  )}

                  {Object.keys(acct.credentials_masked || {}).length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-1.5 text-nano text-muted">
                      {Object.entries(acct.credentials_masked).map(([k, v]) => (
                        <span key={k} className="num rounded bg-canvas px-1.5 py-0.5">
                          {k}: {v}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  {acct.last_error ? (
                    <div className="mt-2 rounded border border-negative/25 bg-negativeSoft/50 px-2 py-1 text-nano text-negative">
                      最近错误：{acct.last_error}
                    </div>
                  ) : null}
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5">
                  <span className="num text-nano text-muted">
                    {acct.last_sync_at ? `同步于 ${relativeTimeZh(acct.last_sync_at)}` : "待同步"}
                  </span>
                  <div className="flex flex-wrap items-center gap-1">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleTestAccount(acct)}
                      loading={busy}
                      disabled={!writeCaps.canMutateAccounts}
                      title={!writeCaps.canMutateAccounts ? writeCaps.frozenAdminReasonZh : undefined}
                      icon={<PlugZap className="h-3 w-3" aria-hidden />}
                    >
                      测试连通
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleSyncAccount(acct)}
                      loading={busy}
                      disabled={!writeCaps.canMutateAccounts}
                      title={!writeCaps.canMutateAccounts ? writeCaps.frozenAdminReasonZh : undefined}
                      icon={<RefreshCw className="h-3 w-3" aria-hidden />}
                    >
                      同步资产
                    </Button>
                    {!acct.is_default ? (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleToggleAccountAccess(acct)}
                          disabled={busy || !writeCaps.canMutateAccounts}
                          title={
                            !writeCaps.canMutateAccounts
                              ? writeCaps.frozenAdminReasonZh
                              : "切换该账户只读/允许交易权限"
                          }
                        >
                          {acct.access_mode === "READ_ONLY" ? "开启交易" : "切回只读"}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setConfirmState({ kind: "delete_account", acct })}
                          disabled={busy || !writeCaps.canMutateAccounts}
                          title={!writeCaps.canMutateAccounts ? writeCaps.frozenAdminReasonZh : undefined}
                          ariaLabel="删除账户"
                        >
                          <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                        </Button>
                      </>
                    ) : null}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      {/* Aggregated Cross-Broker Positions Table */}
      <Card>
        <CardHeader
          title={`跨账户持仓明细（${overview.positions.length}）`}
          description="自动聚合所有已同步账户的股票与加密现货持仓，点击代码可直达 K 线趋势页检查离场/加仓结构。"
        />
        {overview.positions.length === 0 ? (
          <EmptyBlock
            title="暂无持仓记录"
            description="可在「委托与审计」或 K 线趋势页向模拟盘/测试网提交合规委托。"
          />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <Th>标的</Th>
                <Th>所属账户</Th>
                <Th align="right">持有数量</Th>
                <Th align="right">持仓均价</Th>
                <Th align="right">最新现价</Th>
                <Th align="right">市值</Th>
                <Th align="right">未实现盈亏</Th>
                <Th align="right">操作</Th>
              </tr>
            </thead>
            <tbody>
              {overview.positions.map((pos, idx) => {
                const ccy = inferCurrencyFromSymbol(pos.symbol, pos.currency);
                return (
                  <tr key={`${pos.account_id}-${pos.symbol}-${idx}`} className="hover:bg-panelAlt">
                    <Td>
                      <span className="num font-semibold text-ink">{pos.symbol}</span>
                      <span className="ml-1.5 text-nano text-muted">{pos.market}</span>
                    </Td>
                    <Td>
                      <span className="text-label">{pos.account_name}</span>
                      <Pill tone={envTone(pos.environment || "PAPER")} className="ml-1.5">
                        {pos.environment}
                      </Pill>
                    </Td>
                    <Td align="right" className="num">
                      {privacyMasked ? "••••" : fmtNumber(pos.quantity, pos.market === "crypto" ? 4 : 0)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMoney(pos.avg_cost, 2, ccy)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMoney(pos.market_price, 2, ccy)}
                    </Td>
                    <Td align="right" className="num font-medium text-ink">
                      {fmtPrivateMoney(pos.market_value, 2, ccy, privacyMasked)}
                    </Td>
                    <Td align="right">
                      <div className="num">
                        {fmtPrivateMoney(pos.unrealized_pnl, 2, ccy, privacyMasked, true)}
                      </div>
                      <DeltaText value={pos.pnl_percent} />
                    </Td>
                    <Td align="right">
                      <Link
                        href={`/trend?symbol=${encodeURIComponent(pos.symbol)}`}
                        className="text-micro font-medium text-accent hover:underline"
                      >
                        看缠论结构 →
                      </Link>
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        )}
      </Card>

      {/* Strategy-Level Position Attribution Table */}
      <Card>
        <CardHeader
          title={`单策略持仓归因台账（${strategyPositions.length} 项）`}
          description="按 (账户, 策略标识, 标的) 独立核算各策略子仓位与已实现损益，严防机器人平仓误卖手动或其他策略仓位。"
        />
        {strategyPositions.length === 0 ? (
          <EmptyBlock
            title="暂无单策略归因持仓"
            description="当委托或自动机器人成交（含部分成交增量入账）后，系统将在此精确追踪各策略独立持仓份额。"
          />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <Th>策略标识 / 版本</Th>
                <Th>标的</Th>
                <Th>所属账户</Th>
                <Th align="right">归属持仓数量</Th>
                <Th align="right">开仓均价</Th>
                <Th align="right">累计已实现盈亏</Th>
                <Th align="right">更新时间</Th>
              </tr>
            </thead>
            <tbody>
              {strategyPositions.map((sp) => {
                const ccy = inferCurrencyFromSymbol(sp.symbol, sp.currency);
                return (
                  <tr key={sp.id} className="hover:bg-panelAlt">
                    <Td>
                      <span className="font-mono text-micro font-semibold text-ink">{sp.strategy_id}</span>
                      {sp.strategy_version_id ? (
                        <Badge tone="neutral" className="ml-1.5">
                          v#{sp.strategy_version_id}
                        </Badge>
                      ) : null}
                    </Td>
                    <Td className="num font-semibold text-ink">{sp.symbol}</Td>
                    <Td className="text-micro text-inkSoft">{sp.account_name || `账户 #${sp.account_id}`}</Td>
                    <Td align="right" className="num">
                      {privacyMasked ? "••••" : fmtNumber(sp.quantity, sp.market === "crypto" ? 4 : 0)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtMoney(sp.avg_entry_price, 2, ccy)}
                    </Td>
                    <Td align="right" className="num">
                      {fmtPrivateMoney(sp.realized_pnl, 2, ccy, privacyMasked, true)}
                    </Td>
                    <Td align="right" className="num text-nano text-muted">
                      {formatDateTime(sp.updated_at) || "—"}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        )}
      </Card>
    </div>
  );
}
