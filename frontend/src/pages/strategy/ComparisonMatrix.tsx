import {
  formatVerdictMeta,
  formatStrategyFamilyZh,
  formatValidationBadgeZh,
  fmtSignedPct,
  fmtNum,
  fmtR,
  regimeCellToneClass,
  shortPitGrade,
  shortRegimeZh,
} from "./strategyComparison";
import type { StrategyStudio } from "./useStrategyStudio";

export function ComparisonMatrix({
  setMortalityOpen,
  compareData,
  comparedStrategies,
  isLeader,
  handleLoadIntoWorkshop,
  totalObituaries,
}: StrategyStudio["comparison"]) {
  return (
    <section className="diff-card" aria-label="五维策略并排对比矩阵">
      <div className="diff-card-head">
        <div>
          <h2 className="section-title">
            五维并排对比矩阵
            <span className="section-meta tabular">
              · 已选 {comparedStrategies.length} / 3 个策略
            </span>
          </h2>
        </div>
        <button
          type="button"
          className="text-link"
          onClick={() => setMortalityOpen(true)}
        >
          查看淘汰墓志铭 ({totalObituaries} 条记录) →
        </button>
      </div>

      <div className="diff-scroll">
        {comparedStrategies.length >= 2 ? (
          <table className="diff-table diff-matrix-table">
            <thead>
              <tr>
                <th className="diff-pillar-col">评估维度</th>
                {comparedStrategies.map((st) => (
                  <th key={st.strategy_id} className="diff-col-head">
                    <div className="diff-col-title" title={st.title}>
                      {st.title}
                    </div>
                    <div className="diff-col-tags">
                      <span className="diff-tag">{formatStrategyFamilyZh(st.family)}</span>
                      <span className="diff-tag diff-tag-muted">
                        {formatValidationBadgeZh(st.validation_badge)}
                      </span>
                      {st.evidence_source === "LIVE_12STAGE_DB" ? (
                        <span
                          className={`strat-evidence-badge tabular ${
                            st.latest_core_10_passed ? "is-core-pass" : "is-live"
                          }`}
                        >
                          实测 {st.latest_12stage_passed_count ?? 0}/12
                        </span>
                      ) : null}
                      <button
                        type="button"
                        className="diff-verify-link"
                        aria-label={`12 阶验证 → ${st.title}`}
                        onClick={() => handleLoadIntoWorkshop(st, { focusTwelveStage: true })}
                      >
                        12 阶验证 →
                      </button>
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {/* ① 样本与宇宙 */}
              <tr className="diff-group-row">
                <td colSpan={comparedStrategies.length + 1}>① 样本与宇宙</td>
              </tr>
              <tr>
                <td className="diff-metric-label">股票池</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val" title={st.sample.universe}>
                    {st.sample.universe}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">样本区间</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular" title={st.sample.date_range}>
                    {st.sample.date_range}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">总交易 / OOS</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    <span className={isLeader("oos_trades_n", st.strategy_id) ? "diff-leader" : ""}>
                      {st.sample.total_trades_n} / {st.sample.oos_trades_n}
                      {isLeader("oos_trades_n", st.strategy_id) ? (
                        <span className="diff-leader-badge">领先</span>
                      ) : null}
                    </span>
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">PIT 口径</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val" title={st.sample.pit_grade}>
                    {shortPitGrade(st.sample.pit_grade)}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">数据指纹</td>
                {comparedStrategies.map((st) => (
                  <td
                    key={st.strategy_id}
                    className="diff-metric-val mono txt-secondary"
                    style={{ fontSize: 11.5 }}
                    title={st.sample.parquet_snapshot_sha256}
                  >
                    #{st.sample.parquet_snapshot_sha256.slice(0, 12)}
                  </td>
                ))}
              </tr>

              {/* ② 成本与摩擦 */}
              <tr className="diff-group-row">
                <td colSpan={comparedStrategies.length + 1}>② 成本与摩擦</td>
              </tr>
              <tr>
                <td className="diff-metric-label">毛收益 → 净收益</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    <span className={isLeader("net_return_pct", st.strategy_id) ? "diff-leader" : ""}>
                      {fmtSignedPct(st.cost.gross_return_pct)} →{" "}
                      <strong>{fmtSignedPct(st.cost.net_return_pct)}</strong>
                    </span>
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">1× / 2× / 3× 期望</td>
                {comparedStrategies.map((st) => (
                  <td
                    key={st.strategy_id}
                    className="diff-metric-val tabular"
                    title={`1x=${fmtR(st.cost.stress_1x_r)}, 2x=${fmtR(st.cost.stress_2x_r)}, 3x=${fmtR(st.cost.stress_3x_r)}`}
                  >
                    <span className={isLeader("stress_2x_r", st.strategy_id) ? "diff-leader" : ""}>
                      {fmtR(st.cost.stress_1x_r)} / {fmtR(st.cost.stress_2x_r)} /{" "}
                      {fmtR(st.cost.stress_3x_r)}
                    </span>
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">单笔往返成本 (1×)</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    {st.cost.round_trip_cost_1x_pct.toFixed(3)}%
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">盈亏平衡倍数</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    <strong
                      className={isLeader("breakeven_cost_mult", st.strategy_id) ? "diff-leader" : ""}
                    >
                      {typeof st.cost.breakeven_cost_mult === "number"
                        ? `${st.cost.breakeven_cost_mult.toFixed(2)}×`
                        : "—"}
                      {isLeader("breakeven_cost_mult", st.strategy_id) ? (
                        <span className="diff-leader-badge">最优</span>
                      ) : null}
                    </strong>
                  </td>
                ))}
              </tr>

              {/* ③ 样本外与稳健性 */}
              <tr className="diff-group-row">
                <td colSpan={comparedStrategies.length + 1}>③ 样本外与稳健性</td>
              </tr>
              <tr>
                <td className="diff-metric-label">IS → OOS 夏普</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    <span className={isLeader("oos_sharpe", st.strategy_id) ? "diff-leader" : ""}>
                      {fmtNum(st.oos.is_sharpe)} → <strong>{fmtNum(st.oos.oos_sharpe)}</strong>
                      {isLeader("oos_sharpe", st.strategy_id) ? (
                        <span className="diff-leader-badge">领先</span>
                      ) : null}
                    </span>
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">衰减 / P95 回撤</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular txt-down">
                    {typeof st.oos.oos_decay_pct === "number"
                      ? `-${Math.abs(st.oos.oos_decay_pct).toFixed(1)}%`
                      : "—"}{" "}
                    · {fmtSignedPct(st.oos.mc_p95_max_dd_pct)}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">WFO 折通过</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    {st.oos.wf_folds_passed} / {st.oos.wf_folds_total} 折
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">累计试验次数</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    <span className={isLeader("n_trials", st.strategy_id) ? "diff-leader" : ""}>
                      {st.oos.n_trials}
                    </span>
                  </td>
                ))}
              </tr>

              {/* ④ 市场体制适应性 */}
              <tr className="diff-group-row">
                <td colSpan={comparedStrategies.length + 1}>④ 市场体制适应性</td>
              </tr>
              <tr>
                <td className="diff-metric-label">最佳 / 失效体制</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val">
                    <span className="txt-up" title={st.regime_adaptability.best_regime || ""}>
                      {shortRegimeZh(st.regime_adaptability.best_regime)}
                    </span>
                    <span className="txt-muted"> / </span>
                    <span className="txt-down" title={st.regime_adaptability.failure_regime || ""}>
                      {shortRegimeZh(st.regime_adaptability.failure_regime)}
                    </span>
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">4 体制期望分布</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val">
                    <div className="regime-strip">
                      {st.regime_adaptability.compact_cells.slice(0, 4).map((cell) => (
                        <span
                          key={cell.key}
                          className={`regime-cell ${regimeCellToneClass(cell.status)}`}
                          title={`${cell.label_zh} · OOS 夏普 ${fmtNum(cell.oos_sharpe)}`}
                        >
                          {typeof cell.expectancy_r === "number"
                            ? fmtR(cell.expectancy_r)
                            : "样本不足"}
                        </span>
                      ))}
                    </div>
                  </td>
                ))}
              </tr>

              {/* ⑤ 前向模拟与裁决 */}
              <tr className="diff-group-row">
                <td colSpan={comparedStrategies.length + 1}>⑤ 前向模拟与裁决</td>
              </tr>
              <tr>
                <td className="diff-metric-label">前向模拟</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    {st.forward_paper.forward_days}天 · {st.forward_paper.forward_trades_n}笔 (
                    {fmtR(st.forward_paper.forward_net_expectancy_r)})
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">滑点漂移</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val tabular">
                    {typeof st.forward_paper.live_vs_bt_slippage_drift_bps === "number"
                      ? `${st.forward_paper.live_vs_bt_slippage_drift_bps.toFixed(1)} bps`
                      : "待实测"}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="diff-metric-label">保留裁决</td>
                {comparedStrategies.map((st) => {
                  const vm = formatVerdictMeta(st.forward_paper.retention_verdict);
                  return (
                    <td key={st.strategy_id} className="diff-metric-val">
                      <span className="status-inline">
                        <span className={`status-dot ${vm.dotClass}`} aria-hidden="true" />
                        <strong>{vm.fullLabel}</strong>
                      </span>
                    </td>
                  );
                })}
              </tr>
              <tr>
                <td className="diff-metric-label">裁决依据</td>
                {comparedStrategies.map((st) => (
                  <td key={st.strategy_id} className="diff-metric-val">
                    <p className="insp-note" style={{ fontSize: 11.5, margin: 0 }}>
                      {st.forward_paper.verdict_reason}
                    </p>
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        ) : (
          <div style={{ padding: 28, textAlign: "center" }} className="txt-muted">
            请在上方勾选 2–3 个策略进行五维并排对照。
          </div>
        )}
      </div>

      {compareData?.trade_off_notes?.length ? (
        <div className="diff-tradeoffs">
          <div className="insp-kicker" style={{ marginBottom: 2 }}>
            对比权衡与诚实门禁说明
          </div>
          {compareData.trade_off_notes.map((note, idx) => (
            <div key={idx} className="diff-tradeoff-item">
              • {note}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
