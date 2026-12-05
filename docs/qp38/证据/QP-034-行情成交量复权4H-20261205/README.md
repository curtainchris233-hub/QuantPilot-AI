# QP-034 行情、成交量、复权与 4 小时 K 线质量证据

生成日期：2026-12-05（Asia/Shanghai）

## 结论

QP-034 仍未通过。当前证据只保留聚合结论、来源授权状态、单位类别、布尔检查和原始文件哈希，不能作为正式验收通过。

- 目标矩阵共 800 个标的日、40 个标的。来源授权为：`AUTHORIZED=0`、`PROHIBITED=460`、`NOT_VERIFIED=340`。
- OHLCV 形状检查为 800 行通过、0 行失败；这只能证明形状规则，不能替代来源授权。
- 成交量单位矩阵失败：直接核验 3 行、未独立核验 777 行、隔离 20 行，`volume_unit_matrix_pass=false`。
- 4 小时正式验收阻塞：美股为 `PROHIBITED` 且仅部分通过，A 股与加密为 `NOT_VERIFIED`，港股为 `UNSUPPORTED`；没有用日线伪造 4 小时数据。
- 复权样例为 3/3 技术检查通过，但来源均为 `NOT_VERIFIED`。市场时钟为 10/10 通过。回测闸口包含 1 个合法对照和 5 个稳定拒绝。

## 4 小时时间合同修复（仍不解除授权阻塞）

本轮修复了“K 线已收盘但不可用”仍被错误接纳的问题，并补齐真实时间字段：

- 60 分钟源 K 线可携带 `bar_start_utc`、`bar_end_utc`、`available_at_utc` 三字段；三字段必须同时存在，且起点与时间戳一致、结束晚于起点、可用时间不早于结束。
- 严格校验器使用显式结束时间判断是否收盘，不再一律按时间戳加 60 分钟或 4 小时推断。
- 4 小时聚合使用最后一个源 K 线的真实结束时间，并等待全部源 K 线的 `available_at_utc` 最大值；尚未可用时返回 `BAR_NOT_AVAILABLE`，不提前发出。
- A 股 Tencent 收盘标签 `15:00` 会还原为 `14:00–15:00` 的源 K 线，并在 15:00 当时可用，不会误等到 16:00。
- OKX、Binance、Yahoo 与 yfinance 的分钟 K 线补齐显式起止/可用时间；美股最后 30 分钟桶按真实 16:00 收盘判断。
- 本地存储对 4 小时行强制要求完整显式时间合同；`cutoff_ts` 改用 `available_at_utc` 过滤；快照摘要包含可用时间，可用时间修正会生成新版本。
- 金标准反例覆盖：部分字段、起点错配、结束不晚于起点、可用早于结束、4 小时缺显式结束、聚合等待最新可用时间、A 股 15:00 边界。

定向证据：`four-hour-contract-tests.log`，13 项真实测试通过。该修复提高时间语义正确性，但**不能替代**来源授权和质量矩阵，因此 QP-034 仍为未通过。

## 脱敏说明

- 逐标的日的 OHLCV 矩阵、原始提供方 60 分钟样本、成交量/成交额报价、复权事件前后价格以及 4 小时首尾 OHLCV 样本均已移除。
- `daily-matrix-summary.json` 只保留矩阵聚合；`offline-audit-inputs.json` 只保留样本元数据与哈希；`volume-unit-reconciliation.json` 和 `adjustment-cases.json` 只保留状态与布尔检查。
- `raw-source-manifest.json` 记录被删除或改写的原始文件相对路径、文件大小和 SHA-256，用于追溯，不包含市场数值。
- `audit-run.stdout.json` 已改为说明性占位记录；旧 stdout 已过期且曾包含开发机路径，不再作为权威结果。
- `audit-summary.json` 使用 QP-034 证据 schema 2，并包含机器可读绑定。源码树当前未清洁，因此绑定明确标记为初步绑定；最终提交后必须重新生成绑定与摘要。

## 门禁

当前门禁按设计必须失败，且不是格式失败：

- 授权行数为 0，低于正式要求。
- 禁止来源行数为 460，未核验来源行数为 340。
- 成交量单位矩阵失败，且仍有 777 行未独立核验、20 行隔离。
- 四个市场的 4 小时正式验收未全部达到 `OK/AUTHORIZED`。
- 当前绑定来自未清洁源码树，在最终提交重建前也不能通过。

## 文件

- `audit-summary.json`：权威聚合结论、验收边界和源码绑定。
- `daily-matrix-summary.json`：矩阵聚合，不含逐行数值。
- `volume-unit-reconciliation.json`：单位案例状态与布尔检查。
- `adjustment-cases.json`：复权案例状态与布尔检查。
- `four-hour-results.json`：四市场状态、计数和跳过原因码。
- `offline-audit-inputs.json`：离线样本元数据与原始哈希。
- `market-clock-scenarios.json`：市场时钟汇总。
- `backtest-rejection-cases.json`：回测拒绝原因码。
- `raw-source-manifest.json`：原始证据文件哈希清单。
- `audit-run.stdout.json`：过期 stdout 的脱敏占位记录。
- `four-hour-contract-tests.log`：4 小时显式时间合同与边界反例测试记录。
- `pytest.log`、`security-scan.log`：不含市场数据的运行记录。
- `commands.md`：审计、脱敏、测试、门禁和校验命令。
- `SHA256SUMS`：覆盖本目录除自身外的全部文件。

## 校验

```bash
python3 scripts/qp034_redact_evidence.py \
  --evidence-root "$EVIDENCE" \
  --repo-root "$REPO_ROOT" \
  --check

cd "$EVIDENCE"
shasum -a 256 -c SHA256SUMS
```

重建摘要使用以下命令。完成后应逐项显示 `OK`。

```bash
cd "$EVIDENCE"
python3 - <<'PY'
from hashlib import sha256
from pathlib import Path

root = Path(".")
files = sorted(
    (path for path in root.rglob("*") if path.is_file() and path.name != "SHA256SUMS"),
    key=lambda path: path.relative_to(root).as_posix(),
)
with (root / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as handle:
    for path in files:
        handle.write(
            f"{sha256(path.read_bytes()).hexdigest()}  "
            f"{path.relative_to(root).as_posix()}\n"
        )
PY
shasum -a 256 -c SHA256SUMS
```
