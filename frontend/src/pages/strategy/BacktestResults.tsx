import { EquityCurveChart } from "@/components/EquityCurveChart";
import { fmtSignedPct, fmtNum } from "./strategyComparison";
import type { StrategyStudio } from "./useStrategyStudio";

export function BacktestResults({
  theme,
  marketColors,
  draft,
  btBundle,
  backtestMutation,
  chartSeries,
  cagrPct,
}: StrategyStudio["results"]) {
  return (
    <>
      <div className="kpi-strip-4">
        <div>
          <div className="hero-kpi-lbl">
            {cagrPct !== null ? "年化 CAGR / 1× 净收益" : "1× 净收益率"}
          </div>
          <div
            className={`hero-kpi-val ${
              btBundle
                ? btBundle.primary.metrics.net_return_pct >= 0
                  ? "txt-up"
                  : "txt-down"
                : "txt-muted"
            }`}
          >
            {btBundle
              ? cagrPct !== null
                ? fmtSignedPct(cagrPct)
                : fmtSignedPct(btBundle.primary.metrics.net_return_pct)
              : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
            {btBundle && cagrPct !== null
              ? `累计 ${fmtSignedPct(btBundle.primary.metrics.net_return_pct)}`
              : "1× 基准成本"}
          </div>
        </div>

        <div>
          <div className="hero-kpi-lbl">夏普比率</div>
          <div className={`hero-kpi-val ${btBundle ? "" : "txt-muted"}`}>
            {btBundle ? fmtNum(btBundle.primary.metrics.sharpe_ratio) : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
            {btBundle ? `已平仓 ${btBundle.primary.metrics.closed_trade_count} 笔` : "待测"}
          </div>
        </div>

        <div>
          <div className="hero-kpi-lbl">最大回撤</div>
          <div className={`hero-kpi-val ${btBundle ? "txt-down" : "txt-muted"}`}>
            {btBundle ? fmtSignedPct(btBundle.primary.metrics.max_drawdown_pct) : "—"}
          </div>
          <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
            {btBundle
              ? `拖累 -${btBundle.primary.metrics.cost_drag_pct.toFixed(2)}%`
              : "含手续费与滑点"}
          </div>
        </div>

        <div>
          <div className="hero-kpi-lbl">成本盈亏平衡</div>
          <div
            className={`hero-kpi-val ${
              btBundle && typeof btBundle.primary.stress_test.breakeven_cost_mult === "number"
                ? ""
                : "txt-muted"
            }`}
          >
            {btBundle &&
            typeof btBundle.primary.stress_test.breakeven_cost_mult === "number"
              ? `${btBundle.primary.stress_test.breakeven_cost_mult.toFixed(2)}×`
              : "—"}
          </div>
          <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
            {btBundle
              ? btBundle.primary.stress_test.passes_2x_gate
                ? "通过 2× 成本压力"
                : "未过 2× 成本门禁"
              : "2× 压力门槛"}
          </div>
        </div>
      </div>

      <div className="section-head" style={{ marginBottom: 8 }}>
        <h3 className="section-title">多周期因果资金曲线</h3>
        <span className="section-meta tabular">
          {btBundle ? `更新 ${btBundle.ranAtUtc}` : "归一化起点 100.0"}
        </span>
      </div>

      <EquityCurveChart
        primarySeries={chartSeries.primary}
        primaryLabel={
          btBundle
            ? `${btBundle.primary.strategy_id} (${btBundle.primary.interval})`
            : `${draft.strategyId} (${draft.tfMode})`
        }
        secondary1dSeries={chartSeries.benchmark1d}
        secondary1dLabel={`${btBundle?.primary.symbol || draft.symbol} 1d 买入持有`}
        secondary4hSeries={chartSeries.series4h}
        secondary4hLabel="4h 因果净值"
        baselineValue={100.0}
        theme={theme}
        marketColors={marketColors}
        emptyMessage={
          backtestMutation.isPending
            ? "正在基于本机已收盘行情与统一撮合引擎计算因果资金曲线…"
            : "选择策略模板与标的，点击左侧「运行因果回测」绘制真实多周期资金曲线"
        }
      />

      {btBundle?.secondary4hNote ? (
        <div className="txt-muted" style={{ fontSize: 11.5, marginTop: -12, marginBottom: 16 }}>
          {btBundle.secondary4hNote}
        </div>
      ) : null}
    </>
  );
}
