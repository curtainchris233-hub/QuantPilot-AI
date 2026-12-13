# 09 · QuantPilot AI 2.0 桌面信息架构、路由映射与多窗口协同规范

> **文档编号**：`QP2-ARCH-09`（Deliverable 09）  
> **架构定位**：定义 QuantPilot AI 2.0 最终 **`6+1` 桌面导航体系**、无损路由别名与深链协议、5 大可保存工作区预设（`workspace-state.v2.json`）、以及 Electron 多窗口（上限 4 副窗）经 `BroadcastChannel('qp_terminal_sync_v2')` 的同源因果同步规范。  
> **裁决对齐**：100% 锁定 Round 2 对抗式交叉评审（Panel A 仲裁 1.1/1.2/4.2/4.3/4.4；Panel B 仲裁 8.2/8.4）全部结论，支撑 `docs/design/approved/pages.json` 与 `布局合同.md` 升级至 2.0 基准。

---

## 1. 从 1.x 网页后台到 2.0 桌面原生信息架构的演进

QuantPilot AI 1.x 脱胎于多页 Web 应用，存在四项显著的结构性割裂：
1. **顶层入口与主战场错位**：1.x 采用 `5+1` 侧栏导航，把用户日常停留时间最长的「个股/证券研究终端 (`/stock/[symbol]`)」隐藏在侧栏之外，每次返回看图都需经列表二次绕路。
2. **历史遗留路由与闪屏跳板页**：仓库残留 `app/trend/page.tsx`、`app/research/page.tsx`、`app/predictions/page.tsx` 三个客户端重定向跳板文件，导致白屏闪烁与 URL 参数丢失。
3. **多层嵌套页签与职责混杂**：1.x 的 `/signals` 混杂机会流、3 级嵌套预警规则、每日早报与策略竞技榜；`/trading` 上下拼接两套共 10 个子视图；`/strategy` 拆出 10 个互斥 `LabTab` 状态。
4. **桌面多窗口与工作区状态断层**：1.x `window-state.json` 仅保存主窗坐标，用户撕出的副图表窗口、分栏宽度、叠加指标与周期组合在重启后全部丢失，且主副窗之间缺乏十字光标与历史回放截断同步总线。

QuantPilot AI 2.0 基于 **`Electron 35 + Vite 6 + React 19 + TanStack Router` 纯桌面 SPA（`app://quantpilot.local`）**，确立统一的 **`6+1` 桌面信息架构**：全站共享单一 `44px` 顶部工具栏与 `56px / 184px` 两态左侧全局导航轨，每个工作区严格回答一个不可重叠的核心投研问题，并通过强类型深链和跨窗总线形成无损日常闭环。

---

## 2. 最终 `6+1` 桌面信息架构与日常工作流闭环

### 2.1 `6+1` 顶层导航与职责边界总表

