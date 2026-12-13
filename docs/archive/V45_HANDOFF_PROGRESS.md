# QuantPilot AI `v4.5.0` 开发进度总结与 AI 交接手册（Handoff Dossier）

> **更新日期（UTC）**：`2026-11-28`  
> **适用对象**：后续维护、扩展或接手开发 QuantPilot AI 的工程师及其他 AI 编程助手  
> **分支与版本状态**：
> - `v4.4.0`（`PR #37`，`efb445d`）：**已合并至 `main`（`cbc0ed8`）**
> - `v4.5.0`（分支 `feat/v45-desktop-local-and-cloud-workstation`）：**`M1–M7` 全部里程碑已完成实现与联调**，准备通过 PR + GitHub Actions CI 全绿后合入 `main`

---

## 1. 全局开发进度总览

### 1.1 已合入主干版本（`v3.3.0 → v4.4.0`）

- **`v3.3.0 → v4.4.0`**（`PR #1–#39`）：已全部合入 `main`，包含全站 29 项体验与数据可靠性升级、12 阶策略验真、受控 RD-Agent 沙箱、M4 分策略实盘独立授权、部分成交 OMS 对账与链上现货 DEX 六维风控。

### 1.2 `v4.5.0` 里程碑完成矩阵（`M1–M7` + 黑盒 `E2E` 轨道）

《开发实施手册 v1.1》共定义 14 章、30 个工作包（`B01–E08`）、23 项核心特性（`F01–F23`）与 48 个验收场景（`A01–A48`）：

| 轨道 / 里程碑 | 覆盖工作包与特性 | 当前状态 | 关键证据与诚实说明 |
|---|---|---|---|
| **M1**：运行时安全隔离、基准测试与 OpenAPI 契约权威 | `B01, B02, D02-backend, D06, E01, E02-foundation`（`F02, F03, F05, F06, F09, F13`） | **✅ 已完成** | `local_research` vs `cloud` 隔离、`QUANTPILOT_USER_DATA_DIR`（中文/空格/`>200` 字符）、环回 `X-QuantPilot-Local-Token` + `Origin`、配置作用域、PIT 基本面、SQLite WAL 热备与 OpenAPI 3.1 代码生成 |
| **M2**：本地分析存储（`BarIdentity` / Parquet / DuckDB）、异步任务与算力热点 | `D03, D04-backend, D05, E03, E04, E05`（`F04, F08, F10, F11, F12, F13`） | **✅ 已完成** | 18 字段 `BarIdentity`、`4h/240m`、分区 `float64` Parquet + DuckDB 下推（P95 `-51.3%`）、CSV/Parquet `USER_IMPORTED` 隔离、异步 `/api/jobs`、`Polars` 1,000 标的提速 `38.3×`（`max_diff=0.0`）、回测网格提速 `4.8×`（见 `docs/V45_BASELINE_AND_BENCHMARKS.md` §4） |
| **M3**：本地-云端版本化同步、12-Bar 方向记分卡与量化治理等价 | `S01–S03, Q01–Q04`（`F16, F17, F18, F19`） | **✅ 已完成** | `/api/sync/{handshake,pull,push,experiments/submit}`（`409` 冲突左右草稿 + `403` 禁改正式对象 + 15 字段独立复验）、`/api/trend/scorecard/*`（12 根完整 K 线评估）、卖出流动性部分成交 + 同 K 线止损优先 `ambiguous_bars_count`、标准化 `ModelCard` 与弱模型阻断 |
| **M4**：云端 Worker 持久化租约、投递幂等、9 子系统健康/OTel 与 OMS 混沌安全 | `B03, E06, E07, T01, T02`（`F20, F21, F22`） | **✅ 已完成** | 持久化 `BackgroundJobRun` 租约/心跳、Resend 稳定 `Idempotency-Key` + 先查后重试、9 键 `subsystems_v2`、OTel `X-Request-Id/X-Trace-Id` 与脱敏诊断导出、OMS `UNKNOWN_OUTCOME` 超时冻结 + `CANCEL_PENDING` + `ExecutionFill` `venue_fill_id` 去重 + 纸面混沌压测 |
| **M5**：桌面端 Electron 壳、PyInstaller Python Sidecar 与跨系统打包 CI | `D01, D02-desktop, R01-packaging`（`F01–F04, F14, F23`） | **✅ 代码、测试与 CI 流水线已完成** | `desktop/` 沙箱主/预加载进程、单实例锁、多屏恢复、OS `safeStorage`、零孤儿退出、`quantpilot_local.spec`、`build_python_sidecar.py`、`.github/workflows/desktop_packaging.yml`（物理 Apple Silicon / Win11 真机双击运行诚实标为「待目标真机验证」） |
| **M6**：前端统一 Query 缓存层、`2,000` 根增量 MTF 图表、同步/任务/记分卡 UI 与测试 | `B04, D04, D06, E02-frontend`（`F06, F07, F11, F12, F14–F17, F19, F21, F23`） | **✅ 已完成** | `@tanstack/react-query` + `AbortSignal` 防串台、`@tanstack/react-virtual` 虚拟滚动、`2,000/10,000` 根增量图表与 `1d/4h/1h` 联动、回放实盘锁、记分卡/任务抽屉/409 冲突/数据导入导出/9 子系统健康 UI、Vitest (`13/13`) + Playwright 桌面与 390px 移动实跑 (`8/8`) + `.github/workflows/ci.yml`（完整保留 Vercel `deploy` 作业） |
| **M7 & E2E 验收轨**：供应链锁文件/SBOM、迁移恢复演练、Hypothesis、Tier 5 对抗与全量 `A01–A48` 验收 | `E08, R01–R03` + 全量 `backend/tests/e2e_v45/`（Tiers 1–5） | **✅ 已完成** | `backend/requirements.lock`、`scripts/generate_sbom.py`、`scripts/verify_migration_backup.py`、`test_v45_hypothesis_properties.py`、`test_v45_tier5_adversarial.py`（`16/16`）、`docs/V45_ACCEPTANCE_MATRIX_A01_A48.md`、OpenAPI `185` ops / `190` schemas 零漂移与全部 `269/269` Tier 1–4 黑盒 E2E 通过 |

