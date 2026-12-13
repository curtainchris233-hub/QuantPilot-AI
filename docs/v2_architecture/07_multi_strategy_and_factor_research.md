# QuantPilot AI 2.0 — 多策略研究目录、科学因子实验室、验证协议与策略死亡工程规范

> **文档编号**：`docs/v2_architecture/07_multi_strategy_and_factor_research.md`  
> **架构基线**：QuantPilot AI 2.0（经 Round 2 交叉评审仲裁锁定：`Arbitration 2.1 / 3.1 / 3.2 / 3.3 / 3.4 / 5.3 / 6.1 / 6.2 / 7.2`）  
> **核心研究宪章**：**证据唯一（Evidence-Only）· 零主观权重（Zero AI/3D/6D Subjective Weights）· 数据边界诚实（Tier 1/2/3 Gating）· 累计试验零隐瞒（Immutable `N_trials` & Obituary Archive）**

---

## 1. 14 个开源量化/因子/组合项目 × 12 维度深度研究与最终裁决

本节系统解构量化执行引擎（5 个）与因子/策略/组合库（9 个）共 14 个代表性开源项目，严格落实 Round 2 仲裁红线（**标红 GPL-3.0 / LGPL-3.0 / Commons Clause 商业传染边界，正式否决引入 `Riskfolio-Lib` 并收敛至已打包的 `skfolio 1.15.10 + cvxpy-base + clarabel`**；金融数据仓 `OpenBB` AGPL-3.0 拒绝见文档 04 §4.2）。

### 1.1 14 项目全景技术裁决总表

| # | 项目仓库 | 分类 | 核心技术栈 | 协议与商业红线 | 本地离线 | 测试成熟度 | QuantPilot 2.0 最终裁决 | 核心落点与拒绝原因 |
| :-: | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| 1 | `QuantConnect/Lean` | 量化引擎 | C# (.NET) + PythonNet | Apache-2.0 | 中 (Docker/CLI) | 极高 | **洁净室借鉴** | 吸收 `EndTime` 对齐、`Fill/Fee/Slippage/Risk` 正交接口与确定性回归测试；拒绝 .NET CLR |
| 2 | `nautechsystems/nautilus_trader` | 量化引擎 | Rust + PyO3/Cython | **LGPL-3.0** *(修改内核须开源)* | 极佳 (Parquet) | 极高 | **架构范式借鉴（2.0 洁净室 Python/Polars）** | 吸收单核双时钟（`TestClock`/`LiveClock`）、双时间戳（`ts_event`/`ts_init`）与不可变事件账本；2.0 不硬绑 LGPL/Rust |
| 3 | `vnpy/vnpy` (VeighNa) | 量化引擎 | Python + C++ 柜台 + Qt | MIT | 极佳 | 中 | **洁净室借鉴** | 吸收 `BarGenerator` 因果合成与亚洲微结构经验；拒绝 PyQt 耦合与 CTA/Portfolio 引擎分裂 |
| 4 | `freqtrade/freqtrade` | 量化引擎 | Python + Pandas/CCXT/Optuna | **GPL-3.0 红线（零代码复用）** | 极佳 | 极高 | **仅方法论借鉴（严禁复制任何源码）** | 借鉴向量化特征+逐 bar 撮合混合架构、`--timeframe-detail` 下级消歧与 `lookahead`/`recursive` 审计思想 |
| 5 | `mementum/backtrader` | 量化引擎 | 纯 Python (`LineBuffer`) | **GPL-3.0+ 红线** | 极佳 | 低（停滞） | **坚决拒绝** | 维护停滞、纯 Python 逐 bar 慢、GPL-3.0 传染、无截面因子能力；仅保留 `Sizer` 概念 |
| 6 | `microsoft/qlib` | 因子/投研 | Python + Cython + LightGBM/Torch | MIT | 极佳 | 高 | **洁净室借鉴** | 吸收 PIT 对齐、表达式算子、Fit-on-IS 预处理、`TopkDropout` 与 YAML 实验流水线；拒绝重型依赖树 |
| 7 | `polakowo/vectorbt` | 向量化回测 | Python + NumPy + Numba | **Apache-2.0 + Commons Clause 红线** | 极佳 | 高（开源冻结） | **拒绝直接集成（思想借鉴）** | **Commons Clause 禁止打包商业/SaaS 核心功能**；仅借鉴定长数组记录加速参数高原 |
| 8 | `stefan-jansen/alphalens-reloaded` | 因子评估 | Python + Pandas/SciPy | Apache-2.0 | 极佳 | 中高 | **洁净室重构借鉴** | 借鉴 Rank IC/分位单调性/衰减分析，修正其默认 `close` 入场为 `NEXT_OPEN` + 四市场 1x/2x 扣费 |
| 9 | `microsoft/RD-Agent` | AI 研发闭环 | Python + LLM + Docker + Qlib | MIT | 依赖 LLM + Docker | 中 | **架构借鉴 + 强安全重构** | 借鉴 `Hypothesis -> Runner -> EvolvingKB` 案例推理，强制加装 `ThresholdTamperingError` 与累计 `N_trials` |
| 10 | `PyPortfolio/PyPortfolioOpt` | 组合优化 | Python + CVXPY + SciPy | MIT | 极佳 | 高 | **不引入（接口参考）** | 不支持 A/H 股每手步长，新算法慢于 `skfolio`；统一收敛至已装 `skfolio` |
| 11 | `dcajasn/Riskfolio-Lib` | 组合优化 | Python + CVXPY + Statsmodels + NetworkX | BSD-3-Clause | 极佳 | 高 | **否决引入（仲裁 3.1 锁定）** | 引入将新拉 `statsmodels/networkx/arch/matplotlib` 暴增 **`+60–100+ MB`**；已打包 **`skfolio 1.15.10 + cvxpy-base + clarabel`**（仅 `5.08 MB`，剔 `plotly` 省 `12.67 MB`）100% 覆盖 HRP/HERC/NCO/Min-CVaR |
| 12 | `ranaroussi/quantstats` | 绩效分析 | Python + Pandas/SciPy | Apache-2.0 | 极佳 | 中 | **拒绝直接依赖（仅核对公式）** | 拒绝 `extend_pandas()` 全局污染与硬编码 `252`；保留自有 `BacktestMetricsCalculator` |
| 13 | `YunGou-Group/yg_quant` | A 股多因子 | Python + Pandas + QMT | MIT | 佳 | 低 | **拒绝集成（流程参考）** | 强绑定 A 股日频与 QMT，无跨市场/多周期/反过拟合体系 |
| 14 | `OpenByteInc/QuantDinger` | AI 量化 OS | Python + Vue + PG/Redis + MCP | Apache-2.0 | 极佳 | 中高 | **深度设计借鉴** | 借鉴无凭据隔离子进程沙箱、不可变 `code_hash` 快照与 MCP 工具边界，并补齐三源合一 IR 与 12 阶段门禁 |

### 1.2 14 个开源项目 × 12 项核心工程问题详析矩阵

> 12 项标准评估维度：(1) 解决的核心问题；(2) 核心技术栈；(3) 关键源码路径；(4) 核心数据结构；(5) 执行算法；(6) 多周期/跨市场/组合支持；(7) 防未来函数与微结构；(8) 本地离线能力；(9) 策略定义与扩展范式；(10) 测试成熟度；(11) 开源协议；(12) QuantPilot 2.0 工程裁决。

#### A. 量化执行引擎（5 个）

1. **`QuantConnect/Lean`**
   - **(1) 问题**：跨资产跨频率研究、回测与实盘代码同源执行。**(2) 栈**：C# (.NET 8) + PythonNet + Docker CLI。**(3) 路径**：`Engine/`、`Common/Securities/{Fill,Fee,Slippage}Model`、`Common/AlgorithmFramework`。**(4) 结构**：`Slice`、`TradeBar(EndTime)`、`SecurityPortfolioManager`、`OrderTicket`/`OrderEvent`、`Insight`。**(5) 算法**：时间前沿归并事件堆按 `EndTime` 投递 `Slice -> OnData()`，经可插拔撮合/滑点/费用/购买力模型更新账本。**(6) 多周期/组合**：原生 Consolidator + 多币种 CashBook + 五段式 Algorithm Framework。**(7) 防未来/微结构**：以 `EndTime` 驱动杜绝高周期前视，内置 `MarketHoursDatabase`。**(8) 离线**：Docker 本地可跑但绑定自有 zip CSV 格式。**(9) 范式**：继承 `QCAlgorithm` 或五段插件。**(10) 测试**：数千单元 + 确定性回归算法标杆。**(11) 协议**：Apache-2.0。**(12) 裁决**：**洁净室借鉴**（拒绝 CLR，移植 `EndTime`/`available_at_utc` 对齐、正交微结构模型与回归测试）。
2. **`nautechsystems/nautilus_trader`**
   - **(1) 问题**：消除研究（Python）与高频实盘（C++/Rust）双代码漂移。**(2) 栈**：Rust Cargo（Tokio、`mimalloc`、定点数）+ PyO3/Cython + Parquet Catalog。**(3) 路径**：`crates/{core,model,common,execution,backtest,portfolio,risk,persistence}`。**(4) 结构**：`Instrument`、`Bar(ts_event, ts_init)`、`Order` FSM、`OrderFilled`、`Cache`、`MessageBus`。**(5) 算法**：围绕双时钟（`TestClock`/`LiveClock`）按 `ts_init` 单调推进事件驱动 `OrderMatchingEngine` 与 `Strategy`。**(6) 多周期/组合**：全支持多标的/多交易所/多周期/保证金组合。**(7) 防未来/微结构**：双时间戳（发生 vs 到达）堪称反前视与延迟建模黄金标准。**(8) 离线**：极佳，直读本地 Parquet Catalog。**(9) 范式**：事件回调继承 `Strategy`/`Actor`。**(10) 测试**：极高（Rust + pytest 全链路）。**(11) 协议**：**LGPL-3.0**。**(12) 裁决**：**核心范式借鉴，2.0 洁净室 Python/Polars 落地**（移植双时钟、双时间戳与事件账本，规避 LGPL 修改回传与跨平台打包税）。
3. **`vnpy/vnpy` (VeighNa)**
   - **(1) 问题**：中国本土及全球多柜台实盘接入与 CTA 交易。**(2) 栈**：Python + C++ 柜台封装 + PySide6 + SQLite。**(3) 路径**：`vnpy/event/engine.py`、`vnpy/trader/{engine,object}.py`、`vnpy_ctastrategy`、`vnpy_portfoliostrategy`。**(4) 结构**：`Event`、`BarData`、`OrderRequest`/`TradeData`、`BarGenerator`、`ArrayManager`。**(5) 算法**：实盘多线程队列解耦；回测同步逐 bar 推进并在次根按 OHLC 撮合挂单。**(6) 多周期/组合**：CTA 单标与 Portfolio 多标引擎割裂，缺现代截面因子层。**(7) 防未来/微结构**：逐 bar 推进无前视，但缺同根次级周期消歧与跨市场统一微结构。**(8) 离线**：极佳。**(9) 范式**：继承 `CtaTemplate`。**(10) 测试**：中（偏实盘验证，单测覆盖不足）。**(11) 协议**：MIT。**(12) 裁决**：**洁净室借鉴**（吸收 `BarGenerator` 与亚洲规则，拒绝 CTA/Portfolio 引擎分裂与 Qt 耦合）。
4. **`freqtrade/freqtrade`**
   - **(1) 问题**：个人加密货币端到端策略研究、寻优与实盘。**(2) 栈**：Python + Pandas/CCXT/Optuna/SQLAlchemy/FastAPI。**(3) 路径**：`freqtrade/strategy/interface.py`、`optimize/{backtesting,hyperopt}.py`、`optimize/analysis/{lookahead,recursive}.py`。**(4) 结构**：信号 `DataFrame`、`Trade`/`Order` ORM、`DataProvider`、声明式参数边界。**(5) 算法**：混合两段式——向量化算指标/信号矩阵 → 逐时间步资金池/止损/ROI 状态机 + `--timeframe-detail` 盘中消歧。**(6) 多周期/组合**：`merge_informative_pair` 安全 shift 对齐，但深度绑定 24/7 加密，无股市日历/T+1/拆股/PIT 财报。**(7) 防未来/微结构**：业界最实用轻量化反作弊工具链（前缀截断 + 递归预热检测 + 下级周期消歧）。**(8) 离线**：极佳（Feather/Parquet）。**(9) 范式**：单文件 `IStrategy` 类。**(10) 测试**：极高。**(11) 协议**：**GPL-3.0（强传染红线）**。**(12) 裁决**：**纯方法论借鉴，严格零源码复用**。
