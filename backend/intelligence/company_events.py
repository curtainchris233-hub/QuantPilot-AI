"""Official Company Events, SEC EDGAR Filings & Form 4 Insider Classifier (`v4.6.0` · I07–I08).

Honest, zero-paid-API company event intelligence:
1. US equities (`S0` official): Fetches official SEC EDGAR submissions (`10-K`, `10-Q`, `8-K`,
   `4`, `13D`/`13G`) via `data.sec.gov/submissions/CIK{cik}.json`, reusing the compliant
   User-Agent headers and CIK lookup from `data_gateway.openbb_providers`.
2. Form 4 Insider Transaction Separation (`A61`): Cleanly classifies SEC Form 4 transaction codes:
   - `P` (Open-market Purchase) & `S` (Open-market Sale) -> Discretionary open-market trade
     (unless explicitly flagged as a preset `10b5-1` plan!).
   - `A` (Grant/Award), `M` (Option Exercise), `F` (Tax Withholding), `G` (Gift), `J` (Other)
     -> Routine equity compensation / tax withholding, NEVER misreported as discretionary
     bullish buying or panic selling!
3. A-Share & HK-Share (`S0` official directory links): Provides direct official links to
   巨潮资讯 (CNINFO) and 披露易 (HKEXnews) instead of scraping paywalled/copyrighted sites.
4. Analyst Consensus Honesty (`A62`): Never invents consensus EPS or target prices when
   unlicensed — explicitly reports `consensus_status="UNAVAILABLE"` with plain-Chinese note.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import requests

from data_gateway.openbb_providers import _get_sec_cik_map, _sec_headers
from data_gateway.symbols import resolve_symbol_identity
from intelligence.themes import get_symbol_themes

logger = logging.getLogger(__name__)

IMPORTANT_SEC_FORMS = {
    "10-K": ("年报（10-K）", "公司年度完整财务与业务审计报告，最重要的官方资料。"),
    "10-K/A": ("年报修订（10-K/A）", "对年度报告的补充或更正披露。"),
    "10-Q": ("季报（10-Q）", "公司季度财报与经营进展。"),
    "8-K": ("重大事项临时公告（8-K）", "业绩快报、高管变动、并购或重大合同等突发公告。"),
    "20-F": ("海外公司年报（20-F）", "在美上市非美国本土公司的年度完整报告。"),
    "6-K": ("海外公司重大公告（6-K）", "在美上市海外公司的季度业绩或重要事项公告。"),
    "4": ("高管/董事持股变动（Form 4）", "公司内部高管或董事的股票买卖、股权激励或行权记录。"),
    "SC 13D": ("大股东举牌公告（13D）", "持股超 5% 的重要股东披露积极持股动向。"),
    "SC 13G": ("机构持股披露（13G）", "被动型大型机构持股超 5% 的例行披露。"),
}

FORM4_CODE_META: Dict[str, Dict[str, Any]] = {
    "P": {
        "is_open_market": True,
        "direction": "BUY",
        "label_zh": "高管自掏腰包在公开市场买入",
        "plain_meaning_zh": "属于真金白银主动买入（通常比股权激励更有参考价值，但仍需结合基本面判断）。",
    },
    "S": {
        "is_open_market": True,
        "direction": "SELL",
        "label_zh": "高管在公开市场卖出",
        "plain_meaning_zh": "属于公开市场减持（需留意是否属于预先排期的 10b5-1 常规减持计划）。",
    },
    "A": {
        "is_open_market": False,
        "direction": "GRANT",
        "label_zh": "公司股权激励授予（非自掏腰包买入）",
        "plain_meaning_zh": "这是公司发给高管的股票奖励，不是高管自己花钱买进，不能当成主动看多信号。",
    },
    "M": {
        "is_open_market": False,
        "direction": "EXERCISE",
        "label_zh": "期权行权 / 限制性股票归属",
        "plain_meaning_zh": "按既定期权或归属计划转换股票，属于薪酬流程，不代表临时态度变化。",
    },
    "F": {
        "is_open_market": False,
        "direction": "TAX_WITHHOLDING",
        "label_zh": "股权归属代扣税（非主动减持）",
        "plain_meaning_zh": "高管股权到账时由公司自动扣除一部分股票用来缴税，不是高管主动看空卖出。",
    },
    "G": {
        "is_open_market": False,
        "direction": "GIFT",
        "label_zh": "股票赠与/慈善转移",
        "plain_meaning_zh": "非公开市场买卖，属于个人资产赠与或公益安排。",
    },
}


def classify_form4_transaction(
    transaction_code: str,
    *,
    shares: Optional[float] = None,
    price_per_share: Optional[float] = None,
    is_10b5_1_plan: bool = False,
    insider_name: str = "",
    insider_title: str = "",
    transaction_date: Optional[str] = None,
    filing_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Strictly separate open-market insider buys/sells (`P`/`S`) from grants/RSU/tax (`A`/`M`/`F`) (`A61`)."""
    code = (transaction_code or "").strip().upper()
    meta = FORM4_CODE_META.get(
        code,
        {
            "is_open_market": False,
            "direction": "OTHER",
            "label_zh": f"其他内部持股变动（代码 {code or '未知'}）",
            "plain_meaning_zh": "非典型公开市场主动买卖，请结合原始 SEC Form 4 公告核对。",
        },
    )

    is_open_market = bool(meta["is_open_market"])
    is_discretionary = is_open_market and not bool(is_10b5_1_plan)
    label_zh = meta["label_zh"]
    plain_meaning_zh = meta["plain_meaning_zh"]

    if is_10b5_1_plan and code in ("P", "S"):
        label_zh = f"{label_zh}（预设 10b5-1 自动计划）"
        plain_meaning_zh = (
            "这是高管提前数月设定好的定期自动交易计划（Rule 10b5-1），"
            "不代表高管今天突然改变了对公司的看法。"
        )

    est_value = None
    if shares is not None and price_per_share is not None and shares >= 0 and price_per_share >= 0:
        est_value = round(float(shares) * float(price_per_share), 2)

    return {
        "transaction_code": code,
        "is_open_market": is_open_market,
        "is_discretionary": is_discretionary,
        "is_10b5_1_plan": bool(is_10b5_1_plan),
        "direction": meta["direction"],
        "label_zh": label_zh,
        "plain_meaning_zh": plain_meaning_zh,
        "insider_name": insider_name or "公司内部人",
        "insider_title": insider_title or "高管/董事",
        "shares": shares,
        "price_per_share": price_per_share,
        "estimated_value_usd": est_value,
        "transaction_date": transaction_date,
        "filing_date": filing_date,
    }


