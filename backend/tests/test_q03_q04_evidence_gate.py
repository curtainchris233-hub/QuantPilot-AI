"""Q03/Q04 negative tests: no evidence means no formal plan, and test fields are forbidden.

Q03 root cause: missing equity fell back to $100,000, missing scores fell back to neutral
constants, and `p_win` was mapped from the composite score. All three could produce a
"formal" trade plan with no real evidence.
Q04 root cause: `_test_*` payload fields reached the AI veto and the 18-law gate, so an
external caller could inject the facts used to judge its own signal.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from config import settings
from data_gateway.gateway import gateway
from database import SessionLocal, init_db
from main import app
from models.score import ScoreRecord
from models.setting import AppSetting
from models.signal_ledger import SignalLedgerEntry
from models.trade import SimulatedOrder
from services.tv_webhook import TradingViewWebhookEvent
from trading.execution_service import set_kill_switch


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "TRADINGVIEW_WEBHOOK_SECRET", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    db = SessionLocal()
    try:
        db.query(TradingViewWebhookEvent).delete()
        db.query(AppSetting).filter(AppSetting.key == "tv_webhook_bridge_config").delete()
        db.query(SignalLedgerEntry).filter(
            SignalLedgerEntry.source.in_(["TRADINGVIEW_PINE", "TV_PINE_RESEARCH"])
        ).delete(synchronize_session=False)
        db.query(ScoreRecord).filter(ScoreRecord.symbol.in_(["NVDA", "MSFT"])).delete()
        db.commit()
    finally:
        db.close()
    set_kill_switch(active=False, reason="test_reset", cancel_open_orders=False)
    yield


def _configured_secret(client: TestClient) -> str:
    resp = client.post("/api/signals/webhook/secret", json={"auto_generate": True})
    assert resp.status_code == 200
    return resp.json()["generated_secret_once"]


def _seed_score(symbol: str) -> None:
    db = SessionLocal()
    try:
        db.add(
            ScoreRecord(
                symbol=symbol,
                date=datetime.now(timezone.utc).date().isoformat(),
                investment_score=70.0,
                timing_score=65.0,
                risk_score=35.0,
                composite_score=68.0,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.commit()
    finally:
        db.close()


def _seed_samples(symbol: str, *, wins: int = 6, losses: int = 4) -> None:
    today = datetime.now(timezone.utc).date().isoformat()
    db = SessionLocal()
    try:
        for idx, outcome in enumerate(["LOSS"] * losses + ["WIN"] * wins):
            db.add(
                SignalLedgerEntry(
                    dedupe_key=f"q03-seed:{symbol}:{idx}",
                    source="TRADINGVIEW_PINE",
                    signal_type="PINE_ENTRY_BREAKOUT",
                    direction="LONG",
                    symbol=symbol,
                    market="us_equity",
                    title="q03 evidence seed",
                    trigger_date=today,
                    triggered_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    entry_price=100.0,
                    p_pred=0.55,
                    t1_stop_outcome=outcome,
                    t1_stop_resolved_date=today,
                    status="COMPLETE",
                )
            )
        db.commit()
    finally:
        db.close()


def _mock_quote_factory(price: float, *, age_minutes: int = 0):
    as_of = (datetime.now(timezone.utc) - timedelta(minutes=age_minutes)).isoformat()

    def _quote(sym, **kwargs):
        return {
            "symbol": sym,
            "price": price,
            "source": "mock",
            "quality_status": "LIVE",
            "updated_at": as_of,
        }

    return _quote


def _patch_market(monkeypatch, *, price: float = 135.8, age_minutes: int = 0) -> None:
    monkeypatch.setattr(gateway, "get_quote", _mock_quote_factory(price, age_minutes=age_minutes))
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda *a, **kw: [
            {
                "date": (datetime.now(timezone.utc).date() - timedelta(days=40 - i)).isoformat(),
                "open": price - 0.5,
                "high": price + 1.0,
                "low": price - 1.0,
                "close": price,
                "volume": 5_000_000,
            }
            for i in range(40)
        ],
    )
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym, **kw: {"symbol": sym, "next_earnings_days": 30})


def _payload(secret: str, *, symbol: str = "NASDAQ:NVDA", price: float = 135.8, **extra):
    payload = {
        "webhook_secret": secret,
        "symbol": symbol,
        "interval": "240",
        "signal_type": "PINE_ENTRY_BREAKOUT",
        "direction": "LONG",
        "price": price,
        "stop_loss": round(price - 6.0, 2),
        "target_1": round(price + 15.0, 2),
        "bar_time": int((datetime.now(timezone.utc).timestamp() - 3600) * 1000),
    }
    payload.update(extra)
    return payload


def _event_count() -> int:
    db = SessionLocal()
    try:
        return db.query(TradingViewWebhookEvent).count()
    finally:
        db.close()


def test_zero_equity_never_creates_a_formal_plan(monkeypatch):
    import trading.execution_service as execution_service

    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch)
    _seed_score("NVDA")
    _seed_samples("NVDA")
    monkeypatch.setattr(
        execution_service,
        "_load_account_risk_context",
        lambda db, account, symbol: {
            "current_equity": 0.0,
            "existing_qty": 0.0,
            "existing_val": 0.0,
            "total_holdings_value": 0.0,
            "same_day_bought_qty": 0.0,
            "day_start_equity": 0.0,
            "peak_equity": 0.0,
            "today_order_count": 0,
            "held_symbols": [],
        },
    )

    db = SessionLocal()
    sim_before = db.query(SimulatedOrder).count()
    db.close()

    resp = client.post("/api/signals/webhook/tradingview", json=_payload(secret))
    assert resp.status_code == 200
    body = resp.json()
    assert body["research_only"] is True
    event = body["event"]
    assert event["status"] == "RESEARCH_ONLY"
    assert event["verdict"] == "NO_GO"
    # A research observation is deliberately measurable (research tier), never a formal
    # signal and never an order draft.
    assert event["execution_order_id"] is None
    db = SessionLocal()
    try:
        entry = (
            db.query(SignalLedgerEntry)
            .filter(SignalLedgerEntry.id == event["ledger_entry_id"])
            .first()
        )
        assert entry is not None
        assert entry.signal_tier == "RESEARCH_CANDIDATE"
        assert entry.source == "TV_PINE_RESEARCH"
        assert entry.stop_loss_price is not None and entry.target_1_price is not None
    finally:
        db.close()
    assert any("ACCOUNT_EQUITY_UNAVAILABLE" in reason for reason in event["blocking_reasons"])

    db = SessionLocal()
    try:
        assert db.query(SimulatedOrder).count() == sim_before
    finally:
        db.close()


def test_missing_score_never_creates_a_formal_plan(monkeypatch):
    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch)
    _seed_samples("MSFT")
    monkeypatch.setattr(
        "scoring.fusion.ScoreFusionEngine.evaluate_symbol",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("score engine unavailable")),
    )

    resp = client.post("/api/signals/webhook/tradingview", json=_payload(secret, symbol="NASDAQ:MSFT"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["research_only"] is True
    assert any("SCORE_EVIDENCE_MISSING" in r for r in body["event"]["blocking_reasons"])


def test_stale_quote_never_creates_a_formal_plan(monkeypatch):
    client = TestClient(app)
    secret = _configured_secret(client)
    # A 4h-period alert on a quote that is 10 hours old is not a tradable fact.
    _patch_market(monkeypatch, age_minutes=600)
    _seed_score("NVDA")
    _seed_samples("NVDA")

    resp = client.post("/api/signals/webhook/tradingview", json=_payload(secret))
    assert resp.status_code == 200
    body = resp.json()
    assert body["research_only"] is True
    assert any("PRICE_STALE" in r for r in body["event"]["blocking_reasons"])


def test_external_test_fields_are_rejected_without_writing_or_sending(monkeypatch):
    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch)
    _seed_score("NVDA")
    _seed_samples("NVDA")

    before = _event_count()
    resp = client.post(
        "/api/signals/webhook/tradingview",
        json=_payload(secret, _test_metrics={"win_rate": 0.99}, _test_fundamentals={"risk": "low"}),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "TEST_FIELDS_FORBIDDEN"
    assert _event_count() == before, "a rejected payload must not create an audit event"


def test_caller_p_win_is_ignored_in_favour_of_server_evidence(monkeypatch):
    import intelligence.news_service as news_svc
    import services.macro_calendar as macro_cal
    import services.market_regime as mkt_regime

    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch)
    _seed_score("NVDA")
    _seed_samples("NVDA", wins=6, losses=4)
    monkeypatch.setattr(mkt_regime, "get_vix_regime_snapshot", lambda **kw: {"hard_brake": False, "caution": False})
    monkeypatch.setattr(mkt_regime, "get_cross_market_liquidity", lambda **kw: {"stress_level": "NORMAL", "reduce_half": False})
    monkeypatch.setattr(macro_cal, "get_macro_calendar_snapshot", lambda **kw: {"imminent_high_impact": False, "events": []})
    monkeypatch.setattr(news_svc, "get_market_news", lambda **kw: {"items": [], "quality_status": "LIVE"})

    resp = client.post(
        "/api/signals/webhook/tradingview",
        json=_payload(secret, p_win=0.99),
    )
    assert resp.status_code == 200
    event = resp.json()["event"]
    evidence = (event.get("trade_plan") or {}).get("evidence") or {}
    assert evidence.get("p_win") == pytest.approx(0.5909), "p_win must come from the smoothed server ledger"
    assert evidence.get("sample_source") == "SERVER_SIGNAL_LEDGER"


def test_nine_settled_samples_are_still_not_enough(monkeypatch):
    """The 10-sample floor must be enforced at 9, not just seeded at 10."""
    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch)
    _seed_score("NVDA")
    _seed_samples("NVDA", wins=5, losses=4)

    resp = client.post("/api/signals/webhook/tradingview", json=_payload(secret))
    assert resp.status_code == 200
    body = resp.json()
    assert body["research_only"] is True
    assert any("SIGNAL_SAMPLE_INSUFFICIENT" in r for r in body["event"]["blocking_reasons"])


def test_inconsistent_price_cannot_seed_measurable_evidence(monkeypatch):
    """A wrong-priced alert must not create a ledger row that later counts as a win."""
    client = TestClient(app)
    secret = _configured_secret(client)
    _patch_market(monkeypatch, price=100.0)
    _seed_score("NVDA")
    _seed_samples("NVDA")

    before = SessionLocal()
    try:
        from models.signal_ledger import SignalLedgerEntry as _Entry

        count_before = _Entry.query.filter(_Entry.source == "TV_PINE_RESEARCH").count() if hasattr(_Entry, "query") else 0
    finally:
        before.close()

    resp = client.post("/api/signals/webhook/tradingview", json=_payload(secret, price=50.0))
    assert resp.status_code == 200
    event = resp.json()["event"]
    assert any("PRICE_INCONSISTENT" in r for r in event["blocking_reasons"])
    assert event["ledger_entry_id"] is None, "wrong-priced alerts must not seed measurable evidence"

    db = SessionLocal()
    try:
        new_rows = (
            db.query(SignalLedgerEntry)
            .filter(SignalLedgerEntry.source == "TV_PINE_RESEARCH", SignalLedgerEntry.symbol == "NVDA")
            .all()
        )
        assert [row.entry_price for row in new_rows] == [], "no research ledger row for an unverifiable price"
    finally:
        db.close()
