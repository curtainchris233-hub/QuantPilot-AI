"""PR-11 independent accounting, formula, availability and read-only boundary tests."""

from contextlib import closing
from datetime import date, timedelta
import json
import math
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import polars as pl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import v2_research_factors as api
from factor_lab.alpha_catalog import (
    ALPHA_IDS, ALPHA_SPECS, benjamini_hochberg_fdr, compute_alpha_factors,
    compute_vif_filter, screen_alpha_factors,
)
from factor_lab.fundamental_pit import compute_fundamental_factors, select_pit_statements
from models.market_manifest import ParquetSnapshotManifest
from research.financial_quality import compute_dupont_series, detect_accounting_anomalies
from research.local_sql_semantics import (
    FRED_BLOCKED, QueryRejected, build_semantic_catalog, execute_read_only_query,
)
from storage.local_market_store import LocalMarketStore


ROOT = "/api/v2/research"
IDS = (2, 3, 4, 11, 13, 14, 15, 18, 19, 20, 29, 31, 34, 40, 43, 46, 49, 53, 80, 88, 145, 168, 189, 191)


def _filings():
    old = dict(period_end="2022-12-31", filing_date="2023-02-15", total_assets=80)
    current = dict(period_end="2023-12-31", filing_date="2024-02-20", net_income=12, gross_profit=35,
                   total_assets=100, stockholders_equity=60, ocf=8, acceptance_datetime="2024-02-20T17:01:00Z")
    restated = dict(current, filing_date="2024-05-20", first_filed_date="2024-02-20", net_income=90,
                    acceptance_datetime="2024-05-20T15:10:00-04:00", available_at_utc="2024-05-20T19:12:00Z")
    return [restated, old, current]


def test_future_restatement_and_intraday_embargo():
    rows = _filings()
    before = compute_fundamental_factors(rows, "2024-03-01", 200)
    assert before == compute_fundamental_factors(rows[1:], "2024-03-01", 200)
    assert before == pytest.approx(dict(earnings_yield_pit=.06, book_to_market_pit=.30, roe_pit=.20,
                                        gross_profitability_pit=.35, asset_growth_pit=.25, accruals_ratio_pit=4/90))
    assert compute_fundamental_factors(rows, "2024-05-20T19:11:59Z", 200) == before
    assert compute_fundamental_factors(rows, "2024-05-20T19:12:00Z", 200)["earnings_yield_pit"] == .45
    assert compute_fundamental_factors(rows, "2024-02-20T17:00:59Z", 200)["roe_pit"] is None
    assert compute_fundamental_factors(rows, "2024-02-20T17:01:00Z", 200) == before
    assert not select_pit_statements(rows, "2023-02-15T12:00:00Z")


def test_nulls_missing_availability_and_stale():
    row = dict(_filings()[-1], net_income=0, stockholders_equity=0, gross_profit="nan")
    result = compute_fundamental_factors([row], "2024-04-01", 100)
    assert result["earnings_yield_pit"] == result["book_to_market_pit"] == 0
    assert sum(v is None for v in result.values()) == 4
    assert set(compute_fundamental_factors([row], "2024-04-01", 0).values()) == {None}
    assert set(compute_fundamental_factors(_filings(), "2025-10-01", 200).values()) == {None}
    assert not select_pit_statements([dict(row, pit_verified=False), dict(row, available_at_utc="bad"),
                                      dict(year=2022, first_filed_date="2023-01-14", net_income=1)], "2025-01-01")
    json.dumps(result, allow_nan=False)


