# 15. 独立技术验证实测报告与 PART 14 全维度验收矩阵

> **文档角色**：QuantPilot AI 2.0 独立实证基准档案与终验门禁规范（PART 14）  
> **实测硬件与环境**：Apple Mac mini M4（10 核 ARM64，16 GB RAM，macOS 26.2 / Darwin 25.2.0）；Python `3.12.13`（`duckdb 2.0.1`、`polars 2.2.0`、`pyarrow 26.0.1`、`pandas 3.1.2`、`yfinance 1.8.0`、`requests 2.34.2`、`fastapi 0.165.2`、`uvicorn 0.55.0`）；Electron `35.7.5` / `electron-builder 26.0.12`  
> **证据铁律**：本文严格区分 **`[已实测基线]`**（2026-12-13 在本机真实冻结 `.dmg`、隔离 `/tmp` 数据集与实时网络接口上跑出的原始数据）与 **`[2.0 验收硬目标]`**（Round 2 仲裁锁定的 GA 放行门槛），绝不以推算冒充实测。

---

## 1. Mac mini M4 实机桌面安装包基准与端到端实测（`v4.6.0` 基线）

### 1.1 冻结 `.dmg` 体积构成与 5× 冷启动实测

测试对象：`QuantPilot-AI-4.6.0-mac-arm64-INTERNAL_TEST_BUILD.dmg`（安装包 `349.9–352 MB`，解包 `.app` **`1.02 GB`**，由 `python-sidecar` `605 MB` [59.5%] + `Electron Frameworks` `244 MB` [24.0%] + `next-standalone` `154 MB` [15.1%] + `LICENSES.chromium.html` `12 MB` + `app.asar` `88 KB` 构成；内置冻结 `quantpilot-local-api` v4.6.0 / Python 3.12.13）。

| 冷启动轮次 | 首次初始化 (`first_init`) | Python API 就绪 (s) | Next Web 就绪 (s) | 总冷启耗时 (s) | Sidecar 常驻 RSS (MB) | Next.js Node RSS (MB) |
| :---: | :---: | --: | --: | --: | --: | --: |
| **Run 1** | `true` | `3.004` | `0.083` | **`3.092`** | `354.0` | `234.7` |
| **Run 2** | `false` | `2.378` | `0.071` | **`2.454`** | `349.8` | `243.7` |
| **Run 3** | `false` | `2.481` | `0.069` | **`2.554`** | `350.0` | `243.4` |
| **Run 4** | `false` | `2.476` | `0.074` | **`2.553`** | `351.2` | `253.8` |
| **Run 5** | `false` | `2.503` | `0.073` | **`2.579`** | `351.3` | `253.6` |
| **基线汇总** | 5× 连续冷启 | `2.378–3.004 s` | `0.069–0.083 s` | **`2.454–3.092 s`** | **`~350 MB`**（峰值 `401.2 MB`） | **`~245 MB`**（加 Electron 共 **`750–850 MB`**） |
| **2.0 目标（Vite SPA + 瘦身 Sidecar）** | 异步骨架屏 + 惰性导入 + `user_version` | `< 1.3 s` | **`0 s`**（无 Node 进程） | **`< 2.0 s`（目标 `1.1–1.5 s` / 首帧 `< 0.5 s`）** | `~220–260 MB` | **`0 MB`**（合计空闲 **`<= 500 MB`**，DMG `~215–250 MB`） |

### 1.2 实机交互延迟、批量扫描与 8 步全链路验收记录

| 压测 / 验收项目 | `v4.6.0` 安装包实测值 `[已实测基线]` | 2.0 工程诊断与目标 `[2.0 验收硬目标]` |
| :--- | :--- | :--- |
| **单标冷加载（1d / 4h）** | 1d **`800.56 ms`** / 4h **`785.17 ms`** | 首次网络回补/预热，本地缓存后回落至毫秒级 |
| **30× 缓存 1d 标的切换** | 中位 **`11.03 ms`** · p95 `12.46 ms` · min `9.61 ms` · max `12.52 ms` | 达标；2.0 保持中位 `< 15 ms`、p95 `< 25 ms` |
| **30× 缓存 4h K 线加载** | 中位 **`3.90 ms`** · p95 `5.59 ms` · min `3.47 ms` · max `787.49 ms`（首轮冷毛刺） | 达标；2.0 通过预暖消除冷毛刺 |
| **30 标自选池扫描（冷 / 暖）** | 冷 **`64.49 s`**（`64,490.9 ms`）/ 暖 **`7.23 s`**（`7,226.5 ms`） | 瓶颈在于热路径同步联网与逐标 Pandas；2.0 解耦 Sync 与本地 Polars Scan，**500–721 标全池扫 `<= 5 s`** |
| **全 721 标宇宙扫描（历史基线）** | **`374–414 s`**（~6.5 分钟） | 2.0 经 Polars 本地 Parquet 分块扫描压降至 **`<= 5 s`**（硬上限 `<= 15 s`） |
| **已安装应用 8 步闭环实测** | (1) 搜索 `NVDA`（721 目录）；(2) 1d 501 根 / 4h 126 根（RTH `09:30`/`13:30`）；(3) 单标 1d 回测 `1,201.4 ms`（26 笔），Core-6 竞技场 `2,941.4 ms`（**`validated=0, eliminated=6`**, `HOLDOUT_CONTAMINATED`）；(4) 离线研究（`llm_status=not_configured`，含多空观点与 3 条事前验尸）；(5) 告警零误增 + 冻结 2 条记分卡；(6) A06 手工导入幂等（`reimport_added_fills=0`, `equity=1010.0`, 标签 `未归因`, 带 `replay_cutoff_utc` 深链 HTTP 200）；(7) 断网重启持久化通过（API `2.491s`, 认证边界返回 HTTP `403`）；(8) **独立账本复算 `verify_ledger_independent.py`**：`returncode=0`, `ok=true`, **`deployments=10, manual_accounts=1, fail_count=0, warn_count=0`** | 2.0 将该 8 步闭环升级覆盖 6 表复式账本、`ReplayBarrierContext` 0 未来泄露、LWC v5、Ollama 零出境与 4 独立脚本 CI 强制阻断 |

