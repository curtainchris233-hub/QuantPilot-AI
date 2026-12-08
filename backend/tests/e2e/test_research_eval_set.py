"""AI 投研离线评测集（确定性部分）。

目的：在接入任何 LLM 之前，先把"研究简报有没有说真话"变成可判分的测试：

1. 证据完整：每个维度的 evidence_refs 都能指回真实证据；每一条证据都有来源与截至时间。
2. 区分能力：强基本面 + 上升趋势 vs 弱基本面 + 下降趋势，投资分必须前者更高、
   风险分必须后者更高 —— 不是模板文案。
3. 缺失诚实：只有 PE/ROE 的部分财报，必须列出 unavailable_metrics 并出现"数据暂缺"，
   不能把缺失指标写成 0。
4. 可复现：同样的行情与财报，两次请求（除生成时间外）完全一致。
5. 不泄漏：输出里没有密钥样式字符串、没有本机绝对路径。
6. 与账本对照：注入一条正式 ENTRY 信号后，研究立场与信号的一致性状态必须符合规则。

这里只用确定性数据与 provider harness，不依赖任何外部网络或 LLM 密钥。
"""

from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from research import service as research_service


def _trend_bars(n: int = 260, start: float = 100.0, drift: float = 0.0015, noise: float = 0.006, seed: int = 1):
    rng = np.random.default_rng(seed)
    day = dt.date(2024, 1, 2)
    px = start
    bars = []
    for _ in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        ret = drift + float(rng.normal(0.0, noise))
        open_px = px
        close_px = max(1.0, open_px * (1.0 + ret))
        high = max(open_px, close_px) * (1.0 + abs(float(rng.normal(0.0, 0.002))))
        low = min(open_px, close_px) * (1.0 - abs(float(rng.normal(0.0, 0.002))))
        bars.append(
            {
                "date": day.isoformat(),
                "open": round(open_px, 4),
                "high": round(high, 4),
                "low": round(low, 4),
                "close": round(close_px, 4),
                "volume": 1_000_000.0,
            }
        )
        px = close_px
        day += dt.timedelta(days=1)
    return bars


def _register_eval_symbols(provider_harness, e2e_helpers) -> None:
    strong_bars = _trend_bars(drift=0.0018, seed=11)
    weak_bars = _trend_bars(drift=-0.0016, seed=22)
    provider_harness.register_symbol(
        "STRONG",
        bars=strong_bars,
        yf_info=e2e_helpers.make_strong_yf_info("STRONG", price=strong_bars[-1]["close"]),
    )
    provider_harness.register_symbol(
        "WEAK",
        bars=weak_bars,
        yf_info=e2e_helpers.make_weak_yf_info("WEAK", price=weak_bars[-1]["close"]),
    )
    provider_harness.register_symbol(
        "PARTIAL",
        bars=_trend_bars(seed=33),
        yf_info=e2e_helpers.make_partial_yf_info("PARTIAL", price=100.0),
    )


def _assert_evidence_integrity(payload: dict) -> None:
    valid = {str(item.get("id")) for item in payload.get("evidences") or [] if item.get("id")}
    assert valid, "研究简报必须至少有一条证据"
    for evidence in payload["evidences"]:
        assert str(evidence.get("fact") or "").strip(), evidence
        assert str(evidence.get("source") or "").strip(), evidence
        assert str(evidence.get("as_of") or "").strip(), evidence
    for dimension in payload["ten_dimensions"]:
        refs = set(dimension.get("evidence_refs") or [])
        assert refs.issubset(valid), (dimension["index"], sorted(refs - valid))


def test_research_eval_strong_vs_weak_scores_actually_discriminate(
    client, provider_harness, e2e_helpers
):
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()
    strong = client.get("/api/research/STRONG").json()
    weak = client.get("/api/research/WEAK").json()

    assert strong["scores"]["investment_score"] > weak["scores"]["investment_score"], (
        strong["scores"],
        weak["scores"],
    )
    assert weak["scores"]["risk_score"] >= strong["scores"]["risk_score"], (
        strong["scores"],
        weak["scores"],
    )
    _assert_evidence_integrity(strong)
    _assert_evidence_integrity(weak)
    summary = strong["executive_summary"]
    assert summary["opportunity_drivers"] or summary["key_risks"]

    # 六维角色必须齐、方向必须合法，并且写进第 7 维（页面直接可见）
    roles = strong["research_roles"]["roles"]
    assert len(roles) == 6
    assert {role["role"] for role in roles} == {
        "fundamentals",
        "valuation",
        "trend",
        "volume",
        "events",
        "volatility",
    }
    for role in roles:
        assert role["stance"] in {"BULLISH", "NEUTRAL", "BEARISH"}
        assert role["confidence"] in {"HIGH", "MEDIUM", "LOW"}
        assert role["label_zh"]
    jury_dim = next(d for d in strong["ten_dimensions"] if d["index"] == 7)
    assert "六维角色" in jury_dim["content"]
    assert strong["signal_consistency"]["status"] in {
        "NO_FORMAL_SIGNAL",
        "ALIGNED",
        "CONFLICT",
        "RESEARCH_NEUTRAL",
        "UNKNOWN_DIRECTION",
        "LEDGER_UNAVAILABLE",
    }


