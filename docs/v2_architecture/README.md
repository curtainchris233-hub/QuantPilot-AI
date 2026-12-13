# QuantPilot AI 2.0 — 个人 AI 量化投研工作台总架构蓝图

> **产品定位**：**QuantPilot AI 2.0 — Personal AI Investment Workbench（本地优先 · 统计诚实 · 证据驱动的个人系统化投研桌面工作台）**  
> **架构状态**：**Round 2 双评审团 31 项对抗仲裁锁定终稿（`ADR-01..ADR-15`）**  
> **交付状态**：**`v2.0.0` 已通过 7/7 GitHub Actions 全量 CI 并合并至 `main`**（产品入口与最新实机验证基准见根目录 [`README.md`](../../README.md)）  
> **安全与诚实底线**：真实资金实盘下单数据库级永久关闭锁死（`accounts.live_execution_locked_off = 1`）；零主观 3D/6D 拼盘总分主导决策；零未来函数（双时间戳 `available_at_utc` + `ReplayBarrierContext`）；零不可复现回测神话（Phase 0 先清 `V-01..V-08` 债务）。

---

## 1. 执行摘要（Executive Summary）

QuantPilot AI 2.0 彻底终结 1.x 阶段“全云端 SaaS + 边缘 JS 量化引擎 + 本地桌面壳 + Glacier/Apple 双视觉”的四重战略身份分裂，将整个产品收敛为**单一、零运维、离线优先（Local-First / Offline-First）的桌面级个人投研工作台**：

- **核心主战场**：美股高流动性标的 `1–5` 日波段投研（`1d / 4h` 定方向与结构，`1h / 15m` 择时与消歧），原生兼容港股、A 股与主流加密资产；每日主闭环围绕 **「今日 Delta 增量分诊 → 市场多策略与 9 主题发现 → 全视口证券研究终端 → 8 步策略实验室 → A09 交易机会中心 → 四账本隔离组合与假设复盘」** 无缝流转。
- **核心架构减法（消除负资产，单栈压倒拼装）**：
  1. **前端去 Next.js 化**：保留已加固的 `Electron 35` 安全壳，将桌面前端由 `Next.js 15 Standalone`（`154 MB / 4,030 文件 / 245 MB RAM`、0 个 Server Component）迁移至 **`Vite 6 + React 19 + TanStack Router` 纯 SPA**（`< 8 MB`，`app://quantpilot.local` 协议 + 主进程无感注入 Token）。
  2. **分析层去 DuckDB 化**：物理退役仅在 2 文件跑简单 `read_parquet` 且易引发 `708.5 MB` 双池峰值的 `_duckdb.abi3.so`（`48.34 MB`），统一为 **`SQLite WAL`（OLTP/PIT/账本）+ 单标分区 26 列 `RAW` Parquet + `Polars 2.2 + PyArrow 26`（`<=100` 标分块扫描）**。
  3. **全仓去云端 SaaS 化**：物理清除 `19,129+ LOC` 云端/边缘代码（含占全仓最后 18 处指标豁免的 `cloudflare-quant-engine.mjs` 7,333L）、`35` 个不可达前端死文件（`11,312 LOC`）与 `8` 个云端 npm 依赖；24/7 离机盯盘收敛为 100% 可选的 **2c / 2.5 GB VPS 单向冻结包插件**（默认 `UNCONFIGURED` 零噪音）。
  4. **引擎与账本多合一**：7 路回测/仿真收敛为单核双时钟 `quantpilot_engine_v2`；5 路账本脑裂收敛为 **6 表不可变复式账本**（按 4 类 `book_type` 硬隔离）；5 路告警收敛为 **3 表 A09 6 元组统一中心**；双旧图表 + `recharts` 收敛为 **`Lightweight Charts v5` 唯一 `QuantChartEngine`**。

### 关键实测基线（Mac mini M4 `v4.6.0`）→ 2.0 架构目标一览

