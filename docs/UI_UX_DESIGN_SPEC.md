# QuantPilot AI — Glacier Glass FinTech Terminal UI/UX Design Specification

> **文档性质**：产品现行视觉、交互与信息架构设计规范（Design Specification），与 `QuantPilot_AI_Glacier_Glass_UI_Prompt.md` 保持单一事实来源。
> **版本**：Spec v4.5 · 2026-12-02（对齐现行信息架构：7 项三阶段主导航 + 底部系统设置、统一「投研分析」工作台、默认红涨绿跌与人民币折算、单一 `ui.tsx` 原语库与模块化 `shell/` / `features/` / `next/dynamic` 懒加载）

---

## 01. 产品定位与设计目标

### 产品定义

QuantPilot AI 是一个开源的跨市场 AI 投研、5Y 校准概率预测、缠论趋势工作台与生产级量化交易编排系统（Multi-Market AI Investment Research, Calibrated ML & Quantitative Decision Orchestration Platform），覆盖 **美股 · 港股 · A 股 · 加密现货**。

平台贯通六层端到端闭环：

1. **跨市场机构数据网关与 Parquet 数据湖**：为 Yahoo Finance v8、CBOE CDN、Nasdaq API、SEC EDGAR XBRL、Fed H.15 / NY Fed SOFR、美股期权链、ForexFactory 宏观日历与腾讯/OKX/Binance 适配路径建立统一授权目录；逐能力区分“已配置、可连通、允许生产请求、允许公开展示”，未核验或禁止的远程源不进入公共展示与正式信号，内置 4 层并发/熔断韧性、`±40%` 拆合股自愈守护，以及基于 `pyarrow + duckdb` 的 R2/本地 `float32` 列式 Parquet 历史湖与 Serverless-safe SSE 轻量报价流（`/api/market/stream`）。
2. **多维投研、5Y 校准预测与缠论引擎**：`measured_v2` 三维实测评分（`ta` 扩展指标）、5 年长面板 `NEXT_OPEN` 三重屏障 LightGBM 概率校准、24F vs 28F 订单流样本外消融记分卡与 KNN-5 + 零漂移 FFT 15 日时空周期推演（`/predictions`）、当日静态锁定 `S1/S2/R1/R2` 筹码支撑阻力与五态顶底互换机、10 维确定性证据链简报与周/日/60m 缠论 Pro 画线。
3. **零未来函数策略验证实验室**：6 大内置策略、`QQQ/SPY` SMA200 动态底仓停泊 + 卫星轮动双轨模板、2D 参数稳健性高原防过拟合热力图、向量化 Monte Carlo 尾部风险压测、`QuantStats + SciPy` 机构级体检（95% VaR/CVaR、Alpha/Beta/IR、概率夏普比 PSR、月度收益热力矩阵）、Walk-Forward 样本外滚动检验与 `skfolio`（Risk Parity / HRP / Min-Variance / Min-CVaR）配仓。
4. **零资金影子盘淘汰引擎**：动用真金白银前先跑闭合 K 线前向推演，击穿回撤死亡红线永久封存并写入 Mortality Obituary 策略墓碑。
5. **多券商生产级风控执行中枢**：5 大券商统一接入（LocalPaper / OKX / Binance / Longbridge / IBKR）、Fernet 静态加密金库、`Decimal` 跨市场手数/价差与 A 股 T+1 防线、分级回撤减速、镜像 ETF 互斥、VIX 期限倒挂/单标 ATR 暴跌/宏观日历 15m 黑窗分级 Veto、18 条交易台法则闸门与 5 秒两步确认 `Kill-Switch`。
6. **多币种净值归因与双轨记账闭环**：默认人民币（`CNY ¥`）总览并支持 `CNY / USD / HKD` 0ms 切换与零残差汇率损益剥离（资产 Alpha vs 汇率 FX 归因）；已成交订单 FIFO 闭环记分卡 + 零未来函数信号战绩记账本与 Brier 校准。

### 核心工作流

```text
Data Gateway & Parquet Lake → Research / 5Y ML / Chanlun → Scoring → Strategy Lab & Shadow → Risk Cage & Execution → CNY Multi-FX NAV & Signal Ledger
```

### 产品设计原则

| 原则 | 含义 |
|---|---|
| **Complexity Inside, Simplicity Outside** | 复杂全部留给系统，界面只呈现清晰、克制、跟手的决策信号 |
| **Data-Honest** | 数据真实性高于视觉美观；缺失一律显式标注，汇率兜底（`STATIC_FALLBACK`）与逐笔近似（`BAR_PROXY`）强制披露 |
| **Explainable & Traceable** | 所有投资结论与评分可追溯至原始数据源、时间戳、`[E1]..[En]` 证据与评分口径 |
| **Risk-First** | 宏观硬风控、单标熔断、L1 退出信号与人工确认闸门拥有最高视觉权重 |
| **Actionable** | 研报、缠论结构与信号中心可一键转化为带入场/止损/止盈的受控交易计划 |
| **Tactile & Calm** | Apple 级物理动效与冰川晨光（`Glacier Light`）/ 极夜冰川（`Glacier Dark`）双主题，长期盯盘不刺眼、交互零布局抖动 |

---

## 02. 整体视觉设计方向（Glacier Light & Glacier Dark）

### 风格定义

**Glacier Glass（晨光冰川玻璃）× Glacier Dark（极夜深海冰川）+ Institutional FinTech Terminal（机构级金融终端）+ Apple-Calibrated Motion（物理跟手动效）**。

参考设计语言的吸收边界（仅吸收信息架构与工程工艺，100% MIT 独立原创设计）：

