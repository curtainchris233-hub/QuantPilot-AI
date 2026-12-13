/* ==========================================================================
   QuantPilot AI 2.0 — Interactive Desktop Prototype Engine
   Bound cleanly to window.QP_DATA · Zero external dependencies
   Implements Apple WWDC Fluid Interfaces + Emil Kowalski Craft
   ========================================================================== */
(function () {
  'use strict';

  const DATA = window.QP_DATA;
  if (!DATA) {
    console.error('QP_DATA not found');
    return;
  }

  /* ========================================================================
     1. Application State
     ======================================================================== */
  const state = {
    workspace: 'today', // today | research | strategy | market | portfolio | settings
    symbol: 'NVDA',
    tf: '1d', // 15m | 1h | 4h | 1d | 1w
    splitMode: false,
    fullscreen: false,
    resonanceExpanded: false,
    inspectorTab: 'regime', // regime | financials | ai | plan
    watchlistCollapsed: false,
    watchlistUserToggled: false,
    inspectorCollapsed: false,
    sidebarCollapsed: false,
    sidebarUserPinned: false,
    mobileNavOpen: false,

    // Theme & Display Preferences
    theme: 'light', // light | dark
    colorScheme: 'us', // us | cn
    density: 'standard', // standard | compact
    offlineMode: false,
    customPresets: [],

    // Today Inbox state
    readDeltas: new Set(),

    // Anti-Lookahead Replay State
    replay: {
      active: false,
      index: 78, // index in 1d bars
      cutoffTs: null
    },

    // Research Chart Viewport (zoom/pan per pane)
    chartView: {
      visibleCount: 72,
      offsetFromEnd: 0,
      hoverBarMain: null,
      hoverBarSub: null,
      hoverXMain: null,
      hoverYMain: null,
      hoverXSub: null,
      hoverYSub: null
    },
    openFinRows: new Set(),
    activeQaAnswer: null,
    plansBySymbol: {},

    // Strategy Studio state
    strategyView: 'compare', // compare | workshop
    selectedCompareIds: ['A1_TSMOM_EMA_ADX', 'B1_SWING_3_5D_ATR', 'D1_TTM_SQUEEZE_ORB'],
    workshop: {
      template: 'short_term_momentum',
      tfMode: '1d+4h',
      emaPeriod: 20,
      volRatioMin: 1.2,
      atrStopMult: 1.5,
      slippageBps: 5,
      editorMode: 'visual', // visual | yaml
      lastRunAt: '2026-12-11 21:00 UTC',
      runCount: 1
    },

    // Market Discovery state
    marketSector: null,
    marketTheme: null,
    marketSort: { key: 'changePct', dir: 'desc' },
    marketSelectedIdx: 0,

    // Portfolio & Opportunities state
    portfolioTab: 'opportunities', // opportunities | books | journal
    oppFilter: 'all',
    activeBook: 'local_paper',
    activeAlloc: 'risk_parity',
    opportunities: DATA.INITIAL_OPPORTUNITIES.map((o) => ({ ...o })),
    forecasts: DATA.INITIAL_FORECASTS.map((f) => ({ ...f })),
    trades: DATA.INITIAL_TRADES.map((t) => ({ ...t, postNotes: [...t.postNotes] })),
    hypotheses: DATA.INITIAL_HYPOTHESES.map((h) => ({ ...h })),
    csvImportedHashes: new Set(['A06-001']),

    // Local Tasks & Partitions state
    tasks: DATA.INITIAL_LOCAL_TASKS.map((t) => ({ ...t })),
    partitions: DATA.LOCAL_DATA_PARTITIONS.map((p) => ({ ...p })),
    taskSheetOpen: false,

    // Overlays
    cmdOpen: false,
    cmdQuery: '',
    cmdActiveIdx: 0,
    activePopoverId: null,
    activePopoverTrigger: null,
    modalOpen: false
  };

  // Seed editable plans per symbol
  DATA.SYMBOL_ORDER.forEach((sym) => {
    state.plansBySymbol[sym] = { ...DATA.SYMBOLS[sym].plan };
  });

  /* ========================================================================
     2. Utility Helpers
     ======================================================================== */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtPrice(val, symObj) {
    if (val == null || Number.isNaN(val)) return '—';
    const cur = symObj ? symObj.currencySymbol : '$';
    const abs = Math.abs(val);
    const str = abs >= 1000
      ? val.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : val.toFixed(2);
    return `${cur}${str}`;
  }

  function fmtPct(val) {
    if (val == null || Number.isNaN(val)) return '—';
    const sign = val > 0 ? '+' : '';
    return `${sign}${val.toFixed(2)}%`;
  }

  function fmtUsd(val) {
    if (val == null || Number.isNaN(val)) return '—';
    return `$${val.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function deltaClass(val) {
    if (val > 0) return 'txt-up';
    if (val < 0) return 'txt-down';
    return 'txt-muted';
  }

  function deltaPillClass(val) {
    if (val > 0) return 'delta-up';
    if (val < 0) return 'delta-down';
    return 'delta-neutral';
  }

  /* Apple WWDC rubberband soft-boundary damping function */
  function rubberband(overshoot, dimension, constant = 0.55) {
    return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
  }

  function getCssToken(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function showToast(message) {
    const stack = $('#toastStack');
    if (!stack) return;
    const item = document.createElement('div');
    item.className = 'toast-item';
    item.textContent = message;
    stack.appendChild(item);
    requestAnimationFrame(() => item.classList.add('is-shown'));
    setTimeout(() => {
      item.classList.remove('is-shown');
      setTimeout(() => item.remove(), 240);
    }, 2400);
  }

  /* Crisp inline SVG sparkline with soft gradient area fill */
  function buildSparklineSvg(values, isPositive, w = 72, h = 24, cls = 'macro-spark') {
    if (!values || values.length < 2) return '';
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = Math.max(1e-6, max - min);
    const pts = values.map((v, idx) => {
      const x = (idx / (values.length - 1)) * w;
      const y = 2 + (1 - (v - min) / span) * (h - 4);
      return [Number(x.toFixed(1)), Number(y.toFixed(1))];
    });
    const lineD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0]},${p[1]}`).join(' ');
    const areaD = `${lineD} L${w},${h} L0,${h} Z`;
    const colorVar = isPositive ? 'var(--up)' : 'var(--down)';
    const gid = `sp_${Math.random().toString(36).slice(2, 8)}`;
    return `<svg class="${cls}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${colorVar}" stop-opacity="0.22"/>
          <stop offset="100%" stop-color="${colorVar}" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <path d="${areaD}" fill="url(#${gid})"/>
      <path d="${lineD}" fill="none" stroke="${colorVar}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  }

  function makeMacroSeries(id, chgPct) {
    const seeds = { SPX: 11, NDX: 23, VIX: 37, US10Y: 53, DXY: 71 };
    let s = seeds[id] || 17;
    const pts = [];
    let v = 100;
    const trend = chgPct >= 0 ? 0.32 : -0.32;
    for (let i = 0; i < 18; i++) {
      s = (s * 1664525 + 1013904223) % 4294967296;
      const r = (s / 4294967296) - 0.5;
      v += trend + Math.sin(i * 0.65) * 0.45 + r * 0.85;
      pts.push(v);
    }
    return pts;
  }

  /* Apple Sliding Segmented Control positioning */
  function positionSegmentedThumbs(root = document) {
    $$('.segmented', root).forEach((seg) => {
      const thumb = $('.seg-thumb', seg);
      const active = $('.seg-btn.active', seg);
      if (!thumb || !active) return;
      const x = active.offsetLeft;
      const w = active.offsetWidth;
      if (w > 0) {
        thumb.style.width = `${w}px`;
        thumb.style.transform = `translateX(${x}px)`;
      }
    });
  }

  function scheduleSegmentedSync(root = document) {
    requestAnimationFrame(() => positionSegmentedThumbs(root));
  }

  /* ========================================================================
     3. Theme, Shell & Responsive Chrome
     ======================================================================== */
  function applyRootAttrs() {
    const html = document.documentElement;
    html.setAttribute('data-theme', state.theme);
    html.setAttribute('data-color-scheme', state.colorScheme);
    html.setAttribute('data-density', state.density);

    const sun = $('#themeIconSun');
    const moon = $('#themeIconMoon');
    if (sun && moon) {
      // SVGElement lacks HTMLElement.hidden property — MUST toggle the DOM attribute!
      // Show Moon in Light mode (switch to Dark), Sun in Dark mode (switch to Light)
      moon.toggleAttribute('hidden', state.theme === 'dark');
      sun.toggleAttribute('hidden', state.theme !== 'dark');
    }
    const btnTheme = $('#btnTheme');
    if (btnTheme) {
      const label = state.theme === 'dark' ? '切换至浅色主题' : '切换至深色主题';
      btnTheme.title = label;
      btnTheme.setAttribute('aria-label', label);
    }
  }

  function syncShellState() {
    const frame = $('#appFrame');
    const isResearch = state.workspace === 'research';
    frame.classList.toggle('is-research', isResearch);

    // Auto-collapse outer sidebar to 64px icon rail in Research so chart gets >=60% width
    // (user can still expand/collapse manually via ⌘\ or sidebar icon)
    const shouldRail = state.sidebarUserPinned
      ? state.sidebarCollapsed
      : (isResearch || state.sidebarCollapsed);
    frame.classList.toggle('sidebar-rail', shouldRail);

    frame.classList.toggle('mobile-nav-open', state.mobileNavOpen);
    $('#mobileSidebarScrim').classList.toggle('is-open', state.mobileNavOpen);

    // Update sidebar active item (0ms instant switch!)
    $$('.nav-item[data-ws]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.ws === state.workspace);
    });

    // Unread count
    const unread = DATA.TODAY_DELTAS.length - state.readDeltas.size;
    const countEl = $('#navUnreadCount');
    if (countEl) {
      countEl.textContent = unread > 0 ? String(unread) : '';
      countEl.hidden = unread <= 0;
    }

    // Active task badge
    const activeTasks = state.tasks.filter((t) => t.status === 'running' || t.status === 'queued').length;
    const badge = $('#badgeTasks');
    if (badge) {
      badge.textContent = activeTasks > 0 ? String(activeTasks) : '0';
    }

    // Offline footer indicator
    const dot = $('#offlineDot');
    const txt = $('#offlineText');
    if (dot && txt) {
      dot.className = `status-dot ${state.offlineMode ? 'status-dot-warn' : 'status-dot-ok'}`;
      txt.textContent = state.offlineMode ? '离线研究模式' : '本机离线就绪';
    }

    // Topbar left title / research breadcrumb
    const titleEl = $('#topbarTitle');
    if (titleEl) {
      if (isResearch) {
        const symObj = DATA.SYMBOLS[state.symbol];
        const tfLabel = state.splitMode ? '双图 1d+4h' : `${state.tf} 周期`;
        titleEl.innerHTML = `${esc(symObj.symbol)} <span class="crumb-muted">· ${esc(symObj.cnName)} · ${esc(tfLabel)}</span>`;
      } else {
        const names = {
          today: '今日简报',
          strategy: '策略库',
          market: '市场发现',
          portfolio: '机会与复盘',
          settings: '设置与数据源'
        };
        titleEl.textContent = names[state.workspace] || 'QuantPilot';
      }
    }
  }

  function switchWorkspace(ws, opts = {}) {
    if (ws === 'opportunities') {
      ws = 'portfolio';
      opts.portfolioTab = opts.subTab === 'scorecard' ? 'opportunities' : 'opportunities';
    }
    const valid = ['today', 'research', 'strategy', 'market', 'portfolio', 'settings'];
    if (!valid.includes(ws)) ws = 'today';

    state.workspace = ws;
    state.mobileNavOpen = false;
    closePopover(true);

    if (opts.symbol && DATA.SYMBOLS[opts.symbol]) {
      state.symbol = opts.symbol;
      state.activeQaAnswer = null;
      if (state.replay.active) syncReplayCutoff();
    }
    if (opts.tf) state.tf = opts.tf;
    if (typeof opts.split === 'boolean') state.splitMode = opts.split;
    if (opts.dockTab) state.inspectorTab = opts.dockTab;
    if (opts.portfolioTab) state.portfolioTab = opts.portfolioTab;
    if (opts.strategyView) state.strategyView = opts.strategyView;
    if (opts.theme !== undefined) state.marketTheme = opts.theme;

    // 0ms instant view switch
    $$('.ws-view').forEach((sec) => {
      sec.classList.toggle('active', sec.dataset.wsView === ws);
    });

    syncShellState();
    renderActiveWorkspace();
  }

  function renderActiveWorkspace() {
    switch (state.workspace) {
      case 'today':
        renderToday();
        break;
      case 'research':
        renderResearch();
        break;
      case 'strategy':
        renderStrategy();
        break;
      case 'market':
        renderMarket();
        break;
      case 'portfolio':
        renderPortfolio();
        break;
      case 'settings':
        renderSettings();
        break;
    }
    scheduleSegmentedSync();
  }

  /* ========================================================================
     4. HERO 1 — 今日简报 (Today)
     ======================================================================== */
  function renderToday() {
    const el = $('#view-today');
    if (!el) return;

    const unreadCount = DATA.TODAY_DELTAS.length - state.readDeltas.size;
    const macros = DATA.MACRO_PULSE.slice(0, 4);

    // Count strategy verdicts dynamically
    const stratCounts = { WATCH: 0, DEMOTE: 0, RETIRED: 0 };
    DATA.COMPARABLE_STRATEGIES.forEach((s) => {
      if (stratCounts[s.forward.verdictCode] !== undefined) stratCounts[s.forward.verdictCode]++;
    });

    const primaryTask = state.tasks.find((t) => t.status === 'running') || state.tasks[0];
    const paper = DATA.PORTFOLIO_BOOKS.local_paper;
    const manual = DATA.PORTFOLIO_BOOKS.manual_imported;

    const macroHtml = macros.map((m) => {
      const series = makeMacroSeries(m.id, m.changePct);
      const isUp = m.changePct >= 0;
      const chgText = m.id === 'US10Y' ? '+2.0bp' : fmtPct(m.changePct);
      return `
        <div class="macro-col">
          <div class="macro-top">
            <span class="macro-name">${esc(m.id)} · ${esc(m.label.replace(/\s*\([^)]*\)/, ''))}</span>
          </div>
          <div class="macro-main">
            <div>
              <div class="macro-val">${esc(m.value)}</div>
              <div class="macro-chg ${deltaClass(m.changePct)}">${esc(chgText)}</div>
            </div>
            ${buildSparklineSvg(series, isUp, 72, 24, 'macro-spark')}
          </div>
        </div>`;
    }).join('');

    const feedHtml = DATA.TODAY_DELTAS.map((item) => {
      const isRead = state.readDeltas.has(item.id);
      const sym = DATA.SYMBOLS[item.symbol];
      const dotCls = item.category === '风险预警'
        ? 'status-dot-warn'
        : (item.priority === 'P0' ? 'status-dot-accent' : 'status-dot-muted');

      return `
        <div class="feed-row ${isRead ? 'is-read' : ''}" data-delta-id="${esc(item.id)}" tabindex="0" role="button">
          <span class="feed-dot ${dotCls}" aria-hidden="true"></span>
          <div class="feed-body">
            <div class="feed-headline">${esc(item.title)}</div>
            <div class="feed-sub">${esc(item.detail)}</div>
          </div>
          <div class="feed-right">
            <div class="feed-quote">
              <span class="feed-sym">${esc(item.symbol)}</span>
              <span class="feed-pct ${sym ? deltaClass(sym.changePct) : 'txt-muted'}">${sym ? fmtPct(sym.changePct) : ''}</span>
            </div>
            <div class="feed-actions">
              <button class="ghost-btn" type="button" data-delta-go="${esc(item.id)}">查看 →</button>
              <button class="icon-btn" type="button" data-delta-read="${esc(item.id)}" title="${isRead ? '恢复未读' : '标为已读'}" aria-label="${isRead ? '恢复未读' : '标为已读'}">
                <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                  <path d="M2.8 7.3L5.6 10.1L11.2 4.3" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
              </button>
            </div>
          </div>
        </div>`;
    }).join('');

    el.innerHTML = `
      <div class="editorial-wrap">
        <div class="masthead">
          <div>
            <h1 class="masthead-h1">今日简报</h1>
            <p class="masthead-sub">
              <span>2026年12月11日 · 美股已收盘 · 客观体制：上行常态</span>
              <span class="txt-muted">·</span>
              <span>历史快照</span>
            </p>
          </div>
          <button class="btn btn-primary" type="button" id="btnTodayJumpNvda">进入 NVDA 研究 →</button>
        </div>

        <section class="macro-strip" aria-label="宏观晴雨表">
          ${macroHtml}
        </section>

        <section aria-label="今日待关注">
          <div class="section-head">
            <h2 class="section-title">今日待关注 <span class="section-meta tabular">· ${unreadCount}</span></h2>
            <button class="text-link" type="button" id="btnToggleAllRead">${unreadCount > 0 ? '全部已读' : '恢复未读'}</button>
          </div>
          <div class="feed-list">
            ${feedHtml}
          </div>
        </section>

        <section class="today-bottom-grid" aria-label="账本与引擎摘要">
          <div class="surface-card">
            <div class="section-head" style="margin-bottom:4px;">
              <h3 class="section-title">资产账本总览</h3>
              <button class="text-link" type="button" id="btnTodayToBooks">进入账本 →</button>
            </div>
            <div class="summary-list">
              <div class="summary-row">
                <span class="summary-label">本地模拟盘</span>
                <span class="summary-val">${fmtUsd(paper.equity)} <span class="delta-pill delta-up">${esc(paper.twrPct)}</span></span>
              </div>
              <div class="summary-row">
                <span class="summary-label">手工账本 A06</span>
                <span class="summary-val">${fmtUsd(manual.equity)} <span class="txt-muted" style="font-weight:450;font-size:11.5px;">现金 $704 · 3股</span></span>
              </div>
              <div class="summary-row">
                <span class="summary-label">券商只读快照</span>
                <span class="summary-val txt-muted" style="font-weight:480;">实盘已锁闭</span>
              </div>
            </div>
          </div>

          <div class="surface-card">
            <div class="section-head" style="margin-bottom:4px;">
              <h3 class="section-title">策略库与本机引擎</h3>
              <button class="text-link" type="button" id="btnTodayToStrategy">策略对比库 →</button>
            </div>
            <p class="insp-note" style="margin-top:8px;">
              当前 <strong>0/6</strong> 通过样本外门禁 · ${stratCounts.WATCH} 策略前向观察 · ${stratCounts.DEMOTE} 降权 · ${stratCounts.RETIRED} 已淘汰。
            </p>
            ${primaryTask ? `
              <button class="mini-task-btn" type="button" id="btnTodayOpenTask">
                <div class="mini-task-top">
                  <span>${esc(primaryTask.title)}</span>
                  <span class="tabular" style="font-weight:580;">${primaryTask.progress}%</span>
                </div>
                <div class="progress-track">
                  <div class="progress-fill" style="width:${primaryTask.progress}%;"></div>
                </div>
              </button>
            ` : ''}
          </div>
        </section>
      </div>
    `;

    $('#btnTodayJumpNvda', el).addEventListener('click', () => {
      switchWorkspace('research', { symbol: 'NVDA' });
    });

    $('#btnToggleAllRead', el).addEventListener('click', () => {
      if (state.readDeltas.size < DATA.TODAY_DELTAS.length) {
        DATA.TODAY_DELTAS.forEach((d) => state.readDeltas.add(d.id));
      } else {
        state.readDeltas.clear();
      }
      syncShellState();
      renderToday();
    });

    $('#btnTodayToBooks', el).addEventListener('click', () => {
      switchWorkspace('portfolio', { portfolioTab: 'books' });
    });

    $('#btnTodayToStrategy', el).addEventListener('click', () => {
      switchWorkspace('strategy');
    });

    const openTaskBtn = $('#btnTodayOpenTask', el);
    if (openTaskBtn) openTaskBtn.addEventListener('click', () => openTaskSheet());

    $$('.feed-row', el).forEach((row) => {
      const id = row.dataset.deltaId;
      const item = DATA.TODAY_DELTAS.find((d) => d.id === id);
      const navigate = () => {
        if (!item) return;
        state.readDeltas.add(id);
        const ws = item.targetWorkspace === 'opportunities' ? 'portfolio' : item.targetWorkspace;
        const pTab = item.targetWorkspace === 'portfolio'
          ? 'books'
          : (item.targetWorkspace === 'opportunities' ? 'opportunities' : undefined);
        switchWorkspace(ws, {
          symbol: item.targetSymbol,
          dockTab: item.targetDockTab,
          portfolioTab: pTab
        });
      };

      row.addEventListener('click', (e) => {
        if (e.target.closest('[data-delta-read]')) return;
        navigate();
      });
      row.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          navigate();
        }
      });
    });

    $$('[data-delta-read]', el).forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const id = btn.dataset.deltaRead;
        if (state.readDeltas.has(id)) state.readDeltas.delete(id);
        else state.readDeltas.add(id);
        syncShellState();
        renderToday();
      });
    });
  }

  /* ========================================================================
     5. HERO 2 — 证券研究 (Research: Apple Stocks × TradingView Pro)
     ======================================================================== */
  let researchResizeObserver = null;
  let researchRenderedOnce = false;

  function syncReplayCutoff() {
    const symObj = DATA.SYMBOLS[state.symbol];
    const daily = symObj.bars['1d'];
    const maxIdx = daily.length - 1;
    state.replay.index = Math.max(20, Math.min(maxIdx, state.replay.index));
    state.replay.cutoffTs = daily[state.replay.index].t;
  }

  function getSlicedBars(symKey, tf) {
    const all = DATA.SYMBOLS[symKey].bars[tf] || [];
    if (!state.replay.active || state.replay.cutoffTs == null) return all;
    return all.filter((b) => b.t <= state.replay.cutoffTs);
  }

  function getReplayCutoffText() {
    if (!state.replay.active || !state.replay.cutoffTs) return '';
    return new Date(state.replay.cutoffTs).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
  }

  function renderResearch() {
    const el = $('#view-research');
    if (!el) return;

    // Auto-collapse watchlist on compact desktop <= 1160px unless user explicitly opened it
    const autoCollapseWl = window.innerWidth <= 1160 && window.innerWidth > 900 && !state.watchlistUserToggled;
    const isWlCollapsed = state.watchlistCollapsed || autoCollapseWl;

    const symObj = DATA.SYMBOLS[state.symbol];
    const dailyAll = symObj.bars['1d'];
    if (state.replay.active && state.replay.cutoffTs == null) syncReplayCutoff();

    const activeBars = getSlicedBars(state.symbol, state.splitMode ? '1d' : state.tf);
    const lastBar = activeBars[activeBars.length - 1] || dailyAll[dailyAll.length - 1];
    const prevBar = activeBars[activeBars.length - 2] || lastBar;
    const displayPrice = state.replay.active ? lastBar.close : symObj.price;
    const displayChgPct = state.replay.active
      ? ((lastBar.close - prevBar.close) / Math.max(0.01, prevBar.close)) * 100
      : symObj.changePct;

    const wlRows = DATA.SYMBOL_ORDER.map((k) => {
      const s = DATA.SYMBOLS[k];
      const closes = s.bars['1d'].slice(-24).map((b) => b.close);
      const active = k === state.symbol;
      return `
        <button class="wl-row ${active ? 'active' : ''}" type="button" data-wl-sym="${esc(k)}">
          <div style="min-width:0;">
            <span class="wl-sym">${esc(s.symbol)}</span>
            <span class="wl-cn">${esc(s.cnName)}</span>
          </div>
          ${buildSparklineSvg(closes, s.changePct >= 0, 34, 16, 'wl-spark')}
          <div class="wl-right">
            <span class="wl-price">${fmtPrice(s.price, s)}</span>
            <span class="wl-chg ${deltaPillClass(s.changePct)}">${fmtPct(s.changePct)}</span>
          </div>
        </button>`;
    }).join('');

    const mobileChips = DATA.SYMBOL_ORDER.map((k) => {
      const s = DATA.SYMBOLS[k];
      return `<button class="chip ${k === state.symbol ? 'active' : ''}" type="button" data-wl-sym="${esc(k)}">${esc(s.symbol)} <span class="tabular">${fmtPct(s.changePct)}</span></button>`;
    }).join('');

    const tfs = ['15m', '1h', '4h', '1d', '1w'];
    const tfBtns = tfs.map((tf) =>
      `<button class="seg-btn ${(!state.splitMode && state.tf === tf) || (state.splitMode && tf === '1d') ? 'active' : ''}" type="button" data-tf="${tf}">${tf}</button>`
    ).join('');

    const confInline = (symObj.confluence || []).map((c) => {
      const cls = c.bias === 'up' ? 'txt-up' : (c.bias === 'down' ? 'txt-down' : 'txt-muted');
      return `<span class="res-inline-item"><strong class="tabular">${esc(c.tf)}</strong> <span class="${cls}">${esc(c.trend)}</span></span>`;
    }).join('<span class="txt-muted">·</span>');

    const visibleAnchors = (symObj.historicalSignals || []).filter((sig) => {
      if (!state.replay.active || !state.replay.cutoffTs) return true;
      const b = dailyAll[sig.barIndex];
      return !b || b.t <= state.replay.cutoffTs;
    });

    const visibleEvents = (symObj.events || []);

    el.innerHTML = `
      <div id="researchLayout" class="research-layout ${state.fullscreen ? 'is-fullscreen' : ''}">
        <!-- Mobile horizontal symbol strip -->
        <div class="mobile-symbol-strip">${mobileChips}</div>

        <!-- Left Watchlist -->
        <aside id="researchWatchlist" class="research-watchlist ${isWlCollapsed ? 'is-collapsed' : ''}" aria-label="自选标的">
          <div class="pane-head">
            <span class="pane-kicker">自选标的</span>
            <button id="btnCollapseWl" class="icon-btn" type="button" title="收起自选栏 (⌘[)" aria-label="收起自选栏">
              <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                <path d="M8.8 3.2L5 7L8.8 10.8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
            </button>
          </div>
          <div class="wl-list">${wlRows}</div>
        </aside>

        <div id="splitLeft" class="splitter-handle ${isWlCollapsed ? 'is-hidden' : ''}" data-split="watchlist" role="separator" aria-orientation="vertical" aria-label="调整自选栏宽度"></div>

        <!-- Center Candlestick Stage -->
        <div id="researchCenter" class="research-center">
          <div class="chart-header">
            <div class="chart-head-left">
              ${isWlCollapsed ? `
                <button id="btnExpandWl" class="icon-btn" type="button" title="展开自选栏 (⌘[)" aria-label="展开自选栏">
                  <svg width="15" height="15" viewBox="0 0 15 15" fill="none" aria-hidden="true">
                    <path d="M5.5 3.5L9.5 7.5L5.5 11.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
                  </svg>
                </button>` : ''}
              <span class="chart-sym">${esc(symObj.symbol)}</span>
              <span class="chart-price">${fmtPrice(displayPrice, symObj)}</span>
              <span class="chart-delta ${deltaClass(displayChgPct)}">${fmtPct(displayChgPct)}</span>
              <button id="btnDataQualityPop" class="pill-trigger" type="button" aria-haspopup="true">
                <span aria-hidden="true">ⓘ</span>
                <span>IEX 免费代理</span>
              </button>
            </div>

            <div class="chart-head-right">
              <div class="segmented" id="segTimeframe" role="tablist" aria-label="K 线周期">
                <span class="seg-thumb"></span>
                ${tfBtns}
              </div>
              <button id="btnSplitMode" class="ghost-btn ${state.splitMode ? 'is-active' : ''}" type="button" title="双图 1d+4h 同步视图">双图 1d+4h</button>
              <button id="btnReplayToggle" class="ghost-btn ${state.replay.active ? 'is-active' : ''}" type="button" title="防前视回放模式 (R)">回放</button>
              <button id="btnFullscreenToggle" class="ghost-btn ${state.fullscreen ? 'is-active' : ''}" type="button" title="图表聚焦全屏 (F)">${state.fullscreen ? '退出全屏' : '全屏'}</button>
              ${state.inspectorCollapsed ? `
                <button id="btnExpandInsp" class="icon-btn" type="button" title="展开右侧检视栏 (⌘])" aria-label="展开右侧检视栏">
                  <svg width="15" height="15" viewBox="0 0 15 15" fill="none" aria-hidden="true">
                    <path d="M9.5 3.5L5.5 7.5L9.5 11.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
                  </svg>
                </button>` : ''}
            </div>
          </div>

          <div id="chartViewport" class="chart-viewport">
            <div class="chart-pane" id="paneMain">
              <div id="hudMain" class="chart-hud"></div>
              <canvas id="chartCanvasMain"></canvas>
            </div>
            ${state.splitMode ? `
              <div class="chart-pane chart-pane-sub" id="paneSub">
                <div id="hudSub" class="chart-hud"></div>
                <canvas id="chartCanvasSub"></canvas>
              </div>
            ` : ''}
          </div>

          <!-- Dedicated 38px Docked Apple Glass Replay Strip (Zero overlap over candles/volume/axis) -->
          <div id="replayDock" class="replay-dock ${state.replay.active ? '' : 'is-hidden'}" role="region" aria-label="防前视回放控制条">
            <span class="replay-label"><span class="status-dot status-dot-warn"></span>防前视回放</span>
            <button id="btnReplayPrev" class="icon-btn" type="button" title="上一根已收盘 K 线 (←)" aria-label="后退一根 K 线">
              <svg width="14" height="14" viewBox="0 0 14 14" fill="none"><path d="M8.8 3.2L5 7L8.8 10.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
            <input id="replaySlider" class="replay-slider" type="range" min="20" max="${dailyAll.length - 1}" value="${state.replay.index}" aria-label="回放时间游标" />
            <button id="btnReplayNext" class="icon-btn" type="button" title="下一根已收盘 K 线 (→)" aria-label="前进一根 K 线">
              <svg width="14" height="14" viewBox="0 0 14 14" fill="none"><path d="M5.2 3.2L9 7L5.2 10.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
            <span id="replayCutoffLabel" class="replay-time">${esc(getReplayCutoffText())}</span>
            <button id="btnReplayExit" class="ghost-btn" type="button">退出</button>
          </div>

          <!-- Collapsible 38px Bottom Resonance Strip -->
          <div id="resonanceStrip" class="resonance-strip ${state.resonanceExpanded ? 'is-expanded' : ''}">
            <div id="resonanceBar" class="resonance-bar" role="button" tabindex="0" aria-expanded="${state.resonanceExpanded}">
              <div class="resonance-summary">
                <span class="res-title">多周期共振</span>
                <span class="txt-muted">·</span>
                ${confInline}
                <span class="txt-muted">·</span>
                <span class="res-inline-item txt-muted">历史锚点 ${visibleAnchors.length}</span>
              </div>
              <span class="txt-muted" style="font-size:11.5px;white-space:nowrap;">${state.resonanceExpanded ? '收起 ▾' : '展开 ▴'}</span>
            </div>
            <div class="resonance-body">
              <div>
                <h4 class="res-col-title">4-TF Wilder 共振矩阵</h4>
                <table class="clean-table">
                  <thead><tr><th>周期</th><th>结构</th><th class="num">Wilder RSI</th><th class="num">ATR14</th></tr></thead>
                  <tbody>
                    ${(symObj.confluence || []).map((c) => {
                      const sBars = getSlicedBars(state.symbol, c.tf);
                      const lb = sBars[sBars.length - 1];
                      const rsiText = lb && lb.rsi14 != null ? lb.rsi14.toFixed(1) : '—';
                      const atrText = lb && lb.atr14 != null ? `${symObj.currencySymbol}${lb.atr14 >= 1000 ? Math.round(lb.atr14).toLocaleString('en-US') : lb.atr14.toFixed(2)}` : '—';
                      return `<tr>
                        <td class="tabular" style="font-weight:600;">${esc(c.tf)}</td>
                        <td class="txt-secondary">${esc(c.structure)}</td>
                        <td class="num">${esc(rsiText)}</td>
                        <td class="num txt-muted">${esc(atrText)}</td>
                      </tr>`;
                    }).join('')}
                  </tbody>
                </table>
              </div>
              <div>
                <h4 class="res-col-title">历史信号锚点（点击跳入回放）</h4>
                ${visibleAnchors.length ? visibleAnchors.map((sig) => `
                  <div class="summary-row" style="padding:7px 0;">
                    <div>
                      <div style="font-size:12px;font-weight:550;">${esc(sig.date)} · ${esc(sig.strategy)}</div>
                      <div style="font-size:11px;" class="txt-muted">${fmtPrice(sig.price, symObj)} · 5日 ${esc(sig.outcome5d)}</div>
                    </div>
                    <button class="ghost-btn" type="button" data-anchor-idx="${sig.barIndex}">回放 →</button>
                  </div>`).join('') : '<p class="insp-note">当前标的暂无已归档信号锚点。</p>'}
              </div>
              <div>
                <h4 class="res-col-title">近期事件窗口</h4>
                ${visibleEvents.map((ev) => `
                  <div class="summary-row" style="padding:7px 0;">
                    <div>
                      <div style="font-size:12px;font-weight:520;">${esc(ev.title)}</div>
                      <div style="font-size:11px;" class="txt-muted">${esc(ev.date)} · ${esc(ev.impact)}</div>
                    </div>
                  </div>`).join('')}
              </div>
            </div>
          </div>
        </div>

        <div id="splitRight" class="splitter-handle ${state.inspectorCollapsed ? 'is-hidden' : ''}" data-split="inspector" role="separator" aria-orientation="vertical" aria-label="调整检视栏宽度"></div>

        <!-- Right Focus Inspector -->
        <aside id="researchInspector" class="research-inspector ${state.inspectorCollapsed ? 'is-collapsed' : ''}" aria-label="标的检视面板">
          <div class="inspector-head">
            <div class="segmented segmented-full" id="segInspector" role="tablist" aria-label="检视面板切换">
              <span class="seg-thumb"></span>
              <button class="seg-btn ${state.inspectorTab === 'regime' ? 'active' : ''}" type="button" data-insp="regime">概览</button>
              <button class="seg-btn ${state.inspectorTab === 'financials' ? 'active' : ''}" type="button" data-insp="financials">财务</button>
              <button class="seg-btn ${state.inspectorTab === 'ai' ? 'active' : ''}" type="button" data-insp="ai">AI</button>
              <button class="seg-btn ${state.inspectorTab === 'plan' ? 'active' : ''}" type="button" data-insp="plan">计划</button>
            </div>
          </div>
          <div id="inspectorBody" class="inspector-body"></div>
        </aside>
      </div>
    `;

    bindResearchEvents(el);
    renderInspectorBody();
    attachChartInteractions();
    drawAllResearchCharts();
    scheduleSegmentedSync(el);

    if (researchResizeObserver) researchResizeObserver.disconnect();
    const vp = $('#chartViewport', el);
    if (vp && typeof ResizeObserver !== 'undefined') {
      researchResizeObserver = new ResizeObserver(() => {
        drawAllResearchCharts();
        positionSegmentedThumbs(el);
      });
      researchResizeObserver.observe(vp);
    }
    researchRenderedOnce = true;
  }

  function bindResearchEvents(el) {
    // Watchlist switching (0ms instant!)
    $$('[data-wl-sym]', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextSym = btn.dataset.wlSym;
        if (nextSym === state.symbol) return;
        state.symbol = nextSym;
        state.activeQaAnswer = null;
        state.chartView.offsetFromEnd = 0;
        if (state.replay.active) syncReplayCutoff();
        syncShellState();
        renderResearch();
      });
    });

    const collapseWl = $('#btnCollapseWl', el);
    if (collapseWl) {
      collapseWl.addEventListener('click', () => {
        state.watchlistCollapsed = true;
        state.watchlistUserToggled = true;
        renderResearch();
      });
    }
    const expandWl = $('#btnExpandWl', el);
    if (expandWl) {
      expandWl.addEventListener('click', () => {
        state.watchlistCollapsed = false;
        state.watchlistUserToggled = true;
        renderResearch();
      });
    }
    const expandInsp = $('#btnExpandInsp', el);
    if (expandInsp) {
      expandInsp.addEventListener('click', () => {
        state.inspectorCollapsed = false;
        renderResearch();
      });
    }

    // Timeframe segmented buttons
    $$('#segTimeframe .seg-btn', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        state.tf = btn.dataset.tf;
        state.splitMode = false;
        state.chartView.offsetFromEnd = 0;
        syncShellState();
        renderResearch();
      });
    });

    // Split 1d+4h
    $('#btnSplitMode', el).addEventListener('click', () => {
      state.splitMode = !state.splitMode;
      state.chartView.offsetFromEnd = 0;
      syncShellState();
      renderResearch();
    });

    // Replay toggle
    $('#btnReplayToggle', el).addEventListener('click', toggleReplayMode);

    // Fullscreen toggle
    $('#btnFullscreenToggle', el).addEventListener('click', () => {
      state.fullscreen = !state.fullscreen;
      renderResearch();
    });

    // Data quality origin-aware popover
    $('#btnDataQualityPop', el).addEventListener('click', (e) => {
      openDataQualityPopover(e.currentTarget);
    });

    // Replay floating dock controls
    $('#btnReplayPrev', el).addEventListener('click', () => stepReplay(-1));
    $('#btnReplayNext', el).addEventListener('click', () => stepReplay(1));
    $('#btnReplayExit', el).addEventListener('click', exitReplayMode);
    $('#replaySlider', el).addEventListener('input', (e) => {
      state.replay.index = Number(e.target.value);
      syncReplayCutoff();
      updateReplayLiveUI();
    });

    // Bottom resonance strip collapse/expand
    const resBar = $('#resonanceBar', el);
    const toggleRes = () => {
      state.resonanceExpanded = !state.resonanceExpanded;
      $('#resonanceStrip', el).classList.toggle('is-expanded', state.resonanceExpanded);
      resBar.setAttribute('aria-expanded', String(state.resonanceExpanded));
      const hint = resBar.querySelector('span:last-child');
      if (hint) hint.textContent = state.resonanceExpanded ? '收起 ▾' : '展开 ▴';
      drawAllResearchCharts();
    };
    resBar.addEventListener('click', toggleRes);
    resBar.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        toggleRes();
      }
    });

    // Historical anchors jump into replay
    $$('[data-anchor-idx]', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.dataset.anchorIdx);
        state.replay.active = true;
        state.replay.index = idx;
        syncReplayCutoff();
        renderResearch();
      });
    });

    // Inspector tabs
    $$('#segInspector .seg-btn', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        state.inspectorTab = btn.dataset.insp;
        $$('#segInspector .seg-btn', el).forEach((b) => b.classList.toggle('active', b === btn));
        scheduleSegmentedSync($('#segInspector', el));
        renderInspectorBody();
      });
    });

    // 1:1 Pointer Capture + Apple rubberband() Splitters
    bindSplitter($('#splitLeft', el), $('#researchWatchlist', el), 'watchlist', 196, 300);
    bindSplitter($('#splitRight', el), $('#researchInspector', el), 'inspector', 248, 380);
  }

  function bindSplitter(handle, panel, side, minW, maxW) {
    if (!handle || !panel) return;
    let dragging = false;
    let startX = 0;
    let startW = 0;
    let currentOvershoot = 0;

    handle.addEventListener('pointerdown', (e) => {
      if (dragging) return;
      dragging = true;
      handle.setPointerCapture(e.pointerId);
      handle.classList.add('dragging');
      startX = e.clientX;
      startW = panel.getBoundingClientRect().width;
      currentOvershoot = 0;
      panel.style.transition = 'none';
    });

    handle.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      const rawW = side === 'watchlist' ? startW + dx : startW - dx;

      if (rawW < minW) {
        currentOvershoot = rawW - minW;
        const damped = rubberband(currentOvershoot, 180, 0.55);
        panel.style.width = `${minW}px`;
        panel.style.flexBasis = `${minW}px`;
        panel.style.transform = `translateX(${side === 'watchlist' ? damped * 0.45 : -damped * 0.45}px)`;
      } else if (rawW > maxW) {
        currentOvershoot = rawW - maxW;
        const damped = rubberband(currentOvershoot, 180, 0.55);
        panel.style.width = `${maxW}px`;
        panel.style.flexBasis = `${maxW}px`;
        panel.style.transform = `translateX(${side === 'watchlist' ? damped * 0.45 : -damped * 0.45}px)`;
      } else {
        currentOvershoot = 0;
        panel.style.width = `${Math.round(rawW)}px`;
        panel.style.flexBasis = `${Math.round(rawW)}px`;
        panel.style.transform = 'translateX(0px)';
      }
      drawAllResearchCharts();
    });

    const endDrag = (e) => {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove('dragging');
      try { handle.releasePointerCapture(e.pointerId); } catch (_) {}
      // Critically damped spring-back to clamped edge
      panel.style.transition = 'transform 260ms var(--ease-out)';
      panel.style.transform = 'translateX(0px)';
      const finalW = Math.round(panel.getBoundingClientRect().width);
      document.documentElement.style.setProperty(side === 'watchlist' ? '--watchlist-w' : '--inspector-w', `${finalW}px`);
      setTimeout(() => {
        panel.style.transition = '';
        drawAllResearchCharts();
      }, 270);
    };

    handle.addEventListener('pointerup', endDrag);
    handle.addEventListener('pointercancel', endDrag);
  }

  function toggleReplayMode() {
    const symObj = DATA.SYMBOLS[state.symbol];
    const daily = symObj.bars['1d'];
    if (!state.replay.active) {
      state.replay.active = true;
      state.replay.index = Math.max(20, daily.length - 16);
      syncReplayCutoff();
    } else {
      state.replay.active = false;
      state.replay.cutoffTs = null;
    }
    state.chartView.offsetFromEnd = 0;
    renderResearch();
  }

  function exitReplayMode() {
    if (!state.replay.active) return;
    state.replay.active = false;
    state.replay.cutoffTs = null;
    state.chartView.offsetFromEnd = 0;
    renderResearch();
  }

  function stepReplay(delta) {
    if (!state.replay.active) return;
    const daily = DATA.SYMBOLS[state.symbol].bars['1d'];
    const next = Math.max(20, Math.min(daily.length - 1, state.replay.index + delta));
    if (next === state.replay.index) return;
    state.replay.index = next;
    syncReplayCutoff();
    updateReplayLiveUI();
  }

  function updateReplayLiveUI() {
    const symObj = DATA.SYMBOLS[state.symbol];
    const bars = getSlicedBars(state.symbol, state.splitMode ? '1d' : state.tf);
    const lb = bars[bars.length - 1];
    const pb = bars[bars.length - 2] || lb;
    const priceEl = $('#view-research .chart-price');
    const deltaEl = $('#view-research .chart-delta');
    const cutoffEl = $('#replayCutoffLabel');
    const sliderEl = $('#replaySlider');
    if (lb && priceEl && deltaEl) {
      const pct = ((lb.close - pb.close) / Math.max(0.01, pb.close)) * 100;
      priceEl.textContent = fmtPrice(lb.close, symObj);
      deltaEl.textContent = fmtPct(pct);
      deltaEl.className = `chart-delta ${deltaClass(pct)}`;
    }
    if (cutoffEl) cutoffEl.textContent = getReplayCutoffText();
    if (sliderEl) sliderEl.value = String(state.replay.index);
    drawAllResearchCharts();
    renderInspectorBody();
  }

  /* ========================================================================
     5b. Research Inspector Body (概览 | 财务 | AI | 计划)
     ======================================================================== */
  function renderInspectorBody() {
    const body = $('#inspectorBody');
    if (!body) return;
    const symObj = DATA.SYMBOLS[state.symbol];

    if (state.inspectorTab === 'regime') {
      if (state.replay.active) {
        // Strictly causal replay-synced regime & strategy evaluation (zero future leakage!)
        const causalDaily = getSlicedBars(state.symbol, '1d');
        const cutBar = causalDaily[causalDaily.length - 1];
        const causal4h = getSlicedBars(state.symbol, '4h');
        const cut4h = causal4h[causal4h.length - 1];
        const recent20 = causalDaily.slice(-20);
        const avgVol20 = recent20.reduce((sum, b) => sum + b.volume, 0) / Math.max(1, recent20.length);
        const volRatio = cutBar ? (cutBar.volume / Math.max(1, avgVol20)) : 1;

        const close = cutBar ? cutBar.close : symObj.price;
        const ema20 = cutBar ? cutBar.ema20 : null;
        const sma60 = cutBar ? cutBar.sma60 : null;
        const rsi14 = cutBar ? cutBar.rsi14 : null;
        const atr14 = cutBar ? cutBar.atr14 : null;
        const atrPct = atr14 != null ? (atr14 / Math.max(0.01, close)) * 100 : null;
        const cutDate = cutBar ? cutBar.dateLabel : getReplayCutoffText().slice(0, 10);

        let trendTitle = '区间震荡';
        let trendCode = 'RANGE';
        if (ema20 != null && close > ema20 && (sma60 == null || ema20 >= sma60)) {
          trendTitle = '上升趋势';
          trendCode = 'UP';
        } else if (ema20 != null && close < ema20 && (sma60 == null || ema20 <= sma60)) {
          trendTitle = '下行趋势';
          trendCode = 'DOWN';
        }

        let volLabel = '正常波动 (Normal Vol)';
        let volCode = 'NORMAL';
        if (atrPct == null) {
          volLabel = '预热期 (样本不足)';
          volCode = 'WARMUP';
        } else if (atrPct >= 3.2) {
          volLabel = '高波动 (High Vol)';
          volCode = 'HIGH';
        } else if (atrPct <= 1.5) {
          volLabel = '低波动 (Low Vol)';
          volCode = 'LOW';
        }
        const regimeCode = `${trendCode}_${volCode}`;

        const emaRel = ema20 != null
          ? `收盘 ${fmtPrice(close, symObj)} ${close >= ema20 ? '>' : '<'} Wilder EMA20 (${fmtPrice(ema20, symObj)})`
          : `收盘 ${fmtPrice(close, symObj)}（EMA20 预热期空值）`;
        const smaRel = sma60 != null
          ? `，${close >= sma60 ? '高于' : '低于'} SMA60 (${fmtPrice(sma60, symObj)})`
          : '（SMA60 预热期空值）';
        const causalNote = `截至 ${cutDate} 已收盘：${emaRel}${smaRel}；Wilder RSI(14) = ${rsi14 != null ? rsi14.toFixed(1) : '—'}，ATR(14) = ${atr14 != null ? fmtPrice(atr14, symObj) : '—'}。`;

        const c1Ok = ema20 != null && close > ema20;
        const c2Ok = volRatio >= 1.2;
        const c3Ok = Boolean(cut4h && cut4h.ema20 != null && cut4h.close > cut4h.ema20);
        const momScore = (c1Ok ? 1 : 0) + (c2Ok ? 1 : 0) + (c3Ok ? 1 : 0);

        const s1Ok = sma60 != null && close > sma60;
        const s2Ok = atr14 != null;

        const r1Ok = rsi14 != null && rsi14 <= 30.0;
        const r2Ok = trendCode === 'RANGE';

        const causalMatches = [
          {
            name: '短线动量延续',
            status: momScore === 3 ? 'MATCH' : (momScore >= 2 ? 'WATCH' : 'FAIL'),
            statusLabel: momScore === 3 ? '条件满足 · 因果观察' : (momScore >= 2 ? '接近条件 · 观察' : '不满足'),
            meta: `截断 ${cutDate} 因果重算 · 0/6 Validated`,
            checks: [
              { ok: c1Ok, text: ema20 != null ? `收盘 ${fmtPrice(close, symObj)} ${c1Ok ? '>' : '≤'} EMA20 ${fmtPrice(ema20, symObj)}` : 'EMA20 预热期（<20 根返回空值）' },
              { ok: c2Ok, text: `截断日量比 ${volRatio.toFixed(2)}× ${c2Ok ? '≥' : '<'} 1.20× 阈值` },
              { ok: c3Ok, text: cut4h && cut4h.ema20 != null ? `4h 因果收盘 ${fmtPrice(cut4h.close, symObj)} ${c3Ok ? '>' : '≤'} 4h EMA20 ${fmtPrice(cut4h.ema20, symObj)}` : '4h 因果均线预热中' }
            ]
          },
          {
            name: '波段结构与 ATR 止损',
            status: s1Ok && s2Ok ? 'MATCH' : 'WATCH',
            statusLabel: s1Ok && s2Ok ? '结构完整 · 因果观察' : '结构待确认',
            meta: `截断 ${cutDate} · Wilder ATR14 因果口径`,
            checks: [
              { ok: s1Ok, text: sma60 != null ? `收盘 ${fmtPrice(close, symObj)} ${s1Ok ? '>' : '≤'} SMA60 ${fmtPrice(sma60, symObj)}` : 'SMA60 预热期（<60 根返回空值）' },
              { ok: s2Ok, text: atr14 != null ? `Wilder ATR(14) = ${fmtPrice(atr14, symObj)} (${atrPct.toFixed(2)}%)，1.5× 止损距 ${fmtPrice(atr14 * 1.5, symObj)}` : 'Wilder ATR(14) 预热期空值' }
            ]
          },
          {
            name: 'Wilder RSI 极端回归',
            status: r1Ok && r2Ok ? 'MATCH' : (r1Ok || r2Ok ? 'WATCH' : 'FAIL'),
            statusLabel: r1Ok && r2Ok ? '条件满足 · 因果观察' : '不满足',
            meta: `截断 ${cutDate} · 仅适用震荡体制`,
            checks: [
              { ok: r1Ok, text: rsi14 != null ? `Wilder RSI(14) = ${rsi14.toFixed(1)}（超卖触发阈 ≤30.0）` : 'Wilder RSI(14) 预热期（<14 根返回空值）' },
              { ok: r2Ok, text: `截断体制为 ${regimeCode}，${r2Ok ? '允许均值回归评估' : '趋势体制禁用逆势回归'}` }
            ]
          }
        ];

        const causalMatchesHtml = causalMatches.map((m) => {
          const icon = m.status === 'MATCH'
            ? '<span class="txt-up" aria-hidden="true">✓</span>'
            : (m.status === 'WATCH' ? '<span class="txt-warn" aria-hidden="true">·</span>' : '<span class="txt-muted" aria-hidden="true">✕</span>');
          const checks = m.checks.map((c) => `
            <li>
              <span class="${c.ok ? 'txt-up' : 'txt-muted'}">${c.ok ? '✓' : '✕'}</span>
              <span>${esc(c.text)}</span>
            </li>`).join('');
          return `
            <div class="check-item">
              <div class="check-item-head">
                <span class="check-name">${icon} ${esc(m.name)}</span>
                <span class="txt-muted" style="font-size:11px;">${esc(m.statusLabel)}</span>
              </div>
              <div class="check-meta tabular">${esc(m.meta)}</div>
              <ul class="check-lines">${checks}</ul>
            </div>`;
        }).join('');

        body.innerHTML = `
          <div class="insp-causal-banner"><strong>防前视屏障已锁定</strong> · 仅展示截至 <span class="tabular" style="white-space:nowrap;">${esc(getReplayCutoffText())}</span> 的已收盘因果状态，未来财报与 AI 投研已自动隔离。</div>
          <div class="insp-section">
            <div class="insp-kicker">因果市场体制（截断 ${esc(cutDate)}）</div>
            <div class="insp-regime-title">
              <span>${esc(trendTitle)}</span>
              <span class="delta-pill delta-neutral">${esc(regimeCode)}</span>
            </div>
            <div style="font-size:12px;margin-top:3px;" class="txt-muted">${esc(volLabel)}</div>
            <p class="insp-note">${esc(causalNote)}</p>
          </div>
          <div class="insp-section">
            <div class="insp-kicker">规则策略因果清单</div>
            ${causalMatchesHtml}
          </div>
        `;
        return;
      }

      const matchesHtml = (symObj.strategyMatches || []).map((m) => {
        const icon = m.status === 'MATCH'
          ? '<span class="txt-up" aria-hidden="true">✓</span>'
          : (m.status === 'WATCH' ? '<span class="txt-warn" aria-hidden="true">·</span>' : '<span class="txt-muted" aria-hidden="true">✕</span>');
        const checks = (m.checks || []).map((c) => `
          <li>
            <span class="${c.ok ? 'txt-up' : 'txt-muted'}">${c.ok ? '✓' : '✕'}</span>
            <span>${esc(c.text)}</span>
          </li>`).join('');
        return `
          <div class="check-item">
            <div class="check-item-head">
              <span class="check-name">${icon} ${esc(m.name.replace(/\s*\([^)]*\)/, ''))}</span>
              <span class="txt-muted" style="font-size:11px;">${esc(m.statusLabel)}</span>
            </div>
            <div class="check-meta tabular">N=${m.oosN} · ${esc(m.arenaStatus)}</div>
            <ul class="check-lines">${checks}</ul>
          </div>`;
      }).join('');

      body.innerHTML = `
        <div class="insp-section">
          <div class="insp-kicker">客观市场体制（无主观综合分）</div>
          <div class="insp-regime-title">
            <span>${esc(symObj.regime.trend.replace(/\s*\([^)]*\)/, ''))}</span>
            <span class="delta-pill delta-neutral">${esc(symObj.regime.code)}</span>
          </div>
          <div style="font-size:12px;margin-top:3px;" class="txt-muted">${esc(symObj.regime.vol)}</div>
          <p class="insp-note">${esc(symObj.regime.note)}</p>
        </div>

        <div class="insp-section">
          <div class="insp-kicker">规则策略清单</div>
          ${matchesHtml}
        </div>
      `;
      return;
    }

    if (state.inspectorTab === 'financials') {
      const fin = symObj.financials;
      const rows = (fin.periods || []).map((p, idx) => {
        const key = `${state.symbol}:${idx}`;
        const isOpen = state.openFinRows.has(key);
        return `
          <div class="fin-row ${isOpen ? 'is-open' : ''}" data-fin-key="${esc(key)}" tabindex="0" role="button">
            <div class="fin-row-top">
              <span class="fin-label">${esc(p.metric)}</span>
              <span class="fin-val">${esc(p.fy26)}</span>
            </div>
            <div class="fin-sub">
              <span>同比 ${esc(p.yoy)}</span>
              <span>Q3 单季 ${esc(p.q3Single)}</span>
            </div>
            <div class="fin-formula">
              <div><strong>计算口径：</strong>${esc(p.formula)}</div>
              <div class="txt-muted" style="margin-top:3px;">来源：${esc(fin.filingRef)}</div>
            </div>
          </div>`;
      }).join('');

      const peers = (fin.peers || []).map((p) => `
        <tr>
          <td style="font-weight:${p.symbol === state.symbol ? '620' : '480'};">${esc(p.symbol)}</td>
          <td class="num">${esc(p.pe)}</td>
          <td class="num">${esc(p.revGrowth)}</td>
          <td class="num">${esc(p.grossMargin)}</td>
        </tr>`).join('');

      body.innerHTML = `
        <div class="insp-section">
          <div class="insp-kicker">法定财报 · PIT 事实还原</div>
          <div style="font-size:11.5px;margin-bottom:8px;" class="txt-muted">${esc(fin.source)}</div>
          ${rows}
          <div style="font-size:11px;margin-top:8px;" class="txt-muted">点击任意指标行展开 SEC 原始口径与公式说明</div>
        </div>
        <div class="insp-section">
          <div class="insp-kicker">同业核心估值对照</div>
          <table class="clean-table">
            <thead><tr><th>标的</th><th class="num">P/E</th><th class="num">增速</th><th class="num">毛利</th></tr></thead>
            <tbody>${peers}</tbody>
          </table>
        </div>
      `;

      $$('.fin-row', body).forEach((row) => {
        const toggle = () => {
          const k = row.dataset.finKey;
          if (state.openFinRows.has(k)) state.openFinRows.delete(k);
          else state.openFinRows.add(k);
          row.classList.toggle('is-open', state.openFinRows.has(k));
        };
        row.addEventListener('click', toggle);
        row.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); }
        });
      });
      return;
    }

    if (state.inspectorTab === 'ai') {
      // Fail-Closed cleanly during Anti-Lookahead Replay Mode
      if (state.replay.active) {
        body.innerHTML = `
          <div class="ai-locked-state">
            <div class="ai-locked-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
                <rect x="3.5" y="8" width="11" height="7.5" rx="2" stroke="currentColor" stroke-width="1.4"/>
                <path d="M6 8V5.8C6 4.14 7.34 2.8 9 2.8C10.66 2.8 12 4.14 12 5.8V8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
              </svg>
            </div>
            <div style="font-size:14px;font-weight:600;">防前视屏障已拦截 AI 投研</div>
            <p class="insp-note" style="margin:0;">
              当前处于历史回放（截至 ${esc(getReplayCutoffText())}）。为杜绝未来财报与事后观点泄露，AI 证据检索与问答默认 Fail-Closed 闭锁。
            </p>
            <button id="btnExitReplayFromAi" class="btn btn-primary" type="button" style="margin-top:6px;">退出回放以恢复 AI 投研</button>
          </div>
        `;
        $('#btnExitReplayFromAi', body).addEventListener('click', exitReplayMode);
        return;
      }

      const ai = symObj.aiResearch;
      const injectCitePills = (text) => esc(text).replace(/\[(E\d+)\]/g, (_, cid) =>
        `<button class="cite-pill" type="button" data-cite-id="${cid}">[${cid}]</button>`
      );

      const factsHtml = (ai.facts || []).map((f) => {
        const refs = (f.refs || []).map((r) => `<button class="cite-pill" type="button" data-cite-id="${esc(r)}">[${esc(r)}]</button>`).join('');
        return `<li>${esc(f.text)} ${refs}</li>`;
      }).join('');

      const infHtml = (ai.inferences || []).map((f) => {
        const refs = (f.refs || []).map((r) => `<button class="cite-pill" type="button" data-cite-id="${esc(r)}">[${esc(r)}]</button>`).join('');
        return `<li>${esc(f.text)} ${refs}</li>`;
      }).join('');

      const qaChips = (ai.qaPresets || []).map((qa, idx) =>
        `<button class="qa-chip" type="button" data-qa-idx="${idx}">${esc(qa.q)}</button>`
      ).join('');

      body.innerHTML = `
        <div class="insp-section">
          <div class="insp-kicker">证据事实（可点击 [E] 核验原件）</div>
          <div style="font-size:11px;margin-bottom:8px;" class="txt-muted">本地 Ollama 127.0.0.1:11434 · 零持仓外发</div>
          <ul class="ai-list">${factsHtml}</ul>
        </div>

        <div class="insp-section">
          <div class="insp-kicker">逻辑推演与反脆弱</div>
          <ul class="ai-list">${infHtml}</ul>
          <p class="insp-note"><strong>多头前提：</strong>${injectCitePills(ai.bullCase)}</p>
          <p class="insp-note"><strong>空头风险：</strong>${injectCitePills(ai.bearCase)}</p>
          <p class="insp-note"><strong>事前验尸：</strong>${injectCitePills(ai.preMortem)}</p>
        </div>

        <div class="insp-section">
          <div class="insp-kicker">快捷证据问答</div>
          <div style="display:flex;flex-direction:column;gap:6px;">${qaChips}</div>
          ${state.activeQaAnswer ? `<div class="qa-answer-box">${injectCitePills(state.activeQaAnswer)}</div>` : ''}
        </div>
      `;

      $$('[data-cite-id]', body).forEach((pill) => {
        pill.addEventListener('click', (e) => {
          const cid = pill.dataset.citeId;
          const cite = ai.citations && ai.citations[cid];
          if (cite) openEvidencePopover(e.currentTarget, cite);
        });
      });

      $$('[data-qa-idx]', body).forEach((chip) => {
        chip.addEventListener('click', () => {
          const qa = ai.qaPresets[Number(chip.dataset.qaIdx)];
          if (!qa) return;
          state.activeQaAnswer = qa.a;
          renderInspectorBody();
        });
      });
      return;
    }

    if (state.inspectorTab === 'plan') {
      const p = state.plansBySymbol[state.symbol];
      const riskPerShare = Math.max(0.01, Math.abs(p.entry - p.stop));
      const rewardPerShare = Math.max(0, Math.abs(p.target - p.entry));
      const rr = rewardPerShare / riskPerShare;
      const shares = Math.max(1, Math.floor(p.riskBudget / riskPerShare));
      const notional = shares * p.entry;
      const riskPct = (p.riskBudget / Math.max(1, p.accountEquity)) * 100;
      const riskRatioBar = Math.max(15, Math.min(75, (1 / (1 + rr)) * 100));

      body.innerHTML = `
        <div class="insp-section">
          <div class="insp-kicker">结构化交易计划 · ${esc(symObj.symbol)}</div>
          <div class="field-grid">
            <div class="field">
              <label for="inPlanEntry">计划入场 (${esc(symObj.currencySymbol)})</label>
              <input id="inPlanEntry" type="number" step="0.1" value="${p.entry}" />
            </div>
            <div class="field">
              <label for="inPlanStop">止损位 (${esc(symObj.currencySymbol)})</label>
              <input id="inPlanStop" type="number" step="0.1" value="${p.stop}" />
            </div>
            <div class="field">
              <label for="inPlanTarget">目标位 (${esc(symObj.currencySymbol)})</label>
              <input id="inPlanTarget" type="number" step="0.1" value="${p.target}" />
            </div>
            <div class="field">
              <label for="inPlanRisk">单笔风险预算 (${esc(symObj.currencySymbol)})</label>
              <input id="inPlanRisk" type="number" step="10" value="${p.riskBudget}" />
            </div>
          </div>

          <div class="rr-bar-wrap">
            <div style="display:flex;justify-content:space-between;font-size:11.5px;">
              <span class="txt-muted">风险回报比</span>
              <span class="tabular" style="font-weight:620;">${rr.toFixed(2)}R</span>
            </div>
            <div class="rr-bar" aria-hidden="true">
              <div class="rr-seg-risk" style="width:${riskRatioBar.toFixed(1)}%;"></div>
              <div class="rr-seg-reward" style="width:${(100 - riskRatioBar).toFixed(1)}%;"></div>
            </div>
          </div>

          <div class="plan-stats">
            <div>
              <div class="plan-stat-lbl">建议股数</div>
              <div class="plan-stat-val">${shares} 股</div>
            </div>
            <div>
              <div class="plan-stat-lbl">名义仓位</div>
              <div class="plan-stat-val">${fmtPrice(notional, symObj)}</div>
            </div>
            <div>
              <div class="plan-stat-lbl">风险占比</div>
              <div class="plan-stat-val">${riskPct.toFixed(2)}%</div>
            </div>
          </div>

          <div class="plan-actions">
            <button id="btnSavePlan" class="btn btn-primary" type="button">保存至机会台账</button>
            <button id="btnPaperOrder" class="btn btn-subtle" type="button" ${state.replay.active ? 'disabled' : ''}>
              ${state.replay.active ? '回放模式下锁定模拟下单' : '记录至本地模拟盘'}
            </button>
            <div style="display:flex;justify-content:space-between;padding-top:4px;">
              <button id="btnFreezeForecast" class="text-link" type="button">冻结方向判断</button>
              <button id="btnAddHypothesis" class="text-link" type="button">记录投资假设</button>
            </div>
          </div>
        </div>
      `;

      const updateField = (id, key) => {
        const inp = $(`#${id}`, body);
        if (!inp) return;
        inp.addEventListener('change', () => {
          const v = Number(inp.value);
          if (!Number.isNaN(v) && v > 0) {
            state.plansBySymbol[state.symbol][key] = v;
            renderInspectorBody();
            drawAllResearchCharts();
          }
        });
      };
      updateField('inPlanEntry', 'entry');
      updateField('inPlanStop', 'stop');
      updateField('inPlanTarget', 'target');
      updateField('inPlanRisk', 'riskBudget');

      $('#btnSavePlan', body).addEventListener('click', () => {
        state.opportunities.unshift({
          id: `opp-${Date.now()}`,
          symbol: state.symbol,
          tf: state.tf,
          barIndex: symObj.bars['1d'].length - 1,
          category: '正式信号',
          strategy: 'manual_plan',
          lifecycle: 'plan',
          lifecycleLabel: '已确认计划',
          triggerPrice: p.entry,
          currentPrice: symObj.price,
          entry: p.entry,
          stop: p.stop,
          target: p.target,
          rr: `${rr.toFixed(2)}R`,
          oosN: '人工计划 · 严格止损约束',
          note: `由证券研究保存：入场 ${fmtPrice(p.entry, symObj)} / 止损 ${fmtPrice(p.stop, symObj)} / 目标 ${fmtPrice(p.target, symObj)}。`,
          createdAt: '2026-12-11 21:05 UTC'
        });
        showToast(`已保存 ${state.symbol} 交易计划至「机会与复盘」`);
      });

      $('#btnPaperOrder', body).addEventListener('click', () => {
        if (state.replay.active) return;
        state.trades.unshift({
          id: `tr-${Date.now()}`,
          book: 'local_paper',
          date: '2026-12-11',
          symbol: state.symbol,
          tf: state.tf,
          barIndex: symObj.bars['1d'].length - 1,
          side: 'BUY',
          shares,
          entryPrice: p.entry,
          exitPrice: symObj.price,
          status: '模拟委托记录',
          fees: '$2.40 (execution_model 0.15%)',
          mae: '0.00%',
          mfe: '0.00%',
          pnlAbs: '$0.00',
          attribution: 'manual_plan',
          frozenSnapshot: `计划入场 ${fmtPrice(p.entry, symObj)}, 止损 ${fmtPrice(p.stop, symObj)}, Wilder RSI14=${symObj.rsi14}（原始快照不可篡改）`,
          postNotes: ['从证券研究提交至本地模拟盘账本（与手工 A06 账本隔离）。']
        });
        showToast(`已登记 ${state.symbol} × ${shares} 股至本地模拟盘`);
      });

      $('#btnFreezeForecast', body).addEventListener('click', () => {
        state.forecasts.unshift({
          id: `fc-${Date.now()}`,
          date: '2026-12-11',
          symbol: state.symbol,
          tf: state.tf,
          direction: p.target >= p.entry ? '看多 (UP)' : '看空 (DOWN)',
          entryPrice: symObj.price,
          bar1: '待结算',
          bar3: '待结算',
          bar5: '待结算',
          bar12: '待结算',
          day1to5: '已冻结快照',
          triggered: true,
          netExp: '待结算',
          status: '已冻结'
        });
        showToast(`已冻结 ${state.symbol} 方向判断，纳入记分卡追踪`);
      });

      $('#btnAddHypothesis', body).addEventListener('click', () => {
        state.hypotheses.unshift({
          id: `hyp-${Date.now()}`,
          symbol: state.symbol,
          createdAt: '2026-12-11',
          thesis: `${symObj.symbol} 在 ${fmtPrice(p.entry, symObj)} 附近具备结构支撑，目标看向 ${fmtPrice(p.target, symObj)}。`,
          invalidation: `收盘跌破 ${fmtPrice(p.stop, symObj)} 或核心基本面假设破坏时作废。`,
          status: '有效追踪中',
          evidenceRef: '研究计划'
        });
        showToast(`已新增 ${state.symbol} 投资假设至复盘台账`);
      });
    }
  }

  /* ========================================================================
     5c. HiDPI Candlestick Canvas Engine (15% Right Cushion, VPOC, Replay Sync)
     ======================================================================== */
  function attachChartInteractions() {
    const mainCanvas = $('#chartCanvasMain');
    const subCanvas = $('#chartCanvasSub');
    if (mainCanvas) bindCanvasPointer(mainCanvas, 'main');
    if (subCanvas) bindCanvasPointer(subCanvas, 'sub');
  }

  function bindCanvasPointer(canvas, paneKey) {
    let dragging = false;
    let dragStartX = 0;
    let dragStartOffset = 0;

    canvas.addEventListener('pointerdown', (e) => {
      dragging = true;
      dragStartX = e.clientX;
      dragStartOffset = state.chartView.offsetFromEnd;
      canvas.setPointerCapture(e.pointerId);
    });

    canvas.addEventListener('pointermove', (e) => {
      const rect = canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      if (dragging) {
        const dx = e.clientX - dragStartX;
        const pxPerBar = Math.max(4, (rect.width * 0.78) / state.chartView.visibleCount);
        const deltaBars = Math.round(dx / pxPerBar);
        state.chartView.offsetFromEnd = Math.max(0, dragStartOffset + deltaBars);
        drawAllResearchCharts();
        return;
      }

      if (paneKey === 'main') {
        state.chartView.hoverXMain = x;
        state.chartView.hoverYMain = y;
      } else {
        state.chartView.hoverXSub = x;
        state.chartView.hoverYSub = y;
      }
      drawAllResearchCharts();
    });

    const endPan = (e) => {
      if (!dragging) return;
      dragging = false;
      try { canvas.releasePointerCapture(e.pointerId); } catch (_) {}
    };
    canvas.addEventListener('pointerup', endPan);
    canvas.addEventListener('pointercancel', endPan);

    canvas.addEventListener('pointerleave', () => {
      if (paneKey === 'main') {
        state.chartView.hoverXMain = null;
        state.chartView.hoverYMain = null;
      } else {
        state.chartView.hoverXSub = null;
        state.chartView.hoverYSub = null;
      }
      drawAllResearchCharts();
    });

    canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      const factor = e.deltaY > 0 ? 1.12 : 0.89;
      state.chartView.visibleCount = Math.max(24, Math.min(140, Math.round(state.chartView.visibleCount * factor)));
      drawAllResearchCharts();
    }, { passive: false });

    canvas.addEventListener('dblclick', () => {
      state.chartView.visibleCount = 72;
      state.chartView.offsetFromEnd = 0;
      drawAllResearchCharts();
    });
  }

  function drawAllResearchCharts() {
    if (state.workspace !== 'research') return;
    const mainCanvas = $('#chartCanvasMain');
    if (mainCanvas) {
      const mainTf = state.splitMode ? '1d' : state.tf;
      drawCandlestickPane(mainCanvas, $('#hudMain'), mainTf, true, state.chartView.hoverXMain, state.chartView.hoverYMain);
    }
    const subCanvas = $('#chartCanvasSub');
    if (state.splitMode && subCanvas) {
      drawCandlestickPane(subCanvas, $('#hudSub'), '4h', false, state.chartView.hoverXSub, state.chartView.hoverYSub);
    }
  }

  function computeNiceTicks(minVal, maxVal, targetCount = 5) {
    const span = Math.max(1e-6, maxVal - minVal);
    const roughStep = span / Math.max(2, targetCount);
    const candidates = [0.25, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000];
    let step = candidates[candidates.length - 1];
    for (let i = 0; i < candidates.length; i++) {
      if (candidates[i] >= roughStep) {
        step = candidates[i];
        if (i > 0) {
          const curCount = Math.floor(maxVal / step) - Math.ceil(minVal / step) + 1;
          const prevStep = candidates[i - 1];
          const prevCount = Math.floor(maxVal / prevStep) - Math.ceil(minVal / prevStep) + 1;
          if (curCount < 4 && prevCount <= targetCount + 2) {
            step = prevStep;
          }
        }
        break;
      }
    }
    const start = Math.ceil(minVal / step) * step;
    const ticks = [];
    for (let v = start; v <= maxVal + step * 1e-6; v += step) {
      ticks.push(Number(v.toFixed(4)));
    }
    return { step, ticks };
  }

  function formatNiceTick(val, step) {
    if (step >= 1 && Math.abs(val - Math.round(val)) < 1e-4) {
      const r = Math.round(val);
      return Math.abs(r) >= 1000 ? r.toLocaleString('en-US') : String(r);
    }
    return step >= 0.5 ? val.toFixed(1) : val.toFixed(2);
  }

  function resolveRightPills(items, anchorY, minY, maxY, minGap = 20) {
    if (!items.length) return [];
    const above = items.filter((it) => it.lineY < anchorY).sort((a, b) => b.lineY - a.lineY);
    const below = items.filter((it) => it.lineY >= anchorY).sort((a, b) => a.lineY - b.lineY);

    let cursor = anchorY - minGap;
    above.forEach((it) => {
      it.pillY = Math.min(it.lineY, cursor);
      cursor = it.pillY - minGap;
    });
    cursor = anchorY + minGap;
    below.forEach((it) => {
      it.pillY = Math.max(it.lineY, cursor);
      cursor = it.pillY + minGap;
    });

    if (above.length && above[above.length - 1].pillY < minY) {
      let c = minY;
      for (let i = above.length - 1; i >= 0; i--) {
        above[i].pillY = Math.min(anchorY - minGap, Math.max(above[i].pillY, c));
        c = above[i].pillY + minGap;
      }
    }
    if (below.length && below[below.length - 1].pillY > maxY) {
      let c = maxY;
      for (let i = below.length - 1; i >= 0; i--) {
        below[i].pillY = Math.max(anchorY + minGap, Math.min(below[i].pillY, c));
        c = below[i].pillY - minGap;
      }
    }

    const placed = [];
    const sorted = [...above, ...below].sort((a, b) => a.lineY - b.lineY);
    sorted.forEach((it) => {
      let y = Math.max(minY, Math.min(maxY, it.pillY));
      const conflicts = (cand) =>
        Math.abs(cand - anchorY) < minGap - 0.5 ||
        placed.some((p) => Math.abs(cand - p.pillY) < minGap - 0.5);
      if (conflicts(y)) {
        let found = null;
        for (let d = 1; d <= maxY - minY; d += 2) {
          const upC = y - d;
          if (upC >= minY && !conflicts(upC)) { found = upC; break; }
          const dnC = y + d;
          if (dnC <= maxY && !conflicts(dnC)) { found = dnC; break; }
        }
        if (found == null) return;
        y = found;
      }
      it.pillY = Math.round(y) + 0.5;
      placed.push(it);
    });
    return placed;
  }

  function drawCandlestickPane(canvas, hudEl, tf, isMain, hoverX, hoverY) {
    const parent = canvas.parentElement;
    if (!parent) return;
    const rect = parent.getBoundingClientRect();
    const width = Math.floor(rect.width);
    const height = Math.floor(rect.height);
    if (width < 40 || height < 60) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
      canvas.width = width * dpr;
      canvas.height = height * dpr;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Dynamic palette tokens
    const isDark = state.theme === 'dark';
    const isCn = state.colorScheme === 'cn';
    const colBg = getCssToken('--chart-bg') || '#FFFFFF';
    const colGrid = getCssToken('--chart-grid') || 'rgba(0,0,0,0.04)';
    const colAxis = getCssToken('--chart-axis') || '#71717A';
    const colCross = getCssToken('--chart-crosshair') || 'rgba(0,0,0,0.28)';
    const colUp = getCssToken('--up') || '#15803D';
    const colDown = getCssToken('--down') || '#DC2626';
    const colEma = getCssToken('--chart-ema') || '#0071E3';
    const colSma = getCssToken('--chart-sma') || '#9333EA';
    const colVpoc = getCssToken('--chart-vpoc') || '#B45309';
    const colVpBar = getCssToken('--chart-vp-bar') || 'rgba(0,113,227,0.13)';
    const colAccent = getCssToken('--accent') || '#0071E3';

    // Deeper high-contrast fills for white-text right-axis pills in Dark mode (>= 5.5:1 AA)
    const pillUp = isDark ? (isCn ? '#dc2626' : '#15803d') : colUp;
    const pillDown = isDark ? (isCn ? '#15803d' : '#dc2626') : colDown;
    const pillEntry = isDark ? '#0369a1' : colAccent;

    ctx.fillStyle = colBg;
    ctx.fillRect(0, 0, width, height);

    const allBars = getSlicedBars(state.symbol, tf);
    if (!allBars.length) return;

    // Slice visible window
    const count = Math.min(allBars.length, state.chartView.visibleCount);
    const maxOffset = Math.max(0, allBars.length - count);
    const offset = Math.min(maxOffset, state.chartView.offsetFromEnd);
    const endIdx = allBars.length - offset;
    const startIdx = Math.max(0, endIdx - count);
    const bars = allBars.slice(startIdx, endIdx);

    // Strict price/volume vertical separation + 15% Right Cushion + 24px X-axis gutter
    const padTop = state.splitMode ? 28 : 34;
    const padBottom = 24;
    const padLeft = 10;
    const axisRightW = width < 480 ? 58 : 70;
    const plotW = Math.max(40, width - padLeft - axisRightW);
    const volHeight = Math.max(28, Math.floor((height - padTop - padBottom) * 0.18));
    const priceTop = padTop;
    const priceBottom = Math.max(priceTop + 44, height - padBottom - volHeight - 16);
    const priceH = Math.max(30, priceBottom - priceTop);
    const plotBottom = height - padBottom;
    const candleAreaW = plotW * 0.85; // 15% right cushion strictly preserved
    const cushionX = padLeft + candleAreaW;
    const cushionW = plotW - candleAreaW;

    // Compute price range (include EMA20, SMA60 + nearby plan levels on main pane)
    let pMin = Infinity;
    let pMax = -Infinity;
    let vMax = 1;
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      if (b.low < pMin) pMin = b.low;
      if (b.high > pMax) pMax = b.high;
      if (b.ema20 != null) {
        if (b.ema20 < pMin) pMin = b.ema20;
        if (b.ema20 > pMax) pMax = b.ema20;
      }
      if (b.sma60 != null) {
        if (b.sma60 < pMin) pMin = b.sma60;
        if (b.sma60 > pMax) pMax = b.sma60;
      }
      if (b.volume > vMax) vMax = b.volume;
    }
    const plan = state.plansBySymbol[state.symbol];
    if (isMain && plan) {
      [plan.entry, plan.stop, plan.target].forEach((lv) => {
        if (lv >= pMin * 0.86 && lv <= pMax * 1.14) {
          pMin = Math.min(pMin, lv);
          pMax = Math.max(pMax, lv);
        }
      });
    }
    const rawSpan = Math.max(0.01, pMax - pMin);
    pMin -= rawSpan * 0.08; // extra 8% bottom padding above volume zone
    pMax += rawSpan * 0.06;

    const priceToY = (p) => priceTop + (1 - (p - pMin) / Math.max(1e-6, pMax - pMin)) * priceH;
    const yToPrice = (y) => pMax - ((y - priceTop) / Math.max(1, priceH)) * (pMax - pMin);
    const stepX = candleAreaW / Math.max(1, bars.length);
    const idxToX = (i) => padLeft + (i + 0.5) * stepX;

    // Pre-compute active right-axis pill positions so Y-axis ticks NEVER collide with them!
    const lastBar = bars[bars.length - 1];
    const lastPillY = Math.round(Math.max(priceTop + 9, Math.min(priceBottom - 9, priceToY(lastBar.close)))) + 0.5;

    const rawOrderPills = [];
    if (isMain && plan) {
      const levels = [
        { label: '止盈', price: plan.target, lineColor: colUp, pillColor: pillUp },
        { label: '入场', price: plan.entry, lineColor: colAccent, pillColor: pillEntry },
        { label: '止损', price: plan.stop, lineColor: colDown, pillColor: pillDown }
      ];
      levels.forEach((lv) => {
        if (lv.price < pMin || lv.price > pMax) return;
        const lineY = Math.round(priceToY(lv.price)) + 0.5;
        if (lineY >= priceTop + 2 && lineY <= priceBottom - 2) {
          rawOrderPills.push({ ...lv, lineY, pillY: lineY });
        }
      });
    }
    const resolvedOrderPills = resolveRightPills(rawOrderPills, lastPillY, priceTop + 9, priceBottom - 9, 20);

    const isHoveringPrice = hoverX != null && hoverY != null &&
      hoverX >= padLeft && hoverX <= padLeft + plotW &&
      hoverY >= priceTop && hoverY <= priceBottom;
    const hoverSy = isHoveringPrice ? (Math.round(hoverY) + 0.5) : null;

    // 1. Clean Round "Nice" Horizontal Grid & Right Price Axis Ticks (zero collision with pills)
    const targetTicks = state.splitMode ? 4 : 5;
    const { step: tickStep, ticks: niceTicks } = computeNiceTicks(pMin, pMax, targetTicks);
    ctx.font = `11px ${getCssToken('--font-sans')}`;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';

    niceTicks.forEach((priceVal) => {
      const y = Math.round(priceToY(priceVal)) + 0.5;
      if (y < priceTop + 6 || y > priceBottom - 4) return;

      ctx.strokeStyle = colGrid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padLeft, y);
      ctx.lineTo(padLeft + plotW, y);
      ctx.stroke();

      // Suppress ANY regular Y-axis label within ±19px of lastPillY or ±18px of any order/hover pill
      const collidesLast = Math.abs(y - lastPillY) < 19;
      const collidesOrder = resolvedOrderPills.some((p) => Math.abs(y - p.pillY) < 18);
      const collidesHover = hoverSy != null && Math.abs(y - hoverSy) < 19;
      if (!collidesLast && !collidesOrder && !collidesHover) {
        ctx.fillStyle = colAxis;
        ctx.fillText(formatNiceTick(priceVal, tickStep), padLeft + plotW + 7, y);
      }
    });

    // Subtle hairline separating price zone from bottom volume zone
    const sepY = Math.round(priceBottom + 8) + 0.5;
    ctx.strokeStyle = colGrid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padLeft, sepY);
    ctx.lineTo(padLeft + plotW, sepY);
    ctx.stroke();

    // 2. Adaptive X-axis ticks (zero collision and zero edge clipping!)
    const maxXTicks = Math.max(3, Math.floor(candleAreaW / (state.splitMode ? 128 : 112)));
    const tickStride = Math.max(1, Math.ceil(bars.length / maxXTicks));
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const minTickX = padLeft + 38;
    const maxTickX = cushionX - 24;
    for (let i = 0; i < bars.length; i += tickStride) {
      const x = Math.round(idxToX(i)) + 0.5;
      ctx.strokeStyle = colGrid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, priceTop);
      ctx.lineTo(x, plotBottom);
      ctx.stroke();

      if (x >= minTickX && x <= maxTickX) {
        ctx.fillStyle = colAxis;
        ctx.fillText(bars[i].dateLabel, x, plotBottom + padBottom * 0.55);
      }
    }

    // 3. Delicate 36-bin Bar-Proxy Volume Profile strictly aligned to [priceTop, priceBottom]
    const bins = 36;
    const vp = new Float64Array(bins);
    const spanP = Math.max(1e-6, pMax - pMin);
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const tp = (b.high + b.low + b.close) / 3;
      const bi = Math.max(0, Math.min(bins - 1, Math.floor(((tp - pMin) / spanP) * bins)));
      vp[bi] += b.volume;
    }
    let vpMax = 1;
    let vpocBin = 0;
    for (let i = 0; i < bins; i++) {
      if (vp[i] > vpMax) {
        vpMax = vp[i];
        vpocBin = i;
      }
    }
    const binH = priceH / bins;
    const maxBarW = Math.max(8, cushionW * 0.78);
    ctx.fillStyle = colVpBar;
    for (let i = 0; i < bins; i++) {
      if (vp[i] <= 0) continue;
      const bw = (vp[i] / vpMax) * maxBarW;
      const by = priceBottom - (i + 1) * binH;
      ctx.fillRect(cushionX + cushionW - bw - 2, by + 0.6, bw, Math.max(1, binH - 1.2));
    }

    // Crisp dashed VPOC line + non-colliding VPOC tag inside right cushion
    const vpocPrice = pMin + ((vpocBin + 0.5) / bins) * spanP;
    const vpocY = Math.round(priceToY(vpocPrice)) + 0.5;
    ctx.save();
    ctx.strokeStyle = colVpoc;
    ctx.globalAlpha = 0.56;
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padLeft, vpocY);
    ctx.lineTo(padLeft + plotW, vpocY);
    ctx.stroke();
    ctx.restore();

    const vpocLabelAbove = vpocY - 12 > priceTop && !resolvedOrderPills.some((p) => Math.abs(p.lineY - (vpocY - 7)) < 10);
    ctx.fillStyle = colVpoc;
    ctx.font = `600 9.5px ${getCssToken('--font-sans')}`;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.fillText('VPOC', cushionX + cushionW - 4, vpocLabelAbove ? vpocY - 8 : vpocY + 9);

    // 4. Volume Bars strictly confined to bottom dedicated volume zone (zero candle/SMA60 overlap!)
    const bodyW = Math.max(2, Math.min(12, Math.floor(stepX * 0.64)));
    ctx.save();
    ctx.globalAlpha = isDark ? 0.30 : 0.24;
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const vh = Math.max(1, (b.volume / vMax) * volHeight);
      const cx = idxToX(i);
      ctx.fillStyle = b.close >= b.open ? colUp : colDown;
      ctx.fillRect(Math.round(cx - bodyW / 2), plotBottom - vh, bodyW, vh);
    }
    ctx.restore();

    // 5. Candlesticks (strictly inside [priceTop, priceBottom] and left of 15% cushion)
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const cx = Math.round(idxToX(i)) + 0.5;
      const yH = priceToY(b.high);
      const yL = priceToY(b.low);
      const yO = priceToY(b.open);
      const yC = priceToY(b.close);
      const isUp = b.close >= b.open;
      const color = isUp ? colUp : colDown;

      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx, yH);
      ctx.lineTo(cx, yL);
      ctx.stroke();

      const top = Math.min(yO, yC);
      const bh = Math.max(1.5, Math.abs(yC - yO));
      ctx.fillStyle = color;
      ctx.fillRect(Math.round(cx - bodyW / 2), top, bodyW, bh);
    }

    // 6. Wilder EMA20 & SMA60 curves (skip null warmup strictly)
    const drawLineSeries = (prop, color, lineW = 1.35) => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = lineW;
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < bars.length; i++) {
        const val = bars[i][prop];
        if (val == null) { started = false; continue; }
        const x = idxToX(i);
        const y = priceToY(val);
        if (!started) { ctx.moveTo(x, y); started = true; }
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.restore();
    };
    drawLineSeries('ema20', colEma, 1.35);
    drawLineSeries('sma60', colSma, 1.15);

    // 7. Right-aligned TradingView Plan Tags (止盈 / 入场 / 止损) with >= 20px vertical separation
    resolvedOrderPills.forEach((lv) => {
      ctx.save();
      ctx.strokeStyle = lv.lineColor;
      ctx.globalAlpha = 0.45;
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padLeft, lv.lineY);
      ctx.lineTo(padLeft + plotW, lv.lineY);
      ctx.stroke();
      ctx.restore();

      const tagW = axisRightW - 4;
      const tagH = 16;
      const tagX = padLeft + plotW + 2;
      const tagY = lv.pillY - tagH / 2;
      if (Math.abs(lv.pillY - lv.lineY) > 2) {
        ctx.save();
        ctx.strokeStyle = lv.pillColor;
        ctx.globalAlpha = 0.6;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft + plotW - 1, lv.lineY);
        ctx.lineTo(tagX + 1, lv.pillY);
        ctx.stroke();
        ctx.restore();
      }
      ctx.fillStyle = lv.pillColor;
      ctx.beginPath();
      ctx.roundRect(tagX, tagY, tagW, tagH, 4);
      ctx.fill();
      ctx.fillStyle = '#FFFFFF';
      ctx.font = `600 9.5px ${getCssToken('--font-sans')}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${lv.label} ${lv.price >= 1000 ? Math.round(lv.price) : lv.price.toFixed(1)}`, tagX + tagW / 2, lv.pillY + 0.5);
    });

    // 8. Last Close Price Tag on right axis (high-contrast AA fill in Dark & Light)
    const lastPillColor = lastBar.close >= lastBar.open ? pillUp : pillDown;
    ctx.save();
    ctx.fillStyle = lastPillColor;
    ctx.beginPath();
    ctx.roundRect(padLeft + plotW + 2, lastPillY - 9, axisRightW - 4, 18, 4);
    ctx.fill();
    ctx.fillStyle = '#FFFFFF';
    ctx.font = `600 10.5px ${getCssToken('--font-sans')}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const lastStr = lastBar.close >= 1000 ? Math.round(lastBar.close).toLocaleString('en-US') : lastBar.close.toFixed(2);
    ctx.fillText(lastStr, padLeft + plotW + 2 + (axisRightW - 4) / 2, lastPillY + 0.5);
    ctx.restore();

    // 9. Crosshair & Hover Bar Selection
    let focusBar = lastBar;
    if (hoverX != null && hoverY != null && hoverX >= padLeft && hoverX <= padLeft + plotW && hoverY >= priceTop && hoverY <= plotBottom) {
      const bi = Math.max(0, Math.min(bars.length - 1, Math.floor((hoverX - padLeft) / stepX)));
      focusBar = bars[bi];
      const sx = Math.round(idxToX(bi)) + 0.5;

      ctx.save();
      ctx.strokeStyle = colCross;
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(sx, priceTop);
      ctx.lineTo(sx, plotBottom);
      if (isHoveringPrice && hoverSy != null) {
        ctx.moveTo(padLeft, hoverSy);
        ctx.lineTo(padLeft + plotW, hoverSy);
      }
      ctx.stroke();
      ctx.restore();

      if (isHoveringPrice && hoverSy != null) {
        const hp = yToPrice(hoverY);
        ctx.fillStyle = getCssToken('--text-primary') || '#111318';
        ctx.beginPath();
        ctx.roundRect(padLeft + plotW + 2, hoverSy - 9, axisRightW - 4, 18, 4);
        ctx.fill();
        ctx.fillStyle = colBg;
        ctx.font = `600 10px ${getCssToken('--font-sans')}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(hp >= 1000 ? Math.round(hp).toLocaleString('en-US') : hp.toFixed(2), padLeft + plotW + 2 + (axisRightW - 4) / 2, hoverSy + 0.5);
      }
    }

    // 10. Frameless Top-Left TradingView OHLCV + Wilder HUD (exact Wilder parity, compact in split mode!)
    if (hudEl && focusBar) {
      const tfLabel = tf === '1d' ? '1d 日线' : (tf === '4h' ? '4h 因果' : tf);
      const ohlc = `O <b>${focusBar.open.toFixed(2)}</b> H <b>${focusBar.high.toFixed(2)}</b> L <b>${focusBar.low.toFixed(2)}</b> C <b>${focusBar.close.toFixed(2)}</b>`;
      const emaTxt = focusBar.ema20 != null ? focusBar.ema20.toFixed(2) : '—';
      const smaTxt = focusBar.sma60 != null ? focusBar.sma60.toFixed(2) : '—';
      const rsiTxt = focusBar.rsi14 != null ? focusBar.rsi14.toFixed(1) : '—';
      const atrTxt = focusBar.atr14 != null ? focusBar.atr14.toFixed(2) : '—';

      if (state.splitMode && !isMain) {
        hudEl.innerHTML = `
          <span class="hud-tf-tag">${esc(tfLabel)}</span>
          <span class="hud-kv">${ohlc}</span>
          <span class="hud-ema">EMA20 ${emaTxt}</span>
          <span>Wilder RSI ${rsiTxt}</span>
          <span>ATR ${atrTxt}</span>`;
      } else {
        hudEl.innerHTML = `
          <span class="hud-tf-tag">${esc(tfLabel)}</span>
          <span class="hud-kv">${ohlc}</span>
          <span class="hud-ema">EMA20 ${emaTxt}</span>
          <span class="hud-sma">SMA60 ${smaTxt}</span>
          <span>Wilder RSI14 <b>${rsiTxt}</b></span>
          <span>ATR14 <b>${atrTxt}</b></span>`;
      }
    }
  }

  /* ========================================================================
     6. HERO 3 — 策略库 (Comparable Strategy Studio)
     ======================================================================== */
  function renderStrategy() {
    const el = $('#view-strategy');
    if (!el) return;

    const list = DATA.COMPARABLE_STRATEGIES;
    const watchCount = list.filter((s) => s.forward.verdictCode === 'WATCH').length;
    const demoteCount = list.filter((s) => s.forward.verdictCode === 'DEMOTE').length;
    const retiredCount = list.filter((s) => s.forward.verdictCode === 'RETIRED').length;

    el.innerHTML = `
      <div class="editorial-wrap-wide">
        <div class="masthead">
          <div>
            <h1 class="masthead-h1">策略库</h1>
            <p class="masthead-sub">
              <span>6 大策略家族 · 当前 0/6 通过样本外门禁 · ${watchCount} 观察 · ${demoteCount} 降权 · ${retiredCount} 淘汰</span>
            </p>
          </div>
          <div class="segmented" id="segStrategyView" role="tablist" aria-label="策略库视图切换">
            <span class="seg-thumb"></span>
            <button class="seg-btn ${state.strategyView === 'compare' ? 'active' : ''}" type="button" data-sview="compare">策略对比库</button>
            <button class="seg-btn ${state.strategyView === 'workshop' ? 'active' : ''}" type="button" data-sview="workshop">策略工坊与回测</button>
          </div>
        </div>

        <div id="strategyBody"></div>
      </div>
    `;

    $$('#segStrategyView .seg-btn', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        state.strategyView = btn.dataset.sview;
        $$('#segStrategyView .seg-btn', el).forEach((b) => b.classList.toggle('active', b === btn));
        scheduleSegmentedSync($('#segStrategyView', el));
        renderStrategyBody();
      });
    });

    renderStrategyBody();
    scheduleSegmentedSync(el);
  }

  function renderStrategyBody() {
    const host = $('#strategyBody');
    if (!host) return;
    if (state.strategyView === 'compare') {
      renderStrategyCompare(host);
    } else {
      renderStrategyWorkshop(host);
    }
  }

  function renderStrategyCompare(host) {
    const list = DATA.COMPARABLE_STRATEGIES;
    const shortRegimeNames = { upNormal: '多稳', upHighVol: '多波', rangeLowVol: '震荡', downTrend: '下行' };

    const rowsHtml = list.map((s) => {
      const checked = state.selectedCompareIds.includes(s.id);
      const dotCls = s.forward.verdictCode === 'WATCH'
        ? 'status-dot-accent'
        : (s.forward.verdictCode === 'DEMOTE' ? 'status-dot-warn' : 'status-dot-err');
      const shortStatus = s.forward.verdictCode === 'WATCH'
        ? '观察'
        : (s.forward.verdictCode === 'DEMOTE' ? '降权' : '已淘汰');

      const cells = s.regimes.map((r) =>
        `<span class="regime-cell regime-${r.status}" title="${esc(r.label)}：${esc(r.exp)}">${shortRegimeNames[r.key] || r.label}</span>`
      ).join('');

      return `
        <div class="strat-row">
          <div>
            <input class="strat-check" type="checkbox" data-cmp-strat="${esc(s.id)}" ${checked ? 'checked' : ''} aria-label="勾选对比 ${esc(s.title)}" />
          </div>
          <div style="min-width:0;">
            <div class="strat-title">${esc(s.title)}</div>
            <div class="strat-sub">${esc(s.sample.timeframe)} · ${esc(s.sample.universe)}</div>
          </div>
          <div>
            <span class="status-inline"><span class="status-dot ${dotCls}"></span>${shortStatus}</span>
          </div>
          <div class="strat-col-hide-sm tabular" style="font-size:12px;">
            <div>${esc(s.oos.sharpeIs)} → <strong>${esc(s.oos.sharpeOos)}</strong></div>
            <div class="txt-muted" style="font-size:11px;">${esc(s.cost.breakevenMult)} 盈亏平衡</div>
          </div>
          <div class="strat-col-hide-sm">
            <div class="regime-strip">${cells}</div>
          </div>
          <div class="strat-col-hide-sm tabular" style="font-size:12px;">
            <div>${s.forward.days}天 · ${s.forward.trades}笔</div>
            <div class="${s.forward.forwardNetR.startsWith('-') ? 'txt-down' : 'txt-up'}" style="font-size:11px;">${esc(s.forward.forwardNetR)}</div>
          </div>
          <div style="text-align:right;">
            <button class="ghost-btn" type="button" data-load-workshop="${esc(s.id)}">载入 →</button>
          </div>
        </div>`;
    }).join('');

    const selected = list.filter((s) => state.selectedCompareIds.includes(s.id));

    const diffCols = selected.map((s) => `<th class="diff-col-head">${esc(s.title)}<div class="strat-sub" style="font-weight:450;">${esc(s.family)}</div></th>`).join('');

    const p1 = selected.map((s) => {
      const shortUniverse = s.sample.universe.replace(/\s*\([^)]*\)/, '');
      return `
      <td><div class="diff-kv">
        <div class="diff-line"><span>股票池</span><span class="diff-val" title="${esc(s.sample.universe)}">${esc(shortUniverse)}</span></div>
        <div class="diff-line"><span>区间</span><span class="diff-val" title="${esc(s.sample.dateRange)}">${esc(s.sample.dateRange)}</span></div>
        <div class="diff-line"><span>总交易 / OOS</span><span class="diff-val">${s.sample.totalTrades} / ${s.sample.oosTrades}</span></div>
        <div class="diff-line"><span>Parquet 指纹</span><span class="diff-val mono" style="font-size:11px;" title="${esc(s.sample.parquetFingerprint)}">${esc(s.sample.parquetFingerprint)}</span></div>
      </div></td>`;
    }).join('');

    const p2 = selected.map((s) => `
      <td><div class="diff-kv">
        <div class="diff-line"><span>毛收益 → 净收益</span><span class="diff-val">${esc(s.cost.grossReturn)} → <strong>${esc(s.cost.netReturn)}</strong></span></div>
        <div class="diff-line"><span>1× / 2× / 3× 滑点</span><span class="diff-val">${esc(s.cost.stress1x)} / ${esc(s.cost.stress2x)} / ${esc(s.cost.stress3x)}</span></div>
        <div class="diff-line"><span>盈亏平衡倍数</span><strong class="diff-val">${esc(s.cost.breakevenMult)}</strong></div>
      </div></td>`).join('');

    const p3 = selected.map((s) => `
      <td><div class="diff-kv">
        <div class="diff-line"><span>IS → OOS 夏普</span><span class="diff-val">${esc(s.oos.sharpeIs)} → <strong>${esc(s.oos.sharpeOos)}</strong></span></div>
        <div class="diff-line"><span>衰减 / 回撤</span><span class="diff-val txt-down">${esc(s.oos.decayPct)} · ${esc(s.oos.maxDd)}</span></div>
        <div class="diff-line"><span>WFO 折通过率</span><span class="diff-val">${esc(s.oos.wfPassRate)}</span></div>
        <div class="diff-line"><span>试错次数 N_trials</span><span class="diff-val">${s.oos.nTrials}</span></div>
      </div></td>`).join('');

    const p4 = selected.map((s) => `
      <td><div class="diff-kv">
        <div class="diff-line"><span>最佳体制</span><span class="diff-val txt-up" title="${esc(s.bestRegime)}">${esc(s.bestRegime)}</span></div>
        <div class="diff-line"><span>失效体制</span><span class="diff-val txt-down" title="${esc(s.failRegime)}">${esc(s.failRegime)}</span></div>
        <div class="regime-strip" style="margin-top:4px;">
          ${s.regimes.map((r) => `<span class="regime-cell regime-${r.status}" title="${esc(r.label)} ${esc(r.exp)}">${esc(r.exp)}</span>`).join('')}
        </div>
      </div></td>`).join('');

    const p5 = selected.map((s) => `
      <td><div class="diff-kv">
        <div class="diff-line"><span>前向模拟</span><span class="diff-val">${s.forward.days}天 · ${s.forward.trades}笔 (${esc(s.forward.forwardNetR)})</span></div>
        <div class="diff-line"><span>滑点漂移</span><span class="diff-val">${esc(s.forward.slippageDriftBps)}</span></div>
        <div class="diff-line"><span>门禁裁决</span><strong class="diff-val">${esc(s.forward.verdictLabel)}</strong></div>
        <p class="insp-note" style="font-size:11.5px;margin-top:4px;">${esc(s.forward.note)}</p>
      </div></td>`).join('');

    host.innerHTML = `
      <div class="strat-table-wrap">
        <div class="strat-row strat-row-head">
          <div>对比</div>
          <div>策略家族与周期</div>
          <div>门禁状态</div>
          <div class="strat-col-hide-sm">OOS 夏普 / 成本</div>
          <div class="strat-col-hide-sm">4 体制适应性</div>
          <div class="strat-col-hide-sm">前向模拟</div>
          <div style="text-align:right;">操作</div>
        </div>
        ${rowsHtml}
      </div>

      <section id="strategyDiffPanel" class="diff-card" aria-label="五维策略并排对比矩阵">
        <div class="diff-card-head">
          <div>
            <h2 class="section-title">五维并排对比矩阵 <span class="section-meta">· 已选 ${selected.length} / 3 个策略</span></h2>
          </div>
          <button id="btnOpenMortality" class="text-link" type="button">查看淘汰墓志铭 (${DATA.STRATEGY_MORTALITY_LOG.length} 条记录) →</button>
        </div>
        <div class="diff-scroll">
          ${selected.length ? `
            <table class="diff-table">
              <thead>
                <tr>
                  <th class="diff-pillar-col">评估维度</th>
                  ${diffCols}
                </tr>
              </thead>
              <tbody>
                <tr><td class="diff-pillar-col">1. 样本与宇宙</td>${p1}</tr>
                <tr><td class="diff-pillar-col">2. 成本与摩擦</td>${p2}</tr>
                <tr><td class="diff-pillar-col">3. 样本外与稳健性</td>${p3}</tr>
                <tr><td class="diff-pillar-col">4. 市场体制适应性</td>${p4}</tr>
                <tr><td class="diff-pillar-col">5. 前向模拟与裁决</td>${p5}</tr>
              </tbody>
            </table>
          ` : '<div style="padding:28px;text-align:center;" class="txt-muted">请在上方勾选 1–3 个策略进行五维并排对照。</div>'}
        </div>
      </section>
    `;

    $$('[data-cmp-strat]', host).forEach((cb) => {
      cb.addEventListener('change', () => {
        const id = cb.dataset.cmpStrat;
        if (cb.checked) {
          if (state.selectedCompareIds.length >= 3) {
            state.selectedCompareIds.shift();
          }
          state.selectedCompareIds.push(id);
        } else {
          if (state.selectedCompareIds.length <= 1) {
            cb.checked = true;
            showToast('至少保留 1 个对比策略');
            return;
          }
          state.selectedCompareIds = state.selectedCompareIds.filter((x) => x !== id);
        }
        renderStrategyCompare(host);
      });
    });

    $$('[data-load-workshop]', host).forEach((btn) => {
      btn.addEventListener('click', () => {
        const s = list.find((x) => x.id === btn.dataset.loadWorkshop);
        if (s && s.builderPreset) {
          state.workshop.template = s.builderPreset.id;
          state.workshop.emaPeriod = s.builderPreset.emaPeriod;
          state.workshop.volRatioMin = s.builderPreset.volRatioMin;
          state.workshop.atrStopMult = s.builderPreset.atrStopMult;
          state.workshop.slippageBps = s.builderPreset.slippageBps;
        }
        state.strategyView = 'workshop';
        renderStrategy();
      });
    });

    const mortBtn = $('#btnOpenMortality', host);
    if (mortBtn) mortBtn.addEventListener('click', openMortalityModal);
  }

  function computeWorkshopMetrics() {
    const w = state.workshop;
    const slipPenalty = (w.slippageBps - 5) * 0.65;
    const emaFactor = (20 - Math.abs(w.emaPeriod - 20)) * 0.12;
    const atrFactor = (w.atrStopMult - 1.5) * 1.4;
    const tfBonus = w.tfMode === '1d+4h' ? 1.8 : (w.tfMode === '1d' ? 0.6 : -2.4);
    const baseNet = w.template === 'rsi_reversion' ? -4.2 : (w.template === 'structure_sweep_reclaim' ? 14.2 : 16.8);

    const netRet = Number((baseNet + tfBonus + emaFactor - slipPenalty + atrFactor * 0.4).toFixed(1));
    const sharpe = Number(Math.max(-0.4, (netRet / 21.5) + (w.tfMode === '1d+4h' ? 0.12 : 0)).toFixed(2));
    const maxDd = Number((-Math.max(8.5, 14.5 + (w.tfMode === '4h' ? 5.2 : 0) + Math.max(0, slipPenalty * 0.5) - atrFactor * 0.8)).toFixed(1));
    const breakeven = Number(Math.max(0.5, 2.8 - (w.slippageBps - 5) * 0.08 + (w.tfMode === '1d+4h' ? 0.4 : 0)).toFixed(1));

    return { netRet, sharpe, maxDd, breakeven };
  }

  function buildWorkshopYaml() {
    const w = state.workshop;
    return `spec_version: "2.0"
strategy_id: "${w.template}"
execution_model: "backend/backtest/execution_model.py"
closed_bar_only: true
indicators:
  smoothing: "wilder"
  ema_period: ${w.emaPeriod}
  atr_period: 14
entry:
  timeframe_mode: "${w.tfMode}"
  vol_ratio_min: ${w.volRatioMin}
risk:
  atr_stop_mult: ${w.atrStopMult}
  same_bar_conflict: "conservative_stop_first"
costs:
  slippage_bps: ${w.slippageBps}
  commission_bps: 5`;
  }

  function renderStrategyWorkshop(host) {
    const w = state.workshop;
    const m = computeWorkshopMetrics();
    const horizonRows = DATA.HOLDING_HORIZON_COMPARISON[w.tfMode === '4h' ? '4h' : '1d'];

    host.innerHTML = `
      <div class="workshop-grid">
        <div class="surface-card">
          <div class="section-head">
            <h2 class="section-title">规则编排</h2>
            <div class="segmented" id="segEditorMode">
              <span class="seg-thumb"></span>
              <button class="seg-btn ${w.editorMode === 'visual' ? 'active' : ''}" type="button" data-emode="visual">可视化</button>
              <button class="seg-btn ${w.editorMode === 'yaml' ? 'active' : ''}" type="button" data-emode="yaml">YAML</button>
            </div>
          </div>

          ${w.editorMode === 'visual' ? `
            <div style="display:flex;flex-direction:column;gap:12px;">
              <div class="field">
                <label for="wsTemplate">策略模板</label>
                <select id="wsTemplate">
                  <option value="short_term_momentum" ${w.template === 'short_term_momentum' ? 'selected' : ''}>时序动量 EMA+ADX (short_term_momentum)</option>
                  <option value="price_volume_resonance" ${w.template === 'price_volume_resonance' ? 'selected' : ''}>量价代理共振 (price_volume_resonance)</option>
                  <option value="structure_sweep_reclaim" ${w.template === 'structure_sweep_reclaim' ? 'selected' : ''}>因果 PO3 扫损收回 (structure_sweep_reclaim)</option>
                  <option value="rsi_reversion" ${w.template === 'rsi_reversion' ? 'selected' : ''}>Wilder RSI 回归 (rsi_reversion)</option>
                </select>
              </div>
              <div class="field">
                <label for="wsTfMode">因果周期模式</label>
                <select id="wsTfMode">
                  <option value="1d+4h" ${w.tfMode === '1d+4h' ? 'selected' : ''}>1d + 4h 因果联合过滤</option>
                  <option value="1d" ${w.tfMode === '1d' ? 'selected' : ''}>仅 1d 日线</option>
                  <option value="4h" ${w.tfMode === '4h' ? 'selected' : ''}>仅 4h 周期</option>
                </select>
              </div>
              <div class="field-grid">
                <div class="field">
                  <label for="wsEma">Wilder EMA 周期</label>
                  <input id="wsEma" type="number" min="10" max="60" value="${w.emaPeriod}" />
                </div>
                <div class="field">
                  <label for="wsVol">最小量比阈值</label>
                  <input id="wsVol" type="number" step="0.1" min="0.8" max="2.5" value="${w.volRatioMin}" />
                </div>
                <div class="field">
                  <label for="wsAtr">ATR 止损倍数</label>
                  <input id="wsAtr" type="number" step="0.1" min="1.0" max="3.0" value="${w.atrStopMult}" />
                </div>
                <div class="field">
                  <label for="wsSlip">单边滑点 (bps)</label>
                  <input id="wsSlip" type="number" step="1" min="2" max="25" value="${w.slippageBps}" />
                </div>
              </div>
              <div style="font-size:11.5px;" class="txt-muted">撮合模型：execution_model.py · 仅已收盘 K 线 · 保守同根止损</div>
            </div>
          ` : `<pre class="yaml-code">${esc(buildWorkshopYaml())}</pre>`}

          <div style="margin-top:16px;display:flex;align-items:center;justify-content:space-between;gap:10px;">
            <button id="btnRunBacktest" class="btn btn-primary" type="button">运行因果回测</button>
            <span class="txt-muted tabular" style="font-size:11px;">第 ${w.runCount} 次 · ${esc(w.lastRunAt)}</span>
          </div>

          <div class="workshop-assumptions" aria-label="回测样本与成本假设">
            <div class="insp-kicker">样本与成本口径</div>
            <div class="summary-row">
              <span class="summary-label">测试股票池</span>
              <span class="summary-val">US Top-50 流动性标的</span>
            </div>
            <div class="summary-row">
              <span class="summary-label">样本区间</span>
              <span class="summary-val tabular">2021-01 ~ 2026-12 (WFO 5折)</span>
            </div>
            <div class="summary-row">
              <span class="summary-label">摩擦成本</span>
              <span class="summary-val tabular">佣金 5 bps + 滑点 ${w.slippageBps} bps</span>
            </div>
            <div class="summary-row">
              <span class="summary-label">指标平滑</span>
              <span class="summary-val">Wilder 真源 · 预热空值</span>
            </div>
          </div>
        </div>

        <div class="surface-card">
          <div class="kpi-strip-4">
            <div>
              <div class="hero-kpi-lbl">净收益率</div>
              <div class="hero-kpi-val ${m.netRet >= 0 ? 'txt-up' : 'txt-down'}">${m.netRet >= 0 ? '+' : ''}${m.netRet.toFixed(1)}%</div>
            </div>
            <div>
              <div class="hero-kpi-lbl">样本外夏普</div>
              <div class="hero-kpi-val">${m.sharpe.toFixed(2)}</div>
            </div>
            <div>
              <div class="hero-kpi-lbl">最大回撤</div>
              <div class="hero-kpi-val txt-down">${m.maxDd.toFixed(1)}%</div>
            </div>
            <div>
              <div class="hero-kpi-lbl">成本抗压</div>
              <div class="hero-kpi-val">${m.breakeven.toFixed(1)}×</div>
            </div>
          </div>

          <div class="section-head" style="margin-bottom:10px;">
            <h3 class="section-title">多周期因果资金曲线</h3>
            <div class="equity-legend" aria-label="曲线图例">
              <span class="eq-leg-item"><i class="eq-swatch"></i>当前 ${esc(w.tfMode)}</span>
              <span class="eq-leg-item"><i class="eq-swatch eq-swatch-up"></i>仅 1d</span>
              <span class="eq-leg-item"><i class="eq-swatch eq-swatch-muted"></i>仅 4h</span>
            </div>
          </div>
          <div class="equity-canvas-wrap">
            <canvas id="strategyEquityCanvas"></canvas>
          </div>

          <div class="section-head">
            <h3 class="section-title">1 / 3 / 5 根 K 线持有周期对照</h3>
          </div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead>
                <tr><th>持有周期</th><th class="num">笔数</th><th class="num">胜率</th><th class="num">均值收益</th><th class="num">净期望</th><th class="num">最大回撤</th></tr>
              </thead>
              <tbody>
                ${horizonRows.map((r) => `
                  <tr>
                    <td>${esc(r.horizon)}</td>
                    <td class="num">${r.trades}</td>
                    <td class="num">${esc(r.winRate)}</td>
                    <td class="num">${esc(r.avgRet)}</td>
                    <td class="num" style="font-weight:600;">${esc(r.netExp)}</td>
                    <td class="num txt-down">${esc(r.maxDd)}</td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    $$('#segEditorMode .seg-btn', host).forEach((btn) => {
      btn.addEventListener('click', () => {
        state.workshop.editorMode = btn.dataset.emode;
        renderStrategyWorkshop(host);
        scheduleSegmentedSync(host);
      });
    });

    const bindInput = (id, key, isNum) => {
      const inp = $(`#${id}`, host);
      if (!inp) return;
      inp.addEventListener('change', () => {
        state.workshop[key] = isNum ? Number(inp.value) : inp.value;
      });
    };
    bindInput('wsTemplate', 'template', false);
    bindInput('wsTfMode', 'tfMode', false);
    bindInput('wsEma', 'emaPeriod', true);
    bindInput('wsVol', 'volRatioMin', true);
    bindInput('wsAtr', 'atrStopMult', true);
    bindInput('wsSlip', 'slippageBps', true);

    $('#btnRunBacktest', host).addEventListener('click', () => {
      state.workshop.runCount += 1;
      state.workshop.lastRunAt = new Date().toISOString().slice(11, 19) + ' UTC';
      renderStrategyWorkshop(host);
      scheduleSegmentedSync(host);
      showToast(`因果回测完成（滑点 ${state.workshop.slippageBps}bps · ${state.workshop.tfMode}）`);
    });

    drawStrategyEquityCurve();
    scheduleSegmentedSync(host);
  }

  function drawStrategyEquityCurve() {
    const canvas = $('#strategyEquityCanvas');
    if (!canvas || !canvas.parentElement) return;
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.floor(rect.width);
    const h = Math.floor(rect.height);
    if (w < 60 || h < 60) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const colGrid = getCssToken('--chart-grid') || 'rgba(0,0,0,0.04)';
    const colAxis = getCssToken('--chart-axis') || '#71717A';
    const colAccent = getCssToken('--accent') || '#0071E3';
    const colUp = getCssToken('--up') || '#15803D';
    const colMuted = getCssToken('--text-faint') || '#9CA3AF';

    const m = computeWorkshopMetrics();
    const n = 60;
    const buildCurve = (targetRet, seed, vol) => {
      let s = seed;
      const pts = [100];
      for (let i = 1; i < n; i++) {
        s = (s * 1664525 + 1013904223) % 4294967296;
        const r = (s / 4294967296) - 0.47;
        const drift = targetRet / n;
        pts.push(Math.max(72, pts[i - 1] + drift + r * vol + Math.sin(i * 0.25 + seed) * 0.5));
      }
      const endDiff = (100 + targetRet) - pts[n - 1];
      return pts.map((v, i) => v + endDiff * (i / (n - 1)));
    };

    const cJoint = buildCurve(m.netRet, 42 + state.workshop.runCount, 1.15);
    const c1d = buildCurve(m.netRet - 1.2, 77, 1.55);
    const c4h = buildCurve(m.netRet - 5.4, 99, 2.0);

    const allVals = [...cJoint, ...c1d, ...c4h, 100];
    const rawMin = Math.min(...allVals);
    const rawMax = Math.max(...allVals);
    const rawSpan = Math.max(10, rawMax - rawMin);
    const yStep = rawSpan <= 36 ? 5 : 10;
    const minV = Math.floor((rawMin - 1.5) / yStep) * yStep;
    const maxV = Math.ceil((rawMax + 1.5) / yStep) * yStep;
    const yTicks = [];
    for (let v = minV; v <= maxV + 1e-6; v += yStep) yTicks.push(Math.round(v));

    const padL = 8;
    const padR = 44;
    const padT = 10;
    const padB = 26;
    const pw = w - padL - padR;
    const ph = h - padT - padB;

    const xAt = (i) => padL + (i / (n - 1)) * pw;
    const yAt = (v) => padT + (1 - (v - minV) / Math.max(1e-6, maxV - minV)) * ph;

    // Clean round Y-axis grid & ticks + subtle dashed 100 baseline
    ctx.font = `11px ${getCssToken('--font-sans')}`;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    yTicks.forEach((val) => {
      const y = Math.round(yAt(val)) + 0.5;
      ctx.save();
      if (val === 100) {
        ctx.strokeStyle = colAxis;
        ctx.globalAlpha = 0.35;
        ctx.setLineDash([4, 4]);
      } else {
        ctx.strokeStyle = colGrid;
      }
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + pw, y);
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = colAxis;
      ctx.fillText(`${val}`, padL + pw + 8, y);
    });

    // Clean X-axis date ticks (2021-01 to 2026-12)
    const xDates = ['2021-01', '2022-07', '2024-01', '2025-07', '2026-12'];
    ctx.font = `10.5px ${getCssToken('--font-sans')}`;
    ctx.textBaseline = 'middle';
    xDates.forEach((lbl, idx) => {
      const frac = idx / (xDates.length - 1);
      const x = Math.round(padL + frac * pw) + 0.5;
      ctx.strokeStyle = colGrid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, padT + ph);
      ctx.stroke();

      ctx.fillStyle = colAxis;
      ctx.textAlign = idx === 0 ? 'left' : (idx === xDates.length - 1 ? 'right' : 'center');
      ctx.fillText(lbl, x, padT + ph + 15);
    });

    // Secondary curves (1d & 4h)
    const strokeSeries = (arr, color, widthPx, dashed = false) => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = widthPx;
      if (dashed) ctx.setLineDash([4, 4]);
      ctx.beginPath();
      arr.forEach((v, i) => {
        const x = xAt(i);
        const y = yAt(v);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    };
    strokeSeries(c4h, colMuted, 1.2, true);
    strokeSeries(c1d, colUp, 1.4, false);

    // Primary active curve with translucent vertical area gradient fill
    const grad = ctx.createLinearGradient(0, padT, 0, padT + ph);
    grad.addColorStop(0, state.theme === 'dark' ? 'rgba(41,151,255,0.22)' : 'rgba(0,113,227,0.16)');
    grad.addColorStop(1, 'rgba(0,113,227,0)');
    ctx.beginPath();
    cJoint.forEach((v, i) => {
      if (i === 0) ctx.moveTo(xAt(i), yAt(v));
      else ctx.lineTo(xAt(i), yAt(v));
    });
    ctx.lineTo(xAt(n - 1), padT + ph);
    ctx.lineTo(xAt(0), padT + ph);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    strokeSeries(cJoint, colAccent, 2, false);
  }

  /* ========================================================================
     7. SECONDARY — 市场发现 (Market Discovery)
     ======================================================================== */
  function getFilteredMarketSymbols() {
    let items = DATA.SYMBOL_ORDER.map((k) => DATA.SYMBOLS[k]);
    if (state.marketSector) {
      items = items.filter((s) => s.sector === state.marketSector);
    }
    if (state.marketTheme) {
      items = items.filter((s) => (s.themes || []).includes(state.marketTheme));
    }
    const { key, dir } = state.marketSort;
    const mult = dir === 'asc' ? 1 : -1;
    items.sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * mult;
      return String(av).localeCompare(String(bv)) * mult;
    });
    return items;
  }

  function renderMarket() {
    const el = $('#view-market');
    if (!el) return;

    const heatHtml = DATA.SECTOR_HEATMAP.map((sec) => {
      const tier = sec.chgPct >= 1.5
        ? 'heat-tier-up2'
        : (sec.chgPct >= 0 ? 'heat-tier-up1' : (sec.chgPct > -0.6 ? 'heat-tier-dn1' : 'heat-tier-dn2'));
      const active = state.marketSector === sec.name;
      return `
        <button class="heat-tile ${tier} ${active ? 'active' : ''}" type="button" data-sector="${esc(sec.name)}">
          <div class="heat-top">
            <span class="heat-name">${esc(sec.name)}</span>
            <span class="heat-pct ${deltaClass(sec.chgPct)}">${fmtPct(sec.chgPct)}</span>
          </div>
          <div class="heat-meta">${esc(sec.code)} · 广度 ${esc(sec.breadth)} · ${esc(sec.regime)}</div>
        </button>`;
    }).join('');

    const themeChips = [
      `<button class="chip ${!state.marketTheme ? 'active' : ''}" type="button" data-theme-id="">全部主题</button>`,
      ...DATA.FRONTIER_THEMES.map((t) =>
        `<button class="chip ${state.marketTheme === t.id ? 'active' : ''}" type="button" data-theme-id="${esc(t.id)}">${esc(t.name)} <span class="tabular" style="opacity:0.78;">${fmtPct(t.chg1d)}</span></button>`
      )
    ].join('');

    const rows = getFilteredMarketSymbols();
    state.marketSelectedIdx = Math.max(0, Math.min(rows.length - 1, state.marketSelectedIdx));

    const tableRows = rows.map((s, idx) => {
      const primarySig = s.strategyMatches && s.strategyMatches[0] ? s.strategyMatches[0].statusLabel : '—';
      return `
        <tr class="is-clickable ${idx === state.marketSelectedIdx ? 'is-selected' : ''}" data-mkt-sym="${esc(s.symbol)}">
          <td>
            <div style="font-weight:600;">${esc(s.symbol)}</div>
            <div class="txt-muted" style="font-size:11.5px;">${esc(s.cnName)}</div>
          </td>
          <td class="txt-muted">${esc(s.market)}</td>
          <td class="num" style="font-weight:560;">${fmtPrice(s.price, s)}</td>
          <td class="num"><span class="delta-pill ${deltaPillClass(s.changePct)}">${fmtPct(s.changePct)}</span></td>
          <td>${esc(s.regime.trend.replace(/\s*\([^)]*\)/, ''))}</td>
          <td class="num">${s.rsi14 != null ? s.rsi14.toFixed(1) : '—'}</td>
          <td class="num">${s.volRatio.toFixed(2)}×</td>
          <td class="txt-secondary">${esc(primarySig)}</td>
        </tr>`;
    }).join('');

    el.innerHTML = `
      <div class="editorial-wrap-wide">
        <div class="masthead">
          <div>
            <h1 class="masthead-h1">市场发现</h1>
            <p class="masthead-sub">跨市场横截面 · 9 大前沿主题仅作发现入口（不作为策略硬过滤）· 支持 J/K 与 Enter 键盘跳转</p>
          </div>
          ${(state.marketSector || state.marketTheme) ? '<button id="btnClearMktFilter" class="ghost-btn" type="button">清除筛选</button>' : ''}
        </div>

        <section class="heatmap-grid" aria-label="行业板块热力图">${heatHtml}</section>

        <section class="theme-row" aria-label="9 大前沿产业主题">${themeChips}</section>

        <section class="surface-card" style="padding:14px 18px;">
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead>
                <tr>
                  <th>标的</th>
                  <th>市场</th>
                  <th class="num is-clickable" data-sort-key="price">最新价</th>
                  <th class="num is-clickable" data-sort-key="changePct">涨跌幅</th>
                  <th>客观体制</th>
                  <th class="num is-clickable" data-sort-key="rsi14">Wilder RSI14</th>
                  <th class="num is-clickable" data-sort-key="volRatio">量比</th>
                  <th>策略观察</th>
                </tr>
              </thead>
              <tbody>${tableRows || '<tr><td colspan="8" style="text-align:center;padding:24px;" class="txt-muted">当前筛选下无匹配标的</td></tr>'}</tbody>
            </table>
          </div>
        </section>
      </div>
    `;

    $$('[data-sector]', el).forEach((tile) => {
      tile.addEventListener('click', () => {
        const s = tile.dataset.sector;
        state.marketSector = state.marketSector === s ? null : s;
        renderMarket();
      });
    });

    $$('[data-theme-id]', el).forEach((chip) => {
      chip.addEventListener('click', () => {
        state.marketTheme = chip.dataset.themeId || null;
        renderMarket();
      });
    });

    const clearBtn = $('#btnClearMktFilter', el);
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        state.marketSector = null;
        state.marketTheme = null;
        renderMarket();
      });
    }

    $$('[data-sort-key]', el).forEach((th) => {
      th.style.cursor = 'pointer';
      th.addEventListener('click', () => {
        const k = th.dataset.sortKey;
        if (state.marketSort.key === k) {
          state.marketSort.dir = state.marketSort.dir === 'desc' ? 'asc' : 'desc';
        } else {
          state.marketSort.key = k;
          state.marketSort.dir = 'desc';
        }
        renderMarket();
      });
    });

    $$('[data-mkt-sym]', el).forEach((tr) => {
      tr.addEventListener('click', () => {
        switchWorkspace('research', { symbol: tr.dataset.mktSym });
      });
    });
  }

  /* ========================================================================
     8. SECONDARY — 机会与复盘 (Opportunities / 3-Book Portfolio / Journal)
     ======================================================================== */
  function renderPortfolio() {
    const el = $('#view-portfolio');
    if (!el) return;

    el.innerHTML = `
      <div class="editorial-wrap-wide">
        <div class="masthead">
          <div>
            <h1 class="masthead-h1">机会与复盘</h1>
            <p class="masthead-sub">信号台账 · 严格物理隔离的三账本架构 · 不可篡改原始快照复盘</p>
          </div>
          <div class="segmented" id="segPortfolioTab" role="tablist">
            <span class="seg-thumb"></span>
            <button class="seg-btn ${state.portfolioTab === 'opportunities' ? 'active' : ''}" type="button" data-ptab="opportunities">机会台账 &amp; 成绩单</button>
            <button class="seg-btn ${state.portfolioTab === 'books' ? 'active' : ''}" type="button" data-ptab="books">三账本组合</button>
            <button class="seg-btn ${state.portfolioTab === 'journal' ? 'active' : ''}" type="button" data-ptab="journal">复盘与假设</button>
          </div>
        </div>
        <div id="portfolioBody"></div>
      </div>
    `;

    $$('#segPortfolioTab .seg-btn', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        state.portfolioTab = btn.dataset.ptab;
        $$('#segPortfolioTab .seg-btn', el).forEach((b) => b.classList.toggle('active', b === btn));
        scheduleSegmentedSync($('#segPortfolioTab', el));
        renderPortfolioBody();
      });
    });

    renderPortfolioBody();
    scheduleSegmentedSync(el);
  }

  function renderPortfolioBody() {
    const host = $('#portfolioBody');
    if (!host) return;

    if (state.portfolioTab === 'opportunities') {
      const cats = ['all', '正式信号', '研究观察', '风险止损'];
      const filtered = state.oppFilter === 'all'
        ? state.opportunities
        : state.opportunities.filter((o) => o.category === state.oppFilter);

      host.innerHTML = `
        <div class="theme-row" style="padding-bottom:12px;margin-bottom:8px;">
          ${cats.map((c) => `<button class="chip ${state.oppFilter === c ? 'active' : ''}" type="button" data-opp-cat="${c}">${c === 'all' ? '全部机会' : c}</button>`).join('')}
        </div>

        <section class="surface-card" style="padding:16px 20px;margin-bottom:24px;">
          <div class="section-head">
            <h2 class="section-title">机会台账 <span class="section-meta">· ${filtered.length} 条</span></h2>
          </div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead>
                <tr><th>标的</th><th>策略与生命周期</th><th class="num">入场 / 止损 / 目标</th><th class="num">盈亏比</th><th>样本说明</th><th style="text-align:right;">操作</th></tr>
              </thead>
              <tbody>
                ${filtered.map((o) => {
                  const symObj = DATA.SYMBOLS[o.symbol];
                  const dotCls = o.lifecycle === 'triggered' ? 'status-dot-accent' : (o.lifecycle === 'plan' ? 'status-dot-ok' : (o.lifecycle === 'expired' ? 'status-dot-muted' : 'status-dot-warn'));
                  return `
                    <tr>
                      <td>
                        <div style="font-weight:600;">${esc(o.symbol)}</div>
                        <div class="txt-muted" style="font-size:11px;">${esc(o.tf)} · ${esc(o.category)}</div>
                      </td>
                      <td>
                        <div class="status-inline"><span class="status-dot ${dotCls}"></span>${esc(o.lifecycleLabel)}</div>
                        <div class="txt-muted" style="font-size:11.5px;">${esc(o.strategy)}</div>
                      </td>
                      <td class="num">${fmtPrice(o.entry, symObj)} / ${fmtPrice(o.stop, symObj)} / ${fmtPrice(o.target, symObj)}</td>
                      <td class="num" style="font-weight:600;">${esc(o.rr)}</td>
                      <td class="txt-muted" style="font-size:12px;">${esc(o.oosN)}</td>
                      <td style="text-align:right;white-space:nowrap;">
                        <div class="blotter-actions">
                          ${o.lifecycle !== 'plan'
                            ? `<button class="ghost-btn" type="button" data-opp-confirm="${esc(o.id)}">确认</button>`
                            : '<span class="blotter-confirmed">已确认</span>'}
                          <button class="ghost-btn" type="button" data-opp-study="${esc(o.symbol)}">研究 →</button>
                        </div>
                      </td>
                    </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        </section>

        <section class="surface-card" style="padding:16px 20px;">
          <div class="section-head">
            <h2 class="section-title">冻结方向判断成绩单</h2>
            <span class="section-meta">中性判断独立分组 · 不篡改冻结快照</span>
          </div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead>
                <tr><th>冻结日期</th><th>标的</th><th>方向</th><th class="num">冻结价</th><th>1日 / 3日 / 5日</th><th class="num">净期望</th><th>状态</th></tr>
              </thead>
              <tbody>
                ${state.forecasts.map((f) => {
                  const fSym = DATA.SYMBOLS[f.symbol];
                  return `
                  <tr>
                    <td class="tabular txt-muted">${esc(f.date)}</td>
                    <td style="font-weight:600;">${esc(f.symbol)} <span class="txt-muted" style="font-weight:400;">${esc(f.tf)}</span></td>
                    <td>${esc(f.direction)}</td>
                    <td class="num">${fmtPrice(f.entryPrice, fSym)}</td>
                    <td class="txt-secondary" style="font-size:12px;">${esc(f.bar1)} · ${esc(f.bar3)} · ${esc(f.bar5)}</td>
                    <td class="num" style="font-weight:600;">${esc(f.netExp)}</td>
                    <td><span class="delta-pill delta-neutral">${esc(f.status)}</span></td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        </section>
      `;

      $$('[data-opp-cat]', host).forEach((c) => {
        c.addEventListener('click', () => {
          state.oppFilter = c.dataset.oppCat;
          renderPortfolioBody();
        });
      });
      $$('[data-opp-study]', host).forEach((btn) => {
        btn.addEventListener('click', () => switchWorkspace('research', { symbol: btn.dataset.oppStudy }));
      });
      $$('[data-opp-confirm]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = state.opportunities.find((x) => x.id === btn.dataset.oppConfirm);
          if (item) {
            item.lifecycle = 'plan';
            item.lifecycleLabel = '已确认计划';
            renderPortfolioBody();
            showToast(`已将 ${item.symbol} 标记为确认计划`);
          }
        });
      });
      return;
    }

    if (state.portfolioTab === 'books') {
      const book = DATA.PORTFOLIO_BOOKS[state.activeBook];
      const concHtml = (book.themeConcentration || []).map((c) => `
        <div style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;font-size:12.5px;">
            <span>${esc(c.name)}</span>
            <span class="tabular ${c.warn ? 'txt-warn' : ''}" style="font-weight:600;">${c.pct.toFixed(1)}% <span class="txt-muted" style="font-weight:400;">/ 阈值 ${c.limit}%</span></span>
          </div>
          <div class="concentration-bar">
            <div class="concentration-fill ${c.warn ? 'is-warn' : ''}" style="width:${Math.min(100, c.pct)}%;"></div>
            ${c.limit < 100 ? `<div class="concentration-tick" style="left:${c.limit}%;" title="软阈值 ${c.limit}%"></div>` : ''}
          </div>
        </div>`).join('');

      host.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:20px;">
          <div class="segmented" id="segBookSwitch" role="tablist" aria-label="三账本切换">
            <span class="seg-thumb"></span>
            <button class="seg-btn ${state.activeBook === 'local_paper' ? 'active' : ''}" type="button" data-book="local_paper">本地模拟盘 ($10,642)</button>
            <button class="seg-btn ${state.activeBook === 'manual_imported' ? 'active' : ''}" type="button" data-book="manual_imported">手工账本 A06 ($1,010)</button>
            <button class="seg-btn ${state.activeBook === 'broker_readonly' ? 'active' : ''}" type="button" data-book="broker_readonly">券商只读 · 实盘锁闭</button>
          </div>
          <button id="btnOpenCsvModal" class="btn btn-subtle" type="button">CSV 幂等导入</button>
        </div>

        <section class="surface-card" style="margin-bottom:22px;">
          <div class="kpi-strip-4">
            <div><div class="hero-kpi-lbl">账户总净值</div><div class="hero-kpi-val">${fmtUsd(book.equity)}</div></div>
            <div><div class="hero-kpi-lbl">可用现金</div><div class="hero-kpi-val">${fmtUsd(book.cash)}</div></div>
            <div><div class="hero-kpi-lbl">持仓市值</div><div class="hero-kpi-val">${fmtUsd(book.marketValue)}</div></div>
            <div><div class="hero-kpi-lbl">TWR / 最大回撤</div><div class="hero-kpi-val" style="font-size:20px;">${esc(book.twrPct)} <span class="txt-muted" style="font-size:13px;font-weight:450;">${esc(book.maxDdPct)}</span></div></div>
          </div>
          <p class="insp-note" style="margin:0 0 18px;">${esc(book.twrNote)}</p>

          ${book.holdings.length ? `
            <div class="clean-table-wrap">
              <table class="clean-table">
                <thead>
                  <tr><th>标的</th><th class="num">持仓股数</th><th class="num">均价</th><th class="num">参考价</th><th class="num">市值</th><th class="num">权重</th><th class="num">浮动盈亏</th></tr>
                </thead>
                <tbody>
                  ${book.holdings.map((h) => `
                    <tr class="is-clickable" data-book-sym="${esc(h.symbol)}">
                      <td><strong>${esc(h.symbol)}</strong> <span class="txt-muted" style="font-size:12px;">${esc(h.name)}</span></td>
                      <td class="num">${h.shares}</td>
                      <td class="num">${fmtUsd(h.avgCost)}</td>
                      <td class="num">${fmtUsd(h.price)}</td>
                      <td class="num" style="font-weight:580;">${fmtUsd(h.value)}</td>
                      <td class="num">${h.weight.toFixed(1)}%</td>
                      <td class="num ${deltaClass(h.pnlAbs)}">${h.pnlAbs >= 0 ? '+' : ''}${fmtUsd(h.pnlAbs)} (${fmtPct(h.pnlPct)})</td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          ` : '<div style="padding:20px 0;" class="txt-muted">当前账本无持仓记录 · 所有实盘下单接口默认物理锁闭 (LIVE_LOCKED_OFF)。</div>'}
        </section>

        ${book.themeConcentration.length ? `
          <section class="surface-card" style="margin-bottom:22px;">
            <div class="section-head"><h3 class="section-title">行业与相关性集中度监控</h3><span class="section-meta">45% 单主题软阈值刻度</span></div>
            ${concHtml}
          </section>
        ` : ''}

        <section>
          <div class="section-head"><h3 class="section-title">组合再平衡与风险平价工坊</h3><span class="section-meta">Current → Target · 约束冲突诚实返回 Infeasible</span></div>
          <div class="alloc-grid">
            ${DATA.ALLOCATION_METHODS.map((a) => `
              <div class="alloc-card">
                <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;">
                  <strong style="font-size:13.5px;">${esc(a.name)}</strong>
                  <span class="delta-pill ${a.feasible ? 'delta-neutral' : 'delta-warn'}">${a.feasible ? `年化波 ${a.estVol}` : '约束不可行'}</span>
                </div>
                <div class="txt-muted tabular" style="font-size:12px;margin-top:6px;">
                  ${Object.entries(a.weights).map(([k, v]) => `${k} ${v}`).join(' · ')}
                </div>
                <p class="insp-note" style="font-size:12px;">${esc(a.infeasibleNote || a.note)}</p>
              </div>`).join('')}
          </div>
        </section>
      `;

      $$('#segBookSwitch .seg-btn', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          state.activeBook = btn.dataset.book;
          renderPortfolioBody();
          scheduleSegmentedSync(host);
        });
      });

      $$('[data-book-sym]', host).forEach((tr) => {
        tr.addEventListener('click', () => switchWorkspace('research', { symbol: tr.dataset.bookSym }));
      });

      $('#btnOpenCsvModal', host).addEventListener('click', openCsvModal);
      scheduleSegmentedSync(host);
      return;
    }

    if (state.portfolioTab === 'journal') {
      const pnlHtml = DATA.PNL_CALENDAR.map((d) => {
        const cls = d.pnl > 0 ? 'delta-up' : (d.pnl < 0 ? 'delta-down' : 'delta-neutral');
        return `<div class="pnl-cell ${cls}"><span class="pnl-day">${esc(d.day)}</span><span class="pnl-num">${d.pnl > 0 ? '+' : ''}${d.pnl === 0 ? '0' : d.pnl.toFixed(0)}</span></div>`;
      }).join('');

      const tradesHtml = state.trades.map((tr) => `
        <div class="journal-item">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div>
              <strong>${esc(tr.symbol)}</strong>
              <span class="txt-muted" style="font-size:12px;margin-left:6px;">${esc(tr.date)} · ${esc(tr.side)} ${tr.shares}股 @ ${fmtPrice(tr.entryPrice, DATA.SYMBOLS[tr.symbol])} · ${esc(tr.book)}</span>
            </div>
            <div style="display:flex;align-items:center;gap:10px;">
              <span class="tabular" style="font-weight:600;">${esc(tr.pnlAbs)}</span>
              <span class="txt-muted tabular" style="font-size:11.5px;">MAE ${esc(tr.mae)} / MFE ${esc(tr.mfe)}</span>
              <button class="ghost-btn" type="button" data-jump-bar="${esc(tr.symbol)}:${tr.barIndex}">跳转入场 K 线 →</button>
            </div>
          </div>
          <div class="frozen-note"><strong>原始冻结快照（不可篡改）：</strong>${esc(tr.frozenSnapshot)} · 归因：${esc(tr.attribution)}</div>
          <div style="margin-top:8px;font-size:12.5px;" class="txt-secondary">
            ${tr.postNotes.map((n) => `<div style="margin-top:3px;">• ${esc(n)}</div>`).join('')}
          </div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <input class="note-input" data-note-for="${esc(tr.id)}" type="text" placeholder="追加事后复盘备注（保留历史不可覆盖）…" style="flex:1;height:30px;padding:0 10px;border-radius:8px;border:1px solid var(--line-strong);background:var(--bg-surface);font-size:12px;" />
            <button class="btn btn-subtle" type="button" data-add-note="${esc(tr.id)}" style="height:30px;">追加备注</button>
          </div>
        </div>`).join('');

      const hypHtml = state.hypotheses.map((h) => `
        <tr>
          <td><strong>${esc(h.symbol)}</strong><div class="txt-muted" style="font-size:11px;">${esc(h.createdAt)}</div></td>
          <td style="font-size:12.5px;">${esc(h.thesis)}</td>
          <td style="font-size:12.5px;" class="txt-secondary">${esc(h.invalidation)}</td>
          <td style="white-space:nowrap;">
            <button class="delta-pill ${h.status === '有效追踪中' ? 'delta-accent' : 'delta-neutral'}" type="button" data-hyp-toggle="${esc(h.id)}">${esc(h.status)}</button>
          </td>
        </tr>`).join('');

      host.innerHTML = `
        <section style="margin-bottom:26px;">
          <div class="section-head"><h2 class="section-title">日度盈亏热力条</h2><span class="section-meta">本地模拟盘近期交易日 ($)</span></div>
          <div class="pnl-strip">${pnlHtml}</div>
        </section>

        <section class="surface-card" style="margin-bottom:24px;">
          <div class="section-head"><h2 class="section-title">交易复盘日志</h2><span class="section-meta">冻结快照只读 · 复盘备注追加</span></div>
          ${tradesHtml}
        </section>

        <section class="surface-card">
          <div class="section-head"><h2 class="section-title">投资假设追踪台账</h2><span class="section-meta">点击状态切换追踪 / 失效 / 归档</span></div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead><tr><th>标的</th><th>核心假设</th><th>失效条件</th><th>状态</th></tr></thead>
              <tbody>${hypHtml}</tbody>
            </table>
          </div>
        </section>
      `;

      $$('[data-jump-bar]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          const [sym, idxStr] = btn.dataset.jumpBar.split(':');
          state.replay.active = true;
          state.replay.index = Number(idxStr) || 75;
          switchWorkspace('research', { symbol: sym });
          syncReplayCutoff();
          renderResearch();
        });
      });

      $$('[data-add-note]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          const id = btn.dataset.addNote;
          const inp = $(`[data-note-for="${id}"]`, host);
          const val = inp ? inp.value.trim() : '';
          if (!val) return;
          const tr = state.trades.find((x) => x.id === id);
          if (tr) {
            tr.postNotes.push(val);
            renderPortfolioBody();
            showToast('已追加事后复盘备注');
          }
        });
      });

      $$('[data-hyp-toggle]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          const h = state.hypotheses.find((x) => x.id === btn.dataset.hypToggle);
          if (!h) return;
          const cycle = ['有效追踪中', '已触发失效', '已验证归档'];
          h.status = cycle[(cycle.indexOf(h.status) + 1) % cycle.length];
          renderPortfolioBody();
        });
      });
    }
  }

  /* ========================================================================
     9. SECONDARY — 设置与数据源 (Settings & Data Contracts)
     ======================================================================== */
  function renderSettings() {
    const el = $('#view-settings');
    if (!el) return;

    const okCount = DATA.DATA_SOURCES.filter((d) => d.status === 'OK').length;
    const blockCount = DATA.DATA_SOURCES.length - okCount;
    const totalMb = state.partitions.reduce((acc, p) => acc + p.sizeMb, 0);

    el.innerHTML = `
      <div class="editorial-wrap">
        <div class="masthead">
          <div>
            <h1 class="masthead-h1">设置与数据源</h1>
            <p class="masthead-sub">Tier 0 实测探针 ${okCount} 正常 · ${blockCount} 阻塞 · 本地优先 Parquet / SQLite WAL (${totalMb.toFixed(1)} MB)</p>
          </div>
        </div>

        <section class="surface-card" style="margin-bottom:26px;">
          <div class="section-head">
            <h2 class="section-title">Tier 0 免费数据源实测状态</h2>
            <span class="section-meta">遇封锁诚实降级 · 绝不伪造行情</span>
          </div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead><tr><th>数据源</th><th>范围</th><th>状态</th><th class="num">延迟</th><th>说明</th></tr></thead>
              <tbody>
                ${DATA.DATA_SOURCES.map((d) => `
                  <tr>
                    <td style="font-weight:560;">${esc(d.name)}</td>
                    <td class="txt-secondary" style="white-space:nowrap;">${esc(d.domain)}</td>
                    <td><span class="status-inline"><span class="status-dot ${d.status === 'OK' ? 'status-dot-ok' : 'status-dot-err'}"></span>${d.status === 'OK' ? '正常' : '阻塞'}</span></td>
                    <td class="num txt-muted" style="white-space:nowrap;">${esc(d.latency)}</td>
                    <td class="txt-muted" style="font-size:12px;">${esc(d.note)}</td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </section>

        <section style="margin-bottom:26px;">
          <div class="section-head">
            <h2 class="section-title">Tier 1 专业行情预留契约</h2>
            <span class="section-meta">接口已预留 · 暂未购买（$0/月）</span>
          </div>
          <div class="adapter-grid">
            ${DATA.PREWIRED_ADAPTERS.map((a) => `
              <div class="adapter-card">
                <div style="font-size:13.5px;font-weight:600;">${esc(a.marketTier)}</div>
                <div class="txt-muted mono" style="font-size:11px;">${esc(a.adapterName)}</div>
                <div><span class="delta-pill delta-neutral">${esc(a.statusLabel)}</span></div>
                <p class="insp-note" style="font-size:12px;flex:1;">${esc(a.capabilityGate)}</p>
                <button class="text-link" type="button" data-contract-id="${esc(a.id)}" style="align-self:flex-start;padding-left:0;">查看 Python Protocol 契约 →</button>
              </div>`).join('')}
          </div>
        </section>

        <section class="surface-card">
          <div class="section-head">
            <h2 class="section-title">本地数据分区管理</h2>
            <span class="section-meta">零联网即可完整运行历史研究与回放</span>
          </div>
          <div class="clean-table-wrap">
            <table class="clean-table">
              <thead><tr><th>分区</th><th>覆盖范围</th><th class="num">体积</th><th class="num">完整度</th><th>状态</th><th style="text-align:right;">操作</th></tr></thead>
              <tbody>
                ${state.partitions.map((p) => `
                  <tr>
                    <td>
                      <div style="font-weight:560;">${esc(p.market)}</div>
                      <div class="txt-muted mono" style="font-size:11px;">${esc(p.storage)}</div>
                    </td>
                    <td class="tabular txt-secondary" style="font-size:12px;">${esc(p.coverage)}</td>
                    <td class="num">${p.sizeMb.toFixed(1)} MB</td>
                    <td class="num">${esc(p.integrity)}</td>
                    <td><span class="status-inline"><span class="status-dot ${p.gaps > 0 ? 'status-dot-warn' : 'status-dot-ok'}"></span>${esc(p.status)}</span></td>
                    <td style="text-align:right;">
                      <button class="ghost-btn" type="button" data-enqueue-part="${esc(p.id)}">${p.gaps > 0 ? '入队补齐' : '校验分区'}</button>
                    </td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    `;

    $$('[data-contract-id]', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        const a = DATA.PREWIRED_ADAPTERS.find((x) => x.id === btn.dataset.contractId);
        if (a) openContractModal(a);
      });
    });

    $$('[data-enqueue-part]', el).forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = state.partitions.find((x) => x.id === btn.dataset.enqueuePart);
        if (!p) return;
        enqueueLocalTask(`${p.market} ${p.gaps > 0 ? '缺口补齐' : '完整性校验'}`, p.gaps > 0);
        openTaskSheet();
      });
    });
  }

  /* ========================================================================
     10. Right Slide-Over Sheet — 本地任务与数据中心
     ======================================================================== */
  let taskTickerId = null;

  function formatTaskDetail(t) {
    const compactMap = {
      'task-sync-us4h': '补齐 US Top-86 近 14 根缺失 4h 收盘 K 线 · WAL 校验中',
      'task-scan-500': '本地 Parquet 6 策略家族 Wilder 统一口径扫描（零联网）',
      'task-sec-xbrl': '美股核心标的 Q3 单季 YTD 相减还原与引用锚点校验通过'
    };
    return compactMap[t.id] || t.detail;
  }

  function ensureTaskTicker() {
    if (taskTickerId != null) return;
    taskTickerId = setInterval(() => {
      let anyActive = false;
      let changed = false;
      state.tasks.forEach((t) => {
        if (!t.autoAdvance || t.status !== 'running') return;
        if (state.offlineMode && t.requiresNetwork) return;
        anyActive = true;
        t._sec = (t._sec || 0.4) + 0.9;
        t.progress = Math.min(100, t.progress + 12);
        if (t.progress >= 100) {
          t.status = 'completed';
          t.elapsed = `${t._sec.toFixed(1)}s · 完成`;
          t.autoAdvance = false;
        } else {
          t.elapsed = `${t._sec.toFixed(1)}s`;
        }
        changed = true;
      });
      if (changed) {
        syncShellState();
        if (state.taskSheetOpen) renderTaskSheetBody();
        if (state.workspace === 'today') renderToday();
      }
      if (!anyActive) {
        clearInterval(taskTickerId);
        taskTickerId = null;
      }
    }, 900);
  }

  function enqueueLocalTask(title, requiresNetwork) {
    const status = (requiresNetwork && state.offlineMode) ? 'queued' : 'running';
    state.tasks.unshift({
      id: `task-${Date.now()}`,
      title,
      worker: requiresNetwork ? '后台计算进程 #1 · 增量拉取' : '后台计算进程 #2 · 纯离线计算',
      status,
      progress: status === 'running' ? 14 : 0,
      elapsed: status === 'running' ? '0.4s' : '离线待联网',
      _sec: 0.4,
      autoAdvance: true,
      requiresNetwork,
      detail: requiresNetwork && state.offlineMode
        ? '当前离线模式已安全入队，恢复联网后自动续传。'
        : '本地 Parquet / SQLite WAL 事务校验执行中。'
    });
    if (status === 'running') ensureTaskTicker();
    syncShellState();
    if (state.taskSheetOpen) renderTaskSheetBody();
  }

  function openTaskSheet() {
    closePopover(true);
    state.taskSheetOpen = true;
    $('#taskScrim').classList.add('is-open');
    $('#taskSheet').classList.add('is-open');
    $('#taskSheet').setAttribute('aria-hidden', 'false');
    $('#appFrame').classList.add('sheet-pushed');
    renderTaskSheetBody();
  }

  function closeTaskSheet() {
    state.taskSheetOpen = false;
    $('#taskScrim').classList.remove('is-open');
    $('#taskSheet').classList.remove('is-open');
    $('#taskSheet').setAttribute('aria-hidden', 'true');
    $('#appFrame').classList.remove('sheet-pushed');
  }

  function renderTaskSheetBody() {
    const body = $('#taskSheetBody');
    const sub = $('#sheetSubtitle');
    if (!body) return;
    if (sub) {
      sub.textContent = state.offlineMode
        ? '离线研究模式 · 仅纯离线计算任务立即执行，联网拉取自动排队'
        : '本机后台进程 · SQLite WAL & Parquet 分区';
    }

    const tasksHtml = state.tasks.map((t) => {
      const dotCls = t.status === 'running' ? 'status-dot-accent' : (t.status === 'completed' ? 'status-dot-ok' : (t.status === 'paused' ? 'status-dot-warn' : 'status-dot-muted'));
      const statusText = { running: '运行中', queued: '排队中', paused: '已暂停', completed: '已完成', cancelled: '已取消' }[t.status] || t.status;
      const lockedOffline = state.offlineMode && t.requiresNetwork && t.status !== 'completed';

      return `
        <div class="task-item">
          <div class="task-top">
            <span class="task-name">${esc(t.title)}</span>
            <span class="status-inline" style="font-size:11.5px;"><span class="status-dot ${dotCls}"></span>${lockedOffline ? '离线排队' : statusText}</span>
          </div>
          <div class="txt-muted" style="font-size:11.5px;margin:2px 0 8px;">${esc(t.worker)} · ${esc(t.elapsed)}</div>
          <div class="progress-track"><div class="progress-fill" style="width:${t.progress}%;"></div></div>
          <div class="txt-muted" style="font-size:11.5px;margin-top:6px;">${esc(formatTaskDetail(t))}</div>
          ${t.status !== 'completed' && t.status !== 'cancelled' ? `
            <div class="task-controls">
              <button class="ghost-btn" type="button" data-task-act="toggle:${esc(t.id)}">${t.status === 'running' ? '暂停' : '继续'}</button>
              <button class="ghost-btn" type="button" data-task-act="cancel:${esc(t.id)}">取消</button>
            </div>
          ` : ''}
        </div>`;
    }).join('');

    const partsHtml = state.partitions.map((p) => `
      <div class="summary-row" style="padding:9px 0;">
        <div>
          <div style="font-size:12.5px;font-weight:520;">${esc(p.market)}</div>
          <div class="txt-muted tabular" style="font-size:11px;">${p.sizeMb.toFixed(1)} MB · ${esc(p.integrity)} · ${esc(p.status)}</div>
        </div>
        ${p.gaps > 0 ? `<button class="ghost-btn" type="button" data-sheet-backfill="${esc(p.id)}">补齐</button>` : '<span class="txt-up" style="font-size:11.5px;">✓</span>'}
      </div>`).join('');

    body.innerHTML = `
      <div style="display:flex;gap:8px;margin-bottom:14px;">
        <button id="btnNewSyncTask" class="btn btn-primary" type="button" style="flex:1;">+ 4h 增量补齐</button>
        <button id="btnNewScanTask" class="btn btn-subtle" type="button" style="flex:1;">+ 离线策略扫描</button>
      </div>

      <div class="insp-kicker">后台任务队列</div>
      <div>${tasksHtml}</div>

      <div class="insp-kicker" style="margin-top:22px;">本机 Parquet &amp; SQLite 分区</div>
      <div>${partsHtml}</div>
    `;

    $('#btnNewSyncTask', body).addEventListener('click', () => {
      enqueueLocalTask('美股 4h Parquet 增量补齐', true);
    });
    $('#btnNewScanTask', body).addEventListener('click', () => {
      enqueueLocalTask('本机 500 股离线多策略扫描', false);
    });

    $$('[data-task-act]', body).forEach((btn) => {
      btn.addEventListener('click', () => {
        const [act, id] = btn.dataset.taskAct.split(':');
        const t = state.tasks.find((x) => x.id === id);
        if (!t) return;
        if (act === 'toggle') {
          t.status = t.status === 'running' ? 'paused' : 'running';
          if (t.status === 'running') {
            t.autoAdvance = true;
            ensureTaskTicker();
          }
        } else if (act === 'cancel') {
          t.status = 'cancelled';
          t.autoAdvance = false;
        }
        syncShellState();
        renderTaskSheetBody();
        if (state.workspace === 'today') renderToday();
      });
    });

    $$('[data-sheet-backfill]', body).forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = state.partitions.find((x) => x.id === btn.dataset.sheetBackfill);
        if (!p) return;
        enqueueLocalTask(`${p.market} 缺口补齐`, true);
      });
    });
  }

  /* ========================================================================
     11. Origin-Aware Popover Engine (Display Prefs / Data Quality / SEC Cite)
     ======================================================================== */
  let popoverCloseTimer = null;

  function openPopover(triggerEl, id, html, onMount) {
    const host = $('#popoverHost');
    if (!host || !triggerEl) return;

    if (state.activePopoverId === id && !host.hidden) {
      closePopover();
      return;
    }

    clearTimeout(popoverCloseTimer);
    state.activePopoverId = id;
    state.activePopoverTrigger = triggerEl;
    if (triggerEl.hasAttribute('aria-expanded')) triggerEl.setAttribute('aria-expanded', 'true');

    host.classList.remove('is-open', 'is-closing');
    host.innerHTML = html;
    host.hidden = false;

    // Measure & place relative to trigger with origin-aware transform-origin
    const tr = triggerEl.getBoundingClientRect();
    const pr = host.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 12;

    let left = tr.left + tr.width / 2 - pr.width / 2;
    left = Math.max(margin, Math.min(vw - pr.width - margin, left));

    let top = tr.bottom + 8;
    let flipped = false;
    if (top + pr.height > vh - margin && tr.top - pr.height - 8 > margin) {
      top = tr.top - pr.height - 8;
      flipped = true;
    }

    const originX = Math.max(14, Math.min(pr.width - 14, (tr.left + tr.width / 2) - left));
    const originY = flipped ? pr.height : 0;

    host.style.left = `${Math.round(left)}px`;
    host.style.top = `${Math.round(top)}px`;
    host.style.transformOrigin = `${Math.round(originX)}px ${Math.round(originY)}px`;

    if (onMount) onMount(host);

    requestAnimationFrame(() => {
      host.classList.add('is-open');
      positionSegmentedThumbs(host);
    });
  }

  function closePopover(immediate = false) {
    const host = $('#popoverHost');
    if (!host || host.hidden) return;
    if (state.activePopoverTrigger && state.activePopoverTrigger.hasAttribute('aria-expanded')) {
      state.activePopoverTrigger.setAttribute('aria-expanded', 'false');
    }
    state.activePopoverId = null;
    state.activePopoverTrigger = null;

    if (immediate) {
      host.classList.remove('is-open', 'is-closing');
      host.hidden = true;
      return;
    }
    host.classList.remove('is-open');
    host.classList.add('is-closing');
    popoverCloseTimer = setTimeout(() => {
      host.hidden = true;
      host.classList.remove('is-closing');
    }, 145);
  }

  function openDisplayPrefsPopover(triggerEl) {
    const presets = [
      ...Object.entries(DATA.WORKSPACE_PRESETS).map(([k, v]) => ({ id: k, ...v })),
      ...state.customPresets
    ];
    const html = `
      <div class="pop-section">
        <div class="pop-title">行情涨跌配色</div>
        <div class="segmented segmented-full" id="popColorSeg">
          <span class="seg-thumb"></span>
          <button class="seg-btn ${state.colorScheme === 'us' ? 'active' : ''}" type="button" data-pop-color="us">美股绿涨红跌</button>
          <button class="seg-btn ${state.colorScheme === 'cn' ? 'active' : ''}" type="button" data-pop-color="cn">A股红涨绿跌</button>
        </div>
      </div>

      <div class="pop-section">
        <div class="pop-title">列表信息密度</div>
        <div class="segmented segmented-full" id="popDensitySeg">
          <span class="seg-thumb"></span>
          <button class="seg-btn ${state.density === 'standard' ? 'active' : ''}" type="button" data-pop-density="standard">标准</button>
          <button class="seg-btn ${state.density === 'compact' ? 'active' : ''}" type="button" data-pop-density="compact">紧凑</button>
        </div>
      </div>

      <div class="pop-section">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
          <div class="pop-title" style="margin:0;">工作区预设</div>
          <button id="btnSavePreset" class="text-link" type="button" style="font-size:11.5px;">+ 存为预设</button>
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          ${presets.map((p) => `<button class="chip" type="button" data-apply-preset="${esc(p.id)}">${esc(p.label)}</button>`).join('')}
        </div>
      </div>

      <div class="pop-section" style="display:flex;justify-content:space-between;align-items:center;">
        <span style="font-size:12px;" class="txt-secondary">键盘快捷键速查</span>
        <button id="btnOpenShortcuts" class="ghost-btn" type="button">查看 <kbd class="kbd-hint" style="margin-left:4px;">?</kbd></button>
      </div>
    `;

    openPopover(triggerEl, 'display-prefs', html, (host) => {
      $$('[data-pop-color]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          state.colorScheme = btn.dataset.popColor;
          applyRootAttrs();
          $$('[data-pop-color]', host).forEach((b) => b.classList.toggle('active', b === btn));
          scheduleSegmentedSync(host);
          drawAllResearchCharts();
          if (state.workspace === 'strategy' && state.strategyView === 'workshop') drawStrategyEquityCurve();
        });
      });

      $$('[data-pop-density]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          state.density = btn.dataset.popDensity;
          applyRootAttrs();
          $$('[data-pop-density]', host).forEach((b) => b.classList.toggle('active', b === btn));
          scheduleSegmentedSync(host);
        });
      });

      $('#btnSavePreset', host).addEventListener('click', () => {
        const idx = state.customPresets.length + 1;
        state.customPresets.push({
          id: `custom_${idx}`,
          label: `自定义 ${idx} (${state.symbol})`,
          workspace: state.workspace,
          symbol: state.symbol,
          tf: state.tf,
          split: state.splitMode,
          density: state.density
        });
        showToast(`已保存工作区预设「自定义 ${idx}」`);
        closePopover(true);
        openDisplayPrefsPopover(triggerEl);
      });

      $$('[data-apply-preset]', host).forEach((btn) => {
        btn.addEventListener('click', () => {
          const all = [
            ...Object.entries(DATA.WORKSPACE_PRESETS).map(([k, v]) => ({ id: k, ...v })),
            ...state.customPresets
          ];
          const p = all.find((x) => x.id === btn.dataset.applyPreset);
          if (!p) return;
          if (p.density) state.density = p.density === 'cozy' ? 'standard' : p.density;
          applyRootAttrs();
          closePopover();
          switchWorkspace(p.workspace, {
            symbol: p.symbol,
            tf: p.tf,
            split: Boolean(p.split),
            dockTab: p.dockTab,
            theme: p.theme
          });
          showToast(`已切换至「${p.label}」`);
        });
      });

      $('#btnOpenShortcuts', host).addEventListener('click', () => {
        closePopover();
        openShortcutsModal();
      });
    });
  }

  function openDataQualityPopover(triggerEl) {
    const html = `
      <div class="pop-section">
        <div class="pop-title">当前行情源 · Tier 0 免费通道</div>
        <div style="font-size:12.5px;font-weight:560;">yfinance / Alpaca IEX 历史收盘快照</div>
        <p class="insp-note" style="font-size:11.5px;margin-top:4px;">
          严格仅使用已收盘 K 线；右侧筹码分布标注为 Bar-Proxy K 线估算代理，非交易所逐笔 L2 订单簿。
        </p>
      </div>
      <div class="pop-section">
        <div class="pop-title">Tier 1 专业契约（接口已预留 · $0/月）</div>
        ${DATA.PREWIRED_ADAPTERS.map((a) => `
          <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 0;font-size:12px;">
            <span>${esc(a.id.toUpperCase())} · ${esc(a.marketTier.slice(0, 12))}</span>
            <span class="txt-muted" style="font-size:11px;">暂未购买</span>
          </div>`).join('')}
      </div>
      <div class="pop-section" style="padding-top:8px;">
        <button id="btnGoSettingsFromPop" class="text-link" type="button" style="padding-left:0;">查看完整数据源与 Protocol 契约 →</button>
      </div>
    `;
    openPopover(triggerEl, 'data-quality', html, (host) => {
      $('#btnGoSettingsFromPop', host).addEventListener('click', () => {
        closePopover();
        switchWorkspace('settings');
      });
    });
  }

  function openEvidencePopover(triggerEl, cite) {
    const html = `
      <div class="pop-section">
        <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;">
          <strong style="font-size:13px;">[${esc(cite.id)}] ${esc(cite.filing)}</strong>
          <span class="txt-muted tabular" style="font-size:11px;">${esc(cite.filedAt)}</span>
        </div>
        <div class="txt-muted mono" style="font-size:10.5px;margin-top:2px;">Accession: ${esc(cite.accession)}</div>
        <p class="insp-note" style="font-size:12px;margin-top:8px;">“${esc(cite.snippet)}”</p>
      </div>
    `;
    openPopover(triggerEl, `cite-${cite.id}`, html);
  }

  /* ========================================================================
     12. 0ms INSTANT Spotlight Command Palette (⌘K)
     ======================================================================== */
  function buildCommandItems(query) {
    const q = (query || '').trim().toLowerCase();
    const groups = [];

    const symMatches = DATA.SYMBOL_ORDER.map((k) => DATA.SYMBOLS[k]).filter((s) =>
      !q || s.symbol.toLowerCase().includes(q) || s.cnName.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)
    ).map((s) => ({
      title: `${s.symbol} · ${s.cnName}`,
      sub: `${fmtPrice(s.price, s)} (${fmtPct(s.changePct)}) · 打开证券研究`,
      run: () => switchWorkspace('research', { symbol: s.symbol })
    }));
    if (symMatches.length) groups.push({ group: '证券标的', items: symMatches });

    const wsItems = [
      { title: '今日简报', sub: '⌘1 · 宏观晴雨表与关注流', run: () => switchWorkspace('today') },
      { title: '证券研究', sub: '⌘2 · K 线主舞台与多周期分析', run: () => switchWorkspace('research') },
      { title: '策略库', sub: '⌘3 · 五维对比与因果回测工坊', run: () => switchWorkspace('strategy') },
      { title: '市场发现', sub: '⌘4 · 板块热力与 9 大主题筛选', run: () => switchWorkspace('market') },
      { title: '机会与复盘', sub: '⌘5 · 机会台账、三账本与日志', run: () => switchWorkspace('portfolio') },
      { title: '设置与数据源', sub: '⌘6 · Tier 0 探针与专业契约', run: () => switchWorkspace('settings') }
    ].filter((x) => !q || x.title.toLowerCase().includes(q) || x.sub.toLowerCase().includes(q));
    if (wsItems.length) groups.push({ group: '工作区', items: wsItems });

    const actions = [
      { title: '切换双图 1d+4h 视图', sub: '证券研究', run: () => { state.splitMode = !state.splitMode; switchWorkspace('research'); } },
      { title: '开启 / 退出防前视回放模式 (R)', sub: '证券研究', run: () => { switchWorkspace('research'); toggleReplayMode(); } },
      { title: '打开本地任务与数据中心', sub: '右侧滑入抽屉', run: () => openTaskSheet() },
      { title: '切换浅色 / 深色主题', sub: '外观设置', run: () => toggleTheme() },
      { title: '切换离线研究模式', sub: '本地优先', run: () => toggleOfflineMode() },
      { title: '切换美股绿涨红跌 / A股红涨绿跌', sub: '行情配色', run: () => { state.colorScheme = state.colorScheme === 'us' ? 'cn' : 'us'; applyRootAttrs(); drawAllResearchCharts(); } }
    ].filter((x) => !q || x.title.toLowerCase().includes(q) || x.sub.toLowerCase().includes(q));
    if (actions.length) groups.push({ group: '快捷命令', items: actions });

    return groups;
  }

  let flatCmdItems = [];

  function openCmdPalette() {
    closePopover(true);
    state.cmdOpen = true;
    state.cmdQuery = '';
    state.cmdActiveIdx = 0;
    const overlay = $('#cmdOverlay');
    const inp = $('#cmdInput');
    overlay.hidden = false;
    inp.value = '';
    renderCmdResults();
    inp.focus();
  }

  function closeCmdPalette() {
    state.cmdOpen = false;
    $('#cmdOverlay').hidden = true;
  }

  function renderCmdResults() {
    const groups = buildCommandItems(state.cmdQuery);
    flatCmdItems = [];
    const html = groups.map((g) => {
      const itemsHtml = g.items.map((item) => {
        const idx = flatCmdItems.length;
        flatCmdItems.push(item);
        return `
          <button class="cmd-item ${idx === state.cmdActiveIdx ? 'is-active' : ''}" type="button" data-cmd-idx="${idx}" role="option" aria-selected="${idx === state.cmdActiveIdx}">
            <span>${esc(item.title)}</span>
            <span class="cmd-item-sub">${esc(item.sub)}</span>
          </button>`;
      }).join('');
      return `<div class="cmd-group-label">${esc(g.group)}</div>${itemsHtml}`;
    }).join('');

    const box = $('#cmdResults');
    box.innerHTML = html || '<div style="padding:20px;text-align:center;" class="txt-muted">未找到匹配的标的或命令</div>';

    $$('[data-cmd-idx]', box).forEach((btn) => {
      btn.addEventListener('click', () => {
        const item = flatCmdItems[Number(btn.dataset.cmdIdx)];
        closeCmdPalette();
        if (item) item.run();
      });
    });
  }

  /* ========================================================================
     13. Centered Modals (Shortcuts / Mortality / CSV Import / Protocol)
     ======================================================================== */
  function openModal(html, onMount) {
    closePopover(true);
    const overlay = $('#modalOverlay');
    const dialog = $('#modalDialog');
    dialog.innerHTML = html;
    overlay.hidden = false;
    state.modalOpen = true;
    requestAnimationFrame(() => overlay.classList.add('is-open'));
    if (onMount) onMount(dialog);
  }

  function closeModal() {
    const overlay = $('#modalOverlay');
    if (!state.modalOpen) return;
    state.modalOpen = false;
    overlay.classList.remove('is-open');
    setTimeout(() => { overlay.hidden = true; }, 190);
  }

  function openShortcutsModal() {
    const groupsHtml = DATA.SHORTCUT_GROUPS.map((g) => `
      <div style="margin-bottom:18px;">
        <div class="insp-kicker">${esc(g.group)}</div>
        ${g.items.map((it) => `
          <div class="summary-row" style="padding:8px 0;">
            <span class="summary-label">${esc(it.desc)}</span>
            <span style="display:flex;gap:4px;">${it.keys.map((k) => `<kbd class="kbd-hint">${esc(k)}</kbd>`).join('')}</span>
          </div>`).join('')}
      </div>`).join('');

    openModal(`
      <div class="section-head" style="margin-bottom:16px;">
        <h2 class="sheet-title">键盘快捷键速查</h2>
        <button class="icon-btn" type="button" data-close-modal aria-label="关闭">✕</button>
      </div>
      ${groupsHtml}
    `, (d) => {
      $('[data-close-modal]', d).addEventListener('click', closeModal);
    });
  }

  function openMortalityModal() {
    openModal(`
      <div class="section-head" style="margin-bottom:14px;">
        <div>
          <h2 class="sheet-title">策略淘汰墓志铭 (Mortality Log)</h2>
          <p class="sheet-subtitle">诚实记录样本外衰减、滑点失效与回撤超阈原因，禁止暗箱美化</p>
        </div>
        <button class="icon-btn" type="button" data-close-modal aria-label="关闭">✕</button>
      </div>
      ${DATA.STRATEGY_MORTALITY_LOG.map((m) => `
        <div class="task-item">
          <div class="task-top">
            <strong style="font-size:13px;">${esc(m.id)}</strong>
            <span class="txt-muted tabular" style="font-size:11.5px;">${esc(m.date)} · ${esc(m.stage)}</span>
          </div>
          <p class="insp-note" style="margin-top:4px;">${esc(m.cause)}</p>
        </div>`).join('')}
    `, (d) => {
      $('[data-close-modal]', d).addEventListener('click', closeModal);
    });
  }

  function openContractModal(adapter) {
    openModal(`
      <div class="section-head" style="margin-bottom:12px;">
        <div>
          <h2 class="sheet-title">${esc(adapter.marketTier)}</h2>
          <p class="sheet-subtitle">${esc(adapter.adapterName)} · ${esc(adapter.statusLabel)}</p>
        </div>
        <button class="icon-btn" type="button" data-close-modal aria-label="关闭">✕</button>
      </div>
      <p class="insp-note" style="margin:0 0 12px;">${esc(adapter.licensingNote)}</p>
      <pre class="yaml-code">${esc(adapter.contractCode)}</pre>
    `, (d) => {
      $('[data-close-modal]', d).addEventListener('click', closeModal);
    });
  }

  function openCsvModal() {
    openModal(`
      <div class="section-head" style="margin-bottom:12px;">
        <div>
          <h2 class="sheet-title">手工账本 CSV 幂等导入</h2>
          <p class="sheet-subtitle">严格导入至 manual_imported 账本，绝不混入 local_paper 模拟盘</p>
        </div>
        <button class="icon-btn" type="button" data-close-modal aria-label="关闭">✕</button>
      </div>
      <div class="frozen-note" style="margin-bottom:14px;">
        当前 A06 基准记录：<code>#A06-001</code>（现金 $704 + 3 股 NVDA = 净值 $1,010，哈希已去重登记）。
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button id="btnCsvDup" class="btn btn-subtle" type="button">测试重复导入 #A06-001（幂等拦截）</button>
        <button id="btnCsvNew" class="btn btn-primary" type="button">导入新批次 #A06-002 (SPY 1股)</button>
      </div>
      <div id="csvResult" style="margin-top:12px;font-size:12.5px;" class="txt-secondary"></div>
    `, (d) => {
      $('[data-close-modal]', d).addEventListener('click', closeModal);
      $('#btnCsvDup', d).addEventListener('click', () => {
        $('#csvResult', d).innerHTML = '<span class="txt-warn">已幂等拦截：交易哈希 #A06-001 已存在于 manual_imported 账本，0 条重复写入。</span>';
      });
      $('#btnCsvNew', d).addEventListener('click', () => {
        if (state.csvImportedHashes.has('A06-002')) {
          $('#csvResult', d).innerHTML = '<span class="txt-warn">已幂等拦截：#A06-002 已导入，拒绝重复计入。</span>';
          return;
        }
        state.csvImportedHashes.add('A06-002');
        const book = DATA.PORTFOLIO_BOOKS.manual_imported;
        book.holdings.push({
          symbol: 'SPY',
          name: '标普 500 (CSV 导入)',
          shares: 1,
          avgCost: 600.00,
          price: 603.85,
          value: 603.85,
          weight: 37.4,
          pnlAbs: 3.85,
          pnlPct: 0.64,
          theme: '大盘核心基准'
        });
        book.cash = Number((book.cash - 600).toFixed(2));
        book.marketValue = Number((book.marketValue + 603.85).toFixed(2));
        book.equity = Number((book.cash + book.marketValue).toFixed(2));
        $('#csvResult', d).innerHTML = '<span class="txt-up">导入成功：#A06-002 已入账 manual_imported（local_paper 模拟盘未受任何影响）。</span>';
        if (state.workspace === 'portfolio') renderPortfolioBody();
      });
    });
  }

  /* ========================================================================
     14. Global Actions & Keyboard Shortcuts
     ======================================================================== */
  function toggleTheme() {
    state.theme = state.theme === 'light' ? 'dark' : 'light';
    applyRootAttrs();
    drawAllResearchCharts();
    if (state.workspace === 'strategy' && state.strategyView === 'workshop') drawStrategyEquityCurve();
  }

  function toggleOfflineMode() {
    state.offlineMode = !state.offlineMode;
    syncShellState();
    if (state.taskSheetOpen) renderTaskSheetBody();
    showToast(state.offlineMode ? '已切换至离线研究模式（联网任务自动排队）' : '已恢复本机离线就绪状态');
  }

  function bindGlobalEvents() {
    // Sidebar navigation (0ms instant!)
    $$('.nav-item[data-ws]').forEach((btn) => {
      btn.addEventListener('click', () => switchWorkspace(btn.dataset.ws));
    });

    // Sidebar collapse ⌘\
    $('#btnSidebarToggle').addEventListener('click', () => {
      state.sidebarUserPinned = true;
      state.sidebarCollapsed = !$('#appFrame').classList.contains('sidebar-rail');
      syncShellState();
      setTimeout(() => {
        drawAllResearchCharts();
        positionSegmentedThumbs();
      }, 235);
    });

    // Mobile drawer menu
    $('#btnMobileMenu').addEventListener('click', () => {
      state.mobileNavOpen = !state.mobileNavOpen;
      syncShellState();
    });
    $('#mobileSidebarScrim').addEventListener('click', () => {
      state.mobileNavOpen = false;
      syncShellState();
    });

    // Topbar 3 clusters
    $('#btnCmdK').addEventListener('click', openCmdPalette);
    $('#btnTaskCenter').addEventListener('click', () => {
      if (state.taskSheetOpen) closeTaskSheet();
      else openTaskSheet();
    });
    $('#btnDisplayPrefs').addEventListener('click', (e) => openDisplayPrefsPopover(e.currentTarget));
    $('#btnTheme').addEventListener('click', toggleTheme);
    $('#btnOfflineToggle').addEventListener('click', toggleOfflineMode);

    // Task sheet close
    $('#btnCloseTaskSheet').addEventListener('click', closeTaskSheet);
    $('#taskScrim').addEventListener('click', closeTaskSheet);

    // Command palette input & outside click
    $('#cmdOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'cmdOverlay') closeCmdPalette();
    });
    $('#cmdInput').addEventListener('input', (e) => {
      state.cmdQuery = e.target.value;
      state.cmdActiveIdx = 0;
      renderCmdResults();
    });

    // Modal backdrop click
    $('#modalOverlay').addEventListener('click', (e) => {
      if (e.target.id === 'modalOverlay') closeModal();
    });

    // Outside click dismiss for popovers
    document.addEventListener('pointerdown', (e) => {
      const host = $('#popoverHost');
      if (!host || host.hidden) return;
      if (host.contains(e.target)) return;
      if (state.activePopoverTrigger && state.activePopoverTrigger.contains(e.target)) return;
      closePopover();
    });

    // Global keyboard workflow
    document.addEventListener('keydown', (e) => {
      const tag = (e.target && e.target.tagName || '').toLowerCase();
      const inInput = tag === 'input' || tag === 'textarea' || tag === 'select';

      // Command Palette ⌘K
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (state.cmdOpen) closeCmdPalette();
        else openCmdPalette();
        return;
      }

      // Sidebar toggle ⌘\
      if ((e.metaKey || e.ctrlKey) && e.key === '\\') {
        e.preventDefault();
        $('#btnSidebarToggle').click();
        return;
      }

      // Research watchlist ⌘[ and inspector ⌘]
      if ((e.metaKey || e.ctrlKey) && e.key === '[' && state.workspace === 'research') {
        e.preventDefault();
        state.watchlistCollapsed = !state.watchlistCollapsed;
        state.watchlistUserToggled = true;
        renderResearch();
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === ']' && state.workspace === 'research') {
        e.preventDefault();
        state.inspectorCollapsed = !state.inspectorCollapsed;
        renderResearch();
        return;
      }

      // ⌘1–6 Workspace switches
      if ((e.metaKey || e.ctrlKey || e.altKey) && ['1', '2', '3', '4', '5', '6'].includes(e.key)) {
        e.preventDefault();
        const map = ['today', 'research', 'strategy', 'market', 'portfolio', 'settings'];
        switchWorkspace(map[Number(e.key) - 1]);
        return;
      }

      // Command palette keyboard navigation
      if (state.cmdOpen) {
        if (e.key === 'Escape') { e.preventDefault(); closeCmdPalette(); return; }
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          state.cmdActiveIdx = Math.min(flatCmdItems.length - 1, state.cmdActiveIdx + 1);
          renderCmdResults();
          return;
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault();
          state.cmdActiveIdx = Math.max(0, state.cmdActiveIdx - 1);
          renderCmdResults();
          return;
        }
        if (e.key === 'Enter') {
          e.preventDefault();
          const item = flatCmdItems[state.cmdActiveIdx];
          closeCmdPalette();
          if (item) item.run();
          return;
        }
        return;
      }

      if (e.key === 'Escape') {
        if (state.modalOpen) { closeModal(); return; }
        if (state.activePopoverId) { closePopover(); return; }
        if (state.taskSheetOpen) { closeTaskSheet(); return; }
        if (state.fullscreen) { state.fullscreen = false; renderResearch(); return; }
        return;
      }

      if (inInput) return;

      if (e.key === '/') {
        e.preventDefault();
        openCmdPalette();
        return;
      }
      if (e.key === '?') {
        e.preventDefault();
        if (state.modalOpen) closeModal();
        else openShortcutsModal();
        return;
      }

      // Research shortcuts
      if (state.workspace === 'research') {
        const tfKeys = { '1': '15m', '2': '1h', '3': '4h', '4': '1d', '5': '1w' };
        if (tfKeys[e.key]) {
          state.tf = tfKeys[e.key];
          state.splitMode = false;
          syncShellState();
          renderResearch();
          return;
        }
        if (e.key.toLowerCase() === 'r') {
          e.preventDefault();
          toggleReplayMode();
          return;
        }
        if (e.key.toLowerCase() === 'f') {
          e.preventDefault();
          state.fullscreen = !state.fullscreen;
          renderResearch();
          return;
        }
        if (state.replay.active && e.key === 'ArrowLeft') {
          e.preventDefault();
          stepReplay(-1);
          return;
        }
        if (state.replay.active && e.key === 'ArrowRight') {
          e.preventDefault();
          stepReplay(1);
          return;
        }
      }

      // Market Discovery J/K/Enter keyboard flow
      if (state.workspace === 'market') {
        const rows = getFilteredMarketSymbols();
        if (!rows.length) return;
        if (e.key.toLowerCase() === 'j') {
          e.preventDefault();
          state.marketSelectedIdx = Math.min(rows.length - 1, state.marketSelectedIdx + 1);
          renderMarket();
        } else if (e.key.toLowerCase() === 'k') {
          e.preventDefault();
          state.marketSelectedIdx = Math.max(0, state.marketSelectedIdx - 1);
          renderMarket();
        } else if (e.key === 'Enter') {
          e.preventDefault();
          const sel = rows[state.marketSelectedIdx];
          if (sel) switchWorkspace('research', { symbol: sel.symbol });
        }
      }
    });

    // Resize sync
    window.addEventListener('resize', () => {
      closePopover(true);
      positionSegmentedThumbs();
      if (state.workspace === 'research' && researchRenderedOnce) {
        drawAllResearchCharts();
      }
      if (state.workspace === 'strategy' && state.strategyView === 'workshop') {
        drawStrategyEquityCurve();
      }
    });
  }

  /* ========================================================================
     15. Boot
     ======================================================================== */
  function init() {
    applyRootAttrs();
    bindGlobalEvents();
    syncShellState();
    renderToday();
    scheduleSegmentedSync();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
