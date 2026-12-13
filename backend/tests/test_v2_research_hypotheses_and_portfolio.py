"""QuantPilot AI 2.0 Verification Suite:
- OllamaLoopbackGuard, PrivacyEgressScrubber (10-entry audit ring), & filter_ai_safe_macro (0 FRED leaks)
- 3-Table Immutable Investment Hypothesis Ledger (SQLite trigger + API IMMUTABLE_THESIS_ERROR, no SCORE_3D_BREACH)
- Security Research Terminal API (Wilder quant_core.indicators, strict 1d+4h replay_cutoff_utc barrier, 0 subjective 3D/6D scores)
- Strict 4-Book Portfolio APIs (HTTP 400 on aggregate_books=true, live_execution_locked_off=True,
  45% sector concentration warnings, idempotent CSV dedupe into manual_imported only,
  skfolio optimization & INFEASIBLE handling, immutable journal frozen_judgment_hash)
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import threading
from typing import Any, Dict, List, Sequence
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text as sa_text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

import database
from api import v2_portfolio, v2_research
from models.market import FundamentalSnapshotRecord
from models.market_manifest import ParquetSnapshotManifest
from models.shadow import ShadowSession
from models.trading import AccountSnapshot, BrokerAccount, ExecutionFill
from models.v2_hypotheses import (
    ALLOWED_INVALIDATION_RULE_TYPES,
    IMMUTABLE_THESIS_ERROR_CODE,
    HypothesisCheckRun,
    InvalidationRuleError,
    ensure_v2_hypothesis_tables,
    validate_invalidation_rules,
)
from quant_core import indicators as qind
from research.ollama_guard import (
    OllamaLoopbackGuard,
    OllamaSecurityError,
    PrivacyEgressScrubber,
    default_egress_scrubber,
    filter_ai_safe_macro,
)
from storage.local_market_store import LocalMarketStore
from trading import execution_service


def _build_test_app() -> FastAPI:
    test_app = FastAPI(title="QuantPilot v2 Test Harness")
    test_app.include_router(v2_research.router)
    test_app.include_router(v2_portfolio.router)
    return test_app


@pytest.fixture()
def v2_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated SQLite DB + isolated LocalMarketStore + FastAPI TestClient."""
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "ud"))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("TRADING_LIVE_ENABLED", "false")
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)

    db_url = f"sqlite:///{tmp_path / 'v2_w2c_test.sqlite3'}"
    database.rebind_database_engine(db_url)
    database.init_db()
    execution_service.ensure_trading_tables()
    ensure_v2_hypothesis_tables(database.engine)
    ParquetSnapshotManifest.__table__.create(bind=database.engine, checkfirst=True)
    FundamentalSnapshotRecord.__table__.create(bind=database.engine, checkfirst=True)
    ShadowSession.__table__.create(bind=database.engine, checkfirst=True)

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=database.engine)
    iso_store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    iso_store._open_session = staticmethod(lambda: session_factory())  # type: ignore[method-assign]

    monkeypatch.setattr(v2_research, "_get_market_store", lambda: iso_store)
    monkeypatch.setattr(v2_portfolio, "_get_market_store", lambda: iso_store)
    default_egress_scrubber.clear_audit_log()

    app = _build_test_app()
    client = TestClient(app)
    try:
        yield client, iso_store, tmp_path
    finally:
        client.close()
        default_egress_scrubber.clear_audit_log()
        database.rebind_database_engine(old_url)


