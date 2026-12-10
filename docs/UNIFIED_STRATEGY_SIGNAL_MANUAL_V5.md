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

### 4. 「一处定义、处处消费」信号中枢规范（`backend/engine/signals/`）

所有内置实战信号（缩量挤压蓄势、趋势放量共振、高位量价背离、回踩均线止跌、20 日放量突破、超卖企稳反弹）统一注册在 `signal_registry.py`：
1. **统一参数源**：数据库表 `engine_signal_configs` 保存生效参数覆盖（未修改时回退代码默认值）。
2. **下游同源消费**：
   - 全池/分组实时与盘后扫描（`POST /api/engine/signals/scan`）
   - 个股图表历史标记（`GET /api/engine/signals/{signal_id}/markers`）
   - 历史信号胜率与前向收益分布回测（`POST /api/engine/signals/backtest`）
   - 条件规则与内置信号的服务端提醒（`POST /api/engine/subscriptions/{id}/test` 与内部定时任务）
   - Walk-Forward 样本外参数寻优与一键写回（`POST /api/engine/signals/optimize` & `PUT /api/engine/signals/{id}/config`）
3. **动态大白话规则生成**：参数一经写回，前端展示的中文规则定义自动按最新生效阈值重新拼装，杜绝「页面写一套、后台跑另一套」。
4. **闭合 K 线按规则版本幂等**：触发身份由订阅、来源、标的、`bar_label`、实际参数、规则源码哈希、股票池范围与成员指纹共同决定。完全相同的规则重复轮询同一根已收盘 K 线只写入一条日志；用户显式升级规则后，即使仍命中同一根 K 线，也会生成一条带新版本身份的可审计记录。

已保存的 DSL 条件规则通过 `backend/engine/strategy_dsl_snapshot.py` 复用同一编译、特征提取、过滤、排序和目标权重计算。规则预览与提醒使用同一快照入口；图表深链展示的是该订阅已经真实记录的触发点，不把尚未触发的历史日期补画成提醒。

### 5. 三类信息严格分账与五段式机会卡规范（`backend/engine/deployments/`）

系统严格禁止将单日启发式打分、形态扫描或新闻异动冒充「正式策略买卖信号」，全站所有出口（`/signals`、`08:00` 晨报、模拟盘）强制执行三类分账：

1. **`FORMAL`（正式策略信号）**：必须同时满足 ① 绑定盲测 `verdict=PASS` 的不可变固化策略版本（`EngineStrategyVersion`），且服务端证据明确包含 `lookahead_flips=0`、达标的 DSR、PBO 与两倍成本压力结果；② 部署处于运行态，或虽因健康守护暂停但仍继续生成 `EXIT/REDUCE/RISK_STOP` 风险退出；停止、归档或版本归档会撤销全部正式资格；③ 服务端行情与冻结股票池逐成员新鲜度全部匹配；④ 基于已闭合 K 线并按持久化水位键（`dedupe_key = deployment_id:version_id:symbol:bar_date:action`）唯一写入，重复重放 100% 幂等；⑤ 携带明确有效期（`valid_until_date`）。
2. **`RESEARCH_OBSERVE`（研究观察信号）**：尚未通过盲测 `PASS` 的候选策略在研究观察或独立虚拟盘（`VIRTUAL_PAPER`）中的前向试跑记录，仅供验证规则，不计入正式信号战绩。
3. **`MARKET_OBSERVE`（市场观察提醒）**：多维评分候选计划、36 种 K 线形态雷达、放量异动与公告摘要，仅供研究线索。

每条策略信号采用**四层解耦状态机**（`opportunity_status` 机会有效态 · `execution_status` 虚拟成交态 · `delivery_status` 通知投递态 · `outcome_status` 1D/5D/20D 事后真实表现与 MFE/MAE）与**五段大白话机会卡**：
- **为什么触发（`why_triggered_zh`）**：用自然中文说明触发时的截面排名、价格与目标权重变动；
- **历史与样本外可信度（`reliability_zh`）**：只展示滚动样本外与盲测保留区表现，严禁拿样本内高收益当卖点；
- **怎么观察与何时失效（`how_to_observe_zh`）**：写明信号有效期、次根开盘执行口径及失效条件；
- **虚拟账户仓位计划（`account_plan_zh`）**：给出对应独立多标虚拟账户的目标仓位比例与风控上限；
- **事后真实追踪（`posterior_outcome_zh`）**：到期自动回填信号后 1/5/20 个交易日真实涨跌幅及最大顺向/逆向波动。

### 6. 统一股票池范围、提醒版本与触发查询（2026-12 第一轮交付）

同一条规则在各入口必须看到同一批标的。范围通过 `backend/engine/universe_scope.py` 成为规则的一部分：