---

## 2. 列式分析引擎实测：DuckDB 2.0 vs Polars 2.2 vs Pandas 3.1

测试数据集：在 `/tmp` 隔离目录独立子进程测量（`ru_maxrss` 精确峰值 RSS）：
- **实盘美股 20 标 `1h` 集**：`20` 个分区文件、`8,932` 行 float64 Parquet（`565.7 KB`），50-bar 预热后有效产出 `19` 标（`NVDA 1h` 仅 21 行被预热规则诚实过滤）。
- **桌面扩展目标 500 标 × 5 年日线集**：`500` 个单标文件、**`630,000` 行**（`42.03 MB` zstd Parquet），每标计算 `SMA20`、`SMA50`、20 日波动率、`ATR14`、`RSI14` 并按动量截面百分位排序。

| 引擎 / 组合方案 | 冷导入耗时 | 基础 RSS | 单标下推 (`AAPL 1h`) | **20 标 1h 全扫+指标** | 500 标单标下推 | **500 标×5 年全扫+指标 (630k 行)** | **独立进程峰值 RSS** | Sidecar 未压缩增量 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Polars 2.2.0（Lazy `scan_parquet` + 原生 Wilder EWM）** | `143.3 ms` | `54.8 MB` | `0.620 ms` (p95 `1.10`) | `6.43 ms` (p95 `8.27`) | **`0.625 ms`** | **`68.69 ms`** (p95 `87.7`) | `511.9 MB` *(全量未分块)* | `142.0 MB` (+PyArrow `121.3 MB`) |
| **Polars 2.2.0（`engine="streaming"`）** | `73.8 ms` | `54.6 MB` | `0.640 ms` (p95 `0.73`) | **`5.94 ms`** (p95 `7.38`) | `0.660 ms` | **`70.02 ms`** (p95 `75.1`) | `513.1 MB` *(全量未分块)* | 同上 |
| **DuckDB 2.0.1（SQL 窗口下推）** | `78.1 ms` | `35.0 MB` | **`0.593 ms`** (p95 `0.81`) | `7.84 ms` (p95 `9.26`) | `0.691 ms` | `217.31 ms` (p95 `222.2`) | `262.3 MB` | **`+48.34 MB`** (`_duckdb.abi3.so`) |
| **DuckDB 2.0.1（`memory_limit=256MB`）** | `45.5 ms` | `35.0 MB` | `0.592 ms` (p95 `1.11`) | `8.48 ms` (p95 `9.11`) | `0.683 ms` | `225.42 ms` (p95 `278.2`) | `273.4 MB` | `+48.34 MB` |
| **Pandas 3.1.2 + PyArrow（逐文件循环）** | `275.7 ms` | `95.2 MB` | `0.763 ms` (p95 `1.58`) | `28.13 ms` (p95 `31.11`) | `0.767 ms` | `753.27 ms` (p95 `794.8`) | `118.6 MB` *(串行释放)* | `18.0 MB` + `121.3 MB` |
| **DuckDB → Arrow → Polars（双引擎桥接）** | `92.9 ms` | `61.2 MB` | — | `8.77 ms` (p95 `10.27`) | — | `113.27 ms` (p95 `123.4`) | **`708.5 MB`（双池叠加陷阱！）** | `311.6 MB` |

**实证驱动的 ADR-06 架构裁决依据**：
1. **Polars 2.2 全面胜出**：500 标 × 5 年（63 万行）仅 **`68.69 ms`**（比 DuckDB 快 **3.2×**、比 Pandas 快 **11.0×**），500 标单标下推 **`0.625 ms`** 反超 DuckDB（`0.691 ms`），且原生 `ewm_mean(alpha=1/14, adjust=False)` 精确复现 `quant_core` Wilder 递推平滑。
2. **根除 `708.5 MB` 双池陷阱与 `48.34 MB` 冗余二进制**：DuckDB Buffer Pool 与 Polars Rayon 池叠加触发 `708.5 MB` 峰值 RSS；2.0 正式从桌面 Sidecar 与 VPS **物理退役 DuckDB**，统一 OLAP 于 **Polars 2.2 + PyArrow 26**，且跨标批量扫描强制按 **`<=100` 标/批分块** 执行，将峰值 RSS 锁死在 **`<= 320 MB`**。

---

## 3. SQLite WAL vs DELETE 并发读写实测（M4 NVMe）

配置：`PRAGMA busy_timeout=30000; PRAGMA temp_store=MEMORY; PRAGMA cache_size=-64000;`（WAL 配 `synchronous=NORMAL`，DELETE 配 `synchronous=FULL`），写事务统一 `BEGIN IMMEDIATE`。

| 并发压测场景 | SQLite **WAL**（2.0 锁定） | SQLite **DELETE**（默认） | 实测工程收益 |
| :--- | :---: | :---: | :--- |
| **单事务批量写 `10,000` 行** | `14.61 ms` (`684,527 rows/s`) | `13.92 ms` (`718,488 rows/s`) | 持平（~70 万行/秒） |
| **突发并发（1 写×500 提交 + 4 读×1,000 查询）** | 写 **`1,905.9/s`** / 读 **`15,247.0/s`** | 写 `1,433.5/s` / 读 `11,467.9/s` | 读写吞吐同时提升 **`+33%`** |
| ↳ 写延迟 `p50 / p95 / p99` | **`0.172 / 0.388 / 0.630 ms`** | `0.198 / 0.813 / 1.782 ms` | 写尾延迟 `p99` 下降 **`2.8×`** |
| ↳ 读延迟 `p50 / p99 / Max` | **`0.223 / 0.854 / 1.568 ms`** | `0.163 / 1.514 / 65.919 ms` | 彻底消灭 **`65.9 ms`（42×）读阻塞尖峰** |
| **重事务竞争（1 写持锁 `5ms`×40 + 6 读轮询）** | 读 `p95` **`1.687 ms`** / `p99` **`2.091 ms`** / 写 `p99` **`7.435 ms`** | 读 `p95` `3.820 ms` / `p99` `4.441 ms` / 写 `p99` `9.652 ms` | 写锁期间 UI 读 p99 稳守 `< 2.1 ms`，**0 锁错误** |
| **`PRAGMA wal_checkpoint(TRUNCATE)`** | **`0.011 ms`（11 μs）** | N/A | 退出/空闲回收 WAL 零卡顿；峰值 RSS **`25.47 MB`** |

