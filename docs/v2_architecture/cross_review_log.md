# QuantPilot AI 2.0 — Round 2 对抗式交叉评审仲裁总录（Cross-Review Arbitration Log）

> **文档角色**：QuantPilot AI 2.0 架构治理与冲突裁决唯一权威记录（合并 Panel A Pairs 1–4 与 Panel B Pairs 5–8，共 **31 项正式架构仲裁** + **Top-10 反膨胀一票否决核查**）  
> **裁决基线**：基于全仓代码实测审计（`backend/` 158,281 LOC、`frontend/src/` 125,674 LOC、`desktop/` 4,099 LOC、冻结 Sidecar `_internal/` 体积拆解、M4 实机基准与 `scripts/verify_ledger_independent.py` 源码核验）及全部 Round 1 专题草案综合仲裁  
> **最高裁决原则**：**事实压倒设想、单栈压倒拼装、统计诚实压倒漂亮曲线、可维护性压倒过度设计**  
> **效力范围**：本文档所有“最终推荐”与“验证门禁”均为 QuantPilot AI 2.0 不可违背的架构红线；全部 2.0 分卷设计文档（包括 [01_product_positioning_and_competitors.md](./01_product_positioning_and_competitors.md)、[02_system_architecture.md](./02_system_architecture.md)、[03_desktop_runtime_and_tech_selection.md](./03_desktop_runtime_and_tech_selection.md)、[12_vps_and_local_collaboration.md](./12_vps_and_local_collaboration.md) 及其他分卷）必须与本总录保持 100% 一致。

---

## 0. 全局锁定主架构决策（Master Architecture Lock）

经 Round 2 双评审团对抗审查与最终统合，QuantPilot AI 2.0 锁定以下 **6 条全站不可变更基线**（并同步消弭 Panel A 与 Panel B 草案间的 4 处细节口径微差）：

| 架构域 | 最终锁定方案 | 明确否决 / 退役项 | 核心量化收益与红线 |
| :--- | :--- | :--- | :--- |
| **桌面运行时（Option B）** | **Electron 35** 安全壳（`desktop/main/`）+ **Vite 6 + React 19 + TanStack Router** 纯桌面 SPA（`app://quantpilot.local`）+ 瘦身 Python Sidecar（`quantpilot-local-api` + `--job-worker` 独立子进程，`os.nice(10)` 与 3 秒强杀） | 淘汰 **Next.js 15 Standalone**；否决 v2.0 重写 **Tauri v2**；物理清除 `19,129+ LOC` 云端 SaaS/Edge JS 引擎与 `35` 个前端死文件 | 省 `~245 MB` RAM、`~148 MB` 未压缩前端（`-3,990` 文件）；**保护 `lxml`（`yfinance 1.8.0` 硬依赖）**，剔除 `plotly`/`PIL`/`botocore`/`psycopg2`/`ta`/`opentelemetry`/`scs`/`osqp` 及 `_duckdb.abi3.so` |
| **本地数据与分析栈** | **SQLite WAL**（唯一 OLTP/元数据/PIT/Manifest 库）+ **单标分区 Float64 `RAW` Parquet**（26 列 `BarIdentity v2`）+ **Polars 2.2 + PyArrow 26**（按 `<=100` 标分块 `scan_parquet`） | **物理退役 `_duckdb.abi3.so` (`48.34 MB`)**；淘汰多标混合 `part-*.parquet` 与旧 `parquet_lake.py`；永久移除 `Stooq` 自动源 | 根除 `708.5 MB` DuckDB+Polars 双内存池陷阱；单标查询 `0.62 ms`，500 标×5 年全扫 `68.7 ms`；721 标本地扫描 `<=2–5s`；Phase 1–2 收敛 5 核心 US-First 免费源 |
| **图表引擎** | 唯一 **`TradingView Lightweight Charts v5`**（`QuantChartEngine`）+ `<200 LOC` 零依赖 SVG 原语 | 删除 `ChanlunChart.tsx`（2,044L）与 `CandlestickChart.tsx`（1,014L）；**一票否决 ECharts**；**Phase 2 彻底退役 `recharts`** | 60fps 零 `chart.remove()`；原生多副图 + 7 类逻辑坐标持久化画线；副窗上限收窄为 **`4`** 并经 `BroadcastChannel` 同步十字线与回放锁 |
| **组合优化器与策略核** | 保留已打包验真的 **`skfolio 1.15.10 + cvxpy-base + clarabel`（`5.08 MB`）**收口于单一 `backend/quant_core/portfolio_optimizer.py`；唯一 `StrategySpec v2 -> CompiledStrategyIR -> StrategySnapshot` | **坚决否决 `Riskfolio-Lib`（`+60–100+ MB`）**；清除 `plotly`（省 `12.67 MB`，净减重 `7.59 MB`）；清出 6D/3D 主观综合分 | 覆盖 HRP/HERC/NCO/Min-CVaR/Ledoit-Wolf；AI 仅可产出 L1 `dsl_ast`（强制量纲+因果校验+`RESEARCH_DRAFT` 隔离）；6 表不可变复式账本终结 5 路脑裂 |
| **导航、视觉与交互** | **方向 C（Hybrid Workbench）**；**`6+1` 桌面 IA**（`今日 /`、`市场 /market`、`研究 /stock/:symbol`、`策略 /strategy`、`机会 /opportunities`、`组合 /portfolio` + `设置 /settings`） | 废除 1.x `5+1` 隐藏研究入口；废除 `56px` 顶栏与 `48/64/168/176px` 碎片侧栏；清除 229 处 Glacier 残留与 45 行 `!important` 补丁 | **`44px` 统一顶栏**、**`56px / 184px` 两态导航轨**、四桌面视口主图宽度硬保底 **`>=55%`**、零冲突 `keyboardRegistry.ts`、主界面全面改用「客观体制 + 策略证据 + 硬指标分位」 |
| **可选 2c / 2.5 GB VPS** | **100% 非强制插件（Phase 3）**：去中间件栈（`Caddy v2 + 1 FastAPI + 1 systemd Worker MemoryMax=1400M + SQLite WAL + Polars`），单向冻结包推送 + SHA-256 幂等拉取 | 严禁双向 SQLite 同步；严禁部署 Next.js / PG / Redis / Celery / DuckDB；严禁在 2.5 GB 节点跑 500+ 标多因子/ML | 默认 `UNCONFIGURED`（`仅本机运行`）零界面噪音；超配硬返 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`；7 态诚实心跳；数据库级硬锁 `live_execution_locked_off = 1` |

> **跨评审团微差统合说明**：
> 1. **组合优化器（3.1 vs 7.1）**：统一锁定保留已装已验真的 `skfolio 1.15.10 + cvxpy-base + clarabel`（`5.08 MB`），在单一门面 `backend/quant_core/portfolio_optimizer.py` 托管并排除 `plotly`（省 `12.67 MB`），不另造无 `skfolio` 实现亦不引入 `Riskfolio-Lib`。
> 2. **DuckDB 取舍（2.2 vs 8.0 Veto #2）**：已正式拍板物理退役 `_duckdb.abi3.so`（`48.34 MB`），不再保留“二选一”悬念。
> 3. **左侧导航轨宽度与四视口主图 `>=55%`（4.2 vs 8.4）**：统一锁死两态全局导航轨 **`56px / 184px`**（彻底废除 `48px` 特例），在 `WS03` 终端默认折叠至 `56px`；通过微调 `1280×800` 右栏默认宽为 `308px`，实算 `1280 - 56 - 200 - 308 = 716px`（占整屏 **`55.9%`** / 终端区 **`58.5%`**），全四桌面视口 100% 满足 `>=55%` 红线。
> 4. **无损路由重定向机制（1.1 vs 8.2）**：因桌面前端已从 Next.js 迁至 Vite 6 + TanStack Router，5 组历史路由别名重定向由 **TanStack Router 路由层**统一实现（零闪屏），不再依赖 Next.js 配置。

---

## 1. 全部 31 项核心架构仲裁速查总表

### Panel A（Pairs 1–4：基础运行时、数据湖仓、量化引擎与图表终端）

| 编号 | 对抗组 | 冲突议题 | 最终架构裁决 | 阻断级别 |
| :-: | :--- | :--- | :--- | :-: |
| **1.1** | Pair 1 | Next.js 15 Standalone vs Vite 6 + React 19 SPA（含 Sidecar `lxml` 纠偏） | **采用 Vite 6 SPA + 删除 Next.js**；先删 35 个死文件与 8 个云依赖；**保留 `lxml`（`yfinance 1.8.0` 硬依赖）**，剔除 `plotly`/`PIL`/`botocore`/`psycopg2`/`ta`/`opentelemetry` | P0 |
| **1.2** | Pair 1 | Electron 35 vs Tauri v2 | **2.0 锁定 Electron 35**（复用 4k LOC 安全壳与 Chromium 视觉基线）；补齐 Apple/Win 签名公证；Tauri 留作 v2.5+ 可选 | P0 |
| **1.3** | Pair 1 | Cloudflare 展示站解耦 & 2c/2.5GB VPS 可选性 | **物理清除仓库内 19,129+ LOC 云端 SaaS/JS 量化引擎**；展示站仅允许纯静态 `vite build` 导出；2c/2.5GB VPS 定位 100% 可选单向冻结包插件 | P0 |
| **1.4** | Pair 1 | 721 标的扫描延迟（`374s → <=15s`）与 `--job-worker` 隔离 | **强制解耦「在线同步 Sync」与「本地扫描 Scan」**；本地 Polars 扫 Parquet 压至 `<=2–5s`；CPU 重任务走 `--job-worker` 独立子进程 | P0 |
| **2.1** | Pair 2 | `\$0` 免费数据源栈 vs 10 大策略家族需求 & 维护税控制 | **Phase 1–2 收敛 5 个 US-First 核心源**（维护税压至 `<=3–4 hr/mo`）；策略×数据三档门禁；改写免费版 PEAD；永弃 Stooq、修腾讯×100、禁 FRED 进 ML/LLM | P0 |
| **2.2** | Pair 2 | DuckDB vs Polars 职责边界 & `708.5 MB` 双内存池陷阱 | **从桌面与 VPS Sidecar 退役 `_duckdb.abi3.so` (`48.34 MB`)**，统一 OLAP 于 **Polars 2.2 + PyArrow 26** + OLTP 于 **SQLite WAL**；物理根除 `708.5 MB` 双池峰值 | P0 |
| **2.3** | Pair 2 | `BarIdentity`（25 vs 26 列）、Parquet 分区与 `SnapshotManifest` 双轨 | **锁定「单标分区 `RAW` Parquet」+「26 列双时间戳 `BarIdentity v2`」+「SQLite 唯一 Manifest」+「`LocalMarketStore.commit_bars()` 单写入口」** | P0 |
| **3.1** | Pair 3 | 组合优化器：`skfolio` vs `Riskfolio-Lib` vs `scipy` | **否决 `Riskfolio-Lib`**；唯一收敛至已装已验真 **`skfolio 1.15.10`（含 `cvxpy-base`+`clarabel` 仅 `5.08 MB`）**，排除 `plotly` 回收 `12.67 MB` | P0 |
| **3.2** | Pair 3 | `StrategySpec v2 -> CompiledStrategyIR` 表达边界与多份 Schema 冲突 | **合并为唯一 Pydantic v2 Schema**；AI 仅可产出 L1 `dsl_ast`（量纲+因果审计）；缠论/Kalman/PEAD 挂为 L2 版本化因果原语；按范式声明六端消费能力 | P0 |
| **3.3** | Pair 3 | 清除主观 3D/6D 分出交易/排序路径 vs `AGENTS.md` #3/#5 | **物理退役 6D 分**；**3D 分永久禁入排序/选股/信号/Tab 1**，过渡期仅作废弃只读摘要并遵守 `scoreBands.ts`，同步升级 `AGENTS.md` v2 宪章 | P0 |
| **3.4** | Pair 3 | `V-01..V-08` 历史验证债务与 `0/6 Validated` 现状 | **Phase 0 硬前置清债**：降级 `rsi_reversion@v2`、隔离回填单、删 `/confirm-order`、修 `RC-06`/`cash_parking`、4 独立复算脚本入 CI、诚实显示 `0/6` | P0 |
| **4.1** | Pair 4 | 图表引擎统一：`LWC v5` vs `v4.2.3`、退役 `ChanlunChart`/`recharts` 与指标归属 | **升至 `lightweight-charts v5`** 构建唯一 `QuantChartEngine`；删 `ChanlunChart`/`CandlestickChart`；**禁 ECharts，Phase 2 彻底退役 `recharts`**；明确前后端指标镜像分工 | P0 |
| **4.2** | Pair 4 | 3-Pane+Bottom-Dock 四视口 `>=55%` 主图宽度与 Chrome 压缩 | **方向 C 令牌 + 3-Pane 结构**：压缩顶栏至 `<=108px`（融合顶栏 `44px` + 单行工具带）、全局轨 `56px` 下锁四视口 Center `>=55%` 总宽（1024px 左栏默认玻璃抽屉） | P0 |
| **4.3** | Pair 4 | 主窗内联分屏（`1d+4h`）vs Electron 独立撕出副窗口 | **主窗双联为主，副窗上限由 6 收窄至 4**；Phase 1–2 不做主窗四联；跨窗经同源 `BroadcastChannel` 实时同步十字线与 `replayCutoffUtc` | P1 |
| **4.4** | Pair 4 | 全终端回放防未来函数契约（含 AI 参数记忆诚实边界） | **单一 `ReplayBarrierContext`（`available_at_utc <= cutoff`）**：阻断 SSE/下单、未支持 PIT 模块 Fail-Closed 挂锁遮罩、常驻披露 LLM 预训练参数记忆局限 | P0 |

### Panel B（Pairs 5–8：策略与机会闭环、AI 投研合规、复式账本与全站设计）

| 编号 | 对抗组 | 冲突议题 | 最终架构裁决 | 阻断级别 |
| :-: | :--- | :--- | :--- | :-: |
| **5.1** | Pair 5 | `CompiledStrategyIR` + `StrategySnapshot` 六端同源、A09 去重与信号三类隔离 | 废除 3 份冲突 Spec，移除硬编码 `slippage_bps` 与内嵌验证态；WS05 仅调 `UnifiedRuntimeDispatcher` + `select_closed_bars`；A09 6 元组幂等去重；`FORMAL / RESEARCH_OBSERVE / RISK_STOP` 硬隔离 | P0 |
| **5.2** | Pair 5 | `Near`（条件接近）确定性定义与防漂移机制 | `backend/quant_engine/proximity.py` 直接由 `entry_long` AST 推导量纲归一化距离（价格 `0.50 ATR` / 振荡 `0.05` / 比值 `0.15`）；硬前置门未过永不为 `NEAR`；仅闭合 K 线持久化并归 `RESEARCH_OBSERVE` | P1 |
| **5.3** | Pair 5 | 策略自动退役（`StrategyMortalityEngine`）与机会/记分卡级联联动 | 建立状态联锁矩阵：`PAUSED`/`RETIRED`/`REVOKED` 硬阻断新 `FORMAL` 发射、自动过期未确认机会、**100% 保持活跃持仓 `RISK_STOP` 激活**、永久只读保留历史记分卡且 `N_trials` 永不扣减 | P0 |
| **5.4** | Pair 5 | 历史 12-bar `hit` 与 `1/3/5/12`-bar 纯方向 + `1–5d` 计划结果双轨共存 | 双轨 Cohort 版本化模型：Track 1（`v1_legacy_12bar` 只读归档绝不混算 + `v2_multi_h` 含动量基线与 `separatePairs>=30` 置信区间）+ Track 2（`1–5d` 计划走 `ExecutionModel v2`）；`N<10` 禁显胜率 | P1 |
| **6.1** | Pair 6 | SEC 5Y/8Q、Peer Comps 与 9 大主题透镜 PIT 铁律收敛 | 财务引擎直消费 `sec_xbrl_facts_pit` 4 维时间模型（秒级 `acceptanceDateTime` + 防比较栏覆盖初报日 + YTD 差分校验）；回测/回放硬拦截 `pit_verified=false`；锁定 9 大主题唯一 canonical slug | P0 |
| **6.2** | Pair 6 | 宏观数据进入 LLM/ML 上下文的合规路由（Tier A vs FRED AI 禁令） | 强制元数据合规闸门：`WHERE copyright_class='PUBLIC_DOMAIN' AND ai_training_allowed=1` 放行官方 Tier A；FRED/ALFRED 标 `ai_training_allowed=0`，100% 拦截出 ML 与外部云端 LLM，仅限本地图表与 Ollama 零出境推理 | P0 |
| **6.3** | Pair 6 | 本地 Ollama Loopback SSRF 白名单与三层隐私出境守卫 | `OllamaLoopbackGuard` 6 条红线：仅 `local_research` 激活、静态解析字面量 `127.0.0.1`、默认锁 `11434`、禁重定向、路径前缀+指纹预检；`PrivacyEgressScrubber` 剥离私密资产/密钥/本机路径并保留最近 10 次脱敏审计 | P0 |
| **6.4** | Pair 6 | `EvidenceRef v2` 与 `investment_hypotheses` 3 表统一契约 | 锁定唯一 `EvidenceRef v2`（含 PIT/版权/衍生公式/快照哈希）与 3 表假设账本（吸纳账本/交易联动列与不可篡改 `frozen_judgment_hash`，统一状态机并删除 `SCORE_3D_BREACH`） | P0 |
| **7.1** | Pair 7 | 终结 5 路账本脑裂 — 统一 6 表不可变复式账本与单一 `execution_model.py` | 物理删 `/confirm-order`、修 `RC-06`/`cash_parking`；收敛至 6 表不可变复式账本（`SHADOW_VIRTUAL / LOCAL_PAPER / MANUAL_IMPORTED / BROKER_READONLY` 硬隔离 + DB 级 `live_execution_locked_off=1`）；单一 `skfolio` 优化器门面 | P0 |
| **7.2** | Pair 7 | `“未归因”` 在手工成交、导入账本与复盘归因中的全链路契约 | 锁定三态归因（`ATTRIBUTED_STRICT / ATTRIBUTED_DEVIATED / UNATTRIBUTED(NULL)`）；仅 `ATTRIBUTED_STRICT` 计入策略记分卡与死亡引擎；严禁事后将手工单篡改为 `ATTRIBUTED_STRICT` | P0 |
| **7.3** | Pair 7 | `verify_ledger_independent.py v2` 升格为强制 CI 门禁与 A34 恢复门禁 | 面向统一 6 表实施 5 项零引擎依赖财务守恒断言；4 独立复算脚本强制接入 `.github/workflows/ci.yml`；嵌入桌面 A34 沙箱恢复演练（不守恒硬返 `422 LEDGER_CONSERVATION_FAILED` 禁替换原库） | P0 |
| **8.0** | Pair 8 | Agent 12 Top-10 反膨胀一票否决全站核查 | 捕获 6 处 `BLOCK` + 4 处 `CONDITIONAL`（含 ECharts 苗头、Next/云依赖膨胀、WS05 4 层水平条、Settings 误列被 451 封锁主源、229 Glacier 残留与 9 组快捷键碰撞），全部完成强制返工锁死 | P0 |
| **8.1** | Pair 8 | 官方视觉方向锁定（A vs B vs C）与深浅令牌唯一化 | 锁定 **方向 C（Hybrid Workbench）**；浅色 `#F5F5F7/#FFFFFF/#0071E3`，深色唯一锁定 `#0B0F17/#141923/#1C2331/#0A84FF`；三处玻璃白名单不变；Round 4 `directions.html` 仍输出 A/B/C 三方向真数据对照 | P0 |
| **8.2** | Pair 8 | 导航信息架构拍板（`5+1` vs `6+1`）与无损路由别名 | 锁定 **`6+1` IA 与规范路由**（`/`, `/market`, `/stock/:symbol`, `/strategy`, `/opportunities`, `/portfolio`, `/settings`）；删除 3 个闪屏跳转页，由 TanStack Router 统一承接 5 组无损重定向 | P0 |
| **8.3** | Pair 8 | 全站主界面彻底移除主观综合评分（3D/6D） | 全站主工作区、列表与 `directions.html` 清除主观拼盘总分，替换为 **Evidence Triad（客观体制 + 策略规则证据 + 可核验硬指标分位）**；旧 3D 接口标记 `DEPRECATED_LEGACY_DIGEST` | P0 |
| **8.4** | Pair 8 | 统一桌面骨架尺寸、数据密度与零冲突全局快捷键契约 | 全站顶栏 **`44px`**（Web `52px`）、导航轨仅 **`56px ↔ 184px`**、表格行高 **`34px / 40px`**；建立唯一真源 `frontend/src/lib/keyboardRegistry.ts` 消灭全部 9 组跨页键位碰撞 | P0 |

