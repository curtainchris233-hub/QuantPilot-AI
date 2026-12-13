# 14. QuantPilot AI 2.0 分阶段开发实施任务书（Phase 0 – Phase 7）

> **文档状态**：QuantPilot AI 2.0 工程执行蓝图（PART 13），所有依赖次序、工期评估与硬性退出门禁（Exit Gate）均严格对齐 Round 2 仲裁决策（`ADR-01..ADR-15`）与 `13_code_refactoring_and_migration_inventory.md`。  
> **执行铁律**：**先清债、再建底座、后立新能**。Phase 0 为不可跳过的硬阻塞门禁，未全部转绿前禁止合入任何 Phase 1+ 特性 PR；每个 Phase 结束均需提交可机械复验的验收报告。

---

## 1. 阶段依赖关系有向无环图（Mermaid DAG）

```mermaid
flowchart TD
    P0["Phase 0: 债务隔离与安全基线 (6 人日)"]
    P1["Phase 1: 桌面工作台底座 Vite+Electron+方向C (16 人日)"]
    P2["Phase 2: 5源数据架构与 LWC v5 专业图表 (18 人日)"]
    P3["Phase 3: 统一量化引擎与 6表复式账本 (22 人日)"]
    P4["Phase 4: 策略研究中心、因子实验室与死亡工程 (18 人日)"]
    P5["Phase 5: AI 投研、合规路由与 3表假设账本 (15 人日)"]
    P6["Phase 6: 组合风控、交易复盘与可选 VPS 插件 (16 人日)"]
    P7["Phase 7: 桌面全端验收、签名公证与发布门禁 (10 人日)"]

    P0 --> P1
    P0 --> P2
    P0 --> P3
    P1 --> P2
    P1 --> P6
    P2 --> P3
    P2 --> P5
    P3 --> P4
    P3 --> P6
    P4 --> P5
    P4 --> P7
    P5 --> P6
    P5 --> P7
    P6 --> P7
```

> **并行排期说明**：单名全栈高级工程师串行总工期约 **121 人日（~24 周）**；采用双轨并行（轨道 A：后端/量化/数据，轨道 B：桌面壳/前端/图表）可将端到端日历工期压缩至 **~14–16 周（72–80 个工作日）**。

---

## 2. 总里程碑、工作量预算与关键路径总览

| 阶段 | 里程碑名称 | 预计工期（人日） | 并行轨道 | 前置依赖 | 核心可交付里程碑产物 | 不可妥协的退出硬门禁（摘要） |
| :---: | :--- | :---: | :--- | :---: | :--- | :--- |
| **Phase 0** | **债务隔离与安全基线** | **6 人日** | 后端 + 前端 | 无 | `V-01..V-08` 全清、4 独立复算脚本入 CI、35 死文件与 8 云依赖清除、Alembic 初始化 | CI 跑通 4 `verify_*.py` 0 FAIL；`/confirm-order` 返回 404/410；`RC-06` `same=true`；0 豁免 `check_indicator_singletons.py` |
| **Phase 1** | **桌面工作台底座** | **16 人日** | 桌面 + 前端 + 后端 | Phase 0 | `Electron 35 + Vite 6 SPA`、`app://` 协议、`--job-worker`、退役 Next.js & DuckDB、`workspace-state.v2.json`、方向 C 令牌与 `6+1` 壳 | 0 Next 进程/0 `duckdb` 二进制；前端 `<8 MB`；空闲 RAM `<=500 MB`；`lxml` 实拉 0 错误；四视口主图 `>=55%`；0 Glacier 残留 |
| **Phase 2** | **金融数据与专业图表** | **18 人日** | 数据 + 前端图表 | Phase 1 | 5 源 US-First 栈、SEC 4 维 PIT 表、26 列 `RAW` Parquet、Polars `<=100` 标分块、`QuantChartEngine (LWC v5)`、`ReplayBarrierContext`、`BroadcastChannel` | 721 标本地扫 `<=5s`；500 标分块 RSS `<=320 MB`；`0 recharts`/`0 echarts`；回放 0 未来泄露；跨窗十字线 `<16ms` |
| **Phase 3** | **统一量化引擎与复式账本** | **22 人日** | 量化引擎 + 后端 | Phase 2 | `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot`、6 端单核引擎、6 表复式账本、A09 6 元组告警、`skfolio` 单优化器门面 | 回测 vs 扫描 `Jaccard == 1.0`；回测 vs 影子盘误差 `<1e-6`；`verify_ledger_independent.py v2` 5 项守恒全绿；`live_execution_locked_off=1` |
| **Phase 4** | **策略研究中心与因子实验室** | **18 人日** | 量化研究 + 前端 WS04 | Phase 3 | Priority 1–6 + `H1-Free` PEAD、统一 Polars Factor Lab、12 阶段验证、客观 Regime×策略矩阵、`StrategyMortalityEngine` & Research KB | 6 家族 + H1-Free 全部过 S1/S2（0 lookahead）；诚实显示通过率；退役策略 0 新 `FORMAL` 且保留 `RISK_STOP` 与 `N_trials` |
| **Phase 5** | **AI 投研与假设账本** | **15 人日** | AI/数据 + 前端 WS03 | Phase 2, 4 | 5Y/8Q SEC YTD 差分三表、Peer Comps、9 主题 PIT、Gemini + `127.0.0.1:11434` Ollama + FRED 合规闸门、`EvidenceRef v2`、3 表假设账本、L1 `dsl_ast` NL 策略 | NVDA FY2025/FY2027 PIT 单测误差 `<0.01%`；云端 LLM 0 条 FRED & 0 私有凭据出境；Ollama 0 SSRF；NL 仅产 `RESEARCH_DRAFT` |
| **Phase 6** | **组合风控、复盘与可选 VPS** | **16 人日** | 交易后端 + 前端 WS05/06/Settings | Phase 1, 3, 5 | 四隔离账本工作区（含三核心交互账本 + 只读影子证明）、CSV/公司行动向导、4 法配置工作室、PnL 日历/MAE-MFE、1-Click 跳图、A34 恢复演练、可选 2c/2.5GB VPS 插件 | 跨 `book_type` 聚合返 400；未归因 `NULL` 0 污染死亡引擎；编辑复盘不改 `frozen_judgment_hash`；VPS 模拟 2.5GB 0 OOM + 超配返 422 |
| **Phase 7** | **全桌面产品验收与发版准备** | **10 人日** | 全团队 QA / 发布 | Phase 4, 5, 6 | macOS arm64 Bottom-Up 签名公证流水线、Windows x64 真机验包、5× 冷启 `<2.0s` 实测、6 视口 visual/axe 签批、PART 14 全量验收包 | `spctl` + Win 签名验真（未签包 fail-closed）；5× 冷启 `<2.0s`；500 标扫 `<5s`；axe 0 critical/serious；PART 14 100% 达标 |
| **合计** | **QuantPilot AI 2.0 GA** | **121 人日** | 双轨 ~14–16 周 | — | 完整桌面量化投研工作台 2.0 | 全部自动化门禁 + 真机实测证据链闭环 |

