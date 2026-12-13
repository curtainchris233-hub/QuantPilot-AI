# QuantPilot AI 2.0 — 本地数据库、列式行情湖与不可变存储规范

> **文档编号**：`docs/v2_architecture/05_local_database_and_storage_spec.md`  
> **架构基线**：QuantPilot AI 2.0（经 Round 2 交叉评审仲裁锁定：`Arbitration 1.4 / 2.2 / 2.3 / 6.1 / 6.4 / 7.1 / 7.2 / 7.3`）  
> **实测硬件基线**：Apple Mac mini M4（10 核 ARM64，16 GB RAM），Python `3.12.13`（`polars 2.2.0`、`pyarrow 26.0.1`、`pandas 3.1.2`、`sqlite3` WAL）  
> **核心架构裁决**：**OLTP 与 OLAP 严格物理分离** — **SQLite WAL**（唯一事务、PIT 元数据、6 表复式账本与控制面，由 Alembic 线性迁移管理） + **单标的分区 Float64 `RAW` Parquet**（26 列 `BarIdentity v2` 时序事实层） + **Polars 2.2 + PyArrow 26**（唯一列式扫描与因子计算引擎）；**正式从桌面 Sidecar 与 VPS Worker 退役 `_duckdb.abi3.so`（`48.34 MB`）**，从物理上根除 `708.5 MB` 双内存池叠加 OOM 隐患。

---

## 1. 存储栈顶层架构与 Round 2 核心裁决

QuantPilot 1.x 在存储层存在四大结构性债务：(1) 本地 SQLite 与云端 PostgreSQL 混杂 70 张表、135 处方言分支与启动期 ad-hoc `ALTER TABLE` 慢探测；(2) 五套割裂模拟/虚拟账本并存，且存在孤儿成交与绕过 `execution_model.py` 的写入入口；(3) 同时打包 DuckDB (`48.34 MB`) + Polars (`142.01 MB`) + PyArrow (`121.27 MB`)，DuckDB 仅用于 2 个文件的简单 `read_parquet`，却潜藏 `708.5 MB` 双内存池叠加爆炸风险；(4) 存在 `parquet_lake.py`（`float32` 面板）与 `local_market_store.py`（25 列缺失 `available_at_utc`）双轨以及外部绕过写手导致的分区版本回退隐患。

QuantPilot AI 2.0 通过以下五项硬裁决彻底收口：

1. **极简双引擎（零中间件、零 DuckDB）**：OLTP/元数据/账本唯一收敛于 **SQLite WAL**；列式行情读/全市场选股扫描/因果因子计算唯一收敛于 **Polars 2.2 + PyArrow 26**；物理删除 `_duckdb.abi3.so` 并将 `backend/storage/local_market_store.py` 的 13 处 `_duckdb_select()` 替换为 `pl.scan_parquet().filter().select().collect()`，物理删除遗留 `backend/storage/parquet_lake.py`。
2. **单标的分区 `RAW` Parquet + 26 列 `BarIdentity v2`**：采纳单标的年度分区路径（零写放大、零 Compaction 运维税），升级 Arrow Schema 为 18 核心 + 8 血缘 = **26 列**（强制内含 UTC 微秒 `bar_start_utc`、`bar_end_utc`、`available_at_utc` 与 `session_type`），事实层永远只落盘未复权 `RAW` `float64`。
3. **单一事务 Manifest + 单写入口封锁**：所有 Parquet 快照清单唯一落库 SQLite `parquet_snapshot_manifests`（按需导出只读 JSON 审计副件）；CI AST 守卫封死除 `LocalMarketStore.commit_bars()` 之外一切直写 `<DATA_ROOT>/market_parquet/` 的路径。
4. **Alembic 线性迁移取代 ad-hoc `ALTER TABLE`**：建立确定性 Alembic 迁移版本链与启动期 `alembic_version` / `PRAGMA user_version` 快速校验，彻底消除启动阶段全表反射循环（冷启动直省 `400–700 ms`）。
5. **唯一 6 表不可变复式账本 + 物理 `book_type` 隔离**：统一承载 `SHADOW_VIRTUAL | LOCAL_PAPER | MANUAL_IMPORTED | BROKER_READONLY`，数据库级 `CHECK (live_execution_locked_off = 1)` 硬锁实盘开关，并由纯 SQL 独立审计引擎 `verify_ledger_independent.py v2` 守卫 CI 与桌面 A34 备份恢复演练。

```mermaid
flowchart TB
    subgraph Readers["统一计算与服务层 (FastAPI + --job-worker)"]
        API["FastAPI 控制面 (Uvicorn AsyncIO)"]
        SCAN["本地 Polars 扫描器 (<=100 标分块)"]
        WORK["隔离子进程 (--job-worker, os.nice=10)"]
        STORE["唯一写入口 LocalMarketStore.commit_bars()"]
    end

    subgraph SQLitePlane["Control Plane: SQLite WAL (<DATA_ROOT>/quantpilot.db)"]
        S1["数据网关与 PIT 元数据 (12 表 + parquet_snapshot_manifests)"]
        S2["统一策略快照 / 12 阶段验证 / 墓志铭 / 知识库 (7 表)"]
        S3["6 表不可变复式账本 (按 book_type 硬隔离)"]
        S4["统一信号 / A09 幂等告警 / 双轨记分卡 (3 表)"]
        S5["3 表不可变投资假设账本 (investment_hypotheses)"]
        S6["本地任务队列 / 工作区预设 / 可选 VPS 状态 (3 表)"]
    end

    subgraph ParquetPlane["Analytics Plane: Single-Symbol Float64 RAW Parquet"]
        P1["tier=raw/market=M/interval=IV/instrument=ID/year=YYYY.parquet"]
        P2["tier=derived_4h/market=M/instrument=ID/year=YYYY.parquet"]
        P3["options_eod/ & crypto_funding/"]
    end

    API <--> SQLitePlane
    WORK <--> SQLitePlane
    SCAN -->|"Zero-Copy scan_parquet (<=100 sym chunks)"| ParquetPlane
    SCAN -->|"小表元数据 <2ms 读入 Join"| S1
    WORK -->|"按 snapshot_id 不可变读取"| ParquetPlane
    STORE -->|"文件锁 + .tmp + fsync + os.replace"| ParquetPlane
    STORE -->|"单事务更新 Watermark & Manifest"| S1
```

---

## 2. M4 实机基准测试与退役 DuckDB 的定量依据

基于 Mac mini M4 独立子进程压测（真实美股 20 标 `1h` 分区 + 500 标 × 5 年 = `630,000` 行、`42.03 MB` zstd Float64 Parquet 扩展数据集，`resource.getrusage(RUSAGE_SELF).ru_maxrss` 实测峰值 RSS）：

### 2.1 列式引擎实测对比（Polars 2.2.0 vs DuckDB 2.0.1 vs Pandas 3.1.2）

| 引擎方案 | 冷导入耗时 | 基础 RSS | 单标下推 (`AAPL 1h`, 469 行) | 500 标单标下推 (`504` 行) | **500 标 × 5 年全扫 + Wilder 指标 (`630,000` 行)** | 独立进程峰值 RSS | Sidecar 磁盘增量（未压缩） | 架构裁决 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Polars 2.2.0 (`scan_parquet` + 原生 Wilder EWM)** | `143.3 ms` *(惰性导入)* | `54.8 MB` | **`0.620 ms`** (p95 `1.10`) | **`0.625 ms`** | **`68.69 ms`** (p95 `87.7`) | `511.9 MB` *(全量一次扫)* → **`<=320 MB`** *(100 标分块)* | `142.01 MB` (+ PyArrow `121.27 MB`) | **唯一 OLAP 引擎（胜出）** |
| **Polars 2.2.0 (`engine="streaming"`)** | `73.8 ms` | `54.6 MB` | `0.640 ms` | `0.660 ms` | **`70.02 ms`** (p95 `75.1`) | `513.1 MB` *(未分块)* | 同上 | 作为流式执行后端备选 |
| **DuckDB 2.0.1 (`memory_limit=256MB`)** | `45.5 ms` | `35.0 MB` | `0.592 ms` | `0.683 ms` | `225.42 ms` (慢 **3.2×**，无法无损写递推 Wilder EMA) | `273.4 MB` | **`48.34 MB`** (`_duckdb.abi3.so`) | **正式退役（省 48.34 MB）** |
| **DuckDB → Arrow → Polars 桥接** | `92.9 ms` | `61.2 MB` | — | — | `113.27 ms` | **`708.5 MB` (双内存池叠加爆炸!)** | `311.6 MB` 合计 | **严禁使用（物理根除）** |
| **Pandas 3.1.2 + PyArrow（逐文件循环）** | `275.7 ms` | `95.2 MB` | `0.763 ms` | `0.767 ms` | `753.27 ms` (慢 **11.0×**) | `118.6 MB` | `18 MB` + `121.27 MB` | 仅限单标胶水与 `skfolio`/`lightgbm` 边界 |

