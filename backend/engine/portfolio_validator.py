"""Portfolio-Level Empirical Anti-Overfitting Validator & Orthogonality Matrix (V7.1).

Provides honest, zero-lookahead validation for `dsl_cross_section`, `builtin_portfolio`,
and `strategy_v2` multi-asset strategies:
1. Chronological IS (50%) / Walk-Forward OOS (30%) / Blind Holdout (20%) split.
2. 1x vs 2x realistic transaction cost & slippage stress survival.
3. Parameter neighborhood plateau robustness (`plateau_ratio_pct`).
4. Cross-strategy pairwise daily return correlation matrix (`correlation_matrix`) and
   high-correlation warning guard (`|r| >= 0.75`) for portfolio orthogonality & auto-promotion.
5. Honest admission grading (`PASS` | `WARN` | `REJECT`) — never inflates weak OOS/Holdout
   results into `PASS`.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from engine.evolution import _split_three_windows
from engine.portfolio_backtester import PreparedPortfolioData, run_portfolio_backtest


def extract_daily_return_series(equity_curve: Sequence[Mapping[str, Any]]) -> pd.Series:
    """Convert a backtest or shadow equity curve into a date-indexed daily simple return Series."""
    if not equity_curve or len(equity_curve) < 2:
        return pd.Series(dtype=float)
    dates = [str(pt["date"])[:10] for pt in equity_curve if pt.get("date") and pt.get("equity") is not None]
    vals = [float(pt["equity"]) for pt in equity_curve if pt.get("date") and pt.get("equity") is not None]
    if len(vals) < 2:
        return pd.Series(dtype=float)
    s = pd.Series(vals, index=dates, dtype=float)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    rets = s.pct_change().dropna()
    return rets.replace([np.inf, -np.inf], np.nan).dropna()


def compute_pairwise_return_correlation(
    rets_a: pd.Series,
    rets_b: pd.Series,
    *,
    min_overlap: int = 15,
) -> Optional[float]:
    """Compute Pearson correlation between two date-indexed daily return series."""
    if rets_a is None or rets_b is None or rets_a.empty or rets_b.empty:
        return None
    aligned = pd.concat([rets_a.rename("a"), rets_b.rename("b")], axis=1, join="inner").dropna()
    if len(aligned) < min_overlap:
        return None
    std_a = float(aligned["a"].std(ddof=1))
    std_b = float(aligned["b"].std(ddof=1))
    if not (math.isfinite(std_a) and math.isfinite(std_b) and std_a > 1e-12 and std_b > 1e-12):
        return 0.0
    corr = float(aligned["a"].corr(aligned["b"]))
    if not math.isfinite(corr):
        return None
    return round(max(-1.0, min(1.0, corr)), 4)


def _neighbor_param_variants(
    kind: str,
    source_code: str,
    base_params: Mapping[str, Any],
    universe_size: int,
) -> List[Dict[str, Any]]:
    """Build deterministic local neighborhood perturbations around baseline params for plateau audit."""
    base = dict(base_params or {})
    parsed_src: Dict[str, Any] = {}
    try:
        obj = json.loads(source_code or "{}")
        if isinstance(obj, Mapping):
            parsed_src = dict(obj)
    except Exception:
        parsed_src = {}

    base_top_n = int(base.get("top_n") or parsed_src.get("top_n") or 4)
    base_reb = str(base.get("rebalance") or parsed_src.get("rebalance") or "weekly").lower()
    base_ws = str(base.get("weight_scheme") or parsed_src.get("weight_scheme") or "inverse_vol").lower()

    variants: List[Dict[str, Any]] = []
    max_n = max(1, min(universe_size, 15))
    for delta in (-1, 1):
        cand_n = max(1, min(max_n, base_top_n + delta))
        if cand_n != base_top_n:
            variants.append({**base, "top_n": cand_n})

    alt_ws = "equal" if base_ws != "equal" else "inverse_vol"
    variants.append({**base, "weight_scheme": alt_ws})

    if kind == "dsl_cross_section":
        alt_reb = "monthly" if base_reb == "weekly" else "weekly"
        variants.append({**base, "rebalance": alt_reb})
    elif kind == "builtin_portfolio":
        aid = str(parsed_src.get("adapter_id") or "").lower()
        if aid == "pead_catalyst_drift":
            base_hold = int(base.get("hold_bars") or (parsed_src.get("params") or {}).get("hold_bars") or 10)
            variants.append({**base, "hold_bars": max(5, base_hold - 3)})
            variants.append({**base, "hold_bars": min(20, base_hold + 3)})
        elif aid == "crypto_liquidity_orderflow":
            base_z = float(base.get("entry_z") or (parsed_src.get("params") or {}).get("entry_z") or 0.55)
            variants.append({**base, "entry_z": round(max(0.25, base_z - 0.15), 2)})
            variants.append({**base, "entry_z": round(min(1.2, base_z + 0.15), 2)})
        elif aid == "chanlun_multitimeframe_resonance":
            base_adx = float(base.get("min_adx") or (parsed_src.get("params") or {}).get("min_adx") or 15.0)
            variants.append({**base, "min_adx": max(10.0, base_adx - 3.0)})
            variants.append({**base, "min_adx": min(25.0, base_adx + 3.0)})
        else:
            alt_reb = "weekly" if base_reb == "monthly" else "monthly"
            variants.append({**base, "rebalance": alt_reb})

    # Deduplicate while capping at 4 fast neighborhood probes
    seen: set[str] = set()
    deduped: List[Dict[str, Any]] = []
    for v in variants:
        sig = json.dumps(v, sort_keys=True, ensure_ascii=False)
        if sig not in seen:
            seen.add(sig)
            deduped.append(v)
        if len(deduped) >= 4:
            break
    return deduped


def _classify_empirical_verdict(
    *,
    is_m: Mapping[str, Any],
    oos_m: Mapping[str, Any],
    hold_m: Mapping[str, Any],
    full_1x_m: Mapping[str, Any],
    full_2x_m: Mapping[str, Any],
    plateau_ratio_pct: float,
    max_allowed_dd_pct: float,
) -> Tuple[str, str, List[str]]:
    """Honestly classify strategy into PASS | WARN | REJECT with plain-Chinese diagnostics."""
    oos_ret = float(oos_m.get("total_return_pct") or 0.0)
    oos_sh = float(oos_m.get("sharpe_ratio") or 0.0)
    oos_dd = float(oos_m.get("max_drawdown_pct") or 0.0)
    hold_ret = float(hold_m.get("total_return_pct") or 0.0)
    hold_sh = float(hold_m.get("sharpe_ratio") or 0.0)
    hold_dd = float(hold_m.get("max_drawdown_pct") or 0.0)
    r1 = float(full_1x_m.get("total_return_pct") or 0.0)
    r2 = float(full_2x_m.get("total_return_pct") or 0.0)
    trades = int(full_1x_m.get("trade_count") or 0)
    survives_2x = bool(r2 > 0.0 or (r1 > 0.0 and r2 >= -2.0))

    reasons: List[str] = []
    dd_cap = max(12.0, float(max_allowed_dd_pct or 20.0))

    if trades < 2:
        reasons.append(f"样本期内总成交仅 {trades} 笔，交易样本过少。")
    if not survives_2x:
        reasons.append(f"2× 成本压力下收益由 {r1:+.2f}% 降至 {r2:+.2f}%，抗摩擦能力偏弱。")
    if oos_sh < 0.35 or oos_ret <= -2.0:
        reasons.append(f"样本外（OOS）表现偏弱（收益 {oos_ret:+.2f}%，夏普 {oos_sh:.2f}）。")
    if hold_ret <= -4.0 or hold_sh < 0.0:
        reasons.append(f"盲测保留区（Holdout）回落（收益 {hold_ret:+.2f}%，夏普 {hold_sh:.2f}）。")
    if oos_dd > dd_cap or hold_dd > dd_cap * 1.15:
        reasons.append(f"样本外/盲测最大回撤（-{max(oos_dd, hold_dd):.1f}%）超出容忍红线（-{dd_cap:.0f}%）。")
    if plateau_ratio_pct < 50.0:
        reasons.append(f"参数邻域高原稳健比仅 {plateau_ratio_pct:.0f}%（<50%），存在单点参数敏感风险。")

    # Strict honest PASS bar
    if (
        trades >= 4
        and survives_2x
        and oos_sh >= 0.35
        and oos_ret > -2.0
        and hold_ret > -4.0
        and oos_dd <= dd_cap
        and hold_dd <= dd_cap * 1.15
        and plateau_ratio_pct >= 50.0
    ):
        summary = (
            f"实证准入通过（PASS）：OOS 收益 {oos_ret:+.2f}%（夏普 {oos_sh:.2f}），"
            f"盲测区 {hold_ret:+.2f}%（夏普 {hold_sh:.2f}），2× 成本下 {r2:+.2f}%，"
            f"参数高原稳健比 {plateau_ratio_pct:.0f}%。"
        )
        return "PASS", summary, []

    # Severe collapse -> REJECT
    if (oos_ret <= -15.0 and hold_ret <= -10.0) or max(oos_dd, hold_dd) > dd_cap * 1.8:
        summary = f"实证检验拒绝（REJECT）：{' '.join(reasons[:3])}"
        return "REJECT", summary, reasons

    # Otherwise honestly grade as WARN (eligible for VIRTUAL_PAPER proving ground, NOT FORMAL_NOTIFY!)
    summary = (
        f"实证观察评级（WARN，仅入虚拟影子盘验证，不粉饰为 PASS）："
        f"OOS {oos_ret:+.2f}%（夏普 {oos_sh:.2f}），盲测区 {hold_ret:+.2f}%，"
        f"2× 成本 {r2:+.2f}%，高原比 {plateau_ratio_pct:.0f}%。"
        + (f" 提示：{' '.join(reasons[:2])}" if reasons else "")
    )
    return "WARN", summary, reasons


def validate_portfolio_strategy_empirical(
    *,
    strategy_id: str,
    name_zh: str,
    kind: str,
    source_code: str,
    prepared: PreparedPortfolioData,
    universe_ref: str,
    params: Optional[Mapping[str, Any]] = None,
    risk_overlay: Optional[Mapping[str, Any]] = None,
    initial_capital: float = 100000.0,
    max_allowed_dd_pct: float = 20.0,
    warmup_bars: int = 30,
) -> Dict[str, Any]:
    """Run chronological IS/OOS/Holdout + 2x cost stress + parameter plateau validation."""
    windows = _split_three_windows(prepared.all_dates, warmup_bars=warmup_bars)
    base_params = dict(params or {})

    def _run_slice(
        start_d: str,
        end_d: str,
        *,
        cost_mult: float = 1.0,
        override_params: Optional[Mapping[str, Any]] = None,
        lightweight: bool = True,
    ) -> Dict[str, Any]:
        return run_portfolio_backtest(
            kind=kind,
            source_code=source_code,
            prepared=prepared,
            name_zh=name_zh,
            universe_ref=universe_ref,
            params=override_params if override_params is not None else base_params,
            initial_capital=initial_capital,
            realistic_costs=True,
            cost_multiplier=cost_mult,
            risk_overlay=risk_overlay,
            start_date=start_d,
            end_date=end_d,
            warmup_bars=0,
            lightweight=lightweight,
        )

    full_1x = _run_slice(windows["full"][0], windows["full"][1], cost_mult=1.0, lightweight=False)
    full_2x = _run_slice(windows["full"][0], windows["full"][1], cost_mult=2.0, lightweight=True)
    is_res = _run_slice(windows["is"][0], windows["is"][1], cost_mult=1.0, lightweight=True)
    oos_res = _run_slice(windows["oos"][0], windows["oos"][1], cost_mult=1.0, lightweight=True)
    hold_res = _run_slice(windows["holdout"][0], windows["holdout"][1], cost_mult=1.0, lightweight=True)

    # Parameter neighborhood plateau probe on OOS window
    neighbors = _neighbor_param_variants(kind, source_code, base_params, len(prepared.ohlcv_by_symbol))
    plateau_rows: List[Dict[str, Any]] = []
    robust_hits = 0
    for cand_p in neighbors:
        try:
            n_res = _run_slice(
                windows["oos"][0],
                windows["oos"][1],
                cost_mult=1.0,
                override_params=cand_p,
                lightweight=True,
            )
            nm = n_res["metrics"]
            n_ret = float(nm.get("total_return_pct") or 0.0)
            n_sh = float(nm.get("sharpe_ratio") or 0.0)
            n_dd = float(nm.get("max_drawdown_pct") or 0.0)
            ok = n_ret > -3.0 and n_sh > 0.0 and n_dd <= max(15.0, max_allowed_dd_pct * 1.25)
            if ok:
                robust_hits += 1
            plateau_rows.append(
                {
                    "params": cand_p,
                    "oos_return_pct": round(n_ret, 2),
                    "oos_sharpe": round(n_sh, 3),
                    "oos_max_dd_pct": round(n_dd, 2),
                    "robust": ok,
                }
            )
        except Exception:
            plateau_rows.append({"params": cand_p, "robust": False})

    plateau_ratio_pct = round((robust_hits / max(1, len(neighbors))) * 100.0, 1) if neighbors else 100.0

    verdict, summary_zh, warnings_zh = _classify_empirical_verdict(
        is_m=is_res["metrics"],
        oos_m=oos_res["metrics"],
        hold_m=hold_res["metrics"],
        full_1x_m=full_1x["metrics"],
        full_2x_m=full_2x["metrics"],
        plateau_ratio_pct=plateau_ratio_pct,
        max_allowed_dd_pct=max_allowed_dd_pct,
    )

    m1 = full_1x["metrics"]
    m2 = full_2x["metrics"]
    r1 = float(m1.get("total_return_pct") or 0.0)
    r2 = float(m2.get("total_return_pct") or 0.0)

    return {
        "strategy_id": strategy_id,
        "name_zh": name_zh,
        "kind": kind,
        "universe_ref": universe_ref,
        "code_hash": full_1x["code_hash"],
        "verdict": verdict,
        "verdict_summary_zh": summary_zh,
        "warnings_zh": warnings_zh,
        "windows": {k: {"start": v[0], "end": v[1]} for k, v in windows.items()},
        "metrics_full_1x": m1,
        "metrics_is": is_res["metrics"],
        "metrics_oos": oos_res["metrics"],
        "metrics_holdout": hold_res["metrics"],
        "cost_stress_2x": {
            "net_return_1x_pct": round(r1, 2),
            "net_return_2x_pct": round(r2, 2),
            "return_erosion_pct": round(r1 - r2, 2),
            "sharpe_1x": round(float(m1.get("sharpe_ratio") or 0.0), 3),
            "sharpe_2x": round(float(m2.get("sharpe_ratio") or 0.0), 3),
            "survives_2x_cost": bool(r2 > 0.0 or (r1 > 0.0 and r2 >= -2.0)),
        },
        "plateau": {
            "neighbors_tested": len(plateau_rows),
            "robust_neighbors": robust_hits,
            "plateau_ratio_pct": plateau_ratio_pct,
            "samples": plateau_rows,
        },
        "risk_overlay": full_1x.get("risk_overlay") or {},
        "equity_curve": full_1x.get("equity_curve") or [],
    }


def validate_orthogonal_strategy_matrix(
    strategy_entries: Sequence[Mapping[str, Any]],
    *,
    prepared_by_key: Mapping[str, PreparedPortfolioData],
    high_corr_threshold: float = 0.75,
    warmup_bars: int = 30,
) -> Dict[str, Any]:
    """Validate a matrix of strategies and compute cross-strategy pairwise return correlations."""
    results: List[Dict[str, Any]] = []
    returns_by_id: Dict[str, pd.Series] = {}
    name_by_id: Dict[str, str] = {}

    for entry in strategy_entries:
        sid = str(entry["strategy_id"])
        pkey = str(entry.get("prepared_key") or entry.get("universe_ref") or "default")
        prep = prepared_by_key.get(pkey)
        if prep is None:
            continue
        res = validate_portfolio_strategy_empirical(
            strategy_id=sid,
            name_zh=str(entry.get("name_zh") or sid),
            kind=str(entry.get("kind") or "dsl_cross_section"),
            source_code=str(entry["source_code"]),
            prepared=prep,
            universe_ref=str(entry.get("universe_ref") or "pool:US"),
            params=entry.get("params"),
            risk_overlay=entry.get("risk_overlay"),
            initial_capital=float(entry.get("initial_capital") or 100000.0),
            max_allowed_dd_pct=float(entry.get("max_allowed_dd_pct") or 20.0),
            warmup_bars=warmup_bars,
        )
        returns_by_id[sid] = extract_daily_return_series(res.get("equity_curve") or [])
        name_by_id[sid] = res["name_zh"]
        # Strip bulky curve before storing in matrix summary
        compact = {k: v for k, v in res.items() if k != "equity_curve"}
        results.append(compact)

    ids = [r["strategy_id"] for r in results]
    corr_matrix: Dict[str, Dict[str, Optional[float]]] = {sid: {} for sid in ids}
    high_corr_pairs: List[Dict[str, Any]] = []
    abs_corrs: List[float] = []

    for i, id_a in enumerate(ids):
        for j, id_b in enumerate(ids):
            if i == j:
                corr_matrix[id_a][id_b] = 1.0
            elif j < i:
                corr_matrix[id_a][id_b] = corr_matrix[id_b][id_a]
            else:
                r_val = compute_pairwise_return_correlation(returns_by_id.get(id_a), returns_by_id.get(id_b))
                corr_matrix[id_a][id_b] = r_val
                if r_val is not None:
                    abs_corrs.append(abs(r_val))
                    if abs(r_val) >= high_corr_threshold:
                        high_corr_pairs.append(
                            {
                                "strategy_a": id_a,
                                "name_a_zh": name_by_id.get(id_a, id_a),
                                "strategy_b": id_b,
                                "name_b_zh": name_by_id.get(id_b, id_b),
                                "correlation": r_val,
                            }
                        )

    avg_abs_corr = round(sum(abs_corrs) / len(abs_corrs), 4) if abs_corrs else None

    # Equal-weight combined daily return blend across all strategies with non-empty returns
    non_empty = [s.rename(sid) for sid, s in returns_by_id.items() if not s.empty]
    combined_metrics: Dict[str, Any] = {}
    if non_empty:
        panel = pd.concat(non_empty, axis=1).sort_index()
        blended = panel.mean(axis=1, skipna=True).dropna()
        if len(blended) >= 5:
            eq = (1.0 + blended).cumprod()
            tot_ret = (float(eq.iloc[-1]) - 1.0) * 100.0
            peak = eq.cummax()
            dd = ((peak - eq) / peak.replace(0.0, np.nan)).fillna(0.0)
            max_dd = float(dd.max()) * 100.0
            sd = float(blended.std(ddof=1))
            sharpe = (float(blended.mean()) / sd) * math.sqrt(252.0) if sd > 1e-12 else 0.0
            combined_metrics = {
                "trading_days": int(len(blended)),
                "total_return_pct": round(tot_ret, 2),
                "sharpe_ratio": round(sharpe, 3),
                "max_drawdown_pct": round(max_dd, 2),
            }

    pass_count = sum(1 for r in results if r["verdict"] == "PASS")
    warn_count = sum(1 for r in results if r["verdict"] == "WARN")
    reject_count = sum(1 for r in results if r["verdict"] == "REJECT")

    return {
        "strategy_count": len(results),
        "pass_count": pass_count,
        "warn_count": warn_count,
        "reject_count": reject_count,
        "high_corr_threshold": high_corr_threshold,
        "avg_abs_pairwise_corr": avg_abs_corr,
        "high_correlation_pairs": high_corr_pairs,
        "correlation_matrix": corr_matrix,
        "combined_equal_weight_metrics": combined_metrics,
        "strategies": results,
    }
