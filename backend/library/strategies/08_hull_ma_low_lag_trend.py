"""赫尔均线低延迟顺势波段策略 (Hull MA Fast Trend)
利用赫尔均线（HMA）消除传统均线严重滞后的缺点，当 HMA 拐头向上且收盘站上慢线时顺势持有，拐头向下立即保护利润。
"""

STRATEGY_NAME = "赫尔均线（HMA）低延迟波段"
STRATEGY_SUMMARY = "相比普通均线反应快近一倍、同时保持曲线平滑：HMA 拐头向上确认多头波段启动，拐头向下立刻止盈止损。"
STRATEGY_CATEGORY = "trend"
SUITABLE_MARKET = "宽基 ETF · 纳指科技 · 行业主题 ETF"
RISK_NOTE = "参数过短时交易频次偏高，建议日线周期使用 21~55 区间。"

# @param hma_len int 34 range=14:80:5 label=HMA周期 desc=赫尔均线平滑窗口
# @param filter_ma int 60 range=20:150:10 label=中期背景均线
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["SMH"])
    ctx.set_benchmark("QQQ")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(85)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="trend_following",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    hma_len = int(ctx.params.get("hma_len", 34))
    filter_ma = int(ctx.params.get("filter_ma", 60))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < max(hma_len, filter_ma) + 5:
            continue
        close = df["close"]
        h = ctx.indicators.hma(close, hma_len)
        ma_bg = ctx.indicators.sma(close, filter_ma)
        slope_now = float(h.iloc[-1]) - float(h.iloc[-2])
        slope_prev = float(h.iloc[-2]) - float(h.iloc[-3])
        above_bg = float(close.iloc[-1]) > float(ma_bg.iloc[-1])

        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and slope_prev <= 0 and slope_now > 0 and above_bg:
            ctx.order_target_percent(symbol, target_pct, reason=f"HMA({hma_len}) 拐头向上且价格站稳中期均线")
        elif pos.qty > 0 and slope_now < 0:
            ctx.order_target_percent(symbol, 0.0, reason=f"HMA({hma_len}) 拐头向下，顺势锁定收益")
