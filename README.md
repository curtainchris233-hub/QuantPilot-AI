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
| 网页与交互 | Next.js 15、React 19、TypeScript、Tailwind CSS、shadcn/ui | 页面与交互、样式，以及浏览器与服务端之间的数据传递与权限网关代理 |
| 图表可视化 | TradingView Lightweight Charts、Recharts | 绘制行情与成交量、缠论标注、组合净值和策略表现 |
| 认证与多智能体 | Better Auth、Drizzle ORM、Mastra（`@mastra/core`） | 可选登录会话与读写权限隔离，以及多角色（看多/看空/风控/综合）投研分析 |
| 服务端引擎 | Python 3.12、FastAPI、Uvicorn、Pydantic | 提供行情、评分、研报、策略、风控和交易接口，读取并校验配置 |
| 计算、调度与推送 | pandas、NumPy、APScheduler、Resend | 处理价格序列、计算指标与组合权重，执行定时行情同步、去重告警与邮件/通知分发 |
| 存储、缓存与归档 | SQLAlchemy、SQLite、PostgreSQL、Redis、Upstash、Cloudflare R2 | 默认使用本地 SQLite 文件、内存缓存和本地归档目录，可切换到云端数据库、缓存与对象存储 |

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

开发时可从 [网页页面](frontend/src/app)、[多智能体编排](frontend/src/mastra)、[服务端接口](backend/api)、[数据来源](backend/data_gateway)、[策略验证](backend/backtest)、[告警分发](backend/sentinel) 或 [交易与复盘](backend/trading) 进入源码。完整依赖见 [网页依赖清单](frontend/package.json) 和 [服务端依赖清单](backend/requirements.txt)。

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
- **数据库与缓存。** 本地数据库默认位于 `backend/data/quantpilot.db`。需要自定义参数时，将 `backend/.env.example` 复制为 `backend/.env`。`DATABASE_URL` 指定数据库，`USE_REDIS` 与 `REDIS_URL` 控制独立缓存。仓库另附本地 [Docker Compose](docker-compose.yml) 与面向单台服务器的 [生产部署编排](docker-compose.prod.yml)。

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

真实资金交易可能亏损。研报、历史测试和模拟成交仅供研究。券商凭据由服务端加密保存，迁移需要保留数据库和对应的加密密钥。

[账户支持清单](backend/trading/brokers/registry.py) · [委托风险检查](backend/trading/risk_guard.py) · [凭据保存方式](backend/trading/vault.py)

<a id="progress"></a>
<a id="roadmap"></a>

## 开发进度与演进路线

当前主分支已落地 **`v3.3.0` 完整本地工作台** 与 **`v3.4a` 免费云原生及多智能体代码基座**（涵盖 10 个前端页面路由与 3 组服务端代理路由、14 个后端业务包 / 82 条接口路径、382 项离线自动化测试及 CI 密钥与本地路径扫描）。下表按模块区分「本地零配置即用」「需配置凭据启用」与「后续待开发」三类状态：

| 模块领域 | 主要代码与页面入口 | 当前状态 | 运行前提与说明 |
| --- | --- | --- | --- |
| 跨市场行情与机构数据源 | [backend/data_gateway](backend/data_gateway) · `/` · `/settings` | ✅ 已完成（`v3.2–v3.3`） | 联网即用（Yahoo、腾讯、CBOE、Nasdaq、SEC EDGAR、美联储 H.15）；内置 4 层并发/熔断韧性与 `±40%` 拆合股异常守护 |
| 实测三维评分与证据链研报 | [backend/scoring](backend/scoring) · [backend/research](backend/research) · `/research` · `/screener` | ✅ 已完成（`v2.0–v3.3`） | `measured_v2` 评分、10 维证据简报与反方压力测试免配置可用；外部语言模型深度解读按需配置凭据 |
| 缠论 K 线趋势与多周期回放 | [backend/trend](backend/trend) · `/trend` | ✅ 已完成（`v2.1–v3.1`） | 本地免配置可用；支持分型/笔/线段/中枢/`1B–3S` 标注、周/日/60m 共振、零未来函数回放与差量结构提醒 |
| 宏观体制风控、期权墙与记账本 | [backend/services](backend/services) · `/stock/[symbol]` · `/signals` | ✅ 已完成（`v3.3`） | VIX 期限状态机、跨市场流动性三因子、单标 ATR 暴跌冷却、美股期权主力墙与预期波动带、信号 `EOD/T+3/T+5` 独立记账本 |
| 策略验证实验室与影子盘 | [backend/backtest](backend/backtest) · `/strategy` · `/trading` | ✅ 已完成（`v2.2–v3.0`） | 内置 6 套确定性策略、95% VaR/CVaR、Walk-Forward 分段验证、风险平价配仓与零资金影子盘淘汰记录 |
| 多券商执行、硬风控与成交复盘 | [backend/trading](backend/trading) · `/trading` | ✅ 已完成（`v2.2–v3.3`） | `LocalPaper` 模拟盘免配置；长桥/盈透/欧易/币安需账户凭据；含跨市场手数/价差量化、分级回撤、镜像 ETF 互斥与 FIFO 复盘 |
| 云端认证、多智能体与告警基座 | [frontend/src/db](frontend/src/db) · [frontend/src/mastra](frontend/src/mastra) · [backend/sentinel](backend/sentinel) · `/login` | 🟢 基座已合入（`v3.4a`） | Drizzle/Supabase 表结构、Better Auth 会话与读写权限代理、Mastra 四角色投研、R2 归档、Upstash 限流、幂等告警账本与 [worker.py](backend/worker.py) 已合入，配置对应云服务凭据后激活 |
| 机器学习预测与多币种汇率归因 | 规划 `/predictions` · 组合归因报表 | 📋 待开发（`v3.5+`） | 尚未接入机器学习预测模型；当前界面严格遵循数据诚实原则，不展示伪造预测值 |

