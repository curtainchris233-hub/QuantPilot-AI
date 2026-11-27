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

在**投资工作台**切换美股、港股和 A 股，查看市场开闭盘时间、行业涨跌、自选分组和模拟持仓。右侧风控栏集成 `NQ=F / ES=F` 股指期货先导哨与纯美股四维泡沫/抄底温度计（剔除加密、商品与反向 ETF 跨资产干扰），跨资产视图补充美债收益率、黄金和市场波动率。

**选股雷达**在内置股票池内按投资价值、交易时机、风险和市盈率筛选。打开**个股详情**除查看财务指标、三维评分依据与美股期权主力墙外，还可对照当日静态锁定的 `S1/S2/R1/R2` 筹码支撑阻力（盘中不随现价漂移，自动识别破位后的顶底互换）与 15 日时空推演走廊。

[个股详情](docs/screenshots/03-stock-detail.png) · [AI 5Y 预测雷达](docs/screenshots/17-ai-predictions-5y-radar.png) · [静态 S/R 与四维温度计](docs/screenshots/18-sr-anchors-thermometer.png) · [美股期权分析](docs/screenshots/15-us-options-wall.png) · [宏观风险监控](docs/screenshots/14-regime-risk-monitor.png)

### 概率推演、证据链研报与趋势回放

**AI 预测**基于 5 年长面板 24 维因果特征、`NEXT_OPEN` 三重屏障打标与 Platt 概率校准 LightGBM，提供 10 日突破/回撤条件概率、带 11 日隔离带的样本外 `ROC-AUC / Brier` 真实记分卡，以及融合 `KNN-5` 历史相似形态与零漂移 `FFT` 的 15 日时空推演走廊（美/港/A 股跳过周末，加密现货启用 7×24 连续自然日轴，支持毫秒级现价重锚定）。

**AI 研报**列出已知事实、量化判断与证伪条件，每条带编号的引用均可溯源至原始证据，并支持「反方压力测试」。**K 线趋势**按缠论标注分型、笔、线段和中枢，支持多周期共振与零未来函数历史回放。**信号中心**生成投研日报、管理价格/均线穿越提醒，并在收盘后按 `EOD / T+3 / T+5` 独立核算多头胜率与防守有效率。

<details>
<summary>查看趋势回放与研报界面</summary>

![K 线趋势工作台，展示价格走势、缠论标注与多周期分析](docs/screenshots/02-trend-chanlun.png)

![个股研报列出事实、推断和引用证据，右上角可进入反方压力测试](docs/screenshots/04-research-premortem.png)

</details>

### 检验策略，回顾成交

**策略实验室**内置均线交叉、超跌反弹、价格突破、多项指标评分和缠论等策略。单标回测通过 `QuantStats` 与 `SciPy` 输出 95% VaR/CVaR、剥离指数 Beta 后的信息比率（IR）、概率夏普比（PSR）、`t-stat` 显著性与 `Year × Month` 月度收益热力矩阵；滚动检验切分样本内与样本外窗口防止过拟合；多标的扫描集成 `skfolio`（Ledoit-Wolf 收缩协方差），同时给出风险平价（Risk Parity）、层次风险平价（HRP）、最小方差与最小 95% CVaR 配仓权重。

**自动交易**提供本地模拟、委托审批和成交记录。策略可先部署至零资金影子盘观察前向表现；成交复盘按先买先卖（FIFO）配对核算净盈亏、滑点与退出归因。

<details>
<summary>查看策略验证与成交复盘界面</summary>

![策略实验室，可切换单个标的历史测试、分段验证和多标的比较](docs/screenshots/05-strategy-lab.png)

![成交复盘，可查看成交配对、收益和退出原因](docs/screenshots/08-trading-journal.png)

</details>

<a id="glacier-ux-motion"></a>

工作台采用浅色「冰川玻璃」界面，在导航栏可以切换到对比更清晰的显示模式。[查看全部界面截图](docs/screenshots)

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

