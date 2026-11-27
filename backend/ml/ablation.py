"""Purged Out-of-Sample Orderflow Feature Ablation Experiment (`v3.7` PR-B).

Head-to-head scientific evaluation comparing:
- **Baseline Model (`24F`)**: 24 technical + cross-asset + macro features (`FEATURE_COLS`)
- **Orderflow-Augmented Model (`28F`)**: `24F` + 4 strictly causal OHLCV `BAR_PROXY` orderflow features
  (`of_clv_delta_z_20d`, `of_cvd_drift_z_5d`, `of_absorption_10d`, `of_vol_imbalance_5d`)

Invariants:
1. Strict Purged Chronological Split (`horizon + 1` trading-day embargo between IS and OOS).
2. Identical LightGBM + Platt Sigmoid calibration hyperparameters and random seed (`42`).
3. Honest Promotion Gate: promotes `28F` (`PROMOTE_28F`) ONLY if OOS `brier_delta <= 0.0` AND
   `auc_delta >= +0.003`; otherwise keeps `24F` (`KEEP_24F`) and reports exact OOS delta.
4. Explicit Orderflow Feature Provenance (`delta_source = "BAR_PROXY"`, `fidelity = "55%–70%"`).
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score

from data_gateway.symbols import resolve_symbol_identity
from ml.panel_builder import (
    AUGMENTED_FEATURE_COLS,
    FEATURE_COLS,
    ORDERFLOW_FEATURE_COLS,
    build_causal_feature_panel,
)
from ml.predictor_5y import (
    SECTOR_HINTS,
    _fit_calibrated_lgbm,
    _predict_prob,
    _purged_chronological_split,
)
from ml.triple_barrier import apply_triple_barrier_labeling
from storage.parquet_lake import normalize_bars_to_panel_df
from storage.r2_client import r2_client

logger = logging.getLogger(__name__)

ABLATION_SNAPSHOT_KEY = "predictions/orderflow_ablation_v37.json"
DEFAULT_ABLATION_UNIVERSE = ["NVDA", "AAPL", "MSFT", "AMZN", "META", "QQQ", "SPY", "0700.HK", "600519.SH", "BTC-USDT"]

ORDERFLOW_FEATURE_LABELS_ZH: Dict[str, str] = {
    "of_clv_delta_z_20d": "20日单根净 Delta Z-Score",
    "of_cvd_drift_z_5d": "5日累计 CVD 漂移 Z-Score",
    "of_absorption_10d": "10日价量背离吸收强度",
    "of_vol_imbalance_5d": "5日主动买卖失衡度",
}


def _eval_oos_metrics(y_true: np.ndarray, probs: np.ndarray) -> Dict[str, Optional[float]]:
    if len(y_true) < 10:
        return {"roc_auc": None, "brier_score": None, "top_quantile_hit_rate": None}
    brier = float(brier_score_loss(y_true, probs))
    auc: Optional[float] = None
    if len(np.unique(y_true)) >= 2:
        try:
            auc = float(roc_auc_score(y_true, probs))
        except Exception:
            auc = None
    q80 = float(np.percentile(probs, 80))
    top_mask = probs >= q80
    top_hit = float(np.mean(y_true[top_mask])) if np.any(top_mask) else float(np.mean(y_true))
    return {
        "roc_auc": round(auc, 4) if auc is not None and math.isfinite(auc) else None,
        "brier_score": round(brier, 4) if math.isfinite(brier) else None,
        "top_quantile_hit_rate": round(top_hit, 4) if math.isfinite(top_hit) else None,
    }


def run_orderflow_ablation_experiment(
    *,
    symbols: Optional[Sequence[str]] = None,
    period: str = "2y",
    horizon: int = 10,
    bars_by_symbol: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    persist_snapshot: bool = True,
) -> Dict[str, Any]:
    """Run purged OOS ablation (`24F` Baseline vs `28F` Orderflow-Augmented) on multi-market panel."""
    target_syms = list(dict.fromkeys(symbols or DEFAULT_ABLATION_UNIVERSE))
    panel_parts: List[pd.DataFrame] = []

    if bars_by_symbol is not None:
        raw_map = bars_by_symbol
    else:
        from data_gateway.gateway import gateway

        raw_map = {}
        fetch_list = list(dict.fromkeys([*target_syms, "SPY", "^VIX", "^VIX3M"]))
        for sym in fetch_list:
            try:
                b = gateway.get_historical_bars(sym, period=period) or []
                if b:
                    raw_map[sym] = b
            except Exception:
                continue

    raw_panel = normalize_bars_to_panel_df(raw_map, sector_map=SECTOR_HINTS)
    if raw_panel.empty:
        return {
            "available": False,
            "decision": "INSUFFICIENT_DATA",
            "verdict_label_zh": "历史面板数据不足，暂未生成订单流特征消融记分卡。",
            "embargo_days": int(horizon) + 1,
            "delta_source": "BAR_PROXY",
            "fidelity_pct_range": "55%–70%",
        }

    feat_28 = build_causal_feature_panel(raw_panel, include_orderflow=True)
    if len(feat_28) < 60:
        return {
            "available": False,
            "decision": "INSUFFICIENT_DATA",
            "verdict_label_zh": f"有效因果特征样本不足（{len(feat_28)} 行 < 60 行），暂无法执行隔离带消融检验。",
            "embargo_days": int(horizon) + 1,
            "delta_source": "BAR_PROXY",
            "fidelity_pct_range": "55%–70%",
        }

    labeled_all = apply_triple_barrier_labeling(feat_28, horizon=horizon)
    settled = labeled_all[(labeled_all["label_settled"] == True) & labeled_all["y_long"].notna()].copy()  # noqa: E712

    train_df, oos_df = _purged_chronological_split(settled, horizon=horizon)
    if len(train_df) < 40 or len(oos_df) < 15:
        return {
            "available": False,
            "decision": "INSUFFICIENT_OOS_ROWS",
            "verdict_label_zh": "扣除隔离带后样本外行数不足，暂不输出消融对比结论。",
            "embargo_days": int(horizon) + 1,
            "delta_source": "BAR_PROXY",
            "fidelity_pct_range": "55%–70%",
        }

    X_tr_24 = train_df[FEATURE_COLS].to_numpy(dtype=np.float32)
    X_oos_24 = oos_df[FEATURE_COLS].to_numpy(dtype=np.float32)
    X_tr_28 = train_df[AUGMENTED_FEATURE_COLS].to_numpy(dtype=np.float32)
    X_oos_28 = oos_df[AUGMENTED_FEATURE_COLS].to_numpy(dtype=np.float32)

    y_tr_up = train_df["y_long"].astype(int).to_numpy()
    y_oos_up = oos_df["y_long"].astype(int).to_numpy()

    model_24, _ = _fit_calibrated_lgbm(X_tr_24, y_tr_up)
    model_28, imp_28 = _fit_calibrated_lgbm(X_tr_28, y_tr_up)

    probs_24 = _predict_prob(model_24, X_oos_24)
    probs_28 = _predict_prob(model_28, X_oos_28)

    m_base = _eval_oos_metrics(y_oos_up, probs_24)
    m_aug = _eval_oos_metrics(y_oos_up, probs_28)

    auc_delta = (
        round(float(m_aug["roc_auc"]) - float(m_base["roc_auc"]), 4)
        if (m_aug["roc_auc"] is not None and m_base["roc_auc"] is not None)
        else 0.0
    )
    brier_delta = (
        round(float(m_aug["brier_score"]) - float(m_base["brier_score"]), 4)
        if (m_aug["brier_score"] is not None and m_base["brier_score"] is not None)
        else 0.0
    )
    hit_delta = (
        round(float(m_aug["top_quantile_hit_rate"]) - float(m_base["top_quantile_hit_rate"]), 4)
        if (m_aug["top_quantile_hit_rate"] is not None and m_base["top_quantile_hit_rate"] is not None)
        else 0.0
    )

    # Feature importance breakdown across all 28 features
    imp_total = max(float(np.sum(imp_28)), 1e-9)
    ranked_indices = list(np.argsort(-imp_28))
    rank_lookup = {int(idx): rank + 1 for rank, idx in enumerate(ranked_indices)}

    orderflow_features_report: List[Dict[str, Any]] = []
    of_share_sum = 0.0
    for col in ORDERFLOW_FEATURE_COLS:
        col_idx = AUGMENTED_FEATURE_COLS.index(col)
        share_pct = round(float(imp_28[col_idx]) / imp_total * 100.0, 2)
        of_share_sum += share_pct
        orderflow_features_report.append(
            {
                "feature": col,
                "label_zh": ORDERFLOW_FEATURE_LABELS_ZH.get(col, col),
                "importance_share_pct": share_pct,
                "rank_of_28": rank_lookup.get(col_idx, 28),
            }
        )
    orderflow_features_report.sort(key=lambda r: r["rank_of_28"])

    promote = (
        m_aug["brier_score"] is not None
        and m_base["brier_score"] is not None
        and brier_delta <= 0.0
        and auc_delta >= 0.003
    )
    decision = "PROMOTE_28F" if promote else "KEEP_24F"
    if promote:
        verdict_zh = (
            f"通过样本外晋级门禁：28 维含订单流模型在 {horizon + 1} 日隔离带样本外实现 "
            f"AUC {auc_delta:+.4f} 提升且 Brier 误差下降 ({brier_delta:+.4f})，具备正边际信息增益。"
        )
    else:
        verdict_zh = (
            f"诚实保留 24 维基线主模型：当前 OHLCV 近似订单流特征在样本外 AUC 变化 {auc_delta:+.4f}、"
            f"Brier 变化 {brier_delta:+.4f}，未同时满足「AUC ≥ +0.003 且 Brier 不劣化」的严格晋级门槛。"
        )

    payload = {
        "available": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "horizon_days": int(horizon),
        "embargo_days": int(horizon) + 1,
        "train_rows": int(len(train_df)),
        "oos_rows": int(len(oos_df)),
        "symbols_count": int(settled["symbol"].nunique()),
        "delta_source": "BAR_PROXY",
        "delta_source_badge_zh": "OHLCV 收盘位置近似 (CLV)",
        "fidelity_pct_range": "55%–70%",
        "decision": decision,
        "verdict_label_zh": verdict_zh,
        "baseline_24f": {
            "feature_count": 24,
            **m_base,
        },
        "augmented_28f": {
            "feature_count": 28,
            **m_aug,
        },
        "deltas": {
            "roc_auc_delta": auc_delta,
            "brier_score_delta": brier_delta,
            "top_quantile_hit_rate_delta": hit_delta,
            "orderflow_total_importance_pct": round(of_share_sum, 2),
        },
        "orderflow_features": orderflow_features_report,
    }

    if persist_snapshot:
        try:
            r2_client.put_json(ABLATION_SNAPSHOT_KEY, payload)
        except Exception as exc:
            logger.debug("Skipping R2 save for ablation snapshot: %s", exc)

    return payload


def get_or_compute_orderflow_ablation(force_refresh: bool = False) -> Dict[str, Any]:
    """Serve cached ablation scorecard (`<20ms`) or compute on first request."""
    if not force_refresh:
        try:
            cached = r2_client.get_json(ABLATION_SNAPSHOT_KEY)
            if isinstance(cached, dict) and cached.get("available"):
                return cached
        except Exception:
            pass
    return run_orderflow_ablation_experiment(period="2y", horizon=10, persist_snapshot=True)
