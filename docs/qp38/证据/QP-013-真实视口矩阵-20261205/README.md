# QP-013 真实视口矩阵证据

## 结论

- 基线提交：`433d05571ddd7a6f0d0cb41ac0cc02602de7e22f`（`433d055`，含 768px 顶栏修复）。
- 采集环境：Next.js `15.5.29` 生产构建、隔离 SQLite 开发后端、Playwright Chromium `159.0.8154.6`。
- 页面矩阵：8 个页面 × 5 个视口 × 深浅主题 = **80/80 个单元格**，每格另有滚动到绝对底部的视口截图。
- 80/80 为 HTTP 200；页面异常、控制台异常、请求失败、接口错误均为 **0**。
- 80/80 的 `scrollWidth == clientWidth`，横向溢出为 **0**；必需区域重叠、同名重复、同一行顶部错位、小屏双层正文滚动均为 **0**。
- 80/80 可滚动到绝对底部并看到页脚；全页 PNG 高度与页面 `scrollHeight` 一致；无残留加载骨架或 `aria-busy`。
- 同一页面、同一视口的深浅主题全页高度 40/40 一致。
- 浅色主题 40/40 的背景为 `rgb(243, 246, 252)`，冰川白保持不变。
- 768px 顶栏实测高 60px，栏内 `scrollWidth/clientWidth = 768/768`；390px 顶栏高 106px，无横向溢出。
- 页面顶行之间的纵向空洞超过 200px：**0/80**。
- **验收风险：** 有 **28/80** 个单元格存在同一网格行内短列结束后的留白超过 200px，最大 722px。它不是横向溢出、行顶错位或页面行间空洞，但如果验收把“列底留白”也算作“异常空洞”，QP-013 不能判定为全部通过。报告因此将 `strict_void_space_pass` 明确写为 `false`，未把该值静默归零。
- 逐项列底留白：
  - 投资工作台：8 格，1280/1440/1920/768 深浅主题，最大 722px。
  - 选股雷达：6 格，1280/1440/1920 深浅主题，最大 327px。
  - 策略中心：6 格，1280/1440/1920 深浅主题，均为 220px。
  - 信号中心：6 格，1280/1440/1920 深浅主题，最大 315px。
  - 系统设置：2 格，1280 深浅主题，均为 374px。

## 文件

- `report.json`：正式机器可读报告。每个页面、视口和主题均有 URL、HTTP 状态、PNG 尺寸与实际像素高度、SHA-256、`scrollWidth/clientWidth`、错误数、必需区域、重叠、重复、行顶差、列底差、小屏滚动、底部状态和背景色。
- `run-meta.json`：采集矩阵、后端地址和浏览器版本。
- `review/top__*.jpg`：5 个视口 × 2 个主题的 8 页面顶部拼图。
- `review/bottom__*.jpg`：5 个视口 × 2 个主题的 8 页面绝对底部拼图。
- `review/fullpage-overview__*.jpg`：1280/1920/768 三组关键视口的深浅主题全页缩略概览，每张含 8 个页面。
- `responsive/checks.json`：6/6 项响应式收纳补检。768/390 的“趋势与动量”能打开全高抽屉；390 选股页按设计不挂载预览栏，点击结果行可进入独立股票详情页。
- `SHA256SUMS`：80 张全页 PNG 与 80 张底部 PNG 的原始哈希清单。
- `scripts/`：采集、响应式补检、报告聚合和拼图生成脚本。

截图中显示的是隔离后端自动生成的本地模拟账户，不是真实资产、真实订单或用户私有自选；截图中没有账户凭据。

原始 80 张全页 PNG 约 81MB、80 张底部视口 PNG 约 25MB，保留在采集机的
证据输出目录 `$OUT`。仓库只收精简的拼图和报告，避免提交 100MB 级原始图像。
历史报告中的 `<QP013_OUT>`、`<QP013_WORKTREE>` 是上述输出目录和隔离工作树的
脱敏逻辑别名，不是固定机器路径。

## 复现

以下命令使用隔离工作树和隔离数据，不读取用户的私有自选，不触发真实下单。

