# QuantPilot AI `v4.5.0` 开发进度总结与 AI 交接手册（Handoff Dossier）

> **交接日期（UTC）**：`2026-11-28`  
> **适用对象**：接手继续开发 QuantPilot AI `v4.5.0`（桌面端本地量化工作站 + 云端量化服务，依据《开发实施手册 v1.1》）的开发者或其他 AI 编程助手  
> **权威基线与分支拓扑**：
> - `origin/main`：`4e51a9d`（`PR #36`，`v4.3` 收口基线）
> - `feat/v44-fullsite-ux-reliability-and-m4`：`efb445d`（**`v4.4.0`**，**PR #37 已开启且 GitHub Actions CI `3/3` 全绿**，等待仓库所有者确认合并，**切勿未经授权擅自合并**）
> - `feat/v45-desktop-local-and-cloud-workstation`（**当前活跃开发分支**，直接从 `efb445d` 切出，100% 保留 `v4.4.0` 全站体验升级与 M4 实盘/链上风控，**严禁回退至 `4e51a9d`**）

---

## 1. 全局开发进度总览

### 1.1 已完成版本（`v3.3.0 → v4.4.0`）

- **`v3.3.0 → v4.3.0`**（`PR #1–#36`）：已全部合入 `main`。
- **`v4.4.0`**（`PR #37`，分支 `feat/v44-fullsite-ux-reliability-and-m4` @ `efb445d`）：
  - 完成全站 29 项体验与数据可靠性升级（`P0-01..P3-02`）及量化策略有效性第四里程碑 **M4**（分策略实盘独立授权 `StrategyApproval`、单调 `PARTIALLY_FILLED` OMS 对账与 `StrategyPosition` 跨策略持仓隔离、`(chain, contract_address)` 复合主键链上资产库与 `1.0x` 无杠杆现货 DEX 六维交易前风控 `UNSIGNED_INTENT_ONLY`）。
  - GitHub Actions CI（Zero-Secret Scan + Backend Pytest + Frontend Typecheck & Build）**`3/3` 全绿**，处于 `MERGEABLE` 待合并状态。

### 1.2 `v4.5.0` 里程碑进度矩阵（分支 `feat/v45-desktop-local-and-cloud-workstation`）

《开发实施手册 v1.1》共定义 14 章、30 个工作包（`B01–E08`）、23 项核心特性（`F01–F23`）与 48 个验收场景（`A01–A48`），划分为 `M1–M7` + 独立黑盒 `E2E` 轨道：

