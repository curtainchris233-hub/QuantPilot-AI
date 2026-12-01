"""ATR 止损止盈与动态风控标尺 (ATR Risk & Position Planner)
根据标的真实波幅 ATR 自动计算建议止损线（Entry - N×ATR）与第一/第二止盈目标位（2R / 3R），防止凭感觉乱设止损。
"""

INDICATOR_NAME = "ATR 动态止损止盈标尺"
INDICATOR_DESC = "不用拍脑袋设止损！按股票平时每天的真实波动幅度（ATR），自动算出合理的防扫损底线和 2:1 / 3:1 盈亏比目标价。"
INDICATOR_CATEGORY = "risk"
SUITABLE_MARKET = "全市场所有标的通用风控标尺"
RISK_NOTE = "财报夜或重大政策消息面可能引发超过 2 倍 ATR 的隔夜跳空，需提前控制仓位。"

# @param atr_len int 14 range=5:30:1 label=ATR计算周期
# @param sl_mult float 2.0 range=1.0:4.0:0.25 label=止损ATR倍数
# @param tp_rr float 2.5 range=1.5:5.0:0.5 label=目标盈亏比(R)


def compute(df, params, ind):
    close = df["close"]
    n = len(df)
    atr_len = int(params.get("atr_len", 14))
    sl_mult = float(params.get("sl_mult", 2.0))
    tp_rr = float(params.get("tp_rr", 2.5))

    atr_s = ind.atr(df, atr_len)
    sl_line = close - sl_mult * atr_s
    tp_line = close + sl_mult * tp_rr * atr_s

    last_c = float(close.iloc[-1]) if n > 0 else None
    last_atr = float(atr_s.iloc[-1]) if n > 0 and pd.notna(atr_s.iloc[-1]) else None
    last_sl = float(sl_line.iloc[-1]) if n > 0 and pd.notna(sl_line.iloc[-1]) else None
    last_tp = float(tp_line.iloc[-1]) if n > 0 and pd.notna(tp_line.iloc[-1]) else None
    risk_pct = ((last_c - last_sl) / last_c * 100.0) if (last_c and last_sl and last_c > 0) else None

    return {
        "name_zh": INDICATOR_NAME,
        "description_zh": INDICATOR_DESC,
        "plots": [
            {"name": f"止损参考轨 (-{sl_mult}ATR)", "overlay": True, "color": "#ef4444", "values": sl_line},
            {"name": f"目标止盈轨 ({tp_rr}R)", "overlay": True, "color": "#10b981", "values": tp_line},
        ],
        "signals": [],
        "summary": {
            "latest_close": last_c,
            "latest_atr": last_atr,
            "suggested_stop_loss": last_sl,
            "suggested_take_profit": last_tp,
            "stop_distance_pct": round(risk_pct, 2) if risk_pct is not None else None,
            "reward_risk_ratio": tp_rr,
        },
    }
