/**
 * QuantPilot AI — 前端唯一技术指标实现（Single Source of Truth）
 *
 * 口径与后端 backend/quant_core/indicators.py（INDICATOR_VERSION 1.0.0）逐位对齐，
 * 由 src/__tests__/indicators.test.ts 用后端生成的黄金向量锁定（误差 ≤ 1e-9）。
 *
 * 约定（与后端注释一致，改这里必须同时改测试与后端）：
 * 1. 预热期诚实：窗口未满返回 null，绝不用 0 或首值冒充"算出来是 0"。
 * 2. 退化行情诚实：完全无波动的 RSI 返回 50（不是 0/100），纯涨 100，纯跌 0；
 *    KDJ 分母为 0（一字板）的 rsv 返回 null，不用 50 冒充中性值。
 * 3. 两种平滑并存，按后端逐条对齐，不可互换：
 *    - RSI / KDJ / MACD 的平滑 = pandas ewm(alpha=1/n, adjust=False, min_periods=n) 语义：
 *      连续观测时 y_t = (1-α)·y_{t-1} + α·x_t；跨过 NaN 时按 pandas ignore_na=False
 *      的绝对位置权重做归一化 y_t = (w·y_{t-1} + α·x_t)/(w + α)，w = (1-α)^(gap+1)。
 *    - ATR 的平滑 = TA-Lib/TradingView rma 语义（SMA 播种）：前 n 个观测的算术均值为种子，
 *      之后 y_t = (y_{t-1}·(n-1) + x_t)/n；NaN 行不产生输出也不推进状态（见 wilderSmoothedSeries）。
 * 4. EMA = ewm(span=n, adjust=False, min_periods=n)；布林带标准差 ddof=0；
 *    MACD 柱 hist = dif - dea（不做中国行情软件的 ×2）。
 *
 * 注意：本文件只做纯数值计算，不依赖 React/Next，可在 node 环境下单测。
 */

export type NumericSeries = Array<number | null>;

export type BarLike = {
  high?: number | null;
  low?: number | null;
  close?: number | null;
  volume?: number | null;
};

const EPS = 1e-12;

/** 只接受有限数值，其余（undefined/null/NaN/Infinity）一律视为缺失。 */
export function toFiniteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function positiveInt(value: number, fallback: number): number {
  const n = Math.trunc(Number(value));
  return Number.isFinite(n) && n >= 1 ? n : fallback;
}

/**
 * pandas ewm(alpha, adjust=False, min_periods) 等价实现。
 * - NaN 行不改变状态，输出延续上一个状态（与 pandas 一致）；
 * - minPeriods 按"已观测到的非空样本数"计（与 pandas 一致）。
 */
export function ewmSeries(values: NumericSeries, alpha: number, minPeriods = 1): NumericSeries {
  const out: NumericSeries = new Array(values.length).fill(null);
  const a = Number.isFinite(alpha) && alpha > 0 ? Math.min(1, alpha) : 1;
  const minP = Math.max(1, positiveInt(minPeriods, 1));
  let state: number | null = null;
  let gap = 0;
  let observed = 0;

  for (let i = 0; i < values.length; i += 1) {
    const x = toFiniteNumber(values[i]);
    if (x === null) {
      if (state !== null) gap += 1;
      out[i] = state !== null && observed >= minP ? state : null;
      continue;
    }
    if (state === null) {
      state = x;
    } else if (gap === 0) {
      state = (1 - a) * state + a * x;
    } else {
      const oldWeight = Math.pow(1 - a, gap + 1);
      state = (oldWeight * state + a * x) / (oldWeight + a);
    }
    gap = 0;
    observed += 1;
    out[i] = observed >= minP ? state : null;
  }
  return out;
}

/** ewm(span=span, adjust=False, min_periods)：alpha = 2/(span+1)。 */
export function ewmSpanSeries(values: NumericSeries, span: number, minPeriods?: number): NumericSeries {
  const n = positiveInt(span, 1);
  const minP = minPeriods === undefined ? n : positiveInt(minPeriods, n);
  return ewmSeries(values, 2 / (n + 1), minP);
}

/** SMA：窗口内必须全部有效，否则 null（pandas rolling(n, min_periods=n).mean()）。 */
export function smaSeries(values: NumericSeries, length = 20): NumericSeries {
  const n = positiveInt(length, 1);
  const out: NumericSeries = new Array(values.length).fill(null);
  for (let i = n - 1; i < values.length; i += 1) {
    let sum = 0;
    let ok = true;
    for (let j = i - n + 1; j <= i; j += 1) {
      const v = toFiniteNumber(values[j]);
      if (v === null) {
        ok = false;
        break;
      }
      sum += v;
    }
    out[i] = ok ? sum / n : null;
  }
  return out;
}