---

## 3. 分阶段详细任务书与硬性退出门禁

### Phase 0：债务隔离与安全基线（6 人日 · P0 阻塞门禁）

**核心目标**：在写下任何一行 2.0 新特性之前，物理清除 `V-01..V-08` 统计/会计红线漏洞、35 个前端死文件、19k+ LOC 云端 SaaS 残留，并建立 Alembic 迁移与 4 项独立复算 CI 铁闸。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P0-T1** | 清算 `V-01` / `V-03` / `V-04` 历史验证脏态 | 后端 | 1.0d | 一次性迁移降级 `rsi_reversion@v2` → `REVOKED_NON_REPRODUCIBLE`；验证表强绑定 `code_hash + indicator_manifest_hash + dataset_sha256`；订单表增 `execution_origin`（历史回填标 `BACKFILL` 禁入 Stage 11）；禁用 `shadow_fleet_benchmarks.json` 作为前向业绩展示 |
| **P0-T2** | 封堵 `V-07`（`RC-06`）与 `V-08`（撮合旁路） | 量化引擎 | 1.5d | **物理删除** `POST /api/signals/confirm-order`（`backend/api/signals.py:411`）；将 `cash_parking.py`、`robustness.py` 接入唯一 `backend/backtest/execution_model.py`；修复 `portfolio_backtester.py:251` 透传完整 `PortfolioSpec` 约束链（`cash_buffer`/`max_turnover`/`board_lot`），移除 `deployment_runner.py:174-180` 覆写全局风控上限代码 |
| **P0-T3** | `V-06` 四大独立复算脚本接入 CI PR Gate | 后端 / QA | 1.0d | 在 `.github/workflows/ci.yml` 增加离线确定性夹具作业，强制执行 `verify_indicators_independent.py`、`verify_backtest_independent.py`、`verify_ledger_independent.py`、`verify_factor_causality.py`；对现有因子结果默认挂 `EXPLORATORY_SURVIVORSHIP_BIASED` 并默认只展示 Long-Only 扣费净值 |
| **P0-T4** | 物理删除 35 个前端死文件、8 个云端 npm 依赖与 19k+ 云端残渣 | 前端 + 后端 | 1.5d | 删除 35 个不可达死文件（`11,312 LOC`）、8 个云端 npm 依赖（`better-auth`/`drizzle-orm`/`postgres`/`@upstash/*`/`@aws-sdk/client-s3`/`@mastra/core`/`resend`）、`cloudflare-quant-engine.mjs`（7,333L）、`cloudflare-edge-worker.mjs`（3,009L）、`frontend/src/{db,mastra,app/api/{auth,cron,mastra}}`、`backend/{sync,onchain,adapters}/`、`backend/storage/{parquet_lake,r2_client,edge_snapshot,showcase_pack}.py`、`backend/worker.py`；删除 31.17 MB 过期 Glacier 截图；按 `13` §5 归档旧文档 |
| **P0-T5** | 引入 Alembic 线性迁移与修订 `AGENTS.md` v2 | 后端 | 1.0d | 初始化 `backend/alembic/`（SQLite `render_as_batch=True` + 升级前 WAL-safe 备份与 SHA-256 校验）；升级 `AGENTS.md` 宪章（规则 #3/#5 明确 2.0 决策路径零主观 3D/6D 分，补充 4 脚本 CI 命令） |

**Phase 0 退出硬门禁（Exit Gates）**：
- [ ] `.github/workflows/ci.yml` 离线跑通全部 4 个 `verify_*.py` 脚本 **0 FAIL**（含篡改夹具负向测试退出码 `!= 0`）。
- [ ] `POST /api/signals/confirm-order` 请求返回 `404/410`；全仓 AST 扫描 0 处绕过 `execution_model.py` 的自定义 bps/佣金常数。
- [ ] `test_rc06_portfolio_constraint_parity.py` 断言 `consistency.same == true`。
- [ ] `scripts/check_indicator_singletons.py` 以 **0 豁免项**通过（`cloudflare-quant-engine.mjs` 18 处豁免彻底清零）。
- [ ] 数据库中 `VALIDATED` 且 `code_hash` 失配记录数 `== 0`，`BACKFILL` 订单计入 Stage 11 数 `== 0`。
- [ ] `frontend/package.json` 含 0 个云端 SaaS 依赖；`python3 scripts/security_scan.py` 全绿；`alembic upgrade head` 幂等通过。

---

### Phase 1：桌面工作台底座（16 人日）

