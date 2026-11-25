<div align="center">

<img src="frontend/public/images/quantpilot-logo-mark.png" alt="QuantPilot AI Logo" width="88" />

# QuantPilot AI (v3.3)

**跨市场 AI 智能投研、缠论趋势工作台与生产级量化交易闭环系统**  
*End-to-End Multi-Market AI Research, Chanlun Technical Workbench, Zero-Lookahead Backtesting Lab & Production-Hardened Algorithmic Trading Terminal*

[![CI](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com)
[![Next.js: 15](https://img.shields.io/badge/Frontend-Next.js%2015-000000.svg)](https://nextjs.org)
[![Tests: 377 Passed](https://img.shields.io/badge/Pytest-377%20Passed-16a34a.svg)](#testing)
[![UI: Glacier Glass](https://img.shields.io/badge/UI-Glacier%20Glass%20%C2%B7%20Apple%20Motion-2486EC.svg)](#glacier-ux-motion)
[![Markets](https://img.shields.io/badge/Markets-US%20%7C%20HK%20%7C%20A--Share%20%7C%20Crypto-0e7490.svg)](#pages)

</div>

---

> **核心定位**：AI 负责理解市场、构建可回溯证据链并执行反方质疑（Devil's Advocate）；确定性量化与缠论几何引擎负责信号生成、样本外验证与风险平价配仓；生产级硬风控、保护锁与多券商执行层负责不可逾越的资金安全底线；FIFO 复盘记分卡负责实盘归因与动态配权；**复杂全部留给系统，界面只呈现清晰、克制、跟手的决策信号**。

<p align="center">
  <img src="docs/screenshots/01-dashboard.png" alt="QuantPilot AI Glacier Glass 个人跨市场投资工作台" width="100%" />
</p>
<p align="center"><em>Glacier Glass 冰川玻璃工作台（<code>/</code>）：美 / 港 / A 股三市场实时开闭盘倒计时、宏观跨资产脉搏、板块热度、持仓收益、多分组命名自选池与 <code>PriceFlash</code> 跳动高亮（支持玻璃态 / 高清晰锐利视图一键切换）</em></p>

---

## ✨ 端到端量化决策与执行闭环

```mermaid
flowchart LR
    A["跨市场行情网关\n美股 · 港股 · A股 · 加密现货\n多源降级 + WAL 缓存 + 质量标记"] --> B["多维研究与信号引擎\n三维实测评分 measured_v2\n缠论分型/笔/线段/中枢/1B-3S\nAI 证据链 & 6个月事前验尸"]
    B --> C["策略验证实验室\n零未来函数逐根回测\n95% VaR/CVaR · Walk-Forward\nLedoit-Wolf 风险平价配仓"]
    C --> D["零资金影子盘\n闭合K线前向推演\nMortality Engineering\n回撤红线永久淘汰墓碑"]
    D --> E["生产级自动交易中心\n5大券商Hub · Decimal量化/T+1\n三档安全模式 · 硬风控/分级回撤\n保护锁 · AI黑天鹅Veto · 权威对账"]
    E --> F["FIFO 复盘记分卡\n实测成交滑点 bps\n止盈/止损归因曲线\n策略 t-stat 动态资金乘数"]
    F -.-> B
```

---

## 🖼️ 核心功能页面实拍展示

> 以下截图均来自本地运行中的 QuantPilot AI 真实界面（接入真实行情网关与 `LocalPaper` 模拟演示账户），无任何静态效果图伪造。

### 🆕 v3.3 新增：宏观风控铁笼 · 美股期权主力墙 · 零未来函数信号战绩记账本

#### 宏观体制与跨市场流动性风控中枢（`/` → 风险监控）
实时监控 **VIX 期限结构（`VIX / VIX3M`）四态状态机**（升水平稳 / 避险升温 / 倒挂硬刹车 / 恐慌出清右侧窗）、**跨市场流动性三因子**（`HYG/IEF` 信用利差 · `DXY` 美元指数 · `USD/JPY` 套息线）、防御因子去杠杆背离以及**美国重磅宏观数据（CPI / PPI / PCE / NFP / FOMC）60 分钟倒计时与发布前 15 分钟防插针黑窗**，并直接联动自动交易分级 Veto 闸门与 AI 研报后置风控安全网。

<p align="center">
  <img src="docs/screenshots/14-regime-risk-monitor.png" alt="VIX 期限结构倒挂硬刹车、跨市场流动性与重磅宏观数据倒计时" width="420" />
</p>

#### 美股期权主力墙与本周预期波动带（`/stock/[symbol]`）
零 API Key 自动优选美股 2~11 天周五主周期期权链，过滤 `< $0.05` 废约与深度实值换仓单，计算**方向性综合 Dollar PCR**（对 `SQQQ/SOXS/VIXY` 等反向 ETF 自动校准语义）、带新开仓异动加权的 **Call 阻力墙 / Put 支撑墙**，以及基于 ATM Straddle 测算的 **ATM IV 与本周预期波动上下轨（Expected Move）**；港股、A 股与加密资产自动静默隐藏，不产生无关噪音。

<p align="center">
  <img src="docs/screenshots/15-us-options-wall.png" alt="美股期权主力墙、方向性 Dollar PCR 与本周预期波动带" width="100%" />
</p>

#### 零未来函数信号战绩记账本（`/signals?tab=ledger`）
所有触发的价格预警、均线穿越预警与缠论趋势异动自动静默入账，严格按已收盘日线零未来函数回填 **`EOD` / `T+3` / `T+5` 收益及 `MAE / MFE`**；界面严格拆分**多头进攻胜率（LONG）**与**防守拦截有效率（BEAR_DEFENSE）**独立核算、永不混算。

<p align="center">
  <img src="docs/screenshots/16-signal-ledger.png" alt="零未来函数实盘预警与信号战绩记账本" width="100%" />
</p>

### 🆕 v3.2：OpenBB 机构级数据源 · 价格 / 均线穿越预警

#### 价格与 MA20/50/100/200 均线穿越预警中心（`/signals?tab=alerts`）
统一管理全部个性化预警：价格上穿 / 下破、均线金叉 / 跌破，创建时自动记录基线方向，**只在真正"穿越"那一刻触发一次**（不会每轮扫描重复轰炸），触发后联动已配置的 Webhook 通知；已触发 / 监控中 / 已暂停状态一目了然，可随时暂停、恢复或删除。

<p align="center">
  <img src="docs/screenshots/11-price-sma-alerts.png" alt="价格与均线穿越预警中心" width="100%" />
</p>

#### 个股页一键创建预警（`/stock/[symbol]`）
在个股页点「创建预警」即可弹出预警面板，支持价格阈值与 MA20/50/100/200 均线穿越两种模式：系统自动带入当前参考价，并按方向预填 ±5% 的建议目标价、实时显示距现价涨跌幅，**默认值由系统推断、用户只需确认**。

<p align="center">
  <img src="docs/screenshots/12-price-alert-modal.png" alt="个股页一键创建价格 / 均线穿越预警" width="100%" />
</p>

#### OpenBB 机构数据源目录与 4 层韧性遥测（`/settings`）
零 API Key 直连 CBOE CDN、Nasdaq API、SEC EDGAR XBRL 审计财报、美联储 H.15 收益率曲线与 NY Fed SOFR，可选 Finnhub 多 Key 轮换池；设置页实时展示各数据源健康状态、熔断跳过次数与逐源冷却剩余时间。

<p align="center">
  <img src="docs/screenshots/13-openbb-data-catalog.png" alt="OpenBB 机构数据源目录与 4 层韧性遥测" width="100%" />
</p>

#### 跨资产宏观：美联储 H.15 美债收益率曲线（`/` → 市场概览 · 跨资产）
首页市场概览切到「跨资产」即可看到美债 10Y / 黄金 GLD / 波动率 VIX 实时快照，以及基于美联储 H.15 官方数据的 2Y / 10Y 收益率与 10Y-2Y 利差曲线形态（正向陡峭 / 平坦 / 倒挂）自动判读。

<p align="center">
  <img src="docs/screenshots/10-macro-yield-curve.png" alt="美联储 H.15 美债收益率曲线与跨资产概览" width="100%" />
</p>

### 1. K 线趋势工作台：缠论自动画线、多周期共振与零未来函数回放（`/trend`）

基于 TradingView Lightweight Charts 与 HiDPI Canvas 叠加层，自动绘制**顶底分型、确认笔/当下生长笔、特征序列线段、`[ZD, ZG]` 中枢框与 `1B~3S` 买卖点**；右侧实时输出**周线 / 日线 / 60 分钟多空阶段共振**与双模结构交易计划（入场区间、止损防守位、T1/T2 目标位），并支持一键推入风控审批队列与零未来函数历史回放。

<p align="center">
  <img src="docs/screenshots/02-trend-chanlun.png" alt="缠论 K 线趋势工作台" width="100%" />
</p>

### 2. 策略验证实验室：零未来函数回测、95% VaR/CVaR、Walk-Forward 与风险平价（`/strategy`）

内置 6 套确定性策略（含零未来函数 `Chanlun Structure` 缠论 1B/2B/3B 策略与 `RSI + EMA Confluence` 共振计分卡），原生支持**冷静期防接飞刀、追踪止损、T1 分批止盈保本、95% VaR/CVaR 与回撤修复期统计**，并拆分为「单标深度回测」「Walk-Forward 样本外检验」「多标的扫描 & Ledoit-Wolf 风险平价配仓」三个工作区。

<p align="center">
  <img src="docs/screenshots/05-strategy-lab.png" alt="策略实验室与样本外验证" width="100%" />
</p>

### 3. 自动交易中心：硬风控闸门、分级回撤减速与一键 Kill-Switch（`/trading?tab=risk`）

代码级强制实施三档渐进资金安全模式（`只读/模拟` → `半自动人工确认` → `受控全自动实盘`），内置**单笔风险硬天花板、总仓位敞口、20 日均量流动性 ADV 限制、分级回撤（先 `-5%` 半仓减速、再 `-10%` 全线熔断）、待审单 TTL 自动过期、可组合保护锁**与红色一键急停 `Kill-Switch`。

<p align="center">
  <img src="docs/screenshots/06-trading-risk-protections.png" alt="自动交易中心硬风控闸门与 Kill-Switch" width="100%" />
</p>

### 4. FIFO 交易复盘日志与实时 Scorecard 动态配权（`/trading?tab=journal`）

对全量实盘/模拟成交执行严格 FIFO 闭环配对，量化**实测成交滑点（有符号 bps）**与**平仓归因分布（T1/T2 止盈 vs 结构止损 vs 反向信号）**，按策略维度计算**实盘收益 `t-stat` 与贝叶斯先验收缩资金乘数（`0.25x ~ 1.25x`）**，并可一键生成周期复盘报告。

<p align="center">
  <img src="docs/screenshots/08-trading-journal.png" alt="FIFO 交易复盘日志与实时 Scorecard 动态配权" width="100%" />
</p>

<details open>
<summary><strong>展开更多核心功能页面（AI 证据链研报 · 个股三维评分 · 零资金影子盘墓碑 · 自主机器人 &amp; AI Veto）</strong></summary>

<br />

#### 5. AI 证据链深度研报与 6 个月事前验尸压力测试（`/research`）
严格区分【实盘事实】【量化推断】【证伪条件】与【AI 深度解读】，每条论断附带可点击核对的 `[E1]..[En]` 实盘财报与行情证据，并内置「魔鬼代言人（Devil's Advocate）与 6 个月事前验尸」压力测试；未配置 LLM API Key 时自动运行免费的确定性 10 维证据简报。

<p align="center">
  <img src="docs/screenshots/04-research-premortem.png" alt="AI 证据链深度研报与魔鬼代言人压测" width="100%" />
</p>

#### 6. 个股深挖与 `measured_v2` 三维实测评分（`/stock/[symbol]`）
交互式 OHLC K 线 + 成交量 + MA5/20/60 均线，配合 `measured_v2` 真实财报三维评分（投资价值 / 交易时机 / 风险控制）与完整因子溯源（`measured_inputs` / `heuristic_components` / `unavailable_inputs`）。

<p align="center">
  <img src="docs/screenshots/03-stock-detail.png" alt="个股深挖与三维实测评分" width="100%" />
</p>

#### 7. 零资金影子盘与 Mortality Engineering 淘汰墓碑（`/trading?tab=shadow`）
任何策略在动用真实资金前，必须先经闭合 K 线零资金前向推演；一旦最大回撤击穿设定的死亡红线，系统自动虚拟平仓、永久封存（不可原地复活）并写入结构化「策略墓碑（Mortality Obituary）」留存教训。

<p align="center">
  <img src="docs/screenshots/09-trading-shadow.png" alt="零资金影子盘与 Mortality Engineering 淘汰墓碑" width="100%" />
</p>

#### 8. 自主交易机器人 Runner 与 AI 黑天鹅 Veto 试测器（`/trading?tab=bots`）
支持多标的自主扫描运行、Dry-Run 试跑演练、止损后冷静期防报复性交易，以及基于 48h 财报黑窗 + 退市/黑客/监管立案双语黑天鹅快讯 + 魔鬼代言人质疑的 `ALLOW / HALF / BLOCK` 实时拦截审计。

<p align="center">
  <img src="docs/screenshots/07-trading-bots.png" alt="自主交易机器人与 AI 黑天鹅 Veto" width="100%" />
</p>

</details>

---

<a id="pages"></a>

## 🧭 全站核心页面与能力矩阵

| 页面 | 路由 | 核心能力 |
|---|---|---|
| **个人投资工作台** | `/` | 美/港/A 股三市场实时开闭盘倒计时、**VIX 期限结构体制胶囊 + 跨市场流动性三因子 + 美国重磅数据倒计时**、Fed H.15 美债收益率曲线与 NY Fed SOFR、快讯相关度（1~10）与多空催化汇总、多分组命名自选池、`PriceFlash` 跳动高亮、模拟组合监控 |
| **K 线趋势工作台** | `/trend` | 浏览器式多标的快速工作标签、缠论分型/笔/线段/中枢与 `1B~3S` 自动画线、双窗格同步 MACD、周/日/60m 多周期共振、结构化交易计划一键送入审批队列、零未来函数历史回放 |
| **自动交易中心** | `/trading` | **6 大 Tab 闭环**：① 多券商账户 Hub（LocalPaper/OKX/Binance/Longbridge/IBKR） ② 硬风控闸门、分级回撤、**镜像/杠杆 ETF 互斥去重**、保护锁与 Kill-Switch ③ 委托审批、交易所权威对账与 TTL 清理 ④ 零资金影子盘与淘汰墓碑 ⑤ 自主机器人 Runner & **分级宏观/暴跌/日历 AI Veto** ⑥ FIFO 复盘日志与 Scorecard `t-stat` 配权 |
| **AI 证据链研报** | `/research` | 10 维度结构化证据简报（事实/推断/证伪分离 + `[E1]..[En]` 溯源）、魔鬼代言人 & 6 个月事前验尸压力测试、可选 OpenAI/DeepSeek/Anthropic 兼容 LLM 深度解读 + **代码级硬风控锁定与后置覆盖安全网** |
| **个股深挖** | `/stock/[symbol]` | 多标的标签快速切换、一键创建价格/均线预警、**美股期权主力墙 / 方向性 Dollar PCR / 本周 Expected Move 预期波动带**、**单标 ATR 暴跌熔断 & 疑似拆股提示**、交互式 OHLC + MA5/20/60 K 线、`measured_v2` 三维评分因子拆解与 SEC EDGAR 财报兜底溯源 |
| **多因子选股雷达** | `/screener` | 横截面多因子筛选（投资/时机/风险阈值、P/E、动态口径披露）、排序与一键跳转深挖 |
| **策略验证实验室** | `/strategy` | **3 大 Tab**：单标深度回测（6 策略 + 95% VaR/CVaR + 冷静期/追踪止损/T1分批）、Walk-Forward 样本外滚动检验、多标的扫描（支持自定义自选分组一键快填）+ Ledoit-Wolf 风险平价配仓 |
| **提醒与晨报中心** | `/signals` | L1 风险退出、L2 待复核机会、L3 观察池、个性化价格阈值 & MA20/50/100/200 均线穿越预警、**零未来函数信号战绩记账本（`EOD/T+3/T+5/MAE/MFE`，多头与防守独立核算）**、每日结构化投研晨报 |
| **数据与系统设置** | `/settings` | OpenBB 机构级数据源目录与 4 层韧性引擎遥测（并发合并 / 熔断跳过 / 冷却倒计时）、多源延迟探针、LLM 与 Webhook 脱敏配置、三维评分权重调节 |

---

## 🌐 OpenBB 机构级零 Key 数据源与 4 层韧性引擎

参考 [OpenBB](https://github.com/openbq-org/OpenBB)、[OpenStock](https://github.com/Open-Dev-Society/OpenStock) 与 [us-market-radar](https://github.com/2827173579/us-market-radar) 的数据源与实战防呆经验，构建跨市场数据网关（全部为 MIT 协议原创实现）：

| 数据源 | 接入方式 | 覆盖范围与核心能力 |
|---|---|---|
| **Yahoo Finance v8 / yfinance** | 免费零 Key（主力） | 美/港/A 股/加密复权行情、原子化前复权校验日线、60 分钟线、基础财报与**美股周五主周期期权链** |
| **CBOE Global Markets CDN** | 免费零 Key（OpenBB 机构源） | 美股与 `VIX / SPX / NDX` 权威延迟报价与历史日线兜底（`_VIX.json`） |
| **VIX 期限结构与跨市场流动性** | 免费零 Key（v3.3 新增） | `^VIX / ^VIX3M / ^VXN / ^VVIX` 期限倒挂与恐慌出清监测、`HYG/IEF` · `DXY/UUP` · `USD/JPY` 跨市场流动性三因子、夜盘期货代理（`NQ=F / ZB=F / GC=F`） |
| **ForexFactory 美国重磅宏观日历** | 免费零 Key（v3.3 新增） | 聚焦 CPI / 核心 CPI / PPI / PCE / 非农 NFP / FOMC 三星重磅数据与发布前 15 分钟防插针黑窗 |
| **Nasdaq Official Public API** | 免费零 Key（OpenBB 机构源） | 美股官方报价、历史日线、行业分类/远期 PE 概况与财报日历 |
| **SEC EDGAR XBRL Company Facts** | 免费零 Key（OpenBB 机构源） | 美国证监会官方 10-K 审计财报库（合规 `User-Agent` + 24h CIK 缓存），自动补齐毛利率、ROE、自由现金流与营收/利润增速 |
| **Federal Reserve H.15 & NY Fed SOFR** | 免费零 Key（OpenBB 机构源） | 美联储 H.15 美债期限结构（`3M–30Y`、`10Y-2Y` 倒挂利差）、纽约联储 `SOFR` 隔夜利率与 `^TNX` 权威备份 |
| **腾讯行情 / OKX & Binance / Stooq** | 免费零 Key | A 股主力实时与前复权 K 线、港美股备用、加密货币 24/7 双交易所现货与长周期日线归档 |
| **Finnhub Key Pool / FRED** | 可选免费 Key 增强 | 支持 `.env` 配置逗号分隔 `FINNHUB_API_KEYS` 多 Key 轮询与 HTTP 429 自动切换 |

- **4 层韧性控制 + 拆合股自愈守护**（`backend/data_gateway/resilience.py`, `split_guard.py`）：① 并发同标的请求合并（In-Flight Coalescing） ② Per-Provider 并发槽位限制 ③ HTTP 429 熔断冷却与半开恢复探测 ④ 多 Key 轮换池 + **拆合股 `±40%` 异常跳变自愈与未确认假止损拦截**。

---

## 🛡️ 生产级风控与工程加固体系

借鉴并吸收了 [Freqtrade](https://github.com/freqtrade/freqtrade)、[TradingAgents](https://github.com/TauricResearch/TradingAgents)、[ai-hedge-fund](https://github.com/virattt/ai-hedge-fund)、[NautilusTrader](https://github.com/nautechsystems/nautilus_trader)、[vn.py](https://github.com/vnpy/vnpy)、[OpenBB](https://github.com/openbq-org/OpenBB)、[OpenStock](https://github.com/Open-Dev-Society/OpenStock) 与 [us-market-radar](https://github.com/2827173579/us-market-radar) 等成熟开源项目的工程实践，构建了以下不可逾越的底层防线：

1. **多券商统一抽象与静态加密金库**：统一 `BrokerAdapter` 接口接入 LocalPaper、OKX、Binance、Longbridge（长桥）与 IBKR；所有 API Secret 使用 `cryptography.fernet.Fernet`（AES-128-CBC + HMAC-SHA256）加密存储，密钥通过环境变量 `QUANTPILOT_MASTER_KEY` 或 `0600` 权限本地密钥文件管理，接口永不回显明文。
2. **`Decimal` 跨市场精准量化器与交易规则守护**（`backend/trading/quantizer.py`）：
   - **A 股**：强制 100 股整数手买入向下取整、0.01 元价差，并在 `RiskGuard` 中拦截 **T+1 当日买入当日卖出** 违规委托。
   - **港股**：严格按 HKEX Part A 阶梯价差表对齐挂单价格与标准每手股数。
   - **美股 / 加密现货**：自动按价位量化 tick（`$1+` 0.01 / `< $1` 0.0001），加密现货校验最小名义金额 `MIN_NOTIONAL >= $10`。
3. **分级回撤减速、组合级硬风控与镜像 ETF 互斥**（`backend/trading/risk_guard.py`）：
   - 单笔风险上限（硬天花板 5%）、单标仓位上限、账户总仓位敞口上限（默认 95%）、20 日均量流动性 ADV 占比上限（默认 2%）、单日亏损熔断（-4%）。
   - **分级回撤控制**：组合回撤达到 `-5%` 时自动将所有新开仓规模减半（`0.5x`，不把削减资金再分配给其他标的）；触及 `-10%` 总回撤线直接触发熔断急停。
   - **镜像/杠杆 ETF 持仓互斥**：自动拦截同底层镜像标的叠加开仓或自相矛盾对冲（如已持 `QQQ` 再买 `TQQQ/SQQQ`、已持 `SOXL` 再买 `SOXS`）。
4. **宏观风控铁笼与分级 AI 黑天鹅 Veto**（`backend/services/market_regime.py`, `backend/trading/ai_veto.py`, `backend/research/service.py`）：
   - **硬拦截（`VETO_BLOCK`）**：VIX 期限倒挂或极端恐慌（`VIX/VIX3M >= 1.00` 或 `VIX >= 30`）、单标 ATR 自适应暴跌熔断 / 日内冲高跳水断头铡刀 / 3 日防接飞刀冷却（豁免 `SQQQ/SOXS/VIXY` 反向 ETF）、美国重磅宏观数据（CPI/PPI/PCE/NFP/FOMC）发布前 15 分钟至公布后 5 分钟防插针黑窗、48h 财报黑窗与高危黑天鹅快讯。
   - **半仓保护（`REDUCE_HALF`）**：跨市场流动性三因子（`HYG/IEF` · `DXY` · `USD/JPY`）单因子收紧自动半仓，双因子共振叠加 `force_human_confirm` 强制人工复核。
   - **LLM 后置风控安全网**：硬风控锁激活时自动向大模型注入防守铁律，并对生成文本执行后置正则复核，命中未否定激进抄底措辞即强制追加代码级红警覆盖条。
5. **可组合交易保护锁（Protections）**（`backend/trading/protections.py`）：
   - `StoplossGuard`：24 小时内累计触发 ≥ 3 次止损平仓，自动全局锁定新开仓 6 小时。
   - `LowProfitSymbolGuard`：单个标的近 7 天已平仓 ≥ 3 笔且累计收益率低于 `-3%`，自动将该标的隔离冷静 24 小时。
6. **交易所权威对账与待审单 TTL 过期**（`backend/trading/execution_service.py`）：
   - 定时调度器与手动按钮双重执行未结委托对账，兼顾合约 `positions` 与加密现货 `balances` 推导实际成交状态；
   - `SEMI_AUTO` 待人工确认委托超时（默认 60 分钟）自动转为 `EXPIRED`，杜绝过期陈旧信号被误点追单；
   - 只读网络查询统一走指数退避重试 `retry_readonly()`，**下单/撤单写操作绝不盲目重试**防止重复成交。
6. **数据诚实性与零未来函数铁律**：
   - 所有行情与财报均标注数据源、时区与质量状态（`REALTIME / DELAYED / EOD / STALE / UNAVAILABLE`），**绝不用 `0` 或假平线冒充缺失数据**；
   - `/trend` 历史回放与 `/strategy` 策略回测严格按当前闭合 K 线切片计算，彻底杜绝未来函数偷看。

---

<a id="glacier-ux-motion"></a>

## 🎨 Glacier Glass 视觉体系、极简 UX 与 Apple 级动效工艺

- **Glacier Glass 冰川玻璃视觉 & 双清晰度视图**：以冰川浅蓝渐变画布、半透明磨砂卡片、柔和边缘高光与等宽财务数字排版（`tabular-nums`）重塑全站 9 大工作区；顶栏支持一键切换「冰川玻璃态（Glass）」与「高对比锐利视图（Crisp）」，兼顾视觉通透与高密度财务报表可读性。
- **「复杂留给系统，不留给用户」8 项交互准则**：
  - **智能输入归一与跨市场自动推导**：全局搜索与标的输入支持中文别名与裸代码（输入 `腾讯` → `0700.HK`、`茅台` / `600519` → `600519.SH`、`nvda` → `NVDA`），并自动匹配对应币种（`$` / `HK$` / `¥`）与 A 股 100 股整数手。
  - **此刻没用的不出现，常用的触手可及**：策略页进入即自动运行默认回测、高级风控参数默认折叠并展示当前摘要；手动试单支持一键「取现价」、市价单自动切换为参考价核算并实时预览名义金额与止损幅度；选股雷达内置 4 组策略预设与前端秒级重排。
  - **防误碰、可撤销、不打断**：全站移除生硬原生 `confirm/alert`，统一为毛玻璃 `<ConfirmDialog>` 确认层；红色 `Kill-Switch` 升级为 **5 秒两步确认倒计时**；移出自选弹出 **5 秒「撤销」Toast**；后台刷新静默更新且不丢失当前 K 线缩放区间与阅读位置；专业术语（VaR/CVaR、夏普、ADV、TTL、中枢、MFE/MAE 等）均附 `<InfoTip>` 就地解释。
- **Apple 级 12 类状态变化动效系统**：
  - 统一弹簧（`--ease-spring`）与指数减速（`--ease-out-expo`）曲线及 5 档克制时长（`120ms ~ 520ms`），杜绝零散 `transition-all`。
  - 全站 Tab 使用 GPU 实测滑动 Pill / 渐变下划线指示器（`<MotionTabs>`）、按钮加载态保持 **`0.0px` 宽度稳定**（防布局抖动）、数值跳动与抽屉/弹窗全程**可打断跟手**，并严格尊重系统 `prefers-reduced-motion: reduce`（折叠位移动画的同时保留加载呼吸反馈）。

---

## 🏛️ 技术架构与目录结构

| 层级 | 技术栈 |
|---|---|
| **前端金融终端** | Next.js 15 (App Router) · React 19 · TypeScript · Tailwind CSS · TradingView `lightweight-charts` · Recharts · Lucide Icons |
| **后端决策编排** | Python 3.12 · FastAPI · SQLAlchemy 2 · APScheduler · NumPy / Pandas / SciPy · `cryptography` (Fernet) |
| **存储与缓存（双模）** | 默认零配置：**SQLite (WAL 模式) + 内存 LRU**；生产扩展：**PostgreSQL 16 + TimescaleDB + Redis 7** |
| **质量保障** | Pytest（364 项离线自动化测试）· `tsc --noEmit` · Next.js 生产构建 · Playwright 实测 CLS/FPS 验收 · GitHub Actions CI |

```text
QuantPilot-AI/
├── backend/
│   ├── api/                 # FastAPI 路由（market/scoring/research/trend/backtest/signals/alerts/trading/settings）
│   ├── backtest/            # 零未来函数回测引擎、6 大内置策略、VaR/CVaR、Walk-Forward 与风险平价
│   ├── data_gateway/        # 跨市场多源网关（OpenBB 机构零 Key 源 + 4 层韧性引擎）、增量入库与定时调度器
│   ├── intelligence/        # 多市场快讯聚合（相关度 1~10 + 多空催化）、命名自选分组与事件影响分析
│   ├── research/            # 10 维确定性证据简报与 6 个月事前验尸（Pre-Mortem）引擎
│   ├── scoring/             # measured_v2 三维实测评分（投资价值 / 交易时机 / 风险控制）
│   ├── services/            # 个性化价格阈值与 MA20/50/100/200 均线穿越预警引擎（联动 Webhook）
│   ├── trend/               # 缠论几何引擎（分型/笔/线段/中枢/背驰/1B-3S）、多周期共振与结构监测
│   ├── trading/             # 多券商 Broker Hub、Fernet 金库、Decimal 量化器、硬风控、保护锁、影子盘、机器人、AI Veto、FIFO 复盘
│   └── tests/               # 364 项自动化单元测试与端到端回归测试
├── frontend/
│   ├── public/images/       # 官方品牌 Logo、Glacier Glass 画布纹理与侧栏装饰资源
│   └── src/
│       ├── app/             # 9 大核心交互页面（/, /trend, /trading, /research, /stock/[symbol], /screener, /strategy, /signals, /settings）
│       ├── components/      # motion.tsx (含 PriceFlash)、SymbolTabStrip、PriceAlertModal、ChanlunChart、Trading/Shadow/Journal 面板等
│       ├── hooks/           # useLiveQuotes 可见性感知批量行情轮询
│       └── lib/             # 类型安全 API 客户端、三市场实时开闭盘倒计时（marketSession.ts）、跨市场格式化与动效 Hooks
├── docs/
│   ├── UI_UX_DESIGN_SPEC.md # 产品视觉与信息架构规范及附录 A 实现对照表
│   └── screenshots/         # 最新 Glacier Glass 真实运行界面实拍截图
└── docker-compose.yml       # TimescaleDB + Redis + FastAPI + Next.js 一键编排
```

---

## 🚀 快速启动指南

### 方式一：本地零配置极速启动（推荐开发体验）

默认采用 **SQLite（自动开启 WAL 并发模式）+ 内存 LRU 缓存**，无需安装 Docker 或外部数据库即可直接运行。

#### 1. 克隆项目
```bash
git clone https://github.com/curtainchris233-hub/QuantPilot-AI.git
cd QuantPilot-AI
```

#### 2. 启动后端服务（FastAPI）
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # 可选：配置 LLM API Key 或 QUANTPILOT_MASTER_KEY
python main.py
```
> 后端运行于 `http://127.0.0.1:8000`，Swagger 交互式 API 文档位于 `http://127.0.0.1:8000/docs`。

#### 3. 启动前端终端（Next.js 15）
```bash
cd frontend
npm install
npm run dev
```
> 浏览器访问 `http://localhost:3000` 即可进入工作台。

---

### 方式二：Docker Compose 生产级部署（TimescaleDB + Redis）

```bash
docker-compose up --build -d
```

服务端口一览：
- **Web 金融终端**：`http://localhost:3000`
- **FastAPI 后端**：`http://localhost:8000`
- **TimescaleDB (PostgreSQL 16)**：`localhost:5432`
- **Redis 7**：`localhost:6379`

### 关键环境变量说明（`backend/.env`）

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/quantpilot.db` | 数据库连接串，支持 SQLite（WAL）或 PostgreSQL/TimescaleDB |
| `USE_REDIS` / `REDIS_URL` | `false` / `redis://localhost:6379/0` | 设为 `true` 启用 Redis 缓存，断连时自动降级至内存 LRU |
| `QUANTPILOT_MASTER_KEY` | 自动生成本地 `0600` 密钥文件 | Fernet 券商凭证金库主密钥，生产/Docker 部署强烈建议通过环境变量注入 |
| `DEFAULT_LLM_PROVIDER` / `LLM_API_KEY` | `deepseek` / 留空 | 可选 OpenAI / DeepSeek / Anthropic 兼容大模型配置；留空时系统免费运行确定性证据链模式 |
| `SEC_EDGAR_USER_AGENT` | 合规默认 UA | SEC EDGAR XBRL 官方财报接口要求携带的标识头（无需 API Key） |
| `FINNHUB_API_KEYS` / `FRED_API_KEY` | 留空（可选增强） | 可选：支持逗号分隔多 Finnhub Key 429 自动轮换；零 Key 时 CBOE/Nasdaq/SEC/Fed H.15 开箱即用 |

---

<a id="testing"></a>

## 🧪 自动化测试与质量保障

所有后端测试均在离线隔离环境下运行，无需外部 API Key：

```bash
# 后端全量测试（377 passed）
cd backend
python -m pytest -v

# 前端 TypeScript 类型检查与生产构建
cd frontend
npx tsc --noEmit && npm run build
```

---

## 🗺️ 迭代进度与路线图

- [x] **Phase 0–2**：跨市场行情网关（美/港/A 股）、双模存储与缓存、`measured_v2` 三维实测评分与证据链研报
- [x] **Phase 3**：个人多市场工作台、快讯影响分析抽屉与 **缠论 K 线趋势工作台（`/trend`）**
- [x] **AI Trading Phase A–C**：多券商 Hub（LocalPaper/OKX/Binance/Longbridge/IBKR）、Fernet 加密金库、硬风控与 Kill-Switch、零未来函数回测 + WFO + Ledoit-Wolf 风险平价、零资金影子盘与 Mortality 墓碑、自主机器人 + AI 黑天鹅 Veto、6 个月事前验尸、FIFO 交易复盘记分卡
- [x] **生产级工程加固（PR #8–#9）**：`Decimal` 跨市场手数/价差与 A 股 T+1 防线、分级回撤减速、总仓位/ADV 上限、交易所权威对账与待审单 TTL 过期、可组合保护锁（`StoplossGuard` / `LowProfitSymbolGuard`）、实盘 `t-stat` 动态资金乘数、SQLite WAL 并发优化
- [x] **Glacier Glass 视觉重塑、极简 UX 与 Apple 级动效工艺（PR #10–#11）**：Glacier Glass 冰川玻璃设计系统 + 官方品牌 Logo + 双清晰度视图（Glass / Crisp）；按 8 项「复杂留给系统」准则重构全站 9 页交互（中文/裸代码智能识别、防误碰确认层、5 秒撤销 Toast、Kill-Switch 两步倒计时、就地术语气泡）；建立 12 类状态变化统一动效体系并完成 Playwright CLS/FPS 实测验收
- [x] **OpenBB 机构级数据源与 OpenStock 体验升级（PR #12，已合并）**：零 Key 接入 CBOE CDN、Nasdaq API、SEC EDGAR XBRL 审计财报、美联储 H.15 收益率曲线与 NY Fed SOFR + 4 层韧性引擎（并发去重/熔断冷却/多 Key 轮换）；上线个性化价格与 MA20/50/100/200 均线穿越预警（联动 Webhook）、多分组命名自选池、多标的快速标签栏、三市场开闭盘倒计时、`PriceFlash` 跳动高亮与快讯相关度/多空催化评分
- [x] **v3.3 宏观风控铁笼、零未来函数信号记账本与期权主力墙升级（PR #13）**：VIX 期限结构四态状态机（倒挂硬刹车 / 恐慌出清右侧窗）+ 跨市场流动性三因子（`HYG/IEF · DXY · USD/JPY`）+ 防御因子背离；单标 ATR 暴跌熔断 & 3 日防接飞刀冷却、镜像/杠杆 ETF 持仓互斥、LLM 后置风控覆盖安全网；全量预警零未来函数 `EOD/T+3/T+5/MAE/MFE` 信号记账本（多头与防守独立核算）与拆合股 `±40%` 自愈守护；美股周五主周期期权主力墙 / 方向性 Dollar PCR / ATM Expected Move 预期波动带 + 美国重磅宏观日历（CPI/PPI/PCE/NFP/FOMC）发布前 15 分钟防插针黑窗
- [ ] **Next — 实时流与深色终端扩展**：WebSocket 盘中行情推送、Glacier Dark 夜间低眩光主题、多账户跨币种组合净值归因与移动端快捷审批体验

---

## ⚠️ 风险提示与开源协议

> **免责声明**：QuantPilot AI 仅面向个人学习、量化策略研究、历史验证与模拟盘演练，**不构成任何证券、期货或加密资产的投资建议**。任何实盘交易均伴随本金亏损风险，开启 `LIVE_AUTO` 或连接真实资金账户前请务必充分验证并独立承担交易责任。

本项目基于 [MIT License](LICENSE) 开源协议发布。
