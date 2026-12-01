# QuantPilot AI v5.0 统一策略与交易信号引擎重构开发手册

> **版本定位**：`v5.0` 架构重构实施总手册（融合 `OpenByteInc/QuantDinger` Apache-2.0 工程闭环与 `henrylin99/quantitative_analysis` 洁净室实战信号工作流，保持 QuantPilot AI 100% MIT 开源纯洁性）。
> **核心体验原则**：面向真实投资者体验开发，用正常人一眼能看懂的大白话讲清「为什么触发、历史胜率多少、建议买多少、跌破哪里失效」，绝不编造数据、绝不绕过防过拟合与实盘风控门禁。

---

## 一、现状诊断：为什么必须重构统一策略与信号引擎？

截至 `v4.6.0`，QuantPilot AI 已经拥有稳定的多市场底座（四市场行情网关、708 只长桥主题自选与 19 个分组、A/H/美/加密真实交易成本撮合模型、5 大券商适配器、硬风控与桌面端打包）。但在**交易策略与交易信号**层面，存在 6 个割裂孤岛：

1. **硬编码单标的策略类**（`backend/backtest/strategies.py`）：`BaseStrategy.generate_signals(df)` 仅接受单只股票并返回 `-1/0/+1`，无法做「在 708 只自选或 19 个主题分组中筛选 Top-N 定期调仓」的截面组合策略，也无法让用户在界面编写、克隆或演进策略。
2. **极窄的公式表达式沙箱**（`backend/strategy_lab/ast_sandbox.py`）：仅限单条 420 字符量价公式，无截面算子（`rank`/`zscore`/`quantile`）、无布尔过滤、无持仓状态管理。
3. **信号中心脱离真实策略**（`backend/api/signals.py` + `decision/matrix.py`）：仅对十几只默认股票做启发式打分阈值映射，未接通 708 只自选池，也没有信号级历史胜率验真与参数寻优闭环。
4. **盯盘硬上限与缺少指标订阅**（`backend/services/realtime_monitor.py`）：写死 `MAX_MONITOR_SYMBOLS = 28`，不支持按主题分组订阅任意图表指标或 K 线形态信号。
5. **单标的影子盘与无持仓归属隔离**（`shadow_engine.py` + `bot_runner.py`）：影子盘只能盯单只股票；自动交易缺乏手动底仓与分策略持仓归属权隔离，也缺少实盘成交价 vs 回测信号价的滑点偏差审计。
6. **写死 21 只股票的选股器**（`backend/api/screener.py`）：未接入 708 只自选与 19 个长桥分组，也缺乏标准化 K 线/结构形态扫描与「选股条件一键变策略/变每日订阅」闭环。

---

## 二、开源合规边界（MIT 洁净室规范）

- **`OpenByteInc/QuantDinger`（Apache License 2.0）**：宽松协议，已于仓库根目录 `NOTICE` 中规范致谢，参考其 `Strategy API V2` 声明式参数头（`# @param`）、无凭证隔离沙箱、指标信号订阅、仅信号虚拟账户、持仓归属权与滑点偏差审计架构思路。
- **`henrylin99/quantitative_analysis`（未附带开源许可证）**：严格执行 **100% 洁净室（Clean-Room）隔离**——仅借鉴公开金融理论与「一处定义、三处消费」、形态选股、收盘调度、策略健康守护等产品工作流理念，**零源码、零提示词、零代码片段复制**，全部模块由 QuantPilot AI 从零自研实现。

---

## 三、v5.0 统一策略与信号引擎架构蓝图

