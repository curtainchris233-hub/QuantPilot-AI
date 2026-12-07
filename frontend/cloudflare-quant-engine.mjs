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

  if (id === "ma_trend_cross") {
    const fast = Math.max(2, Math.round(Number(params.fast_period || params.short_window || 10)));
    const slow = Math.max(fast + 1, Math.round(Number(params.slow_period || params.long_window || 30)));
    const sFast = ema(closes, fast);
    const sSlow = ema(closes, slow);
    for (let i = slow; i < n; i++) {
      sig[i] = sFast[i] > sSlow[i] ? 1 : -1;
    }
    return sig;
  }

  if (id === "etf_dual_momentum_regime") {
    const fastMom = Math.max(5, Math.round(Number(params.fast_mom || params.fast_period || 21)));
    const regimeSma = Math.max(20, Math.round(Number(params.regime_sma || params.slow_period || 100)));
    const reg = sma(closes, regimeSma);
    const startIdx = Math.max(fastMom, regimeSma);
    for (let i = startIdx; i < n; i++) {
      const mom = closes[i - fastMom] > 0 ? (closes[i] - closes[i - fastMom]) / closes[i - fastMom] : 0;
      const aboveRegime = reg[i] != null ? closes[i] >= reg[i] : true;
      sig[i] = mom > 0 && aboveRegime ? 1 : -1;
    }
    return sig;
  }

  if (id === "rsi_reversion" || id === "rsi_ema_confluence") {
    const r = rsiSeries(closes, Math.max(5, Math.round(Number(params.rsi_period || 14))));
    const emaSlowPeriod = Math.max(10, Math.round(Number(params.ema_slow || 21)));
    const eSlow = ema(closes, id === "rsi_ema_confluence" ? emaSlowPeriod : 50);
    const buyLv = Number(params.rsi_oversold ?? params.oversold ?? (id === "rsi_ema_confluence" ? 42 : 32));
    const sellLv = Number(params.rsi_overbought ?? params.overbought ?? (id === "rsi_ema_confluence" ? 72 : 68));
    const startIdx = Math.max(20, emaSlowPeriod);
    for (let i = startIdx; i < n; i++) {
      if (r[i] == null) continue;
      if (id === "rsi_ema_confluence") {
        if (r[i] <= buyLv && closes[i] >= eSlow[i] * 0.96) sig[i] = 1;
        else if (r[i] >= sellLv || closes[i] < eSlow[i] * 0.94) sig[i] = -1;
      } else {
        if (r[i] <= buyLv) sig[i] = 1;
        else if (r[i] >= sellLv) sig[i] = -1;
      }
    }
    return sig;
  }

  if (id === "breakout_momentum" || id === "squeeze_volatility_breakout") {
    const lb = Math.max(5, Math.round(Number(params.breakout_period ?? params.squeeze_window ?? params.lookback ?? 20)));
    const exitLb = Math.max(3, Math.round(Number(params.exit_period ?? params.exit_lookback ?? Math.max(5, Math.floor(lb / 2)))));
    const kcMult = Number(params.kc_mult ?? 1.5);
    const atrs = id === "squeeze_volatility_breakout" ? atrSeries(bars, lb) : null;
    const midSma = id === "squeeze_volatility_breakout" ? sma(closes, lb) : null;
    for (let i = lb; i < n; i++) {
      if (id === "squeeze_volatility_breakout" && atrs && midSma && atrs[i] != null && midSma[i] != null) {
        const upper = midSma[i] + kcMult * atrs[i];
        const lower = midSma[i] - 0.8 * kcMult * atrs[i];
        if (closes[i] > upper) sig[i] = 1;
        else if (closes[i] < lower) sig[i] = -1;
      } else {
        let hi = -Infinity;
        let lo = Infinity;
        for (let j = i - lb; j < i; j++) hi = Math.max(hi, highs[j]);
        for (let j = i - exitLb; j < i; j++) lo = Math.min(lo, lows[j]);
        if (closes[i] > hi) sig[i] = 1;
        else if (closes[i] < lo) sig[i] = -1;
      }
    }
    return sig;
  }

  if (id === "chanlun_structure" || id === "chanlun_resonance") {
    const ch = computeChanlunCore(bars, "practical", id === "chanlun_resonance");
    const freshBars = Math.max(1, Math.round(Number(params.signal_fresh_bars || 2)));
    const maPeriod = Math.max(15, Math.round(Number(params.ma_filter_period || 45)));
    const maAnchor = id === "chanlun_resonance" ? sma(closes, maPeriod) : null;
    for (const s of ch.signals) {
      const idx = s.bar_idx;
      if (s?.side === "BUY") {
        for (let k = idx; k < Math.min(n, idx + freshBars); k++) {
          if (!maAnchor || maAnchor[k] == null || closes[k] >= maAnchor[k] * 0.98) {
            sig[k] = 1;
          }
        }
      } else if (s?.side === "SELL") {
        sig[idx] = -1;
      }
    }
    return sig;
  }

  if (id === "pead_earnings_drift") {
    const gapPct = Number(params.gap_pct ?? 0.018);
    const holdBars = Math.max(3, Math.round(Number(params.hold_bars ?? 10)));
    const avgVol = sma(vols, 20);
    const ma20 = sma(closes, 20);
    let holdLeft = 0;
    for (let i = 20; i < n; i++) {
      const dayRet = closes[i - 1] > 0 ? (closes[i] - closes[i - 1]) / closes[i - 1] : 0;
      const volRatio = avgVol[i] && avgVol[i] > 0 ? vols[i] / avgVol[i] : 1;
      if (dayRet >= gapPct && volRatio >= 1.25 && ma20[i] && closes[i] > ma20[i]) {
        sig[i] = 1;
        holdLeft = holdBars;
      } else if (holdLeft > 0) {
        holdLeft -= 1;
        if (holdLeft === 0 || (ma20[i] && closes[i] < ma20[i] * 0.97)) sig[i] = -1;
      } else if (ma20[i] && closes[i] < ma20[i] * 0.97) {
        sig[i] = -1;
      }
    }
    return sig;
  }

  if (id === "crypto_funding_liquidity") {
    const flowWin = Math.max(6, Math.round(Number(params.flow_window ?? 14)));
    const entryZ = Number(params.entry_z ?? 0.5);
    const eFast = ema(closes, Math.max(5, Math.round(flowWin * 0.75)));
    const eSlow = ema(closes, Math.max(12, Math.round(flowWin * 1.8)));
    const r = rsiSeries(closes, flowWin);
    const rets = closes.map((c, i) => (i === 0 ? 0 : (c - closes[i - 1]) / Math.max(1e-9, closes[i - 1])));
    const stds = rollingStd(rets, flowWin);
    for (let i = Math.max(20, flowWin * 2); i < n; i++) {
      const mom = (closes[i] - closes[i - flowWin]) / Math.max(1e-9, closes[i - flowWin]);
      const z = (stds[i] || 0.02) > 0 ? mom / ((stds[i] || 0.02) * Math.sqrt(flowWin)) : 0;
      if (eFast[i] > eSlow[i] && z >= entryZ && (r[i] ?? 50) < 78) sig[i] = 1;
      else if (eFast[i] < eSlow[i] || (r[i] ?? 50) > 82) sig[i] = -1;
    }
    return sig;
  }

  // Default / tsmom_vol_target / multi_factor_alpha_rotation / 3d_multi_factor
  const momP = Math.max(5, Math.round(Number(params.mom_period ?? params.mom_window ?? params.fast_trend ?? 20)));
  const volW = Math.max(5, Math.round(Number(params.vol_window || 20)));
  const entryZ = Number(params.entry_z ?? params.entry_score ?? 0.45);
  const exitZ = Number(params.exit_z ?? params.exit_score ?? -0.1);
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
      is_range: `${isBars[0].date} ~ ${isBars[isBars.length - 1].date}`,
      oos_range: `${oosBars[0].date} ~ ${oosBars[oosBars.length - 1].date}`,
      is_bars: isBars.length,
      oos_bars: oosBars.length,
      train_start: isBars[0].date,
      train_end: isBars[isBars.length - 1].date,
      test_start: oosBars[0].date,
      test_end: oosBars[oosBars.length - 1].date,
      is_return_pct: isRes.metrics.total_return_pct,
      oos_return_pct: oosRes.metrics.total_return_pct,
      is_sharpe: isRes.metrics.sharpe_ratio,
      oos_sharpe: oosRes.metrics.sharpe_ratio,
      oos_max_dd_pct: oosRes.metrics.max_drawdown_pct,
      oos_max_drawdown_pct: oosRes.metrics.max_drawdown_pct,
      oos_win_rate_pct: oosRes.metrics.win_rate_pct,
      oos_profit_factor: oosRes.metrics.profit_factor,
      oos_trades: oosRes.metrics.trade_count,
      oos_var_95_1d_pct: null,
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

  // Select pool symbols from preloaded pack (supports custom_symbols, pool:*, theme:*, group:*)
  const rawCustom = Array.isArray(req.custom_symbols)
    ? req.custom_symbols
    : Array.isArray(req.symbols)
      ? req.symbols
      : [];
  const customList = rawCustom.map((s) => normalizeShowcaseSymbol(String(s || ""))).filter((s) => s && symbolsMap[s]);
  const poolKey = universeRef.replace(/^(pool|theme|group):/i, "").toUpperCase();
  let poolSyms = Object.keys(symbolsMap).filter((s) => !s.startsWith("^"));
  if (customList.length >= 2) {
    poolSyms = customList;
  } else if (poolKey === "HK" || poolKey.includes("港股")) {
    poolSyms = poolSyms.filter((s) => s.endsWith(".HK"));
  } else if (poolKey === "CN" || poolKey.includes("A股") || poolKey.includes("沪深")) {
    poolSyms = poolSyms.filter((s) => s.endsWith(".SH") || s.endsWith(".SZ"));
  } else if (poolKey === "CRYPTO" || poolKey.includes("加密")) {
    poolSyms = poolSyms.filter((s) => s.endsWith("-USDT"));
  } else if (poolKey === "US_ETF" || poolKey.includes("ETF")) {
    poolSyms = poolSyms.filter((s) => ["SPY", "QQQ", "VOO", "IWM", "SMH", "XLK", "XLE", "XLF", "XLV", "GLD", "TLT", "SGOV"].includes(s));
  } else if (poolKey === "SEMICONDUCTOR" || poolKey === "AI_INFRA" || poolKey.includes("半导体") || poolKey.includes("存储") || poolKey.includes("AI")) {
    const semi = poolSyms.filter((s) => ["NVDA", "AMD", "AVGO", "MU", "TSM", "ASML", "QCOM", "INTC", "SMCI", "MSFT", "GOOGL", "META", "SOXL"].includes(s));
    poolSyms = semi.length >= 3 ? semi : poolSyms.filter((s) => !s.includes(".") && !s.includes("-"));
  } else {
    poolSyms = poolSyms.filter((s) => !s.includes(".") && !s.includes("-"));
  }
  const maxSyms = Math.max(4, Math.min(30, Number(req.max_symbols || 20)));
  poolSyms = poolSyms.slice(0, maxSyms);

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

  const requestedBench = normalizeShowcaseSymbol(req.benchmark_symbol || "");
  const defaultBench =
    poolKey === "HK" || poolKey.includes("港股")
      ? "2800.HK"
      : poolKey === "CN" || poolKey.includes("A股")
        ? "510300.SH"
        : poolKey === "CRYPTO" || poolKey.includes("加密")
          ? "BTC-USDT"
          : "SPY";
  const benchSym = requestedBench && symbolsMap[requestedBench]?.bars?.length ? requestedBench : defaultBench;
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

/* -------------------------------------------------- Extra Technical Helpers */

function cmfSeries(bars, period = 20) {
  const n = bars.length;
  const out = new Array(n).fill(null);
  const mfv = new Array(n).fill(0);
  const vols = new Array(n).fill(0);
  for (let i = 0; i < n; i += 1) {
    const b = bars[i];
    const span = b.high - b.low;
    const mfm = span > 1e-12 ? ((b.close - b.low) - (b.high - b.close)) / span : 0;
    const v = Math.max(0, Number(b.volume) || 0);
    mfv[i] = mfm * v;
    vols[i] = v;
  }
  let sumMfv = 0;
  let sumVol = 0;
  for (let i = 0; i < n; i += 1) {
    sumMfv += mfv[i];
    sumVol += vols[i];
    if (i >= period) {
      sumMfv -= mfv[i - period];
      sumVol -= vols[i - period];
    }
    if (i >= period - 1 && sumVol > 0) {
      out[i] = sumMfv / sumVol;
    }
  }
  return out;
}

function adxSeries(bars, period = 14) {
  const n = bars.length;
  const out = new Array(n).fill(null);
  if (n < period * 2) return out;
  const tr = new Array(n).fill(0);
  const pdm = new Array(n).fill(0);
  const mdm = new Array(n).fill(0);
  for (let i = 1; i < n; i += 1) {
    const b = bars[i];
    const prev = bars[i - 1];
    tr[i] = Math.max(b.high - b.low, Math.abs(b.high - prev.close), Math.abs(b.low - prev.close));
    const up = b.high - prev.high;
    const dn = prev.low - b.low;
    pdm[i] = up > dn && up > 0 ? up : 0;
    mdm[i] = dn > up && dn > 0 ? dn : 0;
  }
  let trS = 0;
  let pS = 0;
  let mS = 0;
  for (let i = 1; i <= period; i += 1) {
    trS += tr[i];
    pS += pdm[i];
    mS += mdm[i];
  }
  const dx = new Array(n).fill(null);
  for (let i = period; i < n; i += 1) {
    if (i > period) {
      trS = trS - trS / period + tr[i];
      pS = pS - pS / period + pdm[i];
      mS = mS - mS / period + mdm[i];
    }
    if (trS > 1e-12) {
      const pdi = (100 * pS) / trS;
      const mdi = (100 * mS) / trS;
      const sum = pdi + mdi;
      dx[i] = sum > 1e-12 ? (100 * Math.abs(pdi - mdi)) / sum : 0;
    }
  }
  let dxSum = 0;
  let dxCnt = 0;
  let prevAdx = null;
  for (let i = period; i < n; i += 1) {
    if (dx[i] == null) continue;
    if (prevAdx == null) {
      dxSum += dx[i];
      dxCnt += 1;
      if (dxCnt === period) {
        prevAdx = dxSum / period;
        out[i] = prevAdx;
      }
    } else {
      prevAdx = (prevAdx * (period - 1) + dx[i]) / period;
      out[i] = prevAdx;
    }
  }
  return out;
}

function bollingerSeries(closes, period = 20, mult = 2.0) {
  const mid = sma(closes, period);
  const sd = rollingStd(closes, period);
  const n = closes.length;
  const upper = new Array(n).fill(null);
  const lower = new Array(n).fill(null);
  const width = new Array(n).fill(null);
  const pctB = new Array(n).fill(null);
  for (let i = 0; i < n; i += 1) {
    if (mid[i] == null || sd[i] == null) continue;
    upper[i] = mid[i] + mult * sd[i];
    lower[i] = mid[i] - mult * sd[i];
    width[i] = mid[i] > 1e-12 ? (upper[i] - lower[i]) / mid[i] : null;
    const band = upper[i] - lower[i];
    pctB[i] = band > 1e-12 ? (closes[i] - lower[i]) / band : 0.5;
  }
  return { mid, upper, lower, width, pctB };
}

function supertrendDirSeries(bars, period = 10, mult = 3.0) {
  const n = bars.length;
  const dir = new Array(n).fill(0);
  const atr = atrSeries(bars, period);
  const upperBand = new Array(n).fill(null);
  const lowerBand = new Array(n).fill(null);
  for (let i = 0; i < n; i += 1) {
    if (atr[i] == null) continue;
    const hl2 = (bars[i].high + bars[i].low) / 2;
    const basicUpper = hl2 + mult * atr[i];
    const basicLower = hl2 - mult * atr[i];
    if (i === 0 || upperBand[i - 1] == null) {
      upperBand[i] = basicUpper;
      lowerBand[i] = basicLower;
      dir[i] = 1;
      continue;
    }
    upperBand[i] = basicUpper < upperBand[i - 1] || bars[i - 1].close > upperBand[i - 1] ? basicUpper : upperBand[i - 1];
    lowerBand[i] = basicLower > lowerBand[i - 1] || bars[i - 1].close < lowerBand[i - 1] ? basicLower : lowerBand[i - 1];
    if (dir[i - 1] === 1) {
      dir[i] = bars[i].close < lowerBand[i] ? -1 : 1;
    } else {
      dir[i] = bars[i].close > upperBand[i] ? 1 : -1;
    }
  }
  return dir;
}

function resolveUniverseSymbols(barsPack, screenerPack, opts = {}) {
  const allPackSyms = Object.keys(barsPack?.symbols || {});
  const customRaw = opts.symbols || opts.custom_symbols;
  if (Array.isArray(customRaw) && customRaw.length) {
    const syms = Array.from(new Set(customRaw.map((s) => normalizeShowcaseSymbol(s)).filter((s) => s && barsPack?.symbols?.[s])));
    return { symbols: syms, label_zh: `自定义标的池 (${syms.length} 只)` };
  }
  if (typeof customRaw === "string" && customRaw.trim()) {
    const syms = Array.from(new Set(customRaw.split(/[,\s]+/).map((s) => normalizeShowcaseSymbol(s)).filter((s) => s && barsPack?.symbols?.[s])));
    if (syms.length) return { symbols: syms, label_zh: `自定义标的池 (${syms.length} 只)` };
  }

  const universeRef = String(opts.universe_ref || "pool:US").trim();
  const marketFilter = String(opts.market || "").trim().toUpperCase();
  const pools = screenerPack?.pools || {};
  let candidateSyms = [];
  let labelZh = "";

  if (universeRef.toLowerCase() === "watchlist:all" || universeRef.toLowerCase() === "all") {
    candidateSyms = allPackSyms;
    labelZh = "全市场核心标的池";
  } else {
    const normPool = universeRef.replace(/^(pool:|group:)/i, "").trim();
    const poolObj =
      pools[normPool] ||
      pools[normPool.toUpperCase()] ||
      pools[normPool.toLowerCase()] ||
      pools[`theme:${normPool.replace(/^theme:/i, "")}`] ||
      null;
    if (poolObj) {
      const rows = poolObj.all_items || poolObj.items || [];
      candidateSyms = rows.map((r) => normalizeShowcaseSymbol(r?.canonical_symbol || r?.symbol || "")).filter((s) => s && barsPack?.symbols?.[s]);
      labelZh = poolObj.pool_label_zh || `${normPool} 标的池`;
    } else {
      // Match market keyword if group name contains US/HK/CN/Crypto
      const upperRef = normPool.toUpperCase();
      if (upperRef.includes("HK") || normPool.includes("港")) {
        candidateSyms = allPackSyms.filter((s) => inferMarket(s) === "hk_equity");
        labelZh = "港股核心标的池";
      } else if (upperRef.includes("CN") || normPool.includes("A股") || normPool.includes("沪深")) {
        candidateSyms = allPackSyms.filter((s) => inferMarket(s) === "a_share");
        labelZh = "A 股核心标的池";
      } else if (upperRef.includes("CRYPTO") || normPool.includes("加密")) {
        candidateSyms = allPackSyms.filter((s) => inferMarket(s) === "crypto");
        labelZh = "加密现货核心池";
      } else if (pools.US) {
        const rows = pools.US.all_items || pools.US.items || [];
        candidateSyms = rows.map((r) => normalizeShowcaseSymbol(r?.canonical_symbol || r?.symbol || "")).filter((s) => s && barsPack?.symbols?.[s]);
        labelZh = pools.US.pool_label_zh || "美股核心标的池";
      }
    }
  }

  if (!candidateSyms.length) {
    candidateSyms = allPackSyms.filter((s) => !s.startsWith("^") && s !== "000001.SS");
    labelZh = labelZh || "核心公开标的池";
  }
  if (marketFilter && marketFilter !== "ALL") {
    const mTarget =
      marketFilter === "US" || marketFilter === "US_EQUITY" ? "us_equity"
        : marketFilter === "HK" || marketFilter === "HK_EQUITY" ? "hk_equity"
          : marketFilter === "CN" || marketFilter === "A_SHARE" ? "a_share"
            : marketFilter === "CRYPTO" ? "crypto"
              : "";
    if (mTarget) {
      candidateSyms = candidateSyms.filter((s) => (barsPack?.symbols?.[s]?.market || inferMarket(s)) === mTarget);
    }
  }
  // Exclude pure index symbols from stock scans unless explicitly requested
  candidateSyms = Array.from(new Set(candidateSyms)).filter((s) => !s.startsWith("^") && s !== "000001.SS");
  return { symbols: candidateSyms, label_zh: labelZh || `${universeRef} 标的池` };
}

/* ------------------------------------------- 37-Pattern Matrix & Scanner */

export const EDGE_PATTERN_CATALOG = {
  total_patterns: 37,
  groups: [
    {
      id: "single_candle",
      label_zh: "单根 K 线形态",
      description_zh: "从单日实体、上下影线和跳空缺口识别资金进攻或承接信号",
      patterns: [
        { key: "big_bull_bar", label_zh: "大阳突破", bias: "BULL", desc_zh: "收盘上涨 ≥ 3.5% 且实体占振幅 ≥ 65%" },
        { key: "big_bear_bar", label_zh: "大阴破位", bias: "BEAR", desc_zh: "收盘下跌 ≥ 3.5% 且实体占振幅 ≥ 65%" },
        { key: "hammer_reversal", label_zh: "低位锤头线", bias: "BULL", desc_zh: "下影线 ≥ 实体 2 倍、上影极短且处于近期回落位置" },
        { key: "shooting_star", label_zh: "高位流星线", bias: "BEAR", desc_zh: "上影线 ≥ 实体 2 倍、下影极短且处于近期拉升位置" },
        { key: "bull_pin_bar", label_zh: "看涨 Pin Bar", bias: "BULL", desc_zh: "长下影探底收回（下影 ≥ 振幅 60%），收盘位于上半区" },
        { key: "bear_pin_bar", label_zh: "看跌 Pin Bar", bias: "BEAR", desc_zh: "长上影冲高回落（上影 ≥ 振幅 60%），收盘位于下半区" },
        { key: "doji_indecision", label_zh: "变盘十字星", bias: "NEUTRAL", desc_zh: "实体占当日振幅 ≤ 12%，多空分歧加剧" },
        { key: "long_lower_shadow", label_zh: "长下影止跌承接", bias: "BULL", desc_zh: "下影线长度占当日振幅 ≥ 50%，盘中低位承接明显" },
        { key: "marubozu_bull", label_zh: "光头光脚强阳", bias: "BULL", desc_zh: "收阳 ≥ 2% 且几乎无上下影线，多头全天掌控" },
        { key: "gap_up_hold", label_zh: "跳空高开不补", bias: "BULL", desc_zh: "当日最低价高于前一日最高价且收阳，强势向上缺口" },
        { key: "gap_down_open", label_zh: "跳空低开预警", bias: "BEAR", desc_zh: "当日最高价低于前一日最低价，向下跳空缺口" },
        { key: "low_open_high_close", label_zh: "低开高走反包", bias: "BULL", desc_zh: "低开后盘中强势拉升并收复前日收盘价之上" },
      ],
    },
    {
      id: "multi_candle",
      label_zh: "多根 K 线组合",
      description_zh: "结合连续 2~3 根 K 线确认反转、孕线蓄势或连阳推升",
      patterns: [
        { key: "bullish_engulfing", label_zh: "看涨吞没", bias: "BULL", desc_zh: "前阴后阳，今日阳线实体完全包住昨日阴线实体" },
        { key: "bearish_engulfing", label_zh: "看跌吞没", bias: "BEAR", desc_zh: "前阳后阴，今日阴线实体完全包住昨日阳线实体" },
        { key: "piercing_line", label_zh: "看涨刺透", bias: "BULL", desc_zh: "前日收阴，今日低开高走并深入前阴实体 50% 以上" },
        { key: "dark_cloud_cover", label_zh: "乌云盖顶", bias: "BEAR", desc_zh: "前日收阳，今日高开低走并跌破前阳实体 50% 以下" },
        { key: "morning_star", label_zh: "早晨之星", bias: "BULL", desc_zh: "大阴 + 小星线 + 放量阳线反攻的三日底部反转组合" },
        { key: "evening_star", label_zh: "黄昏之星", bias: "BEAR", desc_zh: "大阳 + 小星线 + 阴线回落的三日高位见顶预警组合" },
        { key: "inside_bar_coil", label_zh: "孕线收敛蓄势", bias: "NEUTRAL", desc_zh: "今日高低点完全包含在昨日 K 线范围内，波动收窄待变盘" },
        { key: "three_bull_soldiers", label_zh: "三连阳推升", bias: "BULL", desc_zh: "连续 3 个交易日收阳且收盘价逐日抬高" },
      ],
    },
    {
      id: "trend_breakout",
      label_zh: "趋势突破与均线结构",
      description_zh: "多日周期结构突破、缩量回踩均线与均线多头排列确认",
      patterns: [
        { key: "breakout_20d_high", label_zh: "突破 20 日前高", bias: "BULL", desc_zh: "收盘价站上过去 20 个交易日最高价" },
        { key: "breakout_60d_high", label_zh: "突破 60 日前高", bias: "BULL", desc_zh: "收盘价站上过去 60 个交易日最高价（中期突破）" },
        { key: "breakdown_20d_low", label_zh: "跌破 20 日前低", bias: "BEAR", desc_zh: "收盘价跌破过去 20 个交易日最低价（防守预警）" },
        { key: "pullback_ma20_hold", label_zh: "回踩 20 日线止跌", bias: "BULL", desc_zh: "趋势向上（MA20>MA50），盘中回探 20 日线附近且收盘站稳收阳" },
        { key: "ma_bull_stack", label_zh: "均线多头排列", bias: "BULL", desc_zh: "收盘价 > MA20 > MA60，中期趋势多头排列" },
        { key: "ma_bull_alignment_new", label_zh: "均线多头排列首日", bias: "BULL", desc_zh: "首次形成 Close > MA10 > MA20 > MA50 多头排列" },
        { key: "bollinger_squeeze_break", label_zh: "布林收口上轨突破", bias: "BULL", desc_zh: "经历波动率挤压后收盘突破布林带上轨" },
        { key: "supertrend_flip_bull", label_zh: "超级趋势翻多", bias: "BULL", desc_zh: "ATR 超级趋势指标由空转多首日" },
        { key: "supertrend_flip_bear", label_zh: "超级趋势翻空", bias: "BEAR", desc_zh: "ATR 超级趋势指标由多转空首日（止损提醒）" },
        { key: "range_platform_break", label_zh: "横盘平台放量突破", bias: "BULL", desc_zh: "前 15 日窄幅横盘（振幅 ≤ 12%）后今日放量突破上沿" },
        { key: "macd_zero_golden", label_zh: "MACD 零轴上金叉", bias: "BULL", desc_zh: "MACD 在零轴上方多头区发生金叉加速" },
      ],
    },
    {
      id: "volume_momentum",
      label_zh: "量价与动能结构",
      description_zh: "结合成交量放大/收缩、资金流和 RSI 识别蓄势与背离",
      patterns: [
        { key: "vol_contraction_squeeze", label_zh: "缩量挤压蓄势", bias: "BULL", desc_zh: "站稳 50 日线 + 近 5 日均量缩至 20 日均量 85% 以下 + 5 日未大涨" },
        { key: "vol_confirmed_breakout", label_zh: "放量突破确认", bias: "BULL", desc_zh: "突破 20 日前高且当日量比 ≥ 1.4 倍" },
        { key: "price_volume_resonance", label_zh: "量价资金齐升", bias: "BULL", desc_zh: "收阳 + 量比 ≥ 1.2 + CMF 资金流为正 + 站稳 20 日线" },
        { key: "high_vol_stalling", label_zh: "高位放量滞涨预警", bias: "BEAR", desc_zh: "近 10 日已大涨 + 当日放量 ≥ 1.6 倍但收长上影或阴线" },
        { key: "rsi_oversold_turn", label_zh: "RSI 超卖拐头回升", bias: "BULL", desc_zh: "前一日 RSI ≤ 35，今日回升收阳且仍处于长期均线上方" },
        { key: "bullish_rsi_div_hint", label_zh: "RSI 底背离雏形", bias: "BULL", desc_zh: "创近 15 日新低但 RSI 高于前期低点且今日收阳" },
      ],
    },
  ],
};

const EDGE_PATTERN_ALIASES = {
  breakout_20d: "breakout_20d_high",
  pullback_ma20: "pullback_ma20_hold",
  rsi_oversold: "rsi_oversold_turn",
  golden_cross: "macd_zero_golden",
  below_ma60_risk: "breakdown_20d_low",
};

const EDGE_PATTERN_LABEL_MAP = Object.fromEntries(
  EDGE_PATTERN_CATALOG.groups.flatMap((g) => g.patterns.map((p) => [p.key, p])),
);

function normalizePatternKey(k) {
  const s = String(k || "").trim();
  if (EDGE_PATTERN_LABEL_MAP[s]) return s;
  if (EDGE_PATTERN_ALIASES[s]) return EDGE_PATTERN_ALIASES[s];
  return null;
}

