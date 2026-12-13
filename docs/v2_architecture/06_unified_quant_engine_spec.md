# QuantPilot AI 2.0 — 统一量化执行引擎架构规范（`quantpilot_engine_v2`）

> **文档编号**：`docs/v2_architecture/06_unified_quant_engine_spec.md`  
> **架构基线**：QuantPilot AI 2.0（经 Round 2 交叉评审仲裁锁定：`Arbitration 1.4 / 3.1 / 3.2 / 3.3 / 3.4 / 4.4 / 5.1 / 5.2 / 5.4 / 7.1 / 7.2 / 7.3`）  
> **核心工程宪章**：**单一真源（Single Source of Truth）· 零未来函数（Zero Lookahead）· 一次编译六端同源（Compile Once, Run Everywhere）· 零主观综合分（Evidence-Only, Zero Subjective Weights）**

---

## 1. 现状碎片化审计与 Phase 0 强制清债硬闸门

### 1.1 终结 1.x 六大结构性碎片

对 QuantPilot 1.x 代码库的源码级审计证实，在 W0–W2 修复了若干核心数学模块（`backend/quant_core/indicators.py`、`causality.py`、`backtest/execution_model.py`）之后，架构骨架层仍存在严重的并行碎片化：

| 碎片维度 | QuantPilot 1.x 实证现状 | QuantPilot 2.0 唯一收口目标 |
| :--- | :--- | :--- |
| **执行与回测引擎（7 路并行）** | `BacktestEngine`（单标）、`PortfolioBacktester`（硬编码 `1d` 与 `YYYY-MM-DD`）、`signal_backtester`（无 T+1/涨跌停/止损）、`ShadowEngine`（私有撮合循环）、`deployment_runner`（3,052L 巨石，L174–180 在线覆写风控）、`bot_runner + LocalPaperAdapter`（硬编码 `\$1 + 5bps`）、`trend/*`（私有缠论/记分卡） | **单一九段式确定性内核 `quantpilot_engine_v2`** + 双时钟（`HistoricalReplayClock` / `LiveBarClock`）；单标仅是 `len(universe) == 1` 特例 |
| **策略与信号定义（4 套互斥）** | `backtest/strategies.py`（16 类）、`engine/dsl_compiler.py`（仅截面无状态机）、`engine/sandbox_runner.py` + `strategy_lab/ast_sandbox.py`（双沙箱）、`signal_registry.py` + `pattern_matrix.py` + `builtin_portfolio_adapters.py`（600L 胶水） | **唯一 `StrategySpec v2` → `CompiledStrategyIR` → 不可变 `StrategySnapshot (SHA-256)`** + 唯一 `python_v2_sandbox` |
| **模拟/虚拟/实盘账本（5 路脑裂）** | `simulated_*`、`shadow_*`（0 行却垄断 Stage 11）、`engine_virtual_*`（含 80 笔回填单）、`execution_orders/fills`（曾出 25 条孤儿成交）、`manual_ledger_events` | **唯一 6 表不可变复式账本**（按 `book_type` 物理隔离 + 数据库级实盘硬锁 `live_execution_locked_off=1`） |
| **信号与告警表（7 表分裂）** | `alert_ledger`、`price_alerts`、`signal_events`、`trade_signals`、`signal_ledger_entries`、`engine_formal_signals`、`trend_alert_events` | **唯一 `UnifiedSignalHub`**（`unified_signal_events` + `signal_deliveries` + `signal_posterior_outcomes` + A09 6 元组幂等去重） |
| **组合优化器（双处重复）** | `backtest/validator.py` 与 `trading/portfolio_diagnostics.py` 各自编写 `skfolio` 调用 | **唯一门面 `backend/quant_core/portfolio_optimizer.py`**（绑定已打包 `skfolio 1.15.10 + cvxpy-base + clarabel`，否决 `Riskfolio-Lib`） |
| **主观评分 vs 证据驱动** | `scoring/fusion.py` 3D 静态加权（含 `uzi_skill_adapter` 启发式加减分）与 `engine/quant_analysis.py` 6D 静态分双轨打架 | **立刻退役 6D 分；永久禁止 3D 分进入选股排序/策略/信号/个股 Tab 1**；全栈改用客观体制 + 策略 OOS 证据 |

### 1.2 Phase 0 不可跳过清债门禁（`V-01..V-08`，`[仲裁锁定]`）

在合入任何 QuantPilot 2.0 新特性 PR 之前，必须先行完成以下 **8 项 P0 历史验证与会计真实性清债**并全绿通过 CI：

