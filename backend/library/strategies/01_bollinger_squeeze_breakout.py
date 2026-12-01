"""缩量布林挤压突破策略 (Bollinger Keltner Squeeze Breakout)
当价格波动压缩到布林带钻入肯特纳通道内部后，首次放量向上突破上轨时介入，跌破中轨趋势转弱时离场。
"""

STRATEGY_NAME = "缩量布林挤压突破"
STRATEGY_SUMMARY = "先等行情缩量横盘把波动压到极致（蓄势），放量突破布林上轨顺势上车；收盘跌回中轨说明突破失败立刻离场。"
STRATEGY_CATEGORY = "breakout"
SUITABLE_MARKET = "美股科技成长股 · 半导体 · 加密主流现货"
RISK_NOTE = "大盘单边下跌期的假突破风险较高，建议搭配大盘均线或单笔止损使用。"

# @param bb_len int 20 range=10:60:5 label=布林周期 desc=计算布林中轨与波动带宽的K线根数
# @param bb_mult float 2.0 range=1.2:3.0:0.2 label=布林标准差倍数 desc=越大突破越严格、信号越少
# @param vol_mult float 1.25 range=0.8:2.5:0.15 label=放量确认倍数 desc=当日成交量需高于20日均量的倍数
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例 desc=触发买点时投入的资金比例


def initialize(ctx):
    ctx.set_universe(["NVDA"])
    ctx.set_benchmark("QQQ")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(65)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="breakout",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    bb_len = int(ctx.params.get("bb_len", 20))
    bb_mult = float(ctx.params.get("bb_mult", 2.0))
    vol_mult = float(ctx.params.get("vol_mult", 1.25))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < bb_len + 5:
            continue
        close = df["close"]
        bb = ctx.indicators.bollinger_bands(close, bb_len, bb_mult)
        sq = ctx.indicators.ttm_squeeze(df, bb_len=bb_len, bb_mult=bb_mult)
        vr = ctx.indicators.volume_ratio(df, 1, 20)

        c_now = float(close.iloc[-1])
        c_prev = float(close.iloc[-2])
        upper_now = float(bb["upper"].iloc[-1])
        upper_prev = float(bb["upper"].iloc[-2])
        mid_now = float(bb["mid"].iloc[-1])
        mid_prev = float(bb["mid"].iloc[-2])
        recent_squeeze = bool(sq["squeeze_on"].iloc[-6:-1].any())
        vol_ok = float(vr.iloc[-1]) >= vol_mult

        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and recent_squeeze and c_prev <= upper_prev and c_now > upper_now and vol_ok:
            ctx.order_target_percent(symbol, target_pct, reason="缩量挤压后放量向上突破布林上轨")
        elif pos.qty > 0 and c_prev >= mid_prev and c_now < mid_now:
            ctx.order_target_percent(symbol, 0.0, reason="收盘跌破布林中轨，突破动能转弱离场")