5. **`mementum/backtrader`**
   - **(1) 问题**：早期 Python 单机事件回测。**(2) 栈**：纯 Python `LineBuffer` + 元类 + Matplotlib。**(3) 路径**：`backtrader/{cerebro,linebuffer,strategy,brokers,sizers,analyzers}`。**(4) 结构**：`LineBuffer`（`[0]`/`[-1]`）、`Cerebro`、`Sizer`。**(5) 算法**：`Cerebro.run()` 逐 bar 同步移动指针。**(6) 多周期/组合**：大规模动态股票池极慢且易错。**(7) 防未来/微结构**：相对索引天然防前视，缺次级消歧与多市场微结构。**(8) 离线**：极佳。**(9) 范式**：元类继承 `bt.Strategy`，类型提示差。**(10) 测试**：低，项目长期停滞维护。**(11) 协议**：**GPL-3.0+**。**(12) 裁决**：**坚决拒绝**。

#### B. 因子、策略与组合库（9 个）

6. **`microsoft/qlib`**
   - **(1) 问题**：AI 多因子截面研究、PIT 数据与实验追踪。**(2) 栈**：Python + Cython + LightGBM/PyTorch + MLflow + YAML。**(3) 路径**：`qlib/data/`、`qlib/backtest/`、`qlib/workflow/`、`qlib/contrib/strategy/TopkDropout`。**(4) 结构**：`(datetime, instrument)` 双索引面板、表达式树、`Exchange`。**(5) 算法**：`DataHandler` 预处理 → 预测分 → `TopkDropout` 控换手调仓 → `Exchange` 涨跌停/成交量撮合。**(6) 多周期/组合**：强于日频截面多标，弱于个人多周期盯盘提醒。**(7) 防未来/微结构**：PIT 财报与 `fit_start/end_time` 严格防泄漏。**(8) 离线**：极佳。**(9) 范式**：YAML Pipeline + 插件。**(10) 测试**：高。**(11) 协议**：MIT。**(12) 裁决**：**洁净室借鉴**（拒绝重型 Torch/MLflow 依赖，移植 PIT、Fit-on-IS 与 `TopkDropout`）。
7. **`polakowo/vectorbt`**
   - **(1) 问题**：Numba 向量化毫秒级扫描万组参数。**(2) 栈**：Python + NumPy + Numba JIT + Plotly。**(3) 路径**：`vectorbt/portfolio/{base,nb,orders}.py`、`vectorbt/records/`。**(4) 结构**：多维广播矩阵 + NumPy 紧凑结构体 `Records`。**(5) 算法**：`@njit` C 级循环并发模拟全部参数列。**(6) 多周期/组合**：支持 `cash_sharing`，无多市场微结构/日历/实盘同源。**(7) 防未来/微结构**：用户手工 shift 易出错。**(8) 离线**：极佳。**(9) 范式**：函数式矩阵编程。**(10) 测试**：高（开源版冻结，演进转闭源 Pro）。**(11) 协议**：**Apache-2.0 + Commons Clause（商业禁区）**。**(12) 裁决**：**坚决拒绝直接集成**（仅借鉴定长数组记录加速思想）。
8. **`stefan-jansen/alphalens-reloaded`**
   - **(1) 问题**：单因子截面预测力、单调性与衰减统计诊断。**(2) 栈**：Python + Pandas/SciPy/Statsmodels。**(3) 路径**：`src/alphalens/{utils,performance,tears}.py`。**(4) 结构**：`MultiIndex(date, asset)` 因子与前向收益表。**(5) 算法**：去极值 → 截面分位分桶 → 逐日 Spearman Rank IC、分位收益与自相关换手。**(6) 多周期/组合**：仅截面统计，无资金撮合。**(7) 防未来/微结构**：**存在致命实战盲区**——默认 `close[t] -> close[t+h]` 收益且不扣四市场费税与 2x 滑点。**(8) 离线**：极佳。**(9) 范式**：纯函数库。**(10) 测试**：中高。**(11) 协议**：Apache-2.0。**(12) 裁决**：**洁净室重构借鉴**（合并入 Polars Factor Lab 并强改 `NEXT_OPEN` + 1x/2x 扣费 + VIF + BH-FDR）。
9. **`microsoft/RD-Agent`**
   - **(1) 问题**：LLM 驱动假设→代码→沙箱→反馈自动量化研发循环。**(2) 栈**：Python + LLM + Docker + Qlib + CBR 知识库。**(3) 路径**：`rdagent/core/`、`workflow/rd_loop.py`、`coder/CoSTEER/`。**(4) 结构**：`Hypothesis`、`Experiment`、`EvolvingKnowledgeBase`、`HypothesisFeedback`。**(5) 算法**：检索历史经验生成假设 → CoSTEER 写码自修 → 跑回测 → 更新 SOTA 与失败知识。**(6) 多周期/组合**：偏日频多因子/ML，无实盘提醒与风控锁。**(7) 防未来/微结构**：**原生缺失累计 `N_trials` 与 DSR 惩罚，易放纵 LLM 数据窥探**。**(8) 离线**：需外部/本地 LLM + Docker。**(9) 范式**：Scenario 模板。**(10) 测试**：中。**(11) 协议**：MIT。**(12) 裁决**：**架构借鉴 + 强制加装冻结门槛锁（`ThresholdTamperingError`）、全局 `N_trials` 与 Holdout 封锁**。
10. **`PyPortfolio/PyPortfolioOpt`**
    - **(1) 问题**：均值-方差、BL、HRP 组合权重与整股分配。**(2) 栈**：Python + CVXPY + SciPy + sklearn。**(3) 路径**：`pypfopt/{efficient_frontier,hierarchical_portfolio,black_litterman,risk_models}.py`。**(4) 结构**：$\mu$、$S$、权重字典。**(5) 算法**：CVXPY 凸规划 + 树二分 + 贪心离散化。**(6) 多周期/组合**：单期静态优化。**(7) 防未来/微结构**：离散分配仅按美股 1 股，不支持 A/H 整手。**(8) 离线**：极佳。**(9) 范式**：类 sklearn 对象。**(10) 测试**：高（算法迭代慢于 `skfolio`）。**(11) 协议**：MIT。**(12) 裁决**：**不引入**（统一收敛至 `skfolio 1.15.10` + 自研四市场整手量化）。
11. **`dcajasn/Riskfolio-Lib`**
    - **(1) 问题**：24 种尾部风险测度（CVaR/CDaR）与聚类分配（HRP/HERC/NCO）。**(2) 栈**：Python + CVXPY + SciPy + Statsmodels + NetworkX + Matplotlib。**(3) 路径**：`riskfolio/src/{Portfolio,HCPortfolio,RiskFunctions}.py`。**(4) 结构**：收益率 `Y`、协方差/互信息矩阵、线性约束。**(5) 算法**：凸规划 + 层次风险平分。**(6) 多周期/组合**：纯组合优化层。**(7) 防未来/微结构**：依赖调用方保证滚动窗口因果。**(8) 离线**：极佳。**(9) 范式**：参数化类。**(10) 测试**：高。**(11) 协议**：BSD-3-Clause。**(12) 裁决**：**`[仲裁 3.1 锁定]` 正式否决引入**！实测引入将拉入 `statsmodels/networkx/arch/matplotlib` 使桌面 Sidecar 膨胀 `+60–100+ MB`；仓库已安装并冻结验证的 **`skfolio 1.15.10 + cvxpy-base + clarabel`**（仅 `5.08 MB`，排 `plotly` 净省 `7.59 MB`）100% 原生覆盖 HRP/HERC/NCO/Min-CVaR/CDaR/Ledoit-Wolf，零算法缺口。
12. **`ranaroussi/quantstats`**
    - **(1) 问题**：快速计算 50+ 绩效指标与 HTML Tearsheet。**(2) 栈**：Python + Pandas/SciPy/Matplotlib。**(3) 路径**：`quantstats/{stats,reports}.py`。**(4) 结构**：日收益率 `pd.Series`。**(5) 算法**：向量化统计。**(6) 多周期/组合**：默认硬编码 `periods=252`，加密/盘中易年化出错。**(7) 防未来/微结构**：无逐笔成本拖累与 MFE/MAE。**(8) 离线**：极佳（禁下载基准）。**(9) 范式**：`extend_pandas()` 猴子补丁。**(10) 测试**：中。**(11) 协议**：Apache-2.0。**(12) 裁决**：**拒绝直接依赖**（禁全局 patch，公式补齐入自有 `BacktestMetricsCalculator`）。
13. **`YunGou-Group/yg_quant`**
    - **(1) 问题**：个人 A 股日频多因子至 QMT 轻量执行。**(2) 栈**：Python + Pandas + ML + QMT。**(3) 路径**：经典单机数据/因子/组合/回测脚本结构。**(4) 结构**：A 股日频面板。**(5) 算法**：截面打分→定期调仓。**(6) 多周期/组合**：仅 A 股日频。**(7) 防未来/微结构**：缺前缀不变式、CSCV/PBO 与 Holdout 锁。**(8) 离线**：佳。**(9) 范式**：脚本式。**(10) 测试**：低。**(11) 协议**：MIT。**(12) 裁决**：**拒绝集成**。
14. **`OpenByteInc/QuantDinger`**
    - **(1) 问题**：Local-First 自托管 AI 原生多资产量化 OS。**(2) 栈**：Python + Vue3 + PG/Redis + Docker + MCP。**(3) 路径**：`backend_api_python/app/`、`library/`、`mcp_server/`、`tests/`。**(4) 结构**：`Strategy API V2`、不可变源码哈希、PIT 因子、`OrderIntent`。**(5) 算法**：无凭据隔离子进程跑策略输出意图，宿主统一风控/撮合/路由。**(6) 多周期/组合**：支持美/港/ETF/加密多市场。**(7) 防未来/微结构**：支持源码哈希锁、PIT 与 WFO/Holdout。**(8) 离线**：极佳。**(9) 范式**：透明 Python V2 + MCP。**(10) 测试**：中高。**(11) 协议**：Apache-2.0。**(12) 裁决**：**深度设计借鉴**（延续无凭据子进程与不可变快照，并升维补齐三源合一 IR、12 阶段反过拟合门禁与策略死亡工程）。

---

## 2. 十大策略家族全景与策略 × 数据三档准入矩阵

QuantPilot 2.0 聚焦**美股高流动性标的 1–5 日波段（`1d`/`4h` 定背景与方向、`1h`/`15m` 择时与精细出场）**主战场，同时兼容港股、A 股与主流加密资产。所有策略均受 **Round 2 仲裁 2.1 三档数据准入硬门禁**约束，绝不伪造免费源中不存在的数据字段：

