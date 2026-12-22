import { Lock } from "lucide-react";
import { fmtPrice, fmtUtcShort, regimeTrendZh, regimeVolZh } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function AiResearchPanel({
  replay,
  primaryTf,
  activeQaIdx,
  setActiveQaIdx,
  setDataQualityOpen,
  setActiveEvidencePop,
  aiPrivacyQuery,
  research,
  currencySymbol,
  displayPrice,
  evidenceRefs,
  deterministicQa,
}: ResearchWorkspace["ai"]) {
  return (
    replay.replayActive || research?.ai_research?.fail_closed ? (
      <div className="ai-locked-state">
        <div className="ai-locked-icon" aria-hidden="true">
          <Lock size={18} strokeWidth={1.6} />
        </div>
        <div style={{ fontSize: 14, fontWeight: 600 }}>防前视屏障已拦截 AI 投研</div>
        <p className="insp-note" style={{ margin: 0 }}>
          {research?.ai_research?.disclosure_zh ||
            `当前处于历史回放（截至 ${fmtUtcShort(replay.replayCutoffUtc)}）。为杜绝未来财报与事后观点泄露，AI 证据检索与问答严格 Fail-Closed 闭锁。`}
        </p>
        <button
          type="button"
          className="btn btn-primary"
          style={{ marginTop: 6 }}
          onClick={() => replay.exitReplay(true)}
        >
          退出回放模式
        </button>
      </div>
    ) : (
      <>
        <div className="insp-section">
          <div className="insp-kicker">证据事实（点击 [E] 核验原件）</div>
          <div className="txt-muted" style={{ fontSize: 11, marginBottom: 8 }}>
            {aiPrivacyQuery.data?.data?.ollama_guard?.zero_egress_badge_active ||
            research?.ai_research?.ollama_guard?.zero_egress_badge_active
              ? "本地 Ollama 127.0.0.1:11434 · 零持仓外发"
              : "本地确定性证据链路 · FRED 云端外发已锁闭"}
          </div>

          {evidenceRefs.length > 0 ? (
            <ul className="ai-list">
              {evidenceRefs.map((ref, idx) => (
                <li key={ref.evidence_id}>
                  <span>
                    {ref.category === "MARKET_BAR"
                      ? `已收盘 ${primaryTf} 最新价格 ${fmtPrice(
                          typeof ref.value === "number" ? ref.value : displayPrice,
                          currencySymbol,
                        )}（${ref.source_id}）`
                      : ref.category === "INDICATOR"
                        ? `Wilder 指标核验：RSI14 = ${
                            typeof ref.value === "number" ? ref.value.toFixed(1) : "预热期空值"
                          }（单一数学真源）`
                        : `SEC PIT 财务快照：${ref.derivation}（${ref.source_id}）`}
                  </span>
                  <button
                    type="button"
                    className="cite-pill"
                    onClick={(e) => {
                      setDataQualityOpen(false);
                      setActiveEvidencePop({ ref, anchor: e.currentTarget });
                    }}
                  >
                    [E{idx + 1}]
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="insp-note">当前标的暂无可核验的本地证据索引。</p>
          )}
        </div>

        <div className="insp-section">
          <div className="insp-kicker">结构化投研边界</div>
          <p className="insp-note" style={{ marginTop: 2 }}>
            <strong>客观体制：</strong>
            {regimeTrendZh(research?.regime?.trend)} ·{" "}
            {regimeVolZh(research?.regime?.volatility)}
            {evidenceRefs[0] ? (
              <button
                type="button"
                className="cite-pill"
                onClick={(e) => {
                  setDataQualityOpen(false);
                  setActiveEvidencePop({ ref: evidenceRefs[0], anchor: e.currentTarget });
                }}
              >
                [E1]
              </button>
            ) : null}
          </p>
          <p className="insp-note">
            <strong>规则核验：</strong>
            已评估 {research?.strategy_matches?.length ?? 0} 条确定性规则，当前{" "}
            {(research?.strategy_matches ?? []).filter((m) => m.matched).length} 条满足全部条件。
            {evidenceRefs[1] ? (
              <button
                type="button"
                className="cite-pill"
                onClick={(e) => {
                  setDataQualityOpen(false);
                  setActiveEvidencePop({ ref: evidenceRefs[1], anchor: e.currentTarget });
                }}
              >
                [E2]
              </button>
            ) : null}
          </p>
          <p className="insp-note">
            <strong>事前验尸提醒：</strong>
            单只标的规则命中不代表样本外胜率保证，请配合「计划」页显式止损位与客观失效规则记录假设。
          </p>
        </div>

        <div className="insp-section">
          <div className="insp-kicker">快捷证据核验</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {deterministicQa.map((item, idx) => (
              <button
                key={idx}
                type="button"
                className="qa-chip"
                onClick={() => setActiveQaIdx(idx)}
              >
                {item.q}
              </button>
            ))}
          </div>
          {activeQaIdx !== null && deterministicQa[activeQaIdx] ? (
            <div className="qa-answer-box">
              <span>{deterministicQa[activeQaIdx].a}</span>
              {evidenceRefs[deterministicQa[activeQaIdx].refIdx] ? (
                <button
                  type="button"
                  className="cite-pill"
                  onClick={(e) => {
                    const ref = evidenceRefs[deterministicQa[activeQaIdx].refIdx];
                    if (ref) {
                      setDataQualityOpen(false);
                      setActiveEvidencePop({ ref, anchor: e.currentTarget });
                    }
                  }}
                >
                  [E{deterministicQa[activeQaIdx].refIdx + 1}]
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </>
    )
  );
}