---

## 2. 已落地核心资产清单（可直接复用）

### 2.1 M1 已验证核心模块（`eb558e2` → `0ffc952`）

- **运行时与用户目录隔离**：
  - `backend/config.py`：`RUNTIME_MODE`（`development | local_research | cloud`，自动归一 `local-research`）、`QUANTPILOT_USER_DATA_DIR`（别名 `QP_DATA_DIR`）、`LOCAL_SESSION_TOKEN`（`>=32` 字符）、`local_research` 强制 `ENABLE_SCHEDULER=false`。
  - `backend/database.py`：`rebind_database_engine()`（自动重绑 `sys.modules` 中模块级 `engine` 引用并重置 ready flag，且对尚不存在的 SQLite 文件保持惰性零落盘）、`backup_sqlite_before_migration()`（WAL 在线热备 + `PRAGMA integrity_check` + `.sha256`）、`restore_sqlite_backup()`、`run_sqlite_migration_with_backup()`。
- **本机环回鉴权与作用域隔离**：
  - `backend/security/local_auth.py` & `backend/security/service_auth.py`：环回 `Origin` 校验（`403 ORIGIN_FORBIDDEN`）、常量时间 `X-QuantPilot-Local-Token`（`401 LOCAL_SESSION_UNAUTHORIZED`）、`local_owner` 仅放行 `local_paper`（`environment=PAPER`）本地模拟盘 `intent`/`confirm`/`cancel` 与 `local_paper` 作用域 `kill-switch`，严禁真实账户/外部券商/TESTNET 交易及云端管理与实盘路由（`403 LOCAL_ADMIN_FORBIDDEN`）、`CLOUD_AUTHORITATIVE` 配置写拦截（`403 CLOUD_SCOPE_REQUIRED`）。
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
   - `RUNTIME_MODE=local_research`：`ENABLE_SCHEDULER=false`；缺失/错误/短于 32 位/含空白填充的 `X-QuantPilot-Local-Token` 返回 `401 {"detail": "LOCAL_SESSION_UNAUTHORIZED", "code": "LOCAL_SESSION_UNAUTHORIZED"}`；非 `http://127.0.0.1(:port)` / `http://localhost(:port)` 的 `Origin` 返回 `403 {"detail": "ORIGIN_FORBIDDEN", "code": "ORIGIN_FORBIDDEN"}`；角色固定 `local_owner`（非 `admin`），仅放行 `local_paper`（`PAPER`）模拟盘 `intent`/`confirm`/`cancel` 与 `local_paper` 作用域 `kill-switch`，其余实盘/外部券商/管理/调度越权路由一律返回 `403 LOCAL_ADMIN_FORBIDDEN`；写 `CLOUD_AUTHORITATIVE` 配置返回 `403 CLOUD_SCOPE_REQUIRED`。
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

