# QuantPilot AI — Architecture & Evolution Roadmap (v3.5 Baseline -> v4.0)

> **Document Status**: Architecture Blueprint, OSS Systematic Stack & Subsequent Development Plan
> **Baseline Reference**: **QuantPilot AI v3.5.0** (`v3.3` Workbench + `v3.4a` Cloud/Auth/Agent Foundation + `v3.5` Systematic Quant & Calibrated 5Y ML Suite)
> **Honesty Rule**: Modules already shipped through **`v3.5.0`** and upcoming **`v3.4b` / `v3.6` / `v4.0`** backlog milestones are separated explicitly below. Planned modules are never described as running in production.

---

## 1. Where QuantPilot AI Stands Today (`v3.5.0`)

### Core Workbench & Risk Defense (`v3.3.0`)

- **Glacier Glass Financial Workbench**: Light frosted-glass design system (`#2486EC` / `#EAF3FC` / `Inter` + documented screenshots under [docs/screenshots](./screenshots)) spanning Dashboard (`/`), AI 5Y Predictions (`/predictions`), AI Research & Pre-Mortem (`/research`), Chanlun K-Line Trend & Replay (`/trend`), Stock Detail + Static S/R + Options Wall (`/stock/[symbol]`), Multi-Factor Screener (`/screener`), Strategy Validation Lab (`/strategy`), Signals & Ledger (`/signals`), Trading & Risk Hub (`/trading`), and System Settings (`/settings`).
- **Institutional Charts & Multi-Market Coverage**: `TradingView Lightweight Charts` + `Recharts` covering US equities/ETFs, Hong Kong (`0700.HK`), China A-Shares (`600519.SH`), and crypto spot (`BTC-USDT`), backed by zero-key institutional sources (`Yahoo`, `Tencent`, `CBOE`, `Nasdaq`, `SEC EDGAR`, `Fed H.15 / NY Fed SOFR`, `Stooq`) plus optional `Finnhub` / `FRED` keys and 4-layer resilience.
- **Quantitative Discipline & Risk Defense**: Deterministic `measured_v2` 3D scoring, Zero-Capital Shadow Trading, Autonomous TradingBot Runner, FIFO Trade Journal, unified broker adapters (`LocalPaper` / `OKX` / `Binance` / `Longbridge` / `IBKR`) with Fernet credential vault, Macro Regime Risk Cage, and Signal Ledger (`T+3`/`T+5` outcome backfill).

### Free-Tier Cloud, Auth & Multi-Agent Foundation (`v3.4a`)

- **PostgreSQL / Supabase + Drizzle ORM**: Type-safe schema (`frontend/src/db/schema.ts`, `drizzle.config.ts`) and lazy `postgres.js` pooler client (`prepare: false` for Supabase Transaction Pooler).
- **Better Auth + Authenticated BFF**: Self-hosted cookie sessions (`frontend/src/lib/auth.ts`, `/login`, `/api/auth/[...all]`) with Public Read-Only vs Admin RBAC, paired with `/api/qp/[...path]` BFF proxy and backend `security/service_auth.py` (`X-QuantPilot-Service-Secret`).
- **Mastra Multi-Agent & Cloud Ops**: Typed Zod quant tools (`frontend/src/mastra/`) via `/api/mastra/analyze`, Upstash Redis REST cache/ratelimit, Cloudflare R2 S3-compatible object storage, Resend + PushPlus/Discord idempotent `AlertLedger` Sentinel, standalone `backend/worker.py`, Vercel (`vercel.json`), GitHub Actions cron (`.github/workflows/quant_worker.yml`), 2C4G VPS Caddy compose (`docker-compose.prod.yml`), and CI secret/path scanner (`scripts/security_scan.py`).

### Systematic OSS Stack & Calibrated 5Y ML Suite (`v3.5.0` — Landed)

