"""5-Year Bidirectional Calibrated LightGBM Predictor (`backend/ml/predictor_5y.py`).

Architecture:
1. Offline / post-close training (`train_and_snapshot_5y_radar`):
   - Syncs 5Y multi-market bars into zstd `float32` Parquet (`parquet_lake` -> R2 or `r2_local`).
   - Builds the 24-feature strictly causal long panel (`panel_builder`).
   - Labels `NEXT_OPEN` triple-barrier targets (`triple_barrier`, `horizon=10`).
   - Splits chronologically with an explicit **Purged Embargo (`horizon + 1` dates)** between
     in-sample training and out-of-sample evaluation so zero forward label windows overlap!
   - Fits bidirectional `lightgbm.LGBMClassifier` + `sklearn.calibration.CalibratedClassifierCV`
     (`sigmoid` Platt calibration) and records honest OOS `roc_auc`, `brier_score`, and top-quantile hit rates.
   - Saves a compact JSON snapshot (`predictions/latest_radar_5y.json`) to R2 / `r2_local`.
2. Online `<50ms` serving (`get_radar_predictions` / `get_symbol_prediction`):
   - Reads the precomputed snapshot, re-anchors the 15D spacetime trajectory onto the latest live quote,
     and enforces Macro/Crash Regime safety annotations.
   - If a user requests a symbol not in the cached snapshot, computes a fast single-symbol causal
     inference + 15D spacetime projection without blocking on multi-symbol full-universe training.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from config import settings
from ml.panel_builder import FEATURE_COLS, build_causal_feature_panel
from ml.spacetime_15d import compute_15d_spacetime_projection, reanchor_projection_to_spot
from ml.triple_barrier import apply_triple_barrier_labeling
from storage.parquet_lake import DEFAULT_PANEL_KEY, ParquetLake, normalize_bars_to_panel_df, parquet_lake
from storage.r2_client import R2StorageClient, r2_client

logger = logging.getLogger(__name__)

RADAR_SNAPSHOT_KEY = "predictions/latest_radar_5y.json"
MODEL_VERSION = "lgbm_calibrated_5y_v3.5"

DEFAULT_RADAR_UNIVERSE: List[str] = [
    "NVDA",
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "META",
    "TSLA",
    "AMD",
    "AVGO",
    "SPY",
    "QQQ",
    "0700.HK",
    "600519.SH",
    "BTC-USDT",
]

SECTOR_HINTS: Dict[str, str] = {
    "NVDA": "AI_SEMI",
    "AMD": "AI_SEMI",
    "AVGO": "AI_SEMI",
    "TSM": "AI_SEMI",
    "AAPL": "MEGA_TECH",
    "MSFT": "MEGA_TECH",
    "GOOGL": "MEGA_TECH",
    "META": "MEGA_TECH",
    "AMZN": "CLOUD_RETAIL",
    "TSLA": "EV_ROBOTICS",
    "SPY": "BROAD_ETF",
    "QQQ": "BROAD_ETF",
    "0700.HK": "HK_TECH",
    "600519.SH": "CN_CORE",
    "BTC-USDT": "DIGITAL_ASSET",
    "BTC-USD": "DIGITAL_ASSET",
}


def _safe_float(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def compute_expected_calibration_error(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    n_bins: int = 10,
) -> Optional[float]:
    """Compute Expected Calibration Error (ECE) over equal-width probability bins."""
    if len(y_true) == 0 or len(y_true) != len(y_prob):
        return None
    y_t = np.asarray(y_true, dtype=float)
    y_p = np.clip(np.asarray(y_prob, dtype=float), 0.0, 1.0)
    edges = np.linspace(0.0, 1.0, max(2, int(n_bins)) + 1)
    n_total = float(len(y_t))
    ece = 0.0
    for b_idx in range(len(edges) - 1):
        lo, hi = edges[b_idx], edges[b_idx + 1]
        if b_idx == len(edges) - 2:
            mask = (y_p >= lo) & (y_p <= hi)
        else:
            mask = (y_p >= lo) & (y_p < hi)
        cnt = int(np.sum(mask))
        if cnt == 0:
            continue
        bin_acc = float(np.mean(y_t[mask]))
        bin_conf = float(np.mean(y_p[mask]))
        ece += (cnt / n_total) * abs(bin_acc - bin_conf)
    return _safe_float(ece, 4)


def compute_bootstrap_metric_ci_95(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    n_bootstrap: int = 200,
    seed: int = 42,
) -> Dict[str, Any]:
    """Deterministic 95% bootstrap confidence intervals for OOS ROC-AUC and Brier score."""
    n = len(y_true)
    if n < 20 or len(y_prob) != n:
        return {
            "roc_auc_ci_95": None,
            "brier_ci_95": None,
            "n_bootstrap": int(n_bootstrap),
            "seed": int(seed),
        }

    from sklearn.metrics import brier_score_loss, roc_auc_score

    y_t = np.asarray(y_true, dtype=int)
    y_p = np.asarray(y_prob, dtype=float)
    rng = np.random.default_rng(seed)
    aucs: List[float] = []
    briers: List[float] = []

    for _ in range(int(n_bootstrap)):
        idx = rng.integers(0, n, size=n)
        yt_s = y_t[idx]
        yp_s = y_p[idx]
        briers.append(float(brier_score_loss(yt_s, yp_s)))
        if len(np.unique(yt_s)) >= 2:
            aucs.append(float(roc_auc_score(yt_s, yp_s)))

    auc_ci: Optional[List[float]] = None
    if len(aucs) >= 20:
        lo, hi = np.percentile(aucs, [2.5, 97.5])
        auc_ci = [round(float(lo), 4), round(float(hi), 4)]

    brier_ci: Optional[List[float]] = None
    if len(briers) >= 20:
        lo, hi = np.percentile(briers, [2.5, 97.5])
        brier_ci = [round(float(lo), 4), round(float(hi), 4)]

    return {
        "roc_auc_ci_95": auc_ci,
        "brier_ci_95": brier_ci,
        "n_bootstrap": int(n_bootstrap),
        "seed": int(seed),
    }


def _classify_calibration_quality(
    ece: Optional[float],
    brier: Optional[float],
    oos_samples: int,
) -> str:
    if oos_samples < 20 or (ece is None and brier is None):
        return "INSUFFICIENT"
    if ece is not None:
        if ece <= 0.05:
            return "GOOD"
        if ece <= 0.10:
            return "MODERATE"
        return "POOR"
    if brier is not None:
        if brier <= 0.21:
            return "GOOD"
        if brier <= 0.25:
            return "MODERATE"
        return "POOR"
    return "INSUFFICIENT"


def build_standardized_model_card(
    *,
    model_version: str = MODEL_VERSION,
    generated_at: Optional[str] = None,
    data_cutoff_date: Optional[str] = None,
    horizon_days: int = 10,
    oos_scorecard: Optional[Dict[str, Any]] = None,
    quality_gate: Optional[Dict[str, Any]] = None,
    train_start_date: Optional[str] = None,
    train_end_date: Optional[str] = None,
    oos_start_date: Optional[str] = None,
    oos_end_date: Optional[str] = None,
    symbols_count: int = 0,
    missingness: Optional[Dict[str, Any]] = None,
    market_breakdown: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Construct the authoritative standardized ModelCard (Manual v1.1 §8.5 / Q03 / F19)."""
    sc = oos_scorecard or {}
    q_gate = quality_gate or evaluate_model_quality_gate(sc)

    train_n = int(sc.get("train_samples") or 0)
    oos_n = int(sc.get("oos_samples") or 0)
    embargo_days = int(sc.get("embargo_days") or (int(horizon_days) + 1))

    long_auc = _safe_float(sc.get("long_roc_auc"), 4)
    short_auc = _safe_float(sc.get("short_roc_auc"), 4)
    long_brier = _safe_float(
        sc.get("long_brier_score") if sc.get("long_brier_score") is not None else sc.get("long_brier"),
        4,
    )
    short_brier = _safe_float(
        sc.get("short_brier_score") if sc.get("short_brier_score") is not None else sc.get("short_brier"),
        4,
    )
    long_ece = _safe_float(sc.get("long_ece"), 4)
    short_ece = _safe_float(sc.get("short_ece"), 4)

    prior_long = _safe_float(sc.get("prior_long_rate"), 4)
    if prior_long is None and sc.get("base_long_rate_pct") is not None:
        prior_long = _safe_float(float(sc["base_long_rate_pct"]) / 100.0, 4)
    prior_short = _safe_float(sc.get("prior_short_rate"), 4)

    null_brier_long = _safe_float(sc.get("null_brier_long"), 4)
    null_brier_short = _safe_float(sc.get("null_brier_short"), 4)
    bss_long = _safe_float(sc.get("brier_skill_score_long"), 4)
    bss_short = _safe_float(sc.get("brier_skill_score_short"), 4)

    long_auc_ci = sc.get("long_roc_auc_ci_95")
    short_auc_ci = sc.get("short_roc_auc_ci_95")
    long_brier_ci = sc.get("long_brier_ci_95")
    short_brier_ci = sc.get("short_brier_ci_95")

    ci_beats_random = bool(
        isinstance(long_auc_ci, (list, tuple))
        and len(long_auc_ci) == 2
        and long_auc_ci[0] is not None
        and float(long_auc_ci[0]) > 0.50
    )
    beats_null = bool(
        q_gate.get("passed")
        and (long_auc is not None and long_auc > 0.55)
        and (bss_long is None or bss_long > 0.0)
        and (long_auc_ci is None or ci_beats_random)
    )

    miss = missingness or sc.get("missingness") or {}
    miss_summary = {
        "feature_missing_rate": _safe_float(miss.get("feature_missing_rate"), 6) or 0.0,
        "label_unsettled_rate": _safe_float(miss.get("label_unsettled_rate"), 6) or 0.0,
        "per_feature_max_missing_rate": _safe_float(miss.get("per_feature_max_missing_rate"), 6) or 0.0,
    }

    q_status = str(q_gate.get("status") or "INSUFFICIENT_OOS")
    q_passed = bool(q_gate.get("passed"))
    block_reason = (
        "ML_AUXILIARY_ONLY_REQUIRES_12_STAGE_STRATEGY_GATE"
        if q_passed
        else f"MODEL_QUALITY_GATE_{q_status}"
    )

    return {
        "schema_version": "1.1",
        "model_version": str(model_version or MODEL_VERSION),
        "generated_at": generated_at,
        "data_cutoff_date": data_cutoff_date,
        "target_definition": (
            f"Triple-Barrier NEXT_OPEN (UP +1.8xATR14 / DOWN -1.3xATR14, "
            f"horizon={int(horizon_days)}d, conservative stop-first)"
        ),
        "prediction_horizon_days": int(horizon_days),
        "train_window": {
            "start_date": train_start_date or sc.get("train_start_date"),
            "end_date": train_end_date or sc.get("train_end_date"),
            "sample_count": train_n,
        },
        "oos_window": {
            "start_date": oos_start_date or sc.get("oos_start_date"),
            "end_date": oos_end_date or sc.get("oos_end_date"),
            "sample_count": oos_n,
            "embargo_days": embargo_days,
        },
        "sample_count": {
            "total_settled": train_n + oos_n,
            "train_samples": train_n,
            "oos_samples": oos_n,
            "symbols_count": int(symbols_count or sc.get("symbols_count") or 0),
        },
        "missingness": miss_summary,
        "calibration": {
            "method": "platt_sigmoid_chrono_cv",
            "long_brier_score": long_brier,
            "short_brier_score": short_brier,
            "long_ece": long_ece,
            "short_ece": short_ece,
            "calibration_quality": _classify_calibration_quality(long_ece, long_brier, oos_n),
        },
        "null_baseline": {
            "method": "constant_train_prior",
            "null_roc_auc": 0.5,
            "prior_long_rate": prior_long,
            "prior_short_rate": prior_short,
            "null_brier_long": null_brier_long,
            "null_brier_short": null_brier_short,
            "brier_skill_score_long": bss_long,
            "brier_skill_score_short": bss_short,
            "beats_null_baseline": beats_null,
        },
        "confidence_interval_95": {
            "method": "deterministic_bootstrap_200",
            "n_bootstrap": 200,
            "long_roc_auc_ci_95": long_auc_ci,
            "short_roc_auc_ci_95": short_auc_ci,
            "long_brier_ci_95": long_brier_ci,
            "short_brier_ci_95": short_brier_ci,
        },
        "direction_models": {
            "long_up_model": {
                "target": "UP +1.8xATR14 before DOWN -1.3xATR14",
                "oos_roc_auc": long_auc,
                "oos_roc_auc_ci_95": long_auc_ci,
                "oos_brier_score": long_brier,
                "oos_ece": long_ece,
                "null_brier_score": null_brier_long,
                "brier_skill_score": bss_long,
            },
            "short_drawdown_model": {
                "target": "DOWN -1.3xATR14 before UP +1.8xATR14",
                "oos_roc_auc": short_auc,
                "oos_roc_auc_ci_95": short_auc_ci,
                "oos_brier_score": short_brier,
                "oos_ece": short_ece,
                "null_brier_score": null_brier_short,
                "brier_skill_score": bss_short,
            },
        },
        "market_breakdown": dict(market_breakdown or sc.get("market_breakdown") or {}),
        "quality_gate_status": q_status,
        "quality_gate_passed": q_passed,
        "formal_signal_eligible": False,
        "formal_signal_block_reason": block_reason,
        "roc_auc_disclaimer": (
            "ROC-AUC 仅衡量历史排序区分能力，不等同于未来预测胜率，亦不构成自动交易或正式信号资格。"
        ),
    }