**核心目标**：完成从「Next.js Standalone + 闲置 DuckDB + 网页卡片壳」向「`Electron 35 + Vite 6 + React 19 + TanStack Router SPA` + 瘦身 `--job-worker` Sidecar + 方向 C Hybrid Workbench `6+1` 壳」的架构跃迁。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P1-T1** | Next.js 15 → Vite 6 + React 19 + TanStack Router SPA 迁移 | 前端 | 5.0d | 建立 `@/lib/router` 薄适配层批量替换 67 处 `next/link`、24 处 `next/navigation`、16 处 `next/dynamic`；配置 `6+1` 规范路由与无损重定向别名（删 3 个客户端闪屏页）；删除 `next.config.mjs`、`app/api/qp/` 与 `stage_next_standalone.mjs`；FastAPI 新增 `/api/local/session` |
| **P1-T2** | Electron 35 `app://` 协议、无感 Token 注入与 `workspace-state.v2.json` | 桌面 | 3.0d | 注册特权协议 `app://quantpilot.local` 零拷贝托管 Vite `dist/`；`webRequest.onBeforeSendHeaders` 自动注入 `X-QuantPilot-Local-Token`（Renderer 不可读原始 Token）；`onHeadersReceived` 注入 CSP；移除 `nextProc` 双进程链路；落地 `workspace-state.v2.json`（主窗 + 最多 4 副窗 150ms 错峰恢复 + 多屏拔插自愈）；Electron 先 `<200ms` 亮骨架屏并行启 Sidecar |
| **P1-T3** | 退役 DuckDB、Sidecar 打包瘦身与 `PRAGMA user_version` 冷启加速 | 后端 | 3.0d | 将 `local_market_store.py` 13 处 `_duckdb_select` 替换为 `pl.scan_parquet().filter().select().collect()`；`.spec` 移除 `duckdb`、`plotly`(12.67M)、`PIL`(10.08M)、`botocore`(19.22M)、`psycopg2`(8.70M)、`ta`、`opentelemetry`，**明确保留 `lxml` 与 `skfolio+cvxpy-base+clarabel`**；重型库改为函数级惰性导入；`database.py` 切入 `PRAGMA user_version` 快路径 |
| **P1-T4** | 非阻塞 `--job-worker` 独立子进程与 0 孤儿双保险 | 后端 + 桌面 | 2.0d | `backend/jobs/runner.py` 升级双通道：`ThreadPool(max=2)` 跑 Polars/I/O，重回测/网格/ML/沙箱派生 `quantpilot-local-api --job-worker`（`os.nice(10)` / `BELOW_NORMAL`、SSE `/api/jobs/{id}/events`、取消 3s 超时 `SIGKILL`）；Python 内置 `--parent-pid` + `stdin EOF` Watchdog，Windows 接入 Job Object |
| **P1-T5** | 方向 C Hybrid Workbench 令牌统一、`6+1` 壳与全局快捷键注册中心 | 前端 | 3.0d | 升级 `frontend/src/styles/globals.css` 为方向 C 唯一深浅令牌（浅 `#F5F5F7`/`#FFFFFF`，深 `#0B0F17`/`#141923`/`#1C2331`），清除 229 处 `--glacier-*`、45 行深色 `!important` 与 `.5px` 字号；锁定 `44px` 顶栏（Web `52px`）、`56px ↔ 184px` 侧栏、`34/40px` 表格行高、常驻 `模拟模式 · 实盘关闭` 锁标；实现 `frontend/src/lib/keyboardRegistry.ts` 与 `?` 速查浮层；退役 6D 分并从主壳/排序清出 3D 主观分 |

**Phase 1 退出硬门禁（Exit Gates）**：
- [ ] `desktop/resources/` 含 **0 个 `node_modules` 文件**、**0 个 Next.js 进程**、**0 个 `duckdb` / `plotly` 二进制**；Vite 前端静态产物 **`< 8 MB`**。
- [ ] 冻结 Sidecar 实测 `yfinance` 拉取 **0 `ImportError: lxml`**；冷启感知首帧 `< 0.5s`，Sidecar 就绪 `< 1.5s`，Mac mini M4 空闲总 RSS **`<= 500 MB`**。
- [ ] `kill -9` Electron 主进程后 3 秒内系统进程表 **0 残留 Python 进程**；并发运行 2 个重型 `--job-worker` 期间单标 K 线接口 p99 **`<= 30 ms`**。
- [ ] Playwright 验证全部 `6+1` 路由与 5 组历史别名无损重定向、4 桌面 + 1 移动视口零横向溢出、顶栏恒 `44px`、侧栏仅 `56/184px`、`keyboardRegistry.test.ts` 0 快捷键碰撞。
- [ ] 静态检查全仓 `0` 处 `--glacier-*`、`0` 处 `bg-white` 硬编码覆盖补丁。

---

### Phase 2：金融数据与专业图表引擎（18 人日）