| 家族 | 中文名称 | 研究优先级 | 数据准入档位 | 持仓周期 | 主战场周期组合 | 代表模型（2.0 内置规范） | 典型胜率 / 盈亏比特征 |
| :-: | :--- | :-: | :-: | :---: | :--- | :--- | :--- |
| **A** | 趋势跟踪（Trend Following） | **P1** | **Tier 1 (全支持)** | 3–20 日 | `1d` / `4h` (辅 `1wk`) | `A1_TSMOM_EMA_ADX_SWING` | 胜率 38%–46%，盈亏比 2.0–3.2 |
| **B** | 短线动量（Short-Term Momentum） | **P1** | **Tier 1 (全支持)** | 1–5 日 | `1d` / `4h` + `1h` | `B1_SWING_3_5D_ATR_MOMENTUM` | 胜率 46%–54%，盈亏比 1.5–2.2 |
| **C** | 均值回归（Mean Reversion） | **P1** | **Tier 1 (全支持)** | 1–5 日 | `1d` + `1h` / `15m` | `C1_TREND_FILTERED_RSI_ZSCORE_MR` | 胜率 58%–68%，盈亏比 0.9–1.3 |
| **D** | 波动率突破（Volatility Breakout） | **P1** | **Tier 1 (全支持)** | 1–7 日 | `4h` / `1d` + `15m` / `1h` | `D1_TTM_SQUEEZE_AND_ORB_BREAKOUT` | 胜率 42%–52%，盈亏比 1.8–2.8 |
| **E** | 市场结构（Market Structure） | **P2** | **Tier 1 (L2 因果原语)** | 1–10 日 | `1d` / `4h` + `1h` / `15m` | `E1_CAUSAL_CHANLUN_AND_SWEEP_RECLAIM` | 胜率 45%–55%，盈亏比 1.8–2.5 |
| **F** | 量价与订单流（Volume/Orderflow） | **P2** | **Tier 1 (强标代理/单所)** | 1–5 日 | `4h` / `1h` + `15m` | `F1_VWAP_CMF_CVD_RESONANCE` | 胜率 48%–56%，盈亏比 1.6–2.2 |
| **G** | 基本面多因子（Fundamental Multi-Factor） | **P3** | **Tier 2 (US PIT + 偏差告警)** | 20–60 日 | `1d` (SEC PIT 对齐) | `G1_PIT_QUALITY_VALUE_MOMENTUM_CS` | 低换手截面超额（`<95%` 挂偏差警示） |
| **H** | 事件驱动（Event-Driven / PEAD） | **P3** | **Tier 3 (`H1-Free` vs BYOK)** | 2–15 日 | `1d` / `4h` (SEC 秒级时间戳) | **`H1-Free`**（随机游走 $\text{SUE}_{\text{RW}}$）/ `H1-Pro` (BYOK) | 高事件盈亏比（免费版无卖方预期 $\sigma_{\text{est}}$） |
| **I** | 统计套利（Statistical Arbitrage） | **P4** | **Tier 3 (延至 Phase 3 研究)** | 2–10 日 | `1d` / `1h` (L2 Kalman) | `I1_SECTOR_COINT_KALMAN_PAIRS` | 市场中性（强制 3%–5% 借券费 + 无 Locate 警告） |
| **J** | 组合与资产配置（Portfolio Allocation） | **P4** | **Tier 1 (`skfolio 1.15.10`)** | 周/月频 | `1d` (跨资产 ETF/多策略) | `J1_DUAL_MOM_AND_HERC_MINCVAR` | 组合级平滑器，显著压低最大回撤 |

---

## 3. Priority 1–6（A–F 家族）完整 12 字段工程级实现规范

### 3.1 家族 A：趋势跟踪 — `A1_TSMOM_EMA_ADX_SWING`

1. **数学定义**：波动率归一化时序动量 $z_t = \frac{C_t / C_{t-L} - 1}{\sigma_{t,W} \cdot \sqrt{L}}$（$\sigma_{t,W} = \text{Std}_W(\ln(C_i / C_{i-1}))$），结合 $\Delta\text{EMA}_t = (\text{EMA}_f - \text{EMA}_s)/\text{ATR}_{14}$ 与 Wilder $\text{ADX}_{14}$：
   $$\text{Long}_t = \mathbb{I}\!\left[z_t > z_{\text{in}} \land \text{EMA}_f > \text{EMA}_s \land \text{ADX}_{14} \ge \theta_{\text{adx}} \land \text{EMA}^{\text{HTF}}_{50,\text{slope}} > 0\right]$$
2. **经济学逻辑**：投资者反应不足、机构分批建仓订单自相关与景气周期惯性驱动趋势延续；波动率缩放与 ADX 过滤可规避无趋势拉锯磨损与尾部崩盘。
3. **唯一真源指标与预热**：`quant_core/indicators.py` 的 `ema`（SMA 种子）、`atr(14, wilder)`、`adx(14, wilder)`、`donchian_channel`；预热 $\ge \max(s, L, 28) + 20 = 80$ 根闭合 bar，预热期严格 `NaN`。
4. **参数边界**：`L` $\in [10, 40]$（步长 5，默认 20）；`fast_ema` $\in [8, 21]$（12）；`slow_ema` $\in [26, 60]$（34）；`adx_min` $\in [15, 28]$（20）；`entry_z` $\in [0.30, 1.10]$（0.55）；风控参数 `atr_stop_mult` $\in [2.0, 3.0]$（默认 2.5，**锁定 `optimizable=false`**）。
5. **精确入场规则**：主周期（`4h`/`1d`）闭合 K 线满足：(a) 因果对齐高周期（`1d`/`1wk`，`available_at_utc <= primary.bar_close_utc`）收盘 $> \text{EMA}_{50}$；(b) $z_t > z_{\text{in}} \land \text{EMA}_f > \text{EMA}_s \land \text{ADX}_{14} \ge \theta_{\text{adx}}$；(c) 防追高 $(C_t - \text{EMA}_f)/\text{ATR}_{14} \le 2.2$；`NEXT_OPEN` 成交。
6. **精确出场规则**：满足任一即次根开盘退出：(a) $z_t < -0.10$；(b) $\text{EMA}_f < \text{EMA}_s$；(c) 跌破 10 根 Donchian 下轨；(d) 持仓满 `max_hold_bars` 且浮盈 $< 0.5R$。
7. **止损/止盈/移动止损**：硬止损 $P_{\text{stop}} = P_{\text{entry}} - 2.5 \times \text{ATR}_{14,\text{entry}}$；不设过早硬止盈封顶（保留右尾），浮盈 $\ge 1.5R$ 激活 Chandelier 吊灯止损 $P_{\text{trail}} = \max_{k \in [\text{entry}, t]} H_k - 2.8 \times \text{ATR}_{14,t}$；同根双触走 `15m` 消歧，否则 `CONSERVATIVE_STOP_FIRST`。
8. **仓位管理**：$w_i = \min\!\left(w_{\max},\ \frac{\sigma_{\text{target}}}{\sigma_{i,\text{ann}}\sqrt{N_{\max}}},\ \frac{r_{\text{trade}}}{(P_{\text{entry}}-P_{\text{stop}})/P_{\text{entry}}}\right)$，默认 $r_{\text{trade}} = 1.0\%$、$\sigma_{\text{target}} = 15\%$、$w_{\max} = 18\%$。
9. **交易成本与流动性**：美股 `ADV20 >= \$20M`、股价 $\ge \$5$、单笔参与率 $\le 5\%$（压力 2%），2x 成本 OOS 净收益必须 $> 0$。
10. **适用市场与周期**：四市场适用，主战场为美股前 500 流动股/行业 ETF 的 `1d` 与 `4h`（辅 `1h`）及 BTC/ETH `4h`/`1d`。
11. **失效机制与熔断**：宽幅无趋势拉锯市（`ADX < 15` 且 60 日 Efficiency Ratio `< 0.25`）；滚动 20 笔胜率 `< 25%` 或触及 `max_allowed_dd_pct` 触发 Guardian 熔断。
12. **验证协议**：完整 12 阶段 + **强制消融实验**（证明 ADX 与 HTF EMA50 相对裸双均线带来真实 OOS Sharpe 增量）+ 2x 成本 + DSR $\ge 90\%$ + PBO $\le 0.35$ + 交易数 $\ge 20$（`1d`）/ $\ge 30$（`4h/1h`）。

### 3.2 家族 B：短线动量 — `B1_SWING_3_5D_ATR_MOMENTUM`

1. **数学定义**：短窗 Wilder ATR 归一化总动量与盘中动量拆解：
   $$M_t^{\text{total}} = \frac{C_t - C_{t-k}}{\text{ATR}_{14,t}\sqrt{k}},\quad M_t^{\text{intraday}} = \frac{\sum_{j=0}^{k-1}(C_{t-j}-O_{t-j})}{\text{ATR}_{14,t}\sqrt{k}},\quad k \in \{3,4,5\}$$
   相对基准强弱 $\text{RS}_t = \ln(C_t/C_{t-k}) - \ln(B_t/B_{t-k})$；多标竞争得分 $S_t = 0.5\text{cs\_rank}(M_t) + 0.3\text{cs\_rank}(\text{RS}_t) + 0.2\text{cs\_rank}(\text{VR}_{1,20})$。
2. **经济学逻辑**：主题资金轮动、卖方评级催化与期权 Gamma 挤压在 1–5 日产生动量延续；拆分盘中与隔夜动量可剔除不可成交跳空幻觉。
3. **唯一真源指标与预热**：`quant_core` 的 `atr(14, wilder)`、`rsi(14, wilder)`、`volume_ratio(1, 20)`、`ema(20)`；预热 $\ge 40$ 根闭合 bar。
4. **参数边界**：`k` $\in [2, 8]$（默认 4）；`entry_m` $\in [0.5, 1.8]$（0.85）；`max_atr_pct` $\in [0.03, 0.12]$（0.075）；`rsi_cap` $\in [72, 84]$（78）；`exclude_overnight_gap` $\in \{\text{False}, \text{True}\}$。
5. **精确入场规则**：主周期 `1d`/`4h` 满足 $M_t \ge \text{entry\_m} \land \text{RS}_t > 0 \land \text{ATR}_{14}/C_t \le \text{max\_atr\_pct} \land \text{VR}_{1,20} \ge 1.15 \land \text{RSI}_{14} \le \text{rsi\_cap}$；可选等待 `1h` 回踩不破 `EMA10_1h` 阳线闭合后 `NEXT_OPEN` 入场降滑点。
6. **精确出场规则**：(a) $M_t < -0.15$；(b) 跌破主周期 `EMA10`；(c) **硬时间止损**：持满 5 个交易日（`1d` 5 根 / `4h` 10 根 / `1h` 32 根）未达 $+1.5R$ 强制平仓。
7. **止损/止盈/移动止损**：紧止损 $P_{\text{stop}} = P_{\text{entry}} - 1.5\text{ATR}_{14}$；$+1.8R$ 平半并将余仓止损抬至 $+0.1R$ 保本，余仓 $1.8\text{ATR}_{14}$ 追踪或 $+3.2R$ 全平。
8. **仓位管理**：$r_{\text{trade}} = 0.8\%$，按 `1 / ATR%` 逆波动配权；最多同时持 6 只，单一 GICS 行业 $\le 2$ 只。
9. **交易成本与流动性**：高成本敏感型！美股强锁 `ADV20 >= \$50M`（买卖价差 `< 5 bps`）；高印花税港股默认高门槛警示；2x 成本测试生死线。
10. **适用市场与周期**：首选美股 `1d`/`4h`（配 `1h` 入场）与高流动加密 `4h`/`1h`；A 股受 T+1 限制仅限日频降频。
11. **失效机制与熔断**：高波均值回归与剧烈风格切换期（5 日动量 Rank IC 转负）、财报季隔夜跳空主导。
12. **验证协议**：12 阶段 + **强制隔夜跳空消融**（对比 `exclude_overnight_gap`）+ 2x/3x 成本压力 + OOS 交易数 $\ge 40$ + `15m` 盘中消歧。

### 3.3 家族 C：均值回归 — `C1_TREND_FILTERED_RSI_ZSCORE_MR`

