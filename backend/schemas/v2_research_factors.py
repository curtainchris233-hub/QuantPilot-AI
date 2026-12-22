"""Typed contracts for local reference-only research."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from schemas.v2_analytics import Symbol


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Reference(_Model):
    execution_mode: Literal["reference_only"] = "reference_only"
    reference_only: Literal[True] = True
    live_execution_impact: Literal[False] = False


class V2AlphaRequest(_Model):
    symbol: Symbol | None = None
    replay_cutoff_utc: str | None = None


class V2AlphaSpec(_Model):
    id: str
    name_zh: str
    min_bars: int


class V2FactorTest(_Model):
    n: int
    p_value: float | None
    q_value: float | None
    rejected: bool | None


class V2VifFilter(_Model):
    status: Literal["ok", "insufficient_data"]
    observations: int
    dropped: list[str]
    vif: dict[str, float]


class V2AlphaScreen(_Model):
    """Historical next-open association, BH at 5%, iterative VIF at 5. No out-of-sample claim."""

    trials: int
    fdr: dict[str, V2FactorTest]
    vif_filter: V2VifFilter
    retained: list[str]


class V2AlphaResponse(_Reference):
    status: Literal["catalog", "ok", "insufficient_data"]
    factors: list[V2AlphaSpec]
    symbol: str | None = None
    trade_date: str | None = None
    latest: dict[str, float | None] | None = None
    vwap_basis: Literal["typical_price"] | None = None
    screening: V2AlphaScreen | None = None


Statement = dict[str, str | int | float | bool | None]


class V2DupontRequest(_Model):
    """Supply annual statements or normalized SEC facts with a disclosure cutoff."""

    annual_statements: list[Statement] | None = Field(default=None, max_length=100)
    pit_records: list[Statement] | None = Field(default=None, max_length=10000)
    as_of_date: str | None = None
    market_cap: float | None = Field(default=None, description="Market capitalization observed at the cutoff")

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if (self.annual_statements is None) == (self.pit_records is None):
            raise ValueError("请提供年度报表或按披露时间记录的财报，二者选一")
        if self.pit_records is not None and not self.as_of_date:
            raise ValueError("请指定财报截止日期或时间")
        return self


class V2DupontYear(_Model):
    year: int
    period_end: str
    roe: float | None
    net_margin: float | None
    asset_turnover: float | None
    equity_multiplier: float | None
    tax_burden: float | None
    interest_burden: float | None
    ebit_margin: float | None
    roe_3_factor: float | None
    roe_5_factor: float | None
    identity_error_3: float | None
    identity_error_5: float | None
    dso: float | None
    dio: float | None
    accrual_gap: float | None
    gross_margin: float | None
    debt_to_assets: float | None


class V2AccountingAnomalies(_Model):
    receivables_vs_revenue_divergence: bool | None
    inventory_vs_cogs_divergence: bool | None
    profit_vs_ocf_divergence: bool | None
    gross_margin_deterioration_and_leverage_jump: bool | None


class V2DupontResponse(_Reference):
    series: list[V2DupontYear]
    anomalies: V2AccountingAnomalies
    fundamental_factors: dict[str, float | None] | None = None


class V2SqlCatalog(_Reference):
    tables: dict[str, list[str]]
    fred_blocked: Literal[True]
    compliance_code: str
    restricted_table_count: int
    row_cap: int


class V2SqlRequest(_Model):
    sql: str = Field(min_length=1, max_length=8192)
    limit: int = Field(default=500, ge=1, le=500)


class V2SqlResult(_Reference):
    columns: list[str]
    rows: list[dict[str, str | int | float | None]]
    row_count: int
    row_cap: int
