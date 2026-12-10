"""V6.1 tests: Production Quantitative Analysis Engine, 1-Click Shadow Launch, and /predictions ModelCard Resilience."""

from __future__ import annotations

import math
from datetime import date, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

import database
from config import settings
import engine.quant_analysis as quant_analysis_module
from engine.quant_analysis import (
    analyze_symbol_quant,
    launch_quant_strategy_to_shadow,
    scan_quant_analysis_radar,
)
from main import app
from ml.predictor_5y import build_standardized_model_card
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


def _synthetic_bars(*, start_px: float = 100.0, drift: float = 0.0022, vol: float = 0.015, n: int = 240):
    bars = []
    px = float(start_px)
    d = date(2024, 6, 3)
    created = 0
    while created < n:
        if d.weekday() < 5:
            # Oscillate enough to trigger multiple pullback/breakout/momentum signal events over 240 trading days
            wave = math.sin(created * 0.28) * vol + math.cos(created * 0.09) * (vol * 0.6)
            ret = drift + wave
            open_px = px
            close_px = max(2.0, open_px * (1.0 + ret))
            high_px = max(open_px, close_px) * 1.012
            low_px = min(open_px, close_px) * 0.988
            volume = float(2_500_000 * (1.0 + 0.65 * max(0.0, math.sin(created * 0.45))))
            bars.append(
                {
                    "date": d.isoformat(),
                    "open": round(open_px, 4),
                    "high": round(high_px, 4),
                    "low": round(low_px, 4),
                    "close": round(close_px, 4),
                    "volume": round(volume, 2),
                }
            )
            px = close_px
            created += 1
        d += timedelta(days=1)
    return bars


def _synthetic_universe_map():
    return {
        "NVDA": _synthetic_bars(start_px=110.0, drift=0.0034, vol=0.014, n=220),
        "AVGO": _synthetic_bars(start_px=145.0, drift=0.0026, vol=0.012, n=220),
        "MSFT": _synthetic_bars(start_px=400.0, drift=0.0018, vol=0.008, n=220),
        "AMD": _synthetic_bars(start_px=130.0, drift=-0.0010, vol=0.018, n=220),
        "QQQ": _synthetic_bars(start_px=450.0, drift=0.0014, vol=0.007, n=220),
    }


def _cleanup_engine_ids(*, version_ids=(), deployment_ids=()):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep_ids = [int(x) for x in deployment_ids]
        ver_ids = [int(x) for x in version_ids]
        if dep_ids:
            db.query(EngineFormalSignal).filter(EngineFormalSignal.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualOrder).filter(EngineVirtualOrder.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualValuation).filter(EngineVirtualValuation.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).delete(synchronize_session=False)
        if ver_ids:
            db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).delete(
                synchronize_session=False
            )
        db.commit()
    finally:
        db.close()


def test_v61_symbol_quant_analysis_6dim_scorecard_signals_and_plan():
    bars = _synthetic_bars(start_px=120.0, drift=0.0032, vol=0.014, n=240)
    res = analyze_symbol_quant("NVDA", period="2y", bars_override=bars)

    assert res["available"] is True
    assert res["symbol"] == "NVDA"
    assert res["market"] == "US"
    assert res["bars_count"] == 240
    assert 5.0 <= res["composite_score"] <= 98.0
    assert len(res["dimensions"]) == 5
    for dim in res["dimensions"]:
        assert 0.0 <= dim["score"] <= 100.0
        assert dim["label_zh"]
        assert dim["summary_zh"]

    # ATR observation plan must maintain stop < close < T1 < T2
    plan = res["observation_plan"]
    assert plan is not None
    assert plan["stop_loss_price"] < res["last_close"] < plan["target_1_price"] < plan["target_2_price"]
    assert plan["risk_reward_ratio"] > 0

    # 6 practical signals must be evaluated with empirical NEXT_OPEN backtest fields
    assert len(res["signals_backtest"]) == 6
    assert any(s["historical_samples"] > 0 for s in res["signals_backtest"])
    for signal in res["signals_backtest"]:
        for horizon in (5, 10, 20):
            samples = signal[f"sample_count_{horizon}d"]
            assert isinstance(samples, int)
            assert samples >= 0
            if samples < 10:
                assert signal[f"win_rate_{horizon}d_pct"] is None
                assert signal[f"profit_factor_{horizon}d"] is None

    # Direct production generation blueprint must target semiconductor pool for NVDA
    bp = res["strategy_blueprint"]
    assert bp is not None
    assert bp["universe_ref"] == "theme:semiconductor"
    assert bp["benchmark_symbol"] == "QQQ"
    assert "NVDA" in bp["copilot_prompt_zh"]
    assert len(res["bullish_points_zh"]) >= 1
    assert len(res["caution_points_zh"]) >= 1


