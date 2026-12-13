# 11 · QuantPilot AI 2.0 高保真视觉探索与交互原型规格说明书

> **文档编号**：`QP2-ARCH-11`（Deliverable 11 · Round 4 High-Fidelity Prototype & Verification Spec）  
> **架构定位**：规范 QuantPilot AI 2.0 两套静态零构建交互式 HTML 高保真原型的完整设计、录制样例数据口径、WCAG 2.2 AA 实测对比度指标、4 条端到端可点击交互演示链路及 Playwright 四视口自动化验收清单：  
> 1. **三方向视觉与交互对照原型**：`docs/v2_architecture/prototype/directions.html`  
> 2. **全站可交互桌面工作台高保真原型**：`docs/v2_architecture/prototype/index.html`  
> **裁决对齐**：严格执行 Round 2 Panel A & B 全部裁决——锁定 **方向 C（Hybrid Workbench）** 为唯一官方实现方向，彻底清除主观 3D/6D 评分（全面使用客观体制 + 策略证据 + 硬指标三联原语），严守 `44px` 顶栏、`56px / 184px` 两态侧栏、`>=55%` 主图宽度与显式样例数据披露红线。

---

## 1. 三视觉方向对照规范（`docs/v2_architecture/prototype/directions.html`）

为确保视觉定案建立在真实投研内容与可量化人因指标之上，而非主观空谈，`docs/v2_architecture/prototype/directions.html` 使用**完全同一份静态录制真实口径数据集**，通过顶部三联实时切换器 **`[Direction A: Apple Pro | Direction B: Terminal | Direction C: Hybrid Workbench (推荐锁定)]` + `[浅色 Light | 深色 Dark]` + `[红涨绿跌 CN | 绿涨红跌 US]` + `[紧凑 34px | 舒适 40px]`**，直观呈现三套桌面架构的空间效率、阅读护眼度与视觉质感差异。

### 1.1 统一录制对照基准数据集（严格零主观 3D/6D 总分）

> **强制口径声明（对齐仲裁 3.3 & 8.3）**：已彻底移除 Round 1 草案中的 `3D 评分 78（强）` 与 `6D 研究分 81`，全部替换为可独立复算的三联客观证据原语（Evidence Triad），Wilder 平滑明示，缺失或非适用字段一律渲染中性灰 `—`。

| 数据模块 | 三方向完全一致的真实录制样例字段（仅变视觉承载方式） |
| :--- | :--- |
| **顶部宏观与环境条** | `US10Y 4.31% (▲ +4bp)` · `VIX 14.82 (▼ -0.64)` · `DXY 105.42 (▲ +0.18%)` · `客观体制：低波上行 · HV20 42%分位` · `Tier A 官方源 · 延迟 15m` |
| **主标的身份（NVDA）** | `NVDA · NVIDIA Corp (NASDAQ)` · `USD 138.42` · `▲ +3.82 (+2.84%)` · `已收盘 1D` · **`2/6 策略命中 · 挤压突破 OOS +0.42R (N=24)`** · `RS20d +8.4%` · `SEC 10-Q 毛利率 75.2%` |
| **单一真源技术指标（Wilder）** | `RSI(14) 61.4` · `ATR(14) USD 4.18 (3.02%)` · `EMA20 131.80` · `EMA50 124.55` · `1H 已收盘` · `4H RTH_AM 已收盘` |
| **左栏自选样本（Watchlist）** | `NVDA 138.42 ▲+2.84% [2/6命中]` / `MSFT 428.15 ▲+0.62% [1/6命中]` / `AAPL 229.80 ▼-0.41% [0/6命中]` / `TSLA 254.10 ▼-3.18% [偏弱震荡]` / `0700.HK 347.20 ▲+1.15% [1/6命中]` / `BTC-USD 94,280 ▲+1.92% [财报 — 不适用]` |
| **底部策略与账本样本** | `SqueezeBreakout-v2.3 [local_paper · 运行中]` OOS Sharpe `1.64` / MaxDD `-11.2%` / 胜率 `58.3% (N=36)`；`TrendPullback-v1.8 [shadow_virtual · 前向]` `样本不足 (N=8)`；`MeanRev-RSI-v1 [RETIRED_OBITUARY 已淘汰]` OOS Sharpe `0.31` / MaxDD `-24.8%`；`核心长仓组合 [manual_imported]`（与模拟盘物理隔离、绝不加总） |

