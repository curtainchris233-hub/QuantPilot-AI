# S4 最终独立验收（S4-5V）：**初验驳回 → 复验通过**（S4-R2）

> 验收对象：分支 `v2-s4-apple-style`（HEAD `c8268ab`，含 `b3f7a17` 代码+Darwin 基线、`fc4242f` Linux 基线、`c8268ab` 记录）
> 验收方式：`git archive` 快照到隔离目录 `/tmp/qp-s4-final` 后独立构建，**不受共享工作区切换分支影响**（见 §1.3）
> 验收依据：`Apple改版方案.md` §4.9 / §6 / §7 / §10、`布局合同.md`、`pages.json`、`自动化校验说明.md`、`实施记录.md`
> 验收人：design-verifier（未参与 S4 任何实现）
> 验收时间：初验 2026-12-11 21:44–22:45 CST；**复验 2026-12-11 22:43–23:05 CST（对象 64cd955，见 §12）** · macOS 26.2 · Node v26.13.1 · Playwright 1.65.1 · 产物 `BUILD_ID=tZUqDI4-NyMmcfIOvmIVW`（快照构建）· 服务 `127.0.0.1:3002`

---

## 0. 结论：驳回（不能按当前状态宣布「可上线/无无障碍回归」）

| # | 验收标准 | 结果 |
|---|---|---|
| 1 | 七页 × 4 视口 × 浅/深与合同/原图核对；区域、真实数据、关键操作完整 | **通过** |
| 2 | 玻璃白名单、统一面板/细线、去装饰、语义色、旧色残留、字体与对比度复核 | **部分通过**（对比度不过，其余通过；旧色有 2 处残留，见 §5） |
| 3 | test:design、test:visual（Darwin）、**axe critical/serious=0**；移动 390 与深色可用 | **不通过**：`test:design` 34/34、`test:visual` 15/15，但**独立 axe 在 11/18 个「页×主题×视口」组合上发现 serious `color-contrast` 违规（36 个节点）**，其中两类是 S4 引入的暗色回归 |
| 4 | 基线更新记录与实施记录完整；原图未被替换；>2% 页面有设计说明 | **通过** |
| 5 | 独立关键操作冒烟；pageerror=0 | **通过** |

**阻断原因一句话**：苹果改版把共享徽标底色换成 `track` 后，暗色下 `#A1A1A6 on #3A3A3C = 4.41:1`；首页选中市场卡的标题在暗色下 `#98989D on #1F3C5C = 3.93:1`；首页行情来源标签 `text-muted/80` 在浅色 `3.99:1`、暗色 `4.27:1`——四项都低于 WCAG AA 的 4.5:1，且被 `axe` 判为 **serious**。方案 §4.9 注 6 本身写明了「深色 `track` 不得作为文字背景」，这次恰好踩中。

> 修复量很小（3 处 class / 1 处令牌组合），修完可直接复核；其余 4 项验收已通过，不需要回滚整轮改版。

---

## 1. 验收对象与证据基线

### 1.1 提交与文件范围

| 项 | 值 |
|---|---|
| 分支 / HEAD | `v2-s4-apple-style` / `c8268ab` |
| 三个提交的改动范围 | `b3f7a17`：79 个 `frontend/**` + 6 个 `docs/**`；`fc4242f`：14 个 `*-linux.png`；`c8268ab`：1 个文档。**无 `backend/`、无 `.agent-teams/`、无临时截图** |
| 基线 | 28 张（14 Darwin + 14 Linux），全部 1536×864 |
| 原图 | `reference/`（9 张）、`reference_v2/`（7 张）在三个提交中 **0 改动**；`reference_v2` 的 sha256 与 `pages.json` 记录逐张一致 |
| 容差 | `maxDiffPixelRatio: 0.02` **未放宽**（`visual-regression.e2e.ts:107`） |

### 1.2 测试环境（隔离快照）