def test_v61_signal_horizon_samples_and_ten_day_selection_are_independent(monkeypatch):
    bars = _synthetic_bars(start_px=120.0, drift=0.0032, vol=0.014, n=240)
    monkeypatch.setattr(
        quant_analysis_module,
        "_evaluate_events_on_df",
        lambda *args, **kwargs: [{"placeholder": True}],
    )

    def _summary_with(sample_10d: int):
        return {
            "total_events": 20,
            "horizons": {
                "5d": {
                    "sample_count": 12,
                    "win_rate_pct": 64.2,
                    "avg_return_pct": 0.8,
                    "profit_factor": 1.75,
                },
                "10d": {
                    "sample_count": sample_10d,
                    "win_rate_pct": 88.8,
                    "avg_return_pct": 3.2,
                    "profit_factor": 4.2,
                },
                "20d": {
                    "sample_count": 10,
                    "win_rate_pct": 57.1,
                    "avg_return_pct": 1.4,
                    "profit_factor": 1.3,
                },
            },
            "verdict_plain_zh": "多周期样本统计",
        }

    for sample_10d, should_recommend in ((9, False), (10, True)):
        monkeypatch.setattr(
            quant_analysis_module,
            "summarize_signal_events",
            lambda *args, **kwargs: _summary_with(sample_10d),
        )
        res = analyze_symbol_quant("NVDA", period="2y", bars_override=bars)
        signals = res["signals_backtest"]

        assert all(s["historical_samples"] == 20 for s in signals)
        assert all(s["sample_count_5d"] == 12 for s in signals)
        assert all(s["sample_count_10d"] == sample_10d for s in signals)
        assert all(s["sample_count_20d"] == 10 for s in signals)
        assert all(s["win_rate_5d_pct"] == 64.2 for s in signals)
        assert all(s["profit_factor_5d"] == 1.75 for s in signals)
        assert all(s["win_rate_20d_pct"] == 57.1 for s in signals)
        assert all(s["profit_factor_20d"] == 1.3 for s in signals)

        if should_recommend:
            assert all(s["win_rate_10d_pct"] == 88.8 for s in signals)
            assert all(s["profit_factor_10d"] == 4.2 for s in signals)
            assert res["strategy_blueprint"]["recommended_signal_id"] is not None
        else:
            # Total events and the other horizons are sufficient, but they must not
            # qualify the unavailable 10-day statistic or drive 10-day selection.
            assert all(s["win_rate_10d_pct"] is None for s in signals)
            assert all(s["profit_factor_10d"] is None for s in signals)
            assert res["strategy_blueprint"]["recommended_signal_id"] is None


def test_v61_quant_analysis_insufficient_bars_honest_fallback():
    tiny_bars = _synthetic_bars(n=12)
    res = analyze_symbol_quant("AAPL", period="1y", bars_override=tiny_bars)
    assert res["available"] is False
    assert "不足" in res["reason_zh"]


def test_v61_quant_analysis_radar_scans_and_sorts_descending():
    bars_map = _synthetic_universe_map()
    res = scan_quant_analysis_radar(
        universe_ref="pool:US",
        max_symbols=6,
        bars_by_symbol_override=bars_map,
    )
    assert res["available"] is True
    assert res["scanned_count"] == len(bars_map)
    scores = [item["composite_score"] for item in res["items"]]
    assert scores == sorted(scores, reverse=True)
    # Strong drifting NVDA should outscore negative-drift AMD
    score_by_sym = {item["symbol"]: item["composite_score"] for item in res["items"]}
    assert score_by_sym["NVDA"] > score_by_sym["AMD"]
    assert "六维量化体检" in res["headline_plain_zh"]


def test_v61_launch_quant_strategy_to_shadow_creates_running_virtual_deployment():
    bars_map = _synthetic_universe_map()
    ver_id = None
    dep_id = None
    try:
        launched = launch_quant_strategy_to_shadow(
            "NVDA",
            payload={"verify_now": True, "run_initial_step": True, "period": "1y"},
            bars_by_symbol_override=bars_map,
        )
        ver_id = launched["version_id"]
        dep_id = launched["deployment"]["id"]

        assert launched["ok"] is True
        assert launched["symbol"] == "NVDA"
        assert launched["deployment"]["mode"] == "VIRTUAL_PAPER"
        assert launched["deployment"]["status"] in ("RUNNING", "PAUSED")
        assert launched["draft"]["code_hash"]
        assert "自动影子盘" in launched["summary_plain_zh"]
    finally:
        _cleanup_engine_ids(
            version_ids=[ver_id] if ver_id else (),
            deployment_ids=[dep_id] if dep_id else (),
        )