| 参考维度 | 吸收的理念 |
|---|---|
| Institutional Terminal | 高信息密度下的清晰层级、跨资产脉搏与风险前置 |
| TradingView | 专业交互式 K 线、同步副图、双主题图表联动与叠加分析画线 |
| Apple HIG / Linear | 物理弹簧动效、零重排微交互、`⌘K` 全局直达、`⌘+Shift+H` 隐私遮罩与克制留白 |
| Modern FinTech SaaS | 晨光浅冰蓝通透玻璃 + 极夜深海冰青双主题 + 可切换高清晰读数模式（Crisp Mode） |

### 视觉关键词

Glacier Light · Glacier Dark Polar Midnight · Frost Translucent Panels · Crisp Readability Mode · Zen Amount Privacy Mask · Tabular Numerals · Apple-Calibrated Motion · Zero Purple on Dark

### 整体视觉要求与禁区

- **Glacier Light（默认浅色主题）**：浅冰蓝渐变画布（`#DCEBFA → #EAF5FC → #F5F9FD`）、半透明白磨砂面板、1px 白色高光描边、深海军蓝文字（`#112440`）与冰蓝/冰青强调（`#2486EC` / `#18A99F`）。
- **Glacier Dark（`html[data-theme="dark"]` 极夜深色主题）**：极夜深海渐变画布（`#060D18 → #091525 → #0D1C31`）、深冰岩半透明磨砂面板（`rgba(14, 26, 44, 0.84)`）、冰青高光细描边、冰雪白主字（`#E6F0FA`）与极地冰蓝/冰青强调（`#389BFF` / `#26C9BF`），通过首屏防闪烁内联脚本同步驱动 `lightweight-charts` 与 `Recharts`。
- 顶栏同时提供 **通透玻璃（Glass）↔ 高清晰读数（Crisp）**、**晨光冰川（Light）↔ 极夜冰川（Dark）**，以及 **`⌘+Shift+H`（`Ctrl+Shift+H`）Zen 金额隐私遮罩**（一键将账户净值、现金、盈亏绝对额、持仓市值与股数遮罩为 `¥••••••` / `$••••••`，同时保留个股报价与收益率 `%`，安全支持盘中截屏分享）。
- **视觉与工程禁区**：
  - **严禁深色模式出现紫色/紫罗兰色强调（Zero Purple on Dark）**、大面积高饱和霓虹、厚重脏黑投影或全屏干扰粒子。
  - 禁止将可读文字烘焙进背景图，或直接把整张静态概念图当网页底图。
  - 禁止 Tailwind `transition-all` 与浏览器原生 `window.alert()` / `window.confirm()`。

---

## 03. 全局页面布局与壳层架构

采用**左侧可折叠磨砂单主导航栏 + 顶部粘性全局控制栏 + 12 列响应式主工作区**（`WorkbenchShell.tsx` + `Navbar.tsx` + `PreferencesProvider` + `ViewerCapabilitiesProvider`）。

### A. 顶部粘性工具栏 Top Toolbar（桌面 `md+`，高度 `60px`）

- **左侧**：当前页面上下文标识与面包屑摘要（`v4.4` 移除与侧栏重复的桌面顶部 8 项水平路由条，彻底消除中屏 `"策略…"` 截断与双导航认知噪音）。
- **右侧**：
  - `⌘K` / `/` 全局智能搜索框（支持中文别名、英文名与裸代码归一，未知代码如 `ZZZZ999` 原地给出校验提示不盲跳坏页）
  - **量化术语与研究边界速查**弹窗按钮（`术语` · 一键查阅缠论中枢/`1B–3S`、样本外 `OOS`、`DSR/PBO`、`L1–L3` 与硬风控边界，`Esc` 即关）
  - 5 子系统健康状态胶囊与诊断气泡（行情网关 / 后台调度 / 邮件推送 / 交易风控 / 访问权限分级）
  - 通知中心铃铛弹窗（管理员态聚合未读结构变化与半自动待审委托；公开访客态零 `403` 轮询）
  - Zen 金额隐私遮罩按钮（`Eye` ↔ `EyeOff`，快捷键 `⌘+Shift+H` / `Ctrl+Shift+H`，持久化 `localStorage("qp.privacyMask")`）
  - 极夜/晨光主题切换按钮（`Sun` ↔ `Moon`，同步写入 `html.dark` 与 `html[data-theme="dark"]`，持久化 `localStorage("qp.theme")`）
  - 玻璃清晰度切换按钮（`Glass` ↔ `Crisp`，同步 `html[data-clarity]`，持久化 `localStorage("qp.glacierClarity")`）
  - 访问身份与安全状态胶囊：公开只读访客显示 **`公开只读 · 登录`**（带 `?next=` 原路跳回），管理员显示当前三档执行模式胶囊

### B. 左侧可折叠唯一主导航栏 Sidebar（桌面 `md+`，`220px` 展开 ↔ `68px` 图标栏）

- `768–1279px` 首次访问自动折叠为 `68px` 紧凑图标栏，状态持久化 `localStorage("qp.sidebarCollapsed")`。
- **7 项三阶段主导航**（按投资者日常工作流组织，带 GPU 竖向滑动冰蓝渐变激活胶囊）+ **底部工具停靠区 `系统设置`**（与系统状态胶囊并列，桌面与移动端抽屉一致）：
  - **看盘发现**
    1. `/` **投资工作台**（今日市场脉搏、自动影子盘驾驶舱、自选池与快讯）
    2. `/screener` **选股雷达**（多市场评分筛选、热门主线与 36 种 K 线形态扫描）
  - **深度分析**
    3. `/trend` **K 线趋势**（多周期走势结构、指标与信号叠加、历史回放）
    4. `/predictions` **投研分析**（统一承接 `/predictions` 与 `/research`；顶部 `ResearchHubSwitch` 三视角切换「六维量化体检」「AI 证据链研报」「5 年概率与情景」，携 `?symbol=` 无缝联动并保持侧栏高亮）
  - **策略执行**
    5. `/strategy` **策略中心**（AI 一句话写策略、四步验证路线、单标/组合回测与因子实验）
    6. `/signals` **信号中心**（今日买卖机会、实战早晚报、盘中异动与历史胜率账本）
    7. `/trading` **自动影子盘**（默认零真金虚拟盘与竞技场、组合压测、链上风控与受控实盘闸门）
  - **底部工具停靠区**：`/settings` **系统设置**（外观主题、红涨绿跌/绿涨红跌配色习惯、玻璃/高对比清晰度、默认人民币/美元/港币折算、金额隐私遮罩、通知与数据源连通诊断）。