| 序号 | 快捷键 (macOS / Win) | 导航中文名 | 2.0 规范路由 | 唯一核心命题 | 内部一级结构（严禁超过 2 层横向导航） |
| :-: | :---: | :--- | :--- | :--- | :--- |
| **01** | `⌘1` / `Ctrl+1` | **今日工作台** | `/` | 自上次打开以来，今天有哪些变化需要先处理？ | Delta 水位线控制条 + Zone A 隔夜宏观/市场条 + Zone B 待处置变化（P0 计划失效 / P1 新正式信号 / P2 自选结构变化）+ Zone C 风险/事件/假设到期与会话续接 + Zone D 折叠早报 |
| **02** | `⌘2` / `Ctrl+2` | **市场与自选** | `/market` | 市场中有哪些值得研究的机会？ | Left Universe/自选/9 主题/预设轨 + 5 视图模式（筛选表 / 多策略扫描 / 热力图与强弱 / 异动与突破 / 产业主题中枢）+ 单行筛选芯片 + 右侧快捷预览（一键送入终端队列） |
| **03** | `⌘3` / `Ctrl+3` | **证券研究** | `/stock/:symbol`<br>*(点侧栏跳上次活跃标的，默认 `NVDA`)* | **日常核心主屏**：为什么关注这只标的、依据与风险在哪里？ | 全视口 `3-Pane + Bottom Dock`：Left 自选/队列快切 + Center 主图舞台（`>=55%` 宽度，`QuantChartEngine LWC v5`，支持 `1d+4h` 双联与回放）+ Right 4 维研究副屏（策略与环境 / 财务与估值 / AI 证据 / 计划与假设）+ Bottom 4 维数据船坞 |
| **04** | `⌘4` / `Ctrl+4` | **策略实验室** | `/strategy` | 哪条规则经得起样本外与成本检验，值得继续用？ | 普通/专业双模式共享唯一 `StrategySpec v2` + 顶部 8 步研究轨 + 3 大工作视图（规则与验证工作台 / 专业研究矩阵 / 研究知识库与死亡日志） |
| **05** | `⌘5` / `Ctrl+5` | **交易机会** | `/opportunities` | 哪些标的刚出现、接近或失效了可核验的交易条件？ | 最多 2 层顶栏 + 3 主视图（5 阶+2 终态机会生命周期板 [看板/高密度表] / 版本锁定与 A09 去重提醒管理器 / 双轨方向与计划预测记分卡） |
| **06** | `⌘6` / `Ctrl+6` | **投资组合与复盘** | `/portfolio` | 当前承担了什么风险？判断、计划与成交哪里出现偏差？ | 顶部 4 账本物理隔离切换器（`local_paper` / `shadow_virtual` / `manual_imported` / `broker_readonly`）+ 2 大子视图（Sub-view A 投资组合、风险与 4 法配置 / Sub-view B 交易复盘、不可变原始判断与 3 表假设账本） |
| **`+1`** | `⌘,` / `Ctrl+,` | **系统设置** | `/settings` | 数据源、本地备份、AI 隐私、只读券商与可选 VPS 是否健康可控？ | 底部固定入口 + 常驻不可伪造 `模拟模式 · 实盘关闭` 锁标；左 6 区紧凑工具导航（数据源与额度 / 本地存储与 A34 恢复演练 / AI 路由与隐私守卫 / 只读券商与实盘硬锁 / 工作区预设与快捷键 / 可选 VPS 节点诚实状态） |

### 2.2 六大工作区日常投研闭环流转图

```mermaid
flowchart LR
    WS01["01 今日工作台\n/ (⌘1)\nDelta 增量分诊"]
    WS02["02 市场与自选\n/market (⌘2)\n9 主题与多策略发现"]
    WS03["03 证券研究终端\n/stock/:symbol (⌘3)\n核心主屏 · 图表/回放/计划"]
    WS04["04 策略实验室\n/strategy (⌘4)\n8 步验证与死亡日志"]
    WS05["05 交易机会\n/opportunities (⌘5)\n5 阶生命周期与记分卡"]
    WS06["06 投资组合与复盘\n/portfolio (⌘6)\n4 账本隔离与假设复盘"]
    SET["+1 系统设置\n/settings (⌘,)\n源/备份/Ollama/VPS"]

    WS01 -->|"P0 计划失效 / P1 新信号\n1-Click 直达精确面板"| WS03
    WS01 -->|"板块/主题异动"| WS02
    WS02 -->|"送入终端队列 (N)\n保留筛选与 scrollTop"| WS03
    WS03 -->|"← 无损返回原列表位"| WS02
    WS03 -->|"策略规则溯源 / 调优"| WS04
    WS04 -->|"不可变 StrategySnapshot\n版本锁订阅条件提醒"| WS05
    WS05 -->|"1-Click 核验精确触发柱\n叠加 Entry/SL/TP"| WS03
    WS05 -->|"确认冻结计划\n发往模拟盘 / 记手工单"| WS06
    WS06 -->|"1-Click 跳回入场 K 线\n对照只读原始判断"| WS03
    WS06 -->|"复盘启发 next_rule\n登记新 Idea / 死亡溯源"| WS04
    WS06 -->|"到期假设与风控告警"| WS01
    SET -.->|"限流 / 离线 / AI 路由\n?return_to= 无损往返"| WS01
```

---

## 3. 无损路由别名、深链协议与跨页返回栈

### 3.1 零闪屏无损路由别名表（彻底删除旧跳板页）