---

## 4. 9 / 9 免费金融数据源实时探针实测总表

> **实测窗口**：`2026-12-13T03:50:12Z` – `2026-12-13T03:51:08Z`（总耗时 `56 s`，网络端 HTTP `Date: Sun, 13 Dec 2026 03:50:13 GMT`）；运行环境 Python `3.12.13`（`yfinance 1.8.0` / `pandas 3.1.2` / `requests 2.34.2`；`akshare`/`baostock`/`ccxt` 本机未安装如实记录）。

| # | 探针 ID & UTC 时间戳 | 实测接口 / 方法 | 状态 & HTTP | 实测耗时 (ms) | 行数 / 实体 | 实测日期区间 | 捕获的关键工程陷阱与 2.0 架构应对 |
| :-: | :--- | :--- | :---: | --: | --: | :--- | :--- |
| **1** | `probe_01_us_security_master`<br>`03:50:17Z` | SEC `company_tickers.json` + `company_tickers_exchange.json` | **OK**<br>`200` | `1,872.6` / `2,946.4` | **10,338** | 活跃快照 `2026-12-13` | 0 缺 CIK/Ticker（Nasdaq 4,336 / NYSE 3,245 / OTC 2,550 / None 149 / CBOE 44 / TXSE 14）；**陷阱**：仅含活跃申报公司、无退市历史 → 强制计算并披露 `survivorship_coverage_ratio` |
| **2** | `probe_02_us_daily_bars`<br>`03:50:24Z` | `yfinance(2y, 1d, auto_adjust=False)` + Stooq CSV (`NVDA`/`SPY`/`AAPL`) | **OK** *(Stooq 0/3)*<br>`200` | `6,979.2`（总）<br>yf `1,671/317/315`<br>stooq `845/854/838` | **1,503**（每只 501；Stooq `0`） | `2024-12-12` ~ `2026-12-11` | `yfinance` 3/3 完美（0 空值、0 OHLC 违规、含 8 条分红）；**致命陷阱**：Stooq 0/3 返回 HTTP 200 JS 反爬校验页（0 行）→ **永久将 Stooq 移出自动源链** |
| **3** | `probe_03_us_intraday_60m_4h`<br>`03:50:26Z` | `yfinance(730d, 60m, prepost=False)` + RTH 时段感知 4h 聚合 | **OK**<br>`200` | `2,160.6`（总）<br>NVDA `944.1` / SPY `404.2` | **10,105** 根 60m → 各 **1,446** 根 4h | `2024-01-17T14:30Z` ~ `2026-12-11T20:30Z`（1,059 自然日） | NVDA 5,054 / SPY 5,051 根 60m 无损聚合为 1,446 根 4h（0 盘外噪声、0 非法 OHLC）；**关键契约**：美股 6.5h RTH 含 `719` 根 2.5h 收盘短棒，必标 `session_type=RTH_PM_2H30M` + `is_shortened_close_bar=True` |
| **4** | `probe_04_sec_edgar_companyfacts`<br>`03:50:31Z` | `data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json` (`NVDA`) | **OK**<br>`200` | `4,348.0`（4.15 MB） | **627** US-GAAP 标签 | 核验期 `2025-01-26` ~ `2026-10-25` | **捕获 2 大经典 PIT 陷阱**：(1) FY2025 营收 `$130.497B` 在 FY2026 10-K（`2026-02-25`）比较栏重复出现，必须锁定 `first_filed_date=2025-02-26`；(2) FY2027 Q2/Q3 OCF 仅报 6M/9M YTD 累计（`$74.421B`/`$122.675B`），必须差分还原单季（`$24.077B`/`$48.254B`） |
| **5** | `probe_05_fred_and_treasury_macro`<br>`03:51:00Z` | FRED `fredgraph.csv` (`DGS10`/`VIXCLS`) + US Treasury v2 + CBOE CDN `VIX_History.csv` | **OK**<br>`200` | `29,346.3`（总）<br>FRED `12,979 / 11,560`<br>Treasury `2,077`<br>CBOE `1,669` | **35,922** 总行（DGS10 16,943 / VIXCLS 9,638 / CBOE 9,336 / Treasury 5,057 总） | DGS10 1962~`12-10`；VIX 1990~`12-11` | **捕获 3 项陷阱**：(1) FRED CSV 休市用 `.`（DGS10 723 处 / VIXCLS 302 处）必转 `NULL`；(2) CBOE CDN 快 7×、含完整 OHLC 且新鲜 1 天；(3) **FRED 条款禁 ML/LLM 训练 + `VIXCLS` 含第三方版权** → 2.0 强制 `ai_training_allowed=0` 隔离，云端 LLM 仅走 Tier A 官方直连 |
| **6** | `probe_06_cn_ashare_600519`<br>`03:51:01Z` | `yfinance('600519.SS')` + 腾讯 `sh600519 qfq` + Stooq `600519.cn` | **OK** *(Stooq 0)*<br>`200` | `1,371.9`（总）<br>yf `242.5` / 腾讯 `75.8` / Stooq `1,052.2` | yf **243** / 腾讯 **250** / Stooq `0` | `2025-12-02` ~ `2026-12-11` | `2026-12-11` 收盘价 `1542.00 CNY` 两源一致；**捕获 100× 成交量单位坑**：Yahoo `4,968,462 股` vs 腾讯 `49,685 手` → 接入层强制 `tencent_a_share * 100 -> shares` 与 100× 偏差入库阻断 |
| **7** | `probe_07_hk_0700`<br>`03:51:03Z` | `yfinance('0700.HK')` + 腾讯 `hk00700 qfq` + Stooq `700.hk` | **OK** *(Stooq 0)*<br>`200` | `1,182.1`（总）<br>yf `243.1` / 腾讯 `78.6` / Stooq `858.4` | yf **247** / 腾讯 **250** / Stooq `0` | `2025-12-08` ~ `2026-12-11` | `2026-12-11` 港股两源价格（`347.20 HKD`）与成交量（`18,779,440 股`）**1:1 完全吻合**；证实 Stooq 港股同样被 JS 拦截 |
| **8** | `probe_08_crypto_binance_and_coinbase`<br>`03:51:06Z` | `data.binance.vision` 月包 + `api.binance.com` REST + Coinbase `BTC-USD` | **OK** *(REST **451**)*<br>`200 / 451 / 200` | vision `1,471.5`<br>REST `819.5`<br>Coinbase `829.7` | vision **30** / Coinbase **350** | vision `2026-11-01~30`；Coinbase `2025-12-29~2026-12-13` | **捕获 3 项关键事实**：(1) `api.binance.com` 在受限出口返 **HTTP 451**；(2) `data.binance.vision` 2025+ 现货 ZIP 为 **16 位微秒时间戳**（`1795996800000000`）且属 **CC BY-NC-SA 4.0**；(3) 必须标 `SINGLE_EXCHANGE` 并用 Coinbase Public 补当日窗口 |
| **9** | `probe_09_coingecko_and_defillama`<br>`03:51:08Z` | CoinGecko `/coins/markets` + DefiLlama `/v2/chains` | **OK**<br>`200 / 200` | `2,013.1`（总）<br>CG `902.6` / DL `1,109.5` | **10** 币（26 字段）+ **426** 链 | 实时快照 `2026-12-13T03:49:53Z` | DefiLlama 免 Key 稳定返回 426 链 TVL（ETH `$32.66B`）；CoinGecko 无 Key 易限流，生产须配免费 Demo Key（30 req/min, 10k/mo）并强制界面署名 |