- 另附公开合规页 `/privacy`（隐私说明）、`/terms`（研究用途与风险声明）及 `/login`（管理员登录，配置 `noindex`）。

### C. 中央工作区与打印样式
- 最大宽度 `max-w-[1620px]` 居中；内置 `@media print` 研报/晨报清爽打印规则（自动隐藏侧栏/顶栏/交互按钮，白底深字高对比输出）。

### D. 移动端适配（`< 768px`，覆盖 `360px` / `390×844` / `768px`）
- 顶部 `56px` 磨砂触控栏 + `createPortal` 抽屉（`min-h-[44px]` 触控行高、`Esc` 关闭、焦点陷阱），`360px..1440px` 全视口 **0px 横向溢出**。

---

## 04. 全站 10 大核心页面设计

### PAGE 01 — 个人投资工作台（`/`）

12 列三排 Glacier Bento 布局：

- **Row 1（7 列 + 5 列）**：
  - **AI 每日投研冰川横幅（7 列，`min-h-[192px]`）**：美/港/A 股三市场实时开闭盘倒计时胶囊、核心结论与口径 `<InfoTip>`、仅 1 个主蓝按钮 + 白色次级快捷胶囊（含 `AI 预测` 直达）、右侧 `<GlacierHeroBackdrop />`。
  - **市场概览（5 列）**：`美股 / 港股 / A 股 / 跨资产` 切换，3 张核心指数/ETF 迷你卡（含真实价格、涨跌幅、`PriceFlash`、保留 `null` 断线的 `Sparkline` 与质量徽章）；「跨资产」视图附美联储 H.15 2Y/10Y 收益率曲线与 `10Y-2Y` 利差形态判读。
- **Row 2（5 列 + 4 列 + 3 列）**：
  - **模拟组合表现（5 列）**：`PortfolioPerformanceCard`（净值面积图、收益/最大回撤/夏普比率、明确币种与模拟/实盘标识、持仓与成交明细切换）。
  - **AI 三维投资评分 + 投资机会与命名自选池（4 列）**：`ScoreGauge` 半环仪表盘 + 投资/时机/风险三进度条；下方紧凑排行表支持 `全部 / L2 / L3 / 自选` 与自定义多分组命名自选池（创建、删除确认与 5 秒撤销移除 Toast）。
  - **宏观风控、期货先导四维温度计 + 行业热力图（3 列）**：`RiskGauge` 风险半环 + VIX 期限结构四态胶囊 + 跨市场流动性三因子 + 美国重磅宏观日历黑窗；中间挂载 **`MarketThermometerCard`（`NQ=F / ES=F` 24H 股指期货先导哨 + 纯美股零跨资产污染四维泡沫/抄底温度条，VIX 倒挂期抄底温度硬封顶 `≤50`）**；下方为美股 8 行业 SPDR ETF 等权热力图（`SectorHeatmapCard`）。
- **Row 3（4 列 + 4 列 + 4 列）**：
  - **信号计划与异动雷达（4 列）**：L1/L2 去重展示、一键生成受控交易计划。
  - **实时快讯与事件影响分析（4 列）**：`NewsFeedPanel`（相关度 1–10 标注 + 多空催化汇总）点击展开 `EventAnalysisDrawer`。
  - **AI 今日要点（4 列）**：按市场/机会/风险/策略结构化呈现，右下角配淡化 `<GlacierCardWatermark />`。
- 底部附精简数据质量与健康状态条。

### PAGE 02 — K 线趋势工作台（`/trend`）

- 顶部 `<SymbolTabStrip>` 浏览器式多标的标签栏。
- 三栏专业终端：左侧自选缠论结构雷达与「新变化才提醒」异动流；中央 `ChanlunChart` 双窗格（TradingView K 线 + 同步 MACD(12,26,9) + HiDPI Canvas 缠论分型/确认笔/生长笔/特征序列线段/`[ZD, ZG]` 中枢框/`1B–3S` 买卖点/入场区间阴影带）；右侧周/日/60m 多周期共振与结构交易计划一键推入风控审批队列；底部零未来函数历史回放控制条。

### PAGE 03 — 个股深挖与三维评分（`/stock/[symbol]`）

- `<SymbolTabStrip>` + 核心报价与实测财报卡（`市值 / PE(TTM) / PB`；SEC EDGAR XBRL 等远程兜底仅在授权策略允许的视图使用）+ 一键创建预警（`PriceAlertModal` 自动预填参考价与建议目标价）。
- 条件浮现的**单标 ATR 暴跌熔断 / 3 日防接飞刀冷却**及**疑似未除权拆合股跳变提示条**。
- 交互式 `CandlestickChart`（OHLC + 成交量 + MA5/20/60）。
- **当日静态 S/R 筹码锚点阶梯卡（`SrAnchorLadderCard`）**：展示按 `< trading_date` 结算锁定的 `R2 / R1 / 实时现价 / S1 / S2`（盘中零漂移）、各自来源胶囊（`筹码峰 POC` / `缺口结构` / `ATR 估算`）、五态顶底互换提示与 VIX 倒挂风控压制说明。
- **美股专属 `OptionsWallCard`**（Call 阻力墙 / Put 支撑墙 / 方向性 Dollar PCR / 反向 ETF 语义校准 / ATM IV 与本周 Expected Move 波动带；港/A 股与加密资产静默隐藏）。
- **15 日时空周期推演卡（`SpacetimeProjectionChart`）**：展示 25 日真实收盘 + 未来 15 日 `P25–P75` 走廊、周期回踩/阻力窗与 5Y 校准概率胶囊。
- `measured_v2` 三维因子可视化拆解（`ScoreBreakdownChart`）、完整 `provenance` 口径溯源、相关快讯与交易计划。

