<p align="center">
  <img src="frontend/public/images/quantpilot-app-icon.png" width="84" alt="QuantPilot AI 2.0 应用图标">
</p>

<h1 align="center">QuantPilot AI 2.0</h1>

<p align="center">
  <strong>本地优先 · 统计诚实 · 证据驱动的个人系统化投研桌面工作台</strong>
</p>

<p align="center">
  <a href="#项目定位">项目定位</a> ·
  <a href="#能力现状">能力现状</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#实机性能与体积对比">实机性能</a> ·
  <a href="#验证与安全底线">验证与安全</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#技术架构">技术架构</a> ·
  <a href="#开发与贡献">开发与贡献</a>
</p>

QuantPilot AI 2.0 是一个离线优先的个人量化与基本面投研桌面工作台，基于 `Electron 35 + Vite 6 / React 19 + Lightweight Charts v5` 前端与 `FastAPI + Polars 2.2 + SQLite WAL（含 FTS5 与 Alembic 迁移）+ 26 列 RAW Parquet` 本地侧车引擎构建。它面向管理美股高流动性标的（兼顾港股、A 股与主流加密现货）的个人研究者，在同一本地工作台内完成每日变化分诊、多周期防前视 K 线回放、SEC EDGAR 四维时点（PIT）财报核验、多标的 12 阶段科学策略验证、因果因子实验与隔离账本组合优化。所有核心研究均可在零云端依赖下独立运行，全仓无 `DuckDB` 或云端数据库依赖，可选的 2 核 / 2.5 GB VPS 离机插件默认关闭（`UNCONFIGURED`），真实资金委托在数据库与配置双层永久锁定关闭。

## 项目定位

- **适用场景**：个人跨市场行情研究、多周期历史逐根复盘、严格扣除交易摩擦的策略回测与样本外（OOS）检验、因果因子截面分析、结构化交易假设记录，以及隔离账本下的模拟组合与风控推演。
- **不适用场景**：不支持高频逐笔撮合、实盘自动下单或托管他人资金；不提供免付费授权的全美实时逐笔流（US SIP）、期权链实时流（OPRA）或 L2/L3 深度盘口（接口契约已预埋且严禁静默降级冒充）。
- **核心原则（零主观综合分）**：主界面、选股排序、机会扫描与策略留存裁决全部禁用主观拼盘总分，仅展示可核验的**客观证据三元组**（客观市场体制 `Regime` + 策略规则与样本外/前向证据 + 单一 Wilder 数学真源硬指标）。
- **当前版本与渠道说明**：当前主分支版本为 **`v2.0.0`**（PR #86 已通过 7/7 GitHub Actions 全量 CI 并合并至 `main`）。Apple Silicon（Mac mini M4，macOS 26.2 `arm64`）已完成冻结打包、打包卫生校验与实机启动验收；Windows x64 已在 GitHub Actions 完成侧车自检与 NSIS 安装包构建，实体 Windows 真机安装与 Apple Developer ID 正式公证尚待后续完成；当前分发渠道保持**未签名内部测试构建（`INTERNAL_TEST_BUILD`）**且未开启自动更新。

## 产品展示

![今日简报工作台：展示客观市场体制、宏观脉搏与当日变化流](docs/screenshots/v2-today.png)

「今日简报」首屏采用高信噪比桌面编排，优先展示当日客观市场体制、核心宏观指标（本地未缓存时诚实留空，不填模拟值）与按事件归类的变化动态流，点击任意条目即可直达对应证券研究视图。

## 能力现状

