<p align="center">
  <img src="frontend/public/images/quantpilot-logo-mark.png" width="72" alt="QuantPilot AI 标志">
</p>

<h1 align="center">QuantPilot AI</h1>

<p align="center"><strong>多市场投资研究、策略验证与交易复盘</strong></p>
<p align="center">
  <a href="#features">功能与界面</a> ·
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

在**投资工作台**切换美股、港股和 A 股，查看市场开闭盘时间、行业涨跌、自选分组和模拟持仓。跨资产视图补充了美债收益率、黄金和市场波动率，方便把个股变化放回当天的市场环境中理解。

**选股雷达**在内置美股股票池内，按投资价值、交易时机、风险和市盈率筛选。打开个股页可以检查行情时间、财务指标和各项评分的依据。对有期权数据的美国股票和交易所交易基金，还可以查看交易集中的行权价，以及由近期合约价格估算的波动区间。

[个股详情](docs/screenshots/03-stock-detail.png) · [美股期权分析](docs/screenshots/15-us-options-wall.png) · [宏观风险监控](docs/screenshots/14-regime-risk-monitor.png)

### 阅读研报，跟踪判断有没有兑现

**AI 研报**列出已知事实、根据数据得出的判断，以及哪些变化会使判断失效。每条带编号的引用都可以回到相应证据。「反方压力测试」列出值得质疑的假设和未来可能出现的风险情景。接入语言模型后，还可在原有证据上补充解读。

**K 线趋势**按缠论标注分型、笔、线段和中枢，可对照不同周期的走势，也可回到某个历史时点，检查当时已经形成的结构。**信号中心**用于生成投研日报、设置目标价或均线提醒。提醒触发后，系统会随交易日结束补记当天和随后第 3、第 5 个交易日的价格表现，上涨机会和下跌风险分别统计。

<details>
<summary>查看趋势回放与研报界面</summary>

![K 线趋势工作台，展示价格走势、缠论标注与多周期分析](docs/screenshots/02-trend-chanlun.png)

![个股研报列出事实、推断和引用证据，右上角可进入反方压力测试](docs/screenshots/04-research-premortem.png)

</details>

### 检验策略，回顾成交

**策略实验室**内置均线交叉、超跌反弹、价格突破、多项指标评分和缠论等策略。单个标的可以查看收益、最大回撤和逐笔交易。滚动检验会按时间切分历史数据，在较早区间和随后的独立区间分别运行同一组参数，比较收益和回撤。也可以用同一规则比较多个标的，根据它们的波动与相关性估算组合权重。

**自动交易**提供本地模拟、委托审批和成交记录。策略可以先用新收盘的行情做模拟，观察离开历史测试区间后的表现。复盘时，同一账户与标的的买卖成交按先买先卖配对，便于查看扣费后的盈亏、持有时间、成交价与参考价的差额，以及退出原因。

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
| 网页 | Next.js 15、React 19、TypeScript、Tailwind CSS | 页面与交互、样式，以及浏览器与服务端之间的数据传递 |
| 图表 | TradingView Lightweight Charts、Recharts | 绘制行情与成交量、缠论标注、组合净值和策略表现 |
| 服务端 | Python、FastAPI、Uvicorn、Pydantic | 提供行情、研报、策略和交易接口，读取并校验配置 |
| 计算与调度 | pandas、NumPy、APScheduler | 处理价格序列、计算指标与组合权重，定期检查行情、提醒和订单 |
| 存储与缓存 | SQLAlchemy、SQLite、PostgreSQL、Redis | 默认使用 SQLite 文件和内存缓存，可切换到独立数据库与缓存服务 |

<a id="closed-loop"></a>

网页向服务端请求数据，评分、研报和策略模块共用行情与财报读取逻辑。委托另行经过账户权限和风险检查，再交给本地模拟账户或对应券商。

```mermaid
flowchart TD
    Web["浏览器中的工作台"] --> API["FastAPI 服务"]
    API --> Research["评分、研报与策略验证"]
    API --> Orders["委托与风险检查"]
    Research --> Data["行情与财报"]
    Orders --> Data
    Orders --> Paper["本地模拟账户"]
    Orders --> Broker["券商与交易所"]
```

