# 13. 代码重构、资产迁移清单与历史债务隔离台账

> **文档状态**：QuantPilot AI 2.0 架构终稿（已合入 Round 2 对抗评审 Panel A/B 全部 31 项仲裁裁决，与 `ADR-01..ADR-15` 完全一致）  
> **审计基线**：主干提交 `e4cb911`（`main`）+ 2026-12-13 未提交工作区增量（`143` 项变更，`126` 个跟踪文件修改，`+17,781 / -1,785` LOC，对应本地优先桌面版 Stages 1–8 工作）  
> **证据纪律**：所有文件数、代码行数（LOC）、不可达死代码集合、二进制体积与数据库现状均为只读源码/产物实测结果，不采信过期文档自述。

---

## 1. 执行摘要：仓库真实规模与五大结构性现实

### 1.1 全仓代码与产物实测快照（PART 2.2 总览）

| 层次 | 审计范围（仓库相对路径） | 文件数 | 实测 LOC | 关键结构性债务 / 产物开销 |
| :--- | :--- | --: | --: | :--- |
| **后端生产 Python** | `backend/`（不含 `tests/`、`data/`、`.venv/`） | 310 | 158,281 | 24 个模型文件定义 **70 张** SQLAlchemy 表；**0 个** Alembic 迁移；135 处 PG/SQLite 方言分支 |
| **后端自动化测试** | `backend/tests/`（161 个 `test_*.py`，含 6 个 `e2e_v45/`） | 166 | 75,899 | S3 基线 1,775 passed / 3 skipped；**4 个独立复算验证脚本未接入 CI** |
| **前端业务源码** | `frontend/src/`（不含 `__tests__/`） | 286 | 125,674 | **35 个不可达死文件（11,312 LOC）** + **0 引用 `generated/openapi.ts`（12,345 LOC）** + 229 处 Glacier 残留 |
| **前端边缘/云端引擎** | `frontend/cloudflare-{edge-worker,quant-engine}.mjs` | 2 | 10,342 | `7,333 LOC` 冗余 JS 量化引擎占全仓**唯一 18 处指标真源豁免** |
| **前端单测与 E2E** | `frontend/src/__tests__/` (36) + `frontend/e2e/` (38) | 74 | 37,225 | 289 项单测 + 34/34 布局合同 + 11/15 视觉回归（4 处横幅差异待审） |
| **Electron 桌面壳** | `desktop/{main,preload,scripts,tests}/` | 15 | 4,099 | `desktop/resources/` 占 **821.4 MB**（9,219 文件）；`desktop/release/` 占 **1,932.4 MB**（未签名 `.dmg` **349.9 MB**） |
| **文档与审计证据** | `docs/`（15 份顶层 `.md` + 5 个子目录） | 258 | — | 总计 **68.48 MB**（含 **31.17 MB** 过期 Glacier PNG 截图 + **25.56 MB** 设计参考图） |

### 1.2 必须在 2.0 彻底根治的五大结构性现实

1. **四重战略身份分裂**：仓库同时混载（a）已淘汰的 Vercel + Supabase + Better Auth + Upstash + Mastra 代码；（b）Cloudflare Workers + Railway + Neon 全云端公开站文档；（c）Cloudflare Named Tunnel + Supabase 混合文档；（d）2026-12-13 本地优先桌面版代码。2.0 必须以「本地优先桌面投研工作台」为唯一主干，物理清除 `19,129+ LOC` 云端 SaaS 残留。
2. **桌面壳背负重型负资产运行时**：解包 `.app`（`1.02 GB`）中 `next-standalone` 占 **154 MB（4,030 文件）** 且常驻 Node 进程空耗 **~245 MB RAM**（全仓 188 个 `"use client"`、**0 个** `"use server"`，桌面端零 SSR 收益）；Sidecar 中 `_duckdb.abi3.so`（**48.34 MB**）仅在 2 个文件做简单 `read_parquet`，与 Polars 桥接还会触发 **708.5 MB** 双内存池峰值。
3. **核心量化层严重脑裂**：存在 **7 套**并行的回测/仿真循环、**5 套**互不兼容的交易/模拟账本、**5 套**分散的信号/告警子系统（27+ 文件、21.4k+ LOC、11+ 表）、**2 套**策略注册中心与沙箱、**2 套**因子目录（20 vs 12），且旧端点 `POST /api/signals/confirm-order` 仍在活体绕过 `execution_model.py` 与 `RiskGuard`。
4. **前端代码与设计系统半迁移膨胀**：35 个不可达死文件（`11,312 LOC`）、12,345 行零引用 `openapi.ts`、3,058 行分裂旧图表（`ChanlunChart.tsx` + `CandlestickChart.tsx`）、12 个活跃 `recharts` 文件、229 处遗留 `--glacier-*`/`glass-card` 样式引用及 45 行深色 `!important` 补丁并存。
5. **策略前向验证债务归零现状**：真实数据下 `shadow_sessions=0`、`APPROVED_LIVE=0`，6 大核心研究家族在冻结 12 阶段门槛下 **0/6 通过前向验真**；数据库唯一 `VALIDATED` 记录 `rsi_reversion@v2`（+110.78% OOS / +2,133.43% 全样本）在 Wilder 修复后不可复现（独立复算 `+0.08% / -6.12%`）；10 个活跃虚拟部署含 3 周历史回填污染。

---

## 2. PART 2.2 十五大模块逐项代码审计实证汇总