| 功能模块 | 状态 | 说明 |
| --- | --- | --- |
| 今日简报与市场发现（`/`、`/market`） | 已实现 | 覆盖美股、港股、A 股与加密现货；本机研究湖实测已填充 `29` 个标的共 `60,049` 行 Parquet 数据，内置 SQLite FTS5 离线全局搜索（`⌘K`，本机热查询实测 `< 10 ms`），市场发现页展示板块热力、9 大前沿产业主题入口（仅发现用途，不作策略过滤）及客观 Wilder 硬指标横截面表，零主观拼盘总分。 |
| 证券研究终端与防前视回放（`/stock/:symbol`） | 已实现 | 唯一 `Lightweight Charts v5` 图表引擎，支持单图与 `1d+4h` 双图同步、因果 `AVWAP`、柱内近似成交量分布（`VP`）、持久化水平线/趋势线、逐根 K 线回放控制条（`-1` / 播放 / `+1` / `1×/2×/4×`）及全局 `ReplayBarrierContext` 零未来泄露；右侧四签集成客观体制、SEC EDGAR 四维 PIT 财报、AI 证据链与结构化交易计划。 |
| SEC EDGAR 四维 PIT 法定财报 | 已实现 | 本机实测已填充 `NVDA`、`AAPL`、`MSFT`、`AVGO`、`AMD`、`AMZN`、`GOOGL`、`META` 8 只核心美股共 `5,676` 条四维 PIT 事实，保留首次披露日（防止后年报比较栏覆盖）并自动完成单季现金流 YTD 差分还原。 |
| 策略库、12 阶段验证与因子实验室（`/strategy`） | 已实现 | 6 大策略家族 + `H1-Free` PEAD 五维并排对比，接入实测入库的多标的 12 阶段科学验证引擎（`S1–S12` 冻结门槛，含前缀截断 0 翻转、25% 密封保留集防污染锁、3 折净化滚动、1×/2×/3× 成本压力、Politis-Romano 块重采样、累计 `DSR` 与 Bailey CSCV `PBO`），诚实维持 `0/6 Validated`；同步提供自然语言 `NL → L1 dsl_ast` 编译（永久锁 `RESEARCH_DRAFT`）、25 格参数高原热力图与 Polars 因果因子实验室。 |
| A09 交易机会中心与双轨记分卡（`/opportunities`） | 已实现 | 基于已收盘 K 线规则输出 `Triggered / Near / Watch / Expired` 状态与确定性 Wilder ATR 距离，一键带入证券研究计划线；双轨记分卡严格隔离新旧统计口径，已平仓样本 `< 10` 笔时强制隐藏胜率百分比。 |
| 四账本隔离与 `skfolio` 组合优化（`/portfolio`） | 已实现 | 不可变复式账本按 `SHADOW_VIRTUAL` / `LOCAL_PAPER` / `MANUAL_IMPORTED` / `BROKER_READONLY` 四类 `book_type` 硬隔离，严禁跨账本加总；支持手工 CSV 幂等导入、三态归因隔离、行业集中度 45% 监控与单一 `skfolio` 组合优化（等权 / 反波动率 / 风险平价 / HRP / 最小 CVaR），以及不可变假设账本与盘后复盘。 |
| 分层数据源、Alembic 与 A34 恢复演练（`/settings`） | 已实现 | 诚实区分 Tier 0 免费/官方源（含 FRED 强制禁入云端 AI/ML）与 `$0/月` 预埋的 Tier 1 付费授权接口契约（零静默降级）；内置 Alembic 2.0 线性迁移（`PRAGMA user_version = 200` + 升级前 WAL 备份）及 A34 四关只读沙箱恢复演练（SHA-256 → 完整性 → Schema → 五重守恒），脏备份自动拦截且不触碰主库。 |
| 可选 2c / 2.5 GB VPS 离机插件 | 已实现（默认关闭） | 100% 非强制单向插件，未配置时保持 `UNCONFIGURED` 零界面噪音；严禁 SQLite 双向同步，仅支持单向 `FrozenWorkerBundle` 推送与过载配额硬拦截（`HTTP 422`）。 |
| Apple Silicon 桌面安装包（`macOS arm64`） | 已实现（内部测试构建） | 已在 Mac mini M4（macOS 26.2 `arm64`）完成冻结打包（`.app` `663 MB` / `.dmg` `240 MB`）、冷启、零孤儿看门狗与全端冒烟验证；当前为未签名 `INTERNAL_TEST_BUILD` 渠道。 |
| macOS 公证与 Windows x64 真机安装验收 | 待验证 | `sign_and_notarize_mac.sh` 签名公证脚本已就绪，待接入 Apple Developer ID 证书；Windows x64 已在 GitHub Actions 跑通侧车自检（含原生 Win32 Job Object 守卫）与 NSIS 安装包构建，实体 Windows 真机安装与全链路闭环待验证。 |
| 真实资金交易委托 | 未实现 / 未开放 | 数据库级 `live_execution_locked_off = 1` 与环境变量 `TRADING_LIVE_ENABLED=false` 双重永久锁闭；旧 `POST /api/signals/confirm-order` 接口已物理退役（返回 `410 Gone`）。 |

