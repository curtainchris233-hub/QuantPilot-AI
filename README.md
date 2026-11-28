<p align="center">
  <img src="frontend/public/images/quantpilot-logo-mark.png" width="72" alt="QuantPilot AI 标志">
</p>

<h1 align="center">QuantPilot AI</h1>

<p align="center"><strong>开源多市场投资研究、市场情报与策略验真工作站（v4.6）</strong></p>
<p align="center">
  <a href="#features">现在能做什么</a> ·
  <a href="#progress">开发进度总览</a> ·
  <a href="#ai-handoff">给接手开发者与 AI 看</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#architecture">技术栈与目录</a> ·
  <a href="#risk-defense">账户与交易安全</a>
</p>

QuantPilot AI 是一个可以在自己电脑上运行、也可以部署到云端的开源投资研究工具，支持**美股、港股、A 股和加密资产现货**。你可以用它看懂每天的热门主线与放量异动、核对官方财报与高管真金白银买卖、看多周期图表与研报依据、拿历史真实交易规则反复验证策略，再决定是否接入券商。

**基础研究、市场情报和模拟盘无需配置券商账户，也无需购买大模型或付费行情 API 即可直接使用；程序默认锁死真实资金下单，不会自动替你交易。**

<a id="showcase"></a>

![投资工作台，展示市场概览、模拟组合净值、行业涨跌和风险监控](docs/screenshots/01-dashboard.png)

<a id="features"></a>
<a id="pages"></a>

## 现在能做什么

### 1. 看盘、热门主线轮动与放量异动观察（`v4.6` 强化）
- **多市场工作台 + 我的常用**：一键切换美股、港股、A 股和加密现货，顶部搜索栏支持一键收藏「我的常用」标的，实时显示各市场开闭盘/午休/提前收盘状态、行业涨跌和股指期货温度计。组合净值默认以**人民币（`CNY ¥`）**显示，支持 `CNY / USD / HKD` 秒切，并把“股票本身涨跌”和“汇率波动”分开算清楚。
- **热门主线强弱与涨跌家数**：按「近 1 天 / 近 1 周 / 近 1 月 / 近 1 季」对比 AI 算力、半导体、存储芯片/HBM、光通信、液冷散热、电力核能、商业航天等热门主线，自动扣除大盘涨跌算出真实强弱，并用大白话告诉你今天是「板块普涨」还是「少数龙头拉动」；成分股缺数据太多会自动标为“样本不足，暂不排名”，还会提醒你自选股是不是过度扎堆在同一个热门赛道。
- **今日放量与异动观察**：帮你第一时间发现突然放量、跳空或涨跌幅超出平时节奏的股票。盘中严格按「同时间段成交量」对比（绝不拿半天成交量除以全天历史造成假缩量），并明确标注**「仅观察提醒 · 不是买卖指令」**，与正式量化信号严格隔开。
- **更快的本地行情库与自定义导入**：本地历史行情按年份存成轻量化列式文件，支持导入导出你自己的 `CSV / Parquet` 表格做研究；上传的数据会自动标为「仅自己研究用 · 不发交易信号」，绝不混进正式交易里。

### 2. 公司官方公告、行业景气与防误导数据透明（`v4.6` 新增）
- **官方公告与高管买卖区分**：美股直连美国证监会（SEC EDGAR）免费公告库，A 股与港股一键直达巨潮资讯/港交所披露易官方页；看高管增减持时严格区分**「高管自掏腰包在公开市场买入」**与**「公司发股权激励/期权行权/归属代扣税/提前排期减持」**，不再把发奖金误看成高管看多。
- **行业景气大白话指标**：整理四大云厂商 AI 资本开支、存储芯片（HBM/DRAM/NAND）周期、数据中心用电负荷等核心行业风向标，全部标明公开出处和更新周期。
- **说真话的数据透明度清单**：在系统设置与个股页明明白白告诉你哪些免费数据源已接通、延迟多久；把美股「半月做空总仓位」「当日卖空成交占比（含做市商对冲，不等于加空）」「延迟 2–4 周的场外周报（绝非实时暗池）」彻底拆开讲清；对未购买授权的付费数据（实时期权大单、逐笔主力净流入、华尔街一致目标价）一律诚实显示「暂未接入」，绝不编造。
- **新闻去重与防张冠李戴**：多站点转载的同一条新闻会自动合并成一条事件卡片；拦截“马斯克 SpaceX 火箭新闻硬贴到特斯拉（TSLA）”这类主体错配。

