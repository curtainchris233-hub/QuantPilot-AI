<p align="center">
  <img src="frontend/public/images/quantpilot-logo-mark.png" width="72" alt="QuantPilot AI 标志">
</p>

<h1 align="center">QuantPilot AI</h1>

<p align="center"><strong>开源多市场投资研究、策略验真与量化工作站（v4.5）</strong></p>
<p align="center">
  <a href="#features">现在能做什么</a> ·
  <a href="#progress">开发进度总览</a> ·
  <a href="#ai-handoff">给接手开发者与 AI 看</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#architecture">技术栈与目录</a> ·
  <a href="#risk-defense">账户与交易安全</a>
</p>

QuantPilot AI 是一个可以在自己电脑上运行、也可以部署到云端的开源投资研究工具，支持**美股、港股、A 股和加密资产现货**。你可以用它管理自选标的、看多周期图表与研报依据、拿历史真实交易规则反复验证策略、在模拟盘长期跟踪表现，再决定是否接入券商。

**基础研究和模拟盘无需配置券商账户，也无需购买大模型 API 即可直接使用；程序默认锁死真实资金下单，不会自动替你交易。**

<a id="showcase"></a>

![投资工作台，展示市场概览、模拟组合净值、行业涨跌和风险监控](docs/screenshots/01-dashboard.png)

<a id="features"></a>
<a id="pages"></a>

## 现在能做什么

### 1. 看盘、选股与本地数据管理
- **多市场工作台**：一键切换美股、港股、A 股和加密现货，实时显示各市场开闭盘/午休/提前收盘状态、行业涨跌和股指期货温度计。组合净值默认以**人民币（`CNY ¥`）**显示，支持 `CNY / USD / HKD` 秒切，并把“股票本身涨跌”和“汇率波动”分开算清楚。
- **跨市场选股雷达**：按估值、趋势、风险与热门主题池筛选标的；如果没有完全命中的标的，会诚实告诉你“没有命中”并给出最接近条件的备选，而不是假装报错或硬凑结果。
- **更快的本地行情库与自定义导入**：本地历史行情按年份存成轻量化列式文件（支持高精度小数），热缓存打开很快、断网也能继续查历史；支持导入导出你自己的 `CSV / Parquet` 数据做实验，但系统会自动把导入数据标为「仅限本地研究」，绝不混进正式交易信号。

### 2. 多周期图表、历史回放与「12 根 K 线方向记分卡」
- **流畅看图与多周期联动**：支持日线、4 小时、1 小时多周期切换和联动十字准星，采用 2,000 根活动窗口 + 向上万根历史拖曳懒加载机制，连续快速切标时会自动取消旧请求，防止页面串台。
- **缠论结构与订单流透镜**：提供实用/严格/敏锐三档缠论口径、预判触发监控表和 TradingView Pine v6 脚本导出；订单流面板强制标明数据来源是真实逐笔成交还是 K 线估算，绝不把估算数据当成真实盘口。
- **防“马后炮”的历史回放与方向记分卡**：在历史回放模式下，页面会亮起提示横幅并**自动锁定下单按钮**，防止误把历史点位当成现价下单；每次在图表上冻结方向判断（看涨 / 看跌 / 中性），系统都原样封存，等后续真正走满 12 根完整 K 线后再自动结算命中率，绝不删改历史记录，点击记录可直接跳回当时图表位置复盘。

### 3. AI 研报、概率参考与「弱模型拦截」
- **3 分钟结论速览**：个股研报把核心结论、主要理由、最大风险和失效条件放在最前面，每条判断都能追溯到原始数据来源；连上自己的大模型后还支持多角色正反方压力测试，不连大模型也能离线生成规则版简报。
- **带“体检卡”的预测参考**：5 年模型与 15 日相似走势走廊都自带标准体检卡（写清训练/测试时间段、样本数、校准误差和置信区间）；如果模型在样本外表现不够稳，系统会明确标成「弱优势 / 未通过」，并禁止它产生正式交易信号。

