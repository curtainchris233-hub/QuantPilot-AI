import re
from typing import Dict, Optional


class InvalidSymbolError(ValueError):
    """Raised when a ticker symbol fails syntax or market-code validation."""


_BASE_CHAR_RE = re.compile(r"^[\^A-Z0-9][A-Z0-9.\-=]{0,15}$")
_CONSECUTIVE_PUNCT = (
    "..",
    "--",
    "==",
    ".-",
    "-.",
    ".=",
    "=.",
    "-=",
    "=-",
    "^.",
    "^-",
    "^=",
)
_ASHARE_EXPLICIT_RE = re.compile(r"^(\d{6})\.(SH|SS|SZ|BJ)$")
_BARE_6DIGIT_RE = re.compile(r"^\d{6}$")
_HK_EXPLICIT_RE = re.compile(r"^(\d{1,5})\.HK$")
_INDEX_RE = re.compile(r"^\^[A-Z][A-Z0-9.\-]{0,14}$")
_US_EQUITY_RE = re.compile(r"^[A-Z][A-Z0-9]{0,11}(?:[.\-=][A-Z0-9]{1,4})?$")


def has_disallowed_control_or_whitespace(text: str) -> bool:
    """Return True if text contains C0/C1 control characters or any whitespace other than ASCII space."""
    return any(
        ord(ch) < 32 or (127 <= ord(ch) <= 160) or (ch != " " and ch.isspace())
        for ch in text
    )


