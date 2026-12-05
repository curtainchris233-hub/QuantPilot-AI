"""Multi-Source Market News & Watchlist Intelligence Feed Service.

Fetches financial headlines through policy-gated adapters using:
1. `yfinance.Ticker.news` (handling both yfinance 1.x nested `content` schema
   and legacy flat schema).
2. Yahoo Finance RSS (`feeds.finance.yahoo.com`) via stdlib `xml.etree.ElementTree`.
3. Public Chinese/HK financial RSS feeds (Google News Finance zh-CN / zh-HK) for
   HK & A-Share headlines.

Enforces strict data-honesty guarantees:
- Zero fabricated or placeholder headlines when upstream feeds fail.
- Persists fetched headlines in `market_news_items`, but only serves that cache
  when every relevant provider still passes the authorization policy.
- Cold DB + total upstream failure returns `items=[]`, `quality_status="UNAVAILABLE"`,
  and explicit `source_errors`.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Sequence, Set
from urllib.parse import quote_plus

import httpx

from data_gateway.access_policy import AccessOperation, SourceAccessDenied
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.source_guard import evaluate_provider_access, provider_authorization_summary
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables
from intelligence.workbench_service import get_public_watchlist, _load_holding_map, get_watchlist
from models.intelligence import MarketNewsItem

logger = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_TICKER_TOKEN_RE = re.compile(r"\b([A-Z]{2,5}(?:\.[A-Z])?|\d{4}\.HK|\d{6}\.(?:SH|SZ|BJ))\b")

_NEWS_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

_NEWS_PROVIDER_MARKETS = {
    "yfinance_news": "US",
    "yahoo_rss": "US",
    "google_news_rss": "MACRO",
}


def _network_decision(provider: str):
    return evaluate_provider_access(
        provider,
        market=_NEWS_PROVIDER_MARKETS[provider],
        capability_kind="news",
    )


def _public_display_decision(provider: str):
    return evaluate_provider_access(
        provider,
        market=_NEWS_PROVIDER_MARKETS[provider],
        capability_kind="news",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
    )


def _authorization_context(public_only: bool) -> Dict[str, Any]:
    rows: Dict[str, Dict[str, Any]] = {}
    statuses: List[str] = []
    for provider in _NEWS_PROVIDER_MARKETS:
        display = _public_display_decision(provider)
        network = _network_decision(provider)
        summary = provider_authorization_summary(provider)
        status = str(display.data_authorization or summary["authorization_status"])
        statuses.append(status)
        rows[provider] = {
            "authorization_status": status,
            "authorization_label_zh": summary["authorization_label_zh"],
            "authorization_note_zh": summary["authorization_note_zh"],
            "public_display_allowed": bool(display.allowed),
            "network_allowed": bool(network.allowed),
            "request_allowed": bool(display.allowed) if public_only else bool(network.allowed),
        }
    if "PROHIBITED" in statuses:
        overall_status = "PROHIBITED"
    elif "UNREGISTERED" in statuses:
        overall_status = "UNREGISTERED"
    elif statuses and all(status == "NOT_VERIFIED" for status in statuses):
        overall_status = "NOT_VERIFIED"
    else:
        overall_status = statuses[0] if statuses else "UNREGISTERED"
    signature = "|".join(
        f"{provider}:{int(row['request_allowed'])}:{row['authorization_status']}"
        for provider, row in rows.items()
    )
    return {
        "rows": rows,
        "authorization_status": overall_status,
        "public_display_allowed": all(
            row["public_display_allowed"] for row in rows.values()
        ),
        "signature": signature,
        "network_blocked": any(
            not row["network_allowed"] for row in rows.values()
        ),
        "fetch_blocked": any(
            not row["request_allowed"] for row in rows.values()
        ),
    }


def _require_news_network(provider: str) -> None:
    decision = _network_decision(provider)
    if not decision.allowed:
        raise SourceAccessDenied(decision)

_CATEGORY_RULES = [
    (
        "财报业绩",
        (
            "earnings", "revenue", "eps", "quarter", "q1", "q2", "q3", "q4",
            "guidance", "profit", "财报", "业绩", "营收", "净利", "盈利", "季报", "年报",
        ),
    ),
    (
        "宏观政策",
        (
            "fed", "fomc", "cpi", "pce", "inflation", "treasury", "yield", "rate cut",
            "rate hike", "gdp", "payroll", "tariff", "central bank", "pboc",
            "美联储", "降息", "加息", "通胀", "央行", "国债", "关税", "宏观", "非农", "利率",
        ),
    ),
    (
        "风险监管",
        (
            "lawsuit", "sec", "antitrust", "probe", "investigation", "fine", "ban",
            "sanction", "downgrade", "recall", "warning", "监管", "调查", "处罚", "下调", "诉讼", "制裁",
        ),
    ),
    (
        "并购重组",
        (
            "acquire", "acquisition", "merger", "buyout", "takeover", "spinoff", "ipo",
            "buyback", "dividend", "并购", "收购", "重组", "回购", "分红", "上市",
        ),
    ),
    (
        "行业催化",
        (
            "ai", "chip", "gpu", "semiconductor", "cloud", "ev", "launch", "upgrade",
            "partnership", "contract", "breakthrough", "芯片", "算力", "人工智能", "新能源", "发布", "合作", "订单",
        ),
    ),
]

_STOP_TICKERS = {
    "US", "UK", "EU", "CN", "HK", "AI", "CEO", "CFO", "IPO", "SEC", "FED",
    "GDP", "CPI", "PCE", "ETF", "USD", "CNY", "HKD", "NYSE", "THE", "FOR",
    "AND", "ARE", "NEW", "TOP", "ALL", "NOW", "HOW", "WHY", "BIG", "LOW",
    "HIGH", "BUY", "SELL", "HOLD", "EPS", "YOY", "QOQ", "FOMC", "ECB", "BOJ",
}


def _clean_text(raw: Any, max_len: int = 420) -> str:
    if not raw:
        return ""
    text = html.unescape(str(raw))
    text = _HTML_TAG_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def _parse_datetime_utc(raw: Any) -> datetime:
    """Parse unix timestamps, ISO-8601 strings, or RFC-2822 RSS dates to aware UTC."""
    if raw is None:
        return datetime.now(timezone.utc)
    if isinstance(raw, (int, float)) and raw > 1_000_000_000:
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return datetime.now(timezone.utc)
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return datetime.now(timezone.utc)
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
        try:
            dt = parsedate_to_datetime(s)
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pass
    return datetime.now(timezone.utc)


def _classify_category(title: str, summary: str) -> str:
    hay = f"{title} {summary}".lower()
    for cat, keywords in _CATEGORY_RULES:
        if any(kw in hay for kw in keywords):
            return cat
    return "市场动态"


def _make_news_id(url: str, source: str, title: str, published_at: datetime) -> str:
    key_src = (
        url.strip().lower()
        if url and url.strip().startswith(("http://", "https://"))
        else f"{source.strip().lower()}|{title.strip().lower()}|{published_at.strftime('%Y-%m-%d')}"
    )
    return hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16]


SYMBOL_ENTITY_ALIASES: Dict[str, tuple[str, ...]] = {
    "NVDA": ("nvidia", "英伟达", "geforce", "cuda", "blackwell", "hopper", "jensen huang", "黄仁勋"),
    "AAPL": ("apple", "苹果", "iphone", "ipad", "macbook", "ios", "tim cook"),
    "MSFT": ("microsoft", "微软", "azure", "copilot", "windows", "satya nadella"),
    "AMZN": ("amazon", "亚马逊", "aws", "prime video"),
    "GOOGL": ("alphabet", "google", "谷歌", "waymo", "gemini", "youtube", "deepmind"),
    "GOOG": ("alphabet", "google", "谷歌", "waymo", "gemini", "youtube"),
    "META": ("meta platforms", "facebook", "instagram", "whatsapp", "zuckerberg", "llama"),
    "TSLA": ("tesla", "特斯拉", "cybertruck", "model y", "model 3", "optimus", "elon musk", "马斯克"),
    "AMD": ("advanced micro devices", "超威", "ryzen", "epyc", "instinct", "lisa su", "苏姿丰"),
    "AVGO": ("broadcom", "博通", "vmware"),
    "TSM": ("tsmc", "taiwan semiconductor", "台积电", "cowos"),
    "ASML": ("asml", "阿斯麦", "光刻机", "euv"),
    "MU": ("micron", "美光", "hbm3e"),
    "SMCI": ("super micro", "supermicro", "超微电脑"),
    "COST": ("costco", "开市客"),
    "NFLX": ("netflix", "奈飞", "网飞"),
    "PLTR": ("palantir",),
    "COIN": ("coinbase",),
    "QCOM": ("qualcomm", "高通", "snapdragon", "骁龙"),
    "TXN": ("texas instruments", "德州仪器"),
    "INTC": ("intel", "英特尔", "foundry"),
    "CRM": ("salesforce",),
    "UBER": ("uber", "优步"),
    "PANW": ("palo alto networks",),
    "SPY": ("s&p 500", "spdr s&p", "标普500", "标普 500"),
    "QQQ": ("nasdaq 100", "nasdaq-100", "invesco qqq", "纳指100", "纳斯达克100"),
    "DIA": ("dow jones", "道琼斯", "道指"),
    "GLD": ("gold", "spot gold", "黄金", "金价"),
    "0700.HK": ("tencent", "腾讯", "微信", "wechat", "王者荣耀"),
    "9988.HK": ("alibaba", "阿里巴巴", "阿里", "阿里云", "淘宝", "天猫", "通义"),
    "3690.HK": ("meituan", "美团"),
    "1810.HK": ("xiaomi", "小米", "雷军", "su7"),
    "0981.HK": ("smic", "中芯国际", "中芯"),
    "1211.HK": ("byd", "比亚迪"),
    "9618.HK": ("jd.com", "京东"),
    "2800.HK": ("tracker fund", "盈富基金", "恒生指数", "恒指", "hang seng"),
    "3033.HK": ("恒生科技", "hang seng tech"),
    "600519.SH": ("moutai", "kweichow moutai", "贵州茅台", "茅台"),
    "300750.SZ": ("catl", "宁德时代", "宁王"),
    "000001.SZ": ("平安银行", "ping an bank"),
    "002594.SZ": ("比亚迪", "byd"),
    "600036.SH": ("招商银行", "china merchants bank"),
    "601318.SH": ("中国平安", "ping an"),
    "000858.SZ": ("五粮液", "wuliangye"),
    "688981.SH": ("中芯国际", "smic"),
    "300308.SZ": ("中际旭创", "innolight"),
    "000300.SH": ("沪深300", "沪深 300", "csi 300"),
    "399006.SZ": ("创业板指", "创业板", "chinext"),
    "BTC-USDT": ("bitcoin", "btc", "比特币"),
    "ETH-USDT": ("ethereum", "eth", "以太坊"),
    "SOL-USDT": ("solana", "sol", "索拉纳"),
}


def _text_mentions_symbol_or_entity(symbol: str, text: str) -> bool:
    """Strict word-boundary ticker or explicit company/product entity check (prevents 'MU' matching 'community')."""
    if not text or not symbol:
        return False
    canon = symbol.strip().upper()
    upper_text = text.upper()
    lower_text = text.lower()

    # Exact word-boundary check for ticker code (and numeric HK/CN code)
    escaped = re.escape(canon)
    if re.search(rf"(?<![A-Z0-9]){escaped}(?![A-Z0-9])", upper_text):
        return True
    if canon.endswith((".SH", ".SZ", ".BJ")) and len(canon) >= 9:
        code6 = canon[:6]
        if re.search(rf"(?<![0-9]){re.escape(code6)}(?![0-9])", upper_text):
            return True
    if canon.endswith("-USDT") or canon.endswith("-USD"):
        base_coin = canon.split("-")[0]
        if len(base_coin) >= 3 and re.search(rf"(?<![A-Z0-9]){re.escape(base_coin)}(?![A-Z0-9])", upper_text):
            return True

    for alias in SYMBOL_ENTITY_ALIASES.get(canon, ()):
        a_low = alias.lower()
        if a_low.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(a_low)}(?![a-z0-9])", lower_text):
                return True
        else:
            if a_low in lower_text:
                return True
    return False


_ENTITY_DISAMBIGUATION_EXCLUSIONS: Dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # (unrelated_primary_entity_terms, required_direct_terms_to_allow_match)
    # Prevents Elon Musk SpaceX/Starship/xAI stories from falsely matching TSLA!
    "TSLA": (
        ("spacex", "starlink", "starship", "xai", "boring company", "neuralink"),
        ("tesla", "tsla", "特斯拉", "cybertruck", "model y", "model 3", "model s", "model x", "optimus"),
    ),
}


def _is_disambiguated_false_positive(symbol: str, text: str) -> bool:
    """Block known entity-collision false positives (e.g. SpaceX->TSLA) (`A64`)."""
    canon = (symbol or "").strip().upper()
    rule = _ENTITY_DISAMBIGUATION_EXCLUSIONS.get(canon)
    if not rule or not text:
        return False
    unrelated_terms, required_terms = rule
    low = text.lower()
    if any(u in low for u in unrelated_terms) and not any(r in low for r in required_terms):
        return True
    return False


def classify_symbol_relation(
    symbol: str,
    title: str,
    summary: str,
    related_symbols: Sequence[str] = (),
) -> tuple[str, str]:
    """Return ``(relation_type, reason_zh)`` for ``symbol`` against a news item (P0-07 / I10)."""
    combined = f"{title} {summary}"
    if _is_disambiguated_false_positive(symbol, combined):
        return "UNVERIFIED", f"主体消歧拦截：文章主体并非 {symbol} 本身，避免张冠李戴"
    if _text_mentions_symbol_or_entity(symbol, title):
        return "DIRECT_ENTITY", f"标题直接提及 {symbol} 或公司核心主体"
    if _text_mentions_symbol_or_entity(symbol, summary):
        return "DIRECT_SUMMARY", f"正文摘要提及 {symbol} 或公司业务主体"
    rel_clean = [str(s).strip().upper() for s in related_symbols if s]
    if symbol.upper() in rel_clean and len(rel_clean) <= 4:
        return "SECTOR_INDIRECT", f"上游资讯源标注同业/产业链关联（未在标题直接点名 {symbol}）"
    return "UNVERIFIED", f"未检出与 {symbol} 的直接实体证据"


_TITLE_SUFFIX_RE = re.compile(r"\s*[-|—–]\s*[A-Za-z0-9\s.&'\u4e00-\u9fff]{2,40}$")
_TOKEN_SPLIT_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")


def _title_tokens(title: str) -> Set[str]:
    cleaned = _TITLE_SUFFIX_RE.sub("", (title or "").strip()).lower()
    raw_tokens = _TOKEN_SPLIT_RE.findall(cleaned)
    tokens: Set[str] = set()
    for tok in raw_tokens:
        if tok.isascii():
            if len(tok) >= 2:
                tokens.add(tok)
        else:
            # CJK character bigrams for robust Chinese headline clustering
            if len(tok) <= 2:
                tokens.add(tok)
            else:
                for i in range(len(tok) - 1):
                    tokens.add(tok[i : i + 2])
    return tokens


def cluster_news_items(items: Sequence[Dict[str, Any]], *, similarity_threshold: float = 0.62) -> List[Dict[str, Any]]:
    """Collapse syndicated/duplicate headlines into single event clusters while preserving source links (`I10`)."""
    clusters: List[Dict[str, Any]] = []
    cluster_token_sets: List[Set[str]] = []

    for raw in items:
        it = dict(raw)
        toks = _title_tokens(str(it.get("title") or ""))
        matched_idx: Optional[int] = None
        if toks:
            for idx, c_toks in enumerate(cluster_token_sets):
                if not c_toks:
                    continue
                inter = len(toks & c_toks)
                union = len(toks | c_toks)
                if union > 0 and (inter / union) >= similarity_threshold:
                    matched_idx = idx
                    break

        if matched_idx is not None:
            rep = clusters[matched_idx]
            rep["cluster_size"] = int(rep.get("cluster_size") or 1) + 1
            src = str(it.get("source") or "").strip()
            other_sources = list(rep.get("other_sources") or [])
            if src and src != rep.get("source") and src not in other_sources:
                other_sources.append(src)
            rep["other_sources"] = other_sources[:6]
            # Merge verified symbol tags without duplicates
            merged_syms = list(dict.fromkeys([*(rep.get("symbols") or []), *(it.get("symbols") or [])]))[:6]
            rep["symbols"] = merged_syms
            rep["cluster_note_zh"] = f"已自动合并 {rep['cluster_size']} 条同事件转载报道"
        else:
            rel_type = str(it.get("relation_type") or "")
            if rel_type in ("DIRECT_ENTITY", "DIRECT_SUMMARY"):
                rel_label = "直接相关"
            elif rel_type == "SECTOR_INDIRECT":
                rel_label = "产业链相关"
            else:
                rel_label = "市场动态"
            it["cluster_id"] = "cl_" + hashlib.sha256(str(it.get("news_id") or it.get("title") or "").encode("utf-8")).hexdigest()[:10]
            it["cluster_size"] = 1
            it["other_sources"] = []
            it["relevance_label_zh"] = rel_label
            clusters.append(it)
            cluster_token_sets.append(toks)
    return clusters


def _normalize_yfinance_news_item(
    raw: Dict[str, Any],
    default_symbol: str,
    default_market: str,
) -> Optional[Dict[str, Any]]:
    """Normalize yfinance 1.x nested `content` and legacy flat news dicts without false ticker stamping."""
    if not isinstance(raw, dict):
        return None

    has_explicit_pub = False
    content = raw.get("content") if isinstance(raw.get("content"), dict) else None
    if content is not None:
        title = _clean_text(content.get("title"), max_len=280)
        summary = _clean_text(content.get("summary") or content.get("description"), max_len=420)
        provider = content.get("provider") if isinstance(content.get("provider"), dict) else {}
        source = _clean_text(provider.get("displayName") or "Yahoo Finance", max_len=80) or "Yahoo Finance"
        canon_url = content.get("canonicalUrl") if isinstance(content.get("canonicalUrl"), dict) else {}
        click_url = content.get("clickThroughUrl") if isinstance(content.get("clickThroughUrl"), dict) else {}
        url = str(canon_url.get("url") or click_url.get("url") or "").strip()
        raw_pub = content.get("pubDate") or content.get("displayTime")
        has_explicit_pub = raw_pub is not None and str(raw_pub).strip() != ""
        pub_dt = _parse_datetime_utc(raw_pub)
        related_raw = content.get("relatedTickers") or raw.get("relatedTickers") or []
    else:
        title = _clean_text(raw.get("title"), max_len=280)
        summary = _clean_text(raw.get("summary") or raw.get("description"), max_len=420)
        source = _clean_text(raw.get("publisher") or "Yahoo Finance", max_len=80) or "Yahoo Finance"
        url = str(raw.get("link") or raw.get("url") or "").strip()
        raw_pub = raw.get("providerPublishTime") or raw.get("published_at")
        has_explicit_pub = raw_pub is not None and str(raw_pub).strip() != ""
        pub_dt = _parse_datetime_utc(raw_pub)
        related_raw = raw.get("relatedTickers") or []

    if not title:
        return None

    related_canon: List[str] = []
    if isinstance(related_raw, list):
        for tk in related_raw:
            if not isinstance(tk, str):
                continue
            try:
                canon = resolve_symbol_identity(tk)["canonical"]
                if canon not in related_canon:
                    related_canon.append(canon)
            except InvalidSymbolError:
                continue

    # P0-07: NEVER blindly stamp `default_symbol` on unrelated general-market stories (e.g. PacSun on NVDA)!
    symbols: List[str] = []
    def_rel, _ = classify_symbol_relation(default_symbol, title, summary, related_canon)
    if def_rel != "UNVERIFIED":
        symbols.append(default_symbol)

    for rc in related_canon:
        if rc in symbols:
            continue
        rc_rel, _ = classify_symbol_relation(rc, title, summary, related_canon)
        if rc_rel in ("DIRECT_ENTITY", "DIRECT_SUMMARY") or (rc_rel == "SECTOR_INDIRECT" and len(related_canon) <= 4):
            symbols.append(rc)

    inferred_market = default_market
    if not symbols:
        inferred_market = "macro" if _classify_category(title, summary) == "宏观政策" else default_market
    elif any(s.endswith(".HK") for s in symbols):
        inferred_market = "hk_equity"
    elif any(s.endswith((".SH", ".SZ", ".BJ")) for s in symbols):
        inferred_market = "a_share"

    return {
        "news_id": _make_news_id(url, source, title, pub_dt),
        "title": title,
        "summary": summary,
        "url": url if url.startswith(("http://", "https://")) else None,
        "source": source,
        "market": inferred_market,
        "category": _classify_category(title, summary),
        "symbols": symbols[:6],
        "published_at": pub_dt,
        "has_explicit_published_at": has_explicit_pub,
    }


def _parse_rss_xml(
    xml_bytes: bytes,
    default_source: str,
    default_market: str,
    seed_symbols: Sequence[str] = (),
    known_symbols: Set[str] = frozenset(),
) -> List[Dict[str, Any]]:
    """Parse standard RSS 2.0 XML using stdlib ElementTree safely with word-boundary entity matching."""
    items: List[Dict[str, Any]] = []
    if not xml_bytes:
        return items
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid RSS XML: {exc}") from exc

    candidate_pool = set(known_symbols) | set(SYMBOL_ENTITY_ALIASES.keys())

    for node in root.findall(".//item"):
        title = _clean_text(node.findtext("title"), max_len=280)
        if not title:
            continue
        link = (node.findtext("link") or "").strip()
        desc = _clean_text(node.findtext("description"), max_len=420)
        raw_pub = node.findtext("pubDate")
        has_explicit_pub = bool(raw_pub and raw_pub.strip())
        pub_dt = _parse_datetime_utc(raw_pub)
        src_el = node.find("source")
        source = _clean_text(src_el.text if src_el is not None and src_el.text else default_source, max_len=80) or default_source

        matched: List[str] = []
        for s_seed in seed_symbols:
            if _text_mentions_symbol_or_entity(s_seed, f"{title} {desc}") and s_seed not in matched:
                matched.append(s_seed)
        for sym in candidate_pool:
            if sym not in matched and _text_mentions_symbol_or_entity(sym, f"{title} {desc}"):
                matched.append(sym)
        for token in _TICKER_TOKEN_RE.findall(title):
            if token in _STOP_TICKERS:
                continue
            if token in known_symbols and token not in matched:
                matched.append(token)

        item_market = default_market
        if default_market == "us_equity" and matched:
            if all(s.endswith(".HK") for s in matched):
                item_market = "hk_equity"
            elif all(s.endswith((".SH", ".SZ", ".BJ")) for s in matched):
                item_market = "a_share"

        items.append(
            {
                "news_id": _make_news_id(link, source, title, pub_dt),
                "title": title,
                "summary": desc if desc and desc != title else "",
                "url": link if link.startswith(("http://", "https://")) else None,
                "source": source,
                "market": item_market,
                "category": _classify_category(title, desc),
                "symbols": matched[:6],
                "published_at": pub_dt,
                "has_explicit_published_at": has_explicit_pub,
            }
        )
    return items


# ------------------------------------------------------------------
# Thin mockable external news provider seams
# ------------------------------------------------------------------
def _fetch_yfinance_news_for_symbol(ident: Dict[str, str], limit: int = 8) -> List[Dict[str, Any]]:
    _require_news_network("yfinance_news")
    import yfinance as yf

    ticker = yf.Ticker(ident["yahoo"])
    raw_items = getattr(ticker, "news", None) or []
    out: List[Dict[str, Any]] = []
    for raw in raw_items[:limit]:
        norm = _normalize_yfinance_news_item(raw, ident["canonical"], ident["market"])
        if norm:
            out.append(norm)
    return out


def _fetch_yahoo_rss_news(yahoo_symbols: Sequence[str], known_symbols: Set[str]) -> List[Dict[str, Any]]:
    if not yahoo_symbols:
        return []
    _require_news_network("yahoo_rss")
    joined = ",".join(yahoo_symbols[:10])
    all_hk = all(str(s).upper().endswith(".HK") for s in yahoo_symbols)
    region_qs = "region=HK&lang=zh-Hant-HK" if all_hk else "region=US&lang=en-US"
    def_mkt = "hk_equity" if all_hk else "us_equity"
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(joined)}&{region_qs}"
    resp = httpx.get(url, headers=_NEWS_HTTP_HEADERS, timeout=6.0, follow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo RSS HTTP {resp.status_code}")
    return _parse_rss_xml(
        resp.content,
        default_source="Yahoo Finance HK RSS" if all_hk else "Yahoo Finance RSS",
        default_market=def_mkt,
        known_symbols=known_symbols,
    )


def _fetch_cn_hk_rss_news(known_symbols: Set[str]) -> List[Dict[str, Any]]:
    """Fetch public Chinese financial headlines covering HK & A-Share + macro."""
    _require_news_network("google_news_rss")
    feeds = [
        (
            "https://news.google.com/rss/search?q=%E6%B8%AF%E8%82%A1+OR+%E6%81%92%E7%94%9F%E6%8C%87%E6%95%B0+OR+%E8%85%BE%E8%AE%AF+OR+%E9%98%BF%E9%87%8C%E5%B7%B4%E5%B7%B4&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
            "中文财经(港股)",
            "hk_equity",
        ),
        (
            "https://news.google.com/rss/search?q=A%E8%82%A1+OR+%E6%B2%AA%E6%B7%B1300+OR+%E5%88%9B%E4%B8%9A%E6%9D%BF+OR+%E8%B4%B5%E5%B7%9E%E8%8C%85%E5%8F%B0&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
            "中文财经(A股)",
            "a_share",
        ),
        (
            "https://news.google.com/rss/search?q=%E7%BE%8E%E8%81%94%E5%82%A8+OR+%E7%BE%8E%E5%80%BA+OR+%E9%BB%84%E9%87%91+OR+%E7%BE%8E%E8%82%A1&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
            "中文宏观快讯",
            "macro",
        ),
    ]
    collected: List[Dict[str, Any]] = []
    errors: List[str] = []
    for feed_url, src_name, market_tag in feeds:
        try:
            resp = httpx.get(feed_url, headers=_NEWS_HTTP_HEADERS, timeout=5.0, follow_redirects=True)
            if resp.status_code != 200:
                errors.append(f"{src_name}: HTTP {resp.status_code}")
                continue
            parsed = _parse_rss_xml(
                resp.content,
                default_source=src_name,
                default_market=market_tag,
                known_symbols=known_symbols,
            )
            collected.extend(parsed[:8])
        except Exception as exc:
            errors.append(f"{src_name}: {type(exc).__name__}")
    if not collected and errors:
        raise RuntimeError("; ".join(errors))
    return collected


# ------------------------------------------------------------------
# Persistence helpers
# ------------------------------------------------------------------
def _persist_news_items(items: List[Dict[str, Any]]) -> None:
    if not items:
        return
    ensure_intelligence_tables()
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    db = SessionLocal()
    try:
        for it in items:
            pub = it["published_at"]
            pub_naive = (
                pub.astimezone(timezone.utc).replace(tzinfo=None)
                if isinstance(pub, datetime) and pub.tzinfo is not None
                else (pub if isinstance(pub, datetime) else now_naive)
            )
            rec = db.query(MarketNewsItem).filter_by(news_id=it["news_id"]).first()
            syms_json = json.dumps(it.get("symbols") or [], ensure_ascii=False)
            if rec is None:
                db.add(
                    MarketNewsItem(
                        news_id=it["news_id"],
                        title=it["title"],
                        summary=it.get("summary") or "",
                        url=it.get("url"),
                        source=it.get("source") or "unknown",
                        market=it.get("market") or "macro",
                        category=it.get("category") or "市场动态",
                        symbols_json=syms_json,
                        published_at=pub_naive,
                        fetched_at=now_naive,
                    )
                )
            else:
                # Merge newly discovered symbol associations without overwriting valid fields
                try:
                    existing_syms = json.loads(rec.symbols_json or "[]")
                except json.JSONDecodeError:
                    existing_syms = []
                merged = list(dict.fromkeys([*(existing_syms or []), *(it.get("symbols") or [])]))[:8]
                rec.symbols_json = json.dumps(merged, ensure_ascii=False)
                rec.fetched_at = now_naive
                if not rec.summary and it.get("summary"):
                    rec.summary = it["summary"]
        db.commit()
    except Exception as exc:
        logger.warning("Failed to persist market news items: %s", exc)
        db.rollback()
    finally:
        db.close()


def _load_recent_news_from_db(limit: int = 80) -> List[Dict[str, Any]]:
    ensure_intelligence_tables()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).replace(tzinfo=None)
    db = SessionLocal()
    try:
        rows = (
            db.query(MarketNewsItem)
            .filter(MarketNewsItem.published_at >= cutoff)
            .order_by(MarketNewsItem.published_at.desc())
            .limit(limit)
            .all()
        )
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                syms = json.loads(r.symbols_json or "[]")
            except json.JSONDecodeError:
                syms = []
            out.append(
                {
                    "news_id": r.news_id,
                    "title": r.title,
                    "summary": r.summary or "",
                    "url": r.url,
                    "source": r.source,
                    "market": r.market,
                    "category": r.category,
                    "symbols": syms if isinstance(syms, list) else [],
                    "published_at": r.published_at.replace(tzinfo=timezone.utc)
                    if r.published_at
                    else datetime.now(timezone.utc),
                    "fetched_at": r.fetched_at.replace(tzinfo=timezone.utc)
                    if r.fetched_at
                    else datetime.now(timezone.utc),
                }
            )
        return out
    finally:
        db.close()


_BULLISH_TERMS = (
    "beat", "beats", "surge", "surges", "rally", "rallies", "jump", "soar", "upgrade",
    "upgrades", "outperform", "buyback", "record revenue", "record profit", "breakthrough",
    "rate cut", "raises guidance", "raised guidance", "strong demand", "partnership",
    "approval", "dividend hike", "超预期", "大涨", "飙升", "上调", "突破", "回购",
    "盈利增长", "净利增", "降息", "利好", "创历史新高", "签约", "大单", "放量上涨",
)

_BEARISH_TERMS = (
    "miss", "misses", "plunge", "plunges", "slump", "tumble", "drop", "downgrade",
    "downgrades", "underperform", "lawsuit", "antitrust", "probe", "investigation",
    "fine", "penalty", "sanction", "ban", "recall", "warning", "cuts guidance",
    "cut guidance", "layoff", "tariff", "default", "bankruptcy", "rate hike",
    "下调", "暴跌", "大跌", "亏损", "诉讼", "处罚", "调查", "制裁", "减持",
    "不及预期", "预警", "加息", "关税", "风险警示", "违约", "承压",
)

_HIGH_IMPACT_CATEGORIES = frozenset({"财报业绩", "宏观政策", "风险监管", "并购重组"})


def score_news_item(
    item: Dict[str, Any],
    watchlist_set: Set[str],
    holding_set: Set[str],
    target_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute transparent deterministic 1..10 relevance score, relation type, reason & directional sentiment (P0-07)."""
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    category = str(item.get("category") or "市场动态")
    syms = list(dict.fromkeys(item.get("symbols") or []))
    hay = f"{title} {summary}".lower()

    recency_bonus = 0
    pub = item.get("published_at")
    if isinstance(pub, datetime) and item.get("has_explicit_published_at", True):
        pub_utc = pub.astimezone(timezone.utc) if pub.tzinfo else pub.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - pub_utc).total_seconds() / 3600.0
        if age_hours <= 6.0:
            recency_bonus = 1

    cat_bonus = 1 if category in _HIGH_IMPACT_CATEGORIES else 0

    bull_hits = sum(1 for kw in _BULLISH_TERMS if kw in hay)
    bear_hits = sum(1 for kw in _BEARISH_TERMS if kw in hay)
    sent_bonus = 0
    if bull_hits > bear_hits:
        sentiment = "BULLISH"
        sentiment_label_zh = "偏多催化"
        sent_bonus = 1 if bull_hits >= 2 else 0
    elif bear_hits > bull_hits:
        sentiment = "BEARISH"
        sentiment_label_zh = "偏空风险"
        sent_bonus = 1 if bear_hits >= 2 else 0
    else:
        sentiment = "NEUTRAL"
        sentiment_label_zh = "中性动态"

    if target_symbol:
        rel_type, rel_reason = classify_symbol_relation(target_symbol, title, summary, syms)
        if rel_type == "DIRECT_ENTITY":
            score = min(10, 7 + cat_bonus + recency_bonus + sent_bonus)
            rel_label = "直接涉及标的"
        elif rel_type == "DIRECT_SUMMARY":
            score = min(8, 6 + cat_bonus + recency_bonus)
            rel_label = "直接涉及标的"
        elif rel_type == "SECTOR_INDIRECT":
            # Hard cap <= 4/10 when target symbol/company is absent from both title & summary!
            score = min(4, 3 + cat_bonus)
            rel_label = "行业/产业链关联"
        else:
            score = 2
            rel_label = "关联未确认"
    else:
        # Broad / multi-symbol feed scoring
        direct_syms = [s for s in syms if _text_mentions_symbol_or_entity(s, title) or _text_mentions_symbol_or_entity(s, summary)]
        if direct_syms:
            rel_type = "DIRECT_ENTITY"
            rel_label = "直接涉及标的"
            rel_reason = f"正文/标题直接涉及 {', '.join(direct_syms[:2])}"
            score = 5 + cat_bonus + recency_bonus + sent_bonus
            if any(s in holding_set for s in direct_syms):
                score += 2
            elif any(s in watchlist_set for s in direct_syms):
                score += 2
            score = min(10, score)
        elif syms:
            rel_type = "SECTOR_INDIRECT"
            rel_label = "行业/产业链关联"
            rel_reason = f"上游资讯源关联 {', '.join(syms[:2])}（非标题主体）"
            watch_bonus = 2 if any(s in holding_set or s in watchlist_set for s in syms) else 0
            score = min(8, 3 + cat_bonus + recency_bonus + sent_bonus + watch_bonus)
        elif category == "宏观政策" or item.get("market") == "macro":
            rel_type = "MACRO_BACKGROUND"
            rel_label = "宏观背景"
            rel_reason = "全球宏观利率、流动性或政策动态"
            score = min(7, 5 + recency_bonus + sent_bonus)
        else:
            rel_type = "MACRO_BACKGROUND"
            rel_label = "市场背景"
            rel_reason = "全市场综合资讯（未绑定单一公司）"
            score = min(5, 3 + cat_bonus + recency_bonus)

    return {
        "relevance_score": max(1, min(10, int(score))),
        "relation_type": rel_type,
        "relation_label_zh": rel_label,
        "relevance_reason_zh": rel_reason,
        "sentiment": sentiment,
        "sentiment_label_zh": sentiment_label_zh,
    }


