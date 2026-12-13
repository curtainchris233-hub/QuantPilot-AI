# QuantPilot AI 2.0 — 系统总架构、核心域契约与遗留债务清零方案

> **文档角色**：QuantPilot AI 2.0 顶层系统架构总蓝图（严格遵循 [cross_review_log.md](./cross_review_log.md) 31 项 Round 2 仲裁；桌面运行时深度规范见 [03_desktop_runtime_and_tech_selection.md](./03_desktop_runtime_and_tech_selection.md)，可选远程协同见 [12_vps_and_local_collaboration.md](./12_vps_and_local_collaboration.md)）  
> **架构总纲**：**本地优先离线桌面量化投研工作台（Local-First Offline Desktop Workbench）**——Electron 35 安全壳 + Vite 6 / React 19 / TanStack Router 纯桌面 SPA + 瘦身与进程隔离 Python Sidecar + SQLite WAL & 单标分区 Float64 `RAW` Parquet & Polars 2.2 / PyArrow 26 + 100% 可选单向轻量 VPS Worker 插件。

---

## 1. 战略定锚：终结 1.x 四重身份危机

实测代码与文档审计揭示，QuantPilot 1.x 仓库长期承载互相打架的四套战略形态：Vercel+Supabase+Mastra 遗留代码、Cloudflare+Railway+Neon 全云文档、CF Named Tunnel+Supabase 混合规划，以及本地优先 Electron 桌面版；这些云端/边缘混杂资产合计超过 **`19,129+ LOC`**（含全仓唯一 `18` 处指标真源豁免的 `7,333L` JS 引擎 `frontend/cloudflare-quant-engine.mjs`），叠加 **`35` 个前端零可达死文件（`11,312 LOC`）** 与 **`12,345 LOC` 零引用 `generated/openapi.ts`**，成为桌面端体积膨胀与架构漂移的总根源。

QuantPilot AI 2.0 确立**唯一不可动摇的三层物理边界**：

1. **唯一主干 = 本地优先离线桌面端（100% 离线闭环）**：物理清除主仓内的 `frontend/cloudflare-quant-engine.mjs`、`frontend/cloudflare-edge-worker.mjs`、`frontend/src/{db,mastra,app/api/{auth,cron,mastra}}`、8 个云端 SaaS npm 依赖（`better-auth`/`drizzle-orm`/`postgres`/`@upstash/*`/`@aws-sdk/client-s3`/`@mastra/core`/`resend`），以及 `backend/storage/{parquet_lake,r2_client,edge_snapshot,showcase_pack}.py`、`backend/sync/`、`backend/worker.py`、`backend/onchain/`、`backend/adapters/`，彻底清零全仓指标真源豁免。
2. **公网只读展示站完全解耦（`\$0` 纯静态）**：若对外发布只读演示站，仅通过 `vite build` 静态产物 + 脱敏预计算只读 JSON 部署至 Cloudflare Pages，绝不在边缘维护第二套 JS 指标或回测引擎。
3. **可选 2c / 2.5 GB VPS 远程 Worker（100% 非强制 Phase 3 插件）**：未配置时默认 `UNCONFIGURED`（界面显示 `仅本机运行`），启用时严格遵守“零双写 SQLite + 单向冻结包推送 + SHA-256 幂等结果拉取 + `systemd MemoryMax=1400M` + 超配 `HTTP 422` 拒收”（详见 [12_vps_and_local_collaboration.md](./12_vps_and_local_collaboration.md)）。

---

## 2. QuantPilot AI 2.0 全系统架构全景图与核心铁律

### 2.1 全系统架构拓扑（Option B 锁定版）

```mermaid
flowchart TB
    subgraph Shell["Electron 35 Hardened Desktop Shell (desktop/main & preload)"]
        MAIN["Main Process (Single-Instance · WindowState v2 · safeStorage · SidecarSupervisor)"]
        PROTO["app://quantpilot.local (Static Vite 6 + React 19 + TanStack Router SPA)"]
        INJ["webRequest Header Injector (X-QuantPilot-Local-Token)"]
        WIN1["Primary Workbench Window (6+1 IA · 44px Top · 56/184px Rail · LWC v5)"]
        WIN2["Detached Chart Windows (0..4 · 36px Top · BroadcastChannel Sync)"]
    end

    subgraph Sidecar["Thinned Python Sidecar (quantpilot-local-api · 127.0.0.1:ephemeral · No DuckDB)"]
        API["FastAPI + Uvicorn AsyncIO (REST + SSE · OllamaLoopbackGuard · PrivacyScrubber)"]
        WD["Parent-PID & Stdin EOF Watchdog (0 Orphans · Win Job Object)"]
        DISP["Hybrid Job Dispatcher (ThreadPool max=2 for Polars Scan · Subprocess for Heavy CPU)"]
        WORK["Isolated --job-worker Subprocess (os.nice(10) · 3s SIGKILL · Single Python Sandbox)"]
        DOM["Core Quant Domains (quant_core · StrategySpec v2 IR · ExecutionModel · skfolio 1.15.10)"]
        POL["Polars 2.2 + PyArrow 26 (<=100-Symbol Chunked scan_parquet · lxml Retained for yfinance)"]
        GATE["5-Source US-First Data Gateway (Sync/Scan Decoupled · SEC 4D PIT · Tier A Macro)"]
    end

    subgraph Storage["Local OS User Data Directory (100% Offline-First · Zero Dual-Write)"]
        SQL[("SQLite WAL (Alembic ~25-30 Tables · 6-Table Ledger · 3-Table Hypotheses · Manifests)")]
        PQ[("Single-Symbol Partitioned Float64 RAW Parquet (26-Col BarIdentity v2 · Single Writer)")]
        STATE["state/workspace-state.v2.json & state/credentials.enc (safeStorage)"]
    end

    subgraph OptionalVPS["Optional 2c / 2.5GB VPS Worker (Phase 3 · Default: Unconfigured)"]
        CADDY["Caddy v2 TLS (443 Only)"]
        VAPI["Headless FastAPI (MemoryMax=320M) + 1 systemd Worker (MemoryMax=1400M · Polars)"]
        VSQL[("Isolated VPS SQLite WAL & Local Parquet Cache")]
    end

    MAIN --> PROTO
    MAIN --> WIN1
    MAIN --> WIN2
    MAIN <-->|"Allowlisted IPC"| WIN1
    MAIN <-->|"Allowlisted IPC"| WIN2
    WIN1 <-->|"BroadcastChannel (Crosshair + ReplayLock)"| WIN2
    WIN1 -->|"fetch / SSE"| INJ
    WIN2 -->|"fetch / SSE"| INJ
    INJ -->|"Loopback HTTP/1.1 + Token"| API
    MAIN -.->|"Spawn / Health / Kill-Group"| Sidecar
    API --> DISP
    API --> DOM
    API --> GATE
    DISP -->|"Polars Local Scan"| POL
    DISP -->|"Heavy Backtest / Grid / ML"| WORK
    WORK --> DOM
    WORK --> POL
    DOM --> POL
    GATE -->|"LocalMarketStore.commit_bars()"| PQ
    POL -->|"Zero-Copy Chunked Read"| PQ
    API <--> SQL
    WORK <--> SQL
    GATE <--> SQL
    MAIN <--> STATE
    API -.->|"FrozenWorkerBundle Push & SHA-256 Result Pull (HTTPS)"| CADDY
    CADDY --> VAPI
    VAPI <--> VSQL
```

