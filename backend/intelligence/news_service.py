"""Multi-Source Market News & Watchlist Intelligence Feed Service.

Fetches real financial headlines without paid API keys using:
1. `yfinance.Ticker.news` (handling both yfinance 1.x nested `content` schema
   and legacy flat schema).
2. Yahoo Finance RSS (`feeds.finance.yahoo.com`) via stdlib `xml.etree.ElementTree`.
3. Public Chinese/HK financial RSS feeds (Google News Finance zh-CN / zh-HK) for
   HK & A-Share headlines.

Enforces strict data-honesty guarantees:
- Zero fabricated or placeholder headlines when upstream feeds fail.
- Persists fetched headlines in `market_news_items` so temporary outages
  gracefully serve cached recent news marked `quality_status="STALE"`.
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

from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables
from intelligence.workbench_service import _load_holding_map, _seed_default_items, get_watchlist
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


def _normalize_yfinance_news_item(
    raw: Dict[str, Any],
    default_symbol: str,
    default_market: str,
) -> Optional[Dict[str, Any]]:
    """Normalize both yfinance 1.x nested `content` dicts and legacy flat news dicts."""
    if not isinstance(raw, dict):
        return None

    content = raw.get("content") if isinstance(raw.get("content"), dict) else None
    if content is not None:
        title = _clean_text(content.get("title"), max_len=280)
        summary = _clean_text(content.get("summary") or content.get("description"), max_len=420)
        provider = content.get("provider") if isinstance(content.get("provider"), dict) else {}
        source = _clean_text(provider.get("displayName") or "Yahoo Finance", max_len=80) or "Yahoo Finance"
        canon_url = content.get("canonicalUrl") if isinstance(content.get("canonicalUrl"), dict) else {}
        click_url = content.get("clickThroughUrl") if isinstance(content.get("clickThroughUrl"), dict) else {}
        url = str(canon_url.get("url") or click_url.get("url") or "").strip()
        pub_dt = _parse_datetime_utc(content.get("pubDate") or content.get("displayTime"))
        related_raw = content.get("relatedTickers") or raw.get("relatedTickers") or []
    else:
        title = _clean_text(raw.get("title"), max_len=280)
        summary = _clean_text(raw.get("summary") or raw.get("description"), max_len=420)
        source = _clean_text(raw.get("publisher") or "Yahoo Finance", max_len=80) or "Yahoo Finance"
        url = str(raw.get("link") or raw.get("url") or "").strip()
        pub_dt = _parse_datetime_utc(raw.get("providerPublishTime") or raw.get("published_at"))
        related_raw = raw.get("relatedTickers") or []

    if not title:
        return None

    symbols: List[str] = [default_symbol]
    if isinstance(related_raw, list):
        for tk in related_raw:
            if not isinstance(tk, str):
                continue
            try:
                canon = resolve_symbol_identity(tk)["canonical"]
                if canon not in symbols:
                    symbols.append(canon)
            except InvalidSymbolError:
                continue

    return {
        "news_id": _make_news_id(url, source, title, pub_dt),
        "title": title,
        "summary": summary,
        "url": url if url.startswith(("http://", "https://")) else None,
        "source": source,
        "market": default_market,
        "category": _classify_category(title, summary),
        "symbols": symbols[:8],
        "published_at": pub_dt,
    }


def _parse_rss_xml(
    xml_bytes: bytes,
    default_source: str,
    default_market: str,
    seed_symbols: Sequence[str] = (),
    known_symbols: Set[str] = frozenset(),
) -> List[Dict[str, Any]]:
    """Parse standard RSS 2.0 XML using stdlib ElementTree safely."""
    items: List[Dict[str, Any]] = []
    if not xml_bytes:
        return items
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid RSS XML: {exc}") from exc

    for node in root.findall(".//item"):
        title = _clean_text(node.findtext("title"), max_len=280)
        if not title:
            continue
        link = (node.findtext("link") or "").strip()
        desc = _clean_text(node.findtext("description"), max_len=420)
        pub_dt = _parse_datetime_utc(node.findtext("pubDate"))
        src_el = node.find("source")
        source = _clean_text(src_el.text if src_el is not None and src_el.text else default_source, max_len=80) or default_source

        # Extract any explicit ticker matches from title/description against known watchlist + syntax
        matched: List[str] = list(dict.fromkeys(seed_symbols))
        hay_upper = f"{title} {desc}".upper()
        for sym in known_symbols:
            if sym in hay_upper and sym not in matched:
                matched.append(sym)
        for token in _TICKER_TOKEN_RE.findall(title):
            if token in _STOP_TICKERS:
                continue
            if token in known_symbols and token not in matched:
                matched.append(token)

        items.append(
            {
                "news_id": _make_news_id(link, source, title, pub_dt),
                "title": title,
                "summary": desc if desc and desc != title else "",
                "url": link if link.startswith(("http://", "https://")) else None,
                "source": source,
                "market": default_market,
                "category": _classify_category(title, desc),
                "symbols": matched[:8],
                "published_at": pub_dt,
            }
        )
    return items


# ------------------------------------------------------------------
# Thin mockable external news provider seams
# ------------------------------------------------------------------
def _fetch_yfinance_news_for_symbol(ident: Dict[str, str], limit: int = 8) -> List[Dict[str, Any]]:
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
    joined = ",".join(yahoo_symbols[:10])
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(joined)}&region=US&lang=en-US"
    resp = httpx.get(url, headers=_NEWS_HTTP_HEADERS, timeout=6.0, follow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo RSS HTTP {resp.status_code}")
    return _parse_rss_xml(
        resp.content,
        default_source="Yahoo Finance RSS",
        default_market="us_equity",
        known_symbols=known_symbols,
    )


def _fetch_cn_hk_rss_news(known_symbols: Set[str]) -> List[Dict[str, Any]]:
    """Fetch public Chinese financial headlines covering HK & A-Share + macro."""
    feeds = [
        (
            "https://news.google.com/rss/search?q=%E6%B8%AF%E8%82%A1+OR+%E6%81%92%E7%94%9F%E6%8C%87%E6%95%B0+OR+%E8%85%BE%E8%AE%AF&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "中文财经(港股)",
            "hk_equity",
        ),
        (
            "https://news.google.com/rss/search?q=A%E8%82%A1+OR+%E6%B2%AA%E6%B7%B1300+OR+%E5%88%9B%E4%B8%9A%E6%9D%BF&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "中文财经(A股)",
            "a_share",
        ),
        (
            "https://news.google.com/rss/search?q=%E7%BE%8E%E8%81%94%E5%82%A8+OR+%E7%BE%8E%E5%80%BA+OR+%E9%BB%84%E9%87%91+OR+%E7%BE%8E%E8%82%A1&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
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
        except Exception as exc:  # noqa: BLE001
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
    except Exception as exc:  # noqa: BLE001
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
    """Compute transparent deterministic 1..10 relevance score & directional sentiment."""
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    category = str(item.get("category") or "市场动态")
    syms = list(dict.fromkeys(item.get("symbols") or []))
    hay = f"{title} {summary}".lower()

    score = 3
    if target_symbol and (target_symbol in syms or target_symbol in title.upper()):
        score += 3
    if any(s in holding_set for s in syms):
        score += 2
    elif any(s in watchlist_set for s in syms):
        score += 2
    if category in _HIGH_IMPACT_CATEGORIES:
        score += 2

    pub = item.get("published_at")
    if isinstance(pub, datetime):
        pub_utc = pub.astimezone(timezone.utc) if pub.tzinfo else pub.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - pub_utc).total_seconds() / 3600.0
        if age_hours <= 6.0:
            score += 1

    bull_hits = sum(1 for kw in _BULLISH_TERMS if kw in hay)
    bear_hits = sum(1 for kw in _BEARISH_TERMS if kw in hay)
    if bull_hits > bear_hits:
        sentiment = "BULLISH"
        sentiment_label_zh = "偏多催化"
        score += 1 if bull_hits >= 2 else 0
    elif bear_hits > bull_hits:
        sentiment = "BEARISH"
        sentiment_label_zh = "偏空风险"
        score += 1 if bear_hits >= 2 else 0
    else:
        sentiment = "NEUTRAL"
        sentiment_label_zh = "中性动态"

    return {
        "relevance_score": max(1, min(10, int(score))),
        "sentiment": sentiment,
        "sentiment_label_zh": sentiment_label_zh,
    }


def _serialize_news_item(
    item: Dict[str, Any],
    watchlist_set: Set[str],
    holding_set: Set[str],
    target_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    syms = list(dict.fromkeys(item.get("symbols") or []))
    pub = item["published_at"]
    pub_iso = pub.astimezone(timezone.utc).isoformat() if isinstance(pub, datetime) else str(pub)
    scored = score_news_item(item, watchlist_set, holding_set, target_symbol=target_symbol)
    return {
        "news_id": item["news_id"],
        "title": item["title"],
        "summary": item.get("summary") or "",
        "url": item.get("url"),
        "source": item.get("source") or "unknown",
        "market": item.get("market") or "macro",
        "category": item.get("category") or "市场动态",
        "affected_symbols": syms,
        "in_watchlist": any(s in watchlist_set for s in syms),
        "in_portfolio": any(s in holding_set for s in syms),
        "published_at": pub_iso,
        "relevance_score": scored["relevance_score"],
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


def get_market_news(
    scope: str = "all",
    symbol: Optional[str] = None,
    limit: int = 30,
    refresh: bool = False,
    *,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Retrieve normalized, deduplicated market & watchlist news with honest provenance."""
    norm_scope = (scope or "all").strip().lower()
    if norm_scope not in {"all", "watchlist", "us", "hk", "cn", "macro"}:
        raise ValueError(f"Unsupported news scope: {scope!r}")

    target_ident: Optional[Dict[str, str]] = None
    if symbol and symbol.strip():
        target_ident = resolve_symbol_identity(symbol)

    clamped_limit = max(1, min(60, int(limit)))
    wl_items = _seed_default_items() if public_only else get_watchlist()["items"]
    watchlist_ordered = [it["canonical_symbol"] for it in wl_items]
    watchlist_set = set(watchlist_ordered)
    holdings_map = {} if public_only else _load_holding_map()
    holding_set = set(holdings_map.keys())
    known_symbols = watchlist_set | holding_set | {"SPY", "QQQ", "DIA", "2800.HK", "3033.HK", "000300.SH", "399006.SZ", "GLD"}

    audience = "public" if public_only else "owner"
    cache_key = f"market_news:{audience}:{norm_scope}:{target_ident['canonical'] if target_ident else '*'}:{clamped_limit}"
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
                )[:8]
                fetched_map[nid]["symbols"] = merged_syms

    # 1. Target symbol or top holdings + ordered watchlist symbols via yfinance
    if target_ident is not None:
        idents_to_fetch = [target_ident]
    else:
        idents_to_fetch = []
        prioritized = list(dict.fromkeys([*sorted(holding_set), *watchlist_ordered]))[:6]
        for s in prioritized:
            try:
                idents_to_fetch.append(resolve_symbol_identity(s))
            except InvalidSymbolError:
                continue

    for ident in idents_to_fetch:
        try:
            _absorb(_fetch_yfinance_news_for_symbol(ident, limit=8), "yfinance_news")
        except Exception as exc:  # noqa: BLE001
            source_errors.append(f"yfinance({ident['canonical']}): {type(exc).__name__}")

    # 2. Yahoo Finance RSS for US/HK symbols
    rss_syms = (
        [target_ident["yahoo"]]
        if target_ident is not None
        else [ident["yahoo"] for ident in idents_to_fetch if ident["market"] in ("us_equity", "hk_equity")][:8]
        or ["SPY", "QQQ", "NVDA"]
    )
    try:
        _absorb(_fetch_yahoo_rss_news(rss_syms, known_symbols), "yahoo_rss")
    except Exception as exc:  # noqa: BLE001
        source_errors.append(f"yahoo_rss: {type(exc).__name__}")

    # 3. Chinese/HK public financial RSS when looking at broader/HK/CN/macro scope
    if target_ident is None or target_ident["market"] in ("hk_equity", "a_share"):
        if norm_scope in ("all", "hk", "cn", "macro", "watchlist"):
            try:
                _absorb(_fetch_cn_hk_rss_news(known_symbols), "cn_hk_rss")
            except Exception as exc:  # noqa: BLE001
                source_errors.append(f"cn_hk_rss: {exc}")

    live_items = list(fetched_map.values())
    if live_items:
        _persist_news_items(live_items)
        pool = live_items
        quality_status = QualityStatus.DELAYED
    else:
        db_items = _load_recent_news_from_db(limit=80)
        pool = db_items
        quality_status = QualityStatus.STALE if db_items else QualityStatus.UNAVAILABLE
        if db_items:
            sources_used.append("local_db_cache")

    # Apply scope / symbol filtering
    filtered: List[Dict[str, Any]] = []
    for it in pool:
        syms = it.get("symbols") or []
        mkt = it.get("market") or "macro"
        if target_ident is not None:
            canon = target_ident["canonical"]
            if canon not in syms and canon not in (it.get("title") or "").upper():
                continue
        elif norm_scope == "watchlist":
            if not any(s in watchlist_set or s in holding_set for s in syms):
                continue
        elif norm_scope == "us" and mkt != "us_equity":
            continue
        elif norm_scope == "hk" and mkt != "hk_equity":
            continue
        elif norm_scope == "cn" and mkt != "a_share":
            continue
        elif norm_scope == "macro" and mkt != "macro":
            continue
        filtered.append(it)

    filtered.sort(key=lambda x: x["published_at"], reverse=True)
    target_canon = target_ident["canonical"] if target_ident else None
    serialized = [
        _serialize_news_item(it, watchlist_set, holding_set, target_symbol=target_canon)
        for it in filtered[:clamped_limit]
    ]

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
    }
    if serialized:
        gateway.cache.set(cache_key, payload, ttl_seconds=300)
    return payload
