"""Public edge snapshot builder and Cloudflare R2 publisher (Scheme A).

Exports strictly public-safe, desensitized payloads under `snapshots/edge/*.json`
so the Cloudflare Workers edge layer can serve instant read-only snapshots when
the local workstation / Cloudflare Named Tunnel is offline.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from storage.r2_client import R2StorageClient, r2_client

logger = logging.getLogger(__name__)

EDGE_SNAPSHOT_KEYS: Dict[str, str] = {
    "workbench/bootstrap": "snapshots/edge/workbench_bootstrap.json",
    "workbench/pulse": "snapshots/edge/workbench_pulse.json",
    "market/overview": "snapshots/edge/market_overview.json",
    "market/sectors:us": "snapshots/edge/sector_heatmap_us.json",
    "market/sectors:hk": "snapshots/edge/sector_heatmap_hk.json",
    "market/sectors:cn": "snapshots/edge/sector_heatmap_cn.json",
    "market/sectors:crypto": "snapshots/edge/sector_heatmap_crypto.json",
    "engine/autopilot/status": "snapshots/edge/autopilot_status.json",
    "reports/daily/latest": "snapshots/edge/daily_brief_latest.json",
    "engine/formal-signals": "snapshots/edge/formal_signals.json",
}

_FORBIDDEN_PRIVATE_KEYS = frozenset(
    {
        "recipients",
        "alert_email_to",
        "daily_report_recipients",
        "api_key",
        "secret",
        "password",
        "smtp_password",
        "resend_api_key",
        "local_session_token",
        "holdings",
        "orders",
        "watchlist",
        "watchlist_groups",
        "private_accounts",
        "broker_accounts",
        "local_path",
    }
)


def assert_no_private_data_in_snapshot(payload: Any) -> None:
    """Hard privacy guard ensuring public snapshots never contain private keys."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            if str(k).strip().lower() in _FORBIDDEN_PRIVATE_KEYS:
                raise ValueError(f"Forbidden private field detected in public snapshot: {k}")
            assert_no_private_data_in_snapshot(v)
    elif isinstance(payload, list):
        for item in payload:
            assert_no_private_data_in_snapshot(item)