```mermaid
flowchart TD
    subgraph Authoring["一、三层策略与信号编写入口（写一次，到处运行）"]
        A1["零代码精选模板库\n(backend/library/strategies & indicators)"]
        A2["声明式截面+择时 DSL\n(filter + order_by + entry/exit)"]
        A3["Python Strategy & Indicator API V2\n(# @param 声明头 + 无凭证隔离沙箱)"]
    end

    subgraph Kernel["二、统一编译与信号内核 (backend/engine/)"]
        K1["StrategyManifest & ParamSpec 解析器"]
        K2["统一信号中枢（一处定义、三处消费）\n(36种K线/结构形态 + 6大实战信号 + 指标订阅)"]
        K3["全市场标的池解析器 (universe_resolver)\n(708只长桥自选 · 19个主题分组 · 四市场核心池)"]
    end

    subgraph Consumers["三、四大统一消费与执行引擎"]
        E1["全池形态与信号扫描 (/screener & /signals)"]
        E2["统一单标/截面组合回测 (Phase 3)"]
        E3["Walk-Forward 信号与策略参数寻优 (Phase 2/3)"]
        E4["统一部署运行时：信号虚拟账户 / 模拟盘 / 实盘 (Phase 4)"]
    end

    A1 --> K1
    A2 --> K1
    A3 --> K1
    K2 --> K1
    K3 --> K1
    K1 --> E1
    K1 --> E2
    K1 --> E3
    K1 --> E4
```

---

## 四、策略与指标编写契约规范

### 1. `# @param` 注释参数声明规范（Python Strategy V2 / Indicator V2 通用）

任何策略或指标文件顶部均可声明可调参数，前端会自动生成滑块与表单，参数寻优器会自动展开搜索网格：

```python
# @param bb_len int 20 range=10:80:5 label=布林周期 desc=计算布林中轨与标准差的K线根数
# @param bb_mult float 2.0 range=1.2:3.2:0.2 label=布林倍数 desc=上下轨宽度倍数
# @param mode choice trend choices=trend,reversion label=运行模式 desc=顺势突破或均值回归
# @param use_volume_filter bool true label=开启放量确认
```

### 2. 声明式策略 DSL 语法规范（`backend/engine/dsl_compiler.py`）

用于零代码与 AI 副驾驶生成**多标的截面选股与择时规则**，完全基于 Python AST 白名单解析（严禁 `eval`/`exec`/`**`）：

- **截面函数**：`rank(x)`（截面百分位 `[0, 1]`，升序）、`zscore(x)`（截断至 `[-4, 4]`）、`quantile(x, n)`（等频分桶 `0..n-1`）
- **通用数值函数**：`abs(x)`、`min2(a, b)`、`max2(a, b)`、`clip(x, lo, hi)`、`safe_div(a, b)`、`log1p_abs(x)`
- **可用字段**：行情量价与派生特征（`close`, `open`, `high`, `low`, `volume`, `ret_5d`, `ret_20d`, `ret_60d`, `volatility_20d`, `volume_ratio_5_20`, `rsi_14`, `adx_14`, `sma_20`, `sma_50`, `sma_200`, `bb_width`, `drawdown_60d`, `pe_ratio`, `pb_ratio`, `roe_ttm`, `market_cap` 等）
- **NaN 确定性语义**：`filter` 中任一引用字段为 `NaN` 的标的直接剔除（绝不填 `0`）；`order_by` 按得分降序排列，`NaN` 排末尾，并列得分按 `symbol` 升序保证可复现。

示例：
```json
{
  "name_zh": "半导体动量回调性价比轮动",
  "universe": "group:02｜半导体与存储",
  "rebalance": "weekly",
  "top_n": 8,
  "weight_scheme": "inverse_vol",
  "filter": "close > sma_50 and rsi_14 < 72 and volume_ratio_5_20 >= 0.85",
  "order_by": "0.55 * rank(ret_20d) + 0.25 * rank(volume_ratio_5_20) - 0.20 * rank(volatility_20d)"
}
```

### 3. Python Strategy API V2 与 Indicator API V2 契约

- **Strategy API V2** 实现 `initialize(ctx)` 与 `handle_data(ctx, data)`（可选 `before_trading_start` / `on_rebalance` / `after_trading_end`），在**无凭证隔离 Python 子进程沙箱**中执行，严禁访问网络、文件系统、数据库或环境变量，仅输出结构化 `OrderIntent`。
- **Indicator API V2** 接收 `df`（只读 OHLCV DataFrame）与 `params` 字典，在无凭证沙箱内返回标准 `output` 字典（`plots`、`signals`、`summary`），既可叠加至 K 线图预览，也可直接绑定为盘中/收盘信号订阅任务。

