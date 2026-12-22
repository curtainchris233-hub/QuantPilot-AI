import { CheckCircle2, Play, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import { formatLifecycleStageZh } from "./strategyComparison";
import {
  type EditorMode,
  type WorkshopTfMode,
  NL_STRATEGY_PRESETS,
  QUICK_SYMBOLS,
  STRATEGY_TEMPLATE_META,
  buildStrategySpecYaml,
  INVALID_AUDIT_SAMPLE_YAML,
} from "./workshopDraft";
import { BacktestAssumptions } from "./BacktestAssumptions";
import type { StrategyStudio } from "./useStrategyStudio";

export function StrategyEditor({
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
}: StrategyStudio["editor"]) {
  return (
    <div className="surface-card">
      <div className="section-head">
        <h2 className="section-title">规则编排与静态审计</h2>
        <SegmentedControl<EditorMode>
          ariaLabel="策略编辑模式"
          value={editorMode}
          onChange={setEditorMode}
          options={[
            { value: "visual", label: "可视化" },
            { value: "yaml", label: "YAML" },
          ]}
        />
      </div>

      {/* NL -> L1 dsl_ast Strategy Drafter (permanently locked to RESEARCH_DRAFT) */}
      <div className="nl-drafter-block" aria-label="自然语言策略草稿生成器">
        <div className="nl-drafter-head">
          <span className="nl-drafter-title">
            <Sparkles size={13} strokeWidth={1.8} aria-hidden="true" />
            NL → L1 <span className="mono">dsl_ast</span> 草稿生成器
          </span>
          <span className="diff-tag diff-tag-muted">锁定 RESEARCH_DRAFT</span>
        </div>
        <div className="nl-drafter-row">
          <input
            id="nl-draft-input"
            type="text"
            className="nl-drafter-input"
            aria-label="自然语言策略描述"
            placeholder="例：美股 4h 趋势突破：收盘站上 EMA20、ADX>20、放量1.5倍，2倍ATR止损，3R止盈"
            value={nlPrompt}
            onChange={(e) => setNlPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && nlPrompt.trim().length >= 2 && !nlDraftMutation.isPending) {
                e.preventDefault();
                nlDraftMutation.mutate(nlPrompt);
              }
            }}
          />
          <button
            type="button"
            className="btn btn-subtle nl-drafter-submit"
            disabled={nlDraftMutation.isPending || nlPrompt.trim().length < 2}
            onClick={() => nlDraftMutation.mutate(nlPrompt)}
          >
            {nlDraftMutation.isPending ? "编译中…" : "生成草稿 (RESEARCH_DRAFT)"}
          </button>
        </div>
        <div className="nl-preset-chips" role="group" aria-label="快捷中文策略示例">
          {NL_STRATEGY_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={`chip ${nlPrompt === preset.prompt ? "active" : ""}`}
              onClick={() => {
                setNlPrompt(preset.prompt);
                nlDraftMutation.mutate(preset.prompt);
              }}
            >
              {preset.label}
            </button>
          ))}
          {nlDraftMeta ? (
            <span className="txt-muted mono" style={{ fontSize: 10.5, marginLeft: "auto" }}>
              {nlDraftMeta.detected_template} · formal=false
            </span>
          ) : null}
        </div>
      </div>

      {editorMode === "visual" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="field">
            <label htmlFor="ws-strategy">策略模板</label>
            <select
              id="ws-strategy"
              value={draft.strategyId}
              onChange={(e) => {
                setYamlDirty(false);
                setDraft((prev) => ({ ...prev, strategyId: e.target.value }));
              }}
            >
              {Object.entries(STRATEGY_TEMPLATE_META).map(([id, m]) => (
                <option key={id} value={id}>
                  {m.title}
                </option>
              ))}
            </select>
          </div>

          <div className="field-grid">
            <div className="field">
              <label htmlFor="ws-symbol">本地测试标的</label>
              <input
                id="ws-symbol"
                type="text"
                list="ws-symbol-options"
                value={draft.symbol}
                onChange={(e) =>
                  setDraft((prev) => ({ ...prev, symbol: e.target.value.toUpperCase() }))
                }
              />
              <datalist id="ws-symbol-options">
                {QUICK_SYMBOLS.map((sym) => (
                  <option key={sym} value={sym} />
                ))}
              </datalist>
            </div>
            <div className="field">
              <label htmlFor="ws-tf">因果周期模式</label>
              <select
                id="ws-tf"
                value={draft.tfMode}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({
                    ...prev,
                    tfMode: e.target.value as WorkshopTfMode,
                  }));
                }}
              >
                <option value="1d+4h">1d + 4h 因果对照</option>
                <option value="1d">仅 1d 日线</option>
                <option value="4h">仅 4h 周期</option>
              </select>
            </div>
          </div>

          <div className="field-grid">
            <div className="field">
              <label htmlFor="ws-ema-fast">快线 EMA 周期</label>
              <input
                id="ws-ema-fast"
                type="number"
                min={5}
                max={50}
                value={draft.emaFast}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({ ...prev, emaFast: Number(e.target.value) || 12 }));
                }}
              />
            </div>
            <div className="field">
              <label htmlFor="ws-ema-slow">慢线 EMA 周期</label>
              <input
                id="ws-ema-slow"
                type="number"
                min={15}
                max={120}
                value={draft.emaSlow}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({ ...prev, emaSlow: Number(e.target.value) || 34 }));
                }}
              />
            </div>
            <div className="field">
              <label htmlFor="ws-atr-stop">Wilder ATR 止损倍数</label>
              <input
                id="ws-atr-stop"
                type="number"
                step={0.1}
                min={0.5}
                max={6.0}
                value={draft.stopLossAtrMult}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({
                    ...prev,
                    stopLossAtrMult: Number(e.target.value) || 2.0,
                  }));
                }}
              />
            </div>
            <div className="field">
              <label htmlFor="ws-tp-r">止盈 R 倍数</label>
              <input
                id="ws-tp-r"
                type="number"
                step={0.5}
                min={1.0}
                max={10.0}
                value={draft.takeProfitRMult}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({
                    ...prev,
                    takeProfitRMult: Number(e.target.value) || 3.0,
                  }));
                }}
              />
            </div>
          </div>

          <div className="field-grid">
            <div className="field">
              <label htmlFor="ws-vr">最小量比阈值</label>
              <input
                id="ws-vr"
                type="number"
                step={0.05}
                min={0.8}
                max={3.0}
                value={draft.volRatioMin}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({
                    ...prev,
                    volRatioMin: Number(e.target.value) || 1.15,
                  }));
                }}
              />
            </div>
            <div className="field">
              <label htmlFor="ws-hold">最大持有 K 线数</label>
              <input
                id="ws-hold"
                type="number"
                min={2}
                max={90}
                value={draft.maxHoldingBars}
                onChange={(e) => {
                  setYamlDirty(false);
                  setDraft((prev) => ({
                    ...prev,
                    maxHoldingBars: Number(e.target.value) || 15,
                  }));
                }}
              />
            </div>
          </div>

          <div className="txt-muted" style={{ fontSize: 11.5 }}>
            统一真实成本撮合口径 · 仅已收盘 K 线次日开盘成交 · 禁止自定义固定佣金与滑点
          </div>
        </div>
      ) : (
        <div>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              marginBottom: 8,
            }}
          >
            <span className="txt-muted" style={{ fontSize: 11.5 }}>
              StrategySpec v2 同构 YAML
            </span>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="ghost-btn"
                onClick={() => {
                  setYamlDirty(false);
                  setActiveCompiledSpec(null);
                  setNlDraftMeta(null);
                  setYamlText(buildStrategySpecYaml(draft));
                  setValidationState(null);
                }}
              >
                重置合规模板
              </button>
              <button
                type="button"
                className="ghost-btn"
                onClick={() => {
                  setYamlDirty(true);
                  setActiveCompiledSpec(null);
                  setYamlText(INVALID_AUDIT_SAMPLE_YAML);
                  setValidationState(null);
                }}
              >
                测试量纲/前视拦截
              </button>
            </div>
          </div>
          <textarea
            className="spec-yaml-textarea"
            aria-label="StrategySpec v2 YAML 编辑器"
            value={yamlText}
            onChange={(e) => {
              setYamlDirty(true);
              setActiveCompiledSpec(null);
              setYamlText(e.target.value);
            }}
          />
        </div>
      )}

      <div
        style={{
          marginTop: 14,
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <button
          type="button"
          className="btn btn-subtle"
          disabled={validateMutation.isPending}
          onClick={() => validateMutation.mutate(yamlText)}
        >
          <ShieldCheck size={14} strokeWidth={1.7} />
          {validateMutation.isPending ? "校验中…" : "校验规则"}
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={backtestMutation.isPending}
          onClick={() =>
            backtestMutation.mutate({
              draft,
              useCustomYaml: editorMode === "yaml" && yamlDirty,
              rawYaml: yamlText,
            })
          }
        >
          <Play size={13} strokeWidth={1.9} />
          {backtestMutation.isPending ? "回测计算中…" : "运行因果回测"}
        </button>
      </div>

      {validationState ? (
        <div
          className={`audit-banner ${
            validationState.ok ? "audit-banner-ok" : "audit-banner-err"
          }`}
          role="status"
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
            {validationState.ok ? (
              <CheckCircle2 size={14} strokeWidth={1.8} />
            ) : (
              <ShieldAlert size={14} strokeWidth={1.8} />
            )}
            <span>
              {validationState.ok
                ? `静态编译与量纲审计通过 · ${formatLifecycleStageZh(validationState.lifecycleStage)}`
                : `静态审计拦截 ${validationState.violations.length} 项违规`}
            </span>
          </div>
          {validationState.ok && validationState.snapshotHash ? (
            <div className="mono" style={{ fontSize: 11, marginTop: 4 }}>
              快照指纹：{validationState.snapshotHash}
            </div>
          ) : null}
          {validationState.violations.length > 0 ? (
            <ul className="audit-issue-list">
              {validationState.violations.map((v, i) => (
                <li key={`${v.code}-${i}`}>
                  <strong>[{v.code}]</strong> {v.field ? `(${v.field}) ` : ""}
                  {v.message}
                </li>
              ))}
            </ul>
          ) : null}
          {validationState.warnings.length > 0 ? (
            <ul className="audit-issue-list">
              {validationState.warnings.map((w, i) => (
                <li key={`${w.code}-${i}`}>
                  提示 [{w.code}]：{w.message}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      <BacktestAssumptions draft={draft} btBundle={btBundle} />
    </div>
  );
}
