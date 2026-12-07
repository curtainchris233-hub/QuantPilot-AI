"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Code2, CopyPlus, Layers } from "lucide-react";
import {
  ApiError,
  compileEngineSource,
  createEngineSource,
  fetchEngineLibrary,
  type EngineCompileResponse,
  type EngineLibraryItem,
} from "@/lib/api";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import { InfoTip, useToast } from "@/components/motion";
import { Badge, Button, Card, CardHeader, ErrorBlock, Notice } from "@/components/ui";
import { useViewer } from "@/lib/viewer";

export type PythonSandboxSeed = {
  kind?: "strategy_v2" | "indicator_v2";
  nameZh?: string;
  sourceCode?: string;
};

const SANDBOX_HELP_TEXT =
  "脚本在隔离沙箱子进程内编译与运行：无账户凭据、无外网请求、无文件系统写入权限，并自动拦截 os/sys/eval 等危险调用。";

export function PythonSandboxPanel({
  initialSeed,
  onSendToPortfolio,
  onSaved,
}: {
  initialSeed?: PythonSandboxSeed | null;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
  onSaved?: () => void;
}) {
  const { toast } = useToast();
  const { canMutate } = useViewer();

  const [codeTemplates, setCodeTemplates] = useState<EngineLibraryItem[]>([]);
  const [editorKind, setEditorKind] = useState<"strategy_v2" | "indicator_v2">(
    initialSeed?.kind || "strategy_v2",
  );
  const [editorName, setEditorName] = useState(initialSeed?.nameZh || "自定义趋势突破策略");
  const [editorCode, setEditorCode] = useState(initialSeed?.sourceCode || "");
  const [compiling, setCompiling] = useState(false);
  const [compileRes, setCompileRes] = useState<EngineCompileResponse | null>(null);
  const [compileErr, setCompileErr] = useState<string | null>(null);
  const [savingSource, setSavingSource] = useState(false);

  useEffect(() => {
    fetchEngineLibrary("all")
      .then((res) => {
        const list = [
          ...(res.strategies || []).filter((item) => item.kind !== "dsl_cross_section"),
          ...(res.indicators || []),
        ];
        setCodeTemplates(list);
        if (!initialSeed?.sourceCode && list.length > 0) {
          const starter = list[0];
          setEditorKind(starter.kind === "indicator_v2" ? "indicator_v2" : "strategy_v2");
          setEditorName(`${starter.name_zh}（自定义）`);
          setEditorCode(starter.source_code);
        }
      })
      .catch(() => {});
  }, [initialSeed?.sourceCode]);

  useEffect(() => {
    if (!initialSeed) return;
    if (initialSeed.kind) setEditorKind(initialSeed.kind);
    if (initialSeed.nameZh) setEditorName(initialSeed.nameZh);
    if (initialSeed.sourceCode !== undefined) setEditorCode(initialSeed.sourceCode);
    setCompileRes(null);
    setCompileErr(null);
  }, [initialSeed]);

  const handleLoadStarter = (templateId: string) => {
    const found = codeTemplates.find((t) => t.id === templateId);
    if (!found) return;
    setEditorKind(found.kind === "indicator_v2" ? "indicator_v2" : "strategy_v2");
    setEditorName(`${found.name_zh}（自定义）`);
    setEditorCode(found.source_code);
    setCompileRes(null);
    setCompileErr(null);
  };

  const handleCompileSandbox = async () => {
    setCompiling(true);
    setCompileErr(null);
    try {
      const res = await compileEngineSource({
        kind: editorKind,
        source_code: editorCode,
      });
      setCompileRes(res);
      toast({ tone: "success", title: res.message_zh });
    } catch (e) {
      setCompileRes(null);
      setCompileErr((e as ApiError).message || "安全编译校验未通过");
    } finally {
      setCompiling(false);
    }
  };

  const handleSaveSource = async () => {
    if (!canMutate) {
      toast({ tone: "info", title: "保存脚本源码需管理员登录或使用本地研究模式" });
      return;
    }
    setSavingSource(true);
    try {
      await createEngineSource({
        kind: editorKind,
        name_zh: editorName.trim() || "自定义策略脚本",
        source_code: editorCode,
      });
      toast({ tone: "success", title: "已保存至「我的策略」规则库" });
      onSaved?.();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "保存失败" });
    } finally {
      setSavingSource(false);
    }
  };

  const handleSendToBacktest = () => {
    if (!onSendToPortfolio || editorKind !== "strategy_v2" || !editorCode.trim()) return;
    onSendToPortfolio({
      sourceMode: "inline",
      kind: "strategy_v2",
      nameZh: editorName.trim() || "自定义策略脚本",
      sourceCode: editorCode,
      autoAction: "backtest",
    });
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5">
            <Code2 className="h-4 w-4 text-accent" aria-hidden />
            <span>Python 脚本沙箱</span>
            <InfoTip text={SANDBOX_HELP_TEXT} />
          </span>
        }
        description="编写或基于内置模板改写策略与图表信号脚本，通过隔离编译校验后可保存或直接带入回测验证。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              loading={compiling}
              onClick={() => void handleCompileSandbox()}
              icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
            >
              沙箱编译校验
            </Button>
            <Button
              size="sm"
              variant="secondary"
              loading={savingSource}
              onClick={() => void handleSaveSource()}
              icon={<CopyPlus className="h-3.5 w-3.5" aria-hidden />}
            >
              保存至我的策略
            </Button>
            {onSendToPortfolio && editorKind === "strategy_v2" ? (
              <Button
                size="sm"
                variant="primary"
                disabled={!editorCode.trim()}
                onClick={handleSendToBacktest}
                icon={<Layers className="h-3.5 w-3.5" aria-hidden />}
              >
                带入回测验证
              </Button>
            ) : null}
          </div>
        }
      />

      <div className="space-y-3 border-t border-line px-4 py-3.5 text-micro">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3 lg:grid-cols-4">
          <label className="block min-w-0">
            <span className="mb-1 block font-medium text-muted">脚本类型</span>
            <select
              value={editorKind}
              onChange={(e) => setEditorKind(e.target.value as "strategy_v2" | "indicator_v2")}
              className="w-full min-w-[150px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            >
              <option value="strategy_v2">交易策略脚本</option>
              <option value="indicator_v2">图表信号指标</option>
            </select>
          </label>

          <label className="block min-w-0 sm:col-span-2">
            <span className="mb-1 block font-medium text-muted">策略名称</span>
            <input
              value={editorName}
              onChange={(e) => setEditorName(e.target.value)}
              placeholder="输入清晰的中文策略名称"
              className="w-full min-w-[160px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            />
          </label>

          {codeTemplates.length > 0 ? (
            <label className="block min-w-0">
              <span className="mb-1 block font-medium text-muted">载入起始模板</span>
              <select
                defaultValue=""
                onChange={(e) => {
                  if (e.target.value) handleLoadStarter(e.target.value);
                }}
                className="w-full min-w-[150px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
              >
                <option value="" disabled>
                  选择内置代码模板…
                </option>
                {codeTemplates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name_zh}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>

        <textarea
          aria-label="Python 策略脚本代码"
          value={editorCode}
          onChange={(e) => setEditorCode(e.target.value)}
          rows={15}
          spellCheck={false}
          className="w-full rounded-control border border-lineStrong bg-panelSolid p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent"
        />

        {compileErr ? <ErrorBlock title="沙箱编译未通过" message={compileErr} /> : null}
        {compileRes ? (
          <Notice tone="success" title={compileRes.message_zh}>
            <div className="flex flex-wrap gap-1.5">
              <Badge tone="neutral">代码指纹 {compileRes.code_hash?.slice(0, 12)}</Badge>
              {compileRes.params.map((p) => (
                <Badge key={p.name} tone="accent">
                  {p.label_zh}: {String(p.default)}
                </Badge>
              ))}
            </div>
          </Notice>
        ) : null}
      </div>
    </Card>
  );
}