---

## 2. Panel A 详细裁决（Pairs 1–4）

### Pair 1：产品架构 × 桌面架构

#### 仲裁 1.1：Next.js 15 Standalone 留存 vs 迁移至 Vite 6 + React 19 SPA（兼纠 Sidecar `lxml` 打包误杀）

- **分歧点**：初稿审计与产品稿默认保留 `Electron + Next.js`，而桌面架构稿与视觉规范主张彻底迁移至 `Vite 6 + React 19 + TanStack Router` 纯 SPA 并移除独立 Node 进程；另桌面稿初案提议在 PyInstaller `excludes` 中移除 `lxml`（`9.07 MB`）。
- **事实依据**：
  1. 全仓扫描 `frontend/src/`（321 文件）：`188` 个 `"use client"`、**`0` 个 `"use server"`**，全部 13 页 100% 客户端渲染；桌面端 Next.js Standalone 唯一作用仅为 `frontend/src/app/api/qp/[...path]/route.ts`（742L）本地反代。
  2. 解包 `.app`（`1.02 GB`）中 `next-standalone` 占 **`154 MB`（`4,030` 文件）**，独立 Node 进程空载耗 **`~245 MB` RAM**；且实测已泄露 `playwright` (`12.7M`)、`esbuild` (`22M`)、`typescript` (`9.1M`)、`@img` (`18M`，0 处 `next/image`)、`@mastra` (`14M`)、`drizzle` (`7.8M`) 进桌面包，并在 Linux CI 诱发 `React #418` 水合错误。
  3. 迁移面高度有限（`67` 处 `next/link`、`24` 处 `next/navigation`、`16` 处 `next/dynamic`、`13` 页路由），且其中 **35 个文件（`11,312 LOC`）为 0 可达死代码**、**`generated/openapi.ts`（`12,345 LOC`）0 引用**。
  4. **Sidecar 实测纠偏**：`backend/.venv` 与 `_internal/` 核验确认 **`yfinance 1.8.0` 硬依赖 `lxml>=4.9.0`**；而 `plotly` (`12.67 MB`)、`PIL` (`10.08 MB`)、`botocore` (`19.22–25 MB`)、`psycopg2` (`8.70 MB`)、`ta`、`opentelemetry` 在本地研究路径为 **0 业务调用**。
- **成本对比**：

| 方案 | 工程工期 | 体积与内存收益 | 运行时与维护风险 |
| :--- | :---: | :--- | :--- |
| Option A（保留并裁剪 Next.js Standalone） | 3–5 人日 | DMG 仅降 ~40 MB；仍白耗 `~245 MB` RAM | 双进程 + 双端口 + `ELECTRON_RUN_AS_NODE` + `node_modules` hack 持续脆弱 |
| **Option B（先清死代码 → 迁 Vite 6 SPA + `app://` 协议）** | **6–8 人日** | 解包 **`-148 MB`（`-3,990` 文件）**，DMG `-48 MB`，RAM **`-245 MB`** | 低–中；永久消除 SSR 水合 Bug；Token 由主进程透明注入 |