| 项 | 值 |
|---|---|
| 快照 | `git archive v2-s4-apple-style` 导出后解包到 `/tmp/qp-s4-final` + 软链 `frontend/node_modules` |
| 构建 | 快照内 `npm run build` 通过，`BUILD_ID=tZUqDI4-NyMmcfIOvmIVW`，CSS `a0c42a345c2752a8.css` |
| 服务 | `HOSTNAME=127.0.0.1 PORT=3002 node .next/standalone/server.js`（首页 200、CSS 200，含 `--qp-canvas-rgb:245 245 247`） |

### 1.3 环境异常（必须记录）

验收开始时共享工作区的分支是 `v2-s4-apple-style`，中途被其他成员切换为 `v2-s2-ci-gate-fix`（HEAD `159e80d`）。同一目录下的「HEAD 基线」因此一度变成改版前的旧 PNG，造成「基线似乎没更新、`test:visual` 6 张失败」的假象。**本验收改用 `git archive` 的 S4 分支快照复核**，上述假象消失（`test:visual` 15/15）。建议：最终验收一律在**固定的提交/隔离工作树**上执行，合并后再复核一次。

---

## 2. 七页 × 4 视口 × 浅/深：区域、溢出、截图

### 2.1 区域与溢出

| 页 | `required_regions` | 1536 浅/深 | 1366/1024/390 浅/深 | 横向溢出 |
|---|---|---|---|---|
| 01 首页 | 7 | 7/7 · 7/7（全 marker） | 全命中 | 0px |
| 02 行情与选股 | 3 | 3/3 · 3/3 | 全命中（390 下「标的预览」按既有 `hidden md:flex` 不显示，属 HEAD 行为） | 0px |
| 03 个股研究 | 4 | 4/4 · 4/4 | 全命中 | 0px |
| 04 策略与回测 | 3 | 3/3 · 3/3 | 全命中 | 0px |
| 05 信号与提醒 | 6 | 6/6 · 6/6 | 全命中 | 0px |
| 06 模拟交易 | 7 | 7/7 · 7/7 | 全命中 | 0px |
| 07 系统设置 | 3 | 3/3 · 3/3 | 全命中 | 0px |

- 56 个「页×主题×视口」样本：`measureHorizontalOverflow` **最大 0px**（`/tmp/s4final/report-capture.json`）。
- 56 张截图：`/tmp/s4final/shots/<页>-<theme>-<w>x<h>.png`。
- 与 `reference_v2/` 批准原图并排核对（02 选股、05 信号、01 首页、07 设置）：页头/页签/筛选栏/68:32 或 60:40 结构、四个统计项、右栏详情位置均与合同一致；只改了批准范围内的视觉层（面板合并、细线、单强调蓝、去装饰）。原图未替换。

### 2.2 真实数据与关键操作

| 页 | 实点结果 |
|---|---|
| 01 | 切「港股」→「我的自选（港股）」同步并给真实空态；「刷新」单击/连点均可重入；行情来源标签显示真实来源（Yahoo / 腾讯行情 / OKX）与「行情不可用」真实状态 |
| 02 | 搜索框可输入；点结果行→右栏预览同步标的；分页/覆盖明细入口存在 |
| 03 | 五个页签（走势/量化分析/财务/研报/历史信号）逐个 `aria-selected=true` 且区域切换；ATR/交易计划空态给真实原因，不造数 |
| 04 | 回测面板就绪，显示「历史模拟·非实盘业绩」「已平仓样本不足（9/10）·暂不展示统计胜率」——诚实口径 |
| 05 | 四个页签（交易机会/风险预警/每日早报/历史验证）选中且 URL 正确（`opportunities/monitor/brief/ledger`）；点行→详情联动 |
| 06 | 八个页签可选中；「虚拟资金」「实盘关闭」「管理员角色不等于实盘许可」边界文案原样；缺数据显示「不可用/历史不足/无样本」而非 0 |
| 07 | 五个分类切换生效（服务接入/数据与任务/邮件与提醒/账户与安全/外观偏好）；服务接入 6 卡与 2×3 网格保留 |

---

## 3. 方案符合性（玻璃 / 面板 / 细线 / 去装饰 / 语义色）