def resolve_symbol_identity(raw_symbol: str) -> Dict[str, str]:
    """Normalize US, HK, and A-Share tickers into canonical and provider-specific forms.

    Returns a dict with exact keys:
    ``input``, ``canonical``, ``yahoo``, ``tencent``, ``stooq``,
    ``market``, ``timezone``, ``currency``.

    Raises ``InvalidSymbolError`` on empty, non-string, control-character,
    injection, or syntactically malformed tickers.
    """
    if not isinstance(raw_symbol, str):
        raise InvalidSymbolError("Ticker symbol must be a string.")

    # Reject C0/C1 control characters and non-ASCII-space whitespace BEFORE stripping.
    if has_disallowed_control_or_whitespace(raw_symbol):
        raise InvalidSymbolError(f"Invalid control or whitespace characters in ticker: {raw_symbol!r}")

    s = raw_symbol.strip(" ").upper()
    if not s:
        raise InvalidSymbolError("Ticker symbol cannot be empty.")
    if len(s) > 16:
        raise InvalidSymbolError(f"Ticker symbol too long (max 16 chars): {raw_symbol!r}")

    if not _BASE_CHAR_RE.match(s):
        raise InvalidSymbolError(f"Disallowed characters in ticker: {raw_symbol!r}")

    if s[-1] in ".-=^" or any(seq in s for seq in _CONSECUTIVE_PUNCT):
        raise InvalidSymbolError(f"Malformed punctuation in ticker: {raw_symbol!r}")

    # Rule A: Explicit A-share suffix (.SH, .SS, .SZ, .BJ)
    if s.endswith((".SH", ".SS", ".SZ", ".BJ")):
        m_a = _ASHARE_EXPLICIT_RE.match(s)
        if not m_a:
            raise InvalidSymbolError(f"Invalid A-share ticker: {raw_symbol!r}")
        digits, suffix = m_a.group(1), m_a.group(2)
        exch = "SH" if suffix == "SS" else suffix
        return {
            "input": s,
            "canonical": f"{digits}.{exch}",
            "yahoo": f"{digits}.{'SS' if exch == 'SH' else exch}",
            "tencent": f"{exch.lower()}{digits}",
            "stooq": "",
            "market": "a_share",
            "timezone": "Asia/Shanghai",
            "currency": "CNY",
        }

    # Rule B: Bare 6-digit A-share code (MD-7: check BSE prefixes BEFORE SSE!)
    if _BARE_6DIGIT_RE.match(s):
        digits = s
        if digits.startswith(("92", "43", "8")):
            exch = "BJ"
        elif digits.startswith(("5", "6", "9")):
            exch = "SH"
        else:
            exch = "SZ"
        return {
            "input": s,
            "canonical": f"{digits}.{exch}",
            "yahoo": f"{digits}.{'SS' if exch == 'SH' else exch}",
            "tencent": f"{exch.lower()}{digits}",
            "stooq": "",
            "market": "a_share",
            "timezone": "Asia/Shanghai",
            "currency": "CNY",
        }

    # Rule C: Explicit Hong Kong suffix (.HK)
    if s.endswith(".HK"):
        m_hk = _HK_EXPLICIT_RE.match(s)
        if not m_hk:
            raise InvalidSymbolError(f"Invalid Hong Kong ticker: {raw_symbol!r}")
        num = int(m_hk.group(1))
        if num <= 0:
            raise InvalidSymbolError(f"Invalid Hong Kong ticker code: {raw_symbol!r}")
        yahoo_sym = f"{num:04d}.HK"
        return {
            "input": s,
            "canonical": yahoo_sym,
            "yahoo": yahoo_sym,
            "tencent": f"hk{num:05d}",
            "stooq": f"{num:04d}.hk",
            "market": "hk_equity",
            "timezone": "Asia/Hong_Kong",
            "currency": "HKD",
        }

    # Rule D: Reject bare non-6-digit pure numeric codes (e.g. "700", "12345", "1234567")
    if s.isdigit():
        raise InvalidSymbolError(
            f"Ambiguous or invalid numeric ticker length (expected 6 digits for A-share or .HK suffix): {raw_symbol!r}"
        )

    # Rule E: Index symbol (^VIX, ^GSPC, ^DJI, ^NDX, ^IXIC, ^HSI, ^TNX, ...)
    if s.startswith("^"):
        if s.endswith(".US") or not _INDEX_RE.match(s):
            raise InvalidSymbolError(f"Invalid index ticker: {raw_symbol!r}")
        return {
            "input": s,
            "canonical": s,
            "yahoo": s,
            "tencent": "",
            "stooq": "",
            "market": "us_equity",
            "timezone": "America/New_York",
            "currency": "USD",
        }

    # Rule E2: Crypto spot pairs (BTC-USDT, ETH-USDT, SOL-USDC, BTC-USD, ...)
    # Keeps the exact 8-key contract used across equities & indices.
    if "-" in s and s.endswith(("-USDT", "-USDC", "-USD")):
        base, quote = s.rsplit("-", 1)
        if re.match(r"^[A-Z][A-Z0-9]{1,9}$", base):
            return {
                "input": s,
                "canonical": f"{base}-{quote}",
                "yahoo": f"{base}-USD",
                "tencent": "",
                "stooq": "",
                "market": "crypto",
                "timezone": "UTC",
                "currency": quote,
            }

    # Rule F: US Equity / ETF / Futures (AAPL, NVDA, BRK.B, BRK-B, AAPL.US, GC=F)
    if s.endswith(".US"):
        clean_us = s[:-3]
        if clean_us.endswith(".US"):
            raise InvalidSymbolError(f"Duplicate .US suffix in ticker: {raw_symbol!r}")
    else:
        clean_us = s
    if not clean_us or not _US_EQUITY_RE.match(clean_us):
        raise InvalidSymbolError(f"Invalid ticker symbol: {raw_symbol!r}")

    yahoo_sym = clean_us.replace(".", "-")
    stooq_sym = f"{clean_us.replace('.', '-').lower()}.us"
    return {
        "input": s,
        "canonical": clean_us,
        "yahoo": yahoo_sym,
        "tencent": f"us{clean_us}",
        "stooq": stooq_sym,
        "market": "us_equity",
        "timezone": "America/New_York",
        "currency": "USD",
    }


