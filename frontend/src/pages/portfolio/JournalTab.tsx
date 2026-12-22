import { ArrowUpRight, Lock, Plus } from "lucide-react";
import {
  POSTMORTEM_ATTRIBUTION_OPTIONS,
  formatCurrencyValue,
  formatAttributionZh,
  currencyForMarket,
  directionLabelZh,
  hypothesisStatusZh,
} from "./portfolioModel";
import type { Portfolio } from "./usePortfolio";

export function JournalTab({
  navigate,
  openSymbol,
  journalBookFilter,
  setJournalBookFilter,
  setJournalDrafts,
  setPostmortemDrafts,
  setHypModalOpen,
  hypothesesQuery,
  journalQuery,
  journalNoteMutation,
  postmortemMutation,
  hypotheses,
  journalEntries,
  getJournalDraft,
  getPostmortemDraft,
}: Portfolio["journal"]) {
  return (
    <>
      <section className="surface-card" style={{ marginBottom: 24 }}>
        <div className="section-head">
          <div>
            <h2 className="section-title">
              交易复盘日志
              <span className="section-meta tabular">· {journalEntries.length} 条</span>
            </h2>
            <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
              原始决策快照哈希只读冻结 · 事后反思备注独立保存且永不篡改历史判断
            </p>
          </div>

          <div className="hero2-toolbar-group">
            {(
              [
                { id: "all", label: "全部账本" },
                { id: "local_paper", label: "本地模拟盘" },
                { id: "manual_imported", label: "手工账本" },
                { id: "broker_readonly", label: "券商只读" },
              ] as const
            ).map((b) => (
              <button
                key={b.id}
                type="button"
                className={`chip ${journalBookFilter === b.id ? "active" : ""}`}
                onClick={() => setJournalBookFilter(b.id)}
              >
                {b.label}
              </button>
            ))}
          </div>
        </div>

        {journalQuery.isLoading ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            正在加载本地交易复盘日志…
          </div>
        ) : journalEntries.length === 0 ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            暂无交易复盘记录。导入手工 CSV 或在本地模拟盘记录成交后将在此展示不可篡改快照与一键回放入口。
          </div>
        ) : (
          journalEntries.map((entry) => {
            const jd = getJournalDraft(entry);
            const execPrice = entry.filled_avg_price ?? entry.reference_price;
            return (
              <div key={entry.entry_id} className="journal-item">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong>{entry.symbol}</strong>
                    <span
                      className={`delta-pill ${
                        entry.side === "BUY" ? "delta-up" : "delta-down"
                      }`}
                    >
                      {entry.side}
                    </span>
                    <span className="txt-muted tabular" style={{ fontSize: 12 }}>
                      {entry.quantity} 股 @ {formatCurrencyValue(execPrice, entry.currency, entry.symbol)} ·
                      费 {formatCurrencyValue(entry.fee, entry.currency, entry.symbol)} · {entry.book_type}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="delta-pill delta-neutral">
                      {formatAttributionZh(entry.attribution_tag)}
                    </span>
                    <span className="hash-pill" title={`frozen_judgment_hash: ${entry.frozen_judgment_hash}`}>
                      <Lock size={10} strokeWidth={1.8} />
                      {entry.frozen_judgment_hash.slice(0, 10)}
                    </span>
                    <button
                      type="button"
                      className="ghost-btn"
                      onClick={() => navigate(entry.replay_jump_url)}
                    >
                      回放入场 K 线
                      <ArrowUpRight size={12} strokeWidth={1.8} />
                    </button>
                  </div>
                </div>

                <div className="frozen-note">
                  <strong>原始冻结快照（不可篡改）：</strong>
                  入场时间 {entry.entry_bar_timestamp_utc || "—"} · 状态 {entry.status} ·
                  归因 {formatAttributionZh(entry.attribution_tag)}
                </div>

                <div className="journal-edit-grid">
                  <div className="field">
                    <label htmlFor={`jn-reason-${entry.entry_id}`}>事后复盘原因</label>
                    <input
                      id={`jn-reason-${entry.entry_id}`}
                      type="text"
                      placeholder="记录当时触发与事后观察…"
                      value={jd.reason}
                      onChange={(e) =>
                        setJournalDrafts((prev) => ({
                          ...prev,
                          [entry.entry_id]: { ...jd, reason: e.target.value },
                        }))
                      }
                    />
                  </div>
                  <div className="field">
                    <label htmlFor={`jn-dev-${entry.entry_id}`}>计划偏差说明</label>
                    <input
                      id={`jn-dev-${entry.entry_id}`}
                      type="text"
                      placeholder="是否严格按止损/入场执行…"
                      value={jd.deviation}
                      onChange={(e) =>
                        setJournalDrafts((prev) => ({
                          ...prev,
                          [entry.entry_id]: { ...jd, deviation: e.target.value },
                        }))
                      }
                    />
                  </div>
                  <div className="field">
                    <label htmlFor={`jn-next-${entry.entry_id}`}>下一条待验规则</label>
                    <div style={{ display: "flex", gap: 6 }}>
                      <input
                        id={`jn-next-${entry.entry_id}`}
                        style={{ flex: 1 }}
                        type="text"
                        placeholder="沉淀到策略工坊的改进规则…"
                        value={jd.nextRule}
                        onChange={(e) =>
                          setJournalDrafts((prev) => ({
                            ...prev,
                            [entry.entry_id]: { ...jd, nextRule: e.target.value },
                          }))
                        }
                      />
                      <button
                        type="button"
                        className="btn btn-subtle"
                        disabled={journalNoteMutation.isPending}
                        onClick={() =>
                          journalNoteMutation.mutate({
                            entryId: entry.entry_id,
                            reason: jd.reason,
                            deviation: jd.deviation,
                            nextRule: jd.nextRule,
                          })
                        }
                      >
                        保存
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </section>

      {/* 3-Table Investment Hypothesis Ledger */}
      <section className="surface-card">
        <div className="section-head">
          <div>
            <h2 className="section-title">
              三表投资假设台账
              <span className="section-meta tabular">· {hypotheses.length} 条假设</span>
            </h2>
            <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
              核心假设与客观证伪规则物理冻结 · 事后复盘写入独立附表且严格校验哈希不变
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setHypModalOpen(true)}
          >
            <Plus size={13} strokeWidth={1.9} />
            新建客观假设
          </button>
        </div>

        {hypothesesQuery.isLoading ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            正在加载三表投资假设台账…
          </div>
        ) : hypotheses.length === 0 ? (
          <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
            暂无投资假设。点击「新建客观假设」记下带结构化证伪条件的投资判断。
          </div>
        ) : (
          hypotheses.map((hyp) => {
            const st = hypothesisStatusZh(hyp.status);
            const pm = getPostmortemDraft(hyp);
            return (
              <div key={hyp.id} className="journal-item">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 10,
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong>{hyp.symbol}</strong>
                    <span className={`delta-pill ${st.pillClass}`}>{st.label}</span>
                    <span className="txt-muted tabular" style={{ fontSize: 12 }}>
                      {directionLabelZh(hyp.direction)} · 周期 {hyp.horizon_days} 天 · 锚定价{" "}
                      {formatCurrencyValue(hyp.anchor_price, currencyForMarket("US", hyp.symbol), hyp.symbol)}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span className="hash-pill" title={hyp.frozen_judgment_hash}>
                      <Lock size={10} strokeWidth={1.8} />
                      {hyp.frozen_judgment_hash.slice(0, 10)}
                    </span>
                    <button
                      type="button"
                      className="ghost-btn"
                      onClick={() => openSymbol(hyp.symbol)}
                    >
                      研究 →
                    </button>
                  </div>
                </div>

                <div className="frozen-note">
                  <div>
                    <strong>冻结核心假设：</strong>
                    {hyp.thesis_text}
                  </div>
                  <div className="txt-muted" style={{ marginTop: 4, fontSize: 11.5 }}>
                    <strong>客观证伪规则：</strong>
                    {hyp.invalidation_rules
                      .map((r) => `${String(r.type || "RULE")}${r.threshold !== undefined ? ` (${r.threshold})` : ""}`)
                      .join(" · ") || "—"}
                  </div>
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "200px minmax(0, 1fr) auto",
                    gap: 8,
                    marginTop: 10,
                    alignItems: "end",
                  }}
                >
                  <div className="field">
                    <label htmlFor={`pm-attr-${hyp.id}`}>复盘归因标签</label>
                    <select
                      id={`pm-attr-${hyp.id}`}
                      value={pm.attribution}
                      onChange={(e) =>
                        setPostmortemDrafts((prev) => ({
                          ...prev,
                          [hyp.id]: { ...pm, attribution: e.target.value },
                        }))
                      }
                    >
                      {POSTMORTEM_ATTRIBUTION_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor={`pm-note-${hyp.id}`}>事后复盘结论（独立附表）</label>
                    <input
                      id={`pm-note-${hyp.id}`}
                      type="text"
                      placeholder="记录假设兑现或证伪后的客观复盘…"
                      value={pm.note}
                      onChange={(e) =>
                        setPostmortemDrafts((prev) => ({
                          ...prev,
                          [hyp.id]: { ...pm, note: e.target.value },
                        }))
                      }
                    />
                  </div>

                  <button
                    type="button"
                    className="btn btn-subtle"
                    disabled={postmortemMutation.isPending || !pm.note.trim()}
                    onClick={() =>
                      postmortemMutation.mutate({
                        id: hyp.id,
                        noteText: pm.note.trim(),
                        attributionTag: pm.attribution,
                      })
                    }
                  >
                    保存复盘
                  </button>
                </div>
              </div>
            );
          })
        )}
      </section>
    </>
  );
}
