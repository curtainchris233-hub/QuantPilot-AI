/* ==========================================================================
   QuantPilot AI 2.0 — Interactive Prototype Dataset (100% Offline, Self-Contained)
   Snapshot Notice: All prices, indicators, financials, and ledger balances are
   explicitly labeled historical snapshots / demonstration states (2026-12-11).
   Zero subjective 3D/6D blended scores.
   ========================================================================== */
(function (global) {
  'use strict';

  const SNAPSHOT_META = {
    asOfDate: '2026-12-11',
    asOfUtc: '2026-12-11T21:00:00Z',
    badgeText: '历史快照/示例数据 · 2026-12-11',
    bannerText: '交互原型 · 真实历史快照/演示状态（非实时报价）',
    runtimeText: '仅本机运行 · 本地离线就绪',
    privacyText: '本地 Ollama 127.0.0.1:11434 · 零持仓外发'
  };

  /* Deterministic OHLCV generator anchored to exact historical closes & milestones */
  function buildBars(opts) {
    const {
      count,
      startPrice,
      endPrice,
      midAnchorIndex,
      midAnchorPrice,
      volatility,
      baseVolume,
      startTimestampMs,
      stepMs,
      seed
    } = opts;

    let s = seed || 42;
    function rand() {
      s = (s * 1664525 + 1013904223) % 4294967296;
      return s / 4294967296;
    }

    const rawCloses = [];
    let p = startPrice;
    for (let i = 0; i < count; i++) {
      const wave = Math.sin(i * 0.24 + seed) * volatility * 0.55 + (rand() - 0.48) * volatility;
      p = Math.max(startPrice * 0.45, p * (1 + wave));
      rawCloses.push(p);
    }

    // Piecewise anchor so start, optional midAnchor, and final close hit exact recorded levels
    const anchored = new Array(count);
    const hasMid = typeof midAnchorIndex === 'number' && midAnchorIndex > 2 && midAnchorIndex < count - 2;
    if (hasMid) {
      const a0 = rawCloses[0];
      const aMid = rawCloses[midAnchorIndex];
      const aEnd = rawCloses[count - 1];
      for (let i = 0; i <= midAnchorIndex; i++) {
        const t = i / midAnchorIndex;
        const drift = (startPrice / a0) * (1 - t) + (midAnchorPrice / aMid) * t;
        anchored[i] = rawCloses[i] * drift;
      }
      for (let i = midAnchorIndex; i < count; i++) {
        const t = (i - midAnchorIndex) / (count - 1 - midAnchorIndex);
        const drift = (midAnchorPrice / aMid) * (1 - t) + (endPrice / aEnd) * t;
        anchored[i] = rawCloses[i] * drift;
      }
      anchored[midAnchorIndex] = midAnchorPrice;
    } else {
      const a0 = rawCloses[0];
      const aEnd = rawCloses[count - 1];
      for (let i = 0; i < count; i++) {
        const t = i / (count - 1);
        const drift = (startPrice / a0) * (1 - t) + (endPrice / aEnd) * t;
        anchored[i] = rawCloses[i] * drift;
      }
    }
    anchored[0] = startPrice;
    anchored[count - 1] = endPrice;

    const bars = [];
    for (let i = 0; i < count; i++) {
      const close = Number(anchored[i].toFixed(2));
      const prevClose = i === 0 ? Number((close * (1 - (rand() - 0.5) * volatility * 0.5)).toFixed(2)) : bars[i - 1].close;
      const gap = (rand() - 0.5) * volatility * 0.35;
      const open = Number((prevClose * (1 + gap)).toFixed(2));
      const wickUp = Math.abs(rand() * volatility * 0.72);
      const wickDown = Math.abs(rand() * volatility * 0.72);
      const high = Number((Math.max(open, close) * (1 + wickUp)).toFixed(2));
      const low = Number((Math.min(open, close) * (1 - wickDown)).toFixed(2));
      const rangeRatio = Math.abs(close - open) / Math.max(0.01, close);
      const volBoost = 0.72 + rand() * 0.65 + (rangeRatio / Math.max(0.005, volatility)) * 0.48;
      const volume = Math.round(baseVolume * volBoost);
      const ts = startTimestampMs + i * stepMs;
      const d = new Date(ts);
      const iso = d.toISOString();
      bars.push({
        index: i,
        t: ts,
        time: iso,
        dateLabel: stepMs >= 86400000 ? iso.slice(0, 10) : iso.slice(5, 16).replace('T', ' '),
        open,
        high,
        low,
        close,
        volume
      });
    }

    // Attach Wilder EMA20, SMA60, Wilder RSI14, Wilder ATR14 strictly causally (null in warmup!)
    let ema20 = null;
    let avgGain = null;
    let avgLoss = null;
    let atr14 = null;
    const k20 = 2 / 21;

    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      // SMA20 seed -> EMA20
      if (i === 19) {
        let sum = 0;
        for (let j = 0; j < 20; j++) sum += bars[j].close;
        ema20 = sum / 20;
      } else if (i > 19) {
        ema20 = b.close * k20 + ema20 * (1 - k20);
      }
      b.ema20 = ema20 !== null ? Number(ema20.toFixed(2)) : null;

      // SMA60
      if (i >= 59) {
        let s60 = 0;
        for (let j = i - 59; j <= i; j++) s60 += bars[j].close;
        b.sma60 = Number((s60 / 60).toFixed(2));
      } else {
        b.sma60 = null;
      }

      // Wilder RSI14 (strictly null for i < 14)
      if (i === 14) {
        let g = 0;
        let l = 0;
        for (let j = 1; j <= 14; j++) {
          const diff = bars[j].close - bars[j - 1].close;
          if (diff > 0) g += diff;
          else l += -diff;
        }
        avgGain = g / 14;
        avgLoss = l / 14;
        const rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
        b.rsi14 = Number((100 - 100 / (1 + rs)).toFixed(1));
      } else if (i > 14) {
        const diff = b.close - bars[i - 1].close;
        const gain = diff > 0 ? diff : 0;
        const loss = diff < 0 ? -diff : 0;
        avgGain = (avgGain * 13 + gain) / 14;
        avgLoss = (avgLoss * 13 + loss) / 14;
        const rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
        b.rsi14 = Number((100 - 100 / (1 + rs)).toFixed(1));
      } else {
        b.rsi14 = null;
      }

      // Wilder ATR14 (strictly null for i < 14)
      if (i === 14) {
        let trSum = 0;
        for (let j = 1; j <= 14; j++) {
          const pc = bars[j - 1].close;
          const tr = Math.max(
            bars[j].high - bars[j].low,
            Math.abs(bars[j].high - pc),
            Math.abs(bars[j].low - pc)
          );
          trSum += tr;
        }
        atr14 = trSum / 14;
        b.atr14 = Number(atr14.toFixed(2));
      } else if (i > 14) {
        const pc = bars[i - 1].close;
        const tr = Math.max(b.high - b.low, Math.abs(b.high - pc), Math.abs(b.low - pc));
        atr14 = (atr14 * 13 + tr) / 14;
        b.atr14 = Number(atr14.toFixed(2));
      } else {
        b.atr14 = null;
      }
    }

    return bars;
  }

  const DAY_MS = 86400000;
  const H4_MS = 4 * 3600 * 1000;
  const H1_MS = 3600 * 1000;
  const M15_MS = 15 * 60 * 1000;
  const WEEK_MS = 7 * DAY_MS;

  const END_UTC = Date.parse('2026-12-11T21:00:00Z');

  function attachWilderIndicators(bars) {
    let ema20 = null;
    let avgGain = null;
    let avgLoss = null;
    let atr14 = null;
    const k20 = 2 / 21;

    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      if (i === 19) {
        let sum = 0;
        for (let j = 0; j < 20; j++) sum += bars[j].close;
        ema20 = sum / 20;
      } else if (i > 19) {
        ema20 = b.close * k20 + ema20 * (1 - k20);
      }
      b.ema20 = ema20 !== null ? Number(ema20.toFixed(2)) : null;

      if (i >= 59) {
        let s60 = 0;
        for (let j = i - 59; j <= i; j++) s60 += bars[j].close;
        b.sma60 = Number((s60 / 60).toFixed(2));
      } else {
        b.sma60 = null;
      }

      if (i === 14) {
        let g = 0;
        let l = 0;
        for (let j = 1; j <= 14; j++) {
          const diff = bars[j].close - bars[j - 1].close;
          if (diff > 0) g += diff;
          else l += -diff;
        }
        avgGain = g / 14;
        avgLoss = l / 14;
        const rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
        b.rsi14 = Number((100 - 100 / (1 + rs)).toFixed(1));
      } else if (i > 14) {
        const diff = b.close - bars[i - 1].close;
        const gain = diff > 0 ? diff : 0;
        const loss = diff < 0 ? -diff : 0;
        avgGain = (avgGain * 13 + gain) / 14;
        avgLoss = (avgLoss * 13 + loss) / 14;
        const rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
        b.rsi14 = Number((100 - 100 / (1 + rs)).toFixed(1));
      } else {
        b.rsi14 = null;
      }

      if (i === 14) {
        let trSum = 0;
        for (let j = 1; j <= 14; j++) {
          const pc = bars[j - 1].close;
          const tr = Math.max(
            bars[j].high - bars[j].low,
            Math.abs(bars[j].high - pc),
            Math.abs(bars[j].low - pc)
          );
          trSum += tr;
        }
        atr14 = trSum / 14;
        b.atr14 = Number(atr14.toFixed(2));
      } else if (i > 14) {
        const pc = bars[i - 1].close;
        const tr = Math.max(b.high - b.low, Math.abs(b.high - pc), Math.abs(b.low - pc));
        atr14 = (atr14 * 13 + tr) / 14;
        b.atr14 = Number(atr14.toFixed(2));
      } else {
        b.atr14 = null;
      }
    }
    return bars;
  }

  function buildAligned4hFromDaily(dailyBars, cfg) {
    let s = (cfg.seed || 42) + 7;
    function rand() {
      s = (s * 1664525 + 1013904223) % 4294967296;
      return s / 4294967296;
    }
    const subPerDay = 6;
    const vol4h = cfg.vol * 0.42;
    const baseVol4h = Math.round(cfg.volBase * 0.22);
    const bars = [];
    let idx = 0;

    for (let d = 0; d < dailyBars.length; d++) {
      const curr = dailyBars[d];
      if (d === 0) {
        const ts = curr.t;
        const iso = new Date(ts).toISOString();
        bars.push({
          index: idx++,
          t: ts,
          time: iso,
          dateLabel: iso.slice(5, 16).replace('T', ' '),
          open: curr.open,
          high: curr.high,
          low: curr.low,
          close: curr.close,
          volume: baseVol4h
        });
        continue;
      }
      const prev = dailyBars[d - 1];
      for (let m = 1; m <= subPerDay; m++) {
        const frac = m / subPerDay;
        const ts = prev.t + m * H4_MS;
        const iso = new Date(ts).toISOString();
        const prevBar = bars[bars.length - 1];
        const open = prevBar.close;
        const jitter = m === subPerDay ? 0 : (rand() - 0.5) * vol4h * 0.9 * curr.close;
        const interp = prev.close + (curr.close - prev.close) * frac;
        const close = m === subPerDay ? curr.close : Number(Math.max(curr.low * 0.985, Math.min(curr.high * 1.015, interp + jitter)).toFixed(2));
        const wickUp = Math.abs(rand() * vol4h * 0.55);
        const wickDown = Math.abs(rand() * vol4h * 0.55);
        const high = Number((Math.max(open, close) * (1 + wickUp)).toFixed(2));
        const low = Number((Math.min(open, close) * (1 - wickDown)).toFixed(2));
        const volBoost = 0.65 + rand() * 0.75 + (m === subPerDay ? 0.25 : 0);
        bars.push({
          index: idx++,
          t: ts,
          time: iso,
          dateLabel: iso.slice(5, 16).replace('T', ' '),
          open,
          high,
          low,
          close,
          volume: Math.round(baseVol4h * volBoost)
        });
      }
    }
    return attachWilderIndicators(bars);
  }

  function makeMultiTf(cfg) {
    const daily = buildBars({
      count: 96,
      startPrice: cfg.dStart,
      endPrice: cfg.price,
      midAnchorIndex: cfg.dMidIdx,
      midAnchorPrice: cfg.dMidPrice,
      volatility: cfg.vol,
      baseVolume: cfg.volBase,
      startTimestampMs: END_UTC - 95 * DAY_MS,
      stepMs: DAY_MS,
      seed: cfg.seed
    });
    return {
      '1d': daily,
      '4h': buildAligned4hFromDaily(daily, cfg),
      '1h': buildBars({
        count: 96,
        startPrice: cfg.price * 0.94,
        endPrice: cfg.price,
        volatility: cfg.vol * 0.36,
        baseVolume: Math.round(cfg.volBase * 0.14),
        startTimestampMs: END_UTC - 95 * H1_MS,
        stepMs: H1_MS,
        seed: cfg.seed + 13
      }),
      '15m': buildBars({
        count: 96,
        startPrice: cfg.price * 0.982,
        endPrice: cfg.price,
        volatility: cfg.vol * 0.2,
        baseVolume: Math.round(cfg.volBase * 0.05),
        startTimestampMs: END_UTC - 95 * M15_MS,
        stepMs: M15_MS,
        seed: cfg.seed + 19
      }),
      '1w': buildBars({
        count: 72,
        startPrice: cfg.wStart,
        endPrice: cfg.price,
        midAnchorIndex: cfg.wMidIdx,
        midAnchorPrice: cfg.wMidPrice,
        volatility: cfg.vol * 1.65,
        baseVolume: Math.round(cfg.volBase * 4.7),
        startTimestampMs: END_UTC - 71 * WEEK_MS,
        stepMs: WEEK_MS,
        seed: cfg.seed + 29
      })
    };
  }

  /* 9 Frontier Industry Themes (Discovery Entry ONLY — Never hard strategy filter) */
  const FRONTIER_THEMES = [
    { id: 'ai-dc', name: 'AI与数据中心', count: 4, chg1d: 2.18, leader: 'NVDA' },
    { id: 'semi-equip', name: '半导体设备', count: 2, chg1d: 1.42, leader: 'TSM' },
    { id: 'hbm-dram', name: 'HBM与DRAM', count: 2, chg1d: 1.94, leader: 'NVDA' },
    { id: 'optical', name: '光通信', count: 2, chg1d: 2.65, leader: 'AVGO' },
    { id: 'liquid-power', name: '液冷与电力', count: 2, chg1d: 0.88, leader: 'NVDA' },
    { id: 'nuclear', name: '核电', count: 1, chg1d: -0.45, leader: 'SPY' },
    { id: 'robotics', name: '机器人', count: 2, chg1d: 1.12, leader: 'NVDA' },
    { id: 'drones', name: '无人机', count: 1, chg1d: -0.62, leader: 'SPY' },
    { id: 'space', name: '太空产业', count: 1, chg1d: 0.54, leader: 'MSFT' }
  ];

  const MACRO_PULSE = [
    { id: 'SPX', label: '标普 500 (SPX)', value: '6,042.18', changePct: 0.54, note: '趋势上行 · 50DMA 上方 +2.8%' },
    { id: 'NDX', label: '纳指 100 (NDX)', value: '21,518.40', changePct: 0.92, note: '半导体领涨 · 广度中性偏强' },
    { id: 'VIX', label: '波动率指数 (VIX)', value: '15.80', changePct: -3.12, note: 'CBOE CDN · 正常波动区间' },
    { id: 'US10Y', label: '美债 10Y 收益率', value: '4.24%', changePct: 0.47, note: 'US Treasury · +2.0 bps' },
    { id: 'DXY', label: '美元指数 (DXY)', value: '106.42', changePct: -0.18, note: '高位震荡 · 跨境折算中性' }
  ];

  const SECTOR_HEATMAP = [
    { name: '半导体与算力', code: 'SOX', chgPct: 2.48, breadth: '78%', regime: 'Trend Up' },
    { name: '光通信与互联', code: 'OPT', chgPct: 2.65, breadth: '74%', regime: 'Trend Up' },
    { name: '云基础设施', code: 'CLD', chgPct: 1.14, breadth: '66%', regime: 'Trend Up' },
    { name: '大盘核心基准', code: 'SPX', chgPct: 0.54, breadth: '61%', regime: 'Range High' },
    { name: '港股科技平台', code: 'HSTECH', chgPct: 0.86, breadth: '58%', regime: 'Mean Revert' },
    { name: '消费防御与白酒', code: 'CSI-CON', chgPct: -0.74, breadth: '39%', regime: 'Range Low' },
    { name: '能源与核电配套', code: 'PWR', chgPct: -0.45, breadth: '44%', regime: 'Vol Expand' },
    { name: '数字资产现货', code: 'CRYPTO', chgPct: 1.82, breadth: '64%', regime: 'Trend Up' }
  ];

  const SYMBOLS = {
    NVDA: {
      symbol: 'NVDA',
      name: 'NVIDIA Corp.',
      cnName: '英伟达',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '半导体与算力',
      themes: ['ai-dc', 'hbm-dram', 'liquid-power', 'robotics'],
      price: 179.42,
      priorRefPrice: 129.72,
      changePct: 2.34,
      changeAbs: 4.10,
      volRatio: 1.42,
      atrPct: 3.12,
      rsi14: 61.4,
      regime: {
        trend: '上升趋势 (Trend Up)',
        vol: '正常波动 (Normal Vol)',
        code: 'UP_NORMAL',
        note: '收盘站稳 Wilder EMA20 ($171.86) 与 SMA60 ($156.40)，4h 处于 PO3 扩张延续段；前序实证锚点 $129.72 位于 8 月累积区上沿。'
      },
      po3: {
        accumulationLow: 126.80,
        accumulationHigh: 132.40,
        manipulationLow: 123.50,
        support: 171.80,
        resistance: 184.50,
        anchorNote: '实证历史快照锚点 $129.72 (2026-08 累积中枢) → 2026-12-11 收盘 $179.42'
      },
      plan: {
        entry: 176.50,
        stop: 169.00,
        target: 194.00,
        riskBudget: 150,
        accountEquity: 10000
      },
      strategyMatches: [
        {
          id: 'short_term_momentum',
          name: '短线动量延续 (short_term_momentum)',
          status: 'MATCH',
          statusLabel: '条件满足 · 观察级',
          oosN: 8,
          oosNote: 'N=8 (N<10 样本不足 · 禁作高置信实盘依据)',
          arenaStatus: '未通过稳健性门禁 (0/6 Validated)',
          checks: [
            { ok: true, text: '1d 收盘 > Wilder EMA20 ($171.86) 且 4h 抬高波谷' },
            { ok: true, text: '量比 1.42x ≥ 1.20x，放量实体占比 71%' },
            { ok: false, text: 'WFO 样本外净期望 +0.18R 但夏普衰减 41%，已被 6 家族竞技场淘汰' }
          ]
        },
        {
          id: 'price_volume_resonance',
          name: '量价结构共振 (price_volume_resonance)',
          status: 'MATCH',
          statusLabel: '条件满足 · 研究观察',
          oosN: 6,
          oosNote: 'N=6 (N<10 样本不足)',
          arenaStatus: '未通过成本敏感性测试',
          checks: [
            { ok: true, text: 'K 线估算成交密集区 (Bar-Proxy VPOC $173.40) 下方承接' },
            { ok: true, text: '突破 4h 整理上沿 $176.20 伴随收盘确认' },
            { ok: false, text: '高滑点 (15 bps) 场景下 3 日持有期望转负 (-0.06R)' }
          ]
        },
        {
          id: 'structure_sweep_reclaim',
          name: '结构扫损收回 (structure_sweep_reclaim)',
          status: 'WATCH',
          statusLabel: '接近条件 · 待回踩',
          oosN: 11,
          oosNote: 'N=11 (样本偏小)',
          arenaStatus: '已淘汰 (回撤超阈)',
          checks: [
            { ok: true, text: '1d 主结构完整，前高回测区 $171.80 明确' },
            { ok: false, text: '尚未出现对 $171.80 的下影线扫损并收盘收回' }
          ]
        },
        {
          id: 'rsi_reversion',
          name: 'Wilder RSI 极端回归 (rsi_reversion)',
          status: 'FAIL',
          statusLabel: '不满足',
          oosN: 14,
          oosNote: 'N=14 (仅适用震荡体制)',
          arenaStatus: '已淘汰 (趋势市失效)',
          checks: [
            { ok: false, text: '当前 Wilder RSI(14) = 61.4，远高于超卖触发阈 ≤30.0' },
            { ok: false, text: '当前体制为 Trend Up，禁用逆势均值回归入场' }
          ]
        }
      ],
      confluence: [
        { tf: '1d', trend: '多头排列', structure: 'EMA20 上方突破', rsi: '61.4', atr: '$5.60 (3.1%)', signal: '动量观察', bias: 'up' },
        { tf: '4h', trend: '抬高高点', structure: 'PO3 扩张段', rsi: '64.2', atr: '$2.84 (1.6%)', signal: '量价共振', bias: 'up' },
        { tf: '1h', trend: '高位旗形', structure: '缩量回测 $177.9', rsi: '56.8', atr: '$1.32 (0.7%)', signal: '中性整理', bias: 'neutral' },
        { tf: '15m', trend: '短线震荡', structure: '窄幅箱体 $178.1–179.9', rsi: '52.1', atr: '$0.58 (0.3%)', signal: '等待确认', bias: 'neutral' }
      ],
      historicalSignals: [
        { id: 'sig-nvda-1', barIndex: 89, tf: '1d', date: '2026-12-03', strategy: 'price_volume_resonance', side: 'LONG', price: 171.95, outcome3d: '+2.94%', outcome5d: '+4.34%', type: '研究观察' },
        { id: 'sig-nvda-2', barIndex: 76, tf: '1d', date: '2026-11-18', strategy: 'structure_sweep_reclaim', side: 'LONG', price: 162.40, outcome3d: '+1.85%', outcome5d: '+3.12%', type: '正式触发' },
        { id: 'sig-nvda-3', barIndex: 52, tf: '1d', date: '2026-10-21', strategy: 'short_term_momentum', side: 'LONG', price: 144.80, outcome3d: '-1.42%', outcome5d: '+1.90%', type: '正式触发' },
        { id: 'sig-nvda-4', barIndex: 28, tf: '1d', date: '2026-09-22', strategy: 'price_volume_resonance', side: 'LONG', price: 129.72, outcome3d: '+3.62%', outcome5d: '+5.48%', type: '实证锚点' }
      ],
      events: [
        { date: '2026-12-18', title: 'FOMC 利率决议与经济预测点阵图', impact: '宏观高波动' },
        { date: '2027-02-24', title: 'FY2027 Q4 财报窗口（预计盘后）', impact: '财报事件风险' },
        { date: '2026-12-19', title: '四巫日季月期权到期 (OPEX)', impact: '微观流动性波动' }
      ],
      financials: {
        source: 'SEC EDGAR CompanyFacts (PIT 事实还原 · YTD 相减独立单季)',
        filingRef: '10-K / 0001045810-26-000014 · 10-Q / 0001045810-26-000108',
        currency: 'USD',
        periods: [
          { metric: '营业收入 (Revenue)', fy26: '$215.94B', fy25: '$130.50B', yoy: '+65.5%', q3Single: '$57.12B', formula: 'FY2026 10-K Revenues; Q3 单季 = 9M YTD - 6M YTD' },
          { metric: '净利润 (Net Income)', fy26: '$120.07B', fy25: '$72.88B', yoy: '+64.7%', q3Single: '$31.84B', formula: 'GAAP NetIncomeLoss (稀释后净利润口径)' },
          { metric: '经营现金流 (OCF)', fy26: '$102.72B', fy25: '$64.09B', yoy: '+60.3%', q3Single: '$48.25B', formula: 'NetCashProvidedByUsedInOperatingActivities；Q3 单季严格剔除 YTD 累计叠加' },
          { metric: '毛利率 (Gross Margin)', fy26: '74.8%', fy25: '75.0%', yoy: '-0.2 pct', q3Single: '74.2%', formula: 'GrossProfit / Revenues（含 Blackwell 爬坡初期折旧）' },
          { metric: '动态市盈率 (TTM P/E)', fy26: '36.4x', fy25: '44.2x', yoy: '-7.8x', q3Single: '—', formula: '市值($4,370B, 稀释股本 24.36B × $179.42) / TTM Net Income ($120.07B)' },
          { metric: '自由现金流收益率 (FCF Yield)', fy26: '2.26%', fy25: '1.92%', yoy: '+0.34 pct', q3Single: '—', formula: '(OCF $102.72B - CapEx $3.94B) / 市值 $4,370B' }
        ],
        peers: [
          { symbol: 'NVDA', name: '英伟达', pe: '36.4x', revGrowth: '+65.5%', grossMargin: '74.8%', ocfRatio: '85.5%' },
          { symbol: 'AVGO', name: '博通', pe: '38.2x', revGrowth: '+28.4%', grossMargin: '67.2%', ocfRatio: '104.2%' },
          { symbol: 'AMD', name: '超威半导体', pe: '41.8x', revGrowth: '+19.6%', grossMargin: '53.1%', ocfRatio: '79.4%' },
          { symbol: 'TSM', name: '台积电', pe: '23.6x', revGrowth: '+31.2%', grossMargin: '57.4%', ocfRatio: '112.0%' }
        ]
      },
      aiResearch: {
        citations: {
          E1: { id: 'E1', filing: '10-K (FY2026)', accession: '0001045810-26-000014', filedAt: '2026-02-26', snippet: 'Total revenue for fiscal year 2026 reached $215.94B, with Data Center compute and networking accounting for 88.4% of consolidated revenue.' },
          E2: { id: 'E2', filing: '10-K (FY2026)', accession: '0001045810-26-000014', filedAt: '2026-02-26', snippet: 'GAAP Net Income totaled $120.07B; Operating Cash Flow reached $102.72B with accounts receivable days expanding by 6 days during rack-scale ramp.' },
          E3: { id: 'E3', filing: '10-Q (FY2027 Q3)', accession: '0001045810-26-000108', filedAt: '2026-11-20', snippet: 'Standalone Q3 OCF (computed via 9M minus 6M YTD subtraction) reached $48.25B; customer concentration: top 4 hyperscalers represented 46% of Q3 sales.' },
          E4: { id: 'E4', filing: '10-Q Risk Factors', accession: '0001045810-26-000108', filedAt: '2026-11-20', snippet: 'Export control updates and custom ASIC programs at major cloud service providers could compress gross margins below the 73% threshold.' },
          E5: { id: 'E5', filing: 'Local Backtest Ledger', accession: 'QP-ARENA-2026-12-11', filedAt: '2026-12-11', snippet: '6-Family Strategy Arena OOS verification: 0/6 strategies passed WFO + cost-sensitivity gate on NVDA 1d/4h. Signals remain Research Watch only.' }
        },
        facts: [
          { text: 'FY2026 合并营收 $215.94B (+65.5% YoY)，数据中心占比 88.4%。', refs: ['E1'] },
          { text: 'FY2026 净利润 $120.07B，全年 OCF $102.72B；FY27 Q3 单季 OCF（YTD 相减还原）达 $48.25B。', refs: ['E2', 'E3'] },
          { text: '前四大云厂商客户贡献 Q3 营收约 46%，存在明显客户集中度风险。', refs: ['E3'] },
          { text: '本地 6 家族策略竞技场中，目前 0/6 策略通过样本外与滑点稳健性验证。', refs: ['E5'] }
        ],
        inferences: [
          { text: '现金流转化率回升缓解了机柜级交付初期的营运资金占用担忧，但毛利率已从 75.0% 缓步回落至 74.2%。', refs: ['E2', 'E3'] },
          { text: '当前价格 $179.42 处于 1d/4h 多头体制，但鉴于策略未通过稳健门禁，只宜作为结构化计划观察，而非自动化买入依据。', refs: ['E5'] }
        ],
        bullCase: 'Blackwell/Rubin 机柜级网络与软件栈锁定推动数据中心单机价值量提升，Q3 单季 $48.25B 经营现金流验证真实回款能力 [E1][E3]，36.4x TTM P/E 低于过去 5 年中位数。',
        bearCase: '前四大云客户占比高达 46% 且均在加速自研 ASIC [E3][E4]；一旦 2027 年云资本开支增速见顶，毛利率跌破 73% 将引发业绩与估值双杀。',
        preMortem: '假设 6 个月后 NVDA 回撤超过 28%：最可能的触发链条是 (1) 某头部云厂下调 CapEx 指引；(2) 出口管制扩大导致亚太区出货受限 [E4]；(3) 4h 跌破 $169.00 后触发动量盘集中去杠杆。',
        qaPresets: [
          {
            q: 'Q3 单季现金流为何显著跳升？是否包含 YTD 口径误差？',
            a: '已通过 SEC EDGAR CompanyFacts 按 9M YTD 减去 6M YTD 严格还原独立单季 OCF = $48.25B [E3]，排除累计值混用误差。主要驱动为 Blackwell 机柜批量交付后应收账款集中回款及预收货款增加。'
          },
          {
            q: '现在能否直接按 short_term_momentum 信号满仓追进？',
            a: '不能。该策略虽然满足当日条件，但样本外次数仅 N=8（<10 样本不足），且 6 家族竞技场中 0/6 策略通过 WFO + 成本稳健门禁 [E5]。只建议设定明确止损（如 $169.00）并严控单笔风险预算（≤1.5% 权益）。'
          },
          {
            q: '毛利率跌破什么阈值会破坏当前多头核心假设？',
            a: '根据 10-Q 风险披露与同业对比 [E4]，若后续单季 GAAP 毛利率跌破 72.5% 且数据中心环比增速低于 8%，说明自研 ASIC 与定价压力实质兑现，应触发假设作废评审。'
          }
        ]
      }
    },

    SPY: {
      symbol: 'SPY',
      name: 'SPDR S&P 500 ETF',
      cnName: '标普 500 ETF',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '大盘核心基准',
      themes: ['nuclear', 'drones'],
      price: 603.85,
      priorRefPrice: 571.20,
      changePct: 0.54,
      changeAbs: 3.24,
      volRatio: 0.94,
      atrPct: 0.88,
      rsi14: 58.2,
      regime: {
        trend: '温和上行 (Trend Up)',
        vol: '低波动 (Low Vol)',
        code: 'UP_LOW',
        note: '指数低波慢牛格局，VIX 15.80 维持低位；作为组合 Beta 基准与风控晴雨表。'
      },
      po3: { accumulationLow: 586.0, accumulationHigh: 594.5, manipulationLow: 582.1, support: 596.2, resistance: 609.0, anchorNote: '基准趋势通道下沿 $596.20' },
      plan: { entry: 600.00, stop: 592.50, target: 616.00, riskBudget: 120, accountEquity: 10000 },
      strategyMatches: [
        { id: 'short_term_momentum', name: '短线动量延续 (short_term_momentum)', status: 'WATCH', statusLabel: '温和偏多 · 量能偏平', oosN: 12, oosNote: 'N=12', arenaStatus: '已淘汰 (夏普不足)', checks: [{ ok: true, text: '收盘站稳 EMA20 上方' }, { ok: false, text: '量比 0.94x 低于 1.20x 突破阈值' }] },
        { id: 'rsi_reversion', name: 'Wilder RSI 极端回归 (rsi_reversion)', status: 'FAIL', statusLabel: '不满足', oosN: 19, oosNote: 'N=19', arenaStatus: '已淘汰', checks: [{ ok: false, text: 'RSI(14) = 58.2 非超卖状态' }] }
      ],
      confluence: [
        { tf: '1d', trend: '稳步上行', structure: '均线多头', rsi: '58.2', atr: '$5.31 (0.9%)', signal: '基准持有', bias: 'up' },
        { tf: '4h', trend: '慢牛通道', structure: '回踩 EMA20 支撑', rsi: '57.4', atr: '$2.40 (0.4%)', signal: '中性偏多', bias: 'up' },
        { tf: '1h', trend: '横盘收敛', structure: '波动率压缩', rsi: '53.0', atr: '$1.12 (0.2%)', signal: '观望', bias: 'neutral' },
        { tf: '15m', trend: '窄幅整理', structure: '尾盘微幅抬升', rsi: '54.6', atr: '$0.46 (0.1%)', signal: '无信号', bias: 'neutral' }
      ],
      historicalSignals: [
        { id: 'sig-spy-1', barIndex: 82, tf: '1d', date: '2026-11-24', strategy: 'structure_sweep_reclaim', side: 'LONG', price: 591.40, outcome3d: '+1.12%', outcome5d: '+1.68%', type: '正式触发' }
      ],
      events: [{ date: '2026-12-18', title: 'FOMC 议息会议', impact: '宏观高波动' }],
      financials: {
        source: 'ETF 公开指数持仓口径 (SPDR 官方快照)',
        filingRef: 'N-PORT / 2026-Q3 季度披露',
        currency: 'USD',
        periods: [
          { metric: '成分股远期 P/E', fy26: '21.8x', fy25: '20.4x', yoy: '+1.4x', q3Single: '—', formula: '市值加权 Forward 12M EPS 口径' },
          { metric: '股息率 (TTM Yield)', fy26: '1.24%', fy25: '1.31%', yoy: '-0.07 pct', q3Single: '—', formula: '近 12 个月每股分红 / 净值' },
          { metric: '费率 (Expense Ratio)', fy26: '0.0945%', fy25: '0.0945%', yoy: '0.00%', q3Single: '—', formula: 'ETF 年化总管理费率' }
        ],
        peers: [
          { symbol: 'SPY', name: '标普 500', pe: '21.8x', revGrowth: '+6.4%', grossMargin: '—', ocfRatio: '—' },
          { symbol: 'QQQ', name: '纳指 100', pe: '27.6x', revGrowth: '+13.8%', grossMargin: '—', ocfRatio: '—' }
        ]
      },
      aiResearch: {
        citations: {
          E1: { id: 'E1', filing: 'SPDR N-PORT', accession: '0001752724-26-221409', filedAt: '2026-11-28', snippet: 'Top 10 constituents represent 35.8% of total index weight, led by mega-cap technology and semiconductor leaders.' },
          E2: { id: 'E2', filing: 'US Treasury & CBOE', accession: 'MACRO-2026-12-11', filedAt: '2026-12-11', snippet: 'US 10Y Treasury yield at 4.24% alongside VIX at 15.80 indicates benign equity risk pricing ahead of FOMC.' }
        },
        facts: [
          { text: '前十大权重股占比达 35.8%，指数高度受科技权重驱动。', refs: ['E1'] },
          { text: '美债 10Y 维持 4.24%，VIX 回落至 15.80，隐含波动率定价偏温和。', refs: ['E2'] }
        ],
        inferences: [
          { text: '低波动环境下追高盈亏比偏低，更适合作为组合对冲与大势体制过滤基准。', refs: ['E2'] }
        ],
        bullCase: '企业盈利广度向工业与公用事业扩散，宏观软着陆预期支撑低波慢牛 [E2]。',
        bearCase: '权重集中度处于历史 95 分位 [E1]，若长端利率突破 4.60% 将压制高估值科技权重。',
        preMortem: '若 FOMC 释放鹰派暂停降息信号，VIX 跳升至 22 以上，低波趋势策略将遭遇跳空止损。',
        qaPresets: [
          { q: 'SPY 当前体制对个股多头策略意味着什么？', a: '大盘处于 UP_LOW（温和上行 + 低波）体制 [E2]，系统性流动性风险较低，但不代表单个高 Beta 股票不存在估值与财报回撤风险。' }
        ]
      }
    },

    AVGO: {
      symbol: 'AVGO',
      name: 'Broadcom Inc.',
      cnName: '博通',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '光通信与互联',
      themes: ['ai-dc', 'optical'],
      price: 218.64,
      priorRefPrice: 174.30,
      changePct: 2.86,
      changeAbs: 6.08,
      volRatio: 1.68,
      atrPct: 3.45,
      rsi14: 66.2,
      regime: {
        trend: '强势突破 (Trend Up)',
        vol: '温和放量 (Expanding Vol)',
        code: 'UP_EXPAND',
        note: '定制 AI XPU 与高速光互联预期推动放量突破；RSI 66.2 接近短线偏热区。'
      },
      po3: { accumulationLow: 186.0, accumulationHigh: 196.4, manipulationLow: 181.2, support: 205.5, resistance: 224.0, anchorNote: '定制芯片突破缺口支撑 $205.50' },
      plan: { entry: 212.00, stop: 202.50, target: 234.00, riskBudget: 150, accountEquity: 10000 },
      strategyMatches: [
        { id: 'price_volume_resonance', name: '量价结构共振 (price_volume_resonance)', status: 'MATCH', statusLabel: '接近触发 · 放量突破', oosN: 7, oosNote: 'N=7 (N<10 样本不足)', arenaStatus: '0/6 Validated', checks: [{ ok: true, text: '量比 1.68x 突破 20 日均量' }, { ok: true, text: '突破前高 $214.20 收盘站稳' }] }
      ],
      confluence: [
        { tf: '1d', trend: '多头加速', structure: '放量突破前高', rsi: '66.2', atr: '$7.54 (3.5%)', signal: '量价共振', bias: 'up' },
        { tf: '4h', trend: '强趋势', structure: '阶梯抬升', rsi: '68.1', atr: '$3.90 (1.8%)', signal: '短线偏热', bias: 'up' },
        { tf: '1h', trend: '高位整理', structure: '回踩均线', rsi: '59.4', atr: '$1.82 (0.8%)', signal: '等待回踩', bias: 'neutral' },
        { tf: '15m', trend: '温和上行', structure: '缩量盘整', rsi: '55.2', atr: '$0.84 (0.4%)', signal: '中性', bias: 'neutral' }
      ],
      historicalSignals: [
        { id: 'sig-avgo-1', barIndex: 86, tf: '1d', date: '2026-11-30', strategy: 'short_term_momentum', side: 'LONG', price: 204.10, outcome3d: '+3.18%', outcome5d: '+5.92%', type: '正式触发' }
      ],
      events: [{ date: '2026-12-17', title: '定制 ASIC 供应链电话会窗口', impact: '行业催化' }],
      financials: {
        source: 'SEC EDGAR CompanyFacts (PIT 事实还原)',
        filingRef: '10-K / 0001730168-26-000081',
        currency: 'USD',
        periods: [
          { metric: '营业收入 (Revenue)', fy26: '$64.20B', fy25: '$51.57B', yoy: '+24.5%', q3Single: '$16.88B', formula: '合并半导体方案 + 基础设施软件' },
          { metric: '经营现金流 (OCF)', fy26: '$26.40B', fy25: '$19.96B', yoy: '+32.3%', q3Single: '$7.12B', formula: 'GAAP 经营现金流（剔除并购一次性调整项）' },
          { metric: '毛利率 (Gross Margin)', fy26: '67.2%', fy25: '63.8%', yoy: '+3.4 pct', q3Single: '68.0%', formula: 'VMware 订阅高毛利拉动综合毛利' }
        ],
        peers: [
          { symbol: 'AVGO', name: '博通', pe: '38.2x', revGrowth: '+24.5%', grossMargin: '67.2%', ocfRatio: '104.2%' },
          { symbol: 'NVDA', name: '英伟达', pe: '36.4x', revGrowth: '+65.5%', grossMargin: '74.8%', ocfRatio: '85.5%' }
        ]
      },
      aiResearch: {
        citations: {
          E1: { id: 'E1', filing: '10-K (FY2026)', accession: '0001730168-26-000081', filedAt: '2026-12-04', snippet: 'AI Ethernet switching and custom XPU revenue expanded to $18.4B in FY2026 alongside VMware subscription margin expansion.' }
        },
        facts: [{ text: 'AI 以太网交换芯片与定制 XPU 年营收达 $18.4B，VMware 整合拉动毛利率提升至 67.2%。', refs: ['E1'] }],
        inferences: [{ text: '作为云厂自研 ASIC 的核心受益方，与 NVDA 存在一定的产业链对冲属性。', refs: ['E1'] }],
        bullCase: '定制算力与 1.6T 光电互联双轮驱动，现金流稳定性强 [E1]。',
        bearCase: '高负债并购结构下对利率敏感，且前三大 ASIC 客户订单存在代际波动。',
        preMortem: '若主要云客户推迟下一代自研芯片流片，高预期估值（38.2x）将面临快速回调。',
        qaPresets: [{ q: 'AVGO 与 NVDA 同时持有是否存在行业过度集中？', a: '两者均归属 AI 与数据中心核心算力链，相关性高达 0.72；在组合风控中应按同一风险因子桶计算上限。' }]
      }
    },

    TSM: {
      symbol: 'TSM',
      name: 'Taiwan Semiconductor',
      cnName: '台积电 ADR',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '半导体与算力',
      themes: ['ai-dc', 'semi-equip', 'hbm-dram'],
      price: 204.15,
      priorRefPrice: 178.90,
      changePct: 1.46,
      changeAbs: 2.94,
      volRatio: 1.18,
      atrPct: 2.42,
      rsi14: 59.0,
      regime: {
        trend: '上升趋势 (Trend Up)',
        vol: '正常波动 (Normal Vol)',
        code: 'UP_NORMAL',
        note: '先进制程 2nm 爬坡与 CoWoS 产能扩充支撑基本面，估值处于半导体链相对合理区。'
      },
      po3: { accumulationLow: 184.0, accumulationHigh: 192.5, manipulationLow: 180.0, support: 196.4, resistance: 211.0, anchorNote: '先进封装趋势支撑 $196.40' },
      plan: { entry: 201.00, stop: 194.20, target: 218.00, riskBudget: 140, accountEquity: 10000 },
      strategyMatches: [
        { id: 'structure_sweep_reclaim', name: '结构扫损收回 (structure_sweep_reclaim)', status: 'MATCH', statusLabel: '正式触发 · 已收回', oosN: 11, oosNote: 'N=11', arenaStatus: '0/6 Validated', checks: [{ ok: true, text: '回踩 $196.40 支撑收回并收阳' }, { ok: true, text: '1d 趋势维持 EMA20 上方' }] }
      ],
      confluence: [
        { tf: '1d', trend: '多头趋势', structure: '扫损收回支撑', rsi: '59.0', atr: '$4.94 (2.4%)', signal: '结构收回', bias: 'up' },
        { tf: '4h', trend: '稳步反弹', structure: '收复前低中枢', rsi: '60.5', atr: '$2.45 (1.2%)', signal: '偏多', bias: 'up' },
        { tf: '1h', trend: '震荡抬升', structure: '阶梯上沿', rsi: '57.2', atr: '$1.18 (0.6%)', signal: '中性', bias: 'neutral' },
        { tf: '15m', trend: '横盘', structure: '缩量整固', rsi: '51.4', atr: '$0.52 (0.3%)', signal: '无信号', bias: 'neutral' }
      ],
      historicalSignals: [
        { id: 'sig-tsm-1', barIndex: 91, tf: '1d', date: '2026-12-05', strategy: 'structure_sweep_reclaim', side: 'LONG', price: 198.20, outcome3d: '+2.42%', outcome5d: '+3.00%', type: '正式触发' }
      ],
      events: [{ date: '2027-01-14', title: 'Q4 法人说明会与 2027 CapEx 指引', impact: '重大指引' }],
      financials: {
        source: 'SEC EDGAR 20-F & 月度营收公告 (TWD→USD 折算标注)',
        filingRef: '20-F / 0001046179-26-000019',
        currency: 'USD (原币 TWD)',
        periods: [
          { metric: '年化营收 (USD 口径)', fy26: '$112.40B', fy25: '$88.60B', yoy: '+26.9%', q3Single: '$29.40B', formula: '按报告期均价折算，已标注汇率折算口径' },
          { metric: '毛利率 (Gross Margin)', fy26: '57.4%', fy25: '55.1%', yoy: '+2.3 pct', q3Single: '58.1%', formula: '3nm/2nm 良率提升与 CoWoS 满载' }
        ],
        peers: [
          { symbol: 'TSM', name: '台积电', pe: '23.6x', revGrowth: '+26.9%', grossMargin: '57.4%', ocfRatio: '112.0%' },
          { symbol: 'NVDA', name: '英伟达', pe: '36.4x', revGrowth: '+65.5%', grossMargin: '74.8%', ocfRatio: '85.5%' }
        ]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: '6-K Monthly Sales', accession: '0001046179-26-000112', filedAt: '2026-12-10', snippet: 'November 2026 consolidated net revenue rose 29.4% YoY driven by HPC 3nm and CoWoS advanced packaging capacity.' } },
        facts: [{ text: '2026 年 11 月合并营收同比增长 29.4%，HPC 先进制程与封装产能满载。', refs: ['E1'] }],
        inferences: [{ text: '23.6x P/E 较下游设计厂具估值折价，反映地缘与海外建厂折旧折现。', refs: ['E1'] }],
        bullCase: '无论 GPU 或 ASIC 胜出均依赖先进晶圆代工与 CoWoS，具备“卖水人”确定性 [E1]。',
        bearCase: '地缘政治尾端风险及美日欧晶圆厂折旧压力可能稀释毛利率。',
        preMortem: '若 2027 CapEx 指引大幅超预期导致自由现金流短期承压，ADR 估值可能回撤至 18x。',
        qaPresets: [{ q: '为何 TSM 财报同时标注 TWD 与 USD？', a: '遵循跨币种事实口径：原始法定财报为新台币 (TWD)，ADR 报价为美元 (USD)，系统拒绝隐式混算汇率，所有折算比率均明示披露 [E1]。' }]
      }
    },

    AAPL: {
      symbol: 'AAPL',
      name: 'Apple Inc.',
      cnName: '苹果',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '云基础设施',
      themes: ['ai-dc', 'robotics'],
      price: 244.80,
      priorRefPrice: 229.10,
      changePct: 0.42,
      changeAbs: 1.02,
      volRatio: 0.88,
      atrPct: 1.45,
      rsi14: 55.8,
      regime: { trend: '高位箱体 (Range High)', vol: '低波动 (Low Vol)', code: 'RANGE_LOW', note: '服务业务高现金流兜底，但硬件换机斜率偏平，走势偏箱体震荡。' },
      po3: { accumulationLow: 226.0, accumulationHigh: 235.0, manipulationLow: 222.5, support: 238.5, resistance: 249.5, anchorNote: '箱体下沿支撑 $238.50' },
      plan: { entry: 240.00, stop: 234.00, target: 254.00, riskBudget: 120, accountEquity: 10000 },
      strategyMatches: [
        { id: 'rsi_reversion', name: 'Wilder RSI 极端回归 (rsi_reversion)', status: 'FAIL', statusLabel: '不满足', oosN: 16, oosNote: 'N=16', arenaStatus: '已淘汰', checks: [{ ok: false, text: 'RSI 55.8 处于中轴区' }] }
      ],
      confluence: [
        { tf: '1d', trend: '高位箱体', structure: '区间中上沿', rsi: '55.8', atr: '$3.55 (1.5%)', signal: '中性持有', bias: 'neutral' },
        { tf: '4h', trend: '震荡', structure: '缩量收敛', rsi: '54.1', atr: '$1.62 (0.7%)', signal: '无信号', bias: 'neutral' },
        { tf: '1h', trend: '横盘', structure: '均线粘合', rsi: '51.8', atr: '$0.78 (0.3%)', signal: '观望', bias: 'neutral' },
        { tf: '15m', trend: '微幅整理', structure: '窄幅波动', rsi: '50.2', atr: '$0.34 (0.1%)', signal: '观望', bias: 'neutral' }
      ],
      historicalSignals: [],
      events: [{ date: '2027-01-29', title: 'FY2027 Q1 假日季财报', impact: '财报事件' }],
      financials: {
        source: 'SEC EDGAR 10-K (FY2026)',
        filingRef: '10-K / 0000320193-26-000106',
        currency: 'USD',
        periods: [
          { metric: '营业收入 (Revenue)', fy26: '$416.80B', fy25: '$391.04B', yoy: '+6.6%', q3Single: '$101.20B', formula: '产品 + 服务合并营收' },
          { metric: '经营现金流 (OCF)', fy26: '$124.50B', fy25: '$118.25B', yoy: '+5.3%', q3Single: '$30.80B', formula: '高粘性服务订阅现金流' }
        ],
        peers: [{ symbol: 'AAPL', name: '苹果', pe: '33.1x', revGrowth: '+6.6%', grossMargin: '46.8%', ocfRatio: '118.4%' }]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: '10-K (FY2026)', accession: '0000320193-26-000106', filedAt: '2026-11-02', snippet: 'Services revenue surpassed $104.2B in FY2026 with a 74.1% gross margin, offsetting moderate hardware replacement cycles.' } },
        facts: [{ text: '服务业务年营收突破 $104.2B，毛利率 74.1%，成为核心盈利护城河。', refs: ['E1'] }],
        inferences: [{ text: '当前 33.1x 市盈率相对 6.6% 营收增速偏贵，防御属性强于进攻弹性。', refs: ['E1'] }],
        bullCase: '端侧 AI 生态闭环 + 稳定回购提供极高下沿安全垫 [E1]。',
        bearCase: '反垄断诉讼对服务抽成构成中长期压制。',
        preMortem: '若大中华区出货连续两季下滑超 10%，估值将回归 25x 区间。',
        qaPresets: [{ q: '为何苹果没有出现在短线动量优先列表？', a: '当前体制为高位低波箱体 (RANGE_LOW)，量比仅 0.88x，缺乏趋势动量扩张特征。' }]
      }
    },

    MSFT: {
      symbol: 'MSFT',
      name: 'Microsoft Corp.',
      cnName: '微软',
      market: 'US',
      currency: 'USD',
      currencySymbol: '$',
      sector: '云基础设施',
      themes: ['ai-dc', 'liquid-power', 'space'],
      price: 452.30,
      priorRefPrice: 421.60,
      changePct: 1.12,
      changeAbs: 5.01,
      volRatio: 1.09,
      atrPct: 1.62,
      rsi14: 57.6,
      regime: { trend: '上升趋势 (Trend Up)', vol: '正常波动 (Normal Vol)', code: 'UP_NORMAL', note: 'Azure AI 收入增速平稳消化 CapEx 折旧，稳步修复至前高附近。' },
      po3: { accumulationLow: 418.0, accumulationHigh: 432.0, manipulationLow: 412.5, support: 441.0, resistance: 462.0, anchorNote: '前高颈线支撑 $441.00' },
      plan: { entry: 446.00, stop: 435.00, target: 472.00, riskBudget: 130, accountEquity: 10000 },
      strategyMatches: [
        { id: 'short_term_momentum', name: '短线动量延续 (short_term_momentum)', status: 'WATCH', statusLabel: '观察 · 待放量', oosN: 10, oosNote: 'N=10', arenaStatus: '0/6 Validated', checks: [{ ok: true, text: 'EMA20 与 SMA60 多头排列' }, { ok: false, text: '量比 1.09x 略低于 1.20x' }] }
      ],
      confluence: [
        { tf: '1d', trend: '多头修复', structure: '站稳均线簇', rsi: '57.6', atr: '$7.33 (1.6%)', signal: '观察', bias: 'up' },
        { tf: '4h', trend: '温和走高', structure: '回踩确认', rsi: '58.4', atr: '$3.50 (0.8%)', signal: '偏多', bias: 'up' },
        { tf: '1h', trend: '窄幅震荡', structure: '缩量', rsi: '54.0', atr: '$1.68 (0.4%)', signal: '中性', bias: 'neutral' },
        { tf: '15m', trend: '横盘', structure: '均线缠绕', rsi: '51.2', atr: '$0.72 (0.2%)', signal: '无信号', bias: 'neutral' }
      ],
      historicalSignals: [],
      events: [{ date: '2027-01-27', title: 'FY2027 Q2 财报（Azure AI 增速焦点）', impact: '财报事件' }],
      financials: {
        source: 'SEC EDGAR 10-Q (FY2027 Q1)',
        filingRef: '10-Q / 0000950170-26-114209',
        currency: 'USD',
        periods: [
          { metric: 'TTM 营收', fy26: '$284.60B', fy25: '$245.12B', yoy: '+16.1%', q3Single: '$72.40B', formula: 'Intelligent Cloud 引领增长' },
          { metric: '资本开支 (CapEx)', fy26: '$78.40B', fy25: '$55.70B', yoy: '+40.8%', q3Single: '$20.90B', formula: '数据中心与算力集群建设投入' }
        ],
        peers: [{ symbol: 'MSFT', name: '微软', pe: '32.4x', revGrowth: '+16.1%', grossMargin: '69.4%', ocfRatio: '114.2%' }]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: '10-Q (FY27 Q1)', accession: '0000950170-26-114209', filedAt: '2026-10-29', snippet: 'Azure and other cloud services revenue grew 33% YoY, with AI services contributing 12 percentage points of growth.' } },
        facts: [{ text: 'Azure 同比增长 33%，其中 AI 服务贡献 12 个百分点增速；TTM CapEx 增至 $78.4B。', refs: ['E1'] }],
        inferences: [{ text: '高资本开支对折旧率的滞后拖累仍是市场估值核心争论点。', refs: ['E1'] }],
        bullCase: '企业级 Copilot 续费率与 Azure AI 订单能见度高 [E1]。',
        bearCase: 'CapEx 回报周期拉长导致自由现金流增速落后于净利润。',
        preMortem: '若 Azure AI 增速跌破 28% 而 CapEx 维持高位，将触发估值重估。',
        qaPresets: [{ q: 'CapEx 高企会如何影响自由现金流？', a: 'TTM CapEx 同比 +40.8% 至 $78.4B，已压低短期 FCF Margin；需跟踪后续两个季度折旧与云收入的剪刀差。' }]
      }
    },

    '0700.HK': {
      symbol: '0700.HK',
      name: 'Tencent Holdings',
      cnName: '腾讯控股',
      market: 'HK',
      currency: 'HKD',
      currencySymbol: 'HK$',
      sector: '港股科技平台',
      themes: ['ai-dc'],
      price: 428.60,
      priorRefPrice: 394.20,
      changePct: 0.94,
      changeAbs: 4.00,
      volRatio: 1.12,
      atrPct: 2.15,
      rsi14: 56.4,
      regime: { trend: '温和修复 (Mean Revert)', vol: '正常波动 (Normal Vol)', code: 'RANGE_UP', note: '港股回购与视频号广告现金流提供下沿支撑，按港元原币口径展示。' },
      po3: { accumulationLow: 392.0, accumulationHigh: 410.0, manipulationLow: 386.0, support: 416.0, resistance: 444.0, anchorNote: '南向资金与回购支撑带 HK$416.0' },
      plan: { entry: 422.00, stop: 406.00, target: 458.00, riskBudget: 1200, accountEquity: 80000 },
      strategyMatches: [
        { id: 'structure_sweep_reclaim', name: '结构扫损收回 (structure_sweep_reclaim)', status: 'WATCH', statusLabel: '观察 · 箱体中轨', oosN: 9, oosNote: 'N=9 (N<10 样本不足)', arenaStatus: '0/6 Validated', checks: [{ ok: true, text: '守稳 HK$416 支撑区' }] }
      ],
      confluence: [
        { tf: '1d', trend: '温和反弹', structure: '均线多头初现', rsi: '56.4', atr: 'HK$9.21 (2.2%)', signal: '观察', bias: 'up' },
        { tf: '4h', trend: '震荡上行', structure: '抬高低点', rsi: '57.0', atr: 'HK$4.60 (1.1%)', signal: '偏多', bias: 'up' },
        { tf: '1h', trend: '盘整', structure: '缩量整理', rsi: '52.8', atr: 'HK$2.10 (0.5%)', signal: '中性', bias: 'neutral' },
        { tf: '15m', trend: '窄幅', structure: '尾盘平稳', rsi: '51.0', atr: 'HK$0.95 (0.2%)', signal: '无信号', bias: 'neutral' }
      ],
      historicalSignals: [],
      events: [{ date: '2027-03-18', title: 'FY2026 年度业绩公告', impact: '财报事件' }],
      financials: {
        source: '港交所披露易 (原币 CNY / 交易币种 HKD 明确分列)',
        filingRef: 'HKEX 2026-Q3 业绩公告',
        currency: 'HKD / CNY 财报',
        periods: [
          { metric: 'Q3 营收 (CNY)', fy26: '¥172.4B', fy25: '¥167.2B', yoy: '+8.4%', q3Single: '¥172.4B', formula: 'IFRS 合并口径（未做无标注跨币种混算）' },
          { metric: '经调整净利 (Non-IFRS)', fy26: '¥61.8B', fy25: '¥59.8B', yoy: '+14.2%', q3Single: '¥61.8B', formula: '游戏流水递延与高毛利广告驱动' }
        ],
        peers: [{ symbol: '0700.HK', name: '腾讯控股', pe: '16.8x', revGrowth: '+8.4%', grossMargin: '53.2%', ocfRatio: '122.0%' }]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: 'HKEX Q3 Results', accession: 'HKEX-00700-2026Q3', filedAt: '2026-11-13', snippet: 'Ongoing share buyback program exceeded HK$92B YTD while marketing services revenue expanded 17% YoY.' } },
        facts: [{ text: '年内累计回购超 HK$92B，营销服务营收同比增长 17%。', refs: ['E1'] }],
        inferences: [{ text: '16.8x 市盈率叠加高回购提供较强估值保护，受港股流动性折价影响波动偏收敛。', refs: ['E1'] }],
        bullCase: '高现金流回购 + 微信小店与广告商业化提升盈利质量 [E1]。',
        bearCase: '大股东减持节奏与离岸流动性收紧仍构成上沿压制。',
        preMortem: '若宏观消费疲软导致广告主缩减预算，营收增速回落至 5% 以下将压制估值修复。',
        qaPresets: [{ q: '港股与美股如何在同一账户对账？', a: '系统严格保留原币种（USD / HKD / CNY），跨币种汇总时按当日央行/市场汇率折算并标注 FX 汇率来源，不隐式相加。' }]
      }
    },

    '600519.SH': {
      symbol: '600519.SH',
      name: 'Kweichow Moutai',
      cnName: '贵州茅台',
      market: 'CN',
      currency: 'CNY',
      currencySymbol: '¥',
      sector: '消费防御与白酒',
      themes: [],
      price: 1518.40,
      priorRefPrice: 1582.00,
      changePct: -0.74,
      changeAbs: -11.30,
      volRatio: 0.92,
      atrPct: 1.58,
      rsi14: 41.2,
      regime: { trend: '弱势震荡 (Range Low)', vol: '收敛波动 (Low Vol)', code: 'RANGE_LOW', note: '处于长期价值箱体下沿，动量偏弱，适合左侧估值跟踪而非右侧追势。' },
      po3: { accumulationLow: 1465.0, accumulationHigh: 1545.0, manipulationLow: 1438.0, support: 1480.0, resistance: 1585.0, anchorNote: '股息率锚定区间 ¥1,480' },
      plan: { entry: 1485.00, stop: 1435.00, target: 1620.00, riskBudget: 1500, accountEquity: 100000 },
      strategyMatches: [
        { id: 'rsi_reversion', name: 'Wilder RSI 极端回归 (rsi_reversion)', status: 'WATCH', statusLabel: '接近观察 · 弱势下沿', oosN: 12, oosNote: 'N=12', arenaStatus: '0/6 Validated', checks: [{ ok: false, text: 'Wilder RSI(14) = 41.2 尚未跌破 30 极端阈' }] }
      ],
      confluence: [
        { tf: '1d', trend: '弱势箱体', structure: '均线下方整理', rsi: '41.2', atr: '¥24.0 (1.6%)', signal: '暂不追多', bias: 'down' },
        { tf: '4h', trend: '阴跌收敛', structure: '逼近前低支撑', rsi: '39.6', atr: '¥11.8 (0.8%)', signal: '观察支撑', bias: 'down' },
        { tf: '1h', trend: '弱势横盘', structure: '缩量', rsi: '42.0', atr: '¥5.4 (0.4%)', signal: '中性', bias: 'neutral' },
        { tf: '15m', trend: '窄幅', structure: '流动性偏淡', rsi: '43.5', atr: '¥2.3 (0.2%)', signal: '无信号', bias: 'neutral' }
      ],
      historicalSignals: [],
      events: [{ date: '2026-12-28', title: '年度经销商联谊会与 2027 投放口径', impact: '行业景气度窗口' }],
      financials: {
        source: '上交所公告 (CNY 法定口径 · A股 T+1/涨跌停规则)',
        filingRef: 'SSE-600519-2026Q3',
        currency: 'CNY',
        periods: [
          { metric: '前三季度营收', fy26: '¥132.8B', fy25: '¥123.1B', yoy: '+7.9%', q3Single: '¥43.6B', formula: '直销渠道占比 45.2%' },
          { metric: '净资产收益率 (ROE)', fy26: '34.2%', fy25: '35.8%', yoy: '-1.6 pct', q3Single: '—', formula: '高毛利现金牛特征' }
        ],
        peers: [{ symbol: '600519.SH', name: '贵州茅台', pe: '20.4x', revGrowth: '+7.9%', grossMargin: '91.6%', ocfRatio: '108.5%' }]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: 'SSE 2026 Q3 Report', accession: 'SSE-600519-2026Q3', filedAt: '2026-10-26', snippet: 'Cash dividend payout ratio commitment at >=75% of distributable net profit for 2024-2026.' } },
        facts: [{ text: '承诺 2024–2026 年常规分红率不低于 75%，毛利率维持 91.6%。', refs: ['E1'] }],
        inferences: [{ text: '批价波动决定短期市场情绪，红利兜底但趋势未确立前不宜左侧重仓。', refs: ['E1'] }],
        bullCase: '高分红率 + 稀缺品牌护城河，估值处于近十年低分位 [E1]。',
        bearCase: '商务宴请需求修复偏慢，渠道库存去化仍需时间。',
        preMortem: '若春节旺季批价继续下探，可能触发机构防御仓位再平衡。',
        qaPresets: [{ q: 'A股交易规则在策略回测中如何体现？', a: 'A股标的自动启用 T+1 限制、10% 涨跌停不可成交拦截与印花税/过户费撮合模型（统一走 execution_model.py）。' }]
      }
    },

    'BTC-USDT': {
      symbol: 'BTC-USDT',
      name: 'Bitcoin Spot',
      cnName: '比特币现货',
      market: 'CRYPTO',
      currency: 'USDT',
      currencySymbol: '$',
      sector: '数字资产现货',
      themes: [],
      price: 98420.00,
      priorRefPrice: 86250.00,
      changePct: 1.82,
      changeAbs: 1758.00,
      volRatio: 1.34,
      atrPct: 3.68,
      rsi14: 62.8,
      regime: { trend: '趋势上行 (Trend Up)', vol: '高波动 (High Vol)', code: 'UP_HIGH', note: '数据源：Binance Vision 16µs 归档 + Coinbase 公共快照（Binance REST 451 受地区限制已诚实降级）。' },
      po3: { accumulationLow: 89500, accumulationHigh: 93800, manipulationLow: 87400, support: 94200, resistance: 102000, anchorNote: '十万整数关口前整理支撑 $94,200' },
      plan: { entry: 96500, stop: 92800, target: 106000, riskBudget: 150, accountEquity: 10000 },
      strategyMatches: [
        { id: 'short_term_momentum', name: '短线动量延续 (short_term_momentum)', status: 'MATCH', statusLabel: '高波观察 · 严控仓位', oosN: 15, oosNote: 'N=15 (24/7 市场高滑点)', arenaStatus: '0/6 Validated', checks: [{ ok: true, text: '4h/1d 同步多头排列' }, { ok: false, text: '高波动下止损距离达 3.8%，需缩减仓位规模' }] }
      ],
      confluence: [
        { tf: '1d', trend: '多头趋势', structure: '逼近整数阻力', rsi: '62.8', atr: '$3,622 (3.7%)', signal: '高波观察', bias: 'up' },
        { tf: '4h', trend: '抬高波谷', structure: '放量站上中枢', rsi: '63.4', atr: '$1,740 (1.8%)', signal: '动量观察', bias: 'up' },
        { tf: '1h', trend: '震荡上行', structure: '阶梯推进', rsi: '58.9', atr: '$820 (0.8%)', signal: '偏多', bias: 'up' },
        { tf: '15m', trend: '高位换手', structure: '快节奏波动', rsi: '54.2', atr: '$390 (0.4%)', signal: '中性', bias: 'neutral' }
      ],
      historicalSignals: [
        { id: 'sig-btc-1', barIndex: 88, tf: '1d', date: '2026-12-02', strategy: 'price_volume_resonance', side: 'LONG', price: 93800, outcome3d: '+2.45%', outcome5d: '+4.18%', type: '研究观察' }
      ],
      events: [{ date: '2026-12-18', title: 'FOMC 宏观流动性窗口', impact: '24/7 高波动' }],
      financials: {
        source: '现货 ETF 净流入与链上宏观快照 (Coinbase + Binance Vision 16µs)',
        filingRef: 'DATA-PROBE-2026-12-13',
        currency: 'USDT',
        periods: [
          { metric: '30日实现波动率', fy26: '54.2%', fy25: '61.8%', yoy: '-7.6 pct', q3Single: '—', formula: '24/7 日收益率年化标准差 (365天口径)' },
          { metric: '现货 ETF 累计净流入', fy26: '$34.8B', fy25: '$28.1B', yoy: '+23.8%', q3Single: '—', formula: '美国现货 BTC ETF 公开申赎汇总' }
        ],
        peers: [{ symbol: 'BTC-USDT', name: '比特币', pe: '—', revGrowth: '—', grossMargin: '—', ocfRatio: '—' }]
      },
      aiResearch: {
        citations: { E1: { id: 'E1', filing: 'Data Source Probe', accession: 'PROBE-2026-12-13', filedAt: '2026-12-13', snippet: 'Binance Vision historical archives (16us timestamp precision) and Coinbase public feeds reachable; Binance REST API returns HTTP 451 geo-block.' } },
        facts: [{ text: '历史 K 线采用 Binance Vision 16µs 归档与 Coinbase 公共行情；Binance REST 451 已标记阻塞不强行绕过。', refs: ['E1'] }],
        inferences: [{ text: '24/7 连续交易无涨跌停与休市保护，策略必须采用波动率定仓与严格滑点假设。', refs: ['E1'] }],
        bullCase: '现货 ETF 制度化配置与宏观降息周期提供流动性支撑。',
        bearCase: '高杠杆合约资金费率过热时易出现 8–12% 闪崩清杠杆。',
        preMortem: '若美债收益率重回 4.6% 以上，风险资产同步去杠杆将击穿 $92,800 支撑。',
        qaPresets: [{ q: '为何系统不通过代理绕过 Binance REST 451？', a: '严守数据源合规与诚实边界：遇到 451 地理封锁时如实降级至可用的 Coinbase 公共通道与 Binance Vision 归档，并在设置页明示状态 [E1]。' }]
      }
    }
  };

  // Generate multi-timeframe OHLCV bars for every symbol & reconcile Wilder indicators (Single Source of Truth)
  const BAR_CONFIGS = {
    NVDA: { price: 179.42, dStart: 118.40, dMidIdx: 28, dMidPrice: 129.72, h4Start: 162.80, h4MidIdx: 38, h4MidPrice: 171.95, wStart: 94.20, wMidIdx: 44, wMidPrice: 129.72, vol: 0.024, volBase: 48200000, seed: 160 },
    SPY: { price: 603.85, dStart: 548.20, dMidIdx: 42, dMidPrice: 571.20, h4Start: 590.10, h4MidIdx: 44, h4MidPrice: 596.40, wStart: 486.00, wMidIdx: 36, wMidPrice: 542.00, vol: 0.0085, volBase: 62500000, seed: 202 },
    AVGO: { price: 218.64, dStart: 158.10, dMidIdx: 36, dMidPrice: 174.30, h4Start: 196.40, h4MidIdx: 46, h4MidPrice: 206.80, wStart: 128.00, wMidIdx: 40, wMidPrice: 168.50, vol: 0.027, volBase: 26400000, seed: 303 },
    TSM: { price: 204.15, dStart: 164.50, dMidIdx: 34, dMidPrice: 178.90, h4Start: 190.20, h4MidIdx: 50, h4MidPrice: 196.40, wStart: 136.00, wMidIdx: 38, wMidPrice: 172.00, vol: 0.021, volBase: 14800000, seed: 404 },
    AAPL: { price: 244.80, dStart: 218.40, dMidIdx: 38, dMidPrice: 229.10, h4Start: 236.20, h4MidIdx: 45, h4MidPrice: 241.00, wStart: 186.00, wMidIdx: 35, wMidPrice: 222.00, vol: 0.013, volBase: 42100000, seed: 505 },
    MSFT: { price: 452.30, dStart: 406.50, dMidIdx: 34, dMidPrice: 421.60, h4Start: 434.00, h4MidIdx: 48, h4MidPrice: 442.80, wStart: 372.00, wMidIdx: 40, wMidPrice: 418.00, vol: 0.015, volBase: 21900000, seed: 606 },
    '0700.HK': { price: 428.60, dStart: 368.00, dMidIdx: 36, dMidPrice: 394.20, h4Start: 408.00, h4MidIdx: 44, h4MidPrice: 417.50, wStart: 312.00, wMidIdx: 36, wMidPrice: 382.00, vol: 0.019, volBase: 18400000, seed: 707 },
    '600519.SH': { price: 1518.40, dStart: 1612.00, dMidIdx: 42, dMidPrice: 1582.00, h4Start: 1558.00, h4MidIdx: 48, h4MidPrice: 1536.00, wStart: 1680.00, wMidIdx: 34, wMidPrice: 1560.00, vol: 0.014, volBase: 3100000, seed: 808 },
    'BTC-USDT': { price: 98420.00, dStart: 74200.00, dMidIdx: 38, dMidPrice: 86250.00, h4Start: 91200.00, h4MidIdx: 46, h4MidPrice: 94800.00, wStart: 61500.00, wMidIdx: 38, wMidPrice: 81400.00, vol: 0.031, volBase: 31200, seed: 909 }
  };

  Object.keys(BAR_CONFIGS).forEach(function (sym) {
    const o = SYMBOLS[sym];
    o.bars = makeMultiTf(BAR_CONFIGS[sym]);
    const b1d = o.bars['1d'][o.bars['1d'].length - 1];
    if (b1d) {
      if (b1d.rsi14 != null) o.rsi14 = b1d.rsi14;
      if (b1d.atr14 != null) {
        o.atrPct = Number(((b1d.atr14 / Math.max(0.01, b1d.close)) * 100).toFixed(2));
      }
      // Keep NVDA prose references aligned to true computed Wilder series
      if (sym === 'NVDA' && b1d.ema20 != null && b1d.sma60 != null && b1d.rsi14 != null) {
        o.regime.note = `收盘站稳 Wilder EMA20 ($${b1d.ema20.toFixed(2)}) 与 SMA60 ($${b1d.sma60.toFixed(2)})，4h 处于 PO3 扩张延续段；前序实证锚点 $129.72 位于累积区上沿。`;
        if (o.strategyMatches[0] && o.strategyMatches[0].checks[0]) {
          o.strategyMatches[0].checks[0].text = `1d 收盘 > Wilder EMA20 ($${b1d.ema20.toFixed(2)}) 且 4h 抬高波谷`;
        }
        if (o.strategyMatches[3] && o.strategyMatches[3].checks[0]) {
          o.strategyMatches[3].checks[0].text = `当前 Wilder RSI(14) = ${b1d.rsi14.toFixed(1)}，远高于超卖触发阈 ≤30.0`;
        }
      }
    }
    // Reconcile every timeframe row in Multi-TF Resonance Matrix to exact Wilder bar values
    (o.confluence || []).forEach(function (c) {
      const series = o.bars[c.tf];
      if (!series || !series.length) return;
      const lb = series[series.length - 1];
      if (lb.rsi14 != null) c.rsi = lb.rsi14.toFixed(1);
      if (lb.atr14 != null) {
        const pct = ((lb.atr14 / Math.max(0.01, lb.close)) * 100).toFixed(1);
        const atrNum = lb.atr14 >= 1000
          ? Math.round(lb.atr14).toLocaleString('en-US')
          : lb.atr14.toFixed(2);
        c.atr = `${o.currencySymbol}${atrNum} (${pct}%)`;
      }
    });
  });

  /* Workspace 01: Today Delta Feed (Actionable P0/P1 changes since last session) */
  const TODAY_DELTAS = [
    {
      id: 'delta-1',
      priority: 'P0',
      category: '计划接近/触发',
      symbol: 'TSM',
      title: 'TSM 1d 触发结构扫损收回 (structure_sweep_reclaim) 信号',
      detail: '收盘 $204.15 站稳 $196.40 支撑收回位，距离预设入场区 $201.00 仅 +1.57%；需人工确认风险预算。',
      timestamp: '2026-12-11 21:00 UTC',
      targetWorkspace: 'opportunities',
      targetSymbol: 'TSM',
      targetDockTab: 'regime',
      actionLabel: '去机会中心确认'
    },
    {
      id: 'delta-2',
      priority: 'P0',
      category: '自选结构变化',
      symbol: 'NVDA',
      title: 'NVDA 1d/4h 双周期进入动量延续观察区（$179.42 · +2.34%）',
      detail: 'Wilder EMA20 ($171.86) 与 Bar-Proxy VPOC ($173.40) 形成下方支撑；注意 6 家族竞技场 0/6 Validated，仅作研究计划跟踪。',
      timestamp: '2026-12-11 21:00 UTC',
      targetWorkspace: 'research',
      targetSymbol: 'NVDA',
      targetDockTab: 'regime',
      actionLabel: '打开证券研究'
    },
    {
      id: 'delta-3',
      priority: 'P0',
      category: '风险预警',
      symbol: 'NVDA',
      title: '半导体与算力主题在模拟组合集中度达 58.4%（超过 45% 软阈值）',
      detail: 'NVDA + AVGO + TSM 相关性 0.72；建议在组合配置工坊检视 Risk-Parity 或风险预算上限方案。',
      timestamp: '2026-12-11 20:45 UTC',
      targetWorkspace: 'portfolio',
      targetSymbol: 'NVDA',
      targetDockTab: 'regime',
      actionLabel: '检视组合风险'
    },
    {
      id: 'delta-4',
      priority: 'P1',
      category: '即将财报与宏观事件',
      symbol: 'SPY',
      title: '7 日内窗口：FOMC 议息会议 (12-18) 与四巫日 OPEX (12-19)',
      detail: 'VIX 当前 15.80，历史 FOMC 周隐含波动率均值抬升 +18%；建议检查未对冲短线止损距离。',
      timestamp: '2026-12-11 19:30 UTC',
      targetWorkspace: 'research',
      targetSymbol: 'SPY',
      targetDockTab: 'ai',
      actionLabel: '查看宏观证据'
    },
    {
      id: 'delta-5',
      priority: 'P1',
      category: '到期判断验真',
      symbol: 'AVGO',
      title: '1 条冻结方向判断已满 5 交易日结算窗口 (AVGO 看多 · +5.92%)',
      detail: '2026-11-30 冻结的 AVGO 方向判断已达到 5 日自动结算点，纯方向命中且未触发止损，已归档至扩展记分卡。',
      timestamp: '2026-12-11 18:10 UTC',
      targetWorkspace: 'opportunities',
      targetSymbol: 'AVGO',
      targetSubTab: 'scorecard',
      actionLabel: '查看方向记分卡'
    }
  ];

  /* Workspace 04: Strategy Lab — 6-Family Arena (Honest 0/6 Validated) & Mortality Log */
  const STRATEGY_ARENA = [
    {
      id: 'short_term_momentum',
      name: '短线动量延续 (short_term_momentum)',
      family: '动量家族',
      smoothing: 'Wilder EMA20 / Wilder ATR14',
      oosTrades: 42,
      winRate: '47.6%',
      netExpectancy: '+0.14R',
      sharpeIs: '1.38',
      sharpeOos: '0.62',
      maxDd: '-18.4%',
      verdict: 'ELIMINATED',
      reason: 'WFO 样本外夏普衰减 55.1% (>35% 淘汰线)，且 15bps 滑点下期望降至 +0.02R'
    },
    {
      id: 'price_volume_resonance',
      name: '量价结构共振 (price_volume_resonance)',
      family: '量价家族',
      smoothing: 'Bar-Proxy VPOC + 20D Vol Ratio',
      oosTrades: 29,
      winRate: '51.7%',
      netExpectancy: '+0.09R',
      sharpeIs: '1.24',
      sharpeOos: '0.51',
      maxDd: '-14.2%',
      verdict: 'ELIMINATED',
      reason: '高滑点 (15bps) + 跳空开盘同根裁定后 3 日持有净期望转负 (-0.06R)'
    },
    {
      id: 'structure_sweep_reclaim',
      name: '结构扫损收回 (structure_sweep_reclaim)',
      family: '价格行为家族',
      smoothing: 'Closed-Bar PO3 Pivot + Wilder ATR',
      oosTrades: 34,
      winRate: '44.1%',
      netExpectancy: '+0.11R',
      sharpeIs: '1.19',
      sharpeOos: '0.58',
      maxDd: '-21.6%',
      verdict: 'ELIMINATED',
      reason: '单边下跌体制下连续扫损，最大回撤 -21.6% 超出 18% 硬门槛'
    },
    {
      id: 'rsi_reversion',
      name: 'Wilder RSI 极端回归 (rsi_reversion)',
      family: '均值回归家族',
      smoothing: 'Wilder RSI14 (strictly null warmup)',
      oosTrades: 58,
      winRate: '55.2%',
      netExpectancy: '-0.08R',
      sharpeIs: '0.94',
      sharpeOos: '-0.21',
      maxDd: '-26.8%',
      verdict: 'ELIMINATED',
      reason: '强趋势行情下逆势接刀尾端亏损极大，负期望直接淘汰'
    },
    {
      id: 'trend_breakout',
      name: '唐奇安通道突破 (trend_breakout)',
      family: '趋势跟踪家族',
      smoothing: '20D/10D Closed-Bar Donchian',
      oosTrades: 38,
      winRate: '36.8%',
      netExpectancy: '+0.06R',
      sharpeIs: '1.08',
      sharpeOos: '0.44',
      maxDd: '-22.9%',
      verdict: 'ELIMINATED',
      reason: '震荡市假突破磨损严重，扣除统一手续费与滑点后收益风险比未达标'
    },
    {
      id: 'volatility_squeeze',
      name: '波动率压缩释放 (volatility_squeeze)',
      family: '波动率家族',
      smoothing: 'Wilder ATR14 / BB Width 20',
      oosTrades: 21,
      winRate: '42.9%',
      netExpectancy: '+0.04R',
      sharpeIs: '1.12',
      sharpeOos: '0.36',
      maxDd: '-16.5%',
      verdict: 'ELIMINATED',
      reason: '有效样本数偏低 (N=21) 且跨市场迁移（港股/A股）失效'
    }
  ];

  const STRATEGY_MORTALITY_LOG = [
    { date: '2026-12-11', id: 'short_term_momentum v2.4', stage: 'WFO 样本外验证', cause: '样本外夏普衰减 55.1%，未通过过拟合检验，降级为研究观察。' },
    { date: '2026-12-09', id: 'price_volume_resonance v1.8', stage: '成本敏感性消融', cause: '将滑点由 5bps 提至 15bps 后 3 日持有期望跌至 -0.06R，记录墓志铭。' },
    { date: '2026-12-06', id: 'rsi_reversion v3.1', stage: '体制切片回测', cause: '在 Trend Up/Down 单边市出现 -26.8% 回撤，禁止全市场无条件启用。' },
    { date: '2026-12-02', id: 'structure_sweep_reclaim v2.0', stage: '同根跳空裁定复核', cause: '按保守规则修正同根止损止盈冲突后，净胜率由 52% 降至 44.1%，未能达标。' }
  ];

  const HOLDING_HORIZON_COMPARISON = {
    '1d': [
      { horizon: '1 根 K 线 (1D)', trades: 42, winRate: '50.0%', avgRet: '+0.38%', netExp: '+0.08R', maxDd: '-12.4%', feeDrag: '-0.18%' },
      { horizon: '3 根 K 线 (3D)', trades: 42, winRate: '47.6%', avgRet: '+0.92%', netExp: '+0.14R', maxDd: '-16.8%', feeDrag: '-0.18%' },
      { horizon: '5 根 K 线 (5D)', trades: 42, winRate: '45.2%', avgRet: '+1.24%', netExp: '+0.11R', maxDd: '-18.4%', feeDrag: '-0.18%' }
    ],
    '4h': [
      { horizon: '1 根 K 线 (4H)', trades: 96, winRate: '48.9%', avgRet: '+0.14%', netExp: '+0.02R', maxDd: '-15.2%', feeDrag: '-0.41%' },
      { horizon: '3 根 K 线 (12H)', trades: 96, winRate: '46.9%', avgRet: '+0.41%', netExp: '+0.07R', maxDd: '-19.1%', feeDrag: '-0.41%' },
      { horizon: '5 根 K 线 (20H)', trades: 96, winRate: '44.8%', avgRet: '+0.56%', netExp: '+0.05R', maxDd: '-21.4%', feeDrag: '-0.41%' }
    ]
  };

  const CAUSAL_TF_COMPARISON = [
    { mode: '仅 1d 日线入场', returnPct: '+18.4%', maxDd: '-18.4%', sharpe: '0.62', trades: 42, note: '信号少但过滤日内噪音；回撤受隔夜跳空影响' },
    { mode: '仅 4h 周期入场', returnPct: '+11.2%', maxDd: '-21.4%', sharpe: '0.41', trades: 96, note: '换手率 2.3x，手续费与滑点拖累显著' },
    { mode: '1d+4h 因果联合过滤', returnPct: '+16.8%', maxDd: '-13.1%', sharpe: '0.78', trades: 28, note: '严格仅用已收盘 1d 体制约束 4h 入场，最大回撤收窄 5.3 pct（仍未过门禁）' }
  ];

  /* Workspace 05: Opportunities Center + Extended Direction Scorecard */
  const INITIAL_OPPORTUNITIES = [
    {
      id: 'opp-1',
      symbol: 'TSM',
      tf: '1d',
      barIndex: 91,
      category: '正式信号',
      strategy: 'structure_sweep_reclaim',
      lifecycle: 'triggered',
      lifecycleLabel: '正式触发',
      triggerPrice: 198.20,
      currentPrice: 204.15,
      entry: 201.00,
      stop: 194.20,
      target: 218.00,
      rr: '2.50R',
      oosN: 'N=11 · 0/6 Validated',
      note: '已收盘日线扫损 $196.40 后阳线收回；需人工核对 1 月法说会事件窗口。',
      createdAt: '2026-12-11 21:00 UTC'
    },
    {
      id: 'opp-2',
      symbol: 'NVDA',
      tf: '4h',
      barIndex: 534,
      category: '研究观察',
      strategy: 'short_term_momentum',
      lifecycle: 'near',
      lifecycleLabel: '接近触发',
      triggerPrice: 176.50,
      currentPrice: 179.42,
      entry: 176.50,
      stop: 169.00,
      target: 194.00,
      rr: '2.33R',
      oosN: 'N=8 (N<10 样本不足)',
      note: '4h 动量与 Bar-Proxy VPOC 共振；策略处于竞技场观察态，不可自动下单。',
      createdAt: '2026-12-11 20:00 UTC'
    },
    {
      id: 'opp-3',
      symbol: 'AVGO',
      tf: '1d',
      barIndex: 86,
      category: '正式信号',
      strategy: 'price_volume_resonance',
      lifecycle: 'plan',
      lifecycleLabel: '已确认计划',
      triggerPrice: 214.20,
      currentPrice: 218.64,
      entry: 212.00,
      stop: 202.50,
      target: 234.00,
      rr: '2.32R',
      oosN: 'N=7 (N<10 样本不足)',
      note: '已由用户人工确认计划，等待回踩 $212.00 附近执行；预设风险预算 $150。',
      createdAt: '2026-12-10 21:00 UTC'
    },
    {
      id: 'opp-4',
      symbol: '600519.SH',
      tf: '1d',
      barIndex: 88,
      category: '风险止损',
      strategy: 'rsi_reversion',
      lifecycle: 'watch',
      lifecycleLabel: '观察',
      triggerPrice: 1480.00,
      currentPrice: 1518.40,
      entry: 1485.00,
      stop: 1435.00,
      target: 1620.00,
      rr: '2.70R',
      oosN: 'N=12 · 趋势下沿风控',
      note: '弱势箱体尚未见底，仅跟踪 ¥1,480 支撑与风险警戒线，严禁提前重仓。',
      createdAt: '2026-12-11 07:00 UTC'
    },
    {
      id: 'opp-5',
      symbol: 'BTC-USDT',
      tf: '4h',
      barIndex: 492,
      category: '研究观察',
      strategy: 'short_term_momentum',
      lifecycle: 'expired',
      lifecycleLabel: '失效过期',
      triggerPrice: 93800.00,
      currentPrice: 98420.00,
      entry: 94200.00,
      stop: 90800.00,
      target: 101500.00,
      rr: '2.15R',
      oosN: 'N=15 · 超过 3 根未回踩',
      note: '价格直接脱离入场区 +4.9%，超过设定有效期自动失效归档。',
      createdAt: '2026-12-08 16:00 UTC'
    }
  ];

  const INITIAL_FORECASTS = [
    {
      id: 'fc-1',
      date: '2026-11-30',
      symbol: 'AVGO',
      tf: '1d',
      direction: '看多 (UP)',
      entryPrice: 204.10,
      bar1: '命中 (+1.1%)',
      bar3: '命中 (+3.2%)',
      bar5: '命中 (+5.9%)',
      bar12: '进行中',
      day1to5: '+5.92% (未触止损)',
      triggered: true,
      netExp: '+1.64R',
      status: '已到期 (5D)'
    },
    {
      id: 'fc-2',
      date: '2026-12-03',
      symbol: 'NVDA',
      tf: '1d',
      direction: '看多 (UP)',
      entryPrice: 171.95,
      bar1: '平盘 (Tie 0.0%)',
      bar3: '命中 (+2.9%)',
      bar5: '命中 (+4.3%)',
      bar12: '进行中',
      day1to5: '+4.34% (未触止损)',
      triggered: true,
      netExp: '+1.18R',
      status: '已到期 (5D)'
    },
    {
      id: 'fc-3',
      date: '2026-12-04',
      symbol: '600519.SH',
      tf: '1d',
      direction: '中性 (NEUTRAL)',
      entryPrice: 1532.00,
      bar1: '中性 (-0.3%)',
      bar3: '中性 (-0.6%)',
      bar5: '中性 (-0.9%)',
      bar12: '进行中',
      day1to5: '-0.89% (独立计入中性组)',
      triggered: false,
      netExp: '0.00R (未触发)',
      status: '已到期 (5D)'
    },
    {
      id: 'fc-4',
      date: '2026-12-06',
      symbol: 'TSM',
      tf: '4h',
      direction: '看多 (UP)',
      entryPrice: 199.40,
      bar1: '未中 (-0.8%)',
      bar3: '命中 (+1.6%)',
      bar5: '命中 (+2.4%)',
      bar12: '命中 (+2.4%)',
      day1to5: '+2.38%',
      triggered: true,
      netExp: '+0.68R',
      status: '已到期 (5D)'
    }
  ];

  /* Workspace 06: Portfolio 3-Book Architecture (Hard Separation!) */
  const PORTFOLIO_BOOKS = {
    local_paper: {
      id: 'local_paper',
      name: '本地模拟盘 (local_paper)',
      badge: '模拟盘 · execution_model 统一费率',
      currency: 'USD',
      equity: 10642.80,
      cash: 3420.50,
      marketValue: 7222.30,
      twrPct: '+6.43%',
      twrNote: '已剔除外部出入金并还原分红拆股',
      maxDdPct: '-4.12%',
      sharpe: '1.14',
      holdings: [
        { symbol: 'NVDA', name: '英伟达', shares: 16, avgCost: 164.20, price: 179.42, value: 2870.72, weight: 27.0, pnlAbs: 243.52, pnlPct: 9.27, theme: 'AI与数据中心' },
        { symbol: 'AVGO', name: '博通', shares: 9, avgCost: 204.50, price: 218.64, value: 1967.76, weight: 18.5, pnlAbs: 127.26, pnlPct: 6.91, theme: '光通信与互联' },
        { symbol: 'TSM', name: '台积电', shares: 7, avgCost: 196.80, price: 204.15, value: 1429.05, weight: 13.4, pnlAbs: 51.45, pnlPct: 3.73, theme: '半导体设备' },
        { symbol: 'SPY', name: '标普 500 ETF', shares: 1.58, avgCost: 592.00, price: 603.85, value: 954.77, weight: 9.0, pnlAbs: 18.72, pnlPct: 2.00, theme: '大盘核心基准' }
      ],
      themeConcentration: [
        { name: 'AI 与半导体算力链 (NVDA+AVGO+TSM)', pct: 58.9, limit: 45.0, warn: true },
        { name: '大盘核心基准 (SPY)', pct: 9.0, limit: 50.0, warn: false },
        { name: '美元现金储备', pct: 32.1, limit: 100.0, warn: false }
      ]
    },
    manual_imported: {
      id: 'manual_imported',
      name: '手工/CSV 导入 (manual_imported)',
      badge: 'A06 审计对账账本 · 严禁与模拟盘混算',
      currency: 'USD',
      equity: 1010.00,
      cash: 704.00,
      marketValue: 306.00,
      twrPct: '+1.00%',
      twrNote: 'A06 基准校验样本：现金 $704 + 3 股 NVDA（历史导入成本/净值口径 $306）= 净值 $1,010；幂等去重已通过。',
      maxDdPct: '-1.80%',
      sharpe: '— (样本期不足)',
      holdings: [
        { symbol: 'NVDA', name: '英伟达 (A06 核对仓)', shares: 3, avgCost: 98.67, price: 102.00, value: 306.00, weight: 30.3, pnlAbs: 10.00, pnlPct: 3.38, theme: 'AI与数据中心' }
      ],
      themeConcentration: [
        { name: 'AI与数据中心 (NVDA 3 股)', pct: 30.3, limit: 45.0, warn: false },
        { name: '现金余额 ($704.00)', pct: 69.7, limit: 100.0, warn: false }
      ]
    },
    broker_readonly: {
      id: 'broker_readonly',
      name: '券商只读快照 (broker_readonly)',
      badge: '只读未连接 · 实盘已锁闭',
      currency: 'USD',
      equity: 0.00,
      cash: 0.00,
      marketValue: 0.00,
      twrPct: '—',
      twrNote: '当前未连接任何外部实盘券商 API；所有实盘下单通道默认物理锁闭 (LIVE_LOCKED_OFF)。',
      maxDdPct: '—',
      sharpe: '—',
      holdings: [],
      themeConcentration: []
    }
  };

  const ALLOCATION_METHODS = [
    {
      id: 'equal_weight',
      name: '等权配置 (Equal-Weight)',
      weights: { NVDA: '25.0%', AVGO: '25.0%', TSM: '25.0%', SPY: '25.0%' },
      estVol: '26.4%',
      turnoverCost: '0.24% ($25.5)',
      feasible: true,
      note: '最简基准；但半导体三只标的合计仍占 75%，相关性分散不足。'
    },
    {
      id: 'risk_parity',
      name: '风险平价 (Risk-Parity)',
      weights: { NVDA: '15.2%', AVGO: '13.8%', TSM: '19.4%', SPY: '51.6%' },
      estVol: '15.8%',
      turnoverCost: '0.42% ($44.7)',
      feasible: true,
      note: '按倒数波动率均衡风险贡献，显著降低半导体单一波动暴露。'
    },
    {
      id: 'vol_target',
      name: '目标波动率 (Vol-Target 12%)',
      weights: { NVDA: '11.4%', AVGO: '10.2%', TSM: '14.6%', SPY: '38.8% + 现金 25.0%' },
      estVol: '12.0%',
      turnoverCost: '0.38% ($40.4)',
      feasible: true,
      note: '自动引入 25% 现金缓冲控制组合年化波动率不超过 12.0%。'
    },
    {
      id: 'constrained_budget',
      name: '受限风险预算 (单一行业 ≤40% + 最低现金 20%)',
      weights: { NVDA: '14.0%', AVGO: '12.0%', TSM: '14.0%', SPY: '40.0% + 现金 20.0%' },
      estVol: '14.2%',
      turnoverCost: '0.46% ($49.0)',
      feasible: false,
      infeasibleNote: '若同时要求“单只最低权重 ≥20%”与“半导体行业合计 ≤40%”，求解器严格返回不可行 (Infeasible) 并拒绝伪造权重；当前已放宽单只下限后给出次优解。'
    }
  ];

  const PNL_CALENDAR = [
    { day: '11-18', pnl: 84.2 }, { day: '11-19', pnl: -42.5 }, { day: '11-20', pnl: 116.0 },
    { day: '11-21', pnl: 32.4 }, { day: '11-22', pnl: 0 }, { day: '11-25', pnl: -68.1 },
    { day: '11-26', pnl: 95.8 }, { day: '11-27', pnl: 44.0 }, { day: '11-29', pnl: 18.5 },
    { day: '12-02', pnl: 128.4 }, { day: '12-03', pnl: -29.0 }, { day: '12-04', pnl: 62.1 },
    { day: '12-05', pnl: 142.6 }, { day: '12-06', pnl: -51.2 }, { day: '12-09', pnl: 39.4 },
    { day: '12-10', pnl: 76.0 }, { day: '12-11', pnl: 112.5 }
  ];

  const INITIAL_TRADES = [
    {
      id: 'tr-101',
      book: 'local_paper',
      date: '2026-12-03',
      symbol: 'NVDA',
      tf: '1d',
      barIndex: 89,
      side: 'BUY',
      shares: 16,
      entryPrice: 171.95,
      exitPrice: 179.42,
      status: '持仓中',
      fees: '$4.12 (0.15%)',
      mae: '-1.42%',
      mfe: '+5.18%',
      pnlAbs: '+$115.40',
      attribution: 'price_volume_resonance',
      frozenSnapshot: '入场时 1d EMA20=$165.40, RSI14=56.2, ATR=$5.28, 计划止损=$164.00（原始快照不可篡改）',
      postNotes: ['按计划分批在 Bar-Proxy VPOC 附近承接，遵守单笔风险 ≤1.5%。']
    },
    {
      id: 'tr-102',
      book: 'local_paper',
      date: '2026-11-30',
      symbol: 'AVGO',
      tf: '1d',
      barIndex: 86,
      side: 'BUY',
      shares: 9,
      entryPrice: 204.50,
      exitPrice: 218.64,
      status: '持仓中',
      fees: '$2.76 (0.15%)',
      mae: '-0.85%',
      mfe: '+7.10%',
      pnlAbs: '+$124.50',
      attribution: 'short_term_momentum',
      frozenSnapshot: '入场时 1d 放量突破前高，ATR=$6.92，计划止损=$194.00（原始快照不可篡改）',
      postNotes: ['突破顺畅，计划在 $224 附近观察量价滞涨并上移跟踪止损。']
    },
    {
      id: 'tr-103',
      book: 'local_paper',
      date: '2026-11-24',
      symbol: 'SPY',
      tf: '1d',
      barIndex: 82,
      side: 'BUY',
      shares: 4,
      entryPrice: 591.40,
      exitPrice: 599.20,
      status: '已平仓',
      fees: '$3.55 (0.15%)',
      mae: '-0.48%',
      mfe: '+1.68%',
      pnlAbs: '+$27.65',
      attribution: '未归因',
      frozenSnapshot: '手工临盘建立大盘对冲底仓，未绑定策略 ID（保留“未归因”诚实标记）',
      postNotes: ['复盘结论：临时主观开仓虽小幅盈利但缺少预设目标，后续应先写交易计划再执行。']
    },
    {
      id: 'tr-201',
      book: 'manual_imported',
      date: '2026-09-22',
      symbol: 'NVDA',
      tf: '1d',
      barIndex: 28,
      side: 'BUY',
      shares: 3,
      entryPrice: 98.67,
      exitPrice: 102.00,
      status: 'A06 导入核对',
      fees: '$0.00 (CSV 原值)',
      mae: '-2.10%',
      mfe: '+4.80%',
      pnlAbs: '+$10.00',
      attribution: '未归因',
      frozenSnapshot: 'CSV 幂等导入记录 #A06-001：现金 $704 + 3 股 NVDA = 净值 $1,010（原始快照不可篡改）',
      postNotes: ['用于验证手工账本与本地模拟盘彻底物理隔离。']
    }
  ];

  const INITIAL_HYPOTHESES = [
    {
      id: 'hyp-1',
      symbol: 'NVDA',
      createdAt: '2026-12-03',
      thesis: 'Blackwell 机柜级交付爬坡带动 Q3/Q4 经营现金流维持高转化，且毛利率守住 73% 上方。',
      invalidation: '若单季 GAAP 毛利率跌破 72.5% 或前四大云客户下调 2027 CapEx 指引，则立即作废。',
      status: '有效追踪中',
      evidenceRef: 'E1, E3'
    },
    {
      id: 'hyp-2',
      symbol: 'TSM',
      createdAt: '2026-12-05',
      thesis: 'CoWoS 封装产能满载对冲下游 GPU vs ASIC 路线分化，ADR 估值具备相对安全垫。',
      invalidation: '1 月法说会 2027 毛利率指引跌破 54% 或月度营收 YoY 跌破 15%。',
      status: '有效追踪中',
      evidenceRef: 'E1'
    }
  ];

  /* Workspace Settings: Live 2026-12-13 Data Source Probe Results */
  const DATA_SOURCES = [
    { name: 'SEC EDGAR CompanyFacts / Submissions', domain: '美股法定财报 (10-K/10-Q/20-F)', quota: '免费 · 10 req/s (User-Agent)', status: 'OK', latency: '214 ms', note: '2026-12-13 实测连通，支持 PIT 事实还原' },
    { name: 'yfinance / Alpaca IEX 历史行情', domain: '美股 / ETF 历史 K 线', quota: '免费额度 · 本地 Parquet 缓存', status: 'OK', latency: '310 ms', note: '已收盘 K 线校验通过，未收盘盘中仅作独立估算' },
    { name: 'CBOE CDN (VIX / 波动率曲面)', domain: '隐含波动率基准', quota: '免费公开直连', status: 'OK', latency: '148 ms', note: '2026-12-13 实测正常 (VIX 15.80)' },
    { name: 'US Treasury Fiscal Data', domain: '美债 2Y/10Y 收益率曲线', quota: '免费官方开放接口', status: 'OK', latency: '192 ms', note: '2026-12-13 实测正常 (US10Y 4.24%)' },
    { name: 'Binance Vision Archive (16µs)', domain: '加密现货历史归档', quota: '免费 S3 公开归档', status: 'OK', latency: '165 ms', note: '2026-12-13 实测正常，支持 16µs 时间戳精度解析' },
    { name: 'Coinbase Public Market API', domain: '加密现货参考行情', quota: '免费公开接口', status: 'OK', latency: '184 ms', note: '2026-12-13 实测正常，作为 Binance REST 降级主源' },
    { name: 'Stooq 日线 CSV 通道', domain: '备用全球日线', quota: '免费', status: 'BLOCKED', latency: '—', note: '2026-12-13 实测触发反爬拦截 (Anti-Bot)，已自动降级停用，绝不伪造数据' },
    { name: 'Binance REST API (api.binance.com)', domain: '加密实时 REST', quota: '免费', status: 'BLOCKED', latency: 'HTTP 451', note: '2026-12-13 实测返回 HTTP 451 地区访问限制，已诚实标记阻塞并切至 Coinbase + Vision' }
  ];

  const WORKSPACE_PRESETS = {
    daily: { label: '日常看盘', workspace: 'today', symbol: 'NVDA', tf: '1d', split: false, density: 'compact' },
    us_short: { label: '美股短线', workspace: 'research', symbol: 'NVDA', tf: '4h', split: true, density: 'compact' },
    semi: { label: '半导体产业', workspace: 'market', symbol: 'NVDA', theme: 'ai-dc', tf: '1d', split: false, density: 'compact' },
    long_research: { label: '长线投研', workspace: 'research', symbol: 'NVDA', tf: '1d', dockTab: 'financials', split: false, density: 'cozy' },
    strat_dev: { label: '策略开发', workspace: 'strategy', symbol: 'NVDA', tf: '1d', split: false, density: 'compact' }
  };

  /* Desktop-Native Upgrade A: Local Background Task Center */
  const INITIAL_LOCAL_TASKS = [
    {
      id: 'task-sync-us4h',
      title: '美股 4h Parquet 增量补齐',
      worker: '后台计算进程 #1 · 本地 Parquet 分区写入',
      status: 'running',
      progress: 68,
      elapsed: '4.8s',
      requiresNetwork: true,
      detail: '补齐 US Top-86 标的近 14 根缺失 4h 已收盘 K 线 · WAL 事务校验开启'
    },
    {
      id: 'task-scan-500',
      title: '500 股多策略扫描',
      worker: '后台计算进程 #2 · 纯离线多核计算',
      status: 'queued',
      progress: 0,
      elapsed: '排队中',
      requiresNetwork: false,
      detail: '基于本地 Parquet 快照执行 6 策略家族 Wilder 统一口径扫描（零联网依赖）'
    },
    {
      id: 'task-sec-xbrl',
      title: 'SEC XBRL PIT 刷新',
      worker: '后台计算进程 #1 · EDGAR CompanyFacts',
      status: 'completed',
      progress: 100,
      elapsed: '2.1s',
      requiresNetwork: true,
      detail: 'NVDA / AVGO / TSM / AAPL / MSFT 单季 YTD 相减还原与引用锚点校验通过'
    }
  ];

  /* Desktop-Native Upgrade A: Categorized Shortcut Cheatsheet */
  const SHORTCUT_GROUPS = [
    {
      group: '全局桌面导航与检索',
      items: [
        { keys: ['⌘K', '/'], desc: '打开全局命令面板与跨市场标的检索' },
        { keys: ['⌘1–6'], desc: '快速切换核心工作区（支持 Ctrl/Alt+1–6）' },
        { keys: ['?'], desc: '打开 / 关闭本快捷键速查面板' },
        { keys: ['ESC'], desc: '关闭当前浮层弹窗，或退出图表聚焦全屏' }
      ]
    },
    {
      group: '证券研究与防前视回放',
      items: [
        { keys: ['1–5'], desc: '快速切换 K 线周期：1=15m · 2=1h · 3=4h · 4=1d · 5=1w' },
        { keys: ['R'], desc: '开启 / 退出防前视回放模式 (Anti-Lookahead Barrier)' },
        { keys: ['←', '→'], desc: '回放模式下逐根后退 / 推进已收盘 K 线' },
        { keys: ['F'], desc: '切换图表聚焦全屏（隐藏左右停靠与底部面板）' },
        { keys: ['Alt+[', 'Alt+]'], desc: '在已打开的多标的标签页之间左右循环切换' }
      ]
    },
    {
      group: '市场筛选表与自选键盘流',
      items: [
        { keys: ['J', 'K'], desc: '在市场筛选表中向下 / 向上移动高亮选中行' },
        { keys: ['Enter'], desc: '直接打开当前选中标的进入证券研究工作区' }
      ]
    }
  ];

  /* Upgrade B: Persistent 5-Pillar Comparable Strategy Library (6 Core Families · Honest 0/6 Validated) */
  const COMPARABLE_STRATEGIES = [
    {
      id: 'A1_TSMOM_EMA_ADX',
      legacyTemplateId: 'short_term_momentum',
      title: '时序动量 EMA+ADX',
      family: 'A1 趋势动量家族',
      smoothing: 'Wilder EMA20 / Wilder ADX14 / Wilder ATR14',
      builderPreset: { id: 'short_term_momentum', tf: '1d', emaPeriod: 20, volRatioMin: 1.2, atrStopMult: 1.5, slippageBps: 5 },
      sample: {
        universe: 'US 流动性 Top-50 (NVDA/SPY/AVGO 等)',
        timeframe: '1d 主结构 + 4h 因果入场',
        dateRange: '2021-01 ~ 2026-12',
        totalTrades: 142,
        oosTrades: 42,
        parquetFingerprint: 'pq_us_20261211_a8f3'
      },
      cost: {
        grossReturn: '+31.4%',
        netReturn: '+22.8%',
        costDrag: '-8.6%',
        stress1x: '+0.14R',
        stress2x: '+0.07R',
        stress3x: '-0.02R',
        breakevenMult: '2.6×',
        breakevenVal: 2.6
      },
      oos: {
        sharpeIs: '1.38',
        sharpeOos: '0.62',
        decayPct: '-55.1%',
        wfPassRate: '3/5 折 (60%)',
        nTrials: 18,
        maxDd: '-18.4%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'strong', exp: '+0.31R' },
        { key: 'upHighVol', label: '上行高波', status: 'neutral', exp: '+0.10R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'weak', exp: '-0.14R' },
        { key: 'downTrend', label: '下行趋势', status: 'weak', exp: '-0.22R' }
      ],
      bestRegime: '上行常态',
      failRegime: '震荡低波 / 下行趋势',
      forward: {
        days: 45,
        trades: 11,
        slippageDriftBps: '+2.4 bps',
        driftVal: 2.4,
        forwardNetR: '+0.09R',
        verdictCode: 'WATCH',
        verdictLabel: '观察 WATCH',
        validated: false,
        note: '仅在上行常态体制维持正期望；OOS 夏普衰减 55.1% 未达门禁，保留影子观察禁止实盘放量。'
      }
    },
    {
      id: 'B1_SWING_3_5D_ATR',
      legacyTemplateId: 'trend_breakout',
      title: '3–5 日波段 ATR 通道',
      family: 'B1 波段持有家族',
      smoothing: 'Wilder ATR14 / 20D Closed-Bar Donchian',
      builderPreset: { id: 'short_term_momentum', tf: '1d', emaPeriod: 20, volRatioMin: 1.1, atrStopMult: 2.0, slippageBps: 5 },
      sample: {
        universe: 'US 流动性 Top-50 + 核心 ETF',
        timeframe: '1d 日线（3–5 根持有）',
        dateRange: '2021-01 ~ 2026-12',
        totalTrades: 118,
        oosTrades: 38,
        parquetFingerprint: 'pq_us_20261211_a8f3'
      },
      cost: {
        grossReturn: '+24.6%',
        netReturn: '+19.2%',
        costDrag: '-5.4%',
        stress1x: '+0.15R',
        stress2x: '+0.10R',
        stress3x: '+0.03R',
        breakevenMult: '3.2×',
        breakevenVal: 3.2
      },
      oos: {
        sharpeIs: '1.14',
        sharpeOos: '0.68',
        decayPct: '-40.4%',
        wfPassRate: '3/5 折 (60%)',
        nTrials: 12,
        maxDd: '-16.9%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'strong', exp: '+0.26R' },
        { key: 'upHighVol', label: '上行高波', status: 'strong', exp: '+0.18R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'weak', exp: '-0.11R' },
        { key: 'downTrend', label: '下行趋势', status: 'neutral', exp: '-0.04R' }
      ],
      bestRegime: '上行常态 / 上行高波',
      failRegime: '震荡低波（假突破磨损）',
      forward: {
        days: 52,
        trades: 14,
        slippageDriftBps: '+1.6 bps',
        driftVal: 1.6,
        forwardNetR: '+0.12R',
        verdictCode: 'WATCH',
        verdictLabel: '观察 WATCH',
        validated: false,
        note: '低换手使其成为 6 家族中成本抗压最强者（3.2×），但 OOS 衰减 40.4% 仍略高于 35% 门槛，继续前向积累样本。'
      }
    },
    {
      id: 'D1_TTM_SQUEEZE_ORB',
      legacyTemplateId: 'volatility_squeeze',
      title: 'TTM 压缩与区间突破',
      family: 'D1 波动率压缩家族',
      smoothing: 'Wilder ATR14 / KC20 & BB20 Width',
      builderPreset: { id: 'price_volume_resonance', tf: '4h', emaPeriod: 20, volRatioMin: 1.4, atrStopMult: 1.4, slippageBps: 8 },
      sample: {
        universe: 'US 高弹性科技与指数 ETF',
        timeframe: '4h 周期（严格已收盘）',
        dateRange: '2022-01 ~ 2026-12',
        totalTrades: 84,
        oosTrades: 21,
        parquetFingerprint: 'pq_us4h_20261211_c21e'
      },
      cost: {
        grossReturn: '+19.8%',
        netReturn: '+9.4%',
        costDrag: '-10.4%',
        stress1x: '+0.04R',
        stress2x: '-0.03R',
        stress3x: '-0.11R',
        breakevenMult: '1.5×',
        breakevenVal: 1.5
      },
      oos: {
        sharpeIs: '1.12',
        sharpeOos: '0.36',
        decayPct: '-67.9%',
        wfPassRate: '2/5 折 (40%)',
        nTrials: 24,
        maxDd: '-16.5%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'neutral', exp: '+0.08R' },
        { key: 'upHighVol', label: '上行高波', status: 'strong', exp: '+0.24R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'weak', exp: '-0.19R' },
        { key: 'downTrend', label: '下行趋势', status: 'weak', exp: '-0.15R' }
      ],
      bestRegime: '上行高波（波动扩张窗口）',
      failRegime: '震荡低波 / 跨市场迁移',
      forward: {
        days: 30,
        trades: 7,
        slippageDriftBps: '+5.8 bps',
        driftVal: 5.8,
        forwardNetR: '-0.04R',
        verdictCode: 'DEMOTE',
        verdictLabel: '降权 DEMOTE',
        validated: false,
        note: '有效 OOS 样本不足 (N=21<30) 且突破滑点漂移 +5.8bps，在无全市场 SIP 逐笔流前降权观察。'
      }
    },
    {
      id: 'C1_RSI_ZSCORE_MR',
      legacyTemplateId: 'rsi_reversion',
      title: 'Wilder RSI + Z-Score 回归',
      family: 'C1 均值回归家族',
      smoothing: 'Wilder RSI14 (null warmup) + 20D Z-Score',
      builderPreset: { id: 'rsi_reversion', tf: '1d', emaPeriod: 20, volRatioMin: 0.9, atrStopMult: 1.6, slippageBps: 5 },
      sample: {
        universe: 'US / HK / CN 多市场股票池',
        timeframe: '1d 日线（1–3 根短回归）',
        dateRange: '2021-01 ~ 2026-12',
        totalTrades: 196,
        oosTrades: 58,
        parquetFingerprint: 'pq_multi_20261211_91d0'
      },
      cost: {
        grossReturn: '+6.2%',
        netReturn: '-7.4%',
        costDrag: '-13.6%',
        stress1x: '-0.08R',
        stress2x: '-0.15R',
        stress3x: '-0.23R',
        breakevenMult: '0.6×',
        breakevenVal: 0.6
      },
      oos: {
        sharpeIs: '0.94',
        sharpeOos: '-0.21',
        decayPct: '-122.3%',
        wfPassRate: '1/5 折 (20%)',
        nTrials: 31,
        maxDd: '-26.8%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'neutral', exp: '+0.04R' },
        { key: 'upHighVol', label: '上行高波', status: 'weak', exp: '-0.18R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'strong', exp: '+0.21R' },
        { key: 'downTrend', label: '下行趋势', status: 'weak', exp: '-0.46R' }
      ],
      bestRegime: '震荡低波（窄幅箱体）',
      failRegime: '下行趋势 / 强单边接刀',
      forward: {
        days: 28,
        trades: 9,
        slippageDriftBps: '+3.1 bps',
        driftVal: 3.1,
        forwardNetR: '-0.19R',
        verdictCode: 'RETIRED',
        verdictLabel: '淘汰 RETIRED',
        validated: false,
        note: '下行趋势接刀导致 -26.8% 回撤与负 OOS 夏普 (-0.21)，已写入策略墓志铭并禁用全市场默认扫描。'
      }
    },
    {
      id: 'E1_CAUSAL_STRUCTURE',
      legacyTemplateId: 'structure_sweep_reclaim',
      title: '因果 PO3 扫损收回',
      family: 'E1 价格行为结构家族',
      smoothing: 'Closed-Bar Pivot + Wilder ATR14 (无未来枢轴)',
      builderPreset: { id: 'structure_sweep_reclaim', tf: '1d', emaPeriod: 20, volRatioMin: 1.2, atrStopMult: 1.5, slippageBps: 5 },
      sample: {
        universe: 'US 大盘科技与 ADR (NVDA/TSM/AVGO)',
        timeframe: '1d + 4h 因果确认',
        dateRange: '2021-01 ~ 2026-12',
        totalTrades: 109,
        oosTrades: 34,
        parquetFingerprint: 'pq_us_20261211_a8f3'
      },
      cost: {
        grossReturn: '+21.2%',
        netReturn: '+13.5%',
        costDrag: '-7.7%',
        stress1x: '+0.11R',
        stress2x: '+0.04R',
        stress3x: '-0.05R',
        breakevenMult: '2.3×',
        breakevenVal: 2.3
      },
      oos: {
        sharpeIs: '1.19',
        sharpeOos: '0.58',
        decayPct: '-51.3%',
        wfPassRate: '2/5 折 (40%)',
        nTrials: 19,
        maxDd: '-21.6%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'strong', exp: '+0.22R' },
        { key: 'upHighVol', label: '上行高波', status: 'neutral', exp: '+0.06R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'neutral', exp: '+0.05R' },
        { key: 'downTrend', label: '下行趋势', status: 'weak', exp: '-0.34R' }
      ],
      bestRegime: '上行常态（回调流动性扫损）',
      failRegime: '下行趋势（连续止损冲突）',
      forward: {
        days: 38,
        trades: 8,
        slippageDriftBps: '+2.9 bps',
        driftVal: 2.9,
        forwardNetR: '+0.03R',
        verdictCode: 'DEMOTE',
        verdictLabel: '降权 DEMOTE',
        validated: false,
        note: '强制同根跳空保守止损裁定后最大回撤升至 -21.6%（>18% 硬阈值），降权仅用于研究辅助位参考。'
      }
    },
    {
      id: 'F1_VWAP_CMF_PROXY',
      legacyTemplateId: 'price_volume_resonance',
      title: 'Bar-Proxy VWAP + CMF 共振',
      family: 'F1 量价代理家族',
      smoothing: 'Bar-Proxy VPOC + 20D CMF（非逐笔 L2）',
      builderPreset: { id: 'price_volume_resonance', tf: '4h', emaPeriod: 20, volRatioMin: 1.3, atrStopMult: 1.5, slippageBps: 5 },
      sample: {
        universe: 'US 半导体与加密现货 4h 分区',
        timeframe: '4h 周期（K 线估算代理）',
        dateRange: '2022-01 ~ 2026-12',
        totalTrades: 96,
        oosTrades: 29,
        parquetFingerprint: 'pq_us4h_20261211_c21e'
      },
      cost: {
        grossReturn: '+17.5%',
        netReturn: '+6.1%',
        costDrag: '-11.4%',
        stress1x: '+0.09R',
        stress2x: '-0.01R',
        stress3x: '-0.09R',
        breakevenMult: '1.8×',
        breakevenVal: 1.8
      },
      oos: {
        sharpeIs: '1.24',
        sharpeOos: '0.51',
        decayPct: '-58.9%',
        wfPassRate: '2/5 折 (40%)',
        nTrials: 22,
        maxDd: '-14.2%'
      },
      regimes: [
        { key: 'upNormal', label: '上行常态', status: 'strong', exp: '+0.19R' },
        { key: 'upHighVol', label: '上行高波', status: 'weak', exp: '-0.07R' },
        { key: 'rangeLowVol', label: '震荡低波', status: 'neutral', exp: '+0.02R' },
        { key: 'downTrend', label: '下行趋势', status: 'weak', exp: '-0.16R' }
      ],
      bestRegime: '上行常态（低滑点承接）',
      failRegime: '上行高波 / 2× 以上滑点压力',
      forward: {
        days: 34,
        trades: 10,
        slippageDriftBps: '+6.4 bps',
        driftVal: 6.4,
        forwardNetR: '-0.06R',
        verdictCode: 'RETIRED',
        verdictLabel: '淘汰 RETIRED',
        validated: false,
        note: '受限于免费 K 线代理量价精度，2× 滑点即转负且前向漂移 +6.4bps；待接入 L2 订单流契约后方可重测。'
      }
    }
  ];

  /* Upgrade C: Tier 1 Pre-Wired Licensed Market Data Provider Contracts ($0/mo purchased today) */
  const PREWIRED_ADAPTERS = [
    {
      id: 'sip',
      adapterName: 'RealtimeEquityStreamAdapter',
      marketTier: 'US SIP 全市场合并实时行情流',
      statusLabel: '接口已定义 · 暂未购买（$0/月）',
      capabilities: {
        tape_scope: 'US_CONSOLIDATED_SIP (CTA / UTP)',
        latency_class: 'REALTIME_STREAM (<250ms)',
        options_coverage: 'NONE',
        orderflow_fidelity: 'NBBO_AND_TRADES'
      },
      capabilityGate: '拦截所有依赖全市场盘中逐笔突破、盘前盘后扫单或实时 VWAP 偏差的策略；当前 Tier 0 免费源明确标注 IEX/历史快照代理，绝不静默降级冒充 SIP。',
      licensingNote: '非专业个人投资者 (Non-Professional) 可在未来按需接入 Polygon / Databento / Alpaca SIP 通道；商用或再分发需另签交易所协议。当前支出 $0/月。',
      contractCode: `class RealtimeEquityStreamAdapter(Protocol):
    capabilities = DataQualityCapabilities(
        tape_scope="US_CONSOLIDATED_SIP",
        latency_class="REALTIME_STREAM",
        options_coverage="NONE",
        orderflow_fidelity="NBBO_AND_TRADES",
        is_free_proxy=False,
    )
    async def subscribe_trades(self, symbols: list[str]) -> AsyncIterator[SipTradeTick]: ...
    async def subscribe_nbbo(self, symbols: list[str]) -> AsyncIterator[NbboQuote]: ...
    # Gate: throws CapabilityNotLicensedError when license_state != "ACTIVE"`
    },
    {
      id: 'opra',
      adapterName: 'OptionsChainAndTickAdapter',
      marketTier: 'OPRA 全美期权链逐笔与 IV 曲面',
      statusLabel: '接口已定义 · 暂未购买（$0/月）',
      capabilities: {
        tape_scope: 'OPRA_US_OPTIONS_FULL',
        latency_class: 'REALTIME_OR_EOD_GREEKS',
        options_coverage: 'FULL_CHAIN_TICKS_IV_SURFACE',
        orderflow_fidelity: 'OPRA_QUOTE_TRADE'
      },
      capabilityGate: '未购买 OPRA 授权前，期权异动扫单与实时 Gamma Exposure (GEX) 策略面板处于显式锁闭状态；系统仅提供免费的 CBOE VIX 宏观指数。',
      licensingNote: 'OPRA 逐笔与完整链数据需个人非专业用户声明及合资格数据商订阅；免费接口禁止用粗糙估算冒充完整期权 Greeks 与逐笔成交。当前支出 $0/月。',
      contractCode: `class OptionsChainAndTickAdapter(Protocol):
    capabilities = DataQualityCapabilities(
        tape_scope="OPRA_US_OPTIONS_FULL",
        latency_class="REALTIME_OR_EOD_GREEKS",
        options_coverage="FULL_CHAIN_TICKS_IV_SURFACE",
        orderflow_fidelity="OPRA_QUOTE_TRADE",
        is_free_proxy=False,
    )
    async def get_chain_snapshot(self, underlying: str, as_of: datetime) -> OptionsChain: ...
    async def stream_opra_ticks(self, contracts: list[str]) -> AsyncIterator[OpraTick]: ...
    # Gate: disables GEX / Options Sweep workflows until OPRA credentials verified`
    },
    {
      id: 'l2',
      adapterName: 'OrderflowDepthAdapter',
      marketTier: 'Nasdaq ITCH / MBP-10 L2 & MBO 深度订单流',
      statusLabel: '接口已定义 · 暂未购买（$0/月）',
      capabilities: {
        tape_scope: 'EXCHANGE_DIRECT_L2_MBO',
        latency_class: 'TICK_MICROSECOND',
        options_coverage: 'NONE',
        orderflow_fidelity: 'L2_MBP10_MBO_CVD'
      },
      capabilityGate: '未接入前强制所有 Volume Profile 与量价策略标注「Bar-Proxy K 线估算代理」（如 F1_VWAP_CMF_PROXY 已淘汰待重测），禁止伪装真实订单簿失衡或 CVD。',
      licensingNote: 'Nasdaq TotalView / CME MBP-10 支持未来按量（Databento 历史包或个人 Non-Pro 月费）即插即用，零重构直接注入回测引擎。当前支出 $0/月。',
      contractCode: `class OrderflowDepthAdapter(Protocol):
    capabilities = DataQualityCapabilities(
        tape_scope="EXCHANGE_DIRECT_L2_MBO",
        latency_class="TICK_MICROSECOND",
        options_coverage="NONE",
        orderflow_fidelity="L2_MBP10_MBO_CVD",
        is_free_proxy=False,
    )
    async def fetch_mbp10_replay(self, symbol: str, start: datetime, end: datetime) -> ParquetTable: ...
    async def compute_true_cvd(self, symbol: str, window: str) -> CvdSeries: ...
    # Gate: forces Bar-Proxy disclosure badge in UI & Strategy Lab when unlicensed`
    }
  ];

  /* Upgrade C: Local Data Manager — SQLite WAL & Parquet Partition Footprint */
  const LOCAL_DATA_PARTITIONS = [
    {
      id: 'part-us-1d',
      market: 'US 股票与 ETF · 1d 日线',
      storage: 'parquet/us/1d/ (Zstd 分区)',
      symbols: 500,
      coverage: '2018-01 ~ 2026-12-11',
      sizeMb: 184.6,
      integrity: '99.94%',
      gaps: 0,
      status: '健康完整'
    },
    {
      id: 'part-us-4h',
      market: 'US 股票与 ETF · 4h 周期',
      storage: 'parquet/us/4h/ (Zstd 分区)',
      symbols: 86,
      coverage: '2022-01 ~ 2026-12-11',
      sizeMb: 92.4,
      integrity: '98.80%',
      gaps: 14,
      status: '检测到 14 根缺口'
    },
    {
      id: 'part-sec-xbrl',
      market: 'SEC EDGAR XBRL PIT 财报缓存',
      storage: 'sqlite/quantpilot.db (WAL 模式)',
      symbols: 500,
      coverage: 'FY2019 ~ FY2027 Q3',
      sizeMb: 64.2,
      integrity: '100.0%',
      gaps: 0,
      status: 'WAL 校验通过'
    },
    {
      id: 'part-hkcn-1d',
      market: '港股 / A 股历史日线分区',
      storage: 'parquet/hk_cn/1d/',
      symbols: 62,
      coverage: '2020-01 ~ 2026-12-11',
      sizeMb: 31.8,
      integrity: '99.10%',
      gaps: 6,
      status: '检测到 6 根缺口'
    },
    {
      id: 'part-crypto',
      market: '加密现货 16µs 归档 (Binance Vision)',
      storage: 'parquet/crypto/15m_4h/',
      symbols: 12,
      coverage: '2021-01 ~ 2026-12-11',
      sizeMb: 118.5,
      integrity: '100.0%',
      gaps: 0,
      status: '健康完整'
    }
  ];

  global.QP_DATA = {
    SNAPSHOT_META,
    FRONTIER_THEMES,
    MACRO_PULSE,
    SECTOR_HEATMAP,
    SYMBOLS,
    SYMBOL_ORDER: ['NVDA', 'SPY', 'AVGO', 'TSM', 'AAPL', 'MSFT', '0700.HK', '600519.SH', 'BTC-USDT'],
    TODAY_DELTAS,
    STRATEGY_ARENA,
    STRATEGY_MORTALITY_LOG,
    COMPARABLE_STRATEGIES,
    HOLDING_HORIZON_COMPARISON,
    CAUSAL_TF_COMPARISON,
    INITIAL_OPPORTUNITIES,
    INITIAL_FORECASTS,
    PORTFOLIO_BOOKS,
    ALLOCATION_METHODS,
    PNL_CALENDAR,
    INITIAL_TRADES,
    INITIAL_HYPOTHESES,
    DATA_SOURCES,
    PREWIRED_ADAPTERS,
    LOCAL_DATA_PARTITIONS,
    INITIAL_LOCAL_TASKS,
    SHORTCUT_GROUPS,
    WORKSPACE_PRESETS
  };
})(window);
