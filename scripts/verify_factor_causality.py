#!/usr/bin/env python3
"""独立复核：因子计算是否存在未来函数（前缀不变性）。

做法：对每只标的取真实日线，按多个历史切点分别计算"只用切点前数据"的因子值，
与"全量数据"算出的同一因子在同一天的值比较。只要有一个因子在过去某天用到了
当天之后的数据，前缀值就会与全量值不同 —— 立即报 FAIL。

用法：
    python3 scripts/verify_factor_causality.py [SYMBOL ...]

退出码：0 = 全部通过；1 = 有前视泄漏或取数失败。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from data_gateway.gateway import gateway  # noqa: E402
from strategy_lab.factors import FACTOR_CATALOG, audit_factor_causality  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

DEFAULT_SYMBOLS = ("NVDA", "0700.HK", "600519.SH", "BTC-USDT")
MAX_BARS = 400


def auditor_selfcheck() -> tuple[bool, str]:
    """Prove the auditor still detects a leak before trusting any PASS it prints (Q09).

    A detector that silently stops working would report every factor as clean. We inject a
    factor that peeks 3 bars ahead and require the auditor to flag it.
    """

    count = 180
    rng = np.random.default_rng(11)
    price = 100.0
    bars = []
    for i in range(count):
        price = max(5.0, price * (1.0 + float(rng.normal(0.0005, 0.01))))
        bars.append(
            {
                "date": f"2025-01-{1 + (i % 28):02d}",
                "open": price * 0.998,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000 + i,
            }
        )

    def _leaky(df: pd.DataFrame) -> pd.Series:
        return df["close"].shift(-3)

    FACTOR_CATALOG["_selfcheck_future_peek"] = {
        "name_zh": "自检：未来函数",
        "category": "SELFCHECK",
        "formula": "shift(close, -3)",
        "economic_rationale": "auditor self-check",
        "applicable_markets": ["US"],
        "fn": _leaky,
    }
    try:
        result = audit_factor_causality(bars, factor_ids=["_selfcheck_future_peek"], sample_points=3)
    finally:
        FACTOR_CATALOG.pop("_selfcheck_future_peek", None)

    if result.get("passed") is not False or int(result.get("leaks_count") or 0) <= 0:
        return False, f"审计器自检失败：注入的未来函数未被识别（{result.get('reason_zh')}）"
    return True, "审计器自检通过：注入的未来函数被正确识别为泄漏"


def check_symbol(symbol: str) -> dict:
    bars = gateway.get_historical_bars(symbol, period="2y", interval="1d") or []
    if len(bars) < 120:
        return {
            "symbol": symbol,
            "ok": False,
            "reason": f"可用日线不足（{len(bars)} 根，至少需要 120 根）",
            "checked": 0,
            "leaks": 0,
        }
    window = bars[-MAX_BARS:]
    result = audit_factor_causality(window, factor_ids=list(FACTOR_CATALOG.keys()), sample_points=4)
    leaks = int(result.get("leaks_count") or 0)
    return {
        "symbol": symbol,
        "ok": bool(result.get("passed")) and leaks == 0,
        "reason": result.get("reason_zh") or "",
        "checked": int(result.get("checked_factors_count") or 0),
        "leaks": leaks,
        "detail": (result.get("leaks_detail") or [])[:3],
        "bars": len(window),
    }


def main(argv: list[str] | None = None) -> int:
    symbols = list((argv or sys.argv)[1:] or DEFAULT_SYMBOLS)
    failed = 0

    selfcheck_ok, selfcheck_msg = auditor_selfcheck()
    print(f"[{'PASS' if selfcheck_ok else 'FAIL'}] 审计器自检 · {selfcheck_msg}")
    if not selfcheck_ok:
        print("\n结论：FAIL（审计器不可信，本次结果不作数）")
        return 1
    for symbol in symbols:
        try:
            outcome = check_symbol(symbol)
        except Exception as exc:  # 取数失败也要如实报错
            outcome = {"symbol": symbol, "ok": False, "reason": f"{type(exc).__name__}: {exc}", "checked": 0, "leaks": 0}
        level = "PASS" if outcome["ok"] else "FAIL"
        if not outcome["ok"]:
            failed += 1
        print(
            f"[{level}] {outcome['symbol']:10s} 因子 {outcome.get('checked', 0):2d} 个 · "
            f"前视泄漏 {outcome.get('leaks', 0)} 处 · {outcome.get('reason', '')}"
        )
        for leak in outcome.get("detail") or []:
            print(f"        {leak}")
    print(f"\n结论：{'PASS' if failed == 0 else 'FAIL'}（{len(symbols) - failed}/{len(symbols)} 只通过）")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
