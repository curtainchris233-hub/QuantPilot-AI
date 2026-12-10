"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import {
  Activity,
  Bot,
  CheckCircle2,
  Coins,
  Database,
  Mail,
  Plug,
  RefreshCw,
  ShieldCheck,
  Webhook,
} from "lucide-react";
import { Button, Card, CardHeader, LoadingBlock, Notice, Pill } from "@/components/ui";
import { useToast } from "@/components/motion";
import { request, ApiError } from "@/lib/api/core";
import { hasActiveMarketByok, hasActiveLlmByok, readByokVault, saveByokVault } from "@/lib/byokVault";

type ProviderItem = {
  provider: string;
  name: string;
  subtitle: string;
  category: string;
  requires_key: boolean;
  configured: boolean;
  source: string;
  status: string;
  masked_hint: string | null;
  config: Record<string, unknown>;
  placeholder: string;
  description_zh: string;
  last_verified_at: string | null;
  last_used_at: string | null;
  last_error: string | null;
  usage: {
    window_key: string;
    used_count: number;
    quota_limit: number;
    warn_level: string;
  };
};

type QuotaMeter = {
  label: string;
  connected: boolean;
  used: number;
  limit: number;
  warn_level: string;
};

type ConnectionsPayload = {
  owner_scope: string;
  encryption_active: boolean;
  providers: ProviderItem[];
  quota_summary: {
    window_key: string;
    market_requests: QuotaMeter;
    email_deliveries: QuotaMeter;
    compute_jobs: QuotaMeter;
  };
};

const GUEST_DEFAULT_PROVIDERS: ProviderItem[] = [
  {
    provider: "twelvedata",
    name: "Twelve Data",
    subtitle: "行情数据",
    category: "market",
    requires_key: true,
    configured: false,
    source: "none",
    status: "UNCONFIGURED",
    masked_hint: null,
    config: {},
    placeholder: "填写密钥（免费层 800 次/日）",
    description_zh: "全球美/港/A/加密 1h/4h/日线行情。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 800, warn_level: "NORMAL" },
  },
  {
    provider: "finnhub",
    name: "Finnhub",
    subtitle: "行情与财务",
    category: "market",
    requires_key: true,
    configured: false,
    source: "none",
    status: "UNCONFIGURED",
    masked_hint: null,
    config: {},
    placeholder: "填写密钥（免费层 60 次/分）",
    description_zh: "美股行情、财务指标与新闻补充。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 3000, warn_level: "NORMAL" },
  },
  {
    provider: "crypto_public",
    name: "Binance / OKX",
    subtitle: "加密行情",
    category: "market",
    requires_key: false,
    configured: true,
    source: "public",
    status: "READY",
    masked_hint: "免密钥公共接口",
    config: {},
    placeholder: "公共只读免密钥",
    description_zh: "7×24 加密 1h/4h/日线闭合行情。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 10000, warn_level: "NORMAL" },
  },
  {
    provider: "llm",
    name: "Gemini / OpenAI",
    subtitle: "AI 分析",
    category: "ai",
    requires_key: true,
    configured: false,
    source: "none",
    status: "UNCONFIGURED",
    masked_hint: null,
    config: {},
    placeholder: "填写 AI API Key",
    description_zh: "个股研报解读与策略辅助生成。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 500, warn_level: "NORMAL" },
  },
  {
    provider: "resend",
    name: "Resend",
    subtitle: "邮件推送",
    category: "email",
    requires_key: true,
    configured: false,
    source: "none",
    status: "UNCONFIGURED",
    masked_hint: null,
    config: {},
    placeholder: "填写 Resend API Key（需管理员登录）",
    description_zh: "每日早报与正式信号提醒（需管理员登录）。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 100, warn_level: "NORMAL" },
  },
  {
    provider: "tradingview",
    name: "TradingView",
    subtitle: "信号接入",
    category: "webhook",
    requires_key: true,
    configured: false,
    source: "none",
    status: "UNCONFIGURED",
    masked_hint: null,
    config: {},
    placeholder: "配置 Webhook 验签密钥（需管理员登录）",
    description_zh: "接收 TradingView 告警并经规则校验入账。",
    last_verified_at: null,
    last_used_at: null,
    last_error: null,
    usage: { window_key: "", used_count: 0, quota_limit: 1000, warn_level: "NORMAL" },
  },
];

function providerIcon(id: string) {
  if (id === "twelvedata") return <Activity className="h-5 w-5 text-[#1664FF]" aria-hidden />;
  if (id === "finnhub") return <Database className="h-5 w-5 text-emerald-600" aria-hidden />;
  if (id === "crypto_public") return <Coins className="h-5 w-5 text-amber-500" aria-hidden />;
  if (id === "llm") return <Bot className="h-5 w-5 text-indigo-600" aria-hidden />;
  if (id === "resend") return <Mail className="h-5 w-5 text-sky-600" aria-hidden />;
  return <Webhook className="h-5 w-5 text-slate-700 dark:text-slate-200" aria-hidden />;
}

