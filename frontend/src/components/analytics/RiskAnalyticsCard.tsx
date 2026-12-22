import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchBreadthAnalytics, fetchRiskAnalytics } from "@/lib/api/analytics";
import type { Schema } from "@/lib/api/types";

type VolWindow = Pick<Schema<"V2VolatilityWindow">, "window" | "current" | "current_percentile">;
interface CardProps {
  tail?: Pick<Schema<"V2TailRisk">, "confidence" | "var" | "cvar">;
  drawdown?: Pick<Schema<"V2Drawdown">, "max_drawdown" | "ulcer_index">;
  windows?: VolWindow[];
}

const missing = "数据暂缺";
const finite = (n: number | null | undefined): n is number => typeof n === "number" && Number.isFinite(n);
const rate = (n: number | null | undefined) => finite(n) && finite(100 * n) ? `${(100 * n).toFixed(2)}%` : missing;

function ConeRow({ window, current, current_percentile: rank }: VolWindow) {
  const ranked = finite(rank) && rank >= 0 && rank <= 100 && finite(current);
  return (
    <div style={{
      display: "grid", gridTemplateColumns: "42px 60px 1fr 52px", gap: 6, alignItems: "center", minHeight: 26,
    }}>
      <span>{window} 日</span>
      <span style={{ textAlign: "right" }}>{rate(current)}</span>
      {ranked ? (
        <>
          <svg aria-hidden="true" viewBox="0 0 100 6" preserveAspectRatio="none" width="100%" height="6">
            <rect width="100" height="6" rx="3" fill="var(--line-strong)" />
            <rect width={rank} height="6" rx="3" fill="var(--accent)" />
          </svg>
          <span style={{ textAlign: "right" }}>{rank.toFixed(1)}%</span>
        </>
      ) : (
        <span style={{ gridColumn: "3 / -1", textAlign: "right", color: "var(--text-muted)" }}>—</span>
      )}
    </div>
  );
}

export function RiskAnalyticsCard({ tail, drawdown, windows = [] }: CardProps) {
  const confidence = finite(tail?.confidence) ? ` ${Number((tail.confidence * 100).toFixed(2))}%` : "";
  const metrics = [
    [`在险价值 VaR${confidence}`, tail?.var],
    [`尾部平均损失 CVaR${confidence}`, tail?.cvar],
    ["最大回撤", drawdown?.max_drawdown],
    ["溃疡指数", drawdown?.ulcer_index],
  ] as const;
  if (!metrics.some(([, v]) => finite(v)) && !windows.some(w => finite(w.current))) {
    return <p className="insp-note">{missing}</p>;
  }
  return (
    <div style={{ fontVariantNumeric: "tabular-nums", fontSize: 12, color: "var(--text-primary)" }}>
      <dl style={{ display: "grid", gridTemplateColumns: "1fr auto", rowGap: 8, margin: 0 }}>
        {metrics.map(([label, value]) => (
          <div key={label} style={{ display: "contents" }}>
            <dt style={{ color: "var(--text-secondary)" }}>{label}</dt>
            <dd style={{ textAlign: "right", margin: 0, fontWeight: 600 }}>{rate(value)}</dd>
          </div>
        ))}
      </dl>
      <div style={{
        display: "flex", justifyContent: "space-between", borderTop: "1px solid var(--line-hair)",
        paddingTop: 12, marginTop: 12, marginBottom: 4, color: "var(--text-secondary)",
      }}>
        <span>年化波动率</span><span>历史分位</span>
      </div>
      {windows.some(w => finite(w.current))
        ? windows.map(row => <ConeRow key={row.window} {...row} />)
        : <p className="insp-note">{missing}</p>}
    </div>
  );
}

interface PanelProps {
  symbol: string;
  cutoff: string | null;
}

function DailyRisk({ symbol, cutoff }: PanelProps) {
  const body = { symbol, replay_cutoff_utc: cutoff };
  const risk = useQuery({
    queryKey: ["daily-risk", symbol, cutoff],
    queryFn: ({ signal }) => fetchRiskAnalytics(body, signal),
    retry: false,
  });
  const breadth = useQuery({
    queryKey: ["daily-cone", symbol, cutoff],
    queryFn: ({ signal }) => fetchBreadthAnalytics({ ...body, symbols: [symbol] }, signal),
    retry: false,
  });
  if (risk.isPending || breadth.isPending) return <p className="insp-note" role="status">正在读取日线…</p>;
  const security = Object.values(breadth.data?.data.securities ?? {})[0];
  return (
    <RiskAnalyticsCard
      tail={risk.data?.data.tail_risk}
      drawdown={risk.data?.data.drawdown}
      windows={security?.volatility_cone.windows}
    />
  );
}

export function RiskAnalyticsPanel(props: PanelProps) {
  const [expanded, setExpanded] = useState(false);
  return (
    <details className="insp-section" onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary style={{ cursor: "pointer", minHeight: 44, lineHeight: "44px", fontSize: 13, fontWeight: 600 }}>
        日线风险与波动率
      </summary>
      {expanded && <DailyRisk {...props} />}
    </details>
  );
}