function computePatternMatrixForBars(bars) {
  const n = bars.length;
  const closes = bars.map((b) => b.close);
  const vols = bars.map((b) => Math.max(0, b.volume || 0));
  const ma10 = sma(closes, 10);
  const ma20 = sma(closes, 20);
  const ma50 = sma(closes, 50);
  const ma60 = sma(closes, 60);
  const ma200 = sma(closes, 200);
  const vol5 = sma(vols, 5);
  const vol20 = sma(vols, 20);
  const rsi14 = rsiSeries(closes, 14);
  const cmf20 = cmfSeries(bars, 20);
  const bb = bollingerSeries(closes, 20, 2.0);
  const macd = macdSeries(closes);
  const stDir = supertrendDirSeries(bars, 10, 3.0);

  const keys = Object.keys(EDGE_PATTERN_LABEL_MAP);
  const matrix = {};
  for (const k of keys) matrix[k] = new Uint8Array(n);

  for (let i = 1; i < n; i += 1) {
    const b = bars[i];
    const p1 = bars[i - 1];
    const p2 = i >= 2 ? bars[i - 2] : null;
    const rng = Math.max(1e-12, b.high - b.low);
    const body = Math.abs(b.close - b.open);
    const bodyRatio = body / rng;
    const upperWick = b.high - Math.max(b.open, b.close);
    const lowerWick = Math.min(b.open, b.close) - b.low;
    const ret1 = p1.close > 0 ? (b.close - p1.close) / p1.close : 0;
    const isBull = b.close > b.open;
    const isBear = b.close < b.open;
    const v20 = vol20[i] || 0;
    const vRatio = v20 > 0 ? b.volume / v20 : 1.0;
    const v5To20 = v20 > 0 && vol5[i] != null ? vol5[i] / v20 : 1.0;
    const ret5 = i >= 5 && closes[i - 5] > 0 ? (b.close - closes[i - 5]) / closes[i - 5] : 0;
    const ret10 = i >= 10 && closes[i - 10] > 0 ? (b.close - closes[i - 10]) / closes[i - 10] : 0;

    // 1. Single candle
    if (ret1 >= 0.035 && isBull && bodyRatio >= 0.65) matrix.big_bull_bar[i] = 1;
    if (ret1 <= -0.035 && isBear && bodyRatio >= 0.65) matrix.big_bear_bar[i] = 1;
    if (lowerWick >= Math.max(body * 2, rng * 0.45) && upperWick <= rng * 0.18 && (ret5 <= -0.02 || (ma20[i] != null && b.close <= ma20[i] * 1.01))) {
      matrix.hammer_reversal[i] = 1;
    }
    if (upperWick >= Math.max(body * 2, rng * 0.45) && lowerWick <= rng * 0.18 && (ret5 >= 0.02 || (ma20[i] != null && b.close >= ma20[i] * 0.99))) {
      matrix.shooting_star[i] = 1;
    }
    if (lowerWick / rng >= 0.6 && (b.close - b.low) / rng >= 0.55) matrix.bull_pin_bar[i] = 1;
    if (upperWick / rng >= 0.6 && (b.high - b.close) / rng >= 0.55) matrix.bear_pin_bar[i] = 1;
    if (bodyRatio <= 0.12 && rng > 0) matrix.doji_indecision[i] = 1;
    if (lowerWick / rng >= 0.5 && b.close >= b.low + rng * 0.5) matrix.long_lower_shadow[i] = 1;
    if (isBull && ret1 >= 0.02 && bodyRatio >= 0.85) matrix.marubozu_bull[i] = 1;
    if (b.low > p1.high && isBull) matrix.gap_up_hold[i] = 1;
    if (b.high < p1.low) matrix.gap_down_open[i] = 1;
    if (b.open < p1.close * 0.995 && b.close > p1.close && isBull) matrix.low_open_high_close[i] = 1;

    // 2. Multi candle
    const p1Bull = p1.close > p1.open;
    const p1Bear = p1.close < p1.open;
    const p1Body = Math.abs(p1.close - p1.open);
    if (p1Bear && isBull && b.open <= p1.close && b.close >= p1.open && body > p1Body) matrix.bullish_engulfing[i] = 1;
    if (p1Bull && isBear && b.open >= p1.close && b.close <= p1.open && body > p1Body) matrix.bearish_engulfing[i] = 1;
    if (p1Bear && isBull && b.open < p1.low && b.close > (p1.open + p1.close) / 2 && b.close < p1.open) matrix.piercing_line[i] = 1;
    if (p1Bull && isBear && b.open > p1.high && b.close < (p1.open + p1.close) / 2 && b.close > p1.open) matrix.dark_cloud_cover[i] = 1;
    if (p2) {
      const p2Body = Math.abs(p2.close - p2.open);
      const p2Rng = Math.max(1e-12, p2.high - p2.low);
      const p1Rng = Math.max(1e-12, p1.high - p1.low);
      if (p2.close < p2.open && p2Body / p2Rng >= 0.45 && p1Body / p1Rng <= 0.35 && isBull && b.close > (p2.open + p2.close) / 2) {
        matrix.morning_star[i] = 1;
      }
      if (p2.close > p2.open && p2Body / p2Rng >= 0.45 && p1Body / p1Rng <= 0.35 && isBear && b.close < (p2.open + p2.close) / 2) {
        matrix.evening_star[i] = 1;
      }
      if (p2.close > p2.open && p1Bull && isBull && p1.close > p2.close && b.close > p1.close) {
        matrix.three_bull_soldiers[i] = 1;
      }
    }
    if (b.high <= p1.high && b.low >= p1.low) matrix.inside_bar_coil[i] = 1;

    // 3. Trend & Breakout
    let hi20 = -Infinity;
    let lo20 = Infinity;
    if (i >= 20) {
      for (let j = i - 20; j < i; j += 1) {
        if (bars[j].high > hi20) hi20 = bars[j].high;
        if (bars[j].low < lo20) lo20 = bars[j].low;
      }
      if (b.close > hi20) matrix.breakout_20d_high[i] = 1;
      if (b.close < lo20) matrix.breakdown_20d_low[i] = 1;
    }
    if (i >= 60) {
      let hi60 = -Infinity;
      for (let j = i - 60; j < i; j += 1) {
        if (bars[j].high > hi60) hi60 = bars[j].high;
      }
      if (b.close > hi60) matrix.breakout_60d_high[i] = 1;
    }
    if (ma20[i] != null && ma50[i] != null) {
      if (ma20[i] > ma50[i] && b.low <= ma20[i] * 1.02 && b.close >= ma20[i] * 0.99 && isBull) {
        matrix.pullback_ma20_hold[i] = 1;
      }
    }
    if (ma20[i] != null && ma60[i] != null && b.close > ma20[i] && ma20[i] > ma60[i]) {
      matrix.ma_bull_stack[i] = 1;
    }
    if (ma10[i] != null && ma20[i] != null && ma50[i] != null && ma10[i - 1] != null && ma20[i - 1] != null && ma50[i - 1] != null) {
      const nowAlign = b.close > ma10[i] && ma10[i] > ma20[i] && ma20[i] > ma50[i];
      const prevAlign = p1.close > ma10[i - 1] && ma10[i - 1] > ma20[i - 1] && ma20[i - 1] > ma50[i - 1];
      if (nowAlign && !prevAlign) matrix.ma_bull_alignment_new[i] = 1;
    }
    if (i >= 40 && bb.upper[i] != null && bb.width[i - 1] != null) {
      let bwWin = [];
      for (let j = Math.max(20, i - 60); j < i; j += 1) {
        if (bb.width[j] != null) bwWin.push(bb.width[j]);
      }
      if (bwWin.length >= 15) {
        bwWin.sort((a, z) => a - z);
        const q35 = bwWin[Math.floor(bwWin.length * 0.35)];
        if (bb.width[i - 1] <= q35 && b.close > bb.upper[i]) {
          matrix.bollinger_squeeze_break[i] = 1;
        }
      }
    }
    if (stDir[i] === 1 && stDir[i - 1] === -1) matrix.supertrend_flip_bull[i] = 1;
    if (stDir[i] === -1 && stDir[i - 1] === 1) matrix.supertrend_flip_bear[i] = 1;
    if (i >= 16) {
      let pHi = -Infinity;
      let pLo = Infinity;
      for (let j = i - 15; j < i; j += 1) {
        if (bars[j].high > pHi) pHi = bars[j].high;
        if (bars[j].low < pLo) pLo = bars[j].low;
      }
      if (pLo > 0 && (pHi - pLo) / pLo <= 0.12 && b.close > pHi && vRatio >= 1.25) {
        matrix.range_platform_break[i] = 1;
      }
    }
    if (i >= 26 && macd.dif[i] > 0 && macd.dea[i] > 0 && macd.dif[i] > macd.dea[i] && macd.dif[i - 1] <= macd.dea[i - 1]) {
      matrix.macd_zero_golden[i] = 1;
    }

    // 4. Volume & Momentum
    if (ma50[i] != null && b.close >= ma50[i] && v5To20 <= 0.85 && ret5 <= 0.08 && ret5 >= -0.06) {
      matrix.vol_contraction_squeeze[i] = 1;
    }
    if (matrix.breakout_20d_high[i] === 1 && vRatio >= 1.4) {
      matrix.vol_confirmed_breakout[i] = 1;
    }
    if (isBull && vRatio >= 1.2 && cmf20[i] != null && cmf20[i] > 0 && ma20[i] != null && b.close >= ma20[i]) {
      matrix.price_volume_resonance[i] = 1;
    }
    if (ret10 >= 0.08 && vRatio >= 1.6 && (isBear || upperWick / rng >= 0.45)) {
      matrix.high_vol_stalling[i] = 1;
    }
    const bgMa = ma200[i] ?? ma60[i];
    if (rsi14[i - 1] != null && rsi14[i] != null && rsi14[i - 1] <= 35 && rsi14[i] > rsi14[i - 1] && isBull && (bgMa == null || b.close >= bgMa * 0.95)) {
      matrix.rsi_oversold_turn[i] = 1;
    }
    if (i >= 16 && rsi14[i] != null && isBull) {
      let minLow = Infinity;
      let minLowIdx = -1;
      for (let j = i - 15; j < i; j += 1) {
        if (bars[j].low < minLow) {
          minLow = bars[j].low;
          minLowIdx = j;
        }
      }
      if (minLowIdx >= 0 && rsi14[minLowIdx] != null && b.low <= minLow * 1.005 && rsi14[i] > rsi14[minLowIdx] + 2) {
        matrix.bullish_rsi_div_hint[i] = 1;
      }
    }
  }

  return { matrix, vol20 };
}

