# QuantPilot AI — Architecture & Evolution Roadmap (`v4.6.0` Market Intelligence & Human-First UX · built on `v4.5.0`)

> **Document Status**: Architecture Blueprint, Benchmark Matrix & Market Intelligence Delivery Roadmap
> **Baseline Reference**: **QuantPilot AI v4.6.0** (`v4.5.0` Desktop Local Research Workstation & Cloud Quant Service merged at `62774cf` + `v4.6.0` Market Intelligence, Plain-Language UX & multi-market watchlist support `PR #41–#43`)
> **Verified Snapshot**: **13** frontend pages · **4** Next.js server/gateway routes · **22** backend packages · **275** OpenAPI 3.1 operations / **272** schemas (`0` drift) · **32** public sample watchlist symbols across **6** groups; private watchlists require authorized import · **269+** `v4.5.0` opaque-box E2E tests (`A01–A48`) + **`v4.6.0`** Market Intelligence verification suite (`A49–A78`)
> **Honesty Rule**: Automated Linux offline/contract/E2E tests, OpenAPI zero-drift checks, frontend builds/Vitest/Playwright, and `E01–E05` Linux benchmarks are verified; physical Apple Silicon macOS & Windows 11 native desktop runs and unlicensed paid feeds (OPRA live options, SIP tick orderflow, real-time dark pool, commercial analyst consensus) remain transparently marked in [V46_MARKET_INTELLIGENCE_DELIVERY.md](./V46_MARKET_INTELLIGENCE_DELIVERY.md) and [V45_ACCEPTANCE_MATRIX_A01_A48.md](./V45_ACCEPTANCE_MATRIX_A01_A48.md).

---

## Current Direction: Local First

Run the existing Next.js and FastAPI services on the same machine. The standard personal profile stores research, jobs, reports and paper-trading records in SQLite outside the checkout. Keep hosted integrations as optional profiles. Use self-managed infrastructure if measured workloads or multi-user access require it. The hosted service diagrams and quota tables below describe the previous topology, not the normal startup path. See [local operation](LOCAL_OPERATION.md) and [optional server deployment](DEPLOYMENT.md).

The active delivery order and acceptance gates are frozen in the [54-item plan](qp54/README.md). M4 Docker, persistent PostgreSQL, continuous scheduling, data authorization, natural-cycle evidence and long-running performance remain open until their own evidence exists.

## 1. Where QuantPilot AI Stands Today (`v4.5.0` Merged · `v4.6.0` Market Intelligence & Human-First UX)

### Core Workbench & Risk Defense (`v3.3.0`)

- **Glacier Light & Glacier Dark Financial Workbench**: Dual-theme frosted-glass design system (Glacier Light `#2486EC` / `#EAF3FC` + Polar-Midnight Glacier Dark `#389BFF` / `#08111E`, zero purple on dark, documented screenshots under [docs/screenshots](./screenshots)) spanning Dashboard (`/`), AI 5Y Predictions (`/predictions`), AI Research & Pre-Mortem (`/research`), Chanlun K-Line Trend & Replay (`/trend`), Stock Detail + Static S/R + Orderflow Lens + Options Wall (`/stock/[symbol]`), Multi-Factor Screener (`/screener`), Strategy Validation Lab (`/strategy`), Signals & Brier Ledger (`/signals`), Trading & Laws Risk Hub (`/trading`), and System Settings (`/settings`).
- **Institutional Charts & Multi-Market Coverage**: `TradingView Lightweight Charts` + `Recharts` covering US equities/ETFs, Hong Kong (`0700.HK`), China A-Shares (`600519.SH`), and crypto spot (`BTC-USDT`), with policy-backed authorization metadata for Yahoo, Tencent, CBOE, Nasdaq, SEC EDGAR, Fed H.15 / NY Fed SOFR, Stooq, Binance and OKX paths; configured transport or zero-key access is not presented as production/display authorization, and optional `Finnhub` / `FRED` keys remain separately gated.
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
| **`OpenBB` & `TauricResearch/TradingAgents`** | AGPL / Apache-2.0 | Provider adapters for `SEC EDGAR`, `Nasdaq`, `CBOE`, `Fed H.15`, `Stooq` with quality provenance and explicit data-authorization status; role-based adversarial debate (`Bull`, `Bear`, `Risk`, `Synthesizer`) | Heavy serverless footprint; unbounded multi-turn LLM token burn or unconfirmed live orders; conflating connectivity with display rights | **Landed (`v3.2–v3.4a`)** in `openbb_providers.py` & `frontend/src/mastra/` |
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

    subgraph Providers["Multi-Market Adaptor Paths (Authorization-Gated)"]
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
| **3. Upstream HTTP 429 & Drift** | Yahoo/Finnhub throttles cloud IP mid-session | Blank quotes, broken scores, false alerts | `v3.3` 4-layer resilience + policy-gated provider fallbacks + Upstash TTL cache + explicit `STALE`/`UNAVAILABLE` honesty |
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
| **`v3.3.0` Core Workbench** | Glacier Glass full-site UI, `lightweight-charts` + `recharts`, US/HK/A-Share/Crypto, OpenBB adapters with per-capability policy gates, Macro Regime Cage, Options Wall, Chanlun `/trend`, `/research` Evidence & Pre-Mortem, `/trading` Broker Hub + RiskGuard + Bots + FIFO Journal + Shadow Trading | `backend` full `pytest` suite + `frontend` `tsc --noEmit && npm run build` | **✅ Landed** |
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
| **`v4.6.0` Market Intelligence Center, Plain-Language UX & Multi-Market Watchlist (`PR #41–#43`)** | Multi-horizon (`1d/5d/20d/60d`) theme rotation & breadth + 60% coverage guard + watchlist overlap warning; same-slot intraday RVOL & observation-only anomaly radar (`OBSERVATION`, `is_formal_signal=False`); SEC EDGAR filings + Form 4 open-market (`P`) vs grant/option/tax (`A/M/F`) & `10b5-1` split + AI/Memory/Power KPIs; syndicate news clustering & entity disambiguation + FINRA short interest / daily short volume / lagged ATS split + data-source honesty catalog; 3 isolated 0-leakage intelligence candidate factors; 6-part 3-min plain-Chinese daily brief; public cloud market-intelligence access (`PR #42`); authorized private watchlist import with collapsible groups, search/pagination & 1-click legacy DB merge (`POST /api/workbench/watchlist/import-catalog`, `PR #43`). The historical private 708-symbol / 19-group catalog was removed from the public repository; the public fixture now contains **32 symbols / 6 groups**. | OpenAPI zero-drift, `A49–A78` verification suite, 12/12 desktop + `390px` mobile Playwright E2E, macOS/Windows/Linux desktop packaging CI | **✅ Landed (`PR #41–#43`)** |

