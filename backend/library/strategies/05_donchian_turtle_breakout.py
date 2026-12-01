"""海龟唐奇安通道突破策略 (Donchian Turtle Breakout)
经典趋势突破规则：收盘价创近 N 日新高时顺势介入，跌破近 M 日低点时无条件离场，专门捕捉主升浪。
"""

STRATEGY_NAME = "海龟通道突破"
STRATEGY_SUMMARY = "化繁为简的经典突破法：创近 20 日新高说明多头资金合力突破，跟随上车；跌破近 10 日低点说明趋势破坏，果断认错或锁定利润。"
STRATEGY_CATEGORY = "breakout"
SUITABLE_MARKET = "高弹性成长股 · 商品/黄金 ETF · 加密趋势行情"
RISK_NOTE = "胜率通常在 35%~45%，靠「小亏大赚」的高盈亏比取胜，需要耐心承受连续小额止损。"

# @param entry_len int 20 range=10:60:5 label=突破创高周期 desc=突破过去多少根K线的最高价入场
# @param exit_len int 10 range=5:30:5 label=跌破离场周期 desc=跌破过去多少根K线的最低价退出
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["BTC-USDT"])
    ctx.set_benchmark("BTC-USDT")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(65)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="breakout",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    entry_len = int(ctx.params.get("entry_len", 20))
    exit_len = int(ctx.params.get("exit_len", 10))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < max(entry_len, exit_len) + 5:
            continue
        dc_in = ctx.indicators.donchian_channel(df, entry_len)
        dc_out = ctx.indicators.donchian_channel(df, exit_len)
        c_now = float(df["close"].iloc[-1])
        pos = ctx.get_position(symbol)

        if pos.qty <= 0 and c_now > float(dc_in["upper"].iloc[-1]):
            ctx.order_target_percent(symbol, target_pct, reason=f"收盘突破过去 {entry_len} 日最高点")
        elif pos.qty > 0 and c_now < float(dc_out["lower"].iloc[-1]):
            ctx.order_target_percent(symbol, 0.0, reason=f"收盘跌破过去 {exit_len} 日最低点退出")