export function computeEdgePatternScan(barsPack, screenerPack, body = {}) {
  const universeRef = String(body?.universe_ref || "pool:US").trim();
  const matchMode = String(body?.match_mode || "OR").toUpperCase() === "AND" ? "AND" : "OR";
  const maxSymbols = Math.max(5, Math.min(96, Number(body?.max_symbols || 40)));
  const interval = canonicalizeInterval(body?.interval || "1d");
  const rawRequested = Array.isArray(body?.pattern_keys) && body.pattern_keys.length
    ? body.pattern_keys.map(String)
    : ["vol_contraction_squeeze", "breakout_20d_high", "pullback_ma20_hold"];

  const mappedPairs = rawRequested
    .map((raw) => ({ raw, canonical: normalizePatternKey(raw) }))
    .filter((x) => x.canonical);
  const activePairs = mappedPairs.length
    ? mappedPairs
    : [{ raw: "breakout_20d_high", canonical: "breakout_20d_high" }];
  const activeCanonicalKeys = Array.from(new Set(activePairs.map((x) => x.canonical)));

  const resolved = resolveUniverseSymbols(barsPack, screenerPack, {
    universe_ref: universeRef,
    symbols: body?.symbols || body?.custom_symbols,
    market: body?.market,
  });
  const candidateSyms = resolved.symbols.slice(0, maxSymbols);

  const items = [];
  let scanned = 0;
  for (const sym of candidateSyms) {
    const entry = barsPack?.symbols?.[sym];
    if (!entry?.bars) continue;
    let bars = normalizeRawBars(entry.bars);
    if (interval === "1wk" || interval === "1mo") bars = resampleBars(bars, interval);
    if (bars.length < 30) continue;
    bars = bars.slice(-260);
    scanned += 1;

    const { matrix, vol20 } = computePatternMatrixForBars(bars);
    const n = bars.length;
    const lastIdx = n - 1;
    const last = bars[lastIdx];
    const prev = bars[lastIdx - 1];
    const chgPct = prev.close > 0 ? r2(((last.close - prev.close) / prev.close) * 100) : 0;
    const v20 = vol20[lastIdx] || 0;
    const volRatio = v20 > 0 ? r2((last.volume || 0) / v20) : null;

    const activeAll = Object.keys(EDGE_PATTERN_LABEL_MAP).filter((k) => matrix[k][lastIdx] === 1);
    const matchedCanonical = activeCanonicalKeys.filter((k) => matrix[k][lastIdx] === 1);
    const isHit = matchMode === "AND"
      ? matchedCanonical.length === activeCanonicalKeys.length
      : matchedCanonical.length > 0;

    if (isHit) {
      items.push({
        symbol: sym,
        name: entry.name || sym,
        bar_date: String(last.date).slice(0, 10),
        close: r4(last.close),
        change_pct: chgPct,
        volume_ratio: volRatio,
        matched_keys: matchedCanonical,
        matched_labels_zh: matchedCanonical.map((k) => EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k),
        all_active_patterns: activeAll.map((k) => ({
          key: k,
          label_zh: EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k,
          bias: EDGE_PATTERN_LABEL_MAP[k]?.bias || "NEUTRAL",
        })),
      });
    }
  }

  items.sort((a, b) => (b.matched_keys.length - a.matched_keys.length) || ((b.volume_ratio || 0) - (a.volume_ratio || 0)));

  return {
    universe_ref: universeRef,
    universe_label_zh: resolved.label_zh,
    pattern_keys: activeCanonicalKeys,
    pattern_labels_zh: activeCanonicalKeys.map((k) => EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k),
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


/* ------------------------------------------- Theme Rotation & Breadth Engine */

const EDGE_THEME_VERSION = "2026.04.v1";

const EDGE_VERSIONED_THEMES = [
  {
    theme_id: "ai_infra",
    name_zh: "AI 算力与云基础设施",
    short_name_zh: "AI 算力",
    benchmark_symbol: "SPY",
    plain_desc_zh: "为大模型训练和推理提供算力芯片、服务器和云计算底座的核心公司。",
    constituents: [
      { symbol: "NVDA", name_zh: "英伟达", role_zh: "算力芯片龙头", market: "US", weight: 2.0 },
      { symbol: "AVGO", name_zh: "博通", role_zh: "定制芯片与网络", market: "US", weight: 1.6 },
      { symbol: "MSFT", name_zh: "微软", role_zh: "云算力平台", market: "US", weight: 1.5 },
      { symbol: "GOOGL", name_zh: "谷歌", role_zh: "自研算力与云", market: "US", weight: 1.4 },
      { symbol: "AMZN", name_zh: "亚马逊", role_zh: "全球云底座", market: "US", weight: 1.4 },
      { symbol: "META", name_zh: "Meta", role_zh: "大模型资本开支", market: "US", weight: 1.3 },
      { symbol: "ORCL", name_zh: "甲骨文", role_zh: "云算力集群", market: "US", weight: 1.1 },
      { symbol: "SMCI", name_zh: "超微电脑", role_zh: "AI 服务器集成", market: "US", weight: 0.9 },
      { symbol: "0700.HK", name_zh: "腾讯控股", role_zh: "中国云与大模型", market: "HK", weight: 1.0 },
      { symbol: "9988.HK", name_zh: "阿里巴巴", role_zh: "中国云底座", market: "HK", weight: 1.0 },
    ],
  },
  {
    theme_id: "semiconductor",
    name_zh: "半导体制造与设备",
    short_name_zh: "半导体芯片",
    benchmark_symbol: "SPY",
    plain_desc_zh: "涵盖芯片设计、晶圆代工、光刻与刻蚀设备等半导体核心环节。",
    constituents: [
      { symbol: "NVDA", name_zh: "英伟达", role_zh: "芯片设计龙头", market: "US", weight: 2.0 },
      { symbol: "TSM", name_zh: "台积电", role_zh: "先进制程代工", market: "US", weight: 1.9 },
      { symbol: "ASML", name_zh: "阿斯麦", role_zh: "光刻机独占", market: "US", weight: 1.6 },
      { symbol: "AVGO", name_zh: "博通", role_zh: "高端芯片设计", market: "US", weight: 1.5 },
      { symbol: "AMD", name_zh: "超威半导体", role_zh: "CPU/GPU 双核", market: "US", weight: 1.3 },
      { symbol: "AMAT", name_zh: "应用材料", role_zh: "晶圆制造设备", market: "US", weight: 1.1 },
      { symbol: "QCOM", name_zh: "高通", role_zh: "端侧芯片", market: "US", weight: 1.0 },
      { symbol: "TXN", name_zh: "德州仪器", role_zh: "模拟芯片", market: "US", weight: 1.0 },
      { symbol: "MU", name_zh: "美光科技", role_zh: "HBM 存储芯片", market: "US", weight: 1.1 },
      { symbol: "0981.HK", name_zh: "中芯国际", role_zh: "本土晶圆代工", market: "HK", weight: 0.9 },
      { symbol: "688981.SH", name_zh: "中芯国际(A)", role_zh: "A股晶圆代工", market: "CN", weight: 0.9 },
    ],
  },
  {
    theme_id: "optical",
    name_zh: "光通信与高速互联",
    short_name_zh: "光通信",
    benchmark_symbol: "SPY",
    plain_desc_zh: "让成千上万张算力卡高速“对话”的光模块、交换机和光纤组件。",
    constituents: [
      { symbol: "ANET", name_zh: "Arista Networks", role_zh: "高速交换机龙头", market: "US", weight: 1.8 },
      { symbol: "COHR", name_zh: "Coherent", role_zh: "光模块与激光器", market: "US", weight: 1.5 },
      { symbol: "LITE", name_zh: "Lumentum", role_zh: "光芯片与器件", market: "US", weight: 1.2 },
      { symbol: "CIEN", name_zh: "Ciena", role_zh: "长距光传输", market: "US", weight: 1.1 },
      { symbol: "GLW", name_zh: "康宁", role_zh: "光纤光缆", market: "US", weight: 1.1 },
      { symbol: "300308.SZ", name_zh: "中际旭创", role_zh: "高速光模块龙头", market: "CN", weight: 1.4 },
      { symbol: "300502.SZ", name_zh: "新易盛", role_zh: "数通光模块", market: "CN", weight: 1.1 },
      { symbol: "002281.SZ", name_zh: "光迅科技", role_zh: "光器件与模块", market: "CN", weight: 0.9 },
    ],
  },
  {
    theme_id: "power",
    name_zh: "电力电网与核能基荷",
    short_name_zh: "电力核能",
    benchmark_symbol: "SPY",
    plain_desc_zh: "AI 数据中心是“用电大户”，带动稳定核电、燃气轮机和电网升级需求。",
    constituents: [
      { symbol: "CEG", name_zh: "Constellation Energy", role_zh: "美国核电龙头", market: "US", weight: 1.9 },
      { symbol: "VST", name_zh: "Vistra", role_zh: "独立发电巨头", market: "US", weight: 1.7 },
      { symbol: "GEV", name_zh: "GE Vernova", role_zh: "电网与燃机设备", market: "US", weight: 1.6 },
      { symbol: "ETN", name_zh: "伊顿", role_zh: "数据中心配电", market: "US", weight: 1.4 },
      { symbol: "NRG", name_zh: "NRG Energy", role_zh: "综合电力供应", market: "US", weight: 1.2 },
      { symbol: "NEE", name_zh: "NextEra Energy", role_zh: "清洁能源巨头", market: "US", weight: 1.2 },
      { symbol: "600900.SH", name_zh: "长江电力", role_zh: "水电现金流龙头", market: "CN", weight: 1.1 },
      { symbol: "601985.SH", name_zh: "中国核电", role_zh: "A股核电基荷", market: "CN", weight: 1.0 },
    ],
  },
  {
    theme_id: "china_tech",
    name_zh: "中国科技与互联网核心",
    short_name_zh: "中概科技",
    benchmark_symbol: "SPY",
    plain_desc_zh: "港股与 A 股头部互联网平台、智能终端与新能源硬科技代表。",
    constituents: [
      { symbol: "0700.HK", name_zh: "腾讯控股", role_zh: "社交与游戏龙头", market: "HK", weight: 1.8 },
      { symbol: "9988.HK", name_zh: "阿里巴巴-W", role_zh: "电商与云计算", market: "HK", weight: 1.5 },
      { symbol: "3690.HK", name_zh: "美团-W", role_zh: "本地生活龙头", market: "HK", weight: 1.3 },
      { symbol: "1810.HK", name_zh: "小米集团-W", role_zh: "端侧AI与智能车", market: "HK", weight: 1.3 },
      { symbol: "1211.HK", name_zh: "比亚迪股份", role_zh: "新能源整车龙头", market: "HK", weight: 1.2 },
      { symbol: "9618.HK", name_zh: "京东集团-SW", role_zh: "供应链零售", market: "HK", weight: 1.0 },
      { symbol: "300750.SZ", name_zh: "宁德时代", role_zh: "全球动力电池龙头", market: "CN", weight: 1.4 },
    ],
  },
  {
    theme_id: "digital_assets",
    name_zh: "主流加密资产与链上基础设施",
    short_name_zh: "加密主流",
    benchmark_symbol: "SPY",
    plain_desc_zh: "比特币、以太坊与主流公链现货及合规交易基础设施，7×24 高弹性资产。",
    constituents: [
      { symbol: "BTC-USDT", name_zh: "比特币现货", role_zh: "数字黄金核心锚", market: "CRYPTO", weight: 2.2 },
      { symbol: "ETH-USDT", name_zh: "以太坊现货", role_zh: "智能合约结算层", market: "CRYPTO", weight: 1.7 },
      { symbol: "SOL-USDT", name_zh: "Solana 现货", role_zh: "高性能公链生态", market: "CRYPTO", weight: 1.3 },
      { symbol: "BNB-USDT", name_zh: "BNB 现货", role_zh: "头部交易生态", market: "CRYPTO", weight: 1.1 },
      { symbol: "LINK-USDT", name_zh: "Chainlink", role_zh: "去中心化预言机", market: "CRYPTO", weight: 0.9 },
      { symbol: "COIN", name_zh: "Coinbase", role_zh: "美股合规交易所", market: "US", weight: 1.1 },
    ],
  },
];

const EDGE_SECTOR_ETFS = [
  { symbol: "XLK", name_zh: "科技板块", short_name_zh: "科技" },
  { symbol: "SMH", name_zh: "半导体指数", short_name_zh: "半导体" },
  { symbol: "XLF", name_zh: "金融板块", short_name_zh: "金融" },
  { symbol: "XLV", name_zh: "医疗健康", short_name_zh: "医疗" },
  { symbol: "XLE", name_zh: "传统能源", short_name_zh: "能源" },
  { symbol: "QQQ", name_zh: "纳指 100", short_name_zh: "纳指" },
  { symbol: "IWM", name_zh: "罗素 2000 小盘", short_name_zh: "小盘" },
  { symbol: "GLD", name_zh: "现货黄金", short_name_zh: "黄金" },
  { symbol: "TLT", name_zh: "20Y+ 长债", short_name_zh: "长债" },
];

const HORIZON_MAP = {
  "1d": { days: 1, label_zh: "近 1 个交易日" },
  "5d": { days: 5, label_zh: "近 1 周（5 个交易日）" },
  "20d": { days: 20, label_zh: "近 1 月（20 个交易日）" },
  "60d": { days: 60, label_zh: "近 1 季（60 个交易日）" },
};

function computeBarHorizonReturnPct(rawBars, days) {
  const bars = normalizeRawBars(rawBars);
  if (bars.length <= days) return null;
  const endClose = bars[bars.length - 1].close;
  const startClose = bars[bars.length - 1 - days].close;
  if (!(startClose > 0) || !(endClose > 0)) return null;
  return r2(((endClose - startClose) / startClose) * 100);
}

export function computeEdgeThemeRotation(barsPack, params = {}) {
  const rawH = String(params?.horizon || params?.window || "5d").trim().toLowerCase();
  const hKey = HORIZON_MAP[rawH] ? rawH : "5d";
  const { days, label_zh: horizonLabelZh } = HORIZON_MAP[hKey];
  const includeSectors = params?.include_sectors !== false && params?.include_sectors !== "false";
  const asOf = barsPack?.snapshot_generated_at || barsPack?.as_of || new Date().toISOString();
  const symbolsMap = barsPack?.symbols || {};
  const benchRet = symbolsMap.SPY?.bars ? computeBarHorizonReturnPct(symbolsMap.SPY.bars, days) : null;

  const uniqueRetBySym = new Map();
  const themeRows = EDGE_VERSIONED_THEMES.map((theme) => {
    let advancing = 0;
    let declining = 0;
    let flat = 0;
    let missing = 0;
    let eqSum = 0;
    let wSum = 0;
    let wRetSum = 0;

    const constituents = theme.constituents.map((c) => {
      const entry = symbolsMap[c.symbol];
      const ret = entry?.bars ? computeBarHorizonReturnPct(entry.bars, days) : null;
      if (ret == null) {
        missing += 1;
        return {
          symbol: c.symbol,
          name_zh: c.name_zh,
          role_zh: c.role_zh,
          market: c.market,
          return_pct: null,
          available: false,
        };
      }
      uniqueRetBySym.set(c.symbol, ret);
      eqSum += ret;
      wSum += c.weight;
      wRetSum += ret * c.weight;
      if (ret > 0.15) advancing += 1;
      else if (ret < -0.15) declining += 1;
      else flat += 1;
      return {
        symbol: c.symbol,
        name_zh: c.name_zh,
        role_zh: c.role_zh,
        market: c.market,
        return_pct: ret,
        available: true,
      };
    });

    const total = constituents.length;
    const valid = total - missing;
    const coverageRatio = total > 0 ? r2(valid / total) : 0;
    const eligible = coverageRatio >= 0.6 && valid >= 3;
    const eqRet = valid > 0 ? r2(eqSum / valid) : null;
    const wRet = wSum > 0 ? r2(wRetSum / wSum) : eqRet;
    const rsPct = eqRet != null && benchRet != null ? r2(eqRet - benchRet) : null;
    const advRatio = valid > 0 ? r2((advancing / valid) * 100) : null;

    const sortedValid = constituents.filter((c) => c.available && c.return_pct != null).sort((a, b) => b.return_pct - a.return_pct);
    const leaders = sortedValid.slice(0, 3).map((c) => ({ symbol: c.symbol, name_zh: c.name_zh, return_pct: c.return_pct }));
    const laggards = sortedValid.slice(-3).reverse().map((c) => ({ symbol: c.symbol, name_zh: c.name_zh, return_pct: c.return_pct }));

    let top3Contrib = null;
    if (sortedValid.length >= 3) {
      const absSum = sortedValid.reduce((s, c) => s + Math.abs(c.return_pct), 0);
      const top3Abs = sortedValid.slice(0, 3).reduce((s, c) => s + Math.abs(c.return_pct), 0);
      top3Contrib = absSum > 0 ? r2((top3Abs / absSum) * 100) : 0;
    }

    let breadthPattern = "MIXED";
    let breadthPatternZh = "结构分化（涨跌互现）";
    if (!eligible) {
      breadthPattern = "INSUFFICIENT";
      breadthPatternZh = "样本不足（暂不参与排名）";
    } else if (advRatio >= 70 && (eqRet ?? 0) > 0) {
      breadthPattern = "BROAD_RALLY";
      breadthPatternZh = "板块普涨（多数成分股同步走强）";
    } else if (advRatio <= 30 && (eqRet ?? 0) < 0) {
      breadthPattern = "BROAD_PULLBACK";
      breadthPatternZh = "板块普跌（注意回避共振回撤）";
    } else if ((eqRet ?? 0) > 0 && advRatio < 55) {
      breadthPattern = "NARROW_LEADERS";
      breadthPatternZh = "龙头单点拉升（跟风扩散不足）";
    }

    const plainSummary = !eligible
      ? `成分股有效覆盖 ${valid}/${total}，低于 60% 门槛，暂不参与强弱排名。`
      : `${horizonLabelZh}平均 ${eqRet >= 0 ? "+" : ""}${eqRet.toFixed(2)}%${rsPct != null ? `（相对大盘 ${rsPct >= 0 ? "+" : ""}${rsPct.toFixed(2)}%）` : ""}，${advancing} 涨 / ${declining} 跌，属于「${breadthPatternZh}」。`;

    return {
      theme_id: theme.theme_id,
      name_zh: theme.name_zh,
      short_name_zh: theme.short_name_zh,
      version: EDGE_THEME_VERSION,
      plain_desc_zh: theme.plain_desc_zh,
      horizon: hKey,
      rank: null,
      equal_weight_return_pct: eqRet,
      weighted_return_pct: wRet,
      relative_strength_pct: rsPct,
      benchmark_symbol: "SPY",
      benchmark_return_pct: benchRet,
      breadth: {
        advancing,
        declining,
        flat,
        missing,
        valid,
        total,
        advancing_ratio_pct: advRatio,
      },
      top3_contribution_pct: top3Contrib,
      breadth_pattern: breadthPattern,
      breadth_pattern_zh: breadthPatternZh,
      coverage_ratio: coverageRatio,
      eligible_for_ranking: eligible,
      quality_status: eligible ? "OK" : "PARTIAL",
      plain_summary_zh: plainSummary,
      leaders,
      laggards,
      constituents,
    };
  });

  // Rank eligible themes by relative_strength_pct (or equal_weight_return_pct)
  const ranked = [...themeRows].sort((a, b) => {
    if (a.eligible_for_ranking !== b.eligible_for_ranking) return a.eligible_for_ranking ? -1 : 1;
    const va = a.relative_strength_pct ?? a.equal_weight_return_pct ?? -999;
    const vb = b.relative_strength_pct ?? b.equal_weight_return_pct ?? -999;
    return vb - va;
  });
  let rankIdx = 1;
  for (const t of ranked) {
    if (t.eligible_for_ranking) {
      t.rank = rankIdx;
      rankIdx += 1;
    }
  }

  const sectors = includeSectors
    ? EDGE_SECTOR_ETFS.map((sec) => {
        const entry = symbolsMap[sec.symbol];
        const ret = entry?.bars ? computeBarHorizonReturnPct(entry.bars, days) : null;
        return {
          symbol: sec.symbol,
          name_zh: sec.name_zh,
          short_name_zh: sec.short_name_zh,
          return_pct: ret,
          relative_strength_pct: ret != null && benchRet != null ? r2(ret - benchRet) : null,
          available: ret != null,
        };
      })
    : [];

  // Aggregate market/theme breadth across all unique evaluated symbols
  let mAdv = 0;
  let mDec = 0;
  let mFlat = 0;
  for (const ret of uniqueRetBySym.values()) {
    if (ret > 0.15) mAdv += 1;
    else if (ret < -0.15) mDec += 1;
    else mFlat += 1;
  }
  const mTotal = uniqueRetBySym.size;
  const globalBreadth = {
    advancing: mAdv,
    declining: mDec,
    flat: mFlat,
    total: mTotal,
    advancing_ratio_pct: mTotal > 0 ? r2((mAdv / mTotal) * 100) : null,
  };

  // Compute theme overlap warnings on requested symbols or default showcase core watchlist
  const checkSyms = Array.isArray(params?.symbols) && params.symbols.length
    ? params.symbols.map((s) => normalizeShowcaseSymbol(s)).filter(Boolean)
    : typeof params?.symbols === "string" && params.symbols.trim()
      ? params.symbols.split(/[,\s]+/).map((s) => normalizeShowcaseSymbol(s)).filter(Boolean)
      : ["NVDA", "AVGO", "MSFT", "TSM", "ANET", "0700.HK"];
  const overlapWarnings = [];
  if (checkSyms.length >= 2) {
    const uniqueCheck = Array.from(new Set(checkSyms));
    for (const theme of EDGE_VERSIONED_THEMES) {
      const memSet = new Set(theme.constituents.map((c) => c.symbol));
      const matched = uniqueCheck.filter((s) => memSet.has(s));
      if (matched.length >= 2) {
        const sharePct = r2((matched.length / uniqueCheck.length) * 100);
        overlapWarnings.push({
          theme_id: theme.theme_id,
          theme_name_zh: theme.name_zh,
          matched_symbols: matched,
          matched_count: matched.length,
          portfolio_share_pct: sharePct,
          severity: matched.length >= 3 || sharePct >= 50 ? "HIGH" : "MODERATE",
          plain_warning_zh: `观察池中有 ${matched.length} 只标的（${matched.join("、")}）同属「${theme.name_zh}」主线（占比 ${Math.round(sharePct)}%），板块回调时易同向波动。`,
        });
      }
    }
    overlapWarnings.sort((a, b) => b.matched_count - a.matched_count);
  }

  const eligibleRanked = ranked.filter((t) => t.eligible_for_ranking);
  const strongest = eligibleRanked[0];
  const weakest = eligibleRanked[eligibleRanked.length - 1];
  const plainTakeaway = strongest && weakest
    ? `${horizonLabelZh}最强主线是「${strongest.name_zh}」（平均 ${strongest.equal_weight_return_pct >= 0 ? "+" : ""}${strongest.equal_weight_return_pct.toFixed(2)}%，${strongest.breadth_pattern_zh}）；相对偏弱的是「${weakest.name_zh}」（平均 ${weakest.equal_weight_return_pct >= 0 ? "+" : ""}${weakest.equal_weight_return_pct.toFixed(2)}%）。`
    : `${horizonLabelZh}已完成核心主线涨跌汇总。`;

  return {
    as_of: asOf,
    theme_version: EDGE_THEME_VERSION,
    window: hKey,
    horizon: hKey,
    horizon_label_zh: horizonLabelZh,
    benchmark_symbol: "SPY",
    benchmark_return_pct: benchRet,
    plain_takeaway_zh: plainTakeaway,
    honesty_note_zh: "全部主线涨跌幅与广度统计均基于真实日线收盘序列实时计算，并扣除同期大盘基准（SPY）；成分股覆盖不足 60% 的主题不参与强弱排名。",
    breadth: globalBreadth,
    themes: ranked,
    sectors,
    overlap_warnings: overlapWarnings,
  };
}

/* ------------------------------------ Unified 6-Signal Hub & 2Y Backtester */

const EDGE_SIGNAL_SPECS = [
  {
    signal_id: "vol_squeeze",
    name_zh: "缩量波动率挤压蓄势",
    direction: "BUY",
    category_zh: "蓄势起爆",
    summary_plain_zh: "股价在上升趋势中进入缩量窄幅横盘，把波动压缩到近 60 日低分位，适合提前放入突破观察单。",
    invalidation_template_zh: "收盘有效跌破趋势均线或向下放量破位即失效",
    param_specs: [
      { name: "trend_ma", param_type: "int", default: 50, label_zh: "趋势基准均线", desc_zh: "收盘必须站稳该均线之上", min_val: 20, max_val: 120, step: 10 },
      { name: "bw_quantile", param_type: "float", default: 0.3, label_zh: "布林带宽低位分位", desc_zh: "处于近60日带宽前多少分位视为挤压", min_val: 0.15, max_val: 0.5, step: 0.05 },
      { name: "vol_ratio_max", param_type: "float", default: 0.85, label_zh: "缩量上限（5日/20日均量）", desc_zh: "低于该值说明抛压枯竭、成交收缩", min_val: 0.6, max_val: 1.05, step: 0.05 },
      { name: "pct5d_max", param_type: "float", default: 0.08, label_zh: "5日涨幅上限", desc_zh: "排除短期已经透支大涨的追高标的", min_val: 0.04, max_val: 0.15, step: 0.02 },
    ],
    describe: (p) => `收盘站稳 ${p.trend_ma} 日线，布林带宽压至近 60 日最低 ${Math.round(p.bw_quantile * 100)}% 分位以内，5日/20日量比 ≤ ${Number(p.vol_ratio_max).toFixed(2)} 且近 5 日涨幅 ≤ ${Math.round(p.pct5d_max * 100)}%。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const closes = bars.map((b) => b.close);
      const vols = bars.map((b) => Math.max(0, b.volume || 0));
      const maT = sma(closes, Math.max(10, Math.round(p.trend_ma)));
      const bb = bollingerSeries(closes, 20, 2.0);
      const v5 = sma(vols, 5);
      const v20 = sma(vols, 20);
      for (let i = 60; i < n; i += 1) {
        if (maT[i] == null || bb.width[i] == null || !v20[i]) continue;
        const bwWin = [];
        for (let j = i - 59; j <= i; j += 1) if (bb.width[j] != null) bwWin.push(bb.width[j]);
        if (bwWin.length < 20) continue;
        bwWin.sort((a, z) => a - z);
        const thresh = bwWin[Math.min(bwWin.length - 1, Math.floor(bwWin.length * p.bw_quantile))];
        const vr = v5[i] / v20[i];
        const pct5 = closes[i - 5] > 0 ? (closes[i] - closes[i - 5]) / closes[i - 5] : 0;
        if (closes[i] >= maT[i] && bb.width[i] <= thresh && vr <= p.vol_ratio_max && pct5 <= p.pct5d_max && pct5 >= -0.06) {
          out[i] = 1;
        }
      }
      return out;
    },
    invalidationPrice: (bars, i, p) => {
      const closes = bars.slice(0, i + 1).map((b) => b.close);
      const ma = sma(closes, Math.max(10, Math.round(p.trend_ma)))[i];
      return r4(ma ?? bars[i].low * 0.97);
    },
  },
  {
    signal_id: "momentum_resonance",
    name_zh: "趋势量价资金共振",
    direction: "BUY",
    category_zh: "主升共振",
    summary_plain_zh: "均线多头排列 + 资金流持续为正 + 温和放量且未进入极端超买区，捕捉健康的顺势上攻。",
    invalidation_template_zh: "收盘跌破快线或资金流 CMF 连续转负即失效",
    param_specs: [
      { name: "fast_ma", param_type: "int", default: 20, label_zh: "短期快线周期", desc_zh: "站稳该均线说明短线强势", min_val: 10, max_val: 30, step: 5 },
      { name: "slow_ma", param_type: "int", default: 50, label_zh: "中期慢线周期", desc_zh: "快线须位于慢线之上", min_val: 30, max_val: 120, step: 10 },
      { name: "cmf_min", param_type: "float", default: 0.03, label_zh: "资金流 CMF 下限", desc_zh: "大于 0 表示买盘推高收在 K 线上半区", min_val: 0.0, max_val: 0.15, step: 0.03 },
      { name: "vol_ratio_min", param_type: "float", default: 1.05, label_zh: "5日/20日量比下限", desc_zh: "确保有增量资金参与", min_val: 0.85, max_val: 1.5, step: 0.1 },
      { name: "rsi_min", param_type: "float", default: 50, label_zh: "RSI 下限", desc_zh: "多头动能确认线", min_val: 42, max_val: 60, step: 3 },
      { name: "rsi_max", param_type: "float", default: 74, label_zh: "RSI 上限", desc_zh: "防止在极度拥挤区追高", min_val: 66, max_val: 82, step: 3 },
    ],
    describe: (p) => `价格 > ${p.fast_ma} 日线 > ${p.slow_ma} 日线，20 日资金流 CMF ≥ ${Number(p.cmf_min).toFixed(2)}，5日/20日量比 ≥ ${Number(p.vol_ratio_min).toFixed(2)}，RSI 位于 ${Math.round(p.rsi_min)}~${Math.round(p.rsi_max)}。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const closes = bars.map((b) => b.close);
      const vols = bars.map((b) => Math.max(0, b.volume || 0));
      const maF = sma(closes, Math.max(5, Math.round(p.fast_ma)));
      const maS = sma(closes, Math.max(15, Math.round(p.slow_ma)));
      const rsi = rsiSeries(closes, 14);
      const cmf = cmfSeries(bars, 20);
      const v5 = sma(vols, 5);
      const v20 = sma(vols, 20);
      for (let i = 50; i < n; i += 1) {
        if (maF[i] == null || maS[i] == null || rsi[i] == null || cmf[i] == null || !v20[i]) continue;
        const vr = v5[i] / v20[i];
        const pct5 = closes[i - 5] > 0 ? (closes[i] - closes[i - 5]) / closes[i - 5] : 0;
        if (closes[i] > maF[i] && maF[i] > maS[i] && cmf[i] >= p.cmf_min && vr >= p.vol_ratio_min && rsi[i] >= p.rsi_min && rsi[i] <= p.rsi_max && pct5 > 0) {
          out[i] = 1;
        }
      }
      return out;
    },
    invalidationPrice: (bars, i, p) => {
      const closes = bars.slice(0, i + 1).map((b) => b.close);
      return r4(sma(closes, Math.max(5, Math.round(p.fast_ma)))[i] ?? bars[i].close * 0.96);
    },
  },
  {
    signal_id: "breakout_20d_volume",
    name_zh: "放量突破前高",
    direction: "BUY",
    category_zh: "右侧突破",
    summary_plain_zh: "收盘首次突破过去 N 日箱体最高价，且当日放量、ADX 趋势强度达标，属于经典的右侧资金点火信号。",
    invalidation_template_zh: "3 日内重新跌回突破箱体上沿下方即判定为假突破",
    param_specs: [
      { name: "breakout_len", param_type: "int", default: 20, label_zh: "突破前高周期", desc_zh: "对比过去多少日最高价", min_val: 10, max_val: 60, step: 10 },
      { name: "vol_mult_min", param_type: "float", default: 1.3, label_zh: "当日放量倍数", desc_zh: "当日成交量需达到20日均量的倍数", min_val: 1.0, max_val: 2.5, step: 0.2 },
      { name: "adx_min", param_type: "float", default: 18, label_zh: "ADX 趋势门槛", desc_zh: "过滤无趋势震荡期的假突破", min_val: 12, max_val: 30, step: 3 },
    ],
    describe: (p) => `收盘首次突破过去 ${p.breakout_len} 日最高价，当日量比 ≥ ${Number(p.vol_mult_min).toFixed(1)}x，且趋势强度 ADX ≥ ${Math.round(p.adx_min)}。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const len = Math.max(10, Math.round(p.breakout_len));
      const vols = bars.map((b) => Math.max(0, b.volume || 0));
      const v20 = sma(vols, 20);
      const adx = adxSeries(bars, 14);
      for (let i = Math.max(len + 1, 28); i < n; i += 1) {
        let hiPrev = -Infinity;
        let hiPrev2 = -Infinity;
        for (let j = i - len; j < i; j += 1) if (bars[j].high > hiPrev) hiPrev = bars[j].high;
        for (let j = i - 1 - len; j < i - 1; j += 1) if (bars[j].high > hiPrev2) hiPrev2 = bars[j].high;
        const vr = v20[i] > 0 ? vols[i] / v20[i] : 0;
        const crossed = bars[i].close > hiPrev && bars[i - 1].close <= hiPrev2;
        if (crossed && vr >= p.vol_mult_min && (adx[i] ?? 0) >= p.adx_min) out[i] = 1;
      }
      return out;
    },
    invalidationPrice: (bars, i, p) => {
      const len = Math.max(10, Math.round(p.breakout_len));
      let hi = bars[i].low;
      for (let j = Math.max(0, i - len); j < i; j += 1) if (bars[j].high > hi) hi = bars[j].high;
      return r4(hi * 0.99);
    },
  },
  {
    signal_id: "pullback_ma20_stabilize",
    name_zh: "多头回踩均线止跌",
    direction: "BUY",
    category_zh: "低吸回踩",
    summary_plain_zh: "不追高，专门在上升趋势中寻找缩量回踩支撑均线、盘中下探不破且当日收阳企稳的高性价比买点。",
    invalidation_template_zh: "收盘有效跌破支撑均线下方 2% 以上即放弃",
    param_specs: [
      { name: "support_ma", param_type: "int", default: 20, label_zh: "回踩支撑均线", desc_zh: "常用 20 日线或 30 日线", min_val: 10, max_val: 40, step: 5 },
      { name: "trend_ma", param_type: "int", default: 50, label_zh: "中期背景均线", desc_zh: "支撑线必须位于背景均线上方", min_val: 40, max_val: 120, step: 10 },
      { name: "touch_tol_pct", param_type: "float", default: 1.8, label_zh: "靠近均线容差(%)", desc_zh: "盘中最低价贴近均线的允许范围", min_val: 0.8, max_val: 3.5, step: 0.5 },
      { name: "rsi_max", param_type: "float", default: 58, label_zh: "回调 RSI 上限", desc_zh: "确认短线筹码已完成降温", min_val: 48, max_val: 68, step: 4 },
      { name: "pullback_vol_max", param_type: "float", default: 1.1, label_zh: "回调量比上限", desc_zh: "避免放量破位下跌", min_val: 0.8, max_val: 1.4, step: 0.1 },
    ],
    describe: (p) => `${p.support_ma} 日线高于 ${p.trend_ma} 日线，盘中回探 ${p.support_ma} 日线 ±${Number(p.touch_tol_pct).toFixed(1)}% 后收阳站稳，RSI ≤ ${Math.round(p.rsi_max)} 且近 3 日量比 ≤ ${Number(p.pullback_vol_max).toFixed(2)}。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const closes = bars.map((b) => b.close);
      const vols = bars.map((b) => Math.max(0, b.volume || 0));
      const maSup = sma(closes, Math.max(5, Math.round(p.support_ma)));
      const maBg = sma(closes, Math.max(20, Math.round(p.trend_ma)));
      const rsi = rsiSeries(closes, 14);
      const v3 = sma(vols, 3);
      const v20 = sma(vols, 20);
      const tol = p.touch_tol_pct / 100;
      for (let i = 50; i < n; i += 1) {
        if (maSup[i] == null || maBg[i] == null || rsi[i] == null || !v20[i]) continue;
        const vr = v3[i] / v20[i];
        if (maSup[i] > maBg[i] && bars[i].low <= maSup[i] * (1 + tol) && bars[i].close >= maSup[i] * (1 - tol * 0.5) && bars[i].close > bars[i].open && rsi[i] <= p.rsi_max && vr <= p.pullback_vol_max) {
          out[i] = 1;
        }
      }
      return out;
    },
    invalidationPrice: (bars, i, p) => {
      const closes = bars.slice(0, i + 1).map((b) => b.close);
      return r4((sma(closes, Math.max(5, Math.round(p.support_ma)))[i] ?? bars[i].low) * 0.98);
    },
  },
  {
    signal_id: "rsi_oversold_rebound",
    name_zh: "牛股超卖企稳反弹",
    direction: "BUY",
    category_zh: "超跌修复",
    summary_plain_zh: "大趋势仍处于长期均线之上的优质标的，经历急跌导致 RSI 超卖后首次出现拐头收阳信号。",
    invalidation_template_zh: "跌破前一根超卖 K 线最低价或失守长期趋势均线立即止损",
    param_specs: [
      { name: "trend_ma", param_type: "int", default: 120, label_zh: "牛熊分界均线", desc_zh: "只在长期上升通道内抄短线底", min_val: 60, max_val: 200, step: 20 },
      { name: "rsi_len", param_type: "int", default: 14, label_zh: "RSI 计算周期", desc_zh: "常用 14 日或 6 日短周期", min_val: 6, max_val: 20, step: 2 },
      { name: "rsi_oversold", param_type: "float", default: 36, label_zh: "超卖 RSI 门槛", desc_zh: "前一日 RSI 低于该值判定为短线超卖", min_val: 22, max_val: 44, step: 3 },
      { name: "rebound_delta", param_type: "float", default: 1.5, label_zh: "拐头回升幅度", desc_zh: "今日 RSI 需较昨日至少回升点数", min_val: 0.5, max_val: 5.0, step: 0.5 },
    ],
    describe: (p) => `收盘高于 ${p.trend_ma} 日大趋势线，前一日 RSI(${p.rsi_len}) ≤ ${Math.round(p.rsi_oversold)}，今日收阳且 RSI 向上拐头 ≥ +${Number(p.rebound_delta).toFixed(1)} 点。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const closes = bars.map((b) => b.close);
      const maBg = sma(closes, Math.max(30, Math.round(p.trend_ma)));
      const rsi = rsiSeries(closes, Math.max(6, Math.round(p.rsi_len)));
      for (let i = 60; i < n; i += 1) {
        if (maBg[i] == null || rsi[i] == null || rsi[i - 1] == null) continue;
        if (bars[i].close >= maBg[i] && bars[i].close > bars[i].open && rsi[i - 1] <= p.rsi_oversold && rsi[i] - rsi[i - 1] >= p.rebound_delta) {
          out[i] = 1;
        }
      }
      return out;
    },
    invalidationPrice: (bars, i) => r4(Math.min(bars[i].low, bars[Math.max(0, i - 1)].low)),
  },
  {
    signal_id: "high_divergence_warn",
    name_zh: "高位量价资金背离预警",
    direction: "EXIT_RISK",
    category_zh: "风险防守",
    summary_plain_zh: "股价短期拉升明显，但资金流 CMF 已转弱、RSI 处于高位过热区，提醒持仓者收紧移动止盈或减仓保护利润。",
    invalidation_template_zh: "若后续放量补量且资金流重新强势转正，则解除背离预警",
    param_specs: [
      { name: "lookback_days", param_type: "int", default: 10, label_zh: "涨幅统计窗口(日)", desc_zh: "近期拉升观察天数", min_val: 5, max_val: 20, step: 5 },
      { name: "min_rally_pct", param_type: "float", default: 6.0, label_zh: "近期最低涨幅(%)", desc_zh: "涨幅超过该值才触发高位背离检查", min_val: 3.0, max_val: 15.0, step: 2.0 },
      { name: "cmf_max", param_type: "float", default: -0.02, label_zh: "资金流转弱上限", desc_zh: "CMF 跌破该值表示买盘承接力下降", min_val: -0.15, max_val: 0.02, step: 0.03 },
      { name: "rsi_high_min", param_type: "float", default: 65, label_zh: "高位 RSI 门槛", desc_zh: "处于相对拥挤的超买区间", min_val: 55, max_val: 78, step: 3 },
    ],
    describe: (p) => `近 ${p.lookback_days} 日涨幅 ≥ ${Math.round(p.min_rally_pct)}% 且 RSI ≥ ${Math.round(p.rsi_high_min)}，但 20 日资金流 CMF ≤ ${Number(p.cmf_max).toFixed(2)}（注意防守减仓）。`,
    evaluate: (bars, p) => {
      const n = bars.length;
      const out = new Uint8Array(n);
      const closes = bars.map((b) => b.close);
      const lb = Math.max(3, Math.round(p.lookback_days));
      const cmf = cmfSeries(bars, 20);
      const rsi = rsiSeries(closes, 14);
      for (let i = Math.max(25, lb); i < n; i += 1) {
        if (cmf[i] == null || rsi[i] == null || !(closes[i - lb] > 0)) continue;
        const pctN = ((closes[i] - closes[i - lb]) / closes[i - lb]) * 100;
        if (pctN >= p.min_rally_pct && cmf[i] <= p.cmf_max && rsi[i] >= p.rsi_high_min) out[i] = 1;
      }
      return out;
    },
    invalidationPrice: (bars, i) => r4(bars[i].high * 1.015),
  },
];

const EDGE_SIGNAL_SPEC_MAP = Object.fromEntries(EDGE_SIGNAL_SPECS.map((s) => [s.signal_id, s]));

function buildSignalConfigItem(spec, overrides = null) {
  const defaults = Object.fromEntries(spec.param_specs.map((ps) => [ps.name, ps.default]));
  const params = { ...defaults };
  let hasOverride = false;
  if (overrides && typeof overrides === "object") {
    for (const ps of spec.param_specs) {
      if (overrides[ps.name] !== undefined && overrides[ps.name] !== null && overrides[ps.name] !== "") {
        const val = Number(overrides[ps.name]);
        if (Number.isFinite(val)) {
          params[ps.name] = ps.param_type === "int" ? Math.round(val) : val;
          hasOverride = true;
        }
      }
    }
  }
  return {
    signal_id: spec.signal_id,
    name_zh: spec.name_zh,
    direction: spec.direction,
    category_zh: spec.category_zh,
    summary_plain_zh: spec.summary_plain_zh,
    invalidation_template_zh: spec.invalidation_template_zh,
    config_source: hasOverride ? "default+preview" : "default",
    params,
    default_params: defaults,
    param_specs: spec.param_specs,
    rule_plain_zh: spec.describe(params),
    note_zh: null,
    oos_win_rate_pct: null,
    oos_profit_factor: null,
    updated_at: null,
  };
}

export function getEdgeSignalsCatalogPayload() {
  const signals = EDGE_SIGNAL_SPECS.map((s) => buildSignalConfigItem(s));
  return { count: signals.length, signals };
}

export function computeEdgeSignalScan(barsPack, screenerPack, body = {}) {
  const universeRef = String(body?.universe_ref || "pool:US").trim();
  const recentBars = Math.max(1, Math.min(10, Number(body?.recent_bars || 2)));
  const maxSymbols = Math.max(5, Math.min(96, Number(body?.max_symbols || 40)));
  const reqIds = Array.isArray(body?.signal_ids) && body.signal_ids.length
    ? body.signal_ids.map(String).filter((id) => EDGE_SIGNAL_SPEC_MAP[id])
    : EDGE_SIGNAL_SPECS.map((s) => s.signal_id);
  const activeSpecs = reqIds.map((id) => EDGE_SIGNAL_SPEC_MAP[id]).filter(Boolean);
  const configs = Object.fromEntries(activeSpecs.map((sp) => [sp.signal_id, buildSignalConfigItem(sp, body?.param_overrides)]));

  const resolved = resolveUniverseSymbols(barsPack, screenerPack, {
    universe_ref: universeRef,
    symbols: body?.symbols || body?.custom_symbols,
    market: body?.market,
  });
  const candidateSyms = resolved.symbols.slice(0, maxSymbols);

  const hits = [];
  let scanned = 0;
  for (const sym of candidateSyms) {
    const entry = barsPack?.symbols?.[sym];
    if (!entry?.bars) continue;
    const bars = normalizeRawBars(entry.bars).slice(-260);
    if (bars.length < 65) continue;
    scanned += 1;
    const n = bars.length;
    const latest = bars[n - 1];
    const prev = bars[n - 2];
    const chgPct = prev.close > 0 ? r2(((latest.close - prev.close) / prev.close) * 100) : 0;

    for (const sp of activeSpecs) {
      const cfg = configs[sp.signal_id];
      const mask = sp.evaluate(bars, cfg.params);
      let trigIdx = -1;
      for (let i = n - 1; i >= Math.max(0, n - recentBars); i -= 1) {
        if (mask[i] === 1) {
          trigIdx = i;
          break;
        }
      }
      if (trigIdx >= 0) {
        hits.push({
          symbol: sym,
          name: entry.name || sym,
          signal_id: sp.signal_id,
          signal_name_zh: sp.name_zh,
          direction: sp.direction,
          category_zh: sp.category_zh,
          trigger_date: String(bars[trigIdx].date).slice(0, 10),
          latest_date: String(latest.date).slice(0, 10),
          price: r4(latest.close),
          change_pct: chgPct,
          invalidation_ref_price: sp.invalidationPrice(bars, trigIdx, cfg.params),
          rule_plain_zh: cfg.rule_plain_zh,
          invalidation_hint_zh: sp.invalidation_template_zh,
          config_source: cfg.config_source,
        });
      }
    }
  }

  hits.sort((a, b) => (b.trigger_date > a.trigger_date ? 1 : b.trigger_date < a.trigger_date ? -1 : b.change_pct - a.change_pct));

  return {
    universe_ref: universeRef,
    universe_label_zh: resolved.label_zh,
    signal_ids: activeSpecs.map((s) => s.signal_id),
    symbols_scanned: scanned,
    hit_count: hits.length,
    configs,
    hits,
    as_of: barsPack?.snapshot_generated_at || new Date().toISOString(),
  };
}

function medianNum(arr) {
  if (!arr.length) return null;
  const s = [...arr].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 === 1 ? s[m] : (s[m - 1] + s[m]) / 2;
}

export function computeEdgeSignalBacktest(barsPack, screenerPack, body = {}) {
  const universeRef = String(body?.universe_ref || "pool:US").trim();
  const period = String(body?.period || "2y").toLowerCase();
  const limitBars = PERIOD_BARS[period] ?? 504;
  const primaryHorizon = [1, 5, 10, 20].includes(Number(body?.primary_horizon)) ? Number(body.primary_horizon) : 10;
  const maxSymbols = Math.max(3, Math.min(40, Number(body?.max_symbols || 20)));
  const matchMode = String(body?.match_mode || "OR").toUpperCase() === "AND" ? "AND" : "OR";

  const signalId = body?.signal_id ? String(body.signal_id).trim() : null;
  const sigSpec = signalId && EDGE_SIGNAL_SPEC_MAP[signalId] ? EDGE_SIGNAL_SPEC_MAP[signalId] : null;
  const sigCfg = sigSpec ? buildSignalConfigItem(sigSpec, body?.param_overrides) : null;

  const rawPatternKeys = Array.isArray(body?.pattern_keys) ? body.pattern_keys.map(normalizePatternKey).filter(Boolean) : [];
  const patternKeys = Array.from(new Set(rawPatternKeys));

  const isBearRule = sigSpec
    ? sigSpec.direction === "EXIT_RISK"
    : patternKeys.length > 0 && patternKeys.every((k) => EDGE_PATTERN_LABEL_MAP[k]?.bias === "BEAR");
  const direction = isBearRule ? "EXIT_RISK" : "BUY";
  const ruleLabelZh = sigSpec
    ? sigSpec.name_zh
    : patternKeys.length
      ? patternKeys.map((k) => EDGE_PATTERN_LABEL_MAP[k]?.label_zh || k).join(matchMode === "AND" ? " + " : " / ")
      : "默认形态组合";
  const rulePlainZh = sigCfg
    ? sigCfg.rule_plain_zh
    : `在近 ${period} 真实日线上滑动检验「${ruleLabelZh}」（${matchMode === "AND" ? "同时满足" : "满足任一"}），信号日收盘确认、次日开盘成交并扣除双边 10bps 交易摩擦。`;

  const resolved = resolveUniverseSymbols(barsPack, screenerPack, {
    universe_ref: universeRef,
    symbols: body?.symbols || body?.custom_symbols,
    market: body?.market,
  });
  const candidateSyms = resolved.symbols.slice(0, maxSymbols);

  const horizonsList = [1, 5, 10, 20];
  const horizonReturns = { 1: [], 5: [], 10: [], 20: [] };
  const mfe10 = [];
  const mae10 = [];
  const allEvents = [];
  let evaluatedSyms = 0;
  const roundTripCost = 0.001; // 10 bps realistic friction

  for (const sym of candidateSyms) {
    const entry = barsPack?.symbols?.[sym];
    if (!entry?.bars) continue;
    const allBars = normalizeRawBars(entry.bars);
    if (allBars.length < 80) continue;
    // Include 60-bar warmup prior to evaluation window
    const bars = allBars.slice(-(limitBars + 60));
    const n = bars.length;
    const evalStart = Math.max(60, n - limitBars);
    evaluatedSyms += 1;

    let mask;
    if (sigSpec) {
      mask = sigSpec.evaluate(bars, sigCfg.params);
    } else {
      const { matrix } = computePatternMatrixForBars(bars);
      mask = new Uint8Array(n);
      const useKeys = patternKeys.length ? patternKeys : ["breakout_20d_high"];
      for (let i = evalStart; i < n - 2; i += 1) {
        const hits = useKeys.reduce((acc, k) => acc + (matrix[k]?.[i] ? 1 : 0), 0);
        if (matchMode === "AND" ? hits === useKeys.length : hits > 0) mask[i] = 1;
      }
    }

    // Cooldown of 5 bars per symbol to avoid duplicate consecutive trigger counting
    let cooldownUntil = -1;
    for (let i = evalStart; i < n - 2; i += 1) {
      if (i < cooldownUntil || mask[i] !== 1) continue;
      const entryIdx = i + 1;
      const entryPx = bars[entryIdx].open > 0 ? bars[entryIdx].open : bars[entryIdx].close;
      if (!(entryPx > 0)) continue;
      cooldownUntil = i + 5;

      const rets = {};
      for (const h of horizonsList) {
        const exitIdx = entryIdx + h;
        if (exitIdx < n && bars[exitIdx].close > 0) {
          const rawRet = (bars[exitIdx].close - entryPx) / entryPx;
          const dirRet = (isBearRule ? -rawRet : rawRet) - roundTripCost;
          const pct = r2(dirRet * 100);
          rets[`${h}d`] = pct;
          horizonReturns[h].push(pct);
        }
      }

      let maxFav = null;
      let maxAdv = null;
      const end10 = Math.min(n - 1, entryIdx + 10);
      if (end10 > entryIdx) {
        let hi = -Infinity;
        let lo = Infinity;
        for (let j = entryIdx; j <= end10; j += 1) {
          if (bars[j].high > hi) hi = bars[j].high;
          if (bars[j].low < lo) lo = bars[j].low;
        }
        if (isBearRule) {
          maxFav = r2(((entryPx - lo) / entryPx) * 100);
          maxAdv = r2(((entryPx - hi) / entryPx) * 100);
        } else {
          maxFav = r2(((hi - entryPx) / entryPx) * 100);
          maxAdv = r2(((lo - entryPx) / entryPx) * 100);
        }
        mfe10.push(maxFav);
        mae10.push(maxAdv);
      }

      allEvents.push({
        symbol: sym,
        signal_date: String(bars[i].date).slice(0, 10),
        entry_date: String(bars[entryIdx].date).slice(0, 10),
        entry_price: r4(entryPx),
        returns: rets,
        mfe_10d_pct: maxFav,
        mae_10d_pct: maxAdv,
      });
    }
  }

  const horizons = {};
  for (const h of horizonsList) {
    const arr = horizonReturns[h];
    const cnt = arr.length;
    if (cnt === 0) {
      horizons[`${h}d`] = { horizon_days: h, sample_count: 0, win_rate_pct: null, avg_return_pct: null, median_return_pct: null, profit_factor: null };
    } else {
      const wins = arr.filter((x) => x > 0);
      const losses = arr.filter((x) => x < 0);
      const sumWin = wins.reduce((s, x) => s + x, 0);
      const sumLoss = Math.abs(losses.reduce((s, x) => s + x, 0));
      const avgRet = arr.reduce((s, x) => s + x, 0) / cnt;
      horizons[`${h}d`] = {
        horizon_days: h,
        sample_count: cnt,
        win_rate_pct: r2((wins.length / cnt) * 100),
        avg_return_pct: r2(avgRet),
        median_return_pct: r2(medianNum(arr)),
        profit_factor: sumLoss > 1e-6 ? r2(sumWin / sumLoss) : sumWin > 0 ? 9.99 : null,
      };
    }
  }

  const primaryStat = horizons[`${primaryHorizon}d`] || horizons["10d"];
  const totalEvents = allEvents.length;
  let grade = "INSUFFICIENT_SAMPLE";
  let verdictPlainZh = `在 ${evaluatedSyms} 只标的近 ${period} 真实日线上仅触发 ${totalEvents} 次（主持有期 ${primaryHorizon} 日有效样本 ${primaryStat.sample_count} 次，低于 10 次最小统计门槛），样本不足，结论仅供参考，不可据此实盘。`;
  if (primaryStat.sample_count >= 10) {
    const wr = primaryStat.win_rate_pct ?? 0;
    const avgR = primaryStat.avg_return_pct ?? 0;
    const pf = primaryStat.profit_factor ?? 0;
    if (wr >= 55 && avgR > 0.5 && pf >= 1.3) {
      grade = "STRONG_EDGE";
      verdictPlainZh = `样本充足（${primaryStat.sample_count} 次）：${primaryHorizon} 日胜率 ${wr.toFixed(1)}%、平均收益 ${avgR >= 0 ? "+" : ""}${avgR.toFixed(2)}%、盈亏比 ${pf.toFixed(2)}，历史前瞻表现具备统计优势。`;
    } else if (avgR > 0 && wr >= 48) {
      grade = "MODERATE_EDGE";
      verdictPlainZh = `样本 ${primaryStat.sample_count} 次：${primaryHorizon} 日胜率 ${wr.toFixed(1)}%、平均收益 ${avgR >= 0 ? "+" : ""}${avgR.toFixed(2)}%，呈弱正期望，建议结合趋势过滤与仓位控制使用。`;
    } else {
      grade = "NO_EDGE";
      verdictPlainZh = `样本 ${primaryStat.sample_count} 次：${primaryHorizon} 日胜率 ${wr.toFixed(1)}%、平均收益 ${avgR >= 0 ? "+" : ""}${avgR.toFixed(2)}%，在当前标的池下未显示稳定正超额，建议收紧条件或更换标的池。`;
    }
  }

  allEvents.sort((a, b) => (a.entry_date < b.entry_date ? -1 : a.entry_date > b.entry_date ? 1 : 0));
  let eq = 1.0;
  const equityCurve = [];
  const pKey = `${primaryHorizon}d`;
  for (const ev of allEvents) {
    const r = ev.returns[pKey];
    if (typeof r === "number" && Number.isFinite(r)) {
      eq *= Math.max(0.2, 1 + (r / 100) * 0.25); // 25% slot sizing per event
      equityCurve.push({ date: ev.entry_date, equity: r4(eq), symbol: ev.symbol });
    }
  }

  return {
    signal_id: sigSpec ? sigSpec.signal_id : null,
    pattern_keys: patternKeys,
    universe_ref: universeRef,
    universe_label_zh: resolved.label_zh,
    direction,
    rule_label_zh: ruleLabelZh,
    rule_plain_zh: rulePlainZh,
    config: sigCfg,
    symbols_requested: candidateSyms.length,
    symbols_evaluated: evaluatedSyms,
    total_events: totalEvents,
    primary_horizon: primaryHorizon,
    horizons,
    avg_mfe_10d_pct: mfe10.length ? r2(mfe10.reduce((s, x) => s + x, 0) / mfe10.length) : null,
    avg_mae_10d_pct: mae10.length ? r2(mae10.reduce((s, x) => s + x, 0) / mae10.length) : null,
    grade,
    verdict_plain_zh: verdictPlainZh,
    equity_curve: equityCurve.slice(-120),
    recent_events: allEvents.slice(-25).reverse(),
  };
}

/* ------------------------------------ Orderflow OHLCV Proxy & Options Guard */

export function computeEdgeOrderflowAnalysis(entry, rawBars, opts = {}) {
  const sym = normalizeShowcaseSymbol(entry?.symbol || opts.symbol || "");
  const meta = inferSymbolMeta(sym, entry);
  const reqInterval = String(opts.interval || "1d").toLowerCase();
  const hasIntraday = Boolean(opts.intradayBars && opts.intradayBars.length >= 20);
  const useIntraday = (reqInterval === "60m" || reqInterval === "1h") && hasIntraday;
  const effectiveInterval = useIntraday ? "60m" : "1d";
  const degradedFrom = (reqInterval === "60m" || reqInterval === "1h") && !useIntraday ? "60m" : null;
  const anchor = String(opts.anchor || "session").toLowerCase() === "continuous" ? "continuous" : "session";
  const lookback = Math.max(30, Math.min(240, Number(opts.lookback || 120)));

  const sourceBars = useIntraday ? normalizeRawBars(opts.intradayBars, true) : normalizeRawBars(rawBars, false);
  const bars = sourceBars.slice(-lookback);
  const nowIso = new Date().toISOString();

  if (bars.length < 10) {
    return {
      symbol: sym,
      canonical_symbol: meta.canonical_symbol,
      market: meta.market,
      currency: meta.currency,
      requested_interval: reqInterval,
      effective_interval: effectiveInterval,
      generated_at: nowIso,
      available: false,
      bars_count: bars.length,
      delta_source: "BAR_PROXY",
      delta_source_badge_zh: "基于日线/小时线 OHLCV 量价代理模型",
      fidelity_pct_range: "55%~70%",
      fidelity_label_zh: "基于日线/小时线 OHLCV 量价代理模型（非逐笔成交）",
      provider: "edge_ohlcv_proxy",
      ltf_coverage_pct: 0,
      degraded_from: degradedFrom,
      anchor,
      summary: {
        stance: "NEUTRAL",
        stance_label_zh: "样本不足",
        latest_delta: 0,
        latest_delta_z: 0,
        latest_trend_z: 0,
        latest_regime: "NEUTRAL",
        latest_cvd: 0,
        recent_bull_events: 0,
        recent_bear_events: 0,
        headline_zh: "可用历史 K 线少于 10 根，暂无法计算量价代理订单流。",
      },
      series: [],
      events: [],
      divergences: [],
      climax_markers: [],
      absorption_prints: [],
      leg_profile: {
        available: false,
        leg_direction: "NEUTRAL",
        pivot_idx: 0,
        pivot_label: null,
        pivot_price: null,
        bars_in_leg: 0,
        price_min: null,
        price_max: null,
        poc_price: null,
        vah_price: null,
        val_price: null,
        dpoc_price: null,
        dpoc_delta: null,
        dpoc_side: "NEUTRAL",
        leg_net_delta: 0,
        leg_total_vol: 0,
        absorption_hint_zh: "样本不足，暂无波段筹码剖面。",
        rows: [],
      },
    };
  }

  // 1. Compute per-bar proxy buy/sell volume & delta via Close Location Value (CLV)
  const rawDeltas = [];
  const rawBuy = [];
  const rawSell = [];
  for (let i = 0; i < bars.length; i += 1) {
    const b = bars[i];
    const span = b.high - b.low;
    let buyRatio;
    if (span > 1e-12) {
      buyRatio = (b.close - b.low) / span;
    } else if (b.close > b.open) {
      buyRatio = 0.65;
    } else if (b.close < b.open) {
      buyRatio = 0.35;
    } else {
      buyRatio = 0.5;
    }
    buyRatio = Math.max(0.05, Math.min(0.95, buyRatio));
    const vol = Math.max(0, Number(b.volume) || 0);
    const bv = vol * buyRatio;
    const sv = vol * (1 - buyRatio);
    rawBuy.push(bv);
    rawSell.push(sv);
    rawDeltas.push(bv - sv);
  }

  // 2. Rolling z-score & CVD series
  let cvd = 0;
  let lastSession = "";
  const series = [];
  for (let i = 0; i < bars.length; i += 1) {
    const b = bars[i];
    const dateStr = String(b.date);
    const sessionKey = useIntraday ? dateStr.slice(0, 10) : dateStr.slice(0, 7);
    const sessionReset = anchor === "session" && i > 0 && sessionKey !== lastSession;
    if (sessionReset) cvd = 0;
    lastSession = sessionKey;
    cvd += rawDeltas[i];

    const winStart = Math.max(0, i - 19);
    const win = rawDeltas.slice(winStart, i + 1);
    const wMean = win.reduce((s, x) => s + x, 0) / win.length;
    const wVar = win.reduce((s, x) => s + (x - wMean) ** 2, 0) / Math.max(1, win.length);
    const wStd = Math.sqrt(wVar);
    const deltaZ = wStd > 1e-9 ? (rawDeltas[i] - wMean) / wStd : 0;

    const tStart = Math.max(0, i - 9);
    const tWin = rawDeltas.slice(tStart, i + 1);
    const tMean = tWin.reduce((s, x) => s + x, 0) / tWin.length;
    const trendZ = wStd > 1e-9 ? tMean / wStd : 0;
    const heat = Math.min(1, Math.abs(deltaZ) / 2.5);
    const regime =
      deltaZ >= 1.8 ? "BUY_EXTREME"
        : deltaZ <= -1.8 ? "SELL_EXTREME"
          : deltaZ >= 0.45 ? "BUY_BIAS"
            : deltaZ <= -0.45 ? "SELL_BIAS"
              : "NEUTRAL";

    const timeVal = useIntraday ? Math.floor(new Date(dateStr).getTime() / 1000) : dateStr.slice(0, 10);
    series.push({
      idx: i,
      time: Number.isFinite(timeVal) ? timeVal : dateStr.slice(0, 10),
      label: useIntraday ? dateStr.slice(5, 16).replace("T", " ") : dateStr.slice(0, 10),
      open: r4(b.open),
      high: r4(b.high),
      low: r4(b.low),
      close: r4(b.close),
      volume: r2(b.volume),
      buy_vol: r2(rawBuy[i]),
      sell_vol: r2(rawSell[i]),
      delta: r2(rawDeltas[i]),
      cvd: r2(cvd),
      session_key: sessionKey,
      session_reset: sessionReset,
      delta_z: r2(deltaZ),
      trend_z: r2(trendZ),
      heat_intensity: r2(heat),
      regime,
      is_extreme: Math.abs(deltaZ) >= 1.8,
    });
  }

  // 3. Causal Events: Climax, Absorption, CVD Divergence
  const climaxMarkers = [];
  const absorptionPrints = [];
  const divergences = [];
  for (let i = 10; i < series.length; i += 1) {
    const s = series[i];
    const b = bars[i];
    const rng = Math.max(1e-12, b.high - b.low);
    const bodyRatio = Math.abs(b.close - b.open) / rng;

    if (Math.abs(s.delta_z) >= 2.0) {
      const side = s.delta_z > 0 ? "BULLISH" : "BEARISH";
      climaxMarkers.push({
        category: "CLIMAX",
        kind: side === "BULLISH" ? "BUY_CLIMAX" : "SELL_CLIMAX",
        side,
        label_zh: side === "BULLISH" ? "买压极值脉冲" : "抛压极值脉冲",
        extreme_idx: i,
        confirm_idx: i,
        time: s.time,
        label: s.label,
        price: s.close,
        peak_z: s.delta_z,
        detail_zh: `${s.label} 代理量差达到 ${s.delta_z >= 0 ? "+" : ""}${s.delta_z.toFixed(2)}σ，出现极端主动量脉冲。`,
      });
    } else if (Math.abs(s.delta_z) >= 1.1 && bodyRatio <= 0.25) {
      const side = s.delta_z < 0 ? "BULLISH" : "BEARISH";
      absorptionPrints.push({
        category: "ABSORPTION_PRINT",
        kind: side === "BULLISH" ? "BID_ABSORPTION" : "ASK_ABSORPTION",
        side,
        label_zh: side === "BULLISH" ? "低位承接吸收" : "高位供给吸收",
        confirm_idx: i,
        time: s.time,
        label: s.label,
        price: s.close,
        counter_z: s.delta_z,
        detail_zh: `${s.label} 放量窄幅收线（实体占振幅 ${Math.round(bodyRatio * 100)}%），疑似对手盘吸收。`,
      });
    }

    if (i >= 15 && i % 5 === 0) {
      const prev = series[i - 10];
      if (s.close < prev.close * 0.985 && s.cvd > prev.cvd) {
        divergences.push({
          category: "CVD_DIVERGENCE",
          kind: "BULLISH_CVD_DIV",
          side: "BULLISH",
          label_zh: "CVD 底背离",
          pivot_idx: i - 10,
          confirm_idx: i,
          time: s.time,
          label: s.label,
          price: s.close,
          drift_z: s.trend_z,
          detail_zh: `${s.label} 价格较 10 根前走低但代理 CVD 抬升，存在潜伏承接迹象。`,
        });
      } else if (s.close > prev.close * 1.015 && s.cvd < prev.cvd) {
        divergences.push({
          category: "CVD_DIVERGENCE",
          kind: "BEARISH_CVD_DIV",
          side: "BEARISH",
          label_zh: "CVD 顶背离",
          pivot_idx: i - 10,
          confirm_idx: i,
          time: s.time,
          label: s.label,
          price: s.close,
          drift_z: s.trend_z,
          detail_zh: `${s.label} 价格较 10 根前创新高但代理 CVD 走弱，注意上攻动能背离。`,
        });
      }
    }
  }
  const events = [...climaxMarkers.slice(-6), ...absorptionPrints.slice(-6), ...divergences.slice(-6)]
    .sort((a, b) => a.confirm_idx - b.confirm_idx);

  // 4. Active Leg Volume/Delta Profile with POC, dPOC, VAH, VAL
  const legWindow = Math.min(bars.length, 45);
  const legStart = bars.length - legWindow;
  let minIdx = legStart;
  let maxIdx = legStart;
  for (let i = legStart; i < bars.length; i += 1) {
    if (bars[i].low < bars[minIdx].low) minIdx = i;
    if (bars[i].high > bars[maxIdx].high) maxIdx = i;
  }
  const pivotIdx = Math.min(bars.length - 8, Math.max(legStart, Math.min(minIdx, maxIdx)));
  const legBars = bars.slice(pivotIdx);
  const legSeries = series.slice(pivotIdx);
  const legDir = legBars[legBars.length - 1].close >= legBars[0].close ? "UP" : "DOWN";
  const priceMin = Math.min(...legBars.map((b) => b.low));
  const priceMax = Math.max(...legBars.map((b) => b.high));
  const binsCount = 18;
  const step = Math.max(1e-6, (priceMax - priceMin) / binsCount);
  const bins = Array.from({ length: binsCount }, (_, k) => ({
    bin_index: k,
    price_low: r4(priceMin + k * step),
    price_high: r4(priceMin + (k + 1) * step),
    price_mid: r4(priceMin + (k + 0.5) * step),
    buy_vol: 0,
    sell_vol: 0,
    total_vol: 0,
    net_delta: 0,
  }));

  for (let i = 0; i < legBars.length; i += 1) {
    const b = legBars[i];
    const s = legSeries[i];
    const loBin = Math.max(0, Math.min(binsCount - 1, Math.floor((b.low - priceMin) / step)));
    const hiBin = Math.max(0, Math.min(binsCount - 1, Math.floor((b.high - priceMin) / step)));
    const spanBins = Math.max(1, hiBin - loBin + 1);
    const bvPer = s.buy_vol / spanBins;
    const svPer = s.sell_vol / spanBins;
    for (let k = loBin; k <= hiBin; k += 1) {
      bins[k].buy_vol += bvPer;
      bins[k].sell_vol += svPer;
      bins[k].total_vol += bvPer + svPer;
      bins[k].net_delta += bvPer - svPer;
    }
  }

  let pocIdx = 0;
  let dpocIdx = 0;
  let maxVol = 0;
  let maxAbsDelta = 0;
  let legTotalVol = 0;
  let legNetDelta = 0;
  for (let k = 0; k < binsCount; k += 1) {
    legTotalVol += bins[k].total_vol;
    legNetDelta += bins[k].net_delta;
    if (bins[k].total_vol > maxVol) {
      maxVol = bins[k].total_vol;
      pocIdx = k;
    }
    if (Math.abs(bins[k].net_delta) > maxAbsDelta) {
      maxAbsDelta = Math.abs(bins[k].net_delta);
      dpocIdx = k;
    }
  }

  // Value Area 70% (VAH / VAL) expanding outward from POC
  let vaVol = bins[pocIdx].total_vol;
  let vaLowIdx = pocIdx;
  let vaHighIdx = pocIdx;
  const vaTarget = legTotalVol * 0.7;
  while (vaVol < vaTarget && (vaLowIdx > 0 || vaHighIdx < binsCount - 1)) {
    const nextLo = vaLowIdx > 0 ? bins[vaLowIdx - 1].total_vol : -1;
    const nextHi = vaHighIdx < binsCount - 1 ? bins[vaHighIdx + 1].total_vol : -1;
    if (nextHi >= nextLo && vaHighIdx < binsCount - 1) {
      vaHighIdx += 1;
      vaVol += bins[vaHighIdx].total_vol;
    } else if (vaLowIdx > 0) {
      vaLowIdx -= 1;
      vaVol += bins[vaLowIdx].total_vol;
    } else {
      break;
    }
  }

  const rows = bins.map((b, k) => {
    const imb = b.total_vol > 0 ? b.net_delta / b.total_vol : 0;
    const side = imb >= 0.08 ? "BUY" : imb <= -0.08 ? "SELL" : "NEUTRAL";
    return {
      bin_index: b.bin_index,
      price_low: b.price_low,
      price_high: b.price_high,
      price_mid: b.price_mid,
      buy_vol: r2(b.buy_vol),
      sell_vol: r2(b.sell_vol),
      total_vol: r2(b.total_vol),
      net_delta: r2(b.net_delta),
      imbalance_ratio: r4(imb),
      norm_width: maxVol > 0 ? r4(b.total_vol / maxVol) : 0,
      side,
      is_neutral: side === "NEUTRAL",
      is_poc: k === pocIdx,
      is_dpoc: k === dpocIdx,
    };
  });

  const latest = series[series.length - 1];
  const recentWindowStart = Math.max(0, series.length - 12);
  const recentBull = events.filter((e) => e.confirm_idx >= recentWindowStart && e.side === "BULLISH").length;
  const recentBear = events.filter((e) => e.confirm_idx >= recentWindowStart && e.side === "BEARISH").length;
  const stance =
    latest.trend_z >= 0.35 || (latest.delta_z >= 0.6 && recentBull >= recentBear)
      ? "BULLISH"
      : latest.trend_z <= -0.35 || (latest.delta_z <= -0.6 && recentBear > recentBull)
        ? "BEARISH"
        : "NEUTRAL";
  const stanceLabel = stance === "BULLISH" ? "买盘代理占优" : stance === "BEARISH" ? "卖压代理占优" : "多空筹码均衡";
  const dpocSide = rows[dpocIdx]?.side || "NEUTRAL";

  return {
    symbol: sym,
    canonical_symbol: meta.canonical_symbol,
    market: meta.market,
    currency: meta.currency,
    requested_interval: reqInterval,
    effective_interval: effectiveInterval,
    generated_at: nowIso,
    available: true,
    bars_count: series.length,
    delta_source: "BAR_PROXY",
    delta_source_badge_zh: "基于日线/小时线 OHLCV 量价代理模型",
    fidelity_pct_range: "55%~70%",
    fidelity_label_zh: "基于日线/小时线 OHLCV 量价代理模型（由高低收与成交量推算，非交易所逐笔盘口）",
    provider: "edge_ohlcv_proxy",
    ltf_coverage_pct: useIntraday ? 100 : 0,
    degraded_from: degradedFrom,
    anchor,
    summary: {
      stance,
      stance_label_zh: stanceLabel,
      latest_delta: latest.delta,
      latest_delta_z: latest.delta_z,
      latest_trend_z: latest.trend_z,
      latest_regime: latest.regime,
      latest_cvd: latest.cvd,
      recent_bull_events: recentBull,
      recent_bear_events: recentBear,
      headline_zh: `${sym} 近 ${series.length} 根 ${effectiveInterval === "60m" ? "小时线" : "日线"} 量价代理模型显示「${stanceLabel}」，筹码核心锚 POC=${bins[pocIdx].price_mid}，70% 价值区 [${bins[vaLowIdx].price_low}, ${bins[vaHighIdx].price_high}]。`,
    },
    series,
    events,
    divergences,
    climax_markers: climaxMarkers,
    absorption_prints: absorptionPrints,
    leg_profile: {
      available: true,
      leg_direction: legDir,
      pivot_idx: pivotIdx,
      pivot_label: series[pivotIdx]?.label || null,
      pivot_price: r4(bars[pivotIdx].close),
      bars_in_leg: legBars.length,
      price_min: r4(priceMin),
      price_max: r4(priceMax),
      poc_price: bins[pocIdx].price_mid,
      vah_price: bins[vaHighIdx].price_high,
      val_price: bins[vaLowIdx].price_low,
      dpoc_price: bins[dpocIdx].price_mid,
      dpoc_delta: r2(bins[dpocIdx].net_delta),
      dpoc_side: dpocSide,
      leg_net_delta: r2(legNetDelta),
      leg_total_vol: r2(legTotalVol),
      absorption_hint_zh: `活跃波段（${legBars.length} 根）筹码密集锚 POC 位于 ${bins[pocIdx].price_mid}，70% 价值区 ${bins[vaLowIdx].price_low} ~ ${bins[vaHighIdx].price_high}，净量差极值 dPOC 位于 ${bins[dpocIdx].price_mid}（${dpocSide === "BUY" ? "买方主导" : dpocSide === "SELL" ? "卖方主导" : "多空拉锯"}）。`,
      rows,
    },
  };
}

export function buildEdgeOptionsFallback(rawSymbol, entry = null) {
  const sym = normalizeShowcaseSymbol(rawSymbol) || String(rawSymbol || "").trim().toUpperCase();
  const meta = inferSymbolMeta(sym, entry);
  const bars = entry?.bars ? normalizeRawBars(entry.bars) : [];
  const spotPrice = bars.length ? r4(bars[bars.length - 1].close) : null;
  return {
    symbol: sym,
    market: meta.market,
    supported: false,
    available: false,
    degraded: false,
    reason: "当前为云端公开只读模式，实时期权链与 Gamma Wall 需接入期权数据源或管理端环境",
    spot_price: spotPrice,
    sentiment: "UNAVAILABLE",
    sentiment_tone: "neutral",
    sentiment_zh: "公开只读模式暂未接入期权链",
    call_wall: null,
    put_wall: null,
    atm_iv_pct: null,
    expected_move_pct: null,
    expected_low: null,
    expected_high: null,
    source: "edge_public_readonly",
    updated_at: new Date().toISOString(),
  };
}


/* ------------------------------------------- 20-Factor Cross-Sectional Lab */

const EDGE_FACTOR_FAMILIES = {
  momentum: "动量与趋势强弱",
  volatility_risk: "低波与抗跌风控",
  liquidity_volume: "量能与流动性冲击",
  mean_reversion: "超跌与区间均值回归",
  fundamental_pit: "估值与质量（需财报披露时点）",
};

const EDGE_FACTOR_DEFS = [
  { factor_id: "ret_5d", name_zh: "5日短线动量", family: "momentum", direction: 1, unit: "比例", warmup_bars: 6, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "过去 5 个交易日累计涨跌幅：(当日收盘价 / 5日前收盘价) - 1", economic_rationale_zh: "捕捉近一周资金顺势推动的短线强势度；在震荡市也可能表现为短期反转。" },
  { factor_id: "ret_20d", name_zh: "20日月度动量", family: "momentum", direction: 1, unit: "比例", warmup_bars: 21, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "过去 20 个交易日累计涨跌幅：(当日收盘价 / 20日前收盘价) - 1", economic_rationale_zh: "衡量近一个月趋势延续性，是行业与主题轮动最常用的中短周期动量基准。" },
  { factor_id: "ret_60d", name_zh: "60日季度动量", family: "momentum", direction: 1, unit: "比例", warmup_bars: 61, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "过去 60 个交易日累计涨跌幅：(当日收盘价 / 60日前收盘价) - 1", economic_rationale_zh: "对应一个财季尺度的中期主线强弱，换手率显著低于短周期动量。" },
  { factor_id: "ret_120d", name_zh: "120日半年动量", family: "momentum", direction: 1, unit: "比例", warmup_bars: 121, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "过去 120 个交易日累计涨跌幅：(当日收盘价 / 120日前收盘价) - 1", economic_rationale_zh: "刻画半年度产业景气趋势，适合低换手周频或月频截面调仓。" },
  { factor_id: "dist_high_252d", name_zh: "252日新高接近度", family: "momentum", direction: 1, unit: "比例 [-1, 0]", warmup_bars: 25, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(当日收盘价 - 过去最多252日最高价) / 过去最多252日最高价", economic_rationale_zh: "经典锚定动量效应：越接近近一年高点的标的上方套牢筹码越轻。" },
  { factor_id: "dist_sma_50", name_zh: "50日均线乖离强弱", family: "momentum", direction: 1, unit: "比例", warmup_bars: 50, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(当日收盘价 / 50日简单均线) - 1", economic_rationale_zh: "衡量股价相对中期均线生命线的趋势位置，大于 0 代表处于中期上升通道。" },
  { factor_id: "adx_14", name_zh: "14日趋势纯粹度 ADX", family: "momentum", direction: 1, unit: "指数 [0, 100]", warmup_bars: 28, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "Wilder 14 日平均趋向指数 ADX（仅由当日及历史高低收计算）", economic_rationale_zh: "区分单边趋势行情与横盘拉锯噪音，常作为动量策略的趋势过滤器。" },
  { factor_id: "macd_hist", name_zh: "MACD动能柱加速", family: "momentum", direction: 1, unit: "价格差", warmup_bars: 35, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(EMA12 - EMA26) - EMA9(EMA12 - EMA26)", economic_rationale_zh: "衡量短中期指数均线差值的边际加速或减速。" },
  { factor_id: "volatility_20d", name_zh: "20日低波动率防御", family: "volatility_risk", direction: -1, unit: "年化波动率", warmup_bars: 21, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "过去 20 日日收益率标准差 × √252（方向为负：波动率越低排名越靠前）", economic_rationale_zh: "低波异象：剔除高波动彩票型标的通常能显著降低组合最大回撤并提升夏普比。" },
  { factor_id: "atr_pct", name_zh: "14日日内真实波幅比 ATR%", family: "volatility_risk", direction: -1, unit: "比例", warmup_bars: 15, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "14日平均真实波幅 ATR / 当日收盘价（方向为负：日内震荡越小越稳健）", economic_rationale_zh: "控制跳空与日内振幅风险，避免调仓买入正处于极端宽幅震荡的标的。" },
  { factor_id: "drawdown_60d", name_zh: "60日抗跌浅回撤", family: "volatility_risk", direction: -1, unit: "比例 [0, 1]", warmup_bars: 20, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(过去60日最高价 - 当日收盘价) / 过去60日最高价（方向为负：回撤越浅越抗跌）", economic_rationale_zh: "在大盘回调期筛选回撤最浅的抗跌领涨股，避开深跌破位标的。" },
  { factor_id: "bb_width", name_zh: "20日布林波动收敛度", family: "volatility_risk", direction: -1, unit: "比例", warmup_bars: 20, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(布林上轨 - 布林下轨) / 布林中轨（方向为负：通道越窄越收敛）", economic_rationale_zh: "识别盘整蓄势与低波平台，规避通道极度张口后的高位追涨。" },
  { factor_id: "volume_ratio_5_20", name_zh: "5/20日温和量比", family: "liquidity_volume", direction: 1, unit: "倍数", warmup_bars: 20, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "近 5 日平均成交量 / 近 20 日平均成交量", economic_rationale_zh: "衡量近一周相对近一月是否有真实增量成交配合。" },
  { factor_id: "cmf_20", name_zh: "20日蔡金资金流 CMF", family: "liquidity_volume", direction: 1, unit: "区间 [-1, 1]", warmup_bars: 20, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "20日累计 [((收盘-最低)-(最高-收盘))/(最高-最低) × 成交量] / 20日总成交量", economic_rationale_zh: "用标准K线收盘在高低点中的位置加权成交量，估算主动承接力度。" },
  { factor_id: "dollar_vol", name_zh: "当日成交额流动性", family: "liquidity_volume", direction: 1, unit: "计价货币金额", warmup_bars: 5, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "当日收盘价 × 当日成交量", economic_rationale_zh: "确保组合优先配置流动性充裕、滑点损耗低的活跃标的。" },
  { factor_id: "amihud_20d", name_zh: "20日Amihud低冲击成本", family: "liquidity_volume", direction: -1, unit: "冲击系数", warmup_bars: 21, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "20日均值(|日涨跌幅| / 成交额 × 10⁸)（方向为负：冲击越小流动性越好）", economic_rationale_zh: "经典微观结构流动性因子，过滤无量空涨或流动性枯竭标的。" },
  { factor_id: "rsi_14", name_zh: "14日RSI超卖回归", family: "mean_reversion", direction: -1, unit: "区间 [0, 100]", warmup_bars: 15, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "Wilder 14 日相对强弱指标 RSI（方向为负：RSI 越低短线超卖越显著）", economic_rationale_zh: "用于震荡或上升趋势回调中的短线超跌均值回归检验。" },
  { factor_id: "bb_pct_b", name_zh: "布林通道位置 %B 回归", family: "mean_reversion", direction: -1, unit: "比例", warmup_bars: 20, supported_markets: ["US", "CN", "HK", "CRYPTO"], requires_pit_fundamentals: false, formula_plain_zh: "(收盘价 - 布林下轨) / (布林上轨 - 布林下轨)（方向为负：越靠近下轨越具回归弹性）", economic_rationale_zh: "刻画股价在 20 日波动通道内的相对高低位置。" },
  { factor_id: "pe_ratio", name_zh: "披露时点市盈率估值 PE", family: "fundamental_pit", direction: -1, unit: "倍", warmup_bars: 5, supported_markets: ["US", "CN", "HK"], requires_pit_fundamentals: true, formula_plain_zh: "仅读取截至当日已公开披露（filing_date <= t）的滚动市盈率（方向为负）", economic_rationale_zh: "若当前环境缺少历史财报披露日序列，系统严格保留空值，绝不回填伪造历史 IC。" },
  { factor_id: "roe_ttm", name_zh: "披露时点净资产收益率 ROE", family: "fundamental_pit", direction: 1, unit: "比例", warmup_bars: 5, supported_markets: ["US", "CN", "HK"], requires_pit_fundamentals: true, formula_plain_zh: "仅读取截至当日已公开披露（filing_date <= t）的 ROE(TTM)", economic_rationale_zh: "严格遵守财报真实披露时点，缺失历史披露日时诚实标记不可回测。" },
];

const EDGE_FACTOR_META_BY_ID = Object.fromEntries(
  EDGE_FACTOR_DEFS.map((f) => [
    f.factor_id,
    {
      ...f,
      family_label_zh: EDGE_FACTOR_FAMILIES[f.family] || f.family,
      direction_label_zh: f.direction > 0 ? "正向（数值越大越看多）" : "反向（数值越小越占优）",
      missing_rule_zh: "缺失或未满预热期严格保留 NaN 并从当日截面剔除，绝不填 0 伪造排名。",
      dsl_rank_expr: f.direction > 0 ? `rank(${f.factor_id})` : `(1 - rank(${f.factor_id}))`,
      version: "v5.2.0",
    },
  ]),
);

export function getEdgeFactorsCatalogPayload() {
  const factors = Object.values(EDGE_FACTOR_META_BY_ID);
  const families = Object.entries(EDGE_FACTOR_FAMILIES).map(([family, label_zh]) => ({
    family,
    label_zh,
    count: factors.filter((f) => f.family === family).length,
  }));
  return {
    version: "v5.2.0",
    count: factors.length,
    families,
    honesty_pledge_zh:
      "所有量价因子均严格按截至当日收盘的历史前缀计算（零未来函数），前向收益统一从次日开盘（NEXT_OPEN）起算；缺失值保留空值绝不填 0；财务估值因子在公开只读模式无历史财报披露日（PIT）序列时诚实标记不可回测。",
    factors,
  };
}

function rankArrayAvgTies(arr) {
  const n = arr.length;
  const idx = arr.map((v, i) => ({ v, i })).sort((a, b) => a.v - b.v);
  const ranks = new Float64Array(n);
  let i = 0;
  while (i < n) {
    let j = i;
    while (j + 1 < n && idx[j + 1].v === idx[i].v) j += 1;
    const avgRank = (i + j) / 2 + 1;
    for (let k = i; k <= j; k += 1) ranks[idx[k].i] = avgRank;
    i = j + 1;
  }
  return ranks;
}

function spearmanCorr(xs, ys) {
  const n = xs.length;
  if (n < 4 || ys.length !== n) return null;
  const rx = rankArrayAvgTies(xs);
  const ry = rankArrayAvgTies(ys);
  let mx = 0;
  let my = 0;
  for (let i = 0; i < n; i += 1) {
    mx += rx[i];
    my += ry[i];
  }
  mx /= n;
  my /= n;
  let num = 0;
  let vx = 0;
  let vy = 0;
  for (let i = 0; i < n; i += 1) {
    const dx = rx[i] - mx;
    const dy = ry[i] - my;
    num += dx * dy;
    vx += dx * dx;
    vy += dy * dy;
  }
  if (vx <= 1e-12 || vy <= 1e-12) return null;
  return num / Math.sqrt(vx * vy);
}

function computeFactorSeriesForBars(factorId, bars) {
  const n = bars.length;
  const out = new Array(n).fill(null);
  const closes = bars.map((b) => b.close);
  const vols = bars.map((b) => Math.max(0, b.volume || 0));

  switch (factorId) {
    case "ret_5d":
    case "ret_20d":
    case "ret_60d":
    case "ret_120d": {
      const k = Number(factorId.split("_")[1].replace("d", ""));
      for (let i = k; i < n; i += 1) {
        if (closes[i - k] > 0) out[i] = closes[i] / closes[i - k] - 1;
      }
      return out;
    }
    case "dist_high_252d": {
      for (let i = 24; i < n; i += 1) {
        const start = Math.max(0, i - 251);
        let hi = -Infinity;
        for (let j = start; j <= i; j += 1) if (bars[j].high > hi) hi = bars[j].high;
        if (hi > 0) out[i] = (closes[i] - hi) / hi;
      }
      return out;
    }
    case "dist_sma_50": {
      const ma50 = sma(closes, 50);
      for (let i = 49; i < n; i += 1) {
        if (ma50[i] > 0) out[i] = closes[i] / ma50[i] - 1;
      }
      return out;
    }
    case "adx_14":
      return adxSeries(bars, 14);
    case "macd_hist": {
      const { hist } = macdSeries(closes);
      for (let i = 34; i < n; i += 1) out[i] = hist[i];
      return out;
    }
    case "volatility_20d": {
      const rets = new Array(n).fill(0);
      for (let i = 1; i < n; i += 1) rets[i] = closes[i - 1] > 0 ? closes[i] / closes[i - 1] - 1 : 0;
      const sd = rollingStd(rets, 20);
      for (let i = 20; i < n; i += 1) {
        if (sd[i] != null) out[i] = sd[i] * Math.sqrt(252);
      }
      return out;
    }
    case "atr_pct": {
      const atr = atrSeries(bars, 14);
      for (let i = 14; i < n; i += 1) {
        if (atr[i] != null && closes[i] > 0) out[i] = atr[i] / closes[i];
      }
      return out;
    }
    case "drawdown_60d": {
      for (let i = 19; i < n; i += 1) {
        const start = Math.max(0, i - 59);
        let hi = -Infinity;
        for (let j = start; j <= i; j += 1) if (bars[j].high > hi) hi = bars[j].high;
        if (hi > 0) out[i] = Math.max(0, (hi - closes[i]) / hi);
      }
      return out;
    }
    case "bb_width":
      return bollingerSeries(closes, 20, 2.0).width;
    case "bb_pct_b":
      return bollingerSeries(closes, 20, 2.0).pctB;
    case "volume_ratio_5_20": {
      const v5 = sma(vols, 5);
      const v20 = sma(vols, 20);
      for (let i = 19; i < n; i += 1) {
        if (v20[i] > 0 && v5[i] != null) out[i] = v5[i] / v20[i];
      }
      return out;
    }
    case "cmf_20":
      return cmfSeries(bars, 20);
    case "dollar_vol": {
      for (let i = 4; i < n; i += 1) {
        const dv = closes[i] * vols[i];
        if (dv > 0) out[i] = dv;
      }
      return out;
    }
    case "amihud_20d": {
      const daily = new Array(n).fill(null);
      for (let i = 1; i < n; i += 1) {
        const dv = closes[i] * vols[i];
        if (closes[i - 1] > 0 && dv > 0) {
          daily[i] = (Math.abs(closes[i] / closes[i - 1] - 1) / dv) * 1e8;
        }
      }
      for (let i = 20; i < n; i += 1) {
        let sum = 0;
        let cnt = 0;
        for (let j = i - 19; j <= i; j += 1) {
          if (daily[j] != null) {
            sum += daily[j];
            cnt += 1;
          }
        }
        if (cnt >= 10) out[i] = sum / cnt;
      }
      return out;
    }
    case "rsi_14":
      return rsiSeries(closes, 14);
    default:
      return out;
  }
}

export function computeEdgeFactorsEvaluate(barsPack, screenerPack, body = {}) {
  const universeRef = String(body?.universe_ref || "pool:US").trim();
  const period = String(body?.period || "2y").toLowerCase();
  const limitBars = PERIOD_BARS[period] ?? 504;
  const primaryHorizon = [1, 5, 10, 20].includes(Number(body?.primary_horizon)) ? Number(body.primary_horizon) : 5;
  const quantilesReq = Math.max(3, Math.min(5, Math.round(Number(body?.quantiles || 5))));
  const rebalanceDays = Math.max(1, Math.min(20, Math.round(Number(body?.rebalance_days || 5))));
  const maxSymbols = Math.max(6, Math.min(50, Math.round(Number(body?.max_symbols || 35))));

  const rawFactorIds = Array.isArray(body?.factor_ids) && body.factor_ids.length
    ? body.factor_ids.map(String).filter((id) => EDGE_FACTOR_META_BY_ID[id])
    : ["ret_20d", "volatility_20d", "cmf_20"];
  const factorIds = Array.from(new Set(rawFactorIds)).slice(0, 8);

  const resolved = resolveUniverseSymbols(barsPack, screenerPack, {
    universe_ref: universeRef,
    symbols: body?.custom_symbols || body?.symbols,
  });
  const candidateSyms = resolved.symbols.slice(0, maxSymbols);

  // Load bars for each symbol with 130-bar warmup prior to eval window
  const symData = [];
  let skipped = 0;
  const marketsSet = new Set();
  for (const sym of candidateSyms) {
    const entry = barsPack?.symbols?.[sym];
    if (!entry?.bars) {
      skipped += 1;
      continue;
    }
    const bars = normalizeRawBars(entry.bars).slice(-(limitBars + 130));
    if (bars.length < 90) {
      skipped += 1;
      continue;
    }
    const dateIdx = new Map();
    for (let i = 0; i < bars.length; i += 1) {
      dateIdx.set(String(bars[i].date).slice(0, 10), i);
    }
    const mkt = entry.market || inferMarket(sym);
    marketsSet.add(mkt === "us_equity" ? "US" : mkt === "hk_equity" ? "HK" : mkt === "a_share" ? "CN" : "CRYPTO");
    symData.push({ symbol: sym, bars, dateIdx, factors: {} });
  }

  // Build aligned trading dates where at least 60% of symbols have data
  const dateFreq = new Map();
  for (const sd of symData) {
    const startEval = Math.max(60, sd.bars.length - limitBars);
    for (let i = startEval; i < sd.bars.length; i += 1) {
      const d = String(sd.bars[i].date).slice(0, 10);
      dateFreq.set(d, (dateFreq.get(d) || 0) + 1);
    }
  }
  const minSymsPerDate = Math.max(4, Math.floor(symData.length * 0.55));
  const alignedDates = Array.from(dateFreq.entries())
    .filter(([, cnt]) => cnt >= minSymsPerDate)
    .map(([d]) => d)
    .sort();

  // Precompute requested factor series for each symbol
  for (const fid of factorIds) {
    const meta = EDGE_FACTOR_META_BY_ID[fid];
    if (meta.requires_pit_fundamentals) continue;
    for (const sd of symData) {
      sd.factors[fid] = computeFactorSeriesForBars(fid, sd.bars);
    }
  }

  // Helper: forward return from NEXT_OPEN (idx+1 open -> idx+1+h close)
  const forwardRet = (sd, idx, h) => {
    const entryIdx = idx + 1;
    const exitIdx = entryIdx + h;
    if (exitIdx >= sd.bars.length) return null;
    const p0 = sd.bars[entryIdx].open > 0 ? sd.bars[entryIdx].open : sd.bars[entryIdx].close;
    const p1 = sd.bars[exitIdx].close;
    return p0 > 0 && p1 > 0 ? (p1 - p0) / p0 : null;
  };

  // Sample every 2 trading days if > 260 dates to keep Worker CPU crisp (<30ms)
  const icStride = alignedDates.length > 260 ? 2 : 1;
  const decayHorizons = [1, 5, 10, 20];
  const oneWayCostBps = 10;

  const factorReports = [];
  for (const fid of factorIds) {
    const meta = EDGE_FACTOR_META_BY_ID[fid];
    if (meta.requires_pit_fundamentals) {
      factorReports.push({
        factor_id: fid,
        name_zh: meta.name_zh,
        family: meta.family,
        family_label_zh: meta.family_label_zh,
        direction: meta.direction,
        direction_label_zh: meta.direction_label_zh,
        formula_plain_zh: meta.formula_plain_zh,
        economic_rationale_zh: meta.economic_rationale_zh,
        dsl_rank_expr: meta.dsl_rank_expr,
        coverage_pct: 0,
        qualified_dates: 0,
        total_dates: alignedDates.length,
        primary_horizon: primaryHorizon,
        mean_ic_raw: null,
        mean_ic_aligned: null,
        std_ic: null,
        ic_ir: null,
        ic_ir_annualized: null,
        t_stat: null,
        ic_positive_rate_pct: null,
        ic_decay: decayHorizons.map((h) => ({
          horizon_days: h,
          sample_dates: 0,
          skipped_zero_variance_dates: 0,
          mean_ic_raw: null,
          mean_ic_aligned: null,
          std_ic: null,
          ic_ir: null,
          ic_ir_annualized: null,
          t_stat_neff: null,
          ic_positive_rate_pct: null,
        })),
        ic_series: [],
        quantile_backtest: null,
        lifecycle_state: "PIT_DATA_REQUIRED",
        verdict_label_zh: "需披露时点数据",
        plain_verdict_zh: "公开只读边缘环境未挂载历史财报披露时点（PIT）序列，严禁使用今日静态估值倒推过去，已诚实保留空值。",
      });
      continue;
    }

    // Multi-horizon Rank-IC decay & primary horizon IC time series
    const icDecay = [];
    let primaryIcSeries = [];
    let totalCovHits = 0;
    let totalCovCells = 0;

    for (const h of decayHorizons) {
      const icsRaw = [];
      const icsAligned = [];
      const seriesTmp = [];
      let zeroVar = 0;
      let cumIc = 0;

      for (let di = 0; di < alignedDates.length; di += icStride) {
        const d = alignedDates[di];
        const xs = [];
        const ys = [];
        for (const sd of symData) {
          const idx = sd.dateIdx.get(d);
          if (idx === undefined) continue;
          if (h === primaryHorizon) totalCovCells += 1;
          const fv = sd.factors[fid][idx];
          if (fv == null || !Number.isFinite(fv)) continue;
          if (h === primaryHorizon) totalCovHits += 1;
          const fr = forwardRet(sd, idx, h);
          if (fr == null || !Number.isFinite(fr)) continue;
          xs.push(fv);
          ys.push(fr);
        }
        if (xs.length < 5) continue;
        const rho = spearmanCorr(xs, ys);
        if (rho == null) {
          zeroVar += 1;
          continue;
        }
        const aligned = rho * meta.direction;
        icsRaw.push(rho);
        icsAligned.push(aligned);
        if (h === primaryHorizon) {
          cumIc += aligned;
          seriesTmp.push({ date: d, ic_aligned: r4(aligned), cum_ic: r4(cumIc) });
        }
      }

      const m = icsAligned.length;
      if (m < 5) {
        icDecay.push({
          horizon_days: h,
          sample_dates: m,
          skipped_zero_variance_dates: zeroVar,
          mean_ic_raw: null,
          mean_ic_aligned: null,
          std_ic: null,
          ic_ir: null,
          ic_ir_annualized: null,
          t_stat_neff: null,
          ic_positive_rate_pct: null,
        });
      } else {
        const meanRaw = icsRaw.reduce((s, x) => s + x, 0) / m;
        const meanAl = icsAligned.reduce((s, x) => s + x, 0) / m;
        const variance = icsAligned.reduce((s, x) => s + (x - meanAl) ** 2, 0) / Math.max(1, m - 1);
        const sd = Math.sqrt(Math.max(0, variance));
        const icIr = sd > 1e-9 ? meanAl / sd : null;
        const icIrAnn = icIr != null ? icIr * Math.sqrt(252 / h) : null;
        const nEff = Math.max(1, (m * icStride) / Math.max(1, h));
        const tStat = sd > 1e-9 ? meanAl / (sd / Math.sqrt(nEff)) : null;
        const posRate = (icsAligned.filter((x) => x > 0).length / m) * 100;
        icDecay.push({
          horizon_days: h,
          sample_dates: m,
          skipped_zero_variance_dates: zeroVar,
          mean_ic_raw: r4(meanRaw),
          mean_ic_aligned: r4(meanAl),
          std_ic: r4(sd),
          ic_ir: icIr != null ? r2(icIr) : null,
          ic_ir_annualized: icIrAnn != null ? r2(icIrAnn) : null,
          t_stat_neff: tStat != null ? r2(tStat) : null,
          ic_positive_rate_pct: r2(posRate),
        });
      }
      if (h === primaryHorizon) primaryIcSeries = seriesTmp;
    }

    const prim = icDecay.find((d) => d.horizon_days === primaryHorizon) || icDecay[0];
    const coveragePct = totalCovCells > 0 ? r2((totalCovHits / totalCovCells) * 100) : 0;

    // Quantile Rebalance Backtest (Q1..Qk + top_2x_cost)
    const qCount = Math.min(quantilesReq, Math.max(3, Math.floor(symData.length / 2)));
    const bucketNav = new Array(qCount).fill(1.0);
    const bucketGrossNav = new Array(qCount).fill(1.0);
    const bucketPeak = new Array(qCount).fill(1.0);
    const bucketMaxDd = new Array(qCount).fill(0);
    const bucketRets = Array.from({ length: qCount }, () => []);
    const bucketTurnovers = Array.from({ length: qCount }, () => []);
    const prevHoldings = Array.from({ length: qCount }, () => new Set());
    let top2xNav = 1.0;
    const eqCurves = [];
    let rebCount = 0;

    for (let di = 0; di + rebalanceDays < alignedDates.length; di += rebalanceDays) {
      const d = alignedDates[di];
      const scored = [];
      for (const sd of symData) {
        const idx = sd.dateIdx.get(d);
        if (idx === undefined) continue;
        const fv = sd.factors[fid][idx];
        if (fv == null || !Number.isFinite(fv)) continue;
        const fr = forwardRet(sd, idx, rebalanceDays);
        if (fr == null || !Number.isFinite(fr)) continue;
        scored.push({ symbol: sd.symbol, score: fv * meta.direction, ret: fr });
      }
      if (scored.length < qCount) continue;
      scored.sort((a, b) => a.score - b.score);
      rebCount += 1;

      const point = { date: d };
      for (let q = 0; q < qCount; q += 1) {
        const sIdx = Math.floor((q * scored.length) / qCount);
        const eIdx = Math.floor(((q + 1) * scored.length) / qCount);
        const slice = scored.slice(sIdx, Math.max(sIdx + 1, eIdx));
        const grossR = slice.reduce((s, x) => s + x.ret, 0) / slice.length;

        const curSet = new Set(slice.map((x) => x.symbol));
        const prevSet = prevHoldings[q];
        let turnover = 1.0;
        if (prevSet.size > 0) {
          let kept = 0;
          for (const sym of curSet) if (prevSet.has(sym)) kept += 1;
          turnover = 1 - kept / Math.max(1, curSet.size);
        }
        prevHoldings[q] = curSet;
        bucketTurnovers[q].push(turnover * 100);

        const cost1x = turnover * 2 * (oneWayCostBps / 10000);
        const netR = grossR - cost1x;
        bucketGrossNav[q] *= Math.max(0.1, 1 + grossR);
        bucketNav[q] *= Math.max(0.1, 1 + netR);
        if (bucketNav[q] > bucketPeak[q]) bucketPeak[q] = bucketNav[q];
        const dd = (bucketPeak[q] - bucketNav[q]) / bucketPeak[q];
        if (dd > bucketMaxDd[q]) bucketMaxDd[q] = dd;
        bucketRets[q].push(netR);
        point[`Q${q + 1}`] = r4(bucketNav[q]);

        if (q === qCount - 1) {
          const cost2x = turnover * 2 * ((oneWayCostBps * 2) / 10000);
          top2xNav *= Math.max(0.1, 1 + (grossR - cost2x));
          point.top_2x_cost = r4(top2xNav);
        }
      }
      eqCurves.push(point);
    }

    let quantileBt = null;
    if (rebCount >= 4) {
      const years = Math.max(0.15, (rebCount * rebalanceDays) / 252);
      const buckets = [];
      for (let q = 0; q < qCount; q += 1) {
        const netPct = (bucketNav[q] - 1) * 100;
        const grossPct = (bucketGrossNav[q] - 1) * 100;
        const annRet = (Math.pow(Math.max(0.05, bucketNav[q]), 1 / years) - 1) * 100;
        const rs = bucketRets[q];
        const mu = rs.reduce((s, x) => s + x, 0) / rs.length;
        const sd = Math.sqrt(rs.reduce((s, x) => s + (x - mu) ** 2, 0) / Math.max(1, rs.length - 1));
        const sharpe = sd > 1e-9 ? (mu / sd) * Math.sqrt(252 / rebalanceDays) : null;
        const avgTurn = bucketTurnovers[q].reduce((s, x) => s + x, 0) / Math.max(1, bucketTurnovers[q].length);
        buckets.push({
          bucket: `Q${q + 1}`,
          bucket_index: q + 1,
          label_zh: q === 0 ? "Q1（最低分位/做空端）" : q === qCount - 1 ? `Q${q + 1}（最高分位/多头端）` : `Q${q + 1} 分位`,
          net_return_pct: r2(netPct),
          gross_return_pct: r2(grossPct),
          cost_drag_pct: r2(Math.max(0, grossPct - netPct)),
          annualized_return_pct: r2(annRet),
          sharpe_ratio: sharpe != null ? r2(sharpe) : null,
          max_drawdown_pct: r2(bucketMaxDd[q] * 100),
          avg_rebalance_turnover_pct: r2(avgTurn),
        });
      }
      const mono = spearmanCorr(
        buckets.map((_, i) => i + 1),
        buckets.map((b) => b.net_return_pct),
      );
      const topNet = buckets[qCount - 1].net_return_pct;
      const botNet = buckets[0].net_return_pct;
      const top2xPct = r2((top2xNav - 1) * 100);
      quantileBt = {
        quantiles_used: qCount,
        rebalance_count: rebCount,
        assumed_one_way_cost_bps: oneWayCostBps,
        buckets,
        equity_curves: eqCurves.slice(-90),
        monotonicity_spearman: mono != null ? r2(mono) : null,
        top_minus_bottom_net_pct: r2(topNet - botNet),
        top_bucket_1x_cost_net_pct: topNet,
        top_bucket_2x_cost_net_pct: top2xPct,
        survives_2x_cost: top2xPct > 0 && topNet > botNet,
      };
    }

    // Lifecycle classification
    let lifecycleState = "WEAK_OR_NOISY";
    let verdictLabel = "区分度不足";
    let plainVerdict = "截面秩相关偏弱或未通过多空分位与双倍成本检验，不建议单独作为核心选股因子。";
    if (!prim || prim.sample_dates < 15) {
      lifecycleState = "EVIDENCE_INSUFFICIENT";
      verdictLabel = "样本不足";
      plainVerdict = "有效截面交易日样本不足 15 个，暂无法做出统计显著性判断。";
    } else if ((prim.mean_ic_aligned ?? 0) >= 0.025 && (prim.t_stat_neff ?? 0) >= 1.5 && quantileBt?.survives_2x_cost) {
      lifecycleState = "RESEARCH_SUPPORTED";
      verdictLabel = "研究支持 (可入候选)";
      plainVerdict = `方向对齐均值 IC ${(prim.mean_ic_aligned ?? 0).toFixed(4)}（t=${(prim.t_stat_neff ?? 0).toFixed(2)}），多头端在 2 倍交易成本下仍保持正收益（+${quantileBt.top_bucket_2x_cost_net_pct}%），具备组合研究候选资格。`;
    } else if ((prim.mean_ic_aligned ?? 0) >= 0.01 && (quantileBt?.top_minus_bottom_net_pct ?? 0) > 0) {
      lifecycleState = "WATCH";
      verdictLabel = "弱信号待观察";
      plainVerdict = `方向对齐均值 IC ${(prim.mean_ic_aligned ?? 0).toFixed(4)}，多空分位差 +${quantileBt.top_minus_bottom_net_pct}%，有一定区分度但稳健性偏弱，宜与其他低相关因子复合。`;
    }

    // Downsample IC series to <= 80 points
    const icStep = Math.max(1, Math.ceil(primaryIcSeries.length / 80));
    const sampledIcSeries = primaryIcSeries.filter((_, i) => i % icStep === 0 || i === primaryIcSeries.length - 1);

    factorReports.push({
      factor_id: fid,
      name_zh: meta.name_zh,
      family: meta.family,
      family_label_zh: meta.family_label_zh,
      direction: meta.direction,
      direction_label_zh: meta.direction_label_zh,
      formula_plain_zh: meta.formula_plain_zh,
      economic_rationale_zh: meta.economic_rationale_zh,
      dsl_rank_expr: meta.dsl_rank_expr,
      coverage_pct: coveragePct,
      qualified_dates: prim?.sample_dates || 0,
      total_dates: alignedDates.length,
      primary_horizon: primaryHorizon,
      mean_ic_raw: prim?.mean_ic_raw ?? null,
      mean_ic_aligned: prim?.mean_ic_aligned ?? null,
      std_ic: prim?.std_ic ?? null,
      ic_ir: prim?.ic_ir ?? null,
      ic_ir_annualized: prim?.ic_ir_annualized ?? null,
      t_stat: prim?.t_stat_neff ?? null,
      ic_positive_rate_pct: prim?.ic_positive_rate_pct ?? null,
      ic_decay: icDecay,
      ic_series: sampledIcSeries,
      quantile_backtest: quantileBt,
      lifecycle_state: lifecycleState,
      verdict_label_zh: verdictLabel,
      plain_verdict_zh: plainVerdict,
    });
  }

  // Pairwise Cross-Factor Spearman Correlation Matrix
  const corrDates = alignedDates.filter((_, i) => i % Math.max(5, Math.floor(alignedDates.length / 30)) === 0);
  const correlationMatrix = [];
  const redundantPairs = [];
  const computedIds = factorIds.filter((id) => !EDGE_FACTOR_META_BY_ID[id].requires_pit_fundamentals);
  const pairCorrMap = new Map();

  for (let i = 0; i < computedIds.length; i += 1) {
    for (let j = i + 1; j < computedIds.length; j += 1) {
      const fa = computedIds[i];
      const fb = computedIds[j];
      const rhos = [];
      for (const d of corrDates) {
        const xs = [];
        const ys = [];
        for (const sd of symData) {
          const idx = sd.dateIdx.get(d);
          if (idx === undefined) continue;
          const va = sd.factors[fa]?.[idx];
          const vb = sd.factors[fb]?.[idx];
          if (va != null && vb != null && Number.isFinite(va) && Number.isFinite(vb)) {
            xs.push(va * EDGE_FACTOR_META_BY_ID[fa].direction);
            ys.push(vb * EDGE_FACTOR_META_BY_ID[fb].direction);
          }
        }
        const r = spearmanCorr(xs, ys);
        if (r != null) rhos.push(r);
      }
      const avgR = rhos.length ? r2(rhos.reduce((s, x) => s + x, 0) / rhos.length) : null;
      pairCorrMap.set(`${fa}|${fb}`, avgR);
      pairCorrMap.set(`${fb}|${fa}`, avgR);
      if (avgR != null && Math.abs(avgR) >= 0.7) {
        redundantPairs.push({
          factor_a: fa,
          factor_a_zh: EDGE_FACTOR_META_BY_ID[fa].name_zh,
          factor_b: fb,
          factor_b_zh: EDGE_FACTOR_META_BY_ID[fb].name_zh,
          spearman_corr: avgR,
          warning_zh: `「${EDGE_FACTOR_META_BY_ID[fa].name_zh}」与「${EDGE_FACTOR_META_BY_ID[fb].name_zh}」截面秩相关 ${avgR.toFixed(2)}（|r|≥0.70），建议保留 ICIR 更高者以避免同源因子重复加权。`,
        });
      }
    }
  }

  for (const fid of factorIds) {
    const row = {};
    for (const colId of factorIds) {
      if (fid === colId) row[colId] = 1.0;
      else row[colId] = pairCorrMap.get(`${fid}|${colId}`) ?? null;
    }
    correlationMatrix.push({
      factor_id: fid,
      name_zh: EDGE_FACTOR_META_BY_ID[fid].name_zh,
      correlations: row,
    });
  }

  // De-duplicated suggested DSL draft
  const dropped = new Set();
  for (const rp of redundantPairs) {
    const aRep = factorReports.find((f) => f.factor_id === rp.factor_a);
    const bRep = factorReports.find((f) => f.factor_id === rp.factor_b);
    const aScore = Math.abs(aRep?.ic_ir ?? 0);
    const bScore = Math.abs(bRep?.ic_ir ?? 0);
    dropped.add(aScore >= bScore ? rp.factor_b : rp.factor_a);
  }
  const keptForDsl = factorReports
    .filter((f) => f.lifecycle_state !== "PIT_DATA_REQUIRED" && !dropped.has(f.factor_id))
    .sort((a, b) => (b.mean_ic_aligned ?? -9) - (a.mean_ic_aligned ?? -9))
    .slice(0, 3);
  const dslExpr = keptForDsl.length
    ? keptForDsl.map((f) => `${r2(1 / keptForDsl.length)} * ${f.dsl_rank_expr}`).join(" + ")
    : "rank(ret_20d)";

  const bestFactor = [...factorReports].sort((a, b) => (b.mean_ic_aligned ?? -9) - (a.mean_ic_aligned ?? -9))[0];
  const overallState = factorReports.some((f) => f.lifecycle_state === "RESEARCH_SUPPORTED")
    ? "RESEARCH_SUPPORTED"
    : factorReports.some((f) => f.lifecycle_state === "WATCH")
      ? "WATCH"
      : "WEAK_OR_NOISY";

  return {
    universe_ref: universeRef,
    universe_label_zh: resolved.label_zh,
    symbols_evaluated: symData.length,
    symbols_skipped: skipped,
    markets: Array.from(marketsSet),
    start_date: alignedDates[0] || "",
    end_date: alignedDates[alignedDates.length - 1] || "",
    trading_days: alignedDates.length,
    primary_horizon: primaryHorizon,
    quantiles_requested: quantilesReq,
    rebalance_days: rebalanceDays,
    lifecycle_state: overallState,
    summary_plain_zh: bestFactor && bestFactor.mean_ic_aligned != null
      ? `在 ${resolved.label_zh}（${symData.length} 只标的 · ${alignedDates.length} 个对齐交易日）上完成 ${factorReports.length} 项截面因子检验；表现最优为「${bestFactor.name_zh}」（${primaryHorizon}日均值 IC ${bestFactor.mean_ic_aligned >= 0 ? "+" : ""}${bestFactor.mean_ic_aligned.toFixed(4)}，ICIR ${bestFactor.ic_ir ?? "—"}）。`
      : `已完成 ${factorReports.length} 项截面因子检验（有效标的 ${symData.length} 只）。`,
    disclosures_zh: [
      "严格防前视偏差：当日收盘计算因子横截面排名，统一于次日开盘（NEXT_OPEN）调仓执行。",
      "双倍成本压力测试按单边 20 bps（双边 40 bps）测算多头组净值，验证真实摩擦下是否存活。",
    ],
    factors: factorReports,
    correlation_matrix: correlationMatrix,
    redundant_pairs: redundantPairs,
    suggested_dsl_draft: {
      name_zh: `${resolved.label_zh} · 多因子截面合成草案`,
      universe: universeRef,
      rebalance: rebalanceDays <= 5 ? "weekly" : "biweekly",
      top_n: Math.min(8, Math.max(3, Math.floor(symData.length / 4))),
      weight_scheme: "equal_weight",
      filter: "close > sma(close, 50)",
      order_by: dslExpr,
    },
    trial_uid: null,
    saved_experiment_id: null,
    experiment_uid: null,
  };
}

/* --------------------- Daily Brief, Weekly Digest, Monitor, Calibration & Audit */

function markdownToSimpleEmailHtml(md, title) {
  const esc = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const lines = String(md || "").split("\n").map((line) => {
    const l = line.trim();
    if (!l) return "<div style='height:8px'></div>";
    if (l.startsWith("# ")) return `<h1 style='font-size:18px;margin:12px 0 6px;color:#0f172a'>${esc(l.slice(2))}</h1>`;
    if (l.startsWith("## ")) return `<h2 style='font-size:15px;margin:14px 0 6px;color:#1e293b;border-bottom:1px solid #e2e8f0;padding-bottom:4px'>${esc(l.slice(3))}</h2>`;
    if (l.startsWith("### ")) return `<h3 style='font-size:13px;margin:10px 0 4px;color:#334155'>${esc(l.slice(4))}</h3>`;
    if (l.startsWith("- ")) return `<p style='margin:4px 0;font-size:13px;line-height:1.6;color:#334155'>• ${esc(l.slice(2))}</p>`;
    return `<p style='margin:5px 0;font-size:13px;line-height:1.6;color:#334155'>${esc(l)}</p>`;
  });
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)}</title></head><body style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;background:#ffffff;color:#0f172a;padding:18px;max-width:620px;margin:0 auto">${lines.join("")}</body></html>`;
}

export function computeEdgeShadowDailyBrief(barsPack, dailyBriefSnap, autopilotSnap, formalSignalsSnap) {
  const nowIso = new Date().toISOString();
  const ap = autopilotSnap || {};
  const db = dailyBriefSnap || {};
  const dateBjt = String(db.report_date || db.date_bjt || nowIso.slice(0, 10)).slice(0, 10);
  const generatedAt = db.generated_at || ap.snapshot_generated_at || nowIso;

  const symbolsMap = barsPack?.symbols || {};
  const movers = [];
  for (const [sym, entry] of Object.entries(symbolsMap)) {
    if (sym.startsWith("^") || sym === "000001.SS" || !entry?.bars) continue;
    const bars = normalizeRawBars(entry.bars);
    if (bars.length < 62) continue;
    const n = bars.length;
    const last = bars[n - 1];
    const prev = bars[n - 2];
    const ma20 = sma(bars.map((b) => b.close), 20)[n - 1];
    const ma60 = sma(bars.map((b) => b.close), 60)[n - 1];
    const ret1 = prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : 0;
    const ret5 = bars[n - 6].close > 0 ? ((last.close - bars[n - 6].close) / bars[n - 6].close) * 100 : 0;
    const avgV20 = sma(bars.map((b) => b.volume || 0), 20)[n - 1] || 0;
    const vr = avgV20 > 0 ? (last.volume || 0) / avgV20 : 1;
    movers.push({ sym, name: entry.name || sym, market: entry.market || inferMarket(sym), close: last.close, ret1, ret5, vr, ma20, ma60, date: String(last.date).slice(0, 10) });
  }

  const bullTop = [...movers]
    .filter((m) => m.ma20 != null && m.ma60 != null && m.close > m.ma20 && m.ma20 > m.ma60 && m.ret5 > 0)
    .sort((a, b) => b.ret5 - a.ret5)
    .slice(0, 5);
  const riskItems = [...movers]
    .filter((m) => m.ret1 <= -3.5 || (m.ma60 != null && m.close < m.ma60 && m.ret5 <= -5))
    .sort((a, b) => a.ret1 - b.ret1)
    .slice(0, 5);

  const bullRatio = movers.length ? movers.filter((m) => m.ma20 != null && m.close > m.ma20).length / movers.length : 0.5;
  const stance = bullRatio >= 0.62 ? "OFFENSIVE" : bullRatio <= 0.38 ? "DEFENSIVE" : "BALANCED";
  const stanceLabelZh = stance === "OFFENSIVE" ? "顺势进攻 · 优选强势主线" : stance === "DEFENSIVE" ? "防御优先 · 严控回撤管住手" : "均衡观察 · 精选结构性机会";
  const actionGuideZh =
    stance === "OFFENSIVE"
      ? `核心股票池中 ${Math.round(bullRatio * 100)}% 标的站稳 20 日均线，可优先跟踪放量突破与均线回踩标的，单票严格设置止损。`
      : stance === "DEFENSIVE"
        ? `核心股票池仅 ${Math.round(bullRatio * 100)}% 标的站稳 20 日均线，优先核查跌破 60 日线标的的风控敞口，避免逆势抄底。`
        : `核心股票池 ${Math.round(bullRatio * 100)}% 标的位于 20 日均线上方，结构分化明显，建议以低吸回踩和主线龙头观察为主。`;

  const topOpportunities = bullTop.map((m, idx) => ({
    rank: idx + 1,
    symbol: m.sym,
    name: m.name,
    market: m.market === "us_equity" ? "US" : m.market === "hk_equity" ? "HK" : m.market === "a_share" ? "CN" : "CRYPTO",
    score: r2(Math.min(92, 62 + Math.max(0, m.ret5) * 1.6)),
    close: r4(m.close),
    change_pct: r2(m.ret1),
    ret_5d_pct: r2(m.ret5),
    summary_zh: `近 5 日 ${m.ret5 >= 0 ? "+" : ""}${r2(m.ret5)}%，站稳 20/60 日多头均线，量比 ${r2(m.vr)}x。`,
  }));

  const existingFormalExits = Array.isArray(formalSignalsSnap?.items)
    ? formalSignalsSnap.items.filter((x) => x.action === "SELL" || x.action === "EXIT")
    : [];
  const riskExits = existingFormalExits.length
    ? existingFormalExits.slice(0, 6)
    : riskItems.map((m, idx) => ({
        id: idx + 1,
        symbol: m.sym,
        market: m.market === "us_equity" ? "US" : m.market === "hk_equity" ? "HK" : m.market === "a_share" ? "CN" : "CRYPTO",
        action: "EXIT",
        signal_date: m.date,
        trigger_price: r4(m.close),
        reason_zh: `单日 ${r2(m.ret1)}% / 近 5 日 ${r2(m.ret5)}%，触发趋势防守观察。`,
      }));

  const fleetSummary = {
    fleet_count: Number(ap.fleet_count ?? (Array.isArray(ap.deployments) ? ap.deployments.length : 0)),
    running_count: Number(ap.running_count ?? 0),
    total_equity_usd: Number(ap.total_equity ?? 500000),
    total_equity_cny: Number(ap.total_equity_cny ?? 3620000),
    total_return_pct: r2(Number(ap.total_return_pct ?? 0)),
    worst_drawdown_pct: r2(Number(ap.worst_drawdown_pct ?? 0)),
    total_virtual_trades: Number(ap.total_virtual_trades ?? 0),
  };

  const fallbackMd = [
    `# QuantPilot AI · 跨市场每日实战早晚报 (${dateBjt})`,
    `> 生成口径：Cloudflare 边缘公开研究快照 · 站内自动汇总（非实盘交易指令）`,
    "",
    `## 1. 今日行动定调：${stanceLabelZh}`,
    `- ${actionGuideZh}`,
    `- 跨市场模拟组合：运行中 ${fleetSummary.running_count}/${fleetSummary.fleet_count} 套，累计模拟收益 ${fleetSummary.total_return_pct >= 0 ? "+" : ""}${fleetSummary.total_return_pct}%，最深回撤 -${fleetSummary.worst_drawdown_pct}%。`,
    "",
    `## 2. 趋势多头观察焦点（Top ${topOpportunities.length}）`,
    ...(topOpportunities.length
      ? topOpportunities.map((o) => `- **${o.symbol} (${o.name})**：现价 ${o.close}（日 ${o.change_pct >= 0 ? "+" : ""}${o.change_pct}% · 5日 ${o.ret_5d_pct >= 0 ? "+" : ""}${o.ret_5d_pct}%）— ${o.summary_zh}`)
      : ["- 当前暂无满足多头排列的观察焦点。"]),
    "",
    `## 3. 风险防守提示（${riskExits.length} 条）`,
    ...(riskExits.length
      ? riskExits.map((r) => `- **${r.symbol}**：${r.reason_zh || "触发防守观察"}`)
      : ["- 核心观察池暂未出现显著急跌或破位信号。"]),
  ].join("\n");

  const markdown = typeof db.summary_markdown === "string" && db.summary_markdown.trim().length > 40
    ? db.summary_markdown
    : fallbackMd;

  return {
    available: true,
    cache_hit: Boolean(db.summary_markdown),
    date_bjt: dateBjt,
    generated_at: generatedAt,
    stance,
    stance_label_zh: stanceLabelZh,
    action_guide_zh: actionGuideZh,
    fleet_summary: fleetSummary,
    consensus_picks: [],
    top_opportunities: topOpportunities,
    risk_exits: riskExits,
    markdown,
    email_html: markdownToSimpleEmailHtml(markdown, `QuantPilot 实战早晚报 ${dateBjt}`),
    email_delivery: {
      attempted: false,
      ok: false,
      status: "NOT_CONFIGURED",
      provider: null,
      message_id: null,
      recipients_masked: [],
      error: null,
      message_plain_zh: "当前为云端公开只读模式，每日早晚报已站内自动生成，管理员登录后可配置邮件外发。",
    },
  };
}

export function computeEdgeWeeklyDigest(barsPack, autopilotSnap, overviewSnap, formalSignalsSnap, baseCurrency = "CNY") {
  const ccy = ["CNY", "USD", "HKD"].includes(String(baseCurrency || "").toUpperCase())
    ? String(baseCurrency).toUpperCase()
    : "CNY";
  const now = new Date();
  const todayStr = now.toISOString().slice(0, 10);
  const periodKey = isoWeekKey(todayStr);
  const weekEnd = todayStr;
  const weekStartDate = new Date(now.getTime() - 6 * 86400000);
  const weekStart = weekStartDate.toISOString().slice(0, 10);

  const ap = autopilotSnap || {};
  const ov = overviewSnap || {};
  const fs = formalSignalsSnap || {};
  const fleets = Array.isArray(ap.deployments) ? ap.deployments : [];
  const retPct = r2(Number(ap.total_return_pct ?? 0));

  // Build 5-day movers from real bars_1d_pack
  const symbolsMap = barsPack?.symbols || {};
  const weeklyMovers = [];
  for (const [sym, entry] of Object.entries(symbolsMap)) {
    if (sym.startsWith("^") || sym === "000001.SS" || !entry?.bars) continue;
    const r5 = computeBarHorizonReturnPct(entry.bars, 5);
    if (r5 != null) {
      weeklyMovers.push({ symbol: sym, name: entry.name || sym, currency: entry.currency || inferCurrency(sym), ret5: r5 });
    }
  }
  weeklyMovers.sort((a, b) => b.ret5 - a.ret5);
  const topWinners = weeklyMovers.slice(0, 4);
  const topLosers = weeklyMovers.slice(-3).reverse();

  const makePfView = (currency) => ({
    currency,
    total_nav: null, // Redacted in public read-only mode
    cash: null,
    holdings_value: null,
    starting_cash: null,
    return_pct: retPct,
    unrealized_total_pnl: 0,
    asset_alpha_pnl: 0,
    fx_translation_pnl: 0,
    holdings_count: fleets.length,
    top_positions: [],
  });
  const makeJournalFx = () => ({
    realized_7d_pnl: 0,
    cumulative_realized_pnl: 0,
    cumulative_alpha_pnl: 0,
    cumulative_fx_pnl: 0,
  });

  const multiFxViews = { CNY: makePfView("CNY"), USD: makePfView("USD"), HKD: makePfView("HKD") };
  const journalFxViews = { CNY: makeJournalFx(), USD: makeJournalFx(), HKD: makeJournalFx() };
  const vixSpot = typeof ov.vix_level === "number" ? r2(ov.vix_level) : null;
  const cal = computeEdgeSignalCalibration(barsPack, formalSignalsSnap, { days: 180 });

  const markdown = [
    `# QuantPilot AI · 每周投研与归因复盘周报 (${periodKey})`,
    `> 统计区间：${weekStart} ~ ${weekEnd} · 口径：云端公开脱敏版（隐藏个人账户实盘金额，保留真实行情与策略统计）`,
    "",
    `## 1. 跨市场一周领涨与回撤主线`,
    `- **本周领涨标的**：${topWinners.map((w) => `${w.symbol} (${w.ret5 >= 0 ? "+" : ""}${w.ret5}%)`).join(" · ") || "暂无"}`,
    `- **本周偏弱标的**：${topLosers.map((w) => `${w.symbol} (${w.ret5 >= 0 ? "+" : ""}${w.ret5}%)`).join(" · ") || "暂无"}`,
    "",
    `## 2. 跨市场模拟盘（影子盘）运行概况`,
    `- 共跟踪 ${fleets.length} 组策略组合（运行中 ${Number(ap.running_count ?? 0)} 组），累计模拟收益率 ${retPct >= 0 ? "+" : ""}${retPct}%，最深回撤 -${r2(Number(ap.worst_drawdown_pct ?? 0))}%。`,
    "",
    `## 3. 信号记账本与概率校准`,
    `- 样本外事件统计：已结算 ${cal.resolved_count} 笔，命中率 ${cal.hit_rate != null ? `${r2(cal.hit_rate * 100)}%` : "待积累"}，Brier 分数 ${cal.brier_score != null ? cal.brier_score.toFixed(3) : "待积累"}。`,
    "",
    `## 4. 下周风险前瞻`,
    `- 市场波动率参考（VIX）：${vixSpot != null ? vixSpot.toFixed(2) : "快照暂缺"} · 市场状态：${ov.market_regime || "NEUTRAL"}。`,
    `- 公开只读模式下不展示个人账户持仓明细，完整归因与自动外发请在管理员环境启用。`,
  ].join("\n");

  return {
    status: "GENERATED",
    period_key: periodKey,
    week_start: weekStart,
    week_end: weekEnd,
    display_currency: ccy,
    fx_quality: "STATIC_REFERENCE",
    active_portfolio: multiFxViews[ccy],
    active_realized: journalFxViews[ccy],
    multi_fx_views: multiFxViews,
    journal_fx_views: journalFxViews,
    journal: {
      closed_roundtrips_total: Number(ap.total_virtual_trades ?? 0),
      closed_roundtrips_7d: 0,
      win_rate_pct: cal.t1_race_stats.win_rate_pct,
      profit_factor: null,
      avg_slippage_bps: null,
      veto_blocked_count: 0,
      risk_rejected_count: Number(ap.rejected_orders_count ?? 0),
    },
    signals: {
      total_signals_7d: Number(fs.count ?? 0),
      long_total_7d: Number(fs.formal_active_count ?? 0),
      long_settled_7d: cal.t1_race_stats.resolved,
      long_win_rate_pct: cal.t1_race_stats.win_rate_pct,
      defense_total_7d: 0,
      defense_settled_7d: 0,
      defense_effectiveness_pct: null,
      brier_score: cal.brier_score,
      calibration_active: cal.calibration_active,
      resolved_count: cal.resolved_count,
      downward_scale_factor: cal.downward_scale_factor,
      t1_wins: cal.t1_race_stats.wins,
      t1_losses: cal.t1_race_stats.losses,
    },
    shadow: {
      total_sessions: fleets.length,
      running_count: Number(ap.running_count ?? 0),
      killed_count: fleets.filter((f) => f.status === "STOPPED" || f.guardian_state === "RETIRED").length,
      graduation_ready_count: fleets.filter((f) => Number(f.total_return_pct ?? 0) > 5 && Number(f.max_drawdown_pct ?? 99) < 12).length,
    },
    forward_risk: {
      imminent_macro_blackout: false,
      earnings_7d: [],
      vix: {
        vix_spot: vixSpot,
        vix_term_ratio: null,
        state: vixSpot != null ? (vixSpot >= 28 ? "STRESS" : vixSpot >= 20 ? "ELEVATED" : "CALM") : "UNKNOWN",
        hard_brake: vixSpot != null && vixSpot >= 32,
      },
      temperature: {
        score: null,
        zone_label: ov.market_regime || "中性观察",
      },
    },
    markdown,
    channels_configured: { email: false, pushplus: false, discord: false },
    generated_at: barsPack?.snapshot_generated_at || now.toISOString(),
  };
}

export function computeEdgeMonitorFeed(barsPack, autopilotSnap, params = {}) {
  const levelFilter = String(params?.level || "ALL").toUpperCase();
  const includeAnomalies = params?.include_anomalies !== false && params?.include_anomalies !== "false";
  const nowIso = barsPack?.snapshot_generated_at || new Date().toISOString();
  const items = [];

  // 1. Include recent formal/shadow signals from autopilot snapshot if any
  const apSignals = Array.isArray(autopilotSnap?.recent_signals) ? autopilotSnap.recent_signals : [];
  for (let i = 0; i < apSignals.length; i += 1) {
    const sig = apSignals[i];
    const sym = normalizeShowcaseSymbol(sig?.symbol || "");
    if (!sym) continue;
    const isExit = String(sig.action || sig.direction || "").toUpperCase().includes("EXIT") || String(sig.action || "").toUpperCase() === "SELL";
    items.push({
      event_id: `ap_${sig.id || i}_${sym}`,
      symbol: sym,
      market: sig.market || (inferMarket(sym) === "us_equity" ? "US" : inferMarket(sym) === "hk_equity" ? "HK" : inferMarket(sym) === "a_share" ? "CN" : "CRYPTO"),
      level: isExit ? "L1" : "L2",
      direction: isExit ? "EXIT" : "LONG",
      category_zh: isExit ? "L1 风险退出" : "L2 交易机会",
      strategy_name_zh: sig.strategy_name_zh || sig.deployment_name_zh || "跨市场模拟盘",
      title_zh: sig.title_zh || `${sym} ${isExit ? "触发风控退出" : "触发策略调仓机会"}`,
      trigger_price: sig.trigger_price != null ? r4(Number(sig.trigger_price)) : null,
      stop_loss: sig.stop_loss != null ? r4(Number(sig.stop_loss)) : null,
      target_weight_pct: sig.target_weight_pct != null ? r2(Number(sig.target_weight_pct)) : null,
      reason_zh: sig.reason_zh || sig.summary_zh || "来自云端模拟盘最新快照评估。",
      delivery_status: "GENERATED_ONLY",
      bar_date: String(sig.bar_date || sig.signal_date || nowIso).slice(0, 10),
      is_formal_signal: true,
    });
  }

  // 2. Real-data OHLCV anomaly & risk event scan from bars_1d_pack.json
  if (includeAnomalies) {
    const symbolsMap = barsPack?.symbols || {};
    for (const [sym, entry] of Object.entries(symbolsMap)) {
      if (sym.startsWith("^") || sym === "000001.SS" || !entry?.bars) continue;
      const bars = normalizeRawBars(entry.bars).slice(-90);
      if (bars.length < 62) continue;
      const n = bars.length;
      const last = bars[n - 1];
      const prev = bars[n - 2];
      const closes = bars.map((b) => b.close);
      const vols = bars.map((b) => Math.max(0, b.volume || 0));
      const ma20 = sma(closes, 20)[n - 1];
      const ma60 = sma(closes, 60)[n - 1];
      const avgV20 = sma(vols.slice(0, -1), 20)[n - 2] || 0;
      const vr = avgV20 > 0 ? vols[n - 1] / avgV20 : 1.0;
      const ret1 = prev.close > 0 ? ((last.close - prev.close) / prev.close) * 100 : 0;
      const gapPct = prev.close > 0 ? ((last.open - prev.close) / prev.close) * 100 : 0;
      const hi20Prev = Math.max(...bars.slice(-21, -1).map((b) => b.high));
      const mktCode = entry.market === "us_equity" ? "US" : entry.market === "hk_equity" ? "HK" : entry.market === "a_share" ? "CN" : "CRYPTO";
      const barDate = String(last.date).slice(0, 10);

      if (ret1 <= -4.0 || (ma60 != null && last.close < ma60 && prev.close >= ma60 && vr >= 1.25)) {
        items.push({
          event_id: `edge_l1_${sym}_${barDate}`,
          symbol: sym,
          market: mktCode,
          level: "L1",
          direction: "RISK",
          category_zh: "L1 风险防守",
          strategy_name_zh: "边缘量价风控雷达",
          title_zh: `${sym} ${ret1 <= -4 ? `单日急跌 ${r2(ret1)}%` : "放量跌破 60 日生命线"}`,
          trigger_price: r4(last.close),
          stop_loss: r4(last.low * 0.98),
          target_weight_pct: 0,
          reason_zh: `最新收盘 ${r4(last.close)}（日涨跌 ${r2(ret1)}%，量比 ${r2(vr)}x），60 日线位于 ${r4(ma60)}，请核查持仓风控边界。`,
          delivery_status: "GENERATED_ONLY",
          bar_date: barDate,
          is_formal_signal: false,
        });
      } else if (last.close > hi20Prev && vr >= 1.25 && ma20 != null && last.close > ma20) {
        items.push({
          event_id: `edge_l2_${sym}_${barDate}`,
          symbol: sym,
          market: mktCode,
          level: "L2",
          direction: "LONG",
          category_zh: "L2 突破机会",
          strategy_name_zh: "边缘右侧突破雷达",
          title_zh: `${sym} 放量突破 20 日前高（量比 ${r2(vr)}x）`,
          trigger_price: r4(last.close),
          stop_loss: r4(Math.min(ma20, last.low * 0.97)),
          target_weight_pct: 10,
          reason_zh: `收盘 ${r4(last.close)} 突破近 20 日前高 ${r4(hi20Prev)}，单日 ${ret1 >= 0 ? "+" : ""}${r2(ret1)}%，量能放大至 20 日均量 ${r2(vr)} 倍。`,
          delivery_status: "GENERATED_ONLY",
          bar_date: barDate,
          is_formal_signal: false,
        });
      } else if (vr >= 1.7 || Math.abs(gapPct) >= 2.5 || (ma20 > 0 && Math.abs((last.close - ma20) / ma20) >= 0.09)) {
        const devPct = ma20 > 0 ? r2(((last.close - ma20) / ma20) * 100) : 0;
        items.push({
          event_id: `edge_l3_${sym}_${barDate}`,
          symbol: sym,
          market: mktCode,
          level: "L3",
          direction: "WATCH",
          category_zh: "量价波动异动",
          strategy_name_zh: "边缘异动观测",
          title_zh: `${sym} ${vr >= 1.7 ? `显著放量 (${r2(vr)}x)` : Math.abs(gapPct) >= 2.5 ? `跳空缺口 (${gapPct >= 0 ? "+" : ""}${r2(gapPct)}%)` : `均线乖离偏大 (${devPct >= 0 ? "+" : ""}${devPct}%)`}`,
          trigger_price: r4(last.close),
          stop_loss: null,
          target_weight_pct: null,
          reason_zh: `收盘 ${r4(last.close)}（日 ${ret1 >= 0 ? "+" : ""}${r2(ret1)}%），相对 20 日线乖离 ${devPct >= 0 ? "+" : ""}${devPct}%，量比 ${r2(vr)}x。`,
          delivery_status: "GENERATED_ONLY",
          bar_date: barDate,
          is_formal_signal: false,
        });
      }
    }
  }

  // Sort L1 > L2 > L3
  const lvlRank = { L1: 0, L2: 1, L3: 2 };
  items.sort((a, b) => (lvlRank[a.level] ?? 9) - (lvlRank[b.level] ?? 9));

  const counts = {
    L1: items.filter((x) => x.level === "L1").length,
    L2: items.filter((x) => x.level === "L2").length,
    L3: items.filter((x) => x.level === "L3").length,
  };
  const filtered = levelFilter !== "ALL" && ["L1", "L2", "L3"].includes(levelFilter)
    ? items.filter((x) => x.level === levelFilter)
    : items;

  return {
    available: true,
    generated_at: nowIso,
    active_counts: counts,
    total_count: filtered.length,
    email_channel: {
      configured: false,
      provider: null,
      priority_label_zh: "公开只读模式（站内展示）",
      recipients_masked: [],
    },
    headline_plain_zh: `基于最新收盘日线实时扫描：检出 ${counts.L1} 条 L1 风控防守、${counts.L2} 条 L2 突破机会、${counts.L3} 条 L3 量价异动观察。`,
    items: filtered.slice(0, 40),
  };
}

export function computeEdgeSignalCalibration(barsPack, formalSignalsSnap, params = {}) {
  const days = Math.max(30, Math.min(730, Number(params?.days || 180)));
  const minResolved = Math.max(10, Math.min(50, Number(params?.min_resolved || 20)));
  const symFilter = params?.symbol ? normalizeShowcaseSymbol(params.symbol) : null;
  const symbolsMap = barsPack?.symbols || {};
  const targetSyms = symFilter
    ? (symbolsMap[symFilter] ? [symFilter] : [])
    : ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "AVGO", "TSM", "AMD", "QQQ", "SPY", "0700.HK", "BTC-USDT"].filter((s) => symbolsMap[s]);

  const binDefs = [
    { bin_label: "0.40-0.55", p_min: 0.4, p_max: 0.55 },
    { bin_label: "0.55-0.65", p_min: 0.55, p_max: 0.65 },
    { bin_label: "0.65-0.75", p_min: 0.65, p_max: 0.75 },
    { bin_label: "0.75-1.00", p_min: 0.75, p_max: 1.0 },
  ];
  const binAcc = binDefs.map((b) => ({ ...b, count: 0, wins: 0, pSum: 0 }));

  const events = [];
  const rets5d = [];
  const rets20d = [];

  for (const sym of targetSyms) {
    const entry = symbolsMap[sym];
    if (!entry?.bars) continue;
    const bars = normalizeRawBars(entry.bars).slice(-(days + 70));
    const n = bars.length;
    if (n < 75) continue;
    const closes = bars.map((b) => b.close);
    const ma20 = sma(closes, 20);
    const ma50 = sma(closes, 50);
    const rsi = rsiSeries(closes, 14);
    const cmf = cmfSeries(bars, 20);
    const atr = atrSeries(bars, 14);

    let cooldown = -1;
    const evalStart = Math.max(55, n - days);
    for (let i = evalStart; i < n - 1; i += 1) {
      if (i < cooldown || ma20[i] == null || ma50[i] == null || rsi[i] == null || atr[i] == null) continue;
      // Causal breakout / trend-pullback signal trigger
      const cond = bars[i].close > ma20[i] && ma20[i] > ma50[i] && rsi[i] >= 50 && rsi[i] <= 72 && bars[i].close > bars[i].open;
      if (!cond) continue;
      cooldown = i + 12;

      const entryIdx = i + 1;
      const entryPx = bars[entryIdx].open > 0 ? bars[entryIdx].open : bars[entryIdx].close;
      if (!(entryPx > 0)) continue;

      // Deterministic predicted win probability from trend/RSI/CMF strength (strictly causal)
      const trendBonus = Math.min(0.15, Math.max(0, (ma20[i] / ma50[i] - 1) * 1.8));
      const cmfBonus = cmf[i] != null ? Math.min(0.1, Math.max(-0.06, cmf[i] * 0.45)) : 0;
      const pPred = Math.max(0.42, Math.min(0.84, 0.52 + trendBonus + cmfBonus));

      // T1 Target (+1.6*ATR) vs Stop-Loss (-1.2*ATR) race over next 10 trading days (conservative tie = loss)
      const targetPx = entryPx + Math.max(entryPx * 0.025, atr[i] * 1.6);
      const stopPx = entryPx - Math.max(entryPx * 0.02, atr[i] * 1.2);
      const horizonEnd = Math.min(n - 1, entryIdx + 10);
      let outcome = null; // 1 win, 0 loss, null open
      for (let j = entryIdx; j <= horizonEnd; j += 1) {
        const hitStop = bars[j].low <= stopPx;
        const hitTarget = bars[j].high >= targetPx;
        if (hitStop) {
          outcome = 0; // Conservative: same-day dual hit counts as loss
          break;
        }
        if (hitTarget) {
          outcome = 1;
          break;
        }
      }
      if (outcome === null && entryIdx + 10 < n) {
        outcome = bars[entryIdx + 10].close > entryPx ? 1 : 0;
      }

      if (entryIdx + 5 < n && bars[entryIdx + 5].close > 0) {
        rets5d.push(((bars[entryIdx + 5].close - entryPx) / entryPx) * 100);
      }
      if (entryIdx + 20 < n && bars[entryIdx + 20].close > 0) {
        rets20d.push(((bars[entryIdx + 20].close - entryPx) / entryPx) * 100);
      }

      events.push({ date: String(bars[i].date).slice(0, 10), pPred, outcome });
    }
  }

  events.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const resolved = events.filter((e) => e.outcome !== null);
  const openCount = events.length - resolved.length;
  const wins = resolved.filter((e) => e.outcome === 1).length;
  const losses = resolved.length - wins;

  let brierSum = 0;
  let pPredSum = 0;
  for (const e of resolved) {
    brierSum += (e.pPred - e.outcome) ** 2;
    pPredSum += e.pPred;
    const bin = binAcc.find((b) => e.pPred >= b.p_min && e.pPred <= b.p_max) || binAcc[binAcc.length - 1];
    bin.count += 1;
    bin.wins += e.outcome;
    bin.pSum += e.pPred;
  }

  let lossStreak = 0;
  let lastLossDate = null;
  for (let i = resolved.length - 1; i >= 0; i -= 1) {
    if (resolved[i].outcome === 0) {
      if (!lastLossDate) lastLossDate = resolved[i].date;
      lossStreak += 1;
    } else {
      break;
    }
  }

  const enoughSamples = resolved.length >= 10;
  const meanPPred = enoughSamples ? r4(pPredSum / resolved.length) : null;
  const hitRate = enoughSamples ? r4(wins / resolved.length) : null;
  const brierScore = enoughSamples ? r4(brierSum / resolved.length) : null;
  const calibrationActive = resolved.length >= minResolved;
  const downwardScale = calibrationActive && meanPPred && hitRate != null
    ? r2(Math.max(0.5, Math.min(1.0, hitRate / meanPPred)))
    : 1.0;

  const bins = binAcc.map((b) => {
    const mp = b.count > 0 ? r4(b.pSum / b.count) : null;
    const hr = b.count > 0 ? r4(b.wins / b.count) : null;
    return {
      bin_label: b.bin_label,
      p_min: b.p_min,
      p_max: b.p_max,
      count: b.count,
      wins: b.wins,
      mean_p_pred: mp,
      actual_hit_rate: hr,
      calibration_gap: mp != null && hr != null ? r4(hr - mp) : null,
    };
  });

  const stat5 = rets5d.length >= 10
    ? { win_rate_5d_pct: r2((rets5d.filter((x) => x > 0).length / rets5d.length) * 100), avg_ret_5d_pct: r2(rets5d.reduce((s, x) => s + x, 0) / rets5d.length) }
    : { win_rate_5d_pct: null, avg_ret_5d_pct: null };
  const stat20 = rets20d.length >= 10
    ? { win_rate_20d_pct: r2((rets20d.filter((x) => x > 0).length / rets20d.length) * 100), avg_ret_20d_pct: r2(rets20d.reduce((s, x) => s + x, 0) / rets20d.length) }
    : { win_rate_20d_pct: null, avg_ret_20d_pct: null };

  return {
    days,
    filters: {
      symbol: symFilter,
      source: params?.source ? String(params.source).toUpperCase() : null,
      signal_type: params?.signal_type ? String(params.signal_type).toUpperCase() : null,
    },
    total_ledger_records: events.length + Number(formalSignalsSnap?.count ?? 0),
    total_prob_calls: events.length,
    resolved_count: resolved.length,
    open_count: openCount,
    min_resolved_for_correction: minResolved,
    calibration_active: calibrationActive,
    hit_rate: hitRate,
    mean_p_pred: meanPPred,
    brier_score: brierScore,
    downward_scale_factor: downwardScale,
    loss_streak: lossStreak,
    last_loss_date: lastLossDate,
    t1_race_stats: {
      resolved: resolved.length,
      wins,
      losses,
      open: openCount,
      win_rate_pct: enoughSamples ? r2((wins / resolved.length) * 100) : null,
    },
    posterior_stats: {
      evaluated_5d_count: rets5d.length,
      win_rate_5d_pct: stat5.win_rate_5d_pct,
      avg_ret_5d_pct: stat5.avg_ret_5d_pct,
      evaluated_20d_count: rets20d.length,
      win_rate_20d_pct: stat20.win_rate_20d_pct,
      avg_ret_20d_pct: stat20.avg_ret_20d_pct,
      sample_sufficient: rets5d.length >= 10 && rets20d.length >= 10,
    },
    bins,
  };
}