| 维度 | `v4.6.0` 真机实测基线 | QuantPilot AI 2.0 硬目标 | 核心驱动决策 |
| :--- | :---: | :---: | :--- |
| **解包 `.app` / 安装包 `.dmg`** | `1.02 GB` / `350 MB` | **`~620–680 MB`** / **`~215–250 MB`** | 退 Next.js(-148M)、退 DuckDB(-48M)、排 `plotly/PIL/botocore/psycopg2`(-60~75M)，保留 `lxml` & `skfolio` |
| **空闲常驻总内存（RSS）** | `~750–850 MB` | **`<= 500 MB`**（目标 `420–500 MB`） | 消除独立 Node 进程(-245 MB) + 惰性导入重型科学库 |
| **5× 冷启动耗时（M4）** | `2.45–3.09 s`（首帧白屏） | **`< 2.0 s`**（目标 `1.1–1.5 s`，首帧 **`< 0.5 s`**） | Electron `<200ms` 骨架屏并行启 Sidecar + `PRAGMA user_version` 快路径 |
| **全市场 721 标扫描耗时** | `374–414 s`（30 标冷 64.5s） | **`<= 5 s`**（500 标分块峰值 RSS `<= 320 MB`） | 解耦后台增量 Sync 与纯本地 Polars `scan_parquet` + `--job-worker` 隔离 |
| **策略与账本机械可信度** | `0/6` 验真；4 验证脚本未入 CI；`/confirm-order` 存活 | **Phase 0 清零 `V-01..V-08`**；4 独立复算入 CI；0 主观分 | 单一 `StrategySnapshot` 六端同源 + 6 表复式账本 + A34 守恒恢复门禁 |

### 1.1 三大核心战略升级支柱（2.0 深度强化）

除锁定 `ADR-01..ADR-15` 底层技术栈外，2.0 架构明确强化以下三大不可妥协的产品与工程支柱：

1. **超越“简单打包”的桌面原生工作流七大支柱**（详参 [`03_desktop_runtime_and_tech_selection.md`](./03_desktop_runtime_and_tech_selection.md) §10、[`10_page_design_specifications.md`](./10_page_design_specifications.md) §1.5）：
   - 多标签（拖拽排序 / Pin / `⌘⇧T` 恢复关闭）与最多 `4` 个 `BroadcastChannel` 同步独立副窗；可调可存命名工作区（硬锁主图 `>=55%`、冷启精确复原）；`<= 15 ms` 本地 SQLite FTS5 全局搜索（`⌘K` / `/`）；聚焦与 IME 安全的键盘优先体系 + `?` 速查 + Electron 原生菜单栏；一等公民独立本地数据管理中心；真离线全闭环研究模式（含本地 Ollama）；全局顶栏本地任务中心抽屉（`--job-worker` 进度 / `SIGKILL` / `os.nice(10)` / 原生完成通知）。
2. **超越普通技术指标工具的持续可比较策略库（`StrategyComparisonRecord` 五维证据卡）**（详参 [`07_multi_strategy_and_factor_research.md`](./07_multi_strategy_and_factor_research.md) §9、[`10_page_design_specifications.md`](./10_page_design_specifications.md) §5.1）：
   - 将 Workspace 04 收敛于统一 `v_strategy_comparison_registry` 五维横向比较：**样本维度 · 成本维度 · 样本外表现 · 市场适应性（6 因果体制） · 前向模拟记录**，输出明确留存裁决（**`RETAIN 保留` / `WATCH 观察` / `DEMOTE 降权` / `RETIRED 淘汰`**），直接衔接诚实 `0/6 Validated` 基线与 `StrategyMortalityEngine`（`M1..M6` + `StrategyObituary`），让用户凭数月真实前向证据机械化决定“留谁、杀谁”。
3. **分层行情质量边界与零重构预埋付费适配接口契约**（详参 [`04_financial_data_sources_and_free_resources.md`](./04_financial_data_sources_and_free_resources.md) §8、[`02_system_architecture.md`](./02_system_architecture.md) §3.2）：
   - 诚实划定 **Tier 0 免费/官方层**（强于历史 `1d/4h/1h` 研究、SEC 4 维 PIT、官方宏观；物理受限于 IEX 仅占全美约 `2%–3%` 成交量、15m 延迟、`BAR_PROXY` 非逐笔订单流、零 OPRA 期权流）与 **Tier 1 授权个人/券商带权层**（全美 SIP、OPRA 期权流、L2/L3 盘口）边界；正视交易所授权与非专业成本现实，**现阶段 `$0` 零购买但已在 `backend/data_gateway/contracts.py` 预埋四大 Python Protocol 与 `CapabilityGateError` 零静默降级门禁**（缺授权源明确提示「预留接口未接入授权源」，绝不拿 IEX 或柱内代理冒充）。

