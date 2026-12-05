"""FastAPI router for QuantPilot AI v5.0 Unified Strategy & Signal Engine (`/api/engine/*`).

Exposes:
- Curated Strategy V2, Strategy DSL, and Indicator V2 Library
- User Strategy/Indicator Source CRUD & Credential-Free Sandbox Compilation
- Cross-Sectional Strategy DSL Evaluation over the Active Watchlist / Groups
- Indicator V2 Live Chart Preview
- 36-Pattern K-Line & Structure Scanner
- "Define Once, Consume Three Ways" Signal Hub (Catalog, Active Config Save/Reset,
  Multi-Group Scan, Historical Win-Rate Backtest, Walk-Forward IS/OOS Parameter Optimizer)
- Signal-Only Indicator/Pattern Alert Subscriptions (CRUD, Pause/Resume, Immediate Test)
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import pandas as pd
from fastapi import APIRouter, Body, HTTPException, Query, Request
from sqlalchemy import func, or_

import database
from data_gateway.gateway import gateway
from engine.dsl_compiler import DslSyntaxError, compile_strategy_dsl, get_dsl_reference_spec
from engine.indicators_builtin import extract_snapshot_features
from engine.param_parser import compute_code_hash, parse_param_headers
from engine.sandbox_runner import SandboxValidationError, inspect_strategy_v2, run_indicator_v2, validate_v2_source_ast
from engine.signals.alert_subscriptions import (
    create_subscription,
    delete_subscription,
    evaluate_subscription_now,
    list_subscriptions,
    update_subscription,
)
from engine.signals.pattern_matrix import (
    PATTERN_META_BY_KEY,
    compute_pattern_matrix,
    evaluate_pattern_combo,
    get_pattern_catalog,
)
from engine.signals.signal_backtester import _bars_to_df, backtest_signal_on_bars_map
from engine.signals.signal_optimizer import optimize_signal_on_bars_map
from engine.signals.signal_registry import (
    SIGNAL_CATALOG,
    evaluate_signal_series,
    get_effective_signal_config,
    list_signal_catalog_with_effective_configs,
    reset_signal_config,
    save_effective_signal_config,
)
from engine.deployments.deployment_runner import (
    create_deployment,
    get_virtual_account_detail,
    list_deployments,
    list_formal_signals_ledger,
    replay_deployment_parity,
    step_deployment,
    update_deployment,
)
from engine.deployments.ownership_and_audit import build_deviation_and_ownership_audit
from engine.factors import (
    delete_saved_factor_study,
    execute_factor_study_request,
    get_factor_catalog_payload,
    list_research_trials,
    list_saved_factor_studies,
)
from engine.portfolio_backtester import PreparedPortfolioData, prepare_portfolio_data
from engine.portfolio_runner import (
    StrategyAccessError,
    execute_evolution_request,
    execute_portfolio_backtest_request,
    resolve_strategy_input,
)
from backtest.runtime_health import BacktestRuntimeError
from engine.portfolio_validator import validate_orthogonal_strategy_matrix
from engine.risk_overlay import overlay_extra_symbols, parse_risk_overlay_config
from engine.ai_strategy_copilot import (
    deploy_copilot_draft_to_shadow,
    list_copilot_presets,
    synthesize_strategy_from_prompt,
)
from engine.autopilot import (
    DEFAULT_SHADOW_FLEET,
    _spec_source_and_params,
    ensure_default_shadow_fleet,
    get_shadow_autopilot_status,
    list_orthogonal_strategy_templates,
    load_shadow_fleet_benchmarks,
    run_shadow_autopilot_cycle,
    trigger_test_opportunity_email,
)
from engine.autonomous_hub import (
    build_public_shadow_daily_brief,
    build_public_shadow_monitor_feed,
    run_autopilot_cron_tick,
)
from engine.email_vault import (
    get_resend_vault_public_status,
    save_resend_vault_config,
)
from engine.shadow_arena import (
    auto_prune_weak_shadow_deployments,
    build_shadow_arena_report,
    list_arena_audit_events,
    run_arena_governance_cycle,
    send_arena_alpha_digest_email,
)
from engine.quant_analysis import (
    analyze_symbol_quant,
    launch_quant_strategy_to_shadow,
    scan_quant_analysis_radar,
)
from engine.universe_resolver import (
    is_public_universe_ref,
    list_all_universe_options,
    resolve_universe,
)
from library.catalog import get_library_item, list_library_items
from models.engine_models import (
    EngineStrategySource,
    EngineStrategyVersion,
    STRATEGY_VISIBILITY_PRIVATE,
    STRATEGY_VISIBILITY_PUBLIC,
    STRATEGY_VISIBILITY_VALUES,
)
from schemas.engine import (
    EngineArenaAuditLogResponse,
    EngineArenaGovernanceResponse,
    EngineAutopilotCronTickResponse,
    EngineAutopilotDigestEmailResponse,
    EngineAutopilotRunResponse,
    EngineAutopilotStatusResponse,
    EngineAutopilotTestEmailResponse,
    EngineCompileResponse,
    EngineCopilotDeployShadowResponse,
    EngineCopilotPresetsResponse,
    EngineCopilotSynthesizeResponse,
    EngineDeleteResponse,
    EngineDeploymentItemResponse,
    EngineDeploymentListResponse,
    EngineDeploymentStepResponse,
    EngineDeviationOwnershipAuditResponse,
    EngineDslEvaluateResponse,
    EngineDslSpecResponse,
    EngineEvolutionRunResponse,
    EngineFactorCatalogResponse,
    EngineFactorEvaluateResponse,
    EngineFactorStudyListResponse,
    EngineFormalSignalsListResponse,
    EngineIndicatorPreviewResponse,
    EngineLibraryItemResponse,
    EngineLibraryResponse,
    EngineOrthogonalTemplatesResponse,
    EnginePatternCatalogResponse,
    EnginePatternScanResponse,
    EnginePortfolioBacktestResponse,
    EngineQuantAnalysisRadarResponse,
    EngineQuantLaunchShadowResponse,
    EngineQuantSymbolAnalysisResponse,
    EngineReplayParityResponse,
    EngineResendVaultStatusResponse,
    EngineResearchTrialsListResponse,
    EngineShadowArenaPruneResponse,
    EngineShadowArenaResponse,
    EngineShadowDailyBriefResponse,
    EngineShadowMonitorFeedResponse,
    EngineSignalBacktestResponse,
    EngineSignalCatalogResponse,
    EngineSignalConfigResponse,
    EngineSignalOptimizeResponse,
    EngineSignalScanResponse,
    EngineSourceItem,
    EngineSourceListResponse,
    EngineStrategyVersionItem,
    EngineStrategyVersionListResponse,
    EngineSubscriptionItemResponse,
    EngineSubscriptionsListResponse,
    EngineSubscriptionTestResponse,
    EngineUniversesResponse,
    EngineValidateMatrixResponse,
    EngineVirtualAccountResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/engine", tags=["Unified Strategy & Signal Engine v5"])


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _normalize_engine_visibility(value: Any, *, default: str = STRATEGY_VISIBILITY_PRIVATE) -> str:
    normalized = str(value or default).strip().upper()
    if normalized not in STRATEGY_VISIBILITY_VALUES:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_VISIBILITY",
                "message": "visibility 仅支持 PRIVATE 或 PUBLIC。",
            },
        )
    return normalized


def _public_universe_sql_filter(column):
    normalized = func.lower(func.trim(column))
    return or_(
        normalized.like("pool:%"),
        normalized.like("theme:%"),
    )


def _require_public_universe_ref(visibility: str, universe_ref: Any) -> None:
    if visibility == STRATEGY_VISIBILITY_PUBLIC and not is_public_universe_ref(
        str(universe_ref or "")
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "PUBLIC_UNIVERSE_REQUIRED",
                "message": "公开策略、版本和部署只能使用公共标的池（pool: 或 theme:），不能绑定自选、分组或自定义标的。",
            },
        )


def _serialize_source(row: EngineStrategySource, *, public_view: bool = False) -> Dict[str, Any]:
    payload = {
        "id": row.id,
        "visibility": str(getattr(row, "visibility", None) or STRATEGY_VISIBILITY_PRIVATE),
        "name_zh": row.name_zh,
        "kind": row.kind,
        "category": row.category,
        "summary_plain_zh": row.summary_plain_zh,
        "template_id": row.template_id,
        "universe_ref": row.universe_ref,
        "benchmark_symbol": row.benchmark_symbol,
        "source_code": "" if public_view else row.source_code,
        "code_hash": row.code_hash,
        "params": {} if public_view else _parse_json(row.params_json, {}),
        "manifest": None if public_view else _parse_json(row.manifest_json, None),
        "lifecycle_status": row.lifecycle_status,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }
    return payload


def _fetch_bars_parallel(
    symbols: Sequence[str],
    *,
    period: str = "1y",
    interval: str = "1d",
    max_workers: int = 8,
) -> Dict[str, List[Dict[str, Any]]]:
    iv = "60m" if str(interval).lower() == "1h" else str(interval or "1d").lower()
    out: Dict[str, List[Dict[str, Any]]] = {}

    def _one(sym: str) -> tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(sym, period=period, interval=iv) or []
            return sym, bars
        except Exception as exc:
            logger.debug("Engine bar fetch skipped for %s: %s", sym, exc)
            return sym, []

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(symbols)))) as pool:
        futs = [pool.submit(_one, s) for s in symbols]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out


# =============================================================================
# 1. Curated Library & Universes
# =============================================================================


@router.get("/library", response_model=EngineLibraryResponse, response_model_exclude_unset=True)
def get_engine_library(kind: str = Query(default="all")):
    """List curated file-based Strategy V2, Strategy DSL, and Indicator V2 templates."""
    return list_library_items(kind)


@router.get("/library/{kind}/{template_id}", response_model=EngineLibraryItemResponse, response_model_exclude_unset=True)
def get_engine_library_item(kind: str, template_id: str):
    item = get_library_item(kind, template_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "TEMPLATE_NOT_FOUND", "message": "未找到对应的策略或指标模板。"})
    return item


@router.get("/universes", response_model=EngineUniversesResponse, response_model_exclude_unset=True)
def get_engine_universes(request: Request):
    """Return only the caller's authorized watchlist and group universe."""
    return list_all_universe_options(
        public_only=not getattr(request.state, "can_access_private_data", False)
    )


# =============================================================================
# 2. User Strategy & Indicator Sources CRUD + Sandbox Compilation
# =============================================================================