物理删除 `frontend/src/app/{trend,research,predictions}/page.tsx` 三个旧版客户端跳转文件；全部历史书签与外部旧链接在 **TanStack Router 路由配置层**执行 `replace: true` 无损重定向，确保零白屏闪烁与 Query 参数 100% 映射：

| 历史旧路由 | 2.0 规范目标路由 | 强制 Query 参数映射规则 |
| :--- | :--- | :--- |
| `/screener` | `/market` | `market`、`universe`、`q`、`sort` 无损透传；废弃 `sort=composite_score` 自动降级为 `sort=rs_20d` |
| `/signals` | `/opportunities` | `tab=formal\|research\|risk` → `scope=...`；`tab=rules` → `view=alerts`；`tab=ledger` → `view=scorecard`；`tab=brief` → 重定向至 `/?expandBrief=1` |
| `/trading` | `/portfolio` | `tab=journal` → `sub=review`；`tab=portfolio_risk` → `sub=overview&panel=risk`；`tab=accounts` → `sub=overview&modal=accounts`；默认保留 `book=local_paper` |
| `/trend` | `/stock/:symbol?...` | 读取 `?symbol=` 或上次活跃标的（默认 `NVDA`）→ `/stock/:symbol?tf=1h&overlay=po3,sr&bottomTab=mtf` |
| `/research` & `/research/:symbol` | `/stock/:symbol?...` | 落位 `/stock/:symbol?rightTab=ai&preset=long_term`（保留原有 `tab=financials` → `rightTab=financials`） |
| `/predictions` | `/stock/:symbol?...` | 携带或恢复活跃标的落位 `/stock/:symbol?rightTab=plan&sub=scorecard`（如附 `scope=all` 则可一键切换至 `/opportunities?view=scorecard`） |
| `/settings?tab=...` | `/settings?section=...` | `tab=integrations\|data` → `section=sources`；`tab=account` → `section=accounts`；`tab=appearance` → `section=preferences` |

### 3.2 八条主干跨工作区深链契约

全站所有跨工作区跳转必须使用显式、可刷新、可书签化的标准 URL Query 参数，禁止仅靠内存临时态传参：

| # | 跳转链路 | 标准深链 URL 模板 | 目标工作区强制响应行为 |
| :-: | :--- | :--- | :--- |
| 1 | WS01 计划失效 → WS03 | `/stock/:symbol?preset=short_term&rightTab=plan&plan_id={pid}&highlight_plan=1` | 展开右侧 Tab 4「交易计划与假设」，高亮目标计划并在主图渲染 Entry/SL/TP 线 |
| 2 | WS01 新信号 → WS03 | `/stock/:symbol?preset=strategy_dev&tf={tf}&rightTab=strategy&snapshot_id={sid}&focus_bar={bar_utc}` | 切换至对应周期并定位高亮 `focus_bar`，右栏 Tab 1 展开该策略逐条规则明细 |
| 3 | WS02 主题/队列 → WS03 | `/stock/:firstSymbol?queue=active&from=market` | 左栏切至「市场筛选队列 (N)」模式，顶部渲染 `← 返回市场发现` 无损面包屑 |
| 4 | WS04 策略版本 → WS05 | `/opportunities?snapshot_id={sid}&lifecycle=ALL&from=strategy` | 按该不可变策略快照过滤机会，未订阅时预填「创建版本锁定提醒」抽屉 |
| 5 | WS04 策略版本 → WS06 | `/portfolio?sub=overview&book=local_paper&deploy_snapshot_id={sid}` | 强制锁定 `book=local_paper` 打开模拟策略部署确认抽屉，绝不触碰手工/只读账本 |
| 6 | WS05 触发机会 → WS03 | `/stock/:symbol?tf={tf}&ts={closed_bar_utc}&snapshot_id={sid}&opportunity_id={oid}&overlay=plan` | 主图精确定位高亮触发收盘 K 线、自动叠加冻结计划线，右栏打开机会证据核验 |
| 7 | WS06 交易复盘 → WS03 | `/stock/:symbol?tf={tf}&ts={entry_bar_utc}&exit_ts={exit_bar_utc}&trade_id={tid}&judgment_hash={hash}&mode=review` | 激活历史复盘视图，在主图绘出实际出入场点与 MAE/MFE 带，侧栏只读展示冻结原始判断 |
| 8 | 任意工作区异常 → Settings | `/settings?section={sources\|storage\|ai\|accounts\|preferences\|worker}&focus={item}&return_to={encoded}` | 自动聚焦目标配置卡片，保存并探测成功后提供一键 `返回原工作区 ←` |

