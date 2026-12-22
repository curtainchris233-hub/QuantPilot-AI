"""Portfolio aggregation with isolated account books."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy

from . import _service, common, serialization
from .common import SessionLocal, _classify_account_book, _parse_json, ensure_trading_tables
from .manual_reconciliation import reconcile_manual_ledger_account
from .serialization import _safe_account_failure, _serialize_account
from .snapshots import _local_paper_snapshot_is_stale, _persist_snapshot


def get_aggregated_portfolio() -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _service(common)._ensure_defaults(db)
        accounts = (
            db.query(BrokerAccount)
            .filter(BrokerAccount.status != "ARCHIVED")
            .order_by(BrokerAccount.is_default.desc(), BrokerAccount.id.asc())
            .all()
        )
        totals_by_currency: Dict[str, Dict[str, float]] = {}
        all_positions: List[Dict[str, Any]] = []
        account_cards: List[Dict[str, Any]] = []
        account_errors: List[Dict[str, Any]] = []
        available_accounts_count = 0

        book_buckets: Dict[str, Dict[str, Any]] = {
            "local_paper": {
                "book_type": "local_paper",
                "label_zh": "本地模拟盘（虚拟资金）",
                "is_simulated": True,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
            },
            "manual_imported": {
                "book_type": "manual_imported",
                "label_zh": "手工录入 / CSV 导入实盘账本",
                "is_simulated": False,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
                "unvalued_positions": [],
            },
            "read_only_external": {
                "book_type": "read_only_external",
                "label_zh": "外部只读券商同步账本",
                "is_simulated": False,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
            },
        }

        def _accumulate_currency_totals(
            target: Dict[str, Dict[str, float]],
            ccy_code: str,
            *,
            total_equity: float,
            available_cash: float,
            holdings_value: float,
            unrealized_pnl: float,
        ) -> None:
            b = target.setdefault(
                ccy_code,
                {"total_equity": 0.0, "available_cash": 0.0, "holdings_value": 0.0, "unrealized_pnl": 0.0},
            )
            b["total_equity"] = round(b["total_equity"] + float(total_equity), 4)
            b["available_cash"] = round(b["available_cash"] + float(available_cash), 4)
            b["holdings_value"] = round(b["holdings_value"] + float(holdings_value), 4)
            b["unrealized_pnl"] = round(b["unrealized_pnl"] + float(unrealized_pnl), 4)

        for acct in accounts:
            book_type, book_label_zh = _classify_account_book(acct)
            target_book_key = (
                book_type if book_type in book_buckets else "read_only_external"
            )
            try:
                snap = (
                    db.query(AccountSnapshot)
                    .filter_by(account_id=acct.id)
                    .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                    .first()
                )
                if acct.broker == "local_paper" and (
                    snap is None or _local_paper_snapshot_is_stale(db, acct, snap)
                ):
                    adapter = _service(common)._build_adapter(acct)
                    snap = _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
                elif acct.broker == "manual_imported" and snap is None:
                    rec = reconcile_manual_ledger_account(
                        int(acct.id),
                        persist_snapshot=True,
                        fetch_market_prices=False,
                    )
                    snap = (
                        db.query(AccountSnapshot)
                        .filter_by(account_id=acct.id)
                        .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                        .first()
                    )
                    if rec.get("unvalued_positions"):
                        book_buckets["manual_imported"]["unvalued_positions"].extend(
                            [{**u, "account_id": int(acct.id), "account_name": acct.name} for u in rec["unvalued_positions"]]
                        )
            except Exception as exc:
                try:
                    db.rollback()
                except Exception:
                    pass
                failure = _safe_account_failure(acct, exc)
                account_errors.append(failure)
                card = _serialize_account(acct, None)
                card["data_status"] = "UNAVAILABLE"
                card["status"] = "ERROR"
                card["error"] = failure
                account_cards.append(card)
                book_buckets[target_book_key]["accounts"].append(card)
                book_buckets[target_book_key]["accounts_count"] += 1
                continue

            card = _serialize_account(acct, snap)
            card["data_status"] = "AVAILABLE" if snap is not None else "UNAVAILABLE"
            card["error"] = None

            if snap is None:
                failure = {
                    "account_id": int(acct.id),
                    "broker": acct.broker,
                    "code": "NO_SNAPSHOT",
                    "message": "账户尚无已同步快照，未计入组合汇总。",
                }
                card["error"] = failure
                account_errors.append(failure)
                account_cards.append(card)
                book_buckets[target_book_key]["accounts"].append(card)
                book_buckets[target_book_key]["accounts_count"] += 1
                continue

            available_accounts_count += 1
            account_cards.append(card)
            book_buckets[target_book_key]["accounts"].append(card)
            book_buckets[target_book_key]["accounts_count"] += 1

            ccy = snap.base_currency or "USD"
            _accumulate_currency_totals(
                book_buckets[target_book_key]["totals_by_currency"],
                ccy,
                total_equity=float(snap.total_equity),
                available_cash=float(snap.available_cash),
                holdings_value=float(snap.holdings_value),
                unrealized_pnl=float(snap.unrealized_pnl),
            )
            # Manual imported real-money books are NEVER silently mixed into simulated local_paper headline totals.
            if book_type != "manual_imported":
                _accumulate_currency_totals(
                    totals_by_currency,
                    ccy,
                    total_equity=float(snap.total_equity),
                    available_cash=float(snap.available_cash),
                    holdings_value=float(snap.holdings_value),
                    unrealized_pnl=float(snap.unrealized_pnl),
                )

            for pos in _parse_json(snap.positions_json, []):
                enriched_pos = {
                    **pos,
                    "account_id": acct.id,
                    "account_name": acct.name,
                    "broker": acct.broker,
                    "environment": acct.environment,
                    "book_type": book_type,
                    "book_label_zh": book_label_zh,
                }
                book_buckets[target_book_key]["positions"].append(enriched_pos)
                if book_type == "manual_imported" and pos.get("valuation_status") == "UNVALUED":
                    book_buckets["manual_imported"]["unvalued_positions"].append(enriched_pos)
                all_positions.append(enriched_pos)

        pending_confirm_count = db.query(ExecutionOrder).filter_by(status="PENDING_CONFIRM").count()
        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        from services.deployment_ledger import (
            DEPLOYMENT_LEDGER_SOURCE,
            LEGACY_SIMULATED_ACCOUNT_SOURCE,
            get_fleet_ledger,
        )

        fleet = get_fleet_ledger(db=db)
        legacy_broker_totals = totals_by_currency
        virtual_dep_totals: Dict[str, Dict[str, float]] = {}
        if fleet.get("available"):
            # S3-C1: portfolio headline is the deployment virtual ledger; broker/legacy totals
            # stay available as an explicitly labelled read-only historical section.
            virtual_dep_totals = {
                ccy: {
                    "total_equity": round(float(v.get("equity") or 0.0), 4),
                    "available_cash": round(float(v.get("cash") or 0.0), 4),
                    "holdings_value": round(float(v.get("holdings_value") or 0.0), 4),
                    "unrealized_pnl": round(float(v.get("unrealized_pnl") or 0.0), 4),
                }
                for ccy, v in (fleet.get("views") or {}).items()
            }
            totals_by_currency = virtual_dep_totals

        book_buckets["virtual_deployments"] = {
            "book_type": "virtual_deployments",
            "label_zh": "策略部署虚拟盘（影子车队）",
            "is_simulated": True,
            "deployments_count": int(fleet.get("deployments_count") or 0) if fleet.get("available") else 0,
            "running_count": int(fleet.get("running_count") or 0) if fleet.get("available") else 0,
            "totals_by_currency": virtual_dep_totals,
        }

        return {
            "as_of": datetime.now(timezone.utc).isoformat(),
            "books": book_buckets,
            "book_separation_note_zh": "本地模拟盘、手工导入实盘账本、外部只读账本与策略虚拟盘严格分账独立核算，绝不静默混算净值。",
            "deployment_ledger": fleet,
            "ledger_primary": DEPLOYMENT_LEDGER_SOURCE if fleet.get("available") else LEGACY_SIMULATED_ACCOUNT_SOURCE,
            "legacy_simulated_account": fleet.get("legacy_simulated_account"),
            "shadow_fleet": {
                "ledger_source": DEPLOYMENT_LEDGER_SOURCE if fleet.get("available") else LEGACY_SIMULATED_ACCOUNT_SOURCE,
                "fleet_count": int(fleet.get("deployments_count") or 0) if fleet.get("available") else 0,
                "running_count": int(fleet.get("running_count") or 0) if fleet.get("available") else 0,
                "total_equity_cny": (fleet.get("views") or {}).get("CNY", {}).get("equity") if fleet.get("available") else None,
                "filled_trades": int((fleet.get("orders") or {}).get("filled_total") or 0) if fleet.get("available") else 0,
                "fx_quality": fleet.get("fx_quality"),
                "note_zh": "与部署虚拟账本同一 FX 快照；无部署时不展示旧 fallback NAV。" if fleet.get("available") else "旧 fallback 口径，非统一账本，不展示 NAV。",
            },
            "broker_ledger": {
                "status": "LEGACY_READONLY" if fleet.get("available") else "ACTIVE_PRIMARY",
                "accounts_count": len(account_cards),
                "totals_by_currency": legacy_broker_totals,
                "note_zh": (
                    "券商模拟账户/legacy SimulatedAccount 为历史只读；组合总览已切换到部署虚拟盘统一账本。"
                    if fleet.get("available")
                    else "未发现部署虚拟盘，本次组合总览暂用本地模拟盘/外部券商账本（与手工导入实盘账本分账展示）。"
                ),
            },
            "accounts_count": len(account_cards),
            "available_accounts_count": available_accounts_count,
            "unavailable_accounts_count": len(account_cards) - available_accounts_count,
            "partial": bool(account_errors),
            "errors": account_errors,
            "totals_by_currency": totals_by_currency,
            "positions": all_positions,
            "accounts": account_cards,
            "pending_confirm_count": pending_confirm_count,
            "risk_policy": _service(serialization)._serialize_policy(policy) if policy else None,
        }
    finally:
        db.close()
