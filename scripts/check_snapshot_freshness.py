#!/usr/bin/env python3
"""W3 看门狗：公开快照一旦过期就报警，而不是继续把它当「最新行情」。

线上公开站目前由 Cloudflare KV 快照驱动。定时任务漏跑时（实测过 07:30 班次缺失），
页面仍然 200、仍然「看起来有数据」——这正是规范禁止的「把过期当成功」。

用法：
    python3 scripts/check_snapshot_freshness.py [--max-age-hours 36] [--url ...]
退出码：0 = 新鲜；1 = 过期或取不到（必须报警）。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import datetime, timezone

# 本脚本不做网络请求：快照 JSON 由 CI 用 curl 取好后传入，避免新增出网面。


def _parse(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def evaluate_snapshot(
    headers: dict, payload: dict, *, max_age_hours: float, now: datetime | None = None
) -> dict:
    """Pure decision function so the freshness rule itself is testable offline."""
    clock = now or datetime.now(timezone.utc)
    generated = _parse(str(payload.get("snapshot_generated_at") or ""))
    if generated is None:
        return {"status": "NO_TIMESTAMP", "age_hours": None}
    age_hours = (clock - generated).total_seconds() / 3600.0
    status = "STALE" if age_hours > max_age_hours else "FRESH"
    return {"status": status, "age_hours": round(age_hours, 2)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="公开快照新鲜度看门狗")
    parser.add_argument("--input-json", required=True, help="公开站 /api/market/overview 的响应体")
    parser.add_argument("--max-age-hours", type=float, default=36.0)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    result: dict = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "UNKNOWN"}
    try:
        payload = json.loads(pathlib.Path(args.input_json).read_text(encoding="utf-8"))
    except Exception as exc:
        result.update({"status": "UNREADABLE", "detail": f"{type(exc).__name__}: {exc}"[:200]})
        print(f"[FAIL] 读不到快照 JSON：{result['detail']}")
        return 1
    headers: dict = {}
    status = 200

    generated = _parse(str(payload.get("snapshot_generated_at") or ""))
    age_hours = None
    if generated is not None:
        age_hours = (datetime.now(timezone.utc) - generated).total_seconds() / 3600.0
    result.update(
        {
            "http_status": status,
            "edge_fallback": headers.get("x-quantpilot-edge-fallback"),
            "data_stale_header": headers.get("x-quantpilot-data-stale"),
            "snapshot_generated_at": payload.get("snapshot_generated_at"),
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
            "max_age_hours": args.max_age_hours,
        }
    )

    if args.json_out:
        from pathlib import Path

        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    decision = evaluate_snapshot(headers, payload, max_age_hours=args.max_age_hours)
    result["status"] = decision["status"]
    if decision["status"] == "NO_TIMESTAMP":
        print(f"[FAIL] 快照没有 snapshot_generated_at，无法判断新鲜度（HTTP {status}）。")
        return 1
    if decision["status"] == "STALE":
        print(
            f"[FAIL] 公开快照已过期 {decision['age_hours']:.1f} 小时（上限 {args.max_age_hours:g}h）："
            f"生成于 {result['snapshot_generated_at']}。页面仍是 200，但这不是最新行情。"
        )
        return 1

    print(f"[PASS] 公开快照新鲜：{decision['age_hours']:.1f} 小时前生成（上限 {args.max_age_hours:g}h）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