**四项定量结论**：
1. 单标的图表点查 Polars (`0.620 ms`) 与 DuckDB (`0.592 ms`) 差距仅 `0.028 ms`（500 标目录下单点查 Polars `0.625 ms` 甚至反超 DuckDB `0.683 ms`），瓶颈完全在 FastAPI JSON 序列化而非查询引擎。
2. 500 标 × 5 年全扫 + Wilder 指标计算 Polars 仅 **`68.69 ms`**，比 DuckDB 快 `3.2×`、比 Pandas 快 `11.0×`，且原生 `ewm_mean(alpha=1/14, adjust=False)` 精确复现 `backend/quant_core/indicators.py` Wilder 平滑。
3. 退役 `_duckdb.abi3.so` 立省 **`48.34 MB` 未压缩体积（DMG 降约 `16 MB`）**，并彻底消灭 `708.5 MB` 双池峰值 OOM 陷阱；小元数据（如 10,338 行 `instruments` 或 PIT 财务表）从 SQLite 读入 Polars 耗时 `< 2 ms`，完全无需 DuckDB `ATTACH sqlite`。
4. **Sidecar 瘦身打包同步约束（`backend/quantpilot_local.spec`）**：物理排除 `_duckdb.abi3.so` (`48.34 MB`)、`plotly` (`12.67 MB`)、`PIL` (`10.08 MB`)、`botocore`/`boto3` (`19.22–25 MB`)、`psycopg2` (`8.70 MB`)、`ta`、`opentelemetry`；**严禁排除 `lxml`（`yfinance 1.8.0` 硬依赖）**；保留已验证的 `skfolio 1.15.10 + cvxpy-base + clarabel`（共仅 `5.08 MB`）。

### 2.2 SQLite WAL vs DELETE 并发压测实测（M4 NVMe）

配置：`PRAGMA journal_mode=WAL; synchronous=NORMAL; busy_timeout=30000; temp_store=MEMORY; cache_size=-64000;`，写事务统一 `BEGIN IMMEDIATE`。

| 压测维度 | SQLite **WAL** 模式 | SQLite **DELETE** 模式 | WAL 关键收益 |
| :--- | :---: | :---: | :--- |
| 单事务批量写 `10,000` 行 | `14.61 ms` (`684,527 rows/s`) | `13.92 ms` | 持平（~70 万行/秒） |
| 突发并发（1 写×500 提交 + 4 读×1,000 查询） | 写 **`1,905.9 tx/s`** / 读 **`15,247.0 q/s`** | 写 `1,433.5 tx/s` / 读 `11,467.9 q/s` | 读写吞吐同步提升 **`+33%`** |
| 突发写延迟 `p50 / p95 / p99` | **`0.172 / 0.388 / 0.630 ms`** | `0.198 / 0.813 / 1.782 ms` | 写尾延迟 p99 降 **`2.8×`** |
| 突发读延迟 `p50 / p99 / Max` | **`0.223 / 0.854 / 1.568 ms`** | `0.163 / 1.514 / 65.919 ms` | 彻底消除 **`65.9 ms` 读阻塞尖峰** |
| 重写锁竞争（写持锁 `5ms×40` + 6 读轮询） | 读 p99 **`2.091 ms`** / 写 p99 `7.435 ms` / `0` 锁错 | 读 p99 `4.441 ms` / 写 p99 `9.652 ms` | UI 读接口恒 `< 2.1 ms` |
| `PRAGMA wal_checkpoint(TRUNCATE)` | **`0.011 ms`** (`11 µs`) | N/A | 定时与退出截断 WAL 零卡顿 |
| 独立进程峰值 RSS | **`25.47 MB`** | `25.25 MB` | 极低内存占用 |

---

## 3. 磁盘目录拓扑与离线优先物理边界

所有用户数据、数据库、行情湖、加密令牌与日志严格隔离于代码仓库之外，存放于操作系统应用数据目录 `<USER_DATA_DIR>`（可通过环境变量 `QUANTPILOT_DATA_ROOT` 指向外接高速 SSD）：

```text
<DATA_ROOT>/                                     # 与代码仓物理隔离，0 秘密入仓
├── quantpilot.db                                # 唯一权威 SQLite WAL 控制面与复式账本
├── quantpilot.db-wal                            # WAL 日志（每 10m 及退出时 TRUNCATE 截断）
├── quantpilot.db-shm                            # WAL 共享内存索引
├── market_parquet/                              # 唯一列式行情湖（仅 LocalMarketStore 可写）
│   ├── tier=raw/                                # 唯一事实层：永远存储未复权 RAW Float64
│   │   └── market={M}/interval={IV}/instrument={ID}/year={YYYY}.parquet
│   ├── tier=derived_4h/                         # 确定性派生缓存：由 1h + 交易所日历重算
│   │   └── market={M}/instrument={ID}/year={YYYY}.parquet
│   ├── options_eod/                             # 每日收盘延迟期权链快照
│   │   └── snapshot_date={YYYY-MM-DD}/instrument={ID}.parquet
│   └── crypto_funding/                          # 加密永续合约资金费率与标记价
│       └── instrument={ID}/year={YYYY}.parquet
├── raw_landing/                                 # 短期原始落地（ZIP/JSON，保留 7 天排错后自动清理）
├── state/
│   ├── workspace-state.v2.json                  # 主窗 + <=4 副窗几何与偏好原子快照
│   └── cloud_token.enc.json                     # Electron safeStorage 加密凭据（fail-closed）
├── backups/                                     # 滚动保留最近 5 份 WAL-safe 在线备份 + .sha256
│   └── quantpilot_v{schema}_{YYYYMMDD_HHMMSS}.db(.sha256)
├── exports/                                     # 按需导出的审计 Manifest JSON / 脱敏诊断包 / 研究报告
└── logs/                                        # 脱敏轮转日志（严禁打印密钥/账户余额/本机用户路径）
```

**离线优先（Offline-First）四态连接与数据新鲜度契约**：
- `ONLINE_LIVE`：网络连通且数据在 SLA 时效内；
- `ONLINE_DEGRADED`：上游限流/超时，展示精确错误码与上次成功 `fetched_at_utc`；
- `OFFLINE_CACHED`：无外网连通，100% 核心闭环（看图、叠加指标、画线、单标/多标回测、因子评估、模拟盘/手工记账、假设复核）基于本地 Parquet + SQLite + 内置离线 `exchange_calendars` 无阻运行，顶部与图表角标诚实标注 `离线模式 · 截至 YYYY-MM-DD HH:mm UTC 本地快照`；
- `OFFLINE_NO_DATA`：离线且本地无该标的历史，诚实展示空态与“导入本地 CSV/Parquet”入口，严禁用 0 填充缺失值。

---

## 4. 列式行情湖契约：单标分区 Float64 `RAW` Parquet 与 26 列 `BarIdentity v2`

### 4.1 物理分区与路径规范（`[仲裁锁定]` 拒绝多标混合分区）

