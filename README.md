<p align="center">
  <img src="frontend/public/images/quantpilot-app-icon.png" width="84" alt="QuantPilot AI 应用图标">
</p>

<h1 align="center">QuantPilot AI v2.1.0</h1>

<p align="center">
  <strong>面向个人研究者的本地投研工作台</strong>
</p>

<p align="center">
  <a href="#能力现状">能力现状</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#验证与已知限制">验证与已知限制</a> ·
  <a href="#技术架构与开发">技术架构与开发</a> ·
  <a href="docs/v2_architecture/RELEASE_NOTES_v2_1_0.md">发布说明</a>
</p>

QuantPilot AI 把行情回放、财报核对、策略回测和模拟记账放在同一台电脑上。你可以回到某个交易日，只用当时已披露的数据检验自己的判断。更新行情和财报需要联网，已有本地数据可离线研究。真实资金委托永久关闭。

**v2.1.0 优先支持 Windows x64，目前仅供内部测试。** 安装包未签名、未公证，自动更新关闭。Windows 人工探索性验收待完成。六个策略家族尚无一个通过全部验证（**`0/6 Validated`**）。

![今日简报工作台，按市场和事件查看变化](docs/screenshots/v2-today.png)

## 能力现状

| 功能模块 | 状态 | 说明 |
| --- | --- | --- |
| 今日简报与市场发现 | 已实现 | 查看美股、港股、A 股和加密现货的本地行情，按板块和主题浏览，用指标筛选标的。 |
| 设置与数据源 | 已实现 | “本地数据状态”按交易日核查行情，按报告期核查财报。可查看滞后、缺失或更新失败的原因。 |
| 证券研究 | 已实现 | 联动日线与 4 小时图，逐根回放，核对向美国证券交易委员会（SEC）提交的财报披露时间，查看风险指标。 |
| 策略工坊与因子实验室 | 已实现 | 比较交易成本、样本外表现和前向记录。策略验证与历史退市覆盖仍有限制。 |
| 交易机会与组合 | 已实现 | 区分观察、接近触发、已触发和过期。模拟成交、导入交易和只读快照分账展示。 |
| 实盘自动下单 | 未开放 | 数据库与运行配置双重锁定。原下单确认接口返回 `HTTP 410`。 |

## 核心功能

### 从一根 K 线回看当时的证据

在“证券研究”打开双图，按 `R` 进入回放。移动时间游标后，行情和指标只使用截止时间前可见的数据。可叠加锚定成交量加权均价、成交量分布和 [PO3 结构位](docs/PO3结构位说明.md)。日线风险面板展示尾部损失、最大回撤和波动率历史分位，样本不足时留空。

![证券研究的双图与逐根回放控制条](docs/screenshots/v2-research-replay.png)

![深色模式下的证券研究视图](docs/screenshots/v2-research-dark.png)

### 先检验假设，再看策略能否通过

“策略工坊”可将自然语言整理为研究草稿。先预演回测，查看扣费后曲线、回撤和参数变化的影响。正式验证会使用预先留出的封存样本。12 个阶段还检查数据时序、成本压力、重复试验带来的偏差和前向表现。

![策略工坊中的规则草稿、回测曲线与参数热力图](docs/screenshots/v2-strategy-workshop.png)

### 用本地研究接口复核结果

- 独立实现风险统计、市场广度、波动率锥和 Fama-MacBeth 两阶段回归。
- 按披露时间计算 6 个时点（PIT）基本面因子，对最多 10 个财年的净资产收益率做杜邦分解，检查应收、库存、利润与现金流、毛利率与杠杆等 4 类异常。
- 从国泰君安（GTJA）Alpha 191 中实现 24 个因子。日线缺少逐笔成交均价时，接口会标明使用典型价格近似。
- 本地 SQL 每次只接受一条 `SELECT`。SQLite 以只读模式打开，逐表、逐列检查权限，并限制执行时间和返回行数。

### 从观察提醒到分账复盘

“交易机会”按已收盘的 K 线判断规则是否触发，可带入证券研究页查看计划价位。历史补录与前向记录分开统计。已平仓样本不足 10 笔时隐藏胜率。

![交易机会中心的规则状态和计划价位](docs/screenshots/v2-opportunities-a09.png)

“组合”分别记录影子盘、本地模拟盘、手工导入和券商只读快照，禁止跨账本加总。可导入 CSV、比较再平衡方案并复盘原始假设。未归因成交不计入前向验证。

![分账展示与组合再平衡](docs/screenshots/v2-portfolio-books.png)

## 快速开始

准备 Python 3.12、Node.js 22 和本版源码。在仓库根目录执行对应平台的命令。已装好依赖可跳过前三行。若需要指定数据目录，请在各终端将 `QUANTPILOT_USER_DATA_DIR` 设为同一个仓库外目录。

升级现有数据库前请先备份。若旧版 `backend/.env` 设置了 `APP_VERSION`，请移除旧值，让后端读取 [VERSION](VERSION)。

**Windows x64 · PowerShell**

首次安装示例使用 Windows 的 Python 启动器。使用 uv 管理 Python 时，前两行可换为 `uv venv --python 3.12 backend\.venv` 和 `uv pip install --python backend\.venv\Scripts\python.exe -r backend/requirements.txt`。

