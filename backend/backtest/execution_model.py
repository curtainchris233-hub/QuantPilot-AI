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
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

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


EXECUTION_MODEL_VERSION = "conservative_v45_1"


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


def round_sell_quantity(
    raw_qty: float,
    spec: MarketExecutionSpec,
    *,
    allow_odd_lot: bool = True,
) -> float:
    """Round sell order quantity down to valid tradable increments under liquidity constraints."""
    if raw_qty <= 0 or not math.isfinite(raw_qty):
        return 0.0
    if spec.market == "CRYPTO":
        q = math.floor(raw_qty * 1_000_000.0) / 1_000_000.0
        return q if q >= spec.min_buy_qty else 0.0
    if not allow_odd_lot and spec.qty_step > 1.0:
        lots = math.floor(raw_qty / spec.qty_step)
        return float(lots * spec.qty_step)
    floored = math.floor(raw_qty)
    return float(floored) if floored >= 1 else 0.0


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
) -> Dict[str, Any]:
    """Compute realistic filled quantity (with BUY & SELL max_bar_volume_pct partial fills), slipped price, and fee."""
    side_norm = str(side or "").strip().upper()
    desired = max(0.0, float(desired_qty or 0.0))
    qty = desired
    max_liq_qty: Optional[float] = None
    liquidity_capped = False

    if enforce_volume_cap and bar_volume > 0:
        max_liq_qty = float(bar_volume) * float(spec.max_bar_volume_pct)
        if qty > max_liq_qty:
            liquidity_capped = True
            if side_norm == "BUY":
                qty = round_buy_quantity(max_liq_qty, spec)
            else:
                qty = round_sell_quantity(max_liq_qty, spec, allow_odd_lot=True)

    unfilled_qty = max(0.0, desired - qty)
    partial_fill = bool(liquidity_capped and qty > 0.0 and unfilled_qty > 0.0)

    if qty <= 0 or raw_exec_price <= 0:
        return {
            "qty": 0.0,
            "desired_qty": desired,
            "unfilled_qty": desired,
            "partial_fill": False,
            "liquidity_capped": liquidity_capped,
            "max_liq_qty": max_liq_qty,
            "fill_price": 0.0,
            "notional": 0.0,
            "fee": 0.0,
            "slippage_cost": 0.0,
            "eff_slippage_pct": 0.0,
        }

    participation = (qty / max(bar_volume, 1.0)) if bar_volume > 0 else 0.0
    if realistic_costs:
        base_slip = max(float(custom_slippage_pct or 0.0), spec.base_slippage_pct)
        impact_slip = spec.impact_coeff * math.sqrt(min(participation, 0.50)) * 0.01
        eff_slip = min(0.05, base_slip + impact_slip)
    else:
        eff_slip = max(0.0, float(custom_slippage_pct or 0.0))

    if side_norm == "BUY":
        fill_price = raw_exec_price * (1.0 + eff_slip)
    else:
        fill_price = raw_exec_price * max(0.01, 1.0 - eff_slip)

    notional = qty * fill_price
    slippage_cost = abs(fill_price - raw_exec_price) * qty

    if realistic_costs:
        comm = max(notional * spec.commission_rate, spec.min_commission) if notional > 0 else 0.0
        tax_rate = spec.buy_tax_rate if side_norm == "BUY" else spec.sell_tax_rate
        tax = notional * (tax_rate + spec.transfer_fee_rate)
        fee = comm + tax
    else:
        fee = max(0.0, float(custom_commission or 0.0))

    return {
        "qty": qty,
        "desired_qty": desired,
        "unfilled_qty": unfilled_qty,
        "partial_fill": partial_fill,
        "liquidity_capped": liquidity_capped,
        "max_liq_qty": max_liq_qty,
        "fill_price": fill_price,
        "notional": notional,
        "fee": fee,
        "slippage_cost": slippage_cost,
        "eff_slippage_pct": eff_slip,
    }