## 核心功能

### 证券研究终端与防前视逐根回放（`/stock/:symbol`）

在同一全宽工作区查看多周期行情、结构位、法定财报与客观规则证据，支持多标签（含固定与 `⌘⇧T` 恢复）、深浅主题 `0` 次销毁重建切换与独立副窗同步。

- **单一 `Lightweight Charts v5` 引擎**：支持单图与 `1d+4h` 双图十字光标联动，按需叠加因果 `AVWAP`、柱内近似成交量分布（`VP`，标注 `BAR_APPROXIMATION` 与 `POC`）、PO3 结构位参考（[口径说明](docs/PO3结构位说明.md)）及持久化水平线/趋势线。
- **逐根 K 线回放与因果屏障（`R`）**：开启回放后底部停靠播放控制条（`上一根 -1` / `播放` / `下一根 +1` / `1× 2× 4×` 倍速与时间游标），主副图、右侧体制与指标均严格按 `available_at_utc <= cutoff` 截断重算，自动隐藏未来计划线并屏蔽非 PIT 数据。
- **右侧四签深度检视**：依次提供「概览（客观市场体制与因果策略规则清单）」「财务（SEC EDGAR 四维 PIT 还原财报与同业对照）」「AI（绑定 `EvidenceRef` 证据索引，默认本地零外泄）」「计划（入场/止损/目标 R 倍数测算与不可变假设冻结）」。

![证券研究终端：1d+4h 双图联动、防前视回放与逐根播放控制条](docs/screenshots/v2-research-replay.png)

![证券研究终端深色模式：Lightweight Charts v5 暗色画布、Wilder 均线与客观体制清单](docs/screenshots/v2-research-dark.png)

### 策略库、回测工坊与因果因子实验室（`/strategy`）

围绕单一 `StrategySpec v2 → CompiledStrategyIR` 编译链与唯一真实成本撮合入口（`execution_model.py`），将横向对照、单策略实验与多因子因果审计收敛在三个平级视图内。

- **策略对比库与多标的 12 阶段验证**：并排比较 6 大策略家族与 `H1-Free` PEAD 的样本区间、1×/2×/3× 成本压力、样本外夏普、六体制因果矩阵及前向留存裁决；支持一键执行「预演不拆封」或「正式密封拆封并入库」的 `S1–S12` 科学验证并自动回填实测徽章与淘汰墓志铭。在本地 21 只美股 × 5 年日线湖（`2021-12-13..2026-12-11`，尾部 25% 为独立保留窗，统一 `NEXT_OPEN` 摩擦、扣除 4.5% 无风险利率、存在活跃标的幸存者偏差提示）实测中：`F1_VWAP_CMF_PROXY` 与 `A1_TSMOM_EMA_ADX` 通过 `S1–S9`（`9/12`，保留集 OOS 净收益 `+27.30%` / `+14.90%`、2× 成本 `+25.38%` / `+14.01%`、综合 OOS Sharpe `+1.42` / `+0.86`、PBO `0.35` / `0.40`），但因历史累计试验次数下的 `S10 DSR` 与 `S11` 14 交易日前向影子门禁尚未达成，全部策略均诚实维持 `0/6 Validated`（历史回测不代表未来收益）。
- **策略工坊与回测**：支持自然语言描述编译为经静态量纲与零前视审计的 `L1 dsl_ast` 规则草稿（永久锁定 `RESEARCH_DRAFT`，禁止生成任意 Python 代码）；点击运行因果回测后即时输出多周期三序列资金曲线，并可展开 Walk-Forward（70% IS / 30% OOS）、最多 25 格二维参数高原热力图与内嵌的 `S1–S12` 阶梯证据面板。
- **Polars 因果因子实验室**：直接扫描本机 Parquet 日线分区计算截面 Rank IC、ICIR、HAC t-stat、1d/3d/5d/10d 衰减、Q1→Q5 单调性、`VIF > 5.0` 共线性拦截与 Benjamini-Hochberg FDR 校正；当股票池退市历史覆盖率 `< 95%` 时在顶部强制显示 `EXPLORATORY_SURVIVORSHIP_BIASED` 诚实警示。