1. **`V-01` 撤销不可复现历史 `VALIDATED` 记录**：执行一次性 DB 迁移将 `rsi_reversion@v2`（产于 Wilder 修复前的 `+110.78%` OOS 幽灵记录）降级为 `REVOKED_NON_REPRODUCIBLE`；所有验证记录强绑定 `code_hash + indicator_manifest_hash + dataset_sha256`，任一失配自动置 `STALE_CODE_CHANGED`。
2. **`V-02` 诚实面对 `0/6 Validated` 现状**：在冻结门槛 `DEFAULT_FROZEN_THRESHOLDS` 下诚实展示 `0/6` 核心家族通过前向验真，严禁通过调低门槛制造虚假绿灯。
3. **`V-03` 隔离历史回填单并统一 Stage 11**：为订单/成交新增不可变 `execution_origin`（`FORWARD | MANUAL_IMPORT | BROKER_SNAPSHOT | BACKFILL | REPLAY`），将既有 80 笔历史回填成交统一标为 `BACKFILL`（计入 Stage 11 笔数 `== 0`）；将 Stage 11 唯一切换至统一账本 `book_type = 'SHADOW_VIRTUAL'`，退役空表 `shadow_sessions`/`shadow_trades`。
4. **`V-04` 停用静态基准 JSON 冒充运行业绩**：禁止前端或报告读取静态历史回测文件 `shadow_fleet_benchmarks.json` 作为影子舰队实时运行态表现。
5. **`V-05` 统一因子库偏差标注**：现有未补齐行业中性化、FDR 与退市覆盖的因子结果强制加挂 `EXPLORATORY_SURVIVORSHIP_BIASED` 徽标，默认仅展示 Long-Only 扣费净值。
6. **`V-06` 四项独立复算脚本锁入 CI PR Gate**：将 `scripts/verify_indicators_independent.py`、`verify_backtest_independent.py`、`verify_ledger_independent.py`（v2）与 `verify_factor_causality.py` 全部接入 `.github/workflows/ci.yml` 离线确定性夹具，任一 FAIL 阻断合并。
7. **`V-07` 修复 `RC-06` 组合约束断层**：修复 `backend/engine/portfolio_backtester.py` 硬编码 `cash_buffer = 0.0` 问题，统一 `PortfolioSpec`（`cash_buffer`、`max_turnover`、`min_trade_threshold`、`board_lot`、`current_weights`）贯通配置预览、回测与模拟盘，断言 `consistency.same == true`。
8. **`V-08` 封堵全部绕过 `execution_model.py` 的活体违规入口**：**物理删除 `POST /api/signals/confirm-order`**（原 `backend/api/signals.py`，返回 404/410）；将 `backend/backtest/cash_parking.py`、`robustness.py`、`signal_backtester.py`、`LocalPaperAdapter`、`planner` 与 `portfolio_optimizer` 换手估算 100% 接入唯一 `backend/backtest/execution_model.py`；删除 `backend/scoring/fusion.py` 私有 `filter_closed_bars`，全栈唯一调用 `backend/data_gateway/closed_bars.py::select_closed_bars`。

---

## 2. 唯一九段式确定性流水线与双时钟并发内核

### 2.1 九段式核心流水线（单标、多标、日频与盘中全统一）

系统内部只允许存在一条从宇宙解析到复式账本与记分卡的确定性流水线；单标的回测是 `len(universe) == 1` 的特例；市场扫描与图表标记是对阶段 5 的只读截断投影：

```mermaid
flowchart LR
    S1["1. Universe & Scope Resolver\n(显式范围 + 退市/幸存者覆盖率)"] --> S2["2. Calendar-Aligned Bars & PIT\n(select_closed_bars + merge_asof\navailable_at_utc <= bar_close_utc)"]
    S2 --> S3["3. Single-Source Indicators\n(quant_core/indicators.py\n唯一数学 + 预热严格 NaN)"]
    S3 --> S4["4. Strategy Compiler & Snapshot\n(StrategySpec v2 -> CompiledStrategyIR\n不可变 SHA-256 StrategySnapshot)"]
    S4 --> S5["5. Signal, Proximity & A09 Hub\n(跃迁信号 + evaluate_near\nFORMAL / RESEARCH_OBSERVE / RISK_STOP)"]
    S5 --> S6["6. Portfolio Constructor\n(quant_core/portfolio_optimizer.py\nskfolio 1.15.10 + cvxpy-base + clarabel)"]
    S6 --> S7["7. Single RiskGuard v2\n(版本化 RiskPolicyProfile\n零内联覆写 + 熔断审计日志)"]
    S7 --> S8["8. Unified ExecutionModel v2\n(NEXT_OPEN / 四市场费税滑点\n下级周期消歧 / FX / 公司行动)"]
    S8 --> S9["9. 6-Table Ledger & Scorecard\n(Append-Only 复式账本\n双轨后验记分卡 + 独立守恒审计)"]
```

### 2.2 双时钟执行原语（借鉴 NautilusTrader，洁净室 Python/Polars 实现）

```python
# 核心接口签名：回测、影子盘、本地模拟盘共享同一函数体
def step(
    self,
    clock_tick: BarCloseEvent,      # HistoricalReplayClock 或 LiveBarClock 驱动
    snapshot: StrategySnapshot,     # 不可变冻结快照（含 CompiledStrategyIR）
    state: EngineStateCheckpoint,   # 可序列化持久化状态（持仓/挂单/冷却/止损锚）
    venue: ExecutionVenue,          # SimulatedVenue (ExecutionModel v2)
) -> StepOutput: ...
```

- **历史回测**：`HistoricalReplayClock` 按本地 Parquet 时间轴单调推进 + `SimulatedVenue` 纯内存复式核算（`BACKTEST_RUN` 不污染账户表）。
- **影子盘 (`SHADOW_VIRTUAL`) 与本地模拟盘 (`LOCAL_PAPER`)**：`LiveBarClock` 在每根已闭合 K 线落盘后触发 `step()`，使用完全相同的 `SimulatedVenue` 并将订单/成交/现金/批次写入统一 6 表账本，保证与历史回测同区间逐笔误差 `< 1e-6`。
- **实盘硬锁**：桌面与本地研究模式数据库级永久锁死 `live_execution_locked_off = 1`；所有券商连接（如 Longbridge）仅作 `BROKER_READONLY` 只读同步。

### 2.3 解耦「在线同步 Sync」与「本地扫描 Scan」及 `--job-worker` 进程隔离

针对 1.x 中 721 标的扫描耗时 `374–414 s` 及 Python GIL 阻塞图表响应的顽疾，2.0 执行物理双链路解耦：

