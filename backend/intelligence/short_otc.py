"""FINRA Short Interest vs Daily Short Sale Volume vs Weekly ATS Honesty Module (`v4.6.0` · I12).

Retail investing apps routinely confuse three completely different US equity datasets:
1. **Short Interest (`做空总仓位`)**: Stock / snapshot published bi-monthly by FINRA
   (settlement mid-month and month-end, published ~8 business days later).
2. **Daily Short Sale Volume (`当日卖空成交占比`)**: Daily flow published by FINRA Reg SHO.
   Includes routine market-maker liquidity hedging — **NOT** equal to net new institutional
   short positions!
3. **Weekly ATS / OTC Transparency (`场外交易周报`)**: Published by FINRA with a mandatory
   **2–4 week official lag** (2 weeks for Tier 1 NMS stocks, 4 weeks for Tier 2/OTC).
   Strictly for post-hoc review — **NEVER** labeled as "实时暗池大单"!

Enforces strict `A66–A67` honesty:
- Separates all three definitions structurally and in plain Chinese.
- Never fabricates numbers when live FINRA data isn't available; surfaces Yahoo/gateway
  `shortPercentOfFloat` / `shortRatio` ONLY if truly present and clearly labeled with
  settlement-lag caveats, and marks missing fields cleanly as `null` (`暂未取得`).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from data_gateway.symbols import resolve_symbol_identity

logger = logging.getLogger(__name__)


def build_short_otc_report(
    symbol: str,
    *,
    short_percent_of_float: Optional[float] = None,
    short_ratio_days_to_cover: Optional[float] = None,
    short_interest_settlement_date: Optional[str] = None,
    daily_short_sale_volume_ratio: Optional[float] = None,
    daily_short_volume_date: Optional[str] = None,
    weekly_ats_share_pct: Optional[float] = None,
    weekly_ats_week_ending: Optional[str] = None,
    weekly_ats_lag_weeks: int = 2,
) -> Dict[str, Any]:
    """Build a strictly separated, lag-aware, plain-Chinese Short Interest & ATS report (`A66–A67`)."""
    ident = resolve_symbol_identity(symbol)
    canon = ident["canonical"]
    market = ident["market"]
    now_iso = datetime.now(timezone.utc).isoformat()

    if market != "us_equity":
        mkt_label = {"a_share": "A 股", "hk_equity": "港股", "crypto": "加密现货"}.get(market, market)
        return {
            "as_of": now_iso,
            "symbol": canon,
            "market": market,
            "applicable": False,
            "quality_status": "NOT_APPLICABLE",
            "plain_summary_zh": (
                f"{canon} 属于{mkt_label}，不适用美国 FINRA 做空与场外周报体系。"
                + (
                    "港股淡仓申报可查阅香港证监会（SFC）每周公开报告；A 股融券余额以交易所公开数据为准。"
                    if market in ("hk_equity", "a_share")
                    else "加密现货请参考资金费率与现货成交量变化。"
                )
            ),
            "short_interest": {
                "available": False,
                "metric_kind": "STOCK_BI_MONTHLY",
                "short_percent_of_float": None,
                "days_to_cover": None,
                "settlement_date": None,
                "plain_definition_zh": "仅适用于美股（FINRA 半月公布一次）。",
            },
            "short_sale_volume": {
                "available": False,
                "metric_kind": "FLOW_DAILY",
                "short_volume_ratio_pct": None,
                "trade_date": None,
                "is_net_short_opening": False,
                "plain_definition_zh": "仅适用于美股。",
            },
            "weekly_ats": {
                "available": False,
                "metric_kind": "OTC_DELAYED_WEEKLY",
                "is_realtime_dark_pool": False,
                "official_lag_weeks": None,
                "ats_volume_share_pct": None,
                "week_ending": None,
                "plain_definition_zh": "仅适用于美股。",
            },
            "anti_misleading_warning_zh": "系统绝不跨市场套用美股指标，也不会伪造“实时暗池大单”。",
        }

    has_si = short_percent_of_float is not None or short_ratio_days_to_cover is not None
    has_ssv = daily_short_sale_volume_ratio is not None
    has_ats = weekly_ats_share_pct is not None

    si_pct_val = round(float(short_percent_of_float), 2) if short_percent_of_float is not None else None
    dtc_val = round(float(short_ratio_days_to_cover), 2) if short_ratio_days_to_cover is not None else None
    ssv_val = round(float(daily_short_sale_volume_ratio), 2) if daily_short_sale_volume_ratio is not None else None
    ats_val = round(float(weekly_ats_share_pct), 2) if weekly_ats_share_pct is not None else None

    if has_si and si_pct_val is not None:
        if si_pct_val >= 15.0:
            si_read_zh = f"流通股做空比例约 {si_pct_val:.1f}%（偏高，市场分歧较大，容易剧烈波动或轧空）。"
        elif si_pct_val >= 6.0:
            si_read_zh = f"流通股做空比例约 {si_pct_val:.1f}%（中等偏活跃）。"
        else:
            si_read_zh = f"流通股做空比例约 {si_pct_val:.1f}%（处于常规偏低区间）。"
    else:
        si_read_zh = "本次暂未拉取到最新 FINRA 半月做空总仓位数据（空值如实显示，不填 0）。"

    quality = "PARTIAL" if (has_si or has_ssv or has_ats) else "REFERENCE_ONLY"

    return {
        "as_of": now_iso,
        "symbol": canon,
        "market": market,
        "applicable": True,
        "quality_status": quality,
        "source_tier": "S0",
        "plain_summary_zh": (
            f"{si_read_zh} 请注意区分「半月做空总仓位」、「当日卖空成交占比」与「延迟 2–4 周的场外周报」，三者含义完全不同。"
        ),
        "short_interest": {
            "available": has_si,
            "metric_kind": "STOCK_BI_MONTHLY",
            "title_zh": "做空总仓位（半月公布一次 · 存量）",
            "short_percent_of_float": si_pct_val,
            "days_to_cover": dtc_val,
            "settlement_date": short_interest_settlement_date,
            "plain_definition_zh": (
                "代表截至结算日市场上“借股卖出还没买回来”的真实总空头仓位，由 FINRA 每半个月公布一次。"
            ),
            "reading_zh": si_read_zh,
        },
        "short_sale_volume": {
            "available": has_ssv,
            "metric_kind": "FLOW_DAILY",
            "title_zh": "当日卖空成交占比（每日统计 · 流量）",
            "short_volume_ratio_pct": ssv_val,
            "trade_date": daily_short_volume_date,
            "is_net_short_opening": False,
            "plain_definition_zh": (
                "包含做市商为了给散户成交而进行的日常对冲卖单，绝对不等于「机构今天净加空了多少」！经常能看到大涨的股票该比例也在 40% 以上。"
            ),
            "reading_zh": (
                f"当日卖空成交占比 {ssv_val:.1f}%（仅反映日内卖空成交流量，含做市商对冲）。"
                if ssv_val is not None
                else "暂未拉取当日 FINRA Reg SHO 卖空成交明细，不编造数值。"
            ),
        },
        "weekly_ats": {
            "available": has_ats,
            "metric_kind": "OTC_DELAYED_WEEKLY",
            "title_zh": "场外交易周报（ATS · 官方延迟 2–4 周）",
            "is_realtime_dark_pool": False,
            "official_lag_weeks": max(2, int(weekly_ats_lag_weeks)),
            "ats_volume_share_pct": ats_val,
            "week_ending": weekly_ats_week_ending,
            "plain_definition_zh": (
                "FINRA 公布的场外撮合平台（ATS）周度统计存在 2–4 周的法定公布延迟，只能用于事后复盘，绝不是某些软件吹嘘的「实时暗池大单」。"
            ),
            "reading_zh": (
                f"截至 {weekly_ats_week_ending or '近期'} 的周报显示场外成交占比约 {ats_val:.1f}%（已滞后 {max(2, int(weekly_ats_lag_weeks))} 周，仅作复盘）。"
                if ats_val is not None
                else "当前未接入付费实时暗池逐笔流；免费 FINRA 场外周报存在 2–4 周官方延迟，仅作复盘说明。"
            ),
        },
        "anti_misleading_warning_zh": (
            "防误导提醒：没有昂贵的交易所逐笔授权，任何免费工具都不可能看到“实时主力暗池大单”。"
            "我们坚持把官方延迟和统计口径如实写清楚，宁可告诉你“看不到”，也绝不拿假数据忽悠你。"
        ),
        "official_reference_url": "https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data",
    }


def get_short_otc_intelligence(
    symbol: str,
    *,
    public_only: bool = True,
) -> Dict[str, Any]:
    """Return reference definitions anonymously; provider reads require owner/research access."""
    ident = resolve_symbol_identity(symbol)
    canon = ident["canonical"]
    if ident["market"] != "us_equity" or public_only:
        return build_short_otc_report(canon)

    si_pct: Optional[float] = None
    dtc: Optional[float] = None
    try:
        from data_gateway.gateway import gateway

        fund = gateway.get_fundamentals(canon) or {}
        raw_si = fund.get("short_percent_of_float")
        if raw_si is not None:
            v = float(raw_si)
            si_pct = v * 100.0 if 0.0 < v <= 1.0 else v
        raw_dtc = fund.get("short_ratio")
        if raw_dtc is not None:
            dtc = float(raw_dtc)
    except Exception as exc:
        logger.debug("Short interest lookup skipped for %s: %s", canon, type(exc).__name__)

    return build_short_otc_report(
        canon,
        short_percent_of_float=si_pct,
        short_ratio_days_to_cover=dtc,
    )