| 模块 | 核心路径 | 文件数 | 实测 LOC | 可复用高价值资产 | 已实证的核心债务与缺陷 |
| :---: | :--- | --: | --: | :--- | :--- |
| **M01** | `desktop/`（`main`/`preload`/`scripts`/`tests`） | 15 | 4,099 | Electron 35 安全壳（`sandbox + contextIsolation`、白名单 IPC、单实例锁、`safeStorage` fail-closed、多屏拔插恢复、进程组关闭、产物卫生检查） | 未签名公证（`INTERNAL_TEST_BUILD`）；Win/Linux 从未真机验包；`desktop/resources/` 达 821.4 MB；含云端同步残留 `cloudTokenStore.ts`（202L） |
| **M02** | `frontend/` Next.js 运行时与 Edge/BFF | 12+ | 11,928+ | 仅 `api/qp/[...path]/route.ts`（742L）的本地认证代理思想（2.0 由 Electron `onBeforeSendHeaders` 接管） | 捆绑 **8 个纯云端 npm 依赖**（`better-auth`、`drizzle-orm`、`postgres`、`@upstash/*`、`@aws-sdk/client-s3`、`@mastra/core`、`resend`）；`next-standalone` 泄露 `playwright`(12.7M)/`esbuild`(22M)/`typescript`(9.1M)/`@img`(18M)；触发 React #418 水合错误；残留 `cloudflare-quant-engine.mjs`(7,333L) 与 `cloudflare-edge-worker.mjs`(3,009L) |
| **M03** | `desktop/scripts/sidecar_entrypoint.py`、`backend/quantpilot_local.spec`、`scripts/build_python_sidecar.py` | 3 | 1,008 | `freeze_support()`、回环地址守卫、`RUNTIME_MODE=local_research`、零密钥打包过滤器、冻结代码哈希清单 | 未压缩体积 **605 MB**（5,110 文件）；冷启 **2.38–3.00s**（占桌面启动 97%）；混入云端包（`sync`/`sentinel`/`onchain`/`adapters`）及 0 引用/云端库（`plotly` 12.67M、`PIL` 10.08M、`botocore` 19.22M、`psycopg2` 8.70M、`ta`、`opentelemetry`、`_duckdb.abi3.so` 48.34M）；**注意：`lxml`(9.07M) 为 `yfinance 1.8.0` 硬依赖，严禁误删** |
| **M04** | `backend/database.py` + `backend/models/` | 25 | 4,208 | SQLite WAL 底座稳定（P95 索引查 0.063ms）；已具备升级前 WAL-safe 备份与回滚工具函数 | **70 张**表严重冗余（策略/信号/账本各多份重复）；**0 个 Alembic 迁移**，`database.py`(1,762L) 塞满 135 处 PG/SQLite 方言分支、8 组手写 `ALTER TABLE` 与 11 组裸 DDL |
| **M05** | `backend/storage/` | 7 | 4,359 | `local_market_store.py`(1,837L) 单标分区 `float64` Parquet + `.tmp` 原子替换 + SHA-256 Manifest + `USER_IMPORTED` 隔离 | 双 Parquet 存储并存（遗留 `parquet_lake.py` 260L `float32` 面板）；外部 v1 写手曾绕过 `LocalMarketStore` 导致 `NVDA 1h` 版本回退；云端 R2/展示代码（`edge_snapshot`/`showcase_pack`/`r2_client`）占 **1,838 LOC** |
| **M06** | DuckDB 全仓调用面 | 2 | ~80 胶水 + 48.34 MB | 无不可替代能力（Polars 2.2 单标下推 0.62ms 持平、500 标全扫 68.7ms 快 3.2× 且原生支持精确 Wilder EWM） | 仅在 `local_market_store.py`(13 处) 与待删 `parquet_lake.py`(7 处) 跑 `read_parquet(?)`；0 回测/0 因子/0 选股使用；与 Polars 经 Arrow 联用触发 **708.5 MB** 双池峰值 |
| **M07** | `backend/data_gateway/` | 30 | 23,514 | `bar_contract.py`、`closed_bars.py`、`as_of_contract.py`、`split_guard.py`、`access_policy.py`、`pit_fundamentals.py` 的合规与 PIT 骨架 | 后端最大包；`gateway.py` **4,722L 巨石**同时混载 5 代数据源适配器；10 个校验/契约文件（3,695L）重叠；美股 1h 合计成交量系统性低于 1d 15–19%（NVDA 0.811 / SPY 0.846）；Stooq 自动源已失效 |
| **M08** | `backend/{quant_core,scoring,engine,ml,orderflow,onchain,library}/` | 85 | 35,820 | `quant_core/indicators.py`(402L) 已成 Python 单一指标真源（`check_indicator_singletons.py` 仅剩 JS 豁免）；`quant_core/{causality,markets,portfolio,quality}.py` | 双主观评分并存（`scoring/fusion.py` 3D 静态加权 + `uzi_skill` 启发式 vs `engine/quant_analysis.py` 6D 分）；双因子库（20 vs 12，因果校验只查 12 个）；双份 `skfolio` 重复实现；`scoring/indicators.py` 仍裹 `ta` 库；`onchain/`(827L) 与 `adapters/`(910L) 偏离桌面主航道 |
| **M09** | `backend/backtest/` + `engine/{portfolio_backtester,signals/signal_backtester,portfolio_runner,portfolio_target_service}.py` + `trading/shadow_engine.py` | 16 | 11,523（+7,333L JS） | `execution_model.py`（四市场税费/滑点/T+1/涨跌停/整手/盘中保守消歧）与 `backtest/engine.py`(1,460L) 单标核 | **7 套并行回测/仿真循环**：`portfolio_backtester.py:251` 存在 **RC-06**（硬编码 `cash_buffer=0.0`、忽略换手与整手、硬编码 `1d`）；`cash_parking.py`(568L) 与 `robustness.py`(815L) 绕过 `execution_model.py` 硬编码 `$1+5bps`；`signal_backtester.py` 无微结构；`strategies.py` 双家族目录（8 vs 6） |
| **M10** | `backend/strategy_lab/` | 8 | 7,405 | `verifier.py`(1,067L) 12 阶段验证框架与冻结门槛锁（`DEFAULT_FROZEN_THRESHOLDS`） | 与 `backend/engine/` 构成**双策略注册中心**（7 表 vs 13 表）与**双沙箱**（405L AST vs 657L DSL + 639L subprocess）；Stage 11 仅查空表 `shadow_sessions`；`0/6` 核心家族通过前向验证；`rsi_reversion@v2` 脏记录仍标 `VALIDATED` |
| **M11** | `backend/api/screener.py` + `services/universe_scan.py` + `frontend/src/features/screener/` | 13 | 12,546 | `screenerStatePersistence.ts`、`AnalysisCoverageSummary`、异步大池任务阈值机制 | 业务逻辑堆在 `api/screener.py`(1,153L)；`max_pb` 后端静默忽略；前端 `screenerHelpers.ts` 重复过滤并含 `FALLBACK_MARKETS` 兜底；全池 721 标的扫描耗时 **374–414s**（因热路径串行在线拉取） |
| **M12** | `api/{signals,alerts,monitor}.py`、`engine/signals/`、`trend/`、`sentinel/`、`decision/`、`services/` | 27+ | ~21,400+ | `direction_scorecard.py` 不可删改审计理念与 A09 幂等告警概念 | **5 套碎片化信号/告警子系统**、**11+ 张表**与 **7 个重叠邮件/通知模块（4,272L）**；`POST /api/signals/confirm-order`（`api/signals.py:411`）**仍存活**，硬编码 `$1+5bps` 并绕过完整 `RiskGuard` 直接篡改 `SimulatedAccount` |
| **M13** | `backend/trading/` + `engine/deployments/` + `services/deployment_ledger.py` | 24 | 18,315 | `EngineDeployment` 虚拟账本 10/10 独立对账 `0.000000` 误差；`risk_guard.py`、`trade_laws.py`、`manual_imported` CSV 导入方向 | **5 路账本脑裂**（`SimulatedAccount`、`ExecutionOrder/Fill`、`ManualLedgerEvent`、`ShadowSession`、`EngineVirtualOrder`）；`execution_service.py` **4,798L 巨石**与 `deployment_runner.py` **3,052L 巨石**（并在 L174–180 在线覆写全局风控上限）；本地 DB 曾遗留 25 条孤儿成交 |
| **M14** | `backend/{research,intelligence}/` + `trading/ai_veto.py` + `engine/ai_strategy_copilot.py` + `frontend/src/mastra/` | 21 | 18,829 | Stage 6 已落地 `<untrusted_data>` 隔离与 `checked_evidence_refs` 引用校验 | 双 AI 栈并存（TS `mastra/` 884L+365L 重复 Python `research/`）；`ai_veto.py`(1,038L) 跨界承载投研压力测试；缺少 SEC 4 维时间模型、FRED AI 训练拦截、Ollama Loopback SSRF 防护与 3 表假设账本 |
| **M15** | `frontend/src/`（`app`/`components`/`features`/`lib`/`hooks`/`styles`） | 286 | 125,674 | `lib/indicators.ts`、`lib/scoreBands.ts`、`styles/globals.css` Apple Liquid Glass 基础色对与涨跌色切换、`replaySlice.ts`、`po3Levels.ts` | **35 个不可达死文件（11,312 LOC）**；**12,345L 0 引用 `openapi.ts`** vs 8,698L 手写 API 包装；3 个客户端闪屏重定向页；15 个 `>1,000L` 巨石组件（`ChanlunChart.tsx` 2,044L 未挂载、`CandlestickChart.tsx` 1,014L、`settings/page.tsx` 1,313L 等）；12 个活跃 `recharts` 文件；229 处 `--glacier-*` 引用 across 67 文件 + 19 处非法 `scoreBands` 硬编码 |

