# QuantPilot AI (v2.1)

<div align="center">

**AI 智能投研平台与量化投资决策闭环系统**  
*Professional AI Research, Multi-Factor Scoring, Backtesting Lab & Algorithmic Trading Execution System*

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com)
[![Next.js: 15](https://img.shields.io/badge/Frontend-Next.js%2015-black.svg)](https://nextjs.org)
[![Tailwind CSS](https://img.shields.io/badge/UI-Tailwind%20CSS-38bdf8.svg)](https://tailwindcss.com)
[![Docker Support](https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED.svg)](docker-compose.yml)

</div>

---

## 🌟 核心理念与定位 (Philosophy & Positioning)

> **"AI 负责理解市场、研究公司和解释投资逻辑；量化模型负责数据计算、因子分析和策略预测；风险管理模块负责控制仓位和投资风险；交易系统负责连接券商并辅助执行；编排层将以上四者串联为闭环。"**

QuantPilot AI 是一个面向开发者社区的开源 AI 投研与量化投资平台。它整合三大成熟开源引擎——**Vibe-Research**（投研工作台）、**Vibe-Trading**（交易代理）与 **UZI-Skill**（多视角分析引擎），补齐核心编排总线、三维评分融合、严格回测闸口与自动复盘，打造真正可运行、具备数据分析和策略验证能力的个人金融终端。

### 完整端到端投资决策闭环
```
市场数据获取 (真实美股/港股/A股) 
       ↓
数据清洗、时区转换与质量状态校验 (Realtime / Delayed / EOD)
       ↓
三维多因子量化评分 (投资价值 0-100 · 技术时机 0-100 · 风险控制 0-100)
       ↓
决策矩阵分流 (L1 风险防守退出 · L2 待复核候选 · L3 动量观察)
       ↓
纪律性交易计划生成 (Entry · Stop-Loss · Target 1 & 2 · 盈亏比 ≥ 2:1 · 1.5% 风险预算)
       ↓
前置闸口校验与策略历史回测 (MA Trend Cross · RSI Reversion · 3D Multi-Factor)
       ↓
人工审核与模拟交易执行 (Paper Trading Account · 订单与持仓追踪)
       ↓
08:00 AM 每日投研晨报与自动复盘
```

---

## 🏛️ 系统架构 (Architecture)

采用**四层整合架构**，既支持零配置自包含运行，也支持自动挂载同级上游引擎。

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Layer 1: 统一金融终端前端 (Next.js 15)                  │
│   Dashboard · Stock Detail · Screener · Strategy Lab · Signals · Settings│
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ REST / JSON
┌───────────────────────────────────▼────────────────────────────────────┐
│                  Layer 2: 决策闭环编排层 (FastAPI Backend)              │
│  - 统一金融数据网关 (MarketDataGateway + Data Quality Validator)       │
│  - 三维多因子评分融合引擎 (InvestmentScorer, TimingScorer, RiskScorer)  │
│  - 决策矩阵与计划生成器 (DecisionMatrixEngine, TradePlanGenerator)     │
│  - 08:00 AM 每日投研晨报生成器 (DailyBriefGenerator)                    │
│  - 策略回测前置闸口与事件引擎 (BacktestGate, BacktestEngine)            │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
        ┌───────────────────────────┼───────────────────────────┐
        ▼                           ▼                           ▼
┌───────────────┐           ┌───────────────┐           ┌───────────────┐
│ Vibe-Research │           │ Vibe-Trading  │           │   UZI-Skill   │
│ 投研与确定计算│           │ 28数据源与券商│           │ 66位大师评审团│
└───────────────┘           └───────────────┘           └───────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│                     Layer 4: 双模数据与基础设施层                       │
│     默认: SQLite (零配置直跑)  |  企业级: TimescaleDB + PostgreSQL 16  │
│     缓存: 内存 LRU 缓存       |  高并发: Redis 7-Alpine               │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 🖥️ 6 个核心交互页面 (Core Pages)

| 页面 | 路由 | 核心功能 |
|------|------|---------|
| **总览看板** | `/` | 全球市场指数走势（SPY/QQQ/DIA/VIX）、三级信号分流看板、模拟投资组合 NAV 监控、核心池 3D 评分表 |
| **个股深挖** | `/stock/[symbol]` | 收盘价走势图（含 MA20，手写 SVG，暂无量价 K 线）、三维评分环形图、评分依据溯源（measured / heuristic / unavailable）、规范化交易计划 |
| **选股雷达** | `/screener` | 横截面多因子筛选器（投资/时机/风险阈值滑块、P/E、动量预设）、排序导出、一键跳转深挖 |
| **策略实验室**| `/strategy` | 4 种内置策略参数调优、前置闸口检验拦截无效回测、夏普/回撤/胜率等 15+ 绩效指标、资金曲线对比 SPY |
| **信号中心** | `/signals` | L1 极高风险退出告警、L2 待复核候选（需人工复核，非买入指令）、规范化交易计划弹窗、08:00 AM 晨报全文查看 |
| **系统配置** | `/settings` | 数据源实时延迟监控、VR/VT/UZI 适配器检测、3D 评分自定义权重调节、SQLite/TimescaleDB 双模诊断 |

> 页面的**目标设计**远多于上表：完整规格见 [docs/UI_UX_DESIGN_SPEC.md](docs/UI_UX_DESIGN_SPEC.md)（12 个页面的信息架构、设计系统与验收标准）。
> 该文档区分「规范要求」与「实现状态」，当前实际覆盖 6 / 12 页，差距逐项列在其附录 A。

---

## 🎨 设计规范 (UI/UX Design Spec)

完整的产品视觉与信息架构规范位于 **[docs/UI_UX_DESIGN_SPEC.md](docs/UI_UX_DESIGN_SPEC.md)**。

内容包括：产品定位与设计原则、三栏式终端布局、12 个核心页面的详细设计、设计系统（色彩/字体/卡片/图表）、交互规范、信息可信度与可追溯性要求、以及设计验收标准。

⚠️ **阅读时请先看文档开头的说明**：该文件是**目标规范**，不是实现状态报告。代码实现到哪一步、与规范有哪些已知差距（含配色体系未统一、图表库未引入、6/12 页覆盖），全部记录在文档的 **附录 A** 中。

---

## 🚀 快速启动指南 (Quick Start)

### 方式一：本地极速启动 (Zero-config Dual Mode)

系统默认采用 **SQLite 本地数据库 + 内存缓存**，无需预装 Docker 或大型数据库即可直接运行！

#### 1. 克隆代码
```bash
git clone https://github.com/<your-username>/QuantPilot-AI.git
cd QuantPilot-AI
```

#### 2. 启动后端 (FastAPI)
```bash
cd backend
pip install -r requirements.txt
python main.py
```
> 后端服务运行于 `http://127.0.0.1:8000`，交互式 API 文档位于 `http://127.0.0.1:8000/docs`。

#### 3. 启动前端 (Next.js)
```bash
cd ../frontend
npm install
npm run dev
```
> 浏览器打开 `http://localhost:3000` 即可开始使用！

---

### 方式二：Docker Compose 生产级启动 (PostgreSQL + TimescaleDB + Redis)

```bash
docker-compose up --build -d
```
服务端口：
- **Web UI**: `http://localhost:3000`
- **REST API**: `http://localhost:8000`
- **TimescaleDB**: `localhost:5432`
- **Redis**: `localhost:6379`

---

## 🧪 自动化测试套件 (Automated Tests)

后端内置针对数据网关、3D评分、决策矩阵、策略回测闸口与 API 路由的完整单元与集成测试：

```bash
cd backend
python -m pytest -v
```
输出示例：
```
tests/test_api_endpoints.py ....                                         [ 25%]
tests/test_backtest_engine.py ...                                        [ 43%]
tests/test_data_gateway.py ...                                           [ 62%]
tests/test_decision_matrix.py ...                                        [ 81%]
tests/test_scoring.py ...                                                [100%]
============================= 16 passed in 11.84s =============================
```

---

## 🔒 数据安全与风控原则 (Security & Discipline)

1. **真实数据合规**：所有金融数据标记来源、时间戳、市场时区与质量状态；异常时明确显示不可用，**严禁使用假数据冒充真实行情**。
2. **凭据安全隔离**：券商连接密钥与 LLM API Key 统一存放于服务端环境变量或 OS Keyring，**严禁前端明文暴露**。
3. **前置闸口拦截**：回测系统内置样本量、未来函数与参数防守闸口，杜绝"带警告勉强跑出好看数字"的过度拟合现象。
4. **人工确认机制**：默认禁止未经授权的直接自动实盘下单，所有 L2 机会均生成带止损与风险预算的交易计划，需由人工确认后方可模拟执行。

---

## 📄 开源许可证 (License)

本项目采用 [MIT License](LICENSE) 开源协议。