- **Mature Permissive OSS Quant Stack (Zero Reinvented Wheels)**:
  - `pyarrow` + `duckdb` (`backend/storage/parquet_lake.py`): `float32` zstd-compressed columnar Parquet lake in R2 / `r2_local` with zero-copy in-process DuckDB SQL pruning.
  - `ta` (`backend/scoring/indicators.py`): Standard `ADX-14`, `Bollinger Width %`, `Stoch-K`, and `OBV Slope` while preserving strict `None`-on-short-history and flat-price `RSI=50` honesty.
  - `quantstats` + `scipy` (`backend/backtest/metrics.py`): Institutional tear-sheet decomposition (`Beta`, annualized `Alpha`, `Information Ratio`, `Probabilistic Sharpe Ratio`, `Omega`, `Tail Ratio`, `t-stat / p-value`, `Year × Month` return matrix, and underwater drawdown series).
  - `skfolio` (`backend/backtest/validator.py`): Analytical `LedoitWolf` shrinkage + `RiskBudgeting` (Risk Parity), `HierarchicalRiskParity` (`HRP`), `MeanRisk` Min-Variance, and `Min-CVaR` (95% tail optimization), plus optional `backend/requirements-extra.txt` (`ccxt`, `akshare`, `edgartools`).
- **5Y Calibrated LightGBM + 15D Spacetime Cycle Projection (`backend/ml/`, `/predictions`)**:
  - Long-panel 24 causal features (`panel_builder.py`) with zero cross-symbol `dropna`, `NEXT_OPEN` dynamic ATR triple-barrier labeling (`triple_barrier.py`, conservative stop-first on dual touch), 11-day Purged Embargo chronological split + Platt-calibrated `LGBMClassifier` (`predictor_5y.py`), and `KNN-5` historical analog matching + zero-drift `scipy.fft.rfft` 15D corridor (`spacetime_15d.py`, 7×24 continuous natural days for crypto vs weekday axis for equities, `<5ms` `reanchor_projection_to_spot`).
- **Static Daily S/R Chip Anchors & 4D Pure-Equity Thermometer**:
  - `backend/services/sr_anchor.py`: Locks daily `S1 / S2 / R1 / R2` strictly from `< trading_date` 60D Volume-Profile POC (`REAL_CHIPS`), unfilled gaps/swings (`GAP_PULLBACK`), and bounded `ATR_ESTIMATE` with zero intraday drift, 5-state S/R polarity flip, and VIX/crash bottom-signal suppression.
  - `backend/services/market_temperature.py`: `NQ=F / ES=F` 24H index-futures lead sentinel + pure-US-equity `[0, 100]` 4D bubble/bottom thermometer (strict `0.0` contamination from crypto, gold, bonds, or inverse/vol ETFs; bottom scores capped `<= 50.0` under VIX backwardation).

---

## 2. Benchmark Comparison Matrix

QuantPilot AI benchmarks mature open-source ecosystems and live production systems while eliminating anti-patterns that break license purity, financial honesty, or free-tier reliability.