def test_normalized_xbrl_fact_vintages_preserve_fy_and_instant():
    rows = [
        dict(metric_key=k, val=v, period_kind=kind, period_end="2023-12-31", filing_date="2024-03-01",
             vintage_seq=1, unit="USD", instrument_id="US:ABC", pit_verified=1)
        for k, v, kind in [("stockholders_equity", 25, "INSTANT"), ("net_income", 7, "ANNUAL_FY"),
                           ("net_income", 2, "Q_STANDALONE"), ("total_assets", 50, "INSTANT")]
    ]
    rows.append(dict(rows[1], val=12, vintage_seq=2, filing_date="2024-04-01", first_filed_date="2024-03-01"))
    assert compute_fundamental_factors(rows, "2024-03-15", 100)["roe_pit"] == 7/25
    assert compute_fundamental_factors(rows[::-1], "2024-04-01", 100)["roe_pit"] == 12/25
    annual = select_pit_statements(rows, "2024-03-15", annual_only=True)
    assert compute_dupont_series(annual)[0]["roe"] == 7/25
    with pytest.raises(ValueError):
        compute_fundamental_factors(rows + [dict(rows[0], instrument_id="US:DEF")], "2024-05-01")


def test_ttm_needs_four_standalone_quarters():
    rows = [dict(period_kind="Q_STANDALONE", period_end=end, net_income=i, filing_date="2024-08-20")
            for i, end in enumerate(["2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30"], 1)]
    rows.append(dict(rows[-1], net_income=55, period_kind="YTD_6M"))
    assert compute_fundamental_factors(rows, "2024-08-20", 100)["earnings_yield_pit"] == .10
    assert compute_fundamental_factors(rows[1:], "2024-08-20", 100)["earnings_yield_pit"] is None
    assert not select_pit_statements(rows, "2024-08-20", annual_only=True)


def test_ambiguous_quarter_and_zero_average_assets():
    ambiguous = dict(_filings()[-1], form="10-Q", total_assets=-80)
    result = compute_fundamental_factors([ambiguous], "2024-05-01", 200)
    assert result["earnings_yield_pit"] is None
    assert result["book_to_market_pit"] == .3
    explicit = dict(ambiguous, net_income_ttm=20, ocf_ttm=7)
    result = compute_fundamental_factors([_filings()[1], explicit], "2024-05-01", 200)
    assert result["earnings_yield_pit"] == .1 and result["accruals_ratio_pit"] is None


def _annual():
    return [dict(year=2020+i, revenue=100, cogs=50+10*i, gross_profit=50-10*i, total_assets=150,
                 net_income=9, equity=80, ebit=16, ebt=12, accounts_receivable=12+10*i,
                 inventory=10+10*i, ocf=12-10*i, total_debt=20+10*i)
            for i in range(3)]


def test_ten_year_identities_and_missing_components():
    statements = [dict(_annual()[0], year=y) for y in range(2024, 2011, -1)]
    series = compute_dupont_series(statements)
    assert [row["year"] for row in series] == list(range(2015, 2025))
    for row in series:
        assert row["roe"] == 9/80
        assert row["identity_error_3"] < 1e-10 and row["identity_error_5"] < 1e-10
        assert row["tax_burden"] == 9/12 and row["interest_burden"] == 12/16
        assert row["roe_3_factor"] == pytest.approx(row["roe_5_factor"])
    partial = compute_dupont_series([dict(statements[0], ebt=0)])[0]
    assert partial["identity_error_5"] is None and partial["identity_error_3"] < 1e-10
    assert "score" not in json.dumps(series).lower()


def test_four_independent_diagnostics_and_unknown_history():
    bad = _annual()
    healthy = [dict(bad[0], year=2020+i) for i in range(3)]
    flags = detect_accounting_anomalies(bad[::-1])
    assert len(flags) == 4 and all(value is True for value in flags.values())
    assert set(detect_accounting_anomalies(healthy).values()) == {False}
    assert set(detect_accounting_anomalies([]).values()) == {None}
    assert detect_accounting_anomalies([bad[-1]])["profit_vs_ocf_divergence"] is True
    healthy[-1]["ocf"] = 5
    assert detect_accounting_anomalies(healthy)["profit_vs_ocf_divergence"] is True
    assert detect_accounting_anomalies(bad[1:])["gross_margin_deterioration_and_leverage_jump"] is None
    assert "score" not in json.dumps(flags).lower()