### 3.3 往返上下文零丢失协议（`sessionStorage` 状态恢复）

- **WS02 市场发现无损恢复**：任何筛选、排序、视图切换或虚拟表格滚动（节流 `150ms`）均同步写入 `sessionStorage("qp.market.state.v2")`（含 `viewMode`、`universeRef`、`filterChips`、`selectedStrategyIds`、`columnPreset`、`sortBy/sortDir`、`selectedSymbol`、`virtualScrollTop`）及结果快照 `sessionStorage("qp.market.scanCache.v2")`（TTL 5 分钟）。从 WS03 点返回或浏览器后退回 `/market` 时，零重扫瞬间恢复全部筛选与滚动像素（误差 `<= 2px`）。
- **队列连续翻图**：点击「将当前 N 只送入终端队列」写入 `sessionStorage("qp.terminal.activeQueue")`，在 WS03 左栏直接以 `J`/`K` 连续看图，不破坏 WS02 原筛选态。
- **切标状态保留与串标防护**：在 WS03 内通过标签条（`⌥[` / `⌥]`）或左栏切标时，保持当前工作区预设、面板宽/高、指标叠加与左右 Dock 激活页签；强制校验 `useResolvedStockSymbol` 并清空上一标的专属的 `plan_id` / `replay_cutoff_utc`，杜绝跨标数据污染。

---

## 4. 五大可保存工作区预设与 `workspace-state.v2.json` 持久化契约

### 4.1 五大内置工作区预设规范（WS03 核心预设 + 自定义扩展）

用户可通过顶部预设选择器、`⌘K` 命令面板或 `⌘⇧1–5` 在 5 套内置桌面预设间 1 键切换，并支持将当前手动微调后的分栏几何、叠加层与默认周期另存为自定义预设（支持重命名、复制、恢复默认）：

| 预设 ID | 预设中文名 | Left Pane（自选/队列） | 主图默认周期、分屏与叠加层 | Right Dock 宽与默认页签 | Bottom Dock 高与默认页签 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `daily_watch` | **日常看盘** *(默认)* | `232px`（我的自选） | `1d` 单图 + `EMA20/50` + `PO3` | `340px` · Tab 1 `策略与环境` | `184px` · Tab 1 `多周期矩阵` |
| `us_short_term` | **美股短线** | `216px`（自选 / 异动） | `4h + 15m` 联动双图 + `AVWAP` + `VP(柱内估算)` + `计划线` | `332px` · Tab 4 `交易计划与假设` | `184px` · Tab 2 `指标与量价` |
| `semi_industry` | **半导体产业** | `240px`（锁定半导体/AI 主题组） | `1d` 单图 + 相对基准 RS 对比 | `360px` · Tab 2 `财务与估值` | `172px` · Tab 4 `事件与资讯` |
| `long_term_research` | **长线投研** | 折叠 `0px`（释放画布） | `1w` 或 `1d` 长区间 (`3y–5y`) | `384px` · Tab 3 `AI 证据研究` | `184px` · Tab 4 `事件与资讯` |
| `strategy_dev` | **策略开发** | `216px`（市场扫描队列） | `1d` 单图 + 策略历史标记 + 回放条就绪 | `348px` · Tab 1 `策略与环境` | `196px` · Tab 3 `历史信号与成交` |

### 4.2 `workspace-state.v2.json` 原子持久化协议

主窗口、最多 4 个撕出副图表窗口、当前预设与 UI 偏好统一由 Electron 主进程在窗口 `move`/`resize`（防抖 `300ms`）、预设切换及 `before-quit` 时通过 **`tmp + os.fsync + os.replace`** 原子写入 `<user_data_dir>/state/workspace-state.v2.json`，并将命名预设同步落入本地 SQLite WAL 的 `workspace_layouts` 表；v2.0 首次启动自动无损读取旧 `window-state.json` 升级迁移：