---

## 3. 代码重构与资产迁移总矩阵（Round 2 仲裁定稿）

> **处置分级定义**：
> - **Reuse Directly（直接复用）**：已验证稳定、符合 2.0 架构与硬规则，原样或微调保留。
> - **Refactor & Consolidate（重构收口）**：保留核心领域算法，合并多头脑裂、拆分巨石文件、统一 Schema。
> - **Replace（架构替换）**：底层技术路线或依赖存在结构性硬伤，以更优单栈洁净替换。
> - **Retire（物理退役删除）**：死代码、云端 SaaS 残留、被替代的旧引擎或违规路径，直接删除。

### 3.1 核心模块与依赖处置全表

| 资产 / 子系统 | 仓库路径 / 依赖标识 | 实测规模 | 2.0 处置 | 关联仲裁 | 风险 | 工作量 | 2.0 具体执行动作 |
| :--- | :--- | --: | :---: | :---: | :---: | :---: | :--- |
| **Electron 35 安全桌面壳** | `desktop/main/{index,ipcHandlers,lifecycle,runtimeConfig,securityPolicy,sidecarManager,windowState}.ts`、`desktop/preload/*` | 2,616 LOC | **Reuse Directly** | ADR-01 / 1.2 | 低 | M | 锁定 Electron 35（否决 Tauri v2 重写）；删除 `nextProc` 启动分支；新增 `app://quantpilot.local` 协议、`onBeforeSendHeaders` 透明 Token 注入、`workspace-state.v2.json`、副窗上限收窄 `6 -> 4` + `BroadcastChannel` 同步、Bottom-Up 签名公证 |
| **单一数学指标真源** | `backend/quant_core/{indicators,causality,markets,portfolio,quality}.py`、`frontend/src/lib/indicators.ts` | 2,780 LOC | **Reuse Directly** | ADR-08 / 4.1 | 低 | S | 保持唯一数学真源；前端 `indicators.ts` 作为离线/回放镜像受跨语言 `<1e-10` 黄金测试锁死；清除 `scoring/indicators.py`、`engine/indicators_builtin.py`、`strategy_lab/indicators.py` 冗余包装及 `ta` 依赖 |
| **四市场微观结构与日历真源** | `backend/backtest/execution_model.py`、`backend/backtest/closed_bars.py`、`backend/services/market_calendar.py` | 1,688 LOC | **Reuse Directly** | ADR-09 / 7.1 | 低 | S | 保留唯一四市场费用/滑点/T+1/涨跌停/整手/交易日历真源；升级 `ExecutionModel v2` 补齐次级周期消歧、多币种 FX 折算、公司行动事件、美股借券费与加密资金费率 |
| **高性价比组合优化器栈** | `skfolio 1.15.10` + `cvxpy-base` + `clarabel`（合并至单一 `backend/quant_core/portfolio_optimizer.py`） | 5.08 MB（已装） | **Reuse & Consolidate** | ADR-07 / 3.1 | 低 | S | **否决 `Riskfolio-Lib`**（省 +60–100 MB）；合并 `backtest/validator.py` 与 `trading/portfolio_diagnostics.py` 双份调用至单一门面；在 `.spec` 中**排除 `plotly`（立省 12.67 MB）**并删未装死项 `scs`/`osqp`；`equal_weight`/`inv_vol` 走纯 NumPy 快路径 |
| **`yfinance` XML 解析硬依赖** | `lxml>=4.9.0`（Sidecar `_internal/lxml`） | 9.07 MB | **Reuse Directly** | ADR-01 / 1.1 | 低 | — | **纠偏保留**：`yfinance 1.8.0` 运行时硬依赖 `lxml`，严禁加入 PyInstaller `excludes`；由冻结 Sidecar 实拉单测守门 |
| **本地安全认证与单标 Parquet 核心** | `backend/security/local_auth.py`、`backend/storage/local_market_store.py`（核心单标分区写路径） | 2,400+ LOC | **Reuse & Upgrade** | ADR-06 / 2.3 | 中 | M | 保留单标原子写入（`.tmp + fsync + os.replace`）与回环 Token；升级至 **26 列 `BarIdentity v2`**（补 `available_at_utc`、`session_type`）、事实层锁 `RAW`；CI AST 禁止任何绕过 `LocalMarketStore.commit_bars()` 的直写 Parquet |
| **SQLite Schema 与迁移层** | `backend/database.py`(1,762L) + `backend/models/*.py`(24 文件, 70 表) | 4,208 LOC | **Refactor & Consolidate** | ADR-04 / 7.1 | 高 | L | 引入 **Alembic** 线性迁移 + `PRAGMA user_version` 启动快路径（省 400–700ms）；剥离本地端 PG 方言分支；**70 表收敛至 ~28–32 张规范核心表** |
| **5 路交易账本 → 6 表复式账本** | `SimulatedAccount`、`ExecutionOrder/Fill`、`ManualLedgerEvent`、`ShadowSession`、`EngineVirtualOrder` + `execution_service.py`(4,798L) + `deployment_runner.py`(3,052L) | 18,315 LOC | **Refactor & Consolidate** | ADR-10 / 7.1–7.3 | 极高 | XL | 物理收口为**唯一 6 表不可变复式账本**（`accounts`、`ledger_orders`、`ledger_fills`、`ledger_cash_events`、`position_lots`、`equity_snapshots`），按 4 类 `book_type`（`SHADOW_VIRTUAL`/`LOCAL_PAPER`/`MANUAL_IMPORTED`/`BROKER_READONLY`）硬隔离；库级锁死 `live_execution_locked_off = 1`；三态归因（`ATTRIBUTED_STRICT`/`ATTRIBUTED_DEVIATED`/`UNATTRIBUTED(NULL)`）；拆分巨石文件 |
| **5 路信号/告警 → 3 表统一中心** | `api/{signals,alerts,monitor}.py`、`engine/signals/*`、`trend/monitor.py`、`sentinel/*`、`decision/*`、`services/{price_alerts,realtime_monitor,signal_ledger,tv_webhook,report_delivery}.py` | ~21,400 LOC | **Refactor & Consolidate** | ADR-08 / 5.1–5.4 | 高 | L | **立即删除 `POST /api/signals/confirm-order`**；11+ 张表收敛至 **3 表**（`unified_signal_events` + A09 6 元组去重键、`signal_deliveries`、`signal_posterior_outcomes` 双轨记分卡）；7 个重叠邮件模块收口为 1 个可选本地通知适配器；强制隔离 `FORMAL`/`RESEARCH_OBSERVE`/`RISK_STOP` |
| **7 路回测/仿真 → 单核双时钟引擎** | `backtest/{engine,strategies,cash_parking,robustness}.py`、`engine/{portfolio_backtester,signals/signal_backtester,portfolio_runner}.py`、`trading/shadow_engine.py` | 11,523 LOC | **Refactor & Consolidate** | ADR-08 / 3.2 | 高 | XL | 统一收口为 **`quantpilot_engine_v2`**（单核双时钟 `ReplayClock`/`LiveClock`，六端消费同一 `CompiledStrategyIR` + `StrategySnapshot`）；立即修复 `RC-06`（`cash_buffer=0.0`）与 `cash_parking`/`robustness` 绕过 `execution_model.py`；废除 `PortfolioBacktester` `1d` 硬编码；删除 `builtin_portfolio_adapters.py` |
| **双策略注册中心 + 双沙箱 + 双因子库** | `backend/strategy_lab/*`(7,405L) + `backend/engine/{factors/*,evolution,dsl_compiler,sandbox_runner}.py`(3,916L) | 11,321 LOC | **Refactor & Consolidate** | ADR-08 / 3.2 | 高 | L | 合并 `strategy_versions` + `engine_strategy_versions`；合并为唯一 `StrategySpec v2` Schema（L1 `dsl_ast` + L2 版本化因果原语 + 唯一无凭据子进程沙箱）；20 因子 + 12 因子合并为唯一 Polars `backend/factor_lab/`（补行业中性化 + Benjamini-Hochberg FDR + 借券成本 + VIF）；统一 `StrategyMortalityEngine` |
| **数据网关巨石 → 5 源 US-First 核心栈** | `backend/data_gateway/`（30 文件，`gateway.py` 4,722L） | 23,514 LOC | **Refactor & Consolidate** | ADR-05 / 2.1 | 高 | L | 拆分 4,722L 巨石，合并 10 个校验契约文件至 3 个；Phase 1–2 收敛 **5 个高信度免费核心源**（Alpaca Free + yfinance、SEC EDGAR、US Treasury + CBOE CDN、Binance Vision + Coinbase Public、可选 Massive Basic）；永久移除 Stooq 自动源；强制腾讯 A 股 `×100` 单位校验；FRED 标 `ai_training_allowed=0` 禁入 ML/云端 LLM |
| **AI 投研与假设账本统一** | `backend/research/*`(2,032L) + `trading/ai_veto.py`(1,038L) + `engine/ai_strategy_copilot.py`(688L) | 3,758 LOC | **Refactor & Consolidate** | ADR-11 / 6.1–6.4 | 中 | M | `research/` 吸收 `ai_veto.py` 压力测试；财务引擎唯一读取 `sec_xbrl_facts_pit`（4 维时间模型 + YTD 差分还原单季）；新增 `OllamaLoopbackGuard`（`127.0.0.1:11434` 零跳转防 SSRF）与 `PrivacyEgressScrubber`；落地唯一 `EvidenceRef v2` 与 3 表 `investment_hypotheses` |
| **OpenAPI 前端客户端分裂** | `frontend/src/lib/generated/openapi.ts`(12,345L, 0 引用) vs `frontend/src/lib/api/*.ts`(8,698L) | 21,043 LOC | **Refactor & Consolidate** | ADR-01 / 8.0 | 中 | M | 终结双轨浪费：以轻量 `openapi-fetch` 正式消费由 v2 精简路由生成的 `openapi.ts`，按模块逐步删减 8,698L 手写重复类型与 `fetch` 包装 |
| **Next.js 15 Standalone → Vite 6 SPA** | `frontend/next.config.mjs`、`app/api/qp/`、`desktop/scripts/stage_next_standalone.mjs`、`node_modules` 打包 hack | 154 MB / 4,030 文件 / 245 MB RAM | **Replace** | ADR-01 / 1.1 | 中 | M（7–8d） | 迁移至 **Vite 6 + React 19 + TanStack Router + TanStack Query 纯 SPA**；薄适配 `@/lib/router` 替换 67 处 `next/link` + 24 处 `next/navigation` + 16 处 `next/dynamic`；Electron `app://` 零拷贝投递静态产物（`<8 MB`）；消除 Node 子进程与 React #418 水合错误 |
| **闲置 DuckDB → Polars 2.2 + PyArrow 26** | `_duckdb.abi3.so`(48.34 MB)、`local_market_store.py` 13 处 `_duckdb_select` | 48.34 MB + 708.5 MB 陷阱 | **Replace** | ADR-06 / 2.2 | 低 | S（1.5–2d） | 从 Sidecar 物理移除 `duckdb`；13 处 `_duckdb_select` 替换为 `pl.scan_parquet().filter().select().collect()`；跨标批量扫描按 `<=100` 标/批分块，物理根除 `708.5 MB` 双池峰值 |
| **分裂图表栈 → `QuantChartEngine (LWC v5)`** | `ChanlunChart.tsx`(2,044L)、`CandlestickChart.tsx`(1,014L)、`recharts`（12 活跃文件 + 1 死文件） | 3,058+ LOC + 双图表库 | **Replace** | ADR-12 / 4.1 | 中 | L（14–16d） | 升至 **`lightweight-charts v5`** 构建唯一 `QuantChartEngine`（原生 Multi-Pane + `ISeriesPrimitive` 7 画线 + 拖拽计划线）；物理删除 `ChanlunChart`/`CandlestickChart`；**严禁 ECharts**；Phase 2 内彻底卸载 `recharts`（时序迁 LWC v5，柱/占比图迁 `<200L` 令牌 SVG 原语） |
| **单进程 GIL 队列 → 混合 `--job-worker`** | `backend/jobs/runner.py`（仅 `ThreadPoolExecutor(max=2)`） | 1,100+ LOC | **Replace** | ADR-03 / 1.4 | 中 | M | 解耦 Sync（后台增量拉取）与 Scan（纯本地 Polars 扫 Parquet `<=2–5s`）；Polars/I/O 走 `ThreadPool(max=2)`，重回测/网格/ML/沙箱派发 `quantpilot-local-api --job-worker` 隔离子进程（`os.nice(10)`、SSE 进度、3s 超时 `SIGKILL`、Windows Job Object + Parent Watchdog 0 孤儿） |
| **主观 3D/6D 评分 → 客观证据三元组** | `scoring/fusion.py`(513L)、`engine/quant_analysis.py`(775L)、19 处非法 `scoreBands` 硬编码 | 1,288+ LOC | **Replace / Retire** | ADR-09 / 3.3 & 8.3 | 中 | S（2–3d） | 立即删除 6D 主观总分与 `score_rank`；3D 分永久禁入排序/选股/信号/Tab 1；剥离 `uzi_skill` 启发式加减分；全站改用「客观 Regime + 策略 OOS 证据 + 可核验硬指标分位」；同步修订 `AGENTS.md` #3/#5 |
| **35 个前端不可达死文件 + 3 闪屏跳转页** | 详见 §3.2 完整清单（`Ml5YearWorkbenchPanel`、`FormalSignalsAndVirtualAccountPanel`、死 `features/trend/*` & `features/workbench/*` 等） | **11,312 LOC**（+97L 跳转页） | **Retire** | ADR-01 / 1.1 | 极低 | S（0.5d） | BFS 实证 0 可达，Phase 0 直接物理删除；`app/{trend,predictions,research}/page.tsx` 改由路由配置级无损重定向取代 |
| **8 个云端 SaaS npm 依赖 & 边缘/云端代码** | `better-auth`、`drizzle-orm`、`postgres`、`@upstash/redis`、`@upstash/ratelimit`、`@aws-sdk/client-s3`、`@mastra/core`、`resend`；`cloudflare-quant-engine.mjs`(7,333L)、`cloudflare-edge-worker.mjs`(3,009L)、`frontend/src/{db,mastra,app/api/{auth,cron,mastra}}`、`backend/storage/{parquet_lake,r2_client,edge_snapshot,showcase_pack}.py`、`backend/{sync,onchain,adapters}/`、`backend/worker.py` | **19,129+ LOC** + 8 npm 包 | **Retire** | ADR-02 / 1.3 | 低 | M（2d） | 从 2.0 桌面主仓物理删除；清零 `check_indicator_singletons.py` 最后 **18 处**豁免；如需公网展示站仅走纯静态 `vite build` + 脱敏只读 JSON 部署至 Pages；24/7 离机由 Phase 6 可选单向 VPS 插件承接 |
| **Sidecar 无用二进制包与 Glacier 历史资产** | PyInstaller 排除 `plotly`(12.67M)、`PIL`(10.08M)、`botocore/boto3`(19.22M)、`psycopg2`(8.70M)、`ta`、`opentelemetry`；229 处 `--glacier-*` & 45 行深色 `!important`；`docs/screenshots/01–33*.png`(31.17 MB) & `docs/design/approved/reference/`(14 MB) | **50.7 MB 二进制** + **45.2 MB 过期图** | **Retire** | ADR-01 / 1.1 & 8.1 | 低 | S | `.spec` 显式排除无用库；CSS 清理全部 Glacier 别名与半像素字号，收敛至方向 C 单一令牌（`#0B0F17`/`#141923` 深色底）；清理 45+ MB 过期 Glacier 截图 |

