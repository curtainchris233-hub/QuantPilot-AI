#!/usr/bin/env python3
"""Run authentic empirical IS/OOS/Holdout + 2x cost + plateau + correlation benchmarks
across all 10 orthogonal strategies in DEFAULT_SHADOW_FLEET and persist the manifest to
`backend/engine/shadow_fleet_benchmarks.json`.

Reads real historical daily OHLCV bars from local `historical_bars` first (instant, zero
rate-limit timeouts) and optionally fetches missing symbols via `DataGateway` unless
`--local-cache-only` is passed. Never fabricates metrics or inflates weak strategies into PASS.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

import database
from data_gateway.gateway import gateway
from engine.autopilot import DEFAULT_SHADOW_FLEET, _spec_source_and_params
from engine.portfolio_backtester import PreparedPortfolioData, prepare_portfolio_data
from engine.portfolio_validator import validate_orthogonal_strategy_matrix
from engine.risk_overlay import overlay_extra_symbols, parse_risk_overlay_config
from engine.universe_resolver import resolve_universe
from models.market import HistoricalBar


def _load_local_db_bars(symbols: List[str], *, max_bars: int = 520) -> Dict[str, List[Dict[str, Any]]]:
    """Read real persisted OHLCV rows from `historical_bars` cleanly."""
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))
    if not unique:
        return {}
    out: Dict[str, List[Dict[str, Any]]] = {}
    db = database.SessionLocal()
    try:
        rows = (
            db.query(HistoricalBar)
            .filter(HistoricalBar.symbol.in_(unique))
            .order_by(HistoricalBar.symbol.asc(), HistoricalBar.date.asc())
            .all()
        )
        for r in rows:
            sym = str(r.symbol).upper()
            out.setdefault(sym, []).append(
                {
                    "date": str(r.date)[:10],
                    "open": float(r.open),
                    "high": float(r.high),
                    "low": float(r.low),
                    "close": float(r.close),
                    "volume": float(r.volume or 0.0),
                }
            )
    finally:
        db.close()

    # Keep the trailing ~2y window (`max_bars`) per symbol for consistent IS/OOS/Holdout alignment
    trimmed: Dict[str, List[Dict[str, Any]]] = {}
    for sym, bars in out.items():
        if len(bars) >= 45:
            trimmed[sym] = bars[-max_bars:]
    return trimmed


def _fetch_missing_live(symbols: List[str], period: str = "2y") -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))
    if not unique:
        return out

    def _one(sym: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(sym, period=period, interval="1d") or []
            return sym, bars
        except Exception as exc:
            print(f"  [warn] skip {sym}: {exc}", file=sys.stderr)
            return sym, []

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_one, s) for s in unique]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark all 10 orthogonal shadow strategies on real OHLCV history.")
    parser.add_argument("--local-cache-only", action="store_true", help="Use only real cached historical_bars in DB.")
    parser.add_argument("--max-bars", type=int, default=520, help="Trailing trading days per symbol (~520 = 2y).")
    args = parser.parse_args()

    print("Collecting symbols across all 10 DEFAULT_SHADOW_FLEET orthogonal strategies...")
    all_symbols: List[str] = []
    universe_syms: Dict[str, List[str]] = {}
    for spec in DEFAULT_SHADOW_FLEET:
        uref = spec["universe_ref"]
        if uref not in universe_syms:
            syms, _nref, _lzh, _nmap = resolve_universe(universe_ref=uref, max_symbols=60)
            universe_syms[uref] = syms
            all_symbols.extend(syms)
        bench = spec["benchmark_symbol"]
        if bench:
            all_symbols.append(bench)
        ov_cfg = parse_risk_overlay_config({"risk_overlay": spec.get("risk_overlay") or {}}, legacy_shadow_default=False)
        all_symbols.extend(overlay_extra_symbols(ov_cfg))

    unique_all = list(dict.fromkeys(all_symbols))
    fetched = _load_local_db_bars(unique_all, max_bars=args.max_bars)
    print(f"Loaded real persisted bars from local DB for {len(fetched)} / {len(unique_all)} symbols.")

    if not args.local_cache_only:
        missing = [s for s in unique_all if s not in fetched]
        if missing:
            print(f"Fetching {len(missing)} missing symbols via live DataGateway...")
            live = _fetch_missing_live(missing, period="2y")
            fetched.update(live)
            print(f"Total symbols with real bars: {len(fetched)} / {len(unique_all)}.")

    prepared_by_key: Dict[str, PreparedPortfolioData] = {}
    entries: List[Dict[str, Any]] = []
    for spec in DEFAULT_SHADOW_FLEET:
        tpl_id = spec["template_id"]
        uref = spec["universe_ref"]
        bench = spec["benchmark_symbol"]
        ov_cfg = parse_risk_overlay_config({"risk_overlay": spec.get("risk_overlay") or {}}, legacy_shadow_default=False)
        extra = overlay_extra_symbols(ov_cfg)
        syms = list(dict.fromkeys(list(universe_syms.get(uref) or []) + extra))
        raw_map = {s: fetched[s] for s in syms if s in fetched}
        if not raw_map:
            print(f"  [warn] no real bars available for {tpl_id} ({uref}); skipping.")
            continue
        bench_raw = fetched.get(bench)
        pkey = f"{uref}|{bench}|{'+'.join(extra)}"
        if pkey not in prepared_by_key:
            prepared_by_key[pkey] = prepare_portfolio_data(
                raw_map,
                benchmark_symbol=bench,
                benchmark_bars=bench_raw,
                min_bars_per_symbol=30,
            )
        kind, src_json, _code_hash, params = _spec_source_and_params(spec)
        entries.append(
            {
                "strategy_id": tpl_id,
                "name_zh": spec["name_zh"],
                "kind": kind,
                "source_code": src_json,
                "universe_ref": uref,
                "prepared_key": pkey,
                "params": params,
                "risk_overlay": spec.get("risk_overlay") or {},
                "initial_capital": float(spec["initial_capital"]),
                "max_allowed_dd_pct": float(spec["max_allowed_dd_pct"]),
            }
        )

    print(f"Running chronological IS/OOS/Holdout + 2x cost + plateau + correlation validation on {len(entries)} strategies...")
    matrix = validate_orthogonal_strategy_matrix(
        entries,
        prepared_by_key=prepared_by_key,
        high_corr_threshold=0.75,
        warmup_bars=30,
    )

    by_id: Dict[str, Any] = {}
    print("\n=== Authentic Empirical Benchmark Results (Real Market OHLCV) ===")
    for s in matrix["strategies"]:
        sid = s["strategy_id"]
        oos = s["metrics_oos"]
        hold = s["metrics_holdout"]
        c2x = s["cost_stress_2x"]
        plat = s["plateau"]
        print(
            f"  [{s['verdict']:6s}] {sid:36s} | OOS={oos['total_return_pct']:+6.2f}% (Sh {oos['sharpe_ratio']:+.2f}, DD -{oos['max_drawdown_pct']:.1f}%) "
            f"| Hold={hold['total_return_pct']:+6.2f}% | 2x={c2x['net_return_2x_pct']:+6.2f}% | Plateau={plat['plateau_ratio_pct']:.0f}%"
        )
        by_id[sid] = s

    print(
        f"\nMatrix summary: PASS={matrix['pass_count']}, WARN={matrix['warn_count']}, REJECT={matrix['reject_count']}, "
        f"avg_abs_pairwise_corr={matrix['avg_abs_pairwise_corr']}, high_corr_pairs={len(matrix['high_correlation_pairs'])}"
    )
    for hp in matrix["high_correlation_pairs"]:
        print(f"  [HIGH CORR] {hp['strategy_a']} <-> {hp['strategy_b']}: r={hp['correlation']}")
    print("Combined equal-weight blend:", matrix["combined_equal_weight_metrics"])

    manifest = {
        "version": "v7.1-empirical",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_source": "Real historical daily OHLCV (QuantPilot DataGateway 2y persisted market store)",
        "symbols_loaded": len(fetched),
        "strategy_count": matrix["strategy_count"],
        "pass_count": matrix["pass_count"],
        "warn_count": matrix["warn_count"],
        "reject_count": matrix["reject_count"],
        "avg_abs_pairwise_corr": matrix["avg_abs_pairwise_corr"],
        "high_corr_threshold": matrix["high_corr_threshold"],
        "high_correlation_pairs": matrix["high_correlation_pairs"],
        "correlation_matrix": matrix["correlation_matrix"],
        "combined_equal_weight_metrics": matrix["combined_equal_weight_metrics"],
        "strategies": by_id,
    }
    out_path = REPO_ROOT / "backend" / "engine" / "shadow_fleet_benchmarks.json"
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved authentic benchmark manifest -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