- **单标年度分区主事实层**：
  `<DATA_ROOT>/market_parquet/tier=raw/market={M}/interval={IV}/instrument={ID}/year={YYYY}.parquet`
  - 枚举值：`market` ∈ `{US, CN, HK, CRYPTO, MACRO}`；`interval` ∈ `{15m, 1h, 1d, 1wk, 1mo}`；`instrument` 为文件系统安全转义后的永久 `instrument_id`（如 `US_CIK0001045810` 或 `CRYPTO_BINANCE_BTC-USDT`）；压缩统一 `zstd`（level 3），行组大小默认 `65,536` 行，按 `bar_start_utc ASC` 物理预排序以最大化 Parquet Row Group Min/Max 统计下推。
  - **为什么否决多标的混合 `part-<run_id>.parquet`**：M4 实测 Polars 扫 500 个独立单标文件仅 `68.7 ms`，而多标混合文件在单标增量同步时会触发整市场 500 标写放大与海量碎文件 Compaction 债务。
- **确定性派生 `4h` 缓存层**：
  `<DATA_ROOT>/market_parquet/tier=derived_4h/market={M}/instrument={ID}/year={YYYY}.parquet`（仅美股 RTH `RTH_AM_4H` + `RTH_PM_2H30M` 及 24×7 加密；随时可从 `tier=raw/interval=1h` 无损重算）。

### 4.2 26 列不可变 `BarIdentity v2` Arrow Schema（18 核心 + 8 血缘伴随列）

| # | 列名 | PyArrow / Parquet 类型 | 可空 | 强约束与业务契约 |
| :-: | :--- | :--- | :-: | :--- |
| 1 | `bar_id` | `pa.string()` | ❌ | 确定性幂等键：`{instrument_id}\|{interval}\|{bar_start_utc_iso}\|{adjustment_mode}\|{source_id}` |
| 2 | `instrument_id` | `pa.string()` | ❌ | 永久内部实体 ID（不随代码更名变化，如 `US:CIK0001045810`） |
| 3 | `canonical_symbol` | `pa.string()` | ❌ | 规范展示代码（`NVDA`、`BRK.B`、`600519.SH`、`0700.HK`、`BTC-USDT`） |
| 4 | `market` | `pa.dictionary(pa.int8(), pa.string())` | ❌ | `us_equity \| a_share \| hk_equity \| crypto \| macro_index` |
| 5 | `exchange_mic` | `pa.string()` | ❌ | ISO 10383 MIC 或规范交易所码（`XNAS`, `XNYS`, `XSHG`, `XSHE`, `XHKG`, `BINANCE`, `COINBASE`, `CBOE`） |
| 6 | `interval` | `pa.dictionary(pa.int8(), pa.string())` | ❌ | `15m \| 1h \| 4h \| 1d \| 1wk \| 1mo`（强制归一 `60m->1h`） |
| 7 | `bar_start_utc` | `pa.timestamp("us", tz="UTC")` | ❌ | 左闭区间起点 `[bar_start_utc, bar_end_utc)` |
| 8 | `bar_end_utc` | `pa.timestamp("us", tz="UTC")` | ❌ | 右开区间收盘时刻（如美股夏令时 `20:00:00Z` / 冬令时 `21:00:00Z`） |
| 9 | `trading_date` | `pa.date32()` | ❌ | 交易所本地交易日（加密取 UTC 日） |
| 10 | `session_type` | `pa.dictionary(pa.int8(), pa.string())` | ❌ | `RTH \| RTH_AM_4H \| RTH_PM_2H30M \| EXTENDED \| CONTINUOUS_24X7` |
| 11 | `currency` | `pa.string()` | ❌ | `USD \| CNY \| HKD \| USDT \| USDC` |
| 12 | `adjustment_mode` | `pa.dictionary(pa.int8(), pa.string())` | ❌ | 事实层 `tier=raw` **强锁定 `RAW`**（复权在查询/回测窗内按 `as_of_utc` 动态计算） |
| 13 | `open` | `pa.float64()` | ❌ | 有限数值且严格 `> 0` |
| 14 | `high` | `pa.float64()` | ❌ | 有限数值且 `high >= max(open, close)` |
| 15 | `low` | `pa.float64()` | ❌ | 有限数值且 `0 < low <= min(open, close)` |
| 16 | `close` | `pa.float64()` | ❌ | 有限数值且严格 `> 0` |
| 17 | `volume` | `pa.float64()` | ⚠️ | 基础股数/币数（腾讯 A 股必 ×100）；纯波动率指数（如 `^VIX`）允许 `NULL` |
| 18 | `is_closed` | `pa.bool_()` | ❌ | 唯一权威闭合标志（`select_closed_bars` + 交易所日历）；正式信号/回测强制 `is_closed == True` |
| 19 | `quote_volume` | `pa.float64()` | ⚠️ | 计价币成交额（加密 `quote_asset_volume` / A 股成交额） |
| 20 | `adj_factor` | `pa.float64()` | ❌ | 相对 `RAW` 的参考复权系数（默认 `1.0`；回测 PIT 复权以 `corporate_actions` 为准） |
| 21 | `split_factor` | `pa.float64()` | ⚠️ | 当日拆合股倍数（如 1 拆 10 记 `10.0`） |
| 22 | `cash_dividend` | `pa.float64()` | ⚠️ | 当日每股现金分红（原币种） |
| 23 | `source_id` | `pa.string()` | ❌ | 如 `alpaca_basic`, `yfinance`, `baostock`, `binance_vision`, `coinbase_public` |
| 24 | `source_tier` | `pa.dictionary(pa.int8(), pa.string())` | ❌ | `TIER_A \| TIER_B \| TIER_C_UNVERIFIED \| S1_USER_AUTH` |
| 25 | `available_at_utc` | `pa.timestamp("us", tz="UTC")` | ❌ | **防未来核心时间戳**：数据对策略/图表可知的精确 UTC µs（延迟源须叠加延迟偏移） |
| 26 | `ingest_run_id` | `pa.string()` | ❌ | 关联 SQLite `ingest_runs.ingest_run_id` 审计批次 |

### 4.3 单写入口封锁、Polars 分块扫描与旧数据平滑升级

1. **单写入口原子提交协议（终结历史版本回退漏洞）**：
   - 全仓仅允许 `backend/storage/local_market_store.py::LocalMarketStore.commit_bars()` 写入 `<DATA_ROOT>/market_parquet/`。
   - 写入步骤：(a) 获取分区文件锁（POSIX `fcntl.flock` / Windows `msvcrt.locking`）；(b) 校验全部 26 列 Schema、OHLC 不变量及 `bar_id` 去重合并；(c) 写入同目录 `.tmp.<uuid>` 并 `os.fsync()`；(d) 对现有分区保留临时回滚句柄后执行原子 `os.replace()`；(e) 计算新分区 SHA-256 并以单事务提交 SQLite `parquet_snapshot_manifests`、`sync_watermarks` 与 `ingest_runs`；任一步失败立即回滚并清除孤儿 `.tmp`。
   - **CI AST 守卫**：`scripts/check_parquet_single_writer.py` 扫描 `backend/`，禁止除 `local_market_store.py` 外的任何文件调用 `write_parquet` / `to_parquet` 写入 `market_parquet/`。
2. **Polars 强制分块扫描协议（严控内存水位）**：
   - 单标的图表查询：`pl.scan_parquet(symbol_year_paths).filter(pl.col("is_closed") & (pl.col("available_at_utc") <= cutoff)).select(cols).sort("bar_start_utc").collect()`（M4 p95 `< 2 ms`）。
   - 多标的扫描 / 因子面板计算：强制按 **`chunk_size <= 100` 标的/批** 循环 `scan_parquet` 计算截面特征后释放中间帧，桌面端控制独立子进程峰值 RSS **`<= 320 MB`**；在 2c/2.5GB VPS 下强制设置环境变量 `POLARS_MAX_THREADS=2`。
3. **旧 25 列分区平滑迁移与旧面板退役**：
   - 2.0 首次启动检测 `schema_version < 2` 的旧 25 列 Parquet 分区，按只读读取 → 保守补齐 `available_at_utc = bar_end_utc` 与 `session_type`（结合交易所日历推导 `RTH` / `RTH_AM_4H` / `RTH_PM_2H30M` / `CONTINUOUS_24X7`）→ 写入 `tier=raw` v2 并校验行数与价格 SHA-256 一致；
   - 彻底废弃本地 SQLite `historical_bars` 批量写入，物理删除 `backend/storage/parquet_lake.py`（`float32` 面板），将 `backend/ml/predictor_5y.py` 统一迁至 `LocalMarketStore`。

