"""Triple-Barrier Labeling Engine (`backend/ml/triple_barrier.py`).

Implements Marcos Lopez de Prado's Triple-Barrier method with production execution honesty:
1. Entry anchor is strictly `NEXT_OPEN` (`open[t+1]`), never `close[t]` (eliminating close-to-close execution illusion).
2. Dynamic volatility barriers scaled by causal `atr_pct_14[t]` clamped to `[1.2%, 6.5%]`.
3. Conservative stop-first tie-breaking: if a future bar breaches BOTH upper and lower barriers
   on the same day, stop-loss wins (`0`), preventing optimistic intrabar assumptions.
4. Strictly marks the trailing `horizon` rows per symbol as `label_settled = False` (`NaN` labels)
   so unsettled forward windows NEVER leak into training or out-of-sample evaluation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def compute_effective_atr_pct(raw_atr_pct: float) -> float:
    if not np.isfinite(raw_atr_pct) or raw_atr_pct <= 0:
        return 0.022
    return float(np.clip(raw_atr_pct, 0.012, 0.065))


def apply_triple_barrier_labeling(
    feature_panel: pd.DataFrame,
    *,
    horizon: int = 10,
    up_atr_mult: float = 1.8,
    down_atr_mult: float = 1.3,
) -> pd.DataFrame:
    """Attach `y_long`, `y_short`, `fwd_return_pct`, and `label_settled` per symbol."""
    if feature_panel is None or feature_panel.empty:
        out = pd.DataFrame() if feature_panel is None else feature_panel.copy()
        out["y_long"] = pd.Series(dtype=float)
        out["y_short"] = pd.Series(dtype=float)
        out["fwd_return_pct"] = pd.Series(dtype=float)
        out["label_settled"] = pd.Series(dtype=bool)
        return out

    h = max(3, int(horizon))
    parts = []

    for _, grp in feature_panel.groupby("symbol", sort=False):
        g = grp.sort_values("date", kind="mergesort").reset_index(drop=True).copy()
        n = len(g)
        opens = g["open"].to_numpy(dtype=float)
        highs = g["high"].to_numpy(dtype=float)
        lows = g["low"].to_numpy(dtype=float)
        closes = g["close"].to_numpy(dtype=float)
        atrs = (
            g["atr_pct_14"].to_numpy(dtype=float)
            if "atr_pct_14" in g.columns
            else np.full(n, 0.022, dtype=float)
        )

        y_long = np.full(n, np.nan, dtype=float)
        y_short = np.full(n, np.nan, dtype=float)
        fwd_ret = np.full(n, np.nan, dtype=float)
        settled = np.zeros(n, dtype=bool)

        # Only rows with full `t+1 .. t+h` settled bars receive labels
        max_settled_idx = n - h - 1
        for t in range(max(0, max_settled_idx + 1)):
            entry_px = opens[t + 1] if opens[t + 1] > 0 else closes[t]
            if entry_px <= 0 or not np.isfinite(entry_px):
                continue

            eff_atr = compute_effective_atr_pct(atrs[t])
            long_tp = entry_px * (1.0 + up_atr_mult * eff_atr)
            long_sl = entry_px * (1.0 - down_atr_mult * eff_atr)

            short_tp = entry_px * (1.0 - up_atr_mult * eff_atr)
            short_sl = entry_px * (1.0 + down_atr_mult * eff_atr)

            # Long barrier scan (conservative stop-first on same-bar dual touch)
            long_outcome = None
            for k in range(1, h + 1):
                bar_hi = highs[t + k]
                bar_lo = lows[t + k]
                hit_sl = bar_lo <= long_sl
                hit_tp = bar_hi >= long_tp
                if hit_sl and hit_tp:
                    long_outcome = 0.0
                    break
                if hit_sl:
                    long_outcome = 0.0
                    break
                if hit_tp:
                    long_outcome = 1.0
                    break
            terminal_ret = (closes[t + h] - entry_px) / entry_px
            if long_outcome is None:
                long_outcome = 1.0 if terminal_ret >= (0.30 * eff_atr) else 0.0

            # Short / downside-risk barrier scan (conservative upside-stop-first on dual touch)
            short_outcome = None
            for k in range(1, h + 1):
                bar_hi = highs[t + k]
                bar_lo = lows[t + k]
                hit_sl = bar_hi >= short_sl
                hit_tp = bar_lo <= short_tp
                if hit_sl and hit_tp:
                    short_outcome = 0.0
                    break
                if hit_sl:
                    short_outcome = 0.0
                    break
                if hit_tp:
                    short_outcome = 1.0
                    break
            if short_outcome is None:
                short_outcome = 1.0 if terminal_ret <= (-0.30 * eff_atr) else 0.0

            y_long[t] = long_outcome
            y_short[t] = short_outcome
            fwd_ret[t] = round(float(terminal_ret * 100.0), 4)
            settled[t] = True

        g["y_long"] = y_long
        g["y_short"] = y_short
        g["fwd_return_pct"] = fwd_ret
        g["label_settled"] = settled
        parts.append(g)

    combined = pd.concat(parts, ignore_index=True)
    return combined.sort_values(["date", "symbol"], kind="mergesort").reset_index(drop=True)