![策略工坊与因果回测：NL 草稿、多周期资金曲线与 5×5 二维参数高原热力图](docs/screenshots/v2-strategy-workshop.png)

### A09 交易机会中心与双轨记分卡（`/opportunities`）

将每日扫描结果收敛为确定性规则事件流，严格区分「研究观察」「接近触发」「正式触发」与「已过期」。

- **Wilder ATR 确定性距离**：每条机会明示策略规则、已收盘 K 线日期、距突破/触发的 ATR 距离、参考入场/止损/目标位与盈亏比，点击「研究与计划线 →」直接携带价位打开对应证券研究视图。
- **双轨记分卡**：将 `v2` 多周期前向样本与 `v1` 历史归档严格分轨统计，严禁历史回填（`BACKFILL`）数据混入前向评估；已平仓样本少于 10 笔时自动隐藏胜率。

![A09 交易机会中心：客观规则触发、Wilder ATR 确定性距离与研究计划直达](docs/screenshots/v2-opportunities-a09.png)

### 物理隔离账本、组合优化与复盘假设（`/portfolio`）

以不可变复式记账保证每一笔模拟或手工导入成交都可独立核对，并提供凸优化组合配置工具与盘后复盘账本。

- **四类账本物理隔离**：`SHADOW_VIRTUAL`（自动影子盘）、`LOCAL_PAPER`（本地模拟盘）、`MANUAL_IMPORTED`（手工 CSV 幂等导入）与 `BROKER_READONLY`（只读券商快照）严格分账展示、严禁合并加总；手工未归因成交恒存独立归因状态，不污染策略淘汰评估。
- **`skfolio` 组合再平衡工坊**：内置等权（1/N）、反波动率、风险平价（ERC）、层次风险平价（HRP）与最小 CVaR 五种方法，支持单标上下限与换手约束；换手摩擦由统一撮合模型核算，约束冲突时显式报告 `INFEASIBLE`。
- **假设账本与盘后复盘**：立论冻结后生成不可篡改哈希，允许事后补充归因标签与反思，禁止篡改原始判断。

![隔离账本与组合再平衡工坊：本地模拟盘、实盘永久锁闭与风险平价优化](docs/screenshots/v2-portfolio-books.png)

### 市场发现与设置 / 数据源中心（`/market`、`/settings`）

- **市场发现（`/market`）**：提供按市场（全部 / 美股 / 港股 / A 股 / 加密）、行业板块热力块与 9 大前沿产业主题的快速发现入口，支持 `J / K / Enter` 键盘浏览与客观 Wilder 指标横截面排序。
- **设置与数据源（`/settings`）**：一览 Tier 0 免费/官方数据源通道健康与合规条款（明确阻断 FRED 进入云端 AI/ML）、`$0/月` 预埋的 Tier 1 付费授权接口契约（`US SIP` / `OPRA` / `Nasdaq ITCH L2`）、本机 Parquet 分区缺口检查、A34 WAL 备份与四关只读沙箱恢复演练，以及默认静默的可选 2c / 2.5 GB VPS 插件配额测试。

## 实机性能与体积对比

以下为 `2026-12-13` 在 **Apple Mac mini M4（macOS 26.2 `arm64`，Python `3.12.13`，Electron `35.7.5`，Vite `6.4.6`）** 上对全新构建的冻结桌面应用与本地引擎实测结果（对比仓库旧版 `v4.6.0` 同机基线）：

