import {
  fmtPrice,
  fmtUtcShort,
  regimeTrendZh,
  regimeVolZh,
  regimeLabelBadgeZh,
  formatSmoothingLabel,
  formatConditionLine,
} from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function RegimePanel({ replay, research, currencySymbol }: ResearchWorkspace["regime"]) {
  return (
    <>
      {replay.replayActive ? (
        <div className="insp-causal-banner">
          <strong>防前视屏障已锁定</strong> · 仅展示截至{" "}
          <span className="tabular" style={{ whiteSpace: "nowrap" }}>
            {fmtUtcShort(replay.replayCutoffUtc)}
          </span>{" "}
          的已收盘因果状态，未来财报与 AI 投研已自动隔离。
        </div>
      ) : null}

      <div className="insp-section">
        <div className="insp-kicker">
          {replay.replayActive ? "因果市场体制（回放截点重算）" : "客观市场体制（无主观综合分）"}
        </div>
        <div className="insp-regime-title">
          <span>{regimeTrendZh(research?.regime?.trend)}</span>
          <span className="delta-pill delta-neutral">
            {regimeLabelBadgeZh(research?.regime?.label)}
          </span>
        </div>
        <div className="txt-muted" style={{ fontSize: 12, marginTop: 3 }}>
          {regimeVolZh(research?.regime?.volatility)}
          {typeof research?.regime?.atr_pct === "number"
            ? ` · ATR ${(research.regime.atr_pct * 100).toFixed(2)}%`
            : ""}
          {typeof research?.regime?.atr_pct_percentile === "number"
            ? ` (分位 ${research.regime.atr_pct_percentile.toFixed(0)}%)`
            : ""}
        </div>

        <div className="insp-metrics-grid">
          <div className="insp-metric-cell">
            <div className="insp-metric-lbl">Wilder EMA20</div>
            <div className="insp-metric-val">
              {fmtPrice(research?.indicators?.latest?.ema20, currencySymbol)}
            </div>
          </div>
          <div className="insp-metric-cell">
            <div className="insp-metric-lbl">SMA60</div>
            <div className="insp-metric-val">
              {fmtPrice(research?.indicators?.latest?.sma60, currencySymbol)}
            </div>
          </div>
          <div className="insp-metric-cell">
            <div className="insp-metric-lbl">Wilder RSI(14)</div>
            <div className="insp-metric-val">
              {typeof research?.indicators?.latest?.rsi14 === "number"
                ? research.indicators.latest.rsi14.toFixed(1)
                : "—"}
            </div>
          </div>
          <div className="insp-metric-cell">
            <div className="insp-metric-lbl">Wilder ATR(14)</div>
            <div className="insp-metric-val">
              {fmtPrice(research?.indicators?.latest?.atr14, currencySymbol)}
            </div>
          </div>
        </div>
      </div>

      <div className="insp-section">
        <div className="insp-kicker">因果策略规则清单</div>
        {(research?.strategy_matches ?? []).length > 0 ? (
          research!.strategy_matches.map((match) => (
            <div key={match.strategy_id} className="check-item">
              <div className="check-item-head">
                <span className="check-name">
                  <span
                    className={`check-icon ${match.matched ? "txt-up" : "txt-muted"}`}
                    aria-hidden="true"
                  >
                    {match.matched ? "✓" : "✕"}
                  </span>
                  <span>{match.name}</span>
                </span>
                <span className={`check-status ${match.matched ? "txt-up" : "txt-muted"}`}>
                  {match.matched ? "已触发" : "未触发"}
                </span>
              </div>
              <div className="check-meta tabular">
                {formatSmoothingLabel(match.smoothing_method)} ·{" "}
                {match.sample_sufficient && typeof match.oos_win_rate_pct === "number"
                  ? `OOS N=${match.oos_sample_count} · 胜率 ${match.oos_win_rate_pct.toFixed(1)}%`
                  : `OOS N=${match.oos_sample_count}（样本不足隐藏胜率）`}
              </div>
              <ul className="check-lines">
                {match.conditions_met.map((line, i) => (
                  <li key={`met-${i}`}>
                    <span className="txt-up">✓</span>
                    <span>{formatConditionLine(line, currencySymbol)}</span>
                  </li>
                ))}
                {match.conditions_missed.map((line, i) => (
                  <li key={`miss-${i}`}>
                    <span className="txt-muted">✕</span>
                    <span>{formatConditionLine(line, currencySymbol)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))
        ) : (
          <p className="insp-note">
            当前标的尚未载入足够已收盘 K 线，无法评估因果策略规则。
          </p>
        )}
      </div>
    </>
  );
}
