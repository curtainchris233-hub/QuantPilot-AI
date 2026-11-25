# QuantPilot AI

QuantPilot AI 是一个可在自己电脑上运行的投资研究与策略验证工具，覆盖美股、港股、A 股和加密资产现货。你可以从跟踪自选开始，查看个股、检验交易规则，再用模拟账户观察结果。

![QuantPilot AI 投资工作台，展示市场概览、自选和持仓](docs/screenshots/01-dashboard.png)

[查看其他界面截图](docs/screenshots)

## 主要功能

- **看行情、选标的**。跟踪市场和自选分组，查看个股行情与财务信息，按投资价值、交易时机和风险筛选。
- **研究个股、跟踪提醒**。查看投研日报和带数据出处的个股研报，用缠论分析不同周期的走势。你可以设置价格和均线提醒，回看触发后的表现。
- **验证策略、复盘成交**。用历史行情检验交易规则，比较收益和回撤。可以继续用新行情模拟策略，也可以用本地模拟账户试单和复盘。

## 在本地运行

下载仓库代码，准备 Python 3.12 和 Node.js 22。下面两步分别在两个终端执行，每一步都从仓库根目录开始。

**启动服务。** 在 macOS 或 Linux 上使用这组命令。

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

在 Windows 上打开 PowerShell，使用这组命令。

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

**启动网页。** 在另一个终端执行以下命令。

```bash
cd frontend
npm ci
npm run dev
```

浏览器打开 [http://localhost:3000](http://localhost:3000)。首次使用可以先添加自选，在「策略实验室」用历史行情验证策略，或在「自动交易」使用本地模拟账户。

## 数据与交易

行情的覆盖范围和更新速度因市场与数据来源而异。页面会标注数据延迟或不可用的情况，美股个股页还提供期权分析。基础研报无需配置人工智能服务，接入后可补充解读。

[查看配置示例](backend/.env.example)

系统默认禁止实盘下单。接入真实账户后，可选择人工确认委托或按规则自动执行。系统会在提交前检查仓位和风险限制。可连接长桥证券、盈透证券、欧易和币安，实际可用的市场与交易功能取决于账户权限。真实资金交易可能亏损，历史与模拟结果仅供研究参考。

[许可证](LICENSE)
