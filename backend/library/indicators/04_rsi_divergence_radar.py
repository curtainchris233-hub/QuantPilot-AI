"""RSI 顶底背离侦测雷达 (RSI Divergence Radar)
严格无前视检测：当价格创近 N 日新低但 RSI 明显抬升（底背离）提示左侧企稳观察；价格创新高但 RSI 走弱（顶背离）提示高位减仓预警。
"""

INDICATOR_NAME = "RSI 顶底背离侦测雷达"
INDICATOR_DESC = "专门提醒「价创新高但力竭」的高位逃顶信号，以及「价创新低但跌不动」的底背离企稳信号。"
INDICATOR_CATEGORY = "reversal"
SUITABLE_MARKET = "美股个股 · A 股波段 · 港股科技"
RISK_NOTE = "强势单边行情会出现连续钝化背离，左侧信号请等右侧阳线或均线确认再重仓。"

# @param rsi_len int 14 range=6:28:2 label=RSI周期
# @param lookback int 15 range=8:40:2 label=背离对比窗口 desc=与过去多少根K线极值对比
# @param oversold float 38.0 range=20.0:45.0:2.0 label=底背离RSI上限
# @param overbought float 65.0 range=55.0:85.0:2.0 label=顶背离RSI下限


def compute(df, params, ind):
    close = df["close"]
    low = df["low"]
    high = df["high"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]

    rsi_len = int(params.get("rsi_len", 14))
    lb = int(params.get("lookback", 15))
    os_lim = float(params.get("oversold", 38.0))
    ob_lim = float(params.get("overbought", 65.0))

    rsi_s = ind.rsi(close, rsi_len)
    signals = []
    for i in range(lb + rsi_len, n):
        win_low = low.iloc[i - lb : i]
        win_high = high.iloc[i - lb : i]
        win_rsi = rsi_s.iloc[i - lb : i]
        r_now = float(rsi_s.iloc[i])
        if not pd.notna(r_now):
            continue
        prev_min_idx = int(win_low.idxmin())
        prev_max_idx = int(win_high.idxmax())
        prev_low_p = float(low.iloc[prev_min_idx])
        prev_low_r = float(rsi_s.iloc[prev_min_idx]) if pd.notna(rsi_s.iloc[prev_min_idx]) else r_now
        prev_high_p = float(high.iloc[prev_max_idx])
        prev_high_r = float(rsi_s.iloc[prev_max_idx]) if pd.notna(rsi_s.iloc[prev_max_idx]) else r_now

        # Causal bullish divergence: price makes new low, RSI stays meaningfully higher, and closes green
        if float(low.iloc[i]) <= prev_low_p and r_now > prev_low_r + 3.0 and prev_low_r <= os_lim and float(close.iloc[i]) > float(df["open"].iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "BUY",
                "price": float(close.iloc[i]),
                "label_zh": "RSI 底背离企稳",
                "reason_zh": f"价格刷新 {lb} 日低点但 RSI 从 {prev_low_r:.1f} 抬升至 {r_now:.1f} 且收阳",
            })
        elif float(high.iloc[i]) >= prev_high_p and r_now < prev_high_r - 3.0 and prev_high_r >= ob_lim and float(close.iloc[i]) < float(df["open"].iloc[i]):
            signals.append({
                "bar_index": i,
                "bar_label": dates[i],
                "signal_type": "EXIT_RISK",
                "price": float(close.iloc[i]),
                "label_zh": "RSI 高位顶背离预警",
                "reason_zh": f"价格刷新 {lb} 日高点但 RSI 从 {prev_high_r:.1f} 回落至 {r_now:.1f}，警惕动能衰减",
            })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": f"RSI({rsi_len})", "overlay": False, "color": "#6366f1", "values": rsi_s},
        ],
        "signals": signals[-60:],
        "summary": {
            "latest_rsi": float(rsi_s.iloc[-1]) if n > 0 and pd.notna(rsi_s.iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