def _bars(n=140, seed=5, symbol="A"):
    rng = np.random.default_rng(seed)
    close = rng.normal(0, 1, n).cumsum() + 100
    return pl.DataFrame(dict(symbol=[symbol]*n, trade_date=np.arange(n), open=close + rng.uniform(-.5, .5, n),
                             low=close-rng.uniform(.5, 2, n), high=close+rng.uniform(.5, 2, n),
                             close=close, volume=rng.uniform(300, 5000, n), vwap=close+.25))


def test_all_24_public_formula_values_against_scalar_oracle():
    frame = _bars()
    assert ALPHA_IDS == tuple(f"alpha_{i:03d}" for i in IDS)
    o, h, l, c, v, w = (frame[name].to_numpy() for name in ("open", "high", "low", "close", "volume", "vwap"))
    loc = (2*c-l-h)/(h-l)
    move = [c[i] - (min(l[i], c[i-1]) if c[i] > c[i-1] else max(h[i], c[i-1]))
            if c[i] != c[i-1] else 0 for i in range(-6, 0)]
    band = c[-8:].std(ddof=1)
    diff = c[-2:].mean() - c[-8:].mean()
    up = np.diff(c[-27:]) > 0
    down = np.diff((h+l)[-13:]) < 0
    span = np.maximum(abs(np.diff(h[-13:])), abs(np.diff(l[-13:])))
    vol20 = np.convolve(v, np.ones(20)/20, mode="valid")
    expected = [
        loc[-2]-loc[-1], sum(move),
        -1 if diff > band else 1 if diff < -band or v[-1] >= vol20[-1] else -1,
        loc[-6:] @ v[-6:], math.sqrt(h[-1]*l[-1])-w[-1], c[-1]-c[-6],
        o[-1]/c[-2]-1, c[-1]/c[-6], (c[-1]-c[-6])/max(c[-1], c[-6]),
        (c[-1]/c[-7]-1)*100, (c[-1]/c[-7]-1)*v[-1],
        (c[-1]/c[-12:].mean()-1)*100, c[-12:].mean()/c[-1],
        100*v[-26:][up].sum()/v[-26:][~up].sum(), np.sign(np.diff(c[-7:])) @ v[-6:],
        sum(c[-n:].mean() for n in (3, 6, 12, 24))/(4*c[-1]),
        span[down].sum()/span.sum(), up[-12:].mean()*100, 100*(v[-1]/v[-6]-1),
        100*(c[-1]/c[-21]-1), 100*(v[-9:].mean()-v[-26:].mean())/v[-12:].mean(),
        -v[-1]/vol20[-1], np.mean(abs(c[-6:]-np.convolve(c, np.ones(6)/6, "valid")[-6:])),
        np.corrcoef(vol20[-5:], l[-5:])[0, 1]+(h[-1]+l[-1])/2-c[-1],
    ]
    out = compute_alpha_factors(frame)
    np.testing.assert_allclose(out.select(ALPHA_IDS).row(-1), expected, rtol=1e-10, atol=1e-10)
    for item in ALPHA_SPECS:
        assert out[item["id"]].head(item["min_bars"]-1).drop_nulls().is_empty()


def test_bitwise_prefix_truncation_and_symbol_isolation():
    a = _bars()
    bars = pl.concat([a, _bars(seed=18, symbol="B")]).sample(fraction=1, shuffle=True, seed=23)
    full = compute_alpha_factors(bars)
    assert full.head(a.height).equals(compute_alpha_factors(a))
    for t in (19, 35, 117):
        known = pl.col("trade_date") <= t
        changed = bars.with_columns(pl.when(known).then(pl.col(k)).otherwise(11*pl.col(k)).alias(k)
                                    for k in ("open", "high", "low", "close", "vwap", "volume"))
        expected = full.filter(known)
        for variant in (bars.filter(known), changed):
            actual = compute_alpha_factors(variant).filter(known)
            assert actual.equals(expected)
            for key in ALPHA_IDS:
                assert actual[key].to_numpy().tobytes() == expected[key].to_numpy().tobytes()


