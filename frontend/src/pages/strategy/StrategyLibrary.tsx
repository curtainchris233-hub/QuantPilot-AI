import { formatVerdictMeta, fmtNum, fmtR, regimeCellToneClass, shortRegimeLabel } from "./strategyComparison";
import type { StrategyStudio } from "./useStrategyStudio";

export function StrategyLibrary({
  selectedIds,
  includeEventFamily,
  setIncludeEventFamily,
  registryQuery,
  allStrategies,
  tableStrategies,
  handleToggleCompare,
  handleLoadIntoWorkshop,
}: StrategyStudio["library"]) {
  return (
    <>
      <div className="hero2-toolbar" style={{ marginBottom: 10 }}>
        <span className="section-meta">
          统一真实成本撮合口径 · Wilder 单一指标真源 · 勾选 2–3 个策略并排对照
        </span>
        <div className="hero2-toolbar-group">
          {allStrategies.some((s) => !s.is_core_family) ? (
            <button
              type="button"
              className={`chip ${includeEventFamily ? "active" : ""}`}
              onClick={() => setIncludeEventFamily((v) => !v)}
            >
              {includeEventFamily ? "隐藏事件驱动 H1" : "+ 含事件驱动 H1-Free"}
            </button>
          ) : null}
        </div>
      </div>

      <div className="strat-table-wrap">
        <div className="strat-row strat-row-head">
          <div>对比</div>
          <div>策略家族与周期</div>
          <div>门禁状态</div>
          <div className="strat-col-hide-sm">OOS 夏普 / 成本</div>
          <div className="strat-col-hide-sm">4 体制适应性</div>
          <div className="strat-col-hide-sm">前向模拟</div>
          <div style={{ textAlign: "right" }}>操作</div>
        </div>

        {registryQuery.isLoading ? (
          <div className="txt-muted" style={{ padding: "22px 8px", fontSize: 12.5 }}>
            正在加载 6 大策略家族五维对比台账…
          </div>
        ) : tableStrategies.length === 0 ? (
          <div className="txt-muted" style={{ padding: "22px 8px", fontSize: 12.5 }}>
            暂未读取到策略对比台账，请确认本地后端服务正在运行。
          </div>
        ) : (
          tableStrategies.map((st) => {
            const checked = selectedIds.includes(st.strategy_id);
            const verdictMeta = formatVerdictMeta(st.forward_paper.retention_verdict);
            const compactCells = st.regime_adaptability.compact_cells.slice(0, 4);
            const fwdR = st.forward_paper.forward_net_expectancy_r;
            return (
              <div key={st.strategy_id} className="strat-row">
                <div>
                  <input
                    type="checkbox"
                    className="strat-check"
                    checked={checked}
                    onChange={() => handleToggleCompare(st.strategy_id)}
                    aria-label={`勾选对比 ${st.title}`}
                  />
                </div>

                <div style={{ minWidth: 0 }}>
                  <div className="strat-title" title={st.title}>
                    {st.title}
                  </div>
                  <div className="strat-sub strat-sub-meta" title={st.data_honesty_disclosure}>
                    <span>
                      {st.sample.timeframe} · {st.sample.universe} · {st.sample.symbol_count} 标的
                    </span>
                    {st.evidence_source === "LIVE_12STAGE_DB" ? (
                      <span
                        className={`strat-evidence-badge tabular ${
                          st.latest_core_10_passed ? "is-core-pass" : "is-live"
                        }`}
                        title={`实测 12 阶段验证入库 · 通过 ${st.latest_12stage_passed_count ?? 0}/12${
                          typeof st.latest_dsr_pct === "number"
                            ? ` · DSR ${st.latest_dsr_pct.toFixed(1)}%`
                            : ""
                        }${
                          typeof st.latest_pbo === "number"
                            ? ` · PBO ${(st.latest_pbo * 100).toFixed(1)}%`
                            : ""
                        }`}
                      >
                        实测 {st.latest_12stage_passed_count ?? 0}/12
                      </span>
                    ) : (
                      <span className="strat-evidence-badge is-baseline">基线估算</span>
                    )}
                  </div>
                </div>

                <div>
                  <span className="status-inline" title={st.forward_paper.verdict_reason}>
                    <span className={`status-dot ${verdictMeta.dotClass}`} aria-hidden="true" />
                    {verdictMeta.shortLabel}
                  </span>
                </div>

                <div className="strat-col-hide-sm tabular" style={{ fontSize: 12 }}>
                  <div>
                    {fmtNum(st.oos.is_sharpe)} → <strong>{fmtNum(st.oos.oos_sharpe)}</strong>
                  </div>
                  <div className="txt-muted" style={{ fontSize: 11 }}>
                    {typeof st.cost.breakeven_cost_mult === "number"
                      ? `${st.cost.breakeven_cost_mult.toFixed(2)}× 盈亏平衡`
                      : "成本抗压待测"}
                  </div>
                </div>

                <div className="strat-col-hide-sm">
                  <div className="regime-strip">
                    {compactCells.map((cell) => (
                      <span
                        key={cell.key}
                        className={`regime-cell ${regimeCellToneClass(cell.status)}`}
                        title={`${cell.label_zh} · 夏普 ${fmtNum(cell.oos_sharpe)} · 期望 ${fmtR(cell.expectancy_r)}`}
                      >
                        {shortRegimeLabel(cell)}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="strat-col-hide-sm tabular" style={{ fontSize: 12 }}>
                  <div>
                    {st.forward_paper.forward_days}天 · {st.forward_paper.forward_trades_n}笔
                  </div>
                  <div
                    className={
                      typeof fwdR === "number"
                        ? fwdR >= 0
                          ? "txt-up"
                          : "txt-down"
                        : "txt-muted"
                    }
                    style={{ fontSize: 11 }}
                  >
                    {typeof fwdR === "number" ? fmtR(fwdR) : "前向积累中"}
                  </div>
                </div>

                <div style={{ textAlign: "right" }}>
                  <button
                    type="button"
                    className="ghost-btn strat-action-btn"
                    aria-label={`12阶 → ${st.title} 科学验证`}
                    title="进入策略工坊并运行或查看 12 阶段科学验证"
                    onClick={() => handleLoadIntoWorkshop(st, { focusTwelveStage: true })}
                  >
                    12阶 →
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </>
  );
}