### PAGE 04 — AI 5Y 预测与时空周期雷达（`/predictions`）

- 顶部强制展示**概率校准推演诚实声明条**（严格区分条件统计概率与确定性交易指令）。
- **Row 1**：样本外（OOS）真实校准记分卡（11 日 `Embargo` 隔离带、双向 `ROC-AUC`、`Brier Score`、前 20% 高确信命中率与 R2/本地 Parquet 数据湖行数）。
- **Row 2（7 列 + 5 列）**：左侧单标的双向校准概率双条 + 交互式 `SpacetimeProjectionChart`（美/港/A 股自动跳过周末、`BTC-USDT` 自动启用 `7×24 连续自然日推演`、支持 `<50ms` 现价重锚定）；右侧多标的校准概率观察榜与 LightGBM Top-10 因果特征贡献度。
- **Row 3**：**订单流特征样本外消融记分卡（`OrderflowAblationCard`）**，在同一 Purged Embargo 隔离带窗口对比 `Baseline-24F` 与叠加 4 维因果订单流因子的 `Orderflow-28F`（仅当 `ΔAUC >= +0.003` 且 Brier 不劣化时允许晋级，否则诚实保留 24F 主模型）。

### PAGE 05 — AI 证据链深度研报（`/research`）

- 10 维度结构化证据简报，严格分层渲染【实盘事实】【量化推断】【证伪条件】【AI 深度解读】，点击 `[E1]..[En]` 高亮闪烁证据侧栏（`qp-evidence-flash`）。
- 内置「魔鬼代言人 & 6 个月事前验尸」压力测试；未配 LLM Key 时免费输出确定性规则简报（`ai_interpretation = null`）。
- 当宏观体制或单标暴跌硬风控锁激活时，展示代码级硬风控安全网红警覆盖条。

### PAGE 06 — 多因子选股雷达（`/screener`）

- 4 组策略预设胶囊 + 投资/时机/风险阈值筛选 + `measured_v2` 因子口径动态披露；`UNAVAILABLE` 标的严格显示 `—` 而非 `0`。

### PAGE 07 — 策略验证实验室（`/strategy`）

- **5 大 Tab 全生命周期稳健性验证**：
  1. **单标深度回测（`single`）**：6 策略，进入即自动运行默认回测，含 `QuantStats` 概率夏普比 PSR、Omega/Tail Ratio、`t-stat`、真实基准 Beta/IR 剥离与 **Year × Month 月度收益热力矩阵**。
  2. **双轨底仓停泊（`cash_parking` · `CashParkingPanel`）**：`QQQ/SPY` SMA200 动态底仓停泊（`RISK_ON / RISK_OFF_BIL`）+ 个股 Top-K 卫星轮动，严谨扣除双边换手成本。
  3. **参数高原 & 蒙特卡洛（`robustness` · `StrategyRobustnessPanel`）**：3×3 Moore 邻域 2D 参数稳健性高原防过拟合热力图（主动识别孤立尖峰）+ 向量化千次 Monte Carlo 交易顺序/滑点冲击/漏单尾部风险压测。
  4. **样本外检验（`walk_forward`）**：Walk-Forward 滚动样本内/样本外切分检验。
  5. **多标扫描 & 风险平价（`batch`）**：多标的批量扫描 + **`skfolio` 四维组合优化（Risk Parity / HRP 层次风险平价 / Min-Variance / Min-CVaR）** + 一键部署零资金影子盘。

### PAGE 08 — 信号、双向告警与晨周报中心（`/signals`）

- 6 大功能页签：
  1. **L1–L3 活跃信号流（`risk` / `plans` / `watch`）**：L1 风险退出 / L2 待复核交易计划 / L3 观察池。
  2. **预警与外部接入（`alerts` · `PineWebhookBridgeCard`）**：TradingView Pine v6 双向 Webhook 接入（常量时间 HMAC 验签、跨市场代码归一、三闸联审与强制人工复核下单 + 本地零配置一键模拟）+ 自定义价格与 `MA20 / MA50 / MA100 / MA200` 穿越预警。
  3. **信号战绩与校准（`ledger` · `BrierCalibrationCard`）**：零未来函数回填 `EOD / T+3 / T+5 / MAE / MFE`，多头胜率（`LONG`）与防守拦截有效率（`BEAR_DEFENSE`）独立展示 + 4 档 Brier 向下校准。
  4. **晨报与周报（`brief` · `WeeklyDigestCard`）**：每日 `08:00 BJT` 结构化投研晨报 + **周六 `09:00 BJT` 机构级每周投研与归因复盘周报**（五维确定性归因、`CNY / USD / HKD` 0ms 切换、`⌘+Shift+H` 遮罩、GFM 表格渲染与多渠道幂等推送）。

### PAGE 09 — 自动交易与组合风控中心（`/trading`）