---

## 5. 可选 2 核 / 2.5 GB RAM VPS 负载上限与 OOM 防护矩阵

> **架构定位（ADR-02）**：100% 非强制可选插件（默认 `UNCONFIGURED` 零界面噪音）。仅部署 `Caddy v2 + 1 FastAPI + 1 systemd Python Worker + SQLite WAL + 2 GB Swap (vm.swappiness=10)`，**严禁部署 Next.js / PostgreSQL / Redis / Celery / DuckDB**，且**严禁 SQLite 双向文件同步**（仅允许单向不可变 `FrozenWorkerBundle` 推送 + SHA-256 幂等结果拉取）。

### 5.1 2,560 MB 物理内存静态预算与硬件保护

| 内存槽位 | 预算范围 | 操作系统 / 进程级硬保护机制 |
| :--- | :---: | :--- |
| Linux 内核 + systemd + SSH + Caddy v2 | `~280 MB` | 精简 Ubuntu Server，仅开放 443 |
| FastAPI 控制面（1 worker，惰性不加载 Polars/ML） | `~180 MB` | `systemd MemoryMax=320M` |
| **单进程 Python Worker（`concurrency=1`）** | **`~450–950 MB`** | **`systemd MemoryMax=1400M`**、`POLARS_MAX_THREADS=2`、强制 `<=100` 标/批分块、无 DuckDB 消除双池 |
| Linux Page Cache + 突发安全余量 | `~650–1,150 MB` | `2 GB` NVMe Swap 兜底；可用 RAM `< 350 MB` 时心跳自动切入 `DEGRADED_MEMORY_PRESSURE` 暂缓派发新计算 |

### 5.2 工作负载诚实准入与 HTTP 422 拒收矩阵

