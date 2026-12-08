"""服务端策略评级（Server-side strategy verdict）· Phase 0 修复

产品红线：**策略评级只能由服务端计算，客户端写入的 verdict 一律忽略。**
正式提醒（FORMAL_NOTIFY / FORMAL 信号）必须同时满足：来源可信 + 证据完整 + PASS。

历史漏洞（本次修复）：`POST /api/engine/versions` 直接信任请求体里的 `verdict`，
并把 `lifecycle_status` 硬编码成 `VALIDATED`；`POST /api/engine/deployments` 只检查
这个客户端可写的 verdict。于是"verdict=PASS + 零指标"就能创建正式通知部署并产出
classification=FORMAL 的信号（审计员已用脚本复现）。

本模块只做确定性计算：输入已固化的 IS/OOS/Holdout/全样本指标，输出
PASS / WARN / REJECT 与人类可读理由。没有任何随机、网络或客户端输入。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

# 与 strategy_lab/registry.py 的 DEFAULT_FROZEN_THRESHOLDS 保持一致（服务端准入口径）。
MIN_OOS_TRADES_DAILY = 20
MIN_OOS_TRADES_INTRADAY = 30
MIN_OOS_SHARPE = 0.60
MIN_DSR_PCT = 90.0
MAX_PBO = 0.35
MAX_LOOKAHEAD_FLIPS = 0
MIN_STRESS_2X_RETURN_PCT = 0.0
MAX_DRAWDOWN_PCT = 35.0
MIN_RETURN_PCT = 0.0

REQUIRED_OOS_FIELDS = ("sharpe_ratio", "total_return_pct", "max_drawdown_pct")
TRADE_COUNT_FIELDS = ("trade_count", "closed_trade_count", "total_trades", "n_trades")


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _trade_count(metrics: Mapping[str, Any]) -> Optional[float]:
    for key in TRADE_COUNT_FIELDS:
        if key in metrics:
            val = _num(metrics.get(key))
            if val is not None:
                return val
    return None


def _is_intraday(interval: str) -> bool:
    return str(interval or "1d").strip().lower() not in ("1d", "1wk", "1mo", "daily", "weekly", "monthly")


def evaluate_strategy_evidence(
    *,
    metrics_is: Any = None,
    metrics_oos: Any = None,
    metrics_holdout: Any = None,
    metrics_full: Any = None,
    interval: str = "1d",
) -> Dict[str, Any]:
    """Compute the authoritative verdict from frozen metrics only.

    Returns:
        {
          "verdict": "PASS" | "WARN" | "REJECT",
          "summary_zh": str,            # 一句人话解释
          "checks": {...},              # 逐项检查结果，便于审计
          "evidence_complete": bool,    # 是否具备正式信号所需证据
          "formal_eligible": bool,      # 是否允许进入正式提醒
        }
    """
    oos = metrics_oos if isinstance(metrics_oos, Mapping) else {}
    holdout = metrics_holdout if isinstance(metrics_holdout, Mapping) else {}
    full = metrics_full if isinstance(metrics_full, Mapping) else {}
    is_ = metrics_is if isinstance(metrics_is, Mapping) else {}

    checks: Dict[str, Any] = {}
    failures: list[str] = []
    warnings: list[str] = []

    missing = [f for f in REQUIRED_OOS_FIELDS if _num(oos.get(f)) is None]
    checks["oos_fields_present"] = not missing
    if missing:
        warnings.append("样本外指标缺失（" + "、".join(missing) + "）")

    trades = _trade_count(oos)
    min_trades = MIN_OOS_TRADES_INTRADAY if _is_intraday(interval) else MIN_OOS_TRADES_DAILY
    checks["oos_trade_count"] = trades
    checks["min_trades_required"] = min_trades
    if trades is None:
        warnings.append("样本外交易次数未知")
    elif trades < min_trades:
        warnings.append(f"样本外仅 {trades:g} 笔（门槛 {min_trades} 笔）")

    sharpe = _num(oos.get("sharpe_ratio"))
    checks["oos_sharpe"] = sharpe
    if sharpe is not None:
        if sharpe < 0:
            failures.append(f"样本外 Sharpe {sharpe:.2f} 为负")
        elif sharpe < MIN_OOS_SHARPE:
            warnings.append(f"样本外 Sharpe {sharpe:.2f} 低于 {MIN_OOS_SHARPE:.2f}")

    ret = _num(oos.get("total_return_pct"))
    checks["oos_return_pct"] = ret
    if ret is not None and ret <= MIN_RETURN_PCT:
        failures.append(f"样本外净收益 {ret:.2f}% 不高于 0")

    dd = _num(oos.get("max_drawdown_pct"))
    checks["oos_max_drawdown_pct"] = dd
    if dd is not None and abs(dd) > MAX_DRAWDOWN_PCT:
        failures.append(f"样本外最大回撤 {abs(dd):.1f}% 超过 {MAX_DRAWDOWN_PCT:.0f}%")

    # 未来函数：任何一份指标里出现 >0 的 lookahead_flips 都直接否决
    flips_seen: Dict[str, float] = {}
    for label, blob in (("is", is_), ("oos", oos), ("holdout", holdout), ("full", full)):
        val = _num(blob.get("lookahead_flips"))
        if val is not None:
            flips_seen[label] = val
    checks["lookahead_flips"] = flips_seen
    if any(v > MAX_LOOKAHEAD_FLIPS for v in flips_seen.values()):
        failures.append("前缀截断检验发现未来函数（lookahead_flips > 0）")

    # 过拟合控制：DSR / PBO / 成本压力，有就必须达标
    dsr = _num(oos.get("dsr_pct")) if _num(oos.get("dsr_pct")) is not None else _num(full.get("dsr_pct"))
    checks["dsr_pct"] = dsr
    if dsr is None:
        warnings.append("缺少 DSR（紧缩夏普）证据")
    elif dsr < MIN_DSR_PCT:
        warnings.append(f"DSR {dsr:.1f}% 低于 {MIN_DSR_PCT:.0f}%")

    pbo = _num(oos.get("pbo")) if _num(oos.get("pbo")) is not None else _num(full.get("pbo"))
    checks["pbo"] = pbo
    if pbo is not None:
        if pbo > 0.60:
            failures.append(f"PBO {pbo:.2f} 显示严重过拟合")
        elif pbo > MAX_PBO:
            warnings.append(f"PBO {pbo:.2f} 高于 {MAX_PBO:.2f}")

    stress = _num(oos.get("stress_2x_return_pct"))
    if stress is None:
        stress = _num(full.get("stress_2x_return_pct"))
    checks["stress_2x_return_pct"] = stress
    if stress is None:
        warnings.append("缺少两倍交易成本压力测试")
    elif stress < MIN_STRESS_2X_RETURN_PCT:
        failures.append(f"两倍成本压力下净收益 {stress:.2f}% 为负")

    # 独立保留区（Holdout）是 PASS 的必要条件
    holdout_sharpe = _num(holdout.get("sharpe_ratio"))
    checks["holdout_sharpe"] = holdout_sharpe
    holdout_present = bool(holdout) and holdout_sharpe is not None
    if not holdout_present:
        warnings.append("缺少独立保留区（Holdout）验证")
    elif holdout_sharpe < 0:
        failures.append(f"独立保留区 Sharpe {holdout_sharpe:.2f} 为负")

    # 核心证据 = 样本外三项指标 + 最低成交笔数 + 独立保留区。缺任何一项都只能研究观察。
    core_complete = (
        not missing
        and trades is not None
        and trades >= min_trades
        and sharpe is not None
        and ret is not None
        and dd is not None
        and holdout_present
        and not any(v > MAX_LOOKAHEAD_FLIPS for v in flips_seen.values())
    )
    anti_overfit_present = dsr is not None and pbo is not None and stress is not None
    checks["anti_overfit_evidence_present"] = anti_overfit_present
    if not anti_overfit_present:
        warnings.append("未提供 DSR/PBO/两倍成本压力证据（已记录为缺口，不阻断准入）")

    # 门槛未达标（但未到否决线）会让证据"不完整"，只能研究观察。
    threshold_missed = (
        (sharpe is not None and sharpe < MIN_OOS_SHARPE)
        or (trades is not None and trades < min_trades)
        or (dsr is not None and dsr < MIN_DSR_PCT)
        or (pbo is not None and MAX_PBO < pbo <= 0.60)
        or (stress is not None and stress < MIN_STRESS_2X_RETURN_PCT)
    )
    evidence_complete = bool(core_complete and not threshold_missed)

    if failures:
        verdict = "REJECT"
        summary = "未通过：" + "；".join(failures[:3])
    elif not evidence_complete:
        verdict = "WARN"
        summary = "证据不足，只能作为研究观察：" + "；".join(warnings[:4])
    else:
        verdict = "PASS"
        extras = []
        if dsr is not None:
            extras.append(f"DSR {dsr:.0f}%")
        if pbo is not None:
            extras.append(f"PBO {pbo:.2f}")
        if stress is not None:
            extras.append(f"两倍成本净收益 {stress:+.2f}%")
        summary = (
            f"通过：样本外 {trades:g} 笔、Sharpe {sharpe:.2f}、最大回撤 {abs(dd):.1f}%、"
            f"保留区 Sharpe {holdout_sharpe:.2f}"
            + ("；" + "、".join(extras) if extras else "；未提供 DSR/PBO/两倍成本证据")
        )

    return {
        "verdict": verdict,
        "summary_zh": summary,
        "checks": checks,
        "evidence_complete": bool(evidence_complete),
        "anti_overfit_evidence_present": bool(anti_overfit_present),
        "formal_eligible": verdict == "PASS" and evidence_complete,
    }


def evaluate_version_row(row: Any) -> Dict[str, Any]:
    """Recompute the verdict for a persisted `EngineStrategyVersion` row."""
    import json

    def _load(raw: Any) -> Any:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    return evaluate_strategy_evidence(
        metrics_is=_load(getattr(row, "metrics_is_json", None)),
        metrics_oos=_load(getattr(row, "metrics_oos_json", None)),
        metrics_holdout=_load(getattr(row, "metrics_holdout_json", None)),
        metrics_full=_load(getattr(row, "metrics_full_json", None)),
        # 周期必须来自冻结时的固化值：分钟策略按 30 笔门槛，不能因为复核入口不知道周期
        # 就退回日线的 20 笔（那等于放宽准入）。
        interval=str(getattr(row, "interval", None) or "1d"),
    )


__all__ = [
    "evaluate_strategy_evidence",
    "evaluate_version_row",
    "MIN_OOS_SHARPE",
    "MIN_OOS_TRADES_DAILY",
    "MIN_OOS_TRADES_INTRADAY",
    "MAX_DRAWDOWN_PCT",
]
