# 10 · QuantPilot AI 2.0 统一设计系统、图表引擎与全站页面设计规范

> **文档编号**：`QP2-ARCH-10`（Deliverable 10）  
> **架构定位**：锁定 QuantPilot AI 2.0 官方唯一视觉方向 **Direction C（Hybrid Workbench）**、全站 WCAG 2.2 AA 令牌与桌面几何常数、统一 `TradingView Lightweight Charts v5` 图表引擎（`QuantChartEngine`）、全局 `ReplayBarrierContext`、零冲突 `keyboardRegistry.ts`，以及全部 **6 大工作区 + 系统设置** 的完整 PART 9.3 13 项页面设计规格。  
> **裁决对齐**：100% 吸收 Round 2 Panel A（仲裁 3.3/4.1–4.4）与 Panel B（仲裁 5.1–5.4/7.1–7.3/8.1–8.4）全部强制整改项，彻底清除主观 3D/6D 综合分、修复 1280px 宽度挤压、合并 WS05 顶栏、纠正 Settings 数据源顺序并补齐 WS06 四账本隔离。

---

## 1. 统一设计系统规范（锁定方向 C：Hybrid Workbench）

### 1.1 设计哲学与 1.x 历史债清除清单

QuantPilot AI 2.0 锁定 **Direction C（Hybrid Workbench · 混合工作台）**——即 **“Apple 桌面生产力外壳 × 金融终端数据平面”**：
- **外壳（Chrome）严守 `apple-design-skill` 克制纪律**：浅色冷灰白地面 `#F5F5F7`、纯白大工作面 `#FFFFFF` + `rgba(0,0,0,0.07)` 极轻细线、单一强调蓝 `#0071E3`（文字 `#0066CC`）、系统字体栈（SF Pro / PingFang SC）、**彻底消灭嵌套小卡片（卡中卡）与彩色左边框竖条**。
- **数据平面（Data Plane）吸收专业终端效率**：内部面板采用 **`1px` 细线可拖拽停靠分屏**（`6px` 隐形拖拽热区、零外边距浪费）、默认 `34px` 紧凑表格行高（支持 `40px` 舒适模式）、全局 `tabular-nums` 等宽数字，而长文研报与 AI 证据区独立维持 `14px / 1.71`（最大行宽 `66ch`）护眼排版。
- **S5 强制清债清单（CI 静态门禁）**：彻底删除 `frontend/src/styles/globals.css` 中 229 处 `--glacier-*` / `--brand-*` / `--ink*` 遗留别名、45 行 `html.dark .bg-white/* { !important }` 深色暴力补丁、以及 `tailwind.config.ts` 的 `.5px` 半像素字号阶梯；ESLint 禁止业务 TSX 出现 `bg-white`、`border-white`、`text-[#...]` 或硬编码 hex。

### 1.2 全站唯一 Light / Dark CSS 令牌与 WCAG 2.2 AA 实测对比度

唯一真源为 `frontend/src/styles/globals.css`（`:root`、`html.dark`、`html[data-market-colors="us"]`、`html[data-density="comfortable"]`、`html[data-clarity="crisp"]`）：

| 令牌分组 | CSS 变量名 | 浅色 Light | 深色 Dark | 用途与实测 WCAG 2.2 AA 对比度 |
| :--- | :--- | :--- | :--- | :--- |
| **地面与表面** | `--qp-canvas-rgb` | `245 245 247` (`#F5F5F7`) | `11 15 23` (`#0B0F17`) | 桌面外壳地面、侧栏底、未滚动顶栏底 |
| | `--qp-surface-rgb` | `255 255 255` (`#FFFFFF`) | `20 25 35` (`#141923`) | 主工作平面、图表画布、表格主体（100% 不透明） |
| | `--qp-surface-elevated-rgb` | `255 255 255` (`#FFFFFF`) | `28 35 49` (`#1C2331`) | 悬浮菜单、弹层主体、命令面板、活跃抽屉 |
| | `--qp-surface-subtle-rgb` | `250 250 252` (`#FAFAFC`) | `24 30 42` (`#181E2A`) | 粘性表头、行 hover 底、次级分组区 |
| | `--qp-inset-rgb` | `232 232 237` (`#E8E8ED`) | `36 44 61` (`#242C3D`) | 进度槽、开关关态（**严禁承载正文**） |
| **边框与分割** | `--qp-border-hairline` | `rgba(0, 0, 0, 0.07)` | `rgba(255, 255, 255, 0.08)` | 1px 停靠分屏线、表格行分隔 |
| | `--qp-border-strong` | `#D1D1D6` | `rgba(255, 255, 255, 0.16)` | 粘性表头底线、主分割线、次按钮边 |
| | `--qp-border-control` | `#8A8A8F` | `#7E889B` | 输入框/复选框边界（浅 **3.44:1** / 深 **4.93:1** ≥ 3:1） |
| **四级文字灰度** | `--qp-ink-rgb` | `29 29 31` (`#1D1D1F`) | `242 244 248` (`#F2F4F8`) | 主标题、标的现价、核心 KPI（浅 **16.83:1** / 深 **15.99:1**） |
| | `--qp-ink-soft-rgb` | `66 66 69` (`#424245`) | `181 189 203` (`#B5BDCB`) | 正文 prose、研报、表格文字（浅 **10.01:1** / 深 **9.31:1**） |
| | `--qp-muted-rgb` | `95 95 99` (`#5F5F63`) | `147 157 176` (`#939DB0`) | 表头、次级标签、图例（浅 **6.36:1** / 深 **6.45:1**） |
| | `--qp-muted-soft-rgb` | `104 104 109` (`#68686D`) | `131 141 159` (`#838D9F`) | 时间戳、微元信息（浅 **5.54:1** / 深 **5.26:1**，浮层 **4.70:1**） |
| **单一强调蓝** | `--qp-accent-rgb` | `0 113 227` (`#0071E3`) | `10 132 255` (`#0A84FF`) | 主 CTA 填充、焦点环、分屏拖柄高亮 |
| | `--qp-accent-text-rgb` | `0 102 204` (`#0066CC`) | `100 168 255` (`#64A8FF`) | 链接与激活文字（浅 **5.57:1** / 深 **7.20:1**；软底 **4.94:1 / 5.29:1**） |
| | `--qp-accent-soft-rgb` | `235 242 253` (`#EBF2FD`) | `26 50 82` (`#1A3252`) | 导航激活底、表格键盘选中行底 |
| | `--qp-on-accent-rgb` | `255 255 255` (`#FFFFFF`) | `8 17 31` (`#08111F`) | 实心主按钮文字（浅 **4.70:1** / 深 **5.19:1**） |
| **涨跌语义色**<br>*(CN/US 可切，独立于健康色)* | `--qp-up-ink-rgb` / `soft` | CN `#C02A42` / `#FDECEF`<br>US `#0F7647` / `#DFF5EA` | CN `#F45C70` (`#FF7A8C` soft) / `#3D1822`<br>US `#2CD488` (`#3CE095` soft) / `#0E3426` | 浅软底 **5.05:1 / 4.97:1**；深面 **5.54:1 / 9.12:1**；**强制配 `▲` / `▼` / `—` 符号** |
| | `--qp-down-ink-rgb` / `soft` | CN `#0F7647` / `#DFF5EA`<br>US `#C02A42` / `#FDECEF` | CN `#2CD488` (`#3CE095` soft) / `#0E3426`<br>US `#F45C70` (`#FF7A8C` soft) / `#3D1822` | 同上，绝不与系统健康态共用变量 |
| **图表 6 色序列** | `--qp-chart-1..6` | `#2449D8` / `#B45309` / `#6D28D9` / `#0F7647` / `#0E7490` / `#BE123C` | `#7DB0FF` / `#FBBF24` / `#C4A7FF` / `#34D399` / `#38BDF8` / `#FB7185` | 色盲友好；全部 ≥ **5.02:1**（浅）与 ≥ **6.54:1**（深），Canvas 运行时读 CSS 变量 |
| **状态与账本徽标** | **Replay 锁态** | `#7C3F00` on `#FEF3C7` (**7.34:1**) | `#FCD34D` on `#3B2608` (**9.93:1**) | 全宽 `3px` 琥珀顶边 + 锁态胶囊 |
| | **四账本与安全锁** | `local_paper` `#0066CC`/`#EBF2FD`<br>`shadow_virtual` `#0E7490`/`#E0F2FE`<br>`manual_imported` `#4338CA`/`#EEF2FF`<br>`broker_readonly` `#0F7647`/`#DFF5EA`<br>`实盘关闭` `#C02A42`/`#FDECEF` | `local_paper` `#64A8FF`/`#1A3252`<br>`shadow_virtual` `#38BDF8`/`#0C2E3F`<br>`manual_imported` `#A5B4FC`/`#1E2249`<br>`broker_readonly` `#3CE095`/`#0E3426`<br>`实盘关闭` `#FF7A8C`/`#3D1822` | 从色彩、图标到容器物理隔离四账本与实盘硬锁 |

#### 三处 `backdrop-filter` 玻璃白名单与无障碍降级
- 仅允许出现在：(1) 滚离顶部后的粘性顶栏（`[data-scrolled="true"]`，`saturate(180%) blur(20px)`）；(2) `⌘K` 命令面板与滑出抽屉/弹层的粘性标题边条（主体内容保持 **100% 不透明实底** 确保数字零透底）；(3) 首次引导/空态主彩色 CTA 横幅。其余容器 **0 模糊**。
- 系统偏好自动适配：`prefers-reduced-transparency: reduce` 全站禁用模糊并回补实底；`prefers-reduced-motion: reduce` 取消过渡动画；`prefers-contrast: more` 细线升为 `--qp-border-control` 且 `:focus-visible` 加粗至 `3px`。

### 1.3 整数像素排版、金融数字纪律与零主观综合分声明

- **整数像素字号阶梯**：`text-2xs` (`11px/15px`，仅时间戳/坐标刻度/键帽，禁正文)、`text-xs` (`12px/16px`，表头/徽标/图例)、`text-sm` (`13px/18px`，数据表单元格/导航/控件)、`text-base` (`14px/22px`，长文研报 `24px` 限 `66ch`)、`text-md` (`16px/22px`，面板标题)、`text-lg` (`20px/26px`，页面主标题)、`text-kpi` (`28px/32px`，标的现价与核心净值)、`text-hero` (`32px/36px`)。
- **金融数值铁律**：全部价格、涨跌、指标、夏普、回撤与时间戳强制启用 `.qp-num`（`tabular-nums lining-nums`）并右对齐；涨跌强制配 `▲`/`▼`/`—` 符号与正负号；`null`/`NaN`/预热不足统一显示中性灰 `—`（严禁 `0`/`50`/`0.00%`）；未收盘盘中估算值必须单独标注 `盘中估算 · 未收盘`，永不覆盖已收盘指标。
- **零主观综合分（三联客观证据原语替换）**：全站主界面（WS01–WS06、顶栏、自选列表、筛选表、WS03 Tab 1）**彻底移除主观 3D 综合总分与 6D 研究总分**，统一替换为 **Evidence Triad**：`客观体制（Regime）` + `策略规则证据命中与 OOS 统计（N<10 锁灰标样本不足）` + `可核验动量/波动/SEC 财务指标分位`。过渡期旧 `GET /api/scoring/evaluate/{symbol}` 仅作 `DEPRECATED_LEGACY_DIGEST` 收于次级折叠只读抽屉并遵守 `scoreBands.ts` 直至退场。

### 1.4 统一桌面骨架几何常数与七大交互状态矩阵

