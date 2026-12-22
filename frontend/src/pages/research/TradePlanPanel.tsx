import { Crosshair } from "lucide-react";
import { type ObjectiveRuleType, OBJECTIVE_RULE_OPTIONS, savePlanToStorage } from "./tradePlan";
import { fmtPrice, formatHypDirectionZh, formatHypStatusZh } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function TradePlanPanel({
  openWorkspace,
  replay,
  showToast,
  symbol,
  planDraft,
  setPlanDraft,
  thesisText,
  setThesisText,
  ruleType,
  setRuleType,
  horizonDays,
  setHorizonDays,
  activePlanPickRole,
  setActivePlanPickRole,
  hypothesesQuery,
  research,
  currencySymbol,
  hypothesisMutation,
  planMetrics,
  planLockedByReplay,
  handleSavePlan,
  handleFreezeJudgment,
  handleRecordHypothesis,
  hypotheses,
}: ResearchWorkspace["plan"]) {
  return (
    <>
      {replay.replayActive ? (
        <div className="insp-causal-banner">
          <strong>回放隔离保护</strong> · 已隐藏当前实盘计划价位线，杜绝未来价格泄露至历史 K 线图。
        </div>
      ) : null}
      <div className="insp-section">
        <div className="insp-kicker">结构化交易计划 · {symbol}</div>
        <div className="field-grid">
          <div className="field">
            <div className="field-label-row">
              <label htmlFor="inPlanEntry">入场价 ({currencySymbol})</label>
              <button
                type="button"
                className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "entry" ? "is-active" : ""}`}
                disabled={planLockedByReplay}
                aria-pressed={!planLockedByReplay && activePlanPickRole === "entry"}
                title={
                  planLockedByReplay
                    ? "防前视回放模式下已禁用图上点选与价位编辑"
                    : "点击后在 K 线主图上直接点选入场价（Esc 取消）"
                }
                onClick={() =>
                  setActivePlanPickRole((prev) => (prev === "entry" ? null : "entry"))
                }
              >
                <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                <span>{!planLockedByReplay && activePlanPickRole === "entry" ? "点选中" : "图上点选"}</span>
              </button>
            </div>
            <input
              id="inPlanEntry"
              type="number"
              step="0.01"
              disabled={planLockedByReplay}
              title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
              value={planDraft.entry || ""}
              onChange={(e) => {
                if (planLockedByReplay) return;
                const v = Number(e.target.value);
                setPlanDraft((prev) => ({ ...prev, entry: Number.isFinite(v) ? v : 0 }));
              }}
            />
          </div>
          <div className="field">
            <div className="field-label-row">
              <label htmlFor="inPlanStop">止损位 ({currencySymbol})</label>
              <button
                type="button"
                className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "stop" ? "is-active" : ""}`}
                disabled={planLockedByReplay}
                aria-pressed={!planLockedByReplay && activePlanPickRole === "stop"}
                title={
                  planLockedByReplay
                    ? "防前视回放模式下已禁用图上点选与价位编辑"
                    : "点击后在 K 线主图上直接点选止损位（Esc 取消）"
                }
                onClick={() =>
                  setActivePlanPickRole((prev) => (prev === "stop" ? null : "stop"))
                }
              >
                <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                <span>{!planLockedByReplay && activePlanPickRole === "stop" ? "点选中" : "图上点选"}</span>
              </button>
            </div>
            <input
              id="inPlanStop"
              type="number"
              step="0.01"
              disabled={planLockedByReplay}
              title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
              value={planDraft.stop || ""}
              onChange={(e) => {
                if (planLockedByReplay) return;
                const v = Number(e.target.value);
                setPlanDraft((prev) => ({ ...prev, stop: Number.isFinite(v) ? v : 0 }));
              }}
            />
          </div>
          <div className="field">
            <div className="field-label-row">
              <label htmlFor="inPlanTarget">目标位 ({currencySymbol})</label>
              <button
                type="button"
                className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "target" ? "is-active" : ""}`}
                disabled={planLockedByReplay}
                aria-pressed={!planLockedByReplay && activePlanPickRole === "target"}
                title={
                  planLockedByReplay
                    ? "防前视回放模式下已禁用图上点选与价位编辑"
                    : "点击后在 K 线主图上直接点选目标位（Esc 取消）"
                }
                onClick={() =>
                  setActivePlanPickRole((prev) => (prev === "target" ? null : "target"))
                }
              >
                <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                <span>{!planLockedByReplay && activePlanPickRole === "target" ? "点选中" : "图上点选"}</span>
              </button>
            </div>
            <input
              id="inPlanTarget"
              type="number"
              step="0.01"
              disabled={planLockedByReplay}
              title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
              value={planDraft.target || ""}
              onChange={(e) => {
                if (planLockedByReplay) return;
                const v = Number(e.target.value);
                setPlanDraft((prev) => ({ ...prev, target: Number.isFinite(v) ? v : 0 }));
              }}
            />
          </div>
          <div className="field">
            <label htmlFor="inPlanRisk">单笔风险 ({currencySymbol})</label>
            <input
              id="inPlanRisk"
              type="number"
              step="10"
              disabled={planLockedByReplay}
              title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
              value={planDraft.riskBudget || ""}
              onChange={(e) => {
                if (planLockedByReplay) return;
                const v = Number(e.target.value);
                setPlanDraft((prev) => ({
                  ...prev,
                  riskBudget: Number.isFinite(v) ? v : 0,
                }));
              }}
            />
          </div>
        </div>

        <div className="rr-bar-wrap">
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5 }}>
            <span className="txt-muted">风险回报比 (R-Multiple)</span>
            <span className="tabular" style={{ fontWeight: 620 }}>
              {planMetrics.rMultiple.toFixed(2)}R
            </span>
          </div>
          <div className="rr-bar" aria-hidden="true">
            <div
              className="rr-seg-risk"
              style={{ width: `${planMetrics.riskBarPct.toFixed(1)}%` }}
            />
            <div
              className="rr-seg-reward"
              style={{ width: `${(100 - planMetrics.riskBarPct).toFixed(1)}%` }}
            />
          </div>
        </div>

        <div className="plan-stats">
          <div>
            <div className="plan-stat-lbl">建议股数</div>
            <div className="plan-stat-val">{planMetrics.shares} 股</div>
          </div>
          <div>
            <div className="plan-stat-lbl">名义仓位</div>
            <div className="plan-stat-val">
              {fmtPrice(planMetrics.notional, currencySymbol)}
            </div>
          </div>
          <div>
            <div className="plan-stat-lbl">风险占比</div>
            <div className="plan-stat-val">{planMetrics.riskPct.toFixed(2)}%</div>
          </div>
        </div>

        <div className="plan-sub-group">
          <div className="field">
            <label htmlFor="inHypRule">客观失效条件（禁止主观总分）</label>
            <select
              id="inHypRule"
              value={ruleType}
              onChange={(e) => setRuleType(e.target.value as ObjectiveRuleType)}
            >
              {OBJECTIVE_RULE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="inHypHorizon">观察周期（天）</label>
            <input
              id="inHypHorizon"
              type="number"
              min={1}
              max={365}
              value={horizonDays}
              onChange={(e) => {
                const v = Math.max(1, Math.min(365, Math.trunc(Number(e.target.value) || 30)));
                setHorizonDays(v);
              }}
            />
          </div>

          <div className="field">
            <label htmlFor="inHypThesis">核心投研假设（写入后不可篡改）</label>
            <textarea
              id="inHypThesis"
              className="plan-textarea"
              placeholder={`记录 ${symbol} 的核心驱动逻辑与触发依据…`}
              value={thesisText}
              onChange={(e) => setThesisText(e.target.value)}
            />
          </div>
        </div>

        <div className="plan-actions" style={{ marginTop: 12 }}>
          <button
            type="button"
            className="btn btn-primary"
            disabled={planLockedByReplay}
            title={planLockedByReplay ? "防前视回放模式下已禁用计划编辑与保存" : undefined}
            onClick={handleSavePlan}
          >
            {planLockedByReplay ? "回放模式下锁定计划编辑" : "保存计划"}
          </button>
          <button
            type="button"
            className="btn btn-subtle"
            disabled={replay.replayActive || Boolean(research?.paper_order_locked)}
            onClick={() => {
              if (replay.replayActive || research?.paper_order_locked) return;
              savePlanToStorage(symbol, planDraft);
              showToast(
                `已登记 ${symbol} 本地模拟计划（实盘永久锁闭，前往账本核验）`,
                "neutral",
              );
              openWorkspace("portfolio", { portfolioTab: "books" });
            }}
          >
            {replay.replayActive || research?.paper_order_locked
              ? "回放模式下锁定模拟下单"
              : "模拟下单（实盘永久锁闭）"}
          </button>
          <div style={{ display: "flex", justifyContent: "space-between", paddingTop: 4 }}>
            <button
              type="button"
              className="text-link"
              disabled={hypothesisMutation.isPending}
              onClick={handleFreezeJudgment}
            >
              冻结判断
            </button>
            <button
              type="button"
              className="text-link"
              disabled={hypothesisMutation.isPending}
              onClick={handleRecordHypothesis}
            >
              {hypothesisMutation.isPending ? "写入中…" : "记录投资假设"}
            </button>
          </div>
        </div>
      </div>

      {/* Persisted Immutable Hypotheses from Real SQLite API */}
      <div className="insp-section">
        <div className="insp-kicker">
          已归档不可变假设（{hypotheses.length}）
        </div>
        {hypothesesQuery.isLoading ? (
          <div className="hero-skeleton" style={{ width: "100%", height: 48 }} />
        ) : hypotheses.length > 0 ? (
          hypotheses.slice(0, 6).map((hyp) => (
            <div key={hyp.id} className="hyp-card">
              <div className="hyp-card-head">
                <span
                  className={`delta-pill ${
                    hyp.direction === "BULL"
                      ? "delta-up"
                      : hyp.direction === "BEAR"
                        ? "delta-down"
                        : "delta-neutral"
                  }`}
                >
                  {formatHypDirectionZh(hyp.direction)} · {formatHypStatusZh(hyp.status)}
                </span>
                <span className="txt-muted mono" style={{ fontSize: 10.5 }}>
                  #{hyp.frozen_judgment_hash.slice(0, 8)}
                </span>
              </div>
              <p className="hyp-card-thesis">{hyp.thesis_text}</p>
              <div className="hyp-card-meta">
                <span>
                  {hyp.anchor_price !== null
                    ? `锚定 ${fmtPrice(hyp.anchor_price, currencySymbol)}`
                    : `${hyp.horizon_days}天`}
                </span>
                <span>{hyp.created_at_utc.slice(0, 10)}</span>
              </div>
            </div>
          ))
        ) : (
          <p className="insp-note" style={{ marginTop: 4 }}>
            当前标的尚未写入不可变投资假设，点击上方「冻结判断」或「记录投资假设」留痕。
          </p>
        )}
      </div>
    </>
  );
}