@router.get("/sources", response_model=EngineSourceListResponse, response_model_exclude_unset=True)
def list_engine_sources(
    request: Request,
    kind: Optional[str] = Query(default=None),
):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineStrategySource).filter_by(is_archived=False)
        public_view = not getattr(request.state, "can_access_private_data", False)
        if public_view:
            q = q.filter(EngineStrategySource.visibility == STRATEGY_VISIBILITY_PUBLIC)
            q = q.filter(_public_universe_sql_filter(EngineStrategySource.universe_ref))
        if kind:
            q = q.filter_by(kind=str(kind).strip())
        rows = q.order_by(EngineStrategySource.updated_at.desc(), EngineStrategySource.id.desc()).all()
        return {
            "count": len(rows),
            "items": [_serialize_source(r, public_view=public_view) for r in rows],
        }
    finally:
        db.close()


@router.post("/compile", response_model=EngineCompileResponse, response_model_exclude_unset=True)
def compile_engine_source(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Validate & compile Strategy DSL, Strategy V2, or Indicator V2 in the isolated sandbox."""
    _enforce_privileged_override_guard(request, dict(payload or {}))
    kind = str(payload.get("kind") or "strategy_v2").strip().lower()
    source_code = str(payload.get("source_code") or "")
    dsl_spec = payload.get("dsl_spec")

    if kind == "dsl_cross_section":
        try:
            prog = compile_strategy_dsl(dsl_spec if dsl_spec is not None else source_code)
            return {
                "valid": True,
                "kind": "dsl_cross_section",
                "code_hash": prog.code_hash,
                "manifest": prog.to_manifest().to_dict(),
                "params": [],
                "referenced_fields": list(prog.referenced_fields),
                "message_zh": f"DSL 编译通过：引用 {len(prog.referenced_fields)} 个字段，按 {prog.rebalance} 调仓取前 {prog.top_n} 只。",
            }
        except DslSyntaxError as exc:
            raise HTTPException(status_code=400, detail={"code": "DSL_INVALID", "message": str(exc)}) from exc

    if kind == "indicator_v2":
        try:
            validate_v2_source_ast(source_code)
            params = parse_param_headers(source_code)
            return {
                "valid": True,
                "kind": "indicator_v2",
                "code_hash": compute_code_hash(source_code),
                "manifest": {"kind": "indicator_v2", "params": [p.to_dict() for p in params]},
                "params": [p.to_dict() for p in params],
                "referenced_fields": [],
                "message_zh": f"Indicator V2 安全检查通过，识别到 {len(params)} 个可调参数。",
            }
        except SandboxValidationError as exc:
            raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc

    try:
        manifest = inspect_strategy_v2(source_code, param_overrides=payload.get("params"))
        return {
            "valid": True,
            "kind": manifest.kind,
            "code_hash": manifest.code_hash,
            "manifest": manifest.to_dict(),
            "params": [p.to_dict() for p in manifest.params],
            "referenced_fields": [],
            "message_zh": f"Strategy V2 沙箱检查通过（处理函数：{', '.join(manifest.handlers)}，参数：{len(manifest.params)} 个）。",
        }
    except SandboxValidationError as exc:
        raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc


@router.post("/sources", response_model=EngineSourceItem, response_model_exclude_unset=True)
def create_engine_source(payload: Dict[str, Any] = Body(default={})):
    """Save a new user Strategy DSL, Strategy V2, or Indicator V2 source (or clone a library template)."""
    database.ensure_engine_tables()
    template_id = str(payload.get("template_id") or "").strip() or None
    if template_id and template_id.startswith("system_seed_"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "RESERVED_TEMPLATE_NAMESPACE",
                "message": "该模板标识由系统影子种子保留，不能用于用户策略源码。",
            },
        )
    kind = str(payload.get("kind") or "strategy_v2").strip().lower()
    source_code = str(payload.get("source_code") or "")
    name_zh = str(payload.get("name_zh") or "").strip()
    summary_plain_zh = str(payload.get("summary_plain_zh") or "").strip()
    category = str(payload.get("category") or "custom").strip()
    universe_ref = str(payload.get("universe_ref") or "watchlist:all").strip()
    benchmark_symbol = str(payload.get("benchmark_symbol") or "QQQ").strip().upper()
    params = dict(payload.get("params") or {})
    visibility = _normalize_engine_visibility(payload.get("visibility"))

    if template_id and not source_code:
        tpl = get_library_item("indicator" if kind == "indicator_v2" else "strategy", template_id)
        if tpl is None:
            raise HTTPException(status_code=404, detail={"code": "TEMPLATE_NOT_FOUND", "message": "未找到目标模板。"})
        kind = tpl["kind"]
        source_code = tpl["source_code"]
        name_zh = name_zh or f"{tpl['name_zh']}（我的副本）"
        summary_plain_zh = summary_plain_zh or tpl["summary_plain_zh"]
        category = tpl["category"]
        if tpl.get("dsl_spec"):
            universe_ref = str(tpl["dsl_spec"].get("universe") or universe_ref)
            benchmark_symbol = str(tpl["dsl_spec"].get("benchmark_symbol") or benchmark_symbol)

    if kind == "dsl_cross_section":
        if payload.get("dsl_spec") and not source_code:
            source_code = json.dumps(payload["dsl_spec"], ensure_ascii=False, indent=2)
        try:
            prog = compile_strategy_dsl(source_code)
        except DslSyntaxError as exc:
            raise HTTPException(status_code=400, detail={"code": "DSL_INVALID", "message": str(exc)}) from exc
        code_hash = prog.code_hash
        manifest_dict = prog.to_manifest().to_dict()
        name_zh = name_zh or prog.name_zh
        summary_plain_zh = summary_plain_zh or prog.summary_plain_zh
        universe_ref = prog.universe_ref or universe_ref
        benchmark_symbol = prog.benchmark_symbol or benchmark_symbol
    elif kind == "indicator_v2":
        try:
            validate_v2_source_ast(source_code)
        except SandboxValidationError as exc:
            raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc
        code_hash = compute_code_hash(source_code)
        p_specs = parse_param_headers(source_code)
        manifest_dict = {"kind": "indicator_v2", "params": [p.to_dict() for p in p_specs]}
        name_zh = name_zh or "自定义指标"
    else:
        try:
            manifest = inspect_strategy_v2(source_code, param_overrides=params)
        except SandboxValidationError as exc:
            raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc
        code_hash = manifest.code_hash
        manifest_dict = manifest.to_dict()
        name_zh = name_zh or manifest.name_zh
        summary_plain_zh = summary_plain_zh or manifest.summary_plain_zh
        kind = "strategy_v2"

    _require_public_universe_ref(visibility, universe_ref)
    db = database.SessionLocal()
    try:
        row = EngineStrategySource(
            owner_id="owner",
            visibility=visibility,
            name_zh=name_zh[:120],
            kind=kind,
            category=category[:48],
            summary_plain_zh=summary_plain_zh,
            template_id=template_id,
            universe_ref=universe_ref[:160],
            benchmark_symbol=benchmark_symbol[:32],
            source_code=source_code,
            code_hash=code_hash,
            params_json=json.dumps(params, ensure_ascii=False),
            manifest_json=json.dumps(manifest_dict, ensure_ascii=False),
            lifecycle_status="DRAFT",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_source(row)
    finally:
        db.close()


@router.put("/sources/{source_id}", response_model=EngineSourceItem, response_model_exclude_unset=True)
def update_engine_source(source_id: int, payload: Dict[str, Any] = Body(default={})):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=int(source_id), is_archived=False).first()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "SOURCE_NOT_FOUND", "message": "未找到该策略源码记录。"})
        if "name_zh" in payload and str(payload["name_zh"]).strip():
            row.name_zh = str(payload["name_zh"]).strip()[:120]
        if "summary_plain_zh" in payload:
            row.summary_plain_zh = str(payload["summary_plain_zh"] or "").strip()
        if "visibility" in payload:
            row.visibility = _normalize_engine_visibility(payload.get("visibility"))
        if "universe_ref" in payload and str(payload["universe_ref"]).strip():
            row.universe_ref = str(payload["universe_ref"]).strip()[:160]
        if "params" in payload and isinstance(payload["params"], dict):
            row.params_json = json.dumps(payload["params"], ensure_ascii=False)
        if "source_code" in payload and str(payload["source_code"]).strip():
            new_code = str(payload["source_code"])
            if row.kind == "dsl_cross_section":
                try:
                    prog = compile_strategy_dsl(new_code)
                    row.code_hash = prog.code_hash
                    row.manifest_json = json.dumps(prog.to_manifest().to_dict(), ensure_ascii=False)
                except DslSyntaxError as exc:
                    raise HTTPException(status_code=400, detail={"code": "DSL_INVALID", "message": str(exc)}) from exc
            elif row.kind == "indicator_v2":
                try:
                    validate_v2_source_ast(new_code)
                    row.code_hash = compute_code_hash(new_code)
                    p_specs = parse_param_headers(new_code)
                    row.manifest_json = json.dumps({"kind": "indicator_v2", "params": [p.to_dict() for p in p_specs]}, ensure_ascii=False)
                except SandboxValidationError as exc:
                    raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc
            else:
                try:
                    manifest = inspect_strategy_v2(new_code, param_overrides=_parse_json(row.params_json, {}))
                    row.code_hash = manifest.code_hash
                    row.manifest_json = json.dumps(manifest.to_dict(), ensure_ascii=False)
                except SandboxValidationError as exc:
                    raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc
            row.source_code = new_code
        _require_public_universe_ref(row.visibility, row.universe_ref)
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        db.refresh(row)
        return _serialize_source(row)
    finally:
        db.close()


@router.delete("/sources/{source_id}", response_model=EngineDeleteResponse, response_model_exclude_unset=True)
def delete_engine_source(source_id: int):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=int(source_id)).first()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "SOURCE_NOT_FOUND", "message": "未找到该策略源码记录。"})
        row.is_archived = True
        db.commit()
        return {"deleted": True, "id": int(source_id)}
    finally:
        db.close()


# =============================================================================
# 3. Declarative Strategy DSL Cross-Sectional Evaluator & Indicator Preview
# =============================================================================


@router.get("/dsl/spec", response_model=EngineDslSpecResponse, response_model_exclude_unset=True)
def get_dsl_spec():
    """Return DSL field catalog, cross-sectional functions, and runnable examples."""
    return get_dsl_reference_spec()


@router.post("/dsl/evaluate", response_model=EngineDslEvaluateResponse, response_model_exclude_unset=True)
def evaluate_dsl_live(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Evaluate a declarative Strategy DSL (`filter` + `order_by` + `top_n`) over any Watchlist group."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    try:
        prog = compile_strategy_dsl(body)
    except DslSyntaxError as exc:
        raise HTTPException(status_code=400, detail={"code": "DSL_INVALID", "message": str(exc)}) from exc

    custom_symbols = body.get("custom_symbols") or body.get("symbols")
    max_symbols = max(5, min(int(body.get("max_symbols") or 40), 80))
    try:
        symbols, norm_ref, label_zh, name_map = resolve_universe(
            universe_ref=body.get("universe") or prog.universe_ref,
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) and custom_symbols else None,
            max_symbols=max_symbols,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "UNIVERSE_NOT_FOUND", "message": str(exc)}) from exc

    bars_map = _fetch_bars_parallel(symbols, period="1y", interval="1d")
    needs_fund = bool(set(prog.referenced_fields) & {"pe_ratio", "pb_ratio", "roe_ttm", "revenue_growth", "market_cap", "dividend_yield"})

    rows: List[Dict[str, Any]] = []
    for sym in symbols:
        bars = bars_map.get(sym)
        if not bars or len(bars) < 25:
            continue
        df = _bars_to_df(bars)
        if len(df) < 25:
            continue
        fund = None
        if needs_fund:
            try:
                fund = gateway.get_fundamentals(sym)
            except Exception:
                fund = None
        feats = extract_snapshot_features(df, fund)
        if not feats:
            continue
        rows.append({"symbol": sym, "name": name_map.get(sym, sym), **feats})

    panel_df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["symbol"])
    res = prog.evaluate_cross_section(panel_df)
    return {
        "name_zh": prog.name_zh,
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        "filter": prog.filter_expr,
        "order_by": prog.order_by_expr,
        "top_n": prog.top_n,
        "rebalance": prog.rebalance,
        "weight_scheme": prog.weight_scheme,
        **res,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/indicators/preview", response_model=EngineIndicatorPreviewResponse, response_model_exclude_unset=True)
def preview_indicator_v2(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Execute a curated or custom Indicator V2 script on a symbol's real OHLCV history (or active chart window)."""
    body = dict(payload or {})
    override_fields = _enforce_privileged_override_guard(request, body)
    symbol = str(body.get("symbol") or "NVDA").strip().upper()
    period = str(body.get("period") or "1y").strip()
    interval = str(body.get("interval") or "1d").strip().lower()
    template_id = str(body.get("template_id") or "").strip()
    source_code = str(body.get("source_code") or "")
    params = body.get("params") if isinstance(body.get("params"), dict) else None

    if template_id and not source_code:
        tpl = get_library_item("indicator", template_id)
        if tpl is None:
            raise HTTPException(status_code=404, detail={"code": "INDICATOR_NOT_FOUND", "message": "未找到该指标模板。"})
        source_code = tpl["source_code"]

    caller_supplied_bars = "bars" in override_fields
    provided_bars = body.get("bars")
    if caller_supplied_bars:
        if not isinstance(provided_bars, list):
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_BARS", "message": "bars 必须是 K 线对象数组。"},
            )
        bars: List[Dict[str, Any]] = []
        for idx, b in enumerate(provided_bars[-5000:]):
            if not isinstance(b, dict) or b.get("close") is None:
                continue
            bars.append(
                {
                    "date": str(b.get("date") or b.get("label") or b.get("time") or idx),
                    "open": float(b["open"]),
                    "high": float(b["high"]),
                    "low": float(b["low"]),
                    "close": float(b["close"]),
                    "volume": float(b.get("volume") or 0.0),
                }
            )
    else:
        iv = "60m" if interval == "1h" else interval
        bars = gateway.get_bars(symbol, period=period, interval=iv) or []

    if len(bars) < 25:
        raise HTTPException(status_code=400, detail={"code": "INSUFFICIENT_BARS", "message": f"{symbol} 可用历史 K 线不足（{len(bars)} 根）。"})

    try:
        out = run_indicator_v2(source_code, bars, param_overrides=params)
    except SandboxValidationError as exc:
        raise HTTPException(status_code=400, detail={"code": "SANDBOX_INVALID", "message": str(exc)}) from exc

    response_payload = {
        "symbol": symbol,
        "interval": interval,
        **out,
    }
    if caller_supplied_bars:
        response_payload.update(
            {
                "execution_stage": "SIMULATED_INDICATOR_PREVIEW",
                "data_contract": {
                    "data_origin": "CALLER_SUPPLIED",
                    "historical_only": False,
                    "synthetic_results": True,
                    "simulation_only": True,
                    "bar_count": len(bars),
                },
                "disclosures_zh": [
                    "调用方自供 K 线仅用于模拟指标预览，不得作为真实历史行情或实盘依据。",
                ],
            }
        )
    return response_payload