| 全局几何常量 | 唯一锁定规范（Electron 桌面 / Web） | 响应与防跳动规则 |
| :--- | :--- | :--- |
| **Topbar 高度** | **`44px`**（Web `52px`；Electron `hiddenInset` 左留 `78px` 交通灯区） | 废除 1.x/草案中的 `56px` 顶栏，切页零高度跳变 |
| **Left Global Nav Rail** | **严格两态：`56px`（图标轨）↔ `184px`（展开轨）**（`⌘\` 切换） | `>=1440px` 在 WS01/02/04/05/06/Settings 默认 `184px`，**WS03 自动收敛至 `56px`**；`<=1280px` 全站默认 `56px`；彻底删除 `48/64/168/176px` 碎片宽度 |
| **数据表行高密度** | **`34px` Compact（默认） / `40px` Comfortable**，粘性表头 `32px` | WS03 左自选双行微条为 `38px / 44px`；`@media (pointer: coarse)` 与 `390×844` 自动扩展触控热区 `>= 44×44px` |
| **动效与零卡顿** | 按钮/悬浮 `120ms`，抽屉/页签 `180ms`（仅 `transform`/`opacity`）；拖拽/十字光标 **`0ms`** | 禁止表格行位移动画与数字弹跳 |

#### 七大交互状态统一红线（全站强制覆盖）

| 状态 | 视觉呈现与信息要素 | 硬红线 |
| :--- | :--- | :--- |
| **1. Empty（空态）** | 区分「首次无数据」vs「筛选 0 匹配（展示各条件拦截数与一键放宽）」；最多 1 个主 CTA | 严禁填充假行情或热门榜充数 |
| **2. Loading Skeleton** | 局部面板 GPU `transform` 骨架，1:1 匹配最终行高（**CLS = 0**）；`<250ms` 不闪现 | 严禁整页白屏转圈 |
| **3. Stale Cache（陈旧缓存）** | 保留可读数据 + 琥珀圆点 + 精确时间差（如 `缓存快照 14:12 · 延迟 18m`）+ 就地刷新 | 严禁隐藏时间戳冒充实时 |
| **4. Offline / Sidecar 断开** | 顶栏下方 `32px` 非阻断状态条（`离线模式 · 历史缓存与本地回测仍可用` / `重连引擎`） | 严禁阻塞式模态锁死界面 |
| **5. Replay-Locked（回放锁态）** | 全宽 `3px` 琥珀顶边 + `回放锁定 · YYYY-MM-DD HH:mm` 胶囊 + `aria-live` 播报 | 严禁任何未来数据或实时推送泄露 |
| **6. Error + Retry** | 面板级 Error Boundary，人话报错 + 可折叠技术详情 + 重试/排查深链 | 严禁甩原始 Python traceback 或整页崩溃 |
| **7. Unavailable TF / Warmup Null** | 画布居中说明原因（如无 15m 源）+ 一键切日线；预热不足指标显 `—` + 悬停说明 | 严禁日线冒充小时线、严禁 `0`/`50` 补空 |

### 1.5 超越“简单打包”：桌面原生工作流七大核心支柱（UI / 交互落点规范）

为确保 QuantPilot AI 2.0 呈现真正的**桌面级原生投研软件体验**而非网页套壳，以下七大桌面原生支柱（运行时底座详见 [03_desktop_runtime_and_tech_selection.md](./03_desktop_runtime_and_tech_selection.md) §10）强制固化至全局壳层（Chrome）与对应页面规格：

| # | 桌面原生支柱 | 全局壳层 / 页面交互落点 | 硬性体验与可用性契约 |
| :-: | :--- | :--- | :--- |
| **1** | **多标签与多窗口工作区** | WS03/顶栏持久化多实体标签条（支持多标的、策略快照、保存分析）+ 撕出独立副窗按钮 | 支持拖拽排序、固定（Pin）、`⌘⇧T` 恢复刚关闭标签、最多 `4` 个独立 Electron 副窗经 `BroadcastChannel` `<16ms` 同步十字线与回放锁 |
| **2** | **可调整与可保存工作区** | 所有面板 `1px` 细线 + `6px` 隐形拖拽热区 + 顶栏/WS03 工作区预设菜单（含「另存为命名布局」） | 拖拽硬锁主图 `>= 55%`；自定义命名布局原子写入 `workspace-state.v2.json`；冷启动精确复原上次工作区、标签与副窗位置 |
| **3** | **本地离线全局搜索（FTS5）** | 顶栏居中 `⌘K` 全局命令与搜索栏 + 列表页 `/` 页内过滤框 | 离线 SQLite FTS5 **`<= 15 ms` p99** 命中证券、9 主题、策略、假设、保存筛选与可执行命令；全键盘 `↑/↓/Enter` 直达 |
| **4** | **桌面级快捷键与原生菜单** | 唯一 `keyboardRegistry.ts` + 动态 `?` 速查浮层 + Electron 原生系统菜单栏 | 原生菜单覆盖 `File / Edit / View / Market / Research / Strategy / Window`；输入框与中文 IME 组合态 100% 静默，0 键位碰撞 |
| **5** | **独立本地数据管理中心** | `/settings?section=storage` 独立数据治理主面（支持 `⌘K` 一键直达，非杂项配置） | 按市场/标的/周期透视 Parquet 占用、日历级缺口巡检、一键增量补洞、SEC XBRL 缓存新鲜度、不可变快照钉选、`VACUUM`/压缩与 A34 守恒演练 |
| **6** | **真离线研究模式** | 顶栏下方 `32px` 非阻断离线横幅 + 数据陈旧时间戳徽标 + 离线感知入队提示 | 断网下看图、回放、编策略、回测、因子、组合/假设、缓存 SEC 财报与本地 Ollama `127.0.0.1:11434` **100% 可用**；在线同步优雅入队，0 模态阻塞、0 无限转圈 |
| **7** | **全局本地任务中心抽屉** | 全局 `44px` 顶栏右侧常驻**任务活动胶囊**（如 `[任务 2 · 64%]`）点击滑出 `420px` 抽屉 | 纳管全部 `--job-worker` 任务（同步/500 标扫描/WFO/因子 IC/SEC 刷新），显示实时 `%`、暂停/取消（`SIGKILL`）、`os.nice(10)` 预算、日志审查与 macOS/Win 原生完成通知 |

---

## 2. 统一图表引擎（`QuantChartEngine` · LWC v5）与全局 `ReplayBarrierContext`

### 2.1 图表栈唯一收口裁决

- **唯一金融时序引擎**：升级至 **`TradingView Lightweight Charts v5`**（Apache 2.0，~40 KB gzipped），基于原生 Multi-Pane（`addSeries(Type, opts, paneIndex)`）与 Canvas 2D `ISeriesPrimitive` / `IPanePrimitive` 构建统一 `QuantChartEngine`。
- **物理退役与否决清单**：
  - 物理删除 1.x 双组件 **`ChanlunChart.tsx`（2,044 行）** 与 **`CandlestickChart.tsx`（1,014 行）**，彻底消灭双 `IChartApi` 同步黑魔法、隐形 `anchorSeries`、外挂 `<canvas>` 及切图层整图 `chart.remove()` 重建闪烁；
  - **一票否决 `TradingView Charting Library`**（免费协议禁止公开仓与 Electron 打包再分发）与 **一票否决引入第 3 图表库 `ECharts`**；
  - **Phase 2 内彻底卸载 `recharts`**：12 个活跃文件中时序净值/回撤/因子曲线迁入 `QuantChartEngine`，柱状/热力/占比图迁至 `<200 LOC` 零依赖 SVG 原语组件（100% 消费 `--qp-chart-1..6`）。
- **前后端单一指标分工**：后端 `backend/quant_core/indicators.py` 为一切扫描/策略信号/回测的唯一权威；前端 `frontend/src/lib/indicators.ts` 作为受跨语言 `< 1e-10` 数值一致性 CI 测试锁死的离线镜像，专供离线模式、回放截断 `<4ms` 实时重算与交互预览。
- **Apple Silicon 60fps 硬预算**：切图层/副图/主题触发 **`0` 次 `chart.remove()`**；实时推送仅走 `series.update()`（单帧 JS `< 4ms`）；Anchored VWAP、Volume Profile 分箱与结构识别走 Web Worker / 8ms 时间片切片。

### 2.2 去缠论中心化：6+ 平权可选结构叠加层与 7 种逻辑坐标画线

默认仅开启干净 K 线 + 均线 + 成交量，其余图层由 `ChartOverlayRegistry` 平权按需插拔：

1. **经典趋势与通道**：SMA / EMA / Bollinger / Donchian / Keltner（全走单一指标真源）。
2. **关键价位与 PO3 流动性结构**：前日高低收、20D 高低、等高/等低流动性池、扫损翻转（右侧防重叠标签）。
3. **通用市场结构（SMC / Price Action）**：Swing High/Low、BOS、CHoCH、供需支撑阻力带。
4. **时间片 Anchored VWAP**：一键锚定至最近突破点、财报日、52W 高低点或用户点击任意 K 线（快捷键 `A`）；遇 `volume === 0 && high !== low` 诚实标 `成交量缺失，不可计算`。
5. **成交量分布（Volume Profile — 强制柱内估算披露）**：支持 VRVP（可视范围）与 FRVP（固定区间）及 POC/VAH/VAL；非逐笔 Tick 数据源开启时，**画布右上角与图例强制常驻不可隐藏披露徽标：`基于已收盘 K 线 OHLCV 柱内估算，非逐笔 Tick`**。
6. **缠论结构插件（平权可选之一）**：分型、已确认笔/生长中虚线笔、线段与双层中枢避让（`ChanlunPrimitive`），完全解耦不侵入主图核心。
7. **策略信号、回测成交与可拖拽交易计划线（`TradePlanPrimitive`）**：严格区分 `FORMAL` / `SHADOW` / `RESEARCH_OBSERVE` / 回测成交连线；Entry / SL / TP1 / TP2 线支持画布内直接拖拽并带右侧防重叠 Callout 泳道，60fps 双向联动右侧 Tab 4 的 `R-multiple` 与风险预算仓位。
8. **7 种逻辑坐标持久化画线**：趋势线、射线、水平 S&R、平行通道、区间框、斐波那契回撤、测量标尺——锚点以 `{ time, price }` 逻辑坐标持久化于本地 SQLite **`chart_drawings`** 表，支持一键将任意支撑/破位线绑定为 `investment_hypotheses` 的 `PRICE_CLOSE_BELOW/ABOVE` 证伪触发器。

### 2.3 全局防未来函数契约：`ReplayBarrierContext`

回放防未来函数升级为覆盖整台桌面终端（主图、联动双图、副图、右 Dock、底 Dock、全部撕出副窗及 AI Copilot）的单一 Fail-Closed 状态机：
1. **统一因果过滤原语**：所有 K 线、多周期联动十字线与回放截断严格执行 **`available_at_utc <= min(cursorAvailableAt, replayCutoffUtc)`** 二分定位，严禁按 `YYYY-MM-DD` 跨周期联查；A 股 `1h` 更高周期直接映射 `1d`（避免 4h=1d 重复确认）。
2. **五区 Fail-Closed 同步锁态（全宽 `3px` 琥珀顶边 + `BroadcastChannel` 同步全部副窗）**：
   - **行情 SSE 流**：静默丢弃全部实时推送；
   - **Tab 1 策略与环境 & 底栏**：全部查询 Key 绑定 `as_of_utc = replayCutoffUtc`，隐藏一切截点后信号与成交；
   - **Tab 2 财务与估值**：美股切换至本地 `sec_xbrl_facts_pit` `As-Reported PIT`；所有 `pit_verified = false` 模块（非美无公告日财报、实时同业快照、未定年资讯）**强制渲染 Fail-Closed 隔离遮罩**（`回放态已隔离：该源无历史时点快照，宁空不泄`）；
   - **Tab 4 交易计划**：硬禁用「生成模拟下单意图」按钮，防止历史时点误操作写入真实模拟账本；
   - **Tab 3 AI Copilot**：强制传入 `replay_cutoff_utc` 并禁用联网搜索工具，顶部常驻不可隐藏诚实声明：**「已屏蔽截点后本地数据与检索工具；但大模型预训练权重可能含公开历史记忆，严格无泄露盲测请以确定性回测引擎为准」**。

---

## 3. 全局零冲突键盘快捷键注册中心（`frontend/src/lib/keyboardRegistry.ts`）与原生菜单栏

所有快捷键集中注册于 `frontend/src/lib/keyboardRegistry.ts`，自动驱动 `?` 速查浮层，并与 Electron 主进程原生应用菜单栏（`File / Edit / View / Market / Research / Strategy / Window`）共享同一份加速器契约；严格避让 macOS/Electron 系统保留键（`⌘Q/W/H/M/C/V/X/Z/A/F/R/Space`），并在 `input`/`textarea`/`select`/`[contenteditable]` 聚焦或中文 IME 组合态（`event.isComposing === true`）时 **100% 静默放行无修饰单键**。

| 键位（macOS / Win） | 作用域 | 唯一锁定语义 | 冲突仲裁说明 |
| :--- | :--- | :--- | :--- |
| `⌘K` / `Ctrl+K` | 全局 | 打开本地 FTS5 全局命令与搜索面板（`<= 15 ms`） | 最高优先级 |
| `⌘1`..`⌘6` / `Ctrl+1..6` | 全局 | 切换 6 大工作区（今日 → 组合） | 取代旧双键序列 `G M/T/S` |
| `⌘,` / `Ctrl+,` | 全局 | 打开系统设置 / 本地数据管理中心 | macOS HIG 原生 |
| `⌘⇧T` / `Ctrl+Shift+T` | 全局 / WS03 | 恢复刚关闭的研究标签（最多 20 步历史栈） | 桌面浏览器/IDE 标准，0 冲突 |
| `⌘\` / `Ctrl+\` | 全局 | 折叠/展开**全局左导航轨**（`56px ↔ 184px`） | 与工作区子栏分离 |
| `⌘⇧\` / `Ctrl+Shift+\` | 全局 | 折叠/展开右侧 Dock / 审查器 | 对称高频 |
| `⌘J` / `Ctrl+J` | 全局 | 折叠/展开底部 Dock | 对标桌面 IDE |
| `⌘⇧P` / `Ctrl+Shift+P` | 全局 | 开启/关闭全局隐私金额脱敏（`••••`） | 安全截屏复盘 |
| `Alt+←` / `Alt+→` | 全局 | 路由历史后退 / 前进 | 释放 `⌥[`/`⌥]` |
| `⌥[` / `⌥]` (`Alt+[`/`]`) | WS03 | 切换上一个 / 下一个多标的标签 | 零系统冲突 |
| `[` / `]` | WS02/03/04/05 | 折叠/展开当前工作区左子面板（`[`）与右检查器（`]`） | 与回放单步分离 |
| `1`..`6` | WS03（主图聚焦） | 切换周期：**`1=15m`、`2=1h`、`3=4h`、`4=1d`、`5=1w`、`6=1mo`** | 统一涵盖 15m 至月线 |
| `F` | WS03 | 图表焦点全屏 / 退出全屏（主图扩至 `>=88%`） | 独占释放，不再与筛选冲突 |
| `R` | WS03 | 开启/退出历史回放模式 | 独占回放 |
| `←` / `→` / `Space` | WS03（仅回放锁态） | 回放后退 1 根 / 前进 1 根 / 自动播放与暂停 | 直观时间轴单步 |
| `Shift+R` | 全局页面 | 强制刷新当前工作区数据 / 触发重扫 | 解决与回放 `R` 冲突 |
| `J` / `K` 或 `↓` / `↑` | 全局列表/表 | 上下移动焦点行（联动右侧预览/审查器） | 全站统一 |
| `Enter` / `W` | 全局列表/标的 | 打开目标研究终端 / 切换自选星标 | 全站统一 |
| `/` | 全局列表/表 | 聚焦当前页面搜索/筛选框 | 避让原生 `⌘F` |
| `Escape` | 全局 | 分层栈式逃生（弹窗 → 画线/选锚 → 全屏 → 回放） | 全站统一 |
| `?` (`Shift+?`) | 全局 | 动态渲染本页 + 全局快捷键速查浮层 | 由注册中心自动生成 |

> **页面专属局部键位（同路由单测断言 0 碰撞）**：WS01 `E`/`Shift+E`（单项/全部标已读）；WS02 `Space`（切右预览抽屉）、`Shift+Enter`（新标签打开）、`Alt+1..5`（切 5 大发现视图）；WS03 `S`（切单图/`1d+4h`）、`P`（开关交易计划线）、`A`（AVWAP 选锚）、`Alt+1..4` / `Shift+Alt+1..4`（切右/底 Dock 页签）、`⌘⇧1..5`（切 5 大工作区预设）；WS04 `⌘Enter`（运行当前步骤）、`⌘S`（存修订）、`⌘⇧M`（切普通/专业）、`1–8`（跳 8 步研究轨）；WS05 `O`（1-Click 跳触发 K 线）、`P`（确认计划）、`V`（切看板/列表）；WS06 `1`/`2`（切 Sub-view A/B）、`⌘I`（CSV 导入）、`E`（聚焦盘后笔记）、`⌘S`（存笔记）。

---

## 4. 页面设计规范（工作区 01–03 · 完整 PART 9.3 13 项规格）

### 4.1 工作区 01：今日工作台（Today Workbench，路由 `/`）

1. **页面定位**：每日打开后的第一屏 **Delta-First 增量分诊台**，回答「自上次打开以来，今天有哪些变化需要先处理？」。
2. **核心用户任务**：(a) 30 秒校准 US/HK/CN/Crypto 隔夜指数、VIX/US10Y 与领涨板块；(b) P0 优先处置触及 SL/TP/证伪条件的计划与风控预警；(c) P1 分诊自上次水位线以来的新 `FORMAL` 正式策略信号与自选结构翻转；(d) P2 核查未来 7 日持仓/自选财报与宏观事件、复盘到期假设/记分卡并一键续接上次研究会话。
3. **信息架构**：顶部 Delta 水位线控制条（`自上次打开 HH:MM` / `近24h` / `本交易日` + 一键全部已读）统领四区——**Zone A**（条件急停横幅 + 分市场独立状态的隔夜宏观与板块增量条）、**Zone B（62–64% 主列）**（B1 P0 失效/触及计划 + B2 P1 新触发 `FORMAL` 策略机会 + B3 P2 自选结构变化）、**Zone C（36–38% 侧列）**（C1 组合风控与单账本切换[绝不混算] + C2 T+0~T+7 持仓/自选财报与宏观催化剂 + C3 到期记分卡/3 表假设复盘与续接上次终端）、**Zone D**（底部默认折叠的 1 行早报与 3 条关联要闻）。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `>=1440px` 默认 `184px`，`<=1280px` 默认 `56px`；内边距 `16px`，1024px 为 `12px`）：

| 视口 | 可用主区宽 | Zone A（宏观增量条） | Zone B（主分诊列） | Zone C（右辅助列） | 降级与滚动规则 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`1536×960`** | `1352px`（净 `1320px`） | `100%`（高 `64px`，单行 6 基准+主线） | `828px` (`63%`) | `480px` (`37%`) | 首屏完整呈现 Zone A + B1/B2 前 6 条 + C1/C2；Zone D 折叠在底 |
| **`1440×900`** | `1256px`（净 `1224px`） | `100%`（高 `64px`，紧凑 6 基准） | `760px` (`62%`) | `452px` (`38%`) | 策略版本号移入 Tooltip，零横向溢 |
| **`1280×800`** | `1224px`（轨 `56px`，净 `1192px`） | `100%`（高 `68px`） | `736px` (`62%`) | `444px` (`38%`) | 紧凑 `34px` 行高保障同屏吞吐 |
| **`1024×768`** | `968px`（轨 `56px`，净 `944px`） | `100%`（2×3 紧凑网，高 `88px`） | `576px` (`61%`) | `356px` (`39%`) | C3 折为顶部计数胶囊条，点击展开 |
| **`390×844`** | `390px`（净 `366px`） | 横向可滑指数胶囊（高 `56px`） | 单列流 + 顶部分诊筛选芯片 | 归入对应芯片或折叠手风琴 | 底部 `56px` 导航栏，触控目标 `>=44px` |

5. **高保真线框与视觉层级**：

```text
+--------------------------------------------------------------------------------------------------------+
| [QP]  [⌘K 搜索标的/策略/计划...]   US 休市·收盘 | HK 交易 | CN 休市 | BTC 7x24    [主题][模拟·实盘关闭]| 44px
+------+-------------------------------------------------------------------------------------------------+
| 184  | 今日工作台 · 2026-12-13   水位线：[自上次打开 昨日22:15 v]  [未读 7]  [全部标已读] [Shift+R 刷新] |
| /56  |-------------------------------------------------------------------------------------------------|
| 今日 | ZONE A: SPX 6,042 ▲+0.82% | NDX 21,410 ▲+1.24% | VIX 13.8 ▼-6.1% | US10Y 4.18% | HSI | BTC     |
| 市场 | 领涨主题(发现入口): 光通信 +3.4% · 半导体设备 +2.6%   领跌: 公用事业 -0.9%     [市场发现 →]       |
| 研究 |-------------------------------------------------------------------------------------------------|
| 策略 | ZONE B · 今日待处理变化 (63%)                           | ZONE C · 风控、事件与闭环 (37%)        |
| 机会 | [P0] 计划失效/触及 (2)                    [计划账本 →]  | 组合风险预警  [模拟|影子|手工|券商]    |
| 组合 |  ● NVDA · 触及 TP1 ($146.50) · +2.1R          [核验]   | 账本权益 $124,820 · 当日 ▲+$1,420      |
|      |  ▲ SMCI · 跌破止损 ($38.20) · 已失效          [复盘]   | ! 半导体主题暴露 42% (阈值 35%)        |
|      | [P1] 新触发正式策略机会 (3, FORMAL)           [全部 →]  |----------------------------------------|
|      |  AVGO   | 挤压突破·1d | BB释放·顺势 | N=24    [打开]   | 未来7日财报与宏观 (持仓/自选高亮)       |
|      |  0700.HK| 回踩支撑·4h | PO3回测·偏强| N=16    [打开]   | 明日 盘后 AVGO 财报 [自选] · 周三 CPI   |
|      |  VRT    | 动量延续·1d | 放量2.4x    | N=8*    [打开]   |----------------------------------------|
|      | [P2] 自选结构变化 (4)                    [立即扫描]     | 研究续接与假设到期 (2 待复盘)           |
| 设置 |  ● MU [结构翻多] 4h站上EMA50+放量2.3x         [看图]   | ↻ 续接: NVDA · 1d+4h · 日常看盘预设     |
| [锁] |  ● BTC [波动挤压] BB宽度分位 8%               [看图]   | ⚑ 假设到期: ANET 800G毛利验证 [核验]    |
+------+-------------------------------------------------------------------------------------------------+
| [折叠条] 今日早报（07:30 生成）· 自选关联要闻 3 条                                              [展开 v] |
+--------------------------------------------------------------------------------------------------------+
```
*(视觉铁律：纯白平面 + 1px 细线，无彩色左粗边框；仅 P0 用柔和红底；未读配 `6px` 强调蓝点；`N<10` 灰标星号解释样本不足；严禁出现主观综合分。)*

6. **核心交互与状态持久化**：首次加载读服务端/本地 `last_seen_at`；单键 `J/K` 移动焦点、`Enter` 深链直达、`E` 标已读乐观更新（`<50ms`）、`Shift+E` 全部已读、`Shift+R` 增量刷新；C1 账本切换写入 `localStorage("qp.home.bookType")` 绝不混算；Zone D 折叠态持久记忆。
7. **精确真实数据字段清单**：`WorkbenchDeltaResponse`（`watermark_utc`, `as_of_utc`, `unread_counts`）、`MarketDeltaItem[]`（含 `market`, `session_phase_zh`, `quality_status`, `status_conflict`）、`PlanDeltaItem[]`（`event_type`, `r_multiple_live`, `read`）、`FormalSignalDeltaItem[]`（严格 `classification="FORMAL"`, `snapshot_id`, `oos_trade_count`, `oos_expectancy_r`, `regime_tag`）、`StructuralShiftItem[]`、`CatalystItem[]`、`CheckinItem[]`（含 `hypothesis_id` 到期项与 `scorecard` 到期项）。
8. **后端引擎与 API 映射**：复用 `/api/workbench/pulse`、`/api/market/{quotes,sectors,macro,macro-calendar}`、`/api/engine/formal-signals`、`/api/trend/{alerts,scorecard}`、`/api/trading/risk-policy`、`/api/reports/daily`；新增 `GET /api/workbench/delta?since_utc=...`、`PUT /api/workbench/watermark`。
9. **动态运行状态**：四区独立 CLS=0 骨架屏；刷新保留旧数据不闪白；任意市场延迟 >15m 标琥珀 `缓存快照 HH:MM`；离线态禁用重扫但完整保留本地已缓存计划、自选与会话续接。
10. **异常与边界状态**：Zero-Delta 展示安静正向卡片并提供切「近24h」或进 `/market`；单接口失败局部渲染 `ErrorBlock`，风控接口失败绝不误报“当前无风险预警”；自选为空时不拿热门榜充数；访客态隐藏私有账本读本地自选。
11. **跨页深链协议**：B1 → `/stock/:symbol?preset=short_term&rightTab=plan&plan_id={id}`；B2 → `/stock/:symbol?preset=strategy_dev&tf={tf}&rightTab=strategy&snapshot_id={sid}&focus_bar={bar}`；B3 → `/stock/:symbol?tf={tf}&overlay=po3,sr&bottomTab=mtf`；假设到期 → `/stock/:symbol?rightTab=plan&sub=hypothesis&hypothesis_id={hid}`；主题 → `/market?view=themes&theme={slug}`；风控告警 → `/portfolio?sub=overview&book={book}&panel=risk`。
12. **快捷键映射**：全局 `⌘K`/`⌘1–6`/`⌘,`/`⌘\`/`Shift+R`/`?` + 本页 `J/K`、`Enter`、`E`、`Shift+E`、`1/2/3`（切增量窗口）。
13. **验收标准**：水位线增减计数精确；`FORMAL` 与 `RESEARCH_OBSERVE` 零混排；分市场独立状态与冲突告警通过；5 视口 × 双主题零横溢；FCP `<1.0s`、标记已读 `<50ms`。

---

### 4.2 工作区 02：市场与自选（Market & Watchlist Discovery，路由 `/market`，别名 `/screener`）

1. **页面定位**：跨市场机会发现、9 大产业主题透镜与多策略横截面扫描站，回答「市场中有哪些值得研究的机会？」。扫描热路径 100% 消费本地 Parquet 快照（Polars 向量化扫描 `<=2–5s`，彻底解耦于异步行情同步 Sync）。
2. **核心用户任务**：(a) 板块热力图与相对强弱扫图；(b) 浏览 9 大前沿产业主题透镜（**明确标注仅发现入口，非策略强制过滤**）；(c) 放量/跳空/52W 突破/波动挤压异动扫描；(d) 客观动量/波动/财务筛选 + 多策略并发扫描；(e) 无损队列推送至 WS03 并零丢失返回原位。
3. **信息架构**：Left Universe & 9 Themes Rail（`210px`，可折叠）+ 顶部单行 5 视图切换（`筛选表` / `多策略扫描` / `热力图与强弱` / `异动与突破` / `产业主题中枢`）与单行客观条件芯片条 + Center 虚拟滚动主画布（顶部 1 行展示 `snapshot_as_of_utc`、完整度与 `survivorship_coverage_ratio < 95%` 诚实警示）+ Right 快捷预览（`320px`，轻量 LWC v5 缩略图 + 客观体制与策略命中，**零主观总分**）。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `184px` @ `>=1440px`，`56px` @ `<=1280px`）：

| 视口 | 可用主区宽 | Left Universe Rail | Center Discovery Canvas | Right Quick-Preview | 降级策略 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`1536×960`** | `1352px` | `216px`（展开） | `808px` (`59.8%`；关预览 `1136px`) | `328px`（展开） | 三栏同屏，表格首列粘性固定 + 容器内横滚 |
| **`1440×900`** | `1256px` | `204px`（展开） | `736px` (`58.6%`) | `316px`（展开） | 同上；热力图 3 列板块块状网格 |
| **`1280×800`** | `1224px`（轨 `56px`） | `200px`（展开，可折） | `704px`（右预览展开） / `1024px`（默认收起抽屉） | 默认收起，按 `Space` 以 `336px` 玻璃抽屉滑出 | 保障宽表不挤压 |
| **`1024×768`** | `968px`（轨 `56px`） | 折为顶部股票池/主题下拉 | `944px` (`100%`) | 按 `Space`/点击滑出 `340px` 玻璃抽屉 | 筛选芯片最多折 2 行 |
| **`390×844`** | `390px` | 顶部选择器 | 单列标的卡；热力图退化为条形排行 | 取消侧预览，点行直入 WS03 | 高级筛选入 Bottom Sheet |

5. **高保真线框与视觉层级**：

```text
+------+-------------------------------------------------------------------------------------------------+
| 184  | 市场与自选  [筛选表] [多策略扫描] [热力图强弱] [异动突破] [产业主题(9)]    [送入终端队列 (28) →]          |
| /56  |-------------------------------------------------------------------------------------------------|
|      | 筛选：[美股核心 v] [RS20d > 0] [RVOL >= 1.5] [ATR% <= 6%] [+条件] [保存预设] [重置] [同步行情] [↻扫描]  |
|      |--------------------+--------------------------------------------------------+-------------------+
|      | 股票池与主题 216px | 本地快照截至 2026-12-12 21:00Z · 完整 48/50 · 耗时 1.4s| 快捷预览 328px [×]|
|      | ★ 我的自选 (18)    | 列预设:[动量量价 v][基本面][策略]  [/ 过滤代码...]      | NVDA · $138.42    |
|      |   核心跟踪 / 半导体|--------------------------------------------------------| ▲+2.84% [已收盘]  |
|      | 市场基础池         | ★ 标的    最新价  涨跌%  20D走势 RS20  RVOL  策略命中  | +---------------+ |
|      |   US/HK/CN/Crypto  | ★ NVDA   138.42 ▲+2.84%  ▁▃▄▆█  +8.4% 1.9x  2/6 命中  | | LWC v5 缩略图 | |
|      | 9大主题(仅发现入口)| ★ AVGO   186.40 ▲+3.12%  ▂▃▃▅█ +11.2% 2.4x  3/6 命中● | +---------------+ |
|      |   ai_datacenter    | ☆ ANET   108.25 ▲+1.85%  ▃▄▄▆▇  +6.1% 1.6x  1/6 命中  | 体制: 低波上行    |
|      |   semi_equipment   | ★ VRT    124.90 ▲+4.60%  ▁▂▄▇█ +15.0% 2.8x  2/6 命中● | 命中: 挤压突破(1d)|
|      |   memory_hbm       | ☆ CEG    248.10 ▼-1.15%  ▇▆▅▄▄  +2.3% 0.9x  0/6 命中  | OOS: +0.42R N=24  |
|      |   optical_inter... | ★ 0700   347.20 ▲+1.15%  ▅▄▃▄▅  +3.1% 1.5x  1/6 命中  | 毛利 75.2%[SEC]   |
|      |   liquid_cooling.. |                                                        | [终端打开 ↵] [★]  |
+------+--------------------+--------------------------------------------------------+-------------------+
```

6. **核心交互与状态持久化**：本地 Parquet 全池扫描由 Polars 分块（`<=100` 标/批）在 `<=2–5s` 完成；池内阈值修改、排序与列预设切换 `<16ms` 本地计算；全量状态写入 `sessionStorage("qp.market.state.v2")`（含 `virtualScrollTop`），与 WS03 往返误差 `<=2px`；大池同步走独立后台异步 Sync 任务带进度与取消。
7. **精确真实数据字段清单**：`DiscoveryRow`（`instrument_id`, `canonical_symbol`, `market`, `asset_class`, `price`, `change_percent`, `spark_20d`, `rs_5d/20d/60d`, `rvol_20d`, `atr_pct_14`, `hv_20d`, `rsi_14`, `bb_width_pctile_120d`, `dist_52w_high_pct`, `matched_strategies[]`, `regime_tag`, `pe_ttm`, `revenue_growth_yoy`, `gross_margin`, `roic`, `fcf_yield`, `days_to_earnings`, `analysis_status`, `snapshot_as_of_utc`, `survivorship_coverage_ratio`）；`ThemeHubRow`（9 大规范 slug + `is_discovery_only: true` + `overlap_warnings`）；`HeatmapNode`。
8. **后端引擎与 API 映射**：`GET /api/screener/universe`、`POST /api/screener/scan`（纯本地 Parquet 扫描，**不再按 `composite_score` 排序**）、`POST /api/engine/strategies/batch-scan`、`GET /api/intelligence/themes`（9 大规范 slug）、`GET /api/market/heatmap`、`GET /api/intelligence/anomalies`、`GET/POST/DELETE /api/screener/presets`、独立同步接口 `POST /api/market/sync`。
9. **动态运行状态**：12 行固定高度虚拟表骨架；后台行情同步中在表头上方展非阻塞蓝进度条与取消键；缓存超 5 分钟标 `本地快照 HH:MM`；离线态支持对已缓存全池 100% 筛选与推送终端队列。
10. **异常与边界状态**：No-Match 拆出各条件拦截统计并给一键放宽；切至 `CRYPTO` / `ETF` 自动灰显不适用企业基本面芯片并说明原因；自选目录故障报 `WATCHLIST_CATALOG_UNAVAILABLE` 绝不静默切默认池；策略 0 命中诚实报 0。
11. **跨页深链协议**：支持 `/market?view={screener|multi_strategy|heatmap|anomalies|themes}&theme={slug}&universe=...&strategies=...&tf=...`；入 WS03 写 `qp.terminal.activeQueue` 与 `from=market`。
12. **快捷键映射**：全局键 + `/` 聚焦过滤、`J/K` 移选中行同步预览、`Enter` 打开 WS03、`Shift+Enter` 新标签、`Space` 切右预览、`W` 切自选、`[` 折左轨、`Alt+1..5` 切 5 视图、`Shift+R` 重扫、`Esc` 栈式关闭。
13. **验收标准**：9 大规范 slug 完整且 `is_discovery_only=true`；721 标本地 Parquet 扫描 `<=5s`（硬上限 `<=15s`）；往返 WS03 状态与 `scrollTop` 误差 `<=2px`；DOM 零主观综合分排序；500 行 `@tanstack/react-virtual` 过滤 `<20ms` 稳定 60fps。

---

### 4.3 工作区 03：证券研究终端（Security Research Terminal，日常核心主屏，路由 `/stock/:symbol`）

1. **页面定位**：QuantPilot AI 2.0 日常核心主屏，回答「为什么关注这只标的、依据与风险在哪里？」。进入 **`100vw × calc(100vh - 44px)` 全视口液态终端模式**（整页零外层滚动条，内部面板独立滚动），始终保证主图绝对视觉统治地位（`>= 55%` 视口总宽，按 `F` 焦点全屏 `>= 88%`）。
2. **核心用户任务**：(a) `QuantChartEngine (LWC v5)` 全高度多周期看图（单图 / `1d+4h` / `4h+1h`）、6+ 平权可选叠加层、7 种逻辑坐标画线与严格因果回放；(b) 无黑箱客观策略与体制诊断；(c) 5Y/8Q SEC PIT 财务、估值分位与 Peer Comps 核验；(d) `EvidenceRef v2` 研报与上下文 AI Copilot 质询；(e) 图上拖拽 Entry/SL/TP 计划线、3 表假设立论与双轨记分卡。
3. **信息架构（3-Pane + Bottom Dock，顶部 Chrome 硬压至 `<= 108px`）**：
   - **压缩两行顶带（合计 `64px`，叠加全局 `44px` Topbar = `108px` 硬上限）**：
     - **Row 1（`34px`）**：左栏折叠 `[` + 多标的标签条（最多 12 个，`⌥[`/`⌥]` 切换）+ 精简标的身份/现价/OHLCV 游标读数 + 周期切换（`15m/1h/4h/1d/1w/1mo`）+ 分屏（`单图|1d+4h`）+ 回放开关 `R` + 5 预设下拉 + 撕出副窗 + 全屏 `F` + 右栏 `]`。
     - **Row 2（`30px`）**：单行叠加层与工具带——`EMA/BOLL` | `S&R/PO3` | `SMC` | `AVWAP(A)` | `VP(柱内估算)` | `缠论(可选)` | `7画线` | `策略标记` | `计划线(P)`。
   - **Left Pane（自选与队列快切栏）**：`我的自选 | 市场队列(N) | 9主题组 | 今日信号`，`38px/44px` 双行微项带 Delta 徽点。
   - **Center Main Stage（主图表舞台 `>= 55%` 总宽）**：全高 `QuantChartEngine` 画布 + 条件呈现的 `36px` 回放控制条（激活 `ReplayBarrierContext` 时显现）。
   - **Right Dock（4 维专业研究副屏，`Alt+1..4`）**：
     - **Tab 1 `策略与环境`（零主观 3D/6D 分！）**：客观 Regime（趋势/波动率分位/流动性/保护态）+ 已命中/未命中/被门控拦截的策略逐条条件明细 + OOS 真实统计（`N<10` 灰标样本不足）+ 直达 WS04。
     - **Tab 2 `财务与估值`**：股票展示 5Y/8Q SEC XBRL 三表（支持 `As-Reported PIT` / `Restated` 双视图）、`MetricTrace v2` 可展开公式、5Y 估值分位带与 Peer Comps（含 Comparability Guardrails）；ETF/Crypto 自动切换专属指标零假财报。
     - **Tab 3 `AI 证据研究`**：四段式对抗简报（Bull / Bear / Pre-Mortem / Invalidation）+ 可点击 `EvidenceRef v2` 角标（直达 SEC 原文或滚动至对应 K 线）+ Context-Aware Copilot（本地 Ollama 绿标 / 回放态强制展示大模型参数记忆局限声明）。
     - **Tab 4 `交易计划与假设`**：与主图双向 60fps 绑定的交互计划器（`1.5×ATR` 吸附、实时 `R-multiple`、单票风控与建议股数、`实盘关闭` 锁定）+ 3 表投资假设台账（支持绑定图上画线）+ 不可删改双轨记分卡。
   - **Bottom Dock（4 维底层船坞，默认 `184px`，可折至 `28px`，`Shift+Alt+1..4`）**：Tab 1 `多周期共振矩阵`（`15m/1h/4h/1d/1w`，不可用诚实标原因）| Tab 2 `指标与量价分解`（同步时间轴副图）| Tab 3 `历史信号与模拟成交`（点击居中定位并支持以此柱进回放）| Tab 4 `事件、公告与资讯`（SEC Form 4/8-K/财报倒计时）。
4. **多视口精确像素布局（顶栏 `44px`，WS03 全局左轨自动收为 `56px`，硬保证 Center `>= 55%` 视口总宽）**：

| 视口 | 全局轨 | Left Pane | Right Dock | **Center 宽（占视口总宽 / 占终端区）** | Bottom Dock | 防挤压与双图保护规则 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`1536×960`** *(及 `864`)* | `56px` | `232px` | `340px` | **`908px` (`59.1%` / `61.4%`)** | `184px` | 左右并排 `1d+4h`；拖拽硬锁 Center `>= 845px (55.0%)` |
| **`1440×900`** | `56px` | `220px` | `324px` | **`840px` (`58.3%` / `60.7%`)** | `172px` | 左右并排 `1d+4h`；拖拽硬锁 Center `>= 792px (55.0%)` |
| **`1280×800`** | `56px` | `200px` | `308px` | **`716px` (`55.9%` / `58.5%`)** | `152px` | 拖拽扩宽任一侧栏触发**互斥自动折对侧栏**（硬锁 `>= 704px / 55.0%`）；开 `1d+4h` 自动折底栏至 `28px` |
| **`1024×768`** | `56px` | **默认 `0px`（`240px` 玻璃滑出层）** | `308px` | **`660px` (`64.5%` / `68.2%`)** | **默认折 `28px`**（展 `168px`） | 左浮层不挤主图；拖拽硬锁 Center `>= 564px (55.1%)` |
| **`390×844`** | 隐藏 | 顶部呼出自选 Sheet | 图表下方 4 段切换 | `390 × 320px`（单图） | 归入下方折叠卡 | 禁用拖拽与双图；触控目标 `>= 44px` |

5. **高保真线框与视觉层级**：

```text
+----+---------------------------------------------------------------------------------------------------+
|56px| [⌘K 搜索...]         US 休市·收盘 | HK 交易 | BTC 7x24            [隐私⌘⇧P][主题][模拟·实盘关闭] | 44px
+----+---------------------------------------------------------------------------------------------------+
|    | [[] [NVDA ▲2.8%×][AVGO ▲3.1%×][+] NVDA $138.42 O135.1 H139.2 L134.8 C138.4 | 15m 1h 4h [1d] 1w | [单|1d+4h][R][日常v][撕窗][F] []] | 34px
| 56 +---------------+------------------------------------------------------------+----------------------+
| px | 自选/队列 220 | EMA20/50 | PO3 | SMC | AVWAP(A) | VP(柱内估算) | 缠论 | 画线 | 策略标 | 计划线(P)  | 30px
| 图 | [我的自选 v]  +------------------------------------------------------------+ [策略][财务][AI][计划]
| 标 | [/ 过滤...]   |                                                     149.80 | 客观体制 (零主观分)  |
| 轨 | ★ NVDA 138.42 |                   TP1 149.80 (+2.4R) ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄  | 趋势: 低波上行       |
|    |   ▲2.84% [●]  |                                        ┌─┐ [VP柱内估算] | HV20: 42%分位        |
| 今 | ★ AVGO 186.40 |                            ┌─┐  ┌─┐    │ │ ████         | 保护: 正常 · 无熔断  |
| 市 |   ▲3.12% [▲]  |       Entry 138.50 ════════╪═╪══╪═╪════╪═╪═██████ 138.42|----------------------|
| 研 | ★ MU   104.20 |                   ┌─┐  ▲   └─┘  └─┘    └─┘ ████         | 策略规则评估         |
| 策 |   ▲1.85% [◆]  |       SL    133.50 ─┼─┼──────────────────██───── 133.50 | ▼ 已命中 (2/6)       |
| 机 | ★ 0700 347.20 |                ┌─┐└─┘    [PO3 支撑 133.2]                | ● 挤压突破 (1d)      |
| 组 |   ▲1.15%      |                └─┘                                         |   ✓ BB宽分位 14%     |
|    |               | ▆▃▂▄▅▇▄▃▂▅▇█▅▃▂▄▆▇▆▄▃▂▅▆▇▅▃▂▄▅▇▆▄▃▂▅▇█▆▄▃▂▄▅▇  Vol  |   ✓ 收盘>EMA20 & 放量|
|    |               | [ReplayBarrier 激活态: 截点 2026-11-18 | ← | Space | → | Esc] |   OOS: +0.42R (N=24) |
|    |               +============================================================+ ● 顺势回踩 (4h)      |
|    |               | [多周期矩阵] [指标量价] [历史信号成交] [事件公告]      [v]  |   OOS: 样本不足(N=8) |
| 设 |               | 1w 多头 RSI 64.2 | 1d● 多头 RSI 61.4 | 4h 多头 RSI 58.9    | ▼ 未命中 (4/6)       |
| 锁 |               | 15m 不可用(免费源仅60d，未用日线替代)                       | ○ 均值回归(✗RSI=61.4)|
+----+---------------+------------------------------------------------------------+----------------------+
```

6. **核心交互、拖拽缩放与跨窗同步**：1px 视觉细线 + 6px 隐形热区 `rAF` 拖拽，双击恢复预设比例；布局变更防抖 300ms 持久化至 `workspace-state.v2.json`；点击「撕窗」打开独立副窗（上限 4），经 `BroadcastChannel('qp_terminal_sync_v2')` 毫秒级同步因果十字线、标的联动与 `ReplayBarrierContext`；主图拖拽 SL/TP 线 60fps 回写 Tab 4 表单。
7. **精确真实数据字段清单**：`BarIdentity v2`（26 列含 `available_at_utc`/`session_type`/`is_closed`）、`VolumeProfileResponse`（含 `computation_mode` 与强制披露文案）、`SymbolStrategyDiagnostics`（`regime`, `evaluations[]` 零主观总分）、`ExtendedStockFundamentals`（5Y/8Q `sec_xbrl_facts_pit` + `metric_traces` + `valuation_percentiles` + `peers`）、`ResearchBrief`（`EvidenceRef v2` + 4 块对抗结构）、`TradePlanRecord`、`InvestmentHypothesisV2`、`ChartDrawing`。
8. **后端引擎与 API 映射**：`GET /api/market/{quote,bars,stream,guards,sr-anchors,po3-levels,volume-profile}/{symbol}`、`GET /api/engine/strategies/evaluate-symbol/{symbol}?as_of_utc=...`、`GET /api/research/{financials,peers}/{symbol}`、`POST /api/research/{symbol}/{stress-test,copilot}`、`GET/POST/PATCH/DELETE /api/plans` & `/api/hypotheses` & `/api/chart-drawings`、`GET /api/trend/{timeframes,scorecard}`。
9. **动态运行状态**：`useResolvedStockSymbol` 严防切标串台（缓存内切标 `<150ms`）；SSE 报价推送局部刷新不重置缩放；进入回放态亮 `3px` 琥珀顶边、切断 SSE、锁下单按钮、Copilot 展示预训练记忆局限；离线态完整可看缓存图、本地 Wilder 指标、画线与本地 Ollama。
10. **异常与边界状态**：周期不可用诚实提示并给一键切日线（禁日线冒充小时线）；策略 0 命中自动展开未命中差距条款；Crypto/ETF 不发企业财务请求；亏损/负权益企业 PE/ROE 标 `—` + 原因；回放截点早于窗口提示扩至 5 年。
11. **跨页深链协议**：`/stock/:symbol?tf=4h&split=1d+4h&preset=us_short_term&rightTab=plan&bottomTab=mtf&overlay=po3,vp&snapshot_id=...&opportunity_id=...&replay_cutoff_utc=...&queue=active`；URL 经 `replaceState` 实时同步可复现现场。
12. **快捷键映射**：完整继承 §3 零冲突总表（`1–6` 切周期、`F` 全屏、`R` 回放、`←`/`→`/`Space` 步进、`⌥[`/`⌥]` 切标的标签、`[`/`]` 折左右子栏、`⌘J` 折底栏、`S`/`P`/`A`/`W`/`J`/`K`/`Esc`、`Alt+1..4`、`Shift+Alt+1..4`、`⌘⇧1..5`）。
13. **验收标准**：4 桌面视口默认与极限拖拽下 `centerWidth / viewportWidth >= 0.55`；顶部 Chrome `<= 108px`；切图层 `0` 次 `chart.remove()`；Volume Profile 必现柱内估算披露；Tab 1 零主观总分；回放 E2E 断言全图/副窗/右栏/Copilot 0 条 `> cutoff` 未来数据且 Copilot 顶部可见参数记忆局限声明；连切 5 市场 0 串标。

---

## 5. 页面设计规范（工作区 04–06 与系统设置 · 完整 PART 9.3 13 项规格）

### 5.1 工作区 04：策略实验室与持续可比较策略库（Strategy Lab & Comparable Strategy Registry，路由 `/strategy`）

1. **页面定位**：超越普通技术指标工具的端到端可复现量化策略研究与长期评估中枢，回答「**哪条策略经得起样本、成本、样本外、市场体制与数月前向模拟的五维比较，应当保留、观察、降权还是淘汰？**」。页面以 **持续可比较策略库（Comparable Strategy Registry & 五维证据卡）** 为核心枢纽，普通模式与专业模式共享唯一 **`StrategySpec v2`**（`backend/strategy_spec/schema.py`），并将 `0/6 Validated` 诚实现状与失败/淘汰墓志铭升格为一等公民以根除幸存者偏差。
2. **核心用户任务**：(a) 在 **持续可比较策略库** 中跨策略横向对比 5 大可审计支柱（样本维度 · 成本维度 · 样本外表现 · 市场适应性 · 前向模拟记录）并审查每条策略的留存裁决（`RETAIN 保留` / `WATCH 观察` / `DEMOTE 降权` / `RETIRED 淘汰`）；(b) 以可视化积木 / NL 安全起草（仅 L1 `dsl_ast`）或专业 Python API v2 编写统一规则；(c) 沿 8 步研究轨完成回测、Purged WFO、密封保留集盲测、1×/2×/3× 成本压测、模块消融、参数高原与蒙特卡洛；(d) 在专业研究矩阵开展 Polars 截面因子分析与体制×策略矩阵研究，并维护不可删改的 DSR 试验账本与 `StrategyMortalityEngine`（`M1..M6` + `StrategyObituary`）死亡日志。
3. **信息架构（严守最多 2 层横向导航）**：
   - 顶栏上下文行（第 1 层）：4 个顶层视图（**`持续可比较策略库`（核心中枢）** / `规则与 8 步验证` / `专业研究矩阵` / `死亡日志与知识库`）+ 当前策略版本选择器（不可变 `snapshot_id` 锁）+ `[普通模式 | 专业模式]` 切换 + 全局任务队列徽标。
   - **视图 1（核心中枢 · 持续可比较策略库 & 五维证据卡）**：顶部 1 行诚实状态汇总条（显式披露当前 `0/6 Validated` 基线、前向影子运行中数量、已降权与已退役墓志铭计数 + 留存裁决筛选芯片 `全部 | RETAIN | WATCH | DEMOTE | RETIRED`）+ 主区 **`StrategyComparisonRecord` 五维并排比较表**（支持固定勾选 2–4 条策略展开全量五维并排对比抽屉/面板），点击任意策略即在右侧/下方展开标准 **五维证据卡（5-Pillar Evidence Card）**：
     1. **样本维度**：`universe_id`、`symbol_count`、`timeframe`、`date_range`、`trade_count_n`（`<10` 锁灰）、`parquet_snapshot_sha256`、`pit_grade`；
     2. **成本维度**：`commission_model`、`slippage_bps_p50`、`gross_cagr` vs `net_cagr`、`cost_drag_pct`、`turnover_annual`、`stress_1x_2x_3x_breakeven_mult`；
     3. **样本外表现**：`is_sharpe` vs `oos_sharpe`、`oos_decay_ratio`、`wf_folds_passed`、`mc_p95_max_dd`、`deflated_sharpe_p`、`n_trials`；
     4. **市场适应性**：6 体制因果 Sharpe / 期望 R 热力条（`UP_LOW_VOL` / `UP_NORMAL` / `UP_HIGH_VOL` / `RANGE_LOW_VOL` / `RANGE_HIGH_VOL` / `DOWN_TREND`，`n<10` 标 `样本不足`）+ 显式标注 `best_regime` 与 `failure_regime`；
     5. **前向模拟记录与留存裁决**：`forward_days`、`forward_trades_n`、`forward_net_expectancy_r`、`live_vs_bt_slippage_drift_bps`、`forward_decay_status` + 留存裁决徽标（`RETAIN 保留` / `WATCH 观察` / `DEMOTE 降权` / `RETIRED 淘汰`）与 `M1..M6` / `StrategyObituary` 验尸直达入口。
   - **视图 2（规则与 8 步研究轨）**：第 2 层横轨 `1.Idea → 2.Structured Rule → 3.Params → 4.Backtest → 5.OOS/WFO → 6.Robustness & Ablation → 7.Shadow/Paper → 8.Scorecard & Retirement`；左侧配置/编辑器 + 右侧透明 `StrategySpec v2` 预览/成本风控预检与诊断画布。
   - **视图 3（专业研究矩阵 · 左侧轻型二级子项列表，绝不新增第 3 行横向页签）**：`因子实验室 (Polars)`、`六大家族竞技场`、`多持有期与多周期对照`、`市场状态 × 策略矩阵`。
   - **视图 4（死亡日志与知识库）**：版本谱系树、只增不减 DSR 试验计数器（含密封保留集解封审计）、自动化 `StrategyMortalityEngine`（`M1..M6`）死亡档案与不可变 `StrategyObituary`（含 Phase 0 `rsi_reversion@v2` 的 `REVOKED_NON_REPRODUCIBLE` 归档）。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `184px` @ `>=1440px`，`56px` @ `<=1280px`）：

| 视口 | 视图 1（持续可比较策略库 & 五维证据卡） | 视图 2（8 步研究轨） | 视图 3（专业矩阵） | 视图 4（死亡日志与知识库） |
| :--- | :--- | :--- | :--- | :--- |
| **`1536×960`** | 左五维比较表 `62%` + 右常驻五维证据卡 `38%`（勾 2–4 条切并排对照） | 8 步全标签单行横轨；左 `400px` + 右 `1fr` | 左 `180px` 子导航 + 2 列图/表网格 | 左列表 `64%` + 右墓志铭详情常驻 `36%` |
| **`1440×900`** | 左比较表 `60%` + 右常驻五维证据卡 `40%` | 8 步紧凑横轨；左 `368px` + 右 `1fr` | 左 `168px` 子导航 + 2 列网格 | 左列表 `62%` + 右详情 `38%` |
| **`1280×800`** | 全宽五维比较表 + 点击行滑出 `440px` 五维证据卡玻璃抽屉 | 8 步编号+简词；左 `332px` + 右 `1fr` | 上图下表（零挤压） | 左表 `100%` + 滑出 `440px` 玻璃抽屉 |
| **`1024×768`** | 粘性首列五维比较表 + `440px` 证据卡抽屉 | 折为步骤下拉 + 主结果区 `100%` | 单列纵向 + 粘性首列横滚 | 单列宽表 + 滑出抽屉 |
| **`390×844`** | 策略五维摘要卡片流（显裁决徽标、OOS、2x 成本、前向笔数） | `Step k/8 ▼` 紧凑条；代码只读摘要 | 核心指标卡 + 横滑表 | 卡片列表（显版本、DSR 与淘汰原因） |

5. **高保真线框与视觉层级（核心中枢：持续可比较策略库 & 五维证据卡）**：

```text
+------+-------------------------------------------------------------------------------------------------+
| 184  | 策略实验室  [●持续可比较策略库 | 规则与8步验证 | 专业矩阵 | 死亡日志]   [普通|专业] [任务(1)] [+新建]    |
| /56  +-------------------------------------------------------------------------------------------------+
|      | 诚实基线: 当前 0/6 通过完整 S1-S12 (1 已撤销不可复现)  筛选:[全部|RETAIN|WATCH|DEMOTE|RETIRED][对比(2)] |
|      +-------------------------------------------------------+-----------------------------------------+
|      | 持续可比较策略库 (StrategyComparisonRecord 五维总表)   | 五维证据卡 · A1 趋势波段 v2.3.0 [WATCH]  |
|      | 策略快照     样本N   净CAGR/成本  OOS/DSR  前向   裁决 | 快照: snap_a1_9f4a | 仅允许影子观察      |
|      | ☑ A1趋势v2.3 148 1d  13.1%(2.45x) 0.78/.91 0笔  [观察] | ① 样本: us_core50(50) 1d 2019-26 N=148  |
|      | ☑ D1挤压v1.8 112 4h  11.4%(2.10x) 0.69/.90 0笔  [观察] |    SHA: e4b9..8c31 | 幸存覆盖 88.4% ⚠   |
|      | ☐ C1均值v1.5  94 1d   7.2%(1.65x) 0.44/.71 0笔  [降权] | ② 成本: REALISTIC_V2 滑点p50 6.2bps     |
|      | ☐ B1短动v1.2  36 4h   4.1%(1.10x) 0.31/.62 36笔 [淘汰] |    毛16.8%→净13.1%(-3.7%) | 盈亏临界2.45x|
|      | ☐ RSI反v2.0*  -- 1d  [REVOKED 不可复现]    0笔  [淘汰] | ③ 样本外: IS 1.32 → OOS 0.78 (衰减0.59) |
|      |                                                       |    WFO 4/5折 | MC P95 -21.4% | N_tr=37  |
|      |                                                       | ④ 体制适应性 (6 因果体制):               |
|      |   [切至 规则与8步验证工作台 →]                        |    最优: UP_LOW_VOL(SR 1.42)            |
|      |   [查看 B1/RSI 策略墓志铭 (StrategyObituary) →]        |    失效: RANGE_HIGH_VOL(SR -0.64)       |
|      |                                                       | ⑤ 前向模拟: 0天 / 0笔严格归因 (PRE_SHAD) |
|      |                                                       |    [启动零资金影子盘] [进8步轨] [核验K线] |
+------+-------------------------------------------------------+-----------------------------------------+
```

6. **核心交互与状态机制**：策略库支持勾选 2–4 条策略一键进入五维并排对比视图；编辑规则/参数/成本立即重算 `draft_hash`，不覆写已定版 `snapshot_id`，同时把 Step 4–7 转为 `STALE` 态并禁用旧结果的晋升操作；所有 >2s 回测/WFO/高原/蒙特卡洛走 `--job-worker` 独立子进程 + SSE 进度推流与 3 秒强杀取消，UI 图表接口 p99 `<30ms` 零卡顿；组合模块统一走 `skfolio 1.15.10`（拒绝 `Riskfolio-Lib`）。
7. **精确真实数据字段清单**：唯一 `StrategySpec v2`（`api_version: "quantpilot.strategy/v2"`, `paradigm`, `idea_card`, `indicator_bindings[].unit`, `decision_timing: "NEXT_OPEN"`, `cost_profile: "MARKET_REALISTIC"` — **零硬编码 `slippage_bps`，可变验证态外置**）、不可变 `StrategySnapshot`（`snapshot_hash`）、**`StrategyComparisonRecord`**（五维全量字段：`universe_id`/`symbol_count`/`timeframe`/`date_range`/`trade_count_n`/`parquet_snapshot_sha256`/`pit_grade`；`commission_model`/`slippage_bps_p50`/`gross_cagr`/`net_cagr`/`cost_drag_pct`/`turnover_annual`/`stress_1x_2x_3x_breakeven_mult`；`is_sharpe`/`oos_sharpe`/`oos_decay_ratio`/`wf_folds_passed`/`mc_p95_max_dd`/`deflated_sharpe_p`/`n_trials`；6 体制因果矩阵 + `best_regime`/`failure_regime`；`forward_days`/`forward_trades_n`/`forward_net_expectancy_r`/`live_vs_bt_slippage_drift_bps`/`forward_decay_status`/`retention_verdict`）、`BacktestDiagnosticReport`、`StrategyObituary`。
8. **后端引擎与 API 映射**：`GET /api/strategy-lab/comparison-registry`（读取 `v_strategy_comparison_registry`）、`POST /api/strategy/copilot/compile-spec-v2`、`POST /api/strategy-lab/{compile,backtest,wfo,robustness,ablation,factor-eval}`、`GET /api/strategy-lab/{versions,mortality-log,obituaries,dsr-ledger}`、`POST /api/jobs` & `GET /api/jobs/{id}/events`；严格复用 `backend/backtest/execution_model.py` 与 `backend/quant_core/portfolio_optimizer.py`。
9. **动态运行状态**：任务队列 SSE 实时推送阶段进度（如 `WFO 3/5 折`）；重启后自动标 `INTERRUPTED_BY_RESTART` 并支持用同一 `frozen_input_sha256` 一键重跑；离线态 100% 支持查看全部五维对比档案、可视化积木、DSL、Python 沙箱与本地 Parquet 回测。
10. **异常与边界状态**：`N < 10` 强制隐藏胜率标 `样本不足`；`survivorship_coverage_ratio < 95%` 置顶醒目警示；诚实展示 Phase 0 清债后 **`0/6 Validated`** 现状（严禁调低冻结门槛，`rsi_reversion@v2` 标 `REVOKED_NON_REPRODUCIBLE` 并锁 `RETIRED`）；AI 关闭或离线时 NL 区平滑降级为离线提示不影响其余功能；缺 4h 数据诚实标 `无真实4h数据`；AST/单位/未来函数错误精确定位行号。
11. **跨页深链协议**：五维证据卡 / Step 8 → `/opportunities?snapshot_id={sid}&from=strategy`（版本锁订阅）、`/portfolio?sub=overview&book=shadow_virtual&deploy_snapshot_id={sid}`；逐笔成交行 → `/stock/:symbol?tf={tf}&ts={entry_ts}&exit_ts={exit_ts}&snapshot_id={sid}&mode=backtest_audit`。
12. **快捷键映射**：全局键 + `⌘Enter` 运行当前步骤、`⌘S` 保存草稿修订、`⌘⇧M` 切普通/专业模式、`1–8` 跳 8 步轨（视图 2）、`J/K` 切策略库行并同步右侧五维证据卡、`[` 折左配置栏、`Esc` 关抽屉。
13. **验收标准**：`v_strategy_comparison_registry` 完整渲染 5 大支柱与 `RETAIN/WATCH/DEMOTE/RETIRED` 裁决且严禁隐藏 `RETIRED` / `REVOKED` 记录；普通与专业模式加载同一 `StrategySpec v2` 逐笔误差 `<1e-6`；改参数立即置 `STALE`；淘汰策略后 `N_trials` 不减且生成 `StrategyObituary`；`N<10` 屏蔽胜率；`survivorship_coverage_ratio < 95%` 必显横幅；并发 2 个 `--job-worker` 期间 `/api/market/bars/{symbol}` p99 `<=30ms`。

---

### 5.2 工作区 05：交易机会中心与预测跟踪（Opportunity Center，路由 `/opportunities`，别名 `/signals`）

1. **页面定位**：统一的可审计交易机会生命周期、版本锁定条件提醒与双轨预测记分台，回答「哪些标的刚出现、接近或失效了可核验的交易条件？」。所有机会与提醒 100% 经由 **`UnifiedRuntimeDispatcher.evaluate_step(snapshot_id, select_closed_bars(bars))`** 生成，**彻底废弃旧 `dsl_compiler`、`signal_registry` 与私有 `filter_closed_bars`**。
2. **核心用户任务**：(a) 按 `Watch → Near → Triggered → Plan → Executed`（+ `Invalidated` / `Expired` 终态）管理每日机会流；(b) 1-Click 跳至 WS03 精确触发已收盘 K 线核验条件与计划线；(c) 管理硬锁 `snapshot_id` 且受 A09 6 元组去重保护的条件提醒；(d) 在双轨版本化记分卡审视纯方向命中率与计划扣费实证表现。
3. **信息架构（严格整改 Veto #7：顶部最多 2 层紧凑横条！）**：
   - **顶栏行 1（`40px`）**：3 主视图切换（`机会生命周期板` / `条件提醒规则` / `双轨预测记分卡`）+ 内联可点击计数胶囊（`正式新触发` / `接近 Near` / `风控止损 RISK_STOP`）+ 数据截至时间与延迟胶囊。
   - **顶栏行 2（`38px`）**：单行筛选条（`市场`、`信号三类隔离: 全部|FORMAL|RESEARCH_OBSERVE|RISK_STOP`、`策略快照`、`显示终态: 失效/过期`、`[看板 Kanban | 列表 Table]`）。
   - **视图 1（机会生命周期板）**：支持 5 泳道看板（点卡滑出右抽屉）或 `62% / 38%` 高密度主从表；明确分离三类不可越权信号（`FORMAL` 仅限 S1–S10 审批快照、`RESEARCH_OBSERVE` 含全部草稿与 `Near`、`RISK_STOP` 仅限活跃计划/持仓保护且**永不受策略降级/退役静音**）。
   - **视图 2（条件提醒规则管理器）**：硬锁 `snapshot_id`（策略出新版不静默漂移）；简单价位/均线提醒后台编译为 1 行标准 `CompiledStrategyIR (origin=USER_PRICE_ALERT)`；完整展示 **A09 6 元组去重键** `SHA256(consumer_id | snapshot_id | symbol | timeframe | bar_close_utc | transition_type)` 与四段投递时间戳（收盘 → 计算 → 提交 → 真实回执）。
   - **视图 3（双轨版本化预测记分卡）**：
     - **Track 1 纯方向记分卡**：冻结只读保留 1.x `direction_forward_12_v1` 历史归档（**严禁与 v2 混算**）；2.0 `direction_multi_h_v2` 按 `[feed_identity, snapshot_id, protocol]` 分账，满 `1/3/5/12` 根已收盘柱结算，保留 `UP/DOWN/NEUTRAL` 与未命中，内置**朴素动量延续基线**，仅在非重叠独立窗口 `separatePairs >= 30` 时输出 Bonferroni-Wilson 95% 置信区间（`N<10` 屏蔽胜率）。
     - **Track 2 计划结果记分卡（`plan_outcome_1_5d_v2`）**：经 `ExecutionModel v2` 模拟结算 `1–5` 交易日结果，优先同源 `1m` OHLC 全区间校验裁决盘中双触（否则标 `CONSERVATIVE_STOP_FIRST` / `AMBIGUOUS` / `DATA_GAP`），严格按 `FORMAL` vs `RESEARCH_OBSERVE` 分列展示触发率、TP/SL 先触比、MAE/MFE 与扣费净期望。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `184px` @ `>=1440px`，`56px` @ `<=1280px`）：

| 视口 | 列表 + 审查器布局 | 看板视图策略 | 条件提醒 & 双轨记分卡 |
| :--- | :--- | :--- | :--- |
| **`1536×960`** | 列表 `62%` + 常驻右审查器 `38%` | 5 泳道同屏平铺，点卡滑出 `460px` 玻璃审查器 | 全列展示；记分卡左右 2 列（Track 1 / Track 2） |
| **`1440×900`** | 列表 `60%` + 常驻右审查器 `40%` | 5 泳道紧凑 `228px/列`（泳道区轻度横滚） | 记分卡 2 列网格 |
| **`1280×800`** | 列表 `58%` + 常驻右审查器 `42%` | 泳道区独立横滚 + 提示切列表模式 | 记分卡上下双区 |
| **`1024×768`** | 列表 `100%` + 点击滑出 `440px` 玻璃抽屉 | 阶段胶囊切换 + 单阶段 2 列卡片网格 | 粘性首列 + 容器内横滚 |
| **`390×844`** | 阶段胶囊 + 单列卡片流 + 底部 Sheet 审查器 | 回落为阶段筛选卡片流（按钮 `>=44px`） | 核心 4 指标卡 + 精简列表 |

5. **高保真线框与视觉层级（严格 2 层顶栏）**：

```text
+------+-------------------------------------------------------------------------------------------------+
| 184  | [生命周期板(默认) | 条件提醒(12) | 双轨记分卡]  (正式新触发 4)(接近Near 6)(风控止损 1)  [截至16:00 EST ✓]| 40px
| /56  +-------------------------------------------------------------------------------------------------+
|      | 筛选:[市场:全部v][口径:全部|FORMAL|OBSERVE|RISK_STOP][策略快照v][终态:失效3 过期5]  [看板|列表] [/过滤]| 38px
|      +---------------------------------------------------------------+---------------------------------+
|      | 左主区：高密度机会表 (62%) 或 5 泳道看板                       | 右固定审查器 (38%)              |
|      | 标的    阶段      口径    策略快照       触发柱/差距  净期望   | NVDA · 正式触发 [FORMAL]        |
|      | NVDA    Triggered FORMAL  回踩收复v2.3   12-12 16:00 +0.68R   | 快照: v2.3.0+sha256:9f4a21c8    |
|      | 0700.HK Near      OBSERVE 均线共振v1.4   差 0.32 ATR +0.41R   | 触发柱: 2026-12-12 1d (已收盘)  |
|      | AAPL    Plan      FORMAL  挤压突破v2.1   冻结#P892   +0.55R   | 入场 138.2–140 | SL 133.5 | TP150|
|      | SMCI    RiskStop  RISK    活跃持仓保护   跌破 38.20  保护触发 | R=2.40 | 历史 N=42 · +0.68R     |
|      | MSFT    Executed  FORMAL  回踩收复v2.3   local_paper +1.10R   | 事件风险: 3日后美国 CPI         |
|      |                                                               | ✓ Close>EMA50  ✓ RSI14=32.4     |
|      |                                                               | [1-Click 核验精确触发 K 线 ↗]   |
|      |                                                               | [确认为冻结计划 (P)] [标记失效]  |
+------+---------------------------------------------------------------+---------------------------------+
```

6. **确定性 `Near` 判定与策略退役联锁**：
   - **`Near` 确定性引擎（`backend/quant_engine/proximity.py`）**：直接从 `CompiledStrategyIR` 入场 AST 推导，绝不手写第二套条件——高周期/体制/布尔条件作硬前置门（未通过永不进 `NEAR`）；定量条款按指标量纲计算无量纲距离 $d_k$（价格 `0.50 ATR`、振荡器 `0.05` 即 5 点、比率 `0.15`），仅在已收盘柱更新并强制归入 `RESEARCH_OBSERVE`，UI 明示具体条款差距（如 `距突破位 0.32 ATR`）；盘中仅独立列参考，不写持久化状态。
   - **策略退役级联联锁（`StrategyMortalityEngine → UnifiedSignalHub`）**：策略进 `WATCH_DEGRADED` 自动挂琥珀降级标；进 `PAUSED_BY_GUARDIAN` / `RETIRED_OBITUARY` / `REVOKED_NON_REPRODUCIBLE` 立即**永久硬阻断新 `FORMAL` 发射**、将未确认机会批量转 `EXPIRED (STRATEGY_RETIRED)`、**100% 保持活跃持仓 `RISK_STOP` 保护有效**，并永久只读保留历史记分卡与 `N_trials`。
   - **计划冻结铁律**：`TRIGGERED → PLAN` 瞬间写入不可变 `frozen_judgment_snapshot` 并同步在 3 表 `investment_hypotheses` 生成关联记录。
7. **精确真实数据字段清单**：`OpportunityItemV2`（含 `snapshot_id`, `classification`, `lifecycle_stage`, `closed_trigger_bar_ts`, `is_closed_bar_verified: true`, `near_clause_distances[]`, `plan`, `historical_edge`, `event_risks[]`, `condition_checks[]`, `frozen_judgment_snapshot_id`, `data_provenance`）、`AlertRuleV2`（含 A09 6 元组 `dedupe_key` 与 4 时间戳）、`DualTrackScorecardResponse`。
8. **后端引擎与 API 映射**：`GET /api/opportunities`、`POST /api/opportunities/{id}/{confirm-plan,invalidate}`、`GET/POST/PATCH /api/alerts/rules`（调 `UnifiedRuntimeDispatcher`）、`GET /api/alerts/deliveries`、`GET /api/scorecards/{direction-v1,direction-v2,plan-v2}`。
9. **动态运行状态**：刷新保持选中审查器不丢失；上游延迟超阈值自动触发 A29 熔断横幅（`美股源延迟，已自动阻断 L2 正式提醒`）写 `DATA_BLOCKED`；离线态保留本地已结算机会与记分卡浏览。
10. **异常与边界状态**：零正式机会展示冷静观望空态并引导查看 `Near` 或复盘记分卡；不支持实时分钟扫盘的周期在提醒创建器直接禁用说明；通知未配置/失败如实标 `仅站内记录` 或错误码，永不伪造送达；`N<10` 屏蔽胜率。
11. **跨页深链协议**：1-Click 主 CTA → `/stock/:symbol?tf={tf}&ts={closed_bar_ts}&snapshot_id={sid}&opportunity_id={oid}&overlay=plan`；查看策略 → `/strategy?tab=knowledge&snapshot_id={sid}`；转入账本 → `/portfolio?sub=overview&book={local_paper|manual_imported}&plan_id={pid}`。
12. **快捷键映射**：全局键 + `/` 聚焦筛选（绝不占 `F`）、`J/K` 切行同步审查器、`Enter` 聚焦审查器、`O` 1-Click 跳 WS03、`P` 确认计划、`V` 切看板/列表、`]` 折右审查器。
13. **验收标准**：`test_ws04_ws05_ir_parity.py` 断言回测与机会中心命中集合 `Jaccard == 1.0`；`test_a09_alert_idempotency.py` 断言重放 100 次 0 重复提醒、`RESEARCH_DRAFT` 写 `FORMAL` 返 403；`test_near_proximity_determinism.py` 与 `test_retirement_opportunity_cascade.py` 全绿；`test_scorecard_cohorts_and_non_overlap.py` 断言 `v1`/`v2` 与 `FORMAL`/`OBSERVE` 零混算；顶部严格 `<= 2` 层横条。

---

### 5.3 工作区 06：投资组合、风险与交易复盘（Portfolio & Review，路由 `/portfolio`，别名 `/trading`）

1. **页面定位**：账本硬隔离的组合风控、研究配置与盘后复盘中枢，回答「当前承担了什么风险？判断、计划与成交哪里出现偏差？」。底层收口至唯一 **6 表不可变 SQLite 复式账本**（`accounts`、`ledger_orders`、`ledger_fills`、`ledger_cash_events`、`position_lots`、`equity_snapshots`），物理删除 `POST /api/signals/confirm-order`，数据库级锁死 `accounts.live_execution_locked_off = 1`。
2. **核心用户任务**：(a) 在 4 类物理隔离账本间无串台切换审视多币种现金、权益与 TWR；(b) 核查持仓集中度、相关性与三态策略归因（含独立 `"未归因"` 行）；(c) 用 4 法研究配置工作室测算目标权重与 `execution_model.py` 换手费用；(d) 通过 4 步向导导入 CSV/手工成交与公司行动（`DEPOSIT/WITHDRAW/DIVIDEND/SPLIT`）；(e) 在 Sub-view B 完成盈亏日历、只读冻结判断 vs 盘后笔记、3 表假设验真与策略死亡复盘。
3. **信息架构（4 账本物理隔离 + 2 大子视图）**：
   - **顶层四账本互斥隔离栏（全页最高优先级，严禁任何跨 `book_type` 资产求和）**：
     1. **`本地模拟盘 (local_paper)`**：虚拟资金，支持模拟下单草稿、模拟急停与策略演练；
     2. **`影子验证账本 (shadow_virtual)`**：只读呈现 Stage 11 严格前向证明（仅统计 `execution_origin = 'FORWARD'`，禁止手工点击或 `BACKFILL`/`REPLAY` 污染）；
     3. **`手工/CSV 账本 (manual_imported)`**：个人真实历史流水导入与对账；
     4. **`只读券商快照 (broker_readonly)`**：IBKR / Longbridge 只读持仓与现金同步。
     右侧常驻不可伪造锁标 **`实盘关闭 LOCKED`** + 基准币种切换 + `[导入 CSV/手工/公司行动]` + `[隐私遮罩 ⌘⇧P]`。
   - **Sub-view A（投资组合与风险 · 默认）**：A1 权益/多币种现金/TWR 基准与 `UNVALUED` 诚实标记；A2 持仓明细与三态策略归因（`ATTRIBUTED_STRICT` / `ATTRIBUTED_DEVIATED` / `UNATTRIBUTED` SQL `NULL` 独立列示 `"未归因"`）；A3 行业/主题/币种集中度与相关性矩阵；A4 4 法研究配置工作室（`equal_weight` / `risk_parity` / `vol_target` / `constrained_risk_budget`，统一走 `skfolio 1.15.10` 单一门面 `portfolio_optimizer.py`，强制显式 `INFEASIBLE` 冲突诊断与 `execution_model.py` 换手费用，修复 `RC-06` 保证 `consistency.same == true`）。
   - **Sub-view B（交易复盘与假设账本）**：B1 盈亏日历热图（点击日期筛选下方回合）；B2 交易回合日志与右常驻复盘审查器（费用/滑点/MAE/MFE + 上层只读 🔒 `frozen_judgment_snapshot` vs 下层可编辑 ✎ `SavedJournalNote` + 1-Click 跳回入场 K 线）；B3 统一 3 表 `investment_hypotheses` 假设账本；B4 策略死亡 vs 人为偏离归因复盘（`ATTRIBUTED_DEVIATED` 与 `UNATTRIBUTED` 硬隔离出策略死亡评估）。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `184px` @ `>=1440px`，`56px` @ `<=1280px`）：

| 视口 | Sub-view A 布局 | Sub-view B 布局 | 4 步 CSV/公司行动导入向导 |
| :--- | :--- | :--- | :--- |
| **`1536×960`** | 4 列财务卡；行 2 `64%/36%`；行 4 `46%/54%` | 左 `58%`（日历+日志）+ 右常驻审查器 `42%` | `860px` 居中玻璃模态工作流 |
| **`1440×900`** | 4 列财务卡；行 2 `62%/38%`；行 4 `44%/56%` | 左 `56%` + 右常驻审查器 `44%` | `820px` 模态 |
| **`1280×800`** | 4 列紧凑卡；行 2 `60%/40%`；行 4 上下全宽堆叠 | 左 `55%` + 右审查器 `45%`（单月日历） | `760px` 模态 + 预览表横滚 |
| **`1024×768`** | 2×2 财务卡；图表/持仓/相关性/配置全宽纵向 | 左主区 `100%` + 点击滑出 `460px` 右玻璃抽屉 | `92vw` 抽屉式向导 |
| **`390×844`** | 单列卡片流（四账本下拉切换）；配置工作室只读摘要 | 月度紧凑盈亏 + 回合卡片（支持手机补写笔记 `>=44px`） | 仅开单笔手工录入；批量 CSV 提示桌面端 |

5. **高保真线框与视觉层级**：

```text
+------+-------------------------------------------------------------------------------------------------+
| 184  | 投资组合与复盘    [Sub-view A: 投资组合与风险 (当前)] | [Sub-view B: 交易复盘与假设账本]                 |
| /56  +-------------------------------------------------------------------------------------------------+
|      | 四账本隔离:(●本地模拟盘)(○影子验证[只读])(○手工/CSV▼)(○券商只读)  [实盘关闭 LOCKED][USD▼][+导入][⌘⇧P]  |
|      +-------------------------------------------------------------------------------------------------+
|      | 隔离提示条: 当前为「本地模拟盘 (local_paper)」· 虚拟资金与手工/影子/券商账本物理隔离，绝不混算      |
|      | [总权益 $124,850 (完整✓)] [多币种现金 USD 32.4k/HKD 85k] [TWR +14.2% vs SPY] [最大回撤 -6.4%]       |
|      +--------------------------------------------------------+----------------------------------------+
|      | 净值对比基准 + 水下回撤双图 (LWC v5) (64%)              | 集中度与三态策略归因 (36%)              |
|      |  基准:[SPY|HSI|000300|BTC]  [累计TWR] [水下回撤]        |  • 半导体主题 32% · 美股 78%           |
|      |                                                        |  • 回踩收复 v2.3 (严格遵循): +$6,420   |
|      |                                                        |  • 偏离计划成交 (单列隔离): -$410       |
|      |                                                        |  • 未归因 (SQL NULL 独立行): -$610      |
|      +--------------------------------------------------------+----------------------------------------+
|      | 持仓明细表 (100% 宽 · 含市价来源/时效/UNVALUED 标/A股 T+1 锁/归因状态)                            |
|      +-------------------------------------------+-----------------------------------------------------+
|      | 资产相关性矩阵 (60d/120d已收盘) (46%)      | 4 法研究配置工作室 (skfolio · execution_model) (54%)|
|      |                                           | [等权|风险平价|波动目标|约束风险预算] + 冲突不可行诊断 |
+------+-------------------------------------------+-----------------------------------------------------+
```

6. **核心交互与防串台机制**：切换 `book_type` 强制 `AbortController` 取消在途请求防串台；CSV 4 步向导（选账本 → 映射与行级预检含幂等去重 → 对账差异 Diff 预览含卖空超持仓检查 → 原子落库）；Sub-view B 编辑 `SavedJournalNote` 绝不改变上层 `frozen_judgment_hash`，点击 `next_rule_to_test` 可直达 WS04 Step 1；`⌘⇧P` 一键遮蔽全部绝对金额为 `••••` 而保留百分比、R 倍数与 MAE/MFE。
7. **精确真实数据字段清单**：统一 6 表契约（`accounts.live_execution_locked_off = 1`、`ledger_orders.execution_origin`、`ledger_fills.attribution_status` / `external_fill_id`、`ledger_cash_events.amount_signed`、`position_lots.split_factor_applied` / `sellable_after_date`、`equity_snapshots.equity_complete` / `unvalued_positions_json`）；`PortfolioAllocationResponse`（含 `status: "FEASIBLE"|"INFEASIBLE"`, `conflicting_constraints[]`, `turnover_cost_bps`, `consistency.same`）；`InvestmentHypothesisV2`（与 `08_ai_investment_research_system.md` §6.1 100% 同构）。
8. **后端引擎与 API 映射**：`GET /api/portfolio/overview?book_type=...&account_id=...`、`POST /api/portfolio/import/{preview,commit}`、`POST /api/portfolio/allocate`（调 `quant_core/portfolio_optimizer.py` + `execution_model.py`）、`GET/POST/PUT /api/journal/rounds`、`GET/POST /api/hypotheses`、`GET /api/portfolio/mortality-attribution`。
9. **动态运行状态**：切账本局部骨架零闪白；券商只读同步失败保留上次快照并明示 `快照已陈旧 X 小时`；`equity_complete === false` 显式标 `已估值权益（不含 X 个未估值持仓）` 并列出 `unvalued_positions` 绝不归零。
10. **异常与边界状态**：空手工账本提供下载 CSV 模板与单笔录入引导；优化器约束冲突严禁静默放松，返回显式 `INFEASIBLE` 冲突式与松弛建议；组合资产 `< 2` 只显示清晰空态；事后补写笔记永远不能将 `UNATTRIBUTED` 篡改为 `ATTRIBUTED_STRICT`。
11. **跨页深链协议**：回合检查器 → `/stock/:symbol?tf={tf}&ts={entry_ts}&exit_ts={exit_ts}&trade_id={tid}&judgment_hash={hash}&mode=review`；`next_rule_to_test` → `/strategy?tab=workbench&step=1&seed_idea=...`；策略死亡复盘 → `/strategy?tab=knowledge&sub=mortality&snapshot_id={sid}`。
12. **快捷键映射**：全局键 + `1`/`2` 切 Sub-view A/B、`⌘I` 打开导入向导、`J/K` 切回合日志、`E` 聚焦盘后笔记、`⌘S` 保存笔记、`⌘⇧P` 隐私金额遮罩。
13. **验收标准**：`test_unified_ledger_invariants.py` 与 `test_unattributed_isolation.py` 全绿（跨 `book_type` 聚合返 400，`SHADOW_VIRTUAL` 仅计 `FORWARD`，`UNATTRIBUTED`/`DEVIATED` 0 影响策略死亡指标）；`RC-06` `consistency.same == true`；`verify_ledger_independent.py v2` 进 CI 强制门禁；编辑笔记 0 变更 `frozen_judgment_hash`；全页零实盘下单按钮。

---

### 5.4 系统设置：紧凑型工具枢纽（System Settings，路由 `/settings`，快捷键 `⌘,`）

1. **页面定位**：安静、本地优先的个人桌面配置与自检枢纽，回答「数据源、本地数据安全、AI 隐私、只读券商、工作区偏好与可选 VPS 当前是否健康可控？」。
2. **核心用户任务**：(a) 监控 5 核心免费数据源状态、额度熔断与分市场降级顺序；(b) 执行带 5 项数学守恒检查的 A34 本地备份与沙箱恢复演练；(c) 配置 Gemini / OpenAI-Compat / Local Ollama（`127.0.0.1:11434`）与核查隐私出境脱敏载荷；(d) 管理只读券商凭证与核验实盘硬锁；(e) 配置主题/密度/涨跌色/快捷键与可选 2c/2.5GB VPS 节点。
3. **信息架构（左紧凑导航 `208px` + 右单聚焦区 `max-w-[920px]`，顶部 `40px` 单行健康摘要条）**：
   - **§1 数据源与免费额度（`?section=sources` · 默认）**：**100% 对齐 Agent 03 实测 5 源 US-First 栈**（美股 `Alpaca Free Basic [REST end<=now-16m] → yfinance`；基本面 `SEC EDGAR`；宏观波动 `US Treasury + CBOE CDN`；加密 `data.binance.vision [16位µs+.CHECKSUM] + Coinbase Public` [规避 Binance REST 451]；可选核验 `Massive Basic`；延后扩展包 `BaoStock / 腾讯本地 [A股×100守卫] / FRED [ai_training_allowed=0]`；**永久移出 Stooq 自动通道**）；70% 预警 / 85% 降载 / 100% 熔断止费条 + AES-256-GCM / `safeStorage` 只写密钥槽。
   - **§2 独立本地数据管理中心与 A34 沙箱恢复演练（`?section=storage` · 一等公民数据治理面，亦可通过 `⌘K → 数据管理` 直达）**：按市场（US/HK/CN/Crypto）、单标与周期（`15m/1h/4h/1d`）拆解 SQLite WAL 与 `market_parquet/`（单标分区 `RAW` + 26 列 `BarIdentity v2`）体积；Parquet 分区完整性与 `exchange_calendars` 日历级缺口巡检（区分休市/停牌/源缺口）；一键增量补洞（`N=5` 重叠窗入 `--job-worker` 队列）；SEC XBRL PIT 缓存新鲜度与 `submissions` 同步状态；**不可变研究快照钉选（`parquet_snapshot_manifests.pinned = 1` 防清理破坏回测复现）**；`VACUUM` / `wal_checkpoint(TRUNCATE)` / Parquet 压缩与孤立 `.tmp` 清理；一键热备（`.sha256`）与 **A34 沙箱恢复演练**（`SHA-256 验签 → SQLite PRAGMA integrity_check → Schema 版本校验 → ledger_audit_standalone 5 项复式守恒检查`，脏账返回 `422 LEDGER_CONSERVATION_FAILED` 硬禁用热替换！）。
   - **§3 AI 模型路由与隐私出境守卫（`?section=ai`）**：`Local Ollama`（`OllamaLoopbackGuard` 锁 `127.0.0.1:11434`、`/api/tags` 指纹校验、绿色 `本地 Ollama · 零数据外发` 徽章）、`Gemini`、`OpenAI-Compatible`、`Anthropic`；任务级路由（支持全关 AI）；`PrivacyEgressScrubber` 永不出境黑名单 + 最近 10 次云端出境脱敏载荷审计抽屉 + Tier A 宏观合规提示（FRED 禁出境/禁训练）。
   - **§4 只读券商账户与安全边界（`?section=accounts`）**：不可变 `LIVE_LOCKED_OFF` 安全锁卡、IBKR / Longbridge 只读凭据（`safeStorage` 只写不回显）、`127.0.0.1` 环回鉴权与脱敏诊断包导出（A46）。
   - **§5 工作区预设与快捷键（`?section=preferences`）**：浅/深/跟随系统、CN/US 红绿涨跌、Compact `34px`/Comfortable `40px` 密度、基准币种、默认隐私遮罩、策略默认模式、成本模板、5 预设管理与 `keyboardRegistry.ts` 实时总表（**无 3D 评分选项**）。
   - **§6 可选 VPS 远程计算节点（`?section=worker`）**：未配置默认平静呈现 **`仅本机运行 (Local Only)`**（明示关机暂停本地扫描与提醒）；已配置展示 7 态真实心跳、单向冻结包队列、内存占用（`MemoryMax=1400M`）、HTTP 422 超配保护与外部通知真实回执。
4. **多视口像素/比例布局**（顶栏 `44px`；导航轨 `184px` @ `>=1440px`，`56px` @ `<=1280px`）：

| 视口 | 设置分区导航与主区布局 | 内容区表单网格 | 备份演练 / 隐私载荷审计抽屉 |
| :--- | :--- | :--- | :--- |
| **`1536×960`** | 左分类轨 `208px` + 右主区 `max-w-[920px]` | 供应商与额度卡片 2 列；表单单行对齐 | `520px` 右玻璃抽屉 |
| **`1440×900`** | 左分类轨 `200px` + 右主区 `max-w-[880px]` | 卡片 2 列 | `480px` 右玻璃抽屉 |
| **`1280×800`** | 左分类轨 `188px` + 右主区 `1fr` | 卡片 2 列 + 表格容器横滚 | `460px` 右玻璃抽屉 |
| **`1024×768`** | 顶部横向可滑分段导航替代左分类轨 | 1–2 列自适应 | `440px` 右玻璃抽屉 |
| **`390×844`** | 顶部下拉分区 + 单列卡片流 | 全部控件 `>=44px`；热替换恢复提示桌面端并需二次确认 | 全屏底部 Sheet |

5. **高保真线框与视觉层级**：

```text
+------+-------------------------------------------------------------------------------------------------+
| 184  | 系统设置  [仅本机运行] [核心源 5/5 在线] [AI: 本地 Ollama 零外发] [实盘: 硬锁关闭]     [导出脱敏诊断包] | 40px
| /56  +----------------------+--------------------------------------------------------------------------+
|      | 设置分区 (208px)      | 数据源与免费额度监控 (US-First 5 源核心栈 · 已移出 Stooq)  [全部重新探测] |
|      | ● 数据源与免费额度    | ┌─ 实时额度与熔断 (70%预警 / 85%降载 / 100%止费) ──────────────────────┐ |
|      | ○ 本地存储与A34演练   | │ Alpaca Basic [██░░░░░░░░] 14% (28/200分) · 在线 112ms (15m延迟红线)  │ |
|      | ○ AI路由与隐私守卫    | │ SEC EDGAR    [█░░░░░░░░░]  8% (<=6/s)    · 在线 184ms (Tier A 公共域)│ |
|      | ○ 只读账户与安全锁    | │ BinanceVision+Coinbase    · 在线 95ms (规避451 · 16位µs自适应)      │ |
|      | ○ 工作区预设与快捷键  | │ Treasury+CBOE CDN         · 在线 140ms (Tier A / VIX OHLC)          │ |
|      | ○ 可选VPS远程节点     | └─────────────────────────────────────────────────────────────────────┘ |
|      | ────────────────────  | 分市场降级顺序 (键盘 ↑↓ 调整 · 熔断回落本地 Parquet 缓存):              |
|      | DB: SQLite WAL 正常   |  US: Alpaca Free Basic → yfinance → 本地 Parquet 缓存                   |
|      | 上次备份: 昨日 (.sha) |  CN: BaoStock → yfinance (腾讯本地带 ×100 单位阻断守卫)                 |
|      | 实盘锁: OFF (DB锁死)  |  HK: yfinance → 腾讯本地 · Crypto: Binance Vision + Coinbase Public     |
+------+----------------------+--------------------------------------------------------------------------+
```

6. **核心交互与安全流**：凭据只写状态机（`Unconfigured → Inputting → Testing → SavedMasked → Revoked`，永不回显明文）；A34 演练流（`SelectBackup → SHA256+Integrity+Schema+5项账本守恒校验 → SandboxDiff → [FinishDrill | AtomicSwapWithRollback]`）；`?return_to=` 保存验证成功后弹出 `已生效 · [返回原工作区 ←]`。
7. **精确真实数据字段清单**：`ProviderProbeRow`（含 `status`, `throttle_level`, `cooldown_remaining_s`, `ai_training_allowed`, `venue_scope`）、`StorageBackupDrillResult`（含 `sha256_ok`, `integrity_ok`, `ledger_conservation_checks[5]`）、`AiRoutingConfig` & `EgressAuditPayload[10]`、`OptionalVpsHeartbeat`（7 态）。
8. **后端引擎与 API 映射**：`GET/PUT /api/settings/{sources,ai-routing,preferences,vps}`、`POST /api/settings/sources/probe`、`POST /api/settings/storage/{backup,restore-drill,restore-apply}`、`GET /api/settings/ai-egress-audit`、`POST /api/settings/diagnostics/export`。
9. **动态运行状态**：全离线态所有线上源标 `离线`，顶栏提示已无缝切本地 Parquet + Local Ollama；远程节点心跳超 3 周期自动告警 `心跳失联 · 回退仅本机运行`。
10. **异常与边界状态**：备份篡改或任一账本守恒失败返回 `422 LEDGER_CONSERVATION_FAILED` 硬禁热替换（原库零触碰）；本机未启动 Ollama 给出明确指引 `未检测到 127.0.0.1:11434 Ollama 服务`；访客态隐藏全部凭据/备份/路径，仅留脱敏健康摘要与主题切换。
11. **跨页深链协议**：支持 `/settings?section={sources|storage|ai|accounts|preferences|worker}&focus={id}&return_to={encoded}`。
12. **快捷键映射**：全局 `⌘,` 打开设置；左分区导航支持 `↑/↓`/`Home`/`End`（`role="tablist"`）；密码框显式 `aria-label`。
13. **验收标准**：主源 100% 熔断自动切备源；A34 演练拦截篡改 `.sha256` 及篡改现金 `0.05` 元/超卖夹具库；Ollama 零外网且 SSRF 拦截率 100%；云端出境审计 0 私密字段；无 VPS 显示 `仅本机运行`；全页密钥 0 明文回显。

---

## 6. 跨页面验收总门禁矩阵

所有页面在合入主干与更新 `docs/design/approved/` 基线（`reference_v3/`）前，必须同步满足以下 5 项自动化门禁：

| 验收门禁 | 自动化检查入口 | 通过标准 |
| :--- | :--- | :--- |
| **1. 安全与 OpenAPI 同步** | `python3 scripts/security_scan.py` & `scripts/check_openapi_sync.py` | 0 密钥/个人路径泄漏，0 OpenAPI 漂移 |
| **2. 统计与账本独立复算** | `scripts/verify_{indicators,backtest,ledger}_independent.py` + `verify_factor_causality.py` | 全部 4 项独立复算在 CI 离线夹具上 0 FAIL，跨语言指标误差 `< 1e-10` |
| **3. 静态类型、单测与零主观分** | `tsc --noEmit`、`vitest`、`keyboardRegistry.test.ts`、`check_no_subjective_score_in_engine.py` | 0 类型错、0 快捷键碰撞、0 处 `bg-white`/`--glacier-`、0 处主界面主观综合分 |
| **4. 布局合同与四视口无障碍** | Playwright 覆盖 `1536×960(864)` / `1440×900` / `1280×800` / `1024×768` / `390×844` × 深浅主题 | `scrollWidth <= innerWidth`；顶栏 `44px`；侧栏 `56/184px`；WS03 Center `>= 55%`；`@axe-core/playwright` `critical/serious == 0` |
| **5. 端到端闭环实测** | Playwright 4 条黄金 E2E 链路（见 `11_high_fidelity_design_and_prototype.md` §4） | 回放 0 未来数据、往返 `scrollTop` 误差 `<= 2px`、账本 0 串台、A34 守恒门禁生效 |