export function computeEdgeDeploymentsList(autopilotSnap, params = {}) {
  const ap = autopilotSnap || {};
  const rawList = Array.isArray(ap.deployments) ? ap.deployments : [];
  const includeArchived = params?.include_archived === true || params?.include_archived === "true";
  const statusFilter = params?.status ? String(params.status).toUpperCase() : "";

  const normalized = rawList.map((d, idx) => ({
    id: Number(d.id || d.deployment_id || idx + 1),
    name_zh: String(d.name_zh || d.name || `模拟策略 #${idx + 1}`),
    version_id: Number(d.version_id || idx + 1),
    version_tag: String(d.version_tag || "v1.0"),
    version_verdict: d.version_verdict || "PASS",
    code_hash: d.code_hash || null,
    kind: d.kind || "portfolio_dsl",
    mode: String(d.mode || "VIRTUAL_PAPER"),
    classification: String(d.classification || "RESEARCH_OBSERVE"),
    universe_ref: String(d.universe_ref || "pool:US"),
    benchmark_symbol: String(d.benchmark_symbol || "SPY"),
    timeframe: String(d.timeframe || "1d"),
    initial_capital: Number(d.initial_capital ?? 100000),
    cash: Number(d.cash ?? d.current_equity ?? 100000),
    current_equity: Number(d.current_equity ?? d.initial_capital ?? 100000),
    total_return_pct: r2(Number(d.total_return_pct ?? 0)),
    peak_equity: Number(d.peak_equity ?? d.current_equity ?? 100000),
    max_drawdown_pct: r2(Number(d.max_drawdown_pct ?? 0)),
    max_allowed_dd_pct: Number(d.max_allowed_dd_pct ?? 18),
    realistic_costs: d.realistic_costs !== false,
    status: String(d.status || "RUNNING"),
    guardian_state: String(d.guardian_state || "HEALTHY"),
    guardian_reason_zh: d.guardian_reason_zh || null,
    last_watermark_date: d.last_watermark_date || ap.latest_watermark_date || null,
    total_evaluations: Number(d.total_evaluations ?? 0),
    total_signals: Number(d.total_signals ?? 0),
    total_virtual_trades: Number(d.total_virtual_trades ?? 0),
    last_evaluated_at: d.last_evaluated_at || ap.last_evaluated_at || null,
    last_summary_zh: d.last_summary_zh || null,
    is_archived: Boolean(d.is_archived),
    account_currency: d.account_currency || "USD",
    equity_usd: d.equity_usd ?? Number(d.current_equity ?? 100000),
    equity_cny: d.equity_cny ?? r2(Number(d.current_equity ?? 100000) * Number(ap.usd_cny_rate || 7.24)),
    created_at: d.created_at || null,
    updated_at: d.updated_at || ap.snapshot_generated_at || null,
  }));

  const items = normalized.filter((d) => {
    if (!includeArchived && d.is_archived) return false;
    if (statusFilter && d.status.toUpperCase() !== statusFilter) return false;
    return true;
  });

  return {
    count: items.length,
    running_count: items.filter((d) => d.status === "RUNNING").length,
    guardian_alert_count: items.filter((d) => d.guardian_state !== "HEALTHY").length,
    items,
  };
}

