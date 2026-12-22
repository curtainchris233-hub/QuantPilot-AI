"""Cross-sectional factor panels with Polars and the pandas reference implementation."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from .factor_library import (
    cs_rank,
    _prepare_ohlcv_df,
    _f_alpha026_high_vol_exhaustion,
    _f_pead_catalyst_drift,
    FACTOR_CATALOG,
    compute_factor_frame,
)
from .ic_suite import _compute_forward_next_open_returns, PANEL_LIMITS

if TYPE_CHECKING:
    import polars as pl


def _evaluate_cross_sectional_panel_factors_pandas(
    symbol_bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    horizon: int = 5,
    factor_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Reference Pandas/SciPy cross-sectional RankIC & ICIR baseline preserved for parity & fallback."""
    if len(symbol_bars_map) < 3:
        return {
            "success": False,
            "reason": "截面因子检验至少需要 3 个及以上同市场/跨资产标的序列。",
            "factors": [],
        }

    fwd_panels: Dict[str, pd.Series] = {}
    fac_Frames: Dict[str, pd.DataFrame] = {}

    for sym, raw_bars in symbol_bars_map.items():
        if not raw_bars or len(raw_bars) < 60:
            continue
        df = _prepare_ohlcv_df(raw_bars)
        dates = pd.Index([str(b.get("date") or b.get("label") or "")[:10] for b in raw_bars], name="date")
        df.index = dates
        df = df[~df.index.duplicated(keep="last")]
        fac_Frames[sym] = compute_factor_frame(df, factor_ids=factor_ids)
        fwd_panels[sym] = _compute_forward_next_open_returns(df, horizon=horizon)

    if len(fac_Frames) < 3:
        return {"success": False, "reason": "有效历史 K 线 ≥ 60 根的标的数量不足 3 个。", "factors": []}

    ret_wide = pd.DataFrame(fwd_panels).sort_index()
    selected = list(factor_ids) if factor_ids else list(FACTOR_CATALOG.keys())
    from scipy import stats as sp_stats

    results: List[Dict[str, Any]] = []

    for fid in selected:
        fac_wide = pd.DataFrame({sym: fac_Frames[sym][fid] for sym in fac_Frames}).reindex(ret_wide.index)
        fac_ranked = cs_rank(fac_wide)
        daily_rics: List[float] = []
        for dt in ret_wide.index:
            f_row = fac_ranked.loc[dt]
            r_row = ret_wide.loc[dt]
            mask = f_row.notna() & r_row.notna()
            if int(mask.sum()) < 3:
                continue
            fv = f_row[mask].to_numpy(dtype=np.float64)
            rv = r_row[mask].to_numpy(dtype=np.float64)
            if np.std(fv) <= 1e-12 or np.std(rv) <= 1e-12:
                continue
            rc, _ = sp_stats.spearmanr(fv, rv)
            if math.isfinite(rc):
                daily_rics.append(float(rc))

        meta = FACTOR_CATALOG[fid]
        if len(daily_rics) < 15:
            results.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "category": meta["category"],
                    "cs_days": len(daily_rics),
                    "mean_cs_rank_ic": None,
                    "cs_icir": None,
                }
            )
            continue
        arr_ic = np.asarray(daily_rics, dtype=np.float64)
        mean_ic = float(np.mean(arr_ic))
        sd_ic = float(np.std(arr_ic, ddof=1))
        icir = (mean_ic / sd_ic) * math.sqrt(252.0 / max(1, horizon)) if sd_ic > 1e-9 else None
        results.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "category": meta["category"],
                "cs_days": len(daily_rics),
                "mean_cs_rank_ic": round(mean_ic, 4),
                "cs_icir": round(icir, 3) if icir is not None else None,
                "positive_ic_days_pct": round(float(np.mean(arr_ic > 0.0) * 100.0), 1),
            }
        )

    results.sort(key=lambda r: abs(r["mean_cs_rank_ic"]) if r.get("mean_cs_rank_ic") is not None else -1.0, reverse=True)
    return {
        "success": True,
        "engine": "pandas",
        "research_only": True,
        "disclosures_zh": PANEL_LIMITS,
        "symbols": list(fac_Frames.keys()),
        "symbols_count": len(fac_Frames),
        "horizon_bars": horizon,
        "factors": results,
    }


def _pl_clean_float(expr: pl.Expr) -> pl.Expr:
    import polars as pl

    cleaned = expr.cast(pl.Float64, strict=False).fill_nan(None)
    return pl.when(cleaned.is_infinite()).then(None).otherwise(cleaned)