| 轨道 / 里程碑 | 覆盖工作包与特性 | 当前状态 | 关键证据与未完结项 |
|---|---|---|---|
| **M1**：运行时安全隔离、基准测试与 OpenAPI 契约权威 | `B01, B02, D02-backend, D06, E01, E02-foundation`（`F02, F03, F05, F06, F09, F13`） | **✅ 已完成并提交**（`eb558e2` → `0ffc952`，5 路独立复核全票 `PASS`） | `local_research` vs `cloud` 隔离、OS `QUANTPILOT_USER_DATA_DIR`（支持空格/中文/`>200` 字符）、`127.0.0.1` + `X-QuantPilot-Local-Token` + `Origin` 校验、`local_owner` 禁触实盘与云端配置、PIT `disclosed_at_utc`/`available_at_utc`、SQLite WAL 迁移前备份恢复、OpenAPI 3.1 零漂移代码生成、`docs/V45_BASELINE_AND_BENCHMARKS.md` |
| **E2E 验收轨**：黑盒端到端验收测试集 | 全量 `F01–F23`、`A01–A48`、`B01–E08` | **✅ 已完成并提交**（`backend/tests/e2e_v45/`，5 路独立复核全票 `PASS`） | 共 **`269` 个独立顶层 `def test_*`**（Tier 1 `115` + Tier 2 `115` + Tier 3 `25` + Tier 4 `14`，零跳过、零内部白盒导入/mock）。用于 `M7` 终检与各里程碑按 `-k` 抽测；**`M2–M6` 常规回归请加 `--ignore=backend/tests/e2e_v45`** |
| **M2**：本地分析存储（`BarIdentity` / Parquet / DuckDB）、异步任务与算力热点 | `D03, D04-backend, D05, E03, E04, E05`（`F04, F08, F10, F11, F12, F13`） | **🟡 代码与单元测试已落地并推送（待收尾验证）** | 已完成 18 字段 `BarIdentity`、`4h/240m`、`backend/storage/local_market_store.py`（`float64` 分区 Parquet + SQLite WAL 清单 + DuckDB 参数化下推）、CSV/Parquet 导入导出（`USER_IMPORTED` 隔离）、`backend/jobs/` + `/api/jobs/*` 异步队列与取消/重启恢复、`Polars LazyFrame` 12 因子 `max_diff=0.0`、`E05` 回测等价加速、OpenAPI 三模式零漂移（`173` ops / `164` schemas）、前端 `tsc --noEmit` 与 `next build`（`17/17` 路由）全通、`bench_baseline.py --mode quick` 实测提速显著（`factor_pool_1000` `416ms`、`grid_backtest` `373ms`、`single_backtest` `36ms`，`network_calls=0`）。**接手第一步需完成**：① 独占跑 `bench_baseline.py --mode full` 并将 `E03/E04/E05` 前后实测对比与 `>=20%` P95 留存裁决追加至 `docs/V45_BASELINE_AND_BENCHMARKS.md`；② 跑 M2 对应 `e2e_v45` 切片并补做独立复核 |
| **M3**：本地-云端版本化同步、12-Bar 方向记分卡与量化治理等价 | `S01–S03, Q01–Q04`（`F16, F17, F18, F19`） | **⬜ 待开发** | 见 §3.2 详细清单 |
| **M4**：云端 Worker 持久化租约、投递幂等、9 子系统健康/OTel 与 OMS 混沌安全 | `B03, E06, E07, T01, T02`（`F20, F21, F22`） | **⬜ 待开发** | 见 §3.3 详细清单 |
| **M5**：桌面端 Electron 壳、PyInstaller Python Sidecar 与跨系统打包 CI | `D01, D02-desktop, R01-packaging`（`F01–F04, F14, F23`） | **⬜ 待开发** | 见 §3.4 详细清单 |
| **M6**：前端统一 Query 缓存层、`2,000` 根增量 MTF 图表、同步/任务/记分卡 UI 与前端测试 | `B04, D04, D06, E02-frontend`（`F06, F07, F11, F12, F14–F17, F19, F21, F23`） | **⬜ 待开发** | 见 §3.5 详细清单 |
| **M7**：供应链锁文件/SBOM、迁移恢复演练、E2E Tiers 1–5 全绿与 `A01–A48` 验收矩阵 | `E08, R01–R03`（`F23` + 全量收口） | **⬜ 待开发** | 见 §3.6 详细清单 |

---

## 2. 已落地核心资产清单（可直接复用）

### 2.1 M1 已验证核心模块（`eb558e2` → `0ffc952`）

- **运行时与用户目录隔离**：
  - `backend/config.py`：`RUNTIME_MODE`（`development | local_research | cloud`，自动归一 `local-research`）、`QUANTPILOT_USER_DATA_DIR`（别名 `QP_DATA_DIR`）、`LOCAL_SESSION_TOKEN`（`>=32` 字符）、`local_research` 强制 `ENABLE_SCHEDULER=false`。
  - `backend/database.py`：`rebind_database_engine()`（自动重绑 `sys.modules` 中模块级 `engine` 引用并重置 ready flag，且对尚不存在的 SQLite 文件保持惰性零落盘）、`backup_sqlite_before_migration()`（WAL 在线热备 + `PRAGMA integrity_check` + `.sha256`）、`restore_sqlite_backup()`、`run_sqlite_migration_with_backup()`。
