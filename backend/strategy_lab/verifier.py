"""Non-Bypassable 12-Stage Credible Strategy Validation Pipeline (`v4.1.0`).

Enforces institutional quantitative verification across all 12 required stages:
  1. Data Quality & Point-in-Time (PIT) Availability Check
  2. Future Data Leakage (Prefix-Truncation Invariance) & Startup Recursion Stability Check
  3. Realistic Market Rules Historical Backtest (`NEXT_OPEN` + market-specific taxes/lots/limits/ADV)
  4. Independent Sealed Holdout Out-of-Sample Validation (one-shot vault; blocks repeated peeking)
  5. Rolling Purged Walk-Forward Validation (`embargo` + causal warmup)
  6. Parameter Sensitivity & Robustness Plateau Test (IS-only grid; logs all grid trials!)
  7. Bull / Bear / Sideways & High/Low Volatility Regime Split Evaluation
  8. Fee, Slippage (`1x / 2x / 3x`) & Strict Liquidity (`2%` ADV cap) Stress Test
  9. Stationary Block Bootstrap (Politis-Romano 1994) & Monte Carlo Resampling
 10. Deflated Sharpe Ratio (`DSR` with true cumulative `N_trials`), `CSCV PBO` & `CombinatorialPurgedCV`
 11. Real-Time Shadow Trading & Paper Account Verification (`>=14` days & `>=10` closed trades)
 12. Human Audit & Live Capital Admission Gate
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from backtest.engine import BacktestEngine
from backtest.metrics import compute_deflated_sharpe_ratio, compute_regime_split_metrics
from backtest.robustness import (
    run_2d_param_heatmap,
    run_monte_carlo_stress,
    run_stationary_block_bootstrap,
)
from backtest.strategies import BaseStrategy, get_available_strategies
from backtest.validator import run_cpcv_pbo_validation, run_walk_forward_validation
from data_gateway.bar_contract import audit_bars
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_strategy_tables
from models.strategy_registry import StrategyValidationReport, StrategyVersion
from quant_core.markets import normalize_interval_token, to_contract_interval
from strategy_lab.indicators import normalize_market_code, periods_per_year_for, risk_free_rate_for
from strategy_lab.registry import (
    DEFAULT_FROZEN_THRESHOLDS,
    get_cumulative_trials,
    get_or_create_strategy_version,
    inspect_shadow_gate_for_version,
    record_experiment_trial,
    serialize_strategy_version,
    serialize_validation_report,
)

ALLOWED_EXECUTION_ORIGINS = frozenset({"BACKFILL", "REPLAY", "FORWARD"})
FORWARD_EXECUTION_ORIGIN = "FORWARD"
REVOKED_NON_REPRODUCIBLE_STATUS = "REVOKED_NON_REPRODUCIBLE"
VALIDATED_TRUST_STATES = frozenset({"VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED", "APPROVED_LIVE"})


def compute_indicator_manifest_hash() -> str:
    """Compute SHA-256 of the single-source Python indicator truth file (`quant_core/indicators.py`).

    In frozen PyInstaller desktop bundles where `.py` sources are packaged inside `PYZ`, reads the
    cryptographically verified `quant_core/indicators.py` SHA-256 from `strategy_code_manifest.json`
    (failing closed if missing or tampered).
    """
    indicators_path = Path(__file__).resolve().parents[1] / "quant_core" / "indicators.py"
    if indicators_path.is_file():
        return hashlib.sha256(indicators_path.read_bytes()).hexdigest()

    from strategy_lab.registry import load_verified_code_hash_manifest

    manifest = load_verified_code_hash_manifest()
    if manifest:
        for entry in manifest.get("dependency_files") or ():
            if isinstance(entry, Mapping) and entry.get("path") == "quant_core/indicators.py":
                sha = str(entry.get("sha256") or "").strip().lower()
                if len(sha) == 64:
                    return sha
    raise FileNotFoundError(
        f"Missing single-source indicator truth file ({indicators_path}) and no verified "
        "quant_core/indicators.py entry in strategy_code_manifest.json."
    )


def _extract_field(record: Any, *names: str) -> Any:
    if isinstance(record, Mapping):
        for name in names:
            if name in record and record[name] is not None:
                return record[name]
        return None
    for name in names:
        val = getattr(record, name, None)
        if val is not None:
            return val
    return None


def is_forward_origin(origin: Any) -> bool:
    """Return True strictly for `FORWARD` execution origins (Phase 0 V-03).

    `BACKFILL`, `REPLAY`, missing, or unknown origins are strictly excluded from
    Stage 11 forward shadow qualification.
    """
    return str(origin or "").strip().upper() == FORWARD_EXECUTION_ORIGIN


def filter_forward_shadow_orders(orders: Sequence[Any]) -> Tuple[List[Any], List[Any]]:
    """Keep legacy origin checks and require strict attribution on unified ledger rows."""
    forward: List[Any] = []
    excluded: List[Any] = []
    for order in orders or ():
        origin = _extract_field(order, "execution_origin", "origin")
        book = _extract_field(order, "book_type")
        attribution = _extract_field(order, "attribution_status")
        if book is not None or attribution is not None or _extract_field(order, "fill_id") is not None:
            if book != "SHADOW_VIRTUAL" or attribution != "ATTRIBUTED_STRICT":
                excluded.append(order)
                continue
        if is_forward_origin(origin):
            forward.append(order)
        else:
            excluded.append(order)
    return forward, excluded


def evaluate_stage11_shadow_orders(
    orders: Sequence[Any],
    *,
    elapsed_days: float = 0.0,
    min_days: int = 14,
    min_trades: int = 10,
) -> Dict[str, Any]:
    """Evaluate Stage 11 forward shadow order qualification, strictly excluding `BACKFILL` and `REPLAY`."""
    forward_orders, excluded_orders = filter_forward_shadow_orders(orders)
    backfill_excluded = sum(
        1
        for item in excluded_orders
        if str(_extract_field(item, "execution_origin", "origin") or "").strip().upper() == "BACKFILL"
    )
    replay_excluded = sum(
        1
        for item in excluded_orders
        if str(_extract_field(item, "execution_origin", "origin") or "").strip().upper() == "REPLAY"
    )

    # A raw fill, even a strictly attributed one, is not proof of a closed round trip.
    has_trade_lifecycle_fields = any(
        _extract_field(item, "action", "pnl", "fill_id") is not None
        for item in forward_orders
    )
    if has_trade_lifecycle_fields:
        closed_forward_trades = sum(
            1
            for item in forward_orders
            if str(_extract_field(item, "action") or "").upper() in ("SELL_EXIT", "SELL_STOP")
            and _extract_field(item, "pnl") is not None
        )
    else:
        closed_forward_trades = len(forward_orders)

    passed = bool(float(elapsed_days) >= float(min_days) and closed_forward_trades >= int(min_trades))
    return {
        "passed": passed,
        "status": "PASS" if passed else "PENDING",
        "forward_only_enforced": True,
        "forward_orders_count": len(forward_orders),
        "closed_forward_trades": closed_forward_trades,
        "excluded_orders_count": len(excluded_orders),
        "backfill_excluded_count": backfill_excluded,
        "replay_excluded_count": replay_excluded,
        "backfill_contaminated": bool(backfill_excluded > 0),
        "elapsed_days": round(float(elapsed_days), 2),
        "min_days": int(min_days),
        "min_trades": int(min_trades),
    }


def evaluate_validation_integrity(
    record: Any,
    current_code_hash: str,
    current_indicator_hash: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify code-hash and indicator-manifest-hash binding on a persisted validation record (Phase 0 V-01).

    Any `VALIDATED` (or downstream trusted) record whose recorded `code_hash` or
    `indicator_manifest_hash` does not match the current active hashes (such as legacy
    pre-Wilder `rsi_reversion@v2`) is marked `REVOKED_NON_REPRODUCIBLE`.
    """
    raw_status = _extract_field(record, "lifecycle_state", "overall_status", "status")
    original_status = str(raw_status or "").strip().upper()

    validation_inputs = _extract_field(record, "validation_inputs")
    if not isinstance(validation_inputs, Mapping):
        validation_inputs = {}

    rec_code = str(
        _extract_field(record, "code_hash") or validation_inputs.get("code_hash") or ""
    ).strip().lower()
    rec_ind = str(
        _extract_field(record, "indicator_manifest_hash", "indicator_hash")
        or validation_inputs.get("indicator_manifest_hash")
        or validation_inputs.get("indicator_hash")
        or ""
    ).strip().lower()

    cur_code = str(current_code_hash or "").strip().lower()
    cur_ind = str(
        current_indicator_hash
        if current_indicator_hash is not None
        else compute_indicator_manifest_hash()
    ).strip().lower()

    code_matched = bool(rec_code and cur_code and rec_code == cur_code)
    indicator_matched = bool(rec_ind and cur_ind and rec_ind == cur_ind)

    mismatch_reasons: List[str] = []
    if not rec_code:
        mismatch_reasons.append("MISSING_CODE_HASH")
    elif not code_matched:
        mismatch_reasons.append("CODE_HASH_MISMATCH")
    if not rec_ind:
        mismatch_reasons.append("MISSING_INDICATOR_MANIFEST_HASH")
    elif not indicator_matched:
        mismatch_reasons.append("INDICATOR_MANIFEST_HASH_MISMATCH")

    reproducible = code_matched and indicator_matched
    revoked = bool(original_status in VALIDATED_TRUST_STATES and not reproducible)
    if revoked:
        effective_status = REVOKED_NON_REPRODUCIBLE_STATUS
        reason_zh = (
            f"历史验证记录（原状态 {original_status}）与当前代码或指标真源哈希不匹配"
            f"（{', '.join(mismatch_reasons)}），已降级为 {REVOKED_NON_REPRODUCIBLE_STATUS}。"
        )
    elif reproducible:
        effective_status = original_status or "VALIDATED"
        reason_zh = "代码哈希与指标真源哈希均与当前运行环境一致，验证结论可复现。"
    else:
        effective_status = original_status or REVOKED_NON_REPRODUCIBLE_STATUS
        reason_zh = f"验证记录哈希未对齐（{', '.join(mismatch_reasons)}），不可作为有效验证结论。"

    return {
        "reproducible": reproducible,
        "revoked": revoked,
        "original_status": original_status or None,
        "effective_status": effective_status,
        "status": effective_status,
        "code_hash_matched": code_matched,
        "indicator_hash_matched": indicator_matched,
        "recorded_code_hash": rec_code or None,
        "current_code_hash": cur_code or None,
        "recorded_indicator_hash": rec_ind or None,
        "current_indicator_hash": cur_ind or None,
        "mismatch_reasons": mismatch_reasons,
        "reason_zh": reason_zh,
    }