### 3. 多周期图表、历史回放与「趋势判断复盘本」
- **流畅看图与多周期联动**：支持日线、4 小时、1 小时多周期切换和联动十字准星，连续快速切标时会自动取消旧请求，防止页面串台。
- **缠论结构与订单流透镜**：提供实用/严格/敏锐三档缠论口径、预判触发监控表和 TradingView Pine v6 脚本导出；订单流面板强制标明数据来源是真实逐笔成交还是 K 线估算。
- **防“马后炮”的历史回放与复盘本**：历史回放模式下自动锁定下单按钮；每次记下看涨/看跌判断后不可事后篡改，满 12 根完整 K 线自动对比实际涨跌对错，点击记录可直接跳回当时图表复盘。

### 4. AI 研报、概率参考与「弱模型拦截」
- **3 分钟结论速览**：个股研报把核心结论、主要理由、最大风险和失效条件放在最前面，每条判断都能追溯到原始数据来源；连上自己的大模型后还支持多角色正反方压力测试，不连大模型也能离线生成规则版简报。
- **带“体检卡”的预测参考**：5 年模型与 15 日相似走势走廊都自带标准体检卡；如果模型在样本外表现不够稳，系统会明确标成「弱优势 / 未通过」，并禁止它产生正式交易信号。

### 5. 像实盘一样苛刻的策略验证（避免自欺欺人）
- **扣真实交易成本**：回测按次日开盘成交计算，内置 A 股 T+1 / 涨跌停 / 停牌 / 整手与印花税、港股整手与双向印花税、美股与加密资产滑点及成交量上限；同一根 K 线同时碰到止损和止盈时，一律按最保守的**先止损**处理。
- **防过拟合全套体检 + 候选情报因子隔离**：策略需经样本外验证、滚动窗口、参数高原热力图、千次蒙特卡洛压力测试与 12 阶验真；新增的放量/异常波动/跳空市场情报因子全部隔离在「研究候选」区，绝不擅自改动正式评分权重或绕过验真门禁。
- **后台任务中心**：回测、参数扫描和选股在右上角「任务」抽屉里排队运行，可随时安全取消，不会留下半截数据。

### 6. 桌面本地研究 + 云端协作同步 + 每日三分钟早报 + 交易安全锁
- **本地与云端清晰分工**：桌面本地研究专注看图、拉历史、跑回测；云端服务负责每天早上 08:00 投研邮件（新增「正常人三分钟速读清单」，6 段大白话讲清今日结论、主线、异动、观察 vs 正式信号、风险与数据覆盖）和每 60 秒实时监控。
- **备份同步与防误覆盖**：自选清单、界面偏好和研究笔记支持本地与云端双向同步，两边修改冲突时弹出左右对比窗口让你选留哪一份，但永远禁止从本地直接覆盖云端的正式策略、风控规则和实盘开关。
- **模拟盘、分策略实盘授权与链上现货风控**：模拟盘免费演练；实盘下单前每个策略必须独立审批，券商超时结果不明时自动冻结防重发；链上 DEX 只做无杠杆现货风险体检并导出未签名草案，绝不触碰私钥。

<details>
<summary>点击展开：查看已归档的 33 张实际界面截图（含深浅色主题、缠论、订单流、策略验真、日报与风控）</summary>