1. **范围随规则声明**：DSL 支持 `scope_mode=limited|full` 与 `scope_limit`，股票池引用、基准、自定义标的和范围共同编译进 `code_hash`；策略版本、回测结果、提醒订阅都保存同一份声明，`UniverseScope` 返回请求数、去重数、实际计算数、限额排除数、成分哈希与解析时间。已保存策略的声明优先于请求里遗留的 `max_symbols`，旧参数不能改变实际计算范围。
2. **超限明确拒绝**：`full` 模式超过能力上限直接报 `SCOPE_LIMIT_EXCEEDED`，不再以「全池」名义只算一部分。试算、同步/后台回测、提醒和模拟运行统一使用 200 只产品能力上限；声明范围超出时返回明确错误，绝不静默缩减后继续计算。
3. **提醒版本冻结**：条件规则订阅创建时保存 `source_code_snapshot`、`source_code_hash`、股票池引用、`scope_mode`、`scope_limit`，评估只读快照；编辑策略不会漂移旧提醒，`PATCH .../subscriptions/{id}` 传 `refresh_strategy_snapshot: true` 才显式升级。升级动作同步更新源码、版本哈希、股票池和范围，避免出现“哈希是新版、执行仍是旧范围”。触发去重键也绑定同一规则版本、有效参数和范围，因此升级后的首条同 K 线信号不会被旧版本压掉，之后仍保持幂等。历史无快照订阅标记 `LEGACY_LIVE_SOURCE`，不回填、不改写触发日志。
4. **触发按订阅查询**：`GET /api/engine/subscriptions/{id}/triggers?symbol=&start=&end=&limit=&offset=` 按订阅、标的和 K 线日期范围读取真实触发，图表不再依赖全局最近 40 条。前端分页读取当前图区的全部记录；达到 10,000 条防御上限或请求失败时明确披露。`bar_label` 保留完整闭合时间（≤32 字符），日线、周线和小时线提醒会按真实 K 线周期映射或聚合并可使用同日的实际 K 线。
5. **三种结果状态分账**：`coverage.result_status` 区分 `OK`（全部参与）、`PARTIAL_DATA`（部分缺行情或预热不足）与 `NO_DATA`（无可用数据）。只有 `OK` 且通过数为 0 才叫「真实零命中」；数据缺失一律显示缺口数量与示例标的。

---

## 五、核心防伪与风控硬契约（C01–C18）

| 契约域 | 硬规则要求 | 代码落点与测试守护 |
| :--- | :--- | :--- |
| **时间因果与成交（C01–C05）** | 前缀截断与完整历史逐步评估 100% 一致（零未来函数）；收盘信号统一于次根开盘（`NEXT_OPEN`）撮合；严格执行 A 股 T+1、涨跌停锁死、停牌不可成交、港股整手与四市场真实税费滑点 | `backend/engine/portfolio_backtester.py`、`backend/backtest/execution_model.py` |
| **截面确定性与防过拟合（C06–C07, C10–C12）** | `NaN` 保留空值绝不填 `0`；并列得分按 `symbol` 升序保证复现；参数进化强制切分 `IS / OOS / Blind Holdout`，基于真实候选收益矩阵计算 CPCV/PBO、基于真实净值计算 DSR，并通过截断行情重跑验证零未来函数；任一必填证据缺失或未达标只能研究观察 | `backend/engine/dsl_compiler.py`、`backend/engine/evolution.py`、`backend/backtest/validator.py`、`deployment_runner.py` |
| **水位幂等与脏数据熔断（C08–C09）** | 每个部署维护持久化 `last_watermark_date` 与唯一 `dedupe_key`，同一闭合行情重复推进零重复信号、零重复委托；核心行情缺失或停滞超阈值立即置为 `DATA_BLOCKED`；正式运行还必须逐成员检查冻结股票池，任一成员缺失或陈旧则整批信号降为研究观察并披露成员原因 | `backend/models/engine_models.py`、`backend/engine/deployments/deployment_runner.py` |
| **健康守护、底仓归属与实盘门禁（C14–C18）** | 虚拟盘回撤触及警戒/上限自动切入 `WATCH` / `PAUSED_BY_GUARDIAN` 停止新开仓；OMS 卖单强制核验 `StrategyPosition(account_id, strategy_id, symbol)` 严禁误卖 `manual` 手动底仓或兄弟策略持仓；记录成交滑点 `bps` 审计；真实资金交易默认关闭 | `backend/engine/deployments/ownership_and_audit.py`、`backend/trading/execution_service.py` |

---

## 六、里程碑实施路线图与状态追踪（对齐总手册 V5.0–V6.0）