def crypto_okx_inst_id(canonical_symbol: str) -> str:
    """Return OKX spot instrument id (e.g. 'BTC-USDT')."""
    s = canonical_symbol.strip().upper().replace("/", "-")
    if s.endswith(("-USDT", "-USDC")):
        return s
    if s.endswith("-USD") and len(s) > 4:
        return f"{s[:-4]}-USDT"
    if s.endswith(("USDT", "USDC")) and len(s) > 5:
        quote = s[-4:]
        return f"{s[:-4]}-{quote}"
    return s


def crypto_binance_symbol(canonical_symbol: str) -> str:
    """Return Binance spot symbol (e.g. 'BTCUSDT')."""
    return crypto_okx_inst_id(canonical_symbol).replace("-", "")


def default_exchange_for(ident: Dict[str, str]) -> str:
    """Return a clean default exchange label from a normalized symbol identity dict."""
    market = ident.get("market")
    if market == "crypto":
        return "CRYPTO"
    if market == "hk_equity":
        return "HKEX"
    if market == "a_share":
        canonical = ident.get("canonical", "")
        if canonical.endswith(".SH"):
            return "SSE"
        if canonical.endswith(".SZ"):
            return "SZSE"
        if canonical.endswith(".BJ"):
            return "BSE"
        return "CN"
    return "US"


_MARKET_INTERNAL_TO_CODE: Dict[str, str] = {
    "us_equity": "US",
    "hk_equity": "HK",
    "a_share": "CN",
    "crypto": "CRYPTO",
}
_MARKET_OVERRIDE_MAP: Dict[str, str] = {
    "US": "US",
    "US_EQUITY": "US",
    "HK": "HK",
    "HK_EQUITY": "HK",
    "CN": "CN",
    "CN_EQUITY": "CN",
    "A_SHARE": "CN",
    "CRYPTO": "CRYPTO",
    "CEX_CRYPTO": "CRYPTO",
}