| 离机工作负载类型 | 2c / 2.5 GB 胜任判定 | 预估耗时与峰值 RSS | API 准入门禁策略 |
| :--- | :---: | :---: | :--- |
| 定时增量行情拉取与 Parquet 更新（`<=100` 标的） | **完全胜任** | `5–15 s/轮`，RSS `~300 MB` | 允许（默认） |
| 定时规则信号扫描 + A09 通知/日报推送（`<=100` 标的） | **完全胜任** | `< 1.5 s/轮`，RSS `~380 MB` | 允许（默认） |
| 影子盘（`SHADOW_VIRTUAL`）定时换仓与风控巡检 | **完全胜任** | `< 2 s/轮`，RSS `~350 MB` | 允许（默认） |
| 单标/小组合离机回测（`<=50` 标、`<=5` 年）或小网格（`<=40` 组） | **可胜任（单并发排队）** | `10–90 s`，RSS `~600–950 MB` | 允许（严格 `concurrency=1` 串行排队） |
| 全市场 500–3,000 标多因子 LightGBM 重训练 / 大规模进化（`>100` 试次） | **明确不能胜任（高 OOM 风险）** | 峰值易冲破 `1.8–3.5 GB` | **硬拦截返回 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`**，引导在本地 16 GB+ 桌面工作站执行 |

---

## 6. 独立机械验证工具链（Anti-Deception CI Harness）

为杜绝“主引擎既当裁判又当运动员”，QuantPilot AI 2.0 在 `.github/workflows/ci.yml` 中强制锁定 4 个零主引擎耦合的独立复算脚本与 4 道打包/安全静态守卫：

1. **`scripts/verify_indicators_independent.py`**：以纯参考数学实现独立核验 `quant_core/indicators.py` 与 `frontend/src/lib/indicators.ts`（Wilder RSI/ATR/ADX、SMA 种子 EMA、MACD、BB、Keltner），要求跨语言绝对误差 `< 1e-10`、预热期严格 `NaN`/`null`。
2. **`scripts/verify_backtest_independent.py`**：独立重放 `NEXT_OPEN` 撮合、四市场税费/滑点/T+1/整手与下级周期保守消歧，核对权益、已实现盈亏与成交笔数。
3. **`scripts/verify_ledger_independent.py`（v2，基于 `backend/security/ledger_audit_standalone.py`）**：零引擎依赖纯 SQL + Python 独立审计统一 6 表复式账本 5 大硬守恒（现金误差 `<=0.01`、0 超卖/负持仓、`UNVALUED` 与 `equity_complete` 诚实性、0 孤儿成交、0 跨 `book_type` 与 0 `BACKFILL` 混入 Stage 11），同时直接驱动桌面端 `/settings` **A34 沙箱恢复演练**。
4. **`scripts/verify_factor_causality.py`**：前缀截断与未来扰动审计覆盖统一 Polars Factor Lab 全部因子，`lookahead_flips == 0`。
5. **代码与产物硬守卫**：`scripts/security_scan.py`（零密钥/零个人路径）、`scripts/check_indicator_singletons.py`（**0 豁免项**）、`scripts/check_score_bands.py` + `check_no_subjective_score_in_engine.py`、`desktop/scripts/verify_bundle_hygiene.mjs`（禁 `.env`/`.db`/`playwright`/`duckdb`/`plotly`/`node_modules` 泄露入桌面包）。

---

## 7. PART 14 全维度发布验收矩阵（六大支柱 · 36 项硬门禁）

> **状态标记**：`[已验证基线]` = 当前 v4.6.0 已实测达标；`[部分/待清债]` = 基线存在缺口，已在 Phase 0–6 明确清债；`[2.0 新增硬门禁]` = 2.0 必须新达成的 GA 放行门槛。

### 支柱一：产品体验与视觉纪律（Product UX & Visual Discipline）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-01** | 锁定方向 C（Hybrid Workbench）深浅唯一令牌，清零 Glacier 与深色 `!important` 补丁 | ESLint/静态扫描 + `frontend/e2e/design` | `[部分/待清债]` 残留 229 处 `--glacier-*` & 45 行 `!important` | **0 处** `--glacier-*`、`0` 处 `.5px` 字号、`0` 处硬编码色值覆盖；深色统一 `#0B0F17/#141923` |
| **ACC-02** | 唯一 `6+1` 导航与规范路由，旧 5 组路由无损重定向无闪屏 | Playwright 路由别名 E2E | `[2.0 新增硬门禁]` 1.x 为 5+1 + 3 闪屏客户端跳转页 | `/screener→/market`、`/signals→/opportunities`、`/trading→/portfolio`、`/trend`、`/research/NVDA` 100% 精准直达无闪烁 |
| **ACC-03** | 全站几何常量一致（顶栏 `44px`、侧栏 `56/184px`、WS03 主图 `>=55%` 宽、顶部 Chrome `<=108px`） | Playwright 6 视口几何断言 | `[部分/待清债]` 仅过 1.x 4 视口 5+1；WS03 默认图仅 360px 高 | `1536×864`, `1440×900`, `1366×768`, `1280×800`, `1024×768`, `390×844` 全零横向溢出；四桌面视口主图 `>=55%`、`F` 键 `>=88%` |
| **ACC-04** | 全站主界面零主观 3D/6D 综合分，全面改用客观证据三元组 | DOM 回归 + `check_no_subjective_score_in_engine.py` | `[部分/待清债]` 1.x 仍用 3D/6D 评分与 19 处越界阈值 | WS01–WS06 主屏 0 主观总分标签；决策/排序/筛选 0 调用 `scoring/fusion.py`；6D 总分物理删除 |
| **ACC-05** | 全局零冲突键盘快捷键与无障碍合规 | `keyboardRegistry.test.ts` + `@axe-core/playwright` | `[2.0 新增硬门禁]` 存在 9 组跨页键位冲突 | 全站 0 快捷键碰撞、IME 100% 静默；7 页 × 6 视口 × 深浅主题 axe **0 critical/serious** |
| **ACC-06** | 唯一图表引擎 `QuantChartEngine (LWC v5)`，零 `recharts`/ECharts，60fps 无闪烁 | `package.json` 校验 + 图表 E2E 帧率测 | `[部分/待清债]` 3,058L 双旧图表 + 12 活跃 `recharts` | `lightweight-charts@^5`、`0 recharts`、`0 echarts`；图层/副图/主题切换 `0` 次 `chart.remove()`；Apple Silicon 拖动 `>=55–60fps` |

### 支柱二：数据质量、PIT 与合规（Data Quality, PIT & Compliance）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-07** | Phase 1–2 收敛 5 源 US-First 核心免费栈，永久移除 Stooq 自动源 | 每日 5 源健康探针 + 源码扫描 | `[部分/待清债]` `gateway.py` 4,722L 混 5 代源；Stooq 0/3 失效 | 5 核心源探针通过率 `>=98%`、月维护税 `<=4 hr/mo`、全仓 0 Stooq 自动调用 |
| **ACC-08** | 26 列 `BarIdentity v2` 单标 `RAW` Parquet + SQLite 唯一 Manifest + 单写入口封锁 | CI AST 写盘守卫 + Schema 单测 | `[部分/待清债]` 25 列缺 `available_at_utc`；曾遭外部写手回退 NVDA 1h | 100% 强制含 `bar_start/end/available_at_utc` 与 `session_type`；CI 拦截任何非 `LocalMarketStore.commit_bars()` 写 Parquet |
| **ACC-09** | SEC EDGAR 4 维 PIT 模型（防比较栏覆盖初报日 + YTD 差分单季还原） | `test_sec_pit_replay_accuracy.py` | `[2.0 新增硬门禁]` 1.x 仅拉 2 期且易被比较栏覆盖 | NVDA `as_of=2025-06-01` 精准输出 FY2025 `$130.497B`（`first_filed_date=2025-02-26`）；Q2/Q3 单季 OCF 差分误差 `<0.01%` |
| **ACC-10** | 跨源单位与微秒/缺口/幸存者偏差诚实治理 | 单位单测 + 覆盖率单测 | `[部分/待清债]` 腾讯 A 股 100× 坑、Binance 16 位微秒、缺幸存者覆盖率告警 | 腾讯 A 股 `×100` 校验阻断 100× 偏差；Binance 毫秒/微秒自适应 + `.CHECKSUM` 验签；`survivorship_coverage_ratio < 95%` 强制顶栏告警；披露 US 1h vs 1d 15–19% 成交量差 |
| **ACC-11** | FRED AI 训练禁令与第三方版权合规闸门 | `test_macro_llm_compliance_gate.py` | `[2.0 新增硬门禁]` 未拦截 FRED 外发云端 LLM/ML | FRED 序列锁 `ai_training_allowed=0`；云端 LLM 请求体与 ML 特征矩阵出现 FRED/第三方版权序列次数 **`== 0`** |
| **ACC-12** | 本地离线优先与 4 态网络降级诚实展示 | 断网飞行模式 E2E | `[已验证基线]` 断网重启持久化已过，缺显式 4 态胶囊 | 飞行模式 100% 跑通看图/回测/记账/假设；明确显示 `OFFLINE_CACHED` 快照时间戳，绝不填 0 伪造实时价 |