---

## 2. 顶层架构决策总表（`ADR-01..ADR-15` · Round 2 仲裁锁定）

以下 15 项架构决策记录（ADR）完整囊括 [`cross_review_log.md`](./cross_review_log.md) 全部 31 项对抗仲裁与 Top-10 反膨胀一票否决结论，为 2.0 工程实现不可违背的红线：

| ADR 编号 | 决策主题 | 最终锁定架构裁决 | 明确否决 / 退役项 | 对应仲裁 |
| :---: | :--- | :--- | :--- | :---: |
| **ADR-01** | **桌面运行时与前端现代栈** | **Electron 35** 安全壳 + **Vite 6 + React 19 + TanStack Router** 纯 SPA（`app://quantpilot.local` + `onBeforeSendHeaders` 透明注入 Token）；Sidecar **保留 `lxml`**（`yfinance 1.8.0` 硬依赖），剔除 `plotly`/`PIL`/`botocore`/`psycopg2`/`ta`/`opentelemetry`；补齐 Apple Bottom-Up 签名公证与 Win 真机验证 | 淘汰 **Next.js 15 Standalone**（省 148 MB / 245 MB RAM）；2.0 否决重写 **Tauri v2**；删除 35 个死文件（11,312L）与 8 个云端 npm 依赖 | `1.1`, `1.2`, `8.0 #1/#2` |
| **ADR-02** | **本地单一主干与可选 2c/2.5GB VPS** | 桌面仓 100% 本地优先；公网展示仅限纯静态 `vite build` + 脱敏 JSON；**2c / 2.5 GB VPS 为 100% 可选单向插件**（`Caddy v2 + 1 FastAPI + 1 systemd Worker MemoryMax=1400M + SQLite WAL + Polars`），单向 `FrozenWorkerBundle` 推送 + SHA-256 幂等拉取 + 7 态心跳 + 超配硬返 `HTTP 422` | 物理清除 `19,129+ LOC` 云端/边缘代码（含 `cloudflare-quant-engine.mjs` 7,333L）；严禁 SQLite 双向同步；严禁在 2.5 GB VPS 部署 Next/PG/Redis/Celery/DuckDB | `1.3` |
| **ADR-03** | **解耦 Sync/Scan 与 `--job-worker` 隔离** | 物理拆分后台异步增量 `Sync`（`N=5` 重叠窗）与纯本地 Polars `Scan`（721 标 `<= 5 s`）；混合执行器：Polars/I/O 走 `ThreadPool(max=2)`，重回测/网格/ML/沙箱派发 `quantpilot-local-api --job-worker` 子进程（`os.nice(10)`、SSE 进度、3s 超时 `SIGKILL`、Parent Watchdog + Win Job Object 0 孤儿） | 禁止扫描热路径同步发起外网 HTTP 请求；淘汰单一进程内纯 `ThreadPoolExecutor` 导致的 GIL 卡顿 | `1.4` |
| **ADR-04** | **SQLite WAL 控制面与 Alembic 迁移** | 锁定 **SQLite WAL**（实测 `1,906 w/s, 15,247 r/s, 0.63 ms p99`）为唯一 OLTP/元数据/PIT/Manifest 库；引入 **Alembic** 线性迁移 + `PRAGMA user_version` 启动快路径 + 升级前 WAL-safe 备份与 SHA-256 校验；70 表收敛至 ~28–32 张核心表 | 淘汰 1,762L `database.py` ad-hoc `ALTER TABLE` 反射与本地端 135 处 PG 方言分支 | `2.2`, `2.3`, `7.1`, `7.3` |
| **ADR-05** | **5 源 US-First 极简免费数据栈** | Phase 1–2 收敛 **5 个高信度免费核心源**（Alpaca Free + yfinance、SEC EDGAR、US Treasury + CBOE CDN、Binance Vision 16 位微秒自适应 + Coinbase Public、可选 Massive Basic），月维护税压至 `<= 3–4 hr`；实施策略 × 数据三档门禁；免费版 PEAD 改写为 `H1-Free`（`acceptanceDateTime` + 跳空 + `RVOL` + $\text{SUE}_{\text{RW}}$）；强修腾讯 A 股 `×100` 单位 | 永久移出失效的 **Stooq** 自动源；拒绝 Phase 1 铺开 20+ 爬虫源；拒绝 AGPL-3.0 OpenBB 作为核心依赖；严禁在无卖方预期数据时伪造 `H1-Pro` | `2.1`, `8.0 #9` |
| **ADR-06** | **退役 DuckDB → Polars 2.2 + 26 列 `RAW` Parquet** | 物理移除 `_duckdb.abi3.so`（`48.34 MB`），统一列式分析于 **Polars 2.2 + PyArrow 26**（`<=100` 标分块扫描，峰值 RSS `<= 320 MB`）；锁定**单标年度分区 `RAW` Float64 Parquet** + **26 列双时间戳 `BarIdentity v2`**（含 `bar_start/end/available_at_utc`、`session_type`）+ SQLite 唯一 Manifest + CI AST 封锁 `LocalMarketStore.commit_bars()` 单写入口 | 根除 `708.5 MB` DuckDB+Polars 双内存池陷阱；淘汰旧 `parquet_lake.py` 与多标混合分区；消除外部 v1 写手版本回退漏洞 | `2.2`, `2.3` |
| **ADR-07** | **单一 `skfolio` 组合优化器门面** | 保留已打包验真的 **`skfolio 1.15.10 + cvxpy-base + clarabel`（`5.08 MB`）**，收口至唯一 `backend/quant_core/portfolio_optimizer.py`（全支持 HRP/HERC/NCO/Min-CVaR/Ledoit-Wolf，显式 `INFEASIBLE` 诊断）；排除 `plotly` 立省 `12.67 MB`（净减重 `7.59 MB`）；贯通同一 `PortfolioSpec` 约束修复 `RC-06` | **坚决否决 `Riskfolio-Lib`**（省 `+60–100+ MB` 打包膨胀）；消除 `validator.py` 与 `portfolio_diagnostics.py` 双份重复调用 | `3.1`, `7.1` |
| **ADR-08** | **统一 `StrategySpec v2` 六端同源与 A09 中心** | 合并唯一 Pydantic v2 `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot (SHA-256)` 与单核双时钟 `quantpilot_engine_v2`；L1 `dsl_ast`（含静态量纲+因果审计，为 NL 唯一允许产出）+ L2 版本化因果原语 + 唯一沙箱；按范式声明六端消费能力；3 表 A09 6 元组幂等告警 + AST 确定性 `Near` + 双轨记分卡 + `StrategyMortalityEngine` 退役联锁（保留 `RISK_STOP` 与 `N_trials`） | 废除 7 路并行回测、3 份冲突 Spec、双注册中心、双沙箱、`builtin_portfolio_adapters.py` 与 11+ 旧告警表；禁止硬编码 `slippage_bps` 与私有 `filter_closed_bars` | `3.2`, `5.1`, `5.2`, `5.3`, `5.4` |
| **ADR-09** | **科学诚实、Phase 0 清债与零主观综合分** | 设不可跳过的 Phase 0 清零 `V-01..V-08`（降级 `rsi_reversion@v2`、隔离 `BACKFILL`、删 `/confirm-order`、统 `cash_parking`/`robustness` 至 `execution_model.py`、4 独立复算脚本入 CI、诚实示 `0/6`）；全站主界面与决策路径**彻底清除 3D/6D 主观总分**，改用「客观体制 + 策略规则证据 + 可核验硬指标分位」三元组；同步修订 `AGENTS.md` v2 | 物理退役 6D 主观分；永久禁止 3D 分进入选股排序/策略/信号/WS03 Tab 1 与假设证伪；严禁调低冻结 12 阶段门槛 | `3.3`, `3.4`, `8.3`, `8.0 #4/#5` |
| **ADR-10** | **6 表不可变复式账本与未归因硬隔离** | 终结 5 路脑裂，锁定 **6 表不可变复式账本**（`accounts`、`ledger_orders`、`ledger_fills`、`ledger_cash_events`、`position_lots`、`equity_snapshots`）按 4 类 `book_type`（`SHADOW_VIRTUAL / LOCAL_PAPER / MANUAL_IMPORTED / BROKER_READONLY`）物理隔离 + DB 级 `CHECK (live_execution_locked_off = 1)`；三态归因（`ATTRIBUTED_STRICT / ATTRIBUTED_DEVIATED / UNATTRIBUTED(NULL)`）；`verify_ledger_independent.py v2` 强制接入 CI 与桌面 A34 恢复演练 | 退役 5 套旧账本表；禁止跨 `book_type` 资产加总；禁止手工/偏离成交污染策略死亡评估或事后伪造归因 | `7.1`, `7.2`, `7.3`, `8.0 #6` |
| **ADR-11** | **确定性 AI 投研、合规路由与 3 表假设账本** | 财务引擎唯一消费 `sec_xbrl_facts_pit`（4 维时间模型 + 秒级 `acceptanceDateTime` + 防比较栏覆盖 + YTD 差分还原 5Y/8Q）；非 PIT 数据在回测/回放硬拦截；9 大规范主题 slug 锁 `is_discovery_only=true`；云端 LLM/ML 硬阻断 FRED（`ai_training_allowed=0`）；`OllamaLoopbackGuard`（仅 `local_research` + 字面 `127.0.0.1:11434` 零重定向）+ `PrivacyEgressScrubber`；唯一 `EvidenceRef v2` + 3 表不可变假设账本 | 禁止 AI 独立重解析 XBRL；禁止 FRED 进 ML/云端 LLM；禁止开放任意端口 `localhost:{port}`（封堵本机 SSRF）；禁止 NL 生成任意 Python 代码或跳过 `RESEARCH_DRAFT` | `6.1`, `6.2`, `6.3`, `6.4` |
| **ADR-12** | **唯一 `QuantChartEngine (LWC v5)` 与指标镜像** | 全站升级 **`lightweight-charts@^5`** 构建唯一 `QuantChartEngine`（原生多副图 + `ISeriesPrimitive` 7 画线/PO3/SMC/AVWAP/VP/可选因果缠论/拖拽计划线）；Phase 2 彻底退役 `recharts`（时序迁 LWC v5，柱/占比图迁 `<200L` 令牌 SVG 原语）；前端 `indicators.ts` 作为离线/回放镜像受 `<1e-10` 黄金测试锁死 | 删除 `ChanlunChart.tsx`（2,044L）与 `CandlestickChart.tsx`（1,014L）；**一票否决引入 ECharts**；切图层 `0` 次 `chart.remove()` | `4.1`, `8.0 #3` |
| **ADR-13** | **全局 `ReplayBarrierContext` 与多窗同步** | 建立跨主图/双联（`1d+4h`/`4h+1h`）/副窗（上限收窄 `6 -> 4`）/右 Dock/底 Dock/Copilot 的统一 `ReplayBarrierContext`（严格 `available_at_utc <= cutoff` 二分对齐）；同源 `BroadcastChannel('qp_terminal_sync_v2')` `<16ms` 跨窗同步十字线与回放锁；5 区 Fail-Closed 锁态 + 常驻披露 LLM 预训练参数记忆局限 | 禁止按 `YYYY-MM-DD` 跨周期匹配；Phase 1–2 不做主窗四联；回放态禁止 SSE 流入、禁止非 PIT 展示、禁止模拟下单意图 | `4.3`, `4.4`, `8.0 #8` |
| **ADR-14** | **方向 C Hybrid Workbench 唯一视觉令牌** | 锁定 **Direction C（Hybrid Workbench）**（Apple 桌面外壳 × 终端细线停靠数据平面）：浅色 `#F5F5F7/#FFFFFF/#0071E3`，深色唯一锁定 `#0B0F17/#141923/#1C2331/#0A84FF`；三处玻璃白名单不变；全色对满足 WCAG 2.2 AA；`prototype/directions.html` 保留 A/B/C 三方向真数据对照 | 彻底清零 229 处 `--glacier-*`、45 行深色 `!important` 补丁、`.5px` 半像素字号、嵌套卡中卡与彩色左边框 | `8.1`, `8.0 #10` |
| **ADR-15** | **`6+1` 桌面 IA、几何常量与零冲突快捷键** | 升级为 **`6+1` 桌面导航与规范路由**（`/`, `/market`, `/stock/:symbol`, `/strategy`, `/opportunities`, `/portfolio` + `/settings`），TanStack Router 承接 5 组无损重定向；锁定 **`44px` 顶栏**（终端顶部总高 `<=108px`）、**`56px ↔ 184px` 两态侧栏**、`34/40px` 行高、四桌面视口主图 **`>=55%`**、WS05 顶部 **`<=2` 层**；唯一 `keyboardRegistry.ts` 消灭全部 9 组键位碰撞 | 废除 1.x `5+1` 隐藏研究入口与 3 个闪屏跳转页；废除 `56px` 顶栏与 `48/64/168/176px` 碎片宽度；废除 WS05 4 层水平条与 WS04 3 层嵌套页签 | `4.2`, `8.2`, `8.4`, `8.0 #7` |

