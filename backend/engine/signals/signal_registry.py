"""Unified Signal Registry: "Define Once, Consume Everywhere" (`v5.0`).

Core principle:
Each built-in trading signal declares its typed tunable parameters (`ParamSpec`),
its strictly causal evaluation function (`evaluate(df, params) -> pd.Series[bool]`),
and its dynamic plain-language Chinese rule renderer (`describe_plain_zh(params)`).

When an optimized parameter set or manual threshold adjustment is saved into
`engine_signal_configs`, ALL downstream consumers read the exact same live
thresholds immediately:
1. Live / Post-Close Universe Scanner (`scan_universe_signals`)
2. Historical Signal Win-Rate Backtester (`backtest_signal`)
3. Historical chart markers (`list_signal_markers`)
4. Signal-only alert subscriptions (`evaluate_subscription_now`)
5. Walk-Forward Signal Parameter Optimizer (`optimize_signal_params`)
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

import database
from engine import indicators_builtin as ind
from engine.contracts import ParamSpec
from engine.param_parser import merge_and_coerce_params
from models.engine_models import EngineSignalConfig


@dataclass(frozen=True)
class SignalSpec:
    signal_id: str
    name_zh: str
    direction: str  # BUY | EXIT_RISK
    category_zh: str
    summary_plain_zh: str
    invalidation_template_zh: str
    params: Tuple[ParamSpec, ...]
    evaluator: Callable[[pd.DataFrame, Dict[str, Any]], pd.Series]
    describer: Callable[[Dict[str, Any]], str]


# =============================================================================
# 6 Built-In Strictly Causal Trading Signals
# =============================================================================


def _eval_vol_squeeze(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    ma_trend = ind.sma(c, int(p["trend_ma"]))
    bb = ind.bollinger_bands(c, 20, 2.0)
    bw_thresh = bb["width"].rolling(60, min_periods=20).quantile(float(p["bw_quantile"]))
    vr = ind.volume_ratio(df, 5, 20)
    pct5 = c.pct_change(5)
    return (
        (c >= ma_trend)
        & (bb["width"] <= bw_thresh)
        & (vr <= float(p["vol_ratio_max"]))
        & (pct5.fillna(0.0) <= float(p["pct5d_max"]))
        & (pct5.fillna(0.0) >= -0.06)
    ).fillna(False)


def _eval_momentum_resonance(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    ma_fast = ind.sma(c, int(p["fast_ma"]))
    ma_slow = ind.sma(c, int(p["slow_ma"]))
    rsi_s = ind.rsi(c, 14)
    cmf_s = ind.cmf(df, 20)
    vr = ind.volume_ratio(df, 5, 20)
    pct5 = c.pct_change(5)
    return (
        (c > ma_fast)
        & (ma_fast > ma_slow)
        & (cmf_s >= float(p["cmf_min"]))
        & (vr >= float(p["vol_ratio_min"]))
        & (rsi_s >= float(p["rsi_min"]))
        & (rsi_s <= float(p["rsi_max"]))
        & (pct5.fillna(0.0) > 0.0)
    ).fillna(False)


def _eval_breakout_volume(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    dc = ind.donchian_channel(df, int(p["breakout_len"]))
    vr = ind.volume_ratio(df, 1, 20)
    adx_s = ind.adx(df, 14)["adx"]
    crossed = (c > dc["upper"]) & (c.shift(1) <= dc["upper"].shift(1))
    return (
        crossed
        & (vr >= float(p["vol_mult_min"]))
        & (adx_s.fillna(0.0) >= float(p["adx_min"]))
    ).fillna(False)


def _eval_pullback_ma_stabilize(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    o = pd.to_numeric(df["open"], errors="coerce").astype(float)
    l = pd.to_numeric(df["low"], errors="coerce").astype(float)
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    ma_sup = ind.sma(c, int(p["support_ma"]))
    ma_bg = ind.sma(c, int(p["trend_ma"]))
    rsi_s = ind.rsi(c, 14)
    tol = float(p["touch_tol_pct"]) / 100.0
    vr = ind.volume_ratio(df, 3, 20)
    return (
        (ma_sup > ma_bg)
        & (l <= ma_sup * (1.0 + tol))
        & (c >= ma_sup * (1.0 - tol * 0.5))
        & (c > o)
        & (rsi_s <= float(p["rsi_max"]))
        & (vr <= float(p["pullback_vol_max"]))
    ).fillna(False)


def _eval_rsi_oversold_rebound(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    o = pd.to_numeric(df["open"], errors="coerce").astype(float)
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    rsi_s = ind.rsi(c, int(p["rsi_len"]))
    ma_bg = ind.sma(c, int(p["trend_ma"]))
    return (
        (c >= ma_bg)
        & (rsi_s.shift(1) <= float(p["rsi_oversold"]))
        & (rsi_s > rsi_s.shift(1) + float(p["rebound_delta"]))
        & (c > o)
    ).fillna(False)


def _eval_high_divergence_warn(df: pd.DataFrame, p: Dict[str, Any]) -> pd.Series:
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    pct_n = c.pct_change(int(p["lookback_days"]))
    cmf_s = ind.cmf(df, 20)
    rsi_s = ind.rsi(c, 14)
    return (
        (pct_n >= float(p["min_rally_pct"]) / 100.0)
        & (cmf_s <= float(p["cmf_max"]))
        & (rsi_s >= float(p["rsi_high_min"]))
    ).fillna(False)


SIGNAL_CATALOG: Dict[str, SignalSpec] = {
    "vol_squeeze": SignalSpec(
        signal_id="vol_squeeze",
        name_zh="缩量波动率挤压蓄势",
        direction="BUY",
        category_zh="蓄势起爆",
        summary_plain_zh="股价在上升趋势中进入缩量窄幅横盘，把波动压缩到近 60 日低分位，适合提前放入突破观察单。",
        invalidation_template_zh="收盘有效跌破趋势均线或向下放量破位即失效",
        params=(
            ParamSpec("trend_ma", "int", 50, "趋势基准均线", "收盘必须站稳该均线之上", 20, 120, 10),
            ParamSpec("bw_quantile", "float", 0.30, "布林带宽低位分位", "处于近60日带宽前多少分位视为挤压", 0.15, 0.50, 0.05),
            ParamSpec("vol_ratio_max", "float", 0.85, "缩量上限（5日/20日均量）", "低于该值说明抛压枯竭、成交收缩", 0.60, 1.05, 0.05),
            ParamSpec("pct5d_max", "float", 0.08, "5日涨幅上限", "排除短期已经透支大涨的追高标的", 0.04, 0.15, 0.02),
        ),
        evaluator=_eval_vol_squeeze,
        describer=lambda p: (
            f"收盘站稳 {int(p['trend_ma'])} 日线，且布林带宽压至近 60 日最低 {int(round(float(p['bw_quantile']) * 100))}% 分位以内，"
            f"同时 5 日/20 日量比 ≤ {float(p['vol_ratio_max']):.2f}（明显缩量）且近 5 日涨幅 ≤ {float(p['pct5d_max']) * 100:.0f}%（未提前大涨）。"
        ),
    ),
    "momentum_resonance": SignalSpec(
        signal_id="momentum_resonance",
        name_zh="趋势量价资金共振",
        direction="BUY",
        category_zh="主升共振",
        summary_plain_zh="均线多头排列 + 资金流持续为正 + 温和放量且未进入极端超买区，捕捉健康的顺势上攻。",
        invalidation_template_zh="收盘跌破快线或资金流 CMF 连续转负即失效",
        params=(
            ParamSpec("fast_ma", "int", 20, "短期快线周期", "站稳该均线说明短线强势", 10, 30, 5),
            ParamSpec("slow_ma", "int", 50, "中期慢线周期", "快线须位于慢线之上", 30, 120, 10),
            ParamSpec("cmf_min", "float", 0.03, "资金流 CMF 下限", "大于 0 表示买盘推高收在 K 线上半区", 0.0, 0.15, 0.03),
            ParamSpec("vol_ratio_min", "float", 1.05, "5日/20日量比下限", "确保有增量资金参与", 0.85, 1.50, 0.10),
            ParamSpec("rsi_min", "float", 50.0, "RSI 下限", "多头动能确认线", 42.0, 60.0, 3.0),
            ParamSpec("rsi_max", "float", 74.0, "RSI 上限", "防止在极度拥挤区追高", 66.0, 82.0, 3.0),
        ),
        evaluator=_eval_momentum_resonance,
        describer=lambda p: (
            f"价格 > {int(p['fast_ma'])} 日线 > {int(p['slow_ma'])} 日线，20 日资金流 CMF ≥ {float(p['cmf_min']):.2f}，"
            f"5日/20日量比 ≥ {float(p['vol_ratio_min']):.2f}，RSI 位于 {float(p['rsi_min']):.0f}~{float(p['rsi_max']):.0f} 健康多头区间。"
        ),
    ),
    "breakout_20d_volume": SignalSpec(
        signal_id="breakout_20d_volume",
        name_zh="放量突破前高",
        direction="BUY",
        category_zh="右侧突破",
        summary_plain_zh="收盘首次突破过去 N 日箱体最高价，且当日放量、ADX 趋势强度达标，属于经典的右侧资金点火信号。",
        invalidation_template_zh="3 日内重新跌回突破箱体上沿下方即判定为假突破",
        params=(
            ParamSpec("breakout_len", "int", 20, "突破前高周期", "对比过去多少日最高价", 10, 60, 10),
            ParamSpec("vol_mult_min", "float", 1.30, "当日放量倍数", "当日成交量需达到20日均量的倍数", 1.0, 2.5, 0.2),
            ParamSpec("adx_min", "float", 18.0, "ADX 趋势门槛", "过滤无趋势震荡期的假突破", 12.0, 30.0, 3.0),
        ),
        evaluator=_eval_breakout_volume,
        describer=lambda p: (
            f"收盘首次突破过去 {int(p['breakout_len'])} 日最高价，当日量比 ≥ {float(p['vol_mult_min']):.1f}x，"
            f"且趋势强度 ADX ≥ {float(p['adx_min']):.0f}。"
        ),
    ),
    "pullback_ma20_stabilize": SignalSpec(
        signal_id="pullback_ma20_stabilize",
        name_zh="多头回踩均线止跌",
        direction="BUY",
        category_zh="低吸回踩",
        summary_plain_zh="不追高，专门在上升趋势中寻找缩量回踩支撑均线、盘中下探不破且当日收阳企稳的高性价比买点。",
        invalidation_template_zh="收盘有效跌破支撑均线下方 2% 以上即放弃",
        params=(
            ParamSpec("support_ma", "int", 20, "回踩支撑均线", "常用 20 日线或 30 日线", 10, 40, 5),
            ParamSpec("trend_ma", "int", 50, "中期背景均线", "支撑线必须位于背景均线上方", 40, 120, 10),
            ParamSpec("touch_tol_pct", "float", 1.8, "靠近均线容差(%)", "盘中最低价贴近均线的允许范围", 0.8, 3.5, 0.5),
            ParamSpec("rsi_max", "float", 58.0, "回调 RSI 上限", "确认短线筹码已完成降温", 48.0, 68.0, 4.0),
            ParamSpec("pullback_vol_max", "float", 1.10, "回调量比上限", "避免放量破位下跌", 0.80, 1.40, 0.10),
        ),
        evaluator=_eval_pullback_ma_stabilize,
        describer=lambda p: (
            f"{int(p['support_ma'])} 日线高于 {int(p['trend_ma'])} 日线（中期多头），盘中回探 {int(p['support_ma'])} 日线 ±{float(p['touch_tol_pct']):.1f}% 区间"
            f"后收阳站稳，RSI ≤ {float(p['rsi_max']):.0f} 且近 3 日量比 ≤ {float(p['pullback_vol_max']):.2f}。"
        ),
    ),
    "rsi_oversold_rebound": SignalSpec(
        signal_id="rsi_oversold_rebound",
        name_zh="牛股超卖企稳反弹",
        direction="BUY",
        category_zh="超跌修复",
        summary_plain_zh="大趋势仍处于长期均线之上的优质标的，经历急跌导致 RSI 超卖后首次出现拐头收阳信号。",
        invalidation_template_zh="跌破前一根超卖 K 线最低价或失守长期趋势均线立即止损",
        params=(
            ParamSpec("trend_ma", "int", 120, "牛熊分界均线", "只在长期上升通道内抄短线底", 60, 200, 20),
            ParamSpec("rsi_len", "int", 14, "RSI 计算周期", "常用 14 日或 6 日短周期", 6, 20, 2),
            ParamSpec("rsi_oversold", "float", 36.0, "超卖 RSI 门槛", "前一日 RSI 低于该值判定为短线超卖", 22.0, 44.0, 3.0),
            ParamSpec("rebound_delta", "float", 1.5, "拐头回升幅度", "今日 RSI 需较昨日至少回升点数", 0.5, 5.0, 0.5),
        ),
        evaluator=_eval_rsi_oversold_rebound,
        describer=lambda p: (
            f"收盘高于 {int(p['trend_ma'])} 日大趋势线，前一日 RSI({int(p['rsi_len'])}) ≤ {float(p['rsi_oversold']):.0f}，"
            f"今日收阳且 RSI 向上拐头至少 +{float(p['rebound_delta']):.1f} 点。"
        ),
    ),
    "high_divergence_warn": SignalSpec(
        signal_id="high_divergence_warn",
        name_zh="高位量价资金背离预警",
        direction="EXIT_RISK",
        category_zh="风险防守",
        summary_plain_zh="股价短期拉升明显，但资金流 CMF 已转弱、RSI 处于高位过热区，提醒持仓者收紧移动止盈或减仓保护利润。",
        invalidation_template_zh="若后续放量补量且资金流重新强势转正，则解除背离预警",
        params=(
            ParamSpec("lookback_days", "int", 10, "涨幅统计窗口(日)", "近期拉升观察天数", 5, 20, 5),
            ParamSpec("min_rally_pct", "float", 6.0, "近期最低涨幅(%)", "涨幅超过该值才触发高位背离检查", 3.0, 15.0, 2.0),
            ParamSpec("cmf_max", "float", -0.02, "资金流转弱上限", "CMF 跌破该值表示买盘承接力下降", -0.15, 0.02, 0.03),
            ParamSpec("rsi_high_min", "float", 65.0, "高位 RSI 门槛", "处于相对拥挤的超买区间", 55.0, 78.0, 3.0),
        ),
        evaluator=_eval_high_divergence_warn,
        describer=lambda p: (
            f"近 {int(p['lookback_days'])} 日涨幅 ≥ {float(p['min_rally_pct']):.0f}% 且 RSI ≥ {float(p['rsi_high_min']):.0f}，"
            f"但 20 日资金流 CMF ≤ {float(p['cmf_max']):.2f}（价涨力竭，注意防守减仓）。"
        ),
    ),
}


def get_signal_spec(signal_id: str) -> SignalSpec:
    spec = SIGNAL_CATALOG.get(str(signal_id or "").strip())
    if spec is None:
        raise ValueError(f"未知的信号类型：{signal_id}（可用：{', '.join(SIGNAL_CATALOG.keys())}）")
    return spec


def get_effective_signal_config(
    signal_id: str,
    *,
    request_overrides: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return effective parameters for `signal_id` (DB override > default, then optional request overrides)."""
    spec = get_signal_spec(signal_id)
    database.ensure_engine_tables()

    saved_params: Dict[str, Any] = {}
    config_source = "default"
    note_zh: Optional[str] = None
    oos_win_rate_pct: Optional[float] = None
    oos_profit_factor: Optional[float] = None
    updated_at: Optional[str] = None

    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalConfig).filter_by(signal_id=spec.signal_id).first()
        if row is not None:
            try:
                parsed = json.loads(row.params_json or "{}")
                if isinstance(parsed, dict) and parsed:
                    saved_params = parsed
                    config_source = str(row.source or "manual_override")
                    note_zh = row.note_zh
                    oos_win_rate_pct = row.oos_win_rate_pct
                    oos_profit_factor = row.oos_profit_factor
                    updated_at = row.updated_at.replace(tzinfo=timezone.utc).isoformat() if row.updated_at else None
            except Exception:
                pass
    finally:
        db.close()

    base_merged = merge_and_coerce_params(spec.params, saved_params)
    effective = merge_and_coerce_params(spec.params, {**base_merged, **dict(request_overrides or {})})
    if request_overrides:
        config_source = f"{config_source}+preview"

    return {
        "signal_id": spec.signal_id,
        "name_zh": spec.name_zh,
        "direction": spec.direction,
        "category_zh": spec.category_zh,
        "summary_plain_zh": spec.summary_plain_zh,
        "invalidation_template_zh": spec.invalidation_template_zh,
        "config_source": config_source,
        "params": effective,
        "default_params": {p.name: p.default for p in spec.params},
        "param_specs": [p.to_dict() for p in spec.params],
        "rule_plain_zh": spec.describer(effective),
        "note_zh": note_zh,
        "oos_win_rate_pct": oos_win_rate_pct,
        "oos_profit_factor": oos_profit_factor,
        "updated_at": updated_at,
    }