| 实测维度 | `v4.6.0` 同机基线 | **QuantPilot AI 2.0 实测** | 变化与说明 |
| --- | :---: | :---: | --- |
| 解包 `QuantPilot AI.app` 体积 | `1.02 GB` | **`663 MB`** | **`-35.0%`**（落入 `620–680 MB` 硬目标）；精简未用语言包 + 内置 `960 KB` 原生 Apple-HIG 图标 |
| 安装包 `.dmg` 体积 | `350 MB` | **`240 MB`** | **`-31.4%`**（未签名 `INTERNAL_TEST_BUILD` 内部测试渠道，`.zip` `242 MB`） |
| 前端打包产物（`frontend-dist`） | `154 MB`（`4,030` 文件） | **`1.1 MB`** | **`-99.3%`**；纯 Vite 6 SPA，**`0` `node_modules`**，独立前端 Node 进程归零 |
| 冻结后端侧车（`python-sidecar`） | `605 MB` | **`443 MB`** | **`-162 MB`**；保留 `lxml 6.2.1` + `polars 2.2.0` + `skfolio 1.15.10`，移除冗余重包 |
| 冻结侧车 5× 冷启动耗时 | `2.454 – 3.092 s` | **`1.163 – 1.255 s`** | 首次初始化 `1.255 s`，较 `3.092 s` **提速 2.5×** |
| 冻结侧车空闲常驻内存（RSS） | `~350 MB`（另加独立前端 `~245 MB`） | **`215.8 MB`**（Electron 实机内 **`195.8 MB`**） | 前端独立 Node 内存归零（`0 MB`） |
| `kill -9` 父进程零孤儿看门狗 | 缺失 | **`0.166 s` 自动退出** | **`0` 孤儿进程**残留 |
| 500 标 × 5 年（`630,000` 行）本地分块扫描 | `374 – 414 s`（旧全池链路） | **`67.73 ms`** | Polars 分块扫描子进程峰值 RSS **`197.45 MB`** |
| 本机已填充研究湖规模 | — | **`60,049` 行 Parquet / `29` 标的** | 含 21 只美股 5 年日线（0 缺口）、21 只美股 RTH 4h、港/A/加密 `1d/4h/1h` + **`5,676` 条 SEC EDGAR 四维 PIT 事实**（8 核心美股） |

## 验证与安全底线

为避免主引擎自证，仓库维护 4 项零主引擎耦合的独立复算/因果审计脚本，并与全仓测试及静态门禁一并纳入检查（以下为 `2026-12-13` 实测结果）：

- **四项独立复算与因果审计（全部 PASS）**：
  - [verify_indicators_independent.py](scripts/verify_indicators_independent.py)：`28/28 PASS`（Python 与前端离线镜像 Wilder 指标跨语言误差 `< 1e-10`，预热期严格返回空值）。
  - [verify_backtest_independent.py](scripts/verify_backtest_independent.py)：`21/21 PASS`（独立重放次日开盘撮合、市场费用、滑点与下级周期保守消歧）。
  - [verify_ledger_independent.py](scripts/verify_ledger_independent.py)：`0 FAIL`（纯 SQL + Python 独立审计复式账本五重守恒，同时驱动 `/settings` A34 沙箱恢复演练）。
  - [verify_factor_causality.py](scripts/verify_factor_causality.py)：`4/4 PASS`（前缀截断与未来扰动审计，`lookahead_flips == 0`）。
