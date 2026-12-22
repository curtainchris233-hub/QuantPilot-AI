from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "QuantPilot AI"

def test_settings_health():
    response = client.get("/api/settings/health")
    assert response.status_code == 200
    data = response.json()
    assert data["database_connected"] is True
    build = data.get("build") or {}
    assert build.get("backend_version") == data["version"]
    assert "backend_git_sha" in build
    assert build.get("db_schema_version") == data.get("db_schema_version")

def test_adapters_status_retired():
    response = client.get("/api/settings/adapters")
    assert response.status_code == 410
    assert response.json()["code"] == "ENDPOINT_RETIRED"
    assert "adapters" not in response.json()

def test_backtest_strategies_list():
    response = client.get("/api/backtest/strategies")
    assert response.status_code == 200
    strats = response.json()
    assert len(strats) >= 3


def test_settings_health_honest_cache_fields():
    response = client.get("/api/settings/health")
    assert response.status_code == 200
    data = response.json()
    assert "redis_configured" in data
    assert "redis_connected" in data
    assert "进程内缓存" in data["cache_type"]


def test_settings_config_persistence_and_validation():
    from runtime_config import reset_runtime_config

    reset_runtime_config()
    try:
        get_res = client.get("/api/settings/config")
        assert get_res.status_code == 200
        body = get_res.json()
        assert body["persisted"] is True
        assert body["config"]["scoring_weights"]["investment_weight"] == 0.50

        upd = client.post(
            "/api/settings/config",
            json={
                "scoring_weights": {"investment_weight": 0.65, "timing_weight": 0.35, "risk_penalty": 0.30},
                "decision_thresholds": {"l2_min_investment": 78.0},
            },
        )
        assert upd.status_code == 200
        upd_body = upd.json()
        assert upd_body["status"] == "UPDATED"
        assert upd_body["persisted"] is True
        assert upd_body["config"]["scoring_weights"]["investment_weight"] == 0.65
        assert upd_body["config"]["decision_thresholds"]["l2_min_investment"] == 78.0

        # Read back from database to verify persistence
        get_after = client.get("/api/settings/config")
        assert get_after.status_code == 200
        assert get_after.json()["config"]["scoring_weights"]["investment_weight"] == 0.65
        assert get_after.json()["config"]["decision_thresholds"]["l2_min_investment"] == 78.0

        # Unknown keys only -> NO_CHANGE with rejected_keys
        no_chg = client.post("/api/settings/config", json={"scoring_weights": {"unknown_key": 1}})
        assert no_chg.status_code == 200
        assert no_chg.json()["status"] == "NO_CHANGE"
        assert no_chg.json()["rejected_keys"]["scoring_weights"] == ["unknown_key"]

        # Out-of-range value -> 400
        bad = client.post("/api/settings/config", json={"scoring_weights": {"risk_penalty": 1.5}})
        assert bad.status_code == 400
        assert bad.json()["detail"]["code"] == "OUT_OF_RANGE"
    finally:
        reset_runtime_config()


# ======================================================================
# Milestone M2 API & Account Init Tests (F3, F5, F6, F7, F8, H3/H8/H10)
# ======================================================================


class _StubRedis:
    def __init__(self, fail_ping: bool = False) -> None:
        self.fail_ping = fail_ping
        self.store: dict[str, str] = {}

    def ping(self) -> bool:
        if self.fail_ping:
            raise ConnectionError("redis down")
        return True

    def get(self, key: str):
        return self.store.get(key)

    def setex(self, key: str, ttl: int, val: str) -> bool:
        self.store[key] = val
        return True

    def scan_iter(self, match: str = "*"):
        return iter(())

    def delete(self, *keys: str) -> int:
        return 0