---

## 3. 全套 2.0 架构交付物总索引（Clickable Index）

### 3.1 十五份核心设计文档 + 仲裁总录

| 编号 | 交付物文档（点击直达） | 覆盖领域与核心内容摘要 |
| :---: | :--- | :--- |
| **01** | [`01_product_positioning_and_competitors.md`](./01_product_positioning_and_competitors.md) | 2.0 产品定位、15 款全球标杆竞品（TradingView/TrendSpider/Koyfin/Composer/Finviz/Fiscal.ai/TIKR/TradeZella/QuantConnect 等）深度拆解、护城河与商业化边界 |
| **02** | [`02_system_architecture.md`](./02_system_architecture.md) | QuantPilot AI 2.0 端到端系统总架构、分层拓扑、离线优先状态机、预埋数据能力门禁与进程安全边界全景 |
| **03** | [`03_desktop_runtime_and_tech_selection.md`](./03_desktop_runtime_and_tech_selection.md) | Option B 选型论证、`app://` 协议、零孤儿双保险、macOS/Win 签名公证与**超越“简单打包”的桌面原生工作流七大核心支柱** |
| **04** | [`04_financial_data_sources_and_free_resources.md`](./04_financial_data_sources_and_free_resources.md) | 26 项免费源与 9/9 实机探针、5 源 US-First 栈、SEC 4 维 PIT、FRED 合规路由，以及**分层行情质量边界、交易所授权成本现实与 `contracts.py` 预埋适配接口契约** |
| **05** | [`05_local_database_and_storage_spec.md`](./05_local_database_and_storage_spec.md) | SQLite WAL + Alembic 线性迁移、26 列 `BarIdentity v2` 单标 `RAW` Parquet 仓库、Polars 2.2 分块扫描（退役 DuckDB）、6 表复式账本与 3 表假设账本 DDL |
| **06** | [`06_unified_quant_engine_spec.md`](./06_unified_quant_engine_spec.md) | 单核双时钟 `quantpilot_engine_v2`、`StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot` 六端同源、`ExecutionModel v2`、单一 `skfolio` 优化器与 A09 信号中枢 |
| **07** | [`07_multi_strategy_and_factor_research.md`](./07_multi_strategy_and_factor_research.md) | 10 大策略家族目录、统一 Polars Factor Lab、12 阶段验证、客观 `Regime × Strategy` 矩阵、`StrategyMortalityEngine` 与**持续可比较策略库（`StrategyComparisonRecord` 五维证据卡）** |
| **08** | [`08_ai_investment_research_system.md`](./08_ai_investment_research_system.md) | 确定性 5Y/8Q SEC 财务引擎、Peer Comps、9 大前沿主题 PIT 透镜、Gemini + `127.0.0.1:11434` Ollama 零 SSRF 路由、`PrivacyEgressScrubber`、`EvidenceRef v2`、3 表假设账本与 L1 `dsl_ast` NL-to-Strategy |
| **09** | [`09_information_architecture.md`](./09_information_architecture.md) | `6+1` 桌面导航架构、规范路由与 5 组无损重定向别名、强类型跨页深链协议、`workspace-state.v2.json` 5 大预设与 `BroadcastChannel` 4 副窗因果同步 |
| **10** | [`10_page_design_specifications.md`](./10_page_design_specifications.md) | 方向 C 令牌与几何常数、桌面原生七大支柱 UI 落点、`QuantChartEngine (LWC v5)`、`ReplayBarrierContext`、零冲突 `keyboardRegistry.ts` 与全站 6 工作区（含五维策略库与本地数据管理中心）完整 13 项规格 |
| **11** | [`11_high_fidelity_design_and_prototype.md`](./11_high_fidelity_design_and_prototype.md) | 方向 A/B/C 三视觉方向量化评测、WCAG 2.2 AA 对比度审计、高保真交互原型说明与 4 条黄金端到端测试链路 |
| **12** | [`12_vps_and_local_collaboration.md`](./12_vps_and_local_collaboration.md) | 100% 可选 2 核 / 2.5 GB RAM VPS 远程 Worker 架构（零 SQLite 双写、`FrozenWorkerBundle` 单向推送、SHA-256 幂等拉取、7 态心跳、2,560 MB 内存预算与 `HTTP 422` 过载保护） |
| **13** | [`13_code_refactoring_and_migration_inventory.md`](./13_code_refactoring_and_migration_inventory.md) | PART 2.2 全仓 15 模块代码实证审计、Reuse/Refactor/Replace/Retire 迁移总矩阵（含 35 死文件清单）、`V-01..V-08` 策略验证债务隔离台账与 PART 2.4 文档权威退役清单 |
| **14** | [`14_phased_development_plan.md`](./14_phased_development_plan.md) | Phase 0 – Phase 7 可执行研发任务书（121 人日 / 双轨 ~14–16 周）、Mermaid 依赖 DAG、每阶段硬性退出门禁与零停机回滚预案 |
| **15** | [`15_independent_technical_validation_and_acceptance.md`](./15_independent_technical_validation_and_acceptance.md) | Mac mini M4 真机 5× 冷启/30× 切图/独立账本验证、DuckDB vs Polars vs Pandas 与 SQLite WAL 实测、9/9 免费数据源探针台账、2c/2.5GB 负载上限与 PART 14 六大支柱 36 项验收矩阵 |
| **仲裁** | [`cross_review_log.md`](./cross_review_log.md) | Round 2 对抗式交叉评审 Panel A（Pairs 1–4）+ Panel B（Pairs 5–8）全部 31 项五段式正式裁决与 Top-10 反膨胀一票否决核查全记录 |

