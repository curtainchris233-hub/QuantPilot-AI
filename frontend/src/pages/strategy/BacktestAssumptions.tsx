import { fmtSignedPct } from "./strategyComparison";
import type { StrategyStudio } from "./useStrategyStudio";

export function BacktestAssumptions({ draft, btBundle }: Pick<StrategyStudio["editor"], "draft" | "btBundle">) {
  return (
    <div className="workshop-assumptions" aria-label="因果回测快照与成本压力">
      <div className="insp-kicker">因果快照与成本压力</div>
      <div className="summary-row">
        <span className="summary-label">测试标的与区间</span>
        <span className="summary-val tabular">
          {btBundle
            ? `${btBundle.primary.symbol} · ${btBundle.primary.date_range}`
            : `${draft.symbol} · 待运行`}
        </span>
      </div>
      <div className="summary-row">
        <span className="summary-label">评估已收盘 K 线</span>
        <span className="summary-val tabular">
          {btBundle
            ? `${btBundle.primary.bars_evaluated} 根 (${
                btBundle.primary.execution_timing === "NEXT_OPEN"
                  ? "次日开盘成交"
                  : btBundle.primary.execution_timing
              })`
            : "—"}
        </span>
      </div>
      <div className="summary-row">
        <span className="summary-label">确定性回测指纹</span>
        <span
          className="summary-val mono"
          style={{ fontSize: 11 }}
          title={btBundle?.primary.deterministic_hash || ""}
        >
          {btBundle ? `#${btBundle.primary.deterministic_hash.slice(0, 14)}` : "—"}
        </span>
      </div>
      {btBundle ? (
        <div className="stress-strip">
          {(["1x", "2x", "3x"] as const).map((lvl) => {
            const st = btBundle.primary.stress_test[lvl];
            return (
              <div key={lvl} className="stress-cell">
                <div className="stress-cell-lbl">{lvl} 真实成本</div>
                <div
                  className={`stress-cell-val ${
                    st.return_pct >= 0 ? "txt-up" : "txt-down"
                  }`}
                >
                  {fmtSignedPct(st.return_pct)}
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