def is_ml_prediction_formal_signal_eligible(prediction_payload: Optional[Dict[str, Any]]) -> bool:
    """Hard gate: standalone ML predictions (especially WEAK_EDGE/FAILED_VALIDATION/INSUFFICIENT_OOS) never emit formal signals."""
    if not isinstance(prediction_payload, dict):
        return False
    q_gate = prediction_payload.get("quality_gate") or {}
    status = str(q_gate.get("status") or "INSUFFICIENT_OOS").upper()
    if status in ("WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS"):
        return False
    if not bool(q_gate.get("passed")):
        return False
    # Per Manual v1.1 §8.5, standalone ML probabilities remain auxiliary and cannot bypass the 12-stage strategy gate.
    return False


def _fit_calibrated_lgbm(
    X_train: np.ndarray,
    y_train: np.ndarray,
    sample_weight: Optional[np.ndarray] = None,
) -> Tuple[Any, np.ndarray]:
    """Fit regularized LightGBM + Platt/Sigmoid probability calibration with small-sample guard."""
    positives = int(np.sum(y_train == 1))
    negatives = int(np.sum(y_train == 0))
    if len(y_train) < 40 or positives < 5 or negatives < 5:
        prior = float(np.mean(y_train)) if len(y_train) > 0 else 0.5
        return ("PRIOR_ONLY", prior), np.zeros(X_train.shape[1], dtype=float)

    import lightgbm as lgb

    min_child = max(5, min(25, len(y_train) // 12))
    base = lgb.LGBMClassifier(
        n_estimators=120,
        learning_rate=0.045,
        max_depth=4,
        num_leaves=15,
        min_child_samples=min_child,
        subsample=0.85,
        colsample_bytree=0.85,
        reg_alpha=0.2,
        reg_lambda=0.6,
        random_state=42,
        n_jobs=2,
        verbosity=-1,
    )
    base.fit(X_train, y_train, sample_weight=sample_weight)
    importances = np.asarray(base.feature_importances_, dtype=float)

    # Calibrate probabilities on strictly chronological forward-only splits with embargo (zero future-fold leakage)
    if positives >= 12 and negatives >= 12 and len(y_train) >= 90:
        try:
            n_tr = len(y_train)
            emb = max(2, min(12, n_tr // 20))
            b1 = int(n_tr * 0.45)
            b2 = int(n_tr * 0.72)
            chrono_cv = []
            if b1 > 20 and (b2 - (b1 + emb)) >= 12:
                cal1_idx = np.arange(b1 + emb, b2)
                if len(np.unique(y_train[cal1_idx])) == 2 and len(np.unique(y_train[:b1])) == 2:
                    chrono_cv.append((np.arange(0, b1), cal1_idx))
            if b2 > 30 and (n_tr - (b2 + emb)) >= 12:
                cal2_idx = np.arange(b2 + emb, n_tr)
                if len(np.unique(y_train[cal2_idx])) == 2 and len(np.unique(y_train[:b2])) == 2:
                    chrono_cv.append((np.arange(0, b2), cal2_idx))
            if chrono_cv:
                from sklearn.calibration import CalibratedClassifierCV

                cal = CalibratedClassifierCV(
                    estimator=lgb.LGBMClassifier(
                        n_estimators=100,
                        learning_rate=0.05,
                        max_depth=4,
                        num_leaves=15,
                        min_child_samples=min_child,
                        reg_alpha=0.2,
                        reg_lambda=0.6,
                        random_state=42,
                        n_jobs=2,
                        verbosity=-1,
                    ),
                    method="sigmoid",
                    cv=chrono_cv,
                )
                cal.fit(X_train, y_train, sample_weight=sample_weight)
                return cal, importances
        except Exception:
            return base, importances

    return base, importances


def _predict_prob(model_obj: Any, X: np.ndarray) -> np.ndarray:
    if isinstance(model_obj, tuple) and model_obj[0] == "PRIOR_ONLY":
        return np.full(len(X), float(model_obj[1]), dtype=float)
    probs = model_obj.predict_proba(X)[:, 1]
    return np.clip(np.asarray(probs, dtype=float), 0.02, 0.98)


def _purged_chronological_split(
    settled_df: pd.DataFrame,
    horizon: int = 10,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Chronological 78% IS / 22% OOS split with calendar-aware embargo preventing label leakage across 7x24 crypto + 5d equity dates."""
    unique_dates = sorted(settled_df["date"].astype(str).unique())
    if len(unique_dates) < 35:
        return settled_df, pd.DataFrame(columns=settled_df.columns)

    has_crypto = False
    if "symbol" in settled_df.columns:
        syms = settled_df["symbol"].astype(str).str.upper()
        has_crypto = bool(syms.str.endswith(("-USDT", "-USDC", "-USD")).any())

    split_idx = max(20, int(len(unique_dates) * 0.78))
    # When 7x24 crypto weekend dates are present in unique_dates, 10 equity trading days span ~15-16 calendar dates.
    embargo = max(1, int(horizon * 1.6) + 2) if has_crypto else max(1, int(horizon) + 1)
    oos_start_idx = min(len(unique_dates) - 5, split_idx + embargo)
    if oos_start_idx <= split_idx:
        oos_start_idx = split_idx

    train_end_date = unique_dates[split_idx - 1]
    oos_start_date = unique_dates[oos_start_idx]

    train_df = settled_df[settled_df["date"] <= train_end_date].copy()
    oos_df = settled_df[settled_df["date"] >= oos_start_date].copy()
    return train_df, oos_df


def train_and_build_radar_from_bars(
    symbol_bars: Dict[str, Sequence[Dict[str, Any]]],
    *,
    horizon: int = 10,
    regime_brake: bool = False,
    lake: Optional[ParquetLake] = None,
    storage: Optional[R2StorageClient] = None,
    persist: bool = True,
    target_symbols: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Full causal 5Y training, purged OOS calibration audit, standardized ModelCard, and 15D spacetime projection."""
    lake_inst = lake or parquet_lake
    store_inst = storage or r2_client
    generated_at_now = datetime.now(timezone.utc).isoformat()

    panel_raw = normalize_bars_to_panel_df(symbol_bars, sector_map=SECTOR_HINTS)
    if panel_raw.empty:
        q_gate = evaluate_model_quality_gate(None)
        m_card = build_standardized_model_card(
            generated_at=generated_at_now,
            horizon_days=horizon,
            quality_gate=q_gate,
        )
        return {
            "available": False,
            "model_version": MODEL_VERSION,
            "reason": "未获取到有效历史行情数据，无法训练 5Y 预测模型",
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card["formal_signal_block_reason"],
            "items": [],
        }

    lake_meta = None
    if persist:
        lake_meta = lake_inst.write_panel(panel_raw, key=DEFAULT_PANEL_KEY, merge_existing=True)

    feat_panel = build_causal_feature_panel(panel_raw, exclude_macro_helpers=True)
    if target_symbols is not None:
        target_set = {str(s).strip().upper() for s in target_symbols if str(s).strip()}
        if target_set and not feat_panel.empty:
            filtered = feat_panel[feat_panel["symbol"].astype(str).str.upper().isin(target_set)].copy()
            if not filtered.empty:
                feat_panel = filtered

    if feat_panel.empty:
        q_gate = evaluate_model_quality_gate(None)
        m_card = build_standardized_model_card(
            generated_at=generated_at_now,
            horizon_days=horizon,
            quality_gate=q_gate,
        )
        return {
            "available": False,
            "model_version": MODEL_VERSION,
            "reason": "有效特征样本不足（每个标的至少需要 25 根历史 K 线）",
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card["formal_signal_block_reason"],
            "items": [],
        }

    # Measure feature missingness honestly before label settlement
    feat_matrix = feat_panel[FEATURE_COLS]
    total_feat_cells = max(1, int(feat_matrix.size))
    null_feat_cells = int(feat_matrix.isna().sum().sum())
    per_col_miss = feat_matrix.isna().mean()
    max_col_miss = float(per_col_miss.max()) if len(per_col_miss) > 0 else 0.0

    labeled = apply_triple_barrier_labeling(feat_panel, horizon=horizon)
    settled = labeled[labeled["label_settled"]].dropna(subset=["y_long", "y_short"]).copy()
    unsettled_rate = (
        float(1.0 - (len(settled) / max(1, len(labeled)))) if len(labeled) > 0 else 1.0
    )
    missingness_report = {
        "feature_missing_rate": round(null_feat_cells / total_feat_cells, 6),
        "label_unsettled_rate": round(max(0.0, min(1.0, unsettled_rate)), 6),
        "per_feature_max_missing_rate": round(max_col_miss, 6),
    }

    if len(settled) < 45:
        q_gate = evaluate_model_quality_gate(None)
        m_card = build_standardized_model_card(
            generated_at=generated_at_now,
            data_cutoff_date=str(panel_raw["date"].max()),
            horizon_days=horizon,
            quality_gate=q_gate,
            missingness=missingness_report,
        )
        return {
            "available": False,
            "model_version": MODEL_VERSION,
            "reason": f"已完成三重屏障结算的历史样本不足（{len(settled)} < 45）",
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card["formal_signal_block_reason"],
            "items": [],
        }

    train_df, oos_df = _purged_chronological_split(settled, horizon=horizon)
    X_tr = train_df[FEATURE_COLS].to_numpy(dtype=float)
    y_long_tr = train_df["y_long"].to_numpy(dtype=int)
    y_short_tr = train_df["y_short"].to_numpy(dtype=int)

    # Exponential recency sample weights (half-life ~ 252 rows per symbol)
    n_tr = len(train_df)
    recency_w = np.exp(np.linspace(-0.8, 0.0, n_tr))

    long_model, long_imp = _fit_calibrated_lgbm(X_tr, y_long_tr, sample_weight=recency_w)
    short_model, short_imp = _fit_calibrated_lgbm(X_tr, y_short_tr, sample_weight=recency_w)

    prior_long_rate = float(np.mean(y_long_tr)) if len(y_long_tr) > 0 else 0.5
    prior_short_rate = float(np.mean(y_short_tr)) if len(y_short_tr) > 0 else 0.5
    train_start_date = str(train_df["date"].min()) if not train_df.empty else None
    train_end_date = str(train_df["date"].max()) if not train_df.empty else None
    oos_start_date = str(oos_df["date"].min()) if not oos_df.empty else None
    oos_end_date = str(oos_df["date"].max()) if not oos_df.empty else None

    # Purged Out-of-Sample verification scorecard + calibration & null baseline + 95% CI
    oos_metrics: Dict[str, Any] = {
        "train_samples": int(len(train_df)),
        "oos_samples": int(len(oos_df)),
        "symbols_count": int(settled["symbol"].nunique()),
        "train_start_date": train_start_date,
        "train_end_date": train_end_date,
        "oos_start_date": oos_start_date,
        "oos_end_date": oos_end_date,
        "embargo_days": int(horizon + 1),
        "long_roc_auc": None,
        "long_brier_score": None,
        "long_ece": None,
        "short_roc_auc": None,
        "short_brier_score": None,
        "short_ece": None,
        "prior_long_rate": round(prior_long_rate, 4),
        "prior_short_rate": round(prior_short_rate, 4),
        "null_brier_long": None,
        "null_brier_short": None,
        "brier_skill_score_long": None,
        "brier_skill_score_short": None,
        "long_roc_auc_ci_95": None,
        "short_roc_auc_ci_95": None,
        "long_brier_ci_95": None,
        "short_brier_ci_95": None,
        "top_conviction_hit_rate_pct": None,
        "top_conviction_count": 0,
        "base_long_rate_pct": round(prior_long_rate * 100.0, 2),
        "missingness": missingness_report,
        "market_breakdown": {},
    }

    market_breakdown: Dict[str, Any] = {}
    if len(oos_df) >= 20:
        from sklearn.metrics import brier_score_loss, roc_auc_score

        X_oos = oos_df[FEATURE_COLS].to_numpy(dtype=float)
        yl_oos = oos_df["y_long"].to_numpy(dtype=int)
        ys_oos = oos_df["y_short"].to_numpy(dtype=int)
        pl_oos = _predict_prob(long_model, X_oos)
        ps_oos = _predict_prob(short_model, X_oos)

        if len(np.unique(yl_oos)) >= 2:
            oos_metrics["long_roc_auc"] = _safe_float(roc_auc_score(yl_oos, pl_oos), 3)
        oos_metrics["long_brier_score"] = _safe_float(brier_score_loss(yl_oos, pl_oos), 4)
        oos_metrics["long_ece"] = compute_expected_calibration_error(yl_oos, pl_oos)

        if len(np.unique(ys_oos)) >= 2:
            oos_metrics["short_roc_auc"] = _safe_float(roc_auc_score(ys_oos, ps_oos), 3)
        oos_metrics["short_brier_score"] = _safe_float(brier_score_loss(ys_oos, ps_oos), 4)
        oos_metrics["short_ece"] = compute_expected_calibration_error(ys_oos, ps_oos)

        null_pl = np.full(len(yl_oos), prior_long_rate, dtype=float)
        null_ps = np.full(len(ys_oos), prior_short_rate, dtype=float)
        nb_long = float(brier_score_loss(yl_oos, null_pl))
        nb_short = float(brier_score_loss(ys_oos, null_ps))
        oos_metrics["null_brier_long"] = _safe_float(nb_long, 4)
        oos_metrics["null_brier_short"] = _safe_float(nb_short, 4)
        if nb_long > 1e-9 and oos_metrics["long_brier_score"] is not None:
            oos_metrics["brier_skill_score_long"] = _safe_float(
                1.0 - (float(oos_metrics["long_brier_score"]) / nb_long),
                4,
            )
        if nb_short > 1e-9 and oos_metrics["short_brier_score"] is not None:
            oos_metrics["brier_skill_score_short"] = _safe_float(
                1.0 - (float(oos_metrics["short_brier_score"]) / nb_short),
                4,
            )

        long_ci = compute_bootstrap_metric_ci_95(yl_oos, pl_oos, n_bootstrap=200, seed=42)
        short_ci = compute_bootstrap_metric_ci_95(ys_oos, ps_oos, n_bootstrap=200, seed=43)
        oos_metrics["long_roc_auc_ci_95"] = long_ci["roc_auc_ci_95"]
        oos_metrics["long_brier_ci_95"] = long_ci["brier_ci_95"]
        oos_metrics["short_roc_auc_ci_95"] = short_ci["roc_auc_ci_95"]
        oos_metrics["short_brier_ci_95"] = short_ci["brier_ci_95"]

        q80 = float(np.percentile(pl_oos, 80))
        hi_mask = pl_oos >= max(0.55, q80)
        if int(np.sum(hi_mask)) >= 3:
            oos_metrics["top_conviction_count"] = int(np.sum(hi_mask))
            oos_metrics["top_conviction_hit_rate_pct"] = round(
                float(np.mean(yl_oos[hi_mask]) * 100.0), 2
            )

        # Per-market OOS breakdown
        oos_eval_df = oos_df[["market"]].copy()
        oos_eval_df["_yl"] = yl_oos
        oos_eval_df["_pl"] = pl_oos
        oos_eval_df["_ys"] = ys_oos
        oos_eval_df["_ps"] = ps_oos
        for mkt_key, grp in oos_eval_df.groupby("market", sort=True):
            yl_m = grp["_yl"].to_numpy(dtype=int)
            pl_m = grp["_pl"].to_numpy(dtype=float)
            ys_m = grp["_ys"].to_numpy(dtype=int)
            ps_m = grp["_ps"].to_numpy(dtype=float)
            market_breakdown[str(mkt_key)] = {
                "oos_samples": int(len(grp)),
                "long_roc_auc": _safe_float(roc_auc_score(yl_m, pl_m), 3) if len(np.unique(yl_m)) >= 2 else None,
                "long_brier_score": _safe_float(brier_score_loss(yl_m, pl_m), 4),
                "long_ece": compute_expected_calibration_error(yl_m, pl_m),
                "short_roc_auc": _safe_float(roc_auc_score(ys_m, ps_m), 3) if len(np.unique(ys_m)) >= 2 else None,
                "short_brier_score": _safe_float(brier_score_loss(ys_m, ps_m), 4),
            }
        oos_metrics["market_breakdown"] = market_breakdown

    # Global normalized feature importance ranking
    blended_imp = long_imp + short_imp
    imp_total = float(np.sum(blended_imp))
    feature_importance = []
    if imp_total > 0:
        ranked_idx = np.argsort(blended_imp)[::-1][:10]
        for idx in ranked_idx:
            feature_importance.append(
                {
                    "feature": FEATURE_COLS[int(idx)],
                    "importance_pct": round(float(blended_imp[int(idx)] / imp_total * 100.0), 2),
                }
            )

    # Latest causal inference row (`t = last bar`) + 15D spacetime projection per symbol
    latest_rows = (
        labeled.sort_values(["symbol", "date"], kind="mergesort")
        .groupby("symbol", as_index=False)
        .tail(1)
        .reset_index(drop=True)
    )
    X_live = latest_rows[FEATURE_COLS].to_numpy(dtype=float)
    p_up_arr = _predict_prob(long_model, X_live)
    p_down_arr = _predict_prob(short_model, X_live)

    q_gate = evaluate_model_quality_gate(oos_metrics, single_symbol_mode=(len(latest_rows) <= 1))
    gate_passed = bool(q_gate.get("passed"))

    items: List[Dict[str, Any]] = []
    projections_by_symbol: Dict[str, Any] = {}

    for row_i, row in latest_rows.iterrows():
        sym = str(row["symbol"])
        p_up = float(p_up_arr[row_i])
        p_dn = float(p_down_arr[row_i])
        edge = p_up - p_dn
        eff_atr_pct = float(np.clip(float(row["atr_pct_14"]), 0.012, 0.065)) * 100.0

        if not gate_passed:
            direction = "RESEARCH_ONLY_GATED"
            direction_label_zh = "证据不足/验证未通过·仅作研究参考"
        elif regime_brake and edge > 0:
            direction = "CAUTIOUS_HOLD"
            direction_label_zh = "宏观刹车·暂缓追多"
        elif p_up >= 0.58 and edge >= 0.10:
            direction = "BULLISH_SWING"
            direction_label_zh = "偏多波段窗口"
        elif p_dn >= 0.58 and edge <= -0.10:
            direction = "BEARISH_RISK"
            direction_label_zh = "回撤防守警示"
        else:
            direction = "NEUTRAL_RANGE"
            direction_label_zh = "中性震荡观察"

        sym_bars = list(symbol_bars.get(sym) or [])
        proj = compute_15d_spacetime_projection(
            sym_bars,
            symbol=sym,
            horizon_days=15,
            regime_brake=regime_brake,
        )
        projections_by_symbol[sym] = proj

        exp_low_pct = round(-1.3 * eff_atr_pct, 2)
        exp_high_pct = round(1.8 * eff_atr_pct, 2)
        if proj.get("available") and proj.get("points"):
            p10_idx = min(len(proj["points"]) - 1, horizon - 1)
            exp_low_pct = round(float(proj["points"][p10_idx]["p25_ret_pct"]), 2)
            exp_high_pct = round(float(proj["points"][p10_idx]["p75_ret_pct"]), 2)

        items.append(
            {
                "symbol": sym,
                "market": str(row["market"]),
                "sector": str(row["sector"]),
                "as_of_date": str(row["date"]),
                "last_close": round(float(row["close"]), 4),
                "horizon_days": int(horizon),
                "up_probability": round(p_up, 4),
                "down_probability": round(p_dn, 4),
                "net_edge": round(edge, 4),
                "net_edge_pp": round(edge * 100.0, 2),
                "confidence_pct": round(min(95.0, max(50.0, (0.5 + abs(edge)) * 100.0)), 1),
                "direction": direction,
                "direction_label_zh": direction_label_zh,
                "expected_return_low_pct": exp_low_pct,
                "expected_return_high_pct": exp_high_pct,
                "atr_pct_14": round(eff_atr_pct, 2),
                "up_atr_mult": 1.8,
                "down_atr_mult": 1.3,
                "cycle_support_window": proj.get("cycle_support_window"),
                "cycle_resistance_window": proj.get("cycle_resistance_window"),
                "calendar_mode": proj.get("calendar_mode"),
                "formal_signal_eligible": False,
                "signal_tier": "RESEARCH_ONLY" if not gate_passed else "AUXILIARY_ML_REFERENCE",
            }
        )

    items.sort(key=lambda x: x["net_edge"], reverse=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    cutoff_date = str(panel_raw["date"].max())
    model_card = build_standardized_model_card(
        model_version=MODEL_VERSION,
        generated_at=generated_at,
        data_cutoff_date=cutoff_date,
        horizon_days=int(horizon),
        oos_scorecard=oos_metrics,
        quality_gate=q_gate,
        train_start_date=train_start_date,
        train_end_date=train_end_date,
        oos_start_date=oos_start_date,
        oos_end_date=oos_end_date,
        symbols_count=len(items),
        missingness=missingness_report,
        market_breakdown=market_breakdown,
    )

    snapshot = {
        "available": True,
        "model_version": MODEL_VERSION,
        "generated_at": generated_at,
        "data_cutoff_date": cutoff_date,
        "horizon_days": int(horizon),
        "triple_barrier_spec": {
            "up_atr_mult": 1.8,
            "down_atr_mult": 1.3,
            "horizon_days": int(horizon),
        },
        "features_count": len(FEATURE_COLS),
        "regime_brake_active": bool(regime_brake),
        "parquet_lake": lake_meta or lake_inst.panel_summary(),
        "oos_scorecard": oos_metrics,
        "quality_gate": q_gate,
        "model_card": model_card,
        "formal_signal_eligible": False,
        "formal_signal_block_reason": model_card["formal_signal_block_reason"],
        "feature_importance": feature_importance,
        "items": items,
        "projections": projections_by_symbol,
        "disclaimer": "概率推演基于历史已完成样本的三重屏障校准统计（上轨 1.8×ATR / 下轨 1.3×ATR），不构成确定性收益承诺或自动交易指令。",
    }
    snapshot["snapshot_meta"] = _build_snapshot_meta(
        snapshot,
        source="ON_DEMAND_SINGLE_SYMBOL" if not persist else "PRECOMPUTED_SNAPSHOT",
    )

    if persist:
        store_inst.put_json(RADAR_SNAPSHOT_KEY, snapshot)

    return snapshot


def evaluate_model_quality_gate(
    oos_scorecard: Optional[Dict[str, Any]],
    *,
    single_symbol_mode: bool = False,
) -> Dict[str, Any]:
    """Evaluate out-of-sample predictive validity so weak/coin-flip models are gated and blocked from formal signals."""
    sc = oos_scorecard or {}
    oos_n = int(sc.get("oos_samples") or 0)
    auc_raw = sc.get("long_roc_auc")
    brier_raw = (
        sc.get("long_brier_score")
        if sc.get("long_brier_score") is not None
        else sc.get("long_brier")
    )
    auc = float(auc_raw) if isinstance(auc_raw, (int, float)) else None
    brier = float(brier_raw) if isinstance(brier_raw, (int, float)) else None
    ci_95 = sc.get("long_roc_auc_ci_95")
    bss_raw = sc.get("brier_skill_score_long")
    bss = float(bss_raw) if isinstance(bss_raw, (int, float)) else None
    min_n = 60 if single_symbol_mode else 200

    if auc is None or oos_n < max(20, min_n // 2):
        return {
            "passed": False,
            "status": "INSUFFICIENT_OOS",
            "label_zh": "样本外验证不足 · 仅作研究参考",
            "allow_point_extrapolation": False,
            "formal_signal_eligible": False,
            "min_roc_auc": 0.55,
            "min_oos_samples": min_n,
            "observed_roc_auc": auc,
            "observed_brier": round(brier, 4) if brier is not None else None,
            "observed_oos_samples": oos_n,
            "reason_zh": f"独立样本外结算笔数不足（{oos_n} < {min_n}）或缺少 ROC-AUC 评估，已屏蔽确定性价格点位外推与正式信号输出。",
        }
    if auc <= 0.50:
        return {
            "passed": False,
            "status": "FAILED_VALIDATION",
            "label_zh": "未通过样本外验证 · 仅作研究参考",
            "allow_point_extrapolation": False,
            "formal_signal_eligible": False,
            "min_roc_auc": 0.55,
            "min_oos_samples": min_n,
            "observed_roc_auc": round(auc, 4),
            "observed_brier": round(brier, 4) if brier is not None else None,
            "observed_oos_samples": oos_n,
            "reason_zh": f"样本外 ROC-AUC 为 {auc:.3f}（≤ 0.50 随机基线），模型在当前标的上无统计区分力，禁止依据点位外推交易或进入正式信号。",
        }
    ci_crosses_random = (
        isinstance(ci_95, (list, tuple))
        and len(ci_95) == 2
        and ci_95[0] is not None
        and float(ci_95[0]) <= 0.50
    )
    fails_null_brier = bss is not None and bss <= 0.0
    if auc < 0.55 or oos_n < min_n or ci_crosses_random or fails_null_brier:
        reasons_extra: List[str] = []
        if ci_crosses_random and isinstance(ci_95, (list, tuple)):
            reasons_extra.append(f"95% 置信区间下界 {float(ci_95[0]):.3f} ≤ 0.50")
        if fails_null_brier and bss is not None:
            reasons_extra.append(f"Brier Skill Score={bss:.3f} ≤ 0（未优于朴素先验基准）")
        extra_zh = f"；{'，'.join(reasons_extra)}" if reasons_extra else ""
        return {
            "passed": False,
            "status": "WEAK_EDGE",
            "label_zh": "预测效力偏弱 · 仅作研究参考",
            "allow_point_extrapolation": False,
            "formal_signal_eligible": False,
            "min_roc_auc": 0.55,
            "min_oos_samples": min_n,
            "observed_roc_auc": round(auc, 4),
            "observed_brier": round(brier, 4) if brier is not None else None,
            "observed_oos_samples": oos_n,
            "reason_zh": (
                f"样本外 ROC-AUC={auc:.3f}（门槛 ≥0.55）、样本量={oos_n}（门槛 ≥{min_n}）{extra_zh}，"
                "统计边际较弱，已禁止进入正式交易信号，仅保留历史相似形态情景区间参考。"
            ),
        }
    return {
        "passed": True,
        "status": "VERIFIED",
        "label_zh": "样本外校准通过",
        "allow_point_extrapolation": True,
        "formal_signal_eligible": False,
        "min_roc_auc": 0.55,
        "min_oos_samples": min_n,
        "observed_roc_auc": round(auc, 4),
        "observed_brier": round(brier, 4) if brier is not None else None,
        "observed_oos_samples": oos_n,
        "reason_zh": f"净化样本外 ROC-AUC={auc:.3f}（≥0.55），样本量 {oos_n} 笔，概率校准可作为辅助参考（正式信号仍须经 12 阶策略门禁）。",
    }


def _build_snapshot_meta(snap: Optional[Dict[str, Any]], *, source: str = "PRECOMPUTED_SNAPSHOT") -> Dict[str, Any]:
    s = snap or {}
    cutoff = s.get("data_cutoff_date")
    gen_at = s.get("generated_at")
    ver = s.get("model_version") or MODEL_VERSION
    sid = f"{ver}:{cutoff or 'na'}:{str(gen_at or '')[:19]}" if s.get("available") else None
    return {
        "snapshot_id": sid,
        "snapshot_status": "READY" if s.get("available") else "MISSING",
        "source": source,
        "model_version": ver,
        "generated_at": gen_at,
        "data_cutoff_date": cutoff,
    }


def train_and_snapshot_5y_radar(
    symbols: Optional[Iterable[str]] = None,
    *,
    period: str = "5y",
    horizon: int = 10,
) -> Dict[str, Any]:
    """Fetch 5Y multi-market bars via gateway, train calibrated LightGBM, and persist to R2 / local."""
    from data_gateway.gateway import gateway
    from services.market_regime import peek_cached_vix_regime

    target_syms = list(
        dict.fromkeys([str(s).strip().upper() for s in (symbols or DEFAULT_RADAR_UNIVERSE) if str(s).strip()])
    )
    fetch_list = list(dict.fromkeys([*target_syms, "SPY", "^VIX", "^VIX3M"]))

    symbol_bars: Dict[str, List[Dict[str, Any]]] = {}
    for sym in fetch_list:
        try:
            bars = gateway.get_historical_bars(sym, period=period, interval="1d", closed_only=True) or []
            if len(bars) >= 30:
                symbol_bars[sym] = bars
        except Exception as exc:
            logger.warning("Skipping %s during 5Y ML sync: %s", sym, type(exc).__name__)

    vix_snap = peek_cached_vix_regime() or {}
    regime_brake = vix_snap.get("state") == "BACKWARDATION_BRAKE"

    return train_and_build_radar_from_bars(
        symbol_bars,
        horizon=horizon,
        regime_brake=regime_brake,
        persist=True,
        target_symbols=target_syms,
    )


def get_cached_radar_snapshot(
    *,
    reanchor_live: bool = True,
    storage: Optional[R2StorageClient] = None,
) -> Dict[str, Any]:
    """Read precomputed 5Y radar snapshot in milliseconds and optionally re-anchor spot prices."""
    store = storage or r2_client
    snap = store.get_json(RADAR_SNAPSHOT_KEY)
    if not snap or not snap.get("available"):
        q_gate = evaluate_model_quality_gate(None)
        m_card = build_standardized_model_card(quality_gate=q_gate)
        return {
            "available": False,
            "model_version": MODEL_VERSION,
            "reason": "当前标的暂无最新模型预测，等待每日定时更新或由管理员触发更新。",
            "items": [],
            "oos_scorecard": None,
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card["formal_signal_block_reason"],
            "snapshot_meta": _build_snapshot_meta(None, source="PRECOMPUTED_SNAPSHOT"),
            "triple_barrier_spec": {"up_atr_mult": 1.8, "down_atr_mult": 1.3, "horizon_days": 10},
            "feature_importance": [],
        }

    q_gate = snap.get("quality_gate") or evaluate_model_quality_gate(snap.get("oos_scorecard"))
    s_meta = snap.get("snapshot_meta") or _build_snapshot_meta(snap, source="PRECOMPUTED_SNAPSHOT")
    tb_spec = snap.get("triple_barrier_spec") or {
        "up_atr_mult": 1.8,
        "down_atr_mult": 1.3,
        "horizon_days": int(snap.get("horizon_days") or 10),
    }
    m_card = snap.get("model_card") or build_standardized_model_card(
        model_version=snap.get("model_version") or MODEL_VERSION,
        generated_at=snap.get("generated_at"),
        data_cutoff_date=snap.get("data_cutoff_date"),
        horizon_days=int(tb_spec.get("horizon_days") or 10),
        oos_scorecard=snap.get("oos_scorecard"),
        quality_gate=q_gate,
        symbols_count=len(snap.get("items") or []),
    )

    if not reanchor_live:
        return {
            **{k: v for k, v in snap.items() if k != "projections"},
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card.get("formal_signal_block_reason"),
            "snapshot_meta": s_meta,
            "triple_barrier_spec": tb_spec,
        }

    from concurrent.futures import ThreadPoolExecutor
    from data_gateway.gateway import gateway

    items_in = snap.get("items") or []

    def _fetch_live_px(sym: str) -> Tuple[str, Optional[float]]:
        try:
            q = gateway.get_quote(sym, force_refresh=False) or {}
            px = q.get("price")
            if isinstance(px, (int, float)) and px > 0 and q.get("quality_status") != "UNAVAILABLE":
                return sym, float(px)
        except Exception:
            pass
        return sym, None

    live_map: Dict[str, Optional[float]] = {}
    if items_in:
        with ThreadPoolExecutor(max_workers=min(8, len(items_in))) as pool:
            for sym_k, px_v in pool.map(_fetch_live_px, [it["symbol"] for it in items_in]):
                live_map[sym_k] = px_v

    re_items: List[Dict[str, Any]] = []
    for item in items_in:
        sym = item["symbol"]
        live_px = live_map.get(sym)
        edge_pp = item.get("net_edge_pp")
        if edge_pp is None and isinstance(item.get("net_edge"), (int, float)):
            edge_pp = round(float(item["net_edge"]) * 100.0, 2)

        if live_px is not None:
            proj = (snap.get("projections") or {}).get(sym)
            re_proj = reanchor_projection_to_spot(proj, live_px) if proj else None
            re_items.append(
                {
                    **item,
                    "net_edge_pp": edge_pp,
                    "up_atr_mult": item.get("up_atr_mult", 1.8),
                    "down_atr_mult": item.get("down_atr_mult", 1.3),
                    "live_price": round(live_px, 4),
                    "reanchored_live": True,
                    "formal_signal_eligible": False,
                    "cycle_support_window": (re_proj or {}).get("cycle_support_window") or item.get("cycle_support_window"),
                    "cycle_resistance_window": (re_proj or {}).get("cycle_resistance_window") or item.get("cycle_resistance_window"),
                }
            )
        else:
            re_items.append(
                {
                    **item,
                    "net_edge_pp": edge_pp,
                    "up_atr_mult": item.get("up_atr_mult", 1.8),
                    "down_atr_mult": item.get("down_atr_mult", 1.3),
                    "live_price": item.get("last_close"),
                    "reanchored_live": False,
                    "formal_signal_eligible": False,
                }
            )

    return {
        **{k: v for k, v in snap.items() if k != "projections"},
        "quality_gate": q_gate,
        "model_card": m_card,
        "formal_signal_eligible": False,
        "formal_signal_block_reason": m_card.get("formal_signal_block_reason"),
        "snapshot_meta": s_meta,
        "triple_barrier_spec": tb_spec,
        "items": re_items,
    }


def get_symbol_prediction_and_projection(
    symbol: str,
    *,
    reanchor_live: bool = True,
    storage: Optional[R2StorageClient] = None,
) -> Dict[str, Any]:
    """Return single-symbol calibrated ML prediction + standardized ModelCard + live-reanchored 15D spacetime projection."""
    from data_gateway.gateway import gateway
    from data_gateway.symbols import resolve_symbol_identity
    from services.market_regime import evaluate_crash_halt, peek_cached_vix_regime

    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    store = storage or r2_client
    snap = store.get_json(RADAR_SNAPSHOT_KEY) or {}

    live_px: Optional[float] = None
    live_chg: Optional[float] = None
    live_hi: Optional[float] = None
    try:
        q = gateway.get_quote(canonical, force_refresh=False) or {}
        px = q.get("price")
        if isinstance(px, (int, float)) and px > 0 and q.get("quality_status") != "UNAVAILABLE":
            live_px = float(px)
            if isinstance(q.get("change_percent"), (int, float)):
                live_chg = float(q["change_percent"])
            if isinstance(q.get("high"), (int, float)) and q["high"] > 0:
                live_hi = float(q["high"])
    except Exception:
        live_px = None

    # Fast path: symbol already exists in precomputed R2/local snapshot
    matched_item = next(
        (it for it in (snap.get("items") or []) if it.get("symbol") == canonical),
        None,
    )
    cached_proj = (snap.get("projections") or {}).get(canonical)
    if matched_item and cached_proj:
        proj = reanchor_projection_to_spot(cached_proj, live_px) if (reanchor_live and live_px) else cached_proj
        q_gate = snap.get("quality_gate") or evaluate_model_quality_gate(snap.get("oos_scorecard"))
        s_meta = snap.get("snapshot_meta") or _build_snapshot_meta(snap, source="PRECOMPUTED_SNAPSHOT")
        tb_spec = snap.get("triple_barrier_spec") or {
            "up_atr_mult": 1.8,
            "down_atr_mult": 1.3,
            "horizon_days": int(matched_item.get("horizon_days") or 10),
        }
        m_card = snap.get("model_card") or build_standardized_model_card(
            model_version=snap.get("model_version") or MODEL_VERSION,
            generated_at=snap.get("generated_at"),
            data_cutoff_date=snap.get("data_cutoff_date"),
            horizon_days=int(tb_spec.get("horizon_days") or 10),
            oos_scorecard=snap.get("oos_scorecard"),
            quality_gate=q_gate,
            symbols_count=len(snap.get("items") or []),
        )
        edge_pp = matched_item.get("net_edge_pp")
        if edge_pp is None and isinstance(matched_item.get("net_edge"), (int, float)):
            edge_pp = round(float(matched_item["net_edge"]) * 100.0, 2)
        return {
            "available": True,
            "source": "PRECOMPUTED_SNAPSHOT",
            "symbol": canonical,
            "market": ident["market"],
            "model_version": snap.get("model_version", MODEL_VERSION),
            "generated_at": snap.get("generated_at"),
            "data_cutoff_date": snap.get("data_cutoff_date"),
            "snapshot_meta": s_meta,
            "triple_barrier_spec": tb_spec,
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card.get("formal_signal_block_reason"),
            "prediction": {
                **matched_item,
                "net_edge_pp": edge_pp,
                "up_atr_mult": matched_item.get("up_atr_mult", 1.8),
                "down_atr_mult": matched_item.get("down_atr_mult", 1.3),
                "live_price": round(live_px, 4) if live_px else matched_item.get("last_close"),
                "formal_signal_eligible": False,
                "cycle_support_window": (proj or {}).get("cycle_support_window") or matched_item.get("cycle_support_window"),
                "cycle_resistance_window": (proj or {}).get("cycle_resistance_window") or matched_item.get("cycle_resistance_window"),
            },
            "spacetime_15d": proj,
            "oos_scorecard": snap.get("oos_scorecard"),
            "feature_importance": snap.get("feature_importance", []),
            "disclaimer": snap.get("disclaimer"),
        }

    # On-demand single-symbol path: fetch closed 5y bars so OOS calibration gate has full history (QPR-012)
    bars = gateway.get_historical_bars(canonical, period="5y", interval="1d", closed_only=True) or []
    if len(bars) < 55:
        q_gate = evaluate_model_quality_gate(None, single_symbol_mode=True)
        m_card = build_standardized_model_card(
            generated_at=datetime.now(timezone.utc).isoformat(),
            quality_gate=q_gate,
            symbols_count=1 if bars else 0,
        )
        return {
            "available": False,
            "symbol": canonical,
            "market": ident["market"],
            "model_version": MODEL_VERSION,
            "reason": f"历史有效日线不足（{len(bars)} < 55），暂无法计算周期推演与校准概率",
            "quality_gate": q_gate,
            "model_card": m_card,
            "formal_signal_eligible": False,
            "formal_signal_block_reason": m_card["formal_signal_block_reason"],
            "snapshot_meta": _build_snapshot_meta(None, source="ON_DEMAND_SINGLE_SYMBOL"),
            "triple_barrier_spec": {"up_atr_mult": 1.8, "down_atr_mult": 1.3, "horizon_days": 10},
            "prediction": None,
            "spacetime_15d": None,
            "oos_scorecard": None,
            "feature_importance": [],
        }

    vix_snap = peek_cached_vix_regime() or {}
    crash_info = evaluate_crash_halt(
        canonical, bars[-40:], live_price=live_px, live_change_pct=live_chg, intraday_high=live_hi
    )
    regime_brake = bool(vix_snap.get("state") == "BACKWARDATION_BRAKE" or crash_info.get("halt_active"))

    mini_bars = {canonical: bars}
    for helper in ("SPY", "^VIX", "^VIX3M"):
        try:
            hb = gateway.get_historical_bars(helper, period="2y", interval="1d", closed_only=True) or []
            if len(hb) >= 30:
                mini_bars[helper] = hb
        except Exception:
            pass

    adhoc = train_and_build_radar_from_bars(
        mini_bars,
        horizon=10,
        regime_brake=regime_brake,
        persist=False,
        target_symbols=[canonical],
    )
    pred_item = next((it for it in (adhoc.get("items") or []) if it.get("symbol") == canonical), None)
    proj = (adhoc.get("projections") or {}).get(canonical) or compute_15d_spacetime_projection(
        bars, symbol=canonical, horizon_days=15, regime_brake=regime_brake
    )
    if reanchor_live and live_px and proj.get("available"):
        proj = reanchor_projection_to_spot(proj, live_px)

    q_gate = adhoc.get("quality_gate") or evaluate_model_quality_gate(adhoc.get("oos_scorecard"), single_symbol_mode=True)
    m_card = adhoc.get("model_card") or build_standardized_model_card(
        model_version=MODEL_VERSION,
        generated_at=adhoc.get("generated_at") or datetime.now(timezone.utc).isoformat(),
        data_cutoff_date=adhoc.get("data_cutoff_date") or (bars[-1].get("date") if bars else None),
        horizon_days=10,
        oos_scorecard=adhoc.get("oos_scorecard"),
        quality_gate=q_gate,
        symbols_count=1,
    )
    return {
        "available": bool(pred_item or proj.get("available")),
        "source": "ON_DEMAND_SINGLE_SYMBOL",
        "symbol": canonical,
        "market": ident["market"],
        "model_version": MODEL_VERSION,
        "generated_at": adhoc.get("generated_at") or datetime.now(timezone.utc).isoformat(),
        "data_cutoff_date": adhoc.get("data_cutoff_date") or (bars[-1].get("date") if bars else None),
        "snapshot_meta": adhoc.get("snapshot_meta") or _build_snapshot_meta(adhoc, source="ON_DEMAND_SINGLE_SYMBOL"),
        "triple_barrier_spec": adhoc.get("triple_barrier_spec") or {"up_atr_mult": 1.8, "down_atr_mult": 1.3, "horizon_days": 10},
        "quality_gate": q_gate,
        "model_card": m_card,
        "formal_signal_eligible": False,
        "formal_signal_block_reason": m_card.get("formal_signal_block_reason"),
        "prediction": (
            {
                **pred_item,
                "live_price": round(live_px, 4) if live_px else pred_item.get("last_close"),
                "formal_signal_eligible": False,
                "cycle_support_window": (proj or {}).get("cycle_support_window") or pred_item.get("cycle_support_window"),
                "cycle_resistance_window": (proj or {}).get("cycle_resistance_window") or pred_item.get("cycle_resistance_window"),
            }
            if pred_item
            else None
        ),
        "spacetime_15d": proj,
        "oos_scorecard": adhoc.get("oos_scorecard"),
        "feature_importance": adhoc.get("feature_importance", []),
        "disclaimer": "概率推演基于历史已完成样本的三重屏障校准统计（上轨 1.8×ATR / 下轨 1.3×ATR），不构成确定性收益承诺或自动交易指令。",
    }
