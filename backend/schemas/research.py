"""Authoritative OpenAPI response schemas for /api/research/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class ResearchBriefResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    asset_class: Optional[str] = None
    currency: Optional[str] = None
    financial_currency: Optional[str] = None
    market_timezone: Optional[str] = None
    generated_at: str
    generation_mode: str
    llm_configured: Optional[bool] = None
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    llm_status: Optional[str] = None
    llm_error: Optional[str] = None
    facts: List[Dict[str, Any]] = []
    inferences: List[Dict[str, Any]] = []
    falsification_conditions: List[Any] = []
    evidences: List[Dict[str, Any]] = []
    metric_traces: Optional[Dict[str, Any]] = None
    periods: Optional[Dict[str, Any]] = None
    valuation_percentiles: Optional[Dict[str, Any]] = None
    peer_context: Optional[str] = None
    bear_case: List[Dict[str, Any]] = []
    #: 研究立场与策略账本的一致性（五态 + 正式/观察区分 + 人话解释）。
    signal_consistency: Optional[Dict[str, Any]] = None
    #: 六维研究角色（独立判断 + 冲突清单）。
    research_roles: Optional[Dict[str, Any]] = None
    #: 进程内研究缓存状态（hit / ttl_seconds / stored_at）。
    cache: Optional[Dict[str, Any]] = None
    ten_dimensions: Optional[List[Dict[str, Any]]] = None
    ai_interpretation: Optional[Dict[str, Any]] = None


class ThesisStressTestResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    generated_at: str
    vulnerability_score: float
    verdict: str
    verdict_label: Optional[str] = None
    bull_case: Any = None
    devils_advocate: Any = None
    pre_mortem_scenarios: List[Dict[str, Any]] = []
    veto_snapshot: Optional[Dict[str, Any]] = None
    ai_adversarial_debate: Optional[Dict[str, Any]] = None
    llm_status: Optional[str] = None
    llm_error: Optional[str] = None