1. **数学定义**：$Z_t^{\text{BB}} = (C_t - \text{SMA}_{20})/\text{Std}_{20}$（`ddof=0`）、Wilder $\text{RSI}_{2,t}$ / $\text{RSI}_{14,t}$、盘中 $Z_t^{\text{VWAP}} = (C_t - \text{RollingVWAP}_{20})/\text{ATR}_{14}$；顺大势（$C_t > \text{SMA}_{200}^{\text{1d}}$ 且 60 日最大回撤 $< 20\%$）逆小势入场。
2. **经济学逻辑**：健康上升趋势中的优质资产因被动再平衡、ETF 赎回或情绪止损连环抛售产生短期流动性折价，做市与配置买盘在 1–5 日推动向均值回归。
3. **唯一真源指标与预热**：`quant_core` Wilder `rsi`（根绝 1.x Cutler vs Wilder 15.44 点偏差）、`sma`、`bollinger_bands`、`rolling_vwap`、`atr(14, wilder)`；预热 $\ge 210$ 根日线。
4. **参数边界**：`trend_sma_1d` $\in [100, 200]$（200）；`rsi_len` $\in \{2, 5, 14\}$；`rsi14_entry` $\in [26, 36]$ / `rsi2_entry` $\in [5, 15]$；`z_entry` $\in [-2.4, -1.4]$（-1.8）；`exit_ma` $\in [5, 15]$（10）。
5. **精确入场规则**：(a) 大势防接飞刀锁：因果 `1d` $C > \text{SMA}_{200}$ 且近 5 日无单日暴跌 $> 3.5\text{ATR}_{14}$；(b) 主周期满足 $(\text{RSI}_{14,t-1} \le \theta_{\text{os}} \land \text{RSI}_{14,t} > \text{RSI}_{14,t-1} + 2.0 \land C_t > O_t)$ 或 $Z_t^{\text{BB}} \le z_{\text{entry}}$ 收阳止跌；(c) 距财报日 $> 2$ 交易日；`NEXT_OPEN` 入场。
6. **精确出场规则**：快进快出——满足任一即退：(a) 回归收于 `EMA10` / `SMA20` 之上；(b) $\text{RSI}_{14} \ge 60$（或 $\text{RSI}_2 \ge 70$）；(c) 持满 5 个交易日（`1h` 25 根）未回归强制平仓。
7. **止损/止盈/移动止损**：防洗出且封死左尾灾难止损 $P_{\text{stop}} = \min(P_{\text{entry}} - 2.2\text{ATR}_{14},\ L_{\text{signal}} - 0.5\text{ATR}_{14})$；止盈动态锚定均值中轨/VWAP。
8. **仓位管理**：**严禁马丁格尔摊平**；$r_{\text{trade}} = 0.75\%$，单票上限 $12\%$；大盘单日跌 $> 2.5\%$ 或 `VIX > 35` 暂停新开多。
9. **交易成本与流动性**：单笔期望 0.6%–1.8%，强限 `ADV20 >= \$30M`，禁入低流动性小盘与高印花税高频回归。
10. **适用市场与周期**：美股宽基/行业 ETF（SPY/QQQ/IWM）与蓝筹 `1d`/`4h` 及 `1h`/`15m` VWAP 回归；A 股震荡日频次优。
11. **失效机制与熔断**：单边熊市与流动性危机（系统性估值下杀）、个股基本面暴雷；大盘下行体制自动降仓至 0–30%。
12. **验证协议**：12 阶段 + **左尾危机压力测试**（2020-03、2022 熊市 OOS CVaR/MaxDD）+ 消融验证 `SMA200` 与 5 日时间止损 + Stationary Block Bootstrap。

### 3.4 家族 D：波动率突破 — `D1_TTM_SQUEEZE_AND_ORB_BREAKOUT`

1. **数学定义**：TTM Squeeze $\text{SqueezeOn}_t = \mathbb{I}[\text{BB\_Upper}_{20,2.0} < \text{KC\_Upper}_{20,m} \land \text{BB\_Lower}_{20,2.0} > \text{KC\_Lower}_{20,m}]$ + 带宽分位 $\text{BW\_Pct}_t \le q_{\text{bw}}$ + 动量斜率 $> 0$；盘中 ORB 取首两根 `15m` bar $[L_{\text{OR}}, H_{\text{OR}}]$ 满足压缩比 $[0.25, 0.85]\text{ATR}_{14}^{\text{1d}}$ 后放量上破。
2. **经济学逻辑**：波动率压缩-扩张周期与筹码锁定后增量资金打破均衡，引发止损连环触发形成高非对称起爆波段。
3. **唯一真源指标与预热**：`quant_core` 的 `ttm_squeeze`、`bollinger_bands`、`keltner_channels`、`donchian_channel`、`atr(14, wilder)`、`volume_ratio(1, 20)`、`adx`；预热 $\ge 80$ 根。
4. **参数边界**：`squeeze_len` $\in [14, 26]$（20）；`kc_mult` $\in [1.2, 2.0]$（1.5）；`min_squeeze_bars` $\in [3, 10]$（4）；`vol_mult` $\in [1.2, 2.2]$（1.4）；`breakout_len` $\in [15, 30]$（20）。
5. **精确入场规则**：(a) 连续 $\ge \text{min\_squeeze\_bars}$ 处于挤压或 $\text{BW\_Pct} \le 0.25$；(b) 当前闭合棒释放挤压或首破 `breakout_len` 箱体上沿；(c) 强实体收盘 $(C_t-L_t)/\max(H_t-L_t,\epsilon) \ge 0.65$ 且量比 $\ge \text{vol\_mult}$；(d) 因果 `1d` $C \ge \text{EMA}_{50}^{\text{1d}}$；`NEXT_OPEN` 入场。
6. **精确出场规则**：(a) **假突破 3-bar 快速止损**：入场后 3 根主周期内收盘跌回箱体上沿下方立即退出；(b) 收盘跌破 `EMA20` 且 `MACD_hist` 连缩 2 根转负；(c) 持满 15 根未达 $+1.0R$ 时间止损。
7. **止损/止盈/移动止损**：结构+ATR 双锚定 $P_{\text{stop}} = \max(P_{\text{entry}} - 2.0\text{ATR}_{14},\ \text{Box\_Mid} - 0.3\text{ATR}_{14})$；$+2.0R$ 平半，余仓 $2.2\text{ATR}_{14}$ 吊灯追踪至 $+4.0R$。
8. **仓位管理**：$r_{\text{trade}} = 1.0\%$；因低波挤压期 ATR 偏小，**强制设名义权重硬上限 `max_single_weight_pct = 18%`** 防止低波杠杆爆炸。
9. **交易成本与流动性**：突破瞬间强滑点，强制平方根冲击滑点 + `max_bar_volume_pct = 5%`；美股 `ADV20 >= \$20M`，加密 Top 30。
10. **适用市场与周期**：美股成长龙头/ETF `4h`/`1d`（波段主推）与 `15m`/`1h` ORB；加密主流币 `4h`/`1h`。
11. **失效机制与熔断**：高波发散顶部震荡市假突破率 $> 65\%$；连续 5 次在 3 根内假破回落触发观察降仓。
12. **验证协议**：12 阶段 + **强制 `15m` 次级周期消歧** + 消融验证成交量确认与 3-bar 假破退出 + 2x 滑点压力。

### 3.5 家族 E：市场结构 — `E1_CAUSAL_CHANLUN_AND_SWEEP_RECLAIM`（L2 版本化因果原语）

1. **数学定义**：
   - **严格因果分型/笔/中枢（`backend/quant_core/structure/chanlun_causal.py`）**：顶/底分型仅在右侧确认 K 线（第 $t$ 根）闭合时成立，确认戳严格记 `confirm_bar_idx = t`（**严禁回标至 $t-1$ 极值点**）。中枢 $[ZD, ZG] = [\max(l_1,l_2,l_3), \min(h_1,h_2,h_3)]$ 三笔均确认后生效；**3B** 为离开中枢后回抽确认底分型 $L_{\text{pullback}} > ZG$；**1B/2B** 为离开段 MACD 面积（统一 `hist = dif - dea`）背驰且形成因果底分型。
   - **Sweep & Reclaim**：识别近 $N$ 根（默认 20）显著低点 $S_{\text{low}}$，当前棒刺穿 $L_t < S_{\text{low}} - 0.15\text{ATR}_{14}$ 且收盘强收回 $C_t > S_{\text{low}} + 0.10\text{ATR}_{14}$ 伴随 $\text{VR}_{1,20} \ge 1.3$。
2. **经济学逻辑**：止损盘聚集于前低/中枢边缘（流动性池），大资金扫损吸筹后迅速收复（Sweep & Reclaim）或回踩确认支撑（3B）驱动主升浪。
3. **唯一真源指标与预热**：彻底清除 1.x `trend/chanlun.py` 私有 ATR/MACD（曾偏 18.63% / 2×），唯一调用 `quant_core` 的 `atr(14, wilder)`、`macd(12,26,9)`、`ema(50)`、`volume_ratio`；因果状态机预热 $\ge 110$ 根。
4. **参数边界**：`chanlun_lookback` $\in [80, 160]$（110）；`signal_fresh_bars` $\in [1, 3]$（2）；`sweep_lookback` $\in [15, 40]$（20）；`sweep_atr_buf` $\in [0.10, 0.35]$（0.15）；`htf_ema_len` $\in [40, 80]$（50）。
5. **精确入场规则**：(a) 在因果确认棒闭合后触发 2B/3B 或 Sweep 收复；(b) 因果 `1d` 收盘 $> \text{EMA}_{50}^{\text{1d}}$（禁逆熊市裸抄 1B）；(c) 至上方最近显著阻力空间 $\ge 1.8\times$ 风险距离；`NEXT_OPEN` 成交。
6. **精确出场规则**：(a) 跌破结构锚点（Sweep 针尖或确认底分型低点）；(b) 出现因果顶背驰/3S；(c) 跌回突破中枢内部（3B 失效）；(d) 10 根主周期未扩张时间止损。
7. **止损/止盈/移动止损**：结构止损 $P_{\text{stop}} = L_{\text{pivot}} - 0.35\text{ATR}_{14}$（钳位在 $[1.0, 3.0]\text{ATR}_{14}$ 并披露钳位）；$+2.0R$ 平半，$+3.5R$ 或反向卖点全平。
8. **仓位管理**：按精确结构止损距算等 R 仓位（$r_{\text{trade}} = 1.0\%$），单票名义上限 $18\%$。
9. **交易成本与流动性**：严禁按针尖低点或信号收盘价回测，强制 `NEXT_OPEN` + 滑点验证；中低换手。
10. **适用市场与周期**：美股主流科技股/ETF `1d`/`4h`/`1h`、加密 `4h`/`1h`/`15m`、A/H 股日线波段。
11. **失效机制与熔断**：隔夜缺口击穿结构支撑；**若前缀截断审计检出任意 1 次分型重绘（`lookahead_flips > 0`），永久禁止上线**。
12. **验证协议**：**最高等级因果审计（前缀截断 + 未来扰动 0 翻转）** + 递归起点不稳定率 $\le 10\%$ + 12 阶段全套门禁。

### 3.6 家族 F：量价与订单流 — `F1_VWAP_CMF_CVD_RESONANCE`（强标代理/单所边界）

1. **数学定义**：
   - $\text{MFM}_t = \frac{(C_t - L_t) - (H_t - C_t)}{\max(H_t - L_t, \epsilon)}$，$\text{CMF}_{20,t} = \frac{\sum_{i=t-19}^t \text{MFM}_i V_i}{\sum_{i=t-19}^t V_i}$；
   - **订单流模式诚实分层**：加密具备真实 `taker_buy_base_vol` 时用 $\Delta V_t = 2V_t^{\text{buy}} - V_t$ 并硬标 `orderflow_mode = REAL_DELTA` + `venue_scope = SINGLE_EXCHANGE:BINANCE_SPOT`；**股票免费层无 SIP/L2 逐笔**，使用因果柱内代理 $\widehat{\Delta V}_t = V_t \cdot \frac{C_t - O_t}{\max(H_t - L_t, \epsilon)}$ 并强制标 `orderflow_mode = BAR_PROXY`；
   - Amihud 流动性改善：$-\ln(\text{ILLIQ}_{20,t}/\text{ILLIQ}_{60,t})$。
