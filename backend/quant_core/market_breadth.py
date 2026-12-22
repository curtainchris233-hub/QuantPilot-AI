"""Closed-session market internals and distribution diagnostics. Percentiles use 0–100."""

import numpy as np
import pandas as pd

from ._analytics import nullable, number, prices, vector
from .indicators import sma

HIGH_LOW_WINDOW = 252


def compute_market_internals(panel, lookback=HIGH_LOW_WINDOW) -> dict:
    """Latest session in the union of indices. Each denominator requires its own
    complete window. Accept long OHLCV, symbol -> OHLCV frames or wide closes.
    Undated arrays end at the same observation.
    """
    if lookback < 2:
        raise ValueError("Lookback must be at least two")
    frames = {}
    if isinstance(panel, pd.DataFrame) and {"symbol", "close"}.issubset(panel):
        items = panel.groupby("symbol", sort=False)
    else:
        items = panel.items()
    for symbol, values in items:
        frame = pd.DataFrame(values)
        if len(frame.columns) == 1:
            frame.columns = ["close"]
        if "date" in frame:
            frame = frame.set_index("date")
        elif "session_date" in frame:
            frame = frame.set_index("session_date")
        elif isinstance(frame.index, pd.RangeIndex):
            frame.index = pd.RangeIndex(-len(frame), 0)
        if not frame.empty:
            frames[symbol] = frame.sort_index()
    result = dict(
        status="insufficient_data",
        active=0,
        advances=None,
        declines=None,
        unchanged=None,
        advance_decline_ratio=None,
        lookback=int(lookback),
        high_low_eligible=0,
        new_highs=None,
        new_lows=None,
        new_high_low_ratio=None,
        pct_above_sma20=None,
        pct_above_sma50=None,
        pct_above_sma200=None,
        sma_eligible={},
    )
    if not frames:
        return result
    latest = max(frame.index[-1] for frame in frames.values())
    moves, highs, lows = [], [], []
    above = {length: [] for length in (20, 50, 200)}
    for frame in frames.values():
        if frame.index[-1] != latest:
            continue
        c = prices(frame["close"])
        if len(c) >= 2 and np.isfinite(c[-2:]).all():
            moves.append(c[-1] - c[-2])
        for length, flags in above.items():
            if len(c) >= length:
                average = sma(pd.Series(c[-length:]), length).iat[-1]
                if np.isfinite(average):
                    flags.append(c[-1] > average)
        if len(c) >= lookback:
            high = prices(frame.get("high", frame["close"]))[-lookback:]
            low = prices(frame.get("low", frame["close"]))[-lookback:]
            if np.isfinite(high).all() and np.isfinite(low).all():
                highs.append(high[-1] > high[:-1].max())
                lows.append(low[-1] < low[:-1].min())
    if moves:
        up, down = int(np.sum(np.array(moves) > 0)), int(np.sum(np.array(moves) < 0))
        result.update(
            status="ok",
            active=len(moves),
            advances=up,
            declines=down,
            unchanged=len(moves) - up - down,
            advance_decline_ratio=up / down if down else None,
        )
    if highs:
        h, low = int(sum(highs)), int(sum(lows))
        result.update(
            new_highs=h, new_lows=low, high_low_eligible=len(highs), new_high_low_ratio=h / low if low else None
        )
    for length, flags in above.items():
        result["sma_eligible"][str(length)] = len(flags)
        if flags:
            result[f"pct_above_sma{length}"] = float(np.mean(flags) * 100)
    return result


def compute_volatility_cone(closes, windows=(20, 60, 120, 252), trading_days=252) -> dict:
    """Annualized sample SD of log returns. Rank the latest window against prior windows,
    assigning half weight to ties. Never substitute the last known value for a gap.
    """
    log_returns = pd.Series(np.diff(np.log(prices(closes))))
    rows = []
    for window in windows:
        if window < 2 or trading_days < 1:
            raise ValueError("Invalid volatility horizon")
        vol = log_returns.rolling(window).std(ddof=1).to_numpy() * np.sqrt(trading_days)
        valid = vol[np.isfinite(vol)]
        current = number(vol[-1]) if len(vol) else None
        fields = ("min", "p25", "p50", "p75", "max")
        row = dict.fromkeys(fields)
        row.update(
            window=int(window), count=len(valid), current=current, current_percentile=None, status="insufficient_data"
        )
        if valid.size:
            row.update(zip(fields, nullable(np.percentile(valid, [0, 25, 50, 75, 100]))))
        if current is not None and len(valid) > 1:
            past = valid[:-1]
            rank = (np.sum(past < current) + 0.5 * np.sum(past == current)) / len(past)
            row.update(current_percentile=float(rank * 100), status="ok")
        rows.append(row)
    return dict(
        status="ok" if any(r["status"] == "ok" for r in rows) else "insufficient_data",
        trading_days=int(trading_days),
        windows=rows,
    )


