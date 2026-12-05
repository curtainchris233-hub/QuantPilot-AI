"""QP-038: private shadow sessions stay behind the administrator boundary."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from config import settings
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineStrategySource,
    EngineStrategyVersion,
)
from models.shadow import ShadowSession, ShadowTrade


def _cloud_headers(secret: str, role: str) -> dict[str, str]:
    return {
        "X-QuantPilot-Service-Secret": secret,
        "X-QuantPilot-User-Role": role,
    }


def test_private_shadow_session_is_not_anonymously_readable(monkeypatch):
    secret = "qp038-shadow-session-service-secret"
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", secret)

    database.ensure_shadow_tables()
    db = database.SessionLocal()
    session_id = None
    try:
        session = ShadowSession(
            name="PRIVATE_SHADOW_NAME_SENTINEL",
            symbol="NVDA",
            market="us_equity",
            currency="USD",
            strategy_id="chanlun_structure",
            strategy_params_json=json.dumps(
                {"private_parameter": "PRIVATE_PARAMS_SENTINEL"}
            ),
            initial_capital=100000.0,
            cash=91234.56,
            position_qty=12.0,
            avg_entry_price=180.25,
            current_equity=91450.0,
            peak_equity=100000.0,
            max_drawdown_pct=8.55,
            max_allowed_dd_pct=12.0,
            status="RUNNING",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        session_id = session.id
        db.add(
            ShadowTrade(
                session_id=session.id,
                symbol="NVDA",
                action="BUY",
                bar_label="2026-12-04",
                price=180.25,
                quantity=12.0,
                fee=1.08,
                notional=2163.0,
                equity_after=91450.0,
                reason="PRIVATE_TRADE_REASON_SENTINEL",
            )
        )
        db.commit()
    finally:
        db.close()

    assert session_id is not None
    try:
        client = TestClient(app)
        public_headers = _cloud_headers(secret, "public")

        list_response = client.get(
            "/api/trading/shadow/sessions",
            headers=public_headers,
        )
        detail_response = client.get(
            f"/api/trading/shadow/sessions/{session_id}",
            headers=public_headers,
        )

        assert list_response.status_code == 403
        assert detail_response.status_code == 403
        for marker in (
            "PRIVATE_SHADOW_NAME_SENTINEL",
            "PRIVATE_PARAMS_SENTINEL",
            "PRIVATE_TRADE_REASON_SENTINEL",
        ):
            assert marker not in list_response.text
            assert marker not in detail_response.text

        admin_headers = _cloud_headers(secret, "admin")
        admin_list = client.get(
            "/api/trading/shadow/sessions",
            headers=admin_headers,
        )
        admin_detail = client.get(
            f"/api/trading/shadow/sessions/{session_id}",
            headers=admin_headers,
        )
        assert admin_list.status_code == 200
        assert admin_detail.status_code == 200
        assert "PRIVATE_SHADOW_NAME_SENTINEL" in admin_list.text
        assert "PRIVATE_TRADE_REASON_SENTINEL" in admin_detail.text
    finally:
        db = database.SessionLocal()
        try:
            db.query(ShadowTrade).filter_by(session_id=session_id).delete(
                synchronize_session=False
            )
            db.query(ShadowSession).filter_by(id=session_id).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()


def test_engine_table_reinit_does_not_publish_user_artifacts():
    engine = create_engine("sqlite://")
    database.ensure_engine_tables(target_engine=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = session_factory()
    try:
        source = EngineStrategySource(
            name_zh="User source",
            kind="dsl_cross_section",
            category="custom",
            template_id="autopilot_us_momentum_v1",
            universe_ref="pool:US",
            source_code="{}",
            code_hash="user-source-hash",
        )
        db.add(source)
        db.flush()
        version = EngineStrategyVersion(
            source_id=source.id,
            template_id="autopilot_us_momentum_v1",
            version_tag="user-v1",
            name_zh="User version",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="SPY",
            code_hash="user-version-hash",
            source_code_snapshot="{}",
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
        )
        db.add(version)
        db.flush()
        deployment = EngineDeployment(
            name_zh="User version",
            version_id=version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="SPY",
            timeframe="1d",
        )
        db.add(deployment)
        db.commit()
        source_id, version_id, deployment_id = source.id, version.id, deployment.id
    finally:
        db.close()

    database.ensure_engine_tables(target_engine=engine)

    db = session_factory()
    try:
        source = db.query(EngineStrategySource).filter_by(id=source_id).one()
        version = db.query(EngineStrategyVersion).filter_by(id=version_id).one()
        deployment = db.query(EngineDeployment).filter_by(id=deployment_id).one()
        assert (source.owner_id, source.visibility) == ("owner", "PRIVATE")
        assert (version.owner_id, version.visibility) == ("owner", "PRIVATE")
        assert (deployment.owner_id, deployment.visibility) == ("owner", "PRIVATE")
    finally:
        db.close()