- **最终推荐**：强制采纳 **Option B**，按严格三步执行：(1) 物理删除 35 个不可达死文件（`11,312 LOC`）、8 个云端 SaaS npm 依赖（`better-auth`/`drizzle-orm`/`postgres`/`@upstash/*`/`@aws-sdk/client-s3`/`@mastra/core`/`resend`）及 `frontend/src/{db,mastra,app/api/{auth,cron,mastra}}`；(2) 通过 `@/lib/router` 薄适配层 + Electron `app://quantpilot.local` + `onBeforeSendHeaders` 注入 `X-QuantPilot-Local-Token` 完成 Vite 6 + TanStack Router 迁徙；(3) `backend/quantpilot_local.spec` 精确排除 `plotly`/`PIL`/`botocore`/`boto3`/`psycopg2`/`ta`/`opentelemetry`（及仲裁 2.2 退役的 `duckdb`），**严禁排除 `lxml`**。
- **验证门禁**：(1) 打包产物 `desktop/resources/` 含 `0` 个 `node_modules` 文件、`0` 个 Next.js 进程，前端静态产物 `< 8 MB`；(2) M4 空闲总 RSS `<= 500 MB`；(3) 冻结 Sidecar 中 `yfinance` 实机拉取 `0` `ImportError: lxml`；(4) `tsc --noEmit` + `vitest` + Playwright `test:design` 全绿。

#### 仲裁 1.2：Electron 35 vs Tauri v2

- **分歧点**：激进方案（Option C）提议用 Tauri v2（Rust + OS WebView）重写桌面壳以压降体积与内存；桌面架构与视觉体系主张 2.0 保留 Electron 35。
- **事实依据**：
  1. 解包 `.app`（`1.02 GB`）中 `python-sidecar` 占 **`605 MB` (59.5%)**，Electron 占 `244 MB` (24.0%)，Next 占 `154 MB` (15.1%)。换 Tauri 后因 Sidecar 不变，DMG 仍达 `~145–175 MB` 且冷启仍卡在 Python 侧车。
  2. 现有 `desktop/`（`4,099 LOC`）已具备单实例锁、`safeStorage` fail-closed、`sandbox + contextIsolation`、白名单 IPC、多屏拔插恢复（`recoverVisibleWindowBounds`）、副窗 `backgroundThrottling: false` 与进程组零孤儿退出。
  3. Tauri v2 存在三大硬伤：三端 WebView（`WKWebView`/`WebView2`/`WebKitGTK`）在 `backdrop-filter` 与中文亚像素渲染分裂，破坏 Playwright Chromium 基线；`WKWebView` 对非聚焦副屏图表强行节流 `rAF`；引入 Rust 形成三语言栈且与 PyInstaller 嵌套 `.dylib/.so` 公证冲突高发。
  4. 当前 `.dmg` 为未签名 `INTERNAL_TEST_BUILD`，Windows/Linux 安装包尚未真机实测。
- **成本对比**：保留 Electron 35 + Vite 6 仅需 4–5 天补齐工作区持久化与签名脚本，DMG `~215–245 MB`、空闲 RAM `~420–500 MB`、三端视觉 100% 一致；重写 Tauri v2 需 **35–55 人日**，边际仅省 ~70 MB DMG / ~120 MB RAM 却破坏多屏不降帧与视觉一致性。
- **最终推荐**：**2.0 坚定锁定 Electron 35（否决 Tauri v2 重写）**，将研发精力投入两项高 ROI 交付：(1) **Electron 异步首帧启动**（`<200ms` 展示 Vite 骨架屏，后台并行启动惰性导入 Sidecar，感知首帧 `<0.4s`、数据就绪 `<1.3s`）+ Python `Parent-PID / stdin EOF` Watchdog + Windows Job Object 实现跨平台 0 孤儿；(2) **正式签名公证流水线**（macOS Bottom-Up 深度签 `.dylib/.so` → 主二进制 → `.app` → `xcrun notarytool`；Windows 签名证书与真机验证；未签名维持 `INTERNAL_TEST_BUILD` fail-closed）。
- **验证门禁**：(1) Apple Silicon 与 Windows x64 真机冷启 `<= 1.5s`（首帧 `<0.5s`）；(2) `kill -9` 主进程后 3 秒内 `0` 残留 Python 进程；(3) 公开 GA 构建通过 `spctl --assess --type execute` 与 SmartScreen 签名校验。

#### 仲裁 1.3：Cloudflare 展示站解耦与 2c/2.5GB VPS 远程 Worker 可选性

- **分歧点**：仓库同时残留 Vercel+Supabase+Mastra 代码、Cloudflare+Railway+Neon 云端文档、CF Named Tunnel+Supabase 方案与本地桌面版；产品初稿仍提及 `"Cloudflare + Railway + Neon"` 轻配套，而桌面架构稿主张彻底剥离云端 SaaS 栈，公网展示仅走纯静态 Vite，离机需求归入可选 `2c/2.5GB VPS` 单向插件。
- **事实依据**：`frontend/cloudflare-quant-engine.mjs`（`7,333 LOC`，全仓唯一 `18` 处指标真源豁免）、`frontend/cloudflare-edge-worker.mjs`（`3,009 LOC`）、`backend/storage/{edge_snapshot,showcase_pack,r2_client}.py`（`1,838 LOC`）、`backend/sync/`（`1,214 LOC`）、`backend/worker.py`（`1,238 LOC`）、`frontend/src/{db,mastra}`（`1,196 LOC`）合计 **`19,129+ LOC`** 污染桌面仓。去掉 Next/PG/Redis/Celery/DuckDB 的 `2c/2.5GB VPS`（`Caddy v2 + 1 FastAPI + 1 systemd Worker MemoryMax=1400M + SQLite WAL + Polars`）可稳定承载 `<=100` 标的同步/提醒/影子盘与 `<=50` 标小回测（RSS `~350–950 MB`）。
- **最终推荐**：(1) **QuantPilot AI 2.0 唯一主干 = 本地优先离线桌面端**，物理清除主仓内 `19,129+ LOC` 云端 SaaS / JS 量化引擎及 `backend/onchain/`、`backend/adapters/`，清零全部 18 处指标真源豁免；(2) **公网展示站彻底解耦**，仅通过 `vite build` 纯静态包 + 脱敏预计算只读 JSON 部署至 Cloudflare Pages（`\$0` 零边缘计算逻辑）；(3) **2c/2.5GB VPS 远程 Worker 定位 100% 可选 Phase 3 插件**，死守“零双写 SQLite + 单向 `FrozenWorkerBundle` 推送 + SHA-256 幂等拉取 + 7 态诚实心跳 + 超配 `HTTP 422` 拒收”五条红线。
- **验证门禁**：(1) `scripts/check_indicator_singletons.py` **0 豁免项**通过；(2) 主仓 `package.json` 含 `0` 个云端 DB/Auth/Mastra 依赖；(3) 断网飞行模式全功能闭环通过；(4) VPS 模拟 `2.5 GB` 限额压测 0 OOM、超配 100% 返 `HTTP 422`。

#### 仲裁 1.4：721 标的扫描延迟（`374s → <=15s`）与 `--job-worker` 进程隔离对齐

- **分歧点**：现网 721 标全池扫描耗时 **`374–414 秒`**，而 M4 实测 Polars 本地扫 500 标×5 年仅 **`68.7 ms`**；现网 `backend/jobs/runner.py` 采用进程内 `ThreadPoolExecutor(max_workers=2)` 导致重回测抢占 GIL 阻塞图表接口且无法强杀死循环。
- **事实依据**：`374s` 中 >96% 耗时来自串行/低并发在线 HTTP 拉取与逐标 Pandas 计算；纯本地 Parquet + Polars 721 标端到端扫描可压在 **`1–4 秒`**。
- **最终推荐**：强制物理拆分 **「行情增量同步（Sync）」** 与 **「本地策略/选股扫描（Scan）」**：(1) `POST /api/screener/scan` 与 `POST /api/engine/strategies/batch-scan` 默认 100% 消费本地 Parquet 快照（Polars `scan_parquet` 按 `<=100` 标/批执行），严禁在扫描热路径发外网 HTTP，并返回每标 `snapshot_as_of_utc` 与 `missing_symbols`；(2) 行情更新改为独立异步 Sync 任务（`N=5` 天重叠窗增量补拉、限速、断点续传与取消）；(3) 双通道任务执行器：释放 GIL 的 Polars 扫描走 `ThreadPool(max=2)`；重型回测/参数高原/LightGBM/Python 沙箱全部派生 `quantpilot-local-api --job-worker` 独立子进程（`os.nice(10)`、SSE 推流、取消超时 3 秒 `SIGKILL`、重启自动 `INTERRUPTED_BY_RESTART`）。
- **验证门禁**：(1) 本地 721 标扫描 + 5 核心指标 + 3 策略命中端到端 **`<= 5 s`**（硬上限 `<= 15 s`）；(2) 并发运行 2 个重型 `--job-worker` 期间，`/api/market/bars/{symbol}` p99 **`<= 30 ms`**；(3) 死循环策略取消 3 秒内进程消失且 `result_json IS NULL`。

---

### Pair 2：数据架构 × 量化引擎

#### 仲裁 2.1：`\$0` 免费数据源栈 vs 10 大策略家族真实需求（Phase 1–2 美股优先极简栈与维护税压降）

- **分歧点**：10 大策略家族（A–J）提出 7+ 年 `15m/1h/4h/1d`、无幸存者偏差 PIT 成分、卖方预期离散度 $\sigma_{\text{est}}$（H 类 PEAD）、历史融券费（I 类）及订单流（F 类）需求；但一次性上线 12 域 20+ 免费爬虫源会带来 **`8–16 hr/月`** 维护税，且 9 项实机探针已证伪多项假设。
- **事实依据**：(1) **Stooq 失效**（0/3 遭 JS 反爬拦截返回 HTML）；(2) **`api.binance.com` 美区 HTTP 451**，`data.binance.vision` 直连 200 但为 **CC BY-NC-SA 4.0（仅个人非商）** 且 2025 起现货时间戳为 **16 位微秒**；(3) **FRED 禁用于训练/微调 ML 或 LLM** 且含第三方版权序列（如 `VIXCLS`），CSV 慢至 `11.5–13s`（而 CBOE CDN `VIX_History.csv` 仅 `1.67s` 含完整 OHLC）；(4) **腾讯 A 股 100× 成交量单位坑**（`600519.SH` 返回手数 vs Yahoo 股数）；(5) 免费源不存在多年历史卖方预期 $\sigma_{\text{est}}$ 与全量退市股 K 线，且 US `1h` 合计成交量比 `1d` 系统性低 `15–19%`。
- **最终推荐**：实施 **“Phase 1–2 五源极简 US-First 核心数据栈（维护税压降至 `<=3–4 hr/月`）+ 策略三档准入硬门禁”**：
  1. **5 个核心必装免费源**：(a) 行情主备 `Alpaca Free Basic`（免费注册 Key，7+ 年 US `15m/1h/1d`，强制 `end <= now - 16min` 防 403）+ `yfinance`（零配置兜底，强制 `auto_adjust=False`），**永久剔除 `Stooq`**；(b) 基本面唯一真源 `SEC EDGAR`（秒级 `acceptanceDateTime` + `first_filed_date/restatement_vintage` 双轨 + YTD 差分）；(c) 宏观与波动率 `US Treasury Fiscal Data` + `CBOE Public CDN`；(d) 加密 `data.binance.vision`（16 位微秒自适应 + `.CHECKSUM` 验签 + 标 `SINGLE_EXCHANGE:BINANCE_SPOT` / `CC-BY-NC-SA`）+ `Coinbase Public`；(e) 企业行为核验可选 `Massive Basic`（5 req/min 复核拆合股/分红）。其余源（BLS/BEA/EIA/ECB/GDELT、BaoStock/腾讯强制 `×100` 校验、AKShare、FRED 强标 `ai_training_allowed=0`）下沉至 Phase 2+ 可选扩展包。
  2. **10 大家族三档准入**：**Tier 1（Phase 1–2 完整支持）**：A/B/C/D/E/J 及 F（股票标 `BAR_PROXY`，加密标 `SINGLE_EXCHANGE`）；美股 4h 按 RTH 切分 `RTH_AM_4H (240m)` + `RTH_PM_2H30M (150m)`；无 Alpaca Key 时 `15m` 超 60d 窗自动降级 `CONSERVATIVE_STOP_FIRST`。**Tier 2（有条件开放 + 告警）**：G 类仅对美股 SEC PIT 开放，`survivorship_coverage_ratio < 95%` 置顶展示 `SURVIVORSHIP_BIAS_WARNING`；A/H 股无公告级 PIT 禁跑 `as_of` 基本面回测。**Tier 3（修订免费公式/延后）**：H 类免费版改写为 `H1-Free`（SEC `acceptanceDateTime` + 财报跳空 `Gap >= 1.5*ATR%` + `RVOL >= 2.0` + 季节性随机游走 $\text{SUE}_{\text{RW}}$，删除不可获取的 $\sigma_{\text{est}}$）；I 类降为 Phase 3 研究态（强制 3%–5% 保守年化借券费 + 2× 滑点估算并明示无 Locate 清单）。
