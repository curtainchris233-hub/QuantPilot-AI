"""GTJA (2017), table 6. Daily time-series subset, computed on closed bars only.

All windows are complete trailing windows. STD uses the sample convention.
There are no cross-sectional ranks, thus a single-symbol query has the same
meaning as that symbol's slice of a panel.
"""

import math

import numpy as np
import polars as pl

from research.ollama_guard import _FRED_SOURCE_TOKENS


def _finite(x: pl.Expr) -> pl.Expr:
    return pl.when(x.is_finite()).then(x)


def _ratio(x: pl.Expr, y: pl.Expr) -> pl.Expr:
    return x / pl.when(y != 0).then(y)


def _definitions():
    o, h, l, c, v, w = map(pl.col, ("open", "high", "low", "close", "volume", "vwap"))
    prev = c.shift(1)
    up = c > prev
    direction = (c - prev).sign()
    location = _ratio((c - l) - (h - c), h - l)
    move = (
        pl.when(direction.is_null() | (up & l.is_null()) | ((direction < 0) & h.is_null())).then(None)
        .when(direction == 0).then(0.0)
        .when(up).then(c - pl.min_horizontal(l, prev))
        .otherwise(c - pl.max_horizontal(h, prev))
    )
    ma2, ma8, ma12 = (c.rolling_mean(n) for n in (2, 8, 12))
    sd8 = c.rolling_std(8)
    vol20 = v.rolling_mean(20)
    relative = _ratio(v, vol20)
    band = (
        pl.when(relative.is_null() | sd8.is_null()).then(None)
        .when(ma2 > ma8 + sd8).then(-1)
        .when(ma2 < ma8 - sd8).then(1)
        .when(relative >= 1).then(1).otherwise(-1)
    )
    lag5, lag6, lag20 = (c.shift(n) for n in (5, 6, 20))
    r6 = _ratio(c - lag6, lag6)
    delta5 = c - lag5
    asymmetric = pl.when(delta5 == 0).then(0.0).otherwise(
        _ratio(delta5, pl.when(c < lag5).then(lag5).otherwise(c))
    )
    buy_vol = (up.cast(pl.Float64) * v).rolling_sum(26)
    sell_vol = ((~up).cast(pl.Float64) * v).rolling_sum(26)
    span = pl.max_horizontal(h.diff().abs(), l.diff().abs())
    step = (h + l).diff()
    down = ((step < 0).cast(pl.Float64) * span).rolling_sum(12)
    both = ((step != 0).cast(pl.Float64) * span).rolling_sum(12)
    # A constant input has undefined correlation, even if roundoff in a
    # covariance kernel would produce a finite value.
    corr = pl.when(
        (vol20.rolling_max(5) > vol20.rolling_min(5)) & (l.rolling_max(5) > l.rolling_min(5))
    ).then(pl.rolling_corr(vol20, l, window_size=5))
    # Number, minimum observations, definition, expression.
    return (
        (2, 2, "收盘在日内区间相对位置的反向变化", -location.diff()),
        (3, 7, "近六日收盘相对前收及日内边界的方向位移之和", move.rolling_sum(6)),
        (4, 20, "两日均价相对八日波动带的位置与二十日相对量", band),
        (11, 6, "六日收盘区间位置加权成交量之和", (location * v).rolling_sum(6)),
        (13, 1, "最高最低价几何均值减成交量加权均价", (h * l).sqrt() - w),
        (14, 6, "五日收盘价差", delta5),
        (15, 2, "开盘相对前收的跳空幅度", _ratio(o, prev) - 1),
        (18, 6, "收盘价与五日前收盘价之比", _ratio(c, lag5)),
        (19, 6, "五日价差除以两端较高收盘价", asymmetric),
        (20, 7, "六日收盘涨跌幅（百分数）", 100 * r6),
        (29, 7, "六日涨跌幅乘当日成交量", r6 * v),
        (31, 12, "十二日均价乖离率（百分数）", 100 * _ratio(c - ma12, ma12)),
        (34, 12, "十二日均价与收盘价之比", _ratio(ma12, c)),
        (40, 27, "二十六日上涨量与非上涨量之比（百分数）", 100 * _ratio(buy_vol, sell_vol)),
        (43, 7, "六日带涨跌方向成交量之和", (direction * v).rolling_sum(6)),
        (46, 24, "三、六、十二、二十四日均价的均值与收盘价之比",
         _ratio(c.rolling_mean(3) + c.rolling_mean(6) + ma12 + c.rolling_mean(24), 4 * c)),
        (49, 13, "十二日高低价区间向下移动幅度占比", _ratio(down, both)),
        (53, 13, "十二日上涨天数占比（百分数）", up.cast(pl.Float64).rolling_sum(12) / 12 * 100),
        (80, 6, "五日成交量变化率（百分数）", 100 * _ratio(v - v.shift(5), v.shift(5))),
        (88, 21, "二十日收盘涨跌幅（百分数）", 100 * _ratio(c - lag20, lag20)),
        (145, 26, "九日与二十六日均量差占十二日均量的百分比",
         100 * _ratio(v.rolling_mean(9) - v.rolling_mean(26), v.rolling_mean(12))),
        (168, 20, "二十日相对成交量的负值", -relative),
        (189, 11, "收盘偏离六日均价的绝对值的六日均值", (c - c.rolling_mean(6)).abs().rolling_mean(6)),
        (191, 24, "二十日均量与最低价的五日相关系数加日内中点与收盘价之差", corr + (h + l) / 2 - c),
    )


