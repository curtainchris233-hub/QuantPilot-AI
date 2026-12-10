import logging
import os
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException

from config import settings
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from runtime_config import get_runtime_config
from scoring.financial_semantics import (
    CORPORATE_FINANCIAL_INPUT_KEYS,
    CORPORATE_FINANCIAL_INPUT_LABELS_ZH,
    PE_APPLICABLE,
    PE_MISSING,
    PE_STATUS_LABELS_ZH,
    RISK_INPUT_KEYS,
    RISK_INPUT_LABELS_ZH,
)
from scoring.fusion import ScoreFusionEngine, _market_benchmark_symbol, build_score_cache_key
from services import score_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/screener", tags=["Stock Screener"])

# Default core US universe (21 high-liquidity US leaders — backward-compatible with screener/E2E contracts)
SCREENER_UNIVERSE: List[str] = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AMD", "AVGO", "COST", "NFLX", "PLTR", "QCOM", "TXN",
    "CRM", "INTC", "MU", "SMCI", "UBER", "PANW", "COIN",
]

# Expanded 57-stock US cross-sector universe merging Longbridge 00｜核心投资池 + non-tech blue chips
US_BROAD_UNIVERSE: List[str] = list(
    dict.fromkeys(
        SCREENER_UNIVERSE
        + [
            "TSM", "ASML", "LRCX", "AMAT", "KLAC", "MRVL", "STX",
            "ANET", "COHR", "LITE", "CRDO", "VRT", "ETN", "GEV", "CEG",
            "RKLB", "ASTS", "NBIS",
            "LLY", "JPM", "WMT", "V", "MA", "XOM", "CVX", "UNH",
            "JNJ", "MRK", "CAT", "HD", "SHOP", "SPOT", "CME", "VRTX",
            "DHR", "BSX",
        ]
    )
)

US_ETF_UNIVERSE: List[str] = [
    "QQQ", "SPY", "VOO", "IWM", "SMH", "XLK", "XLE",
    "XLF", "VFH", "XLV", "GLD", "TLT", "SGOV", "SHY",
]

# These assets are ETFs by product identity (not by a guessed ticker shape).
# The US_ETF pool contributes its complete catalog; the CN/HK broad pools also
# contain these explicitly known exchange-traded funds.
KNOWN_ETF_SYMBOLS = set(US_ETF_UNIVERSE) | {"510300.SH", "2800.HK", "3033.HK"}

# Candidate US universe (105 high-liquidity S&P 500 & NASDAQ 100 cross-sector stocks for V2.0 Phase 1)
US_CANDIDATE_UNIVERSE: List[str] = list(
    dict.fromkeys(
        US_BROAD_UNIVERSE
        + [
            "ORCL", "ADBE", "NOW", "INTU", "SNPS", "CDNS", "CRWD", "DDOG", "SNOW", "NET",
            "APP", "TTD", "MELI", "BKNG", "ABNB", "DASH", "PYPL", "SQ", "COIN", "HOOD",
            "BAC", "GS", "MS", "BLK", "SPGI", "ICE", "SCHW", "AXP", "BRK-B", "PGR",
            "ABBV", "TMO", "ISRG", "AMGN", "GILD", "REGN", "ELV", "SYK", "MDT", "PFE",
            "PG", "KO", "PEP", "MCD", "SBUX", "NKE", "LOW", "TJX", "DIS", "CMCSA",
            "GE", "HON", "UNP", "DE", "LMT", "RTX", "BA", "LIN", "FCX", "NEE",
            "COP", "SLB", "EOG", "MPC", "PSX",
        ]
    )
)

MARKET_POOLS: Dict[str, Dict[str, Any]] = {
    "US": {
        "id": "US",
        "label_zh": "美股核心池",
        "market": "us_equity",
        "symbols": SCREENER_UNIVERSE,
        "description_zh": "标普 500 与纳指 100 高流动性核心科技与消费龙头（21 只）",
    },
    "US_BROAD": {
        "id": "US_BROAD",
        "label_zh": "美股跨行业均衡池",
        "market": "us_equity",
        "symbols": US_BROAD_UNIVERSE,
        "description_zh": "融合长桥核心投资池、算力基建与医疗/金融/消费/工业能源蓝筹（57 只）",
    },
    "US_CANDIDATE": {
        "id": "US_CANDIDATE",
        "label_zh": "美股标普500/纳指100候选池",
        "market": "us_equity",
        "symbols": US_CANDIDATE_UNIVERSE,
        "description_zh": "覆盖科技/半导体/云软件/医疗/金融/消费/工业/能源的 100+ 只高流动性美股候选池",
    },
    "US_ETF": {
        "id": "US_ETF",
        "label_zh": "美股宏观与股债金 ETF 池",
        "market": "us_equity",
        "symbols": US_ETF_UNIVERSE,
        "description_zh": "宽基指数、核心行业及黄金/长债/超短美债（GLD/TLT/SGOV/SHY）防御轮动池（14 只）",
    },
    "CN": {
        "id": "CN",
        "label_zh": "A 股核心池",
        "market": "a_share",
        "symbols": [
            "600519.SH", "300750.SZ", "000001.SZ", "600036.SH", "002594.SZ",
            "601318.SH", "000858.SZ", "688981.SH", "300308.SZ", "600900.SH",
            "510300.SH",
        ],
        "description_zh": "沪深龙头个股与核心宽基 ETF（T+1 / 涨跌停制度适配）",
    },
    "HK": {
        "id": "HK",
        "label_zh": "港股重点池",
        "market": "hk_equity",
        "symbols": [
            "0700.HK", "9988.HK", "3690.HK", "1810.HK", "0981.HK",
            "1211.HK", "9618.HK", "2800.HK", "3033.HK",
        ],
        "description_zh": "恒生科技与港股核心资产池（整手交易与印花税口径）",
    },
    "CRYPTO": {
        "id": "CRYPTO",
        "label_zh": "加密现货池",
        "market": "crypto",
        "symbols": [
            "BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "LINK-USDT",
            "AVAX-USDT", "XRP-USDT", "ADA-USDT", "DOGE-USDT", "SUI-USDT",
        ],
        "description_zh": "10 大主流高流动性加密现货交易对（7×24h 零杠杆，不套用股票 PE/PB 财报指标）",
    },
}