```json
{
  "schema_version": 2,
  "active_preset_id": "daily_watch",
  "saved_at_utc": "2026-12-13T04:00:00Z",
  "primary_window": {
    "bounds": { "x": 120, "y": 64, "width": 1440, "height": 900 },
    "is_maximized": false,
    "is_full_screen": false,
    "display_id": 1,
    "route": "/stock/NVDA?tf=1d&preset=daily_watch",
    "global_nav_expanded": false,
    "open_symbol_tabs": ["NVDA", "AVGO", "MU", "0700.HK"]
  },
  "detached_windows": [
    {
      "window_key": "detached_1",
      "symbol": "NVDA",
      "interval": "4h",
      "link_group_id": "A",
      "replay_lock_bound": true,
      "always_on_top": false,
      "bounds": { "x": 1600, "y": 80, "width": 1180, "height": 760 },
      "display_id": 2,
      "overlays": ["ema20", "ema50", "po3", "volume"]
    }
  ],
  "ui_preferences": {
    "theme": "light",
    "density": "compact",
    "market_colors": "us",
    "privacy_mask": false,
    "default_currency": "USD",
    "panel_splits": {
      "ws03_left_px": 220,
      "ws03_right_px": 324,
      "ws03_bottom_px": 172,
      "ws02_left_px": 210,
      "ws02_preview_open": true
    }
  },
  "custom_presets": [
    {
      "preset_id": "custom_optical_swing",
      "name_zh": "光通信波段跟踪",
      "base_preset_id": "us_short_term",
      "left_px": 224,
      "right_px": 340,
      "bottom_px": 168,
      "right_tab": "strategy",
      "bottom_tab": "mtf",
      "default_tf": "4h",
      "split_mode": "1d+4h",
      "overlays": ["ema20", "ema50", "po3", "avwap"]
    }
  ]
}
```

---

## 5. Electron 多窗口拓扑与 `BroadcastChannel` 跨窗因果同步

### 5.1 “单屏内联双联为主、多屏撕出副窗为辅”拓扑策略

为同时兼顾单屏 MacBook 便携复盘与多屏桌面专业盯盘、并严控多 Chromium 渲染进程内存上限，架构确立三条硬规则：

1. **主窗内联分屏（Phase 1–2 主推）**：WS03 主图舞台仅提供 **`单图`** 与 **`联动双联（1d + 4h` / `4h + 1h）`** 两种内联布局。Phase 1–2 砍掉主窗内四联图（在 `<=1440×900` 保留侧栏时四联图每格会退化为不可读邮票），仅在按 `F` 进入焦点全屏或副屏扩展时承担多图并发。
2. **独立撕出副图表窗口（上限硬缩至 4）**：复用已加固的 `desktop/main/index.ts` 多窗口基础设施，将 `MAX_SECONDARY_CHART_WINDOWS` 由 `6` 收窄为 **`4`**（控制副窗额外 RAM 上限 `<= +320 MB`）。
   - 副窗口隐藏全局侧栏，仅保留 **`36px` 极简顶条**（标的选择、周期、联动组 `A/B/无`、十字线与回放同步锁开关、窗口置顶），将 **95%+** 视口面积归还 K 线画布；
   - 副窗口强制配置 `webPreferences.backgroundThrottling = false`，确保副屏实时行情与跨窗联动保持 60fps 零降帧；
   - 冷启动时先展示主窗口，副窗口按 **`150ms` 错峰渐进恢复**（并提供「按需手动恢复副窗」选项）；遇外接显示器拔出或分辨率变化，对主窗及全部副窗执行 `recoverVisibleWindowBounds()` 安全钳位回主屏可见区域，杜绝屏外幽灵窗。

### 5.2 同源零阻塞跨窗总线：`BroadcastChannel('qp_terminal_sync_v2')`