def test_settings_health_redis_disabled_default(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", False)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is False
    assert data["redis_connected"] is None
    assert data["redis_error"] is None
    assert "进程内缓存" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"
    assert data["status"] == "HEALTHY"


def test_settings_health_redis_enabled_unreachable_degrades(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(
        gateway,
        "cache",
        DualModeCache(use_redis=True, redis_client=_StubRedis(fail_ping=True)),
    )

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is False
    assert data["redis_error"] == "ConnectionError"
    assert "进程内缓存" in data["cache_type"]
    assert "降级" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"
    assert data["status"] == "HEALTHY"


def test_settings_health_redis_enabled_connected_live(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(
        gateway,
        "cache",
        DualModeCache(use_redis=True, redis_client=_StubRedis(fail_ping=False)),
    )

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is True
    assert data["redis_error"] is None
    assert "Redis" in data["cache_type"]
    assert "LRU" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "redis"


def test_settings_health_redis_ping_ok_but_gateway_lru_honest(monkeypatch):
    import sys
    from types import SimpleNamespace

    redis_lib = SimpleNamespace(from_url=None)
    monkeypatch.setitem(sys.modules, "redis", redis_lib)
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))
    monkeypatch.setattr(redis_lib, "from_url", lambda *a, **kw: _StubRedis(fail_ping=False))

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is True
    assert "进程内缓存" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"


def test_market_invalid_symbol_returns_structured_400():
    for path in (
        "/api/market/quote/BAD$$SYM",
        "/api/market/quotes?symbols=NVDA,BAD$$SYM",
        "/api/market/quotes?symbols=",
        "/api/market/quotes?symbols=%20,%20",
        "/api/market/bars/BAD$$SYM",
        "/api/market/fundamentals/BAD$$SYM",
    ):
        resp = client.get(path)
        assert resp.status_code == 400, f"Expected 400 for {path}, got {resp.status_code}"
        detail = resp.json()["detail"]
        assert detail["code"] == "INVALID_SYMBOL"
        assert detail["message"]


def test_market_bars_bare_array_and_invalid_param_400_h3(monkeypatch):
    from data_gateway.gateway import gateway

    sample_bars = [
        {"date": "2026-11-20", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0, "volume": 1000.0},
        {"date": "2026-11-23", "open": 104.0, "high": 108.0, "low": 103.0, "close": 107.0, "volume": 1200.0},
    ]
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, period="1y", interval="1d", force_refresh=False: sample_bars,
    )
    resp = client.get("/api/market/bars/NVDA?period=3mo&interval=1d")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert body == sample_bars

    # Restore real validation on period/interval (5m is now supported in V2.0 Phase 1; use 7m for invalid check)
    monkeypatch.undo()
    bad_interval = client.get("/api/market/bars/NVDA?period=3mo&interval=7m")
    assert bad_interval.status_code == 400
    assert bad_interval.json()["detail"]["code"] == "INVALID_PARAMETER"

    bad_period = client.get("/api/market/bars/NVDA?period=99y&interval=1d")
    assert bad_period.status_code == 400
    assert bad_period.json()["detail"]["code"] == "INVALID_PARAMETER"


def test_market_quote_and_quotes_batch_unavailable_handling(monkeypatch):
    from data_gateway.gateway import gateway
    from data_gateway.quality import QualityStatus

    def _fake_quote(sym, force_refresh=False):
        if sym == "ZZNA":
            return {
                "symbol": "ZZNA",
                "canonical_symbol": "ZZNA",
                "name": "ZZNA",
                "price": 0.0,
                "change": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "error": "unavailable",
            }
        return {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": sym,
            "price": 150.0,
            "change": 1.5,
            "change_percent": 1.0,
            "quality_status": QualityStatus.REALTIME,
            "source": "yahoo_v8",
        }

    monkeypatch.setattr(gateway, "get_quote", _fake_quote)

    single_unavail = client.get("/api/market/quote/ZZNA")
    assert single_unavail.status_code == 404
    assert single_unavail.json()["detail"]["code"] == "QUOTE_UNAVAILABLE"

    batch = client.get("/api/market/quotes?symbols=NVDA,ZZNA")
    assert batch.status_code == 200
    items = batch.json()
    assert len(items) == 2
    assert items[0]["symbol"] == "NVDA"
    assert items[1]["quality_status"] == QualityStatus.UNAVAILABLE


