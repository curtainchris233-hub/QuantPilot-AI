"""Posterior signal outcomes and strategy health monitoring."""

from __future__ import annotations

import math
from typing import Mapping

import pandas as pd

from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion

from .common import _parse_json


def _update_posterior_outcomes_for_deployment(
    db,
    dep: EngineDeployment,
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
) -> int:
    """Evaluate 1D / 5D / 20D forward returns from NEXT_OPEN entry for pending signals."""
    pending_sigs = (
        db.query(EngineFormalSignal)
        .filter(
            EngineFormalSignal.deployment_id == dep.id,
            EngineFormalSignal.outcome_status.in_(("PENDING_WINDOW", "PARTIAL")),
        )
        .all()
    )
    updated_count = 0
    for sig in pending_sigs:
        df = ohlcv_by_symbol.get(sig.symbol)
        if df is None or df.empty:
            continue
        future = df.loc[df.index > sig.bar_date]
        if future.empty:
            continue
        entry_px = float(future["open"].iloc[0])
        if not math.isfinite(entry_px) or entry_px <= 0:
            sig.outcome_status = "MISSING_DATA"
            updated_count += 1
            continue

        sig.entry_eval_price = entry_px
        sign = -1.0 if sig.action in ("EXIT", "REDUCE", "RISK_STOP") else 1.0

        if len(future) >= 1:
            c1 = float(future["close"].iloc[0])
            sig.ret_1d_pct = round(sign * ((c1 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "PARTIAL"
        if len(future) >= 5:
            c5 = float(future["close"].iloc[4])
            sig.ret_5d_pct = round(sign * ((c5 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "PARTIAL"
        if len(future) >= 20:
            win20 = future.iloc[:20]
            c20 = float(win20["close"].iloc[-1])
            hi20 = float(win20["high"].max())
            lo20 = float(win20["low"].min())
            sig.ret_20d_pct = round(sign * ((c20 / entry_px) - 1.0) * 100.0, 3)
            sig.mfe_20d_pct = round(((hi20 / entry_px) - 1.0) * 100.0, 3)
            sig.mae_20d_pct = round(((lo20 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "EVALUATED"
        updated_count += 1
    return updated_count


def _evaluate_guardian(
    dep: EngineDeployment,
    ver: EngineStrategyVersion,
    closed_trades_count: int,
) -> None:
    """Update Strategy Health Guardian (`HEALTHY -> WATCH -> PAUSED_BY_GUARDIAN`)."""
    if dep.guardian_state == "RETIRED":
        return

    dd = float(dep.max_drawdown_pct or 0.0)
    dd_limit = max(3.0, float(dep.max_allowed_dd_pct or 20.0))

    if dd >= dd_limit:
        dep.guardian_state = "PAUSED_BY_GUARDIAN"
        dep.status = "PAUSED"
        dep.guardian_reason_zh = (
            f"策略健康守护自动暂停：前向虚拟最大回撤达到 -{dd:.2f}%，触及预设风控红线 -{dd_limit:.1f}%，已阻断后续新增开仓信号。"
        )
        return

    oos_m = _parse_json(ver.metrics_oos_json, {})
    expected_oos_ret = float(oos_m.get("total_return_pct") or 0.0) if oos_m else 0.0
    fwd_ret = ((float(dep.current_equity) / max(1.0, float(dep.initial_capital))) - 1.0) * 100.0

    if dd >= dd_limit * 0.70:
        dep.guardian_state = "WATCH"
        dep.guardian_reason_zh = (
            f"重点观察预警：当前前向回撤 -{dd:.2f}% 已接近风控红线 -{dd_limit:.1f}% 的 70%，请留意组合暴露。"
        )
    elif closed_trades_count >= 5 and (expected_oos_ret - fwd_ret) >= 12.0 and fwd_ret < -3.0:
        dep.guardian_state = "WATCH"
        dep.guardian_reason_zh = (
            f"绩效偏离预警：前向累计收益 {fwd_ret:+.2f}% 明显弱于历史样本外参考（{expected_oos_ret:+.2f}%），建议复查市场环境是否切换。"
        )
    elif dep.guardian_state != "PAUSED_BY_GUARDIAN":
        dep.guardian_state = "HEALTHY"
        dep.guardian_reason_zh = f"运行健康：当前回撤 -{dd:.2f}%（红线 -{dd_limit:.1f}%），水位与账本一致。"
