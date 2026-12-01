"""MACD 零轴上方放量趋势策略 (MACD Zero-Line Volume Trend)
只在 MACD 处于零轴以上（多头主导区）出现金叉且量能放大时顺势做多，动能柱翻绿且死叉时退出。
"""

STRATEGY_NAME = "MACD 零轴上放量金叉"
STRATEGY_SUMMARY = "放弃弱势区抄底，只在 MACD 已经站上零轴（中期多头市场）后，借二次金叉放量发力顺势介入。"
STRATEGY_CATEGORY = "momentum"
SUITABLE_MARKET = "A 股主升波段 · 港股科技 · 美股成长股"
RISK_NOTE = "连续急涨后的高位金叉盈亏比会下降，建议配合止盈回撤保护。"

# @param fast_len int 12 range=6:20:2 label=MACD快线周期
# @param slow_len int 26 range=18:40:2 label=MACD慢线周期
# @param signal_len int 9 range=5:15:1 label=信号线周期
# @param vol_ratio_min float 1.1 range=0.8:2.2:0.1 label=最低量比门槛
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["0700.HK"])
    ctx.set_benchmark("2800.HK")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(55)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="momentum",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    fast_len = int(ctx.params.get("fast_len", 12))
    slow_len = max(fast_len + 4, int(ctx.params.get("slow_len", 26)))
    signal_len = int(ctx.params.get("signal_len", 9))
    vol_min = float(ctx.params.get("vol_ratio_min", 1.1))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < slow_len + signal_len + 5:
            continue
        m = ctx.indicators.macd(df["close"], fast_len, slow_len, signal_len)
        vr = ctx.indicators.volume_ratio(df, 1, 20)
        bull_cross = bool(ctx.indicators.cross_up(m["macd"], m["signal"]).iloc[-1])
        bear_cross = bool(ctx.indicators.cross_down(m["macd"], m["signal"]).iloc[-1])
        above_zero = float(m["macd"].iloc[-1]) > 0.0
        vol_ok = float(vr.iloc[-1]) >= vol_min

        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and bull_cross and above_zero and vol_ok:
            ctx.order_target_percent(symbol, target_pct, reason="MACD 零轴上方放量金叉启动")
        elif pos.qty > 0 and bear_cross:
            ctx.order_target_percent(symbol, 0.0, reason="MACD 死叉动能转弱离场")
