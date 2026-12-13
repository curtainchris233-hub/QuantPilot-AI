"""Controlled RD-Agent Automated Strategy & Factor Discovery Loop (`v4.3.0` · Milestone M3).

Inspired by the `Hypothesis -> Candidate -> Backtest -> Feedback -> Trace` paradigm of
`microsoft/RD-Agent` (MIT), hardened with strict institutional governance:
1. Safe AST-Whitelisted Causal Sandbox (`ast_sandbox.py`) — zero `exec`/`eval`/Docker.
2. Pre-Frozen M1 Admission Thresholds — AI and callers CANNOT relax any validation bar
   (`ThresholdTamperingError` raised immediately on any attempt to lower thresholds).
3. Sealed Holdout Vault Isolation — exploration iterates ONLY on the first 75% `dev_bars`;
   the final 25% `holdout_bars` can be unlocked at most `holdout_budget` (default `1`) time
   for the single top frozen development winner; repeated unlocks are hard-blocked.
4. Mandatory Append-Only Archiving — EVERY hypothesis (including sandbox-rejected, dev-failed,
   and holdout-eliminated trials) is permanently recorded in `rd_hypotheses` AND
   `strategy_experiments`, monotonically increasing `N_trials` for Deflated Sharpe (`DSR`).
5. Live Capital Hard Boundary — automated discovery can NEVER grant `APPROVED_LIVE` or enable
   real-money trading; winners are strictly capped at `VALIDATED_CANDIDATE` awaiting Stage 11
   (`>=14d + >=10 trades` Shadow) and Stage 12 human sign-off.
"""

from __future__ import annotations

import json
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import httpx
import numpy as np
import pandas as pd
from scipy import stats as sp_stats
from skfolio.model_selection import CombinatorialPurgedCV

from backtest.engine import BacktestEngine
from backtest.metrics import compute_deflated_sharpe_ratio
from backtest.robustness import run_stationary_block_bootstrap
from backtest.validator import run_walk_forward_validation
from config import settings
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_strategy_tables
from models.strategy_registry import RDHypothesis, RDResearchSession
from strategy_lab.ast_sandbox import (
    SandboxFactorStrategy,
    SandboxSecurityError,
    evaluate_sandbox_expression,
    get_sandbox_specification,
    validate_ast_expression,
)
from strategy_lab.indicators import normalize_market_code, periods_per_year_for, risk_free_rate_for
from strategy_lab.registry import (
    DEFAULT_FROZEN_THRESHOLDS,
    get_cumulative_trials,
    record_experiment_trial,
)
from strategy_lab.verifier import run_lookahead_and_stability_audit

logger = logging.getLogger(__name__)

RD_STRATEGY_LEDGER_ID = "rd_agent_discovery"