def _make_daily_bars(
    n_days: int = 80,
    *,
    start: date = date(2026, 1, 2),
    start_price: float = 100.0,
    drift: float = 0.45,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    d = start
    px = float(start_price)
    for i in range(n_days):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o = round(px, 4)
        delta = drift + (0.9 if i % 3 == 0 else -0.35)
        c = round(max(10.0, o + delta), 4)
        h = round(max(o, c) + 1.25, 4)
        l = round(min(o, c) - 1.1, 4)
        avail = f"{d.isoformat()}T21:00:00Z"
        rows.append(
            {
                "date": d.isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 2_000_000.0 + i * 10_000.0,
                "bar_end_utc": avail,
                "available_at_utc": avail,
                "closed": True,
            }
        )
        px = c
        d += timedelta(days=1)
    return rows


def _make_4h_bars(
    dates: Sequence[str],
    *,
    start_price: float = 100.0,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    px = float(start_price)
    for idx, d_str in enumerate(dates):
        for slot_hour in (14, 18):
            start_iso = f"{d_str}T{slot_hour:02d}:00:00Z"
            end_hour = slot_hour + 4
            end_iso = f"{d_str}T{end_hour:02d}:00:00Z"
            o = round(px, 4)
            c = round(px + (0.4 if (idx + slot_hour) % 2 == 0 else -0.2), 4)
            h = round(max(o, c) + 0.5, 4)
            l = round(min(o, c) - 0.4, 4)
            rows.append(
                {
                    "date": start_iso,
                    "bar_start_utc": start_iso,
                    "bar_end_utc": end_iso,
                    "available_at_utc": end_iso,
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "volume": 400_000.0,
                    "closed": True,
                }
            )
            px = c
    return rows


# ===========================================================================
# 1. OllamaLoopbackGuard, PrivacyEgressScrubber & filter_ai_safe_macro
# ===========================================================================


def test_ollama_loopback_guard_enforces_mode_literal_ip_port_paths_and_fingerprint() -> None:
    guard = OllamaLoopbackGuard()

    # 1. Rejects cloud / public / development / unset runtime modes
    for forbidden_mode in ("cloud", "public", "production", "staging", "development", ""):
        with pytest.raises(OllamaSecurityError) as exc_info:
            guard.validate_url("http://127.0.0.1:11434/api/tags", runtime_mode=forbidden_mode)
        assert exc_info.value.code == "OLLAMA_RUNTIME_MODE_FORBIDDEN"

    # 2. Allows ONLY exact static literal http://127.0.0.1:11434 + allowlisted paths in local_research
    assert guard.validate_base_url("http://127.0.0.1:11434", runtime_mode="local_research") == "http://127.0.0.1:11434"
    for path in ("/api/tags", "/api/chat", "/api/generate"):
        safe = guard.validate_url(f"http://127.0.0.1:11434{path}", runtime_mode="local_research")
        assert safe == f"http://127.0.0.1:11434{path}"

    # 3. Blocks non-11434 ports, localhost DNS tricks, 169.254.169.254, IPv6, userinfo, bad paths, https
    blocked_urls = [
        "http://127.0.0.1:8000/api/tags",
        "http://127.0.0.1:11435/api/tags",
        "http://127.0.0.1:2375/api/tags",
        "http://localhost:11434/api/tags",
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.169.254:11434/api/tags",
        "http://[::1]:11434/api/tags",
        "http://[::ffff:127.0.0.1]:11434/api/tags",
        "http://127.0.0.1:11434@169.254.169.254/api/tags",
        "https://127.0.0.1:11434/api/tags",
        "http://127.0.0.1:11434/api/delete",
        "http://127.0.0.1:11434/api/pull",
        "http://127.0.0.1:11434/api/tags?x=1",
        "http://127.0.0.1:11434/api/tags/../chat",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(OllamaSecurityError):
            guard.validate_url(bad_url, runtime_mode="local_research")

    # 4. Enforces allow_redirects=False / follow_redirects=False
    with pytest.raises(OllamaSecurityError) as redir_exc:
        guard.build_request_options("/api/chat", allow_redirects=True, runtime_mode="local_research")
    assert redir_exc.value.code == "OLLAMA_REDIRECTS_FORBIDDEN"

    opts = guard.build_request_options("/api/chat", runtime_mode="local_research")
    assert opts["url"] == "http://127.0.0.1:11434/api/chat"
    assert opts["allow_redirects"] is False
    assert opts["follow_redirects"] is False

    # 5. /api/tags fingerprint verification blocks redirects & non-Ollama payloads, accepts authentic Ollama
    def _redirect_requester(**kwargs):
        assert kwargs["allow_redirects"] is False
        assert kwargs["follow_redirects"] is False
        return {
            "status_code": 302,
            "headers": {"Location": "http://[::1]:8000/secret"},
            "is_redirect": True,
            "json": {},
        }

    with pytest.raises(OllamaSecurityError) as fp_redir:
        guard.verify_server_fingerprint(_redirect_requester, runtime_mode="local_research")
    assert fp_redir.value.code == "OLLAMA_REDIRECT_BLOCKED"

    def _spoof_requester(**_kwargs):
        return {"status_code": 200, "headers": {}, "is_redirect": False, "json": {"server": "not-ollama"}}

    with pytest.raises(OllamaSecurityError) as fp_bad:
        guard.verify_server_fingerprint(_spoof_requester, runtime_mode="local_research")
    assert fp_bad.value.code == "OLLAMA_FINGERPRINT_INVALID"

    def _valid_requester(**kwargs):
        assert kwargs["url"] == "http://127.0.0.1:11434/api/tags"
        assert kwargs["method"] == "GET"
        assert kwargs["allow_redirects"] is False
        return {
            "status_code": 200,
            "headers": {"Content-Type": "application/json"},
            "is_redirect": False,
            "json": {"models": [{"name": "qwen2.5:14b"}, {"name": "llama3.1:8b"}]},
        }

    verified = guard.verify_server_fingerprint(_valid_requester, runtime_mode="local_research")
    assert verified["verified"] is True
    assert verified["models"] == ["qwen2.5:14b", "llama3.1:8b"]
    assert guard.get_status(runtime_mode="local_research")["fingerprint_verified"] is True


def test_privacy_egress_scrubber_zero_leaks_and_10_entry_ring(v2_env) -> None:
    client, _, _ = v2_env
    scrubber = PrivacyEgressScrubber()

    fake_sk = "sk-example-canary-1234567890abcdef123456"
    fake_google = "AIzaSyExampleCanaryKey1234567890abcdef"
    fake_bearer = "Bearer example_canary_bearer_token_987654"
    mac_home = "/" + "Users" + "/example_trader/.quantpilot/vault.key"
    win_home = "C:" + "\\Users\\" + "example_trader\\secrets.env"

    payload = {
        "symbol": "NVDA",
        "account_balance": 248_500.75,
        "positions": [{"symbol": "NVDA", "shares": 420, "avg_entry_price": 112.5}],
        "broker_credentials": {"api_key": fake_sk, "passphrase": "example-canary-pass"},
        "prompt": (
            f"Analyze NVDA. Key={fake_sk} Gemini={fake_google} "
            f"Auth={fake_bearer} File={mac_home} Win={win_home} "
            "account_balance: $248500.75"
        ),
    }

    scrubbed = scrubber.scrub_payload(payload, provider="gemini", endpoint="/v1/generate")
    serialized = str(scrubbed)

    assert scrubbed["symbol"] == "NVDA"
    assert scrubbed["account_balance"] == "[REDACTED_L2_PRIVATE]"
    assert scrubbed["positions"] == "[REDACTED_L2_PRIVATE]"
    assert scrubbed["broker_credentials"] == "[REDACTED_L2_PRIVATE]"
    for secret_fragment in (
        fake_sk,
        fake_google,
        "example_canary_bearer_token_987654",
        "example_trader",
        "248500",
        "420",
        "example-canary-pass",
    ):
        assert secret_fragment not in serialized

    # Audit ring strictly caps at 10 entries and never stores raw secrets
    for i in range(14):
        scrubber.scrub_payload({"prompt": f"msg #{i} {fake_sk}"}, provider="openai")
    audit_log = scrubber.get_egress_audit_log()
    assert len(audit_log) == 10
    assert all(fake_sk not in entry["scrubbed_preview"] for entry in audit_log)
    assert audit_log[-1]["scrubbed_preview"].startswith('{"prompt": "msg #13')

    # Verify /api/v2/ai/privacy-status reflects default scrubber ring & FRED block
    default_egress_scrubber.scrub_payload({"prompt": f"check {fake_sk}"}, provider="gemini")
    resp = client.get("/api/v2/ai/privacy-status")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["fred_cloud_blocked"] is True
    assert body["l2_private_execution_default"] == "DENY"
    assert body["egress_audit_ring_capacity"] == 10
    assert body["egress_audit_count"] == 1
    assert fake_sk not in body["egress_audit_log"][0]["scrubbed_preview"]
    assert body["ollama_guard"]["allowed_origin"] == "http://127.0.0.1:11434"
    assert body["ollama_guard"]["allow_redirects"] is False


def test_filter_ai_safe_macro_blocks_all_fred_and_non_public_domain() -> None:
    records = [
        {
            "series_id": "DGS10",
            "source": "fred_research_only",
            "copyright_class": "THIRD_PARTY_RESTRICTED",
            "ai_training_allowed": False,
            "value": 4.25,
        },
        {
            "series_id": "VIXCLS",
            "source": "FRED",
            "copyright_class": "PUBLIC_DOMAIN",
            "ai_training_allowed": True,
            "value": 15.1,
        },
        {
            "series_id": "CUSTOM_VENDOR_GDP",
            "source": "vendor_x",
            "copyright_class": "PERSONAL_NON_COMMERCIAL",
            "ai_training_allowed": True,
            "value": 2.4,
        },
        {
            "series_id": "UST_10Y_YIELD",
            "source": "us_treasury_fiscal_data",
            "copyright_class": "PUBLIC_DOMAIN",
            "ai_training_allowed": True,
            "value": 4.22,
        },
        {
            "series_id": "BLS_CPI_U",
            "source": "bls_v2",
            "copyright_class": "PUBLIC_DOMAIN",
            "ai_training_allowed": True,
            "value": 2.7,
        },
    ]

    safe = filter_ai_safe_macro(records)
    assert [r["series_id"] for r in safe] == ["UST_10Y_YIELD", "BLS_CPI_U"]
    assert all(r["ai_training_allowed"] is True and r["copyright_class"] == "PUBLIC_DOMAIN" for r in safe)
    assert all("fred" not in str(r["source"]).lower() for r in safe)


# ===========================================================================
# 2. 3-Table Immutable Hypothesis Ledger (Validator + SQLite Trigger + API)
# ===========================================================================


def test_hypothesis_ledger_rejects_score_3d_enforces_immutability_and_preserves_hash(v2_env) -> None:
    client, _, _ = v2_env

    # 1. Unit-level validator rejects SCORE_3D_BREACH and accepts all 7 objective rule types
    with pytest.raises(InvalidationRuleError) as bad_rule:
        validate_invalidation_rules([{"type": "SCORE_3D_BREACH", "threshold": 60}])
    assert bad_rule.value.code == "FORBIDDEN_SUBJECTIVE_RULE"

    all_seven = [
        {"type": "PRICE_BELOW", "threshold": 120.0},
        {"type": "PRICE_ABOVE", "threshold": 210.0},
        {"type": "STRUCTURE_BREAK", "description": "Break weekly higher low"},
        {"type": "EMA_LOSS", "period": 20},
        {"type": "GROSS_MARGIN_BELOW", "threshold": 0.65},
        {"type": "REGIME_SHIFT", "regime": "DOWNTREND_HIGH_VOL"},
        {"type": "EVENT_RISK", "event": "Export control tightening"},
    ]
    validated = validate_invalidation_rules(all_seven)
    assert {r["type"] for r in validated} == set(ALLOWED_INVALIDATION_RULE_TYPES)

    # 2. API rejects SCORE_3D_BREACH with HTTP 422
    r_bad = client.post(
        "/api/v2/hypotheses",
        json={
            "symbol": "NVDA",
            "direction": "BULL",
            "thesis_text": "Invalid subjective trigger test",
            "invalidation_rules": [{"type": "SCORE_3D_BREACH", "threshold": 65}],
            "horizon_days": 90,
        },
    )
    assert r_bad.status_code == 422, r_bad.text
    assert r_bad.json()["detail"]["code"] == "FORBIDDEN_SUBJECTIVE_RULE"

    # 3. API creates valid hypothesis with deterministic frozen_judgment_hash
    r_create = client.post(
        "/api/v2/hypotheses",
        json={
            "symbol": "NVDA",
            "direction": "BULL",
            "thesis_text": "Data center CapEx sustains >65% gross margin and uptrend above EMA20.",
            "invalidation_rules": [
                {"type": "PRICE_BELOW", "threshold": 115.0},
                {"type": "GROSS_MARGIN_BELOW", "threshold": 0.65},
            ],
            "horizon_days": 120,
            "book_type": "LOCAL_PAPER",
            "linked_snapshot_id": "snap_v2_001",
            "linked_opportunity_id": "opp_001",
            "linked_plan_id": "plan_001",
            "linked_trade_ids": ["ord_101"],
            "anchor_price": 135.5,
        },
    )
    assert r_create.status_code == 201, r_create.text
    hyp = r_create.json()
    hyp_id = hyp["id"]
    orig_hash = hyp["frozen_judgment_hash"]
    assert len(orig_hash) == 64

    # 4. API PATCH rejects modifying thesis_text or invalidation_rules with 409 IMMUTABLE_THESIS_ERROR
    r_mut_thesis = client.patch(
        f"/api/v2/hypotheses/{hyp_id}",
        json={"thesis_text": "Retroactively rewritten thesis after price dropped"},
    )
    assert r_mut_thesis.status_code == 409, r_mut_thesis.text
    assert r_mut_thesis.json()["detail"]["code"] == IMMUTABLE_THESIS_ERROR_CODE

    r_mut_rules = client.patch(
        f"/api/v2/hypotheses/{hyp_id}",
        json={"invalidation_rules": [{"type": "PRICE_BELOW", "threshold": 50.0}]},
    )
    assert r_mut_rules.status_code == 409, r_mut_rules.text
    assert r_mut_rules.json()["detail"]["code"] == IMMUTABLE_THESIS_ERROR_CODE

    # 5. Direct SQLite UPDATE bypass attempt triggers BEFORE UPDATE IMMUTABLE_THESIS_ERROR!
    with pytest.raises((IntegrityError, OperationalError)) as trigger_exc:
        with database.engine.begin() as conn:
            conn.execute(
                sa_text("UPDATE investment_hypotheses SET thesis_text = :txt WHERE id = :hid"),
                {"txt": "Tampered directly in SQLite", "hid": hyp_id},
            )
    assert IMMUTABLE_THESIS_ERROR_CODE in str(trigger_exc.value)

    with pytest.raises((IntegrityError, OperationalError)) as hash_trigger_exc:
        with database.engine.begin() as conn:
            conn.execute(
                sa_text("UPDATE investment_hypotheses SET frozen_judgment_hash = :h WHERE id = :hid"),
                {"h": "0" * 64, "hid": hyp_id},
            )
    assert IMMUTABLE_THESIS_ERROR_CODE in str(hash_trigger_exc.value)

    # 6. Mutable status + check run + editable postmortem preserve frozen_judgment_hash
    r_status = client.patch(
        f"/api/v2/hypotheses/{hyp_id}",
        json={"status": "WARNING", "linked_trade_ids": ["ord_101", "ord_102"]},
    )
    assert r_status.status_code == 200, r_status.text
    assert r_status.json()["status"] == "WARNING"
    assert r_status.json()["frozen_judgment_hash"] == orig_hash

    db = database.SessionLocal()
    try:
        db.add(
            HypothesisCheckRun(
                id=f"chk_{uuid.uuid4().hex[:10]}",
                hypothesis_id=hyp_id,
                outcome="WATCH_WARNING",
                details_json='{"price": 118.0}',
            )
        )
        db.commit()
    finally:
        db.close()

    r_pm1 = client.post(
        f"/api/v2/hypotheses/{hyp_id}/postmortem",
        json={
            "note_text": "Initial post-trade note: entered slightly extended above EMA20.",
            "attribution_tag": "THESIS_RIGHT_TIMING_WRONG",
        },
    )
    assert r_pm1.status_code == 200, r_pm1.text
    assert r_pm1.json()["frozen_judgment_preserved"] is True
    assert r_pm1.json()["frozen_judgment_hash"] == orig_hash

    r_pm2 = client.post(
        f"/api/v2/hypotheses/{hyp_id}/postmortem",
        json={
            "note_text": "Updated post-trade note: waited for pullback in next setup.",
            "attribution_tag": "EXECUTION_DISCIPLINE",
            "close_hypothesis": True,
        },
    )
    assert r_pm2.status_code == 200, r_pm2.text
    assert r_pm2.json()["frozen_judgment_preserved"] is True
    assert r_pm2.json()["frozen_judgment_hash"] == orig_hash
    assert r_pm2.json()["postmortem"]["attribution_tag"] == "EXECUTION_DISCIPLINE"

    r_list = client.get("/api/v2/hypotheses", params={"symbol": "NVDA"})
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    assert len(items) == 1
    assert items[0]["status"] == "CLOSED_POSTMORTEM"
    assert items[0]["frozen_judgment_hash"] == orig_hash
    assert len(items[0]["check_runs"]) == 1
    assert items[0]["postmortem"]["note_text"].startswith("Updated post-trade note")


# ===========================================================================
# 3. Security Research Terminal API (Anti-Lookahead Replay & Zero 3D/6D Score)
# ===========================================================================


def _collect_all_keys(obj: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k).lower())
            keys.update(_collect_all_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_all_keys(item))
    return keys


def test_research_api_replay_barrier_wilder_indicators_and_zero_subjective_scores(v2_env) -> None:
    client, store, _ = v2_env

    # 1. Unsynced symbol returns honest unavailable structure without fabricating bars
    r_missing = client.get("/api/v2/research/AAPL")
    assert r_missing.status_code == 200, r_missing.text
    missing_body = r_missing.json()
    assert missing_body["available"] is False
    assert missing_body["bars"] == []
    assert missing_body["unavailable_reason"] == "LOCAL_BARS_NOT_SYNCED"

    # 2. Commit real 1d (80 bars) and 4h (2 slots/day) bars into isolated LocalMarketStore
    daily_bars = _make_daily_bars(n_days=80, start=date(2026, 1, 2), start_price=110.0)
    four_h_bars = _make_4h_bars([b["date"] for b in daily_bars], start_price=110.0)

    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=daily_bars,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2026-06-01T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=four_h_bars,
        interval="4h",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2026-06-01T00:00:00Z",
    )

    # Insert one SEC PIT fundamental snapshot disclosed early in the sample
    db = database.SessionLocal()
    try:
        db.add(
            FundamentalSnapshotRecord(
                symbol="NVDA",
                canonical_symbol="NVDA",
                name="NVIDIA Corp",
                market="us_equity",
                currency="USD",
                sector="Technology",
                industry="Semiconductors",
                total_revenue=130_497_000_000.0,
                gross_margin=0.749,
                operating_margin=0.621,
                pe_ttm=42.5,
                source="sec_edgar_xbrl",
                quality_status="EOD",
                disclosed_at_utc=datetime(2026, 2, 26, 21, 15, 0),
                available_at_utc=datetime(2026, 2, 26, 21, 15, 0),
            )
        )
        db.commit()
    finally:
        db.close()

    # 3. Non-replay call: verify quant_core.indicators parity, warmup nulls, SEC summary, EvidenceRef v2, zero 3D/6D scores
    r_live = client.get("/api/v2/research/NVDA", params={"tf": "1d", "split": "true"})
    assert r_live.status_code == 200, r_live.text
    live = r_live.json()

    assert live["available"] is True
    assert live["replay_mode"] is False
    assert live["paper_order_locked"] is False
    assert live["live_execution_locked_off"] is True
    assert live["bar_count"] == 80
    assert len(live["secondary_bars_4h"]) == 160

    # Verify warmup bars are JSON null (None), NEVER 0 or 50, and latest matches quant_core.indicators exactly
    ind = live["indicators"]
    assert ind["indicator_source"] == "quant_core.indicators"
    assert ind["smoothing_method"] == "wilder"
    assert ind["series"]["ema20"][0] is None
    assert ind["series"]["sma60"][0] is None
    assert ind["series"]["rsi14"][0] is None
    assert ind["series"]["atr14"][0] is None

    df_check = pd.DataFrame(live["bars"])
    expected_rsi = float(qind.rsi(df_check["close"], 14).iloc[-1])
    expected_ema20 = float(qind.ema(df_check["close"], 20).iloc[-1])
    expected_sma60 = float(qind.sma(df_check["close"], 60).iloc[-1])
    expected_atr14 = float(qind.atr(df_check, 14).iloc[-1])
    assert ind["latest"]["rsi14"] == pytest.approx(expected_rsi, abs=1e-5)
    assert ind["latest"]["ema20"] == pytest.approx(expected_ema20, abs=1e-5)
    assert ind["latest"]["sma60"] == pytest.approx(expected_sma60, abs=1e-5)
    assert ind["latest"]["atr14"] == pytest.approx(expected_atr14, abs=1e-5)

    # Verify SEC PIT, EvidenceRef v2, and DataQuality capability metadata
    assert live["sec_fundamentals"]["available"] is True
    assert live["sec_fundamentals"]["pit_verified"] is True
    assert live["sec_fundamentals"]["metrics"]["gross_margin"] == pytest.approx(0.749, abs=1e-6)
    assert len(live["evidence_refs"]) >= 3
    assert live["data_quality"]["active_tier_label"] == "IEX/Bar-Proxy"
    prewired_ids = {s["provider_id"] for s in live["data_quality"]["prewired_tier1_slots"]}
    assert prewired_ids == {"us_sip_realtime", "opra_options_ticks", "nasdaq_itch_l2_orderflow"}

    # Zero subjective 3D/6D blended score keys anywhere in payload
    all_keys = _collect_all_keys(live)
    for forbidden_key in ("score_3d", "score_6d", "composite_score", "overall_score", "total_score", "blended_score"):
        assert forbidden_key not in all_keys

    # 4. Strict Anti-Lookahead Replay Barrier on BOTH 1d AND 4h!
    cutoff_bar = daily_bars[49]  # 50th bar
    cutoff_iso = cutoff_bar["available_at_utc"]
    r_replay = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": cutoff_iso},
    )
    assert r_replay.status_code == 200, r_replay.text
    rep = r_replay.json()

    assert rep["replay_mode"] is True
    assert rep["paper_order_locked"] is True
    assert rep["ai_research"]["fail_closed"] is True
    assert rep["ai_research"]["external_search_disabled"] is True
    assert "预训练" in rep["ai_research"]["disclosure_zh"]

    # Every primary 1d bar and split 4h bar MUST satisfy available_at_utc <= cutoff_iso
    assert rep["bar_count"] == 50
    assert all(b["available_at_utc"] <= cutoff_iso for b in rep["bars"])
    assert len(rep["secondary_bars_4h"]) > 0
    assert len(rep["secondary_bars_4h"]) < len(four_h_bars)
    assert all(b["available_at_utc"] <= cutoff_iso for b in rep["secondary_bars_4h"])
    assert rep["resonance_matrix"]["1d"]["bar_count"] == 50
    assert rep["resonance_matrix"]["4h"]["bar_count"] == len(rep["secondary_bars_4h"])
    assert rep["resonance_matrix"]["15m"]["available"] is False

    # Prefix invariance check: mutate future post-cutoff bars wildly and re-query at same cutoff -> 100% identical
    mutated_daily = [dict(b) for b in daily_bars]
    for fut in mutated_daily[50:]:
        fut["open"] = 9999.0
        fut["high"] = 10050.0
        fut["low"] = 9900.0
        fut["close"] = 10000.0
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=mutated_daily,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        mode="replace",
        fetched_at_utc="2026-06-02T00:00:00Z",
    )
    r_replay_after = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": cutoff_iso},
    )
    assert r_replay_after.status_code == 200
    rep2 = r_replay_after.json()
    assert rep2["indicators"]["latest"] == rep["indicators"]["latest"]
    assert rep2["regime"] == rep["regime"]
    assert rep2["strategy_matches"] == rep["strategy_matches"]


