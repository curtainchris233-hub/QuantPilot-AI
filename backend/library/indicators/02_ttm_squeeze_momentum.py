"""TTM 波动率挤压与动能爆发指标 (TTM Squeeze Momentum)
检测价格是否进入布林带钻入肯特纳通道的「压缩蓄势期」，并在挤压释放且动能翻正时给出突破信号。
"""

INDICATOR_NAME = "TTM 波动率挤压爆发"
INDICATOR_DESC = "专门抓横盘变盘前夕：红点代表行情缩量蓄势（挤压中），一旦解除挤压且动能柱向上放大，代表方向选择启动。"
INDICATOR_CATEGORY = "volatility"
SUITABLE_MARKET = "美股成长股 · 主题 ETF · 主流加密现货"
RISK_NOTE = "挤压释放也可能向下破位，请结合动能柱正负方向判断。"

# @param bb_len int 20 range=10:50:2 label=布林周期
# @param bb_mult float 2.0 range=1.2:3.0:0.2 label=布林倍数
# @param kc_mult float 1.5 range=1.0:2.5:0.1 label=肯特纳ATR倍数


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    dates = df["date"].astype(str).tolist() if "date" in df.columns else [str(i) for i in range(n)]
    bb_len = int(params.get("bb_len", 20))
    sq = ind.ttm_squeeze(
        df,
        bb_len=bb_len,
        bb_mult=float(params.get("bb_mult", 2.0)),
        kc_len=bb_len,
        kc_mult=float(params.get("kc_mult", 1.5)),
    )
    mom = sq["momentum"]
    rel = sq["squeeze_release"]

    signals = []
    for i in range(n):
        if bool(rel.iloc[i]) and pd.notna(mom.iloc[i]):
            m_val = float(mom.iloc[i])
            if m_val > 0:
                signals.append({
                    "bar_index": i,
                    "bar_label": dates[i],
                    "signal_type": "BUY",
                    "price": float(close.iloc[i]),
                    "label_zh": "挤压向上爆发",
                    "reason_zh": "波动率压缩解除且动能柱为正，多头突破释放",
                })
            elif m_val < 0:
                signals.append({
                    "bar_index": i,
                    "bar_label": dates[i],
                    "signal_type": "EXIT_RISK",
                    "price": float(close.iloc[i]),
                    "label_zh": "挤压向下破位",
                    "reason_zh": "波动率压缩解除但动能柱为负，警惕向下加速风险",
                })

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": "挤压动能柱", "overlay": False, "color": "#0ea5e9", "values": mom},
            {"name": "布林带宽", "overlay": False, "color": "#8b5cf6", "values": sq["bb_width"]},
        ],
        "signals": signals[-60:],
        "summary": {
            "is_squeezing_now": bool(sq["squeeze_on"].iloc[-1]) if n > 0 else False,
            "latest_momentum": float(mom.iloc[-1]) if n > 0 and pd.notna(mom.iloc[-1]) else None,
            "total_signals": len(signals),
        },
    }