### 2.2 十二条不可违背系统铁律（升级版工程宪章）

1. **指标唯一实现**：数学真源仅存于 `backend/quant_core/indicators.py`；前端 `frontend/src/lib/indicators.ts` 为受跨语言 `< 1e-10` 黄金样本 CI 锁死的离线/回放镜像，全仓 0 豁免项。
2. **策略明示口径**：默认一律 Wilder 平滑；任何非默认平滑（如 `method="sma"`）须在 `StrategySpec v2` 与 UI 明示。
3. **零主观综合分进入决策与排序**：物理退役 6D 合成总分；3D 融合分永久清出 `/market` 默认排序、策略规则、信号与 `/stock/:symbol` Tab 1，全站主界面改用 **Evidence Triad（客观体制 + 策略规则证据 + 可核验硬指标分位）**（同步更新 `AGENTS.md` 规则 #3/#5）。
4. **撮合与成本唯一入口**：全站所有收益/胜率/夏普/换手/模拟成交唯一走 `backend/backtest/execution_model.py`，零自定 `slippage_bps`/`commission` 常数。
5. **预热期只给空值 & 小样本禁显胜率**：样本不足一律返回 `null`/`NaN`，禁止用 `0`/`50`/`1.0` 冒充计算值；交易或事件样本 `N < 10` 全站强制隐藏胜率并标「样本不足」。
6. **未收盘 K 线零污染**：所有正式评级、选股扫描、策略回测、条件提醒与 `NEAR` 持久化状态唯一调用 `select_closed_bars()`（删除 `scoring/fusion.py` 私有 `filter_closed_bars`），盘中估算仅可用独立字段展示。
7. **Sync 与 Scan 物理拆解**：选股与策略扫描热路径默认 100% 消费本地 Parquet 快照，严禁隐式触发同步外网 HTTP。
8. **实盘物理硬锁关闭**：`TRADING_LIVE_ENABLED=false` 且统一复式账本 `accounts` 表实施数据库级 `CHECK (live_execution_locked_off = 1)` 硬约束。
9. **单一存储写手与无 DuckDB 双池**：仅 `LocalMarketStore.commit_bars()` 允许写入 `market_parquet/`（CI AST 门禁封死）；桌面与 VPS Sidecar 彻底退役 `_duckdb.abi3.so`。
10. **AI 合规与防未来铁律**：外部云端 LLM 与 ML 管线硬阻断 FRED/ALFRED（`ai_training_allowed=0`）与非 PIT 快照（`pit_verified=false`）；Ollama 锁定 `OllamaLoopbackGuard` 6 条红线；全局 `ReplayBarrierContext` 跨主图/副窗/右栏/底栏/Copilot 同步防未来并诚实披露 LLM 预训练记忆局限。
11. **单一组合优化器与单一图表库**：组合优化收口于已装已验真的 `skfolio 1.15.10 + cvxpy-base + clarabel`（排除 `plotly`，否决 `Riskfolio-Lib`）；图表收口于 `TradingView Lightweight Charts v5`（否决 ECharts，Phase 2 彻底退役 `recharts`）。
12. **零双写 SQLite 与机械化独立复算门禁**：桌面与可选 VPS SQLite 物理独立；4 项独立复算/因果脚本（指标、回测、账本 v2、因子因果）强制纳入 `.github/workflows/ci.yml` PR 必过门禁。

---

## 3. 六大核心架构域契约（Unified Single-Truth Contracts）

### 3.1 前端交互、路由与图表域

- **视觉与骨架基线**：锁定 **方向 C（Hybrid Workbench）**（浅色 `#F5F5F7/#FFFFFF/#0071E3`，深色 `#0B0F17/#141923/#1C2331/#0A84FF`，三处玻璃白名单，清零 229 处 `--glacier-*` 与 45 行 `!important` 深色补丁）。全站 Topbar 恒 **`44px`**（Web `52px`），左全局导航轨仅两态 **`56px ↔ 184px`**，默认表格行高 **`34px`（Compact）/ `40px`（Comfortable）**。
- **`6+1` 规范路由表（TanStack Router 统一无损重定向）**：
  - `今日` `/` · `市场` `/market`（旧 `/screener` 重定向） · `研究` `/stock/:symbol`（旧 `/trend`、`/research`、`/research/:symbol` 重定向） · `策略` `/strategy`（旧 `/predictions` 重定向） · `机会` `/opportunities`（旧 `/signals` 重定向） · `组合` `/portfolio`（旧 `/trading` 重定向） + `设置` `/settings`。