- 7 大 Tab 闭环：
  1. **多券商账户 Hub（`accounts`）**：LocalPaper / OKX / Binance / Longbridge / IBKR，Fernet 静态加密凭证、连通测试与资产持仓同步。
  2. **组合压测 & 相关性（`portfolio_risk` · `PortfolioRiskRadarPanel`）**：`Ledoit-Wolf` 60D 收缩相关性热力图、有效独立押注数 $N_{\text{eff}}$、四大极端情景在 `CNY / USD / HKD` 下的资产与汇率零残差冲击拆解、`skfolio`（`HRP` / `Min-CVaR`）调仓差额、低相关对冲候选与可选 Mastra 跨标的组合顾问。
  3. **硬风控与保护锁（`risk`）**：三档渐进安全模式、硬风控天花板、分级回撤、镜像 ETF 持仓互斥、可组合保护锁、18 条交易台法则审计与 5 秒两步确认 `Kill-Switch`。
  4. **委托审批与权威对账（`orders`）**：待人工确认队列（含外部 Pine Webhook 待审单与 TTL 自动过期）、委托意图提交、交易所权威对账与全链路审计流。
  5. **零资金影子盘（`shadow` · `ShadowTradingPanel`）**：闭合 K 线前向推演与 Mortality Engineering 不可逆淘汰墓碑。
  6. **自主机器人与分级 AI Veto（`bots` · `TradingBotsPanel`）**：多标的 Runner、Dry-Run 试跑与 `ALLOW / REDUCE_HALF / VETO_BLOCK` 试测审计。
  7. **交易复盘与记分卡（`journal` · `TradeJournalPanel`）**：支持默认 **`CNY`（`¥`）** 及 `USD / HKD` 实时切换的 FIFO 闭环盈亏配对、实测成交滑点 bps、累计盈亏面积图与一键跳转每周归因周报。

### PAGE 10 — 系统配置与数据中心（`/settings`）

- 顶部三栏健康检查（数据库 / 缓存模式 / 服务版本）+ 多源实时延迟探针。
- 数据源接入目录、逐能力授权状态与 4 层韧性遥测（并发合并 / 熔断跳过 / 逐源冷却剩余时间）；连通状态与授权状态分栏展示。
- 三维评分权重持久化调节 + LLM（`LlmSettingsCard`）与 Webhook（`WebhookSettingsCard`）脱敏配置 + 本地扩展适配器状态。

---

## 05. 设计系统 Design System（双主题 Alpha-Composable CSS 变量令牌）

> 集中定义于 `frontend/src/styles/globals.css`（`:root` 晨光冰川 & `html[data-theme="dark"]` 极夜冰川）与 `frontend/tailwind.config.ts`（`withAlpha("--qp-*-rgb")`），完整支持 `/opacity` 修饰符且严禁深色紫调。

### 5.1 色彩与玻璃表面令牌（Glacier Light ↔ Glacier Dark）

| 类别 | CSS Variable / Tailwind Token | Glacier Light（`:root` 默认） | Glacier Dark（`html[data-theme="dark"]`） |
|---|---|---|---|
| **页面画布** | `--qp-canvas-rgb` / `canvas` · `canvasDeep` | `#EAF3FC` / `#DCEBFA`（晨光冰蓝径向光晕） | `#08111E` / `#060D18`（极夜深海冰青光晕，零紫色） |
| **磨砂玻璃表面** | `--glacier-surface` / `.glass-card` / `panel` | `rgba(255, 255, 255, 0.78)`（Crisp `0.95`） | `rgba(14, 26, 44, 0.84)`（Crisp `0.97`） |
| **密集表/弹窗表面** | `--glacier-surface-dense` / `.glass-card-dense` / `panelDense` | `rgba(255, 255, 255, 0.90)`（Crisp `0.98`） | `rgba(13, 24, 41, 0.94)`（Crisp `0.99`） |
| **高光描边 & 分隔线** | `--glacier-rim` / `line` / `lineStrong` | `rgba(255, 255, 255, 0.88)` / `rgba(98, 132, 169, 0.16..0.30)` | `rgba(116, 166, 220, 0.16)` / `rgba(44, 76, 112, 0.55)` / `rgba(62, 102, 146, 0.65)` |
| **文字层级（WCAG AA）** | `ink` / `inkSoft` / `muted` / `mutedSoft` | `#112440` / `#354F70` / `#536C8A` / `#7A93B0` | `#E6F0FA` / `#A4BCD6` / `#7A96B5` / `#58728F` |
| **品牌主蓝与冰青** | `accent` / `accentStrong` / `accentSoft` / `accentCyan` | `#2486EC` / `#1969C9` / `#E2F1FE` / `#18A99F` | `#389BFF` / `#62B8FF` / `#143052` / `#26C9BF` |
| **系统状态与风险语义色** | `positive` / `negative` / `caution` | `#13834F` / `#C73249` / `#A15B0E`（绿正常/红异常，与行情涨跌解耦） | `#28CD82` / `#F45C70` / `#F5AE38`（绿正常/红异常，与行情涨跌解耦） |
| **行情涨跌语义色（可切换）** | `--qp-up-rgb` / `--qp-down-rgb`（`up` / `down`） | 默认 `cn` 红涨绿跌（`#C73249` / `#13834F`）；`html[data-market-colors="us"]` 切换绿涨红跌 | 默认 `cn` 红涨绿跌（`#F45C70` / `#28CD82`）；`html[data-market-colors="us"]` 切换绿涨红跌 |

### 5.2 字体与字号阶梯

- `next/font/google` 加载 `Inter`（`400/500/600/700`，`--font-inter`）+ `PingFang SC` / `Hiragino Sans GB` / `Microsoft YaHei` / `Noto Sans SC`。
- 金融数值强制 `.num`（`tabular-nums`），表格金额与涨跌幅右对齐。

