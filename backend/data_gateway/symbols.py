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