### 支柱三：策略质量与科学诚实（Strategy Quality & Scientific Honesty）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-13** | Phase 0 清零 `V-01..V-08` 历史验证债务 | Phase 0 CI 门禁套件 | `[部分/待清债]` `rsi_reversion@v2` 脏标 `VALIDATED`、RC-06 开、`/confirm-order` 存活 | `VALIDATED` 且 `code_hash` 失配数 `==0`；`consistency.same==true`；0 绕过 `execution_model.py`；诚实显示实际验真率（不降门槛） |
| **ACC-14** | 4 个独立复算脚本与 0 豁免指标单例锁入 CI | `.github/workflows/ci.yml` | `[部分/待清债]` 4 脚本未入 CI；JS 引擎占 18 处指标豁免 | 4 个 `verify_*.py` 全入 CI PR Gate 且负向篡改夹具必报错；`check_indicator_singletons.py` **0 豁免**；前后端指标误差 `<1e-10` |
| **ACC-15** | 唯一 `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot` 六端同源 | `test_ws04_ws05_ir_parity.py` + `test_shadow_backtest_exact_parity.py` | `[部分/待清债]` 7 路回测 + 3 份冲突 Spec + 双沙箱 | 回测第 $t$ 步与机会中心扫描 **`Jaccard == 1.0`**；回测与影子盘逐笔误差 **`< 1e-6`**；删旧胶水与双沙箱 |
| **ACC-16** | Priority 1–6 策略家族 + `H1-Free` PEAD 全部通过 S1/S2 零前视与 12 阶段门禁 | 12 阶段 `UnifiedStrategyVerifier` + `ThresholdTamperingError` | `[部分/待清债]` Core-6 仅测单标 `0/6`；原 H1 依赖不存在的免费 $\sigma_{\text{est}}$ | 全部模板 `lookahead_flips == 0`、`future_perturbation_violations == 0`；缺预期硬拒 `H1-Pro` 引导 `H1-Free`；冻结门槛不可篡改 |
| **ACC-17** | 统一 Polars Factor Lab 补齐中性化、FDR、借券费与 VIF 校验 | `verify_factor_causality.py` + Factor Lab 单测 | `[部分/待清债]` 双因子库（20 vs 12），缺行业中性化与 FDR | 单一 Polars 因子引擎；行业+市值中性化、Benjamini-Hochberg FDR、VIF `>5` 拦截、默认 Long-Only 扣费净值 |
| **ACC-18** | A09 6 元组幂等告警、`Near` 确定性距离与双轨记分卡 | `test_a09_alert_idempotency.py` + `test_near_proximity_determinism.py` + `test_scorecard_cohorts_and_non_overlap.py` | `[部分/待清债]` 5 路告警 11+ 表；A09 缺 `consumer_id`/`transition_type` | 100× 重放仅写 1 事件、0 重复推送；`RESEARCH_DRAFT` 写 `FORMAL` 返 403；`v1_legacy_12bar` 与 `v2_multi_h` 零混算；`N<10` 隐胜率 |
| **ACC-19** | `StrategyMortalityEngine` 自动退役向机会中心联锁冻结 | `test_retirement_opportunity_cascade.py` | `[2.0 新增硬门禁]` 退役与在途机会/止损未联锁 | 退役后 0 新 `FORMAL`、未确认 `TRIGGERED→EXPIRED`、**100% 保留活跃持仓 `RISK_STOP`**、历史记分卡与 `N_trials` 永不扣减 |

### 支柱四：AI 投研质量与隐私安全（AI Research Quality & Privacy）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-20** | 唯一 `EvidenceRef v2` 与防幻觉后置校验 | AI Brief / Verifier 单测 | `[部分/待清债]` 已落地 `<untrusted_data>` 与 `checked_evidence_refs`，缺 PIT/版权护照 | 全部财务与指标断言必须绑定 `EvidenceRef v2`（含 `available_at_utc`/`vintage_seq`/`pit_verified`），无依据断言拒答或显式标未证实 |
| **ACC-21** | 3 表不可变假设账本（立论冻结 vs 可编辑复盘归因） | Hypothesis API & SQLite Trigger 单测 | `[2.0 新增硬门禁]` 1.x 无独立 3 表假设账本 | 修改立论原文抛 `IMMUTABLE_THESIS_ERROR`；编辑盘后复盘不改 `frozen_judgment_hash`；删除 `SCORE_3D_BREACH` |
| **ACC-22** | 本地 Ollama 零 SSRF 白名单与云端隐私出境脱敏 | `test_ollama_ssrf_and_egress_guard.py` | `[2.0 新增硬门禁]` 1.x 禁全 loopback，未建 Scrubber 审计环 | 仅 `local_research` 放行字面 `127.0.0.1:11434`、禁重定向、验 `/api/tags` 指纹；云端请求 0 持仓/余额/密钥/路径泄漏并留存最近 10 次审计环 |
| **ACC-23** | NL-to-Strategy 严格限 L1 `dsl_ast` + 量纲/因果编译守卫 | NL 编译器安全单测 | `[2.0 新增硬门禁]` 1.x 未统一量纲静态校验 | 严禁 NL 产任意 Python 代码；`rsi_14 < 0.7`、`shift(-1)` 编译期 100% 拦截；永久锁 `RESEARCH_DRAFT` |
| **ACC-24** | 全局 `ReplayBarrierContext` 零未来泄露与 LLM 参数记忆诚实披露 | 全终端回放 E2E（主图+双图+副窗+右 Dock+Copilot） | `[部分/待清债]` 仅主图有基础 `replaySlice` | 截点 `T` 后 0 条数据进入主图/副图/副窗/财报/Copilot；非 PIT 源触发 Fail-Closed 遮罩；回放态硬禁下单意图；Copilot 顶部常驻参数记忆诚实声明 |