迁移至 Vite 6 SPA 后，主窗口与全部撕出副窗口 100% 同源于 **`app://quantpilot.local`**，直接通过浏览器原生 `BroadcastChannel('qp_terminal_sync_v2')` 实现**零主进程 IPC 序列化中转、`< 1ms` 跨窗实时通信**（高频鼠标移动统一经 `requestAnimationFrame` 合并节流至 60fps）：

```mermaid
sequenceDiagram
    participant MainWin as 主窗口 (WS03 · 1h)
    participant Bus as BroadcastChannel("qp_terminal_sync_v2")
    participant SubWin1 as 撕出副窗 1 (1d · Link A)
    participant SubWin2 as 撕出副窗 2 (4h · Link A)

    MainWin->>Bus: CROSSHAIR_SYNC { symbol:"NVDA", availableAtUtc:"2026-12-09T16:30:00Z" }
    Bus-->>SubWin1: 接收并二分查找 available_at_utc <= 2026-12-09T16:30:00Z
    Note right of SubWin1: 高亮 2026-12-08 已收盘日线 (绝不偷看 12-09 未收盘日线)
    Bus-->>SubWin2: 接收并高亮 2026-12-09 RTH_AM_4H 已收盘柱

    MainWin->>Bus: REPLAY_LOCK_SYNC { active:true, replayCutoffUtc:"2026-11-18T21:00:00Z" }
    Bus-->>SubWin1: 强制截断 K 线 <= cutoff + 丢弃 SSE + 亮出 3px 琥珀锁边
    Bus-->>SubWin2: 强制截断 K 线 <= cutoff + 丢弃 SSE + 亮出 3px 琥珀锁边
```

| 事件类型 (`type`) | 载荷契约 | 接收窗口强制语义 |
| :--- | :--- | :--- |
| **`CROSSHAIR_SYNC`** | `{ sourceWinId, symbol, availableAtUtc, price? }` | 严禁按 `YYYY-MM-DD` 字符串匹配！接收窗在自身 `TimedBar[]` 上执行二分查找 `barAtTime(rows, min(availableAtUtc, replayCutoffUtc))`，精确对齐该时刻**已完成收盘**的最近一根 K 线；A 股 `1h` 对应更高周期直接映至 `1d` |
| **`SYMBOL_LINK`** | `{ sourceWinId, linkGroupId: "A"|"B", symbol }` | 同一 `linkGroupId` 下的所有窗口同步切换标的（遵循 `useResolvedStockSymbol` 防串标规则） |
| **`REPLAY_LOCK_SYNC`** | `{ sourceWinId, active, replayCutoffUtc, symbolScope }` | **全局最高优先级安全事件**：主窗进入历史回放时，绑定同一标的或开启全局回放锁的副窗**必须同步截断全部 K 线/指标/标记至 `available_at_utc <= replayCutoffUtc`、暂停 SSE 推送并点亮 3px 琥珀色回放锁顶边** |
| **`THEME_AND_PREFS_SYNC`** | `{ theme, density, marketColors, privacyMask }` | 深浅主题、紧凑/舒适密度、CN/US 红绿习惯与 `⌘⇧P` 隐私金额脱敏在全部窗口 1 帧内同步 |

---

## 6. 全局上下文状态、权限域与离线状态机

### 6.1 桌面运行态与离线状态机（顶栏常驻诚实胶囊）

顶栏（`44px`）与状态胶囊明确呈现四类正交运行上下文，绝不模糊边界：

1. **连接与数据新鲜度 4 态**：
   - `ONLINE_LIVE`：网络连通，报价在市场 SLA 时效内（仍按 US / HK / CN / Crypto 分市场独立标注交易中/休市/延迟 15m，严禁拿单市场状态代表全页）。
   - `ONLINE_DEGRADED`：上游部分源限流/超时，展示精确故障码与上次成功 `fetched_at_utc`。
   - `OFFLINE_CACHED`：无外网连通，自动消费本地 Parquet 不可变快照与 SQLite WAL，顶栏常驻琥珀胶囊 **`离线模式 · 本地快照 YYYY-MM-DD HH:mm UTC`**；看图、指标、回测、WFO、假设账本与 Local Ollama 100% 离线可用。
   - `OFFLINE_NO_DATA`：离线且本地无该标的快照，清晰给出「导入本地 CSV/Parquet」或「联网后拉取」入口。