2. **经济学逻辑**：持续收盘于上半区、站稳机构成本锚 VWAP 且温和放量反映真实买盘吸筹；缩量回调而 CVD/OBV 维持高位呈现隐性吸筹背离。
3. **唯一真源指标与预热**：`quant_core` 的 `rolling_vwap`、`cmf`、`obv`、`volume_ratio`、`ema`、`atr(14, wilder)`、`rsi(14, wilder)`；预热 $\ge 60$ 根。
4. **参数边界**：`vwap_len` $\in [10, 30]$（20）；`cmf_min` $\in [0.02, 0.15]$（0.05）；`vr_min` $\in [1.05, 1.60]$（1.15）；`rsi_bounds` $\in [48, 74]$；`cvd_win` $\in [3, 10]$（5）。
5. **精确入场规则**：(a) 因果 `1d` $C > \text{EMA}_{50}^{\text{1d}}$；(b) 主周期站稳 `RollingVWAP` 且 `EMA10 > EMA20`；(c) $\text{CMF}_{20} \ge \text{cmf\_min} \land \text{CVD\_Slope} > 0 \land \text{VR}_{5,20} \ge \text{vr\_min}$；(d) 剔除高潮出货：$\text{VR}_{1,20} \le 3.5 \land \text{RSI}_{14} \le 74$；`NEXT_OPEN` 入场。
6. **精确出场规则**：(a) $\text{CMF}_{20} < -0.02$ 且跌破 `RollingVWAP`；(b) 涨 $> 8\%$ 后现 $\text{VR}_{1,20} \ge 2.2 \land \text{MFM}_t \le -0.4$ 高位派发；(c) 8 根主周期盈利 $< 0.5R$ 时间止损。
7. **止损/止盈/移动止损**：$P_{\text{stop}} = \min(\text{RollingVWAP} - 0.5\text{ATR}_{14},\ P_{\text{entry}} - 1.8\text{ATR}_{14})$；$+2.0R$ 减半保本，余仓沿 `RollingVWAP` 或 $2.0\text{ATR}_{14}$ 追踪。
8. **仓位管理**：$r_{\text{trade}} = 1.0\%$，优先配于 Amihud 改善高分位标的，单票上限 $16\%$。
9. **交易成本与流动性**：天然过滤高活跃成交标的；须经 `quant_core/quality.py` 清洗集合竞价成交量毛刺，显式披露 US `1h` 与 `1d` 成交量 15%–19% 差异。
10. **适用市场与周期**：美股高流动个股/ETF `4h`/`1h`/`15m`（`BAR_PROXY`）与加密 `1h`/`4h`（`SINGLE_EXCHANGE`）。
11. **失效机制与熔断**：暗池大宗占比飙升、季末四巫日/指数调仓日被动巨量脉冲（事件过滤器标注剔除）。
12. **验证协议**：12 阶段 + **强制消融**（纯价格 vs 价格+CMF/VWAP/CVD 量价共振证明增量）+ `REAL_DELTA` vs `BAR_PROXY` 差异审计。

---

## 4. Priority 7–10（G–J 家族）结构化工程规范（含免费层诚实修订）

| 维度 | G. 基本面多因子（Tier 2） | H. 事件驱动 PEAD（Tier 3 · **双轨 `H1-Free` / `H1-Pro`**） | I. 统计套利（Tier 3 · **Phase 3 研究态**） | J. 组合与大类资产配置（Tier 1 · **`skfolio 1.15.10`**） |
| :--- | :--- | :--- | :--- | :--- |
| **代表模型** | `G1_PIT_QUALITY_VALUE_MOMENTUM_CS` | **`H1-Free`**：`H1_FREE_SEC_PEAD_SUE_RW`<br>**`H1-Pro`**：`H1_PRO_CONSENSUS_PEAD`（需 BYOK 预期源） | `I1_SECTOR_COINT_KALMAN_PAIRS`（L2 因果 Kalman 原语） | `J1_DUAL_MOM_AND_HERC_MINCVAR` |
| **核心数学定义** | 行业中性化 + MAD 5× 去极值合成：$S_{i,t} = w_1 z(\text{ROE\_TTM}) + w_2 z(\text{FCF\_Yield}) + w_3 z(\text{RevGrowth}) + w_4 z(\text{Mom}_{12\text{-}1}) - w_5 z(\text{Vol}_{60})$ | **`[仲裁 2.1 锁定]` 免费版删除无法获取的卖方预期 $\sigma_{\text{est}}$**，改写为季节性随机游走盈利惊喜：<br>$\text{SUE}_{\text{RW}} = \frac{\text{EPS}_q - \text{EPS}_{q-4}}{\text{Std}_{8\text{q}}(\text{EPS}_k - \text{EPS}_{k-4})} \ge 1.5$<br>联动 SEC `acceptanceDateTime` 映射首个交易日跳空 $\text{Gap} \ge 1.5\text{ATR}_{14}\%$ + $\text{RVOL} \ge 2.0$ + 收阳；<br>BYOK 接入卖方一致预期后方解锁 `H1-Pro` ($\text{SUE} = (\text{EPS}_{\text{act}}-\text{EPS}_{\text{est}})/\sigma_{\text{est}}$) | 残差价差 $s_t = \ln P_{A,t} - (\hat{\alpha}_t + \hat{\beta}_t \ln P_{B,t})$，动态对冲比 $\hat{\beta}_t$ 由因果 Kalman Filter 逐期更新，$z_t = (s_t - \mu_{60})/\sigma_{60}$ | 1. 双动量：$r_{i,126} > r_{\text{SGOV},126}$ 且相对动量前 $K$，不达标切入 `SGOV`；<br>2. 基于 Ledoit-Wolf 收缩协方差，通过唯一门面 **`backend/quant_core/portfolio_optimizer.py`（`skfolio 1.15.10 + cvxpy-base + clarabel`，绝不引 `Riskfolio-Lib`）** 求解 `HRP` / `HERC` / `NCO` / `Min-CVaR` |
| **特殊数据与 PIT 硬门禁** | **仅对美股 SEC EDGAR `sec_xbrl_facts_pit` 开放**；强制计算 `survivorship_coverage_ratio`，`< 95%` 置顶 **`SURVIVORSHIP_BIAS_WARNING`**；A/H 股无公告级 PIT 时硬拒绝历史 `as_of` 回测 | 严格绑定 SEC `submissions.acceptanceDateTime`（秒级区分 BMO/AMC）；**缺卖方预期时 `H1-Pro` 硬拒并自动引导至 `H1-Free`**；禁止拿普通跳空伪装财报 | 滚动 120–252 日 Engle-Granger 协整 $p < 0.05$ 且半衰期 $H_L \in [2, 20]$ 日；**免费版降为 Phase 3 研究态**，强制按保守 **3%–5% 年化借券费 + 2× 滑点** 估算并显式标示“无券商 Locate 清单” | 覆盖跨资产 ETF（SPY/QQQ/TLT/GLD/DBC/SGOV）或通过 12 阶段验证的多策略净值母池 |
| **入场/调仓/出场** | 月/双周频 `TopkDropout`（单次换手 $\le 30\%$），买前 15%、跌出前 35% 退；图表标 **`PORTFOLIO_REBALANCE_MARKER`** | 财报首个完整交易日确认放量收阳后 `NEXT_OPEN` 入场；持 5–15 日或跌破跳空日最低价 $L_{t_0}$ 止损 | $|z_t| \ge 2.0$ 双腿开仓，$|z_t| \le 0.3$ 止盈，$|z_t| \ge 3.8$ 或 $p > 0.15$ 或超 $2 H_L$ 止损；图表锁 **`PAIR_SPREAD_ONLY`** | 周/月频 + 偏离 $\ge 3\%$ 再平衡；组合 20 日年化波动超标启动波动率目标缩放 |
| **仓位与风险约束** | 15–30 只，单票 $\le 8\%$，单行业 $\le 25\%$，等权或逆波 | 单事件风险 $\le 0.8\%$，单票 $\le 12\%$，单财报周总敞口 $\le 40\%$ | 单对总敞口 $\le 20\%$，净 Beta $\in [-0.1, +0.1]$ | 单资产/单策略风险贡献 $\le 35\%$；`SGOV` 集中度豁免声明于 `RiskPolicyProfile` |
| **专属验证门槛** | 行业中性化 Rank IC $\ge 0.03$、ICIR $\ge 0.40$、5 分位单调 $\ge 0.80$、BH-FDR 显著、幸存者覆盖披露 | 事件时间戳因果审计、剔除 Top-2 极端暴涨后期望仍 $> 0$、2x 滑点存活 | 双腿真实佣金 + 3%–5% 借券费 + 2x 滑点下 OOS Sharpe $\ge 0.80$ 且结构性脱钩止损有效 | 样本外 Calmar 提升、MaxDD 较 60/40 基准压降、年化换手拖累 $< 0.8\%$ |

---

## 5. 统一 Polars 科学因子实验室协议（`backend/factor_lab/`）

2.0 合并 1.x 割裂的 `backend/engine/factors/` 与 `backend/strategy_lab/factors.py` 为唯一 Polars 引擎 **`backend/factor_lab/`**，实现**“因子注册即 `StrategySpec v2` 特征，验证通过一键转策略”**：

1. **分块 Polars 算子引擎与严格合规守卫**：
   - 按 **`<= 100` 标的/批分块**调用 `pl.scan_parquet` 计算时序算子（`ts_delay`, `ts_delta`, `ts_mean`, `ts_std`, `ts_rank`, `ts_corr`, `ts_decay_linear`, `ts_zscore`）与横截面算子（`cs_rank`, `cs_zscore`, `cs_quantile`, `cs_neutralize`），内置 AST 静态禁止负偏移；
   - **FRED 零入参硬锁**：所有 `ai_training_allowed == 0` 的 FRED/ALFRED 序列在因子面板构建阶段被 100% 硬拦截，禁止进入因子合成或 LightGBM 模型。
2. **预处理防泄漏规范（Fit-on-IS）**：
   - 预热期与缺失财报严格保留 `NaN` 排除出当日截面（绝不填 0 或全样本均值）；截面覆盖 `< 70%` 标 `LOW_COVERAGE`；
   - 每日截面执行 **MAD 去极值**（截断至 $\text{Median} \pm 5 \times 1.4826 \times \text{MAD}$）→ Z-Score → **行业 + 对数市值（Log Market Cap）OLS 正交中性化**；多因子合成权重仅在 IS 训练窗拟合。
   - 当宇宙 `survivorship_coverage_ratio < 95%` 时，实验报告强制挂 **`EXPLORATORY_SURVIVORSHIP_BIASED`** 徽标且默认仅展示 **Long-Only 扣费净值**。
3. **全套因子统计学评价矩阵（含 BH-FDR 多重检验校正）**：

| 评估维度 | 核心统计指标 | 精确计算口径 | 有效因子参考门槛 |
| :--- | :--- | :--- | :--- |
| **预测效力** | Pearson IC & Spearman **Rank IC** | 因子值 $f_{i,t}$ 与 **`NEXT_OPEN` 可执行远期收益** $r^{\text{exec}}_{i, t+1 \to t+h}$ 逐期截面相关均值 | $|\overline{\text{Rank IC}}| \ge 0.025$（1–5d） / $\ge 0.035$（20d） |
| **稳定性与显著性** | **ICIR & Newey-West HAC t-stat** | $\text{ICIR} = \overline{\text{IC}}/\text{Std}(\text{IC})$；重叠多日收益强制用 Newey-West HAC（`lag = horizon - 1`） | $|\text{ICIR}| \ge 0.30$、$|t_{\text{HAC}}| \ge 2.0$、同向胜率 $\ge 53\%$ |
| **多重检验校正** | **Benjamini-Hochberg FDR ($q$-value)** | 对同批次/同族测试的 $M$ 个候选因子 $p$ 值执行 BH-FDR 校正，防止批量挖因子假阳性 | 校正后 $q_{\text{FDR}} \le 0.05$ 方可进入入池候选 |
| **分层经济收益** | **Quantile Returns & Monotonicity** | 切分 $K=5/10$ 等频桶，经 `ExecutionModel v2` 以 `NEXT_OPEN` 输出 **1x 与 2x 成本压力净值** | 单调性 $\rho(q, \bar{r}_q) \ge 0.80$；Top 组扣 2x 成本跑赢等权基准 |
| **时效与共线性** | **Decay Curve / 自相关 / Corr & VIF** | 网格 `h = (1, 3, 5, 10, 20)` 拟合半衰期 $T_{1/2}$ 与排序自相关 $\rho_1$；计算 $\text{VIF}_j = 1/(1-R_j^2)$ | $|\text{corr}| \ge 0.70$ 触发冗余告警；**$\text{VIF}_j > 5.0$ 禁止并列线性加权** |

---

## 6. 机构级 12 阶段不可绕过验证与反过拟合协议（`UnifiedStrategyVerifier`）

所有 `StrategySpec v2` 申请从 `RESEARCH_DRAFT` 晋级至 `VALIDATED_OOS` 或获得 `FORMAL` 发射权限，必须全部通过以下 **12 阶段冻结门禁**。门槛快照在启动前由服务端写死，任何客户端或 AI 修改企图立即抛出 **`ThresholdTamperingError`** 并写入安全审计日志：