---

## 5. SQLite WAL 控制面与完整 SQL DDL 规范

### 5.1 连接 PRAGMA 与 Alembic 迁移治理

- **强制连接钩子（SQLAlchemy `connect` 事件）**：
  ```sql
  PRAGMA journal_mode = WAL;
  PRAGMA synchronous = NORMAL;
  PRAGMA busy_timeout = 30000;
  PRAGMA foreign_keys = ON;
  PRAGMA temp_store = MEMORY;
  PRAGMA cache_size = -64000;        -- 64 MB 页面缓存
  PRAGMA wal_autocheckpoint = 1000;
  ```
- **写事务纪律**：所有写事务采用短事务 + `BEGIN IMMEDIATE`（杜绝写锁升级死锁），**严禁在持有未提交 SQLite 事务期间执行网络请求或耗时回测计算**；空闲每 10 分钟及优雅关机前执行 `PRAGMA wal_checkpoint(TRUNCATE)`（M4 实测 `0.011 ms`）。
- **Alembic 线性迁移与冷启快路径**：
  - 全面废除启动阶段 `CREATE TABLE` 反射与 ad-hoc `ALTER TABLE` 补列循环，统一通过 `backend/migrations/`（Alembic 线性修订历史，采用 `render_as_batch=True` 兼容 SQLite）；
  - 启动时仅执行 1 次 `SELECT version_num FROM alembic_version` 比对当前二进制预期头版本：版本一致则 0 ms 跳过迁移；版本落后则自动执行 **`sqlite3.Connection.backup()` 创建 WAL-safe 备份 → 写入 `.sha256` → `PRAGMA integrity_check` → 运行 `alembic upgrade head`**，任一异常自动 dispose 连接池、清除残余 `-wal/-shm` 并原子回滚至备份（滚动保留最近 5 份）。

### 5.2 核心 SQLite DDL（按六大领域收口，可直接落库）

#### 域 A：数据网关、PIT 元数据与唯一 `SnapshotManifest`（12 张表）

```sql
-- A1. 永久证券主表（解耦代码更名）
CREATE TABLE instruments (
    instrument_id      TEXT PRIMARY KEY,              -- e.g. 'US:CIK0001045810', 'CN:600519.SH', 'CRYPTO:BINANCE:BTC-USDT'
    canonical_symbol   TEXT NOT NULL,
    market             TEXT NOT NULL CHECK (market IN ('us_equity','a_share','hk_equity','crypto','macro_index')),
    exchange_mic       TEXT NOT NULL,
    asset_class        TEXT NOT NULL,
    currency           TEXT NOT NULL,
    cik                TEXT,
    figi               TEXT,
    name               TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('ACTIVE','DELISTED','MERGED')),
    ipo_date           TEXT,
    delist_date        TEXT,
    updated_at_utc     TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_instruments_market_sym_active
    ON instruments (market, canonical_symbol) WHERE status = 'ACTIVE';

-- A2. 代码更名与多源映射 PIT 表（如 FB -> META）
CREATE TABLE symbol_aliases_pit (
    alias_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id      TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol             TEXT NOT NULL,
    provider           TEXT NOT NULL,
    effective_from     TEXT NOT NULL,
    effective_to       TEXT,
    available_at_utc   TEXT NOT NULL
);
CREATE INDEX idx_symbol_aliases_lookup ON symbol_aliases_pit (provider, symbol, effective_from);

-- A3. 指数历史成分 PIT 表（服务幸存者偏差回放）
CREATE TABLE index_constituents_pit (
    event_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    index_id           TEXT NOT NULL,                 -- 'SP500', 'NDX100', 'CSI300', 'HSI'
    instrument_id      TEXT NOT NULL REFERENCES instruments(instrument_id),
    action             TEXT NOT NULL CHECK (action IN ('ADD','REMOVE')),
    effective_date     TEXT NOT NULL,
    announced_at_utc   TEXT NOT NULL,
    source_id          TEXT NOT NULL,
    evidence_url       TEXT
);
CREATE INDEX idx_index_const_pit ON index_constituents_pit (index_id, effective_date, announced_at_utc);

-- A4. 全站唯一 9 大前沿主题 PIT 注册表（硬锁仅用于发现）
CREATE TABLE theme_membership_pit (
    membership_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    theme_id           TEXT NOT NULL CHECK (theme_id IN (
        'ai_datacenter','semi_equipment','memory_hbm','optical_interconnect',
        'liquid_cooling_power','nuclear_grid','robotics_embodied','drones_autonomous','commercial_space'
    )),
    instrument_id      TEXT NOT NULL REFERENCES instruments(instrument_id),
    tier               TEXT NOT NULL CHECK (tier IN ('CORE','SUPPLY_CHAIN','EXPOSURE')),
    is_discovery_only  INTEGER NOT NULL DEFAULT 1 CHECK (is_discovery_only = 1),
    effective_from     TEXT NOT NULL,
    effective_to       TEXT,
    announced_at_utc   TEXT NOT NULL,
    evidence_source    TEXT NOT NULL,
    evidence_snippet   TEXT,
    version_tag        TEXT NOT NULL
);
CREATE INDEX idx_theme_pit_lookup ON theme_membership_pit (theme_id, effective_from, announced_at_utc);

-- A5. 企业行为事件表（拆合股、分红、分拆、并购）
CREATE TABLE corporate_actions (
    action_id                 TEXT PRIMARY KEY,
    instrument_id             TEXT NOT NULL REFERENCES instruments(instrument_id),
    action_type               TEXT NOT NULL CHECK (action_type IN ('SPLIT','DIVIDEND','SPINOFF','MERGER')),
    ex_date                   TEXT NOT NULL,
    record_date               TEXT,
    pay_date                  TEXT,
    ratio_or_amount           REAL NOT NULL,
    currency                  TEXT,
    source_id                 TEXT NOT NULL,
    verified_by_second_source INTEGER NOT NULL DEFAULT 0 CHECK (verified_by_second_source IN (0,1)),
    available_at_utc          TEXT NOT NULL
);
CREATE INDEX idx_corp_actions_inst_ex ON corporate_actions (instrument_id, ex_date);

-- A6. SEC EDGAR XBRL 四维时间 PIT 唯一真源表
CREATE TABLE sec_xbrl_facts_pit (
    fact_id                   TEXT PRIMARY KEY,
    cik                       TEXT NOT NULL,
    instrument_id             TEXT NOT NULL REFERENCES instruments(instrument_id),
    metric_key                TEXT NOT NULL,
    taxonomy                  TEXT NOT NULL,          -- 'us-gaap' | 'ifrs-full' | 'dei'
    xbrl_tag                  TEXT NOT NULL,
    period_start              TEXT,
    period_end                TEXT NOT NULL,
    period_kind               TEXT NOT NULL CHECK (period_kind IN ('ANNUAL_FY','Q_STANDALONE','YTD_6M','YTD_9M','INSTANT')),
    val                       REAL NOT NULL,
    unit                      TEXT NOT NULL,
    form                      TEXT NOT NULL,
    accn                      TEXT NOT NULL,
    filing_date               TEXT NOT NULL,
    first_filed_date          TEXT NOT NULL,
    available_at_utc          TEXT NOT NULL,          -- submissions.acceptanceDateTime (UTC) 或保守 T23:59:59Z
    vintage_seq               INTEGER NOT NULL DEFAULT 1 CHECK (vintage_seq >= 1),
    is_restatement            INTEGER NOT NULL DEFAULT 0 CHECK (is_restatement IN (0,1)),
    supersedes_accn           TEXT,
    derivation                TEXT NOT NULL DEFAULT 'RAW' CHECK (derivation IN ('RAW','YTD_DIFF_Q2','YTD_DIFF_Q3','FY_MINUS_9M','IDENTITY_DERIVED')),
    pit_verified              INTEGER NOT NULL DEFAULT 1 CHECK (pit_verified = 1)
);
CREATE INDEX idx_sec_pit_query ON sec_xbrl_facts_pit (instrument_id, metric_key, period_kind, available_at_utc);

-- A7. 宏观序列 PIT 与 AI/版权合规门控表
CREATE TABLE macro_vintages_pit (
    vintage_id                INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id                 TEXT NOT NULL,
    source_id                 TEXT NOT NULL,
    observation_date          TEXT NOT NULL,
    val                       REAL,                   -- 休市 '.' 强制转 NULL
    realtime_start            TEXT NOT NULL,
    realtime_end              TEXT,
    available_at_utc          TEXT NOT NULL,
    copyright_class           TEXT NOT NULL CHECK (copyright_class IN ('PUBLIC_DOMAIN','OPEN_LICENSE','THIRD_PARTY_RESTRICTED')),
    ai_training_allowed       INTEGER NOT NULL CHECK (ai_training_allowed IN (0,1))
);
CREATE INDEX idx_macro_pit_series ON macro_vintages_pit (series_id, observation_date, available_at_utc);

-- A8. 公司事件 PIT 表（财报披露、8-K、Form 4、A/H 公告索引）
CREATE TABLE company_events_pit (
    event_id                  TEXT PRIMARY KEY,
    instrument_id             TEXT NOT NULL REFERENCES instruments(instrument_id),
    event_type                TEXT NOT NULL CHECK (event_type IN ('EARNINGS','FORM_8K','FORM_4_BUY','FORM_4_SELL','CN_ANN','HK_ANN')),
    event_date                TEXT NOT NULL,
    available_at_utc          TEXT NOT NULL,
    pit_verified              INTEGER NOT NULL CHECK (pit_verified IN (0,1)),
    payload_json              TEXT NOT NULL,
    source_url                TEXT
);
CREATE INDEX idx_events_pit_inst ON company_events_pit (instrument_id, event_type, available_at_utc);

-- A9. 唯一 Parquet 不可变快照清单事务真源（取代散落 JSON）
CREATE TABLE parquet_snapshot_manifests (
    snapshot_id                 TEXT PRIMARY KEY,
    schema_version              INTEGER NOT NULL DEFAULT 2 CHECK (schema_version >= 2),
    dataset_version             TEXT NOT NULL,
    scope_desc                  TEXT NOT NULL,
    file_hashes_sha256_json     TEXT NOT NULL,
    corporate_actions_sha256    TEXT NOT NULL,
    pit_cutoff_utc              TEXT NOT NULL,
    survivorship_coverage_ratio REAL CHECK (survivorship_coverage_ratio IS NULL OR (survivorship_coverage_ratio >= 0.0 AND survivorship_coverage_ratio <= 1.0)),
    manifest_sha256             TEXT NOT NULL UNIQUE,
    created_at_utc              TEXT NOT NULL
);

-- A10–A12. 同步水位、采集批次血缘与质量隔离日志
CREATE TABLE sync_watermarks (
    dataset                   TEXT NOT NULL,
    scope_key                 TEXT NOT NULL,          -- e.g. 'US:CIK0001045810|1d|alpaca_basic'
    last_bar_end_utc          TEXT,
    last_success_at_utc       TEXT,
    consecutive_failures      INTEGER NOT NULL DEFAULT 0,
    cooldown_until_utc        TEXT,
    etag_or_checksum          TEXT,
    PRIMARY KEY (dataset, scope_key)
);

CREATE TABLE ingest_runs (
    ingest_run_id             TEXT PRIMARY KEY,
    source_id                 TEXT NOT NULL,
    dataset                   TEXT NOT NULL,
    started_at_utc            TEXT NOT NULL,
    finished_at_utc           TEXT,
    status                    TEXT NOT NULL CHECK (status IN ('RUNNING','SUCCEEDED','PARTIAL','FAILED')),
    rows_read                 INTEGER NOT NULL DEFAULT 0,
    rows_accepted             INTEGER NOT NULL DEFAULT 0,
    rows_rejected             INTEGER NOT NULL DEFAULT 0,
    raw_payload_sha256        TEXT,
    transform_version         TEXT NOT NULL,
    error_summary             TEXT
);

CREATE TABLE quality_audit_log (
    audit_id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ingest_run_id             TEXT NOT NULL REFERENCES ingest_runs(ingest_run_id),
    instrument_id             TEXT,
    severity                  TEXT NOT NULL CHECK (severity IN ('INFO','WARN','ERROR')),
    rule_code                 TEXT NOT NULL,          -- e.g. 'OHLC_INVALID', 'VOLUME_100X_MISMATCH', 'UPSTREAM_HISTORY_MUTATION'
    detail_json               TEXT NOT NULL,
    created_at_utc            TEXT NOT NULL
);
```

