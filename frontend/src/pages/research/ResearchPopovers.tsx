import { fmtUtcShort, formatDataQualityEnumZh } from "./researchLabels";
import { OriginAwarePopover } from "./OriginAwarePopover";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ResearchPopovers({
  openWorkspace,
  dataQualityOpen,
  setDataQualityOpen,
  dataQualityBtnRef,
  activeEvidencePop,
  setActiveEvidencePop,
  research,
}: ResearchWorkspace["popovers"]) {
  return (
    <>
      <OriginAwarePopover
        open={dataQualityOpen}
        anchorEl={dataQualityBtnRef.current}
        ariaLabel="数据源精度与预留专业接口"
        onClose={() => setDataQualityOpen(false)}
      >
        <div className="pop-section">
          <div className="pop-title">当前行情源 · Tier 0 免费本地通道</div>
          <div style={{ fontSize: 12.5, fontWeight: 600 }}>
            {research?.data_quality?.active_tier_label || "IEX / K 线代理"} ·{" "}
            {research?.data_quality?.source_id || "本地行情归档"}
          </div>
          <div className="pop-kv-row" style={{ marginTop: 6 }}>
            <span className="pop-kv-key">市场覆盖</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("tape", research?.data_quality?.tape_scope)}
            </span>
          </div>
          <div className="pop-kv-row">
            <span className="pop-kv-key">延迟级别</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("latency", research?.data_quality?.latency_class)}
            </span>
          </div>
          <div className="pop-kv-row">
            <span className="pop-kv-key">订单流精度</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("orderflow", research?.data_quality?.orderflow_fidelity)}
            </span>
          </div>
          <p className="insp-note" style={{ fontSize: 11.5, marginTop: 6 }}>
            {research?.data_quality?.volume_profile_disclosure ||
              "严格仅使用已收盘 K 线；VPOC 为基于 OHLCV 柱内估算，非交易所逐笔 L2 订单簿。"}
          </p>
        </div>

        <div className="pop-section">
          <div className="pop-title">Tier 1 专业通道（契约已预留 · $0/月）</div>
          {(research?.data_quality?.prewired_tier1_slots ?? []).length > 0 ? (
            research!.data_quality.prewired_tier1_slots.map((slot) => (
              <div key={slot.provider_id} className="pop-kv-row">
                <span className="pop-kv-key" style={{ color: "var(--text-primary)" }}>
                  {slot.display_name}
                </span>
                <span className="txt-muted" style={{ fontSize: 11 }}>
                  暂未购买
                </span>
              </div>
            ))
          ) : (
            <div className="txt-muted" style={{ fontSize: 11.5 }}>
              SIP 实时盘口、OPRA 期权逐笔与 L2 订单簿契约已预留。
            </div>
          )}
        </div>

        <div className="pop-section" style={{ paddingTop: 8 }}>
          <button
            type="button"
            className="text-link"
            style={{ paddingLeft: 0 }}
            onClick={() => {
              setDataQualityOpen(false);
              openWorkspace("settings");
            }}
          >
            查看完整数据源与契约 →
          </button>
        </div>
      </OriginAwarePopover>

      {/* Origin-Aware Popover 2: Clickable [E1] SEC & Market Evidence Citation */}
      <OriginAwarePopover
        open={Boolean(activeEvidencePop)}
        anchorEl={activeEvidencePop?.anchor ?? null}
        ariaLabel="客观证据原件核验"
        onClose={() => setActiveEvidencePop(null)}
      >
        {activeEvidencePop ? (
          <div className="pop-section">
            <div className="pop-title">
              证据核验 · {activeEvidencePop.ref.source_tier}
            </div>
            <div style={{ fontSize: 13, fontWeight: 600 }}>
              {activeEvidencePop.ref.evidence_id}
            </div>
            <div className="pop-kv-row" style={{ marginTop: 6 }}>
              <span className="pop-kv-key">来源通道</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.source_id}</span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">口径分类</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.venue_scope}</span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">因果可用时点</span>
              <span className="pop-kv-val">
                {fmtUtcShort(activeEvidencePop.ref.available_at_utc)}
              </span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">PIT 核验</span>
              <span className="pop-kv-val">
                {activeEvidencePop.ref.pit_verified ? "已验证" : "未验证"}
              </span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">版权约束</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.copyright_class}</span>
            </div>
            {activeEvidencePop.ref.local_snapshot_sha256 ? (
              <div className="pop-hash">
                SHA-256: {activeEvidencePop.ref.local_snapshot_sha256}
              </div>
            ) : null}
          </div>
        ) : null}
      </OriginAwarePopover>
    </>
  );
}
