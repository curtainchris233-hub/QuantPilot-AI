"""Anonymous public routes must never read or expose persisted personal watchlists."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import intelligence.workbench_service as workbench
from config import settings
from intelligence import securities_directory
from api import engine as engine_api
from api.engine import (
    get_engine_quant_analysis_radar,
    get_engine_universes,
    post_evaluate_engine_factors,
    run_engine_portfolio_backtest,
    run_engine_strategy_evolution,
)
from api.screener import get_universe
from engine import ai_strategy_copilot
from engine import autonomous_hub
from engine import quant_analysis
from engine.factors import analyzer as factor_analyzer
from engine import portfolio_runner
from engine.deployments.deployment_runner import (
    create_deployment,
    get_virtual_account_detail,
    list_deployments,
    list_formal_signals_ledger,
    update_deployment,
)
from engine.universe_resolver import (
    is_public_universe_ref,
    list_all_universe_options,
    resolve_universe,
)
from models.engine_models import (
    EngineDeployment,
    EngineFactorExperiment,
    EngineFormalSignal,
    EngineResearchTrial,
    EngineStrategySource,
    EngineStrategyVersion,
)
from models.setting import AppSetting
from main import app


def _fail_if_private_reader_called(*_args, **_kwargs):
    raise AssertionError("anonymous route attempted to read persisted personal data")


def test_public_universe_options_ignore_persisted_private_watchlist(monkeypatch):
    monkeypatch.setattr(workbench, "get_watchlist", _fail_if_private_reader_called)
    monkeypatch.setattr(workbench, "list_watchlist_groups", _fail_if_private_reader_called)

    options = list_all_universe_options(public_only=True)

    assert options["watchlist_total"] == len(workbench.PUBLIC_SAMPLE_WATCHLIST)
    assert len(options["watchlist_groups"]) == len(workbench.PUBLIC_SAMPLE_GROUPS)
    assert {
        group["group_id"] for group in options["watchlist_groups"]
    } == {
        group["id"] for group in workbench.PUBLIC_SAMPLE_GROUPS
    }


def test_public_universe_resolution_never_uses_private_groups(monkeypatch):
    monkeypatch.setattr(workbench, "get_watchlist", _fail_if_private_reader_called)
    monkeypatch.setattr(workbench, "list_watchlist_groups", _fail_if_private_reader_called)
    public_group = workbench.PUBLIC_SAMPLE_GROUPS[0]

    symbols, ref, label, _ = resolve_universe(
        universe_ref=f"group:{public_group['id']}",
        max_symbols=50,
        public_only=True,
    )

    assert symbols
    assert ref == f"group:{public_group['id']}"
    assert label == public_group["name"]


def test_anonymous_universe_endpoints_return_public_sample(monkeypatch):
    monkeypatch.setattr(workbench, "get_watchlist", _fail_if_private_reader_called)
    monkeypatch.setattr(workbench, "list_watchlist_groups", _fail_if_private_reader_called)
    request = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))

    engine_body = get_engine_universes(request)
    screener_body = get_universe(request)

    for body in (engine_body, screener_body):
        assert body["watchlist_total"] == len(workbench.PUBLIC_SAMPLE_WATCHLIST)
        assert {
            group["group_id"] for group in body["watchlist_groups"]
        } == {
            group["id"] for group in workbench.PUBLIC_SAMPLE_GROUPS
        }


def test_public_sample_is_independent_from_runtime_private_catalog(monkeypatch):
    monkeypatch.setattr(
        workbench,
        "DEFAULT_STARTER_WATCHLIST",
        [{"symbol": "PRIVATE-SENTINEL", "name": "private", "group": "private"}],
    )
    monkeypatch.setattr(
        workbench,
        "DEFAULT_STARTER_GROUPS",
        [{"id": "private-sentinel", "name": "private", "symbols": ["PRIVATE-SENTINEL"]}],
    )

    public_wl = workbench.get_public_watchlist()
    public_groups = workbench.list_public_watchlist_groups()

    assert public_wl["count"] == len(workbench.PUBLIC_SAMPLE_WATCHLIST)
    assert all(item["canonical_symbol"] != "PRIVATE-SENTINEL" for item in public_wl["items"])
    assert {group["id"] for group in public_groups["groups"]} == {
        group["id"] for group in workbench.PUBLIC_SAMPLE_GROUPS
    }

    public_catalog = securities_directory.load_catalog(public_only=True)
    assert public_catalog["catalog_count"] == len(workbench.PUBLIC_SAMPLE_WATCHLIST)
    assert all(
        entry.get("canonical_symbol") != "PRIVATE-SENTINEL"
        for entry in public_catalog["entries"]
    )


def test_authorized_universe_endpoint_keeps_private_scope(monkeypatch):
    private_watchlist = {
        "items": [{"symbol": "NVDA", "canonical_symbol": "NVDA"}],
        "count": 1,
    }
    private_groups = {
        "groups": [
            {
                "id": "owner-private-group",
                "name": "Owner private group",
                "description": "private",
                "symbols": ["NVDA"],
                "count": 1,
            }
        ]
    }
    monkeypatch.setattr(workbench, "get_watchlist", lambda: private_watchlist)
    monkeypatch.setattr(workbench, "list_watchlist_groups", lambda: private_groups)
    request = SimpleNamespace(state=SimpleNamespace(can_access_private_data=True))

    body = get_engine_universes(request)

    assert body["watchlist_total"] == 1
    assert body["watchlist_groups"][0]["group_id"] == "owner-private-group"


def test_public_compute_routes_forward_public_only_to_universe_resolution(monkeypatch):
    request = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    calls = []

    monkeypatch.setattr(
        quant_analysis,
        "scan_quant_analysis_radar",
        lambda **kwargs: calls.append(("quant", kwargs)) or {"items": []},
    )
    monkeypatch.setattr(
        engine_api,
        "scan_quant_analysis_radar",
        quant_analysis.scan_quant_analysis_radar,
    )
    monkeypatch.setattr(
        factor_analyzer,
        "execute_factor_study_request",
        lambda payload, **kwargs: calls.append(("factor", kwargs)) or {"factors": []},
    )
    monkeypatch.setattr(
        engine_api,
        "execute_factor_study_request",
        factor_analyzer.execute_factor_study_request,
    )
    monkeypatch.setattr(
        portfolio_runner,
        "execute_portfolio_backtest_request",
        lambda payload, **kwargs: calls.append(("portfolio", kwargs)) or {"metrics": {}},
    )
    monkeypatch.setattr(
        engine_api,
        "execute_portfolio_backtest_request",
        portfolio_runner.execute_portfolio_backtest_request,
    )
    monkeypatch.setattr(
        portfolio_runner,
        "execute_evolution_request",
        lambda payload, **kwargs: calls.append(("evolution", kwargs)) or {"verdict": "WARN"},
    )
    monkeypatch.setattr(
        engine_api,
        "execute_evolution_request",
        portfolio_runner.execute_evolution_request,
    )
    monkeypatch.setattr(
        engine_api,
        "synthesize_strategy_from_prompt",
        lambda **_kwargs: calls.append(("copilot", _kwargs)) or {"readiness": {}},
    )

    get_engine_quant_analysis_radar(
        request,
        universe_ref="watchlist:all",
        max_symbols=12,
        period="1y",
    )
    post_evaluate_engine_factors(request, payload={"universe_ref": "watchlist:all"})
    run_engine_portfolio_backtest(request, payload={"universe_ref": "watchlist:all"})
    run_engine_strategy_evolution(request, payload={"universe_ref": "watchlist:all"})
    engine_api.post_synthesize_engine_copilot_strategy(
        request,
        payload={"prompt": "公开示例策略", "verify_now": False},
    )

    assert calls
    assert all(kwargs["public_only"] is True for _, kwargs in calls)


def test_public_copilot_internal_backtest_forwards_public_only(monkeypatch):
    calls = []

    def _capture(_payload, **kwargs):
        calls.append(kwargs)
        return {
            "metrics": {},
            "cost_stress_2x": {},
            "current_holdings": [],
            "equity_curve": [],
        }

    monkeypatch.setattr(ai_strategy_copilot, "execute_portfolio_backtest_request", _capture)

    result = ai_strategy_copilot.synthesize_strategy_from_prompt(
        prompt="美股低波强势股每周选五只",
        universe_ref="watchlist:all",
        use_llm=False,
        verify_now=True,
        public_only=True,
    )

    assert result["universe_ref"] == "watchlist:all"
    assert calls == [{"max_symbols_cap": 25, "public_only": True}]


def test_public_scope_only_allows_market_and_theme_pools():
    assert is_public_universe_ref("pool:US")
    assert is_public_universe_ref("theme:semiconductor")
    for private_ref in (
        None,
        "",
        "watchlist:all",
        "group:private-owner-group",
        "custom",
        "US",
    ):
        assert not is_public_universe_ref(private_ref)


def test_public_ledger_routes_forward_public_only(monkeypatch):
    request = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    calls = []

    def capture(name):
        def _inner(*args, **kwargs):
            calls.append((name, kwargs))
            return {}

        return _inner

    for name in (
        "list_deployments",
        "list_formal_signals_ledger",
        "build_deviation_and_ownership_audit",
        "list_saved_factor_studies",
        "list_research_trials",
        "get_shadow_autopilot_status",
        "build_shadow_arena_report",
        "build_public_shadow_daily_brief",
        "build_public_shadow_monitor_feed",
        "list_arena_audit_events",
    ):
        monkeypatch.setattr(engine_api, name, capture(name))
    monkeypatch.setattr(
        engine_api,
        "get_virtual_account_detail",
        capture("get_virtual_account_detail"),
    )

    engine_api.get_engine_deployments(
        request,
        include_archived=False,
        status=None,
    )
    engine_api.get_engine_deviation_and_ownership_audit(
        request,
        account_id=None,
        deployment_id=None,
    )
    engine_api.get_engine_virtual_account(request, 7)
    engine_api.get_engine_formal_signals(
        request,
        classification=None,
        opportunity_status=None,
        market=None,
        symbol=None,
        before_or_on_date=None,
        deployment_id=None,
        limit=80,
        as_of=None,
    )
    engine_api.get_saved_engine_factor_studies(request, limit=30)
    engine_api.get_engine_research_trials(
        request,
        universe_ref=None,
        run_kind=None,
        limit=80,
    )
    engine_api.get_engine_autopilot_status(request)
    engine_api.get_engine_shadow_arena(request)
    engine_api.get_autopilot_public_daily_brief(request, refresh=False)
    engine_api.get_autopilot_public_monitor_feed(
        request,
        level=None,
        include_anomalies=True,
    )
    engine_api.get_engine_shadow_arena_audit_log(
        request,
        limit=50,
        event_type=None,
    )

    assert len(calls) == 11
    assert all(kwargs["public_only"] is True for _, kwargs in calls)


def test_public_engine_sources_require_explicit_publication(monkeypatch):
    engine = create_engine("sqlite://")
    EngineStrategySource.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)

    db = session_factory()
    try:
        db.add_all(
            [
                EngineStrategySource(
                    name_zh="Public source",
                    kind="dsl_cross_section",
                    visibility="PUBLIC",
                    universe_ref="pool:US",
                    source_code='{"secret":"PUBLIC_SOURCE_BODY"}',
                    code_hash="public-source",
                ),
                EngineStrategySource(
                    name_zh="Owner source",
                    kind="dsl_cross_section",
                    visibility="PRIVATE",
                    universe_ref="pool:US",
                    source_code='{"secret":"OWNER_SOURCE_BODY"}',
                    code_hash="owner-source",
                ),
                EngineStrategySource(
                    name_zh="Dirty public source",
                    kind="dsl_cross_section",
                    visibility="PUBLIC",
                    universe_ref="group:owner-private-group",
                    source_code='{"secret":"DIRTY_PUBLIC_SOURCE_BODY"}',
                    code_hash="dirty-public-source",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    anonymous = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    owner = SimpleNamespace(state=SimpleNamespace(can_access_private_data=True))

    public_payload = engine_api.list_engine_sources(anonymous, kind=None)
    owner_payload = engine_api.list_engine_sources(owner, kind=None)

    assert [item["name_zh"] for item in public_payload["items"]] == ["Public source"]
    assert public_payload["items"][0]["source_code"] == ""
    assert public_payload["items"][0]["params"] == {}
    assert "OWNER_SOURCE_BODY" not in json.dumps(public_payload)
    assert "PUBLIC_SOURCE_BODY" not in json.dumps(public_payload)
    assert "DIRTY_PUBLIC_SOURCE_BODY" not in json.dumps(public_payload)
    assert "owner-private-group" not in json.dumps(public_payload)
    assert {item["name_zh"] for item in owner_payload["items"]} == {
        "Public source",
        "Owner source",
        "Dirty public source",
    }
    assert any("PUBLIC_SOURCE_BODY" in item["source_code"] for item in owner_payload["items"])


def test_public_daily_brief_ignores_owner_cache_and_scopes_audit(monkeypatch):
    engine = create_engine("sqlite://")
    AppSetting.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)

    owner_marker = "OWNER_CACHE_ONLY"
    owner_cache = {
        "date_bjt": autonomous_hub._now_bjt().strftime("%Y-%m-%d"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "markdown": owner_marker,
    }
    db = session_factory()
    try:
        db.add(
            AppSetting(
                key=autonomous_hub.BRIEF_CACHE_KEY,
                value_json=json.dumps(owner_cache),
            )
        )
        db.commit()
    finally:
        db.close()

    audit_calls = []
    monkeypatch.setattr(autonomous_hub, "get_shadow_autopilot_status", lambda **_kwargs: {})
    monkeypatch.setattr(autonomous_hub, "build_shadow_arena_report", lambda **_kwargs: {})
    monkeypatch.setattr(
        autonomous_hub,
        "scan_quant_analysis_radar",
        lambda **_kwargs: {"items": []},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "list_arena_audit_events",
        lambda **kwargs: audit_calls.append(kwargs) or {"items": []},
    )
    monkeypatch.setattr(autonomous_hub, "_record_job_run", lambda **_kwargs: None)

    public_payload = autonomous_hub.build_public_shadow_daily_brief(
        force_refresh=False,
        public_only=True,
    )

    assert public_payload["markdown"] != owner_marker
    assert public_payload["cache_hit"] is False
    assert audit_calls == [{"limit": 5, "public_only": True}]

    db = session_factory()
    try:
        owner_row = db.query(AppSetting).filter_by(key=autonomous_hub.BRIEF_CACHE_KEY).first()
        public_row = db.query(AppSetting).filter_by(key=autonomous_hub.BRIEF_PUBLIC_CACHE_KEY).first()
        assert owner_row is not None and json.loads(owner_row.value_json)["markdown"] == owner_marker
        assert public_row is not None
    finally:
        db.close()


def test_public_ledger_queries_use_explicit_visibility(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)

    db = session_factory()
    try:
        public_version = EngineStrategyVersion(
            visibility="PUBLIC",
            version_tag="public-v1",
            name_zh="Public strategy",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="public-hash",
            source_code_snapshot=json.dumps(
                {
                    "name_zh": "Public strategy",
                    "filter": "close > 1",
                    "order_by": "rank(ret_20d)",
                    "top_n": 1,
                }
            ),
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
        )
        private_version = EngineStrategyVersion(
            visibility="PRIVATE",
            version_tag="private-v1",
            name_zh="Private strategy",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="private-hash",
            source_code_snapshot="{}",
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
        )
        dirty_public_version = EngineStrategyVersion(
            visibility="PUBLIC",
            version_tag="dirty-public-v1",
            name_zh="Dirty public strategy",
            kind="dsl_cross_section",
            universe_ref="watchlist:all",
            benchmark_symbol="QQQ",
            code_hash="dirty-public-hash",
            source_code_snapshot="{}",
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
        )
        db.add_all([public_version, private_version, dirty_public_version])
        db.flush()

        public_dep = EngineDeployment(
            visibility="PUBLIC",
            name_zh="Public deployment",
            version_id=public_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            timeframe="1d",
        )
        private_dep = EngineDeployment(
            visibility="PRIVATE",
            name_zh="Private deployment",
            version_id=private_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            timeframe="1d",
        )
        mismatched_public_dep = EngineDeployment(
            visibility="PUBLIC",
            name_zh="Public deployment bound to private version",
            version_id=private_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            timeframe="1d",
        )
        dirty_public_dep = EngineDeployment(
            visibility="PUBLIC",
            name_zh="Dirty public deployment bound to private universe",
            version_id=public_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="watchlist:all",
            benchmark_symbol="QQQ",
            timeframe="1d",
            guardian_state="WATCH",
        )
        db.add_all([public_dep, private_dep, mismatched_public_dep, dirty_public_dep])
        db.flush()

        for idx, dep in enumerate((public_dep, private_dep, dirty_public_dep), start=1):
            db.add(
                EngineFormalSignal(
                    signal_uid=f"signal-{idx}",
                    dedupe_key=f"dedupe-{idx}",
                    deployment_id=dep.id,
                    version_id=dep.version_id,
                    version_tag=f"v{idx}",
                    strategy_name_zh=dep.name_zh,
                    classification="FORMAL",
                    symbol=f"TEST{idx}",
                    symbol_name=f"Test {idx}",
                    market="US",
                    timeframe="1d",
                    bar_date="2026-12-04",
                    valid_until_date="2026-12-05",
                    action="ENTRY",
                    reference_price=100.0,
                    opportunity_status="ACTIVE",
                    execution_status="NOT_REQUESTED",
                    delivery_status="NOT_CONFIGURED",
                    outcome_status="PENDING_WINDOW",
                    reason_zh="test",
                )
            )
        db.commit()
        public_dep_id = int(public_dep.id)
        private_dep_id = int(private_dep.id)
        mismatched_public_dep_id = int(mismatched_public_dep.id)
        dirty_public_dep_id = int(dirty_public_dep.id)
        public_version_id = int(public_version.id)
        private_version_id = int(private_version.id)
        dirty_public_version_id = int(dirty_public_version.id)
    finally:
        db.close()

    public_deployments = list_deployments(public_only=True)
    assert [item["id"] for item in public_deployments["items"]] == [public_dep_id]

    private_signals = list_formal_signals_ledger(public_only=False)
    assert {item["deployment_id"] for item in private_signals["items"]} == {
        public_dep_id,
        private_dep_id,
        dirty_public_dep_id,
    }
    public_signals = list_formal_signals_ledger(public_only=True)
    assert {item["deployment_id"] for item in public_signals["items"]} == {public_dep_id}

    try:
        get_virtual_account_detail(private_dep_id, public_only=True)
    except LookupError:
        pass
    else:
        raise AssertionError("private virtual account must not be publicly readable")

    try:
        get_virtual_account_detail(mismatched_public_dep_id, public_only=True)
    except LookupError:
        pass
    else:
        raise AssertionError("public deployment bound to a private version must remain hidden")

    try:
        get_virtual_account_detail(dirty_public_dep_id, public_only=True)
    except LookupError:
        pass
    else:
        raise AssertionError("public deployment bound to a private universe must remain hidden")

    anonymous = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    public_versions = engine_api.list_engine_strategy_versions(
        anonymous,
        include_archived=False,
        kind=None,
        limit=50,
    )
    assert [item["id"] for item in public_versions["items"]] == [public_version_id]
    assert public_versions["items"][0]["source_code_snapshot"] == ""
    assert public_versions["items"][0]["params"] == {}
    assert public_versions["items"][0]["note_zh"] is None
    assert dirty_public_version_id not in {
        item["id"] for item in public_versions["items"]
    }
    with pytest.raises(HTTPException) as hidden_version:
        engine_api.get_engine_strategy_version(anonymous, dirty_public_version_id)
    assert hidden_version.value.status_code == 404
    public_strategy = portfolio_runner.resolve_strategy_input(
        {"version_id": public_version_id},
        public_only=True,
    )
    assert "rank(ret_20d)" in public_strategy["source_code"]

    with pytest.raises(ValueError, match="已公开发布的策略版本"):
        create_deployment(
            {
                "version_id": private_version_id,
                "visibility": "PUBLIC",
                "mode": "VIRTUAL_PAPER",
            }
        )

    with pytest.raises(ValueError, match="公共标的池"):
        create_deployment(
            {
                "version_id": public_version_id,
                "visibility": "PUBLIC",
                "mode": "VIRTUAL_PAPER",
                "universe_ref": "group:owner-private-group",
            }
        )

    with pytest.raises(ValueError, match="公共标的池"):
        update_deployment(
            public_dep_id,
            {
                "universe_ref": "watchlist:all",
            },
        )
    public_deployments = list_deployments(public_only=True)
    assert public_deployments["items"][0]["universe_ref"] == "pool:US"


def test_anonymous_compute_rejects_private_strategy_ids(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)

    db = session_factory()
    try:
        private_version = EngineStrategyVersion(
            visibility="PRIVATE",
            version_tag="private-v1",
            name_zh="Private execution strategy",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="private-exec",
            source_code_snapshot='{"name_zh":"Private execution strategy"}',
            params_json='{"secret":"PRIVATE_STRATEGY_PARAMS"}',
            verdict="PASS",
            lifecycle_status="PAPER",
        )
        private_source = EngineStrategySource(
            visibility="PRIVATE",
            name_zh="Private source",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            source_code='{"name_zh":"Private source"}',
            code_hash="private-source",
        )
        db.add_all([private_version, private_source])
        db.commit()
        private_version_id = int(private_version.id)
        private_source_id = int(private_source.id)
    finally:
        db.close()

    anonymous = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    for payload in (
        {"version_id": private_version_id, "universe_ref": "pool:US"},
        {"source_id": private_source_id, "universe_ref": "pool:US"},
    ):
        with pytest.raises(HTTPException) as exc_info:
            run_engine_portfolio_backtest(anonymous, payload=payload)
        assert exc_info.value.status_code == 404
        assert exc_info.value.detail["code"] == "STRATEGY_NOT_FOUND"

        with pytest.raises(HTTPException) as evolution_exc:
            run_engine_strategy_evolution(anonymous, payload=payload)
        assert evolution_exc.value.status_code == 404
        assert evolution_exc.value.detail["code"] == "STRATEGY_NOT_FOUND"


def test_cloud_public_routes_enforce_explicit_visibility_end_to_end(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    database.Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "qp-private-test-secret")

    db = session_factory()
    try:
        public_source = EngineStrategySource(
            visibility="PUBLIC",
            name_zh="公开示例策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            source_code='{"secret":"PUBLIC_SOURCE_CODE_SENTINEL"}',
            params_json='{"secret":"PUBLIC_SOURCE_PARAMS_SENTINEL"}',
            code_hash="public-source",
        )
        private_source = EngineStrategySource(
            visibility="PRIVATE",
            name_zh="私人策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            source_code='{"secret":"PRIVATE_SOURCE_CODE_SENTINEL"}',
            params_json='{"secret":"PRIVATE_SOURCE_PARAMS_SENTINEL"}',
            code_hash="private-source",
        )
        public_version = EngineStrategyVersion(
            visibility="PUBLIC",
            version_tag="public-v1",
            name_zh="公开示例策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="public-version",
            source_code_snapshot='{"secret":"PUBLIC_VERSION_CODE_SENTINEL"}',
            params_json='{"secret":"PUBLIC_VERSION_PARAMS_SENTINEL"}',
            verdict="PASS",
            note_zh="PUBLIC_VERSION_NOTE_SENTINEL",
            lifecycle_status="PAPER",
        )
        private_version = EngineStrategyVersion(
            visibility="PRIVATE",
            version_tag="private-v1",
            name_zh="私人策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="private-version",
            source_code_snapshot='{"secret":"PRIVATE_VERSION_CODE_SENTINEL"}',
            params_json='{"secret":"PRIVATE_VERSION_PARAMS_SENTINEL"}',
            verdict="PASS",
            note_zh="PRIVATE_VERSION_NOTE_SENTINEL",
            lifecycle_status="PAPER",
        )
        db.add_all([public_source, private_source, public_version, private_version])
        db.flush()
        public_dep = EngineDeployment(
            visibility="PUBLIC",
            name_zh="公开示例部署",
            version_id=public_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
        )
        private_dep = EngineDeployment(
            visibility="PRIVATE",
            name_zh="私人部署",
            version_id=private_version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
        )
        db.add_all([public_dep, private_dep])
        db.flush()
        for idx, dep in enumerate((public_dep, private_dep), start=1):
            db.add(
                EngineFormalSignal(
                    signal_uid=f"e2e-signal-{idx}",
                    dedupe_key=f"e2e-dedupe-{idx}",
                    deployment_id=dep.id,
                    version_id=dep.version_id,
                    version_tag=f"v{idx}",
                    strategy_name_zh=dep.name_zh,
                    classification="FORMAL",
                    symbol=f"E2E{idx}",
                    symbol_name=f"E2E {idx}",
                    market="US",
                    timeframe="1d",
                    bar_date="2026-12-04",
                    valid_until_date="2026-12-05",
                    action="ENTRY",
                    reference_price=100.0,
                    opportunity_status="ACTIVE",
                    execution_status="NOT_REQUESTED",
                    delivery_status="NOT_CONFIGURED",
                    outcome_status="PENDING_WINDOW",
                    reason_zh="e2e",
                )
            )
        db.commit()
        public_version_id = int(public_version.id)
        private_version_id = int(private_version.id)
        public_dep_id = int(public_dep.id)
        private_dep_id = int(private_dep.id)
    finally:
        db.close()

    client = TestClient(app)
    public_headers = {
        "X-QuantPilot-Service-Secret": "qp-private-test-secret",
        "X-QuantPilot-User-Role": "public",
    }

    sources_res = client.get("/api/engine/sources", headers=public_headers)
    assert sources_res.status_code == 200
    assert [item["name_zh"] for item in sources_res.json()["items"]] == ["公开示例策略"]
    assert sources_res.json()["items"][0]["source_code"] == ""
    assert "PRIVATE_SOURCE_CODE_SENTINEL" not in sources_res.text
    assert "PUBLIC_SOURCE_CODE_SENTINEL" not in sources_res.text

    versions_res = client.get("/api/engine/versions", headers=public_headers)
    assert versions_res.status_code == 200
    assert [item["id"] for item in versions_res.json()["items"]] == [public_version_id]
    assert versions_res.json()["items"][0]["source_code_snapshot"] == ""
    assert versions_res.json()["items"][0]["params"] == {}
    assert versions_res.json()["items"][0]["note_zh"] is None
    assert "PRIVATE_VERSION_CODE_SENTINEL" not in versions_res.text
    assert "PUBLIC_VERSION_CODE_SENTINEL" not in versions_res.text

    assert client.get(
        f"/api/engine/versions/{private_version_id}", headers=public_headers
    ).status_code == 404
    public_version_res = client.get(
        f"/api/engine/versions/{public_version_id}", headers=public_headers
    )
    assert public_version_res.status_code == 200
    assert public_version_res.json()["source_code_snapshot"] == ""

    deployments_res = client.get("/api/engine/deployments", headers=public_headers)
    assert deployments_res.status_code == 200
    assert [item["id"] for item in deployments_res.json()["items"]] == [public_dep_id]
    assert "私人部署" not in deployments_res.text

    signals_res = client.get("/api/engine/formal-signals", headers=public_headers)
    assert signals_res.status_code == 200
    assert {item["deployment_id"] for item in signals_res.json()["items"]} == {public_dep_id}
    assert "私人部署" not in signals_res.text

    assert client.get(
        f"/api/engine/deployments/{private_dep_id}/virtual-account",
        headers=public_headers,
    ).status_code == 404
    assert client.get(
        f"/api/engine/deployments/{public_dep_id}/virtual-account",
        headers=public_headers,
    ).status_code == 200

    for path in ("/api/engine/backtest/portfolio", "/api/engine/evolution/run"):
        response = client.post(
            path,
            headers=public_headers,
            json={"version_id": private_version_id, "universe_ref": "pool:US"},
        )
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "STRATEGY_NOT_FOUND"


def test_public_lists_filter_visibility_before_limit_and_protect_research(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)

    older = datetime(2026, 1, 1, tzinfo=timezone.utc).replace(tzinfo=None)
    newer = datetime(2026, 1, 2, tzinfo=timezone.utc).replace(tzinfo=None)
    db = session_factory()
    try:
        public_version = EngineStrategyVersion(
            visibility="PUBLIC",
            version_tag="public-old",
            name_zh="公开旧版本",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="public-old",
            source_code_snapshot="{}",
            params_json="{}",
            verdict="WARN",
            lifecycle_status="PAPER",
            created_at=older,
        )
        private_versions = [
            EngineStrategyVersion(
                visibility="PRIVATE",
                version_tag=f"private-{idx}",
                name_zh=f"私人新版本 {idx}",
                kind="dsl_cross_section",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                code_hash=f"private-{idx}",
                source_code_snapshot="{}",
                params_json="{}",
                verdict="WARN",
                lifecycle_status="PAPER",
                created_at=newer,
            )
            for idx in range(2)
        ]
        public_trial = EngineResearchTrial(
            visibility="PUBLIC",
            experiment_uid="trial_public_old",
            run_kind="FACTOR_STUDY",
            name_zh="公开研究报告",
            kind="factor_lab",
            universe_ref="pool:US",
            status="SUCCEEDED",
            verdict="WATCH",
            created_at=older,
        )
        private_trials = [
            EngineResearchTrial(
                visibility="PRIVATE",
                experiment_uid=f"trial_private_{idx}",
                run_kind="FACTOR_STUDY",
                name_zh=f"私人研究报告 {idx}",
                kind="factor_lab",
                universe_ref="pool:US",
                status="SUCCEEDED",
                verdict="WATCH",
                created_at=newer,
            )
            for idx in range(2)
        ]
        public_study = EngineFactorExperiment(
            visibility="PUBLIC",
            experiment_uid="study_public_old",
            name_zh="公开因子研究",
            universe_ref="pool:US",
            report_json="{}",
            created_at=older,
        )
        private_study = EngineFactorExperiment(
            visibility="PRIVATE",
            experiment_uid="study_private_new",
            name_zh="私人因子研究",
            universe_ref="pool:US",
            report_json='{"private":"FACTOR_PRIVATE_SENTINEL"}',
            draft_dsl_json='{"filter":"FACTOR_PRIVATE_DSL_SENTINEL"}',
            created_at=newer,
        )
        db.add_all(
            [
                public_version,
                *private_versions,
                public_trial,
                *private_trials,
                public_study,
                private_study,
            ]
        )
        db.commit()
    finally:
        db.close()

    anonymous = SimpleNamespace(state=SimpleNamespace(can_access_private_data=False))
    versions = engine_api.list_engine_strategy_versions(
        anonymous,
        include_archived=False,
        kind=None,
        limit=1,
    )
    assert [item["name_zh"] for item in versions["items"]] == ["公开旧版本"]

    trials = factor_analyzer.list_research_trials(limit=2, public_only=True)
    assert [item["name_zh"] for item in trials["items"]] == ["公开研究报告"]

    studies = factor_analyzer.list_saved_factor_studies(limit=1, public_only=True)
    assert [item["name_zh"] for item in studies["items"]] == ["公开因子研究"]
    assert "FACTOR_PRIVATE_SENTINEL" not in json.dumps(studies)
    assert "FACTOR_PRIVATE_DSL_SENTINEL" not in json.dumps(studies)
