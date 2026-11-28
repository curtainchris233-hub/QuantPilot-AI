"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, Code2, Copy, Download, ShieldCheck, Webhook, X } from "lucide-react";
import { fetchSymbolPineScript, type ChanlunPreset, type PineScriptExportResponse } from "@/lib/api";
import { Button, Notice, Pill, SegmentedTabs } from "@/components/ui";

type ModalTab = "script" | "webhook";

export function PineExportAction({
  symbol,
  interval,
  allowShort,
  preset = "practical",
}: {
  symbol: string;
  interval: string;
  allowShort: boolean;
  preset?: ChanlunPreset;
}) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<ModalTab>("script");
  const [loading, setLoading] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [data, setData] = useState<PineScriptExportResponse | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    const prevFocus = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => closeBtnRef.current?.focus(), 20);
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), a[href], input:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        );
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
      prevFocus?.focus?.();
    };
  }, [open]);

  const handleExport = async () => {
    setOpen(true);
    setTab("script");
    setLoading(true);
    setErrMsg(null);
    setCopiedKey(null);
    try {
      const res = await fetchSymbolPineScript(symbol, {
        interval,
        allow_short: allowShort,
        preset,
      });
      setData(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "生成 TradingView 脚本失败");
    } finally {
      setLoading(false);
    }
  };

  const copyText = async (text: string, key: string) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
    } catch {
      setErrMsg("浏览器剪贴板权限受限，请直接手动选中复制或下载 .pine 文件。");
    }
  };

  const handleDownload = () => {
    if (!data?.script) return;
    const blob = new Blob([data.script], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = data.filename || `QuantPilot_${symbol}_${interval}.pine`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const webhookUrl = useMemo(() => {
    const path = data?.webhook_template?.endpoint_path || "/api/qp/signals/webhook/tradingview";
    if (typeof window !== "undefined" && window.location?.origin) {
      return `${window.location.origin}${path}`;
    }
    return `https://<您的部署域名>${path}`;
  }, [data]);

  const webhookJsonText = useMemo(() => {
    if (!data?.webhook_template?.sample_payload) return "";
    return JSON.stringify(data.webhook_template.sample_payload, null, 2);
  }, [data]);

  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        className="w-full"
        onClick={handleExport}
        icon={<Code2 className="h-3.5 w-3.5 text-accent" aria-hidden />}
      >
        导出图表脚本与双向 Webhook
      </Button>

      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              className="fixed inset-0 z-[80] flex items-center justify-center p-3"
              role="presentation"
            >
              <div
                onClick={() => setOpen(false)}
                className="absolute inset-0 bg-slate-950/55 backdrop-blur-[2px]"
                aria-hidden
              />
              <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-label="导出 TradingView 指标与双向 Webhook"
                className="glass-card-dense relative z-10 flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-card border border-line bg-panel shadow-raised"
              >
                <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Code2 className="h-4 w-4 text-accent" aria-hidden />
                    <span className="text-body font-semibold text-ink">
                      TradingView 双向桥接导出
                    </span>
                    {data ? (
                      <Pill tone="accent">
                        {data.symbol} · {data.interval} · 中枢 {data.zhongshu_count} 个
                      </Pill>
                    ) : null}
                  </div>
                  <button
                    ref={closeBtnRef}
                    type="button"
                    onClick={() => setOpen(false)}
                    className="rounded-control p-1 text-muted transition-colors duration-fast hover:bg-panelAlt hover:text-ink"
                    aria-label="关闭窗口"
                  >
                    <X className="h-4 w-4" aria-hidden />
                  </button>
                </div>

            <div className="border-b border-line/70 px-4 py-2">
              <SegmentedTabs<ModalTab>
                ariaLabel="Pine 导出与 Webhook 配置切换"
                size="sm"
                value={tab}
                onChange={setTab}
                items={[
                  { id: "script", label: "① Pine v6 图表与告警脚本" },
                  { id: "webhook", label: "② Webhook 双向接收配置" },
                ]}
              />
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-4">
              {loading ? (
                <div className="rounded-control border border-line bg-panelAlt px-3 py-6 text-center text-micro text-muted">
                  正在从缠论结构计划生成 Pine Script v6 代码与 Webhook JSON 模板…
                </div>
              ) : errMsg ? (
                <div className="rounded-control border border-negative/30 bg-negativeSoft/60 px-3 py-2 text-micro text-negative">
                  {errMsg}
                </div>
              ) : data ? (
                tab === "script" ? (
                  <>
                    <p className="text-micro leading-relaxed text-inkSoft">
                      打开 TradingView 底部 <strong>Pine 编辑器</strong>，粘贴下方 MIT 原生脚本并点击{" "}
                      <strong>添加到图表</strong>，即可绘制入场/止损/目标位、1R 风险收益框、缠论中枢，并支持开启{" "}
                      <code>Enable QuantPilot Webhook JSON Alerts</code> 自动组装回传报文。
                    </p>

                    <div className="num grid grid-cols-2 gap-2 text-nano sm:grid-cols-4">
                      <div className="rounded-control border border-line/70 bg-panelAlt px-2.5 py-1.5">
                        <div className="text-muted">入场参考 Entry</div>
                        <div className="font-semibold text-ink">{data.levels.entry ?? "—"}</div>
                      </div>
                      <div className="rounded-control border border-line/70 bg-panelAlt px-2.5 py-1.5">
                        <div className="text-muted">止损防守 Stop</div>
                        <div className="font-semibold text-negative">
                          {data.levels.stop_loss ?? "—"}
                        </div>
                      </div>
                      <div className="rounded-control border border-line/70 bg-panelAlt px-2.5 py-1.5">
                        <div className="text-muted">第一目标 T1</div>
                        <div className="font-semibold text-positive">
                          {data.levels.target_1 ?? "—"}
                        </div>
                      </div>
                      <div className="rounded-control border border-line/70 bg-panelAlt px-2.5 py-1.5">
                        <div className="text-muted">第二目标 T2</div>
                        <div className="font-semibold text-positive">
                          {data.levels.target_2 ?? "—"}
                        </div>
                      </div>
                    </div>

                    <pre className="max-h-72 overflow-auto rounded-control border border-lineStrong bg-slate-950 p-3 font-mono text-[11.5px] leading-relaxed text-slate-100">
                      <code>{data.script}</code>
                    </pre>
                  </>
                ) : (
                  <div className="space-y-3">
                    <Notice tone="info">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
                        <span>
                          安全红线：外部 Webhook 强制校验 <code>hmac.compare_digest</code> 密钥，串联{" "}
                          <strong>RiskGuard → AI Veto → 18 条交易法则</strong> 三闸联审，100% 进入人工待复核队列，绝不自动盲打实盘市价单。
                        </span>
                      </span>
                    </Notice>

                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-ink">
                          <Webhook className="h-3.5 w-3.5 text-accent" aria-hidden />
                          <span>1. TradingView 警报「通知 → Webhook URL」</span>
                        </span>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => copyText(webhookUrl, "url")}
                          icon={
                            copiedKey === "url" ? (
                              <Check className="h-3.5 w-3.5" aria-hidden />
                            ) : (
                              <Copy className="h-3.5 w-3.5" aria-hidden />
                            )
                          }
                        >
                          {copiedKey === "url" ? "已复制地址" : "复制 URL"}
                        </Button>
                      </div>
                      <div className="overflow-x-auto rounded-control border border-line bg-panelAlt px-3 py-2 font-mono text-micro text-ink">
                        {webhookUrl}
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-micro font-semibold text-ink">
                          2. 标准 JSON 消息模板（或直接在脚本参数填入密钥启用 <code>alert()</code>）
                        </span>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => copyText(webhookJsonText, "json")}
                          icon={
                            copiedKey === "json" ? (
                              <Check className="h-3.5 w-3.5" aria-hidden />
                            ) : (
                              <Copy className="h-3.5 w-3.5" aria-hidden />
                            )
                          }
                        >
                          {copiedKey === "json" ? "已复制 JSON" : "复制 JSON 模板"}
                        </Button>
                      </div>
                      <pre className="max-h-52 overflow-auto rounded-control border border-lineStrong bg-slate-950 p-3 font-mono text-[11.5px] leading-relaxed text-slate-100">
                        <code>{webhookJsonText}</code>
                      </pre>
                      <p className="text-nano text-muted">
                        提示：请前往「信号中心 → 预警与外部接入」一键生成 <code>webhook_secret</code> 并替换上方{" "}
                        <code>&lt;YOUR_WEBHOOK_SECRET&gt;</code>；亦可在无公网域名时直接点击「本地模拟发送告警」体验完整闭环。
                      </p>
                    </div>
                  </div>
                )
              ) : null}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/60 px-4 py-2.5">
              <span className="text-nano text-muted">
                {data?.filename || `QuantPilot_${symbol}.pine`} · MIT Clean-Room Two-Way Bridge
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={!data}
                  onClick={handleDownload}
                  icon={<Download className="h-3.5 w-3.5" aria-hidden />}
                >
                  下载 .pine
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  disabled={!data}
                  onClick={() =>
                    tab === "webhook"
                      ? copyText(webhookJsonText, "json")
                      : copyText(data?.script || "", "script")
                  }
                  icon={
                    copiedKey === "script" || copiedKey === "json" ? (
                      <Check className="h-3.5 w-3.5" aria-hidden />
                    ) : (
                      <Copy className="h-3.5 w-3.5" aria-hidden />
                    )
                  }
                >
                  {tab === "webhook"
                    ? copiedKey === "json"
                      ? "已复制 JSON"
                      : "一键复制 JSON"
                    : copiedKey === "script"
                      ? "已复制脚本"
                      : "一键复制 Pine 代码"}
                </Button>
              </div>
            </div>
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
