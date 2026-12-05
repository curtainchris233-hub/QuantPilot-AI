# QP-027 可访问性修复复测（2026-12-05）

## 结论

当前工作树的生产构建已完成 8 页 axe（wcag2a/wcag2aa）复测：

- 26 个扫描状态全部为 0 个 axe 违规；
- critical / serious 违规归零；
- 8 页无 pageerror、无整页横向溢出；
- 指定 19 个文本样本全部达到 WCAG AA 4.5:1，最低 4.87:1；
- 数据导入 file input 已有真实可访问名称；
- 搜索框的 `aria-controls`、`aria-activedescendant` 均指向真实存在的元素；
- 键盘上下选择、Enter 直达、Escape 关闭均未回归。

本结论只适用于本地生产构建与隔离后端。线上站点尚未部署本次修复，不能声称线上已通过；需部署后由 root 复验。

历史脚本与日志中的 `<QP_REPO_ROOT>`、`<QP010_ISOLATED_FRONTEND>` 是打包时替换的
路径占位符，不是运行时断言字段；测试数量、页面结果和结论未改。

## 修复前事实

线上基线来自 `production-before-report.json`（截图抓取于 2026-12-05 08:01–08:03 BJT）：

- 首页：2 处 12px 文本为 3.5:1（`#7d8897` on `#fbfcfe`），分别是行业 ETF 矩阵说明和“更新 12-05 08:01”；
- `/trend`、`/predictions`：全局搜索的 `aria-controls="glacier-global-search-listbox"` 指向不存在的元素；
- `/trend`：搜索下拉还有 7 处 4.29–4.41:1 的 12px 文本；
- `/signals`：页签、状态说明和加载说明共 3 处对比度不足；
- `/settings`：数据导入 file input 没有可访问名称，axe 报 `label` critical。

验收分支自身的“修复前”快照（`local-before-axe-report.json`）里，对比度已不再复现线上失败，只剩 11 个 critical：8 个搜索 `aria-valid-attr-value` 和 3 个设置页 `label` 状态。原因是验收分支已经带有比线上旧部署更深的浅色文本色阶。因此对比度的修复前证据以线上 `production-before-report.json` 为准，修复后证据以当前分支的 `final-after-axe-report.json` 为准。

## 源码修改

### 1. 全局搜索的 ARIA 目标

文件：`frontend/src/components/shell/GlobalSymbolSearch.tsx`

根因：`aria-controls` 始终指向 `glacier-global-search-listbox`，但结果列表只在有输入时渲染；空查询时该 ID 不存在，axe 因此报 `aria-valid-attr-value` critical。

修复：

- 计算 `listboxMounted`，只在结果列表真实挂载时设置 `aria-controls` 到 listbox；
- 空查询时把 `aria-controls` 指向真实存在的外层 panel；
- `aria-activedescendant` 同样只在 listbox 与选项存在时设置；
- 外层 panel 改为稳定 DOM 容器，关闭时使用 `hidden` 与 `aria-hidden`，避免再次出现悬空引用；
- combobox、listbox、option 的角色和键盘事件未改。

### 2. 文件导入 input 的可访问名称

文件：`frontend/src/components/DatasetImportExportCard.tsx`

根因：`input[type=file]` 只有可见样式，没有 `<label>`、`aria-label` 或 `aria-labelledby`。

修复：

- 增加真实 `<label htmlFor="dataset-import-file">`，文字为“选择要导入的行情数据文件（CSV 或 Parquet）”；
- input 增加对应 `id`；
- 未选择文件时通过 `aria-describedby` 关联 CSV/Parquet 字段说明，选择文件后不再读取已移除的提示；
- 可见布局不变，标签使用 `sr-only`，没有用占位文字冒充名称。

### 3. 对比度

本次没有修改 `frontend/src/styles/globals.css` 或 `tailwind.config.ts`，没有为了过测再次加深全局 `muted`。

当前验收分支的组件级实现已经使用满足 AA 的色阶：

- 首页说明与更新时间：`text-muted`，实测 5.91:1 与 5.64:1；
- 搜索下拉标题与快捷项：`text-muted`，实测 5.88–6.11:1；
- 信号中心未选中页签：`text-inkSoft`，实测 9.30:1；
- 信号中心选中页签：白字位于蓝色渐变指示条上，最差端点实测 4.87:1；
- 信号中心状态与加载说明：`text-muted`，实测 6.11:1。

线上失败来自旧部署的浅灰文本（`#7d8897`、`#6d798b`、`#909aa7`、`#aab0b8`）；当前分支没有这些颜色。为避免视觉方向变化，QP-027 不再额外压深全局色阶。

