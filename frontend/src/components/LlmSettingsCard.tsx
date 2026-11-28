"use client";

import { useCallback, useEffect, useState } from "react";
import { KeyRound, Save, Sparkles, Trash2, Wifi } from "lucide-react";
import {
  ApiError,
  fetchLlmSettings,
  testLlmConnection,
  updateLlmSettings,
  type LlmSettingsPublic,
} from "@/lib/api";
import {
  Button,
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  Pill,
  formatDateTime,
} from "@/components/ui";
import {
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  useToast,
} from "@/components/motion";

const PROVIDER_LABELS: Record<string, string> = {
  deepseek: "DeepSeek（推荐，性价比高）",
  openai: "OpenAI",
  openai_compatible: "OpenAI 兼容接口（中转/本地 Ollama/vLLM）",
  anthropic: "Anthropic Claude",
};

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function LlmSettingsCard() {
  const { toast } = useToast();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [llm, setLlm] = useState<LlmSettingsPublic | null>(null);

  const [provider, setProvider] = useState("deepseek");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [timeoutSec, setTimeoutSec] = useState("15");
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(false);
  const [testing, setTesting] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchLlmSettings();
      setLlm(data);
      const nextProvider = data.provider || "deepseek";
      setProvider(nextProvider);
      setBaseUrl(data.base_url || "");
      setModel(data.model || "");
      setTimeoutSec(String(data.timeout_seconds ?? 15));
      setApiKey("");
      if (nextProvider === "openai_compatible") setShowAdvanced(true);
    } catch (e) {
      const err = e as ApiError;
      setError(err.message || "读取大模型配置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleProviderChange = (nextProvider: string) => {
    setProvider(nextProvider);
    const defaults = llm?.provider_defaults?.[nextProvider];
    if (defaults) {
      setBaseUrl(defaults.base_url);
      setModel(defaults.model);
    }
    if (nextProvider === "openai_compatible") {
      setShowAdvanced(true);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await updateLlmSettings({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        timeout_seconds: Number(timeoutSec) || 15,
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      });
      setLlm(res.llm);
      setApiKey("");
      setSavedTick(true);
      window.setTimeout(() => setSavedTick(false), 1400);
      toast({
        tone: res.llm.configured ? "success" : "warn",
        title: res.llm.configured ? "大模型配置已保存" : "配置已保存（未填密钥）",
        description: res.message,
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "保存大模型配置失败",
        description: `${err.message}${err.code ? `（${err.code}）` : ""}`,
      });
    } finally {
      setSaving(false);
    }
  };

  const handleClearKey = async () => {
    setSaving(true);
    try {
      const res = await updateLlmSettings({ clear_api_key: true });
      setLlm(res.llm);
      setApiKey("");
      setConfirmClear(false);
      toast({
        tone: "warn",
        title: "已清除保存的 API Key",
        description: "系统已切回免费本地规则化证据简报模式。",
      });
    } catch (e) {
      const err = e as ApiError;
      toast({ tone: "danger", title: "清除密钥失败", description: err.message });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    try {
      const res = await testLlmConnection({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      });
      toast({
        tone: res.ok ? "success" : "danger",
        title: res.ok ? `大模型接口连通正常（${res.latency_ms} ms）` : "连通性测试未通过",
        description: res.message,
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "连通性测试异常",
        description: err.message || "请检查接口地址与 API Key 是否正确。",
      });
    } finally {
      setTesting(false);
    }
  };

  const canTest = Boolean(llm?.configured || apiKey.trim());
  const advancedExpanded = showAdvanced || provider === "openai_compatible";

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Sparkles className="h-4 w-4 text-accent" aria-hidden />
            AI 大模型解读配置（服务端隔离）
            {llm ? (
              llm.configured ? (
                <Pill tone="positive">
                  已启用 · {llm.key_source === "saved" ? "已保存密钥" : "环境变量"}
                </Pill>
              ) : (
                <Pill tone="neutral">未配置 · 使用免费规则化简报</Pill>
              )
            ) : null}
          </span>
        }
        description={
          <span className="text-micro text-muted">
            用于「AI 研报」与「快讯影响分析」的深度解读。未配置 Key 时所有功能均可免费运行；密钥仅存服务端数据库，永不回传明文。
          </span>
        }
        aside={
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={handleTest}
              loading={testing}
              disabled={!canTest}
              icon={<Wifi className="h-3.5 w-3.5" />}
              title={canTest ? "发起一次轻量探测请求" : "请先粘贴 API Key 或配置环境变量后再测试"}
            >
              测试连通性
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={handleSave}
              loading={saving}
              success={savedTick}
              icon={<Save className="h-3.5 w-3.5" />}
            >
              保存配置
            </Button>
          </div>
        }
      />

      {loading ? <LoadingBlock rows={3} /> : null}
      {error ? <ErrorBlock title="读取 LLM 配置失败" message={error} onRetry={load} /> : null}

      {!loading && llm ? (
        <div className="space-y-3 border-t border-line px-4 py-3.5">
          <div className="grid gap-3 md:grid-cols-3">
            <label className="block space-y-1">
              <span className="text-micro font-medium text-inkSoft">模型服务商</span>
              <select
                value={provider}
                onChange={(e) => handleProviderChange(e.target.value)}
                className={INPUT}
              >
                {(llm.supported_providers || ["deepseek", "openai", "openai_compatible", "anthropic"]).map(
                  (p) => (
                    <option key={p} value={p}>
                      {PROVIDER_LABELS[p] || p}
                    </option>
                  ),
                )}
              </select>
            </label>

            <label className="block space-y-1">
              <span className="text-micro font-medium text-inkSoft">模型名称（Model）</span>
              <input
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="例如 deepseek-chat / gpt-4o-mini"
                className={`${INPUT} font-mono`}
              />
            </label>

            <label className="block space-y-1">
              <span className="flex items-center justify-between text-micro font-medium text-inkSoft">
                <span className="inline-flex items-center gap-1">
                  <KeyRound className="h-3 w-3 text-muted" aria-hidden />
                  API Key（留空保持不变）
                </span>
                {llm.api_key_masked ? (
                  <span className="num text-nano text-positive">已存：{llm.api_key_masked}</span>
                ) : (
                  <span className="text-nano text-muted">尚未设置</span>
                )}
              </span>
              <input
                type="password"
                autoComplete="new-password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={llm.configured ? "输入新 Key 以覆盖，或留空保持不变" : "粘贴 sk-... 密钥"}
                className={`${INPUT} font-mono`}
              />
            </label>
          </div>

          {/* Progressive disclosure: Base URL & timeout stay tucked unless custom provider or expanded */}
          <Collapsible open={advancedExpanded}>
            <div className="grid gap-3 rounded-subcard border border-line bg-panelAlt/70 p-3 md:grid-cols-3">
              <label className="block space-y-1 md:col-span-2">
                <span className="text-micro font-medium text-inkSoft">自定义接口地址（Base URL）</span>
                <input
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="https://api.deepseek.com/v1"
                  className={`${INPUT} font-mono`}
                />
              </label>
              <label className="block space-y-1">
                <span className="text-micro font-medium text-inkSoft">请求超时（秒）</span>
                <input
                  value={timeoutSec}
                  onChange={(e) => setTimeoutSec(e.target.value)}
                  inputMode="decimal"
                  className={`${INPUT} num text-right`}
                />
              </label>
            </div>
          </Collapsible>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2.5 text-micro text-muted">
            <div className="flex flex-wrap items-center gap-3">
              {provider !== "openai_compatible" ? (
                <button
                  type="button"
                  onClick={() => setShowAdvanced((v) => !v)}
                  className="pressable inline-flex items-center gap-1 font-medium text-inkSoft hover:text-accentStrong"
                >
                  <ChevronToggle open={showAdvanced} />
                  <span>
                    {showAdvanced ? "收起接口高级选项" : `高级选项（默认接口 · 超时 ${timeoutSec}s）`}
                  </span>
                </button>
              ) : null}
              {llm.updated_at ? (
                <span className="num text-nano">更新于 {formatDateTime(llm.updated_at)}</span>
              ) : null}
            </div>
            {llm.key_source === "saved" ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setConfirmClear(true)}
                disabled={saving}
              >
                <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                <span className="text-negative">清除已保存密钥</span>
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={confirmClear}
        tone="danger"
        title="清除已保存的大模型 API Key？"
        description="清除后将永久删除服务端保存的密钥，AI 研报与事件影响分析将自动退化为免费规则化证据简报（仍可正常使用）。"
        confirmLabel="确认清除"
        loading={saving}
        onCancel={() => setConfirmClear(false)}
        onConfirm={handleClearKey}
      />
    </Card>
  );
}