def _strip_private_fields(obj: Any) -> Any:
    """Recursively remove known private credential/recipient fields before public R2 export."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).strip().lower() in _FORBIDDEN_PRIVATE_KEYS:
                continue
            cleaned[k] = _strip_private_fields(v)
        return cleaned
    if isinstance(obj, list):
        return [_strip_private_fields(item) for item in obj]
    return obj


def _safe_public_daily_brief_summary(*, db: Any = None) -> Dict[str, Any]:
    try:
        from sqlalchemy import func
        import database
        from models.signal import DailyBrief
        from services.report_delivery import ensure_daily_report_tables

        ensure_daily_report_tables()
        owns_session = db is None
        session = database.SessionLocal() if owns_session else db
        try:
            row = (
                session.query(
                    DailyBrief.date_str,
                    DailyBrief.generated_at,
                    DailyBrief.created_at,
                    func.substr(DailyBrief.full_markdown, 1, 4000),
                )
                .order_by(DailyBrief.date_str.desc())
                .first()
            )
        finally:
            if owns_session:
                session.close()
        if row is None:
            return {"available": False, "items": []}
        date_str, generated_at, created_at, md_excerpt = row
        gen_dt = generated_at or created_at
        summary = {
            "available": True,
            "report_date": str(date_str or "").strip(),
            "title": f"{str(date_str or '').strip()} 每日投研简报",
            "generated_at": gen_dt.isoformat() if gen_dt is not None else None,
            "summary_markdown": str(md_excerpt or ""),
            "delivery_status": "IN_APP_ONLY",
        }
        return _strip_private_fields(summary)
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public daily brief summary unavailable for edge snapshot: %s", exc)
        return {"available": False, "items": []}


def _safe_public_formal_signals(limit: int = 20, *, db: Any = None) -> Dict[str, Any]:
    try:
        from engine.deployments.deployment_runner import list_formal_signals_ledger

        payload = list_formal_signals_ledger(limit=limit, db=db)
        if isinstance(payload, dict):
            return _strip_private_fields(payload)
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public formal signals unavailable for edge snapshot: %s", exc)
    return {"items": [], "count": 0}


def _safe_public_autopilot_status(
    *,
    db: Any = None,
    ledger_out: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    try:
        from engine.autopilot import get_shadow_autopilot_status

        payload = get_shadow_autopilot_status(
            ensure_fleet=False,
            include_email_status=False,
            db=db,
            ledger_out=ledger_out,
        )
        if isinstance(payload, dict):
            sanitized = _strip_private_fields(payload)
            if isinstance(sanitized.get("email_status"), dict):
                sanitized["email_status"] = {
                    "configured": bool(sanitized["email_status"].get("configured")),
                    "delivery_mode": "IN_APP_SNAPSHOT",
                }
            return sanitized
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public autopilot status unavailable for edge snapshot: %s", exc)
    return {"deployments": [], "available": False}


def _derive_market_overview_from_pulse(pulse: Dict[str, Any], now_iso: str) -> Optional[Dict[str, Any]]:
    """Derive public market_overview directly from pulse benchmarks to avoid duplicate quote fetches."""
    us_cards = ((pulse.get("markets") or {}).get("us")) or []
    by_sym = {
        str(c.get("symbol") or "").upper(): c
        for c in us_cards
        if isinstance(c, dict) and c.get("symbol")
    }
    required = ("SPY", "QQQ", "DIA", "^VIX")
    if not all(sym in by_sym for sym in required):
        return None
    indices = {sym: dict(by_sym[sym]) for sym in required}
    return {
        "indices": indices,
        "sessions": list(pulse.get("all_sessions") or pulse.get("sessions") or []),
        "market_regime": pulse.get("market_regime"),
        "vix_level": pulse.get("vix_level"),
        "vix_available": bool(pulse.get("vix_available")),
        "timestamp": now_iso,
    }


def build_public_workbench_bootstrap(refresh: bool = False) -> Dict[str, Any]:
    """Build a single aggregated public-safe workbench payload to minimize edge invocations."""
    import database
    from data_gateway.gateway import gateway
    from intelligence.workbench_service import (
        DEFAULT_STARTER_WATCHLIST,
        _load_earnings_radar,
        get_workbench_pulse,
    )

    use_cache = not refresh and not os.environ.get("PYTEST_CURRENT_TEST")
    cache_key = "workbench_bootstrap:public"
    if use_cache:
        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            return dict(cached)

    now_iso = datetime.now(timezone.utc).isoformat()
    # 公开快照的雷达范围用系统目录，不读取、也不冒充任何访客的「我的自选」。
    public_radar_syms = list(
        dict.fromkeys(
            str(it.get("canonical_symbol") or it.get("symbol") or "").strip().upper()
            for it in DEFAULT_STARTER_WATCHLIST
            if isinstance(it, dict) and not it.get("pending")
        )
    )[:120]
    public_radar_syms = [sym for sym in public_radar_syms if sym]

    def _load_bootstrap_pg_single_roundtrip() -> Optional[tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]]:
        """Fetch daily_brief + earnings + autopilot + formal_signals in ONE compact PostgreSQL SQL CTE."""
        if getattr(database.engine.dialect, "name", "") != "postgresql":
            return None
        try:
            import json as _json
            from types import SimpleNamespace
            from engine.autopilot import _fast_fx_rates_to_usd_and_cny, _infer_deployment_currency
            from engine.deployments.deployment_runner import (
                _signal_market_date,
                serialize_deployment,
                serialize_formal_signal,
            )

            now_dt = datetime.now(timezone.utc)
            fx = _fast_fx_rates_to_usd_and_cny()
            usd_cny = float(fx["USD_CNY"])
            today_us = _signal_market_date("US", now_dt).isoformat()
            today_hk = _signal_market_date("HK", now_dt).isoformat()
            today_cn = _signal_market_date("CN", now_dt).isoformat()
            today_crypto = _signal_market_date("CRYPTO", now_dt).isoformat()

            sql_str = """
                WITH latest_brief AS (
                    SELECT date_str, COALESCE(generated_at, created_at) AS gen_dt,
                           substr(full_markdown, 1, 4000) AS md_excerpt
                    FROM daily_briefs
                    ORDER BY date_str DESC
                    LIMIT 1
                ),
                earns AS (
                    SELECT COALESCE(
                        json_agg(
                            json_build_array(symbol, name, market, next_earnings_days, fetched_at)
                        ),
                        '[]'::json
                    )::text AS earnings_json
                    FROM fundamentals_snapshots
                    WHERE symbol = ANY(:syms)
                ),
                active_deps AS (
                    SELECT d.id, d.name_zh, d.version_id, d.mode, d.universe_ref,
                           d.benchmark_symbol, d.timeframe, d.initial_capital,
                           d.cash, d.current_equity, d.peak_equity, d.max_drawdown_pct,
                           d.max_allowed_dd_pct, d.realistic_costs, d.status,
                           d.guardian_state, d.guardian_reason_zh, d.last_watermark_date,
                           d.total_evaluations, d.total_signals, d.total_virtual_trades,
                           d.last_evaluated_at, d.last_summary_zh, d.consecutive_elim_days,
                           d.last_elim_check_date, d.is_archived, d.created_at, d.updated_at,
                           v.version_tag AS v_version_tag,
                           v.name_zh AS v_name_zh,
                           v.verdict AS v_verdict,
                           v.code_hash AS v_code_hash,
                           v.kind AS v_kind,
                           CASE WHEN v.metrics_oos_json IS NOT NULL THEN
                               json_build_object(
                                   'total_return_pct', (v.metrics_oos_json::jsonb)->'total_return_pct',
                                   'sharpe_ratio', (v.metrics_oos_json::jsonb)->'sharpe_ratio',
                                   'max_drawdown_pct', (v.metrics_oos_json::jsonb)->'max_drawdown_pct'
                               )
                           ELSE NULL END AS v_metrics_oos_obj,
                           CASE WHEN v.metrics_holdout_json IS NOT NULL THEN
                               json_build_object(
                                   'total_return_pct', (v.metrics_holdout_json::jsonb)->'total_return_pct',
                                   'sharpe_ratio', (v.metrics_holdout_json::jsonb)->'sharpe_ratio'
                               )
                           ELSE NULL END AS v_metrics_holdout_obj
                    FROM engine_deployments d
                    LEFT JOIN engine_strategy_versions v ON v.id = d.version_id
                    WHERE d.is_archived = false
                    ORDER BY d.id ASC
                ),
                dep_ccy AS (
                    SELECT id, COALESCE(initial_capital, 0.0)::double precision AS init_cap,
                           CASE
                               WHEN LOWER(TRIM(COALESCE(universe_ref, ''))) = 'pool:cn'
                                    OR UPPER(TRIM(COALESCE(benchmark_symbol, ''))) ~ '[.](SH|SZ|BJ|SS)$'
                               THEN CAST(:cny_to_usd AS double precision)
                               WHEN LOWER(TRIM(COALESCE(universe_ref, ''))) = 'pool:hk'
                                    OR UPPER(TRIM(COALESCE(benchmark_symbol, ''))) ~ '[.]HK$'
                               THEN CAST(:hkd_to_usd AS double precision)
                               ELSE 1.0::double precision
                           END AS to_usd
                    FROM active_deps
                ),
                vals_dedup AS (
                    SELECT DISTINCT ON (v.deployment_id, TRIM(v.bar_date))
                           v.deployment_id, TRIM(v.bar_date) AS bar_date,
                           COALESCE(v.equity, 0.0)::double precision AS equity
                    FROM engine_virtual_valuations v
                    INNER JOIN dep_ccy dc ON dc.id = v.deployment_id
                    WHERE NULLIF(TRIM(COALESCE(v.bar_date, '')), '') IS NOT NULL
                    ORDER BY v.deployment_id, TRIM(v.bar_date), v.id DESC
                ),
                val_dates AS (
                    SELECT DISTINCT bar_date FROM vals_dedup ORDER BY bar_date ASC
                ),
                daily_totals AS (
                    SELECT vd.bar_date,
                           SUM(
                               COALESCE(
                                   (SELECT ve.equity FROM vals_dedup ve
                                    WHERE ve.deployment_id = dc.id AND ve.bar_date <= vd.bar_date
                                    ORDER BY ve.bar_date DESC LIMIT 1),
                                   dc.init_cap
                               ) * dc.to_usd
                           ) AS tot_u
                    FROM val_dates vd
                    CROSS JOIN dep_ccy dc
                    GROUP BY vd.bar_date
                ),
                dd_calc AS (
                    SELECT
                        CASE WHEN (SELECT COUNT(*) FROM val_dates) < 2 THEN NULL
                        ELSE ROUND(
                            COALESCE(
                                (SELECT MAX(
                                    CASE WHEN peak_u > 0 THEN GREATEST(0.0, ((peak_u - tot_u) / peak_u) * 100.0) ELSE 0.0 END
                                ) FROM (
                                    SELECT tot_u,
                                           GREATEST(
                                               COALESCE((SELECT SUM(init_cap * to_usd) FROM dep_ccy), 0.0),
                                               MAX(tot_u) OVER (ORDER BY bar_date ASC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                                           ) AS peak_u
                                    FROM daily_totals
                                ) sub),
                                0.0
                            )::numeric,
                            2
                        )::double precision
                        END AS portfolio_dd
                ),
                rec_orders AS (
                    SELECT id, order_uid, deployment_id, symbol, market, side,
                           signal_bar_date, filled_bar_date, target_weight_pct,
                           filled_qty, reference_close_price, fill_price,
                           notional, realized_pnl, status, reason_zh
                    FROM engine_virtual_orders
                    ORDER BY id DESC
                    LIMIT 15
                ),
                top_sigs AS (
                    SELECT id, signal_uid, deployment_id, version_id, version_tag,
                           strategy_name_zh, classification, symbol, symbol_name,
                           market, timeframe, bar_date, valid_until_date, action,
                           prev_weight_pct, target_weight_pct, reference_price,
                           price_kind, invalidation_price, data_quality,
                           opportunity_status, execution_status, delivery_status,
                           outcome_status, entry_eval_price, ret_1d_pct, ret_5d_pct,
                           ret_20d_pct, mfe_20d_pct, mae_20d_pct, reason_zh,
                           CASE WHEN detail_json IS NOT NULL THEN
                               json_build_object(
                                   'estimated_qty', (detail_json::jsonb)->'estimated_qty',
                                   'estimated_notional', (detail_json::jsonb)->'estimated_notional'
                               )
                           ELSE NULL END AS detail_obj,
                           created_at, updated_at
                    FROM engine_formal_signals
                    ORDER BY bar_date DESC, id DESC
                    LIMIT 20
                ),
                sig_classified AS (
                    SELECT
                        UPPER(COALESCE(opportunity_status, '')) AS st,
                        classification,
                        LEFT(COALESCE(bar_date, ''), 10) AS bd,
                        LEFT(COALESCE(valid_until_date, ''), 10) AS vu,
                        CASE UPPER(TRIM(COALESCE(market, 'US')))
                            WHEN 'HK' THEN :today_hk
                            WHEN 'CN' THEN :today_cn
                            WHEN 'CRYPTO' THEN :today_crypto
                            ELSE :today_us
                        END AS local_today
                    FROM engine_formal_signals
                ),
                sig_agg AS (
                    SELECT json_build_array(
                        COUNT(*)::int,
                        COUNT(*) FILTER (WHERE st IN ('NEW', 'ACTIVE') AND vu ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND vu >= local_today AND classification = 'FORMAL')::int,
                        COUNT(*) FILTER (WHERE st IN ('NEW', 'ACTIVE') AND vu ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND vu >= local_today AND classification = 'RESEARCH_OBSERVE')::int,
                        COUNT(*) FILTER (WHERE st IN ('NEW', 'ACTIVE') AND vu ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND vu >= local_today AND bd = local_today)::int,
                        COUNT(*) FILTER (WHERE st IN ('NEW', 'ACTIVE') AND vu ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND vu >= local_today)::int,
                        COUNT(*) FILTER (WHERE st IN ('NEW', 'ACTIVE') AND (vu !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' OR vu < local_today))::int,
                        COUNT(*) FILTER (WHERE st = 'NEW')::int,
                        COUNT(*) FILTER (WHERE st = 'ACTIVE')::int,
                        COUNT(*) FILTER (WHERE st = 'EXPIRED')::int,
                        COUNT(*) FILTER (WHERE st = 'SUPERSEDED')::int,
                        COUNT(*) FILTER (WHERE st = 'REVOKED')::int
                    )::text AS agg_json
                    FROM sig_classified
                )
                SELECT
                    (SELECT date_str FROM latest_brief),
                    (SELECT gen_dt FROM latest_brief),
                    (SELECT md_excerpt FROM latest_brief),
                    (SELECT earnings_json FROM earns),
                    COALESCE((
                        SELECT json_agg(json_build_array(
                            id, name_zh, version_id, mode, universe_ref, benchmark_symbol, timeframe,
                            initial_capital, cash, current_equity, peak_equity, max_drawdown_pct,
                            max_allowed_dd_pct, realistic_costs, status, guardian_state,
                            guardian_reason_zh, last_watermark_date, total_evaluations, total_signals,
                            total_virtual_trades, last_evaluated_at, last_summary_zh, consecutive_elim_days,
                            last_elim_check_date, is_archived, created_at, updated_at,
                            v_version_tag, v_name_zh, v_verdict, v_code_hash, v_kind,
                            v_metrics_oos_obj, v_metrics_holdout_obj
                        )) FROM active_deps
                    ), '[]'::json)::text,
                    (SELECT portfolio_dd FROM dd_calc),
                    (SELECT COUNT(*)::int FROM engine_formal_signals WHERE execution_status = 'VIRTUAL_REJECTED'),
                    (SELECT COUNT(*)::int FROM engine_virtual_orders WHERE status = 'FILLED'),
                    COALESCE((
                        SELECT json_agg(json_build_array(
                            id, order_uid, deployment_id, symbol, market, side,
                            signal_bar_date, filled_bar_date, target_weight_pct,
                            filled_qty, reference_close_price, fill_price,
                            notional, realized_pnl, status, reason_zh
                        )) FROM rec_orders
                    ), '[]'::json)::text,
                    COALESCE((
                        SELECT json_agg(json_build_array(
                            id, signal_uid, deployment_id, version_id, version_tag,
                            strategy_name_zh, classification, symbol, symbol_name,
                            market, timeframe, bar_date, valid_until_date, action,
                            prev_weight_pct, target_weight_pct, reference_price,
                            price_kind, invalidation_price, data_quality,
                            opportunity_status, execution_status, delivery_status,
                            outcome_status, entry_eval_price, ret_1d_pct, ret_5d_pct,
                            ret_20d_pct, mfe_20d_pct, mae_20d_pct, reason_zh,
                            detail_obj, created_at, updated_at
                        )) FROM top_sigs
                    ), '[]'::json)::text,
                    (SELECT agg_json FROM sig_agg)
                """
            row = database.execute_pg_readonly_fetchone(
                sql_str,
                {
                    "syms": list(public_radar_syms),
                    "cny_to_usd": float(fx.get("CNY_TO_USD", 1.0 / 7.20)),
                    "hkd_to_usd": float(fx.get("HKD_TO_USD", 0.128205)),
                    "today_us": today_us,
                    "today_hk": today_hk,
                    "today_cn": today_cn,
                    "today_crypto": today_crypto,
                },
            )
            if row is None:
                return None

            (
                date_str,
                gen_dt,
                md_excerpt,
                earnings_json,
                deps_json,
                portfolio_dd_val,
                rejected_cnt,
                filled_cnt,
                orders_json,
                sigs_json,
                sig_agg_json,
            ) = row

            def _parse_dt(val: Any) -> Optional[datetime]:
                if val is None or isinstance(val, datetime):
                    return val
                if isinstance(val, str) and val:
                    try:
                        return datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)
                    except ValueError:
                        return None
                return None

            # 1. Daily brief summary
            if date_str:
                brief_res = _strip_private_fields(
                    {
                        "available": True,
                        "report_date": str(date_str).strip(),
                        "title": f"{str(date_str).strip()} 每日投研简报",
                        "generated_at": gen_dt.isoformat() if gen_dt is not None else None,
                        "summary_markdown": str(md_excerpt or ""),
                        "delivery_status": "IN_APP_ONLY",
                    }
                )
            else:
                brief_res = {"available": False, "items": []}

            # 2. Earnings radar (positional array: symbol, name, market, next_earnings_days, fetched_at)
            by_sym = {
                str(e[0] or ""): e
                for e in _json.loads(earnings_json or "[]")
                if isinstance(e, list) and len(e) >= 5 and e[0]
            }
            upcoming: List[Dict[str, Any]] = []
            undisclosed: List[str] = []
            for sym in public_radar_syms:
                rec = by_sym.get(sym)
                days = rec[3] if rec is not None else None
                if isinstance(days, int) and 0 <= days <= 180:
                    fetched_raw = rec[4]
                    as_of_iso = (
                        fetched_raw
                        if (isinstance(fetched_raw, str) and ("+" in fetched_raw or fetched_raw.endswith("Z")))
                        else (f"{fetched_raw}+00:00" if isinstance(fetched_raw, str) and fetched_raw else None)
                    )
                    upcoming.append(
                        {
                            "symbol": sym,
                            "name": rec[1] or sym,
                            "market": rec[2] or "us_equity",
                            "next_earnings_days": days,
                            "in_portfolio": False,
                            "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                            "as_of": as_of_iso,
                        }
                    )
                else:
                    undisclosed.append(sym)
            upcoming.sort(key=lambda x: x["next_earnings_days"])
            earnings_obj = {
                "upcoming": upcoming,
                "undisclosed_symbols": undisclosed,
                "undisclosed_count": len(undisclosed),
            }

            # 3. Deployments & SQL-computed merged drawdown
            dep_objs: List[Any] = []
            vers_map: Dict[int, Any] = {}
            deps_map: Dict[int, Any] = {}
            dep_items: List[Dict[str, Any]] = []
            total_init_usd = 0.0
            total_eq_usd = 0.0

            for rd in _json.loads(deps_json or "[]"):
                if not isinstance(rd, list) or len(rd) < 35:
                    continue
                d_obj = SimpleNamespace(
                    id=rd[0],
                    name_zh=rd[1],
                    version_id=rd[2],
                    mode=rd[3],
                    universe_ref=rd[4],
                    benchmark_symbol=rd[5],
                    timeframe=rd[6],
                    initial_capital=float(rd[7] or 0.0),
                    cash=float(rd[8] or 0.0),
                    current_equity=float(rd[9] or 0.0),
                    peak_equity=float(rd[10] or 0.0),
                    max_drawdown_pct=float(rd[11] or 0.0),
                    max_allowed_dd_pct=float(rd[12] or 20.0),
                    realistic_costs=bool(True if rd[13] is None else rd[13]),
                    status=rd[14],
                    guardian_state=rd[15],
                    guardian_reason_zh=rd[16],
                    last_watermark_date=rd[17],
                    total_evaluations=int(rd[18] or 0),
                    total_signals=int(rd[19] or 0),
                    total_virtual_trades=int(rd[20] or 0),
                    last_evaluated_at=_parse_dt(rd[21]),
                    last_summary_zh=rd[22],
                    consecutive_elim_days=int(rd[23] or 0),
                    last_elim_check_date=rd[24],
                    is_archived=bool(rd[25] or False),
                    created_at=_parse_dt(rd[26]),
                    updated_at=_parse_dt(rd[27]),
                )
                v_obj = (
                    SimpleNamespace(
                        id=d_obj.version_id,
                        version_tag=rd[28],
                        name_zh=rd[29] or d_obj.name_zh,
                        verdict=rd[30],
                        code_hash=rd[31] or "",
                        kind=rd[32],
                        metrics_oos_json=_json.dumps(rd[33]) if rd[33] is not None else None,
                        metrics_holdout_json=_json.dumps(rd[34]) if rd[34] is not None else None,
                    )
                    if rd[28] is not None
                    else None
                )
                dep_objs.append(d_obj)
                deps_map[int(d_obj.id)] = d_obj
                if v_obj is not None:
                    vers_map[int(d_obj.version_id)] = v_obj
                ser = serialize_deployment(d_obj, v_obj)
                ccy = _infer_deployment_currency(d_obj.universe_ref, d_obj.benchmark_symbol)
                to_usd = float(fx.get(f"{ccy}_TO_USD", 1.0))
                ser["account_currency"] = ccy
                ser["equity_usd"] = round(d_obj.current_equity * to_usd, 2)
                ser["equity_cny"] = round(d_obj.current_equity * to_usd * usd_cny, 2)
                dep_items.append(ser)
                total_init_usd += d_obj.initial_capital * to_usd
                total_eq_usd += d_obj.current_equity * to_usd

            portfolio_dd: Optional[float] = (
                round(float(portfolio_dd_val), 2) if portfolio_dd_val is not None else None
            )

            # 4. Formal signals ledger & SQL-aggregated counts
            agg = _json.loads(sig_agg_json or "[0,0,0,0,0,0,0,0,0,0,0]")
            (
                scope_total_count,
                formal_active,
                research_active,
                new_today,
                usable_now,
                stale_active,
                cnt_new,
                cnt_active,
                cnt_expired,
                cnt_superseded,
                cnt_revoked,
            ) = [int(x or 0) for x in agg[:11]]
            lifecycle_counts = {
                "NEW": cnt_new,
                "ACTIVE": cnt_active,
                "EXPIRED": cnt_expired + stale_active,
                "SUPERSEDED": cnt_superseded,
                "REVOKED": cnt_revoked,
            }
            expiry_counts = {
                "ACTIVE_OR_NEW": formal_active + research_active,
                "NEW": lifecycle_counts["NEW"],
                "ACTIVE": lifecycle_counts["ACTIVE"],
                "EXPIRED": lifecycle_counts["EXPIRED"],
                "SUPERSEDED": lifecycle_counts["SUPERSEDED"],
                "REVOKED": lifecycle_counts["REVOKED"],
            }
            sig_objs = []
            for rs in _json.loads(sigs_json or "[]"):
                if not isinstance(rs, list) or len(rs) < 34:
                    continue
                sig_objs.append(
                    SimpleNamespace(
                        id=rs[0],
                        signal_uid=rs[1],
                        deployment_id=rs[2],
                        version_id=rs[3],
                        version_tag=rs[4],
                        strategy_name_zh=rs[5],
                        classification=rs[6],
                        symbol=rs[7],
                        symbol_name=rs[8],
                        market=rs[9],
                        timeframe=rs[10],
                        bar_date=rs[11],
                        valid_until_date=rs[12],
                        action=rs[13],
                        prev_weight_pct=rs[14],
                        target_weight_pct=rs[15],
                        reference_price=rs[16],
                        price_kind=rs[17],
                        invalidation_price=rs[18],
                        data_quality=rs[19],
                        opportunity_status=rs[20],
                        execution_status=rs[21],
                        delivery_status=rs[22],
                        outcome_status=rs[23],
                        entry_eval_price=rs[24],
                        ret_1d_pct=rs[25],
                        ret_5d_pct=rs[26],
                        ret_20d_pct=rs[27],
                        mfe_20d_pct=rs[28],
                        mae_20d_pct=rs[29],
                        reason_zh=rs[30],
                        detail_json=_json.dumps(rs[31]) if rs[31] is not None else None,
                        created_at=_parse_dt(rs[32]),
                        updated_at=_parse_dt(rs[33]),
                    )
                )
            eval_5d = [float(s.ret_5d_pct) for s in sig_objs if s.ret_5d_pct is not None]
            eval_20d = [float(s.ret_20d_pct) for s in sig_objs if s.ret_20d_pct is not None]
            win_5d = round((sum(1 for x in eval_5d if x > 0) / len(eval_5d)) * 100.0, 1) if eval_5d else None
            win_20d = round((sum(1 for x in eval_20d if x > 0) / len(eval_20d)) * 100.0, 1) if eval_20d else None
            sig_items = [
                serialize_formal_signal(s, vers_map.get(s.version_id), deps_map.get(s.deployment_id))
                for s in sig_objs
            ]
            ledger_res = _strip_private_fields(
                {
                    "count": len(sig_items),
                    "scope_total_count": int(scope_total_count),
                    "formal_active_count": int(formal_active),
                    "research_active_count": int(research_active),
                    "today_new_count": int(new_today),
                    "valid_now_count": int(usable_now),
                    "expired_count": int(expiry_counts["EXPIRED"]),
                    "lifecycle_counts": expiry_counts,
                    "status_counts": lifecycle_counts,
                    "stale_active_reclassified_expired": int(stale_active),
                    "as_of": now_dt.isoformat(),
                    "timezone_policy_zh": "按每条信号所属市场的交易日历日期判断今日新增与有效期；加密按 UTC 24×7。",
                    "posterior_stats": {
                        "evaluated_5d_count": len(eval_5d),
                        "win_rate_5d_pct": win_5d,
                        "avg_ret_5d_pct": round(sum(eval_5d) / len(eval_5d), 2) if eval_5d else None,
                        "evaluated_20d_count": len(eval_20d),
                        "win_rate_20d_pct": win_20d,
                        "avg_ret_20d_pct": round(sum(eval_20d) / len(eval_20d), 2) if eval_20d else None,
                    },
                    "items": sig_items,
                }
            )

            # 5. Autopilot summary payload (positional orders array)
            dep_name_map = {int(d.id): d.name_zh for d in dep_objs}
            recent_orders = [
                {
                    "id": o[0],
                    "order_uid": o[1],
                    "deployment_id": o[2],
                    "deployment_name_zh": dep_name_map.get(int(o[2] or 0), f"模拟策略 #{o[2]}"),
                    "symbol": o[3],
                    "market": o[4],
                    "side": o[5],
                    "signal_bar_date": o[6],
                    "filled_bar_date": o[7],
                    "target_weight_pct": round(float(o[8] or 0.0), 2),
                    "filled_qty": round(float(o[9] or 0.0), 4),
                    "reference_close_price": round(float(o[10] or 0.0), 4),
                    "fill_price": round(float(o[11]), 4) if o[11] is not None else None,
                    "notional": round(float(o[12] or 0.0), 2),
                    "realized_pnl": round(float(o[13]), 2) if o[13] is not None else None,
                    "status": o[14],
                    "reason_zh": o[15],
                }
                for o in _json.loads(orders_json or "[]")
                if isinstance(o, list) and len(o) >= 16
            ]
            total_pnl_usd = total_eq_usd - total_init_usd
            total_ret_pct = ((total_eq_usd / total_init_usd) - 1.0) * 100.0 if total_init_usd > 0 else 0.0
            total_init_cny = total_init_usd * usd_cny
            total_eq_cny = total_eq_usd * usd_cny
            total_pnl_cny = total_pnl_usd * usd_cny
            worst_dd = max((float(d.max_drawdown_pct or 0.0) for d in dep_objs), default=0.0)
            total_trades = sum(int(d.total_virtual_trades or 0) for d in dep_objs)
            running_cnt = sum(1 for d in dep_objs if d.status == "RUNNING")
            paused_cnt = sum(1 for d in dep_objs if d.status != "RUNNING")
            guardian_alerts = sum(1 for d in dep_objs if d.guardian_state in ("WATCH", "PAUSED_BY_GUARDIAN"))
            latest_eval_dt = max((d.last_evaluated_at for d in dep_objs if d.last_evaluated_at is not None), default=None)
            latest_watermark = max((d.last_watermark_date for d in dep_objs if d.last_watermark_date), default=None)
            active_cnt = formal_active + research_active
            dd_phrase = (
                f"组合最大回撤 -{portfolio_dd:.1f}%（单策略最深回撤 -{worst_dd:.1f}%）"
                if portfolio_dd is not None
                else f"单策略最深回撤 -{worst_dd:.1f}%"
            )
            if total_trades > 0:
                headline = (
                    f"模拟交易（影子盘）已运行 {running_cnt}/{len(dep_items)} 套跨市场策略，"
                    f"折合总资产 ${total_eq_usd:,.0f}（约 ¥{total_eq_cny:,.0f}，累计收益 {total_ret_pct:+.2f}%，{dd_phrase}），"
                    f"累计模拟成交 {total_trades} 笔，正式策略信号 {formal_active} 条、研究观察 {research_active} 条、风控拦截 {int(rejected_cnt or 0)} 条。实盘通道保持安全锁定。"
                )
            else:
                headline = (
                    f"已就绪 {running_cnt} 套跨市场模拟策略（总折合 ${total_init_usd:,.0f} / ¥{total_init_cny:,.0f}），"
                    "内置大盘弱势减仓保护与单票波动止损止盈；管理员可手动推演或由后台定时自动更新。"
                )
            autopilot_res = _strip_private_fields(
                {
                    "autopilot_enabled": True,
                    "default_execution_mode": "VIRTUAL_PAPER",
                    "live_trading_locked": True,
                    "live_trading_note_zh": "当前系统默认运行虚拟模拟交易（影子盘，零真金风险），真实资金券商通道严格锁定；公开研究数据无需登录即可浏览。",
                    "fleet_count": len(dep_items),
                    "running_count": running_cnt,
                    "paused_count": paused_cnt,
                    "guardian_alert_count": guardian_alerts,
                    "usd_cny_rate": usd_cny,
                    "fx_source": fx["fx_source"],
                    "fx_updated_at": fx["fx_updated_at"],
                    "total_initial_capital": round(total_init_usd, 2),
                    "total_equity": round(total_eq_usd, 2),
                    "total_pnl": round(total_pnl_usd, 2),
                    "total_initial_capital_cny": round(total_init_cny, 2),
                    "total_equity_cny": round(total_eq_cny, 2),
                    "total_pnl_cny": round(total_pnl_cny, 2),
                    "total_return_pct": round(total_ret_pct, 2),
                    "worst_drawdown_pct": round(worst_dd, 2),
                    "portfolio_max_drawdown_pct": portfolio_dd,
                    "total_virtual_trades": total_trades,
                    "active_opportunities_count": active_cnt,
                    "formal_active_count": formal_active,
                    "research_active_count": research_active,
                    "rejected_orders_count": int(rejected_cnt or 0),
                    "filled_orders_count": int(filled_cnt or 0),
                    "latest_watermark_date": latest_watermark,
                    "last_evaluated_at": latest_eval_dt.replace(tzinfo=timezone.utc).isoformat() if latest_eval_dt else None,
                    "posterior_stats": ledger_res.get("posterior_stats") or {},
                    "email_status": {"configured": False, "delivery_mode": "IN_APP_SNAPSHOT"},
                    "headline_plain_zh": headline,
                    "deployments": dep_items,
                    "recent_signals": sig_items[:12],
                    "recent_orders": recent_orders,
                }
            )
            return brief_res, autopilot_res, ledger_res, earnings_obj
        except Exception as exc:
            logger.debug("PG single-roundtrip bootstrap fallback: %s", exc)
            return None

    def _call_with_supported_kwargs(fn: Any, **kwargs: Any) -> Any:
        import inspect

        try:
            sig = inspect.signature(fn)
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            if has_var_kw:
                return fn(**kwargs)
            filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
            return fn(**filtered)
        except (TypeError, ValueError):
            return fn()

    def _run_single_session_db_bundle() -> tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        single_res = _load_bootstrap_pg_single_roundtrip()
        if single_res is not None:
            return single_res
        shared_ledger: Dict[str, Any] = {}
        with database.SessionLocal() as db:
            brief = _call_with_supported_kwargs(_safe_public_daily_brief_summary, db=db)
            autopilot_res = _call_with_supported_kwargs(
                _safe_public_autopilot_status,
                db=db,
                ledger_out=shared_ledger,
            )
            signals_res = (
                _strip_private_fields(shared_ledger)
                if shared_ledger
                else _call_with_supported_kwargs(_safe_public_formal_signals, limit=20, db=db)
            )
            earnings_res = _load_earnings_radar(public_radar_syms, {}, db=db)
        return brief, autopilot_res, signals_res, earnings_res

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_pulse = pool.submit(
            lambda: _strip_private_fields(
                _call_with_supported_kwargs(
                    get_workbench_pulse,
                    refresh=refresh,
                    public_only=True,
                    skip_earnings_db=True,
                )
            )
        )
        f_db = pool.submit(_run_single_session_db_bundle)
        pulse = f_pulse.result()
        daily_brief, autopilot, formal_signals, earnings_res = f_db.result()

    if isinstance(pulse, dict) and isinstance(earnings_res, dict):
        pulse["earnings_radar"] = earnings_res

    derived_overview = _derive_market_overview_from_pulse(pulse, now_iso) if isinstance(pulse, dict) else None
    overview = (
        _strip_private_fields(derived_overview)
        if derived_overview is not None
        else _strip_private_fields(gateway.get_market_overview())
    )

    payload = {
        "as_of": now_iso,
        "generated_at": now_iso,
        "edge_snapshot": False,
        "source_mode": "LIVE_AGGREGATED",
        "workbench_pulse": pulse,
        "market_overview": overview,
        "autopilot_status": autopilot,
        "daily_brief_latest": daily_brief,
        "formal_signals": formal_signals,
    }
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        gateway.cache.set(cache_key, payload, ttl_seconds=30)
    return payload


def publish_edge_snapshots_to_r2(
    storage: Optional[R2StorageClient] = None,
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Publish desensitized public snapshots to Cloudflare R2 (or local r2_local fallback)."""
    client = storage or r2_client
    generated_at = datetime.now(timezone.utc).isoformat()
    bootstrap = build_public_workbench_bootstrap(refresh=refresh)

    def _mark_snapshot(payload: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(_strip_private_fields(payload))
        out["edge_snapshot"] = True
        out["offline_snapshot"] = True
        out["snapshot_status"] = "STALE_SNAPSHOT"
        out["quality_status"] = "STALE"
        out["stale_notice_zh"] = "本地计算服务已断开，当前展示最近一次公开市场快照，数据可能已过期。"
        out["snapshot_generated_at"] = generated_at
        assert_no_private_data_in_snapshot(out)
        return out

    sector_snapshots: Dict[str, Dict[str, Any]] = {}
    try:
        from api.market import get_sector_heatmap

        for mkt in ("us", "hk", "cn", "crypto"):
            sector_snapshots[EDGE_SNAPSHOT_KEYS[f"market/sectors:{mkt}"]] = _mark_snapshot(
                get_sector_heatmap(period="1d", refresh=refresh, market=mkt)
            )
    except Exception as exc:
        logger.debug("Public per-market sector snapshot skipped: %s", exc)

    artifacts: Dict[str, Dict[str, Any]] = {
        EDGE_SNAPSHOT_KEYS["workbench/bootstrap"]: _mark_snapshot(
            {**bootstrap, "source_mode": "EDGE_R2_SNAPSHOT"}
        ),
        EDGE_SNAPSHOT_KEYS["workbench/pulse"]: _mark_snapshot(
            bootstrap.get("workbench_pulse") or {}
        ),
        EDGE_SNAPSHOT_KEYS["market/overview"]: _mark_snapshot(
            bootstrap.get("market_overview") or {}
        ),
        EDGE_SNAPSHOT_KEYS["engine/autopilot/status"]: _mark_snapshot(
            bootstrap.get("autopilot_status") or {}
        ),
        EDGE_SNAPSHOT_KEYS["reports/daily/latest"]: _mark_snapshot(
            bootstrap.get("daily_brief_latest") or {}
        ),
        EDGE_SNAPSHOT_KEYS["engine/formal-signals"]: _mark_snapshot(
            bootstrap.get("formal_signals") or {}
        ),
        **sector_snapshots,
    }

    written: List[Dict[str, Any]] = []
    for key, body in artifacts.items():
        meta = client.put_json(key, body)
        written.append(meta)

    return {
        "status": "OK",
        "backend": client.backend_name,
        "generated_at": generated_at,
        "count": len(written),
        "keys": [item.get("key") for item in written],
        "artifacts": written,
    }
