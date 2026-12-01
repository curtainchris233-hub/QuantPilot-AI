"""MACD 动能柱翻转与零轴共振指标 (MACD Momentum & Zero-Cross)
捕捉 MACD 零轴上方二次金叉（强势续涨）与零轴下方死叉加速风险，直观标记主升段起爆点。
"""

INDICATOR_NAME = "MACD 零轴共振与动能柱"
INDICATOR_DESC = "区分「强趋势里的零轴上金叉」和「弱势反弹金叉」，让 MACD 真正好用起来。"
INDICATOR_CATEGORY = "momentum"
SUITABLE_MARKET = "全市场日线 / 1小时级别"
RISK_NOTE = "窄幅横盘区 MACD 会在零轴附近反复黏合，请结合 ADX 过滤。"

# @param fast_len int 12 range=6:20:1 label=快线周期
# @param slow_len int 26 range=16:40:2 label=慢线周期
# @param signal_len int 9 range=5:15:1 label=信号线周期


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]
    m = ind.macd(close, int(params.get("fast_len", 12)), int(params.get("slow_len", 26)), int(params.get("signal_len", 9)))
    up = ind.cross_up(m["macd"], m["signal"])
    dn = ind.cross_down(m["macd"], m["signal"])

    signals = []
    for i in range(n):
        if bool(up.iloc[i]):
            above = float(m["macd"].iloc[i]) >= 0
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY" if above else "WATCH",
                "price": float(close.iloc[i]),
                "label_zh": "MACD 零轴上强势金叉" if above else "MACD 零轴下反弹金叉",
                "reason_zh": "中期处于多头区间的顺势二次加速" if above else "弱势区间超跌反弹观察，等待站上零轴确认",
            })
        elif bool(dn.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "SELL",
                "price": float(close.iloc[i]),
                "label_zh": "MACD 死叉转弱",
                "reason_zh": "多头动能衰减，注意保护已有盈利",
            })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": "DIF", "overlay": False, "color": "#2563eb", "values": m["macd"]},
            {"name": "DEA", "overlay": False, "color": "#f59e0b", "values": m["signal"]},
            {"name": "MACD柱", "overlay": False, "color": "#10b981", "values": m["hist"]},
        ],
        "signals": signals[-60:],
        "summary": {
            "latest_hist": float(m["hist"].iloc[-1]) if n > 0 and pd.notna(m["hist"].iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