- **唯一图表引擎与多窗因果同步**：`QuantChartEngine`（`lightweight-charts v5`）彻底取代 `ChanlunChart.tsx`（2,044L）与 `CandlestickChart.tsx`（1,014L），Phase 2 卸载 `recharts`（12 活跃文件迁至 LWC v5 + `<200 LOC` 零依赖 SVG 原语）。主窗聚焦单图与 `1d+4h` 双联，独立撕出副窗上限 **`4`**，经同源 `BroadcastChannel('qp_terminal_sync_v2')` 以 60fps 实时同步 `CROSSHAIR_SYNC`、`SYMBOL_LINK` 与 `REPLAY_LOCK_SYNC`。
- **零冲突快捷键总控与桌面原生七大工作流支柱**：全局注册表 `frontend/src/lib/keyboardRegistry.ts` 统一管理所有全局与局部热键（输入焦点与 IME 组合态 100% 静默，Vitest 单测锁死 0 碰撞），协同原生应用菜单栏、多标签与 4 副窗、可调可存命名工作区、`<= 15 ms` 本地 SQLite FTS5 全局搜索（`⌘K`/`/`）、独立本地数据管理中心、真离线研究模式与顶栏全局本地任务中心抽屉，彻底超越“简单套壳打包”（详见 [03_desktop_runtime_and_tech_selection.md](./03_desktop_runtime_and_tech_selection.md) §10 与 [10_page_design_specifications.md](./10_page_design_specifications.md) §1.5）。

### 3.2 本地数据湖仓与数据源网关域

- **存储双引擎极简栈**：
  - **SQLite WAL（唯一 OLTP / 元数据 / PIT / 清单真源）**：引入 **Alembic** 线性迁移与 `PRAGMA user_version` 快路径，将 1.x 臃肿的 `70` 张散乱表收敛至 **`~25–30` 张规范表**，彻底剥离本地路径中的 135 处 PostgreSQL 方言分支。
  - **单标分区 Float64 `RAW` Parquet（唯一历史行情湖）**：
    - 事实层：`<DATA_ROOT>/market_parquet/tier=raw/market={M}/interval={IV}/instrument={ID}/year={YYYY}.parquet`（`zstd` 压缩、全 `float64`、`adjustment_mode='RAW'`）；
    - 派生 4h 缓存：`<DATA_ROOT>/market_parquet/tier=derived_4h/market={M}/instrument={ID}/year={YYYY}.parquet`（美股严格按 RTH 切 `RTH_AM_4H (240m)` + `RTH_PM_2H30M (150m)`）；
    - **26 列不可变 `BarIdentity v2` Arrow Schema**：18 核心列（含 `bar_start_utc`、`bar_end_utc`、`session_type`、`is_closed`、基础股/币数 `volume`）+ 8 血缘与复权伴随列（含 `adj_factor`、`split_factor`、`cash_dividend`、`source_tier`、**`available_at_utc`**、`ingest_run_id`）；
    - **唯一事务清单**：SQLite `parquet_snapshot_manifests`（含 `schema_version=2`、`file_hashes_sha256`、`corporate_actions_sha256`、`survivorship_coverage_ratio`、`manifest_sha256`）；
    - **唯一写入口**：`LocalMarketStore.commit_bars()`（单文件锁 + `.tmp` + `fsync` + `os.replace` + SQLite 事务），CI AST 守卫阻断外部直写。
  - **Polars 2.2 + PyArrow 26（唯一列式扫描与因子计算引擎）**：完全替代 `_duckdb.abi3.so`，所有跨标的批量查询与因子计算强制 **`<=100` 标/批分块** 执行，彻底杜绝内存峰值膨胀。
- **Phase 1–2 五源极简 US-First 核心数据栈**（维护税压降至 `<=3–4 hr/月`，永久移出已失效的 `Stooq`）：
  1. `Alpaca Free Basic`（免费注册 Key，7+ 年 US `15m/1h/1d`，强制 `end <= now - 16min` 防 403）+ `yfinance`（零配置兜底，`auto_adjust=False`，Sidecar **保留 `lxml`**）；
  2. `SEC EDGAR`（`sec_xbrl_facts_pit` 4 维 PIT 模型：秒级 `acceptanceDateTime` + 锁定 `first_available_at_utc` 防比较栏覆盖 + YTD 差分口径校验）；
  3. `US Treasury Fiscal Data` + `CBOE Public CDN`（VIX/VIX3M 完整 OHLC）；
  4. `data.binance.vision`（16 位微秒自适应 + `.CHECKSUM` 验签 + 标 `SINGLE_EXCHANGE:BINANCE_SPOT` 与 `CC-BY-NC-SA`）+ `Coinbase Public`（绕过 Binance REST 美区 451）；
  5. 可选 `Massive Basic`（企业行为拆合股/分红复核）。
  *(其余源如 BLS/BEA/EIA/ECB/BaoStock/腾讯强制 `×100` 校验/AKShare/FRED 标 `ai_training_allowed=0` 下沉至 Phase 2+ 可选扩展包。)*
- **分层行情质量边界与预埋付费适配接口契约（`backend/data_gateway/contracts.py` · Zero Silent Downgrade）**：
  - **诚实质量划界**：明确 **Tier 0 免费/官方层**（`FREE_PUBLIC` / `FREE_PERSONAL`，强于历史日/4h/1h 波段研究、SEC PIT 财报与官方宏观，但物理受限于 IEX 仅占全美约 `2%–3%` 成交量、15m 延迟、`BAR_PROXY` 非逐笔订单流与零 OPRA 期权逐笔流）与 **Tier 1 授权个人/券商带权层**（`FULL_US_SIP`、真实 `OPRA_LIVE_CHAIN/TICKS`、真实 `L2_MBP10 / L3_MBO` 盘口与本人只读券商通道）的不可替代边界；
  - **现阶段 `$0` 零购买、协议先行预埋**：已在 `backend/data_gateway/contracts.py` 规范定义不可变能力护照 `DataQualityCapabilities` 与四大 Python Protocol（`HistoricalBarAdapter`、`RealtimeEquityStreamAdapter`、`OptionsChainAndTickAdapter`、`OrderflowDepthAdapter`）；所有高阶功能强制经过 `require_capabilities()` 门禁，未接入对应授权源时抛出结构化 `CapabilityGateError`（明示「预留接口未接入授权源」），**严禁静默降级至 IEX 或柱内代理伪造质量**（详见 [04_financial_data_sources_and_free_resources.md](./04_financial_data_sources_and_free_resources.md) §8）。