### 4. 像实盘一样苛刻的策略验证（避免自欺欺人）
- **扣真实交易成本**：回测按次日开盘成交计算，内置 A 股 T+1 / 涨跌停 / 停牌 / 整手与印花税、港股整手与双向印花税、美股与加密资产滑点及成交量上限（卖出超限时按真实流动性分批成交）；同一根 K 线同时碰到止损和止盈时，一律按最保守的**先止损**处理并统计模糊 K 线数量。
- **防过拟合全套体检**：策略要经过样本外验证、滚动窗口测试、参数高原热力图（排除只在孤立参数点好看的假策略）、千次蒙特卡洛压力测试、只增不减的实验记录本和单次密封保留集终测；受控自动研发沙箱也只能跑在白名单内，绝不能偷看未来数据、修改通过标准或擅自开启实盘。
- **后台任务队列**：回测、参数扫描和选股等耗时运算已接入本地异步任务队列，右上角抽屉可实时看进度、随时取消（取消后绝不写入半成品结果），程序意外重启也能自动清理未完成状态。

### 5. 桌面本地研究 + 云端协作同步 + 自动日报提醒
- **本地与云端清晰分工**：桌面本地研究模式专注看图、拉历史、跑回测和导入自己的数据，不碰真实券商、不重复跑云端定时任务；云端服务负责每天早上 08:00 投研邮件、每 60 秒实时监控（按「高危风控 > 确认机会 > 观察提醒」分级，行情中断会如实提示，绝不伪报“风平浪静”）。
- **版本化草稿同步与冲突对比**：自选清单、界面偏好和研究草稿支持本地与云端双向同步；如果两边改冲突了，系统会弹出左右对比窗口让你选择保留哪一边，但永远禁止用本地草稿直接覆盖云端的正式策略版本、实盘审批或风控规则；本地提交的实验成果到云端后也会由云端独立重算复核，不轻信客户端自报收益。

### 6. 模拟盘、分策略实盘授权与链上现货风控
- **多层交易安全锁**：模拟盘可免费长期演练。若接入真实券商，每个策略都必须单独走完验真并签发独立的实盘授权（限定账户、白名单标的、资金上限和有效期）；策略退役或实盘偏离预期时自动吊销授权并急停机器人。
- **异常不乱重发**：下单如果遇到券商网络超时、结果不明确，系统会立刻冻结该标的的新订单，直到通过客户端订单号与券商对账查清真实状态；撤单和部分成交并发时也按成交ID去重，绝不重复记账或丢单。
- **链上现货只查不代签**：链上 DEX 风控按「链 + 合约地址」唯一识别代币，只支持无杠杆现货检查（查流动性、滑点、税率、无限授权等六项），且只导出未签名交易草案，程序绝不触碰私钥。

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

## 开发进度总览（当前版本 `v4.5.0`）

截至 **`v4.5.0`**，从最初的网页原型到完整的**本地研究工作站 + 云端量化服务**主干能力已经全部开发完成，并通过自动安全检查、前后端接口零漂移校验、后端单元与全量黑盒端到端测试、前端构建与浏览器测试。

下面用最直白的方式说明当前每一块做到什么程度、哪些开箱就能用、哪些还需要配外部账号或在物理电脑上实测：

