import { AlertTriangle, RefreshCw } from "lucide-react";
import {
  ALLOCATION_METHOD_OPTIONS,
  formatAllocMethodLabelZh,
  formatAllocEngineZh,
  formatCurrencyValue,
} from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function AllocationPanel({
  allocMethod,
  setAllocMethod,
  allocSymbolsText,
  setAllocSymbolsText,
  allocMinWeight,
  setAllocMinWeight,
  allocMaxWeight,
  setAllocMaxWeight,
  allocMaxTurnover,
  setAllocMaxTurnover,
  allocNotional,
  setAllocNotional,
  allocResult,
  allocateMutation,
}: Portfolio["allocation"]) {
  return (
    <section className="surface-card">
      <div className="section-head">
        <div>
          <h3 className="section-title">组合再平衡与风险平价工坊</h3>
          <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
            当前权重 → 目标权重优化 · 换手摩擦拖累由统一撮合模型核算 · 约束冲突如实提示不可行
          </p>
        </div>
        <div className="hero2-toolbar-group">
          <button
            type="button"
            className="btn btn-primary"
            disabled={allocateMutation.isPending}
            onClick={() => allocateMutation.mutate(undefined)}
          >
            <RefreshCw size={13} strokeWidth={1.8} />
            {allocateMutation.isPending ? "优化求解中…" : "计算目标权重"}
          </button>
        </div>
      </div>

      <div className="theme-row" style={{ paddingBottom: 10, marginBottom: 4 }}>
        {ALLOCATION_METHOD_OPTIONS.map((opt) => (
          <button
            key={opt.value}
            type="button"
            className={`chip ${allocMethod === opt.value ? "active" : ""}`}
            title={opt.desc}
            onClick={() => setAllocMethod(opt.value)}
          >
            {opt.label}
          </button>
        ))}
      </div>

      <div className="alloc-studio-controls">
        <div className="field alloc-field-full">
          <label htmlFor="alloc-symbols">资产篮子（逗号分隔，读取本机 Parquet 日线）</label>
          <input
            id="alloc-symbols"
            type="text"
            value={allocSymbolsText}
            onChange={(e) => setAllocSymbolsText(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="alloc-min">单标的最小权重</label>
          <input
            id="alloc-min"
            type="number"
            step={0.05}
            min={0}
            max={0.9}
            value={allocMinWeight}
            onChange={(e) => setAllocMinWeight(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="alloc-max">单标的最大权重</label>
          <input
            id="alloc-max"
            type="number"
            step={0.05}
            min={0.05}
            max={1}
            value={allocMaxWeight}
            onChange={(e) => setAllocMaxWeight(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="alloc-turnover">单边换手上限（留空不限）</label>
          <input
            id="alloc-turnover"
            type="number"
            step={0.05}
            min={0.01}
            max={1}
            placeholder="如 0.30"
            value={allocMaxTurnover}
            onChange={(e) => setAllocMaxTurnover(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="alloc-notional">名义规模 (USD)</label>
          <input
            id="alloc-notional"
            type="number"
            step={5000}
            min={1000}
            value={allocNotional}
            onChange={(e) => setAllocNotional(e.target.value)}
          />
        </div>
      </div>

      {allocResult ? (
        allocResult.status === "INFEASIBLE" ? (
          <div className="audit-banner audit-banner-err" role="status">
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
              <AlertTriangle size={14} strokeWidth={1.9} />
              <span>约束条件不可行（严禁静默降级至等权）</span>
            </div>
            <p style={{ margin: "6px 0 0", fontSize: 12.5 }}>
              {allocResult.infeasibility_reason || "请检查上下限权重与本地历史日线重叠长度。"}
            </p>
          </div>
        ) : (
          <div style={{ marginTop: 14 }}>
            <div className="kpi-strip-4" style={{ marginBottom: 14, paddingBottom: 14 }}>
              <div>
                <div className="hero-kpi-lbl">求解方法 / 引擎</div>
                <div className="hero-kpi-val" style={{ fontSize: 16 }}>
                  {formatAllocMethodLabelZh(allocResult.method)}
                </div>
                <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                  {formatAllocEngineZh(allocResult.engine)}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">预期年化波动率</div>
                <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                  {typeof allocResult.expected_annual_vol === "number"
                    ? `${(allocResult.expected_annual_vol * 100).toFixed(2)}%`
                    : "—"}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">预期 95% CVaR</div>
                <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                  {typeof allocResult.expected_cvar_95 === "number"
                    ? `${(allocResult.expected_cvar_95 * 100).toFixed(2)}%`
                    : "—"}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">再平衡摩擦拖累</div>
                <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                  {allocResult.estimated_cost_drag_bps.toFixed(1)} bps
                </div>
                <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                  约{" "}
                  {formatCurrencyValue(
                    allocResult.estimated_cost_drag *
                      Math.max(1000, Number(allocNotional) || 100000),
                  )}{" "}
                  · 单边换手{" "}
                  {typeof allocResult.one_way_turnover === "number"
                    ? `${(allocResult.one_way_turnover * 100).toFixed(1)}%`
                    : "—"}
                </div>
              </div>
            </div>

            <div>
              {Object.entries(allocResult.weights)
                .sort((a, b) => b[1] - a[1])
                .map(([sym, targetW]) => {
                  const curW = allocResult.current_weights?.[sym] ?? 0;
                  const deltaW = allocResult.deltas?.[sym] ?? targetW - curW;
                  return (
                    <div key={sym} className="alloc-bar-row">
                      <div className="alloc-bar-head">
                        <strong>{sym}</strong>
                        <span className="tabular">
                          <span className="txt-muted">{(curW * 100).toFixed(1)}%</span>
                          {" → "}
                          <strong>{(targetW * 100).toFixed(1)}%</strong>{" "}
                          <span
                            className={`delta-pill ${
                              deltaW > 0.0005
                                ? "delta-up"
                                : deltaW < -0.0005
                                  ? "delta-down"
                                  : "delta-neutral"
                            }`}
                          >
                            {deltaW >= 0 ? "+" : ""}
                            {(deltaW * 100).toFixed(1)}%
                          </span>
                        </span>
                      </div>
                      <div className="alloc-bar-track">
                        <div
                          className="alloc-bar-target"
                          style={{ width: `${Math.min(100, targetW * 100)}%` }}
                        />
                        {curW > 0 ? (
                          <div
                            className="alloc-bar-current-marker"
                            style={{ left: `${Math.min(100, curW * 100)}%` }}
                            title={`当前权重 ${(curW * 100).toFixed(1)}%`}
                          />
                        ) : null}
                      </div>
                    </div>
                  );
                })}
            </div>
          </div>
        )
      ) : (
        <div className="txt-muted" style={{ fontSize: 12.5, paddingTop: 4 }}>
          选择配置算法与单标的权重约束后，点击「计算目标权重」运行组合优化与换手成本核算。
        </div>
      )}
    </section>
  );
}