THEME_POOLS: Dict[str, Dict[str, Any]] = {
    "semiconductor": {
        "id": "semiconductor",
        "label_zh": "半导体与晶圆设备",
        "symbols": ["NVDA", "TSM", "AVGO", "AMD", "ASML", "QCOM", "TXN", "AMAT", "MU", "0981.HK", "688981.SH"],
        "description_zh": "GPU/ASIC 设计、先进制程代工与半导体设备龙头",
    },
    "ai_infra": {
        "id": "ai_infra",
        "label_zh": "AI 算力基础设施",
        "symbols": ["NVDA", "AVGO", "MSFT", "GOOGL", "AMZN", "META", "ORCL", "DELL", "SMCI", "0700.HK", "9988.HK"],
        "description_zh": "超大规模云厂商、AI 服务器与算力网络基础设施",
    },
    "optical": {
        "id": "optical",
        "label_zh": "光通信与高速互联",
        "symbols": ["COHR", "LITE", "ANET", "CIEN", "GLW", "300308.SZ", "300502.SZ", "002281.SZ"],
        "description_zh": "800G/1.6T 光模块、交换机与数据中心高速互联",
    },
    "liquid_cooling": {
        "id": "liquid_cooling",
        "label_zh": "液冷与数据中心温控",
        "symbols": ["VRT", "MOD", "TT", "JCI", "SMCI", "300499.SZ", "002837.SZ"],
        "description_zh": "高功率机柜液冷散热与精密温控系统",
    },
    "power": {
        "id": "power",
        "label_zh": "电力电网与核能基荷",
        "symbols": ["CEG", "VST", "NRG", "GEV", "ETN", "NEE", "600900.SH", "601985.SH"],
        "description_zh": "AI 数据中心基荷电力、核电独立发电商与电网变压器",
    },
    "storage": {
        "id": "storage",
        "label_zh": "HBM 与企业级存储",
        "symbols": ["MU", "WDC", "STX", "NTAP", "PSTG", "688525.SH", "603986.SH"],
        "description_zh": "HBM 高带宽内存、NAND/HDD 与企业级全闪存储",
    },
}

# Verifiable per-market capability manifest (P3-01 / T23)
MARKET_CAPABILITY_MATRIX: List[Dict[str, Any]] = [
    {
        "market": "US",
        "label_zh": "美股 (NYSE / NASDAQ)",
        "searchable": True,
        "quote": True,
        "research": True,
        "prediction_5y": True,
        "screener": True,
        "backtest": True,
        "shadow_paper": True,
        "valuation_applicable": True,
        "notes_zh": "支持 Yahoo/Nasdaq/SEC EDGAR 财报与期权墙；遵循美东夏令时及提前收盘日历。",
    },
    {
        "market": "CN",
        "label_zh": "A 股 (沪深主板/科创/创业板)",
        "searchable": True,
        "quote": True,
        "research": True,
        "prediction_5y": True,
        "screener": True,
        "backtest": True,
        "shadow_paper": True,
        "valuation_applicable": True,
        "notes_zh": "适配 T+1、±10%/±20% 涨跌停、科创板 200 股起购、印花税与午休 11:30–13:00。",
    },
    {
        "market": "HK",
        "label_zh": "港股 (HKEX)",
        "searchable": True,
        "quote": True,
        "research": True,
        "prediction_5y": True,
        "screener": True,
        "backtest": True,
        "shadow_paper": True,
        "valuation_applicable": True,
        "notes_zh": "区分 HKD 市值币种与 CNY 财报币种，适配双边印花税、手数与半日市规则。",
    },
    {
        "market": "CRYPTO",
        "label_zh": "加密现货 & 链上资产",
        "searchable": True,
        "quote": True,
        "research": True,
        "prediction_5y": True,
        "screener": True,
        "backtest": True,
        "shadow_paper": True,
        "valuation_applicable": False,
        "notes_zh": "7×24h 连续自然日交易；PE/PB/ROE 显式标为 N/A；链上资产按 (chain, contract_address) 独立执行 6 维现货前置风控。",
    },
]

SORTABLE_FIELDS = {
    "composite_score",
    "investment_score",
    "timing_score",
    "risk_score",
    "price",
    "change_percent",
    "market_cap",
    "pe_ratio",
    "pb_ratio",
}


