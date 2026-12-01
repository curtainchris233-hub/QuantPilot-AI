"""滚动成交量加权均价（VWAP）收回波段策略 (Rolling VWAP Reclaim)
跟踪机构成交重心（滚动 20 日 VWAP）：价格放量重新站回机构成本线之上且资金流转正时进场，有效跌破重心线退出。
"""

STRATEGY_NAME = "VWAP 机构成本线收回波段"
STRATEGY_SUMMARY = "VWAP 代表近期大多数买盘的真实平均成本。当价格放量重新站上 20 日 VWAP 且资金流为正时，说明买盘重新掌握主导权。"
STRATEGY_CATEGORY = "volume_price"
SUITABLE_MARKET = "高流动性美股龙头 · 港股大盘股 · 主流加密现货"
RISK_NOTE = "成交量稀薄的小盘股 VWAP 失真度较高，请优先用于高换手标的。"

# @param vwap_len int 20 range=10:60:5 label=VWAP窗口周期
# @param cmf_len int 20 range=10:40:5 label=资金流CMF周期
# @param target_pct float 0.90 range=0.10:1.0:0.10 label=目标仓位比例


def initialize(ctx):
    ctx.set_universe(["AVGO"])
    ctx.set_benchmark("QQQ")
    ctx.subscribe(frequency="1d")
    ctx.set_warmup(65)
    ctx.set_metadata(
        name_zh=STRATEGY_NAME,
        summary_plain_zh=STRATEGY_SUMMARY,
        strategy_family="volume_price",
        direction_mode="long_only",
    )


def handle_data(ctx, bar_map):
    vwap_len = int(ctx.params.get("vwap_len", 20))
    cmf_len = int(ctx.params.get("cmf_len", 20))
    target_pct = float(ctx.params.get("target_pct", 0.90))

    for symbol, df in bar_map.items():
        if len(df) < max(vwap_len, cmf_len) + 5:
            continue
        vw = ctx.indicators.rolling_vwap(df, vwap_len)
        cmf_s = ctx.indicators.cmf(df, cmf_len)
        reclaim = bool(ctx.indicators.cross_up(df["close"], vw).iloc[-1])
        breakdown = bool(ctx.indicators.cross_down(df["close"], vw).iloc[-1])
        flow_pos = float(cmf_s.iloc[-1]) > 0.0

        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and reclaim and flow_pos:
            ctx.order_target_percent(symbol, target_pct, reason=f"收盘收回 {vwap_len} 日 VWAP 成本线且资金流为正")
        elif pos.qty > 0 and breakdown:
            ctx.order_target_percent(symbol, 0.0, reason=f"收盘跌破 {vwap_len} 日 VWAP 机构成本线离场")