def test_v61_quant_analysis_cloud_public_access_without_admin_while_live_locked(monkeypatch):
    """Cloud visitors (role=public) must access all V6.1 quant analysis & shadow launch routes without admin login,
    while live trading boundaries remain strictly 403."""
    bars_map = _synthetic_universe_map()
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-v61-gw-token")

    with (
        patch("engine.quant_analysis.gateway.get_historical_bars", side_effect=lambda sym, **kw: bars_map.get(sym, bars_map["NVDA"])),
        patch("engine.ai_strategy_copilot.execute_portfolio_backtest_request") as mock_bt,
        patch("api.engine.launch_quant_strategy_to_shadow") as mock_launch,
    ):
        mock_bt.return_value = {"metrics": {"total_return_pct": 12.4, "sharpe": 1.15, "max_drawdown_pct": 8.2, "trade_count": 9}}
        mock_launch.return_value = {
            "ok": True,
            "symbol": "NVDA",
            "draft": {
                "prompt": "test prompt",
                "synthesis_mode": "DETERMINISTIC_QUANT_ENGINE",
                "archetype": "volume_money_flow",
                "archetype_label_zh": "量价资金共振主升浪",
                "name_zh": "NVDA 同线量化实战（影子盘）",
                "code_hash": "abc1234567890",
                "universe_ref": "theme:semiconductor",
                "universe_label_zh": "半导体与晶圆设备池",
                "benchmark_symbol": "QQQ",
                "max_allowed_dd_pct": 16.0,
                "dsl": {"top_n": 4, "rebalance": "weekly"},
                "source_code": "top_n = 4",
                "referenced_fields": ["close", "sma_20"],
                "explanation": {},
                "readiness": {"verdict": "PASS"},
                "backtest": None,
                "backtest_error": None,
                "generated_at": "2026-12-01T00:00:00Z",
            },
            "version_id": 9991,
            "version_tag": "v1.test",
            "deployment": {
                "id": 8881,
                "name_zh": "NVDA 同线量化实战（影子盘）",
                "version_id": 9991,
                "version_tag": "v1.test",
                "mode": "VIRTUAL_PAPER",
                "classification": "RESEARCH_OBSERVE",
                "universe_ref": "theme:semiconductor",
                "benchmark_symbol": "QQQ",
                "timeframe": "1d",
                "initial_capital": 100000.0,
                "cash": 100000.0,
                "current_equity": 100000.0,
                "total_return_pct": 0.0,
                "peak_equity": 100000.0,
                "max_drawdown_pct": 0.0,
                "max_allowed_dd_pct": 16.0,
                "status": "RUNNING",
                "guardian_state": "HEALTHY",
            },
            "initial_step": {"processed_bars": 5},
            "summary_plain_zh": "已投入自动影子虚拟盘。",
        }

        client = TestClient(app)
        pub_headers = {
            "X-QuantPilot-Service-Secret": "test-v61-gw-token",
            "X-QuantPilot-User-Role": "public",
        }

        r_radar = client.get("/api/engine/quant-analysis/radar?universe_ref=pool:US&max_symbols=5", headers=pub_headers)
        assert r_radar.status_code == 200, r_radar.text
        radar_data = r_radar.json()
        assert radar_data["available"] is True
        assert radar_data["scanned_count"] >= 1

        r_sym = client.get("/api/engine/quant-analysis/NVDA?period=1y", headers=pub_headers)
        assert r_sym.status_code == 200, r_sym.text
        sym_data = r_sym.json()
        assert sym_data["available"] is True
        assert sym_data["symbol"] == "NVDA"
        assert len(sym_data["dimensions"]) == 5

        r_launch_pub = client.post("/api/engine/quant-analysis/NVDA/launch-shadow", json={}, headers=pub_headers)
        assert r_launch_pub.status_code == 403, r_launch_pub.text

        admin_headers = {
            "X-QuantPilot-Service-Secret": "test-v61-gw-token",
            "X-QuantPilot-User-Role": "admin",
        }
        r_launch_admin = client.post("/api/engine/quant-analysis/NVDA/launch-shadow", json={}, headers=admin_headers)
        assert r_launch_admin.status_code == 200, r_launch_admin.text
        assert r_launch_admin.json()["ok"] is True

        # Live trading endpoints MUST stay 403 for public cloud visitors
        assert client.get("/api/trading/accounts", headers=pub_headers).status_code == 403
        assert client.post("/api/trading/unlock-live", json={"confirmation_text": "UNLOCK"}, headers=pub_headers).status_code == 403


def test_v61_predictions_model_card_nested_window_contract_preserved():
    """Verify build_standardized_model_card emits structured train_window/oos_window objects
    matching OpenAPI ModelCardWindow (which frontend predictions/page.tsx now safely formats)."""
    mc = build_standardized_model_card(
        oos_scorecard={
            "train_samples": 13825,
            "oos_samples": 3393,
            "embargo_days": 11,
            "long_roc_auc": 0.5412,
            "long_brier_score": 0.221,
            "long_ece": 0.031,
            "long_roc_auc_ci_95": [0.512, 0.571],
        },
        symbols_count=12,
    )
    assert isinstance(mc["train_window"], dict)
    assert isinstance(mc["oos_window"], dict)
    assert mc["train_window"]["sample_count"] == 13825
    assert mc["oos_window"]["sample_count"] == 3393
    assert mc["oos_window"]["embargo_days"] == 11
    assert isinstance(mc["missingness"], dict)
    assert isinstance(mc["calibration"], dict)
    assert isinstance(mc["null_baseline"], dict)
    assert isinstance(mc["confidence_interval_95"], dict)