开发时可从 [网页页面](frontend/src/app)、[服务端接口](backend/api)、[数据来源](backend/data_gateway)、[策略验证](backend/backtest) 或 [交易与复盘](backend/trading) 进入源码。完整依赖见 [网页依赖清单](frontend/package.json) 和 [服务端依赖清单](backend/requirements.txt)。

<details>
<summary>查看本地接口示例</summary>

运行服务端后，可在接口文档中试用这些查询。将 `NVDA` 换成其他支持的代码即可。

- `GET /api/market/quote/NVDA` 返回价格、币种、数据来源和更新时间。
- `GET /api/scoring/evaluate/NVDA` 返回投资价值、交易时机和风险评分，以及所用数据的状态。
- `GET /api/research/NVDA` 返回个股简报、引用证据和可能使结论失效的条件。

</details>

<a id="data-sources"></a>

## 数据与配置

- **行情与财务。** 项目按市场和数据类型选用 Yahoo Finance、腾讯行情、纳斯达克、芝加哥期权交易所等来源。美国上市公司财报可以从美国证券交易委员会的公开披露补充。美债收益率和隔夜融资利率来自美联储和纽约联储。
- **时效与缺失。** 报价附有来源、更新时间和状态，区分实时、延迟、收盘、过期和不可用。不同市场的财务指标、分钟线和期权覆盖范围不同。阅读研报或历史测试前，先核对所用数据的日期和缺失项。
- **研报与通知。** 在「系统配置」中可以连接 DeepSeek、OpenAI、Anthropic 或兼容服务，也可以配置提醒推送。基础研报可直接按规则生成。外部模型解读需要相应服务的凭据。推送通道配置并启用后，触发的提醒可发送到相应通道。
- **数据库与缓存。** 本地数据库默认位于 `backend/data/quantpilot.db`。需要自定义参数时，将 `backend/.env.example` 复制为 `backend/.env`。`DATABASE_URL` 指定数据库，`USE_REDIS` 与 `REDIS_URL` 控制独立缓存。仓库另附 Docker Compose 示例，包含网页、服务端、PostgreSQL（TimescaleDB 镜像）与 Redis。

[配置示例](backend/.env.example) · [容器配置](docker-compose.yml) · [数据来源实现](backend/data_gateway/openbb_providers.py)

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

真实资金交易可能亏损。研报、历史测试和模拟成交仅供研究。券商凭据由服务端加密保存，迁移需要保留数据库和对应的加密密钥。

[账户支持清单](backend/trading/brokers/registry.py) · [委托风险检查](backend/trading/risk_guard.py) · [凭据保存方式](backend/trading/vault.py)

<a id="testing"></a>

## 参与开发

服务端测试在 `backend` 目录运行。macOS 和 Linux 使用 `.venv/bin/python -m pytest`，Windows 使用 `.\.venv\Scripts\python.exe -m pytest`。网页端在 `frontend` 目录依次运行 `npx tsc --noEmit` 和 `npm run build`，检查类型并构建网页。

反馈行情或信号问题时，请附上所在页面、标的代码、数据时间，以及实际看到的结果。这些信息有助于区分数据来源、计算和页面显示的问题。

[自动检查记录](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues) · [界面设计说明](docs/UI_UX_DESIGN_SPEC.md)

<a id="roadmap"></a>

<details>
<summary>查看后续规划（完整架构与路线图见 docs/ROADMAP.md）</summary>

完整免费云原生架构图（7 张 Mermaid 示意图）、资源配额与红队推演详见 **[架构与演进路线图](docs/ROADMAP.md)**。

- **3.4**　免费云基座激活（Supabase PG + Drizzle + Better Auth + Mastra + Upstash + R2 + Resend + Vercel/Actions 部署已纳入基础框架）、行情与订单变动推送、夜间主题、隐藏账户金额。
- **3.5**　LightGBM 5Y 预测雷达（R2 Parquet 湖 + 15 日周期推演与实盘计分板）、统一折算多币种账户，分别呈现资产收益与汇率影响，生成组合报告。
- **3.6**　检验参数变化、交易顺序和评分指标对策略表现的影响。
- **4.0**　开放只读研究接口，支持跨标的 Mastra 投研、分批执行订单和生成周报。

以上为项目规划，具体进展以合入主分支的实现为准。

</details>

本项目采用 [MIT 许可证](LICENSE)。
