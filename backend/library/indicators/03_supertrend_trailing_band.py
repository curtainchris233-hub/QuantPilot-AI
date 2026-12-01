"""超级趋势与动态移动止损轨 (SuperTrend Trailing Band)
直接在 K 线主图绘制 ATR 自适应趋势止损线，并标出每一次由空翻多（买入）与由多翻空（止损离场）精确位置。
"""

INDICATOR_NAME = "超级趋势移动止损轨"
INDICATOR_DESC = "一眼看清趋势方向与当前止损底线：价格在线上方保持持股，收盘跌破线立即提示趋势转弱。"
INDICATOR_CATEGORY = "trend"
SUITABLE_MARKET = "全市场日线 / 1小时 / 4小时级别"
RISK_NOTE = "建议结合更大周期均线过滤逆势翻转信号。"

# @param atr_len int 10 range=5:30:1 label=ATR周期
# @param atr_mult float 3.0 range=1.5:5.5:0.5 label=止损轨倍数


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]
    st = ind.supertrend(df, int(params.get("atr_len", 10)), float(params.get("atr_mult", 3.0)))

    signals = []
    for i in range(n):
        if bool(st["flip_bull"].iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY",
                "price": float(close.iloc[i]),
                "label_zh": "超级趋势翻多",
                "reason_zh": f"收盘突破下降轨道，止损保护位上移至 {float(st['line'].iloc[i]):.2f}",
            })
        elif bool(st["flip_bear"].iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "SELL",
                "price": float(close.iloc[i]),
                "label_zh": "超级趋势翻空",
                "reason_zh": f"收盘跌破移动止损轨（{float(st['line'].iloc[i]):.2f}），多头趋势结束",
            })

    cur_dir = int(st["direction"].iloc[-1]) if n > 0 else 0
    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": "超级趋势止损轨", "overlay": True, "color": "#10b981", "values": st["line"]},
        ],
        "signals": signals[-60:],
        "summary": {
            "trend_direction": "多头" if cur_dir == 1 else ("空头" if cur_dir == -1 else "待确认"),
            "trailing_stop_level": float(st["line"].iloc[-1]) if n > 0 and pd.notna(st["line"].iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