def _positive_or_none(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if (f > 0.0 and f == f) else None
    except (TypeError, ValueError):
        return None


def _nonzero_or_none(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if (f != 0.0 and f == f) else None
    except (TypeError, ValueError):
        return None


#: 单次扫描的标的数量上限。默认整池扫描；只有调用方显式 max_symbols 才截取。
MAX_SCAN_SYMBOLS = 1000
SYNC_SCAN_MAX_SYMBOLS = 35


class ScreenerScanCancelled(RuntimeError):
    """Raised when an asynchronous screener job is cancelled cooperatively."""


def _resolve_target_universe(filters: Dict[str, Any]) -> tuple[List[str], str, str]:
    """Return ``(symbols, pool_id, pool_label_zh)``."""
    custom_raw = filters.get("custom_symbols") or filters.get("symbols")
    if isinstance(custom_raw, list) and custom_raw:
        # QP-005：曾经固定只取前 40 个（custom_raw[:40]），第 41 个起被静默丢弃。
        # 现在按调用方给出的范围处理：未给 max_symbols 就处理全部，给了就明确截取并在标题里写清。
        cleaned: List[str] = []
        skipped: List[str] = []
        seen: set[str] = set()
        for raw_s in custom_raw:
            s_str = str(raw_s or "").strip()
            if not s_str:
                continue
            try:
                canonical = resolve_symbol_identity(s_str)["canonical"]
            except InvalidSymbolError:
                skipped.append(s_str)
                continue
            if canonical not in seen:
                seen.add(canonical)
                cleaned.append(canonical)
        if not cleaned:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "EMPTY_CUSTOM_UNIVERSE",
                    "message": "自定义标的池未包含任何合法标的代码。",
                    "skipped_examples": skipped[:5],
                },
            )
        explicit_max = filters.get("max_symbols")
        scoped = cleaned
        label = f"自定义标的池（{len(cleaned)} 只）"
        if explicit_max:
            try:
                limit = max(1, min(int(explicit_max), MAX_SCAN_SYMBOLS))
            except (TypeError, ValueError):
                limit = len(cleaned)
            if limit < len(cleaned):
                scoped = cleaned[:limit]
                label = f"自定义标的池（按 max_symbols 扫描前 {len(scoped)} / 共 {len(cleaned)} 只）"
        if skipped:
            label = f"{label}，{len(skipped)} 个代码无法识别已跳过"
        return scoped, "CUSTOM", label

    watchlist_ref = str(filters.get("watchlist_group") or filters.get("universe_ref") or "").strip()
    if watchlist_ref:
        from engine.universe_resolver import resolve_universe

        try:
            # QP-005：原先把扫描范围硬压在 [5, 60]，选了「全部自选」也只会扫 60 个且不说明。
            # 现在默认按完整池解析，只有调用方显式给 max_symbols 才截取，并在标题里写明比例。
            explicit_max = filters.get("max_symbols")
            try:
                requested = int(explicit_max) if explicit_max else MAX_SCAN_SYMBOLS
            except (TypeError, ValueError):
                requested = MAX_SCAN_SYMBOLS
            max_syms = max(5, min(requested, MAX_SCAN_SYMBOLS))
            full_syms, norm_ref, label_zh, _ = resolve_universe(
                universe_ref=watchlist_ref,
                max_symbols=MAX_SCAN_SYMBOLS,
            )
            if full_syms:
                if max_syms < len(full_syms):
                    label_zh = f"{label_zh}（按 max_symbols 扫描前 {max_syms} / 共 {len(full_syms)} 只）"
                    return full_syms[:max_syms], norm_ref, label_zh
                return full_syms, norm_ref, label_zh
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "WATCHLIST_GROUP_NOT_FOUND", "message": str(exc)},
            ) from exc

    theme_key = str(filters.get("theme") or "").strip().lower()
    if theme_key and theme_key in THEME_POOLS:
        tp = THEME_POOLS[theme_key]
        return list(tp["symbols"]), f"theme:{theme_key}", tp["label_zh"]

    market_key = str(filters.get("market") or "").strip().upper()
    if market_key == "ALL":
        merged: List[str] = []
        for mp in MARKET_POOLS.values():
            for s in mp["symbols"]:
                if s not in merged:
                    merged.append(s)
        return merged, "ALL", f"跨市场综合池（{len(merged)} 只）"
    if market_key in MARKET_POOLS:
        mp = MARKET_POOLS[market_key]
        return list(mp["symbols"]), market_key, mp["label_zh"]

    return list(SCREENER_UNIVERSE), "US", "美股核心池"


def _build_primary_driver_zh(
    inv: float,
    tim: float,
    rsk: float,
    comp: float,
    is_crypto: bool,
    inv_status: Optional[str],
) -> str:
    """Explain in one concise phrase why composite_score differs from individual dimensions (P1-03)."""
    if is_crypto:
        if rsk >= 68:
            return f"高波动回撤风险 ({rsk:.1f}) 触发风险折价；加密资产不适用财报 PE/PB"
        if tim >= 65:
            return f"量价时机偏强 ({tim:.1f})；投资分固定中性 50（无公司财报）"
        return f"量价时机 {tim:.1f} · 波动风险 {rsk:.1f}（财报维度 N/A）"

    notes: List[str] = []
    if inv >= 75 and tim < 45:
        notes.append(f"基本面优异 ({inv:.1f})，但短线交易时机偏弱 ({tim:.1f}) 拉低综合分")
    elif tim >= 70 and inv < 50:
        notes.append(f"技术时机占优 ({tim:.1f})，但财报价值偏弱 ({inv:.1f})")
    elif inv >= 70 and tim >= 60:
        notes.append(f"基本面 ({inv:.1f}) 与技术时机 ({tim:.1f}) 双重占优")
    else:
        notes.append(f"价值 {inv:.1f} × 时机 {tim:.1f} 加权合成")

    if rsk >= 65:
        notes.append(f"风险指数偏高 ({rsk:.1f}) 扣减综合分")
    elif rsk <= 35:
        notes.append(f"低波动防守 ({rsk:.1f})")

    if inv_status == "NOT_APPLICABLE_ASSET":
        notes.append("ETF/指数无单一公司财报，公司估值输入不适用")
    elif inv_status not in (None, "OK", "NOT_APPLICABLE_CRYPTO"):
        notes.append("部分财报缺项按中性 50 降级")
    return "；".join(notes)


def _resolve_asset_class_override(
    filters: Dict[str, Any],
    canonical: str,
    market: str,
    pool_id: str,
) -> str:
    """Resolve the semantic asset class from explicit metadata, never from a coverage target."""
    requested = str(filters.get("asset_class_override") or "").strip().lower()
    if requested in {"equity", "etf", "fund", "index", "crypto"}:
        return requested
    if market == "crypto":
        return "crypto"
    if pool_id.upper() == "US_ETF" or canonical.upper() in KNOWN_ETF_SYMBOLS:
        return "etf"
    return "equity"