- **9 大前沿产业主题唯一 PIT 注册表（`theme_membership_pit`）**：全栈锁定 `is_discovery_only = true` 与唯一 canonical slug：`ai_datacenter`、`semi_equipment`、`memory_hbm`、`optical_interconnect`、`liquid_cooling_power`、`nuclear_grid`、`robotics_embodied`、`drones_autonomous`、`commercial_space`。

### 3.3 统一策略核、机会引擎与组合优化域

- **唯一 `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot`**：
  - 废除 1.x 四套并行策略体系与两套沙箱，以单一 Pydantic v2 Schema `backend/strategy_spec/schema.py` 统一定义，剥离硬编码 `slippage_bps` 与可变验证态，确保 `snapshot_hash` 100% 由不可变执行定义决定。
  - **双层 IR 表达边界**：**L1 声明式 `dsl_ast`**（Visual Builder 与 NL AI Copilot 唯一允许产出，执行 AST 白名单 + 量纲单位校验 + 因果防未来扫描 + 过拟合自由度告警，硬编码 `RESEARCH_DRAFT` 初态）；**L2 版本化因果原语 + 唯一 `python_v2_sandbox`**（缠论因果状态机、Kalman 动态协整、PEAD 事件对齐作为版本化内置原语）。
  - **六端消费能力声明（`consumer_capabilities`）**：`time_series/hybrid` 原生穿透 6 端；`cross_sectional/portfolio_alloc` 在单标图显式标为 `PORTFOLIO_REBALANCE_MARKER`；`pair_spread` 锁 `PAIR_SPREAD_ONLY`。
- **机会生命周期与安全联锁**：
  - 统一 `UnifiedRuntimeDispatcher.evaluate_step(snapshot_id, select_closed_bars(bars))` 驱动回测、扫描与条件提醒（CI 断言 `Jaccard == 1.0`）；A09 去重锁死 6 元组 `SHA256(consumer_id | snapshot_id | symbol | timeframe | bar_close_utc | transition_type)`；
  - `Near` 引擎（`backend/quant_engine/proximity.py`）直接复用 `entry_long` AST 按量纲归一化计算距离（价格 `0.50 ATR` / 振荡 `0.05` / 比值 `0.15`），仅在已收盘 K 线持久化并归 `RESEARCH_OBSERVE`；
  - `StrategyMortalityEngine` 自动退役立即阻断新 `FORMAL` 发射、过期未确认机会、**100% 保持活跃持仓 `RISK_STOP` 激活**，并永久只读保留历史记分卡与 `N_trials`；
  - 双轨 Cohort 版本化记分卡：Track 1（`direction_forward_12_v1` 历史只读归档 + `direction_multi_h_v2` `1/3/5/12`-bar 含动量基线与 `separatePairs>=30` 置信区间）+ Track 2（`plan_outcome_1_5d_v2` 走 `ExecutionModel v2` 扣费结算）。
- **单一组合优化器门面**：`backend/quant_core/portfolio_optimizer.py` 唯一封装已打包验真的 **`skfolio 1.15.10 + cvxpy-base + clarabel`（`5.08 MB`）**（HRP / HERC / NCO / Min-CVaR / Ledoit-Wolf + 零依赖 `numpy` 等权/反波动率快路径），全仓 AST 单源守卫禁止其他模块直接导入 `skfolio`。
- **持续可比较策略库（`StrategyComparisonRecord` 五维证据卡中枢）**：策略实验室以统一 SQLite 视图 `v_strategy_comparison_registry` 将每条策略快照横跨 **样本维度 · 成本维度 · 样本外表现 · 市场适应性 · 前向模拟记录** 五大可审计支柱对齐比较，输出明确留存裁决（`RETAIN 保留` / `WATCH 观察` / `DEMOTE 降权` / `RETIRED 淘汰`），直接衔接诚实 `0/6 Validated` 基线与 `StrategyMortalityEngine`（`M1..M6` + `StrategyObituary`），彻底超越普通技术指标工具（详见 [07_multi_strategy_and_factor_research.md](./07_multi_strategy_and_factor_research.md) §9 与 [10_page_design_specifications.md](./10_page_design_specifications.md) §5.1）。

### 3.4 统一 6 表不可变复式账本与三态归因域

彻底终止 1.x 五路账本脑裂（`SimulatedAccount` / `ExecutionOrder&Fill` / `ManualLedgerEvent` / `ShadowSession` / `EngineVirtualOrder`），收敛至 `backend/models/ledger_v2.py` **唯一 6 表不可变复式账本**，全表强制以 `book_type`（`SHADOW_VIRTUAL | LOCAL_PAPER | MANUAL_IMPORTED | BROKER_READONLY`）物理分区隔离，严禁跨 `book_type` 资产加总：

