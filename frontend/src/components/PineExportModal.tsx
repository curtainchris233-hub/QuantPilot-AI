"use client";

import { useState } from "react";
import { Check, Code2, Copy, Download, X } from "lucide-react";
import { fetchSymbolPineScript, type ChanlunPreset, type PineScriptExportResponse } from "@/lib/api";
import { Button, Pill } from "@/components/ui";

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
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [data, setData] = useState<PineScriptExportResponse | null>(null);

  const handleExport = async () => {
    setOpen(true);
    setLoading(true);
    setErrMsg(null);
    setCopied(false);
    try {
      const res = await fetchSymbolPineScript(symbol, {
        interval,
        allow_short: allowShort,
        preset,
      });
      setData(res);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "生成 Pine v6 脚本失败");
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = async () => {
    if (!data?.script) return;
    try {
      await navigator.clipboard.writeText(data.script);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      setErrMsg("浏览器剪贴板权限受限，请直接点击右侧下载 .pine 文件。");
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
        导出 TradingView Pine v6 脚本
      </Button>

      {open ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/35 p-3 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label="导出 TradingView Pine v6 指标脚本"
        >
          <div className="flex max-h-[86vh] w-full max-w-2xl flex-col overflow-hidden rounded-card border border-line bg-white shadow-glass">
            <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <Code2 className="h-4 w-4 text-accent" aria-hidden />
                <span className="text-body font-semibold text-ink">
                  TradingView Pine Script v6 指标导出
                </span>
                {data ? (
                  <Pill tone="accent">
                    {data.symbol} · {data.interval} · 中枢 {data.zhongshu_count} 个
                  </Pill>
                ) : null}
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-control p-1 text-muted transition-colors hover:bg-panelAlt hover:text-ink"
                aria-label="关闭窗口"
              >
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-4">
              <p className="text-micro leading-relaxed text-inkSoft">
                打开 TradingView 底部 <strong>Pine 编辑器</strong>，粘贴下方 MIT 原生脚本并点击{" "}
                <strong>添加到图表</strong>，即可在主图绘制入场价、止损位、T1/T2 目标、1R 风险收益框、近端缠论中枢与右上角裁决面板。
              </p>

              {loading ? (
                <div className="rounded-control border border-line bg-panelAlt px-3 py-6 text-center text-micro text-muted">
                  正在从缠论结构计划生成 Pine Script v6 代码…
                </div>
              ) : errMsg ? (
                <div className="rounded-control border border-negative/30 bg-negativeSoft/60 px-3 py-2 text-micro text-negative">
                  {errMsg}
                </div>
              ) : data ? (
                <>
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
              ) : null}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt/60 px-4 py-2.5">
              <span className="text-nano text-muted">
                {data?.filename || `QuantPilot_${symbol}.pine`} · MIT Clean-Room Template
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
                  onClick={handleCopy}
                  icon={
                    copied ? (
                      <Check className="h-3.5 w-3.5" aria-hidden />
                    ) : (
                      <Copy className="h-3.5 w-3.5" aria-hidden />
                    )
                  }
                >
                  {copied ? "已复制到剪贴板" : "一键复制 Pine 代码"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
