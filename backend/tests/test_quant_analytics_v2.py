"""Independent numerical checks and offline integration tests for the v2 analytics routes."""

from datetime import date, timedelta
import json
import math

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import v2_analytics
from models.market_manifest import ParquetSnapshotManifest
from quant_core import market_breadth as breadth
from quant_core import risk_analytics as risk
from quant_core.portfolio_attribution import compute_fama_macbeth
from storage.local_market_store import LocalMarketStore

ROOT = "/api/v2/analytics"


def test_tail_normal_quantile_shortfall_and_moments():
    x = np.random.default_rng(71).standard_normal(200_000)
    result = risk.compute_tail_risk(x)
    assert result["var"] == pytest.approx(1.644854, abs=0.02)
    assert result["cvar"] == pytest.approx(2.062713, abs=0.02)
    assert result["cornish_fisher_var"] == pytest.approx(1.644854, abs=0.02)
    assert abs(result["skewness"]) < 0.025 and abs(result["excess_kurtosis"]) < 0.04
    assert result["jarque_bera_p_value"] == pytest.approx(math.exp(-result["jarque_bera"] / 2))


def test_tail_boundary_mass_and_constant_data():
    result = risk.compute_tail_risk(np.arange(-15, 15))
    assert result["cvar"] == pytest.approx((15 + 0.5 * 14) / 1.5)
    flat = risk.compute_tail_risk([0.01] * 40)
    assert flat["var"] == pytest.approx(-0.01)
    assert flat["jarque_bera"] is flat["cornish_fisher_var"] is None
    assert risk.compute_tail_risk([0.01] * 19)["var"] is None


def test_drawdown_complete_open_and_initial_loss():
    result = risk.compute_drawdown_analytics([100, 120, 90, 96, 120, 123, 110])
    assert result["max_drawdown"] == pytest.approx(-0.25)
    assert [result[k] for k in ("peak_index", "trough_index", "recovery_index")] == [1, 2, 4]
    assert result["ulcer_index"] == pytest.approx(math.sqrt((0.25**2 + 0.2**2 + (13 / 123) ** 2) / 7))
    complete, running = result["episodes"]
    assert (complete["duration"], complete["recovery_days"]) == (3, 2)
    assert running["recovery_index"] is running["recovery_days"] is None
    assert risk.compute_drawdown_analytics([-0.2, 0.25], input_kind="returns")["underwater"] == pytest.approx(
        [0, -0.2, 0]
    )
    assert risk.compute_drawdown_analytics([0.01, 0.03], input_kind="returns")["episodes"] == []


def test_rolling_beta_alignment_and_causality():
    x = np.random.default_rng(67).normal(0, 0.02, 110)
    y = 0.001 + 1.5 * x
    r = risk.compute_rolling_beta(y, x)
    assert r["beta"][:59] == [None] * 59
    for key, expected in (
        ("beta", 1.5),
        ("downside_beta", 1.5),
        ("correlation", 1),
        ("r_squared", 1),
        ("alpha_annualized", 0.252),
    ):
        assert r[key][59:] == pytest.approx([expected] * 51)
    assert r["tracking_error"][-1] == pytest.approx(0.5 * x[-60:].std(ddof=1) * math.sqrt(252))
    y[83] = np.nan
    changed = risk.compute_rolling_beta(y, x)
    assert changed["beta"][:83] == r["beta"][:83]
    assert changed["beta"][83:] == [None] * 27
    assert risk.compute_rolling_beta(y, np.ones_like(y))["beta"][59] is None
    assert risk.compute_rolling_beta(x, abs(x))["downside_beta"][-1] is None


def test_meucci_independent_and_rank_one():
    w = np.ones(5) / 5
    diverse = risk.compute_effective_bets(np.eye(5), w)
    assert diverse["enb"] == pytest.approx(5)
    assert diverse["hhi"] == pytest.approx(0.2)
    assert risk.compute_effective_bets(np.ones((5, 5)), w)["enb"] == pytest.approx(1)
    assert risk.compute_effective_bets(np.zeros((5, 5)), w)["enb"] is None
    assert risk.compute_effective_bets([[1, 2], [2, 1]], [1, 1])["enb"] is None