# =============================================================================
# 4. 36-Pattern K-Line & Structure Radar
# =============================================================================


@router.get("/patterns", response_model=EnginePatternCatalogResponse, response_model_exclude_unset=True)
def get_patterns():
    """Return all 36 vectorized K-line & multi-bar structural patterns grouped cleanly in Chinese."""
    return get_pattern_catalog()


@router.post("/patterns/scan", response_model=EnginePatternScanResponse, response_model_exclude_unset=True)
def scan_patterns(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Scan any of the 19 Longbridge groups or custom symbols for selected K-line/structure patterns."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    raw_keys = body.get("pattern_keys") or []
    if isinstance(raw_keys, str):
        raw_keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    pattern_keys = [k for k in raw_keys if k in PATTERN_META_BY_KEY]
    if not pattern_keys:
        raise HTTPException(status_code=400, detail={"code": "NO_PATTERNS_SELECTED", "message": "请至少选择 1 个 K 线或结构形态。"})

    match_mode = str(body.get("match_mode") or "OR").strip().upper()
    if match_mode not in ("AND", "OR"):
        match_mode = "OR"
    max_symbols = max(5, min(int(body.get("max_symbols") or 40), 80))
    custom_symbols = body.get("custom_symbols") or body.get("symbols")
    try:
        symbols, norm_ref, label_zh, name_map = resolve_universe(
            universe_ref=body.get("universe_ref") or body.get("universe"),
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) and custom_symbols else None,
            max_symbols=max_symbols,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "UNIVERSE_NOT_FOUND", "message": str(exc)}) from exc

    bars_map = _fetch_bars_parallel(symbols, period="6mo", interval="1d")
    items: List[Dict[str, Any]] = []

    for sym in symbols:
        bars = bars_map.get(sym)
        if not bars or len(bars) < 35:
            continue
        df = _bars_to_df(bars)
        if len(df) < 35:
            continue
        mat = compute_pattern_matrix(df)
        last_row = mat.iloc[-1]
        matched_keys = [k for k in pattern_keys if bool(last_row.get(k, False))]
        is_hit = (len(matched_keys) == len(pattern_keys)) if match_mode == "AND" else (len(matched_keys) > 0)
        if not is_hit:
            continue

        c_now = float(df["close"].iloc[-1])
        c_prev = float(df["close"].iloc[-2])
        chg_pct = ((c_now / c_prev) - 1.0) * 100.0 if c_prev > 0 else 0.0
        vol_now = float(df["volume"].iloc[-1])
        vol_ma20 = float(df["volume"].tail(20).mean())
        vol_ratio = round(vol_now / vol_ma20, 2) if vol_ma20 > 0 else None
        all_active_today = [
            {"key": k, "label_zh": PATTERN_META_BY_KEY[k]["label_zh"], "bias": PATTERN_META_BY_KEY[k]["bias"]}
            for k in PATTERN_META_BY_KEY
            if bool(last_row.get(k, False))
        ]
        items.append(
            {
                "symbol": sym,
                "name": name_map.get(sym, sym),
                "bar_date": str(df["date"].iloc[-1])[:10],
                "close": round(c_now, 4),
                "change_pct": round(chg_pct, 2),
                "volume_ratio": vol_ratio,
                "matched_keys": matched_keys,
                "matched_labels_zh": [PATTERN_META_BY_KEY[k]["label_zh"] for k in matched_keys],
                "all_active_patterns": all_active_today[:8],
            }
        )

    items.sort(key=lambda x: (len(x["matched_keys"]), x.get("volume_ratio") or 0.0), reverse=True)
    return {
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        "pattern_keys": pattern_keys,
        "pattern_labels_zh": [PATTERN_META_BY_KEY[k]["label_zh"] for k in pattern_keys],
        "match_mode": match_mode,
        "symbols_scanned": len(bars_map),
        "matched_count": len(items),
        "items": items,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


# =============================================================================
# 5. "Define Once, Consume Three Ways" Signal Hub
# =============================================================================


@router.get("/signals/catalog", response_model=EngineSignalCatalogResponse, response_model_exclude_unset=True)
def get_engine_signals_catalog():
    """Return all built-in signals with their currently active persisted parameters & Chinese rules."""
    items = list_signal_catalog_with_effective_configs()
    return {"count": len(items), "signals": items}


@router.put("/signals/{signal_id}/config", response_model=EngineSignalConfigResponse, response_model_exclude_unset=True)
def update_engine_signal_config(signal_id: str, payload: Dict[str, Any] = Body(default={})):
    """Atomically save active signal thresholds (immediately consumed by Scan, Backtest & Optimizer)."""
    try:
        params = payload.get("params") if isinstance(payload.get("params"), dict) else payload
        return save_effective_signal_config(
            signal_id,
            params,
            source=str(payload.get("source") or "manual_override"),
            note_zh=payload.get("note_zh"),
            oos_win_rate_pct=payload.get("oos_win_rate_pct"),
            oos_profit_factor=payload.get("oos_profit_factor"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "SIGNAL_CONFIG_INVALID", "message": str(exc)}) from exc


@router.delete("/signals/{signal_id}/config", response_model=EngineSignalConfigResponse, response_model_exclude_unset=True)
def reset_engine_signal_config(signal_id: str):
    """Reset a signal's persisted thresholds back to code defaults."""
    try:
        return reset_signal_config(signal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail={"code": "SIGNAL_NOT_FOUND", "message": str(exc)}) from exc


@router.post("/signals/scan", response_model=EngineSignalScanResponse, response_model_exclude_unset=True)
def scan_engine_signals(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Scan any Watchlist group or custom symbols using the active effective parameters of selected signals."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    raw_ids = body.get("signal_ids")
    if isinstance(raw_ids, list) and raw_ids:
        signal_ids = [str(s).strip() for s in raw_ids if str(s).strip() in SIGNAL_CATALOG]
    elif body.get("signal_id") and str(body["signal_id"]).strip() in SIGNAL_CATALOG:
        signal_ids = [str(body["signal_id"]).strip()]
    else:
        signal_ids = list(SIGNAL_CATALOG.keys())

    if not signal_ids:
        raise HTTPException(status_code=400, detail={"code": "NO_VALID_SIGNALS", "message": "未提供合法的信号 ID。"})

    param_overrides = body.get("param_overrides") if isinstance(body.get("param_overrides"), dict) else None
    max_symbols = max(5, min(int(body.get("max_symbols") or 40), 80))
    custom_symbols = body.get("custom_symbols") or body.get("symbols")
    try:
        symbols, norm_ref, label_zh, name_map = resolve_universe(
            universe_ref=body.get("universe_ref") or body.get("universe"),
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) and custom_symbols else None,
            max_symbols=max_symbols,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "UNIVERSE_NOT_FOUND", "message": str(exc)}) from exc

    bars_map = _fetch_bars_parallel(symbols, period="1y", interval="1d")
    configs: Dict[str, Any] = {
        sid: get_effective_signal_config(sid, request_overrides=param_overrides if len(signal_ids) == 1 else None)
        for sid in signal_ids
    }
    hits: List[Dict[str, Any]] = []

    for sym in symbols:
        bars = bars_map.get(sym)
        if not bars or len(bars) < 40:
            continue
        df = _bars_to_df(bars)
        if len(df) < 40:
            continue
        c_now = float(df["close"].iloc[-1])
        c_prev = float(df["close"].iloc[-2])
        chg_pct = ((c_now / c_prev) - 1.0) * 100.0 if c_prev > 0 else 0.0
        low_now = float(df["low"].iloc[-1])
        bar_date = str(df["date"].iloc[-1])[:10]

        for sid in signal_ids:
            ov = param_overrides if len(signal_ids) == 1 else None
            mask, cfg = evaluate_signal_series(sid, df, param_overrides=ov)
            # Check latest closed bar OR lookback_bars window (default 1 = latest bar)
            lookback = max(1, min(int(body.get("recent_bars") or 1), 5))
            if bool(mask.tail(lookback).any()):
                last_true_pos = int(mask.tail(lookback)[mask.tail(lookback)].index[-1])
                trigger_date = str(df["date"].iloc[last_true_pos])[:10]
                hits.append(
                    {
                        "symbol": sym,
                        "name": name_map.get(sym, sym),
                        "signal_id": sid,
                        "signal_name_zh": cfg["name_zh"],
                        "direction": cfg["direction"],
                        "category_zh": cfg["category_zh"],
                        "trigger_date": trigger_date,
                        "latest_date": bar_date,
                        "price": round(c_now, 4),
                        "change_pct": round(chg_pct, 2),
                        "invalidation_ref_price": round(low_now * 0.98, 4),
                        "rule_plain_zh": cfg["rule_plain_zh"],
                        "invalidation_hint_zh": cfg["invalidation_template_zh"],
                        "config_source": cfg["config_source"],
                    }
                )

    hits.sort(key=lambda h: (0 if h["direction"] == "EXIT_RISK" else 1, h["trigger_date"], abs(h["change_pct"])), reverse=False)
    return {
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        "signal_ids": signal_ids,
        "symbols_scanned": len(bars_map),
        "hit_count": len(hits),
        "configs": configs,
        "hits": hits,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/signals/backtest", response_model=EngineSignalBacktestResponse, response_model_exclude_unset=True)
def backtest_engine_signal(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Verify historical 1D/5D/10D/20D win rate & MFE/MAE of any signal or pattern combo over a Watchlist group."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    signal_id = str(body.get("signal_id") or "").strip() or None
    pattern_keys = body.get("pattern_keys") or None
    match_mode = str(body.get("match_mode") or "AND").strip().upper()
    param_overrides = body.get("param_overrides") if isinstance(body.get("param_overrides"), dict) else None
    primary_horizon = max(1, min(int(body.get("primary_horizon") or 10), 20))
    period = str(body.get("period") or "2y").strip()
    max_symbols = max(1, min(int(body.get("max_symbols") or 20), 40))
    custom_symbols = body.get("custom_symbols") or body.get("symbols")

    try:
        symbols, norm_ref, label_zh, _ = resolve_universe(
            universe_ref=body.get("universe_ref") or body.get("universe"),
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) and custom_symbols else None,
            max_symbols=max_symbols,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "UNIVERSE_NOT_FOUND", "message": str(exc)}) from exc

    bars_map = _fetch_bars_parallel(symbols, period=period, interval="1d")
    try:
        res = backtest_signal_on_bars_map(
            bars_map,
            signal_id=signal_id,
            pattern_keys=pattern_keys,
            match_mode=match_mode,
            param_overrides=param_overrides,
            primary_horizon=primary_horizon,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "SIGNAL_BACKTEST_INVALID", "message": str(exc)}) from exc

    return {
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        **res,
    }