def parse_form4_xml(xml_bytes: bytes, *, filing_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """Parse an official SEC Form 4 XML document into cleanly classified insider records."""
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []

    insider_name = (root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "").strip()
    insider_title = (root.findtext(".//reportingOwner/reportingOwnerRelationship/officerTitle") or "").strip()
    if not insider_title:
        is_dir = (root.findtext(".//reportingOwner/reportingOwnerRelationship/isDirector") or "").strip()
        insider_title = "董事" if is_dir in ("1", "true", "True") else "高管/重要股东"

    aff_10b5 = (root.findtext(".//aff10b5One") or "").strip().lower() in ("1", "true")
    footnotes_text = " ".join((fn.text or "") for fn in root.findall(".//footnotes/footnote")).lower()
    has_10b5_note = aff_10b5 or ("10b5-1" in footnotes_text)

    records: List[Dict[str, Any]] = []
    for tx in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        code = (tx.findtext(".//transactionCoding/transactionCode") or "").strip().upper()
        tx_date = (tx.findtext(".//transactionDate/value") or "").strip() or None
        shares_raw = (tx.findtext(".//transactionAmounts/transactionShares/value") or "").strip()
        price_raw = (tx.findtext(".//transactionAmounts/transactionPricePerShare/value") or "").strip()
        try:
            shares = float(shares_raw) if shares_raw else None
        except ValueError:
            shares = None
        try:
            price = float(price_raw) if price_raw else None
        except ValueError:
            price = None

        records.append(
            classify_form4_transaction(
                code,
                shares=shares,
                price_per_share=price,
                is_10b5_1_plan=has_10b5_note,
                insider_name=insider_name,
                insider_title=insider_title,
                transaction_date=tx_date,
                filing_date=filing_date,
            )
        )
    return records


def build_official_disclosure_links(symbol: str, cik: Optional[str] = None) -> List[Dict[str, str]]:
    """Build clickable S0 official disclosure directory links for US / CN / HK stocks."""
    ident = resolve_symbol_identity(symbol)
    canon = ident["canonical"]
    market = ident["market"]

    if market == "us_equity":
        links = [
            {
                "label_zh": "美国证监会 SEC EDGAR 全部官方公告",
                "url": f"https://www.sec.gov/edgar/browse/?CIK={cik}" if cik else f"https://www.sec.gov/edgar/searchedgar/companysearch",
                "source_tier": "S0",
            }
        ]
        return links
    if market == "a_share":
        code6 = canon[:6]
        return [
            {
                "label_zh": f"巨潮资讯网（{code6} 官方法定公告）",
                "url": f"https://www.cninfo.com.cn/new/fulltextSearch?notautosubmit=&keyWord={code6}",
                "source_tier": "S0",
            }
        ]
    if market == "hk_equity":
        code_num = canon.split(".")[0].zfill(5)
        return [
            {
                "label_zh": f"港交所披露易 HKEXnews（{code_num} 官方公告）",
                "url": f"https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=zh&stockId={code_num}",
                "source_tier": "S0",
            }
        ]
    return []


def _parse_sec_submissions_payload(
    symbol: str,
    cik: str,
    payload: Dict[str, Any],
    limit: int = 12,
) -> List[Dict[str, Any]]:
    """Extract clean Point-in-Time filing events from SEC EDGAR submissions JSON."""
    recent = ((payload.get("filings") or {}).get("recent") or {})
    forms: Sequence[str] = recent.get("form") or []
    filing_dates: Sequence[str] = recent.get("filingDate") or []
    report_dates: Sequence[str] = recent.get("reportDate") or []
    acceptance_dts: Sequence[str] = recent.get("acceptanceDateTime") or []
    accessions: Sequence[str] = recent.get("accessionNumber") or []
    primary_docs: Sequence[str] = recent.get("primaryDocument") or []

    cik_int = str(int(cik))
    out: List[Dict[str, Any]] = []
    n = min(len(forms), len(filing_dates), len(accessions))
    for i in range(n):
        form = str(forms[i] or "").strip().upper()
        if form not in IMPORTANT_SEC_FORMS:
            continue
        f_date = str(filing_dates[i] or "")[:10]
        r_date = str(report_dates[i] or "")[:10] if i < len(report_dates) else ""
        acc_dt = str(acceptance_dts[i] or "") if i < len(acceptance_dts) else ""
        acc_no = str(accessions[i] or "").strip()
        p_doc = str(primary_docs[i] or "").strip() if i < len(primary_docs) else ""

        acc_compact = acc_no.replace("-", "")
        doc_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_compact}/{p_doc}"
            if acc_compact and p_doc
            else f"https://www.sec.gov/edgar/browse/?CIK={cik}"
        )

        pub_utc = acc_dt if "T" in acc_dt else (f"{f_date}T21:00:00Z" if f_date else datetime.now(timezone.utc).isoformat())
        label_zh, desc_zh = IMPORTANT_SEC_FORMS[form]

        out.append(
            {
                "event_id": f"sec_{acc_compact or i}",
                "symbol": symbol.upper(),
                "form": form,
                "label_zh": label_zh,
                "plain_summary_zh": desc_zh,
                "report_period": r_date or None,
                "filing_date": f_date or None,
                "event_time_utc": f"{r_date}T00:00:00Z" if r_date else pub_utc,
                "published_at_utc": pub_utc,
                "available_at_utc": pub_utc,
                "source_id": "sec_edgar",
                "source_tier": "S0",
                "url": doc_url,
            }
        )
        if len(out) >= limit:
            break
    return out