- **全仓自动化测试与治理门禁（PR #86 合并至 `main` 时 7/7 GitHub Actions 全绿）**：
  - 后端 `pytest`：**全量 `1,960+` 用例全部通过**（含 `e2e_v45` 隔离/退役/安全套件、多标的 12 阶段验证、FTS5/Alembic/Win32 Job Object 与反主观分负向篡改测试）。
  - 前端 Vitest：**`64/64 PASS`**；桌面壳 Node 测试：**`8/8 PASS`**。
  - Playwright 6 视口 × 深浅主题布局合同与 `@axe-core/playwright` 无障碍检查：**`50/50 PASS`**（`0 critical` / `0 serious`）。
  - 静态与契约门禁：OpenAPI **`349` 操作 / `449` Schema `0` 漂移**；`security_scan.py` `0` 问题；`check_indicator_singletons.py` **`0` 豁免**；`check_score_bands.py` `0` 违例；[check_no_subjective_score_in_engine.py](scripts/check_no_subjective_score_in_engine.py) PASS（核心引擎 0 主观 3D/6D 分 + `/confirm-order` HTTP 410）；`check_noqa_budget.py` **`49/50`**。
  - 跨平台桌面构建 CI：GitHub Actions 已同步跑通 `macOS arm64` 与 `Windows x64` 冻结侧车 `--self-check`、打包卫生门禁与未签名安装包构建。
- **交易安全与统计诚实硬约束**：
  - 真实资金委托在数据库级（`live_execution_locked_off = 1`）与运行配置（`TRADING_LIVE_ENABLED=false`）双重永久锁死，旧下单确认接口 `POST /api/signals/confirm-order` 已物理退役（`410 Gone`）。
  - 未收盘 K 线默认不参与评级、扫描与正式策略信号；历史缺失值保留 `null`/`NaN`，绝不以 `0` 或中性常量填补。

## 快速开始

### 环境要求

- 操作系统：macOS（Apple Silicon 已实机验证）；Linux 源码开发可用；Windows x64 已在 GitHub Actions 完成侧车自检与 NSIS 安装包构建，实体 Windows 真机安装尚待验收。
- 运行环境：Python `3.12`、Node.js `22`。
- 个人数据库、Parquet 行情湖与备份默认存放在仓库之外（`~/.quantpilot` 或自定义 `QUANTPILOT_USER_DATA_DIR`），不污染 Git 仓库；环境变量模板见 [.env.example](.env.example)。

### 1. 安装依赖

```bash
git clone https://github.com/curtainchris233-hub/QuantPilot-AI.git
cd QuantPilot-AI

# 安装后端 Python 依赖
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 安装前端依赖
cd ../frontend
npm ci
cd ..
```

### 2. 填充本机 Parquet 研究湖与 SEC EDGAR PIT 财报（推荐）

在仓库根目录执行一次性增量填充脚本（支持幂等续跑，全部通过 `LocalMarketStore.commit_bars()` 单写入口落盘）：

```bash
backend/.venv/bin/python scripts/hydrate_local_research_lake.py
```

默认拉取 24 只跨市场核心标的的 5 年 `1d`、1 年 RTH 感知 `4h` / `1h` 已收盘 K 线，以及 8 只美股核心标的（`NVDA`、`AAPL`、`MSFT`、`AVGO`、`AMD`、`AMZN`、`GOOGL`、`META`）的 SEC EDGAR 四维 PIT 财报事实。填充完成后，可选运行一次约 5 秒的多标的 12 阶段预演审计（默认不拆封保留集）：

```bash
backend/.venv/bin/python scripts/run_v2_universe_12stage_audit.py
```

### 3. 启动本地全栈工作台

终端 1（启动本地 FastAPI 量化侧车，端口 `8000`）：

```bash
cd backend
ENABLE_SCHEDULER=false .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

终端 2（启动 Vite 6 前端开发服务，端口 `5173`）：

```bash
cd frontend
npm run dev
```

打开浏览器访问 `http://127.0.0.1:5173/`。

**首次使用验证**：点击右上角进入 `/stock/NVDA`，确认 5 年日线 K 线与右侧客观市场体制加载完成；点击顶部「双图」与「回放」检验 `1d+4h` 因果截断与底部播放条，并切换右侧「财务」页签核对 SEC EDGAR PIT 财报披露日期与单季还原指标。

### 4. 构建 macOS Apple Silicon 桌面安装包（可选）

