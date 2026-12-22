import { Lock } from "lucide-react";
import { currencySymbolFor, fmtPrice, fmtPct, fmtUtcShort } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

interface SecMetricSpec {
  readonly key: string;
  readonly label: string;
  readonly format: (val: number, cur: string) => string;
  readonly formula: string;
}

function formatBillions(v: number, cur: string): string {
  const abs = Math.abs(v);
  if (abs >= 1e9) return `${cur}${(v / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${cur}${(v / 1e6).toFixed(1)}M`;
  return `${cur}${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

function formatRatioPct(v: number): string {
  const pct = Math.abs(v) <= 2.5 ? v * 100 : v;
  return `${pct.toFixed(2)}%`;
}

const SEC_METRIC_SPECS: ReadonlyArray<SecMetricSpec> = [
  {
    key: "total_revenue",
    label: "营业总收入",
    format: formatBillions,
    formula: "SEC XBRL Revenues / RevenueFromContractWithCustomer（按公告披露时点 PIT 归档）",
  },
  {
    key: "revenue_growth_yoy", // ui-copy-ok
    label: "营收同比增速",
    format: (v) => formatRatioPct(v),
    formula: "(当期营收 - 去年同期营收) / |去年同期营收|，仅取截至回放截点前已披露财报",
  },
  {
    key: "gross_margin",
    label: "毛利率",
    format: (v) => formatRatioPct(v),
    formula: "GrossProfit / TotalRevenue（法定财报原始口径）",
  },
  {
    key: "operating_margin",
    label: "营业利润率",
    format: (v) => formatRatioPct(v),
    formula: "OperatingIncomeLoss / TotalRevenue",
  },
  {
    key: "net_income",
    label: "净利润",
    format: formatBillions,
    formula: "NetIncomeLoss（GAAP 归母净利润）",
  },
  {
    key: "operating_cash_flow",
    label: "经营性现金流",
    format: formatBillions,
    formula: "NetCashProvidedByUsedInOperatingActivities",
  },
  {
    key: "free_cash_flow",
    label: "自由现金流 (FCF)",
    format: formatBillions,
    formula: "经营性现金流 - 资本开支 (CapEx)",
  },
  {
    key: "roe",
    label: "净资产收益率 (ROE)",
    format: (v) => formatRatioPct(v),
    formula: "TTM NetIncome / StockholdersEquity",
  },
  {
    key: "roic",
    label: "投入资本回报率 (ROIC)",
    format: (v) => formatRatioPct(v),
    formula: "NOPAT / InvestedCapital",
  },
  {
    key: "pe_ttm",
    label: "滚动市盈率 (P/E TTM)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "收盘市值 / 过去四季度累计归母净利润",
  },
  {
    key: "ev_ebitda",
    label: "企业价值倍数 (EV/EBITDA)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "EnterpriseValue / EBITDA (TTM)",
  },
  {
    key: "debt_to_equity",
    label: "负债权益比 (D/E)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "TotalDebt / StockholdersEquity",
  },
];

export function FinancialsPanel({
  openSymbol,
  replay,
  symbol,
  openFinKeys,
  research,
  currencySymbol,
  currentInstrumentMeta,
  peerComps,
  toggleFinRow,
}: ResearchWorkspace["financials"]) {
  return (
    <>
      <div className="insp-section">
        <div className="insp-kicker">法定财报 · SEC PIT 事实还原</div>

        {research?.sec_fundamentals?.pit_status === "NON_PIT_BLOCKED" ||
        research?.sec_fundamentals?.pit_status === "POST_CUTOFF_EXCLUDED" ? (
          <div className="ai-locked-state" style={{ padding: "18px 8px" }}>
            <div className="ai-locked-icon" aria-hidden="true">
              <Lock size={17} strokeWidth={1.6} />
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 600 }}>
              防前视屏障已拦截非 PIT 财报
            </div>
            <p className="insp-note" style={{ margin: 0 }}>
              {research.sec_fundamentals.pit_status === "NON_PIT_BLOCKED"
                ? "本地缓存的基本面快照未携带 SEC PIT 公告披露时间戳，回放模式下严格禁止展示以杜绝未来泄露。"
                : "该标的最新财报披露时点晚于当前回放截点，已按 PIT 因果屏障自动屏蔽。"}
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => replay.exitReplay(true)}
            >
              退出回放模式
            </button>
          </div>
        ) : research?.sec_fundamentals?.available && research.sec_fundamentals.metrics ? (
          <>
            <div className="txt-muted" style={{ fontSize: 11.5, marginBottom: 8 }}>
              来源：{research.sec_fundamentals.source_id || "SEC EDGAR"} ·{" "}
              {research.sec_fundamentals.pit_verified ? "PIT 已核验" : "实时参考口径"}
              {research.sec_fundamentals.available_at_utc
                ? ` · 披露 ${research.sec_fundamentals.available_at_utc.slice(0, 10)}`
                : ""}
            </div>

            {SEC_METRIC_SPECS.map((spec) => {
              const rawVal = research.sec_fundamentals.metrics?.[spec.key];
              if (typeof rawVal !== "number" || !Number.isFinite(rawVal)) return null;
              const rowKey = `${symbol}:${spec.key}`;
              const isOpen = openFinKeys.has(rowKey);
              return (
                <div
                  key={spec.key}
                  className={`fin-row ${isOpen ? "is-open" : ""}`}
                  role="button"
                  tabIndex={0}
                  aria-expanded={isOpen}
                  onClick={() => toggleFinRow(rowKey)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      toggleFinRow(rowKey);
                    }
                  }}
                >
                  <div className="fin-row-top">
                    <span className="fin-label">{spec.label}</span>
                    <span className="fin-val">{spec.format(rawVal, currencySymbol)}</span>
                  </div>
                  <div className="fin-formula">
                    <div>
                      <strong>计算口径：</strong>
                      {spec.formula}
                    </div>
                    <div className="txt-muted" style={{ marginTop: 3 }}>
                      数据来源：{research.sec_fundamentals.source_id || "本地 SEC PIT 归档"} · 披露时点{" "}
                      {fmtUtcShort(research.sec_fundamentals.available_at_utc)}
                    </div>
                  </div>
                </div>
              );
            })}

            <div className="txt-muted" style={{ fontSize: 11, marginTop: 8 }}>
              点击任意财务指标行展开 SEC 原始计算口径与披露来源
            </div>
          </>
        ) : (
          <p className="insp-note">
            当前标的（{symbol}）暂无本地 SEC PIT 财报快照。ETF、加密资产或尚未同步 EDGAR 归档的标的保持诚实空态。
          </p>
        )}
      </div>

      <div className="insp-section">
        <div className="insp-kicker">
          同业本地对照
          {currentInstrumentMeta?.sector_zh ? ` · ${currentInstrumentMeta.sector_zh}` : ""}
        </div>
        {peerComps.length > 0 ? (
          <table className="clean-table">
            <thead>
              <tr>
                <th>标的</th>
                <th className="num">收盘价</th>
                <th className="num">涨跌</th>
                <th className="num">RSI14</th>
              </tr>
            </thead>
            <tbody>
              {peerComps.map((peer) => {
                const pCur = currencySymbolFor(
                  peer.market === "CN" ? "CNY" : peer.market === "HK" ? "HKD" : "USD",
                  peer.symbol,
                );
                const chgCls =
                  typeof peer.change_pct !== "number"
                    ? "txt-muted"
                    : peer.change_pct > 0
                      ? "txt-up"
                      : peer.change_pct < 0
                        ? "txt-down"
                        : "txt-muted";
                return (
                  <tr
                    key={peer.symbol}
                    className={`is-clickable ${peer.symbol === symbol ? "is-selected" : ""}`}
                    onClick={() => openSymbol(peer.symbol)}
                  >
                    <td style={{ fontWeight: peer.symbol === symbol ? 620 : 500 }}>
                      {peer.symbol}
                    </td>
                    <td className="num">{fmtPrice(peer.price, pCur)}</td>
                    <td className={`num ${chgCls}`}>{fmtPct(peer.change_pct)}</td>
                    <td className="num txt-muted">
                      {typeof peer.rsi14 === "number" ? peer.rsi14.toFixed(1) : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="insp-note">暂无已缓存的同行业本地标的。</p>
        )}
      </div>
    </>
  );
}