#### 域 B：统一 6 表不可变复式账本（终结 1.x 五路脑裂，`[仲裁锁定]`）

```sql
-- B1. 隔离账本账户表（数据库级强制实盘硬锁）
CREATE TABLE accounts (
    account_id                TEXT PRIMARY KEY,
    book_type                 TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    name                      TEXT NOT NULL,
    base_currency             TEXT NOT NULL DEFAULT 'USD',
    initial_cash_by_ccy_json  TEXT NOT NULL,
    status                    TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED')),
    live_execution_locked_off INTEGER NOT NULL DEFAULT 1 CHECK (live_execution_locked_off = 1),
    created_at_utc            TEXT NOT NULL
);

-- B2. 统一订单表（绑定不可变快照、交易计划与执行来源）
CREATE TABLE ledger_orders (
    order_id                   TEXT PRIMARY KEY,
    account_id                 TEXT NOT NULL REFERENCES accounts(account_id),
    book_type                  TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    execution_origin           TEXT NOT NULL CHECK (execution_origin IN ('FORWARD','MANUAL_IMPORT','BROKER_SNAPSHOT','BACKFILL','REPLAY')),
    snapshot_id                TEXT,
    opportunity_id             TEXT,
    plan_id                    TEXT,
    frozen_judgment_snapshot_id TEXT,
    instrument_id              TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol                     TEXT NOT NULL,
    market                     TEXT NOT NULL,
    side                       TEXT NOT NULL CHECK (side IN ('BUY','SELL','SHORT','COVER')),
    requested_qty              REAL NOT NULL CHECK (requested_qty > 0),
    status                     TEXT NOT NULL CHECK (status IN ('SUBMITTED','FILLED','PARTIAL','REJECTED','CANCELLED')),
    risk_check_json            TEXT NOT NULL,
    signal_bar_close_utc       TEXT,
    created_at_utc             TEXT NOT NULL
);
CREATE INDEX idx_ledger_orders_acct ON ledger_orders (account_id, book_type, created_at_utc);

-- B3. 不可变成交明细表（Append-Only，物理消灭孤儿成交与归因污染）
CREATE TABLE ledger_fills (
    fill_id                    TEXT PRIMARY KEY,
    order_id                   TEXT REFERENCES ledger_orders(order_id),
    import_batch_id            TEXT,
    account_id                 TEXT NOT NULL REFERENCES accounts(account_id),
    book_type                  TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    execution_origin           TEXT NOT NULL CHECK (execution_origin IN ('FORWARD','MANUAL_IMPORT','BROKER_SNAPSHOT','BACKFILL','REPLAY')),
    instrument_id              TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol                     TEXT NOT NULL,
    side                       TEXT NOT NULL CHECK (side IN ('BUY','SELL','SHORT','COVER')),
    fill_qty                   REAL NOT NULL CHECK (fill_qty > 0),
    fill_price                 REAL NOT NULL CHECK (fill_price > 0),
    currency                   TEXT NOT NULL,
    notional                   REAL NOT NULL CHECK (notional > 0),
    raw_open_price             REAL,
    reference_close_price      REAL,
    commission                 REAL NOT NULL DEFAULT 0.0 CHECK (commission >= 0),
    tax                        REAL NOT NULL DEFAULT 0.0 CHECK (tax >= 0),
    slippage_bps               REAL NOT NULL DEFAULT 0.0,
    slippage_cost              REAL NOT NULL DEFAULT 0.0,
    fee_total                  REAL NOT NULL CHECK (fee_total >= 0),
    fee_currency               TEXT NOT NULL,
    fx_rate_to_base            REAL NOT NULL CHECK (fx_rate_to_base > 0),
    cost_model_version         TEXT NOT NULL,
    intrabar_resolution_mode   TEXT,
    strategy_attribution_id    TEXT,                  -- UNATTRIBUTED 强制 SQL NULL，严禁写空串 ""
    attribution_status         TEXT NOT NULL CHECK (attribution_status IN ('ATTRIBUTED_STRICT','ATTRIBUTED_DEVIATED','UNATTRIBUTED')),
    external_fill_id           TEXT,
    filled_at_utc              TEXT NOT NULL,
    -- 硬不变式：虚拟/模拟盘绝不允许无 order_id 孤儿成交；导入/只读券商必须带 import_batch_id
    CHECK (
        (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER') AND order_id IS NOT NULL)
        OR (book_type IN ('MANUAL_IMPORTED','BROKER_READONLY') AND import_batch_id IS NOT NULL)
    ),
    -- 硬不变式：UNATTRIBUTED 必须 strategy_attribution_id IS NULL
    CHECK (
        (attribution_status = 'UNATTRIBUTED' AND strategy_attribution_id IS NULL)
        OR (attribution_status IN ('ATTRIBUTED_STRICT','ATTRIBUTED_DEVIATED') AND strategy_attribution_id IS NOT NULL AND length(trim(strategy_attribution_id)) > 0)
    )
);
CREATE UNIQUE INDEX idx_ledger_fills_ext_dedupe
    ON ledger_fills (account_id, external_fill_id) WHERE external_fill_id IS NOT NULL;
CREATE INDEX idx_ledger_fills_acct_time ON ledger_fills (account_id, book_type, filled_at_utc);

-- B4. 不可变现金流水表（Append-Only，现金恒等于 SUM(amount_signed)）
CREATE TABLE ledger_cash_events (
    cash_event_id              TEXT PRIMARY KEY,
    account_id                 TEXT NOT NULL REFERENCES accounts(account_id),
    book_type                  TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    event_type                 TEXT NOT NULL CHECK (event_type IN (
        'INIT','FILL_BUY','FILL_SELL','DEPOSIT','WITHDRAW','DIVIDEND',
        'WITHHOLDING_TAX','BORROW_FEE','FUNDING_RATE','FX_CONVERSION','FEE_ADJUSTMENT'
    )),
    instrument_id              TEXT REFERENCES instruments(instrument_id),
    currency                   TEXT NOT NULL,
    amount_signed              REAL NOT NULL,
    fx_rate_to_base            REAL NOT NULL CHECK (fx_rate_to_base > 0),
    related_fill_id            TEXT REFERENCES ledger_fills(fill_id),
    external_event_id          TEXT,
    event_time_utc             TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_cash_events_ext_dedupe
    ON ledger_cash_events (account_id, external_event_id) WHERE external_event_id IS NOT NULL;
CREATE INDEX idx_cash_events_acct_ccy ON ledger_cash_events (account_id, currency, event_time_utc);

-- B5. 持仓批次表（支持拆股调整、A 股 T+1 锁与回合 MAE/MFE）
CREATE TABLE position_lots (
    lot_id                     TEXT PRIMARY KEY,
    account_id                 TEXT NOT NULL REFERENCES accounts(account_id),
    book_type                  TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    instrument_id              TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol                     TEXT NOT NULL,
    strategy_attribution_id    TEXT,
    attribution_status         TEXT NOT NULL CHECK (attribution_status IN ('ATTRIBUTED_STRICT','ATTRIBUTED_DEVIATED','UNATTRIBUTED')),
    open_fill_id               TEXT NOT NULL REFERENCES ledger_fills(fill_id),
    open_qty                   REAL NOT NULL CHECK (open_qty > 0),
    remaining_qty              REAL NOT NULL CHECK (remaining_qty >= 0),
    cost_basis_per_unit        REAL NOT NULL CHECK (cost_basis_per_unit > 0),
    currency                   TEXT NOT NULL,
    split_factor_applied       REAL NOT NULL DEFAULT 1.0 CHECK (split_factor_applied > 0),
    sellable_after_date        TEXT,                  -- A 股 T+1 卖锁
    opened_at_utc              TEXT NOT NULL,
    closed_at_utc              TEXT,
    realized_pnl               REAL,
    mae_pct                    REAL,
    mfe_pct                    REAL
);
CREATE INDEX idx_position_lots_open ON position_lots (account_id, book_type, instrument_id) WHERE remaining_qty > 0;

-- B6. 每日/逐 bar 净值快照表（含缺价 UNVALUED 诚实披露与 Gross/Net 双轨）
CREATE TABLE equity_snapshots (
    snapshot_id                TEXT PRIMARY KEY,
    account_id                 TEXT NOT NULL REFERENCES accounts(account_id),
    book_type                  TEXT NOT NULL CHECK (book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')),
    as_of_utc                  TEXT NOT NULL,
    base_currency              TEXT NOT NULL,
    cash_by_ccy_json           TEXT NOT NULL,
    market_value_base          REAL NOT NULL,
    total_equity_base          REAL NOT NULL,
    gross_equity_base          REAL,
    equity_complete            INTEGER NOT NULL CHECK (equity_complete IN (0,1)),
    unvalued_positions_json    TEXT NOT NULL DEFAULT '[]',
    daily_twr_return           REAL,
    cumulative_twr             REAL,
    drawdown_pct               REAL,
    fx_rates_snapshot_json     TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_equity_snap_acct_ts ON equity_snapshots (account_id, as_of_utc);

-- Append-Only 防篡改数据库触发器（物理阻止修改/删除已落账成交与现金流）
CREATE TRIGGER trg_ledger_fills_no_update BEFORE UPDATE ON ledger_fills
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_LEDGER_FILL_ERROR'); END;
CREATE TRIGGER trg_ledger_fills_no_delete BEFORE DELETE ON ledger_fills
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_LEDGER_FILL_ERROR'); END;
CREATE TRIGGER trg_ledger_cash_no_update BEFORE UPDATE ON ledger_cash_events
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_LEDGER_CASH_ERROR'); END;
CREATE TRIGGER trg_ledger_cash_no_delete BEFORE DELETE ON ledger_cash_events
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_LEDGER_CASH_ERROR'); END;
```