def _pl_ts_corr(x_expr: pl.Expr, y_expr: pl.Expr, d: int) -> pl.Expr:
    import polars as pl

    win = max(3, int(d))
    x = _pl_clean_float(x_expr)
    y = _pl_clean_float(y_expr)
    x_span = x.rolling_max(window_size=win, min_samples=win).over("symbol") - x.rolling_min(window_size=win, min_samples=win).over("symbol")
    y_span = y.rolling_max(window_size=win, min_samples=win).over("symbol") - y.rolling_min(window_size=win, min_samples=win).over("symbol")
    std_x = x.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    std_y = y.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    cov_xy = pl.rolling_cov(x, y, window_size=win, min_samples=win, ddof=1).over("symbol")
    denom = std_x * std_y
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((x_span > 1e-12) & (y_span > 1e-12) & (denom > 1e-12) & cov_xy.is_not_null() & cov_xy.is_finite())
        .then((cov_xy / denom).clip(-1.0, 1.0))
        .otherwise(0.0)
    )


def _pl_ts_zscore(s_expr: pl.Expr, d: int = 20, clip: float = 4.0) -> pl.Expr:
    import polars as pl

    win = max(3, int(d))
    c_lim = abs(float(clip))
    x = _pl_clean_float(s_expr)
    x_span = x.rolling_max(window_size=win, min_samples=win).over("symbol") - x.rolling_min(window_size=win, min_samples=win).over("symbol")
    mu = x.rolling_mean(window_size=win, min_samples=win).over("symbol")
    sd = x.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    diff = x - mu
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((x_span > 1e-12) & (sd > 1e-12) & diff.is_not_null() & diff.is_finite())
        .then((diff / sd).clip(-c_lim, c_lim))
        .otherwise(0.0)
    )


def _pl_ts_decay_linear(s_expr: pl.Expr, d: int = 5) -> pl.Expr:
    import polars as pl

    win = max(2, int(d))
    x = _pl_clean_float(s_expr)
    denom = float(win * (win + 1)) / 2.0
    lags = [x.shift(win - 1 - k).over("symbol") for k in range(win)]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    weighted = pl.sum_horizontal([lags[k] * float(k + 1) for k in range(win)]) / denom
    return pl.when(any_null).then(None).otherwise(weighted)


def _pl_ts_rank(s_expr: pl.Expr, d: int = 5) -> pl.Expr:
    import polars as pl

    win = max(2, int(d))
    x = _pl_clean_float(s_expr)
    lags = [x.shift(win - 1 - k).over("symbol") for k in range(win)]
    last = lags[-1]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    w_max = pl.max_horizontal(lags)
    w_min = pl.min_horizontal(lags)
    tol = 1e-12 + 1e-5 * last.abs()
    less = pl.sum_horizontal([(lg < last).cast(pl.Float64) for lg in lags])
    eq = pl.sum_horizontal([((lg - last).abs() <= tol).cast(pl.Float64) for lg in lags])
    rank_val = (less + 0.5 * pl.max_horizontal(pl.lit(0.0), eq - 1.0)) / float(win - 1)
    return (
        pl.when(any_null)
        .then(None)
        .when((w_max - w_min) <= 1e-12)
        .then(0.5)
        .otherwise(rank_val)
    )


def _pl_causal_atr(period: int = 14) -> pl.Expr:
    """Wilder ATR built from `_tr`, seeded by the SMA of the first `period` values.

    TA-Lib / TradingView rma semantics, matching quant_core.indicators.atr exactly:
    the first output is the arithmetic mean of the first window, then
    y_t = (y_(t-1) * (n-1) + x_t) / n. The plain `ewm_mean(alpha=1/n)` that was
    used before starts from the first observation and never converges back,
    which is why the polars and pandas factor panels disagreed.
    """
    p = max(2, int(period or 14))
    import polars as pl

    idx = pl.col("row_nr")
    seeded = (
        pl.when(idx == p - 1)
        .then(pl.col("_tr").rolling_mean(window_size=p, min_samples=p).over("symbol"))
        .when(idx > p - 1)
        .then(pl.col("_tr"))
        .otherwise(None)
    )
    return seeded.ewm_mean(
        alpha=1.0 / float(p), adjust=False, min_samples=1, ignore_nulls=True
    ).over("symbol")


def _pl_exact_lag_zscore(col_name: str, d: int = 30, clip: float = 4.0) -> pl.Expr:
    """Exact two-pass centered sample zscore over `d` lags using single-depth .over('symbol')."""
    import polars as pl

    win = max(3, int(d))
    c_lim = abs(float(clip))
    lags = [pl.col(col_name).shift(k).over("symbol") for k in range(win)]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    mu = pl.sum_horizontal(lags) / float(win)
    ss = pl.sum_horizontal([(lg - mu) * (lg - mu) for lg in lags])
    sd = (ss / float(win - 1)).sqrt()
    diff = pl.col(col_name) - mu
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((~any_null) & (sd > 1e-12) & diff.is_not_null() & diff.is_finite())
        .then((diff / sd).clip(-c_lim, c_lim))
        .otherwise(0.0)
    )