### 4. 「一处定义、三处消费」信号中枢规范（`backend/engine/signals/`）

所有内置实战信号（缩量挤压蓄势、趋势放量共振、高位量价背离、回踩均线止跌、20 日放量突破、超卖企稳反弹）统一注册在 `signal_registry.py`：
1. **统一参数源**：数据库表 `engine_signal_configs` 保存生效参数覆盖（未修改时回退代码默认值）。
2. **三处同源消费**：
   - 全池/分组实时与盘后扫描（`POST /api/engine/signals/scan`）
   - 历史信号胜率与前向收益分布回测（`POST /api/engine/signals/backtest`）
   - Walk-Forward 样本外参数寻优与一键写回（`POST /api/engine/signals/optimize` & `PUT /api/engine/signals/{id}/config`）
3. **动态大白话规则生成**：参数一经写回，前端展示的中文规则定义自动按最新生效阈值重新拼装，杜绝「页面写一套、后台跑另一套」。

---

## 五、六阶段实施路线图与状态追踪

| 阶段 | 核心交付模块 | 关键文件 / 接口 | 当前状态 |
| :--- | :--- | :--- | :--- |
| **Phase 1** | **统一策略与指标内核 + 精选模板库** | `backend/engine/{contracts,param_parser,indicators_builtin,dsl_compiler,sandbox_runner,universe_resolver}.py`、`backend/library/{strategies,indicators}` | ✅ 已合入 `main`（PR #45） |
| **Phase 2** | **统一信号中枢 + 36 种 K 线形态矩阵 + 708 自选/19 分组扫描、胜率回测、Walk-Forward 寻优与指标订阅 + 前端工作站接通** | `backend/engine/signals/{pattern_matrix,signal_registry,signal_backtester,signal_optimizer,alert_subscriptions}.py`、`backend/api/engine.py`、`backend/api/screener.py`、`/screener` · `/strategy` · `/signals` 前端三大面板 | ✅ 已合入 `main`（PR #45） |
| **Phase 3** | **统一多标的组合回测引擎 + 异步三段式防过拟合参数进化（IS/OOS/Blind Holdout）+ 不可变策略版本固化** | `backend/engine/{portfolio_backtester,evolution,portfolio_runner}.py`、`EngineStrategyVersion`、`backend/jobs/runner.py`、`/strategy`「多标组合回测 & 进化」面板 | 🚀 **本周期实施交付** |
| **Phase 4** | **统一部署运行时：多标的信号虚拟账户、策略持仓归属权隔离、实盘滑点偏差审计、策略健康守护（HEALTHY→WATCH→RETIRED）** | `backend/engine/deployments/{virtual_account,position_ownership,deviation_audit,guardian,deployment_runner}.py` | ⏳ 下一阶段（Phase 4） |
| **Phase 5** | **K 线图指标信号叠加、执行台重塑与导航收口** | `/trading` · `/trend` 前端工作站重构与 390px 移动端适配 | ⏳ 下一阶段（Phase 5） |
| **Phase 6** | **每日收盘自动化调度链与 AI 自然语言策略副驾驶** | `backend/engine/daily_pipeline.py`、`backend/engine/ai_strategy_copilot.py` | ⏳ 下一阶段（Phase 6） |

---

## 六、质量验收与上线门禁

每一阶段合入 `main` 前必须全部通过：
1. `python3 scripts/security_scan.py`（零密钥、零本机路径泄漏）
2. `backend/.venv/bin/python scripts/export_openapi.py` + `check_openapi_sync.py`（前后端 OpenAPI 契约零漂移）
3. `backend/.venv/bin/pytest backend/tests -q`（包含新引擎因果性前缀截断零未来函数校验 + 历史全量回归）
4. `npm --prefix frontend run generate:api-types && typecheck && test -- --run && build` + Playwright E2E