### 3.2 高保真交互式桌面原型（可直接用浏览器打开验收）

> **首批深度原型与工程落地优先级**：高保真验收与 Phase 2 实施优先打透日常最高频的三核心工作区闭环——**① 今日工作台（`/`）· ② 证券研究终端（`/stock/:symbol`）· ③ 策略实验室与持续可比较策略库（`/strategy`）**，同步贯通桌面原生工作流七大支柱（多标签/任务中心抽屉/本地 FTS5 搜索/本地数据管理中心），其余工作区（市场发现、机会中心、组合复盘、系统设置）完整衔接同一套方向 C 令牌与数据契约。

| 原型入口 | 定位与验收用途 |
| :--- | :--- |
| [`prototype/index.html`](./prototype/index.html) | **QuantPilot AI 2.0 锁定方向 C（Hybrid Workbench）高保真交互式桌面工作台原型**（重点精雕首批三大核心屏：**今日工作台 · 证券研究 · 策略实验室五维对比库**，同步覆盖全 `6+1` 工作区切换、Light/Dark 与 CN/US 涨跌色、客观证据三元组无主观分、本地任务中心抽屉、`ReplayBarrier` 回放体验与快捷键速查） |
| [`prototype/directions.html`](./prototype/directions.html) | **三视觉方向透明对照原型（Direction A Apple Pro / Direction B Terminal / Direction C Hybrid Workbench [官方锁定]）**，使用同一套去主观分 NVDA + 宏观 + 策略实证真数据，支持一键瞬切方向、深浅主题与涨跌配色 |