| 检查 | 结果 |
|---|---|
| 玻璃白名单 | 全仓仅 `GlobalSymbolSearch`（popover）与 `PortfolioBacktestConfigPanel`（粘性工具条）两处 `backdrop-blur` + `globals.css` 白名单/降级；56 次初始加载**玻璃元素 = 0**；滚动后仅顶栏 1 个（`saturate(1.8) blur(20px)`）；popover 两个实例不嵌套 |
| 卡片实底 | `.card` computed `backdrop-filter: none`，背景 `rgb(255,255,255)` / `rgb(28,28,30)`；`panel`/`panelAlt` alpha=1 |
| 统一面板/细线 | 七页均为「一块面板 + 1px 细线分组」；`gap-px` 细线网格 10 处；`Td` 已由 `border-line/70` 改为实值 `border-line`（S4-3 修复，运行时深色表行线 1.35:1） |
| 移动 2×2 | 390 首页市场概览：`grid-template-columns` 2 列、`gap: 1px`、容器背景 `rgb(51,51,52)`、子项 `border-width: 0` → 横竖线连续；选股统计条同法 |
| 去装饰 | 纯装饰 `Sparkles` 已删 4 处；卡片图标降为 `mutedSoft`；`ring-accent` 光圈在七页清零 |
| 图表/涨跌语义色 | 16 个语义/图表令牌与 S4-1 验收值一致（涨跌/健康/风险/图例）；diff 中无涨跌色改动；唯一市场分类色 `US #315CF5→#0071E3` 已在 S4-2 记录为「同蓝色相换令牌」 |
| 字体 | 运行时 `body` = `-apple-system, "system-ui", "SF Pro Text", …`；`.num` 计算值 `tabular-nums`；`mono` 首位 `ui-monospace` |
| 减少透明/对比度 | `prefers-reduced-transparency: reduce` → 顶栏 `backdrop-filter:none` + 实色；`prefers-contrast: more` → 卡片边框 `lineControl`；`prefers-reduced-motion` → 过渡 1e-05s |

---

## 4. 基线真实性（重点：不是只信截图）

| 检查 | 方法 | 结果 |
|---|---|---|
| 基线是「当前实现的真实截图」 | 用与 `visual-regression.e2e.ts` **完全相同**的流程（确定性夹具 + 冻结时钟 + 动态内容抑制）重新截 14 张，逐字节对比仓库基线 | **最大差异 0.191%**（04 策略，因动态内容抑制的个别文本节点）；01/05/07 深浅、06 等 **7 张为 0.000%**，其余 ≤0.003% → 基线确为当前实现渲染，不是概念图/旧图 |
| 基线不是概念图 | 尺寸 1536×864（原图 1585×992）；像素复核与真实页面一致；`reference/`、`reference_v2/` 与 `pages.json` 哈希均未变 | 通过 |
| 基线不是 Darwin 冒充 Linux | Linux 基线全部 `*-linux.png`，S4-4 记录逐字节差 6.0%–29.8%；本次不再重算 CI artifact，采信记录 + 文件独立存在 14 张 | 通过（记录级） |
| `test:visual` | `npx playwright test --project=visual-desktop`（`--update-snapshots=none`） | **15/15 通过**（14 张 + 基线自检） |

---

## 5. 阻断项：axe serious 文字对比度（11/18 组合 / 36 个节点）

### 5.1 复现方式

- 独立脚本（`/tmp/s4final/axe-full.spec.ts`）：确定性主题（`qp.theme`）、7 页 × 浅/深 × 1536 + 首页/设置 390×844，等 900ms 数据/缓存渲染后、禁用动画、`@axe-core/playwright` 标签 `wcag2a,2aa,21a,21aa,22aa`。
- 结果：18 个组合中 **11 个**报 `color-contrast` serious，共 **36 个节点**（`/tmp/s4final/report-axe-full.json`）。
- 按根因归并（独立用 WCAG 相对亮度公式复算，与 axe 数值一致）：