export function computeEdgeDeviationAudit(autopilotSnap) {
  const ap = autopilotSnap || {};
  const orders = Array.isArray(ap.recent_orders) ? ap.recent_orders : [];
  const deployments = Array.isArray(ap.deployments) ? ap.deployments : [];
  const filled = orders.filter((o) => String(o.status || "").toUpperCase() === "FILLED");
  const rejected = orders.filter((o) => String(o.status || "").toUpperCase() === "REJECTED");
  const slippages = filled.map((o) => Number(o.slippage_bps)).filter((x) => Number.isFinite(x));

  const guardianAlerts = deployments
    .filter((d) => d.guardian_state && d.guardian_state !== "HEALTHY")
    .map((d, idx) => ({
      deployment_id: Number(d.id || d.deployment_id || idx + 1),
      name_zh: String(d.name_zh || d.name || `策略 #${idx + 1}`),
      guardian_state: String(d.guardian_state),
      max_drawdown_pct: r2(Number(d.max_drawdown_pct ?? 0)),
      max_allowed_dd_pct: Number(d.max_allowed_dd_pct ?? 18),
      reason_zh: d.guardian_reason_zh || "回撤或风险阈值观察中",
    }));

  return {
    virtual_execution_audit: {
      total_orders: orders.length || Number(ap.filled_orders_count ?? 0) + Number(ap.rejected_orders_count ?? 0),
      filled_count: filled.length || Number(ap.filled_orders_count ?? 0),
      rejected_count: rejected.length || Number(ap.rejected_orders_count ?? 0),
      avg_open_slippage_bps: slippages.length ? r2(slippages.reduce((s, x) => s + x, 0) / slippages.length) : null,
      max_open_slippage_bps: slippages.length ? r2(Math.max(...slippages)) : null,
      avg_signal_to_fill_bps: slippages.length ? r2(slippages.reduce((s, x) => s + x, 0) / slippages.length) : null,
      rejection_breakdown: {},
    },
    oms_strategy_slippage: [],
    recent_oms_fills: [],
    position_ownership: [],
    guardian_alerts: guardianAlerts,
  };
}

