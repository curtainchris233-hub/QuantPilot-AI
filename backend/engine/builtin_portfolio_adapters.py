"""Native Zero-Lookahead Portfolio Strategy Adapters (`kind="builtin_portfolio"`).

Bridges stateful, event-driven, and cross-asset strategies directly into both
`engine.portfolio_backtester` and `engine.deployments.deployment_runner` without
subprocess sandbox overhead, while guaranteeing 100% prefix-truncation causality
(evaluating on bars `<= dk` always yields identical weights & reasons).

Registered Adapters:
1. `etf_dual_momentum_rotation`: US Equity/Sector ETF Dual Momentum with automatic
   defensive rotation into `GLD` / `TLT` / `SGOV` / `SHY` when absolute momentum fades.
2. `pead_catalyst_drift`: Strictly Point-in-Time Post-Earnings / Catalyst overnight gap
   + volume surge drift with fixed holding horizon & support breakdown exit.
3. `chanlun_multitimeframe_resonance`: Fast causal Chanlun structural buy points
   (`analyze_chanlun_fast_for_backtest`) confirmed by higher-timeframe trend resonance.
4. `crypto_liquidity_orderflow`: 0x Spot Crypto CLV/volume absorption flow Z-score +
   Amihud illiquidity guard across liquid spot majors.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from engine.param_parser import compute_code_hash

DEFENSIVE_ETF_SYMBOLS = frozenset({"SGOV", "SHY", "BIL", "TLT", "GLD", "SLV", "511010.SH", "511880.SH"})
ULTRA_SHORT_DEFENSIVE = ("SGOV", "SHY", "BIL")

BUILTIN_ADAPTER_IDS = frozenset(
    {
        "etf_dual_momentum_rotation",
        "pead_catalyst_drift",
        "chanlun_multitimeframe_resonance",
        "crypto_liquidity_orderflow",
    }
)


@dataclass(frozen=True)
class CompiledBuiltinPortfolio:
    adapter_id: str
    name_zh: str
    summary_plain_zh: str
    universe_ref: str
    benchmark_symbol: str
    top_n: int
    rebalance: str
    weight_scheme: str
    params: Dict[str, Any]
    risk_overlay: Optional[Dict[str, Any]]
    code_hash: str


def compile_builtin_portfolio_spec(
    spec: Mapping[str, Any] | str,
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
) -> CompiledBuiltinPortfolio:
    """Parse and validate a `builtin_portfolio` JSON/dict spec."""
    if isinstance(spec, str):
        try:
            data = json.loads(spec)
        except json.JSONDecodeError as exc:
            raise ValueError(f"内置组合策略配置不是有效 JSON：{exc.msg}") from exc
    elif isinstance(spec, Mapping):
        data = dict(spec)
    else:
        raise ValueError("内置组合策略配置必须是字典或 JSON 字符串。")

    adapter_id = str(data.get("adapter_id") or data.get("strategy_id") or "").strip().lower()
    if adapter_id not in BUILTIN_ADAPTER_IDS:
        raise ValueError(
            f"不支持的原生组合策略适配器：{adapter_id}（可选：{', '.join(sorted(BUILTIN_ADAPTER_IDS))}）"
        )

    merged_params: Dict[str, Any] = dict(data.get("params") or {})
    if param_overrides:
        for k, v in param_overrides.items():
            if k not in ("top_n", "rebalance", "weight_scheme", "risk_overlay") and v is not None:
                merged_params[k] = v

    top_n = max(1, min(int((param_overrides or {}).get("top_n") or data.get("top_n") or 4), 25))
    rebalance = str((param_overrides or {}).get("rebalance") or data.get("rebalance") or "daily").strip().lower()
    if rebalance not in ("daily", "weekly", "monthly"):
        rebalance = "daily"
    weight_scheme = str(
        (param_overrides or {}).get("weight_scheme") or data.get("weight_scheme") or "inverse_vol"
    ).strip().lower()
    if weight_scheme not in ("equal", "inverse_vol", "score_weighted"):
        weight_scheme = "inverse_vol"

    risk_overlay: Optional[Dict[str, Any]] = None
    if isinstance((param_overrides or {}).get("risk_overlay"), Mapping):
        risk_overlay = dict((param_overrides or {})["risk_overlay"])
    elif isinstance(data.get("risk_overlay"), Mapping):
        risk_overlay = dict(data["risk_overlay"])

    canonical = json.dumps(
        {
            "adapter_id": adapter_id,
            "top_n": top_n,
            "rebalance": rebalance,
            "weight_scheme": weight_scheme,
            "params": merged_params,
            "risk_overlay": risk_overlay or {},
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return CompiledBuiltinPortfolio(
        adapter_id=adapter_id,
        name_zh=str(data.get("name_zh") or adapter_id).strip(),
        summary_plain_zh=str(data.get("summary_plain_zh") or "").strip(),
        universe_ref=str(data.get("universe") or data.get("universe_ref") or "pool:US").strip(),
        benchmark_symbol=str(data.get("benchmark_symbol") or "QQQ").strip().upper(),
        top_n=top_n,
        rebalance=rebalance,
        weight_scheme=weight_scheme,
        params=merged_params,
        risk_overlay=risk_overlay,
        code_hash=compute_code_hash(canonical),
    )


def _inverse_vol_weights(
    ranked_syms: Sequence[Tuple[str, float]],
    feature_panels: Mapping[str, pd.DataFrame],
    dk: str,
    *,
    weight_scheme: str = "inverse_vol",
    max_single_weight: float = 0.35,
) -> Dict[str, float]:
    """Compute normalized weights (sum <= 1.0, capped per symbol) strictly using `<= dk` vol."""
    if not ranked_syms:
        return {}
    n = len(ranked_syms)
    raw: Dict[str, float] = {}
    if weight_scheme == "inverse_vol":
        inv_map: Dict[str, float] = {}
        valid_vals: List[float] = []
        for sym, _ in ranked_syms:
            panel = feature_panels.get(sym)
            v = None
            if panel is not None and dk in panel.index and "volatility_20d" in panel.columns:
                vv = panel.loc[dk, "volatility_20d"]
                if pd.notna(vv) and math.isfinite(float(vv)) and float(vv) > 1e-4:
                    v = float(vv)
            if v is not None:
                inv_map[sym] = 1.0 / v
                valid_vals.append(1.0 / v)
        if valid_vals:
            med = float(np.median(valid_vals))
            for sym, _ in ranked_syms:
                inv_map.setdefault(sym, med)
            tot = sum(inv_map.values())
            raw = {s: (w / tot) for s, w in inv_map.items()} if tot > 0 else {s: 1.0 / n for s, _ in ranked_syms}
        else:
            raw = {s: 1.0 / n for s, _ in ranked_syms}
    elif weight_scheme == "score_weighted":
        min_sc = min(sc for _, sc in ranked_syms)
        shifted = {s: (sc - min_sc + 0.25) for s, sc in ranked_syms}
        tot = sum(shifted.values())
        raw = {s: (w / tot) for s, w in shifted.items()} if tot > 0 else {s: 1.0 / n for s, _ in ranked_syms}
    else:
        raw = {s: 1.0 / n for s, _ in ranked_syms}

    # Iterative cap without creating leverage > 1.0
    cap = max(0.05, min(1.0, float(max_single_weight)))
    weights = {s: max(0.0, float(w)) for s, w in raw.items() if w > 0}
    if not weights:
        return {}
    if cap * len(weights) < 1.0 - 1e-9:
        return {s: min(cap, w) for s, w in weights.items()}
    for _ in range(8):
        excess = 0.0
        uncapped: List[str] = []
        for s, w in list(weights.items()):
            if w > cap:
                excess += w - cap
                weights[s] = cap
            elif w < cap - 1e-9:
                uncapped.append(s)
        if excess <= 1e-9 or not uncapped:
            break
        u_tot = sum(weights[s] for s in uncapped)
        if u_tot <= 1e-9:
            add = excess / len(uncapped)
            for s in uncapped:
                weights[s] = min(cap, weights[s] + add)
        else:
            for s in uncapped:
                weights[s] = min(cap, weights[s] + excess * (weights[s] / u_tot))
    return weights


def _bounded_zscore_causal(s: pd.Series, window: int) -> pd.Series:
    min_p = max(5, window // 3)
    mu = s.rolling(window, min_periods=min_p).mean()
    sd = s.rolling(window, min_periods=min_p).std(ddof=0).replace(0.0, np.nan)
    return ((s - mu) / sd).clip(-4.0, 4.0)


def _precompute_pead_state_by_symbol(
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
    params: Mapping[str, Any],
) -> Dict[str, pd.DataFrame]:
    """Strictly causal forward state table per symbol for PIT PEAD Catalyst Drift."""
    gap_pct = max(0.005, float(params.get("gap_pct", 0.015)))
    vol_mult = max(1.0, float(params.get("vol_mult", 1.35)))
    hold_bars = max(3, min(int(params.get("hold_bars", 10)), 30))

    out: Dict[str, pd.DataFrame] = {}
    for sym, df in ohlcv_by_symbol.items():
        if df is None or len(df) < 25:
            continue
        open_p = df["open"].astype(float)
        high_p = df["high"].astype(float)
        low_p = df["low"].astype(float)
        close_p = df["close"].astype(float)
        vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)

        prev_close = close_p.shift(1)
        gap_ret = open_p / prev_close.replace(0.0, np.nan) - 1.0
        bar_ret = close_p / prev_close.replace(0.0, np.nan) - 1.0
        rng = (high_p - low_p).replace(0.0, np.nan)
        close_loc = ((close_p - low_p) / rng).fillna(0.5)
        vol_ma = vol.rolling(20, min_periods=10).mean().shift(1)
        ma20 = close_p.rolling(20, min_periods=12).mean()

        vol_surge = (vol_ma > 0.0) & (vol >= vol_ma * vol_mult)
        pos_shock = (
            ((gap_ret >= gap_pct) | (bar_ret >= gap_pct * 1.6))
            & vol_surge
            & (close_loc >= 0.58)
            & (close_p > ma20)
        ).fillna(False)
        neg_shock = (((gap_ret <= -gap_pct) & vol_surge) | (close_p < ma20 * 0.965)).fillna(False)
        shock_score = (gap_ret.fillna(0.0).clip(-0.2, 0.3) * 0.6 + bar_ret.fillna(0.0).clip(-0.2, 0.3) * 0.4).to_numpy()

        n = len(df)
        active = np.zeros(n, dtype=bool)
        score_arr = np.zeros(n, dtype=float)
        bars_held = 0
        cur_score = 0.0
        pos_vals = pos_shock.to_numpy(dtype=bool)
        neg_vals = neg_shock.to_numpy(dtype=bool)
        for i in range(20, n):
            if neg_vals[i]:
                bars_held = 0
                cur_score = 0.0
            elif pos_vals[i]:
                bars_held = 1
                cur_score = float(shock_score[i])
            elif bars_held > 0:
                bars_held += 1
                if bars_held > hold_bars:
                    bars_held = 0
                    cur_score = 0.0
            active[i] = bars_held > 0
            score_arr[i] = cur_score if bars_held > 0 else 0.0

        out[sym] = pd.DataFrame(
            {"active": active, "score": score_arr},
            index=df.index,
        )
    return out


def _precompute_chanlun_resonance_by_symbol(
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
    feature_panels: Mapping[str, pd.DataFrame],
    params: Mapping[str, Any],
) -> Dict[str, pd.DataFrame]:
    """Strictly causal forward state table per symbol for Multi-Timeframe Chanlun Resonance."""
    min_bi_bars = max(4, int(params.get("min_bi_bars", 5)))
    min_adx = float(params.get("min_adx", 15.0))
    hold_max = max(5, min(int(params.get("max_hold_bars", 25)), 60))

    out: Dict[str, pd.DataFrame] = {}
    for sym, df in ohlcv_by_symbol.items():
        if df is None or len(df) < 40:
            continue
        panel = feature_panels.get(sym)
        if panel is None or panel.empty:
            continue

        n = len(df)
        close_s = df["close"].astype(float)
        high_s = df["high"].astype(float)
        low_s = df["low"].astype(float)
        sma20 = panel["sma_20"].reindex(df.index) if "sma_20" in panel.columns else close_s.rolling(20).mean()
        sma50 = panel["sma_50"].reindex(df.index) if "sma_50" in panel.columns else close_s.rolling(50).mean()
        adx = panel["adx_14"].reindex(df.index) if "adx_14" in panel.columns else pd.Series(20.0, index=df.index)
        ret20 = panel["ret_20d"].reindex(df.index) if "ret_20d" in panel.columns else close_s.pct_change(20)
        macd_h = panel["macd_hist"].reindex(df.index) if "macd_hist" in panel.columns else pd.Series(0.0, index=df.index)

        # Strictly causal Chanlun bottom/top fractal & Zhongshu breakout detector:
        # Bottom fractal confirmed on bar i (using ONLY bars i-2, i-1, i) when bar i-1 is local low
        # and bar i closes strong above bar i-1 high, with MACD histogram turning up (divergence / 2B/3B proxy)
        # PLUS higher-timeframe resonance (close > sma_50 and sma_20 >= sma_50 * 0.985).
        low_arr = low_s.to_numpy(dtype=float)
        high_arr = high_s.to_numpy(dtype=float)
        close_arr = close_s.to_numpy(dtype=float)
        sma20_arr = sma20.to_numpy(dtype=float)
        sma50_arr = sma50.to_numpy(dtype=float)
        adx_arr = adx.fillna(0.0).to_numpy(dtype=float)
        ret20_arr = ret20.fillna(0.0).to_numpy(dtype=float)
        macdh_arr = macd_h.fillna(0.0).to_numpy(dtype=float)

        active = np.zeros(n, dtype=bool)
        score_arr = np.zeros(n, dtype=float)
        in_pos = False
        held = 0
        last_bottom_low = 0.0
        prev_bottom_low = 0.0
        last_swing_idx = -999

        for i in range(30, n):
            c = close_arr[i]
            s20 = sma20_arr[i]
            s50 = sma50_arr[i]
            if not (math.isfinite(c) and math.isfinite(s20) and math.isfinite(s50)):
                in_pos = False
                held = 0
                continue

            # Causal bottom fractal confirmed at i (center at i-1): strictly uses i-2, i-1, i
            is_bot_fractal = (
                low_arr[i - 1] < low_arr[i - 2]
                and low_arr[i - 1] < low_arr[i]
                and c > high_arr[i - 1]
                and (i - last_swing_idx) >= min_bi_bars
            )
            if is_bot_fractal:
                prev_bottom_low = last_bottom_low
                last_bottom_low = low_arr[i - 1]
                last_swing_idx = i

            # Causal top fractal breakdown confirmed at i
            is_top_break = (
                high_arr[i - 1] > high_arr[i - 2]
                and high_arr[i - 1] > high_arr[i]
                and c < low_arr[i - 1]
            )

            htf_bull = c > s50 and s20 >= s50 * 0.985 and adx_arr[i] >= min_adx
            higher_low = prev_bottom_low > 0 and last_bottom_low > prev_bottom_low * 0.995
            momentum_turn = macdh_arr[i] > macdh_arr[i - 1]

            # 2B / 3B structural resonance entry (strictly causal)
            zhongshu_hi = float(np.max(high_arr[max(0, i - 15) : i]))
            is_3b_breakout = c > zhongshu_hi and htf_bull and momentum_turn and low_arr[i] >= s20 * 0.985
            is_2b_reclaim = is_bot_fractal and htf_bull and (higher_low or momentum_turn)

            if not in_pos:
                if is_2b_reclaim or is_3b_breakout:
                    in_pos = True
                    held = 1
            else:
                held += 1
                struct_break = (last_bottom_low > 0 and c < last_bottom_low * 0.985) or (c < s50 * 0.96)
                if struct_break or (is_top_break and c < s20) or held > hold_max:
                    in_pos = False
                    held = 0

            active[i] = in_pos
            if in_pos:
                score_arr[i] = 0.55 * float(ret20_arr[i]) + 0.45 * (float(adx_arr[i]) / 100.0)

        out[sym] = pd.DataFrame({"active": active, "score": score_arr}, index=df.index)
    return out


def _precompute_crypto_liquidity_by_symbol(
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
    params: Mapping[str, Any],
) -> Dict[str, pd.DataFrame]:
    """Strictly causal 0x Spot Crypto CLV/volume absorption flow + Amihud liquidity guard."""
    flow_window = max(6, int(params.get("flow_window", 16)))
    entry_z = float(params.get("entry_z", 0.55))
    exit_z = float(params.get("exit_z", -0.30))

    out: Dict[str, pd.DataFrame] = {}
    for sym, df in ohlcv_by_symbol.items():
        if df is None or len(df) < flow_window + 10:
            continue
        close_p = df["close"].astype(float).clip(lower=1e-9)
        high_p = df["high"].astype(float)
        low_p = df["low"].astype(float)
        vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)

        rng = (high_p - low_p).replace(0.0, np.nan)
        clv = (((close_p - low_p) - (high_p - close_p)) / rng).fillna(0.0)
        rel_vol = (vol / vol.rolling(flow_window, min_periods=6).mean().replace(0.0, np.nan)).fillna(1.0).clip(0.0, 4.0)
        flow_raw = (clv * rel_vol).rolling(4, min_periods=2).mean()
        flow_z = _bounded_zscore_causal(flow_raw, flow_window).fillna(0.0)

        ret_abs = close_p.pct_change().abs().fillna(0.0)
        dvol = (close_p * vol).clip(lower=0.0)
        illiq = pd.Series(np.where(dvol > 0.0, ret_abs / (dvol + 1e-6), 0.0), index=df.index, dtype=float)
        illiq_z = _bounded_zscore_causal(illiq, flow_window).fillna(0.0)
        ma_guard = close_p.rolling(flow_window * 2, min_periods=flow_window).mean()

        n = len(df)
        active = np.zeros(n, dtype=bool)
        score_arr = np.zeros(n, dtype=float)
        fz = flow_z.to_numpy(dtype=float)
        iz = illiq_z.to_numpy(dtype=float)
        ca = close_p.to_numpy(dtype=float)
        mg = ma_guard.to_numpy(dtype=float)

        in_pos = False
        for i in range(flow_window, n):
            if not math.isfinite(mg[i]):
                in_pos = False
                continue
            if not in_pos:
                if fz[i] >= entry_z and iz[i] < 1.5 and ca[i] >= mg[i] * 0.99:
                    in_pos = True
            else:
                if fz[i] <= exit_z or iz[i] >= 2.2 or ca[i] < mg[i] * 0.96:
                    in_pos = False
            active[i] = in_pos
            score_arr[i] = (fz[i] - 0.30 * iz[i]) if in_pos else 0.0

        out[sym] = pd.DataFrame({"active": active, "score": score_arr}, index=df.index)
    return out


class BuiltinPortfolioEvaluator:
    """Precomputed causal evaluator shared identically by portfolio_backtester & deployment_runner."""

    def __init__(
        self,
        compiled: CompiledBuiltinPortfolio,
        ohlcv_by_symbol: Mapping[str, pd.DataFrame],
        feature_panels: Mapping[str, pd.DataFrame],
    ) -> None:
        self.compiled = compiled
        self.ohlcv_by_symbol = ohlcv_by_symbol
        self.feature_panels = feature_panels
        self._state_by_sym: Dict[str, pd.DataFrame] = {}

        if compiled.adapter_id == "pead_catalyst_drift":
            self._state_by_sym = _precompute_pead_state_by_symbol(ohlcv_by_symbol, compiled.params)
        elif compiled.adapter_id == "chanlun_multitimeframe_resonance":
            self._state_by_sym = _precompute_chanlun_resonance_by_symbol(
                ohlcv_by_symbol, feature_panels, compiled.params
            )
        elif compiled.adapter_id == "crypto_liquidity_orderflow":
            self._state_by_sym = _precompute_crypto_liquidity_by_symbol(ohlcv_by_symbol, compiled.params)

    def evaluate_date(
        self,
        dk: str,
        symbols: Sequence[str],
        *,
        max_single_weight_pct: float = 35.0,
    ) -> Tuple[Dict[str, float], Dict[str, str]]:
        """Return `(target_weights_pct, reason_by_symbol)` strictly causal as of bar `dk` close."""
        aid = self.compiled.adapter_id
        max_w = max(0.05, min(1.0, float(max_single_weight_pct) / 100.0))

        if aid == "etf_dual_momentum_rotation":
            return self._eval_etf_dual_momentum(dk, symbols, max_w)

        ranked: List[Tuple[str, float]] = []
        for sym in symbols:
            st = self._state_by_sym.get(sym)
            if st is None or dk not in st.index:
                continue
            row = st.loc[dk]
            if bool(row["active"]):
                ranked.append((sym, float(row["score"])))

        ranked.sort(key=lambda item: (-item[1], item[0]))
        chosen = ranked[: self.compiled.top_n]
        if not chosen:
            return {}, {}

        if len(chosen) >= self.compiled.top_n:
            weights = _inverse_vol_weights(
                chosen,
                self.feature_panels,
                dk,
                weight_scheme=self.compiled.weight_scheme,
                max_single_weight=max_w,
            )
        else:
            # Partial occupancy: each active signal receives up to 1/top_n (capped by max_w)
            per_slot = min(max_w, 1.0 / max(1, self.compiled.top_n))
            weights = {s: per_slot for s, _ in chosen}

        label_map = {
            "pead_catalyst_drift": "触发 PIT 财报/跳空催化放量漂移窗口（严格无未来函数）",
            "chanlun_multitimeframe_resonance": "触发缠论底分型/中枢突破结构买点且高周期均线趋势共振",
            "crypto_liquidity_orderflow": "触发加密现货主动买盘资金流 Z-Score 突破且通过流动性保护",
        }
        base_rsn = label_map.get(aid, "触发原生组合策略信号")
        weights_pct = {s: round(w * 100.0, 2) for s, w in weights.items() if w > 0}
        reasons = {
            s: f"{base_rsn}（截面排名 #{idx + 1}，综合得分 {sc:.3f}）"
            for idx, (s, sc) in enumerate(chosen)
            if s in weights_pct
        }
        return weights_pct, reasons

    def _eval_etf_dual_momentum(
        self,
        dk: str,
        symbols: Sequence[str],
        max_w: float,
    ) -> Tuple[Dict[str, float], Dict[str, str]]:
        risk_on_scored: List[Tuple[str, float]] = []
        defensive_scored: List[Tuple[str, float, bool]] = []
        ultra_short_available: List[str] = []

        for sym in symbols:
            panel = self.feature_panels.get(sym)
            if panel is None or dk not in panel.index:
                continue
            row = panel.loc[dk]
            close_v = row.get("close")
            if pd.isna(close_v) or float(close_v) <= 0:
                continue
            r20 = float(row["ret_20d"]) if ("ret_20d" in row and pd.notna(row["ret_20d"])) else 0.0
            r60 = float(row["ret_60d"]) if ("ret_60d" in row and pd.notna(row["ret_60d"])) else r20
            r120 = float(row["ret_120d"]) if ("ret_120d" in row and pd.notna(row["ret_120d"])) else r60
            vol20 = float(row["volatility_20d"]) if ("volatility_20d" in row and pd.notna(row["volatility_20d"])) else 0.20
            sma50 = float(row["sma_50"]) if ("sma_50" in row and pd.notna(row["sma_50"])) else float(close_v) * 0.99

            mom_score = 0.45 * r60 + 0.35 * r120 + 0.20 * r20 - 0.15 * vol20

            if sym in DEFENSIVE_ETF_SYMBOLS:
                if sym in ULTRA_SHORT_DEFENSIVE:
                    ultra_short_available.append(sym)
                trend_ok = float(close_v) > sma50 and r20 >= -0.01
                defensive_scored.append((sym, mom_score, trend_ok))
            else:
                # Dual momentum absolute gate: positive medium-term return AND above SMA50
                if float(close_v) > sma50 and (r60 > 0.0 or (r120 > 0.0 and r20 > 0.0)):
                    risk_on_scored.append((sym, mom_score))

        risk_on_scored.sort(key=lambda x: (-x[1], x[0]))
        top_n = max(1, int(self.compiled.top_n))
        selected_risk = risk_on_scored[:top_n]
        unfilled_slots = max(0, top_n - len(selected_risk))

        weights_pct: Dict[str, float] = {}
        reasons: Dict[str, str] = {}

        if selected_risk:
            risk_budget = len(selected_risk) / float(top_n)
            rel_w = _inverse_vol_weights(
                selected_risk,
                self.feature_panels,
                dk,
                weight_scheme=self.compiled.weight_scheme,
                max_single_weight=max(max_w, 1.0 / max(1, len(selected_risk))),
            )
            for idx, (s, sc) in enumerate(selected_risk):
                w_pct = round(rel_w.get(s, 0.0) * risk_budget * 100.0, 2)
                if w_pct > 0:
                    weights_pct[s] = w_pct
                    reasons[s] = (
                        f"ETF 双动量进攻入选（绝对动量为正且站上 50 日均线，相对动量排 #{idx + 1}，得分 {sc:.3f}）"
                    )

        if unfilled_slots > 0:
            def_budget_pct = round((unfilled_slots / float(top_n)) * 100.0, 2)
            # Pick strongest defensive asset passing trend_ok (e.g. GLD/TLT), else fallback to SGOV/SHY/BIL
            passing_def = [(s, sc) for s, sc, ok in defensive_scored if ok and s not in ULTRA_SHORT_DEFENSIVE]
            passing_def.sort(key=lambda x: (-x[1], x[0]))
            chosen_def: Optional[str] = None
            def_reason = ""
            if passing_def:
                chosen_def = passing_def[0][0]
                def_reason = (
                    f"ETF 双动量防御切换：权益端仅 {len(selected_risk)}/{top_n} 通过绝对动量门槛，"
                    f"将 {def_budget_pct:.1f}% 仓位切换至强势避险资产 {chosen_def}"
                )
            elif ultra_short_available:
                for pref in ULTRA_SHORT_DEFENSIVE:
                    if pref in ultra_short_available:
                        chosen_def = pref
                        break
                chosen_def = chosen_def or ultra_short_available[0]
                def_reason = (
                    f"ETF 双动量现金防御：权益与黄金长债均偏弱，将 {def_budget_pct:.1f}% 仓位停泊至超短美债 {chosen_def}"
                )
            if chosen_def:
                weights_pct[chosen_def] = round(weights_pct.get(chosen_def, 0.0) + def_budget_pct, 2)
                reasons[chosen_def] = def_reason

        return weights_pct, reasons