### 3.2 待物理删除的 35 个前端不可达死文件清单（BFS 实测 `11,312 LOC`）

Phase 0 可直接一次性 `git rm`（零导入可达性已由全仓 `frontend/src/app/**` + `middleware.ts` 导入图核实）：

| 分组 | 死文件清单（LOC） | 分组小计 |
| :--- | :--- | --: |
| **废弃旧工作台大面板（10 个）** | `FormalSignalsAndVirtualAccountPanel.tsx`(1,078L)、`Ml5YearWorkbenchPanel.tsx`(1,055L)、`QuantAnalysisWorkbenchPanel.tsx`(962L)、`PineWebhookBridgeCard.tsx`(599L)、`LlmSettingsCard.tsx`(348L)、`SectorHeatmapCard.tsx`(312L)、`WebhookSettingsCard.tsx`(299L)、`ChanlunPendingCard.tsx`(259L)、`OrderflowAblationCard.tsx`(222L)、`MarketThermometerCard.tsx`(156L) | **5,290 LOC** |
| **废弃 `features/trend/` 视图（7 个）** | `TrendCenterStage.tsx`(825L)、`TrendVerdictColumn.tsx`(455L)、`TrendWatchlistColumn.tsx`(323L)、`TrendReplayPanel.tsx`(294L)、`TrendIndicatorDetail.tsx`(271L)、`TrendSignalTable.tsx`(187L)、`ChanlunEventStudyCard.tsx`(141L) | **2,496 LOC** |
| **废弃 `features/workbench/` 与 `features/home/` 列（11 个）** | `WorkbenchWatchlistColumn.tsx`(640L)、`HomeBottomRow.tsx`(488L)、`WorkbenchHeroAndPulse.tsx`(315L)、`WorkbenchBottomRow.tsx`(301L)、`MarketOverviewCard.tsx`(279L)、`MarketComparisonChart.tsx`(226L)、`WorkbenchRiskColumn.tsx`(223L)、`WorkbenchLeftColumn.tsx`(104L)、`quantAnalysisMetrics.ts`(90L)、`TrustPanel.tsx`(67L)、`RefreshCountdownBadge.tsx`(46L) | **2,779 LOC** |
| **其余零引用碎片文件（7 个）** | `ScreenerFilterPanel.tsx`(328L)、`StockNewsCard.tsx`(102L)、`predictionHelpers.ts`(96L)、`StockOverviewTab.tsx`(76L)、`lib/email.ts`(72L)、`hooks/useSymbolParam.ts`(67L)、`lib/utils.ts`(6L) | **747 LOC** |
| **合计（不含待替换的 `ChanlunChart.tsx` 2,044L 与 3 个重定向页 97L）** | **35 个文件** | **11,312 LOC** |

