"""Qlib-Style Long-Panel Causal Feature Pipeline (`backend/ml/panel_builder.py`).

Design invariants:
1. Long-format panel `[date, symbol, market, sector, open, high, low, close, volume, ...24 features]`.
2. Strictly causal per-symbol computation (`<= t` only): zero forward fill from future dates,
   zero global cross-symbol `dropna` (new IPOs or holiday offsets never truncate peer symbols).
3. Macro & benchmark series (`SPY`, `^VIX`, `^VIX3M`) are joined via backward `merge_asof`
   (`direction="backward"`), never peeking past `date`. Missing VIX stays `0.0` neutral delta
   in normalized feature space (never fabricated as a fake VIX quote).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import ta

STOCK_FEATURE_COLS: List[str] = [
    "ret_1d",
    "ret_3d",
    "ret_5d",
    "ret_10d",
    "ret_20d",
    "ret_60d",
    "dist_ma20_pct",
    "dist_ma60_pct",
    "rsi_14_norm",
    "macd_hist_pct",
    "bb_width_pct",
    "bb_pos",
    "adx_14_norm",
    "stoch_k_norm",
    "atr_pct_14",
    "vol_ratio_5_20",
    "obv_slope_20d",
    "range_pos_60d",
]

CROSS_ASSET_FEATURE_COLS: List[str] = [
    "rel_alpha_5d",
    "rel_alpha_20d",
]

MACRO_FEATURE_COLS: List[str] = [
    "macro_bench_ret_20d",
    "macro_bench_above_ma50",
    "macro_vix_level_norm",
    "macro_vix_term_ratio",
]

FEATURE_COLS: List[str] = STOCK_FEATURE_COLS + CROSS_ASSET_FEATURE_COLS + MACRO_FEATURE_COLS
assert len(FEATURE_COLS) == 24, f"Expected 24 causal features, got {len(FEATURE_COLS)}"

ORDERFLOW_FEATURE_COLS: List[str] = [
    "of_clv_delta_z_20d",
    "of_cvd_drift_z_5d",
    "of_absorption_10d",
    "of_vol_imbalance_5d",
]
AUGMENTED_FEATURE_COLS: List[str] = FEATURE_COLS + ORDERFLOW_FEATURE_COLS
assert len(AUGMENTED_FEATURE_COLS) == 28, f"Expected 28 augmented features, got {len(AUGMENTED_FEATURE_COLS)}"

MACRO_HELPER_SYMBOLS = frozenset({"SPY", "QQQ", "^VIX", "^VIX3M"})


def _compute_causal_rsi(close: pd.Series, window: int = 14) -> pd.Series:
    """Strictly causal rolling RSI with flat-price = 50.0 guard."""
    delta = close.diff()
    gain = delta.clip(lower=0.0).rolling(window, min_periods=window).mean()
    loss = (-delta.clip(upper=0.0)).rolling(window, min_periods=window).mean()
    rsi = pd.Series(np.nan, index=close.index, dtype=float)
    both_zero = (gain == 0.0) & (loss == 0.0)
    only_loss_zero = (loss == 0.0) & (gain > 0.0)
    only_gain_zero = (gain == 0.0) & (loss > 0.0)
    normal = (gain > 0.0) & (loss > 0.0)

    rsi = rsi.mask(both_zero, 50.0)
    rsi = rsi.mask(only_loss_zero, 100.0)
    rsi = rsi.mask(only_gain_zero, 0.0)
    rsi = rsi.mask(normal, 100.0 - 100.0 / (1.0 + gain / loss.replace(0.0, np.nan)))
    return rsi


def compute_single_symbol_features(df_sym: pd.DataFrame) -> pd.DataFrame:
    """Compute 18 strictly causal stock/asset technical features on a single symbol sorted by date."""
    out = df_sym.sort_values("date", kind="mergesort").reset_index(drop=True).copy()
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    vol = out["volume"].astype(float).clip(lower=0.0)
    n = len(out)

    out["ret_1d"] = close.pct_change(1)
    out["ret_3d"] = close.pct_change(3)
    out["ret_5d"] = close.pct_change(5)
    out["ret_10d"] = close.pct_change(10)
    out["ret_20d"] = close.pct_change(20)
    out["ret_60d"] = close.pct_change(60)

    ma20 = close.rolling(20, min_periods=10).mean()
    ma60 = close.rolling(60, min_periods=20).mean()
    out["dist_ma20_pct"] = (close - ma20) / ma20.replace(0.0, np.nan)
    out["dist_ma60_pct"] = (close - ma60) / ma60.replace(0.0, np.nan)

    rsi14 = _compute_causal_rsi(close, 14)
    out["rsi_14_norm"] = (rsi14 - 50.0) / 50.0

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    dif = ema12 - ema26
    dea = dif.ewm(span=9, adjust=False).mean()
    hist = (dif - dea) * 2.0
    out["macd_hist_pct"] = hist / close.replace(0.0, np.nan)

    if n >= 20:
        bb = ta.volatility.BollingerBands(close=close, window=20, window_dev=2)
        bb_high = bb.bollinger_hband()
        bb_low = bb.bollinger_lband()
        span = (bb_high - bb_low).replace(0.0, np.nan)
        out["bb_width_pct"] = bb.bollinger_wband() / 100.0
        out["bb_pos"] = ((close - bb_low) / span).clip(0.0, 1.0)
    else:
        out["bb_width_pct"] = 0.0
        out["bb_pos"] = 0.5

    if n >= 28:
        adx_s = ta.trend.ADXIndicator(high=high, low=low, close=close, window=14).adx()
        out["adx_14_norm"] = (adx_s / 100.0).clip(0.0, 1.0)
    else:
        out["adx_14_norm"] = 0.2

    if n >= 16:
        stoch_s = ta.momentum.StochasticOscillator(
            high=high, low=low, close=close, window=14, smooth_window=3
        ).stoch()
        out["stoch_k_norm"] = ((stoch_s - 50.0) / 50.0).clip(-1.0, 1.0)
    else:
        out["stoch_k_norm"] = 0.0

    prev_c = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    atr14 = tr.rolling(14, min_periods=5).mean()
    out["atr_pct_14"] = (atr14 / close.replace(0.0, np.nan)).clip(0.002, 0.25)

    vol_5 = vol.rolling(5, min_periods=2).mean()
    vol_20 = vol.rolling(20, min_periods=5).mean()
    out["vol_ratio_5_20"] = np.where(vol_20 > 0, (vol_5 / vol_20.replace(0.0, np.nan)).clip(0.1, 6.0), 1.0)

    if n >= 21 and float(vol.sum()) > 0:
        obv = ta.volume.OnBalanceVolumeIndicator(close=close, volume=vol).on_balance_volume()
        vol_sum20 = vol.rolling(20, min_periods=5).sum().replace(0.0, np.nan)
        out["obv_slope_20d"] = ((obv - obv.shift(20)) / vol_sum20).clip(-1.0, 1.0)
    else:
        out["obv_slope_20d"] = 0.0

    h60 = high.rolling(60, min_periods=10).max()
    l60 = low.rolling(60, min_periods=10).min()
    out["range_pos_60d"] = ((close - l60) / (h60 - l60).replace(0.0, np.nan)).clip(0.0, 1.0)

    # Strictly causal OHLCV BAR_PROXY orderflow features (`<= t` only, zero future leakage)
    hl_span = (high - low).replace(0.0, np.nan)
    open_s = out["open"].astype(float)
    clv = (((close - low) - (high - close)) / hl_span).clip(-1.0, 1.0)
    clv_fallback = pd.Series(
        np.where(close > open_s, 0.5, np.where(close < open_s, -0.5, 0.0)),
        index=out.index,
        dtype=float,
    )
    clv = clv.fillna(clv_fallback)
    net_delta = vol * clv
    buy_vol = vol * (1.0 + clv) * 0.5

    nd_mu20 = net_delta.rolling(20, min_periods=8).mean()
    nd_sd20 = net_delta.rolling(20, min_periods=8).std(ddof=0).replace(0.0, np.nan)
    out["of_clv_delta_z_20d"] = ((net_delta - nd_mu20) / nd_sd20).clip(-4.0, 4.0).fillna(0.0)

    cvd_drift5 = net_delta.rolling(5, min_periods=2).sum()
    dr_mu60 = cvd_drift5.rolling(60, min_periods=12).mean()
    dr_sd60 = cvd_drift5.rolling(60, min_periods=12).std(ddof=0).replace(0.0, np.nan)
    drift_z5 = ((cvd_drift5 - dr_mu60) / dr_sd60).clip(-4.0, 4.0).fillna(0.0)
    out["of_cvd_drift_z_5d"] = drift_z5

    # Absorption: positive when price declined over 10D while 5D delta drift surged (bullish absorption),
    # negative when price rallied over 10D while 5D delta drift turned negative (bearish distribution).
    ret10_sign = np.sign(out["ret_10d"].fillna(0.0))
    out["of_absorption_10d"] = (-ret10_sign * (drift_z5 / 4.0)).clip(-1.0, 1.0)

    vol_sum5 = vol.rolling(5, min_periods=2).sum().replace(0.0, np.nan)
    buy_sum5 = buy_vol.rolling(5, min_periods=2).sum()
    out["of_vol_imbalance_5d"] = (((buy_sum5 / vol_sum5) - 0.5) * 2.0).clip(-1.0, 1.0).fillna(0.0)

    return out


def _build_macro_frame(panel_df: pd.DataFrame, macro_bars: Optional[Dict[str, pd.DataFrame]] = None) -> pd.DataFrame:
    """Build strictly causal macro daily lookup table (`date_dt` sorted) from benchmark & VIX bars."""
    sources: Dict[str, pd.DataFrame] = {}
    if macro_bars:
        sources.update(macro_bars)
    for sym in ("SPY", "QQQ", "^VIX", "^VIX3M"):
        if sym not in sources and not panel_df.empty:
            sub = panel_df[panel_df["symbol"] == sym]
            if not sub.empty:
                sources[sym] = sub

    all_dates = sorted(set(panel_df["date"].astype(str).unique()))
    for df_m in sources.values():
        if df_m is not None and not df_m.empty and "date" in df_m.columns:
            all_dates = sorted(set(all_dates) | set(df_m["date"].astype(str).str[:10].unique()))

    if not all_dates:
        return pd.DataFrame(
            columns=[
                "date_dt",
                "bench_ret_5d",
                "macro_bench_ret_20d",
                "macro_bench_above_ma50",
                "macro_vix_level_norm",
                "macro_vix_term_ratio",
            ]
        )

    base = pd.DataFrame({"date": all_dates})
    base["date_dt"] = pd.to_datetime(base["date"], errors="coerce")
    base = base.dropna(subset=["date_dt"]).sort_values("date_dt").reset_index(drop=True)

    bench_df = sources.get("SPY") if sources.get("SPY") is not None else sources.get("QQQ")
    if bench_df is not None and not bench_df.empty:
        b = bench_df.copy()
        b["date_dt"] = pd.to_datetime(b["date"].astype(str).str[:10], errors="coerce")
        b = b.dropna(subset=["date_dt"]).sort_values("date_dt").drop_duplicates("date_dt", keep="last")
        bc = b["close"].astype(float)
        b["bench_ret_5d"] = bc.pct_change(5)
        b["macro_bench_ret_20d"] = bc.pct_change(20)
        ma50 = bc.rolling(50, min_periods=15).mean()
        b["macro_bench_above_ma50"] = np.where(bc >= ma50, 1.0, -1.0)
        b.loc[ma50.isna(), "macro_bench_above_ma50"] = 0.0
        base = pd.merge_asof(
            base,
            b[["date_dt", "bench_ret_5d", "macro_bench_ret_20d", "macro_bench_above_ma50"]],
            on="date_dt",
            direction="backward",
        )
    else:
        base["bench_ret_5d"] = 0.0
        base["macro_bench_ret_20d"] = 0.0
        base["macro_bench_above_ma50"] = 0.0

    vix_df = sources.get("^VIX")
    vix3m_df = sources.get("^VIX3M")
    if vix_df is not None and not vix_df.empty:
        v = vix_df.copy()
        v["date_dt"] = pd.to_datetime(v["date"].astype(str).str[:10], errors="coerce")
        v = v.dropna(subset=["date_dt"]).sort_values("date_dt").drop_duplicates("date_dt", keep="last")
        v["vix_close"] = v["close"].astype(float)
        base = pd.merge_asof(base, v[["date_dt", "vix_close"]], on="date_dt", direction="backward")
        base["macro_vix_level_norm"] = np.where(
            base["vix_close"].notna() & (base["vix_close"] > 0),
            ((base["vix_close"] - 20.0) / 20.0).clip(-0.8, 3.0),
            0.0,
        )
    else:
        base["vix_close"] = np.nan
        base["macro_vix_level_norm"] = 0.0

    if vix3m_df is not None and not vix3m_df.empty and "vix_close" in base.columns:
        v3 = vix3m_df.copy()
        v3["date_dt"] = pd.to_datetime(v3["date"].astype(str).str[:10], errors="coerce")
        v3 = v3.dropna(subset=["date_dt"]).sort_values("date_dt").drop_duplicates("date_dt", keep="last")
        v3["vix3m_close"] = v3["close"].astype(float)
        base = pd.merge_asof(base, v3[["date_dt", "vix3m_close"]], on="date_dt", direction="backward")
        valid_ratio = (
            base["vix_close"].notna()
            & base["vix3m_close"].notna()
            & (base["vix_close"] > 0)
            & (base["vix3m_close"] > 0)
        )
        base["macro_vix_term_ratio"] = np.where(
            valid_ratio,
            ((base["vix_close"] / base["vix3m_close"].replace(0.0, np.nan)) - 1.0).clip(-0.5, 1.0),
            0.0,
        )
    else:
        base["macro_vix_term_ratio"] = 0.0

    for col in ("bench_ret_5d", "macro_bench_ret_20d", "macro_bench_above_ma50", "macro_vix_level_norm", "macro_vix_term_ratio"):
        base[col] = pd.to_numeric(base[col], errors="coerce").replace([np.inf, -np.inf], np.nan).fillna(0.0)

    return base[["date_dt", "bench_ret_5d", "macro_bench_ret_20d", "macro_bench_above_ma50", "macro_vix_level_norm", "macro_vix_term_ratio"]]


def build_causal_feature_panel(
    panel_df: pd.DataFrame,
    *,
    macro_bars: Optional[Dict[str, pd.DataFrame]] = None,
    exclude_macro_helpers: bool = True,
    include_orderflow: bool = False,
) -> pd.DataFrame:
    """Construct the causal long panel (24 baseline features by default; 28 when `include_orderflow=True`)."""
    active_cols = AUGMENTED_FEATURE_COLS if include_orderflow else FEATURE_COLS
    if panel_df is None or panel_df.empty:
        return pd.DataFrame(
            columns=["date", "symbol", "market", "sector", "open", "high", "low", "close", "volume", *active_cols]
        )

    macro_tbl = _build_macro_frame(panel_df, macro_bars=macro_bars)
    parts: List[pd.DataFrame] = []

    for sym, grp in panel_df.groupby("symbol", sort=True):
        if exclude_macro_helpers and str(sym).upper() in {"^VIX", "^VIX3M"}:
            continue
        if len(grp) < 25:
            continue

        feat_df = compute_single_symbol_features(grp)
        feat_df["date_dt"] = pd.to_datetime(feat_df["date"].astype(str).str[:10], errors="coerce")
        feat_df = feat_df.dropna(subset=["date_dt"]).sort_values("date_dt").reset_index(drop=True)

        if not macro_tbl.empty:
            sym_up = str(sym).upper()
            is_asian_session = sym_up.endswith((".SH", ".SZ", ".BJ", ".SS", ".HK"))
            feat_df = pd.merge_asof(
                feat_df,
                macro_tbl,
                on="date_dt",
                direction="backward",
                allow_exact_matches=not is_asian_session,
            )
        else:
            feat_df["bench_ret_5d"] = 0.0
            feat_df["macro_bench_ret_20d"] = 0.0
            feat_df["macro_bench_above_ma50"] = 0.0
            feat_df["macro_vix_level_norm"] = 0.0
            feat_df["macro_vix_term_ratio"] = 0.0

        feat_df["rel_alpha_5d"] = feat_df["ret_5d"] - feat_df["bench_ret_5d"].fillna(0.0)
        feat_df["rel_alpha_20d"] = feat_df["ret_20d"] - feat_df["macro_bench_ret_20d"].fillna(0.0)

        # Drop only initial per-symbol warm-up rows (< 20 bars) so features are genuine, never future-imputed
        feat_df = feat_df.iloc[20:].reset_index(drop=True)
        if feat_df.empty:
            continue

        for col in active_cols:
            feat_df[col] = (
                pd.to_numeric(feat_df[col], errors="coerce")
                .replace([np.inf, -np.inf], np.nan)
                .fillna(0.0)
                .astype(np.float32)
            )
        parts.append(
            feat_df[["date", "symbol", "market", "sector", "open", "high", "low", "close", "volume", *active_cols]]
        )

    if not parts:
        return pd.DataFrame(
            columns=["date", "symbol", "market", "sector", "open", "high", "low", "close", "volume", *active_cols]
        )

    combined = pd.concat(parts, ignore_index=True)
    return combined.sort_values(["date", "symbol"], kind="mergesort").reset_index(drop=True)
