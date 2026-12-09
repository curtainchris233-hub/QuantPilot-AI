<p align="center">
  <img src="frontend/public/images/quantpilot-logo-mark.png" width="72" alt="QuantPilot AI 标志">
</p>

<h1 align="center">QuantPilot AI</h1>

<p align="center">
  <a href="https://quantpilot-web.871238480.workers.dev/">在线体验（公开站）</a> ·
  <a href="#能力现状">能力现状</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#验证与质量">验证与质量</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#开发与贡献">开发与贡献</a>
</p>

QuantPilot AI 是一个面向个人投资研究者和策略开发者的多市场研究工作台。你可以在同一处查看市场和自选股、追溯个股研报的依据，并用历史回测和模拟盘检验策略。网页版开放公开行情研究、单股与组合回测以及浏览器本地沙箱试跑，本地也可从源码运行。

## 项目定位

适合管理多市场自选股、复盘行情、验证有明确规则的交易策略，并在隔离的模拟交易（自动影子盘）中持续跟踪买卖机会。在线演示站默认以「公开浏览 + 浏览器本地沙箱」运行：访客无需登录即可看盘、管理浏览器本地自选、运行五维量化体检与 AI 策略回测试跑，并查看站内生成的每日早晚报与内置多策略模拟盘战况；共享模拟盘写入、外发邮件提醒配置、定时调度与券商风控设置均受管理员登录与独立权限边界保护，真实资金委托默认关闭。

## 产品展示

![投资工作台显示市场概览、核心观察池和研究入口](docs/screenshots/readme-workbench.jpg)

投资工作台首屏优先展示今日市场要点、宏观风险、核心观察池 / 本地自选双视图，以及模拟交易精简摘要与热门主线。查看具体标的时，可以核对数据来源、时区与更新时间。

## 能力现状

| 功能模块 | 状态 | 说明 |
| --- | --- | --- |
| 投资工作台与选股雷达（5+1 信息架构） | 已实现 | 覆盖美股、港股、A 股和加密现货。导航精简为 5 大一级工作台（工作台 `/`、选股雷达 `/screener`、策略中心 `/strategy`、信号中心 `/signals`、模拟交易 `/trading`）+ 底部「系统设置 `/settings`」与统一个股研究 `/stock/[symbol]`（旧 `/trend`、`/predictions`、`/research` 自动跳到对应的统一个股页签；`/research` 走 308，其余为客户端跳转）。首屏展示 4 市场基准指数、核心自选、模拟账户摘要、行业热力与财经快讯；公开站默认读取脱敏收盘快照与加密 1h/4h 真实闭合 K 线。 |
| 统一个股研究与 10 年历史回测 | 已实现 | `/stock/[symbol]` 严格按真实 URL 路由解析标的（消除静态壳串标），支持 1h/4h/日/周/月 真实周期（无真实分钟/小时闭合数据时明确返回 `422 INTERVAL_UNAVAILABLE`，绝不以日线冒充），支持最高 **10 年（`10y`）** 复权日线浏览与策略/组合/因子回测；已平仓交易不足 10 笔时强制隐藏统计胜率并标明样本不足；5 年概率预测未通过样本外门槛时隐藏方向概率与点位外推。 |
| K 线关键价位（PO3 结构位） | 已实现 | 个股 K 线自动标注前一交易日高低、开盘首小时区间、20 日区间、等高/等低，以及“扫过又收回”的流动性事实；加密另给纽约午夜开盘与亚洲区间。只做结构标注，不判定 accumulation/manipulation/distribution 阶段，不参与评分与仓位。 |
| 全云端架构（Cloudflare + Railway + Neon） | 已实现 | 公开站部署于 Cloudflare Workers + Static Assets + KV（零隐私泄露边界，未授权私有接口统一返回 `401`），私人工作台由 Cloudflare Access Zero Trust 保护；后端 FastAPI 常驻 Railway（`ENABLE_SCHEDULER=false`、`TRADING_LIVE_ENABLED=false`），由 Cloudflare Cron Triggers 统一幂等触发（`background_job_runs` 防重）；历史行情与运行账本持久化于 Neon PostgreSQL 17。网页「服务连接与密钥」支持服务端加密保险箱（只写不回显）与浏览器 BYOK 本地模式，并内置免费额度守卫。 |
| 模拟交易（自动影子盘）与信号中心 | 已实现 | 内置跨市场自动影子盘策略、18 条风控铁律与全局急停（Kill-Switch），按已闭合日线次日开盘价与真实市场费用自动记账；信号中心统一呈现今日机会、早晚报、异动扫描与历史胜率账本。管理员配置已验证域名的 Resend 发信渠道后可启用早报与告警邮件推送（未配置时仅站内生成）。 |
| 真实资金交易 | 未实现 / 未开放 | 仓库保留券商适配接口与独立管理员权限边界；生产与本地均锁定 `TRADING_LIVE_ENABLED=false`，禁止真实资金委托。 |
| 桌面安装包 | 待验证 | 仓库包含 Electron 桌面壳与打包检查，目前处于未签名规划阶段，macOS/Windows 真机安装以发布记录为准。 |