- **验证门禁**：(1) 5 核心源每日探针通过率 `>=98%`、零 Stooq 依赖；(2) `NVDA` SEC PIT 单测验证 `FY2025` `first_filed_date == 2025-02-26` 且 Q2/Q3 OCF 差分误差 `<0.01%`；(3) 腾讯 A 股 ×100 单测与 FRED `ai_training_allowed=0` 拦截单测 100% 通过；(4) 缺预期数据时 `H1-Pro` 硬拒并引导至 `H1-Free`。

#### 仲裁 2.2：DuckDB vs Polars 职责边界、`48.34 MB` 二进制取舍与 `708.5 MB` 双内存池陷阱

- **分歧点**：代码审计揭露 DuckDB 仅在 2 个文件中做简单 `read_parquet(?)`；桌面与数据初稿原本保留 DuckDB + Polars + PyArrow 三引擎并行。
- **事实依据**：M4 实机基准与 `_internal/` 体积测量证实：(1) 单标下推 DuckDB `0.593 ms` vs Polars `0.620 ms`（500 标单标下推 Polars `0.625 ms` 反超 DuckDB `0.691 ms`）；(2) 500 标×5 年（63 万行）全扫+指标：Polars **`68.69 ms`** vs DuckDB `217.31 ms`（**Polars 快 3.2×**），且 Polars 原生 `ewm_mean(alpha=1/14, adjust=False)` 精确复现 `quant_core` Wilder 平滑；(3) `DuckDB -> Arrow -> Polars` 双池驻留导致 RSS 飙升至 **`708.5 MB`**（2.5 GB VPS 必 OOM）；(4) `_duckdb.abi3.so` 占 **`48.34 MB`**，全仓仅 `local_market_store.py`（13 处）与拟退役 `parquet_lake.py`（7 处）调用。
- **最终推荐**：**从桌面端与 2c/2.5GB VPS Sidecar 中物理退役 DuckDB（移除 `_duckdb.abi3.so` 48.34 MB），确立极简双引擎架构——`SQLite WAL`（唯一 OLTP/元数据/PIT）+ `Polars 2.2 + PyArrow 26`（唯一 Parquet 扫描/选股/因子引擎）**。将 `local_market_store.py` 13 处 `_duckdb_select()` 替换为 `pl.scan_parquet().filter(...).select(...).collect()`；彻底删除遗留 `backend/storage/parquet_lake.py`；跨标的扫描强制按 **`<=100` 标/批分块** 执行，VPS 锁 `POLARS_MAX_THREADS=2`。
- **验证门禁**：(1) `quantpilot_local.spec` 与打包产物中 `0` `duckdb` 二进制；(2) `local_market_store` 单标查询 p95 `< 2 ms`；(3) 500 标×5 年分块（100 标/批）扫描耗时 `<= 150 ms` 且独立子进程峰值 RSS **`<= 320 MB`**。

#### 仲裁 2.3：`BarIdentity`（25 vs 26 列）、Parquet 分区布局与 `SnapshotManifest` 唯一契约

- **分歧点**：桌面初稿采用单标独立 Parquet 文件与 SQLite Manifest（现网 25 列缺 `available_at_utc`/`session_type`）；数据初稿改用多标混合 `part-<run_id>.parquet` 与散落 JSON 清单，定义 26 列 `BarIdentity`；同时外部 v1 写手绕过 `LocalMarketStore` 导致 `NVDA 1h` 版本回退的漏洞尚未封死。
- **事实依据**：Polars 直接扫描 500 个独立单标文件仅 `68.7 ms`，零合并大文件必要；多标混合分区会带来严重单标增量写放大与 Compaction 债；缺失 `available_at_utc` 必然引发多周期/回放未来函数泄漏；SQLite WAL 写吞吐 `1,905 tx/s`（p99 `<0.63 ms`）具备原生原子事务性。
- **最终推荐**：锁定唯一存储契约：(1) **单标原子分区 `RAW` 事实层**：`<DATA_ROOT>/market_parquet/tier=raw/market={M}/interval={IV}/instrument={ID}/year={YYYY}.parquet`（`zstd`、全 `float64`），派生 4h 缓存放 `tier=derived_4h/`；(2) **26 列不可变 `BarIdentity v2` Arrow Schema**：18 核心列（`bar_id`, `instrument_id`, `canonical_symbol`, `market`, `exchange_mic`, `interval`, `bar_start_utc`, `bar_end_utc`, `trading_date`, `session_type`, `currency`, `adjustment_mode='RAW'`, `open`, `high`, `low`, `close`, `volume`, `is_closed`）+ 8 血缘与复权伴随列（`quote_volume`, `adj_factor`, `split_factor`, `cash_dividend`, `source_id`, `source_tier`, `available_at_utc`, `ingest_run_id`）；(3) **SQLite `parquet_snapshot_manifests` 为唯一事务真源**（含 `schema_version=2`, `dataset_version`, `file_hashes_sha256`, `corporate_actions_sha256`, `pit_cutoff_utc`, `survivorship_coverage_ratio`, `manifest_sha256`）；(4) **CI AST 单写入口封锁**：仅 `LocalMarketStore.commit_bars()`（单文件锁 + `.tmp` + `fsync` + `os.replace` + SQLite 事务）允许写 `market_parquet/`。
- **验证门禁**：(1) 非 `LocalMarketStore` 写 `market_parquet/` 被 CI AST 检查拦截；(2) 旧 25 列分区首次启动自动无损迁移补齐 `available_at_utc` 与 `session_type`；(3) 同一 `snapshot_id` 跨两次回测结果哈希 100% 相等。

---

### Pair 3：量化引擎 × 策略研究

#### 仲裁 3.1：组合优化器选型——`skfolio`（已装已验真）vs `Riskfolio-Lib` vs `scipy`

- **分歧点**：策略初稿提议引入 `Riskfolio-Lib` 替换 `skfolio`；审计提示 `skfolio` 在两处重复实现且须严控 Sidecar 二进制膨胀。
- **事实依据**：实测 `backend/.venv` 与冻结 ARM64 Sidecar `_internal/`：`skfolio 1.15.10`（BSD-3-Clause）已安装且在冻结 `.dmg` 实机验真，完整依赖仅 **`5.08 MB`**（`skfolio 0.54M + cvxpy-base 2.20M + clarabel 2.34M`），原生覆盖 HRP/HERC/NCO/MeanRisk(CVaR/CDaR/MaxDD)/DRCVaR/RiskBudgeting/Ledoit-Wolf；现网 `.spec` 列出的 `scs`/`osqp` 根本未安装；真正体积累赘是未被调用的传递依赖 **`plotly` (`12.67 MB`)**。引入 `Riskfolio-Lib` 会拉入 `statsmodels`/`networkx`/`arch`/`matplotlib`/`pybind11`，令 Sidecar 暴增 **`+60–100+ MB`**。
- **最终推荐**：**坚决否决 `Riskfolio-Lib`；唯一收敛至已安装已验真的 `skfolio 1.15.10`（`cvxpy-base` + `clarabel`）**，收口于单一门面 `backend/quant_core/portfolio_optimizer.py`（消除 `backtest/validator.py` 与 `trading/portfolio_diagnostics.py` 双份重复实现）；在 `.spec` 中删除 `scs`/`osqp` 死项、添加 `excludes=["plotly"]` 立即回收 `12.67 MB`（净减重 `7.59 MB`）；保持函数级惰性导入，`equal_weight` 与 `inv_vol` 走零依赖 `numpy` 快路径。
- **验证门禁**：(1) 冻结 Sidecar 中 `0` `plotly`、`0` `riskfolio` 文件；(2) 冻结二进制内实跑 `HRP`/`HERC`/`Min-CVaR` 均收敛且权重和误差 `< 1e-9`；(3) 全仓仅允许 `portfolio_optimizer.py` 导入 `skfolio`（AST 单源测试）。

#### 仲裁 3.2：`StrategySpec v2 -> CompiledStrategyIR` 表达边界与多份 Schema 统一

- **分歧点**：10 大策略家族包含缠论几何状态机（E）、截面中性化（G）与双腿 Kalman 协整（I），无法强塞进 120 节点无循环 `dsl_ast`；且量化/AI/机会三方初稿存在 3 份字段打架的 `StrategySpec v2` Schema。
- **事实依据**：120 节点 `dsl_ast` 足以无损表达 A/B/C/D/F 及注册因子版 G/J；AI 端提出的量纲静态审计（拦截 `rsi_14 < 0.7`、`close > rsi_14`）与 `RESEARCH_DRAFT` 硬隔离可从编译期挡住 AI 策略低级错误。
- **最终推荐**：(1) 合并为仓库唯一 Pydantic v2 `backend/strategy_spec/schema.py`（含 `decision_timing=NEXT_OPEN`、`indicator_bindings.unit` 量纲、`cost_profile` 引用而非硬编码 `slippage_bps`，并将可变验证态外置）；(2) **双层 IR 编译边界**：**L1 声明式 `dsl_ast`**（Visual Builder 与 NL AI Copilot 唯一允许产出，严禁 NL 生成裸 Python，强制过 AST 白名单 + 量纲单位 + 因果防未来 + 自由度告警四类静态审计）+ **L2 版本化因果原语与唯一 `python_v2_sandbox`**（合并现网双沙箱，缠论/Kalman/PEAD 沉淀为通过前缀不变式单测的内置算子）；(3) **显式声明六端消费能力（`consumer_capabilities`）**：`time_series/hybrid` 原生穿透 6 端，`cross_sectional/portfolio_alloc` 在单标图仅渲染为 `PORTFOLIO_REBALANCE_MARKER`，`pair_spread` 锁 `PAIR_SPREAD_ONLY`。
- **验证门禁**：(1) 删除 `builtin_portfolio_adapters.py` 与旧 `ast_sandbox.py`；(2) `rsi_14 < 0.7` 与 `shift(-1)` 编译期 100% 拦截；(3) 历史日 $t$ 扫描与回测第 $t$ 步候选集合 Jaccard `== 1.0`。

#### 仲裁 3.3：清除主观 3D/6D 评分出交易/排序路径 vs `AGENTS.md` 硬规则 #3 & #5