| Benchmark Project | Core Strengths Adopted | Anti-Patterns Explicitly Avoided | QuantPilot Integration |
|---|---|---|---|
| **`paperswithbacktest/awesome-systematic-trading`** | Battle-tested permissive Python quant stack (`pyarrow`, `duckdb`, `ta`, `quantstats`, `skfolio`, `lightgbm`, `scikit-learn`, `scipy`); empirical lesson from 4,843 replicated papers (`t-stat >= 1.96`, strip index Beta via `IR` & `PSR`) | Copyleft `AGPL-3.0` engines (`backtesting.py`), archived/yanked indicator libs (`pandas-ta`, `finta`), C-compiler-fragile `ta-lib`, and hand-rolling numerical optimizers | Core MIT/BSD-3/Apache-2.0 stack integrated in `backend/requirements.txt`; optional heavy connectors (`ccxt`, `akshare`, `edgartools`) isolated in `requirements-extra.txt` |
| **`2827173579/us-market-radar`** | 5Y long-panel LightGBM + `NEXT_OPEN` triple-barrier + 15D KNN/FFT cycle corridor (`<50ms` spot re-anchoring), static daily `S1/S2/R1/R2` VP-POC anchors & 5-state flip, `NQ=F/ES=F` sentinel + pure-equity 4D thermometer, VIX/crash guards | Single 11k-line script committing multi-MB static HTML to Git every minute; US-only market scope | Modularized cleanly across `backend/ml/*`, `backend/services/*`, R2 Parquet lake, FastAPI JSON endpoints, and interactive Glacier Glass `/predictions`, `/`, and `/stock/[symbol]` |
| **`ZhuLinsen/daily_stock_analysis`** | Zero-cost GitHub Actions cron orchestration, China A-Share feed integration, structured daily brief & multi-channel push (Email / WeChat / Discord) | Monolithic pipeline mixing scraping, LLM calls, and alerts without dedupe; presenting unverified LLM prose as trade instructions | Separates `worker.py` (`--mode sync \| brief \| train-ml`) + `AlertDispatcher` (`Resend` / `PushPlus` / `Discord`); separates Fact vs AI Interpretation vs Signal Ledger |
| **`OpenBB` & `TradingAgents`** | Zero-key institutional data catalog (`SEC EDGAR`, `Nasdaq`, `CBOE`, `Fed H.15`, `Stooq`) with quality provenance; role-based adversarial debate (`Bull`, `Bear`, `Risk`, `Synthesizer`) | Heavy serverless footprint; unbounded multi-turn LLM token burn or unconfirmed live orders | Zero-key `openbb_providers.py` + bounded `Mastra` Zod tools + Upstash daily LLM cap + strict human confirmation & `RiskGuard` |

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
    V34B["v3.4b (Sprint 2) - Worker Lease Lock, SSE Stream, Glacier Dark, Zen Privacy, PWA"]
    V36["v3.6 (Sprint 3) - QQQ/SPY Cash-Parking Track, 2D Param Heatmap, Monte Carlo & Multi-FX Attribution"]
    V40["v4.0 (Sprint 4) - Optional CCXT/AkShare Connectors, Read-Only MCP/API, TWAP & Weekly Digest"]

    V33 --> V34A
    V34A --> V35
    V35 --> V34B
    V34B --> V36
    V36 --> V40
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
| **2. Vercel Serverless Timeout** | Running multi-symbol scans, Chanlun sweeps, or LightGBM training inside Next.js API routes | 504 timeouts on Vercel Hobby (10s–60s cap) | Keep Vercel BFF strictly thin (`force-dynamic` auth, Upstash rate limit, bounded Mastra call, proxy to FastAPI); run heavy quant/ML inside Python FastAPI & GitHub Actions `worker.py` |
| **3. Upstream HTTP 429 & Drift** | Yahoo/Finnhub throttles cloud IP mid-session | Blank quotes, broken scores, false alerts | `v3.3` 4-layer resilience + zero-key institutional fallbacks + Upstash TTL cache + explicit `STALE`/`UNAVAILABLE` honesty |
| **4. Look-Ahead Bias (`v3.5` ML)** | Future bars or unadjusted splits leak into features/normalization | Inflated backtest Sharpe masks live losses | `BacktestGate` + split guard + strict causal features (`<= t`), purged walk-forward splits, and look-ahead adversarial pytest suite |
| **5. Public Read-Only vs Admin Isolation** | Public visitor hits order execution, broker vault, config write, or burns owner LLM credits | Compromised simulated/broker state or runaway LLM costs | Better Auth RBAC + `/api/qp/*` BFF blocks unauthenticated mutations + `require_admin_service` constant-time secret check + Upstash rate limit & daily LLM cap |
| **6. Zero-Secret CI Gate** | Real API keys, webhook URLs, or personal local paths committed | Credential leak and broken cross-OS builds | Mandatory `scripts/security_scan.py` in `.github/workflows/ci.yml`; server-only secrets never prefixed with `NEXT_PUBLIC_` |

---

## 6. Phased Development Roadmap & Cloud Activation Plan

### Milestone Matrix (`v3.3.0` -> `v4.0`)