@router.post("/signals/optimize", response_model=EngineSignalOptimizeResponse, response_model_exclude_unset=True)
def optimize_engine_signal(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Run Walk-Forward IS/OOS grid optimization on a signal, with optional atomic apply."""
    can_access_private_data = bool(getattr(request.state, "can_access_private_data", False))
    if not can_access_private_data:
        raise HTTPException(
            status_code=403,
            detail={"code": "ADMIN_ROLE_REQUIRED", "message": "该操作需要管理员登录。"},
        )

    signal_id = str(payload.get("signal_id") or "").strip()
    if signal_id not in SIGNAL_CATALOG:
        raise HTTPException(status_code=400, detail={"code": "SIGNAL_NOT_FOUND", "message": f"未知信号：{signal_id}"})

    tune_params = payload.get("tune_params") if isinstance(payload.get("tune_params"), list) else None
    primary_horizon = max(1, min(int(payload.get("primary_horizon") or 10), 20))
    auto_apply = bool(payload.get("auto_apply", False))
    period = str(payload.get("period") or "2y").strip()
    max_symbols = max(1, min(int(payload.get("max_symbols") or 15), 30))
    custom_symbols = payload.get("custom_symbols") or payload.get("symbols")

    try:
        symbols, norm_ref, label_zh, _ = resolve_universe(
            universe_ref=payload.get("universe_ref") or payload.get("universe"),
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) and custom_symbols else None,
            max_symbols=max_symbols,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "UNIVERSE_NOT_FOUND", "message": str(exc)}) from exc

    bars_map = _fetch_bars_parallel(symbols, period=period, interval="1d")
    try:
        res = optimize_signal_on_bars_map(
            signal_id,
            bars_map,
            tune_params=tune_params,
            primary_horizon=primary_horizon,
            auto_apply=auto_apply,
            write_authorized=can_access_private_data,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "ADMIN_ROLE_REQUIRED", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "SIGNAL_OPTIMIZE_FAILED", "message": str(exc)}) from exc

    return {
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        **res,
    }


# =============================================================================
# 6. Signal-Only Alert Subscriptions
# =============================================================================


@router.get("/subscriptions", response_model=EngineSubscriptionsListResponse, response_model_exclude_unset=True)
def get_engine_subscriptions():
    return list_subscriptions()


@router.post("/subscriptions", response_model=EngineSubscriptionItemResponse, response_model_exclude_unset=True)
def post_engine_subscription(payload: Dict[str, Any] = Body(default={})):
    try:
        return create_subscription(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "SUBSCRIPTION_INVALID", "message": str(exc)}) from exc


@router.patch("/subscriptions/{sub_id}", response_model=EngineSubscriptionItemResponse, response_model_exclude_unset=True)
def patch_engine_subscription(sub_id: int, payload: Dict[str, Any] = Body(default={})):
    try:
        return update_subscription(sub_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "SUBSCRIPTION_NOT_FOUND", "message": str(exc)}) from exc


@router.delete("/subscriptions/{sub_id}", response_model=EngineDeleteResponse, response_model_exclude_unset=True)
def remove_engine_subscription(sub_id: int):
    ok = delete_subscription(sub_id)
    if not ok:
        raise HTTPException(status_code=404, detail={"code": "SUBSCRIPTION_NOT_FOUND", "message": "未找到该订阅任务。"})
    return {"deleted": True, "id": int(sub_id)}


@router.post("/subscriptions/{sub_id}/test", response_model=EngineSubscriptionTestResponse, response_model_exclude_unset=True)
def test_engine_subscription(sub_id: int):
    """Run an immediate signal-only diagnostic evaluation on a subscription task."""
    try:
        return evaluate_subscription_now(sub_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "SUBSCRIPTION_NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "SUBSCRIPTION_TEST_FAILED", "message": str(exc)}) from exc


# =============================================================================
# 7. Unified Multi-Symbol Portfolio Backtest & Parameter Evolution (Phase 3)
# =============================================================================


@router.post(
    "/backtest/portfolio",
    response_model=EnginePortfolioBacktestResponse,
    response_model_exclude_unset=True,
)
def run_engine_portfolio_backtest(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Run a fast synchronous multi-symbol portfolio backtest (capped at 35 symbols; larger pools use /api/jobs)."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    try:
        return execute_portfolio_backtest_request(
            body,
            max_symbols_cap=35,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except StrategyAccessError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "STRATEGY_NOT_FOUND", "message": str(exc)},
        ) from exc
    except BacktestRuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": exc.code, "message": str(exc), "runtime": exc.health},
        ) from exc
    except (DslSyntaxError, SandboxValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "PORTFOLIO_BACKTEST_INVALID", "message": str(exc)},
        ) from exc


@router.post(
    "/evolution/run",
    response_model=EngineEvolutionRunResponse,
    response_model_exclude_unset=True,
)
def run_engine_strategy_evolution(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Run a bounded synchronous IS/OOS/Holdout evolution (up to 16 trials); larger runs should use POST /api/jobs."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    try:
        return execute_evolution_request(
            body,
            max_symbols_cap=35,
            max_trials_cap=16,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except StrategyAccessError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "STRATEGY_NOT_FOUND", "message": str(exc)},
        ) from exc
    except BacktestRuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": exc.code, "message": str(exc), "runtime": exc.health},
        ) from exc
    except (DslSyntaxError, SandboxValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "STRATEGY_EVOLUTION_INVALID", "message": str(exc)},
        ) from exc


# =============================================================================
# 8. Immutable Frozen Strategy Versions (Phase 3 -> Phase 4 Deployment Bridge)
# =============================================================================

_ALLOWED_VERSION_LIFECYCLE = frozenset({"VALIDATED", "SIGNAL_TRACKING", "PAPER", "LIVE", "RETIRED"})
_ALLOWED_VERSION_VERDICTS = frozenset({"PASS", "WARN", "REJECT"})


def _serialize_version(row: EngineStrategyVersion, *, public_view: bool = False) -> Dict[str, Any]:
    return {
        "id": row.id,
        "visibility": str(getattr(row, "visibility", None) or STRATEGY_VISIBILITY_PRIVATE),
        "source_id": row.source_id,
        "template_id": row.template_id,
        "version_tag": row.version_tag,
        "name_zh": row.name_zh,
        "kind": row.kind,
        "universe_ref": row.universe_ref,
        "benchmark_symbol": row.benchmark_symbol,
        "code_hash": row.code_hash,
        "source_code_snapshot": "" if public_view else row.source_code_snapshot,
        "params": {} if public_view else _parse_json(row.params_json, {}),
        "metrics_is": _parse_json(row.metrics_is_json, None),
        "metrics_oos": _parse_json(row.metrics_oos_json, None),
        "metrics_holdout": _parse_json(row.metrics_holdout_json, None),
        "metrics_full": _parse_json(row.metrics_full_json, None),
        "verdict": row.verdict,
        "verdict_summary_zh": row.verdict_summary_zh,
        "lifecycle_status": row.lifecycle_status,
        "note_zh": None if public_view else row.note_zh,
        "is_archived": bool(row.is_archived),
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }


@router.get(
    "/versions",
    response_model=EngineStrategyVersionListResponse,
    response_model_exclude_unset=True,
)
def list_engine_strategy_versions(
    request: Request,
    include_archived: bool = Query(False),
    kind: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    """List immutable frozen strategy versions ordered newest-first."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineStrategyVersion)
        public_view = not getattr(request.state, "can_access_private_data", False)
        if not include_archived:
            q = q.filter(EngineStrategyVersion.is_archived == False)  # noqa: E712
        if kind:
            q = q.filter(EngineStrategyVersion.kind == kind.strip().lower())
        if public_view:
            q = q.filter(EngineStrategyVersion.visibility == STRATEGY_VISIBILITY_PUBLIC)
            q = q.filter(_public_universe_sql_filter(EngineStrategyVersion.universe_ref))
        rows = q.order_by(EngineStrategyVersion.created_at.desc(), EngineStrategyVersion.id.desc()).limit(limit).all()
        items = [_serialize_version(r, public_view=public_view) for r in rows]
        return {"count": len(items), "items": items}
    finally:
        db.close()


@router.post(
    "/versions",
    response_model=EngineStrategyVersionItem,
    response_model_exclude_unset=True,
)
def freeze_engine_strategy_version(payload: Dict[str, Any] = Body(default={})):
    """Freeze an immutable strategy version snapshot (code + params + audit metrics)."""
    try:
        resolved = resolve_strategy_input(payload)
    except (DslSyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "VERSION_FREEZE_INVALID", "message": str(exc)},
        ) from exc
    resolved_template_id = str(resolved.get("template_id") or "").strip()
    if resolved_template_id.startswith("system_seed_"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "RESERVED_TEMPLATE_NAMESPACE",
                "message": "该模板标识由系统影子种子保留，不能用于用户策略版本。",
            },
        )

    kind = resolved["kind"]
    source_code = resolved["source_code"]
    if kind == "dsl_cross_section":
        try:
            compiled = compile_strategy_dsl(source_code)
            code_hash = compiled.code_hash
        except DslSyntaxError as exc:
            raise HTTPException(status_code=400, detail={"code": "DSL_SYNTAX_ERROR", "message": str(exc)}) from exc
    else:
        try:
            validate_v2_source_ast(source_code)
            code_hash = compute_code_hash(source_code)
        except SandboxValidationError as exc:
            raise HTTPException(status_code=400, detail={"code": "SANDBOX_VALIDATION_ERROR", "message": str(exc)}) from exc

    verdict = str(payload.get("verdict") or "WARN").strip().upper()
    if verdict not in _ALLOWED_VERSION_VERDICTS:
        verdict = "WARN"
    visibility = _normalize_engine_visibility(payload.get("visibility"))
    _require_public_universe_ref(visibility, resolved["universe_ref"])

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        # Auto-generate monotonic version tag per strategy name / source if omitted
        custom_tag = str(payload.get("version_tag") or "").strip()
        if not custom_tag:
            existing_count = (
                db.query(EngineStrategyVersion)
                .filter(EngineStrategyVersion.name_zh == resolved["name_zh"])
                .count()
            )
            custom_tag = f"v{existing_count + 1}"

        row = EngineStrategyVersion(
            owner_id="owner",
            visibility=visibility,
            source_id=resolved.get("source_id"),
            template_id=resolved.get("template_id"),
            version_tag=custom_tag[:64],
            name_zh=resolved["name_zh"][:140],
            kind=kind,
            universe_ref=resolved["universe_ref"][:160],
            benchmark_symbol=resolved["benchmark_symbol"][:32],
            code_hash=code_hash,
            source_code_snapshot=source_code,
            params_json=json.dumps(resolved["params"], ensure_ascii=False, sort_keys=True),
            metrics_is_json=json.dumps(payload["metrics_is"], ensure_ascii=False)
            if payload.get("metrics_is") is not None
            else None,
            metrics_oos_json=json.dumps(payload["metrics_oos"], ensure_ascii=False)
            if payload.get("metrics_oos") is not None
            else None,
            metrics_holdout_json=json.dumps(payload["metrics_holdout"], ensure_ascii=False)
            if payload.get("metrics_holdout") is not None
            else None,
            metrics_full_json=json.dumps(payload["metrics_full"], ensure_ascii=False)
            if payload.get("metrics_full") is not None
            else None,
            verdict=verdict,
            verdict_summary_zh=str(payload.get("verdict_summary_zh") or "").strip() or None,
            lifecycle_status="VALIDATED",
            note_zh=str(payload.get("note_zh") or "").strip() or None,
            is_archived=False,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_version(row)
    finally:
        db.close()


@router.get(
    "/versions/{version_id}",
    response_model=EngineStrategyVersionItem,
    response_model_exclude_unset=True,
)
def get_engine_strategy_version(request: Request, version_id: int):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        public_view = not getattr(request.state, "can_access_private_data", False)
        q = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id))
        if public_view:
            q = q.filter(EngineStrategyVersion.visibility == STRATEGY_VISIBILITY_PUBLIC)
            q = q.filter(_public_universe_sql_filter(EngineStrategyVersion.universe_ref))
        row = q.first()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND", "message": "未找到该策略版本。"})
        return _serialize_version(row, public_view=public_view)
    finally:
        db.close()