| 能力模块 | 现在的状态 | 说明（开箱能用什么 / 还需要什么） |
| --- | --- | --- |
| **看盘、选股、个股详情、图表与回放** | ✅ 已完成并测试通过 | 联网即可用，无需密钥。支持四市场行情、2,000/10,000 根流畅图表窗口、`1d/4h/1h` 多周期联动、历史回放自动锁单、新手 3 步可跳过引导与 390px 手机端自适应。 |
| **12 根 K 线方向记分卡、缠论与订单流** | ✅ 已完成并测试通过 | 开箱可用。判断当场冻结、走满 12 根 K 线后自动结算并支持一键跳回当时图表；订单流诚实标注真实逐笔或估算口径。 |
| **策略验真、因果因子、后台任务与提速** | ✅ 已完成并测试通过 | 开箱可用。本地列式行情库 + Polars 因子加速（1,000 标的截面因子比旧版快约 38 倍，数值误差 `0.0`）+ 回测网格提速约 4.8 倍 + 后台进度抽屉与随时取消。 |
| **AI 研报、概率预测与体检卡** | ✅ 已完成并测试通过 | 规则版简报与 5 年预测模型开箱可用；如需调用外部大模型做多角色辩论，在系统设置填入自己的 `LLM_API_KEY` 即可。弱模型自动禁止产生正式信号。 |
| **本地-云端版本化同步与实验复核** | ✅ 已完成并测试通过 | 协议、冲突左右对比界面与云端独立重算复核已全部实现并测通；实际跨设备云同步需部署云端数据库与服务。 |
| **每日投研邮件与 60 秒实时监控** | ✅ 代码与模拟测试通过 · ⚙️ 需配云端密钥 | 后台持久租约、防重发邮件重试对账、9 子系统健康总览和脱敏诊断包导出都已实现；GitHub 仓库默认不内置你的邮箱或数据库密钥，无人值守发信前需自行配置数据库与邮件服务凭据。 |
| **模拟交易、实盘风控锁与链上现货检查** | ✅ 已完成并测试通过 | 本地模拟账户开箱可用；长桥/盈透/欧易/币安实盘需用户自行填入凭据并逐个策略审批；超时自动冻结对账与链上无私钥检查已通过离线混沌故障测试。 |
| **桌面端客户端（Electron + 本地引擎打包）** | ✅ 壳代码、测试与打包流水线已完成 · 🧪 待真机实测 | 桌面端安全沙箱、单实例锁、多屏窗口恢复、本地随机令牌鉴权、零孤儿进程退出和三系统打包流程（macOS ARM64 / Windows x64 / Linux）均已就绪；**苹果 M 系列与 Windows 11 物理真机上的双击冷启、外接多屏拖拽与真机速度跑分尚未在真实物理机上点击实测**（绝不虚报，见 [验收矩阵](docs/V45_ACCEPTANCE_MATRIX_A01_A48.md)）。 |

<details>
<summary>点击展开：版本演进简史（v3.3 → v4.5）</summary>

- **`v3.3–v3.4`（基础工作台与云端底座）**：搭好四市场看盘、缠论趋势、模拟盘、券商连接、Better Auth 登录与云端免费部署底座。
- **`v3.5–v3.8`（开源量化升级与体验完善）**：换用成熟开源量化库（PyArrow、DuckDB、QuantStats、skfolio、LightGBM），加入 5 年预测、订单流透镜、人民币多币种净值、极夜深色主题、隐私遮罩、组合压力测试、Pine 双向告警与每周归因周报。
- **`v3.9–v4.0`（自动化日报与独立实时监控）**：加入按交易日历运行的 08:00 每日投研邮件与 60 秒独立实时盯盘推送。
- **`v4.1–v4.4`（可信策略验证、全站体验打磨与实盘/链上安全）**：建成不可绕过的 12 阶策略验证与受控研发沙箱，修复全站 29 项体验和数据诚实问题，补齐分策略实盘独立授权、部分成交对账与链上无杠杆现货风控。
- **`v4.5`（当前版本：桌面本地工作站 + 云端协作全面升级）**：拆分本地研究与云端运行边界，落地本机令牌隔离、分区 `float64` 行情库与 Polars/回测大幅提速、异步后台任务、版本化同步与 `409` 冲突对比、12-Bar 方向记分卡、9 子系统健康与脱敏诊断导出、超时冻结对账 OMS、Electron 桌面端壳与跨平台打包流程，以及前后端接口自动生成与零漂移门禁。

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
