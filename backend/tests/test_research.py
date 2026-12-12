"""Unit tests for Evidence-Chain AI Research service and GET /api/research/{symbol}."""

import json
import httpx
from fastapi.testclient import TestClient

from config import mask_secret
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from main import app
from research.service import sanitize_llm_error

client = TestClient(app)


def _mock_bars(count: int = 80, start: float = 100.0):
    bars = []
    for i in range(count):
        c = round(start + i * 0.4, 2)
        bars.append(
            {
                "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                "open": round(c - 0.3, 2),
                "high": round(c + 0.8, 2),
                "low": round(c - 0.8, 2),
                "close": c,
                "volume": 2_000_000.0,
            }
        )
    return bars


def _patch_mock_market(monkeypatch):
    bars = _mock_bars(90, 120.0)
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": f"{sym} Corp",
            "currency": "USD",
            "market": "us_equity",
            "market_timezone": "America/New_York",
            "price": bars[-1]["close"],
            "change": 1.2,
            "change_percent": 0.9,
            "pe_ratio": 28.0,
            "pb_ratio": 6.5,
            "market_cap": 500e9,
            "source": "mock_provider",
            "quality_status": QualityStatus.REALTIME,
            "updated_at": "2026-11-24T12:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_bars_with_provenance",
        lambda sym, period="2y", interval="1d", force_refresh=False: (
            bars,
            {
                "source": "mock_bars",
                "quality_status": QualityStatus.EOD,
                "fetched_at": "2026-11-24T12:00:00+00:00",
            },
        ),
    )
    monkeypatch.setattr(
        gateway,
        "get_fundamentals",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "currency": "USD",
            "sector": "Technology",
            "industry": "Semiconductors",
            "market_cap": 500e9,
            "pe_ttm": 28.0,
            "forward_pe": 22.0,
            "pb": 6.5,
            "peg_ratio": 1.1,
            "roe": 0.42,
            "gross_margin": 0.68,
            "operating_margin": 0.40,
            "revenue_growth_yoy": 0.32,
            "earnings_growth_yoy": 0.45,
            "debt_to_equity": 35.0,
            "current_ratio": 2.4,
            "fcf_to_revenue": 0.30,
            "beta": 1.25,
            "next_earnings_days": 20,
            "provenance": {
                "source": "mock_yfinance",
                "quality_status": QualityStatus.REALTIME,
                "fetched_at": "2026-11-24T12:00:00+00:00",
            },
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_market_overview",
        lambda: {
            "indices": {"^VIX": {"symbol": "^VIX", "price": 17.5, "quality_status": QualityStatus.REALTIME}},
            "market_regime": "NORMAL",
            "vix_level": 17.5,
            "vix_available": True,
        },
    )


def test_mask_secret_and_sanitize_error():
    secret = "sk-super-secret-live-key-9999"
    masked = mask_secret(secret)
    assert secret not in masked
    assert "***" in masked
    assert mask_secret("short") == "***"
    assert mask_secret("") == ""

    cleaned = sanitize_llm_error(f"Auth failed with Bearer {secret} and {secret}", secret)
    assert secret not in cleaned
    assert "[REDACTED]" in cleaned


def test_research_deterministic_without_api_key(monkeypatch):
    _patch_mock_market(monkeypatch)
    for env_key in ("LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(env_key, raising=False)
    from config import settings
    for attr in ("LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setattr(settings, attr, "")

    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    data = res.json()
    assert data["canonical_symbol"] == "NVDA"
    assert data["llm_configured"] is False
    assert data["generation_mode"] == "deterministic_evidence_brief"
    assert data["llm_status"] == "not_configured"
    assert data["ai_interpretation"] is None
    assert len(data["evidences"]) >= 4
    assert len(data["ten_dimensions"]) == 10
    assert all(d["type"] == "fact" for d in data["facts"])
    assert all(d["type"] == "inference" for d in data["inferences"])
    refs = {e["id"] for e in data["evidences"]}
    from research.service import checked_evidence_refs

    assert len(data["falsification_conditions"]) == 3
    assert all(checked_evidence_refs(c, refs) for c in data["falsification_conditions"])


def test_research_llm_error_sanitizes_secret_and_falls_back(monkeypatch):
    _patch_mock_market(monkeypatch)
    secret = "sk-unit-test-secret-key-88888"
    monkeypatch.setenv("LLM_API_KEY", secret)
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "deepseek")

    def boom(*args, **kwargs):
        raise httpx.ConnectError(f"upstream rejected Bearer {secret}")

    monkeypatch.setattr(httpx, "post", boom)

    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    data = res.json()
    raw_json = json.dumps(data, ensure_ascii=False)
    assert secret not in raw_json
    assert data["llm_configured"] is True
    assert data["generation_mode"] == "deterministic_evidence_brief"
    assert data["llm_status"] == "error_fallback"
    assert data["ai_interpretation"] is None
    assert isinstance(data["llm_error"], str) and data["llm_error"]


def test_research_invalid_symbol_and_unavailable_quote(monkeypatch):
    bad = client.get("/api/research/$$BAD$$")
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "INVALID_SYMBOL"

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "price": 0.0,
            "quality_status": QualityStatus.UNAVAILABLE,
        },
    )
    unavail = client.get("/api/research/NVDA")
    assert unavail.status_code == 422
    assert unavail.json()["detail"]["code"] == "NO_PRICE_DATA"


def test_summary_requires_real_evidence_ids(monkeypatch):
    from research.service import _call_llm_synthesis

    evidence = [{"id": "E1", "fact": "收盘价", "category": "行情", "source": "test", "as_of": "2025-01-01"}]
    for content, expected in [("无引用", None), ("引用了不存在的编号[E1][E99]", None), ("价格[E1][E1]", ["E1"])]:
        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        ))
        result, status, _ = _call_llm_synthesis({"api_key": "test"}, "NVDA", evidence)
        assert (result["evidence_refs"] if result else None) == expected
        assert status == ("ok" if expected else "error_fallback")


def test_counterarguments_use_only_matching_observations(monkeypatch):
    from trading import ai_veto

    brief = {
        "symbol": "SPY", "canonical_symbol": "SPY", "market": "us_equity", "name": "SPY",
        "evidences": [{"id": "E3", "observations": {"pe_ttm": 43.0}}, {"id": "E1"}],
        "falsification_conditions": ["价格条件 [E1]"], "unavailable_metrics": ["cash"],
    }
    monkeypatch.setattr(ai_veto, "generate_research_brief", lambda *a, **kw: brief)
    monkeypatch.setattr(ai_veto, "evaluate_trade_veto", lambda **kw: {"decision": "ALLOW"})
    monkeypatch.setattr(ai_veto, "resolve_llm_config", lambda: {})
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym: {"pe_ttm": 43.0, "debt_to_equity": 160})
    result = ai_veto.run_thesis_stress_test("SPY")
    challenges = {item["category"]: item for item in result["devils_advocate"]}
    assert challenges["估值压缩"]["evidence_refs"] == ["E3"]
    assert challenges["逻辑证伪红线"]["evidence_refs"] == ["E1"]
    assert challenges["资产负债杠杆"]["evidence_note"]
    assert challenges["数据覆盖盲区"]["evidence_note"]
    assert all(s["evidence_note"] for s in result["pre_mortem_scenarios"])
    brief["evidences"][0]["observations"]["pe_ttm"] = 42.0
    assert not ai_veto.run_thesis_stress_test("SPY")["devils_advocate"][0]["evidence_refs"]