---

### 6.1 Next-Step Development Plan (`v4.7` Human-First Watchlist Linkage & Workflow Polish)

| Priority | Track | Concrete Deliverables | User Value |
|---|---|---|---|
| **P0** | **1. Watchlist & Group Cross-Page Linkage** | (a) Top `Navbar` fuzzy autocomplete across the active watchlist, Chinese/English names & groups; (b) `/screener`, `/trend` & Anomaly Radar group selector to scan any watchlist group on demand (routing >30 symbols to `/api/jobs` with live progress); (c) Drag-and-drop `.xlsx / .csv` watchlist importer in UI with plain-Chinese diff preview (added / kept / skipped options or unsupported exchanges) | Turns the public sample catalog or an authorized personal watchlist into a unified research universe across every page |
| **P1** | **2. Plain-Language Summary Pass on `/strategy` & `/predictions`** | Add top-of-card traffic-light plain-Chinese verdicts ("扣掉手续费和滑点后是否依然稳健 / 是否疑似调参过拟合") above technical metrics (`DSR`, `CPCV PBO`, `Moore Plateau`, `Platt Brier`, `Purged Embargo`), keeping rigorous numbers expandable underneath + 1-click group buy-and-hold vs strategy drawdown comparison | Makes advanced validation pages immediately understandable to non-engineers |
| **P1** | **3. Focused Group Briefs, Optional Longbridge Read-Only Sync & CD Polish** | (a) Let Daily Morning Email & 60s Monitor subscribe to selected watchlist groups or holdings; (b) Guided read-only Longbridge OpenAPI setup in `/settings` to sync real holdings/cost basis & live HK/US quotes while keeping live order lock ON by default; (c) Graceful preflight notice in `deploy_vercel.sh` / CI when `VERCEL_TOKEN` lacks team access | Connects daily routine & user's actual broker workflow without noise or red CI badges |
| **P2** | **4. Native Desktop Hardware Sign-Off & HK/CN Filing Timeline** | (a) Physical Apple Silicon macOS & Windows 11 cold-start, offline Parquet replay, and auto-backup verification + first-launch unsigned-app guide; (b) Public HKEX / CNINFO earnings-date, dividend & guidance timeline cards alongside existing official links | Closes the remaining hardware verification item honestly and deepens HK/A-share fundamental context |

---

### Immediate Go-Live Checklist (`v3.4b` Cloud Activation)

1. **Supabase PG**: Create free project, put Transaction Pooler (`:6543`) in `DATABASE_URL` and Direct (`:5432`) in `DIRECT_DATABASE_URL`, then run `cd frontend && npx drizzle-kit push`.
2. **Auth & Secrets**: Set `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `ADMIN_EMAIL`, and matching `INTERNAL_SERVICE_SECRET` on both Vercel and the Python backend host.
3. **Free Cloud Add-ons**: Configure `UPSTASH_REDIS_REST_URL` / `TOKEN`, Cloudflare `R2_*`, `RESEND_API_KEY` + `ALERT_EMAIL_FROM` / `TO` (plus optional `PUSHPLUS_TOKEN` / `DISCORD_WEBHOOK_URL`), `FINNHUB_API_KEY`, and `LLM_API_KEY`.
4. **Deploy**:
   - **Zero-Cost Cloud**: Import the repo in Vercel with root directory `frontend` (`frontend/vercel.json`), host `backend/` on a free/low-cost Python runtime, and enable `.github/workflows/quant_worker.yml` with Repository Secrets.
   - **2C4G VPS Self-Host**: Run `bash deploy/setup_vps.sh` then `docker compose -f docker-compose.prod.yml up -d`.