function statusPillMeta(status: string): { label: string; tone: "positive" | "negative" | "caution" | "accent" | "neutral" } {
  const s = (status || "").toUpperCase();
  if (s === "VERIFIED") return { label: "已验证", tone: "positive" };
  if (s === "READY") return { label: "免密就绪", tone: "accent" };
  if (s === "CONFIGURED") return { label: "已加密保存", tone: "accent" };
  if (s === "INVALID_KEY") return { label: "密钥无效", tone: "negative" };
  if (s === "RATE_LIMITED") return { label: "已限流", tone: "caution" };
  if (s === "ERROR") return { label: "连接异常", tone: "negative" };
  return { label: "待配置", tone: "neutral" };
}

export function CloudConnectionsPanel({ canAccessPrivate }: { canAccessPrivate: boolean }) {
  const { toast } = useToast();
  const [loading, setLoading] = useState(canAccessPrivate);
  const [payload, setPayload] = useState<ConnectionsPayload | null>(null);
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [busyProvider, setBusyProvider] = useState<string | null>(null);
  const [testMessages, setTestMessages] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [hasLegacyLocalByok, setHasLegacyLocalByok] = useState(false);
  const [localVaultTick, setLocalVaultTick] = useState(0);
  /** 管理员读取云端配置失败：状态是「未知」，不能退回访客默认列表或 0 用量。 */
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadConnections = useCallback(async () => {
    if (!canAccessPrivate) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await request<ConnectionsPayload>("/api/settings/connections");
      setPayload(res);
      setLoadError(null);
    } catch (err) {
      setPayload(null);
      setLoadError((err as ApiError)?.message || "网络请求失败，未取得任何云端配置");
    } finally {
      setLoading(false);
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    void loadConnections();
  }, [loadConnections]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const v = readByokVault();
    setHasLegacyLocalByok(hasActiveMarketByok(v) || hasActiveLlmByok(v));
  }, [localVaultTick]);

  const localVault = typeof window !== "undefined" ? readByokVault() : null;
  const providers = (payload?.providers ?? GUEST_DEFAULT_PROVIDERS).map((p) => {
    if (canAccessPrivate || !localVault) return p;
    if (
      (p.provider === "twelvedata" || p.provider === "finnhub") &&
      localVault.marketProvider === p.provider &&
      Boolean(localVault.marketApiKey?.trim())
    ) {
      return {
        ...p,
        configured: true,
        status: "CONFIGURED",
        masked_hint: "已存当前浏览器（本机 BYOK）",
      };
    }
    if (p.provider === "llm" && Boolean(localVault.llmApiKey?.trim())) {
      return {
        ...p,
        configured: true,
        status: "CONFIGURED",
        masked_hint: "已存当前浏览器（本机 BYOK）",
      };
    }
    return p;
  });
  const quota = payload?.quota_summary ?? {
    window_key: "",
    market_requests: { label: "行情请求", connected: false, used: 0, limit: 800, warn_level: "NORMAL" },
    email_deliveries: { label: "邮件发送", connected: false, used: 0, limit: 100, warn_level: "NORMAL" },
    compute_jobs: { label: "计算任务", connected: false, used: 0, limit: 200, warn_level: "NORMAL" },
  };

  const handleSave = async (provider: string) => {
    const val = (inputs[provider] || "").trim();
    if (!val && provider !== "crypto_public") {
      toast({ tone: "danger", title: "请先输入有效密钥" });
      return;
    }
    setBusyProvider(provider);
    try {
      if (!canAccessPrivate) {
        // Guest trial mode: strictly browser-local for market/LLM trial; never uploads to public server
        if (provider === "twelvedata" || provider === "finnhub") {
          const cur = readByokVault();
          saveByokVault({ ...cur, marketProvider: provider, marketApiKey: val });
          setInputs((prev) => ({ ...prev, [provider]: "" }));
          setLocalVaultTick((t) => t + 1);
          toast({ tone: "success", title: `已保存 ${provider} 本机体验密钥（仅存当前浏览器）` });
        } else if (provider === "llm") {
          const cur = readByokVault();
          saveByokVault({ ...cur, llmProvider: "openai", llmApiKey: val });
          setInputs((prev) => ({ ...prev, [provider]: "" }));
          setLocalVaultTick((t) => t + 1);
          toast({ tone: "success", title: "已保存 AI 本机体验密钥（仅存当前浏览器）" });
        } else {
          toast({ tone: "info", title: "邮件推送与 Webhook 云端配置需管理员登录后保存" });
        }
        return;
      }

      await request(`/api/settings/connections/${encodeURIComponent(provider)}`, {
        method: "PUT",
        body: JSON.stringify({ api_key: val }),
      });
      setInputs((prev) => ({ ...prev, [provider]: "" }));
      toast({ tone: "success", title: "已加密安全保存到云端，浏览器不再回显明文" });
      await loadConnections();
    } catch (err) {
      toast({
        tone: "danger",
        title: "保存失败",
        description: (err as ApiError)?.message || "请检查密钥格式或权限",
      });
    } finally {
      setBusyProvider(null);
    }
  };

  const handleTest = async (provider: string) => {
    if (!canAccessPrivate) {
      toast({ tone: "info", title: "服务端连通性测试与定时调度校验需管理员登录" });
      return;
    }
    setBusyProvider(provider);
    try {
      const typed = (inputs[provider] || "").trim();
      const res = await request<{ ok: boolean; status: string; message: string }>(
        `/api/settings/connections/${encodeURIComponent(provider)}/test`,
        {
          method: "POST",
          body: JSON.stringify(typed ? { api_key: typed } : {}),
        },
      );
      setTestMessages((prev) => ({ ...prev, [provider]: { ok: res.ok, text: res.message } }));
      toast({ tone: res.ok ? "success" : "danger", title: res.ok ? "连接测试通过" : "连接测试未通过", description: res.message });
      await loadConnections();
    } catch (err) {
      const msg = (err as ApiError)?.message || "测试连接失败";
      setTestMessages((prev) => ({ ...prev, [provider]: { ok: false, text: msg } }));
      toast({ tone: "danger", title: "测试失败", description: msg });
    } finally {
      setBusyProvider(null);
    }
  };

  if (loading) {
    return <LoadingBlock label="正在加载云端服务接入状态与免费额度…" rows={6} />;
  }

  if (canAccessPrivate && !payload) {
    return (
      <Card>
        <CardHeader
          title="服务接入"
          description="云端配置由服务端加密保存；读取失败时不能用一个默认列表代替真实状态。"
        />
        <div className="border-t border-line p-4">
          <Notice tone="danger" title="云端服务配置读取失败（本次未读取）">
            服务端没有返回配置，页面不显示默认服务列表，也不把用量当作 0。
            {loadError ? (
              <span className="mt-1 block text-nano text-inkSoft">原因：{loadError}</span>
            ) : null}
          </Notice>
          <div className="mt-3">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                void loadConnections();
              }}
            >
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden />
              重新读取配置
            </Button>
          </div>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      {!canAccessPrivate ? (
        <Notice tone="info" title="服务接入（云端加密库与浏览器 BYOK 统一入口）">
          云端加密密钥库（Resend 邮件、TradingView Webhook 等）仅对管理员工作台开放；公开访客可在此填入免费的 Twelve Data、Finnhub 或 AI 密钥（仅保存在当前浏览器，绝不上传服务器）。
        </Notice>
      ) : hasLegacyLocalByok ? (
        <Notice tone="info" title="安全迁移提示：检测到本机浏览器曾保存临时体验密钥">
          为确保关闭浏览器后云端后台任务仍可正常拉取行情与分析，请在下方重新填入并保存到云端加密库（系统不会自动上传本机旧密钥）。
        </Notice>
      ) : null}

      {/* 2x3 Provider Grid matching 07-系统设置.png */}
      <div
        data-design-region="服务接入卡片"
        className="grid grid-cols-1 gap-3.5 md:grid-cols-2"
      >
        {providers.map((p) => {
          const pill = statusPillMeta(p.status);
          const isBusy = busyProvider === p.provider;
          const testMsg = testMessages[p.provider];
          const isGuestAdminOnly = !canAccessPrivate && (p.provider === "resend" || p.provider === "tradingview");
          const isKeyless = !p.requires_key;
          return (
            <Card key={p.provider} className="flex flex-col justify-between p-4">
              <div>
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-subcard border border-line bg-panelSolid">
                      {providerIcon(p.provider)}
                    </div>
                    <div className="min-w-0">
                      <div className="truncate text-body font-bold text-ink">{p.name}</div>
                      <div className="text-micro text-muted">{p.subtitle}</div>
                    </div>
                  </div>
                  <Pill tone={pill.tone}>{pill.label}</Pill>
                </div>

                <p className="mt-2.5 text-micro text-muted">{p.description_zh}</p>

                {p.masked_hint ? (
                  <div className="mt-2 flex items-center gap-1.5 text-nano text-inkSoft">
                    <ShieldCheck className="h-3.5 w-3.5 text-positive" aria-hidden />
                    <span>当前凭据：{p.masked_hint}</span>
                  </div>
                ) : null}

                {testMsg ? (
                  <div
                    className={clsx(
                      "mt-2 rounded-control px-2.5 py-1.5 text-nano",
                      testMsg.ok ? "bg-positiveSoft text-positive" : "bg-negativeSoft text-negative",
                    )}
                  >
                    {testMsg.text}
                  </div>
                ) : p.last_error ? (
                  <div className="mt-2 rounded-control bg-negativeSoft px-2.5 py-1.5 text-nano text-negative">
                    {p.last_error}
                  </div>
                ) : null}
              </div>

              <div
                data-testid={p.provider === "resend" && canAccessPrivate ? "resend-vault-form" : undefined}
                className="mt-3.5 flex flex-wrap items-center gap-2"
              >
                {isKeyless ? (
                  <>
                    <span className="min-w-[140px] flex-1 rounded-control border border-dashed border-line bg-panelAlt/45 px-3 py-1.5 text-micro text-muted">
                      免密钥公共接口，开箱即用
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={isBusy || !canAccessPrivate}
                      onClick={() => void handleTest(p.provider)}
                    >
                      {canAccessPrivate ? "测试连接" : "已就绪"}
                    </Button>
                  </>
                ) : isGuestAdminOnly ? (
                  <>
                    <span className="min-w-[140px] flex-1 rounded-control border border-dashed border-line bg-panelAlt/45 px-3 py-1.5 text-micro text-muted">
                      管理员登录后可在云端加密配置
                    </span>
                    <Button size="sm" variant="secondary" href="/login?next=%2Fsettings">
                      管理员登录
                    </Button>
                  </>
                ) : (
                  <>
                    <input
                      type="password"
                      autoComplete="off"
                      value={inputs[p.provider] || ""}
                      onChange={(e) => setInputs((prev) => ({ ...prev, [p.provider]: e.target.value }))}
                      placeholder={p.masked_hint ? "重新填写以覆盖现有密钥" : p.placeholder}
                      aria-label={`${p.name} 密钥`}
                      className="min-w-[140px] flex-1 rounded-control border border-line bg-panelSolid px-3 py-1.5 text-label text-ink outline-none focus:border-accent focus:ring-2 focus:ring-focus/25"
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={isBusy}
                      onClick={() => void handleSave(p.provider)}
                    >
                      {isBusy ? "处理中…" : canAccessPrivate ? "保存" : "存至本机"}
                    </Button>
                    {canAccessPrivate ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={isBusy}
                        onClick={() => void handleTest(p.provider)}
                      >
                        测试连接
                      </Button>
                    ) : null}
                  </>
                )}
              </div>
            </Card>
          );
        })}
      </div>

      {/* Bottom 3-Meter Free-Tier Quota Bar matching 07-系统设置.png */}
      <Card data-design-region="免费额度与用量">
        <CardHeader
          title="免费额度与用量"
          aside={
            canAccessPrivate ? (
              <button
                type="button"
                onClick={() => void loadConnections()}
                className="inline-flex items-center gap-1 text-micro text-muted hover:text-accent"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                刷新统计
              </button>
            ) : (
              <span className="text-nano text-muted">70% 预警 · 85% 降载 · 100% 熔断止费</span>
            )
          }
        />
        <div className="grid grid-cols-1 gap-4 px-4 pb-4 md:grid-cols-3 md:divide-x md:divide-line/60">
          {[quota.market_requests, quota.email_deliveries, quota.compute_jobs].map((m, idx) => {
            const pct = m.connected && m.limit > 0 ? Math.min(100, Math.round((m.used / m.limit) * 100)) : 0;
            return (
              <div key={m.label} className={clsx("space-y-1.5", idx > 0 && "md:pl-4")}>
                <div className="flex items-center justify-between text-label">
                  <span className="font-semibold text-ink">{m.label}</span>
                  <span className="num text-micro text-muted">
                    {m.connected ? `${m.used} / ${m.limit}` : "尚未连接"}
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-panelAlt">
                  <div
                    className={clsx(
                      "h-full rounded-full transition-all",
                      m.warn_level === "STOP_100" || m.warn_level === "CRITICAL_95"
                        ? "bg-negative"
                        : m.warn_level === "THROTTLE_85" || m.warn_level === "WARN_70"
                          ? "bg-caution"
                          : "bg-accent",
                    )}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-nano text-muted">
                  <span>{m.connected ? `已用 ${pct}%` : "免费层默认保护"}</span>
                  {m.connected && m.warn_level === "NORMAL" ? (
                    <span className="inline-flex items-center gap-1 text-positive">
                      <CheckCircle2 className="h-3 w-3" aria-hidden /> 正常
                    </span>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
