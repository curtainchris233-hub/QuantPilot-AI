"""Unified Deployment Runtime, Authoritative Formal Signal Ledger, Virtual Accounts & Guardian (V5.3 / Phase 4).

Implements Chapters 11, 12, 13, 15, and 18 (C04-C12, C15) of the QuantPilot AI Unified Strategy Manual:
1. Single Source of Truth for Formal Signals (`EngineFormalSignal`):
   - Only deployments bound to an immutable `EngineStrategyVersion` with `verdict == "PASS"`
     can emit `classification == "FORMAL"` signals (`FORMAL_NOTIFY` mode strictly requires `PASS`;
     `VIRTUAL_PAPER` emits `FORMAL` when `verdict == "PASS"`, else `RESEARCH_OBSERVE`).
   - Persistent `last_watermark_date` + unique `dedupe_key` guarantees 100x replay / restart
     produces ZERO duplicate signals and ZERO duplicate virtual orders (C08).
   - State-change-only emission: holding a steady target weight does not spam daily BUY signals;
     only `ENTRY`, `INCREASE`, `REDUCE`, `EXIT`, or `RISK_STOP` transitions emit a new signal
     and supersede prior active signals on `(deployment_id, symbol)`.
   - Data Delay / Missing Block (C09): missing or stale closed bars mark `DATA_BLOCKED` and
     emit zero bogus signals.
2. Independent Multi-Symbol Virtual Account (`EngineVirtualPosition`, `EngineVirtualOrder`, `EngineVirtualValuation`):
   - Queues virtual orders at `bar_t` close (`PENDING_NEXT_OPEN`) and fills at `bar_{t+1}` open
     under four-market microstructure rules (`execution_model.py`: A-share T+1, limit lockouts,
     suspension lockouts, board lots, realistic slippage & fees), recording adverse `slippage_bps`.
3. Strategy Health Guardian (`HEALTHY -> WATCH -> PAUSED_BY_GUARDIAN -> RETIRED`):
   - Continuously monitors forward virtual drawdown vs `max_allowed_dd_pct` and drift vs OOS
     expectations, automatically pausing new entries when limits are breached.
4. Posterior Signal Outcome Tracker & 5-Part Plain-Chinese Opportunity Card:
   - Tracks 1D / 5D / 20D forward returns & MFE/MAE from `NEXT_OPEN` entry.
   - Builds the 5-part everyday-language card (`why_triggered_zh`, `reliability_zh`,
     `how_to_observe_zh`, `account_plan_zh`, `posterior_outcome_zh`).
"""

from __future__ import annotations

# Explicit re-exports keep existing imports and runtime overrides on this module.
import hashlib as hashlib
import json as json
import logging as logging
import math as math
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor, as_completed as as_completed
from datetime import date as date, datetime as datetime, timedelta as timedelta, timezone as timezone
from typing import (
    Any as Any,
    Dict as Dict,
    List as List,
    Mapping as Mapping,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)
from zoneinfo import ZoneInfo as ZoneInfo

from sqlalchemy.exc import IntegrityError as IntegrityError