- [全站体验与链上现货风控（v4.4）](docs/screenshots/33-v44-fullsite-ux-and-m4-onchain.png) · [受控自动策略研发沙箱（v4.3）](docs/screenshots/32-controlled-rd-agent-sandbox.png) · [因果因子与八大策略族比武（v4.2）](docs/screenshots/31-causal-factors-8family-arena.png) · [12 阶策略验证中心（v4.1）](docs/screenshots/30-strategy-research-12stage-verifier.png)
- [实时监控与统一推送台账（v4.0）](docs/screenshots/29-realtime-monitor-unified-notify.png) · [每日投研邮件中心（v3.9）](docs/screenshots/28-daily-report-email-center.png) · [极夜深色工作台（人民币多币种）](docs/screenshots/22-glacier-dark-cny-workbench.png) · [组合相关性与压力测试](docs/screenshots/25-portfolio-correlation-stress.png)
- [Pine v6 双向告警闭环](docs/screenshots/26-pine-webhook-bridge.png) · [每周复盘归因周报](docs/screenshots/27-weekly-attribution-digest.png) · [缠论 Pro 工作台](docs/screenshots/19-trend-chanlun-pro.png) · [订单流透镜](docs/screenshots/20-stock-orderflow-lens.png) · [查看全部截图目录](docs/screenshots)

</details>

工作台支持浅色「冰川晨光」与深色「极夜冰川」双主题、通透/高清晰双模式，按 **`⌘+Shift+H`（Windows 为 `Ctrl+Shift+H`）** 可一键隐藏账户金额和盈亏数字，方便安全截屏分享。

---

<a id="progress"></a>
<a id="roadmap"></a>

## 开发进度总览（当前版本 `v4.6.0`）

截至 **`v4.6.0`**，QuantPilot AI 已经完成从底层量化研究引擎、桌面本地工作站、云端托管服务，到面向普通用户的**市场情报中心与全站大白话体验改造**。下面用最直白的方式说明每一块做到什么程度：

| 能力模块 | 现在的状态 | 说明（开箱能用什么 / 哪些需要额外配置或付费源） |
| --- | --- | --- |
| **热门主线轮动、涨跌家数与重叠提醒（`v4.6`）** | ✅ 已完成并测试通过 | 免费开箱可用。支持 1天/1周/1月/1季切换、跑赢大盘统计、普涨 vs 龙头拉动识别、缺样本不强行排名、自选股行业集中度提醒。 |
| **同口径放量异动雷达（`v4.6`）** | ✅ 已完成并测试通过 | 免费开箱可用。按盘中同时段或全天中位数计算放量倍数、识别异常跳空和大波动，严格标注「仅观察提醒 · 不是买卖指令」。 |
| **官方公告、高管买卖区分与行业景气（`v4.6`）** | ✅ 已完成并测试通过 | 免费开箱可用。美股直连 SEC EDGAR、A/H 股直达官方披露页，区分高管真金白银买入与股权激励/代扣税；附 AI 资本开支/存储/电力公开景气指标。 |
| **新闻聚类防错配 & 做空/场外透明度（`v4.6`）** | ✅ 已完成并测试通过 | 免费开箱可用。自动合并重复转载新闻、拦截 SpaceX 错贴到 TSLA；拆清做空总仓位 vs 当日卖空占比 vs 延迟 2–4 周场外周报；系统设置页明示免费可用与未接入付费源。 |
| **全站大白话体验与「我的常用」（`v4.6`）** | ✅ 已完成并测试通过 | 开箱可用。去掉设置页、后台任务、导入导出、同步冲突和复盘本里的冷冰冰工程代码词，改成正常人一眼懂的大白话；顶部搜索支持收藏「我的常用」标的。 |
| **看盘、选股、多周期图表、缠论与复盘本** | ✅ 已完成并测试通过 | 联网即可用，无需密钥。支持四市场行情、`1d/4h/1h` 多周期联动、历史回放自动锁单、满 12 根 K 线自动复盘与 390px 手机端自适应。 |
| **策略验真、因果因子、后台任务与提速** | ✅ 已完成并测试通过 | 开箱可用。含 12 阶防过拟合验证、本地列式行情库、Polars 加速与新增的 3 个隔离情报候选因子（均通过零未来函数校验）。 |
| **每日三分钟早报与 60 秒实时监控** | ✅ 代码与测试通过 · ⚙️ 需配云端密钥 | 已内置 6 段大白话三分钟速读清单；无人值守自动发邮件需在云端填入你自己的数据库和发信密钥。 |
| **模拟盘、实盘风控锁与链上现货检查** | ✅ 已完成并测试通过 | 本地模拟账户开箱可用；接真实券商需填你自己的凭据并逐策略审批；链上仅做无杠杆现货体检，绝不碰私钥。 |
| **桌面端安装包（Electron + 本地引擎）** | ✅ 三系统 CI 打包已绿 · 🧪 待物理真机实测 | macOS ARM64 / Windows x64 / Linux 安装包均已在 GitHub Actions 自动打包通过；苹果 M 系列与 Windows 11 真机手动双击冷启体验留待真机实测（绝不虚报）。 |
| **商业付费高级行情（OPRA/SIP/一致预期）** | ⏸️ 诚实未接入（无需花钱） | 实时期权扫单、逐笔主力资金流、实时暗池大单和华尔街一致目标价均属于高价商业版权数据，系统诚实标注「暂未接入」，绝不编造。 |

