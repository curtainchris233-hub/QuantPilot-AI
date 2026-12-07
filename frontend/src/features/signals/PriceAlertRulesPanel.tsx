"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  BellPlus,
  CheckCircle2,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  checkPriceAlerts,
  deletePriceAlert,
  fetchBars,
  fetchPriceAlerts,
  fetchQuote,
  updatePriceAlert,
  type PriceAlertItem,
  type PriceAlertsListResponse,
} from "@/lib/api";
import { PriceAlertModal } from "@/components/PriceAlertModal";
import { ConfirmDialog, InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  Notice,
  Pill,
  fmtMoney,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import {
  LOCAL_ALERT_KIND_META,
  computeMovingAveragePair,
  evaluateLocalPriceAlert,
  formatLocalAlertSummary,
  readLocalPriceAlerts,
  saveLocalPriceAlerts,
  type LocalAlertMarketSnapshot,
  type LocalAlertRuleKind,
  type LocalPriceAlertRule,
} from "./localPriceAlerts";

const CARD_HEAD = "!px-4 !pb-2.5 !pt-3";
const QUICK_SYMBOLS = ["NVDA", "AAPL", "MSFT", "0700.HK", "600519.SH", "BTC-USDT"];

const INPUT_CLS =
  "h-9 w-full rounded-control border border-lineStrong bg-panelSolid px-3 text-micro text-ink outline-none transition-colors focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/25";

export function PriceAlertRulesPanel({
  canAccessPrivate,
  ready,
}: {
  canAccessPrivate: boolean;
  ready: boolean;
}) {
  if (!ready) {
    return null;
  }
  if (canAccessPrivate) {
    return <AdminPriceAlertRulesPanel />;
  }
  return <LocalVisitorPriceAlertRulesPanel />;
}

/* ========================================================================== */
/* 1. 公开访客本地浏览器监控（localStorage 持久化 + 即时快照/均线检查）            */
/* ========================================================================== */

function LocalVisitorPriceAlertRulesPanel() {
  const { toast } = useToast();
  const [rules, setRules] = useState<LocalPriceAlertRule[]>([]);
  const [hydrated, setHydrated] = useState(false);

  // 新建表单状态
  const [showForm, setShowForm] = useState(false);
  const [symbol, setSymbol] = useState("NVDA");
  const [kind, setKind] = useState<LocalAlertRuleKind>("PRICE_ABOVE");
  const [targetPrice, setTargetPrice] = useState("");
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const [checking, setChecking] = useState(false);
  const [deletingRule, setDeletingRule] = useState<LocalPriceAlertRule | null>(null);

  useEffect(() => {
    setRules(readLocalPriceAlerts());
    setHydrated(true);
  }, []);

  const persistRules = useCallback((next: LocalPriceAlertRule[]) => {
    setRules(next);
    saveLocalPriceAlerts(next);
  }, []);

  const fetchSnapshotForSymbol = useCallback(
    async (sym: string, needBars: boolean): Promise<LocalAlertMarketSnapshot> => {
      const checkedAt = new Date().toISOString();
      const [quoteRes, barsRes] = await Promise.allSettled([
        fetchQuote(sym, false),
        needBars ? fetchBars(sym, "6mo", "1d") : Promise.resolve([]),
      ]);

      let price: number | null =
        quoteRes.status === "fulfilled" && typeof quoteRes.value?.price === "number"
          ? quoteRes.value.price
          : null;
      let prevClose: number | null = null;
      let ma20: number | null = null;
      let prevMa20: number | null = null;
      let ma60: number | null = null;
      let prevMa60: number | null = null;

      if (barsRes.status === "fulfilled" && Array.isArray(barsRes.value) && barsRes.value.length > 0) {
        const closes = barsRes.value
          .map((b) => Number(b.close))
          .filter((v) => Number.isFinite(v) && v > 0);
        if (closes.length > 0) {
          if (price == null) price = closes[closes.length - 1];
          prevClose = closes.length >= 2 ? closes[closes.length - 2] : null;
          const m20 = computeMovingAveragePair(closes, 20);
          const m60 = computeMovingAveragePair(closes, 60);
          ma20 = m20.current;
          prevMa20 = m20.previous;
          ma60 = m60.current;
          prevMa60 = m60.previous;
        }
      }

      return { price, prevClose, ma20, prevMa20, ma60, prevMa60, checkedAt };
    },
    [],
  );

  const checkRulesNow = useCallback(
    async (targetRules: LocalPriceAlertRule[], notify = true) => {
      const activeRules = targetRules.filter((r) => r.active);
      if (activeRules.length === 0) {
        if (notify) {
          toast({ tone: "info", title: "当前没有启用中的预警规则" });
        }
        return;
      }
      setChecking(true);
      try {
        const symbolNeedBars = new Map<string, boolean>();
        for (const r of activeRules) {
          const needMa = LOCAL_ALERT_KIND_META[r.kind].group === "MA";
          symbolNeedBars.set(r.symbol, Boolean(symbolNeedBars.get(r.symbol)) || needMa);
        }

        const snapshots = new Map<string, LocalAlertMarketSnapshot>();
        await Promise.all(
          Array.from(symbolNeedBars.entries()).map(async ([sym, needBars]) => {
            const snap = await fetchSnapshotForSymbol(sym, needBars);
            snapshots.set(sym, snap);
          }),
        );

        let triggeredCount = 0;
        const updated = targetRules.map((rule) => {
          const snap = snapshots.get(rule.symbol);
          if (!snap) return rule;
          const next = evaluateLocalPriceAlert(rule, snap);
          if (next.triggered && next.active) triggeredCount += 1;
          return next;
        });

        persistRules(updated);
        if (notify) {
          toast({
            tone: triggeredCount > 0 ? "warn" : "success",
            title:
              triggeredCount > 0
                ? `检查完成：${triggeredCount} 条本地规则已触发`
                : `检查完成：已对照快照核查 ${activeRules.length} 条规则，暂未触发`,
          });
        }
      } catch {
        if (notify) {
          toast({ tone: "danger", title: "拉取最新行情快照失败，请稍后重试" });
        }
      } finally {
        setChecking(false);
      }
    },
    [fetchSnapshotForSymbol, persistRules, toast],
  );

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanSym = symbol.trim().toUpperCase();
    if (!cleanSym) {
      setFormError("请输入标的代码，例如 NVDA、0700.HK 或 600519.SH");
      return;
    }
    const isPriceRule = LOCAL_ALERT_KIND_META[kind].group === "PRICE";
    const parsedTarget = isPriceRule ? Number(targetPrice) : null;
    if (isPriceRule && (parsedTarget == null || !Number.isFinite(parsedTarget) || parsedTarget <= 0)) {
      setFormError("请填写大于 0 的目标价格");
      return;
    }
    setFormError(null);

    const created: LocalPriceAlertRule = {
      id: `local-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      symbol: cleanSym,
      kind,
      target_price: parsedTarget,
      note: note.trim(),
      active: true,
      triggered: false,
      last_price: null,
      last_ma_value: null,
      last_checked_at: null,
      trigger_detail_zh: null,
      created_at: new Date().toISOString(),
    };

    const nextList = [created, ...rules];
    persistRules(nextList);
    setTargetPrice("");
    setNote("");
    setShowForm(false);
    toast({
      tone: "success",
      title: `已添加本地预警：${formatLocalAlertSummary(created)}`,
      description: "正在对照当前快照行情核查触发状态…",
    });
    void checkRulesNow(nextList, false);
  };

  const handleToggleRule = (rule: LocalPriceAlertRule) => {
    const next = rules.map((item) => {
      if (item.id !== rule.id) return item;
      if (item.triggered) {
        return { ...item, triggered: false, active: true, trigger_detail_zh: "已重置触发状态，等待下次核查" };
      }
      return { ...item, active: !item.active };
    });
    persistRules(next);
  };

  const confirmDelete = () => {
    if (!deletingRule) return;
    const summary = formatLocalAlertSummary(deletingRule);
    persistRules(rules.filter((item) => item.id !== deletingRule.id));
    setDeletingRule(null);
    toast({ tone: "info", title: `已删除本地预警：${summary}` });
  };

  const triggeredCount = useMemo(() => rules.filter((r) => r.active && r.triggered).length, [rules]);
  const activeCount = useMemo(() => rules.filter((r) => r.active).length, [rules]);
  const isPriceKind = LOCAL_ALERT_KIND_META[kind].group === "PRICE";

  return (
    <div className="space-y-3" data-testid="local-price-alerts-panel">
      <Notice tone="info" title="本地浏览器监控，管理员可开启云端邮件推送">
        <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
          <span>
            您创建的突破/跌破与 MA20/MA60 均线交叉规则会安全保存在本机浏览器中，并随时对照公开行情快照检查触发状态；如需离屏云端定时邮件推送，请由管理员登录配置。
          </span>
          <Button size="sm" variant="secondary" href="/login?next=/signals?tab=monitor&sub=rules">
            管理员登录开启云端推送
          </Button>
        </div>
      </Notice>

      <Card>
        <CardHeader
          className={CARD_HEAD}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>价格与均线预警规则</span>
              <Pill tone="accent">本地浏览器监控</Pill>
              {triggeredCount > 0 ? <Pill tone="caution">已触发 {triggeredCount}</Pill> : null}
              <Badge tone="neutral">启用 {activeCount}/{rules.length}</Badge>
              <InfoTip text="价格规则支持目标价突破与跌破；均线规则基于近 6 个月闭合日线自动计算 MA20 与 MA60，并检测价格与均线的真实上穿/下穿。" />
            </span>
          }
          description="支持美股、港股、A 股与加密标的的价格突破/跌破及 MA20/MA60 均线交叉，免登录即可创建并即时核查。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                loading={checking}
                disabled={rules.length === 0}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void checkRulesNow(rules, true)}
              >
                立即检查触发状态
              </Button>
              <Button
                size="sm"
                variant="primary"
                icon={<BellPlus className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => setShowForm((v) => !v)}
              >
                {showForm ? "收起表单" : "新建预警规则"}
              </Button>
            </div>
          }
        />

        {showForm ? (
          <form
            onSubmit={handleCreate}
            className="space-y-3 border-t border-line bg-panelAlt/40 p-4"
            data-testid="local-price-alert-form"
          >
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="block space-y-1">
                <span className="text-nano font-medium text-inkSoft">监控标的</span>
                <input
                  value={symbol}
                  onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                  placeholder="NVDA / 0700.HK / 600519.SH"
                  className={clsx(INPUT_CLS, "num font-semibold")}
                  required
                />
              </label>

              <label className="block space-y-1">
                <span className="text-nano font-medium text-inkSoft">触发条件</span>
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value as LocalAlertRuleKind)}
                  className={INPUT_CLS}
                >
                  {(Object.keys(LOCAL_ALERT_KIND_META) as LocalAlertRuleKind[]).map((k) => (
                    <option key={k} value={k}>
                      {LOCAL_ALERT_KIND_META[k].label}
                    </option>
                  ))}
                </select>
              </label>

              {isPriceKind ? (
                <label className="block space-y-1">
                  <span className="text-nano font-medium text-inkSoft">目标价格</span>
                  <input
                    type="number"
                    step="any"
                    min="0.0001"
                    value={targetPrice}
                    onChange={(e) => setTargetPrice(e.target.value)}
                    placeholder="如 145.00"
                    className={clsx(INPUT_CLS, "num")}
                    required
                  />
                </label>
              ) : (
                <div className="flex flex-col justify-end rounded-control border border-dashed border-line bg-panelSolid px-3 py-1.5 text-nano text-muted">
                  均线参考价将按该标的近 6 个月闭合日线自动计算
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-nano text-muted">快捷填入：</span>
                {QUICK_SYMBOLS.map((sym) => (
                  <button
                    key={sym}
                    type="button"
                    onClick={() => setSymbol(sym)}
                    className={clsx(
                      "pressable num rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                      symbol === sym
                        ? "border-accent bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-inkSoft hover:border-accent/40",
                    )}
                  >
                    {sym}
                  </button>
                ))}
              </div>
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="可选备注（如：突破前高加仓提醒）"
                className="h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-nano text-ink outline-none focus:border-accent sm:w-64"
              />
            </div>

            {formError ? (
              <div className="rounded-control bg-negativeSoft px-3 py-1.5 text-nano text-negative">
                {formError}
              </div>
            ) : null}

            <div className="flex items-center justify-end gap-2">
              <Button size="sm" variant="ghost" type="button" onClick={() => setShowForm(false)}>
                取消
              </Button>
              <Button size="sm" variant="primary" type="submit" icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}>
                保存并立即检查
              </Button>
            </div>
          </form>
        ) : null}

        {!hydrated ? null : rules.length === 0 ? (
          <div className="border-t border-line">
            <EmptyBlock
              title="尚未创建本地价格或均线预警"
              description="点击「新建预警规则」，即可为关注标的设置目标价突破/跌破或 MA20/MA60 均线交叉监控。"
              action={
                <Button
                  size="sm"
                  variant="primary"
                  icon={<BellPlus className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => setShowForm(true)}
                >
                  创建第一条预警规则
                </Button>
              }
            />
          </div>
        ) : (
          <ul className="divide-y divide-line border-t border-line">
            {rules.map((rule) => {
              const ccy = inferCurrencyFromSymbol(rule.symbol);
              return (
                <li
                  key={rule.id}
                  data-testid="local-price-alert-row"
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-micro"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        href={`/stock/${encodeURIComponent(rule.symbol)}`}
                        className="num font-bold text-ink hover:text-accentStrong hover:underline"
                      >
                        {rule.symbol}
                      </Link>
                      <span className="font-medium text-inkSoft">{formatLocalAlertSummary(rule)}</span>
                      <Badge
                        tone={
                          rule.triggered && rule.active
                            ? "caution"
                            : rule.active
                              ? "positive"
                              : "neutral"
                        }
                      >
                        {rule.triggered && rule.active
                          ? "已触发"
                          : rule.active
                            ? "监控中"
                            : "已暂停"}
                      </Badge>
                      {rule.note ? (
                        <span className="text-nano text-muted">· {rule.note}</span>
                      ) : null}
                    </div>
                    <div className="num flex flex-wrap items-center gap-2 text-nano text-muted">
                      <span>
                        最新快照：
                        {rule.last_price != null ? fmtMoney(rule.last_price, 2, ccy) : "待检查"}
                      </span>
                      {rule.trigger_detail_zh ? (
                        <>
                          <span>·</span>
                          <span className={rule.triggered && rule.active ? "font-medium text-caution" : ""}>
                            {rule.trigger_detail_zh}
                          </span>
                        </>
                      ) : null}
                      {rule.last_checked_at ? (
                        <>
                          <span>·</span>
                          <span>核查于 {formatDateTime(rule.last_checked_at)}</span>
                        </>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={
                        rule.triggered ? (
                          <RotateCcw className="h-3.5 w-3.5" aria-hidden />
                        ) : rule.active ? (
                          <Pause className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <Play className="h-3.5 w-3.5" aria-hidden />
                        )
                      }
                      onClick={() => handleToggleRule(rule)}
                    >
                      {rule.triggered ? "重置" : rule.active ? "暂停" : "恢复"}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />}
                      onClick={() => setDeletingRule(rule)}
                    >
                      删除
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <ConfirmDialog
        open={Boolean(deletingRule)}
        tone="danger"
        title="确认删除该本地预警规则？"
        description={
          deletingRule
            ? `删除后将从当前浏览器移除「${formatLocalAlertSummary(deletingRule)}」。`
            : ""
        }
        confirmLabel="确认删除"
        onConfirm={confirmDelete}
        onCancel={() => setDeletingRule(null)}
      />
    </div>
  );
}

/* ========================================================================== */
/* 2. 管理员 / 本地研究模式（后端持久化 + 邮件/Webhook 联动）                    */
/* ========================================================================== */

function AdminPriceAlertRulesPanel() {
  const { toast } = useToast();
  const [alertsData, setAlertsData] = useState<PriceAlertsListResponse | null>(null);
  const [alertsError, setAlertsError] = useState<string | null>(null);
  const [alertModalOpen, setAlertModalOpen] = useState(false);
  const [checkingAlerts, setCheckingAlerts] = useState(false);
  const [deletingAlert, setDeletingAlert] = useState<PriceAlertItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const loadAlerts = useCallback(async () => {
    setAlertsError(null);
    try {
      const res = await fetchPriceAlerts();
      setAlertsData(res);
    } catch (e) {
      setAlertsError((e as ApiError).message || "加载价格预警失败");
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  const handleCheckAlerts = async () => {
    setCheckingAlerts(true);
    try {
      const res = await checkPriceAlerts({ refresh: true });
      await loadAlerts();
      toast({
        tone: res.triggered_count > 0 ? "warn" : "success",
        title:
          res.triggered_count > 0
            ? `检测完成：触发 ${res.triggered_count} 条价格/均线预警`
            : `检测完成（已核查 ${res.checked} 条规则）`,
      });
    } catch (e) {
      toast({ tone: "danger", title: "检测预警失败", description: (e as ApiError).message });
    } finally {
      setCheckingAlerts(false);
    }
  };

  const handleToggleAlert = async (alert: PriceAlertItem) => {
    try {
      await updatePriceAlert(
        alert.id,
        alert.triggered ? { reset_trigger: true } : { active: !alert.active },
      );
      await loadAlerts();
    } catch (e) {
      toast({ tone: "danger", title: "更新预警状态失败", description: (e as ApiError).message });
    }
  };

  const confirmDeleteAlert = async () => {
    if (!deletingAlert) return;
    setDeleteBusy(true);
    try {
      await deletePriceAlert(deletingAlert.id);
      toast({ tone: "info", title: `已删除预警：${deletingAlert.summary_zh}` });
      setDeletingAlert(null);
      await loadAlerts();
    } catch (e) {
      toast({ tone: "danger", title: "删除预警失败", description: (e as ApiError).message });
    } finally {
      setDeleteBusy(false);
    }
  };

  return (
    <>
      <Card>
        <CardHeader
          className={CARD_HEAD}
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>价格阈值与均线穿越预警规则</span>
              <Pill tone="positive">云端持久化 · 联动邮件推送</Pill>
            </span>
          }
          description="监控指定标的向上/向下穿越目标价或 MA20/50/200，触发后自动写入告警流并按设置发送邮件提醒。"
          aside={
            <div className="flex items-center gap-1.5">
              <Button
                size="sm"
                variant="secondary"
                loading={checkingAlerts}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleCheckAlerts()}
              >
                立即核查规则
              </Button>
              <Button
                size="sm"
                variant="primary"
                icon={<BellPlus className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => setAlertModalOpen(true)}
              >
                新建预警
              </Button>
            </div>
          }
        />
        {alertsError ? (
          <ErrorBlock message={alertsError} onRetry={() => void loadAlerts()} />
        ) : !alertsData || alertsData.items.length === 0 ? (
          <EmptyBlock
            title="尚未创建自定义价格或均线预警"
            description="点击右上角「新建预警」即可添加价格或均线穿越提醒。"
          />
        ) : (
          <ul className="divide-y divide-line border-t border-line">
            {alertsData.items.map((al) => {
              const ccy = inferCurrencyFromSymbol(al.symbol);
              return (
                <li
                  key={al.id}
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-micro"
                >
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <Link
                        href={`/stock/${encodeURIComponent(al.symbol)}`}
                        className="num font-bold text-ink hover:text-accentStrong hover:underline"
                      >
                        {al.symbol}
                      </Link>
                      <span className="text-inkSoft">{al.summary_zh}</span>
                      <Badge tone={al.triggered ? "caution" : al.active ? "positive" : "neutral"}>
                        {al.triggered ? "已触发" : al.active ? "监控中" : "已暂停"}
                      </Badge>
                    </div>
                    <div className="num text-nano text-muted">
                      最新参考：
                      {al.current_price != null ? fmtMoney(al.current_price, 2, ccy) : "不可用"} ·
                      创建于 {formatDateTime(al.created_at)}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={
                        al.active ? (
                          <Pause className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <Play className="h-3.5 w-3.5" aria-hidden />
                        )
                      }
                      onClick={() => void handleToggleAlert(al)}
                    >
                      {al.triggered ? "重置" : al.active ? "暂停" : "恢复"}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />}
                      onClick={() => setDeletingAlert(al)}
                    >
                      删除
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <PriceAlertModal
        open={alertModalOpen}
        onClose={() => setAlertModalOpen(false)}
        onCreated={() => {
          void loadAlerts();
        }}
      />
      <ConfirmDialog
        open={Boolean(deletingAlert)}
        tone="danger"
        title="确认删除该预警规则？"
        description={
          deletingAlert ? `删除后系统将不再监控「${deletingAlert.summary_zh}」。` : ""
        }
        confirmLabel="确认删除"
        loading={deleteBusy}
        onConfirm={confirmDeleteAlert}
        onCancel={() => setDeletingAlert(null)}
      />
    </>
  );
}