- **分歧点**：现行 `AGENTS.md` 1.x 规则 #3 规定“好不好”只能用 3D 融合分（`GET /api/scoring/evaluate/{symbol}`），而量化与工作区初稿要求彻底清除人工静态权重总分（3D/6D）。
- **事实依据**：源码实测 `scoring/fusion.py` 采用人工权重 `0.50*inv + 0.50*tim - 0.40*risk` 叠加 `uzi_skill_adapter` 启发式修正（`[-5,+5]`），未经横截面 OOS IC 验证；`engine/quant_analysis.py` 另造 6D 静态权重总分同标打架；前端仍残存 19 处非标 `scoreBands` 阈值（13 处在待删死文件，6 处在活跃代码）。
- **最终推荐**：执行三步受控退位协议并同步修订 `AGENTS.md` v2 规则 #3/#5：(1) **立即物理退役 6D 主观总分**（仅留客观单指标）；(2) **立即将 3D 总分彻底清出四大决策路径**（`/market` 默认筛选排序、策略入场/权重、正式信号/告警、`/stock/:symbol` Tab 1「策略与环境」）；(3) 3D 融合分剥离启发式加减分后在接口层标记 `DEPRECATED_LEGACY_DIGEST`（过渡期前端仅允许置于折叠只读摘要并严守 `scoreBands.ts`，清除活跃代码 6 处私写阈值），主界面全面改用 **Evidence Triad（客观体制 + 策略规则证据 + 可核验硬指标分位）**（详见仲裁 8.3）。
- **验证门禁**：(1) `/market` 与 `/stock/:symbol` Tab 1 DOM 与 API 中 `0` 处以 `composite_score`/6D 排序或主导判定；(2) `scripts/check_score_bands.py` 0 违规；(3) `scripts/check_no_subjective_score_in_engine.py` 断言策略/筛选/假设规则 0 调用 `scoring/fusion.py`。

#### 仲裁 3.4：`V-01..V-08` 历史验证债务与“0/6 策略已验真”的 P0 清债协议

- **分歧点**：审计揭露 8 项现网统计与会计红线债务（`V-01..V-08`），须在 2.0 新功能开发前物理清零而非带毒迁移。
- **事实依据**：`V-01` 唯一 `VALIDATED` 行 `rsi_reversion@v2`（+110.78% OOS / +2,133% 全样本）系 Wilder 修复前不可复现残留（实算 +0.08% / -6.12%）；`V-02` 实测 NVDA `0/6` 核心家族通过冻结 12 阶前向门禁；`V-03` 10 个虚拟部署含 3 周历史回填污染（仅 2–3 天真实前向）且 Stage 11 只查 0 行 `shadow_sessions`；`V-04` `shadow_fleet_benchmarks.json` 为静态回测非前向且 3/10 WARN/FAIL；`V-05` 双因子库缺 PIT 成分/行业中性/借券费/FDR；`V-06` 4 独立复算脚本未进 CI；`V-07` `RC-06` `cash_buffer=0.0` 致 `consistency.same=false`；`V-08` `cash_parking.py` 与 `/api/signals/confirm-order` 绕过 `execution_model.py`。
- **最终推荐**：将 `V-01..V-08` 打包为 **不可跳过的 Phase 0（3–4 人日，P0 阻塞闸门）**：(1) DB 迁移将 `rsi_reversion@v2` 降级为 `REVOKED_NON_REPRODUCIBLE`，验证记录强绑定 `code_hash + indicator_manifest_hash + dataset_sha256`，禁止静态 JSON 充当运行态业绩；(2) 虚拟订单新增 `execution_origin`（`BACKFILL | REPLAY | FORWARD`），隔离历史回填单，Stage 11 唯一接入统一账本 `SHADOW_VIRTUAL` 并退役空 `shadow_*` 表；(3) 物理删除 `POST /api/signals/confirm-order`，将 `cash_parking.py` 与 `robustness.py` 接入 `execution_model.py`，修复 `RC-06` 验证 `consistency.same == true`；(4) 4 个独立复算脚本强制写入 `.github/workflows/ci.yml`；UI 诚实显示 `0/6 Validated`（绝不调低 `DEFAULT_FROZEN_THRESHOLDS`），现有因子标 `EXPLORATORY_SURVIVORSHIP_BIASED` 且默认 Long-Only 扣费净值。
- **验证门禁**：(1) `.github/workflows/ci.yml` 离线跑通全部 4 个 `verify_*.py` 脚本 0 FAIL；(2) `/api/signals/confirm-order` 返回 404/410；(3) `consistency.same == true` 单测通过；(4) DB 中 `code_hash` 失配的 `VALIDATED` 记录 `== 0`，`BACKFILL` 计入 Stage 11 笔数 `== 0`。

---

### Pair 4：图表设计 × 证券研究

#### 仲裁 4.1：统一 `QuantChartEngine`（`Lightweight Charts v5`）、退役 `ChanlunChart`/`CandlestickChart`/`recharts` 与指标归属

- **分歧点**：图表初稿建议升至 LWC v5 + 保留 `recharts` + 按需引 ECharts；研究终端初稿仍写 LWC v4.2.3；视觉规范一票否决第 3 图表库；量化初稿要求前端彻底停止本地计算指标，而图表/回放需要前端瞬时重算。
- **事实依据**：`ChanlunChart.tsx`（2,044L）已处未挂载半死态且切图层整图 `remove()`；`CandlestickChart.tsx`（1,014L）存在硬编码色值与字符串十字线匹配缺陷。实测 `recharts` 仅存于 12 个活跃文件（约半数为时序曲线适合 LWC v5，另半数为极简柱/占比图可用 `<200 LOC` 零依赖 SVG 替换）。
- **最终推荐**：(1) 强制升级 **`lightweight-charts v5`** 构建唯一 `QuantChartEngine`，物理删除 `ChanlunChart.tsx` 与 `CandlestickChart.tsx`，基于 `ISeriesPrimitive`/`IPanePrimitive` 实现原生多副图、7 类逻辑坐标持久化画线（存 SQLite `chart_drawings`）、PO3/SMC/AVWAP/Volume Profile/可选缠论及双向拖拽计划线；(2) **一票否决 ECharts；Phase 2 内彻底卸载 `recharts`**（时序迁 LWC v5，非时序迁 `<200 LOC` 零依赖 SVG 原语直读 `--qp-chart-1..6`）；(3) 明确指标归属：后端 `quant_core/indicators.py` 为一切评级/扫描/策略信号/回测唯一权威，前端 `frontend/src/lib/indicators.ts` 作为受跨语言 `<1e-10` CI 测试锁死的离线镜像，专供离线模式、回放截断重算与叠加预览。
- **验证门禁**：(1) `package.json` 含 `lightweight-charts@^5`、`0` `recharts`、`0` `echarts`；(2) 图层/副图/主题切换 `0` 次 `chart.remove()`；(3) 前后端指标黄金样本最大绝对误差 `< 1e-10`；(4) M4 双图拖动十字线实测 `>= 55–60fps`。

#### 仲裁 4.2：3-Pane + Bottom-Dock 四视口 `>=55%` 主图宽度硬约束与 Chrome 压缩

- **分歧点**：原桌面方向 C 默认尺寸在 `1280×800` 下 Center 滑破 55% 红线（仅 52.5%），且四层顶部工具栏累计 `146px` 严重挤压画布垂直高度；Panel A 初稿与 Panel B 在全局导航轨宽度上出现 `48px` vs `56px` 差异。
- **最终推荐**：统一采用 **方向 C 令牌 + 3-Pane 结构 + `56px` 全局折叠导航轨**，硬锁顶部 Chrome **`<= 108px`**（Electron `44px` 融合顶栏 + `34px` 单行标的身份/OHLCV/指标折叠带 + 最多 `30px` 按需精简叠加条，严禁超 3 层横向栏），并在全部四个桌面视口精确锁定 Center `>= 55%` 视口总宽：

| 视口 | 全局导航轨 | Left Pane | Right Dock | **Center 主图宽（占总屏 / 占终端区）** | Bottom Dock | 防挤压与双图规则 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`1536×960` / `864`** | `56px` | `232px` | `340px` | **`908px` (`59.1%` / `61.4%`)** | `184px` | 左右并排 `1d+4h`；拖拽硬锁 Center `>= 845px (55%)` |
| **`1440×900`** | `56px` | `220px` | `328px` | **`836px` (`58.1%` / `60.4%`)** | `172px` | 左右并排 `1d+4h`；拖拽硬锁 Center `>= 792px (55%)` |
| **`1280×800`** | `56px` | `200px` | `308px` | **`716px` (`55.9%` / `58.5%`)** | `152px` | 拉宽任一侧栏触发**自动互斥折对侧栏**；开双图时自动折叠底栏至 `28px` |
| **`1024×768`** | `56px` | **默认 `0px`（玻璃浮层）** | `304px` | **`664px` (`64.8%` / `68.6%`)** | **默认折 `28px`** | 左栏玻璃浮层绝不挤压主图；右栏最大 `340px` |

- **验证门禁**：Playwright 在 `1536×864`、`1440×900`、`1366×768`、`1280×800`、`1024×768`、`390×844` 六视口 × 深浅双主题断言 `centerWidth / viewportWidth >= 0.55`、`scrollWidth <= innerWidth`、`@axe-core/playwright` `0` critical/serious 违规；新基线经审批后写入 `reference_v3/`，未签批不得覆盖 `reference_v2/`。

#### 仲裁 4.3：主窗内联分屏（`1d+4h`）vs Electron 独立撕出副图表窗口

- **分歧点**：桌面初稿保留最多 `6` 个独立副窗（额外 RAM 可达 `450–650 MB`），图表初稿同时设主窗四联，且缺跨窗因果与回放锁同步协议。
- **最终推荐**：确立 **“主窗双联为主、副屏撕出窗口为辅”**：(1) Phase 1–2 主窗仅提供 `单图` 与 `双联（1d+4h / 4h+1h）`，砍掉主窗内四联；(2) `MAX_SECONDARY_CHART_WINDOWS` 由 `6` 收窄为 **`4`**（额外 RAM 封顶 `<= +320 MB`），副窗仅留 `36px` 极简顶条（95%+ 画布），随 `workspace-state.v2.json` 按 `150ms` 错峰恢复；(3) 依托 Vite 6 SPA 同源 `app://quantpilot.local`，以原生 **`BroadcastChannel('qp_terminal_sync_v2')`**（`rAF` 60fps 节流）零 IPC 阻塞实时同步 `CROSSHAIR_SYNC(symbol, availableAtUtc)`、`SYMBOL_LINK` 与 **`REPLAY_LOCK_SYNC(replayCutoffUtc)`**。
- **验证门禁**：主窗与 2 副窗同开时跨窗十字线延迟 `< 16ms`；主窗开启回放 `T` 后全部绑定副窗 100% 同步截断并亮琥珀锁边；拔除外接屏重启可见恢复率 100%。

#### 仲裁 4.4：全终端回放防未来函数契约（含 AI 参数记忆诚实边界）

- **分歧点**：存在 3 处隐蔽泄露口：逆向 `1h/4h -> 1d` 按日期字符串匹配偷看当日收盘、无 PIT 快照模块（实时新闻/同业快照/SSE）未硬隔离、以及大模型自身预训练参数记忆泄露未在 UI 披露。
- **最终推荐**：落地全局唯一 **`ReplayBarrierContext` 铁律契约**：(1) 全前端强制按 `available_at_utc <= replayCutoffUtc` 二分对齐，禁止按 `YYYY-MM-DD` 跨周期联查，A 股 `1h` 更高周期直映 `1d`；(2) 五区 Fail-Closed 同步锁态（全局 3px 琥珀顶边）：静默丢弃全部 SSE 推送；Tab 1 与底栏全部携带 `as_of_utc`（入 TanStack Query Key）；Tab 2 美股切本地 SEC `As-Reported PIT`，无 PIT 快照模块硬挂遮罩「宁空不泄」；Tab 4 硬禁用「生成模拟下单意图」按钮；Tab 3 AI Copilot 强制截断上下文、禁用联网搜索，并常驻不可隐藏披露：**「已屏蔽截点后本地数据与检索工具；但大模型预训练权重可能含公开历史记忆，严格无泄露盲测请以确定性回测引擎为准」**。
- **验证门禁**：E2E 回放断言全图/副窗/信号表/SEC 财报/Copilot 请求体中 `0` 条时间戳 `> T` 的数据；回放态调下单意图接口返回阻断。

---

## 3. Panel B 详细裁决（Pairs 5–8）

### Pair 5：策略设计 × 机会中心