```bash
REPO="$(git rev-parse --show-toplevel)"
OUT="${QP013_OUT:-$(mktemp -d)/qp013-evidence}"
WT="${QP013_WORKTREE:-$(mktemp -d)/qp013-matrix}"

git -C "$REPO" worktree add -B codex/qp013-matrix-evidence "$WT" 433d05571ddd7a6f0d0cb41ac0cc02602de7e22f
ln -s "$REPO/frontend/node_modules" "$WT/frontend/node_modules"
ln -s "$REPO/backend/.venv" "$WT/backend/.venv"
mkdir -p "$OUT/backend/userdata"
```

启动隔离后端：

```bash
cd "$WT/backend"
ENVIRONMENT=development \
RUNTIME_MODE=development \
DATABASE_URL="sqlite:///$OUT/backend/qp013.db" \
QUANTPILOT_USER_DATA_DIR="$OUT/backend/userdata" \
ENABLE_SCHEDULER=false \
MONITOR_ENABLED=false \
EMAIL_PROVIDER=none \
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8100 --log-level info
```

生产构建并启动 standalone 前端：

```bash
cd "$WT/frontend"
BACKEND_URL=http://127.0.0.1:8100 npm run build
rm -rf .next/standalone/.next/static .next/standalone/public
cp -R .next/static .next/standalone/.next/static
cp -R public .next/standalone/public
cd .next/standalone
PORT=3100 HOSTNAME=127.0.0.1 BACKEND_URL=http://127.0.0.1:8100 node server.js
```

采集与汇总：

```bash
export NODE_PATH="$REPO/frontend/node_modules"
OUT_DIR="$OUT" BASE_URL=http://127.0.0.1:3100 CONCURRENCY=3 FORCE=1 \
  node "$OUT/scripts/capture.cjs"
OUT_DIR="$OUT" BASE_URL=http://127.0.0.1:3100 \
  node "$OUT/scripts/responsive-checks.cjs"
OUT_DIR="$OUT" node "$OUT/scripts/aggregate-report.cjs"
OUT_DIR="$OUT" NODE_PATH="$REPO/frontend/node_modules" \
  node "$OUT/scripts/make-review.cjs"
```

只重采特定页面或视口时可设置 `ONLY_PAGES=00-home,01-screener` 和
`ONLY_VIEWPORTS=1280x800,1920x1080,768x1024`。脚本会等待数据请求、骨架、懒加载和滚动触发稳定后再测量，不会把加载态截图当作最终页面。

生成原始截图的哈希清单：

```bash
cd "$OUT"
find screenshots bottom -type f -name '*.png' -print0 \
  | sort -z \
  | xargs -0 shasum -a 256 > SHA256SUMS
```

## 核对

```bash
jq -e '
  .summary.matrix_complete == true and
  .summary.all_http_200 == true and
  .summary.all_runtime_errors_zero == true and
  .summary.base_layout_checks_pass == true and
  .summary.counts.layout.horizontal_overflow == 0 and
  .summary.counts.layout.required_region_overlap == 0 and
  .summary.counts.layout.duplicate_required_region == 0 and
  .summary.counts.layout.major_grid_row_top_misalignment == 0 and
  .summary.counts.layout.double_body_scroll == 0 and
  .summary.counts.layout.bottom_not_reached == 0 and
  .summary.counts.layout.footer_not_visible == 0 and
  .summary.counts.layout.loading_state_remaining == 0 and
  .summary.counts.layout.screenshot_height_mismatch == 0 and
  .summary.counts.layout.screenshot_bytes_or_hash_mismatch == 0 and
  .summary.counts.layout.light_glacier_white_mismatch == 0 and
  .summary.counts.layout.row_gap_over_200 == 0 and
  .summary.counts.theme_height_parity_mismatch == 0 and
  .summary.counts.screenshot_width_mismatch == 0 and
  .summary.counts.theme_attribute_mismatch == 0 and
  .summary.topbar_768.heights == [60] and
  .summary.topbar_768.scroll_widths == [768] and
  .summary.topbar_768.client_widths == [768]
' report.json

jq '
  .summary.qp013_layout_verdict,
  .summary.counts.column_tail_imbalances_over_200,
  .summary.counts.max_column_tail_delta_px
' report.json
```

最后一条应输出
`needs_layout_acceptance_review`、`28`、`722`。这是本报告保留的真实异常空洞风险，不应改成通过。
