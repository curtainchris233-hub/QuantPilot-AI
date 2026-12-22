#!/usr/bin/env python3
"""启动或查看第 11 阶段的美元影子账户。只登记上游已完成的当次影子成交，不生成订单或模拟撮合。

手工登记没有策略归因证明，始终标为 UNATTRIBUTED。验真天数只读六表账本已有的严格归因记录。
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import sys
from zoneinfo import ZoneInfo

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

BOOK = "SHADOW_VIRTUAL"
DEFAULT_CASH = 100_000.0


def _now_utc():
    return datetime.now(timezone.utc)


def _parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--db-path", type=Path, help="默认使用工作台本地数据库")
    parser.add_argument("--account-id", type=str.strip, default="s11-shadow-usd")
    parser.add_argument("--initial-cash", type=float, help="仅新建时设置，默认 100000 美元")
    parser.add_argument("--currency", type=str.upper, choices=("USD",), default="USD")
    parser.add_argument("--dry-run", action="store_true", help="只显示计划，不打开数据库")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="只读查询，不建库、不迁移")
    action.add_argument("--record-shadow-order", action="store_true",
                        help="只登记当前美股交易时段内已成交的影子订单，不能指定历史时间")
    parser.add_argument("--execution-origin", type=str.upper, default="FORWARD", choices=("FORWARD",),
                        help="只接受 FORWARD，禁止 BACKFILL 和 REPLAY")
    parser.add_argument("--external-fill-id", type=str.strip, help="上游成交编号，同一笔重试请沿用原编号")
    parser.add_argument("--symbol", type=str.strip)
    parser.add_argument("--side", type=str.upper, choices=("BUY", "SELL"))
    parser.add_argument("--quantity", type=float)
    parser.add_argument("--fill-price", type=float)
    parser.add_argument("--fee", type=float, help="上游实际成交费用，免佣时显式传 0")
    args = parser.parse_args(argv)
    if not args.account_id:
        parser.error("账户编号不能为空")
    if args.initial_cash is not None and (not math.isfinite(args.initial_cash) or args.initial_cash < 0):
        parser.error("初始现金须为有限非负数")
    fields = ("external_fill_id", "symbol", "side", "quantity", "fill_price", "fee")
    if args.record_shadow_order:
        missing = ["--" + k.replace("_", "-") for k in fields if getattr(args, k) in (None, "")]
        if missing:
            parser.error("登记影子成交还需提供 " + ", ".join(missing))
        if (not all(map(math.isfinite, (args.quantity, args.fill_price, args.fee)))
                or args.quantity <= 0 or args.fill_price <= 0 or args.fee < 0):
            parser.error("成交数量和价格须为正数，费用须为非负数")
    elif any(getattr(args, k) is not None for k in fields):
        parser.error("成交参数仅用于 --record-shadow-order")
    return args


def _open_ledger(args):
    from sqlalchemy import create_engine
    from config import settings, sqlite_url_for_path

    path = args.db_path
    if path is None:
        from sqlalchemy.engine import make_url
        url = make_url(settings.DATABASE_URL)
        if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
            raise ValueError("请用 --db-path 指定本地 SQLite 文件")
        path = Path(url.database)
    path = path.expanduser().resolve()

    # database imports can auto-migrate the default file. This CLI owns a separate,
    # explicitly targeted connection and must not touch a second ledger.
    original_url = settings.DATABASE_URL
    try:
        if "database" not in sys.modules:
            settings.DATABASE_URL = "sqlite:///:memory:"
        import database
    finally:
        settings.DATABASE_URL = original_url

    if args.status:
        if not path.is_file():
            return None
        return create_engine("sqlite://", creator=lambda: sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))
    url = sqlite_url_for_path(path)
    database.run_alembic_upgrade_safe(db_url=url)
    return database._create_configured_engine(url)[0]


def _account(engine, args, now):
    from sqlalchemy import inspect, select
    from models.v2_ledger import Account

    with engine.begin() as conn:
        if args.status and not inspect(conn).has_table(Account.__tablename__):
            return None, False
        if not args.status:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        row = conn.execute(select(Account.__table__).where(Account.account_id == args.account_id)).mappings().first()
        if row:
            if row["book_type"] != BOOK or row["base_currency"] != args.currency or row["live_execution_locked_off"] != 1:
                raise ValueError("已有账户的账本类型、币种或实盘锁不符，不能复用")
            if args.initial_cash is not None and row["initial_cash"] != args.initial_cash:
                raise ValueError("已有账户初始资金不一致，不能重置")
            return row, False
        if args.status:
            return None, False
        cash = DEFAULT_CASH if args.initial_cash is None else args.initial_cash
        stamp = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        values = dict(account_id=args.account_id, book_type=BOOK, base_currency=args.currency,
                      initial_cash=cash, cash_balance=cash, live_execution_locked_off=1,
                      created_at_utc=stamp, updated_at_utc=stamp)
        conn.execute(Account.__table__.insert().values(**values))
        return values, True


def _session(stamp):
    from services.market_calendar import CALENDAR_MODE_EXCHANGE, MARKET_TZ, _session_bounds_utc

    day = stamp.astimezone(ZoneInfo(MARKET_TZ["US"])).date()
    start, _, _, close, _, mode = _session_bounds_utc("US", day)
    if mode != CALENDAR_MODE_EXCHANGE:
        raise ValueError("交易日历无法核实，暂停登记和计日")
    if start and close and start <= stamp <= close:
        return day, close
    return None


def _record(engine, args, account, now):
    from sqlalchemy import select
    from data_gateway.symbols import resolve_bar_instrument_meta
    from models.v2_ledger import LedgerFill
    from trading.ledger_v2 import record_fill

    meta = resolve_bar_instrument_meta(args.symbol)
    if meta["market_code"] != "US" or meta["asset_type"] != "equity":
        raise ValueError("本账户仅登记美元美股或 ETF")
    with engine.connect() as conn:
        prior = conn.scalar(select(LedgerFill.filled_at_utc).where(
            LedgerFill.account_id == args.account_id, LedgerFill.external_fill_id == args.external_fill_id,
        ))
    # A retry reuses the original timestamp. record_fill compares the full payload,
    # including origin and attribution, before returning the original fill ID.
    if prior is None and (now < datetime.fromisoformat(account["created_at_utc"]) or not _session(now)):
        raise ValueError("当前不在账户启用后的美股交易时段，禁止补录历史成交")
    return record_fill(
        engine, account_id=args.account_id, required_book_type=BOOK, symbol=meta["canonical"],
        side=args.side, quantity=args.quantity, fill_price=args.fill_price, fee=args.fee,
        external_fill_id=args.external_fill_id, filled_at_utc=prior or now.isoformat(),
        execution_origin="FORWARD", attribution_status="UNATTRIBUTED",
    )


def _progress(engine, account, now):
    from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
    from trading.ledger_v2 import select_forward_shadow_fills

    days = defaultdict(set)
    if account:
        created = datetime.fromisoformat(account["created_at_utc"])
        for fill in select_forward_shadow_fills(engine, account_id=account["account_id"]):
            stamp = datetime.fromisoformat(fill["filled_at_utc"])
            if not created <= stamp <= now:
                continue
            session = _session(stamp)
            if session and session[1] <= now:
                days[fill["strategy_snapshot_id"]].add(session[0])
    by_snapshot = {key: len(value) for key, value in days.items()}
    # Never pool days across strategy snapshots or infer closed trades from raw fills.
    completed = max(by_snapshot.values(), default=0)
    required = DEFAULT_FROZEN_THRESHOLDS["min_shadow_days"]
    return {
        "forward_trading_days_completed": completed,
        "forward_trading_days_required": required,
        "calendar_progress": f"{completed}/{required}",
        "completed_days_by_snapshot": by_snapshot,
        "min_closed_trades": DEFAULT_FROZEN_THRESHOLDS["min_shadow_trades"],
        "validation": "NOT_EVALUATED",
    }


def _run(args):
    report = {"account_id": args.account_id, "book_type": BOOK, "currency": args.currency}
    if args.dry_run:
        action = "STATUS" if args.status else ("RECORD_FORWARD" if args.record_shadow_order else "INIT_OR_RESUME")
        if args.record_shadow_order:
            report.update(execution_origin="FORWARD", attribution_status="UNATTRIBUTED")
        return {**report, "dry_run": True, "action": action}
    engine = _open_ledger(args)
    try:
        now = _now_utc()
        account, created = _account(engine, args, now) if engine is not None else (None, False)
        report["account_status"] = "CREATED" if created else ("EXISTING" if account else "NOT_STARTED")
        if account:
            report["live_execution_locked_off"] = account["live_execution_locked_off"]
            report["initial_cash"] = account["initial_cash"]
            if args.record_shadow_order:
                report["fill_id"] = _record(engine, args, account, now)
                report.update(execution_origin="FORWARD", attribution_status="UNATTRIBUTED")
        report.update(_progress(engine, account, now))
        return report
    finally:
        if engine is not None:
            engine.dispose()


def main(argv=None):
    args = _parse(argv)
    try:
        result = _run(args)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
