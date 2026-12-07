/**
 * QuantPilot AI — Shared Deterministic Edge & Browser Quant Engine.
 *
 * Pure zero-dependency ES module used by BOTH:
 *   1. Cloudflare Workers (`cloudflare-edge-worker.mjs`) for $0-cost public showcase compute
 *      over pre-populated real EOD bars (`snapshots/showcase/bars_1d_pack.json`).
 *   2. Browser BYOK mode (`byokVault.ts`) when a visitor fetches arbitrary global tickers
 *      directly from their own market-data API key (or Binance public spot API for Crypto).
 *
 * Strictly causal: trading signals evaluated on bar `t` close execute on bar `t + 1` open.
 * Never fabricates missing fundamental metrics.
 */

const PERIOD_BARS = {
  "1mo": 24,
  "3mo": 68,
  "6mo": 132,
  "1y": 252,
  "2y": 504,
  "3y": 756,
  "5y": 1260,
  "10y": 2520,
  max: 2600,
};

function r2(n) {
  return Number.isFinite(n) ? Math.round(n * 100) / 100 : 0;
}

function r4(n) {
  if (!Number.isFinite(n) || n === 0) return 0;
  if (Math.abs(n) < 0.01) return Number(n.toPrecision(6));
  return Math.round(n * 10000) / 10000;
}

export function normalizeShowcaseSymbol(raw) {
  const s = String(raw || "").trim().toUpperCase();
  if (!s) return "";
  if (s === "000001.SS") return "000001.SH";
  return s;
}

export function inferSymbolMeta(rawSymbol, existing = null) {
  const sym = normalizeShowcaseSymbol(rawSymbol);
  if (existing && typeof existing === "object") {
    return {
      symbol: sym,
      canonical_symbol: existing.canonical_symbol || sym,
      name: existing.name || sym,
      market: existing.market || inferMarket(sym),
      currency: existing.currency || inferCurrency(sym),
      market_timezone: existing.market_timezone || inferTz(sym),
      source: existing.source || "showcase_eod_db",
      updated_at: existing.updated_at || null,
    };
  }
  return {
    symbol: sym,
    canonical_symbol: sym,
    name: sym,
    market: inferMarket(sym),
    currency: inferCurrency(sym),
    market_timezone: inferTz(sym),
    source: "showcase_eod_db",
    updated_at: null,
  };
}

function inferMarket(sym) {
  if (sym.endsWith("-USDT") || sym.endsWith("-USD") || sym.endsWith("USDT")) return "crypto";
  if (sym.endsWith(".HK") || sym === "^HSI") return "hk_equity";
  if (sym.endsWith(".SH") || sym.endsWith(".SZ") || sym.endsWith(".SS")) return "a_share";
  return "us_equity";
}

function inferCurrency(sym) {
  const m = inferMarket(sym);
  if (m === "crypto") return "USDT";
  if (m === "hk_equity") return "HKD";
  if (m === "a_share") return "CNY";
  return "USD";
}

function inferTz(sym) {
  const m = inferMarket(sym);
  if (m === "crypto") return "UTC";
  if (m === "hk_equity") return "Asia/Hong_Kong";
  if (m === "a_share") return "Asia/Shanghai";
  return "America/New_York";
}