**核心目标**：落地 5 源 US-First 极简高信度免费数据栈、SEC 4 维 PIT 财务底座、26 列 `RAW` Parquet 仓库与 `<=5s` 本地 Polars 全池扫描，并以 `Lightweight Charts v5` 统一全站图表且彻底封死多窗与全终端回放未来泄露。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P2-T1** | 拆解 `gateway.py` 巨石与 5 源 US-First 核心数据栈 | 数据后端 | 4.5d | 拆分 4,722L `gateway.py`，10 个校验契约文件收口为 3 个；落地 5 核心源适配器（Alpaca Free 强制 `end <= now - 16min` + yfinance `auto_adjust=False`；SEC EDGAR `company_tickers_exchange` + `submissions` + `companyfacts`；US Treasury + CBOE CDN；Binance Vision 16 位微秒自适应+`.CHECKSUM` 验签 + Coinbase Public；可选 Massive Basic）；永久移除 Stooq 自动源；腾讯 A 股强制 `×100` 校验；FRED 强制打标 `ai_training_allowed=0` |
| **P2-T2** | `LocalMarketStore` 26 列 `BarIdentity v2` 与 Polars 分块扫描 | 数据后端 | 3.5d | 升级单标分区 `RAW` Parquet 至 26 列（补 `available_at_utc`、`session_type`：`RTH_AM_4H`/`RTH_PM_2H30M` 等）+ 派生 `derived_4h` 分区 + SQLite 唯一 `parquet_snapshot_manifests`；CI AST 禁止绕过 `LocalMarketStore.commit_bars()` 写 Parquet；解耦后台增量 `Sync`（`N=5` 重叠窗）与本地 Polars `Scan`（`<=100` 标/批分块）；补齐 `screener` 后端 `max_pb` 并删除前端重复过滤与 `FALLBACK_MARKETS` |
| **P2-T3** | `sec_xbrl_facts_pit` 四维时间模型与 YTD 差分单季还原 | 数据后端 | 2.5d | 落地 SEC XBRL 11 项 US-GAAP/IFRS 优先标签链、秒级 `acceptanceDateTime` 关联、比较期重复披露锁定 `first_available_at_utc` 防覆盖、Q2/Q3/Q4 YTD 差分还原与 `q4_restatement_mismatch` 置空保护；落地 `index_constituents_pit` 与 `survivorship_coverage_ratio` 计算 |
| **P2-T4** | 唯一 `QuantChartEngine (LWC v5)` 构建与退役 `recharts` | 前端图表 | 5.0d | 升级 `lightweight-charts@^5`；实现原生 Multi-Pane 副图（0 `chart.remove()`）、Canvas 2D `ISeriesPrimitive`（7 种持久化画线存 `chart_drawings`、PO3、SMC、Anchored VWAP、Volume Profile 标 `BAR_APPROXIMATION`、可选因果缠论图层、双向拖拽 Entry/SL/TP 计划线 + 右侧防重叠 Callout）；删除 `ChanlunChart.tsx`(2,044L) 与 `CandlestickChart.tsx`(1,014L)；将 12 个活跃 `recharts` 文件迁至 LWC v5 + `<200L` 令牌 SVG 原语并卸载 `recharts` |
| **P2-T5** | 全局 `ReplayBarrierContext`、3-Pane 几何硬约束与 `BroadcastChannel` 跨窗同步 | 前端图表 | 2.5d | 建立唯一 `ReplayBarrierContext`（严格 `available_at_utc <= replayCutoffUtc` 二分对齐，禁日期字符串跨周期联查）；落地 5 区 Fail-Closed 锁态（截断 SSE、拦截无 PIT 卡片显示遮罩、禁下单意图、Copilot 附参数记忆声明）；落地 `BroadcastChannel('qp_terminal_sync_v2')` 实现主窗双联（`1d+4h`/`4h+1h`）与最多 4 副窗 `<16ms` 十字线/标的/回放锁实时同步；实现 WS02 市场热力图/扫描与 WS03 四视口 `>=55%` 布局保护 |

**Phase 2 退出硬门禁（Exit Gates）**：
- [ ] 本地 721 标 Parquet 扫描（5 核心指标 + 3 策略）端到端 **`<= 5 s`**；500 标 × 5 年 100 标分块扫描 `<= 150 ms` 且子进程峰值 RSS **`<= 320 MB`**。
- [ ] `test_sec_pit_replay_accuracy.py` 通过：NVDA FY2025 `first_filed_date == 2025-02-26`、`as_of = 2025-06-01` 精准输出 `$130.497B`、FY2027 Q2/Q3 单季 OCF 差分误差 `< 0.01%`。
- [ ] `package.json` 含 `lightweight-charts@^5`、`0 recharts`、`0 echarts`；图层/副图/主题切换 `0` 次 `chart.remove()`；前后端 `indicators.ts` vs `quant_core/indicators.py` 跨语言误差 `< 1e-10`。
- [ ] 回放 E2E 断言主图/双图/副窗/指标/财报/Copilot 请求体中 **`0` 条 `available_at_utc > cutoff` 数据**；`1536×960`、`1440×900`、`1280×800`、`1024×768` 四视口实测 `centerWidth / viewportWidth >= 0.55` 且顶部 Chrome `<= 108px`。
- [ ] 5 核心源探针通过率 `>= 98%`、0 Stooq 自动调用；腾讯 A 股 `×100` 单测与禁止非 `LocalMarketStore` 写 Parquet 的 CI AST 守卫全绿。

---

### Phase 3：统一量化执行引擎、六表复式账本与 A09 机会中心（22 人日）

**核心目标**：终结 7 路回测、5 路账本、5 路告警、双注册中心、双沙箱与双优化器脑裂，以单一 `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot` 贯穿回测、扫描、图表、告警、影子盘与复盘六大消费端。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P3-T1** | 唯一 `StrategySpec v2` Schema、双层 IR 编译器与合并沙箱 | 量化引擎 | 5.0d | 落地唯一 `backend/strategy_spec/schema.py`（Pydantic v2，融合 `idea_card`、`indicator_bindings.unit`、锁 `NEXT_OPEN`、剥离硬编码 `slippage_bps` 与可变验证态）；实现 L1 声明式 `dsl_ast` 编译器（含 AST 白名单 + 量纲校验 + 因果前视扫描 + 自由度告警）与 L2 版本化因果原语（缠论/Kalman/PEAD）+ 唯一无凭据子进程沙箱；删除 `builtin_portfolio_adapters.py` 与旧 `ast_sandbox.py`；声明六端 `consumer_capabilities` |
| **P3-T2** | 单核双时钟 `quantpilot_engine_v2` 与 `ExecutionModel v2` | 量化引擎 | 6.0d | 构建 `backend/quant_engine/{kernel,clocks,ledger}.py`（`ReplayClock`/`LiveClock` 共用同一状态机，彻底消除 `PortfolioBacktester` `1d` 硬编码与 7 路并行回测）；升级 `ExecutionModel v2` 补齐 `15m/5m` 下级周期同根双触消歧（无下级周期回退 `CONSERVATIVE_STOP_FIRST`）、多币种 FX 折算、公司行动事件、借券费与加密资金费率；合并现有 16 内置策略 + 6 信号 + 36 形态为标准 `StrategySpec v2` |
| **P3-T3** | 唯一 6 表不可变复式账本与 `verify_ledger_independent.py v2` | 交易后端 | 5.0d | Alembic 建表 `accounts`（含 `CHECK (live_execution_locked_off = 1)`）、`ledger_orders`（含 `execution_origin`）、`ledger_fills`（Append-Only，零孤儿约束 + 三态归因 `ATTRIBUTED_STRICT`/`ATTRIBUTED_DEVIATED`/`UNATTRIBUTED(NULL)`）、`ledger_cash_events`、`position_lots`（含 A 股 T+1 锁与拆股）、`equity_snapshots`（含 `equity_complete` 与 `unvalued_positions_json`）；按 4 类 `book_type` 硬隔离并禁跨账本聚合；抽离 `ledger_audit_standalone.py` 升级 `verify_ledger_independent.py v2` 执行 5 项守恒校验；退役 5 套旧账本表与拆分 `execution_service.py`/`deployment_runner.py` |
| **P3-T4** | 统一 3 表机会/告警中心（A09 6 元组 + `Near` 引擎 + 双轨记分卡） | 后端 | 4.0d | 11+ 旧告警表收口至 `unified_signal_events`（A09 6 元组 `SHA256(consumer_id\|snapshot_id\|symbol\|timeframe\|bar_close_utc\|transition_type)`）、`signal_deliveries`、`signal_posterior_outcomes`；实现 `backend/quant_engine/proximity.py` ATR/量纲归一化 `evaluate_near`；硬隔离 `FORMAL`/`RESEARCH_OBSERVE`/`RISK_STOP`；实现双轨版本化记分卡（`v1_legacy_12bar` 只读归档 + `direction_multi_h_v2` 含动量基线与 `separatePairs>=30` Bonferroni-Wilson CI + `plan_outcome_1_5d_v2`）；7 个邮件模块合为 1 个可选本地通知器 |
| **P3-T5** | 单一 `skfolio` 组合优化器门面 | 量化引擎 | 2.0d | 收口 `backtest/validator.py` 与 `trading/portfolio_diagnostics.py` 双份代码至唯一 `backend/quant_core/portfolio_optimizer.py`（基于已装 `skfolio 1.15.10 + cvxpy-base + clarabel`，原生支持 `equal_weight`/`inv_vol`/`risk_parity`/`vol_target`/`hrp`/`herc`/`min_cvar`，含显式 `INFEASIBLE` 诊断与 `execution_model.py` 换手估算）；AST 守卫禁止其他模块直接导入 `skfolio` |

