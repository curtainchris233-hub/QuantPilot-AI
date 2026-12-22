import { Grid2x2 } from "lucide-react";
import { fmtSignedPct, fmtNum } from "./strategyComparison";
import { classifyPlateauCellTone, formatPlateauVerdictZh } from "./strategyVerification";
import type { StrategyStudio } from "./useStrategyStudio";

export function PlateauPanel({ plateauResult, plateauError, plateauMutation }: StrategyStudio["plateau"]) {
  return (
    <div className="plateau-section" aria-label="样本外 Walk-Forward 与 2D 参数高原热力图">
      <div className="section-head" style={{ marginBottom: 10 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
          <h3 className="section-title" style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
            <Grid2x2 size={14} strokeWidth={1.8} aria-hidden="true" />
            样本外 Walk-Forward 与 2D 参数高原
          </h3>
          <span className="section-meta" style={{ display: "block" }}>
            前 70% IS / 后 30% OOS 严格因果切分 · 全网格走统一真实撮合成本模型
          </span>
        </div>
        <div className="hero2-toolbar-group">
          {plateauResult ? (
            <span className="diff-tag tabular" title="本轮网格探索计入多重检验试验次数">
              N_trials +{plateauResult.n_trials_increment}
            </span>
          ) : null}
          <button
            type="button"
            className="btn btn-subtle"
            disabled={plateauMutation.isPending}
            onClick={() => plateauMutation.mutate()}
          >
            <Grid2x2 size={13} strokeWidth={1.8} aria-hidden="true" />
            {plateauMutation.isPending ? "计算 2D 高原中…" : "运行 2D 参数高原 (≤25格)"}
          </button>
        </div>
      </div>

      {plateauError ? (
        <div className="audit-banner audit-banner-err" role="alert" style={{ marginBottom: 12 }}>
          {plateauError}
        </div>
      ) : null}

      {plateauResult ? (
        <>
          <div className="plateau-kpi-strip">
            <div className="plateau-kpi-cell">
              <div className="hero-kpi-lbl">样本内 IS ({Math.round(plateauResult.in_sample_ratio * 100)}%)</div>
              <div
                className={`plateau-kpi-val tabular ${
                  plateauResult.in_sample.net_return_pct >= 0 ? "txt-up" : "txt-down"
                }`}
              >
                {fmtSignedPct(plateauResult.in_sample.net_return_pct)}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                夏普 {fmtNum(plateauResult.in_sample.sharpe_ratio)} · {plateauResult.in_sample.closed_trade_count} 笔
              </div>
            </div>

            <div className="plateau-kpi-cell">
              <div className="hero-kpi-lbl">样本外 OOS ({Math.round((1 - plateauResult.in_sample_ratio) * 100)}%)</div>
              <div
                className={`plateau-kpi-val tabular ${
                  plateauResult.out_of_sample.net_return_pct >= 0 ? "txt-up" : "txt-down"
                }`}
              >
                {fmtSignedPct(plateauResult.out_of_sample.net_return_pct)}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                夏普 {fmtNum(plateauResult.out_of_sample.sharpe_ratio)} · {plateauResult.out_of_sample.closed_trade_count} 笔
              </div>
            </div>

            <div className="plateau-kpi-cell">
              <div className="hero-kpi-lbl">高原 OOS 正收益占比</div>
              <div className="plateau-kpi-val tabular">
                {plateauResult.plateau_pass_pct.toFixed(1)}%
              </div>
              <div style={{ marginTop: 2 }}>
                <span
                  className={`status-pill-nowrap ${formatPlateauVerdictZh(plateauResult.plateau_verdict).pillClass}`}
                  style={{ fontSize: 10.5, padding: "1px 6px" }}
                >
                  {formatPlateauVerdictZh(plateauResult.plateau_verdict).label} · {plateauResult.oos_positive_cells}/{plateauResult.total_cells}
                </span>
              </div>
            </div>

            <div className="plateau-kpi-cell">
              <div className="hero-kpi-lbl">IS→OOS 衰减 / 试验计数</div>
              <div className="plateau-kpi-val tabular">
                {typeof plateauResult.oos_decay_pct === "number"
                  ? `${plateauResult.oos_decay_pct > 0 ? "-" : "+"}${Math.abs(plateauResult.oos_decay_pct).toFixed(1)}%`
                  : "—"}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                累计试验 N_trials +{plateauResult.n_trials_increment} ({plateauResult.grid_rows}×{plateauResult.grid_cols})
              </div>
            </div>
          </div>

          <div className="clean-table-wrap" style={{ marginTop: 10 }}>
            <table className="plateau-grid-table" aria-label="2D 参数敏感度 OOS 净收益高原矩阵">
              <thead>
                <tr>
                  <th className="plateau-axis-corner">
                    {plateauResult.y_label_zh} \ {plateauResult.x_label_zh}
                  </th>
                  {plateauResult.x_values.map((xv, ci) => (
                    <th key={`px-${ci}`} className="tabular">
                      {Number.isInteger(xv) ? xv : xv.toFixed(1)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {plateauResult.matrix.map((row, ri) => (
                  <tr key={`py-${ri}`}>
                    <th scope="row" className="plateau-row-head tabular">
                      {Number.isInteger(plateauResult.y_values[ri])
                        ? plateauResult.y_values[ri]
                        : plateauResult.y_values[ri].toFixed(1)}
                    </th>
                    {row.map((cell) => {
                      const tone = classifyPlateauCellTone(cell.oos_return_pct, cell.oos_trade_count);
                      return (
                        <td
                          key={`pc-${cell.row_index}-${cell.col_index}`}
                          className={`plateau-cell ${tone} ${cell.is_default_cell ? "is-default" : ""}`}
                          title={`${plateauResult.x_label_zh}=${cell.x_value} × ${plateauResult.y_label_zh}=${cell.y_value} | IS ${fmtSignedPct(cell.is_return_pct)} (SR ${fmtNum(cell.is_sharpe)}) | OOS ${fmtSignedPct(cell.oos_return_pct)} (SR ${fmtNum(cell.oos_sharpe)}, ${cell.oos_trade_count} 笔)`}
                        >
                          <div className="plateau-cell-ret tabular">
                            {fmtSignedPct(cell.oos_return_pct, 1)}
                          </div>
                          <div className="plateau-cell-sub tabular">
                            SR {fmtNum(cell.oos_sharpe, 2)}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <div className="plateau-placeholder">
          点击右上角「运行 2D 参数高原 (≤25格)」，在本地已收盘行情上执行前 70% IS / 后 30% OOS Walk-Forward 与 5×5 参数敏感度检验，验证策略是否存在宽阔高原而非过拟合孤峰。
        </div>
      )}
    </div>
  );
}