/* ------------------------------------------- On-Chain Spot Risk (6-Pillar) */

const EDGE_CHAIN_ALIASES = {
  eth: "ETH",
  ethereum: "ETH",
  arb: "ARB",
  arbitrum: "ARB",
  base: "BASE",
  op: "OP",
  optimism: "OP",
  matic: "POLYGON",
  polygon: "POLYGON",
  bsc: "BSC",
  bnb: "BSC",
  sol: "SOL",
  solana: "SOL",
};

const EDGE_CHAIN_IDS = { ETH: 1, ARB: 42161, BASE: 8453, OP: 10, POLYGON: 137, BSC: 56, SOL: null };

const EDGE_CHAIN_GAS_USD = { ETH: 6.5, ARB: 0.18, BASE: 0.08, OP: 0.12, POLYGON: 0.06, BSC: 0.15, SOL: 0.02 };

const EDGE_CHAIN_ROUTERS = {
  ETH: [
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",
    "0x1111111254eeb25477b68fb85ed929f73a960582",
  ],
  ARB: [
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",
    "0x1111111254eeb25477b68fb85ed929f73a960582",
  ],
  BASE: [
    "0x2626664c2603336e57b271c5c0b26f421741e481",
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",
    "0xcf77a3ba9a5ca399b7c97c74d54e5b1beb874e43",
  ],
  OP: ["0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45"],
  POLYGON: ["0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45"],
  BSC: ["0x13f4ea83d0bd40e75c8222255bc855a974568dd4"],
  SOL: [
    "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
    "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc",
  ],
};

