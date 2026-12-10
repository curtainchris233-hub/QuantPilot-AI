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

    # 未来函数：正式证据必须明确记录 0 次泄漏。字段缺失本身也是证据缺口，
    # 不能把“没有检查”误当成“没有发现问题”。
    flips_seen: Dict[str, float] = {}
    for label, blob in (("is", is_), ("oos", oos), ("holdout", holdout), ("full", full)):
        val = _num(blob.get("lookahead_flips"))
        if val is not None:
            flips_seen[label] = val
    checks["lookahead_flips"] = flips_seen
    checks["lookahead_audit_present"] = bool(flips_seen)
    if any(v > MAX_LOOKAHEAD_FLIPS for v in flips_seen.values()):
        failures.append("前缀截断检验发现未来函数（lookahead_flips > 0）")
    elif not flips_seen:
        warnings.append("缺少前缀截断未来函数检验")

    # 过拟合与成本控制是正式信号的必要证据；缺失时只能研究观察。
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
    anti_overfit_passed = (
        dsr is not None
        and dsr >= MIN_DSR_PCT
        and pbo is not None
        and pbo <= MAX_PBO
        and stress is not None
        and stress >= MIN_STRESS_2X_RETURN_PCT
    )
    checks["anti_overfit_evidence_present"] = anti_overfit_present
    checks["anti_overfit_evidence_passed"] = anti_overfit_passed
    if not anti_overfit_present:
        warnings.append("缺少 DSR、PBO 或两倍成本压力证据")

    # 门槛未达标（但未到否决线）会让证据"不完整"，只能研究观察。
    threshold_missed = (
        (sharpe is not None and sharpe < MIN_OOS_SHARPE)
        or (trades is not None and trades < min_trades)
        or (dsr is not None and dsr < MIN_DSR_PCT)
        or (pbo is not None and MAX_PBO < pbo <= 0.60)
        or (stress is not None and stress < MIN_STRESS_2X_RETURN_PCT)
    )
    evidence_complete = bool(
        core_complete
        and bool(flips_seen)
        and anti_overfit_present
        and anti_overfit_passed
        and not threshold_missed
    )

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


def _load_json(raw: Any) -> Any:
    if not raw:
        return None
    try:
        import json

        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _evidence_request_for_row(row: Any) -> Dict[str, Any]:
    params = _load_json(getattr(row, "params_json", None))
    evidence_config = _load_json(getattr(row, "evidence_config_json", None))
    execution_config = _load_json(getattr(row, "evidence_execution_config_json", None))
    universe_symbols = _load_json(getattr(row, "evidence_universe_symbols_json", None))
    return {
        "evidence_run_id": str(getattr(row, "evidence_run_id", None) or "").strip() or None,
        "expected_kind": str(getattr(row, "kind", None) or ""),
        "expected_code_hash": str(getattr(row, "code_hash", None) or ""),
        "expected_params": params if isinstance(params, Mapping) else {},
        "expected_interval": str(getattr(row, "interval", None) or "1d"),
        "expected_universe_ref": str(getattr(row, "universe_ref", None) or ""),
        "expected_config": evidence_config if isinstance(evidence_config, Mapping) else None,
        "expected_config_fingerprint": str(
            getattr(row, "evidence_config_fingerprint", None) or ""
        )
        or None,
        "expected_execution_config": execution_config
        if isinstance(execution_config, Mapping)
        else None,
        "expected_execution_config_fingerprint": str(
            getattr(row, "evidence_execution_config_fingerprint", None) or ""
        )
        or None,
        "expected_dataset_content_fingerprint": str(
            getattr(row, "evidence_dataset_fingerprint", None) or ""
        )
        or None,
        "expected_universe_symbols": universe_symbols
        if isinstance(universe_symbols, list)
        else None,
    }


