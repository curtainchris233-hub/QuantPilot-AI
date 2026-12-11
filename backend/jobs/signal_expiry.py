#!/usr/bin/env python3
"""S3-C2 每日信号过期任务：把过期 NEW/ACTIVE 信号持久化为 EXPIRED。

调度建议（由部署侧 cron/worker 调用，每日一次，建议各市场收盘后）：
    backend/.venv/bin/python -m jobs.signal_expiry

任务会：
1) 按信号所属市场当地交易日判断 `valid_until_date`；
2) 把过期 NEW/ACTIVE 统一改为 EXPIRED（只追加 expiry_sweep 明细，不删除/不改历史数值）；
3) 记录覆盖率（scanned/expired/remaining/by_market/by_classification）到
   `background_job_runs`（job_name=`signal_expiry`），便于健康检查。
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from database import SessionLocal

logger = logging.getLogger(__name__)


def run_daily_signal_expiry(
    *,
    now_utc: Optional[datetime] = None,
    record_run: bool = True,
) -> Dict[str, Any]:
    from engine.deployments.deployment_runner import expire_overdue_signals

    started = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        result = expire_overdue_signals(db, now_utc=now_utc)
    finally:
        db.close()
    if record_run:
        try:
            from services.realtime_monitor import record_job_run

            record_job_run(
                "signal_expiry",
                status="OK",
                started_at=started,
                scanned_count=int(result.get("scanned") or 0),
                events_created=int(result.get("expired") or 0),
                errors_count=0,
                summary=result,
                business_key=f"signal_expiry:{str(result.get('as_of_utc') or '')[:10]}",
            )
        except Exception as exc:  # pragma: no cover - telemetry must not break the sweep
            logger.warning("signal_expiry job run recording skipped: %s", exc)
    return result


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="每日信号过期任务")
    parser.add_argument("--json", action="store_true", help="print machine-readable result")
    parser.add_argument("--no-record", action="store_true", help="do not write background_job_runs")
    args = parser.parse_args(argv)
    result = run_daily_signal_expiry(record_run=not args.no_record)
    print(json.dumps(result, ensure_ascii=False, indent=1) if args.json else result)
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