def test_amihud_scale_and_volume_exclusions():
    prices = [100, 110, 99, 100, 110]
    r = risk.compute_amihud_liquidity(prices, [1, 1000, 0, None, 2000], 4)
    expected = (0.1 / 110000 + 0.1 / 220000) / 2
    assert r["count"] == 2
    assert r["illiquidity"] == pytest.approx(expected)
    assert r["per_million"] == pytest.approx(expected * 1e6)
    assert risk.compute_amihud_liquidity(prices, [0] * 5, 4)["illiquidity"] is None


def test_engle_granger_stationary_spread_vs_independent_walk():
    rng = np.random.default_rng(5)
    x, walk, shock = rng.normal(size=(3, 1500))
    x, walk = np.cumsum(x), np.cumsum(walk)
    ou = shock.copy()
    for i in range(1, len(ou)):
        ou[i] += 0.8 * ou[i - 1]
    stationary = risk.compute_pairs_cointegration(5 + 1.7 * x + ou, x)
    independent = risk.compute_pairs_cointegration(walk, x)
    assert stationary["hedge_ratio"] == pytest.approx(1.7, abs=0.03)
    assert stationary["half_life"] == pytest.approx(-math.log(2) / math.log(0.8), abs=1)
    assert stationary["adf_t_stat"] < independent["adf_t_stat"] - 5
    assert len(stationary["spread"]) == len(x)
    assert "MacKinnon" in stationary["note"]
    assert risk.compute_pairs_cointegration(2 * x, x)["adf_t_stat"] is None


def test_breadth_eligible_denominators_and_stale_symbols():
    index = pd.date_range("2022-01-01", periods=252)
    rising = pd.Series(np.arange(1, 253), index=index)
    panel = {
        "A": rising,
        "B": rising[::-1].set_axis(index),
        "C": rising.iloc[-20:],
        "D": rising.iloc[:-1],
        "E": pd.Series([5, 5], index=index[-2:]),
    }
    r = breadth.compute_market_internals(panel)
    assert (r["advances"], r["declines"], r["unchanged"], r["advance_decline_ratio"]) == (2, 1, 1, 2)
    assert r["pct_above_sma20"] == pytest.approx(200 / 3)
    assert r["pct_above_sma50"] == r["pct_above_sma200"] == 50
    assert r["sma_eligible"] == {"20": 3, "50": 2, "200": 2}
    assert (r["new_highs"], r["new_lows"], r["new_high_low_ratio"]) == (1, 1, 1)
    one = breadth.compute_market_internals({"A": rising})
    assert one["advance_decline_ratio"] is one["new_high_low_ratio"] is None


def test_volatility_cone_order_annualization_and_missing_current():
    logs = np.random.default_rng(9).normal(0.001, 0.02, 500)
    prices = np.exp(np.r_[0.0, logs.cumsum()])
    for row in breadth.compute_volatility_cone(prices)["windows"]:
        assert row["min"] <= row["p25"] <= row["p50"] <= row["p75"] <= row["max"]
        assert row["current"] == pytest.approx(logs[-row["window"] :].std(ddof=1) * np.sqrt(252))
        assert 0 <= row["current_percentile"] <= 100
    assert breadth.compute_volatility_cone(prices[:21])["windows"][0]["current_percentile"] is None
    prices[-1] = np.nan
    assert breadth.compute_volatility_cone(prices)["windows"][0]["current"] is None


