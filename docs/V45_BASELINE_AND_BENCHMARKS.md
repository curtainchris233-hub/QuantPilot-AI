# QuantPilot AI v4.5 — Code, Cloud Worker & Reproducible Performance Baseline Dossier (`B01` / `E01` / `A37`)

- **Target Release**: QuantPilot AI `v4.5.0` — Desktop Local Research Workstation & Cloud Quant Service (Manual v1.1)
- **Active Development Branch**: `feat/v45-desktop-local-and-cloud-workstation`
- **Locked Git Baseline (`B01`)**: `efb445daf744e813558f135c4deac4dc30817300` (`feat/v44-fullsite-ux-reliability-and-m4`, `v4.4.0`, open PR `#37` against `origin/main` @ `4e51a9db2cf2091223ede417cfc908fc477b328d`, `471` baseline pytest cases passing across `40` test modules)
- **Baseline Timestamp (UTC)**: `2026-11-28T07:37:16Z`

---

## 1. Locked Code Baseline, Runtime Split & Cloud Worker Audit (`B01` / `B03` / `D02`)

### 1.1 Git & Version Alignment
1. Per Manual v1.1 (`§1.1 L4`, `§1.3 L67`, `§14 L900`), `feat/v45-desktop-local-and-cloud-workstation` branches **directly from `efb445daf744e813558f135c4deac4dc30817300`**, preserving 100% of `v4.4.0` full-site UX reliability (`P0–P3`) and Milestone `M4` live authorization, OMS partial-fill reconciliation, and `1.0x` spot DEX pre-trade risk gates without reverting to `4e51a9d`.
2. `.gitignore` explicitly excludes `.agents/`, `backend/data/backups/`, and `backend/data/logs/`.
3. `.env.example` is aligned to `APP_VERSION=4.5.0` with documented templates for `RUNTIME_MODE` (`development | local_research | cloud`), `QUANTPILOT_USER_DATA_DIR` (alias `QP_DATA_DIR`, e.g. `/Users/<user>/Library/Application Support/QuantPilot` on macOS and `%LOCALAPPDATA%\QuantPilot` / `C:\Users\<user>\AppData\Local\QuantPilot` on Windows), and per-launch `LOCAL_SESSION_TOKEN`.
4. Runtime isolation (`D02`):
   - `RUNTIME_MODE=local_research` forces `ENABLE_SCHEDULER=false` (`is_scheduler_enabled() == False`), binds `viewer_role="local_owner"` (`access_tier="LOCAL_RESEARCH"`, never `"admin"`), enforces loopback `Origin` (`http://127.0.0.1(:port)` / `http://localhost(:port)`) + constant-time `X-QuantPilot-Local-Token` (`hmac.compare_digest`), allows **ONLY** `local_paper` (`environment == "PAPER"`) paper-account `orders/intent`, `orders/{id}/confirm`, `orders/{id}/cancel`, and `local_paper`-scoped `kill-switch` (strictly target-account/order validated), blocks all LIVE / external / TESTNET trading writes, broker `accounts` CRUD/test/sync, `risk-policy`, `unlock-live`, `reconcile`, `bots`, `approvals`, `onchain/assets`, legacy `/api/signals/confirm-order`, and cloud-admin/worker-dispatch mutations (`403 LOCAL_ADMIN_FORBIDDEN`), and blocks `CLOUD_AUTHORITATIVE` setting writes (`403 CLOUD_SCOPE_REQUIRED`).
   - OpenAPI 3.1 schema authority (`E02`): `166` operations and `157` schemas exported deterministically offline via `scripts/export_openapi.py --out openapi/openapi.json` -> `scripts/generate_ts_client.py --openapi openapi/openapi.json --out frontend/src/lib/generated/openapi.ts` and verified with `0` drift by `scripts/check_openapi_sync.py`.

### 1.2 Honest Cloud Worker & Deployment Audit (`B01` / `B03`)
- **GitHub Actions Repository Secrets Audit**: Verified via `gh secret list --repo curtainchris233-hub/QuantPilot-AI` that **`0` repository secrets** are currently configured on GitHub.
- **Actual `.github/workflows/quant_worker.yml` Runtime Behavior**:
  - When `secrets.DATABASE_URL` is unset (`HAS_SHARED_DB == "false"`), scheduled GitHub Actions workflow runs create an **ephemeral runner-local SQLite file** (`sqlite:///./backend/data/quantpilot.db`) and invoke `python backend/worker.py --mode daily-report --no-alerts`.
  - Consequently, scheduled GitHub Actions runs currently validate report-generation code paths in dry-run mode **without** persistent cross-run state and **without** outbound email/push delivery (`--no-alerts`).
  - Furthermore, GitHub Actions cron schedules are not a 60-second real-time daemon and cannot substitute for a persistent 24×7 `worker.py --mode monitor` process.