# ===========================================================================
# 4. Strict 4-Book Portfolio, Idempotent CSV, skfolio Allocation & Journal
# ===========================================================================


def test_portfolio_4_book_isolation_concentration_csv_dedupe_allocation_and_journal(v2_env) -> None:
    client, _, _ = v2_env

    # 1. Passing aggregate_books=true MUST return HTTP 400 CROSS_BOOK_AGGREGATION_FORBIDDEN
    r_agg = client.get("/api/v2/portfolio/books", params={"aggregate_books": "true"})
    assert r_agg.status_code == 400, r_agg.text
    assert r_agg.json()["detail"]["code"] == "CROSS_BOOK_AGGREGATION_FORBIDDEN"

    # Seed isolated accounts/records across books to test strict isolation & 45% sector concentration
    db = database.SessionLocal()
    try:
        local_acct, _ = execution_service._ensure_defaults(db)
        local_acct_id = int(local_acct.id)
        db.add(
            AccountSnapshot(
                account_id=local_acct_id,
                base_currency="USD",
                total_equity=100_000.0,
                available_cash=40_000.0,
                holdings_value=60_000.0,
                positions_json='[{"symbol":"NVDA","quantity":300,"avg_entry_price":120.0,"mark_price":150.0,"market_value":45000.0,"strategy_id":"trend_v2","attribution_state":"ATTRIBUTED_STRICT"},{"symbol":"JPM","quantity":100,"avg_entry_price":140.0,"mark_price":150.0,"market_value":15000.0,"strategy_id":"trend_v2","attribution_state":"ATTRIBUTED_STRICT"}]',
            )
        )
        # Seed a broker_readonly account
        ro_acct = BrokerAccount(
            name="IBKR Readonly",
            broker="ibkr",
            environment="LIVE",
            access_mode="READ_ONLY",
            status="ACTIVE",
        )
        db.add(ro_acct)
        db.flush()
        db.add(
            AccountSnapshot(
                account_id=ro_acct.id,
                base_currency="USD",
                total_equity=50_000.0,
                available_cash=50_000.0,
                holdings_value=0.0,
                positions_json="[]",
            )
        )
        # Seed a shadow_virtual session
        db.add(
            ShadowSession(
                name="Shadow NVDA Forward",
                symbol="NVDA",
                strategy_id="trend_v2",
                initial_capital=100_000.0,
                cash=80_000.0,
                position_qty=150.0,
                avg_entry_price=133.33,
                current_equity=102_500.0,
                peak_equity=102_500.0,
                status="RUNNING",
            )
        )
        db.commit()
    finally:
        db.close()

    # 2. GET /api/v2/portfolio/books returns all 4 isolated books, live_execution_locked_off=True, NO cross-book total
    r_books = client.get("/api/v2/portfolio/books")
    assert r_books.status_code == 200, r_books.text
    books_resp = r_books.json()
    assert books_resp["cross_book_aggregation_forbidden"] is True
    assert books_resp["live_execution_locked_off"] is True
    assert "total_equity" not in books_resp
    assert "combined_equity" not in books_resp
    books = books_resp["books"]
    assert set(books.keys()) == {"local_paper", "manual_imported", "broker_readonly", "shadow_virtual"}
    for bk in books.values():
        assert bk["live_execution_locked_off"] is True

    # 3. Single-book detail checks 45% single-sector concentration warning (NVDA Technology = 45k/60k = 75%)
    r_local = client.get("/api/v2/portfolio/books/local_paper")
    assert r_local.status_code == 200, r_local.text
    local_detail = r_local.json()
    assert local_detail["book_type"] == "local_paper"
    assert local_detail["live_execution_locked_off"] is True
    assert local_detail["attribution_state"] == "ATTRIBUTED_STRICT"
    assert len(local_detail["concentration_warnings"]) == 1
    warn = local_detail["concentration_warnings"][0]
    assert warn["sector"] == "Technology"
    assert warn["threshold"] == 0.45
    assert warn["weight"] == pytest.approx(0.75, abs=1e-4)

    # 4. Idempotent CSV import into manual_imported ONLY (dedupes on (date, symbol, side, shares, price) hash)
    # Attempt to import into local_paper account_id MUST be blocked with 403!
    csv_payload = (
        "date,symbol,side,shares,price,fee\n"
        "2026-03-01,AAPL,BUY,10,180.0,1.0\n"
        "2026-03-05,AAPL,SELL,4,190.0,1.0\n"
    )
    r_blocked_local = client.post(
        "/api/v2/portfolio/books/manual/import-csv",
        json={"account_id": local_acct_id, "csv_text": csv_payload},
    )
    assert r_blocked_local.status_code == 403, r_blocked_local.text
    assert r_blocked_local.json()["detail"]["code"] == "BOOK_ISOLATION_VIOLATION"

    r_imp1 = client.post(
        "/api/v2/portfolio/books/manual/import-csv",
        json={
            "csv_text": csv_payload,
            "initial_cash": 5000.0,
            "currency": "USD",
            "mark_prices": {"AAPL": 192.0},
        },
    )
    assert r_imp1.status_code == 200, r_imp1.text
    imp1 = r_imp1.json()
    assert imp1["book_type"] == "manual_imported"
    assert imp1["imported_count"] == 2
    assert imp1["deduped_count"] == 0
    assert imp1["live_execution_locked_off"] is True

    # Re-importing exact same CSV adds 0 rows (100% deduped on hash) & local_paper stays untouched!
    r_imp2 = client.post(
        "/api/v2/portfolio/books/manual/import-csv",
        json={
            "csv_text": csv_payload,
            "mark_prices": {"AAPL": 192.0},
        },
    )
    assert r_imp2.status_code == 200, r_imp2.text
    imp2 = r_imp2.json()
    assert imp2["imported_count"] == 0
    assert imp2["deduped_count"] == 2

    # Confirm local_paper still has 0 manual fills
    db = database.SessionLocal()
    try:
        assert db.query(ExecutionFill).filter_by(account_id=local_acct_id).count() == 0
        assert db.query(ExecutionFill).filter_by(account_id=imp1["account_id"]).count() == 2
    finally:
        db.close()

    r_manual_detail = client.get("/api/v2/portfolio/books/manual_imported")
    assert r_manual_detail.status_code == 200
    assert r_manual_detail.json()["attribution_state"] == "UNATTRIBUTED"

    # 5. POST /api/v2/portfolio/allocate: skfolio optimization + execution_model cost drag + INFEASIBLE
    rng = np.random.default_rng(42)
    n_obs = 120
    mkt = rng.normal(0.0005, 0.01, size=(n_obs, 1))
    rets_mat = mkt @ np.array([[0.9, 1.0, 1.3, 0.6]]) + rng.normal(0.0, [0.008, 0.010, 0.016, 0.005], size=(n_obs, 4))
    returns_payload = {
        "AAPL": rets_mat[:, 0].tolist(),
        "MSFT": rets_mat[:, 1].tolist(),
        "NVDA": rets_mat[:, 2].tolist(),
        "SPY": rets_mat[:, 3].tolist(),
    }

    r_alloc = client.post(
        "/api/v2/portfolio/allocate",
        json={
            "method": "hrp",
            "returns": returns_payload,
            "current_weights": {"AAPL": 0.40, "MSFT": 0.30, "NVDA": 0.20, "SPY": 0.10},
            "min_weight": 0.05,
            "max_weight": 0.50,
            "notional": 100_000.0,
        },
    )
    assert r_alloc.status_code == 200, r_alloc.text
    alloc = r_alloc.json()
    assert alloc["status"] == "OK"
    assert alloc["engine"] == "skfolio"
    assert alloc["cost_model"] == "backtest.execution_model"
    assert sum(alloc["weights"].values()) == pytest.approx(1.0, abs=1e-5)
    assert set(alloc["deltas"].keys()) == {"AAPL", "MSFT", "NVDA", "SPY"}
    assert alloc["estimated_cost_drag_bps"] > 0.0

    # Conflicting bounds (4 * 0.20 < 1.0) MUST return explicit INFEASIBLE (never silent fallback)
    r_infeas = client.post(
        "/api/v2/portfolio/allocate",
        json={
            "method": "min_cvar",
            "returns": returns_payload,
            "max_weight": 0.20,
        },
    )
    assert r_infeas.status_code == 200, r_infeas.text
    infeas = r_infeas.json()
    assert infeas["status"] == "INFEASIBLE"
    assert infeas["weights"] == {}
    assert infeas["infeasibility_reason"] and "max_weight" in infeas["infeasibility_reason"]

    # 6. Trade Journal & Editable Post-Trade Reflection Notes preserving frozen_judgment_hash
    r_journal = client.get("/api/v2/portfolio/journal", params={"book_type": "manual_imported"})
    assert r_journal.status_code == 200, r_journal.text
    j_entries = r_journal.json()["entries"]
    assert len(j_entries) == 2
    first_entry = j_entries[0]
    entry_id = first_entry["entry_id"]
    orig_j_hash = first_entry["frozen_judgment_hash"]
    assert len(orig_j_hash) == 64
    assert first_entry["attribution_tag"] == "UNATTRIBUTED"
    assert first_entry["entry_bar_timestamp_utc"] is not None
    assert "replay_cutoff_utc=" in first_entry["replay_jump_url"]

    r_note = client.patch(
        f"/api/v2/portfolio/journal/{entry_id}/note",
        json={
            "reason_note": "Followed breakout plan cleanly.",
            "deviation_note": "Exited 1 bar early ahead of FOMC.",
            "next_rule_to_test": "Hold until close below EMA20",
            "tags": ["discipline", "fomc"],
        },
    )
    assert r_note.status_code == 200, r_note.text
    note_resp = r_note.json()
    assert note_resp["frozen_judgment_preserved"] is True
    assert note_resp["frozen_judgment_hash"] == orig_j_hash
    assert note_resp["post_trade_note"]["tags"] == ["discipline", "fomc"]

    # Re-fetch journal to verify attribution remained UNATTRIBUTED and hash remained bit-identical
    r_journal2 = client.get("/api/v2/portfolio/journal", params={"book_type": "manual_imported"})
    updated_entry = next(e for e in r_journal2.json()["entries"] if e["entry_id"] == entry_id)
    assert updated_entry["frozen_judgment_hash"] == orig_j_hash
    assert updated_entry["attribution_tag"] == "UNATTRIBUTED"
    assert updated_entry["post_trade_note"]["reason_note"] == "Followed breakout plan cleanly."


