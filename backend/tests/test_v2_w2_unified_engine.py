"""V2.0 W2：回测与准入必须只有一个引擎、只信服务端证据。"""

import json
from pathlib import Path

import database
from engine.ai_strategy_copilot import deploy_copilot_draft_to_shadow
from models.engine_models import EngineDeployment, EngineStrategyVersion

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_backtest_api_defaults_to_closed_bars_only():
    src = (REPO_ROOT / "api" / "backtest.py").read_text(encoding="utf-8")
    assert 'bool(payload.get("closed_bars_only", True))' in src
    assert 'bool(payload.get("closed_bars_only", False))' not in src


def test_clientside_verdict_and_metrics_cannot_enter_copilot_version():
    database.ensure_engine_tables()
    payload = {
        "source_code": json.dumps(
            {
                "name_zh": "W2客户端伪造测试",
                "filter": "close > sma_20",
                "order_by": "rank(ret_20d)",
                "top_n": 3,
                "rebalance": "weekly",
            },
            ensure_ascii=False,
        ),
        "name_zh": "W2客户端伪造测试",
        "universe_ref": "pool:US",
        "benchmark_symbol": "QQQ",
        "initial_capital": 50000,
        "verdict": "PASS",
        "verdict_summary_zh": "客户端说通过了",
        "metrics_full": {"annualized_return_pct": 999.0, "sharpe_ratio": 9.9},
        "run_initial_step": False,
    }
    deployed = None
    ver_id = None
    try:
        deployed = deploy_copilot_draft_to_shadow(payload)
        ver_id = int(deployed["version_id"])
        db = database.SessionLocal()
        try:
            ver = db.query(EngineStrategyVersion).filter_by(id=ver_id).first()
            assert ver is not None
            assert ver.verdict == "WARN"
            assert ver.metrics_full_json is None
            assert "不被采信" in (ver.verdict_summary_zh or "")
        finally:
            db.close()
    finally:
        if deployed:
            db = database.SessionLocal()
            try:
                db.query(EngineDeployment).filter_by(version_id=ver_id).delete()
                db.query(EngineStrategyVersion).filter_by(id=ver_id).delete()
                db.commit()
            finally:
                db.close()


def test_shadow_arena_recomputes_evidence_instead_of_trusting_db_verdict():
    src = (REPO_ROOT / "engine" / "shadow_arena.py").read_text(encoding="utf-8")
    assert "evaluate_version_rows" in src
    assert 'EngineStrategyVersion.verdict == "PASS"' not in src
