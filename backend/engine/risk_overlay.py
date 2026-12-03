"""Unified Causal Risk Overlay Layer shared identically by Portfolio Backtester & Shadow Runtime.

Eliminates structural backtest-vs-shadow parity drift by running the exact same pure functions
on bar `t` close (`dk`, strictly using bars `<= dk`) in both:
- `engine.portfolio_backtester.run_portfolio_backtest`
- `engine.deployments.deployment_runner.step_deployment`

Supported orthogonal overlays (all strictly causal, zero leverage):
1. Benchmark Regime Cash Shield (`regime_cash_shield`): scales risk exposure down to
   `regime_bear_scale` (default 40%) when benchmark closes below its MA200/MA50 and 20d return
   falls below `regime_drop_20d_threshold` (default -3%).
2. Realized Volatility Target (`target_vol_pct`): caps total risk weight when weighted 20d
   realized volatility exceeds the annualized target (never leverages > 100%).
3. Defensive Cash Parking (`cash_parking_symbol`, e.g. `SGOV` / `SHY` / `GLD`): parks unallocated
   or shielded capital (`>= cash_parking_min_idle_pct`) into a liquid defensive ETF when its
   bars are present (ultra-short T-bill ETFs park unconditionally; risky hedges like GLD/TLT
   require causal `close > sma_50`).
4. Daily Per-Position ATR Hard Stop & Trailing Profit Lock (`daily_atr_stop_enabled`):
   market-differentiated stop parameters (e.g. US `-8% / 2.0x ATR` vs Crypto `-14% / 2.8x ATR`),
   strictly respecting A-share T+1 rules and never firing on same-day buys.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

import pandas as pd

from backtest.execution_model import resolve_market_execution_spec

ULTRA_SHORT_TREASURY_SYMBOLS = frozenset({"SGOV", "SHY", "BIL", "USFR", "TFLO", "511010.SH", "511880.SH"})


@dataclass(frozen=True)
class RiskOverlayConfig:
    regime_cash_shield: bool = False
    regime_bear_scale: float = 0.40
    regime_drop_20d_threshold: float = -0.03
    cash_parking_symbol: Optional[str] = None
    cash_parking_min_idle_pct: float = 10.0
    daily_atr_stop_enabled: bool = False
    atr_stop_mult: float = 2.0
    max_stop_loss_pct: float = 0.08
    breakeven_activate_pct: float = 0.0
    breakeven_lock_pct: float = 0.004
    trailing_activate_pct: float = 0.15
    trailing_atr_mult: float = 2.2
    trailing_min_lock_pct: float = 0.02
    target_vol_pct: Optional[float] = None
    max_single_weight_pct: float = 35.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def any_active(self) -> bool:
        return bool(
            self.regime_cash_shield
            or self.daily_atr_stop_enabled
            or self.cash_parking_symbol
            or (self.target_vol_pct is not None and self.target_vol_pct > 0)
        )


def default_risk_overlay_for_market(
    market_key: str,
    *,
    cash_parking_symbol: Optional[str] = None,
    regime_cash_shield: Optional[bool] = None,
    daily_atr_stop_enabled: bool = True,
    target_vol_pct: Optional[float] = None,
) -> RiskOverlayConfig:
    """Return market-calibrated risk overlay defaults (US equities vs Crypto vs ETF vs HK/CN)."""
    mk = str(market_key or "US").strip().upper()
    if mk == "CRYPTO":
        return RiskOverlayConfig(
            regime_cash_shield=True if regime_cash_shield is None else bool(regime_cash_shield),
            regime_bear_scale=0.40,
            regime_drop_20d_threshold=-0.05,
            cash_parking_symbol=None,  # Crypto parks into USDT / cash rather than US T-Bill ETF
            daily_atr_stop_enabled=bool(daily_atr_stop_enabled),
            atr_stop_mult=2.8,
            max_stop_loss_pct=0.14,
            breakeven_activate_pct=0.0,
            breakeven_lock_pct=0.006,
            trailing_activate_pct=0.20,
            trailing_atr_mult=2.5,
            trailing_min_lock_pct=0.03,
            target_vol_pct=0.45 if target_vol_pct is None else target_vol_pct,
            max_single_weight_pct=35.0,
        )
    if mk == "US_ETF":
        return RiskOverlayConfig(
            regime_cash_shield=False if regime_cash_shield is None else bool(regime_cash_shield),
            regime_bear_scale=0.40,
            regime_drop_20d_threshold=-0.03,
            cash_parking_symbol=cash_parking_symbol,
            daily_atr_stop_enabled=bool(daily_atr_stop_enabled),
            atr_stop_mult=2.2,
            max_stop_loss_pct=0.07,
            breakeven_activate_pct=0.0,
            breakeven_lock_pct=0.003,
            trailing_activate_pct=0.12,
            trailing_atr_mult=2.2,
            trailing_min_lock_pct=0.02,
            target_vol_pct=target_vol_pct,
            max_single_weight_pct=50.0,
        )
    # Default US / HK / CN equities
    return RiskOverlayConfig(
        regime_cash_shield=True if regime_cash_shield is None else bool(regime_cash_shield),
        regime_bear_scale=0.40,
        regime_drop_20d_threshold=-0.03,
        cash_parking_symbol=cash_parking_symbol,
        daily_atr_stop_enabled=bool(daily_atr_stop_enabled),
        atr_stop_mult=2.0,
        max_stop_loss_pct=0.08,
        breakeven_activate_pct=0.0,
        breakeven_lock_pct=0.004,
        trailing_activate_pct=0.15,
        trailing_atr_mult=2.2,
        trailing_min_lock_pct=0.02,
        target_vol_pct=target_vol_pct,
        max_single_weight_pct=35.0,
    )


def parse_risk_overlay_config(
    raw: Optional[Mapping[str, Any]],
    *,
    legacy_shadow_default: bool = False,
) -> RiskOverlayConfig:
    """Parse explicit or legacy flat risk overlay parameters into a canonical `RiskOverlayConfig`.

    When `raw` has an explicit nested `risk_overlay` dict or overlay keys, those values take full
    precedence. When `raw` is empty and `legacy_shadow_default=True`, preserves the prior shadow
    runtime default (`regime_cash_shield=True`, `daily_atr_stop_enabled=True`) for legacy rows.
    """
    if not raw or not isinstance(raw, Mapping):
        if legacy_shadow_default:
            return RiskOverlayConfig(regime_cash_shield=True, daily_atr_stop_enabled=True)
        return RiskOverlayConfig()

    nested = raw.get("risk_overlay")
    src: Dict[str, Any] = {}
    if isinstance(nested, Mapping):
        src.update(dict(nested))

    # Allow top-level flat overrides (backward compatible with legacy frozen_params & DSL fields)
    for k in (
        "regime_cash_shield",
        "regime_bear_scale",
        "regime_drop_20d_threshold",
        "cash_parking_symbol",
        "cash_parking_min_idle_pct",
        "daily_atr_stop_enabled",
        "atr_stop_mult",
        "max_stop_loss_pct",
        "breakeven_activate_pct",
        "breakeven_lock_pct",
        "trailing_activate_pct",
        "trailing_atr_mult",
        "trailing_min_lock_pct",
        "target_vol_pct",
        "max_single_weight_pct",
    ):
        if k in raw and raw[k] is not None and k not in src:
            src[k] = raw[k]

    if not src:
        if legacy_shadow_default:
            return RiskOverlayConfig(regime_cash_shield=True, daily_atr_stop_enabled=True)
        return RiskOverlayConfig()

    def _f(key: str, default: float, lo: float, hi: float) -> float:
        try:
            v = float(src.get(key, default))
            if not math.isfinite(v):
                return default
            return max(lo, min(hi, v))
        except (TypeError, ValueError):
            return default

    def _opt_f(key: str, lo: float, hi: float) -> Optional[float]:
        val = src.get(key)
        if val is None or val == "":
            return None
        try:
            v = float(val)
            if not math.isfinite(v) or v <= 0:
                return None
            return max(lo, min(hi, v))
        except (TypeError, ValueError):
            return None

    parking_raw = str(src.get("cash_parking_symbol") or "").strip().upper()
    parking_sym = parking_raw if (parking_raw and parking_raw not in ("NONE", "CASH", "NULL")) else None

    default_shield = True if legacy_shadow_default else False
    default_atr = True if legacy_shadow_default else False

    return RiskOverlayConfig(
        regime_cash_shield=bool(src.get("regime_cash_shield", default_shield)),
        regime_bear_scale=_f("regime_bear_scale", 0.40, 0.0, 1.0),
        regime_drop_20d_threshold=_f("regime_drop_20d_threshold", -0.03, -0.30, 0.0),
        cash_parking_symbol=parking_sym,
        cash_parking_min_idle_pct=_f("cash_parking_min_idle_pct", 10.0, 2.0, 95.0),
        daily_atr_stop_enabled=bool(src.get("daily_atr_stop_enabled", default_atr)),
        atr_stop_mult=_f("atr_stop_mult", 2.0, 0.8, 6.0),
        max_stop_loss_pct=_f("max_stop_loss_pct", 0.08, 0.02, 0.35),
        breakeven_activate_pct=_f("breakeven_activate_pct", 0.0, 0.0, 0.80),
        breakeven_lock_pct=_f("breakeven_lock_pct", 0.004, 0.0, 0.10),
        trailing_activate_pct=_f("trailing_activate_pct", 0.15, 0.03, 1.0),
        trailing_atr_mult=_f("trailing_atr_mult", 2.2, 0.8, 6.0),
        trailing_min_lock_pct=_f("trailing_min_lock_pct", 0.02, 0.0, 0.25),
        target_vol_pct=_opt_f("target_vol_pct", 0.05, 1.50),
        max_single_weight_pct=_f("max_single_weight_pct", 35.0, 5.0, 100.0),
    )


def overlay_extra_symbols(cfg: RiskOverlayConfig) -> List[str]:
    """Return any extra market symbols (e.g. cash-parking ETF) required to evaluate `cfg`."""
    if cfg.cash_parking_symbol:
        return [cfg.cash_parking_symbol]
    return []


def compute_regime_scale(
    bench_df: pd.DataFrame,
    dk: str,
    benchmark_symbol: str,
    cfg: RiskOverlayConfig,
) -> Tuple[float, str]:
    """Compute strictly causal benchmark regime position scaling (`<= dk`)."""
    if not cfg.regime_cash_shield or bench_df is None or bench_df.empty:
        return 1.0, ""
    b_slice = bench_df.loc[bench_df.index <= dk, "close"]
    if len(b_slice) < 50:
        return 1.0, ""
    ma_win = 200 if len(b_slice) >= 200 else 50
    b_close = float(b_slice.iloc[-1])
    b_ma = float(b_slice.tail(ma_win).mean())
    b_prev20 = float(b_slice.iloc[-21]) if len(b_slice) >= 21 else b_close
    b_ret20 = (b_close / max(b_prev20, 1e-9)) - 1.0
    if b_close < b_ma and b_ret20 < cfg.regime_drop_20d_threshold:
        scale = float(cfg.regime_bear_scale)
        keep_pct = round(scale * 100.0)
        idle_pct = max(0, 100 - keep_pct)
        dest_zh = f"并配置 {cfg.cash_parking_symbol} 避险" if cfg.cash_parking_symbol else f"并保留 ≥{idle_pct}% 现金避险"
        note = (
            f"【大盘弱势保护伞已开启：基准 {benchmark_symbol} 收盘 {b_close:.2f} 跌破 {ma_win} 日均线且 20 日回撤 "
            f"{b_ret20 * 100:.1f}%，自动降为 ≤{keep_pct}% 风险仓位{dest_zh}】"
        )
        return scale, note
    return 1.0, ""


def apply_vol_target_overlay(
    desired_weights_pct: Mapping[str, float],
    feature_panels: Mapping[str, pd.DataFrame],
    dk: str,
    cfg: RiskOverlayConfig,
) -> Tuple[Dict[str, float], str]:
    """Scale risk weights downward (never >1.0x leverage) when weighted realized vol exceeds `target_vol_pct`."""
    out = {s: float(w) for s, w in desired_weights_pct.items()}
    if cfg.target_vol_pct is None or cfg.target_vol_pct <= 0 or not out:
        return out, ""
    parking_sym = cfg.cash_parking_symbol
    weighted_vol = 0.0
    total_w = 0.0
    for sym, w_pct in out.items():
        if w_pct <= 0 or (parking_sym and sym == parking_sym):
            continue
        panel = feature_panels.get(sym)
        if panel is None or dk not in panel.index or "volatility_20d" not in panel.columns:
            continue
        v = panel.loc[dk, "volatility_20d"]
        if pd.notna(v) and math.isfinite(float(v)) and float(v) > 0:
            # feature_panels stores annualized volatility_20d (std * sqrt(252))
            weighted_vol += (w_pct / 100.0) * float(v)
            total_w += w_pct / 100.0
    if total_w <= 1e-6 or weighted_vol <= 1e-6:
        return out, ""
    # Portfolio upper-bound vol approximation (strictly conservative, zero lookahead)
    est_vol = weighted_vol / max(total_w, 1e-6)
    if est_vol <= cfg.target_vol_pct:
        return out, ""
    scale = max(0.25, min(1.0, cfg.target_vol_pct / est_vol))
    for sym in list(out.keys()):
        if parking_sym and sym == parking_sym:
            continue
        if out[sym] > 0:
            out[sym] = round(out[sym] * scale, 2)
    note = f"【波动率目标控仓：组合估算年化波动 {est_vol * 100:.1f}% 高于目标 {cfg.target_vol_pct * 100:.0f}%，仓位按 {scale * 100:.0f}% 缩放】"
    return out, note


def apply_cash_parking_overlay(
    desired_weights_pct: Mapping[str, float],
    feature_panels: Mapping[str, pd.DataFrame],
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
    dk: str,
    cfg: RiskOverlayConfig,
) -> Tuple[Dict[str, float], Optional[str], Optional[str]]:
    """Park unallocated / shielded weight into `cfg.cash_parking_symbol` (e.g. `SGOV`/`SHY`/`GLD`).

    Returns `(updated_weights_pct, parked_symbol, reason_zh)`.
    """
    out = {s: float(w) for s, w in desired_weights_pct.items()}
    park_sym = cfg.cash_parking_symbol
    if not park_sym:
        return out, None, None
    park_df = ohlcv_by_symbol.get(park_sym)
    if park_df is None or park_df.empty or dk not in park_df.index:
        return out, None, None

    # Exclude any pre-existing parking allocation when computing idle budget
    active_risk_pct = sum(w for s, w in out.items() if s != park_sym and w > 0)
    idle_pct = round(max(0.0, 99.0 - active_risk_pct), 2)
    if idle_pct < cfg.cash_parking_min_idle_pct:
        if park_sym in out and out[park_sym] > 0:
            out[park_sym] = 0.0
        return out, None, None

    # Ultra-short treasury ETFs park unconditionally; risky safe havens (GLD/TLT) require causal close > sma_50
    is_tbill = park_sym in ULTRA_SHORT_TREASURY_SYMBOLS
    if not is_tbill:
        p_panel = feature_panels.get(park_sym)
        if p_panel is not None and dk in p_panel.index and "sma_50" in p_panel.columns:
            p_close = p_panel.loc[dk, "close"]
            p_sma = p_panel.loc[dk, "sma_50"]
            if pd.isna(p_close) or pd.isna(p_sma) or float(p_close) <= float(p_sma):
                out[park_sym] = 0.0
                return out, None, None

    out[park_sym] = idle_pct
    reason = f"防御性现金避险：将 {idle_pct:.1f}% 空闲/降仓资金停泊至低波动防御资产 {park_sym}（替代零息现金）"
    return out, park_sym, reason


def evaluate_daily_position_stops(
    held_positions: Mapping[str, Mapping[str, Any]],
    feature_panels: Mapping[str, pd.DataFrame],
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
    bar_lookup: Mapping[str, Mapping[str, Mapping[str, Any]]],
    specs: Mapping[str, Any],
    dk: str,
    cfg: RiskOverlayConfig,
    *,
    pending_sell_syms: Optional[Set[str]] = None,
    fallback_start_date: Optional[str] = None,
) -> Dict[str, Tuple[bool, str]]:
    """Evaluate strictly causal daily ATR hard-stop & trailing profit lock for every open position.

    Returns `{symbol: (is_hard_stop, reason_zh)}` for positions that should exit at next open.
    """
    if not cfg.daily_atr_stop_enabled or not held_positions:
        return {}
    skip_sells = pending_sell_syms or set()
    parking_sym = cfg.cash_parking_symbol
    triggered: Dict[str, Tuple[bool, str]] = {}

    for sym, pos in held_positions.items():
        if parking_sym and sym == parking_sym:
            continue
        qty = float(pos.get("quantity") or 0.0)
        if qty <= 1e-9 or sym in skip_sells:
            continue
        b_now = bar_lookup.get(sym, {}).get(dk)
        if b_now is None or float(b_now.get("close") or 0.0) <= 0:
            continue
        spec_chk = specs.get(sym) or resolve_market_execution_spec(sym)
        last_buy_date = pos.get("last_buy_date")
        if spec_chk.t_plus_one and last_buy_date == dk:
            continue
        entry_px = float(pos.get("avg_entry_price") or 0.0)
        if entry_px <= 0:
            continue
        close_px = float(b_now["close"])
        panel_s = feature_panels.get(sym)
        atr_cur = (
            float(panel_s.loc[dk, "atr_14"])
            if (panel_s is not None and dk in panel_s.index and "atr_14" in panel_s.columns and pd.notna(panel_s.loc[dk, "atr_14"]))
            else entry_px * 0.035
        )
        if atr_cur <= 0:
            atr_cur = entry_px * 0.035

        df_s = ohlcv_by_symbol.get(sym)
        peak_close = entry_px
        if df_s is not None and not df_s.empty:
            buy_dt = last_buy_date or fallback_start_date or dk
            held_closes = df_s.loc[(df_s.index >= buy_dt) & (df_s.index <= dk), "close"]
            if not held_closes.empty:
                peak_close = max(entry_px, float(held_closes.max()))

        base_stop_px = max(entry_px - cfg.atr_stop_mult * atr_cur, entry_px * (1.0 - cfg.max_stop_loss_pct))
        be_active = cfg.breakeven_activate_pct > 0 and peak_close >= entry_px * (1.0 + cfg.breakeven_activate_pct)
        be_stop_px = entry_px * (1.0 + cfg.breakeven_lock_pct)
        hard_stop_px = max(base_stop_px, be_stop_px) if be_active else base_stop_px
        trail_active = peak_close >= entry_px * (1.0 + cfg.trailing_activate_pct)
        trail_stop_px = peak_close - cfg.trailing_atr_mult * atr_cur

        if close_px <= base_stop_px:
            loss_pct = ((close_px / entry_px) - 1.0) * 100.0
            reason = (
                f"触发日度 ATR 硬止损保护：收盘 {close_px:.2f} 跌破防守线 {base_stop_px:.2f}（浮亏 {loss_pct:.1f}%），次日开盘果断清仓截断左尾亏损"
            )
            triggered[sym] = (True, reason)
        elif trail_active and close_px <= trail_stop_px and close_px > entry_px * (1.0 + cfg.trailing_min_lock_pct):
            gain_pct = ((close_px / entry_px) - 1.0) * 100.0
            peak_pct = ((peak_close / entry_px) - 1.0) * 100.0
            reason = (
                f"触发移动止盈锁利：持仓最高曾浮盈 +{peak_pct:.1f}%（最高收盘 {peak_close:.2f}），现回落超 {cfg.trailing_atr_mult:.1f}×ATR 至 {close_px:.2f}，次日开盘落袋锁定 +{gain_pct:.1f}% 利润（防坐过山车）"
            )
            triggered[sym] = (False, reason)
        elif be_active and close_px <= hard_stop_px:
            peak_pct = ((peak_close / entry_px) - 1.0) * 100.0
            net_pct = ((close_px / entry_px) - 1.0) * 100.0
            reason = (
                f"触发保本棘轮防守（风险收益不对称保护）：持仓曾浮盈 +{peak_pct:.1f}%，回撤触及成本保护线 {hard_stop_px:.2f}（现变动 {net_pct:+.1f}%），次日开盘保本离场杜绝由盈转亏"
            )
            triggered[sym] = (False, reason)

    return triggered