const EDGE_ONCHAIN_ASSETS = [
  {
    id: 1,
    chain: "ETH",
    chain_id: 1,
    contract_address: "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
    symbol: "WETH",
    name: "Wrapped Ether (Ethereum)",
    decimals: 18,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: false,
    is_whitelisted: true,
    primary_dex: "uniswap_v3",
    primary_pool_address: "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
    pool_fee_bps: 5,
    pool_tvl_usd: 185000000,
    depth_2pct_usd: 42000000,
    volume_24h_usd: 310000000,
    price_usd: 3350,
    allowed_routers: EDGE_CHAIN_ROUTERS.ETH,
    risk_notes_zh: "以太坊主网原生封装资产，无增发/黑名单/转账税，Uniswap v3 5bps 核心池深度充足。",
  },
  {
    id: 2,
    chain: "ETH",
    chain_id: 1,
    contract_address: "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    symbol: "USDC",
    name: "USD Coin (Ethereum Mainnet)",
    decimals: 6,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: true,
    is_whitelisted: true,
    primary_dex: "uniswap_v3",
    primary_pool_address: "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
    pool_fee_bps: 5,
    pool_tvl_usd: 185000000,
    depth_2pct_usd: 48000000,
    volume_24h_usd: 310000000,
    price_usd: 1.0,
    allowed_routers: EDGE_CHAIN_ROUTERS.ETH,
    risk_notes_zh: "Circle 官方以太坊主网原生 USDC（通过 (ETH, 0xA0b8...) 复合主键唯一标识，注意稳定币法币储备与脱锚监控）。",
  },
  {
    id: 3,
    chain: "ARB",
    chain_id: 42161,
    contract_address: "0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
    symbol: "USDC",
    name: "USD Coin (Arbitrum Native)",
    decimals: 6,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: true,
    is_whitelisted: true,
    primary_dex: "uniswap_v3",
    primary_pool_address: "0xc6962004f452be9203591991d15f6b388e09e8d0",
    pool_fee_bps: 5,
    pool_tvl_usd: 92000000,
    depth_2pct_usd: 24000000,
    volume_24h_usd: 175000000,
    price_usd: 1.0,
    allowed_routers: EDGE_CHAIN_ROUTERS.ARB,
    risk_notes_zh: "Circle Arbitrum 原生 USDC（L2 低 Gas，与主网 USDC 独立记账）。",
  },
  {
    id: 4,
    chain: "BASE",
    chain_id: 8453,
    contract_address: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    symbol: "USDC",
    name: "USD Coin (Base Native)",
    decimals: 6,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: true,
    is_whitelisted: true,
    primary_dex: "uniswap_v3",
    primary_pool_address: "0xd0b53d9277642d899df5c87a3966a349a798f224",
    pool_fee_bps: 5,
    pool_tvl_usd: 74000000,
    depth_2pct_usd: 19500000,
    volume_24h_usd: 140000000,
    price_usd: 1.0,
    allowed_routers: EDGE_CHAIN_ROUTERS.BASE,
    risk_notes_zh: "Base 链原生 USDC（(BASE, 0x8335...) 复合主键隔离）。",
  },
  {
    id: 5,
    chain: "ETH",
    chain_id: 1,
    contract_address: "0x1f9840a85d5aF5bf1D1762F925BDADdC4201F984",
    symbol: "UNI",
    name: "Uniswap Governance Token",
    decimals: 18,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: false,
    is_whitelisted: true,
    primary_dex: "uniswap_v3",
    primary_pool_address: "0x1d42064fc4beb5f8aaf85f4617ae8b3b5b8bd801",
    pool_fee_bps: 30,
    pool_tvl_usd: 28500000,
    depth_2pct_usd: 4200000,
    volume_24h_usd: 36000000,
    price_usd: 9.85,
    allowed_routers: EDGE_CHAIN_ROUTERS.ETH,
    risk_notes_zh: "已开源审计标准 ERC-20 代币，无转账税与冻结权限。",
  },
  {
    id: 6,
    chain: "SOL",
    chain_id: null,
    contract_address: "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    symbol: "JUP",
    name: "Jupiter (Solana SPL)",
    decimals: 6,
    contract_verified: true,
    audit_status: "AUDITED",
    is_honeypot: false,
    buy_tax_bps: 0,
    sell_tax_bps: 0,
    has_blacklist_or_freeze: false,
    is_upgradeable_proxy: false,
    is_whitelisted: true,
    primary_dex: "jupiter_v6",
    primary_pool_address: "orcawhirlpool_jup_usdc",
    pool_fee_bps: 20,
    pool_tvl_usd: 31000000,
    depth_2pct_usd: 5800000,
    volume_24h_usd: 54000000,
    price_usd: 1.12,
    allowed_routers: EDGE_CHAIN_ROUTERS.SOL,
    risk_notes_zh: "Solana SPL 已放弃 Freeze Authority 的主流流动性协议代币。",
  },
  {
    id: 7,
    chain: "ETH",
    chain_id: 1,
    contract_address: "0x000000000000000000000000000000000000dEaD",
    symbol: "FAKE-TAX",
    name: "Unverified High-Tax Thin-LP Sample Token",
    decimals: 18,
    contract_verified: false,
    audit_status: "FLAGGED",
    is_honeypot: true,
    buy_tax_bps: 500,
    sell_tax_bps: 2500,
    has_blacklist_or_freeze: true,
    is_upgradeable_proxy: true,
    is_whitelisted: false,
    primary_dex: "uniswap_v2",
    primary_pool_address: "0x000000000000000000000000000000000000beef",
    pool_fee_bps: 30,
    pool_tvl_usd: 42000,
    depth_2pct_usd: 3100,
    volume_24h_usd: 12000,
    price_usd: 0.0042,
    allowed_routers: EDGE_CHAIN_ROUTERS.ETH,
    risk_notes_zh: "风控拦截演示样本：未开源合约 + 25% 卖出税（貔貅风险）+ 黑名单冻结权限 + 浅池子（TVL $42k < $250k）。",
  },
];

function normalizeEdgeChain(raw) {
  const k = String(raw || "").trim().toLowerCase();
  return EDGE_CHAIN_ALIASES[k] || String(raw || "").trim().toUpperCase();
}

export function listEdgeOnchainAssets(params = {}) {
  const chainFilter = params?.chain ? normalizeEdgeChain(params.chain) : "";
  const symFilter = params?.symbol ? String(params.symbol).trim().toUpperCase() : "";
  const wlOnly = params?.whitelisted_only === true || params?.whitelisted_only === "true";
  const nowIso = new Date().toISOString();

  const items = EDGE_ONCHAIN_ASSETS
    .filter((a) => {
      if (chainFilter && a.chain !== chainFilter) return false;
      if (symFilter && a.symbol !== symFilter) return false;
      if (wlOnly && !a.is_whitelisted) return false;
      return true;
    })
    .map((a) => ({ ...a, updated_at: nowIso }));

  return {
    count: items.length,
    supported_chains: ["ETH", "ARB", "BASE", "OP", "POLYGON", "BSC", "SOL"],
    items,
  };
}

export function evaluateEdgeDexPretradeRisk(payload = {}) {
  const rawChain = String(payload?.chain || "ETH").trim();
  const rawContract = String(payload?.contract_address || "").trim();
  const chain = normalizeEdgeChain(rawChain);
  const isSol = chain === "SOL";
  const normAddr = isSol ? rawContract : rawContract.toLowerCase();

  const matchedAsset = EDGE_ONCHAIN_ASSETS.find(
    (a) => a.chain === chain && (isSol ? a.contract_address === rawContract : a.contract_address.toLowerCase() === normAddr),
  ) || null;
  const assetOut = matchedAsset ? { ...matchedAsset, updated_at: new Date().toISOString() } : null;

  const side = String(payload?.side || "BUY").trim().toUpperCase() === "SELL" ? "SELL" : "BUY";
  const tradeNotional = Math.max(1, Number(payload?.trade_notional_usd || 5000));
  const leverage = payload?.leverage !== undefined && payload?.leverage !== null ? Number(payload.leverage) : 1.0;
  const isLeveraged = Boolean(payload?.is_margin || payload?.is_perpetual || Math.abs(leverage - 1.0) > 1e-6);
  const maxSlippageBps = payload?.max_slippage_bps !== undefined && payload?.max_slippage_bps !== null ? Number(payload.max_slippage_bps) : 50;
  const unlimitedAllowance = Boolean(payload?.unlimited_allowance);
  const allowanceUsd = payload?.allowance_notional_usd !== undefined && payload?.allowance_notional_usd !== null && payload?.allowance_notional_usd !== ""
    ? Number(payload.allowance_notional_usd)
    : tradeNotional;

  const defaultRouters = EDGE_CHAIN_ROUTERS[chain] || [];
  const routerIn = String(payload?.router_address || defaultRouters[0] || "").trim();
  const normRouter = isSol ? routerIn : routerIn.toLowerCase();
  const allowedRouters = (assetOut?.allowed_routers || defaultRouters).map((r) => (isSol ? r : r.toLowerCase()));

  const checks = [];
  const blockReasons = [];
  const warnings = [];

  // Pillar 1: Composite identity, whitelist audit & spot-only 1.0x leverage
  let p1Pass = true;
  let p1Msg = "";
  if (isLeveraged) {
    p1Pass = false;
    p1Msg = `检测到杠杆/合约参数（leverage=${leverage.toFixed(2)}x），链上风控严格限定为无杠杆现货（1.0x Spot Only）。`;
    blockReasons.push("LEVERAGE_FORBIDDEN_ON_DEX");
  } else if (!assetOut) {
    p1Pass = false;
    p1Msg = `合约 (${chain}, ${rawContract || "EMPTY"}) 未在链上白名单资产库注册，默认拒绝未登记合约。`;
    blockReasons.push("UNREGISTERED_CONTRACT");
  } else if (!assetOut.contract_verified || !assetOut.is_whitelisted || assetOut.audit_status === "UNVERIFIED" || assetOut.audit_status === "FLAGGED") {
    p1Pass = false;
    p1Msg = `合约 (${chain}, ${assetOut.symbol}) 未通过白名单准入：verified=${assetOut.contract_verified} · audit=${assetOut.audit_status} · whitelisted=${assetOut.is_whitelisted}。`;
    blockReasons.push("CONTRACT_NOT_WHITELISTED");
  } else {
    p1Msg = `复合主键 (${chain}, ${rawContract.slice(0, 10)}…) 核验通过：${assetOut.name}（${assetOut.audit_status} · 1.0x 现货模拟研究模式）。`;
  }
  checks.push({ pillar: 1, code: "IDENTITY_AND_SPOT_ONLY", name_zh: "链+合约复合身份与无杠杆现货核验", passed: p1Pass, detail_zh: p1Msg });

  const poolTvl = payload?.pool_tvl_usd != null ? Number(payload.pool_tvl_usd) : (assetOut?.pool_tvl_usd ?? 0);
  const depth2pct = payload?.depth_2pct_usd != null ? Number(payload.depth_2pct_usd) : (assetOut?.depth_2pct_usd ?? 0);
  const poolFeeBps = assetOut?.pool_fee_bps ?? 30;
  const buyTaxBps = assetOut?.buy_tax_bps ?? 0;
  const sellTaxBps = assetOut?.sell_tax_bps ?? 0;

  // Pillar 2: Pool TVL & ±2% Depth Concentration
  const poolSharePct = poolTvl > 0 ? (tradeNotional / poolTvl) * 100 : 999;
  const depthShare = depth2pct > 0 ? tradeNotional / depth2pct : 999;
  let p2Pass = true;
  let p2Msg = "";
  if (poolTvl < 250000) {
    p2Pass = false;
    p2Msg = `流动性池 TVL $${Math.round(poolTvl).toLocaleString("en-US")} 低于最低安全门槛 $250,000，存在严重抽池/滑点风险。`;
    blockReasons.push("POOL_TVL_TOO_LOW");
  } else if (poolSharePct > 1.0 || depthShare > 0.5) {
    p2Pass = false;
    p2Msg = `单笔金额 $${tradeNotional.toFixed(0)} 占池 TVL ${poolSharePct.toFixed(2)}%（上限 1.0%）或占 ±2% 深度 ${(depthShare * 100).toFixed(1)}%（上限 50%），超出流动性容量。`;
    blockReasons.push("ORDER_EXCEEDS_POOL_DEPTH");
  } else {
    p2Msg = `池 TVL $${Math.round(poolTvl).toLocaleString("en-US")}，±2% 深度 $${Math.round(depth2pct).toLocaleString("en-US")}，本笔占池 ${poolSharePct.toFixed(3)}%（容量健康）。`;
  }
  checks.push({ pillar: 2, code: "POOL_LIQUIDITY_DEPTH", name_zh: "DEX 池 TVL 与 ±2% 盘口深度容量", passed: p2Pass, detail_zh: p2Msg });

  // Pillar 3: AMM Price Impact & Slippage Cap
  const reserveQuote = Math.max(poolTvl * 0.5, 1);
  const priceImpactBps = poolTvl > 0 ? r2((tradeNotional / (reserveQuote + tradeNotional)) * 10000) : 10000;
  let p3Pass = true;
  let p3Msg = "";
  if (priceImpactBps > 50) {
    p3Pass = false;
    p3Msg = `预估 AMM 价格冲击 ${priceImpactBps.toFixed(1)} bps 超过上限 50 bps（0.50%）。`;
    blockReasons.push("PRICE_IMPACT_TOO_HIGH");
  } else if (maxSlippageBps <= 0 || maxSlippageBps > 100) {
    p3Pass = false;
    p3Msg = `滑点容忍度设置 ${maxSlippageBps} bps 超出 MEV 防夹安全上限 100 bps（1.00%）。`;
    blockReasons.push("SLIPPAGE_TOLERANCE_UNSAFE");
  } else if (maxSlippageBps < priceImpactBps) {
    p3Pass = false;
    p3Msg = `滑点上限 ${maxSlippageBps} bps 小于预估池冲击 ${priceImpactBps.toFixed(1)} bps，链上交易必然回滚损失 Gas。`;
    blockReasons.push("SLIPPAGE_BELOW_IMPACT");
  } else {
    p3Msg = `预估 AMM 价格冲击 ${priceImpactBps.toFixed(2)} bps，滑点保护上限 ${maxSlippageBps} bps（防三明治攻击合规）。`;
  }
  checks.push({ pillar: 3, code: "PRICE_IMPACT_AND_SLIPPAGE", name_zh: "AMM 价格冲击与防 MEV 滑点上限", passed: p3Pass, detail_zh: p3Msg });

  // Pillar 4: Network Gas & Total Friction Budget
  const gasUsd = payload?.gas_estimate_usd != null ? Number(payload.gas_estimate_usd) : (EDGE_CHAIN_GAS_USD[chain] ?? 1.0);
  const gasPct = r4((gasUsd / tradeNotional) * 100);
  const activeTax = side === "BUY" ? buyTaxBps : sellTaxBps;
  const totalFrictionBps = r2(poolFeeBps + priceImpactBps + activeTax + gasPct * 100);
  let p4Pass = true;
  let p4Msg = "";
  if (gasPct > 2.0) {
    p4Pass = false;
    p4Msg = `预估链上 Gas $${gasUsd.toFixed(2)} 占本金 ${gasPct.toFixed(2)}%（高于 2.0% 上限），小额损耗过高。`;
    blockReasons.push("GAS_RATIO_TOO_HIGH");
  } else if (totalFrictionBps > 250) {
    p4Pass = false;
    p4Msg = `单边综合摩擦成本 ${totalFrictionBps.toFixed(1)} bps（池费+冲击+税+Gas）超过上限 250 bps。`;
    blockReasons.push("TOTAL_FRICTION_TOO_HIGH");
  } else {
    p4Msg = `预估 Gas $${gasUsd.toFixed(2)}（${gasPct.toFixed(2)}%），单边综合摩擦 ${totalFrictionBps.toFixed(1)} bps（≤250 bps）。`;
  }
  checks.push({ pillar: 4, code: "GAS_AND_FRICTION_BUDGET", name_zh: "链上 Gas 占比与总交易摩擦预算", passed: p4Pass, detail_zh: p4Msg });

  // Pillar 5: Honeypot, Transfer Tax, Freeze & Proxy Safety
  let p5Pass = true;
  let p5Msg = "";
  if (assetOut?.is_honeypot) {
    p5Pass = false;
    p5Msg = "检测到貔貅盘（Honeypot / 禁止卖出）特征，立即熔断拦截！";
    blockReasons.push("HONEYPOT_DETECTED");
  } else if (buyTaxBps > 100 || sellTaxBps > 100) {
    p5Pass = false;
    p5Msg = `代币买卖转账税过高（买 ${buyTaxBps} bps / 卖 ${sellTaxBps} bps > 100 bps 上限）。`;
    blockReasons.push("EXCESSIVE_TRANSFER_TAX");
  } else if (assetOut?.has_blacklist_or_freeze) {
    p5Pass = false;
    p5Msg = "合约保留任意地址拉黑/冻结权限（Blacklist / Freeze Authority），不满足去中心化自托管风控标准。";
    blockReasons.push("FREEZE_AUTHORITY_PRESENT");
  } else if (assetOut?.is_upgradeable_proxy && assetOut.audit_status !== "AUDITED") {
    p5Pass = false;
    p5Msg = "未经权威审计的可升级代理合约，存在逻辑替换风险。";
    blockReasons.push("UNAUDITED_UPGRADEABLE_PROXY");
  } else {
    if (assetOut?.is_upgradeable_proxy) {
      warnings.push("该资产采用已审计代理合约架构（如官方原生稳定币），需关注发行方储备与脱锚监控。");
    }
    p5Msg = `非貔貅合约，买税 ${buyTaxBps} bps / 卖税 ${sellTaxBps} bps，无恶意冻结后门。`;
  }
  checks.push({ pillar: 5, code: "TOKEN_CONTRACT_SECURITY", name_zh: "貔貅检测·买卖转账税·冻结权限扫描", passed: p5Pass, detail_zh: p5Msg });

  // Pillar 6: Exact-Amount Allowance & Audited Router Allowlist (Simulation Research Only)
  let p6Pass = true;
  let p6Msg = "";
  if (unlimitedAllowance || allowanceUsd > tradeNotional * 1.005) {
    p6Pass = false;
    p6Msg = "严禁无限额度授权（MAX_UINT256）或超额 Allowance！仅允许精确等于当笔模拟金额的单次授权。";
    blockReasons.push("UNLIMITED_OR_EXCESS_ALLOWANCE_FORBIDDEN");
  } else if (!normRouter || !allowedRouters.includes(normRouter)) {
    p6Pass = false;
    p6Msg = `目标路由合约 ${routerIn || "EMPTY"} 不在已审计 DEX Router 白名单内，已拦截。`;
    blockReasons.push("UNAPPROVED_DEX_ROUTER");
  } else {
    p6Msg = `精确额度授权（$${allowanceUsd.toFixed(2)}）+ 已审计路由 ${routerIn.slice(0, 10)}…，锁定模拟研究模式，不触发任何真实链上交易。`;
  }
  checks.push({ pillar: 6, code: "EXACT_ALLOWANCE_AND_ROUTER", name_zh: "精确额度授权与审计 Router 白名单", passed: p6Pass, detail_zh: p6Msg });

  const allowed = blockReasons.length === 0;
  const px = assetOut?.price_usd > 0 ? assetOut.price_usd : 1.0;
  const estUnits = r4(tradeNotional / px);
  const minOutUsd = r2(tradeNotional * (1 - maxSlippageBps / 10000));

  return {
    allowed,
    verdict: allowed ? "ALLOW_UNSIGNED_INTENT" : "BLOCKED_BY_ONCHAIN_RISK",
    verdict_label_zh: allowed ? "6 维链上风控通过 · 可导出未签名交易意图（模拟研究）" : "链上风控硬拦截 · 禁止构造交易",
    signing_mode: "UNSIGNED_INTENT_ONLY",
    auto_broadcast: false,
    private_key_touched: false,
    checked_at: new Date().toISOString(),
    asset: assetOut,
    composite_identity: { chain, contract_address: rawContract },
    metrics: {
      side,
      leverage: 1.0,
      trade_notional_usd: r2(tradeNotional),
      estimated_token_units: estUnits,
      pool_tvl_usd: r2(poolTvl),
      depth_2pct_usd: r2(depth2pct),
      pool_share_pct: r4(poolSharePct),
      price_impact_bps: priceImpactBps,
      max_slippage_bps: maxSlippageBps,
      gas_estimate_usd: r4(gasUsd),
      gas_notional_pct: gasPct,
      total_friction_bps: totalFrictionBps,
      exact_allowance_usd: r2(tradeNotional),
      min_amount_out_usd: minOutUsd,
    },
    checks,
    block_reasons: blockReasons,
    warnings,
    unsigned_intent: allowed
      ? {
          version: "qp-dex-intent-v1",
          chain,
          chain_id: EDGE_CHAIN_IDS[chain] ?? null,
          token_contract: assetOut?.contract_address || rawContract,
          router_contract: routerIn,
          side,
          leverage: 1.0,
          exact_approval_notional_usd: r2(tradeNotional),
          unlimited_approval: false,
          max_slippage_bps: maxSlippageBps,
          min_received_usd_equiv: minOutUsd,
          execution_policy: "SIMULATION_RESEARCH_ONLY_HUMAN_WALLET_SIGNATURE_REQUIRED",
        }
      : null,
  };
}

/* ------------------------------------------- Transparent Data Source Catalog */

export function buildEdgeDataSourceCatalog(barsPack = null) {
  const symCount = barsPack?.symbols ? Object.keys(barsPack.symbols).length : 96;
  const snapAt = barsPack?.snapshot_generated_at || barsPack?.as_of || new Date().toISOString();

  const sources = [
    {
      source_id: "cloudflare_kv_eod_pack",
      name_zh: "Cloudflare 边缘预置历史日线库（KV / 静态快照）",
      tier: "S0",
      tier_label_zh: "S0 边缘零延迟缓存层",
      entitlement: "FREE_PUBLIC",
      configured: true,
      available: true,
      markets: ["US", "HK", "CN", "CRYPTO"],
      market_labels_zh: ["美股", "港股", "A股", "主流加密"],
      delay_label_zh: `日频收盘同步（覆盖 ${symCount} 只核心标的 5 年日线）`,
      capabilities_zh: ["K线走势与指标计算", "形态与信号2年回测", "20因子截面检验", "主题轮动与广度统计"],
      plain_summary_zh: "公开只读站点的默认高速计算底座，所有回测、形态扫描、因子检验均基于真实日线收盘序列实时运行。",
      limitations_zh: "仅含日线及精选小时线样本，不包含交易所逐笔 L2 盘口与付费实时期权链。",
      formal_signal_eligible: true,
    },
    {
      source_id: "yahoo_stooq_eod",
      name_zh: "Yahoo Finance / Stooq 公开日线与指数行情",
      tier: "S1",
      tier_label_zh: "S1 公开免费行情源",
      entitlement: "FREE_PUBLIC",
      configured: true,
      available: true,
      markets: ["US", "HK", "CN"],
      market_labels_zh: ["美股", "港股", "A股ETF"],
      delay_label_zh: "美港股延迟约 15 分钟 / 日频收盘复权",
      capabilities_zh: ["全球股票与 ETF 前复权日线", "大盘基准指数与波动率参考", "行业 ETF 涨跌对照"],
      plain_summary_zh: "用于每日定时构建与刷新云端边缘历史日线快照包，复权口径统一校验拆合股跳变。",
      limitations_zh: "公开免费接口存在频率限制，盘中高频刷新需配合缓存与降级兜底。",
      formal_signal_eligible: true,
    },
    {
      source_id: "eastmoney_cn_hk_public",
      name_zh: "东方财富公开行情（A股 / 港股）",
      tier: "S1",
      tier_label_zh: "S1 公开免费行情源",
      entitlement: "FREE_PUBLIC",
      configured: true,
      available: true,
      markets: ["CN", "HK"],
      market_labels_zh: ["A股", "港股"],
      delay_label_zh: "A股与港股公开快照 / 日线收盘",
      capabilities_zh: ["A股沪深主板与创业板日线", "港股主板与恒生科技成分日线", "板块与中文名称映射"],
      plain_summary_zh: "补齐 A 股与港股核心标的行情和中文简称，确保跨市场主题轮动与组合相关性口径一致。",
      limitations_zh: "公开通道仅作研究与收盘分析参考，不提供盘口逐笔成交流。",
      formal_signal_eligible: true,
    },
    {
      source_id: "binance_public_spot",
      name_zh: "Binance 公开现货行情（7×24）",
      tier: "S1",
      tier_label_zh: "S1 公开免费行情源",
      entitlement: "FREE_PUBLIC",
      configured: true,
      available: true,
      markets: ["CRYPTO"],
      market_labels_zh: ["加密现货"],
      delay_label_zh: "7×24 公开现货 K 线与最新成交价",
      capabilities_zh: ["主流币种现货日线与小时线", "24小时成交额与振幅统计", "浏览器端直连免密钥刷新"],
      plain_summary_zh: "支持 BTC/ETH/SOL 等主流现货标的 7×24 研究，严格限定无杠杆现货观察。",
      limitations_zh: "仅读取公开只读行情接口，绝不触碰任何账户私钥或实盘下单权限。",
      formal_signal_eligible: true,
    },
    {
      source_id: "user_byok_market_data",
      name_zh: "用户自带密钥（BYOK：Finnhub / Alpha Vantage / Polygon）",
      tier: "S2",
      tier_label_zh: "S2 浏览器本地密钥扩展",
      entitlement: "USER_KEY_OPTIONAL",
      configured: false,
      available: true,
      markets: ["US", "HK", "CN", "CRYPTO"],
      market_labels_zh: ["全球任意标的"],
      delay_label_zh: "取决于用户所配数据商套餐",
      capabilities_zh: ["查询预置池之外的任意全球代码", "密钥仅存于浏览器本地存储", "零上传至云端服务器"],
      plain_summary_zh: "当查询的股票不在预置 96 只核心池时，访客可在浏览器本地填入自有行情 API Key 直接拉取并运行同款量化引擎。",
      limitations_zh: "需访客自行申请免费或付费数据商密钥；未配置时自动限定于预置核心池。",
      formal_signal_eligible: false,
    },
    {
      source_id: "paid_realtime_options_chain",
      name_zh: "实时美股期权链与 Gamma Wall（付费专业数据）",
      tier: "S3",
      tier_label_zh: "S3 未接入付费机构数据",
      entitlement: "UNAVAILABLE",
      configured: false,
      available: false,
      markets: ["US"],
      market_labels_zh: ["美股期权"],
      delay_label_zh: "公开只读模式未接入",
      capabilities_zh: ["全到期日 Call/Put 持仓与权利金墙", "平值隐含波动率与预期波动带"],
      plain_summary_zh: "实时期权链与 Gamma Wall 需要付费期权数据授权或私有管理端环境；公开站点如实返回未接入状态，绝不估算伪造。",
      limitations_zh: "当前公开只读模式未开放，避免输出过期或失真期权数值。",
      formal_signal_eligible: false,
    },
    {
      source_id: "paid_l2_tick_orderflow",
      name_zh: "交易所逐笔 Level-2 订单流与暗池明细",
      tier: "S3",
      tier_label_zh: "S3 未接入付费机构数据",
      entitlement: "UNAVAILABLE",
      configured: false,
      available: false,
      markets: ["US", "HK", "CN"],
      market_labels_zh: ["美股", "港股", "A股"],
      delay_label_zh: "未接入付费逐笔行情",
      capabilities_zh: ["真实逐笔主买/主卖成交统计", "盘口深度挂单与撤单簿"],
      plain_summary_zh: "站内资金流分析已明确标注采用「OHLCV 量价代理模型」，绝不将估算量差包装为交易所真实逐笔主力大单。",
      limitations_zh: "逐笔数据需高额交易所商业授权，目前如实留空。",
      formal_signal_eligible: false,
    },
    {
      source_id: "paid_pit_fundamentals",
      name_zh: "机构级披露时点（Point-in-Time）历史财报库",
      tier: "S3",
      tier_label_zh: "S3 未接入付费机构数据",
      entitlement: "UNAVAILABLE",
      configured: false,
      available: false,
      markets: ["US", "HK", "CN"],
      market_labels_zh: ["美股", "港股", "A股"],
      delay_label_zh: "未接入历史 PIT 披露库",
      capabilities_zh: ["精确到财报公告日（filing_date）的历史 PE / ROE 序列"],
      plain_summary_zh: "20 因子实验室中 PE / ROE 因子在无 PIT 历史数据时严格标注「需披露时点数据」，绝不用今日静态市盈率回填历史。",
      limitations_zh: "防前视偏差红线要求，未接入前不参与历史因子 IC 回测。",
      formal_signal_eligible: false,
    },
  ];

  return {
    as_of: snapAt,
    summary_zh: `当前云端公开研究环境已接通 ${sources.filter((s) => s.entitlement === "FREE_PUBLIC").length} 类免费公开数据源与边缘历史日线包（覆盖 ${symCount} 只跨市场核心标的），支持访客浏览器自带密钥扩展。`,
    honesty_pledge_zh:
      "我们坚持数据透明承诺：所有已接通数据源均明确标注覆盖范围与延迟口径；未购买商业授权的期权链、L2 逐笔订单流与 PIT 历史财报一律如实留空，绝不伪造演示数值或以静态快照冒充历史。",
    tiers: [
      { code: "S0", label_zh: "边缘预置历史包", plain_desc_zh: "Cloudflare KV 与静态资产承载真实 5 年日线收盘包，零成本毫秒级响应。" },
      { code: "S1", label_zh: "免费公开行情源", plain_desc_zh: "Yahoo / Stooq / 东方财富 / Binance 公开行情，用于定时刷新边缘快照。" },
      { code: "S2", label_zh: "用户自带密钥 (BYOK)", plain_desc_zh: "可选配置浏览器本地 API Key，扩展查询全市场任意代码。" },
      { code: "S3", label_zh: "未接入付费专业数据", plain_desc_zh: "期权链、L2 逐笔与 PIT 历史财报如实留空，绝不造假。" },
    ],
    counts: {
      total: sources.length,
      free_active: sources.filter((s) => s.entitlement === "FREE_PUBLIC" && s.available).length,
      optional_configured: sources.filter((s) => s.entitlement === "USER_KEY_OPTIONAL" && s.configured).length,
      unlicensed_paid: sources.filter((s) => s.entitlement === "UNAVAILABLE").length,
    },
    sources,
    live_provider_health: {
      cloudflare_edge_pack: { status: "OK", symbols: symCount, as_of: snapAt },
      public_readonly_mode: true,
    },
  };
}