#### 仲裁 5.1：`CompiledStrategyIR` + `StrategySnapshot` 六端同源、A09 去重与信号三类隔离

- **分歧点**：出现 3 份互不兼容的 `StrategySpec v2` 草案（含非法内嵌 `slippage_bps: 5` 与可变 `validation_provenance`）；WS05 仍引用旧 `dsl_compiler` 与私有重复实现 `filter_closed_bars`；A09 去重键遗漏 `consumer_id` 与 `transition_type`。
- **最终推荐**：(1) 锁定唯一 `StrategySpec v2`（YAML/JSON 同构），移除硬编码 `slippage_bps`（仅引用 `cost_profile: MARKET_REALISTIC` + 压力倍率 `1x/2x/3x`），剥离可变验证态外置，确保不可变 `snapshot_hash = SHA256(canonical_json(spec_ir_hash, code_hash, params_hash, universe_scope_hash, indicator_manifest_hash, execution_model_version))`；(2) 废弃 WS05 对旧 `dsl_compiler`/`signal_registry`/`filter_closed_bars` 的全部引用，统一只读调用 `UnifiedRuntimeDispatcher.evaluate_step(snapshot_id, select_closed_bars(bars))`，简单价格提醒同样编译为 1 行标准 IR（`origin=USER_PRICE_ALERT`）；(3) A09 幂等去重锁死 6 元组 `SHA256(consumer_id | snapshot_id | symbol | timeframe | bar_close_utc | transition_type)`，配状态跃迁与冷却窗，行情陈旧熔断写 `DATA_BLOCKED`；(4) 三类信号硬隔离：`FORMAL`（仅过 S1–S10 + 批准快照只读发射）、`RESEARCH_OBSERVE`（草稿/未过 OOS/NL/形态预览强制归入）、`RISK_STOP`（活跃持仓/计划止损保护最高优先级且不受降级静音影响）。
- **验证门禁**：`test_ws04_ws05_ir_parity.py` 验证同批次闭合行情回测与机会中心命中集合 `Jaccard == 1.0`；`test_a09_alert_idempotency.py` 验证重放 100 次仅写 1 条且 `RESEARCH_DRAFT` 写 `FORMAL` 抛 HTTP 403。

#### 仲裁 5.2：`Near`（“条件接近”）的确定性定义与防漂移机制

- **分歧点**：机会流 `Watch → Near → Triggered → Plan → Executed` 缺乏多条款下 `Near` 的确定性数学定义，固定百分比阈值（如 `±1%`）跨高/低波动标的失真且易引入盘中未收盘价污染。
- **最终推荐**：在 `backend/quant_engine/proximity.py` 实现直接复用 `entry_long` AST 的 **`evaluate_near(ir, closed_bars)`**（禁止手写第二套条件）：(1) 高周期过滤、体制门禁与布尔状态为 **Hard Gate**，任一未过永不进 `NEAR`；(2) 基于 `quant_core` 注册表 `unit` 自动计算无量纲距离 $d_k$：价格类 `max(0, (level - close) / ATR14_Wilder)`（默认带 $\tau = 0.50\text{ ATR}$）、振荡类 `pct_0_100` 默认 $\tau = 0.05$（5 点内）、比值类 `ratio` 默认 $\tau = 0.15$；预热/空值返回 `null`；(3) 全部 Hard Gate 为真 + 1–2 条定量条款未满足且均满足 $0 < d_k \le \tau_{\text{unit}}$，**仅在已收盘 K 线上持久化 `lifecycle_stage = NEAR`**，归属 `RESEARCH_OBSERVE`，盘中距离仅在右审查器独立列标「未收盘估算」。
- **验证门禁**：`test_near_proximity_determinism.py` 验证 Hard Gate 失败恒不为 `NEAR`、全满足跃迁 `TRIGGERED`、重复计算误差 `== 0`。

#### 仲裁 5.3：策略自动退役（`StrategyMortalityEngine`）与机会中心/历史记分卡级联联动

- **分歧点**：6 指标自动退役状态机未定义对 WS05 在途机会、用户订阅与活跃持仓止损的级联动作。
- **最终推荐**：落地 `StrategyMortalityEngine` → `UnifiedSignalHub` **强制状态联锁矩阵**：

| 策略快照状态 | 新发 `FORMAL` 机会/提醒 | 已存在未转计划机会 | 已确认 `PLAN` / `EXECUTED` | 活跃持仓 `RISK_STOP` | 历史记分卡 & DSR `N_trials` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `WATCH_DEGRADED` | 允许，挂琥珀标「降级观察 · 建议降权 50%」 | 同步降级徽标 | 正常跟踪 | **正常激活** | 正常计入 |
| `PAUSED_BY_GUARDIAN` | **硬阻断**；订阅置 `AUTO_PAUSED_GUARDIAN` + 1 条系统通知 | 暂停新转计划，标「策略已熔断」 | 只读，禁加仓，仅管理出场 | **100% 保持激活** | **不可删改，全量保留** |
| `RETIRED_OBITUARY` / `REVOKED_NON_REPRODUCIBLE` | **永久硬阻断**；订阅置 `AUTO_CLOSED_RETIRED` 附墓志铭深链 | 自动转 `EXPIRED (STRATEGY_RETIRED)` | 置顶红标「策略已退役 · 仅管理退出」 | **100% 保持激活** | **永久只读保留且 `N_trials` 永不扣减** |

- **验证门禁**：`test_retirement_opportunity_cascade.py` 断言退役后新发 `FORMAL == 0`、未确认转 `EXPIRED`、活跃持仓触止损仍成功发射 `RISK_STOP`、历史记分卡行数与 `N_trials` 不变。

#### 仲裁 5.4：历史 12-bar `hit` 与 `1/3/5/12`-bar 纯方向 + `1–5d` 计划结果双轨共存

- **分歧点**：1.x 不可删改 12-bar 记分卡与 2.0 多窗口非重叠 CI、交易计划扣费结算若混表覆写，将破坏历史审计链与口径纯净度。
- **最终推荐**：锁定双轨 Cohort 版本化模型（`signal_posterior_outcomes` 拆分不可混算 Protocol）：(1) **Track 1 纯方向**：`direction_forward_12_v1` 历史只读归档严禁混算；`direction_multi_h_v2` 按 `[feed_identity, snapshot_id, protocol]` 分账，满 `1/3/5/12` 根闭合 K 线逐项结算，保留 `UP/DOWN/NEUTRAL` 与全部未命中，内置朴素动量延续基线，仅 `separatePairs >= 30` 输出 Bonferroni-Wilson 95% 置信区间，`N < 10` 强制隐藏胜率标「样本不足」；(2) **Track 2 交易计划结果（`plan_outcome_1_5d_v2`）**：仅结算带 `Entry/SL/TP` 的 `TRIGGERED` 与冻结 `PLAN`，通过 `ExecutionModel v2` 模拟扣费结算与同源下级周期盘中双触消歧（缺数据标 `CONSERVATIVE_STOP_FIRST`/`AMBIGUOUS`/`DATA_GAP`），`FORMAL` 与 `RESEARCH_OBSERVE` 物理分列。
- **验证门禁**：`test_scorecard_cohorts_and_non_overlap.py` 验证 v1/v2 零混算、`FORMAL/RESEARCH_OBSERVE` 零混算、滚动重叠不虚增 `separatePairs`、`N<10` 屏蔽胜率。

---

### Pair 6：AI 投研 × 数据架构

#### 仲裁 6.1：SEC 5Y/8Q、Peer Comps 与 9 大主题透镜 PIT 铁律收敛

- **分歧点**：AI 初稿沿用 `filed <= as_of_utc` 取最新一期，踩中 SEC 10-K 比较栏重报覆盖初报日的 1 年级 PIT 陷阱（NVDA FY2025 营收 `\$130.497B` 实测证伪）；非 PIT 快照（Yahoo/AKShare）未在回放态硬拦截；9 大主题存在 3 套冲突 slug 且缺生效日。
- **最终推荐**：(1) `backend/research/financials_engine.py` 禁止自解析 XBRL JSON，唯一消费 `sec_xbrl_facts_pit` 4 维时间模型（`available_at_utc` 优先用秒级 `acceptanceDateTime`；相对误差 `<1e-6` 的纯比较期重复披露锁定 `first_available_at_utc`、`vintage_seq=1`；YTD 差分还原 Q2/Q3/Q4 校验财年初对齐与同 vintage，发生重分类失配时强制 `Q4=null` 仅输出 `FY/TTM`）；(2) 所有 `yfinance`/AKShare/腾讯基本面强制打 `pit_verified=false`，在 `backtest` 与 `replay_cutoff_utc != null` 模式下**硬拦截返回 `null + NON_PIT_BLOCKED`**，绝不送入 Copilot；(3) 全站统一 9 大前沿主题唯一 canonical slug（`theme_membership_pit`，绑定生效日/公告日/证据来源，全栈锁定 `is_discovery_only = true`）：`ai_datacenter`、`semi_equipment`、`memory_hbm`、`optical_interconnect`、`liquid_cooling_power`、`nuclear_grid`、`robotics_embodied`、`drones_autonomous`、`commercial_space`。
- **验证门禁**：对 `NVDA`/`AAPL`/`TSM(20-F IFRS)` 运行 `test_sec_pit_replay_accuracy.py`，断言 `as_of=2025-06-01` 准确读出 NVDA FY2025 营收 `\$130.497B`、准确还原 Q2/Q3 单季 OCF、回放态 0 条 `pit_verified=false` 进入 Copilot。

#### 仲裁 6.2：宏观数据进入 LLM/ML 上下文的合规路由

- **分歧点**：FRED/ALFRED 条款严禁用于训练/微调 ML 或 LLM 且混杂第三方版权序列（如 `VIXCLS`），但 AI 上下文未按版权元数据做路由隔离。
- **最终推荐**：在 `macro_vintages_pit` 与 `ResearchContextPacket Builder` 强制执行合规路由闸门：(1) 外部云端 LLM 与全部 ML/因子管线硬过滤 `WHERE copyright_class='PUBLIC_DOMAIN' AND ai_training_allowed=1`（放行 US Treasury Fiscal Data、BLS v2、BEA、EIA v2、ECB SDMX、SEC EDGAR）；(2) FRED/ALFRED 全部标 `ai_training_allowed=0`（第三方版权另标 `THIRD_PARTY_RESTRICTED`），100% 拦截出 ML 管线与外部云端 LLM（自动替换为等价 Tier A 官方序列或结构化脱敏占位）；(3) 仅经验证的本地 Ollama（100% 零出境、仅推理不训练）可在内存读取非第三方版权宏观摘要并打标 `local_inference_only_no_training=true`。
- **验证门禁**：`test_macro_llm_compliance_gate.py` 验证 FRED 与第三方版权样本在发往外部云端 LLM 的 HTTP body 与 ML 特征矩阵中出现次数 `== 0`。

#### 仲裁 6.3：本地 Ollama Loopback SSRF 安全白名单与隐私出境守卫

- **分歧点**：允许 `localhost:{任意端口}` 暴露严重的本机 SSRF（探测 Sidecar/本机 DB/Docker）与 DNS Rebinding / 302 跳转风险。
- **最终推荐**：锁定 **`OllamaLoopbackGuard` 6 条硬红线**：(1) 仅 `RUNTIME_MODE == "local_research"` 激活，云端/生产模式永久拒绝全部 loopback/RFC1918/link-local 网段；(2) 字面量 IP 锁死 `127.0.0.1`（`localhost` 静态映射不走 DNS 防 Rebinding）；(3) 默认锁死 `11434` 端口（自定义端口仅可经本地环境变量 `QP_OLLAMA_PORT` 显式授权且硬排除 `{sidecar_port, frontend_port, 22, 5432, 6379, 2375}`）；(4) 强制 `follow_redirects=False`；(5) 路径前缀白名单（`/api/tags`, `/api/chat`, `/api/generate`, `/api/show`, `/v1/chat/completions`）+ 首次 `GET /api/tags` 指纹校验；(6) 三层后端中间件 **`PrivacyEgressScrubber`**：外发云端 LLM 前硬剥离 `L2_PRIVATE_EXECUTION`（持仓股数/成本/余额/账户号/手工 CSV 原行/凭据密钥/本机 OS 用户主目录绝对路径），保留最近 10 次脱敏载荷审计环供 `/settings?section=ai` 核查；仅经验证的 Local Ollama 点亮顶栏绿色 **`本地 Ollama · 零数据外发`** 徽章。
- **验证门禁**：`test_ollama_ssrf_and_egress_guard.py` 断言云端模式 403、环回探测 Sidecar 端口/云元数据/302 跳转 100% 拦截、云端 LLM 请求体密钥与余额 0 泄漏。

