import { useEffect, useMemo, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import type { EquitySeriesPoint } from "@/components/EquityCurveChart";
import {
  ApiV2Error,
  draftStrategyFromNl,
  runStrategyBacktest,
  validateStrategySpec,
  type V2BacktestResponse,
  type V2NlDraftResponse,
  type V2ValidateSpecResponse,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import { type StrategyStudioMode, fmtSignedPct } from "./strategyComparison";
import {
  type EditorMode,
  NL_STRATEGY_PRESETS,
  type WorkshopDraft,
  DEFAULT_WORKSHOP,
  buildStrategySpecYaml,
} from "./workshopDraft";
import {
  formatBacktestErrorZh,
  computeAnnualizedCagrPct,
  type ValidationViewState,
  parseValidationError,
  type BacktestBundle,
} from "./strategyVerification";

export function useStrategyWorkshop(mode: StrategyStudioMode) {
  const { showToast } = useWorkbench();

  // Workshop state
  const [editorMode, setEditorMode] = useState<EditorMode>("visual");
  const [draft, setDraft] = useState<WorkshopDraft>(DEFAULT_WORKSHOP);
  const [yamlText, setYamlText] = useState<string>(() => buildStrategySpecYaml(DEFAULT_WORKSHOP));
  const [yamlDirty, setYamlDirty] = useState<boolean>(false);
  const [validationState, setValidationState] = useState<ValidationViewState | null>(null);
  const [btBundle, setBtBundle] = useState<BacktestBundle | null>(null);

  // NL-to-L1-DSL Drafter & 2D Plateau Heatmap state
  const [nlPrompt, setNlPrompt] = useState<string>(NL_STRATEGY_PRESETS[0].prompt);
  const [nlDraftMeta, setNlDraftMeta] = useState<V2NlDraftResponse | null>(null);
  const [activeCompiledSpec, setActiveCompiledSpec] = useState<Record<string, unknown> | null>(null);

  // Sync YAML automatically from Visual Builder unless manually edited in YAML mode
  useEffect(() => {
    if (!yamlDirty) {
      setYamlText(buildStrategySpecYaml(draft));
    }
  }, [draft, yamlDirty]);

  const validateMutation = useMutation({
    mutationFn: (rawYaml: string) => validateStrategySpec(rawYaml),
    onSuccess: (res) => {
      const payload: V2ValidateSpecResponse = res.data;
      setValidationState({
        ok: payload.valid,
        snapshotHash: payload.snapshot_hash,
        lifecycleStage: payload.effective_lifecycle_stage,
        formalEligible: payload.formal_eligible,
        violations: payload.violations ?? [],
        warnings: payload.warnings ?? [],
      });
      showToast(
        payload.valid
          ? `规则校验通过 · 快照 #${(payload.snapshot_hash || "").slice(0, 10)}`
          : "规则校验未通过，请检查审计明细",
        payload.valid ? "positive" : "warn",
      );
    },
    onError: (err) => {
      setValidationState(parseValidationError(err));
      showToast("静态编译器拦截到规则错误", "warn");
    },
  });

  const backtestMutation = useMutation({
    mutationFn: async (params: { draft: WorkshopDraft; useCustomYaml: boolean; rawYaml: string }) => {
      const targetInterval = params.draft.tfMode === "4h" ? "4h" : "1d";
      const sym = params.draft.symbol.trim().toUpperCase() || "NVDA";

      // If editing custom YAML, validate first to surface compiler errors honestly
      if (params.useCustomYaml) {
        const valRes = await validateStrategySpec(params.rawYaml);
        setValidationState({
          ok: valRes.data.valid,
          snapshotHash: valRes.data.snapshot_hash,
          lifecycleStage: valRes.data.effective_lifecycle_stage,
          formalEligible: valRes.data.formal_eligible,
          violations: valRes.data.violations ?? [],
          warnings: valRes.data.warnings ?? [],
        });
      }

      const primaryRes = await runStrategyBacktest({
        symbol: sym,
        strategy_id: params.useCustomYaml && activeCompiledSpec ? undefined : params.draft.strategyId,
        spec: params.useCustomYaml && activeCompiledSpec ? activeCompiledSpec : undefined,
        interval: targetInterval,
        stop_loss_atr_mult: params.draft.stopLossAtrMult,
        take_profit_r_mult: params.draft.takeProfitRMult,
        max_holding_bars: params.draft.maxHoldingBars,
      });

      let secondary4h: V2BacktestResponse | null = null;
      let secondary4hNote: string | null = null;
      if (params.draft.tfMode === "1d+4h") {
        try {
          const res4h = await runStrategyBacktest({
            symbol: sym,
            strategy_id: params.draft.strategyId,
            interval: "4h",
            stop_loss_atr_mult: params.draft.stopLossAtrMult,
            take_profit_r_mult: params.draft.takeProfitRMult,
            max_holding_bars: params.draft.maxHoldingBars,
          });
          secondary4h = res4h.data;
        } catch {
          secondary4hNote = `本机暂未同步 ${sym} 4h 分区，当前展示 1d 因果资金曲线与基准对照`;
        }
      }

      return {
        primary: primaryRes.data,
        secondary4h,
        secondary4hNote,
        ranAtUtc: new Date().toISOString().slice(11, 19) + " UTC",
      };
    },
    onSuccess: (bundle) => {
      setBtBundle(bundle);
      showToast(
        `因果回测完成 · ${bundle.primary.symbol} (${bundle.primary.interval}) · 净收益 ${fmtSignedPct(bundle.primary.metrics.net_return_pct)}`,
        "positive",
      );
    },
    onError: (err, variables) => {
      if (err instanceof ApiV2Error && err.status === 422 && editorMode === "yaml") {
        setValidationState(parseValidationError(err));
      }
      const sym = variables?.draft?.symbol?.trim().toUpperCase() || draft.symbol || "NVDA";
      const iv = variables?.draft?.tfMode === "4h" ? "4h" : "1d";
      showToast(formatBacktestErrorZh(err, sym, iv), "warn");
    },
  });

  // Trigger an automatic initial backtest once the user enters Workshop Mode if none has run yet
  useEffect(() => {
    if (mode === "workshop" && !btBundle && !backtestMutation.isPending && !backtestMutation.isError) {
      backtestMutation.mutate({ draft, useCustomYaml: false, rawYaml: yamlText });
    }
  }, [mode]);

  const nlDraftMutation = useMutation({
    mutationFn: (promptText: string) =>
      draftStrategyFromNl({
        prompt: promptText.trim(),
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        timeframe: draft.tfMode === "4h" ? "4h" : "1d",
      }),
    onSuccess: (res) => {
      const d = res.data;
      setNlDraftMeta(d);
      setActiveCompiledSpec(d.spec_dict ?? null);
      setYamlDirty(true);
      setYamlText(d.spec_yaml);
      setEditorMode("yaml");
      setValidationState({
        ok: d.valid,
        snapshotHash: d.snapshot_hash,
        lifecycleStage: d.lifecycle_stage,
        formalEligible: d.formal_eligible,
        violations: d.violations ?? [],
        warnings: d.warnings ?? [],
      });
      const parsed = d.parsed_parameters ?? {};
      setDraft((prev) => ({
        ...prev,
        stopLossAtrMult:
          typeof parsed.stop_loss_atr_mult === "number" ? parsed.stop_loss_atr_mult : prev.stopLossAtrMult,
        takeProfitRMult:
          typeof parsed.take_profit_r_mult === "number" ? parsed.take_profit_r_mult : prev.takeProfitRMult,
        maxHoldingBars:
          typeof parsed.max_holding_bars === "number" ? parsed.max_holding_bars : prev.maxHoldingBars,
      }));
      showToast(
        `已编译 L1 dsl_ast 草稿 (${d.detected_template}) · 永久锁定 RESEARCH_DRAFT`,
        "positive",
      );
    },
    onError: (err) => {
      setNlDraftMeta(null);
      setActiveCompiledSpec(null);
      const parsed = parseValidationError(err);
      setValidationState(parsed);
      if (err instanceof ApiV2Error && err.detail && typeof err.detail === "object") {
        const d = err.detail as Record<string, unknown>;
        if (typeof d.spec_yaml === "string" && d.spec_yaml.trim()) {
          setYamlDirty(true);
          setYamlText(d.spec_yaml);
          setEditorMode("yaml");
        }
      }
      showToast("NL 草稿未通过静态量纲或零前视审计，请查看拦截明细", "warn");
    },
  });

  const chartSeries = useMemo(() => {
    const primary: EquitySeriesPoint[] = [];
    const benchmark1d: EquitySeriesPoint[] = [];
    const series4h: EquitySeriesPoint[] = [];

    for (const pt of btBundle?.primary.equity_curve ?? []) {
      primary.push({ date: pt.date, value: pt.equity });
      benchmark1d.push({ date: pt.date, value: pt.benchmark });
    }
    for (const pt of btBundle?.secondary4h?.equity_curve ?? []) {
      series4h.push({ date: pt.date, value: pt.equity });
    }
    return { primary, benchmark1d, series4h };
  }, [btBundle]);

  const cagrPct = useMemo(() => {
    if (!btBundle) return null;
    return computeAnnualizedCagrPct(btBundle.primary.metrics.net_return_pct, btBundle.primary.date_range);
  }, [btBundle]);

  return {
    editorMode,
    setEditorMode,
    draft,
    setDraft,
    yamlText,
    setYamlText,
    yamlDirty,
    setYamlDirty,
    validationState,
    setValidationState,
    btBundle,
    nlPrompt,
    setNlPrompt,
    nlDraftMeta,
    setNlDraftMeta,
    setActiveCompiledSpec,
    validateMutation,
    backtestMutation,
    nlDraftMutation,
    chartSeries,
    cagrPct,
  };
}
