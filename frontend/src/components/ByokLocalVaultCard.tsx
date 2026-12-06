"use client";

import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Database,
  Download,
  KeyRound,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  Wifi,
  X,
} from "lucide-react";
import {
  BYOK_LLM_DEFAULTS,
  BYOK_MARKET_META,
  BYOK_UPDATED_EVENT,
  VISITOR_WATCHLIST_UPDATED_EVENT,
  clearAllVisitorLocalData,
  exportVisitorLocalBundle,
  hasActiveLlmByok,
  hasActiveMarketByok,
  importVisitorLocalBundle,
  maskSecret,
  readByokVault,
  readVisitorWatchlist,
  saveByokVault,
  testByokLlmKey,
  testByokMarketKey,
  type ByokLlmProvider,
  type ByokMarketProvider,
  type ByokVaultConfig,
} from "@/lib/byokVault";
import { readVisitorShadowStrategies } from "@/lib/visitorSandbox";
import { Button, Card, CardHeader, Notice, Pill } from "@/components/ui";
import { ConfirmDialog, useToast } from "@/components/motion";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function ByokLocalVaultCard({ compact = false }: { compact?: boolean }) {
  const { toast } = useToast();
  const [vault, setVault] = useState<ByokVaultConfig>(() => readByokVault());
  const [marketProvider, setMarketProvider] = useState<ByokMarketProvider>(vault.marketProvider);
  const [marketApiKey, setMarketApiKey] = useState("");
  const [preferLiveByok, setPreferLiveByok] = useState(vault.preferLiveByok);

  const [llmProvider, setLlmProvider] = useState<ByokLlmProvider>(vault.llmProvider);
  const [llmBaseUrl, setLlmBaseUrl] = useState(vault.llmBaseUrl);
  const [llmModel, setLlmModel] = useState(vault.llmModel);
  const [llmApiKey, setLlmApiKey] = useState("");

  const [testingMarket, setTestingMarket] = useState(false);
  const [testingLlm, setTestingLlm] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [watchCount, setWatchCount] = useState(0);
  const [sandboxCount, setSandboxCount] = useState(0);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const refreshCounts = () => {
    const v = readByokVault();
    setVault(v);
    setWatchCount(readVisitorWatchlist().length);
    setSandboxCount(readVisitorShadowStrategies().length);
  };

  useEffect(() => {
    refreshCounts();
    window.addEventListener(BYOK_UPDATED_EVENT, refreshCounts);
    window.addEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, refreshCounts);
    return () => {
      window.removeEventListener(BYOK_UPDATED_EVENT, refreshCounts);
      window.removeEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, refreshCounts);
    };
  }, []);

  const handleLlmProviderChange = (next: ByokLlmProvider) => {
    setLlmProvider(next);
    if (next !== "none") {
      const def = BYOK_LLM_DEFAULTS[next];
      setLlmBaseUrl(def.baseUrl);
      setLlmModel(def.model);
    }
  };

  const handleSave = () => {
    const saved = saveByokVault({
      marketProvider,
      preferLiveByok,
      ...(marketApiKey.trim() ? { marketApiKey: marketApiKey.trim() } : {}),
      llmProvider,
      llmBaseUrl: llmBaseUrl.trim() || BYOK_LLM_DEFAULTS.deepseek.baseUrl,
      llmModel: llmModel.trim() || BYOK_LLM_DEFAULTS.deepseek.model,
      ...(llmApiKey.trim() ? { llmApiKey: llmApiKey.trim() } : {}),
    });
    setVault(saved);
    setMarketApiKey("");
    setLlmApiKey("");
    toast({
      tone: "success",
      title: "自带密钥 (BYOK) 已保存至本机浏览器",
      description: "所有密钥仅保存在当前设备 localStorage，不会上传到任何服务器。",
    });
  };

  const handleTestMarket = async () => {
    setTestingMarket(true);
    try {
      const candidate: ByokVaultConfig = {
        ...vault,
        marketProvider,
        marketApiKey: marketApiKey.trim() || vault.marketApiKey,
      };
      const res = await testByokMarketKey(candidate);
      toast({
        tone: res.ok ? "success" : "danger",
        title: res.ok ? `行情源浏览器直连通过（${res.latencyMs} ms）` : "行情源直连未通过",
        description: res.message,
      });
    } finally {
      setTestingMarket(false);
    }
  };

  const handleTestLlm = async () => {
    setTestingLlm(true);
    try {
      const candidate: ByokVaultConfig = {
        ...vault,
        llmProvider,
        llmBaseUrl: llmBaseUrl.trim() || vault.llmBaseUrl,
        llmModel: llmModel.trim() || vault.llmModel,
        llmApiKey: llmApiKey.trim() || vault.llmApiKey,
      };
      const res = await testByokLlmKey(candidate);
      toast({
        tone: res.ok ? "success" : "danger",
        title: res.ok ? `大模型浏览器直连通过（${res.latencyMs} ms）` : "大模型直连未通过",
        description: res.message,
      });
    } finally {
      setTestingLlm(false);
    }
  };

  const handleExport = () => {
    const bundle = exportVisitorLocalBundle(false);
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `quantpilot-local-workspace-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    toast({
      tone: "success",
      title: "已导出本机工作台备份（默认不含明文密钥）",
      description: `包含 ${bundle.watchlist.length} 只本地自选、${bundle.sandbox_strategies.length} 个本地策略草稿与筛选预设。`,
    });
  };

  const handleImportFile = async (file: File | null) => {
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const res = importVisitorLocalBundle(parsed);
      refreshCounts();
      toast({
        tone: "success",
        title: "已恢复本机备份数据",
        description: `已同步 ${res.watchlistCount} 只本地自选股与本地配置。`,
      });
    } catch (err) {
      toast({
        tone: "danger",
        title: "导入本地备份失败",
        description: (err as Error).message || "请选择有效的 JSON 备份文件。",
      });
    }
  };

  const handleClearAll = () => {
    clearAllVisitorLocalData();
    setMarketProvider("none");
    setMarketApiKey("");
    setPreferLiveByok(false);
    setLlmProvider("none");
    setLlmApiKey("");
    setConfirmClear(false);
    refreshCounts();
    toast({
      tone: "warn",
      title: "已清空本机 BYOK 密钥与本地数据",
      description: "页面已恢复为默认公开预置多市场体验模式。",
    });
  };

  const marketReady = hasActiveMarketByok(vault);
  const llmReady = hasActiveLlmByok(vault);

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <KeyRound className="h-4 w-4 text-accent" aria-hidden />
            <span>自带密钥（BYOK）与浏览器本地存储</span>
            <Pill tone={marketReady ? "positive" : "neutral"}>
              {marketReady ? `行情直连：${vault.marketProvider}` : "行情：公开预置库 (免 Key)"}
            </Pill>
            <Pill tone={llmReady ? "positive" : "neutral"}>
              {llmReady ? `AI 直连：${vault.llmProvider}` : "AI：规则化证据简报"}
            </Pill>
          </span>
        }
        description="公开预置库已内置约 65 只美/港/A/加密核心标的日线与选股因子（零成本免登录）；如需查询全球任意代码或使用个人大模型解读，可在下方填写自己的 API Key，密钥仅存本机浏览器，永不上传服务器。"
      />

      <div className={compact ? "space-y-3 border-t border-line p-3.5" : "space-y-4 border-t border-line p-4"}>
        <Notice tone="info" title="零服务器存储承诺">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-micro">
            <span>① 密钥仅写入本机浏览器 localStorage；</span>
            <span>② 加密货币（如 BTC-USDT / SOL-USDT / DOGE-USDT）默认免密钥直连 Binance 公共现货行情；</span>
            <span>③ 本地自选（{watchCount} 只）与沙箱策略草稿（{sandboxCount} 套）随时可导出或一键清空。</span>
          </div>
        </Notice>

        <div className="grid gap-4 lg:grid-cols-2">
          {/* Market Data BYOK */}
          <div className="space-y-2.5 rounded-subcard border border-line bg-panelAlt/35 p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-label font-semibold text-ink">
                <Database className="h-3.5 w-3.5 text-accent" aria-hidden />
                <span>个人行情数据 Key（解锁全球任意标的）</span>
              </div>
              <span className="num text-nano text-muted">当前：{maskSecret(vault.marketApiKey)}</span>
            </div>

            <label className="block space-y-1">
              <span className="text-micro text-muted">行情服务商（支持浏览器直连）</span>
              <select
                className={INPUT}
                value={marketProvider}
                onChange={(e) => setMarketProvider(e.target.value as ByokMarketProvider)}
              >
                <option value="none">仅使用公开预置库（免 Key）</option>
                {Object.entries(BYOK_MARKET_META).map(([k, m]) => (
                  <option key={k} value={k}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>

            {marketProvider !== "none" ? (
              <>
                <label className="block space-y-1">
                  <span className="text-micro text-muted">API Key（留空保持已存密钥不变）</span>
                  <input
                    type="password"
                    autoComplete="off"
                    className={INPUT}
                    value={marketApiKey}
                    onChange={(e) => setMarketApiKey(e.target.value)}
                    placeholder={marketReady ? `已保存（${maskSecret(vault.marketApiKey)}），输入新密钥可覆盖` : "粘贴您的个人免费行情 API Key"}
                  />
                </label>
                <label className="flex items-center gap-2 text-micro text-inkSoft">
                  <input
                    type="checkbox"
                    checked={preferLiveByok}
                    onChange={(e) => setPreferLiveByok(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-lineStrong accent-accent"
                  />
                  <span>对预置库内标的也优先使用个人 Key 拉取最新日线</span>
                </label>
              </>
            ) : null}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                size="sm"
                variant="secondary"
                loading={testingMarket}
                disabled={marketProvider === "none"}
                icon={<Wifi className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleTestMarket()}
              >
                测试行情直连
              </Button>
            </div>
          </div>

          {/* LLM BYOK */}
          <div className="space-y-2.5 rounded-subcard border border-line bg-panelAlt/35 p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-label font-semibold text-ink">
                <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                <span>个人大模型 Key（AI 写策略 / 研报解读）</span>
              </div>
              <span className="num text-nano text-muted">当前：{maskSecret(vault.llmApiKey)}</span>
            </div>

            <label className="block space-y-1">
              <span className="text-micro text-muted">模型服务商</span>
              <select
                className={INPUT}
                value={llmProvider}
                onChange={(e) => handleLlmProviderChange(e.target.value as ByokLlmProvider)}
              >
                <option value="none">不使用外部大模型（默认规则引擎）</option>
                {Object.entries(BYOK_LLM_DEFAULTS).map(([k, m]) => (
                  <option key={k} value={k}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>

            {llmProvider !== "none" ? (
              <>
                <div className="grid gap-2 sm:grid-cols-2">
                  <label className="block space-y-1">
                    <span className="text-micro text-muted">接口地址 (Base URL)</span>
                    <input
                      type="text"
                      className={INPUT}
                      value={llmBaseUrl}
                      onChange={(e) => setLlmBaseUrl(e.target.value)}
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-micro text-muted">模型名称</span>
                    <input
                      type="text"
                      className={INPUT}
                      value={llmModel}
                      onChange={(e) => setLlmModel(e.target.value)}
                    />
                  </label>
                </div>
                <label className="block space-y-1">
                  <span className="text-micro text-muted">API Key（仅存本机浏览器）</span>
                  <input
                    type="password"
                    autoComplete="off"
                    className={INPUT}
                    value={llmApiKey}
                    onChange={(e) => setLlmApiKey(e.target.value)}
                    placeholder={llmReady ? `已保存（${maskSecret(vault.llmApiKey)}），输入新密钥可覆盖` : "粘贴您的 sk-... 大模型 API Key"}
                  />
                </label>
              </>
            ) : null}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                size="sm"
                variant="secondary"
                loading={testingLlm}
                disabled={llmProvider === "none"}
                icon={<Wifi className="h-3.5 w-3.5" aria-hidden />}
                onClick={() => void handleTestLlm()}
              >
                测试模型直连
              </Button>
            </div>
          </div>
        </div>

        {/* Save + Local Storage Backup Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              icon={<Save className="h-3.5 w-3.5" aria-hidden />}
              onClick={handleSave}
            >
              保存到本机浏览器
            </Button>
            <Button
              size="sm"
              variant="secondary"
              icon={<Download className="h-3.5 w-3.5" aria-hidden />}
              onClick={handleExport}
            >
              导出本地数据备份
            </Button>
            <Button
              size="sm"
              variant="secondary"
              icon={<Upload className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => fileRef.current?.click()}
            >
              导入恢复
            </Button>
            <input
              ref={fileRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={(e) => {
                void handleImportFile(e.target.files?.[0] || null);
                e.target.value = "";
              }}
            />
          </div>

          <Button
            size="sm"
            variant="ghost"
            icon={<Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />}
            onClick={() => setConfirmClear(true)}
          >
            清空本地密钥与缓存
          </Button>
        </div>
      </div>

      <ConfirmDialog
        open={confirmClear}
        tone="danger"
        title="确认清空当前浏览器的 BYOK 密钥与本地自选？"
        description="此操作仅清空您当前浏览器中的 localStorage 密钥、本地自选股与沙箱草稿，不影响任何云端数据。"
        confirmLabel="确认清空"
        cancelLabel="取消"
        onConfirm={handleClearAll}
        onCancel={() => setConfirmClear(false)}
      />
    </Card>
  );
}

/**
 * Compact header trigger shown ONLY in PUBLIC_READ_ONLY showcase mode so visitors can configure
 * BYOK keys or manage browser-local storage from Screener / Trend / Strategy in one click.
 */
export function ByokTriggerButton({ className }: { className?: string }) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(false);

  useEffect(() => {
    const sync = () => setActive(hasActiveMarketByok() || hasActiveLlmByok());
    sync();
    window.addEventListener(BYOK_UPDATED_EVENT, sync);
    return () => window.removeEventListener(BYOK_UPDATED_EVENT, sync);
  }, []);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`pressable inline-flex items-center gap-1.5 rounded-pill border px-2.5 py-1 text-nano font-semibold transition-colors ${
          active
            ? "border-positive/40 bg-positiveSoft/70 text-positive"
            : "border-accent/35 bg-accentSoft/60 text-accentStrong hover:border-accent"
        } ${className || ""}`}
        title="公开预置库已可免登录使用；点击可配置个人自带密钥（仅存本机浏览器）解锁全球任意标的与 AI 解读"
      >
        {active ? (
          <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden />
        ) : (
          <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden />
        )}
        <span>{active ? "BYOK 本地密钥已生效" : "自带密钥 (BYOK)"}</span>
      </button>

      {open ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-3 backdrop-blur-[2px]"
          role="dialog"
          aria-modal="true"
          aria-label="自带密钥与本地存储配置"
          onClick={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <div className="relative max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-card">
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="关闭 BYOK 面板"
              className="absolute right-3 top-3 z-10 flex h-8 w-8 items-center justify-center rounded-full border border-line bg-panelSolid text-muted hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
            <ByokLocalVaultCard compact />
          </div>
        </div>
      ) : null}
    </>
  );
}