---

## 7. 2026-12-07 全云端重构与 10 年复权回测交接记录

- **云端线上环境**：
  - 公开只读站（Cloudflare Workers + Static Assets + KV）：`https://quantpilot-web.871238480.workers.dev`
  - 私人工作台（Cloudflare Access Zero Trust）：`https://qp.16150587.xyz`
  - 常驻后端（Railway + GHCR）：`https://quantpilot-backend-production.up.railway.app`（`ENABLE_SCHEDULER=false`、`TRADING_LIVE_ENABLED=false`）
  - 数据库（Neon PostgreSQL 17）：`historical_bars = 242,180` 行（零删除，已完成 9 只拆股标的 10 年 Yahoo v8 前复权校准）、`engine_virtual_orders = 105`、`engine_formal_signals = 105`、空闲连接数 `1`。
- **关键成果**：
  - 完成《全云端与产品重构开发手册》Phase A（P0 可信度）、Phase B（5+1 架构与 7 页冰川改版）、Phase C（加密保险箱、免费额度守卫、Cloudflare Cron 单一幂等调度）及用户追加的 **10 年历史回测（`10y`）**；
  - 同步 macOS + Linux 14 张新版视觉基线并修复 `test_t1_f17_05`（适配新版首页 EOD 诚实标签）与 `/stock/<symbol>` Cloudflare 静态壳水合 `#418` 报错。
- **诚实待办（未验收/阻塞）**：
  - `E12` 真实邮件投递：**阻塞**（需用户在 `/settings` 配置自有 Resend 密钥与已验证域名后发送实测）；
  - `D05`/`E18` 72 小时稳定运行与连续 5 个交易日自然日早报观察：**未验收（观察窗口进行中）**。

### 7.1 产品深度审查与体验精细化重构（`PA-01`–`PA-22`）

- 围绕真实用户视角完成后端定时早报/加密密钥库统一消费/实时免费额度熔断/Fail-Closed Webhook 验签（`PA-01`/`PA-02`）、Cloudflare 边缘网关零 `503`/零 HTML 泄漏/组合风控公开压测（`PA-03`/`PA-10`）及 7 大页面体验、移动端适配与文案去工程化打磨（`PA-04`–`PA-22`）；
- OpenAPI 契约同步更新至 `297` operations / `297` schemas（零漂移），全部本地静态、单元、E2E、布局合同、视觉回归与 WCAG 2.2 AA 门禁通过。

### 7.2 策略证据准入完整性（`2026-12-10`）

- 版本冻结只接受服务端研究台账证据；证据封装升级为 `quantpilot.strategy_evidence.v2`，同时绑定代码、参数、周期、股票池、行情内容指纹、数据截止时间及实际回测配置。
- 客户端上传行情保留完整研究能力，但明确标记为 `CLIENT_OVERRIDE`，不会获得正式提醒或正式部署资格；同一保留集重复解封的试验也自动降为研究观察。
- 正式部署必须与证据绑定的资金、股票池、基准、周期和成本设置一致；版本与部署列表按当前台账动态复核，历史 `PASS` 不再绕过运行期准入。
- 正式证据必须明确提供 `lookahead_flips=0`、DSR、CPCV/PBO 与两倍成本压力结果；缺失字段按证据缺口处理。参数进化用真实候选收益矩阵计算 PBO、真实组合净值计算 DSR，并重新运行截断行情验证未来函数，不再允许“未检查”被当成“零问题”。
- 部署停止、归档或策略版本归档后，现有正式信号动态撤销；健康守护暂停时仍继续推进已收盘行情，阻断新增开仓并继续生成 `EXIT/REDUCE/RISK_STOP` 风险退出与邮件。`force_resend` 也不能绕过部署状态。
- 正式运行逐成员检查冻结股票池的新鲜度；任一成员缺失或陈旧时，整批信号降为研究观察，并在结果与信号详情中披露具体标的、最新 K 线和滞后天数。
- 条件提醒触发去重键纳入实际参数、规则代码哈希、扫描范围和成员指纹；显式升级规则后，同一根闭合 K 线可以生成一条新版本身份的独立审计记录，完全相同的规则重跑仍保持幂等。
- 已通过策略准入、部署、正式信号、异步任务、价格改写和提醒版本升级的针对性回归测试；OpenAPI 与 TypeScript 客户端已重新生成并零漂移。

