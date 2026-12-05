import type { FactorAvailabilityItem } from "@/lib/api";

export type FactorAvailabilityTone = "positive" | "caution" | "negative" | "neutral";

export function factorAvailabilityLabel(item: FactorAvailabilityItem): string {
  if (!item.available) return "不可得";
  if (!item.used_in_result) return "可得但样本不足";
  return "已用于计算";
}

export function factorAvailabilityTone(item: FactorAvailabilityItem): FactorAvailabilityTone {
  if (!item.available) return "negative";
  if (!item.used_in_result) return "caution";
  return "positive";
}

export function factorAvailabilityWindow(item: FactorAvailabilityItem): string {
  const sample =
    item.sample_start && item.sample_end
      ? `${item.sample_start} 至 ${item.sample_end}`
      : "无可计算样本窗口";
  return item.data_as_of ? `${sample} · 数据截至 ${item.data_as_of}` : sample;
}

export function summarizeFactorAvailability(items?: FactorAvailabilityItem[]) {
  const rows = items ?? [];
  return {
    total: rows.length,
    available: rows.filter((item) => item.available).length,
    used: rows.filter((item) => item.available && item.used_in_result).length,
    unavailable: rows.filter((item) => !item.available).length,
    insufficient: rows.filter((item) => item.available && !item.used_in_result).length,
    dataAsOf: rows.find((item) => item.data_as_of)?.data_as_of ?? null,
  };
}
