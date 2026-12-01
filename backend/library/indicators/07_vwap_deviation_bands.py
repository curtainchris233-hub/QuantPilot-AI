"""滚动 VWAP 机构成本与偏离通道 (Rolling VWAP Deviation Bands)
以成交量加权均价（VWAP）为中轴，辅以 ±2 倍标准差通道，识别价格收回机构成本线及极端偏离回归。
"""

INDICATOR_NAME = "VWAP 机构成本与偏离带"
INDICATOR_DESC = "标出市场真实的成交量加权平均成本线：站稳线之上说明多数买盘盈利、筹码锁仓稳定；远离上轨过远则警惕短线获利盘回吐。"
INDICATOR_CATEGORY = "volume_price"
SUITABLE_MARKET = "高流动性美股龙头 · 港股大盘股 · 加密主流币"
RISK_NOTE = "日内跳空大涨时成本线需要数日才能跟上，不要把超买通道当成机械做空点。"

# @param vwap_len int 20 range=10:60:5 label=VWAP窗口周期
# @param band_mult float 2.0 range=1.0:3.0:0.25 label=偏离通道倍数


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]
    length = int(params.get("vwap_len", 20))
    mult = float(params.get("band_mult", 2.0))

    vw = ind.rolling_vwap(df, length)
    dev = (close - vw).rolling(length, min_periods=length).std(ddof=0)
    upper = vw + mult * dev
    lower = vw - mult * dev

    reclaim = ind.cross_up(close, vw)
    lose = ind.cross_down(close, vw)

    signals = []
    for i in range(n):
        if bool(reclaim.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY",
                "price": float(close.iloc[i]),
                "label_zh": "收回 VWAP 成本线",
                "reason_zh": f"价格重新站上 {length} 日机构均价线 {float(vw.iloc[i]):.2f}",
            })
        elif bool(lose.iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "SELL",
                "price": float(close.iloc[i]),
                "label_zh": "失守 VWAP 成本线",
                "reason_zh": f"收盘跌破 {length} 日机构均价线 {float(vw.iloc[i]):.2f}",
            })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": "VWAP上轨", "overlay": True, "color": "#f59e0b", "values": upper},
            {"name": f"VWAP({length})", "overlay": True, "color": "#2563eb", "values": vw},
            {"name": "VWAP下轨", "overlay": True, "color": "#10b981", "values": lower},
        ],
        "signals": signals[-60:],
        "summary": {
            "latest_vwap": float(vw.iloc[-1]) if n > 0 and pd.notna(vw.iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
