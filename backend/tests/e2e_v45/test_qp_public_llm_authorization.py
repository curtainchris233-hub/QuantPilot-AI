"""Authorization boundaries for public routes that can request external LLM synthesis."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

import httpx

from engine import ai_strategy_copilot


def _configure_llm(
    v45_helpers: Any,
    monkeypatch: Any,
    provider_harness: Any,
    *,
    response_text: str,
) -> None:
    v45_helpers.configure_llm_env(
        monkeypatch,
        api_key="{{SECRET_public_llm_gate}}",
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
    )
    provider_harness.llm_mode = "ok"
    provider_harness.llm_response_text = response_text


def _forbid_httpx_post(monkeypatch: Any) -> List[Dict[str, Any]]:
    calls: List[Dict[str, Any]] = []

    def forbidden_post(*args: Any, **kwargs: Any) -> None:
        calls.append({"args": args, "kwargs": kwargs})
        raise AssertionError("anonymous request attempted an external LLM call")

    monkeypatch.setattr(httpx, "post", forbidden_post)
    return calls


def _public_event_payload(title: str) -> Dict[str, Any]:
    return {
        "title": title,
        "summary": "公开访客提交的确定性事件分析请求。",
        "source": "公开测试来源",
        "category": "行业催化",
        "symbols": ["NVDA"],
        "refresh": True,
    }


def test_public_research_refresh_never_calls_external_llm(
    cloud_public_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text="匿名响应不得出现 [E1]。",
    )
    http_calls = _forbid_httpx_post(monkeypatch)

    response = cloud_public_client.get("/api/research/NVDA?refresh=true")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generation_mode"] == "deterministic_evidence_brief"
    assert body["llm_status"] == "authentication_required"
    assert body["llm_configured"] is False
    assert body["ai_interpretation"] is None
    assert body["ten_dimensions"] and body["falsification_conditions"]
    assert http_calls == []


def test_authenticated_admin_research_keeps_llm_synthesis(
    cloud_admin_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text="管理员视图：基于 [E1] 与 [E2] 的确定性证据进行解读。",
    )
    provider_harness.reset_call_log()

    response = cloud_admin_client.get("/api/research/NVDA?refresh=true")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generation_mode"] == "llm_synthesized"
    assert body["llm_status"] == "ok"
    assert body["ai_interpretation"]["content"]
    assert len(provider_harness.llm_calls) == 1


def test_public_event_analysis_never_calls_external_llm(
    cloud_public_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text="匿名响应不得出现 [E1]。",
    )
    http_calls = _forbid_httpx_post(monkeypatch)
    title = f"公开事件 LLM 门禁 {uuid.uuid4().hex}"

    response = cloud_public_client.post(
        "/api/intelligence/analyze-event",
        json=_public_event_payload(title),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["event_fact"]["title"] == title
    assert body["generation_mode"] == "deterministic_event_brief"
    assert body["llm_status"] == "authentication_required"
    assert body["llm_configured"] is False
    assert body["ai_interpretation"] is None
    assert body["deterministic_analysis"]["event_category"] == "行业催化"
    assert http_calls == []


def test_authenticated_admin_event_analysis_keeps_llm_synthesis(
    cloud_admin_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text="管理员事件视图：依据 [E1] 分析传导路径。",
    )
    provider_harness.reset_call_log()
    title = f"管理员事件 LLM 授权 {uuid.uuid4().hex}"

    response = cloud_admin_client.post(
        "/api/intelligence/analyze-event",
        json=_public_event_payload(title),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["event_fact"]["title"] == title
    assert body["generation_mode"] == "llm_synthesized"
    assert body["llm_status"] == "ok"
    assert body["ai_interpretation"]["content"]
    assert len(provider_harness.llm_calls) == 1


def test_public_copilot_use_llm_is_downgraded_without_code_or_http_fallback(
    cloud_public_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text=json.dumps({"name_zh": "不应使用的匿名策略"}),
    )
    http_calls = _forbid_httpx_post(monkeypatch)
    refine_calls: List[Dict[str, Any]] = []

    def forbidden_refine(*args: Any, **kwargs: Any) -> None:
        refine_calls.append({"args": args, "kwargs": kwargs})
        raise AssertionError("anonymous request attempted Copilot LLM refinement")

    monkeypatch.setattr(ai_strategy_copilot, "_try_llm_refine_dsl", forbidden_refine)

    response = cloud_public_client.post(
        "/api/engine/copilot/synthesize",
        json={
            "prompt": "美股核心龙头站稳五十日均线，每周选五只低波强势股。",
            "use_llm": True,
            "verify_now": False,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["synthesis_mode"] == "DETERMINISTIC_QUANT_ENGINE_AUTH_REQUIRED"
    assert body["dsl"]
    assert body["backtest"] is None
    assert http_calls == []
    assert refine_calls == []


def test_authenticated_admin_copilot_keeps_ast_verified_llm_path(
    cloud_admin_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    llm_dsl = {
        "name_zh": "管理员 LLM 趋势策略",
        "summary_plain_zh": "管理员授权后由测试替身生成，并通过 AST 校验。",
        "filter": "close > sma_50 and rsi_14 >= 32 and rsi_14 <= 66",
        "order_by": "0.45 * rank(ret_60d) + 0.30 * rank(cmf_20) - 0.25 * rank(volatility_20d)",
        "top_n": 5,
        "rebalance": "weekly",
        "weight_scheme": "inverse_vol",
    }
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text=json.dumps(llm_dsl, ensure_ascii=False),
    )
    provider_harness.reset_call_log()

    response = cloud_admin_client.post(
        "/api/engine/copilot/synthesize",
        json={
            "prompt": "美股核心龙头站稳五十日均线，每周选五只低波强势股。",
            "use_llm": True,
            "verify_now": False,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["synthesis_mode"] == "LLM_AST_VERIFIED"
    assert body["name_zh"] == llm_dsl["name_zh"]
    assert len(provider_harness.llm_calls) == 1


def test_event_cache_isolates_public_deterministic_from_admin_llm_result(
    cloud_admin_client: Any,
    cloud_public_client: Any,
    monkeypatch: Any,
    provider_harness: Any,
    v45_helpers: Any,
) -> None:
    _configure_llm(
        v45_helpers,
        monkeypatch,
        provider_harness,
        response_text="管理员缓存：依据 [E1] 的授权解读。",
    )
    title = f"权限隔离缓存事件 {uuid.uuid4().hex}"
    admin_response = cloud_admin_client.post(
        "/api/intelligence/analyze-event",
        json=_public_event_payload(title),
    )
    assert admin_response.status_code == 200, admin_response.text
    assert admin_response.json()["generation_mode"] == "llm_synthesized"

    provider_harness.reset_call_log()
    public_response = cloud_public_client.post(
        "/api/intelligence/analyze-event",
        json={**_public_event_payload(title), "refresh": False},
    )

    assert public_response.status_code == 200, public_response.text
    public_body = public_response.json()
    assert public_body["cache_hit"] is False
    assert public_body["generation_mode"] == "deterministic_event_brief"
    assert public_body["llm_status"] == "authentication_required"
    assert public_body["ai_interpretation"] is None
    assert provider_harness.llm_calls == []

    warm_response = cloud_public_client.post(
        "/api/intelligence/analyze-event",
        json={**_public_event_payload(title), "refresh": False},
    )
    assert warm_response.status_code == 200, warm_response.text
    assert warm_response.json()["cache_hit"] is True
    assert warm_response.json()["ai_interpretation"] is None
    assert provider_harness.llm_calls == []
