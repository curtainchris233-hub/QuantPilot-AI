import { fmtSignedPct } from "./strategyComparison";
import type { StrategyStudio } from "./useStrategyStudio";

export function HorizonTable({ btBundle, backtestMutation }: StrategyStudio["horizons"]) {
  return (
    <>
      <div className="section-head">
        <h3 className="section-title">1 / 3 / 5 根 K 线持有周期对照</h3>
        <span className="section-meta">
          样本 &lt; 10 笔强制隐藏胜率（统计诚实门禁）
        </span>
      </div>

      <div className="clean-table-wrap">
        <table className="clean-table">
          <thead>
            <tr>
              <th>持有周期</th>
              <th className="num">信号笔数</th>
              <th className="num">胜率</th>
              <th className="num">毛均值收益</th>
              <th className="num">净均值收益</th>
              <th className="num">净中位收益</th>
            </tr>
          </thead>
          <tbody>
            {(btBundle?.primary.horizon_summary ?? []).length > 0 ? (
              btBundle!.primary.horizon_summary.map((row) => (
                <tr key={row.horizon_bars}>
                  <td style={{ fontWeight: 560 }}>{row.horizon_bars} 根 K 线</td>
                  <td className="num">{row.sample_count}</td>
                  <td className="num">
                    {row.sample_sufficient && typeof row.win_rate_pct === "number"
                      ? `${row.win_rate_pct.toFixed(1)}%`
                      : "样本不足 (<10)"}
                  </td>
                  <td className="num">{fmtSignedPct(row.avg_gross_return_pct, 2)}</td>
                  <td
                    className={`num ${
                      typeof row.avg_net_return_pct === "number"
                        ? row.avg_net_return_pct >= 0
                          ? "txt-up"
                          : "txt-down"
                        : "txt-muted"
                    }`}
                    style={{ fontWeight: 600 }}
                  >
                    {fmtSignedPct(row.avg_net_return_pct, 2)}
                  </td>
                  <td className="num">{fmtSignedPct(row.median_net_return_pct, 2)}</td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={6} className="txt-muted" style={{ textAlign: "center", padding: 20 }}>
                  {backtestMutation.isPending
                    ? "正在核算 1 / 3 / 5 根 K 线因果前向收益…"
                    : "运行因果回测后将在此展示 1 / 3 / 5 根 K 线持有分布。"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