def test_market_fundamentals_endpoint_200_and_404(monkeypatch):
    from data_gateway.gateway import FUNDAMENTAL_22_FIELDS, gateway
    from data_gateway.quality import QualityStatus

    valid_snap = {
        "symbol": "NVDA",
        "canonical_symbol": "NVDA",
        "name": "NVIDIA Corporation",
        "market": "us_equity",
        "currency": "USD",
        **{k: None for k in FUNDAMENTAL_22_FIELDS},
        "pe_ttm": 42.5,
        "roe": 0.85,
        "provenance": {
            "source": "yfinance",
            "quality_status": QualityStatus.DELAYED,
            "fetched_at": "2026-11-24T00:00:00+00:00",
            "fallback_chain_tried": ["yfinance"],
            "cache_hit": False,
        },
    }
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym, force_refresh=False: valid_snap)
    res_ok = client.get("/api/market/fundamentals/NVDA")
    assert res_ok.status_code == 200
    body = res_ok.json()
    assert body["pe_ttm"] == 42.5
    assert body["provenance"]["quality_status"] == QualityStatus.DELAYED

    unavail_snap = {
        "symbol": "ZZNA",
        "canonical_symbol": "ZZNA",
        **{k: None for k in FUNDAMENTAL_22_FIELDS},
        "provenance": {
            "source": "none",
            "quality_status": QualityStatus.UNAVAILABLE,
            "fetched_at": "2026-11-24T00:00:00+00:00",
            "fallback_chain_tried": ["yfinance", "tencent_rt"],
            "cache_hit": False,
        },
    }
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym, force_refresh=False: unavail_snap)
    res_404 = client.get("/api/market/fundamentals/ZZNA")
    assert res_404.status_code == 404
    assert res_404.json()["detail"]["code"] == "FUNDAMENTALS_UNAVAILABLE"


def test_market_status_returns_uppercase_health_records_h10():
    from data_gateway.gateway import gateway
    from database import SessionLocal
    from models.market import DataSourceHealth

    src_ok = "z_test_api_ok"
    src_bad = "z_test_api_bad"
    try:
        gateway._record_health(src_ok, 12.5, True)
        gateway._record_health(src_bad, 88.0, False, "timeout")

        resp = client.get("/api/market/status")
        assert resp.status_code == 200
        rows = {r["source"]: r for r in resp.json()}
        assert rows[src_ok]["status"] == "HEALTHY"
        assert rows[src_bad]["status"] == "DEGRADED"
        assert rows[src_bad]["error_count"] >= 1
    finally:
        db = SessionLocal()
        try:
            db.query(DataSourceHealth).filter(
                DataSourceHealth.source_name.in_([src_ok, src_bad])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_ensure_default_account_returns_account_and_signals_recovers_f8():
    from api.signals import _get_account
    from database import (
        Base,
        DEFAULT_STARTING_CASH,
        SessionLocal,
        engine,
        ensure_default_account,
    )
    from models.trade import SimulatedAccount

    Base.metadata.create_all(bind=engine, tables=[SimulatedAccount.__table__])
    db = SessionLocal()
    saved_rows = []
    try:
        existing = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).all()
        for row in existing:
            saved_rows.append(
                {
                    "base_currency": row.base_currency,
                    "starting_cash": row.starting_cash,
                    "cash": row.cash,
                }
            )
        db.query(SimulatedAccount).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    try:
        # 1) Direct 0-arg call on empty table creates & returns readable detached SimulatedAccount
        acc = ensure_default_account()
        assert acc is not None
        assert acc.id is not None
        assert acc.cash == DEFAULT_STARTING_CASH
        assert acc.starting_cash == DEFAULT_STARTING_CASH

        # 2) Clear again and verify api/signals.py:_get_account recovers on FIRST call (no HTTP 503!)
        db_clear = SessionLocal()
        try:
            db_clear.query(SimulatedAccount).delete(synchronize_session=False)
            db_clear.commit()
        finally:
            db_clear.close()

        db_sig = SessionLocal()
        try:
            bound_acc = _get_account(db_sig)
            assert bound_acc is not None
            assert bound_acc.cash == DEFAULT_STARTING_CASH
            # Verify mutations on bound_acc commit cleanly inside caller's transaction
            bound_acc.cash = 95000.0
            db_sig.commit()
        finally:
            db_sig.close()

        db_check = SessionLocal()
        try:
            reloaded = db_check.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
            assert reloaded is not None
            assert reloaded.cash == 95000.0
        finally:
            db_check.close()
    finally:
        db_restore = SessionLocal()
        try:
            db_restore.query(SimulatedAccount).delete(synchronize_session=False)
            for item in saved_rows:
                db_restore.add(SimulatedAccount(**item))
            db_restore.commit()
        finally:
            db_restore.close()