| 根因 | 位置 | 颜色对 | 实测 | 涉及页面/主题 | 是否 S4 引入 |
|---|---|---|---|---|---|
| **A** | `frontend/src/components/ui.tsx:279`（Badge neutral）、`:857`（Pill neutral）：`bg-track text-inkSoft` | `#A1A1A6 on #3A3A3C` | **4.41:1** | 01/02/03/04/05/06/07 **深色**（+390 首页/设置），26 节点 | **是**：改版前深色徽标为 `dark:bg-[#162B46]` + `#B8CEE5` = **8.85:1** |
| **B** | `frontend/src/app/page.tsx:364,368`：选中市场卡 `bg-accentSoft` + 标题 `text-muted` | `#98989D on #1F3C5C` | **3.93:1** | 01 深色（1536/390），2 节点 | **是**：旧深色 `accentSoft #143052` + `muted #92AECC` 未触发；S4 令牌把 accentSoft 改亮后触发 |
| **C** | `frontend/src/app/page.tsx:390`：`text-muted/80` 来源标签 | 浅 `#7F7F82 on #FFFFFF` = **3.99:1**；深 `#7F7F84 on #1C1C1E` = **4.27:1** | 均 <4.5 | 01 浅/深（1536/390），8 节点 | **否**（`text-muted/80` 在改版前同一行已存在），但仍在本次验收的页面与门槛内 |

> 另注：方案 §4.9 注 6 已写明「深色 `track` 只是容器底，不得作为文字背景（`muted` 在其上仅 3.95:1）；若必须把文字放进 `track`，改用 `panel` 底 + 细线」。根因 A 正是这条规定的违反。

### 5.2 为什么仓库 axe 用例仍显示通过（不能当作达标证据）

| 观察 | 证据 |
|---|---|
| 仓库用例 | `npx playwright test e2e/workstation.e2e.ts -g "axe-core"` → **2/2 通过**（desktop-1366 + mobile-390） |
| 但独立复刻同一用例的步骤 | 同一 1366×768 视口、同一 axe 标签、同样的「h1 可见 + 禁动画 + 300ms」，在 `/` 上仍得 **2 个 serious 节点**（`text-muted/80`），900ms 时同样 2 个 |
| 覆盖缺口 | 仓库用例只扫 **5 条路由**（`/`、`/screener`、`/signals`、`/predictions`、`/login`），**只扫默认浅色**，不含 `/stock`、`/strategy`、`/trading`、`/settings`，也不含暗色；而暗色的 7 个页面均有违规 |
| 结论 | CI 绿灯只说明「这 5 条路由、浅色、采样时刻」没抓到，**不能证明 AA 达标**；验收按真实覆盖复核 → 不通过 |

### 5.3 修复建议（改完可复核）

| 根因 | 最小修复 | 修复后对比度（已复算） | 复核方式 |
|---|---|---|---|
| A | `ui.tsx` 的 Badge/Pill `neutral`：`bg-track text-inkSoft` → `bg-panelAlt text-inkSoft`（或保留 `bg-track` 改 `text-ink`） | `#A1A1A6 on #2C2C2E = **5.42**`；`#F5F5F7 on #3A3A3C = **10.42**` | 暗色 7 页 axe 0；`appleTokens.test.ts` 可加「track 不得承载文字」守卫 |
| B | `page.tsx:368` 标题色：`text-muted` → `text-ink`（或暗色下改用 `text-inkSoft` 且把 `accentSoft` 调深到 ≥ `#1B344F`） | `#F5F5F7 on #1F3C5C = **10.37**`；`#A1A1A6 on #1F3C5C = 4.39`（仍不够，故推荐 `text-ink`） | 暗色首页/390 axe 0 |
| C | `page.tsx:390` 去掉 `/80`：`text-muted/80` → `text-mutedSoft`（或 `text-muted`） | 浅 `#68686D on #FFFFFF = **5.54**`；深 `#86868B on #1C1C1E = **4.70**` | 浅/深首页/390 axe 0 |
| 门禁 | 把 axe 用例扩到 7 页 × 浅/深 × 1366/390，并在数据/缓存渲染稳定后采样（或显式等待区域出现） | — | CI 与本地一致 |

