"""超级趋势 ATR 顺势跟踪策略 (SuperTrend ATR Trend)
基于 ATR 波动率自适应移动止损轨道，趋势由空翻多且站稳长期均线时买入，趋势翻空时果断平仓。
"""

STRATEGY_NAME = "超级趋势 ATR 跟踪"
STRATEGY_SUMMARY = "根据标的自身波动大小自动画一条「移动止损保护线」：向上翻多顺势拿住主升浪，跌破保护线翻空立刻退出，不猜顶。"
STRATEGY_CATEGORY = "trend"
SUITABLE_MARKET = "趋势性强的科技股 · 大宗商品 ETF · BTC/ETH"
RISK_NOTE = "长时间横盘震荡时会反复来回打止损，因此内置了长期均线过滤弱势区间。"

# @param atr_len int 10 range=5:30:1 label=ATR周期 desc=波动率计算窗口
# @param atr_mult float 3.0 range=1.5:5.5:0.5 label=轨道宽度倍数 desc=越大越不易被洗出，但止损略宽
# @param trend_ma int 60 range=20:200:20 label=大趋势过滤均线 desc=只在收盘高于该均线时允许开多
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["QQQ"])
    ctx.set_benchmark("QQQ")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(70)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="trend_following",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    atr_len = int(ctx.params.get("atr_len", 10))
    atr_mult = float(ctx.params.get("atr_mult", 3.0))
    trend_ma = int(ctx.params.get("trend_ma", 60))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < max(atr_len, trend_ma) + 5:
            continue
        st = ctx.indicators.supertrend(df, length=atr_len, mult=atr_mult)
        ma_long = ctx.indicators.sma(df["close"], trend_ma)
        pos = ctx.get_position(symbol)

        flip_bull = bool(st["flip_bull"].iloc[-1])
        flip_bear = bool(st["flip_bear"].iloc[-1])
        above_ma = float(df["close"].iloc[-1]) > float(ma_long.iloc[-1])

        if pos.qty <= 0 and flip_bull and above_ma:
            ctx.order_target_percent(symbol, target_pct, reason="超级趋势由空翻多且站稳长期均线")
        elif pos.qty > 0 and flip_bear:
            ctx.order_target_percent(symbol, 0.0, reason="收盘跌破超级趋势移动保护线离场")