## 核心功能

### 投资工作台与选股雷达

- 工作台首屏按决策顺序组织：先展示今日市场要点、宏观风险提示与快捷直达，紧接「核心观察池 / 本地自选」双 Tab 查价，随后呈现模拟交易（影子盘）精简摘要（支持人民币 `CNY ¥` / 美元 `USD $` 切换与 `⌘/Ctrl+Shift+H` 隐私遮罩），下方提供行业热度、主线轮动与财经快讯多空影响分析。
- 顶部全局搜索会同时查询个人目录与内置目录，显示规范代码、原始代码、市场、资产类型和支持状态；待支持品种进入明确占位，不会跳到错误市场。登录后可在选股雷达查看 A 目录收录、B 最新报价、C 历史可分析、D 模拟准入四级覆盖及逐项排除原因。
- 在选股雷达选择市场池、产业主题池或自选主题分组，直接按后端返回的实时权重规则筛选排序，再进入个股详情。报价和财务指标的可用性随市场与数据源而异。
- 在「36 种 K 线与量价结构形态雷达」勾选单根 K 线、多根组合、趋势突破或量价形态扫描今日命中标的，并可检验该形态组合近 2 年历史胜率（仅观察参考，不构成买卖建议）。

![选股雷达展示市场股票池、评分和筛选结果](docs/screenshots/readme-screener.jpg)

### 信号与交易机会中心

- 围绕日常决策组织为「今日买卖机会」「实战早晚报」「盘中异动与扫描」「历史胜率账本」四个页签：免登录即可查看通俗买卖机会卡（标明触发理由、收盘参考价、目标仓位、波幅止损位与 1/5/20 日事后涨跌追踪）、自动影子盘模拟成交，以及严格拆清的四类计数（正式交易信号 / 研究观察 / 风控拦截 / 模拟成交）。
- 首页高风险提醒通过 `/signals?tab=risk` 直达风险焦点视图；早晚报页面明确区分「站内已生成 / 未配置外发 / 等待发送 / 服务商已接收 / 已送达 / 退信」投递阶段。在线演示站默认仅站内生成早晚报；管理员登录后可在环境变量或设置页配置发信渠道与收件邮箱（服务端对称加密保存、只写不回显、每日限流并记录审计日志）。
- 在「盘中异动与扫描」查看自动影子盘止损/调仓事件与跨市场放量跳空异动观察，或切换至「19 分组实战信号扫描」检验缩量挤压、量价资金共振、放量突破前高等 6 类信号近 2 年历史胜率与滚动样本外参数。

![信号中心的晨报视图与市场摘要](docs/screenshots/readme-daily-brief.jpg)