def evaluate_version_row(row: Any, *, evidence: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Recompute a persisted version's verdict from its immutable server evidence.

    A row's copied metric JSON is display-only. If the evidence run is missing,
    deleted, malformed, or no longer matches the version's code/params/interval/
    universe, the row immediately loses formal-signal eligibility.
    """
    from engine.evidence_provenance import load_verified_evidence

    params = _load_json(getattr(row, "params_json", None))
    interval = str(getattr(row, "interval", None) or "1d")
    evidence_run_id = str(getattr(row, "evidence_run_id", None) or "").strip() or None
    evidence_config = _load_json(getattr(row, "evidence_config_json", None))
    execution_config = _load_json(getattr(row, "evidence_execution_config_json", None))
    universe_symbols = _load_json(getattr(row, "evidence_universe_symbols_json", None))
    verified = (
        dict(evidence)
        if isinstance(evidence, Mapping)
        else load_verified_evidence(
            evidence_run_id,
            expected_kind=str(getattr(row, "kind", None) or ""),
            expected_code_hash=str(getattr(row, "code_hash", None) or ""),
            expected_params=params if isinstance(params, Mapping) else {},
            expected_interval=interval,
            expected_universe_ref=str(getattr(row, "universe_ref", None) or ""),
            expected_config=evidence_config
            if isinstance(evidence_config, Mapping)
            else None,
            expected_config_fingerprint=str(
                getattr(row, "evidence_config_fingerprint", None) or ""
            )
            or None,
            expected_execution_config=execution_config
            if isinstance(execution_config, Mapping)
            else None,
            expected_execution_config_fingerprint=str(
                getattr(row, "evidence_execution_config_fingerprint", None) or ""
            )
            or None,
            expected_dataset_content_fingerprint=str(
                getattr(row, "evidence_dataset_fingerprint", None) or ""
            )
            or None,
            expected_universe_symbols=universe_symbols
            if isinstance(universe_symbols, list)
            else None,
        )
    )
    if not verified["ok"]:
        result = evaluate_strategy_evidence(interval=interval)
        result["verdict"] = "WARN"
        result["evidence_complete"] = False
        result["formal_eligible"] = False
        result["summary_zh"] = f"服务端证据无法验收：{verified['message_zh']} 该版本只能作为研究观察。"
        result["checks"]["evidence_run_id"] = evidence_run_id
        result["checks"]["evidence_verified"] = False
        result["checks"]["evidence_issue"] = verified["code"]
        return result

    result = evaluate_strategy_evidence(
        metrics_is=verified["metrics_is"],
        metrics_oos=verified["metrics_oos"],
        metrics_holdout=verified["metrics_holdout"],
        metrics_full=verified["metrics_full"],
        # 周期必须来自冻结时的固化值：分钟策略按 30 笔门槛，不能因为复核入口不知道周期
        # 就退回日线的 20 笔（那等于放宽准入）。
        interval=interval,
    )
    result["checks"]["evidence_run_id"] = evidence_run_id
    result["checks"]["evidence_verified"] = True
    result["checks"]["evidence_formal_eligible"] = bool(verified.get("formal_eligible"))
    audit = verified.get("audit") if isinstance(verified.get("audit"), Mapping) else {}
    result["checks"]["evidence_data_source"] = audit.get("data_source")
    result["checks"]["evidence_config_fingerprint"] = audit.get("evidence_config_fingerprint")
    result["checks"]["evidence_execution_config_fingerprint"] = audit.get(
        "execution_config_fingerprint"
    )
    result["checks"]["evidence_dataset_fingerprint"] = audit.get("dataset_content_fingerprint")
    result["checks"]["evidence_as_of"] = audit.get("data_as_of")
    result["checks"]["evidence_formal_blocks"] = list(audit.get("formal_blocks") or [])
    if not verified.get("formal_eligible"):
        if result["verdict"] != "REJECT":
            result["verdict"] = "WARN"
            result["summary_zh"] = f"{verified['message_zh']} 当前只能作为研究观察。"
        result["evidence_complete"] = False
        result["formal_eligible"] = False
        result["checks"]["evidence_issue"] = verified.get("code")
    return result


def evaluate_version_rows(rows: Any) -> Dict[int, Dict[str, Any]]:
    """Evaluate a page of versions with one evidence-ledger query."""
    from engine.evidence_provenance import load_verified_evidence_batch

    row_list = list(rows or [])
    requests = []
    for index, row in enumerate(row_list):
        requests.append({**_evidence_request_for_row(row), "request_key": str(index)})
    evidence_by_index = load_verified_evidence_batch(requests)
    results: Dict[int, Dict[str, Any]] = {}
    for index, row in enumerate(row_list):
        results[int(row.id)] = evaluate_version_row(row, evidence=evidence_by_index.get(str(index)))
    return results


__all__ = [
    "evaluate_strategy_evidence",
    "evaluate_version_row",
    "evaluate_version_rows",
    "MIN_OOS_SHARPE",
    "MIN_OOS_TRADES_DAILY",
    "MIN_OOS_TRADES_INTRADAY",
    "MAX_DRAWDOWN_PCT",
]