| 里程碑 | 核心交付模块 | 关键文件 / 接口 | 当前状态 |
| :--- | :--- | :--- | :--- |
| **V5.0 内核与信号中枢（Phase 1–2）** | 统一策略与指标内核、精选模板库、36 种 K 线形态矩阵、6 大实战信号 19 分组扫描/胜率回测/Walk-Forward 寻优与纯信号订阅 | `backend/engine/{contracts,param_parser,dsl_compiler,sandbox_runner,universe_resolver}.py`、`backend/engine/signals/*` | ✅ 已合入 `main`（PR #45） |
| **V5.1 组合回测与盲测进化（Phase 3）** | 多标的周期调仓组合回测引擎、异步三段式防过拟合参数进化（`IS/OOS/Blind Holdout`）、不可变策略版本固化（`EngineStrategyVersion`） | `backend/engine/{portfolio_backtester,evolution,portfolio_runner}.py`、`PortfolioBacktestEvolutionPanel.tsx` | ✅ 已合入 `main`（PR #46） |
| **V5.3 首个日常实用里程碑（Phase 4）** | 权威正式信号账本（三类分账 + 水位幂等去重 + 五段大白话机会卡）+ 独立多标虚拟账户 + 策略健康守护自动暂停 + 手动底仓/分策略归属硬隔离 + 滑点 `bps` 审计 + 08:00 晨报分账接入 | `backend/engine/deployments/{deployment_runner,ownership_and_audit}.py`、`FormalSignalsAndVirtualAccountPanel.tsx`、`daily_report.py`、`execution_service.py` | ✅ 已合入 `main`（PR #47） |
| **V5.2 因子研究台与验证加固** | 20 个透明跨市场量价/风控/流动性/PIT 基本面因子库（每日覆盖率、Spearman Rank IC/ICIR、多窗口衰减、五分位次日开盘扣费净值、冗余相关性矩阵、一键合成 DSL 草案）+ 组合/进化 2 倍交易成本压力对比 + 全量试验防污染台账（`EngineResearchTrial`）+ C01–C18 硬契约自动回归集 | `backend/engine/factors/{catalog,analyzer}.py`、`FactorResearchLabPanel.tsx`、`test_v52_factor_lab_and_c01_c18_contracts.py` | ✅ 已合入 `main`（PR #48） |
| **V5.4 人本四步法收口与图表信号叠加** | `/strategy` 四步人本工作流与 5 大主工作区、`/trend` K 线图因果叠加 `Indicator V2` 与权威账本 `signal_uid` 买卖标记、`/trading` 5 大视图合并与全站 `390px` 零横向溢出验证 | `ChanlunChart.tsx`、`trend/page.tsx`、`strategy/page.tsx`、`trading/page.tsx`、`test_v54_symbol_signal_overlay_and_indicator_alignment.py` | ✅ 已完成（PR #49） |
| **V5.5 默认自动影子盘、免管理员崩溃部署与 Resend 优先机会提醒** | 默认启动 3 套低相关性自动影子虚拟盘舰队（`VIRTUAL_PAPER`，零真金、实盘通道锁定）、打通后台调度器/`worker.py --mode autopilot`/GitHub Actions 自动推演与事后胜率回填、全面解除零真金影子盘与因子/信号模块在云端部署下的管理员锁定与 403 崩溃、`RESEND_API_KEY` 严格 #1 优先（留空 `ALERT_EMAIL_FROM` 自动启用 `onboarding@resend.dev`）+ 大白话中文交易机会提醒邮件与一键测试 | `backend/engine/{autopilot,opportunity_mailer}.py`、`backend/sentinel/email_providers.py`、`ShadowAutopilotCockpit.tsx`、`test_v55_shadow_autopilot_resend_and_open_deploy.py` | ✅ 已完成（PR #51） |
| **V6.0 受控大白话 AI 策略副驾驶与影子盘竞技场** | 自然语言「AI 一句话写策略」（免 Key 确定性量化引擎 + 可选大模型精调，强制 `compile_strategy_dsl()` AST 白名单编译防幻觉、即时运行 1x+2x 成本压测、一键固化并投入自动影子虚拟盘）+ 影子盘竞技场（0–100 综合健康分优胜劣汰排名、多策略共振焦点标的榜、动态低波虚拟配权建议、一键暂停触线落后虚拟盘、Resend 精选速报直发） | `backend/engine/{ai_strategy_copilot,shadow_arena}.py`、`AiStrategyCopilotPanel.tsx`、`ShadowAlphaArenaPanel.tsx`、`test_v60_ai_copilot_and_shadow_arena.py` | ✅ 已合入 `main`（PR #52） |
| **V6.1 实战量化分析落地生产与 `/predictions` 崩溃根治** | 根治云端 `/predictions` 页面的 React Error #31 崩溃（安全格式化后端嵌套 `ModelCardWindow` 与全量指标空值防御）+ 加固 Vercel 前端构建（固定 Node 22 与 lockfile 同步回归测试）；落地免登录即用的「实战量化分析 & 一键落地影子盘」工作台 | `backend/engine/quant_analysis.py`、`QuantAnalysisWorkbenchPanel.tsx`、`predictions/page.tsx`、`test_v61_quant_analysis_and_predictions_resilience.py`、`test_deploy_vercel_config.py` | ✅ 已合入 `main`（PR #52） |
| **V7.0 7×24 全自动跨市场影子印钞机与全站零门禁闭环** | **升级 50/30/20 全天候 5 策略跨市场影子舰队（美股/AI 半导体/港股科网/A 股蓝筹/7×24 加密，支持 `CNY/USD` 一键折算切换）+ 内置大盘弱势降仓保护伞（`0.40x`）与每日单票 ATR 硬止损/移动止盈锁利；上线环境变量优先 + 网页端 Fernet 加密入库的 Resend 密钥保险箱（只写不回显、防篡改校验）及双轨防骚扰邮件（精选即时信号 + 08:00 BJT 早报）；打通 Vercel Hobby 每日 Cron + GitHub Actions 多时段远程唤醒 + 浏览器访问静音补跑三重 7×24 驱动；彻底拆除早晚报、盘中实时监控、新闻多空影响分析与本地自选池 4 处管理员登录锁墙，并将 `/signals` 收口为统一 4 页签大白话导航（实盘券商与解锁接口继续保持 403 硬锁定）** | `backend/engine/{email_vault,autonomous_hub,autopilot}.py`、`deployment_runner.py`、`frontend/src/app/api/cron/autopilot/route.ts`、`ShadowAutopilotCockpit.tsx`、`DailyReportCenter.tsx`、`RealtimeMonitorPanel.tsx`、`signals/page.tsx`、`test_v70_autonomous_loop_zero_lockwalls.py` | ✅ 已实现 |
| **V7.1 商业对标收口（2026-12-09，待发布）** | 公开计算路由在多市场回测、组合、扫描、因子与风控等 15 条路径统一代理 Python；生产要求后端且故障关闭。内置信号同源进入扫描、图表、回测、优化与提醒；保存后的 DSL 条件规则可直接订阅。提醒账本记录成功/失败/连续失败/下次运行，同闭合 K 线幂等。回测结果绑定请求快照；影子盘同配置复用并支持会话深链。组合预览的完整约束链与运行时共同子集分离披露。 | `frontend/cloudflare-edge-worker.mjs`、`backend/engine/signals/*`、`backend/engine/strategy_dsl_snapshot.py`、`frontend/src/features/stock/StockChartCard.tsx`、`frontend/src/features/strategy/*`、`backend/trading/shadow_engine.py` | 🟡 **代码与隔离验收完成；线上未发布** |
| **后续规划 跨市场实时韧性与灰度受控实盘** | 跨市场行情源韧性加固、独立审批灰度真实资金执行、macOS/Windows 真机桌面安装验证 | `backend/trading/`、`desktop/` | ⏳ 下一阶段规划 |