### 支柱五：桌面软件工程质量（Desktop Software Quality）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-25** | 彻底移除 Next.js Standalone 与 DuckDB/无用二进制，保护 `lxml` 与 `skfolio` | `verify_bundle_hygiene.mjs` + 冻结二进制自检 | `[部分/待清债]` `.app` 1.02 GB、DMG 350 MB、含 154M Next + 48M DuckDB + `playwright` 泄露 | `0` Next 进程、`0 node_modules`、`0 duckdb`/`0 plotly`；前端 `<8 MB`；DMG `<=265 MB`；冻结 Sidecar 实测 `yfinance` 0 `lxml` 错误且 `skfolio` HRP/CVaR 权重和误差 `<1e-9` |
| **ACC-26** | 5× 安装包冷启动与内存上限达标 | M4 真机 5× 冷启自动化脚本 | `[部分/待清债]` 5× 冷启 `2.45–3.09 s`，空闲 RAM `750–850 MB` | 5× 冷启均 **`< 2.0 s`**（目标 `1.1–1.5 s`，骨架屏感知首帧 `< 0.5 s`）；空闲总 RSS **`<= 500 MB`** |
| **ACC-27** | 大池本地扫描与重计算并发隔离（零 UI 卡顿） | 500/721 标扫描 + 双 `--job-worker` 并发压测 | `[部分/待清债]` 30 标冷 64.5s / 暖 7.23s；721 标 374–414s；GIL 共享 | 500–721 标本地 Polars 扫 **`<= 5 s`**（100 标分块峰值 RSS `<= 320 MB`）；双 `--job-worker` 重回测期间 K 线接口 p99 **`<= 30 ms`**；取消 3s 内 `SIGKILL` |
| **ACC-28** | 跨平台 0 孤儿进程退出与崩溃自愈 | `kill -9` 主进程压测（macOS + Windows） | `[部分/待清债]` macOS 进程组正常关闭已测，缺 Python Watchdog 与 Win Job Object | `kill -9` 主进程后 3s 内 **0 残留 Python 进程**；异常崩溃指数退避重启并原子标 `INTERRUPTED_BY_RESTART` |
| **ACC-29** | `workspace-state.v2.json` 多窗持久化与跨窗因果同步 | Electron 多窗拔屏恢复 + `BroadcastChannel` E2E | `[部分/待清债]` 仅主窗持久化，重启丢失副窗且无跨窗同步 | 主窗 + 最多 4 副窗 150ms 错峰恢复、拔屏 100% 钳位回可见区；跨窗十字线与回放锁同步 `<16ms` |
| **ACC-30** | macOS arm64 签名公证就绪与 Windows x64 真机安装验证 | `spctl --assess` + Win x64 真机验收报告 | `[部分/待清债]` 仅未签名 macOS arm64 内部包，Win 未真机实测 | GA 包通过 macOS Bottom-Up `codesign` + `notarytool` 与 Windows 签名及真机全闭环；未签构建维持 `INTERNAL_TEST_BUILD` fail-closed |

### 支柱六：投资与会计安全（Investment & Accounting Safety）

| ID | 验收要求 | 自动化测试 / 验证命令 | 当前 v4.6.0 基线状态 | QuantPilot AI 2.0 硬性放行目标 |
| :---: | :--- | :--- | :--- | :--- |
| **ACC-31** | 数据库级实盘硬锁与物理消除旁路下单 | Schema 约束测试 + 端点回归 | `[部分/待清债]` 应用层 `TRADING_LIVE_ENABLED=false`，但 `/confirm-order` 仍活 | `accounts.live_execution_locked_off = 1` DB `CHECK` 约束；`POST /api/signals/confirm-order` 物理删除（404/410）；顶栏常驻不可伪造 `模拟模式 · 实盘关闭` |
| **ACC-32** | 6 表不可变复式账本与四 `book_type` 绝对隔离 | `test_unified_ledger_invariants.py` + `verify_ledger_independent.py v2` | `[部分/待清债]` 5 路账本脑裂；10/10 虚拟部署 0 误差但 25 条孤儿成交 | 统一 6 表 5 项守恒 0 FAIL；跨 `book_type` 聚合返 400；`SHADOW_VIRTUAL` 仅计 `FORWARD`；缺价诚实标 `equity_complete=0` + `UNVALUED` |
| **ACC-33** | 三态归因与 `UNATTRIBUTED(NULL)` 硬隔离出策略死亡评估 | `test_unattributed_isolation.py` | `[部分/待清债]` A06 已标 `未归因`，但缺三态防事后伪造锁 | 手工未归因成交恒存 `NULL` 独立行展示；`UNATTRIBUTED`/`ATTRIBUTED_DEVIATED` 0 污染策略记分卡与死亡引擎；禁止事后篡改为 `ATTRIBUTED_STRICT` |
| **ACC-34** | A34 桌面备份与复式守恒沙箱恢复演练 | A34 篡改夹具 API & UI 测试 | `[2.0 新增硬门禁]` 原仅验 SHA-256 与 `PRAGMA integrity_check` | 沙箱演练必须全过 `SHA-256 → integrity_check → Schema → 5 项复式守恒`；脏账硬禁用热替换并返 `422 LEDGER_CONSERVATION_FAILED`，原库零触碰 |
| **ACC-35** | 唯一组合优化与 `execution_model.py` 换手一致性 | `test_rc06_portfolio_constraint_parity.py` + AST 检查 | `[部分/待清债]` 双份 `skfolio`；`RC-06` `same=false` | 单一 `portfolio_optimizer.py`（AST 强制）；配置预览/回测/模拟 `consistency.same == true`；无解显式返 `INFEASIBLE` 冲突约束 |
| **ACC-36** | 可选 2c / 2.5 GB VPS 零双写与过载硬门控 | 2.5 GB 容器压测 + 过载单测 | `[2.0 新增硬门禁]` 尚无单向冻结包 VPS 插件 | 未配置默认 `UNCONFIGURED` 0 噪音；零 SQLite 双写；SHA-256 幂等验签；100 标压测 0 OOM；超配 100% 返 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA` |

---

## 8. QuantPilot AI 2.0 Mac mini M4 实机重构成果实测记录（`2026-12-13`）

> **验证对象**：本机全新构建的 `desktop/release/mac-arm64/QuantPilot AI.app`（`Electron 35.7.5` + `Vite 6.4.6` SPA `app://quantpilot.local` + 冻结 `quantpilot-local-api` Python `3.12.13`）及全栈实时回归套件。所有数据均为 `2026-12-13` 实机实测，未达绝对目标处如实标注。

