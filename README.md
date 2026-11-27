<p align="center">
  <img src="frontend/public/images/quantpilot-logo-mark.png" width="72" alt="QuantPilot AI 标志">
</p>

<h1 align="center">QuantPilot AI</h1>

<p align="center"><strong>多市场投资研究、策略验证与交易复盘</strong></p>
<p align="center">
  <a href="#features">功能与界面</a> ·
  <a href="#progress">开发进度</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#architecture">技术栈</a> ·
  <a href="#data-sources">数据与配置</a> ·
  <a href="#risk-defense">账户与交易</a> ·
  <a href="#testing">参与开发</a>
</p>

QuantPilot AI 是一个可以在自己电脑上运行的投资研究工具，支持美股、港股、A 股和加密资产现货。你可以跟踪一组自选，查阅个股研报的依据，用历史行情检验交易规则，再用模拟账户观察这些规则在新行情中的表现。基础研究和本地模拟无需配置券商账户或语言模型。

<a id="showcase"></a>

![投资工作台，展示市场概览、模拟组合净值、行业涨跌和风险监控](docs/screenshots/01-dashboard.png)

<a id="features"></a>
<a id="pages"></a>

## 功能与界面

### 从市场概览找到要研究的标的

在**投资工作台**切换美股、港股和 A 股，查看市场开闭盘时间、行业涨跌、自选分组和默认人民币（`CNY ¥`）计价的多币种模拟组合（支持 `CNY / USD / HKD` 0ms 切换并精确拆解资产 Alpha 与汇率损益，开启自动刷新后接入 Serverless-safe SSE 轻量实时报价流）。右侧风控栏集成 `NQ=F / ES=F` 股指期货先导哨与纯美股四维泡沫/抄底温度计（剔除加密、商品与反向 ETF 跨资产干扰），跨资产视图补充美债收益率、黄金和市场波动率。

**选股雷达**在内置股票池内按投资价值、交易时机、风险和市盈率筛选。打开**个股详情**除查看财务指标、三维评分依据与美股期权主力墙外，还可对照当日静态锁定的 `S1/S2/R1/R2` 筹码支撑阻力（盘中不随现价漂移，自动识别破位后的顶底互换与订单流净 Delta 确认）、**订单流透镜**（时段锚定 CVD、Delta Pulse 热力 K 线、吸收/高潮标记与右侧活跃波段 `POC / dPOC` 净 Delta 剖面，强制披露真实逐笔/近似口径）与 15 日时空推演走廊。

[受控 RD-Agent 自动研发与 AST 沙箱（v4.3）](docs/screenshots/32-controlled-rd-agent-sandbox.png) · [无尘因果因子与八大策略族比武（v4.2）](docs/screenshots/31-causal-factors-8family-arena.png) · [12 阶可信策略验真与试验账本（v4.1）](docs/screenshots/30-strategy-research-12stage-verifier.png) · [实时监控与统一推送台账（v4.0）](docs/screenshots/29-realtime-monitor-unified-notify.png) · [每日投研邮件与投递中心（v3.9）](docs/screenshots/28-daily-report-email-center.png) · [极夜深色工作台（CNY 多币种净值）](docs/screenshots/22-glacier-dark-cny-workbench.png) · [组合相关性与压力测试](docs/screenshots/25-portfolio-correlation-stress.png) · [Pine v6 双向告警闭环](docs/screenshots/26-pine-webhook-bridge.png) · [每周复盘归因周报](docs/screenshots/27-weekly-attribution-digest.png) · [订单流透镜（CVD + 波段剖面）](docs/screenshots/20-stock-orderflow-lens.png)

### 概率推演、证据链研报、缠论 Pro、自动化日报与独立实时监控

**AI 预测**基于 5 年长面板 24 维因果特征、`NEXT_OPEN` 三重屏障打标与 Platt 概率校准 LightGBM，提供 10 日突破/回撤条件概率、带 11 日隔离带的样本外 `ROC-AUC / Brier` 真实记分卡、**24F 基线 vs 28F 订单流特征样本外消融记分卡**（仅当样本外 `ΔAUC ≥ +0.003` 且 Brier 不劣化时才允许晋级），以及融合 `KNN-5` 历史相似形态与零漂移 `FFT` 的 15 日时空推演走廊（美/港/A 股跳过周末，加密现货启用 7×24 连续自然日轴，支持毫秒级现价重锚定）。

**AI 研报**列出已知事实、量化判断与证伪条件，每条带编号的引用均可溯源至原始证据，支持「反方压力测试」与分角色大模型路由 + 结构化裁判。**K 线趋势**升级为净室 **缠论 Pro** 引擎，支持 `实用新笔 / 严格五K / 敏锐短线` 口径切换、趋势背驰与盘整背驰拆分、融合因果订单流共振加分的 0–100 信号质量分与单点止损、实时 `1B/2B/3B/1S/3S` 结构预判监控表（`≤0.5%` 临近触发提醒）、全链路不变量自检与一键导出 **TradingView Pine v6 双向脚本**。**信号中心**整合 **独立多市场实时监控与统一即时推送（`v4.0`）**、**正式已验真策略信号 vs 研究候选信号分层（`v4.1`）** 及 **自动化每日投研日报与真实邮件投递中心（`v3.9`–`v4.3`）**：后台独立守护进程 `worker.py --mode monitor` 按交易时段解耦行情缓存 TTL 持续巡检自选/持仓与已通过验证的 `StrategyVersion`（确认至提交 `≤60s` SLA 实测建账），仅允许已验真策略产出 `FORMAL` 正式信号，未验真融合信号显式标注 `RESEARCH_CANDIDATE`，并内置策略超预期回撤自动暂停（`PAUSED_DRIFT` + `L1` 告警）；晨报默认每日北京时间 `08:00` 依 `exchange_calendars` 跳过休市旧行情、自动附带 **6 维策略治理专章**（已验证策略表现、RD-Agent 自动研发与全量研究试验账本、正式信号、失效预警、实盘预期偏差、继续研究/淘汰建议）并真实送达手机友好 HTML 邮件。