**Phase 3 退出硬门禁（Exit Gates）**：
- [ ] `test_ws04_ws05_ir_parity.py` 验证同一 `snapshot_id` 下回测第 $t$ 步候选集与机会中心扫出集 **`Jaccard == 1.0`**；`test_shadow_backtest_exact_parity.py` 验证影子盘与回测逐笔误差 **`< 1e-6`**。
- [ ] `test_a09_alert_idempotency.py` 验证同一 `bar_close_utc` 重放 100 次仅写 1 条事件、0 重复通知；`RESEARCH_DRAFT` 写 `FORMAL` 返回 HTTP 403；`test_near_proximity_determinism.py` 0 漂移。
- [ ] `verify_ledger_independent.py v2` 5 项守恒校验全绿；`test_unified_ledger_invariants.py` 断言跨 `book_type` 聚合返 400、`accounts.live_execution_locked_off == 1`、`SHADOW_VIRTUAL` 仅计 `FORWARD` 成交；`test_unattributed_isolation.py` 确认 `UNATTRIBUTED`/`ATTRIBUTED_DEVIATED` 0 污染策略统计。
- [ ] `portfolio_optimizer.py` 在冻结二进制中实跑 HRP/HERC/Min-CVaR 收敛且权重和误差 `< 1e-9`；CI AST 断言仅单文件导入 `skfolio`、全仓仅单套 `StrategySpec v2` 与单套沙箱。

---

### Phase 4：策略研究中心、科学因子实验室与死亡工程（18 人日）

**核心目标**：上线完整的 Priority 1–6 核心策略家族 + 免费数据诚实版 `H1-Free` PEAD、统一 Polars 因子实验室、12 阶段不可绕过验证流水线、零主观权重的客观体制适应性矩阵、`StrategyMortalityEngine` 与 WS04 8 步统一研究工作台。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P4-T1** | Priority 1–6 策略家族与 `H1-Free` PEAD 标准化实现 | 量化研究 | 4.5d | 按 `StrategySpec v2` 实现并冻结 `A1_TSMOM_EMA_ADX_SWING`、`B1_SWING_3_5D_ATR_MOMENTUM`、`C1_TREND_FILTERED_RSI_ZSCORE_MR`、`D1_TTM_SQUEEZE_AND_ORB_BREAKOUT`、`E1_CAUSAL_CHANLUN_AND_SWEEP_RECLAIM`（严格因果分型 `confirm_bar_idx = t`）、`F1_VWAP_CMF_CVD_RESONANCE`（标 `BAR_PROXY`/`REAL_DELTA`）；实现免费层 `H1-Free` PEAD（SEC `acceptanceDateTime` + 跳空 `>=1.5*ATR%` + `RVOL>=2.0` + 季节性随机游走 $\text{SUE}_{\text{RW}}$，缺预期时硬拒 `H1-Pro` 并引导 `H1-Free`）；按 Tier 2/3 规则开放 G（强制幸存者告警）/ J（`skfolio` 底座）/ I（Phase 3 研究态借券费估算） |
| **P4-T2** | 统一 Polars 因子实验室（`backend/factor_lab/`） | 量化研究 | 4.0d | 合并 20 因子与 12 因子为唯一 Polars 向量化算子引擎（`ts_*`/`cs_*` 静态禁负偏移）；落地 MAD 5σ 去极值、行业+对数市值 OLS 正交中性化（Fit-on-IS）、`NEXT_OPEN` 远期收益 Rank IC / ICIR / Newey-West HAC t-stat / 分位单调性 / 衰减曲线 / VIF（`>5` 拦截）/ Benjamini-Hochberg FDR 校正 / 1x & 2x 成本压力 / 融券费参数 / `survivorship_coverage_ratio < 95%` 顶栏告警；验证通过一键编译进 `StrategySpec v2` |
| **P4-T3** | 12 阶段 `UnifiedStrategyVerifier` 与客观 `Regime × Strategy` 矩阵 | 量化研究 | 3.5d | 扩展 S1–S12 至全部多标的/多周期策略（含强制 S2 前缀+未来扰动+预热稳定性、S4 Sealed Holdout Vault 污染锁、S5 Purged/Embargoed WFO、S6 2D 参数高原 `<=81` 格计入 `N_trials`、S7 强制消融实验、S8 2x/3x 成本+2% ADV、S9 Block Bootstrap+MC、S10 DSR+CSCV/PBO、S11 统一至 `SHADOW_VIRTUAL`、S12 签批）；落地因果 6 态 `RegimeClassifier v2` 与经验 Bayes 收缩配权（$n_r < 10$ 标 `INSUFFICIENT_EVIDENCE`） |
| **P4-T4** | `StrategyMortalityEngine`、事件级联冻结与 `research_kb` | 量化后端 | 2.5d | 实现 `DRAFT -> ... -> ACTIVE_CHAMPION -> WATCH_DEGRADED -> PAUSED_BY_GUARDIAN -> RETIRED_OBITUARY` 状态机与 M1–M6 定量触发器（含 3 日冷静期与单市场保底 1 策略护栏）；实现退役向 WS05 级联冻结（阻断新 `FORMAL`、未转计划标 `EXPIRED`、**100% 保留活跃持仓 `RISK_STOP`**、永久只读保留历史记分卡且 **`N_trials` 永不扣减**）；生成不可变 `StrategyObituary` 回写 `research_kb` 供受控 RD-Loop RAG 检索 |
| **P4-T5** | WS04 策略实验室与知识库前端工作区（`/strategy`） | 前端 | 3.5d | 构建固定顶部 **8 步统一研究轨**（消除旧 10 `LabTab` 嵌套）；普通模式（可视积木）与专业模式（Python V2 + 因子/高原/消融/体制矩阵）共享同一 `StrategySpec v2`；研究知识库与策略死亡墓志铭日志升格为一等入口；严守不增第 3 行横向页签，诚实展示验证通过率（`0/6` 不美化） |