def _structured_keys(
    provenance: Dict[str, Any],
    structured_key: str,
    legacy_key: str,
    allowed: tuple[str, ...],
) -> List[str]:
    """Prefer structured keys, with a bounded legacy-string fallback for old cached payloads."""
    raw_structured = provenance.get(structured_key)
    if isinstance(raw_structured, list):
        keys = [str(item).strip() for item in raw_structured if str(item).strip() in allowed]
    else:
        raw_legacy = provenance.get(legacy_key)
        legacy = raw_legacy if isinstance(raw_legacy, list) else []
        keys = [
            key
            for key in allowed
            if any(str(item).startswith(f"{key}（") or str(item) == key for item in legacy)
        ]
    return [key for key in allowed if key in set(keys)]


def _labels_for_keys(keys: List[str], labels: Dict[str, str]) -> List[str]:
    return [labels.get(key, key) for key in keys]


from schemas.screener import ScreenerScanResponse, ScreenerUniverseResponse


@router.get(
    "/universe",
    response_model=ScreenerUniverseResponse,
    response_model_exclude_unset=True,
)
def get_universe():
    """Return default universe plus multi-market pools, industry theme pools, Watchlist groups, and capability matrix."""
    wl_total = None
    wl_groups: List[Dict[str, Any]] = []
    try:
        from engine.universe_resolver import list_all_universe_options

        opts = list_all_universe_options()
        wl_total = opts.get("watchlist_total")
        wl_groups = opts.get("watchlist_groups") or []
    except Exception:
        pass

    return {
        "symbols": SCREENER_UNIVERSE,
        "count": len(SCREENER_UNIVERSE),
        "markets": list(MARKET_POOLS.values()),
        "themes": list(THEME_POOLS.values()),
        "watchlist_total": wl_total,
        "watchlist_groups": wl_groups,
        "capabilities": MARKET_CAPABILITY_MATRIX,
    }