<details>
<summary>查看实时监控推送台账、每日投研邮件中心、缠论 Pro、Pine 双向闭环、订单流透镜与每周归因周报界面</summary>

![独立多市场实时监控与统一推送台账，展示 L1/L2/L3 完整正式提醒载荷、≤60s SLA 延迟指标与多通道审计台账](docs/screenshots/29-realtime-monitor-unified-notify.png)

![每日投研日报与真实邮件投递中心，展示历史日期归档、Resend/SMTP 投递审计状态与 640px 手机端 HTML 沙箱预览](docs/screenshots/28-daily-report-email-center.png)

![TradingView Pine v6 双向告警闭环，展示跨市场代码归一、三闸联审裁决与人工复核下单入口](docs/screenshots/26-pine-webhook-bridge.png)

![极夜深色主题下的机构级每周投研与归因复盘周报，展示多币种 Alpha/FX 零残差拆解与五维归因报表](docs/screenshots/27-weekly-attribution-digest.png)

![缠论 Pro 工作台，展示实用/严格五K口径、信号质量分、预判触发监控表与多周期共振](docs/screenshots/19-trend-chanlun-pro.png)

![订单流透镜，展示三档数据来源徽章、Delta Pulse 热力 K 线、右侧波段 POC/dPOC 剖面与同步 CVD 副图](docs/screenshots/20-stock-orderflow-lens.png)

![AI 5Y 预测雷达与 24F vs 28F 隔离带样本外消融记分卡](docs/screenshots/24-predictions-orderflow-ablation.png)

![信号战绩记账本与 Brier 概率校准分布图](docs/screenshots/21-signals-brier-calibration.png)

</details>

### 12 阶可信策略验证、无尘因果因子、八大策略族比武与受控 RD-Agent 自动研发

**策略研究中心（`/strategy`）**以 **不可绕过的 12 阶可信策略验证流水线、无尘因果因子引擎、八大策略族比武场与受控 RD-Agent 自动化研发闭环（`v4.1`–`v4.3`）** 为核心入口：内置 12 项净室 Kakushadze Alpha101 + Qlib 时点 `ts_*/cs_*` 因果因子库与 **AST 因果白名单安全沙箱（零 `exec/eval`/Docker，强制 `[1, 120]` 正整数窗口杜绝未来偏移与代码注入）**，在同一 `BaseStrategy + StrategySpec` 契约下统辖八大优先策略家族（13 款策略），并通过受控 RD-Agent 闭环在前 75% 开发集内自动提出经济逻辑假设、执行净化 WFO / CPCV 筛选，仅对单名开发集胜出者开放 **1 次 25% 密封保留集（Sealed Holdout Vault）终测**；严禁 AI 篡改冻结门槛（`400 THRESHOLD_TAMPERING_BLOCKED`）、重复拆封保留集（`HOLDOUT_BUDGET_BLOCKED`）、隐藏失败试验（`DELETE` 硬返 `405`）或直接启用真实资金。全部验证流水线在终测前一次性冻结准入门槛（样本外扣费净 `Sharpe ≥ 0.60`、`DSR ≥ 90%`、`PBO ≤ 0.35`、`2x` 成本+`2%` 成交量上限样本外净收益 `> 0%`、日线样本外成交 `≥ 20` 笔、未来函数翻转 `= 0`），经 `NEXT_OPEN` 跨市场真实微结构撮合、Politis-Romano 平稳块重采样、影子盘 `≥ 14` 天且 `≥ 10` 笔闭环考核与人工审核签署方能获准实盘（`APPROVED_LIVE`）。

**自动交易**提供本地模拟、**实盘策略准入硬拦截**（未达 `APPROVED_LIVE` 的策略严禁绑定 `LIVE` 真实资金账户，熔断激活自动清除实盘解锁态）、**跨标的组合相关性热力图与极端情景压力测试**（基于 `Ledoit-Wolf` 60D 收缩协方差评估有效独立押注数 `Neff`、拥挤配对、四大极端情景在 `CNY / USD / HKD` 下的资产冲击 + 汇率冲击零残差拆解、`skfolio HRP / Min-CVaR` 调仓差额与低相关防守对冲候选，并附可选 Mastra 跨标的组合顾问）、委托审批、零资金影子盘和默认以 **`CNY`（`¥`）** 汇总的 FIFO 成交复盘。

<details>
<summary>查看受控 RD-Agent 自动研发、无尘因果因子与八大策略族比武、12 阶验证中心与极夜深色界面</summary>

![受控 RD-Agent 自动化策略研发闭环与 AST 因果白名单沙箱，展示单次密封保留集锁、越权前视拦截与不可删改假设台账](docs/screenshots/32-controlled-rd-agent-sandbox.png)

![无尘因果因子库 IC/RankIC 审计与八大优先策略族 12 阶同台比武排行榜](docs/screenshots/31-causal-factors-8family-arena.png)

![策略研究中心与不可绕过 12 阶可信验证记分卡，展示扣费样本外 Sharpe、DSR/PBO、策略排行榜与只增试验账本](docs/screenshots/30-strategy-research-12stage-verifier.png)

![跨标的组合相关性热力图、四大极端情景压力测试与 skfolio HRP/Min-CVaR 调仓对冲诊断](docs/screenshots/25-portfolio-correlation-stress.png)

![极夜冰川深色工作台（Glacier Dark），展示默认人民币 CNY 模拟组合净值、Alpha/FX 归因与多维风控](docs/screenshots/22-glacier-dark-cny-workbench.png)

![策略实验室 2D 参数稳健性高原热力图与千次蒙特卡洛路径压测](docs/screenshots/23-strategy-plateau-montecarlo.png)