- **本机环回鉴权与作用域隔离**：
  - `backend/security/local_auth.py` & `backend/security/service_auth.py`：环回 `Origin` 校验（`403 ORIGIN_FORBIDDEN`）、常量时间 `X-QuantPilot-Local-Token`（`401 LOCAL_SESSION_UNAUTHORIZED`）、`local_owner` 禁触云端管理与实盘路由（`403 LOCAL_ADMIN_FORBIDDEN`）、`CLOUD_AUTHORITATIVE` 配置写拦截（`403 CLOUD_SCOPE_REQUIRED`）。
  - `frontend/src/app/api/qp/[...path]/route.ts`：已放行 `jobs` / `sync` 前缀、校验 `Origin`、剥离伪造 `X-QuantPilot-*` 请求头、提供 `/api/qp/session` 完整契约字段。
  - `backend/models/setting.py` & `backend/api/settings.py`：`AppSetting.scope`（`LOCAL_AUTHORITATIVE | CLOUD_AUTHORITATIVE | SYNCABLE`）与 `GET /api/settings`、`PUT /api/settings/{key}`。
- **时点基本面（PIT）与数据诚实度**：
  - `backend/data_gateway/pit_fundamentals.py`：`disclosed_at_utc` / `available_at_utc` 严格 `as_of_utc` 过滤（`400 INVALID_PARAMETER` / `404`），严格区分 `null` 与 `0.0`，杜绝回溯时漏入实时报价 `pe_ratio`/`pb_ratio`/`market_cap`。
- **OpenAPI 3.1 权威契约与基准**：
  - `backend/schemas/`（19 个模块，基于 `FlexibleSchema` 支持 `extra="allow"` + NumPy 标量递归清洗）、`openapi/openapi.json`、`frontend/src/lib/generated/openapi.ts`。
  - `scripts/export_openapi.py`、`scripts/generate_ts_client.py`、`scripts/check_openapi_sync.py`、`scripts/bench_baseline.py`。
  - `docs/V45_BASELINE_AND_BENCHMARKS.md`（含 Linux 实测 `E01` 基线、历史 `v3.8` 29 项复核矩阵、以及 GitHub Actions `quant_worker.yml` 当前 `0` Secrets 的诚实披露）。

### 2.2 M2 已落地核心模块（本次一并推送）

- **18 字段 `BarIdentity` 与多周期 `4h`（`240m`）**：
  - `backend/schemas/market.py`、`backend/data_gateway/{symbols,cache,providers,gateway}.py`、`backend/trend/{service,planner}.py`、`backend/api/market.py`。
  - 保持 `GET /api/market/bars/{symbol}` 裸数组向后兼容；对混拼不一致 `(source_id, adjustment, quote_currency)` 强制返回 `HTTP 422 {"code": "BAR_IDENTITY_MISMATCH"}`；缓存键升级为复合键并支持 `1d / 1h(60m) / 4h(240m) / 1wk / 1mo` 与 `closed` 闭合标记防前视。
- **分区 `float64` Parquet + SQLite WAL 清单 + DuckDB 参数化下推**：
  - `backend/models/market_manifest.py`（`ParquetSnapshotManifest`）与 `backend/storage/local_market_store.py`（单写者锁 + `.tmp` 原子重命名 + 不可变历史快照版本 `dataset_version` / `snapshot_sha256` + DuckDB `read_parquet(?)` 列/时间谓词下推 + 崩溃残留 `.tmp` 清理）。
  - 端到端接口：`GET /api/market/snapshots/{symbol}`、`POST /api/market/datasets/import`（支持 `multipart/form-data` 与 JSON，严格 Schema/OHLCV/时区校验，错误返回 `422 INVALID_DATASET_SCHEMA`，强制标记 `source_id="USER_IMPORTED"`, `allow_formal_signals=False`）、`GET /api/market/datasets/export?format=csv|parquet`。
  - **严格保留 `backend/storage/parquet_lake.py` 未改动**（不破坏既有 R2 云端 `float32` 湖）。