def _attach_polars_factors_staged(
    lf: pl.LazyFrame,
    selected: Sequence[str],
    horizon: int,
) -> pl.LazyFrame:
    """Attach forward return and selected causal factors using flat non-nested .over('symbol') stages."""
    import polars as pl

    sel = set(selected)
    h = max(1, int(horizon))

    # Stage 1: single-depth lags, returns, true ranges, ts_rank(5), volume MAs
    s1: List[pl.Expr] = [
        _pl_clean_float(
            pl.when(
                pl.col("open").shift(-1).over("symbol").is_not_null()
                & (pl.col("open").shift(-1).over("symbol") != 0.0)
                & pl.col("open").shift(-(1 + h)).over("symbol").is_not_null()
            )
            .then(
                pl.col("open").shift(-(1 + h)).over("symbol")
                / pl.col("open").shift(-1).over("symbol")
                - 1.0
            )
            .otherwise(None)
        ).alias("fwd_ret"),
        _pl_clean_float(pl.col("close") / pl.col("close").shift(1).over("symbol") - 1.0).alias("_ret1"),
    ]

    if "alpha_tsmom_vol_scaled" in sel:
        close_c = pl.col("close").clip(lower_bound=1e-9)
        s1.append(
            _pl_clean_float(close_c.log() - close_c.log().shift(20).over("symbol")).alias("_tsmom_lm20")
        )
    if "alpha_006_neg_open_vol_corr" in sel:
        lv = pl.col("volume").clip(lower_bound=0.0).log1p()
        s1.append(_pl_clean_float(-1.0 * _pl_ts_corr(pl.col("open"), lv, 10)).alias("alpha_006_neg_open_vol_corr"))
    if "alpha_012_vol_sign_reversal" in sel:
        dv = pl.col("volume") - pl.col("volume").shift(1).over("symbol")
        vol_sign = pl.when(dv.is_null()).then(None).when(dv > 0.0).then(1.0).when(dv < 0.0).then(-1.0).otherwise(0.0)
        s1.append(vol_sign.alias("_a012_vsign"))
    if "alpha_026_high_vol_exhaustion" in sel:
        s1.append(_pl_ts_rank(pl.col("volume"), 5).alias("_a026_rv"))
        s1.append(_pl_ts_rank(pl.col("high"), 5).alias("_a026_rh"))
    if "alpha_041_vwap_displacement" in sel or "alpha_vol_squeeze_ratio" in sel:
        prev_c = pl.col("close").shift(1).over("symbol")
        s1.append(
            pl.max_horizontal(
                (pl.col("high") - pl.col("low")).abs(),
                (pl.col("high") - prev_c).abs(),
                (pl.col("low") - prev_c).abs(),
            ).alias("_tr")
        )
    if "alpha_054_candle_body_power" in sel:
        cls_c = pl.col("close").clip(lower_bound=1e-9)
        rng = (pl.col("high") - pl.col("low")).clip(lower_bound=1e-6)
        val54 = ((cls_c - pl.col("low")) / rng) * (pl.col("open") / cls_c).clip(0.5, 2.0).pow(5.0)
        s1.append(_pl_clean_float(_pl_ts_zscore(val54, 15, 4.0)).alias("alpha_054_candle_body_power"))
    if "alpha_101_intrabar_strength" in sel:
        rng101 = (pl.col("high") - pl.col("low")) + 1e-4 * pl.col("close").clip(lower_bound=1.0)
        s1.append(_pl_clean_float(_pl_ts_decay_linear((pl.col("close") - pl.col("open")) / rng101, 5)).alias("alpha_101_intrabar_strength"))
    if "alpha_vol_squeeze_ratio" in sel:
        s1.append(pl.col("close").rolling_std(window_size=20, min_samples=20, ddof=1).over("symbol").alias("_sq_std20"))
        dc10 = pl.col("close") - pl.col("close").shift(10).over("symbol")
        s1.append(
            pl.when(dc10.is_null()).then(None).when(dc10 > 0.0).then(1.0).when(dc10 < 0.0).then(-1.0).otherwise(0.0).alias("_sq_mdir")
        )
    if "alpha_pead_catalyst_drift" in sel:
        prev_c = pl.col("close").shift(1).over("symbol")
        s1.append(
            pl.when(prev_c.is_not_null() & (prev_c != 0.0)).then(pl.col("open") / prev_c - 1.0).otherwise(None).alias("_pead_gap")
        )
        s1.append(pl.col("volume").rolling_mean(window_size=20, min_samples=10).over("symbol").alias("_pead_vma0"))
    if "alpha_crypto_funding_flow" in sel:
        s1.append(pl.col("volume").rolling_mean(window_size=20, min_samples=10).over("symbol").alias("_cf_vma20"))
        s1.append(_pl_ts_zscore(pl.col("funding_rate").fill_null(0.0), 24, 4.0).alias("_cf_fr_z"))

    lf = lf.with_columns(s1)

    # Stage 2: rolling stats on _ret1, _tr EWM, _a026 corr, amihud ffill, pead shift(1), crypto decay_linear
    s2: List[pl.Expr] = []
    if "alpha_tsmom_vol_scaled" in sel:
        vol20 = pl.col("_ret1").rolling_std(window_size=20, min_samples=15, ddof=1).over("symbol") * math.sqrt(20.0)
        s2.append(
            _pl_clean_float(
                pl.when(pl.col("row_nr") < 20)
                .then(None)
                .when((vol20 > 1e-8) & pl.col("_tsmom_lm20").is_not_null())
                .then((pl.col("_tsmom_lm20") / vol20).clip(-4.0, 4.0))
                .otherwise(0.0)
            ).alias("alpha_tsmom_vol_scaled")
        )
    if "alpha_012_vol_sign_reversal" in sel:
        s2.append(_pl_clean_float((pl.col("_a012_vsign") * (-1.0 * pl.col("_ret1"))).clip(-0.25, 0.25)).alias("alpha_012_vol_sign_reversal"))
    if "alpha_026_high_vol_exhaustion" in sel:
        x_lags = [pl.col("_a026_rv").shift(4 - k).over("symbol") for k in range(5)]
        y_lags = [pl.col("_a026_rh").shift(4 - k).over("symbol") for k in range(5)]
        any_xy_null = pl.any_horizontal([*[lg.is_null() for lg in x_lags], *[lg.is_null() for lg in y_lags]])
        mx = pl.sum_horizontal(x_lags) / 5.0
        my = pl.sum_horizontal(y_lags) / 5.0
        sx = (pl.sum_horizontal([(lg - mx) * (lg - mx) for lg in x_lags]) / 4.0).sqrt()
        sy = (pl.sum_horizontal([(lg - my) * (lg - my) for lg in y_lags]) / 4.0).sqrt()
        cxy = pl.sum_horizontal([(x_lags[k] - mx) * (y_lags[k] - my) for k in range(5)]) / 4.0
        dn_xy = sx * sy
        corr5 = (
            pl.when(pl.col("row_nr") < 4)
            .then(None)
            .when((~any_xy_null) & (dn_xy > 1e-12))
            .then((cxy / dn_xy).clip(-1.0, 1.0).round(12))
            .otherwise(0.0)
        )
        s2.append(corr5.alias("_a026_corr"))
    if "alpha_041_vwap_displacement" in sel:
        hl_geo = (pl.col("high") * pl.col("low")).clip(lower_bound=1e-9).sqrt()
        tp = (pl.col("high") + pl.col("low") + pl.col("close")) / 3.0
        vol_c = pl.col("volume").clip(lower_bound=0.0)
        pv_sum = (tp * vol_c).rolling_sum(window_size=5, min_samples=3).over("symbol")
        v_sum = vol_c.rolling_sum(window_size=5, min_samples=3).over("symbol")
        tp_mean = tp.rolling_mean(window_size=5, min_samples=3).over("symbol")
        vwap_5 = pl.when(v_sum > 0.0).then(pv_sum / v_sum).otherwise(tp_mean)
        atr_14 = _pl_causal_atr(14)
        s2.append(
            _pl_clean_float(
                pl.when(atr_14.is_not_null() & (atr_14 != 0.0))
                .then(((hl_geo - vwap_5) / atr_14).clip(-4.0, 4.0))
                .otherwise(None)
            ).alias("alpha_041_vwap_displacement")
        )
    if "alpha_amihud_liquidity_quality" in sel:
        dvol = (pl.col("close") * pl.col("volume")).clip(lower_bound=0.0)
        illiq = pl.when((dvol > 0.0) & pl.col("_ret1").is_not_null()).then(pl.col("_ret1").abs() / (dvol + 1e-6)).otherwise(None)
        s2.append(illiq.forward_fill().over("symbol").alias("_amihud_ff"))
    if "alpha_vol_squeeze_ratio" in sel:
        atr_20 = _pl_causal_atr(20)
        kc_half = 1.5 * atr_20
        comp = pl.when(kc_half.is_not_null() & (kc_half != 0.0)).then(1.0 - ((2.0 * pl.col("_sq_std20")) / kc_half)).otherwise(None)
        s2.append(_pl_clean_float((comp * pl.col("_sq_mdir")).clip(-3.0, 3.0)).alias("alpha_vol_squeeze_ratio"))
    if "alpha_quality_sortino_stability" in sel:
        downside = pl.when(pl.col("_ret1") < 0.0).then(pl.col("_ret1")).otherwise(0.0)
        has_neg = downside.rolling_min(window_size=40, min_samples=20).over("symbol") < -1e-15
        dn_std = (downside * downside).rolling_mean(window_size=40, min_samples=20).over("symbol").sqrt()
        mu40 = pl.col("_ret1").rolling_mean(window_size=40, min_samples=20).over("symbol")
        s2.append(
            _pl_clean_float(
                pl.when(has_neg & dn_std.is_not_null() & (dn_std > 1e-15) & mu40.is_not_null())
                .then((mu40 / dn_std).clip(-3.0, 3.0) * math.sqrt(40.0))
                .otherwise(None)
            ).alias("alpha_quality_sortino_stability")
        )
    if "alpha_pead_catalyst_drift" in sel:
        s2.append(pl.col("_pead_vma0").shift(1).over("symbol").alias("_pead_vma"))
    if "alpha_crypto_funding_flow" in sel:
        rng_cf = pl.col("high") - pl.col("low")
        clv = pl.when(rng_cf != 0.0).then(((pl.col("close") - pl.col("low")) - (pl.col("high") - pl.col("close"))) / rng_cf).otherwise(0.0).fill_null(0.0)
        order_imb = pl.when(pl.col("has_tbr")).then((pl.col("taker_buy_ratio").fill_null(0.5) - 0.5) * 2.0).otherwise(clv)
        vol_norm = (
            pl.when(pl.col("_cf_vma20").is_not_null() & (pl.col("_cf_vma20") != 0.0))
            .then(pl.col("volume") / pl.col("_cf_vma20"))
            .otherwise(1.0)
            .fill_null(1.0)
            .clip(0.0, 4.0)
        )
        s2.append(_pl_ts_decay_linear(order_imb * vol_norm, 6).alias("_cf_dec6"))

    if s2:
        lf = lf.with_columns(s2)

    # Stage 3: a026 rolling_max, amihud zscore, pead ewm, crypto flow zscore
    s3: List[pl.Expr] = []
    if "alpha_026_high_vol_exhaustion" in sel:
        s3.append(
            _pl_clean_float(-1.0 * pl.col("_a026_corr").rolling_max(window_size=3, min_samples=3).over("symbol")).alias(
                "alpha_026_high_vol_exhaustion"
            )
        )
    if "alpha_amihud_liquidity_quality" in sel:
        s3.append(_pl_clean_float(-1.0 * _pl_ts_zscore(pl.col("_amihud_ff"), 20, 4.0)).alias("alpha_amihud_liquidity_quality"))
    if "alpha_pead_catalyst_drift" in sel:
        rng_p = pl.col("high") - pl.col("low")
        close_loc = pl.when(rng_p != 0.0).then((pl.col("close") - pl.col("low")) / rng_p).otherwise(0.5).fill_null(0.5)
        vol_ratio = (
            pl.when(pl.col("_pead_vma").is_not_null() & (pl.col("_pead_vma") != 0.0))
            .then(pl.col("volume") / pl.col("_pead_vma"))
            .otherwise(1.0)
            .fill_null(1.0)
        )
        pos_ev = (pl.col("_pead_gap") >= 0.018) & (vol_ratio >= 1.5) & (close_loc >= 0.60)
        neg_ev = (pl.col("_pead_gap") <= -0.018) & (vol_ratio >= 1.5) & (close_loc <= 0.40)
        auto_imp = (
            pl.when(pos_ev)
            .then((pl.col("_pead_gap") * pl.min_horizontal(vol_ratio, pl.lit(4.0))).clip(0.0, 0.25))
            .when(neg_ev)
            .then((pl.col("_pead_gap") * pl.min_horizontal(vol_ratio, pl.lit(4.0))).clip(-0.25, 0.0))
            .otherwise(0.0)
        )
        impulse = pl.when(pl.col("has_es")).then(pl.col("earnings_surprise").fill_null(0.0)).otherwise(auto_imp)
        alpha_hl7 = 1.0 - math.exp(-math.log(2.0) / 7.0)
        drift_raw = impulse.ewm_mean(alpha=alpha_hl7, adjust=False, min_samples=1, ignore_nulls=False).over("symbol")
        s3.append(pl.when(pl.col("row_nr") < 20).then(None).otherwise(drift_raw).alias("_pead_drift"))
    if "alpha_crypto_funding_flow" in sel:
        flow_z = _pl_ts_zscore(pl.col("_cf_dec6"), 24, 4.0)
        carry_c = -0.55 * pl.col("_cf_fr_z")
        s3.append(
            _pl_clean_float(
                pl.when(pl.col("has_fr")).then((0.65 * flow_z + carry_c).clip(-4.0, 4.0)).otherwise(flow_z)
            ).alias("alpha_crypto_funding_flow")
        )

    if s3:
        lf = lf.with_columns(s3)

    # Stage 4: PEAD final exact two-pass zscore on _pead_drift
    if "alpha_pead_catalyst_drift" in sel:
        lf = lf.with_columns(
            _pl_clean_float(_pl_exact_lag_zscore("_pead_drift", 30, 4.0)).alias("alpha_pead_catalyst_drift")
        )

    return lf