- `GET /api/market/quote/NVDA` 返回价格、币种、数据来源和更新时间。
- `GET /api/market/sr-anchors/NVDA` 返回当日静态锁定的 `S1/S2/R1/R2` 筹码支撑阻力与五态顶底互换状态。
- `GET /api/market/temperature` 返回 `NQ=F / ES=F` 期货先导哨与纯美股四维泡沫/抄底温度计。
- `GET /api/predictions/NVDA` 返回双向校准突破/回撤概率、样本外记分卡与 15 日时空周期推演。
- `GET /api/scoring/evaluate/NVDA` 返回投资价值、交易时机和风险评分，以及所用数据的状态。
- `GET /api/research/NVDA` 返回个股简报、引用证据和可能使结论失效的条件。

</details>

<a id="data-sources"></a>

## 数据与配置

- **行情与财务。** 项目按市场和数据类型选用 Yahoo Finance、腾讯行情、纳斯达克、芝加哥期权交易所等来源。美国上市公司财报可以从美国证券交易委员会的公开披露补充。美债收益率和隔夜融资利率来自美联储和纽约联储。
- **时效与缺失。** 报价附有来源、更新时间和状态，区分实时、延迟、收盘、过期和不可用。不同市场的财务指标、分钟线和期权覆盖范围不同。阅读研报或历史测试前，先核对所用数据的日期和缺失项。
- **研报与通知。** 在「系统配置」中可以连接 DeepSeek、OpenAI、Anthropic 或兼容服务，也可以配置提醒推送。基础研报可直接按规则生成。外部模型解读需要相应服务的凭据。推送通道配置并启用后，触发的提醒可发送到相应通道。
- **数据库与缓存。** 本地数据库默认位于 `backend/data/quantpilot.db`，Parquet 特征与预测快照默认落盘 `backend/data/r2_local/`。需要自定义参数时，将 `backend/.env.example` 复制为 `backend/.env`。仓库另附本地 [Docker Compose](docker-compose.yml) 与面向单台服务器的 [生产部署编排](docker-compose.prod.yml)。

[配置示例](backend/.env.example) · [云端部署](docs/DEPLOYMENT.md) · [容器配置](docker-compose.yml) · [生产编排](docker-compose.prod.yml) · [数据来源实现](backend/data_gateway/openbb_providers.py)

<a id="risk-defense"></a>

## 账户与交易

默认模式允许只读同步和模拟交易，并阻止实盘委托。配置真实账户后，可以选择逐笔人工确认，或在显式解锁后按规则自动执行。系统在提交前检查账户权限、单笔风险、持仓占比和账户回撤，触发限制时会记录原因。

| 账户连接 | 项目覆盖的市场 | 使用条件 |
| --- | --- | --- |
| 本地模拟账户 | 美股、港股、A 股、加密资产现货 | 无需外部账户 |
| 长桥证券 | 美股、港股、A 股 | 需要相应账户及授权，实际可交易范围取决于账户权限 |
| 盈透证券 | 美股、港股 | 需要运行并登录盈透的本地账户网关 |
| 欧易、币安 | 加密资产现货 | 可选模拟或测试环境，实盘需要交易权限 |

交易机器人可以先试运行，查看策略将生成哪些委托。运行中会评估财报临近、波动率异常及重要经济数据发布时间等因素，并记录减小仓位或拦截新委托的原因。

真实资金交易可能亏损。研报、概率推演、历史测试和模拟成交仅供研究。券商凭据由服务端加密保存，迁移需要保留数据库和对应的加密密钥。

[账户支持清单](backend/trading/brokers/registry.py) · [委托风险检查](backend/trading/risk_guard.py) · [凭据保存方式](backend/trading/vault.py)

<a id="progress"></a>
<a id="roadmap"></a>

## 开发进度与演进路线