def next_open_entry(
    *, cash: float, price: float, volume: float, spec: MarketExecutionSpec,
    realistic_costs: bool = True, commission: float = 1.0,
    slippage_pct: float = 0.0005, cost_multiplier: float = 1.0,
) -> Optional[Dict[str, Any]]:
    """Shared single-asset entry sizing, liquidity and cash recheck."""
    if not all(math.isfinite(x) and x > 0 for x in (cash, price, volume)):
        return None
    estimate = max(slippage_pct, spec.base_slippage_pct) if realistic_costs else slippage_pct
    qty = round_buy_quantity(cash * 0.95 / max(price * (1.0 + estimate), 1e-9), spec)
    if qty <= 0:
        return None

    def fill(size: float) -> Dict[str, Any]:
        return compute_leg_execution(
            side="BUY", desired_qty=size, raw_exec_price=price, bar_volume=volume, spec=spec,
            realistic_costs=realistic_costs, custom_commission=commission * cost_multiplier,
            custom_slippage_pct=slippage_pct * cost_multiplier,
        )

    leg = fill(qty)
    total = leg["notional"] + leg["fee"]
    if leg["qty"] > 0 and total > cash:
        leg = fill(round_buy_quantity(leg["qty"] * (cash * 0.98 / max(total, 1e-9)), spec))
    return leg


def round_trip_cost_ratio(
    symbol: str,
    *,
    cost_multiplier: float = 1.0,
    notional: float = 10_000.0,
    price: float = 100.0,
) -> Dict[str, Any]:
    """Return the round-trip trading cost as a fraction of notional for one symbol.

    Single source of truth for 'how expensive is a round trip'. It reuses the same
    market spec and leg computation as the backtest engine, so signal verification,
    strategy backtests and the shadow account cannot disagree about costs
    (the old signal verifier charged a flat 10 bps: 1.4x too low for US, 6.8x for HK).
    """
    spec = resolve_market_execution_spec(symbol, cost_multiplier=cost_multiplier)
    px = max(0.01, float(price))
    base_notional = max(float(spec.min_notional), float(notional))
    buy_qty = round_buy_quantity(base_notional / px, spec)
    if buy_qty <= 0:
        return {
            "symbol": symbol,
            "market": spec.market,
            "round_trip_pct": 0.0,
            "buy_pct": 0.0,
            "sell_pct": 0.0,
            "min_commission_share_pct": 0.0,
            "model": "backtest.execution_model",
        }
    buy = compute_leg_execution(
        side="BUY",
        desired_qty=buy_qty,
        raw_exec_price=px,
        bar_volume=0.0,
        spec=spec,
        enforce_volume_cap=False,
    )
    sell = compute_leg_execution(
        side="SELL",
        desired_qty=buy["qty"],
        raw_exec_price=px,
        bar_volume=0.0,
        spec=spec,
        enforce_volume_cap=False,
    )
    traded = float(buy["notional"]) or base_notional
    buy_cost = float(buy["fee"]) + float(buy["slippage_cost"])
    sell_cost = float(sell["fee"]) + float(sell["slippage_cost"])
    return {
        "symbol": symbol,
        "market": spec.market,
        "round_trip_pct": round((buy_cost + sell_cost) / traded, 8),
        "buy_pct": round(buy_cost / traded, 8),
        "sell_pct": round(sell_cost / traded, 8),
        "min_commission_share_pct": round(
            (spec.min_commission * 2) / traded, 8
        ),
        "model": "backtest.execution_model",
    }