<details>
<summary>查看已完成阶段记录（Phase 0 → v3.4a）</summary>

1. **基础修复与多市场引擎统一（Phase 0–2 · PR #1–#2）**：恢复前后端构建与自动检查流水线，确立缺失数据显式标注原则；打通美股、港股、A 股与加密现货行情网关，上线 `measured_v2` 三维实测评分与确定性证据链研报。
2. **个人投资工作台与缠论趋势终端（Phase 3 · PR #3–#4）**：建成跨市场投资工作台、实时快讯影响分析、个股研究页，以及支持缠论自动画线、多周期共振与零未来函数历史回放的 `/trend` 工作台。
3. **多券商连接、策略验证与生产级风控加固（Trading Phase A–C · PR #5–#9）**：接入 5 类模拟/实盘账户与 Fernet 凭据金库，完成跨市场 `Decimal` 量化器、A 股 T+1 校验、分级回撤减速、可组合保护锁、未结委托对账、Walk-Forward 检验、零资金影子盘、自主机器人与 FIFO 成交复盘。
4. **Glacier Glass 界面体系与零 Key 机构数据源（v3.1–v3.2 · PR #10–#12）**：升级浅色冰川玻璃设计系统（支持通透/高清晰双模式切换）与统一交互动效；补充 CBOE、Nasdaq、SEC EDGAR、美联储 H.15 等零 Key 机构数据源、4 层韧性控制、价格/均线穿越提醒与命名自选分组。
5. **宏观体制风控、期权主力墙与信号战绩账本（v3.3 · PR #13–#17）**：新增 VIX 期限结构状态机、跨市场流动性监测、单标暴跌熔断与 3 日冷却、镜像 ETF 持仓互斥、拆合股自愈守护、美股期权主力墙、美国重要宏观数据窗口提示与零未来函数信号记账本，并统一全仓 `v3.3.0` 版本与 [界面设计规范](docs/UI_UX_DESIGN_SPEC.md)。
6. **免费云原生、权限隔离与多智能体基座（v3.4a · 已合入主分支）**：新增 Drizzle + Supabase PostgreSQL 模式、Better Auth 登录与管理员权限网关（`/api/qp/*`）、Mastra 多角色分析接口（`/api/mastra/analyze`）、Upstash Redis 限流缓存、Cloudflare R2 对象归档、Resend/PushPlus/Discord 幂等告警分发（`AlertLedger`）、独立定时任务 `worker.py`、Vercel 与单机 Caddy 生产编排以及 CI 密钥扫描门禁。

</details>

**后续版本规划**（完整免费云架构图、配额核算与红队风险推演见 **[架构与演进路线图](docs/ROADMAP.md)**）：

- **`v3.4b`（下一阶段）**：完成线上免费云环境联调激活（Supabase 数据库推送与部署密钥接入）、服务端写接口全面接入管理员服务鉴权开关，并上线行情与订单变动实时推送、夜间低眩光主题及账户金额一键隐私隐藏（`****`）。
- **`v3.5`**：基于 Cloudflare R2 多年 Parquet 历史归档构建无未来泄漏的 LightGBM 方向概率校准与 15 日路径推演及实盘命中计分板；支持多币种（`USD / HKD / CNY / USDT`）账户统一折算，分离资产收益与汇率变动影响。
- **`v3.6`**：在策略实验室补充参数敏感度热力图、Monte Carlo 交易顺序与滑点压力测试，以及评分因子对后续收益的归因拆解。
- **`v4.0`**：开放限流只读研究接口与跨标的 Mastra 组合投研工作流，支持大单分批执行（TWAP）与每周自动化组合复盘报告推送。

<a id="testing"></a>

## 参与开发

提交改动前可在本地依次执行与自动检查一致的三项验证：

1. **密钥与本地路径扫描**：在仓库根目录运行 `python scripts/security_scan.py`。
2. **服务端离线测试**：在 `backend` 目录运行 `.venv/bin/python -m pytest`（Windows 使用 `.\.venv\Scripts\python.exe -m pytest`）。
3. **网页类型检查与构建**：在 `frontend` 目录依次运行 `npx tsc --noEmit` 和 `npm run build`。

反馈行情或信号问题时，请附上所在页面、标的代码、数据时间，以及实际看到的结果。这些信息有助于区分数据来源、计算和页面显示的问题。

[自动检查记录](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml) · [架构与演进路线图](docs/ROADMAP.md) · [界面设计说明](docs/UI_UX_DESIGN_SPEC.md) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues)

本项目采用 [MIT 许可证](LICENSE)。