1. **热路径 100% 离线本地扫描**：`POST /api/screener/scan` 与 `POST /api/engine/strategies/batch-scan` **严禁同步发外网 HTTP 请求**，一律调用 Polars `scan_parquet`（`<= 100` 标/批分块）直接消费本地 Parquet 快照，并在响应头强制返回 `snapshot_as_of_utc` 与 `missing_symbols` 披露条。M4 实测 500 标 × 5 年全扫仅 `68.7 ms`，721 标端到端扫描控制在 **`<= 2–5 s`**（硬上限 `<= 15 s`）。
2. **异步增量同步**：行情更新由独立后台 Sync 任务执行（`N = 5` 重叠回看窗、按源令牌桶限速、断点续传、支持取消）。
3. **双通道任务执行器**：
   - 释放 GIL 的轻量 Polars 扫描走有界 `ThreadPoolExecutor(max_workers=2)`；
   - 重型 CPU 任务（多标回测、WFO、参数高原、LightGBM、用户 Python 沙箱）全部派生独立进程 **`quantpilot-local-api --job-worker`**（复用冻结二进制自调用机制，设置 POSIX `os.nice(10)` / Windows `BELOW_NORMAL_PRIORITY_CLASS`，默认 `min(2, max(1, cpu_count // 4))` 并发），通过 SSE `GET /api/jobs/{id}/events` 推流进度；取消超 3 秒未响应直接 `SIGKILL` 并回写 `CANCELLED (result_json = NULL)`；重启自动扫描中断任务标 `INTERRUPTED_BY_RESTART`。重任务运行期间主进程 `/api/market/bars/{symbol}` p99 延迟恒 **`<= 30 ms`**。

---

## 3. 唯一 `StrategySpec v2 → CompiledStrategyIR → StrategySnapshot` 契约

`[仲裁锁定]` 废除初稿间 3 份冲突 Schema，合并为仓库唯一 `backend/strategy_spec/schema.py`（Pydantic v2，YAML/JSON 同构）。核心硬约束：**强制内置 `idea_card` 人类假设与 `indicator_bindings.unit` 量纲校验**；**锁定 `decision_timing: NEXT_OPEN` 与初始 `lifecycle_stage: RESEARCH_DRAFT`**；**严禁在 Spec 内硬编码 `slippage_bps` 常数**（仅允许引用 `cost_profile` 与压力倍率）；**可变验证结果与生命周期状态严格外置到 SQLite `validation_reports` 与 `strategy_snapshots.lifecycle_stage`**，保证 `snapshot_hash` 100% 纯净。

### 3.1 唯一 `StrategySpec v2` 规范 YAML Schema

```yaml
api_version: quantpilot.strategy/v2
id: us_swing_squeeze_breakout_v2
name_zh: 美股波段波动率挤压放量突破
family: volatility_breakout          # 10 大策略家族规范枚举之一
execution_paradigm: hybrid           # time_series | cross_sectional | hybrid | event_driven
direction_mode: long_only            # long_only | long_short
initial_lifecycle_stage: RESEARCH_DRAFT  # 创建期硬锁，不可客户端覆写

# 0. 可证伪投研假设卡（贯通研究知识库与机会中心）
idea_card:
  hypothesis_zh: 波动率连续压缩至低分位后伴随放量实体突破且顺大势时，短波段存在非对称正期望延续
  expected_regimes: [UPTREND_LOW_VOL, UPTREND_NORM_VOL]
  known_failure_modes: [SIDEWAYS_HIGH_VOL, FALSE_BREAKOUT_REVERSAL]

# 1. 显式标的池与消费端投影能力声明
universe:
  kind: market_pool                  # symbols | watchlist_group | market_pool
  reference: US_LIQUID_500
  scope_mode: full                   # full | limited (禁止静默截断)
  scope_limit: null
  markets: [US]
  liquidity_filter:
    min_adv20_usd: 20000000
    min_price: 5.0
    exclude_earnings_window_days: 2

consumer_capabilities:
  backtest: true
  market_scan: true
  chart_marker_mode: DIRECT_BAR_SIGNALS  # DIRECT_BAR_SIGNALS | PORTFOLIO_REBALANCE_MARKER | PAIR_SPREAD_ONLY
  alerts_a09: true
  paper_shadow: true
  scorecard_tracks: [direction_multi_h_v2, plan_outcome_1_5d_v2]

# 2. 多周期与防未来对齐契约
timeframes:
  primary: 4h                        # 15m | 1h | 4h | 1d
  aux: [1d]                          # 强制按 aux.available_at_utc <= primary.bar_close_utc 对齐
  intrabar_detail: 15m               # 下级周期双触消歧；缺失回退 CONSERVATIVE_STOP_FIRST
  closed_bars_only: true             # 正式信号强锁定 true

# 3. 参数边界（直接驱动 UI 滑块、WFO 与参数高原）
params:
  bb_len:        { type: int,   default: 20,   min: 14,   max: 30,   step: 2,    optimizable: true }
  kc_mult:       { type: float, default: 1.5,  min: 1.2,  max: 2.0,  step: 0.1,  optimizable: true }
  vol_mult:      { type: float, default: 1.4,  min: 1.1,  max: 2.2,  step: 0.1,  optimizable: true }
  atr_stop_mult: { type: float, default: 2.0,  min: 1.5,  max: 3.0,  step: 0.25, optimizable: false }
  max_hold_bars: { type: int,   default: 15,   min: 8,    max: 30,   step: 1,    optimizable: false }

# 4. 单一真源指标绑定（强制声明 unit 量纲与 smoothing_method）
indicator_bindings:
  - { alias: squeeze_on, fn: ttm_squeeze,  tf: primary, unit: bool,      smoothing_method: sma,    args: { bb_len: "$bb_len", kc_mult: "$kc_mult" } }
  - { alias: atr14,      fn: atr,          tf: primary, unit: price,     smoothing_method: wilder, args: { period: 14 } }
  - { alias: vr_1_20,    fn: volume_ratio, tf: primary, unit: ratio,     smoothing_method: sma,    args: { fast: 1, slow: 20 } }
  - { alias: ema50_1d,   fn: ema,          tf: 1d,      unit: price,     smoothing_method: ema,    args: { period: 50 } }
  - { alias: adx14_1d,   fn: adx,          tf: 1d,      unit: pct_0_100, smoothing_method: wilder, args: { period: 14 } }
  - { alias: mom_rank,   fn: cs_rank,      tf: primary, unit: ratio,     smoothing_method: none,   args: { expr: "ret_20d / atr_pct" } }

# 5. 双层逻辑引擎（L1 dsl_ast 或 L2 版本化原语 / python_v2_sandbox）
logic:
  engine: dsl_ast                    # dsl_ast (Visual/NL 唯一许可) | causal_primitive | python_v2_sandbox
  warmup_bars: 60
  hard_gates:                        # 供 Near 接近度引擎复用，任一不通过恒停 WATCH
    - "close > ema50_1d"
    - "adx14_1d >= 18"
  entry_long: >
    (shift(squeeze_on, 1) == 1) and (squeeze_on == 0)
    and (close > ref_high(20))
    and (vr_1_20 >= $vol_mult)
  rank_score: "0.6 * mom_rank + 0.4 * cs_rank(vr_1_20)"
  exit_long: "close < ema(close, 20)"
  invalidation_rule_zh: "突破后 3 根 4h K 线跌回突破箱体上沿下方或日线跌破 EMA50"

# 6. 持仓风控与接近度策略
position_risk:
  stop_loss:     { kind: atr_multiple, value: "$atr_stop_mult", basis: entry_atr14 }
  take_profit:   { kind: r_multiple, partial_at_r: 2.0, partial_pct: 0.5, final_at_r: 3.5 }
  trailing_stop: { kind: atr_chandelier, mult: 2.5, activate_after_r: 1.5 }
  time_stop_bars: "$max_hold_bars"
  cooldown_bars: 3

near_policy:
  max_price_atr_dist: 0.50           # 不得超过系统上限 0.50 ATR
  max_osc_dist: 0.05                 # 不得超过系统上限 5 个百分位点
  max_ratio_dist: 0.15               # 不得超过系统上限 15%

# 7. 组合构建与唯一成本模板引用（禁止私写 slippage_bps）
portfolio:
  rebalance: on_signal               # on_signal | daily | weekly | monthly
  max_positions: 8
  sizing_model: inv_vol              # fixed_risk_r | equal_weight | inv_vol | risk_parity | hrp | herc | min_cvar
  risk_per_trade_pct: 1.0
  max_single_weight_pct: 18.0
  max_gross_exposure_pct: 95.0
  cash_parking_symbol: SGOV

execution:
  decision_timing: NEXT_OPEN         # 硬锁定 NEXT_OPEN，禁止 SAME_CLOSE 正式回测
  cost_profile: MARKET_REALISTIC     # 唯一绑定 backend/backtest/execution_model.py
  stress_multiplier: 1.0             # 仅允许 1.0 / 2.0 / 3.0
  max_bar_volume_pct: 0.05
  intrabar_conflict_policy: LOWER_TF_ELSE_CONSERVATIVE_STOP_FIRST
```