def test_internals_align_short_undated_arrays_and_sort_long_panel():
    by_symbol = {"A": [1, 2, 3], "B": [2, 1]}
    long = pd.DataFrame(
        [
            {"symbol": symbol, "date": day, "close": close}
            for symbol, values in by_symbol.items()
            for day, close in enumerate(values, start=4 - len(values))
        ]
    )
    result = breadth.compute_market_internals(by_symbol)
    assert result["advance_decline_ratio"] == 1
    assert breadth.compute_market_internals(long.iloc[::-1]) == result


def test_dispersion_and_rolling_rank():
    r = breadth.compute_cross_sectional_dispersion([[0, 1], [0, 2], [0, 3], [0, None]], window=3)
    assert r["std"][:3] == pytest.approx(np.arange(1, 4) / np.sqrt(2))
    assert r["iqr"] == [0.5, 1.0, 1.5, None]
    assert r["rolling_percentile"] == [None, None, 100, None]


def test_variance_ratio_and_calendar_thresholds():
    x = np.tile([-0.01, 0.01], 15)
    r = breadth.compute_return_persistence(x)
    assert r["autocorrelations"][0] == pytest.approx(-29 / 30)
    assert r["variance_ratios"][0]["ratio"] == pytest.approx(0)
    assert r["variance_ratios"][0]["z_stat"] == pytest.approx(-30 / math.sqrt(29))
    assert breadth.compute_return_persistence(x[:29])["status"] == "insufficient_data"
    dates = pd.date_range("2024-01-22", periods=19)
    seasons = breadth.compute_calendar_seasonality(dates, x[:19])
    jan, feb = seasons["months"][:2]
    assert jan["win_rate"] == 0.5 and not jan["low_sample"]
    assert feb["count"] == 9 and feb["low_sample"] and feb["win_rate"] is None
    assert seasons["weekdays"][0]["count"] == 3


def test_log_return_identity_and_gaps():
    opens, closes = [90, 110, 108, 112], [100, 105, 115, 120]
    r = breadth.compute_overnight_vs_intraday(opens, closes)
    assert r["cumulative_overnight"] + r["cumulative_intraday"] == pytest.approx(math.log(120 / 100))
    missing = breadth.compute_overnight_vs_intraday([90, None, 108, 112], closes)
    assert missing["overnight"][0] is missing["intraday"][0] is None
    assert missing["count"] == 2 and missing["status"] == "partial"
    gap = breadth.compute_overnight_vs_intraday(opens, [100, None, 115, 120])
    assert gap["count"] == 1 and gap["cumulative_overnight"] == pytest.approx(math.log(112 / 115))


def _planted_panel():
    rng = np.random.default_rng(19)
    factors = rng.normal(0, 0.01, (120, 2))
    factors += [0.004, -0.002] - factors.mean(axis=0)
    betas = rng.normal(size=(12, 2))
    return 0.0003 + factors @ betas.T, factors, betas


def test_two_pass_premia_and_bartlett_standard_errors():
    assets, f, betas = _planted_panel()
    r = compute_fama_macbeth(assets, f)
    np.testing.assert_allclose(r["betas"], betas)
    np.testing.assert_allclose(r["risk_premia"], [0.004, -0.002])
    np.testing.assert_allclose(r["t_stats"], f.mean(axis=0) / f.std(axis=0, ddof=1) * math.sqrt(len(f)))
    assert r["mean_r_squared"] == pytest.approx(1)
    assert r["intercept"] == pytest.approx(0.0003)
    nw = compute_fama_macbeth(assets, f, newey_west_lag=2)
    centered = f - f.mean(axis=0)
    kernel = np.maximum(1 - np.abs(np.subtract.outer(np.arange(len(f)), np.arange(len(f)))) / 3, 0)
    se = np.sqrt(np.diag(centered.T @ kernel @ centered) / (len(f) * (len(f) - 1)))
    np.testing.assert_allclose(nw["t_stats"], f.mean(axis=0) / se)