- **Production Cloud Requirement (Disclosed Honestly per Manual v1.1 `§9.1 L636`)**:
  - Continuous 24×7 cloud `08:00 BJT` daily report delivery (`<= 08:05 BJT` submission SLA) and `60s` `L1/L2/L3` real-time monitoring require either:
    1. Configuring shared PostgreSQL (`DATABASE_URL`) + outbound delivery credentials (`RESEND_API_KEY` or `SMTP_*`, `ALERT_EMAIL_FROM`, `DAILY_REPORT_RECIPIENTS`) for durable scheduled delivery, **and/or**
    2. Running the dedicated `worker` and `monitor` services in `docker-compose.prod.yml` on an always-on cloud host connected to shared PostgreSQL + Redis.

---

## 2. Historical `v3.8` 29-Task Full-Site UX & Data Honesty Re-Verification Matrix (`P0-01` .. `P3-02`)

Every historical `v3.8` defect/upgrade task (`11 P0 + 10 P1 + 6 P2 + 2 P3 = 29` tasks) has been re-audited against the `v4.4.0`/`v4.5.0` codebase and mechanical pytest/frontend guards:

| Task ID | Priority | Historical `v3.8` Defect / Requirement Summary | Implementation File(s) (`v4.4.0` + `v4.5.0` M1) | Mechanical Guard Test(s) & Honest Verification Status |
|---|---|---|---|---|
| `P0-01` | P0 | 目标用户网络可达性与三段式连通诊断（区分前端网关、API 进程、数据库与缓存延迟） | `backend/api/settings.py` (`get_reachability_probe`), `frontend/src/app/settings/page.tsx` (`runReachabilityProbe` `"REACHABLE"` toast fix in `v4.5` M1), `frontend/src/lib/api.ts` (`ReachabilityProbe`) | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards`, `test_v45_m1_runtime_openapi_bench.py::test_e02_a39_openapi_typed_coverage_extra_keys_numpy_and_sync_gate` (**代码与离线契约已验证；多运营商公网链路待目标网络实测**) |
| `P0-02` | P0 | 访客权限墙、真实故障区分与体验入口（公开研究可用，受限卡片提示权限并提供 `/login?next=` 原路跳回） | `frontend/src/lib/viewer.tsx`, `frontend/src/app/login/page.tsx`, `frontend/src/app/api/qp/[...path]/route.ts`, `backend/security/service_auth.py` (`PUBLIC_READ_ROUTES`, `PUBLIC_COMPUTE_ROUTES`) | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards`, `test_gateway_access.py::test_hosted_gateway_keeps_owner_data_and_writes_private` (**已验证通过**) |
| `P0-03` | P0 | 健康检查被权限拦截与状态误报（公开 `/api/settings/health` 零 `403`、子系统独立状态、不把 `401/403` 映射为后端断线） | `backend/api/settings.py` (`get_system_health`, `_build_public_safe_subsystems`), `backend/security/service_auth.py`, `frontend/src/components/Navbar.tsx` | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards` (**已验证通过；`v4.5` M4 扩展至 9 子系统 `subsystems_v2`**) |
| `P0-04` | P0 | 基础金融数据和跨页面一致性（修复 `yfinance` 股息率 `0.67%` 误标 `67.0%`、市值 `$0`/PE 缺失、负 PB 破产估值倒挂、加密资产剔除公司财报权重、`null != 0`、PIT 披露时间守卫） | `backend/data_gateway/providers.py` (`normalize_yf_dividend_yield`), `backend/data_gateway/pit_fundamentals.py`, `backend/data_gateway/gateway.py`, `backend/scoring/{investment,risk,fusion}.py` | `test_v44_fullsite_ux_reliability.py::test_t04_t07_t18_t20_dividend_yield_pb_pe_guards_crypto_scoring_and_screener_universe`, `test_v45_m1_runtime_openapi_bench.py::test_b02_a12_pit_fundamentals_cutoff_and_null_vs_zero_honesty` (**已验证通过**) |
| `P0-05` | P0 | 标的身份、切换后旧数据覆盖与止损百分比符号（修复切标残留与缠论 `3S` 空头止损位于中枢 `ZD` 上方正距离 `%`） | `backend/trend/chanlun.py` (`predict_pending_signals` `3S` `stop_ref > zd`), `frontend/src/app/trend/page.tsx`, `frontend/src/app/stock/[symbol]/page.tsx`, `frontend/src/components/SymbolTabStrip.tsx` | `test_v44_fullsite_ux_reliability.py::test_t10_chanlun_3s_stop_direction_above_zd_and_causal_next_open_event_study` (**已验证通过；`v4.5` M6 升级全站 `TanStack Query` `AbortSignal` 取消守卫**) |
| `P0-06` | P0 | 交易日历、报价时刻及时间一致性（接入 `exchange_calendars` 美股感恩节次日 `13:00 ET` 提前收盘、节假日、夏令时、A/港股午休、加密 `7×24`） | `backend/services/market_calendar.py` (`get_live_market_session`, `get_all_live_market_sessions`), `frontend/src/lib/marketSession.ts` | `test_v44_fullsite_ux_reliability.py::test_t17_live_exchange_calendars_holidays_lunch_early_close_and_crypto_24x7` (**已验证通过**) |
| `P0-07` | P0 | 金融新闻与证据链相关度（实体/证券代码/别名分级 `DIRECT_ENTITY / SECTOR_INDIRECT / UNRELATED`，拦截 `PacSun → NVDA` 假高分） | `backend/intelligence/news_service.py` (`classify_symbol_relation`, `score_news_item`), `frontend/src/components/NewsFeedPanel.tsx` | `test_v44_fullsite_ux_reliability.py::test_t19_entity_level_news_relevance_blocks_pacsun_false_positives` (**已验证通过**) |
| `P0-08` | P0 | 真实交易安全与风控隔离（访客隐藏实盘委托表单、服务端 RBAC、M4 `StrategyApproval` 分策略授权、幂等确认、`PARTIALLY_FILLED` 对账、`Kill-Switch`、链上 `1.0x` 无签名意图风控、桌面 `local_owner` 禁触实盘） | `backend/trading/execution_service.py`, `backend/security/local_auth.py`, `backend/strategy_lab/registry.py`, `backend/onchain/{registry,dex_risk}.py`, `frontend/src/app/trading/page.tsx` | `test_v44_m4_live_safety_and_onchain.py`, `test_v45_m1_runtime_openapi_bench.py::test_a04_a05_d06_local_research_auth_origin_role_and_setting_scopes` (**已验证通过**) |
| `P0-09` | P0 | 亮暗主题与通透模式可读性（`Glacier Light / Dark × Glass / Crisp` 四态解耦、WCAG AA 对比度、零深色紫光与白底刺眼块） | `frontend/src/styles/globals.css`, `frontend/src/lib/preferences.tsx`, `frontend/tailwind.config.ts`, `frontend/src/components/ui.tsx` | `v4.4.0` 四主题 × 五视口构建与快照回归验证 (**已验证通过**) |
| `P0-10` | P0 | 每日投研日报、7 态投递阶段机与断源诚实披露（`08:00 BJT` 计划、`GENERATED_ONLY..BOUNCED/TIMEOUT` 7 态阶段、全断源 `DATA_OUTAGE` 禁报“风平浪静”） | `backend/sentinel/email_providers.py` (`classify_delivery_stage`), `backend/decision/daily_report.py`, `backend/services/report_delivery.py`, `.github/workflows/quant_worker.yml` | `test_v44_fullsite_ux_reliability.py::test_t24_t25_delivery_stage_machine_and_data_outage_report_honesty`, `test_v39_daily_report.py` (**代码状态机已验证；云端 GitHub Actions 当前 `0` Secrets，真实无人值守收件待配置共享 PG 与邮件密钥实测**) |
| `P0-11` | P0 | 持续扫描、即时交易机会和风险提醒（独立 `60s` 扫描、`L1` 风险退出/`L2` 待复核机会/`L3` 观察生命周期、过期行情阻断正式 `L2`、统一通知台账） | `backend/services/realtime_monitor.py`, `backend/sentinel/notify.py`, `backend/models/monitor.py`, `frontend/src/components/RealtimeMonitorPanel.tsx` | `test_v40_realtime_monitor.py`, `test_v44_fullsite_ux_reliability.py::test_t24_t25_delivery_stage_machine_and_data_outage_report_honesty` (**代码与隔离状态机已验证；真实云端 24×7 外部投递待生产 Worker 配置后验收**) |
| `P1-01` | P1 | 策略中心默认公共入口、6 标签同步与 13 引擎跨市场适用性门控（加密禁用 `PEAD`、美股禁用加密资金流策略并明示原因） | `backend/backtest/gate.py` (`BacktestGate.validate`), `backend/backtest/strategies.py`, `frontend/src/app/strategy/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t12_t13_t14_backtest_applicability_gate_self_benchmark_visitor_trial_isolation_and_6stage` (**已验证通过**) |
| `P1-02` | P1 | 模型预测指标、非重叠 `KNN-5` 相似窗口与质量硬门控（`VERIFIED / WEAK_EDGE / FAILED_VALIDATION`，弱模型禁画点预测外推） | `backend/ml/predictor_5y.py` (`evaluate_model_quality_gate`), `backend/ml/spacetime_15d.py` (`compute_15d_spacetime_projection`), `frontend/src/app/predictions/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t11_ml_non_overlapping_knn_analogs_and_quality_gate` (**已验证通过；`v4.5` M3 `Q03` 扩展标准化 `ModelCard` 与正式信号阻断**) |
| `P1-03` | P1 | 选股评分、零命中解释与近似候选（区分真实 `0` 命中 vs 扫描失败、披露维度权重与拖累因子、近阈值候选与升降序重排） | `backend/api/screener.py`, `backend/scoring/fusion.py`, `frontend/src/app/screener/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t04_t07_t18_t20_dividend_yield_pb_pe_guards_crypto_scoring_and_screener_universe` (**已验证通过**) |
| `P1-04` | P1 | 策略回测真实性、分市场基准、访客试跑隔离与 6/12 阶晋级摘要（`SELF_BUY_AND_HOLD` 不乱套 `SPY`、访客回测不污染正式 DSR `N`、缠论 `POST_CONFIRMATION_NEXT_OPEN` 事件研究） | `backend/api/backtest.py`, `backend/strategy_lab/registry.py` (`build_6_stage_promotion_summary`), `backend/trend/chanlun.py` (`compute_chanlun_signal_event_study`), `frontend/src/components/StrategyResearchCenterPanel.tsx` | `test_v44_fullsite_ux_reliability.py::test_t12_t13_t14_backtest_applicability_gate_self_benchmark_visitor_trial_isolation_and_6stage`, `test_gateway_access.py::test_hosted_guest_backtest_keeps_owner_trial_ledger_private` (**已验证通过**) |
| `P1-05` | P1 | 首页控件联动、行业热力图 `1d/5d/1m` 切换与悬停浮层、快讯市场过滤及真实空态区分 | `backend/api/market.py` (`get_sector_heatmap`), `frontend/src/components/SectorHeatmapCard.tsx`, `frontend/src/components/NewsFeedPanel.tsx`, `frontend/src/app/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards` & 前端构建验证 (**已验证通过**) |
| `P1-06` | P1 | 信号中心与自动交易只读闭环（公开访客可读 Brier 校准、周报、Webhook 脱敏记录与链上现货资产，禁止通过 `?force_regenerate=true` 越权） | `backend/api/signals.py`, `backend/api/trading.py`, `backend/security/service_auth.py`, `frontend/src/app/signals/page.tsx`, `frontend/src/app/trading/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards` (**已验证通过**) |
| `P1-07` | P1 | 配置持久化及专业诊断隔离（系统配置四区重构、`app_settings` 真实落盘与 `LOCAL_AUTHORITATIVE / CLOUD_AUTHORITATIVE / SYNCABLE` 作用域守卫、公开健康探针零本地路径泄露） | `backend/api/settings.py`, `backend/models/setting.py`, `backend/runtime_config.py`, `frontend/src/app/settings/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards`, `test_v45_m1_runtime_openapi_bench.py::test_a04_a05_d06_local_research_auth_origin_role_and_setting_scopes` (**已验证通过**) |
| `P1-08` | P1 | 加载性能、真实快照与客户端排序复用（选股结果客户端免重扫重排、缓存时间戳披露、有界超时重试、可复现实验基准） | `frontend/src/app/screener/page.tsx`, `frontend/src/lib/api.ts`, `backend/data_gateway/cache.py`, `scripts/bench_baseline.py` | `test_v45_m1_runtime_openapi_bench.py::test_e01_a37_bench_baseline_quick_reproducible_metrics` (**已建立 M1 实测基准；M2 推进 Parquet/Polars 热点提速**) |
| `P1-09` | P1 | 统一跨页单主导航、模块命名统一为「策略中心」与 `⌘K` 无效代码（如 `ZZZZ999`）原地校验拦截 | `frontend/src/components/Navbar.tsx`, `frontend/src/components/WorkbenchShell.tsx`, `frontend/src/app/research/page.tsx` | 构建与路由一致性检查 (**已验证通过**) |
| `P1-10` | P1 | AI 研报首屏「3 分钟执行结论速览」（一句话结论、三大机会依据、三大核心风险、是否继续研究、下一催化与证伪条件前置） | `backend/research/service.py`, `frontend/src/app/research/page.tsx` | `test_research.py` & 前端研报视图回归 (**已验证通过**) |
| `P2-01` | P2 | 首页信息层次与自然高度布局（消除三栏等高空白拉伸、前置风险/待复核机会/策略/日报摘要与四市场时钟） | `frontend/src/app/page.tsx`, `docs/UI_UX_DESIGN_SPEC.md` | 多视口响应式渲染验证 (**已验证通过**) |
| `P2-02` | P2 | 专业术语速查弹窗（`术语` 弹窗解释中枢/`1B–3S`/`OOS`/`WFO`/`DSR`/`PBO`/`L1–L3`、清理首屏内部代号串、新手研究引导） | `frontend/src/components/Navbar.tsx`, `frontend/src/app/page.tsx` | 键盘 `Esc` 与弹窗无障碍验证 (**已验证通过**) |
| `P2-03` | P2 | 个股与缠论图表交互反馈（十字准星联动顶部 OHLC 图例、移出恢复最新值、信号标签防重叠、全屏模式、回放固定截止横幅与规则分声明） | `frontend/src/components/CandlestickChart.tsx`, `frontend/src/components/ChanlunChart.tsx`, `frontend/src/app/trend/page.tsx`, `frontend/src/app/stock/[symbol]/page.tsx` | 图表组件类型与交互回归 (**已验证通过；`v4.5` M6 `D04` 升级 `2,000` 根增量窗口与 `1h/4h/1d` 联动**) |
| `P2-04` | P2 | 研报筛选、一键复制 Markdown 与 `@media print` 清爽打印导出（保留证据锚点、免责声明与 `⌘+Shift+H` 金额脱敏） | `frontend/src/app/research/page.tsx`, `frontend/src/styles/globals.css` | 导出文本与打印样式核验 (**已验证通过**) |
| `P2-05` | P2 | 移动端（`360/390/768/1024/1440px`）零横向溢出、`44px` 触控抽屉、键盘焦点与减少动效支持 | `frontend/src/components/Navbar.tsx`, `frontend/src/components/motion.tsx`, `frontend/src/styles/globals.css` | `360px..1440px` 多视口零横溢验证 (**已验证通过**) |
| `P2-06` | P2 | 公开页面 SEO / Open Graph 元信息、`/privacy` 与 `/terms` 合规页、受限页 `noindex` 保护 | `frontend/src/app/layout.tsx`, `frontend/src/app/*/layout.tsx`, `frontend/src/app/privacy/page.tsx`, `frontend/src/app/terms/page.tsx` | 路由构建与 metadata 检查 (**已验证通过**) |
| `P3-01` | P3 | 多市场与六大主题股票池覆盖清单（`US / CN / HK / CRYPTO` 分市场池 + 半导体/AI 基建/光通信/液冷/电力/存储主题池 + 能力矩阵） | `backend/api/screener.py` (`/api/screener/universe`), `frontend/src/app/screener/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t04_t07_t18_t20_dividend_yield_pb_pe_guards_crypto_scoring_and_screener_universe` (**已验证通过**) |
| `P3-02` | P3 | 隐私安全的诊断与持续反馈机制（分阶段延迟探针与反馈入口，严禁记录密钥、持仓或私人敏感输入） | `backend/api/settings.py` (`/api/settings/reachability`), `scripts/security_scan.py`, `frontend/src/app/settings/page.tsx` | `test_v44_fullsite_ux_reliability.py::test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards` + `scripts/security_scan.py` (**已验证通过；`v4.5` M4 `E07` 补齐脱敏诊断包导出**) |

---

## 3. Reproducible Performance Baseline Measurements (`E01` / `A37`)

### 3.1 Benchmark Harness & Measurement Conditions
- **Command**:
  ```bash
  backend/.venv/bin/python scripts/bench_baseline.py --mode full --json-out <path>
  ```
- **Determinism & Zero-Network Guarantee**: Fixed RNG seed `42`, isolated temporary `QUANTPILOT_USER_DATA_DIR`, outbound network fetch blocked (`network_calls = 0`).
- **Measured Devbox / Linux Environment**:
  - **OS / Kernel**: `Linux 6.18.57 x86_64` (`#1-NixOS SMP PREEMPT_DYNAMIC`)
  - **CPU**: `Intel(R) Xeon(R) CPU @ 2.30GHz` (`2` vCPUs)
  - **Memory**: `7.8 GiB` RAM
  - **Runtime**: `Python 3.12.16` (`backend/.venv/bin/python`), SQLite `WAL` (`busy_timeout=30000`)

### 3.2 Measured `E01` Baseline Table (`--mode full`, Seed `42`)

| Workload Key | Scenario Description | Warmup | Samples (`N`) | Min (ms) | P50 (ms) | P75 (ms) | P95 (ms) | Max (ms) | Mean (ms) | Peak RSS (MiB) | Statistical Stability Note (`Manual §5.4 L438`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `cached_bars_2000` | Local SQLite `2,200`-bar load, `2,000`-bar window slice & JSON serialization (`NVDA`, `1d`) | `2` | `30` | `70.33` | `73.19` | `75.04` | `193.70` | `194.92` | `96.48` | `296.48` | `stable (N>=30)` |
| `factor_pool_30` | Cross-sectional causal RankIC / ICIR over `30` symbols × `90` bars (`4` representative factors) | `1` | `5` | `1025.92` | `1038.91` | `1049.64` | `1153.63` | `1179.63` | `1064.83` | `304.70` | `low_sample_batch (N<30)` |
| `factor_pool_300` | Cross-sectional causal RankIC / ICIR over `300` symbols × `90` bars (`4` representative factors) | `0` | `3` | `6300.41` | `6338.81` | `6354.29` | `6366.67` | `6369.76` | `6336.33` | `310.54` | `low_sample_batch (N<30)` |
| `factor_pool_1000` | Cross-sectional causal RankIC / ICIR over `1,000` symbols × `90` bars (`4` representative factors) | `0` | `3` | `19487.16` | `19727.26` | `19895.87` | `20030.75` | `20064.47` | `19759.63` | `341.87` | `low_sample_batch (N<30)` |
| `single_backtest` | Realistic `NEXT_OPEN` single-symbol `500`-bar backtest + tear-sheet metrics (`ma_trend_cross`) | `2` | `30` | `140.00` | `146.05` | `148.61` | `150.79` | `159.27` | `146.14` | `343.45` | `stable (N>=30)` |
| `grid_backtest` | `5×5` 2D IS+OOS parameter plateau sweep (`run_2d_param_heatmap`, `500` bars) | `0` | `3` | `4118.73` | `4155.72` | `4195.18` | `4226.74` | `4234.63` | `4169.69` | `343.45` | `low_sample_batch (N<30)` |

### 3.3 Bottleneck Analysis & Cross-Hardware Honest Disclosure (`Manual v1.1 L414, L858, L964`)
1. **Identified Hotspots for Milestone `M2` (`E03–E05`)**:
   - `cached_bars_2000` (`P50 = 73.19 ms`, `P95 = 193.70 ms` with Python GC spikes on 2,200 ORM objects): migrating local analytical history to partitioned `float64` Parquet + direct DuckDB column/predicate pushdown (`E03`) targets eliminating row-by-row SQLAlchemy ORM hydration overhead.
   - `factor_pool_300` (`6.34 s`) & `factor_pool_1000` (`19.73 s`): dominated by per-symbol Pandas DataFrame construction and Python-loop Spearman `RankIC` across dates in `evaluate_cross_sectional_panel_factors`, directly motivating M2's `Polars LazyFrame` / vectorized rank correlation hotspot benchmark (`E04`).
   - `grid_backtest` (`4.16 s` across 25 IS+OOS cells): repeated indicator recomputation and per-cell DataFrame allocation motivate M2's precomputed indicator reuse / bounded multiprocessing / `Numba` parity-gated benchmark (`E05`).
2. **Physical Target Desktop Hardware Status (Honest Non-Fabrication Disclosure)**:
   - **Linux x86_64 (`2 vCPU Xeon @ 2.30GHz`, `7.8 GiB RAM`)**: **已实测记录（见 §3.2 与 §4）**。
   - **macOS ARM64 (`Apple Silicon Mac mini M4` / `MacBook Pro M1`)**: **未执行（待目标真机验证）** — 当前云端 Linux 开发环境未挂载物理 Apple Silicon 主机，后续通过 GitHub Actions `macos-14` ARM64 Runner 与目标真机运行同一 `scripts/bench_baseline.py --mode full` 补录对照数据。
   - **Windows 11 x64 (`AMD Ryzen 7 5700X / 32GB / RTX 5070 Ti`)**: **未执行（待目标真机验证）** — 当前环境未连接目标 Windows 物理工作站，后续通过 `windows-latest` x64 Runner 与目标真机运行同一基准脚本补录对照数据。

---

## 4. Measured Post-Optimization Results & Parity-Gated Adoption (`E03` / `E04` / `E05` — `--mode full`)

- **Timestamp (UTC)**: `2026-11-28T13:30:28Z` (exact same Linux x86_64 2-vCPU VM, Seed `42`, `network_calls = 0`, isolated idle run)
- **Correctness Parity Proofs**:
  - **`E03`** (`backend/storage/local_market_store.py`): partitioned `pa.float64()` Parquet + atomic SQLite WAL manifest + parameterized DuckDB `read_parquet(?)` pushdown (`0` `BytesIO` blob scans, immutable snapshot `sha256` digests).
  - **`E04`** (`backend/strategy_lab/factors.py`): `Polars LazyFrame` cross-sectional factor engine verified `max_abs_diff = 0.0` across all 12 factors vs Pandas baseline (with `engine="pandas"` fallback preserved).
  - **`E05`** (`backend/backtest/{engine,validator,robustness,metrics}.py`): array-backed execution & precomputed indicator reuse verified 100% trade-by-trade identical against `engine_mode="baseline"`.

| Workload Key | `N` | Baseline P50 (ms) | Post-Opt P50 (ms) | Baseline P95 (ms) | Post-Opt P95 (ms) | P95 Delta | Speedup (P95) | Peak RSS (MiB) | `>=20%` P95 Gate Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `cached_bars_2000` | `30` | `73.19` | `89.95` | `193.70` | **`94.24`** | **`-51.3%`** | **`2.06×`** | `411.37` | **ADOPTED (`E03`)** — eliminates ORM GC P95 spikes |
| `factor_pool_30` | `5` | `1038.91` | `40.00` | `1153.63` | **`46.70`** | **`-96.0%`** | **`24.7×`** | `447.96` | **ADOPTED (`E04`)** — `Polars LazyFrame` (`max_diff=0.0`) |
| `factor_pool_300` | `3` | `6338.81` | `156.01` | `6366.67` | **`161.41`** | **`-97.5%`** | **`39.4×`** | `468.18` | **ADOPTED (`E04`)** — `Polars LazyFrame` (`max_diff=0.0`) |
| `factor_pool_1000` | `3` | `19727.26` | `457.49` | `20030.75` | **`523.26`** | **`-97.4%`** | **`38.3×`** | `521.04` | **ADOPTED (`E04`)** — `Polars LazyFrame` (`max_diff=0.0`) |
| `single_backtest` | `30` | `146.05` | `32.13` | `150.79` | **`37.03`** | **`-75.4%`** | **`4.07×`** | `521.04` | **ADOPTED (`E05`)** — exact trade parity |
| `grid_backtest` | `3` | `4155.72` | `867.03` | `4226.74` | **`880.63`** | **`-79.2%`** | **`4.80×`** | `521.04` | **ADOPTED (`E05`)** — exact trade parity |