这份晨报在独立本地环境生成，投递状态为仅站内生成。

### 投研分析与 K 线趋势

- 在「投研分析」默认直达「五维量化体检」（顶部可携当前标的无缝切至「AI 证据链研报」或「5 年概率与情景」）：按市场或产业池并发扫描五维量化得分（趋势结构、动量强弱、量价资金、波动回撤、关键价位），查看 6 大实战信号近 2 年次日开盘价真实胜率，访客可将策略草案保存至浏览器本地沙箱，管理员可一键投入共享模拟盘。
- 在「K 线趋势」切换时间周期，查看走势结构，回到历史时点按截断切片复盘，或叠加内置/自定义指标曲线及已入账的策略信号点位（回放时自动隐藏截断点之后的信号）。订单流页面会标明数据来自逐笔成交还是 K 线估算。
- 个股 K 线自动叠加 PO3 结构位：只画现价上下各 3 条最近价位——前一交易日高/低、开盘首小时区间、20 日区间、等高/等低，破位后标“反压”；价位全部来自已收盘 K 线，1h 时段数据不可用时明确降级，不编造。只作结构参考，不预测阶段。[口径与边界](docs/PO3结构位说明.md)
  ![个股 K 线叠加 PO3 结构位：前日高低、开盘首小时与等高/等低](docs/screenshots/readme-po3-levels.png)
- 在「投研分析 → AI 证据链研报」或从个股详情进入深度研报，查看结论、风险和证据来源。基础研究使用内置确定性规则，配置大模型服务后启用深度解读。

![AI 研报展示个股结论、证据和风险说明](docs/screenshots/readme-research.jpg)

### 策略中心

- 在「AI 一句话写策略」用自然中文描述市场、买点、持仓数量与最大回撤红线（或点击内置示例思路），系统生成经安全语法白名单校验的选股规则、展示通俗规则拆解与弱势行情风险提示，并即时运行 1 倍与 2 倍交易成本压力对比；访客可将草案保存在浏览器本地沙箱，管理员登录后可一键投入共享自动影子盘（历史回测不暗示未来收益）。
- 顶部提供「选规则跑历史回测 → 样本外与双倍成本抗压 → 前向独立模拟盘验证 → 正式提醒与守护暂停」四步路线与通俗状态标签。
- 在「多标组合回测 & 进化」运行多标的周期调仓回测（含 A 股 T+1、涨跌停锁定、港股整手与 1 倍/2 倍成本对比），支持「样本内 → 滚动样本外 → 盲测保留区」三段防过拟合寻优与不可篡改试验台账。
- 在「单股深度回测」选择标的、策略和区间，查看净值曲线、最大回撤、模拟成交记录及动态区间建议，高阶检验（滚动样本外、参数高原与蒙特卡洛、双轨底仓停泊等）可按需展开。
- 在「因子实验室」检验 20 项透明跨市场因子的截面覆盖率、信息系数（IC/ICIR）、多持有期衰减、五分位次日开盘扣费净值曲线及秩相关矩阵；缺失值保留空值，不以当前静态估值回填历史。
- 在「策略工坊」浏览 12 套策略模板与 8 套图表信号指标，支持滑块调参、声明式规则试跑及隔离沙箱代码检查。

![策略中心的 SPY 历史回测和净值曲线](docs/screenshots/readme-backtest.jpg)

### 模拟交易（自动影子盘）与风控中心

- 免登录即可查看「模拟交易竞技场」排行、各策略健康分、回撤预算占用、5 日事后胜率、多策略共振焦点标的、独立虚拟账本、滑点偏差审计、跨市场组合情景压测和链上现货风控模拟器。
- 管理员登录后可触发实时行情推演、管理落后策略启停、发送精选速报邮件，并管理券商接入与全局急停风控；真实资金下单默认锁定关闭。

![独立本地环境中的模拟账户与交易安全档位](docs/screenshots/readme-paper-trading.jpg)