def test_rolling_first_pass_excludes_period_being_attributed():
    assets, factors, _ = _planted_panel()
    result = compute_fama_macbeth(assets, factors, window=40)
    assert result["periods"] == 80
    np.testing.assert_allclose(np.asarray(result["gammas"])[:, 1:], factors[40:])
    factors[40] += 1
    changed = compute_fama_macbeth(assets, factors, window=40)
    assert changed["gammas"][0] == result["gammas"][0]


def test_insufficient_singular_and_nonfinite_inputs_are_json_safe():
    assets, factors, _ = _planted_panel()
    for a, f in [
        (assets[:11], factors[:11]),
        (assets[:, :3], factors),
        (assets, factors * 0),
        (assets * 0, factors),
        (assets, factors * np.nan),
    ]:
        r = compute_fama_macbeth(a, f)
        assert r["status"] == "insufficient_data" and r["reason"]
        assert r["risk_premia"] is r["t_stats"] is None
    bad = [np.inf, np.nan, None] * 25
    for result in (
        risk.compute_tail_risk(bad),
        risk.compute_drawdown_analytics(bad),
        risk.compute_rolling_beta(bad, bad),
        risk.compute_pairs_cointegration(bad, bad),
        risk.compute_amihud_liquidity(bad, bad),
        risk.compute_effective_bets([[np.inf]], [1]),
        breadth.compute_market_internals({"A": bad}),
        breadth.compute_volatility_cone(bad),
        breadth.compute_cross_sectional_dispersion({"A": bad, "B": bad}),
        breadth.compute_return_persistence(bad),
        breadth.compute_calendar_seasonality([None] * 75, bad),
        breadth.compute_overnight_vs_intraday(bad, bad),
    ):
        assert result["status"] == "insufficient_data"
        json.dumps(result, allow_nan=False)


@pytest.fixture
def local_api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'analytics.db'}")
    ParquetSnapshotManifest.__table__.create(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "lake")
    monkeypatch.setattr(store, "_open_session", sessionmaker(bind=engine))
    monkeypatch.setattr(v2_analytics, "local_market_store", store)
    app = FastAPI()
    app.include_router(v2_analytics.router)
    with TestClient(app) as client:
        yield client, store
    engine.dispose()


def _commit(store, symbol, bars):
    store.commit_snapshot(
        symbol=symbol,
        raw_bars=bars,
        interval="1d",
        source_id="alpaca_free_iex",
        adjustment="raw",
        fetched_at_utc="2025-04-01T00:00:00Z",
    )


def _bars():
    day = date(2025, 1, 2)
    rows = []
    while len(rows) < 50:
        if day.weekday() < 5:
            price = 100 + len(rows) + math.sin(len(rows))
            rows.append(
                dict(
                    date=day.isoformat(),
                    open=price - 0.5,
                    close=price,
                    low=price - 1,
                    high=price + 1,
                    volume=5000,
                    closed=True,
                    available_at_utc=f"{day}T21:00:00Z",
                )
            )
        day += timedelta(days=1)
    return rows


def test_api_closed_local_bars_cutoff_and_universe(local_api, monkeypatch):
    client, store = local_api
    rows = _bars()
    rows[-1]["closed"] = False
    rows[-2]["available_at_utc"] = "2025-05-01T00:00:00Z"
    _commit(store, "NVDA", rows)
    _commit(store, "SPY", _bars())
    monkeypatch.setattr(store, "commit_snapshot", lambda **kwargs: pytest.fail("read-only lake"))
    params = dict(symbol="nvda", replay_cutoff_utc="2025-04-01T00:00:00Z")
    r = client.post(ROOT + "/risk", json={**params, "benchmark": "SPY", "window": 20}).json()
    assert r["symbol"] == "NVDA" and r["dates"][-1] == rows[-3]["date"]
    assert r["tail_risk"]["count"] == 47 and r["rolling_beta"]["beta"][-1] == pytest.approx(1)
    assert r["liquidity"]["illiquidity"] > 0
    early = client.post(ROOT + "/risk", json={"symbol": "NVDA", "replay_cutoff_utc": rows[20]["available_at_utc"]})
    assert early.json()["dates"][-1] == rows[20]["date"]
    b = client.post(ROOT + "/breadth", json=params).json()
    assert b["securities"]["NVDA"]["dates"] == r["dates"]
    assert b["securities"]["NVDA"]["volatility_cone"]["windows"][0]["current"] > 0
    assert b["dispersion"]["active"][-3:] == [2, 1, 1]
    assert b["internals"]["active"] == 1
    basket = client.post(ROOT + "/breadth", json={"symbols": ["NVDA", "SPY", "NVDA"]}).json()
    assert set(basket["securities"]) == {"NVDA", "SPY"}