---

## 6. 移动 390 与深色可用性（除对比度外）

| 检查 | 结果 |
|---|---|
| 390 溢出 | 7 页 × 浅/深 = 14 个样本全部 0px；截图见 `/tmp/s4final/shots/*-390x844.png` |
| 深色渲染 | `html.class=dark`、`data-theme=dark`、地面 `rgb(10,10,12)`、卡片 `rgb(28,28,30)`；无彩色 glow、无 `backdrop-filter`。**半透明面板口径需修正**：按「面积>4 万 px² 且 0<alpha<0.98」独立扫描，14 个样本中 7 个各含 1 个半透明块（alpha 0.45–0.9）：首页新手引导条 `bg-panelSolid/90`、选股失败提示 `bg-negativeSoft/90`、模拟交易信息条 `bg-accentSoft/45`、设置提示块 `bg-accentSoft/70`——均为语义提示/引导块、无模糊，不构成玻璃，但**与 S4-3 记录的「0 条」不一致**（口径需写清或收敛为实底） |
| 触控目标 | `.qp-hit-44` 工具存在并在 Button/分页/页签上生效；**已获产品批准的两处例外**：390 顶栏 4 个市场胶囊实高 36px（父容器 `overflow-x-auto` 裁掉隐形扩展）、内联文字链接按 WCAG「内联文本」豁免（`实施记录.md` S4-3 §3，2026-12-12 裁决）。本验收接受该例外，但请把它写进发布说明 |
| 深色可用性 | 除 §5 的对比度违规外，交互/布局/图表/表格均可用；标题、正文、涨跌、图表配色正常 |

---

## 7. 关键操作冒烟（独立执行，不只验收截图）

| 操作 | 结果 |
|---|---|
| 首页切「港股」 | ✅「我的自选（美股）」→「我的自选（港股）」并给「港股暂无自选标的」真实空态 |
| 首页「刷新」 | ✅ 单击/连点可重入 |
| 首页全局搜索 | ✅ popover 打开（`role=dialog`），输入 `NVDA` 有结果 |
| 首页账号菜单 / 提醒 popover | ✅ 打开、可关闭（`role=menu` / 面板文本命中） |
| 首页滚动 | ✅ 顶栏出现玻璃（`saturate(1.8) blur(20px)`） |
| 选股搜索 + 点击结果行 | ✅ 输入生效，右栏预览同步 |
| 个股五页签 | ✅ 5/5 `aria-selected=true`，区域切换 |
| 设置分类 + 主题 | ✅ 分类切换生效；主题控件存在（本轮脚本未稳定点中，属脚本选择器问题，非页面缺陷；深浅渲染本身已在 §6 验证） |
| 移动 390 抽屉 | ✅ 汉堡按钮打开导航抽屉，Esc 关闭 |
| `pageerror` | **0**（含无夹具巡检 7 页 × 浅/深；夹具回放时的 React #418 为 SSR 真实态 vs 客户端夹具的探针副作用，非产品缺陷） |

---

## 8. 记录与基线流程

| 检查 | 结果 |
|---|---|
| 实施记录章节 | S4-0 / S4-1（补记）/ S4-2a / S4-2b / S4-2c / S4-3 / S4-4 **齐全**；S4-3 记录了两处产品批准例外；S4-4 记录了 14 张逐张核对表、批准流程、批准人/日期（2026-12-12）、基线清单 28 张、容差未放宽 |
| >2% 页面说明 | 有：S4-4 表逐页给出「逐字节变化 + 平均通道差 + 期望内的设计原因」，与 S4-2a/b/c 的逐页变化一一对应 |
| 先红后绿证据 | 正确：S4-1/S4-2 阶段明确「基线未更新、`test:visual` 预期失败」，S4-4 才重录并说明逐张核对；未发现「为了让测试通过而随手更新基线」 |
| 原图 | 三个 S4 提交均未触碰 `reference/`、`reference_v2/`、`pages.json`；哈希与 `pages.json` 一致 |
| 平台发现 R8 | Linux 少数 `.num` 数字不绘字为既有平台差异（旧 Linux 基线可复现），已如实记录、未用 Darwin 掩盖——接受为已知平台问题，不属本次改版回归 |

