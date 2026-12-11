"""行情序列准入契约（S2-C）：非法序列不得进入正式信号。

三个判断层次共用同一份规则：

1. 写入/快照发布（``storage.local_market_store.commit_snapshot``）：写入前评估，非法序列
   仍然落盘（不删除历史），但 ``allow_formal_signals=False``、``quality=UNAVAILABLE``。
2. 读取（``LocalMarketStore.query_snapshot`` / ``gateway.get_or_fetch_market_snapshot``）：
   重新评估并把 ``admission`` 一并返回；正式消费方据此拒绝，研究/展示方可显式放行。
3. 对账（``storage.manifest_reconcile``）：扫描既有快照，报告并（可选）把非法快照的
   正式信号标记降级；不删除任何文件/行。

规则来源：S2-A/S2-B 的实测问题 + 仓库既有 ``data_gateway.bar_contract.audit_bars``：

- 契约硬错误（周期冒充、重复时间戳、乱序、OHLC 非法、样本不足等）→ QUARANTINED；
- 港股/A 股的 4h（午休导致 240 分钟桶无法对齐 / 4h 等价于日线）→ QUARANTINED；
- ``fetched_at`` 早于最后一根 bar 的 ``bar_end_utc`` 却声明 ``closed=True`` → QUARANTINED
  （收盘前就拿到“已收盘”数据，属于时间旅行）；
- 交易时段错位（盘后 bar、午休 bar、跨午休、零成交量、平盘）→ WARN：数据保留可读，
  但 ``allow_formal_signals=False``，并列出被隔离的 bar。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from data_gateway.bar_contract import audit_bars
from data_gateway.closed_bars import select_closed_bars, session_alignment_issues
from services.market_calendar import market_for_symbol_market

logger = logging.getLogger(__name__)

QUARANTINE_CODES = frozenset(
    {
        "INTERVAL_MISMATCH",
        "INSUFFICIENT_HISTORY",
        "DUPLICATE_TIMESTAMP",
        "UNSORTED",
        "OHLC_INVALID",
        "MISSING_FIELD",
        "NON_POSITIVE_PRICE",
        "NEGATIVE_VOLUME",
        "TIME_UNPARSEABLE",
        "EMPTY_SERIES",
        "UNSUPPORTED_4H_MARKET",
        "CLOSED_BEFORE_BAR_END",
    }
)
#: 交易时段错位：保留数据，但不得进入正式信号。
SESSION_WARN_CODES = frozenset(
    {"POST_CLOSE_BAR", "PRE_OPEN_BAR", "LUNCH_BAR", "SPANS_LUNCH", "ZERO_VOLUME_BAR", "FLAT_PRICE_BAR"}
)


@dataclass
class AdmissionVerdict:
    status: str
    reason_codes: List[str] = field(default_factory=list)
    details_zh: List[str] = field(default_factory=list)
    allow_formal_signals: bool = False
    bar_count: int = 0
    first_bar: Optional[str] = None
    last_bar: Optional[str] = None
    excluded_bars: List[Dict[str, Any]] = field(default_factory=list)
    partial_last_bar_dropped: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "reason_codes": list(self.reason_codes),
            "details_zh": list(self.details_zh),
            "allow_formal_signals": bool(self.allow_formal_signals),
            "bar_count": int(self.bar_count),
            "first_bar": self.first_bar,
            "last_bar": self.last_bar,
            "excluded_bars": list(self.excluded_bars[:50]),
            "excluded_bar_count": len(self.excluded_bars),
            "partial_last_bar_dropped": bool(self.partial_last_bar_dropped),
        }


def _parse_ts(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def evaluate_series_admission(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    interval: str = "1d",
    source_id: Optional[str] = None,
    adjustment: Optional[str] = None,
    fetched_at: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> AdmissionVerdict:
    """Evaluate one series against the admission contract (deterministic, no network)."""
    raw = [dict(b) for b in (bars or ()) if isinstance(b, dict)]
    iv = str(interval or "1d").strip().lower()
    # Resolve the market through the symbol resolver so HK/CN are not treated as US.
    market = "US"
    if symbol:
        try:
            from data_gateway.symbols import resolve_symbol_identity

            market = market_for_symbol_market(str(resolve_symbol_identity(symbol)["market"]))
        except Exception:
            market = "US"
    verdict = AdmissionVerdict(
        status="OK",
        allow_formal_signals=True,
        bar_count=len(raw),
        first_bar=str(raw[0].get("date") or raw[0].get("bar_start_utc") or "")[:19] if raw else None,
        last_bar=str(raw[-1].get("date") or raw[-1].get("bar_start_utc") or "")[:19] if raw else None,
    )
    # 0) Forming tail bar: providers may label the currently-forming bar as closed.
    #    Drop exactly one forming last bar (WARN, keep closed history); >1 or a non-tail
    #    forming bar is a real contract violation and is quarantined.
    if raw:
        fetch_clock = (
            _parse_ts(fetched_at)
            or _parse_ts(raw[-1].get("fetched_at_utc"))
            or datetime.now(timezone.utc)
        )
        forming = [
            idx
            for idx, bar in enumerate(raw)
            if (end := _parse_ts(bar.get("bar_end_utc"))) is not None and fetch_clock < end
        ]
        if forming:
            if len(forming) == 1 and forming[0] == len(raw) - 1:
                dropped = raw.pop()
                verdict.partial_last_bar_dropped = True
                verdict.reason_codes.append("PARTIAL_LAST_BAR_DROPPED")
                verdict.excluded_bars.append(
                    {
                        "code": "PARTIAL_LAST_BAR_DROPPED",
                        "bar": dropped,
                        "reason_zh": "最后一根 bar 的 bar_end 晚于抓取时间（仍在形成），已从可服务序列剔除。",
                    }
                )
                verdict.details_zh.append(
                    "最后一根 bar 尚未结束（bar_end 晚于 fetched_at），已剔除该形成中 bar；"
                    "其余已收盘历史仍可展示，但本序列不供正式信号使用。"
                )
                verdict.bar_count = len(raw)
                verdict.first_bar = (
                    str(raw[0].get("date") or raw[0].get("bar_start_utc") or "")[:19] if raw else None
                )
                verdict.last_bar = (
                    str(raw[-1].get("date") or raw[-1].get("bar_start_utc") or "")[:19] if raw else None
                )
            else:
                verdict.reason_codes.append("INTERVAL_MISMATCH")
                verdict.details_zh.append(
                    f"检测到 {len(forming)} 根 bar_end 晚于抓取时间的 bar（形成中/未来），"
                    "超过单根末尾可容忍范围，按周期/时间契约错误隔离整条序列。"
                )
    if not raw:
        verdict.status = "QUARANTINED"
        verdict.allow_formal_signals = False
        verdict.reason_codes.append("EMPTY_SERIES")
        verdict.details_zh.append("序列为空，不能发布为可用的行情快照。")
        return verdict

    # 1) Repository-wide bar contract (interval masquerade, duplicates, OHLC, history).
    audit = audit_bars(raw, interval=iv, symbol=symbol)
    hard: List[Dict[str, Any]] = []
    for issue in audit.get("issues") or []:
        code = str(issue.get("code") or "")
        if issue.get("severity") != "error":
            continue
        if code in QUARANTINE_CODES or code not in SESSION_WARN_CODES:
            hard.append(issue)
    for issue in hard:
        code = str(issue.get("code") or "CONTRACT_ERROR")
        if code not in verdict.reason_codes:
            verdict.reason_codes.append(code)
        verdict.details_zh.append(str(issue.get("detail") or code)[:200])

    # 2) Market-specific 4h unavailability (W1 contract: HK lunch / CN 4h == daily).
    if iv in ("4h", "240m") and market in ("HK", "CN"):
        verdict.reason_codes.append("UNSUPPORTED_4H_MARKET")
        verdict.details_zh.append(f"{market} 市场不提供可对齐的 4h 周期（午休/与日线等价），按不可用隔离。")

    # 3) "Closed" data fetched before its bar ended = time travel.
    last = raw[-1]
    last_end = _parse_ts(last.get("bar_end_utc"))
    fetched = _parse_ts(fetched_at or last.get("fetched_at_utc"))
    if last_end is not None and fetched is not None and fetched < last_end:
        if bool(last.get("closed", True)):
            verdict.reason_codes.append("CLOSED_BEFORE_BAR_END")
            verdict.details_zh.append(
                f"最后一根 bar 结束于 {last_end.isoformat()}，但抓取时间 {fetched.isoformat()} 早于它，"
                "却标记为已收盘，按不可用隔离。"
            )

    # 4) Intraday session alignment (post-close / lunch / zero-volume / flat bars).
    issues = session_alignment_issues(raw, symbol=symbol, interval=iv)
    if issues:
        for item in issues:
            code = str(item.get("code"))
            if code not in verdict.reason_codes:
                verdict.reason_codes.append(code)
        verdict.excluded_bars = issues
        verdict.details_zh.append(
            f"交易时段错位 {len(issues)} 根（{', '.join(sorted({str(i.get('code')) for i in issues}))}）："
            "数据保留可读，但不作为正式信号输入。"
        )

    hard_codes = [c for c in verdict.reason_codes if c in QUARANTINE_CODES]
    if hard_codes:
        verdict.status = "QUARANTINED"
        verdict.allow_formal_signals = False
    elif verdict.reason_codes:
        verdict.status = "WARN"
        verdict.allow_formal_signals = False
    else:
        verdict.status = "OK"
        verdict.allow_formal_signals = True
    return verdict


def formal_eligible_bars(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Bars safe for formal signals: closed-only, minus session-misaligned bars."""
    closed = select_closed_bars(bars, symbol=symbol, interval=interval, now_utc=now_utc)
    issues = session_alignment_issues(closed, symbol=symbol, interval=interval)
    if not issues:
        return closed
    bad = {str(item.get("label")) for item in issues if item.get("code") in SESSION_WARN_CODES}
    return [b for b in closed if str(b.get("date") or b.get("label") or b.get("bar_start_utc") or "") not in bad]
