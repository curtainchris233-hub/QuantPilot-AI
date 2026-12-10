"""V6.0 tests: Plain-Chinese AI Strategy Copilot, Shadow Alpha Arena, Consensus Picks, and Resend Digest."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import database
from config import settings
from engine.ai_strategy_copilot import (
    COPILOT_PRESETS,
    deploy_copilot_draft_to_shadow,
    list_copilot_presets,
    synthesize_strategy_from_prompt,
)
from engine.dsl_compiler import compile_strategy_dsl
from engine.shadow_arena import (
    auto_prune_weak_shadow_deployments,
    build_shadow_arena_report,
    send_arena_alpha_digest_email,
)
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


def _synthetic_bars(symbol: str, *, start_px: float, drift: float, vol: float = 0.012, n: int = 120):
    bars = []
    px = float(start_px)
    d = date(2025, 1, 2)
    created = 0
    while created < n:
        if d.weekday() < 5:
            wave = math.sin(created * 0.25) * vol
            ret = drift + wave
            open_px = px
            close_px = max(2.0, open_px * (1.0 + ret))
            high_px = max(open_px, close_px) * 1.01
            low_px = min(open_px, close_px) * 0.99
            bars.append(
                {
                    "date": d.isoformat(),
                    "open": round(open_px, 4),
                    "high": round(high_px, 4),
                    "low": round(low_px, 4),
                    "close": round(close_px, 4),
                    "volume": float(2_000_000 + (created % 10) * 180_000),
                }
            )
            px = close_px
            created += 1
        d += timedelta(days=1)
    return bars


def _synthetic_universe_map():
    return {
        "NVDA": _synthetic_bars("NVDA", start_px=100.0, drift=0.0045, vol=0.011),
        "AVGO": _synthetic_bars("AVGO", start_px=140.0, drift=0.0038, vol=0.010),
        "MSFT": _synthetic_bars("MSFT", start_px=380.0, drift=0.0022, vol=0.007),
        "AAPL": _synthetic_bars("AAPL", start_px=190.0, drift=0.0026, vol=0.008),
        "AMD": _synthetic_bars("AMD", start_px=115.0, drift=0.0018, vol=0.014),
        "QQQ": _synthetic_bars("QQQ", start_px=430.0, drift=0.0015, vol=0.006),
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


def test_v60_copilot_presets_and_deterministic_chinese_parsing_across_markets():
    presets_res = list_copilot_presets()
    assert presets_res["count"] == len(COPILOT_PRESETS) >= 6

    cases = [
        (
            "聚焦半导体和 AI 芯片龙头，捕捉放量主升浪，每周换仓拿最强的 4 只，回撤红线 18%",
            "theme:semiconductor",
            "volume_money_flow",
            4,
            "weekly",
            18.0,
        ),
        (
            "做一个 A 股核心池稳健低波防守策略，每月调仓选 6 只，最大回撤 10%",
            "pool:CN",
            "low_vol_defensive",
            6,
            "monthly",
            10.0,
        ),
        (
            "在港股科技池找超跌企稳反弹的标的，每周拿 3 只，等权配置",
            "pool:HK",
            "mean_reversion_bounce",
            3,
            "weekly",
            15.0,
        ),
        (
            "美股龙头回踩低吸不追高，每周选 5 只，最大回撤 14%",
            "pool:US",
            "pullback_trend",
            5,
            "weekly",
            14.0,
        ),
    ]

    for prompt, exp_univ, exp_arch, exp_top_n, exp_reb, exp_dd in cases:
        res = synthesize_strategy_from_prompt(prompt=prompt, use_llm=False, verify_now=False)
        assert res["synthesis_mode"] == "DETERMINISTIC_QUANT_ENGINE"
        assert res["universe_ref"] == exp_univ
        assert res["archetype"] == exp_arch
        assert res["dsl"]["top_n"] == exp_top_n
        assert res["dsl"]["rebalance"] == exp_reb
        assert res["max_allowed_dd_pct"] == exp_dd
        # Every synthesized DSL MUST pass strict AST compilation
        compiled = compile_strategy_dsl(res["source_code"])
        assert compiled.code_hash == res["code_hash"]
        assert res["explanation"]["weak_regime_warning_zh"]


def test_v60_copilot_llm_ast_whitelist_rejects_malicious_output_and_accepts_valid_dsl(monkeypatch):
    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-example-placeholder")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "https://api.example.invalid/v1")
    monkeypatch.setattr(settings, "LLM_MODEL", "gpt-test")

    # 1. Malicious/hallucinated LLM response must be rejected by AST whitelist & fall back safely
    bad_payload = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "name_zh": "恶意注入策略",
                            "filter": "__import__('os').system('echo pwned') == 0",
                            "order_by": "hallucinated_secret_factor",
                            "top_n": 4,
                            "rebalance": "weekly",
                            "weight_scheme": "equal",
                        }
                    )
                }
            }
        ]
    }
    with patch("engine.ai_strategy_copilot.httpx.post", return_value=SimpleNamespace(status_code=200, json=lambda: bad_payload)):
        res_bad = synthesize_strategy_from_prompt(
            prompt="美股低波稳健每周选 5 只",
            use_llm=True,
            verify_now=False,
        )
    assert res_bad["synthesis_mode"] == "DETERMINISTIC_QUANT_ENGINE"
    assert "__import__" not in res_bad["source_code"]

    # 2. Valid AST-whitelisted LLM response should be accepted cleanly
    good_payload = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "name_zh": "美股高质量动量精调版",
                            "summary_plain_zh": "基于 50 日均线与 60 日动量的低波精选策略",
                            "filter": "close > sma_50 and rsi_14 < 70",
                            "order_by": "0.6 * rank(ret_60d) - 0.4 * rank(volatility_20d)",
                            "top_n": 4,
                            "rebalance": "weekly",
                            "weight_scheme": "inverse_vol",
                        }
                    )
                }
            }
        ]
    }
    with patch("engine.ai_strategy_copilot.httpx.post", return_value=SimpleNamespace(status_code=200, json=lambda: good_payload)):
        res_good = synthesize_strategy_from_prompt(
            prompt="美股低波稳健每周选 4 只",
            use_llm=True,
            verify_now=False,
        )
    assert res_good["synthesis_mode"] == "LLM_AST_VERIFIED"
    assert res_good["name_zh"] == "美股高质量动量精调版"
    assert compile_strategy_dsl(res_good["source_code"]).top_n == 4


def test_v60_copilot_instant_backtest_2x_cost_stress_and_one_click_shadow_deploy():
    bars_map = _synthetic_universe_map()
    res = synthesize_strategy_from_prompt(
        prompt="美股站稳 20 日均线的强势龙头，每周选 3 只，按得分加权，回撤红线 15%",
        use_llm=False,
        verify_now=True,
        bars_by_symbol_override=bars_map,
    )
    assert res["backtest"] is not None
    assert res["backtest"]["symbols_evaluated"] == 6
    assert res["backtest"]["cost_stress_2x"] is not None
    assert "net_return_2x_pct" in res["backtest"]["cost_stress_2x"]
    assert "survives_2x_cost" in res["backtest"]["cost_stress_2x"]
    assert res["readiness"]["verdict"] in ("PASS", "WARN", "REJECT")

    deployed = None
    try:
        deployed = deploy_copilot_draft_to_shadow(
            {
                "source_code": res["source_code"],
                "name_zh": "V60测试AI影子策略",
                "universe_ref": res["universe_ref"],
                "benchmark_symbol": "QQQ",
                "initial_capital": 50000,
                "max_allowed_dd_pct": 14,
                "verdict": res["readiness"]["verdict"],
                "metrics_full": res["backtest"]["metrics"],
                "run_initial_step": True,
                "lookback_bars": 8,
            },
            bars_by_symbol_override=bars_map,
        )
        assert deployed["ok"] is True
        assert deployed["deployment"]["mode"] == "VIRTUAL_PAPER"
        assert deployed["deployment"]["status"] == "RUNNING"
        assert deployed["initial_step"] is not None
        assert deployed["initial_step"]["processed_bars"] >= 1
    finally:
        if deployed:
            _cleanup_engine_ids(
                version_ids=[deployed["version_id"]],
                deployment_ids=[deployed["deployment"]["id"]],
            )


def test_v60_shadow_arena_scoring_consensus_allocation_and_auto_prune():
    database.ensure_engine_tables()
    created_ver_ids = []
    created_dep_ids = []
    try:
        db = database.SessionLocal()
        try:
            ver = EngineStrategyVersion(
                template_id="v60_arena_unit",
                version_tag="v1-unit",
                name_zh="V60竞技场单元测试策略",
                kind="dsl_cross_section",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                code_hash="v60hash0001",
                source_code_snapshot='{"filter":"close > sma_20","order_by":"rank(ret_20d)","top_n":3}',
                params_json="{}",
                verdict="PASS",
                lifecycle_status="PAPER",
                is_archived=False,
            )
            db.add(ver)
            db.commit()
            db.refresh(ver)
            created_ver_ids.append(ver.id)

            champ_a = EngineDeployment(
                name_zh="V60领跑策略A",
                version_id=ver.id,
                mode="VIRTUAL_PAPER",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                initial_capital=100000.0,
                cash=40000.0,
                current_equity=112000.0,
                peak_equity=113000.0,
                max_drawdown_pct=2.0,
                max_allowed_dd_pct=15.0,
                status="RUNNING",
                guardian_state="HEALTHY",
                total_virtual_trades=12,
            )
            champ_b = EngineDeployment(
                name_zh="V60领跑策略B",
                version_id=ver.id,
                mode="VIRTUAL_PAPER",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                initial_capital=100000.0,
                cash=50000.0,
                current_equity=107000.0,
                peak_equity=108000.0,
                max_drawdown_pct=3.0,
                max_allowed_dd_pct=15.0,
                status="RUNNING",
                guardian_state="HEALTHY",
                total_virtual_trades=11,
            )
            laggard = EngineDeployment(
                name_zh="V60触线淘汰策略C",
                version_id=ver.id,
                mode="VIRTUAL_PAPER",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                initial_capital=100000.0,
                cash=82000.0,
                current_equity=82000.0,
                peak_equity=100000.0,
                max_drawdown_pct=18.0,
                max_allowed_dd_pct=15.0,
                status="RUNNING",
                guardian_state="HEALTHY",
                total_virtual_trades=15,
            )
            db.add_all([champ_a, champ_b, laggard])
            db.commit()
            for d in (champ_a, champ_b, laggard):
                db.refresh(d)
                created_dep_ids.append(d.id)

            # No official score is shown until at least 10 resolved forward (5-day)
            # outcomes exist. In particular, zero-trade strategies must not receive
            # a neutral fallback score that looks like empirical evidence.
            arena_without_evidence = build_shadow_arena_report(ensure_fleet=False)
            by_id_without_evidence = {
                r["id"]: r for r in arena_without_evidence["leaderboard"]
            }
            for dep_id in created_dep_ids:
                row = by_id_without_evidence[dep_id]
                assert row["fitness_score"] is None
                assert row["rank"] is None
                assert row["recommended_allocation_pct"] == 0.0
                assert row["fitness_evidence_sample_size"] == 0

            resolved_signals = []
            win_counts = {
                champ_a.id: 8,
                champ_b.id: 7,
                laggard.id: 2,
            }
            for dep in (champ_a, champ_b, laggard):
                for idx in range(10):
                    won = idx < win_counts[dep.id]
                    resolved_signals.append(
                        EngineFormalSignal(
                            signal_uid=f"sig-v60-arena-{ver.id}-{dep.id}-{idx}",
                            dedupe_key=f"dedupe-v60-arena-{ver.id}-{dep.id}-{idx}",
                            deployment_id=int(dep.id),
                            version_id=int(ver.id),
                            version_tag=ver.version_tag,
                            strategy_name_zh=dep.name_zh,
                            classification="FORMAL",
                            symbol=f"V60S{idx}",
                            symbol_name=f"Arena sample {idx}",
                            market="US",
                            timeframe="1d",
                            bar_date=f"2026-01-{idx + 1:02d}",
                            valid_until_date="2026-01-31",
                            action="ENTRY",
                            prev_weight_pct=0.0,
                            target_weight_pct=10.0,
                            reference_price=100.0,
                            opportunity_status="EXPIRED",
                            outcome_status="EVALUATED",
                            ret_5d_pct=1.5 if won else -1.0,
                            reason_zh="V60 竞技场最小样本验证",
                        )
                    )
            db.add_all(resolved_signals)
            db.commit()

            # Both healthy leaders share one strategy family -> family count stays 1, instance count stays 2.
            # Use a test-only symbol so earlier test modules cannot add unrelated votes.
            db.add_all(
                [
                    EngineVirtualPosition(
                        deployment_id=champ_a.id,
                        symbol="V60UNI",
                        market="US",
                        quantity=200.0,
                        avg_entry_price=120.0,
                        last_price=145.0,
                        market_value=29000.0,
                        unrealized_pnl=5000.0,
                    ),
                    EngineVirtualPosition(
                        deployment_id=champ_b.id,
                        symbol="V60UNI",
                        market="US",
                        quantity=180.0,
                        avg_entry_price=125.0,
                        last_price=145.0,
                        market_value=26100.0,
                        unrealized_pnl=3600.0,
                    ),
                    # Eliminated laggard holds BADX -> must be excluded from consensus picks!
                    EngineVirtualPosition(
                        deployment_id=laggard.id,
                        symbol="BADX",
                        market="US",
                        quantity=100.0,
                        avg_entry_price=50.0,
                        last_price=35.0,
                        market_value=3500.0,
                        unrealized_pnl=-1500.0,
                    ),
                ]
            )
            db.commit()
        finally:
            db.close()

        champ_a_id, champ_b_id, laggard_id = created_dep_ids

        arena = build_shadow_arena_report(ensure_fleet=False)
        by_id = {r["id"]: r for r in arena["leaderboard"]}
        assert by_id[champ_a_id]["arena_tier"] == "CHAMPION_CANDIDATE"
        assert by_id[champ_b_id]["arena_tier"] == "CHAMPION_CANDIDATE"
        assert by_id[laggard_id]["arena_tier"] == "ELIMINATION_CANDIDATE"
        assert by_id[champ_a_id]["fitness_score"] > by_id[laggard_id]["fitness_score"]
        assert by_id[laggard_id]["recommended_allocation_pct"] == 0.0

        # Allocation sum across eligible strategies ~= 100%
        total_alloc = sum(item["recommended_allocation_pct"] for item in arena["allocation_plan"])
        assert 99.0 <= total_alloc <= 101.0

        # Consensus picks include V60UNI (two instances, one family) and exclude the laggard.
        picks_by_sym = {p["symbol"]: p for p in arena["consensus_picks"]}
        assert "V60UNI" in picks_by_sym
        assert picks_by_sym["V60UNI"]["strategies_count"] == 1
        assert picks_by_sym["V60UNI"]["strategy_instance_count"] == 2
        assert picks_by_sym["V60UNI"]["deduplicated_instance_count"] == 1
        assert len(picks_by_sym["V60UNI"]["contributions"]) == 2
        assert "BADX" not in picks_by_sym

        # Auto-prune pauses the breached laggard while keeping champions RUNNING
        pruned = auto_prune_weak_shadow_deployments(dry_run=False)
        assert pruned["ok"] is True
        pruned_ids = {p["deployment_id"] for p in pruned["pruned"]}
        assert laggard_id in pruned_ids
        assert champ_a_id not in pruned_ids

        refreshed_by_id = {r["id"]: r for r in pruned["arena"]["leaderboard"]}
        assert refreshed_by_id[laggard_id]["status"] == "PAUSED"
        assert refreshed_by_id[champ_a_id]["status"] == "RUNNING"
    finally:
        _cleanup_engine_ids(version_ids=created_ver_ids, deployment_ids=created_dep_ids)


def test_v60_arena_digest_email_resend_and_not_configured(monkeypatch):
    # 1. Honest NOT_CONFIGURED when RESEND_API_KEY and SMTP are unset
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    res_unconf = send_arena_alpha_digest_email(to="trader@example.com")
    assert res_unconf["ok"] is False
    assert res_unconf["status"] == "NOT_CONFIGURED"

    # 2. Resend-first HTTP 200 delivery with scanner-safe placeholder key & onboarding@resend.dev default sender
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_example_placeholder")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto")

    captured = {}

    def _fake_post(url, *, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["from"] = (json or {}).get("from")
        captured["subject"] = (json or {}).get("subject")
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"id": "re_v60_digest_001"},
            text='{"id":"re_v60_digest_001"}',
        )

    with patch("sentinel.email_providers.httpx.post", side_effect=_fake_post):
        res_ok = send_arena_alpha_digest_email(to="trader@example.com")

    assert res_ok["ok"] is True
    assert res_ok["provider"] == "resend"
    assert res_ok["status"] == "SENT"
    assert res_ok["message_id"] == "re_v60_digest_001"
    assert "onboarding@resend.dev" in str(captured.get("from", ""))
    assert "影子盘精选速报" in str(captured.get("subject", ""))


def test_v60_cloud_public_access_allows_copilot_and_arena_while_keeping_live_trading_locked(monkeypatch):
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v60-gateway-secret-for-test")

    client = TestClient(app)
    pub_headers = {
        "X-QuantPilot-Service-Secret": "v60-gateway-secret-for-test",
        "X-QuantPilot-User-Role": "public",
    }

    # Public cloud visitor can use all V6.0 zero-real-money endpoints without admin login
    r1 = client.get("/api/engine/copilot/presets", headers=pub_headers)
    assert r1.status_code == 200
    assert r1.json()["count"] >= 6

    r2 = client.post(
        "/api/engine/copilot/synthesize",
        headers=pub_headers,
        json={"prompt": "美股低波稳健每周选 5 只", "use_llm": False, "verify_now": False},
    )
    assert r2.status_code == 200
    assert r2.json()["universe_ref"] == "pool:US"

    r3 = client.get("/api/engine/autopilot/arena", headers=pub_headers)
    assert r3.status_code == 200
    assert "leaderboard" in r3.json()
    assert "consensus_picks" in r3.json()

    r4_pub = client.post("/api/engine/autopilot/arena/auto-prune", headers=pub_headers, json={"dry_run": True})
    assert r4_pub.status_code == 403

    admin_headers = {
        "X-QuantPilot-Service-Secret": "v60-gateway-secret-for-test",
        "X-QuantPilot-User-Role": "admin",
    }
    r4_admin = client.post("/api/engine/autopilot/arena/auto-prune", headers=admin_headers, json={"dry_run": True})
    assert r4_admin.status_code == 200
    assert r4_admin.json()["ok"] is True

    # Real-money broker accounts & live unlock stay strictly 403 forbidden for non-admin!
    r_live_acct = client.get("/api/trading/accounts", headers=pub_headers)
    assert r_live_acct.status_code == 403
    r_live_unlock = client.post("/api/trading/unlock-live", headers=pub_headers, json={"phrase": "unlock"})
    assert r_live_unlock.status_code == 403
