import { ShieldCheck, X } from "lucide-react";
import { SAMPLE_MANUAL_CSV } from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function CsvImportDialog({
  setCsvModalOpen,
  csvText,
  setCsvText,
  csvCurrency,
  setCsvCurrency,
  csvInitialCash,
  setCsvInitialCash,
  csvMutation,
}: Portfolio["csv"]) {
  return (
    <div
      className="modal-overlay is-open"
      role="dialog"
      aria-modal="true"
      aria-label="手工账本 CSV 幂等导入"
      onClick={(e) => {
        if (e.target === e.currentTarget) setCsvModalOpen(false);
      }}
    >
      <div className="modal-dialog hero2-modal-wide">
        <div className="section-head" style={{ marginBottom: 12 }}>
          <div>
            <h2 className="sheet-title">手工账本 CSV 幂等导入</h2>
            <p className="sheet-subtitle">
              严格写入手工导入账本 · 按成交明细 SHA-256 去重 · 绝不混入本地模拟盘
            </p>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="关闭导入弹窗"
            onClick={() => setCsvModalOpen(false)}
          >
            <X size={16} strokeWidth={1.6} />
          </button>
        </div>

        <div className="field-grid" style={{ marginBottom: 12 }}>
          <div className="field">
            <label htmlFor="csv-ccy">默认币种</label>
            <select
              id="csv-ccy"
              value={csvCurrency}
              onChange={(e) => setCsvCurrency(e.target.value)}
            >
              <option value="USD">USD ($)</option>
              <option value="HKD">HKD (HK$)</option>
              <option value="CNY">CNY (¥)</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="csv-cash">初始现金基数（可选）</label>
            <input
              id="csv-cash"
              type="number"
              min={0}
              value={csvInitialCash}
              onChange={(e) => setCsvInitialCash(e.target.value)}
            />
          </div>
        </div>

        <div className="field" style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <label htmlFor="csv-content">成交 CSV 内容</label>
            <button
              type="button"
              className="ghost-btn"
              onClick={() => setCsvText(SAMPLE_MANUAL_CSV)}
            >
              填充示例 CSV
            </button>
          </div>
          <textarea
            id="csv-content"
            className="csv-textarea"
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
          />
        </div>

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
          <span className="txt-muted" style={{ fontSize: 11.5 }}>
            重复提交相同 CSV 将自动幂等拦截（0 条重复写入）
          </span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={csvMutation.isPending || !csvText.trim()}
            onClick={() => csvMutation.mutate()}
          >
            {csvMutation.isPending ? "导入核算中…" : "提交幂等导入"}
          </button>
        </div>

        {csvMutation.data ? (
          <div className="audit-banner audit-banner-ok" style={{ marginTop: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
              <ShieldCheck size={14} strokeWidth={1.8} />
              <span>
                处理 {csvMutation.data.data.total_processed} 行 · 新增入账{" "}
                {csvMutation.data.data.imported_count} 笔 · 幂等去重{" "}
                {csvMutation.data.data.deduped_count} 笔
              </span>
            </div>
            {csvMutation.data.data.errors.length > 0 ? (
              <ul className="audit-issue-list">
                {csvMutation.data.data.errors.map((errItem) => (
                  <li key={errItem.row}>
                    第 {errItem.row} 行：{errItem.message}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