```bash
# 1. 构建纯静态前端 SPA（约 1.1 MB）
cd frontend && npm run build && cd ..

# 2. 编排桌面壳、冻结 Python 侧车、执行打包卫生门禁并生成 .dmg
cd desktop
npm ci
npm run build
npm run stage:frontend
npm run stage:sidecar
npm run verify:bundle
npm run dist:mac
```

构建产物位于 `desktop/release/`，当前为未签名 `INTERNAL_TEST_BUILD` 内部测试包，仅用于本机实测验证。

## 技术架构

QuantPilot AI 2.0 收敛为单一本地优先桌面栈，不依赖外部云端数据库或托管边缘服务：

- **桌面与前端（[desktop/](desktop/)、[frontend/](frontend/)）**：`Electron 35` 安全壳（`app://quantpilot.local` 协议与无感本机 Token 注入、POSIX `--parent-pid` 看门狗 + Windows 原生 `Job Object` 零孤儿守卫）+ `Vite 6 + React 19` 纯 SPA + 唯一图表引擎 `Lightweight Charts v5` + `BroadcastChannel` 跨窗同步。
- **本地量化侧车（[backend/](backend/)）**：`FastAPI` 提供本地只环回 API，核心指标统一收敛于 `backend/quant_core/indicators.py`（前端离线镜像跨语言 `< 1e-10` 锁定），统一撮合与风控收敛于 `backend/backtest/execution_model.py`，组合优化收敛于 `backend/quant_core/portfolio_optimizer.py`（`skfolio`），多标的 12 阶段验证位于 `backend/strategy_lab/universe_verifier.py`。
- **本地存储与数据网关**：`SQLite WAL`（含 `v2_global_search_fts` FTS5 全文索引与 `backend/alembic/` 线性迁移）承载控制面、隔离复式账本、3 表不可变假设账本与 SEC 四维 PIT 财报；单标年度分区 26 列 `RAW` Parquet 由 `Polars 2.2 + PyArrow` 分块扫描（全仓 0 `DuckDB` 依赖），所有 Parquet 写入锁定单一入口。
- **完整架构文档与验证报告**：[QuantPilot AI 2.0 总架构蓝图](docs/v2_architecture/README.md) · [独立技术验证实测与验收矩阵](docs/v2_architecture/15_independent_technical_validation_and_acceptance.md) · [可选 VPS 部署说明](deploy/vps/README.md)

## 开发与贡献

提交修改前，请按 [开发宪章](AGENTS.md) 中的门禁清单执行安全扫描、单一真源检查、四项独立复算脚本与前后端测试；修改本说明文档时请遵守 [README 编写规范](docs/README_GUIDELINES.md)。

- [开发宪章（AGENTS.md）](AGENTS.md) · [README 编写规范](docs/README_GUIDELINES.md) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues) · [CI 流水线](.github/workflows/ci.yml)

## 路线图与已知限制

以下事项尚未交付，明确与现有能力区分：

- **桌面签名与跨平台验收**：接入 Apple Developer ID `codesign` + `notarytool` 正式公证渠道，并在 Windows x64 真机完成安装、离线重启与全链路闭环验收。
- **历史退市覆盖扩充**：当前 Tier 0 免费美股股票池以活跃标的为主，因子实验室已自动披露幸存者覆盖率告警，后续计划补齐可验证的历史退市标的 PIT 序列。
- **Tier 1 授权数据源实接**：已在 `backend/data_gateway/contracts.py` 预埋 `US SIP` / `OPRA` / `Nasdaq ITCH L2` 协议契约与能力门禁，待个人接入合规授权源后启用。

## 许可与风险说明

本项目采用 [MIT 许可证](LICENSE)，第三方依赖与数据源条款说明见 [第三方致谢](NOTICE)。

**风险提示**：本软件产出的行情分析、市场体制判断、研究观察、交易机会提醒、历史回测、因子实验与模拟账本成交仅供个人学习与系统化研究验证，不构成任何投资建议，也不暗示未来收益。本软件在数据库与运行配置层面永久锁定关闭真实资金交易委托，任何投资决策及相应风险均由使用者自行承担。
