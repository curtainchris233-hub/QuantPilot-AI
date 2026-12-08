"""行情数据质量闸门（quant_core v1.0.0）· Phase 0/1

任何回测、扫描、模拟交易在"算之前"必须先过这道闸门。审计发现的问题：
- 测试数据被写进生产库（source="test_4h"），仍会被当成真实行情；
- 未收盘 bar 被混进计算，导致同一标的 close 差 45 美元、ATR 差 7%；
- 停牌/零成交量/缺失数据没有统一判定。

本模块只做**确定性检查**，不取数、不补数、不猜数：
- error：数据无法用于计算（缺字段、非数值、价格 ≤ 0、时间重复/乱序）。
- warning：可疑但可继续（OHLC 轻微不一致、零成交量占比高、时间缺口、数据过期）。
调用方可以据此拒绝运行（fail-closed），或把 warning 原样展示给用户。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

REQUIRED_FIELDS: Tuple[str, ...] = ("date", "open", "high", "low", "close")
PRICE_FIELDS: Tuple[str, ...] = ("open", "high", "low", "close")

# 日线相邻 bar 允许的最大自然日间隔（覆盖周末 + 长假）
MAX_DAILY_GAP_DAYS = 10


@dataclass(frozen=True)
class QualityIssue:
    code: str
    severity: str  # "error" | "warning"
    message_zh: str
    bar_index: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "message_zh": self.message_zh, "bar_index": self.bar_index}


@dataclass
class BarQualityReport:
    ok: bool
    errors: List[QualityIssue] = field(default_factory=list)
    warnings: List[QualityIssue] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return self.ok and not self.errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": bool(self.usable),
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "stats": self.stats,
        }

    def summary_zh(self) -> str:
        if self.usable and not self.warnings:
            return f"数据质量通过（{self.stats.get('bars', 0)} 根 bar）"
        if not self.usable:
            return "数据不可用：" + "；".join(e.message_zh for e in self.errors[:3])
        return "数据可用但有告警：" + "；".join(w.message_zh for w in self.warnings[:3])


def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _parse_stamp(value: Any) -> Optional[datetime]:
    """Parse a bar timestamp, preserving time-of-day for intraday bars."""
    raw = str(value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def validate_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    interval: str = "1d",
    require_closed: bool = False,
    max_staleness_days: Optional[int] = None,
    now: Optional[datetime] = None,
    allow_unsorted: bool = False,
) -> BarQualityReport:
    """Validate OHLCV bars and return a deterministic quality report.

    Args:
        bars: chronological bar dicts with `date, open, high, low, close` (+ optional `volume`).
        interval: `1d`/`1wk`/`60m`/...; intraday gaps are not calendar-gap checked.
        require_closed: reject bars explicitly marked `closed=False` / `is_closed=False`.
        max_staleness_days: when set, the last bar older than this is a warning.
        now: injectable clock for deterministic tests.
    """
    errors: List[QualityIssue] = []
    warnings: List[QualityIssue] = []
    stats: Dict[str, Any] = {"bars": len(bars or [])}

    if not bars:
        errors.append(QualityIssue("EMPTY_SERIES", "error", "没有任何 K 线数据"))
        return BarQualityReport(ok=False, errors=errors, warnings=warnings, stats=stats)

    missing_field_bars = 0
    nonfinite_bars = 0
    nonpositive_bars = 0
    ohlc_inconsistent_bars = 0
    zero_volume_bars = 0
    volume_known_bars = 0
    unclosed_bars = 0
    stamps: List[datetime] = []
    prev_stamp: Optional[datetime] = None
    out_of_order = 0

    for idx, bar in enumerate(bars):
        if not isinstance(bar, Mapping):
            errors.append(QualityIssue("BAR_NOT_OBJECT", "error", f"第 {idx} 根 bar 不是对象", idx))
            continue
        missing = [f for f in REQUIRED_FIELDS if bar.get(f) is None]
        if missing:
            missing_field_bars += 1
            if missing_field_bars <= 3:
                errors.append(
                    QualityIssue("MISSING_FIELD", "error", f"第 {idx} 根 bar 缺少字段：{'、'.join(missing)}", idx)
                )
            continue

        if require_closed:
            closed_flag = bar.get("closed", bar.get("is_closed"))
            if closed_flag is False:
                unclosed_bars += 1
                if unclosed_bars <= 3:
                    errors.append(QualityIssue("UNCLOSED_BAR", "error", f"第 {idx} 根 bar 尚未收盘", idx))

        values = {f: _to_float(bar.get(f)) for f in PRICE_FIELDS}
        if any(v is None for v in values.values()):
            nonfinite_bars += 1
            if nonfinite_bars <= 3:
                errors.append(QualityIssue("NON_FINITE_PRICE", "error", f"第 {idx} 根 bar 价格不是有效数字", idx))
            continue
        if any(v <= 0 for v in values.values()):
            nonpositive_bars += 1
            if nonpositive_bars <= 3:
                errors.append(QualityIssue("NON_POSITIVE_PRICE", "error", f"第 {idx} 根 bar 存在 ≤0 的价格", idx))

        o, h, l, c = values["open"], values["high"], values["low"], values["close"]
        if h + 1e-9 < max(o, c) or l - 1e-9 > min(o, c) or h < l:
            ohlc_inconsistent_bars += 1
            if ohlc_inconsistent_bars <= 3:
                warnings.append(
                    QualityIssue("OHLC_INCONSISTENT", "warning", f"第 {idx} 根 bar 的 OHLC 关系异常（high/low 与 open/close 矛盾）", idx)
                )

        if "volume" in bar and bar.get("volume") is not None:
            volume_known_bars += 1
            vol = _to_float(bar.get("volume"))
            if vol is not None and vol <= 0:
                zero_volume_bars += 1

        parsed = _parse_stamp(bar.get("date"))
        if parsed is None:
            errors.append(QualityIssue("BAD_DATE", "error", f"第 {idx} 根 bar 的日期无法解析：{bar.get('date')}", idx))
        else:
            stamps.append(parsed)
            if prev_stamp is not None and parsed < prev_stamp:
                out_of_order += 1
            prev_stamp = parsed

    duplicates = len(stamps) - len({s for s in stamps})
    if duplicates > 0:
        errors.append(QualityIssue("DUPLICATE_TIMESTAMP", "error", f"存在 {duplicates} 个重复时间戳"))
    if out_of_order > 0 and not allow_unsorted:
        errors.append(QualityIssue("OUT_OF_ORDER", "error", f"存在 {out_of_order} 处时间倒序"))

    if volume_known_bars and zero_volume_bars / volume_known_bars > 0.2:
        warnings.append(
            QualityIssue(
                "HIGH_ZERO_VOLUME",
                "warning",
                f"零成交量 bar 占 {zero_volume_bars / volume_known_bars * 100:.0f}%（可能停牌或数据缺失）",
            )
        )

    iv = str(interval or "1d").strip().lower()
    dates = [s.date() for s in stamps]
    gap_days = 0
    if iv in ("1d", "1wk", "1mo") and len(dates) >= 2:
        sorted_dates = sorted(dates)
        gaps = [(sorted_dates[i + 1] - sorted_dates[i]).days for i in range(len(sorted_dates) - 1)]
        threshold = MAX_DAILY_GAP_DAYS if iv == "1d" else (21 if iv == "1wk" else 60)
        gap_days = sum(1 for g in gaps if g > threshold)
        if gap_days:
            warnings.append(
                QualityIssue("TIME_GAP", "warning", f"存在 {gap_days} 处超过 {threshold} 天的行情缺口（停牌/退市/数据缺失）")
            )

    stale_days: Optional[float] = None
    if max_staleness_days is not None and stamps:
        clock = now or datetime.now(timezone.utc)
        last_date = max(dates)
        stale_days = (clock.date() - last_date).days
        if stale_days > max_staleness_days:
            warnings.append(
                QualityIssue(
                    "STALE_DATA",
                    "warning",
                    f"最后一根 bar 距今 {stale_days} 天，超过 {max_staleness_days} 天新鲜度要求",
                )
            )

    stats.update(
        {
            "missing_field_bars": missing_field_bars,
            "nonfinite_bars": nonfinite_bars,
            "nonpositive_bars": nonpositive_bars,
            "ohlc_inconsistent_bars": ohlc_inconsistent_bars,
            "zero_volume_bars": zero_volume_bars,
            "duplicate_timestamps": duplicates,
            "out_of_order": out_of_order,
            "gap_count": gap_days,
            "unclosed_bars": unclosed_bars,
            "stale_days": stale_days,
            "first_date": stamps[0].isoformat(sep=" ") if stamps else None,
            "last_date": max(stamps).isoformat(sep=" ") if stamps else None,
        }
    )
    return BarQualityReport(ok=True, errors=errors, warnings=warnings, stats=stats)


__all__ = ["BarQualityReport", "QualityIssue", "validate_bars", "MAX_DAILY_GAP_DAYS"]