def _safe_finite_opt(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


def evaluate_cross_sectional_panel_factors(
    symbol_bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    horizon: int = 5,
    factor_ids: Optional[Sequence[str]] = None,
    engine: str = "polars",
) -> Dict[str, Any]:
    """Qlib-style Point-in-Time Cross-Sectional `RankIC` & `ICIR` across a multi-asset panel (E04 Polars LazyFrame)."""
    eng_norm = str(engine or "polars").strip().lower()
    if eng_norm == "pandas":
        return _evaluate_cross_sectional_panel_factors_pandas(
            symbol_bars_map, horizon=horizon, factor_ids=factor_ids
        )
    if eng_norm != "polars":
        raise ValueError(f"Unsupported factor panel engine {engine!r}; expected 'polars' or 'pandas'")

    if len(symbol_bars_map) < 3:
        return {
            "success": False,
            "reason": "截面因子检验至少需要 3 个及以上同市场/跨资产标的序列。",
            "factors": [],
        }

    selected = list(factor_ids) if factor_ids else list(FACTOR_CATALOG.keys())
    for fid in selected:
        if fid not in FACTOR_CATALOG:
            raise KeyError(f"Unknown factor_id: {fid}")

    h = max(1, int(horizon))
    valid_symbols: List[str] = []
    sym_col: List[str] = []
    date_col: List[str] = []
    open_col: List[Optional[float]] = []
    high_col: List[Optional[float]] = []
    low_col: List[Optional[float]] = []
    close_col: List[Optional[float]] = []
    vol_col: List[float] = []
    has_tbr_col: List[bool] = []
    tbr_col: List[Optional[float]] = []
    has_fr_col: List[bool] = []
    fr_col: List[Optional[float]] = []
    pead_exact_col: List[Optional[float]] = []
    a026_exact_col: List[Optional[float]] = []
    null_ohlc_symbols: Dict[str, List[Mapping[str, Any]]] = {}

    need_es = "alpha_pead_catalyst_drift" in selected
    need_a026 = "alpha_026_high_vol_exhaustion" in selected
    need_crypto_opt = "alpha_crypto_funding_flow" in selected

    for sym, raw_bars in symbol_bars_map.items():
        if not raw_bars or len(raw_bars) < 60:
            continue
        dedup_by_date: Dict[str, Mapping[str, Any]] = {}
        for b in raw_bars:
            d_key = str(b.get("date") or b.get("label") or "")[:10]
            if d_key in dedup_by_date:
                del dedup_by_date[d_key]
            dedup_by_date[d_key] = b

        valid_symbols.append(sym)
        sym_rows = list(dedup_by_date.items())
        sym_has_es = need_es and any("earnings_surprise" in b for _, b in sym_rows)
        sym_has_tbr = need_crypto_opt and any("taker_buy_ratio" in b for _, b in sym_rows)
        sym_has_fr = need_crypto_opt and any("funding_rate" in b for _, b in sym_rows)
        saw_ohlc_null = False

        s_opens: List[float] = []
        s_highs: List[float] = []
        s_lows: List[float] = []
        s_closes: List[float] = []
        s_vols: List[float] = []
        s_es: List[Optional[float]] = []

        for d_key, b in sym_rows:
            o = _safe_finite_opt(b.get("open"))
            hi = _safe_finite_opt(b.get("high"))
            lo = _safe_finite_opt(b.get("low"))
            cl = _safe_finite_opt(b.get("close"))
            if o is None or hi is None or lo is None or cl is None:
                saw_ohlc_null = True
            v_opt = _safe_finite_opt(b.get("volume"))
            v_val = v_opt if v_opt is not None else 0.0
            sym_col.append(sym)
            date_col.append(d_key)
            open_col.append(o)
            high_col.append(hi)
            low_col.append(lo)
            close_col.append(cl)
            vol_col.append(v_val)
            if need_es or need_a026:
                s_opens.append(float("nan") if o is None else o)
                s_highs.append(float("nan") if hi is None else hi)
                s_lows.append(float("nan") if lo is None else lo)
                s_closes.append(float("nan") if cl is None else cl)
                s_vols.append(v_val)
                if sym_has_es:
                    s_es.append(_safe_finite_opt(b.get("earnings_surprise")))
            if need_crypto_opt:
                has_tbr_col.append(sym_has_tbr)
                tbr_col.append(_safe_finite_opt(b.get("taker_buy_ratio")) if sym_has_tbr else None)
                has_fr_col.append(sym_has_fr)
                fr_col.append(_safe_finite_opt(b.get("funding_rate")) if sym_has_fr else None)

        if need_es or need_a026:
            aux_df_dict: Dict[str, Any] = {
                "open": s_opens,
                "high": s_highs,
                "low": s_lows,
                "close": s_closes,
                "volume": s_vols,
            }
            if sym_has_es:
                aux_df_dict["earnings_surprise"] = s_es
            aux_df = pd.DataFrame(aux_df_dict)
            if need_es:
                pead_s = _f_pead_catalyst_drift(aux_df)
                for pv in pead_s.tolist():
                    pead_exact_col.append(None if (pv is None or pd.isna(pv) or not math.isfinite(float(pv))) else float(pv))
            if need_a026:
                a26_s = _f_alpha026_high_vol_exhaustion(aux_df)
                for av in a26_s.tolist():
                    a026_exact_col.append(None if (av is None or pd.isna(av) or not math.isfinite(float(av))) else float(av))

        if saw_ohlc_null:
            null_ohlc_symbols[sym] = [b for _, b in sym_rows]

    if len(valid_symbols) < 3:
        return {"success": False, "reason": "有效历史 K 线 ≥ 60 根的标的数量不足 3 个。", "factors": []}

    import polars as pl

    base_data: Dict[str, Any] = {
        "symbol": pl.Series("symbol", sym_col, dtype=pl.String),
        "date": pl.Series("date", date_col, dtype=pl.String),
        "open": pl.Series("open", open_col, dtype=pl.Float64),
        "high": pl.Series("high", high_col, dtype=pl.Float64),
        "low": pl.Series("low", low_col, dtype=pl.Float64),
        "close": pl.Series("close", close_col, dtype=pl.Float64),
        "volume": pl.Series("volume", vol_col, dtype=pl.Float64),
    }
    if need_es:
        base_data["alpha_pead_catalyst_drift"] = pl.Series(
            "alpha_pead_catalyst_drift", pead_exact_col, dtype=pl.Float64
        )
    if need_a026:
        base_data["alpha_026_high_vol_exhaustion"] = pl.Series(
            "alpha_026_high_vol_exhaustion", a026_exact_col, dtype=pl.Float64
        )
    if need_crypto_opt:
        base_data["has_tbr"] = pl.Series("has_tbr", has_tbr_col, dtype=pl.Boolean)
        base_data["taker_buy_ratio"] = pl.Series("taker_buy_ratio", tbr_col, dtype=pl.Float64)
        base_data["has_fr"] = pl.Series("has_fr", has_fr_col, dtype=pl.Boolean)
        base_data["funding_rate"] = pl.Series("funding_rate", fr_col, dtype=pl.Float64)

    lf = pl.DataFrame(base_data).lazy().with_columns(
        pl.int_range(0, pl.len()).over("symbol").alias("row_nr")
    )
    polars_ts_factors = [
        f for f in selected if f not in ("alpha_pead_catalyst_drift", "alpha_026_high_vol_exhaustion")
    ]
    lf_ts = _attach_polars_factors_staged(lf, polars_ts_factors, horizon=h)

    if null_ohlc_symbols:
        # Rare adversarial NaN-OHLC symbol patch: guarantee exact Pandas ewm/rolling ignore_na semantics
        ts_df = lf_ts.collect()
        override_rows: List[pl.DataFrame] = []
        for n_sym, s_bars in null_ohlc_symbols.items():
            pdf = _prepare_ohlcv_df(s_bars)
            p_dates = [str(b.get("date") or b.get("label") or "")[:10] for b in s_bars]
            p_fac = compute_factor_frame(pdf, factor_ids=selected)
            p_fwd = _compute_forward_next_open_returns(pdf, horizon=h)
            ov_dict: Dict[str, Any] = {
                "symbol": pl.Series("symbol", [n_sym] * len(s_bars), dtype=pl.String),
                "date": pl.Series("date", p_dates, dtype=pl.String),
                "fwd_ret": pl.Series(
                    "fwd_ret",
                    [None if pd.isna(v) else float(v) for v in p_fwd.tolist()],
                    dtype=pl.Float64,
                ),
            }
            for fid in selected:
                ov_dict[fid] = pl.Series(
                    fid,
                    [None if pd.isna(v) else float(v) for v in p_fac[fid].tolist()],
                    dtype=pl.Float64,
                )
            override_rows.append(pl.DataFrame(ov_dict))
        clean_part = ts_df.select(["symbol", "date", "fwd_ret", *selected]).filter(
            ~pl.col("symbol").is_in(list(null_ohlc_symbols.keys()))
        )
        lf_panel = pl.concat([clean_part, *override_rows], how="vertical").lazy()
    else:
        lf_panel = lf_ts.select(["symbol", "date", "fwd_ret", *selected])

    # Cross-sectional cs_rank per date across all valid symbols, then daily Spearman RankIC
    ranked_exprs = []
    for fid in selected:
        cs_cnt = pl.col(fid).count().over("date")
        ranked_exprs.append(
            pl.when((cs_cnt >= 2) & pl.col(fid).is_not_null())
            .then(pl.col(fid).rank(method="average").over("date") / cs_cnt.cast(pl.Float64))
            .otherwise(None)
            .alias(fid)
        )

    daily_ic_df = (
        lf_panel.with_columns(ranked_exprs)
        .unpivot(
            index=["date", "fwd_ret"],
            on=selected,
            variable_name="factor_id",
            value_name="f_ranked",
        )
        .filter(pl.col("f_ranked").is_not_null() & pl.col("fwd_ret").is_not_null())
        .with_columns(
            [
                pl.col("f_ranked").rank(method="average").over(["factor_id", "date"]).alias("_f_rk"),
                pl.col("fwd_ret").rank(method="average").over(["factor_id", "date"]).alias("_r_rk"),
            ]
        )
        .group_by(["factor_id", "date"])
        .agg(
            [
                pl.len().alias("n"),
                pl.col("f_ranked").std(ddof=0).alias("std_f"),
                pl.col("fwd_ret").std(ddof=0).alias("std_r"),
                pl.corr("_f_rk", "_r_rk", method="pearson").alias("rc"),
            ]
        )
        .filter(
            (pl.col("n") >= 3)
            & (pl.col("std_f") > 1e-12)
            & (pl.col("std_r") > 1e-12)
            & pl.col("rc").is_not_null()
            & pl.col("rc").is_finite()
        )
        .sort(["factor_id", "date"])
        .collect()
    )

    rics_by_fid: Dict[str, List[float]] = {fid: [] for fid in selected}
    for f_id, rc_val in zip(
        daily_ic_df.get_column("factor_id").to_list(),
        daily_ic_df.get_column("rc").to_list(),
    ):
        if rc_val is not None and math.isfinite(float(rc_val)):
            fv_rc = float(rc_val)
            rics_by_fid[str(f_id)].append(0.0 if abs(fv_rc) <= 1e-14 else fv_rc)

    results: List[Dict[str, Any]] = []
    for fid in selected:
        daily_rics = rics_by_fid.get(fid) or []
        meta = FACTOR_CATALOG[fid]
        if len(daily_rics) < 15:
            results.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "category": meta["category"],
                    "cs_days": len(daily_rics),
                    "mean_cs_rank_ic": None,
                    "cs_icir": None,
                }
            )
            continue
        arr_ic = np.asarray(daily_rics, dtype=np.float64)
        mean_ic = float(np.mean(arr_ic))
        sd_ic = float(np.std(arr_ic, ddof=1))
        icir = (mean_ic / sd_ic) * math.sqrt(252.0 / max(1, h)) if sd_ic > 1e-9 else None
        results.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "category": meta["category"],
                "cs_days": len(daily_rics),
                "mean_cs_rank_ic": round(mean_ic, 4),
                "cs_icir": round(icir, 3) if icir is not None else None,
                "positive_ic_days_pct": round(float(np.mean(arr_ic > 0.0) * 100.0), 1),
            }
        )

    results.sort(
        key=lambda r: abs(r["mean_cs_rank_ic"]) if r.get("mean_cs_rank_ic") is not None else -1.0,
        reverse=True,
    )
    return {
        "success": True,
        "engine": "polars",
        "research_only": True,
        "disclosures_zh": PANEL_LIMITS,
        "symbols": valid_symbols,
        "symbols_count": len(valid_symbols),
        "horizon_bars": horizon,
        "factors": results,
    }
