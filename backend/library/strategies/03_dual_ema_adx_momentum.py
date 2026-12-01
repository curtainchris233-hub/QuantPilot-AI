"""双均线 + ADX 趋势强度过滤策略 (Dual EMA + ADX Regime)
只有当 ADX 确认市场真的走出了单边趋势（而非无序震荡）时，才响应快慢均线金叉；死叉立即离场。
"""

STRATEGY_NAME = "双均线 + ADX 趋势过滤"
STRATEGY_SUMMARY = "经典均线金叉的实战升级版：先用 ADX 确认趋势已经形成，过滤掉一半以上的震荡假金叉。"
STRATEGY_CATEGORY = "trend"
SUITABLE_MARKET = "宽基指数 ETF · 港美股大市值龙头 · A 股核心白马"
RISK_NOTE = "均线类策略天然略滞后于最低点，核心目标是吃鱼身而非抄最底。"

# @param fast_ema int 12 range=5:40:3 label=快线EMA周期
# @param slow_ema int 30 range=15:100:5 label=慢线EMA周期
# @param adx_min float 20.0 range=12.0:35.0:2.0 label=ADX趋势门槛 desc=高于该值说明行情有明确方向
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["AAPL"])
    ctx.set_benchmark("SPY")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(60)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="trend_following",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    fast_n = int(ctx.params.get("fast_ema", 12))
    slow_n = max(fast_n + 2, int(ctx.params.get("slow_ema", 30)))
    adx_min = float(ctx.params.get("adx_min", 20.0))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < slow_n + 20:
            continue
        close = df["close"]
        e_fast = ctx.indicators.ema(close, fast_n)
        e_slow = ctx.indicators.ema(close, slow_n)
        adx_val = float(ctx.indicators.adx(df, 14)["adx"].iloc[-1])

        golden = bool(ctx.indicators.cross_up(e_fast, e_slow).iloc[-1])
        death = bool(ctx.indicators.cross_down(e_fast, e_slow).iloc[-1])

        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and golden and adx_val >= adx_min:
            ctx.order_target_percent(symbol, target_pct, reason=f"EMA{fast_n}/{slow_n} 金叉且 ADX={adx_val:.1f} 趋势确立")
        elif pos.qty > 0 and death:
            ctx.order_target_percent(symbol, 0.0, reason=f"EMA{fast_n}/{slow_n} 死叉退出")
