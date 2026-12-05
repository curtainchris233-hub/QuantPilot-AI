# QP-035 固定时点发布门禁

- 执行时间：2026-12-05 22:50（北京时间）
- 源码提交：`1d2f7770e0a5494e6cca983317d037de5f207eaa`
- 门禁版本：`QP035_PIT_RELEASE_V1`
- 固定用例：12，通过：12，失败：0
- 稳定摘要：`6142eec59ccb3b4582acd0bb12488506dcc78ce434182e780bd05aea332ece31`
- 同一进程连续执行两次，摘要完全一致；摘要不包含执行时间等易变字段。
- 专项回归：`21 passed, 10 deselected`

## 已实际执行的固定时点用例

| 用例 | 结果 |
|---|---|
| 隔夜/盘后财报 `OVERNIGHT_EARNINGS` | 通过 |
| 时区边界 `TIMEZONE_BOUNDARY` | 通过 |
| 迟报 `LATE_FILING` | 通过 |
| 后续修订 `LATER_REVISION` | 通过 |
| 跨节假日 `HOLIDAY_GAP` | 通过 |
| 指数成员变更 `INDEX_MEMBERSHIP` | 通过 |
| 行业变更 `INDUSTRY_CHANGE` | 通过 |
| 退市 `DELISTING` | 通过 |
| 估值缺失 `MISSING_VALUATION` | 通过 |
| Form 4 / 13F 披露 `FORM4_13F_DISCLOSURE` | 通过 |
| 宏观修订 `MACRO_REVISION` | 通过 |
| 未来泄露审计与确定性 `FUTURE_AUDIT_DETERMINISM` | 通过 |

## 失败时的发布阻断

故障注入把门禁强制改为失败后，以下路径均拒绝执行，测试库没有新增影子会话或模拟成交：

- 统一策略引擎：创建、恢复为 `RUNNING`、手动推进、自动盘推进。
- 默认影子盘初始化与影子赛马场晋级。
- Copilot 发布：在创建策略版本之前拒绝，不产生孤儿版本。
- 策略实验室晋级。
- 旧影子盘：创建、恢复为 `RUNNING`、单会话推进、全部会话推进、`GRADUATED` 状态转换。
- 实盘审批：在读取或修改策略版本之前拒绝，不产生 `APPROVED_LIVE`。
- 系统默认影子舰队：在任何策略版本或部署写入前拒绝；独立复核确认数据库计数 `(versions, deployments)=(0,0) → (0,0)`，没有孤儿版本。
- 影子竞技场 API：门禁拒绝映射为 HTTP 400 `ARENA_GOVERNANCE_DENIED`，不再返回 500。
- API 将门禁拒绝映射为 HTTP 400，不以 500 或静默成功返回。

独立故障注入把固定用例 `FORM4_13F_DISCLOSURE` 强制失败后，门禁从 `12/12` 变为 `11/12` 并拒绝发布；上述四条补充路径均实际抛出门禁错误，API 返回 400。2026-12-05 复验后 `-k qp035` 为 `21 passed, 10 deselected`。

## 证据与边界

- 自动测试：`backend/tests/test_qp011_022_035_strategy_truth.py`
- 门禁实现：`backend/data_gateway/pit_release_gate.py`
- 机器可读摘要：`gate-summary.json`
- 本地源码与测试已通过；本批次尚未合并部署，因此 QP-035 仍为“进行中”，不能写成线上通过。
- 跨页面真实投研数据展示与生产端到端复验仍待当前提交部署后完成。