---

## 9. 其它记录（不阻断，但应在合并前处理或明确接受）

| # | 事项 | 证据 | 建议 |
|---|---|---|---|
| 1 | `app/manifest.ts` 仍是旧品牌蓝：`background_color:"#EAF3FC"`、`theme_color:"#165EC4"` | 文件第 11–12 行；方案 §10 要求「旧蓝 #165EC4 已清除」 | 一行改 `#F5F5F7` / `#0071E3`；不影响页面渲染，但影响 PWA 安装/主题色 |
| 2 | 模拟交易 SELL 徽标仍是旧蓝色 `bg-[#E7F0FA] dark:bg-[#172C48]` | `PaperTradingBottomCards.tsx:247`（可达页面） | 改用中性/语义令牌（如 `bg-panelAlt text-inkSoft` 或 `bg-negativeSoft text-negative`） |
| 3 | `research/**`、`ChanlunChart`、`trendHelpers`、`markets.ts` 仍有 `#315CF5` | 分别为死代码（research 两卡无路由可达）/ 图表画布线色（AGENTS 硬规则：画布色不动）/ 分类色 | research 死代码随删除清理；画布线色保留并注明豁免 |
| 4 | 冰青 `#26C9BF`：10 文件 / 13 处 | 其中 4 个会渲染（ui 仪表环、Spacetime 图、Shadow 回撤条、策略权重条，均数据编码）；6 个不可达死代码 | 随死代码删除清理豁免清单（S4-2 验收已记录） |
| 5 | `text-accent` 未全量换 `text-accentStrong`（全仓 307 处） | 多为图标类，对比度 ≥3:1 不构成可达性问题 | 随 S5 收敛；不阻断 |
| 6 | S4-3 记录「七页 390 浅/深透明面板扫描 = 0 条」与实际不完全一致 | 独立扫描按同口径（面积>4 万、0<alpha<0.98）在 14 个样本中 7 个各含 1 个半透明块（0.45–0.9），无模糊、均为语义提示块 | 口径写清「允许语义提示块的浅底」，或把提示块改实底；不阻断 |

---

## 10. 复核清单（修复后按此复验，全部为「现状已可复现」）

```bash
# 0) 在固定提交/隔离工作树上（本次用 git archive v2-s4-apple-style）
# 1) 静态
cd frontend && npx tsc --noEmit && npm run build && npx next lint && npm test   # 272/272
# 2) 合同 + 基线（当前已通过）
HOSTNAME=127.0.0.1 PORT=3002 node .next/standalone/server.js
PLAYWRIGHT_SKIP_WEBSERVER=1 PLAYWRIGHT_BASE_URL=http://127.0.0.1:3002 npx playwright test --project=design-desktop   # 34/34
PLAYWRIGHT_SKIP_WEBSERVER=1 PLAYWRIGHT_BASE_URL=http://127.0.0.1:3002 npx playwright test --project=visual-desktop  # 15/15
# 3) 阻断项复验（需 0 serious）
#    - 7 页 × 浅/深 × 1536 + 首页/设置 390，等数据渲染后 axe wcag2a/2aa/21a/21aa/22aa
#    - 暗色重点：Badge/Pill neutral、首页选中市场卡标题、来源标签
```

---

## 11. 边界

- 本验收只针对 `v2-s4-apple-style` 的代码与基线；`backend/` 未审（不在本轮设计范围），工作区里其他分支的后端改动与本次无关。
- 已通过的部分（区域/真实数据/玻璃/细线/语义色/基线真实性/冒烟）**不需要返工**；返工范围仅 §5.3 的 3 处 class/令牌 + 1 处 axe 用例扩容。
- 本文件之外未改动任何产品文件；`/tmp` 证据在验收结束后保留供复核。

