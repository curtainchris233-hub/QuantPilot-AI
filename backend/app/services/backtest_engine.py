"""Rigorous Backtest Engine with Pre-Flight Three-Question Gate, Cost Sensitivity,
Benchmark Comparison (SPY/QQQ), and Statistical Robustness Validation.

Inherits Vibe-Research's core backtest philosophy:
- Gate refuses invalid backtests up front (never outputs misleading numbers with hidden warnings)
- Signal at close `t` executes on bar `t+1` (zero lookahead bias)
- Explicit Pre-Cost vs Post-Cost comparison (`cost_comparison`)
- Bootstrap Sharpe 95% CI + 5-Window Walk-Forward validation
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.adapters.vibe_research_adapter import vibe_research_adapter
from app.db import db, utc_now_iso
from app.models.schemas import BacktestRequest, OhlcvBar
from app.services.market_data import market_gateway, resolve_symbol_identity
from app.services.strategy_registry import STRATEGY_REGISTRY, StrategySpec


class BacktestGateRefusalError(ValueError):
    """Raised when the pre-flight backtest gate rejects an unsound configuration."""

    def __init__(self, reason: str, remedy: str, gate_step: str) -> None:
        self.reason = reason
        self.remedy = remedy
        self.gate_step = gate_step
        super().__init__(f"[{gate_step}] {reason} | 建议: {remedy}")


def _parse_iso_date(s: str, field_name: str) -> date:
    try:
        return datetime.strptime(s.strip()[:10], "%Y-%m-%d").date()
    except Exception as exc:
        raise BacktestGateRefusalError(
            reason=f"{field_name} 日期格式无效 ({s!r})",
            remedy="请使用标准 YYYY-MM-DD 日期格式（例如 2024-01-01）",
            gate_step="Gate-2 时间与样本检验",
        ) from exc


def validate_backtest_gate(req: BacktestRequest) -> Tuple[StrategySpec, List[Dict[str, str]], Dict[str, Any]]:
    """Run the 3-Question Pre-Flight Gate before loading/running backtest."""
    # Question 0: Strategy existence
    spec = STRATEGY_REGISTRY.get(req.strategy_id)
    if spec is None:
        raise BacktestGateRefusalError(
            reason=f"未注册的策略 ID: {req.strategy_id!r}",
            remedy=f"请从已注册策略中选择: {', '.join(STRATEGY_REGISTRY)}",
            gate_step="Gate-1 标的与策略校验",
        )

    # Question 1: Market & currency consistency + shorting rules
    identities = [resolve_symbol_identity(sym) for sym in req.symbols]
    markets = {x["market"] for x in identities}
    if len(markets) > 1:
        raise BacktestGateRefusalError(
            reason=f"股票池混入了跨市场/跨币种标的 ({sorted(markets)})，未配置历史逐日外汇折算曲线时合并净值失真",
            remedy="请在同一市场内运行组合回测（如纯美股 AAPL,MSFT,NVDA 或纯 A 股 600519.SH）",
            gate_step="Gate-1 市场规则与结算币种校验",
        )
    market_key = next(iter(markets))
    market_rules = vibe_research_adapter.get_market_rules(market_key)
    if req.allow_short and not market_rules["can_short"]:
        raise BacktestGateRefusalError(
            reason=f"{market_rules['label']} 不支持融券做空回测（allow_short=True 被拦截）",
            remedy="请关闭做空选项 (allow_short=False)",
            gate_step="Gate-3 市场微观结构限制",
        )

    # Question 2: Style & granularity / date sanity
    style_rules = vibe_research_adapter.get_style_rules(req.style)
    if req.style == "intraday":
        raise BacktestGateRefusalError(
            reason="日内做 T (intraday) 需要真实分钟级 Tick/1m K线，禁止使用日线 OHLCV 伪造日内成交路径",
            remedy="请将回测口径切换为 短线/波段 (swing) 或 长线 (long)",
            gate_step="Gate-2 K线粒度与交易频率匹配",
        )

    d_start = _parse_iso_date(req.start_date, "start_date")
    d_end = _parse_iso_date(req.end_date, "end_date")
    if d_start >= d_end:
        raise BacktestGateRefusalError(
            reason=f"回测起始日期 ({d_start}) 必须早于结束日期 ({d_end})",
            remedy="请拉大回测起止时间窗口",
            gate_step="Gate-2 时间范围检验",
        )
    cal_days = (d_end - d_start).days
    min_bars = int(style_rules["min_bars"])
    est_bars = int(cal_days * 252 / 365)
    if est_bars < min_bars:
        raise BacktestGateRefusalError(
            reason=f"{style_rules['label']} 口径至少需要 {min_bars} 根交易日 K 线，当前区间 ({d_start} ~ {d_end}) 预计仅约 {est_bars} 根。{style_rules['why_min']}",
            remedy=f"请将起始日期向前延伸至少 {int(min_bars * 365 / 245)} 个自然日，或改用波段口径",
            gate_step="Gate-2 统计样本充足性检验",
        )

    # Question 3: Dry-run strategy parameter validation on tiny dummy frame to catch invalid params early
    dummy_idx = pd.date_range("2023-01-01", periods=max(80, spec.warmup_bars + 5), freq="B")
    dummy_df = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": np.linspace(100.0, 110.0, len(dummy_idx)), "volume": 1000.0},
        index=dummy_idx,
    )
    try:
        spec.generator({identities[0]["canonical"]: dummy_df}, req.strategy_params)
    except ValueError as exc:
        raise BacktestGateRefusalError(
            reason=f"策略参数校验未通过: {exc}",
            remedy="请检查并修正策略参数阈值关系",
            gate_step="Gate-3 策略参数合法性检验",
        ) from exc

    return spec, identities, market_rules


def _simulate_portfolio(
    price_df: pd.DataFrame,
    raw_weights_df: pd.DataFrame,
    initial_capital: float,
    commission_rate: float,
    slippage_rate: float,
    stamp_tax_sell: float,
    rebalance_days: int,
    max_positions: int,
    max_single_weight: float,
    stop_loss_pct: Optional[float],
    take_profit_pct: Optional[float],
) -> Dict[str, Any]:
    """Simulate daily portfolio with t+1 execution, stop-loss/take-profit, and transaction costs."""
    dates = price_df.index.tolist()
    symbols = list(price_df.columns)
    n_days = len(dates)

    # Shift weights by 1 bar: signal on day t close -> target weight entering day t+1
    shifted_targets = raw_weights_df.shift(1).fillna(0.0)

    rets_df = price_df.pct_change().fillna(0.0)
    equity = float(initial_capital)
    equity_curve: List[float] = []
    current_weights = pd.Series(0.0, index=symbols, dtype=float)
    entry_prices: Dict[str, float] = {}
    total_fees_paid = 0.0

    open_trades: Dict[str, Dict[str, Any]] = {}
    completed_trades: List[Dict[str, Any]] = []

    for i, dt in enumerate(dates):
        day_str = str(dt)[:10]
        prices_today = price_df.iloc[i]
        day_rets = rets_df.iloc[i]

        # Step 1: Decide whether to rebalance or trigger stop-loss / take-profit
        target_w = current_weights.copy()
        is_rebal_day = (i == 1) or (rebalance_days <= 1) or (i % rebalance_days == 0)
        if is_rebal_day and i >= 1:
            cand = shifted_targets.iloc[i].copy().clip(lower=0.0)
            if (cand > 0).sum() > max_positions:
                top_syms = cand.nlargest(max_positions).index
                cand.loc[~cand.index.isin(top_syms)] = 0.0
            cand = cand.clip(upper=max_single_weight)
            total_w = float(cand.sum())
            if total_w > 1.0:
                cand = cand / total_w
            target_w = cand

        # Check per-position stop-loss / take-profit against entry price
        if i >= 1:
            for sym in symbols:
                if current_weights[sym] > 1e-6 and sym in entry_prices:
                    ep = entry_prices[sym]
                    px_prev = float(price_df[sym].iloc[i - 1])
                    if ep > 0:
                        cum_chg = (px_prev - ep) / ep
                        if stop_loss_pct and cum_chg <= -stop_loss_pct:
                            target_w[sym] = 0.0
                        elif take_profit_pct and cum_chg >= take_profit_pct:
                            target_w[sym] = 0.0

        # Step 2: Execute weight transitions and deduct commission + slippage + stamp tax
        delta_w = target_w - current_weights
        buy_turnover = float(delta_w.clip(lower=0.0).sum())
        sell_turnover = float((-delta_w.clip(upper=0.0)).sum())
        total_turnover = buy_turnover + sell_turnover

        if total_turnover > 1e-6:
            fee_frac = (
                total_turnover * (commission_rate + slippage_rate)
                + sell_turnover * stamp_tax_sell
            )
            fee_cash = equity * fee_frac
            equity -= fee_cash
            total_fees_paid += fee_cash

            # Track round-trip trade lifecycle
            for sym in symbols:
                prev_w = float(current_weights[sym])
                new_w = float(target_w[sym])
                px = float(prices_today[sym])
                if prev_w <= 1e-6 and new_w > 1e-6:
                    entry_prices[sym] = px
                    open_trades[sym] = {
                        "symbol": sym,
                        "entry_date": day_str,
                        "entry_idx": i,
                        "entry_price": round(px, 4),
                        "weight": round(new_w, 4),
                    }
                elif prev_w > 1e-6 and new_w <= 1e-6 and sym in open_trades:
                    tr = open_trades.pop(sym)
                    entry_prices.pop(sym, None)
                    ep = tr["entry_price"]
                    gross_ret = (px - ep) / ep if ep > 0 else 0.0
                    net_ret = gross_ret - 2.0 * (commission_rate + slippage_rate) - stamp_tax_sell
                    completed_trades.append(
                        {
                            "symbol": sym,
                            "entry_date": tr["entry_date"],
                            "exit_date": day_str,
                            "holding_days": max(1, i - int(tr["entry_idx"])),
                            "entry_price": ep,
                            "exit_price": round(px, 4),
                            "weight": tr["weight"],
                            "return_pct": round(net_ret * 100.0, 2),
                            "pnl": round(initial_capital * tr["weight"] * net_ret, 2),
                        }
                    )

            current_weights = target_w.copy()

        # Step 3: Accrue daily portfolio return
        port_ret = float((current_weights * day_rets).sum())
        equity *= (1.0 + port_ret)
        equity_curve.append(equity)

    # Close remaining open positions at end of window for trade statistics transparency
    last_day_str = str(dates[-1])[:10]
    for sym, tr in list(open_trades.items()):
        px = float(price_df[sym].iloc[-1])
        ep = tr["entry_price"]
        gross_ret = (px - ep) / ep if ep > 0 else 0.0
        net_ret = gross_ret - (commission_rate + slippage_rate)
        completed_trades.append(
            {
                "symbol": sym,
                "entry_date": tr["entry_date"],
                "exit_date": f"{last_day_str} (Open)",
                "holding_days": max(1, (n_days - 1) - int(tr["entry_idx"])),
                "entry_price": ep,
                "exit_price": round(px, 4),
                "weight": tr["weight"],
                "return_pct": round(net_ret * 100.0, 2),
                "pnl": round(initial_capital * tr["weight"] * net_ret, 2),
            }
        )

    eq_series = pd.Series(equity_curve, index=dates, dtype=float)
    return {
        "equity_series": eq_series,
        "trades": completed_trades,
        "total_fees_paid": round(total_fees_paid, 2),
    }


def _compute_metrics(
    eq_series: pd.Series,
    trades: List[Dict[str, Any]],
    initial_capital: float,
    total_fees_paid: float,
    bench_series: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    n = len(eq_series)
    if n < 2:
        return {}
    final_eq = float(eq_series.iloc[-1])
    total_return = (final_eq - initial_capital) / initial_capital
    years = max(n / 252.0, 1 / 252.0)
    cagr = (final_eq / initial_capital) ** (1.0 / years) - 1.0 if final_eq > 0 else -1.0

    daily_rets = eq_series.pct_change().dropna()
    std_d = float(daily_rets.std(ddof=1)) if len(daily_rets) > 1 else 0.0
    ann_vol = std_d * math.sqrt(252.0)
    mean_d = float(daily_rets.mean()) if len(daily_rets) > 0 else 0.0
    sharpe = (mean_d / std_d * math.sqrt(252.0)) if std_d > 1e-12 else 0.0

    downside = daily_rets[daily_rets < 0.0]
    down_std = float(downside.std(ddof=1)) if len(downside) > 1 else 0.0
    sortino = (mean_d / down_std * math.sqrt(252.0)) if down_std > 1e-12 else sharpe

    peaks = eq_series.cummax()
    dd_series = (eq_series - peaks) / peaks.replace(0.0, np.nan)
    max_dd = abs(float(dd_series.min())) if len(dd_series) else 0.0
    calmar = (cagr / max_dd) if max_dd > 1e-9 else 0.0

    # Trade stats
    n_trades = len(trades)
    wins = [t for t in trades if t["return_pct"] > 0]
    losses = [t for t in trades if t["return_pct"] <= 0]
    win_rate = len(wins) / n_trades if n_trades > 0 else 0.0
    avg_win = float(np.mean([t["return_pct"] for t in wins])) if wins else 0.0
    avg_loss = abs(float(np.mean([t["return_pct"] for t in losses]))) if losses else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 1e-9 else (avg_win if avg_win > 0 else 0.0)

    gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    profit_factor = (gross_profit / gross_loss) if gross_loss > 1e-9 else (2.5 if gross_profit > 0 else 0.0)
    avg_hold = float(np.mean([t["holding_days"] for t in trades])) if trades else 0.0

    bench_total_return = None
    alpha = None
    beta = None
    if bench_series is not None and len(bench_series) >= 2:
        b0, b1 = float(bench_series.iloc[0]), float(bench_series.iloc[-1])
        if b0 > 0:
            bench_total_return = round((b1 - b0) / b0, 4)
            alpha = round(total_return - bench_total_return, 4)
        b_rets = bench_series.pct_change().dropna()
        aligned = pd.concat([daily_rets.rename("p"), b_rets.rename("b")], axis=1).dropna()
        if len(aligned) > 10 and float(aligned["b"].var()) > 1e-12:
            beta = round(float(aligned["p"].cov(aligned["b"]) / aligned["b"].var()), 3)

    return {
        "final_equity": round(final_eq, 2),
        "total_return": round(total_return, 4),
        "annual_return": round(cagr, 4),
        "max_drawdown": round(max_dd, 4),
        "annual_volatility": round(ann_vol, 4),
        "sharpe_ratio": round(sharpe, 3),
        "sortino_ratio": round(sortino, 3),
        "calmar_ratio": round(calmar, 3),
        "win_rate": round(win_rate, 4),
        "payoff_ratio": round(payoff_ratio, 3),
        "profit_factor": round(profit_factor, 3),
        "trade_count": n_trades,
        "avg_holding_days": round(avg_hold, 1),
        "execution_fees": total_fees_paid,
        "benchmark_return": bench_total_return,
        "excess_return_alpha": alpha,
        "beta": beta,
    }


def _compute_robustness(eq_series: pd.Series, n_bootstrap: int = 400, seed: int = 42) -> Dict[str, Any]:
    daily_rets = eq_series.pct_change().dropna().to_numpy()
    if len(daily_rets) < 30:
        return {"bootstrap_sharpe_ci95": None, "walk_forward_windows": []}

    rng = np.random.default_rng(seed)
    n = len(daily_rets)
    boot_sharpes: List[float] = []
    for _ in range(n_bootstrap):
        sample = rng.choice(daily_rets, size=n, replace=True)
        sd = float(sample.std(ddof=1))
        if sd > 1e-12:
            boot_sharpes.append(float(sample.mean() / sd * math.sqrt(252.0)))

    ci95 = (
        [round(float(np.percentile(boot_sharpes, 2.5)), 3), round(float(np.percentile(boot_sharpes, 97.5)), 3)]
        if boot_sharpes
        else None
    )

    # 5-Window Walk-Forward Slice Consistency
    windows = []
    chunks = np.array_split(np.arange(len(eq_series)), 5)
    for idx, ch in enumerate(chunks):
        if len(ch) < 5:
            continue
        sub = eq_series.iloc[ch]
        r = (float(sub.iloc[-1]) - float(sub.iloc[0])) / float(sub.iloc[0])
        sr_rets = sub.pct_change().dropna()
        sd = float(sr_rets.std(ddof=1)) if len(sr_rets) > 1 else 0.0
        sr = float(sr_rets.mean() / sd * math.sqrt(252.0)) if sd > 1e-12 else 0.0
        windows.append(
            {
                "window": f"W{idx + 1}",
                "start": str(sub.index[0])[:10],
                "end": str(sub.index[-1])[:10],
                "return_pct": round(r * 100.0, 2),
                "sharpe": round(sr, 2),
            }
        )
    positive_windows = sum(1 for w in windows if w["return_pct"] > 0)
    return {
        "bootstrap_sharpe_ci95": ci95,
        "walk_forward_windows": windows,
        "positive_windows_ratio": f"{positive_windows}/{len(windows)}",
    }


def run_backtest_pipeline(req: BacktestRequest) -> Dict[str, Any]:
    """Execute gated backtest + zero-cost comparison + benchmark + robustness validation."""
    spec, identities, market_rules = validate_backtest_gate(req)

    # Fetch real historical OHLCV for each symbol in universe
    data_map: Dict[str, pd.DataFrame] = {}
    provenances: Dict[str, Any] = {}
    for ident in identities:
        canonical = ident["canonical"]
        bars, prov = market_gateway.get_daily_bars(canonical, lookback_years=5)
        filtered = [b for b in bars if req.start_date <= b.date <= req.end_date]
        min_required = max(int(vibe_research_adapter.get_style_rules(req.style)["min_bars"]), spec.warmup_bars + 25)
        if len(filtered) < min_required:
            raise BacktestGateRefusalError(
                reason=(
                    f"标的 {canonical} 在区间 [{req.start_date}, {req.end_date}] 内真实可用日线仅 {len(filtered)} 根，"
                    f"低于当前口径与策略预热所需的最低 {min_required} 根样本门槛"
                ),
                remedy="请将回测起始时间向前调整，或移除上市时间过短的标的",
                gate_step="Gate-2 实盘历史样本核验",
            )
        df = pd.DataFrame([b.model_dump() for b in filtered]).set_index("date")
        data_map[canonical] = df
        provenances[canonical] = prov.model_dump()

    # Align common trading dates across universe
    close_frames = {sym: df["close"].astype(float) for sym, df in data_map.items()}
    price_df = pd.DataFrame(close_frames).dropna(how="any").sort_index()
    if len(price_df) < spec.warmup_bars + 20:
        raise BacktestGateRefusalError(
            reason=f"多标的日期对齐后共同交易日仅剩 {len(price_df)} 根，不足以支撑策略预热与评估",
            remedy="请缩短指标周期或扩大回测区间",
            gate_step="Gate-2 多标的对齐检验",
        )

    aligned_data_map = {sym: data_map[sym].loc[price_df.index] for sym in price_df.columns}
    weights_map = spec.generator(aligned_data_map, req.strategy_params)
    raw_weights_df = pd.DataFrame(weights_map, index=price_df.index).fillna(0.0)

    stamp_tax = float(market_rules.get("stamp_tax_sell", 0.0))

    # 1. Actual Post-Cost Simulation
    post_cost = _simulate_portfolio(
        price_df=price_df,
        raw_weights_df=raw_weights_df,
        initial_capital=req.initial_capital,
        commission_rate=req.commission_rate,
        slippage_rate=req.slippage_rate,
        stamp_tax_sell=stamp_tax,
        rebalance_days=req.rebalance_days,
        max_positions=req.max_positions,
        max_single_weight=req.max_single_weight,
        stop_loss_pct=req.stop_loss_pct,
        take_profit_pct=req.take_profit_pct,
    )

    # 2. Zero-Cost Sensitivity Counterfactual (Exact same signals, zero fees & zero slippage)
    pre_cost = _simulate_portfolio(
        price_df=price_df,
        raw_weights_df=raw_weights_df,
        initial_capital=req.initial_capital,
        commission_rate=0.0,
        slippage_rate=0.0,
        stamp_tax_sell=0.0,
        rebalance_days=req.rebalance_days,
        max_positions=req.max_positions,
        max_single_weight=req.max_single_weight,
        stop_loss_pct=req.stop_loss_pct,
        take_profit_pct=req.take_profit_pct,
    )

    # 3. Benchmark Alignment (SPY / QQQ / Market Default)
    bench_symbol = req.benchmark.strip().upper() or market_rules["default_benchmark"]
    bench_series: Optional[pd.Series] = None
    bench_curve_normalized: List[Dict[str, Any]] = []
    try:
        b_bars, _ = market_gateway.get_daily_bars(bench_symbol, lookback_years=5)
        b_filtered = {b.date: b.close for b in b_bars if req.start_date <= b.date <= req.end_date}
        b_raw = pd.Series(b_filtered).reindex(price_df.index).ffill().bfill()
        if b_raw.notna().sum() >= 10 and float(b_raw.iloc[0]) > 0:
            bench_series = b_raw / float(b_raw.iloc[0]) * req.initial_capital
    except Exception:
        bench_series = None

    post_eq = post_cost["equity_series"]
    pre_eq = pre_cost["equity_series"]
    metrics = _compute_metrics(
        eq_series=post_eq,
        trades=post_cost["trades"],
        initial_capital=req.initial_capital,
        total_fees_paid=post_cost["total_fees_paid"],
        bench_series=bench_series,
    )
    pre_metrics = _compute_metrics(
        eq_series=pre_eq,
        trades=pre_cost["trades"],
        initial_capital=req.initial_capital,
        total_fees_paid=0.0,
    )

    cost_comparison = {
        "pre_cost_total_return": pre_metrics.get("total_return"),
        "post_cost_total_return": metrics.get("total_return"),
        "return_drag": round((pre_metrics.get("total_return", 0.0) or 0.0) - (metrics.get("total_return", 0.0) or 0.0), 4),
        "pre_cost_annual_return": pre_metrics.get("annual_return"),
        "post_cost_annual_return": metrics.get("annual_return"),
        "pre_cost_sharpe": pre_metrics.get("sharpe_ratio"),
        "post_cost_sharpe": metrics.get("sharpe_ratio"),
        "total_fees_and_slippage_cash": post_cost["total_fees_paid"],
        "note": "费前对照将佣金、滑点与印花税归零重跑同一组信号，用于度量复利下的交易摩擦损耗。",
    }

    peaks = post_eq.cummax()
    dd_series = ((post_eq - peaks) / peaks.replace(0.0, np.nan)).fillna(0.0)

    curves = []
    for dt in post_eq.index:
        d_str = str(dt)[:10]
        row_pt: Dict[str, Any] = {
            "date": d_str,
            "equity": round(float(post_eq.loc[dt]), 2),
            "pre_cost_equity": round(float(pre_eq.loc[dt]), 2),
            "drawdown_pct": round(float(dd_series.loc[dt]) * 100.0, 2),
        }
        if bench_series is not None and dt in bench_series.index:
            row_pt["benchmark_equity"] = round(float(bench_series.loc[dt]), 2)
        curves.append(row_pt)

    robustness = _compute_robustness(post_eq)
    disclosures = [
        f"执行假设：收盘产生信号后顺延一根 K 线执行 (T+1 Bar Shift)，严禁使用未来数据。",
        f"价格口径：复权日线收盘价；市场规则：{market_rules['label']} ({market_rules['currency']})。",
        f"交易成本：双边佣金 {req.commission_rate*100:.3f}% + 滑点 {req.slippage_rate*100:.3f}%"
        + (f" + 卖出印花税 {stamp_tax*100:.3f}%" if stamp_tax > 0 else "")
        + "。",
        *spec.notes,
    ]

    result = {
        "status": "completed",
        "strategy": {
            "strategy_id": spec.strategy_id,
            "name": spec.name,
            "category": spec.category,
            "params": {**spec.default_params, **req.strategy_params},
        },
        "gate_verification": {
            "passed": True,
            "market": market_rules["label"],
            "currency": market_rules["currency"],
            "style": req.style,
            "bars_evaluated": len(price_df),
            "date_window": [str(price_df.index[0])[:10], str(price_df.index[-1])[:10]],
        },
        "benchmark_symbol": bench_symbol if bench_series is not None else None,
        "metrics": metrics,
        "cost_comparison": cost_comparison,
        "robustness": robustness,
        "curves": curves,
        "trades": post_cost["trades"][-200:],
        "disclosures": disclosures,
        "provenance": provenances,
        "created_at": utc_now_iso(),
    }

    db.execute(
        """
        INSERT INTO backtest_runs (strategy_id, symbols_json, start_date, end_date, status, summary_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            spec.strategy_id,
            json.dumps([x["canonical"] for x in identities]),
            req.start_date,
            req.end_date,
            "completed",
            json.dumps({"metrics": metrics, "cost_comparison": cost_comparison}, ensure_ascii=False),
            result["created_at"],
        ),
    )

    return result