| Tailwind Token | 字号 / 行高 | 用途 |
|---|---|---|
| `text-nano` | `11px / 15px` | 微标签、角标、时间戳 |
| `text-micro` | `11.5px / 16px` | 表头、胶囊徽章、辅助注释 |
| `text-label` | `12.5px / 18px` | 表单标签、紧凑列表 |
| `text-body` | `13.5px / 21px` | 正文、表格单元格、按钮 |
| `text-lead` | `15.5px / 23px` | 卡片标题 `CardHeader`、弹窗标题 |
| `text-h3` | `17px / 25px` | 区块小标题 |
| `text-h2` | `22px / 30px` | 次级指标与二级标题 |
| `text-h1` | `26px / 35px` | 页面主标题 `PageHead` |
| `text-metric` | `30px / 36px` | 关键大数与账户净值 |

### 5.3 圆角、阴影与动效令牌

- **圆角**：`rounded-card`（`18px`）、`rounded-subcard`（`13px`）、`rounded-control`（`11px`）、`rounded-pill`（`9999px`）。
- **动效曲线与时长**：`--ease-spring` (`cubic-bezier(0.22, 1.08, 0.36, 1)`)、`--ease-out-expo` (`cubic-bezier(0.16, 1, 0.3, 1)`)、`--ease-in-out` (`cubic-bezier(0.4, 0, 0.2, 1)`)、`--ease-snappy` (`cubic-bezier(0.2, 0.9, 0.3, 1)`)；时长 `120ms / 180ms / 240ms / 320ms / 520ms`；完整兼容 `prefers-reduced-motion: reduce`。

---

## 06. 交互设计规范（「复杂留给系统」8 项准则）

1. **独立状态管理**：所有模块独立加载（方向性 `.glacier-skeleton`），具备 `Empty` / `Error (可重试)` / `Stale / EOD / Unavailable` 完整状态。
2. **输入自动归一与推导**：全局搜索（`⌘K` / `/`）与标的输入支持中文别名和裸数字代码自动规范化，并自动匹配币种与手数规则。
3. **渐进披露**：非美股静默隐藏期权主力墙；非临近发布窗口隐藏宏观黑窗条；高级风控与回测参数默认折叠并展示当前摘要。
4. **防误碰确认与两步急停**：全站零 `window.alert/confirm`，统一 `<ConfirmDialog>`；`Kill-Switch` 采用 5 秒两步确认倒计时。
5. **可撤销反馈**：移除自选等可逆操作即时生效并弹出 5 秒带「撤销」CTA 的毛玻璃 Toast。
6. **术语就地自解释**：关键量化术语统一挂载 Portaled `<InfoTip>` 通俗中文说明。
7. **零布局抖动动效**：按钮加载态 `0.0px` 宽跳、Tab/导航 GPU 实测滑动胶囊、`usePresence` 可打断进退场、`PriceFlash` 900ms 跳动高亮。
8. **严守人工确认边界**：所有涉及交易执行与实盘解锁的操作必须经过明确人工确认流程与风控闸门校验。

---

## 07. 信息可信度与可追溯性

每个重要分析结果必须能够回溯：数据来源 · 数据时间戳（`asOf`） · 质量状态（`REALTIME / DELAYED / EOD / STALE / UNAVAILABLE`） · 评分/策略版本 · 证据链接 `[E1]..[En]`。

**严格区分六类信息，绝不混写**：

| # | 类型 | 说明 |
|---|---|---|
| 1 | Historical Fact | 历史财报与已收盘历史行情事实 |
| 2 | Current Market Data | 当前实时/延迟/收盘市场行情 |
| 3 | Model Prediction | 5Y 校准 LightGBM 概率预测与 15D 时空推演（显式披露 OOS `ROC-AUC / Brier` 与概率免责声明，绝不伪装为确定性结论） |
| 4 | AI Interpretation | 可选 LLM 深度解读（未配 Key 时显式退化并标注 `ai_interpretation = null`） |
| 5 | Trading Signal | 量化/缠论/预警信号（附触发条件与证伪条件） |
| 6 | User Decision | 人工复核与确认下单决策 |

---

## 08. 技术实现与组件规范

- **技术栈**：Next.js 15 (App Router) · React 19 · TypeScript（零显式 `any`）· Tailwind CSS 3.4 · TanStack Query + Virtual · Lucide Icons · TradingView `lightweight-charts` · Recharts。
- **单一自研金融原语库**（已彻底清理重复目录 `src/components/ui/*`）：
  - `src/components/ui.tsx`：`Card` / `GlassCard`、`CardHeader`、`Button` / `GlassButton`、`Input`、`KpiCard`、`PermissionNotice`、`SegmentedTabs`、`Badge`、`QualityBadge` / `DataQualityBadge`、`Pill` / `StatusPill`、`DeltaText`（自动联动 `up/down` 配色）、`Sparkline`、`ScoreGauge`、`RiskGauge`、`Metric` / `MetricCard`、`Notice`、`InlineSkeleton`、`LoadingBlock` / `Skeleton`、`ErrorBlock` / `ErrorState`、`EmptyBlock` / `EmptyState`、`TableWrap` / `FinancialTable`、`Th`、`Td`、`PageHead`、`maskMoney`、`fmtPrivateMoney`、`PrivateMoney`。
  - `src/components/motion.tsx`：`ToastProvider` / `useToast`、`ConfirmDialog`、`InfoTip`、`MotionTabs`、`Collapsible`、`AnimatedNumber`、`ChevronToggle`、`IconSwap`、`MotionBar`、`MotionPanel`、`PriceFlash`。
  - **模块化壳层与域目录**：
    - `src/components/shell/`：`DesktopSidebar`、`MobileNavDrawer`、`GlobalSymbolSearch`、`HealthPopover`、`NotificationPopover`、`GlossaryPopover`、`FooterNote`、`navIcons`（由 `Navbar.tsx` 统一编排）。
    - `src/components/charts/dynamicCharts.tsx`：重型图表与非首屏面板的 `next/dynamic(..., { ssr: false })` 懒加载统一入口与定高骨架占位。
    - `src/features/<domain>/`：按业务域拆分的大页子模块（`workbench/RefreshCountdownBadge`、`workbench/TrustPanel`、`strategy/BacktestView`、`trading/TradingVisitorHub`、`trend/ChanlunEventStudyCard`、`settings/SettingsAppearanceZone`）。
    - `src/hooks/useResource.ts` & `src/hooks/useSymbolParam.ts`：统一分级缓存（`realtime` / `standard` / `slow`）数据请求与路由标的同步 Hook。
    - `src/lib/preferences.tsx`、`src/lib/marketColors.ts`、`src/lib/navigation.ts`、`src/lib/copy.ts`、`src/lib/useQuoteStream.ts`：双主题/清晰度/红涨绿跌/隐私遮罩偏好、导航单一事实来源、通俗中文文案词典与可见性感知 SSE 行情流。