### 3.3 瘦身与性能收益总账（实测基线 → 2.0 架构目标）

| 瘦身来源 | 解包 `.app` 体积变化 | 安装包 `.dmg` 估算变化 | 空闲常驻 RAM 变化 | 消除的核心风险 |
| :--- | --: | --: | --: | :--- |
| 移除 `next-standalone` → Vite 6 SPA | **-148 MB**（`-3,990` 文件） | **-48 MB** | **-245 MB**（消除 Node 子进程） | 根除 `playwright`/`esbuild` 泄露、双端口与 React #418 水合 Bug |
| 退役 `_duckdb.abi3.so` → Polars 2.2 | **-48.3 MB** | **-16 MB** | **根除 708.5 MB 双池峰值** | 单一列式心智，100 标分块峰值 RSS `<= 320 MB` |
| Sidecar 排除 `plotly`/`PIL`/`botocore`/`psycopg2`/`ta`/`otel`（保留 `lxml` + `skfolio`） | **-60 ~ -75 MB** | **-20 ~ -25 MB** | 惰性导入降冷启基线 `-40~80 MB` | 打包速度加快；`yfinance` 0 `ImportError`；净省 `plotly` 12.67 MB |
| **合计净收益（对比 v4.6.0 `1.02 GB / 350 MB / 750–850 MB RAM`）** | **`~750 -> ~620–680 MB`** | **`350 MB -> ~215–250 MB`** | **`750–850 MB -> ~420–500 MB`** | 叠加骨架屏异步启动与 `PRAGMA user_version`，感知首帧 `<0.4s`，冷启 `<1.5–2.0s` |