### 1.2 三视觉方向核心几何、令牌与实测对比矩阵（1440×900 基准）

| 评估维度 | **Direction A：Apple Professional** | **Direction B：Financial Terminal** | **Direction C：Hybrid Workbench（官方锁定）** |
| :--- | :--- | :--- | :--- |
| **设计哲学** | 克制 macOS 原生生产力纸面美学（大圆角卡片 + 16px 留白） | 现代高密度暗黑终端（零圆角、零留白、1px 全铺拼贴） | **Apple 桌面生产力外壳 × 金融终端细线停靠数据平面** |
| **Light 地面 / 表面 / 强调** | `#F5F5F7` / `#FFFFFF` / `#0071E3` (`#0066CC` 字) | `#F0F3F7` / `#FFFFFF` / `#1E53E5` | **`#F5F5F7` / `#FFFFFF` / `#0071E3` (`#0066CC` 字)** |
| **Dark 地面 / 表面 / 抬升** | `#0A0A0C` / `#1C1C1E` / `#2C2C2E` | `#0B0E14` / `#131722` / `#1E222D` | **`#0B0F17` / `#141923` / `#1C2331`** |
| **Topbar / Sidebar / 表格行高** | `56px` / `184px (折 64px)` / `44px` | `36px` / `44px` / `28px` | **`44px` / `56px ↔ 184px` / `34px (舒适 40px)`** |
| **1440×900 主 K 线画布占比** | `40%–44%`（卡片边距吞噬 35%+ 面积） | `58%–65%`（全屏 `88%+`） | **`58.3%` 默认宽 / `66%` 折底栏 / `>=88%` 按 `F` 全屏** |
| **1440×900 单屏表可见行数** | `11–13` 行（偏低，频繁翻页） | `22–26` 行（极高，但长文压迫） | **`17–19` 行（紧凑） / `14–15` 行（舒适）+ 研报 `14px/1.71`** |
| **玻璃白名单 (`backdrop-filter`)** | 三处白名单（顶栏/弹层/主 CTA） | `0` 处（全硬实底） | **严守三处白名单，主体数据 100% 不透明实底** |
| **加权总分（满分 10.00）** | `8.00` | `7.55` | **`9.18`（唯一帕累托最优胜出）** |

### 1.3 WCAG 2.2 AA 对比度实测验证清单（`directions.html` 内置实时对比度自检徽标）

三套方向在 `directions.html` 中均通过数学对比度校验，其中锁定方向 **Direction C** 的全部关键前景/背景对实测指标如下（AA 正文门槛 `>= 4.50:1`，UI 控件边界门槛 `>= 3.00:1`）：