def save_effective_signal_config(
    signal_id: str,
    params: Mapping[str, Any],
    *,
    source: str = "manual_override",
    note_zh: Optional[str] = None,
    oos_win_rate_pct: Optional[float] = None,
    oos_profit_factor: Optional[float] = None,
) -> Dict[str, Any]:
    """Atomically persist new signal thresholds into `engine_signal_configs` ("Define Once, Consume Three Ways")."""
    spec = get_signal_spec(signal_id)
    coerced = merge_and_coerce_params(spec.params, params)
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalConfig).filter_by(signal_id=spec.signal_id).first()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if row is None:
            row = EngineSignalConfig(
                signal_id=spec.signal_id,
                params_json=json.dumps(coerced, ensure_ascii=False, sort_keys=True),
                source=source,
                note_zh=note_zh,
                oos_win_rate_pct=oos_win_rate_pct,
                oos_profit_factor=oos_profit_factor,
                updated_at=now,
            )
            db.add(row)
        else:
            row.params_json = json.dumps(coerced, ensure_ascii=False, sort_keys=True)
            row.source = source
            row.note_zh = note_zh
            if oos_win_rate_pct is not None:
                row.oos_win_rate_pct = oos_win_rate_pct
            if oos_profit_factor is not None:
                row.oos_profit_factor = oos_profit_factor
            row.updated_at = now
        db.commit()
    finally:
        db.close()
    return get_effective_signal_config(spec.signal_id)


