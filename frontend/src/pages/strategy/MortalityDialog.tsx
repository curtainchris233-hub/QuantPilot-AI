import { AlertTriangle, ShieldAlert, Skull, X } from "lucide-react";
import { STRATEGY_TEMPLATE_META } from "./workshopDraft";
import type { StrategyStudio } from "./useStrategyStudio";

export const MORTALITY_REASON_CODE_OPTIONS: ReadonlyArray<{
  readonly code: string;
  readonly labelZh: string;
}> = [
  { code: "M1_MAX_DRAWDOWN_KILL", labelZh: "M1 回撤红线熔断" },
  { code: "M2_CUSUM_DRIFT", labelZh: "M2 样本外收益漂移" },
  { code: "S8_COST_EROSION", labelZh: "S8 2× 成本吞噬失效" },
  { code: "MANUAL_GOVERNANCE_RETIRE", labelZh: "治理复核主动退役" },
];

export function MortalityDialog({
  setMortalityOpen,
  retireFormOpen,
  setRetireFormOpen,
  retireTargetId,
  setRetireTargetId,
  retireReasonCodes,
  setRetireReasonCodes,
  retireSummary,
  setRetireSummary,
  retireConfirmed,
  setRetireConfirmed,
  lastCascadeProof,
  mortalityQuery,
  allStrategies,
  retireMutation,
  obituaries,
}: StrategyStudio["mortality"]) {
  return (
    <div
      className="modal-overlay is-open"
      role="dialog"
      aria-modal="true"
      aria-label="策略淘汰墓志铭"
      onClick={(e) => {
        if (e.target === e.currentTarget) setMortalityOpen(false);
      }}
    >
      <div className="modal-dialog hero2-modal-wide">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <h2 className="sheet-title">策略淘汰墓志铭</h2>
            <p className="sheet-subtitle tabular">
              诚实归档吊销与淘汰记录 · 累计保留试验次数 N_trials ={" "}
              {mortalityQuery.data?.data?.total_n_trials_preserved ?? 0}（严禁清理多重检验历史）
            </p>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="关闭墓志铭弹窗"
            onClick={() => setMortalityOpen(false)}
          >
            <X size={16} strokeWidth={1.6} />
          </button>
        </div>

        {/* Live Mortality Cascade Retirement Interlock */}
        <div className="mortality-retire-panel" aria-label="策略退役联锁操作区">
          <div className="mortality-retire-head">
            <div>
              <div style={{ fontSize: 13, fontWeight: 600 }}>
                策略退役联锁 (RETIRED_OBITUARY)
              </div>
              <div className="txt-muted" style={{ fontSize: 11.5, marginTop: 2 }}>
                原子归档不可逆：永久阻断新 FORMAL 信号 · 活跃持仓 RISK_STOP 100% 保留 · N_trials 严禁扣减
              </div>
            </div>
            <button
              type="button"
              className="btn btn-subtle"
              onClick={() => {
                setRetireFormOpen((v) => !v);
                setRetireConfirmed(false);
              }}
            >
              <Skull size={13} strokeWidth={1.8} />
              {retireFormOpen ? "收起联锁表单" : "触发退役联锁 (RETIRED_OBITUARY)"}
            </button>
          </div>

          {retireFormOpen ? (
            <div className="mortality-retire-form">
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="retire-strategy-select">待退役策略快照</label>
                  <select
                    id="retire-strategy-select"
                    value={retireTargetId}
                    onChange={(e) => setRetireTargetId(e.target.value)}
                  >
                    {(allStrategies.length > 0
                      ? allStrategies
                      : Object.entries(STRATEGY_TEMPLATE_META).map(([id, m]) => ({
                          strategy_id: id,
                          title: m.title,
                          snapshot_hash: `snap_${id.toLowerCase()}`,
                          oos: { n_trials: 1 },
                        }))
                    ).map((st) => (
                      <option key={st.strategy_id} value={st.strategy_id}>
                        {st.title} (N_trials={st.oos.n_trials})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>退役病因标签（至少选 1 项）</label>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", paddingTop: 2 }}>
                    {MORTALITY_REASON_CODE_OPTIONS.map((opt) => {
                      const active = retireReasonCodes.includes(opt.code);
                      return (
                        <button
                          key={opt.code}
                          type="button"
                          className={`chip ${active ? "active" : ""}`}
                          aria-pressed={active}
                          onClick={() =>
                            setRetireReasonCodes((prev) =>
                              prev.includes(opt.code)
                                ? prev.length > 1
                                  ? prev.filter((c) => c !== opt.code)
                                  : prev
                                : [...prev, opt.code],
                            )
                          }
                        >
                          {opt.labelZh}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              <div className="field" style={{ marginTop: 10 }}>
                <label htmlFor="retire-summary-input">墓志铭归因摘要（永久写入只读台账）</label>
                <textarea
                  id="retire-summary-input"
                  rows={2}
                  value={retireSummary}
                  onChange={(e) => setRetireSummary(e.target.value)}
                />
              </div>

              <label className="mortality-confirm-guard">
                <input
                  type="checkbox"
                  checked={retireConfirmed}
                  onChange={(e) => setRetireConfirmed(e.target.checked)}
                />
                <span>
                  我确认永久退役该策略快照为 <strong className="mono">RETIRED_OBITUARY</strong>：
                  立即阻断新 FORMAL 信号、保留活跃持仓 RISK_STOP 保护，并完整保留累计 N_trials。
                </span>
              </label>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 10 }}>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => {
                    setRetireFormOpen(false);
                    setRetireConfirmed(false);
                  }}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="btn btn-danger-soft"
                  disabled={!retireConfirmed || retireMutation.isPending}
                  onClick={() => retireMutation.mutate()}
                >
                  <ShieldAlert size={13} strokeWidth={1.8} />
                  {retireMutation.isPending
                    ? "执行联锁中…"
                    : "确认执行退役联锁 (RETIRED_OBITUARY)"}
                </button>
              </div>
            </div>
          ) : null}

          {lastCascadeProof ? (
            <div className="audit-banner audit-banner-ok" role="status" style={{ marginTop: 10 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <span style={{ fontWeight: 600 }}>
                  实时退役联锁凭证 ·{" "}
                  <span className="mono">{lastCascadeProof.obituary_id}</span>
                </span>
                <span className="mono" style={{ fontSize: 11 }}>
                  {lastCascadeProof.lifecycle_stage}
                </span>
              </div>
              <div className="mortality-proof-pills">
                <span className="status-pill-nowrap status-pill-ok">
                  {lastCascadeProof.formal_signals_blocked ? "✓ 阻断新 FORMAL" : "未阻断 FORMAL"}
                </span>
                <span className="status-pill-nowrap status-pill-ok tabular">
                  {lastCascadeProof.risk_stop_remains_active
                    ? `✓ 活跃持仓 RISK_STOP 100% 保留 (${lastCascadeProof.preserved_risk_stops_count})`
                    : "RISK_STOP 异常"}
                </span>
                <span className="status-pill-nowrap status-pill-ok tabular">
                  {lastCascadeProof.n_trials_preserved
                    ? `✓ N_trials 严禁扣减 (${lastCascadeProof.n_trials_before} → ${lastCascadeProof.n_trials_after})`
                    : "N_trials 校验异常"}
                </span>
                <span className="delta-pill delta-neutral tabular">
                  过期未确认机会 {lastCascadeProof.expired_opportunities_count} 条
                </span>
              </div>
            </div>
          ) : null}
        </div>

        {mortalityQuery.isLoading ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            正在读取策略淘汰台账…
          </div>
        ) : obituaries.length === 0 ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            暂无已归档的淘汰墓志铭记录。
          </div>
        ) : (
          obituaries.map((ob) => (
            <div key={ob.obituary_id} className="task-item">
              <div className="task-top">
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <strong style={{ fontSize: 13.5 }}>{ob.version_tag}</strong>
                  <span className="delta-pill delta-down">
                    {ob.status === "REVOKED_NON_REPRODUCIBLE"
                      ? "不可复现已吊销"
                      : ob.status === "RETIRED_OBITUARY"
                        ? "已退役归档"
                        : "12 阶段淘汰"}
                  </span>
                </div>
                <span className="txt-muted tabular" style={{ fontSize: 11.5 }}>
                  N_trials={ob.n_trials_preserved} · {ob.recorded_at_utc.slice(0, 10)}
                </span>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                {ob.death_cause_codes.map((code) => (
                  <span key={code} className="hash-pill">
                    <AlertTriangle size={11} strokeWidth={1.7} />
                    {code}
                  </span>
                ))}
                {ob.formal_signals_blocked ? (
                  <span className="delta-pill delta-neutral">阻断新 FORMAL</span>
                ) : null}
                {ob.risk_stop_remains_active ? (
                  <span className="delta-pill delta-neutral">RISK_STOP 保留</span>
                ) : null}
              </div>
              <p className="insp-note" style={{ marginTop: 6 }}>
                {ob.attribution_summary_zh}
              </p>
              <div className="frozen-note" style={{ marginTop: 6, fontSize: 11.5 }}>
                <strong>研发教训：</strong>
                {ob.actionable_lesson_for_kb}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