| 语义角色 | Light 色对与实测对比度 | Dark 色对与实测对比度 | 达标判定 |
| :--- | :--- | :--- | :---: |
| 主正文 / 现价 (`ink-primary`) | `#1D1D1F` on `#FFFFFF` → **`16.83:1`** | `#F2F4F8` on `#141923` → **`15.99:1`** | AAA |
| 正文研报 / 表格 (`ink-secondary`) | `#424245` on `#FFFFFF` → **`10.01:1`** | `#B5BDCB` on `#141923` → **`9.31:1`** | AAA |
| 表头 / 图例 (`ink-muted`) | `#5F5F63` on `#FFFFFF` → **`6.36:1`** | `#939DB0` on `#141923` → **`6.45:1`** | AA+ |
| 时间戳 / 微元信息 (`ink-subtle`) | `#68686D` on `#F5F5F7` → **`5.09:1`** (`#FFF` `5.54:1`) | `#838D9F` on `#1C2331` → **`4.70:1`** (`#141923` `5.26:1`) | AA |
| 实心主 CTA (`on-accent / accent-fill`) | `#FFFFFF` on `#0071E3` → **`4.70:1`** | `#08111F` on `#0A84FF` → **`5.19:1`** *(彻底避开白字 3.65:1 失败)* | AA |
| 强调文字链接 (`accent-text`) | `#0066CC` on `#EBF2FD` → **`4.94:1`** (`#FFF` `5.57:1`) | `#64A8FF` on `#1A3252` → **`5.29:1`** (`#141923` `7.20:1`) | AA+ |
| 涨跌软底胶囊（红 / 绿） | `#C02A42` on `#FDECEF` **`5.05:1`** / `#0F7647` on `#DFF5EA` **`4.97:1`** | `#FF7A8C` on `#3D1822` **`6.22:1`** / `#3CE095` on `#0E3426` **`7.99:1`** | AA+ |
| 历史回放锁态条 (`replay-lock`) | `#7C3F00` on `#FEF3C7` → **`7.34:1`** | `#FCD34D` on `#3B2608` → **`9.93:1`** | AAA |
| 控件边框 (`border-control`) | `#8A8A8F` on `#FFFFFF` → **`3.44:1`** | `#7E889B` on `#141923` → **`4.93:1`** | AA (UI) |
| 图表 6 色序列 (`--qp-chart-1..6`) | 全部 `5.02:1` – `7.10:1` on `#FFFFFF` | 全部 `6.54:1` – `10.54:1` on `#141923` | AA+ |

---

## 2. 全站可点击桌面交互原型规范（`docs/v2_architecture/prototype/index.html`）

`docs/v2_architecture/prototype/index.html` 是零外部打包依赖、单文件/原生 ES Module 即可在浏览器或 Playwright 中直接运行的 **Direction C（Hybrid Workbench）完整桌面级交互原型**，1:1 复刻 QuantPilot AI 2.0 的空间骨架、交互状态与业务闭环。

### 2.1 全局交互外壳与 7 大视图覆盖清单