def test_research_replay_blocks_non_pit_and_post_cutoff_sec_and_short_warmup_stays_null(v2_env) -> None:
    client, store, _ = v2_env

    # Short 10-bar series: every indicator (ema20/sma60/rsi14/atr14) MUST remain None (never 0 or 50)
    short_bars = _make_daily_bars(n_days=10, start=date(2026, 2, 2), start_price=50.0)
    store.commit_snapshot(
        symbol="MSFT",
        raw_bars=short_bars,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2026-03-01T00:00:00Z",
    )

    db = database.SessionLocal()
    try:
        # Non-PIT yfinance snapshot for MSFT -> blocked in replay mode
        db.add(
            FundamentalSnapshotRecord(
                symbol="MSFT",
                canonical_symbol="MSFT",
                name="Microsoft Corp",
                market="us_equity",
                currency="USD",
                sector="Technology",
                gross_margin=0.69,
                source="yfinance",
                quality_status="DELAYED",
                disclosed_at_utc=datetime(2026, 1, 15, 0, 0, 0),
                available_at_utc=datetime(2026, 1, 15, 0, 0, 0),
            )
        )
        # Post-cutoff SEC PIT snapshot for AMD -> excluded when replay_cutoff_utc precedes disclosure
        db.add(
            FundamentalSnapshotRecord(
                symbol="AMD",
                canonical_symbol="AMD",
                name="AMD",
                market="us_equity",
                currency="USD",
                sector="Technology",
                gross_margin=0.53,
                source="sec_edgar_xbrl",
                quality_status="EOD",
                disclosed_at_utc=datetime(2026, 5, 1, 21, 0, 0),
                available_at_utc=datetime(2026, 5, 1, 21, 0, 0),
            )
        )
        db.commit()
    finally:
        db.close()

    r_short = client.get(
        "/api/v2/research/MSFT",
        params={"tf": "1d", "replay_cutoff_utc": "2026-02-20T23:59:59Z"},
    )
    assert r_short.status_code == 200, r_short.text
    short_body = r_short.json()
    assert short_body["indicators"]["latest"] == {
        "ema20": None,
        "sma60": None,
        "rsi14": None,
        "atr14": None,
    }
    assert short_body["regime"]["label"] == "INSUFFICIENT_WARMUP"
    assert short_body["sec_fundamentals"]["available"] is False
    assert short_body["sec_fundamentals"]["pit_status"] == "NON_PIT_BLOCKED"
    assert short_body["sec_fundamentals"]["metrics"] is None

    r_post = client.get(
        "/api/v2/research/AMD",
        params={"tf": "1d", "replay_cutoff_utc": "2026-04-01T23:59:59Z"},
    )
    assert r_post.status_code == 200
    assert r_post.json()["sec_fundamentals"]["pit_status"] == "POST_CUTOFF_EXCLUDED"
    assert r_post.json()["sec_fundamentals"]["metrics"] is None


