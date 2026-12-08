"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import {
  AlertTriangle,
  CheckCircle2,
  Coins,
  FileCode2,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  evaluateDexPretradeRiskApi,
  fetchOnchainAssets,
  upsertOnchainAssetApi,
  type DexPretradeCheckResult,
  type OnchainAssetItem,
} from "@/lib/api";
import { resolveTradingWriteCapabilities } from "@/lib/tradingWritePolicy";
import { useViewer } from "@/lib/viewer";
import { Collapsible, InfoTip, useToast } from "@/components/motion";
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
} from "@/components/ui";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function signingModeLabelZh(mode?: string | null): string {
  const upper = String(mode || "").trim().toUpperCase();
  if (upper === "UNSIGNED_INTENT_ONLY" || upper === "UNSIGNED_INTENT") {
    return "仅输出未签名意图";
  }
  if (upper === "BLOCKED") return "风控已拦截";
  if (upper === "SIMULATED") return "模拟测算";
  return "零私钥托管";
}

function shortAddr(addr: string): string {
  if (!addr || addr.length <= 14) return addr;
  return `${addr.slice(0, 8)}…${addr.slice(-6)}`;
}

export default function OnchainSpotRiskPanel() {
  const { toast } = useToast();
  const { canAccessPrivate, runtimeMode } = useViewer();
  const writeCaps = resolveTradingWriteCapabilities(runtimeMode);

  const [assets, setAssets] = useState<OnchainAssetItem[]>([]);
  const [loadingAssets, setLoadingAssets] = useState(true);
  const [assetsErr, setAssetsErr] = useState<string | null>(null);

  const [simForm, setSimForm] = useState({
    chain: "ETH",
    contract_address: "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
    side: "BUY" as "BUY" | "SELL",
    trade_notional_usd: "5000",
    max_slippage_bps: "50",
    leverage: "1.0",
    unlimited_allowance: false,
  });
  const [evaluating, setEvaluating] = useState(false);
  const [evalResult, setEvalResult] = useState<DexPretradeCheckResult | null>(null);

  // Admin-only registry upsert drawer
  const [showUpsert, setShowUpsert] = useState(false);
  const [upserting, setUpserting] = useState(false);
  const [upsertForm, setUpsertForm] = useState({
    chain: "BASE",
    contract_address: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    symbol: "USDC",
    name: "USD Coin (Base)",
    pool_tvl_usd: "45000000",
    depth_2pct_usd: "8500000",
    buy_tax_bps: "0",
    sell_tax_bps: "0",
    is_whitelisted: true,
    contract_verified: true,
  });

  const loadAssets = useCallback(async () => {
    setLoadingAssets(true);
    setAssetsErr(null);
    try {
      const res = await fetchOnchainAssets();
      const list = res.items || [];
      setAssets(list);
      if (list.length > 0) {
        setSimForm((prev) => {
          const exists = list.some(
            (a) =>
              a.chain.toUpperCase() === prev.chain.toUpperCase() &&
              a.contract_address.toLowerCase() === prev.contract_address.toLowerCase(),
          );
          if (exists) return prev;
          return {
            ...prev,
            chain: list[0].chain,
            contract_address: list[0].contract_address,
          };
        });
      }
    } catch (e) {
      setAssetsErr((e as ApiError)?.message || "读取链上资产注册表失败");
    } finally {
      setLoadingAssets(false);
    }
  }, []);

  const runSimulation = useCallback(
    async (override?: Partial<typeof simForm>, silent = false) => {
      const target = { ...simForm, ...(override || {}) };
      setEvaluating(true);
      try {
        const res = await evaluateDexPretradeRiskApi({
          chain: target.chain.trim().toUpperCase(),
          contract_address: target.contract_address.trim(),
          side: target.side,
          trade_notional_usd: Number(target.trade_notional_usd) || 5000,
          max_slippage_bps: Number(target.max_slippage_bps) || 50,
          leverage: Number(target.leverage) || 1.0,
          unlimited_allowance: target.unlimited_allowance,
        });
        setEvalResult(res);
        if (!silent) {
          toast({
            tone: res.allowed ? "success" : "warn",
            title: res.verdict_label_zh,
            description: res.allowed
              ? `已生成未签名现货交易意图（预计冲击 ${res.metrics.price_impact_bps.toFixed(1)} bps，零私钥触碰）。`
              : res.block_reasons[0] || "已被链上六维风控拦截",
          });
        }
      } catch (e) {
        if (!silent) {
          toast({
            tone: "danger",
            title: "链上交易前风控测算失败",
            description: (e as ApiError)?.message || "请检查链名与合约地址格式。",
          });
        }
      } finally {
        setEvaluating(false);
      }
    },
    [simForm, toast],
  );

  useEffect(() => {
    void loadAssets();
  }, [loadAssets]);

  useEffect(() => {
    if (assets.length > 0 && !evalResult) {
      void runSimulation(
        {
          chain: assets[0].chain,
          contract_address: assets[0].contract_address,
        },
        true,
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assets]);

  const handleSelectAsset = (item: OnchainAssetItem) => {
    const next = {
      ...simForm,
      chain: item.chain,
      contract_address: item.contract_address,
    };
    setSimForm(next);
    void runSimulation(next, false);
  };

  const handleUpsert = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writeCaps.canMutateOnchainRegistry) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setUpserting(true);
    try {
      const res = await upsertOnchainAssetApi({
        chain: upsertForm.chain.trim().toUpperCase(),
        contract_address: upsertForm.contract_address.trim(),
        symbol: upsertForm.symbol.trim().toUpperCase(),
        name: upsertForm.name.trim(),
        pool_tvl_usd: Number(upsertForm.pool_tvl_usd) || 0,
        depth_2pct_usd: Number(upsertForm.depth_2pct_usd) || 0,
        buy_tax_bps: Number(upsertForm.buy_tax_bps) || 0,
        sell_tax_bps: Number(upsertForm.sell_tax_bps) || 0,
        is_whitelisted: upsertForm.is_whitelisted,
        contract_verified: upsertForm.contract_verified,
        audit_status: upsertForm.contract_verified ? "AUDITED" : "UNVERIFIED",
      });
      toast({
        tone: "success",
        title: `已登记链上资产 (${res.asset.chain}, ${shortAddr(res.asset.contract_address)})`,
      });
      setShowUpsert(false);
      await loadAssets();
    } catch (ex) {
      toast({
        tone: "danger",
        title: "登记链上资产失败",
        description: (ex as ApiError)?.message || "请检查合约地址格式。",
      });
    } finally {
      setUpserting(false);
    }
  };

  return (
    <div className="space-y-3.5">
      <Notice tone="info" title="链上纯现货安全红线（零私钥托管 · 零无限授权 · 零杠杆）">
        <span className="text-micro">
          所有链上资产均强制以 <code>(公链, 合约地址)</code> 唯一标识，严禁仅凭同名代号匹配；风控引擎仅输出{" "}
          <strong>未签名精确额度现货意图（1.0x 纯现货，拒绝无限授权）</strong>，服务端永不保存或触碰钱包私钥，亦不自动广播上链。
        </span>
      </Notice>

      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        {/* Left 7 Cols: Interactive 6-Pillar Pre-Trade Risk Simulator */}
        <div className="space-y-3.5 xl:col-span-7">
          <Card>
            <CardHeader
              title={
                <span className="inline-flex flex-wrap items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                  <span>链上 DEX 六维交易前风控模拟器（公开可测算）</span>
                  <InfoTip text="实时校验：① 合约审计/貔貅盘/买卖税率 ② 池子 TVL 与 ±2% 深度 ③ 恒定乘积价格冲击与滑点上限 ④ Gas 占委托额比例 ⑤ 1.0x 纯现货无杠杆铁律 ⑥ 精确授权额度与白名单路由。" />
                </span>
              }
              description="选择右侧已登记合约或输入任意链上地址，实时测算流动性滑点冲击并验证风控拦截行为。"
            />

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void runSimulation();
              }}
              className="space-y-3 border-t border-line p-4"
            >
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">公链网络</label>
                  <select
                    value={simForm.chain}
                    onChange={(e) => setSimForm((p) => ({ ...p, chain: e.target.value }))}
                    className={INPUT}
                  >
                    <option value="ETH">ETH (Ethereum)</option>
                    <option value="BASE">BASE</option>
                    <option value="ARB">ARB (Arbitrum)</option>
                    <option value="SOL">SOL (Solana)</option>
                    <option value="BSC">BSC</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    代币合约地址
                  </label>
                  <input
                    value={simForm.contract_address}
                    onChange={(e) => setSimForm((p) => ({ ...p, contract_address: e.target.value }))}
                    placeholder="0x... 或 Solana Mint 地址"
                    className={clsx(INPUT, "font-mono text-micro")}
                    required
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">方向</label>
                  <select
                    value={simForm.side}
                    onChange={(e) =>
                      setSimForm((p) => ({ ...p, side: e.target.value as "BUY" | "SELL" }))
                    }
                    className={INPUT}
                  >
                    <option value="BUY">买入 (BUY)</option>
                    <option value="SELL">卖出 (SELL)</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    委托金额 (USD)
                  </label>
                  <input
                    type="number"
                    min={10}
                    step="100"
                    value={simForm.trade_notional_usd}
                    onChange={(e) =>
                      setSimForm((p) => ({ ...p, trade_notional_usd: e.target.value }))
                    }
                    className={clsx(INPUT, "num")}
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    最大容忍滑点 (bps)
                  </label>
                  <input
                    type="number"
                    min={5}
                    max={1000}
                    step="5"
                    value={simForm.max_slippage_bps}
                    onChange={(e) =>
                      setSimForm((p) => ({ ...p, max_slippage_bps: e.target.value }))
                    }
                    className={clsx(INPUT, "num")}
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    杠杆倍数（限 1.0x）
                  </label>
                  <input
                    type="number"
                    min={0.5}
                    max={10}
                    step="0.5"
                    value={simForm.leverage}
                    onChange={(e) => setSimForm((p) => ({ ...p, leverage: e.target.value }))}
                    className={clsx(INPUT, "num")}
                    required
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <label className="inline-flex cursor-pointer items-center gap-2 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={simForm.unlimited_allowance}
                    onChange={(e) =>
                      setSimForm((p) => ({ ...p, unlimited_allowance: e.target.checked }))
                    }
                    className="h-3.5 w-3.5 accent-accent"
                  />
                  <span>模拟无限额度授权以测试风控硬拦截</span>
                </label>
                <Button
                  type="submit"
                  size="sm"
                  variant="primary"
                  loading={evaluating}
                  icon={<ShieldCheck className="h-3.5 w-3.5" aria-hidden />}
                >
                  执行六维链上风控校验
                </Button>
              </div>
            </form>

            {evalResult ? (
              <div className="space-y-3 border-t border-line px-4 py-3.5">
                <div
                  className={clsx(
                    "flex flex-wrap items-center justify-between gap-2 rounded-subcard border px-3.5 py-2.5",
                    evalResult.allowed
                      ? "border-positive/35 bg-positiveSoft/60"
                      : "border-negative/35 bg-negativeSoft/60",
                  )}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    {evalResult.allowed ? (
                      <CheckCircle2 className="h-4 w-4 text-positive" aria-hidden />
                    ) : (
                      <ShieldAlert className="h-4 w-4 text-negative" aria-hidden />
                    )}
                    <span className="text-label font-semibold text-ink">
                      {evalResult.verdict_label_zh}
                    </span>
                    <Pill tone="neutral">{signingModeLabelZh(evalResult.signing_mode)}</Pill>
                  </div>
                  <div className="font-mono text-nano text-muted">
                    ({evalResult.composite_identity.chain},{" "}
                    {shortAddr(evalResult.composite_identity.contract_address)})
                  </div>
                </div>

                {/* Key Quantitative Friction Metrics */}
                <div className="num grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div className="rounded-control border border-line/70 bg-panelAlt/60 px-2.5 py-2">
                    <div className="text-nano text-muted">池子 TVL / ±2% 深度</div>
                    <div className="mt-0.5 text-micro font-semibold text-ink">
                      {fmtMoney(evalResult.metrics.pool_tvl_usd, 0, "USD")} /{" "}
                      {fmtMoney(evalResult.metrics.depth_2pct_usd, 0, "USD")}
                    </div>
                  </div>
                  <div className="rounded-control border border-line/70 bg-panelAlt/60 px-2.5 py-2">
                    <div className="text-nano text-muted">预估价格冲击</div>
                    <div
                      className={clsx(
                        "mt-0.5 text-micro font-semibold",
                        evalResult.metrics.price_impact_bps > evalResult.metrics.max_slippage_bps
                          ? "text-negative"
                          : "text-ink",
                      )}
                    >
                      {evalResult.metrics.price_impact_bps.toFixed(1)} bps（上限{" "}
                      {evalResult.metrics.max_slippage_bps} bps）
                    </div>
                  </div>
                  <div className="rounded-control border border-line/70 bg-panelAlt/60 px-2.5 py-2">
                    <div className="text-nano text-muted">Gas 估算 / 占比</div>
                    <div className="mt-0.5 text-micro font-semibold text-ink">
                      {fmtMoney(evalResult.metrics.gas_estimate_usd, 2, "USD")}（
                      {evalResult.metrics.gas_notional_pct.toFixed(2)}%）
                    </div>
                  </div>
                  <div className="rounded-control border border-line/70 bg-panelAlt/60 px-2.5 py-2">
                    <div className="text-nano text-muted">总摩擦成本 / 最少到手</div>
                    <div className="mt-0.5 text-micro font-semibold text-ink">
                      {evalResult.metrics.total_friction_bps.toFixed(1)} bps ·{" "}
                      {fmtMoney(evalResult.metrics.min_amount_out_usd, 0, "USD")}
                    </div>
                  </div>
                </div>

                {/* 6 Pillars Breakdown */}
                <div className="grid gap-2 sm:grid-cols-2">
                  {evalResult.checks.map((ck) => (
                    <div
                      key={ck.code}
                      className={clsx(
                        "rounded-control border px-3 py-2 text-micro",
                        ck.passed
                          ? "border-positive/25 bg-panelSolid text-inkSoft"
                          : "border-negative/35 bg-negativeSoft/65 text-negative",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2 font-semibold">
                        <span>
                          {ck.passed ? "✓" : "✕"} 支柱 {ck.pillar} · {ck.name_zh}
                        </span>
                        <Badge tone={ck.passed ? "positive" : "negative"}>
                          {ck.passed ? "通过" : "拦截"}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-nano leading-relaxed opacity-90">{ck.detail_zh}</p>
                    </div>
                  ))}
                </div>

                {evalResult.block_reasons.length > 0 ? (
                  <div className="rounded-control border border-negative/30 bg-negativeSoft/50 px-3 py-2 text-nano text-negative">
                    <div className="font-semibold">硬风控拦截原因：</div>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">
                      {evalResult.block_reasons.map((r, idx) => (
                        <li key={idx}>{r}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {evalResult.unsigned_intent ? (
                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-micro font-semibold text-ink">
                      <span className="inline-flex items-center gap-1.5">
                        <FileCode2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>未签名精确额度现货交易意图（供外部硬件/自托管钱包审阅签名）</span>
                      </span>
                      <Pill tone="accent">私钥零触碰 · 未广播</Pill>
                    </div>
                    <pre className="overflow-x-auto rounded border border-line/70 bg-panelAlt p-2.5 font-mono text-nano text-inkSoft">
                      {JSON.stringify(evalResult.unsigned_intent, null, 2)}
                    </pre>
                  </div>
                ) : null}
              </div>
            ) : null}
          </Card>
        </div>

        {/* Right 5 Cols: Composite (chain, contract_address) Whitelist Registry */}
        <div className="space-y-3.5 xl:col-span-5">
          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-1.5">
                  <Coins className="h-4 w-4 text-accent" aria-hidden />
                  <span>链上合约白名单注册表</span>
                </span>
              }
              description="按 (chain, contract_address) 唯一索引，点击任意行载入左侧模拟器。"
              aside={
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => void loadAssets()}
                    icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                  >
                    刷新
                  </Button>
                  {canAccessPrivate ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => setShowUpsert((v) => !v)}
                      disabled={!writeCaps.canMutateOnchainRegistry}
                      title={!writeCaps.canMutateOnchainRegistry ? writeCaps.frozenAdminReasonZh : undefined}
                      icon={<Plus className="h-3.5 w-3.5" aria-hidden />}
                    >
                      {showUpsert ? "收起" : "登记合约"}
                    </Button>
                  ) : (
                    <Pill tone="neutral">
                      <Lock className="mr-1 inline h-3 w-3" aria-hidden />
                      只读注册表
                    </Pill>
                  )}
                </div>
              }
            />

            {canAccessPrivate && !writeCaps.canMutateOnchainRegistry ? (
              <div className="px-3 pb-2">
                <Notice tone="info" title="本地研究模式已禁用链上注册表写入">
                  {writeCaps.frozenAdminReasonZh}
                </Notice>
              </div>
            ) : null}

            {canAccessPrivate ? (
              <Collapsible open={showUpsert && writeCaps.canMutateOnchainRegistry}>
                <form
                  onSubmit={handleUpsert}
                  className="mx-3 mb-3 space-y-2.5 rounded-control border border-accent/35 bg-panelAlt p-3"
                >
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="mb-0.5 block text-nano text-muted">公链</label>
                      <input
                        value={upsertForm.chain}
                        onChange={(e) => setUpsertForm((p) => ({ ...p, chain: e.target.value }))}
                        className={clsx(INPUT, "uppercase")}
                        required
                      />
                    </div>
                    <div>
                      <label className="mb-0.5 block text-nano text-muted">代号 Symbol</label>
                      <input
                        value={upsertForm.symbol}
                        onChange={(e) => setUpsertForm((p) => ({ ...p, symbol: e.target.value }))}
                        className={clsx(INPUT, "uppercase")}
                        required
                      />
                    </div>
                  </div>
                  <div>
                    <label className="mb-0.5 block text-nano text-muted">合约地址</label>
                    <input
                      value={upsertForm.contract_address}
                      onChange={(e) =>
                        setUpsertForm((p) => ({ ...p, contract_address: e.target.value }))
                      }
                      className={clsx(INPUT, "font-mono text-nano")}
                      required
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="mb-0.5 block text-nano text-muted">池子 TVL (USD)</label>
                      <input
                        type="number"
                        value={upsertForm.pool_tvl_usd}
                        onChange={(e) =>
                          setUpsertForm((p) => ({ ...p, pool_tvl_usd: e.target.value }))
                        }
                        className={clsx(INPUT, "num")}
                      />
                    </div>
                    <div>
                      <label className="mb-0.5 block text-nano text-muted">±2% 深度 (USD)</label>
                      <input
                        type="number"
                        value={upsertForm.depth_2pct_usd}
                        onChange={(e) =>
                          setUpsertForm((p) => ({ ...p, depth_2pct_usd: e.target.value }))
                        }
                        className={clsx(INPUT, "num")}
                      />
                    </div>
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <label className="inline-flex items-center gap-1.5 text-nano text-inkSoft">
                      <input
                        type="checkbox"
                        checked={upsertForm.is_whitelisted}
                        onChange={(e) =>
                          setUpsertForm((p) => ({ ...p, is_whitelisted: e.target.checked }))
                        }
                        className="accent-accent"
                      />
                      加入白名单放行
                    </label>
                    <Button type="submit" size="sm" variant="primary" loading={upserting}>
                      保存合约元数据
                    </Button>
                  </div>
                </form>
              </Collapsible>
            ) : null}

            {loadingAssets ? (
              <LoadingBlock label="正在加载链上合约白名单注册表…" rows={4} />
            ) : assetsErr ? (
              <ErrorBlock
                title="链上合约注册表读取失败"
                message={assetsErr}
                onRetry={() => void loadAssets()}
              />
            ) : assets.length === 0 ? (
              <EmptyBlock title="暂无已登记链上合约" />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>链 / 代号 / 合约</Th>
                    <Th align="right">TVL / 税率</Th>
                    <Th align="right">审计状态</Th>
                  </tr>
                </thead>
                <tbody>
                  {assets.map((item) => {
                    const selected =
                      item.chain.toUpperCase() === simForm.chain.toUpperCase() &&
                      item.contract_address.toLowerCase() ===
                        simForm.contract_address.toLowerCase();
                    return (
                      <tr
                        key={`${item.chain}:${item.contract_address}`}
                        onClick={() => handleSelectAsset(item)}
                        className={clsx(
                          "cursor-pointer transition-colors duration-fast",
                          selected ? "bg-accentSoft/55" : "hover:bg-panelAlt",
                        )}
                      >
                        <Td>
                          <div className="flex items-center gap-1.5">
                            <Badge tone="accent">{item.chain}</Badge>
                            <span className="num font-semibold text-ink">{item.symbol}</span>
                          </div>
                          <div
                            className="mt-0.5 font-mono text-nano text-muted"
                            title={item.contract_address}
                          >
                            {shortAddr(item.contract_address)}
                          </div>
                        </Td>
                        <Td align="right" className="num text-micro">
                          <div className="font-medium text-ink">
                            {fmtMoney(item.pool_tvl_usd, 0, "USD")}
                          </div>
                          <div className="text-nano text-muted">
                            税 {item.buy_tax_bps}/{item.sell_tax_bps} bps
                          </div>
                        </Td>
                        <Td align="right">
                          {item.is_honeypot || !item.is_whitelisted ? (
                            <Pill tone="negative">
                              <AlertTriangle className="mr-0.5 inline h-3 w-3" aria-hidden />
                              {item.is_honeypot ? "高危拦截" : "未白名单"}
                            </Pill>
                          ) : (
                            <Pill tone="positive">白名单已审</Pill>
                          )}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </TableWrap>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