图中金额是本机示例账户的初始虚拟资金。

## 验证与质量

- CI 每次推送执行安全与密钥扫描、后端 pytest、前端类型检查/单测/构建/Playwright 布局合同与视觉回归；当前状态见 [CI 流水线](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml)。
- 仓库提供四个独立复算/审计脚本：账本与回测用独立实现重算，指标用独立数学实现复算，因子用前缀不变性审计未来函数——[verify_ledger_independent.py](scripts/verify_ledger_independent.py)、[verify_backtest_independent.py](scripts/verify_backtest_independent.py)、[verify_indicators_independent.py](scripts/verify_indicators_independent.py)、[verify_factor_causality.py](scripts/verify_factor_causality.py)。
- 行情只用已收盘 K 线参与评级与信号；缺数据返回空值，不以 0 或中性常量冒充；胜率类指标有最小样本门槛。
- 研究结论、观察提醒、正式信号、模拟成交与真实资金严格分层；真实资金委托默认关闭。

## 快速开始

### 网页体验

打开在线公开站即可免登录体验跨市场看盘、选股雷达、个股研究（含 1h/4h 加密真实闭合 K 线与 10 年历史回测）以及浏览器本地 BYOK 沙箱；私有模拟账户、服务密钥配置与云端定时任务由 Cloudflare Access 私人工作台与管理员权限保护。[打开公开工作台](https://quantpilot-web.871238480.workers.dev/) · [打开策略中心](https://quantpilot-web.871238480.workers.dev/strategy)

### 从源码启动（推荐：方案 A 本地主力工作站）

以下步骤在 macOS 与 Linux 上使用 Python 3.12 和 Node.js 22 验证（Windows 真机启动待验证）。默认研究数据、SQLite WAL、本地 Parquet 缓存与通达信盘后包保存在仓库之外的 `~/.quantpilot`，确保个人数据与 Git 仓库隔离。

```bash
git clone https://github.com/curtainchris233-hub/QuantPilot-AI.git
cd QuantPilot-AI
./scripts/qp_local.sh start      # 一键启动本地 FastAPI (:8000) + 前端 (:3000)，默认启用 toolkits_v2 数据配置
./scripts/qp_local.sh status     # 查看本地引擎与可选 Cloudflare Tunnel 运行状态
./scripts/qp_local.sh publish-r2 # 可选：发布脱敏公开快照到 Cloudflare R2 供本机休眠时边缘兜底
./scripts/qp_local.sh stop
```

也可以分终端手动启动：

```bash
cd QuantPilot-AI/backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ENABLE_SCHEDULER=false .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

另开一个终端，在仓库目录运行以下命令启动前端。

```bash
cd QuantPilot-AI/frontend
npm ci
npm run dev -- --hostname 127.0.0.1
```

打开 [本地工作台](http://127.0.0.1:3000/) 即可体验全功能本地研究与 SPY 回测。Cloudflare Workers + Named Tunnel + R2 快照降级部署、定时任务鉴权（`CRON_SECRET`）与邮件外发配置详见 [云端部署指南](docs/DEPLOYMENT.md) 与 [重构实施方案](docs/REFACTOR_CLOUDFLARE_LOCAL_DATA_PLAN.md)。

## 数据与配置

- 行情、公告和财务数据来自不同提供方。本地研究模式可通过 `QUANTPILOT_DATA_PROFILE=toolkits_v2` 启用基于 `global-stock-data`（`v2.3.0`）与 `a-stock-data`（`v3.10.5`）的完整一/二期免费多源能力：覆盖美/港/A 股多源行情与真实成交额/换手率、科创板 `688/689` 股数口径修正、通达信盘后包单日缓存、新浪正股/ETF 精确复权因子、腾讯 A 股当日逐笔成交对账、A 股涨跌停四池情绪/龙虎榜/可转债/国内期货与黄金现货/沪深互动问答、CBOE VIX 期限结构与延迟期权链、FINRA Reg SHO 每日空头成交量、SEC Form 4（含 `10b5-1`）与 13F 持仓、台股 TWSE/TPEx 官方 OpenAPI、BLS 宏观与日历、BIS/ECB 全球利率、EIA 能源库存，以及巨潮公告、财联社电报与华尔街见闻快讯。研究和回测前请核对页面里的时间、来源和延迟标记；部分第三方站点接口仅限个人本地研究环境启用，公网多用户生产直连保持默认隔离。
- 邮件提醒支持服务端环境变量配置（`RESEND_API_KEY`、`ALERT_EMAIL_TO` 或 SMTP），也可由管理员在设置页加密保存至数据库（前端只写不回显明文密钥）。[配置示例](.env.example)
- 浅色/深色外观、红涨绿跌与绿涨红跌配色习惯、毛玻璃/高对比清晰度、默认折算币种（默认 `CNY ¥`）以及金额隐私遮罩（`⌘/Ctrl+Shift+H`）均可在「系统设置」中免登录实时切换并保存在当前浏览器。
- 本地适合全量行情研究、回放、回测与本机影子盘验证；云端支持将前端托管至 Cloudflare Workers（保留 Supabase PostgreSQL 管理员认证与配置），本机在线时经 Cloudflare Named Tunnel 实时穿透、本机休眠时自动回退至 Cloudflare R2 脱敏快照。[云端部署指南](docs/DEPLOYMENT.md)

## 技术架构

网页由 Next.js 和 React 提供，研究、统一策略与信号引擎、自动影子盘调度及回测由 Python 和 FastAPI 处理。本地主力工作站使用 `~/.quantpilot` 下的 SQLite WAL 与 `float64` Parquet/DuckDB 保存行情与回测数据；云端边缘层支持通过 Cloudflare Workers (`@opennextjs/cloudflare` + Static Assets) + Named Tunnel + R2 脱敏快照运行，并保留既有 Supabase PostgreSQL（`quantpilot_web`）承载管理员会话与配置（原 Vercel 部署工作流已降级为仅手动触发），GitHub Actions 负责持续集成与发布；支持通过 Docker Compose 常驻运行后端引擎。Electron 封装桌面外壳。[前端](frontend/) · [后端](backend/) · [桌面端](desktop/) · [架构图](docs/ROADMAP.md) · [Cloudflare + 本地重构方案](docs/REFACTOR_CLOUDFLARE_LOCAL_DATA_PLAN.md)

## 开发与贡献

使用仓库开发约定中的检查命令。修改 README 时，按写作规范核对功能状态、截图和可复制的启动步骤。问题反馈请附上使用环境、复现步骤和脱敏后的结果。[开发约定](AGENTS.md) · [README 编写规范](docs/README_GUIDELINES.md) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues) · [自动检查](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml)

## 路线图与更新

近期交付：PO3 结构位（日线 + 1h 时段）、账本/成本/风控一致性修复与独立复算脚本。后续将继续推进常驻容器化后端引擎演进、跨市场实时行情源韧性优化、独立审批灰度实盘执行验证，以及 macOS 与 Windows 真机签名桌面安装验收（以上为规划中方向，不属于当前已交付能力）。[统一策略与信号开发手册](docs/UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md) · [路线图](docs/ROADMAP.md) · [市场情报交付记录](docs/V46_MARKET_INTELLIGENCE_DELIVERY.md) · [开发档案](docs/V45_HANDOFF_PROGRESS.md)

## 许可与风险说明

本项目采用 MIT 许可证，第三方依赖及其使用条件见致谢文件。研究、观察提醒、正式策略信号、回测与自动影子模拟成交仅供个人学习与策略验证，不构成投资建议，也不会自动动用真实券商资金。交易决策及风险由使用者自行承担。[MIT 许可证](LICENSE) · [第三方致谢](NOTICE)