- **本地异步研究任务队列（`/api/jobs`）**：
  - `backend/models/local_job.py`（`LocalResearchJob`）、`backend/schemas/jobs.py`、`backend/jobs/runner.py`（有界 `<=2` Worker 线程池、冻结输入 `frozen_input_sha256`、规范输出 `result_sha256`、原子 SQL CAS 协作取消确保取消任务绝不落盘半成品结果、启动/重绑 `recover_interrupted_local_jobs()` 将遗留 `RUNNING/QUEUED` 标为 `FAILED (INTERRUPTED_BY_RESTART)` 且对未建库的 SQLite 文件保持惰性零创建）、`backend/api/jobs.py`。
- **算力热点与等价加速（`E04` / `E05`）**：
  - `backend/strategy_lab/factors.py`：`Polars LazyFrame` 截面因子引擎（12 项因子对 Pandas 基线 `max_diff = 0.0`，保留 `engine="pandas"` 回退）。
  - `backend/backtest/{engine,metrics,robustness,strategies,validator}.py` & `backend/api/backtest.py`：预计算指标复用与有界加速（严格逐笔交易等价），新增依赖 `polars` 与 `python-multipart` 已同步至 `backend/requirements.txt` 与 `backend/pyproject.toml`。
  - `backend/tests/test_v45_m2_storage_jobs_hotspots.py`（5 项核心集成测试全通）及同步更新的 `openapi/openapi.json` / `frontend/src/lib/generated/openapi.ts`（`173` ops / `164` schemas，`0` drift）。

### 2.3 黑盒 E2E 测试集（`backend/tests/e2e_v45/`）

- `backend/tests/e2e_v45/conftest.py`（3,541 行多域隔离夹具与全离线 Provider Harness，含 11 只美股行业 ETF、Node 22 BFF / Electron preload 检查工具与 CLI 子进程运行器）
- `backend/tests/e2e_v45/test_v45_tier1_features.py`（`115` 项：`F01–F23` 每特性 5 项正常路径）
- `backend/tests/e2e_v45/test_v45_tier2_boundaries.py`（`115` 项：`F01–F23` 每特性 5 项边界/负例/故障注入）
- `backend/tests/e2e_v45/test_v45_tier3_combinations.py`（`25` 项：跨模块组合交互）
- `backend/tests/e2e_v45/test_v45_tier4_workloads.py`（`14` 项：端到端完整工作流，覆盖 `A01–A48`）

---

## 3. 后续接续开发路线图（`M2 收尾 → M7`）

### 3.1 第一步：完成 M2 收尾与基准归档
1. 独占运行 `backend/.venv/bin/python scripts/bench_baseline.py --mode full --json-out /tmp/qp_m2_bench_full.json`（确认 `network_calls == 0`），将 `E03`（Parquet+DuckDB vs SQLite）、`E04`（Polars vs Pandas `30/300/1000` 标的）、`E05`（`grid_backtest` / `single_backtest`）前后实测 `P50/P75/P95`、峰值 `RSS` 与 `>=20%` P95 晋级/保留裁决追加至 `docs/V45_BASELINE_AND_BENCHMARKS.md`（当前 `--mode quick` 已实测：`cached_bars_2000` P95 `89.89ms`、`factor_pool_30/300/1000` P50 `48.29/152.01/416.44ms`、`single_backtest` P50 `36.00ms`、`grid_backtest` P50 `373.15ms`）。
2. 运行 M2 对应黑盒 E2E 切片与历史 `backend/tests/e2e` 回归，补齐可能遗留的边缘契约并做独立复核：
   ```bash
   backend/.venv/bin/python -m pytest backend/tests/e2e_v45 -k "f08 or f10 or f11 or f12 or f13 or c03 or c06 or c07 or c14 or c15 or w02 or w04 or w06 or w07" -v
   ```

