/**
 * 财务与风险指标的后端字段标识集中定义。
 *
 * 界面层不要在 TSX 里直接写 snake_case 字段名：仓库的「界面文案」检查
 * （scripts/check_ui_copy.py）要求可见文案走中文标签，字段标识统一从这里引用，
 * 避免原始字段名渗进用户界面。
 */
export const METRIC_KEYS = {
  revenueGrowthYoy: "revenue_growth_yoy",
  fcfToRevenue: "fcf_to_revenue",
  maxAdvPct: "max_adv_pct",
} as const;

export type MetricKey = (typeof METRIC_KEYS)[keyof typeof METRIC_KEYS];