| 阶段 | 验证模块 | 精确工程实现与统计公式 | 冻结硬门槛（不可篡改） |
| :-: | :--- | :--- | :--- |
| **S1** | **数据完整性与 PIT 审计** | 校验缺口、OHLC 合法性、复权一致性、`survivorship_coverage_ratio` 及基本面/事件 `available_at_utc <= bar_close_utc` | 0 致命数据损坏；含财报/事件策略 100% `pit_verified = true` |
| **S2** | **因果性与递归稳定性审计** | (1) 前缀截断不变式（$\ge 10$ 检查点）；(2) 未来扰动不变式；(3) 预热起点 `0` vs `+45` 重叠尾段一致性 | **`lookahead_flips == 0`**（一票否决）；`future_perturbation == 0`；起点不一致率 $\le 15\%$ |
| **S3** | **真实微结构基线回测** | `NEXT_OPEN` + 四市场税费/滑点/T+1/涨跌停/整手/5% ADV + 下级周期盘中消歧 + Gross vs Net 成本拖累 | 正常收敛，留存完整复式账本与 `conservative_fallback_count` |
| **S4** | **一次性盲测保留集（Holdout Vault）** | 锁定末段 20% 历史为盲测区；每次解封写入不可删除 `research_trials` 台账绑定 `dataset_fingerprint` | 盲测净收益 $> 0$；同一数据集累计解封 **$\ge 3$ 次标 `HOLDOUT_POLLUTED`**（最高 `WARN`，禁 `FORMAL`） |
| **S5** | **净化滚动前推（Purged & Embargoed WFO）** | 滚动切分 IS → Purge + Embargo（剔除跨切分点持仓重叠样本防泄漏）→ 拼接 OOS 评估 | OOS Sharpe $\ge 0.60$；OOS 净收益 $> 0$；MaxDD $\le 35\%$；已平仓笔数 $\ge 20$ (`1d`) / $\ge 25$ (`4h`) / $\ge 30$ (`1h/15m`) |
| **S6** | **2D Moore 参数高原测试** | 仅在 IS 扫 $\le 81$ 格（全量计入 `N_trials`），$3\times 3$ Moore 邻域：$S_{\text{plateau}} = 0.55\text{SR}_c + 0.45\overline{\text{SR}}_{\text{nbr}} - 0.50\text{Std}_{\text{nbr}}$ | 必须为 `ROBUST_PLATEAU`（邻域正夏普占比 $\ge 70\%$），严拒 `ISOLATED_SPIKE` |
| **S7** | **强制组件消融实验（Ablation）** | 逐一剥离趋势过滤、成交量、止损/追踪、隔夜跳空、高周期共振对比完整版 vs 极简裸基线 OOS | 严防伪复杂过拟合：无增量或仅靠删少数亏损单凑出收益触发 `COMPLEXITY_WARNING` |
| **S8** | **2x / 3x 成本与 2% ADV 压力** | 佣金与滑点调至 `2.0x` 和 `3.0x`，单根成交量上限从 `5%` 收紧至 `2%` 重跑 | **2x 成本 OOS 净收益必须 $> 0\%$**（硬门禁），3x 成本展示弹性衰减 |
| **S9** | **Block Bootstrap & Monte Carlo** | Politis-Romano 平稳分块自助法（1,000 次保留自相关）+ 次序打乱 / 随机 5% 漏单 / 恶劣滑点冲击 | Bootstrap p50 / 95% 下界为正；$P_{95}(\text{MaxDD}) \le 1.5 \times \text{MaxAllowedDD}$ |
| **S10** | **多重检验与过拟合概率（DSR + CSCV/PBO）** | 1. **DSR**（Bailey & López de Prado）：以该家族/数据集**不可扣减累计 `N_trials`**、偏度 $\hat{\gamma}_3$、峰度 $\hat{\gamma}_4$ 校正夏普显著性；<br>2. **CSCV / PBO**（$S = 16$ 块组合划分） | **$\text{DSR} \ge 90.0\%$ 且 $\text{PBO} \le 0.35$**（$\text{PBO} > 0.60$ 直接 `REJECT`） |
| **S11** | **零资金影子盘前向验证** | 在统一账本 `book_type = 'SHADOW_VIRTUAL'` 实时运行，**仅计 `execution_origin = 'FORWARD'` 与 `ATTRIBUTED_STRICT`** | $\ge 14$ 交易日、$\ge 10$ 笔已平仓交易、前向回撤 $< 0.7 \times \text{MaxAllowedDD}$、漂移受控 |
| **S12** | **人工复核与受控签批** | 完整审计包（快照哈希、12 阶段证据、代码差异、回撤压力）显式签批 | 仅放行精确 `snapshot_id`，改 1 字节自动失效 |

---

## 7. 客观因果 `Trend × Volatility` 体制 × 策略适应性矩阵（零主观权重）

**硬铁律**：彻底禁止使用 LLM、3D 融合分、6D 研究分或人工静态权重为市场环境分配策略系数。所有体制判定与适应性配权 100% 源于**因果基准指标 + 历史 OOS 切片实测统计**。

### 7.1 客观因果市场体制分类器（`Regime Classifier v2`，通过 `prefix_invariant` 验证）

基于市场基准（US `SPY`/`QQQ` + CBOE `VIX`；HK `2800.HK`；CN `000300.SH`；Crypto `BTC-USDT`）在闭合时刻前的历史数据：
- **趋势轴（Trend Axis）**：
  - `UPTREND`：$C^{\text{bench}}_t > \text{EMA}_{50} > \text{EMA}_{200} \land \text{ADX}_{14} \ge 20 \land \text{Slope}_{20}(\text{EMA}_{20}) > 0$；
  - `DOWNTREND`：$C^{\text{bench}}_t < \text{EMA}_{50} \land (\text{EMA}_{50} < \text{EMA}_{200} \lor \text{DD}_{60} > 10\%)$；
  - `SIDEWAYS`：其余震荡态。
- **波动率轴（Volatility Axis）**：基于 20 日已实现年化波动率（美股辅以 CBOE `VIX`）相对过去 252 个交易日的因果滚动分位 $\text{VolRank}_{252}$：
  - `LOW_VOL`：$< 35\%$（US 约 `VIX < 15`）；`NORMAL_VOL`：$35\%–75\%$；`HIGH_VOL_STRESS`：$> 75\%$（或 `VIX > 25`）。
- 笛卡尔积形成 **6 个核心正交体制状态**。

### 7.2 经验 Bayes 收缩配权与十大家族适应性矩阵

- **小样本屏蔽门禁**：策略在某体制 $r$ 下的 OOS 已平仓笔数 **$n_{s,r} < 10 \implies$ 强制标 `INSUFFICIENT_EVIDENCE`**，禁显胜率、不赋予高置信权重。
- **经验 Bayes 收缩估计（防止单体制小样本过拟合）**：
  $$\widetilde{\text{SR}}_{s,r} = \frac{n_{s,r}}{n_{s,r} + \kappa}\widehat{\text{SR}}_{s,r} + \frac{\kappa}{n_{s,r} + \kappa}\widehat{\text{SR}}_{s,\text{all}},\quad (\kappa = 20)$$
  仅当 $\widetilde{\text{SR}}_{s,r} > 0.30$ 且该体制 OOS Profit Factor $\ge 1.15$ 时允许满额运行；若 $\widehat{\text{SR}}_{s,r} < 0$（且 $n_{s,r} \ge 15$），自动触发 `REGIME_THROTTLE`（减仓至 25% 或休眠切入 `SGOV`）。

| 策略家族 | `UPTREND + LOW/NORM VOL` | `UPTREND + HIGH VOL` | `SIDEWAYS + LOW VOL` | `SIDEWAYS + HIGH VOL` | `DOWNTREND + NORM VOL` | `DOWNTREND + HIGH VOL (CRISIS)` | 运行态机器回填证据字段 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A. 趋势跟踪** | 强适应先验（主力） | 中等（波动率缩放降杠杆） | 易磨损（ADX 降频） | 强失配（双向拉锯） | 仅空头/现金停泊 | 现金停泊/反向趋势 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **B. 短线动量** | 强适应先验（龙头轮动） | 较高（严控隔夜与 ATR 上限） | 中性（局部主题） | 强失配（次日即反转） | 弱（死猫跳陷阱） | 强制降仓/熔断 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **C. 均值回归** | 高胜率先验（顺势回踩） | 谨慎（放大止损防剧震） | **最强适应先验（箱体高抛低吸）** | 中等（放宽 Z-Score） | 失配警示（大势拦截） | **硬熔断禁开多** | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **D. 波动率突破** | 强适应（蓄势起爆） | 弱（带宽已发散） | 观察蓄势（突破前夜） | 假破高发（3-bar 止损） | 仅向下破位 | 禁追多，待波动收敛 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **E. 市场结构** | 强适应（3B 回踩/扫损） | 中等（加宽结构缓冲） | 强适应（箱体边 Sweep） | 中等（防深刺穿） | 严控抄底（禁无共振 1B） | 现金防守为主 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **F. 量价/订单流** | 强适应（放量吸筹推升） | 中等（过滤高潮派发） | 强适应（缩量吸筹背离） | 弱（恐慌抛售主导） | 仅避险板块逆势流 | 现金防守 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **G. 基本面多因子** | 稳健超额（质量+动量） | 偏防御（低波+质量） | 稳健超额（价值+质量） | 风格切换剧烈（低换手） | 相对抗跌（低波防御） | 绝对收益承压 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **H. 事件驱动 PEAD** | 强适应（超预期漂移） | 中等（严守跳空底止损） | 强适应（独立 Alpha） | 中等（宏观噪音干扰） | 弱（借利好出货） | 暂停事件追多 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **I. 统计套利 (P3)** | 稳健低 Beta | 强适应（离散度扩大） | 强适应（协整稳定） | **强适应（价差波动丰厚）** | 稳健（市场中性） | 警惕流动性踩踏脱钩 | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |
| **J. 组合与配置** | 全天候权益超配 | 自动降波缩放 | 稳健均衡配置 | 风险平价压制单点冲击 | 绝对动量切债/金/现金 | **核心压舱石 (`SGOV`/国债/黄金)** | `{oos_n, oos_sr, oos_pf, oos_dd, shrunk_sr, status}` |

---

## 8. 策略死亡工程（`StrategyMortalityEngine`）、机会联锁与研究知识库

### 8.1 统一策略生命周期状态机

```mermaid
stateDiagram-v2
    [*] --> RESEARCH_DRAFT
    RESEARCH_DRAFT --> RESEARCH_BACKTEST : "编译为不可变 StrategySnapshot"
    RESEARCH_BACKTEST --> VALIDATED_OOS : "S1-S10 全通 (服务端权威 PASS)"
    RESEARCH_BACKTEST --> REJECTED : "S1-S10 任一硬门禁失败 (写 FailureTaxonomy)"
    VALIDATED_OOS --> SHADOW_PROVING : "启动零资金 SHADOW_VIRTUAL 影子盘 (S11)"
    SHADOW_PROVING --> ACTIVE_CHAMPION : "满 >=14 交易日 & >=10 笔 FORWARD & 漂移受控"
    SHADOW_PROVING --> WATCH_DEGRADED : "触及预警线 (0.7x MaxDD / 轻度漂移)"
    ACTIVE_CHAMPION --> WATCH_DEGRADED : "触发软降级 (自动降权 50%)"
    WATCH_DEGRADED --> ACTIVE_CHAMPION : "冷静期满且连续恢复达标"
    WATCH_DEGRADED --> PAUSED_BY_GUARDIAN : "触及硬熔断或连续未恢复"
    ACTIVE_CHAMPION --> PAUSED_BY_GUARDIAN : "M1-M6 硬熔断 (立即禁开新仓)"
    SHADOW_PROVING --> PAUSED_BY_GUARDIAN : "影子期触及回撤红线"
    PAUSED_BY_GUARDIAN --> RETIRED_OBITUARY : "确认失效 -> 永久归档墓志铭写入 research_kb"
    PAUSED_BY_GUARDIAN --> SHADOW_PROVING : "仅允许全新 snapshot_id 重走验证"
    RETIRED_OBITUARY --> [*]
```