<details>
<summary>点击展开：版本演进简史（v3.3 → v4.6）</summary>

- **`v3.3–v3.4`（基础工作台与云端底座）**：搭好四市场看盘、缠论趋势、模拟盘、券商连接、Better Auth 登录与云端免费部署底座。
- **`v3.5–v3.8`（开源量化升级与体验完善）**：换用成熟开源量化库（PyArrow、DuckDB、QuantStats、skfolio、LightGBM），加入 5 年预测、订单流透镜、人民币多币种净值、极夜深色主题、隐私遮罩、组合压力测试、Pine 双向告警与每周归因周报。
- **`v3.9–v4.0`（自动化日报与独立实时监控）**：加入按交易日历运行的 08:00 每日投研邮件与 60 秒独立实时盯盘推送。
- **`v4.1–v4.4`（可信策略验证、全站体验打磨与实盘/链上安全）**：建成不可绕过的 12 阶策略验证与受控研发沙箱，修复全站 29 项体验和数据诚实问题，补齐分策略实盘独立授权、部分成交对账与链上无杠杆现货风控。
- **`v4.5`（桌面本地工作站 + 云端协作升级）**：拆分本地研究与云端运行边界，落地本机令牌隔离、分区行情库与大幅提速、后台任务中心、版本化同步冲突对比、12 根 K 线复盘本、系统健康矩阵、超时冻结对账 OMS 与三系统 Electron 桌面打包。
- **`v4.6`（当前版本：市场情报中心 + 面向正常人的大白话体验改造）**：新增多周期热门主线轮动与涨跌家数、同口径放量异动观察雷达、SEC EDGAR 官方公告与高管买卖/股权激励区分、AI/存储/电力行业景气指标、新闻聚类防张冠李戴、FINRA 做空与延迟场外周报透明说明、免费 vs 未接入付费数据源清单、3 个隔离零泄漏情报候选因子、三分钟大白话晨报清单、「我的常用」快捷收藏，以及全站去工程黑话改造（详见 [v4.6 交付说明](docs/V46_MARKET_INTELLIGENCE_DELIVERY.md)）。

</details>

---

<a id="ai-handoff"></a>

## 给接手开发的人和其他 AI 看的快速导览

如果你是接下来要继续维护、改功能或接手开发的工程师 / AI 助手，先看这 3 件事就能很快上手，不需要翻完整个代码库：

### 1. 代码都在哪（目录地图）

