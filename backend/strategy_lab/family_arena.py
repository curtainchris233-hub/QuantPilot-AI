"""Honest 8-Strategy-Family Cross-Market 12-Stage Benchmark Arena (`v4.2.0` · Milestone M2).

Evaluates all 8 Priority Quantitative Strategy Families side-by-side through the identical
pre-frozen M1 12-stage validation pipeline (`NEXT_OPEN` fills, realistic CN/HK/US/Crypto fees,
Sealed Holdout OOS, Purged WFO, 2D Plateau, Regime Split, 2x Cost Stress, Politis-Romano Bootstrap,
and DSR/PBO/CPCV), disclosing both validated winners and eliminated strategies with exact root causes.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from backtest.strategies import STRATEGY_FAMILY_CATALOG, get_available_strategies
from data_gateway.symbols import resolve_symbol_identity
from strategy_lab.indicators import normalize_market_code
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
from strategy_lab.verifier import run_12_stage_validation


def run_8_family_benchmark_arena(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    crypto_symbol: str = "BTC-USDT",
    crypto_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    equity_fallback_symbol: str = "QQQ",
    equity_fallback_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    interval: str = "1d",
    initial_capital: float = 100000.0,
    allow_holdout_retest: bool = True,
) -> Dict[str, Any]:
    """Run all 8 canonical strategy families through the frozen 12-stage verifier and rank honestly."""
    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    base_mkt = normalize_market_code(canon_sym, ident.get("market"))
    catalog = get_available_strategies()

    clean_primary_bars = [dict(b) for b in (bars or ())]
    clean_crypto_bars = [dict(b) for b in crypto_bars] if crypto_bars else None
    clean_eq_bars = [dict(b) for b in equity_fallback_bars] if equity_fallback_bars else None

    entries: List[Dict[str, Any]] = []

    for fam in STRATEGY_FAMILY_CATALOG:
        fid = fam["family_id"]
        sid = fam["primary_strategy_id"]
        spec = catalog[sid]
        allowed_mkts = list(spec.get("applicable_markets") or ["CN", "HK", "US", "CRYPTO"])

        eval_sym = canon_sym
        eval_mkt = base_mkt
        eval_bars: Optional[List[Dict[str, Any]]] = clean_primary_bars

        if base_mkt not in allowed_mkts:
            if "CRYPTO" in allowed_mkts and clean_crypto_bars:
                eval_sym = resolve_symbol_identity(crypto_symbol)["canonical"]
                eval_mkt = "CRYPTO"
                eval_bars = clean_crypto_bars
            elif any(m in allowed_mkts for m in ("US", "CN", "HK")) and clean_eq_bars:
                eq_ident = resolve_symbol_identity(equity_fallback_symbol)
                eval_sym = eq_ident["canonical"]
                eval_mkt = normalize_market_code(eval_sym, eq_ident.get("market"))
                eval_bars = clean_eq_bars
            else:
                entries.append(
                    {
                        "family_id": fid,
                        "family_name_zh": fam["name_zh"],
                        "strategy_id": sid,
                        "strategy_name": spec["name"],
                        "economic_thesis": fam["economic_thesis"],
                        "symbol_tested": canon_sym,
                        "market_tested": base_mkt,
                        "allowed_markets": allowed_mkts,
                        "overall_status": "NOT_APPLICABLE_MARKET",
                        "core_10_passed": False,
                        "passed_stages_count": 0,
                        "oos_return_pct": None,
                        "oos_sharpe": None,
                        "dsr_pct": None,
                        "pbo": None,
                        "stress_2x_return_pct": None,
                        "validation_id": None,
                        "failed_stages": [],
                        "failure_reasons": [f"策略仅适用于 {allowed_mkts}，未对 {base_mkt} 标的强行套用"],
                        "recommendation_zh": f"经济逻辑隔离：该策略家族仅适用于 {', '.join(allowed_mkts)} 市场。",
                    }
                )
                continue

        rep = run_12_stage_validation(
            symbol=eval_sym,
            bars=eval_bars or [],
            strategy_id=sid,
            strategy_params=dict(spec.get("default_params") or {}),
            interval=interval,
            initial_capital=initial_capital,
            allow_holdout_retest=allow_holdout_retest,
        )
        failed_stages = [
            {
                "stage_num": st["stage_num"],
                "key": st["key"],
                "name_zh": st["name_zh"],
                "summary_zh": st["summary_zh"],
            }
            for st in (rep.get("stages") or [])
            if st["stage_num"] <= 10 and st["status"] != "PASS"
        ]
        entries.append(
            {
                "family_id": fid,
                "family_name_zh": fam["name_zh"],
                "strategy_id": sid,
                "strategy_name": spec["name"],
                "economic_thesis": fam["economic_thesis"],
                "symbol_tested": eval_sym,
                "market_tested": eval_mkt,
                "allowed_markets": allowed_mkts,
                "overall_status": rep.get("overall_status", "REJECTED"),
                "core_10_passed": bool(rep.get("core_10_passed")),
                "passed_stages_count": int(rep.get("passed_stages_count") or 0),
                "oos_return_pct": rep.get("oos_return_pct"),
                "oos_sharpe": rep.get("oos_sharpe"),
                "dsr_pct": rep.get("dsr_pct"),
                "pbo": rep.get("pbo"),
                "stress_2x_return_pct": rep.get("stress_2x_return_pct"),
                "validation_id": rep.get("id"),
                "failed_stages": failed_stages,
                "failure_reasons": rep.get("failure_reasons") or [],
                "recommendation_zh": rep.get("recommendation_zh") or "",
            }
        )

    entries.sort(
        key=lambda e: (
            2 if e["core_10_passed"] else (0 if e["overall_status"] == "NOT_APPLICABLE_MARKET" else 1),
            e["oos_sharpe"] if e.get("oos_sharpe") is not None else -999.0,
            e["passed_stages_count"],
        ),
        reverse=True,
    )

    validated_cnt = sum(1 for e in entries if e["core_10_passed"])
    eliminated_cnt = sum(
        1
        for e in entries
        if not e["core_10_passed"] and e["overall_status"] != "NOT_APPLICABLE_MARKET"
    )
    na_cnt = sum(1 for e in entries if e["overall_status"] == "NOT_APPLICABLE_MARKET")

    return {
        "primary_symbol": canon_sym,
        "primary_market": base_mkt,
        "interval": interval,
        "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
        "families_total": len(entries),
        "validated_count": validated_cnt,
        "eliminated_count": eliminated_cnt,
        "not_applicable_count": na_cnt,
        "honesty_statement_zh": (
            f"本次八大策略族比武严格沿用预冻结 12 阶门槛（OOS Sharpe ≥ {DEFAULT_FROZEN_THRESHOLDS['min_oos_sharpe']}、"
            f"DSR ≥ {DEFAULT_FROZEN_THRESHOLDS['min_dsr_pct']}%、PBO ≤ {DEFAULT_FROZEN_THRESHOLDS['max_pbo']}、"
            f"2x 摩擦净收益 > 0%）：通过 {validated_cnt} 族，诚实淘汰/待改进 {eliminated_cnt} 族，跨市场隔离 {na_cnt} 族（全部试错均已记入不可篡改试验台账）。"
        ),
        "leaderboard": entries,
    }