#### 域 C：统一策略快照、12 阶段验证、信号/A09 告警、投资假设与研究知识库

```sql
-- C1. 不可变策略快照（验证状态外置，保证 snapshot_hash 纯净）
CREATE TABLE strategy_snapshots (
    snapshot_id                TEXT PRIMARY KEY,
    strategy_id                TEXT NOT NULL,
    family                     TEXT NOT NULL,
    execution_paradigm         TEXT NOT NULL CHECK (execution_paradigm IN ('time_series','cross_sectional','hybrid','event_driven')),
    spec_yaml                  TEXT NOT NULL,
    compiled_ir_json           TEXT NOT NULL,
    spec_ir_hash               TEXT NOT NULL,
    code_hash                  TEXT NOT NULL,
    params_hash                TEXT NOT NULL,
    universe_scope_hash        TEXT NOT NULL,
    indicator_manifest_hash    TEXT NOT NULL,
    execution_model_version    TEXT NOT NULL,
    snapshot_hash              TEXT NOT NULL UNIQUE,
    lifecycle_stage            TEXT NOT NULL DEFAULT 'RESEARCH_DRAFT' CHECK (lifecycle_stage IN (
        'RESEARCH_DRAFT','RESEARCH_BACKTEST','VALIDATED_OOS','REJECTED','SHADOW_PROVING',
        'ACTIVE_CHAMPION','WATCH_DEGRADED','PAUSED_BY_GUARDIAN','RETIRED_OBITUARY','REVOKED_NON_REPRODUCIBLE'
    )),
    created_at_utc             TEXT NOT NULL
);

-- C2. 外置 12 阶段验证报告与试验台账（DSR N_trials 只增不减）
CREATE TABLE validation_reports (
    report_id                  TEXT PRIMARY KEY,
    snapshot_id                TEXT NOT NULL REFERENCES strategy_snapshots(snapshot_id),
    parquet_snapshot_id        TEXT NOT NULL REFERENCES parquet_snapshot_manifests(snapshot_id),
    thresholds_version         TEXT NOT NULL,
    verdict                    TEXT NOT NULL CHECK (verdict IN ('PASS','WARN','FAIL','STALE_CODE_CHANGED')),
    formal_eligible            INTEGER NOT NULL DEFAULT 0 CHECK (formal_eligible IN (0,1)),
    stages_json                TEXT NOT NULL,
    created_at_utc             TEXT NOT NULL
);

CREATE TABLE research_trials (
    trial_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    family                     TEXT NOT NULL,
    dataset_fingerprint        TEXT NOT NULL,
    snapshot_id                TEXT NOT NULL REFERENCES strategy_snapshots(snapshot_id),
    holdout_unsealed           INTEGER NOT NULL DEFAULT 0 CHECK (holdout_unsealed IN (0,1)),
    n_grid_points              INTEGER NOT NULL DEFAULT 1 CHECK (n_grid_points >= 1),
    failure_taxonomy_code      TEXT,
    created_at_utc             TEXT NOT NULL
);
CREATE TRIGGER trg_research_trials_no_delete BEFORE DELETE ON research_trials
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_N_TRIALS_ERROR'); END;

-- C3. 策略墓志铭与结构化研究知识库
CREATE TABLE retirement_obituaries (
    obituary_id                TEXT PRIMARY KEY,
    snapshot_id                TEXT NOT NULL UNIQUE REFERENCES strategy_snapshots(snapshot_id),
    death_cause_codes_json     TEXT NOT NULL,
    oos_vs_forward_json        TEXT NOT NULL,
    dominant_regimes_json      TEXT NOT NULL,
    attribution_summary_zh     TEXT NOT NULL,
    actionable_lesson_for_kb   TEXT NOT NULL,
    retired_at_utc             TEXT NOT NULL
);

-- C4. 统一信号、A09 6 元组幂等告警与双轨版本化记分卡（七表合一）
CREATE TABLE unified_signal_events (
    event_id                   TEXT PRIMARY KEY,
    dedupe_key                 TEXT NOT NULL UNIQUE,  -- SHA256(consumer_id|snapshot_id|symbol|timeframe|bar_close_utc|transition_type)
    consumer_id                TEXT NOT NULL,
    snapshot_id                TEXT NOT NULL REFERENCES strategy_snapshots(snapshot_id),
    instrument_id              TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol                     TEXT NOT NULL,
    timeframe                  TEXT NOT NULL,
    bar_close_utc              TEXT NOT NULL,
    classification             TEXT NOT NULL CHECK (classification IN ('FORMAL','RESEARCH_OBSERVE','RISK_STOP')),
    transition_type            TEXT NOT NULL CHECK (transition_type IN ('ENTRY','INCREASE','REDUCE','EXIT','RISK_STOP','NEAR','DATA_BLOCKED')),
    lifecycle_stage            TEXT NOT NULL CHECK (lifecycle_stage IN ('WATCH','NEAR','TRIGGERED','PLAN','EXECUTED','EXPIRED')),
    payload_json               TEXT NOT NULL,
    created_at_utc             TEXT NOT NULL
);

CREATE TABLE signal_deliveries (
    delivery_id                TEXT PRIMARY KEY,
    event_id                   TEXT NOT NULL REFERENCES unified_signal_events(event_id),
    channel                    TEXT NOT NULL CHECK (channel IN ('DESKTOP','WEBHOOK','EMAIL')),
    status                     TEXT NOT NULL CHECK (status IN ('PENDING','SENT','SUPPRESSED','FAILED')),
    delivered_at_utc           TEXT
);

CREATE TABLE signal_posterior_outcomes (
    outcome_id                 TEXT PRIMARY KEY,
    event_id                   TEXT NOT NULL REFERENCES unified_signal_events(event_id),
    protocol                   TEXT NOT NULL CHECK (protocol IN ('direction_forward_12_v1','direction_multi_h_v2','plan_outcome_1_5d_v2')),
    classification             TEXT NOT NULL CHECK (classification IN ('FORMAL','RESEARCH_OBSERVE','RISK_STOP')),
    feed_identity              TEXT NOT NULL,
    snapshot_id                TEXT NOT NULL,
    horizon_key                TEXT NOT NULL,         -- '1bar','3bar','5bar','12bar','1_5d_plan'
    is_non_overlapping         INTEGER NOT NULL DEFAULT 0 CHECK (is_non_overlapping IN (0,1)),
    settlement_status          TEXT NOT NULL CHECK (settlement_status IN ('PENDING','SETTLED','CONSERVATIVE_STOP_FIRST','AMBIGUOUS','DATA_GAP')),
    net_return_pct             REAL,
    r_multiple                 REAL,
    mae_pct                    REAL,
    mfe_pct                    REAL,
    settled_at_utc             TEXT
);

-- C5. 唯一 3 表不可变投资假设账本（融合 Agent 07 + Agent 11，移除 SCORE_3D_BREACH）
CREATE TABLE investment_hypotheses (
    hypothesis_id              TEXT PRIMARY KEY,
    instrument_id              TEXT NOT NULL REFERENCES instruments(instrument_id),
    symbol                     TEXT NOT NULL,
    book_type                  TEXT NOT NULL CHECK (book_type IN ('RESEARCH_ONLY','LOCAL_PAPER','SHADOW_VIRTUAL','MANUAL_IMPORTED','BROKER_READONLY')),
    linked_snapshot_id         TEXT,
    linked_opportunity_id      TEXT,
    linked_plan_id             TEXT,
    linked_trade_ids_json      TEXT NOT NULL DEFAULT '[]',
    thesis_markdown            TEXT NOT NULL,         -- 立论原文：冻结不可篡改
    invalidation_rules_json    TEXT NOT NULL,         -- 仅允许客观规则 DSL，禁止 SCORE_3D_BREACH
    evidence_refs_json         TEXT NOT NULL,         -- EvidenceRef v2 数组
    frozen_judgment_hash       TEXT NOT NULL,         -- SHA-256(thesis + invalidation_rules + evidence_refs)
    status                     TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','WARNING','INVALIDATED','REALIZED','EXPIRED','CLOSED_POSTMORTEM')),
    created_at_utc             TEXT NOT NULL,
    expires_at_utc             TEXT
);
CREATE TRIGGER trg_hypothesis_thesis_immutable BEFORE UPDATE OF thesis_markdown, invalidation_rules_json, frozen_judgment_hash ON investment_hypotheses
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE_THESIS_ERROR'); END;

CREATE TABLE hypothesis_check_runs (
    check_id                   TEXT PRIMARY KEY,
    hypothesis_id              TEXT NOT NULL REFERENCES investment_hypotheses(hypothesis_id),
    as_of_utc                  TEXT NOT NULL,
    triggered_rules_json       TEXT NOT NULL,
    resulting_status           TEXT NOT NULL,
    checked_at_utc             TEXT NOT NULL
);

CREATE TABLE hypothesis_postmortems (
    postmortem_id              TEXT PRIMARY KEY,
    hypothesis_id              TEXT NOT NULL UNIQUE REFERENCES investment_hypotheses(hypothesis_id),
    outcome_verdict            TEXT NOT NULL CHECK (outcome_verdict IN ('THESIS_VALIDATED','THESIS_FALSIFIED','PARTIALLY_VALIDATED','INCONCLUSIVE')),
    review_notes_markdown      TEXT NOT NULL,
    created_at_utc             TEXT NOT NULL
);

-- C6. 本地任务队列、工作区布局预设与可选 VPS 远程任务追踪
CREATE TABLE local_research_jobs (
    job_id                     TEXT PRIMARY KEY,
    idempotency_key            TEXT UNIQUE,
    job_type                   TEXT NOT NULL,
    status                     TEXT NOT NULL CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
    frozen_input_sha256        TEXT NOT NULL,
    worker_pid                 INTEGER,
    progress_done              INTEGER NOT NULL DEFAULT 0,
    progress_total             INTEGER NOT NULL DEFAULT 0,
    result_json                TEXT,
    error_code                 TEXT,
    created_at_utc             TEXT NOT NULL,
    updated_at_utc             TEXT NOT NULL
);

CREATE TABLE workspace_layouts (
    preset_id                  TEXT PRIMARY KEY,
    name                       TEXT NOT NULL,
    layout_json                TEXT NOT NULL,
    updated_at_utc             TEXT NOT NULL
);

CREATE TABLE remote_worker_jobs (
    remote_job_id              TEXT PRIMARY KEY,
    idempotency_key            TEXT NOT NULL UNIQUE,
    frozen_input_sha256        TEXT NOT NULL,
    result_sha256              TEXT,
    status                     TEXT NOT NULL,
    source_tag                 TEXT NOT NULL DEFAULT 'REMOTE_VPS' CHECK (source_tag = 'REMOTE_VPS'),
    synced_at_utc              TEXT
);
```

