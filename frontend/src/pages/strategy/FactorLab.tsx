import { AlertTriangle, FileCode2, FlaskConical, Play } from "lucide-react";
import { fmtSignedPct } from "./strategyComparison";
import {
  CANONICAL_FACTOR_OPTIONS,
  FACTOR_LABEL_ZH,
  toggleFactorSelection,
  isSurvivorshipBiased,
  isVifCollinearityBlocked,
  formatFactorDecaySummary,
  fmtSignedDec,
} from "./factorAnalysis";
import type { StrategyStudio } from "./useStrategyStudio";

export function FactorLab({
  selectedFactors,
  setSelectedFactors,
  costStressMode,
  setCostStressMode,
  factorLabResult,
  factorLabError,
  factorLabMutation,
  handleLoadFactorDraftToYaml,
}: StrategyStudio["factors"]) {
  return (
    <section className="surface-card" aria-label="Polars 因果因子实验室">
      <div className="section-head" style={{ marginBottom: 14 }}>
        <div>
          <h2 className="section-title">
            <FlaskConical size={15} strokeWidth={1.8} />
            Polars 向量化因果因子实验室
          </h2>
          <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
            仅使用本机缓存 Parquet 已收盘数据 · 次日开盘 (NEXT_OPEN) 前向收益 · 行业/规模中性化严限样本内 (IS) 拟合
          </p>
        </div>
        <div className="hero2-toolbar-group">
          <button
            type="button"
            className="btn btn-subtle"
            disabled={!factorLabResult?.compiled_strategy_draft?.spec_yaml}
            onClick={handleLoadFactorDraftToYaml}
          >
            <FileCode2 size={14} strokeWidth={1.8} />
            编译为策略草稿 (RESEARCH_DRAFT)
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={factorLabMutation.isPending}
            onClick={() => factorLabMutation.mutate(selectedFactors)}
          >
            <Play size={13} strokeWidth={1.9} />
            {factorLabMutation.isPending ? "Polars 计算中…" : "运行因子评估"}
          </button>
        </div>
      </div>

      {/* Factor Selection & 1x / 2x Cost Stress Strip */}
      <div className="factor-controls-row">
        <div className="factor-chip-group" role="group" aria-label="选择因果因子">
          {CANONICAL_FACTOR_OPTIONS.map((opt) => {
            const active = selectedFactors.includes(opt.key);
            return (
              <button
                key={opt.key}
                type="button"
                className={`chip ${active ? "active" : ""}`}
                aria-pressed={active}
                onClick={() =>
                  setSelectedFactors((prev) => toggleFactorSelection(prev, opt.key))
                }
              >
                {opt.labelZh}
              </button>
            );
          })}
        </div>

        <div className="factor-stress-group" role="group" aria-label="交易成本压力倍数">
          <span className="txt-muted" style={{ fontSize: 11.5 }}>
            成本压力：
          </span>
          <button
            type="button"
            className={`chip ${costStressMode === "1x" ? "active" : ""}`}
            aria-pressed={costStressMode === "1x"}
            onClick={() => setCostStressMode("1x")}
          >
            1× 基准成本
          </button>
          <button
            type="button"
            className={`chip ${costStressMode === "2x" ? "active" : ""}`}
            aria-pressed={costStressMode === "2x"}
            onClick={() => setCostStressMode("2x")}
          >
            2× 压力成本
          </button>
        </div>
      </div>

      {/* Honest EXPLORATORY_SURVIVORSHIP_BIASED Gate Notice */}
      {factorLabResult && isSurvivorshipBiased(factorLabResult) ? (
        <div className="audit-banner audit-banner-warn" role="status" style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
            <AlertTriangle size={14} strokeWidth={1.8} />
            <span className="mono">EXPLORATORY_SURVIVORSHIP_BIASED</span>
            <span className="tabular">
              · PIT 退市覆盖率 {(factorLabResult.survivorship_coverage_ratio * 100).toFixed(1)}% (&lt; 95%)
            </span>
          </div>
          <div style={{ marginTop: 4 }}>
            当前本机 Parquet 股票池退市覆盖率未达 95% 无偏门槛，本轮截面 Rank IC、分位收益与 Long-Only 净值仅作探索性研究参考，严禁冒充无幸存者偏差的样本外结论。
          </div>
        </div>
      ) : null}

      {factorLabError ? (
        <div className="audit-banner audit-banner-err" role="alert" style={{ marginBottom: 16 }}>
          <strong>因子评估未完成：</strong>
          {factorLabError}
        </div>
      ) : null}

      {/* Summary Metrics Strip */}
      <div className="kpi-strip-4" style={{ marginBottom: 16, paddingBottom: 14 }}>
        <div>
          <div className="hero-kpi-lbl">本机评估面板</div>
          <div className="hero-kpi-val tabular" style={{ fontSize: 19 }}>
            {factorLabResult ? `${factorLabResult.symbols_evaluated.length} 标的` : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11 }}>
            {factorLabResult
              ? `${factorLabResult.panel_rows.toLocaleString("en-US")} 行 · ${factorLabResult.date_range || "—"}`
              : "Polars 向量化引擎"}
          </div>
        </div>
        <div>
          <div className="hero-kpi-lbl">前视翻转检查</div>
          <div
            className={`hero-kpi-val tabular ${
              factorLabResult && factorLabResult.lookahead_flips === 0 ? "txt-up" : ""
            }`}
            style={{ fontSize: 19 }}
          >
            {factorLabResult ? `${factorLabResult.lookahead_flips} 次` : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11 }}>
            {factorLabResult
              ? `${factorLabResult.execution_timing} · MAD ${factorLabResult.mad_sigma.toFixed(0)}σ`
              : "严格因果截断"}
          </div>
        </div>
        <div>
          <div className="hero-kpi-lbl">VIF &gt; 5.0 共线性拦截</div>
          <div
            className={`hero-kpi-val tabular ${
              (factorLabResult?.collinearity_blocked_factors.length ?? 0) > 0
                ? "txt-down"
                : "txt-up"
            }`}
            style={{ fontSize: 19 }}
          >
            {factorLabResult ? `${factorLabResult.collinearity_blocked_factors.length} 项` : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11 }}>
            IS 中性化占比{" "}
            {factorLabResult ? `${Math.round(factorLabResult.in_sample_ratio * 100)}%` : "70%"}
          </div>
        </div>
        <div>
          <div className="hero-kpi-lbl">候选编译草稿</div>
          <div className="hero-kpi-val mono" style={{ fontSize: 15, marginTop: 6 }}>
            {factorLabResult?.compiled_strategy_draft?.factor_name || "待评估"}
          </div>
          <div className="txt-muted" style={{ fontSize: 11 }}>
            {factorLabResult?.compiled_strategy_draft
              ? `${factorLabResult.compiled_strategy_draft.lifecycle_stage} · #${(
                  factorLabResult.compiled_strategy_draft.snapshot_hash || ""
                ).slice(0, 10)}`
              : "仅产出 RESEARCH_DRAFT"}
          </div>
        </div>
      </div>

      {/* Clean Apple-Style Factor Metrics Table */}
      <div className="clean-table-wrap">
        <table className="clean-table factor-lab-table">
          <thead>
            <tr>
              <th>因果因子</th>
              <th className="num">Rank IC</th>
              <th className="num">ICIR</th>
              <th className="num">HAC t-stat</th>
              <th className="num">1d / 3d / 5d / 10d 衰减</th>
              <th className="num">Q1→Q5 单调性</th>
              <th className="num">VIF 门禁</th>
              <th className="num">BH FDR q</th>
              <th className="num">
                Long-Only 1× / 2× 净收益 ({costStressMode.toUpperCase()} 高亮)
              </th>
            </tr>
          </thead>
          <tbody>
            {factorLabMutation.isPending ? (
              <tr>
                <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                  正在使用 Polars 引擎对本机缓存 Parquet 分区执行 MAD 5σ 去极值、IS 中性化与 1×/2× 撮合成本核算…
                </td>
              </tr>
            ) : !factorLabResult || factorLabResult.factors.length === 0 ? (
              <tr>
                <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                  选择因果因子后点击「运行因子评估」，即刻核算截面 Rank IC、HAC t-stat、衰减曲线与 Long-Only 成本压力净值。
                </td>
              </tr>
            ) : (
              factorLabResult.factors.map((item) => {
                const vifBlocked = isVifCollinearityBlocked(item);
                const decaySummary = formatFactorDecaySummary(item.decay_curve);
                const net1x = item.long_only_net_curve.net_1x_return_pct;
                const net2x = item.long_only_net_curve.net_2x_return_pct;
                const activeDrag =
                  costStressMode === "2x"
                    ? item.long_only_net_curve.cost_drag_2x_pct
                    : item.long_only_net_curve.cost_drag_1x_pct;
                const quantileTooltip = item.quantiles
                  .map((q) => `${q.quantile}: ${fmtSignedPct(q.mean_forward_return_pct, 2)}`)
                  .join(" · ");
                return (
                  <tr key={item.factor_name}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span style={{ fontWeight: 580 }}>
                          {FACTOR_LABEL_ZH[item.factor_name] || item.factor_name}
                        </span>
                        {item.uses_quant_core_indicators ? (
                          <span className="diff-tag diff-tag-muted">quant_core</span>
                        ) : null}
                      </div>
                      <div
                        className="txt-muted mono"
                        style={{ fontSize: 11 }}
                        title={item.description}
                      >
                        {item.factor_name}
                      </div>
                    </td>
                    <td
                      className={`num tabular ${
                        typeof item.rank_ic === "number"
                          ? item.rank_ic >= 0
                            ? "txt-up"
                            : "txt-down"
                          : "txt-muted"
                      }`}
                      style={{ fontWeight: 600 }}
                    >
                      {fmtSignedDec(item.rank_ic, 4)}
                    </td>
                    <td className="num tabular">{fmtSignedDec(item.icir, 2)}</td>
                    <td className="num tabular">{fmtSignedDec(item.hac_tstat, 2)}</td>
                    <td
                      className="num tabular txt-secondary"
                      style={{ fontSize: 11.5, whiteSpace: "nowrap" }}
                      title={item.decay_curve
                        .map(
                          (pt) =>
                            `${pt.horizon}d: IC=${fmtSignedDec(pt.rank_ic, 4)}, ICIR=${fmtSignedDec(pt.icir, 2)} (n=${pt.n_dates})`,
                        )
                        .join("\n")}
                    >
                      {decaySummary}
                    </td>
                    <td
                      className={`num tabular ${
                        typeof item.quantile_monotonicity === "number"
                          ? item.quantile_monotonicity >= 0.5
                            ? "txt-up"
                            : item.quantile_monotonicity <= -0.5
                              ? "txt-down"
                              : ""
                          : "txt-muted"
                      }`}
                      title={quantileTooltip || undefined}
                    >
                      {fmtSignedDec(item.quantile_monotonicity, 2)}
                    </td>
                    <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                      {vifBlocked ? (
                        <span className="status-pill-nowrap status-pill-err">
                          VIF {typeof item.vif === "number" ? item.vif.toFixed(2) : ">5.0"} · 拦截
                        </span>
                      ) : (
                        <span>{typeof item.vif === "number" ? item.vif.toFixed(2) : "—"}</span>
                      )}
                    </td>
                    <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                      <span>
                        {typeof item.fdr_q_value === "number"
                          ? item.fdr_q_value.toFixed(4)
                          : "—"}
                      </span>
                      {item.fdr_significant ? (
                        <span className="diff-leader-badge">FDR 显著</span>
                      ) : null}
                    </td>
                    <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                      <div>
                        <span
                          className={
                            costStressMode === "1x"
                              ? typeof net1x === "number" && net1x >= 0
                                ? "txt-up"
                                : "txt-down"
                              : "txt-muted"
                          }
                          style={{ fontWeight: costStressMode === "1x" ? 640 : 450 }}
                        >
                          1× {fmtSignedPct(net1x, 2)}
                        </span>
                        <span className="txt-muted"> / </span>
                        <span
                          className={
                            costStressMode === "2x"
                              ? typeof net2x === "number" && net2x >= 0
                                ? "txt-up"
                                : "txt-down"
                              : "txt-muted"
                          }
                          style={{ fontWeight: costStressMode === "2x" ? 640 : 450 }}
                        >
                          2× {fmtSignedPct(net2x, 2)}
                        </span>
                      </div>
                      <div className="txt-muted tabular" style={{ fontSize: 10.5 }}>
                        {typeof activeDrag === "number"
                          ? `${costStressMode} 拖累 -${Math.abs(activeDrag).toFixed(2)}%`
                          : "统一撮合成本"}
                        {" · "}
                        {item.long_only_net_curve.passes_2x_cost_gate
                          ? "过 2× 门禁"
                          : "未过 2× 门禁"}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {factorLabResult?.compiled_strategy_draft ? (
        <div className="factor-draft-footer">
          <div>
            <div style={{ fontSize: 12.5, fontWeight: 580 }}>
              最优候选因果草稿：
              <span className="mono">{factorLabResult.compiled_strategy_draft.factor_name}</span>{" "}
              <span className="delta-pill delta-neutral">
                {factorLabResult.compiled_strategy_draft.lifecycle_stage}
              </span>
            </div>
            <div className="txt-muted tabular" style={{ fontSize: 11.5, marginTop: 2 }}>
              强制锁定为研究草稿（formal_eligible = false）· 仅使用真实撮合模型{" "}
              <span className="mono">{factorLabResult.execution_model_version}</span>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleLoadFactorDraftToYaml}
          >
            <FileCode2 size={14} strokeWidth={1.8} />
            编译为策略草稿 (RESEARCH_DRAFT)
          </button>
        </div>
      ) : null}
    </section>
  );
}
