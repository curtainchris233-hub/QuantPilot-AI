/**
 * 纯数字/日期格式化（无 React 依赖）。
 *
 * 这些函数原先住在 components/ui.tsx 里，页面纯函数一旦 import 它们就会把整个
 * React 组件树带进单测/脚本环境。格式化不属于 UI 组件，放在 lib 里，ui.tsx 只做
 * re-export 保持既有 import 不变。
 */

export function fmtNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function currencySymbol(currency?: string | null): string {
  const c = (currency || "USD").trim().toUpperCase();
  if (c === "CNY" || c === "RMB") return "¥";
  if (c === "HKD") return "HK$";
  if (c === "USDT" || c === "USDC") return `${c} `;
  if (c === "EUR") return "€";
  if (c === "GBP") return "£";
  if (c === "JPY") return "¥";
  return "$";
}

export function fmtMoney(
  value: number | null | undefined,
  digits = 2,
  currency?: string | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const sign = value < 0 ? "-" : "";
  return `${sign}${currencySymbol(currency)}${Math.abs(value).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

export function maskMoney(currency?: string | null): string {
  return `${currencySymbol(currency)}••••••`;
}

export function fmtPrivateMoney(
  value: number | null | undefined,
  digits = 2,
  currency?: string | null,
  masked = false,
  plusSign = false,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (masked) return maskMoney(currency);
  return `${plusSign && value > 0 ? "+" : ""}${fmtMoney(value, digits, currency)}`;
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function fmtCompact(
  value: number | null | undefined,
  currency?: string | null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const prefix = currencySymbol(currency);
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${prefix}${(value / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${prefix}${(value / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${prefix}${(value / 1e6).toFixed(1)}M`;
  return `${prefix}${value.toLocaleString("en-US")}`;
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
