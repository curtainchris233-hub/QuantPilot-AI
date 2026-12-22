"""Provider and database callables shared by the gateway mixins."""

import sys
from types import ModuleType

from data_gateway.cn_sources import (
    fetch_cn_tencent_kline as fetch_cn_tencent_kline,
    fetch_sina_cn_financials as fetch_sina_cn_financials,
)
from data_gateway.commercial_providers import (
    fetch_alpha_vantage_bars as fetch_alpha_vantage_bars,
    fetch_alpha_vantage_fundamentals as fetch_alpha_vantage_fundamentals,
    fetch_fmp_fundamentals as fetch_fmp_fundamentals,
    fetch_fmp_quote as fetch_fmp_quote,
    fetch_polygon_bars as fetch_polygon_bars,
    fetch_polygon_quote as fetch_polygon_quote,
)
from data_gateway.global_sources import (
    fetch_eastmoney_us_hk_fundamentals as fetch_eastmoney_us_hk_fundamentals,
    fetch_eastmoney_us_hk_quote as fetch_eastmoney_us_hk_quote,
    fetch_sina_hk_quote as fetch_sina_hk_quote,
    fetch_sina_us_daily_bars as fetch_sina_us_daily_bars,
    fetch_sina_us_quote as fetch_sina_us_quote,
    fetch_tencent_hk_bars as fetch_tencent_hk_bars,
)
from data_gateway.openbb_providers import (
    fetch_cboe_bars as fetch_cboe_bars,
    fetch_cboe_quote as fetch_cboe_quote,
    fetch_fed_treasury_yields as fetch_fed_treasury_yields,
    fetch_fed_us10y_quote as fetch_fed_us10y_quote,
    fetch_finnhub_quote as fetch_finnhub_quote,
    fetch_fred_macro_indicators as fetch_fred_macro_indicators,
    fetch_nasdaq_bars as fetch_nasdaq_bars,
    fetch_nasdaq_fundamentals as fetch_nasdaq_fundamentals,
    fetch_nasdaq_quote as fetch_nasdaq_quote,
    fetch_nyfed_sofr as fetch_nyfed_sofr,
    fetch_sec_edgar_fundamentals as fetch_sec_edgar_fundamentals,
)
from data_gateway.providers import (
    fetch_binance_public_bars as fetch_binance_public_bars,
    fetch_binance_public_quote as fetch_binance_public_quote,
    fetch_okx_public_bars as fetch_okx_public_bars,
    fetch_okx_public_quote as fetch_okx_public_quote,
    fetch_tencent_bars as fetch_tencent_bars,
    fetch_tencent_rt_quote as fetch_tencent_rt_quote,
    fetch_tencent_valuation as fetch_tencent_valuation,
    fetch_yahoo_v8_bars as fetch_yahoo_v8_bars,
    fetch_yahoo_v8_intraday_bars as fetch_yahoo_v8_intraday_bars,
    fetch_yahoo_v8_quote as fetch_yahoo_v8_quote,
    fetch_yfinance_bars as fetch_yfinance_bars,
    fetch_yfinance_info as fetch_yfinance_info,
    fetch_yfinance_intraday_bars as fetch_yfinance_intraday_bars,
    fetch_yfinance_quote as fetch_yfinance_quote,
)
from database import SessionLocal as SessionLocal, ensure_market_tables as ensure_market_tables


def _sources() -> ModuleType:
    """Resolve provider and database replacements on the original gateway module."""
    return sys.modules.get("data_gateway.gateway", sys.modules[__name__])