def execute_screener_scan(
    filters: Dict[str, Any],
    *,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    Filters the selected market/theme universe by 3D score, PE and sort order.

    Honesty guarantees (P0-04, P1-03, P1-08, P3-01):
    - Reads real market_cap / PE / PB from `scores.fundamentals_summary` with quote fallback;
      missing values stay strictly `None` (never `0.0` / `$0`).
    - Crypto assets mark `valuation_applicable=False` and `pe_ratio=None, pb_ratio=None` (`N/A`).
    - Returns `all_items` alongside filtered `items` and top-5 `near_misses` so the UI can
      re-sort, inspect excluded/near-miss candidates, or click "查看全部" in 0ms without re-scanning.
    """
    filters = filters or {}
    min_inv = float(filters.get("min_investment_score", 0.0) if filters.get("min_investment_score") is not None else 0.0)
    min_tim = float(filters.get("min_timing_score", 0.0) if filters.get("min_timing_score") is not None else 0.0)
    max_risk = float(filters.get("max_risk_score", 100.0) if filters.get("max_risk_score") is not None else 100.0)
    min_comp = float(filters.get("min_composite_score", 0.0) if filters.get("min_composite_score") is not None else 0.0)
    max_pe = float(filters.get("max_pe", 999.0) if filters.get("max_pe") is not None else 999.0)
    sort_by = str(filters.get("sort_by") or "composite_score")
    sort_desc = bool(filters.get("sort_desc", True))
    complete_analysis_only = bool(filters.get("complete_analysis_only", False))
    if sort_by not in SORTABLE_FIELDS:
        sort_by = "composite_score"

    target_symbols, pool_id, pool_label = _resolve_target_universe(filters)
    total_symbols = len(target_symbols)

    def _report_progress(done: int, stage: str = "SCANNING_UNIVERSE") -> None:
        if progress_cb is not None:
            progress_cb(min(max(0, int(done)), total_symbols), max(1, total_symbols), stage)

    def _raise_if_cancelled() -> None:
        if cancel_check is not None and cancel_check():
            raise ScreenerScanCancelled("SCREENER_SCAN_CANCELLED")

    _report_progress(0, "PREPARING_DATA")
    _raise_if_cancelled()

    # Prefetch shared market overview and regional benchmark bars once outside per-symbol evaluation
    try:
        shared_overview = gateway.get_market_overview()
    except Exception:
        shared_overview = None

    bench_cache: Dict[str, Any] = {}
    for sym in target_symbols:
        try:
            m_type = resolve_symbol_identity(sym)["market"]
            b_sym = _market_benchmark_symbol(m_type)
            if b_sym not in bench_cache:
                if hasattr(gateway, "get_bars_with_provenance"):
                    b_bars, _ = gateway.get_bars_with_provenance(b_sym, period="1y", interval="1d", force_refresh=False)
                else:
                    b_bars = gateway.get_historical_bars(b_sym, period="1y")
                bench_cache[b_sym] = b_bars or []
        except Exception:
            pass
    _report_progress(0, "SCANNING_UNIVERSE")
    _raise_if_cancelled()

    def _eval_one(sym: str) -> Dict[str, Any]:
        ident = resolve_symbol_identity(sym)
        canonical = ident["canonical"]
        quote = gateway.get_quote(canonical)
        quality = quote.get("quality_status")
        price = _positive_or_none(quote.get("price"))
        if price is None or quality == "UNAVAILABLE":
            return {"_kind": "no_price", "symbol": sym, "message": "行情不可用，已排除"}

        b_sym = _market_benchmark_symbol(ident["market"])
        pre: Dict[str, Any] = {"quote": quote}
        if shared_overview is not None:
            pre["overview"] = shared_overview
        if canonical != b_sym and b_sym in bench_cache:
            pre["benchmark_bars"] = bench_cache[b_sym]

        natural_asset_class = _resolve_asset_class_override(
            {}, canonical, ident["market"], pool_id
        )
        asset_class = _resolve_asset_class_override(
            filters, canonical, ident["market"], pool_id
        )
        scores = None
        if asset_class == natural_asset_class:
            cached = score_cache.get_score(canonical)
            if cached is not None:
                cached_fund = cached.get("fundamentals_summary") or {}
                runtime_sw = (get_runtime_config() or {}).get("scoring_weights") or {}
                expected_cache_key = build_score_cache_key(canonical, runtime_sw)
                actual_cache_key = (cached.get("calculation_trace") or {}).get("cache_key")
                cached_asset_class = str(cached_fund.get("asset_class") or "").strip().lower()
                if (
                    actual_cache_key == expected_cache_key
                    and cached_asset_class == natural_asset_class
                ):
                    scores = cached
        if scores is None:
            scores = ScoreFusionEngine.evaluate_symbol(
                canonical,
                save_to_db=False,
                _prefetched=pre,
                asset_class_override=asset_class,
            )
            if asset_class == natural_asset_class:
                score_cache.put_score(canonical, scores)
        fund_sum = scores.get("fundamentals_summary") or {}
        is_crypto = ident["market"] == "crypto"
        is_non_corporate = asset_class in {"crypto", "etf", "fund", "index"}

        mkt_cap = _positive_or_none(fund_sum.get("market_cap"))
        if mkt_cap is None:
            mkt_cap = _positive_or_none(quote.get("market_cap"))

        if is_non_corporate:
            pe_val: Optional[float] = None
            pb_val: Optional[float] = None
        else:
            pe_val = _nonzero_or_none(fund_sum.get("pe_ttm"))
            if pe_val is None:
                pe_val = _nonzero_or_none(quote.get("pe_ratio"))
            pb_val = _positive_or_none(fund_sum.get("pb"))
            if pb_val is None:
                pb_val = _positive_or_none(quote.get("pb_ratio"))

        inv_prov = (scores.get("provenance") or {}).get("investment") or {}
        rsk_prov = (scores.get("provenance") or {}).get("risk") or {}
        score_method = inv_prov.get("method") or "measured_v2"
        score_status = (scores.get("data_quality") or {}).get("score_status") or "OK"
        inputs_complete = bool((scores.get("data_quality") or {}).get("inputs_complete", score_status == "OK"))
        financial_inputs = list(CORPORATE_FINANCIAL_INPUT_KEYS)
        measured_financial = (inv_prov.get("measured_inputs") or {})
        pe_ttm_status = (
            inv_prov.get("pe_ttm_status")
            or fund_sum.get("pe_ttm_status")
            or (PE_APPLICABLE if pe_val is not None else PE_MISSING)
        )
        pe_ttm_label_zh = (
            inv_prov.get("pe_ttm_label_zh")
            or fund_sum.get("pe_ttm_label_zh")
            or PE_STATUS_LABELS_ZH.get(pe_ttm_status, "未标注")
        )
        not_applicable_inputs = _structured_keys(
            inv_prov,
            "not_applicable_input_keys",
            "not_applicable_inputs",
            CORPORATE_FINANCIAL_INPUT_KEYS,
        )
        if pe_ttm_status not in (PE_APPLICABLE, PE_MISSING) and "pe_ttm" not in not_applicable_inputs:
            not_applicable_inputs.append("pe_ttm")
        if is_non_corporate:
            not_applicable_inputs = [
                key for key in financial_inputs if key in set(not_applicable_inputs)
            ]
            if not not_applicable_inputs:
                not_applicable_inputs = list(financial_inputs)
        not_applicable_set = set(not_applicable_inputs)
        applicable_financial_inputs = [
            key for key in financial_inputs if key not in not_applicable_set
        ]
        measured_financial_count = sum(
            1 for key in applicable_financial_inputs if measured_financial.get(key) is not None
        )
        financial_inputs_expected = len(applicable_financial_inputs)
        missing_financial = [
            key for key in applicable_financial_inputs if measured_financial.get(key) is None
        ]
        if financial_inputs_expected == 0:
            financial_coverage_pct: Optional[float] = None
            financial_coverage_status = "NOT_APPLICABLE"
        else:
            financial_coverage_pct = round(
                measured_financial_count / financial_inputs_expected * 100.0,
                1,
            )
            if missing_financial:
                financial_coverage_status = "PARTIAL" if measured_financial_count else "UNAVAILABLE"
            else:
                financial_coverage_status = "COMPLETE"

        risk_not_applicable_inputs = _structured_keys(
            rsk_prov,
            "not_applicable_input_keys",
            "not_applicable_inputs",
            RISK_INPUT_KEYS,
        )
        risk_unavailable_inputs = _structured_keys(
            rsk_prov,
            "unavailable_input_keys",
            "unavailable_inputs",
            RISK_INPUT_KEYS,
        )
        if not risk_unavailable_inputs:
            heuristics = rsk_prov.get("heuristic_components")
            if isinstance(heuristics, list):
                risk_unavailable_inputs = [
                    key for key in RISK_INPUT_KEYS if key in set(map(str, heuristics))
                ]
        if is_non_corporate:
            for key in ("valuation_risk", "event_risk"):
                if key not in risk_not_applicable_inputs:
                    risk_not_applicable_inputs.append(key)
            risk_unavailable_inputs = [
                key for key in risk_unavailable_inputs if key not in {"valuation_risk", "event_risk"}
            ]
        elif pe_ttm_status not in (PE_APPLICABLE, PE_MISSING):
            if "valuation_risk" not in risk_not_applicable_inputs:
                risk_not_applicable_inputs.append("valuation_risk")
            risk_unavailable_inputs = [
                key for key in risk_unavailable_inputs if key != "valuation_risk"
            ]

        analysis_complete = bool(
            inputs_complete
            and not missing_financial
            and not risk_unavailable_inputs
            and score_status != "UNAVAILABLE"
        )
        analysis_status = "COMPLETE" if analysis_complete else "PARTIAL"
        reason_parts: List[str] = []
        if missing_financial:
            reason_parts.append(f"财务缺失 {len(missing_financial)} 项")
        if risk_unavailable_inputs:
            reason_parts.append(f"风险输入缺失 {len(risk_unavailable_inputs)} 项")
        if not reason_parts and score_status not in ("OK", "UNAVAILABLE"):
            reason_parts.append("数据质量未达完整")
        if analysis_complete:
            analysis_status_reason_zh = (
                "无适用的公司财报输入；风险输入完整"
                if financial_inputs_expected == 0
                else "适用财务与风险输入均已获取"
            )
        else:
            analysis_status_reason_zh = "；".join(reason_parts) or "分析输入不完整"
        next_earnings_days = (
            None
            if is_non_corporate
            else (
                rsk_prov.get("measured_inputs", {}).get("next_earnings_days")
                if isinstance(rsk_prov.get("measured_inputs"), dict)
                else fund_sum.get("next_earnings_days")
            )
        )
        if next_earnings_days is None and not is_non_corporate:
            next_earnings_days = fund_sum.get("next_earnings_days")

        inv_s = float(scores["investment_score"])
        tim_s = float(scores["timing_score"])
        rsk_s = float(scores["risk_score"])
        comp_s = float(scores["composite_score"])

        return {
            "_kind": "item",
            "item": {
                "symbol": canonical,
                "name": quote.get("name") or scores.get("name") or canonical,
                "market": ident["market"],
                "asset_class": asset_class,
                "currency": quote.get("currency") or ident["currency"],
                "valuation_applicable": not is_non_corporate,
                "price": round(price, 4),
                "change_percent": round(float(quote.get("change_percent") or 0.0), 2),
                "price_as_of": quote.get("updated_at"),
                "price_quality": quality,
                "market_cap": mkt_cap,
                "pe_ratio": round(pe_val, 2) if pe_val is not None else None,
                "pb_ratio": round(pb_val, 2) if pb_val is not None else None,
                "investment_score": inv_s,
                "timing_score": tim_s,
                "risk_score": rsk_s,
                "composite_score": comp_s,
                "score_status": score_status,
                "inputs_complete": inputs_complete,
                "analysis_status": analysis_status,
                "analysis_status_reason_zh": analysis_status_reason_zh,
                "formal_rank_eligible": analysis_complete,
                "financial_inputs_measured": measured_financial_count,
                "financial_inputs_expected": financial_inputs_expected,
                "financial_coverage_pct": financial_coverage_pct,
                "financial_coverage_status": financial_coverage_status,
                "missing_financial_inputs": missing_financial,
                "investment_unavailable_inputs": missing_financial,
                "investment_unavailable_input_labels_zh": _labels_for_keys(
                    missing_financial, CORPORATE_FINANCIAL_INPUT_LABELS_ZH
                ),
                "risk_unavailable_inputs": risk_unavailable_inputs,
                "risk_unavailable_input_labels_zh": _labels_for_keys(
                    risk_unavailable_inputs, RISK_INPUT_LABELS_ZH
                ),
                "not_applicable_inputs": not_applicable_inputs,
                "not_applicable_input_labels_zh": _labels_for_keys(
                    not_applicable_inputs, CORPORATE_FINANCIAL_INPUT_LABELS_ZH
                ),
                "risk_not_applicable_inputs": risk_not_applicable_inputs,
                "risk_not_applicable_input_labels_zh": _labels_for_keys(
                    risk_not_applicable_inputs, RISK_INPUT_LABELS_ZH
                ),
                "pe_ttm_status": pe_ttm_status,
                "pe_ttm_label_zh": pe_ttm_label_zh,
                "next_earnings_days": next_earnings_days,
                "score_method": score_method,
                "fundamentals_status": inv_prov.get("status"),
                "risk_inputs_status": rsk_prov.get("status"),
                "primary_driver_zh": _build_primary_driver_zh(
                    inv_s, tim_s, rsk_s, comp_s, is_crypto, inv_prov.get("status")
                ),
            },
        }

    all_items: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    excluded: Dict[str, int] = {
        "investment": 0,
        "timing": 0,
        "risk": 0,
        "composite": 0,
        "pe": 0,
        "no_price": 0,
        "incomplete_data": 0,
    }

    # 逐标的评估是网络密集型（行情 / 财报），串行会让首屏从 ~5 秒变成 ~24 秒。
    # SQLite 本地模式也允许并发，但降低并发度，减少写锁竞争；测试里保持串行以稳定断言。
    use_threads = bool(len(target_symbols) > 1 and not os.environ.get("PYTEST_CURRENT_TEST"))
    max_workers = min(6, len(target_symbols))
    if "sqlite" in settings.DATABASE_URL.lower():
        max_workers = min(4, len(target_symbols))
    raw_outcomes: List[Dict[str, Any]] = []
    if use_threads:
        pool = ThreadPoolExecutor(max_workers=max_workers)
        ordered_res: List[Optional[Dict[str, Any]]] = [None] * total_symbols
        pending: Dict[Any, int] = {}
        next_index = 0
        try:
            def _submit_next() -> None:
                nonlocal next_index
                if next_index >= total_symbols:
                    return
                idx = next_index
                pending[pool.submit(_eval_one, target_symbols[idx])] = idx
                next_index += 1

            for _ in range(max_workers):
                _submit_next()

            completed = 0
            while pending:
                _raise_if_cancelled()
                done, _ = wait(
                    pending.keys(),
                    timeout=0.2,
                    return_when=FIRST_COMPLETED,
                )
                if not done:
                    continue
                for fut in done:
                    idx = pending.pop(fut)
                    sym_k = target_symbols[idx]
                    try:
                        ordered_res[idx] = fut.result()
                    except Exception as exc:
                        logger.warning("Screener evaluation failed for %s: %s", sym_k, exc)
                        ordered_res[idx] = {
                            "_kind": "error",
                            "symbol": sym_k,
                            "message": f"评估失败：{type(exc).__name__}",
                        }
                    completed += 1
                    _report_progress(completed, "SCANNING_UNIVERSE")
                    _submit_next()

            raw_outcomes = [
                outcome
                if outcome is not None
                else {
                    "_kind": "error",
                    "symbol": target_symbols[idx],
                    "message": "评估失败：未知错误",
                }
                for idx, outcome in enumerate(ordered_res)
            ]
        finally:
            # Cancellation must release the durable worker immediately. Running
            # market-data calls cannot be force-killed safely, but no queued
            # symbols should start after the user has cancelled the scan.
            for future in list(pending):
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
    else:
        for idx, s in enumerate(target_symbols, start=1):
            _raise_if_cancelled()
            try:
                raw_outcomes.append(_eval_one(s))
            except Exception as exc:
                logger.warning("Screener evaluation failed for %s: %s", s, exc)
                raw_outcomes.append({"_kind": "error", "symbol": s, "message": f"评估失败：{type(exc).__name__}"})
            _report_progress(idx, "SCANNING_UNIVERSE")
    _raise_if_cancelled()

    results: List[Dict[str, Any]] = []
    near_miss_candidates: List[Dict[str, Any]] = []

    for out in raw_outcomes:
        kind = out.get("_kind")
        if kind == "no_price":
            errors.append({"symbol": out["symbol"], "message": out["message"]})
            excluded["no_price"] += 1
            continue
        if kind == "error":
            errors.append({"symbol": out["symbol"], "message": out["message"]})
            continue

        row = out["item"]
        all_items.append(row)

        if complete_analysis_only and row.get("analysis_status") != "COMPLETE":
            excluded["incomplete_data"] += 1
            continue

        # Evaluate ALL failed thresholds to support accurate Near-Miss ranking (P1-03)
        miss_reasons: List[str] = []
        gap_score = 0.0
        first_bucket: Optional[str] = None

        if row["investment_score"] < min_inv:
            diff = round(min_inv - row["investment_score"], 1)
            miss_reasons.append(f"投资价值差 {diff:.1f} 分（{row['investment_score']:.1f} < {min_inv:.0f}）")
            gap_score += diff
            first_bucket = first_bucket or "investment"
        if row["timing_score"] < min_tim:
            diff = round(min_tim - row["timing_score"], 1)
            miss_reasons.append(f"交易时机差 {diff:.1f} 分（{row['timing_score']:.1f} < {min_tim:.0f}）")
            gap_score += diff
            first_bucket = first_bucket or "timing"
        if row["risk_score"] > max_risk:
            diff = round(row["risk_score"] - max_risk, 1)
            miss_reasons.append(f"风险超标 {diff:.1f} 分（{row['risk_score']:.1f} > {max_risk:.0f}）")
            gap_score += diff
            first_bucket = first_bucket or "risk"
        if row["composite_score"] < min_comp:
            diff = round(min_comp - row["composite_score"], 1)
            miss_reasons.append(f"综合评分差 {diff:.1f} 分（{row['composite_score']:.1f} < {min_comp:.0f}）")
            gap_score += diff
            first_bucket = first_bucket or "composite"

        pe_r = row.get("pe_ratio")
        if max_pe < 900 and row.get("valuation_applicable", True):
            if pe_r is not None and (pe_r > max_pe or pe_r < 0):
                miss_reasons.append(
                    f"PE {'为负（亏损）' if pe_r < 0 else f'{pe_r:.1f}x 高于上限 {max_pe:.0f}x'}"
                )
                gap_score += 8.0 if pe_r < 0 else min(40.0, (pe_r - max_pe) * 0.5)
                first_bucket = first_bucket or "pe"

        if miss_reasons:
            if first_bucket:
                excluded[first_bucket] += 1
            near_miss_candidates.append(
                {
                    **row,
                    "miss_reasons": miss_reasons,
                    "gap_score": round(gap_score, 2),
                }
            )
        else:
            results.append(row)

    def _sort_rows(rows: List[Dict[str, Any]]) -> None:
        # Always keep None values at the bottom regardless of ascending/descending order!
        with_val = [r for r in rows if r.get(sort_by) is not None]
        without_val = [r for r in rows if r.get(sort_by) is None]
        # Incomplete inputs can never outrank a complete analysis in the formal list.
        if sort_desc:
            with_val.sort(
                key=lambda x: (
                    0 if x.get("formal_rank_eligible", False) else 1,
                    -float(x.get(sort_by) or 0.0),
                )
            )
        else:
            with_val.sort(
                key=lambda x: (
                    0 if x.get("formal_rank_eligible", False) else 1,
                    float(x.get(sort_by) or 0.0),
                )
            )
        rows[:] = with_val + without_val

    _sort_rows(results)
    _sort_rows(all_items)
    near_miss_candidates.sort(key=lambda x: (x["gap_score"], -x["composite_score"]))
    near_misses = near_miss_candidates[:5]

    failed_count = len(errors)
    scanned_ok = len(target_symbols) - failed_count
    methods_used = sorted({r.get("score_method", "measured_v2") for r in all_items}) or ["measured_v2"]
    partial_fund_count = sum(
        1
        for r in all_items
        if r.get("financial_coverage_status") in ("PARTIAL", "UNAVAILABLE")
    )
    complete_analysis_count = sum(
        1 for r in all_items if r.get("analysis_status") == "COMPLETE"
    )
    partial_analysis_count = len(all_items) - complete_analysis_count
    degraded_inputs_count = partial_analysis_count
    financial_complete_count = sum(
        1
        for r in all_items
        if r.get("financial_coverage_status") == "COMPLETE"
        and int(r.get("financial_inputs_expected") or 0) > 0
    )
    financial_partial_count = sum(
        1 for r in all_items if r.get("financial_coverage_status") == "PARTIAL"
    )
    financial_unavailable_count = sum(
        1 for r in all_items if r.get("financial_coverage_status") == "UNAVAILABLE"
    )
    financial_na_count = sum(
        1 for r in all_items if r.get("financial_coverage_status") == "NOT_APPLICABLE"
    )
    risk_complete_count = sum(
        1 for r in all_items if not r.get("risk_unavailable_inputs")
    )
    investment_gap_counter: Counter[str] = Counter(
        key
        for row in all_items
        for key in (row.get("investment_unavailable_inputs") or [])
    )
    risk_gap_counter: Counter[str] = Counter(
        key
        for row in all_items
        for key in (row.get("risk_unavailable_inputs") or [])
    )
    not_applicable_counter: Counter[str] = Counter(
        key
        for row in all_items
        for key in (row.get("not_applicable_inputs") or [])
    )
    gap_counter = investment_gap_counter + risk_gap_counter
    gap_labels_zh = {
        key: CORPORATE_FINANCIAL_INPUT_LABELS_ZH.get(key)
        or RISK_INPUT_LABELS_ZH.get(key)
        or key
        for key in gap_counter
    }
    coverage_status = (
        "PARTIAL_SCAN_ERRORS"
        if failed_count > 0
        else ("PARTIAL_INPUTS" if partial_analysis_count > 0 else "COMPLETE")
    )

    rcfg = get_runtime_config() or {}
    sw = rcfg.get("scoring_weights") or {}
    inv_w = float(sw.get("investment_weight", 0.55))
    tim_w = float(sw.get("timing_weight", 0.45))
    rsk_p = float(sw.get("risk_penalty", 0.25))

    method_label_zh = (
        "真实财报实测模型"
        if all(method == "measured_v2" for method in methods_used)
        else "后端返回的评分模型"
    )
    if partial_analysis_count:
        score_note = (
            f"投资评分采用{method_label_zh}；"
            f"本池共 {partial_analysis_count} 只标的存在适用财务或风险输入缺口，缺失分项按中性分处理并逐项披露；筛选结果不构成买入建议。"
        )
    else:
        score_note = (
            f"投资评分采用{method_label_zh}，"
            "由毛利率、营业利润率、ROE、营收/利润增速、负债流动比、PE/PEG 与自由现金流实测计算；仅用于筛选排序，不构成买入建议。"
        )

    return {
        "status": "PARTIAL" if failed_count else "OK",
        "coverage_status": coverage_status,
        "pool": {"id": pool_id, "label_zh": pool_label, "total_symbols": len(target_symbols)},
        "total_scanned": len(target_symbols),
        "evaluated_count": scanned_ok,
        "failed_count": failed_count,
        "partial_fundamentals_count": partial_fund_count,
        "degraded_inputs_count": degraded_inputs_count,
        "complete_analysis_count": complete_analysis_count,
        "partial_analysis_count": partial_analysis_count,
        "financial_complete_count": financial_complete_count,
        "financial_partial_count": financial_partial_count,
        "financial_na_count": financial_na_count,
        "analysis_coverage": {
            "total_evaluated": len(all_items),
            "complete_count": complete_analysis_count,
            "partial_count": partial_analysis_count,
            "financial_complete_count": financial_complete_count,
            "financial_partial_count": financial_partial_count,
            "financial_unavailable_count": financial_unavailable_count,
            "financial_na_count": financial_na_count,
            "risk_complete_count": risk_complete_count,
            "financial_applicable_inputs_total": sum(
                int(row.get("financial_inputs_expected") or 0) for row in all_items
            ),
            "financial_applicable_inputs_measured": sum(
                int(row.get("financial_inputs_measured") or 0) for row in all_items
            ),
            "financial_not_applicable_inputs_total": sum(
                len(row.get("not_applicable_inputs") or []) for row in all_items
            ),
            "investment_gap_counts": dict(investment_gap_counter),
            "risk_gap_counts": dict(risk_gap_counter),
            "gap_counts": dict(gap_counter),
            "gap_labels_zh": gap_labels_zh,
            "not_applicable_counts": dict(not_applicable_counter),
            "definition_zh": (
                "财务覆盖率只以适用输入为分母；资产类型不适用或亏损导致的估值输入会单列，"
                "不会计入缺失或强行记为完整。完整分析要求适用财务输入与风险输入均无缺失。"
            ),
        },
        "matches_count": len(results),
        "excluded": excluded,
        "score_formula": {
            "investment_weight": round(inv_w, 2),
            "timing_weight": round(tim_w, 2),
            "risk_penalty": round(rsk_p, 2),
            "description_zh": f"综合分 = (价值×{inv_w:.2f} + 时机×{tim_w:.2f}) × 风险折算系数（风险惩罚权重 {rsk_p:.2f}，风险越高越低）",
        },
        "filters_applied": {
            "market": filters.get("market"),
            "theme": filters.get("theme"),
            "min_investment_score": min_inv,
            "min_timing_score": min_tim,
            "max_risk_score": max_risk,
            "min_composite_score": min_comp,
            "max_pe": max_pe,
            "complete_analysis_only": complete_analysis_only,
            "sort_by": sort_by,
            "sort_desc": sort_desc,
        },
        "errors": errors,
        "items": results,
        "all_items": all_items,
        "near_misses": near_misses,
        "score_note": score_note,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


@router.post(
    "/scan",
    response_model=ScreenerScanResponse,
    response_model_exclude_unset=True,
)
def scan_stocks(filters: Optional[Dict[str, Any]] = Body(default={})):
    """Run the shared screener implementation synchronously for ordinary-size pools."""
    request_filters = filters or {}
    target_symbols, _, _ = _resolve_target_universe(request_filters)
    if len(target_symbols) > SYNC_SCAN_MAX_SYMBOLS:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ASYNC_SCAN_REQUIRED",
                "message": (
                    f"该股票池包含 {len(target_symbols)} 只标的，"
                    f"超过同步扫描上限 {SYNC_SCAN_MAX_SYMBOLS} 只，请提交 screener_scan 后台任务。"
                ),
                "symbol_count": len(target_symbols),
                "max_sync_symbols": SYNC_SCAN_MAX_SYMBOLS,
                "job_type": "screener_scan",
            },
        )
    return execute_screener_scan(request_filters)