### 3.2 双层 IR 编译边界、四重静态审计与不可变默克尔快照

1. **L1 声明式 `dsl_ast`（Visual Builder 与自然语言 AI Copilot 的唯一合法产出）**：
   - **严禁 NL AI 生成任意 Python 代码**；所有自然语言策略草案仅可输出 `engine: dsl_ast` 并强制锁定 `initial_lifecycle_stage = RESEARCH_DRAFT`。
   - **四重编译期静态审计（任一失败拒绝编译）**：
     1. *AST 安全白名单*：无循环表达式树，深度 `<= 14`，节点数 `<= 120`，禁用幂运算 `**` 防 CPU DoS，所有标识符必须命中 `quant_core` 注册表；
     2. *量纲单位静态校验*：依据 `indicator_bindings.unit` 自动拦截量纲错配与常识级 AI 幻觉——例如 **`rsi_14 < 0.7`**（`pct_0_100` 误用小数）、**`gross_margin > 40`**（比例误用百分数）、**`close > rsi_14`**（`price` 与 `pct_0_100` 跨量纲比较）100% 编译期报错；
     3. *因果防未来扫描*：静态拦截一切负偏移 `shift(-n)`、居中滚动 `center=True`、向后填充 `bfill()` 及未绑定 `available_at_utc` 的高周期访问；
     4. *过拟合自由度告警*：统计 `optimizable: true` 参数总数与条件条款数，超过阈值（`> 5` 个可优参数或 `> 8` 条入场与门）强制发出 `OVERFIT_COMPLEXITY_WARNING`。
2. **L2 版本化因果原语 + 唯一 `python_v2_sandbox`（合并两套旧沙箱、删除 `builtin_portfolio_adapters.py`）**：
   - 对无法用无循环表达式表达的强路径依赖算法——**因果缠论状态机（`backend/quant_core/structure/chanlun_causal.py`）**、**Kalman 动态 Beta 协整（I 类）**、**PEAD 事件窗口对齐（H 类）**——全部沉淀为经过前缀不变式单测的**版本化内置原语**供 `StrategySpec v2` 声明调用。
   - 高级研究员自定义 Python 策略统一走合并后的唯一无凭据隔离子进程沙箱 `backend/quant_engine/python_sandbox.py`（仅允许 `math / numpy / pandas / polars`，剥离全部凭据与环境变量，强制 CPU/RSS/超时硬限，只能输出 `SignalIntent`，禁止直接触碰资金与券商）。
3. **不可变默克尔快照指纹 `StrategySnapshot`**：
   $$\text{snapshot\_hash} = \text{SHA256}\Big(\text{canonical\_json}(\text{spec\_ir\_hash},\ \text{code\_hash},\ \text{params\_hash},\ \text{universe\_scope\_hash},\ \text{indicator\_manifest\_hash},\ \text{execution\_model\_version})\Big)$$
   任何源码、参数、标的池或核心引擎发生 1 字节变动即生成全新 `snapshot_hash`，旧 `PASS` 自动失效；客户端请求体携带的任何 `verdict` / `metrics` 字段在服务端一律丢弃。