**Phase 4 退出硬门禁（Exit Gates）**：
- [ ] Priority 1–6 + `H1-Free` 全部通过 S1（PIT）与 S2（`lookahead_flips == 0`、`future_perturbation_violations == 0`），尤其是 `E1` 因果缠论 0 重绘。
- [ ] `test_retirement_opportunity_cascade.py` 断言快照置 `RETIRED_OBITUARY` 后：0 新 `FORMAL`、未确认 `TRIGGERED` 变 `EXPIRED`、活跃持仓 `RISK_STOP` 仍正常发射、历史记分卡与 `N_trials` 前后严格相等。
- [ ] `verify_factor_causality.py` 全量覆盖统一 Factor Lab；任何 `< 10` 笔单元格与因子高 VIF 均被机械拦截；`ThresholdTamperingError` 阻止 AI/客户端篡改冻结门槛。
- [ ] 前端 WS04 通过 Playwright 布局合同校验（无 3 层横向嵌套页签，无主观 3D/6D 分）。

---

### Phase 5：AI 投研、合规路由与三表假设账本（15 人日）

**核心目标**：以“确定性金融引擎优先 + 强证据链 Copilot + 零合规/隐私漏洞”重塑投研闭环，打通 SEC 5Y/8Q 财报、同行可比、9 大前沿主题、本地零出境 Ollama、3 表不可变假设账本与 L1 `dsl_ast` 自然语言策略。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P5-T1** | 5Y/8Q 确定性财务引擎、Peer Comps 与 9 大主题 PIT 透镜 | 数据 + AI 后端 | 3.5d | `backend/research/financials_engine.py` 唯一读取 `sec_xbrl_facts_pit` 输出 5 年 / 8 独立季度标准化三表 + 本地 PIT 估值（PE/PS/PB/EV-EBITDA/FCF Yield）；吸收 `ai_veto.py` 压力测试至 `research/`；构建 Peer Comps（回放/历史态硬拦截 `pit_verified=false` 返 `NON_PIT_BLOCKED`）；落地 9 大统一规范主题 slug（`ai_datacenter`、`semi_equipment`、`memory_hbm`、`optical_interconnect`、`liquid_cooling_power`、`nuclear_grid`、`robotics_embodied`、`drones_autonomous`、`commercial_space`，锁 `is_discovery_only=true`） |
| **P5-T2** | 多模型 AI 路由、FRED 合规闸门与 `OllamaLoopbackGuard` | AI 安全后端 | 3.0d | 支持 Gemini / OpenAI 兼容 / 本地 Ollama；落地 `OllamaLoopbackGuard`（仅 `RUNTIME_MODE=="local_research"`、静态字面 `127.0.0.1:11434`、禁重定向、路径白名单 + `/api/tags` 指纹校验）；落地 `PrivacyEgressScrubber`（发往云端前硬剥离持仓/余额/密钥/本机路径，留存最近 10 次脱敏审计环）；落地 `macro_vintages_pit` 合规路由（云端 LLM & ML 强制 `WHERE copyright_class='PUBLIC_DOMAIN' AND ai_training_allowed=1`，硬拦截 FRED） |
| **P5-T3** | `EvidenceRef v2`、Post-Generation Verifier 与 3 表假设账本 | AI 后端 | 3.5d | 锁定唯一 `EvidenceRef v2` JSON 契约（含 `first_filed_date`/`available_at_utc`/`vintage_seq`/`derivation`/`pit_verified`/`copyright_class`/`ai_training_allowed`/`venue_scope`）；升级防幻觉后置校验器（无依据断言拒答或标未证实）；Alembic 建表 `investment_hypotheses`（含 `book_type`/`linked_snapshot_id`/`linked_opportunity_id`/`linked_plan_id`/`linked_trade_ids_json`/`frozen_judgment_hash`，原立论数据库级不可改）、`hypothesis_check_runs`、`hypothesis_postmortems`；升级 `InvalidationRule` DSL（删除 `SCORE_3D_BREACH`） |
| **P5-T4** | NL-to-Strategy L1 `dsl_ast` 6 级安全流水线 | AI + 量化引擎 | 2.0d | 自然语言仅可生成 L1 `dsl_ast`（**严禁 NL 产出任意 Python 代码**），强制过量纲校验（拦 `rsi_14 < 0.7`、`close > rsi_14`）、因果防前视、自由度告警与 2x 成本预检，永久锁 `lifecycle_stage="RESEARCH_DRAFT"` |
| **P5-T5** | WS03 右 Dock 财务/AI/假设面板与 WS01 Delta-First 今日工作台 | 前端 | 3.0d | 落地 WS03 Tab 1（客观体制+策略证据，0 主观分）、Tab 2（5Y/8Q 三表 + 公式点击溯源 + 回放遮罩）、Tab 3（AI 简报 + 证据引用抽屉 + 绿色 `本地 Ollama · 零数据外发` 徽章 + 回放参数记忆声明）、Tab 4（交易计划 + 3 表假设立论）；落地 WS01 今日工作台 Delta 水位线分诊流（计划失效 P0 / 新 `FORMAL` 机会 P1 / 自选结构变化 / 7 日事件与到期假设复盘） |