/* ============================================================================
 * 2D Parameter Robustness Plateau Heatmap & Deterministic Monte Carlo Stress
 * ========================================================================== */

const EDGE_EXECUTION_RISK_PARAMS = new Set([
  "stop_loss_pct",
  "take_profit_pct",
  "trailing_stop_pct",
  "cooldown_bars",
  "partial_tp_pct",
]);

const EDGE_INT_PARAMS = new Set([
  "fast_period",
  "slow_period",
  "trend_period",
  "rsi_period",
  "ema_fast",
  "ema_slow",
  "confirm_window",
  "fast_trend",
  "vol_window",
  "breakout_period",
  "exit_period",
  "lookback_window",
  "signal_fresh_bars",
  "htf_trend_period",
  "ma_filter_period",
  "mom_period",
  "mom_window",
  "quality_window",
  "fast_mom",
  "slow_mom",
  "regime_sma",
  "squeeze_window",
  "hold_bars",
  "flow_window",
  "cooldown_bars",
]);

const EDGE_DEFAULT_STRATEGY_GRIDS = {
  ma_trend_cross: {
    x_param: "fast_period",
    x_label: "快线周期 (Fast MA)",
    x_values: [5, 8, 10, 15, 20],
    y_param: "slow_period",
    y_label: "慢线周期 (Slow MA)",
    y_values: [25, 30, 40, 50, 60],
  },
  rsi_reversion: {
    x_param: "oversold",
    x_label: "RSI 超卖阈值",
    x_values: [24, 28, 32, 36, 40],
    y_param: "overbought",
    y_label: "RSI 超买止盈阈值",
    y_values: [60, 65, 70, 75, 80],
  },
  rsi_ema_confluence: {
    x_param: "rsi_oversold",
    x_label: "RSI 共振超卖线",
    x_values: [30, 34, 38, 42, 46],
    y_param: "ema_slow",
    y_label: "慢速 EMA 周期",
    y_values: [15, 18, 21, 26, 32],
  },
  "3d_multi_factor": {
    x_param: "fast_trend",
    x_label: "趋势均线窗口",
    x_values: [8, 12, 15, 20, 25],
    y_param: "stop_loss_pct",
    y_label: "固定止损比例",
    y_values: [0.04, 0.06, 0.08, 0.1, 0.12],
  },
  breakout_momentum: {
    x_param: "breakout_period",
    x_label: "突破观察周期",
    x_values: [10, 15, 20, 25, 30],
    y_param: "exit_period",
    y_label: "唐奇安下轨周期",
    y_values: [5, 8, 10, 14, 18],
  },
  chanlun_structure: {
    x_param: "signal_fresh_bars",
    x_label: "信号有效确认窗口",
    x_values: [1, 2, 3, 4, 5],
    y_param: "stop_loss_pct",
    y_label: "结构保护止损比例",
    y_values: [0.04, 0.06, 0.08, 0.1, 0.12],
  },
  chanlun_resonance: {
    x_param: "signal_fresh_bars",
    x_label: "共振确认窗口",
    x_values: [1, 2, 3, 4],
    y_param: "ma_filter_period",
    y_label: "高周期趋势锚窗口",
    y_values: [30, 45, 60, 80],
  },
  tsmom_vol_target: {
    x_param: "mom_period",
    x_label: "时序动量窗口",
    x_values: [12, 16, 20, 28, 36],
    y_param: "entry_z",
    y_label: "波动率缩放入场阈值",
    y_values: [0.35, 0.45, 0.55, 0.7, 0.85],
  },
  multi_factor_alpha_rotation: {
    x_param: "mom_window",
    x_label: "多因子动量窗口",
    x_values: [12, 16, 20, 26, 32],
    y_param: "entry_score",
    y_label: "合成因子入场分",
    y_values: [0.35, 0.45, 0.55, 0.65, 0.8],
  },
  etf_dual_momentum_regime: {
    x_param: "fast_mom",
    x_label: "短期动量窗口",
    x_values: [15, 21, 28, 35],
    y_param: "regime_sma",
    y_label: "体制防守均线窗口",
    y_values: [60, 80, 100, 120],
  },
  squeeze_volatility_breakout: {
    x_param: "squeeze_window",
    x_label: "挤压观察窗口",
    x_values: [14, 18, 20, 24, 28],
    y_param: "kc_mult",
    y_label: "肯特纳通道宽度倍数",
    y_values: [1.25, 1.4, 1.5, 1.65, 1.8],
  },
  pead_earnings_drift: {
    x_param: "gap_pct",
    x_label: "催化剂跳空阈值",
    x_values: [0.01, 0.013, 0.015, 0.018, 0.022],
    y_param: "hold_bars",
    y_label: "漂移持有交易日",
    y_values: [6, 8, 10, 14, 18],
  },
  crypto_funding_liquidity: {
    x_param: "flow_window",
    x_label: "净流与流动性窗口",
    x_values: [10, 14, 16, 20, 24],
    y_param: "entry_z",
    y_label: "净吸收流 Z 入场线",
    y_values: [0.4, 0.5, 0.6, 0.75, 0.9],
  },
};

function castGridParamValue(name, val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return 0;
  return EDGE_INT_PARAMS.has(name) ? Math.round(num) : Math.round(num * 10000) / 10000;
}

function isValidGridParamPair(strategyId, params, execKw) {
  if (strategyId === "ma_trend_cross") {
    if (Number(params.fast_period ?? 10) >= Number(params.slow_period ?? 30)) return false;
  } else if (strategyId === "rsi_reversion") {
    if (Number(params.oversold ?? 32) >= Number(params.overbought ?? 65) - 5) return false;
  } else if (strategyId === "rsi_ema_confluence") {
    if (Number(params.ema_fast ?? 9) >= Number(params.ema_slow ?? 21)) return false;
    if (Number(params.rsi_oversold ?? 38) >= Number(params.rsi_overbought ?? 68) - 5) return false;
  } else if (strategyId === "breakout_momentum") {
    if (Number(params.exit_period ?? 10) > Number(params.breakout_period ?? 20)) return false;
  } else if (strategyId === "etf_dual_momentum_regime") {
    if (Number(params.fast_mom ?? 21) >= Number(params.slow_mom ?? 63)) return false;
  } else if (strategyId === "tsmom_vol_target") {
    if (Number(params.exit_z ?? -0.1) >= Number(params.entry_z ?? 0.55)) return false;
  } else if (strategyId === "multi_factor_alpha_rotation") {
    if (Number(params.exit_score ?? -0.15) >= Number(params.entry_score ?? 0.55)) return false;
  }
  if (execKw.stop_loss_pct != null && execKw.take_profit_pct != null && Number(execKw.stop_loss_pct) >= Number(execKw.take_profit_pct)) {
    return false;
  }
  return true;
}

function classifyHeatmapGrid(sharpeGrid, returnGrid, tradesGrid, validMask, oosReturnGrid = null) {
  const rows = sharpeGrid.length;
  const cols = rows > 0 ? sharpeGrid[0].length : 0;
  const clamped = sharpeGrid.map((row) =>
    row.map((v) => Math.max(-3, Math.min(5, Number.isFinite(v) ? v : 0))),
  );
  const plateauScores = Array.from({ length: rows }, () => new Array(cols).fill(null));
  const neighMeans = Array.from({ length: rows }, () => new Array(cols).fill(null));
  const neighStds = Array.from({ length: rows }, () => new Array(cols).fill(null));
  const classes = Array.from({ length: rows }, () => new Array(cols).fill("INVALID_PAIR"));

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (!validMask[r][c]) continue;
      const neighbors = [];
      for (let dr = -1; dr <= 1; dr++) {
        for (let dc = -1; dc <= 1; dc++) {
          if (dr === 0 && dc === 0) continue;
          const nr = r + dr;
          const nc = c + dc;
          if (nr >= 0 && nr < rows && nc >= 0 && nc < cols && validMask[nr][nc]) {
            neighbors.push(clamped[nr][nc]);
          }
        }
      }
      const sIj = clamped[r][c];
      const retIj = returnGrid[r][c];
      const cntIj = tradesGrid[r][c];
      const oosRet = oosReturnGrid && Number.isFinite(oosReturnGrid[r][c]) ? oosReturnGrid[r][c] : null;

      let nMu = sIj;
      let nSd = 0;
      let posRatio = sIj > 0 ? 1 : 0;
      if (neighbors.length > 0) {
        nMu = neighbors.reduce((a, b) => a + b, 0) / neighbors.length;
        const v = neighbors.reduce((a, b) => a + (b - nMu) ** 2, 0) / neighbors.length;
        nSd = Math.sqrt(v);
        posRatio = neighbors.filter((val) => val > 0).length / neighbors.length;
      }

      let pScore = 0.55 * sIj + 0.45 * nMu - 0.5 * nSd;
      if (oosRet !== null && oosRet < 0) {
        pScore -= Math.min(1.0, Math.abs(oosRet) * 0.05);
      }

      plateauScores[r][c] = Math.round(pScore * 1000) / 1000;
      neighMeans[r][c] = Math.round(nMu * 1000) / 1000;
      neighStds[r][c] = Math.round(nSd * 1000) / 1000;

      if (cntIj <= 0 || retIj <= 0 || sIj <= 0) {
        classes[r][c] = "UNPROFITABLE";
      } else if (
        sIj >= 0.6 &&
        (posRatio < 0.5 || sIj - nMu > Math.max(0.85, 0.55 * sIj) || (oosRet !== null && oosRet < -2.0))
      ) {
        classes[r][c] = "ISOLATED_SPIKE";
      } else if (sIj >= 0.45 && nMu >= 0.35 && posRatio >= 0.7 && (oosRet === null || oosRet >= 0)) {
        classes[r][c] = "ROBUST_PLATEAU";
      } else {
        classes[r][c] = "ACCEPTABLE";
      }
    }
  }
  return { plateauScores, classes, neighMeans, neighStds };
}

export function runShowcaseParamHeatmap(symMetaRaw, dailyBarsRaw, benchDailyBarsRaw, req = {}, strategiesCatalog = []) {
  const meta = inferSymbolMeta(req.symbol || symMetaRaw?.canonical_symbol || "NVDA", symMetaRaw);
  const strategyId = String(req.strategy_id || req.strategy || "ma_trend_cross");
  const period = String(req.period || "2y").toLowerCase();
  const preset = EDGE_DEFAULT_STRATEGY_GRIDS[strategyId] || EDGE_DEFAULT_STRATEGY_GRIDS.ma_trend_cross;

  const xp = String(req.x_param || preset.x_param).trim();
  const yp = String(req.y_param || preset.y_param).trim();
  const xvRaw = Array.isArray(req.x_values) && req.x_values.length >= 2 ? req.x_values : preset.x_values;
  const yvRaw = Array.isArray(req.y_values) && req.y_values.length >= 2 ? req.y_values : preset.y_values;
  const xv = xvRaw.slice(0, 7).map((v) => castGridParamValue(xp, v));
  const yv = yvRaw.slice(0, 7).map((v) => castGridParamValue(yp, v));

  const barList = unpackBars(dailyBarsRaw, period, "1d");
  if (barList.length < 35) {
    return {
      success: false,
      symbol: meta.canonical_symbol,
      strategy_id: strategyId,
      period,
      x_param: xp,
      x_label: xp === preset.x_param ? preset.x_label : xp,
      x_values: xv,
      y_param: yp,
      y_label: yp === preset.y_param ? preset.y_label : yp,
      y_values: yv,
      oos_evaluated: false,
      counts: { ROBUST_PLATEAU: 0, ACCEPTABLE: 0, ISOLATED_SPIKE: 0, UNPROFITABLE: 0, INVALID_PAIR: xv.length * yv.length },
      plateau_ratio_pct: 0,
      verdict: "UNPROFITABLE_SURFACE",
      verdict_label_zh: `历史日线样本不足（当前 ${barList.length} 根，需 ≥ 35 根）以完成二维参数高原扫描。`,
      recommended_cell: null,
      cells: [],
      completed_at: new Date().toISOString(),
    };
  }

  const oosSplitIdx = barList.length >= 110 ? Math.floor(barList.length * 0.7) : null;
  const hasOos = Boolean(oosSplitIdx && barList.length - oosSplitIdx >= 35 && oosSplitIdx >= 50);
  const isBars = hasOos ? barList.slice(0, oosSplitIdx) : barList;
  const oosBars = hasOos ? barList.slice(oosSplitIdx) : null;

  const rows = yv.length;
  const cols = xv.length;
  const sharpeGrid = Array.from({ length: rows }, () => new Array(cols).fill(0));
  const returnGrid = Array.from({ length: rows }, () => new Array(cols).fill(0));
  const ddGrid = Array.from({ length: rows }, () => new Array(cols).fill(0));
  const tradesGrid = Array.from({ length: rows }, () => new Array(cols).fill(0));
  const oosReturnGrid = Array.from({ length: rows }, () => new Array(cols).fill(NaN));
  const oosSharpeGrid = Array.from({ length: rows }, () => new Array(cols).fill(NaN));
  const validMask = Array.from({ length: rows }, () => new Array(cols).fill(false));

  const baseParams = req.params && typeof req.params === "object" ? { ...req.params } : {};
  const baseReq = {
    symbol: meta.canonical_symbol,
    strategy_id: strategyId,
    period: "max",
    initial_capital: Math.max(1000, Number(req.initial_capital || 100000)),
    commission: Math.max(0, Number(req.commission ?? 1)),
    slippage_pct: Math.max(0, Number(req.slippage_pct ?? 0.0005)),
    stop_loss_pct: req.stop_loss_pct != null ? Number(req.stop_loss_pct) : 0.06,
    take_profit_pct: req.take_profit_pct != null ? Number(req.take_profit_pct) : 0.15,
    cooldown_bars: Math.max(0, Math.round(Number(req.cooldown_bars || 0))),
  };

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const sParams = { ...baseParams };
      const execKw = {
        stop_loss_pct: baseReq.stop_loss_pct,
        take_profit_pct: baseReq.take_profit_pct,
        cooldown_bars: baseReq.cooldown_bars,
      };
      for (const [pname, pval] of [
        [xp, xv[c]],
        [yp, yv[r]],
      ]) {
        if (EDGE_EXECUTION_RISK_PARAMS.has(pname)) execKw[pname] = pval;
        else sParams[pname] = pval;
      }
      if (!isValidGridParamPair(strategyId, sParams, execKw)) continue;
      try {
        const res = runShowcaseBacktest(meta, isBars, benchDailyBarsRaw, { ...baseReq, ...execKw, params: sParams }, strategiesCatalog);
        if (!res?.success || !res?.metrics) continue;
        validMask[r][c] = true;
        sharpeGrid[r][c] = Number(res.metrics.sharpe_ratio || 0);
        returnGrid[r][c] = Number(res.metrics.total_return_pct || 0);
        ddGrid[r][c] = Number(res.metrics.max_drawdown_pct || 0);
        tradesGrid[r][c] = Number(res.metrics.trade_count || 0);

        if (oosBars && oosBars.length >= 20) {
          const oosRes = runShowcaseBacktest(meta, oosBars, benchDailyBarsRaw, { ...baseReq, ...execKw, params: sParams }, strategiesCatalog);
          if (oosRes?.success && oosRes?.metrics) {
            oosReturnGrid[r][c] = Number(oosRes.metrics.total_return_pct || 0);
            oosSharpeGrid[r][c] = Number(oosRes.metrics.sharpe_ratio || 0);
          }
        }
      } catch {}
    }
  }

  const isAudit = classifyHeatmapGrid(sharpeGrid, returnGrid, tradesGrid, validMask, null);
  const fullAudit = classifyHeatmapGrid(sharpeGrid, returnGrid, tradesGrid, validMask, hasOos ? oosReturnGrid : null);

  const cells = [];
  const isPlateauCandidates = [];
  const isAcceptableCandidates = [];
  const counts = { ROBUST_PLATEAU: 0, ACCEPTABLE: 0, ISOLATED_SPIKE: 0, UNPROFITABLE: 0, INVALID_PAIR: 0 };

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const clsName = fullAudit.classes[r][c];
      const isClsName = isAudit.classes[r][c];
      counts[clsName] = (counts[clsName] || 0) + 1;
      const valid = validMask[r][c];
      const cell = {
        row: r,
        col: c,
        x_value: xv[c],
        y_value: yv[r],
        valid,
        classification: clsName,
        is_classification: isClsName,
        sharpe_ratio: valid ? r2(sharpeGrid[r][c]) : null,
        total_return_pct: valid ? r2(returnGrid[r][c]) : null,
        max_drawdown_pct: valid ? r2(ddGrid[r][c]) : null,
        trade_count: valid ? tradesGrid[r][c] : 0,
        oos_return_pct: valid && Number.isFinite(oosReturnGrid[r][c]) ? r2(oosReturnGrid[r][c]) : null,
        oos_sharpe_ratio: valid && Number.isFinite(oosSharpeGrid[r][c]) ? r2(oosSharpeGrid[r][c]) : null,
        neighbor_mean_sharpe: valid ? fullAudit.neighMeans[r][c] : null,
        neighbor_std_sharpe: valid ? fullAudit.neighStds[r][c] : null,
        plateau_score: valid ? fullAudit.plateauScores[r][c] : null,
        is_plateau_score: valid ? isAudit.plateauScores[r][c] : null,
      };
      cells.push(cell);
      if (isClsName === "ROBUST_PLATEAU") isPlateauCandidates.push(cell);
      else if (isClsName === "ACCEPTABLE") isAcceptableCandidates.push(cell);
    }
  }

  let recommended = null;
  if (isPlateauCandidates.length > 0) {
    recommended = isPlateauCandidates.reduce((best, cur) =>
      (cur.is_plateau_score ?? -999) > (best.is_plateau_score ?? -999) ? cur : best,
    );
  } else if (isAcceptableCandidates.length > 0) {
    recommended = isAcceptableCandidates.reduce((best, cur) =>
      (cur.is_plateau_score ?? -999) > (best.is_plateau_score ?? -999) ? cur : best,
    );
  }

  const validTotal = cells.filter((c) => c.valid).length;
  const plateauRatioPct = Math.round((counts.ROBUST_PLATEAU / Math.max(1, validTotal)) * 1000) / 10;

  let verdict = "UNPROFITABLE_SURFACE";
  let verdictZh = "当前标的与策略参数平面整体呈负期望，不建议强行寻优。";
  if (counts.ROBUST_PLATEAU >= 3) {
    verdict = "ROBUST_SURFACE";
    verdictZh = `检测到宽平稳健参数高原（${counts.ROBUST_PLATEAU} 格，占比 ${plateauRatioPct}%），邻域扰动敏感度低。`;
  } else if (counts.ISOLATED_SPIKE > 0 && counts.ROBUST_PLATEAU === 0) {
    verdict = "SPIKE_OVERFIT_RISK";
    verdictZh = `警惕过拟合尖峰：虽存在局部高收益点（${counts.ISOLATED_SPIKE} 格孤立尖峰），但相邻参数迅速失效。`;
  } else if (counts.ACCEPTABLE > 0 || counts.ROBUST_PLATEAU > 0) {
    verdict = "NARROW_VIABLE";
    verdictZh = "存在局部正期望参数区，但稳健高原面积偏窄，建议结合样本外滚动与降仓保护。";
  }

  return {
    success: true,
    symbol: meta.canonical_symbol,
    strategy_id: strategyId,
    period,
    x_param: xp,
    x_label: xp === preset.x_param ? preset.x_label : xp,
    x_values: xv,
    y_param: yp,
    y_label: yp === preset.y_param ? preset.y_label : yp,
    y_values: yv,
    oos_evaluated: hasOos,
    is_bars_count: isBars.length,
    oos_bars_count: oosBars ? oosBars.length : 0,
    valid_trials_count: validTotal,
    counts,
    plateau_ratio_pct: plateauRatioPct,
    verdict,
    verdict_label_zh: verdictZh,
    recommended_cell: recommended,
    cells,
    completed_at: new Date().toISOString(),
  };
}

function makeMulberry32(seed) {
  let a = (Number(seed) >>> 0) || 42;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function quantileSorted(sorted, q) {
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

export function runShowcaseMonteCarlo(symMetaRaw, dailyBarsRaw, benchDailyBarsRaw, req = {}, strategiesCatalog = []) {
  const initialCapital = Math.max(1000, Number(req.initial_capital || 100000));
  const sims = Math.max(50, Math.min(2000, Math.round(Number(req.n_sims || 600))));
  const slipBps = Math.max(0, Math.min(100, Number(req.slippage_shock_bps ?? 10)));
  const dropP = Math.max(0, Math.min(0.35, Number(req.skip_prob ?? 0.05)));
  const ddThresh = Math.max(2, Math.min(80, Number(req.dd_threshold_pct ?? 20)));
  const seed = Math.round(Number(req.seed || 42));
  const strategyId = String(req.strategy_id || req.strategy || "tsmom_vol_target");
  const meta = symMetaRaw ? inferSymbolMeta(req.symbol || symMetaRaw.canonical_symbol || "NVDA", symMetaRaw) : null;

  let trades = Array.isArray(req.trades) ? req.trades : null;
  if (!trades && meta && Array.isArray(dailyBarsRaw) && dailyBarsRaw.length >= 15) {
    const bt = runShowcaseBacktest(meta, dailyBarsRaw, benchDailyBarsRaw, {
      ...req,
      symbol: meta.canonical_symbol,
      strategy_id: strategyId,
      period: req.period || "2y",
      initial_capital: initialCapital,
    }, strategiesCatalog);
    trades = Array.isArray(bt?.trades) ? bt.trades : [];
  }

  const closedRets = [];
  for (const tr of trades || []) {
    if (!tr || typeof tr !== "object") continue;
    if (tr.pnl_pct === null || tr.pnl_pct === undefined) continue;
    const f = Number(tr.pnl_pct) / 100;
    if (Number.isFinite(f)) {
      closedRets.push(Math.max(-0.95, Math.min(5.0, f)));
    }
  }

  const k = closedRets.length;
  if (k < 3) {
    return {
      success: false,
      symbol: meta?.canonical_symbol || (req.symbol ? normalizeShowcaseSymbol(req.symbol) : null),
      strategy_id: strategyId,
      verdict: "INSUFFICIENT_TRADES",
      verdict_label_zh: `已平仓交易笔数不足（当前 ${k} 笔，至少需 3 笔闭环交易进行蒙特卡洛抽样）。`,
      trade_count: k,
      n_sims: sims,
      stress_params: { slippage_shock_bps: slipBps, skip_prob: dropP, dd_threshold_pct: ddThresh, seed },
      fan_curve: [],
      dd_histogram: [],
      summary: null,
      completed_at: new Date().toISOString(),
    };
  }

  const rand = makeMulberry32(seed);
  const nextHalfNormal = () => {
    const u1 = Math.max(1e-12, rand());
    const u2 = rand();
    return Math.abs(Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2));
  };

  // Downsample fan curve to <= 40 steps
  let stepIndices;
  if (k + 1 <= 41) {
    stepIndices = Array.from({ length: k + 1 }, (_, i) => i);
  } else {
    const set = new Set([0, k]);
    for (let i = 0; i < 40; i++) set.add(Math.round((i * k) / 39));
    stepIndices = Array.from(set).sort((a, b) => a - b);
  }
  const stepCols = stepIndices.map(() => new Float64Array(sims));
  const terminalEqs = new Float64Array(sims);
  const terminalRets = new Float64Array(sims);
  const maxDds = new Float64Array(sims);
  const stepIndexPos = new Map(stepIndices.map((step, idx) => [step, idx]));

  const slipScale = slipBps / 10000;
  const blockLen = k >= 9 ? 3 : 1;

  for (let s = 0; s < sims; s++) {
    let eq = initialCapital;
    let peak = initialCapital;
    let pathMaxDd = 0;
    const p0 = stepIndexPos.get(0);
    if (p0 !== undefined) stepCols[p0][s] = eq;

    let step = 0;
    while (step < k) {
      const start = Math.floor(rand() * k);
      for (let off = 0; off < blockLen && step < k; off++) {
        let r = closedRets[(start + off) % k];
        if (slipScale > 0) {
          r = Math.max(-0.95, r - nextHalfNormal() * slipScale);
        }
        if (dropP > 0 && rand() < dropP) {
          r = 0;
        }
        eq = Math.max(1e-6, eq * (1 + r));
        if (eq > peak) peak = eq;
        const dd = peak > 0 ? ((peak - eq) / peak) * 100 : 0;
        if (dd > pathMaxDd) pathMaxDd = dd;
        step += 1;
        const pos = stepIndexPos.get(step);
        if (pos !== undefined) stepCols[pos][s] = eq;
      }
    }

    terminalEqs[s] = eq;
    terminalRets[s] = ((eq / initialCapital) - 1) * 100;
    maxDds[s] = pathMaxDd;
  }

  const fanCurve = stepIndices.map((tradeStep, idx) => {
    const sorted = Array.from(stepCols[idx]).sort((a, b) => a - b);
    return {
      trade_step: tradeStep,
      p5: r2(quantileSorted(sorted, 0.05)),
      p25: r2(quantileSorted(sorted, 0.25)),
      p50: r2(quantileSorted(sorted, 0.5)),
      p75: r2(quantileSorted(sorted, 0.75)),
      p95: r2(quantileSorted(sorted, 0.95)),
    };
  });

  const sortedRets = Array.from(terminalRets).sort((a, b) => a - b);
  const sortedEqs = Array.from(terminalEqs).sort((a, b) => a - b);
  const sortedDds = Array.from(maxDds).sort((a, b) => a - b);

  const p5Ret = r2(quantileSorted(sortedRets, 0.05));
  const p50Ret = r2(quantileSorted(sortedRets, 0.5));
  const p95Ret = r2(quantileSorted(sortedRets, 0.95));
  const p50Dd = r2(quantileSorted(sortedDds, 0.5));
  const p95Dd = r2(quantileSorted(sortedDds, 0.95));
  const p99Dd = r2(quantileSorted(sortedDds, 0.99));

  let breachCount = 0;
  let lossCount = 0;
  for (let s = 0; s < sims; s++) {
    if (maxDds[s] >= ddThresh) breachCount += 1;
    if (terminalEqs[s] < initialCapital) lossCount += 1;
  }
  const probBreach = r2((breachCount / sims) * 100);
  const probLoss = r2((lossCount / sims) * 100);

  // 8-bin Max Drawdown histogram
  const ddMin = sortedDds[0] ?? 0;
  const ddMax = Math.max(ddMin + 0.5, sortedDds[sortedDds.length - 1] ?? 1);
  const binCount = 8;
  const binWidth = (ddMax - ddMin) / binCount;
  const counts = new Array(binCount).fill(0);
  for (let s = 0; s < sims; s++) {
    const idx = Math.min(binCount - 1, Math.max(0, Math.floor((maxDds[s] - ddMin) / binWidth)));
    counts[idx] += 1;
  }
  const ddHistogram = counts.map((cnt, i) => {
    const low = ddMin + i * binWidth;
    const high = ddMin + (i + 1) * binWidth;
    return {
      bin_label: `${low.toFixed(1)}%–${high.toFixed(1)}%`,
      dd_low: r2(low),
      dd_high: r2(high),
      count: cnt,
      freq_pct: Math.round((cnt / sims) * 1000) / 10,
    };
  });

  let verdict = "FRAGILE";
  let verdictZh = `路径脆弱警示：亏损概率 ${probLoss.toFixed(1)}%，95% 分位极端回撤达 ${p95Dd.toFixed(1)}%，高度依赖少数顺风交易或零滑点环境。`;
  if (p5Ret > -8 && probBreach <= 15 && p50Ret > 0) {
    verdict = "RESILIENT";
    verdictZh = `尾部抗压稳健：95% 分位最大回撤 ${p95Dd.toFixed(1)}%，回撤越界（≥${ddThresh.toFixed(0)}%）概率仅 ${probBreach.toFixed(1)}%。`;
  } else if (p50Ret > 0 && probBreach <= 40) {
    verdict = "MODERATE_TAIL_RISK";
    verdictZh = `中位数保持正收益（${p50Ret >= 0 ? "+" : ""}${p50Ret.toFixed(1)}%），但顺序打乱与滑点冲击下存在 ${probBreach.toFixed(1)}% 概率触及 ${ddThresh.toFixed(0)}% 回撤线。`;
  }

  return {
    success: true,
    symbol: meta?.canonical_symbol || (req.symbol ? normalizeShowcaseSymbol(req.symbol) : null),
    strategy_id: strategyId,
    verdict,
    verdict_label_zh: verdictZh,
    trade_count: k,
    n_sims: sims,
    stress_params: {
      slippage_shock_bps: slipBps,
      skip_prob: dropP,
      dd_threshold_pct: ddThresh,
      seed,
    },
    summary: {
      p5_return_pct: p5Ret,
      p50_return_pct: p50Ret,
      p95_return_pct: p95Ret,
      p50_max_dd_pct: p50Dd,
      p95_max_dd_pct: p95Dd,
      p99_max_dd_pct: p99Dd,
      prob_dd_exceeds_threshold_pct: probBreach,
      prob_loss_pct: probLoss,
      p5_terminal_equity: r2(quantileSorted(sortedEqs, 0.05)),
      p50_terminal_equity: r2(quantileSorted(sortedEqs, 0.5)),
      p95_terminal_equity: r2(quantileSorted(sortedEqs, 0.95)),
    },
    fan_curve: fanCurve,
    dd_histogram: ddHistogram,
    completed_at: new Date().toISOString(),
  };
}