---

## 09. 设计验收标准

1. 全站 10 大页面统一遵循 Glacier Light / Glacier Dark 双主题视觉与 Apple 级动效规范，支持 Glass / Crisp 双清晰度切换与 `⌘+Shift+H` 一键隐私遮罩（深色主题零紫色强调）。
2. 零 `transition-all`、零原生 `window.alert/confirm`、零静态装饰假按钮、零编造市场数据。
3. 宏观风控硬刹车、单标暴跌熔断、L1 风险退出与 `Kill-Switch` 在首屏与交易页具备明确高优先级视觉权重。
4. 桌面端（`1440×900` / `1536×864` / `1920×1080`）、紧凑桌面（`1024×768`）与移动端（`390×844`）全视口零控制台报错、零横向溢出。
5. 通过 `npx tsc --noEmit`、`npm run build` 及全量后端离线测试。

---

# 附录 A：实现状态对照

> **这一节是诚实的进度说明，不是承诺。**
> 核对时间：2026-11-28 · 代码基线 `v4.4.0`（含全站体验与数据可靠性专项升级 `P0-01..P3-02`、里程碑 `M1–M3` 12 阶验证/因果因子/受控 RD-Agent，以及里程碑 `M4` 分策略实盘独立授权 `StrategyApproval`、部分成交单调 OMS 对账、`StrategyPosition` 仓位归因隔离与 `(chain, contract_address)` 6 维无杠杆链上现货 DEX 交易前风控门禁）

## A.1 页面覆盖：10 大核心页面全链路贯通

| 模块 | 当前路由 | 状态 |
|---|---|---|
| 个人投资工作台（跨市场 Bento） | `/` | ✅ 已实现（三市场实时倒计时 + SSE 轻量行情流 + 市场概览/Fed H.15 收益率曲线 + **默认 `CNY ¥` 多币种模拟组合、Alpha/FX 归因与组合压测一键直达** + AI 三维评分 + 命名自选池 + VIX 期限结构/跨市场流动性 + `NQ=F/ES=F` 期货先导与纯美股四维温度计 + 8 行业 SPDR 热力图 + 去重信号计划 + 快讯影响分析 + AI 今日要点） |
| AI 5Y 预测与时空周期雷达 | `/predictions` | ✅ 已实现（5Y 24 维因果特征 + `NEXT_OPEN` 三重屏障 Platt 校准 LightGBM + 11 日隔离带 OOS `ROC-AUC / Brier` 记分卡 + KNN-5/零漂移 FFT 15 日推演走廊 + `BTC` 7×24 自然日模式 + `<50ms` 现价重锚定 + Top-10 特征贡献度 + **`OrderflowAblationCard` 24F vs 28F 隔离带消融记分卡**） |
| K 线趋势工作台（缠论 Pro + 共振 + 回放） | `/trend` | ✅ 已实现（`SymbolTabStrip` + `实用新笔 / 严格五K / 敏锐短线` 预设与 `MA60` 标注 + 趋势/盘整背驰拆分 + 因果订单流共振加分 0–100 质量分 + 实时 `ChanlunPendingCard` 预判监控与不变量诊断 + 同步 MACD + **TradingView Pine v6 双向脚本与 Webhook 模板双标签导出** + 零未来函数回放） |
| 个股深挖、订单流透镜与三维评分 | `/stock/[symbol]` | ✅ 已实现（`SymbolTabStrip` + SSE 实时报价流 + `PriceAlertModal` + 单标 ATR 暴跌/拆股提示 + OHLC/MA5/20/60 K 线 + 当日静态 `S1/S2/R1/R2` 筹码锚点与 Delta 确认 + **`OrderflowLensCard` 三档来源 CVD / Delta Pulse 热力K线 / 右侧波段 `POC/dPOC` 剖面** + 美股专属 `OptionsWallCard` + 15 日时空推演 + `measured_v2` 三维因子拆解） |
| AI 证据链深度研报 | `/research` | ✅ 已实现（10 维证据简报 + `[E1]..[En]` 闪光溯源 + 魔鬼代言人/6 个月事前验尸 + 可选分角色 LLM 路由与 Zod 结构化裁判 + 代码级硬风控锁定与后置安全网） |
| 多因子选股雷达 | `/screener` | ✅ 已实现（4 组策略预设 + 阈值筛选 + 动态口径披露 + `UNAVAILABLE` 显示 `—`） |
| 策略验证实验室 | `/strategy` | ✅ 已实现（**5 Tab**：6 策略单标回测 + **`CashParkingPanel` `QQQ/SPY` SMA200 底仓停泊与卫星轮动** + **`StrategyRobustnessPanel` 2D 参数高原防过拟合热力图与千次 Monte Carlo 压测** + Walk-Forward 样本外检验 + 多标的扫描与 `skfolio` Risk Parity / HRP / Min-Variance / Min-CVaR 配仓 + 一键部署影子盘） |
| 信号、双向告警与晨周报中心 | `/signals` | ✅ 已实现（6 页签：L1/L2/L3 活跃信号流 + **`PineWebhookBridgeCard` TradingView Pine v6 双向告警三闸联审与本地演练** + 价格与 MA20/50/100/200 穿越预警 + 零未来函数信号战绩记账本与 **`BrierCalibrationCard` 4 档校准分布** + 每日投研晨报与 **`WeeklyDigestCard` 机构级五维每周归因复盘周报**） |
| 自动交易与组合风控中心 | `/trading` | ✅ 已实现（**7 Tab**：5 券商 Fernet 加密账户 Hub + **`PortfolioRiskRadarPanel` `Ledoit-Wolf` 相关性热力图、四大情景多币种压测、`skfolio` 调仓差额与 Mastra 组合顾问** + 硬风控/分级回撤/镜像 ETF 互斥/保护锁/5s Kill-Switch/18 条法则审计 + 委托审批与权威对账 + 零资金影子盘墓碑 + 自主机器人 + 默认 `CNY ¥` FIFO 复盘日志） |
| 系统配置与数据中心 | `/settings` | ✅ 已实现（健康检查 + 多源延迟探针 + OpenBB 机构源目录与 4 层韧性遥测 + 评分权重 + LLM/Webhook 脱敏配置 + 适配器状态） |
| Strategy Marketplace 社区策略市场 | — | ❌ 未实现（当前为 6 大确定性内置策略选择器） |