@router.patch(
    "/versions/{version_id}",
    response_model=EngineStrategyVersionItem,
    response_model_exclude_unset=True,
)
def patch_engine_strategy_version(version_id: int, payload: Dict[str, Any] = Body(default={})):
    """Update metadata/lifecycle/archive state on a frozen version (code & params stay strictly immutable)."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id)).first()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND", "message": "未找到该策略版本。"})
        if "note_zh" in payload:
            row.note_zh = str(payload.get("note_zh") or "").strip() or None
        if "visibility" in payload:
            row.visibility = _normalize_engine_visibility(payload.get("visibility"))
        if "is_archived" in payload:
            row.is_archived = bool(payload.get("is_archived"))
        if "lifecycle_status" in payload and payload.get("lifecycle_status"):
            status_val = str(payload["lifecycle_status"]).strip().upper()
            if status_val not in _ALLOWED_VERSION_LIFECYCLE:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "INVALID_LIFECYCLE_STATUS", "message": f"不支持的生命周期状态：{status_val}"},
                )
            row.lifecycle_status = status_val
        _require_public_universe_ref(row.visibility, row.universe_ref)
        db.commit()
        db.refresh(row)
        return _serialize_version(row)
    finally:
        db.close()


# =============================================================================
# 9. Unified Deployments, Formal Signal Ledger, Virtual Accounts & Audit (V5.3)
# =============================================================================


@router.get(
    "/deployments",
    response_model=EngineDeploymentListResponse,
    response_model_exclude_unset=True,
)
def get_engine_deployments(
    request: Request,
    include_archived: bool = Query(False),
    status: Optional[str] = Query(None),
):
    return list_deployments(
        include_archived=include_archived,
        status=status,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.post(
    "/deployments",
    response_model=EngineDeploymentItemResponse,
    response_model_exclude_unset=True,
)
def post_engine_deployment(payload: Dict[str, Any] = Body(default={})):
    try:
        payload = {
            **dict(payload or {}),
            "visibility": _normalize_engine_visibility(payload.get("visibility")),
        }
    except HTTPException:
        raise
    try:
        return create_deployment(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "DEPLOYMENT_ELIGIBILITY_REJECTED", "message": str(exc)},
        ) from exc


@router.get(
    "/deployments/deviation-audit",
    response_model=EngineDeviationOwnershipAuditResponse,
    response_model_exclude_unset=True,
)
def get_engine_deviation_and_ownership_audit(
    request: Request,
    account_id: Optional[int] = Query(None),
    deployment_id: Optional[int] = Query(None),
):
    """Return execution slippage deviation (bps), manual-vs-strategy position ownership, and Guardian alerts."""
    return build_deviation_and_ownership_audit(
        account_id=account_id,
        deployment_id=deployment_id,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.patch(
    "/deployments/{deployment_id}",
    response_model=EngineDeploymentItemResponse,
    response_model_exclude_unset=True,
)
def patch_engine_deployment(deployment_id: int, payload: Dict[str, Any] = Body(default={})):
    if "visibility" in payload:
        payload = {
            **dict(payload or {}),
            "visibility": _normalize_engine_visibility(payload.get("visibility")),
        }
    try:
        return update_deployment(deployment_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "DEPLOYMENT_NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "DEPLOYMENT_UPDATE_INVALID", "message": str(exc)}) from exc


@router.post(
    "/deployments/{deployment_id}/step",
    response_model=EngineDeploymentStepResponse,
    response_model_exclude_unset=True,
)
def post_step_engine_deployment(
    request: Request,
    deployment_id: int,
    payload: Dict[str, Any] = Body(default={}),
):
    """Advance deployment closed-bar watermark idempotently, updating formal signals, virtual account & Guardian."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    try:
        return step_deployment(
            deployment_id,
            bars_by_symbol=body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None,
            benchmark_bars=body.get("benchmark_bars") if isinstance(body.get("benchmark_bars"), list) else None,
            lookback_bars=int(body.get("lookback_bars") or 1),
            enforce_freshness=bool(body.get("enforce_freshness", False)),
            max_stale_days=int(body.get("max_stale_days") or 7),
            as_of_today=body.get("as_of_today"),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "DEPLOYMENT_NOT_FOUND", "message": str(exc)}) from exc
    except (DslSyntaxError, SandboxValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "DEPLOYMENT_STEP_FAILED", "message": str(exc)}) from exc


