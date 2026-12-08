#!/usr/bin/env python3
"""独立复算指标：接口给出的 MA/RSI/ATR/MACD 是否能从可见 K 线复算出来。

审计纪律：不能拿后端自己的指标函数去证明后端指标正确。本脚本：
1. 从 `/api/scoring/evaluate/{symbol}` 取指标与 last_close/bars_count；
2. 从 `/api/market/bars/{symbol}?interval=1d&period=2y` 取可见 K 线；
3. 用本脚本自己的纯 Python/NumPy 实现（不 import quant_core）复算：
   SMA(20/60)、Wilder RSI(14)、Wilder ATR(14)（SMA 种子）、MACD(12,26,9)；
4. 对齐"评分实际使用的那根 K 线"（按 last_close 从后往前找），只比较最后值。

用法：
    python3 scripts/verify_indicators_independent.py [SYMBOL ...]

说明：脚本在进程内调用真实 FastAPI 路由（TestClient），不发起网络请求；
数据仍来自真实数据网关/数据库，指标数学由本脚本独立实现。

退出码：0 全部一致；1 有偏差或无法对齐。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _finite(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def sma(values: Sequence[float], n: int) -> Optional[float]:
    if len(values) < n:
        return None
    window = values[-n:]
    return sum(window) / float(n)


def _ewm(values: Sequence[float], alpha: float) -> List[float]:
    """pandas ewm(adjust=False) 语义：第一个有效值直接作为初值，之后递推。"""
    out: List[float] = []
    prev: Optional[float] = None
    for value in values:
        if value is None or not math.isfinite(value):
            out.append(float("nan"))
            continue
        prev = value if prev is None else (1.0 - alpha) * prev + alpha * value
        out.append(prev)
    return out


def rsi_last(closes: Sequence[float], n: int = 14) -> Optional[float]:
    if len(closes) < n + 1:
        return None
    gains: List[float] = []
    losses: List[float] = []
    for index in range(1, len(closes)):
        delta = closes[index] - closes[index - 1]
        gains.append(delta if delta > 0 else 0.0)
        losses.append(-delta if delta < 0 else 0.0)
    avg_gain = _ewm(gains, 1.0 / n)[-1]
    avg_loss = _ewm(losses, 1.0 / n)[-1]
    if not (math.isfinite(avg_gain) and math.isfinite(avg_loss)):
        return None
    if avg_gain <= 1e-12 and avg_loss <= 1e-12:
        return 50.0
    if avg_loss <= 1e-12:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def _true_ranges(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> List[float]:
    out: List[float] = []
    for index in range(len(closes)):
        if index == 0:
            out.append(abs(highs[0] - lows[0]))
            continue
        prev_close = closes[index - 1]
        out.append(
            max(
                abs(highs[index] - lows[index]),
                abs(highs[index] - prev_close),
                abs(lows[index] - prev_close),
            )
        )
    return out


def atr_last(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14) -> Optional[float]:
    tr = _true_ranges(highs, lows, closes)
    if len(tr) < n:
        return None
    # Wilder（TA-Lib/TradingView rma）：前 n 个 TR 的算术均值为种子，之后递推。
    value = sum(tr[:n]) / float(n)
    for index in range(n, len(tr)):
        value = (value * (n - 1) + tr[index]) / float(n)
    return value


def macd_last(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, Optional[float]]:
    if len(closes) < slow + signal:
        return {"dif": None, "dea": None, "hist": None}
    ema_fast = _ewm(closes, 2.0 / (fast + 1.0))
    ema_slow = _ewm(closes, 2.0 / (slow + 1.0))
    dif = [a - b for a, b in zip(ema_fast, ema_slow)]
    dea = _ewm(dif, 2.0 / (signal + 1.0))
    return {"dif": dif[-1], "dea": dea[-1], "hist": dif[-1] - dea[-1]}


_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_CLIENT: Any = None


def _client() -> Any:
    """在进程内调用真实 FastAPI 路由（不发起网络请求，遵守 egress 边界）。"""
    global _CLIENT
    if _CLIENT is None:
        from fastapi.testclient import TestClient

        from main import app

        _CLIENT = TestClient(app)
    return _CLIENT


def _get(url: str) -> Any:
    path = url
    if "/api/" in path:
        path = path[path.index("/api/") :]
    response = _client().get(path)
    if response.status_code != 200:
        raise RuntimeError(f"{path} -> HTTP {response.status_code}")
    return response.json()


def verify_symbol(symbol: str) -> List[Tuple[str, bool, str]]:
    checks: List[Tuple[str, bool, str]] = []
    score = _get(f"/api/scoring/evaluate/{symbol}")
    indicators = score.get("indicators_summary") or {}
    bars = _get(f"/api/market/bars/{symbol}?interval=1d&period=2y")
    if not isinstance(bars, list) or not bars:
        return [("bars", False, f"{symbol}: 取不到日线")]

    target_close = _finite(indicators.get("last_close"))
    if target_close is None:
        target_close = _finite(indicators.get("close"))
    if target_close is None:
        return [("align", False, f"{symbol}: 评分未返回 last_close，无法对齐")]

    end_index: Optional[int] = None
    for index in range(len(bars) - 1, -1, -1):
        close = _finite(bars[index].get("close"))
        if close is not None and abs(close - target_close) <= max(1e-6, abs(target_close) * 1e-6):
            end_index = index
            break
    if end_index is None:
        tail = _finite(bars[-1].get("close"))
        return [
            (
                "align",
                False,
                f"{symbol}: 评分 last_close={target_close} 与可见 K 线末根 close={tail} 对不上，无法复算",
            )
        ]

    count = int(indicators.get("bars_count") or 0)
    window = bars[: end_index + 1]
    if count and len(window) > count:
        window = window[-count:]
    closes = [float(bar["close"]) for bar in window]
    highs = [float(bar["high"]) for bar in window]
    lows = [float(bar["low"]) for bar in window]

    def check(name: str, expected: Any, actual: Optional[float], tol: float) -> None:
        exp = _finite(expected)
        if exp is None or actual is None:
            checks.append((name, False, f"{symbol}: 缺失（接口={expected!r} 复算={actual!r}）"))
            return
        ok = abs(exp - actual) <= tol
        checks.append(
            (name, ok, f"{symbol}: 接口 {exp:.6f} vs 复算 {actual:.6f}（容差 {tol}）")
        )

    check("ma20", indicators.get("ma20"), sma(closes, 20), 0.01)
    check("ma60", indicators.get("ma60"), sma(closes, 60), 0.01)
    check("rsi_14", indicators.get("rsi_14"), rsi_last(closes, 14), 0.01)
    check("atr_14", indicators.get("atr_14"), atr_last(highs, lows, closes, 14), 0.001)
    macd = macd_last(closes, 12, 26, 9)
    check("macd_dif", indicators.get("macd_dif"), macd["dif"], 0.001)
    check("macd_dea", indicators.get("macd_dea"), macd["dea"], 0.001)
    check("macd_hist", indicators.get("macd_hist"), macd["hist"], 0.001)
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="*", default=["NVDA", "0700.HK", "600519.SH", "BTC-USDT"])
    args = parser.parse_args()

    all_checks: List[Tuple[str, bool, str]] = []
    for symbol in args.symbols:
        try:
            all_checks.extend(verify_symbol(symbol))
        except Exception as exc:  # 网络或接口异常也要明确报出来
            all_checks.append(("request", False, f"{symbol}: {type(exc).__name__}: {exc}"))

    failed = 0
    for name, ok, message in all_checks:
        level = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{level}] {name:10s} {message}")
    print(f"\n结论：{'PASS' if failed == 0 else 'FAIL'}（{len(all_checks)-failed}/{len(all_checks)} 项一致）")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