## 附录：证据文件

| 内容 | 路径 |
|---|---|
| 56 张截图（7 页 × 4 视口 × 浅深） | `/tmp/s4final/shots/` |
| 区域/溢出/玻璃巡检 | `/tmp/s4final/report-capture.json`、`report-capture-summary.json` |
| 基线真实性复刻截图 + 对比 | `/tmp/s4final/shots-baseline/`、`baseline-identity.json` |
| axe 全矩阵 + 节点明细 | `/tmp/s4final/report-axe-full.json`、`report-axe.json`、`report-axe-detail.json`、`report-axe-matrix.json` |
| 仓库 axe 用例结果 | §5.2（2/2 通过，附独立复刻反例） |
| 冒烟 | `/tmp/s4final/report-smoke3.json`、`report-smoke4.json`、`report-smoke2-errors.json` |
| 命令日志 | `/tmp/s4f2-tsc.log`、`/tmp/s4f2-build.log`、`/tmp/s4f2-lint.log`、`/tmp/s4f2-vitest.log` |


---

## 12. S4-R2 复验（t50，对象 `64cd955`）：**通过**（1 项合并前卫生项）

> 复验时间：2026-12-11 22:43–23:05 CST · 隔离快照 `git archive v2-s4-apple-style`（`64cd955`）· 构建 `BUILD_ID=TO2zFuz_YhkHk1s2B1oq1` · 服务 `127.0.0.1:3003`

### 12.1 初验阻断项逐条复核

| 初验阻断 | 修复（代码/实测） | 复验结果 |
|---|---|---|
| A. `ui.tsx:279/857` Badge/Pill neutral `bg-track text-inkSoft`（深色 4.41:1） | 改为 `bg-panelAlt text-inkSoft`：运行时深色 `#A1A1A6 on #2C2C2E` = **5.42:1**（浅 9.61） | ✅ 独立 axe 28 扫 0 违规 |
| B. `page.tsx:368` 选中市场卡标题 `text-muted` on `bg-accentSoft`（深色 3.93:1） | 选中态改 `text-ink`：运行时深色 `rgb(245,245,247) on rgb(31,60,92)` = **10.37:1**；非选中仍 `text-muted`（白面 6.36/5.93），层级保留 | ✅ |
| C. `page.tsx:392` 来源标签 `text-muted/80`（浅 3.99 / 深 4.27） | 改 `text-mutedSoft`：运行时深色 `rgb(134,134,139) on #1C1C1E` = **4.70:1**（浅 5.54） | ✅ |
| D. axe 门禁只扫 5 路由/仅浅色（t35 §5.2） | 门禁扩为 `7 路由 × 浅/深 × 1366/390 = 28 扫`，含 `networkidle` 等待、`aria-busy` 归零、主题生效断言（`workstation.e2e.ts:3148+`） | ✅ 仓库门禁 28 扫通过（desktop 37.1s；mobile 项目显式 skip 去重） |

**独立 axe 全矩阵（本轮验收人自写脚本，非仓库用例）**：7 页 × 浅/深 × 1366/390 = **28 扫，0 个 critical/serious，主题在 28/28 生效**（`/tmp/s4final/report-axe-r2.json`）。初验的 36 个违规节点全部消失。

### 12.2 顺带修复（R2-4…R2-9，均已在代码/记录核对）

| 项 | 复验 |
|---|---|
| R2-4 策略「实验室 →」`text-accent`→`text-accentStrong`（浅 4.94/深 4.62） | ✅ 代码核对；axe 0 |
| R2-5 实盘胶囊 `text-inkSoft`→`text-ink`（深 10.37），`bg-negativeSoft/70`→实底 | ✅ |
| R2-6 个股历史信号表滚动容器补 `role="region"`+`aria-label`+`tabIndex=0`（axe `scrollable-region-focusable`） | ✅ 代码核对；axe 0 |
| R2-7 `manifest.ts` `#EAF3FC/#165EC4`→`#F5F5F7/#0071E3` | ✅ 代码核对 |
| R2-8 SELL 徽标旧调色板→`bg-panelAlt text-inkSoft` | ✅ 代码核对；旧色扫描已无该处 |
| R2-9 访客提示条 `bg-accentSoft/45`→实底 | ✅ 代码核对 |