### 8.2 六大定量死亡与降级触发器（严禁被非归因/偏离成交污染）

**输入洁净性硬锁（`[仲裁 7.2]`）**：`StrategyMortalityEngine.evaluate_all()` **仅消费 `book_type IN ('SHADOW_VIRTUAL', 'LOCAL_PAPER')` 且 `execution_origin = 'FORWARD'` 且 `attribution_status = 'ATTRIBUTED_STRICT'`** 的已结算成交；所有 `UNATTRIBUTED`（`"未归因"`）与 `ATTRIBUTED_DEVIATED`（人为偏离计划）成交被物理隔离，绝不把人的纪律问题误判为策略死亡！

| 编号 | 监测维度 | 预警/降权线（→ `WATCH_DEGRADED`，仓位自动降 50%） | 硬熔断线（→ `PAUSED_BY_GUARDIAN`，禁开新仓） | 永久退役判定（→ `RETIRED_OBITUARY`） |
| :-: | :--- | :--- | :--- | :--- |
| **M1** | **绝对回撤红线** | $\text{ForwardDD} \ge 0.70 \times \text{MaxAllowedDD}$ | $\text{ForwardDD} \ge 1.00 \times \text{MaxAllowedDD}$（或超 OOS MaxDD $1.35\times$） | 确认非外部单点数据故障误报 |
| **M2** | **CUSUM 均值漂移** | $S_n = \max(0, S_{n-1} + (\mu_{\text{OOS}} - r_n - \delta)) > h_{\text{warn}}$ | $S_n > h_{\text{kill}}$（单侧 $p < 0.01$，$n \ge 15$）或前向 Sharpe $< 0$ 连持 $\ge 20$ 交易日 | 连续 2 个窗口确认统计衰减 |
| **M3** | **滑点与容量恶化** | 近 10 笔实际滑点均值 $> 1.8 \times \text{ModelSlippage}$ | 近 10 笔持续 $> 2.5 \times \text{ModelSlippage}$ 或流动性拒单率 $> 20\%$ | 实盘冲击永久吞噬全部期望收益 |
| **M4** | **底层因子 IC 衰减** | 关联核心因子滚动 60 日 Rank IC $< 0.015$ | 滚动 60 日 Rank IC 连 $\le 0$ 且 120 日 $t_{\text{HAC}} < 0.5$ | 因子 Alpha 拥挤失效，下线重研 |
| **M5** | **策略池冗余剪枝** | 与同市场主力策略近 60 日日收益相关 $\rho \ge 0.70$ | $\rho \ge 0.75$ 且自身 Fitness 显著低于主力（`AUTO_PRUNE` 候选） | 淘汰冗余低效副本防止虚假分散 |
| **M6** | **市场体制失配** | 当前体制 $\widetilde{\text{SR}}_{s,r} < 0.20$ | 失配体制下亏损加速触发 M1/M2 | 周期性失配保持 `REGIME_THROTTLED` 休眠；全天候失效则退役 |

> **防误杀护栏**：除 M1 硬回撤立即触发外，软降级/淘汰须满足 `cooldown_days = 3` 连续确认；维持单市场最低观察池 `min_per_market_floor = 1`；自动晋升/淘汰严格仅作用于零资金 `SHADOW_VIRTUAL`。

### 8.3 `StrategyMortalityEngine → UnifiedSignalHub` 强制事件联锁矩阵（`[仲裁 5.3]`）

| 策略快照状态 | 新发射 `FORMAL` 机会/提醒 | 未确认 `WATCH`/`NEAR`/`TRIGGERED` | 已确认 `PLAN` / 活跃持仓 | 活跃持仓 **`RISK_STOP`** | 历史记分卡 & **`N_trials`** |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **`WATCH_DEGRADED`** | 允许，强制挂琥珀徽标 `降级观察（建议降权50%）` | 保留并同步降级徽标 | 正常跟踪 | **100% 强制激活** | 正常计入 |
| **`PAUSED_BY_GUARDIAN`** | **硬阻断**；订阅置 `AUTO_PAUSED_GUARDIAN` 并发 1 条 A09 通知 | 禁转计划，标 `策略已熔断` | 保留只读，禁加仓，仅管理出场 | **100% 强制激活** | **不可删改，全量保留** |
| **`RETIRED_OBITUARY` / `REVOKED_NON_REPRODUCIBLE`** | **永久硬阻断**；订阅置 `AUTO_CLOSED_RETIRED` 并附墓志铭深链 | 批量转 `EXPIRED (reason=STRATEGY_RETIRED)` | 置顶红标 `策略已退役 · 仅管理风险退出` | **100% 强制激活** | **永久只读保留且 `N_trials` 永不扣减** |

### 8.4 结构化策略墓志铭（`StrategyObituary`）与受控 `research_kb`

当任一策略进入 `RETIRED_OBITUARY`，系统自动生成不可变验尸 JSON 写入 SQLite `retirement_obituaries` 与 `research_kb`：

```json
{
  "obituary_id": "obit_20261213_0042",
  "snapshot_id": "snap_8f3c...a91d",
  "strategy_id": "b1_swing_3_5d_atr_momentum",
  "family": "short_term_momentum",
  "active_window_utc": ["2026-08-01T20:00:00Z", "2026-12-10T20:00:00Z"],
  "death_cause_codes": ["M2_CUSUM_DRIFT", "M3_SLIPPAGE_EROSION"],
  "oos_expected_vs_forward_actual": {
    "oos_sharpe": 1.18,
    "forward_sharpe": -0.34,
    "oos_win_rate_pct": 52.4,
    "forward_win_rate_pct": 38.9,
    "forward_trades_attributed_strict": 36,
    "modeled_slippage_bps": 6.5,
    "realized_slippage_bps": 19.2,
    "max_allowed_dd_pct": 12.0,
    "realized_max_dd_pct": 12.4
  },
  "dominant_regimes_during_life": ["SIDEWAYS_HIGH_VOL: 64%", "DOWNTREND_NORM_VOL: 22%"],
  "attribution_summary_zh": "前向运行 36 笔严格归因交易期间，市场 64% 时间处于高波震荡体制，短窗动量隔夜跳空后次日频繁反转，且实际滑点达模型值 2.95 倍，CUSUM 漂移检验确认统计失效并触及 12% 回撤红线。",
  "actionable_lesson_for_kb": "美股 3-5 日短动量在高波震荡体制 (VolRank>75%) 须强制休眠；流动性门槛需提升至 ADV20>=$50M 并改用 1h 回踩入场降低滑点。"
}
```

**`research_kb` 四大核心实体与受控 RD-Loop 护栏**：
1. 四实体：`HypothesisRecord`（可证伪假设与预期失效体制）、`ExperimentLineage`（绑定快照与不可删减累计 `N_trials`）、`FailureTaxonomy`（标准病因词典：`LOOKAHEAD_LEAK`、`COST_EROSION_2X`、`OVERFIT_ISOLATED_SPIKE`、`HIGH_PBO_LOW_DSR`、`INSUFFICIENT_SAMPLES`、`REGIME_COLLAPSE`、`REDUNDANT_HIGH_CORR`、`LIVE_DRIFT_DECAY`）与 `ObituaryArchive`。
2. 受控 RD-Loop 红线：(a) 新假设生成前强制 RAG 检索 `ObituaryArchive` 与 `FailureTaxonomy`，禁止重复验证已证伪方向；(b) AI 仅可输出 L1 `dsl_ast`（受四重静态与量纲审计）；(c) 任何修改冻结门槛、缩小区间或偷看 Holdout 的企图抛出 `ThresholdTamperingError`；(d) 严格限制 `max_trials_per_session` 保护全家族 DSR 预算。

---

## 9. 超越普通技术指标工具：持续可比较策略库（Comparable Strategy Registry & 五维证据卡）

> **核心研究立场**：普通技术指标工具只能回答“某只股票今天 RSI/MACD 有没有交叉”，或者给出一张隐藏滑点、不计换手、随时删改失败记录的孤立回测曲线；**QuantPilot AI 2.0 策略实验室（Workspace 04）的绝对核心是「持续可比较策略库（Comparable Strategy Registry）」**——让每一条策略快照都在同一套不可篡改的五维标尺下横向比较，并在数月真实前向追踪中机械化回答最核心的问题：**哪条策略值得保留（`RETAIN`），哪条必须降权（`DEMOTE`），哪条应当立即淘汰入棺（`RETIRED`）？**

### 9.1 统一五维比较契约：`StrategyComparisonRecord`（SQLite 视图 + JSON Schema）

所有已编译并进入研究、验证、影子前向或退役状态的策略快照，均通过单一规范 SQLite 视图 **`v_strategy_comparison_registry`** 汇聚输出同一份不可剪裁的 **`StrategyComparisonRecord`**（作为 Workspace 04 策略比较总表与五维证据卡的唯一数据契约）：

| 审计支柱 | 规范字段清单 | 工程口径与防造假铁律 |
| :--- | :--- | :--- |
| **支柱 1 · 样本维度**<br>*(Sample Provenance)* | `universe_id`, `symbol_count`, `timeframe`, `date_range`, `trade_count_n`, `parquet_snapshot_sha256`, `pit_grade` | 强绑定不可变 `parquet_snapshot_sha256`（可一键复算）；`trade_count_n < 10` 全站屏蔽胜率；`pit_grade` 诚实区分 `PIT_VERIFIED` / `PARTIAL_SURVIVORSHIP_WARN`（`<95%` 必告警） / `NON_PIT_EXPLORATORY` |
| **支柱 2 · 成本维度**<br>*(Cost & Friction Ledger)* | `commission_model`, `slippage_bps_p50`, `gross_cagr`, `net_cagr`, `cost_drag_pct`, `turnover_annual`, `stress_1x_2x_3x_breakeven_mult` | 唯一消费 `backend/backtest/execution_model.py`（禁自定义 bps）；同屏对比毛年化 vs 净年化与成本拖累；明确给出 OOS 净收益归零时的成本临界倍数（`< 2.0x` 硬拒 `FORMAL`） |
| **支柱 3 · 样本外表现**<br>*(Out-of-Sample & Robustness)* | `is_sharpe`, `oos_sharpe`, `oos_decay_ratio`, `wf_folds_passed`, `mc_p95_max_dd`, `deflated_sharpe_p`, `n_trials` | 强制展示样本内→样本外衰减比 `oos_decay_ratio = oos_sharpe / is_sharpe`（`is_sharpe <= 0` 时返 `null`）；`n_trials` 绑定家族级只增不减累计试验账本，防多重检验假阳性 |
| **支柱 4 · 市场适应性**<br>*(Market Regime Adaptability)* | `regime_matrix`（`UP_LOW_VOL` / `UP_NORMAL` / `UP_HIGH_VOL` / `RANGE_LOW_VOL` / `RANGE_HIGH_VOL` / `DOWN_TREND` 因果 Sharpe & 期望 R 矩阵）, `best_regime`, `failure_regime` | 与 §7.1 因果体制分类器 1:1 对齐（`UP_LOW_VOL`=`UPTREND+LOW_VOL`、`UP_NORMAL`=`UPTREND+NORM_VOL`、`UP_HIGH_VOL`=`UPTREND+HIGH_VOL`、`RANGE_LOW_VOL`=`SIDEWAYS+LOW_VOL`、`RANGE_HIGH_VOL`=`SIDEWAYS+HIGH_VOL`、`DOWN_TREND`=`DOWNTREND`）；单体制 `n < 10` 硬标 `INSUFFICIENT_EVIDENCE`，严禁零样本瞎猜适应性 |
| **支柱 5 · 前向模拟记录**<br>*(Forward Paper/Shadow Record)* | `forward_days`, `forward_trades_n`, `forward_net_expectancy_r`, `live_vs_bt_slippage_drift_bps`, `forward_decay_status`, **`retention_verdict`** | 仅统计 `book_type IN ('SHADOW_VIRTUAL', 'LOCAL_PAPER') AND execution_origin = 'FORWARD' AND attribution_status = 'ATTRIBUTED_STRICT'`；`BACKFILL`、手工单与偏离单硬隔离；输出四态留存裁决：**`RETAIN 保留` / `WATCH 观察` / `DEMOTE 降权` / `RETIRED 淘汰`** |

