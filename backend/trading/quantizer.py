"""Decimal-Precision Multi-Market Order Quantizer & Venue Rule Validator.

Inspired by vn.py (`round_to` / `floor_to`) and NautilusTrader (`Decimal` fixed-risk sizing):
- Eliminates IEEE-754 floating-point artifacts on prices & quantities.
- Enforces real venue execution rules before orders leave QuantPilot AI:
  * A-Shares (`a_share`): 100-share BUY board lot + T+1 same-day sell restriction + 0.01 tick.
  * HK Equities (`hk_equity`): official HKEX tiered spread table price tick alignment.
  * US Equities (`us_equity`): $0.01 tick (>= $1) / $0.0001 sub-dollar tick + integer shares.
  * Crypto Spot (`crypto`): fractional 0.0001 step alignment + $10 min_notional guard (OKX/Binance).
"""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any, Dict, Tuple


def _to_dec(val: float | int | str | Decimal) -> Decimal:
    return Decimal(str(val))


def floor_to_step(value: float, step: float) -> float:
    """Round *value* strictly DOWN to an integer multiple of *step* using Decimal arithmetic."""
    if step <= 0 or value <= 0:
        return 0.0
    d_val = _to_dec(value)
    d_step = _to_dec(step)
    units = (d_val / d_step).to_integral_value(rounding=ROUND_DOWN)
    return float(units * d_step)


def round_to_tick(value: float, tick: float) -> float:
    """Round *value* to nearest *tick* using Decimal HALF_UP rounding."""
    if tick <= 0 or value <= 0:
        return float(value)
    d_val = _to_dec(value)
    d_tick = _to_dec(tick)
    units = (d_val / d_tick).to_integral_value(rounding=ROUND_HALF_UP)
    return float(units * d_tick)


def hkex_price_tick(price: float) -> float:
    """Return official HKEX Part A minimum price spread (tick size) for a given HKD price."""
    p = float(price)
    if p < 0.25:
        return 0.001
    if p < 0.50:
        return 0.005
    if p < 10.00:
        return 0.01
    if p < 20.00:
        return 0.02
    if p < 100.00:
        return 0.05
    if p < 200.00:
        return 0.10
    if p < 500.00:
        return 0.20
    if p < 1000.00:
        return 0.50
    if p < 2000.00:
        return 1.00
    if p < 5000.00:
        return 2.00
    return 5.00


def get_market_rules(market: str, price: float = 100.0, symbol: str = "") -> Dict[str, Any]:
    """Return lot step, price tick, min_notional, and T+1 settlement rules for a market."""
    mkt = (market or "us_equity").strip().lower()
    px = max(float(price or 0.0), 0.0001)

    if mkt == "a_share":
        return {
            "market": "a_share",
            "buy_lot_step": 100.0,
            "sell_lot_step": 1.0,  # odd-lot remainder allowed when closing
            "price_tick": 0.01,
            "min_notional": 0.0,
            "t_plus_1": True,
        }
    if mkt == "hk_equity":
        return {
            "market": "hk_equity",
            "buy_lot_step": 100.0,
            "sell_lot_step": 1.0,
            "price_tick": hkex_price_tick(px),
            "min_notional": 0.0,
            "t_plus_1": False,
        }
    if mkt == "crypto":
        tick = 0.01 if px >= 100.0 else (0.0001 if px >= 0.1 else 0.000001)
        return {
            "market": "crypto",
            "buy_lot_step": 0.0001,
            "sell_lot_step": 0.0001,
            "price_tick": tick,
            "min_notional": 10.0,  # Standard OKX/Binance spot minimum notional ($10 USDT/USDC)
            "t_plus_1": False,
        }
    return {
        "market": "us_equity",
        "buy_lot_step": 1.0,
        "sell_lot_step": 1.0,
        "price_tick": 0.01 if px >= 1.0 else 0.0001,
        "min_notional": 0.0,
        "t_plus_1": False,
    }


def quantize_order_quantity(quantity: float, market: str, side: str = "BUY") -> float:
    """Quantize an order quantity DOWN to a legal market lot/step size using Decimal."""
    rules = get_market_rules(market)
    step = rules["buy_lot_step"] if side.upper() == "BUY" else rules["sell_lot_step"]
    return floor_to_step(float(quantity), step)


def quantize_order_price(price: float, market: str) -> float:
    """Align a limit/stop/take-profit price to the venue's legal price tick."""
    rules = get_market_rules(market, price=price)
    return round_to_tick(float(price), rules["price_tick"])


def validate_market_order_rules(
    *,
    market: str,
    side: str,
    quantity: float,
    reference_price: float,
    existing_symbol_qty: float = 0.0,
    same_day_bought_qty: float = 0.0,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Validate venue-specific execution rules (A-share 100-lot & T+1, crypto min_notional).

    Returns `(passed, detail, rules_meta)`.
    """
    mkt = (market or "us_equity").strip().lower()
    norm_side = (side or "BUY").strip().upper()
    rules = get_market_rules(mkt, price=reference_price)
    notional = float(quantity) * float(reference_price)

    # 1. China A-Share BUY 100-share board lot rule
    if mkt == "a_share" and norm_side == "BUY":
        d_qty = _to_dec(quantity)
        if d_qty < Decimal("100") or (d_qty % Decimal("100")) != Decimal("0"):
            return (
                False,
                f"A 股买入须为 100 股整数手（当前 {quantity:g} 股不符合交易所整手规则）。",
                rules,
            )

    # 2. China A-Share T+1 same-day settlement restriction on SELL
    if mkt == "a_share" and norm_side == "SELL" and same_day_bought_qty > 0:
        sellable_qty = max(0.0, float(existing_symbol_qty) - float(same_day_bought_qty))
        if float(quantity) > sellable_qty + 1e-6:
            return (
                False,
                f"触发 A 股 T+1 交收限制：当日买入 {same_day_bought_qty:g} 股不可当日卖出（当前可用可卖 {sellable_qty:g} 股，拟卖 {quantity:g} 股）。",
                rules,
            )

    # 3. Crypto spot minimum notional check (prevents OKX / Binance MIN_NOTIONAL rejections)
    min_notional = float(rules.get("min_notional") or 0.0)
    if mkt == "crypto" and norm_side == "BUY" and min_notional > 0 and notional + 1e-6 < min_notional:
        return (
            False,
            f"加密现货开仓名义金额 {notional:.2f} 低于交易所最小下单门槛 {min_notional:.2f}（MIN_NOTIONAL）。",
            rules,
        )

    return (
        True,
        f"符合 {mkt} 市场精度与交易规则（步长 {rules['buy_lot_step']:g}，最小变动价位 {rules['price_tick']:g}）。",
        rules,
    )