---

## 4. `V-01..V-08` 策略验证债务隔离与 Phase 0 清算台账

> **科学诚实零容忍红线**：以下 8 项历史债务在 Phase 0 未全部清零与机械门禁转绿前，**禁止合入任何 2.0 策略或 UI 新特性 PR**，且任何文档、UI 与 AI Copilot 均**严禁**将以下不可复现或回填污染的历史声明引用为策略盈利证据。

| 编号 | 涉事位置 / 历史对象 | 历史/库内声称 | 实证客观真相（独立复算/源码核验） | 强制隔离标签 | Phase 0 物理清算动作 | 自动化 CI 验收门禁 |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| **V-01** | `strategy_validations.id=1` / `strategy_versions.id=14`（`rsi_reversion@v2-80fb5b17276b`, SPY）及前端“前10阶已验真”徽标 | 库内存 OOS **+110.78%**（12 笔, Sharpe **6.36**）、全样本 **+2,133.43%**、`lifecycle_state=VALIDATED` | 产于 2026-12-08 Wilder RSI 修复之前；同 75/25 SPY 760 根 K 线独立 Wilder 复算仅 **+0.08%（无止损, 5 笔）** / **-6.12%（6%/15% 止损, 6 笔）**，误差达两个数量级 | `REVOKED_NON_REPRODUCIBLE` | 一次性迁移降级该记录至 `REVOKED_NON_REPRODUCIBLE`；所有验证结果强绑定 `code_hash + indicator_manifest_hash + dataset_sha256`，失配即自动失效 | 断言 DB 中 `VALIDATED` 且 `code_hash` 失配记录数 `== 0` |
| **V-02** | 6 大核心研究家族（`backend/strategy_lab/family_arena.py`, `CORE_6_RESEARCH_FAMILIES`） | 6 大家族已全部实现并入场竞技场 | 在冻结机构门槛（`OOS Sharpe >= 0.60`、`DSR >= 90%`、`PBO <= 0.35`、2x 成本 `>0%`、日线 `>=20` 笔、Stage 11 `>=14d / >=10` 笔）下，真实 NVDA 日线实测 **0 / 6 通过验证**（`stage8_acceptance_report.json`: `validated=0, eliminated=6`） | `UNVALIDATED_RESEARCH_CANDIDATE`（`0/6`） | 界面诚实挂出 `0/6 已验真` 记分板；严禁放宽 `DEFAULT_FROZEN_THRESHOLDS` 凑通过率，严禁将“代码已实现”包装为“策略已盈利” | `ThresholdTamperingError` 单测 + 冻结阈值快照校验 |
| **V-03** | 10 个活跃 `VIRTUAL_PAPER` 部署（`engine_deployments` #1–10，129 笔 `FILLED`）与空表 `shadow_sessions` | 对外呈现为运行中的“影子舰队”129 笔模拟业绩 | 部署建于 2026-12-07，但成交始于 2026-11-16（11 月回填 80 笔），真实前向仅 **2–3 天**；10 个版本全为 `RESEARCH`；同时 `shadow_sessions=0` 却独占 Stage 11 门禁 | `BACKFILL_CONTAMINATED_NOT_FORWARD` | 订单强制新增不可变 `execution_origin`（`BACKFILL \| REPLAY \| FORWARD`）；历史回填单全部标 `BACKFILL` 且硬排除出 Stage 11；Stage 11 统一接入 `book_type='SHADOW_VIRTUAL'` 并退役 `shadow_sessions` | `test_unified_ledger_invariants.py` 断言 `BACKFILL` 计入 Stage 11 笔数 `== 0` |
| **V-04** | `backend/engine/shadow_fleet_benchmarks.json`（3,188L） | 展示 `7 PASS / 3 WARN` 静态回测榜单 | 2026-12-03 生成的历史 2 年回测快照（零前向时间），且本身 3/10 策略 WARN/FAIL（ETF 盲测 -12.26%、加密/港股 2x 成本转负） | `HISTORICAL_BACKTEST_NOT_FORWARD` | 禁止作为运行态/前向业绩展示；绑定 `strategy_code_manifest.json` 哈希自动过期失效 | 前端看板 0 消费静态 benchmark JSON 作为运行业绩 |
| **V-05** | 多因子研究（`engine/factors/analyzer.py` 20 因子 + `strategy_lab/factors.py` 12 因子） | 历史报告曾展示高 ICIR 与正多空收益 | 4 项方法论硬缺口：（1）缺 PIT 退市成分（幸存者偏差）；（2）零行业/市值中性化；（3）多空未扣融券借券费；（4）零 Benjamini-Hochberg FDR 校正，且 20 因子未查 Holdout 污染 | `EXPLORATORY_SURVIVORSHIP_BIASED` | Phase 0 对现有因子产出强制挂探索性警示并默认只示 Long-Only 扣费净值；Phase 4 合并双目录补齐行业中性化、FDR、融券费率参数与 `survivorship_coverage_ratio < 95%` 置顶横幅 | `verify_factor_causality.py` 接入 CI 并覆盖全量合并因子 |
| **V-06** | 4 个独立复算与因果审计脚本（`scripts/verify_{indicators,backtest,ledger}_independent.py`、`verify_factor_causality.py`） | 文档将其列为核心可信证据 | 核查 `.github/workflows/ci.yml` 证实 **0 / 4** 接入 CI，PR 合并无机械拦截 | `UNENFORCED_VERIFICATION_GATE` | 在 Phase 0 将全部 4 个脚本（配离线确定性夹具）正式写入 `.github/workflows/ci.yml` 设为 PR 必过阻断门禁 | CI 刻意注入篡改夹具验证退出码非零且阻断合并 |
| **V-07** | `RC-06` 组合约束漂移（`portfolio_target_service.py` vs `portfolio_backtester.py:251` & `deployment_runner.py`） | 目标组合预览显示已含现金缓冲、换手上限与整手约束 | `portfolio_backtester.py:251` 硬编码 `cash_buffer=0.0`，缺失 `max_turnover`、`min_trade_threshold`、`board_lot`，实测 `consistency.same=false` | `RUNTIME_CONSTRAINT_GAP` | 将同一 `PortfolioSpec` 约束链完整透传至回测器、配置预览与部署运行器（保留紧急止损优先权），并移除 `deployment_runner.py:174-180` 私自覆写 `RiskPolicy` 代码 | `test_rc06_portfolio_constraint_parity.py` 断言 `consistency.same == true` |
| **V-08** | 撮合成本旁路与多周期成交量差（`cash_parking.py` 568L、`api/signals.py:411`、US 1h 成交量） | 声称全站唯一撮合模型与一致多周期行情 | `cash_parking.py`、`robustness.py` 与 `POST /api/signals/confirm-order` 绕过 `execution_model.py` 硬编码 `$1 + 5bps`；US 1h 合计成交量比 1d 少 15–19%（NVDA 0.811 / SPY 0.846） | `ACCOUNTING_AND_DATA_LEAK` | 物理删除 `POST /api/signals/confirm-order`（返 404/410）；将 `cash_parking.py` 与 `robustness.py` 迁入 `execution_model.py`；在 `BarIdentity` 诊断中显式披露 1h vs 1d 成交量偏差 | AST 检查全仓 0 自定义 bps 常数；确认端点 HTTP 404/410 |