def test_zero_volume_flat_missing_vwap_and_invalid_key():
    base = _bars(40).drop("vwap")
    flat = base.with_columns(open=1., close=1., low=1., high=1., volume=0.)
    out = compute_alpha_factors(flat)
    for key in ("alpha_002", "alpha_011", "alpha_040", "alpha_049", "alpha_191"):
        assert out[key].null_count() == 40
    json.dumps(out.to_dicts(), allow_nan=False)
    h, l, c = [base[k][-1] for k in ("high", "low", "close")]
    assert compute_alpha_factors(base)["alpha_013"][-1] == pytest.approx(math.sqrt(h*l)-(h+l+c)/3)
    with pytest.raises(ValueError):
        compute_alpha_factors(pl.concat([base, base]))
    with pytest.raises(ValueError, match=FRED_BLOCKED):
        compute_alpha_factors(base.with_columns(ai_training_allowed=0))


def test_explicit_closed_and_training_flags_and_missing_price():
    bars = _bars().with_columns(closed=pl.col("trade_date") < 139, ai_training_allowed=True)
    assert compute_alpha_factors(bars).height == 139
    for tagged in (bars.with_columns(ai_training_allowed=False), bars.with_columns(source_id=pl.lit("ALFRED"))):
        with pytest.raises(ValueError, match=FRED_BLOCKED):
            compute_alpha_factors(tagged)
    missing = bars.with_columns(low=pl.when(pl.col("close") <= pl.col("close").shift(1)).then(pl.col("low")))
    assert compute_alpha_factors(missing)["alpha_003"].null_count() > 6


def test_bh_adjustment_and_iterative_vif():
    q, rejected = benjamini_hochberg_fdr([.04, .001, .02, .5])
    assert q == pytest.approx([.04*4/3, .004, .04, .5])
    assert rejected == [False, True, True, False]
    with pytest.raises(ValueError):
        benjamini_hochberg_fdr([.1, float("nan")])
    x, y = np.random.default_rng(19).normal(size=(2, 100))
    result = compute_vif_filter(pl.DataFrame(dict(x=x, y=y, clone=x, twin=2*y+3)))
    assert set(result["dropped"]) == {"clone", "twin"}
    assert set(result["vif"]) == {"x", "y"} and max(result["vif"].values()) <= 5
    assert compute_vif_filter(pl.DataFrame(dict(x=[1., None])))["status"] == "insufficient_data"