| Version / Phase | Scope & Deliverables | Verification Gate | Status |
|---|---|---|---|
| **`v3.3.0` Core Workbench** | Glacier Glass full-site UI, `lightweight-charts` + `recharts`, US/HK/A-Share/Crypto, OpenBB zero-key feeds, Macro Regime Cage, Options Wall, Chanlun `/trend`, `/research` Evidence & Pre-Mortem, `/trading` Broker Hub + RiskGuard + Bots + FIFO Journal + Shadow Trading | `backend` full `pytest` suite + `frontend` `tsc --noEmit && npm run build` | **✅ Landed** |
| **`v3.4a` Cloud, Gateway Auth & Agent Foundation** | Drizzle + Supabase PG schema, Better Auth (`/login`), Mastra Bull/Bear/Risk/Synthesizer (`/api/mastra/analyze`), Upstash Redis, Cloudflare R2, Resend + `AlertLedger`, `/api/qp/*` BFF + `require_gateway_access`, `worker.py`, `vercel.json`, `quant_worker.yml`, `docker-compose.prod.yml`, `scripts/security_scan.py` | Full `pytest`, `npx tsc --noEmit && npm run build` (standalone), `python scripts/security_scan.py` = 0 hits | **✅ Landed** |
| **`v3.5.0` OSS Quant Stack & 5Y AI Radar (Sprint 1)** | Integrate `pyarrow`, `duckdb`, `ta`, `quantstats`, `skfolio`, `lightgbm`, `scikit-learn`, `scipy`; R2 `float32` Parquet lake; 5Y `NEXT_OPEN` triple-barrier calibrated LightGBM + 15D KNN-5/FFT spacetime projection (`/predictions`, `BTC` 7×24 mode, `<50ms` spot re-anchor); daily static `S1/S2/R1/R2` VP-POC anchors & 5-state flip; `NQ=F/ES=F` sentinel + pure-equity 4D thermometer | Forensic look-ahead permutation test (`0.0` leakage), pure-equity `0.0` cross-asset contamination test, full CI 3-gate pass | **✅ Landed in `v3.5.0`** |
| **`v3.4b` Cloud Activation, Worker Lease & Terminal Polish (Sprint 2)** | Live Supabase `drizzle-kit push` & cloud wiring; distributed Upstash/DB Worker Lease Lock (prevent local + GitHub Actions duplicate alerts); lightweight SSE quote stream; Glacier Dark night theme; `⌘+Shift+H` Zen amount masking (`****`); installable mobile PWA | Live E2E smoke + Worker lease contention tests + unauthenticated mutations `401/403` | **⏭️ Next Sprint (Sprint 2)** |
| **`v3.6` Benchmark Cash-Parking, Param Heatmap & Multi-Currency Attribution (Sprint 3)** | `QQQ/SPY` SMA200 dynamic cash-parking sleeve + stock satellite rotation template in `/strategy`; 2D parameter plateau heatmaps; Monte Carlo trade-order/slippage stress tests; `USD/HKD/CNY/USDT` unified NAV separating asset alpha vs FX P&L | Stress suite verifies OOS plateau detection + deterministic FX attribution tests | **📋 Planned (Sprint 3)** |
| **`v4.0` Optional Heavy Connectors, Read-Only MCP/API & Weekly Digest (Sprint 4)** | Lazy-loaded `CcxtBrokerAdapter` (100+ crypto venues) & `AkShareProvider` (A-share capital flows) via `requirements-extra.txt`; rate-limited read-only MCP Tools & research API; cross-symbol Mastra portfolio workflows; TWAP order slicing; weekly Resend executive reports | Connector isolation tests + public API quota tests + weekly report dry-run | **📋 Planned (Sprint 4)** |

---

### Immediate Go-Live Checklist (`v3.4b` Cloud Activation)

1. **Supabase PG**: Create free project, put Transaction Pooler (`:6543`) in `DATABASE_URL` and Direct (`:5432`) in `DIRECT_DATABASE_URL`, then run `cd frontend && npx drizzle-kit push`.
2. **Auth & Secrets**: Set `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `ADMIN_EMAIL`, and matching `INTERNAL_SERVICE_SECRET` on both Vercel and the Python backend host.
3. **Free Cloud Add-ons**: Configure `UPSTASH_REDIS_REST_URL` / `TOKEN`, Cloudflare `R2_*`, `RESEND_API_KEY` + `ALERT_EMAIL_FROM` / `TO` (plus optional `PUSHPLUS_TOKEN` / `DISCORD_WEBHOOK_URL`), `FINNHUB_API_KEY`, and `LLM_API_KEY`.
4. **Deploy**:
   - **Zero-Cost Cloud**: Import repo in Vercel (`vercel.json`), host `backend/` on a free/low-cost Python runtime, and enable `.github/workflows/quant_worker.yml` with Repository Secrets.
   - **2C4G VPS Self-Host**: Run `bash deploy/setup_vps.sh` then `docker compose -f docker-compose.prod.yml up -d`.