_FACTORS = _definitions()
ALPHA_SPECS = tuple(
    {"id": f"alpha_{number:03d}", "min_bars": window, "name_zh": name}
    for number, window, name, _ in _FACTORS
)
ALPHA_IDS = tuple(spec["id"] for spec in ALPHA_SPECS)


def compute_alpha_factors(bars: pl.DataFrame) -> pl.DataFrame:
    """Return keys and 24 Float64 columns, sorted by symbol and session."""
    keys = ["symbol", "trade_date"]
    fields = ["open", "high", "low", "close", "volume"]
    if "vwap" in bars.columns:
        fields.append("vwap")
    if not set(keys + fields).issubset(bars.columns):
        raise ValueError("请提供标的、交易日和完整的开高低收及成交量列")
    if any(bars[k].null_count() for k in keys) or bars.select(keys).is_duplicated().any():
        raise ValueError("标的和交易日不能为空或重复")
    if "ai_training_allowed" in bars.columns:
        allowed = bars["ai_training_allowed"].cast(pl.String).str.to_lowercase().is_in(["1", "true"])
        if not allowed.fill_null(False).all():
            raise ValueError("FRED_BLOCKED_COMPLIANCE")
    for field in ("source", "source_id", "provider", "provider_id", "series_id", "series_source", "origin",
                  "copyright_class", "research_scope"):
        if field in bars.columns:
            tags = bars[field].cast(pl.String).str.to_lowercase()
            if tags.str.contains_any([*_FRED_SOURCE_TOKENS, "third_party_restricted", "local_non_training_only"]).any():
                raise ValueError("FRED_BLOCKED_COMPLIANCE")
    for flag in ("closed", "is_closed"):
        if flag in bars.columns:
            bars = bars.filter(pl.col(flag).cast(pl.String).str.to_lowercase().is_in(["1", "true"]))
    frame = bars.sort(keys).rechunk().with_columns(
        _finite(pl.col(col).cast(pl.Float64, strict=False)).alias(col) for col in fields
    )
    typical = (pl.col("high") + pl.col("low") + pl.col("close")) / 3
    frame = frame.with_columns(
        (pl.coalesce("vwap", typical) if "vwap" in fields else typical).alias("vwap")
    )
    return frame.select(*keys, *(
        _finite(expr.cast(pl.Float64).over("symbol")).alias(key)
        for key, (_, _, _, expr) in zip(ALPHA_IDS, _FACTORS, strict=True)
    ))