---

## 4. 六端同源消费、确定性 `Near` 引擎与双轨记分卡

### 4.1 一次编译、六端同源消费能力矩阵

| 消费端 | 驱动时钟与输入 | 消费范式差异与诚实投影 | 强一致性断言 |
| :--- | :--- | :--- | :--- |
| **1. 历史回测** | `HistoricalReplayClock` | 全量支持 A–J（含 `1d/4h/1h/15m` 多标的组合回测） | 同一 `parquet_snapshot_id` 重复运行净值与成交哈希 100% 相等 |
| **2. 市场机会扫描** | 本地 Parquet 截至 `T_now` | 彻底废弃旧 `dsl_compiler`/`signal_registry`，直接调用 `UnifiedRuntimeDispatcher.evaluate_step()` | 历史日 $t$ 扫描命中集合与回测第 $t$ 步候选集合 **`Jaccard == 1.0`** |
| **3. 图表历史标记** | 单标含预热序列 | `time_series`/`hybrid`（A–F, H）直接渲染精确买卖与止损标记；`cross_sectional`/`portfolio_alloc`（G, J）显式渲染 **`PORTFOLIO_REBALANCE_MARKER`（组合纳入/调出与截面分位）**；`pair_spread`（I）声明 **`PAIR_SPREAD_ONLY`** 绝不输出误导单腿箭头 | 绑定精确 `bar_close_utc` 与 `snapshot_hash`；缩放平移零漂移 |
| **4. 实时/闭合提醒（A09）** | `LiveBarClock` 闭合事件 | 简单价格/均线提醒也在后台编译为 1 行标准 `CompiledStrategyIR`（`origin = USER_PRICE_ALERT`）；采用 6 元组唯一去重键 | 同一闭合 K 线重放 100 次仅落库 1 条事件、发 1 次通知；行情陈旧熔断写 `DATA_BLOCKED` |
| **5. 本地模拟 / 影子盘** | `LiveBarClock` 前推 | `SHADOW_VIRTUAL`（Stage 11 只读前向证明）与 `LOCAL_PAPER`（纸上模拟演练）共享 `ExecutionKernel` | 逐根步进运行 60 根 K 线与一次性历史回测误差 **`< 1e-6`** |
| **6. 复盘与双轨记分卡** | 不可变信号/账本 + 后验行情 | Track 1 纯方向记分卡 + Track 2 计划扣费结果记分卡物理分轨，绝不混算 | `FORMAL` vs `RESEARCH_OBSERVE` 严格分桶；`N < 10` 硬屏蔽胜率 |

### 4.2 A09 幂等去重契约与三类信号不可越权隔离

- **A09 唯一 6 元组去重键**：
  $$\text{dedupe\_key} = \text{SHA256}(\text{consumer\_id} \mid \text{snapshot\_id} \mid \text{symbol} \mid \text{timeframe} \mid \text{bar\_close\_utc} \mid \text{transition\_type})$$
  仅当持仓/信号状态发生跃迁（`ENTRY | INCREASE | REDUCE | EXIT | RISK_STOP`）或目标权重变动 $\ge \Delta w_{\min}$（默认 `2%`）时发射事件，配合 Episode 冷却窗根除稳态刷屏。
- **三类信号严格权限隔离**：
  1. **`FORMAL`**：仅限通过服务端 S1–S10 校验（及显式批准）的不可变 `snapshot_id` 发射；`RESEARCH_DRAFT` 尝试写 `FORMAL` 服务端返回 **`HTTP 403`**。
  2. **`RESEARCH_OBSERVE`**：全部 `RESEARCH_DRAFT`、未过 OOS、NL 生成草案、形态预览与 `NEAR` 接近态强制归入此类，独立统计。
  3. **`RISK_STOP`**：针对已有活跃 `PLAN` 或持仓的止损/失效/熔断保护事件，拥有最高优先级，**策略降级或退役时仍 100% 强制保持激活**。

### 4.3 确定性 `Near`（“条件接近”）评估器（`backend/quant_engine/proximity.py`）

彻底杜绝为“接近触发”手写第二套条件或硬编码固定 `±1%` 阈值，直接从 `CompiledStrategyIR` 的 `entry_long` AST 自动推导无量纲接近度：

1. **硬前置门（Hard Gates）**：高周期过滤、市场体制门禁与离散布尔前置（`hard_gates`）任一不满足，标的恒停留 `WATCH`，**永不进入 `NEAR`**。
2. **量纲归一化标准距离 $d_k$**（自动读取 `indicator_bindings.unit`）：
   - `unit == "price"`（如 `close >= level`）：$d_k = \max(0,\ (\text{level} - \text{close}) / \text{ATR}_{14}^{\text{Wilder}})$，默认阈值 $\tau_{\text{price}} = 0.50\text{ ATR}$；
   - `unit == "pct_0_100"`（如 `rsi_14 < 35`）：$d_k = \max(0,\ (\text{rsi}_{14} - 35) / 100)$，默认阈值 $\tau_{\text{osc}} = 0.05$（5 个 RSI 点）；
   - `unit == "ratio"`（如 `vr >= 1.4`）：$d_k = \max(0,\ (1.4 - \text{vr}) / 1.4)$，默认阈值 $\tau_{\text{ratio}} = 0.15$；
   - 预热期或任一输入为 `null` 返回 `d_k = null`（绝不判 `NEAR`）。