| 交互层 / 视图 | 原型必须具备的真实可点击能力 |
| :--- | :--- |
| **全局桌面外壳 (Shell)** | 精确 `44px` Topbar + `56px / 184px` 两态左导航轨（`⌘\` 切换，切至 WS03 自动收至 `56px`）+ 实时 `⌘K` 命令面板（支持搜标的/主题/预设/`>`命令）+ `[浅色\|深色]`、`[CN\|US 涨跌]`、`[紧凑 34px\|舒适 40px]`、`[隐私遮罩 ⌘⇧P]` 全局切换 + 常驻 `模拟模式 · 实盘关闭` 锁标 + 不可隐藏的**静态样例数据披露条** |
| **WS01 今日工作台 (`/`)** | 增量水位线切换器、一键全部标已读 & 单项 `E` 标已读、分市场独立状态条、P0 失效计划 / P1 新 `FORMAL` 机会 / P2 结构变化 1-Click 深链直达 WS03、C1 账本隔离切换、到期假设复盘与续接会话 |
| **WS02 市场与自选 (`/market`)** | Left Universe + 9 大规范 slug 主题透镜（带 `仅发现入口` 徽标）+ 5 视图切换（筛选表 / 多策略扫描 / 板块热力图 / 异动雷达 / 产业主题中枢）+ 即时客观条件芯片过滤 + 右侧快捷预览（带迷你 K 线与客观体制）+ **「送入终端队列」**与往返 `scrollTop`/筛选状态 100% 保留 |
| **WS03 证券研究 (`/stock/:symbol`)** | `<=108px` 压缩顶栏 + 可真实鼠标拖拽的 1px 分屏器（硬锁 Center `>=55%` 宽度，双击复位）+ 5 大可切换工作区预设 + 多标的标签条（`⌥[`/`⌥]`）+ 高保真交互 K 线画布（切 `15m/1h/4h/1d/1w/1mo`、切单图/`1d+4h`、开关 EMA/PO3/SMC/AVWAP/Volume Profile[`柱内估算 · 非逐笔 Tick` 披露]/缠论/策略标记）+ **可鼠标拖拽的 Entry/SL/TP 计划线**（实时联动右侧 `R-multiple` 与建议股数）+ **真实可步进的 `ReplayBarrierContext` 历史回放**（`R` 激活 3px 琥珀顶边、`←`/`→`/`Space` 裁剪未来 K 线、遮罩非 PIT 模块、禁用模拟下单并亮出 Copilot 大模型参数记忆局限声明）+ 4 个 Right Dock 页签（Tab 1 严禁主观总分！）与 4 个 Bottom Dock 页签 |
| **WS04 策略实验室 (`/strategy`)** | 8 步研究轨交互切换 + `[普通模式 \| 专业模式]` 共享同一 `StrategySpec v2` 实时编辑（修改任一参数即刻将 Step 4–7 转为 `STALE` 态并禁用旧版晋升）+ NL 起草模拟歧义澄清与 L1 `dsl_ast` `RESEARCH_DRAFT` 预览 + `survivorship_coverage_ratio < 95%` 警示 + 视图 2（Polars 因子与 6 家族矩阵，左侧二级列表无第 3 横条）+ 视图 3（DSR `N_trials` 与含 `rsi_reversion@v2 REVOKED_NON_REPRODUCIBLE` 的死亡日志） |
| **WS05 交易机会 (`/opportunities`)** | 严格最多 2 层顶栏 + `[看板 Kanban \| 高密度表]` 切换 + `Watch → Near (0.32 ATR) → Triggered → Plan → Executed` + `Invalidated/Expired` 完整跃迁演示 + 确认计划瞬间生成只读冻结快照 + 1-Click 直达 WS03 触发柱 + 视图 2（版本锁与 A09 6 元组去重四时间戳）+ 视图 3（双轨 `v1` 归档与 `v2` 多窗口/计划记分卡） |
| **WS06 投资组合与复盘 (`/portfolio`)** | 顶层 **4 账本物理隔离切换器**（`local_paper` / `shadow_virtual [只读]` / `manual_imported` / `broker_readonly`）零混算 + `UNVALUED` 未估值诚实卡片 + 三态归因含独立 `"未归因"` 行 + 4 法配置工作室（可一键触发约束冲突 `INFEASIBLE` 诊断）+ 4 步 CSV/公司行动导入 Diff 模态 + Sub-view B 盈亏日历联动 + 只读 🔒 原始判断对比可编辑 ✎ 盘后笔记 + 3 表 `investment_hypotheses` 假设账本 |
| **系统设置 (`/settings`)** | 6 大左导航紧凑分区：§1 5 源 US-First 额度监控与降级排序（无 Stooq / 规避 Binance 451）；§2 可实际点击运行的 **A34 沙箱恢复演练**（支持在「正常备份包」与「篡改现金 0.05 元脏账包 → `422 LEDGER_CONSERVATION_FAILED`」间切换演练）；§3 AI 路由（切 `Local Ollama 127.0.0.1:11434` 点亮绿色零外发徽章 + 展开最近 10 次脱敏出境载荷抽屉）；§4 只读券商与 `LIVE_LOCKED_OFF` 锁；§5 主题/密度/快捷键总表；§6 可选 VPS 诚实 `仅本机运行` 与模拟已连接 7 态切换 |

---

## 3. 四条端到端可点击 E2E 演示链路（PART 10 Round 4）

`index.html` 内置引导器（右上角可展开「4 条 E2E 验收走查导览」浮层，不遮挡工作区），支持评审者或 Playwright 脚本完整点击走通全部四条主干闭环：

### Flow 1：今日工作台 Delta 分诊 → 1-Click 证券终端精准核验 → 返回保持水位线
1. **起点**：位于 WS01（`/`），观察未读计数 `未读 7`、分市场独立状态胶囊及 P0 项 `NVDA · 触及 TP1 (+2.1R)` 与 P1 项 `AVGO · 挤压突破 (FORMAL, N=24)`。
2. **交互动作**：按 `J` 选中 P1 `AVGO`（或点击 `[打开]`）→ 跳转 WS03（`/stock/AVGO`），全局导航轨自动收至 `56px`，主图高亮触发 K 线，右侧 Tab 1 自动定位 `挤压突破` 逐条条件明细（**0 处主观 3D/6D 分**）。
3. **闭环校验**：点击返回（或 `⌘1`）回到 WS01，按 `E` 将该条标为已读 → 断言未读计数减 1、已读态持久保留且未发生整页布局跳动。

### Flow 2：市场发现 9 主题筛选 → 推送终端队列 → 回放防未来与计划线拖拽 → 无损返回
1. **起点**：按 `⌘2` 进入 WS02（`/market`），在左栏点击规范主题 `optical_interconnect`（可见 `仅发现入口 · 非策略强制过滤` 徽标），叠加客观条件 `RS20d > 0` 并按 `RVOL` 降序，向下滚动列表后点击「将当前列表送入研究终端队列 →」。
2. **交互动作**：进入 WS03，左栏载入筛选队列，按 `J` 切标至 `NVDA`；勾选 `VP` 核验画布右上角出现 `基于已收盘 K 线 OHLCV 柱内估算，非逐笔 Tick` 徽标；按 `P` 激活交易计划线并拖拽止损位，核验右侧 Tab 4 `R-multiple` 与建议股数实时联动；按 `R` 激活 **`ReplayBarrierContext`**，验证全宽 `3px` 琥珀顶边出现、按 `←`/`→` 步进截断未来 K 线、模拟下单按钮禁用、Tab 2 非 PIT 卡显示隔离遮罩、Tab 3 Copilot 顶部常驻大模型预训练参数记忆局限声明。
3. **闭环校验**：按 `Esc` 退出回放，点击顶部 `← 返回市场发现` → 断言 WS02 原主题、过滤芯片、排序与滚动位置（`scrollTop`）100% 无损恢复。

### Flow 3：策略实验室 8 步安全起草与死亡日志 → 机会中心版本锁与精确触发核验
1. **起点**：按 `⌘4` 进入 WS04（`/strategy`），在普通模式输入自然语言策略点击编译 → 核验仅生成 L1 `dsl_ast`、明确 `NEXT_OPEN` 与 `MARKET_REALISTIC`（零硬编码 `slippage_bps`）、状态强制锁为 `RESEARCH_DRAFT`；随后微调 RSI 阈值 → 断言顶部 Step 4–7 立即变为 `STALE` 态并禁用旧 OOS 晋升。
2. **交互动作**：切至「知识库与死亡日志」核验 `rsi_reversion@v2 (REVOKED_NON_REPRODUCIBLE)`、`0/6 Validated` 诚实基线与不可扣减的 DSR `N_trials`；点击某已验证策略的 `[前往机会中心订阅 →]` 跳入 WS05（`/opportunities`）。
3. **闭环校验**：在 WS05 核验顶部严格 `<= 2` 层横条、切换 `[看板 | 列表]`、选中 `NVDA (Triggered · FORMAL)` 按 `P` 确认为冻结计划，再按 `O`（1-Click 核验）直达 WS03 触发柱；随后切至「双轨记分卡」核验 `v1` 归档与 `v2` 物理分列且 `N<10` 屏蔽胜率。

### Flow 4：四账本隔离与不可变复盘 → 系统设置 5 源、A34 守恒演练与 Local Ollama 隐私守卫
1. **起点**：按 `⌘6` 进入 WS06（`/portfolio`），依次在顶栏切换 `local_paper` → `shadow_virtual (只读)` → `manual_imported` → `broker_readonly`，核验每账本权益/持仓完全独立零加总、`"未归因"` 行独立列示、`UNVALUED` 持仓诚实标注；在 4 法配置工作室触发互斥约束验证弹出显式 `INFEASIBLE` 诊断；按 `⌘⇧P` 验证全页绝对金额变为 `••••`。
2. **交互动作**：切至 Sub-view B（交易复盘与假设账本），点击盈亏日历日期过滤回合，编辑保存盘后笔记并核验上层 🔒 `frozen_judgment_snapshot` 原文与哈希零变化；打开 3 表假设账本验证零 `SCORE_3D_BREACH` 规则；点 `1-Click 跳回入场 K 线` 验证精准落位。
3. **闭环校验**：按 `⌘,` 进入 `/settings`：(a) 核验 §1 5 源 US-First 顺序（无 Stooq）；(b) 在 §2 运行 A34 恢复演练，先选脏账夹具验证返回 `422 LEDGER_CONSERVATION_FAILED` 禁用热替换，再选正常包验证 5 项守恒全绿；(c) 在 §3 切换 `Local Ollama (127.0.0.1:11434)` 点亮绿色零数据外发徽章，并打开最近 10 次脱敏出境审计抽屉；(d) 在 §6 核验未配置态诚实显示 `仅本机运行 (Local Only)`。

---

## 4. 显式静态样例数据披露契约（Data Honesty Contract）

原型面向设计评审、可用性测试与视觉回归基线签批，绝不允许任何评审者把静态高保真原型误认为实时连接行情或可真实交易的软件。`directions.html` 与 `index.html` 强制遵守以下 5 条披露铁律：

1. **顶部常驻低干扰样例披露标签**：在顶部栏最右侧安全区紧邻 `模拟模式 · 实盘关闭` 渲染清晰中性微徽标 **`原型演示 · 静态录制样例数据`**，悬浮/点击弹出完整口径卡片（说明数据采集截止日期、非实时行情、非投资建议、无外网请求、无真实下单通道）。
2. **零伪造实时跳动**：严禁使用 `setInterval` 随机生成跳动股价、虚假绿灯心跳或伪造实时成交流水；所有价格、指标、SEC 财务（如 NVDA 5Y/8Q 与 YTD 差分 OCF）均来自固定可核验静态 JSON Fixture。
3. **全量呈现诚实边界态**：原型 Fixture 必须主动内置并展示 **真实缺口与边界态**——包括 `样本不足 (N=8)`、`UNVALUED` 未估值持仓、`SURVIVORSHIP_BIAS_WARNING (88.4% < 95%)`、`15m 不可用（未用日线替代）`、`VP 柱内估算非逐笔 Tick`、`0/6 Validated`、`REVOKED_NON_REPRODUCIBLE` 与 `仅本机运行 (Local Only)`。
4. **隐私与合规零污染**：原型 Fixture 严禁包含任何真实个人账户号、真实邮箱、密钥或本机用户目录路径；所有文件路径演示仅使用占位 `<USER_DATA_DIR>` 或相对路径。
5. **与生产代码物理隔离**：原型全部文件仅置于 `docs/v2_architecture/prototype/`，绝不被 `frontend/src/` 或打包脚本导入生产构建产物。

---

## 5. Playwright 四视口 + 移动端自动化校验清单与基线治理

在 `directions.html` 与 `index.html` 交付验收及后续 React/Vite 2.0 生产实现迁移时，必须运行统一 Playwright 校验套件覆盖全部 **5 个视口 × 深浅双主题**（同时兼容既有 `1536×864` / `1366×768` 布局合同视口）。

### 5.1 自动化视口与几何断言矩阵

| 视口规格 | 主题 | 目标页面范围 | 必须 100% 通过的硬几何与无障碍断言 |
| :--- | :---: | :--- | :--- |
| **`1536×960`** *(及 `1536×864`)* | Light & Dark | `directions.html` (A/B/C) + `index.html` (7 视图) | `scrollWidth <= innerWidth`；Topbar `=== 44px`；NavRail `=== 184px`（WS03 为 `56px`）；WS03 `centerWidth / 1536 >= 0.55`（默认 `908px / 59.1%`）；WS03 顶 Chrome `<= 108px`；WS05 顶栏 `<= 2` 层 |
| **`1440×900`** | Light & Dark | `directions.html` (A/B/C) + `index.html` (7 视图) | 同上；WS03 `centerWidth / 1440 >= 0.55`（默认 `840px / 58.3%`）；表格紧凑行高 `34px`、单屏可见 `>= 17` 行 |
| **`1280×800`** *(及 `1366×768`)* | Light & Dark | `index.html` (7 视图) | `scrollWidth <= innerWidth`；NavRail 默认 `56px`；WS03 `centerWidth / 1280 >= 0.55`（默认 `716px / 55.9%`）；拖拽侧栏互斥折叠生效，不压破 `704px` |
| **`1024×768`** | Light & Dark | `index.html` (7 视图) | `scrollWidth <= innerWidth`；WS03 左栏默认 `0px`（`240px` 玻璃滑出抽屉不挤主图），`centerWidth / 1024 >= 0.55`（默认 `660px / 64.5%`）；底栏默认折 `28px` |
| **`390×844`** *(移动最小可用)* | Light & Dark | `index.html` (7 视图) | `scrollWidth <= innerWidth`；单列流无多栏挤压；主图 `390×320px`；全部核心交互按钮与列表行命中区 `>= 44×44px` |

### 5.2 逐项人工 + 自动化发布签核清单

- [ ] **零主观评分断言**：DOM 文本扫描 `directions.html` 与 `index.html` 全部 7 视图主工作区，出现 `3D评分` / `6D评分` / `综合评分` 主决策徽标次数 `== 0`。
- [ ] **WCAG 2.2 AA 无障碍门禁**：`@axe-core/playwright` 在 5 视口 × 深浅双主题下 `critical == 0` 且 `serious == 0`；全部涨跌色伴随 `▲` / `▼` / `—`；`:focus-visible` 2px 焦点环清晰可见；`prefers-reduced-motion` 与 `prefers-reduced-transparency` 媒体查询降级生效。
- [ ] **Apple Design Skill 纪律门禁**：`backdrop-filter` 仅出现在滚动顶栏、弹层/抽屉标题边条、主 CTA 三处白名单；0 处彩色左边框竖条；0 处卡中卡；全部数值元素应用 `tabular-nums`。
- [ ] **4 条 E2E 交互流全绿**：Flow 1（Delta 分诊）、Flow 2（队列与 ReplayBarrier + 往返 `scrollTop` 恢复）、Flow 3（Stale-on-edit + A09 + 1-Click 触发柱）、Flow 4（4 账本物理隔离 + 不可变判断 + A34 守恒拦截 + Local Ollama 零外发）自动化脚本 100% 通过。
- [ ] **视觉回归基线同步治理**：遵循 `AGENTS.md` 规范，原型及后续 2.0 实现经 4 桌面视口 + 移动端双主题截图评审并获明确签批后，方可将新基线写入 `docs/design/approved/reference_v3/`、更新 `docs/design/approved/pages.json` 与 `布局合同.md`，并将逐页验收证据归档至 `docs/design/approved/实施记录.md`（未通过项绝不标记完成）。