class ThresholdTamperingError(ValueError):
    """Raised whenever an AI proposer or caller attempts to relax M1 frozen admission thresholds."""


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def enforce_immutable_thresholds(custom_thresholds: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Validate that no caller/AI relaxes any pre-frozen M1 admission threshold.

    Stricter thresholds are permitted; ANY relaxation raises `ThresholdTamperingError`.
    """
    frozen = dict(DEFAULT_FROZEN_THRESHOLDS)
    if not custom_thresholds:
        return frozen

    # Keys where HIGHER is stricter
    min_keys = (
        "min_oos_trades_1d",
        "min_oos_trades_60m",
        "min_oos_sharpe",
        "min_dsr_pct",
        "min_stress_2x_return_pct",
        "min_shadow_days",
        "min_shadow_trades",
    )
    # Keys where LOWER is stricter
    max_keys = (
        "max_pbo",
        "max_lookahead_flips",
        "max_return_drift_pct",
        "max_dd_excess_pct",
    )

    for k in min_keys:
        if k in custom_thresholds and custom_thresholds[k] is not None:
            val = float(custom_thresholds[k])
            base = float(frozen[k])
            if val < base - 1e-9:
                raise ThresholdTamperingError(
                    f"禁止篡改冻结验证标准：{k}={val} 低于系统硬门槛 {base}（AI 或外部请求严禁放宽验证门槛）。"
                )
            frozen[k] = int(val) if isinstance(frozen[k], int) else val

    for k in max_keys:
        if k in custom_thresholds and custom_thresholds[k] is not None:
            val = float(custom_thresholds[k])
            base = float(frozen[k])
            if val > base + 1e-9:
                raise ThresholdTamperingError(
                    f"禁止篡改冻结验证标准：{k}={val} 宽松于系统硬上限 {base}（AI 或外部请求严禁放宽验证门槛）。"
                )
            frozen[k] = int(val) if isinstance(frozen[k], int) else val

    return frozen


# =============================================================================
# 1. Deterministic Economic Hypothesis Knowledge Bank (Zero-Key Ready)
# =============================================================================

ECONOMIC_HYPOTHESIS_BANK: List[Dict[str, Any]] = [
    {
        "family": "TREND_MOMENTUM",
        "regime_fit": ("BULL", "TREND", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "波动率缩放动量 + Amihud 深度流动性过滤",
        "economic_rationale": "中期趋势收益经实现波动率缩放后可抑制高波追高磨损，叠加 Amihud 非流动性逆向扣分规避薄池冲击滑点。",
        "invalidation_conditions": "无趋势宽幅震荡市反复假信号，或 2x 滑点压力下样本外净期望转负。",
        "expression": "safe_div(ts_delta(close, 20), ts_std(ret1, 20) * close + 1e-6) - 0.25 * ts_zscore(safe_div(abs(ret1), dollar_vol + 1.0), 20)",
        "entry_z": 0.55,
        "exit_z": -0.15,
        "norm_window": 20,
    },
    {
        "family": "MEAN_REVERSION_MULTI_TF",
        "regime_fit": ("SIDEWAYS", "BEAR", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "超卖 RSI 反转与放量恐慌出清共振 (Alpha#12 变体)",
        "economic_rationale": "短期放量急跌反映被动止损盘集中出清，结合 Wilder RSI 超卖位置可捕捉流动性补偿性均值回归。",
        "invalidation_conditions": "基本面恶化引发持续单边阴跌，或高换手导致 2x 手续费吞噬反转收益。",
        "expression": "0.55 * safe_div(50.0 - rsi(close, 10), 20.0) + 0.45 * sign(ts_delta(volume, 1)) * (-ts_zscore(ret1, 15))",
        "entry_z": 0.65,
        "exit_z": -0.25,
        "norm_window": 20,
    },
    {
        "family": "VOLATILITY_VOLUME_BREAKOUT",
        "regime_fit": ("SIDEWAYS", "BULL", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "布林-ATR 波动率挤压顺势放量释放",
        "economic_rationale": "波动率极度收敛期表征多空筹码充分换手，顺 10 日动量方向突破挤压区间具备较高盈亏比。",
        "invalidation_conditions": "假突破频发、盘整拖延或市场整体流动性枯竭导致滑点倍增。",
        "expression": "(1.0 - safe_div(2.0 * ts_std(close, 20), 1.5 * atr(20) + 1e-6)) * sign(ts_delta(close, 10))",
        "entry_z": 0.50,
        "exit_z": -0.15,
        "norm_window": 20,
    },
    {
        "family": "MULTI_FACTOR_ROTATION",
        "regime_fit": ("BULL", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "下行半方差 Sortino 质量动量因子",
        "economic_rationale": "仅惩罚负收益波动率而保留良性向上波动，筛选单位下行风险回报最高的稳健上升趋势。",
        "invalidation_conditions": "低波慢涨体制突然转为高波暴跌崩盘（尾部风险失控）。",
        "expression": "safe_div(ts_mean(ret1, 30), ts_std(min2(ret1, 0.0), 30) + 1e-4)",
        "entry_z": 0.55,
        "exit_z": -0.15,
        "norm_window": 24,
    },
    {
        "family": "MICROSTRUCTURE",
        "regime_fit": ("ALL",),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "日内实体承接力线性衰减 × 相对量能 (Alpha#101 强化)",
        "economic_rationale": "剔除隔夜跳空噪声，专注日内实体推进方向与相对成交量共振，捕捉机构持续吸筹节奏。",
        "invalidation_conditions": "日内高换手刷量噪声放大导致 2x 摩擦净收益转负。",
        "expression": "ts_decay_linear(safe_div(close - open, high - low + 1e-4 * close), 6) * clip(safe_div(volume, ts_mean(volume, 20) + 1.0), 0.5, 2.5)",
        "entry_z": 0.60,
        "exit_z": -0.20,
        "norm_window": 20,
    },
    {
        "family": "MEAN_REVERSION_MULTI_TF",
        "regime_fit": ("SIDEWAYS", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "5 日 VWAP 锚点回归 + 尾盘收强确认 (Alpha#41 复合)",
        "economic_rationale": "价格相对近 5 日成交量加权均价过度下偏且日内尾盘收强（CLV 转正）往往标志买盘重新接管定价权。",
        "invalidation_conditions": "持续单边破位跌穿 VWAP 且无承接盘导致逆势接飞刀。",
        "expression": "safe_div(vwap - close, atr(14) + 1e-6) + 0.35 * ts_decay_linear(clv, 4)",
        "entry_z": 0.65,
        "exit_z": -0.25,
        "norm_window": 20,
    },
    {
        "family": "TREND_MOMENTUM",
        "regime_fit": ("BULL", "TREND", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "双周期快慢动量同向共振 (10D + 30D)",
        "economic_rationale": "短中期 ATR 无量纲动量同向发散过滤单一周期噪声，在趋势确立后稳健持仓并在短线转弱时及时减仓。",
        "invalidation_conditions": "风格急剧切换、V 形急跌或窄幅横盘造成双动量双向磨损。",
        "expression": "0.55 * safe_div(ts_delta(close, 10), atr(14) + 1e-6) + 0.45 * safe_div(ts_delta(close, 30), atr(20) + 1e-6)",
        "entry_z": 0.50,
        "exit_z": -0.10,
        "norm_window": 20,
    },
    {
        "family": "VOLUME_LIQUIDITY",
        "regime_fit": ("SIDEWAYS", "BEAR", "ALL"),
        "markets": ["CN", "HK", "US", "CRYPTO"],
        "title_zh": "量高秩同步衰竭逆向因子 (Alpha#26 净室改写)",
        "economic_rationale": "短期创高点同时放天量（高点秩与量能秩高度正相关）常标志买盘情绪短期透支，反向结合收强位置过滤趋势接力。",
        "invalidation_conditions": "主升浪初期连续放量逼空行情导致逆向因子过早止盈或逆势亏损。",
        "expression": "-ts_corr(ts_rank(volume, 5), ts_rank(high, 5), 5) + 0.35 * ts_decay_linear(clv, 5)",
        "entry_z": 0.60,
        "exit_z": -0.20,
        "norm_window": 20,
    },
    {
        "family": "CRYPTO_FUNDING_LIQUIDITY",
        "regime_fit": ("ALL",),
        "markets": ["CRYPTO", "US", "CN", "HK"],
        "title_zh": "净主动吸筹流 × 非流动性折价过滤",
        "economic_rationale": "结合 CLV 主动买卖不平衡与相对量能平滑捕捉净吸筹，剔除 Amihud 非流动性跃升阶段的薄池陷阱。",
        "invalidation_conditions": "假量对敲或极端杠杆清算插针导致量价结构失真。",
        "expression": "ts_decay_linear(clv * clip(safe_div(volume, ts_mean(volume, 15) + 1.0), 0.3, 3.0), 5) - 0.30 * ts_zscore(safe_div(abs(ret1), dollar_vol + 1.0), 20)",
        "entry_z": 0.55,
        "exit_z": -0.20,
        "norm_window": 18,
    },
]


def _detect_dev_regime(dev_bars: Sequence[Mapping[str, Any]], ppy: float) -> str:
    closes = np.asarray([float(b["close"]) for b in dev_bars], dtype=np.float64)
    if len(closes) < 40:
        return "UNKNOWN"
    rets = np.diff(closes) / np.maximum(closes[:-1], 1e-9)
    recent_ret = float(closes[-1] / max(closes[-60], 1e-9) - 1.0) if len(closes) >= 60 else float(closes[-1] / closes[0] - 1.0)
    ann_vol = float(np.std(rets[-60:], ddof=1) * math.sqrt(ppy)) if len(rets) >= 20 else 0.25
    trend_lbl = "BULL" if recent_ret >= 0.08 else ("BEAR" if recent_ret <= -0.08 else "SIDEWAYS")
    vol_lbl = "HIGH_VOL" if ann_vol >= 0.35 else "NORMAL_VOL"
    return f"{trend_lbl}_{vol_lbl}"


def _propose_llm_hypothesis(
    *,
    symbol: str,
    market: str,
    dev_regime: str,
    past_feedback: Sequence[str],
) -> Optional[Dict[str, Any]]:
    """Optional OpenAI-compatible LLM proposer using ONLY dev-set regime & failure traces (ZERO Holdout)."""
    api_key = (
        settings.LLM_API_KEY
        or settings.DEEPSEEK_API_KEY
        or settings.OPENAI_API_KEY
        or ""
    ).strip()
    if not api_key:
        return None
    base_url = (settings.LLM_BASE_URL or "https://api.deepseek.com").rstrip("/")
    model = settings.LLM_MODEL or "deepseek-chat"
    spec = get_sandbox_specification()
    allowed_fns = ", ".join(f["name"] for f in spec["allowed_functions"])
    allowed_vars = ", ".join(spec["allowed_variables"])

    prompt = (
        f"你是 QuantPilot AI 受控量化策略研究助手。当前研究标的 {symbol}（市场 {market}），"
        f"训练集环境：{dev_regime}。\n"
        f"历史已失败/已测试反馈（严禁重复）：\n"
        + ("\n".join(f"- {fb}" for fb in past_feedback[:6]) if past_feedback else "- 暂无")
        + "\n\n请提出 1 个具有清晰经济学逻辑的新因子表达式，严格遵守以下约束：\n"
        f"1. 仅可使用变量：{allowed_vars}\n"
        f"2. 仅可使用白名单因果函数：{allowed_fns}（窗口参数必须为 1..120 的正整数，禁止任何属性访问、导入或未来偏移）\n"
        "3. 你无权修改验证门槛或访问最终保留集。\n"
        '仅输出严格 JSON：{"family":"ALPHA_FACTOR","title_zh":"...","economic_rationale":"...","invalidation_conditions":"...","expression":"...","entry_z":0.55,"exit_z":-0.15,"norm_window":20}'
    )
    try:
        resp = httpx.post(
            f"{base_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0.35,
                "max_tokens": 420,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=14.0,
        )
        if resp.status_code != 200:
            return None
        content = resp.json()["choices"][0]["message"]["content"].strip()
        if "```" in content:
            content = content.split("```")[1]
            if content.lstrip().startswith("json"):
                content = content.lstrip()[4:]
        parsed = json.loads(content.strip())
        if not isinstance(parsed, dict) or not parsed.get("expression"):
            return None
        return {
            "proposer_source": "LLM_PROPOSER",
            "family": str(parsed.get("family") or "ALPHA_FACTOR")[:64],
            "title_zh": str(parsed.get("title_zh") or "LLM 经济假设候选因子")[:180],
            "economic_rationale": str(parsed.get("economic_rationale") or "由受控 LLM 结合训练集体制提出"),
            "invalidation_conditions": str(parsed.get("invalidation_conditions") or "样本外扣费夏普衰减或 2x 摩擦转负"),
            "expression": str(parsed.get("expression")).strip(),
            "entry_z": float(parsed.get("entry_z") or 0.55),
            "exit_z": float(parsed.get("exit_z") or -0.15),
            "norm_window": int(parsed.get("norm_window") or 20),
            "markets": ["CN", "HK", "US", "CRYPTO"],
        }
    except Exception as exc:
        logger.info("Optional LLM proposer skipped cleanly: %s", type(exc).__name__)
        return None


# =============================================================================
# 2. Internal Dev-Only Screener & Sealed Holdout Vault Final Auditor
# =============================================================================


def _compute_dev_rank_ic(expr: str, dev_bars: Sequence[Mapping[str, Any]], horizon: int = 5) -> Optional[float]:
    df = pd.DataFrame([dict(b) for b in dev_bars])
    s = evaluate_sandbox_expression(expr, df)
    open_s = pd.to_numeric(df["open"], errors="coerce").astype(float)
    fwd = open_s.shift(-(1 + horizon)) / open_s.shift(-1).replace(0.0, np.nan) - 1.0
    valid = pd.DataFrame({"f": s, "r": fwd}).dropna()
    if len(valid) < 30 or float(valid["f"].std(ddof=1) or 0.0) <= 1e-12:
        return None
    rc, _ = sp_stats.spearmanr(valid["f"].to_numpy(dtype=np.float64), valid["r"].to_numpy(dtype=np.float64))
    return round(float(rc), 4) if math.isfinite(rc) else None


def _run_dev_wfo_for_instance(
    *,
    symbol: str,
    dev_bars: List[Dict[str, Any]],
    strategy_instance: SandboxFactorStrategy,
    interval: str,
    initial_capital: float,
    commission_per_trade: float,
    slippage_pct: float,
    stop_loss_pct: Optional[float],
    take_profit_pct: Optional[float],
    n_splits: int = 3,
    embargo_bars: int = 3,
) -> Dict[str, Any]:
    """Purged chronological Walk-Forward inside `dev_bars` ONLY (zero Holdout access)."""
    n = len(dev_bars)
    if n < 150:
        return {"success": False, "avg_oos_sharpe": None, "avg_oos_return_pct": None, "total_oos_trades": 0, "positive_folds": 0}
    test_len = max(35, n // (n_splits + 2))
    warmup_len = min(100, max(50, test_len))
    sharpes: List[float] = []
    rets: List[float] = []
    trades_total = 0

    for k in range(n_splits):
        test_end = n - (n_splits - 1 - k) * test_len
        test_start = test_end - test_len
        warm_end = test_start - embargo_bars
        warm_start = max(0, warm_end - warmup_len)
        if test_start < 60 or warm_end - warm_start < 35:
            continue
        bt = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=dev_bars[test_start:test_end],
            warmup_bars=dev_bars[warm_start:warm_end],
            strategy_id=RD_STRATEGY_LEDGER_ID,
            strategy_instance=strategy_instance,
            interval=interval,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            closed_bars_only=False,
            fill_mode="next_open",
            realistic_costs=True,
        )
        if bt.get("success") and bt.get("metrics"):
            m = bt["metrics"]
            sharpes.append(float(m.get("sharpe_ratio") or 0.0))
            rets.append(float(m.get("total_return_pct") or 0.0))
            trades_total += int(m.get("trade_count") or 0)

    if not sharpes:
        return {"success": False, "avg_oos_sharpe": None, "avg_oos_return_pct": None, "total_oos_trades": 0, "positive_folds": 0}

    return {
        "success": True,
        "folds": len(sharpes),
        "avg_oos_sharpe": round(float(np.mean(sharpes)), 3),
        "avg_oos_return_pct": round(float(np.mean(rets)), 2),
        "total_oos_trades": trades_total,
        "positive_folds": sum(1 for r in rets if r > 0.0),
    }


def _run_dev_cpcv_pbo_for_expression(
    *,
    symbol: str,
    dev_bars: List[Dict[str, Any]],
    expression: str,
    entry_z: float,
    exit_z: float,
    norm_window: int,
    interval: str,
    initial_capital: float,
    commission_per_trade: float,
    slippage_pct: float,
    stop_loss_pct: Optional[float],
    take_profit_pct: Optional[float],
) -> Tuple[Optional[float], int]:
    """Compute CSCV / `skfolio CombinatorialPurgedCV` PBO over 4 causal threshold perturbations on `dev_bars`."""
    mkt = normalize_market_code(symbol)
    ppy = periods_per_year_for(mkt, interval)
    rf = risk_free_rate_for(mkt)
    rf_bar = rf / max(1.0, ppy)

    variants = [
        (entry_z, exit_z),
        (round(entry_z * 0.85, 3), round(exit_z, 3)),
        (round(entry_z * 1.15, 3), round(exit_z, 3)),
        (round(entry_z, 3), round(exit_z - 0.15, 3)),
    ]
    ret_cols: List[np.ndarray] = []
    min_len = None

    for ez, xz in variants:
        try:
            inst = SandboxFactorStrategy(
                expression=expression,
                entry_z=ez,
                exit_z=xz,
                norm_window=norm_window,
            )
            bt = BacktestEngine.run_backtest(
                symbol=symbol,
                bars=dev_bars,
                strategy_id=RD_STRATEGY_LEDGER_ID,
                strategy_instance=inst,
                interval=interval,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                closed_bars_only=False,
                fill_mode="next_open",
                realistic_costs=True,
            )
            eq_pts = bt.get("equity_curve") or []
            if len(eq_pts) < 80:
                continue
            eq = np.asarray([float(p["equity"]) for p in eq_pts], dtype=np.float64)
            rets = np.diff(eq) / np.maximum(eq[:-1], 1e-9)
            ret_cols.append(rets)
            min_len = len(rets) if min_len is None else min(min_len, len(rets))
        except Exception:
            continue

    if len(ret_cols) < 3 or not min_len or min_len < 72:
        return None, len(variants)

    mat = np.column_stack([c[-min_len:] for c in ret_cols])
    n_folds = 6
    try:
        cpcv = CombinatorialPurgedCV(n_folds=n_folds, n_test_folds=2, purged_size=3, embargo_size=2)
        splits = list(cpcv.split(mat))
    except Exception:
        return None, len(variants)

    underperform = 0
    valid_combos = 0
    for train_idx, test_idx_list in splits:
        test_idx = np.concatenate(test_idx_list) if isinstance(test_idx_list, (list, tuple)) else np.asarray(test_idx_list)
        if len(train_idx) < 20 or len(test_idx) < 15:
            continue
        tr = mat[train_idx]
        te = mat[test_idx]
        tr_sd = np.std(tr, axis=0, ddof=1)
        te_sd = np.std(te, axis=0, ddof=1)
        tr_sr = np.where(tr_sd > 1e-12, (np.mean(tr, axis=0) - rf_bar) / tr_sd, -99.0)
        te_sr = np.where(te_sd > 1e-12, (np.mean(te, axis=0) - rf_bar) / te_sd, 0.0)
        best_is = int(np.argmax(tr_sr))
        rank_oos = float(np.sum(te_sr <= te_sr[best_is])) / float(len(te_sr))
        if rank_oos <= 0.50:
            underperform += 1
        valid_combos += 1

    if valid_combos == 0:
        return None, len(variants)
    return round(underperform / valid_combos, 4), len(variants)


def _evaluate_hypothesis_on_dev(
    *,
    symbol: str,
    market: str,
    dev_bars: List[Dict[str, Any]],
    candidate: Mapping[str, Any],
    thresholds: Mapping[str, Any],
    interval: str = "1d",
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.07,
    take_profit_pct: Optional[float] = 0.18,
) -> Dict[str, Any]:
    """Run AST sandbox + lookahead audit + Dev-Only WFO/2x-Stress/CPCV screening (ZERO Holdout)."""
    expr = str(candidate.get("expression") or "").strip()
    entry_z = float(candidate.get("entry_z", 0.55))
    exit_z = float(candidate.get("exit_z", -0.15))
    norm_win = max(6, min(60, int(candidate.get("norm_window", 20))))

    failure_reasons: List[str] = []

    # Step 1: Strict AST Whitelist Validation & Safe Instantiation
    try:
        strat = SandboxFactorStrategy(
            expression=expr,
            name=str(candidate.get("title_zh") or "RD Candidate"),
            entry_z=entry_z,
            exit_z=exit_z,
            norm_window=norm_win,
        )
        # Dry-run evaluation on dev_bars to catch invalid dynamic windows (e.g., ts_delay(close, -3))
        _ = evaluate_sandbox_expression(expr, dev_bars[: min(len(dev_bars), 80)])
    except SandboxSecurityError as exc:
        exp_rec = record_experiment_trial(
            strategy_id=RD_STRATEGY_LEDGER_ID,
            experiment_type="RD_SANDBOX_REJECT",
            symbol=symbol,
            timeframe=interval,
            params={"expression": expr, "entry_z": entry_z, "exit_z": exit_z},
            trial_count_added=1,
            status="ELIMINATED",
            failure_reasons=["SANDBOX_SECURITY_REJECTED"],
            summary={"error": str(exc)},
        )
        return {
            "sandbox_passed": False,
            "sandbox_error": str(exc),
            "lookahead_flips": 0,
            "dev_rank_ic": None,
            "dev_wfo_sharpe": None,
            "dev_pbo": None,
            "dev_stress_2x_return_pct": None,
            "dev_trade_count": 0,
            "dev_passed": False,
            "verdict": "SANDBOX_REJECTED",
            "failure_reasons": ["SANDBOX_SECURITY_REJECTED"],
            "feedback_zh": f"AST 白名单安全沙箱拦截：{exc}",
            "experiment_uid": exp_rec["experiment_uid"],
            "strategy_instance": None,
        }

    # Step 2: Prefix-Truncation Lookahead & Warmup Stability Audit on dev_bars
    la_audit = run_lookahead_and_stability_audit(strat, dev_bars[: min(len(dev_bars), 240)], market=market, interval=interval)
    flips = int(la_audit.get("lookahead_flips") or 0)
    if flips > int(thresholds["max_lookahead_flips"]) or not la_audit.get("passed"):
        failure_reasons.append("DEV_LOOKAHEAD_OR_UNSTABLE")

    # Step 3: Dev NEXT_OPEN RankIC
    dev_rank_ic = _compute_dev_rank_ic(expr, dev_bars, horizon=5)

    # Step 4: Dev Realistic-Cost Backtest & 2x Stress
    dev_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=dev_bars,
        strategy_id=RD_STRATEGY_LEDGER_ID,
        strategy_instance=strat,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        closed_bars_only=False,
        fill_mode="next_open",
        realistic_costs=True,
    )
    dev_stress_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=dev_bars,
        strategy_id=RD_STRATEGY_LEDGER_ID,
        strategy_instance=strat,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        closed_bars_only=False,
        fill_mode="next_open",
        realistic_costs=True,
        cost_multiplier=2.0,
        max_bar_volume_pct=0.02,
    )
    dev_m = dev_bt.get("metrics") or {}
    dev_sm = dev_stress_bt.get("metrics") or {}
    dev_trades = int(dev_m.get("trade_count") or 0)
    dev_ret = float(dev_m.get("total_return_pct") or 0.0) if dev_m.get("total_return_pct") is not None else None
    dev_sr = float(dev_m.get("sharpe_ratio") or 0.0) if dev_m.get("sharpe_ratio") is not None else None
    dev_stress_2x = float(dev_sm.get("total_return_pct") or 0.0) if dev_sm.get("total_return_pct") is not None else None

    # Step 5: Dev Purged Walk-Forward & CPCV PBO
    wfo = _run_dev_wfo_for_instance(
        symbol=symbol,
        dev_bars=dev_bars,
        strategy_instance=strat,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )
    dev_wfo_sharpe = wfo.get("avg_oos_sharpe")
    dev_pbo, cpcv_trials = _run_dev_cpcv_pbo_for_expression(
        symbol=symbol,
        dev_bars=dev_bars,
        expression=expr,
        entry_z=entry_z,
        exit_z=exit_z,
        norm_window=norm_win,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )

    if dev_trades < 12:
        failure_reasons.append("DEV_INSUFFICIENT_TRADES")
    if dev_wfo_sharpe is None or float(dev_wfo_sharpe) < float(thresholds["min_oos_sharpe"]) * 0.70:
        failure_reasons.append("DEV_WFO_SHARPE_TOO_LOW")
    if dev_stress_2x is None or float(dev_stress_2x) <= float(thresholds["min_stress_2x_return_pct"]):
        failure_reasons.append("DEV_2X_STRESS_NEGATIVE")
    if dev_pbo is None or float(dev_pbo) > float(thresholds["max_pbo"]):
        failure_reasons.append("DEV_CPCV_PBO_TOO_HIGH")

    dev_passed = len(failure_reasons) == 0

    # Permanently log EVERY exploration trial (including CPCV variant count) to append-only `strategy_experiments`!
    exp_rec = record_experiment_trial(
        strategy_id=RD_STRATEGY_LEDGER_ID,
        experiment_type="RD_DEV_EXPLORE",
        symbol=symbol,
        timeframe=interval,
        params={"expression": expr, "entry_z": entry_z, "exit_z": exit_z, "norm_window": norm_win},
        trial_count_added=max(1, cpcv_trials),
        net_return_pct=dev_ret,
        oos_return_pct=wfo.get("avg_oos_return_pct"),
        sharpe_ratio=dev_sr,
        oos_sharpe_ratio=dev_wfo_sharpe,
        pbo=dev_pbo,
        max_drawdown_pct=dev_m.get("max_drawdown_pct"),
        trade_count=dev_trades,
        status="PASS" if dev_passed else "ELIMINATED",
        failure_reasons=failure_reasons,
        summary={"dev_rank_ic": dev_rank_ic, "dev_stress_2x_return_pct": dev_stress_2x, "lookahead_flips": flips},
    )

    if dev_passed:
        fb = (
            f"开发集筛选通过（0 泄漏，未触碰密封保留集）：WFO Sharpe {dev_wfo_sharpe:.2f}、"
            f"CPCV PBO {dev_pbo * 100:.1f}%、2x 成本净收益 {dev_stress_2x:+.2f}%、成交 {dev_trades} 笔。"
        )
    else:
        fb = (
            f"开发集诚实淘汰（未消耗密封保留集额度）：失败项 {', '.join(failure_reasons)}；"
            f"WFO Sharpe={dev_wfo_sharpe if dev_wfo_sharpe is not None else '—'}、"
            f"PBO={(f'{dev_pbo * 100:.1f}%' if dev_pbo is not None else '—')}、"
            f"2x 摩擦={(f'{dev_stress_2x:+.2f}%' if dev_stress_2x is not None else '—')}。"
        )

    return {
        "sandbox_passed": True,
        "sandbox_error": None,
        "lookahead_flips": flips,
        "dev_rank_ic": dev_rank_ic,
        "dev_wfo_sharpe": dev_wfo_sharpe,
        "dev_pbo": dev_pbo,
        "dev_stress_2x_return_pct": dev_stress_2x,
        "dev_trade_count": dev_trades,
        "dev_wfo_trades": int(wfo.get("total_oos_trades") or 0),
        "dev_passed": dev_passed,
        "verdict": "DEV_QUALIFIED" if dev_passed else "ELIMINATED_DEV",
        "failure_reasons": failure_reasons,
        "feedback_zh": fb,
        "experiment_uid": exp_rec["experiment_uid"],
        "strategy_instance": strat,
    }


def _evaluate_on_sealed_holdout_vault(
    *,
    symbol: str,
    market: str,
    dev_bars: List[Dict[str, Any]],
    holdout_bars: List[Dict[str, Any]],
    strat: SandboxFactorStrategy,
    dev_eval: Mapping[str, Any],
    thresholds: Mapping[str, Any],
    interval: str = "1d",
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.07,
    take_profit_pct: Optional[float] = 0.18,
) -> Dict[str, Any]:
    """Single-shot Sealed Holdout Vault audit using immutable M1 thresholds & cumulative N_trials DSR."""
    ppy = periods_per_year_for(market, interval)
    rf = risk_free_rate_for(market)
    warmup = dev_bars[-150:]

    ho_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=holdout_bars,
        warmup_bars=warmup,
        strategy_id=RD_STRATEGY_LEDGER_ID,
        strategy_instance=strat,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        closed_bars_only=False,
        fill_mode="next_open",
        realistic_costs=True,
    )
    ho_stress = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=holdout_bars,
        warmup_bars=warmup,
        strategy_id=RD_STRATEGY_LEDGER_ID,
        strategy_instance=strat,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        closed_bars_only=False,
        fill_mode="next_open",
        realistic_costs=True,
        cost_multiplier=2.0,
        max_bar_volume_pct=0.02,
    )
    ho_m = ho_bt.get("metrics") or {}
    ho_sm = ho_stress.get("metrics") or {}
    ho_ret = float(ho_m.get("total_return_pct") or 0.0)
    ho_sharpe = float(ho_m.get("sharpe_ratio") or 0.0) if ho_m.get("sharpe_ratio") is not None else 0.0
    ho_trades = int(ho_m.get("trade_count") or 0)
    ho_stress_2x = float(ho_sm.get("total_return_pct") or 0.0)

    # Full-sample DSR penalized by TRUE cumulative RD exploration N_trials (never deflated!)
    cum_trials = max(1, get_cumulative_trials(RD_STRATEGY_LEDGER_ID) + 1)
    eq_ho = np.asarray([float(p["equity"]) for p in (ho_bt.get("equity_curve") or [])], dtype=np.float64)
    rets_ho = np.diff(eq_ho) / np.maximum(eq_ho[:-1], 1e-9) if len(eq_ho) >= 25 else np.zeros(0)
    dsr_res = (
        compute_deflated_sharpe_ratio(rets_ho, periods_per_year=ppy, risk_free_rate=rf, n_trials=cum_trials)
        if len(rets_ho) >= 25
        else {}
    )
    dsr_pct = round(float((dsr_res or {}).get("dsr_pct") or 0.0), 2)
    boot_res = run_stationary_block_bootstrap(
        equity_curve=ho_bt.get("equity_curve") or [],
        periods_per_year=ppy,
        risk_free_rate=rf,
        avg_block_len=8,
        n_sims=600,
        seed=42,
    )
    prob_pos_sr = float(boot_res.get("prob_positive_sharpe_pct") or 0.0)

    if interval == "60m":
        min_oos_trades = int(thresholds.get("min_oos_trades_60m", 30))
    elif interval == "4h":
        min_oos_trades = int(thresholds.get("min_oos_trades_4h", 25))
    else:
        min_oos_trades = int(thresholds.get("min_oos_trades_1d", 20))
    combined_oos_trades = ho_trades + int(dev_eval.get("dev_wfo_trades") or 0)
    pbo_val = dev_eval.get("dev_pbo")

    failures: List[str] = []
    if ho_ret <= 0.0 or ho_sharpe < float(thresholds["min_oos_sharpe"]):
        failures.append("HOLDOUT_OOS_SHARPE_FAILED")
    if combined_oos_trades < min_oos_trades:
        failures.append("HOLDOUT_INSUFFICIENT_OOS_TRADES")
    if ho_stress_2x <= float(thresholds["min_stress_2x_return_pct"]):
        failures.append("HOLDOUT_2X_COST_STRESS_FAILED")
    if dsr_pct < float(thresholds["min_dsr_pct"]):
        failures.append("HOLDOUT_DSR_BELOW_THRESHOLD")
    if pbo_val is None or float(pbo_val) > float(thresholds["max_pbo"]):
        failures.append("HOLDOUT_PBO_TOO_HIGH")
    if prob_pos_sr < 70.0:
        failures.append("HOLDOUT_BOOTSTRAP_FRAGILE")

    passed = len(failures) == 0

    exp_rec = record_experiment_trial(
        strategy_id=RD_STRATEGY_LEDGER_ID,
        experiment_type="RD_SEALED_HOLDOUT",
        symbol=symbol,
        timeframe=interval,
        params=dict(strat.params),
        trial_count_added=1,
        net_return_pct=ho_ret,
        oos_return_pct=ho_ret,
        sharpe_ratio=ho_sharpe,
        oos_sharpe_ratio=ho_sharpe,
        dsr_pct=dsr_pct,
        pbo=pbo_val,
        max_drawdown_pct=ho_m.get("max_drawdown_pct"),
        trade_count=combined_oos_trades,
        status="PASS" if passed else "ELIMINATED",
        failure_reasons=failures,
        summary={
            "holdout_stress_2x_return_pct": ho_stress_2x,
            "cumulative_trials_n": cum_trials,
            "bootstrap_prob_pos_sharpe_pct": prob_pos_sr,
        },
    )

    return {
        "holdout_unlocked": True,
        "holdout_oos_return_pct": round(ho_ret, 2),
        "holdout_oos_sharpe": round(ho_sharpe, 2),
        "holdout_dsr_pct": dsr_pct,
        "holdout_pbo": pbo_val,
        "holdout_stress_2x_return_pct": round(ho_stress_2x, 2),
        "holdout_trade_count": combined_oos_trades,
        "holdout_passed": passed,
        "cumulative_trials_n": cum_trials,
        "bootstrap_prob_pos_sharpe_pct": round(prob_pos_sr, 1),
        "failure_reasons": failures,
        "verdict": "PROMOTED_TO_SHADOW_CANDIDATE" if passed else "ELIMINATED_HOLDOUT",
        "lifecycle_cap": "VALIDATED_CANDIDATE" if passed else "RESEARCH",
        "experiment_uid": exp_rec["experiment_uid"],
        "feedback_zh": (
            f"密封保留集单次验真通过（N={cum_trials} 下 DSR={dsr_pct:.1f}%、OOS Sharpe={ho_sharpe:.2f}、2x摩擦 {ho_stress_2x:+.2f}%）；"
            f"仅晋级为研究影子候选（严禁 AI 自动开启实盘，须经 ≥14 天影子盘与人工签署）。"
            if passed
            else f"密封保留集诚实淘汰（1 次额度已耗尽，禁止继续对保留集调参）：失败项 {', '.join(failures)}；"
            f"OOS Sharpe={ho_sharpe:.2f}、DSR(N={cum_trials})={dsr_pct:.1f}%、2x 摩擦 {ho_stress_2x:+.2f}%。"
        ),
    }


# =============================================================================
# 3. Controlled RD-Agent Research Loop Orchestrator & Serialization
# =============================================================================


def serialize_rd_session(row: RDResearchSession) -> Dict[str, Any]:
    return {
        "id": row.id,
        "session_uid": row.session_uid,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "mode": row.mode,
        "market_regime_snapshot": row.market_regime_snapshot,
        "max_iterations": row.max_iterations,
        "holdout_budget": row.holdout_budget,
        "holdout_unlocks_used": row.holdout_unlocks_used,
        "holdout_vault_exhausted": int(row.holdout_unlocks_used or 0) >= int(row.holdout_budget or 1),
        "frozen_thresholds": _parse_json(row.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS),
        "candidates_generated": row.candidates_generated,
        "candidates_sandbox_rejected": row.candidates_sandbox_rejected,
        "candidates_passed_dev": row.candidates_passed_dev,
        "candidates_passed_holdout": row.candidates_passed_holdout,
        "candidates_eliminated": row.candidates_eliminated,
        "status": row.status,
        "summary_zh": row.summary_zh,
        "created_at": _iso_utc(row.created_at),
    }


def serialize_rd_hypothesis(row: RDHypothesis) -> Dict[str, Any]:
    return {
        "id": row.id,
        "session_id": row.session_id,
        "iteration": row.iteration,
        "hypothesis_uid": row.hypothesis_uid,
        "proposer_source": row.proposer_source,
        "family": row.family,
        "title_zh": row.title_zh,
        "economic_rationale": row.economic_rationale,
        "invalidation_conditions": row.invalidation_conditions,
        "expression": row.expression,
        "entry_z": row.entry_z,
        "exit_z": row.exit_z,
        "norm_window": row.norm_window,
        "applicable_markets": _parse_json(row.applicable_markets_json, []),
        "sandbox_passed": bool(row.sandbox_passed),
        "sandbox_error": row.sandbox_error,
        "lookahead_flips": int(row.lookahead_flips or 0),
        "dev_rank_ic": row.dev_rank_ic,
        "dev_wfo_sharpe": row.dev_wfo_sharpe,
        "dev_pbo": row.dev_pbo,
        "dev_stress_2x_return_pct": row.dev_stress_2x_return_pct,
        "dev_trade_count": int(row.dev_trade_count or 0),
        "dev_passed": bool(row.dev_passed),
        "holdout_unlocked": bool(row.holdout_unlocked),
        "holdout_oos_return_pct": row.holdout_oos_return_pct,
        "holdout_oos_sharpe": row.holdout_oos_sharpe,
        "holdout_dsr_pct": row.holdout_dsr_pct,
        "holdout_pbo": row.holdout_pbo,
        "holdout_stress_2x_return_pct": row.holdout_stress_2x_return_pct,
        "holdout_trade_count": int(row.holdout_trade_count or 0),
        "holdout_passed": bool(row.holdout_passed),
        "verdict": row.verdict,
        "lifecycle_cap": row.lifecycle_cap,
        "can_trade_live": False,  # Hard invariant: RD-Agent NEVER grants live capital approval
        "feedback_zh": row.feedback_zh,
        "failure_reasons": _parse_json(row.failure_reasons_json, []),
        "experiment_uid": row.experiment_uid,
        "created_at": _iso_utc(row.created_at),
    }


def run_controlled_rd_discovery(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    interval: str = "1d",
    max_iterations: int = 4,
    holdout_budget: int = 1,
    use_llm: bool = False,
    custom_hypotheses: Optional[Sequence[Mapping[str, Any]]] = None,
    custom_thresholds: Optional[Mapping[str, Any]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.07,
    take_profit_pct: Optional[float] = 0.18,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Execute one controlled RD-Agent discovery session with Sealed Holdout Vault isolation.

    ``closed_bars_now_utc`` only exists so tests can pin the market clock; the closed-bar
    set itself always comes from the single contract in ``backtest.closed_bars``.
    """
    ensure_strategy_tables()
    thresholds = enforce_immutable_thresholds(custom_thresholds)

    # Hard cap holdout_budget to [0, 1] in automated sessions so AI cannot repeatedly probe Holdout!
    clean_holdout_budget = max(0, min(1, int(holdout_budget)))
    clean_iters = max(1, min(8, int(max_iterations)))

    from data_gateway.bar_contract import audit_bars
    from quant_core.markets import normalize_interval_token, to_contract_interval

    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    mkt = normalize_market_code(canon_sym, ident.get("market"))
    tf = normalize_interval_token(interval)
    if tf not in {"1d", "4h", "60m"}:
        raise ValueError(f"受控 RD-Agent 暂不支持周期 {interval!r}（规范化为 {tf}），当前仅支持 1d / 4h / 60m。")
    ppy = periods_per_year_for(mkt, tf)

    # Single closed-bar contract (`backtest.closed_bars`), no drop-last fallback.
    from backtest.closed_bars import select_closed_bars

    raw_list = [dict(b) for b in (bars or ()) if isinstance(b, Mapping)]
    closed_bars = select_closed_bars(
        raw_list, symbol=canon_sym, interval=tf, now_utc=closed_bars_now_utc
    )

    audit = audit_bars(
        closed_bars,
        interval=to_contract_interval(tf),
        symbol=canon_sym,
        market=ident.get("market") or "",
        require_closed_flag=False,
    )
    mismatch = [
        i for i in (audit.get("issues") or [])
        if i.get("severity") == "error" and i.get("code") == "INTERVAL_MISMATCH"
    ]
    if mismatch:
        raise ValueError(f"输入 K 线与请求周期 {tf} 不匹配：{mismatch[0]['detail']}")

    min_rd_bars = 320 if tf == "60m" else (240 if tf == "4h" else 220)
    if len(closed_bars) < min_rd_bars:
        raise ValueError(
            f"标的 {canon_sym} 有效闭合 {tf} K 线不足（{len(closed_bars)} < {min_rd_bars}），无法严格划分 75% 开发集与 25% 密封保留集。"
        )

    split_idx = max(160, int(len(closed_bars) * 0.75))
    dev_bars = closed_bars[:split_idx]
    holdout_bars = closed_bars[split_idx:]
    dev_regime = _detect_dev_regime(dev_bars, ppy)

    # Load previously tested expressions on this symbol so Proposer avoids duplicates & learns from failures
    past_exprs: set[str] = set()
    past_feedback: List[str] = []
    with SessionLocal() as db:
        prev_rows = (
            db.query(RDHypothesis)
            .join(RDResearchSession, RDResearchSession.id == RDHypothesis.session_id)
            .filter(RDResearchSession.symbol == canon_sym)
            .order_by(RDHypothesis.id.desc())
            .limit(20)
            .all()
        )
        for pr in prev_rows:
            past_exprs.add(pr.expression.strip())
            if pr.feedback_zh:
                past_feedback.append(f"{pr.title_zh}: {pr.verdict} ({pr.feedback_zh[:90]})")

    # Assemble candidate hypothesis queue (custom -> optional LLM -> regime-matched deterministic bank)
    queue: List[Dict[str, Any]] = []
    llm_used = False
    if custom_hypotheses:
        for idx, ch in enumerate(custom_hypotheses[:clean_iters]):
            queue.append(
                {
                    "proposer_source": str(ch.get("proposer_source") or "USER_CUSTOM"),
                    "family": str(ch.get("family") or "CUSTOM_HYPOTHESIS")[:64],
                    "title_zh": str(ch.get("title_zh") or f"自定义经济假设 #{idx + 1}")[:180],
                    "economic_rationale": str(ch.get("economic_rationale") or "人工提交的因果因子假设"),
                    "invalidation_conditions": str(ch.get("invalidation_conditions") or "样本外扣费夏普衰减或 2x 成本转负"),
                    "expression": str(ch.get("expression") or "").strip(),
                    "entry_z": float(ch.get("entry_z", 0.55)),
                    "exit_z": float(ch.get("exit_z", -0.15)),
                    "norm_window": int(ch.get("norm_window", 20)),
                    "markets": list(ch.get("applicable_markets") or ["CN", "HK", "US", "CRYPTO"]),
                }
            )
    else:
        if use_llm:
            llm_cand = _propose_llm_hypothesis(
                symbol=canon_sym,
                market=mkt,
                dev_regime=dev_regime,
                past_feedback=past_feedback,
            )
            if llm_cand is not None:
                queue.append(llm_cand)
                llm_used = True

        # Prioritize fresh hypotheses matching dev_regime & market
        regime_prefix = dev_regime.split("_")[0]
        ranked_bank = sorted(
            [h for h in ECONOMIC_HYPOTHESIS_BANK if mkt in h["markets"]],
            key=lambda h: (
                0 if h["expression"].strip() not in past_exprs else 1,
                0 if (regime_prefix in h["regime_fit"]) else 1,
            ),
        )
        for h in ranked_bank:
            if len(queue) >= clean_iters:
                break
            queue.append({"proposer_source": "RULE_ENGINE", **h})

    session_uid = f"RD-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        sess = RDResearchSession(
            session_uid=session_uid,
            symbol=canon_sym,
            market=mkt,
            timeframe=tf,
            mode="LLM_HYBRID" if llm_used else "DETERMINISTIC_RULES",
            market_regime_snapshot=dev_regime,
            max_iterations=len(queue),
            holdout_budget=clean_holdout_budget,
            holdout_unlocks_used=0,
            frozen_thresholds_json=json.dumps(thresholds, sort_keys=True),
            status="RUNNING",
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)
        session_id = sess.id

    # Phase 1: Explore strictly inside `dev_bars` (ZERO Sealed Holdout access!)
    dev_evaluated: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    sandbox_rejected_cnt = 0
    dev_passed_cnt = 0

    for it_idx, cand in enumerate(queue, start=1):
        ev = _evaluate_hypothesis_on_dev(
            symbol=canon_sym,
            market=mkt,
            dev_bars=dev_bars,
            candidate=cand,
            thresholds=thresholds,
            interval=tf,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
        )
        if not ev["sandbox_passed"]:
            sandbox_rejected_cnt += 1
        if ev["dev_passed"]:
            dev_passed_cnt += 1
        dev_evaluated.append((cand, ev))

    # Phase 2: Rank Dev-Qualified candidates strictly by Dev-only score and unlock Sealed Holdout at most `holdout_budget` time
    qualified_indices = [
        idx
        for idx, (_, ev) in enumerate(dev_evaluated)
        if ev["dev_passed"] and ev.get("strategy_instance") is not None
    ]
    qualified_indices.sort(
        key=lambda idx: (
            float(dev_evaluated[idx][1].get("dev_wfo_sharpe") or -99.0)
            - 0.5 * float(dev_evaluated[idx][1].get("dev_pbo") or 1.0)
        ),
        reverse=True,
    )

    unlocks_used = 0
    holdout_passed_cnt = 0
    holdout_outcomes: Dict[int, Dict[str, Any]] = {}

    for rank_pos, q_idx in enumerate(qualified_indices):
        if unlocks_used < clean_holdout_budget:
            cand, ev = dev_evaluated[q_idx]
            ho_res = _evaluate_on_sealed_holdout_vault(
                symbol=canon_sym,
                market=mkt,
                dev_bars=dev_bars,
                holdout_bars=holdout_bars,
                strat=ev["strategy_instance"],
                dev_eval=ev,
                thresholds=thresholds,
                interval=tf,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
            )
            unlocks_used += 1
            if ho_res["holdout_passed"]:
                holdout_passed_cnt += 1
            holdout_outcomes[q_idx] = ho_res
        else:
            # Holdout vault budget exhausted: strictly block additional holdout peeks!
            holdout_outcomes[q_idx] = {
                "holdout_unlocked": False,
                "holdout_passed": False,
                "verdict": "HOLDOUT_BUDGET_BLOCKED",
                "lifecycle_cap": "RESEARCH",
                "failure_reasons": ["SEALED_HOLDOUT_BUDGET_EXHAUSTED"],
                "feedback_zh": (
                    f"密封保留集单次拆封额度（{clean_holdout_budget}/{clean_holdout_budget}）已由开发集第一名占用，"
                    "为杜绝 AI 反复试探最终测试集，已硬拦截本次拆封请求。"
                ),
            }

    # Phase 3: Persist complete append-only knowledge trace (passed + eliminated + rejected + budget-blocked)
    saved_hyps: List[Dict[str, Any]] = []
    eliminated_cnt = 0

    with SessionLocal() as db:
        for idx, (cand, ev) in enumerate(dev_evaluated):
            ho = holdout_outcomes.get(idx) or {}
            verdict = ho.get("verdict") or ev["verdict"]
            lifecycle_cap = ho.get("lifecycle_cap") or "RESEARCH"
            if verdict != "PROMOTED_TO_SHADOW_CANDIDATE":
                eliminated_cnt += 1
            combined_failures = list(ev.get("failure_reasons") or [])
            for fr in ho.get("failure_reasons") or []:
                if fr not in combined_failures:
                    combined_failures.append(fr)

            row = RDHypothesis(
                session_id=session_id,
                iteration=idx + 1,
                hypothesis_uid=f"HYP-{session_id}-{idx + 1}-{uuid.uuid4().hex[:4]}",
                proposer_source=str(cand.get("proposer_source") or "RULE_ENGINE"),
                family=str(cand.get("family") or "ALPHA_FACTOR"),
                title_zh=str(cand.get("title_zh") or f"候选假设 #{idx + 1}"),
                economic_rationale=str(cand.get("economic_rationale") or ""),
                invalidation_conditions=str(cand.get("invalidation_conditions") or ""),
                expression=str(cand.get("expression") or ""),
                entry_z=float(cand.get("entry_z", 0.55)),
                exit_z=float(cand.get("exit_z", -0.15)),
                norm_window=int(cand.get("norm_window", 20)),
                applicable_markets_json=json.dumps(list(cand.get("markets") or ["CN", "HK", "US", "CRYPTO"])),
                sandbox_passed=bool(ev["sandbox_passed"]),
                sandbox_error=ev.get("sandbox_error"),
                lookahead_flips=int(ev.get("lookahead_flips") or 0),
                dev_rank_ic=ev.get("dev_rank_ic"),
                dev_wfo_sharpe=ev.get("dev_wfo_sharpe"),
                dev_pbo=ev.get("dev_pbo"),
                dev_stress_2x_return_pct=ev.get("dev_stress_2x_return_pct"),
                dev_trade_count=int(ev.get("dev_trade_count") or 0),
                dev_passed=bool(ev.get("dev_passed")),
                holdout_unlocked=bool(ho.get("holdout_unlocked", False)),
                holdout_oos_return_pct=ho.get("holdout_oos_return_pct"),
                holdout_oos_sharpe=ho.get("holdout_oos_sharpe"),
                holdout_dsr_pct=ho.get("holdout_dsr_pct"),
                holdout_pbo=ho.get("holdout_pbo"),
                holdout_stress_2x_return_pct=ho.get("holdout_stress_2x_return_pct"),
                holdout_trade_count=int(ho.get("holdout_trade_count") or 0),
                holdout_passed=bool(ho.get("holdout_passed", False)),
                verdict=verdict,
                lifecycle_cap=lifecycle_cap,
                feedback_zh=ho.get("feedback_zh") or ev["feedback_zh"],
                failure_reasons_json=json.dumps(combined_failures, ensure_ascii=False),
                experiment_uid=ho.get("experiment_uid") or ev.get("experiment_uid"),
            )
            db.add(row)
            db.flush()
            saved_hyps.append(serialize_rd_hypothesis(row))

        sess_row = db.query(RDResearchSession).filter_by(id=session_id).first()
        sess_row.holdout_unlocks_used = unlocks_used
        sess_row.candidates_generated = len(dev_evaluated)
        sess_row.candidates_sandbox_rejected = sandbox_rejected_cnt
        sess_row.candidates_passed_dev = dev_passed_cnt
        sess_row.candidates_passed_holdout = holdout_passed_cnt
        sess_row.candidates_eliminated = eliminated_cnt
        sess_row.status = "COMPLETED" if holdout_passed_cnt > 0 else "NO_WINNER"
        sess_row.summary_zh = (
            f"受控 RD-Agent 自动研发完成（{canon_sym} · 体制 {dev_regime}）：共生成 {len(dev_evaluated)} 个经济假设，"
            f"AST 沙箱拦截 {sandbox_rejected_cnt} 个，开发集通过 {dev_passed_cnt} 个，"
            f"密封保留集单次验真消耗 {unlocks_used}/{clean_holdout_budget} 次 -> 胜出晋级影子候选 {holdout_passed_cnt} 个，"
            f"诚实淘汰 {eliminated_cnt} 个（全部试错已永久写入不可删改账本，AI 严禁修改冻结门槛或直开实盘）。"
        )
        db.commit()
        db.refresh(sess_row)
        session_out = serialize_rd_session(sess_row)

    return {
        "session": session_out,
        "hypotheses": saved_hyps,
        "cumulative_rd_trials": get_cumulative_trials(RD_STRATEGY_LEDGER_ID),
        "governance_guarantees": {
            "thresholds_immutable": True,
            "holdout_budget_enforced": True,
            "failed_trials_archived": True,
            "live_trading_blocked_for_ai": True,
        },
    }