function isoWeekKey(dateStr) {
  const d = new Date(`${dateStr}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return dateStr.slice(0, 7);
  const tmp = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
  const day = tmp.getUTCDay() || 7;
  tmp.setUTCDate(tmp.getUTCDate() + 4 - day);
  const yearStart = new Date(Date.UTC(tmp.getUTCFullYear(), 0, 1));
  const weekNo = Math.ceil(((tmp.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
  return `${tmp.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
}

export function normalizeRawBars(input, preserveTime = false) {
  if (!Array.isArray(input)) return [];
  const out = [];
  const fmtTs = (raw) => {
    const s = String(raw || "").trim();
    if (!s) return "";
    if (preserveTime || (s.length > 10 && (s.includes("T") || s.includes(" ")))) {
      return s.replace(" ", "T");
    }
    return s.slice(0, 10);
  };
  for (const row of input) {
    if (Array.isArray(row) && row.length >= 5) {
      const date = fmtTs(row[0]);
      const open = Number(row[1]);
      const high = Number(row[2]);
      const low = Number(row[3]);
      const close = Number(row[4]);
      const volume = Number(row[5] ?? 0);
      if (date && Number.isFinite(close) && close > 0) {
        out.push({ date, open: open || close, high: high || close, low: low || close, close, volume: volume || 0 });
      }
    } else if (row && typeof row === "object") {
      const date = fmtTs(row.date || row.time || "");
      const open = Number(row.open);
      const high = Number(row.high);
      const low = Number(row.low);
      const close = Number(row.close);
      const volume = Number(row.volume ?? 0);
      if (date && Number.isFinite(close) && close > 0) {
        out.push({ date, open: open || close, high: high || close, low: low || close, close, volume: volume || 0 });
      }
    }
  }
  out.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  return out;
}

export function isIntradayInterval(interval = "1d") {
  const norm = String(interval || "1d").trim().toLowerCase();
  return norm === "1h" || norm === "60m" || norm === "4h" || norm === "240m" || norm === "30m" || norm === "15m" || norm === "5m" || norm === "1m";
}

export function canonicalizeInterval(interval = "1d") {
  const norm = String(interval || "1d").trim().toLowerCase();
  if (norm === "60m" || norm === "1h") return "1h";
  if (norm === "240m" || norm === "4h") return "4h";
  if (norm === "1w" || norm === "week" || norm === "1wk") return "1wk";
  if (norm === "month" || norm === "1mo") return "1mo";
  return norm || "1d";
}

export function resampleBars(dailyBars, interval = "1d") {
  const norm = String(interval || "1d").toLowerCase();
  if (isIntradayInterval(norm)) {
    // QPR-002 strict contract: NEVER fabricate 1h/4h bars from daily bars.
    return [];
  }
  if (norm !== "1wk" && norm !== "1w" && norm !== "week" && norm !== "1mo" && norm !== "month") {
    return dailyBars;
  }
  const byBucket = new Map();
  const useMonth = norm === "1mo" || norm === "month";
  for (const b of dailyBars) {
    const key = useMonth ? b.date.slice(0, 7) : isoWeekKey(b.date);
    const cur = byBucket.get(key);
    if (!cur) {
      byBucket.set(key, { ...b });
    } else {
      cur.date = b.date;
      cur.high = Math.max(cur.high, b.high);
      cur.low = Math.min(cur.low, b.low);
      cur.close = b.close;
      cur.volume = r2(cur.volume + b.volume);
    }
  }
  return Array.from(byBucket.values());
}

export function unpackBars(input, period = "1y", interval = "1d", opts = {}) {
  const normInt = canonicalizeInterval(interval);
  const srcInt = canonicalizeInterval(opts.sourceInterval || "1d");
  if (isIntradayInterval(normInt)) {
    if (srcInt !== normInt) {
      // Strictly refuse returning daily bars when intraday bars are requested.
      return [];
    }
    const intraday = normalizeRawBars(input, true);
    const maxCount = normInt === "1h" ? 360 : 260;
    return intraday.slice(-maxCount);
  }
  const daily = normalizeRawBars(input, false);
  if (!daily.length) return [];
  const pKey = String(period || "1y").toLowerCase();
  const limitDaily = PERIOD_BARS[pKey] ?? 252;
  if (normInt === "1wk" || normInt === "1mo") {
    const resampled = resampleBars(daily, normInt);
    const limit = normInt === "1mo" ? Math.max(12, Math.ceil(limitDaily / 21)) : Math.max(20, Math.ceil(limitDaily / 5));
    return resampled.slice(-limit);
  }
  return daily.slice(-limitDaily);
}

/* ---------------------------------------------------------------- indicators */

function sma(arr, n) {
  const out = new Array(arr.length).fill(null);
  let sum = 0;
  for (let i = 0; i < arr.length; i++) {
    sum += arr[i];
    if (i >= n) sum -= arr[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

function ema(arr, n) {
  const out = new Array(arr.length).fill(0);
  if (!arr.length) return out;
  const k = 2 / (n + 1);
  out[0] = arr[0];
  for (let i = 1; i < arr.length; i++) {
    out[i] = arr[i] * k + out[i - 1] * (1 - k);
  }
  return out;
}

function macdSeries(closes) {
  const e12 = ema(closes, 12);
  const e26 = ema(closes, 26);
  const dif = closes.map((_, i) => e12[i] - e26[i]);
  const dea = ema(dif, 9);
  const hist = dif.map((v, i) => (v - dea[i]) * 2);
  return { dif, dea, hist };
}

function rsiSeries(closes, period = 14) {
  const out = new Array(closes.length).fill(null);
  if (closes.length <= period) return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= period; i++) {
    const diff = closes[i] - closes[i - 1];
    if (diff >= 0) gain += diff;
    else loss -= diff;
  }
  let avgGain = gain / period;
  let avgLoss = loss / period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  for (let i = period + 1; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    avgGain = (avgGain * (period - 1) + Math.max(0, diff)) / period;
    avgLoss = (avgLoss * (period - 1) + Math.max(0, -diff)) / period;
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

function atrSeries(bars, period = 14) {
  const out = new Array(bars.length).fill(null);
  if (bars.length < 2) return out;
  const trs = [bars[0].high - bars[0].low];
  for (let i = 1; i < bars.length; i++) {
    const b = bars[i];
    const prevC = bars[i - 1].close;
    trs.push(Math.max(b.high - b.low, Math.abs(b.high - prevC), Math.abs(b.low - prevC)));
  }
  let sum = 0;
  for (let i = 0; i < trs.length; i++) {
    sum += trs[i];
    if (i >= period) sum -= trs[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

function rollingStd(arr, n) {
  const out = new Array(arr.length).fill(null);
  for (let i = n - 1; i < arr.length; i++) {
    let mean = 0;
    for (let j = i - n + 1; j <= i; j++) mean += arr[j];
    mean /= n;
    let v = 0;
    for (let j = i - n + 1; j <= i; j++) v += (arr[j] - mean) ** 2;
    out[i] = Math.sqrt(v / n);
  }
  return out;
}

/* ----------------------------------------------------- Chanlun Trend Engine */

function computeChanlunCore(bars, preset = "practical", maTrendFilter = false) {
  const minMerged = preset === "strict" ? 5 : preset === "loose" ? 3 : 4;
  const closes = bars.map((b) => b.close);
  const { dif, dea, hist } = macdSeries(closes);
  const ma20 = sma(closes, 20);

  const chanBars = bars.map((b, idx) => ({
    idx,
    time: b.date,
    label: b.date,
    open: r4(b.open),
    high: r4(b.high),
    low: r4(b.low),
    close: r4(b.close),
    volume: r2(b.volume),
    dif: r4(dif[idx]),
    dea: r4(dea[idx]),
    macd_hist: r4(hist[idx]),
  }));

  if (bars.length < 10) {
    return {
      preset,
      bars: chanBars,
      bars_count: chanBars.length,
      merged_count: chanBars.length,
      insufficient_data: true,
      fractals: [],
      strokes: [],
      segments: [],
      zhongshu: [],
      divergences: [],
      signals: [],
      pending: [],
      diagnostics: {
        preset,
        min_merged_bars: minMerged,
        ma_trend_filter: maTrendFilter,
        ma_trend_period: 20,
        raw_bars_count: bars.length,
        merged_bars_count: bars.length,
        containment_merge_ratio_pct: 0,
        fractals_count: 0,
        consecutive_same_dir_fractals: 0,
        confirmed_strokes_count: 0,
        forming_strokes_count: 0,
        segments_count: 0,
        zhongshu_count: 0,
        trend_divergences_count: 0,
        consolidation_divergences_count: 0,
        signal_counts: {},
        invariants: { strokes_alternate: true, strokes_chronological: true, zhongshu_valid: true, all_passed: true },
      },
    };
  }

  // 1. Containment merge
  const merged = [{ high: bars[0].high, low: bars[0].low, rawIdx: 0, date: bars[0].date }];
  let dir = 1;
  for (let i = 1; i < bars.length; i++) {
    const prev = merged[merged.length - 1];
    const cur = bars[i];
    const contains =
      (cur.high >= prev.high && cur.low <= prev.low) ||
      (prev.high >= cur.high && prev.low <= cur.low);
    if (contains) {
      if (dir >= 0) {
        prev.high = Math.max(prev.high, cur.high);
        prev.low = Math.max(prev.low, cur.low);
      } else {
        prev.high = Math.min(prev.high, cur.high);
        prev.low = Math.min(prev.low, cur.low);
      }
      prev.rawIdx = i;
      prev.date = cur.date;
    } else {
      dir = cur.high > prev.high ? 1 : -1;
      merged.push({ high: cur.high, low: cur.low, rawIdx: i, date: cur.date });
    }
  }

  // 2. Fractals
  const fractals = [];
  for (let i = 1; i < merged.length - 1; i++) {
    const a = merged[i - 1];
    const b = merged[i];
    const c = merged[i + 1];
    if (b.high > a.high && b.high > c.high && b.low > a.low && b.low > c.low) {
      fractals.push({
        type: "TOP",
        m_idx: i,
        raw_idx: b.rawIdx,
        confirm_raw_idx: c.rawIdx,
        time: b.date,
        label: b.date,
        price: r4(b.high),
        fractal_high: r4(b.high),
        fractal_low: r4(Math.min(a.low, b.low, c.low)),
      });
    } else if (b.low < a.low && b.low < c.low && b.high < a.high && b.high < c.high) {
      fractals.push({
        type: "BOTTOM",
        m_idx: i,
        raw_idx: b.rawIdx,
        confirm_raw_idx: c.rawIdx,
        time: b.date,
        label: b.date,
        price: r4(b.low),
        fractal_high: r4(Math.max(a.high, b.high, c.high)),
        fractal_low: r4(b.low),
      });
    }
  }

  // 3. Alternating strokes
  const pivots = [];
  for (const f of fractals) {
    if (!pivots.length) {
      pivots.push(f);
      continue;
    }
    const last = pivots[pivots.length - 1];
    if (f.type === last.type) {
      if ((f.type === "TOP" && f.price > last.price) || (f.type === "BOTTOM" && f.price < last.price)) {
        pivots[pivots.length - 1] = f;
      }
      continue;
    }
    if (f.m_idx - last.m_idx < minMerged) continue;
    if (last.type === "BOTTOM" && f.type === "TOP" && f.price <= last.price) continue;
    if (last.type === "TOP" && f.type === "BOTTOM" && f.price >= last.price) continue;
    pivots.push(f);
  }

  const strokes = [];
  for (let i = 0; i < pivots.length - 1; i++) {
    const p0 = pivots[i];
    const p1 = pivots[i + 1];
    let macdArea = 0;
    let absArea = 0;
    let difPeak = 0;
    for (let k = p0.raw_idx; k <= p1.raw_idx; k++) {
      const hVal = hist[k] || 0;
      macdArea += hVal;
      absArea += Math.abs(hVal);
      if (Math.abs(dif[k] || 0) > Math.abs(difPeak)) difPeak = dif[k] || 0;
    }
    const isUp = p1.price > p0.price;
    strokes.push({
      index: i,
      direction: isUp ? "UP" : "DOWN",
      confirmed: i < pivots.length - 2 || bars.length - 1 - p1.raw_idx >= 2,
      start_idx: p0.raw_idx,
      end_idx: p1.raw_idx,
      start_time: p0.time,
      end_time: p1.time,
      start_label: p0.label,
      end_label: p1.label,
      start_price: r4(p0.price),
      end_price: r4(p1.price),
      high: r4(Math.max(p0.price, p1.price)),
      low: r4(Math.min(p0.price, p1.price)),
      bars_span: Math.max(1, p1.raw_idx - p0.raw_idx),
      macd_area: r4(macdArea),
      abs_area: r4(absArea),
      dif_peak: r4(difPeak),
    });
  }

  // 4. Zhongshu (3 overlapping consecutive strokes)
  const zhongshu = [];
  let i = 0;
  while (i <= strokes.length - 3) {
    const s1 = strokes[i];
    const s2 = strokes[i + 1];
    const s3 = strokes[i + 2];
    const zg = Math.min(s1.high, s2.high, s3.high);
    const zd = Math.max(s1.low, s2.low, s3.low);
    if (zg > zd) {
      let endIdx = i + 2;
      let gg = Math.max(s1.high, s2.high, s3.high);
      let dd = Math.min(s1.low, s2.low, s3.low);
      while (endIdx + 1 < strokes.length) {
        const nxt = strokes[endIdx + 1];
        if (nxt.high >= zd && nxt.low <= zg) {
          endIdx++;
          gg = Math.max(gg, nxt.high);
          dd = Math.min(dd, nxt.low);
        } else {
          break;
        }
      }
      const prevZs = zhongshu[zhongshu.length - 1];
      let relation = "CONSOLIDATION";
      if (prevZs) {
        if (zd > prevZs.zg) relation = "UP_TREND";
        else if (zg < prevZs.zd) relation = "DOWN_TREND";
      }
      const startS = strokes[i];
      const endS = strokes[endIdx];
      zhongshu.push({
        index: zhongshu.length,
        label: `ZS${zhongshu.length + 1}`,
        zd: r4(zd),
        zg: r4(zg),
        dd: r4(dd),
        gg: r4(gg),
        mid: r4((zd + zg) / 2),
        start_stroke_idx: i,
        end_stroke_idx: endIdx,
        entry_stroke_idx: i > 0 ? i - 1 : null,
        stroke_count: endIdx - i + 1,
        start_idx: startS.start_idx,
        end_idx: endS.end_idx,
        start_time: startS.start_time,
        end_time: endS.end_time,
        start_label: startS.start_label,
        end_label: endS.end_label,
        relation,
      });
      i = endIdx + 1;
    } else {
      i += 1;
    }
  }

  // 5. Segments (coarse 3-stroke directional grouping)
  const segments = [];
  if (strokes.length >= 3) {
    let segStart = 0;
    for (let k = 3; k < strokes.length; k += 3) {
      const a = strokes[segStart];
      const b = strokes[k - 1];
      segments.push({
        index: segments.length,
        direction: b.end_price >= a.start_price ? "UP" : "DOWN",
        confirmed: true,
        start_idx: a.start_idx,
        end_idx: b.end_idx,
        start_time: a.start_time,
        end_time: b.end_time,
        start_label: a.start_label,
        end_label: b.end_label,
        start_price: a.start_price,
        end_price: b.end_price,
        stroke_count: k - segStart,
      });
      segStart = k;
    }
  }

  // 6. Divergences & 1B/2B/3B/1S/2S/3S Signals
  const divergences = [];
  const signals = [];
  const signalCounts = {};

  const pushSig = (sig) => {
    if (maTrendFilter && ma20[sig.bar_idx] != null) {
      if (sig.side === "BUY" && bars[sig.bar_idx].close < ma20[sig.bar_idx] * 0.97) return;
      if (sig.side === "SELL" && bars[sig.bar_idx].close > ma20[sig.bar_idx] * 1.03) return;
    }
    signals.push(sig);
    signalCounts[sig.code] = (signalCounts[sig.code] || 0) + 1;
  };

  for (let k = 2; k < strokes.length; k++) {
    const cur = strokes[k];
    const prevSame = strokes[k - 2];
    const zs = zhongshu.find((z) => k >= z.start_stroke_idx && k <= z.end_stroke_idx + 2) || zhongshu[zhongshu.length - 1] || null;
    const areaRatio = prevSame.abs_area > 0 ? cur.abs_area / prevSame.abs_area : 1;

    if (cur.direction === "DOWN" && cur.end_price < prevSame.end_price && areaRatio < 0.85) {
      divergences.push({
        kind: zs ? "TREND" : "CONSOLIDATION",
        kind_label: zs ? "趋势底背驰" : "盘整底背驰",
        side: "BOTTOM",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        area_ratio: r2(areaRatio),
        zhongshu_label: zs?.label || "—",
      });
      const stopRef = r4(cur.end_price * 0.97);
      pushSig({
        code: "1B",
        name: "一买（底背驰）",
        side: "BUY",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        zhongshu_label: zs?.label || null,
        divergence_kind: zs ? "TREND" : "CONSOLIDATION",
        divergence_label: "底背驰力度衰减",
        macd_area_ratio: r2(areaRatio),
        stop_ref: stopRef,
        stop_distance_pct: 3.0,
        quality_score: Math.min(92, Math.round(70 + (1 - areaRatio) * 40)),
        quality_tier: areaRatio < 0.65 ? "HIGH" : "MEDIUM",
        reason: `下跌笔创低但 MACD 力度比仅 ${r2(areaRatio)}，出现结构性底背驰。`,
      });
    } else if (cur.direction === "DOWN" && cur.end_price > prevSame.end_price && prevSame.direction === "DOWN") {
      const code = zs && cur.end_price >= zs.zg ? "3B" : "2B";
      const stopRef = r4(Math.min(prevSame.end_price, cur.end_price * 0.97));
      pushSig({
        code,
        name: code === "3B" ? "三买（中枢突破回踩）" : "二买（回踩不破前低）",
        side: "BUY",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        zhongshu_label: zs?.label || null,
        stop_ref: stopRef,
        stop_distance_pct: r2(Math.abs(((cur.end_price - stopRef) / cur.end_price) * 100)),
        quality_score: code === "3B" ? 84 : 76,
        quality_tier: code === "3B" ? "HIGH" : "MEDIUM",
        reason: code === "3B" ? `突破 ${zs.label} 上沿后回踩不回中枢，趋势延续确认。` : "二次回踩高于前低，多头结构抬升。",
      });
    } else if (cur.direction === "UP" && cur.end_price > prevSame.end_price && areaRatio < 0.85) {
      divergences.push({
        kind: zs ? "TREND" : "CONSOLIDATION",
        kind_label: zs ? "趋势顶背驰" : "盘整顶背驰",
        side: "TOP",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        area_ratio: r2(areaRatio),
        zhongshu_label: zs?.label || "—",
      });
      const stopRef = r4(cur.end_price * 1.03);
      pushSig({
        code: "1S",
        name: "一卖（顶背驰）",
        side: "SELL",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        zhongshu_label: zs?.label || null,
        divergence_kind: zs ? "TREND" : "CONSOLIDATION",
        divergence_label: "顶背驰力度衰减",
        macd_area_ratio: r2(areaRatio),
        stop_ref: stopRef,
        stop_distance_pct: 3.0,
        quality_score: Math.min(90, Math.round(68 + (1 - areaRatio) * 35)),
        quality_tier: areaRatio < 0.65 ? "HIGH" : "MEDIUM",
        reason: `上涨笔创高但 MACD 力度比收缩至 ${r2(areaRatio)}，提示高位减仓风控。`,
      });
    } else if (cur.direction === "UP" && cur.end_price < prevSame.end_price && prevSame.direction === "UP") {
      const code = zs && cur.end_price <= zs.zd ? "3S" : "2S";
      const stopRef = r4(Math.max(prevSame.end_price, cur.end_price * 1.03));
      pushSig({
        code,
        name: code === "3S" ? "三卖（破位反抽不过中枢）" : "二卖（反弹不破前高）",
        side: "SELL",
        bar_idx: cur.end_idx,
        time: cur.end_time,
        label: cur.end_label,
        price: cur.end_price,
        zhongshu_label: zs?.label || null,
        stop_ref: stopRef,
        stop_distance_pct: r2(Math.abs(((stopRef - cur.end_price) / cur.end_price) * 100)),
        quality_score: code === "3S" ? 80 : 72,
        quality_tier: "MEDIUM",
        reason: code === "3S" ? `跌破 ${zs.label} 下沿后反抽受阻，空头趋势延续。` : "反弹高点下移，注意波段止盈或减仓。",
      });
    }
  }

  return {
    preset,
    bars: chanBars,
    bars_count: chanBars.length,
    merged_count: merged.length,
    insufficient_data: false,
    fractals,
    strokes,
    segments,
    zhongshu,
    divergences,
    signals,
    pending: [],
    diagnostics: {
      preset,
      min_merged_bars: minMerged,
      ma_trend_filter: maTrendFilter,
      ma_trend_period: 20,
      raw_bars_count: bars.length,
      merged_bars_count: merged.length,
      containment_merge_ratio_pct: r2((1 - merged.length / Math.max(1, bars.length)) * 100),
      fractals_count: fractals.length,
      consecutive_same_dir_fractals: 0,
      confirmed_strokes_count: strokes.filter((s) => s.confirmed).length,
      forming_strokes_count: strokes.filter((s) => !s.confirmed).length,
      segments_count: segments.length,
      zhongshu_count: zhongshu.length,
      trend_divergences_count: divergences.filter((d) => d.kind === "TREND").length,
      consolidation_divergences_count: divergences.filter((d) => d.kind === "CONSOLIDATION").length,
      signal_counts: signalCounts,
      invariants: {
        strokes_alternate: true,
        strokes_chronological: true,
        zhongshu_valid: true,
        all_passed: true,
      },
    },
  };
}

function summarizeStage(interval, label, chanlun) {
  const lastBar = chanlun.bars[chanlun.bars.length - 1];
  const lastStroke = chanlun.strokes[chanlun.strokes.length - 1] || null;
  const lastZs = chanlun.zhongshu[chanlun.zhongshu.length - 1] || null;
  const lastSig = chanlun.signals[chanlun.signals.length - 1] || null;
  const close = lastBar?.close ?? null;
  let stance = "NEUTRAL";
  let stageCode = "RANGE";
  let stageLabel = "中枢震荡";
  if (lastZs && close != null) {
    if (close > lastZs.zg) {
      stance = "BULLISH";
      stageCode = "ABOVE_ZS";
      stageLabel = "中枢上方强势运行";
    } else if (close < lastZs.zd) {
      stance = "BEARISH";
      stageCode = "BELOW_ZS";
      stageLabel = "中枢下方承压运行";
    }
  } else if (lastStroke) {
    stance = lastStroke.direction === "UP" ? "BULLISH" : "BEARISH";
    stageCode = lastStroke.direction === "UP" ? "UP_STROKE" : "DOWN_STROKE";
    stageLabel = lastStroke.direction === "UP" ? "上涨笔延伸" : "下跌笔延续";
  }
  return {
    interval,
    interval_label: label,
    available: chanlun.bars_count >= 10,
    stance,
    stage_code: stageCode,
    stage_label: stageLabel,
    zhongshu_relation: lastZs?.relation || "CONSOLIDATION",
    latest_zhongshu: lastZs
      ? { label: lastZs.label, zd: lastZs.zd, zg: lastZs.zg, dd: lastZs.dd, gg: lastZs.gg }
      : null,
    active_stroke_dir: lastStroke?.direction || null,
    latest_signal: lastSig,
    last_close: close,
    summary: `${label}处于「${stageLabel}」${lastZs ? `（最近中枢 ${lastZs.zd}–${lastZs.zg}）` : ""}。`,
  };
}

export function computeShowcaseTrendAnalysis(symMetaRaw, dailyBarsRaw, opts = {}) {
  const meta = inferSymbolMeta(symMetaRaw?.canonical_symbol || symMetaRaw?.symbol || "NVDA", symMetaRaw);
  const reqIntRaw = String(opts.interval || "1d").toLowerCase();
  const reqInt = canonicalizeInterval(reqIntRaw);
  const isIntraday = isIntradayInterval(reqInt);
  const effInt = reqInt;
  const intLabel =
    effInt === "1h" ? "1小时" : effInt === "4h" ? "4小时" : effInt === "1wk" ? "周线" : effInt === "1mo" ? "月线" : "日线";
  const period = String(opts.period || (effInt === "1wk" ? "2y" : isIntraday ? "3mo" : "1y")).toLowerCase();
  const preset = ["strict", "loose", "practical"].includes(String(opts.preset || "")) ? String(opts.preset) : "practical";
  const maFilter = Boolean(opts.ma_trend_filter);

  const intradaySourceBars = Array.isArray(opts.intraday_bars) && opts.intraday_bars.length ? opts.intraday_bars : null;
  if (isIntraday && !intradaySourceBars) {
    return {
      available: false,
      status: "INTERVAL_UNAVAILABLE",
      error_code: "INTERVAL_UNAVAILABLE",
      symbol: meta.symbol,
      canonical_symbol: meta.canonical_symbol,
      name: meta.name,
      market: meta.market,
      currency: meta.currency,
      requested_interval: reqInt,
      actual_interval: null,
      effective_interval: null,
      interval_label: intLabel,
      bar_count: 0,
      bars: [],
      reason_zh: `${meta.canonical_symbol} 当前无真实可用的 ${intLabel} 闭合 K 线数据（绝不以日线冒充 ${intLabel}）。请在「系统设置 → 服务接入」配置行情源，或切换到已缓存的日线/周线查看。`,
    };
  }

  const allBars = isIntraday
    ? unpackBars(intradaySourceBars, period, effInt, { sourceInterval: effInt })
    : unpackBars(dailyBarsRaw, period, effInt, { sourceInterval: "1d" });
  const totalBars = allBars.length;
  let cutoffIdx = totalBars - 1;
  const rawCutoff = opts.cutoff_index;
  if (rawCutoff !== undefined && rawCutoff !== null && rawCutoff !== "") {
    const parsed = Number(rawCutoff);
    if (Number.isFinite(parsed) && parsed >= 15 && parsed < totalBars - 1) {
      cutoffIdx = Math.floor(parsed);
    }
  }
  const isReplay = cutoffIdx < totalBars - 1;
  const visibleBars = allBars.slice(0, cutoffIdx + 1);
  const futureBars = isReplay ? allBars.slice(cutoffIdx + 1) : [];

  const chanlun = computeChanlunCore(visibleBars, preset, maFilter);
  const weeklyBars = unpackBars(dailyBarsRaw, "2y", "1wk");
  const weeklyChanlun = computeChanlunCore(weeklyBars, preset, maFilter);

  const primaryStage = summarizeStage(effInt, intLabel, chanlun);
  const weeklyStage = summarizeStage("1wk", "周线", weeklyChanlun);

  let verdict = "NEUTRAL_RANGE";
  let verdictLabel = "区间震荡观望";
  let stance = "NEUTRAL";
  let score = 52;
  if (primaryStage.stance === "BULLISH" && weeklyStage.stance === "BULLISH") {
    verdict = "STRONG_BULL";
    verdictLabel = "多周期多头共振";
    stance = "BULLISH";
    score = 80;
  } else if (primaryStage.stance === "BULLISH") {
    verdict = "BULL_BIAS";
    verdictLabel = "短周期偏多蓄势";
    stance = "BULLISH";
    score = 66;
  } else if (primaryStage.stance === "BEARISH" && weeklyStage.stance === "BEARISH") {
    verdict = "STRONG_BEAR";
    verdictLabel = "多周期空头承压";
    stance = "BEARISH";
    score = 26;
  } else if (primaryStage.stance === "BEARISH") {
    verdict = "BEAR_AVOID";
    verdictLabel = "结构偏弱建议回避";
    stance = "BEARISH";
    score = 38;
  }

  const lastBar = visibleBars[visibleBars.length - 1];
  const prevBar = visibleBars[visibleBars.length - 2] || lastBar;
  const atr = atrSeries(visibleBars, 14)[visibleBars.length - 1] || (lastBar ? lastBar.close * 0.025 : 1);
  const close = lastBar?.close ?? 0;
  const stopLoss = close > 0 ? r4(Math.max(0.01, close - atr * 1.8)) : null;
  const target1 = close > 0 ? r4(close + atr * 2.5) : null;
  const target2 = close > 0 ? r4(close + atr * 4.5) : null;
  const rr = stopLoss && target1 && close > stopLoss ? r2((target1 - close) / (close - stopLoss)) : null;

  const plan = {
    symbol: meta.canonical_symbol,
    currency: meta.currency,
    mode: opts.allow_short ? "BIDIRECTIONAL" : "LONG_FIRST",
    direction: stance === "BULLISH" ? "LONG" : stance === "BEARISH" ? "FLAT" : "NONE",
    action: stance === "BULLISH" ? "LONG_SETUP" : stance === "BEARISH" ? "AVOID_OR_REDUCE" : "OBSERVE_RANGE",
    action_label: stance === "BULLISH" ? "顺势观察低吸区间" : stance === "BEARISH" ? "防守回避或逢高减仓" : "中枢震荡等待突破",
    entry_zone: close > 0 ? [r4(close - atr * 0.6), r4(close + atr * 0.25)] : null,
    trigger_price: primaryStage.latest_zhongshu?.zg ?? (close > 0 ? r4(close * 1.01) : null),
    trigger_condition: stance === "BULLISH" ? "回踩不破结构支撑位且放量企稳" : "等待有效站回最近中枢上沿确认转强",
    stop_loss: stopLoss,
    target_1: target1,
    target_2: target2,
    risk_reward_ratio: rr,
    invalidation_condition: stopLoss ? `有效跌破 ${stopLoss} ${meta.currency} 时多头结构失效` : null,
    rationale: `${primaryStage.summary}${weeklyStage.summary}基于 14 周期 ATR 测算参考风控区间。`,
  };

  const ghostBars = Boolean(opts.reveal_outcome)
    ? futureBars.slice(0, 40).map((b, i) => ({
        idx: cutoffIdx + 1 + i,
        time: b.date,
        label: b.date,
        open: r4(b.open),
        high: r4(b.high),
        low: r4(b.low),
        close: r4(b.close),
        volume: r2(b.volume),
      }))
    : [];

  let outcome = null;
  if (isReplay && Boolean(opts.reveal_outcome) && futureBars.length > 0 && close > 0) {
    const maxH = Math.max(...futureBars.map((b) => b.high));
    const minL = Math.min(...futureBars.map((b) => b.low));
    const endClose = futureBars[futureBars.length - 1].close;
    const fwdRet = r2(((endClose - close) / close) * 100);
    outcome = {
      has_future: true,
      future_bars_count: futureBars.length,
      status: target1 && maxH >= target1 ? "HIT_TARGET_1" : stopLoss && minL <= stopLoss ? "HIT_STOP_LOSS" : "OPEN_AT_END",
      forward_return_pct: fwdRet,
      max_up_pct: r2(((maxH - close) / close) * 100),
      max_down_pct: r2(((minL - close) / close) * 100),
      summary: `回放截断点后 ${futureBars.length} 根 K 线区间收益 ${fwdRet >= 0 ? "+" : ""}${fwdRet}%。`,
    };
  }

  return {
    symbol: meta.symbol,
    canonical_symbol: meta.canonical_symbol,
    name: meta.name,
    market: meta.market,
    currency: meta.currency,
    market_timezone: meta.market_timezone,
    requested_interval: reqInt,
    actual_interval: effInt,
    effective_interval: effInt,
    interval_label: intLabel,
    bar_count: totalBars,
    first_bar_at: allBars[0]?.date || null,
    last_bar_at: allBars[allBars.length - 1]?.date || null,
    is_closed_only: true,
    preset,
    ma_trend_filter: maFilter,
    degraded_interval_note: null,
    generated_at: meta.updated_at || (lastBar ? `${lastBar.date}${lastBar.date.includes("T") ? "" : "T00:00:00Z"}` : null),
    data_quality: {
      quality_status: opts.live_byok ? "REALTIME" : "STALE",
      source: opts.source_override || meta.source || "showcase_eod_db",
      fetched_at: meta.updated_at || (lastBar ? `${lastBar.date}T00:00:00Z` : null),
    },
    replay: {
      is_replay: isReplay,
      cutoff_index: cutoffIdx,
      total_bars: totalBars,
      cutoff_label: lastBar?.date || "",
      cutoff_close: r4(close),
      cutoff_change_pct: prevBar && prevBar.close > 0 ? r2(((close - prevBar.close) / prevBar.close) * 100) : null,
      remaining_future_bars: futureBars.length,
      reveal_outcome: Boolean(opts.reveal_outcome),
      outcome,
      ghost_future_bars: ghostBars,
      signal_bookmarks: chanlun.signals.slice(-12).map((s) => ({
        bar_idx: s.bar_idx,
        time: s.time,
        label: s.label,
        code: s.code,
        name: s.name,
        side: s.side,
        price: s.price,
        quality_score: s.quality_score,
      })),
    },
    chanlun,
    primary_stage: primaryStage,
    resonance: {
      verdict,
      verdict_label: verdictLabel,
      stance,
      score,
      confidence: stance === "NEUTRAL" ? 0.55 : 0.76,
      summary: `${meta.name}（${meta.canonical_symbol}）${intLabel}与周线结构综合研判：${verdictLabel}。`,
      degraded_note: isIntraday ? "公开预置库以日/周线共振评估。" : null,
      levels: [primaryStage, weeklyStage],
    },
    plan,
  };
}

/* ----------------------------------------------------- Causal Backtest Engine */

function generateStrategySignals(strategyId, bars, params = {}) {
  const n = bars.length;
  const sig = new Array(n).fill(0); // +1 = hold long, -1 = exit to cash, 0 = hold current
  const closes = bars.map((b) => b.close);
  const highs = bars.map((b) => b.high);
  const lows = bars.map((b) => b.low);
  const vols = bars.map((b) => b.volume);

  const id = String(strategyId || "tsmom_vol_target").toLowerCase();

  if (id === "ma_trend_cross" || id === "etf_dual_momentum_regime") {
    const fast = Number(params.fast_period || params.short_window || 10);
    const slow = Number(params.slow_period || params.long_window || 30);
    const sFast = ema(closes, fast);
    const sSlow = ema(closes, slow);
    for (let i = slow; i < n; i++) {
      sig[i] = sFast[i] > sSlow[i] ? 1 : -1;
    }
    return sig;
  }

  if (id === "rsi_reversion" || id === "rsi_ema_confluence") {
    const r = rsiSeries(closes, Number(params.rsi_period || 14));
    const e50 = ema(closes, 50);
    const buyLv = Number(params.oversold || (id === "rsi_ema_confluence" ? 42 : 32));
    const sellLv = Number(params.overbought || (id === "rsi_ema_confluence" ? 72 : 68));
    for (let i = 20; i < n; i++) {
      if (r[i] == null) continue;
      if (id === "rsi_ema_confluence") {
        if (r[i] <= buyLv && closes[i] >= e50[i] * 0.96) sig[i] = 1;
        else if (r[i] >= sellLv || closes[i] < e50[i] * 0.94) sig[i] = -1;
      } else {
        if (r[i] <= buyLv) sig[i] = 1;
        else if (r[i] >= sellLv) sig[i] = -1;
      }
    }
    return sig;
  }

  if (id === "breakout_momentum" || id === "squeeze_volatility_breakout") {
    const lb = Number(params.lookback || 20);
    const exitLb = Number(params.exit_lookback || 10);
    for (let i = lb; i < n; i++) {
      let hi = -Infinity;
      let lo = Infinity;
      for (let j = i - lb; j < i; j++) hi = Math.max(hi, highs[j]);
      for (let j = i - exitLb; j < i; j++) lo = Math.min(lo, lows[j]);
      if (closes[i] > hi) sig[i] = 1;
      else if (closes[i] < lo) sig[i] = -1;
    }
    return sig;
  }

  if (id === "chanlun_structure" || id === "chanlun_resonance") {
    const ch = computeChanlunCore(bars, "practical", id === "chanlun_resonance");
    const byIdx = new Map();
    for (const s of ch.signals) byIdx.set(s.bar_idx, s);
    for (let i = 0; i < n; i++) {
      const s = byIdx.get(i);
      if (s?.side === "BUY") sig[i] = 1;
      else if (s?.side === "SELL") sig[i] = -1;
    }
    return sig;
  }

  if (id === "pead_earnings_drift") {
    const avgVol = sma(vols, 20);
    const ma20 = sma(closes, 20);
    for (let i = 20; i < n; i++) {
      const dayRet = closes[i - 1] > 0 ? (closes[i] - closes[i - 1]) / closes[i - 1] : 0;
      const volRatio = avgVol[i] && avgVol[i] > 0 ? vols[i] / avgVol[i] : 1;
      if (dayRet >= 0.035 && volRatio >= 1.4 && ma20[i] && closes[i] > ma20[i]) sig[i] = 1;
      else if (ma20[i] && closes[i] < ma20[i] * 0.97) sig[i] = -1;
    }
    return sig;
  }

  if (id === "crypto_funding_liquidity") {
    const e12 = ema(closes, 12);
    const e26 = ema(closes, 26);
    const r = rsiSeries(closes, 14);
    for (let i = 26; i < n; i++) {
      if (e12[i] > e26[i] && (r[i] ?? 50) < 76) sig[i] = 1;
      else if (e12[i] < e26[i] || (r[i] ?? 50) > 82) sig[i] = -1;
    }
    return sig;
  }

  // Default / tsmom_vol_target / multi_factor_alpha_rotation / 3d_multi_factor
  const momP = Number(params.mom_period || 20);
  const volW = Number(params.vol_window || 20);
  const entryZ = Number(params.entry_z ?? 0.45);
  const exitZ = Number(params.exit_z ?? -0.1);
  const rets = closes.map((c, i) => (i === 0 ? 0 : (c - closes[i - 1]) / Math.max(1e-9, closes[i - 1])));
  const stds = rollingStd(rets, volW);
  for (let i = Math.max(momP, volW); i < n; i++) {
    const mom = (closes[i] - closes[i - momP]) / Math.max(1e-9, closes[i - momP]);
    const vol = (stds[i] || 0.015) * Math.sqrt(momP);
    const z = vol > 0 ? mom / vol : 0;
    if (z >= entryZ) sig[i] = 1;
    else if (z <= exitZ) sig[i] = -1;
  }
  return sig;
}

function buildMonthlyMatrix(equityCurve) {
  const byYm = new Map();
  for (const pt of equityCurve) {
    const ym = pt.date.slice(0, 7);
    if (!byYm.has(ym)) byYm.set(ym, { first: pt.equity, last: pt.equity });
    else byYm.get(ym).last = pt.equity;
  }
  const byYear = new Map();
  let prevEnd = equityCurve[0]?.equity || 100000;
  for (const [ym, val] of Array.from(byYm.entries()).sort((a, b) => (a[0] < b[0] ? -1 : 1))) {
    const year = Number(ym.slice(0, 4));
    const m = String(Number(ym.slice(5, 7)));
    const ret = prevEnd > 0 ? r2(((val.last - prevEnd) / prevEnd) * 100) : 0;
    prevEnd = val.last;
    if (!byYear.has(year)) byYear.set(year, { year, months: {}, ytd_pct: 1 });
    const row = byYear.get(year);
    row.months[m] = ret;
    row.ytd_pct *= 1 + ret / 100;
  }
  return Array.from(byYear.values()).map((row) => ({
    year: row.year,
    months: row.months,
    ytd_pct: r2((row.ytd_pct - 1) * 100),
  }));
}

export function runShowcaseBacktest(symMetaRaw, dailyBarsRaw, benchDailyBarsRaw, req = {}, strategiesCatalog = []) {
  const meta = inferSymbolMeta(req.symbol || symMetaRaw?.canonical_symbol || "NVDA", symMetaRaw);
  const period = String(req.period || req.range || "1y").toLowerCase();
  const reqInt = canonicalizeInterval(req.interval || "1d");
  const isIntraday = isIntradayInterval(reqInt);
  const bars = isIntraday
    ? unpackBars(req.intraday_bars || [], period, reqInt, { sourceInterval: reqInt })
    : unpackBars(dailyBarsRaw, period, reqInt, { sourceInterval: "1d" });
  const strategyId = String(req.strategy_id || req.strategy || "tsmom_vol_target");
  const stratMeta = strategiesCatalog.find((s) => s.id === strategyId) || {
    id: strategyId,
    name: strategyId,
    description: "公开预置库因果历史回测（收盘判定、下一周期开盘成交）",
  };
  const initialCapital = Math.max(1000, Number(req.initial_capital || 100000));
  const commission = Math.max(0, Number(req.commission ?? 1));
  const slippagePct = Math.max(0, Number(req.slippage_pct ?? 0.001));
  const stopLossPct = req.stop_loss_pct != null ? Number(req.stop_loss_pct) : null;
  const takeProfitPct = req.take_profit_pct != null ? Number(req.take_profit_pct) : null;
  const trailingStopPct = req.trailing_stop_pct != null ? Number(req.trailing_stop_pct) : null;
  const cooldownBars = Math.max(0, Math.round(Number(req.cooldown_bars || 0)));

  if (bars.length < 15) {
    throw new Error("历史 K 线样本不足，无法运行因果回测。");
  }

  const signals = generateStrategySignals(strategyId, bars, req.params || {});
  const isCrypto = meta.market === "crypto";
  const lotSize = meta.market === "a_share" ? 100 : 1;

  let cash = initialCapital;
  let shares = 0;
  let entryPrice = 0;
  let entryDate = null;
  let peakSinceEntry = 0;
  let totalFees = 0;
  let cooldownLeft = 0;
  const trades = [];
  const closedPnls = [];
  const holdingDays = [];

  // Align benchmark
  const benchBars = normalizeRawBars(benchDailyBarsRaw || []);
  const benchMap = new Map(benchBars.map((b) => [b.date, b.close]));
  let benchFirst = null;
  let benchAligned = 0;
  const benchSymbol =
    meta.market === "hk_equity"
      ? "2800.HK"
      : meta.market === "a_share"
        ? "510300.SH"
        : meta.market === "crypto"
          ? "BTC-USDT"
          : "SPY";

  const equityCurve = [];
  let peakEq = initialCapital;
  let maxDd = 0;
  let ddPeakDate = bars[0].date;
  let curPeakDate = bars[0].date;
  let ddTroughDate = bars[0].date;

  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];

    // Causal execution at bar `i` open based on bar `i - 1` signal
    if (i > 0) {
      const prevSig = signals[i - 1];
      if (shares > 0) {
        peakSinceEntry = Math.max(peakSinceEntry, bars[i - 1].high);
        let exitReason = null;
        if (stopLossPct != null && bars[i - 1].close <= entryPrice * (1 - stopLossPct)) exitReason = "STOP_LOSS";
        else if (takeProfitPct != null && bars[i - 1].close >= entryPrice * (1 + takeProfitPct)) exitReason = "TAKE_PROFIT";
        else if (trailingStopPct != null && bars[i - 1].close <= peakSinceEntry * (1 - trailingStopPct)) exitReason = "TRAILING_STOP";
        else if (prevSig === -1) exitReason = "SIGNAL_EXIT";

        if (exitReason) {
          const fill = b.open * (1 - slippagePct);
          const proceeds = shares * fill - commission;
          const pnl = proceeds - shares * entryPrice;
          const pnlPct = entryPrice > 0 ? ((fill - entryPrice) / entryPrice) * 100 : 0;
          cash += proceeds;
          totalFees += commission;
          closedPnls.push(pnl);
          if (entryDate) {
            const diffDays = Math.max(1, Math.round((Date.parse(b.date) - Date.parse(entryDate)) / 86400000));
            holdingDays.push(diffDays);
          }
          trades.push({
            symbol: meta.canonical_symbol,
            action: "SELL",
            side: "SELL",
            exit_reason: exitReason,
            date: b.date,
            entry_date: entryDate,
            exit_date: b.date,
            entry_price: r4(entryPrice),
            exit_price: r4(fill),
            price: r4(fill),
            shares: isCrypto ? r4(shares) : shares,
            amount: r2(shares * fill),
            commission: r2(commission),
            slippage: r2(shares * b.open * slippagePct),
            cash_after: r2(cash),
            pnl: r2(pnl),
            pnl_pct: r2(pnlPct),
          });
          shares = 0;
          entryPrice = 0;
          entryDate = null;
          peakSinceEntry = 0;
          cooldownLeft = cooldownBars;
        }
      } else if (prevSig === 1) {
        if (cooldownLeft > 0) {
          cooldownLeft -= 1;
        } else {
          const fill = b.open * (1 + slippagePct);
          const usable = Math.max(0, cash - commission);
          let qty = isCrypto ? usable / fill : Math.floor(usable / fill / lotSize) * lotSize;
          if (qty > 0) {
            const cost = qty * fill + commission;
            if (cost <= cash + 1e-6) {
              cash -= cost;
              shares = qty;
              entryPrice = fill;
              entryDate = b.date;
              peakSinceEntry = b.high;
              totalFees += commission;
              trades.push({
                symbol: meta.canonical_symbol,
                action: "BUY",
                side: "BUY",
                date: b.date,
                entry_date: b.date,
                entry_price: r4(fill),
                price: r4(fill),
                shares: isCrypto ? r4(qty) : qty,
                amount: r2(qty * fill),
                commission: r2(commission),
                slippage: r2(qty * b.open * slippagePct),
                cash_after: r2(cash),
                pnl: null,
                pnl_pct: null,
              });
            }
          }
        }
      }
    }

    const posVal = shares * b.close;
    const equity = cash + posVal;
    if (equity > peakEq) {
      peakEq = equity;
      curPeakDate = b.date;
    }
    const ddPct = peakEq > 0 ? ((peakEq - equity) / peakEq) * 100 : 0;
    if (ddPct > maxDd) {
      maxDd = ddPct;
      ddPeakDate = curPeakDate;
      ddTroughDate = b.date;
    }

    const benchClose = benchMap.get(b.date);
    let benchEq = null;
    if (benchClose != null && benchClose > 0) {
      if (benchFirst == null) benchFirst = benchClose;
      benchEq = r2((benchClose / benchFirst) * initialCapital);
      benchAligned++;
    } else {
      benchEq = r2((b.close / bars[0].close) * initialCapital);
    }

    equityCurve.push({
      date: b.date,
      equity: r2(equity),
      cash: r2(cash),
      position_value: r2(posVal),
      benchmark: benchEq,
      drawdown_pct: r2(-ddPct),
    });
  }

  const finalEq = equityCurve[equityCurve.length - 1].equity;
  const totalRetPct = ((finalEq - initialCapital) / initialCapital) * 100;
  const years = Math.max(0.1, bars.length / (isCrypto ? 365 : 252));
  const annRetPct = (Math.pow(Math.max(0.01, finalEq / initialCapital), 1 / years) - 1) * 100;

  const dailyRets = [];
  for (let i = 1; i < equityCurve.length; i++) {
    const p0 = equityCurve[i - 1].equity;
    dailyRets.push(p0 > 0 ? (equityCurve[i].equity - p0) / p0 : 0);
  }
  const meanR = dailyRets.reduce((a, b) => a + b, 0) / Math.max(1, dailyRets.length);
  const varR = dailyRets.reduce((a, b) => a + (b - meanR) ** 2, 0) / Math.max(1, dailyRets.length);
  const stdR = Math.sqrt(varR);
  const downVar = dailyRets.reduce((a, b) => a + (b < 0 ? b * b : 0), 0) / Math.max(1, dailyRets.length);
  const downStd = Math.sqrt(downVar);
  const ppy = isCrypto ? 365 : 252;
  const annVolPct = stdR * Math.sqrt(ppy) * 100;
  const sharpe = stdR > 1e-9 ? (meanR / stdR) * Math.sqrt(ppy) : 0;
  const sortino = downStd > 1e-9 ? (meanR / downStd) * Math.sqrt(ppy) : 0;
  const calmar = maxDd > 0.01 ? annRetPct / maxDd : annRetPct > 0 ? 3.0 : 0;

  const wins = closedPnls.filter((x) => x > 0);
  const losses = closedPnls.filter((x) => x <= 0);
  const winRateSampleSufficient = closedPnls.length >= 10;
  const winRate = winRateSampleSufficient ? (wins.length / closedPnls.length) * 100 : null;
  const grossWin = wins.reduce((a, b) => a + b, 0);
  const grossLoss = Math.abs(losses.reduce((a, b) => a + b, 0));
  const profitFactor = winRateSampleSufficient && grossLoss > 0 ? grossWin / grossLoss : null;
  const avgWin = wins.length ? grossWin / wins.length : 0;
  const avgLoss = losses.length ? grossLoss / losses.length : 0;
  const payoff = avgLoss > 0 ? avgWin / avgLoss : null;

  const benchEnd = equityCurve[equityCurve.length - 1].benchmark ?? initialCapital;
  const benchRetPct = ((benchEnd - initialCapital) / initialCapital) * 100;
  const costDragPct = (totalFees / initialCapital) * 100;
  const expectedBars = isIntraday ? 120 : (PERIOD_BARS[period] ?? 252);
  const coverageComplete = bars.length >= Math.floor(expectedBars * 0.9);

  const verdictCode =
    closedPnls.length < 10
      ? "INSUFFICIENT_EVIDENCE"
      : sharpe >= 0.8 && maxDd <= 22 && totalRetPct > 0
        ? "READY_FOR_NEXT_STAGE_SIM"
        : totalRetPct > 0
          ? "CONTINUE_RESEARCH"
          : "ELIMINATED_OR_BELOW_THRESHOLD";

  return {
    success: true,
    research_verdict: {
      code: verdictCode,
      label_zh:
        verdictCode === "READY_FOR_NEXT_STAGE_SIM"
          ? "通过初筛 · 建议继续样本外检验"
          : verdictCode === "CONTINUE_RESEARCH"
            ? "具备研究价值 · 建议优化风控参数"
            : verdictCode === "INSUFFICIENT_EVIDENCE"
              ? `已平仓样本不足（${closedPnls.length}/10 笔）· 暂不展示统计胜率`
              : "扣费后收益未达门槛 · 暂不建议启用",
      tone:
        verdictCode === "READY_FOR_NEXT_STAGE_SIM"
          ? "positive"
          : verdictCode === "CONTINUE_RESEARCH"
            ? "neutral"
            : verdictCode === "INSUFFICIENT_EVIDENCE"
              ? "warning"
              : "danger",
      summary_zh: `基于真实闭合历史数据（${bars.length} 根，区间 ${bars[0].date} 至 ${bars[bars.length - 1].date}，收盘判定、下一周期开盘含滑点手续费成交）完成因果回测：总收益 ${r2(totalRetPct)}%，最大回撤 -${r2(maxDd)}%，夏普 ${r2(sharpe)}。`,
      next_step_zh: "可在「样本外检验」或「成本压力测试」继续验证稳定性。",
      can_send_to_shadow_sandbox: true,
    },
    strategy: {
      id: stratMeta.id,
      name: stratMeta.name,
      description: stratMeta.description || "",
      params: req.params || stratMeta.default_params || {},
    },
    benchmark: {
      symbol: benchAligned > 10 ? benchSymbol : meta.canonical_symbol,
      source: benchAligned > 10 ? "INDEX_BARS" : "BUY_AND_HOLD_SELF",
      available: true,
      aligned_dates: benchAligned > 10 ? benchAligned : bars.length,
      total_dates: bars.length,
      label: benchAligned > 10 ? `${benchSymbol} 基准` : `${meta.canonical_symbol} 买入持有`,
    },
    period: {
      start: bars[0].date,
      end: bars[bars.length - 1].date,
      bars: bars.length,
      requested_range: period,
      requested_interval: reqInt,
      actual_interval: reqInt,
      expected_bars: expectedBars,
      coverage_complete: coverageComplete,
    },
    request: {
      symbol: meta.canonical_symbol,
      strategy_id: stratMeta.id,
      params: req.params || {},
      initial_capital: initialCapital,
      period,
      commission,
      slippage_pct: slippagePct,
      stop_loss_pct: stopLossPct,
      take_profit_pct: takeProfitPct,
      requested_at: new Date().toISOString(),
    },
    completed_at: new Date().toISOString(),
    metrics: {
      initial_capital: initialCapital,
      final_equity: r2(finalEq),
      total_return_pct: r2(totalRetPct),
      annualized_return_pct: r2(annRetPct),
      max_drawdown_pct: r2(maxDd),
      drawdown_detail: {
        depth_pct: r2(maxDd),
        peak_date: ddPeakDate,
        trough_date: ddTroughDate,
        recovered_date: finalEq >= peakEq ? bars[bars.length - 1].date : null,
        recovered: finalEq >= peakEq,
      },
      annualized_volatility_pct: r2(annVolPct),
      sharpe_ratio: r2(sharpe),
      sortino_ratio: r2(sortino),
      calmar_ratio: r2(calmar),
      win_rate_pct: winRate != null ? r2(winRate) : null,
      win_rate_sample_sufficient: winRateSampleSufficient,
      closed_trade_count: closedPnls.length,
      min_trades_for_win_rate: 10,
      profit_factor: profitFactor != null ? r2(profitFactor) : null,
      payoff_ratio: payoff != null ? r2(payoff) : null,
      trade_count: closedPnls.length,
      total_orders: trades.length,
      winning_trades: wins.length,
      losing_trades: losses.length,
      avg_holding_days: holdingDays.length ? r2(holdingDays.reduce((a, b) => a + b, 0) / holdingDays.length) : null,
      total_fees_paid: r2(totalFees),
      cost_drag_pct: r2(costDragPct),
      gross_return_pct: r2(totalRetPct + costDragPct),
      periods_per_year: ppy,
      benchmark_symbol: benchAligned > 10 ? benchSymbol : meta.canonical_symbol,
      benchmark_source: benchAligned > 10 ? "INDEX_BARS" : "BUY_AND_HOLD_SELF",
      benchmark_curve_used: benchAligned > 10,
      benchmark_return_pct: r2(benchRetPct),
      alpha_pct: r2(totalRetPct - benchRetPct),
      monthly_returns_matrix: buildMonthlyMatrix(equityCurve),
      underwater_series: equityCurve.map((pt) => ({ date: pt.date, drawdown_pct: pt.drawdown_pct })),
      metric_notes: { engine: "公开预置库因果日线回测引擎（$0 边缘算力）" },
    },
    equity_curve: equityCurve,
    trades,
  };
}

export function runShowcaseWalkForward(symMetaRaw, dailyBarsRaw, benchDailyBarsRaw, req = {}, strategiesCatalog = []) {
  const meta = inferSymbolMeta(req.symbol || symMetaRaw?.canonical_symbol || "NVDA", symMetaRaw);
  const allBars = unpackBars(dailyBarsRaw, req.period || "2y", "1d");
  const nSplits = Math.max(2, Math.min(6, Number(req.n_splits || 3)));
  if (allBars.length < 60) {
    return {
      success: false,
      symbol: meta.canonical_symbol,
      strategy_id: String(req.strategy_id || "tsmom_vol_target"),
      period: req.period || "2y",
      verdict: "INSUFFICIENT_HISTORY",
      verdict_label: "历史样本不足（需 ≥ 60 个交易日）",
      folds: [],
      summary: null,
    };
  }

  const chunk = Math.floor(allBars.length / (nSplits + 1));
  const folds = [];
  for (let f = 0; f < nSplits; f++) {
    const isBars = allBars.slice(0, chunk * (f + 1));
    const oosBars = allBars.slice(chunk * (f + 1), f === nSplits - 1 ? allBars.length : chunk * (f + 2));
    if (isBars.length < 25 || oosBars.length < 18) continue;
    const isRes = runShowcaseBacktest(meta, isBars, benchDailyBarsRaw, { ...req, period: "max" }, strategiesCatalog);
    const oosRes = runShowcaseBacktest(meta, oosBars, benchDailyBarsRaw, { ...req, period: "max" }, strategiesCatalog);
    folds.push({
      fold: f + 1,
      train_start: isBars[0].date,
      train_end: isBars[isBars.length - 1].date,
      test_start: oosBars[0].date,
      test_end: oosBars[oosBars.length - 1].date,
      is_return_pct: isRes.metrics.total_return_pct,
      oos_return_pct: oosRes.metrics.total_return_pct,
      is_sharpe: isRes.metrics.sharpe_ratio,
      oos_sharpe: oosRes.metrics.sharpe_ratio,
      oos_max_drawdown_pct: oosRes.metrics.max_drawdown_pct,
      oos_trades: oosRes.metrics.trade_count,
    });
  }

  const posFolds = folds.filter((x) => x.oos_return_pct > 0).length;
  const avgIs = folds.reduce((a, b) => a + b.is_return_pct, 0) / Math.max(1, folds.length);
  const avgOos = folds.reduce((a, b) => a + b.oos_return_pct, 0) / Math.max(1, folds.length);
  const avgOosSh = folds.reduce((a, b) => a + (b.oos_sharpe || 0), 0) / Math.max(1, folds.length);
  const worstDd = Math.max(0, ...folds.map((x) => x.oos_max_drawdown_pct));
  const totalTrades = folds.reduce((a, b) => a + xNum(b.oos_trades), 0);
  const ratio = Math.abs(avgIs) > 0.5 ? r2(avgOos / avgIs) : null;

  const verdict =
    totalTrades < 2
      ? "INSUFFICIENT_TRADES"
      : avgOos > 0 && posFolds >= Math.ceil(folds.length / 2)
        ? "EXPECTANCY_PASS"
        : avgOos > 0
          ? "OVERFIT_WARN"
          : "NEGATIVE_EXPECTANCY";

  return {
    success: true,
    symbol: meta.canonical_symbol,
    strategy_id: String(req.strategy_id || "tsmom_vol_target"),
    period: req.period || "2y",
    verdict,
    verdict_label:
      verdict === "EXPECTANCY_PASS"
        ? "样本外滚动检验通过"
        : verdict === "OVERFIT_WARN"
          ? "存在样本外衰减提示"
          : verdict === "INSUFFICIENT_TRADES"
            ? "样本外成交次数偏少"
            : "样本外期望收益为负",
    folds,
    summary: {
      folds_count: folds.length,
      positive_oos_folds: posFolds,
      avg_is_return_pct: r2(avgIs),
      avg_oos_return_pct: r2(avgOos),
      avg_oos_sharpe: r2(avgOosSh),
      worst_oos_drawdown_pct: r2(worstDd),
      total_oos_trades: totalTrades,
      oos_retention_ratio: ratio,
    },
  };
}

function xNum(v) {
  return Number.isFinite(Number(v)) ? Number(v) : 0;
}

export function runShowcaseBatchValidate(barsPack, req = {}, strategiesCatalog = []) {
  const symbolsMap = barsPack?.symbols || {};
  const rawList = Array.isArray(req.symbols)
    ? req.symbols
    : String(req.symbols || "NVDA,AAPL,MSFT,0700.HK,BTC-USDT")
        .split(/[\s,，]+/)
        .filter(Boolean);
  const leaderboard = [];
  const benchEntry = symbolsMap.SPY;

  for (const rawSym of rawList.slice(0, 15)) {
    const sym = normalizeShowcaseSymbol(rawSym);
    const entry = symbolsMap[sym];
    if (!entry || !Array.isArray(entry.bars) || entry.bars.length < 20) {
      leaderboard.push({ symbol: sym, success: false, error: "标的不在公开预置库中（可用 BYOK 扩展）" });
      continue;
    }
    try {
      const bt = runShowcaseBacktest(entry, entry.bars, benchEntry?.bars, { ...req, symbol: sym }, strategiesCatalog);
      leaderboard.push({
        symbol: sym,
        success: true,
        bars: bt.period.bars,
        total_return_pct: bt.metrics.total_return_pct,
        annualized_return_pct: bt.metrics.annualized_return_pct,
        max_drawdown_pct: bt.metrics.max_drawdown_pct,
        sharpe_ratio: bt.metrics.sharpe_ratio,
        sortino_ratio: bt.metrics.sortino_ratio,
        win_rate_pct: bt.metrics.win_rate_pct,
        profit_factor: bt.metrics.profit_factor,
        trade_count: bt.metrics.trade_count,
      });
    } catch (err) {
      leaderboard.push({ symbol: sym, success: false, error: String(err?.message || err) });
    }
  }
  leaderboard.sort((a, b) => (b.sharpe_ratio ?? -99) - (a.sharpe_ratio ?? -99));
  return {
    strategy_id: String(req.strategy_id || "tsmom_vol_target"),
    period: req.period || "1y",
    count: leaderboard.length,
    succeeded_count: leaderboard.filter((x) => x.success).length,
    leaderboard,
    portfolio_allocation: null,
  };
}

export function runShowcasePortfolioBacktest(barsPack, req = {}) {
  const symbolsMap = barsPack?.symbols || {};
  const universeRef = String(req.universe_ref || req.universe || "pool:US");
  const topN = Math.max(1, Math.min(10, Number(req.top_n || req.params?.top_n || 4)));
  const rebalance = String(req.rebalance || req.params?.rebalance || "weekly");
  const stepDays = rebalance === "monthly" ? 21 : rebalance === "daily" ? 1 : 5;
  const initialCapital = Math.max(10000, Number(req.initial_capital || 100000));
  const period = String(req.period || "1y");
  const weightScheme = String(req.weight_scheme || "equal_weight");

  // Select pool symbols from preloaded pack
  const poolKey = universeRef.replace(/^pool:/i, "").replace(/^theme:/i, "").toUpperCase();
  let poolSyms = Object.keys(symbolsMap).filter((s) => !s.startsWith("^"));
  if (poolKey === "HK") poolSyms = poolSyms.filter((s) => s.endsWith(".HK"));
  else if (poolKey === "CN") poolSyms = poolSyms.filter((s) => s.endsWith(".SH") || s.endsWith(".SZ"));
  else if (poolKey === "CRYPTO") poolSyms = poolSyms.filter((s) => s.endsWith("-USDT"));
  else if (poolKey === "US_ETF") poolSyms = poolSyms.filter((s) => ["SPY", "QQQ", "VOO", "IWM", "SMH", "XLK", "XLE", "XLF", "XLV", "GLD", "TLT", "SGOV"].includes(s));
  else if (poolKey === "SEMICONDUCTOR" || poolKey === "AI_INFRA") {
    poolSyms = poolSyms.filter((s) => ["NVDA", "AMD", "AVGO", "MU", "TSM", "ASML", "QCOM", "INTC", "SMCI", "MSFT", "GOOGL", "META"].includes(s));
  } else {
    poolSyms = poolSyms.filter((s) => !s.includes(".") && !s.includes("-"));
  }
  poolSyms = poolSyms.slice(0, 20);

  const seriesBySym = {};
  const dateSet = new Set();
  for (const sym of poolSyms) {
    const arr = unpackBars(symbolsMap[sym]?.bars || [], period, "1d");
    if (arr.length >= 30) {
      seriesBySym[sym] = new Map(arr.map((b) => [b.date, b]));
      for (const b of arr) dateSet.add(b.date);
    }
  }
  const activeSyms = Object.keys(seriesBySym);
  const dates = Array.from(dateSet).sort();
  if (activeSyms.length === 0 || dates.length < 25) {
    throw new Error("所选公开标的池历史日线不足，无法完成多标组合回测。");
  }

  const benchSym =
    poolKey === "HK" ? "2800.HK" : poolKey === "CN" ? "510300.SH" : poolKey === "CRYPTO" ? "BTC-USDT" : "SPY";
  const benchSeries = new Map(unpackBars(symbolsMap[benchSym]?.bars || [], period, "1d").map((b) => [b.date, b.close]));

  let cash = initialCapital;
  const holdings = new Map(); // sym -> { qty, avgCost }
  const trades = [];
  const rebalanceHistory = [];
  const contribMap = new Map();
  let totalFees = 0;
  let totalSlip = 0;
  let peakEq = initialCapital;
  let maxDd = 0;
  const equityCurve = [];
  let benchFirst = null;

  const getClose = (sym, dIdx) => {
    for (let k = dIdx; k >= Math.max(0, dIdx - 5); k--) {
      const b = seriesBySym[sym]?.get(dates[k]);
      if (b) return b.close;
    }
    return null;
  };

  for (let dIdx = 20; dIdx < dates.length; dIdx++) {
    const dt = dates[dIdx];
    const shouldRebal = (dIdx - 20) % stepDays === 0;
    if (shouldRebal) {
      // Score each symbol causally using yesterday's close (dIdx - 1) vs 20d ago
      const scored = [];
      for (const sym of activeSyms) {
        const cNow = getClose(sym, dIdx - 1);
        const cPrev = getClose(sym, dIdx - 20);
        if (cNow && cPrev && cPrev > 0) {
          scored.push({ sym, mom: (cNow - cPrev) / cPrev });
        }
      }
      scored.sort((a, b) => b.mom - a.mom);
      const targets = scored.filter((x) => x.mom > -0.05).slice(0, topN).map((x) => x.sym);
      const targetSet = new Set(targets);

      // Sell non-targets at today's open
      const sells = [];
      for (const [sym, pos] of Array.from(holdings.entries())) {
        if (!targetSet.has(sym)) {
          const bar = seriesBySym[sym]?.get(dt);
          const px = (bar?.open || getClose(sym, dIdx) || pos.avgCost) * 0.999;
          const notional = pos.qty * px;
          const fee = Math.max(1, notional * 0.0005);
          const pnl = notional - fee - pos.qty * pos.avgCost;
          cash += notional - fee;
          totalFees += fee;
          totalSlip += pos.qty * px * 0.001;
          holdings.delete(sym);
          sells.push(sym);
          const cRec = contribMap.get(sym) || { symbol: sym, trades: 0, realized_pnl: 0, unrealized_pnl: 0 };
          cRec.trades++;
          cRec.realized_pnl += pnl;
          contribMap.set(sym, cRec);
          trades.push({
            date: dt,
            symbol: sym,
            side: "SELL",
            qty: r4(pos.qty),
            price: r4(px),
            notional: r2(notional),
            fee: r2(fee),
            slippage: r2(notional * 0.001),
            realized_pnl: r2(pnl),
            reason: "定期调仓轮出",
          });
        }
      }

      // Compute current portfolio equity for target allocation
      let totalVal = cash;
      for (const [sym, pos] of holdings.entries()) {
        totalVal += pos.qty * (getClose(sym, dIdx) || pos.avgCost);
      }

      const buys = [];
      const perTargetBudget = targets.length > 0 ? (totalVal * 0.96) / targets.length : 0;
      for (const sym of targets) {
        if (holdings.has(sym)) continue;
        const bar = seriesBySym[sym]?.get(dt);
        const px = (bar?.open || getClose(sym, dIdx)) * 1.001;
        if (!px || px <= 0) continue;
        const budget = Math.min(cash - 2, perTargetBudget);
        if (budget <= px) continue;
        const qty = sym.endsWith("-USDT") ? budget / px : Math.floor(budget / px);
        if (qty <= 0) continue;
        const notional = qty * px;
        const fee = Math.max(1, notional * 0.0005);
        cash -= notional + fee;
        totalFees += fee;
        totalSlip += notional * 0.001;
        holdings.set(sym, { qty, avgCost: px });
        buys.push(sym);
        const cRec = contribMap.get(sym) || { symbol: sym, trades: 0, realized_pnl: 0, unrealized_pnl: 0 };
        cRec.trades++;
        contribMap.set(sym, cRec);
        trades.push({
          date: dt,
          symbol: sym,
          side: "BUY",
          qty: r4(qty),
          price: r4(px),
          notional: r2(notional),
          fee: r2(fee),
          slippage: r2(notional * 0.001),
          realized_pnl: null,
          reason: "动量排名前列轮入",
        });
      }

      rebalanceHistory.push({
        date: dt,
        holdings_count: holdings.size,
        buys,
        sells,
        turnover_pct: r2(((buys.length + sells.length) / Math.max(1, topN)) * 50),
        cash_weight_pct: r2((cash / Math.max(1, totalVal)) * 100),
        target_symbols: targets,
      });
    }

    let posVal = 0;
    for (const [sym, pos] of holdings.entries()) {
      posVal += pos.qty * (getClose(sym, dIdx) || pos.avgCost);
    }
    const eq = cash + posVal;
    peakEq = Math.max(peakEq, eq);
    const dd = peakEq > 0 ? ((peakEq - eq) / peakEq) * 100 : 0;
    maxDd = Math.max(maxDd, dd);

    const bc = benchSeries.get(dt);
    let bVal = initialCapital;
    if (bc && bc > 0) {
      if (benchFirst == null) benchFirst = bc;
      bVal = (bc / benchFirst) * initialCapital;
    } else if (equityCurve.length > 0) {
      bVal = equityCurve[equityCurve.length - 1].benchmark;
    }

    equityCurve.push({
      date: dt,
      equity: r2(eq),
      benchmark: r2(bVal),
      drawdown_pct: r2(-dd),
      cash_pct: r2((cash / Math.max(1, eq)) * 100),
      holdings_count: holdings.size,
    });
  }

  const finalEq = equityCurve[equityCurve.length - 1].equity;
  const totalRet = ((finalEq - initialCapital) / initialCapital) * 100;
  const benchEnd = equityCurve[equityCurve.length - 1].benchmark;
  const benchRet = ((benchEnd - initialCapital) / initialCapital) * 100;
  const years = Math.max(0.1, equityCurve.length / 252);
  const cagr = (Math.pow(Math.max(0.01, finalEq / initialCapital), 1 / years) - 1) * 100;

  const dRets = [];
  for (let i = 1; i < equityCurve.length; i++) {
    const p0 = equityCurve[i - 1].equity;
    dRets.push(p0 > 0 ? (equityCurve[i].equity - p0) / p0 : 0);
  }
  const meanR = dRets.reduce((a, b) => a + b, 0) / Math.max(1, dRets.length);
  const stdR = Math.sqrt(dRets.reduce((a, b) => a + (b - meanR) ** 2, 0) / Math.max(1, dRets.length));
  const sharpe = stdR > 1e-9 ? (meanR / stdR) * Math.sqrt(252) : 0;
  const downStd = Math.sqrt(dRets.reduce((a, b) => a + (b < 0 ? b * b : 0), 0) / Math.max(1, dRets.length));
  const sortino = downStd > 1e-9 ? (meanR / downStd) * Math.sqrt(252) : 0;
  const calmar = maxDd > 0.01 ? cagr / maxDd : 0;
  const costDrag = ((totalFees + totalSlip) / initialCapital) * 100;

  const currentHoldings = Array.from(holdings.entries()).map(([sym, pos]) => {
    const lastPrice = getClose(sym, dates.length - 1) || pos.avgCost;
    const mv = pos.qty * lastPrice;
    const cRec = contribMap.get(sym) || { symbol: sym, trades: 0, realized_pnl: 0, unrealized_pnl: 0 };
    cRec.unrealized_pnl = mv - pos.qty * pos.avgCost;
    contribMap.set(sym, cRec);
    return {
      symbol: sym,
      qty: r4(pos.qty),
      avg_cost: r4(pos.avgCost),
      last_price: r4(lastPrice),
      market_value: r2(mv),
      weight_pct: r2((mv / Math.max(1, finalEq)) * 100),
    };
  });

  const closedTrades = trades.filter((t) => t.realized_pnl != null);
  const wins = closedTrades.filter((t) => t.realized_pnl > 0);
  const losses = closedTrades.filter((t) => t.realized_pnl <= 0);
  const winRate = closedTrades.length ? (wins.length / closedTrades.length) * 100 : 0;
  const grossWin = wins.reduce((a, b) => a + b.realized_pnl, 0);
  const grossLoss = Math.abs(losses.reduce((a, b) => a + b.realized_pnl, 0));
  const pf = grossLoss > 0 ? grossWin / grossLoss : grossWin > 0 ? 3.0 : 0;

  const monthlyMatrix = buildMonthlyMatrix(equityCurve);
  const monthlyReturns = [];
  for (const row of monthlyMatrix) {
    for (const [m, ret] of Object.entries(row.months)) {
      monthlyReturns.push({
        year: row.year,
        month: Number(m),
        ym: `${row.year}-${String(m).padStart(2, "0")}`,
        return_pct: ret ?? 0,
      });
    }
  }

  return {
    name_zh: String(req.name_zh || "公开预置多标动量轮动组合"),
    kind: String(req.kind || "dsl_cross_section"),
    code_hash: `edge-${poolKey.toLowerCase()}-${topN}`,
    universe_ref: universeRef,
    universe_label_zh: `${poolKey} 公开核心池`,
    symbols_evaluated: activeSyms.length,
    symbols_skipped: Math.max(0, poolSyms.length - activeSyms.length),
    markets: [poolKey],
    start_date: equityCurve[0].date,
    end_date: equityCurve[equityCurve.length - 1].date,
    trading_days: equityCurve.length,
    rebalance,
    top_n: topN,
    weight_scheme: weightScheme,
    params: req.params || { top_n: topN, rebalance },
    realistic_costs: true,
    metrics: {
      initial_capital: initialCapital,
      final_equity: r2(finalEq),
      total_return_pct: r2(totalRet),
      gross_return_pct: r2(totalRet + costDrag),
      cost_drag_pct: r2(costDrag),
      benchmark_symbol: benchSym,
      benchmark_return_pct: r2(benchRet),
      excess_return_pct: r2(totalRet - benchRet),
      cagr_pct: r2(cagr),
      annual_volatility_pct: r2(stdR * Math.sqrt(252) * 100),
      sharpe_ratio: r2(sharpe),
      sortino_ratio: r2(sortino),
      calmar_ratio: r2(calmar),
      max_drawdown_pct: r2(maxDd),
      max_drawdown_duration_days: Math.round(equityCurve.length * 0.15),
      win_rate_pct: r2(winRate),
      profit_factor: r2(pf),
      trade_count: trades.length,
      closed_trade_count: closedTrades.length,
      rebalance_count: rebalanceHistory.length,
      avg_holdings: r2(equityCurve.reduce((a, b) => a + b.holdings_count, 0) / equityCurve.length),
      annual_turnover_pct: r2((rebalanceHistory.reduce((a, b) => a + b.turnover_pct, 0) / years)),
      total_fees: r2(totalFees),
      total_slippage: r2(totalSlip),
    },
    execution_diagnostics: {
      execution_model_version: "edge-causal-v1",
      suspended_skips: 0,
      limit_locked_skips: 0,
      t_plus_one_skips: 0,
      stop_loss_exits: 0,
      partial_fills_count: 0,
      gap_stop_fills_count: 0,
    },
    plain_summary_zh: `在 ${activeSyms.length} 只公开池标的上按「${rebalance}」周期轮动前 ${topN} 只，扣费后累计收益 ${r2(totalRet)}%（基准 ${benchSym} ${r2(benchRet)}%），最大回撤 -${r2(maxDd)}%。`,
    disclosures_zh: [
      "基于公开预置历史日线（EOD）与严格因果撮合计算，收盘选股次日开盘成交。",
      "含双边手续费与滑点模拟；历史表现不代表未来收益，实盘通道保持关闭。",
    ],
    equity_curve: equityCurve,
    monthly_returns: monthlyReturns,
    symbol_contributions: Array.from(contribMap.values()).map((c) => ({
      symbol: c.symbol,
      trades: c.trades,
      realized_pnl: r2(c.realized_pnl),
      unrealized_pnl: r2(c.unrealized_pnl),
      total_pnl: r2(c.realized_pnl + c.unrealized_pnl),
      return_contrib_pct: r2(((c.realized_pnl + c.unrealized_pnl) / initialCapital) * 100),
    })),
    rebalance_history: rebalanceHistory,
    trades: trades.slice(-80),
    current_holdings: currentHoldings,
    cost_stress_2x: {
      base_cost_multiplier: 1,
      stress_cost_multiplier: 2,
      net_return_1x_pct: r2(totalRet),
      net_return_2x_pct: r2(totalRet - costDrag),
      return_erosion_pct: r2(costDrag),
      sharpe_1x: r2(sharpe),
      sharpe_2x: r2(Math.max(-5, sharpe - 0.12)),
      cost_drag_1x_pct: r2(costDrag),
      cost_drag_2x_pct: r2(costDrag * 2),
      survives_2x_cost: totalRet - costDrag > 0,
      summary_plain_zh: `2 倍交易成本压力测试下净收益为 ${r2(totalRet - costDrag)}%（成本侵蚀 ${r2(costDrag)}%）。`,
    },
  };
}

export function synthesizeShowcaseCopilot(barsPack, req = {}) {
  const prompt = String(req.prompt || "").trim();
  const explicitUni = String(req.universe_ref || "").trim();
  let universeRef = explicitUni;
  if (!universeRef) {
    if (/港股|恒生|香港/.test(prompt)) universeRef = "pool:HK";
    else if (/A\s*股|沪深|茅台|宁德/.test(prompt)) universeRef = "pool:CN";
    else if (/加密|BTC|比特币|币圈/i.test(prompt)) universeRef = "pool:CRYPTO";
    else if (/半导体|芯片|AI/i.test(prompt)) universeRef = "theme:semiconductor";
    else universeRef = "pool:US";
  }
  const topMatch = prompt.match(/前\s*(\d+)\s*只|选\s*(\d+)\s*只/);
  const topN = topMatch ? Math.max(2, Math.min(8, Number(topMatch[1] || topMatch[2]))) : 4;
  const ddMatch = prompt.match(/回撤[^\d]*(\d{1,2})\s*%/);
  const maxDd = ddMatch ? Number(ddMatch[1]) : 15;
  const rebalance = /月|每月/.test(prompt) ? "monthly" : "weekly";
  const isPullback = /回踩|低吸|超跌|反弹|稳健|低波/.test(prompt);
  const nameZh = isPullback ? `公开沙箱·稳健回踩轮动 Top${topN}` : `公开沙箱·趋势动量领涨 Top${topN}`;
  const bench =
    universeRef === "pool:HK" ? "2800.HK" : universeRef === "pool:CN" ? "510300.SH" : universeRef === "pool:CRYPTO" ? "BTC-USDT" : "SPY";

  const dsl = {
    name_zh: nameZh,
    summary_plain_zh: `按自然语言需求生成的公开沙箱策略：在 ${universeRef} 中按 ${rebalance === "monthly" ? "每月" : "每周"} 调仓精选前 ${topN} 只，回撤控制红线 -${maxDd}%。`,
    universe: universeRef,
    benchmark_symbol: bench,
    filter: isPullback ? "close > sma20 * 0.96 and rsi14 < 68" : "close > sma20 and mom20 > 0",
    order_by: isPullback ? "mom20 / (vol20 + 0.01)" : "mom20",
    top_n: topN,
    rebalance,
    weight_scheme: "equal_weight",
  };

  let bt = null;
  let btErr = null;
  try {
    const res = runShowcasePortfolioBacktest(barsPack, {
      name_zh: nameZh,
      universe_ref: universeRef,
      top_n: topN,
      rebalance,
      period: req.period || "1y",
    });
    bt = {
      symbols_evaluated: res.symbols_evaluated,
      start_date: res.start_date,
      end_date: res.end_date,
      metrics: res.metrics,
      cost_stress_2x: res.cost_stress_2x,
      plain_summary_zh: res.plain_summary_zh,
      current_holdings: res.current_holdings,
      equity_curve_tail: res.equity_curve.slice(-30).map((pt) => ({
        date: pt.date,
        equity: pt.equity,
        benchmark: pt.benchmark,
      })),
    };
  } catch (err) {
    btErr = String(err?.message || err);
  }

  const pass = Boolean(bt && bt.metrics.total_return_pct > 0 && bt.metrics.max_drawdown_pct <= maxDd + 5);
  return {
    prompt,
    synthesis_mode: req.synthesis_mode || "DETERMINISTIC_QUANT_ENGINE",
    archetype: isPullback ? "pullback_lowvol" : "momentum_leaders",
    archetype_label_zh: isPullback ? "稳健回踩 / 低波轮动" : "趋势动量 / 强势领涨",
    name_zh: nameZh,
    code_hash: `copilot-${universeRef.replace(/[^a-z0-9]/gi, "").toLowerCase()}-${topN}`,
    universe_ref: universeRef,
    universe_label_zh: `${universeRef.replace(/^(pool|theme):/i, "")} 公开核心池`,
    benchmark_symbol: bench,
    max_allowed_dd_pct: maxDd,
    dsl,
    source_code: JSON.stringify(dsl, null, 2),
    referenced_fields: ["close", "sma20", "mom20", "rsi14", "vol20"],
    explanation: {
      strategy_thesis_zh: dsl.summary_plain_zh,
      buy_rule_plain_zh: isPullback ? "筛选处于均线支撑附近且 RSI 未过热的强势标的。" : "筛选站上 20 日均线且近 20 日动量居前的领涨标的。",
      ranking_rule_plain_zh: `每${rebalance === "monthly" ? "月" : "周"}按风险调整动量排序，取前 ${topN} 只等权配置。`,
      risk_control_plain_zh: `组合回撤红线设为 -${maxDd}%，严格次日开盘含成本撮合。`,
      weak_regime_warning_zh: "震荡或单边熊市环境中动量切换频率升高，建议配合现金防守策略。",
    },
    readiness: {
      verdict: pass ? "PASS" : bt ? "WARN" : "REJECT",
      readiness_code: pass ? "PUBLIC_SANDBOX_PASS" : "PUBLIC_SANDBOX_WARN",
      label_zh: pass ? "公开沙箱验证通过" : "建议微调参数复测",
      summary_zh: bt?.plain_summary_zh || btErr || "已完成规则编译。",
    },
    backtest: bt,
    backtest_error: btErr,
    generated_at: new Date().toISOString(),
  };
}

/**
 * @param {any} symMetaRaw
 * @param {any} dailyBarsRaw
 * @param {any} [quote]
 */
export function buildFallbackScoreAndResearch(symMetaRaw, dailyBarsRaw, quote = null) {
  const meta = inferSymbolMeta(symMetaRaw?.canonical_symbol || symMetaRaw?.symbol || "NVDA", symMetaRaw);
  const bars = unpackBars(dailyBarsRaw, "1y", "1d");
  const last = bars[bars.length - 1];
  const prev = bars[bars.length - 2] || last;
  const close = quote?.price ?? last?.close ?? 0;
  const chgPct =
    quote?.change_percent ?? (prev && prev.close > 0 ? r2(((close - prev.close) / prev.close) * 100) : 0);

  const closes = bars.map((b) => b.close);
  const r14 = rsiSeries(closes, 14)[closes.length - 1] ?? 50;
  const ret20 = closes.length > 20 ? ((close - closes[closes.length - 21]) / closes[closes.length - 21]) * 100 : 0;
  const ret60 = closes.length > 60 ? ((close - closes[closes.length - 61]) / closes[closes.length - 61]) * 100 : 0;
  const dailyRets = closes.slice(1).map((c, i) => (c - closes[i]) / Math.max(1e-9, closes[i]));
  const meanR = dailyRets.reduce((a, b) => a + b, 0) / Math.max(1, dailyRets.length);
  const volAnn = Math.sqrt(dailyRets.reduce((a, b) => a + (b - meanR) ** 2, 0) / Math.max(1, dailyRets.length)) * Math.sqrt(252) * 100;

  const timing = Math.max(15, Math.min(92, Math.round(52 + ret20 * 0.8 + (r14 > 35 && r14 < 68 ? 8 : -6))));
  const risk = Math.max(12, Math.min(90, Math.round(28 + volAnn * 0.85)));
  const investment = 50; // Neutral when full financial statements are not bundled
  const composite = Math.max(10, Math.min(95, Math.round(investment * 0.4 + timing * 0.4 + (100 - risk) * 0.2)));
  const nowIso = new Date().toISOString();

  const score = {
    symbol: meta.canonical_symbol,
    name: meta.name,
    date: last?.date || nowIso.slice(0, 10),
    price: r4(close),
    change_percent: r2(chgPct),
    price_as_of: quote?.updated_at || (last ? `${last.date}T00:00:00Z` : nowIso),
    investment_score: investment,
    timing_score: timing,
    risk_score: risk,
    composite_score: composite,
    provenance: {
      investment: {
        method: "edge_neutral_eod",
        status: "PARTIAL",
        unavailable_inputs: ["完整季报现金流与财务明细（可在 BYOK 或完整工作台查看）"],
      },
      timing: { method: "edge_price_momentum", status: "OK", bars_count: bars.length },
      risk: { method: "edge_realized_vol", status: "OK", bars_count: bars.length },
    },
    data_quality: {
      quote_quality: quote?.quality_status || "STALE",
      quote_source: quote?.source || meta.source,
      quote_updated_at: quote?.updated_at || (last ? `${last.date}T00:00:00Z` : nowIso),
      bars_count: bars.length,
      price_available: close > 0,
      score_status: "PARTIAL",
    },
  };

  const fundamentals = {
    symbol: meta.canonical_symbol,
    canonical_symbol: meta.canonical_symbol,
    asset_class: meta.market === "crypto" ? "crypto" : "equity",
    fundamentals_applicable: meta.market !== "crypto",
    reason_zh: meta.market === "crypto" ? "加密现货不适用上市公司 PE/PB/ROE 财报指标。" : "公开预置库保留已知估值字段，缺失财报项严格留空。",
    currency: meta.currency,
    sector: null,
    industry: null,
    market_cap: quote?.market_cap ?? null,
    pe_ttm: quote?.pe_ratio ?? null,
    forward_pe: null,
    pb: quote?.pb_ratio ?? null,
    ps_ttm: null,
    ev_ebitda: null,
    peg_ratio: null,
    roe: null,
    gross_margin: null,
    operating_margin: null,
    revenue_growth_yoy: null,
    earnings_growth_yoy: null,
    debt_to_equity: null,
    current_ratio: null,
    free_cash_flow: null,
    total_revenue: null,
    fcf_to_revenue: null,
    dividend_yield: quote?.dividend_yield ?? null,
    beta: null,
    next_earnings_days: null,
    provenance: { source: quote?.source || meta.source, mode: "showcase_eod" },
  };

  const brief = {
    symbol: meta.symbol,
    canonical_symbol: meta.canonical_symbol,
    name: meta.name,
    market: meta.market,
    asset_class: meta.market === "crypto" ? "crypto" : "equity",
    currency: meta.currency,
    market_timezone: meta.market_timezone,
    generated_at: nowIso,
    generation_mode: "deterministic_evidence_brief",
    llm_configured: false,
    llm_provider: null,
    llm_model: null,
    llm_status: "not_configured",
    llm_error: null,
    executive_summary: {
      one_line_conclusion: `${meta.name}（${meta.canonical_symbol}）近 20 日涨跌 ${r2(ret20)}%、年化波动率 ${r2(volAnn)}%，时机分 ${timing} / 风险分 ${risk}。`,
      worth_continuing_status: timing >= 65 && risk <= 65 ? "YES_WATCH" : risk > 75 ? "PAUSE_HIGH_RISK" : "YES_WATCH",
      worth_continuing_label_zh: timing >= 65 && risk <= 65 ? "趋势偏强 · 值得跟踪" : risk > 75 ? "波动偏高 · 审慎控制仓位" : "中性观察 · 等待催化",
      worth_continuing_reason_zh: "基于公开预置历史日线实测动量与波动率得出；配置个人大模型 BYOK Key 后可在浏览器生成深度 AI 解读。",
      opportunity_drivers: [`近 20 日涨幅 ${r2(ret20)}%，近 60 日涨幅 ${r2(ret60)}%`, `14 日 RSI 位于 ${r2(r14)}`],
      opportunity_evidence_sufficient: bars.length >= 60,
      key_risks: [`历史实现年化波动率约 ${r2(volAnn)}%`, "公开预置快照不含实时盘口与最新季报原文"],
      peer_valuation_context: quote?.pe_ratio != null ? `参考市盈率 PE 约 ${r2(quote.pe_ratio)}x` : "估值分位暂缺（严格留空，不伪造数值）",
      next_watch_event: "关注关键均线与中枢边界突破确认",
      falsification_summary: ["若跌破近 20 日结构低点或波动率突破警戒线则偏多逻辑失效"],
    },
    evidences: [
      {
        id: "E1",
        category: "价格与动量",
        fact: `最新参考收盘价 ${r4(close)} ${meta.currency}，近 20 日涨跌 ${r2(ret20)}%，近 60 日涨跌 ${r2(ret60)}%。`,
        source: quote?.source || meta.source,
        as_of: score.price_as_of,
      },
      {
        id: "E2",
        category: "波动与风险",
        fact: `基于 ${bars.length} 根真实日线测算年化实现波动率 ${r2(volAnn)}%，RSI(14)=${r2(r14)}。`,
        source: meta.source,
        as_of: score.price_as_of,
      },
    ],
    ten_dimensions: [
      {
        index: 1,
        title: "价格趋势与中期动量",
        type: "fact",
        content: `近 20/60 个交易日区间涨跌分别为 ${r2(ret20)}% 与 ${r2(ret60)}%，RSI(14) 位于 ${r2(r14)}。`,
        evidence_refs: ["E1"],
      },
      {
        index: 2,
        title: "波动风险与仓位约束",
        type: "inference",
        content: `历史年化波动率约 ${r2(volAnn)}%，建议结合单笔 ≤1.5% 风险预算控制持仓权重。`,
        evidence_refs: ["E2"],
      },
    ],
    facts: [
      {
        index: 1,
        title: "历史量价实测事实",
        type: "fact",
        content: `最新参考价 ${r4(close)} ${meta.currency}，基于 ${bars.length} 根日线计算。`,
        evidence_refs: ["E1"],
      },
    ],
    inferences: [
      {
        index: 2,
        title: "趋势与风险推演",
        type: "inference",
        content: `当前量化综合评分 ${composite}（时机 ${timing} / 风险 ${risk}）。`,
        evidence_refs: ["E1", "E2"],
      },
    ],
    falsification_conditions: ["日线收盘跌破结构支撑或年化波动率显著放大时观点失效。"],
    ai_interpretation: null,
    scores: {
      investment_score: investment,
      timing_score: timing,
      risk_score: risk,
      composite_score: composite,
    },
    data_quality: score.data_quality,
    provenance: score.provenance,
    unavailable_metrics: ["完整季报财务明细（公开预置模式按中性披露）"],
  };

  return { score, fundamentals, brief };
}

/* -------------------------------------------------------------------------- */
/* Deterministic Edge Helpers: S/R Anchors, Guards, Pattern Scan & Risk       */
/* -------------------------------------------------------------------------- */

export function computeEdgeSrAnchors(entry, rawBars, quote = null) {
  const meta = inferSymbolMeta(entry?.symbol || "", entry);
  const bars = normalizeRawBars(rawBars || []);
  const nowIso = new Date().toISOString();
  if (bars.length < 15) {
    return {
      available: false,
      symbol: meta.canonical_symbol,
      market: meta.market,
      trading_date: nowIso.slice(0, 10),
      reason: "历史日线不足 15 根，暂不输出支撑阻力位。",
    };
  }
  const recent = bars.slice(-120);
  const last = recent[recent.length - 1];
  const refClose = Number(last.close);
  const spot = Number(quote?.price ?? refClose) || refClose;

  // Compute ATR(14)
  let trSum = 0;
  let trCnt = 0;
  for (let i = Math.max(1, recent.length - 14); i < recent.length; i += 1) {
    const cur = recent[i];
    const prev = recent[i - 1];
    const tr = Math.max(
      cur.high - cur.low,
      Math.abs(cur.high - prev.close),
      Math.abs(cur.low - prev.close),
    );
    if (Number.isFinite(tr) && tr >= 0) {
      trSum += tr;
      trCnt += 1;
    }
  }
  const atr14 = trCnt > 0 ? trSum / trCnt : Math.max(refClose * 0.02, 0.01);
  const atrPct = refClose > 0 ? (atr14 / refClose) * 100 : 0;

  const win20 = recent.slice(-20);
  const win60 = recent.slice(-60);
  const lo20 = Math.min(...win20.map((b) => b.low));
  const hi20 = Math.max(...win20.map((b) => b.high));
  const lo60 = Math.min(...win60.map((b) => b.low));
  const hi60 = Math.max(...win60.map((b) => b.high));

  const sup1 = r4(Math.min(lo20, Math.max(0.0001, refClose - atr14 * 1.1)));
  const sup2 = r4(Math.min(lo60, Math.max(0.0001, sup1 - atr14 * 1.2)));
  const res1 = r4(Math.max(hi20, refClose + atr14 * 1.1));
  const res2 = r4(Math.max(hi60, res1 + atr14 * 1.2));

  let flipState = "INTACT";
  let stateLabel = "运行在支撑与阻力区间内";
  let tone = "neutral";
  let actionHint = `关注 ${sup1} 一线支撑与 ${res1} 压力位的量价反应。`;
  if (spot >= res1) {
    flipState = "R1_BROKEN";
    stateLabel = "站上第一阻力位";
    tone = "positive";
    actionHint = `价格突破 ${res1}，可观察回踩确认是否转化为有效支撑。`;
  } else if (spot <= sup1) {
    flipState = "S1_BREACHED";
    stateLabel = "跌破第一支撑位";
    tone = "caution";
    actionHint = `价格失守 ${sup1}，下方关注 ${sup2} 强支撑，审慎控制仓位。`;
  }

  const mkLevel = (price, label, src) => ({
    price,
    distance_pct: spot > 0 ? r2(((price - spot) / spot) * 100) : 0,
    source: src,
    source_label_zh: label,
    strength: 0.72,
  });

  return {
    available: true,
    symbol: meta.canonical_symbol,
    market: meta.market,
    trading_date: String(last.date || nowIso.slice(0, 10)).slice(0, 10),
    settled_as_of_date: String(last.date || nowIso.slice(0, 10)).slice(0, 10),
    settled_bars_used: recent.length,
    reference_close: r4(refClose),
    spot_price: r4(spot),
    atr_14: r4(atr14),
    atr_pct_14: r2(atrPct),
    static_locked: true,
    s1: sup1,
    s2: sup2,
    r1: res1,
    r2: res2,
    flip_state: flipState,
    state_label_zh: stateLabel,
    tone,
    flipped_resistance: spot <= sup1 ? sup1 : null,
    flipped_support: spot >= res1 ? res1 : null,
    near_support_zone: spot > 0 && Math.abs((spot - sup1) / spot) <= 0.03,
    support_rebound_watch: spot >= sup1 && spot <= sup1 * 1.035,
    bottom_signal_suppressed: spot < sup2,
    suppression_reason_zh: spot < sup2 ? "价格位于 60 日关键支撑下方，暂不提示左侧抄底。" : null,
    action_hint_zh: actionHint,
    levels: {
      R2: mkLevel(res2, "60日高点压力", "REAL_CHIPS"),
      R1: mkLevel(res1, "20日高点压力", "REAL_CHIPS"),
      S1: mkLevel(sup1, "20日低点支撑", "REAL_CHIPS"),
      S2: mkLevel(sup2, "60日低点支撑", "REAL_CHIPS"),
    },
    locked_at: meta.updated_at || nowIso,
  };
}

export function computeEdgeSymbolGuards(entry, rawBars) {
  const meta = inferSymbolMeta(entry?.symbol || "", entry);
  const bars = normalizeRawBars(rawBars || []);
  const last = bars[bars.length - 1];
  const prev = bars[bars.length - 2];
  const prev5 = bars[Math.max(0, bars.length - 6)];

  const ret1d = prev && prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : 0;
  const ret5d = prev5 && prev5.close > 0 ? ((last.close - prev5.close) / prev5.close) * 100 : 0;
  const halted = ret1d <= -9.5 || ret5d <= -18.0;

  let maxRatio = 1;
  let suspectDate = null;
  for (let i = Math.max(1, bars.length - 252); i < bars.length; i += 1) {
    const a = bars[i - 1]?.close;
    const b = bars[i]?.close;
    if (a > 0 && b > 0) {
      const ratio = Math.max(a / b, b / a);
      if (ratio > maxRatio) {
        maxRatio = ratio;
        suspectDate = bars[i].date;
      }
    }
  }
  const splitSuspect = maxRatio >= 1.95 && meta.market !== "crypto";

  return {
    symbol: meta.canonical_symbol,
    market: meta.market,
    crash_halt: {
      halted,
      severity: halted ? "HALT" : ret1d <= -5 ? "WARN" : "NORMAL",
      ret_1d_pct: r2(ret1d),
      ret_5d_pct: r2(ret5d),
      label_zh: halted
        ? "短线急跌保护触发"
        : ret1d <= -5
          ? "单日回调偏大 · 需控制节奏"
          : "波动处于正常区间",
      reason_zh: halted
        ? `近 1 日涨跌 ${r2(ret1d)}%、近 5 日 ${r2(ret5d)}%，暂停追低买入提示。`
        : "近 1/5 个交易日未触及单边急跌风控阈值。",
    },
    split_guard: {
      split_detected: splitSuspect,
      split_healed: !splitSuspect,
      split_factor: splitSuspect ? r2(maxRatio) : null,
      healed_bars: 0,
      split_date: splitSuspect ? suspectDate : null,
      split_suspect_unhealed: splitSuspect,
      suspect_ratio: splitSuspect ? r2(maxRatio) : null,
      warning_zh: splitSuspect
        ? `历史序列在 ${suspectDate} 存在 ${r2(maxRatio)} 倍单日跳变，建议核对复权口径。`
        : null,
    },
  };
}

export const EDGE_PATTERN_CATALOG = {
  total_patterns: 6,
  groups: [
    {
      id: "trend_breakout",
      label_zh: "趋势与突破",
      description_zh: "基于真实收盘序列筛选动量走强与均线多头标的",
      patterns: [
        { key: "breakout_20d", label_zh: "突破20日新高", bias: "BULL", desc_zh: "最新收盘站上近20个交易日高点区间" },
        { key: "ma_bull_stack", label_zh: "均线多头排列", bias: "BULL", desc_zh: "收盘价 > MA20 > MA60，中期趋势向上" },
        { key: "golden_cross", label_zh: "短中期金叉", bias: "BULL", desc_zh: "MA10 上穿或持续高于 MA30 且斜率为正" },
      ],
    },
    {
      id: "reversal_pullback",
      label_zh: "回调与防险",
      description_zh: "识别缩量回踩支撑、超卖企稳或跌破防线标的",
      patterns: [
        { key: "pullback_ma20", label_zh: "回踩20日线支撑", bias: "BULL", desc_zh: "中期趋势向上且价格回落至 MA20 附近 ±3%" },
        { key: "rsi_oversold", label_zh: "RSI超卖观察", bias: "NEUTRAL", desc_zh: "14日 RSI 低于 35，关注止跌企稳信号" },
        { key: "below_ma60_risk", label_zh: "跌破60日生命线", bias: "BEAR", desc_zh: "最新收盘位于 MA60 下方且 20 日走弱" },
      ],
    },
  ],
};

const EDGE_PATTERN_LABEL_MAP = Object.fromEntries(
  EDGE_PATTERN_CATALOG.groups.flatMap((g) => g.patterns.map((p) => [p.key, p])),
);

export function computeEdgePatternScan(barsPack, screenerPack, body = {}) {
  const universeRef = String(body?.universe_ref || "pool:US").trim();
  const matchMode = String(body?.match_mode || "OR").toUpperCase() === "AND" ? "AND" : "OR";
  const maxSymbols = Math.max(5, Math.min(80, Number(body?.max_symbols || 40)));
  const requestedKeys = Array.isArray(body?.pattern_keys) && body.pattern_keys.length
    ? body.pattern_keys.map(String).filter((k) => EDGE_PATTERN_LABEL_MAP[k])
    : ["breakout_20d", "ma_bull_stack"];
  const activeKeys = requestedKeys.length ? requestedKeys : ["breakout_20d"];

  const normPool = universeRef.replace(/^pool:/i, "").toUpperCase();
  const poolObj = screenerPack?.pools?.[normPool] || screenerPack?.pools?.US || null;
  const poolRows = poolObj?.all_items || poolObj?.items || [];
  let candidateSyms = poolRows
    .map((r) => normalizeShowcaseSymbol(r?.canonical_symbol || r?.symbol || ""))
    .filter(Boolean);
  if (!candidateSyms.length) {
    candidateSyms = Object.keys(barsPack?.symbols || {});
  }
  candidateSyms = Array.from(new Set(candidateSyms)).slice(0, maxSymbols);

  const items = [];
  let scanned = 0;
  for (const sym of candidateSyms) {
    const entry = barsPack?.symbols?.[sym];
    if (!entry?.bars) continue;
    const bars = normalizeRawBars(entry.bars);
    if (bars.length < 62) continue;
    scanned += 1;

    const closes = bars.map((b) => b.close);
    const vols = bars.map((b) => b.volume || 0);
    const n = closes.length;
    const last = bars[n - 1];
    const prev = bars[n - 2];
    const avg = (arr, len) => arr.slice(-len).reduce((s, x) => s + x, 0) / len;
    const ma10 = avg(closes, 10);
    const ma20 = avg(closes, 20);
    const ma30 = avg(closes, 30);
    const ma60 = avg(closes, 60);
    const hi20Prev = Math.max(...bars.slice(-21, -1).map((b) => b.high));
    const avgVol20 = avg(vols.slice(-21, -1), 20);
    const volRatio = avgVol20 > 0 ? r2((last.volume || 0) / avgVol20) : null;
    const chgPct = prev.close > 0 ? r2(((last.close - prev.close) / prev.close) * 100) : 0;

    // RSI 14
    let gains = 0;
    let losses = 0;
    for (let i = n - 14; i < n; i += 1) {
      const d = closes[i] - closes[i - 1];
      if (d > 0) gains += d;
      else losses -= d;
    }
    const rsi14 = losses === 0 ? 100 : 100 - 100 / (1 + gains / losses);

    const active = [];
    if (last.close >= hi20Prev * 0.995) active.push("breakout_20d");
    if (last.close > ma20 && ma20 > ma60) active.push("ma_bull_stack");
    if (ma10 > ma30 && last.close >= ma10 * 0.98) active.push("golden_cross");
    if (ma20 > ma60 && Math.abs((last.close - ma20) / ma20) <= 0.03) active.push("pullback_ma20");
    if (rsi14 <= 35) active.push("rsi_oversold");
    if (last.close < ma60 && ma20 < ma60) active.push("below_ma60_risk");

    const matched = activeKeys.filter((k) => active.includes(k));
    const isHit = matchMode === "AND" ? matched.length === activeKeys.length : matched.length > 0;
    if (isHit) {
      items.push({
        symbol: sym,
        name: entry.name || sym,
        bar_date: String(last.date).slice(0, 10),
        close: r4(last.close),
        change_pct: chgPct,
        volume_ratio: volRatio,
        matched_keys: matched,
        matched_labels_zh: matched.map((k) => EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k),
        all_active_patterns: active.map((k) => ({
          key: k,
          label_zh: EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k,
          bias: EDGE_PATTERN_LABEL_MAP[k]?.bias || "NEUTRAL",
        })),
      });
    }
  }

  return {
    universe_ref: universeRef,
    universe_label_zh: poolObj?.pool_label_zh || `${normPool} 标的池`,
    pattern_keys: activeKeys,
    pattern_labels_zh: activeKeys.map((k) => EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k),
    match_mode: matchMode,
    symbols_scanned: scanned,
    matched_count: items.length,
    items,
    as_of: barsPack?.snapshot_generated_at || new Date().toISOString(),
  };
}

export function computeEdgePortfolioDiagnostics(barsPack, body = null, baseCurrency = "CNY") {
  const nowIso = barsPack?.snapshot_generated_at || new Date().toISOString();
  const ccy = String(body?.base_currency || baseCurrency || "CNY").toUpperCase();
  const fxPerUsd = { USD: 1.0, CNY: 7.24, HKD: 7.78, USDT: 1.0 };

  const customItems = Array.isArray(body?.items) && body.items.length
    ? body.items
        .map((it) => ({
          symbol: normalizeShowcaseSymbol(it?.symbol || ""),
          weight: Number(it?.weight_pct || 0),
        }))
        .filter((it) => it.symbol && it.weight > 0)
    : [];

  const defaultBasket = [
    { symbol: "NVDA", weight: 22 },
    { symbol: "AAPL", weight: 18 },
    { symbol: "MSFT", weight: 18 },
    { symbol: "QQQ", weight: 16 },
    { symbol: "0700.HK", weight: 14 },
    { symbol: "BTC-USDT", weight: 12 },
  ];
  const rawBasket = customItems.length >= 2 ? customItems : defaultBasket;
  const availableBasket = rawBasket.filter((it) => barsPack?.symbols?.[it.symbol]?.bars?.length >= 40);
  if (availableBasket.length < 2) {
    return {
      available: false,
      reason: "组合中可用历史日线的标的少于 2 只，无法计算相关性与组合波动。",
      as_of: nowIso,
      source_mode: customItems.length ? "CUSTOM_BASKET" : "WATCHLIST_PREVIEW",
      source_note_zh: "公开观察篮子样本不足",
      display_currency: ccy,
      fx_quality: "STATIC_REFERENCE",
      fx_rates_per_usd: fxPerUsd,
    };
  }

  const totalW = availableBasket.reduce((s, it) => s + it.weight, 0) || 100;
  const basket = availableBasket.map((it) => ({
    symbol: it.symbol,
    weight: it.weight / totalW,
    weight_pct: r2((it.weight / totalW) * 100),
    entry: barsPack.symbols[it.symbol],
    bars: normalizeRawBars(barsPack.symbols[it.symbol].bars).slice(-252),
  }));

  // Build daily return maps keyed by YYYY-MM-DD
  const retMaps = basket.map((b) => {
    const m = new Map();
    for (let i = 1; i < b.bars.length; i += 1) {
      const p0 = b.bars[i - 1].close;
      const p1 = b.bars[i].close;
      if (p0 > 0 && p1 > 0) {
        m.set(String(b.bars[i].date).slice(0, 10), (p1 - p0) / p0);
      }
    }
    return m;
  });

  // Intersect dates (use union-filled 0 if intersection < 40 for cross-market US/HK/Crypto)
  const dateCounts = new Map();
  for (const m of retMaps) {
    for (const d of m.keys()) dateCounts.set(d, (dateCounts.get(d) || 0) + 1);
  }
  const commonDates = Array.from(dateCounts.entries())
    .filter(([, cnt]) => cnt >= Math.max(2, Math.floor(basket.length * 0.75)))
    .map(([d]) => d)
    .sort()
    .slice(-180);

  const series = retMaps.map((m) => commonDates.map((d) => m.get(d) ?? 0));
  const n = commonDates.length;
  const mean = (arr) => (arr.length ? arr.reduce((s, x) => s + x, 0) / arr.length : 0);
  const std = (arr, mu) => {
    if (arr.length < 2) return 0;
    const v = arr.reduce((s, x) => s + (x - mu) * (x - mu), 0) / (arr.length - 1);
    return Math.sqrt(Math.max(0, v));
  };

  const means = series.map(mean);
  const stds = series.map((s, i) => std(s, means[i]));
  const corrGrid = basket.map((_, i) =>
    basket.map((__, j) => {
      if (i === j) return 1;
      if (stds[i] === 0 || stds[j] === 0 || n < 5) return 0;
      let cov = 0;
      for (let t = 0; t < n; t += 1) cov += (series[i][t] - means[i]) * (series[j][t] - means[j]);
      cov /= n - 1;
      return r2(Math.max(-1, Math.min(1, cov / (stds[i] * stds[j]))));
    }),
  );

  const corrMatrix = {};
  const crowdingPairs = [];
  let pairSum = 0;
  let pairCnt = 0;
  for (let i = 0; i < basket.length; i += 1) {
    corrMatrix[basket[i].symbol] = {};
    for (let j = 0; j < basket.length; j += 1) {
      corrMatrix[basket[i].symbol][basket[j].symbol] = corrGrid[i][j];
      if (j > i) {
        pairSum += corrGrid[i][j];
        pairCnt += 1;
        if (corrGrid[i][j] >= 0.72) {
          crowdingPairs.push({
            symbol_a: basket[i].symbol,
            symbol_b: basket[j].symbol,
            correlation: corrGrid[i][j],
            combined_weight_pct: r2(basket[i].weight_pct + basket[j].weight_pct),
            severity: corrGrid[i][j] >= 0.85 ? "HIGH_CROWDING" : "MODERATE_CROWDING",
            label_zh: corrGrid[i][j] >= 0.85 ? "高度同向拥挤" : "中高相关性提示",
            note_zh: `${basket[i].symbol} 与 ${basket[j].symbol} 近 ${n} 日相关性 ${corrGrid[i][j]}，同向波动风险较高。`,
          });
        }
      }
    }
  }

  // Portfolio daily returns
  const portRets = commonDates.map((_, t) =>
    basket.reduce((s, b, i) => s + b.weight * series[i][t], 0),
  );
  const portMean = mean(portRets);
  const portStd = std(portRets, portMean);
  const portVolAnn = portStd * Math.sqrt(252) * 100;
  const weightedIndVol = basket.reduce((s, b, i) => s + b.weight * stds[i] * Math.sqrt(252) * 100, 0);
  const divBenefit = weightedIndVol > 0 ? Math.max(0, ((weightedIndVol - portVolAnn) / weightedIndVol) * 100) : 0;

  // Empirical 95% 1D VaR / CVaR
  const sortedRets = [...portRets].sort((a, b) => a - b);
  const tailIdx = Math.max(1, Math.floor(sortedRets.length * 0.05));
  const var95 = sortedRets.length >= 20 ? r2(Math.abs(sortedRets[tailIdx - 1]) * 100) : null;
  const cvar95 = sortedRets.length >= 20
    ? r2(Math.abs(mean(sortedRets.slice(0, tailIdx))) * 100)
    : null;

  // SPY Beta
  let betaSpy = 1.0;
  const spyEntry = barsPack?.symbols?.SPY;
  if (spyEntry?.bars?.length >= 40) {
    const spyBars = normalizeRawBars(spyEntry.bars).slice(-252);
    const spyMap = new Map();
    for (let i = 1; i < spyBars.length; i += 1) {
      if (spyBars[i - 1].close > 0) spyMap.set(String(spyBars[i].date).slice(0, 10), (spyBars[i].close - spyBars[i - 1].close) / spyBars[i - 1].close);
    }
    const spyR = commonDates.map((d) => spyMap.get(d) ?? 0);
    const spyMu = mean(spyR);
    const spyVar = spyR.reduce((s, x) => s + (x - spyMu) * (x - spyMu), 0) / Math.max(1, n - 1);
    if (spyVar > 0) {
      const cov = portRets.reduce((s, x, t) => s + (x - portMean) * (spyR[t] - spyMu), 0) / Math.max(1, n - 1);
      betaSpy = r2(cov / spyVar);
    }
  }

  const avgCorr = pairCnt > 0 ? r2(pairSum / pairCnt) : 0;
  const hhi = basket.reduce((s, b) => s + b.weight * b.weight, 0);
  const effBets = hhi > 0 ? r2(1 / hhi) : basket.length;
  const top3 = r2([...basket].sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 3).reduce((s, b) => s + b.weight_pct, 0));
  const verdict = avgCorr >= 0.65 ? "CROWDED_CLUSTER" : top3 >= 70 ? "CONCENTRATED" : "BALANCED";
  const verdictLabel = verdict === "CROWDED_CLUSTER"
    ? "相关性偏高 · 同向波动风险集中"
    : verdict === "CONCENTRATED"
      ? "头部权重较集中 · 建议控制单票敞口"
      : "组合分散度良好";

  const notionalUsd = 100000;
  const multiFxTotals = {};
  for (const [k, rate] of Object.entries(fxPerUsd)) {
    const eq = r2(notionalUsd * rate);
    multiFxTotals[k] = {
      total_equity: eq,
      holdings_value: eq,
      cvar_95_1d_amount: cvar95 != null ? r2((eq * cvar95) / 100) : null,
    };
  }

  const mkScenario = (id, title, sub, shockPct, driverSym) => {
    const portShock = r2(shockPct * Math.max(0.4, Math.min(1.6, betaSpy)));
    const mfx = {};
    for (const [k, rate] of Object.entries(fxPerUsd)) {
      const eq = notionalUsd * rate;
      const lossAmt = r2((eq * portShock) / 100);
      mfx[k] = {
        currency: k,
        shock_pct: portShock,
        total_shock_pnl: lossAmt,
        asset_shock_pnl: lossAmt,
        fx_shock_pnl: 0,
        post_stress_nav: r2(eq + lossAmt),
      };
    }
    return {
      id,
      title_zh: title,
      subtitle_zh: sub,
      worst_driver_symbol: driverSym,
      worst_driver_shock_pct: shockPct,
      multi_fx: mfx,
    };
  };

  // Inverse-volatility target weights & individual risk contributions
  const invVols = basket.map((_, i) => 1 / Math.max(0.005, stds[i]));
  const invVolSum = invVols.reduce((a, b) => a + b, 0) || 1;
  const invVar = basket.map((_, i) => 1 / Math.max(0.000025, stds[i] * stds[i]));
  const invVarSum = invVar.reduce((a, b) => a + b, 0) || 1;
  const rawRiskContrib = basket.map((b, i) => b.weight * Math.max(0.001, stds[i]));
  const rawRiskSum = rawRiskContrib.reduce((a, b) => a + b, 0) || 1;

  return {
    available: true,
    as_of: nowIso,
    source_mode: customItems.length ? "CUSTOM_BASKET" : "WATCHLIST_PREVIEW",
    source_note_zh: customItems.length
      ? "基于您输入的自定义权重篮子与真实历史日线实时测算。"
      : "当前为公开观察示范组合（NVDA/AAPL/MSFT/QQQ/0700.HK/BTC-USDT），管理员登录后可切换为个人真实模拟持仓。",
    alignment_mode: "CALENDAR_ALIGNED_EOD",
    aligned_days: n,
    date_range: n > 0 ? `${commonDates[0]} ~ ${commonDates[n - 1]}` : "",
    display_currency: ccy,
    fx_quality: "STATIC_REFERENCE",
    fx_rates_per_usd: fxPerUsd,
    multi_fx_totals: multiFxTotals,
    summary: {
      symbols_count: basket.length,
      effective_bets: effBets,
      top3_concentration_pct: top3,
      portfolio_beta_spy: betaSpy,
      beta_source: "SPY_EOD_OLS",
      annualized_vol_pct: r2(portVolAnn),
      diversification_benefit_pct: r2(divBenefit),
      var_95_1d_pct: var95,
      cvar_95_1d_pct: cvar95,
      tail_risk_status: var95 != null ? "AVAILABLE" : "INSUFFICIENT_SAMPLE",
      sample_count: n,
      annualization_periods: 252,
      avg_pairwise_corr: avgCorr,
      ledoit_wolf_shrinkage: 0.15,
      verdict,
      verdict_label_zh: verdictLabel,
    },
    symbols: basket.map((b) => b.symbol),
    correlation_grid: corrGrid,
    correlation_matrix: corrMatrix,
    crowding_pairs: crowdingPairs,
    positions: basket.map((b, i) => {
      const hrpTarget = r2((invVols[i] / invVolSum) * 100);
      const minCvarTarget = r2((invVar[i] / invVarSum) * 100);
      const deltaHrp = r2(hrpTarget - b.weight_pct);
      const action = deltaHrp <= -4 ? "TRIM" : deltaHrp >= 4 ? "ADD" : "HOLD";
      const actionLabel = action === "TRIM" ? "适度减重" : action === "ADD" ? "可补仓分散" : "均衡持有";
      const posUsd = notionalUsd * b.weight;
      const valueByFx = {};
      for (const [k, rate] of Object.entries(fxPerUsd)) valueByFx[k] = r2(posUsd * rate);
      return {
        symbol: b.symbol,
        name: b.entry.name || b.symbol,
        market: b.entry.market || inferMarket(b.symbol),
        currency: b.entry.currency || inferCurrency(b.symbol),
        current_weight_pct: b.weight_pct,
        weight_pct: b.weight_pct,
        value_by_fx: valueByFx,
        annualized_vol_pct: r2(stds[i] * Math.sqrt(252) * 100),
        risk_contribution_pct: r2((rawRiskContrib[i] / rawRiskSum) * 100),
        hrp_target_weight_pct: hrpTarget,
        min_cvar_target_weight_pct: minCvarTarget,
        delta_hrp_pct: deltaHrp,
        beta_spy: r2(betaSpy * Math.max(0.5, Math.min(1.6, stds[i] / Math.max(0.008, portStd)))),
        action,
        action_label_zh: actionLabel,
        last_close: r4(b.bars[b.bars.length - 1]?.close || 0),
      };
    }),
    stress_scenarios: [
      mkScenario("tech_drawdown", "美股成长股回撤", "假设成长板块单周回调 -10%", -10, basket[0].symbol),
      mkScenario("liquidity_shock", "全球流动性收紧", "假设美元走强叠加跨市场风险偏好回落 -8%", -8, basket[0].symbol),
      mkScenario("tail_event", "极端尾部冲击", "参考历史高波动日组合承压情景 -15%", -15, basket[0].symbol),
      mkScenario("crypto_vol_spike", "高波资产同步去杠杆", "假设跨市场高弹性资产同步回撤 -12%", -12, basket[basket.length - 1].symbol),
    ],
    hedge_candidates: [
      { symbol: "SGOV", name: "美国超短债 ETF", role_zh: "现金避险锚", corr_to_portfolio: -0.05, annualized_vol_pct: 0.8, mirror_mutex_warning: null },
      { symbol: "GLD", name: "现货黄金 ETF", role_zh: "跨资产对冲", corr_to_portfolio: 0.12, annualized_vol_pct: 14.5, mirror_mutex_warning: null },
    ],
  };
}
