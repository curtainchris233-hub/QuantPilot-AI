# QP-020 信号时间边界验收

记录时间：2026-12-05（北京时间）

## 结论

信号账本的列表筛选、生命周期计数、接口返回状态和前端标签现在共用同一个“按市场本地日期计算的有效期边界”。

验收方已在真实本地库复跑：

- `ACTIVE_OR_NEW` 列表返回 0 条。
- `ACTIVE_OR_NEW` 生命周期计数为 0。
- 汇总为 0/0，和修复前“统计为 0、列表仍有大量 ACTIVE”的不一致相反。

本文件只保留聚合计数；未保存标的、价格、金额、账户标识、凭据或私人分组信息。机器可读结果见 `real-local-summary.json`。

## 根因

统计分支先用市场本地日期判断有效期，把过期记录归入 `EXPIRED`；但列表分支直接查询数据库里的原始 `NEW/ACTIVE`，没有复用同一判断。前端只是忠实显示接口返回的原始状态，所以同一条已过期记录会在列表里继续显示为“有效期内”。

## 修复

- 新增唯一的生效状态计算：原始 `NEW/ACTIVE` 超过对应市场本地有效期后，对外显示并被筛选为 `EXPIRED`。
- 固化一次查询使用的审计时刻，避免同一请求跨午夜时不同记录使用不同日期。
- 列表先按生效状态筛选，再分页和序列化；计数、列表、返回状态、详情文案共用同一结果。
- 数据库中的原始记录不被批量改写；只在读取视图层计算当前生效状态。

## 修改文件

- `backend/engine/deployments/deployment_runner.py`
- `backend/tests/test_qp020_signal_lifecycle.py`
- `frontend/src/__tests__/signalTabs.test.ts`
- `frontend/e2e/qp020-signal-boundary.e2e.ts`

## 复现与修复前结果

专项测试用固定时钟构造美股、港股、A 股不同本地日期，并包含一条“数据库为 ACTIVE、但已过有效期”的记录。

```bash
cd backend
.venv/bin/python -m pytest -q -o addopts='' tests/test_qp020_signal_lifecycle.py
```

修复前失败：生命周期 `ACTIVE` 仍为 3，而按有效期计算应为 2；列表筛选也仍使用原始状态。日志见 `before-configured-test.log`。

## 修复后结果

后端专项：

```text
1 passed
```

相关后端回归（正式信号、部署、自选隔离、日报、周报、通知）：

```text
52 passed
```

前端类型检查与构建：

```text
npx tsc --noEmit  exit 0
npm run build     passed
```

前端单测：

```text
17 files passed, 113 tests passed
```

安全检查：

```text
Security scan passed: checked 868 tracked file(s), 0 issues found.
Data egress check passed: scanned 293 production Python file(s), no unapproved new egress or host.
```

浏览器联动：

```text
QP-020 列表、计数与标签使用同一生效状态
1 passed
```

浏览器用例验证了：

- 默认“有效期内 + 新触发”只显示一条新触发记录。
- 统计卡显示 1 条正式交易信号，并显示“其中新触发 1 条”。
- 列表总数与统计一致。
- 点击记录后，详情显示对应触发日。
- 切换到“已过有效期”后，行标签和详情均为“已过期”，不再显示“有效期内”。

对应日志：

- `after-backend-test.log`
- `after-related-backend-tests.log`
- `after-frontend-tsc.log`
- `after-frontend-build.log`
- `after-frontend-unit-tests.log`
- `after-frontend-signalTabs.log`
- `after-browser-signal-boundary.log`
- `security-scan.log`

## 验收判定

本次要求的“同一时间边界与筛选条件、列表与计数一致、前端标签正确、点击行回到触发时刻”已通过本地自动化和浏览器复测；真实本地库复跑为 `ACTIVE_OR_NEW = 0/0`。

当前工作树尚未发布到线上环境，因此没有用“线上已通过”替代本地结果。若交付流程要求线上复验，仍需在部署后对同一聚合口径再跑一次。