def _parse_sub_bar_ts(raw: Any) -> Optional[datetime]:
    """Parse a lower-timeframe bar timestamp into an aware UTC datetime."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if not math.isfinite(float(raw)):
            return None
        val = float(raw)
        if val > 1e12:  # epoch milliseconds
            val = val / 1000.0
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _validate_lower_tf_evidence(
    lower_tf_bars: Optional[Sequence[Mapping[str, Any]]],
    *,
    parent_open: float,
    parent_high: float,
    parent_low: float,
    parent_close: Optional[float] = None,
    parent_symbol: Optional[str] = None,
    parent_source_id: Optional[str] = None,
    parent_adjustment: Optional[str] = None,
    expected_sub_bar_count: Optional[int] = None,
    parent_start_utc: Optional[str] = None,
    parent_end_utc: Optional[str] = None,
) -> Tuple[bool, Optional[str], List[Dict[str, Any]]]:
    """Strictly validate lower-timeframe sub-bars before trusting them for intrabar disambiguation.

    Fail-closed rules (A04):
    1. Non-empty sequence of finite OHLC bars with `low <= open/close <= high`.
    2. All sub-bars closed (`closed` / `is_closed` cannot be False or None when present).
    3. Identical `symbol`, `source_id` (`source`), and `adjustment` matching parent metadata when provided,
       with zero internal mixing across sub-bars.
    4. Unique, parseable timestamps with no duplicates; matches `expected_sub_bar_count` when provided;
       no missing start/final sub-bar against `parent_start_utc` / `parent_end_utc`; no interior gaps when
       covering a single contiguous intraday parent bar (`<= 4h`).
    5. Exact parent OHLC reconstruction (`sub[0].open == parent.open`, `max(high) == parent.high`,
       `min(low) == parent.low`, and `sub[-1].close == parent.close` when `parent_close` is known).
    """
    if not lower_tf_bars:
        return False, "NO_LOWER_TF_EVIDENCE", []

    p_sym = str(parent_symbol).strip().upper() if parent_symbol else None
    p_src = str(parent_source_id).strip().lower() if parent_source_id else None
    p_adj = str(parent_adjustment).strip().lower() if parent_adjustment else None

    seen_syms: set[str] = set()
    seen_srcs: set[str] = set()
    seen_adjs: set[str] = set()
    seen_ts: set[datetime] = set()
    parsed_items: List[Tuple[datetime, Dict[str, Any]]] = []

    for raw_b in lower_tf_bars:
        if not isinstance(raw_b, Mapping):
            return False, "MALFORMED_SUB_BAR", []

        # Closed-bar check
        if "closed" in raw_b and raw_b["closed"] is not True:
            return False, "UNCLOSED_SUB_BAR", []
        if "is_closed" in raw_b and raw_b["is_closed"] is not True:
            return False, "UNCLOSED_SUB_BAR", []

        # OHLC sanity check
        try:
            so = float(raw_b["open"])
            sh = float(raw_b["high"])
            sl = float(raw_b["low"])
            sc = float(raw_b["close"])
        except (KeyError, TypeError, ValueError):
            return False, "MALFORMED_SUB_BAR_OHLC", []
        if not all(math.isfinite(x) and x > 0 for x in (so, sh, sl, sc)):
            return False, "INVALID_SUB_BAR_OHLC", []
        if sl > min(so, sc) + 1e-9 or sh < max(so, sc) - 1e-9 or sl > sh + 1e-9:
            return False, "INCONSISTENT_SUB_BAR_OHLC", []

        # Identity & provenance checks (symbol, source_id, adjustment)
        b_sym_raw = raw_b.get("symbol")
        if b_sym_raw is not None and str(b_sym_raw).strip():
            b_sym = str(b_sym_raw).strip().upper()
            seen_syms.add(b_sym)
            if p_sym and b_sym != p_sym:
                return False, "SYMBOL_MISMATCH", []

        b_src_raw = raw_b.get("source_id") if raw_b.get("source_id") is not None else raw_b.get("source")
        if b_src_raw is not None and str(b_src_raw).strip():
            b_src = str(b_src_raw).strip().lower()
            seen_srcs.add(b_src)
            if p_src and b_src != p_src:
                return False, "SOURCE_MISMATCH", []
        elif p_src:
            # Parent explicitly requires source verification, but sub-bar omitted source_id
            return False, "SOURCE_MISMATCH", []

        b_adj_raw = raw_b.get("adjustment")
        if b_adj_raw is not None and str(b_adj_raw).strip():
            b_adj = str(b_adj_raw).strip().lower()
            seen_adjs.add(b_adj)
            if p_adj and b_adj != p_adj:
                return False, "ADJUSTMENT_MISMATCH", []
        elif p_adj:
            return False, "ADJUSTMENT_MISMATCH", []

        # Timestamp uniqueness
        raw_ts = (
            raw_b.get("bar_start_utc")
            if raw_b.get("bar_start_utc") is not None
            else (
                raw_b.get("timestamp")
                if raw_b.get("timestamp") is not None
                else (
                    raw_b.get("ts")
                    if raw_b.get("ts") is not None
                    else (
                        raw_b.get("time")
                        if raw_b.get("time") is not None
                        else (raw_b.get("date") or raw_b.get("label"))
                    )
                )
            )
        )
        dt = _parse_sub_bar_ts(raw_ts)
        if dt is None:
            return False, "MISSING_SUB_BAR_TIMESTAMP", []
        if dt in seen_ts:
            return False, "DUPLICATE_SUB_BAR_TIMESTAMP", []
        seen_ts.add(dt)
        parsed_items.append((dt, dict(raw_b)))

    if len(seen_syms) > 1:
        return False, "MIXED_SUB_BAR_SYMBOL", []
    if len(seen_srcs) > 1:
        return False, "MIXED_SUB_BAR_SOURCE", []
    if len(seen_adjs) > 1:
        return False, "MIXED_SUB_BAR_ADJUSTMENT", []

    parsed_items.sort(key=lambda item: item[0])
    ordered_dts = [item[0] for item in parsed_items]
    ordered_bars = [item[1] for item in parsed_items]

    # Expected count check
    if expected_sub_bar_count is not None and len(ordered_bars) != int(expected_sub_bar_count):
        return False, "INCOMPLETE_SUB_BAR_COUNT", []

    # Span & continuity checks
    step_sec: Optional[float] = None
    if len(ordered_dts) >= 2:
        deltas = [
            (ordered_dts[i + 1] - ordered_dts[i]).total_seconds()
            for i in range(len(ordered_dts) - 1)
        ]
        pos_deltas = [d for d in deltas if d > 0]
        if pos_deltas:
            step_sec = min(pos_deltas)
            total_span_sec = (ordered_dts[-1] - ordered_dts[0]).total_seconds()
            # Within a single contiguous intraday bar (<= 4h), any skipped sub-bar step indicates a gap
            if total_span_sec <= 4 * 3600 and any(d > step_sec * 1.05 for d in deltas):
                return False, "MISSING_INTERIOR_SUB_BAR", []

    if parent_start_utc:
        p_start_dt = _parse_sub_bar_ts(parent_start_utc)
        if p_start_dt is not None and ordered_dts[0] != p_start_dt:
            return False, "MISSING_START_SUB_BAR", []

    if parent_end_utc:
        p_end_dt = _parse_sub_bar_ts(parent_end_utc)
        if p_end_dt is not None:
            last_end_raw = ordered_bars[-1].get("bar_end_utc")
            last_end_dt = _parse_sub_bar_ts(last_end_raw) if last_end_raw is not None else None
            if last_end_dt is not None:
                if last_end_dt < p_end_dt:
                    return False, "MISSING_FINAL_SUB_BAR", []
            elif step_sec is not None:
                inferred_end_sec = ordered_dts[-1].timestamp() + step_sec
                if inferred_end_sec + 1e-6 < p_end_dt.timestamp():
                    return False, "MISSING_FINAL_SUB_BAR", []

    # Parent OHLC reconstruction check
    tol = max(1e-6, abs(parent_open) * 1e-5)
    sub_open = float(ordered_bars[0]["open"])
    sub_high = max(float(b["high"]) for b in ordered_bars)
    sub_low = min(float(b["low"]) for b in ordered_bars)
    sub_close = float(ordered_bars[-1]["close"])

    if abs(sub_open - parent_open) > tol:
        return False, "PARENT_OHLC_RECONSTRUCTION_MISMATCH", []
    if abs(sub_high - parent_high) > tol:
        return False, "PARENT_OHLC_RECONSTRUCTION_MISMATCH", []
    if abs(sub_low - parent_low) > tol:
        return False, "PARENT_OHLC_RECONSTRUCTION_MISMATCH", []
    if parent_close is not None and abs(sub_close - float(parent_close)) > tol:
        return False, "PARENT_OHLC_RECONSTRUCTION_MISMATCH", []

    return True, None, ordered_bars


def resolve_intrabar_stop_and_target(
    *,
    open_price: float,
    high_price: float,
    low_price: float,
    close_price: Optional[float] = None,
    stop_price: Optional[float] = None,
    target_price: Optional[float] = None,
    partial_target_price: Optional[float] = None,
    side: str = "LONG",
    lower_tf_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    parent_symbol: Optional[str] = None,
    parent_source_id: Optional[str] = None,
    parent_adjustment: Optional[str] = None,
    expected_sub_bar_count: Optional[int] = None,
    parent_open: Optional[float] = None,
    parent_high: Optional[float] = None,
    parent_low: Optional[float] = None,
    parent_close: Optional[float] = None,
    parent_start_utc: Optional[str] = None,
    parent_end_utc: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve intrabar stop/target triggers chronologically with gap-open fills & optional lower-TF disambiguation.

    Chronological resolution rules (A03 / A04 / A05):
    1. Open-gap check FIRST:
       - LONG: if `open <= stop` -> immediate `STOP_FIRST` at `open` (`GAP_THROUGH_STOP`);
         else if `open >= target` -> immediate `TARGET_FIRST` at `open` (`GAP_THROUGH_TARGET`),
         even if the bar later drops to `low <= stop`.
       - SHORT: symmetric (`open >= stop` -> `STOP_FIRST` at `open`; else `open <= target` -> `TARGET_FIRST` at `open`).
    2. Intrabar dual-touch disambiguation:
       - When both stop and target are touched inside the bar (not resolved at bar open),
         strictly validate `lower_tf_bars` (symbol/source_id/adjustment, no duplicates, complete coverage,
         all closed, exact parent OHLC reconstruction).
       - If validated lower-TF bars hit target cleanly in an earlier sub-bar -> `TARGET_FIRST`
         (`DISAMBIGUATED_BY_LOWER_TF`, `ambiguous_bar=False`).
       - If validated lower-TF bars hit stop cleanly in an earlier sub-bar -> `STOP_FIRST`
         (`DISAMBIGUATED_BY_LOWER_TF`, `ambiguous_bar=False`).
       - If both hit in the SAME sub-bar, or lower-TF evidence is missing/invalid -> `factual_order="UNKNOWN"`
         (`"先后不明"`), `ambiguous_bar=True`, AND conservative single-path backtest `outcome="STOP_FIRST"`
         (`CONSERVATIVE_STOP_FIRST`, raw fill at `stop_price` with slippage/fee applied separately).
    """
    side_norm = str(side or "LONG").strip().upper()
    is_short = side_norm in ("SHORT", "DOWN")
    o = float(open_price)
    h = float(high_price)
    l = float(low_price)
    c = float(close_price) if close_price is not None else (float(parent_close) if parent_close is not None else None)
    sp = float(stop_price) if stop_price is not None else None
    tp = float(target_price) if target_price is not None else None
    ptp = float(partial_target_price) if partial_target_price is not None else None

    if is_short:
        stop_touched = (sp is not None) and (h >= sp)
        target_touched = (tp is not None) and (l <= tp)
        partial_touched = (ptp is not None) and (l <= ptp)
    else:
        stop_touched = (sp is not None) and (l <= sp)
        target_touched = (tp is not None) and (h >= tp)
        partial_touched = (ptp is not None) and (h >= ptp)

    def _result(
        *,
        outcome: str,
        factual_order: str,
        ambiguous_bar: bool,
        gap_fill: bool,
        raw_fill_price: Optional[float],
        resolution_rule: str,
        lower_tf_evidence_valid: bool = False,
        disambiguated_by_lower_tf: bool = False,
        lower_tf_reject_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        zh_map = {
            "STOP_FIRST": "先触止损",
            "TARGET_FIRST": "先触目标",
            "PARTIAL_TARGET_FIRST": "先触第一目标",
            "UNKNOWN": "先后不明",
            "NONE": "未触发",
        }
        return {
            "outcome": outcome,
            "factual_order": factual_order,
            "factual_order_zh": zh_map.get(factual_order, "先后不明"),
            "stop_touched": stop_touched,
            "target_touched": target_touched,
            "partial_target_touched": partial_touched,
            "ambiguous_bar": ambiguous_bar,
            "gap_fill": gap_fill,
            "raw_fill_price": raw_fill_price,
            "resolution_rule": resolution_rule,
            "lower_tf_evidence_valid": lower_tf_evidence_valid,
            "disambiguated_by_lower_tf": disambiguated_by_lower_tf,
            "lower_tf_reject_reason": lower_tf_reject_reason,
        }

    # ------------------------------------------------------------------
    # Step 1: Open-gap fills FIRST chronologically (A04 / A05)
    # ------------------------------------------------------------------
    if is_short:
        if sp is not None and o >= sp:
            gapped = o > sp
            return _result(
                outcome="STOP_FIRST",
                factual_order="STOP_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_STOP" if gapped else "UNAMBIGUOUS_STOP",
            )
        if tp is not None and o <= tp:
            gapped = o < tp
            return _result(
                outcome="TARGET_FIRST",
                factual_order="TARGET_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_TARGET" if gapped else "UNAMBIGUOUS_TARGET",
            )
        if ptp is not None and o <= ptp and not stop_touched:
            gapped = o < ptp
            return _result(
                outcome="PARTIAL_TARGET",
                factual_order="PARTIAL_TARGET_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_TARGET" if gapped else "UNAMBIGUOUS_TARGET",
            )
    else:
        if sp is not None and o <= sp:
            gapped = o < sp
            return _result(
                outcome="STOP_FIRST",
                factual_order="STOP_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_STOP" if gapped else "UNAMBIGUOUS_STOP",
            )
        if tp is not None and o >= tp:
            gapped = o > tp
            return _result(
                outcome="TARGET_FIRST",
                factual_order="TARGET_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_TARGET" if gapped else "UNAMBIGUOUS_TARGET",
            )
        if ptp is not None and o >= ptp and not stop_touched:
            gapped = o > ptp
            return _result(
                outcome="PARTIAL_TARGET",
                factual_order="PARTIAL_TARGET_FIRST",
                ambiguous_bar=False,
                gap_fill=gapped,
                raw_fill_price=o,
                resolution_rule="GAP_THROUGH_TARGET" if gapped else "UNAMBIGUOUS_TARGET",
            )

    # ------------------------------------------------------------------
    # Step 2: Dual-touch intrabar ambiguity -> validate & walk lower-TF
    # ------------------------------------------------------------------
    if stop_touched and (target_touched or partial_touched) and sp is not None:
        valid_ltf, reject_reason, ordered_subs = _validate_lower_tf_evidence(
            lower_tf_bars,
            parent_open=float(parent_open) if parent_open is not None else o,
            parent_high=float(parent_high) if parent_high is not None else h,
            parent_low=float(parent_low) if parent_low is not None else l,
            parent_close=float(parent_close) if parent_close is not None else c,
            parent_symbol=parent_symbol,
            parent_source_id=parent_source_id,
            parent_adjustment=parent_adjustment,
            expected_sub_bar_count=expected_sub_bar_count,
            parent_start_utc=parent_start_utc,
            parent_end_utc=parent_end_utc,
        )

        if valid_ltf:
            for sb in ordered_subs:
                so = float(sb["open"])
                sh = float(sb["high"])
                sl = float(sb["low"])

                # Sub-bar open-gap check first
                if is_short:
                    if so >= sp:
                        return _result(
                            outcome="STOP_FIRST",
                            factual_order="STOP_FIRST",
                            ambiguous_bar=False,
                            gap_fill=so > sp,
                            raw_fill_price=so,
                            resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                            lower_tf_evidence_valid=True,
                            disambiguated_by_lower_tf=True,
                        )
                    if tp is not None and so <= tp:
                        return _result(
                            outcome="TARGET_FIRST",
                            factual_order="TARGET_FIRST",
                            ambiguous_bar=False,
                            gap_fill=so < tp,
                            raw_fill_price=so,
                            resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                            lower_tf_evidence_valid=True,
                            disambiguated_by_lower_tf=True,
                        )
                    sb_stop = sh >= sp
                    sb_tgt = (tp is not None) and (sl <= tp)
                    sb_part = (ptp is not None) and (sl <= ptp)
                else:
                    if so <= sp:
                        return _result(
                            outcome="STOP_FIRST",
                            factual_order="STOP_FIRST",
                            ambiguous_bar=False,
                            gap_fill=so < sp,
                            raw_fill_price=so,
                            resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                            lower_tf_evidence_valid=True,
                            disambiguated_by_lower_tf=True,
                        )
                    if tp is not None and so >= tp:
                        return _result(
                            outcome="TARGET_FIRST",
                            factual_order="TARGET_FIRST",
                            ambiguous_bar=False,
                            gap_fill=so > tp,
                            raw_fill_price=so,
                            resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                            lower_tf_evidence_valid=True,
                            disambiguated_by_lower_tf=True,
                        )
                    sb_stop = sl <= sp
                    sb_tgt = (tp is not None) and (sh >= tp)
                    sb_part = (ptp is not None) and (sh >= ptp)

                if sb_stop and (sb_tgt or sb_part):
                    # Both levels hit inside the same sub-bar -> still factually unknown; conservative stop-first
                    return _result(
                        outcome="STOP_FIRST",
                        factual_order="UNKNOWN",
                        ambiguous_bar=True,
                        gap_fill=False,
                        raw_fill_price=sp,
                        resolution_rule="CONSERVATIVE_STOP_FIRST",
                        lower_tf_evidence_valid=True,
                        disambiguated_by_lower_tf=False,
                        lower_tf_reject_reason="SAME_SUB_BAR_DUAL_TOUCH",
                    )
                if sb_stop:
                    return _result(
                        outcome="STOP_FIRST",
                        factual_order="STOP_FIRST",
                        ambiguous_bar=False,
                        gap_fill=False,
                        raw_fill_price=sp,
                        resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                        lower_tf_evidence_valid=True,
                        disambiguated_by_lower_tf=True,
                    )
                if sb_tgt and tp is not None:
                    return _result(
                        outcome="TARGET_FIRST",
                        factual_order="TARGET_FIRST",
                        ambiguous_bar=False,
                        gap_fill=False,
                        raw_fill_price=tp,
                        resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                        lower_tf_evidence_valid=True,
                        disambiguated_by_lower_tf=True,
                    )
                if sb_part and ptp is not None:
                    return _result(
                        outcome="PARTIAL_TARGET",
                        factual_order="PARTIAL_TARGET_FIRST",
                        ambiguous_bar=False,
                        gap_fill=False,
                        raw_fill_price=ptp,
                        resolution_rule="DISAMBIGUATED_BY_LOWER_TF",
                        lower_tf_evidence_valid=True,
                        disambiguated_by_lower_tf=True,
                    )

        # Fallback: no valid lower-TF evidence -> factual_order UNKNOWN, conservative STOP_FIRST at stop_price
        return _result(
            outcome="STOP_FIRST",
            factual_order="UNKNOWN",
            ambiguous_bar=True,
            gap_fill=False,
            raw_fill_price=sp,
            resolution_rule="CONSERVATIVE_STOP_FIRST",
            lower_tf_evidence_valid=False,
            disambiguated_by_lower_tf=False,
            lower_tf_reject_reason=reject_reason,
        )

    # ------------------------------------------------------------------
    # Step 3: Single unambiguous intrabar trigger
    # ------------------------------------------------------------------
    if stop_touched and sp is not None:
        return _result(
            outcome="STOP_FIRST",
            factual_order="STOP_FIRST",
            ambiguous_bar=False,
            gap_fill=False,
            raw_fill_price=sp,
            resolution_rule="UNAMBIGUOUS_STOP",
        )
    if partial_touched and ptp is not None:
        return _result(
            outcome="PARTIAL_TARGET",
            factual_order="PARTIAL_TARGET_FIRST",
            ambiguous_bar=False,
            gap_fill=False,
            raw_fill_price=ptp,
            resolution_rule="UNAMBIGUOUS_TARGET",
        )
    if target_touched and tp is not None:
        return _result(
            outcome="TARGET_FIRST",
            factual_order="TARGET_FIRST",
            ambiguous_bar=False,
            gap_fill=False,
            raw_fill_price=tp,
            resolution_rule="UNAMBIGUOUS_TARGET",
        )

    return _result(
        outcome="NONE",
        factual_order="NONE",
        ambiguous_bar=False,
        gap_fill=False,
        raw_fill_price=None,
        resolution_rule="NO_TRIGGER",
    )


@dataclass
class ExecutionDiagnosticsTracker:
    """Mutable per-backtest diagnostics accumulator for conservative fill auditing (Q01 / F18)."""

    ambiguous_bars_count: int = 0
    disambiguated_bars_count: int = 0
    lower_tf_evidence_used: bool = False
    partial_fills_count: int = 0
    buy_partial_fills_count: int = 0
    sell_partial_fills_count: int = 0
    sell_liquidity_capped: bool = False
    gap_stop_fills_count: int = 0
    unfilled_liquidity_events_count: int = 0
    execution_model_version: str = EXECUTION_MODEL_VERSION

    def record_leg(self, side: str, leg: Dict[str, Any]) -> None:
        side_norm = str(side or "").strip().upper()
        if leg.get("liquidity_capped"):
            if side_norm == "SELL":
                self.sell_liquidity_capped = True
            if leg.get("partial_fill"):
                self.partial_fills_count += 1
                if side_norm == "SELL":
                    self.sell_partial_fills_count += 1
                else:
                    self.buy_partial_fills_count += 1
            elif float(leg.get("qty") or 0.0) <= 0.0 and float(leg.get("desired_qty") or 0.0) > 0.0:
                self.unfilled_liquidity_events_count += 1

    def record_intrabar_resolution(self, resolution: Dict[str, Any]) -> None:
        if resolution.get("ambiguous_bar"):
            self.ambiguous_bars_count += 1
        if resolution.get("disambiguated_by_lower_tf"):
            self.disambiguated_bars_count += 1
        if resolution.get("lower_tf_evidence_valid"):
            self.lower_tf_evidence_used = True
        if resolution.get("outcome") == "STOP_FIRST" and resolution.get("gap_fill"):
            self.gap_stop_fills_count += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "execution_model_version": self.execution_model_version,
            "ambiguous_bars_count": int(self.ambiguous_bars_count),
            "disambiguated_bars_count": int(self.disambiguated_bars_count),
            "lower_tf_evidence_used": bool(self.lower_tf_evidence_used),
            "partial_fills_count": int(self.partial_fills_count),
            "buy_partial_fills_count": int(self.buy_partial_fills_count),
            "sell_partial_fills_count": int(self.sell_partial_fills_count),
            "sell_liquidity_capped": bool(self.sell_liquidity_capped),
            "gap_stop_fills_count": int(self.gap_stop_fills_count),
            "unfilled_liquidity_events_count": int(self.unfilled_liquidity_events_count),
        }