#### 仲裁 6.4：`EvidenceRef v2` 与 `investment_hypotheses` 3 表统一契约

- **分歧点**：假设账本存在 3 份冲突表结构与状态枚举，且 `EvidenceRef` 缺少 PIT/版权/衍生公式元数据并错误包含 `SCORE_3D_BREACH`。
- **最终推荐**：(1) 锁定唯一 **`EvidenceRef v2`** JSON 契约（必含 `evidence_id`, `category`, `source_tier`, `source_id`, `instrument_id`, `symbol`, `venue_scope`, `period_start/end`, `filing_date`, `first_filed_date`, `available_at_utc`, `vintage_seq`, `restated`, `derivation`, `pit_verified`, `copyright_class`, `ai_training_allowed`, `accession_number`, `form`, `xbrl_tag`, `metric_key`, `value`, `unit`, `formula`, `url`, `local_snapshot_sha256`）；(2) 锁定唯一 **3 表不可变假设账本**（`investment_hypotheses` / `hypothesis_check_runs` / `hypothesis_postmortems`），主表必含 6 个联动列（`book_type`, `linked_snapshot_id`, `linked_opportunity_id`, `linked_plan_id`, `linked_trade_ids_json`, `frozen_judgment_hash`），统一状态枚举 `ACTIVE | WARNING | INVALIDATED | REALIZED | EXPIRED | CLOSED_POSTMORTEM`，终局归因统一落 `hypothesis_postmortems.outcome_verdict`；升级 `InvalidationRule` DSL **删除 `SCORE_3D_BREACH`**。
- **验证门禁**：OpenAPI 仅暴露一套 `EvidenceRefV2` / `InvestmentHypothesisV2`；篡改立论原文被 SQLite trigger/应用层硬拒（`IMMUTABLE_THESIS_ERROR`）。

---

### Pair 7：组合管理 × 量化引擎

#### 仲裁 7.1：终结 5 路账本脑裂 — 统一 6 表不可变复式账本与单一 `execution_model.py`

- **分歧点**：1.x 存在 5 路互不兼容账本（`SimulatedAccount` / `ExecutionOrder&Fill` / `ManualLedgerEvent` / `ShadowSession` / `EngineVirtualOrder`）及绕过 `execution_model.py` 的活体违规；量化与组合初稿各自遗漏了对方所需账本类型或批次表，且优化器口径需与仲裁 3.1 完全拉齐。
- **最终推荐**：
  1. **P0 清债封堵**：删除 `POST /api/signals/confirm-order`；将 `cash_parking.py`、`robustness.py`、`signal_backtester.py` 与 WS06 配置换手估算全部接入 `backend/backtest/execution_model.py`；修复 `RC-06` 验证 `consistency.same == true`；只读归档 5 套旧账本表。
  2. **锁定唯一 6 表不可变 SQLite 复式账本（`backend/models/ledger_v2.py`）**，全表强制以 `book_type`（`SHADOW_VIRTUAL | LOCAL_PAPER | MANUAL_IMPORTED | BROKER_READONLY`）物理分区隔离（回测 `BACKTEST_RUN` 复用纯内存复式核不污染账户表）：
     - `accounts`：含数据库级实盘硬锁 **`live_execution_locked_off INTEGER NOT NULL DEFAULT 1 CHECK (live_execution_locked_off = 1)`**；
     - `ledger_orders`：含不可变 `execution_origin`（`FORWARD | MANUAL_IMPORT | BROKER_SNAPSHOT | BACKFILL | REPLAY`）、`snapshot_id`、`opportunity_id`、`plan_id`、`frozen_judgment_snapshot_id`、`risk_check_json`；
     - `ledger_fills` *(Append-Only)*：`SHADOW_VIRTUAL`/`LOCAL_PAPER` 强制 `order_id NOT NULL`，`MANUAL_IMPORTED`/`BROKER_READONLY` 强制 `import_batch_id NOT NULL`（永久消灭孤儿成交），配 `external_fill_id` 幂等唯一索引、完整费用滑点字段及 `strategy_attribution_id`/`attribution_status`；
     - `ledger_cash_events` *(Append-Only)*：全类型现金流（`INIT | FILL_BUY | FILL_SELL | DEPOSIT | WITHDRAW | DIVIDEND | WITHHOLDING_TAX | BORROW_FEE | FUNDING_RATE | FX_CONVERSION | FEE_ADJUSTMENT`），硬守恒不变量 $\text{cash}_{ccy} \equiv \sum \text{amount\_signed}$；
     - `position_lots`：支持分批成本、`split_factor_applied`、A 股 T+1 `sellable_after_date`、`realized_pnl`/`mae_pct`/`mfe_pct`；
     - `equity_snapshots`：含 `equity_complete (0/1)`、`unvalued_positions_json`（缺价诚实披露）、多币种 TWR 与回撤。
  3. **WS06 顶栏四账本互斥隔离**：明确拆分为 `本地模拟盘 (local_paper)`、`影子验证账本 (shadow_virtual，只读防手工污染)`、`手工/CSV 账本 (manual_imported)`、`只读券商快照 (broker_readonly)`，全站严禁跨 `book_type` 资产加总。
  4. **单一组合优化器门面（对齐仲裁 3.1）**：统一收敛于 `backend/quant_core/portfolio_optimizer.py`，**保留已打包验真的 `skfolio 1.15.10 + cvxpy-base + clarabel`（`5.08 MB`）**（排除 `plotly`、否决 `Riskfolio-Lib`），原生提供 `equal_weight`、`inv_vol`、`risk_parity`、`vol_target`、`constrained_risk_budget`、`hrp`、`herc`、`nco`、`min_cvar`，强制输出 `INFEASIBLE` 约束冲突诊断与 `execution_model.py` 换手/整手费用。
- **验证门禁**：`test_unified_ledger_invariants.py` 断言 `SHADOW_VIRTUAL` 仅计 `execution_origin='FORWARD'` 进入 Stage 11、跨 `book_type` 聚合返 400、`RC-06` `consistency.same == true`。

#### 仲裁 7.2：`“未归因”` 在手工成交、导入账本与复盘归因中的全链路契约

- **分歧点**：真实手工/CSV 成交常无对应策略快照，若用空字符串或默认策略兜底将污染策略绩效与死亡引擎。
- **最终推荐**：锁定三态归因枚举（存于 `ledger_fills` 与 `position_lots`）：(1) `ATTRIBUTED_STRICT`（下单/执行引擎生成瞬间写入且严格按计划触发，**唯一计入策略记分卡与 `StrategyMortalityEngine`**）；(2) `ATTRIBUTED_DEVIATED`（关联计划但人为改价/超仓/提前平仓，硬排除出策略死亡判定）；(3) `UNATTRIBUTED`（`strategy_attribution_id IS NULL`，严禁写 `""` 或假 ID，前端统一独立渲染 **`未归因`**）。**严禁事后将 `UNATTRIBUTED` 篡改为 `ATTRIBUTED_STRICT`**。
- **验证门禁**：`test_unattributed_isolation.py` 验证导入大亏 `UNATTRIBUTED` 与 `ATTRIBUTED_DEVIATED` 成交后，关联策略死亡引擎与 Stage 11 计数 0 变动。

#### 仲裁 7.3：`verify_ledger_independent.py v2` 升级为强制 CI 门禁与 A34 恢复演练门禁

- **分歧点**：4 项独立复算脚本未接入 CI；A34 沙箱恢复演练仅验 `.sha256` 与 `PRAGMA integrity_check`（无法拦截逻辑脏账）。
- **最终推荐**：将 `scripts/verify_ledger_independent.py` 升级为面向统一 6 表的 v2 无引擎依赖独立内核（抽离 `backend/security/ledger_audit_standalone.py`），强制校验 5 项守恒（现金误差 `<=0.01`、持仓批次 0 超卖 0 负持仓、权益与 `UNVALUED` 诚实性、滑点/费用与 0 孤儿、实盘锁与 0 跨账本/回填污染）；实施 **双重门禁**：(1) `.github/workflows/ci.yml` 强制离线运行全部 4 个 `verify_*.py` 脚本；(2) 桌面 A34 沙箱恢复流程升级为 `SHA-256 → PRAGMA integrity_check → Schema 版本 → ledger_audit_standalone 5 项守恒`，任一不守恒硬返 `422 LEDGER_CONSERVATION_FAILED` 禁用替换按钮、原库零触碰。
- **验证门禁**：CI 注入篡改 `0.05` 元与超卖夹具 DB，断言脚本退出码 `== 1` 且恢复接口返 `422`。

---

### Pair 8：全站设计 × 所有页面 + Top-10 反膨胀一票否决核查

#### 8.0 Top-10 反膨胀一票否决全站签核表（最终收口版）

| # | 反膨胀一票否决红线 | 审计捕获问题 | 原签核 | Round 2 最终强制整改落点 |
| :-: | :--- | :--- | :---: | :--- |
| **1** | 桌面壳内嵌 Next.js SSR 与 SaaS BFF 膨胀 | 8 云依赖 + 10.3kL Edge/JS 引擎 + 35 死文件 + 12.3kL 零引用 `openapi.ts` 致 `.dmg` 达 350 MB | **BLOCK → RESOLVED** | **仲裁 1.1 / 1.3**：迁 Vite 6 SPA、物理删除 8 云依赖/Edge JS/35 死文件；OpenAPI 收敛为单一被消费客户端或停止无用生成 |
| **2** | Rust / Tauri 全量重写诱惑与闲置二进制 | 保留 Electron 35，但 Sidecar 打包闲置 `48.34 MB` DuckDB + `ta`/`opentelemetry`/`plotly` | **CONDITIONAL → RESOLVED** | **仲裁 1.2 / 2.2 / 3.1**：锁定 Electron 35 + **物理退役 `_duckdb.abi3.so`** + 排除 `plotly/PIL/botocore/psycopg2/ta/opentelemetry`（**保留 `lxml`**） |
| **3** | 多图表库并行与视觉割裂 | 捕获 ECharts 第 3 库苗头、LWC v4/v5 冲突、`recharts` 双库并存 | **BLOCK → RESOLVED** | **仲裁 4.1**：唯一升级 **`Lightweight Charts v5`**、**一票否决 ECharts**、**Phase 2 彻底卸载 `recharts`** |
| **4** | 伪精确主观综合分与口径漂移 | 视觉样例与假设 DSL 仍沿用 `3D 评分 78（强）` 与策略禁令对撞 | **BLOCK → RESOLVED** | **仲裁 3.3 / 8.3**：全站主界面退役 3D/6D 主观分，统一改用 Evidence Triad 并修订 `AGENTS.md` v2 |
| **5** | 幸存者偏差与 `<10` 小样本幻觉 | 退役未联动历史记分卡；因子/回测头需透出 `survivorship_coverage_ratio < 95%` | **CONDITIONAL → RESOLVED** | **仲裁 2.1 / 5.3 / 5.4**：退役永久保留历史记分卡与 `N_trials`；`N<10` 统一禁显胜率；强制幸存者覆盖率告警 |
| **6** | 混用模拟盘、手动台账与回测净值 | WS06 漏 `SHADOW_VIRTUAL`，量化初稿漏 `MANUAL_IMPORTED`/`BROKER_READONLY` | **CONDITIONAL → RESOLVED** | **仲裁 7.1 / 7.2**：锁定 6 表 4 类 `book_type` 物理隔离 + DB 级 `live_execution_locked_off=1` + 三态归因 |
| **7** | 臃肿侧栏、多层页签与卡中卡挤压主图 | WS04–06 沿用 `56px` 顶栏；WS05 顶部堆 4 层水平条；1280 宽主图滑破 55% | **BLOCK → RESOLVED** | **仲裁 4.2 / 8.4**：全站 `44px` 顶栏 + `56px/184px` 导航轨；WS05 压至 `<=2` 层横条；WS03 四桌面视口主图 `>=55%`、`F` 键 `>=88%` |
| **8** | 无依据 AI 研报幻觉与回放未来泄露 | SEC `filed` 比较期漏洞、非 PIT 快照未拦、FRED 未隔离、LLM 参数记忆未披露 | **BLOCK → RESOLVED** | **仲裁 4.4 / 6.1–6.4**：`ReplayBarrierContext` + `sec_xbrl_facts_pit` 4 维时间 + Tier A 宏观路由 + `OllamaLoopbackGuard` + LLM 记忆常驻披露 |
| **9** | 把脆弱免费源/爬虫当生产 SLA | Settings 线框误列 `Twelve Data`/`AKShare`/`Binance REST`（实测 451 封锁）为主源 | **BLOCK → RESOLVED** | **仲裁 2.1**：Settings §1 强制绑定 5 核心 US-First 实测主备矩阵（US: `Alpaca Basic / yfinance`；Crypto: `Binance Vision + Coinbase`；永久去 Stooq） |
| **10** | 令牌漂移、深色硬补丁与快捷键冲突 | 229 处 `--glacier-*`、两套深色底色、9 组跨页快捷键碰撞 | **BLOCK → RESOLVED** | **仲裁 8.1 / 8.4**：锁定方向 C 唯一深浅令牌、清零 Glacier 与 `!important`、落地唯一 `keyboardRegistry.ts` |

