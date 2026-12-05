# QP-034 复现与脱敏命令

所有本地数据库和 Parquet 目录通过环境变量传入，不写入证据目录。审计本身为只读，离线样本用于个人研究；禁止把 Yahoo/yfinance 重新引入正式验收。

```bash
: "${REPO_ROOT:?set REPO_ROOT to the repository root}"
cd "$REPO_ROOT"

export EVIDENCE="$REPO_ROOT/docs/qp38/证据/QP-034-行情成交量复权4H-20261205"
: "${QP034_DB:?set QP034_DB to the read-only database path}"
: "${QP034_PARQUET_ROOT:?set QP034_PARQUET_ROOT to the Parquet snapshot root}"

backend/.venv/bin/python scripts/qp034_quality_audit.py \
  --db "$QP034_DB" \
  --parquet-root "$QP034_PARQUET_ROOT" \
  --out "$EVIDENCE" \
  > "$EVIDENCE/audit-run.stdout.json" 2>&1

python3 scripts/qp034_redact_evidence.py \
  --evidence-root "$EVIDENCE" \
  --repo-root "$REPO_ROOT"

cd backend
.venv/bin/python -m pytest \
  tests/test_qp034_evidence_redaction.py \
  tests/test_qp034_market_data_quality.py \
  tests/test_qp030_release_contract.py::test_qp034_current_failure_blocks_release \
  -q

cd "$REPO_ROOT"
find "$EVIDENCE" -type f -name '*.json' -print0 \
  | xargs -0 -n1 jq -e . >/dev/null

RELEASE_COMMIT="$(jq -r '.binding.release_commit' "$EVIDENCE/audit-summary.json")"
SOURCE_DIGEST="$(jq -r '.binding.source_digest' "$EVIDENCE/audit-summary.json")"

set +e
backend/.venv/bin/python scripts/qp030_release_contract.py qp034-gate \
  --evidence "$EVIDENCE/audit-summary.json" \
  --repo-root "$REPO_ROOT" \
  --release-commit "$RELEASE_COMMIT" \
  --source-digest "$SOURCE_DIGEST"
GATE_STATUS=$?
set -e
test "$GATE_STATUS" -ne 0

python3 scripts/qp034_redact_evidence.py \
  --evidence-root "$EVIDENCE" \
  --repo-root "$REPO_ROOT" \
  --check

cd "$EVIDENCE"
shasum -a 256 -c SHA256SUMS
```

## 最终提交后的绑定重建

最终提交必须包含本次源码、脱敏脚本、测试和证据。工作树清洁后重新运行脱敏脚本，使 `binding.source_files_clean=true`、`binding.preliminary=false`；如果质量结论仍未满足，门禁仍必须失败。

```bash
cd "$REPO_ROOT"
python3 scripts/qp034_redact_evidence.py \
  --evidence-root "$EVIDENCE" \
  --repo-root "$REPO_ROOT" \
  --release-commit "$(git rev-parse HEAD)"

cd "$EVIDENCE"
shasum -a 256 -c SHA256SUMS
```