---

## 6. 独立复式会计守恒审计与 A34 沙箱恢复演练协议

`[仲裁锁定]` 仅靠 SQLite `PRAGMA integrity_check` 只能检测 B-Tree 磁盘页损坏，无法发现逻辑脏账（现金不守恒、超卖、孤儿成交或非法回填伪装前向）。2.0 将独立复算内核抽离为零引擎依赖纯模块 `backend/security/ledger_audit_standalone.py`，由 `scripts/verify_ledger_independent.py`（v2）驱动，并强制绑定 **CI PR 门禁** 与 **桌面端 A34 恢复演练**。

### 6.1 五项强制复式守恒断言（任一失败退出码 `!= 0`）

1. **多币种现金守恒**：按 `(account_id, currency)` 重放全部 `ledger_cash_events`，与最新 `equity_snapshots.cash_by_ccy_json` 偏差严格 `<= 0.01`。
2. **持仓与批次守恒**：按时间序重放 `ledger_fills` 与公司行动 `SPLIT`，核对 `position_lots.remaining_qty` 与加权成本，断言 **`0` 超卖、`0` 负持仓**。
3. **权益与 `UNVALUED` 诚实性**：`SUM(cash_base) + SUM(valued_qty * mark * fx) == total_equity_base`；凡存在缺失行情标价的持仓，强制断言 `equity_complete == 0` 且已完整记入 `unvalued_positions_json`。
4. **成本与无孤儿校验**：校验滑点方向、`slippage_bps` 反算、真实成本模式下 `fee_total > 0`、`SHADOW_VIRTUAL`/`LOCAL_PAPER` `0` 孤儿 `order_id`、`MANUAL_IMPORTED`/`BROKER_READONLY` `0` 孤儿 `import_batch_id`。
5. **账本边界与实盘锁校验**：`accounts.live_execution_locked_off == 1`；零跨 `book_type` 外键引用；零 `BACKFILL` / `REPLAY` 订单混入 Stage 11 前向验证计数；零 `UNATTRIBUTED` / `ATTRIBUTED_DEVIATED` 成交污染策略死亡判定。