### 12.3 回归检查（“修对比度有没有弄坏别的”）

| 检查 | 结果 |
|---|---|
| 像素基线是否被换 | **未换**：`git diff c8268ab..64cd955 -- frontend/e2e/__screenshots__` 为空（28 张基线 0 改动） |
| 视觉差异是否可控 | 用同流程重截 14 张与**未变的基线**对比：逐字节 0.39%–0.80%、感知 `pixelmatch` ≤0.098% → 远低于 2%，与 t49 自述（0.4%–0.8%）一致；`test:visual` **14/14 通过** |
| 合同/单测/构建 | `test:design` **34/34**；`tsc`/`lint`/`build` 全过；`vitest` **35 文件 / 276 项全绿**（新增 4 项对比度守卫） |
| 冒烟 | 切港股、刷新、搜索 popover、账号菜单、提醒面板、滚动玻璃、个股五页签、390 抽屉全部可用；**pageerror = 0** |
| 旧色 | `manifest.ts` 与 SELL 徽标已清；剩 11 处为图表画布/分类色（Chanlun、trendHelpers、markets）与 research 死代码，属既有豁免/待删，不阻断 |
| 玻璃/字体 | 无新增玻璃（仍仅 2 个 TSX + globals 白名单）；sans/mono/num 令牌未变 |
| 记录 | 实施记录新增「S4-R2 对比度修复轮」节（R2-1…R2-9 + 门禁扩容 + 半透明口径说明），与代码一致 |

### 12.4 复验结论与唯一遗留（合并前处理）

**设计验收通过**：初验 3 处对比度 + 门禁漏检已修复并由独立 axe 28 扫证实 0 critical/serious；基线未换、容差未放宽、功能与语义色无回归。

**合并前必须处理（仓库卫生，不属设计验收标准，但会随合并入库）**：

`64cd955` 把 **`frontend/node_modules` 作为符号链接提交**（`git ls-tree`：`120000 blob`，内容 = `/Users/chris/Downloads/开发/QuantPilot-AI/frontend/node_modules`）。问题：
- 把**个人绝对路径写进仓库**（AGENTS：个人路径应保存在仓库之外）；
- 别的机器/CI 检出后会得到一个指向不存在路径的软链（实测 `npm ci` 会先删掉它、可以继续，但这是靠 npm 容错，不是有意设计；Windows `core.symlinks=false` 时会落成一个同名普通文件）；
- 仓库安全扫描未拦截（`security_scan.py` 对软链内容不报），建议补一条「仓库内不得有指向绝对路径的软链」守卫。

处理：`git rm --cached frontend/node_modules && git commit`（勿删本地真实目录），之后 `.gitignore` 的 `node_modules/` 已能覆盖目录本身。此项不涉及产品代码与基线，改完无需重跑全套验收，只需确认 `git ls-tree HEAD frontend/node_modules` 为空。

### 12.5 复验证据

| 内容 | 路径 |
|---|---|
| 独立 axe 28 扫明细 | `/tmp/s4final/report-axe-r2.json` |
| R2 渲染 vs 未变基线的逐张差异 | `/tmp/s4final/r2-shots/`（对比数值见 §12.3） |
| 冒烟与 pageerror | `/tmp/s4final/report-smoke3-r2.json`、`report-smoke3-r2.err`（errors=0） |
| 构建/单测日志 | `/tmp/s4r2-tsc.log`、`/tmp/s4r2-build.log`、`/tmp/s4r2-lint.log`、`/tmp/s4r2-vitest.log` |
| 门禁用例 | `frontend/e2e/workstation.e2e.ts:3148`（AUDIT_ROUTES/AUDIT_VIEWPORTS/AUDIT_THEMES + 稳定等待） |