---

## 4. 文档权威层级（PART 2.4 — 防多文档漂移规则）

任何后续开发者或 AI Agent 在仓库内开展编码、重构或文档维护时，**必须严格服从以下四级权威优先级**（完整逐文件处置表见 [`13_code_refactoring_and_migration_inventory.md`](./13_code_refactoring_and_migration_inventory.md) §5）：

1. **Tier 1（最高权威 · 唯一架构与工程宪章）**：
   - `AGENTS.md`（同步升级至 2.0 宪章：保留计算口径与 Apple 设计纪律，升级规则 #3/#5 为“零主观综合分·全证据驱动”，纳入 4 项独立复算 CI 门禁）
   - `docs/v2_architecture/`（本目录全部 15 份文档、`README.md` 与 `cross_review_log.md`；如分卷间出现微差，以 `cross_review_log.md` 与本 `README.md` 的 `ADR-01..ADR-15` 为最终仲裁）
2. **Tier 2（有效专题支撑规范）**：
   - `README.md`（重写为 2.0 本地优先桌面工作台入口）、`docs/README_GUIDELINES.md`、`docs/PO3结构位说明.md`、`docs/design/references/apple-liquid-glass/`、以及同步升级至 2.0 方向 C 与 `6+1` 路由后的 `docs/design/approved/`（`pages.json`、`布局合同.md`、`验收清单.md`、`reference_v3/`）。