# Explicit ETF/ETP identities already named by the repository's public catalog
# and model universes. This is intentionally not a ticker-shape heuristic: an
# arbitrary US ticker remains an equity unless a reviewed product identity is
# present in this catalog. Values retain the source(s) used to audit each entry.
ETF_INSTRUMENT_CATALOG: Dict[str, tuple[str, ...]] = {
    "SPY": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "api/screener.py:US_ETF_UNIVERSE",
        "decision/daily_report.py:MARKET_BENCHMARKS.US",
    ),
    "QQQ": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "api/screener.py:US_ETF_UNIVERSE",
        "decision/daily_report.py:MARKET_BENCHMARKS.US",
    ),
    "DIA": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "decision/daily_report.py:MARKET_BENCHMARKS.US",
    ),
    "IWM": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "api/screener.py:US_ETF_UNIVERSE",
    ),
    "GLD": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "api/screener.py:US_ETF_UNIVERSE",
        "services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",
    ),
    "TLT": (
        "intelligence/default_watchlist_catalog.json:public-etf",
        "api/screener.py:US_ETF_UNIVERSE",
        "services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",
        "engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",
    ),
    "VOO": ("api/screener.py:US_ETF_UNIVERSE",),
    "IVV": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "SMH": ("api/screener.py:US_ETF_UNIVERSE",),
    "VFH": ("api/screener.py:US_ETF_UNIVERSE",),
    "SGOV": (
        "api/screener.py:US_ETF_UNIVERSE",
        "engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",
    ),
    "SHY": (
        "api/screener.py:US_ETF_UNIVERSE",
        "services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",
        "engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",
    ),
    "BIL": ("engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",),
    "XLK": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLC": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLI": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLP": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLU": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLRE": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLV": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLF": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLE": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLB": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "XLY": ("decision/daily_report.py:US_SECTOR_ETFS", "intelligence/themes.py:STANDARD_US_SECTORS"),
    "SOXX": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "IAU": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SLV": (
        "services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",
        "engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",
    ),
    "USO": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "UNG": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "DBC": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "IEF": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "AGG": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "BND": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "HYG": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "LQD": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "UUP": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "FXY": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SQQQ": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "TQQQ": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SOXS": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SOXL": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SPXU": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "UPRO": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SDOW": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SH": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "PSQ": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "QID": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "QLD": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "SDS": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "SSO": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "SVXY": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "TNA": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "TZA": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "UVIX": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "UVXY": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "VIXY": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "VXX": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "IBIT": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "FBTC": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "GBTC": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "BITO": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "ETHA": ("services/market_temperature.py:NON_PURE_US_EQUITY_EXACT",),
    "NVDL": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "NVDS": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "NVDX": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "TSLL": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "TSLQ": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "QQQM": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "510300.SH": ("decision/daily_report.py:CN_SECTOR_ETFS",),
    "512480.SH": ("decision/daily_report.py:CN_SECTOR_ETFS",),
    "515030.SH": ("decision/daily_report.py:CN_SECTOR_ETFS",),
    "512880.SH": ("decision/daily_report.py:CN_SECTOR_ETFS",),
    "512010.SH": ("decision/daily_report.py:CN_SECTOR_ETFS",),
    "511010.SH": ("engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",),
    "511880.SH": ("engine/builtin_portfolio_adapters.py:DEFENSIVE_ETF_SYMBOLS",),
    "2800.HK": (
        "intelligence/default_watchlist_catalog.json:public-hk",
        "decision/daily_report.py:MARKET_BENCHMARKS.HK",
        "trading/risk_guard.py:MIRROR_ETF_GROUPS",
    ),
    "3033.HK": (
        "decision/daily_report.py:MARKET_BENCHMARKS.HK",
        "trading/risk_guard.py:MIRROR_ETF_GROUPS",
    ),
    "7200.HK": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "7226.HK": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "7500.HK": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
    "7552.HK": ("trading/risk_guard.py:MIRROR_ETF_GROUPS",),
}

KNOWN_ETF_SYMBOLS = frozenset(ETF_INSTRUMENT_CATALOG)


def is_known_etf(canonical_symbol: str) -> bool:
    """Return True only for a reviewed ETF identity in the explicit catalog."""
    return str(canonical_symbol or "").strip().upper() in KNOWN_ETF_SYMBOLS


def resolve_bar_instrument_meta(
    raw_symbol: str,
    market_override: Optional[str] = None,
) -> Dict[str, str]:
    """Return canonical BarIdentity instrument metadata alongside resolve_symbol_identity fields.

    Leaves ``resolve_symbol_identity``'s exact 8-key contract untouched for legacy callers.
    """
    ident = resolve_symbol_identity(raw_symbol)
    canonical = ident["canonical"]
    mkt_internal = ident["market"]
    mkt_code = _MARKET_INTERNAL_TO_CODE.get(mkt_internal, "US")
    if market_override and str(market_override).strip():
        mapped = _MARKET_OVERRIDE_MAP.get(str(market_override).strip().upper())
        if mapped:
            mkt_code = mapped

    if canonical.startswith("^"):
        venue, asset_type = "INDEX", "index"
    elif "=" in canonical:
        venue, asset_type = "CME", "futures"
    elif mkt_internal == "crypto" or mkt_code == "CRYPTO":
        venue, asset_type = "OKX", "crypto"
    elif mkt_internal == "hk_equity" or mkt_code == "HK":
        venue, asset_type = "HKEX", "equity"
    elif mkt_internal == "a_share" or mkt_code == "CN":
        if canonical.endswith(".SH"):
            venue = "SSE"
        elif canonical.endswith(".SZ"):
            venue = "SZSE"
        elif canonical.endswith(".BJ"):
            venue = "BSE"
        else:
            venue = "SSE"
        asset_type = "equity"
    else:
        venue, asset_type = "NMS", "equity"
    if is_known_etf(canonical):
        asset_type = "etf"

    instrument_id = f"{mkt_code}:{venue}:{canonical}"
    return {
        **ident,
        "market_code": mkt_code,
        "venue": venue,
        "asset_type": asset_type,
        "instrument_id": instrument_id,
        "quote_currency": ident["currency"],
        "exchange_timezone": ident["timezone"],
    }