3. **确定性判定与隔离**：全部 Hard Gate 为真 + 1 至 2 条定量条款未满足 + 所有未满足条款满足 $0 < d_k \le \tau_{\text{unit}}$ → 仅在已闭合 K 线上更新 `lifecycle_stage = NEAR`（归类 `RESEARCH_OBSERVE`，UI 展示精确差距条款如 `距突破位 0.32 ATR`）；盘中估算仅可在独立非持久化列标示 `盘中参考距离（未收盘估算）`。

### 4.4 双轨版本化后验记分卡协议（`signal_posterior_outcomes`）

1. **Track 1 — 纯方向预测记分卡**：
   - `protocol = "direction_forward_12_v1"`：只读冻结保留 1.x 历史 12-bar 不可变归档，**严禁与 v2 合并算总胜率**；
   - `protocol = "direction_multi_h_v2"`：按 `(feed_identity, snapshot_id, protocol)` 独立 Cohort 分账，满 `1 / 3 / 5 / 12` 根闭合 K 线逐项结算（保留 `UP / DOWN / NEUTRAL` 全样本），内置朴素动量延续基线；仅在**非重叠独立配对 `separatePairs >= 30`** 时输出 Bonferroni-Wilson 95% 置信区间；任一窗口 `N < 10` 强制返回 `win_rate = null` 并标 `样本不足`。
2. **Track 2 — 交易计划扣费结果记分卡（`protocol = "plan_outcome_1_5d_v2"`）**：
   - 仅结算带明确 `Entry / SL / TP` 的 `TRIGGERED` 与冻结 `PLAN` 快照，按 `1–5` 交易日（或策略 `max_hold_bars`）通过 `ExecutionModel v2` 结算（`NEXT_OPEN` + 四市场税费滑点 + 下级周期盘中双触消歧，否则诚实标 `CONSERVATIVE_STOP_FIRST` / `AMBIGUOUS` / `DATA_GAP`），按 `FORMAL` vs `RESEARCH_OBSERVE` 分列展示触发率、TP/SL 先触比、MAE/MFE、扣费净期望与“已执行 vs 漏单”对照。

---

## 5. 统一组合优化器门面与单一 `RiskGuard v2`

### 5.1 单一组合优化器：`backend/quant_core/portfolio_optimizer.py`（`[仲裁锁定]`）

- **依赖收敛裁决**：**正式否决引入 `Riskfolio-Lib`**（引入会连带拉入 `statsmodels`/`networkx`/`arch`/`matplotlib` 致 Sidecar 暴增 `+60–100+ MB`）。唯一收敛至已在冻结 `.dmg` 中实测验证的 **`skfolio 1.15.10`（BSD-3-Clause）+ `cvxpy-base` + Rust `clarabel`**（完整运行时仅 **`5.08 MB`**），同步在 `backend/quantpilot_local.spec` 剔除 `plotly`（回收 `12.67 MB`，净减重 `7.59 MB`）并删除未安装的 `scs`/`osqp` 死项。全仓 AST 守卫仅允许 `portfolio_optimizer.py` 导入 `skfolio`，且保持函数级惰性导入（0 冷启动开销）。
- **统一方法谱系**：
  - 无依赖 `numpy` 快路径：`equal_weight`（等权）、`inv_vol`（逆波动率）、`vol_target`（目标波动率缩放）；
  - `skfolio 1.15.10` 凸规划与聚类路径：`hrp`（`HierarchicalRiskParity`）、`herc`（`HierarchicalEqualRiskContribution`）、`nco`（`NestedClustersOptimization`）、`min_cvar` / `min_cdar`（`MeanRisk` 配 `LedoitWolf` 收缩协方差）、`constrained_risk_budget`（`RiskBudgeting`）。
- **约束诚实性与换手联动**：若用户施加的单票上限、行业上限与最小仓位互斥无解，必须返回结构化 **`INFEASIBLE`** 及冲突约束明细，严禁静默回退等权；输出权重必须透传 `PortfolioSpec` 经 `execution_model.py` 计算整手数量、换手成本与现金缓冲（彻底闭合 `RC-06`）。

### 5.2 单一 `RiskGuard v2`（零内联覆写、版本化风控档案）

彻底废除 `deployment_runner.py` L174–180 的代码中就地篡改风控字典行为，建立统一 `backend/quant_engine/risk_guard.py`：
- 所有风控参数来自版本化不可变对象 **`RiskPolicyProfile`**（`BACKTEST_PORTFOLIO` | `SHADOW_VIRTUAL` | `LOCAL_PAPER` | `LIVE_GUARDED`）；
- 任何合法例外（如现金停泊 ETF `SGOV` 豁免单票集中度上限）必须在 `RiskPolicyProfile.exemptions` 显式声明，且每次豁免强制写入 `risk_override_audit_log`；
- 统一在回测、影子盘与模拟盘校验相同风控链：单笔最大风险 `R`、单票/行业集中度、组合最大回撤熔断、单日亏损熔断、流动性 `max_bar_volume_pct` 上限、同向/反向镜像冲突检测与 Kill-Switch；超限返回同一 `RiskRejectionCode`。

---

## 6. 统一执行模型 `ExecutionModel v2` 与 6 表不可变复式账本

### 6.1 `backend/backtest/execution_model.py`（v2 唯一撮合与成本真源）

全仓一切回测、信号事件研究、`cash_parking`、`robustness`、配置换手预览、本地模拟盘与影子盘 100% 强制调用 `ExecutionModel v2`：