| 目录 / 文件 | 负责什么（大白话） |
| --- | --- |
| [`frontend/`](frontend) | **网页界面（Next.js 15 + React 19 + TypeScript）**。页面在 `src/app/`，图表与弹窗在 `src/components/`，统一请求与缓存键在 `src/lib/queryClient.ts` 和 `src/lib/api.ts`，权限转发网关在 `src/app/api/qp/[...path]/route.ts`，单测与浏览器测试在 `src/__tests__/` 和 `e2e/`。 |
| [`backend/`](backend) | **量化与数据服务端（Python 3.12 + FastAPI）**。核心目录：`api/`（所有 HTTP 接口）、`data_gateway/`（行情/财报/日历与时点过滤）、`storage/`（本地 Parquet/DuckDB 行情库与云端 R2）、`jobs/`（本地异步任务队列）、`sync/`（本地-云端同步与实验复核）、`backtest/` & `strategy_lab/`（真实规则回测、因果因子、12 阶验真与研发沙箱）、`trend/`（缠论与 12-Bar 方向记分卡）、`ml/`（5 年模型与 ModelCard）、`trading/` & `onchain/`（风控、对账 OMS 与链上检查）、`observability/`（请求追踪与脱敏诊断）、`security/`（本机令牌与云端权限隔离）。 |
| [`desktop/`](desktop) | **桌面端外壳（Electron）**。主进程和子进程管理在 `main/`，严格白名单的预加载桥在 `preload/`，打包配置在 `build/`，Node 22 自测在 `tests/`。 |
| [`openapi/`](openapi) | **前后端统一接口说明书**。`openapi/openapi.json` 由后端代码自动导出，再生成 `frontend/src/lib/generated/openapi.ts`，用来保证前后端字段永不跑偏。 |
| [`scripts/`](scripts) | **自动化工具脚本**。包含密钥路径扫描（`security_scan.py`）、接口同步校验（`check_openapi_sync.py`）、离线测速（`bench_baseline.py`）、数据库迁移回滚演练（`verify_migration_backup.py`）、SBOM 清单生成（`generate_sbom.py`）和本地引擎打包（`build_python_sidecar.py`）。 |
| [`docs/`](docs) | **详细技术文档**。按需查阅：[完整架构与路线图](docs/ROADMAP.md)、[v4.5 接口契约与开发档案](docs/V45_HANDOFF_PROGRESS.md)、[性能实测对照表](docs/V45_BASELINE_AND_BENCHMARKS.md)、[A01–A48 验收追溯表](docs/V45_ACCEPTANCE_MATRIX_A01_A48.md)。 |

### 2. 改代码时请守住这 6 条底线

1. **数据要诚实**：缺数据就留空（`null`），绝不能填 `0` 冒充；不要把历史回测里的未来数据漏进过去；不要把用户自己导入的 CSV 数据混进正式交易信号。
2. **本地与云端不要混权限**：桌面端本地研究模式（`local_research`）只能做本地研究，绝不允许触碰实盘下单、云端管理配置或开启重复的云端定时任务。
3. **改完接口记得同步生成**：只要新增或修改了 FastAPI 接口，运行一次 `scripts/export_openapi.py` 和 `scripts/generate_ts_client.py`，并用 `scripts/check_openapi_sync.py` 确认零漂移。
4. **不要删改测试凑通过**：`backend/tests/e2e_v45/` 里的 285 项黑盒与对抗测试（269 项核心黑盒测试 + 16 项安全/隔离对抗测试）代表核心行为约定，改出失败请修实现，不要删测试或加跳过。
5. **不碰私钥、不留私密信息**：提交前必跑 `scripts/security_scan.py`（检查密钥和本机个人路径），绝不提交 `.env` 或 `.agents/` 临时目录。
6. **没在真机测过就直说**：在 Linux 云端容器跑完的测试不能冒充苹果或 Windows 物理真机体验，保持文档实事求是。

### 3. 提交前必跑的 4 条检查命令

