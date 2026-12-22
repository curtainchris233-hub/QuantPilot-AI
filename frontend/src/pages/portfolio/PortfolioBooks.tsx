import { AlertTriangle, Lock, Upload } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import { type BookSwitcherKey, formatCurrencyValue, formatAttributionZh } from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function PortfolioBooks({
  openSymbol,
  activeBook,
  setActiveBook,
  setCsvModalOpen,
  bookDetailQuery,
  bookDetail,
  booksMap,
  sectorRows,
}: Portfolio["books"]) {
  return (
    <>
      <div className="hero2-toolbar">
        <SegmentedControl<BookSwitcherKey>
          ariaLabel="物理隔离三账本切换"
          value={activeBook}
          onChange={setActiveBook}
          options={[
            {
              value: "local_paper",
              label: `本地模拟盘${
                booksMap?.local_paper
                  ? ` (${formatCurrencyValue(booksMap.local_paper.equity)})`
                  : ""
              }`,
            },
            {
              value: "manual_imported",
              label: `手工账本${
                booksMap?.manual_imported
                  ? ` (${formatCurrencyValue(booksMap.manual_imported.equity)})`
                  : ""
              }`,
            },
            {
              value: "broker_readonly",
              label: "券商只读 · 实盘已锁闭",
            },
          ]}
        />

        <div className="hero2-toolbar-group">
          <span className="status-pill-nowrap status-pill-ok">
            <Lock size={11} strokeWidth={1.9} />
            实盘永久锁闭
          </span>
          <button
            type="button"
            className="btn btn-subtle"
            onClick={() => setCsvModalOpen(true)}
          >
            <Upload size={13} strokeWidth={1.8} />
            CSV 幂等导入
          </button>
        </div>
      </div>

      <section className="surface-card" style={{ marginBottom: 22 }}>
        <div className="kpi-strip-4">
          <div>
            <div className="hero-kpi-lbl">单账本总净值（不跨账本加总）</div>
            <div className="hero-kpi-val">
              {formatCurrencyValue(bookDetail?.equity)}
            </div>
          </div>
          <div>
            <div className="hero-kpi-lbl">可用现金</div>
            <div className="hero-kpi-val">
              {formatCurrencyValue(bookDetail?.cash)}
            </div>
          </div>
          <div>
            <div className="hero-kpi-lbl">持仓市值</div>
            <div className="hero-kpi-val">
              {formatCurrencyValue(bookDetail?.holdings_value)}
            </div>
          </div>
          <div>
            <div className="hero-kpi-lbl">当前持仓与归因</div>
            <div className="hero-kpi-val tabular">
              {bookDetail?.positions.length ?? 0} 笔
            </div>
            <div className="txt-muted" style={{ fontSize: 11.5, marginTop: 3 }}>
              {formatAttributionZh(bookDetail?.attribution_state || "UNATTRIBUTED")}
            </div>
          </div>
        </div>

        {bookDetailQuery.isLoading ? (
          <div className="txt-muted" style={{ padding: "14px 0", fontSize: 12.5 }}>
            正在读取隔离账本持仓与现金明细…
          </div>
        ) : (bookDetail?.positions.length ?? 0) > 0 ? (
          <div className="clean-table-wrap">
            <table className="clean-table">
              <thead>
                <tr>
                  <th>标的</th>
                  <th>行业</th>
                  <th className="num">持仓股数</th>
                  <th className="num">均价</th>
                  <th className="num">参考价</th>
                  <th className="num">市值</th>
                  <th className="num">权重</th>
                  <th>归因状态</th>
                </tr>
              </thead>
              <tbody>
                {bookDetail!.positions.map((pos, idx) => (
                  <tr
                    key={`${pos.symbol}-${pos.account_id ?? idx}`}
                    className="is-clickable"
                    onClick={() => openSymbol(pos.symbol)}
                  >
                    <td>
                      <strong>{pos.symbol}</strong>
                      <div className="txt-muted" style={{ fontSize: 11 }}>
                        {pos.strategy_id}
                      </div>
                    </td>
                    <td className="txt-secondary">{pos.sector || "Unknown"}</td>
                    <td className="num">{pos.quantity.toLocaleString("en-US", { maximumFractionDigits: 4 })}</td>
                    <td className="num">
                      {formatCurrencyValue(pos.avg_entry_price, pos.currency, pos.symbol)}
                    </td>
                    <td className="num">
                      {formatCurrencyValue(pos.mark_price, pos.currency, pos.symbol)}
                    </td>
                    <td className="num" style={{ fontWeight: 580 }}>
                      {formatCurrencyValue(pos.market_value, pos.currency, pos.symbol)}
                    </td>
                    <td className="num">{(pos.weight * 100).toFixed(1)}%</td>
                    <td>
                      <span
                        className={`delta-pill ${
                          pos.attribution_state === "ATTRIBUTED_STRICT"
                            ? "delta-up"
                            : pos.attribution_state === "ATTRIBUTED_DEVIATED"
                              ? "delta-warn"
                              : "delta-neutral"
                        }`}
                      >
                        {formatAttributionZh(pos.attribution_state)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="txt-muted" style={{ padding: "12px 0", fontSize: 12.5 }}>
            {activeBook === "broker_readonly"
              ? "当前只读券商快照账本暂无持仓同步记录 · 所有实盘委托接口已在数据库级永久锁闭。"
              : activeBook === "manual_imported"
                ? "当前手工账本暂无持仓 · 可点击右上角「CSV 幂等导入」安全导入历史成交记录。"
                : "当前本地模拟盘暂无在途持仓 · 可从证券研究「交易计划」发起本地模拟盘记录。"}
          </div>
        )}
      </section>

      {/* 45% Sector Concentration Monitor */}
      <section className="surface-card" style={{ marginBottom: 22 }}>
        <div className="section-head">
          <h3 className="section-title">行业集中度监控</h3>
          <span className="section-meta tabular">
            单行业软阈值 {Math.round((bookDetail?.concentration_threshold ?? 0.45) * 100)}% 刻度
          </span>
        </div>

        {sectorRows.length > 0 ? (
          <>
            {sectorRows.map((row) => (
              <div key={row.sector} style={{ marginBottom: 14 }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                  <span>{row.sector}</span>
                  <span
                    className={`tabular ${row.exceedsThreshold ? "txt-warn" : ""}`}
                    style={{ fontWeight: 600 }}
                  >
                    {row.weightPct.toFixed(1)}%{" "}
                    <span className="txt-muted" style={{ fontWeight: 400 }}>
                      / 阈值 45% · {formatCurrencyValue(row.marketValue)}
                    </span>
                  </span>
                </div>
                <div className="concentration-bar">
                  <div
                    className={`concentration-fill ${row.exceedsThreshold ? "is-warn" : ""}`}
                    style={{ width: `${Math.min(100, row.weightPct)}%` }}
                  />
                  <div
                    className="concentration-tick"
                    style={{ left: "45%" }}
                    title="单行业集中度软阈值 45%"
                  />
                </div>
              </div>
            ))}
            {(bookDetail?.concentration_warnings ?? []).map((w) => (
              <div key={w.sector} className="audit-banner audit-banner-warn">
                <AlertTriangle size={13} style={{ display: "inline", marginRight: 6 }} />
                {w.message}
              </div>
            ))}
          </>
        ) : (
          <div className="txt-muted" style={{ fontSize: 12.5 }}>
            当前账本暂无持仓，导入或记录持仓后自动启用 45% 行业集中度阈值监控。
          </div>
        )}
      </section>
    </>
  );
}
