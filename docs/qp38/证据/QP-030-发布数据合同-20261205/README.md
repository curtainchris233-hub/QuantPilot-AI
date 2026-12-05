# QP-030 发布数据合同证据

记录时间：2026-12-05（北京时间）

## 结论

QP-030 **尚未通过**。本目录保留的是一次发布前只读基线、脱敏后的聚合指标，以及
发布合同的离线合成回归结果；没有本次代码发布后的线上快照，也没有管理员授权快照。

旧版只读基线捕获了完整的匿名响应正文。由于当时的 `/api/engine/universes` 仍可能
向匿名请求返回个人自选内容，这份原始快照不能进入公开仓库。原始文件已移出仓库，
当前只保留不含个人自选、分组名称、成员代码的值级聚合、响应哈希和 HTTP 状态。
公开自选样例需要在身份隔离修复部署后重新抓取；在此之前不能把旧计数当成公开样例，
也不能把本目录当成 QP-030 已通过的证据。

## 发布前基线

- 基线文件：`live-baseline-aggregates.json`
- 采集时间：`2026-12-05T00:36:55.514090+00:00`
- 线上地址：`https://quantpilot-ai-rust.vercel.app`
- 规范化聚合指标：179 个
- 响应记录：14 个，仅保留资源、路径、HTTP 状态、正文 SHA-256 和字节数
- 原始正文：0 份
- 原始文本摘录：0 份
- 个人自选/分组指标：0 个

六个管理员专属接口在匿名身份下均返回 `403 ADMIN_ROLE_REQUIRED`，没有用 0、样例
数据或本地值补齐，均按未验证处理。发布前线上仍有 `data_feeds=degraded` 与
`background_scan=stale`；它们只作为发布前后不得新增故障的基线，不代表这两项已经通过。

## 离线合同回归

以下文件全部是合成夹具，不代表线上目录或线上发布：

- `fixture-before-catalog-721.json`：发布前合成夹具。
- `fixture-after-catalog-32.json`：获批目录重置后的合成夹具，公开样例固定为 32/6。
- `fixture-history-drop.json`：目录重置但正式信号历史下降的合成夹具。
- `fixture-new-bad-subsystem.json`：目录重置但数据库子系统新增故障的合成夹具。

实际退出码：

| 场景 | 证据 | 退出码 | 结论 |
|---|---|---:|---|
| 获批 721→32，管理员项仍未验证 | `privacy-reset-exception-report.json` | 2 | `PARTIAL`，不得写成通过 |
| 未获批 721→32 | `privacy-reset-without-approval-report.json` | 1 | `FAIL`，目录下降被拒绝 |
| 获批目录重置但历史下降 | `other-decline-with-exception-report.json` | 1 | `FAIL`，隐私例外不能掩盖历史下降 |
| 获批目录重置但新增子系统故障 | `new-bad-subsystem-report.json` | 1 | `FAIL`，不能掩盖新故障 |

合同专项测试 `backend/tests/test_qp030_release_contract.py` 12 项通过，原始输出见
`contract-tests.log`，退出码见 `contract-tests-exit.txt`。

## 证据边界

- 本目录不是发布后验收记录，不能证明 QP-030 完成。
- 合成夹具中的 32/6 是测试值，不是线上数据。
- 真实线上发布必须重新抓取发布前、发布后两份快照，并确认公开接口只返回授权样例；
  管理员字段仍必须保持未验证，除非使用真实授权会话完成快照。
- 发布后任一计数下降、冻结字段消失、覆盖接口返回逐条标的或任一子系统新增坏项，
  都必须阻止发布并回退。

## 复跑

```bash
QP_PRIVACY_CATALOG_RESET_APPROVED=1 backend/.venv/bin/python \
  scripts/qp030_release_contract.py compare \
  --before 'docs/qp38/证据/QP-030-发布数据合同-20261205/fixture-before-catalog-721.json' \
  --after 'docs/qp38/证据/QP-030-发布数据合同-20261205/fixture-after-catalog-32.json'

backend/.venv/bin/python -m pytest -q -o addopts='' \
  backend/tests/test_qp030_release_contract.py
```