import database as database
from backtest.execution_model import (
    compute_leg_execution as compute_leg_execution,
    is_bar_suspended as is_bar_suspended,
    is_limit_locked as is_limit_locked,
    resolve_market_execution_spec as resolve_market_execution_spec,
    round_buy_quantity as round_buy_quantity,
    round_sell_quantity as round_sell_quantity,
)
from data_gateway.gateway import gateway as gateway
from engine.builtin_portfolio_adapters import (
    BuiltinPortfolioEvaluator as BuiltinPortfolioEvaluator,
    compile_builtin_portfolio_spec as compile_builtin_portfolio_spec,
)
from engine.portfolio_backtester import (
    _apply_dsl_param_overrides as _apply_dsl_param_overrides,
    _apply_portfolio_constraints as _apply_portfolio_constraints,
    _clamp_weights_pct_to_policy as _clamp_weights_pct_to_policy,
    _collect_v2_intents_by_date as _collect_v2_intents_by_date,
    _is_causal_rebalance_day as _is_causal_rebalance_day,
    prepare_portfolio_data as prepare_portfolio_data,
    resolve_portfolio_constraint_spec as resolve_portfolio_constraint_spec,
    run_portfolio_backtest as run_portfolio_backtest,
)
from engine.risk_overlay import (
    RiskOverlayConfig as RiskOverlayConfig,
    apply_cash_parking_overlay as apply_cash_parking_overlay,
    apply_vol_target_overlay as apply_vol_target_overlay,
    compute_regime_scale as compute_regime_scale,
    evaluate_daily_position_stops as evaluate_daily_position_stops,
    overlay_extra_symbols as overlay_extra_symbols,
    parse_risk_overlay_config as parse_risk_overlay_config,
)
from engine.strategy_verdict import (
    evaluate_version_row as evaluate_version_row,
    evaluate_version_rows as evaluate_version_rows,
)
from engine.universe_scope import (
    MAX_SCOPE_LIMIT as MAX_SCOPE_LIMIT,
    SCOPE_MODE_FULL as SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED as SCOPE_MODE_LIMITED,
    resolve_universe_scope as resolve_universe_scope,
    scope_declaration_from_spec as scope_declaration_from_spec,
)
from models.engine_models import (
    EngineDeployment as EngineDeployment,
    EngineFormalSignal as EngineFormalSignal,
    EngineStrategyVersion as EngineStrategyVersion,
    EngineVirtualOrder as EngineVirtualOrder,
    EngineVirtualPosition as EngineVirtualPosition,
    EngineVirtualValuation as EngineVirtualValuation,
)
from quant_core.portfolio import NORMALIZATION_MODEL as NORMALIZATION_MODEL

from .runner_parts.common import (
    _SIGNAL_MARKET_TIMEZONE as _SIGNAL_MARKET_TIMEZONE,
    DEPLOYMENT_SCOPE_CEILING as DEPLOYMENT_SCOPE_CEILING,
    VALID_DEPLOYMENT_MODES as VALID_DEPLOYMENT_MODES,
    VALID_DEPLOYMENT_STATUSES as VALID_DEPLOYMENT_STATUSES,
    VALID_GUARDIAN_STATES as VALID_GUARDIAN_STATES,
    WEIGHT_CHANGE_THRESHOLD_PCT as WEIGHT_CHANGE_THRESHOLD_PCT,
    _add_calendar_days as _add_calendar_days,
    _iso_utc as _iso_utc,
    _parse_json as _parse_json,
    _utcnow_naive as _utcnow_naive,
    _validity_days_for_schedule as _validity_days_for_schedule,
    logger as logger,
)
from .runner_parts.deployments import (
    _deployment_config_matches_evidence as _deployment_config_matches_evidence,
    _runtime_execution_config_matches_evidence as _runtime_execution_config_matches_evidence,
    create_deployment as create_deployment,
    get_virtual_account_detail as get_virtual_account_detail,
    list_deployments as list_deployments,
    serialize_deployment as serialize_deployment,
    update_deployment as update_deployment,
)
from .runner_parts.guardian import (
    _evaluate_guardian as _evaluate_guardian,
    _update_posterior_outcomes_for_deployment as _update_posterior_outcomes_for_deployment,
    pd as pd,
)
from .runner_parts.ledger import list_formal_signals_ledger as list_formal_signals_ledger
from .runner_parts.lifecycle import (
    _deployment_state_allows_formal_signal as _deployment_state_allows_formal_signal,
    _signal_is_usable as _signal_is_usable,
    _signal_market_date as _signal_market_date,
    expire_overdue_signals as expire_overdue_signals,
    revoke_invalid_formal_signals as revoke_invalid_formal_signals,
)
from .runner_parts.market_data import (
    _fetch_bars_parallel as _fetch_bars_parallel,
    _frozen_universe_freshness_issues as _frozen_universe_freshness_issues,
    _resolve_frozen_scope as _resolve_frozen_scope,
)
from .runner_parts.replay import replay_deployment_parity as replay_deployment_parity
from .runner_parts.risk import (
    _deployment_risk_gate as _deployment_risk_gate,
    _deployment_risk_policy as _deployment_risk_policy,
    _same_day_bought_qty as _same_day_bought_qty,
)
from .runner_parts.signals import (
    build_construction_record as build_construction_record,
    build_signal_5part_detail as build_signal_5part_detail,
    serialize_formal_signal as serialize_formal_signal,
)
from .runner_parts.step import step_deployment as step_deployment
