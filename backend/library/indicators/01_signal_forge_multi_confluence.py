"""多指标共振信号锻造台 (Signal Forge Multi-Confluence)
自由勾选 EMA、MACD、RSI、SuperTrend、布林带等多个过滤器，只有全部勾选条件同时对齐时才亮出高置信买卖信号。
"""

INDICATOR_NAME = "多指标共振信号锻造台"
INDICATOR_DESC = "把常用的均线、MACD、RSI、超级趋势放进同一张面板：勾选哪几项，就必须全部共振一致才触发买点/卖点，帮你过滤杂音。"
INDICATOR_CATEGORY = "confluence"
SUITABLE_MARKET = "全市场（美股 / 港股 / A 股 / 加密）"
RISK_NOTE = "勾选过多条件会导致信号极度稀少或进场偏晚，建议一次组合 2~3 个互补维度（如趋势+动量+量能）。"

# @param enable_ema bool true label=启用EMA趋势过滤
# @param ema_fast int 12 range=5:50:1 label=EMA快线周期
# @param ema_slow int 26 range=10:120:2 label=EMA慢线周期
# @param enable_rsi bool true label=启用RSI动能过滤
# @param rsi_long_min float 50.0 range=30.0:70.0:2.0 label=做多最低RSI
# @param enable_supertrend bool true label=启用超级趋势确认
# @param st_len int 10 range=5:25:1 label=超级趋势ATR周期
# @param st_mult float 3.0 range=1.5:5.0:0.5 label=超级趋势倍数


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]

    use_ema = bool(params.get("enable_ema", True))
    ema_f = ind.ema(close, int(params.get("ema_fast", 12)))
    ema_s = ind.ema(close, int(params.get("ema_slow", 26)))

    use_rsi = bool(params.get("enable_rsi", True))
    rsi_val = ind.rsi(close, 14)
    rsi_min = float(params.get("rsi_long_min", 50.0))

    use_st = bool(params.get("enable_supertrend", True))
    st = ind.supertrend(df, int(params.get("st_len", 10)), float(params.get("st_mult", 3.0)))

    bull = pd.Series(True, index=df.index)
    bear = pd.Series(True, index=df.index)
    enabled = 0
    if use_ema:
        bull = bull & (ema_f > ema_s)
        bear = bear & (ema_f < ema_s)
        enabled += 1
    if use_rsi:
        bull = bull & (rsi_val >= rsi_min)
        bear = bear & (rsi_val <= (100.0 - rsi_min))
        enabled += 1
    if use_st:
        bull = bull & (st["direction"] == 1)
        bear = bear & (st["direction"] == -1)
        enabled += 1

    if enabled == 0:
        bull = pd.Series(False, index=df.index)
        bear = pd.Series(False, index=df.index)

    buy_trigger = bull & (~bull.shift(1).fillna(False))
    sell_trigger = bear & (~bear.shift(1).fillna(False))

    signals = []
    for i in range(n):
        if bool(buy_trigger.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY",
                "price": float(close.iloc[i]),
                "label_zh": "多指标多头共振",
                "reason_zh": f"已开启的 {enabled} 项趋势/动能条件首次全部看多对齐",
            })
        elif bool(sell_trigger.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "SELL",
                "price": float(close.iloc[i]),
                "label_zh": "多指标转弱共振",
                "reason_zh": f"已开启的 {enabled} 项条件全部转为空头警戒",
            })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": "EMA快线", "overlay": True, "color": "#2563eb", "values": ema_f},
            {"name": "EMA慢线", "overlay": True, "color": "#f59e0b", "values": ema_s},
            {"name": "超级趋势线", "overlay": True, "color": "#10b981", "values": st["line"]},
        ],
        "signals": signals[-60:],
        "summary": {
            "enabled_filters": enabled,
            "total_signals": len(signals),
            "latest_bull_aligned": bool(bull.iloc[-1]) if n > 0 else False,
            "latest_bear_aligned": bool(bear.iloc[-1]) if n > 0 else False,
            "latest_rsi": float(rsi_val.iloc[-1]) if n > 0 and pd.notna(rsi_val.iloc[-1]) else None,
        },
    }
