import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchDataHealth,
  fetchDataHealthSummary,
  type V2DataHealthSummaryResponse,
  type V2DatasetHealth,
} from "@/lib/dataHealth";
import { type ApiResult } from "@/lib/apiV2";

const STATES = {
  ok: { label: "已更新", dot: "ok" },
  stale: { label: "滞后", dot: "warn" },
  missing: { label: "缺失", dot: "muted" },
  computing: { label: "处理中", dot: "accent" },
  error: { label: "失败", dot: "err" },
} as const satisfies Record<V2DatasetHealth["status"], { label: string; dot: string }>;

export function DataHealthTable({ datasets }: { datasets: V2DatasetHealth[] }) {
  return (
    <table className="clean-table tabular" aria-label="本地数据更新明细" style={{ tableLayout: "fixed" }}>
      <thead>
        <tr>
          <th scope="col">数据集</th>
          <th scope="col" style={{ width: "39%" }}>最新 / 应有</th>
          <th scope="col" style={{ textAlign: "right", width: 82 }}>状态</th>
        </tr>
      </thead>
      {datasets.map((item) => {
        const state = STATES[item.status];
        return (
          <tbody key={item.dataset_id}>
            <tr>
              <th scope="row" style={{ whiteSpace: "normal", fontSize: 12, color: "var(--text-primary)", border: 0 }}>
                {item.label_zh}
                <div style={{ marginTop: 4 }}>
                  <span className="txt-secondary" style={{ background: "var(--fill-subtle)", padding: "2px 5px", borderRadius: 5, fontSize: 11 }}>
                    {item.semantics === "report_period" ? "报告期" : "交易日"}
                  </span>
                </div>
              </th>
              <td style={{ fontSize: 12, border: 0 }}>
                <div>{item.as_of ?? "—"}</div>
                <div className="txt-secondary">应有 {item.expected_as_of ?? "—"}</div>
              </td>
              <td style={{ textAlign: "right", border: 0 }}>
                <span className="status-inline">
                  <span aria-hidden="true" className={`status-dot status-dot-${state.dot}`} />
                  {state.label}
                </span>
              </td>
            </tr>
            <tr>
              <td colSpan={3} style={{ color: "var(--text-secondary)", fontSize: 12, paddingTop: 0 }}>{item.reason_zh}</td>
            </tr>
          </tbody>
        );
      })}
    </table>
  );
}

type HealthView = V2DataHealthSummaryResponse & { datasets?: V2DatasetHealth[] };

export function DataHealthPanel({ compact = false }: { compact?: boolean }) {
  const [expanded, setExpanded] = useState(!compact);
  const query = useQuery<ApiResult<HealthView>>({
    queryKey: ["v2-data-health", expanded ? "full" : "summary"],
    queryFn: ({ signal }) => expanded ? fetchDataHealth(undefined, signal) : fetchDataHealthSummary(signal),
    refetchInterval: ({ state }) => state.data?.data.computing && !state.data.fromCache ? 1000 : 15_000,
    retry: false,
  });
  const data = query.data?.data;
  const message = data?.summary_zh || (query.isLoading ? "正在读取…" : "暂时无法读取本地数据状态。");
  const status = (
    <span role="status" className="txt-secondary">
      {query.data?.fromCache ? "离线缓存 · " : null}{message}
    </span>
  );
  const table = expanded && data?.datasets?.length ? <DataHealthTable datasets={data.datasets} /> : null;

  return (
    <div style={{ margin: "14px 0", fontSize: 12 }}>
      {compact ? (
        <details onToggle={(event) => setExpanded(event.currentTarget.open)}>
          <summary style={{ cursor: "pointer", paddingBlock: 12, minHeight: 44 }}>
            本地数据状态 · {status}
          </summary>
          {table}
        </details>
      ) : (
        <>
          <div className="summary-row"><strong>本地数据状态</strong>{status}</div>
          {table}
        </>
      )}
      {data?.survivorship_warning ? (
        <p className="txt-secondary" style={{ margin: "8px 0 0" }}>
          退市标的的历史覆盖率尚未核实，研究结果可能存在幸存者偏差。
        </p>
      ) : null}
    </div>
  );
}
