"""Strict local analytics contracts. All rates are decimals except explicitly named percentiles and pct fields."""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from data_gateway.symbols import resolve_symbol_identity


class _AnalyticsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


Symbol = Annotated[str, AfterValidator(lambda s: resolve_symbol_identity(s)["canonical"])]
Return = Annotated[float, Field(ge=-1)]
ReturnSeries = Annotated[list[Return], Field(max_length=20000)]
Series = list[float | None]
Availability = Literal["ok", "insufficient_data"]


class V2RiskRequest(_AnalyticsModel):
    """Choose local daily closes or aligned daily simple returns. A benchmark is optional."""

    symbol: Symbol | None = None
    benchmark: Symbol | None = None
    returns: ReturnSeries | None = None
    benchmark_returns: ReturnSeries | None = None
    confidence: float = Field(default=0.95, gt=0.5, lt=1)
    window: int = Field(default=60, ge=2, le=504)
    replay_cutoff_utc: str | None = None

    @model_validator(mode="after")
    def check_sources(self) -> Self:
        if (self.symbol is None) == (self.returns is None):
            raise ValueError("请在本地证券和自带收益序列中选择一种来源")
        if self.returns is not None and (self.benchmark is not None or self.replay_cutoff_utc is not None):
            raise ValueError("自带收益只能配合同期基准收益")
        if self.benchmark_returns is not None and (
            self.returns is None or len(self.returns) != len(self.benchmark_returns)
        ):
            raise ValueError("标的和基准收益必须同时提供且等长")
        return self


class V2TailRisk(_AnalyticsModel):
    """Daily loss fractions, positive for losses. ES averages exactly the worst 1-confidence mass."""

    status: Literal["ok", "insufficient_data", "constant_series", "degenerate"]
    confidence: float
    count: int
    var: float | None
    cvar: float | None
    cornish_fisher_var: float | None
    skewness: float | None
    excess_kurtosis: float | None
    jarque_bera: float | None
    jarque_bera_p_value: float | None


class V2DrawdownEpisode(_AnalyticsModel):
    peak_index: int
    trough_index: int
    recovery_index: int | None
    duration: int
    recovery_days: int | None
    depth: float


class V2Drawdown(_AnalyticsModel):
    """Signed drawdown fractions and RMS underwater depth. Durations are trading sessions."""

    status: Availability
    max_drawdown: float | None
    peak_index: int | None
    trough_index: int | None
    recovery_index: int | None
    ulcer_index: float | None
    underwater: Series
    episodes: list[V2DrawdownEpisode]


class V2RollingBeta(_AnalyticsModel):
    """Aligned to return dates. Alpha and tracking error use 252 trading days."""

    status: Literal["ok", "insufficient_data", "degenerate"]
    window: int
    beta: Series
    alpha_annualized: Series
    r_squared: Series
    correlation: Series
    tracking_error: Series
    downside_beta: Series


class V2Amihud(_AnalyticsModel):
    """Mean absolute return per unit of traded value and per million quote units."""

    status: Availability
    window: int
    count: int
    illiquidity: float | None
    per_million: float | None


class V2RiskResponse(_AnalyticsModel):
    status: Availability
    symbol: str | None
    benchmark: str | None
    dates: list[str]
    tail_risk: V2TailRisk
    drawdown: V2Drawdown
    rolling_beta: V2RollingBeta | None
    liquidity: V2Amihud | None


class V2BreadthRequest(_AnalyticsModel):
    """symbol selects daily diagnostics. symbols limits the breadth universe and
    selects the basket for diagnostics when symbol is absent. Omit both for local breadth.
    """

    symbol: Symbol | None = None
    symbols: list[Symbol] | None = Field(default=None, min_length=1, max_length=100)
    replay_cutoff_utc: str | None = None


