"""Unified Real-Market Execution, Cost & Microstructure Model (`v4.1`).

Clean-room synthesis inspired by QuantConnect LEAN (`FillModel`), Microsoft Qlib
(`Exchange` A-share rules), and vn.py (`MarketRules` & board lots), shared across:
- `BacktestEngine` (`backend/backtest/engine.py`)
- `CredibleStrategyVerifier` (`backend/strategy_lab/verifier.py`)
- `ShadowEngine` (`backend/trading/shadow_engine.py`)

Eliminates:
1. Same-bar close execution look-ahead (enforces `NEXT_OPEN` fills by default).
2. Double-counted commissions and slippage on partial/final exits.
3. Missing A-share `T+1`, `±10%/±20%/±30%/±5%` price-limit lockouts, `volume==0`
   suspension lockouts, STAR Market (`688xxx`) 200-share minimum lot, and sell stamp duty.
4. Missing HKEX tiered price ticks, board lots, and two-way stamp duty.
5. Unrealistic flat `$1` crypto spot fees (enforces 10 bps taker fee under realistic mode).
6. Missing gap-through stop fills (`min(open, stop_px)` on overnight gap-downs) and
   bar-volume liquidity participation caps (`max_bar_volume_pct` + square-root market impact).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional

from strategy_lab.indicators import normalize_market_code
from trading.quantizer import hkex_price_tick

DEFAULT_HK_BOARD_LOTS: Dict[str, int] = {
    "0700.HK": 100,
    "9988.HK": 100,
    "3690.HK": 100,
    "9618.HK": 50,
    "1810.HK": 200,
    "1211.HK": 500,
    "0005.HK": 400,
    "0941.HK": 500,
    "0388.HK": 100,
    "2800.HK": 500,
    "3033.HK": 200,
}


@dataclass(frozen=True)
class MarketExecutionSpec:
    market: str  # CN | HK | US | CRYPTO
    currency: str
    t_plus_one: bool
    price_limit_pct: Optional[float]  # 0.10 / 0.20 / 0.30 / 0.05 / None
    min_buy_qty: float
    qty_step: float
    min_notional: float
    commission_rate: float
    min_commission: float
    buy_tax_rate: float
    sell_tax_rate: float
    transfer_fee_rate: float
    base_slippage_pct: float
    impact_coeff: float
    max_bar_volume_pct: float


def a_share_price_limit_pct(symbol: str, is_st: bool = False, name: Optional[str] = None) -> float:
    """Return statutory daily price limit ratio for China A-Share boards."""
    nm = str(name or "").strip().upper()
    if is_st or nm.startswith(("ST", "*ST", "SST", "S*ST")):
        return 0.05
    s = symbol.strip().upper()
    code = s.split(".")[0]
    if s.endswith(".BJ"):
        return 0.30
    if code.startswith(("688", "689", "300", "301")):
        return 0.20
    # A-share ETFs (`51xxxx.SH`, `159xxx.SZ`, `588xxx.SH` STAR ETF is 20%)
    if code.startswith("588"):
        return 0.20
    return 0.10


def resolve_market_execution_spec(
    symbol: str,
    *,
    is_st: bool = False,
    cost_multiplier: float = 1.0,
    max_bar_volume_pct: float = 0.05,
) -> MarketExecutionSpec:
    """Build realistic market execution & fee specification for `symbol`."""
    s = (symbol or "").strip().upper()
    mkt = normalize_market_code(s)
    mult = max(0.0, float(cost_multiplier))
    vol_cap = min(1.0, max(0.001, float(max_bar_volume_pct or 0.05)))

    if mkt == "CN":
        code = s.split(".")[0]
        is_star = code.startswith(("688", "689"))
        return MarketExecutionSpec(
            market="CN",
            currency="CNY",
            t_plus_one=not code.startswith(("511", "513", "1599")),  # Bond/QDII ETFs can be T+0; stocks/equity ETFs T+1
            price_limit_pct=a_share_price_limit_pct(s, is_st=is_st),
            min_buy_qty=200.0 if is_star else 100.0,
            qty_step=1.0 if is_star else 100.0,
            min_notional=100.0,
            commission_rate=0.00025 * mult,
            min_commission=5.0 * mult,
            buy_tax_rate=0.0,
            sell_tax_rate=0.0005 * mult,  # Post-Aug 2023 0.05% sell-side stamp duty
            transfer_fee_rate=0.00001 * mult,  # 0.001% CSI transfer fee both sides
            base_slippage_pct=0.0006 * mult,
            impact_coeff=0.08 * mult,
            max_bar_volume_pct=vol_cap,
        )

    if mkt == "HK":
        lot = float(DEFAULT_HK_BOARD_LOTS.get(s, 100))
        return MarketExecutionSpec(
            market="HK",
            currency="HKD",
            t_plus_one=False,
            price_limit_pct=None,
            min_buy_qty=lot,
            qty_step=lot,
            min_notional=500.0,
            commission_rate=0.0003 * mult,
            min_commission=15.0 * mult,
            buy_tax_rate=0.001085 * mult,   # 0.10% stamp duty + 0.0085% HKEX/SFC/AFRC levies
            sell_tax_rate=0.001085 * mult,
            transfer_fee_rate=0.0,
            base_slippage_pct=0.0008 * mult,
            impact_coeff=0.10 * mult,
            max_bar_volume_pct=vol_cap,
        )

    if mkt == "CRYPTO":
        return MarketExecutionSpec(
            market="CRYPTO",
            currency="USDT",
            t_plus_one=False,
            price_limit_pct=None,
            min_buy_qty=0.000001,
            qty_step=0.000001,
            min_notional=10.0,
            commission_rate=0.0010 * mult,  # 10 bps spot taker fee
            min_commission=0.0,
            buy_tax_rate=0.0,
            sell_tax_rate=0.0,
            transfer_fee_rate=0.0,
            base_slippage_pct=0.0006 * mult,
            impact_coeff=0.06 * mult,
            max_bar_volume_pct=vol_cap,
        )

    # Default: US Equity / ETF
    return MarketExecutionSpec(
        market="US",
        currency="USD",
        t_plus_one=False,
        price_limit_pct=None,
        min_buy_qty=1.0,
        qty_step=1.0,
        min_notional=1.0,
        commission_rate=0.0002 * mult,
        min_commission=1.0 * mult,
        buy_tax_rate=0.0,
        sell_tax_rate=0.0000278 * mult,  # SEC/FINRA sell fee
        transfer_fee_rate=0.0,
        base_slippage_pct=0.0005 * mult,
        impact_coeff=0.07 * mult,
        max_bar_volume_pct=vol_cap,
    )


def round_market_price(price: float, market: str) -> float:
    if price <= 0:
        return 0.0
    if market == "HK":
        tick = float(hkex_price_tick(price))
        return round(round(price / tick) * tick, 4)
    if market in ("CN", "US"):
        return round(price, 4 if price < 2.0 else 2)
    return round(price, 6 if price < 1.0 else 4)


def round_buy_quantity(raw_qty: float, spec: MarketExecutionSpec) -> float:
    """Round buy order size down to market board lot / step and enforce minimum lot."""
    if raw_qty <= 0 or not math.isfinite(raw_qty):
        return 0.0
    if spec.market == "CRYPTO":
        q = math.floor(raw_qty * 1_000_000.0) / 1_000_000.0
        return q if q >= spec.min_buy_qty else 0.0
    if raw_qty < spec.min_buy_qty:
        return 0.0
    if spec.qty_step <= 1.0:
        return float(math.floor(raw_qty))
    # STAR Market (`min_buy_qty=200, qty_step=1`) vs Main Board (`min_buy_qty=100, qty_step=100`)
    lots = math.floor(raw_qty / spec.qty_step)
    return float(lots * spec.qty_step)


def is_bar_suspended(bar: Dict[str, Any]) -> bool:
    vol = float(bar.get("volume") or 0.0)
    return vol <= 0.0


def is_limit_locked(
    bar: Dict[str, Any],
    prev_close: Optional[float],
    spec: MarketExecutionSpec,
    side: str,
) -> bool:
    """Return True if an A-share bar is locked at daily price limit preventing `side` (`BUY` or `SELL`) execution."""
    if spec.price_limit_pct is None or prev_close is None or prev_close <= 0:
        return False
    lim = spec.price_limit_pct
    open_p = float(bar["open"])
    high_p = float(bar["high"])
    low_p = float(bar["low"])
    limit_up = round(prev_close * (1.0 + lim), 2)
    limit_dn = round(prev_close * (1.0 - lim), 2)
    tol = max(0.005, prev_close * 0.0015)

    if side == "BUY":
        # Cannot buy at open if open is already pinned at limit-up and never traded meaningfully lower
        if open_p >= (limit_up - tol) and low_p >= (limit_up - tol):
            return True
    elif side == "SELL":
        # Cannot sell at open/stop if open is pinned at limit-down and never bounced
        if open_p <= (limit_dn + tol) and high_p <= (limit_dn + tol):
            return True
    return False


def compute_leg_execution(
    *,
    side: str,  # BUY | SELL
    desired_qty: float,
    raw_exec_price: float,
    bar_volume: float,
    spec: MarketExecutionSpec,
    realistic_costs: bool = True,
    custom_commission: float = 1.0,
    custom_slippage_pct: float = 0.0005,
    enforce_volume_cap: bool = True,
) -> Dict[str, float]:
    """Compute realistic filled quantity, slipped price, slippage cost, and single-leg total fee/tax."""
    qty = float(desired_qty)
    if enforce_volume_cap and bar_volume > 0:
        max_liq_qty = bar_volume * spec.max_bar_volume_pct
        if side == "BUY":
            if qty > max_liq_qty:
                qty = round_buy_quantity(max_liq_qty, spec)
        # Note: on full SELL liquidation we still charge impact slippage if size > 5% volume rather than leaving stuck tiny odd-lots, unless volume == 0 (handled by suspension check).

    if qty <= 0 or raw_exec_price <= 0:
        return {"qty": 0.0, "fill_price": 0.0, "notional": 0.0, "fee": 0.0, "slippage_cost": 0.0}

    participation = (qty / max(bar_volume, 1.0)) if bar_volume > 0 else 0.0
    if realistic_costs:
        base_slip = max(float(custom_slippage_pct or 0.0), spec.base_slippage_pct)
        impact_slip = spec.impact_coeff * math.sqrt(min(participation, 0.50)) * 0.01
        eff_slip = min(0.05, base_slip + impact_slip)
    else:
        eff_slip = max(0.0, float(custom_slippage_pct or 0.0))

    if side == "BUY":
        fill_price = raw_exec_price * (1.0 + eff_slip)
    else:
        fill_price = raw_exec_price * max(0.01, 1.0 - eff_slip)

    notional = qty * fill_price
    slippage_cost = abs(fill_price - raw_exec_price) * qty

    if realistic_costs:
        comm = max(notional * spec.commission_rate, spec.min_commission) if notional > 0 else 0.0
        tax_rate = spec.buy_tax_rate if side == "BUY" else spec.sell_tax_rate
        tax = notional * (tax_rate + spec.transfer_fee_rate)
        fee = comm + tax
    else:
        fee = max(0.0, float(custom_commission or 0.0))

    return {
        "qty": qty,
        "fill_price": fill_price,
        "notional": notional,
        "fee": fee,
        "slippage_cost": slippage_cost,
        "eff_slippage_pct": eff_slip,
    }