### 6.2 桌面端 A34 备份恢复沙箱演练链（`/settings?section=storage`）

执行顺序严格不可跳过：**`.sha256` 摘要验签 → 拷贝至临时沙箱目录执行 `PRAGMA integrity_check` → Alembic Schema 版本校验 → 运行 `ledger_audit_standalone` 5 项复式守恒检查**。若任一守恒断言失败，API 返回 `HTTP 422 LEDGER_CONSERVATION_FAILED`，UI **硬禁用“原子热替换恢复”按钮**并输出结构化诊断报告，原生产数据库零触碰。

---

## 7. 可选 2c / 2.5 GB VPS 远程 Worker 存储与零双写协议

> **架构定位**：VPS 远程 Worker 为 **100% 可选 Phase 3 插件**；未启用时桌面端默认 `UNCONFIGURED` 零界面噪音。

1. **铁律：零双写 SQLite（Zero Dual-Write）**：桌面端与 VPS 端 SQLite 物理完全隔离，**严禁任何文件级双向同步**（禁 Litestream 双向、rsync、Syncthing 同步 `.db`）。
2. **单向冻结包推送 + 幂等结果拉取**：桌面端仅向 VPS 推送不可变内容寻址 `FrozenWorkerBundle`（含 `snapshot_hash`、`params_hash`、`universe_symbols`、`execution_model_version`、`idempotency_key`）；VPS 执行后写入自有 `remote_worker_results`；桌面端幂等拉取并重算校验 `frozen_input_sha256` 与 `result_sha256` 后落库本地 `remote_worker_jobs`（标 `source_tag = 'REMOTE_VPS'`）。
3. **2c / 2.5 GB 精确内存预算与准入硬闸门**（严禁部署 Next.js / PostgreSQL / Redis / Celery）：
   - Linux + systemd + Caddy v2：`~280 MB`；
   - FastAPI 控制面（1 worker，惰性加载）：`~180 MB`（`systemd MemoryMax=320M`）；
   - 单进程 Python 计算 Worker（`concurrency=1`、`POLARS_MAX_THREADS=2`、`<=100` 标分块）：`~450–950 MB`（**`systemd MemoryMax=1400M`**）；
   - Page Cache + 安全余量 + `2 GB` Swap（`vm.swappiness=10`）：`~650–1,150 MB`。
   - **诚实能力边界**：稳定胜任 `<=100` 标定时同步/扫描/影子盘与 `<=50` 标小回测；任何 500+ 标多因子/LightGBM 重训练或 `>100` 试次寻优，VPS API 直接返回 **`HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`** 引导用户回本地 16 GB+ 工作站运行。

---

## 8. 1.x → 2.0 无损迁移路线与存储层 CI 验收门禁

### 8.1 平滑无损迁移路径

1. **旧账本只读归档**：将 1.x 5 套旧账本表（`simulated_*`、`shadow_*`、`engine_virtual_*`、`execution_orders/fills`、`manual_ledger_events`）通过一次性 Alembic 迁移映射导入统一 6 表（历史回填单强标 `execution_origin = 'BACKFILL'`、无策略单强标 `attribution_status = 'UNATTRIBUTED'` + `strategy_attribution_id = NULL`），旧表转只读归档后在后续小版本清理。
2. **25 列 Parquet 自动升格 26 列**：原位兼容旧目录读取并懒迁移或一次性命令重打包为 `tier=raw` v2，全程保留备份与 SHA-256 校验。
3. **桌面工作区无缝升格**：兼容读取 `window-state.json` 自动升格为 `workspace-state.v2.json`（上限收窄为最多 4 个撕出副窗）。

### 8.2 存储层强制 CI 验收门禁

- **无 DuckDB 二进制门禁**：打包验证 `desktop/scripts/verify_bundle_hygiene.mjs` 断言 Sidecar 内含 `0` 个 `duckdb`、`plotly`、`PIL`、`botocore`、`psycopg2` 文件，且 **`lxml` 存在并可通过 `yfinance` 实测导入**。
- **单写入口 AST 门禁**：`scripts/check_parquet_single_writer.py` 0 违规。
- **性能与内存门禁**：`local_market_store` 单标查询 p95 `< 2 ms`；500 标 × 5 年分块（100 标/批）扫描耗时 `<= 150 ms` 且独立进程峰值 RSS **`<= 320 MB`**。
- **复式账本与不可变门禁**：`.github/workflows/ci.yml` 强制运行 `scripts/verify_ledger_independent.py`（v2），并注入篡改现金 `0.05` 元与超卖夹具断言退出码 `== 1` 及 A34 API 返回 `HTTP 422 LEDGER_CONSERVATION_FAILED`；单测验证修改 `ledger_fills` / `ledger_cash_events` / `investment_hypotheses.thesis_markdown` / 删除 `research_trials` 均被 SQLite 触发器物理拦截。