### 3.2 M3：本地-云端版本化同步、12-Bar 方向记分卡与量化治理等价（`S01–S03`, `Q01–Q04`）
- **专属写入目录**：`backend/sync/*`、`backend/models/sync.py`、`backend/api/sync.py`、`backend/trend/direction_scorecard.py`、`backend/models/direction_scorecard.py`、`backend/api/trend.py`（`/scorecard/*`）、`backend/backtest/execution_model.py`（卖出 `max_bar_volume_pct` 部分成交、同 K 线止损优先保守判定 + `ambiguous_bars_count` + 跳空成交）、`backend/ml/predictor_5y.py`（标准化 `ModelCard` 与弱模型禁止产出正式信号）、`backend/tests/test_v45_m3_*.py`。
- **关键契约**：见 §4 Contract 4（`/api/sync/{handshake,pull,push,experiments/submit}`、`HTTP 409 SYNC_VERSION_CONFLICT`、`HTTP 403 FORMAL_OBJECT_SYNC_FORBIDDEN`、15 字段 `ExperimentManifest` 云端独立复验、`/api/trend/scorecard/*` 严格 12 根完整 K 线后评估）。
- 完成后需重跑 `export_openapi.py` + `generate_ts_client.py` + `check_openapi_sync.py`。

### 3.3 M4：云端 Worker 持久化租约、投递幂等、9 子系统健康/OTel 与 OMS 混沌安全（`B03, E06, E07, T01, T02`）
- **专属写入目录**：`backend/worker.py`、`backend/models/monitor.py`（`BackgroundJobRun` 原子租约/心跳/接管）、`backend/services/report_delivery.py`（修复重试稳定 `idempotency_key` 与先查后重试对账）、`backend/services/realtime_monitor.py`、`backend/observability/*`（`opentelemetry-sdk` JSON 日志、全链路 `X-Request-Id`/`X-Trace-Id` 关联与 7 域指标）、`backend/api/settings.py`（9 键 `subsystems_v2` 与脱敏 `/api/settings/diagnostics/export`）、`backend/trading/execution_service.py` & `backend/models/trading.py`（原子确认 CAS、超时置 `UNKNOWN_OUTCOME` 冻结重发、`CANCEL_PENDING` 竞态处理、`ExecutionFill` 按 `venue_fill_id` 去重、单执行器 DB 租约、纸面混沌故障注入测试）、`.github/workflows/quant_worker.yml`、`backend/tests/test_v45_m4_*.py`。
- **关键契约**：见 §4 Contract 5；严格保持信号级别定义 **`L1 = 高危风控/退出（rank 3） > L2 = 已确认待复核机会（rank 2） > L3 = 观察提醒（rank 1）`**。

### 3.4 M5：桌面端 Electron 壳、PyInstaller Python Sidecar 与跨系统打包 CI（`D01, D02-desktop, R01-packaging`）
- **专属写入目录**：`desktop/**`（`package.json`, `tsconfig.json`, `main/*`, `preload/*`, `build/*`, `scripts/*`, `tests/*`）、`scripts/build_python_sidecar.py`、`backend/quantpilot_local.spec`、`.github/workflows/desktop_packaging.yml`（`macos-14` ARM64 + `windows-latest` x64 + `ubuntu-latest`）、`backend/tests/test_v45_m5_*.py`。
- **硬安全要求**：`nodeIntegration: false`、`contextIsolation: true`、`sandbox: true`、白名单 `contextBridge`（见 §4 Contract 6）、单实例锁、随机可用 `127.0.0.1` 端口（严禁 `0.0.0.0`）、启动签发随机 `LOCAL_SESSION_TOKEN`、Next.js standalone 打包拷贝 `public` + `.next/static` 并以 `ELECTRON_RUN_AS_NODE=1` 拉起、优雅退出零孤儿进程、OS `safeStorage` 存云端可选令牌、未签名构建显式标注 `build_channel: "INTERNAL_TEST_BUILD"` 且 `auto_update_enabled: false`。

