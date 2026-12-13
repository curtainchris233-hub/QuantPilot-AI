# QuantPilot AI `v4.5.0` 全景验收矩阵（`A01–A48`）

> **目标版本**：QuantPilot AI `v4.5.0`（桌面端本地量化工作站 + 云端量化服务，依据《开发实施手册 v1.1》）  
> **验证日期（UTC）**：`2026-11-28`  
> **诚实口径声明**：
> - 下表严格区分 **Linux 自动化离线/契约/黑盒 E2E 已实测通过项** 与 **物理目标硬件真机（Apple Silicon Mac mini M4 / MacBook Pro M1 与 Windows 11 Ryzen 7 5700X）待真机验证项**。
> - 任何未在真实物理 macOS / Windows 主机上直接点击启动的桌面安装包体验与硬件跑分，均诚实标注为 **`未执行（待目标真机验证）`**，绝不伪造真机通过结果。

---

## 1. 验收总览统计

| 维度 | 覆盖范围 | Linux 自动化 / 黑盒 E2E 校验状态 | 物理 macOS / Windows 真机状态 |
|---|---|---|---|
| **桌面端与运行隔离** | `A01–A06` | 代码契约、Node 22 进程生命周期、OpenAPI/TS 与黑盒 E2E 已实测通过 | 物理 `.dmg` / `.exe` 双击冷启与真机跑分：**未执行（待目标真机验证）**（跨 OS 打包由 `.github/workflows/desktop_packaging.yml` 在 `macos-14` / `windows-latest` / `ubuntu-latest` 执行） |
| **本地行情、多周期图表与异步算力** | `A07–A18` | 18 字段 `BarIdentity`、分区 `float64` Parquet + DuckDB、异步 `/api/jobs`、`Polars`/`E05` 热点、前端 `2,000/10,000` 根增量图表与回放锁已实测通过 | 真实多屏外接 4K 显示器热插拔视觉复检：**未执行（待目标真机验证）**（坐标钳位算法已由 Node 22 单测验证） |
| **量化策略有效性、12-Bar 记分卡与本地-云端同步** | `A19–A26` | 卖出流动性部分成交、双向止损优先与 `ambiguous_bars_count`、12-Bar 冻结记分卡、`ModelCard` 弱模型阻断、版本化 `/api/sync`（`409` 冲突 + 15 字段独立复验）已实测通过 | — |
| **云端 Worker、投递幂等、可观测性与 OMS 安全** | `A27–A33` | 持久化 `BackgroundJobRun` 租约、Resend 重试稳定 `Idempotency-Key` + 先查后重试、9 子系统 `subsystems_v2`、OTel `X-Request-Id/X-Trace-Id`、脱敏诊断导出、`UNKNOWN_OUTCOME` 冻结与 `ExecutionFill` 去重已实测通过 | 24×7 生产云端真实邮箱连续投递：取决于仓库 Secrets 配置（当前已诚实披露） |
| **迁移恢复、性能基准、供应链与跨端发布** | `A34–A48` | SQLite WAL 迁移备份/故障回滚/防篡改校验演练、`bench_baseline.py` Linux 实测、OpenAPI 3.1 零漂移（`185` ops / `190` schemas）、`requirements.lock`、CycloneDX SBOM + SHA-256、Hypothesis 属性测试、Vitest + Playwright Web 已实测通过 | 物理 Apple Silicon / Windows 11 基准对照：**未执行（待目标真机验证）** |

---

## 2. `A01–A48` 逐项验收追溯表