def get_company_events_intelligence(symbol: str, *, limit: int = 12, timeout: float = 6.0) -> Dict[str, Any]:
    """Return official company filings, insider trade rules, theme tags, and honest consensus notice."""
    ident = resolve_symbol_identity(symbol)
    canon = ident["canonical"]
    market = ident["market"]
    now_iso = datetime.now(timezone.utc).isoformat()
    themes = get_symbol_themes(canon)

    filings: List[Dict[str, Any]] = []
    insider_transactions: List[Dict[str, Any]] = []
    investor_qa: List[Dict[str, Any]] = []
    cik: Optional[str] = None
    quality_status = "OK"
    source_note_zh = ""

    if market == "us_equity":
        try:
            cik_map = _get_sec_cik_map(timeout=timeout)
            cik = cik_map.get(canon) or cik_map.get(canon.replace("-", "."))
            if cik:
                resp = requests.get(
                    f"https://data.sec.gov/submissions/CIK{cik}.json",
                    headers=_sec_headers(),
                    timeout=timeout,
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    filings = _parse_sec_submissions_payload(canon, cik, payload, limit=limit)
                    source_note_zh = f"已直连美国证监会 SEC EDGAR 官方公告库（CIK {cik}），每条公告均附官方原文链接。"
                else:
                    quality_status = "DEGRADED"
                    source_note_zh = f"SEC EDGAR 暂时返回 HTTP {resp.status_code}，你可以直接点击下方官方链接查看最新公告。"
            else:
                quality_status = "PARTIAL"
                source_note_zh = "暂未在 SEC 索引中找到该代码的 CIK 编号（可能是 ETF 或非 SEC 申报主体）。"
        except Exception as exc:
            logger.debug("SEC submissions fetch failed for %s: %s", canon, type(exc).__name__)
            quality_status = "DEGRADED"
            source_note_zh = "当前网络暂未拉回 SEC EDGAR 公告列表，可直接点开下方官方入口查证原文。"

        from data_gateway.gateway import gateway as _gw

        if _gw._is_toolkits_v2_profile():
            try:
                from data_gateway.global_phase2_sources import fetch_sec_form4_insider_trades

                f4 = fetch_sec_form4_insider_trades(cik or canon, days=90, max_filings=8, timeout=timeout)
                if f4.get("trades"):
                    insider_transactions = list(f4["trades"])[:limit]
            except Exception as exc:
                logger.debug("SEC Form 4 insider fetch skipped for %s: %s", canon, type(exc).__name__)
    elif market == "a_share":
        from data_gateway.gateway import gateway as _gw

        if _gw._is_toolkits_v2_profile():
            try:
                from data_gateway.cn_sources import fetch_cninfo_announcements

                cn_filings = fetch_cninfo_announcements(canon, limit=limit, timeout=timeout)
                if cn_filings:
                    filings = cn_filings
                    quality_status = "OK"
                    source_note_zh = "已直连巨潮资讯网（CNINFO）拉取该公司最新法定公告原文链接。"
                else:
                    quality_status = "LINK_ONLY"
                    source_note_zh = "A 股法定披露以巨潮资讯网为准，下方提供直达该公司官方公告页的快捷入口。"
            except Exception as exc:
                logger.debug("CNINFO announcements fetch skipped for %s: %s", canon, type(exc).__name__)
                quality_status = "LINK_ONLY"
                source_note_zh = "A 股法定披露以巨潮资讯网为准，下方提供直达该公司官方公告页的快捷入口。"
            try:
                from data_gateway.cn_phase2_sources import fetch_cn_investor_qa

                qa_res = fetch_cn_investor_qa(canon, limit=min(10, limit), timeout=timeout)
                if qa_res.get("items"):
                    investor_qa = list(qa_res["items"])
            except Exception as exc:
                logger.debug("CN investor Q&A fetch skipped for %s: %s", canon, type(exc).__name__)
        else:
            quality_status = "LINK_ONLY"
            source_note_zh = "A 股法定披露以巨潮资讯网为准，下方提供直达该公司官方公告页的快捷入口。"
    elif market == "hk_equity":
        quality_status = "LINK_ONLY"
        source_note_zh = "港股法定披露以港交所披露易（HKEXnews）为准，下方提供直达官方公告页的快捷入口。"
    else:
        quality_status = "NOT_APPLICABLE"
        source_note_zh = "加密现货资产不属于传统上市公司，没有 SEC/交易所财报与高管增减持披露。"

    official_links = build_official_disclosure_links(canon, cik=cik)

    return {
        "as_of": now_iso,
        "symbol": canon,
        "market": market,
        "cik": cik,
        "quality_status": quality_status,
        "source_tier": "S0" if market in ("us_equity", "a_share", "hk_equity") else "S2",
        "plain_summary_zh": source_note_zh,
        "themes": themes,
        "official_links": official_links,
        "filings": filings,
        "insider_transactions": insider_transactions,
        "investor_qa": investor_qa,
        "insider_reading_guide_zh": (
            "看高管买卖请牢记一条：只有「高管自掏腰包在公开市场买入（代码 P）」才算真金白银看多；"
            "公司发的股权激励（A）、期权行权（M）、归属代扣税（F）和提前排期的 10b5-1 减持，都不代表临时看多或看空。"
        ),
        # A62: Strictly honest — ZERO fabricated analyst consensus or target prices!
        "analyst_consensus": {
            "status": "UNAVAILABLE",
            "consensus_eps": None,
            "target_price_mean": None,
            "analyst_count": None,
            "plain_note_zh": (
                "华尔街/机构分析师一致预期属于付费版权数据，当前免费版暂未接入，因此系统不会编造“一致目标价”或“盈利预测”。"
            ),
        },
    }