/** EMA：ewm(span=n, adjust=False, min_periods=n)。 */
export function emaSeries(values: NumericSeries, length = 20): NumericSeries {
  const n = positiveInt(length, 1);
  return ewmSpanSeries(values, n, n);
}

/** Wilder RSI。平盘 → 50，纯涨 → 100，纯跌 → 0，预热 → null。 */
export function rsiSeries(closes: NumericSeries, length = 14): NumericSeries {
  const n = Math.max(2, positiveInt(length, 14));
  const gains: NumericSeries = new Array(closes.length).fill(null);
  const losses: NumericSeries = new Array(closes.length).fill(null);

  for (let i = 1; i < closes.length; i += 1) {
    const cur = toFiniteNumber(closes[i]);
    const prev = toFiniteNumber(closes[i - 1]);
    if (cur === null || prev === null) continue;
    const delta = cur - prev;
    gains[i] = delta > 0 ? delta : 0;
    losses[i] = delta < 0 ? -delta : 0;
  }

  const avgGain = ewmSeries(gains, 1 / n, n);
  const avgLoss = ewmSeries(losses, 1 / n, n);
  const out: NumericSeries = new Array(closes.length).fill(null);
  for (let i = 0; i < closes.length; i += 1) {
    const g = toFiniteNumber(avgGain[i]);
    const l = toFiniteNumber(avgLoss[i]);
    if (g === null || l === null) continue;
    if (g <= EPS && l <= EPS) {
      out[i] = 50;
    } else if (g > EPS && l <= EPS) {
      out[i] = 100;
    } else {
      out[i] = 100 - 100 / (1 + g / l);
    }
  }
  return out;
}

/** True Range：首根用 H-L（无前收），其余取三者最大，缺失值不参与取最大。 */
export function trueRangeSeries(bars: BarLike[]): NumericSeries {
  return bars.map((bar, i) => {
    const high = toFiniteNumber(bar?.high);
    const low = toFiniteNumber(bar?.low);
    const prevClose = i > 0 ? toFiniteNumber(bars[i - 1]?.close) : null;
    let tr: number | null = null;
    if (high !== null && low !== null) tr = Math.abs(high - low);
    if (high !== null && prevClose !== null) {
      const v = Math.abs(high - prevClose);
      tr = tr === null ? v : Math.max(tr, v);
    }
    if (low !== null && prevClose !== null) {
      const v = Math.abs(low - prevClose);
      tr = tr === null ? v : Math.max(tr, v);
    }
    return tr;
  });
}

/**
 * Wilder 平滑（SMA 播种，等价 TA-Lib / TradingView `ta.rma`）：
 * 前 n 个连续有效观测的算术均值作为种子，之后 y_t = (y_{t-1}·(n-1) + x_t)/n；
 * 种子之前与 NaN 行都返回 null，且 NaN 不推进状态（与后端 _wilder_smoothed 一致）。
 */
export function wilderSmoothedSeries(values: NumericSeries, length: number): NumericSeries {
  const n = Math.max(2, positiveInt(length, 14));
  const out: NumericSeries = new Array(values.length).fill(null);
  let run = 0;
  let start = -1;
  for (let i = 0; i < values.length; i += 1) {
    if (toFiniteNumber(values[i]) === null) {
      run = 0;
      continue;
    }
    run += 1;
    if (run === n) {
      start = i - n + 1;
      break;
    }
  }
  if (start < 0) return out;
  const seedIdx = start + n - 1;
  let sum = 0;
  for (let i = start; i <= seedIdx; i += 1) sum += toFiniteNumber(values[i]) as number;
  let state = sum / n;
  out[seedIdx] = state;
  for (let t = seedIdx + 1; t < values.length; t += 1) {
    const x = toFiniteNumber(values[t]);
    if (x === null) continue;
    state = (state * (n - 1) + x) / n;
    out[t] = state;
  }
  return out;
}

/** Wilder ATR：TR 的 SMA 播种 Wilder 平滑（与后端 atr 一致）。 */
export function atrSeries(bars: BarLike[], length = 14): NumericSeries {
  const n = Math.max(2, positiveInt(length, 14));
  return wilderSmoothedSeries(trueRangeSeries(bars), n);
}

export type BollingerResult = {
  mid: NumericSeries;
  upper: NumericSeries;
  lower: NumericSeries;
  width: NumericSeries;
  pctB: NumericSeries;
};