def evaluate_single_rd_expression(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    expression: str,
    interval: str = "1d",
    title_zh: str = "自定义因果因子假设",
    economic_rationale: str = "手动提交的因果表达式在 AST 白名单沙箱与开发集内快速验真",
    entry_z: float = 0.55,
    exit_z: float = -0.15,
    norm_window: int = 20,
    unlock_holdout: bool = False,
    custom_thresholds: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate a single custom causal expression safely through the AST sandbox and RD-Agent ledger."""
    return run_controlled_rd_discovery(
        symbol=symbol,
        bars=bars,
        interval=interval,
        max_iterations=1,
        holdout_budget=1 if unlock_holdout else 0,
        use_llm=False,
        custom_thresholds=custom_thresholds,
        custom_hypotheses=[
            {
                "proposer_source": "USER_CUSTOM",
                "family": "CUSTOM_EXPRESSION",
                "title_zh": title_zh,
                "economic_rationale": economic_rationale,
                "expression": expression,
                "entry_z": entry_z,
                "exit_z": exit_z,
                "norm_window": norm_window,
            }
        ],
    )


def get_rd_agent_overview(limit_sessions: int = 12, limit_hypotheses: int = 30) -> Dict[str, Any]:
    """Return persistent RD-Agent research sessions, hypothesis archive & governance stats."""
    ensure_strategy_tables()
    with SessionLocal() as db:
        sessions = (
            db.query(RDResearchSession)
            .order_by(RDResearchSession.created_at.desc(), RDResearchSession.id.desc())
            .limit(max(1, min(limit_sessions, 50)))
            .all()
        )
        hypotheses = (
            db.query(RDHypothesis)
            .order_by(RDHypothesis.created_at.desc(), RDHypothesis.id.desc())
            .limit(max(1, min(limit_hypotheses, 100)))
            .all()
        )
        total_sessions = db.query(RDResearchSession).count()
        total_hyps = db.query(RDHypothesis).count()
        promoted_cnt = db.query(RDHypothesis).filter(RDHypothesis.verdict == "PROMOTED_TO_SHADOW_CANDIDATE").count()
        sandbox_rej_cnt = db.query(RDHypothesis).filter(RDHypothesis.verdict == "SANDBOX_REJECTED").count()
        budget_blk_cnt = db.query(RDHypothesis).filter(RDHypothesis.verdict == "HOLDOUT_BUDGET_BLOCKED").count()
        eliminated_cnt = db.query(RDHypothesis).filter(
            RDHypothesis.verdict.in_(["ELIMINATED_DEV", "ELIMINATED_HOLDOUT", "SANDBOX_REJECTED"])
        ).count()

    return {
        "append_only": True,
        "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
        "sandbox_spec": get_sandbox_specification(),
        "counts": {
            "total_sessions": total_sessions,
            "total_hypotheses": total_hyps,
            "promoted_shadow_candidates": promoted_cnt,
            "eliminated_or_rejected": eliminated_cnt,
            "sandbox_rejected": sandbox_rej_cnt,
            "holdout_budget_blocked": budget_blk_cnt,
            "cumulative_rd_trials": get_cumulative_trials(RD_STRATEGY_LEDGER_ID),
        },
        "sessions": [serialize_rd_session(s) for s in sessions],
        "hypotheses": [serialize_rd_hypothesis(h) for h in hypotheses],
    }