### 3.5 M6：前端统一 Query 缓存层、增量 MTF 图表与全站工作站 UX（`B04, D04, D06, E02-frontend`）
- **专属写入目录**：`frontend/**`（`@tanstack/react-query`、`@tanstack/react-virtual`、`vitest`、`playwright`、`src/lib/queryClient.ts`、`src/lib/generated/*`、`src/lib/api.ts`、`src/components/*`、`src/app/*`、`src/__tests__/*`、`e2e/*`）、`.github/workflows/ci.yml`（补充 OpenAPI 同步 + Vitest + Playwright 检查）。
- **核心交付**：基于 OpenAPI 生成客户端的统一 Query 缓存（复合键 + `AbortSignal` 取消 + 切标身份防串台）、`CandlestickChart`/`ChanlunChart` 增量 `series.update()` + `2,000` 根活动窗口（`10,000` 根拖曳懒加载）+ `1d/4h/1h` 因果联动十字准星 + 回放态实盘锁、12-Bar 方向记分卡及双向跳图、异步任务抽屉、同步 `409` 左右对比解决冲突 UI、`Local Research / Cloud Connected / Offline Snapshot` 顶栏状态与可跳过 3 步引导、虚拟滚动大表、CSV/Parquet 导入导出与脱敏诊断包导出设置面板。

### 3.6 M7：供应链加固、迁移恢复演练、E2E Tiers 1–5 全绿与 `A01–A48` 验收矩阵（`E08, R01–R03`）
- **专属写入目录**：`backend/requirements.lock`、`scripts/generate_sbom.py`、`scripts/verify_migration_backup.py`、`backend/tests/test_v45_hypothesis_properties.py`、`backend/tests/e2e_v45/test_v45_tier5_adversarial.py`、`docs/V45_ACCEPTANCE_MATRIX_A01_A48.md`。
- **收口门禁**：
  1. 既有全量后端单元测试 + `backend/tests/e2e`（188 项 `v4.4`）+ `backend/tests/e2e_v45`（`269` 项 Tiers 1–4 + Tier 5 对抗测试）**100% 全绿**；
  2. `python3 scripts/security_scan.py` = `0` 问题、`scripts/check_openapi_sync.py` = `0` 漂移；
  3. 前端 `npx tsc --noEmit`、`npm run build`、Vitest、Playwright Web & `_electron.launch()` 通过；
  4. GitHub Actions `ci.yml` 与 `desktop_packaging.yml`（`macos-14` ARM64 + `windows-latest` x64 + `ubuntu-latest`）实跑通过；物理真机未测项继续诚实标注「未执行（待目标真机验证）」。

---

## 4. 六大权威接口契约（须与 `backend/tests/e2e_v45/` 100% 对齐）

1. **Contract 1 — `core-runtime-auth`（M1 已实现 / M5·M6 对接）**：
   - `RUNTIME_MODE=local_research`：`ENABLE_SCHEDULER=false`；缺失/错误/短于 32 位/含空白填充的 `X-QuantPilot-Local-Token` 返回 `401 {"detail": "LOCAL_SESSION_UNAUTHORIZED", "code": "LOCAL_SESSION_UNAUTHORIZED"}`；非 `http://127.0.0.1(:port)` / `http://localhost(:port)` 的 `Origin` 返回 `403 {"detail": "ORIGIN_FORBIDDEN", "code": "ORIGIN_FORBIDDEN"}`；角色固定 `local_owner`（非 `admin`），越权路由返回 `403 LOCAL_ADMIN_FORBIDDEN`；写 `CLOUD_AUTHORITATIVE` 配置返回 `403 CLOUD_SCOPE_REQUIRED`。
   - `GET /api/qp/session` 返回 `{ authenticated, role, access_tier, runtime_mode, can_mutate, can_mutate_local_research, can_execute_live }`。