/** 布林带：中轨 SMA，标准差用总体标准差 ddof=0（与 TradingView/后端一致）。 */
export function bollingerSeries(closes: NumericSeries, length = 20, mult = 2): BollingerResult {
  const n = Math.max(2, positiveInt(length, 20));
  const k = Number.isFinite(mult) ? mult : 2;
  const mid = smaSeries(closes, n);
  const upper: NumericSeries = new Array(closes.length).fill(null);
  const lower: NumericSeries = new Array(closes.length).fill(null);
  const width: NumericSeries = new Array(closes.length).fill(null);
  const pctB: NumericSeries = new Array(closes.length).fill(null);

  for (let i = n - 1; i < closes.length; i += 1) {
    const mean = toFiniteNumber(mid[i]);
    if (mean === null) continue;
    let sq = 0;
    let ok = true;
    for (let j = i - n + 1; j <= i; j += 1) {
      const v = toFiniteNumber(closes[j]);
      if (v === null) {
        ok = false;
        break;
      }
      const d = v - mean;
      sq += d * d;
    }
    if (!ok) continue;
    const std = Math.sqrt(sq / n);
    const up = mean + k * std;
    const lo = mean - k * std;
    upper[i] = up;
    lower[i] = lo;
    if (Math.abs(mean) > EPS) width[i] = (up - lo) / mean;
    const closeValue = toFiniteNumber(closes[i]);
    if (Math.abs(up - lo) > EPS && closeValue !== null) pctB[i] = (closeValue - lo) / (up - lo);
  }
  return { mid, upper, lower, width, pctB };
}

export type MacdResult = { dif: NumericSeries; dea: NumericSeries; hist: NumericSeries };

/** MACD(12,26,9)：dif = EMA12-EMA26，dea = dif 的 EMA9，hist = dif - dea（不做 ×2）。 */
export function macdSeries(closes: NumericSeries, fast = 12, slow = 26, signal = 9): MacdResult {
  const f = Math.max(2, positiveInt(fast, 12));
  const s = Math.max(f + 1, positiveInt(slow, 26));
  const sig = Math.max(2, positiveInt(signal, 9));
  const emaFast = ewmSpanSeries(closes, f, f);
  const emaSlow = ewmSpanSeries(closes, s, s);
  const dif: NumericSeries = closes.map((_, i) => {
    const a = toFiniteNumber(emaFast[i]);
    const b = toFiniteNumber(emaSlow[i]);
    return a === null || b === null ? null : a - b;
  });
  const dea = ewmSpanSeries(dif, sig, sig);
  const hist: NumericSeries = dif.map((v, i) => {
    const d = toFiniteNumber(dea[i]);
    return v === null || d === null ? null : v - d;
  });
  return { dif, dea, hist };
}

export type KdjResult = { rsv: NumericSeries; k: NumericSeries; d: NumericSeries; j: NumericSeries };

/**
 * KDJ(9,3,3)：rsv = (C-Ln)/(Hn-Ln)*100，分母为 0 时 rsv 缺失（一字板不冒充 50），
 * K/D 用 ewm(alpha=1/smooth, adjust=False, min_periods=n)。
 */
export function kdjSeries(
  bars: BarLike[],
  length = 9,
  kSmooth = 3,
  dSmooth = 3,
): KdjResult {
  const n = Math.max(2, positiveInt(length, 9));
  const rsv: NumericSeries = new Array(bars.length).fill(null);

  for (let i = n - 1; i < bars.length; i += 1) {
    let highest = -Infinity;
    let lowest = Infinity;
    let ok = true;
    for (let j = i - n + 1; j <= i; j += 1) {
      const h = toFiniteNumber(bars[j]?.high);
      const l = toFiniteNumber(bars[j]?.low);
      if (h === null || l === null) {
        ok = false;
        break;
      }
      if (h > highest) highest = h;
      if (l < lowest) lowest = l;
    }
    if (!ok) continue;
    const close = toFiniteNumber(bars[i]?.close);
    if (close === null) continue;
    const span = highest - lowest;
    if (!(span > 0)) continue;
    rsv[i] = ((close - lowest) / span) * 100;
  }

  const k = ewmSeries(rsv, 1 / Math.max(1, positiveInt(kSmooth, 3)), n);
  const d = ewmSeries(k, 1 / Math.max(1, positiveInt(dSmooth, 3)), n);
  const j: NumericSeries = k.map((kv, i) => {
    const dv = toFiniteNumber(d[i]);
    return kv === null || dv === null ? null : 3 * kv - 2 * dv;
  });
  return { rsv, k, d, j };
}

/** 取序列最后一个有效值（越界/缺失返回 null）。 */
export function lastValue(series: NumericSeries): number | null {
  for (let i = series.length - 1; i >= 0; i -= 1) {
    const v = toFiniteNumber(series[i]);
    if (v !== null) return v;
  }
  return null;
}
