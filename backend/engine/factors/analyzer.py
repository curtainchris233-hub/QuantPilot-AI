"""Clean-room Cross-Sectional Factor Analyzer & Research Trial Anti-Pollution Ledger (V5.2).

Implements Manual §9.3, §10.2–10.4, §15.1 & Hard Contracts C01/C04/C06/C11/C15:
1. Daily cross-sectional coverage, winsorized dispersion, and strict NaN exclusion (never 0-imputed).
2. Point-in-Time (PIT) fundamental as-of alignment (`filing_date <= bar_date`); refuses to smear
   static today-only snapshots into historical IC backtests.
3. Daily cross-sectional Spearman Rank IC, ICIR, t-stat, positive IC hit rate, and multi-horizon
   decay profile (`1d`, `5d`, `10d`, `20d`) measured from executable `NEXT_OPEN` (`open[t+1] -> close[t+h]`).
4. Quantile bucket portfolios (`Q1`..`QK`) rebalanced at `NEXT_OPEN` with realistic market transaction
   costs (`1x`) AND automatic `2x` transaction cost stress testing on Top Bucket & Long-Minus-Bottom!
5. Multi-factor cross-sectional Spearman correlation matrix & redundancy alerts (`|corr| >= 0.70`).
6. Append-only `EngineResearchTrial` ledger & Holdout Unseal Pollution Guard (`check_holdout_pollution`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

import database
from backtest.execution_model import resolve_market_execution_spec
from engine.dsl_compiler import compile_strategy_dsl
from engine.factors.catalog import FACTOR_META_BY_ID
from engine.portfolio_backtester import PreparedPortfolioData, prepare_portfolio_data
from engine.universe_resolver import resolve_universe
from models.engine_models import (
    EngineFactorExperiment,
    EngineResearchTrial,
    STRATEGY_VISIBILITY_PUBLIC,
)

logger = logging.getLogger(__name__)

DEFAULT_DECAY_HORIZONS: Tuple[int, ...] = (1, 5, 10, 20)
HOLDOUT_UNSEAL_POLLUTION_LIMIT = 3


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _safe_round(val: Optional[float], digits: int = 4) -> Optional[float]:
    if val is None or not math.isfinite(float(val)):
        return None
    return round(float(val), digits)


class FingerprintDateAxis(list):
    """List-compatible date axis carrying the exact prepared bars into internal fingerprint callers."""

    def __init__(self, dates: Sequence[str], context: Mapping[str, Any]):
        super().__init__(dates)
        self.fingerprint_context = dict(context)


def _fingerprint_number(value: Any) -> Optional[str]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number.hex()


def _fingerprint_bar_rows(series: Any) -> List[Dict[str, Any]]:
    raw_rows: List[Tuple[str, Any]] = []
    if isinstance(series, pd.DataFrame):
        for idx, row in series.iterrows():
            raw_rows.append((str(idx), row))
    elif isinstance(series, Sequence) and not isinstance(series, (str, bytes, bytearray)):
        for index, row in enumerate(series):
            if isinstance(row, Mapping):
                raw_rows.append((str(index), row))

    rows: List[Dict[str, Any]] = []
    for fallback_date, raw in raw_rows:
        getter = raw.get if isinstance(raw, Mapping) or hasattr(raw, "get") else None
        if getter is None:
            continue
        date_value = None
        for key in ("date", "bar_date", "label", "time", "datetime"):
            candidate = getter(key)
            if candidate is not None and str(candidate).strip():
                date_value = str(candidate).strip()[:32]
                break
        date_value = date_value or fallback_date[:32]
        rows.append(
            {
                "date": date_value,
                "open": _fingerprint_number(getter("open")),
                "high": _fingerprint_number(getter("high")),
                "low": _fingerprint_number(getter("low")),
                "close": _fingerprint_number(getter("close")),
                "volume": _fingerprint_number(getter("volume")),
                "source": str(
                    getter("source") or getter("source_id") or getter("data_source") or ""
                )[:80],
                "adjustment": str(
                    getter("adjustment")
                    or getter("adjustment_mode")
                    or getter("adj_type")
                    or ""
                )[:40],
                "interval": str(
                    getter("interval") or getter("timeframe") or getter("period") or ""
                )[:24],
                "volume_unit": str(
                    getter("volume_unit")
                    or getter("volume_unit_source")
                    or getter("volume_units")
                    or ""
                )[:80],
            }
        )
    rows.sort(key=lambda item: (item["date"], json.dumps(item, sort_keys=True, ensure_ascii=False)))
    return rows


def _canonical_metadata_map(
    metadata: Optional[Mapping[str, Mapping[str, Any]]],
    symbols: Sequence[str],
) -> Dict[str, Dict[str, str]]:
    allowed = {
        "source",
        "source_id",
        "adjustment",
        "adjustment_mode",
        "interval",
        "timeframe",
        "volume_unit",
        "volume_unit_source",
    }
    out: Dict[str, Dict[str, str]] = {}
    for sym in sorted({str(s).strip().upper() for s in symbols if str(s).strip()}):
        raw = (metadata or {}).get(sym) or (metadata or {}).get(sym.lower()) or {}
        out[sym] = {
            key: str(raw.get(key) or "")
            for key in sorted(allowed)
            if isinstance(raw, Mapping)
        }
    return out


def compute_dataset_fingerprint(
    universe_ref: str,
    symbols: Sequence[str],
    all_dates: Sequence[str],
    *,
    bars_by_symbol: Optional[Mapping[str, Any]] = None,
    benchmark_symbol: Optional[str] = None,
    benchmark_bars: Any = None,
    market_metadata: Optional[Mapping[str, Mapping[str, Any]]] = None,
    benchmark_metadata: Optional[Mapping[str, Any]] = None,
    timeframe: str = "1d",
) -> str:
    """Hash normalized OHLCV values plus source/adjustment/timeframe/volume-unit provenance."""
    context = getattr(all_dates, "fingerprint_context", None)
    if isinstance(context, Mapping):
        bars_by_symbol = bars_by_symbol if bars_by_symbol is not None else context.get("bars_by_symbol")
        benchmark_symbol = benchmark_symbol or context.get("benchmark_symbol")
        benchmark_bars = benchmark_bars if benchmark_bars is not None else context.get("benchmark_bars")
        market_metadata = market_metadata if market_metadata is not None else context.get("market_metadata")
        benchmark_metadata = (
            benchmark_metadata
            if benchmark_metadata is not None
            else context.get("benchmark_metadata")
        )
        timeframe = str(context.get("timeframe") or timeframe)
    if not isinstance(bars_by_symbol, Mapping) or not bars_by_symbol:
        raise ValueError("数据集指纹必须包含规范化后的调用方或网关 K 线，不能只哈希日期范围。")

    symbols_sorted = sorted({str(s).strip().upper() for s in symbols if str(s).strip()})
    if not symbols_sorted or not all_dates:
        raise ValueError("数据集指纹必须包含有效标的与交易日，不能只哈希空范围。")
    bars_payload: Dict[str, List[Dict[str, Any]]] = {}
    for sym in symbols_sorted:
        series = bars_by_symbol.get(sym)
        if series is None:
            series = bars_by_symbol.get(sym.lower())
        rows = _fingerprint_bar_rows(series)
        if not rows:
            raise ValueError(f"数据集指纹缺少标的 {sym} 的规范化 K 线。")
        bars_payload[sym] = rows

    hash_state = hashlib.sha256()
    header = {
        "schema_version": 2,
        "universe_ref": str(universe_ref or ""),
        "timeframe": str(timeframe or "1d").strip().lower() or "1d",
        "symbols": symbols_sorted,
        "date_bounds": [
            str(all_dates[0]) if all_dates else "",
            str(all_dates[-1]) if all_dates else "",
        ],
        "date_count": len(all_dates),
        "market_metadata": _canonical_metadata_map(market_metadata, symbols_sorted),
    }
    hash_state.update(
        json.dumps(header, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    hash_state.update(b"\x00")
    for sym in symbols_sorted:
        hash_state.update(sym.encode("utf-8"))
        hash_state.update(b"\x00")
        for row in bars_payload[sym]:
            hash_state.update(
                json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            )
            hash_state.update(b"\x00")

    bench_sym = str(benchmark_symbol or "").strip().upper()
    if bench_sym and benchmark_bars is not None:
        benchmark_header = {
            "symbol": bench_sym,
            "metadata": _canonical_metadata_map(
                {bench_sym: benchmark_metadata or {}} if benchmark_metadata else None,
                [bench_sym],
            ).get(bench_sym, {}),
        }
        hash_state.update(b"benchmark\x00")
        hash_state.update(
            json.dumps(
                benchmark_header,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        hash_state.update(b"\x00")
        for row in _fingerprint_bar_rows(benchmark_bars):
            hash_state.update(
                json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            )
            hash_state.update(b"\x00")
    return hash_state.hexdigest()


def check_holdout_pollution(
    universe_ref: str,
    holdout_start: str,
    holdout_end: str,
    *,
    dataset_fingerprint: Optional[str] = None,
) -> Dict[str, Any]:
    """Query `EngineResearchTrial` to check how many prior runs unsealed this holdout window (C11)."""
    fp_part = f"|{dataset_fingerprint[:12]}" if dataset_fingerprint else ""
    window_key = f"{universe_ref}{fp_part}|{holdout_start}..{holdout_end}"
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        unseal_rows = (
            db.query(EngineResearchTrial)
            .filter(
                EngineResearchTrial.holdout_window_key == window_key,
                EngineResearchTrial.holdout_unsealed.is_(True),
                EngineResearchTrial.status == "SUCCEEDED",
            )
            .all()
        )
        prior_unseals = len(unseal_rows)
        q_tot = db.query(EngineResearchTrial).filter(EngineResearchTrial.universe_ref == universe_ref)
        if dataset_fingerprint:
            q_tot = q_tot.filter(EngineResearchTrial.dataset_fingerprint == dataset_fingerprint)
        total_trials_on_uni = q_tot.all()
        cumulative_trials = sum(max(1, int(r.trials_count or 1)) for r in total_trials_on_uni)
        polluted = prior_unseals >= HOLDOUT_UNSEAL_POLLUTION_LIMIT
        return {
            "holdout_window_key": window_key,
            "prior_holdout_unseals": prior_unseals,
            "pollution_limit": HOLDOUT_UNSEAL_POLLUTION_LIMIT,
            "cumulative_trials_on_universe": cumulative_trials,
            "holdout_polluted": polluted,
            "warning_zh": (
                f"保留集重复解封预警：当前数据集（{universe_ref}，盲测区 {holdout_start} 至 {holdout_end}）此前已被解封检验 {prior_unseals} 次"
                f"（累计尝试 {cumulative_trials} 组参数）。不因修改参数或源码清空污染记录；为防止对同一保留集反复试错，本次最高授予「谨慎观察 (WARN)」。"
                if polluted
                else None
            ),
        }
    finally:
        db.close()


def record_research_trial(
    *,
    run_kind: str,
    name_zh: str,
    kind: str,
    universe_ref: str,
    code_hash: Optional[str] = None,
    dataset_fingerprint: Optional[str] = None,
    holdout_window_key: Optional[str] = None,
    holdout_unsealed: bool = False,
    seed: int = 42,
    trials_count: int = 1,
    cost_multiplier: float = 1.0,
    status: str = "SUCCEEDED",
    verdict: Optional[str] = None,
    holdout_polluted: bool = False,
    summary_zh: Optional[str] = None,
    metrics: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Append an immutable trial record to `EngineResearchTrial` (including failed/cancelled runs)."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        uid = f"trl_{uuid.uuid4().hex[:14]}"
        row = EngineResearchTrial(
            experiment_uid=uid,
            run_kind=str(run_kind or "PORTFOLIO_BACKTEST")[:32],
            name_zh=str(name_zh or "研究实验")[:160],
            kind=str(kind or "dsl_cross_section")[:32],
            code_hash=str(code_hash)[:64] if code_hash else None,
            universe_ref=str(universe_ref or "watchlist:all")[:160],
            dataset_fingerprint=str(dataset_fingerprint)[:64] if dataset_fingerprint else None,
            holdout_window_key=str(holdout_window_key)[:220] if holdout_window_key else None,
            holdout_unsealed=bool(holdout_unsealed),
            seed=int(seed or 42),
            trials_count=max(1, int(trials_count or 1)),
            cost_multiplier=float(cost_multiplier or 1.0),
            status=str(status or "SUCCEEDED")[:24],
            verdict=str(verdict)[:32] if verdict else None,
            holdout_polluted=bool(holdout_polluted),
            summary_zh=summary_zh,
            metrics_json=json.dumps(dict(metrics), ensure_ascii=False) if metrics is not None else None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "experiment_uid": row.experiment_uid,
            "run_kind": row.run_kind,
            "status": row.status,
            "verdict": row.verdict,
            "holdout_polluted": bool(row.holdout_polluted),
            "created_at": _iso_utc(row.created_at),
        }
    except Exception as exc:
        logger.warning("Failed to append EngineResearchTrial: %s", exc)
        db.rollback()
        return {"experiment_uid": None, "status": status}
    finally:
        db.close()


def list_research_trials(
    *,
    universe_ref: Optional[str] = None,
    run_kind: Optional[str] = None,
    limit: int = 80,
    public_only: bool = False,
) -> Dict[str, Any]:
    """List append-only research trials including failed, cancelled, and polluted runs."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineResearchTrial)
        if universe_ref:
            q = q.filter(EngineResearchTrial.universe_ref == universe_ref.strip())
        if run_kind:
            q = q.filter(EngineResearchTrial.run_kind == run_kind.strip().upper())
        if public_only:
            q = q.filter(EngineResearchTrial.visibility == STRATEGY_VISIBILITY_PUBLIC)
        rows = (
            q.order_by(EngineResearchTrial.created_at.desc(), EngineResearchTrial.id.desc())
            .limit(max(1, min(int(limit), 200)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for r in rows:
            try:
                m_obj = json.loads(r.metrics_json) if r.metrics_json else None
            except Exception:
                m_obj = None
            items.append(
                {
                    "id": r.id,
                    "experiment_uid": r.experiment_uid,
                    "run_kind": r.run_kind,
                    "name_zh": r.name_zh,
                    "kind": r.kind,
                    "code_hash": r.code_hash,
                    "universe_ref": r.universe_ref,
                    "dataset_fingerprint": r.dataset_fingerprint,
                    "holdout_window_key": r.holdout_window_key,
                    "holdout_unsealed": bool(r.holdout_unsealed),
                    "seed": r.seed,
                    "trials_count": r.trials_count,
                    "cost_multiplier": r.cost_multiplier,
                    "status": r.status,
                    "verdict": r.verdict,
                    "holdout_polluted": bool(r.holdout_polluted),
                    "summary_zh": r.summary_zh,
                    "metrics": m_obj,
                    "created_at": _iso_utc(r.created_at),
                }
            )
        return {
            "count": len(items),
            "total_parameter_trials": sum(int(x["trials_count"] or 1) for x in items),
            "polluted_count": sum(1 for x in items if x["holdout_polluted"]),
            "failed_or_cancelled_count": sum(1 for x in items if x["status"] in ("FAILED", "CANCELLED")),
            "items": items,
        }
    finally:
        db.close()


def _inject_pit_fundamentals_into_panels(
    prepared: PreparedPortfolioData,
    pit_fundamentals_by_symbol: Optional[Mapping[str, Sequence[Mapping[str, Any]]]],
) -> None:
    """Strictly causal Point-in-Time fundamental alignment (`filing_date <= bar_date`, C01).

    Never back-fills a filing before its `filing_date` / `disclosed_at`!
    """
    if not pit_fundamentals_by_symbol:
        return
    for raw_sym, filings in pit_fundamentals_by_symbol.items():
        sym = str(raw_sym).strip().upper()
        panel = prepared.feature_panels.get(sym)
        if panel is None or panel.empty or not filings:
            continue
        norm_rows: List[Tuple[str, Dict[str, float]]] = []
        for f in filings:
            f_date = str(f.get("filing_date") or f.get("disclosed_at") or "").strip()[:10]
            if len(f_date) != 10:
                continue
            vals: Dict[str, float] = {}
            for k in ("pe_ratio", "pb_ratio", "roe_ttm", "revenue_growth", "market_cap", "dividend_yield"):
                raw_v = f.get(k)
                if raw_v is not None and not isinstance(raw_v, bool):
                    try:
                        fv = float(raw_v)
                        if math.isfinite(fv):
                            vals[k] = fv
                    except (TypeError, ValueError):
                        pass
            if vals:
                norm_rows.append((f_date, vals))
        if not norm_rows:
            continue
        norm_rows.sort(key=lambda x: x[0])

        dates = panel.index.tolist()
        for col_k in ("pe_ratio", "pb_ratio", "roe_ttm", "revenue_growth", "market_cap", "dividend_yield"):
            col_vals = np.full(len(dates), np.nan, dtype=np.float64)
            ptr = 0
            cur_val = np.nan
            for i, d_str in enumerate(dates):
                while ptr < len(norm_rows) and norm_rows[ptr][0] <= d_str:
                    if col_k in norm_rows[ptr][1]:
                        cur_val = norm_rows[ptr][1][col_k]
                    ptr += 1
                col_vals[i] = cur_val
            if np.isfinite(col_vals).any():
                panel[col_k] = col_vals


def _spearman_corr_exact(x: np.ndarray, y: np.ndarray) -> Optional[float]:
    """Compute exact Spearman rank correlation on finite pairs; returns None if std == 0 or n < 3."""
    mask = np.isfinite(x) & np.isfinite(y)
    n = int(mask.sum())
    if n < 3:
        return None
    xv = x[mask]
    yv = y[mask]
    if float(np.std(xv)) <= 1e-12 or float(np.std(yv)) <= 1e-12:
        return None
    xr = pd.Series(xv).rank(method="average").to_numpy(dtype=np.float64)
    yr = pd.Series(yv).rank(method="average").to_numpy(dtype=np.float64)
    sx = float(np.std(xr))
    sy = float(np.std(yr))
    if sx <= 1e-12 or sy <= 1e-12:
        return None
    corr = float(np.corrcoef(xr, yr)[0, 1])
    return corr if math.isfinite(corr) else None


def _build_factor_and_forward_matrices(
    prepared: PreparedPortfolioData,
    factor_ids: Sequence[str],
    horizons: Sequence[int],
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    winsorize_pct: float = 0.05,
) -> Tuple[List[str], List[str], Dict[str, pd.DataFrame], Dict[int, pd.DataFrame], pd.DataFrame, pd.DataFrame]:
    """Build date x symbol factor matrices (winsorized cross-sectionally per date) and NEXT_OPEN forward returns."""
    symbols = sorted(prepared.ohlcv_by_symbol.keys())
    eval_dates = [
        d
        for d in prepared.all_dates
        if (start_date is None or d >= start_date) and (end_date is None or d <= end_date)
    ]
    open_df = pd.DataFrame(index=prepared.all_dates, columns=symbols, dtype=np.float64)
    close_df = pd.DataFrame(index=prepared.all_dates, columns=symbols, dtype=np.float64)
    for sym in symbols:
        df = prepared.ohlcv_by_symbol[sym]
        open_df.loc[df.index, sym] = df["open"].to_numpy(dtype=np.float64)
        close_df.loc[df.index, sym] = df["close"].to_numpy(dtype=np.float64)

    # Forward executable return for signal at close[t]: buy at open[t+1], mark at close[t+h] (strictly causal!)
    next_open = open_df.shift(-1).replace(0.0, np.nan)
    fwd_ret_by_h: Dict[int, pd.DataFrame] = {}
    for h in horizons:
        target_close = close_df.shift(-int(h))
        fwd_full = (target_close / next_open) - 1.0
        fwd_ret_by_h[int(h)] = fwd_full.loc[eval_dates]

    factor_mats: Dict[str, pd.DataFrame] = {}
    for fid in factor_ids:
        mat = pd.DataFrame(index=eval_dates, columns=symbols, dtype=np.float64)
        for sym in symbols:
            panel = prepared.feature_panels.get(sym)
            if panel is not None and fid in panel.columns:
                common = panel.index.intersection(mat.index)
                mat.loc[common, sym] = pd.to_numeric(panel.loc[common, fid], errors="coerce").to_numpy(dtype=np.float64)
        # Cross-sectional winsorization strictly within each date t (zero future leakage, NaN preserved!)
        if 0.0 < winsorize_pct < 0.45 and len(symbols) >= 6:
            arr = mat.to_numpy(dtype=np.float64, copy=True)
            for r_idx in range(arr.shape[0]):
                row = arr[r_idx]
                valid = row[np.isfinite(row)]
                if valid.size >= 6:
                    lo = float(np.quantile(valid, winsorize_pct))
                    hi = float(np.quantile(valid, 1.0 - winsorize_pct))
                    if hi > lo:
                        arr[r_idx] = np.where(np.isfinite(row), np.clip(row, lo, hi), np.nan)
            mat = pd.DataFrame(arr, index=eval_dates, columns=symbols, dtype=np.float64)
        factor_mats[fid] = mat

    return eval_dates, symbols, factor_mats, fwd_ret_by_h, open_df.loc[eval_dates], close_df.loc[eval_dates]


def _simulate_quantile_portfolios(
    factor_mat: pd.DataFrame,
    open_full: pd.DataFrame,
    close_full: pd.DataFrame,
    eval_dates: Sequence[str],
    symbols: Sequence[str],
    *,
    direction: int,
    requested_quantiles: int = 5,
    rebalance_days: int = 5,
    avg_one_way_cost_bps: float = 12.0,
) -> Dict[str, Any]:
    """Simulate direction-aligned quantile portfolios (`Q1` lowest .. `QK` top aligned) at NEXT_OPEN.

    Deducts realistic `1x` transaction cost on one-way turnover AND computes `2x` cost stress on Top Bucket
    and Long-Minus-Bottom spread!
    """
    n_syms = len(symbols)
    if n_syms < 2 or len(eval_dates) < 5:
        return {
            "quantiles_used": 0,
            "buckets": [],
            "equity_curves": [],
            "monotonicity_spearman": None,
            "top_minus_bottom_net_pct": None,
            "top_bucket_2x_cost_net_pct": None,
            "survives_2x_cost": False,
        }

    k_buckets = max(2, min(int(requested_quantiles or 5), n_syms if n_syms < 6 else n_syms // 2))
    reb_step = max(1, int(rebalance_days or 5))
    cost_rate_1x = max(0.0, float(avg_one_way_cost_bps)) / 10000.0
    cost_rate_2x = cost_rate_1x * 2.0

    # Precompute daily bar-to-bar close return and open-to-close / prev_close-to-open legs
    all_idx = close_full.index.tolist()
    pos_in_all = {d: i for i, d in enumerate(all_idx)}
    open_arr = open_full.to_numpy(dtype=np.float64)
    close_arr = close_full.to_numpy(dtype=np.float64)
    sym_to_col = {s: j for j, s in enumerate(symbols)}

    # Active weights per bucket: dict[sym_col -> weight]
    active_weights: List[Dict[int, float]] = [{} for _ in range(k_buckets)]
    pending_weights: List[Optional[Dict[int, float]]] = [None for _ in range(k_buckets)]

    nav_1x = np.ones(k_buckets, dtype=np.float64)
    nav_gross = np.ones(k_buckets, dtype=np.float64)
    nav_top_2x = 1.0
    peak_1x = np.ones(k_buckets, dtype=np.float64)
    max_dd = np.zeros(k_buckets, dtype=np.float64)
    daily_rets_1x: List[List[float]] = [[] for _ in range(k_buckets)]
    turnovers: List[List[float]] = [[] for _ in range(k_buckets)]
    curves: List[Dict[str, Any]] = []

    valid_reb_count = 0
    for e_idx, dk in enumerate(eval_dates):
        g_idx = pos_in_all.get(dk)
        if g_idx is None:
            continue

        # 1. Execute pending rebalance at TODAY OPEN (`NEXT_OPEN`), then mark to TODAY CLOSE
        for b in range(k_buckets):
            day_ret_gross = 0.0
            turnover = 0.0
            if pending_weights[b] is not None:
                new_w = pending_weights[b] or {}
                old_w = active_weights[b]
                all_cols = set(old_w.keys()) | set(new_w.keys())
                turnover = 0.5 * sum(abs(new_w.get(c, 0.0) - old_w.get(c, 0.0)) for c in all_cols)
                turnovers[b].append(turnover)
                # Overnight old holdings (prev_close -> today_open) + intraday new holdings (today_open -> today_close)
                if g_idx > 0 and old_w:
                    overnight = 0.0
                    for c_col, w_val in old_w.items():
                        pc = close_arr[g_idx - 1, c_col]
                        to = open_arr[g_idx, c_col]
                        if np.isfinite(pc) and pc > 0 and np.isfinite(to) and to > 0:
                            overnight += w_val * ((to / pc) - 1.0)
                    day_ret_gross += overnight
                if new_w:
                    intraday = 0.0
                    for c_col, w_val in new_w.items():
                        to = open_arr[g_idx, c_col]
                        tc = close_arr[g_idx, c_col]
                        if np.isfinite(to) and to > 0 and np.isfinite(tc) and tc > 0:
                            intraday += w_val * ((tc / to) - 1.0)
                    day_ret_gross += intraday
                active_weights[b] = new_w
                pending_weights[b] = None
            elif g_idx > 0 and active_weights[b]:
                for c_col, w_val in active_weights[b].items():
                    pc = close_arr[g_idx - 1, c_col]
                    tc = close_arr[g_idx, c_col]
                    if np.isfinite(pc) and pc > 0 and np.isfinite(tc) and tc > 0:
                        day_ret_gross += w_val * ((tc / pc) - 1.0)

            cost_1x = 2.0 * turnover * cost_rate_1x
            r_net_1x = day_ret_gross - cost_1x
            nav_gross[b] *= max(0.01, 1.0 + day_ret_gross)
            nav_1x[b] *= max(0.01, 1.0 + r_net_1x)
            daily_rets_1x[b].append(r_net_1x)
            if nav_1x[b] > peak_1x[b]:
                peak_1x[b] = nav_1x[b]
            dd = ((peak_1x[b] - nav_1x[b]) / peak_1x[b]) * 100.0 if peak_1x[b] > 0 else 0.0
            if dd > max_dd[b]:
                max_dd[b] = dd

            if b == k_buckets - 1:
                cost_2x = 2.0 * turnover * cost_rate_2x
                nav_top_2x *= max(0.01, 1.0 + (day_ret_gross - cost_2x))

        pt: Dict[str, Any] = {"date": dk}
        for b in range(k_buckets):
            pt[f"Q{b + 1}"] = round(float(nav_1x[b]), 4)
        pt["top_2x_cost"] = round(float(nav_top_2x), 4)
        curves.append(pt)

        # 2. At TODAY CLOSE, form new target quantile buckets if scheduled (executes tomorrow open!)
        if e_idx % reb_step == 0:
            row_s = factor_mat.loc[dk]
            valid_pairs: List[Tuple[float, str]] = []
            for sym in symbols:
                fv = float(row_s.get(sym, np.nan))
                if math.isfinite(fv):
                    aligned_score = fv * float(direction)
                    valid_pairs.append((aligned_score, sym))
            if len(valid_pairs) >= k_buckets:
                # Deterministic sort: ascending aligned_score, tie-break by symbol descending so highest bucket gets deterministic ties
                valid_pairs.sort(key=lambda item: (item[0], item[1]))
                splits = np.array_split(np.arange(len(valid_pairs)), k_buckets)
                for b_idx, idx_arr in enumerate(splits):
                    if len(idx_arr) == 0:
                        pending_weights[b_idx] = {}
                    else:
                        w_eq = 1.0 / float(len(idx_arr))
                        pending_weights[b_idx] = {sym_to_col[valid_pairs[int(ii)][1]]: w_eq for ii in idx_arr}
                valid_reb_count += 1

    buckets_summary: List[Dict[str, Any]] = []
    bucket_nets: List[float] = []
    n_days = max(1, len(curves))
    for b in range(k_buckets):
        net_pct = (float(nav_1x[b]) - 1.0) * 100.0
        gross_pct = (float(nav_gross[b]) - 1.0) * 100.0
        ann_pct = ((float(nav_1x[b]) ** (252.0 / n_days)) - 1.0) * 100.0 if n_days >= 20 else None
        rets_np = np.asarray(daily_rets_1x[b], dtype=np.float64)
        sd = float(np.std(rets_np, ddof=1)) if rets_np.size >= 5 else 0.0
        sharpe = (float(np.mean(rets_np)) / sd * math.sqrt(252.0)) if sd > 1e-12 else None
        avg_to = (float(np.mean(turnovers[b])) * 100.0) if turnovers[b] else 0.0
        label = (
            f"Q{b + 1}（因子最低组）"
            if b == 0
            else (f"Q{b + 1}（因子多头最高组）" if b == k_buckets - 1 else f"Q{b + 1}")
        )
        bucket_nets.append(net_pct)
        buckets_summary.append(
            {
                "bucket": f"Q{b + 1}",
                "bucket_index": b + 1,
                "label_zh": label,
                "net_return_pct": round(net_pct, 2),
                "gross_return_pct": round(gross_pct, 2),
                "cost_drag_pct": round(gross_pct - net_pct, 2),
                "annualized_return_pct": _safe_round(ann_pct, 2),
                "sharpe_ratio": _safe_round(sharpe, 3),
                "max_drawdown_pct": round(float(max_dd[b]), 2),
                "avg_rebalance_turnover_pct": round(avg_to, 2),
            }
        )

    mono = _spearman_corr_exact(
        np.arange(1, k_buckets + 1, dtype=np.float64),
        np.asarray(bucket_nets, dtype=np.float64),
    )
    top_net = bucket_nets[-1]
    bot_net = bucket_nets[0]
    top_2x_net = (float(nav_top_2x) - 1.0) * 100.0
    spread_1x = top_net - bot_net
    survives_2x = bool(valid_reb_count >= 2 and top_2x_net > 0.0 and top_2x_net > bot_net)

    # Downsample curves to <= 180 points for snappy frontend rendering while keeping exact start & end
    if len(curves) > 180:
        step = max(1, len(curves) // 180)
        sampled_curves = curves[::step]
        if sampled_curves[-1]["date"] != curves[-1]["date"]:
            sampled_curves.append(curves[-1])
    else:
        sampled_curves = curves

    return {
        "quantiles_used": k_buckets,
        "rebalance_count": valid_reb_count,
        "assumed_one_way_cost_bps": round(avg_one_way_cost_bps, 2),
        "buckets": buckets_summary,
        "equity_curves": sampled_curves,
        "monotonicity_spearman": _safe_round(mono, 3),
        "top_minus_bottom_net_pct": round(spread_1x, 2),
        "top_bucket_1x_cost_net_pct": round(top_net, 2),
        "top_bucket_2x_cost_net_pct": round(top_2x_net, 2),
        "survives_2x_cost": survives_2x,
    }


def evaluate_factors_cross_section(
    prepared: PreparedPortfolioData,
    *,
    factor_ids: Sequence[str],
    universe_ref: str = "watchlist:all",
    universe_label_zh: str = "全部自选池",
    primary_horizon: int = 5,
    horizons: Sequence[int] = DEFAULT_DECAY_HORIZONS,
    quantiles: int = 5,
    rebalance_days: int = 5,
    min_cross_section: int = 4,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    pit_fundamentals_by_symbol: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Evaluate 1..N factors cross-sectionally over `prepared` data with zero lookahead."""
    valid_fids = [str(f).strip() for f in factor_ids if str(f).strip() in FACTOR_META_BY_ID]
    if not valid_fids:
        raise ValueError("请至少选择 1 个在透明因子目录中注册的因子 ID。")
    if not prepared.ohlcv_by_symbol or len(prepared.all_dates) < 15:
        raise ValueError("标的池内有效日线样本不足（至少需 15 个交易日），无法执行截面因子检验。")

    if pit_fundamentals_by_symbol:
        _inject_pit_fundamentals_into_panels(prepared, pit_fundamentals_by_symbol)

    p_horizon = int(primary_horizon or 5)
    horizon_list = sorted({max(1, int(h)) for h in (list(horizons) + [p_horizon])})

    eval_dates, symbols, factor_mats, fwd_ret_by_h, _open_sub, _close_sub = _build_factor_and_forward_matrices(
        prepared,
        valid_fids,
        horizon_list,
        start_date=start_date,
        end_date=end_date,
    )
    n_syms = len(symbols)
    eff_min_cs = max(3, min(int(min_cross_section or 4), n_syms))
    data_as_of = eval_dates[-1] if eval_dates else None

    def _factor_availability(
        fid: str,
        finite_per_day: np.ndarray,
        *,
        qualified_days: int,
        pit_required: bool,
    ) -> Dict[str, Any]:
        valid_dates = [d for d, count in zip(eval_dates, finite_per_day.tolist()) if count > 0]
        available = bool(valid_dates)
        used = bool(qualified_days > 0)
        coverage_pct = (
            round(float(np.mean(finite_per_day / max(1, n_syms))) * 100.0, 1)
            if available and len(eval_dates)
            else None
        )
        if pit_required and not available:
            reason = (
                "未提供带真实披露日（filing_date）的历史基本面序列；该因子未计算，"
                "未用今日静态快照或 0 回填过去。"
            )
        elif not available:
            reason = (
                f"在数据截止 {data_as_of or '未知'} 的真实样本中该因子全部为空值；"
                "可能是所需字段缺失或预热期不足，系统未以 0 填充。"
            )
        elif not used:
            reason = (
                f"因子有零散真实值（{len(valid_dates)} 个日期），但没有一个截面达到最少 "
                f"{eff_min_cs} 只标的；不能据此给出成功结论。"
            )
        else:
            reason = (
                f"使用截至 {data_as_of or '未知'} 的真实历史计算；有效样本窗口 "
                f"{valid_dates[0]} 至 {valid_dates[-1]}，{qualified_days}/{len(eval_dates)} 个截面达到最少 "
                f"{eff_min_cs} 只标的。"
            )
        return {
            "factor_id": fid,
            "name_zh": FACTOR_META_BY_ID[fid]["name_zh"],
            "available": available,
            "used_in_result": used,
            "reason_zh": reason,
            "data_as_of": data_as_of,
            "sample_start": valid_dates[0] if valid_dates else None,
            "sample_end": valid_dates[-1] if valid_dates else None,
            "observations": len(valid_dates),
            "coverage_pct": coverage_pct,
        }

    # Full-range open/close DataFrames for accurate NEXT_OPEN quantile simulation
    open_full = pd.DataFrame(index=prepared.all_dates, columns=symbols, dtype=np.float64)
    close_full = pd.DataFrame(index=prepared.all_dates, columns=symbols, dtype=np.float64)
    one_way_bps_list: List[float] = []
    for sym in symbols:
        df = prepared.ohlcv_by_symbol[sym]
        open_full.loc[df.index, sym] = df["open"].to_numpy(dtype=np.float64)
        close_full.loc[df.index, sym] = df["close"].to_numpy(dtype=np.float64)
        spec = resolve_market_execution_spec(sym)
        one_way_rate = (
            spec.commission_rate
            + spec.transfer_fee_rate
            + spec.base_slippage_pct
            + 0.5 * (spec.buy_tax_rate + spec.sell_tax_rate)
        )
        one_way_bps_list.append(max(2.0, float(one_way_rate * 10000.0)))
    avg_cost_bps = float(np.mean(one_way_bps_list)) if one_way_bps_list else 12.0

    factor_reports: List[Dict[str, Any]] = []
    factor_availability: List[Dict[str, Any]] = []
    for fid in valid_fids:
        meta = FACTOR_META_BY_ID[fid]
        direction = int(meta["direction"])
        f_mat = factor_mats[fid]
        f_arr = f_mat.to_numpy(dtype=np.float64)

        finite_per_day = np.isfinite(f_arr).sum(axis=1)
        coverage_ratio = float(np.mean(finite_per_day / max(1, n_syms))) if len(eval_dates) > 0 else 0.0
        qualified_days = int((finite_per_day >= eff_min_cs).sum())

        if meta["requires_pit_fundamentals"] and qualified_days == 0:
            factor_availability.append(
                _factor_availability(
                    fid,
                    finite_per_day,
                    qualified_days=qualified_days,
                    pit_required=True,
                )
            )
            factor_reports.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "family": meta["family"],
                    "family_label_zh": meta["family_label_zh"],
                    "direction": direction,
                    "direction_label_zh": meta["direction_label_zh"],
                    "formula_plain_zh": meta["formula_plain_zh"],
                    "dsl_rank_expr": meta["dsl_rank_expr"],
                    "coverage_pct": 0.0,
                    "qualified_dates": 0,
                    "total_dates": len(eval_dates),
                    "primary_horizon": p_horizon,
                    "mean_ic_raw": None,
                    "mean_ic_aligned": None,
                    "std_ic": None,
                    "ic_ir": None,
                    "ic_ir_annualized": None,
                    "t_stat": None,
                    "ic_positive_rate_pct": None,
                    "ic_decay": [],
                    "ic_series": [],
                    "quantile_backtest": None,
                    "lifecycle_state": "PIT_DATA_REQUIRED",
                    "verdict_label_zh": "需历史披露日数据",
                    "plain_verdict_zh": (
                        f"「{meta['name_zh']}」属于财务基本面因子，当前标的池未提供带真实财报披露日（filing_date）的历史序列；"
                        "按防未来函数规范不拿今日静态估值回填过去，因此保留空值。"
                    ),
                }
            )
            continue
        factor_availability.append(
            _factor_availability(
                fid,
                finite_per_day,
                qualified_days=qualified_days,
                pit_required=bool(meta["requires_pit_fundamentals"]),
            )
        )

        # Multi-horizon Spearman Rank IC & Decay
        decay_rows: List[Dict[str, Any]] = []
        primary_ic_series: List[Dict[str, Any]] = []
        primary_stats: Dict[str, Any] = {}

        for h in horizon_list:
            r_arr = fwd_ret_by_h[h].to_numpy(dtype=np.float64)
            ic_raw_vals: List[float] = []
            ic_aligned_vals: List[float] = []
            ic_dates: List[str] = []
            skipped_zero_var = 0

            for d_idx, dk in enumerate(eval_dates):
                fx = f_arr[d_idx]
                ry = r_arr[d_idx]
                both = np.isfinite(fx) & np.isfinite(ry)
                if int(both.sum()) < eff_min_cs:
                    continue
                corr = _spearman_corr_exact(fx, ry)
                if corr is None:
                    skipped_zero_var += 1
                    continue
                ic_raw_vals.append(corr)
                ic_aligned_vals.append(corr * float(direction))
                ic_dates.append(dk)

            n_obs = len(ic_aligned_vals)
            if n_obs >= 3:
                arr_al = np.asarray(ic_aligned_vals, dtype=np.float64)
                arr_rw = np.asarray(ic_raw_vals, dtype=np.float64)
                mean_al = float(np.mean(arr_al))
                mean_rw = float(np.mean(arr_rw))
                std_al = float(np.std(arr_al, ddof=1)) if n_obs >= 5 else 0.0
                ic_ir = (mean_al / std_al) if (n_obs >= 5 and std_al > 1e-12) else None
                # Non-overlapping effective sample size N_eff = n_obs / h for conservative t-stat!
                n_eff = max(2.0, float(n_obs) / max(1.0, float(h)))
                t_stat = (mean_al / std_al * math.sqrt(n_eff)) if (ic_ir is not None and std_al > 1e-12) else None
                ic_ir_ann = (ic_ir * math.sqrt(252.0 / max(1.0, float(h)))) if ic_ir is not None else None
                pos_rate = float((arr_al > 0.0).mean() * 100.0)
            else:
                mean_al = None
                mean_rw = None
                std_al = None
                ic_ir = None
                ic_ir_ann = None
                t_stat = None
                pos_rate = None

            h_stat = {
                "horizon_days": h,
                "sample_dates": n_obs,
                "skipped_zero_variance_dates": skipped_zero_var,
                "mean_ic_raw": _safe_round(mean_rw, 4),
                "mean_ic_aligned": _safe_round(mean_al, 4),
                "std_ic": _safe_round(std_al, 4),
                "ic_ir": _safe_round(ic_ir, 3),
                "ic_ir_annualized": _safe_round(ic_ir_ann, 3),
                "t_stat_neff": _safe_round(t_stat, 2),
                "ic_positive_rate_pct": _safe_round(pos_rate, 1),
            }
            decay_rows.append(h_stat)

            if h == p_horizon:
                primary_stats = h_stat
                cum = 0.0
                series_full: List[Dict[str, Any]] = []
                for d_str, v_al in zip(ic_dates, ic_aligned_vals):
                    cum += v_al
                    series_full.append(
                        {
                            "date": d_str,
                            "ic_aligned": round(v_al, 4),
                            "cum_ic": round(cum, 3),
                        }
                    )
                if len(series_full) > 180:
                    step = max(1, len(series_full) // 180)
                    primary_ic_series = series_full[::step]
                    if primary_ic_series[-1]["date"] != series_full[-1]["date"]:
                        primary_ic_series.append(series_full[-1])
                else:
                    primary_ic_series = series_full

        q_bt = _simulate_quantile_portfolios(
            f_mat,
            open_full,
            close_full,
            eval_dates,
            symbols,
            direction=direction,
            requested_quantiles=quantiles,
            rebalance_days=rebalance_days,
            avg_one_way_cost_bps=avg_cost_bps,
        )

        # Honest Lifecycle Classification (Manual §10.3: never confuse noisy IC with proven edge)
        n_obs_p = int(primary_stats.get("sample_dates") or 0)
        mean_ic_p = primary_stats.get("mean_ic_aligned")
        ic_ir_p = primary_stats.get("ic_ir")
        spread_p = q_bt.get("top_minus_bottom_net_pct")
        survives_2x = bool(q_bt.get("survives_2x_cost"))

        if n_obs_p < 15 or n_syms < 3:
            lifecycle = "EVIDENCE_INSUFFICIENT"
            v_label = "样本不足"
            v_zh = (
                f"有效截面日期仅 {n_obs_p} 天（标的 {n_syms} 只），独立样本不足以支撑统计推断；"
                "请扩大自选分组或将研究区间拉长至 1–2 年。"
            )
        elif (
            mean_ic_p is not None
            and mean_ic_p >= 0.02
            and (ic_ir_p is not None and ic_ir_p >= 0.10)
            and (spread_p is not None and spread_p > 0.0)
            and survives_2x
        ):
            lifecycle = "RESEARCH_SUPPORTED"
            v_label = "研究支持（可入候选池）"
            v_zh = (
                f"在 {p_horizon} 日前向窗口下方向对齐均值 IC={mean_ic_p:+.3f}（ICIR={ic_ir_p:.2f}），"
                f"多头最高分位扣费净收益 {q_bt['top_bucket_1x_cost_net_pct']:+.2f}%（双倍成本压力下 {q_bt['top_bucket_2x_cost_net_pct']:+.2f}%），"
                f"多空分位差 {spread_p:+.2f}%，具备进入组合盲测验证的统计基础（不代表未来必赚）。"
            )
        elif mean_ic_p is not None and (mean_ic_p > 0.005 or (spread_p is not None and spread_p > 0.0)):
            lifecycle = "WATCH"
            v_label = "弱信号待观察"
            reason_bit = "双倍交易成本下净收益转弱" if not survives_2x else "IC 显著性偏弱或分位单调性一般"
            v_zh = (
                f"均值 IC={mean_ic_p:+.3f}，多空分位差 {(spread_p or 0.0):+.2f}%，但{reason_bit}；"
                "建议与低相关的风控/流动性因子组合并走三段式盲测后再评估。"
            )
        else:
            lifecycle = "WEAK_OR_NOISY"
            v_label = "区分度不足 / 反向噪音"
            v_zh = (
                f"在当前股票池与 {p_horizon} 日持有期内均值 IC={(mean_ic_p or 0.0):+.3f}，"
                f"多空分位差 {(spread_p or 0.0):+.2f}%，未展现出稳定的扣费超额区分度，不建议单独作为选股主因子。"
            )

        factor_reports.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "family": meta["family"],
                "family_label_zh": meta["family_label_zh"],
                "direction": direction,
                "direction_label_zh": meta["direction_label_zh"],
                "formula_plain_zh": meta["formula_plain_zh"],
                "economic_rationale_zh": meta["economic_rationale_zh"],
                "dsl_rank_expr": meta["dsl_rank_expr"],
                "coverage_pct": round(coverage_ratio * 100.0, 1),
                "qualified_dates": qualified_days,
                "total_dates": len(eval_dates),
                "primary_horizon": p_horizon,
                "mean_ic_raw": primary_stats.get("mean_ic_raw"),
                "mean_ic_aligned": mean_ic_p,
                "std_ic": primary_stats.get("std_ic"),
                "ic_ir": ic_ir_p,
                "ic_ir_annualized": primary_stats.get("ic_ir_annualized"),
                "t_stat": primary_stats.get("t_stat_neff"),
                "ic_positive_rate_pct": primary_stats.get("ic_positive_rate_pct"),
                "ic_decay": decay_rows,
                "ic_series": primary_ic_series,
                "quantile_backtest": q_bt,
                "lifecycle_state": lifecycle,
                "verdict_label_zh": v_label,
                "plain_verdict_zh": v_zh,
            }
        )

    # Cross-Factor Spearman Correlation Matrix & Redundancy Detection
    corr_matrix: List[Dict[str, Any]] = []
    redundant_pairs: List[Dict[str, Any]] = []
    for i, f_a in enumerate(valid_fids):
        row_entry: Dict[str, Any] = {"factor_id": f_a, "name_zh": FACTOR_META_BY_ID[f_a]["name_zh"], "correlations": {}}
        arr_a = factor_mats[f_a].to_numpy(dtype=np.float64)
        for j, f_b in enumerate(valid_fids):
            if i == j:
                row_entry["correlations"][f_b] = 1.0
                continue
            arr_b = factor_mats[f_b].to_numpy(dtype=np.float64)
            daily_corrs: List[float] = []
            for d_idx in range(len(eval_dates)):
                c_val = _spearman_corr_exact(arr_a[d_idx], arr_b[d_idx])
                if c_val is not None:
                    daily_corrs.append(c_val)
            mean_c = float(np.mean(daily_corrs)) if daily_corrs else None
            row_entry["correlations"][f_b] = _safe_round(mean_c, 3)
            if i < j and mean_c is not None and abs(mean_c) >= 0.70:
                redundant_pairs.append(
                    {
                        "factor_a": f_a,
                        "factor_a_zh": FACTOR_META_BY_ID[f_a]["name_zh"],
                        "factor_b": f_b,
                        "factor_b_zh": FACTOR_META_BY_ID[f_b]["name_zh"],
                        "spearman_corr": round(mean_c, 3),
                        "warning_zh": (
                            f"「{FACTOR_META_BY_ID[f_a]['name_zh']}」与「{FACTOR_META_BY_ID[f_b]['name_zh']}」截面秩相关系数达 {mean_c:+.2f}（高度同源），"
                            "同时放入同一条选股公式会导致重复暴露，建议只保留 ICIR 更高的一个。"
                        ),
                    }
                )
        corr_matrix.append(row_entry)

    # Synthesize non-redundant DSL Strategy Draft for seamless handoff to Portfolio Backtester
    eligible_for_draft = [
        r
        for r in factor_reports
        if r["lifecycle_state"] in ("RESEARCH_SUPPORTED", "WATCH")
        and not FACTOR_META_BY_ID[r["factor_id"]]["requires_pit_fundamentals"]
    ]
    if not eligible_for_draft:
        eligible_for_draft = [
            r for r in factor_reports if not FACTOR_META_BY_ID[r["factor_id"]]["requires_pit_fundamentals"]
        ][:2]

    eligible_for_draft.sort(key=lambda r: float(r.get("ic_ir") or -9.0), reverse=True)
    chosen_draft_factors: List[Dict[str, Any]] = []
    corr_lookup = {r["factor_id"]: r["correlations"] for r in corr_matrix}
    for cand_f in eligible_for_draft:
        fid = cand_f["factor_id"]
        if any(abs(float(corr_lookup.get(fid, {}).get(prev["factor_id"]) or 0.0)) >= 0.72 for prev in chosen_draft_factors):
            continue
        chosen_draft_factors.append(cand_f)
        if len(chosen_draft_factors) >= 3:
            break

    draft_dsl: Optional[Dict[str, Any]] = None
    if chosen_draft_factors:
        w_each = round(1.0 / len(chosen_draft_factors), 2)
        terms: List[str] = []
        for idx, cf in enumerate(chosen_draft_factors):
            w_use = round(1.0 - w_each * (len(chosen_draft_factors) - 1), 2) if idx == len(chosen_draft_factors) - 1 else w_each
            terms.append(f"{w_use:.2f} * {cf['dsl_rank_expr']}")
        reb_mode = "daily" if rebalance_days <= 2 else ("monthly" if rebalance_days >= 15 else "weekly")
        top_n_suggest = max(2, min(8, max(2, n_syms // 3)))
        candidate_spec = {
            "name_zh": f"因子合成草案（{'+'.join(cf['name_zh'][:6] for cf in chosen_draft_factors)}）",
            "universe": universe_ref,
            "rebalance": reb_mode,
            "top_n": top_n_suggest,
            "weight_scheme": "inverse_vol",
            "filter": "close > sma_50 and rsi_14 < 78",
            "order_by": " + ".join(terms),
        }
        try:
            compile_strategy_dsl(candidate_spec)
            draft_dsl = candidate_spec
        except Exception:
            draft_dsl = None

    supported_cnt = sum(1 for r in factor_reports if r["lifecycle_state"] == "RESEARCH_SUPPORTED")
    watch_cnt = sum(1 for r in factor_reports if r["lifecycle_state"] == "WATCH")
    unavailable_cnt = sum(1 for r in factor_availability if not r["available"])
    insufficient_cnt = sum(
        1 for r in factor_availability if r["available"] and not r["used_in_result"]
    )
    overall_state = (
        "RESEARCH_SUPPORTED"
        if supported_cnt > 0
        else ("WATCH" if watch_cnt > 0 else (factor_reports[0]["lifecycle_state"] if factor_reports else "EVIDENCE_INSUFFICIENT"))
    )

    summary_plain_zh = (
        f"已在「{universe_label_zh}」（{n_syms} 只有效标的，区间 {eval_dates[0]} 至 {eval_dates[-1]}）完成 {len(factor_reports)} 个因子的无未来函数截面检验："
        f"{supported_cnt} 个通过单因子与双倍成本检验、{watch_cnt} 个弱信号待观察"
        + (f"、{unavailable_cnt} 个因子不可得" if unavailable_cnt else "")
        + (f"、{insufficient_cnt} 个因子样本不足" if insufficient_cnt else "")
        + (f"，并发现 {len(redundant_pairs)} 对高相关冗余因子。" if redundant_pairs else "。")
    )

    disclosures_zh = [
        "时间因果硬约束：所有因子值仅使用截至当日收盘的历史数据，前向收益与分位组合统一按次日开盘价（NEXT_OPEN）成交计算。",
        f"成本与压力测试：分位回测默认按市场规则扣除单边约 {avg_cost_bps:.1f} bps 交易摩擦，并同步给出多头最高组在 2 倍交易成本下的净收益。",
        "幸存者偏差提示：若选定自选分组或静态主题池回测过去，未包含历史退市或剔除成分，结论仅代表研究证据而非未来收益承诺。",
    ]

    return {
        "universe_ref": universe_ref,
        "universe_label_zh": universe_label_zh,
        "symbols_evaluated": n_syms,
        "symbols_skipped": len(prepared.skipped_symbols),
        "markets": list(prepared.markets_present),
        "start_date": eval_dates[0],
        "end_date": eval_dates[-1],
        "trading_days": len(eval_dates),
        "primary_horizon": p_horizon,
        "quantiles_requested": int(quantiles or 5),
        "rebalance_days": int(rebalance_days or 5),
        "lifecycle_state": overall_state,
        "summary_plain_zh": summary_plain_zh,
        "disclosures_zh": disclosures_zh,
        "factor_availability": factor_availability,
        "factors": factor_reports,
        "correlation_matrix": corr_matrix,
        "redundant_pairs": redundant_pairs,
        "suggested_dsl_draft": draft_dsl,
    }


def execute_factor_study_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 45,
    public_only: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve universe/bars, run cross-sectional factor study, log trial, and optionally save study."""
    from engine.portfolio_runner import (
        _caller_supplied_market_data,
        _fetch_bars_parallel,
        _reject_public_market_data_override,
    )

    _reject_public_market_data_override(payload, public_only=public_only)

    raw_fids = payload.get("factor_ids") or ["ret_20d", "volatility_20d", "cmf_20"]
    if isinstance(raw_fids, str):
        raw_fids = [x.strip() for x in raw_fids.split(",") if x.strip()]
    factor_ids = [str(f).strip() for f in raw_fids if str(f).strip() in FACTOR_META_BY_ID][:8]
    if not factor_ids:
        raise ValueError("请至少选择 1 个有效因子（如 ret_20d、volatility_20d、cmf_20）。")

    universe_ref_in = str(payload.get("universe_ref") or payload.get("universe") or "watchlist:all").strip()
    period = str(payload.get("period") or "2y").strip().lower()
    if period not in ("6mo", "1y", "2y", "3y", "5y"):
        period = "2y"
    max_syms = max(3, min(int(payload.get("max_symbols") or max_symbols_cap), max_symbols_cap))
    custom_syms = payload.get("custom_symbols") or payload.get("symbols")
    if isinstance(custom_syms, str):
        custom_syms = [s.strip() for s in custom_syms.replace(";", ",").split(",") if s.strip()]

    bars_override = payload.get("bars_by_symbol")
    caller_supplied_market_data = _caller_supplied_market_data(payload)
    if isinstance(bars_override, Mapping) and bars_override:
        bars_map = {str(k).strip().upper(): list(v) for k, v in bars_override.items() if v}
        norm_ref = universe_ref_in
        label_zh = str(payload.get("universe_label_zh") or f"自定义数据池 ({len(bars_map)} 只)")
    else:
        syms, norm_ref, label_zh, _ = resolve_universe(
            universe_ref=universe_ref_in,
            custom_symbols=custom_syms if isinstance(custom_syms, list) else None,
            max_symbols=max_syms,
            public_only=public_only,
        )
        if not syms:
            raise ValueError(f"标的池「{label_zh}」为空，无法运行因子检验。")
        if progress_cb is not None:
            progress_cb(0, 3, "FETCHING_MARKET_DATA")
        if cancel_check is not None and cancel_check():
            raise InterruptedError("FACTOR_STUDY_CANCELLED")
        bars_map = _fetch_bars_parallel(syms, period=period)

    if not bars_map:
        raise ValueError("未能获取到足够的历史日线数据，请检查行情连接或切换其他分组。")
    market_metadata: Dict[str, Dict[str, str]] = {}
    for sym, bars in bars_map.items():
        first = bars[0] if bars and isinstance(bars[0], Mapping) else {}
        market_metadata[str(sym).strip().upper()] = {
            "source": str(
                first.get("source")
                or first.get("source_id")
                or first.get("data_source")
                or ("caller_supplied" if caller_supplied_market_data else "unknown")
            ),
            "adjustment": str(
                first.get("adjustment")
                or first.get("adjustment_mode")
                or first.get("adj_type")
                or "unknown"
            ),
            "interval": str(first.get("interval") or first.get("timeframe") or "1d"),
            "volume_unit": str(
                first.get("volume_unit")
                or first.get("volume_unit_source")
                or first.get("volume_units")
                or "unknown"
            ),
        }

    prepared = prepare_portfolio_data(
        bars_map,
        min_bars_per_symbol=int(payload.get("min_bars_per_symbol") or 25),
    )
    if progress_cb is not None:
        progress_cb(1, 3, "EVALUATING_FACTORS")

    report = evaluate_factors_cross_section(
        prepared,
        factor_ids=factor_ids,
        universe_ref=norm_ref,
        universe_label_zh=label_zh,
        primary_horizon=int(payload.get("primary_horizon") or 5),
        quantiles=int(payload.get("quantiles") or 5),
        rebalance_days=int(payload.get("rebalance_days") or 5),
        min_cross_section=int(payload.get("min_cross_section") or 4),
        start_date=payload.get("start_date"),
        end_date=payload.get("end_date"),
        pit_fundamentals_by_symbol=payload.get("pit_fundamentals_by_symbol")
        if isinstance(payload.get("pit_fundamentals_by_symbol"), Mapping)
        else None,
    )

    ds_fp = compute_dataset_fingerprint(
        norm_ref,
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
        bars_by_symbol=prepared.ohlcv_by_symbol,
        benchmark_symbol=str(prepared.benchmark_symbol or ""),
        benchmark_bars=prepared.benchmark_df if not prepared.benchmark_df.empty else None,
        market_metadata=market_metadata,
        benchmark_metadata=market_metadata.get(str(prepared.benchmark_symbol or "").upper()),
        timeframe="1d",
    )
    report["execution_stage"] = (
        "SIMULATED_FACTOR_STUDY" if caller_supplied_market_data else "HISTORICAL_FACTOR_STUDY"
    )
    report["data_contract"] = {
        "input_sha256": ds_fp,
        "data_as_of": report.get("end_date"),
        "execution_rule": "NEXT_OPEN",
        "historical_only": not caller_supplied_market_data,
        "synthetic_results": caller_supplied_market_data,
        "data_origin": "CALLER_SUPPLIED" if caller_supplied_market_data else "MARKET_DATA_GATEWAY",
        "simulation_only": caller_supplied_market_data,
        "timeframe": "1d",
    }
    if caller_supplied_market_data:
        report["summary_plain_zh"] = (
            "本次基于调用方自供 K 线，仅作模拟因子推演，不代表真实历史研究结论。"
            + str(report.get("summary_plain_zh") or "")
        )
        report["disclosures_zh"] = [
            "调用方自供行情仅用于模拟研究，结果不得作为真实历史回测、样本外验证或实盘依据。",
            *list(report.get("disclosures_zh") or []),
        ]
    study_name = str(payload.get("name_zh") or "").strip() or f"{label_zh} · {len(factor_ids)}因子检验"
    trial_rec = (
        {"experiment_uid": None}
        if public_only or caller_supplied_market_data
        else record_research_trial(
            run_kind="FACTOR_STUDY",
            name_zh=study_name,
            kind="factor_lab",
            universe_ref=norm_ref,
            dataset_fingerprint=ds_fp,
            trials_count=len(factor_ids),
            status="SUCCEEDED",
            verdict=report["lifecycle_state"],
            summary_zh=report["summary_plain_zh"],
            metrics={
                "factors": [
                    {
                        "factor_id": f["factor_id"],
                        "mean_ic_aligned": f["mean_ic_aligned"],
                        "ic_ir": f["ic_ir"],
                        "lifecycle_state": f["lifecycle_state"],
                    }
                    for f in report["factors"]
                ]
            },
        )
    )
    report["trial_uid"] = trial_rec.get("experiment_uid")

    if bool(payload.get("save_study", False)):
        saved = _save_factor_experiment_row(study_name, report)
        report["saved_experiment_id"] = saved["id"]
        report["experiment_uid"] = saved["experiment_uid"]

    if progress_cb is not None:
        progress_cb(3, 3, "COMPLETED")
    return report


def _save_factor_experiment_row(name_zh: str, report: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        uid = f"fexp_{uuid.uuid4().hex[:12]}"
        fids = [f["factor_id"] for f in (report.get("factors") or [])]
        row = EngineFactorExperiment(
            experiment_uid=uid,
            name_zh=name_zh[:160],
            universe_ref=str(report.get("universe_ref") or "")[:160],
            universe_label_zh=str(report.get("universe_label_zh") or "")[:160],
            factor_ids_json=json.dumps(fids, ensure_ascii=False),
            primary_horizon=int(report.get("primary_horizon") or 5),
            quantiles=int(report.get("quantiles_requested") or 5),
            rebalance_days=int(report.get("rebalance_days") or 5),
            start_date=report.get("start_date"),
            end_date=report.get("end_date"),
            symbols_evaluated=int(report.get("symbols_evaluated") or 0),
            lifecycle_state=str(report.get("lifecycle_state") or "WATCH")[:32],
            summary_plain_zh=str(report.get("summary_plain_zh") or ""),
            report_json=json.dumps(dict(report), ensure_ascii=False),
            draft_dsl_json=json.dumps(report["suggested_dsl_draft"], ensure_ascii=False)
            if report.get("suggested_dsl_draft")
            else None,
            is_archived=False,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {"id": row.id, "experiment_uid": row.experiment_uid}
    finally:
        db.close()


def list_saved_factor_studies(
    limit: int = 30,
    *,
    public_only: bool = False,
) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineFactorExperiment).filter(
            EngineFactorExperiment.is_archived == False  # noqa: E712
        )
        if public_only:
            q = q.filter(
                EngineFactorExperiment.visibility == STRATEGY_VISIBILITY_PUBLIC
            )
        rows = (
            q.order_by(EngineFactorExperiment.created_at.desc(), EngineFactorExperiment.id.desc())
            .limit(max(1, min(int(limit), 100)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for r in rows:
            try:
                fids = json.loads(r.factor_ids_json or "[]")
            except Exception:
                fids = []
            try:
                draft = json.loads(r.draft_dsl_json) if r.draft_dsl_json else None
            except Exception:
                draft = None
            items.append(
                {
                    "id": r.id,
                    "experiment_uid": r.experiment_uid,
                    "name_zh": r.name_zh,
                    "universe_ref": r.universe_ref,
                    "universe_label_zh": r.universe_label_zh,
                    "factor_ids": fids,
                    "primary_horizon": r.primary_horizon,
                    "quantiles": r.quantiles,
                    "rebalance_days": r.rebalance_days,
                    "start_date": r.start_date,
                    "end_date": r.end_date,
                    "symbols_evaluated": r.symbols_evaluated,
                    "lifecycle_state": r.lifecycle_state,
                    "summary_plain_zh": r.summary_plain_zh,
                    "suggested_dsl_draft": draft,
                    "created_at": _iso_utc(r.created_at),
                }
            )
        return {"count": len(items), "items": items}
    finally:
        db.close()


def delete_saved_factor_study(study_id: int) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineFactorExperiment).filter(EngineFactorExperiment.id == int(study_id)).first()
        if row is None:
            raise LookupError("未找到该因子研究记录。")
        row.is_archived = True
        db.commit()
        return {"deleted": True, "id": int(study_id)}
    finally:
        db.close()