## A.2 额外工程防线与哨兵零值判据

以下保证已沉淀为代码级铁律，后续迭代必须永久保留：

- **`Sparkline` 的 `null` 断线语义**：缺失点必须断笔，不可插值为 `0`；有效点 `< 2` 时画虚线基线而非假平线。
- **`usablePrice()` 单点判定**：`price <= 0` 或 `quality_status === "UNAVAILABLE"` 时整块不渲染任何价格数字（避免后端 `0.0` 被渲染成 `$0.00`）。
- **降级基准不绘制**：`benchmark.source === "BUY_AND_HOLD_SELF"` 时不绘制伪基准线。
- **零未来函数铁律**：`/trend` 历史回放、`/strategy` 回测、`/trading?tab=shadow` 影子盘与 `/signals?tab=ledger` 信号记账本严格按已收盘历史切片计算。
- **反接飞刀与硬风控安全网（v3.3）**：拆合股 `±40%` 异常跳变自愈与假止损拦截；VIX 期限倒挂 / 单标 ATR 暴跌熔断 / 重磅宏观数据 15m 黑窗分级 Veto（豁免反向 ETF 暴跌误杀）；LLM 后置正则安全网强制覆盖激进抄底措辞。

### 判据：如何识别一个 `0` 是不是「缺失」哨兵

> **不能用「字段类型 + 值的大小」判断，只能用「这个值是否被构造出来表示缺失」判断。**
> 前者是模式匹配，后者必须去读产生它的那段代码。

| 字段 | 表面看 | 实际 | 正确的防法 |
|---|---|---|---|
| `plan.suggested_shares` | 股数类字段，`0` 像是哨兵 | 历史上 `plan_generator.py` 在 `TOO_SMALL` 分支曾返回字面量 `0` 表示算不出（现已统一为 `None`） | 后端统一返回 `None`，前端保留 `> 0` 防线并显示「不足 1 股」 |
| `plan.max_risk_dollars` | 金额类字段，`0` 像是哨兵 | `plan_generator.py` 按 `equity * (risk_budget_pct / 100.0)` **无条件计算**，小账户下 `$5.00` 是真值 | **不能**加闸门，否则把真实数字说成「不可用」 |

> **把真数字说成没数字，和编造数字是同一类错误。** 两个方向都要防。

同源规则：判断 `aria-controls` 是否该条件化，真正的判据是 **idref 所指向的元素是否条件挂载**（如 `mobile-nav` 仅在抽屉打开时挂载，因此必须写 `aria-controls={drawerOpen ? "mobile-nav" : undefined}`）。

## A.3 已知缺陷与可接受设计取舍

### ⚠️ 已知缺陷 · 待修

当前无已登记未修阻断缺陷。

### 其余低风险设计取舍（可接受）

| 项 | 说明 | 影响 |
|---|---|---|
| screener 10 列表 `md`~`lg` 横向滚动 | `overflow-x-auto` 设计内行为 | 非破版 |
| `QualityBadge` 数据列宽微变化 | 列宽随时间戳变化约 22px，`whitespace-nowrap` 已防折行 | 轻微列宽浮动 |
| `MotionTabs` 暂未绑定左右方向键切换 | 鼠标点击与 `Tab` 键焦点均完整可用；APG 建议项非阻断 | 键盘可用性小缺口 |
| `QualityBadge` 时间戳 `opacity-95` | 相比早期 `opacity-70` 已大幅提升可读性，实测兼顾主标签与次级时间层次 | 可读性已达预期 |

---

## 附录 B：如何使用本规范

1. **单一事实来源**：`docs/UI_UX_DESIGN_SPEC.md` 与 `QuantPilot_AI_Glacier_Glass_UI_Prompt.md` 同步描述现行 Glacier Glass v3.3 设计规范；任何令牌或路由调整需同步更新。
2. **新增页面/组件前先核对第 05–08 节与附录 A.1**：优先复用 `ui.tsx` 与 `motion.tsx` 既有原语，严禁引入零散自定义色值或 `transition-all`。
3. **数据诚实性优先于视觉**：若某条视觉诉求与「不编造数据」冲突，永远选择诚实并在附录 A.2 记录偏离。
4. **缺陷与取舍必须分开记**：缺陷不能被写成「可接受取舍」，否则后来者会将其当成正确模式复制。
5. **用机制判断，不用模式匹配**：判断缺失哨兵或条件化无障碍属性必须追溯代码生成路径，而非猜测字段类型。