#### SQLite 规范视图（`v_strategy_comparison_registry`）

```sql
CREATE VIEW IF NOT EXISTS v_strategy_comparison_registry AS
SELECT
    s.snapshot_id,
    s.strategy_id,
    s.version_tag,
    s.family,
    s.lifecycle_state,
    -- Pillar 1: Sample Provenance
    v.universe_id,
    v.symbol_count,
    v.timeframe,
    v.date_range_start_utc || '..' || v.date_range_end_utc AS date_range,
    v.trade_count_n,
    v.parquet_snapshot_sha256,
    v.pit_grade,
    -- Pillar 2: Cost & Friction Ledger
    v.commission_model,
    v.slippage_bps_p50,
    v.gross_cagr,
    v.net_cagr,
    v.cost_drag_pct,
    v.turnover_annual,
    v.stress_1x_2x_3x_breakeven_mult,
    -- Pillar 3: Out-of-Sample & Robustness
    v.is_sharpe,
    v.oos_sharpe,
    CASE WHEN v.is_sharpe > 0 THEN ROUND(v.oos_sharpe / v.is_sharpe, 4) ELSE NULL END AS oos_decay_ratio,
    v.wf_folds_passed,
    v.mc_p95_max_dd,
    v.deflated_sharpe_p,
    t.cumulative_n_trials AS n_trials,
    -- Pillar 4: Market Regime Adaptability
    v.regime_matrix_json,
    v.best_regime,
    v.failure_regime,
    -- Pillar 5: Forward Paper/Shadow Record (Strictly FORWARD + ATTRIBUTED_STRICT)
    COALESCE(f.forward_days, 0) AS forward_days,
    COALESCE(f.forward_trades_n, 0) AS forward_trades_n,
    f.forward_net_expectancy_r,
    f.live_vs_bt_slippage_drift_bps,
    COALESCE(f.forward_decay_status, 'PRE_SHADOW') AS forward_decay_status,
    m.retention_verdict,
    m.verdict_reason_codes_json,
    m.obituary_id
FROM strategy_snapshots s
JOIN strategy_validation_runs v ON v.snapshot_id = s.snapshot_id AND v.is_latest = 1
JOIN research_family_trials t ON t.family = s.family
LEFT JOIN v_forward_strict_summary f ON f.snapshot_id = s.snapshot_id
LEFT JOIN strategy_mortality_state m ON m.snapshot_id = s.snapshot_id;
```

#### `StrategyComparisonRecord` 规范 JSON 示例（如实映射当前 `0/6 Validated` 基线与前向追踪结构）

```json
{
  "snapshot_id": "snap_a1_tsmom_v2_3_0_9f4a21c8",
  "strategy_id": "a1_tsmom_ema_adx_swing",
  "version_tag": "v2.3.0",
  "family": "trend_following",
  "lifecycle_state": "RESEARCH_BACKTEST",
  "validation_status_badge": "UNVALIDATED_RESEARCH_CANDIDATE",
  "sample_provenance": {
    "universe_id": "us_liquid_core_50",
    "symbol_count": 50,
    "timeframe": "1d",
    "date_range": "2019-01-02..2026-12-11",
    "trade_count_n": 148,
    "parquet_snapshot_sha256": "e4b9d1c2f7a0...8c31",
    "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
    "survivorship_coverage_ratio": 0.884
  },
  "cost_ledger": {
    "commission_model": "US_EQUITY_REALISTIC_V2",
    "slippage_bps_p50": 6.2,
    "gross_cagr": 0.168,
    "net_cagr": 0.131,
    "cost_drag_pct": 0.037,
    "turnover_annual": 4.8,
    "stress_1x_2x_3x_breakeven_mult": 2.45
  },
  "oos_robustness": {
    "is_sharpe": 1.32,
    "oos_sharpe": 0.78,
    "oos_decay_ratio": 0.5909,
    "wf_folds_passed": "4/5",
    "mc_p95_max_dd": -0.214,
    "deflated_sharpe_p": 0.912,
    "n_trials": 37
  },
  "regime_adaptability": {
    "matrix": {
      "UP_LOW_VOL":     { "n": 44, "oos_sharpe": 1.42, "expectancy_r": 0.48, "status": "VALID" },
      "UP_NORMAL":      { "n": 39, "oos_sharpe": 1.05, "expectancy_r": 0.34, "status": "VALID" },
      "UP_HIGH_VOL":    { "n": 14, "oos_sharpe": 0.41, "expectancy_r": 0.12, "status": "VALID" },
      "RANGE_LOW_VOL":  { "n": 22, "oos_sharpe": -0.18, "expectancy_r": -0.07, "status": "THROTTLE" },
      "RANGE_HIGH_VOL": { "n": 18, "oos_sharpe": -0.64, "expectancy_r": -0.29, "status": "THROTTLE" },
      "DOWN_TREND":     { "n": 11, "oos_sharpe": -0.35, "expectancy_r": -0.15, "status": "THROTTLE" }
    },
    "best_regime": "UP_LOW_VOL",
    "failure_regime": "RANGE_HIGH_VOL"
  },
  "forward_record": {
    "forward_days": 0,
    "forward_trades_n": 0,
    "forward_net_expectancy_r": null,
    "live_vs_bt_slippage_drift_bps": null,
    "forward_decay_status": "PRE_SHADOW",
    "retention_verdict": "WATCH",
    "verdict_rationale_zh": "尚未满 S11 14 交易日 / 10 笔前向严格归因样本（当前全库处于 Phase 0 诚实 0/6 Validated 基线），禁止发射 FORMAL 信号，进入影子观察池。"
  },
  "mortality_link": {
    "active_triggers": [],
    "obituary_id": null
  }
}
```

### 9.2 衔接诚实 `0/6 Validated` 基线与 `StrategyMortalityEngine` 的长期「留 vs 杀」裁决机制

持续可比较策略库绝不是静态榜单，而是把 **Phase 0 诚实基线（`0/6 Validated`）**、**12 阶段验证门禁（§6）** 与 **`StrategyMortalityEngine`（§8 `M1..M6` + `StrategyObituary`）** 串成一条横跨数月真实前向运行的淘汰流水线：

| 留存裁决 (`retention_verdict`) | 对应策略生命周期 | 机械化判定条件（五维联合门禁） | 对信号与模拟仓位的联动动作 | 面向用户的“留 vs 杀”决策含义 |
| :---: | :--- | :--- | :--- | :--- |
| **`RETAIN 保留`** | `ACTIVE_CHAMPION` | S1–S12 全通（`2x` 成本净正、`DSR >= 0.90`、`PBO <= 0.35`）+ 前向 `forward_days >= 14` 且 `forward_trades_n >= 10`（严格 `FORWARD + ATTRIBUTED_STRICT`）+ 无 `M1..M6` 触发 + 滑点漂移 `<= 1.8x` | 允许正常发射 `FORMAL` 信号；按体制矩阵给 `100%` 基准风险预算（失配体制自动缩仓） | **经受住数月样本外与真实前向考验的核心保留资产**，允许进入组合配置母池 |
| **`WATCH 观察`** | `RESEARCH_BACKTEST` / `VALIDATED_OOS` / `SHADOW_PROVING` | 通过或待完成回测/WFO 但尚未攒足 S11 前向证据（如 **当前 Phase 0 `0/6 Validated` 全部 6 个核心家族候选均诚实落于此列**），或前向出现轻度漂移未达冷却期确认 | **仅限 `SHADOW_VIRTUAL` 零资金前向证明与 `RESEARCH_OBSERVE`**，严格禁止伪装成 `FORMAL` | **“待证伪候选”**：持续记录每日真实前向成交、滑点漂移与体制暴露，用时间而非参数拟合验证 |
| **`DEMOTE 降权`** | `WATCH_DEGRADED` / `PAUSED_BY_GUARDIAN`（可修复） | 触发 `StrategyMortalityEngine` 预警线（`M1` 回撤 `>= 0.70x`、`M2` CUSUM 警告、`M3` 实测滑点 `> 1.8x`、`M4` 因子 IC 衰减、`M5` 同池相关性 `>= 0.70` 或 `M6` 处于 `failure_regime`） | 自动挂琥珀降级徽标，**风险预算减半（50%）或体制休眠（0%）**；`PAUSED_BY_GUARDIAN` 立即暂停新开仓，但 **100% 保持活跃持仓 `RISK_STOP`** | **“失血降权止损”**：区分是暂时进入 `failure_regime`（可等待体制切换恢复）还是结构性边缘侵蚀 |
| **`RETIRED 淘汰`** | `RETIRED_OBITUARY` / `REVOKED_NON_REPRODUCIBLE` / `REJECTED` | 触发 `M1..M5` 硬熔断并确认失效、S1–S10 致命失败（如未来函数 / `2x` 成本击穿 / `PBO > 0.60` / 3 次解封 Holdout），或历史不可复现撤销（如 Phase 0 **`rsi_reversion@v2` 标 `REVOKED_NON_REPRODUCIBLE`**） | **永久硬阻断新 `FORMAL` 信号**，自动生成不可变 `StrategyObituary` 写入 `research_kb`，**保留完整五维档案与 `n_trials` 永不删除** | **“永久入棺防重蹈覆辙”**：失败策略与存活策略同屏可筛可查，彻底消灭事后删除烂策略带来的幸存者幻觉 |

> **长期追踪心法**：用户在 3–6 个月内无需靠“感觉某指标最近好不好用”拍脑袋，只需在策略库主表按 `retention_verdict`、`oos_decay_ratio`、`stress_1x_2x_3x_breakeven_mult`、`live_vs_bt_slippage_drift_bps` 与当前市场体制适应度一键排序——**活下来的靠真实前向净期望与低滑点漂移留任，死掉的带着 `M1..M6` 验尸报告永远留在墓志铭中约束下一代假设。**

---

## 10. 投研体系强制 CI 验收门禁

1. **`test_strategy_data_tier_gates.py`**：验证缺少卖方预期时 `H1-Pro` 硬拒并引导 `H1-Free`；验证 `survivorship_coverage_ratio < 0.95` 时 G 类与 Factor Lab 必出 `SURVIVORSHIP_BIAS_WARNING` 与 `EXPLORATORY_SURVIVORSHIP_BIASED`；验证 A/H 股无 PIT 时历史基本面回测被阻断。
2. **`test_factor_lab_causality_and_compliance.py`**：验证 `verify_factor_causality.py` 离线 0 泄漏、FRED `ai_training_allowed = 0` 序列入参抛阻断异常、BH-FDR 与 `VIF > 5.0` 拦截正确、100 标分块 Polars 扫描 RSS `<= 320 MB`。
3. **`test_retirement_opportunity_cascade.py`**：验证策略切入 `RETIRED_OBITUARY` 或 `REVOKED_NON_REPRODUCIBLE` 后，(a) 新收盘 K 线产生 `0` 条 `FORMAL` 信号；(b) 未确认 `TRIGGERED` 转为 `EXPIRED`；(c) 已有持仓触及止损仍成功发射 `RISK_STOP`；(d) 历史记分卡与 `research_trials.N_trials` 计数 100% 不变。
4. **`test_regime_matrix_zero_subjective_weights.py`**：验证 `Regime Classifier v2` 通过 `prefix_invariant` 测试、$n_{s,r} < 10$ 必返回 `INSUFFICIENT_EVIDENCE` 且全链路 `0` 引用 `scoring/fusion.py` 或任何人工/AI 主观权重。
5. **`test_threshold_tampering_and_holdout_vault.py`**：验证篡改冻结门槛抛 `ThresholdTamperingError`、同一数据集解封 Holdout 第 3 次自动打标 `HOLDOUT_POLLUTED` 且 `formal_eligible = 0`。
6. **`test_comparable_strategy_registry_and_retention_verdict.py`**：验证 `v_strategy_comparison_registry` 完整输出全部 5 大支柱字段（无 `null` 冒充 `0`）、`BACKFILL` 与 `UNATTRIBUTED` 成交 `0` 污染 `forward_trades_n`、未满前向门槛策略严禁输出 `RETAIN`，以及 `REVOKED_NON_REPRODUCIBLE`（`rsi_reversion@v2`）自动锁定 `RETIRED` 裁决且不可从策略库隐藏。