| 表名 | 写入语义 | 核心不变量与审计防线 |
| :--- | :---: | :--- |
| **`accounts`** | 账户主表 | 含数据库级实盘硬锁 `live_execution_locked_off INTEGER NOT NULL DEFAULT 1 CHECK (live_execution_locked_off = 1)` |
| **`ledger_orders`** | 订单意图 | 含不可变 `execution_origin`（`FORWARD \| MANUAL_IMPORT \| BROKER_SNAPSHOT \| BACKFILL \| REPLAY`）、`snapshot_id`、`plan_id`、`risk_check_json`；Stage 11 仅计 `SHADOW_VIRTUAL + FORWARD` |
| **`ledger_fills`** | **Append-Only** | `SHADOW_VIRTUAL`/`LOCAL_PAPER` 强制 `order_id NOT NULL`；`MANUAL_IMPORTED`/`BROKER_READONLY` 强制 `import_batch_id NOT NULL`（0 孤儿成交）；`external_fill_id` 唯一索引幂等去重；含 `strategy_attribution_id` + 三态 `attribution_status` |
| **`ledger_cash_events`** | **Append-Only** | 涵盖 `INIT/FILL_BUY/FILL_SELL/DEPOSIT/WITHDRAW/DIVIDEND/WITHHOLDING_TAX/BORROW_FEE/FUNDING_RATE/FX_CONVERSION/FEE_ADJUSTMENT`；任意币种现金恒等于 $\sum \text{amount\_signed}$ |
| **`position_lots`** | 批次持仓 | 支持分批成本、`split_factor_applied`、A 股 T+1 `sellable_after_date`、`realized_pnl`/`mae_pct`/`mfe_pct`；0 超卖、0 负持仓 |
| **`equity_snapshots`** | 时点净值 | 多币种 `cash_by_ccy_json` / `market_value_base` / `total_equity_base` / TWR；缺价持仓强制 `equity_complete = 0` 并列入 `unvalued_positions_json` |

- **三态归因隔离**：`ATTRIBUTED_STRICT`（唯一计入策略记分卡与 `StrategyMortalityEngine`，仅下单/执行瞬间写入、不可事后篡改）、`ATTRIBUTED_DEVIATED`（偏离原计划容差，排除出策略死亡判定）、`UNATTRIBUTED`（SQL `NULL`，前端统一独立行显示 **`未归因`**）。
- **独立复算双门禁**：`scripts/verify_ledger_independent.py`（v2，抽离 `backend/security/ledger_audit_standalone.py`）对统一 6 表执行 5 项零引擎依赖财务守恒校验，同时锁入 `.github/workflows/ci.yml` 与桌面 A34 沙箱备份恢复演练（不守恒硬返 `422 LEDGER_CONSERVATION_FAILED`）。

### 3.5 AI 投研证据、假设账本与隐私合规域

- **唯一 `EvidenceRef v2` 与 3 表假设账本**：所有 AI 简报与 Copilot 回答强制引用统一 `EvidenceRef v2`（含 `first_filed_date`、`available_at_utc`、`vintage_seq`、`derivation`、`pit_verified`、`copyright_class`、`ai_training_allowed`、`local_snapshot_sha256`）；全站统一 3 表假设账本（`investment_hypotheses` / `hypothesis_check_runs` / `hypothesis_postmortems`，带不可篡改 `frozen_judgment_hash` 与账本/交易联动列，删除 `SCORE_3D_BREACH`）。
- **合规路由与出境三防线**：
  1. **宏观与 PIT 闸门**：外部云端 LLM 与 ML 管线仅放行 `copyright_class='PUBLIC_DOMAIN' AND ai_training_allowed=1` 且 `pit_verified=true`（回放/回测态硬拦截非 PIT 快照与全部 FRED 序列）；
  2. **`OllamaLoopbackGuard`（6 条 SSRF 红线）**：仅 `RUNTIME_MODE == "local_research"` 激活、静态映射字面 `127.0.0.1`、默认锁 `11434`（自定义端口经 `QP_OLLAMA_PORT` 授权且排除敏感端口）、`follow_redirects=False`、路径白名单 + `GET /api/tags` 指纹校验；
  3. **`PrivacyEgressScrubber`**：外发云端 LLM 前硬剥离持仓股数、成本、余额、账户号、手工 CSV 原行、凭据密钥与本机用户主目录绝对路径，并留存最近 10 次脱敏载荷审计环。

### 3.6 通信契约与 OpenAPI 单真源治理

- **双通道严格分工**：OS 原生能力（文件对话、密钥链、多窗状态、诊断导出）走 10–12 个白名单 Electron IPC；量化 REST API 与 SSE 走 Loopback HTTP/1.1（`127.0.0.1:<ephemeral>`），由 Electron 主进程 `onBeforeSendHeaders` 透明注入 `X-QuantPilot-Local-Token`，Renderer 沙箱零接触原始 Token。
- **终结 `generated/openapi.ts`（12,345L 零引用）悖论**：Phase 1 实施二选一落地——以轻量 `openapi-fetch` 正式接入由 FastAPI 导出的精简 `openapi.ts` 类型定义并逐域淘汰 `frontend/src/lib/api/*.ts` 8,698 行手写重复类型包装，同步保持 `scripts/export_openapi.py` + `scripts/check_openapi_sync.py` CI 零漂移校验。

---

## 4. 关键跨模块数据流与系统安全状态机

### 4.1 端到端核心业务流（Sync → Local Polars Scan → Research / Replay → Plan / Ledger）

```mermaid
sequenceDiagram
    participant User as Investor (Electron + Vite 6 SPA)
    participant API as FastAPI Sidecar (127.0.0.1)
    participant Gate as 5-Source Data Gateway
    participant PQ as Partitioned Float64 RAW Parquet
    participant Polars as Polars 2.2 + UnifiedRuntimeDispatcher
    participant SQL as SQLite WAL (6-Table Ledger & Manifests)

    Note over User,SQL: 1. 异步增量同步 (Sync) 与 本地秒级扫描 (Scan) 物理拆解
    User->>API: POST /api/data/sync (Async Job · N=5d Overlap Window)
    API->>Gate: 按源限速拉取 (Alpaca / yfinance / SEC EDGAR / Treasury / CBOE)
    Gate->>PQ: LocalMarketStore.commit_bars() (.tmp + fsync + os.replace)
    Gate->>SQL: 原子提交 parquet_snapshot_manifests & sec_xbrl_facts_pit

    User->>API: POST /api/screener/scan (100% 离线本地消费)
    API->>Polars: scan_parquet (<=100 标分块 · select_closed_bars)
    Polars->>PQ: Zero-Copy 读取 26 列 BarIdentity v2
    Polars-->>API: 客观体制 + StrategySnapshot 命中 + NEAR 归一化距离 (<=5s)
    API-->>User: 返回结果 + 每标 snapshot_as_of_utc 与缺失披露

    Note over User,SQL: 2. 证券研究终端与交易计划闭环
    User->>API: GET /api/research/context/{symbol}?as_of_utc=...
    API->>SQL: 查 SEC 4D PIT + 3 表假设账本 + 策略证据
    API-->>User: LWC v5 图表数据 + EvidenceRef v2 (回放态屏蔽非 PIT & 禁下单)
    User->>API: POST /api/portfolio/plans/confirm (仅非回放态 · 人工确认)
    API->>SQL: RiskGuard + 18 条铁律 + ExecutionModel v2 -> 写入 ledger_orders/fills/cash_events/lots
```

