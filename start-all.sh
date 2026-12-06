#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
python="$repo_root/backend/.venv/bin/python"
if [[ ! -x "$python" ]]; then
    printf '请先按 README 安装后端依赖：缺少 backend/.venv/bin/python。\n' >&2
    exit 1
fi

exec "$python" "$repo_root/scripts/run_local.py" "$@"
