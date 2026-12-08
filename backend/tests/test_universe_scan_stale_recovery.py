"""扫描记录不能永远停在 RUNNING：崩溃留下的孤儿记录要能被判失败。"""

from __future__ import annotations

from datetime import datetime, timedelta

import database
from models.universe_scan import UniverseScanRun
from services.universe_scan import _fail_stale_scan_runs


def _run(
    run_id: str,
    *,
    status: str,
    created_at: datetime,
    idem: str | None = None,
    heartbeat_at: datetime | None = None,
) -> UniverseScanRun:
    return UniverseScanRun(
        run_id=run_id,
        idempotency_key=idem,
        scope_type="all_watchlist",
        scope_key="all",
        status=status,
        stage="QUOTES" if status == "RUNNING" else "FAILED",
        created_at=created_at,
        heartbeat_at=heartbeat_at,
    )


def test_stale_running_runs_are_failed_and_fresh_ones_kept():
    database.init_db()
    db = database.SessionLocal()
    now = datetime.utcnow()
    try:
        db.query(UniverseScanRun).filter(UniverseScanRun.run_id.in_(["stale-1", "fresh-1", "keep-1", "active-1"])).delete()
        db.add_all(
            [
                _run("stale-1", status="RUNNING", created_at=now - timedelta(hours=7)),
                _run("fresh-1", status="RUNNING", created_at=now - timedelta(minutes=5)),
                # 已经跑了 7 小时但心跳正常：长期任务不能被误杀
                _run(
                    "active-1",
                    status="RUNNING",
                    created_at=now - timedelta(hours=7),
                    heartbeat_at=now - timedelta(minutes=1),
                ),
                _run("keep-1", status="RUNNING", created_at=now - timedelta(hours=8), idem="keep-key"),
            ]
        )
        db.commit()

        changed = _fail_stale_scan_runs(db, exclude_idempotency_key="keep-key", now=now)
        assert changed == 1

        rows = {r.run_id: r for r in db.query(UniverseScanRun).filter(UniverseScanRun.run_id.in_(["stale-1", "fresh-1", "keep-1", "active-1"])).all()}
        assert rows["stale-1"].status == "FAILED"
        assert rows["stale-1"].finished_at is not None
        assert "STALE_ABANDONED" in (rows["stale-1"].last_error or "")
        # 新鲜的在跑记录不能被误杀
        assert rows["fresh-1"].status == "RUNNING"
        assert rows["active-1"].status == "RUNNING"  # 心跳新鲜，不误杀
        # 当前幂等键对应的记录交给执行器重跑，不在清理里
        assert rows["keep-1"].status == "RUNNING"
    finally:
        db.query(UniverseScanRun).filter(UniverseScanRun.run_id.in_(["stale-1", "fresh-1", "keep-1", "active-1"])).delete()
        db.commit()
        db.close()