# ======================================================================
# Milestone M2 Iteration 2 Regression Tests (C1-BUG-1, C1-BUG-5, C2-BUG-1, State 4)
# ======================================================================


def test_market_quotes_rejects_control_chars_and_unicode_whitespace_c1_bug1(monkeypatch):
    from data_gateway.gateway import gateway
    from data_gateway.quality import QualityStatus

    for bad_path in (
        "/api/market/quotes?symbols=NVDA%0D%0A",
        "/api/market/quotes?symbols=NVDA,NVDA%0D%0A",
        "/api/market/quotes?symbols=%09NVDA",
        "/api/market/quotes?symbols=NVDA,%0D%0A",
        "/api/market/quotes?symbols=NVDA%E2%80%A8",
        "/api/market/quotes?symbols=NVDA%C2%A0",
        "/api/market/quotes?symbols=AAPL.US.US",
        "/api/market/quote/AAPL.US.US",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 400, f"Expected 400 for {bad_path}, got {resp.status_code}"
        detail = resp.json()["detail"]
        assert detail["code"] == "INVALID_SYMBOL"

    # Valid ASCII-space-padded batch still works cleanly.
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 120.0,
            "quality_status": QualityStatus.REALTIME,
            "source": "yahoo_v8",
        },
    )
    ok_resp = client.get("/api/market/quotes?symbols=%20NVDA%20,%20AAPL%20")
    assert ok_resp.status_code == 200
    assert [row["symbol"] for row in ok_resp.json()] == ["NVDA", "AAPL"]


