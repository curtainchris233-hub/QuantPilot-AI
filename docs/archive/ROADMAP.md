# QuantPilot AI — Architecture & Evolution Roadmap (`v4.6.0` Market Intelligence & Human-First UX · built on `v4.5.0`)

> **当前线上架构** 请以[部署指南](DEPLOYMENT.md)为准。Cloudflare 提供网页与访问控制，Railway 运行研究和回测，Neon 保存数据。下方 Vercel、Supabase 和旧调度图是历史设计。

## 下一步架构取舍

[九项产品对标、工程整改和页面验收台账](PRODUCT_REBUILD.md)

- 参考 [Shopify 的模块化实践](https://shopify.engineering/deconstructing-monolith-designing-software-maximizes-developer-productivity)，保持一个后端，明确行情、指标、策略、撮合、账户的依赖方向。新增策略只调用现有指标和撮合模块，避免多套结果。
- 参考 [Google SRE 发布实践](https://sre.google/workbook/canarying-releases/)，先用线上真实请求验证每次发布。后续增加独立预发布环境，对比新旧版错误率、耗时与固定样本的回测结果，再考虑小流量试发布。
- 记录查询延迟与回测等待时间。当证据表明长任务影响日常访问，再将长回测和批量训练迁往独立任务队列，继续共用同一套计算模块。

## 历史架构与演进记录

> **Document Status**: Architecture Blueprint, Benchmark Matrix & Market Intelligence Delivery Roadmap
> **Baseline Reference**: **QuantPilot AI v4.6.0** (`v4.5.0` Desktop Local Research Workstation & Cloud Quant Service merged at `62774cf` + `v4.6.0` Market Intelligence, Plain-Language UX & 708-Stock Multi-Group Watchlist `PR #41–#43`)
> **Verified Snapshot**: **13** frontend pages · **4** Next.js server/gateway routes · **22** backend packages · **194** OpenAPI 3.1 operations / **199** schemas (`0` drift) · **708** built-in multi-market watchlist symbols across **19** thematic groups · **269+** `v4.5.0` opaque-box E2E tests (`A01–A48`) + **`v4.6.0`** Market Intelligence verification suite (`A49–A78`) · **33** UI screenshots
> **Honesty Rule**: Automated Linux offline/contract/E2E tests, OpenAPI zero-drift checks, frontend builds/Vitest/Playwright, and `E01–E05` Linux benchmarks are verified; physical Apple Silicon macOS & Windows 11 native desktop runs and unlicensed paid feeds (OPRA live options, SIP tick orderflow, real-time dark pool, commercial analyst consensus) remain transparently marked in [V46_MARKET_INTELLIGENCE_DELIVERY.md](./V46_MARKET_INTELLIGENCE_DELIVERY.md) and [V45_ACCEPTANCE_MATRIX_A01_A48.md](./V45_ACCEPTANCE_MATRIX_A01_A48.md).

---

## 1. Where QuantPilot AI Stands Today (`v4.5.0` Merged · `v4.6.0` Market Intelligence & Human-First UX)

### Core Workbench & Risk Defense (`v3.3.0`)

- **Glacier Light & Glacier Dark Financial Workbench**: Dual-theme frosted-glass design system (Glacier Light `#2486EC` / `#EAF3FC` + Polar-Midnight Glacier Dark `#389BFF` / `#08111E`, zero purple on dark, documented screenshots under [docs/screenshots](./screenshots)) spanning Dashboard (`/`), AI 5Y Predictions (`/predictions`), AI Research & Pre-Mortem (`/research`), Chanlun K-Line Trend & Replay (`/trend`), Stock Detail + Static S/R + Orderflow Lens + Options Wall (`/stock/[symbol]`), Multi-Factor Screener (`/screener`), Strategy Validation Lab (`/strategy`), Signals & Brier Ledger (`/signals`), Trading & Laws Risk Hub (`/trading`), and System Settings (`/settings`).
- **Institutional Charts & Multi-Market Coverage**: `TradingView Lightweight Charts` + `Recharts` covering US equities/ETFs, Hong Kong (`0700.HK`), China A-Shares (`600519.SH`), and crypto spot (`BTC-USDT`), backed by zero-key institutional sources (`Yahoo`, `Tencent`, `CBOE`, `Nasdaq`, `SEC EDGAR`, `Fed H.15 / NY Fed SOFR`, `Stooq`, `Binance`, `OKX`) plus optional `Finnhub` / `FRED` keys and 4-layer resilience.
- **Quantitative Discipline & Risk Defense**: Deterministic `measured_v2` 3D scoring, Zero-Capital Shadow Trading, Autonomous TradingBot Runner, FIFO Trade Journal, unified broker adapters (`LocalPaper` / `OKX` / `Binance` / `Longbridge` / `IBKR`) with Fernet credential vault, Macro Regime Risk Cage, and Signal Ledger (`T+3`/`T+5` + T1-before-stop + Brier calibration).

### Free-Tier Cloud, Auth & Multi-Agent Foundation (`v3.4a`)

- **PostgreSQL / Supabase + Drizzle ORM**: Type-safe schema (`frontend/src/db/schema.ts`, `drizzle.config.ts`) and lazy `postgres.js` pooler client (`prepare: false` for Supabase Transaction Pooler).
- **Better Auth + Authenticated BFF**: Self-hosted cookie sessions (`frontend/src/lib/auth.ts`, `/login`, `/api/auth/[...all]`) with Public Read-Only vs Admin RBAC, paired with `/api/qp/[...path]` BFF proxy and backend `security/service_auth.py` (`X-QuantPilot-Service-Secret`).
- **Mastra Multi-Agent & Cloud Ops**: Typed Zod quant tools (`frontend/src/mastra/`) via `/api/mastra/analyze`, Upstash Redis REST cache/ratelimit, Cloudflare R2 S3-compatible object storage, Resend + PushPlus/Discord idempotent `AlertLedger` Sentinel, standalone `backend/worker.py`, Vercel (`frontend/vercel.json`), GitHub Actions cron (`.github/workflows/quant_worker.yml`), 2C4G VPS Caddy compose (`docker-compose.prod.yml`), and CI secret/path scanner (`scripts/security_scan.py`).

### Systematic OSS Stack & Calibrated 5Y ML Suite (`v3.5.0` — Landed)

- **Mature Permissive OSS Quant Stack (Zero Reinvented Wheels)**:
  - `pyarrow` + `duckdb` (`backend/storage/parquet_lake.py`): `float32` zstd-compressed columnar Parquet lake in R2 / `r2_local` with zero-copy in-process DuckDB SQL pruning.
  - `ta` (`backend/scoring/indicators.py`): Standard `ADX-14`, `Bollinger Width %`, `Stoch-K`, and `OBV Slope` while preserving strict `None`-on-short-history and flat-price `RSI=50` honesty.
  - `quantstats` + `scipy` (`backend/backtest/metrics.py`): Institutional tear-sheet decomposition (`Beta`, annualized `Alpha`, `Information Ratio`, `Probabilistic Sharpe Ratio`, `Omega`, `Tail Ratio`, `t-stat / p-value`, `Year × Month` return matrix, and underwater drawdown series).
  - `skfolio` (`backend/backtest/validator.py`): Analytical `LedoitWolf` shrinkage + `RiskBudgeting` (Risk Parity), `HierarchicalRiskParity` (`HRP`), `MeanRisk` Min-Variance, and `Min-CVaR` (95% tail optimization), plus optional `backend/requirements-extra.txt` (`ccxt`, `akshare`, `edgartools`).
- **5Y Calibrated LightGBM + 15D Spacetime Cycle Projection (`backend/ml/`, `/predictions`)**:
  - Long-panel 24 causal features (`panel_builder.py`) with zero cross-symbol `dropna`, `NEXT_OPEN` dynamic ATR triple-barrier labeling (`triple_barrier.py`, conservative stop-first on dual touch), 11-day Purged Embargo chronological split + Platt-calibrated `LGBMClassifier` (`predictor_5y.py`), and `KNN-5` historical analog matching + zero-drift `scipy.fft.rfft` 15D corridor (`spacetime_15d.py`, 7×24 continuous natural days for crypto vs weekday axis for equities, `<5ms` `reanchor_projection_to_spot`).
- **Static Daily S/R Chip Anchors & 4D Pure-Equity Thermometer**:
  - `backend/services/sr_anchor.py`: Locks daily `S1 / S2 / R1 / R2` strictly from `< trading_date` 60D Volume-Profile POC (`REAL_CHIPS`), unfilled gaps/swings (`GAP_PULLBACK`), and bounded `ATR_ESTIMATE` with zero intraday drift, 5-state S/R polarity flip, VIX/crash bottom-signal suppression, and `v3.6` additive delta confirmation.
  - `backend/services/market_temperature.py`: `NQ=F / ES=F` 24H index-futures lead sentinel + pure-US-equity `[0, 100]` 4D bubble/bottom thermometer (strict `0.0` contamination from crypto, gold, bonds, or inverse/vol ETFs; bottom scores capped `<= 50.0` under VIX backwardation).

### Trading Desk Discipline, Clean-Room Chanlun Pro & Orderflow Lens (`v3.6.0` — Landed)

- **Post-LLM 18-Law Deterministic Gate & Brier Self-Scoring (`PR #22`)**: `backend/trading/trade_laws.py` enforces stricter-only checks (net EV after fees/slippage, fair-value entry cap, ¼ Kelly ceiling, 1-ATR chase filter, 2-ATR tail-gap stress, 2-independent-YES consensus, edge decay, LLM cutoff, non-compounding half-size cuts) after `RiskGuard` + `ai_veto`; `signal_ledger.py` adds conservative dual-touch `LOSS` T1-before-stop settlement and 4-bin Brier downward-only calibration (`GET /api/signals/calibration`); Mastra adds Zod `JudgeVerdictSchema`, per-role `LLM_MODEL_*` routing & token/cost telemetry; `pine_export.py` exports MIT Pine Script v6 (`GET /api/trend/{symbol}/pine`).
- **Clean-Room MIT Chanlun Pro (`PR #23`)**: `backend/trend/chanlun.py` adds `ChanlunConfig` presets (`practical` default preserving 100% backward compatibility, `strict` 5-merged-bar two-stage stroke with isolated-fractal skipping, `loose` fast ETF/intraday), explicit `TREND` vs `CONSOLIDATION` divergence split, causal 0–100 `quality_score` + `stop_ref` + `MA60_TREND` tagging, live `pending[]` trigger watch table wired into `PENDING_TRIGGER_NEAR` (`<= 0.5%`) proximity alerts, and pipeline `diagnostics` invariants (verified across 150 randomized-walk runs).
- **Orderflow Lens (`PR #24`)**: `backend/orderflow/{sources,cvd,pulse,leg_profile,service}.py` + `GET /api/orderflow/{symbol}` delivers 3-tier honest delta provenance (`TRUE` free Binance public taker-buy volume → `LTF_PROXY` sub-bar rollup → `BAR_PROXY` CLV fallback), session-anchored CVD + classic/absorption divergences, rolling z-score Delta Pulse heatmap/climax/leg absorption prints, right-anchored Active-Leg Net-Delta Price Profile (`POC` & `dPOC`), causal `+10` orderflow resonance bonus in Chanlun signal quality, and Glacier Glass `/stock/[symbol]` dual-pane visualization.

### Quantitative Robustness, CNY Multi-FX Attribution & Glacier Dark (`v3.7.0` — Landed)

- **SMA200 Cash-Parking, 2D Plateau Overfit Detector & Vectorized Monte Carlo (`PR #25`)**: `backend/backtest/cash_parking.py` (`POST /api/backtest/cash-parking`, `CashParkingPanel.tsx`) simulates `QQQ/SPY` SMA200 dynamic cash-parking (`RISK_ON` vs `RISK_OFF_BIL`) paired with Top-K satellite stock rotation and explicit two-way turnover drag; `backend/backtest/robustness.py` (`POST /api/backtest/param-heatmap`, `POST /api/backtest/monte-carlo`, `StrategyRobustnessPanel.tsx`) detects `ROBUST_PLATEAU` vs `ISOLATED_SPIKE` overfitting via 3×3 Moore neighborhood stability + 30% OOS retention and runs 1,000+ vectorized trade-sequence/slippage/skip stress paths in `<100ms`.
- **CNY-Default Multi-Currency NAV & Purged OOS Orderflow Ablation (`PR #26`)**: `backend/services/fx_rates.py` (`GET /api/market/fx-rates`) powers **default `CNY` (`¥`)** portfolio & trade-journal views (`CNY / USD / HKD` 0ms switching via `localStorage["qp.baseCurrency"]`) with exact zero-residual decomposition (`Total Return = Asset Alpha + FX P&L`, disclosing `LIVE` / `CACHED` / `STATIC_FALLBACK` & `SPOT_ASSUMED`); `backend/ml/ablation.py` (`GET /api/predictions/ablation`, `OrderflowAblationCard.tsx`) compares `Baseline-24F` vs `Orderflow-28F` on the identical Purged OOS (`horizon + 1`) split and promotes 28F only if `ΔAUC >= +0.003` without Brier degradation.
- **Glacier Dark, `⌘+Shift+H` Zen Privacy Mask, Serverless SSE & Worker Lease Lock (`PR #27`)**: `PreferencesProvider` + `globals.css` + `tailwind.config.ts` deliver Polar-Midnight **Glacier Dark** (`html[data-theme="dark"]`, zero purple/violet accents, synced with `lightweight-charts` & `Recharts`) and **`⌘+Shift+H` (`Ctrl+Shift+H`)** Zen Amount Privacy Masking (`¥••••••` / `$••••••` on balances/PnL/holdings while preserving stock prices & `%`); `GET /api/market/stream` + Next.js BFF `ReadableStream` pass-through + `useQuoteStream.ts` stream bounded serverless-safe live quote bursts; `backend/sentinel/lease_lock.py` + `worker.py` enforce atomic DB/Upstash distributed worker lease locks against duplicate alerts.

### Portfolio Correlation/Stress Radar, Pine v6 Two-Way Bridge & Weekly Attribution Digest (`v3.8.0` — Landed)

- **Cross-Symbol Portfolio Risk Radar & Mastra Portfolio Advisor (`PR #28`)**: `backend/trading/portfolio_diagnostics.py` (`GET/POST /api/trading/portfolio/diagnostics`, `PortfolioRiskRadarPanel.tsx`) resolves active holdings or watchlist preview baskets, computes 60D `Ledoit-Wolf` shrunk correlation matrices, effective independent bets ($N_{\text{eff}}$), 4 multi-currency tail stress scenarios (`CNY / USD / HKD` exact zero-residual Asset + FX shock decomposition), `skfolio` (`HRP` & `Min-CVaR`) rebalance deltas, and mirror-ETF-aware hedge candidates, paired with optional `/api/mastra/portfolio` (`frontend/src/mastra/portfolio.ts`).
- **TradingView Pine v6 Two-Way Webhook Bridge (`PR #29`)**: `backend/services/pine_export.py` emits bar-close JSON `alert()` & `alertcondition()` templates; `backend/services/tv_webhook.py` (`POST /api/signals/webhook/tradingview`, `PineWebhookBridgeCard.tsx`) enforces constant-time `hmac.compare_digest` verification, normalizes cross-market TradingView prefixes (`NASDAQ:`, `HKEX:`, `SSE:`, `SZSE:`, `BINANCE:`), runs the deterministic **3-Gate** cascade (`RiskGuard` → `ai_veto` → `18-Law Gate`), and strictly enforces human confirmation (`PENDING_CONFIRM`, zero blind live fills) alongside 1-click local simulation (`POST /api/signals/webhook/test`).
- **Automated Weekly Executive Attribution Digest & Multi-Channel Push (`PR #30`)**: `backend/decision/weekly_digest.py` (`GET /api/signals/weekly-digest`, `POST /api/signals/weekly-digest/push`, `WeeklyDigestCard.tsx`, `worker.py --mode weekly-digest`, Saturday `09:00 BJT` cron) deterministically aggregates 5 weekly pillars (Multi-FX NAV & Alpha/FX attribution, FIFO closed-trade slippage audit, Signal Ledger & Brier scorecard, Shadow mortality obituaries, and Next-Week macro/earnings risk radar) with `AlertLedger` `WEEKLY_DIGEST:<YYYY-Www>` channel deduplication and GFM table rendering.

---

## 2. Benchmark Comparison Matrix

QuantPilot AI benchmarks mature open-source ecosystems and live production systems while eliminating anti-patterns that break MIT license purity, financial honesty, or free-tier reliability.

| Benchmark Project | License | Core Strengths Adopted | Anti-Patterns Explicitly Avoided | Target / Integration |
|---|---|---|---|---|
| **`paperswithbacktest/awesome-systematic-trading`** | Curated Index | Battle-tested permissive Python quant stack (`pyarrow`, `duckdb`, `ta`, `quantstats`, `skfolio`, `lightgbm`, `scikit-learn`, `scipy`); empirical bar (`t-stat >= 1.96`, strip Beta via `IR` & `PSR`) | Copyleft `AGPL-3.0` engines (`backtesting.py`), archived/yanked indicator libs (`pandas-ta`, `finta`), C-compiler-fragile `ta-lib` | **Landed (`v3.5.0`)** in `backend/requirements.txt` & `requirements-extra.txt` |
| **`2827173579/us-market-radar`** | Reference | 5Y long-panel LightGBM + `NEXT_OPEN` triple-barrier + 15D KNN/FFT cycle corridor (`<50ms` spot re-anchor), static daily `S1/S2/R1/R2` VP-POC anchors & 5-state flip, `NQ=F/ES=F` sentinel + pure-equity 4D thermometer | Single 11k-line script committing multi-MB static HTML to Git every minute; US-only market scope | **Landed (`v3.5.0`)** across `backend/ml/*`, `backend/services/*`, `/predictions`, `/`, `/stock/[symbol]` |
| **`ZhuLinsen/daily_stock_analysis`** | MIT | Zero-cost GitHub Actions cron orchestration, China A-Share feed integration, structured daily brief & multi-channel push (Email / WeChat / Discord) | Monolithic pipeline mixing scraping, LLM calls, and alerts without dedupe; presenting unverified LLM prose as trade instructions | **Landed (`v3.4a`)** in `backend/worker.py`, `backend/sentinel/*` |
| **`OpenBB` & `TauricResearch/TradingAgents`** | AGPL / Apache-2.0 | Zero-key institutional data catalog (`SEC EDGAR`, `Nasdaq`, `CBOE`, `Fed H.15`, `Stooq`) with quality provenance; role-based adversarial debate (`Bull`, `Bear`, `Risk`, `Synthesizer`) | Heavy serverless footprint; unbounded multi-turn LLM token burn or unconfirmed live orders | **Landed (`v3.2–v3.4a`)** in `openbb_providers.py` & `frontend/src/mastra/` |
| **`51bodila/Gemini-TradingAgents`** | **MIT** | Post-LLM stricter-only deterministic trading laws (cost-adjusted EV, fair-value cap, ¼ Kelly ceiling, don't-chase `>1 ATR`, `2 ATR` tail-gap stress, two independent YESes, edge decay, LLM memorization cutoff), Brier self-scoring & calibration, structured Judge schema, per-role model routing, TradingView Pine v6 export | Binding exclusively to 4 paid Gemini models; multi-venv LangChain dependency clashes | **Landed (`v3.6.0` PR #22)** in `backend/trading/trade_laws.py`, `signal_ledger.py`, `mastra/`, `pine_export.py` |
| **`Ye-Yu-Mo/chanlun_pine`** | **GPL-3.0** ⚠️ | **Ideas only (clean-room)**: configurable Chanlun presets (`practical` / `strict` 5-merged-bar stroke / `loose`), trend vs consolidation divergence split, 0–100 signal quality score & per-signal reference stop, live pending trigger table (`1B/2B/3B/1S/3S`), end-to-end structural invariants | **Zero Pine code copied or translated** (strictly clean-room MIT rewrite from public Chanlun theory) | **Landed (`v3.6.0` PR #23)** in `backend/trend/chanlun.py`, `monitor.py`, `/trend` |
| **`Robwhitlow3/tradingview-orderflow-indicators`** | **MIT** | Session-anchored CVD with classic & absorption divergence, Delta Pulse (rolling z-score gradient, extreme climax, per-leg absorption arrows), right-anchored Leg Delta Profile (`POC` & `dPOC`) | Misrepresenting OHLCV-estimated delta as true L2 orderbook / tick footprint data | **Landed (`v3.6.0` PR #24)** in `backend/orderflow/*`, `/api/orderflow/*`, `/stock/[symbol]` |
| **`Ghostfolio`** | **AGPL-3.0** ⚠️ | **Ideas only (clean-room)**: multi-currency portfolio valuation (`CNY / USD / HKD / USDT`) separating asset return from FX impact & Zen amount privacy masking | Zero AGPL TypeScript/NestJS code copied; clean-room MIT Python/React implementation | **Landed (`v3.7.0` PR #26–#27)** in `backend/services/fx_rates.py`, `PortfolioPerformanceCard.tsx`, `preferences.tsx` |
| **`waditu/czsc`** | **Apache-2.0** | Golden-case structural benchmark comparing containment & stroke geometry on textbook OHLCV fixtures | Heavy runtime dependency (`czsc 1.0+` Rust core) | **Landed (`v3.6.0` PR #23 tests)** in `backend/tests/test_v36_chanlun_pro.py` |
| **`freqtrade/freqtrade`** | **GPL-3.0** ⚠️ | **Ideas only (clean-room)**: composable post-loss protection locks (`StoplossGuard`, `LowProfitSymbolGuard`, cooldown windows) | Zero code copied; independently implemented under MIT | **Landed (`v2.2–v3.3`)** in `backend/trading/protections.py` |

> [!CAUTION]
> **License Boundary & Attribution Policy**: QuantPilot AI is strictly **MIT**.
> - **MIT / Apache-2.0 benchmarks**: Algorithms and mathematical formulas are reimplemented cleanly in our Python/TypeScript architecture with source attribution documented in [NOTICE](../NOTICE).
> - **GPL-3.0 / AGPL-3.0 benchmarks (`chanlun_pine`, `freqtrade`, `Ghostfolio`)**: Strict **clean-room** boundary — only public trading/accounting theory and high-level behavioral concepts are absorbed; zero lines of code, variable layouts, or direct translations are permitted.

<a id="v36-plan"></a>

### 2.1 `v3.6.0` Delivered Architecture — Trading Desk Discipline × Chanlun Pro × Orderflow Lens

`v3.6.0` landed across **3 sequential PRs** (all verified by zero-secret scan, pytest, Next.js production build, and GitHub Actions CI):

| PR / Track | Shipped Files & Endpoints | Key Deliverables & Decisions | Status |
|---|---|---|---|
| **PR-A (`#22`) · Track A: Trading Laws Gate & Self-Scoring** | `backend/trading/trade_laws.py`, `backend/services/signal_ledger.py`, `backend/services/pine_export.py`, `frontend/src/mastra/`, `NOTICE`, `GET /api/signals/calibration`, `GET /api/trend/{symbol}/pine` | 18 stricter-only deterministic laws after `RiskGuard` + `ai_veto` (non-compounding half-cuts); T1-before-stop settlement + 4-bin Brier downward-only calibration; Zod-typed Mastra Judge & per-role `LLM_MODEL_*` routing; MIT Pine v6 exporter | **✅ Merged (`32aed90`)** |
| **PR-B (`#23`) · Track B: Chanlun Pro (Clean-Room)** | `backend/trend/chanlun.py`, `backend/trend/monitor.py`, `backend/api/trend.py`, `frontend/src/components/ChanlunPendingCard.tsx` | `ChanlunConfig` presets (`practical` default / `strict` 5-merged-bar two-stage stroke / `loose`); `TREND` vs `CONSOLIDATION` divergence split; 0–100 `quality_score` + `stop_ref` + `MA60` tag; live `pending[]` trigger watch table & `PENDING_TRIGGER_NEAR` alerts; `diagnostics` invariants + 150-run random-walk tests | **✅ Merged (`f1ed6a8`)** |
| **PR-C (`#24`) · Track C+D: Orderflow Lens & Glacier Glass UI** | `backend/orderflow/{sources,cvd,pulse,leg_profile,service}.py`, `backend/api/orderflow.py`, `frontend/src/components/OrderflowLensCard.tsx`, `/stock/[symbol]`, `/trend` | 3-tier `delta_source` with mandatory provenance (`TRUE` Binance taker-buy → `LTF_PROXY` → `BAR_PROXY`); session-anchored CVD + classic/absorption divergences; Delta Pulse heatmap/climax/leg absorption; right-anchored Leg Delta Profile (`POC` / `dPOC`); causal `+10` Chanlun orderflow resonance bonus & S/R delta confirmation | **✅ Merged (`fe58c80`)** |

<a id="v37-plan"></a>

### 2.2 `v3.7.0` Delivered Architecture — Cash-Parking & Plateau Stress × CNY Multi-FX & Ablation × Glacier Dark & SSE/Lease

`v3.7.0` landed across **3 sequential PRs (`PR #25–#27`)**:

| PR / Track | Shipped Files & Endpoints | Key Deliverables & Decisions | Status |
|---|---|---|---|
| **PR-A (`#25`) · Cash-Parking, 2D Plateau & Monte Carlo** | `backend/backtest/cash_parking.py`, `backend/backtest/robustness.py`, `CashParkingPanel.tsx`, `StrategyRobustnessPanel.tsx`, `POST /api/backtest/{cash-parking,param-heatmap,monte-carlo}` | `QQQ/SPY` SMA200 dynamic cash-parking (`RISK_ON / RISK_OFF_BIL`) + Top-K stock satellite rotation; 3×3 Moore neighborhood 2D Parameter Robustness Plateau vs `ISOLATED_SPIKE` overfit detector; `<100ms` vectorized Monte Carlo tail-risk fan | **✅ Merged (`d861c9f`)** |
| **PR-B (`#26`) · CNY Multi-FX NAV & Orderflow ML Ablation** | `backend/services/fx_rates.py`, `backend/ml/ablation.py`, `PortfolioPerformanceCard.tsx`, `TradeJournalPanel.tsx`, `OrderflowAblationCard.tsx`, `GET /api/market/fx-rates`, `GET /api/predictions/ablation` | Default **`CNY` (`¥`)** portfolio & journal valuation (`CNY / USD / HKD` 0ms switching) with exact zero-residual FX attribution (`LIVE / CACHED / STATIC_FALLBACK` & `SPOT_ASSUMED`); Purged OOS (`horizon + 1`) `Baseline-24F` vs `Orderflow-28F` ablation gate | **✅ Merged (`a780572`)** |
| **PR-C (`#27`) · Glacier Dark, Privacy Mask, SSE & Worker Lease** | `backend/sentinel/lease_lock.py`, `backend/worker.py`, `GET /api/market/stream`, `frontend/src/lib/{preferences.tsx,useQuoteStream.ts}`, `globals.css`, `tailwind.config.ts`, `Navbar.tsx` | Polar-Midnight **Glacier Dark** (`html[data-theme="dark"]`, zero purple on dark, chart-synced); **`⌘+Shift+H`** Zen Amount Privacy Masking; Serverless-safe bounded SSE quote stream + BFF `ReadableStream` pass-through; atomic SQLite WAL / PG / Upstash Worker Lease Lock | **✅ Merged (`0ac7356`)** |

<a id="v38-plan"></a>

### 2.3 `v3.8.0` Delivered Architecture — Portfolio Correlation/Stress Radar × Pine v6 Two-Way Bridge × Weekly Attribution Digest

`v3.8.0` landed across **3 sequential PRs (`PR #28–#30`)**:

| PR / Track | Shipped Files & Endpoints | Key Deliverables & Decisions | Status |
|---|---|---|---|
| **PR-A (`#28`) · Portfolio Risk Radar & Mastra Advisor** | `backend/trading/portfolio_diagnostics.py`, `PortfolioRiskRadarPanel.tsx`, `frontend/src/mastra/portfolio.ts`, `GET/POST /api/trading/portfolio/diagnostics`, `POST /api/mastra/portfolio` | `Ledoit-Wolf` 60D shrunk correlation heatmap, $N_{\text{eff}}$, 4 multi-FX tail stress scenarios (`CNY / USD / HKD` exact zero-residual Asset + FX shock split), `skfolio` `HRP` & `Min-CVaR` rebalance deltas, mirror-ETF-aware hedge candidates & optional Mastra advisor | **✅ Merged (`c341fc5`)** |
| **PR-B (`#29`) · Pine v6 Two-Way Webhook Bridge** | `backend/services/pine_export.py`, `backend/services/tv_webhook.py`, `PineExportModal.tsx`, `PineWebhookBridgeCard.tsx`, `POST /api/signals/webhook/{tradingview,secret,test}`, `GET /api/signals/webhook/events` | Two-way Pine v6 `alert()` JSON exporter; constant-time `hmac.compare_digest` auth (`503/401` fail-closed), cross-market ticker normalization, idempotent dedupe, 3-Gate (`RiskGuard → ai_veto → 18-Laws`) cascade & strict `PENDING_CONFIRM` human-review-only red line | **✅ Merged (`6040fb6`)** |
| **PR-C (`#30`) · Weekly Attribution Digest & Multi-Channel Push** | `backend/decision/weekly_digest.py`, `WeeklyDigestCard.tsx`, `BriefMarkdown.tsx`, `worker.py --mode weekly-digest`, `.github/workflows/quant_worker.yml`, `GET /api/signals/weekly-digest`, `POST /api/signals/weekly-digest/push` | ISO-week (`YYYY-Www`) 5-section executive attribution report, `CNY / USD / HKD` 0ms views + `⌘+Shift+H` Markdown amount masking, Saturday `09:00 BJT` lease-guarded cron & `AlertLedger` multi-channel idempotent push | **✅ Landed (`v3.8.0`)** |

```mermaid
flowchart LR
    Plan["Chanlun Plan / Bot Signal"] --> RG["RiskGuard Hard Limits"]
    RG --> AV["ai_veto Macro & Black Swan"]
    AV --> TL["trade_laws Gate (v3.6 PR-A)"]
    OF["orderflow CVD & Absorption (v3.6 PR-C)"] --> QS["Chanlun Quality Score (v3.6 PR-B)"]
    QS --> Plan
    SL["signal_ledger Brier Calibration (v3.6 PR-A)"] --> TL
    TL --> Gate{"Strictest Wins"}
    Gate -->|"GO / GO_SMALLER"| Exec["Paper / Semi-Auto / Live Broker"]
    Gate -->|"NO_GO"| Block["Blocked + Audit Log"]
```

---


## 3. Free-Tier Cloud Quota & Cost Matrix

Designed to run at **$0/month infrastructure baseline** on managed free tiers, OR self-hosted on a single **2C4G VPS** (`docker-compose.prod.yml` + Caddy 2).

| Service / Layer | Role in QuantPilot AI | Published Free-Tier Quota | Bottleneck & Mitigation | Local / VPS Fallback | Cost |
|---|---|---|---|---|---|
| **Vercel Hobby** | Next.js 15 Glacier Glass UI, Better Auth, `/api/qp/*` BFF, Mastra `/api/mastra/analyze` | 100 GB bandwidth/mo; 10s–60s serverless timeout; non-commercial Hobby terms | Heavy backtests, Chanlun sweeps, and ML training stay on FastAPI / GitHub Actions worker | `next start` standalone (`node server.js`) behind Caddy 2 | `$0` |
| **Supabase PostgreSQL** | Better Auth tables, dual-scope accounts, `alert_ledger`, configs, signals, trade journal | **500 MB** DB storage; 5 GB egress; pauses after 7d inactivity; Pooler (`:6543`) + Direct (`:5432`) | Offload multi-year OHLCV Parquet & ML artifacts to Cloudflare R2; pass `{ prepare: false }` in `postgres.js`; worker keeps project active | SQLite (`backend/data/quantpilot.db`) or TimescaleDB PG16 | `$0` |
| **Drizzle ORM** | Type-safe PG schema (`frontend/src/db/schema.ts`), Better Auth adapter, `drizzle-kit` migrations | 100% OSS (Apache-2.0) | Lazy `getDb()` initialization so `next build` passes with zero live `DATABASE_URL` | Same `postgres.js` against local PG | `$0` |
| **Better Auth** | Self-hosted cookie session auth, email/password, `admin` RBAC | 100% OSS (MIT); unlimited MAUs | Returns graceful `503` if `DATABASE_URL` is unset; BFF enforces `401/403` on mutations & private scope | Local dev bypass only when `ENVIRONMENT=development` and secret unset | `$0` |
| **Mastra (`@mastra/core`)** | Bull / Bear / Risk / Synthesizer multi-agent pipeline with Zod quant tools | 100% OSS (Apache-2.0) | Upstash daily call budget counter; returns honest `503` without `LLM_API_KEY` | Rule-based `DailyBriefGenerator` & deterministic `v3.3` evidence brief | `$0` + BYO LLM |
| **Upstash Redis** | Serverless quote/score cache, `@upstash/ratelimit` sliding-window IP guard, LLM quota | **500,000 commands/mo**; 256 MB storage; HTTPS REST | Uses HTTPS REST from Edge/Node/Python so TCP pooling issues never arise | Docker `redis:7-alpine` or thread-safe in-memory LRU | `$0` |
| **Cloudflare R2** | Object lake for 5Y Parquet bars, LightGBM models, research & brief snapshots | **10 GB/mo** storage; 1M Class A / 10M Class B ops/mo; **$0 egress** | Lazy `boto3` import in Python so local dev runs without AWS SDK setup | Local filesystem store under `backend/data/r2_local/` | `$0` |
| **Resend** | Transactional L1/L2 alerts & `08:00 BJT` morning digest email | **3,000 emails/mo** (100/day) | Gated by `AlertLedger` `<MARKET_DATE>:<SYMBOL>:<TYPE>:<CHANNEL>` unique key | Dry-run log + `PushPlus` WeChat & `Discord` webhooks | `$0` |
| **GitHub Actions Cron** | Serverless worker (`python backend/worker.py --mode sync\|brief`) | Public repo: unlimited minutes; Private: **2,000 min/mo** | Respects US ET + China A-Share CST sessions; caches pip dependencies | `worker` container (`worker.py --mode daemon`) | `$0` |

---

## 4. Architecture & Evolution Diagrams

### 4.1 Hybrid Free-Tier System Architecture (`flowchart TD`)

```mermaid
flowchart TD
    User["Investor Browser / PWA Terminal"]

    subgraph VercelEdge["Vercel Hobby - Next.js 15 App Router"]
        UI["Glacier Glass UI (shadcn/ui + Tailwind + Inter + Lightweight Charts)"]
        Auth["Better Auth (Cookie Session & Admin RBAC)"]
        BFF["Authenticated BFF (/api/qp/* & /api/mastra/analyze)"]
        Mastra["Mastra AI Agents (Bull / Bear / Risk / Synthesizer)"]
        Drizzle["Drizzle ORM (postgres.js, prepare=false)"]
    end

    subgraph QuantCompute["Python FastAPI Quant Engine & Worker"]
        FastAPI["FastAPI v3.3 Core (Scoring / Trend / Strategy / Trading / RiskGuard)"]
        Worker["GitHub Actions / Daemon Worker (worker.py)"]
        Sentinel["Sentinel Alert Dispatcher & Dedupe"]
    end

    subgraph CloudInfra["Free-Tier Data, Cache & Notification Fabric"]
        Supabase["Supabase PostgreSQL (500MB Transactional DB)"]
        Upstash["Upstash Redis REST (500k cmds/mo & Ratelimit)"]
        R2["Cloudflare R2 (10GB Zero-Egress Parquet & Models)"]
        Notify["Resend Email (3k/mo) + PushPlus + Discord"]
    end

    subgraph Providers["Multi-Market Zero-Key & Optional Feeds"]
        USData["Yahoo / CBOE / Nasdaq / SEC EDGAR / Fed / Stooq / Finnhub"]
        CNHK["Tencent / Yahoo (.SS / .SZ / .HK) / Crypto (OKX / Binance)"]
    end

    User --> UI
    UI --> BFF
    UI --> Auth
    BFF --> Auth
    BFF --> Upstash
    BFF --> Mastra
    BFF --> FastAPI
    Auth --> Drizzle
    Drizzle --> Supabase
    Mastra --> FastAPI
    Mastra --> Drizzle
    FastAPI --> Supabase
    FastAPI --> R2
    FastAPI --> USData
    FastAPI --> CNHK
    Worker --> FastAPI
    Worker --> Sentinel
    Worker --> R2
    Sentinel --> Supabase
    Sentinel --> Notify
```

### 4.2 End-to-End Multi-Market Research, Scoring, Risk & Execution Pipeline (`flowchart LR`)

```mermaid
flowchart LR
    Feed["Multi-Market Feeds (US / HK / A-Share / Crypto)"]
    Qual["Quality & Split Guard (REALTIME / DELAYED / EOD / STALE / UNAVAILABLE)"]
    Archive["Cloudflare R2 Parquet Archive & Hot DB"]
    Score["measured_v2 3D Scoring + Chanlun Trend + Macro Regime Cage"]
    ML["v3.5 LightGBM 5Y Directional & 15D Projection"]
    Research["Evidence Brief + Pre-Mortem + Mastra Debate"]
    Gate["BacktestGate + Walk-Forward OOS + RiskGuard"]
    Sentinel["Sentinel Dedupe Ledger (Resend / PushPlus / Discord)"]
    Exec["Broker Adapters (LocalPaper / Longbridge / IBKR / OKX / Binance)"]
    Journal["FIFO Trade Journal & T+3/T+5 Signal Ledger"]

    Feed --> Qual
    Qual --> Archive
    Qual --> Score
    Archive --> ML
    Score --> Research
    ML --> Research
    Score --> Gate
    Gate --> Exec
    Score --> Sentinel
    Exec --> Journal
```

### 4.3 Zero-Cost Cloud + Optional 2C4G VPS Dual-Mode Topology (`flowchart TD`)

```mermaid
flowchart TD
    Internet["Public HTTPS Traffic"]

    subgraph CloudMode["Mode A - Zero-Cost Cloud Mode ($0/mo Baseline)"]
        Vercel["Vercel Hobby (Next.js 15 UI, Better Auth, BFF, Mastra)"]
        GH["GitHub Actions Cron (A-Share CST & US ET + 08:00 BJT Brief)"]
        CloudStore["Managed Free Tier (Supabase PG + Upstash Redis + R2 + Resend)"]
        PyHost["Python Quant API (FastAPI Cloud Host or Self-Hosted)"]
        Vercel --> CloudStore
        Vercel --> PyHost
        PyHost --> CloudStore
        GH --> PyHost
        GH --> CloudStore
    end

    subgraph VpsMode["Mode B - Optional 2C4G VPS Docker Compose Mode"]
        Caddy["Caddy 2 TLS Reverse Proxy (edge_net 80/443)"]
        NextDocker["frontend Container (Next.js Standalone :3000)"]
        ApiDocker["backend Container (FastAPI :8000, ENABLE_SCHEDULER=false)"]
        WorkerDocker["worker Container (python worker.py --mode daemon)"]
        InternalNet["app_internal Private Network (TimescaleDB PG16 + Redis 7 + pg_dump)"]
        Caddy --> NextDocker
        NextDocker --> ApiDocker
        ApiDocker --> InternalNet
        WorkerDocker --> InternalNet
        WorkerDocker --> ApiDocker
    end

    Internet --> Vercel
    Internet --> Caddy
    ApiDocker -. "Optional External Object Sync" .-> CloudStore
```

### 4.4 Better Auth Public Read-Only vs Admin Private BFF Auth Sequence (`sequenceDiagram`)

```mermaid
sequenceDiagram
    participant User as Browser Client
    participant BFF as Next.js BFF (/api/qp or /api/mastra)
    participant Auth as Better Auth
    participant Redis as Upstash Redis
    participant Quant as FastAPI Quant Engine
    participant DB as Supabase PostgreSQL

    User->>BFF: Request Quant API or Mastra Analyze
    BFF->>Auth: getServerSession(request.headers)
    Auth->>DB: Lookup session and user role

    alt Public Read-Only GET
        BFF->>Redis: Sliding-window IP rate limit check
        alt Rate limit exceeded
            Redis-->>BFF: Rejected remaining=0
            BFF-->>User: 429 Too Many Requests
        else Within rate limit
            BFF->>Quant: Proxy GET with X-QuantPilot-User-Role=public
            Quant->>DB: Query public market, scores, and demo ledger
            Quant-->>BFF: 200 Read-only payload
            BFF-->>User: 200 JSON response
        end
    else Admin Private Scope or State Mutation (confirm-order / config / mastra)
        alt Missing session or not admin
            Auth-->>BFF: Unauthenticated or forbidden
            BFF-->>User: 401 Unauthorized or 403 Forbidden
        else Verified Admin Session
            BFF->>Redis: Check daily LLM or mutation budget counter
            BFF->>Quant: Forward with X-QuantPilot-Service-Secret and role=admin
            Quant->>Quant: Constant-time secret verification
            Quant->>DB: Commit order, config, research_reports, or audit logs
            Quant-->>BFF: 200 Confirmed result
            BFF-->>User: 200 JSON response
        end
    end
```

### 4.5 Sentinel Alert Dedupe & Macro/V3.2 Crash Circuit Breaker State Machine (`stateDiagram-v2`)

```mermaid
stateDiagram-v2
    [*] --> Market_Normal

    Market_Normal --> VIX_Unavailable_Guard : VIX quote missing or non-positive
    VIX_Unavailable_Guard --> Market_Normal : Valid VIX restored

    Market_Normal --> Elevated_Volatility : VIX above threshold or macro blackout
    Elevated_Volatility --> Market_Normal : Volatility and breadth normalize
    Elevated_Volatility --> Circuit_Tripped : V3.2 crash drawdown threshold breached

    Circuit_Tripped --> Cooldown_3D : Block new L2 entries and emit L1 alert
    Cooldown_3D --> Market_Normal : Volume stabilization after cooldown

    Market_Normal --> Alert_Candidate : L1 or L2 or Price/SMA signal triggered
    Circuit_Tripped --> Alert_Candidate : Mandatory L1 circuit-breaker alert

    Alert_Candidate --> Dedupe_Lookup : Build key MARKET_DATE_SYMBOL_TYPE_CHANNEL
    Dedupe_Lookup --> Suppressed_Duplicate : Matching dedupe_key exists in alert_ledger
    Dedupe_Lookup --> Dispatch_Channel : New unique alert event

    Dispatch_Channel --> Ledger_Committed : Resend or PushPlus or Discord returns 2xx
    Dispatch_Channel --> Dispatch_Failed : Sanitized transport failure recorded

    Suppressed_Duplicate --> [*]
    Ledger_Committed --> [*]
    Dispatch_Failed --> [*]
```

### 4.6 Evolution Milestones & Dependencies (`flowchart LR`)

```mermaid
flowchart LR
    V33["v3.3.0 (Landed) - Glacier Glass, Multi-Market, Chanlun, Trading Hub & Risk Cage"]
    V34A["v3.4a (Landed) - Drizzle/Supabase, Better Auth, Mastra, R2, Upstash, Resend, Gateway Auth"]
    V35["v3.5.0 (Landed) - OSS Quant Stack, Parquet Lake, 5Y LightGBM + 15D Cycle, Static S/R, 4D Thermometer"]
    V36["v3.6.0 (Landed) - 18 Trade Laws + Brier Calibration, Chanlun Pro, Orderflow Lens"]
    V37["v3.7.0 (Landed) - SMA200 Cash-Parking, 2D Plateau & MC, CNY Multi-FX, Orderflow Ablation, Glacier Dark & SSE/Lease"]
    V38["v3.8.0 (Landed) - Portfolio Correlation/Stress Radar, Pine v6 Two-Way Bridge & Weekly Attribution Digest"]
    V44["v3.9–v4.4.0 (Landed) - Daily Email, 60s Monitor, 12-Stage Validation, Causal Factors, RD-Agent & Live Approval/DEX Safety"]
    V45["v4.5.0 (In Progress) - Desktop Local Workstation & Cloud Quant Service Dual-Runtime Architecture"]

    V33 --> V34A
    V34A --> V35
    V35 --> V36
    V36 --> V37
    V37 --> V38
    V38 --> V44
    V44 --> V45
```

### 4.7 Drizzle + Supabase PostgreSQL Core Cloud Schema (`erDiagram`)

```mermaid
erDiagram
    user {
        string id PK
        string email UK
        string name
        string role
        boolean emailVerified
        timestamp createdAt
    }
    session {
        string id PK
        string userId FK
        string token UK
        timestamp expiresAt
    }
    account {
        string id PK
        string userId FK
        string providerId
        string accountId
    }
    verification {
        string id PK
        string identifier
        string value
        timestamp expiresAt
    }
    app_configs {
        int id PK
        string config_key UK
        jsonb config_json
        timestamp created_at
        timestamp updated_at
    }
    alert_ledger {
        int id PK
        string dedupe_key UK
        string market_date
        string symbol
        string alert_type
        string channel
        string status
        timestamp sent_at
        timestamp created_at
    }
    research_reports {
        int id PK
        string symbol
        string market
        string stance
        float confidence
        jsonb facts_json
        jsonb interpretations_json
        jsonb risks_json
        string r2_object_key
        string created_by
        timestamp created_at
    }
    ml_predictions {
        int id PK
        string symbol
        string model_version
        string horizon
        float up_probability
        float expected_return_low
        float expected_return_high
        timestamp trained_at
    }
    admin_audit_logs {
        int id PK
        string actor_user_id FK
        string actor_email
        string action
        string target
        string status
        timestamp created_at
    }

    user ||--o{ session : "authenticates"
    user ||--o{ account : "links"
    user ||--o{ admin_audit_logs : "records"
```

---

## 5. Red-Team & Second/Third-Order Risk Matrix

| Risk Domain | 1st-Order Failure | 2nd / 3rd-Order Cascading Impact | Architectural Mitigation & Gate |
|---|---|---|---|
| **1. Supabase 500 MB Cap & 7-Day Pause** | Historical bars and JSON snapshots fill 500 MB or free project pauses on inactivity | Better Auth sign-ins, `alert_ledger`, and order writes fail together | Archive multi-year Parquet & ML models to **Cloudflare R2** (10 GB free, \$0 egress); keep only active ledgers in PG; pass `{ prepare: false }` for Transaction Pooler (`:6543`); keep-alive via `quant_worker.yml` |
| **2. Vercel Serverless Timeout** | Running multi-symbol scans, Chanlun sweeps, or LightGBM training inside Next.js API routes | 504 timeouts on Vercel Hobby (10s–60s cap) | Keep Vercel BFF strictly thin (`force-dynamic` auth, Upstash rate limit, zero-buffering SSE `ReadableStream` pass-through, proxy to FastAPI); run heavy quant/ML inside Python FastAPI & GitHub Actions `worker.py` |
| **3. Upstream HTTP 429 & Drift** | Yahoo/Finnhub throttles cloud IP mid-session | Blank quotes, broken scores, false alerts | `v3.3` 4-layer resilience + zero-key institutional fallbacks + Upstash TTL cache + explicit `STALE`/`UNAVAILABLE` honesty |
| **4. Look-Ahead Bias (`v3.5`–`v3.7` ML)** | Future bars or unadjusted splits leak into features/normalization | Inflated backtest Sharpe masks live losses | `BacktestGate` + split guard + strict causal features (`<= t`), purged walk-forward splits (`horizon + 1`), and look-ahead adversarial pytest suite |
| **5. Public Read-Only vs Admin Isolation** | Public visitor hits order execution, broker vault, config write, or burns owner LLM credits | Compromised simulated/broker state or runaway LLM costs | Better Auth RBAC + `/api/qp/*` BFF blocks unauthenticated mutations + `require_admin_service` constant-time secret check + Upstash rate limit & daily LLM cap |
| **6. Zero-Secret CI Gate** | Real API keys, webhook URLs, or personal local paths committed | Credential leak and broken cross-OS builds | Mandatory `scripts/security_scan.py` in `.github/workflows/ci.yml`; server-only secrets never prefixed with `NEXT_PUBLIC_` |
| **7. GPL / AGPL Copyleft Contamination** | Translating or copying code/structure from GPL-3.0 / AGPL-3.0 repos (`chanlun_pine`, `freqtrade`, `Ghostfolio`) | Forces QuantPilot AI to relicense from MIT, breaking permissive downstream usage | Strict clean-room implementation from public theory/specs only; PR review checklist audits zero copied code; permissive benchmark attributions tracked in `NOTICE` |
| **8. Orderflow & FX Provenance Honesty** | Presenting OHLCV-estimated volume delta as true L2 tick data or static fallback FX rates as live quotes | Misleads users into trusting synthetic delta or stale FX | Every orderflow & FX API payload and UI card MUST emit explicit provenance (`TRUE` / `LTF_PROXY` / `BAR_PROXY` and `LIVE` / `CACHED` / `STATIC_FALLBACK` + `SPOT_ASSUMED`), enforced by unit & UI assertions |

---

## 6. Phased Development Roadmap & Cloud Activation Plan

### Milestone Matrix (`v3.3.0` -> `v4.6.0`)

| Version / Phase | Scope & Deliverables | Verification Gate | Status |
|---|---|---|---|
| **`v3.3.0` Core Workbench** | Glacier Glass full-site UI, `lightweight-charts` + `recharts`, US/HK/A-Share/Crypto, OpenBB zero-key feeds, Macro Regime Cage, Options Wall, Chanlun `/trend`, `/research` Evidence & Pre-Mortem, `/trading` Broker Hub + RiskGuard + Bots + FIFO Journal + Shadow Trading | `backend` full `pytest` suite + `frontend` `tsc --noEmit && npm run build` | **✅ Landed** |
| **`v3.4a` Cloud, Gateway Auth & Agent Foundation** | Drizzle + Supabase PG schema, Better Auth (`/login`), Mastra Bull/Bear/Risk/Synthesizer (`/api/mastra/analyze`), Upstash Redis, Cloudflare R2, Resend + `AlertLedger`, `/api/qp/*` BFF + `require_gateway_access`, `worker.py`, `vercel.json`, `quant_worker.yml`, `docker-compose.prod.yml`, `scripts/security_scan.py` | Full `pytest`, `npx tsc --noEmit && npm run build` (standalone), `python scripts/security_scan.py` = 0 hits | **✅ Landed** |
| **`v3.5.0` OSS Quant Stack & 5Y AI Radar** | Integrate `pyarrow`, `duckdb`, `ta`, `quantstats`, `skfolio`, `lightgbm`, `scikit-learn`, `scipy`; R2 `float32` Parquet lake; 5Y `NEXT_OPEN` triple-barrier calibrated LightGBM + 15D KNN-5/FFT spacetime projection (`/predictions`, `BTC` 7×24 mode, `<50ms` spot re-anchor); daily static `S1/S2/R1/R2` VP-POC anchors & 5-state flip; `NQ=F/ES=F` sentinel + pure-equity 4D thermometer | Forensic look-ahead permutation test (`0.0` leakage), pure-equity `0.0` cross-asset contamination test, full CI 3-gate pass (`391` backend tests) | **✅ Landed (`PR #20`)** |
| **`v3.6.0` Trading Desk Discipline, Chanlun Pro & Orderflow Lens** | Delivered in **3 sequential PRs (`PR #22–#24`)**: **PR-A** post-LLM stricter-only deterministic 18-law gate, Brier calibration in `signal_ledger`, Zod Judge + per-role model routing + Pine v6 export; **PR-B** clean-room Chanlun Pro (`practical` default + `strict`/`loose` presets, trend vs consolidation divergence, 0–100 quality score, reference stops, live `1B/2B/3B/1S/3S` pending trigger table & proximity alerts, 150-run random-walk invariants); **PR-C** Orderflow Lens (`TRUE` Binance taker-buy + `LTF_PROXY`/`BAR_PROXY` equity fallback, CVD, Delta Pulse, Leg Delta Profile + Glacier Glass panels) | Law boundary & non-compounding tests, Brier math tests, zero `practical` regression + 150-run random-walk invariants, orderflow zero-lookahead & provenance assertions (`409` backend tests + Playwright dual-viewport QA) | **✅ Landed (`PR #22–#24`)** |
| **`v3.7.0` Cash-Parking, Plateau Stress, CNY Multi-FX & Glacier Dark** | Delivered in **3 sequential PRs (`PR #25–#27`)**: **PR-A** `QQQ/SPY` SMA200 dynamic cash-parking + Top-K satellite rotation, 2D Parameter Robustness Plateau heatmap & vectorized Monte Carlo tail-risk stress; **PR-B** CNY-default (`CNY / USD / HKD` 0ms) multi-currency NAV & zero-residual FX attribution + Purged OOS (`horizon + 1`) `Baseline-24F` vs `Orderflow-28F` ablation; **PR-C** Polar-Midnight Glacier Dark (`html[data-theme="dark"]`, zero purple on dark), `⌘+Shift+H` Zen Amount Privacy Masking, Serverless-safe SSE quote stream & Distributed Worker Lease Lock | Plateau vs spike synthetic verification, exact zero-residual FX identity, purged OOS ablation gate, SSE + worker lease contention tests (`420` backend tests + Dual-Theme Playwright QA) | **✅ Landed (`PR #25–#27`)** |
| **`v3.8.0` Portfolio Risk Radar, Pine Two-Way Bridge & Weekly Digest** | Delivered in **3 sequential PRs (`PR #28–#30`)**: **PR-A** `Ledoit-Wolf` shrunk correlation heatmap, $N_{\text{eff}}$, 4 multi-FX tail stress scenarios, `skfolio` HRP/Min-CVaR rebalance deltas & Mastra portfolio advisor; **PR-B** two-way Pine v6 exporter + `hmac.compare_digest` webhook receiver, cross-market ticker normalization, 3-Gate cascade & mandatory `PENDING_CONFIRM` human review; **PR-C** ISO-week 5-section attribution digest, GFM table renderer, Saturday `09:00 BJT` lease-guarded cron & `AlertLedger` multi-channel push | PSD correlation & zero-residual FX shock tests, webhook `401/503` + zero-auto-fill tests, ISO-week push dedupe & lease contention tests (`426` backend tests + Dual-Theme Playwright QA) | **✅ Landed (`PR #28–#30`)** |
| **`v3.9.0` Phase 1 · Automated Multi-Market Daily Research Email** | Real **Resend + SMTP** dual-provider email delivery (`email_providers.py`, honest `NOT_CONFIGURED`), `exchange_calendars` holiday/weekend awareness (`market_calendar.py`, zero stale quote repackaging + 24/7 crypto), 10-section structured Chinese report (`daily_report.py`, mandatory 5-field provenance, 0–5 evidence-only focus picks), 640px mobile-friendly Glacier HTML email (`report_email.py`), `DailyReportDelivery` idempotent audit ledger + stale-`PENDING` reclaim + transient retry + failed-resend + 08:00 BJT APScheduler due-job & GitHub Actions fallback (`report_delivery.py`, `api/reports.py`, `DailyReportCenter.tsx`, `DailyReportSettingsCard.tsx`) | Calendar holiday/fallback tests, Resend & SMTP mock wire tests, idempotency/retry/stale-reclaim/RBAC tests (`437` backend tests), Playwright Light/Dark/Mobile QA + **Real Resend inbox delivery verified** | **✅ Landed (`PR #31`)** |
| **`v4.0.0` Phase 2 · Independent Real-Time Monitor & Unified Notifications** | Standalone `worker.py --mode monitor` & dedicated `docker-compose.prod.yml` `monitor` service decoupled from cache TTL (`60s` poll vs `15m` cache, ≤60s confirm→handoff SLA with persisted latency metrics), unified `SignalEvent` L1/L2/L3 episode lifecycle (identical active events deduped; escalations, invalidations & same-day re-triggers never suppressed), single commit-before-send `NotificationDelivery` outbox across Email (Resend/SMTP) / PushPlus / Telegram / Bark / Discord / Webhook, full TradePlan-enriched formal alert payloads, `/api/monitor/*` admin endpoints, `RealtimeMonitorPanel.tsx` & `SystemReliabilityCard.tsx` | Episode lifecycle (dedupe/invalidation/re-trigger/escalation), formal payload completeness, dynamic category prefixes, STALE-quote L2 suppression, degraded self-alert, RBAC & secret-redaction tests (`444` backend tests), Playwright Light/Dark/Mobile QA + **Real Resend monitor verification** | **✅ Landed (`PR #32`)** |
| **`v4.1.0` Milestone M1 · Non-Bypassable 12-Stage Credible Strategy Validation & Governance** | Causal indicator & data hygiene fixes (`strategy_lab/indicators.py`, `is_closed` bar tags, cross-timezone PIT macro alignment, OOS Platt calibration, replay future-bookmark isolation), unified `NEXT_OPEN` real-market execution & cost engine (`backtest/execution_model.py`: CN `T+1` / `±10%/±20%/±30%/±5%` limits / `volume==0` suspension / STAR 200-lot / stamp duty, HK lots & two-way stamp duty, US/Crypto impact slippage & 5% bar-volume cap), immutable `StrategyVersion` + append-only `StrategyExperiment` ledger (`405` on `DELETE`), 12-stage verifier (`strategy_lab/verifier.py`: prefix-truncation 0-flip audit, Sealed Holdout contamination lock, Purged WFO, blind IS plateau, smoothed regime split, `1x/2x/3x` friction stress, Politis-Romano stationary bootstrap, Bailey-López de Prado `DSR` + `skfolio CPCV PBO`, Shadow `>=14d + >=10 trades`, Human `APPROVED_LIVE`), `FORMAL` vs `RESEARCH_CANDIDATE` signal separation, `PAUSED_DRIFT` auto-pause, Daily Email 6-part governance, and `/strategy` Research Center UI (`StrategyResearchCenterPanel.tsx`) | Leaky-strategy prefix-truncation detection + 0-flip production audit, CN T+1/limit/lot execution tests, DSR monotonic trial penalty + CPCV PBO + stationary bootstrap tests, 12-stage holdout lock & live bot admission gate tests, append-only `405` & 6-part email governance tests (`450` backend tests + Dual-Theme Playwright QA) | **✅ Landed (`PR #33`)** |
| **`v4.2.0` Milestone M2 · Unified Causal Factor Library & 8 Core Strategy Families** | Clean-room Kakushadze (2015) Alpha101 subset + Qlib-style PIT `ts_*/cs_*` operators (`strategy_lab/factors.py` with `NEXT_OPEN` `IC / RankIC / ICIR / HAC t-stat`, cost-adjusted quantile spread, cross-sectional panel IC & prefix-truncation `0`-leakage proof), unifying all **8 priority strategy families** (`13` strategies in `backtest/strategies.py`: Trend/Momentum `tsmom_vol_target`, Multi-Factor Rotation `multi_factor_alpha_rotation`, ETF Dual-Momentum Allocation, BB-Keltner Squeeze Breakout, Mean-Reversion Multi-TF Confluence, Chanlun `practical/strict/loose`, PIT `PEAD`, and Spot-First `0x` Crypto Funding/Liquidity), Stage-1 `STAGE_1_MARKET_NOT_APPLICABLE` isolation, 8-family 12-stage Arena (`strategy_lab/family_arena.py`), `/api/strategy-lab/{factors,factors/evaluate,families,arena/run}`, and `/strategy` UI sub-view | Prefix-truncation `0`-leakage across all 12 factors & 13 strategies, flat cross-section safety, 2D plateaus, RBAC & cross-market 8-family arena (`454` backend tests + Dual-Theme/Mobile Playwright QA) | **✅ Landed (`PR #34`)** |
| **`v4.3.0` Milestone M3 · Controlled RD-Agent Automated Strategy Discovery Loop** | Safe AST-whitelisted causal sandbox (`strategy_lab/ast_sandbox.py`, zero `exec/eval`/Docker, positive `[1, 120]` lookback windows, zero attribute access/imports), controlled RD-Agent hypothesis loop (`strategy_lab/rd_loop.py`: deterministic regime-aware + optional LLM proposer -> dev-only Purged WFO / `skfolio CPCV` PBO / 2x stress -> 1-shot Sealed Holdout Vault budget lock `<= 1`), immutable threshold tamper-blocking (`400 THRESHOLD_TAMPERING_BLOCKED`), append-only `rd_research_sessions` & `rd_hypotheses` tables (`405` on `DELETE`), hard live-capital prohibition (`can_trade_live=False`), Daily Email Section 9 summary, `worker.py --mode rd-discover` & `/strategy` RD-Agent UI tab | AST escape & negative-lag rejection, 0-flip causality across all built-in hypotheses, threshold tamper `400`, 1-shot holdout budget clamping, mandatory failed-trial archiving & `405` delete tests (`458` backend tests + Dual-Theme/Mobile Playwright QA) | **✅ Landed (`PR #35`)** |
| **`v4.4.0` Full-Site UX Reliability & Milestone M4 · Per-Strategy Live Authorization, OMS Partial-Fill Reconcile & On-Chain Spot DEX Risk** | All 29 full-site UX & data reliability upgrades (`P0-01..P3-02`: public visitor zero-403 RBAC isolation, single primary nav, 4-mode `Light/Dark × Glass/Crisp` WCAG AA contrast & zero white-box glare, `exchange_calendars` holiday/early-close/lunch/crypto clocks, dividend-yield & negative-PB hygiene, multi-market/theme screener + near-misses, entity news relevance, 3-min research executive summary, Chanlun `3S` stop above `ZD` + `NEXT_OPEN` event study, non-overlapping `KNN-5` + ML quality gate, visitor trial isolation, 7-state email `delivery_stage` & `DATA_OUTAGE` honesty) + **Milestone M4**: `StrategyApproval` per-strategy/account/symbol/capital/expiry live authorization (auto-revoked on retirement/drift), monotonic `PARTIALLY_FILLED` OMS reconciliation + `StrategyPosition` attribution isolation + idempotent double-confirm, and `(chain, contract_address)` `OnchainAsset` registry + `1.0x` spot-only 6-pillar DEX pre-trade risk check (`UNSIGNED_INTENT_ONLY`, zero private key handling) | Per-strategy live approval scope/revocation, monotonic partial-fill & `StrategyPosition` isolation, composite `(chain, contract_address)` & 6-pillar DEX risk, `T01–T26` contracts (`471` backend tests + Visitor/Admin × 4-Theme × 5-Viewport Playwright QA) | **✅ Landed (`PR #36–#37`)** |
| **`v4.5.0` Desktop Local Research Workstation & Cloud Quant Service (`M1–M7`)** | **M1** Runtime split (`local_research` vs `cloud`), OS `QUANTPILOT_USER_DATA_DIR`, loopback `X-QuantPilot-Local-Token` + `Origin` guard, `local_owner` isolation, setting scopes, PIT `disclosed_at_utc`/`available_at_utc`, WAL SQLite backup/restore & OpenAPI 3.1 → TS codegen; **M2** 18-field `BarIdentity`, `4h/240m`, partitioned `float64` Parquet + SQLite manifest + DuckDB pushdown (`-51.3%` P95), `USER_IMPORTED` CSV/Parquet, async `/api/jobs` & `Polars` (`38.3×` on 1,000 symbols, `max_diff=0.0`) / `E05` (`4.8×` grid) acceleration; **M3** `/api/sync` (`409` diff + 15-field `ExperimentManifest` re-verify), 12-Bar Direction Scorecard, SELL ADV partial fills + `ambiguous_bars_count` & standardized `ModelCard` weak-edge block; **M4** durable `BackgroundJobRun` leases, stable `Idempotency-Key` + Resend query-before-retry, 9-subsystem `subsystems_v2` + OTel `X-Request-Id/X-Trace-Id` + redacted diagnostics export & `UNKNOWN_OUTCOME` freeze / `ExecutionFill` dedupe OMS; **M5** Electron sandbox shell + PyInstaller `one-dir` spec + cross-OS packaging CI; **M6** `TanStack Query`/`Virtual`, `2,000/10,000`-bar incremental MTF charts, Replay order lock, Scorecard/Jobs/Sync UI, Vitest & Playwright; **M7** `requirements.lock`, CycloneDX SBOM, migration restore drill, Hypothesis, full `A01–A48` matrix ([V45_ACCEPTANCE_MATRIX_A01_A48.md](./V45_ACCEPTANCE_MATRIX_A01_A48.md)) | OpenAPI zero-drift (`185` ops / `190` schemas), full unit + `269+` opaque-box E2E (`A01–A48`), Hypothesis, Vitest, Playwright & cross-OS packaging CI (`physical macOS/Win native runs marked pending`) | **✅ Landed (`PR #40`)** |
| **`v4.6.0` Market Intelligence Center, Plain-Language UX & 708-Stock Watchlist (`PR #41–#43`)** | Multi-horizon (`1d/5d/20d/60d`) theme rotation & breadth + 60% coverage guard + watchlist overlap warning; same-slot intraday RVOL & observation-only anomaly radar (`OBSERVATION`, `is_formal_signal=False`); SEC EDGAR filings + Form 4 open-market (`P`) vs grant/option/tax (`A/M/F`) & `10b5-1` split + AI/Memory/Power KPIs; syndicate news clustering & entity disambiguation + FINRA short interest / daily short volume / lagged ATS split + data-source honesty catalog; 3 isolated 0-leakage intelligence candidate factors; 6-part 3-min plain-Chinese daily brief; public cloud market-intelligence access (`PR #42`); built-in **708-symbol / 19-group** Longbridge multi-market catalog (`default_watchlist_catalog.json`) with deferred on-demand batch quotes, collapsible groups, search/pagination & 1-click legacy DB merge (`POST /api/workbench/watchlist/import-catalog`, `PR #43`) | OpenAPI zero-drift (`194` ops / `199` schemas), `A49–A78` verification suite, 12/12 desktop + `390px` mobile Playwright E2E, macOS/Windows/Linux desktop packaging CI | **✅ Landed (`PR #41–#43`)** |

---

### 6.1 Next-Step Development Plan (`v4.7` Human-First Watchlist Linkage & Workflow Polish)

| Priority | Track | Concrete Deliverables | User Value |
|---|---|---|---|
| **P0** | **1. 708-Stock & 19-Group Cross-Page Linkage** | (a) Top `Navbar` fuzzy autocomplete across all 708 watchlist tickers, Chinese/English names & groups; (b) `/screener`, `/trend` & Anomaly Radar group selector to scan any of the 19 Longbridge groups on demand (routing >30 symbols to `/api/jobs` with live progress); (c) Drag-and-drop `.xlsx / .csv` Longbridge watchlist importer in UI with plain-Chinese diff preview (added / kept / skipped options or unsupported exchanges) | Turns the 708-stock catalog from a Home-only list into a unified research universe across every page |
| **P1** | **2. Plain-Language Summary Pass on `/strategy` & `/predictions`** | Add top-of-card traffic-light plain-Chinese verdicts ("扣掉手续费和滑点后是否依然稳健 / 是否疑似调参过拟合") above technical metrics (`DSR`, `CPCV PBO`, `Moore Plateau`, `Platt Brier`, `Purged Embargo`), keeping rigorous numbers expandable underneath + 1-click group buy-and-hold vs strategy drawdown comparison | Makes advanced validation pages immediately understandable to non-engineers |
| **P1** | **3. Focused Group Briefs, Optional Longbridge Read-Only Sync & CD Polish** | (a) Let Daily Morning Email & 60s Monitor subscribe to selected priority groups (e.g. `00｜核心投资池` + `00B｜近期交易机会` + holdings); (b) Guided read-only Longbridge OpenAPI setup in `/settings` to sync real holdings/cost basis & live HK/US quotes while keeping live order lock ON by default; (c) Graceful preflight notice in `deploy_vercel.sh` / CI when `VERCEL_TOKEN` lacks team access | Connects daily routine & user's actual broker workflow without noise or red CI badges |
| **P2** | **4. Native Desktop Hardware Sign-Off & HK/CN Filing Timeline** | (a) Physical Apple Silicon macOS & Windows 11 cold-start, offline Parquet replay, and auto-backup verification + first-launch unsigned-app guide; (b) Public HKEX / CNINFO earnings-date, dividend & guidance timeline cards alongside existing official links | Closes the remaining hardware verification item honestly and deepens HK/A-share fundamental context |

---

### Immediate Go-Live Checklist (`v3.4b` Cloud Activation)

1. **Supabase PG**: Create free project, put Transaction Pooler (`:6543`) in `DATABASE_URL` and Direct (`:5432`) in `DIRECT_DATABASE_URL`, then run `cd frontend && npx drizzle-kit push`.
2. **Auth & Secrets**: Set `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `ADMIN_EMAIL`, and matching `INTERNAL_SERVICE_SECRET` on both Vercel and the Python backend host.
3. **Free Cloud Add-ons**: Configure `UPSTASH_REDIS_REST_URL` / `TOKEN`, Cloudflare `R2_*`, `RESEND_API_KEY` + `ALERT_EMAIL_FROM` / `TO` (plus optional `PUSHPLUS_TOKEN` / `DISCORD_WEBHOOK_URL`), `FINNHUB_API_KEY`, and `LLM_API_KEY`.
4. **Deploy**:
   - **Zero-Cost Cloud**: Import the repo in Vercel with root directory `frontend` (`frontend/vercel.json`), host `backend/` on a free/low-cost Python runtime, and enable `.github/workflows/quant_worker.yml` with Repository Secrets.
   - **2C4G VPS Self-Host**: Run `bash deploy/setup_vps.sh` then `docker compose -f docker-compose.prod.yml up -d`.

---

## 7. 2026-12-09 商业产品对标整改现状（本地阶段验收）

商业证据、公开操作边界、价格快照和闭源产品不可推断部分见
[`01A_商业产品对标证据.md`](./audit/01A_商业产品对标证据.md)。本路线图只记录工程决策，不把官网宣传
当成 QuantPilot 已实现能力。

| 对标方向 | 复用的真实机制 | QuantPilot 当前落地 | 独立验证 | 维持成本与必要性 |
|---|---|---|---|---|
| QuantConnect | LEAN 的股票池→信号→组合→风险→成交→绩效分层与统一目标对象 | 已有统一契约和组合回测/模拟路径；公开计算路由转向 Python 后端；目标权重构造入口统一 | 同输入跨入口测试、NEXT_OPEN/成本/账本复算、15 条 Worker 路由测试 | 中；必要。暂不引入 C# LEAN 运行时 |
| TradingView | 图表 UI 与 Datafeed 分层、标的/周期上下文、服务端提醒 | 现有 `lightweight-charts` 统一多周期与信号标记；服务端订阅记录成功/失败/下一运行；不替换商业图表库 | 真实行情契约、同一 bar 跨页对照、提醒到期/失败/重复触发注入 | 中；必要。当前不购买 Charting Library |
| TrendSpider | 保存规则一次，扫描、图表、回测、提醒复用 | 内置信号四处同源；保存 DSL 条件规则可创建订阅并在图表显示已记录触发 | 同 fixture 同日期断言、AST 白名单、闭合 bar 幂等 | 中；必要。不复制数百标的盘中容量档位 |
| Koyfin | 统一证券上下文、PIT 财务/估值、行业比较和证据驱动研究 | 证券身份、证据锚点、PIT 基础和确定性研究已存在；完整同行组/历史分位仍缺 | canonical ID 冲突、时间旅行、缺字段不补 0、报告事实人工复核 | 中高；证券上下文与 PIT 必要，大规模付费数据库当前不必要 |
| Composer | 自然语言生成可审查条件，再回测与运行 | AI 只生成 AST DSL；规则必须编译、回测并进入虚拟盘，真实资金关闭 | 固定提示集、非法 AST、LLM 失败回退、规则 hash 与页面快照 | 中高；简化首次成功必要，AI 直接下单不采用 |
| AI Hedge Fund | 分开记录研究判断、风控调整与成交 | 已有研报证据、独立风控和模拟账本，缺少从原始判断到最终调整的逐笔对照 | 给出与风控冲突的 AI 建议，复核调整理由及账本 | 中；保留决策依据必要，扩充模型数量暂缓 |
| yg_quant | 因子有效性、样本外、组合优化和归因 | 已有 IC/ICIR、WFA、盲测、因子因果检查与独立复算；新评分门禁更严格 | 前缀不变性、样本外/保留区、独立归因重算 | 中；必要。只增有验证口径的指标 |
| VeighNa | 统一事件、账本、订单状态与独立风控 | 回测/虚拟账本、OrderIntent、RiskGuard 和订单归属已分层；真实交易禁用 | 独立账本复算、部分成交/未知结果/风控拒绝、`TRADING_LIVE_ENABLED=false` | 中；必要。暂不引入 VeighNa 重型事件运行时 |
| QuantDinger | 全云端工作台与策略操作闭环 | 保留 Cloudflare/Railway/Neon；策略、信号、个股、模拟盘页面围绕真实任务整合 | Playwright 四宽度/深浅主题、隔离库端到端、生产构建和视觉门禁 | 低至中；必要。不新增服务集群 |
| 现有基础设施 | Cloudflare 边缘、Railway API、Neon PostgreSQL | 生产计算失败关闭；不新增付费资源或权限；旧边缘引擎仍保留供显式回滚 | 配置矛盾/后端不可达测试、健康检查、部署后 15 条代表性请求 | 低；当前负载下优于引入企业级中间件 |
| 全站页面 | 真实任务完成率、操作效率、数据准确性和长期价值 | 七个一级页面沿用布局合同；本轮重点四页 32 个组合实际截图，历史记录覆盖其余主要子页 | 正常/空/错误/长文本、权限、无溢出、真实接口、深浅主题 | 中；必要，不能用功能数量替代逐任务验收 |

### 7.1 当前架构状态

- 生产 Worker 代码要求 15 条公开计算路由走 Python 后端；失败不会隐式回落。旧
  `cloudflare-quant-engine.mjs` 尚未物理删除，线上 Worker 也尚未切换。
- 图表、扫描、回测和提醒共享信号规则与闭合 K 线语义；DSL 图表深链只显示已发生的订阅记录，
  不把尚未触发的历史日期补画成提醒。
- 组合目标预览支持完整约束；历史回测与模拟运行共同接入“单标的上限＋超限留现金”。其余约束
  存在时接口明确返回差异，文档和 UI 不得宣称全部一致。
- 真实资金交易继续关闭。本轮没有新增付费资源、删除生产数据、停服、修改权限、创建/轮换密钥
  或部署。

### 7.2 下一阶段计划 · 单域名全开放主站与跨日个人研究闭环

本阶段的单域名全开放架构、防刷限流、安全修复、`apple-design-skill` 设计准绳、发布恢复与 `AC-00`–`AC-26` 验收台账见 [下一阶段完善计划完整工程规格书](NEXT_IMPROVEMENT_PLAN.md)。

先服务已有自选池、每周多次复盘的个人投资者。首条验收任务是用户用一句话创建规则，确认条件并回测，
开通模拟跟踪和提醒，次日打开首页看到新入选、退出和数据缺失，点击任一变化能查到当时的图表、证据和模拟账本。
目标人群、排期和下文的数字均为规划假设。按一个小组估算四轮约 6 周，按验收结果调整，线上观察期单列。

#### 为什么先做这条任务

| 证据 | 对产品的决定 |
|---|---|
| 产品文档可核实 TradingView 保存提醒创建时的脚本、参数、标的和周期，TrendSpider 可在扫描、测试和提醒间复用条件模板。[TradingView](https://www.tradingview.com/pine-script-docs/concepts/alerts/) · [TrendSpider](https://help.trendspider.com/kb/scanner/market-scanner-faq-markdown-html) | 规则可复用，每次运行绑定明确版本，编辑和升级分开。 |
| Koyfin 公开方案按财务历史深度分档，有用户提出每次重扫后只看新增与退出。[方案对照](https://www.koyfin.com/pricing/plans-comparison/) · [需求原帖](https://koyfin.canny.io/feature-requests/p/screener-alerts-new-entrants-exits) | 先验证变化摘要能否减少重复筛选，再验证更长历史、更多持续监控是否值得付费。 |
| QuantConnect 用户报告同一策略的历史与运行选股不同，并质疑财务数据到达时点。原因及发生比例待证。[用户原帖](https://www.quantconnect.com/forum/discussion/19788/fundamentaluniverseselectionmodel-backtest-differs-from-live-trading/) | 把当日股票池、公告可用时间、调仓时点一起纳入复核。 |

以上用户反馈仅作个案。源码版本与实验见[四个开源项目审计](./audit/01_参考项目分析.md)，LEAN 调用链、产品操作范围、定价与厂商宣传见[商业对标证据](./audit/01A_商业产品对标证据.md)。
首周用同一任务复查可访问的公开产品操作，记录步骤、限制和失败状态。登录后流程缺少实测时保留待验标记。

#### 四轮交付与通过条件

**第一轮 · 第 1–2 周，先让一条规则可复现（最高优先级）**

当前策略页试算取 40 只，定时提醒默认 40 只，同步组合回测上限 35 只，后台组合回测上限 120 只，
模拟部署按股票池取数时上限 45 只。普通选股雷达另有全池后台任务。条件试算取一年日线，提醒取六个月行情。
模拟部署读取冻结版本，条件提醒读取可编辑策略源。图表从全局最近 40 条触发中筛选，条件规则时间只保留日期。
这些是代码核对结果，实际影响范围待复现。[试算](../frontend/src/features/strategy/DslRuleBuilderPanel.tsx) · [组合回测](../backend/engine/portfolio_runner.py) · [后台任务](../backend/jobs/runner.py) · [提醒](../backend/engine/signals/alert_subscriptions.py) · [模拟部署](../backend/engine/deployments/deployment_runner.py) · [时间处理](../backend/engine/strategy_dsl_snapshot.py) · [图表](../frontend/src/features/stock/StockChartCard.tsx)

**实施进展（2026-12-09，第一轮第一批）**：已新增统一范围契约
[universe_scope.py](../backend/engine/universe_scope.py)，DSL 规则以 `scope_mode` / `scope_limit` 声明范围并计入
`code_hash`，股票池引用、基准和自定义标的也参与规则身份；试算、同步回测、后台回测、条件提醒、模拟运行
统一按声明范围取数并使用 200 只产品能力上限，已保存策略优先于请求里的旧 `max_symbols`，超出能力上限返回
`SCOPE_LIMIT_EXCEEDED` 而不是静默截断，结果附带请求数、去重数、实际计算数、缺行情数、限额排除数与成分哈希。
条件提醒已冻结策略源码、代码哈希与范围，历史订阅标记 `LEGACY_LIVE_SOURCE` 且可显式升级；新增按订阅、标的、
日期范围分页查询触发记录的接口，图表分页读取当前图区全部触发并披露防御上限；`bar_label` 保留完整闭合时间，
日线、周线和小时线标记按真实 K 线周期归并；主动升级提醒会同时更新源码、股票池和范围；试算与提醒都返回
`OK / PARTIAL_DATA / NO_DATA` 三态覆盖，页面区分真实零命中与缺数据。200 / 201 只边界、
缺行情、预热不足与小时线时间精度均已有自动化用例；真实历史成分归档、复权与数据截止时间的逐日留档、
真实用户任务完成率复测仍待下一批完成。

1. 首批先录制失败用例。分别让第 36、41、46 只成为唯一命中，另测第 121 只超限。走真实股票池解析入口，核对请求、去重、实际计算、缺失、限额排除数量。能分批就汇总后统一排名，能力不足时明确范围并阻止以全池名义继续。对缺行情、预热不足和真实零命中分别验收。
2. 复用现有策略版本、股票池解析和指标计算。固定规则、参数、周期、复权方式与数据截止时间，逐次保留当日成分。历史成分缺失时标明固定样本及偏差。订阅 A 后编辑 B，旧提醒按 A 运行，主动升级后才用 B。既有订阅保留可核实的历史，缺版本的记录标明未知。
3. 同一调仓日、同一批已收盘数据下，比较扫描、回测决策、模拟决策和提醒的入选名单与排名。图表按订阅、标的、周期和日期范围读取实际触发。用同日两根小时线、重复调度和新增 41 条无关记录复验，要求原两次触发各有一条且能定位。另验次日开盘成交时间。

**第二轮 · 第 3 周，统一仓位和模拟账本（最高优先级）**

复用[组合目标](../backend/quant_core/portfolio.py)、[成交模型](../backend/backtest/execution_model.py)和[模拟回放](../backend/engine/deployments/deployment_runner.py)。
在已统一的单票上限、超限留现金之上，先接现金缓冲与换手限制，复查防御资产和紧急退出优先级，再在成交层统一最小交易额和整手。分别展示目标、实际成交与差额原因。

通过条件为同一初始账户和行情逐日回放，目标权重、订单状态、现金、持仓、费用和净值均能独立对账，金额按币种精度核对，无法解释的差异为零。覆盖停牌、部分成交、撤单、重复事件、风控拒绝和急停。AI 建议与风控冲突时以确定性限制为准，真实资金交易保持关闭。

**第三轮 · 第 4 周，让大池可恢复、变化可追踪（高优先级）**

721 只股票两次完整扫描分别用时 374.46 秒和 413.96 秒，成功 720 和 719 只。[实测记录](./audit/06_第一阶段交付与验收.md#244-选股全池后台扫描与性能口径)

复用[任务管理](../backend/jobs/runner.py)与[逐项重试](../backend/services/universe_scan.py)。同账户同一请求复用进行中的任务，返回页面恢复进度。上次完成结果带日期，新任务完成后再替换。只重算数据、成分或规则有变的部分，重新做全局排名。规则换版后建立新基准，缺行情单列为待核实。

通过条件为切池、刷新、离开重开、取消和重试均无重复任务或跨账户结果。固定输入下增量与全量逐项相同。分别测 21 只与 721 只，冷启动、已预热和增量各记录至少 5 次的中位数、最慢值、请求量和失败数。建议已有结果在 3 秒内可读，10% 标的更新时增量中位耗时低于同环境全量的一半。完整重算耗时另报。

**第四轮 · 第 5–6 周，验收研究质量与复访体验（高优先级）**

- 先选现有数据覆盖足够的一个行业，给出可比公司、财年、币种、披露日、估值历史和样本数。复用[研究证据](../backend/research/service.py)，逐条核对事实来源、推断和失效条件。缺历史数据保留空值。
- 固定因子、基准、成本与样本外区间，比较优化组合和等权组合。用未来数据截断测试排查前视，独立复算收益归因并披露剩余差额。保留样本不足和表现退化的结果。
- 首页看变化，选股页恢复扫描，个股页定位证据，策略页修改并验证规则，信号页复查触发及投递，模拟页对账，设置页诊断失败。逐项盘点子页、旧入口跳转、登录返回及隐私和条款入口。每项记录完成数/尝试数、耗时、步骤、重复输入和数据差异。覆盖正常、空、异常和权限受限状态，按[布局合同](./design/approved/布局合同.md)核对四种视口和深浅主题，结果写入[实施记录](./design/approved/实施记录.md)。

#### 判断是否值得扩大投入

第一周先测原流程，第四轮用同样任务复测。建议邀请 8 位目标用户独立操作，至少 7 位能完成首次建规则、回测和模拟跟踪，至少 7 位能在次日 1 分钟内找到一项变化并解释原因。分开记录真实用户与自动化结果。小样本用于发现障碍，留存和付费按实际参与人数另报。

沿用 Cloudflare、Railway、Neon。每轮记录每百只标的行情请求量、计算时间、数据库写入量，按[发布核验手册](./audit/12_发布与线上核验手册.md)完成隔离验证。获准发布后核对线上版本、行情新鲜度、任务恢复与提醒生成、服务商接收、实际送达。沿用现有资源与权限，新增费用、生产数据删除、停服、权限或密钥调整、真实交易均需另行批准。

上线后按首次成功保存规则的用户分组，观察第 7 天和第 30 天回访并复用该规则的人数占比，分母仅含已满对应观察期的用户。分别测试更多定时监控与更深历史研究的明确报价，分列查看、选择、实际支付与取消。若复访低，先追查任务中断位置。若复用稳定且用户反复触及容量限制，再评估扩容成本和收费方案。