当前版本 **`v3.5.0`**（已合入 **PR #1–#20**）已完成开源系统化交易科学栈融合（对标 `awesome-systematic-trading` 与 `us-market-radar`），涵盖 **11 个前端页面路由**、**3 组服务端安全网关路由**、**16 个后端业务包 / 87 条 OpenAPI 路径（103 个 HTTP 操作）**与 **391 项离线自动化测试**，支持本地零配置即开即用与免费云原生（Vercel + Supabase + Upstash + Cloudflare R2 + GitHub Actions）双模部署：

| 模块领域 | 主要代码与页面入口 | 当前状态 | 运行前提与说明 |
| --- | --- | --- | --- |
| 跨市场行情与机构数据源 | [backend/data_gateway](backend/data_gateway) · `/` · `/settings` | ✅ 已完成（`v3.2–v3.3`） | 联网即用（Yahoo、腾讯、CBOE、Nasdaq、SEC EDGAR、美联储 H.15）；内置 4 层并发/熔断韧性与 `±40%` 拆合股异常守护 |
| 5Y 校准预测、15D 时空推演与 Parquet 湖 | [backend/ml](backend/ml) · [backend/storage/parquet_lake.py](backend/storage/parquet_lake.py) · `/predictions` | ✅ 已完成（`v3.5`） | `PyArrow + DuckDB` 列式湖、24 维因果特征、`NEXT_OPEN` 三重屏障 Platt 校准 LightGBM、11 日隔离带 OOS 记分卡、`BTC` 7×24 自然日推演与 `<50ms` 现价重锚定 |
| 静态筹码 S/R 锚定与四维市场温度计 | [backend/services/sr_anchor.py](backend/services/sr_anchor.py) · [backend/services/market_temperature.py](backend/services/market_temperature.py) · `/` · `/stock/[symbol]` | ✅ 已完成（`v3.5`） | 当日静态锁定 `S1/S2/R1/R2`（筹码峰 POC / 缺口结构 / ATR，盘中零漂移 + 五态顶底互换）；`NQ=F/ES=F` 期货先导哨与纯美股零跨资产污染四维温度计 |
| 实测三维评分与证据链研报 | [backend/scoring](backend/scoring) · [backend/research](backend/research) · `/research` · `/screener` | ✅ 已完成（`v2.0–v3.5`） | 集成 `ta` 扩展量价指标，`measured_v2` 评分、10 维证据简报与反方压力测试免配置可用；外部语言模型解读按需配置凭据 |
| 缠论 K 线趋势与多周期回放 | [backend/trend](backend/trend) · `/trend` | ✅ 已完成（`v2.1–v3.1`） | 本地免配置可用；支持分型/笔/线段/中枢/`1B–3S` 标注、周/日/60m 共振、零未来函数回放与差量提醒（`v3.6` 将补充参数预设、严格笔、信号质量分与预判表） |
| 宏观体制风控、期权墙与记账本 | [backend/services/market_regime.py](backend/services/market_regime.py) · `/stock/[symbol]` · `/signals` | ✅ 已完成（`v3.3`） | VIX 期限状态机、跨市场流动性三因子、单标 ATR 暴跌冷却、美股期权主力墙与预期波动带、信号 `EOD/T+3/T+5` 独立记账本 |
| 机构级策略实验室与影子盘 | [backend/backtest](backend/backtest) · `/strategy` · `/trading` | ✅ 已完成（`v2.2–v3.5`） | 集成 `QuantStats`（Alpha/Beta/IR/PSR/Omega/月度收益矩阵）与 `skfolio`（Risk Parity / HRP / Min-Variance / Min-CVaR）及零资金影子盘 |
| 多券商执行、硬风控与成交复盘 | [backend/trading](backend/trading) · `/trading` | ✅ 已完成（`v2.2–v3.3`） | `LocalPaper` 模拟盘免配置；长桥/盈透/欧易/币安需账户凭据；含跨市场手数/价差量化、分级回撤、镜像 ETF 互斥与 FIFO 复盘 |
| 云端安全网关、多智能体与告警基座 | [frontend/src/db](frontend/src/db) · [frontend/src/mastra](frontend/src/mastra) · [backend/security](backend/security) · `/login` | 🟢 基座已合入（`v3.4a`） | Drizzle/Supabase、Better Auth 与公开只读/管理员写隔离网关、Mastra 四角色投研、R2 归档、Upstash 限流、幂等告警与 `worker.py`（`sync / brief / train-ml`） |
| 对标吸收：交易台纪律 / 缠论 Pro / 订单流 | [规划文档](docs/ROADMAP.md#v36-plan) | 📋 规划中（`v3.6`） | MIT 项目重写吸收；GPL 项目仅借鉴理念、净室实现；订单流强制标注数据来源（真实逐笔 / K 线近似） |

<details>
<summary>查看已完成阶段记录（Phase 0 → v3.5）</summary>

1. **基础修复与多市场引擎统一（Phase 0–2 · PR #1–#2）**：恢复前后端构建与自动检查流水线，确立缺失数据显式标注原则；打通美股、港股、A 股与加密现货行情网关，上线 `measured_v2` 三维实测评分与确定性证据链研报。
2. **个人投资工作台与缠论趋势终端（Phase 3 · PR #3–#4）**：建成跨市场投资工作台、实时快讯影响分析、个股研究页，以及支持缠论自动画线、多周期共振与零未来函数历史回放的 `/trend` 工作台。
3. **多券商连接、策略验证与生产级风控加固（Trading Phase A–C · PR #5–#9）**：接入 5 类模拟/实盘账户与 Fernet 凭据金库，完成跨市场 `Decimal` 量化器、A 股 T+1 校验、分级回撤减速、可组合保护锁、未结委托对账、Walk-Forward 检验、零资金影子盘、自主机器人与 FIFO 成交复盘。
4. **Glacier Glass 界面体系与零 Key 机构数据源（v3.1–v3.2 · PR #10–#12）**：升级浅色冰川玻璃设计系统（支持通透/高清晰双模式切换）与统一交互动效；补充 CBOE、Nasdaq、SEC EDGAR、美联储 H.15 等零 Key 机构数据源、4 层韧性控制、价格/均线穿越提醒与命名自选分组。
5. **宏观体制风控、期权主力墙与信号战绩账本（v3.3 · PR #13–#17）**：新增 VIX 期限结构状态机、跨市场流动性监测、单标暴跌熔断与 3 日冷却、镜像 ETF 持仓互斥、拆合股自愈守护、美股期权主力墙、美国重要宏观数据窗口提示与零未来函数信号记账本。
6. **免费云原生、安全网关与多智能体基座（v3.4a · PR #18–#19）**：新增 Drizzle + Supabase PostgreSQL 模式、Better Auth 登录与公开只读/管理员隔离网关（`/api/qp/*` + `service_auth.py`）、Mastra 多角色分析、Upstash Redis、Cloudflare R2、幂等告警分发（`AlertLedger`）、只读容器自愈与 CI 密钥扫描门禁。
7. **开源量化科学栈替换与 5Y AI 预测雷达（v3.5 · PR #20，当前版本）**：引入 `pyarrow`、`duckdb`、`ta`、`quantstats`、`skfolio`、`lightgbm`、`scikit-learn`、`scipy` 替换底层手写数值轮子；上线 R2/本地 `float32` Parquet 湖、5 年长面板三重屏障校准 LightGBM 与 15 日 KNN/FFT 时空周期推演（`/predictions`）、当日静态 `S1/S2/R1/R2` 筹码锚定机以及 `NQ=F/ES=F` 股指期货先导四维温度计，通过全套 391 项后端测试、前端构建与零密钥扫描门禁。

</details>

**下一步开发计划**（成熟 GitHub 项目对标矩阵、许可证边界与架构图见 **[架构与演进路线图](docs/ROADMAP.md)**）：

- **`v3.6`（交易台纪律 × 缠论 Pro × 订单流透镜）** —— 拆分为 3 个独立 PR 依次落地：
  - **A. 交易法则闸门**：在现有硬风控与 AI 否决之后，再叠加一层只能收紧、不能放宽的确定性法则检查（扣除成本后的期望值、公允价值、¼ Kelly 仓位封顶、不追价偏离 `> 1 ATR`、止损外再跳空 `2 ATR` 压测、信号与委员会方向一致、策略边际衰减、大模型记忆污染）；信号账本增加 Brier 计分与校准表，AI 裁判改为结构化输出，支持角色级模型路由与一键导出 TradingView Pine v6 脚本。
  - **B. 缠论 Pro（净室实现）**：新增参数预设（默认保持 `practical` 零破坏，可选 `strict` 五根合并 K 严格笔与 `loose` 分钟级预设）、趋势背驰与盘整背驰分离、0–100 信号质量分与信号级参考止损、`B1/B3/S1/S3` 实时预判表与临近触发告警、全链路不变量自检（并引入 `waditu/czsc` 对照金样例测试）。
  - **C. 订单流透镜**：新增时段锚定 CVD（经典背离与吸收背离）、Delta Pulse（z-score 强度梯度、极端推动与腿内吸收标记）与右侧锚定 Leg Delta Profile（POC / dPOC）。加密货币默认接入交易所公开逐笔成交（真实买卖方向，免 key），股票用低周期/K 线近似并在接口与界面中强制标注数据来源与保真度。
- **`v3.7`（底仓停泊、稳健压测与多币种归因）**：新增「`QQQ/SPY` SMA200 动态底仓停泊 + 个股卫星轮动」双轨策略模板、2D 参数稳健性高原热力图、Monte Carlo 交易顺序/滑点压测、`USD / HKD / CNY / USDT` 统一净值与汇率损益剥离报表，以及订单流特征接入 ML 的消融实验。
- **`v4.0`（重型连接器、开放 MCP 与自动化）**：基于 [requirements-extra.txt](backend/requirements-extra.txt) 按需启用 `CcxtBrokerAdapter`（100+ 加密所）与 `AkShareProvider`（A 股资金流），开放限流只读 MCP Tools / 研究 API、Pine 告警双向联动、跨标的 Mastra 组合工作流、TWAP 分批拆单与每周自动化复盘周报推送。
- **运维线 `v3.4b`（与功能版本并行，随时可做）**：Supabase 云端建表联调、分布式 Worker 租约互斥锁（防本地与 GitHub Actions 双跑重复推送）、轻量 SSE 实时报价流、Glacier Dark 夜间低眩光主题、`⌘+Shift+H` 账户金额一键隐私遮罩（`****`）与可安装移动端 PWA。

<a id="testing"></a>

## 参与开发

提交改动前可在本地依次执行与自动检查一致的三项验证：

1. **密钥与本地路径扫描**：在仓库根目录运行 `python scripts/security_scan.py`。
2. **服务端离线测试**：在 `backend` 目录运行 `.venv/bin/python -m pytest`（Windows 使用 `.\.venv\Scripts\python.exe -m pytest`）。
3. **网页类型检查与构建**：在 `frontend` 目录依次运行 `npx tsc --noEmit` 和 `npm run build`。

反馈行情或信号问题时，请附上所在页面、标的代码、数据时间，以及实际看到的结果。这些信息有助于区分数据来源、计算和页面显示的问题。

[自动检查记录](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml) · [架构与演进路线图](docs/ROADMAP.md) · [对标项目与许可证说明](docs/ROADMAP.md#2-benchmark-comparison-matrix) · [界面设计说明](docs/UI_UX_DESIGN_SPEC.md) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues)

本项目采用 [MIT 许可证](LICENSE)。