**Phase 5 退出硬门禁（Exit Gates）**：
- [ ] `test_macro_llm_compliance_gate.py` 断言发往任意外部云端 LLM 与 ML 管线的载荷中 FRED（`ai_training_allowed=0`）与 `THIRD_PARTY_RESTRICTED` 出现次数 `== 0`。
- [ ] `test_ollama_ssrf_and_egress_guard.py` 断言 `cloud` 模式拒绝 `127.0.0.1:11434`、`local_research` 拦截非授权端口/`169.254.169.254`/302 重定向、云端 Scrubber 0 私有账户与密钥泄漏。
- [ ] 修改已立论假设原文触发 `IMMUTABLE_THESIS_ERROR`；编辑盘后复盘不改变 `frozen_judgment_hash`；NL 生成含 `rsi_14 < 0.7` 或 `shift(-1)` 的策略 100% 在编译期被拦截，任何 NL 产出无法越权进入 `FORMAL`。
- [ ] WS01–WS03 主界面 DOM 回归断言 `0` 处主观 3D/6D 综合分标签。

---

### Phase 6：组合管理、交易复盘、系统设置与可选 VPS 插件（16 人日）

**核心目标**：完成 WS05 机会中心、WS06 隔离账本组合/复盘工作台、系统设置紧凑工具枢纽（含 A34 复式守恒沙箱恢复演练）及 100% 可选的 2c/2.5GB 轻量 VPS 单向冻结包插件。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P6-T1** | WS05 交易机会中心与双轨记分卡前端（`/opportunities`） | 前端 | 3.5d | 顶部压至 **最多 2 层紧凑横条**（视图切换+内联计数胶囊+新鲜度 / 单行筛选与看板列表切换，整改旧 4 层条）；实现 5 阶+2 终态生命周期（`Watch -> Near -> Triggered -> Plan -> Executed`）、`Near` 具体 ATR/量纲差距展示、版本锁定提醒管理、1-Click 带精确时间戳跳入 WS03 叠加计划线、以及双轨记分卡（`v1_legacy_12bar` 归档切换 + `v2_multi_h` + `plan_outcome_1_5d_v2`，`N<10` 隐藏胜率） |
| **P6-T2** | WS06 四账本隔离组合与 4 法配置工作室（`/portfolio` Sub-view A） | 前端 + 后端 | 4.0d | 顶栏互斥账本切换器（核心 3 交互账本 `local_paper` / `manual_imported` / `broker_readonly` + 独立只读 `shadow_virtual` 证明通道，严禁跨账本加总）；实现 CSV 成交导入与企业行为（分红/拆股/A 股 T+1/多币种 FX）向导（幂等 `external_fill_id` 去重，`UNVALUED` 诚实标 `equity_complete=0`）；落地 4 法研究配置工作室（`equal_weight`/`risk_parity`/`vol_target`/`hrp`/`min_cvar`，接入 `portfolio_optimizer.py` 与 `execution_model.py` 换手估算，强制 `INFEASIBLE` 诊断） |
| **P6-T3** | WS06 交易复盘、PnL 日历、MAE/MFE 与 1-Click 跳图（`/portfolio` Sub-view B） | 前端 + 后端 | 3.0d | 实现月度/日度 PnL 日历、逐笔回合 MAE/MFE 效率图、不可变原始判断快照（`frozen_judgment_hash`）与可编辑盘后笔记分离视图、三态归因贡献表（独立展示 `未归因` 行，禁事后篡改为 `ATTRIBUTED_STRICT`）、假设验真归因闭环与 1-Click 带 `replay_cutoff_utc` 跳回入场 K 线 |
| **P6-T4** | 系统设置枢纽（`/settings`）与 A34 守恒沙箱恢复演练 | 前端 + 后端 | 2.5d | 拆解 1,313L 旧设置页为左分类 + 右 6 大面板：数据源（严格绑定 5 核心源实测主备顺序，0 Stooq/0 Binance REST 默认）、本地存储与 **A34 沙箱恢复演练**（`SHA-256 -> PRAGMA integrity_check -> Schema 版本 -> ledger_audit_standalone 5 项守恒`，守恒失败硬禁用热替换并返 `422 LEDGER_CONSERVATION_FAILED`）、AI 路由与最近 10 次脱敏出境审计日志、只读券商与实盘硬锁、工作区预设与快捷键、可选 VPS 7 态心跳 |
| **P6-T5** | 可选 2c / 2.5 GB VPS 远程 Worker 单向插件（默认 `UNCONFIGURED`） | 后端 / 运维 | 3.0d | 实现 `FrozenWorkerBundle` 单向推送（SHA-256 内容寻址 + `Idempotency-Key`）+ 幂等结果拉取（`source=REMOTE_VPS`）+ 7 态诚实心跳；提供极简 `Caddy v2 + 1 FastAPI (MemoryMax=320M) + 1 systemd Worker (MemoryMax=1400M, POLARS_MAX_THREADS=2) + SQLite WAL` 部署模板（严禁 Next/PG/Redis/Celery）；API 准入硬门控对 `>100` 标多因子/重训练返 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA` |

**Phase 6 退出硬门禁（Exit Gates）**：
- [ ] WS05 顶部横条 `<= 2` 层；从机会卡与复盘成交 1-Click 跳转 WS03 均精准定位目标标的、周期与 `replay_cutoff_utc`。
- [ ] A34 沙箱恢复演练注入篡改现金 `0.05` 元与超卖夹具 DB，断言返回 `422 LEDGER_CONSERVATION_FAILED` 且原库字节级零触碰。
- [ ] 2c / 2.5 GB 容器限额压测：100 标定时同步+扫描+影子盘 0 OOM（RSS `< 950 MB`），超配 500 标重任务 100% 返回 `HTTP 422`，零双写 SQLite 同步路径。
- [ ] 未配置 VPS 时界面 0 远端噪音；配置后 7 态心跳与真实时间戳严格一致。

---

### Phase 7：全桌面产品验收、跨平台签名公证与发布门禁（10 人日）

**核心目标**：完成 Apple Silicon 与 Windows x64 真机安装、签名公证就绪、全部性能与离线/断网基准达标、6 视口视觉与无障碍签批，并通过 PART 14 全维度发布验收。

| 任务 ID | 任务名称 | 负责人/轨道 | 工期 | 关键改动与交付产物 |
| :--- | :--- | :--- | :---: | :--- |
| **P7-T1** | macOS arm64 Bottom-Up 签名公证流水线与 Windows x64 真机验证 | 桌面 / 发布 | 3.5d | 编写由内而外递归签名脚本（先签 `_internal/**/*.{dylib,so}` 再签 `quantpilot-local-api` 主二进制，最后 `electron-builder` 签 `.app` + `xcrun notarytool` + `stapler`）；配置 Windows 代码签名与真机安装包运行测试（含 Windows Job Object 0 孤儿实测）；未签名包继续保持 `INTERNAL_TEST_BUILD` fail-closed |
| **P7-T2** | 全量性能、离线飞行模式与稳定性基准压测 | QA + 后端 | 2.5d | 在已安装应用上复跑升级版验收脚本：5× 冷启（目标 `<2.0s` / 感知首帧 `<0.5s`）、空闲与峰值 RSS（`<=500 MB`）、30× 缓存切图（`<15ms`）、500/721 标本地 Polars 扫描（`<5s`）、重回测期间图表 API p99（`<30ms`）、断网飞行模式完整闭环（看图/回测/复盘/假设/重启持久化）、独立账本守恒 0 FAIL |
| **P7-T3** | 6 视口 × 深浅主题视觉、无障碍与 `reference_v3/` 审批同步 | 前端 + QA | 2.5d | 全 7 路由 × 6 视口（`1536×864`, `1440×900`, `1366×768`, `1280×800`, `1024×768`, `390×844`）× 深浅双主题实机截图，通过 `checklist.md` 自检、`@axe-core/playwright` 0 critical/serious 与 `directions.html` 对照，经正式审批后签入 `docs/design/approved/reference_v3/` 并更新 `pages.json` 与 `README.md` 截图 |
| **P7-T4** | OpenAPI 终态收口、安全扫描与 PART 14 终验签发 | 全团队 | 1.5d | 运行 `export_openapi.py` / `generate_ts_client.py` / `check_openapi_sync.py`、`security_scan.py`、`verify_bundle_hygiene.mjs`、全部后端 pytest + 4 独立复算脚本 + 前端 tsc/vitest/build/design/visual；填写并归档 PART 14 终验报告 |

**Phase 7 退出硬门禁（Exit Gates — 发布一票否决项）**：
- [ ] macOS arm64 与 Windows x64 真机安装验证通过；GA 包通过 `spctl --assess --type execute` 与 Windows 签名核验；`verify_bundle_hygiene.mjs` 0 密钥/0 测试框架泄露。
- [ ] 5× 安装包冷启均 **`< 2.0s`**（目标 `1.1–1.5s`）、空闲总 RSS **`<= 500 MB`**、DMG **`<= 265 MB`**、500 标本地扫描 **`< 5s`**。
- [ ] 全 7 页 × 6 视口 × 深浅主题 Playwright 布局合同、视觉回归与 `@axe-core/playwright`（0 critical/serious）100% 通过。
- [ ] PART 14 验收矩阵（详见 `15_independent_technical_validation_and_acceptance.md` §7）六大维度 100% 绿灯。

---

## 4. 关键迁移风险与回滚预案

| 风险项 | 影响阶段 | 触发信号 | 缓解与零损回滚方案 |
| :--- | :---: | :--- | :--- |
| **Next.js → Vite 迁移遗漏隐性路由/环境变量** | Phase 1 | E2E 路由跳转失败或白屏 | 保留 `@/lib/router` 兼容垫片单 PR 切换，全部 13 页路由与 5 组别名以 Playwright 自动化回归锁死；分支级原子合并，出问题秒级回退至 Phase 0 干净主干 |
| **SQLite 70 表 → ~30 表与 6 表复式账本升级异常** | Phase 3 | Alembic 迁移报错或守恒校验失败 | 沿用强制升级前 `sqlite3.Connection.backup()` + `.sha256` 落盘；迁移后自动跑 `ledger_audit_standalone`，任一失败自动 dispose 连接池、清 `-wal/-shm` 并回滚至升级前只读备份，历史旧表保留只读归档视图 1 个小版本 |
| **LWC v5 `ISeriesPrimitive` 多图高刷性能退化** | Phase 2 | Apple Silicon 双图拖动低于 50fps | 抽离独立帧率微基准，Anchored VWAP 与 Volume Profile 使用时间片分帧与视窗裁剪；`BroadcastChannel` 强制 `rAF` 60fps 节流 |
| **免费数据源上游改版或限流突增** | Phase 2–7 | 每日探针通过率 `< 95%` | 锁定 5 源极简栈将月维护税压至 `3–4 hr/mo`；每个核心域具备“1 主 + 1 备”切换契约与本地 `RAW` Parquet 离线兜底，绝不因上游抖动阻断本地研究 |
| **macOS PyInstaller 嵌套 `.dylib/.so` 公证被拒** | Phase 7 | `notarytool` 返回 `invalid signature` | 提前在 Phase 1 末尾运行一次内部公证干跑（Dry-Run），确认 Bottom-Up 递归签名与 entitlements 精确清单，绝不拖到 Phase 7 才首测 |