---

## 七、质量验收与上线门禁

每一阶段合入 `main` 前必须全部通过：
1. `python3 scripts/security_scan.py`（零密钥、零本机路径泄漏）
2. `backend/.venv/bin/python scripts/export_openapi.py` + `scripts/generate_ts_client.py` + `scripts/check_openapi_sync.py`（前后端 OpenAPI 契约零漂移）
3. `backend/.venv/bin/pytest -v`（含新引擎因果性、水位幂等、底仓归属保护与 `e2e_v45` 安全隔离回归）
4. `(cd frontend && npx tsc --noEmit && npm test && npm run build)` + Playwright E2E

### 7.1 当前边界（不得省略）

- 组合目标仓位预览会执行单标的上限、现金缓冲、总敞口、换手、最小名义额和交易单位等完整预览约束；当前历史回测与模拟交易运行时只共同接入“单标的上限＋超限留现金”。现金缓冲、换手、最小名义额与交易单位的全量运行时接入仍是后续工作，预览接口会用 `consistency.same=false` 明确列出差异。
- 旧 `frontend/cloudflare-quant-engine.mjs` 仍在仓库中，供显式演示与回滚；生产配置要求 15 条公开计算路径走 Python 后端。配置矛盾、后端地址缺失或后端不可达时返回 `503`，不会自动切回旧引擎。
- 本轮完成的是代码、隔离数据库和真实浏览器验证；没有部署到 Railway 或 Cloudflare，也没有验证用户留存、商业转化或付费意愿。公开站当前行为以已部署版本为准。
- 条件规则提醒已有真实扫描、失败状态和闭合 K 线幂等测试；长时间自然日调度稳定性仍需部署后观察。页面少量长策略名会按响应式规则截断，需结合页面合同判断是否继续优化。

