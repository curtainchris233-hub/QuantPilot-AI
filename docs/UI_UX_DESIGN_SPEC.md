# QuantPilot AI — Professional FinTech Terminal UI/UX Design Specification

> **文档性质**：设计规范（Design Specification），描述产品的**目标视觉与信息架构**。
> **不是**实现状态报告。当前代码实现到哪一步，见文末 [附录 A：实现状态对照](#附录-a实现状态对照)。
> **版本**：Spec v1.0 · 2026-11-18

---

## 01. 产品定位与设计目标

### 产品定义

QuantPilot AI 是一个开源的 AI 投研与量化投资编排平台（AI Investment Research & Quantitative Trading Orchestration Platform）。

平台整合三个核心引擎：

1. **Vibe-Research**：AI 投研工作台，负责市场研究、公司分析、基本面研究与投资逻辑构建。
2. **Vibe-Trading**：交易代理，负责交易策略、交易计划、券商连接与辅助执行。
3. **UZI-Skill**：多视角分析引擎，通过多个分析视角交叉验证投资逻辑。

在此基础上补建：

4. **ML Prediction Engine**：机器学习预测引擎，负责特征工程、模型训练、市场预测与概率评估。
5. **Decision Orchestration Engine**：决策编排引擎，负责整合研究、评分、预测、风险控制、交易信号和复盘反馈。

### 核心工作流

```
Research → Scoring → Prediction → Signal → Risk Management → Trading → Review
```

核心理念：

- **AI** 负责理解市场、研究公司和解释投资逻辑。
- **Quantitative Models** 负责数据计算、因子分析和策略预测。
- **Risk Engine** 负责控制仓位和投资风险。
- **Trading Engine** 负责连接券商并辅助执行。
- **Orchestration Engine** 将所有模块串联成可验证、可追溯的闭环。

**设计目标**：让用户在一个统一的专业金融终端中完成从市场研究到交易决策的完整流程。

### 产品设计原则

| 原则 | 含义 |
|---|---|
| **Professional** | 专业机构级金融产品质感 |
| **Data-driven** | 数据优先，而不是装饰优先 |
| **Explainable** | 所有投资结论必须有证据和解释 |
| **Traceable** | 每个信号都能追溯数据、模型、策略与版本 |
| **Actionable** | 研究结论能够转化为可执行交易计划 |
| **Risk-first** | 风险管理始终优先于收益预测 |
| **Modular** | 模块独立，支持后续扩展新的 AI 引擎与量化策略 |

---

## 02. 整体视觉设计方向

### 风格定义

**Professional Light FinTech Dashboard + Institutional Quantitative Trading Terminal + Modern AI SaaS**

参考设计语言：

| 参考对象 | 借鉴的部分 |
|---|---|
| AInvest | 模块化金融数据布局、三栏式仪表盘 |
| TradingView | 专业图表、技术分析与行情展示 |
| Bloomberg Terminal | 信息密度、金融数据组织和专业研究体验 |
| Linear | 简洁导航、交互细节与现代 SaaS 设计 |
| Stripe Dashboard | 数据卡片、图表与指标排版 |

> **注意**：仅参考设计语言，**不直接复制**其他产品的 UI。

### 视觉关键词

Modern FinTech · Professional Trading Terminal · Light Mode · Data-Dense Dashboard · Minimalist UI · Modular Cards · Institutional Research Platform · AI Analytics · Quantitative Finance

### 整体视觉要求

采用**白色背景、浅灰色辅助区域、蓝色品牌强调色**。整体干净、专业、克制。

**不要**使用传统金融软件过时的复杂界面，也不要使用过度炫酷的 AI 科技风格。

**不要**采用大面积玻璃拟态、霓虹渐变、深色背景和夸张阴影。

---

## 03. 全局页面布局

采用**三栏式金融终端布局**。

### A. 顶部导航栏 Top Navigation

固定顶部，建议高度 **56–64px**。

- **左侧**：QuantPilot AI Logo · 全局股票搜索框 · 快捷命令入口
- **中间**：Dashboard · Research · Markets · Strategies · Portfolio · Trading
- **右侧**：市场状态 · 通知中心 · 数据更新时间 · 用户账户 · 系统设置

### B. 左侧导航栏 Sidebar

建议宽度 **210–230px**。采用图标 + 文字的垂直菜单，分组组织功能。

```
1. Overview
   └─ Dashboard / Daily Briefing

2. AI Research
   └─ AI Research Workspace / Multi-Agent Analysis / Company Research
      / Industry Analysis / Research Library

3. Quantitative Analysis
   └─ Factor Analysis / Multi-Factor Scoring / ML Predictions
      / Stock Screener / Watchlist

4. Trading
   └─ Trading Signals / Trading Plans / Strategy Marketplace
      / Backtesting / Execution Center

5. Portfolio & Risk
   └─ Portfolio Overview / Holdings / Risk Monitor / Performance Attribution

6. Review
   └─ Trade Journal / Strategy Review / AI Feedback

7. System
   └─ Data Center / Model Management / Engine Orchestration
      / System Logs / Settings
```

### C. 中央工作区 Main Workspace

占据主要屏幕空间。使用 **12-column Grid** 布局，模块可以跨越不同列宽。不同功能以独立卡片呈现，支持模块化组合。

### D. 右侧信息栏 Right Sidebar

建议宽度 **280–320px**，支持折叠。展示：

Market Watch · Personal Watchlist · Important Alerts · Active Signals · Portfolio Risk · Engine Status

---

## 04. 核心页面设计

### PAGE 01 — Dashboard 总览驾驶舱

用户进入平台后的首页。设计要求：**一屏快速了解市场、投资机会、风险和系统运行状态**。

**① 顶部市场概览**

S&P 500 · Nasdaq 100 · Dow Jones · Russell 2000 · VIX · US 10Y Treasury Yield · DXY · Bitcoin

展示：当前价格、涨跌幅、迷你走势图、市场状态。

**② AI Daily Briefing**

醒目的 AI 投研日报模块，包含：

- 今日市场核心结论
- 宏观环境分析
- 市场风格变化
- 行业轮动
- 重点投资机会
- 主要风险事件
- AI 投资观点及置信度

提供 `View Full Report` 入口。

**③ Investment Opportunities**

展示当前最值得关注的 3–5 个股票机会。每张卡片包含：

股票代码与公司名称 · 当前价格 · 涨跌幅 · Investment Score · Timing Score · Risk Score · ML Prediction · 当前信号等级 · 投资逻辑摘要

**④ Trading Signals**

展示最新交易信号：

- **L1**：风险退出与止损提醒
- **L2**：正式交易机会
- **L3**：观察信号

**⑤ Portfolio Overview**

总资产 · 持仓市值 · 当日盈亏 · 累计收益 · 现金比例 · 最大回撤 · 当前风险敞口

**⑥ System Health**

Vibe-Research · Vibe-Trading · UZI-Skill · ML Engine · Data Pipeline · Orchestration

使用**绿色 / 黄色 / 红色**状态指示灯。

---

### PAGE 02 — AI Research 投研工作台

整个系统的核心研究界面。布局：**左侧研究对象列表 + 中央研究内容 + 右侧 AI 分析面板**。

**① Company Overview**
公司基本信息 · 行业分类 · 市值 · 财务指标 · 估值水平 · 股价表现

**② Fundamental Research**
收入增长 · 毛利率 · 净利润 · 自由现金流 · ROE · 资产负债表 · 估值分析

**③ Investment Thesis**
投资逻辑 · 核心竞争优势 · 成长驱动力 · 行业催化剂 · 潜在风险 · 反方观点

**④ Multi-Agent Analysis**

采用多个 AI 分析角色，展示不同角色的独立观点、证据和争议：

| 角色 | 职责 |
|---|---|
| Bull Analyst | 看多分析师 |
| Bear Analyst | 看空分析师 |
| Fundamental Analyst | 基本面分析师 |
| Quant Analyst | 量化分析师 |
| Macro Analyst | 宏观分析师 |
| Risk Manager | 风险管理分析师 |

**⑤ Research Evidence**
信息来源 · 数据发布日期 · 数据更新时间 · 引用链接 · 可信度 · 分析版本

> **强调**：AI 输出必须区分**事实**、**推断**和**观点**。

---

### PAGE 03 — Quantitative Scoring 多因子评分

**核心原则**：投资价值、交易时机、风险**必须独立评分**，不能简单合并成一个模糊分数。

**Investment Value Score**：估值 · 盈利质量 · 成长性 · 现金流 · 竞争优势

**Timing Score**：趋势强度 · 动量 · 技术形态 · 成交量 · 波动率 · 市场环境

**Risk Score**：波动风险 · 回撤风险 · 财务风险 · 估值风险 · 流动性风险 · 宏观风险

使用**仪表盘、进度条、因子贡献图和雷达图**。提供因子权重、历史评分变化和评分依据。

---

### PAGE 04 — ML Predictions 机器学习预测

展示机器学习模型的预测结果：

- **短期**：3–20 个交易日
- **中期**：1–6 个月（**首期重点突出**）
- **长期**：6–36 个月

展示内容：

预测方向 · 预测概率 · 预期收益区间 · 预测波动区间 · 模型置信度 · 历史预测准确率 · 模型版本 · 特征重要性 · 模型训练时间 · 数据截止时间

提供真实价格与预测价格对比图。

> **强调**：预测是**概率性结果**，不能将模型输出展示为确定性收益承诺。

---

### PAGE 05 — Trading Signals 交易信号中心

专业金融终端式信号列表。

**三级信号**：

- **L1 — 高优先级风险提醒**：止损触发 · 风险退出 · 交易计划失效 · 重大风险事件
- **L2 — 正式交易机会**：量化买入信号 · 交易计划触发 · 重要投资机会
- **L3 — 日常观察**：评分变化 · 趋势变化 · 候选股票变化 · 观察池更新

每个信号包含：股票代码 · 信号类型 · 信号等级 · 触发时间 · 参考价格 · 触发条件 · 量化证据 · AI 解释 · 风险检查结果 · 信号有效期

支持筛选、排序、搜索和信号历史查询。

---

### PAGE 06 — Trading Plans 交易计划

专业交易计划卡片。每个交易计划**必须**包含：

股票代码 · 交易方向 · 策略名称 · 投资周期 · 入场触发条件 · 参考入场价格区间 · 止损价格 · 第一止盈目标 · 第二止盈目标 · 预期盈亏比 · 风险预算 · 建议仓位 · 仓位上限 · 计划有效期 · 失效条件 · 信号证据 · AI 分析解释

提供交易计划**版本管理**。使用可视化价格区间图展示 Entry / Stop Loss / Take Profit。提供 Paper Trading 和 Live Trading 状态区分。

> **强调**：真实交易执行**必须**经过用户确认，不能把 AI 预测直接变成自动下单。

---

### PAGE 07 — Strategy Marketplace 策略中心

以卡片形式展示策略。每张卡片包含：

策略名称 · 策略类型 · 适用市场 · 投资周期 · 年化收益 · Sharpe Ratio · Maximum Drawdown · Win Rate · Profit Factor · 回测区间

提供：策略预览 · 参数设置 · 回测 · 加入策略库 · 策略比较

---

### PAGE 08 — Backtesting 回测工作台

专业量化回测界面。

- **左侧**：策略选择 · 股票池 · 回测时间 · 初始资金 · 交易成本 · 滑点 · 参数设置
- **中央**：净值曲线 · 基准对比 · 回撤曲线 · 月度收益热力图 · 交易分布
- **底部**：交易记录 · 每笔交易盈亏 · 持仓周期 · 买卖信号 · 回测日志

**关键指标**：CAGR · Sharpe Ratio · Sortino Ratio · Maximum Drawdown · Win Rate · Profit Factor · Calmar Ratio

---

### PAGE 09 — Portfolio & Risk 投资组合与风险管理

展示真实投资组合状态。

**核心内容**：总资产 · 持仓分布 · 行业配置 · 股票权重 · 现金比例 · 盈亏变化 · 组合收益曲线

**Risk Monitor**：最大回撤 · 波动率 · Beta · 集中度 · 行业敞口 · 相关性 · 单一持仓风险 · 组合 VaR（**注明计算口径**）

支持风险预警和仓位建议。

---

### PAGE 10 — Trade Journal 交易复盘

形成完整的投资决策反馈闭环。

**记录**：原始投资逻辑 · 交易计划版本 · 实际入场价格 · 实际出场价格 · 实际盈亏 · 计划执行偏差 · 交易前后的风险评估 · AI 复盘总结 · 策略表现归因

通过历史交易数据分析：

- 哪类策略更有效
- 哪类市场环境更适合
- 哪些因子具有预测价值
- 哪些交易错误反复发生

将复盘结果**反馈给研究和策略优化模块**。

---

### PAGE 11 — Engine Orchestration 引擎编排中心

> 这是 QuantPilot AI 区别于普通投资分析网站的核心模块。

设计一个**可视化的工作流编排界面**，展示完整链路：

```
Market Data
    ↓
Vibe-Research
    ↓
UZI-Skill Multi-Agent Analysis
    ↓
Quantitative Scoring
    ↓
ML Prediction Engine
    ↓
Signal Generation
    ↓
Risk Management
    ↓
Vibe-Trading
    ↓
Broker Execution
    ↓
Trade Review
```

每个节点展示：引擎名称 · 运行状态 · 输入数据 · 输出结果 · 执行时间 · 运行日志 · 错误信息

支持查看执行链路、任务状态和节点依赖。

> **重点强调**：每个决策节点**均可追溯**。

---

### PAGE 12 — Data Center 数据中心

展示系统数据来源与数据质量。

**数据类别**：股票行情 · 财务数据 · 宏观数据 · 新闻数据 · 机构持仓 · 技术指标 · 历史数据 · 特征数据

**展示字段**：来源 · 更新时间 · 覆盖范围 · 缺失率 · 数据状态 · 数据质量检查结果

提供数据源管理、更新日志和异常提醒。

---

## 05. 设计系统 Design System

### 色彩规范

**页面背景**

| Token | 值 |
|---|---|
| Main Background | `#FFFFFF` |
| Secondary Background | `#F8FAFC` |
| Sidebar Background | `#FFFFFF` |
| Card Background | `#FFFFFF` |

**文字**

| Token | 值 |
|---|---|
| Primary Text | `#111827` |
| Secondary Text | `#64748B` |
| Muted Text | `#94A3B8` |

**品牌色**

| Token | 值 |
|---|---|
| Primary Blue | `#2563EB` |
| Light Blue | `#EFF6FF` |
| Active Blue | `#1D4ED8` |

**金融颜色**

| Token | 值 |
|---|---|
| Bullish Green | `#00A870` |
| Bearish Red | `#EF4444` |
| Warning Orange | `#F59E0B` |
| Neutral Gray | `#94A3B8` |

**边框**

| Token | 值 |
|---|---|
| Border | `#E5E7EB` |
| Divider | `#F1F5F9` |

### 字体

优先：`Inter` · `Inter Tight` · `Roboto` · `PingFang SC` · `system-ui`

| 层级 | 字号 |
|---|---|
| Page Title | 22–26px |
| Section Title | 15–17px |
| Card Title | 14–15px |
| Body | 13–14px |
| Table | 12–13px |
| Caption | 11–12px |

### 卡片

- 圆角：8–12px
- 边框：1px
- 阴影：极弱或无
- Padding：12–16px
- 间距：12–16px

### 图表

使用专业金融图表组件。推荐：

| 库 | 用途 |
|---|---|
| TradingView Lightweight Charts | K 线和行情图 |
| ECharts | 统计分析和量化图表 |
| Recharts | 常规数据可视化 |

图表**必须**支持：Hover Tooltip · 时间范围切换 · 数据缩放 · 多指标叠加 · 图例控制

---

## 06. 交互设计规范

1. 所有模块支持**独立加载**。
2. 表格支持**排序、筛选、分页**。
3. 卡片支持 **Hover** 状态。
4. 重要数据支持**点击下钻**。
5. 图表支持**时间周期切换**。
6. 所有重要指标支持**查看计算口径**。
7. AI 结论支持**查看原始证据**。
8. 交易信号支持**查看完整生成链路**。
9. 支持**全局搜索**股票代码和公司名称。
10. 支持**自选股与观察池管理**。
11. 支持**通知中心和历史提醒**。
12. 支持 **Loading / Empty / Error / Stale Data** 等状态。

> 所有涉及**交易执行**的操作必须有明确的确认流程。

---

## 07. 信息可信度与可追溯性

这是金融产品区别于普通 AI 聊天应用的重要设计要求。

每个重要分析结果都**必须**能够显示：

数据来源 · 数据时间戳 · 模型名称 · 模型版本 · 策略版本 · 计算时间 · 预测周期 · 置信度 · 证据链接

**严格区分**以下六类信息：

| # | 类型 | 说明 |
|---|---|---|
| 1 | Historical Fact | 历史事实 |
| 2 | Current Market Data | 当前市场数据 |
| 3 | Model Prediction | 模型预测 |
| 4 | AI Interpretation | AI 解读 |
| 5 | Trading Signal | 交易信号 |
| 6 | User Decision | 用户决策 |

> **不允许**将预测结果、AI 推断和真实市场事实混在一起。

---

## 08. 技术实现与组件规范

采用组件化设计。推荐技术栈：

React / Next.js · TypeScript · Tailwind CSS · shadcn/ui · Lucide Icons · TradingView Lightweight Charts · Apache ECharts

组件需要具备：统一设计 Token · 统一颜色规范 · 统一间距规范 · 统一交互行为 · 可复用 · 可扩展

**桌面端优先设计**，目标分辨率：

- 1920 × 1080
- 1600 × 900
- 1440 × 900

同时适配平板和移动设备。

---

## 09. 设计验收标准

最终 UI **必须**满足：

1. 看起来像真正的专业金融投研平台，而不是普通后台管理系统。
2. 首页能快速了解市场、投资机会、风险和系统状态。
3. AI 研究、量化评分、ML 预测和交易信号有明确的信息层级。
4. 交易计划可以直接关联对应的研究结果和信号。
5. 所有重要结果可以追溯到原始数据和模型版本。
6. 风险管理模块具有足够的视觉权重。
7. 各个引擎的运行状态和工作流清晰可见。
8. 保持较高的信息密度，但不能牺牲可读性。
9. 所有页面使用统一设计系统。
10. **不得只制作静态装饰页面**，交互逻辑需要能够对应真实业务流程。

**最终目标**

打造一个具有机构级专业感、现代 AI 产品体验和完整量化投资工作流的开源金融科技平台。

> QuantPilot AI 不应该只是一个展示股票行情的网站，而应该成为一个真正能够完成
> `Research → Analyze → Score → Predict → Decide → Execute → Review`
> 的 AI 投研与量化交易编排系统。

---

# 附录 A：实现状态对照

> **这一节是诚实的进度说明，不是承诺。** 规范描述目标，本节描述现状。
> 核对时间：2026-11-25 · 代码基线 `feat/glacier-glass-ui-redesign`（Glacier Glass 冰川玻璃全站视觉与交互重构）

## A.1 页面覆盖：10 / 12（全链路 AI 投研 → 策略验证 → 影子盘 → 自动交易机器人 → 复盘闭环）

| 规范页面 | 当前路由 | 状态 |
|---|---|---|
| PAGE 01 Dashboard（跨市场工作台） | `/` | ✅ 已实现（12 列 Glacier Glass Bento 看板：AI 每日投研冰川横幅 + 市场概览 3 卡 + 真实模拟组合净值/持仓/交易 + AI 三维评分半环仪表盘 + 投资机会观察表 + 真实风险监控半环 + 美股 8 行业 SPDR ETF 等权热力图 + 去重 L1/L2 计划 + 实时快讯影响分析 + AI 今日要点 + TrustPanel 质量状态条） |
| **新增：K 线趋势工作台（缠论 + 共振 + 回放）** | **`/trend`** | **✅ 已实现（冰川玻璃配色缠论分型/笔/线段/中枢画线 + 密集视图防重叠分型裁剪与圆角磨砂标签 + 周/日/60m 多空共振 + 自动入场/止损止盈 + 一键送入风控交易队列 + 零未来函数回放 + 自选新变化监测）** |
| **PAGE 09 Portfolio & Risk（自动交易中心）** | **`/trading`** | **✅ 已实现（本地模拟/OKX/币安/长桥/IBKR 统一接入 + Fernet 静态加密凭证 + 三档资金安全模式 + 硬风控闸门与一键 Kill-Switch + 首屏可见可组合保护锁 + 委托审计流 + Tab 4 影子盘墓碑 + Tab 5 自动机器人与 AI Veto + Tab 6 交易复盘）** |
| **PAGE 02 AI Research** | **`/research`** | **✅ 已实现（确定性十维证据链简报 + 魔鬼代言人/6个月事前验尸论点压力测试 + 可选自定义 OpenAI/Anthropic 兼容 LLM 深度解读）** |
| PAGE 12 Data Center（部分） | `/settings` | ✅ 已实现（数据源健康 + 适配器 + LLM 配置 + Webhook 异动推送 + 评分权重） |
| PAGE 03 Quantitative Scoring | `/screener` · `/stock/[symbol]` | ✅ 已实现（`measured_v2` 三维评分 + 因子可视化拆解 + provenance + 个股页 `市值 / PE(TTM) / PB` 由实测财报字段补全） |
| PAGE 05 Trading Signals | `/signals` | 🟡 部分实现（L1/L2/L3 分组 + 日报，无复杂筛选/排序/历史归档查询） |
| **PAGE 08 Backtesting（策略实验室）** | **`/strategy`** | **✅ 已实现（3 Tab 策略验证：缠论零未来函数策略 & RSI+EMA 共振计分卡、冷静期/追踪止损/T1分批止盈、95% VaR/CVaR 与回撤修复统计、Walk-Forward 样本外检验、多标的扫描 + Ledoit-Wolf 风险平价/最小方差配仓、一键部署零资金影子盘）** |
| PAGE 06 Trading Plans | `TradePlanModal` · `/trend` · `/trading` | ✅ 已实现（弹窗模拟盘下单 + `/trend` 结构化计划带 + `/trading` 待人工确认队列） |
| PAGE 04 ML Predictions | — | ❌ 未实现（后端无 ML 预测引擎） |
| PAGE 07 Strategy Marketplace | — | ❌ 未实现（仅策略下拉列表） |
| **PAGE 10 Trade Journal** | **`/trading?tab=journal`** | **✅ 已实现（FIFO 闭环盈亏配对 + 实测成交滑点 bps + 止盈/止损归因拆解 + Recharts 累计盈亏曲线 + 入场结构与 Veto 快照 + 一键周期复盘教练）** |
| **PAGE 11 Engine Orchestration** | **`/trading?tab=bots` · `?tab=shadow`** | **✅ 已实现（零资金影子盘与 Mortality Engineering 淘汰引擎 + 多标的自动交易机器人 Runner + Dry-Run 试跑 + AI 黑天鹅与魔鬼代言人 Veto 过滤器 + Kill-Switch 自动暂停联动）** |

## A.2 布局：顶部磨砂工具栏 + 左侧可折叠冰川导航栏 + 12 列主区栅格

| 规范要求 | 当前实现 | 差异 |
|---|---|---|
| 顶部导航栏 56–64px | **60px 粘性冰川磨砂顶栏**（品牌趋势曲线 Logo + 快捷跳转白胶囊/蓝底线 + `⌘K` 全局搜索下拉 + 实时结构变动与待审单通知中心 + 通透/清晰玻璃模式切换 + 当前交易模式胶囊） | ✅ 完全对齐 |
| 左侧 Sidebar 210–230px | **220px 展开态 ↔ 68px 折叠图标栏**（`768–1279px` 默认自动折叠、持久化 `localStorage`，底部含淡化冰湖插画与实时 `/api/settings/health` 系统状态卡；`<768px` 自动切换为 44px 触控顶栏 + 支持 Esc 抽屉） | ✅ 完全对齐 |
| 中央工作区 | 首页 12 列 Bento（7+5 / 5+4+3 / 4+4+4）、`/trend` 三栏（`288px + 1fr + 336px`） | ✅ 按各工作台信息密度优化，全视口零横向溢出 |

## A.3 色彩：Glacier Glass（冰川玻璃拟态 + 轻拟态）设计令牌体系

| Token | Glacier 规范目标 | 当前实现值 | 状态 |
|---|---|---|---|
| 页面底色 / 渐变 | `#E9F2FC` / `#DCEBFA → #EAF5FC → #F5F9FD` | CSS `--glacier-bg-0..2` + 晨间冰青/蓝紫柔光径向渐变 | ✅ |
| 玻璃面板 / 密集表 | `rgba(255,255,255,.76)` / `.88` | `.glass-card` (`.76`) / `.glass-card-dense` (`.89`) + `blur(20px) saturate(116%)` + `@supports not` 实色回退 | ✅ |
| 主文字 | `#112440` | `#112440`（`ink`） | ✅ |
| 次文字 / 辅助文字 | `#465E7C` / `#657C96` | `#465E7C`（`muted`）/ `#5A728D`（`subtle`，WCAG AA ≥ 4.5:1） | ✅ |
| **品牌主蓝** | **`#2486EC`** | **`#2486EC`（`accent`）+ 主按钮渐变 `#45B9F5 → #2474E9` + 辅助青 `#26C9BF`** | ✅ |
| 浅品牌底 | `#E4F2FE` | `#E4F2FE`（`accentSoft`） | ✅ |
| 正收益（美股默认） | `#13834F` | `#13834F`（`positive`） | ✅ |
| 负收益 | `#D74459` | `#C73249`（文字 AA 对比）/ `#D74459`（图表线与色块） | ✅ |
| 待复核 / 警告 | `#B86A15` | `#A15B0E`（`caution`，AA 对比） | ✅ |
| 边框与分隔线 | `rgba(255,255,255,.88)` / `rgba(98,132,169,.13)` | `--glacier-border` / `--glacier-divider` | ✅ |

## A.4 字体：Inter + 中文系统无衬线 + `tabular-nums`

- 已通过 `next/font/google` 正式加载 **`Inter`**（`400/500/600/700`，CSS 变量 `--font-inter`），搭配 `PingFang SC` / `Microsoft YaHei` / `Noto Sans SC`
- 全局数值采用 `tabular-nums`，金融金额与涨跌幅右对齐
- 完整字号层级：`micro` 11px / `label` 12px / `body` 13.5px / `h3` 16.5px / `h2` 21px / `h1` 26px

## A.5 图表：TradingView Lightweight Charts + Canvas 缠论叠加层 + Recharts + Glacier 仪表盘

- 已接入 `lightweight-charts`（交互式 OHLC K 线 + 成交量柱 + MA5/MA20/MA60 均线 + **`ChanlunChart` 双窗格同步 MACD(12,26,9) 与 HiDPI Canvas 缠论画线层**：全面对齐冰川蓝/青/红绿配色，新增密集 K 线防重叠分型裁剪与圆角磨砂标签，绘制分型、实线确认笔/虚线当下笔、特征序列线段、`[ZD, ZG]` 中枢框、`1B..3S` 买卖点、入场区间阴影带与历史回放半透明未来验证 K 线）
- 已接入 `recharts`（首页组合净值 `PortfolioPerformanceCard` 蓝青面积图、三维评分因子拆解 `ScoreBreakdownChart`、策略回测资金曲线 `BacktestEquityChart`、复盘累计盈亏 `TradeJournalPanel`，严格遵守 `connectNulls={false}` 与降级基准不绘制防线）
- 轻量 SVG 组件：`Sparkline`（保留 `null` 断线语义）、`ScoreGauge`（225° 蓝青渐变半环仪表盘）、`RiskGauge`（225° 语义风险半环仪表盘）

## A.6 组件库：Glacier Glass 自研金融原语库

- 基于 `src/components/ui.tsx` + `GlacierArtwork.tsx` + `PortfolioPerformanceCard.tsx` + `SectorHeatmapCard.tsx` 统一封装：
  - `Card` / `GlassCard`（含密集表格态 `dense`）、`CardHeader`（默认蓝青渐变细竖条）、`Button` / `GlassButton`、`SegmentedTabs`、`Badge` / `QualityBadge` / `DataQualityBadge`、`Pill` / `StatusPill`、`Sparkline`、`ScoreGauge`、`RiskGauge`、`Metric`、`Notice`、`EmptyBlock`、`ErrorBlock`、`LoadingBlock`、`TableWrap` / `FinancialTable`、`Th`、`Td`、`PageHead`、多币种（`USD / HKD / CNY`）格式化工具
  - `GlacierHeroBackdrop` / `GlacierSidebarBackdrop` / `GlacierCardWatermark`（轻量化 WebP 插画 17 KB / 3.2 KB + `useId()` 隔离 SVG 渐变，支持 `prefers-reduced-motion` 与高清晰度模式切换）
- 后端新增真实 `GET /api/market/sectors?period=1d|5d|1m`（8 只美股 SPDR 行业 ETF 等权矩阵，真实涨跌幅与显式 `available: false` 降级）


## A.7 规范第 07 节（六类信息区分）：前后端全闭环已落实

| 要求 | 状态 |
|---|---|
| 区分历史事实 / 当前市场数据 | ✅ 每处数据带 `quality_status`（含 `EOD`）与 `asOf` 时间戳，支持美/港/A 股多币种 |
| 区分模型预测 | ⛔ 无 ML 预测引擎，无可区分内容 |
| 区分 AI 解读 | ✅ 前后端全闭环上线：独立 AI 研报中心 `/research`（`GET /api/research/{symbol}`）+ 首页/个股快讯「影响分析」抽屉（`POST /api/intelligence/analyze-event`），严格分层展示「新闻/实盘事实」「量化推断」「证伪条件」「证据链 `[E1]..[En]`」与可选「AI 深度解读」（未配 Key 时显式退化为免费规则化证据简报，`ai_interpretation=null`） |
| 区分交易信号 | ✅ L1/L2/L3 分级，且 `/trend` 缠论 `1B..3S` 买卖点与智能双模结构计划均明确附带触发条件与证伪条件 |
| 区分用户决策 | ✅ 所有下单需在弹窗中人工确认，`UNAVAILABLE`/`NO_EQUITY`/`TOO_SMALL` 禁用提交 |
| 评分可追溯 | ✅ 投资评分已升级至 `measured_v2`（真实 22 项财报指标 + 确定性技术指标 + UZI 意见一致性与估值消化），`provenance` 动态展示 `factor_status` / `measured_inputs` / `heuristic_components` / `unavailable_inputs` / `assumptions` / `limitations` |

## A.8 已实现但规范未要求的

这些是当前实现的**额外保证**，不来自规范但值得保留：

- **`Sparkline` 的 `null` 断线语义**：缺失点必须断笔，不可插值为 0；数据点 < 2 时画虚线基线而非假平线
- **`usablePrice()` 单点判定**：`price <= 0` 或 `quality_status === UNAVAILABLE` 时整块不渲染任何价格数字（避免后端 `0.0` 被渲染成 `$0.00`）
- **降级基准不绘制**：`benchmark.source === BUY_AND_HOLD_SELF` 时一条基准线都不画，因为那不是真实指数
- **screener UNAVAILABLE 行显示 `—` 而非 `0`**
- **`/trend` 历史回放零未来函数铁律**：回放截断模式严格只将 `bars[:cutoff_index + 1]` 送入缠论几何引擎与高周期共振计算，绝不偷看未来 K 线；A 股等免费源缺失 `60m` 时诚实披露并降级为 `月 + 周 + 日` 三级共振
- **自选监测「新变化才提醒」**：基于结构状态指纹（`trend_monitor_states`）差量比对，相同结构重复扫描绝不刷屏，且 Webhook URL 全链路脱敏存储与回显
- **生产级交易加固铁律（PR #8）**：采用 `Decimal` 跨市场手数与价差量化器（强制 A 股 100 股整数手 + T+1 卖出校验、港股 HKEX 阶梯价差、加密现货 `MIN_NOTIONAL >= \$10`）、分级回撤「先 `-5%` 半仓、再 `-10%` 急停」、总仓位与 20 日均量（ADV）上限、交易所未结委托权威对账与 `SEMI_AUTO` 待审单 TTL 自动过期、Freqtrade 式可组合保护锁（`StoplossGuard` + `LowProfitSymbolGuard`）以及基于实盘 `t-stat` 的 Scorecard 动态配权乘数

### 判据：如何识别一个 `0` 是不是「缺失」哨兵

> **不能用「字段类型 + 值的大小」判断，只能用「这个值是否被构造出来表示缺失」判断。**
> 前者是模式匹配，后者必须去读产生它的那段代码。

这个区别在本项目里造成过两次方向相反的险情：

| 字段 | 表面看 | 实际 | 正确的防法 |
|---|---|---|---|
| `plan.suggested_shares` | 股数类字段，`0` 像是哨兵 | 历史上 `plan_generator.py:125` 在 `TOO_SMALL` 分支曾返回字面量 `0` 表示算不出（现已统一为 `None`） | 后端统一返回 `None`，前端保留 `> 0` 防线并显示「不足 1 股」 |
| `plan.max_risk_dollars` | 金额类字段，`0` 像是哨兵 | `plan_generator.py:104` `equity * (risk_budget_pct / 100.0)` **无条件计算**，小账户下 `$5.00` 是真值 | **不能**加闸门，否则把真实数字说成「不可用」 |

两者字段类型相同、值域相同，唯一的区别是**产生它的代码路径**。

> **把真数字说成没数字，和编造数字是同一类错误。** 两个方向都要防。

同源的错误模式：用表面共存的属性推断因果，而不去看真正的机制。
（例：曾用「多选一 vs 有/无」推断 `aria-controls` 是否该条件化，但真正的判据是**idref 是否指向当前必然存在的元素**。）

## A.9 已知未修

### ⚠️ 已知缺陷 · 待修

当前无已登记未修阻断缺陷。

> **历史已修记录（核对基准：Phase 1）**：
> - `Navbar.tsx:270`：抽屉关闭时悬空 `aria-controls="mobile-nav"` 已在 `1a40525` 修复为条件化引用（判定规则仍长期有效：目标条件挂载时，引用必须同样条件化）。
> - `gateway.py` / `scoring/fusion.py` / `scoring/risk.py`：`^VIX` 缺失时不再用 `0.0` 或编造的 `18.0` 推导 `market_regime` 与 `systemic_risk`，统一返回 `None` 并在 `provenance.unavailable_inputs` 披露中性 50 分处理。
> - `plan_generator.py`：`TOO_SMALL` 分支的 `suggested_shares` 与 `estimated_allocation` 已与 `UNAVAILABLE`/`NO_EQUITY` 统一改为 `None`，保留真实的 `max_risk_dollars`。

### 其余低风险项（设计取舍或既有行为，可接受）

| 项 | 说明 | 影响 |
|---|---|---|
| `Pill` 缺 `whitespace-nowrap` | 极窄容器下中文胶囊可能折成两行 | 视觉小瑕疵 |
| screener 10 列表 `md`~`lg` 横向滚动 | `overflow-x-auto` 设计内行为 | 非破版 |
| `QualityBadge` 数据列宽跳变 | 该列随数据宽度变化约 22px | 列抖动，`nowrap` 已防折行 |
| 两个 tablist 无方向键切换 | 改造前既有，APG 建议项非必须 | 键盘可用性小缺口 |
| 状态块对比度 | `QualityBadge` 时间戳 `opacity-90` 在 caution/accent/neutral 三档为 3.66–3.94，未达 WCAG AA 4.5:1 | 可读但非理想。已在代码注释中记录测量数据与决策依据（`opacity-70` 会让五档全部低于原值，方向是反的） |

---

## 附录 B：如何使用本规范

1. **作为目标，不作为现状**：A 节之外的任何描述都应理解为「应当如此」，而非「已经如此」。
2. **新增页面前先核对 A.1**：避免重复实现规范已列但未建的页面。
3. **修改颜色前先解决 A.3**：blue / teal 两套体系并存期间，改动任何色彩 token 都会加剧不一致。
4. **数据诚实性优先于视觉**：若规范的某条视觉要求与「不编造数据」冲突（例如需要填充一个没有数据源的模块），**永远选择诚实**，并在 A.8 记录该偏离。
5. **缺陷与取舍必须分开记**：A.9 里「已知缺陷」和「设计取舍」是两类完全不同的东西。取舍可以保留，缺陷不能因为「这次不修」就被写成「可接受」——否则后来者会把它当正确模式复制。
   > 判据一旦有例外，就不再是判据。
6. **记录计算过程，不只是结论**：凡是因为可读性/对比度等可度量因素做的取舍（如 `opacity-90`），把测量数据和为什么另一个值更差写进代码注释。否则下一个人会凭直觉"优化"成更差的值。
7. **用机制判断，不用模式匹配**：判断一个值是不是「缺失哨兵」、一个属性该不该条件化，必须去读产生它的代码路径，而不是根据字段类型、值的大小或相邻属性的共现来推断。详见 A.8 的判据表。