2. **四账本与实盘硬锁隔离域**：
   - 底部侧栏与 WS06 顶栏常驻不可消除锁标 **`模拟模式 · 实盘关闭`**（数据库层 `accounts.live_execution_locked_off = 1` 硬约束）。
   - `local_paper`、`shadow_virtual`、`manual_imported`、`broker_readonly` 四类 `book_type` 在路由、Query Key 与 UI 汇总层物理隔离，禁止跨账本求和。
3. **可选 2c/2.5GB VPS 远程节点状态**：
   - 未配置时默认 `UNCONFIGURED`（主工作区零远程噪音，Settings 诚实显示 **`仅本机运行 (Local Only)`**）；
   - 配置后严格展示 7 态真实心跳（`ONLINE_IDLE` / `ONLINE_BUSY` / `DEGRADED_MEMORY_PRESSURE` / `STALE_HEARTBEAT` / `OFFLINE_UNREACHABLE` / `AUTH_EXPIRED`），零双向 SQLite 同步，超配任务硬返 `HTTP 422`。

---

## 7. `⌘K` 全局命令面板索引与架构验收门禁

### 7.1 `⌘K` 全局命令面板统一对象索引

全局任意位置按下 `⌘K` / `Ctrl+K` 呼出宽度 `560px`、`top: 14vh` 的命令面板（支持代码、中文名、拼音首字母与 `>` 动作前缀检索，全键盘 `↑/↓/Enter/Esc` 闭环）：

| 索引分组 | 支持检索与一键动作 |
| :--- | :--- |
| **证券标的** | 全市场本地证券主表 + 我的自选（`Enter` 在当前标窗打开，`Shift+Enter` 新标签打开，`Alt+Enter` 撕出新副图表窗口） |
| **6+1 工作区导航** | 快速直达 6 大工作区与系统设置各二级分区（如 `>set ai` 直达 `/settings?section=ai`） |
| **9 大产业主题透镜** | 输入 `光通信` / `HBM` / `核电` 等直达 `/market?view=themes&theme={slug}`（带 `发现入口` 徽标） |
| **5 大 + 自定义工作区预设** | 输入 `>preset` 瞬切 `日常看盘 / 美股短线 / 半导体产业 / 长线投研 / 策略开发` |
| **策略版本与计划** | 按策略名称/版本号直达 WS04 对应 `StrategySnapshot` 或 WS05 活跃机会 |
| **高频终端命令 (`>`)** | `>replay` 切换历史回放、`>us` / `>cn` 切换涨跌习惯、`>dark` / `>light` 切主题、`>privacy` 切换 `⌘⇧P` 金额脱敏、`>backup` 进入 A34 备份演练 |

### 7.2 信息架构与多窗口强制验收门禁

1. **路由别名零闪屏回归（Playwright E2E）**：访问 `/screener`、`/signals?tab=rules`、`/trading?tab=journal`、`/trend?symbol=NVDA`、`/research/NVDA`、`/predictions?symbol=NVDA`，断言 100% 精准落位对应 2.0 视图且 0 白屏跳板页。
2. **往返状态零丢失回归**：WS02 设筛选/排序/滚动中部 → 队列送入 WS03 连续翻看 3 只标的 → 点返回 WS02，断言筛选芯片、排序、`selectedSymbol` 与 `scrollTop` 误差 `<= 2px`。
3. **多窗口同步与断屏恢复回归**：打开主窗 + 2 个撕出副窗，验证：(a) 主窗 `1h` 移十字线，副窗 `1d` 在 `< 16ms` 内对齐 `available_at_utc <= t*` 的最近已收盘日线；(b) 主窗进回放 `T`，副窗 100% 同步截断且停 SSE；(c) 模拟拔除外接屏重启后所有窗口可见恢复率 100% 且超过 4 个副窗时被硬限制。
4. **全局 Chrome 一致性门禁**：全部 7 条规范路由顶栏恒定 `44px`（Web `52px`）、左导航轨仅存在 `56px` / `184px` 两态，切换路由零横向布局抖动。
