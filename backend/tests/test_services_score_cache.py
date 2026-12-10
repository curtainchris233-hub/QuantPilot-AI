"""评分缓存与启动预热：让首屏 /api/signals/active 从 25 秒降到"打开就有"。

这里验证四件事：
1. 缓存只保留未过期条目，且条目数有硬上限（内存可预期）；
2. 预热按股票池逐个算、单个失败不中断、成功的写缓存；
3. 已有未过期缓存时预热不重复调用评估器；
4. `/api/signals/active` 默认读缓存并如实返回 hits/misses/warmup，`refresh=true` 强制重算。
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import database
from api import signals as signals_api
from api import scoring as scoring_api
from main import app
from scoring.fusion import build_score_cache_key
from services import score_cache


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    database.init_db()
    score_cache.clear()
    monkeypatch.setattr(signals_api, "_get_account", lambda db: SimpleNamespace(cash=100_000.0))
    yield TestClient(app)
    score_cache.clear()


def _fake_scores(symbol: str) -> dict:
    return {
        "symbol": symbol,
        "name": f"{symbol} Inc.",
        "price": 100.0,
        "change_percent": 0.5,
        "price_as_of": "2026-12-08T20:00:00+00:00",
        "data_quality": {"score_status": "OK", "quote_source": "test", "quote_quality": "DELAYED"},
        "investment_score": 60.0,
        "timing_score": 60.0,
        "risk_score": 40.0,
        "composite_score": 62.0,
    }


def test_put_get_roundtrip_and_ttl():
    score_cache.put_score("nvda", {"a": 1})
    assert score_cache.get_score("NVDA") == {"a": 1}

    score_cache.put_score("NVDA", {"a": 2}, stored_at=time.time() - 10_000)
    assert score_cache.get_score("NVDA", max_age_seconds=60) is None
    # 过期条目会被移除，不会在后续请求里"复活"。
    assert score_cache.size() == 0


def test_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(score_cache, "MAX_ENTRIES", 3)
    base = time.time()
    for index in range(5):
        score_cache.put_score(f"S{index}", {"i": index}, stored_at=base + index)
    assert score_cache.size() == 3
    assert score_cache.get_score("S0") is None
    assert score_cache.get_score("S4") == {"i": 4}


def test_warm_scores_fills_cache_and_reports_progress():
    seen = []

    def fake(symbol: str) -> dict:
        seen.append(symbol)
        return {"symbol": symbol}

    state = score_cache.warm_scores(["A", "b", "A"], evaluator=fake)
    assert seen == ["A", "B"]
    assert state["total"] == 2 and state["done"] == 2 and state["failed"] == 0
    assert state["running"] is False and state["finished_at"] is not None
    assert score_cache.get_score("A") == {"symbol": "A"}

    seen.clear()
    again = score_cache.warm_scores(["A", "B"], evaluator=fake)
    assert seen == []  # 未过期缓存直接命中，不重复计算
    assert again["done"] == 2


def test_warm_scores_counts_failures_without_stopping():
    def fake(symbol: str) -> dict:
        if symbol == "BAD":
            raise RuntimeError("provider down")
        return {"symbol": symbol}

    state = score_cache.warm_scores(["BAD", "GOOD"], evaluator=fake)
    assert state["failed"] == 1 and state["done"] == 2
    assert score_cache.get_score("BAD") is None  # 失败不缓存
    assert score_cache.get_score("GOOD") == {"symbol": "GOOD"}
    assert state["last_error"].startswith("BAD:")


def test_score_cache_rejects_transient_missing_vix():
    score_cache.put_score(
        "NVDA",
        {
            "symbol": "NVDA",
            "data_quality": {"score_status": "OK", "vix_available": False},
        },
    )
    assert score_cache.get_score("NVDA") is None


def test_warm_scores_supports_bounded_parallel_prefetch():
    seen: set[str] = set()

    def fake(symbol: str) -> dict:
        seen.add(symbol)
        return {"symbol": symbol}

    state = score_cache.warm_scores(
        ["A", "B", "C", "D"],
        evaluator=fake,
        max_workers=3,
    )

    assert seen == {"A", "B", "C", "D"}
    assert state["done"] == 4
    assert state["failed"] == 0
    assert score_cache.size() == 4


def test_canonical_scoring_endpoint_reuses_formula_matched_cache(client, monkeypatch):
    calls = {"count": 0}
    runtime_weights = (
        scoring_api.get_runtime_config() or {}
    ).get("scoring_weights") or {}

    def fake_eval(symbol: str, **_kwargs):
        calls["count"] += 1
        payload = _fake_scores(symbol)
        payload["canonical_symbol"] = symbol
        payload["calculation_trace"] = {
            "cache_key": build_score_cache_key(symbol, runtime_weights),
        }
        return payload

    monkeypatch.setattr(
        scoring_api.ScoreFusionEngine,
        "evaluate_symbol",
        staticmethod(fake_eval),
    )
    first = client.get("/api/scoring/evaluate/NVDA")
    second = client.get("/api/scoring/evaluate/NVDA")

    assert first.status_code == 200
    assert second.status_code == 200
    assert calls["count"] == 1
    assert first.json()["composite_score"] == second.json()["composite_score"]


def test_active_signals_serves_cached_scores_and_reports_hits(client, monkeypatch):
    calls = {"n": 0}

    def fake_eval(symbol: str, **kwargs):
        calls["n"] += 1
        return _fake_scores(symbol)

    monkeypatch.setattr(
        signals_api.ScoreFusionEngine, "evaluate_symbol", staticmethod(fake_eval)
    )
    monkeypatch.setattr(
        signals_api.DecisionMatrixEngine,
        "evaluate",
        staticmethod(
            lambda symbol, scores: {
                "level": "L3",
                "type": "DAILY_OBSERVATION",
                "title": f"观察 · {symbol}",
                "rationale": "测试用固定决策",
                "action_required": "HOLD_OR_OBSERVE",
                "urgency": "LOW",
            }
        ),
    )

    first = client.get("/api/signals/active")
    assert first.status_code == 200, first.text
    body = first.json()
    # 交易机会与研究简报共用同一套六维角色
    sample_items = (
        body["l2_trade_opportunities"] + body["l3_watchlist"] + body["l1_risk_exits"]
    )
    assert sample_items, body
    roles = sample_items[0].get("research_roles") or {}
    assert str(roles.get("summary_zh") or "").startswith("六维角色：")
    assert isinstance(roles.get("stances"), dict) and len(roles["stances"]) == 6
    total = body["total_count"]
    assert total >= 1
    assert body["cache"]["misses"] == total
    assert body["cache"]["hits"] == 0
    assert body["cache"]["forced_refresh"] is False
    assert "warmup" in body["cache"]
    computed = calls["n"]
    assert computed == total

    second = client.get("/api/signals/active")
    assert second.status_code == 200
    cached = second.json()
    assert cached["cache"]["hits"] == total
    assert cached["cache"]["misses"] == 0
    assert calls["n"] == computed  # 没有重复计算

    forced = client.get("/api/signals/active?refresh=true")
    assert forced.status_code == 200
    refreshed = forced.json()
    assert refreshed["cache"]["forced_refresh"] is True
    assert refreshed["cache"]["misses"] == total
    assert calls["n"] == computed * 2


def test_nonblocking_returns_partial_results_while_warming(client, monkeypatch):
    """预热进行中：先返回已就绪标的，未评估的如实标 pending，不阻塞首屏。"""
    from config import settings
    from runtime_config import get_runtime_config

    universe = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)
    assert len(universe) >= 2
    score_cache.clear()
    score_cache.put_score(universe[0], _fake_scores(universe[0]))

    calls = {"n": 0}

    def fake_eval(symbol: str, **kwargs):
        calls["n"] += 1
        return _fake_scores(symbol)

    monkeypatch.setattr(signals_api.ScoreFusionEngine, "evaluate_symbol", staticmethod(fake_eval))
    monkeypatch.setattr(
        signals_api.DecisionMatrixEngine,
        "evaluate",
        staticmethod(lambda symbol, scores: {"level": "L3", "type": "DAILY_OBSERVATION", "title": f"观察 · {symbol}", "rationale": "测试", "action_required": "HOLD_OR_OBSERVE", "urgency": "LOW"}),
    )
    from services import score_cache as score_cache_module

    monkeypatch.setattr(
        score_cache_module,
        "warmup_state",
        lambda: {"running": True, "total": len(universe), "done": 1, "failed": 0},
    )

    r = client.get("/api/signals/active", params={"nonblocking": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cache"]["partial"] is True
    assert body["cache"]["pending_count"] == len(universe) - 1
    assert len(body["cache"]["pending_symbols"]) == len(universe) - 1
    assert body["evaluated_count"] == 1
    assert calls["n"] == 0  # 没有为了首屏去逐个硬算

    # 预热结束后（running=False），同一请求会补齐未命中项
    monkeypatch.setattr(score_cache_module, "warmup_state", lambda: {"running": False, "total": len(universe), "done": len(universe), "failed": 0})
    body_full = client.get("/api/signals/active", params={"nonblocking": "true"}).json()
    assert body_full["cache"]["partial"] is False
    assert body_full["evaluated_count"] == len(universe)
    assert calls["n"] == len(universe) - 1


def test_unavailable_score_is_not_cached():
    """一次数据源抖动不能让页面在 TTL 内一直显示"行情不可用"。"""
    score_cache.clear()
    score_cache.put_score("NOCACHE", {"data_quality": {"score_status": "UNAVAILABLE"}, "symbol": "NOCACHE"})
    assert score_cache.get_score("NOCACHE") is None

    score_cache.put_score("NOCACHE", {"data_quality": {"score_status": "OK"}, "symbol": "NOCACHE"})
    cached = score_cache.get_score("NOCACHE")
    assert cached is not None
    assert cached["data_quality"]["score_status"] == "OK"
