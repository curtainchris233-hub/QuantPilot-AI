"""Authoritative OpenAPI response schemas for /api/market/* and canonical 18-field BarIdentity (E02 / F08 / A39)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Union
from schemas.common import FlexibleSchema

QualityStatusType = Union[
    Literal["REALTIME", "DELAYED", "EOD", "STALE", "UNAVAILABLE", "PIT_FILTERED"],
    str,
]


class BarIdentity(FlexibleSchema):
    """Canonical 18-field bar identity contract (PROJECT.md § Contract 3)."""

    instrument_id: str
    market: str
    symbol: str
    venue: str
    quote_currency: str
    asset_type: str
    interval: str
    source_id: str
    adjustment: str
    exchange_timezone: str
    session_date: str
    bar_start_utc: str
    bar_end_utc: str
    available_at_utc: str
    fetched_at_utc: str
    closed: bool
    quality: QualityStatusType
    dataset_version: str


class BarItem(FlexibleSchema):
    """Historical OHLCV bar preserving bare 6-field compatibility plus optional 18-field BarIdentity metadata."""

    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    adj_close: Optional[float] = None
    amount: Optional[float] = None
    turnover_rate: Optional[float] = None
    instrument_id: Optional[str] = None
    market: Optional[str] = None
    symbol: Optional[str] = None
    venue: Optional[str] = None
    quote_currency: Optional[str] = None
    asset_type: Optional[str] = None
    interval: Optional[str] = None
    source_id: Optional[str] = None
    adjustment: Optional[str] = None
    exchange_timezone: Optional[str] = None
    session_date: Optional[str] = None
    bar_start_utc: Optional[str] = None
    bar_end_utc: Optional[str] = None
    available_at_utc: Optional[str] = None
    fetched_at_utc: Optional[str] = None
    closed: Optional[bool] = None
    quality: Optional[QualityStatusType] = None
    dataset_version: Optional[str] = None


class QuoteResponse(FlexibleSchema):
    symbol: Optional[str] = None
    canonical_symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    exchange: Optional[str] = None
    currency: Optional[str] = None
    price: Optional[float] = None
    change: Optional[float] = None
    change_percent: Optional[float] = None
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    previous_close: Optional[float] = None
    volume: Optional[float] = None
    amount: Optional[float] = None
    turnover_rate: Optional[float] = None
    market_cap: Optional[float] = None
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    dividend_yield: Optional[float] = None
    fifty_two_week_high: Optional[float] = None
    fifty_two_week_low: Optional[float] = None
    source: Optional[str] = None
    quality_status: Optional[QualityStatusType] = None
    updated_at: Optional[str] = None
    error: Optional[str] = None


class MarketOverviewResponse(FlexibleSchema):
    indices: Dict[str, QuoteResponse] = {}
    sessions: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None
    market_regime: Optional[str] = None
    vix_level: Optional[float] = None
    vix_available: Optional[bool] = None
    timestamp: Optional[str] = None


class FundamentalsProvenance(FlexibleSchema):
    source: Optional[str] = None
    quality_status: Optional[QualityStatusType] = None
    fetched_at: Optional[str] = None
    disclosed_at_utc: Optional[str] = None
    available_at_utc: Optional[str] = None
    as_of_utc: Optional[str] = None
    pit_filtered: Optional[bool] = None
    pit_status: Optional[str] = None
    fallback_chain_tried: Optional[List[str]] = None
    cache_hit: Optional[bool] = None
    note: Optional[str] = None


class FundamentalsResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    asset_class: Optional[str] = None
    market_timezone: Optional[str] = None
    currency: Optional[str] = None
    financial_currency: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    market_cap: Optional[float] = None
    pe_ttm: Optional[float] = None
    pe_ttm_raw: Optional[float] = None
    pe_ttm_status: Optional[str] = None
    pe_ttm_label_zh: Optional[str] = None
    pe_ttm_applicable: Optional[bool] = None
    pe_ttm_comparable: Optional[float] = None
    forward_pe: Optional[float] = None
    pb: Optional[float] = None
    ps_ttm: Optional[float] = None
    ev_ebitda: Optional[float] = None
    peg_ratio: Optional[float] = None
    roe: Optional[float] = None
    gross_margin: Optional[float] = None
    operating_margin: Optional[float] = None
    revenue_growth_yoy: Optional[float] = None
    earnings_growth_yoy: Optional[float] = None
    debt_to_equity: Optional[float] = None
    current_ratio: Optional[float] = None
    free_cash_flow: Optional[float] = None
    total_revenue: Optional[float] = None
    fcf_to_revenue: Optional[float] = None
    dividend_yield: Optional[float] = None
    beta: Optional[float] = None
    next_earnings_days: Optional[int] = None
    net_income: Optional[float] = None
    operating_cash_flow: Optional[float] = None
    total_assets: Optional[float] = None
    total_liabilities: Optional[float] = None
    shareholders_equity: Optional[float] = None
    roic: Optional[float] = None
    not_applicable_fields: Optional[List[str]] = None
    disclosed_at_utc: Optional[str] = None
    available_at_utc: Optional[str] = None
    as_of_utc: Optional[str] = None
    pit_filtered: Optional[bool] = None
    pit_status: Optional[str] = None
    provenance: Optional[FundamentalsProvenance] = None


class DataSourceHealthItem(FlexibleSchema):
    source: str
    status: str
    latency_ms: Optional[float] = None
    error_count: int = 0
    error_count_is_cumulative: Optional[bool] = None
    cumulative_error_count_note_zh: Optional[str] = None
    last_sync: Optional[str] = None
    last_success: Optional[str] = None
    last_failure: Optional[str] = None
    last_success_age_seconds: Optional[float] = None
    last_failure_age_seconds: Optional[float] = None
    current_state: Optional[str] = None
    is_current_failure: Optional[bool] = None
    fault_class: Optional[str] = None
    fault_label_zh: Optional[str] = None
    retryable: Optional[bool] = None
    cooldown_remaining_s: Optional[float] = None
    message_zh: Optional[str] = None
    details: Optional[str] = None


class MacroRatesResponse(FlexibleSchema):
    available: Optional[bool] = None
    as_of: Optional[str] = None
    treasury_yields: Optional[Dict[str, Optional[float]]] = None
    spread_10y_2y: Optional[float] = None
    curve_inverted: Optional[bool] = None
    sofr: Optional[Dict[str, Any]] = None
    macro_indicators: Optional[Dict[str, Any]] = None
    source: Optional[str] = None
    quality_status: Optional[QualityStatusType] = None


class DataQualityAnomalyItem(FlexibleSchema):
    code: str
    severity: str
    date: Optional[str] = None
    detail_zh: str


class DataQualityAuditResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: str
    market: str
    market_timezone: str
    checked_at: str
    overall_status: str
    quality_score: int
    summary_plain_zh: str
    quote: Dict[str, Any] = {}
    bars: Dict[str, Any] = {}
    fundamentals: Dict[str, Any] = {}


class MarketSyncItem(FlexibleSchema):
    symbol: str
    canonical_symbol: Optional[str] = None
    ok: bool
    price: Optional[float] = None
    quote_source: Optional[str] = None
    quote_quality: Optional[str] = None
    bars_count: int = 0
    bars_source: Optional[str] = None
    anomaly_count: int = 0
    quality_status: Optional[str] = None
    fundamentals_refreshed: bool = False
    error: Optional[str] = None


class MarketSyncResponse(FlexibleSchema):
    ok: bool
    started_at: str
    finished_at: str
    duration_ms: float
    period: str
    requested_count: int
    synced_count: int
    failed_count: int
    total_anomalies: int
    summary_plain_zh: str
    items: List[MarketSyncItem] = []


class ProviderCatalogResponse(FlexibleSchema):
    providers: List[Dict[str, Any]] = []
    fallback_chains: Dict[str, List[str]] = {}
    resilience: Dict[str, Any] = {}
    as_of: Optional[str] = None


class SectorHeatmapItem(FlexibleSchema):
    symbol: str
    name: str
    en_name: str
    price: Optional[float] = None
    change_percent: Optional[float] = None
    quality_status: Optional[QualityStatusType] = None
    source: Optional[str] = None
    as_of: Optional[str] = None
    bars_used: Optional[int] = None
    available: bool


class SectorHeatmapResponse(FlexibleSchema):
    period: str
    basis: str
    as_of: str
    items: List[SectorHeatmapItem]


class MarketRegimeResponse(FlexibleSchema):
    vix_regime: Optional[Dict[str, Any]] = None
    cross_market_liquidity: Optional[Dict[str, Any]] = None
    defensive_flight: Optional[Dict[str, Any]] = None
    macro_calendar: Optional[Dict[str, Any]] = None
    risk_lock: Optional[Dict[str, Any]] = None
    updated_at: Optional[str] = None


class OptionsWallResponse(FlexibleSchema):
    symbol: str
    market: Optional[str] = None
    supported: bool
    available: bool
    degraded: Optional[bool] = None
    reason: Optional[str] = None
    spot_price: Optional[float] = None
    expiry: Optional[str] = None
    atm_iv_pct: Optional[float] = None
    expected_move_pct: Optional[float] = None
    dollar_pcr: Optional[float] = None
    call_wall: Optional[Union[Dict[str, Any], float]] = None
    put_wall: Optional[Union[Dict[str, Any], float]] = None
    anomalies: Optional[List[Dict[str, Any]]] = None


class MacroCalendarResponse(FlexibleSchema):
    as_of: Optional[str] = None
    blackout_active: bool = False
    active_event: Optional[Dict[str, Any]] = None
    next_event: Optional[Dict[str, Any]] = None
    events: List[Dict[str, Any]] = []
    source: Optional[str] = None


class SymbolGuardsResponse(FlexibleSchema):
    symbol: str
    market: str
    crash_halt: Dict[str, Any]
    split_guard: Optional[Dict[str, Any]] = None


class SrAnchorsResponse(FlexibleSchema):
    symbol: str
    market: Optional[str] = None
    available: Optional[bool] = None
    locked_date: Optional[str] = None
    spot_price: Optional[float] = None
    anchors: Optional[List[Dict[str, Any]]] = None
    s1: Optional[Union[float, Dict[str, Any]]] = None
    s2: Optional[Union[float, Dict[str, Any]]] = None
    r1: Optional[Union[float, Dict[str, Any]]] = None
    r2: Optional[Union[float, Dict[str, Any]]] = None
    delta_confirmation: Optional[Dict[str, Any]] = None
    bottom_fishing_suppressed: Optional[bool] = None


class Po3LevelsResponse(FlexibleSchema):
    """PO3（Power of Three / AMD）结构位：只给真实结构与扫单事实，不预测阶段。"""

    symbol: str
    market: Optional[str] = None
    currency: Optional[str] = None
    available: bool = False
    reason: Optional[str] = None
    as_of: Optional[str] = None
    bars_used: Optional[int] = None
    reference_close: Optional[float] = None
    atr_14: Optional[float] = None
    tolerance: Optional[float] = None
    range_20d: Optional[Dict[str, Any]] = None
    levels: List[Dict[str, Any]] = []
    recent_sweeps: List[Dict[str, Any]] = []
    #: 盘中时段结构（1h）：前一时段高低、开盘首小时区间 / 午夜开盘 / 亚洲区间。
    session: Optional[Dict[str, Any]] = None
    context_zh: Optional[str] = None
    lens_zh: Optional[str] = None
    disclaimer_zh: Optional[str] = None
    provenance: Optional[Dict[str, Any]] = None


class MarketTemperatureResponse(FlexibleSchema):
    available: Optional[bool] = None
    temperature_score: Optional[float] = None
    zone: Optional[str] = None
    zone_label_zh: Optional[str] = None
    lead_sentinel: Optional[Dict[str, Any]] = None
    dimensions: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None
    contamination_audit: Optional[Dict[str, Any]] = None
    updated_at: Optional[str] = None


class FxRatesResponse(FlexibleSchema):
    base_currency: str
    supported_base_currencies: List[str] = []
    fx_quality: str
    as_of: str
    rates_to_base: Dict[str, float] = {}
    rates_per_usd: Dict[str, float] = {}
    sources: Optional[Dict[str, Any]] = None


class MarketSnapshotResponse(FlexibleSchema):
    """Canonical local analytical snapshot response (PROJECT.md § Contract 3 / D03 / E03)."""

    instrument_id: str
    market: str
    symbol: str
    venue: str
    quote_currency: str
    asset_type: str
    interval: str
    source_id: str
    adjustment: str
    exchange_timezone: str
    dataset_version: str
    snapshot_sha256: str
    row_count: int
    bar_start_utc: Optional[str] = None
    bar_end_utc: Optional[str] = None
    available_at_utc: Optional[str] = None
    fetched_at_utc: str
    quality: QualityStatusType
    cache_hit: bool
    bars: List[BarItem] = []


class DatasetImportResponse(FlexibleSchema):
    """Validated CSV / Parquet local research dataset import response (F11 / §5.2)."""

    instrument_id: str
    symbol: str
    market: str
    venue: Optional[str] = None
    asset_type: Optional[str] = None
    interval: str
    source_id: str
    adjustment: str
    quote_currency: str
    exchange_timezone: str
    allow_formal_signals: bool
    row_count: int
    dataset_version: str
    snapshot_sha256: str
    bar_start_utc: Optional[str] = None
    bar_end_utc: Optional[str] = None
    fetched_at_utc: str


class VixTermStructureResponse(FlexibleSchema):
    """CBOE VIX term structure snapshot (VIX9D / VIX / VIX3M / VIX6M / VIX1Y)."""

    available: bool = False
    structure: str = "unavailable"
    structure_zh: str = ""
    vix9d: Optional[float] = None
    vix: Optional[float] = None
    vix3m: Optional[float] = None
    vix6m: Optional[float] = None
    vix1y: Optional[float] = None
    vix3m_minus_vix: Optional[float] = None
    vix9d_to_vix_ratio: Optional[float] = None
    as_of_date: Optional[str] = None
    dates: Dict[str, Optional[str]] = {}
    source: str = "cboe_cdn"
    errors: List[str] = []
    updated_at: Optional[str] = None


class BlsMacroSnapshotResponse(FlexibleSchema):
    """Official US BLS Public API v1 core macro indicator batch snapshot."""

    available: bool = False
    series_count: int = 0
    indicators: Dict[str, Dict[str, Any]] = {}
    retrieved_at: Optional[str] = None
    citation: Optional[str] = None
    source: str = "bls_public_api_v1"
    error: Optional[str] = None


class ShortVolumeResponse(FlexibleSchema):
    """FINRA Reg SHO daily short volume snapshot (non-redistributable research context)."""

    symbol: str
    finra_symbol: Optional[str] = None
    available: bool = False
    trade_date: Optional[str] = None
    short_volume: Optional[float] = None
    short_exempt_volume: Optional[float] = None
    total_volume: Optional[float] = None
    short_ratio: Optional[float] = None
    short_ratio_pct: Optional[float] = None
    market: Optional[str] = None
    source: str = "finra_regsho"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class CnLimitBoardResponse(FlexibleSchema):
    """A-share limit-up / broken / limit-down / yesterday-limit-up 4-pool sentiment snapshot."""

    available: bool = False
    date: Optional[str] = None
    zt_count: int = 0
    zb_count: int = 0
    dt_count: int = 0
    yzt_count: int = 0
    break_rate_pct: Optional[float] = None
    promotion_rate_pct: Optional[float] = None
    max_height: int = 0
    ladder: Dict[str, int] = {}
    pools: Optional[Dict[str, List[Dict[str, Any]]]] = None
    source: str = "eastmoney_limit_pools"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class CnDragonTigerResponse(FlexibleSchema):
    """Market-wide or per-stock A-share dragon-tiger board & institutional seat summary."""

    available: bool = False
    date: Optional[str] = None
    symbol: Optional[str] = None
    total_records: int = 0
    stocks: List[Dict[str, Any]] = []
    records: List[Dict[str, Any]] = []
    seats: Optional[Dict[str, List[Dict[str, Any]]]] = None
    institution: Optional[Dict[str, Any]] = None
    source: str = "eastmoney_dragon_tiger"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class CnConvertibleBondsResponse(FlexibleSchema):
    """China convertible bonds terms, live quotes, convert value & premium ratio."""

    available: bool = False
    count: int = 0
    items: List[Dict[str, Any]] = []
    source: str = "eastmoney_convertible_bonds"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class CnFuturesSnapshotResponse(FlexibleSchema):
    """Domestic commodity/index futures quotes, optional daily K-line, FTSE A50 & SGE gold spot."""

    available: bool = False
    quotes: List[Dict[str, Any]] = []
    kline: List[Dict[str, Any]] = []
    a50: Optional[Dict[str, Any]] = None
    sge_spot: Optional[Dict[str, Any]] = None
    source: str = "sina_sge_futures"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class CnInvestorQaResponse(FlexibleSchema):
    """SZSE CNINFO IRM (互动易) or SSE e-Interaction (上证e互动) Q&A items."""

    available: bool = False
    symbol: str
    platform: str = "none"
    items: List[Dict[str, Any]] = []
    note_zh: Optional[str] = None


class SecInsiderTradesResponse(FlexibleSchema):
    """SEC EDGAR Form 4 non-derivative insider transactions (10b5-1 aware)."""

    available: bool = False
    symbol: str
    cik: Optional[str] = None
    company: Optional[str] = None
    days: int = 90
    form4_in_window: int = 0
    filings_scanned: int = 0
    trades: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {}
    source: str = "sec_edgar_form4"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class SecHoldings13FResponse(FlexibleSchema):
    """SEC EDGAR 13F-HR quarterly institutional holdings."""

    available: bool = False
    cik: str
    manager: Optional[str] = None
    period: Optional[str] = None
    filed: Optional[str] = None
    accession: Optional[str] = None
    rows: int = 0
    positions: int = 0
    total_value: Optional[float] = None
    reported_total: Optional[float] = None
    holdings: List[Dict[str, Any]] = []
    source: str = "sec_edgar_13f"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class TwStockOverviewResponse(FlexibleSchema):
    """Taiwan TWSE / TPEx official OpenAPI latest quote & valuation snapshot."""

    available: bool = False
    code: str
    name: Optional[str] = None
    market: Optional[str] = None
    date: Optional[str] = None
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: Optional[float] = None
    change: Optional[float] = None
    volume: Optional[float] = None
    turnover: Optional[float] = None
    pe: Optional[float] = None
    pb: Optional[float] = None
    dividend_yield: Optional[float] = None
    attribution: Optional[str] = None
    source: str = "twse_tpex_openapi"
    note_zh: Optional[str] = None


class GlobalCentralBankRatesResponse(FlexibleSchema):
    """BIS global central bank policy rates + ECB key rates & reference FX."""

    available: bool = False
    bis: Dict[str, Any] = {}
    ecb: Dict[str, Any] = {}
    citations: List[str] = []
    source: str = "bis_ecb_official"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None


class EiaEnergySnapshotResponse(FlexibleSchema):
    """EIA official weekly petroleum/natural-gas inventories & optional spot reference series."""

    available: bool = False
    inventories: Dict[str, Any] = {}
    spot: Optional[Dict[str, Any]] = None
    citation: Optional[str] = None
    source: str = "eia_official"
    note_zh: Optional[str] = None
    updated_at: Optional[str] = None