def _serialize_news_item(
    item: Dict[str, Any],
    watchlist_set: Set[str],
    holding_set: Set[str],
    target_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    raw_syms = list(dict.fromkeys(item.get("symbols") or []))
    title_s = str(item.get("title") or "")
    summary_s = str(item.get("summary") or "")
    # Scrub legacy polluted DB tags where a symbol was stamped without entity/related verification
    verified_syms = [
        s for s in raw_syms
        if classify_symbol_relation(s, title_s, summary_s, raw_syms)[0] != "UNVERIFIED"
    ]
    pub = item["published_at"]
    pub_iso = pub.astimezone(timezone.utc).isoformat() if isinstance(pub, datetime) else str(pub)
    clean_item = {**item, "symbols": verified_syms}
    scored = score_news_item(clean_item, watchlist_set, holding_set, target_symbol=target_symbol)
    return {
        "news_id": item["news_id"],
        "title": title_s,
        "summary": summary_s,
        "url": item.get("url"),
        "source": item.get("source") or "unknown",
        "market": item.get("market") or "macro",
        "category": item.get("category") or "市场动态",
        "affected_symbols": verified_syms,
        "in_watchlist": any(s in watchlist_set for s in verified_syms),
        "in_portfolio": any(s in holding_set for s in verified_syms),
        "published_at": pub_iso,
        "relevance_score": scored["relevance_score"],
        "relation_type": scored["relation_type"],
        "relation_label_zh": scored["relation_label_zh"],
        "relevance_reason_zh": scored["relevance_reason_zh"],
        "sentiment": scored["sentiment"],
        "sentiment_label_zh": scored["sentiment_label_zh"],
    }


def _summarize_feed_sentiment(serialized: List[Dict[str, Any]]) -> Dict[str, Any]:
    bull = sum(1 for x in serialized if x.get("sentiment") == "BULLISH")
    bear = sum(1 for x in serialized if x.get("sentiment") == "BEARISH")
    neut = sum(1 for x in serialized if x.get("sentiment") == "NEUTRAL")
    avg_rel = (
        round(sum(int(x.get("relevance_score") or 5) for x in serialized) / len(serialized), 1)
        if serialized
        else 0.0
    )
    if bull == 0 and bear == 0:
        alignment = "NEUTRAL"
        alignment_label_zh = "舆情中性"
    elif bull >= bear + 2 or (bull > 0 and bear == 0):
        alignment = "BULLISH"
        alignment_label_zh = "多头催化占优"
    elif bear >= bull + 2 or (bear > 0 and bull == 0):
        alignment = "BEARISH"
        alignment_label_zh = "风险扰动偏多"
    else:
        alignment = "MIXED"
        alignment_label_zh = "多空交织分化"
    return {
        "bullish_count": bull,
        "bearish_count": bear,
        "neutral_count": neut,
        "alignment": alignment,
        "alignment_label_zh": alignment_label_zh,
        "avg_relevance": avg_rel,
        "scoring_method": "deterministic_rules",
    }


def _filter_news_pool(
    pool: List[Dict[str, Any]],
    *,
    norm_scope: str,
    target_ident: Optional[Dict[str, str]],
    watchlist_set: Set[str],
    holding_set: Set[str],
) -> List[Dict[str, Any]]:
    filtered: List[Dict[str, Any]] = []
    for it in pool:
        title_s = str(it.get("title") or "")
        summary_s = str(it.get("summary") or "")
        raw_syms = list(dict.fromkeys(it.get("symbols") or []))
        syms = [
            s for s in raw_syms
            if classify_symbol_relation(s, title_s, summary_s, raw_syms)[0] != "UNVERIFIED"
        ]
        mkt = it.get("market") or "macro"

        if target_ident is not None:
            canon = target_ident["canonical"]
            rel_t, _ = classify_symbol_relation(canon, title_s, summary_s, syms)
            if rel_t == "UNVERIFIED":
                continue
        elif norm_scope == "watchlist":
            if not any(s in watchlist_set or s in holding_set for s in syms):
                continue
        elif norm_scope == "us":
            if mkt != "us_equity" and not any(not s.endswith((".HK", ".SH", ".SZ", ".BJ", "-USDT")) for s in syms):
                continue
        elif norm_scope == "hk":
            if mkt != "hk_equity" and not any(s.endswith(".HK") for s in syms):
                continue
        elif norm_scope == "cn":
            if mkt != "a_share" and not any(s.endswith((".SH", ".SZ", ".BJ")) for s in syms):
                continue
        elif norm_scope == "macro":
            if mkt != "macro" and it.get("category") != "宏观政策":
                continue
        filtered.append({**it, "symbols": syms})
    return filtered


def _diversify_broad_feed(items: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """Prevent 5 consecutive general stories from one ticker batch dominating the home feed (P0-07)."""
    if len(items) <= 2:
        return items[:limit]
    primary_counts: Dict[str, int] = {}
    top_pass: List[Dict[str, Any]] = []
    deferred: List[Dict[str, Any]] = []
    for it in items:
        aff = it.get("affected_symbols") or []
        lead = aff[0] if aff else "__MACRO__"
        cap = 3 if lead == "__MACRO__" else 2
        if primary_counts.get(lead, 0) < cap:
            primary_counts[lead] = primary_counts.get(lead, 0) + 1
            top_pass.append(it)
        else:
            deferred.append(it)
    return (top_pass + deferred)[:limit]


def get_market_news(
    scope: str = "all",
    symbol: Optional[str] = None,
    limit: int = 30,
    refresh: bool = False,
    *,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Retrieve normalized, deduplicated market & watchlist news with honest entity provenance."""
    norm_scope = (scope or "all").strip().lower()
    if norm_scope not in {"all", "watchlist", "us", "hk", "cn", "macro"}:
        raise ValueError(f"Unsupported news scope: {scope!r}")

    target_ident: Optional[Dict[str, str]] = None
    if symbol and symbol.strip():
        target_ident = resolve_symbol_identity(symbol)

    clamped_limit = max(1, min(60, int(limit)))
    wl_items = get_public_watchlist()["items"] if public_only else get_watchlist()["items"]
    watchlist_ordered = [it["canonical_symbol"] for it in wl_items]
    watchlist_set = set(watchlist_ordered)
    holdings_map = {} if public_only else _load_holding_map()
    holding_set = set(holdings_map.keys())
    known_symbols = (
        watchlist_set
        | holding_set
        | {"SPY", "QQQ", "DIA", "0700.HK", "9988.HK", "3690.HK", "2800.HK", "3033.HK", "600519.SH", "000300.SH", "399006.SZ", "GLD"}
    )

    audience = "public" if public_only else "owner"
    authorization = _authorization_context(public_only)
    cache_key = (
        f"market_news:{audience}:{norm_scope}:"
        f"{target_ident['canonical'] if target_ident else '*'}:{clamped_limit}:"
        f"{authorization['signature']}"
    )
    if not refresh:
        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            out = dict(cached)
            out["cache_hit"] = True
            return out

    fetched_map: Dict[str, Dict[str, Any]] = {}
    sources_used: List[str] = []
    source_errors: List[str] = []

    def _absorb(batch: List[Dict[str, Any]], tag: str) -> None:
        if batch and tag not in sources_used:
            sources_used.append(tag)
        for it in batch:
            nid = it["news_id"]
            if nid not in fetched_map:
                fetched_map[nid] = it
            else:
                merged_syms = list(
                    dict.fromkeys([*(fetched_map[nid].get("symbols") or []), *(it.get("symbols") or [])])
                )[:6]
                fetched_map[nid]["symbols"] = merged_syms

    # 1. Scope-aware symbol prioritization (ensuring HK & CN scopes actually query HK & CN tickers!)
    if target_ident is not None:
        idents_to_fetch = [target_ident]
    else:
        base_ordered = list(dict.fromkeys([*sorted(holding_set), *watchlist_ordered]))
        if norm_scope == "hk":
            hk_cands = [s for s in base_ordered if s.endswith(".HK")] + ["0700.HK", "9988.HK", "2800.HK", "3033.HK", "3690.HK"]
            prioritized = list(dict.fromkeys(hk_cands))[:6]
        elif norm_scope == "cn":
            cn_cands = [s for s in base_ordered if s.endswith((".SH", ".SZ", ".BJ"))] + ["600519.SH", "300750.SZ", "000300.SH", "002594.SZ"]
            prioritized = list(dict.fromkeys(cn_cands))[:6]
        elif norm_scope == "us":
            us_cands = [s for s in base_ordered if not s.endswith((".HK", ".SH", ".SZ", ".BJ", "-USDT"))] + ["NVDA", "AAPL", "MSFT", "SPY", "QQQ"]
            prioritized = list(dict.fromkeys(us_cands))[:6]
        else:
            prioritized = base_ordered[:6]
        idents_to_fetch = []
        for s in prioritized:
            try:
                idents_to_fetch.append(resolve_symbol_identity(s))
            except InvalidSymbolError:
                continue

    from concurrent.futures import ThreadPoolExecutor, as_completed

    # 1-3. Run yfinance symbol fetches + Yahoo RSS + CN/HK RSS concurrently with bounded wall-clock budget
    if target_ident is not None:
        rss_syms = [target_ident["yahoo"]]
    elif norm_scope == "hk":
        rss_syms = [ident["yahoo"] for ident in idents_to_fetch if ident["market"] == "hk_equity"][:8] or ["0700.HK", "9988.HK", "2800.HK"]
    elif norm_scope == "cn":
        rss_syms = []
    else:
        rss_syms = [ident["yahoo"] for ident in idents_to_fetch if ident["market"] in ("us_equity", "hk_equity")][:8] or ["SPY", "QQQ", "NVDA"]

    should_fetch_cn_hk = (
        (target_ident is None or target_ident["market"] in ("hk_equity", "a_share"))
        and norm_scope in ("all", "hk", "cn", "macro", "watchlist")
    )

    tasks: List[tuple[str, str, Any]] = []
    if (
        norm_scope != "macro"
        and authorization["rows"]["yfinance_news"]["request_allowed"]
    ):
        for ident in idents_to_fetch:
            tasks.append(("yfinance_news", f"yfinance({ident['canonical']})", lambda idn=ident: _fetch_yfinance_news_for_symbol(idn, limit=8)))
    if rss_syms and authorization["rows"]["yahoo_rss"]["request_allowed"]:
        tasks.append(("yahoo_rss", "yahoo_rss", lambda: _fetch_yahoo_rss_news(rss_syms, known_symbols)))
    if (
        should_fetch_cn_hk
        and authorization["rows"]["google_news_rss"]["request_allowed"]
    ):
        tasks.append(("cn_hk_rss", "cn_hk_rss", lambda: _fetch_cn_hk_rss_news(known_symbols)))

    if tasks:
        pool = ThreadPoolExecutor(max_workers=min(6, len(tasks)))
        future_meta = {pool.submit(fn): (tag, label) for tag, label, fn in tasks}
        try:
            for fut in as_completed(future_meta, timeout=4.5):
                tag, label = future_meta[fut]
                try:
                    batch = fut.result()
                    _absorb(batch, tag)
                except Exception as exc:
                    source_errors.append(f"{label}: {type(exc).__name__}")
        except TimeoutError:
            source_errors.append("live_feed_budget_exceeded")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    live_items = list(fetched_map.values())
    if live_items:
        _persist_news_items(live_items)

    filtered = _filter_news_pool(
        live_items,
        norm_scope=norm_scope,
        target_ident=target_ident,
        watchlist_set=watchlist_set,
        holding_set=holding_set,
    )
    if filtered:
        quality_status = QualityStatus.DELAYED
    elif authorization["fetch_blocked"]:
        # Mixed-provenance rows already persisted from a now-denied provider
        # cannot be safely distinguished, so old cache is never served.
        quality_status = QualityStatus.UNAVAILABLE
    else:
        # Per-scope DB fallback so e.g. `scope="hk"` falls back to cached HK items even if US live items succeeded!
        db_items = _load_recent_news_from_db(limit=100)
        filtered = _filter_news_pool(
            db_items,
            norm_scope=norm_scope,
            target_ident=target_ident,
            watchlist_set=watchlist_set,
            holding_set=holding_set,
        )
        if filtered:
            quality_status = QualityStatus.STALE
            if "local_db_cache" not in sources_used:
                sources_used.append("local_db_cache")
        else:
            quality_status = QualityStatus.DELAYED if (live_items and not source_errors) else QualityStatus.UNAVAILABLE

    filtered.sort(
        key=lambda x: (
            bool(x.get("has_explicit_published_at", True)),
            x["published_at"],
        ),
        reverse=True,
    )
    target_canon = target_ident["canonical"] if target_ident else None
    serialized_all = [
        _serialize_news_item(it, watchlist_set, holding_set, target_symbol=target_canon)
        for it in filtered
    ]
    serialized_clustered = cluster_news_items(serialized_all)
    if target_canon:
        # Sort symbol-specific news by relevance tier first (direct entity > indirect), then recency
        serialized_clustered.sort(
            key=lambda x: (int(x.get("relevance_score") or 0) >= 6, x.get("published_at") or ""),
            reverse=True,
        )
        serialized = serialized_clustered[:clamped_limit]
    elif norm_scope == "all":
        serialized = _diversify_broad_feed(serialized_clustered, clamped_limit)
    else:
        serialized = serialized_clustered[:clamped_limit]

    payload = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "scope": norm_scope,
        "symbol": target_canon,
        "quality_status": quality_status,
        "sources_used": sources_used,
        "source_errors": source_errors,
        "cache_hit": False,
        "count": len(serialized),
        "sentiment_summary": _summarize_feed_sentiment(serialized),
        "items": serialized,
        "authorization_status": authorization["authorization_status"],
        "public_display_allowed": authorization["public_display_allowed"],
        "source_authorization": authorization["rows"],
        "authorization_notice_zh": (
            "新闻来源只有在逐能力授权核验通过后才可联网或公开展示；"
            "未获授权时不会读取上游，也不会复用混合来源的旧缓存。"
        ),
    }
    if serialized:
        gateway.cache.set(cache_key, payload, ttl_seconds=600)
    return payload