3. **Tier 3（只读历史档案 — 严禁作 2.0 架构依据）**：
   - `docs/ROADMAP.md`、`docs/HANDOFF_2026-12-12.md`、`docs/UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md`、`docs/REFACTOR_CLOUDFLARE_LOCAL_DATA_PLAN.md`、`docs/PRODUCT_REBUILD.md`、`docs/V45_*.md`、`docs/V46_*.md`、`docs/audit/`、`docs/qp38/`、`docs/qp50/`、`docs/design/approved/{S4-*,实施记录}.md`（按 Phase 0 迁入 `docs/archive/`）。
4. **Tier 4（已退役 / 物理删除 — 严禁引用或恢复）**：
   - `docs/NEXT_IMPROVEMENT_PLAN.md`（全云端 SaaS 公开站规划）、`docs/DEPLOYMENT.md`（全云端部署旧指引）、`docs/UI_UX_DESIGN_SPEC.md`（废弃 Glacier Glass 10 页规范）、`docs/GEMINI_顾问提示词.md`、`docs/design/approved/{README.md,仓库规则补充.md,reference/}` 与 `docs/screenshots/01–33*.png`（31.17 MB 过期 Glacier 截图）。

---

## 5. 按角色快速阅读路线

- **项目负责人 / 架构评审**：本 `README.md` → [`cross_review_log.md`](./cross_review_log.md) → [`14_phased_development_plan.md`](./14_phased_development_plan.md) → 打开 [`prototype/index.html`](./prototype/index.html) & [`prototype/directions.html`](./prototype/directions.html) 交互走查。
- **桌面与前端工程师**：[`03_desktop_runtime_and_tech_selection.md`](./03_desktop_runtime_and_tech_selection.md) → [`09_information_architecture.md`](./09_information_architecture.md) → [`10_page_design_specifications.md`](./10_page_design_specifications.md) → [`13_code_refactoring_and_migration_inventory.md`](./13_code_refactoring_and_migration_inventory.md)（Phase 0–2 清理与迁移）。
- **数据、量化引擎与 AI 工程师**：[`04_financial_data_sources_and_free_resources.md`](./04_financial_data_sources_and_free_resources.md) → [`05_local_database_and_storage_spec.md`](./05_local_database_and_storage_spec.md) → [`06_unified_quant_engine_spec.md`](./06_unified_quant_engine_spec.md) → [`07_multi_strategy_and_factor_research.md`](./07_multi_strategy_and_factor_research.md) → [`08_ai_investment_research_system.md`](./08_ai_investment_research_system.md)。
- **独立 QA / 发布守门人**：[`13_code_refactoring_and_migration_inventory.md`](./13_code_refactoring_and_migration_inventory.md) §4（`V-01..V-08`）→ [`15_independent_technical_validation_and_acceptance.md`](./15_independent_technical_validation_and_acceptance.md)（实测基准 + PART 14 六大支柱 36 项硬门禁）。