# ---------------------------------------------------------------------------
# QP-003 标的身份与支持状态分类
# ---------------------------------------------------------------------------

#: 已知的境外交易所后缀。历史上这些代码会被当作美股解析（例如 VOD.L -> US），
#: 属于「静默错误归入 US」，会去请求根本不存在的美股行情，必须显式拒绝。
_FOREIGN_SUFFIX_VENUES: Dict[str, Dict[str, str]] = {
    ".L": {"market_code": "UK", "venue": "LSE", "currency": "GBP", "timezone": "Europe/London", "label_zh": "英国"},
    ".DE": {"market_code": "DE", "venue": "XETRA", "currency": "EUR", "timezone": "Europe/Berlin", "label_zh": "德国"},
    ".F": {"market_code": "DE", "venue": "FSE", "currency": "EUR", "timezone": "Europe/Berlin", "label_zh": "德国"},
    ".PA": {"market_code": "FR", "venue": "EPA", "currency": "EUR", "timezone": "Europe/Paris", "label_zh": "法国"},
    ".AS": {"market_code": "NL", "venue": "AMS", "currency": "EUR", "timezone": "Europe/Amsterdam", "label_zh": "荷兰"},
    ".SW": {"market_code": "CH", "venue": "SIX", "currency": "CHF", "timezone": "Europe/Zurich", "label_zh": "瑞士"},
    ".TO": {"market_code": "CA", "venue": "TSX", "currency": "CAD", "timezone": "America/Toronto", "label_zh": "加拿大"},
    ".AX": {"market_code": "AU", "venue": "ASX", "currency": "AUD", "timezone": "Australia/Sydney", "label_zh": "澳大利亚"},
    ".SI": {"market_code": "SG", "venue": "SGX", "currency": "SGD", "timezone": "Asia/Singapore", "label_zh": "新加坡"},
    ".NS": {"market_code": "IN", "venue": "NSE", "currency": "INR", "timezone": "Asia/Kolkata", "label_zh": "印度"},
    ".BO": {"market_code": "IN", "venue": "BSE_IN", "currency": "INR", "timezone": "Asia/Kolkata", "label_zh": "印度"},
}

#: 原表用「市场标签后缀」表示上市地（.UK/.AU/.DE/.JP/.NA/.HAS），与交易所后缀不同，
#: 必须同样显式归类，否则会被当作美股代码。
_MARKET_LABEL_VENUES: Dict[str, Dict[str, str]] = {
    ".UK": {"market_code": "UK", "venue": "LSE", "currency": "GBP", "timezone": "Europe/London", "label_zh": "英国"},
    ".AU": {"market_code": "AU", "venue": "ASX", "currency": "AUD", "timezone": "Australia/Sydney", "label_zh": "澳大利亚"},
    ".JP": {"market_code": "JP", "venue": "TSE", "currency": "JPY", "timezone": "Asia/Tokyo", "label_zh": "日本"},
}

_SOURCE_MARKET_LABELS: Dict[str, str] = {
    "UK": "英国", "DE": "德国", "AU": "澳大利亚", "JP": "日本", "FR": "法国",
    "NL": "荷兰", "CH": "瑞士", "CA": "加拿大", "SG": "新加坡", "IN": "印度",
}

#: 待核验后缀：原表出现但无法确认上市地与代码规则，不能猜测。
_UNRESOLVED_SUFFIXES = {".NA": "原始后缀 NA 无法确认上市地与代码规则"}