@router.get(
    "/deployments/{deployment_id}/virtual-account",
    response_model=EngineVirtualAccountResponse,
    response_model_exclude_unset=True,
)
def get_engine_virtual_account(request: Request, deployment_id: int):
    try:
        return get_virtual_account_detail(
            deployment_id,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "DEPLOYMENT_NOT_FOUND", "message": str(exc)}) from exc


@router.get(
    "/formal-signals",
    response_model=EngineFormalSignalsListResponse,
    response_model_exclude_unset=True,
)
def get_engine_formal_signals(
    request: Request,
    classification: Optional[str] = Query(None, description="FORMAL | RESEARCH_OBSERVE | ALL"),
    opportunity_status: Optional[str] = Query(None, description="ACTIVE_OR_NEW | NEW | ACTIVE | EXPIRED | SUPERSEDED | ALL"),
    market: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None, description="Filter by symbol code (e.g. NVDA, 0700.HK)"),
    before_or_on_date: Optional[str] = Query(None, description="Causal replay cutoff YYYY-MM-DD"),
    deployment_id: Optional[int] = Query(None),
    limit: int = Query(80, ge=1, le=200),
    as_of: Optional[str] = Query(
        None,
        description="Optional ISO-8601 audit instant for deterministic lifecycle counts; defaults to current UTC.",
    ),
):
    """Read the authoritative V5.3 Strategy Signal Ledger (strictly separated from 3D-score market observations)."""
    parsed_as_of: Optional[datetime] = None
    if as_of:
        try:
            parsed_as_of = datetime.fromisoformat(as_of.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_AS_OF", "message": "as_of 必须是 ISO-8601 日期时间。"},
            ) from exc
    return list_formal_signals_ledger(
        classification=classification,
        opportunity_status=opportunity_status,
        market=market,
        symbol=symbol,
        before_or_on_date=before_or_on_date,
        deployment_id=deployment_id,
        limit=limit,
        as_of=parsed_as_of,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


# =============================================================================
# 10. V5.2 Cross-Sectional Factor Lab & Research Trial Anti-Pollution Ledger
# =============================================================================


@router.get(
    "/factors/catalog",
    response_model=EngineFactorCatalogResponse,
    response_model_exclude_unset=True,
)
def get_engine_factors_catalog():
    """Return all 20 transparent cross-market factors with formulas, economic directions, and PIT rules."""
    return get_factor_catalog_payload()


@router.post(
    "/factors/evaluate",
    response_model=EngineFactorEvaluateResponse,
    response_model_exclude_unset=True,
)
def post_evaluate_engine_factors(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Evaluate 1..8 factors cross-sectionally (IC/ICIR, decay, 5-quantile 1x/2x cost curves, correlation & DSL draft)."""
    clean_payload = dict(payload or {})
    _enforce_privileged_override_guard(request, clean_payload)
    # Read-only public compute route never mutates saved factor study rows
    clean_payload["save_study"] = False
    try:
        return execute_factor_study_request(
            clean_payload,
            max_symbols_cap=45,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "FACTOR_EVALUATION_INVALID", "message": str(exc)},
        ) from exc


@router.get(
    "/factors/studies",
    response_model=EngineFactorStudyListResponse,
    response_model_exclude_unset=True,
)
def get_saved_engine_factor_studies(
    request: Request,
    limit: int = Query(30, ge=1, le=100),
):
    """List saved cross-sectional factor research studies."""
    return list_saved_factor_studies(
        limit=limit,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.post(
    "/factors/studies",
    response_model=EngineFactorEvaluateResponse,
    response_model_exclude_unset=True,
)
def post_save_engine_factor_study(payload: Dict[str, Any] = Body(default={})):
    """Run and persist a named cross-sectional factor research study (owner/admin only)."""
    save_payload = dict(payload or {})
    save_payload["save_study"] = True
    try:
        return execute_factor_study_request(save_payload, max_symbols_cap=45)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "FACTOR_STUDY_INVALID", "message": str(exc)},
        ) from exc


@router.delete(
    "/factors/studies/{study_id}",
    response_model=EngineDeleteResponse,
    response_model_exclude_unset=True,
)
def delete_engine_factor_study(study_id: int):
    try:
        return delete_saved_factor_study(study_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "FACTOR_STUDY_NOT_FOUND", "message": str(exc)},
        ) from exc


@router.get(
    "/research/trials",
    response_model=EngineResearchTrialsListResponse,
    response_model_exclude_unset=True,
)
def get_engine_research_trials(
    request: Request,
    universe_ref: Optional[str] = Query(None),
    run_kind: Optional[str] = Query(None, description="PORTFOLIO_BACKTEST | EVOLUTION_SEARCH | FACTOR_STUDY"),
    limit: int = Query(80, ge=1, le=200),
):
    """Read the append-only V5.2 Research Trial Ledger (including cancelled, failed, and holdout-polluted runs)."""
    return list_research_trials(
        universe_ref=universe_ref,
        run_kind=run_kind,
        limit=limit,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


# =============================================================================
# 11. V5.5 Autonomous Shadow Virtual-Paper Autopilot & Resend Opportunity Alerts
# =============================================================================


@router.get(
    "/autopilot/status",
    response_model=EngineAutopilotStatusResponse,
    response_model_exclude_unset=True,
)
def get_engine_autopilot_status(request: Request):
    """Return live Autonomous Shadow Virtual-Paper fleet status, active trade opportunities, and mail readiness (read-only)."""
    return get_shadow_autopilot_status(
        ensure_fleet=False,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


def _enforce_privileged_override_guard(
    request: Request,
    body: Dict[str, Any],
    *,
    allow_dispatch_flag: bool = False,
) -> List[str]:
    """SEC-02 / SEC-03 defense-in-depth: forbid non-admin synthetic bar injection & email relay overrides."""
    is_admin = bool(getattr(request.state, "can_access_private_data", False))
    override_fields = [
        key
        for key in (
            "bars",
            "bars_by_symbol",
            "benchmark_bars",
            "bars_override",
            "benchmark_bars_override",
            "market_bars",
            "pit_fundamentals_by_symbol",
        )
        if key in body and body.get(key) is not None
    ]
    if is_admin:
        return override_fields
    if override_fields:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "PRIVILEGED_OVERRIDE_FORBIDDEN",
                "message": "仅管理员允许传入自定义历史 K 线覆盖参数。",
                "fields": override_fields,
            },
        )
    if body.get("to") or body.get("recipients") or body.get("override_to"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "EMAIL_OVERRIDE_FORBIDDEN",
                "message": "禁止指定自定义收件邮箱，外发邮件仅限发送至管理员已认证收件箱。",
            },
        )
    if (
        bool(body.get("force_email"))
        or bool(body.get("force_email_resend"))
        or (not allow_dispatch_flag and bool(body.get("send_email")))
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "EMAIL_DISPATCH_FORBIDDEN",
                "message": "仅管理员可触发强制发信操作。",
            },
        )
    return override_fields


@router.post(
    "/autopilot/run",
    response_model=EngineAutopilotRunResponse,
    response_model_exclude_unset=True,
)
def post_run_engine_autopilot(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Run all active Virtual-Paper shadow strategies idempotently and dispatch Resend trade opportunity emails."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    lookback = max(1, min(int(body.get("lookback_bars") or 15), 60))
    dispatch_email = bool(body.get("dispatch_email", True))
    force_resend = bool(body.get("force_email_resend", False))
    override_recipients = body.get("to") or body.get("recipients")
    include_legacy = bool(body.get("include_legacy_shadow", True))
    return run_shadow_autopilot_cycle(
        lookback_bars=lookback,
        dispatch_email=dispatch_email,
        force_email_resend=force_resend,
        override_recipients=override_recipients,
        include_legacy_shadow=include_legacy,
    )


@router.post(
    "/autopilot/test-email",
    response_model=EngineAutopilotTestEmailResponse,
    response_model_exclude_unset=True,
)
def post_test_engine_opportunity_email(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Send a clearly marked plain-Chinese Trade Opportunity Alert test email to the verified recipient only (rate-limited 5/day)."""
    body = dict(payload or {})
    if body.get("to") or body.get("recipients") or body.get("override_to"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "TEST_EMAIL_OVERRIDE_FORBIDDEN",
                "message": "测试邮件仅允许发往已保存的认证收件邮箱，不支持临时覆盖任意目标地址。",
            },
        )
    actor = str(getattr(request.state, "viewer_role", "admin") or "admin")
    res = trigger_test_opportunity_email(to=None, enforce_daily_limit=True, actor=actor)
    if res.get("status") == "RATE_LIMITED":
        raise HTTPException(
            status_code=429,
            detail={
                "code": "TEST_EMAIL_DAILY_LIMIT",
                "message": res.get("message_plain_zh") or "今日测试邮件次数已达上限（5 次/日）。",
            },
        )
    return res


# =============================================================================
# 12. V6.0 Plain-Chinese AI Strategy Copilot & Shadow Alpha Arena
# =============================================================================


@router.get(
    "/copilot/presets",
    response_model=EngineCopilotPresetsResponse,
    response_model_exclude_unset=True,
)
def get_engine_copilot_presets():
    """Return curated plain-Chinese strategy prompts and LLM readiness status."""
    return list_copilot_presets()


@router.post(
    "/copilot/synthesize",
    response_model=EngineCopilotSynthesizeResponse,
    response_model_exclude_unset=True,
)
def post_synthesize_engine_copilot_strategy(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Translate plain Chinese/English trading ideas into AST-verified Strategy DSL with optional live 1x+2x backtest."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    prompt = str(body.get("prompt") or "").strip()
    universe_ref = str(body.get("universe_ref") or "").strip() or None
    requested_use_llm = bool(body.get("use_llm", True))
    allow_llm = bool(getattr(request.state, "can_access_private_data", False))
    verify_now = bool(body.get("verify_now", True))
    period = str(body.get("period") or "1y").strip().lower()
    if period not in ("6mo", "1y", "2y", "3y"):
        period = "1y"
    init_cap = max(5000.0, float(body.get("initial_capital") or 100000.0))
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    try:
        return synthesize_strategy_from_prompt(
            prompt=prompt,
            universe_ref=universe_ref,
            use_llm=requested_use_llm,
            allow_llm=allow_llm,
            verify_now=verify_now,
            period=period,
            initial_capital=init_cap,
            bars_by_symbol_override=bars_override,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except (DslSyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "COPILOT_SYNTHESIS_INVALID", "message": str(exc)},
        ) from exc


@router.post(
    "/copilot/deploy-shadow",
    response_model=EngineCopilotDeployShadowResponse,
    response_model_exclude_unset=True,
)
def post_deploy_copilot_strategy_to_shadow(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Freeze an AST-verified Copilot DSL draft and launch an isolated Virtual-Paper Shadow deployment."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    try:
        return deploy_copilot_draft_to_shadow(body, bars_by_symbol_override=bars_override)
    except (DslSyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "COPILOT_SHADOW_DEPLOY_INVALID", "message": str(exc)},
        ) from exc


@router.get(
    "/autopilot/arena",
    response_model=EngineShadowArenaResponse,
    response_model_exclude_unset=True,
)
def get_engine_shadow_arena(request: Request):
    """Return the live Shadow Alpha Arena fitness leaderboard, cross-strategy consensus picks, and virtual allocation plan (read-only)."""
    return build_shadow_arena_report(
        ensure_fleet=False,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.post(
    "/autopilot/arena/auto-prune",
    response_model=EngineShadowArenaPruneResponse,
    response_model_exclude_unset=True,
)
def post_auto_prune_shadow_arena(payload: Dict[str, Any] = Body(default={})):
    """Pause breached or elimination-tier VIRTUAL_PAPER shadow strategies while keeping at least 1 running."""
    body = dict(payload or {})
    return auto_prune_weak_shadow_deployments(dry_run=bool(body.get("dry_run", False)))


@router.post(
    "/autopilot/send-digest",
    response_model=EngineAutopilotDigestEmailResponse,
    response_model_exclude_unset=True,
)
def post_send_shadow_arena_digest_email(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Send a plain-Chinese Shadow Arena & Consensus Alpha Picks Digest email."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    return send_arena_alpha_digest_email(to=body.get("to") or body.get("recipients"))


# =============================================================================
# 13. V6.1 Production Multi-Dimensional Quantitative Analysis & Shadow Launch
# =============================================================================


@router.get(
    "/quant-analysis/radar",
    response_model=EngineQuantAnalysisRadarResponse,
    response_model_exclude_unset=True,
)
def get_engine_quant_analysis_radar(
    request: Request,
    universe_ref: str = Query("pool:US", description="pool:US | pool:CN | pool:HK | pool:CRYPTO | theme:semiconductor | theme:ai_infra"),
    max_symbols: int = Query(12, ge=3, le=24),
    period: str = Query("1y"),
):
    """Scan a market or theme pool using the strictly causal 6-dimension quant scorecard (zero-admin, cold-deploy ready)."""
    clean_period = period.strip().lower()
    if clean_period not in ("6mo", "1y", "2y"):
        clean_period = "1y"
    try:
        return scan_quant_analysis_radar(
            universe_ref=universe_ref.strip() or "pool:US",
            max_symbols=max_symbols,
            period=clean_period,
            public_only=not getattr(request.state, "can_access_private_data", False),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "QUANT_RADAR_INVALID", "message": str(exc)},
        ) from exc


@router.get(
    "/quant-analysis/{symbol}",
    response_model=EngineQuantSymbolAnalysisResponse,
    response_model_exclude_unset=True,
)
def get_engine_symbol_quant_analysis(
    symbol: str,
    period: str = Query("2y"),
):
    """Run full 6-dimension quantitative analysis, 36-pattern scan, 2Y NEXT_OPEN signal win-rate backtest, and strategy blueprint."""
    from data_gateway.symbols import InvalidSymbolError

    clean_period = period.strip().lower()
    if clean_period not in ("1y", "2y", "3y"):
        clean_period = "2y"
    try:
        return analyze_symbol_quant(symbol, period=clean_period)
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "QUANT_ANALYSIS_INVALID", "message": str(exc)},
        ) from exc


@router.post(
    "/quant-analysis/{symbol}/launch-shadow",
    response_model=EngineQuantLaunchShadowResponse,
    response_model_exclude_unset=True,
)
def post_launch_quant_analysis_to_shadow(
    request: Request,
    symbol: str,
    payload: Dict[str, Any] = Body(default={}),
):
    """Turn a symbol's quantitative analysis directly into an AST-verified VIRTUAL_PAPER shadow deployment."""
    from data_gateway.symbols import InvalidSymbolError

    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    try:
        return launch_quant_strategy_to_shadow(
            symbol,
            payload=body,
            bars_by_symbol_override=bars_override,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc
    except (DslSyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "QUANT_SHADOW_LAUNCH_INVALID", "message": str(exc)},
        ) from exc


# =============================================================================
# 14. V7.0 7x24 Autonomous Loop, Encrypted Resend Vault & Zero-Lockwall Brief/Monitor
# =============================================================================


@router.get(
    "/autopilot/email-vault",
    response_model=EngineResendVaultStatusResponse,
    response_model_exclude_unset=True,
)
def get_autopilot_email_vault_status(request: Request):
    """Return delivery readiness without exposing administrator identity to guests."""
    status = get_resend_vault_public_status()
    if not bool(getattr(request.state, "can_access_private_data", False)):
        status = {
            **status,
            "key_source": "REDACTED",
            "recipients_masked": [],
            "recipient_count": 0,
            "custom_sender_configured": False,
            "requires_email_verification_to_modify": False,
            "updated_at": None,
        }
    return {
        "ok": True,
        **status,
    }


@router.post(
    "/autopilot/email-vault",
    response_model=EngineResendVaultStatusResponse,
    response_model_exclude_unset=True,
)
def post_autopilot_email_vault_config(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Save email API-Key & recipient email encrypted with Fernet in DB (admin-only, write-only, masked)."""
    body = dict(payload or {})
    is_admin = bool(getattr(request.state, "can_access_private_data", False))
    try:
        saved = save_resend_vault_config(
            api_key=body.get("api_key"),
            alert_email_to=body.get("alert_email_to") or body.get("to"),
            alert_email_from=body.get("alert_email_from") or body.get("from"),
            verify_current_email=body.get("verify_current_email"),
            is_admin=is_admin,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "EMAIL_VAULT_ADMIN_REQUIRED", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAIL_VAULT_INVALID", "message": str(exc)},
        ) from exc

    if bool(body.get("send_test_now", False)):
        actor = str(getattr(request.state, "viewer_role", "admin") or "admin")
        test_res = trigger_test_opportunity_email(to=None, enforce_daily_limit=True, actor=actor)
        saved["test_email_result"] = test_res
        if test_res.get("ok"):
            saved["message_plain_zh"] = (
                f"{saved.get('message_plain_zh', '')} 测试机会提醒邮件已同步发送！"
            ).strip()
        elif test_res.get("message_plain_zh"):
            saved["message_plain_zh"] = (
                f"{saved.get('message_plain_zh', '')}（测试邮件提示：{test_res.get('message_plain_zh')}）"
            ).strip()
    return saved


@router.post(
    "/autopilot/cron-tick",
    response_model=EngineAutopilotCronTickResponse,
    response_model_exclude_unset=True,
)
def post_autopilot_cron_tick(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Unified idempotent 7x24 cron tick (`autopilot` | `morning_brief` | `if_stale`). Requires admin or dedicated cron identity."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body, allow_dispatch_flag=True)
    mode = str(body.get("mode") or "autopilot").strip().lower()
    dispatch_email = bool(body.get("dispatch_email", True))
    max_age_minutes = max(5, min(int(body.get("max_age_minutes", 360) or 360), 2880))
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    return run_autopilot_cron_tick(
        mode=mode,
        dispatch_email=dispatch_email,
        max_age_minutes=max_age_minutes,
        bars_by_symbol_override=bars_override,
    )


@router.get(
    "/autopilot/daily-brief",
    response_model=EngineShadowDailyBriefResponse,
    response_model_exclude_unset=True,
)
def get_autopilot_public_daily_brief(
    request: Request,
    refresh: bool = Query(False, description="Force rebuild of today's Shadow Morning/Evening Action Brief"),
):
    """Return today's plain-Chinese Shadow Action Brief without requiring admin login."""
    return build_public_shadow_daily_brief(
        force_refresh=bool(refresh),
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.post(
    "/autopilot/daily-brief",
    response_model=EngineShadowDailyBriefResponse,
    response_model_exclude_unset=True,
)
def post_autopilot_public_daily_brief(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Rebuild today's Shadow Action Brief and optionally deliver it via email (admin-only)."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    return build_public_shadow_daily_brief(
        force_refresh=bool(body.get("force_refresh", True)),
        send_email_now=bool(body.get("send_email", False)),
        force_email=bool(body.get("force_email", False)),
        override_to=body.get("to") or body.get("recipients"),
        bars_by_symbol_override=bars_override,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.get(
    "/autopilot/monitor-feed",
    response_model=EngineShadowMonitorFeedResponse,
    response_model_exclude_unset=True,
)
def get_autopilot_public_monitor_feed(
    request: Request,
    level: Optional[str] = Query(None, description="ALL | L1 | L2 | L3"),
    include_anomalies: bool = Query(True, description="Include L3 cross-market volume/gap anomalies"),
):
    """Return live Shadow L1/L2 signals & L3 market anomalies without requiring admin login."""
    return build_public_shadow_monitor_feed(
        level=level,
        include_market_anomalies=bool(include_anomalies),
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


# =============================================================================
# 15. V7.2 Orthogonal Five-Pillar Matrix, Accelerated Shadow Replay & Arena Governance
# =============================================================================


@router.get(
    "/portfolio/templates",
    response_model=EngineOrthogonalTemplatesResponse,
    response_model_exclude_unset=True,
)
def get_engine_orthogonal_portfolio_templates():
    """Return all 10 five-pillar orthogonal strategy templates with authentic empirical IS/OOS/Holdout & correlation benchmarks."""
    return list_orthogonal_strategy_templates()


@router.post(
    "/portfolio/validate-matrix",
    response_model=EngineValidateMatrixResponse,
    response_model_exclude_unset=True,
)
def post_engine_validate_orthogonal_matrix(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Validate selected orthogonal strategies for IS/OOS/Holdout, 2x cost survival, parameter plateau, and pairwise correlation matrix."""
    body = dict(payload or {})
    override_fields = _enforce_privileged_override_guard(request, body)
    caller_supplied_market_data = "bars_by_symbol" in override_fields
    high_corr_threshold = max(0.30, min(float(body.get("high_corr_threshold", 0.75) or 0.75), 0.99))
    raw_tpl_ids = [str(t).strip() for t in (body.get("template_ids") or []) if str(t).strip()]
    custom_strategies = body.get("strategies") if isinstance(body.get("strategies"), list) else []
    use_cached = bool(body.get("use_cached_benchmarks", True)) and not custom_strategies and body.get("bars_by_symbol") is None

    # Fast serverless-safe path: slice authentic pre-computed real-market benchmark manifest
    if use_cached:
        manifest = load_shadow_fleet_benchmarks()
        bm_map = manifest.get("strategies") or {}
        selected_ids = [tid for tid in raw_tpl_ids if tid in bm_map] if raw_tpl_ids else list(bm_map.keys())
        if selected_ids:
            full_cm = manifest.get("correlation_matrix") or {}
            sub_cm: Dict[str, Dict[str, Optional[float]]] = {}
            abs_pairs: List[float] = []
            high_pairs: List[Dict[str, Any]] = []
            for i, sid_a in enumerate(selected_ids):
                sub_cm[sid_a] = {}
                for j, sid_b in enumerate(selected_ids):
                    val = (full_cm.get(sid_a) or {}).get(sid_b)
                    sub_cm[sid_a][sid_b] = val
                    if j > i and val is not None:
                        abs_pairs.append(abs(float(val)))
                        if abs(float(val)) >= high_corr_threshold:
                            high_pairs.append(
                                {
                                    "strategy_a": sid_a,
                                    "strategy_a_name_zh": str((bm_map.get(sid_a) or {}).get("name_zh") or sid_a),
                                    "strategy_b": sid_b,
                                    "strategy_b_name_zh": str((bm_map.get(sid_b) or {}).get("name_zh") or sid_b),
                                    "correlation": round(float(val), 4),
                                }
                            )
            sub_strats = [bm_map[sid] for sid in selected_ids if sid in bm_map]
            return {
                "strategy_count": len(sub_strats),
                "pass_count": sum(1 for s in sub_strats if s.get("verdict") == "PASS"),
                "warn_count": sum(1 for s in sub_strats if s.get("verdict") == "WARN"),
                "reject_count": sum(1 for s in sub_strats if s.get("verdict") == "REJECT"),
                "avg_abs_pairwise_corr": round(sum(abs_pairs) / len(abs_pairs), 4) if abs_pairs else None,
                "high_corr_threshold": high_corr_threshold,
                "high_correlation_pairs": high_pairs,
                "correlation_matrix": sub_cm,
                "combined_equal_weight_metrics": manifest.get("combined_equal_weight_metrics") or {},
                "strategies": sub_strats,
                "source": "empirical_benchmark",
            }

    # Live empirical evaluation path (custom strategies or live override) — cap at 6 strategies per call
    entries: List[Dict[str, Any]] = []
    spec_by_id = {s["template_id"]: s for s in DEFAULT_SHADOW_FLEET}
    if custom_strategies:
        for idx, item in enumerate(custom_strategies[:6]):
            if not isinstance(item, dict):
                continue
            entries.append(
                {
                    "strategy_id": str(item.get("strategy_id") or f"custom_{idx + 1}"),
                    "name_zh": str(item.get("name_zh") or f"自定义策略 #{idx + 1}"),
                    "kind": str(item.get("kind") or "dsl_cross_section"),
                    "source_code": (
                        item["source_code"]
                        if isinstance(item.get("source_code"), str)
                        else json.dumps(item.get("source_code") or {}, ensure_ascii=False)
                    ),
                    "universe_ref": str(item.get("universe_ref") or "pool:US"),
                    "benchmark_symbol": str(item.get("benchmark_symbol") or "QQQ").upper(),
                    "params": dict(item.get("params") or {}),
                    "risk_overlay": item.get("risk_overlay") if isinstance(item.get("risk_overlay"), dict) else None,
                    "initial_capital": float(item.get("initial_capital") or 100000.0),
                    "max_allowed_dd_pct": float(item.get("max_allowed_dd_pct") or 20.0),
                }
            )
    else:
        chosen = [spec_by_id[tid] for tid in raw_tpl_ids if tid in spec_by_id][:6] or DEFAULT_SHADOW_FLEET[:4]
        for spec in chosen:
            k, src_json, _ch, prm = _spec_source_and_params(spec)
            entries.append(
                {
                    "strategy_id": spec["template_id"],
                    "name_zh": spec["name_zh"],
                    "kind": k,
                    "source_code": src_json,
                    "universe_ref": spec["universe_ref"],
                    "benchmark_symbol": spec["benchmark_symbol"],
                    "params": prm,
                    "risk_overlay": spec.get("risk_overlay"),
                    "initial_capital": float(spec["initial_capital"]),
                    "max_allowed_dd_pct": float(spec["max_allowed_dd_pct"]),
                }
            )

    if not entries:
        raise HTTPException(
            status_code=400,
            detail={"code": "VALIDATE_MATRIX_EMPTY", "message": "请至少选择 1 套策略再执行矩阵实证校验。"},
        )

    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    period = str(body.get("period") or "2y").strip().lower()
    if period not in ("1y", "2y", "3y"):
        period = "2y"

    prepared_by_key: Dict[str, PreparedPortfolioData] = {}
    for ent in entries:
        uref = ent["universe_ref"]
        bench = ent["benchmark_symbol"]
        ov_cfg = parse_risk_overlay_config({"risk_overlay": ent.get("risk_overlay") or {}}, legacy_shadow_default=False)
        extra = overlay_extra_symbols(ov_cfg)
        pkey = f"{uref}|{bench}|{'+'.join(extra)}"
        ent["prepared_key"] = pkey
        if pkey not in prepared_by_key:
            if bars_override is not None:
                raw_map = {str(k).upper(): list(v) for k, v in bars_override.items() if v}
                bench_raw = raw_map.get(bench)
            else:
                syms, _nref, _lzh, _nmap = resolve_universe(
                    universe_ref=uref,
                    max_symbols=30,
                    public_only=not getattr(request.state, "can_access_private_data", False),
                )
                fetch_syms = list(dict.fromkeys(list(syms) + extra + ([bench] if bench else [])))
                fetched = _fetch_bars_parallel(fetch_syms, period=period)
                bench_raw = fetched.get(bench)
                raw_map = {s: fetched[s] for s in list(syms) + extra if s in fetched}
            prepared_by_key[pkey] = prepare_portfolio_data(
                raw_map,
                benchmark_symbol=bench,
                benchmark_bars=bench_raw,
                min_bars_per_symbol=25,
            )

    try:
        res = validate_orthogonal_strategy_matrix(
            entries,
            prepared_by_key=prepared_by_key,
            high_corr_threshold=high_corr_threshold,
            warmup_bars=25,
        )
        if caller_supplied_market_data:
            res["source"] = "caller_supplied_simulation"
            res["execution_stage"] = "SIMULATED_PORTFOLIO_VALIDATION"
            res["data_contract"] = {
                "historical_only": False,
                "synthetic_results": True,
                "data_origin": "CALLER_SUPPLIED",
                "simulation_only": True,
            }
            res["disclosures_zh"] = [
                "调用方自供行情仅用于模拟矩阵校验，不得作为真实历史验证或实盘依据。",
            ]
        else:
            res["source"] = "live_validation"
        return res
    except (DslSyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "VALIDATE_MATRIX_FAILED", "message": str(exc)},
        ) from exc


@router.post(
    "/deployments/{deployment_id}/replay-parity",
    response_model=EngineReplayParityResponse,
    response_model_exclude_unset=True,
)
def post_engine_deployment_replay_parity(
    request: Request,
    deployment_id: int,
    payload: Dict[str, Any] = Body(default={}),
):
    """Run an isolated accelerated historical Shadow Replay & Backtest-vs-Shadow parity audit (admin-only)."""
    body = dict(payload or {})
    _enforce_privileged_override_guard(request, body)
    lookback_bars = max(15, min(int(body.get("lookback_bars", 60) or 60), 180))
    max_nav_drift_bps = max(10.0, min(float(body.get("max_nav_drift_bps", 120.0) or 120.0), 1000.0))
    bars_override = body.get("bars_by_symbol") if isinstance(body.get("bars_by_symbol"), dict) else None
    bench_override = body.get("benchmark_bars") if isinstance(body.get("benchmark_bars"), list) else None
    try:
        return replay_deployment_parity(
            deployment_id,
            lookback_bars=lookback_bars,
            bars_by_symbol=bars_override,
            benchmark_bars=bench_override,
            max_nav_drift_bps=max_nav_drift_bps,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "REPLAY_PARITY_FAILED", "message": str(exc)},
        ) from exc


@router.get(
    "/shadow-arena/audit-log",
    response_model=EngineArenaAuditLogResponse,
    response_model_exclude_unset=True,
)
def get_engine_shadow_arena_audit_log(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    event_type: Optional[str] = Query(None, description="AUTO_ELIMINATE | AUTO_PROMOTE | COOLDOWN_TICK | GUARDRAIL_BLOCKED | MANUAL_PRUNE"),
):
    """Return persistent unattended Shadow Arena governance audit log & institutional guardrails (public read)."""
    return list_arena_audit_events(
        limit=limit,
        event_type=event_type,
        public_only=not getattr(request.state, "can_access_private_data", False),
    )


@router.post(
    "/shadow-arena/governance-cycle",
    response_model=EngineArenaGovernanceResponse,
    response_model_exclude_unset=True,
)
def post_engine_shadow_arena_governance_cycle(
    request: Request,
    payload: Dict[str, Any] = Body(default={}),
):
    """Execute one institutional-guardrail Shadow Arena elimination & promotion cycle strictly on VIRTUAL_PAPER (admin-only)."""
    body = dict(payload or {})
    try:
        return run_arena_governance_cycle(
            trigger_source="manual_admin",
            dry_run=bool(body.get("dry_run", False)),
            max_active_cap=max(1, min(int(body.get("max_active_cap", 10) or 10), 20)),
            cooldown_days=max(1, min(int(body.get("cooldown_days", 3) or 3), 14)),
            max_corr_threshold=max(0.30, min(float(body.get("max_corr_threshold", 0.75) or 0.75), 0.99)),
            check_date=body.get("check_date"),
            ensure_fleet=bool(body.get("ensure_fleet", False)),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "ARENA_GOVERNANCE_DENIED", "message": str(exc)},
        ) from exc