def test_screen_keeps_full_family_even_when_unavailable():
    bars = _bars(28)
    screen = screen_alpha_factors(compute_alpha_factors(bars), bars["open"])
    assert screen["trials"] == len(screen["fdr"]) == 24
    assert all(item["q_value"] is None for item in screen["fdr"].values())
    assert screen["retained"] == []


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "catalog #1.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE quotes(symbol TEXT, close REAL);
            CREATE TABLE service_connections(ciphertext TEXT);
            CREATE TABLE private_values(api_key TEXT);
            CREATE TABLE vault(key TEXT);
            CREATE TABLE alembic_version(id INTEGER);
            CREATE TABLE fred_macro(v REAL);
            CREATE TABLE stats(fred_series TEXT, v REAL);
            CREATE TABLE prices(source_id TEXT, v REAL);
            INSERT INTO prices VALUES ('Treasury', 1), ('ALFRED', 2);
            CREATE TABLE economic(ai_training_allowed INTEGER, v REAL);
            INSERT INTO economic VALUES (0, 0.1);
            CREATE TABLE restricted(copyright_class TEXT, v REAL);
            INSERT INTO restricted VALUES ('THIRD_PARTY_RESTRICTED', 42);
            CREATE VIEW opaque AS SELECT v FROM prices;
        """)
        db.executemany("INSERT INTO quotes VALUES ('A', ?)", [(i,) for i in range(700)])
        db.commit()
    return path


def test_live_catalog_cte_cap_and_snapshot(db_path):
    catalog = build_semantic_catalog(db_path)
    assert catalog["tables"] == {"quotes": ["symbol", "close"]}
    assert catalog["fred_blocked"] and catalog["restricted_table_count"] == 5
    result = execute_read_only_query(db_path, "WITH q AS (SELECT * FROM quotes) SELECT * FROM q ORDER BY close LIMIT 999")
    assert result["rows"][-1]["close"] == 499 and result["row_count"] == 500
    assert result["reference_only"] and result["execution_mode"] == "reference_only"
    assert result["live_execution_impact"] is False
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("ALTER TABLE quotes ADD COLUMN source TEXT")
    assert "source" in build_semantic_catalog(db_path)["tables"]["quotes"]
    assert execute_read_only_query(db_path, "SELECT count(*) AS n FROM quotes")["rows"] == [{"n": 700}]
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("UPDATE quotes SET source='fred_public_csv' WHERE close=699")
        db.commit()
    with pytest.raises(QueryRejected, match=FRED_BLOCKED):
        execute_read_only_query(db_path, "SELECT close FROM quotes LIMIT 1")


@pytest.mark.parametrize("sql", [
    "DROP TABLE quotes", "ATTACH DATABASE ':memory:' AS x", "SELECT 1; SELECT 2", "SELECT 1;",
    "PRAGMA table_info(quotes)", "SELECT * FROM pragma_table_info('vault')", "SELECT * FROM sqlite_master",
    "WITH c AS (SELECT 1) DELETE FROM quotes", "SELECT load_extension('x')", "SELECT * FROM vault",
    "SELECT * FROM alembic_version", "SELECT * FROM service_connections", "SELECT * FROM private_values",
    "SELECT * FROM opaque", "SELECT nonexistent FROM quotes", "SELECT count(*) FROM vault",
    "SELECT 1 UNION SELECT key FROM main.[vault]", "WITH a AS (SELECT 1) VALUES (1)",
])
def test_sql_denied(db_path, sql):
    with pytest.raises(QueryRejected):
        execute_read_only_query(db_path, sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM fred_macro", "SELECT v FROM stats", "SELECT sum(v) FROM prices",
    "WITH m AS (SELECT v FROM economic) SELECT * FROM m", "SELECT count(*) FROM restricted",
    'SELECT q.close FROM quotes q JOIN "prices" p ON p.v=q.close',
])
def test_fred_denied_even_when_metadata_not_selected(db_path, sql):
    with pytest.raises(QueryRejected, match=FRED_BLOCKED):
        execute_read_only_query(db_path, sql)


def test_separate_series_metadata_also_blocks_observations(db_path):
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript("""
            CREATE TABLE providers(id INTEGER PRIMARY KEY, origin TEXT);
            INSERT INTO providers VALUES (4, 'stlouisfed');
            CREATE TABLE series(series_id TEXT, owner INTEGER REFERENCES providers(id));
            INSERT INTO series VALUES ('X', 4);
            CREATE TABLE observations(series_id TEXT, amount REAL);
            INSERT INTO observations VALUES ('X', 123);
            CREATE TABLE public_series(series_id TEXT, amount REAL);
            INSERT INTO public_series VALUES ('Y', 456);
        """)
    tables = build_semantic_catalog(db_path)["tables"]
    assert "public_series" in tables and "observations" not in tables
    with pytest.raises(QueryRejected, match=FRED_BLOCKED):
        execute_read_only_query(db_path, "SELECT amount FROM observations")


def test_no_file_creation_and_timeout(db_path):
    missing = db_path.with_name("missing.db")
    with pytest.raises(QueryRejected):
        execute_read_only_query(missing, "SELECT 1")
    assert not missing.exists()
    with pytest.raises(QueryRejected, match="QUERY_TIMEOUT"):
        execute_read_only_query(db_path, "SELECT sum(a.close*b.close) FROM quotes a, quotes b, quotes c", timeout=.01)


@pytest.fixture
def local_api(db_path, tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    engine = create_engine(f"sqlite:///{db_path}")
    ParquetSnapshotManifest.__table__.create(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "lake")
    monkeypatch.setattr(store, "_open_session", sessionmaker(bind=engine))
    monkeypatch.setattr(api, "local_market_store", store)
    monkeypatch.setattr(api.database, "engine", engine)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        yield client, store
    engine.dispose()


def test_sql_api_and_cloud_boundary(local_api, monkeypatch):
    client, _ = local_api
    catalog = client.get(ROOT + "/sql/catalog").json()
    assert catalog["fred_blocked"] and "quotes" in catalog["tables"] and "prices" not in catalog["tables"]
    path = ROOT + "/sql/query"
    result = client.post(path, json={"sql": "SELECT * FROM quotes"}).json()
    assert result["reference_only"] and result["row_count"] == 500 and not result["live_execution_impact"]
    blocked = client.post(path, json={"sql": "SELECT v FROM prices"})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == FRED_BLOCKED
    assert client.post(path, json={"sql": "SELECT 1", "db_path": "elsewhere"}).status_code == 422
    monkeypatch.setenv("RUNTIME_MODE", "cloud")
    assert client.get(ROOT + "/sql/catalog").status_code == 403
    assert client.post(path, json={"sql": "SELECT 1"}).status_code == 403


def test_accounting_api_with_both_sources(local_api):
    client, _ = local_api
    path = ROOT + "/financial-quality/dupont"
    annual = client.post(path, json={"annual_statements": _annual()}).json()
    assert all(annual["anomalies"].values()) and len(annual["series"]) == 3 and "score" not in json.dumps(annual)
    records = {"pit_records": _filings(), "market_cap": 200}
    assert client.post(path, json=records).status_code == 422
    latest = client.post(path, json={**records, "as_of_date": "2024-03-01"}).json()
    assert latest["series"][-1]["roe"] == .2 and latest["fundamental_factors"]["earnings_yield_pit"] == .06
    inclusive = client.post(path, json={
        "pit_records": [dict(_filings()[1], net_income=8)], "as_of_date": "2023-02-15",
    }).json()
    assert [row["year"] for row in inclusive["series"]] == [2022]


def test_local_alpha_api_evaluates_only_closed_available_bars(local_api):
    client, store = local_api
    path = ROOT + "/factors/alpha-catalog"
    specs = client.post(path, json={}).json()
    assert len(specs["factors"]) == 24 and specs["screening"] is None
    assert client.post(path, json={"symbol": "NVDA"}).json()["status"] == "insufficient_data"
    day, rows = date(2024, 1, 2), []
    for row in _bars().drop(["trade_date", "symbol", "vwap"]).to_dicts():
        while day.weekday() > 4:
            day += timedelta(days=1)
        rows.append(dict(row, date=day.isoformat(), available_at_utc=f"{day}T21:00:00Z", closed=True))
        day += timedelta(days=1)
    rows[-1]["closed"] = False
    rows[-2]["available_at_utc"] = "2025-05-01T00:00:00Z"
    store.commit_snapshot(symbol="NVDA", raw_bars=rows, interval="1d", source_id="alpaca_free_iex",
                          adjustment="raw", fetched_at_utc="2025-04-01T00:00:00Z")
    result = client.post(path, json={"symbol": "NVDA", "replay_cutoff_utc": "2025-04-01"}).json()
    assert result["trade_date"] == rows[-3]["date"] and result["vwap_basis"] == "typical_price"
    assert result["latest"]["alpha_014"] == pytest.approx(rows[-3]["close"] - rows[-8]["close"])
    screen = result["screening"]
    assert screen["trials"] == len(screen["fdr"]) == 24
    assert all(v["q_value"] is not None for v in screen["fdr"].values())
    assert max(screen["vif_filter"]["vif"].values()) <= 5