### 4.2 离线优先与全终端回放隔离双安全状态机

```mermaid
stateDiagram-v2
    [*] --> ONLINE_LIVE: 启动探测网络连通且数据在 SLA 内

    state "网络连接与数据新鲜度状态机" as NetState {
        ONLINE_LIVE --> ONLINE_DEGRADED: 上游限流 / 451 / 超时 (披露错误码与上次时间戳)
        ONLINE_DEGRADED --> ONLINE_LIVE: 探针恢复且补齐增量
        ONLINE_LIVE --> OFFLINE_CACHED: 断网 / 飞行模式且本地含 Parquet 快照
        ONLINE_DEGRADED --> OFFLINE_CACHED: 切换离线回退读取本地已提交快照
        OFFLINE_CACHED --> OFFLINE_NO_DATA: 访问本地无快照标的 (返回空态与 CSV 导入入口)
        OFFLINE_NO_DATA --> OFFLINE_CACHED: 导入本地 CSV/Parquet 或切回已有快照标的
        OFFLINE_CACHED --> ONLINE_LIVE: 联网恢复并完成低并发后台增量补拉
    }

    state "全终端回放锁状态机 (ReplayBarrierContext)" as ReplayState {
        LIVE_RESEARCH: 正常研究态 (允许 SSE · 允许人工确认模拟计划)
        REPLAY_LOCKED: 回放锁态 (全局 3px 琥珀顶边 · BroadcastChannel 同步副窗)

        LIVE_RESEARCH --> REPLAY_LOCKED: 用户按 R 键锁定 replayCutoffUtc = T
        REPLAY_LOCKED --> REPLAY_LOCKED: 单步 ← / → 推进 T (静默丢弃 SSE · 仅查 available_at_utc <= T · 非 PIT 挂锁 · 禁下单 · 显示 LLM 记忆声明)
        REPLAY_LOCKED --> LIVE_RESEARCH: 按 R 或 Esc 解除回放锁
    }
```

---

## 5. 现网 15 模块体检与重构/退役全景矩阵

基于全仓静态可达性、SQLAlchemy 表计数与源码实测（Backend `158,281 LOC` / 70 表；Frontend `125,674 LOC`；Edge JS `10,342 LOC`；Desktop `4,099 LOC`；Docs `68.48 MB`），QuantPilot AI 2.0 按四类处置方案实施精准清债与收敛：

### 5.1 核心代码模块处置矩阵

| 模块 / 资产 | 现网路径与规模（实测 LOC） | 2.0 处置 | 风险 / 工期 | 核心落地动作 |
| :--- | :--- | :---: | :---: | :--- |
| **指标与组合数学单源** | `backend/quant_core/*` (2,400L) + `frontend/src/lib/{indicators,scoreBands}.ts` (380L) | **直接复用** | 低 / S | 保留唯一数学真源；新增唯一 `portfolio_optimizer.py`（封装 `skfolio 1.15.10`）；清零 `cloudflare-quant-engine.mjs` 18 处豁免 |
| **四市场撮合与日历** | `backend/backtest/{execution_model,closed_bars}.py`、`services/market_calendar.py` (1,688L) | **直接复用** | 低 / S | 强制全回测/模拟/配置换手唯一接入；删除私有 `filter_closed_bars` 重复实现 |
| **本地 Parquet + 清单存储** | `backend/storage/{local_market_store,manifest_reconcile}.py`、`models/market_manifest.py` (2,304L) | **重构升级** | 中 / S | 13 处 `_duckdb_select` 换 `pl.scan_parquet`；升级 26 列 `BarIdentity v2`；加 CI AST 单写入口守卫；删除 `parquet_lake.py` |
| **Electron 35 安全壳** | `desktop/{main,preload,scripts,tests}/*` (4,099L) | **直接复用+增强** | 低 / M | 删 `nextProc` 双进程逻辑；加 `app://` 协议、`onBeforeSendHeaders` 注入、`workspace-state.v2.json`（副窗上限 4）、签名公证流水线 |
| **本地异步队列与安全** | `backend/jobs/runner.py`、`security/local_auth.py`、`api/jobs.py` (1,602L) | **重构升级** | 中 / M | 升级双通道执行器（Polars `ThreadPool` + `--job-worker` 独立子进程 `os.nice(10)` + 3s `SIGKILL` + SSE 进度推流） |
| **SQLite Schema 与迁移** | `backend/database.py` (1,762L) + `backend/models/*.py` (24 文件 70 表 2,446L) | **重构收敛** | 高 / L | 引入 **Alembic** 线性迁移与 `PRAGMA user_version` 快路径；剥离 PG 分支；70 表收敛至 `~25–30` 张规范表 |
| **DuckDB 本地读推下** | `local_market_store.py` 胶水 + `_duckdb.abi3.so` (`48.34 MB`) | **彻底退役** | 中 / S | 物理移出桌面与 VPS Sidecar，统一 OLAP 至 Polars 2.2 + PyArrow 26，消除 `708.5 MB` 双池陷阱 |
| **数据网关巨石** | `backend/data_gateway/*` (30 文件 23,514L；`gateway.py` 4,722L) | **重构收敛** | 高 / XL | 拆解 `gateway.py` 为 5 核心 US-First 源路由 + 3 文件统一准入管线；永去 Stooq、修腾讯 ×100、落地 SEC 4D PIT 与 FRED 合规拦截 |
| **回测与策略实验室** | `backend/backtest/*` + `strategy_lab/*` + `engine/*` (~22kL) | **重构收敛** | 高 / L | 合并双策略注册表与双沙箱为唯一 `StrategySpec v2 -> IR`；合并双因子库（补行业中性/FDR/借券费）；修 `RC-06`/`cash_parking`/`robustness` |
| **交易账本与信号告警** | `trading/execution_service.py` (4,798L) + `deployment_runner.py` (3,052L) + 信号/邮件 27 文件 (~21.4kL) | **重构收敛** | 极高 / XL | 删 `/api/signals/confirm-order`；5 路账本收敛至唯一 6 表不可变复式账本；5 路告警+7 邮件模块收敛为单一 `UnifiedSignalHub` |
| **选股与全池扫描** | `api/screener.py` (1,153L) + `universe_scan.py` (1,079L) + `features/screener/*` (5,086L) | **重构收敛** | 中 / M | 解耦 Sync/Scan 改本地 Polars 扫 Parquet（`374s → <=5s`）；补 `max_pb`；删前端重复 `evaluateClientFilters` 与假 `FALLBACK_MARKETS` |
| **AI 投研与情报** | `backend/research/*` (2,032L) + `intelligence/*` + `trading/ai_veto.py` (1,038L) | **重构收敛** | 中 / M | 合并 `run_thesis_stress_test` 入 `research/`；直连 `sec_xbrl_facts_pit`；落地 `EvidenceRef v2`、3 表假设账本、`OllamaLoopbackGuard` 与 `PrivacyEgressScrubber` |
| **前端运行时、图表与令牌** | Next.js 15 Standalone + 229 Glacier 引用 + `ChanlunChart`/`CandlestickChart`/`recharts` | **替换与收敛** | 中 / L | 迁 **Vite 6 + React 19 + TanStack Router**；升 **LWC v5** 删旧图并于 Phase 2 卸载 `recharts`；清 229 Glacier 引用与 45 行 `!important`；拆千行巨石组件 |
| **前端死代码与客户端跳转** | **35 个零可达死文件** (`11,312 LOC`) + 3 个闪屏跳转页 | **彻底退役** | 低 / S | 物理删除 35 死文件（`FormalSignalsAndVirtualAccountPanel`、`Ml5YearWorkbenchPanel`、死 `features/trend/*` 与 `features/workbench/*` 等） |
| **遗留云端 / Edge / SaaS 栈** | `cloudflare-*.mjs` (10,342L)、`src/{db,mastra,app/api/{auth,cron,mastra}}`、8 云 npm 依赖、`storage/{r2,edge,showcase,parquet_lake}`、`sync/`、`worker.py`、`onchain/`、`adapters/` | **彻底退役** | 中 / M | 物理移出 **`19,129+ LOC`** 云端与边缘代码及 8 个 SaaS 依赖，同步清理 `backend/quantpilot_local.spec` 无用二进制 |