@pytest.mark.parametrize(
    "method",
    ["equal_weight", "inv_vol", "risk_parity", "vol_target", "hrp", "herc", "min_cvar"],
)
def test_portfolio_allocate_supports_all_7_methods_and_local_store_bars(v2_env, method: str) -> None:
    client, store, _ = v2_env
    for idx, sym in enumerate(("AAPL", "MSFT", "NVDA")):
        bars = _make_daily_bars(
            n_days=70,
            start=date(2026, 1, 2),
            start_price=100.0 + idx * 25.0,
            drift=0.25 + idx * 0.15,
        )
        store.commit_snapshot(
            symbol=sym,
            raw_bars=bars,
            interval="1d",
            source_id="alpaca_free_iex",
            adjustment="raw",
            fetched_at_utc="2026-06-01T00:00:00Z",
        )

    payload: Dict[str, Any] = {
        "method": method,
        "symbols": ["AAPL", "MSFT", "NVDA"],
        "min_weight": 0.05,
        "max_weight": 0.70,
    }
    if method == "vol_target":
        payload["target_vol"] = 0.20

    resp = client.post("/api/v2/portfolio/allocate", json=payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "OK", body
    assert body["cost_model"] == "backtest.execution_model"
    assert body["live_execution_locked_off"] is True
    assert sum(body["weights"].values()) + body["cash_weight"] == pytest.approx(1.0, abs=1e-5)


def test_research_replay_cutoff_trade_plan_and_4h_close_exact_parity(v2_env) -> None:
    client, store, _ = v2_env

    # Build daily + 4h series spanning 2026-09-01..2026-12-11 with distinct pre- vs post-cutoff regimes.
    daily_bars = _make_daily_bars(n_days=74, start=date(2026, 9, 1), start_price=135.0, drift=0.2)
    cutoff_idx = next(i for i, b in enumerate(daily_bars) if b["date"] >= "2026-11-19")
    cutoff_date = daily_bars[cutoff_idx]["date"]
    cutoff_iso = daily_bars[cutoff_idx]["available_at_utc"]

    # Force a sharp post-cutoff price regime shift so any lookahead leakage is immediately unmistakable.
    for idx in range(cutoff_idx + 1, len(daily_bars)):
        shift = 32.0 + (idx - cutoff_idx) * 0.6
        daily_bars[idx]["open"] = round(max(20.0, daily_bars[idx]["open"] - shift), 4)
        daily_bars[idx]["high"] = round(max(22.0, daily_bars[idx]["high"] - shift), 4)
        daily_bars[idx]["low"] = round(max(18.0, daily_bars[idx]["low"] - shift), 4)
        daily_bars[idx]["close"] = round(max(20.0, daily_bars[idx]["close"] - shift), 4)

    four_h_bars = _make_4h_bars([b["date"] for b in daily_bars], start_price=135.0)
    # Give post-cutoff 4h bars dramatically distinct closes to verify zero 4h drift past cutoff.
    for bar in four_h_bars:
        if bar["available_at_utc"] > cutoff_iso:
            bar["open"] = 88.0
            bar["high"] = 90.0
            bar["low"] = 85.0
            bar["close"] = 86.5

    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=daily_bars,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2026-12-12T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=four_h_bars,
        interval="4h",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2026-12-12T00:00:00Z",
    )

    # 1. Live mode baseline uses latest bar (post-cutoff regime) with replay_derived=False.
    r_live = client.get("/api/v2/research/NVDA", params={"tf": "1d", "split": "true"})
    assert r_live.status_code == 200, r_live.text
    live = r_live.json()
    assert live["trade_plan"]["available"] is True
    assert live["trade_plan"]["replay_derived"] is False
    assert live["trade_plan"]["entry"] == pytest.approx(round(live["bars"][-1]["close"], 4), abs=1e-4)
    assert live["secondary_bars_4h"][-1]["close"] == pytest.approx(
        live["resonance_matrix"]["4h"]["latest_close"], abs=1e-5
    )

    # 2. Replay mode at cutoff_iso: 4h final candle close == 4h legend close, strictly <= cutoff,
    #    and trade_plan is computed strictly from cutoff close & Wilder ATR14 with replay_derived=True.
    r_rep = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": cutoff_iso},
    )
    assert r_rep.status_code == 200, r_rep.text
    rep = r_rep.json()

    assert rep["replay_mode"] is True
    assert rep["replay_cutoff_utc"] == cutoff_iso
    assert rep["bar_count"] == cutoff_idx + 1
    assert all(b["available_at_utc"] <= cutoff_iso for b in rep["bars"])
    assert len(rep["secondary_bars_4h"]) > 0
    assert all(b["available_at_utc"] <= cutoff_iso for b in rep["secondary_bars_4h"])

    last_4h = rep["secondary_bars_4h"][-1]
    res_4h = rep["resonance_matrix"]["4h"]
    assert res_4h["bar_count"] == len(rep["secondary_bars_4h"])
    assert last_4h["available_at_utc"] == res_4h["last_available_at_utc"]
    assert last_4h["available_at_utc"] <= cutoff_iso
    assert last_4h["close"] == pytest.approx(res_4h["latest_close"], abs=1e-5)
    assert last_4h["close"] != pytest.approx(86.5, abs=1e-3)

    # Trade plan strictly derived from cutoff bar close & Wilder ATR14 (never post-cutoff price!)
    cutoff_close = float(rep["bars"][-1]["close"])
    cutoff_atr14 = float(rep["indicators"]["latest"]["atr14"])
    plan = rep["trade_plan"]
    assert plan["available"] is True
    assert plan["replay_derived"] is True
    assert plan["basis"] == "wilder_atr14"
    assert plan["as_of_utc"] == cutoff_iso
    assert plan["as_of_date"] == cutoff_date
    assert plan["entry"] == pytest.approx(round(cutoff_close, 4), abs=1e-4)
    assert plan["stop_loss"] == pytest.approx(round(cutoff_close - 1.5 * cutoff_atr14, 4), abs=1e-4)
    assert plan["take_profit"] == pytest.approx(round(cutoff_close + 3.0 * cutoff_atr14, 4), abs=1e-4)
    assert plan["entry"] != pytest.approx(live["trade_plan"]["entry"], abs=1.0)

    # 3. Mid-day & fractional-second cutoffs must preserve exact UTC parity on both 1d and 4h.
    midday_cutoff = f"{cutoff_date}T18:00:00Z"
    r_mid = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": midday_cutoff},
    )
    assert r_mid.status_code == 200, r_mid.text
    mid = r_mid.json()
    assert all(b["available_at_utc"] <= midday_cutoff for b in mid["bars"])
    assert all(b["available_at_utc"] <= midday_cutoff for b in mid["secondary_bars_4h"])
    assert mid["secondary_bars_4h"][-1]["available_at_utc"] == midday_cutoff
    assert mid["secondary_bars_4h"][-1]["close"] == pytest.approx(
        mid["resonance_matrix"]["4h"]["latest_close"], abs=1e-5
    )

    frac_cutoff = cutoff_iso.replace("Z", ".500Z")
    r_frac = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": frac_cutoff},
    )
    assert r_frac.status_code == 200, r_frac.text
    frac = r_frac.json()
    assert frac["bar_count"] == rep["bar_count"]
    assert len(frac["secondary_bars_4h"]) == len(rep["secondary_bars_4h"])
    assert frac["trade_plan"] == rep["trade_plan"]

    # 4. Mutate all post-cutoff 1d + 4h bars wildly -> replay trade_plan & 4h final close stay bit-identical.
    mut_daily = [dict(b) for b in daily_bars]
    for b in mut_daily[cutoff_idx + 1 :]:
        b["open"] = 9999.0
        b["high"] = 10100.0
        b["low"] = 9900.0
        b["close"] = 10050.0
    mut_4h = [dict(b) for b in four_h_bars]
    for b in mut_4h:
        if b["available_at_utc"] > cutoff_iso:
            b["open"] = 9999.0
            b["high"] = 10100.0
            b["low"] = 9900.0
            b["close"] = 10050.0
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=mut_daily,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        mode="replace",
        fetched_at_utc="2026-12-13T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=mut_4h,
        interval="4h",
        source_id="alpaca_free_iex",
        adjustment="raw",
        mode="replace",
        fetched_at_utc="2026-12-13T00:00:00Z",
    )
    r_rep_after = client.get(
        "/api/v2/research/NVDA",
        params={"tf": "1d", "split": "true", "replay_cutoff_utc": cutoff_iso},
    )
    assert r_rep_after.status_code == 200, r_rep_after.text
    rep_after = r_rep_after.json()
    assert rep_after["trade_plan"] == rep["trade_plan"]
    assert rep_after["resonance_matrix"]["4h"] == rep["resonance_matrix"]["4h"]
    assert rep_after["secondary_indicators"]["latest"] == rep["secondary_indicators"]["latest"]
    for key in ("date", "bar_start_utc", "bar_end_utc", "available_at_utc", "open", "high", "low", "close", "volume"):
        assert rep_after["secondary_bars_4h"][-1][key] == rep["secondary_bars_4h"][-1][key]


def test_privacy_egress_scrubber_thread_safe_ring_integrity() -> None:
    scrubber = PrivacyEgressScrubber(max_entries=10)
    errors: List[Exception] = []

    def _worker(tid: int) -> None:
        try:
            for j in range(10):
                scrubber.scrub_payload(
                    {
                        "prompt": f"worker={tid} step={j} sk-example-canary-{tid:02d}{j:02d}1234567890",
                        "account_balance": 99999.0,
                    },
                    provider="openai",
                )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    log = scrubber.get_egress_audit_log()
    assert len(log) == 10
    assert all("99999" not in entry["scrubbed_preview"] for entry in log)
    assert all("sk-example-canary-" not in entry["scrubbed_preview"] for entry in log)
