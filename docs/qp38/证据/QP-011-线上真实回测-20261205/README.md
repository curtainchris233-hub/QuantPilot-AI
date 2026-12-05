# QP-011 生产环境真实回测复验

## 环境

- 生产网站：`https://quantpilot-ai-rust.vercel.app`
- 生产提交：PR #63 合并提交 `a119ab9`，工作流 `47444044110`
- 浏览器：Playwright Chromium，1536×864，浅色主题
- 采集时间：`2026-12-04T23:46:42Z` 至 `2026-12-04T23:48:48Z`

## 单标真实回测

直接调用 `POST /api/backtest/run`：

- `result_id = bt_b606caec06de4e2c`
- NVDA，`ma_trend_cross`，1 年
- 252 根真实日线，数据截止 `2026-12-04`
- `historical_only=true`、`synthetic_results=false`、`costs_applied=true`
- Python `3.12.16`，numpy `2.5.5`，pandas `3.1.2`
- 期末净值 `97,684.37`，总收益 `-2.32%`，最大回撤 `19.19%`
- 5 笔成交、10 个订单腿
- 佣金 `197.60`，滑点 `832.70`，总费用 `1,030.30`

在策略中心页面实际填写 NVDA、选择 `MA Trend Cross`、1 年区间并点击
“运行单股深度回测”：

- 页面发起的最后一次回测 `result_id = bt_379dbdf0bd68415d`
- 页面显示累计收益 `+6.21%`、期末净值 `$106,213.28`、最大回撤 `-4.93%`
- 11 笔成交，交易成本 `$701.68`
- 页面显示 SPY 基准收益 `+9.17%`、Alpha `-2.96%`、Beta `0.10`
- `aria-busy=0`、页面异常 `0`、控制台错误 `0`、横向溢出 `0`
- 截图：`strategy-single-NVDA-1536x864.png`

页面另有一次自动触发的结果 `bt_4541ddfec7734f14`，发生在手工点击前；截图和
`ui-backtest-response.json` 记录的是点击后最后完成的 `bt_379dbdf0bd68415d`，
未混用两次结果。

## 多标真实回测

`POST /api/backtest/batch-validate`，NVDA/MSFT/SPY：

- HTTP 200，`count=3`，`succeeded_count=3`
- 三只各 252 根日线
- 结果：MSFT `+5.44%`，NVDA `+4.00%`，SPY `+3.48%`
- 组合对齐观测 `251`，区间 `2025-12-04 ~ 2026-12-04`
- 引擎 `skfolio`，Ledoit-Wolf 收缩协方差 `0.2737`
- 真实产出风险平价、HRP、最小方差、最小 CVaR 四组权重

## 依赖破坏快速失败

本地同代码回归（`local/fail-fast-and-runtime-probe.log`）：

- `test_qp011_runtime_health_is_real_child_process_probe`：子进程真实导入
  `numpy`、`pandas` 成功，`probe_exit_code=0`，返回中没有本机用户路径。
- `test_qp011_single_backtest_has_real_costs_identity_and_fail_fast`：真实成本回测
  返回结果 ID；随后把运行时探测替换为“缺少 numpy”的
  `BACKTEST_RUNTIME_UNAVAILABLE`，接口返回 503，响应中没有 `equity_curve`，
  不会显示预制收益线。
- 结果：`2 passed`。

## 文件

- 原始单标、多标与页面响应，以及含实时行情的页面截图，已移出公开仓库；它们保存在仓库外证据库，并由 `../PRIVATE_EVIDENCE_MANIFEST.json` 逐文件绑定 SHA-256。
- `single-NVDA.json`：直接接口单标原始响应
- `batch-NVDA-MSFT-SPY.json`：多标原始响应
- `ui-backtest-response.json`：页面点击触发的单标原始响应
- `ui-capture-report.json`：页面请求、错误、布局和可见文案摘要
- `strategy-single-NVDA-1536x864.png`：实际结果页全页截图

`ui-capture-report.json` 的 `textExcerpt` 只包含公开页面文案和本次模拟结果，
不包含账户凭据、自选清单或订单。

由于上游行情与页面截图的再分发授权尚未确认，上述四个原始文件不随公开仓库发布。
公开结论中的收益、费用、回撤与结果编号来自这些原始文件；可用私有证据清单核验哈希。

## 验收判断

本项要求的真实历史行情、非零佣金与滑点、日期范围、逐期净值、成交、费用、回撤、
结果 ID、生产 Python 环境中的 numpy/pandas，以及用户入口复测，均已由上述原始
响应和页面截图证明；依赖破坏的快速失败由上述 503 测试证明；历史回测与实盘边界
也在页面上明确标注。因此 QP-011 通过。
