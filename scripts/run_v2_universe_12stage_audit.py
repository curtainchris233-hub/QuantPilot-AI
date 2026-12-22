#!/usr/bin/env python3
"""QuantPilot AI — Repeatable Multi-Symbol 12-Stage Scientific Strategy Audit CLI.

Runs the non-bypassable 12-stage institutional verification pipeline across all canonical V2
strategies (`A1`, `B1`, `D1`, `C1`, `E1`, `F1`, `H1`) on the local Parquet lake (`LocalMarketStore`).

Defaults to `--dry-run` (`persist=False`) so exploratory reruns NEVER contaminate the one-shot
sealed holdout lock; pass `--persist` to write official sealed reports into SQLite and hydrate
the 5-Pillar Comparison Registry with live measured metrics.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


def _ensure_backend_path() -> None:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))


def run_audit(
    *,
    strategies: List[str] | None = None,
    interval: str = "1d",
    persist: bool = False,
    json_out: Path | None = None,
) -> List[Dict[str, Any]]:
    _ensure_backend_path()
    from api.v2_strategy import (
        CANONICAL_ORDER,
        CANONICAL_STRATEGIES,
        _discover_universe_us_symbols,
        _generate_canonical_signals,
        _load_closed_bars_for_symbol,
        _simulate_causal_next_open,
    )
    from config import settings
    from strategy_lab.universe_verifier import run_universe_12_stage_validation
    from strategy_spec.schema_v2 import compile_and_audit_spec

    target_list = list(strategies) if strategies else list(CANONICAL_ORDER)
    symbols = _discover_universe_us_symbols(None, interval=interval)
    loaded = {}
    for sym in symbols:
        res = _load_closed_bars_for_symbol(sym, interval=interval, adjustment="raw", include_user_imported=True)
        if res is not None and len(res[0]) >= 140:
            loaded[sym] = res

    if len(loaded) < 3:
        raise RuntimeError(
            f"Local Parquet lake has only {len(loaded)} US {interval} symbols (>=140 bars); "
            "run scripts/hydrate_local_research_lake.py first."
        )

    mode_lbl = "OFFICIAL SEALED PERSIST" if persist else "DRY-RUN PREVIEW (unsealed)"
    print(f"QuantPilot AI {settings.APP_VERSION} — 12-Stage Universe Audit [{mode_lbl}]")
    print(f"Universe: {len(loaded)} US {interval} symbols ({', '.join(sorted(loaded.keys())[:8])}...)")
    print("-" * 108)

    results: List[Dict[str, Any]] = []
    for cid in target_list:
        cfg = CANONICAL_STRATEGIES.get(cid)
        if cfg is None:
            print(f"SKIP unknown strategy_id={cid}")
            continue
        spec = cfg["spec"]
        audit = compile_and_audit_spec(spec)
        t0 = time.perf_counter()
        res = run_universe_12_stage_validation(
            canonical_strategy_id=cid,
            db_strategy_id=str(cfg["db_aliases"][0]),
            strategy_title=spec.title,
            spec_snapshot_hash=audit.snapshot_hash or cid,
            signal_fn=lambda df, c=cid: _generate_canonical_signals(c, df),
            simulate_fn=_simulate_causal_next_open,
            loaded_symbols=loaded,
            benchmark_symbol="SPY",
            interval=interval,
            persist=persist,
        )
        dt = time.perf_counter() - t0
        results.append(res)
        s_str = " ".join(f"S{s['stage_num']}:{s['status'][0]}" for s in res["stages"][:10])
        print(
            f"{cid:20s} | {dt:4.2f}s | {res['passed_stages_count']:2d}/12 "
            f"| IS={res['is_sharpe']:+.2f} OOS={res['oos_sharpe']:+.2f} "
            f"Ret={res['oos_return_pct']:+6.2f}% 2x={res['stress_2x_return_pct']:+6.2f}% "
            f"DSR={res['dsr_pct']:5.1f}% PBO={res['pbo']} | {s_str}"
        )

    print("-" * 108)
    core10_cnt = sum(1 for r in results if r.get("core_10_passed"))
    print(f"Summary: {core10_cnt}/{len(results)} passed S1-S10 core gates (S11 forward shadow >=14d & >=10 trades still required for RETAIN).")

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote audit JSON -> {json_out}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the QuantPilot AI multi-symbol 12-stage strategy audit.")
    parser.add_argument("--interval", default="1d", choices=["1d", "4h"], help="Bar interval (default: 1d)")
    parser.add_argument("--persist", action="store_true", help="Persist official sealed holdout reports to SQLite")
    parser.add_argument("--strategy", action="append", help="Specific canonical strategy_id (repeatable); default all 7")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional output path for JSON audit report")
    args = parser.parse_args()

    run_audit(strategies=args.strategy, interval=args.interval, persist=args.persist, json_out=args.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
