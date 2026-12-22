#!/usr/bin/env python3
"""Reproducible Offline Performance Baseline Suite for QuantPilot AI (v4.5 E01 / A37).

Measures P50 / P75 / P95 latency (ms) and peak RSS memory (MiB) across all 6 canonical workloads
using deterministic synthetic fixtures (`0` external network calls, isolated temp userData dir):
  1. ``cached_bars_2000``  — Local cached 2,000 daily bars read + slice + JSON serialization
  2. ``factor_pool_30``    — Cross-sectional causal factor RankIC/ICIR across 30 symbols
  3. ``factor_pool_300``   — Cross-sectional causal factor RankIC/ICIR across 300 symbols
  4. ``factor_pool_1000``  — Cross-sectional causal factor RankIC/ICIR across 1,000 symbols
  5. ``single_backtest``   — Realistic NEXT_OPEN single-symbol 500-bar backtest + tear-sheet metrics
  6. ``grid_backtest``     — 2D IS+OOS parameter plateau sweep (`run_2d_param_heatmap`)
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
REP_FACTORS = (
    "alpha_tsmom_vol_scaled",
    "alpha_006_neg_open_vol_corr",
    "alpha_012_vol_sign_reversal",
    "alpha_vol_squeeze_ratio",
)


def _current_peak_rss_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        query = kernel.K32GetProcessMemoryInfo
        query.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD)
        query.restype = wintypes.BOOL
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return round(counters.PeakWorkingSetSize / (1024.0 * 1024.0), 2)

    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(float(usage) / (1024.0 * 1024.0), 2)
    return round(float(usage) / 1024.0, 2)


def _trading_dates_ending_at(end_day: date, count: int) -> List[str]:
    days: List[str] = []
    cur = end_day
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur -= timedelta(days=1)
    days.reverse()
    return days


def _build_synthetic_bars(
    rng: np.random.Generator,
    dates: Sequence[str],
    *,
    start_price: float = 120.0,
    drift: float = 0.0005,
    vol: float = 0.018,
) -> List[Dict[str, Any]]:
    n = len(dates)
    rets = rng.normal(loc=drift, scale=vol, size=n)
    closes = start_price * np.exp(np.cumsum(rets))
    intra_spread = np.abs(rng.normal(loc=0.008, scale=0.004, size=n))
    open_gap = rng.normal(loc=0.0, scale=0.004, size=n)
    opens = closes * (1.0 + open_gap)
    highs = np.maximum(opens, closes) * (1.0 + intra_spread)
    lows = np.minimum(opens, closes) * np.maximum(0.5, 1.0 - intra_spread)
    vols = rng.integers(low=1_200_000, high=25_000_000, size=n).astype(float)

    bars: List[Dict[str, Any]] = []
    for i in range(n):
        bars.append(
            {
                "date": dates[i],
                "open": round(float(opens[i]), 4),
                "high": round(float(highs[i]), 4),
                "low": round(float(lows[i]), 4),
                "close": round(float(closes[i]), 4),
                "volume": float(vols[i]),
            }
        )
    return bars


def _build_panel(
    rng: np.random.Generator,
    symbol_count: int,
    dates: Sequence[str],
) -> Dict[str, List[Dict[str, Any]]]:
    panel: Dict[str, List[Dict[str, Any]]] = {}
    for idx in range(symbol_count):
        sym = f"SYN{idx:04d}"
        panel[sym] = _build_synthetic_bars(
            rng,
            dates,
            start_price=float(40.0 + (idx % 90) * 2.5),
            drift=0.0003 if idx % 2 == 0 else -0.0001,
            vol=0.015 + (idx % 5) * 0.002,
        )
    return panel


def _measure_workload(
    fn: Callable[[], Any],
    *,
    warmup_count: int,
    sample_count: int,
) -> Dict[str, Any]:
    for _ in range(max(0, warmup_count)):
        fn()

    samples_ms: List[float] = []
    for _ in range(sample_count):
        t0 = time.perf_counter()
        fn()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        samples_ms.append(round(elapsed_ms, 4))

    arr = np.asarray(samples_ms, dtype=np.float64)
    p50, p75, p95 = np.percentile(arr, [50, 75, 95])
    # Guarantee monotonic rounding safety
    p50_f = round(float(p50), 3)
    p75_f = round(max(float(p75), p50_f), 3)
    p95_f = round(max(float(p95), p75_f), 3)

    return {
        "sample_count": int(len(samples_ms)),
        "warmup_count": int(warmup_count),
        "p50_ms": p50_f,
        "p75_ms": p75_f,
        "p95_ms": p95_f,
        "min_ms": round(float(np.min(arr)), 3),
        "max_ms": round(float(np.max(arr)), 3),
        "mean_ms": round(float(np.mean(arr)), 3),
        "rss_mb": _current_peak_rss_mb(),
        "tail_percentile_note": (
            "stable (N>=30)" if len(samples_ms) >= 30 else "low_sample_batch (N<30)"
        ),
        "raw_samples_ms": [round(x, 3) for x in samples_ms],
    }


def run_benchmark_suite(mode: str = "quick") -> Dict[str, Any]:
    if mode not in ("quick", "full"):
        raise ValueError(f"Unsupported mode: {mode!r}. Expected 'quick' or 'full'.")

    with tempfile.TemporaryDirectory(prefix="quantpilot_bench_") as tmp_dir:
        os.environ["QUANTPILOT_USER_DATA_DIR"] = tmp_dir
        os.environ["ENABLE_SCHEDULER"] = "false"
        os.environ.pop("DATABASE_URL", None)

        backend_str = str(BACKEND_DIR)
        if backend_str not in sys.path:
            sys.path.insert(0, backend_str)

        from config import get_sqlite_db_path, sqlite_url_for_path
        import database
        from database import SessionLocal, ensure_market_tables, rebind_database_engine
        from models.market import HistoricalBar
        from data_gateway.gateway import _last_expected_trading_day, gateway
        from strategy_lab.factors import evaluate_cross_sectional_panel_factors
        from backtest.engine import BacktestEngine
        from backtest.robustness import run_2d_param_heatmap

        rebind_database_engine(sqlite_url_for_path(get_sqlite_db_path(ensure_dirs=True)))
        ensure_market_tables()

        network_calls = 0
        orig_fetch_live_bars = gateway._fetch_live_bars_chain

        def _blocked_live_bars(*_args: Any, **_kwargs: Any):
            nonlocal network_calls
            network_calls += 1
            raise RuntimeError("Offline benchmark invariant violated: live network call attempted!")

        gateway._fetch_live_bars_chain = _blocked_live_bars  # type: ignore[method-assign]
        try:
            rng = np.random.default_rng(42)
            end_trading_day = _last_expected_trading_day(datetime.now(timezone.utc).date())
            dates_2200 = _trading_dates_ending_at(end_trading_day, 2200)
            bars_2200 = _build_synthetic_bars(rng, dates_2200, start_price=110.0)
            bars_500 = bars_2200[-500:]

            from storage.local_market_store import local_market_store

            with SessionLocal() as db:
                db.bulk_save_objects(
                    [
                        HistoricalBar(
                            symbol="NVDA",
                            date=b["date"],
                            open=b["open"],
                            high=b["high"],
                            low=b["low"],
                            close=b["close"],
                            adj_close=b["close"],
                            volume=b["volume"],
                            source="synthetic_bench",
                            adjustment_mode="adjusted",
                            market_tz="America/New_York",
                            currency="USD",
                        )
                        for b in bars_2200
                    ]
                )
                db.commit()

            local_market_store.commit_snapshot(
                symbol="NVDA",
                raw_bars=bars_2200,
                interval="1d",
                source_id="yahoo_v8",
                adjustment="raw",
                quality="EOD",
                mode="replace",
            )
            start_2000 = dates_2200[-2000]
            end_2000 = dates_2200[-1]

            factor_bar_len = 90 if mode == "full" else 72
            factor_dates = dates_2200[-factor_bar_len:]
            pool_1000 = _build_panel(rng, 1000, factor_dates)
            keys_1000 = list(pool_1000.keys())
            pool_30 = {k: pool_1000[k] for k in keys_1000[:30]}
            pool_300 = {k: pool_1000[k] for k in keys_1000[:300]}

            def _bench_cached_bars_2000() -> int:
                snap = local_market_store.query_snapshot(
                    "NVDA",
                    interval="1d",
                    adjustment="raw",
                    start=start_2000,
                    end=end_2000,
                )
                if not snap or snap["row_count"] != 2000:
                    raise RuntimeError(
                        f"Expected 2000 DuckDB-pushed Parquet bars, got {snap['row_count'] if snap else None}"
                    )
                payload = json.dumps(snap["bars"])
                return len(payload)

            def _bench_factor_30() -> int:
                res = evaluate_cross_sectional_panel_factors(
                    pool_30, horizon=5, factor_ids=REP_FACTORS
                )
                if not res.get("success"):
                    raise RuntimeError(f"factor_pool_30 failed: {res}")
                return len(res.get("factors") or [])

            def _bench_factor_300() -> int:
                res = evaluate_cross_sectional_panel_factors(
                    pool_300, horizon=5, factor_ids=REP_FACTORS
                )
                if not res.get("success"):
                    raise RuntimeError(f"factor_pool_300 failed: {res}")
                return len(res.get("factors") or [])

            def _bench_factor_1000() -> int:
                res = evaluate_cross_sectional_panel_factors(
                    pool_1000, horizon=5, factor_ids=REP_FACTORS
                )
                if not res.get("success"):
                    raise RuntimeError(f"factor_pool_1000 failed: {res}")
                return len(res.get("factors") or [])

            def _bench_single_backtest() -> float:
                res = BacktestEngine.run_backtest(
                    "NVDA",
                    bars_500,
                    strategy_id="ma_trend_cross",
                )
                return float((res.get("metrics") or {}).get("total_return_pct") or 0.0)

            def _bench_grid_backtest() -> int:
                if mode == "quick":
                    res = run_2d_param_heatmap(
                        symbol="NVDA",
                        bars=bars_500,
                        strategy_id="ma_trend_cross",
                        x_values=[5, 10, 20],
                        y_values=[25, 40, 60],
                    )
                else:
                    res = run_2d_param_heatmap(
                        symbol="NVDA",
                        bars=bars_500,
                        strategy_id="ma_trend_cross",
                    )
                if not res.get("success"):
                    raise RuntimeError(f"grid_backtest failed: {res}")
                return len(res.get("cells") or [])

            benchmarks: Dict[str, Any] = {
                "cached_bars_2000": _measure_workload(
                    _bench_cached_bars_2000,
                    warmup_count=2 if mode == "full" else 1,
                    sample_count=30 if mode == "full" else 5,
                ),
                "factor_pool_30": _measure_workload(
                    _bench_factor_30,
                    warmup_count=1 if mode == "full" else 0,
                    sample_count=5 if mode == "full" else 2,
                ),
                "factor_pool_300": _measure_workload(
                    _bench_factor_300,
                    warmup_count=0,
                    sample_count=3 if mode == "full" else 1,
                ),
                "factor_pool_1000": _measure_workload(
                    _bench_factor_1000,
                    warmup_count=0,
                    sample_count=3 if mode == "full" else 1,
                ),
                "single_backtest": _measure_workload(
                    _bench_single_backtest,
                    warmup_count=2 if mode == "full" else 1,
                    sample_count=30 if mode == "full" else 5,
                ),
                "grid_backtest": _measure_workload(
                    _bench_grid_backtest,
                    warmup_count=0,
                    sample_count=3 if mode == "full" else 2,
                ),
            }

            if network_calls != 0:
                raise RuntimeError(f"Expected 0 network calls, observed {network_calls}")

            return {
                "schema_version": "1.1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "mode": mode,
                "network_calls": network_calls,
                "rng_seed": 42,
                "environment": {
                    "os": platform.system(),
                    "os_release": platform.release(),
                    "machine": platform.machine(),
                    "python_version": platform.python_version(),
                    "cpu_count": os.cpu_count() or 1,
                },
                "peak_rss_mb": _current_peak_rss_mb(),
                "benchmarks": benchmarks,
            }
        finally:
            gateway._fetch_live_bars_chain = orig_fetch_live_bars  # type: ignore[method-assign]
            try:
                database.engine.dispose()
            except Exception:
                pass


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Run reproducible offline QuantPilot E01 benchmarks.")
    parser.add_argument(
        "--mode",
        choices=("quick", "full"),
        default="quick",
        help="Benchmark sample profile ('quick' for CI/unit tests, 'full' for N>=30 interactive / N>=3 batch dossier)",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Optional output path for structured JSON benchmark results",
    )
    args = parser.parse_args()

    report = run_benchmark_suite(mode=args.mode)
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    if args.json_out:
        out_path = Path(args.json_out)
        if not out_path.is_absolute():
            out_path = (Path.cwd() / out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.parent / f".{out_path.name}.tmp"
        tmp_path.write_text(rendered, encoding="utf-8")
        os.replace(tmp_path, out_path)
        print(f"Wrote benchmark report ({args.mode}) -> {out_path}")
    else:
        print(rendered, end="")

    for name, metrics in report["benchmarks"].items():
        print(
            f"  [{name}] n={metrics['sample_count']} "
            f"P50={metrics['p50_ms']:.2f}ms P75={metrics['p75_ms']:.2f}ms "
            f"P95={metrics['p95_ms']:.2f}ms RSS={metrics['rss_mb']:.1f}MiB"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