def test_research_eval_partial_fundamentals_are_declared_not_zeroed(
    client, provider_harness, e2e_helpers
):
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()
    payload = client.get("/api/research/PARTIAL").json()
    assert len(payload["unavailable_metrics"]) >= 3, payload["unavailable_metrics"]
    text = json.dumps(payload["ten_dimensions"], ensure_ascii=False)
    assert "数据暂缺" in text, "缺失指标必须显式写'数据暂缺'，不能静默补 0"
    assert "毛利率 0.0%" not in text and "营收同比增速 +0.0%" not in text


_ISO_TS = __import__("re").compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)"
)


def _normalize_timestamps(payload: dict) -> str:
    """只抹掉时间戳，保留所有数值与文案；用于判断"同样的数据是否给同样的结论"。"""
    return _ISO_TS.sub("<ts>", json.dumps(payload, sort_keys=True, ensure_ascii=False))


def test_research_eval_is_reproducible(client, provider_harness, e2e_helpers):
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()
    first = client.get("/api/research/STRONG?refresh=true").json()
    second = client.get("/api/research/STRONG?refresh=true").json()
    assert _normalize_timestamps(first) == _normalize_timestamps(second), (
        "同样的行情与财报必须给出同样的研究结论（时间戳除外）"
    )


def test_research_eval_has_no_secret_or_local_path_leak(client, provider_harness, e2e_helpers):
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()
    text = client.get("/api/research/STRONG").text
    assert "sk-" not in text
    assert "/Users/" not in text
    assert "BEGIN PRIVATE KEY" not in text


def test_research_eval_signal_consistency_wiring_matches_the_stance(
    client, provider_harness, e2e_helpers, monkeypatch
):
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()

    def fake_latest(canonical: str):
        return (
            {
                "id": 9001,
                "signal_uid": "sig_eval_9001",
                "strategy_name_zh": "评测用策略",
                "classification": "FORMAL",
                "action": "ENTRY",
                "bar_date": "2026-12-08",
                "timeframe": "1d",
            },
            None,
        )

    monkeypatch.setattr(research_service, "_latest_formal_signal", fake_latest)
    payload = client.get("/api/research/STRONG?refresh=true").json()
    consistency = payload["signal_consistency"]
    stance = consistency["research_stance"]
    if stance == "BULLISH":
        assert consistency["status"] == "ALIGNED"
    elif stance == "BEARISH":
        assert consistency["status"] == "CONFLICT"
    else:
        assert consistency["status"] == "RESEARCH_NEUTRAL"
    assert consistency["formal"] is True
    assert consistency["formal_signal"]["is_formal"] is True
    matrix_dim = next(d for d in payload["ten_dimensions"] if d["index"] == 9)
    assert "策略账本对照" in matrix_dim["content"]


def test_research_brief_cache_reuses_the_same_conclusion(client, provider_harness, e2e_helpers):
    """同一标的 + 同一 as_of 在 TTL 内必须复用同一份结论；强制刷新才重算。"""
    _register_eval_symbols(provider_harness, e2e_helpers)
    e2e_helpers.clear_runtime_caches()
    research_service.clear_research_cache()

    first = client.get("/api/research/STRONG").json()
    assert first["cache"]["hit"] is False
    second = client.get("/api/research/STRONG").json()
    assert second["cache"]["hit"] is True
    # 命中时 stored_at 必须是原始写入时间，不能取当前时间（否则缓存块自己说谎）
    assert second["cache"]["stored_at"] == first["cache"]["stored_at"]
    assert {k: v for k, v in second.items() if k != "cache"} == {
        k: v for k, v in first.items() if k != "cache"
    }, "缓存命中必须与上次结论逐字段一致（时间戳也不应变化）"

    forced = client.get("/api/research/STRONG?refresh=true").json()
    assert forced["cache"]["hit"] is False
    # 强制刷新后结论仍应一致（同数据），但 cache 元数据重新计时
    assert _normalize_timestamps(
        {k: v for k, v in forced.items() if k != "cache"}
    ) == _normalize_timestamps({k: v for k, v in first.items() if k != "cache"})


def test_pit_requests_bypass_the_cache(monkeypatch):
    """历史切点必须每次重算：PIT 的正确性优先于速度。"""
    calls = {"n": 0}

    def fake_build(raw_symbol, force_refresh=False, as_of_utc=None):
        calls["n"] += 1
        return {"symbol": raw_symbol, "generated_at": "2026-01-01T00:00:00+00:00"}

    monkeypatch.setattr(research_service, "_build_research_brief", fake_build)
    research_service.clear_research_cache()

    first = research_service.generate_research_brief("NVDA", as_of_utc="2026-05-01T00:00:00Z")
    second = research_service.generate_research_brief("NVDA", as_of_utc="2026-05-01T00:00:00Z")
    assert calls["n"] == 2
    assert first["cache"]["hit"] is False and second["cache"]["hit"] is False
    assert second["cache"]["ttl_seconds"] == 0.0

    live_first = research_service.generate_research_brief("NVDA")
    live_second = research_service.generate_research_brief("NVDA")
    assert calls["n"] == 3
    assert live_first["cache"]["hit"] is False and live_second["cache"]["hit"] is True