def test_api_gap_is_not_an_overnight_return(local_api):
    client, store = local_api
    rows = _bars()
    rows.pop(3)
    _commit(store, "NVDA", rows)
    b = client.post(ROOT + "/breadth", json={"symbols": ["NVDA"]}).json()
    overnight = b["securities"]["NVDA"]["overnight_vs_intraday"]
    assert overnight["excluded"] == 2 and overnight["overnight"][2:4] == [None, None]


def test_api_missing_local_data(local_api):
    client, _ = local_api
    risk_body = client.post(ROOT + "/risk", json={"symbol": "MSFT", "benchmark": "SPY"}).json()
    assert risk_body["status"] == "insufficient_data" and risk_body["tail_risk"]["var"] is None
    assert risk_body["drawdown"]["ulcer_index"] is risk_body["liquidity"]["illiquidity"] is None
    for params in ({}, {"symbol": "MSFT"}, {"symbols": ["MSFT", "AAPL"]}):
        b = client.post(ROOT + "/breadth", json=params).json()
        assert b["status"] == "insufficient_data" and b["internals"]["advances"] is None
        assert b["dispersion"]["std"] == []


def test_api_payloads_and_strict_validation(local_api, monkeypatch):
    client, store = local_api
    monkeypatch.setattr(store, "query_snapshot", lambda *a, **kw: pytest.fail("payload must stay isolated"))
    x = np.random.default_rng(25).normal(0, 0.01, 100)
    r = client.post(ROOT + "/risk", json={"returns": (1.5 * x).tolist(), "benchmark_returns": x.tolist()}).json()
    assert r["rolling_beta"]["beta"][-1] == pytest.approx(1.5)
    assert r["liquidity"] is None and r["tail_risk"]["var"] > 0
    a, f, _ = _planted_panel()
    path = ROOT + "/attribution/fama-macbeth"
    result = client.post(path, json={"asset_returns": a.tolist(), "factor_returns": f.tolist()})
    assert result.json()["risk_premia"] == pytest.approx([0.004, -0.002])
    small = client.post(path, json={"asset_returns": [[0.01]], "factor_returns": [[0.02]]})
    assert small.json()["status"] == "insufficient_data"
    assert client.post(path, json={"asset_returns": [[1], [2, 3]], "factor_returns": [[1], [1]]}).status_code == 422
    for invalid in (
        {},
        {"symbol": "MSFT", "returns": []},
        {"returns": [True]},
        {"returns": [-2]},
        {"returns": ["0.1"]},
        {"returns": [0], "benchmark_returns": []},
        {"returns": [], "confidence": 1},
        {"symbol": "../X"},
        {"returns": [], "extra": 1},
    ):
        assert client.post(ROOT + "/risk", json=invalid).status_code == 422
    assert client.post(ROOT + "/breadth", json={"replay_cutoff_utc": "invalid"}).status_code == 422


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e309"])
def test_invalid_numeric_payload_is_rejected_without_echo(local_api, token):
    client, _ = local_api
    response = client.post(
        ROOT + "/risk", content='{"returns": [0.0113, ' + token + "]}", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "returns", 1]
    assert "input" not in response.json()["detail"][0]
    json.dumps(response.json(), allow_nan=False)