def test_market_bars_rejects_empty_period_or_interval_c1_bug5():
    for bad_path in (
        "/api/market/bars/NVDA?period=&interval=1d",
        "/api/market/bars/NVDA?period=1y&interval=",
        "/api/market/bars/NVDA?period=%20&interval=1d",
        "/api/market/bars/NVDA?period=1y&interval=%20",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 400, f"Expected 400 for {bad_path}, got {resp.status_code}"
        assert resp.json()["detail"]["code"] == "INVALID_PARAMETER"


def test_settings_health_state4_closes_ephemeral_redis_client(monkeypatch):
    import sys
    from types import SimpleNamespace

    redis_lib = SimpleNamespace(from_url=None)
    monkeypatch.setitem(sys.modules, "redis", redis_lib)
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    class _ClosableStubRedis(_StubRedis):
        def __init__(self, fail_ping: bool = False) -> None:
            super().__init__(fail_ping=fail_ping)
            self.closed = False

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))

    for fail_ping, expected_connected in ((False, True), (True, False)):
        stub = _ClosableStubRedis(fail_ping=fail_ping)
        monkeypatch.setattr(redis_lib, "from_url", lambda *a, _s=stub, **kw: _s)
        resp = client.get("/api/settings/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["redis_configured"] is True
        assert data["redis_connected"] is expected_connected
        assert stub.closed is True


def test_ensure_default_account_cold_db_ddl_race_and_wal_snapshot_c2_bug1(tmp_path, monkeypatch):
    import threading
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    import database
    from models.trade import SimulatedAccount

    # Part A: 8-thread cold-DB DDL race (brand-new DB without simulated_account table yet)
    for trial in range(5):
        cold_db = tmp_path / f"cold_{trial}.db"
        eng = create_engine(
            f"sqlite:///{cold_db}",
            connect_args={"check_same_thread": False, "timeout": 10},
            future=True,
        )
        local_sm = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        monkeypatch.setattr(database, "engine", eng)
        monkeypatch.setattr(database, "SessionLocal", local_sm)

        barrier = threading.Barrier(8)
        results = []
        errors = []

        def _cold_worker():
            try:
                barrier.wait(timeout=5)
                acc = database.ensure_default_account()
                results.append(acc)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_cold_worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        try:
            assert errors == [], f"Trial {trial} raised errors: {errors}"
            assert len(results) == 8
            assert all(a is not None for a in results), f"Trial {trial} returned None: {results}"
            assert all(a.cash == database.DEFAULT_STARTING_CASH for a in results)
            check_db = local_sm()
            try:
                assert check_db.query(SimulatedAccount).count() == 1
            finally:
                check_db.close()
        finally:
            eng.dispose()

    # Part B: 2-session WAL open-BEGIN snapshot contention (sequential + concurrent)
    for mode in ("sequential", "concurrent"):
        wal_db = tmp_path / f"wal_{mode}.db"
        eng = create_engine(
            f"sqlite:///{wal_db}",
            connect_args={"check_same_thread": False, "timeout": 10},
            future=True,
        )
        with eng.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
        database.Base.metadata.create_all(bind=eng, tables=[SimulatedAccount.__table__])
        local_sm = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        monkeypatch.setattr(database, "engine", eng)
        monkeypatch.setattr(database, "SessionLocal", local_sm)

        s1 = local_sm()
        s2 = local_sm()
        try:
            # Open read snapshots in BOTH sessions while table is empty
            assert s1.query(SimulatedAccount).first() is None
            assert s2.query(SimulatedAccount).first() is None

            if mode == "sequential":
                a1 = database.ensure_default_account(s1)
                a2 = database.ensure_default_account(s2)
            else:
                bar2 = threading.Barrier(2)
                out = [None, None]

                def _wal_worker(idx, sess):
                    bar2.wait(timeout=5)
                    out[idx] = database.ensure_default_account(sess)

                t1 = threading.Thread(target=_wal_worker, args=(0, s1))
                t2 = threading.Thread(target=_wal_worker, args=(1, s2))
                t1.start()
                t2.start()
                t1.join(timeout=10)
                t2.join(timeout=10)
                a1, a2 = out

            assert a1 is not None and a2 is not None
            assert a1.id == a2.id
            assert a1.cash == database.DEFAULT_STARTING_CASH
            assert a2.cash == database.DEFAULT_STARTING_CASH
            check_db = local_sm()
            try:
                assert check_db.query(SimulatedAccount).count() == 1
            finally:
                check_db.close()
        finally:
            s1.close()
            s2.close()
            eng.dispose()


def test_market_sectors_heatmap_honest_contract(monkeypatch):
    from api import market as market_api

    def fake_quote(symbol: str, force_refresh: bool = False):
        if symbol == "XLE":
            return {"symbol": symbol, "price": None, "change_percent": None, "quality_status": "UNAVAILABLE"}
        return {
            "symbol": symbol,
            "price": 100.0,
            "change_percent": 1.42 if symbol == "XLK" else -0.35,
            "quality_status": "DELAYED",
            "source": "mock",
            "updated_at": "2026-11-25T00:00:00Z",
        }

    def fake_bars(symbol: str, period: str = "3mo", interval: str = "1d"):
        if symbol == "XLE":
            return []
        return [{"date": f"2026-11-{i+1:02d}", "close": 100.0 + i * 0.5} for i in range(25)]

    monkeypatch.setattr(market_api.gateway, "get_quote", fake_quote)
    monkeypatch.setattr(market_api.gateway, "get_historical_bars", fake_bars)

    res_1d = client.get("/api/market/sectors?period=1d")
    assert res_1d.status_code == 200
    body = res_1d.json()
    assert body["period"] == "1d"
    assert len(body["items"]) == 8
    names = [it["name"] for it in body["items"]]
    assert len(set(names)) == 8  # zero duplicate sector labels
    xlk = next(it for it in body["items"] if it["symbol"] == "XLK")
    xle = next(it for it in body["items"] if it["symbol"] == "XLE")
    assert xlk["available"] is True and xlk["change_percent"] == 1.42
    assert xle["available"] is False and xle["change_percent"] is None

    res_5d = client.get("/api/market/sectors?period=5d")
    assert res_5d.status_code == 200
    xlk_5d = next(it for it in res_5d.json()["items"] if it["symbol"] == "XLK")
    assert xlk_5d["available"] is True and xlk_5d["change_percent"] > 0

    bad = client.get("/api/market/sectors?period=10y")
    assert bad.status_code == 400