| 编号 | 核心验收场景 | 实现模块 | 对应自动化 / E2E 校验 | 当前状态 |
|---|---|---|---|---|
| **A01** | 桌面安装包免配置本地运行（无需用户自装 Python/Node/Docker） | `desktop/`, `backend/quantpilot_local.spec`, `scripts/build_python_sidecar.py`, `.github/workflows/desktop_packaging.yml` | `test_t1_f01_01..05`, `test_v45_m5_*` | Linux 打包契约与进程编排已通过；物理 macOS/Win 双击安装：**未执行（待目标真机验证）** |
| **A02** | OS 用户数据目录隔离（支持空格、中文、>200 字符路径，安装目录零写入） | `backend/config.py`, `backend/database.py`, `desktop/main/runtimeConfig.ts` | `test_t1_f02_*`, `test_t2_f02_*`, `test_t3_c07` | ✅ 自动化实测通过 |
| **A03** | 单实例锁与优雅退出零孤儿进程（退出前提示本地在跑任务且不影响云端） | `desktop/main/index.ts`, `desktop/main/lifecycle.ts`, `desktop/main/sidecarManager.ts` | `test_t1_f04_*`, `test_t2_f04_*`, `desktop_shell.node.mjs` | ✅ 自动化实测通过 |
| **A04** | 本机环回 `127.0.0.1` 绑定、随机 `LOCAL_SESSION_TOKEN`、`Origin` 拦截与 Electron 沙箱 | `backend/security/local_auth.py`, `desktop/preload/index.ts`, `desktop/main/securityPolicy.ts` | `test_t1_f03_*`, `test_t2_f03_*`, `test_v45_m1_*` | ✅ 自动化实测通过 |
| **A05** | `local_research` 与 `cloud` 运行域隔离（`local_owner` ≠ `admin`，禁触实盘与云端配置） | `backend/security/local_auth.py`, `backend/models/setting.py`, `frontend/src/app/api/qp/[...path]/route.ts` | `test_t1_f05_*`, `test_t2_f05_*`, `test_t3_c25` | ✅ 自动化实测通过 |
| **A06** | 离线缓存研究、版本化同步握手与 `HTTP 409` 左右草稿对比解决冲突 | `backend/sync/service.py`, `backend/api/sync.py`, `frontend/src/components/SyncConflictModal.tsx` | `test_t1_f17_*`, `test_t2_f17_*`, `test_t3_c03`, `test_t4_w04` | ✅ 自动化实测通过 |
| **A07** | 分区 `float64` Parquet + DuckDB 谓词下推热缓存瞬开与 `fetched_at_utc` 披露 | `backend/storage/local_market_store.py`, `backend/api/market.py`, `frontend/src/lib/queryClient.ts` | `test_t1_f07_02`, `test_t1_f10_*`, `test_t4_w02` | ✅ 自动化实测通过 |
| **A08** | 跨五市场高速切标（`NVDA→TSLA→0700.HK→600519.SH→BTC-USDT`）`AbortSignal` 取消防串台 | `frontend/src/lib/api.ts`, `frontend/src/lib/queryClient.ts` | `test_t1_f07_03..04`, `test_t2_f07_*`, `queryClient.test.ts` | ✅ 自动化实测通过 |
| **A09** | `1d / 4h(240m) / 1h(60m)` 多周期持久存储与因果联动十字准星 | `backend/data_gateway/gateway.py`, `backend/trend/service.py`, `frontend/src/app/trend/page.tsx` | `test_t1_f08_*`, `test_t1_f15_02`, `test_t3_c21` | ✅ 自动化实测通过 |
| **A10** | 2,000 根活动窗口 + 10,000 根历史拖曳懒加载与增量 `series.update()` | `frontend/src/components/CandlestickChart.tsx`, `ChanlunChart.tsx`, `frontend/src/lib/chartWindow.ts` | `test_t1_f15_01`, `test_t2_f15_03`, `chartWindowing.test.ts` | ✅ 自动化实测通过 |
| **A11** | 保留 9 路由 Glacier 四态主题、390px 移动端零横溢、虚拟滚动大表与 3 步新手引导 | `frontend/src/components/{Navbar,OnboardingGuide}.tsx`, `screener/page.tsx`, `strategy/page.tsx` | `test_t1_f14_*`, `test_t2_f14_*`, `workstation.e2e.ts` | ✅ 自动化实测通过 |
| **A12** | 18 字段 `BarIdentity` 防混拼（`422 BAR_IDENTITY_MISMATCH`）与未闭合 K 线隔离（`EC08`） | `backend/schemas/market.py`, `backend/storage/local_market_store.py`, `backend/api/backtest.py` | `test_t1_f08_*`, `test_t2_f08_*` | ✅ 自动化实测通过 |
| **A13** | 时点基本面（PIT `disclosed_at_utc`/`available_at_utc`）与 `null != 0` 数据诚实 | `backend/data_gateway/pit_fundamentals.py`, `backend/scoring/*` | `test_t1_f09_*`, `test_t2_f09_*`, `test_v45_m1_*` | ✅ 自动化实测通过 |
| **A14** | 跨市场交易日历（节假日/提前收盘/午休/7×24 加密）与历史 `v3.8` 29 项守卫不回归 | `backend/services/market_calendar.py`, `docs/V45_BASELINE_AND_BENCHMARKS.md` | `test_t1_f09_*`, `test_v44_fullsite_ux_reliability.py` | ✅ 自动化实测通过 |
| **A15** | 历史回放零未来泄漏 + 回放模式自动激活横幅并锁定实盘下单入口 | `backend/trend/service.py`, `frontend/src/app/trend/page.tsx`, `frontend/src/lib/syncConflict.ts` | `test_t1_f15_03..05`, `test_t3_c02`, `replayAndSync.test.ts` | ✅ 自动化实测通过 |
| **A16** | 实体级新闻相关性过滤与防假阳性（拦截无关简称误匹配） | `backend/intelligence/news_service.py` | `test_t1_f19_04`, `test_v44_fullsite_ux_reliability.py` | ✅ 自动化实测通过 |
| **A17** | 本地 CSV / Parquet 严格校验导入导出与 `USER_IMPORTED` 正式信号硬隔离 | `backend/storage/local_market_store.py`, `backend/api/market.py`, `DatasetImportExportCard.tsx` | `test_t1_f11_*`, `test_t2_f11_*` | ✅ 自动化实测通过 |
| **A18** | 本地异步研究任务队列（`/api/jobs`）、真实进度、协作取消零半成品提交与崩溃恢复 | `backend/jobs/runner.py`, `backend/api/jobs.py`, `frontend/src/components/AsyncJobsDrawer.tsx` | `test_t1_f12_*`, `test_t2_f12_*`, `test_v45_m2_*` | ✅ 自动化实测通过 |
| **A19** | 12 阶不可绕过验证、只增试验账本与密封保留集防重复拆封 | `backend/strategy_lab/verifier.py`, `backend/strategy_lab/registry.py` | `test_t1_f18_01`, `test_t2_f18_*`, `test_v41_*` | ✅ 自动化实测通过 |
| **A20** | 卖出端 `max_bar_volume_pct` 流动性部分成交与跨根延续结清 | `backend/backtest/execution_model.py`, `backend/backtest/engine.py` | `test_t1_f18_02`, `test_v45_m3_*` | ✅ 自动化实测通过 |
| **A21** | 同 K 线止损/止盈双触保守止损优先、`ambiguous_bars_count` 统计与跳空止损成交 | `backend/backtest/execution_model.py`, `backend/backtest/engine.py` | `test_t1_f18_03`, `test_v45_m3_*` | ✅ 自动化实测通过 |
| **A22** | 公开访客回测不污染正式 DSR `N` 与禁用跨市场错配策略 | `backend/api/backtest.py`, `backend/backtest/gate.py` | `test_t2_f18_*`, `test_v44_fullsite_ux_reliability.py` | ✅ 自动化实测通过 |
| **A23** | 同一冻结快照下本地研究与云端回测引擎逐笔等价校验 | `backend/sync/parity.py`, `backend/sync/service.py` | `test_t1_f18_04..05`, `test_v45_m3_*` | ✅ 自动化实测通过 |
| **A24** | 12-Bar 方向冻结记分卡（严格 12 根完整 K 线后评估、保留 `NEUTRAL`/未命中、双向跳图） | `backend/trend/direction_scorecard.py`, `backend/api/trend.py`, `DirectionScorecardPanel.tsx` | `test_t1_f16_*`, `test_t2_f16_*`, `test_t4_w03` | ✅ 自动化实测通过 |
| **A25** | 标准化 ML `ModelCard` 与 `WEAK_EDGE` / `FAILED_VALIDATION` 正式信号硬阻断 | `backend/ml/predictor_5y.py`, `backend/schemas/ml.py`, `frontend/src/app/predictions/page.tsx` | `test_t1_f19_*`, `test_t2_f19_*`, `test_t4_w08` | ✅ 自动化实测通过 |
| **A26** | 15 字段 `ExperimentManifest` 云端独立复验（忽略客户端自报指标与审批） | `backend/sync/service.py`, `backend/api/sync.py` | `test_t1_f17_04`, `test_t2_f17_*`, `test_t4_w05` | ✅ 自动化实测通过 |
| **A27** | 持久化 `BackgroundJobRun` 原子租约/心跳/超期接管与云端 Worker 诚实状态汇报 | `backend/worker.py`, `backend/models/monitor.py`, `.github/workflows/quant_worker.yml` | `test_t1_f20_*`, `test_v45_m4_*` | ✅ 自动化实测通过 |
| **A28** | 08:00 BJT 每日投研日报投递稳定 `Idempotency-Key` 重试与先查后重试对账（`HZ-07`） | `backend/services/report_delivery.py` | `test_t1_f20_02..03`, `test_t2_f20_*`, `test_t4_w10` | ✅ 自动化实测通过 |
| **A29** | 60 秒实时监控 `L1>L2>L3` 统一口径、episode 去重与过时行情阻断正式 `L2` | `backend/services/realtime_monitor.py` | `test_t1_f20_04..05`, `test_t2_f20_*`, `test_t3_c11` | ✅ 自动化实测通过 |
| **A30** | 统一 9 子系统 `subsystems_v2` 健康矩阵（不把公开受限误报为离线） | `backend/api/settings.py`, `frontend/src/app/settings/page.tsx`, `Navbar.tsx` | `test_t1_f21_01..02`, `test_t2_f21_*` | ✅ 自动化实测通过 |
| **A31** | 券商超时置 `UNKNOWN_OUTCOME` 冻结重发直到按 `client_order_id` 对账核实 | `backend/trading/execution_service.py`, `backend/api/trading.py` | `test_t1_f22_01..03`, `test_t2_f22_*`, `test_t4_w11` | ✅ 自动化实测通过 |
| **A32** | 撤单-成交竞态（`CANCEL_PENDING` / `ALREADY_FILLED`）、`ExecutionFill` `venue_fill_id` 去重与单调部分成交 | `backend/trading/execution_service.py`, `backend/models/trading.py` | `test_t1_f22_04`, `test_t3_c24`, `test_v45_m4_*` | ✅ 自动化实测通过 |
| **A33** | 单执行器 DB 租约（`ExecutorLease`）、Kill-Switch 审计与零实盘纸面混沌压测 | `backend/trading/execution_service.py`, `backend/tests/test_v45_m4_worker_otel_oms_chaos.py` | `test_t1_f22_05`, `test_t2_f22_*`, `test_v45_m4_*` | ✅ 自动化实测通过 |
| **A34** | SQLite WAL 迁移前热备、故障自动回滚与防篡改 `.sha256` 恢复演练 | `backend/database.py`, `scripts/verify_migration_backup.py` | `test_t1_f23_04`, `test_t2_f04_02`, `test_t3_c07` | ✅ 自动化实测通过 |
| **A35** | 多屏坐标钳位恢复与副屏独立图表窗口 IPC 契约 | `desktop/main/windowState.ts`, `desktop/main/index.ts`, `desktop/preload/index.ts` | `test_t1_f14_05`, `desktop_shell.node.mjs` | 坐标算法与 IPC 契约已通过；物理多屏真机：**未执行（待目标真机验证）** |
| **A36** | 未签名桌面构建强制标注 `INTERNAL_TEST_BUILD`（内部测试包）且禁用自动更新 | `desktop/build/build-metadata.json`, `desktop/build/electron-builder.yml`, `desktop/main/runtimeConfig.ts` | `test_t1_f01_05`, `test_t2_f01_05`, `test_t1_f23_01` | ✅ 自动化实测通过 |
| **A37** | 可复现离线性能基线（`scripts/bench_baseline.py`，`network_calls == 0`） | `scripts/bench_baseline.py`, `docs/V45_BASELINE_AND_BENCHMARKS.md` | `test_t1_f13_*`, `test_t2_f13_*` | Linux 实测已完成；Apple Silicon & Win11 真机：**未执行（待目标真机验证）** |
| **A38** | 缠论 3S 止损方向与多周期共振联动及图例回放一致 | `backend/trend/chanlun.py`, `frontend/src/components/ChanlunChart.tsx` | `test_t1_f15_04`, `test_t3_c21`, `test_v44_*` | ✅ 自动化实测通过 |
| **A39** | OpenAPI 3.1 权威 Schema → 生成 TypeScript 客户端零漂移门禁 | `scripts/{export_openapi,generate_ts_client,check_openapi_sync}.py`, `openapi/openapi.json` | `test_t1_f06_*`, `test_t2_f06_*`, `test_t3_c13` | ✅ 自动化实测通过（`185` ops / `190` schemas） |
| **A40** | 复合 Query 缓存键与隔离策略参数/复权口径 | `frontend/src/lib/queryClient.ts`, `backend/data_gateway/cache.py` | `test_t1_f07_01`, `test_t1_f07_05`, `test_t3_c14` | ✅ 自动化实测通过 |
| **A41** | Parquet 原子 `.tmp` 替换、崩溃孤立临时文件清理与并发 SQLite WAL 读不锁库 | `backend/storage/local_market_store.py`, `backend/database.py` | `test_t1_f10_*`, `test_t2_f04_01`, `test_t2_f04_03`, `test_t2_f10_*` | ✅ 自动化实测通过 |
| **A42** | `Polars LazyFrame` 截面因子引擎（30/300/1000 标的）与 Pandas 基线 `<=1e-9` 等价 | `backend/strategy_lab/factors.py` | `test_t1_f13_02`, `test_v45_m2_*` | ✅ 自动化实测通过（12 因子 `max_diff = 0.0`） |
| **A43** | 回测网格/WFO 加速与基线逐笔成交 100% 等价及 `>=20%` P95 提速门禁 | `backend/backtest/{engine,validator,robustness}.py` | `test_t1_f13_03`, `test_v45_m2_*` | ✅ 自动化实测通过 |
| **A44** | 异步任务队列取消/失败/重启恢复不破坏同步 `/api/backtest/run` 兼容 | `backend/jobs/runner.py`, `backend/api/jobs.py` | `test_t1_f12_05`, `test_t2_f12_*`, `test_t4_w06` | ✅ 自动化实测通过 |
| **A45** | 无共享库时 `quant_worker.yml` 仅干跑并诚实汇总至 `$GITHUB_STEP_SUMMARY` | `.github/workflows/quant_worker.yml` | `test_t1_f20_05`, `test_v45_m4_*` | ✅ 自动化实测通过 |
| **A46** | 全链路 `X-Request-Id` / `X-Trace-Id`、7 域有界指标与严格脱敏诊断包导出 | `backend/observability/telemetry.py`, `backend/api/settings.py` | `test_t1_f21_03..05`, `test_t2_f21_*`, `test_t4_w12` | ✅ 自动化实测通过 |
| **A47** | 锁定 `backend/requirements.lock`、Hypothesis 属性测试、Vitest 与 Playwright CI 门禁 | `backend/requirements.lock`, `test_v45_hypothesis_properties.py`, `.github/workflows/ci.yml` | `test_t1_f23_02..03`, `test_t2_f23_01`, `test_t2_f23_04`, `test_t4_w13` | ✅ 自动化实测通过 |
| **A48** | CycloneDX SBOM + SHA-256 校验清单与跨 OS（macOS ARM64 / Win x64 / Linux）打包流水线 | `scripts/generate_sbom.py`, `.github/workflows/desktop_packaging.yml` | `test_t1_f23_01`, `test_t1_f23_03`, `test_t2_f23_02`, `test_t3_c23` | 流水线配置与 SBOM 已实测通过；物理真机安装包验签：**未执行（待目标真机验证）** |