1. **三顺位同根止损/止盈盘中消歧（Intrabar Disambiguation）**：当主周期单根 K 线同时触及止损与止盈（$L \le P_{\text{stop}} \land H \ge P_{\text{tp}}$）：
   - *第一顺位（开盘跳空）*：多头 $O \le P_{\text{stop}}$ 立即按 $O$（叠加滑点）止损；否则 $O \ge P_{\text{tp}}$ 按 $O$ 止盈；
   - *第二顺位（同源下级周期）*：自动加载同源同口径下级周期（`1d -> 1h/15m`，`4h -> 15m/5m`），校验下级合成 OHLC 与母棒包络偏差 `<= 0.5%` 且无缺棒，按真实时间序裁定先后；
   - *第三顺位（保守兜底）*：无下级数据或包络校验失败，**硬判定 `CONSERVATIVE_STOP_FIRST`** 并在诊断中累加 `conservative_fallback_count`。
2. **四市场微结构 + 做空/永续融资成本**：
   - 佣金、最低收费、A 股 T+1 / 涨跌停不可成交 / 科创板 200 股 / 卖出印花税、港股每手与阶梯 tick / 双向印花税、美股 SEC/TAF 规费；
   - 平方根成交量冲击滑点：$\text{slip} = s_0 + k \cdot \sigma_{\text{bar}} \cdot \sqrt{Q / V_{\text{bar}}}$，硬限制单笔参与率 `<= 5%`（压力测试 `2%`）；
   - **做空与衍生品持仓成本**：美股融券年化借券费（按流动性分层 `1.0%–5.0%` 按日计提 `BORROW_FEE`）；加密永续 8 小时实测资金费率（`FUNDING_RATE`）。
3. **多币种 FX 与公司行动核算**：
   - 多市场组合按账户 `base_currency` 每日记录 `fx_rate_to_base` 与换汇摩擦（默认 `10–25 bps`），彻底补齐历史 `fx_conversion_applied = False` 缺口；
   - 信号与指标消费 `as_of_utc` 前复权序列，**账本现金流、税费与整手股数严格使用 `RAW` 原始价格 + 独立 `SPLIT`/`DIVIDEND` 公司行动事件**。

### 6.2 6 表复式账本隔离与三态归因契约（`未归因` 防污染机制）

物理表结构详见 `docs/v2_architecture/05_local_database_and_storage_spec.md` §5.2 域 B（`accounts`、`ledger_orders`、`ledger_fills`、`ledger_cash_events`、`position_lots`、`equity_snapshots`）。引擎层强制执行三条核心不变量：

1. **四类 `book_type` 严禁跨账本加总**：`SHADOW_VIRTUAL`（Stage 11 只读前向验证）、`LOCAL_PAPER`（本地纸上演练）、`MANUAL_IMPORTED`（手工/CSV 流水）、`BROKER_READONLY`（只读券商快照）相互物理隔离，任何跨 `book_type` 净值加总查询 API 硬返 `HTTP 400`。
2. **三态归因隔离（保护策略死亡评估零污染）**：
   - `ATTRIBUTED_STRICT`：下单瞬间由系统按不可变 `snapshot_id` + 合法 `opportunity_id/plan_id` 严格生成，**唯一允许计入策略 OOS/前向记分卡与 `StrategyMortalityEngine` 的成交**；
   - `ATTRIBUTED_DEVIATED`：关联了交易计划，但成交价/仓位/提前离场偏离容差（人的纪律偏差），**硬排除出策略死亡判定**；
   - `UNATTRIBUTED`：`strategy_attribution_id` 强制写入 SQL **`NULL`**（严禁写 `""` 或默认假策略），全站表格与贡献图统一展示独立行 **`未归因`**。事后补写复盘笔记或关联投资假设**永不允许将 `UNATTRIBUTED` 篡改为 `ATTRIBUTED_STRICT`**。
3. **缺价 `UNVALUED` 诚实估值**：持仓标的最新标价缺失时禁止以 0 或陈旧价静默充数，强制 `equity_complete = 0` 并列出 `unvalued_positions_json`。

---

## 7. 终结八大失效模式（`FM-1..FM-8`）与全终端 `ReplayBarrierContext`

### 7.1 八大失效模式物理防线总表

| 编号 | 失效模式 | QuantPilot 2.0 物理防线 | 自动化 CI 验收断言 |
| :-: | :--- | :--- | :--- |
| **FM-1** | 跨页指标与口径漂移 | 后端 `backend/quant_core/indicators.py` 唯一权威；前端 `frontend/src/lib/indicators.ts` 仅作受跨语言单测锁死的离线/回放镜像；全栈唯一 `select_closed_bars`；预热严格 `NaN`/`null` | 跨后端/前端/图表/回测同一闭合时刻 RSI/ATR/MACD/EMA/BB 差值 **`< 1e-10`**；AST 守卫 0 私有公式 |
| **FM-2** | 回测与全市场扫描不一致 | 共享同一 `IR.evaluate_step()` 与 `UniverseScope` 对象 | `test_scan_backtest_parity.py` 断言历史日 $t$ 扫描与回测第 $t$ 步 **`Jaccard == 1.0`** |
| **FM-3** | 多周期时间对齐前视泄漏 | 废除按 `YYYY-MM-DD` 合并；强制双时间戳因果 `merge_asof`：**`aux.available_at_utc <= primary.bar_close_utc`**（盘中 `15m/1h/4h` 只能看到前一日已收盘 `1d`！） | `test_mtf_causality.py` 剧烈扰动当日下午及未来 K 线，上午信号 **`0` 变动**，`lookahead_flips == 0` |
| **FM-4** | 模拟/影子盘与回测撮合分歧 | 全部收敛至唯一 `ExecutionKernel.process_bar()`，废弃 `LocalPaperAdapter` 独立撮合 | `test_shadow_backtest_exact_parity.py` 60 根逐根前推 vs 回测误差 **`< 1e-6`** |
| **FM-5** | 费率/滑点/微结构口径割裂 | 全引擎强制调用 `ExecutionModel v2`，删除私有成本常数与 `/confirm-order` | `test_execution_cost_parity.py` 四市场同订单在回测/事件/模拟/影子盘费用误差 `== 0` |
| **FM-6** | 重复告警与稳态刷屏（A09） | 七表合一 + 6 元组唯一 `dedupe_key` + 状态跃迁发射 + `DATA_BLOCKED` 熔断 | `test_a09_alert_idempotency.py` 重放 100 次 + 崩溃重启仅发 1 条，重复率 `0%` |
| **FM-7** | 策略版本漂移与伪造 `PASS` | 不可变 `StrategySnapshot` + 服务端权威写裁决 + 启动校验 `CODE_HASH_MANIFEST` | 篡改请求体伪造 `PASS` 遭拒；修改底层指标后旧 `PASS` 自动降级 `STALE_CODE_CHANGED` |
| **FM-8** | 组合风控内联覆写越权 | 单一 `RiskGuard v2` + 版本化 `RiskPolicyProfile` + 豁免审计日志 | AST 禁止就地覆写 `RiskPolicy`；超限订单在回测/影子/模拟触发相同 `RiskRejectionCode` |

