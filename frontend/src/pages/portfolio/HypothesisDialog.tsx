import { X } from "lucide-react";
import { INVALIDATION_RULE_OPTIONS } from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function HypothesisDialog({
  setHypModalOpen,
  newHypSymbol,
  setNewHypSymbol,
  newHypDir,
  setNewHypDir,
  newHypThesis,
  setNewHypThesis,
  newHypRuleType,
  setNewHypRuleType,
  newHypThreshold,
  setNewHypThreshold,
  newHypAnchor,
  setNewHypAnchor,
  newHypHorizon,
  setNewHypHorizon,
  createHypMutation,
}: Portfolio["hypothesis"]) {
  return (
    <div
      className="modal-overlay is-open"
      role="dialog"
      aria-modal="true"
      aria-label="新建客观投资假设"
      onClick={(e) => {
        if (e.target === e.currentTarget) setHypModalOpen(false);
      }}
    >
      <div className="modal-dialog">
        <div className="section-head" style={{ marginBottom: 14 }}>
          <div>
            <h2 className="sheet-title">记下客观投资假设</h2>
            <p className="sheet-subtitle">
              提交后立即生成 SHA-256 冻结哈希 · 仅接受客观价格/结构/财报证伪条件
            </p>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="关闭新建假设弹窗"
            onClick={() => setHypModalOpen(false)}
          >
            <X size={16} strokeWidth={1.6} />
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="field-grid">
            <div className="field">
              <label htmlFor="hyp-sym">标的</label>
              <input
                id="hyp-sym"
                type="text"
                value={newHypSymbol}
                onChange={(e) => setNewHypSymbol(e.target.value.toUpperCase())}
              />
            </div>
            <div className="field">
              <label htmlFor="hyp-dir">方向判断</label>
              <select
                id="hyp-dir"
                value={newHypDir}
                onChange={(e) => setNewHypDir(e.target.value as "BULL" | "BEAR" | "WATCH")}
              >
                <option value="BULL">看多 (BULL)</option>
                <option value="BEAR">看空 (BEAR)</option>
                <option value="WATCH">中性观察 (WATCH)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="hyp-anchor">锚定参考价</label>
              <input
                id="hyp-anchor"
                type="number"
                step={0.1}
                value={newHypAnchor}
                onChange={(e) => setNewHypAnchor(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="hyp-horizon">验证窗口（自然日）</label>
              <input
                id="hyp-horizon"
                type="number"
                min={1}
                max={365}
                value={newHypHorizon}
                onChange={(e) => setNewHypHorizon(e.target.value)}
              />
            </div>
          </div>

          <div className="field">
            <label htmlFor="hyp-thesis">核心研究论点（提交后只读冻结）</label>
            <textarea
              id="hyp-thesis"
              rows={3}
              placeholder="例如：上行常态体制下站稳 Wilder EMA20，放量突破前 20 日结构高点…"
              value={newHypThesis}
              onChange={(e) => setNewHypThesis(e.target.value)}
            />
          </div>

          <div className="field-grid">
            <div className="field">
              <label htmlFor="hyp-rule">客观证伪规则类型</label>
              <select
                id="hyp-rule"
                value={newHypRuleType}
                onChange={(e) => setNewHypRuleType(e.target.value)}
              >
                {INVALIDATION_RULE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            {INVALIDATION_RULE_OPTIONS.find((r) => r.value === newHypRuleType)?.needsThreshold ? (
              <div className="field">
                <label htmlFor="hyp-threshold">证伪数值阈值</label>
                <input
                  id="hyp-threshold"
                  type="number"
                  step={0.1}
                  value={newHypThreshold}
                  onChange={(e) => setNewHypThreshold(e.target.value)}
                />
              </div>
            ) : null}
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
            <button type="button" className="btn btn-subtle" onClick={() => setHypModalOpen(false)}>
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={createHypMutation.isPending || !newHypThesis.trim() || !newHypSymbol.trim()}
              onClick={() => createHypMutation.mutate()}
            >
              {createHypMutation.isPending ? "写入冻结中…" : "记下并冻结哈希"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