| 验证维度 | `v4.6.0` 基线实测 | **QuantPilot AI 2.0 实机实测** | 变化与诚实备注 |
| :--- | :---: | :---: | :--- |
| **前端静态产物（`frontend-dist`）** | `154 MB`（`4,030` 文件，Next.js Standalone） | **`1.1 MB`**（Vite 6 SPA，0 `node_modules`） | **`-99.3%`**；独立 Node 进程归零（省 `~245 MB` RAM） |
| **冻结 Python Sidecar（`python-sidecar`）** | `605 MB`（含 DuckDB/Plotly/ta/Pillow） | **`443 MB`**（含 `lxml 6.2.1`/`skfolio 1.15.10`/`polars 2.2.0`，0 DuckDB/0 Plotly/0 `ta`/0 Arrow Flight） | **`-162 MB`**；`--self-check` 全模块 `ok: true`；`verify:bundle` `2,266` 文件 0 违规 |
| **解包 `.app` / `.dmg` / `.zip`** | `1.02 GB` / `350 MB` / — | **`663 MB`** / **`240 MB`** / **`242 MB`** | `.app` **`-357 MB (-35.0%)`**，精准落入 `620–680 MB` 目标（精简 52 个未用语言包 + 嵌入 `960 KB` Apple-HIG 图标）；`.dmg` **`-110 MB (-31.4%)`**；未签内部测试包保持 `INTERNAL_TEST_BUILD` fail-closed |
| **5× 冻结 Sidecar 冷启动与空闲 RSS** | `2.454–3.092 s` + Node `~245 MB` | **`1.163–1.255 s`**（首启 `1.255 s`），空闲 Sidecar **`215.8 MB`** + Node **`0 MB`** | 首启提速 **2.5×**，精准落入 `1.1–1.5 s` 目标；空闲 Sidecar 减重 `-140 MB` |
| **真机打包 `QuantPilot AI.app` 实启 E2E** | 未测 `app://` 协议与沙箱 Preload | 首窗 **`1.70 s`**、`app://quantpilot.local/` 完整壳就绪 **`1.82 s`**（`< 2.0 s` 达标），`sandbox: true` Preload 正常、5/5 鉴权接口 200、0 报错、退出 0 孤儿 | 实机捕获并根治 `sandbox: true` 下相对 `require("./channels")` 缺陷并补防回退单测 |
| **`kill -9` 父进程零孤儿看门狗** | 缺 Python Watchdog | **`0.166 s` 自动退出（0 孤儿）** | 远优于 `< 3.0 s` 门禁 |
| **500 标 × 5 年（63 万行）分块 Polars 扫描** | `374–414 s`（旧全池）；DuckDB+Polars 峰值 `708.5 MB` | **`67.73 ms`**，子进程峰值 RSS **`197.45 MB`** | 远优于 `<= 5 s` 与 `<= 320 MB` 硬门禁 |
| **本地真实投研数据湖（免费官方源）** | 仅 13,576 行（US 1d 仅 1 标），无 SEC PIT | **`60,049` 行 Parquet（29 标，21 美股 5Y `1d` 0 缺口 + `4h` RTH + 港/A/加密）+ `5,676` 条 4D SEC EDGAR PIT（8 只核心美股）** | 支持纯离线飞行模式全功能研究与回放 |
| **6 视口 × 深浅主题 × `@axe-core/playwright`** | 仅旧 4 视口 5+1 | **`50 / 50 PASS`**（`1536×960`/`1440×900`/`1366×768`/`1280×800`/`1024×768`/`390×844` 零溢出、顶栏 `44px`、侧栏 `184/56px`、主图 `>=55%`、5 组旧路由无闪烁重定向、**0 critical / 0 serious axe**） | 100% 达标 `ACC-01..ACC-06` |
| **全仓自动化测试与 10 项治理/独立复算门禁** | 4 验证脚本未入 CI、18 处指标豁免 | 后端 **`1,950+ PASS`**（含 `e2e_v45`、多标的 12 阶段验证、FTS5/Alembic/Win Job Object 与反主观分负向篡改单测）、前端 **`64/64 PASS`**、桌面壳 **`8/8 PASS`**；`security_scan` 0 问题、`indicator_singletons` 0 豁免、`score_bands` 0 违例、`check_no_subjective_score_in_engine.py` PASS、`noqa` **`49/50`**、`openapi_sync` 0 漂移（`349` 操作/`449` Schema）、4 项独立复算全部 PASS；全仓 `pyproject.toml`/`requirements.*`/生产代码 0 `duckdb` 残留 | 仍需外部条件完成的发版尾项：Apple Developer ID 证书公证（已备 `sign_and_notarize_mac.sh` 覆 361 个 Mach-O）、Windows x64 实体真机安装验收与 Stage 11 自然运行 `>=14` 交易日前向影子盘 |