class V2MarketInternals(_AnalyticsModel):
    """SMA coverage uses eligible symbols for each horizon. Percentages are on a 0–100 scale."""

    status: Availability
    active: int
    advances: int | None
    declines: int | None
    unchanged: int | None
    advance_decline_ratio: float | None
    lookback: int
    high_low_eligible: int
    new_highs: int | None
    new_lows: int | None
    new_high_low_ratio: float | None
    pct_above_sma20: float | None
    pct_above_sma50: float | None
    pct_above_sma200: float | None
    sma_eligible: dict[str, int]


class V2VolatilityWindow(_AnalyticsModel):
    """Annualized volatility fractions and a 0–100 percentile relative to earlier complete windows."""

    status: Availability
    window: int
    count: int
    min: float | None
    p25: float | None
    p50: float | None
    p75: float | None
    max: float | None
    current: float | None
    current_percentile: float | None


class V2VolatilityCone(_AnalyticsModel):
    status: Availability
    trading_days: int
    windows: list[V2VolatilityWindow]


class V2Dispersion(_AnalyticsModel):
    status: Availability
    dates: list[str]
    window: int
    active: list[int]
    std: Series
    iqr: Series
    rolling_percentile: Series


class V2VarianceRatio(_AnalyticsModel):
    horizon: int
    ratio: float | None
    z_stat: float | None


class V2Persistence(_AnalyticsModel):
    status: Literal["ok", "insufficient_data", "constant_series"]
    count: int
    min_count: int
    autocorrelations: Series
    variance_ratios: list[V2VarianceRatio]


class V2CalendarGroup(_AnalyticsModel):
    period: int
    count: int
    low_sample: bool
    mean: float | None
    median: float | None
    win_rate: float | None


class V2Seasonality(_AnalyticsModel):
    """January = 1, Monday = 0. Win rates are fractions and require at least ten observations."""

    status: Availability
    months: list[V2CalendarGroup]
    weekdays: list[V2CalendarGroup]


class V2OvernightIntraday(_AnalyticsModel):
    """Paired log returns. Both legs are excluded when either leg is missing."""

    status: Literal["ok", "insufficient_data", "partial"]
    count: int
    excluded: int
    overnight: Series
    intraday: Series
    cumulative_overnight: float | None
    cumulative_intraday: float | None


class V2SecurityAnalytics(_AnalyticsModel):
    status: Availability
    dates: list[str]
    volatility_cone: V2VolatilityCone
    seasonality: V2Seasonality
    persistence: V2Persistence
    overnight_vs_intraday: V2OvernightIntraday


class V2BreadthResponse(_AnalyticsModel):
    status: Availability
    unavailable_symbols: list[str]
    internals: V2MarketInternals
    dispersion: V2Dispersion
    securities: dict[str, V2SecurityAnalytics]


class V2FamaMacBethRequest(_AnalyticsModel):
    """Time by asset and time by factor matrices, aligned by row. Omit window for a descriptive full-sample fit."""

    asset_returns: list[Annotated[list[float | None], Field(max_length=500)]] = Field(max_length=10000)
    factor_returns: list[Annotated[list[float | None], Field(max_length=32)]] = Field(max_length=10000)
    window: int | None = Field(default=None, ge=2, le=10000)
    newey_west_lag: int = Field(default=0, ge=0, le=252)

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        if len(self.asset_returns) != len(self.factor_returns):
            raise ValueError("资产与因子的观测期数必须一致")
        for matrix in (self.asset_returns, self.factor_returns):
            if any(len(row) != len(matrix[0]) for row in matrix):
                raise ValueError("每期列数必须相同")
        return self


class V2FamaMacBethResponse(_AnalyticsModel):
    """Gammas include an intercept first. Betas are from the last first-pass fit."""

    status: Availability
    reason: str | None
    periods: int
    window: int | None
    newey_west_lag: int
    betas: list[Series] | None
    gammas: list[Series] | None
    intercept: float | None
    risk_premia: Series | None
    t_stats: Series | None
    mean_r_squared: float | None