源码净改动见 `source-diff.patch`。

## 复测数字

### axe

- 环境：`http://127.0.0.1:3111`，当前源码重新生产构建，隔离后端 `127.0.0.1:8018`；
- 视口：1440×900，浅色主题；
- 页面：`/`、`/screener`、`/trend`、`/predictions?view=report`、`/strategy`、`/signals`、`/trading`、`/settings`；
- 状态：8 页初始 + 8 页搜索空查询 + 8 页搜索 NVDA + 信号中心实战早晚报 + 设置页数据分类，共 26 个 axe 状态；
- 结果：0 个 axe 违规，0 个 critical/serious，0 个 pageerror，0 个横向溢出。

### 指定文本与文件输入

- 19 个文本样本全部通过 4.5:1；
- 最低 4.87:1（选中页签白字对蓝色渐变最差端点）；
- 首页 5.64–5.91:1；
- 搜索下拉 5.88–6.11:1；
- 信号中心 4.87–9.30:1；
- file input 的 `labels` 为“选择要导入的行情数据文件（CSV 或 Parquet）”，`aria-describedby` 指向真实的 CSV/Parquet 提示。

### 搜索 ARIA 与键盘

- 空查询：`aria-controls="glacier-global-search-listbox-panel"`，目标存在；
- 有结果：`aria-controls="glacier-global-search-listbox"`，目标存在；
- 有结果时 `aria-activedescendant` 指向真实 option；
- ArrowDown 切换选中项，ArrowUp 回到原项；
- Enter 进入 `/trend?symbol=NVDA`；
- Escape 关闭并清空活动项。

### 前端检查

- `npx tsc --noEmit`：通过（日志为空）；
- `npm test -- --reporter=verbose`：15 个测试文件、107/107 通过；
- `npm run test:design`：38/38 通过；
- QP-027 修复后的冻结构建（3110）：视觉回归 19/19 通过；
- 最终集成构建（3111）：视觉回归 17/19，仅“策略中心”浅色/深色两张基线与当前共享工作树中其它并发改动不一致（28,320 / 36,631 像素，均为约 3%）；差异图片已保留，未更新任何视觉基线，`frontend/e2e/__screenshots__/` 无改动。

策略中心差异与本项两个源码文件无关：QP-027 只改全局搜索和设置页数据导入卡；共享工作树的 `PortfolioBacktestEvolutionPanel.tsx` 在 08:36 由其它验收项修改，晚于 QP-027 专项冻结构建（08:22）并进入最终集成构建（08:38）。QP-027 专项构建的视觉回归仍为 19/19。

## 证据文件

- `production-before-report.json`：线上修复前基线；
- `local-before-axe-report.json`：验收分支修复前状态；
- `final-after-axe-report.json`：最终生产构建 axe 结果；
- `after-contrast-and-label-check.json`：指定文本和 file input 复核结果；
- `keyboard-check.json`：搜索 ARIA 关系与键盘结果；
- `final-after-*.png`：最终构建的 8 页初始、搜索展开、搜索命中、信号早晚报、设置数据页截图；
- `audit-a11y.mjs`、`contrast-and-label-check.mjs`、`keyboard-check.mjs`：复测脚本；
- `commands.txt`：完整复现命令；
- `tsc-noemit.log`、`frontend-vitest.log`、`frontend-design-contract.log`、`frontend-build-final.log`：检查日志；
- `frontend-visual-regression-qp027-scope.log`：QP-027 专项构建视觉回归 19/19；
- `frontend-visual-regression-final-integrated.log`：最终集成构建视觉回归 17/19；
- `visual-regression-boundary/`：策略中心浅色/深色 expected、actual、diff 图片；
- `source-diff.patch`：本次源码净改动。

## 仍存在的边界

- 线上仍未部署，本次没有也无法声称生产站点已通过；需部署后由 root 复验。
- QP-027 的 axe 复测是浅色主题、1440×900；设计合同与视觉回归覆盖 4 个视口及深浅主题，但没有在每个视口、每个主题重复跑 axe。
- 键盘白盒复测只在 `/trend`；ARIA 有效性和搜索结果状态在 8 页均已覆盖。
- 线上基线与本地最终构建属于不同构建版本，不是同环境逐像素前后对照；本地最终构建已从当前源码重新编译验证。
- 没有覆盖需要登录、真实持仓或真实下单的动态权限状态；本次只验证公开研究/访客可见路径。
- 最终集成构建的视觉回归仍有“策略中心”浅色/深色 2 张基线失败，来自共享工作树中其它并发验收改动，不是 QP-027 的两个文件；按要求没有更新基线来掩盖，需由对应改动负责人处理或说明。
