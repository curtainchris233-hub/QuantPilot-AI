import React from "react";
import { fmtPrice, fmtUtcShort, resonanceBiasMeta } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ResonanceStrip({
  replay,
  resonanceExpanded,
  setResonanceExpanded,
  research,
  currencySymbol,
  historicalAnchors,
  handleRequestBackfill,
  resonanceOrder,
  evidenceRefs,
}: ResearchWorkspace["resonance"]) {
  return (
    <div
      id="resonanceStrip"
      className={`resonance-strip ${resonanceExpanded ? "is-expanded" : ""}`}
    >
      <div
        id="resonanceBar"
        className="resonance-bar"
        role="button"
        tabIndex={0}
        aria-expanded={resonanceExpanded}
        onClick={() => setResonanceExpanded((prev) => !prev)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setResonanceExpanded((prev) => !prev);
          }
        }}
      >
        <div className="resonance-summary">
          <span className="res-title">多周期共振</span>
          <span className="txt-muted" aria-hidden="true">·</span>
          {resonanceOrder.map((tf, idx) => {
            const cell = research?.resonance_matrix?.[tf];
            const meta = resonanceBiasMeta(cell);
            return (
              <React.Fragment key={tf}>
                {idx > 0 ? <span className="txt-muted" aria-hidden="true">·</span> : null}
                <span className="res-inline-item">
                  <strong className="tabular">{tf}</strong>
                  <span className={meta.toneClass}>{meta.label}</span>
                </span>
              </React.Fragment>
            );
          })}
          <span className="txt-muted" aria-hidden="true">·</span>
          <span className="res-inline-item txt-muted">
            历史锚点 <span className="tabular">{historicalAnchors.length}</span>
          </span>
        </div>
        <span className="txt-muted" style={{ fontSize: 11.5, whiteSpace: "nowrap" }}>
          {resonanceExpanded ? "收起 ▾" : "展开 ▴"}
        </span>
      </div>

      <div className="resonance-body">
        <div>
          <h4 className="res-col-title">4-TF Wilder 共振矩阵</h4>
          <table className="clean-table">
            <thead>
              <tr>
                <th>周期</th>
                <th>偏向</th>
                <th className="num">Wilder RSI</th>
                <th className="num">ATR14</th>
                <th className="num">状态</th>
              </tr>
            </thead>
            <tbody>
              {resonanceOrder.map((tf) => {
                const cell = research?.resonance_matrix?.[tf];
                const meta = resonanceBiasMeta(cell);
                return (
                  <tr key={tf}>
                    <td className="tabular" style={{ fontWeight: 600 }}>{tf}</td>
                    <td className={meta.toneClass}>{meta.label}</td>
                    <td className="num">
                      {typeof cell?.rsi14 === "number" ? cell.rsi14.toFixed(1) : "—"}
                    </td>
                    <td className="num txt-muted">
                      {fmtPrice(cell?.atr14, currencySymbol)}
                    </td>
                    <td className="num">
                      {cell?.available ? (
                        <span className="txt-muted tabular">{cell.bar_count} 根</span>
                      ) : (
                        <button
                          type="button"
                          className="text-link"
                          style={{ fontSize: 11, padding: "1px 4px" }}
                          onClick={() => handleRequestBackfill(tf)}
                        >
                          补齐
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div>
          <h4 className="res-col-title">历史信号锚点（点击跳入回放）</h4>
          {historicalAnchors.length > 0 ? (
            historicalAnchors.map((anchor) => (
              <div key={anchor.id} className="res-anchor-row">
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 12, fontWeight: 550 }}>
                    <span className="tabular">{anchor.dateLabel}</span> · {anchor.kind}
                  </div>
                  <div className="txt-muted" style={{ fontSize: 11 }}>
                    {anchor.detail}
                  </div>
                </div>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => replay.setReplayCutoffUtc(anchor.availableAtUtc, true)}
                >
                  回放 →
                </button>
              </div>
            ))
          ) : (
            <p className="insp-note" style={{ marginTop: 4 }}>
              当前截点前暂无满足突破或极端 RSI 阈值的历史锚点。
            </p>
          )}
        </div>

        <div>
          <h4 className="res-col-title">本地因果快照与事件窗口</h4>
          {evidenceRefs.length > 0 ? (
            evidenceRefs.map((ref) => (
              <div key={ref.evidence_id} className="res-anchor-row">
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 12, fontWeight: 520 }}>{ref.derivation}</div>
                  <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                    {ref.source_id} · {fmtUtcShort(ref.available_at_utc)}
                  </div>
                </div>
                <span className={`delta-pill ${ref.pit_verified ? "delta-up" : "delta-neutral"}`}>
                  {ref.pit_verified ? "PIT" : "参考"}
                </span>
              </div>
            ))
          ) : (
            <p className="insp-note" style={{ marginTop: 4 }}>
              当前标的尚未建立本地证据快照，可通过任务抽屉同步。
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