#### 仲裁 8.1：官方视觉方向最终锁定（Direction C：Hybrid Workbench）

- **最终推荐**：正式锁定 **方向 C（Hybrid Workbench）**（1440×900 综合评效最高，兼顾 Apple 护眼克制与专业看图吞吐）；在 `frontend/src/styles/globals.css` 唯一化全站令牌（清除 229 处 `--glacier-*` 与 45 行 `!important` 深色补丁、废除 `.5px` 半像素字号）：
  - **浅色**：地面 `#F5F5F7` / 表面 `#FFFFFF` / 细线 `rgba(0,0,0,0.07)` / 强分隔 `#D1D1D6` / 填充蓝 `#0071E3` / 文字蓝 `#0066CC`；
  - **深色**：唯一锁定 `#0B0F17` 地面 / `#141923` 表面 / `#1C2331` 抬升层 / 细线 `rgba(255,255,255,0.08)` / 填充蓝 `#0A84FF`（深墨前景 `#08111F` 5.19:1）/ 文字蓝 `#64A8FF`（7.20:1）；
  - **三处玻璃白名单**严格不变（滚动后粘性顶栏、命令面板/抽屉标题边条、主彩色 CTA）；零彩色左边框、零卡中卡。
  - Round 4 仍须输出含 Direction A / B / C 三方向真数据（已去主观分）且支持 Light/Dark + CN/US 涨跌切换的 `directions.html` 供最终视觉审批。

#### 仲裁 8.2：导航信息架构最终拍板（`6+1` 桌面 IA 与 TanStack Router 无损重定向）

- **最终推荐**：正式升级为 **`6+1` 桌面导航架构**，将日常停留最久的证券研究终端提升为一等顶层入口，删除 3 个客户端闪屏跳转页，由 TanStack Router 统一承接 5 组历史路由无损重定向：

| 序号 / 快捷键 | 导航名 | 2.0 规范路由 | 定位与职责 | TanStack Router 无损重定向别名（含 Query 映射） |
| :---: | :--- | :--- | :--- | :--- |
| **1 (`⌘1`)** | **今日** | `/` | Delta-First 增量分诊工作台 | — |
| **2 (`⌘2`)** | **市场** | `/market` | 跨市场发现、自选、热力图、9 大主题与多策略扫描 | `/screener` → `/market` |
| **3 (`⌘3`)** | **研究** | `/stock/:symbol`（默认跳上次活跃标的，缺省 `NVDA`） | 日常核心主屏 · 全视口证券研究终端 | `/trend`、`/research`、`/research/:symbol` → `/stock/:symbol` |
| **4 (`⌘4`)** | **策略** | `/strategy` | 8 步策略实验室、因子矩阵、知识库与死亡日志 | `/predictions` → `/strategy` |
| **5 (`⌘5`)** | **机会** | `/opportunities` | 交易机会生命周期、版本锁定提醒与双轨记分卡 | `/signals` → `/opportunities`（映射 `tab`/`scope`） |
| **6 (`⌘6`)** | **组合** | `/portfolio` | 四账本隔离组合风控、配置工作室、CSV 导入与复盘 | `/trading` → `/portfolio`（映射 `tab=journal→sub=review`） |
| **`+1` (`⌘,`)** | **设置** | `/settings` | 底部固定紧凑工具枢纽 + 常驻 `模拟模式 · 实盘关闭` 锁标 | 兼容 `?tab=...` → `?section=...` |

#### 仲裁 8.3：全站主界面彻底退役主观综合评分（Evidence Triad 替代方案）

- **最终推荐**：WS01–WS06、自选、筛选表与 `directions.html` 全面移除 `3D 评分 78（强）`/`6D 研究分` 等主观拼盘总分，统一替换为 **三联客观证据原语（Evidence Triad）**：
  1. **客观市场/标的体制（Regime）**：如 `低波上行 · HV20 42%分位`（严格因果、前缀不变）；
  2. **策略规则证据命中（Strategy Match）**：如 `2/6 策略命中 · 挤压突破 OOS +0.42R (N=24)`（`N<10` 锁灰标「样本不足」）；
  3. **可核验硬指标与分位（Verifiable Metrics）**：如 `RS20d +8.4% · RVOL 1.9x · PE 5Y分位 62% · 毛利率 75.2% [SEC 10-Q]`。
  同步在 2.0 架构合入时修订 `AGENTS.md` 规则 #3/#5 确立“零主观综合分 · 全证据驱动”宪章。

#### 仲裁 8.4：统一桌面骨架尺寸、数据密度与零冲突全局快捷键总合同

- **最终推荐**：
  1. **唯一桌面几何常量**：Topbar 恒 **`44px`**（Web `52px`；Electron `hiddenInset` 左留 `78px` 交通灯区）；Left Global Nav Rail 仅两态 **`56px`（图标轨）↔ `184px`（展开轨）**（`>=1440px` 在 WS03 默认自动收敛至 `56px`，其余工作区默认 `184px`；`<=1280px` 全站默认 `56px`）；全局表格行高 `Compact 34px`（默认）/ `Comfortable 40px`（`pointer: coarse` 与移动端触控热区 `>=44px`）。
  2. **零冲突全局快捷键总合同（唯一真源 `frontend/src/lib/keyboardRegistry.ts`，输入焦点与 IME `isComposing` 100% 静默）**：

| 键位（macOS / Win） | 作用域 | 唯一锁定语义 |
| :--- | :--- | :--- |
| `⌘K` / `Ctrl+K` | 全局 | 打开命令面板 |
| `⌘1`..`⌘6` / `Ctrl+1..6` | 全局 | 切换 `6` 大工作区（今日 → 组合） |
| `⌘,` / `Ctrl+,` | 全局 | 打开系统设置 |
| `⌘\` / `Ctrl+\` | 全局 | 折叠/展开**全局左导航轨**（`56px ↔ 184px`） |
| `⌘⇧\` / `Ctrl+Shift+\` | 全局 | 折叠/展开右侧 Dock / 审查器 |
| `⌘J` / `Ctrl+J` | 全局 | 折叠/展开底部 Dock（WS03/回放/任务） |
| `⌘⇧P` / `Ctrl+Shift+P` | 全局 | 全局隐私金额脱敏遮罩（`••••`，规避 macOS 系统 `⌘H` 冲突） |
| `Alt+←` / `Alt+→` | 全局 | 路由历史后退 / 前进 |
| `Alt+[` / `Alt+]` | WS03 | 切换上一个 / 下一个多标的标签 |
| `[` / `]` | WS02/03/04/05 | 折叠/展开工作区**左子面板**（`[`）与**右检查器**（`]`） |
| `/` | 全局列表/表 | 聚焦当前页面搜索/筛选框 |
| `F` | WS03 | 图表焦点全屏（`>=88%`）/ 退出全屏 |
| `R` | WS03 | 开启/退出历史回放模式 |
| `Shift+R` | 全局页面 | 强制刷新当前工作区数据 / 触发重扫 |
| `←` / `→` / `Space` | WS03（**仅回放锁态激活**） | 回放后退 1 根 / 前进 1 根 / 播放暂停 |
| `1`..`6` | WS03（主图聚焦） | 切周期：**`1=15m, 2=1h, 3=4h, 4=1d, 5=1w, 6=1mo`** |
| `J` / `K` 或 `↓` / `↑` | 全局列表/表 | 上下移动焦点行（同步右侧预览/审查器） |
| `Enter` / `W` / `Esc` / `?` | 全局 | 打开目标 / 切换自选 / 栈式逃生 / 动态渲染本页快捷键速查 |

---

## 4. 2.0 一票否决实施总闸门（Release Gate Checklist）

以下 6 条为 QuantPilot AI 2.0 的不可妥协硬性门禁（任一失败即阻断阶段晋级）：

1. **Phase 0 先清债再立新**：`V-01..V-08` 全部清零（删 `/api/signals/confirm-order`、降级 `rsi_reversion@v2`、隔离 `BACKFILL` 订单、修 `RC-06`/`cash_parking`、4 独立复算脚本锁入 `.github/workflows/ci.yml`）前，禁止合入任何 2.0 新特性 PR。
2. **严控二进制与依赖膨胀**：(a) 移除 Next.js Standalone（省 `148 MB` 解包 / `245 MB` RAM）；(b) 物理退役 `_duckdb.abi3.so`（省 `48.34 MB` + 根除 `708.5 MB` 双池陷阱）；(c) 否决 `Riskfolio-Lib` 与 ECharts，收敛至 `skfolio 1.15.10`（排除 `plotly` 省 `12.67 MB`）与 `Lightweight Charts v5`（Phase 2 卸载 `recharts`）；**强制保护 `lxml`** 供 `yfinance` 使用。
3. **数据源极简与合规红线**：Phase 1–2 仅启用 5 个 US-First 核心免费源（维护税 `<=3–4 hr/月`），永弃 Stooq，强修腾讯 A 股 ×100 单位，硬阻 FRED 进入 ML 与外部云端 LLM，SEC 财务 100% 走 4 维 PIT 表。
4. **科学纯洁性与复式账本红线**：主界面与策略/筛选零主观 3D/6D 总分；唯一 `StrategySpec v2`（AI 仅限 L1 `dsl_ast` + 量纲/因果审计 + `RESEARCH_DRAFT` 隔离）；唯一 6 表不可变复式账本按 4 类 `book_type` 物理隔离且数据库级硬锁 `live_execution_locked_off = 1`。
5. **桌面空间、零碰撞键位与防泄露红线**：`6+1` IA + `44px` 顶栏 + `56px/184px` 导航轨 + 四桌面视口主图 `>=55%` + 副窗上限 4 经 `BroadcastChannel` 同步 `ReplayBarrierContext` + `OllamaLoopbackGuard` 6 条 SSRF 红线。
6. **可选 VPS 诚实红线**：默认 `仅本机运行` 零干扰；零双向 SQLite 同步；冻结包 SHA-256 幂等验签；2c/2.5GB 节点 `systemd MemoryMax=1400M` 压测 0 OOM、超配 100% 返 `HTTP 422`。