```bash
# 1. 密钥与个人路径扫描（必须 0 问题）
python3 scripts/security_scan.py

# 2. 前后端接口契约同步检查（必须 0 漂移）
backend/.venv/bin/python scripts/check_openapi_sync.py

# 3. 后端全部离线测试（含单元、属性测试与全部黑盒 E2E）
cd backend && .venv/bin/python -m pytest -v

# 4. 前端类型检查、单元测试与生产构建
cd frontend && npx tsc --noEmit && npx vitest run && npm run build
```

---

<a id="quickstart"></a>

## 快速开始

本地运行需要 **Python 3.12** 和 **Node.js 22**。默认使用本机 SQLite 数据库，装完依赖就能直接打开。

```bash
git clone https://github.com/curtainchris233-hub/QuantPilot-AI.git
cd QuantPilot-AI
```

**1. 启动后端服务**（保持终端运行）：

- **macOS / Linux**
```bash
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

- **Windows PowerShell**
```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

**2. 启动网页端**（新开一个终端）：

```bash
cd frontend
npm ci
npm run dev
```

启动后访问 [http://localhost:3000](http://localhost:3000) 即可打开工作台；服务端健康检查位于 [http://127.0.0.1:8000/api/settings/health](http://127.0.0.1:8000/api/settings/health)，接口文档位于 [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。

---

<a id="architecture"></a>

## 技术栈一览

| 模块 | 主要技术 | 作用 |
| --- | --- | --- |
| 网页界面与网关 | Next.js 15、React 19、TypeScript、Tailwind CSS、TanStack Query / Virtual | 全部交互页面、缓存防串台、大表流畅滚动、登录鉴权与请求转发 |
| 金融图表 | TradingView Lightweight Charts、Recharts | K 线增量更新、多周期联动、缠论标注、15 日走势走廊与净值曲线 |
| 桌面端外壳 | Electron、PyInstaller | 打包本地界面与量化引擎，提供安全沙箱与系统级凭据保护 |
| 后端引擎 | Python 3.12、FastAPI、Uvicorn、Pydantic、SQLAlchemy | 行情网关、评分、研报、回测验真、异步队列、同步与风控接口 |
| 量化计算与存储 | Polars、PyArrow、DuckDB、QuantStats、skfolio、LightGBM、ta、exchange_calendars | 本地列式行情库、跨截面因子加速、策略体检、组合优化与交易日历 |
| 云端可选底座 | Supabase PostgreSQL、Drizzle ORM、Better Auth、Upstash Redis、Cloudflare R2、Resend | 零成本起步或单台 VPS 自托管的持久化、缓存、对象存储与邮件投递 |

---

<a id="data-sources"></a>
<a id="risk-defense"></a>

## 数据来源与交易安全说明

- **行情与财务**：默认整合 Yahoo Finance、腾讯行情、纳斯达克、CBOE、SEC 公开财报、美联储利率与主流加密公共行情；所有报价均带来源与时间戳，行情延迟或断源时明确标注状态。需要自定义参数时可参考 [配置示例](backend/.env.example) 与 [云端部署指南](docs/DEPLOYMENT.md)。
- **支持的账户类型**：内置免配置的**本地模拟账户**（覆盖美/港/A 股与加密现货），并预留长桥证券、盈透证券、欧易（OKX）、币安（Binance）连接器，凭据在服务端加密保存。
- **风险提示**：真实资金交易存在亏损风险。本项目提供的研报、概率模型、历史回测与模拟成交均仅用于投资研究与工具验证，不构成任何投资建议。

---

[自动检查流水线](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml) · [架构与路线图](docs/ROADMAP.md) · [v4.5 开发档案](docs/V45_HANDOFF_PROGRESS.md) · [性能基准报告](docs/V45_BASELINE_AND_BENCHMARKS.md) · [验收追溯矩阵](docs/V45_ACCEPTANCE_MATRIX_A01_A48.md) · [开源致谢声明](NOTICE)

本项目采用 [MIT 许可证](LICENSE)。