def reset_signal_config(signal_id: str) -> Dict[str, Any]:
    """Clear persisted threshold override and restore code defaults."""
    spec = get_signal_spec(signal_id)
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        db.query(EngineSignalConfig).filter_by(signal_id=spec.signal_id).delete()
        db.commit()
    finally:
        db.close()
    return get_effective_signal_config(spec.signal_id)


def list_signal_catalog_with_effective_configs() -> List[Dict[str, Any]]:
    return [get_effective_signal_config(sid) for sid in SIGNAL_CATALOG.keys()]


def evaluate_signal_series(
    signal_id: str,
    df: pd.DataFrame,
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
) -> Tuple[pd.Series, Dict[str, Any]]:
    """Evaluate a built-in signal causally over `df`, returning `(bool_series, config_meta)`."""
    cfg = get_effective_signal_config(signal_id, request_overrides=param_overrides)
    spec = get_signal_spec(signal_id)
    if df is None or len(df) < 10:
        return pd.Series(False, index=df.index if df is not None else None, dtype=bool), cfg
    mask = spec.evaluator(df, cfg["params"])
    return mask.fillna(False).astype(bool), cfg


def list_signal_markers(
    signal_id: str,
    df: pd.DataFrame,
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
    limit: int = 80,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Project the canonical signal mask into causal historical chart markers."""
    mask, cfg = evaluate_signal_series(
        signal_id,
        df,
        param_overrides=param_overrides,
    )
    safe_limit = max(1, min(int(limit), 240))
    if df is None or df.empty or mask.empty:
        return [], cfg

    true_positions = np.flatnonzero(mask.fillna(False).to_numpy(dtype=bool))
    markers: List[Dict[str, Any]] = []
    for pos in true_positions[-safe_limit:]:
        row = df.iloc[int(pos)]
        close = float(row.get("close"))
        if not math.isfinite(close) or close <= 0:
            continue
        markers.append(
            {
                "signal_id": cfg["signal_id"],
                "signal_name_zh": cfg["name_zh"],
                "direction": cfg["direction"],
                "bar_index": int(pos),
                "bar_date": str(row.get("date") or ""),
                "price": round(close, 4),
                "rule_plain_zh": cfg["rule_plain_zh"],
                "invalidation_hint_zh": cfg["invalidation_template_zh"],
                "config_source": cfg["config_source"],
            }
        )
    return markers, cfg