### 5.2 仓库文档权威治理计划

为杜绝旧文档误导开发与智能体，2.0 启动后同步执行文档清理：
- **保留并升级为 2.0 权威文档**：`AGENTS.md`（升级 v2 零主观分与本地优先宪章）、`README.md`（围绕本地桌面 2.0 重写并删虚假“legacy 只读”表述）、`docs/README_GUIDELINES.md`、`docs/PO3结构位说明.md`、`docs/v2_architecture/*`（2.0 总蓝图与分卷）。
- **合并升级**：将 `docs/design/approved/`（修正 `8 nav items` 笔误与全云端副标）、`UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md`（去除云端营销语）、`REFACTOR_CLOUDFLARE_LOCAL_DATA_PLAN.md`（仅保留合规分层与 `toolkits_v2` 避坑）及 `PRODUCT_REBUILD.md` 的有效规则合入 2.0 体系。
- **归档至 `docs/archive/`（标注历史只读）**：`ROADMAP.md`、`HANDOFF_2026-12-12.md`、`V45_*` / `V46_*`、`docs/audit/00–50`、`docs/qp38`、`docs/qp50`、`docs/design/approved/S4-*` 与 `实施记录.md`。
- **物理退役删除**：`docs/UI_UX_DESIGN_SPEC.md`（旧 Glacier 10 页规范）、`docs/NEXT_IMPROVEMENT_PLAN.md`（全云公开站方案，先迁移 `RC-06` 等 3 项代码修复）、`docs/DEPLOYMENT.md`（全云部署）、`docs/GEMINI_顾问提示词.md`、`docs/design/approved/reference/`（14 MB 旧 Glacier 样图）与 `docs/screenshots/01–33*.png`（31.17 MB 旧 Glacier 截图，单此项即回收 `~45 MB` 仓库体积）。

---

## 6. Phase 0 硬前置清债清单（`V-01..V-08`）与分阶段实施路线图

### 6.1 Phase 0 不可跳过清债门禁（`V-01..V-08` · 预计 3–4 人日）

> **硬性规则**：以下 8 项现网统计与会计真实性债务未全部清零并通过 CI 验证前，严禁合入任何 2.0 新策略或 UI 特性 PR。

