"""上升趋势 RSI 回调买点策略 (Trend Pullback RSI Reversion)
经典的「顺大势、逆小势」做法：确认标的处于长期上升通道（站稳 120/200 日线），等短线急跌 RSI 超卖企稳时低吸，反弹超买或破趋势线兑现。
"""

STRATEGY_NAME = "上升趋势 RSI 回调低吸"
STRATEGY_SUMMARY = "不追高！只在大趋势明确向上（收盘高于长期均线）的优质标的里，趁短线急跌情绪恐慌（RSI 回落超卖）时分批低吸，反弹修复后止盈。"
STRATEGY_CATEGORY = "mean_reversion"
SUITABLE_MARKET = "美股核心宽基 (SPY/QQQ) · 稳健业绩龙头 · 慢牛行业 ETF"
RISK_NOTE = "如果基本面突发黑天鹅导致趋势反转，必须依赖收盘跌破长期均线或硬止损果断离场，绝不死扛。"

# @param trend_len int 120 range=50:200:25 label=大趋势均线周期 desc=判断牛熊分界线的均线
# @param rsi_len int 14 range=2:21:2 label=RSI计算周期
# @param buy_rsi float 35.0 range=15.0:48.0:3.0 label=回调低吸RSI阈值 desc=低于该值认为短线超卖
# @param exit_rsi float 68.0 range=55.0:85.0:3.0 label=反弹止盈RSI阈值 desc=高于该值分批兑现利润
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["MSFT"])
    ctx.set_benchmark("QQQ")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(130)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="mean_reversion",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    trend_len = int(ctx.params.get("trend_len", 120))
    rsi_len = int(ctx.params.get("rsi_len", 14))
    buy_rsi = float(ctx.params.get("buy_rsi", 35.0))
    exit_rsi = float(ctx.params.get("exit_rsi", 68.0))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < trend_len + 5:
            continue
        close = df["close"]
        ma_trend = ctx.indicators.sma(close, trend_len)
        rsi_s = ctx.indicators.rsi(close, rsi_len)

        c_now = float(close.iloc[-1])
        ma_now = float(ma_trend.iloc[-1])
        r_now = float(rsi_s.iloc[-1])
        r_prev = float(rsi_s.iloc[-2])

        pos = ctx.get_position(symbol)
        # Rebound confirmation: RSI dipped into oversold and starts hooking back up above trend line
        if pos.qty <= 0 and c_now > ma_now and r_prev <= buy_rsi and r_now > r_prev:
            ctx.order_target_percent(symbol, target_pct, reason=f"站稳 {trend_len} 日均线且 RSI={r_now:.1f} 超卖回勾低吸")
        elif pos.qty > 0 and (r_now >= exit_rsi or c_now < ma_now * 0.97):
            reason = f"RSI={r_now:.1f} 反弹修复止盈" if r_now >= exit_rsi else f"有效跌破 {trend_len} 日大趋势线止损"
            ctx.order_target_percent(symbol, 0.0, reason=reason)