def _clean_bars_to_df(bars: Sequence[Dict[str, Any]], mkt: str, interval: str) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for b in bars:
        if not isinstance(b, dict):
            continue
        lbl = str(b.get("date") or b.get("label") or b.get("time") or "")
        try:
            c = float(b["close"])
            o = float(b.get("open", c))
            h = float(b.get("high", max(o, c)))
            l = float(b.get("low", min(o, c)))
            v = float(b.get("volume", 0.0) or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(c) and c > 0):
            continue
        rows.append({"date": lbl, "open": o, "high": h, "low": l, "close": c, "volume": max(0.0, v)})
    df = pd.DataFrame(rows)
    df.attrs["market"] = mkt
    df.attrs["interval"] = interval
    df.attrs["periods_per_year"] = periods_per_year_for(mkt, interval)
    return df


def run_lookahead_and_stability_audit(
    strategy_instance: BaseStrategy,
    bars: Sequence[Dict[str, Any]],
    *,
    market: str = "US",
    interval: str = "1d",
) -> Dict[str, Any]:
    """Clean-room MIT Future-Leakage & Startup-Candle Recursion Stability Detector.

    1) Prefix-Truncation Invariance:
       Runs `generate_signals(df)` on the full slice `df`, selects up to 10 indices (prioritizing
       non-zero signal transitions + tail checkpoints), re-runs `generate_signals(df.iloc[:idx + 1])`
       on each truncated prefix, and checks `sig_full[idx] == sig_prefix[-1]`.
        ANY discrepancy (`flips > 0`) proves future bars influenced past signals!
    2) Startup-Candle Warmup Stability:
       Compares signals on the overlapping tail `[90:]` when initialized from bar `0` vs bar `45`.
    """
    df = _clean_bars_to_df(bars, market, interval)
    n = len(df)
    if n < 60:
        return {
            "passed": False,
            "lookahead_flips": 0,
            "sampled_points": 0,
            "stability_mismatch_rate": 0.0,
            "flips_detail": [],
            "reason_zh": f"K 线长度不足（{n} < 60），无法执行前缀截断未来函数检测。",
        }

    full_sig = strategy_instance.generate_signals(df.copy()).fillna(0).astype(int).to_numpy()
    if len(full_sig) != n:
        return {
            "passed": False,
            "lookahead_flips": 1,
            "sampled_points": 1,
            "stability_mismatch_rate": 1.0,
            "flips_detail": [{"bar_index": n - 1, "error": "SIGNAL_LENGTH_MISMATCH"}],
            "reason_zh": "策略输出信号序列长度与输入 K 线长度不一致。",
        }

    # Select up to 10 probe indices >= 40 (prioritize non-zero signals & transitions)
    nonzero_idx = [i for i in range(40, n - 1) if full_sig[i] != 0]
    if len(nonzero_idx) > 7:
        step = max(1, len(nonzero_idx) // 7)
        probes = nonzero_idx[::step][:7]
    else:
        probes = list(nonzero_idx)

    anchors = [max(40, n // 3), max(45, (2 * n) // 3), n - 2]
    for a in anchors:
        if 40 <= a < n - 1 and a not in probes:
            probes.append(a)
    probes = sorted(probes)[:10]

    flips: List[Dict[str, Any]] = []
    for idx in probes:
        sub_df = df.iloc[: idx + 1].copy().reset_index(drop=True)
        sub_df.attrs.update(df.attrs)
        trunc_sig = strategy_instance.generate_signals(sub_df).fillna(0).astype(int).to_numpy()
        got = int(trunc_sig[-1]) if len(trunc_sig) > 0 else 0
        expected = int(full_sig[idx])
        if got != expected:
            flips.append(
                {
                    "bar_index": int(idx),
                    "date": str(df.iloc[idx]["date"]),
                    "full_sample_signal": expected,
                    "prefix_truncated_signal": got,
                }
            )

    # Startup-candle recursion stability check (warmup +45 vs +90)
    stability_mismatch_rate = 0.0
    if n >= 140:
        sub_late = df.iloc[45:].copy().reset_index(drop=True)
        sub_late.attrs.update(df.attrs)
        sig_late = strategy_instance.generate_signals(sub_late).fillna(0).astype(int).to_numpy()
        # Compare from original index 110..n (which has >=65 warmup bars even in `sub_late`)
        overlap_len = n - 110
        if overlap_len >= 20:
            a_tail = full_sig[-overlap_len:]
            b_tail = sig_late[-overlap_len:]
            stability_mismatch_rate = round(float(np.mean(a_tail != b_tail)), 4)

    passed = len(flips) == 0 and stability_mismatch_rate <= 0.15
    if len(flips) > 0:
        reason_zh = f"检测到严重未来函数泄漏：在 {len(probes)} 个截断时点中有 {len(flips)} 处历史信号随未来行情改变！"
    elif stability_mismatch_rate > 0.15:
        reason_zh = f"指标递归初值不稳定：不同预热起点下尾部信号不一致率达 {stability_mismatch_rate * 100:.1f}%（>15%）。"
    else:
        reason_zh = (
            f"通过未来数据检测：{len(probes)} 个截断时点信号翻转数为 0，"
            f"递归预热不一致率 {stability_mismatch_rate * 100:.1f}%。"
        )

    return {
        "passed": passed,
        "lookahead_flips": len(flips),
        "sampled_points": len(probes),
        "stability_mismatch_rate": stability_mismatch_rate,
        "flips_detail": flips,
        "reason_zh": reason_zh,
    }


def _stage(
    num: int,
    key: str,
    name_zh: str,
    status: str,
    summary_zh: str,
    metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "stage_num": num,
        "key": key,
        "name_zh": name_zh,
        "status": status,  # PASS | FAIL | WARN | PENDING
        "summary_zh": summary_zh,
        "metrics": metrics or {},
    }


def run_12_stage_validation(
    *,
    symbol: str,
    bars: Sequence[Dict[str, Any]],
    strategy_id: str = "ma_trend_cross",
    strategy_params: Optional[Dict[str, Any]] = None,
    interval: str = "1d",
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    benchmark_bars: Optional[Sequence[Dict[str, Any]]] = None,
    benchmark_symbol: Optional[str] = None,
    strategy_cls_override: Optional[type[BaseStrategy]] = None,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Execute the complete non-bypassable 12-Stage Credible Strategy Validation Pipeline.

    ``closed_bars_now_utc`` only exists so tests can pin the market clock; the closed-bar
    set itself always comes from the single contract in ``backtest.closed_bars``.
    """
    ensure_strategy_tables()
    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    mkt = normalize_market_code(canon_sym, ident.get("market"))
    tf = normalize_interval_token(interval)
    if tf not in {"1d", "4h", "60m"}:
        raise ValueError(f"12 阶验证暂不支持周期 {interval!r}（规范化为 {tf}），当前仅支持 1d / 4h / 60m。")
    ppy = periods_per_year_for(mkt, tf)
    rf = risk_free_rate_for(mkt)

    catalog = get_available_strategies()
    if strategy_cls_override is None and strategy_id not in catalog:
        raise ValueError(f"不支持的策略 ID：{strategy_id}")

    ver_info = (
        get_or_create_strategy_version(
            strategy_id,
            params=strategy_params,
            timeframe=tf,
            target_symbol=canon_sym,
        )
        if strategy_cls_override is None
        else {
            "id": 0,
            "version_tag": f"{strategy_id}@mock",
            "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
            "holdout_eval_count": 0,
            "lifecycle_state": "RESEARCH",
            "approved_by": None,
        }
    )
    thresholds = dict(ver_info.get("frozen_thresholds") or DEFAULT_FROZEN_THRESHOLDS)
    if tf == "60m":
        min_oos_trades = int(thresholds.get("min_oos_trades_60m", 30))
        min_bars_req = 320
    elif tf == "4h":
        min_oos_trades = int(thresholds.get("min_oos_trades_4h", 25))
        min_bars_req = 240
    else:
        min_oos_trades = int(thresholds.get("min_oos_trades_1d", 20))
        min_bars_req = 200

    # Select closed bars only — single contract (`backtest.closed_bars`), no drop-last fallback.
    from backtest.closed_bars import select_closed_bars

    raw_list = [dict(b) for b in (bars or ()) if isinstance(b, dict)]
    closed_bars = select_closed_bars(
        raw_list, symbol=canon_sym, interval=tf, now_utc=closed_bars_now_utc
    )

    stages: List[Dict[str, Any]] = []
    failure_reasons: List[str] = []

    # =========================================================================
    # STAGE 1: Data Quality & Point-in-Time (PIT) Availability Check
    # =========================================================================
    n_bars = len(closed_bars)
    contract_audit = audit_bars(
        closed_bars,
        interval=to_contract_interval(tf),
        symbol=canon_sym,
        market=ident.get("market") or "",
        require_closed_flag=False,
    )
    hard_contract_errors = [
        issue
        for issue in contract_audit.get("issues") or []
        if issue.get("severity") == "error"
        and issue.get("code") in {
            "INTERVAL_MISMATCH",
            "OHLC_INVALID",
            "NON_POSITIVE_PRICE",
            "NEGATIVE_VOLUME",
            "DUPLICATE_TIMESTAMP",
            "UNSORTED",
            "MISSING_FIELD",
            "TIME_UNPARSEABLE",
        }
    ]
    interval_mismatch = any(issue.get("code") == "INTERVAL_MISMATCH" for issue in hard_contract_errors)
    dates_seq = [str(b.get("date") or b.get("label") or b.get("time") or "") for b in closed_bars]
    monotonic = all(dates_seq[i] <= dates_seq[i + 1] for i in range(max(0, len(dates_seq) - 1)))
    zero_vol_count = sum(1 for b in closed_bars if float(b.get("volume") or 0.0) <= 0.0)
    zero_vol_ratio = round(zero_vol_count / max(1, n_bars), 4)
    extreme_jumps = 0
    for i in range(1, n_bars):
        c0 = float(closed_bars[i - 1].get("close") or 0.0)
        c1 = float(closed_bars[i].get("close") or 0.0)
        if c0 > 0 and abs(c1 / c0 - 1.0) > 0.65:
            extreme_jumps += 1

    allowed_mkts = list((catalog.get(strategy_id) or {}).get("applicable_markets") or ["CN", "HK", "US", "CRYPTO"])
    mkt_applicable = True if strategy_cls_override is not None else (mkt in allowed_mkts)

    survivorship_note = (
        "宽基指数/主流加密现货，幸存者偏差较低"
        if canon_sym in {"SPY", "QQQ", "000300.SH", "510300.SH", "2800.HK", "BTC-USDT", "ETH-USDT"}
        else "单一现存个股样本存在潜在幸存者偏差，实盘前须结合批量标的池横向验证"
    )
    s1_pass = (
        mkt_applicable
        and not hard_contract_errors
        and n_bars >= min_bars_req
        and monotonic
        and (mkt == "CRYPTO" or zero_vol_ratio <= 0.20)
        and extreme_jumps == 0
    )
    if not mkt_applicable:
        failure_reasons.append("STAGE_1_MARKET_NOT_APPLICABLE")
    elif interval_mismatch:
        failure_reasons.append("STAGE_1_INTERVAL_MISMATCH")
    elif hard_contract_errors:
        failure_reasons.append("STAGE_1_BAR_CONTRACT_FAILED")
    elif not s1_pass:
        failure_reasons.append("STAGE_1_DATA_QUALITY_FAILED")
    stages.append(
        _stage(
            1,
            "DATA_PIT_QUALITY",
            "数据质量与历史时点可用性检查",
            "PASS" if s1_pass else "FAIL",
            (
                f"市场适用性拦截：策略 {strategy_id} 仅适用于 {allowed_mkts}，不支持当前 {mkt} 市场标的 {canon_sym}！"
                if not mkt_applicable
                else (
                    f"周期契约拦截：请求验证周期 {tf}，但输入 K 线实际频率不匹配（"
                    + "; ".join(i["detail"] for i in hard_contract_errors[:2])
                    + "）。"
                    if hard_contract_errors
                    else f"闭合 K 线 {n_bars} 根（周期 {tf}，要求 ≥{min_bars_req}），时序单调={monotonic}，"
                    f"停牌/零量占比 {zero_vol_ratio * 100:.1f}%，未复权异常跳变 {extreme_jumps} 处。{survivorship_note}。"
                )
            ),
            {
                "closed_bars": n_bars,
                "interval": tf,
                "min_bars_required": min_bars_req,
                "min_oos_trades_required": min_oos_trades,
                "periods_per_year": ppy,
                "market_applicable": mkt_applicable,
                "allowed_markets": allowed_mkts,
                "monotonic_timestamps": monotonic,
                "zero_volume_ratio": zero_vol_ratio,
                "unadjusted_jump_anomalies": extreme_jumps,
                "bar_contract_errors": [i["code"] for i in hard_contract_errors],
                "survivorship_disclosure": survivorship_note,
            },
        )
    )

    # Instantiate strategy for Stage 2
    if strategy_cls_override is not None:
        strat_inst = strategy_cls_override(**(strategy_params or {}))
    else:
        meta = catalog[strategy_id]
        merged_p = {**(meta.get("default_params") or {}), **(strategy_params or {})}
        strat_inst = meta["class"](**merged_p)

    # =========================================================================
    # STAGE 2: Future Data Leakage & Startup Stability Check
    # =========================================================================
    la_res = run_lookahead_and_stability_audit(strat_inst, closed_bars[: max(80, int(n_bars * 0.75))], market=mkt, interval=tf)
    s2_pass = bool(la_res["passed"]) and int(la_res["lookahead_flips"]) <= int(thresholds["max_lookahead_flips"])
    if not s2_pass:
        failure_reasons.append("STAGE_2_LOOKAHEAD_OR_UNSTABLE_INDICATOR")
    stages.append(
        _stage(
            2,
            "LOOKAHEAD_AND_STABILITY",
            "未来数据泄漏与指标递归稳定性检测",
            "PASS" if s2_pass else "FAIL",
            la_res["reason_zh"],
            {
                "lookahead_flips": la_res["lookahead_flips"],
                "sampled_points": la_res["sampled_points"],
                "stability_mismatch_rate": la_res["stability_mismatch_rate"],
                "flips_detail": la_res["flips_detail"],
            },
        )
    )

    # Short-circuit into honest failure report if market inapplicable, bar contract violated, data too short, or leaky override
    if not mkt_applicable or bool(hard_contract_errors) or n_bars < 140 or strategy_cls_override is not None:
        for idx_rest, (k_rest, n_rest) in enumerate(
            [
                ("REALISTIC_MARKET_BACKTEST", "真实市场规则历史回测"),
                ("SEALED_HOLDOUT_OOS", "独立保留样本外验证"),
                ("ROLLING_WALK_FORWARD", "净化滚动窗口验证"),
                ("PARAMETER_SENSITIVITY_PLATEAU", "参数敏感性与高原稳健性测试"),
                ("MARKET_REGIME_SPLIT", "牛市/熊市/震荡市分类评估"),
                ("COST_SLIPPAGE_LIQUIDITY_STRESS", "手续费/滑点/流动性压力测试"),
                ("STATIONARY_BOOTSTRAP_MONTE_CARLO", "时间序列块重采样与蒙特卡洛检验"),
                ("DSR_PBO_CPCV", "DSR / PBO 与净化组合交叉验证"),
                ("REALTIME_SHADOW_VERIFICATION", "实时影子交易与模拟账户验证"),
                ("HUMAN_AUDIT_LIVE_ADMISSION", "人工审核与实盘准入"),
            ],
            start=3,
        ):
            stages.append(_stage(idx_rest, k_rest, n_rest, "FAIL", "前置市场适用性、数据质量或未来函数检测未通过，已阻断后续寻优与实盘准入。", {}))
        if strategy_cls_override is None and ver_info.get("id"):
            record_experiment_trial(
                strategy_id=strategy_id,
                strategy_version_id=ver_info["id"],
                experiment_type="FULL_12_STAGE",
                symbol=canon_sym,
                timeframe=tf,
                params=strategy_params,
                trial_count_added=1,
                status="ELIMINATED" if not s2_pass else "FAIL",
                failure_reasons=failure_reasons,
                summary={"overall_status": "REJECTED", "short_circuit": True},
            )
        return {
            "strategy_version_id": ver_info.get("id"),
            "strategy_id": strategy_id,
            "symbol": canon_sym,
            "market": mkt,
            "overall_status": "REJECTED",
            "core_10_passed": False,
            "passed_stages_count": sum(1 for s in stages if s["status"] == "PASS"),
            "stages": stages,
            "failure_reasons": failure_reasons,
            "recommendation": "RETIRE" if not s2_pass else "CONTINUE_RESEARCH",
            "recommendation_zh": la_res["reason_zh"] if not s2_pass else stages[0]["summary_zh"],
        }

    # Chronological Split: 75% Development (`dev_bars`) / 25% Sealed Final Holdout (`holdout_bars`)
    split_idx = max(100, int(n_bars * 0.75))
    dev_bars = closed_bars[:split_idx]
    holdout_bars = closed_bars[split_idx:]
    holdout_warmup = dev_bars[-150:]

    # =========================================================================
    # STAGE 3: Realistic Market Rules Historical Backtest (NEXT_OPEN + Market Friction)
    # =========================================================================
    full_bt = BacktestEngine.run_backtest(
        symbol=canon_sym,
        bars=closed_bars,
        interval=tf,
        strategy_id=strategy_id,
        strategy_params=strategy_params,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        benchmark_bars=list(benchmark_bars) if benchmark_bars else None,
        benchmark_symbol=benchmark_symbol,
        cooldown_bars=cooldown_bars,
        closed_bars_only=False,  # already sliced to `closed_bars`
        fill_mode="next_open",
        realistic_costs=True,
    )
    bt_m = full_bt.get("metrics") or {}
    exec_rules = full_bt.get("execution_rules") or {}
    s3_pass = bool(full_bt.get("success")) and int(bt_m.get("trade_count") or 0) >= 5 and float(bt_m.get("total_return_pct") or -999.0) > -15.0
    if not s3_pass:
        failure_reasons.append("STAGE_3_REALISTIC_BACKTEST_FAILED")
    s3_cost_drag = float(bt_m.get("cost_drag_pct") if bt_m.get("cost_drag_pct") is not None else (bt_m.get("fee_drag_pct") or 0.0))
    stages.append(
        _stage(
            3,
            "REALISTIC_MARKET_BACKTEST",
            "真实市场规则历史回测",
            "PASS" if s3_pass else "FAIL",
            (
                f"NEXT_OPEN 次日开盘撮合 + {mkt} 真实税费/整手/涨跌停规则：净收益 {float(bt_m.get('total_return_pct') or 0.0):+.2f}%、"
                f"Sharpe {bt_m.get('sharpe_ratio')}、闭环成交 {bt_m.get('trade_count', 0)} 笔、"
                f"累计费用拖累 {s3_cost_drag:.2f}%（T+1/涨跌停/停牌拦截 {exec_rules.get('blocked_fills_count', 0)} 次）。"
            ),
            {
                "net_return_pct": bt_m.get("total_return_pct"),
                "sharpe_ratio": bt_m.get("sharpe_ratio"),
                "max_drawdown_pct": bt_m.get("max_drawdown_pct"),
                "trade_count": bt_m.get("trade_count"),
                "cost_drag_pct": s3_cost_drag,
                "fee_drag_pct": s3_cost_drag,
                "annual_turnover_pct": bt_m.get("annual_turnover_pct"),
                "execution_rules": exec_rules,
            },
        )
    )

    # =========================================================================
    # STAGE 4: Independent Sealed Holdout Out-of-Sample Validation
    # =========================================================================
    holdout_contaminated = False
    db = SessionLocal()
    try:
        prev_sym_evals = (
            db.query(StrategyValidationReport)
            .filter_by(strategy_version_id=ver_info["id"], symbol=canon_sym)
            .count()
            if ver_info["id"]
            else 0
        )
        ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first()
        if ver_row is not None:
            ver_row.holdout_eval_count = int(ver_row.holdout_eval_count or 0) + 1
            if prev_sym_evals >= 1:
                holdout_contaminated = True
            db.commit()
        holdout_eval_num = prev_sym_evals + 1
    finally:
        db.close()

    holdout_bt = BacktestEngine.run_backtest(
        symbol=canon_sym,
        bars=holdout_bars,
        warmup_bars=holdout_warmup,
        interval=tf,
        strategy_id=strategy_id,
        strategy_params=strategy_params,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        cooldown_bars=cooldown_bars,
        closed_bars_only=False,
        fill_mode="next_open",
        realistic_costs=True,
    )
    ho_m = holdout_bt.get("metrics") or {}
    ho_ret = float(ho_m.get("total_return_pct") or 0.0)
    ho_sharpe = float(ho_m.get("sharpe_ratio") or 0.0) if ho_m.get("sharpe_ratio") is not None else 0.0
    ho_trades = int(ho_m.get("trade_count") or 0)

    s4_pass = (
        not holdout_contaminated
        and bool(holdout_bt.get("success"))
        and ho_ret > 0.0
        and ho_sharpe >= float(thresholds["min_oos_sharpe"]) * 0.75
        and ho_trades >= max(3, min_oos_trades // 5)
    )
    if holdout_contaminated:
        failure_reasons.append("STAGE_4_HOLDOUT_CONTAMINATED")
    elif not s4_pass:
        failure_reasons.append("STAGE_4_HOLDOUT_OOS_FAILED")
    stages.append(
        _stage(
            4,
            "SEALED_HOLDOUT_OOS",
            "独立样本外保留集验证 (Sealed Holdout)",
            "FAIL" if not s4_pass else "PASS",
            (
                f"违规重复调用独立保留集（第 {holdout_eval_num} 次 > 1），触发防反复试错污染锁！"
                if holdout_contaminated
                else f"独立尾部 25% 保留窗（{len(holdout_bars)} 根）：扣费净收益 {ho_ret:+.2f}%、"
                f"样本外 Sharpe {ho_sharpe:.2f}、成交 {ho_trades} 笔（第 {holdout_eval_num} 次密封拆封）。"
            ),
            {
                "holdout_bars": len(holdout_bars),
                "holdout_eval_count": holdout_eval_num,
                "holdout_contaminated": holdout_contaminated,
                "oos_return_pct": ho_ret,
                "oos_sharpe": round(ho_sharpe, 2),
                "oos_max_dd_pct": ho_m.get("max_drawdown_pct"),
                "oos_trades": ho_trades,
            },
        )
    )

    # =========================================================================
    # STAGE 5: Rolling Purged Walk-Forward Validation + Total OOS Sample Gate
    # =========================================================================
    wfo_res = run_walk_forward_validation(
        symbol=canon_sym,
        bars=dev_bars,
        interval=tf,
        strategy_id=strategy_id,
        strategy_params=strategy_params,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        cooldown_bars=cooldown_bars,
        n_splits=3,
        embargo_bars=3,
        closed_bars_only=False,
    )
    wfo_sum = wfo_res.get("summary") or {}
    wfo_oos_trades = int(wfo_sum.get("total_oos_trades") or 0)
    combined_oos_trades = ho_trades + wfo_oos_trades
    wfo_avg_sharpe = float(wfo_sum.get("avg_oos_sharpe") or 0.0) if wfo_sum.get("avg_oos_sharpe") is not None else 0.0
    effective_oos_sharpe = round(0.55 * ho_sharpe + 0.45 * wfo_avg_sharpe, 2) if wfo_res.get("success") else round(ho_sharpe, 2)

    s5_pass = (
        bool(wfo_res.get("success"))
        and float(wfo_sum.get("avg_oos_return_pct") or -1.0) > 0.0
        and effective_oos_sharpe >= float(thresholds["min_oos_sharpe"])
        and combined_oos_trades >= min_oos_trades
    )
    if not s5_pass:
        if combined_oos_trades < min_oos_trades:
            failure_reasons.append("STAGE_5_INSUFFICIENT_OOS_TRADES")
        else:
            failure_reasons.append("STAGE_5_WALK_FORWARD_DECAY")
    stages.append(
        _stage(
            5,
            "ROLLING_WALK_FORWARD",
            "净化滚动窗口验证与样本量门槛",
            "PASS" if s5_pass else "FAIL",
            (
                f"滚动 {wfo_sum.get('folds_count', 0)} 折（正收益折 {wfo_sum.get('positive_oos_folds', 0)}）："
                f"均值 OOS 收益 {float(wfo_sum.get('avg_oos_return_pct') or 0.0):+.2f}%、综合净 OOS Sharpe {effective_oos_sharpe:.2f} "
                f"（门槛 ≥{thresholds['min_oos_sharpe']}）、累计独立样本外成交 {combined_oos_trades} 笔（门槛 ≥{min_oos_trades} 笔）。"
            ),
            {
                "wfo_verdict": wfo_res.get("verdict"),
                "folds_count": wfo_sum.get("folds_count", 0),
                "positive_oos_folds": wfo_sum.get("positive_oos_folds", 0),
                "wfo_avg_oos_return_pct": wfo_sum.get("avg_oos_return_pct"),
                "wfo_avg_oos_sharpe": wfo_sum.get("avg_oos_sharpe"),
                "effective_oos_sharpe": effective_oos_sharpe,
                "combined_oos_trades": combined_oos_trades,
                "min_oos_trades_required": min_oos_trades,
            },
        )
    )

    # =========================================================================
    # STAGE 6: Parameter Sensitivity & Robustness Plateau Test (Dev Set Only!)
    # =========================================================================
    grid_res = run_2d_param_heatmap(
        symbol=canon_sym,
        bars=dev_bars,
        interval=tf,
        strategy_id=strategy_id,
        base_params=strategy_params,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        cooldown_bars=cooldown_bars,
        closed_bars_only=False,
    )
    grid_trials = max(1, int(grid_res.get("valid_trials_count") or 1))
    # Permanently log all parameter grid trials into `strategy_experiments` BEFORE Stage 10 DSR!
    record_experiment_trial(
        strategy_id=strategy_id,
        strategy_version_id=ver_info["id"],
        experiment_type="PARAM_GRID",
        symbol=canon_sym,
        timeframe=tf,
        params=strategy_params,
        trial_count_added=grid_trials,
        sharpe_ratio=(grid_res.get("recommended_cell") or {}).get("sharpe_ratio"),
        oos_return_pct=(grid_res.get("recommended_cell") or {}).get("oos_return_pct"),
        status="PASS" if grid_res["verdict"] in ("ROBUST_SURFACE", "NARROW_VIABLE") else "FAIL",
        failure_reasons=[] if grid_res["verdict"] in ("ROBUST_SURFACE", "NARROW_VIABLE") else [grid_res["verdict"]],
        summary={"counts": grid_res["counts"], "plateau_ratio_pct": grid_res["plateau_ratio_pct"]},
    )
    s6_pass = grid_res["verdict"] in ("ROBUST_SURFACE", "NARROW_VIABLE") and (
        grid_res["counts"].get("ROBUST_PLATEAU", 0) >= 1 or grid_res["counts"].get("ACCEPTABLE", 0) >= 3
    )
    if not s6_pass:
        failure_reasons.append("STAGE_6_FRAGILE_PARAMETER_SPIKE")
    stages.append(
        _stage(
            6,
            "PARAMETER_SENSITIVITY_PLATEAU",
            "参数敏感性与稳健高原测试",
            "PASS" if s6_pass else "FAIL",
            f"{grid_res['verdict_label_zh']}（本次扫描全部 {grid_trials} 组参数已记入多重检验试验账本）。",
            {
                "verdict": grid_res["verdict"],
                "plateau_ratio_pct": grid_res["plateau_ratio_pct"],
                "counts": grid_res["counts"],
                "grid_trials_logged": grid_trials,
            },
        )
    )

    # =========================================================================
    # STAGE 7: Bull / Bear / Sideways & Volatility Regime Split Evaluation
    # =========================================================================
    regime_res = bt_m.get("regime_metrics") or compute_regime_split_metrics(
        full_bt.get("equity_curve") or [],
        periods_per_year=ppy,
        risk_free_rate=rf,
    )
    bull_ret = float(((regime_res.get("BULL") or {}).get("total_return_pct")) or 0.0)
    bear_ret = float(((regime_res.get("BEAR") or {}).get("total_return_pct")) or 0.0)
    side_ret = float(((regime_res.get("SIDEWAYS") or {}).get("total_return_pct")) or 0.0)
    bear_dd = float(((regime_res.get("BEAR") or {}).get("max_drawdown_pct")) or 0.0)
    side_dd = float(((regime_res.get("SIDEWAYS") or {}).get("max_drawdown_pct")) or 0.0)
    pos_regimes = sum(
        1
        for rk in ("BULL", "BEAR", "SIDEWAYS")
        if (regime_res.get(rk) or {}).get("bars", 0) >= 10
        and float((regime_res.get(rk) or {}).get("total_return_pct") or 0.0) >= -5.0
    )
    active_regimes = sum(1 for rk in ("BULL", "BEAR", "SIDEWAYS") if (regime_res.get(rk) or {}).get("bars", 0) >= 10)
    s7_pass = bear_dd <= 25.0 and side_dd <= 25.0 and pos_regimes >= max(1, active_regimes - 1)
    if not s7_pass:
        failure_reasons.append("STAGE_7_REGIME_FRAGILITY")
    stages.append(
        _stage(
            7,
            "MARKET_REGIME_SPLIT",
            "牛市 / 熊市 / 震荡市分类评估",
            "PASS" if s7_pass else "FAIL",
            (
                f"牛市收益 {bull_ret:+.2f}%、"
                f"熊市收益 {bear_ret:+.2f}%（回撤 {bear_dd:.1f}%）、"
                f"震荡市收益 {side_ret:+.2f}%（回撤 {side_dd:.1f}%）。"
            ),
            regime_res,
        )
    )

    # =========================================================================
    # STAGE 8: Cost, Slippage (1x / 2x / 3x) & Strict Liquidity (2% ADV) Stress
    # =========================================================================
    stress_runs: Dict[str, Dict[str, Any]] = {}
    for label, mult, adv_cap in (("1x", 1.0, 0.05), ("2x", 2.0, 0.02), ("3x", 3.0, 0.02)):
        st_bt = BacktestEngine.run_backtest(
            symbol=canon_sym,
            bars=holdout_bars,
            warmup_bars=holdout_warmup,
            interval=tf,
            strategy_id=strategy_id,
            strategy_params=strategy_params,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            closed_bars_only=False,
            fill_mode="next_open",
            realistic_costs=True,
            cost_multiplier=mult,
            max_bar_volume_pct=adv_cap,
        )
        sm = st_bt.get("metrics") or {}
        st_drag = sm.get("cost_drag_pct") if sm.get("cost_drag_pct") is not None else sm.get("fee_drag_pct")
        stress_runs[label] = {
            "return_pct": sm.get("total_return_pct"),
            "sharpe": sm.get("sharpe_ratio"),
            "cost_drag_pct": st_drag,
            "fee_drag_pct": st_drag,
        }
    stress_2x_ret = float((stress_runs["2x"].get("return_pct")) or -999.0)
    s8_pass = stress_2x_ret > float(thresholds["min_stress_2x_return_pct"])
    if not s8_pass:
        failure_reasons.append("STAGE_8_COST_STRESS_NEGATIVE")
    stages.append(
        _stage(
            8,
            "COST_SLIPPAGE_LIQUIDITY_STRESS",
            "手续费、滑点倍增与 2% 成交量上限压力测试",
            "PASS" if s8_pass else "FAIL",
            (
                f"样本外扣费压力测试：1x 净收益 {float(stress_runs['1x']['return_pct'] or 0.0):+.2f}% -> "
                f"2x 摩擦+2%容量上限净收益 {stress_2x_ret:+.2f}% -> "
                f"3x 极端摩擦净收益 {float(stress_runs['3x']['return_pct'] or 0.0):+.2f}%。"
            ),
            stress_runs,
        )
    )

    # =========================================================================
    # STAGE 9: Stationary Block Bootstrap & Monte Carlo Resampling
    # =========================================================================
    boot_res = run_stationary_block_bootstrap(
        equity_curve=full_bt.get("equity_curve") or [],
        periods_per_year=ppy,
        risk_free_rate=rf,
        avg_block_len=10,
        n_sims=1000,
        seed=42,
    )
    mc_res = run_monte_carlo_stress(
        trades=full_bt.get("trades") or [],
        initial_capital=initial_capital,
        n_sims=600,
        slippage_shock_bps=12.0,
        skip_prob=0.05,
        seed=42,
    )
    prob_pos_sharpe = float(boot_res.get("prob_positive_sharpe_pct") or 0.0)
    s9_pass = bool(boot_res.get("success")) and prob_pos_sharpe >= 70.0 and mc_res.get("verdict") != "FRAGILE"
    if not s9_pass:
        failure_reasons.append("STAGE_9_BOOTSTRAP_FRAGILE")
    stages.append(
        _stage(
            9,
            "STATIONARY_BOOTSTRAP_MONTE_CARLO",
            "时间序列平稳块重采样与蒙特卡洛检验",
            "PASS" if s9_pass else "FAIL",
            (
                f"Politis-Romano 1000 次块重采样正 Sharpe 概率 {prob_pos_sharpe:.1f}%、"
                f"Sharpe 95% CI {boot_res.get('sharpe_ci_95')}；交易级蒙特卡洛评级：{mc_res.get('verdict')}。"
            ),
            {
                "stationary_bootstrap": boot_res,
                "trade_monte_carlo_verdict": mc_res.get("verdict"),
                "trade_monte_carlo_summary": mc_res.get("summary"),
            },
        )
    )

    # =========================================================================
    # STAGE 10: Deflated Sharpe Ratio (DSR), CSCV PBO & CombinatorialPurgedCV
    # =========================================================================
    cum_trials = get_cumulative_trials(strategy_id) + 1  # include current 12-stage trial
    eq_full = np.asarray([float(pt["equity"]) for pt in (full_bt.get("equity_curve") or [])], dtype=np.float64)
    rets_full = np.diff(eq_full) / np.maximum(eq_full[:-1], 1e-9) if len(eq_full) >= 30 else np.zeros(0)
    dsr_res = (
        compute_deflated_sharpe_ratio(
            rets_full,
            periods_per_year=ppy,
            risk_free_rate=rf,
            n_trials=cum_trials,
        )
        if len(rets_full) >= 30
        else {}
    )
    dsr_pct = round(float((dsr_res or {}).get("dsr_pct") or 0.0), 2)

    cpcv_res = run_cpcv_pbo_validation(
        symbol=canon_sym,
        bars=dev_bars,
        strategy_id=strategy_id,
        base_params=strategy_params,
        interval=tf,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )
    pbo_val = cpcv_res.get("pbo")
    s10_pass = (
        dsr_pct >= float(thresholds["min_dsr_pct"])
        and bool(cpcv_res.get("success"))
        and pbo_val is not None
        and float(pbo_val) <= float(thresholds["max_pbo"])
    )
    if not s10_pass:
        failure_reasons.append("STAGE_10_DSR_OR_PBO_FAILED")
    stages.append(
        _stage(
            10,
            "DSR_PBO_CPCV",
            "DSR 去偏夏普、PBO 过拟合概率与净化组合交叉验证",
            "PASS" if s10_pass else "FAIL",
            (
                f"累计试验次数 N={cum_trials} 下 DSR={dsr_pct:.1f}%（门槛 ≥{thresholds['min_dsr_pct']}%），"
                f"CPCV({cpcv_res.get('n_combinations', 0)} 组净化切分) PBO={(pbo_val * 100.0 if pbo_val is not None else 100.0):.1f}% "
                f"（门槛 ≤{float(thresholds['max_pbo']) * 100:.0f}%）。"
            ),
            {
                "cumulative_trials_n": cum_trials,
                "dsr_pct": dsr_pct,
                "pbo": pbo_val,
                "cpcv": cpcv_res,
            },
        )
    )

    core_10_passed = all(st["status"] == "PASS" for st in stages[:10])

    # =========================================================================
    # STAGE 11: Real-Time Shadow Trading & Paper Verification
    # =========================================================================
    db = SessionLocal()
    try:
        ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first()
        shadow_gate = (
            inspect_shadow_gate_for_version(ver_row, db)
            if ver_row
            else {"passed": False, "status": "PENDING", "reason_zh": "未注册版本"}
        )
        # V-03: strictly enforce forward-only origin on any shadow trades carrying `execution_origin`
        excluded_non_forward = 0
        if ver_row is not None and ver_row.linked_shadow_session_id:
            from models.shadow import ShadowTrade

            sess_trades = (
                db.query(ShadowTrade)
                .filter_by(session_id=ver_row.linked_shadow_session_id)
                .all()
            )
            tagged_trades = [t for t in sess_trades if getattr(t, "execution_origin", None) is not None]
            if tagged_trades:
                _, excluded_list = filter_forward_shadow_orders(tagged_trades)
                excluded_non_forward = len(excluded_list)
                if excluded_non_forward > 0:
                    s11_eval = evaluate_stage11_shadow_orders(
                        tagged_trades,
                        elapsed_days=float(shadow_gate.get("elapsed_days") or 0.0),
                        min_days=int(shadow_gate.get("min_days") or 14),
                        min_trades=int(shadow_gate.get("min_trades") or 10),
                    )
                    shadow_gate["closed_trades"] = s11_eval["closed_forward_trades"]
                    if not s11_eval["passed"]:
                        shadow_gate["passed"] = False
                        if shadow_gate.get("status") == "PASS":
                            shadow_gate["status"] = "PENDING"
                        shadow_gate["reason_zh"] = (
                            f"已严格排除 {excluded_non_forward} 笔非 FORWARD（BACKFILL/REPLAY）成交，"
                            f"仅剩 {s11_eval['closed_forward_trades']}/{s11_eval['min_trades']} 笔前向闭环成交。"
                        )
        shadow_gate["forward_origin_only"] = True
        shadow_gate["excluded_non_forward_orders"] = excluded_non_forward
    finally:
        db.close()

    s11_status = shadow_gate["status"] if core_10_passed else ("FAIL" if shadow_gate["status"] == "FAIL" else "PENDING")
    stages.append(
        _stage(
            11,
            "REALTIME_SHADOW_VERIFICATION",
            "实时影子交易与模拟账户前向验证",
            s11_status,
            shadow_gate["reason_zh"],
            shadow_gate,
        )
    )

    # =========================================================================
    # STAGE 12: Human Audit & Live Capital Admission
    # =========================================================================
    is_live_approved = ver_info.get("lifecycle_state") == "APPROVED_LIVE" and core_10_passed and shadow_gate["passed"]
    s12_status = "PASS" if is_live_approved else "PENDING"
    s12_summary = (
        f"已由 {ver_info.get('approved_by')} 签署实盘准入许可。"
        if is_live_approved
        else "实盘资金默认锁定：须第 1–11 阶全部 PASS 后由人工审核签署方可解锁实盘交易权限。"
    )
    stages.append(
        _stage(
            12,
            "HUMAN_AUDIT_LIVE_ADMISSION",
            "人工复核与实盘资金准入闸门",
            s12_status,
            s12_summary,
            {"approved_live": is_live_approved, "approved_by": ver_info.get("approved_by")},
        )
    )

    # Determine overall lifecycle transition & recommendation
    if holdout_contaminated:
        overall_status = "HOLDOUT_CONTAMINATED"
        recommendation = "RETIRE"
        rec_zh = "该版本重复使用了独立保留样本集，存在选样污染，建议淘汰此参数版本并在新时间窗重构假设。"
    elif not s2_pass or shadow_gate["status"] == "FAIL" or (pbo_val is not None and float(pbo_val) > 0.60):
        overall_status = "REJECTED"
        recommendation = "RETIRE"
        rec_zh = "触发未来数据泄漏、高过拟合概率（PBO>60%）或影子盘回撤阵亡，建议淘汰。"
    elif core_10_passed and shadow_gate["passed"] and is_live_approved:
        overall_status = "APPROVED_LIVE"
        recommendation = "APPROVED_LIVE"
        rec_zh = "12 阶全链路验证与人工签署齐备，允许在授权风控预算内实盘运行。"
    elif core_10_passed and shadow_gate["passed"]:
        overall_status = "SHADOW_PASSED"
        recommendation = "READY_FOR_HUMAN_APPROVAL"
        rec_zh = "第 1–11 阶历史、统计与实时影子验证全部通过，可提交人工复核签署实盘准入。"
    elif core_10_passed:
        overall_status = "VALIDATED"
        recommendation = "PROMOTE_TO_SHADOW"
        rec_zh = "历史检验已通过，仍需模拟交易验证。历史结果不保证未来收益。"
    else:
        overall_status = "REJECTED"
        recommendation = "CONTINUE_RESEARCH"
        rec_zh = f"未通过全部核心验证门槛（未过项：{', '.join(failure_reasons[:3])}），仅保留研究候选标记，禁止进入实盘。"

    # Keep the exact input identity alongside the audit, without changing historical rows.
    def digest_bars(series):
        raw = json.dumps(list(series), sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    inputs = {
        "code_hash": ver_info["code_hash"],
        "indicator_manifest_hash": compute_indicator_manifest_hash(),
        "params_hash": ver_info["params_hash"],
        "symbol": canon_sym,
        "bars_sha256": digest_bars(closed_bars),
        "from": dates_seq[0],
        "through": dates_seq[-1],
        "benchmark_symbol": benchmark_symbol,
        "benchmark_sha256": digest_bars(benchmark_bars) if benchmark_bars else None,
        "execution": {
            "initial_capital": initial_capital,
            "commission_per_trade": commission_per_trade,
            "slippage_pct": slippage_pct,
            "stop_loss_pct": stop_loss_pct,
            "take_profit_pct": take_profit_pct,
            "cooldown_bars": cooldown_bars,
        },
    }
    stages[0]["metrics"]["validation_inputs"] = inputs

    # Persist Experiment Trial + Validation Report + Update StrategyVersion
    exp_rec = record_experiment_trial(
        strategy_id=strategy_id,
        strategy_version_id=ver_info["id"],
        experiment_type="FULL_12_STAGE",
        symbol=canon_sym,
        timeframe=tf,
        params=strategy_params,
        trial_count_added=1,
        net_return_pct=bt_m.get("total_return_pct"),
        oos_return_pct=ho_ret,
        sharpe_ratio=bt_m.get("sharpe_ratio"),
        oos_sharpe_ratio=effective_oos_sharpe,
        dsr_pct=dsr_pct,
        pbo=pbo_val,
        max_drawdown_pct=ho_m.get("max_drawdown_pct"),
        trade_count=combined_oos_trades,
        status="PASS" if core_10_passed else ("ELIMINATED" if recommendation == "RETIRE" else "FAIL"),
        failure_reasons=failure_reasons,
        summary={"overall_status": overall_status, "recommendation": recommendation, "validation_inputs": inputs},
    )

    passed_count = sum(1 for st in stages if st["status"] == "PASS")
    db = SessionLocal()
    try:
        report_row = StrategyValidationReport(
            strategy_version_id=ver_info["id"],
            strategy_id=strategy_id,
            symbol=canon_sym,
            market=mkt,
            timeframe=tf,
            frozen_thresholds_json=json.dumps(thresholds, ensure_ascii=False),
            stages_json=json.dumps(stages, ensure_ascii=False),
            overall_status=overall_status,
            passed_stages_count=passed_count,
            core_10_passed=core_10_passed,
            cumulative_trials_used=exp_rec["cumulative_trials"],
            net_return_pct=bt_m.get("total_return_pct"),
            oos_return_pct=round(ho_ret, 2),
            oos_sharpe=effective_oos_sharpe,
            dsr_pct=dsr_pct,
            pbo=pbo_val,
            stress_2x_return_pct=round(stress_2x_ret, 2),
            regime_summary_json=json.dumps(regime_res, ensure_ascii=False),
            bootstrap_summary_json=json.dumps(boot_res, ensure_ascii=False),
            recommendation=recommendation,
            recommendation_zh=rec_zh,
        )
        db.add(report_row)
        db.flush()

        ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first()
        if ver_row is not None:
            ver_row.latest_validation_id = report_row.id
            ver_row.target_symbol = canon_sym
            ver_row.target_market = mkt
            ver_row.expected_metrics_json = json.dumps(
                {
                    "oos_return_pct": round(ho_ret, 2),
                    "oos_sharpe": effective_oos_sharpe,
                    "oos_max_dd_pct": ho_m.get("max_drawdown_pct"),
                    "win_rate_pct": ho_m.get("win_rate_pct"),
                    "dsr_pct": dsr_pct,
                    "pbo": pbo_val,
                    "stress_2x_return_pct": round(stress_2x_ret, 2),
                },
                ensure_ascii=False,
            )
            if ver_row.lifecycle_state not in ("RETIRED", "PAUSED_DRIFT"):
                if overall_status in ("REJECTED", "HOLDOUT_CONTAMINATED"):
                    ver_row.lifecycle_state = "RESEARCH"
                else:
                    ver_row.lifecycle_state = overall_status

        db.commit()
        db.refresh(report_row)
        if ver_row is not None:
            db.refresh(ver_row)
        out = serialize_validation_report(report_row)
        out["version"] = serialize_strategy_version(ver_row) if ver_row is not None else ver_info
        out["failure_reasons"] = failure_reasons
        return out
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