## 2026-12-13 · 本地优先桌面版（Stages 1–8 · Apple Silicon `arm64`）阶段收口

- **周期、日历与年化修复（Stage 1）**：统一 `normalize_interval_token` / `to_contract_interval`（区分 `1M` 月线与 `1m` 分钟、`4h == 240m`、`1h == 60m`），`strategy_lab` / `backtest` / `jobs` 严格按请求周期取数与拒绝非法周期（422）；`bar_validation` 接入 `market_calendar` 处理感恩节休市、提前收市（210m 截短段）与夏令时；回测年化统一采用实际交易日历段数与日度净值 `DAILY_EQUITY` 对比指标；冻结态 `strategy_code_manifest.json` 支持 PyInstaller 离线 SHA-256 代码哈希校验且全链路版本统一 `4.6.0`。
- **原生安装包与冻结态修复（Stages 2 & 8）**：移除 `metrics.py` 对 `quantstats`/`matplotlib` 的依赖消除冻结态 60 秒字体扫描阻塞；修复 `electron-builder.yml` 保留 `next-standalone/node_modules`；为冻结侧车新增 `--probe-backtest-runtime` 与 `--run-sandbox-driver` 解决 `sys.executable -c/-I` 故障；在 `quantpilot_local.spec` 补齐 `cvxpy`/`skfolio` 打包数据并在 `--self-check` 强校验。实机挂载 `QuantPilot-AI-4.6.0-mac-arm64-INTERNAL_TEST_BUILD.dmg` 独立安装验收通过（5 轮冷启动 2.46s–3.08s，30 次缓存切标中位 10.4ms，离线重启全部数据与账本完整保留）。
- **日常研究、策略、机会、投研与组合复盘（Stages 3–7）**：完成 `/screener` 状态持久化、`/stock/[symbol]` 防竞态切换与回放/记分卡联动、键盘快捷键；补齐 6 大核心策略家族（新增 `short_term_momentum`、`structure_sweep_reclaim`、`price_volume_resonance`）、1/3/5 交易日持有期与 `1d/4h/1d+4h` 因果对比及显式多空状态；修复 `GET /api/trend/watchlist/summary` 只读零提醒（A09）、扩展 1/3/5/12 根纯方向与 1–5 交易日记分卡（A10）及低周期证据/跳空开盘同根裁定（A03/A04/A05）；升级 SEC EDGAR 多期多币种与按事实 PIT 还原（A11）、申报级 `evidence_refs` 与 `<untrusted_data>` 防注入；新增 `manual_imported` 分账与 CSV 幂等导入对账（A06）、分红拆股/外部现金流 TWR 剔除、`LocalPaperAdapter` 费率统一至 `execution_model.py`、四套组合配置对比、复盘盈亏日历/MAE-MFE/回图锚点与诚实「仅本机运行」状态提示。
- **契约与校验**：OpenAPI 零漂移（311 操作 / 308 Schema）、安全与外发扫描 0 告警、指标单真源/评分档位/文案/noqa 预算全过、前端 289 项单测 + 34/34 布局合同 + 70 项 Playwright E2E（含 28 次 axe 0 serious）全过，视觉回归 11/15 通过（4 项 `/trading` 与 `/settings` 诚实状态横幅差异保留原基线待审）。
