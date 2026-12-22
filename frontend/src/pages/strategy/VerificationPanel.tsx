import { FlaskConical, Lock, ShieldCheck } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import { fmtSignedPct, fmtNum } from "./strategyComparison";
import { formatTwelveStageStatusZh } from "./strategyVerification";
import type { StrategyStudio } from "./useStrategyStudio";

export function VerificationPanel({
  draft,
  twelveStageMode,
  setTwelveStageMode,
  twelveStageError,
  twelveStagePendingPersist,
  latestTwelveStageQuery,
  twelveStageMutation,
  activeTwelveStageReport,
  activeTwelveStageBadge,
}: StrategyStudio["verification"]) {
  return (
    <div
      id="twelve-stage-panel"
      className="twelve-stage-section"
      aria-label="12 阶段科学验证面板"
    >
      <div className="twelve-stage-header">
        <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>
          <div className="twelve-stage-title-row">
            <h3
              className="section-title"
              style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}
            >
              <ShieldCheck size={14} strokeWidth={1.8} aria-hidden="true" />
              12 阶段科学验证 (S1–S12)
            </h3>
            <span
              className={`status-pill-nowrap ${activeTwelveStageBadge.pillClass} tabular`}
            >
              {activeTwelveStageBadge.label}
            </span>
          </div>
          <span className="section-meta" style={{ display: "block" }}>
            统一真实撮合成本口径 · S1–S10 核心门禁 · 一次性拆封保留集防污染锁
          </span>
        </div>
        <span className="diff-tag diff-tag-muted tabular">
          {activeTwelveStageBadge.sealTag}
        </span>
      </div>

      <div className="twelve-stage-controls">
        <SegmentedControl<"universe" | "single_symbol">
          ariaLabel="12 阶段验证标的模式"
          value={twelveStageMode}
          onChange={setTwelveStageMode}
          options={[
            { value: "universe", label: "21 股组合池" },
            {
              value: "single_symbol",
              label: `当前单股 ${draft.symbol.trim().toUpperCase() || "NVDA"}`,
            },
          ]}
        />
        <div className="twelve-stage-actions">
          <button
            type="button"
            className="btn btn-subtle"
            disabled={twelveStageMutation.isPending}
            onClick={() => twelveStageMutation.mutate(false)}
          >
            <FlaskConical size={13} strokeWidth={1.8} aria-hidden="true" />
            {twelveStageMutation.isPending && twelveStagePendingPersist === false
              ? "预演验证中…"
              : "预演验证 (不拆封)"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={twelveStageMutation.isPending}
            onClick={() => twelveStageMutation.mutate(true)}
          >
            <Lock size={13} strokeWidth={1.8} aria-hidden="true" />
            {twelveStageMutation.isPending && twelveStagePendingPersist === true
              ? "密封入库中…"
              : "正式密封验证并入库"}
          </button>
        </div>
      </div>

      {twelveStageError ? (
        <div
          className="audit-banner audit-banner-err"
          role="alert"
          style={{ marginTop: 0, marginBottom: 12 }}
        >
          {twelveStageError}
        </div>
      ) : null}

      {twelveStageMutation.isPending ? (
        <div className="plateau-placeholder" role="status">
          正在本机 Parquet 闭合 K 线上运行{" "}
          {twelveStageMode === "universe"
            ? "21 股组合池等权"
            : `单股 ${draft.symbol.trim().toUpperCase() || "NVDA"}`}{" "}
          12 阶段因果审计（零前视翻转、WFO 滚动、1×/2×/3× 成本压力、DSR / CSCV PBO、块重采样蒙特卡洛）…
        </div>
      ) : activeTwelveStageReport ? (
        <>
          <div
            className={`twelve-stage-verdict-banner ${
              activeTwelveStageReport.overall_status === "HOLDOUT_CONTAMINATED"
                ? "is-err"
                : activeTwelveStageReport.core_10_passed
                  ? "is-ok"
                  : "is-neutral"
            }`}
            role="status"
          >
            <div style={{ fontWeight: 560 }}>
              {activeTwelveStageReport.recommendation_zh ||
                "已完成本轮 12 阶段科学验证，请逐项核查 S1–S12 证据明细。"}
            </div>
            <div className="twelve-stage-verdict-meta tabular">
              <span>
                范围：{activeTwelveStageReport.symbol_or_universe} (
                {activeTwelveStageReport.timeframe})
                {activeTwelveStageReport.symbols_evaluated.length > 0
                  ? ` · ${activeTwelveStageReport.symbols_evaluated.length} 标的`
                  : ""}
              </span>
              <span>
                {activeTwelveStageReport.persisted &&
                typeof activeTwelveStageReport.report_id === "number"
                  ? `台账报告 #${activeTwelveStageReport.report_id} · 已密封`
                  : "预演结果（未写入 SQLite，不消耗拆封次数）"}
              </span>
            </div>
          </div>

          <div className="twelve-stage-kpi-strip" aria-label="12 阶段核心量化指标摘要">
            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">通过阶数</div>
              <div className="twelve-stage-kpi-val tabular">
                {activeTwelveStageReport.passed_stages_count} /{" "}
                {activeTwelveStageReport.total_stages}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                累计试验 N_trials = {activeTwelveStageReport.cumulative_trials_used}
              </div>
            </div>

            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">综合净 OOS Sharpe</div>
              <div className="twelve-stage-kpi-val tabular">
                {fmtNum(activeTwelveStageReport.oos_sharpe, 2)}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                IS {fmtNum(activeTwelveStageReport.is_sharpe, 2)} · OOS{" "}
                {activeTwelveStageReport.oos_trades_n} 笔
              </div>
            </div>

            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">2× 摩擦净收益</div>
              <div
                className={`twelve-stage-kpi-val tabular ${
                  typeof activeTwelveStageReport.stress_2x_return_pct === "number"
                    ? activeTwelveStageReport.stress_2x_return_pct >= 0
                      ? "txt-up"
                      : "txt-down"
                    : ""
                }`}
              >
                {fmtSignedPct(activeTwelveStageReport.stress_2x_return_pct, 1)}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                1× {fmtSignedPct(activeTwelveStageReport.stress_1x_return_pct, 1)} · 3×{" "}
                {fmtSignedPct(activeTwelveStageReport.stress_3x_return_pct, 1)}
              </div>
            </div>

            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">DSR 去偏夏普</div>
              <div className="twelve-stage-kpi-val tabular">
                {typeof activeTwelveStageReport.dsr_pct === "number"
                  ? `${activeTwelveStageReport.dsr_pct.toFixed(1)}%`
                  : "—"}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                多重检验校正置信度
              </div>
            </div>

            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">CSCV PBO 过拟合概率</div>
              <div
                className={`twelve-stage-kpi-val tabular ${
                  typeof activeTwelveStageReport.pbo === "number"
                    ? activeTwelveStageReport.pbo > 0.6
                      ? "txt-down"
                      : activeTwelveStageReport.pbo <= 0.4
                        ? "txt-up"
                        : ""
                    : ""
                }`}
              >
                {typeof activeTwelveStageReport.pbo === "number"
                  ? `${(activeTwelveStageReport.pbo * 100).toFixed(1)}%`
                  : "—"}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                红线 ≤ 60.0%
                {typeof activeTwelveStageReport.pbo === "number"
                  ? ` · 原值 ${activeTwelveStageReport.pbo.toFixed(2)}`
                  : ""}
              </div>
            </div>

            <div className="twelve-stage-kpi-cell">
              <div className="hero-kpi-lbl">MC P95 最大回撤</div>
              <div
                className={`twelve-stage-kpi-val tabular ${
                  typeof activeTwelveStageReport.mc_p95_max_dd_pct === "number"
                    ? "txt-down"
                    : ""
                }`}
              >
                {typeof activeTwelveStageReport.mc_p95_max_dd_pct === "number"
                  ? `-${Math.abs(activeTwelveStageReport.mc_p95_max_dd_pct).toFixed(1)}%`
                  : "—"}
              </div>
              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                总成交 {activeTwelveStageReport.total_trades_n} 笔 · WFO{" "}
                {activeTwelveStageReport.wf_folds_passed}/
                {activeTwelveStageReport.wf_folds_total} 折
              </div>
            </div>
          </div>

          <div
            className="twelve-stage-grid"
            role="list"
            aria-label="S1 至 S12 阶梯证据列表"
          >
            {activeTwelveStageReport.stages.map((stage) => {
              const stMeta = formatTwelveStageStatusZh(stage.status);
              return (
                <div
                  key={`stage-${stage.stage_num}-${stage.key}`}
                  className="twelve-stage-card"
                  role="listitem"
                >
                  <div className="twelve-stage-card-head">
                    <div className="twelve-stage-card-title">
                      <span className="twelve-stage-num mono">S{stage.stage_num}</span>
                      <span className="twelve-stage-name" title={stage.name_zh}>
                        {stage.name_zh}
                      </span>
                    </div>
                    <span className={`status-pill-nowrap ${stMeta.pillClass}`}>
                      {stMeta.label}
                    </span>
                  </div>
                  <p className="twelve-stage-summary">{stage.summary_zh}</p>
                </div>
              );
            })}
          </div>

          <div className="twelve-stage-provenance">
            <div className="twelve-stage-prov-hashes">
              <span
                className="hash-pill"
                title={activeTwelveStageReport.execution_model_version}
              >
                撮合 {activeTwelveStageReport.execution_model_version}
              </span>
              <span className="hash-pill" title={activeTwelveStageReport.dataset_sha256}>
                数据 #{(activeTwelveStageReport.dataset_sha256 || "—").slice(0, 10)}
              </span>
              <span
                className="hash-pill"
                title={activeTwelveStageReport.indicator_manifest_hash}
              >
                指标 #
                {(activeTwelveStageReport.indicator_manifest_hash || "—").slice(0, 10)}
              </span>
              <span className="txt-muted tabular" style={{ fontSize: 11 }}>
                {activeTwelveStageReport.as_of_utc.slice(0, 19).replace("T", " ")} UTC
              </span>
            </div>
            <p className="twelve-stage-disclosure">
              不可绕过门禁声明：S11 前向影子盘验证（≥14 交易日且 ≥10 笔严格 FORWARD
              归因成交）与 S12 实盘资金准入闸门（数据库级永久锁定{" "}
              <code className="mono">live_execution_locked_off=1</code>
              ）均不可跳过或人工覆写。
            </p>
          </div>
        </>
      ) : (
        <div className="plateau-placeholder">
          {latestTwelveStageQuery.isLoading
            ? "正在读取该策略最新的密封 12 阶段验证台账…"
            : "当前策略尚无已密封入库的 12 阶段验证报告。可先点击「预演验证 (不拆封)」快速体检，确认后再点击「正式密封验证并入库」同步更新五维对比库。"}
        </div>
      )}
    </div>
  );
}