2. **Contract 2 — `openapi-contracts`（M1 已实现 / M2–M6 维护）**：
   - `scripts/export_openapi.py --out openapi/openapi.json` → `scripts/generate_ts_client.py --openapi openapi/openapi.json --out frontend/src/lib/generated/openapi.ts` → `scripts/check_openapi_sync.py`（退出码 `0`）。
   - `scripts/bench_baseline.py --mode quick|full --json-out <file>` 输出 `p50_ms`, `p75_ms`, `p95_ms`, `rss_mb` 且 `network_calls == 0`。
3. **Contract 3 — `local-storage-and-jobs`（M2 已实现 / M3·M6 对接）**：
   - 18 字段 `BarIdentity`：`instrument_id, market, symbol, venue, quote_currency, asset_type, interval, source_id, adjustment, exchange_timezone, session_date, bar_start_utc, bar_end_utc, available_at_utc, fetched_at_utc, closed, quality, dataset_version` + `float64` OHLCV。
   - `GET /api/market/bars/{symbol}` 保持裸 `List[BarItem]`；`GET /api/market/snapshots/{symbol}` 返回带 `snapshot_sha256`、`dataset_version`、`cache_hit` 的快照；混拼不兼容身份返回 `422 BAR_IDENTITY_MISMATCH`。
   - `POST /api/market/datasets/import` & `GET /api/market/datasets/export`：导入强制 `source_id="USER_IMPORTED"`、`allow_formal_signals=False`，格式错误返回 `422 INVALID_DATASET_SCHEMA`。
   - `POST /api/jobs`（`202`）、`GET /api/jobs`、`GET /api/jobs/{job_id}`、`POST /api/jobs/{job_id}/cancel`（`200`，绝不落盘部分结果）。
4. **Contract 4 — `sync-and-scorecard`（M3 待实现 / M6 对接）**：
   - `POST /api/sync/handshake`、`GET /api/sync/pull?cursor=...&types=...`、`POST /api/sync/push`（`operation_id` 幂等；版本冲突 `409 SYNC_VERSION_CONFLICT` 同时返回 `local_draft` + `cloud_draft` + `cloud_version`；覆盖正式对象 `403 FORMAL_OBJECT_SYNC_FORBIDDEN`）、`POST /api/sync/experiments/submit`（15 字段 `ExperimentManifest`，忽略客户端自报指标，云端独立复验返回 `REVERIFIED_MATCH | REVERIFIED_DRIFT | REJECTED_UNREPRODUCIBLE`）。
   - `POST /api/trend/scorecard/freeze`、`POST /api/trend/scorecard/evaluate`、`GET /api/trend/scorecard`（`eval_horizon_bars = 12`，状态 `PENDING | MATURED | INSUFFICIENT_DATA | NON_TRADING | INVALIDATED`，保留 `NEUTRAL` 与未命中，附 `replay_cutoff_utc` 跳图字段）。
5. **Contract 5 — `cloud-worker-observability-oms`（M4 待实现 / M6 对接）**：
   - `GET /api/settings/health` 含 9 键 `subsystems_v2`：`auth, local_engine, data_feeds, cloud_api, background_scan, daily_report_scheduler, notification_channels, broker_execution, database`。
   - 所有响应携带 `X-Request-Id` 与 `X-Trace-Id`；`GET /api/settings/diagnostics/export` 输出脱敏 JSON（零密钥/Token/Cookie/堆栈）。
   - OMS：券商超时置 `UNKNOWN_OUTCOME` 冻结重发直到 `reconcile` 按 `client_order_id` 查证；撤单竞态走 `CANCEL_PENDING`/`CANCEL_FAILED`；`ExecutionFill` 按 `venue_fill_id` 去重。
