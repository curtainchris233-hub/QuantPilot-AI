#!/usr/bin/env python3
"""S1-C 独立复算器：只用原始 provider bars + 书面执行规则重算 W07 回测，不 import 被测回测引擎。

背景：W07 曾出现同步 `/api/backtest/run` = 22.50%、异步 `/api/jobs` backtest = 24.45%。
S1-B 的结论是「22.50 = 少算最后一根已收盘 K 线（2026-12-10），24.45 = 全部 255 根」。
本脚本不复用 `backtest.engine` / `backtest.execution_model` / `backtest.metrics`，
而是：

1. 按 `tests/e2e_v45/conftest.py` 的 provider harness 定义（count=320 / start=110.0 /
   daily_return=0.0016 / volatility=0.011 / breakout_tail=True / seed=200）自行重建
   NVDA 原始日线，并按 `period=1y → 最后 255 根` 切出被测窗口；
2. 自行实现 MA(10,30,100) 交叉信号、次根开盘成交、95% 现金目标仓位、整股、
   佣金 2bps/最低 $1、卖出 SEC 费 0.00278%、基础滑点 5bps + 平方根冲击；
3. 自行逐根盯市 `equity = cash + shares * close`，逐笔记录成交日期/价格/数量；
4. 分别对「255 根（含 2026-12-10）」与「254 根（排除 2026-12-10）」输出收益，
   用于解释 24.45 与 22.50 的来源；
5. 提供反例模式：把「尚未收盘的最后一根」强行算进去，展示数值必然变化。

口径判定的独立性：本脚本自带交易所收盘规则（US 常规时段 16:00 America/New_York →
UTC），不复用仓库里的 `_is_bar_closed_for_market`，只把「日历规则」当作 V2.1 的书面要求。

用法（仓库根目录，任一 Python 3.10+ 均可；无需第三方依赖）：
    python3 scripts/verify_w07_independent.py
    python3 scripts/verify_w07_independent.py --json-out /tmp/w07_indep.json
    python3 scripts/verify_w07_independent.py --repeat 3        # 重复运行稳定性
    python3 scripts/verify_w07_independent.py --counterexample  # 未收盘反例
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# 1. 原始 provider bars（harness 定义；纯数据生成，不经过任何被测业务模块）
# ---------------------------------------------------------------------------
NY = ZoneInfo("America/New_York")
US_CLOSE_LOCAL = time(16, 0)  # 美股常规收盘（早收盘日不在本复现窗口内）

HARNESS_NVDA = {
    "count": 320,
    "start_price": 110.0,  # screener universe idx=0 => 110.0 + 0*12.0
    "daily_return": 0.0016,
    "volatility": 0.011,
    "breakout_tail": True,
    "seed": 200,  # 200 + idx(0)
    "base_volume": 25_000_000.0,
}
PERIOD_1Y_BARS = 255  # harness `_period_to_bar_count("1y") == 255`

# US equity execution spec（`backtest/execution_model.py` 的 US 分支书面参数；
# 本脚本内联实现，不 import 该模块）
US_SPEC = {
    "t_plus_one": False,
    "price_limit_pct": None,
    "min_buy_qty": 1.0,
    "qty_step": 1.0,
    "min_notional": 1.0,
    "commission_rate": 0.0002,
    "min_commission": 1.0,
    "buy_tax_rate": 0.0,
    "sell_tax_rate": 0.0000278,
    "transfer_fee_rate": 0.0,
    "base_slippage_pct": 0.0005,
    "impact_coeff": 0.07,
    "max_bar_volume_pct": 0.05,
}

INITIAL_CAPITAL = 100_000.0
COMMISSION_PER_TRADE = 1.0
SLIPPAGE_PCT = 0.0005
TARGET_ALLOC_PCT = 0.95
STRATEGY_PARAMS = {"fast_period": 10, "slow_period": 30, "trend_period": 100}


def _latest_weekday(anchor: Optional[date] = None) -> date:
    d = anchor or datetime.now(NY).date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def generate_trading_dates(count: int, end_date: Optional[date] = None) -> List[str]:
    cur = _latest_weekday(end_date)
    dates: List[str] = []
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur.strftime("%Y-%m-%d"))
        cur -= timedelta(days=1)
    dates.reverse()
    return dates


def generate_harness_bars(end_date: Optional[date] = None) -> List[Dict[str, Any]]:
    """与 `tests/e2e_v45/conftest.py::generate_ohlcv_bars` 同一算法的独立实现。

    造数使用与 harness 相同的 `np.random.default_rng(seed)`（这是*原始行情数据*的定义，
    不是被测业务逻辑）；信号/撮合/盯市在本模块内另行独立实现。
    """
    import numpy as np

    cfg = HARNESS_NVDA
    dates = generate_trading_dates(cfg["count"], end_date=end_date)
    rng = np.random.default_rng(cfg["seed"])
    price = float(cfg["start_price"])
    bars: List[Dict[str, Any]] = []
    n = cfg["count"]
    for i, day in enumerate(dates):
        if i == 0:
            close = float(cfg["start_price"])
        else:
            if cfg["breakout_tail"] and i >= n - 10:
                ret = abs(cfg["daily_return"]) + 0.015
            else:
                ret = cfg["daily_return"] + float(rng.normal(0.0, cfg["volatility"]))
            close = max(0.01, price * (1.0 + ret))
        open_ = max(0.01, price * (1.0 + float(rng.normal(0.0, cfg["volatility"] * 0.25))))
        spread = max(0.002, abs(float(rng.normal(0.0, cfg["volatility"] * 0.6))) + 0.004)
        high = max(open_, close) * (1.0 + spread)
        low = max(0.005, min(open_, close) * (1.0 - spread))
        open_, high, low, close = (round(v, 4) for v in (open_, high, low, close))
        price = close
        volume = round(cfg["base_volume"] * 1.9, 2) if i >= n - 5 else round(
            max(100.0, cfg["base_volume"] * (0.85 + 0.3 * float(rng.random()))), 2
        )
        bars.append(
            {"date": day, "open": open_, "high": max(high, open_, close), "low": min(low, open_, close), "close": close, "volume": volume}
        )
    return bars


# ---------------------------------------------------------------------------
# 2. 交易所收盘规则（独立实现，不复用仓库谓词）
# ---------------------------------------------------------------------------
def us_session_close_utc(day: date) -> datetime:
    return datetime.combine(day, US_CLOSE_LOCAL, tzinfo=NY).astimezone(timezone.utc)


def is_closed(day: date, now_utc: datetime) -> bool:
    return us_session_close_utc(day) <= now_utc


def _parse_day(s: str) -> date:
    return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()


# ---------------------------------------------------------------------------
# 3. 独立回测实现（MA 交叉 + next_open + US 执行成本）
# ---------------------------------------------------------------------------
@dataclass
class Trade:
    action: str
    date: str
    price: float
    shares: float
    notional: float
    fee: float
    cash_after: float
    exit_reason: Optional[str] = None


@dataclass
class RunResult:
    label: str
    bars: int
    first_date: str
    last_date: str
    final_cash: float
    final_shares: float
    final_position_value: float
    final_equity: float
    total_return_pct: float
    trades: List[Trade] = field(default_factory=list)
    equity: List[Dict[str, Any]] = field(default_factory=list)


def _ma(values: List[float], window: int, min_periods: Optional[int] = None) -> List[Optional[float]]:
    mp = min_periods or window
    out: List[Optional[float]] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= window:
            running -= values[i - window]
        if i + 1 >= mp:
            out.append(running / float(min(i + 1, window)))
        else:
            out.append(None)
    return out


def ma_cross_signals(closes: List[float], fast: int = 10, slow: int = 30, trend: int = 100) -> List[int]:
    """与 `MaTrendCrossStrategy.generate_signals` 等价的独立实现（严格因果）。"""
    n = len(closes)
    ma_fast = _ma(closes, fast)
    ma_slow = _ma(closes, slow)
    min_trend = min(trend, max(20, slow))
    ma_trend = _ma(closes, trend, min_periods=min_trend)
    signals = [0] * n
    for i in range(n):
        f, s = ma_fast[i], ma_slow[i]
        pf = ma_fast[i - 1] if i > 0 else None
        ps = ma_slow[i - 1] if i > 0 else None
        if None in (f, s, pf, ps):
            continue
        if f > s and pf <= ps and ma_trend[i] is not None and closes[i] > ma_trend[i]:
            signals[i] = 1
        elif f < s and pf >= ps:
            signals[i] = -1
    return signals


def _round_buy_qty(raw_qty: float, spec: Dict[str, Any]) -> float:
    if raw_qty <= 0 or not math.isfinite(raw_qty):
        return 0.0
    if raw_qty < spec["min_buy_qty"]:
        return 0.0
    if spec["qty_step"] <= 1.0:
        return float(math.floor(raw_qty))
    lots = math.floor(raw_qty / spec["qty_step"])
    return float(lots * spec["qty_step"])


def _leg(
    side: str,
    desired_qty: float,
    raw_price: float,
    bar_volume: float,
    spec: Dict[str, Any],
    commission_per_trade: float,
    slippage_pct: float,
) -> Dict[str, float]:
    qty = max(0.0, float(desired_qty))
    if bar_volume > 0:
        max_liq = float(bar_volume) * spec["max_bar_volume_pct"]
        if qty > max_liq:
            qty = _round_buy_qty(max_liq, spec) if side == "BUY" else float(math.floor(max_liq))
    if qty <= 0 or raw_price <= 0:
        return {"qty": 0.0, "fill_price": 0.0, "notional": 0.0, "fee": 0.0, "slippage_cost": 0.0}
    participation = qty / max(bar_volume, 1.0) if bar_volume > 0 else 0.0
    base_slip = max(float(slippage_pct or 0.0), spec["base_slippage_pct"])
    impact_slip = spec["impact_coeff"] * math.sqrt(min(participation, 0.50)) * 0.01
    eff_slip = min(0.05, base_slip + impact_slip)
    fill = raw_price * (1.0 + eff_slip) if side == "BUY" else raw_price * max(0.01, 1.0 - eff_slip)
    notional = qty * fill
    comm = max(notional * spec["commission_rate"], spec["min_commission"]) if notional > 0 else 0.0
    tax_rate = spec["buy_tax_rate"] if side == "BUY" else spec["sell_tax_rate"]
    fee = comm + notional * (tax_rate + spec["transfer_fee_rate"])
    return {
        "qty": qty,
        "fill_price": fill,
        "notional": notional,
        "fee": fee,
        "slippage_cost": abs(fill - raw_price) * qty,
    }


def run_independent_backtest(
    bars: List[Dict[str, Any]],
    label: str,
    *,
    initial_capital: float = INITIAL_CAPITAL,
    commission_per_trade: float = COMMISSION_PER_TRADE,
    slippage_pct: float = SLIPPAGE_PCT,
    strategy_params: Optional[Dict[str, int]] = None,
) -> RunResult:
    params = {**STRATEGY_PARAMS, **(strategy_params or {})}
    spec: Dict[str, Any] = US_SPEC
    if not bars:
        raise ValueError("no bars")
    closes = [float(b["close"]) for b in bars]
    opens = [float(b["open"]) for b in bars]
    volumes = [float(b.get("volume") or 0.0) for b in bars]
    labels = [str(b["date"])[:10] for b in bars]
    signals = ma_cross_signals(closes, params["fast_period"], params["slow_period"], params["trend_period"])

    cash = float(initial_capital)
    shares = 0.0
    entry_price = 0.0
    entry_fee_remaining = 0.0
    trades: List[Trade] = []
    equity_curve: List[Dict[str, Any]] = []
    pending = 0
    for i in range(len(bars)):
        open_p, close_p, vol_p, label = opens[i], closes[i], volumes[i], labels[i]
        suspended = vol_p <= 0.0
        # Phase A: 执行上一根收盘产生的信号（次根开盘）
        if pending != 0 and not suspended:
            if pending == -1 and shares > 0:
                leg = _leg("SELL", shares, open_p, vol_p, spec, commission_per_trade, slippage_pct)
                if leg["qty"] > 0:
                    filled = leg["qty"]
                    rem = max(0.0, shares - filled)
                    if rem < 0.5:
                        rem = 0.0
                    alloc_entry_fee = entry_fee_remaining * (filled / max(shares, 1e-12)) if rem > 0 else entry_fee_remaining
                    cash += leg["notional"] - leg["fee"]
                    trades.append(
                        Trade(
                            action="SELL_PARTIAL" if rem > 0 else "SELL",
                            date=label,
                            price=leg["fill_price"],
                            shares=filled,
                            notional=leg["notional"],
                            fee=leg["fee"],
                            cash_after=cash,
                            exit_reason="SIGNAL_EXIT",
                        )
                    )
                    if rem > 0:
                        shares = float(math.floor(rem))
                        entry_fee_remaining = max(0.0, entry_fee_remaining - alloc_entry_fee)
                        pending = -1
                    else:
                        shares = 0.0
                        entry_price = 0.0
                        entry_fee_remaining = 0.0
                        pending = 0
            elif pending == 1 and shares == 0 and cash > 0:
                est_slip = max(slippage_pct, spec["base_slippage_pct"])
                est_price = open_p * (1.0 + est_slip)
                raw_qty = (cash * TARGET_ALLOC_PCT) / max(est_price, 1e-9)
                buy_qty = _round_buy_qty(raw_qty, spec)
                if buy_qty > 0:
                    leg = _leg("BUY", buy_qty, open_p, vol_p, spec, commission_per_trade, slippage_pct)
                    if leg["qty"] > 0 and (leg["notional"] + leg["fee"]) > cash:
                        scale = (cash * 0.98) / max(leg["notional"] + leg["fee"], 1e-9)
                        buy_qty = _round_buy_qty(leg["qty"] * scale, spec)
                        leg = _leg("BUY", buy_qty, open_p, vol_p, spec, commission_per_trade, slippage_pct)
                    if leg["qty"] > 0 and leg["notional"] >= spec["min_notional"] and cash >= leg["notional"] + leg["fee"]:
                        cash -= leg["notional"] + leg["fee"]
                        shares = float(leg["qty"])
                        entry_price = float(leg["fill_price"])
                        entry_fee_remaining = float(leg["fee"])
                        trades.append(
                            Trade(
                                action="BUY",
                                date=label,
                                price=entry_price,
                                shares=shares,
                                notional=leg["notional"],
                                fee=leg["fee"],
                                cash_after=cash,
                            )
                        )
                pending = 0
        # Phase B: 本脚本显式不启用止损/止盈（W07 payload 未传，API 默认 None）
        # Phase C（收盘）：本根信号等到下一根开盘执行；只在可执行状态下挂单（与引擎一致）
        sig = signals[i]
        if sig == 1 and shares == 0:
            pending = 1
        elif sig == -1 and shares > 0:
            pending = -1
        equity_curve.append(
            {
                "date": label,
                "cash": round(cash, 2),
                "shares": shares,
                "position_value": round(shares * close_p, 2),
                "equity": round(cash + shares * close_p, 2),
            }
        )
    final = equity_curve[-1]
    total_return_pct = ((final["equity"] - initial_capital) / initial_capital) * 100.0
    return RunResult(
        label=label,
        bars=len(bars),
        first_date=labels[0],
        last_date=labels[-1],
        final_cash=round(cash, 2),
        final_shares=shares,
        final_position_value=round(shares * closes[-1], 2),
        final_equity=final["equity"],
        total_return_pct=round(total_return_pct, 10),
        trades=trades,
        equity=equity_curve,
    )


# ---------------------------------------------------------------------------
# 4. 场景：255 根 / 254 根 / 未收盘反例
# ---------------------------------------------------------------------------
def bars_1y(end_date: Optional[date] = None) -> List[Dict[str, Any]]:
    return generate_harness_bars(end_date=end_date)[-PERIOD_1Y_BARS:]


def _as_dict(r: RunResult) -> Dict[str, Any]:
    return {
        "label": r.label,
        "bars": r.bars,
        "first_date": r.first_date,
        "last_date": r.last_date,
        "final_cash": r.final_cash,
        "final_shares": r.final_shares,
        "final_position_value": r.final_position_value,
        "final_equity": r.final_equity,
        "total_return_pct": r.total_return_pct,
        "trade_count": len([t for t in r.trades if t.action != "SELL_PARTIAL"]),
        "trades": [
            {
                "action": t.action,
                "date": t.date,
                "price": round(t.price, 4),
                "shares": t.shares,
                "notional": round(t.notional, 2),
                "fee": round(t.fee, 2),
                "cash_after": round(t.cash_after, 2),
                "exit_reason": t.exit_reason,
            }
            for t in r.trades
        ],
    }


def build_report(
    *,
    now_utc: Optional[datetime] = None,
    end_date: Optional[date] = None,
    repeat: int = 1,
) -> Dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    all_bars = generate_harness_bars(end_date=end_date)
    window = all_bars[-PERIOD_1Y_BARS:]
    last_day = _parse_day(window[-1]["date"])
    last_closed = is_closed(last_day, now)

    # 场景 A/B：同一批 255 根，分别「全部 255 根」与「排除最后一根（旧同步兜底）」
    r255 = run_independent_backtest(window, "ALL_255_INCLUDING_LAST")
    r254 = run_independent_backtest(window[:-1], "LAST_BAR_EXCLUDED")
    delta_equity = round(r255.final_equity - r254.final_equity, 2)
    delta_pp = round(r255.total_return_pct - r254.total_return_pct, 4)
    # 对账：差额应等于「期末持股 × (末根收盘 − 次末根收盘)」
    expected_delta = round(r255.final_shares * (float(window[-1]["close"]) - float(window[-2]["close"])), 2)

    # 场景 C（反例）：把「尚未收盘的最后一根」当成已收盘算进去。
    # 固定时钟 = 最后一根交易日的盘中（15:00Z，纽约 10:00 EST），此时该 bar 必然未收盘。
    session_day = last_day
    counter_now = datetime.combine(session_day, time(15, 0), tzinfo=timezone.utc)
    r_unclosed_excluded = run_independent_backtest(window[:-1], "COUNTEREXAMPLE_CORRECT_EXCLUDE_UNCLOSED")
    r_unclosed_included = run_independent_backtest(window, "COUNTEREXAMPLE_WRONG_INCLUDE_UNCLOSED")
    counter_delta_pp = round(r_unclosed_included.total_return_pct - r_unclosed_excluded.total_return_pct, 4)

    runs = [_as_dict(r255), _as_dict(r254)]
    if repeat > 1:
        fingerprints = []
        for _ in range(repeat):
            rr = run_independent_backtest(window, "repeat")
            fingerprints.append(
                {
                    "final_equity": rr.final_equity,
                    "total_return_pct": rr.total_return_pct,
                    "trades": [(t.action, t.date, round(t.price, 4), t.shares) for t in rr.trades],
                }
            )
        stable = all(fp == fingerprints[0] for fp in fingerprints)
    else:
        fingerprints, stable = [], True

    return {
        "generated_at_utc": now.isoformat(),
        "provider_bars": {
            "total": len(all_bars),
            "window_1y": len(window),
            "first_date": window[0]["date"],
            "last_date": window[-1]["date"],
            "last_3_bars": window[-3:],
        },
        "closed_bar_rule": {
            "rule": "US 常规时段 16:00 America/New_York；session_close_utc <= now_utc 才算已收盘",
            "last_bar_session_close_utc": us_session_close_utc(last_day).isoformat(),
            "now_utc": now.isoformat(),
            "last_bar_is_closed_now": last_closed,
        },
        "scenario_all_255": runs[0],
        "scenario_exclude_last": runs[1],
        "reconciliation": {
            "final_cash_equal": r255.final_cash == r254.final_cash,
            "final_shares_equal": r255.final_shares == r254.final_shares,
            "trade_list_equal": [
                (t.action, t.date, round(t.price, 4), t.shares) for t in r255.trades
            ]
            == [(t.action, t.date, round(t.price, 4), t.shares) for t in r254.trades],
            "delta_equity": delta_equity,
            "expected_delta_equity_from_last_close": expected_delta,
            "delta_pct_points": delta_pp,
        },
        "counterexample_unclosed_last_bar": {
            "fixed_now_utc": counter_now.isoformat(),
            "last_bar_session_close_utc": us_session_close_utc(session_day).isoformat(),
            "correct_excluded": {
                "bars": r_unclosed_excluded.bars,
                "total_return_pct": r_unclosed_excluded.total_return_pct,
                "final_equity": r_unclosed_excluded.final_equity,
            },
            "wrong_included": {
                "bars": r_unclosed_included.bars,
                "total_return_pct": r_unclosed_included.total_return_pct,
                "final_equity": r_unclosed_included.final_equity,
            },
            "delta_pct_points": counter_delta_pp,
            "check_must_reject_inclusion": abs(counter_delta_pp) > 1e-9,
        },
        "repeatability": {"runs": repeat, "identical": stable, "fingerprints": fingerprints},
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="S1-C 独立复算 W07（不调用被测回测模块）")
    p.add_argument("--json-out", default="")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--as-of", default="", help="固定 now_utc（ISO8601），用于可重复演示盘中/收盘后口径")
    p.add_argument("--end-date", default="", help="固定 provider 序列末根交易日（YYYY-MM-DD）")
    p.add_argument("--counterexample", action="store_true", help="额外打印未收盘反例")
    args = p.parse_args(argv)

    raw_as_of = (args.as_of or "").strip()
    if raw_as_of.endswith("Z"):
        raw_as_of = raw_as_of[:-1] + "+00:00"
    now = datetime.fromisoformat(raw_as_of) if raw_as_of else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end_date = _parse_day(args.end_date) if args.end_date else None
    report = build_report(now_utc=now, end_date=end_date, repeat=max(1, args.repeat))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