def compute_cross_sectional_dispersion(returns_df, window=60) -> dict:
    """Rows are dates. Require two symbols per row and a full trailing window for rank."""
    if window < 2:
        raise ValueError("Dispersion window must be at least two")
    data = pd.DataFrame(returns_df, dtype=float).replace([np.inf, -np.inf], np.nan)
    count = data.count(axis=1)
    sd = data.std(axis=1, ddof=1)
    iqr = pd.Series(np.nan, index=data.index)
    if data.shape[1] >= 2:
        iqr = (data.quantile(0.75, axis=1) - data.quantile(0.25, axis=1)).where(count >= 2)
    rank = sd.rolling(window).rank(method="average")
    return dict(
        status="ok" if sd.notna().any() else "insufficient_data",
        window=int(window),
        dates=[str(d) for d in data.index],
        active=count.tolist(),
        std=nullable(sd),
        iqr=nullable(iqr),
        rolling_percentile=nullable(100 * (rank - 1) / (window - 1)),
    )


def compute_return_persistence(returns, max_lag=5) -> dict:
    """ACF and Lo–MacKinlay overlapping variance ratios with heteroskedasticity-robust Z.
    Require contiguous data, at least 30 returns and five observations per horizon.
    """
    x = vector(returns)
    n = len(x)
    if max_lag < 1:
        raise ValueError("Expected at least one lag")
    result = dict(
        status="insufficient_data",
        count=n,
        min_count=max(30, 5 * (max_lag + 1)),
        autocorrelations=[None] * max_lag,
        variance_ratios=[],
    )
    if n < result["min_count"] or not np.isfinite(x).all():
        return result
    if np.ptp(x) == 0:
        result["status"] = "constant_series"
        return result
    z = x - x.mean()
    squared = z * z
    ss = squared.sum()
    if not np.isfinite(ss) or ss <= 0:
        return result
    prefix = np.r_[0.0, np.cumsum(z)]
    delta = []
    for lag in range(1, max_lag + 1):
        result["autocorrelations"][lag - 1] = number(z[:-lag] @ z[lag:] / ss)
        delta.append((squared[lag:] / ss) @ (squared[:-lag] / ss))
        q = lag + 1
        overlap = prefix[q:] - prefix[:-q]
        variance_q = overlap @ overlap / (q * (n - q + 1) * (1 - q / n))
        ratio = variance_q / (ss / (n - 1))
        theta = (2 * (1 - np.arange(1, q) / q)) ** 2 @ delta
        result["variance_ratios"].append(
            dict(horizon=q, ratio=number(ratio), z_stat=number((ratio - 1) / np.sqrt(theta)) if theta > 0 else None)
        )
    result["status"] = "ok"
    return result


def compute_calendar_seasonality(dates, returns) -> dict:
    """Group daily simple returns by calendar month and weekday (Monday=0)."""
    index = pd.DatetimeIndex(pd.to_datetime(list(dates), errors="coerce", utc=True))
    x = vector(returns)
    if len(index) != len(x):
        raise ValueError("Dates and returns must align")

    def groups(labels, keys):
        rows = []
        for key in keys:
            values = x[(labels == key) & np.isfinite(x)]
            n = len(values)
            rows.append(
                dict(
                    period=key,
                    count=n,
                    low_sample=n < 10,
                    mean=number(values.mean()) if n else None,
                    median=number(np.median(values)) if n else None,
                    win_rate=float(np.mean(values > 0)) if n >= 10 else None,
                )
            )
        return rows

    months = groups(index.month, range(1, 13))
    return dict(
        status="ok" if any(m["count"] for m in months) else "insufficient_data",
        months=months,
        weekdays=groups(index.day_of_week, range(7)),
    )


def compute_overnight_vs_intraday(opens, closes) -> dict:
    """Paired close-to-close intervals only. Missing legs are excluded from both totals."""
    o, c = np.log(prices(opens)), np.log(prices(closes))
    if len(o) != len(c):
        raise ValueError("Open and close must align")
    overnight, intraday = o[1:] - c[:-1], c[1:] - o[1:]
    valid = np.isfinite(overnight) & np.isfinite(intraday)
    count = int(valid.sum())
    return dict(
        status=("ok" if valid.all() else "partial") if count else "insufficient_data",
        count=count,
        excluded=len(valid) - count,
        overnight=nullable(np.where(valid, overnight, np.nan)),
        intraday=nullable(np.where(valid, intraday, np.nan)),
        cumulative_overnight=number(overnight[valid].sum()) if count else None,
        cumulative_intraday=number(intraday[valid].sum()) if count else None,
    )