_OCC_OPTION_RE = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{5,8}$")
_JAPAN_NUMERIC_RE = re.compile(r"^\d{4}\.T$")
_INDEX_LABEL_RE = re.compile(r"^\.[A-Z]{1,6}(\.US)?$")

SUPPORT_SUPPORTED = "supported"
SUPPORT_NEEDS_MARKET = "needs_market_support"
SUPPORT_NEEDS_OPTION = "needs_option_support"
SUPPORT_UNSUPPORTED = "unsupported"
SUPPORT_UNRESOLVED = "unresolved"
SUPPORT_INVALID = "invalid"


def classify_instrument(raw_symbol: str, source_market: Optional[str] = None) -> Dict[str, str]:
    """Classify one symbol into identity + instrument type + support status.

    This is the single gate used by import, search and quote routing: a symbol that
    reports ``support_status != "supported"`` must never be turned into a quote
    request.  Unlike :func:`resolve_symbol_identity` it never raises and it never
    silently labels a foreign or non-equity instrument as a US equity.

    Returned keys: ``input``, ``canonical``, ``identity_key``, ``market_code``,
    ``venue``, ``currency``, ``timezone``, ``instrument_type``,
    ``support_status``, ``reason_zh``.
    """
    text = str(raw_symbol or "").strip()
    bare = text.upper()
    if source_market:
        bare = bare.upper()

    def _result(**over: str) -> Dict[str, str]:
        base = {
            "input": text,
            "canonical": bare,
            "identity_key": "",
            "market_code": "UNKNOWN",
            "venue": "UNKNOWN",
            "currency": "",
            "timezone": "",
            "instrument_type": "unknown",
            "support_status": SUPPORT_UNRESOLVED,
            "reason_zh": "",
        }
        base.update(over)
        if not base["identity_key"]:
            base["identity_key"] = f"{base['market_code']}:{base['canonical']}"
        return base

    if not text:
        return _result(instrument_type="unknown", support_status=SUPPORT_INVALID, reason_zh="代码为空")
    if has_disallowed_control_or_whitespace(text):
        return _result(support_status=SUPPORT_INVALID, reason_zh="含控制字符或非常规空白")

    # 1) 期权合约：OCC 风格代码，长度超过普通股票上限，必须单独识别。
    body = bare[:-3] if bare.endswith(".US") else bare
    if _OCC_OPTION_RE.match(body):
        return _result(
            instrument_type="option",
            support_status=SUPPORT_NEEDS_OPTION,
            market_code="US",
            venue="OPRA",
            currency="USD",
            timezone="America/New_York",
            reason_zh="期权合约代码，需要期权行情权限后才能启用",
        )

    # 1b) 指数引用（原表形如 .VIX.US）：只能作为行情参考，不得当作可买股票。
    if _INDEX_LABEL_RE.match(bare):
        return _result(
            instrument_type="index",
            support_status=SUPPORT_SUPPORTED,
            market_code="US",
            venue="INDEX",
            currency="USD",
            timezone="America/New_York",
            reason_zh="指数引用，仅用于行情参考，不可作为股票买入",
        )

    # 2) 源市场声明优先：原表已标明上市地时，不靠代码猜测。
    src = (source_market or "").strip().upper()
    if src in ("HAS",) or bare.endswith(".HAS"):
        pair = body[:-4] if body.endswith(".HAS") else body
        if len(pair) > 3 and pair.isalpha():
            base, quote = pair[:-3], pair[-3:]
            return _result(
                canonical=f"{base}-{quote}",
                instrument_type="crypto",
                support_status=SUPPORT_SUPPORTED,
                market_code="CRYPTO",
                venue="OKX",
                currency=quote,
                timezone="UTC",
                reason_zh="",
            )
        return _result(
            instrument_type="unknown",
            support_status=SUPPORT_UNRESOLVED,
            reason_zh="原表标记为加密，但代码不是可识别的币对",
        )
    if src in ("NA",):
        return _result(
            instrument_type="unknown",
            support_status=SUPPORT_UNRESOLVED,
            reason_zh="原表标记为待识别（NA），无法确认上市地与代码规则",
        )
    if src in _SOURCE_MARKET_LABELS:
        label = _SOURCE_MARKET_LABELS[src]
        return _result(
            instrument_type="equity",
            support_status=SUPPORT_NEEDS_MARKET,
            market_code=src,
            venue="",
            currency="",
            timezone="",
            reason_zh=f"{label}上市标的，当前仅接入美股/港股/A股/加密行情",
        )

    # 3) 市场标签后缀（.UK/.AU/.JP）：显式归类，绝不落到 US。
    for suffix, meta in _MARKET_LABEL_VENUES.items():
        if bare.endswith(suffix) and len(bare) > len(suffix):
            return _result(
                instrument_type="equity",
                support_status=SUPPORT_NEEDS_MARKET,
                **{k: meta[k] for k in ("market_code", "venue", "currency", "timezone")},
                reason_zh=f"{meta['label_zh']}上市标的，当前仅接入美股/港股/A股/加密行情",
            )

    # 4) 境外交易所后缀：显式归类，绝不落到 US。
    for suffix, meta in _FOREIGN_SUFFIX_VENUES.items():
        if bare.endswith(suffix) and len(bare) > len(suffix):
            return _result(
                instrument_type="equity",
                support_status=SUPPORT_NEEDS_MARKET,
                **{k: meta[k] for k in ("market_code", "venue", "currency", "timezone")},
                reason_zh=f"{meta['label_zh']}上市标的，当前仅接入美股/港股/A股/加密行情",
            )

    for suffix, reason in _UNRESOLVED_SUFFIXES.items():
        if bare.endswith(suffix) and len(bare) > len(suffix):
            return _result(
                instrument_type="unknown",
                support_status=SUPPORT_UNRESOLVED,
                reason_zh=reason,
            )

    # 3) 日本：只有「4 位数字 + .T」才是东证代码，避免误伤美股点号后缀。
    if _JAPAN_NUMERIC_RE.match(bare):
        return _result(
            instrument_type="equity",
            support_status=SUPPORT_NEEDS_MARKET,
            market_code="JP",
            venue="TSE",
            currency="JPY",
            timezone="Asia/Tokyo",
            reason_zh="日本上市标的，当前仅接入美股/港股/A股/加密行情",
        )

    # 4) 其余交给既有规范化逻辑；成功即视为已接入市场。
    try:
        ident = resolve_symbol_identity(text)
    except InvalidSymbolError as exc:
        return _result(support_status=SUPPORT_INVALID, reason_zh=str(exc)[:120])

    canonical = ident["canonical"]
    market = ident["market"]
    if canonical.startswith("^"):
        instrument_type = "index"
    elif "=" in canonical:
        return _result(
            canonical=canonical,
            instrument_type="futures",
            support_status=SUPPORT_UNSUPPORTED,
            market_code=_MARKET_INTERNAL_TO_CODE.get(market, "US"),
            venue=default_exchange_for(ident),
            currency=ident["currency"],
            timezone=ident["timezone"],
            reason_zh="期货合约仅用于内部市场参考，不开放普通行情或 K 线接口",
        )
    elif is_known_etf(canonical):
        instrument_type = "etf"
    elif market == "crypto":
        instrument_type = "crypto"
    elif market == "us_equity":
        instrument_type = "equity"
    else:
        instrument_type = "equity"
    return _result(
        canonical=canonical,
        instrument_type=instrument_type,
        support_status=SUPPORT_SUPPORTED,
        market_code=_MARKET_INTERNAL_TO_CODE.get(market, "US"),
        venue=default_exchange_for(ident),
        currency=ident["currency"],
        timezone=ident["timezone"],
        reason_zh="",
    )