6. **Contract 6 — `desktop-electron`（M5 待实现 / M6 对接）**：
   - `window.quantpilotDesktop` 仅暴露白名单方法：`getRuntimeInfo()`, `getWindowState()`, `openSecondaryChartWindow(symbol, interval)`, `exportDiagnosticsFile()`, `selectDatasetFile()`, `saveExportFile(payload)`, `cloudTokenStore.{getStatus, setToken, clearToken}`。
   - 未签名安装包：`build_channel: "INTERNAL_TEST_BUILD"`、`auto_update_enabled: false`。

---

## 5. 不可妥协的架构红线与高危陷阱

1. **绝不回退 `v4.4.0`**：始终基于 `feat/v45-desktop-local-and-cloud-workstation`（源自 `efb445d`）增量演进，保留全部 29 项全站体验修复与 M4 实盘/链上安全门禁。
2. **绝不修改既有云端 R2 湖与现有基线测试**：`backend/storage/parquet_lake.py`、`scripts/security_scan.py` 及既有 `v3.x–v4.4` 测试与 `backend/tests/e2e_v45/` 规格断言不可被削弱、跳过或删除。
3. **统一信号等级口径**：全系统统一 **`L1 = 高危风控/退出（rank 3） > L2 = 已确认待复核机会（rank 2） > L3 = 观察提醒（rank 1）`**。
4. **数据与硬件诚实原则**：严禁伪造物理 macOS（M1/M4）或 Windows 11 真机跑分；未执行真机项必须明示「未执行（待目标真机验证）」；禁止把 `null` 写成 `0`；禁止未验证模型或 `USER_IMPORTED` 数据产生正式可执行交易信号。
5. **零密钥与路径卫生**：提交前必跑 `python3 scripts/security_scan.py`（禁止出现真实 API Key、Webhook 或未用 `<user>` 占位的本地路径）；严禁暂存或提交 `.agents/` 与 `backend/.env`；严禁开启真实资金自动下单或擅自合并 PR #37。
6. **OpenAPI 同步**：凡新增/变更 FastAPI 路由，必须加 `FlexibleSchema` `response_model` + `response_model_exclude_unset=True` 并重新生成 `openapi/openapi.json` 与 `frontend/src/lib/generated/openapi.ts`，保证 `check_openapi_sync.py` 退出码 `0`。

---

## 6. 接手后快速验证命令清单

```bash
# 1. 安全与路径扫描（0 问题）
python3 scripts/security_scan.py

# 2. OpenAPI 3.1 与 TypeScript 客户端零漂移校验（支持 dev / prod / local_research）
backend/.venv/bin/python scripts/check_openapi_sync.py

# 3. 中间里程碑（M2–M6）后端全量单元与回归测试（排除尚未全部实现的 e2e_v45）
DATABASE_URL=sqlite:////tmp/qp_v45_reg.sqlite3 \
  backend/.venv/bin/python -m pytest backend/tests --ignore=backend/tests/e2e_v45 -W ignore -q \
  && rm -f /tmp/qp_v45_reg.sqlite3*

# 4. 按特性运行冻结黑盒 E2E 验收切片（例如 M2 相关特性）
backend/.venv/bin/python -m pytest backend/tests/e2e_v45 \
  -k "f08 or f10 or f11 or f12 or f13" -v

# 5. 终检（M7）运行全部 269 项黑盒 E2E 验收测试
backend/.venv/bin/python -m pytest backend/tests/e2e_v45 -v

# 6. 可复现性能基准（quick / full）
backend/.venv/bin/python scripts/bench_baseline.py --mode quick --json-out /tmp/qp_bench.json

# 7. 前端类型检查与生产构建
cd frontend && npx tsc --noEmit && npm run build
```