```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm --prefix frontend ci
$env:RUNTIME_MODE = 'development'
$env:ENABLE_SCHEDULER = 'false'
$env:QP_DISABLE_STARTUP_WARMUP = '1'
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux · 源码启动方式**

```bash
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
(cd backend && RUNTIME_MODE=development ENABLE_SCHEDULER=false QP_DISABLE_STARTUP_WARMUP=1 .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000)
```

启动后端后，另开终端回到仓库根目录运行 `npm --prefix frontend run dev`。

打开 [本地工作台](http://127.0.0.1:5173/)，进入“设置与数据源”，查看“本地数据状态”。新环境可能显示缺失。要检查将要下载的范围，可在另一个终端运行以下预演，过程不联网、不写入数据。

```powershell
backend\.venv\Scripts\python.exe scripts/hydrate_local_research_lake.py --profile expanded --dry-run
```

- [数据下载工具](scripts/hydrate_local_research_lake.py)默认计划获取 24 个行情标的和 8 家公司的 SEC 财报。`expanded` 计划获取 145 个行情标的（美股 100、港股 20、A 股 20、加密现货 5）和其中 50 家公司的 SEC 财报。实际入库以下载结果为准。
- 正式下载前通过 `SEC_EDGAR_USER_AGENT` 提供名称与联系邮箱，或用 `--skip-sec` 只取行情。去掉 `--dry-run` 开始下载。可用 `--checkpoint-file` 指定仓库外的进度文件以便续传。macOS / Linux 将解释器路径换成 `backend/.venv/bin/python`。
- 行情到齐后，打开“证券研究”选择 `NVDA` 试用回放。有财报时可在“财务”中核对披露日期。

## 验证与已知限制

[前序提交 ac9b4e7 的持续集成检查（CI）](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761656)已通过后端测试、前端构建、桌面单元测试、安全扫描和六种视口的深浅主题与无障碍检查。指标、回测、账本和因子因果性也通过了独立复核。

[Windows x64 自动安装测试](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51119720182/job/157862825762)已验证本地服务自检、静默安装、启动、强制退出后的进程回收、卸载和用户数据保留。该次测试发现安装后图标不匹配。修复后，图标与产品信息必须匹配才能通过[桌面打包检查](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761655)。这些记录不代表 v2.1.0 安装包已经通过验收。

- **内部分发**　`INTERNAL_TEST_BUILD`（内部测试包）保持 `signed: false`、`notarized: false`、`auto_update_enabled: false`。可信签名证书尚未配置。
- **Windows x64**　缩放与多屏、任务栏图标、导入和长时间运行仍待[人工探索性验收](docs/v2_architecture/windows_x64_acceptance.md)。
- **macOS**　`macos-15` 托管运行器曾排队超时，[已取消的任务](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51119720182/job/157862825949)不计为通过。本版 Mac 构建与真机验收待核实。
- **策略验证**　第 11 阶段（S11）须按同一策略快照积累至少 14 个实际交易日的前向记录及 10 笔可归因的已平仓交易，目前观察期尚未完成。[影子账户工具](scripts/start_s11_shadow_forward.py)可初始化、恢复和查看进度。历史回填、回放和手工未归因成交均不计入。达到天数也不能代替其他阶段的验证。
- **退市数据**　历史成分和退市样本的完整范围未知，`survivorship_coverage_ratio: null`。研究结果保留幸存者偏差警告，仅供探索。详见[退市证券与历史成分可行性分析](docs/v2_architecture/16_delisted_pit_feasibility.md)。付费实时逐笔、期权和深度行情仍需授权并接入数据源。

## 技术架构与开发

- **桌面与前端**　[Electron 35](desktop/) 承载 [Vite 6 与 React 19](frontend/) 工作台。Windows x64 使用 NSIS 打包，未指定数据目录时优先使用 `%LOCALAPPDATA%\QuantPilot AI`。桌面构建步骤见[打包流程](.github/workflows/desktop_packaging.yml)。
- **本地服务**　[FastAPI](backend/) 读取 SQLite 与 Parquet 数据，用 Polars 分析行情。`TtlStatusCache` 让 `/api/v2/data-health` 和摘要接口共用最近一次检查结果。已移除 1.x 云端部署脚本、弃用的适配器、链上及同步模块和相关依赖。[单向远程插件](deploy/vps/README.md)默认关闭。
- **记账与信号**　Alembic 将 SQLite 迁移至 `user_version=210`。6 表不可变复式账本分别记录账户、订单、成交、现金变动、持仓批次和权益快照。A09 用 3 张表分别保存信号事件、投递记录和后续结果。
- **代码与接口**　前后端大型文件已按职责拆分。[抽象语法树（AST）检查](scripts/check_architecture_boundaries.py)约束组合优化与 Parquet 写入位置。[openapiClient.ts](frontend/src/lib/openapiClient.ts)直接使用生成的接口类型，未增加运行时依赖。应用版本由 [VERSION](VERSION) 统一管理。

[开发约定](AGENTS.md) · [架构蓝图](docs/v2_architecture/README.md) · [自动检查](.github/workflows/ci.yml) · [问题反馈](https://github.com/curtainchris233-hub/QuantPilot-AI/issues)

## 许可与风险说明

本项目采用 [MIT 许可证](LICENSE)，另见[第三方说明](NOTICE)。行情分析、研究提醒、策略信号、历史回测和模拟成交仅供个人研究，不构成投资建议，也不代表未来收益。