def benjamini_hochberg_fdr(p_values, alpha: float = 0.05) -> tuple[list[float], list[bool]]:
    """Full precision BH adjusted p-values and null-hypothesis rejection mask in input order."""
    from scipy.stats import false_discovery_control

    p = np.asarray(p_values, dtype=float)
    if not 0 < alpha < 1 or p.ndim != 1 or not np.all((p >= 0) & (p <= 1)):
        raise ValueError("请提供有效的显著性水平和介于零与一之间的概率")
    if not p.size:
        return [], []
    q = false_discovery_control(p, method="bh")
    return q.tolist(), (q <= alpha).tolist()


def compute_vif_filter(matrix_df: pl.DataFrame, threshold: float = 5.0) -> dict:
    """Iteratively remove the highest VIF on a fixed complete-case sample.

    Centering absorbs the intercept. In an exact tie drop the later column,
    preserving the first copy of a cloned factor. Never report infinite VIF.
    """
    if not math.isfinite(threshold) or threshold < 1:
        raise ValueError("方差膨胀阈值必须为不小于一的有限数")
    names = list(matrix_df.columns)
    if not names:
        return {"observations": 0, "dropped": [], "vif": {}, "status": "insufficient_data"}
    x = matrix_df.to_numpy().astype(float)
    x = x[np.isfinite(x).all(axis=1)]
    result = {"observations": len(x), "dropped": [], "vif": {}, "status": "insufficient_data"}
    if len(x) <= len(names):
        return result
    constant = np.ptp(x, axis=0) == 0
    x = x - x.mean(axis=0)
    norms = np.linalg.norm(x, axis=0)
    active = [i for i, scale in enumerate(norms) if not constant[i] and scale > 0]
    result["dropped"] = [name for i, name in enumerate(names) if i not in active]
    x[:, active] /= norms[active]
    while active:
        values = {}
        for i in active:
            other = x[:, [j for j in active if j != i]]
            residual = x[:, i] - other @ np.linalg.lstsq(other, x[:, i], rcond=None)[0]
            unexplained = float(residual @ residual)
            values[i] = math.inf if unexplained <= 1e-24 else max(1.0, 1 / unexplained)
        worst = max(active, key=lambda i: (values[i], i))
        if values[worst] <= threshold:
            result.update(vif={names[i]: values[i] for i in active}, status="ok")
            break
        active.remove(worst)
        result["dropped"].append(names[worst])
    return result


def screen_alpha_factors(panel: pl.DataFrame, opens: pl.Series) -> dict:
    """Historical association only. At t, both opens for the t-2 factor are known.

    Test zero covariance with next-open to following-open price changes using
    the lab's two-sided Newey-West test. This is not a trade simulation.
    """
    from factor_lab.polars_engine import _newey_west_hac_tstat

    if panel["symbol"].n_unique() != 1 or panel.height != len(opens):
        raise ValueError("请按同一标的的交易日对齐开盘价与因子")
    matrix = panel.select(ALPHA_IDS)
    vif = compute_vif_filter(matrix)
    prices = opens.to_numpy()
    changes = np.full(len(prices), np.nan)
    valid = (prices[1:] > 0) & (prices[:-1] > 0)
    np.divide(prices[1:], prices[:-1], out=changes[1:], where=valid)
    changes -= 1
    tests = {}
    for key in ALPHA_IDS:
        values = matrix[key].shift(2).to_numpy()
        mask = np.isfinite(values) & np.isfinite(changes)
        x, y = values[mask], changes[mask]
        p = None
        if len(x) >= 30 and np.ptp(x) > 0 and np.ptp(y) > 0:
            _, p = _newey_west_hac_tstat((x - x.mean()) * (y - y.mean()), lag=1)
        tests[key] = {"n": len(x), "p_value": p, "q_value": None, "rejected": None}
    # Reserve all 24 hypotheses in the denominator, even for untestable columns.
    q, rejected = benjamini_hochberg_fdr(
        [t["p_value"] if t["p_value"] is not None else 1.0 for t in tests.values()]
    )
    for i, test in enumerate(tests.values()):
        if test["p_value"] is not None:
            test.update(q_value=q[i], rejected=rejected[i])
    return {
        "trials": len(tests), "fdr": tests, "vif_filter": vif,
        "retained": [k for k in vif["vif"] if tests[k]["rejected"]],
    }