![成交复盘，可查看成交配对、收益和退出原因](docs/screenshots/08-trading-journal.png)

</details>

<a id="glacier-ux-motion"></a>

工作台支持浅色「冰川晨光（Glacier Light）」与深色「极夜冰川（Glacier Dark，零紫色强调）」双主题切换、通透/高清晰双读数模式，以及 **`⌘+Shift+H`（`Ctrl+Shift+H`）一键金额隐私遮罩**（隐藏账户净值、盈亏额、冲击损益与周报金额，保留股价与涨跌幅百分比，便于安全截屏分享）。[查看全部 32 张界面截图](docs/screenshots)

<a id="quickstart"></a>

## 快速开始

本地运行使用 Python 3.12 和 Node.js 22，与仓库自动检查的版本一致。默认使用本机数据库。获取行情和安装依赖需要联网。

```bash
git clone https://github.com/curtainchris233-hub/QuantPilot-AI.git
cd QuantPilot-AI
```

**1. 启动服务端。** 在仓库根目录打开终端，选用对应系统的命令，并保持该终端运行。

**macOS 或 Linux**

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

**Windows PowerShell**

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

**2. 启动网页。** 在仓库根目录打开第二个终端。

```bash
cd frontend
npm ci
npm run dev
```

启动后打开 [投资工作台](http://localhost:3000)。本机还可以查看 [服务状态](http://127.0.0.1:8000/api/settings/health) 和 [交互式接口文档](http://127.0.0.1:8000/docs)。

**第一次可以这样试。** 在工作台搜索 `NVDA`，打开个股页，先核对报价来源和更新时间，再创建一条「向下跌破 20 日均线」的提醒。在「信号中心」可以找到这条规则。系统记录创建时价格位于均线哪一侧，之后检测到符合方向的穿越才会触发。也可以尝试港股 `0700.HK`、A 股 `600519.SH` 或现货交易对 `BTC-USDT`。

<a id="architecture"></a>

## 技术栈与项目结构

| 部分 | 主要技术 | 在项目中的用途 |
| --- | --- | --- |
| 网页与交互 | Next.js 15、React 19、TypeScript、Tailwind CSS、shadcn/ui | 页面与交互、样式，以及浏览器与服务端之间的数据传递与权限网关代理 |
| 图表可视化 | TradingView Lightweight Charts、Recharts | 绘制行情与成交量、缠论标注、15 日时空推演扇形走廊、组合净值和策略表现 |
| 认证与多智能体 | Better Auth、Drizzle ORM、Mastra（`@mastra/core`） | 可选登录会话与读写权限隔离，以及多角色（看多/看空/风控/综合）投研分析 |
| 服务端引擎 | Python 3.12、FastAPI、Uvicorn、Pydantic | 提供行情、评分、5Y 预测、研报、策略、风控和交易接口，读取并校验配置 |
| 开源量化与机器学习栈 | `ta`、`QuantStats`、`skfolio`、`LightGBM`、`scikit-learn`、`SciPy` | 标准量价指标、Alpha/Beta/IR/PSR 回测体检、HRP/Min-CVaR 组合优化、三重屏障概率校准与 KNN/FFT 周期推演（另提供 [可选扩展依赖](backend/requirements-extra.txt) 按需接入 `ccxt` / `akshare` / `edgartools`） |
| 列式数据湖、存储与推送 | `PyArrow`、`DuckDB`、Cloudflare R2、SQLAlchemy、SQLite/PostgreSQL、Upstash Redis、Resend | `float32` 压缩 Parquet 历史湖与进程内列裁剪查询；默认本地零配置运行，可无缝切换免费云原生底座 |

<a id="closed-loop"></a>

网页向服务端请求数据，评分、5Y 预测、研报和策略模块共用行情网关与 Parquet 数据湖。委托另行经过账户权限和风险检查，再交给本地模拟账户或对应券商。

```mermaid
flowchart TD
    Web["浏览器中的工作台"] --> API["FastAPI 服务"]
    API --> Research["评分、5Y 校准预测、研报与策略验证"]
    API --> Orders["委托与风险检查"]
    Research --> Data["多源行情、财报与 R2 Parquet 湖"]
    Orders --> Data
    Orders --> Paper["本地模拟账户"]
    Orders --> Broker["券商与交易所"]
```

开发时可从 [网页页面](frontend/src/app)、[多智能体编排](frontend/src/mastra)、[服务端接口](backend/api)、[5Y 机器学习引擎](backend/ml)、[数据来源](backend/data_gateway)、[策略验证](backend/backtest)、[告警分发](backend/sentinel) 或 [交易与复盘](backend/trading) 进入源码。完整依赖见 [网页依赖清单](frontend/package.json)、[服务端主依赖](backend/requirements.txt) 与 [可选扩展连接器清单](backend/requirements-extra.txt)。

<details>
<summary>查看本地接口示例</summary>

运行服务端后，可在接口文档中试用这些查询。将 `NVDA` 换成其他支持的代码即可。

- `GET /api/market/quote/NVDA` 返回价格、币种、数据来源和更新时间；`GET /api/market/stream?symbols=NVDA,SPY` 返回 Serverless-safe 有界 SSE 实时行情流。
- `GET /api/market/fx-rates?base=CNY` 返回 `CNY / USD / HKD / USDT` 实时交叉汇率矩阵与来源披露（`LIVE / CACHED / STATIC_FALLBACK`）。
- `GET /api/market/sr-anchors/NVDA` 返回当日静态锁定的 `S1/S2/R1/R2` 筹码支撑阻力、五态顶底互换状态与订单流净 Delta 确认。
- `GET /api/orderflow/NVDA` 返回带三档来源披露的时段锚定 CVD、Delta Pulse 热度/吸收标记与活跃波段 `POC / dPOC` 净 Delta 剖面。
- `GET /api/trend/analyze/NVDA?preset=strict` 返回缠论 Pro 分型/笔/中枢、趋势与盘整背驰拆分、信号质量分与实时预判触发监控表。
- `GET /api/trend/NVDA/pine` 导出原生 MIT TradingView Pine Script v6 双向交易计划、中枢叠加与 Webhook JSON 模板。
- `POST /api/signals/webhook/tradingview`（HMAC 验签）与 `POST /api/signals/webhook/test`（本地一键演练）将外部 Pine 信号送入三闸联审人工待复核队列。
- `GET /api/trading/portfolio/diagnostics?base_currency=CNY` 返回跨标的 Ledoit-Wolf 收缩相关性矩阵、四大极端情景冲击拆解与 `skfolio` HRP/Min-CVaR 调仓对冲建议。
- `GET /api/signals/weekly-digest?base_currency=CNY` 返回按 ISO 自然周固化的五维归因复盘周报（支持多渠道幂等推送）。
- `GET /api/monitor/events`、`POST /api/monitor/scan`、`GET /api/monitor/deliveries`、`POST /api/monitor/notify/test` 与 `GET /api/monitor/status` 分别提供独立多市场实时信号事件流、即时巡检、统一多渠道推送台账、通道连通测试与后台任务心跳 / 延迟 SLA（`≤60s`）。
- `GET /api/strategy-lab/overview`、`POST /api/strategy-lab/verify`、`GET /api/strategy-lab/{factors,families}`、`POST /api/strategy-lab/{factors/evaluate,arena/run}`、`GET /api/strategy-lab/rd/{sandbox-spec,overview}`、`POST /api/strategy-lab/rd/{run,evaluate-expression}`、`GET /api/strategy-lab/experiments`、`POST /api/strategy-lab/versions/{id}/{promote-shadow,approve-live,retire}` 分别提供策略排行榜与淘汰分诊、12 阶全链路验真、12 项无尘因果因子 IC/RankIC 审计、八大策略族比武、受控 RD-Agent 自动研发与 AST 白名单沙箱验真、只增试验账本（`DELETE` 硬返 `405`）以及影子盘晋级 / 人工签署实盘准入闭环。
- `POST /api/backtest/cash-parking`、`POST /api/backtest/param-heatmap`、`POST /api/backtest/monte-carlo` 分别执行 `QQQ/SPY` SMA200 底仓停泊轮动、2D 参数稳健性高原扫描与向量化蒙特卡洛压测。
- `GET /api/predictions/ablation` 返回隔离带样本外 `Baseline-24F` vs `Orderflow-28F` 特征消融记分卡与晋级判定。
- `GET /api/signals/calibration` 返回信号战绩记账本的 Brier 概率校准记分卡与 4 档校准分布。
- `GET /api/market/temperature` 返回 `NQ=F / ES=F` 期货先导哨与纯美股四维泡沫/抄底温度计。
- `GET /api/predictions/NVDA` 返回双向校准突破/回撤概率、样本外记分卡与 15 日时空周期推演。
- `GET /api/scoring/evaluate/NVDA` 返回投资价值、交易时机和风险评分，以及所用数据的状态。
- `GET /api/research/NVDA` 返回个股简报、引用证据和可能使结论失效的条件。

</details>

<a id="data-sources"></a>

## 数据与配置

- **行情与财务。** 项目按市场和数据类型选用 Yahoo Finance、腾讯行情、纳斯达克、芝加哥期权交易所等来源。美国上市公司财报可以从美国证券交易委员会的公开披露补充。美债收益率和隔夜融资利率来自美联储和纽约联储。
- **时效与缺失。** 报价附有来源、更新时间和状态，区分实时、延迟、收盘、过期和不可用。不同市场的财务指标、分钟线和期权覆盖范围不同；订单流透镜强制按三档披露主动买卖来源（加密免费 Binance 逐笔聚合 `TRUE` · 次级周期 `LTF_PROXY` · `OHLCV` 近似 `BAR_PROXY`）；多币种换算强制披露汇率来源（`LIVE` · `CACHED` · `STATIC_FALLBACK`）与历史即期假设（`SPOT_ASSUMED`）。阅读研报或历史测试前，先核对所用数据的日期和缺失项。
- **研报与通知。** 在「系统配置」中可以连接 DeepSeek、OpenAI、Anthropic 或兼容服务（支持分角色模型路由），也可以配置提醒推送。基础研报与每周复盘周报均可直接按规则确定性生成。外部模型解读需要相应服务的凭据。推送通道配置并启用后，触发的提醒与每周六归因周报可幂等发送到相应通道。
- **数据库与缓存。** 本地数据库默认位于 `backend/data/quantpilot.db`，Parquet 特征与预测快照默认落盘 `backend/data/r2_local/`。需要自定义参数时，将 `backend/.env.example` 复制为 `backend/.env`。仓库另附本地 [Docker Compose](docker-compose.yml) 与面向单台服务器的 [生产部署编排](docker-compose.prod.yml)。

[配置示例](backend/.env.example) · [云端部署](docs/DEPLOYMENT.md) · [容器配置](docker-compose.yml) · [生产编排](docker-compose.prod.yml) · [数据来源实现](backend/data_gateway/openbb_providers.py) · [开源致谢与净室声明](NOTICE)

<a id="risk-defense"></a>

## 账户与交易

默认模式允许只读同步和模拟交易，并阻止实盘委托。配置真实账户后，可以选择逐笔人工确认，或在显式解锁后按规则自动执行；**未完成 12 阶可信验证并取得人工签署（`APPROVED_LIVE`）的策略版本代码级硬禁止绑定或运行于 `LIVE` 真实资金账户**，紧急熔断（Kill-Switch）激活时自动重锁 `LIVE_AUTO`。系统在提交前依次串联硬风控（`RiskGuard`）、宏观与黑天鹅否决（`ai_veto`）以及 **18 条只能收紧、不能放宽的交易台法则闸门（`trade_laws`）**，三道闸门取最严者执行；外部 TradingView Pine Webhook 信号更是代码级硬锁定进入人工待复核队列（`PENDING_CONFIRM`），绝不自动盲打市价单。

| 账户连接 | 项目覆盖的市场 | 使用条件 |
| --- | --- | --- |
| 本地模拟账户 | 美股、港股、A 股、加密资产现货 | 无需外部账户 |
| 长桥证券 | 美股、港股、A 股 | 需要相应账户及授权，实际可交易范围取决于账户权限 |
| 盈透证券 | 美股、港股 | 需要运行并登录盈透的本地账户网关 |
| 欧易、币安 | 加密资产现货 | 可选模拟或测试环境，实盘需要交易权限 |

交易机器人可以先试运行，查看策略将生成哪些委托。运行中会评估财报临近、波动率异常及重要经济数据发布时间等因素，并记录减小仓位或拦截新委托的原因。

真实资金交易可能亏损。研报、概率推演、历史测试和模拟成交仅供研究。券商凭据与外部 Webhook 密钥由服务端 Fernet 加密保存，迁移需要保留数据库和对应的加密密钥。

[账户支持清单](backend/trading/brokers/registry.py) · [组合相关性与情景压测](backend/trading/portfolio_diagnostics.py) · [委托风险检查](backend/trading/risk_guard.py) · [18 条交易法则闸门](backend/trading/trade_laws.py) · [凭据保存方式](backend/trading/vault.py)

<a id="progress"></a>
<a id="roadmap"></a>

## 开发进度与演进路线

当前版本 **`v4.3.0`**（含 **PR #1–#35**）已完成量化策略有效性专项升级第三里程碑 **M3：「受控 RD-Agent 自动化策略研发闭环、AST 因果白名单沙箱与密封保留集隔离」**（100% MIT 净室实现，致谢详见 [NOTICE](NOTICE)），涵盖 **11 个前端页面路由**、**4 组服务端安全网关路由**、**18 个后端业务包 / 137 条 OpenAPI 路径（156 个 HTTP 操作）**、**458 项离线自动化测试**与 **32 张实测截图**，支持本地零配置即开即用、VPS 常驻进程与免费云原生（Vercel + Supabase + Upstash + Cloudflare R2 + GitHub Actions）混合部署：

| 模块领域 | 主要代码与页面入口 | 当前状态 | 运行前提与说明 |
| --- | --- | --- | --- |
| 受控 RD-Agent 自动研发与 AST 白名单沙箱 | [backend/strategy_lab/ast_sandbox.py](backend/strategy_lab/ast_sandbox.py) · [backend/strategy_lab/rd_loop.py](backend/strategy_lab/rd_loop.py) · [backend/worker.py](backend/worker.py) · `/strategy` | ✅ 已完成（`v4.3`） | 零 `exec/eval`/Docker 的纯 AST 白名单因果沙箱（强制 `[1, 120]` 正整数回溯窗口、禁止属性访问/导入/负偏移）；前 75% 开发集净化 WFO/CPCV 筛选 + 25% 密封保留集单次拆封额度锁（`holdout_budget ≤ 1`）；防门槛篡改（`400 THRESHOLD_TAMPERING_BLOCKED`）、只增 `rd_research_sessions`/`rd_hypotheses` 台账（`DELETE` 返 `405`）、AI 硬禁开启实盘、晨报第 9 节自动汇总与 `worker.py --mode rd-discover` |
| 无尘因果因子引擎与八大核心策略族比武 | [backend/strategy_lab/factors.py](backend/strategy_lab/factors.py) · [backend/strategy_lab/family_arena.py](backend/strategy_lab/family_arena.py) · [backend/backtest/strategies.py](backend/backtest/strategies.py) · `/strategy` | ✅ 已完成（`v4.2`） | 12 项净室 Kakushadze Alpha101 + Qlib `ts_*/cs_*` 时点算子（前缀截断 `0` 泄漏证明、`NEXT_OPEN` 可成交 `IC / RankIC / ICIR / HAC t-stat`、扣费多空净超额与截面面板检验）；统一 8 大优先策略家族（13 款策略）并经冻结 12 阶门槛诚实比武 |
| 12 阶可信策略验证中心、只增试验账本与实盘准入 | [backend/strategy_lab](backend/strategy_lab) · [backend/backtest/execution_model.py](backend/backtest/execution_model.py) · [backend/models/strategy_registry.py](backend/models/strategy_registry.py) · [backend/api/strategy_lab.py](backend/api/strategy_lab.py) · `/strategy` | ✅ 已完成（`v4.1–v4.3`） | 预冻结准入门槛 + 12 阶全链路验真（市场适用性隔离、零泄漏审计、`NEXT_OPEN` + A/港/美/加密真实税费/整手/涨跌停/停牌撮合、密封保留集防重复拆封锁、净化 WFO、2D 高原、牛熊震荡评估、`2x` 成本+`2%` ADV 压测、平稳块重采样、`DSR/PBO/CPCV`、影子盘 `≥14天+≥10笔` 门槛与人工签署 `APPROVED_LIVE`）；只增 `StrategyExperiment` 账本记录全部试错 |
| 独立多市场实时监控与统一即时推送 | [backend/services/realtime_monitor.py](backend/services/realtime_monitor.py) · [backend/sentinel/notify.py](backend/sentinel/notify.py) · [backend/models/monitor.py](backend/models/monitor.py) · [backend/api/monitor.py](backend/api/monitor.py) · `/signals?tab=alerts` · `/settings` | ✅ 已完成（`v4.0–v4.1`） | 独立进程 `worker.py --mode monitor`（`60s` 巡检与 `15m` 行情缓存 TTL 解耦，同步巡检已验证 `StrategyVersion` 与漂移守护）；`SignalEvent` `episode` 级 `L1/L2/L3` 生命周期 + 正式/研究候选分层；`NotificationDelivery` 提交前落盘 Outbox 统一覆盖 **Resend/SMTP、PushPlus、Telegram、Bark、Discord、Webhook**，记录确认至提交 `≤60s` SLA |
| 自动化每日投研日报与真实邮件投递 | [backend/decision/daily_report.py](backend/decision/daily_report.py) · [backend/sentinel/email_providers.py](backend/sentinel/email_providers.py) · [backend/services/market_calendar.py](backend/services/market_calendar.py) · [backend/services/report_delivery.py](backend/services/report_delivery.py) · `/signals?tab=brief` · `/settings` | ✅ 已完成（`v3.9–v4.3`） | **Resend + SMTP 双通道真实投递**（未配置诚实标 `NOT_CONFIGURED`，绝不伪装成功）；`exchange_calendars` 多市场休市日历；十节结构化中文晨报（含 **6 维策略治理与 RD-Agent 自动研发专章**）+ 640px 手机 HTML 邮件 |
| 跨市场行情、SSE 流与机构数据源 | [backend/data_gateway](backend/data_gateway) · [backend/api/market.py](backend/api/market.py) · `/` · `/settings` | ✅ 已完成（`v3.2–v4.1`） | 联网即用（Yahoo、腾讯、CBOE、Nasdaq、SEC EDGAR、美联储 H.15）；内置 `is_closed` K 线闭合标识、4 层熔断韧性、复权漂移守护与有界 SSE 实时行情流 |
| 5Y 校准预测、订单流消融与 Parquet 湖 | [backend/ml](backend/ml) · [backend/storage/parquet_lake.py](backend/storage/parquet_lake.py) · `/predictions` | ✅ 已完成（`v3.5–v4.1`） | `PyArrow + DuckDB` 列式湖、24 维严格跨时区因果特征、`NEXT_OPEN` 三重屏障时序独立 Platt 校准 LightGBM、11 日隔离带 OOS 记分卡、`24F vs 28F` 订单流消融门槛、`BTC` 7×24 自然日推演与 `<50ms` 现价重锚定 |
| 静态筹码 S/R 锚定与四维市场温度计 | [backend/services/sr_anchor.py](backend/services/sr_anchor.py) · [backend/services/market_temperature.py](backend/services/market_temperature.py) · `/` · `/stock/[symbol]` | ✅ 已完成（`v3.5–v4.1`） | 当日静态锁定 `S1/S2/R1/R2`（筹码峰 POC / 缺口结构 / ATR，盘中零漂移 + 五态顶底互换 + 净 Delta 突破确认）；`NQ=F/ES=F` 期货先导哨与纯美股零跨资产污染四维温度计 |
| 订单流透镜（CVD / Delta Pulse / 波段剖面） | [backend/orderflow](backend/orderflow) · [backend/api/orderflow.py](backend/api/orderflow.py) · `/stock/[symbol]` | ✅ 已完成（`v3.6`） | 三档来源诚实披露（加密免费 Binance 逐笔聚合 `TRUE` → `LTF_PROXY` → `BAR_PROXY`）；时段重置 CVD 与经典/吸收背离、Delta Z-Score 热力 K 线/高潮/腿内吸收、右侧活跃波段 `POC / dPOC` 净 Delta 剖面 |
| 缠论 Pro 与 Pine v6 双向告警闭环 | [backend/trend](backend/trend) · [backend/services/pine_export.py](backend/services/pine_export.py) · [backend/services/tv_webhook.py](backend/services/tv_webhook.py) · `/trend` · `/signals` | ✅ 已完成（`v3.6–v4.1`） | 净室 MIT 缠论 Pro（三档预设、0–100 质量分、预判监控表、零未来回放）+ Pine v6 双向脚本导出 + `hmac.compare_digest` 验签 Webhook 接收、跨市场代码归一与三闸强制人工确认联审 |
| 跨标的组合相关性压测与对冲诊断 | [backend/trading/portfolio_diagnostics.py](backend/trading/portfolio_diagnostics.py) · [frontend/src/mastra/portfolio.ts](frontend/src/mastra/portfolio.ts) · `/trading` | ✅ 已完成（`v3.8`） | `Ledoit-Wolf` 60D 收缩相关性矩阵、有效独立押注 `Neff`、四大极端情景在 `CNY / USD / HKD` 下的零残差冲击拆解、`skfolio HRP / Min-CVaR` 调仓差额、镜像 ETF 互斥对冲候选与可选 Mastra 组合顾问 |
| 交易台 18 条法则、Brier 校准与每周归因周报 | [backend/trading/trade_laws.py](backend/trading/trade_laws.py) · [backend/decision/weekly_digest.py](backend/decision/weekly_digest.py) · `/signals` | ✅ 已完成（`v3.6–v4.1`） | Post-LLM 只能收紧的 18 条确定性法则、T1-先于-止损结算与隔离演练脏数据的 4 档 Brier 向下校准；每周六 `09:00 BJT` 自动汇总五维归因周报并经 `AlertLedger` 多渠道幂等推送 |
| 实测三维评分与证据链研报 | [backend/scoring](backend/scoring) · [backend/research](backend/research) · `/research` · `/screener` | ✅ 已完成（`v2.0–v3.6`） | `ta` 扩展量价指标、`measured_v2` 评分、10 维证据简报与反方压力测试免配置可用；Mastra 支持分角色 `LLM_MODEL_*` 路由、Zod 结构化裁判与 Token 成本表 |
| 机构级策略回测、底仓停泊与高原压测 | [backend/backtest](backend/backtest) · `/strategy` · `/trading` | ✅ 已完成（`v2.2–v4.3`） | `QQQ/SPY` SMA200 底仓停泊 + Top-K 卫星轮动（对称换手扣费）、覆盖全部 13 款策略与 AST 沙箱候选的 `NEXT_OPEN` 真实成本回测、样本内盲选 2D 参数高原热力图、Politis-Romano 块重采样 + Monte Carlo、`QuantStats` + HAC `t-stat`、`skfolio` CPCV/四维配仓及软归档零删库影子盘 |
| 多币种净值、双主题终端与分布式租约运维 | [backend/services/fx_rates.py](backend/services/fx_rates.py) · [frontend/src/lib/preferences.tsx](frontend/src/lib/preferences.tsx) · [backend/sentinel/lease_lock.py](backend/sentinel/lease_lock.py) | ✅ 已完成（`v3.4a–v4.0`） | 默认 **`CNY`（`¥`）** 零残差汇率损益剥离、Glacier Light / Glacier Dark 双主题、`⌘+Shift+H` 金额隐私遮罩、Better Auth 网关与 `worker.py` 分布式租约互斥锁 |

<details>
<summary>查看已完成阶段记录（Phase 0 → v4.3）</summary>

1. **基础修复与多市场引擎统一（Phase 0–2 · PR #1–#2）**：恢复前后端构建与自动检查流水线，确立缺失数据显式标注原则；打通美股、港股、A 股与加密现货行情网关，上线 `measured_v2` 三维实测评分与确定性证据链研报。
2. **个人投资工作台与缠论趋势终端（Phase 3 · PR #3–#4）**：建成跨市场投资工作台、实时快讯影响分析、个股研究页，以及支持缠论自动画线、多周期共振与零未来函数历史回放的 `/trend` 工作台。
3. **多券商连接、策略验证与生产级风控加固（Trading Phase A–C · PR #5–#9）**：接入 5 类模拟/实盘账户与 Fernet 凭据金库，完成跨市场 `Decimal` 量化器、A 股 T+1 校验、分级回撤减速、可组合保护锁、未结委托对账、Walk-Forward 检验、零资金影子盘、自主机器人与 FIFO 成交复盘。
4. **Glacier Glass 界面体系与零 Key 机构数据源（v3.1–v3.2 · PR #10–#12）**：升级浅色冰川玻璃设计系统（支持通透/高清晰双模式切换）与统一交互动效；补充 CBOE、Nasdaq、SEC EDGAR、美联储 H.15 等零 Key 机构数据源、4 层韧性控制、价格/均线穿越提醒与命名自选分组。
5. **宏观体制风控、期权主力墙与信号战绩账本（v3.3 · PR #13–#17）**：新增 VIX 期限结构状态机、跨市场流动性监测、单标暴跌熔断与 3 日冷却、镜像 ETF 持仓互斥、拆合股自愈守护、美股期权主力墙、美国重要宏观数据窗口提示与零未来函数信号记账本。
6. **免费云原生、安全网关与多智能体基座（v3.4a · PR #18–#19）**：新增 Drizzle + Supabase PostgreSQL 模式、Better Auth 登录与公开只读/管理员隔离网关（`/api/qp/*` + `service_auth.py`）、Mastra 多角色分析、Upstash Redis、Cloudflare R2、幂等告警分发（`AlertLedger`）、只读容器自愈与 CI 密钥扫描门禁。
7. **开源量化科学栈替换与 5Y AI 预测雷达（v3.5 · PR #20–#21）**：引入 `pyarrow`、`duckdb`、`ta`、`quantstats`、`skfolio`、`lightgbm`、`scikit-learn`、`scipy` 替换底层手写数值轮子；上线 R2/本地 `float32` Parquet 湖、5 年长面板三重屏障校准 LightGBM 与 15 日 KNN/FFT 时空周期推演（`/predictions`）、当日静态 `S1/S2/R1/R2` 筹码锚定机以及 `NQ=F/ES=F` 股指期货先导四维温度计。
8. **交易台纪律 × 净室缠论 Pro × 订单流透镜（v3.6 · PR #22–#24）**：上线 18 条 Post-LLM 只能收紧的确定性交易法则闸门、Brier 概率向下校准、MIT TradingView Pine v6 导出、净室缠论 Pro（`practical / strict / loose` 预设、0–100 质量分、预判监控表）以及三档来源诚实披露的订单流透镜（CVD / Delta Pulse / 右侧波段 `POC/dPOC` 剖面）。
9. **底仓停泊、参数高原压测、CNY 多币种归因与极夜深色终端（v3.7 · PR #25–#27）**：上线 `QQQ/SPY` SMA200 动态底仓停泊 + Top-K 卫星轮动、2D 参数稳健性高原防过拟合热力图与向量化 Monte Carlo 路径压测、默认 **`CNY`（`¥`）** 零残差多币种归因、`24F vs 28F` 样本外消融记分卡、Glacier Dark 主题、`⌘+Shift+H` 金额隐私遮罩、SSE 实时流与分布式 Worker 租约锁。
10. **组合相关性压测 × Pine v6 双向闭环 × 每周复盘归因周报（v3.8 · PR #28–#30）**：上线跨标的组合风险雷达（[portfolio_diagnostics.py](backend/trading/portfolio_diagnostics.py)）、双向 MIT TradingView Pine v6 安全 Webhook 桥（[tv_webhook.py](backend/services/tv_webhook.py)）与每周五维复盘归因周报（[weekly_digest.py](backend/decision/weekly_digest.py)）。
11. **自动化多市场每日投研日报与真实邮件投递（v3.9 · PR #31）**：
    - 接入 `exchange_calendars` 多市场交易日历（[market_calendar.py](backend/services/market_calendar.py)），按北京时间切分日报日期，非交易日绝不重复包装旧行情，加密资产保持 7×24 监控。
    - 升级十节结构化中文投研日报（[daily_report.py](backend/decision/daily_report.py)）与 640px 手机友好内联 CSS HTML 模板（[report_email.py](backend/decision/report_email.py)），每条投资判断均标注来源、时间、依据、风险与失效条件，重点标的 0–5 个宁缺毋滥。
    - 实现 **Resend + SMTP 双通道真实投递**（[email_providers.py](backend/sentinel/email_providers.py)）、`DailyReportDelivery` 幂等审计台账、瞬态失败重试、卡死 `PENDING` 超时重领、失败补发、测试发送与 VPS 08:00 BJT 自动调度 + GitHub Actions 兜底。
12. **独立多市场实时监控、信号生命周期与统一即时推送（v4.0 · PR #32）**：
    - 拆出独立 `worker.py --mode monitor` 守护进程与 `docker-compose.prod.yml` `monitor` 服务（[realtime_monitor.py](backend/services/realtime_monitor.py)），按交易时段轮询且频率与行情缓存 TTL 完全解耦。
    - 建立统一 `SignalEvent` `episode` 级 `L1/L2/L3` 生命周期与 `NotificationDelivery` 提交前落盘 Outbox（[models/monitor.py](backend/models/monitor.py)、[sentinel/notify.py](backend/sentinel/notify.py)），覆盖 Email (Resend/SMTP)、PushPlus、Telegram、Bark、Discord 与 Webhook，完整携带交易计划载荷与 `≤60s` SLA 端到端延迟指标。
13. **不可绕过 12 阶可信策略验证、真实成本撮合与正式信号治理（v4.1 · PR #33）**：
    - 修复数据网关盘中未闭合 K 线固化、跨时区日线宏观前视、Platt 校准全集折叠、历史回放书签泄漏、同 K 收盘成交与重复扣费等历史因果偏差，统一因果指标库（[indicators.py](backend/strategy_lab/indicators.py)）与 `NEXT_OPEN` 跨市场真实成本撮合引擎（[execution_model.py](backend/backtest/execution_model.py)）。
    - 建成不可变 `StrategyVersion` 注册中心、只增 `StrategyExperiment` 研究试验账本（`DELETE` 返回 `405`）、**12 阶可信策略验证流水线**（[verifier.py](backend/strategy_lab/verifier.py)）、实盘机器人 `APPROVED_LIVE` 准入硬门禁、正式 `FORMAL` vs `RESEARCH_CANDIDATE` 信号分层、策略回撤漂移自动暂停（`PAUSED_DRIFT`）与晨报 6 维治理专章。
14. **无尘因果因子引擎与八大核心策略家族 12 阶实测（v4.2 · PR #34）**：
    - 建成 100% MIT 净室因果因子引擎（[factors.py](backend/strategy_lab/factors.py)）：实现 Qlib 风格因果时序与时点横截面算子及 12 项跨市场核心因子，内置前缀截断 `0` 泄漏证明与 `NEXT_OPEN` 可成交 `IC / RankIC / ICIR / HAC t-stat` 评估。
    - 统一全部 **8 大优先策略家族**（[strategies.py](backend/backtest/strategies.py)，共 13 款策略）至标准 `StrategySpec` 契约，并在 Stage 1 强制拦截跨市场错配；上线八大策略族 12 阶同台比武场（[family_arena.py](backend/strategy_lab/family_arena.py)）。
15. **受控 RD-Agent 自动化策略研发闭环与 AST 因果白名单沙箱（v4.3 · PR #35，当前版本）**：
    - 建成零 `exec/eval`/Docker 的纯 AST 白名单安全因果沙箱（[ast_sandbox.py](backend/strategy_lab/ast_sandbox.py)），阻断一切代码注入、属性越权与负向滞后未来偏移（窗口硬限正整数 `[1, 120]`），全部内置假设通过前缀截断 `0` 翻转与预热稳定性审计。
    - 建成受控 RD-Agent 研发闭环（[rd_loop.py](backend/strategy_lab/rd_loop.py)）：前 75% 开发集净化 WFO + CPCV PBO + 2x 摩擦筛选、单次 25% 密封保留集拆封额度锁（`holdout_budget ≤ 1`）、防门槛篡改（`400 THRESHOLD_TAMPERING_BLOCKED`）、只增 `rd_research_sessions`/`rd_hypotheses` 审计表（`DELETE` 返 `405`）、AI 硬禁开启实盘（`can_trade_live = False`）、晨报第 9 节自动汇报、`worker.py --mode rd-discover` 与 `/strategy`「RD-Agent 自动研发」交互审计面板。

</details>

**下一步量化策略有效性升级路线**（审计细节与阶段验收见 **[架构与演进路线图](docs/ROADMAP.md)**）：

- **里程碑 M4（`v4.4` 逐策略实盘授权绑定、部分成交 OMS 对账与链上现货风控）**：逐策略版本/账户/标的池/预算/有效期 `StrategyApproval` 授权契约、机器人 18 法则 + ADV 全量对齐、vn.py 风格部分成交对账，以及 `链 + 合约地址` 链上资产流动性/滑点/Gas/合约交易前风险检查。

<a id="testing"></a>

## 参与开发

提交改动前可在本地依次执行与自动检查一致的三项验证：

1. **密钥与本地路径扫描**：在仓库根目录运行 `python scripts/security_scan.py`。
2. **服务端离线测试**：在 `backend` 目录运行 `.venv/bin/python -m pytest`（Windows 使用 `.\.venv\Scripts\python.exe -m pytest`）。
3. **网页类型检查与构建**：在 `frontend` 目录依次运行 `npx tsc --noEmit` 和 `npm run build`。

反馈行情或信号问题时，请附上所在页面、标的代码、数据时间，以及实际看到的结果。这些信息有助于区分数据来源、计算和页面显示的问题。

[自动检查记录](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml) · [架构与演进路线图](docs/ROADMAP.md) · [对标项目与许可证说明](docs/ROADMAP.md#2-benchmark-comparison-matrix) · [开源致谢声明](NOTICE) · [界面设计说明](docs/UI_UX_DESIGN_SPEC.md) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues)

本项目采用 [MIT 许可证](LICENSE)。
