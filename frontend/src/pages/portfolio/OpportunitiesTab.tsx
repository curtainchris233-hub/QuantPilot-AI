import { Lock, Plus, RefreshCw } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import {
  type ScorecardTrackId,
  formatCurrencyValue,
  formatA09StageMeta,
  formatA09ProximityLabel,
  formatScorecardWinRate,
  buildResearchPlanLinkQuery,
  currencyForMarket,
  directionLabelZh,
  hypothesisStatusZh,
} from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function OpportunitiesTab({
  openSymbol,
  a09StageFilter,
  setA09StageFilter,
  scorecardTrack,
  setScorecardTrack,
  setHypModalOpen,
  a09Query,
  hypothesesQuery,
  a09Data,
  allA09Opportunities,
  a09StageCounts,
  filteredA09,
  activeScorecardTrack,
  hypotheses,
  directionalHypotheses,
  neutralHypotheses,
}: Portfolio["opportunities"]) {
  return (
    <>
      <div className="theme-row" style={{ paddingBottom: 12, marginBottom: 8 }} role="group" aria-label="A09 机会阶段筛选">
        {(
          [
            { id: "ALL", label: "全部", count: allA09Opportunities.length },
            { id: "TRIGGERED", label: "已触发 Triggered", count: a09StageCounts.TRIGGERED ?? 0 },
            { id: "NEAR", label: "接近触发 Near", count: a09StageCounts.NEAR ?? 0 },
            { id: "WATCH", label: "观察 Watch", count: a09StageCounts.WATCH ?? 0 },
            { id: "EXPIRED", label: "已过期 Expired", count: a09StageCounts.EXPIRED ?? 0 },
          ] as const
        ).map((st) => (
          <button
            key={st.id}
            type="button"
            className={`chip ${a09StageFilter === st.id ? "active" : ""}`}
            aria-pressed={a09StageFilter === st.id}
            onClick={() => setA09StageFilter(st.id)}
          >
            <span>{st.label}</span>
            <span className="theme-chip-meta tabular">{st.count}</span>
          </button>
        ))}
      </div>

      <section className="surface-card" style={{ padding: "16px 20px", marginBottom: 24 }}>
        <div className="section-head">
          <h2 className="section-title">
            A09 交易机会中心
            <span className="section-meta tabular">
              · {filteredA09.length} 条 · 已扫描 {a09Data?.scanned_symbols.length ?? 0} 标的
            </span>
          </h2>
          <div className="hero2-toolbar-group">
            <span className="section-meta">
              确定性 Wilder ATR 距离 · 已收盘 K 线因果规则 · 无主观拼盘总分
            </span>
            <button
              type="button"
              className="ghost-btn"
              onClick={() => a09Query.refetch()}
              title="刷新 A09 因果扫描"
            >
              <RefreshCw size={12} strokeWidth={1.8} aria-hidden="true" />
              刷新
            </button>
          </div>
        </div>

        <div className="clean-table-wrap">
          <table className="clean-table" aria-label="A09 交易机会台账">
            <thead>
              <tr>
                <th>标的 / 周期</th>
                <th>策略与阶段</th>
                <th>ATR 确定性距离</th>
                <th className="num">入场 / 止损 / 目标 (R:R)</th>
                <th style={{ textAlign: "right" }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {a09Query.isLoading ? (
                <tr>
                  <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 24 }}>
                    正在通过 A09 信号中枢因果扫描本地已收盘行情并计算 Wilder ATR 距离…
                  </td>
                </tr>
              ) : filteredA09.length === 0 ? (
                <tr>
                  <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 24 }}>
                    当前阶段筛选下暂无匹配机会，可切换「全部」或在市场发现补齐本机分区。
                  </td>
                </tr>
              ) : (
                filteredA09.map((item) => {
                  const ccy = currencyForMarket(item.market, item.symbol);
                  const stageMeta = formatA09StageMeta(item.stage);
                  const proxLabel = formatA09ProximityLabel(item);
                  const planQuery = buildResearchPlanLinkQuery(item);
                  return (
                    <tr key={item.opportunity_id}>
                      <td>
                        <div style={{ fontWeight: 620 }}>{item.symbol}</div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          {item.timeframe} · {item.bar_close_utc ? item.bar_close_utc.slice(0, 10) : "最新收盘"}
                        </div>
                      </td>
                      <td style={{ maxWidth: 320 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <span style={{ fontWeight: 560 }}>{item.strategy_title}</span>
                          <span className={`status-pill-nowrap ${stageMeta.pillClass}`} style={{ fontSize: 10.5, padding: "1px 7px" }}>
                            {stageMeta.label}
                          </span>
                        </div>
                        <div
                          className="txt-muted"
                          style={{
                            fontSize: 11.5,
                            marginTop: 2,
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                          title={item.rule_summary_zh}
                        >
                          {item.expiry_reason ? `过期原因：${item.expiry_reason} · ` : ""}
                          {item.rule_summary_zh}
                        </div>
                      </td>
                      <td className="tabular">
                        <div
                          className={
                            item.stage === "TRIGGERED"
                              ? "txt-up"
                              : item.stage === "NEAR"
                                ? "txt-warn"
                                : item.stage === "EXPIRED"
                                  ? "txt-down"
                                  : "txt-secondary"
                          }
                          style={{ fontWeight: 580, fontSize: 12.5 }}
                        >
                          {proxLabel}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          {typeof item.close_price === "number"
                            ? `收 ${formatCurrencyValue(item.close_price, ccy, item.symbol)}`
                            : "—"}
                          {typeof item.atr_14 === "number"
                            ? ` · ATR ${formatCurrencyValue(item.atr_14, ccy, item.symbol)}`
                            : ""}
                        </div>
                      </td>
                      <td className="num tabular">
                        <div className="a09-plan-lines">
                          <span style={{ fontWeight: 580 }}>
                            入 {formatCurrencyValue(item.entry_price, ccy, item.symbol)}
                            {typeof item.risk_reward_ratio === "number"
                              ? ` · ${item.risk_reward_ratio.toFixed(1)}R`
                              : ""}
                          </span>
                          <span className="a09-plan-sub">
                            损 {formatCurrencyValue(item.stop_loss_price, ccy, item.symbol)} / 盈{" "}
                            {formatCurrencyValue(item.take_profit_price, ccy, item.symbol)}
                          </span>
                        </div>
                      </td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        <button
                          type="button"
                          className="ghost-btn"
                          onClick={() => openSymbol(item.symbol, planQuery)}
                        >
                          研究与计划线 →
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Dual-Track Scorecard (v2 Multi-Horizon vs Read-Only v1 Legacy 12-Bar) & Frozen Hypotheses */}
      <section className="surface-card" style={{ padding: "16px 20px" }}>
        <div className="section-head">
          <div>
            <h2 className="section-title">
              双轨记分卡与冻结判断
              <span className="section-meta tabular">
                · 方向判断 {directionalHypotheses.length} · 中性观察 {neutralHypotheses.length}
              </span>
            </h2>
          </div>
          <div className="hero2-toolbar-group">
            <SegmentedControl<ScorecardTrackId>
              ariaLabel="双轨记分卡轨道切换"
              value={scorecardTrack}
              onChange={setScorecardTrack}
              options={[
                { value: "v2_multi_h", label: "v2 多周期因果" },
                { value: "v1_legacy_12bar", label: "v1 历史归档（只读）" },
              ]}
            />
            <button
              type="button"
              className="btn btn-subtle"
              onClick={() => setHypModalOpen(true)}
            >
              <Plus size={13} strokeWidth={1.8} />
              记下当前判断
            </button>
          </div>
        </div>

        {activeScorecardTrack ? (
          <>
            <div className="scorecard-track-strip" aria-label="当前记分卡轨道统计">
              <div className="scorecard-track-cell">
                <div className="hero-kpi-lbl">统计轨道</div>
                <div className="scorecard-track-val" style={{ fontSize: 13.5 }}>
                  {activeScorecardTrack.label_zh}
                </div>
                <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                  {activeScorecardTrack.read_only ? "历史只读归档 · 禁止混算" : "严格归因前向样本"}
                </div>
              </div>
              <div className="scorecard-track-cell">
                <div className="hero-kpi-lbl">已成熟样本数</div>
                <div className="scorecard-track-val tabular">
                  {activeScorecardTrack.sample_count} 笔
                </div>
                <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
                  胜率公开门槛 ≥ {activeScorecardTrack.min_sample_threshold} 笔
                </div>
              </div>
              <div className="scorecard-track-cell">
                <div className="hero-kpi-lbl">客观胜率</div>
                <div
                  className={`scorecard-track-val tabular ${
                    activeScorecardTrack.sample_sufficient ? "" : "txt-muted"
                  }`}
                >
                  {formatScorecardWinRate(
                    activeScorecardTrack.sample_count,
                    activeScorecardTrack.win_rate_pct,
                    activeScorecardTrack.min_sample_threshold,
                  )}
                </div>
                <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                  {activeScorecardTrack.sample_sufficient ? "满足最小样本门槛" : "严禁小样本伪造胜率"}
                </div>
              </div>
              <div className="scorecard-track-cell">
                <div className="hero-kpi-lbl">平均净收益</div>
                <div
                  className={`scorecard-track-val tabular ${
                    typeof activeScorecardTrack.avg_net_return_pct === "number"
                      ? activeScorecardTrack.avg_net_return_pct >= 0
                        ? "txt-up"
                        : "txt-down"
                      : "txt-muted"
                  }`}
                >
                  {typeof activeScorecardTrack.avg_net_return_pct === "number"
                    ? `${activeScorecardTrack.avg_net_return_pct > 0 ? "+" : ""}${activeScorecardTrack.avg_net_return_pct.toFixed(2)}%`
                    : "—"}
                </div>
                <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                  已扣除真实撮合摩擦
                </div>
              </div>
            </div>

            <div className="scorecard-horizons-row">
              {activeScorecardTrack.horizons.map((hz) => (
                <span key={hz.horizon_label} className="scorecard-horizon-chip tabular">
                  <strong>{hz.horizon_label}</strong>
                  <span className="txt-muted">N={hz.sample_count}</span>
                  <span>
                    {formatScorecardWinRate(
                      hz.sample_count,
                      hz.win_rate_pct,
                      activeScorecardTrack.min_sample_threshold,
                    )}
                  </span>
                </span>
              ))}
              <span className="txt-muted" style={{ fontSize: 11.5, marginLeft: "auto" }}>
                {activeScorecardTrack.disclosure_zh}
              </span>
            </div>
          </>
        ) : null}

        <div className="clean-table-wrap">
          <table className="clean-table">
            <thead>
              <tr>
                <th>记录日期</th>
                <th>标的</th>
                <th>方向</th>
                <th className="num">锚定价</th>
                <th>验证窗口 / 核查</th>
                <th>冻结哈希</th>
                <th>状态</th>
                <th style={{ textAlign: "right" }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {hypothesesQuery.isLoading ? (
                <tr>
                  <td colSpan={8} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                    正在读取本机冻结判断记分卡…
                  </td>
                </tr>
              ) : hypotheses.length === 0 ? (
                <tr>
                  <td colSpan={8} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                    暂无已冻结方向判断。可点击右上角「记下当前判断」建立不可篡改的客观假设快照。
                  </td>
                </tr>
              ) : (
                [...directionalHypotheses, ...neutralHypotheses].map((hyp) => {
                  const st = hypothesisStatusZh(hyp.status);
                  const lastRun = hyp.check_runs[0];
                  return (
                    <tr key={hyp.id}>
                      <td className="tabular txt-muted">{hyp.created_at_utc.slice(0, 10)}</td>
                      <td style={{ fontWeight: 600 }}>{hyp.symbol}</td>
                      <td>
                        <span
                          className={`delta-pill ${
                            hyp.direction === "BULL"
                              ? "delta-up"
                              : hyp.direction === "BEAR"
                                ? "delta-down"
                                : "delta-neutral"
                          }`}
                        >
                          {directionLabelZh(hyp.direction)}
                        </span>
                      </td>
                      <td className="num">
                        {formatCurrencyValue(hyp.anchor_price, currencyForMarket("US", hyp.symbol), hyp.symbol)}
                      </td>
                      <td className="txt-secondary tabular" style={{ fontSize: 12 }}>
                        {hyp.horizon_days} 天 · {hyp.check_runs.length} 次核查
                        {lastRun ? ` (${lastRun.outcome})` : ""}
                      </td>
                      <td>
                        <span className="hash-pill" title={hyp.frozen_judgment_hash}>
                          <Lock size={10} strokeWidth={1.8} />
                          {hyp.frozen_judgment_hash.slice(0, 10)}
                        </span>
                      </td>
                      <td>
                        <span className={`delta-pill ${st.pillClass}`}>{st.label}</span>
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="ghost-btn"
                          onClick={() => openSymbol(hyp.symbol)}
                        >
                          研究 →
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