---

## 5. PART 2.4 文档权威层级与退役治理矩阵

### 5.1 QuantPilot AI 2.0 四级文档权威体系

为彻底终结“多份旧文档互相打架导致后续 AI Agent 与开发者误入云端 SaaS / Glacier UI / 3D 主观分歧途”的问题，仓库确立唯一文档权威层级（**高优先级覆盖低优先级，冲突时一律以高优先级为准**）：

1. **Tier 1 — 唯一权威宪章与 2.0 锁定蓝图**：`AGENTS.md`（同步修订 v2：去主观 3D/6D 分、纳入 Vite 桌面与独立验证 CI 门禁）+ `docs/v2_architecture/`（`README.md`、`01`–`15`、`cross_review_log.md`）。
2. **Tier 2 — 有效专题支撑规范**：`README.md`（按 2.0 桌面工作台重写）、`docs/README_GUIDELINES.md`、`docs/PO3结构位说明.md`、`docs/design/references/apple-liquid-glass/`（含 `ADAPTATION_QuantPilot.md`）及按 2.0 `6+1` 路由与方向 C 令牌同步升级后的 `docs/design/approved/`（`pages.json`、`布局合同.md`、`验收清单.md`、`reference_v3/`）。
3. **Tier 3 — 只读历史档案（`docs/archive/`）**：仅作法证溯源与历史里程碑备查，**严禁作为 2.0 架构依据或当前运行态声明引用**。
4. **Tier 4 — 物理退役删除**：与 2.0 方向直接冲突的旧云端规范、Glacier 设计稿与 45+ MB 过期截图，直接清理以消除仓库污染。

### 5.2 全仓文档逐项处置清单（覆盖全部根目录 `.md` 与 `docs/` 目录）

