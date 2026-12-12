#!/usr/bin/env bash
# W2/Q06：双引擎一致性比对（边缘 JS 引擎 vs Python 后端）。
#
# 同一组输入分别打两边，比较总收益、最大回撤、成交笔数。差异必须在容差内，
# 否则不允许把 PUBLIC_BACKEND_COMPUTE 打开——两个引擎给出两个答案就是不能切换的理由。
#
# 用法：
#   EDGE_URL=https://quantpilot-web.../api/backtest/run \
#   BACKEND_URL=https://quantpilot-backend.../api/backtest/run \
#   BACKEND_SECRET=<INTERNAL_SERVICE_SECRET> \
#   bash scripts/verify_engine_parity.sh
#
# 后端需要网关密钥；本地没有该密钥时脚本会如实报 NOT_COMPARABLE，不伪造通过。
set -uo pipefail

EDGE_URL="${EDGE_URL:-https://quantpilot-web.curtainchris233.workers.dev/api/backtest/run}"
BACKEND_URL="${BACKEND_URL:-https://quantpilot-backend-production.up.railway.app/api/backtest/run}"
BODY="${BODY:-{\"symbol\":\"NVDA\",\"strategy_id\":\"tsmom_vol_target\",\"period\":\"1y\"}}"
TOL="${TOL:-0.01}"

tmp_edge="$(mktemp)"; tmp_backend="$(mktemp)"
trap 'rm -f "$tmp_edge" "$tmp_backend"' EXIT

code_edge=$(curl -sS -m 60 -o "$tmp_edge" -w '%{http_code}' -X POST "$EDGE_URL" -H 'content-type: application/json' -d "$BODY")
if [[ -n "${BACKEND_SECRET:-}" ]]; then
  code_backend=$(curl -sS -m 60 -o "$tmp_backend" -w '%{http_code}' -X POST "$BACKEND_URL" \
    -H 'content-type: application/json' \
    -H "X-QuantPilot-Service-Secret: ${BACKEND_SECRET}" \
    -H 'X-QuantPilot-User-Role: public' -d "$BODY")
else
  code_backend=$(curl -sS -m 60 -o "$tmp_backend" -w '%{http_code}' -X POST "$BACKEND_URL" -H 'content-type: application/json' -d "$BODY")
fi

echo "edge   HTTP $code_edge"
echo "backend HTTP $code_backend"

if [[ "$code_backend" != "200" ]]; then
  echo "结论：NOT_COMPARABLE —— 后端未返回 200（多是缺少网关密钥或服务未部署该提交）。"
  echo "      这不等于通过；请在有 BACKEND_SECRET 的环境（CI）重跑。"
  exit 2
fi
if [[ "$code_edge" != "200" ]]; then
  echo "结论：NOT_COMPARABLE —— 边缘未返回 200。"
  exit 2
fi

python3 - "$tmp_edge" "$tmp_backend" "$TOL" <<'PY'
import json, sys
edge = json.load(open(sys.argv[1]))
backend = json.load(open(sys.argv[2]))
tol = float(sys.argv[3])

def pick(payload, *keys):
    for key in keys:
        if isinstance(payload, dict) and key in payload and payload[key] is not None:
            return payload[key]
    return None

fields = {
    "total_return_pct": ("total_return_pct", "total_return", "return_pct"),
    "max_drawdown_pct": ("max_drawdown_pct", "max_drawdown", "max_dd_pct"),
    "trades": ("trade_count", "trades", "total_trades"),
}
diffs, unexplained = [], []
for name, keys in fields.items():
    a, b = pick(edge, *keys), pick(backend, *keys)
    if a is None or b is None:
        unexplained.append(f"{name}: 一侧缺失（edge={a} backend={b}）")
        continue
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if abs(float(a) - float(b)) > tol:
            diffs.append(f"{name}: edge={a} backend={b} 差 {abs(a-b):.4f} > {tol}")
    elif str(a) != str(b):
        diffs.append(f"{name}: edge={a} backend={b}")

for line in diffs:
    print("DIFF", line)
for line in unexplained:
    print("MISS", line)

if unexplained:
    print("结论：NOT_COMPARABLE —— 关键字段缺失，无法判断一致性。")
    sys.exit(2)
if diffs:
    print("结论：FAIL —— 两个引擎给出不同答案，必须先解释差异再切换。")
    sys.exit(1)
print("结论：PASS —— 关键指标在容差内一致，可以进入切换验证。")
PY