| 编号 | 现网验证债务（已核实） | 强制状态标签 | Phase 0 清零动作与自动化门禁 |
| :-: | :--- | :--- | :--- |
| **V-01** | `strategy_validations.id=1`（`rsi_reversion@v2` SPY）存有 Wilder 修复前不可复现 `+110.78% OOS / +2,133%` 全样本（实算 `+0.08% / -6.12%`） | `NON_REPRODUCIBLE_HISTORICAL` | DB 迁移降级为 `REVOKED_NON_REPRODUCIBLE`；所有验证记录强绑定 `code_hash + indicator_manifest_hash + dataset_sha256`，失配自动失效 |
| **V-02** | 冻结 12 阶机构级门槛下，真实 NVDA 6 核心家族 **`0/6` 通过前向验真** | `UNVALIDATED_RESEARCH_CANDIDATE` | UI 诚实呈现 `0/6 Validated`，严禁调低 `DEFAULT_FROZEN_THRESHOLDS` |
| **V-03** | `engine_deployments` #1–10 创建于 12-07 却含 11-16 起 80 笔回填单（仅 ~2–3 天真实前向），且 Stage 11 只查 0 行 `shadow_sessions` | `BACKFILL_CONTAMINATED_NOT_FORWARD` | 新增不可变 `execution_origin` 字段，历史回填全标 `BACKFILL` 排除出 Stage 11；Stage 11 切入统一账本 `SHADOW_VIRTUAL` 并退役空 `shadow_*` 表 |
| **V-04** | `backend/engine/shadow_fleet_benchmarks.json`（3,188L）为静态历史回测（零前向），且 3/10 策略 WARN/FAIL | `HISTORICAL_BACKTEST_NOT_FORWARD` | 禁止作为运行态业绩展示；绑定 `strategy_code_manifest.json` 哈希自动过期 |
| **V-05** | 双因子库（20 vs 12）缺 PIT 成分、行业中性化、借券费与 FDR 校正，且 20 因子路径未过 holdout 污染检查 | `METHODOLOGY_GAP_EXPLORATORY_ONLY` | 现有结果标 `EXPLORATORY_SURVIVORSHIP_BIASED` 且默认 Long-Only 扣费净值；后续合并至统一 Polars Factor Lab 补齐行业中性与 BH-FDR |
| **V-06** | 4 个独立复算/因果脚本（`verify_{indicators,backtest,ledger}_independent.py`, `verify_factor_causality.py`）均未接入 CI | `UNENFORCED_VERIFICATION_GATE` | 全部 4 个脚本以离线确定性夹具写入 `.github/workflows/ci.yml` 设为 PR 必过门禁 |
| **V-07** | `RC-06`：`portfolio_backtester.py:251` 硬编码 `cash_buffer=0.0` 并缺换手/整手约束致 `consistency.same=false` | `RUNTIME_CONSTRAINT_GAP` | 完整 `PortfolioSpec` 约束链贯通预览、回测与模拟盘，回归断言 `consistency.same == true` |
| **V-08** | `POST /api/signals/confirm-order`（`api/signals.py:411`）与 `cash_parking.py`（568L）硬编码 `\$1 + 5bps` 绕过 `execution_model.py`；US `1h` 成交量比 `1d` 低 15–19% | `ACCOUNTING_AND_DATA_LEAK` | 物理删除 `/api/signals/confirm-order`（返 404/410）；`cash_parking.py` 与 `robustness.py` 接入 `execution_model.py`；BarIdentity 显式披露跨周期成交量差异 |

### 6.2 分阶段实施路线图（Phase 0 → Phase 3）

| 阶段 | 建议周期 | 核心工程交付物 | 阶段退出硬门禁（DoD） |
| :--- | :---: | :--- | :--- |
| **Phase 0：止血清债与主仓瘦身** | 第 1 周（3–5 天） | 清零 `V-01..V-08`；物理删除 35 个前端死文件、`19,129+ LOC` 云端/Edge JS 引擎、8 个云 npm 依赖与 45 MB 旧 Glacier 截图；4 独立复算脚本入 CI | `check_indicator_singletons.py` **0 豁免**；4 个 `verify_*.py` CI 全绿；`POST /api/signals/confirm-order` 404/410；`consistency.same == true` |
| **Phase 1：Option B 运行时迁移与数据底座统一** | 第 2–3 周（10–12 天） | 前端迁 **Vite 6 + React 19 + TanStack Router**（`app://quantpilot.local` + `onBeforeSendHeaders` 注入 + `6+1` 路由）；Sidecar 退役 `_duckdb.abi3.so` 与 `plotly`/`PIL`/`botocore`/`psycopg2`/`ta`/`opentelemetry`（**保留 `lxml`**）；升级 26 列 `BarIdentity v2` + 单写守卫 + 5 源 US-First 网关 + 解耦 Sync/Scan + `--job-worker` 队列；统一 6 表复式账本 + Alembic 迁移 | 无 Next.js 进程，空闲 RAM `<=500 MB`，DMG `<=245 MB`；感知首帧 `<0.5s`，Sidecar `<=1.5s`；721 标本地扫描 `<=5s`；`yfinance` 0 `lxml` 报错；`verify_ledger_independent.py v2` 全绿 |
| **Phase 2：方向 C 工作台、LWC v5 图表、策略 IR 与 AI 合规闭环** | 第 4–6 周（15–18 天） | 落地方向 C 唯一令牌（清 229 Glacier + 45 行 `!important`）与零冲突 `keyboardRegistry.ts`；升级 **`QuantChartEngine (LWC v5)`** 并彻底卸载 `recharts`；`workspace-state.v2.json`（副窗上限 4 + `BroadcastChannel`）+ `ReplayBarrierContext`；落地唯一 `StrategySpec v2 -> IR`、单一 `skfolio` 优化器、`NEAR` 评估器、退役级联与双轨记分卡；落地 SEC 4D PIT、Tier A 宏观合规、`OllamaLoopbackGuard`、3 表假设账本与彻底移除主观 3D/6D 决策标签 | 6 视口 × 深浅主题 Playwright 几何（Center `>=55%`）+ axe `0` 严重违规；`0` `recharts`/`echarts`；WS04/WS05 命中 `Jaccard == 1.0`；回放 E2E `0` 未来泄露；FRED 出境云 LLM `== 0` |
| **Phase 3：分发信任、只读 MCP 与可选 2c/2.5GB VPS 插件** | 第 7–8 周（7–10 天） | macOS Apple Silicon Bottom-Up 深度签名公证 + Windows 签名与真机验收；A34 沙箱恢复演练嵌入复式守恒门禁；本地只读/沙箱 MCP Server；可选 2c/2.5GB VPS 冻结包推送 + SHA-256 幂等拉取 + 7 态诚实心跳 + HTTP 422 准入保护 | `spctl` / SmartScreen 签名校验通过；VPS 2.5 GB 容器压测 0 OOM、超配 100% 返 `HTTP 422`；通过 M1–M3 产品验证门禁 |