| 文档路径 / 目录 | 文件数 / 规模 | 现状与冲突点 | 2.0 权威处置 | 具体执行动作 |
| :--- | --: | :--- | :---: | :--- |
| **`docs/v2_architecture/*`** | 17+ 文档 + 原型 | QuantPilot AI 2.0 唯一系统架构、设计、路线与验收总蓝图 | **Tier 1 唯一真源** | 锁定为后续 Phase 0–7 全部开发 PR 的最高技术依据 |
| **`AGENTS.md`** | 1 / 48L | 计算硬规则与设计准绳；但规则 #3/#5 仍绑定 1.x 3D 评分且未含 Vite/4 脚本 CI 门禁 | **Tier 1 保留并升级** | Phase 0/1 修订为 2.0 宪章：规则 #3/#5 升格为“零主观综合分·全证据驱动”；补充 4 独立验证脚本 CI 命令与零死代码门禁 |
| **`README.md`** | 1 / 172L | 混杂 `workers.dev`/Railway/Neon 云端演示与本地 `.dmg`；存在“legacy 模拟账户只读”失实表述 | **Tier 2 保留并重写** | 以「本地优先桌面量化投研工作台 2.0」重写；移除云端 SaaS 主链接；同步更新实测证据与真机平台说明 |
| **`docs/README_GUIDELINES.md`** | 1 / 272L | README 诚实写作与证据标准 | **Tier 2 保留更新** | 保留核心原则，更新桌面端 macOS/Windows/Linux 核验范例 |
| **`docs/PO3结构位说明.md`** | 1 / 76L | 清晰的 PO3 结构位方法论与边界说明 | **Tier 2 保留** | 迁入 `docs/specs/po3_levels.md` 或原位保留作为指标方法论附注 |
| **`docs/design/approved/{Apple改版方案,布局合同,pages.json,验收清单,自动化校验说明,执行指令}`** | 6 / 941L | 1.x 5+1 路由与 Apple 改版合同；含“8 导航项”笔误与“全云端”副标题 | **Tier 2 升级合并** | 按 ADR-13/14/15 升级至 **2.0 方向 C + `6+1` 规范路由 + 44px 顶栏 + 56/184px 侧栏 + 6 视口几何合同**；新基线写入 `reference_v3/`（获批前不覆写 `reference_v2/`） |
| **`docs/design/references/apple-liquid-glass/`** | 24 / ~1.5 MB | `apple-design-skill` 权威参考与适配说明 | **Tier 2 保留精简** | 保留 `SKILL.md`、`tokens.css`、`review.md`、`checklist.md` 与 `ADAPTATION_QuantPilot.md`；可裁剪非必要重复示例 PNG |
| **`docs/design/approved/{README.md,仓库规则补充.md}`** | 2 / 29L | 残留“冰川白首页及八张子页”旧文案与已合并碎片 | **Tier 4 退役删除** | 避免误导 Agent 恢复 Glacier 风格与旧导航，直接删除 |
| **`docs/design/approved/{S4-1验收,S4-2验收,S4-final验收,实施记录}.md`** | 4 / 2,252L | 1.x S4 视觉迁移日志（`实施记录.md` 达 1,185L） | **Tier 3 归档只读** | 移入 `docs/archive/v1_design_s4/`，2.0 改版验收改用独立 `docs/v2_architecture/acceptance_log.md` |
| **`docs/design/approved/reference/` & `reference_v2/`** | 16 / 25 MB | `reference/`(14 MB) 为淘汰 Glacier 稿；`reference_v2/`(11 MB) 为 1.x 视觉参考 | **Retire (`reference/`) / Keep-Transition (`reference_v2/`)** | 删除 14 MB 过期 Glacier `reference/`；`reference_v2/` 仅保留至 `reference_v3/` 正式签批生效后归档 |
| **`docs/UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md`** | 1 / 189L | 含有效 C01–C18 契约，但 §6 混杂 Vercel Cron / “V7.0 印钞机”营销语言 | **Tier 3 抽离后归档** | 有效契约已完整吸收进 `docs/v2_architecture/06`–`08`；原文件移至 `docs/archive/v1_specs/` 并加注过期警示 |
| **`docs/REFACTOR_CLOUDFLARE_LOCAL_DATA_PLAN.md`** | 1 / 96L | S/B/C/D 数据合规分级仍有价值，但 CF Named Tunnel + Supabase 拓扑已废弃 | **Tier 3 抽离后归档** | 合规分级已升级并入 `04`/`05`；原文件归档至 `docs/archive/cloud/` |
| **`docs/PRODUCT_REBUILD.md`** | 1 / 62L | 含可复用竞品与因果原则，但 §3.1 假设云端优先 | **Tier 3 抽离后归档** | 原则已吸收进 `01`–`02`；原文件移至 `docs/archive/v1_specs/` |
| **`docs/HANDOFF_2026-12-12.md`** | 1 / 54L | `da4b6e0` 时点事实交接，已被后续提交与 Stages 1–8 覆盖 | **Tier 3 归档只读** | 移至 `docs/archive/handoffs/`；其 S5 债务已全量入册本文 §4 `V-01..V-08` |
| **`docs/V45_{HANDOFF_PROGRESS,ACCEPTANCE_MATRIX_A01_A48,BASELINE_AND_BENCHMARKS}.md`、`docs/V46_MARKET_INTELLIGENCE_DELIVERY.md`** | 4 / 491L | v4.5/v4.6 交付档案与 Linux 基线 | **Tier 3 归档只读** | 移至 `docs/archive/v4_releases/`；核心基线与 A01–A48 映射已继承进 `15_independent_technical_validation_and_acceptance.md` |
| **`docs/ROADMAP.md`** | 1 / 624L | 充斥 Vercel/Supabase/Better Auth/Upstash/Glacier 历史架构图 | **Tier 3 归档只读** | 移至 `docs/archive/ROADMAP_V3_V4.md`，由 `docs/v2_architecture/14_phased_development_plan.md` 取代 |
| **`docs/audit/`**（54 `.md` + 38 证据文件） | 92 / 4.8 MB | Phase 0 / W0–W3 / V2.1 S1–S5 历史审计流，早晚期混合已修复与未修复缺陷 | **Tier 3 归档只读** | 整体移至 `docs/archive/audit_v1_v21/`，顶部加 README 声明不可未经复跑直接当现状引用 |
| **`docs/qp38/` & `docs/qp50/`** | 58 / 4.9 MB | 历史 38 项与 50 项整改追踪表与截图 | **Tier 3 归档只读** | 移至 `docs/archive/remediation_qp38_qp50/` |
| **`docs/NEXT_IMPROVEMENT_PLAN.md`** | 1 / 356L | **直接冲突**：主打全云端单域名公开站（`qp.16150587.xyz`）与多用户 SaaS | **Tier 4 退役** | 3 项平台无关代码债（`RC-06`、遗留策略审计、双因子引用）已吸收进 Phase 0；文档退役归档并移出根目录引用 |
| **`docs/DEPLOYMENT.md`** | 1 / 103L | 全云端部署指南（Cloudflare + Railway + Neon + Vercel/Supabase） | **Tier 4 退役替换** | 移至 `docs/archive/cloud/`；2.0 以桌面打包公证与可选单向 VPS 插件指南取代 |
| **`docs/UI_UX_DESIGN_SPEC.md`** | 1 / 366L | 已完全废弃的 **Glacier Glass** 10 页旧视觉规范 | **Tier 4 物理删除** | 持续误导新代码引入 Glacier 令牌与旧 7 项侧栏，直接删除 |
| **`docs/GEMINI_顾问提示词.md`** | 1 / 128L | 一次性外部顾问提示词产物 | **Tier 4 物理删除** | 非产品或工程文档，清理出 `docs/` |
| **`docs/screenshots/01–33*.png`**（31.17 MB）+ `readme-*.{jpg,png}` | 40 / 32.8 MB | 33 张过期 Glacier 界面大图占仓库 31.2 MB | **Tier 4 删除旧图 / 重制新图** | 删除全部 `01–33*.png` 立省 **31.17 MB** 检出体积；`readme-*` 改为从 2.0 Apple Hybrid Workbench 实机桌面版重截 |
