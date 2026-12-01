"""唐奇安高低点突破与支撑阻力带 (Donchian S/R Breakout)
清晰标出过去 N 日最高阻力位与最低支撑位，价格放量站上箱体顶时给出突破买点。
"""

INDICATOR_NAME = "唐奇安箱体突破与支撑阻力"
INDICATOR_DESC = "自动画出近 20 日箱体压力顶和支撑底：向上放量突破前高代表新趋势展开，跌破箱体底提示风控。"
INDICATOR_CATEGORY = "breakout"
SUITABLE_MARKET = "全市场成长股 · 主题 ETF · 加密现货"
RISK_NOTE = "无量假突破容易回落箱体内，因此内置了成交量确认倍数。"

# @param length int 20 range=10:60:5 label=箱体统计周期
# @param vol_mult float 1.2 range=0.8:2.5:0.1 label=放量突破倍数


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]
    length = int(params.get("length", 20))
    vol_mult = float(params.get("vol_mult", 1.2))
    dc = ind.donchian_channel(df, length)
    vr = ind.volume_ratio(df, 1, 20)

    brk_up = ind.cross_up(close, dc["upper"]) & (vr >= vol_mult)
    brk_dn = ind.cross_down(close, dc["lower"])

    signals = []
    for i in range(n):
        if bool(brk_up.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY",
                "price": float(close.iloc[i]),
                "label_zh": f"放量突破{length}日新高",
                "reason_zh": f"收盘突破箱体上沿 {float(dc['upper'].iloc[i]):.2f}，量比 {float(vr.iloc[i]):.2f}x",
            })
        elif bool(brk_dn.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "EXIT_RISK",
                "price": float(close.iloc[i]),
                "label_zh": f"跌破{length}日支撑底",
                "reason_zh": f"收盘失守箱体下沿 {float(dc['lower'].iloc[i]):.2f}，建议核查止损",
            })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": f"{length}日压力顶", "overlay": True, "color": "#ef4444", "values": dc["upper"]},
            {"name": f"{length}日中轴", "overlay": True, "color": "#94a3b8", "values": dc["mid"]},
            {"name": f"{length}日支撑底", "overlay": True, "color": "#10b981", "values": dc["lower"]},
        ],
        "signals": signals[-60:],
        "summary": {
            "resistance": float(dc["upper"].iloc[-1]) if n > 0 and pd.notna(dc["upper"].iloc[-1]) else None,
            "support": float(dc["lower"].iloc[-1]) if n > 0 and pd.notna(dc["lower"].iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