### 7.2 全终端回放防未来铁律契约（`ReplayBarrierContext`）

历史回放模式绝非“仅隐藏主图右侧 K 线”，而是贯穿主图、联动双图、最多 4 个撕出副窗（经同源 `BroadcastChannel('qp_terminal_sync_v2')` 毫秒同步 `REPLAY_LOCK_SYNC`）、右侧 Dock 与 AI Copilot 的全局 Fail-Closed 状态机：

1. **统一时间屏障**：全系统所有查询与二分查找强制以 **`available_at_utc <= replayCutoffUtc`** 过滤（写入 TanStack Query Key 防缓存串台）；进入回放立即丢弃全部 SSE 实时报价推送。
2. **非 PIT 数据硬遮罩**：美股基本面自动切至本地 `sec_xbrl_facts_pit`（`available_at_utc <= replayCutoffUtc`）；凡缺乏历史 PIT 快照的卡片（A/H 股财报、Yahoo/腾讯实时快照、未定年外部资讯）**强制渲染 Fail-Closed 隔离遮罩**（“回放态已隔离：该源无历史时点快照，宁空不泄”）。
3. **交易计划隔离**：回放态硬禁用真实模拟盘下单意图（`POST /api/trading/orders/intent` 返回阻断），仅允许记录隔离于账本之外的回放练习推演。
4. **LLM 预训练参数记忆诚实披露**：回放态发往 AI Copilot 的请求强制携带 `replay_cutoff_utc`，后端硬截断上下文包并禁用联网检索；同时 UI 顶栏常驻不可隐藏披露条：**“已屏蔽截点后本地数据与检索工具；但大模型预训练权重可能包含公开历史记忆，严格无泄露盲测请以确定性回测引擎为准。”**

---

## 8. 1.x 模块物理收口对照表与引擎层 CI 门禁

### 8.1 1.x → 2.0 物理收口路线

| 1.x 模块 / 资产 | 2.0 命运 | 2.0 唯一目标落点 |
| :--- | :--- | :--- |
| `backend/quant_core/{indicators,causality,markets,quality,portfolio}.py` | **保留升格为核心底座** | `backend/quant_core/` + 新增唯一 `portfolio_optimizer.py` & `structure/chanlun_causal.py`（删除重复指标包装与私有 `filter_closed_bars`） |
| `backtest/engine.py` + `engine/portfolio_backtester.py` + `signal_backtester.py` + `shadow_engine.py` + `deployment_runner.py` (撮合) + `local_paper.py` | **物理合并重构** | `backend/quant_engine/{kernel,clocks,proximity,risk_guard}.py` + 唯一 `backend/backtest/execution_model.py` |
| `backtest/strategies.py` + `dsl_compiler.py` + `sandbox_runner.py` + `ast_sandbox.py` + `builtin_portfolio_adapters.py` | **收敛至单一 Spec/IR/沙箱** | `backend/strategy_spec/{schema,compiler,unit_validator}.py` + 唯一 `backend/quant_engine/python_sandbox.py` + 标准 `catalog/`（删除胶水适配器） |
| `scoring/fusion.py` + `engine/quant_analysis.py` | **6D 立即删除 / 3D 清除出决策路径** | 彻底移出选股/排序/策略/信号/个股 Tab 1；同步更新 `AGENTS.md` 规则 #3/#5 |
| `cloudflare-quant-engine.mjs` (7,333L) | **物理删除** | 消除全仓最后 18 处指标单源豁免，回归 Python + TS 双真源 |

### 8.2 引擎层必过 CI 验证门禁

1. `scripts/check_indicator_singletons.py` **0 豁免项**通过，且 `scripts/check_no_subjective_score_in_engine.py` 断言任何策略/筛选/假设规则 `0` 调用 `scoring/fusion.py` 或 6D 合成总分。
2. 4 项独立复算与因果脚本全部离线绿灯：`verify_indicators_independent.py`、`verify_backtest_independent.py`、`verify_ledger_independent.py`（v2）、`verify_factor_causality.py`。
3. 端到端契约单测：`test_ws04_ws05_ir_parity.py`（`Jaccard == 1.0`）、`test_shadow_backtest_exact_parity.py`（`< 1e-6`）、`test_a09_alert_idempotency.py`（0 重复、`RESEARCH_DRAFT -> FORMAL` 返 403）、`test_near_proximity_determinism.py`、`test_unattributed_isolation.py`、`test_unit_validator_blocks_bad_ai_specs.py`、`test_skfolio_frozen_convergence.py`（权重和误差 `< 1e-9` 且 `0` `plotly`/`riskfolio`）。
4. 性能门禁：本地 721 标 Parquet 扫描 `<= 5 s`（硬上限 `<= 15 s`）；并发 2 个 `--job-worker` 重回测期间 `/api/market/bars/{symbol}` p99 `<= 30 ms`。
