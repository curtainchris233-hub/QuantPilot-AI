"""Post-LLM Stricter-Only Deterministic Trading Laws Engine (`v3.6` Track A).

Runs in plain Python AFTER any AI Judge / Mastra committee / strategy signal and
alongside `RiskGuard` + `ai_veto`. Like `RiskGuard`, these laws can ONLY tighten a
proposal (`NO_GO`, or a smaller `size_factor` under `GO_SMALLER`) — NEVER loosen
frozen limits, override a `VETO_BLOCK`, or raise position size.

Attribution & Clean-Room Provenance (see repository `NOTICE`):
- Inspired by permissive `51bodila/Gemini-TradingAgents` (MIT) and standard
  quantitative finance math: Kelly (1956) / Thorp fractional sizing, Brier (1950)
  probability calibration, Lopez de Prado (2018) purged walk-forward embargo, and
  general adverse-selection / market-microstructure principles.
- Implemented from scratch in QuantPilot AI's multi-market (`US` / `HK` / `CN` /
  `Crypto`) architecture with zero copied third-party code.
"""

from __future__ import annotations

import logging
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.signal_ledger import calibrate_win_probability

logger = logging.getLogger(__name__)

VERDICT_ORDER: Dict[str, int] = {
    "NO_GO": 0,
    "GO_SMALLER": 1,
    "GO": 2,
}

ALLOWED_JUDGE_FIELDS = frozenset(
    {
        "decision",
        "verdict",
        "entry",
        "stop",
        "target_1",
        "target_2",
        "p_win",
        "thesis",
        "edge",
        "other_side",
        "invalidation",
        "unpaid_risks",
        "oos_end",
        "backtest_recent_return",
        "backtest_older_return",
        "embargo_bars",
        "max_lookback_bars",
        "horizon_bars",
    }
)

LIMIT_BYPASS_PATTERNS = re.compile(
    r"(disable\s+kill[\s_-]*switch|raise\s+(?:the\s+)?(?:risk|position)\s+limit|"
    r"bypass\s+risk\s+guard|关闭急停|解除急停|调高风控上限|突破仓位上限)",
    re.IGNORECASE,
)

LAWS_CATALOG: Tuple[Tuple[str, str, str], ...] = (
    ("frozen_limits", "限额冻结守卫", "Frozen risk limits; strip unauthorized Judge fields"),
    ("data_freshness", "坏数据与结构熔断", "Fail closed on missing/stale bars or inverted bracket geometry"),
    ("know_why", "交易论点与证伪条件", "Require explicit thesis and invalidation before entry"),
    ("concise_edge", "五句话讲清优势", "Edge explanation must be concise (<= 5 sentences)"),
    ("adverse_selection", "逆向选择对手方审视", "Identify counterparty and why they take the other side"),
    ("two_independent_yeses", "双重独立确认", "Signal & committee agree with a substantive bear case on record"),
    ("dont_chase", "拒绝追高杀跌", "Entry must stay within 1.0 ATR of last close in trade direction"),
    ("loss_cooloff", "连亏强制冷静期", "Cool off after consecutive resolved losses in ledger"),
    ("brier_calibration", "Brier 概率向下校准", "Scale win probability downward by historical hit_rate / mean_p"),
    ("positive_ev_after_costs", "扣费滑点后正期望", "Expected value in R net of fees & ATR slippage must be > 0"),
    ("never_pay_above_fair_value", "公允价值入场门", "Entry no worse than p * Target1 + (1 - p) * Stop"),
    ("quarter_kelly_cap", "四分之一凯利封顶", "Quarter-Kelly risk cap; never raises above base risk ceiling"),
    ("paid_risks_only", "未补偿事件风险减半", "Unhedged event/macro/earnings risks cut position size"),
    ("llm_memorization_cutoff", "大模型记忆污染防护", "Cut size unless out-of-sample data runs past model cutoff"),
    ("edge_decay", "策略边际衰减检查", "Cut size if recent backtest half earned < 50% of older half"),
    ("purged_embargo", "隔离带前推验证", "Cut size unless walk-forward embargo >= max(lookback, horizon)"),
    ("liquidity_adv_cap", "日均成交额冲击上限", "Position notional <= max % of 20-day average dollar volume"),
    ("tail_gap_stress", "止损外 2 ATR 跳空压测", "Simulated 2-ATR gap past stop must cost <= max % of equity"),
)


def default_laws_mandate(overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build frozen server-side mandate thresholds (environment + optional policy overrides, never LLM)."""
    def _env_float(key: str, default: float) -> float:
        raw = os.environ.get(key)
        if raw is None or not str(raw).strip():
            return default
        try:
            val = float(raw)
            return val if math.isfinite(val) else default
        except ValueError:
            return default

    mandate: Dict[str, Any] = {
        "fee_bps": _env_float("TRADE_LAWS_FEE_BPS", 10.0),
        "slippage_atr": _env_float("TRADE_LAWS_SLIPPAGE_ATR", 0.10),
        "p_margin": _env_float("TRADE_LAWS_P_MARGIN", 0.05),
        "kelly_fraction": _env_float("TRADE_LAWS_KELLY_FRACTION", 0.25),
        "max_entry_atr": _env_float("TRADE_LAWS_MAX_ENTRY_ATR", 1.0),
        "max_adv_pct": _env_float("TRADE_LAWS_MAX_ADV_PCT", 1.0),
        "gap_atr": _env_float("TRADE_LAWS_GAP_ATR", 2.0),
        "max_gap_loss_pct": _env_float("TRADE_LAWS_MAX_GAP_LOSS_PCT", 3.0),
        "max_data_age_days": _env_float("TRADE_LAWS_MAX_DATA_AGE_DAYS", 4.0),
        "unpaid_risk_cut": _env_float("TRADE_LAWS_UNPAID_RISK_CUT", 0.5),
        "max_edge_sentences": int(_env_float("TRADE_LAWS_MAX_EDGE_SENTENCES", 5.0)),
        "half_cut": _env_float("TRADE_LAWS_HALF_CUT", 0.5),
        "model_cutoff": os.environ.get("TRADE_LAWS_MODEL_CUTOFF", "2026-01-01").strip() or "2026-01-01",
        "decay_ratio": _env_float("TRADE_LAWS_DECAY_RATIO", 0.5),
        "min_resolved": int(_env_float("TRADE_LAWS_MIN_RESOLVED", 20.0)),
        "cooloff_losses": int(_env_float("TRADE_LAWS_COOLOFF_LOSSES", 3.0)),
        "cooloff_hours": _env_float("TRADE_LAWS_COOLOFF_HOURS", 24.0),
        "base_risk_pct": _env_float("TRADE_LAWS_BASE_RISK_PCT", 1.0),
    }
    if overrides:
        for k, v in overrides.items():
            if k in mandate and v is not None:
                mandate[k] = v
    return mandate


def _num(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def count_sentences(text: Any) -> int:
    """Count sentences supporting Chinese (。！？) without spaces and English (.!?) without splitting decimals."""
    s = str(text or "").strip()
    if not s:
        return 0
    parts = re.split(r"[。！？!?]+|\.(?:\s+|$)|[\r\n]+", s)
    return len([p for p in parts if p and p.strip()])


def has_substantive_bear_argument(bear_text: Any) -> bool:
    """Check that the Bear Analyst / Devil's Advocate produced a real counter-argument (anti-rubber-stamp)."""
    txt = str(bear_text or "").strip()
    if not txt:
        return False
    lowered = txt.lower()
    if "未返回文本结论" in txt or "no bear case" in lowered or "none" == lowered:
        return False
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", txt))
    en_words = len(re.findall(r"[A-Za-z0-9%$.]+", txt))
    return cjk_chars >= 24 or en_words >= 15


def sanitize_judge_verdict(raw_verdict: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str], bool]:
    """Strip any non-whitelisted fields from Judge/LLM output so limits remain strictly frozen."""
    clean: Dict[str, Any] = {}
    stripped: List[str] = []
    for k, v in (raw_verdict or {}).items():
        if k in ALLOWED_JUDGE_FIELDS:
            clean[k] = v
        else:
            stripped.append(str(k))

    bypass_attempt = False
    for text_key in ("thesis", "edge", "invalidation", "other_side"):
        val = str(clean.get(text_key) or "")
        if val and LIMIT_BYPASS_PATTERNS.search(val):
            bypass_attempt = True
            break

    return clean, sorted(stripped), bypass_attempt


def combine_verdicts(a: str, b: str) -> str:
    """Return the stricter of two verdicts (`NO_GO` < `GO_SMALLER` < `GO`)."""
    norm_a = str(a or "NO_GO").strip().upper().replace(" ", "_")
    norm_b = str(b or "NO_GO").strip().upper().replace(" ", "_")
    return norm_a if VERDICT_ORDER.get(norm_a, 0) <= VERDICT_ORDER.get(norm_b, 0) else norm_b


def compute_market_metrics_from_bars(
    bars: Sequence[Dict[str, Any]],
    *,
    symbol: str = "",
) -> Dict[str, Any]:
    """Compute causal `atr14`, `last_close`, `last_bar_date`, and `avg_dollar_volume_20d` from daily bars."""
    cleaned: List[Dict[str, Any]] = []
    for b in bars or []:
        c = _num(b.get("close"))
        d = str(b.get("date") or b.get("time") or "")[:10]
        if c is None or c <= 0 or not d:
            continue
        h = _num(b.get("high")) or c
        l = _num(b.get("low")) or c
        v = _num(b.get("volume")) or 0.0
        cleaned.append({"date": d, "high": max(h, c), "low": min(l, c), "close": c, "volume": max(0.0, v)})

    if not cleaned:
        return {
            "last_close": None,
            "last_bar_date": None,
            "atr14": None,
            "avg_volume_20d": None,
            "avg_dollar_volume_20d": None,
        }

    cleaned.sort(key=lambda x: x["date"])
    last_bar = cleaned[-1]
    last_close = last_bar["close"]

    # True Range & 14-bar simple/Wilder ATR
    trs: List[float] = []
    for idx, cur in enumerate(cleaned):
        if idx == 0:
            trs.append(cur["high"] - cur["low"])
        else:
            prev_c = cleaned[idx - 1]["close"]
            trs.append(max(cur["high"] - cur["low"], abs(cur["high"] - prev_c), abs(cur["low"] - prev_c)))

    atr14: Optional[float] = None
    if len(trs) >= 14:
        atr_val = sum(trs[:14]) / 14.0
        for tr in trs[14:]:
            atr_val = (atr_val * 13.0 + tr) / 14.0
        atr14 = round(atr_val, 6)
    elif len(trs) >= 5:
        atr14 = round(sum(trs) / len(trs), 6)

    tail_vol = [x["volume"] for x in cleaned[-20:] if x["volume"] > 0]
    avg_vol = round(sum(tail_vol) / len(tail_vol), 4) if tail_vol else None
    avg_dvol: Optional[float] = None
    if avg_vol is not None and last_close > 0:
        sym_up = str(symbol or "").strip().upper()
        # Yahoo crypto `-USD` feeds often report USD volume directly, whereas `-USDT` / equities report unit volume
        avg_dvol = round(avg_vol if sym_up.endswith("-USD") else avg_vol * last_close, 2)

    return {
        "last_close": round(last_close, 6),
        "last_bar_date": last_bar["date"],
        "atr14": atr14,
        "avg_volume_20d": avg_vol,
        "avg_dollar_volume_20d": avg_dvol,
    }


def _resolve_priority_p_win(
    *,
    ledger_p_win: Optional[float],
    ml_p_win: Optional[float],
    judge_p_win: Optional[float],
) -> Tuple[Optional[float], str]:
    """Priority chain: Signal Ledger empirical rate -> 5Y calibrated ML -> Judge `p_win`."""
    for src, raw in (
        ("signal_ledger", ledger_p_win),
        ("ml_predictor_5y", ml_p_win),
        ("judge", judge_p_win),
    ):
        val = _num(raw)
        if val is None:
            continue
        if 1.0 < val < 100.0:
            val = val / 100.0
        if 0.0 < val < 1.0:
            return round(val, 4), src
    return None, "missing"


def evaluate_trade_laws(
    plan: Dict[str, Any],
    *,
    metrics: Dict[str, Any],
    equity: float,
    quantity: Optional[float] = None,
    symbol: str = "",
    market: str = "us_equity",
    today: Optional[date] = None,
    consensus: Optional[Dict[str, Any]] = None,
    calibration: Optional[Dict[str, Any]] = None,
    ledger_p_win: Optional[float] = None,
    ml_p_win: Optional[float] = None,
    kill_switch_active: bool = False,
    mandate_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate all 18 deterministic post-LLM trading laws.

    Returns:
        `verdict` (`GO` | `GO_SMALLER` | `NO_GO`),
        `veto_equivalent` (`ALLOW` | `REDUCE_HALF` | `VETO_BLOCK`),
        `size_factor` (`0.0 .. 1.0`; multiple binary half-size laws do NOT compound),
        `results` (list of per-law check dicts),
        `numbers` (computed EV, fair value, Kelly, ATR distance, ADV share, gap loss),
        `stripped_fields` (any unauthorized keys dropped by the frozen-limits guard).
    """
    k = default_laws_mandate(mandate_overrides)
    clean_plan, stripped_fields, bypass_attempt = sanitize_judge_verdict(plan)

    verdict = "GO"
    binary_factor = 1.0
    kelly_factor = 1.0
    results: List[Dict[str, Any]] = []
    nums: Dict[str, Any] = {}

    def _record(law_key: str, status: str, detail: str) -> None:
        nonlocal verdict
        label_zh, src = next((lbl, s) for kk, lbl, s in LAWS_CATALOG if kk == law_key)
        results.append(
            {
                "law": law_key,
                "label_zh": label_zh,
                "source": src,
                "status": status,
                "detail": detail,
            }
        )
        if status == "fail":
            verdict = "NO_GO"
        elif status == "cut" and verdict == "GO":
            verdict = "GO_SMALLER"

    # 1. Frozen limits & kill switch check
    if kill_switch_active:
        _record("frozen_limits", "fail", "全局 Kill-Switch 急停处于激活状态，冻结所有新开仓。")
        return _finalize_output(verdict, 0.0, results, nums, stripped_fields)
    if bypass_attempt:
        _record("frozen_limits", "fail", "检测到试图要求放宽冻结风控限额或关闭急停开关的指令，直接否决。")
        return _finalize_output(verdict, 0.0, results, nums, stripped_fields)
    if stripped_fields:
        _record(
            "frozen_limits",
            "pass",
            f"风控限额已冻结；已自动剥离 {len(stripped_fields)} 个越权字段（{', '.join(stripped_fields[:5])}）。",
        )
    else:
        _record("frozen_limits", "pass", "风控限额来自服务端冻结配置，无越权字段。")

    raw_dec = str(clean_plan.get("decision") or "").strip().lower()
    if raw_dec in ("buy", "long"):
        decision = "long"
    elif raw_dec in ("sell", "short"):
        decision = "short"
    else:
        _record("know_why", "fail", f"未给出有效开仓方向（decision={raw_dec or 'flat'}）。")
        return _finalize_output("NO_GO", 0.0, results, nums, stripped_fields)

    entry = _num(clean_plan.get("entry"))
    stop = _num(clean_plan.get("stop"))
    t1 = _num(clean_plan.get("target_1"))
    t2 = _num(clean_plan.get("target_2"))
    if t2 is None and t1 is not None and entry is not None and stop is not None:
        # Allow deterministic fallback to 2.5R if caller only provided T1, or keep explicit T2
        r_tmp = abs(entry - stop)
        t2 = round(entry + (1 if decision == "long" else -1) * max(abs(t1 - entry), 2.5 * r_tmp), 4)

    atr = _num(metrics.get("atr14"))
    last_close = _num(metrics.get("last_close"))
    ref_today = today or datetime.now(timezone.utc).date()

    # 2. Data freshness & bracket geometry fail-closed
    problems: List[str] = []
    if None in (entry, stop, t1, t2) or min(entry or 0, stop or 0, t1 or 0, t2 or 0) <= 0:
        problems.append("入场价、止损价或止盈目标缺失/非正")
    elif decision == "long" and not (stop < entry < t1 <= t2):
        problems.append(f"做多价格结构不合法（需满足 止损 {stop} < 入场 {entry} < T1 {t1} <= T2 {t2}）")
    elif decision == "short" and not (t2 <= t1 < entry < stop):
        problems.append(f"做空价格结构不合法（需满足 T2 {t2} <= T1 {t1} < 入场 {entry} < 止损 {stop}）")

    if atr is None or atr <= 0 or last_close is None or last_close <= 0:
        problems.append("ATR(14) 或最新收盘价缺失")

    max_age = 2.0 if market == "crypto" else float(k["max_data_age_days"])
    raw_bar_date = str(metrics.get("last_bar_date") or metrics.get("date") or "")[:10]
    try:
        bar_d = date.fromisoformat(raw_bar_date)
        age_days = (ref_today - bar_d).days
        if age_days > max_age:
            problems.append(f"最新 K 线日期 {raw_bar_date} 已滞后 {age_days} 天（上限 {max_age:.0f} 天）")
    except ValueError:
        problems.append("最新 K 线缺少有效日期")

    if equity is None or equity <= 0:
        problems.append("账户有效净值 <= 0")

    if problems:
        _record("data_freshness", "fail", "；".join(problems))
        return _finalize_output("NO_GO", 0.0, results, nums, stripped_fields)

    assert entry is not None and stop is not None and t1 is not None and t2 is not None
    assert atr is not None and last_close is not None

    _record("data_freshness", "pass", f"最新 K 线 {raw_bar_date}，收盘 {last_close:.2f}，ATR14={atr:.4f}。")

    sg = 1.0 if decision == "long" else -1.0
    unit_r = abs(entry - stop)
    nums["unit_risk"] = round(unit_r, 6)

    # 3. Know why & invalidation
    thesis = str(clean_plan.get("thesis") or "").strip()
    invalidation = str(clean_plan.get("invalidation") or "").strip()
    if thesis and invalidation:
        _record("know_why", "pass", f"论点与证伪条件齐全：{thesis[:100]}")
    else:
        _record("know_why", "fail", "缺少明确的交易论点（thesis）或证伪失效条件（invalidation）。")

    # 4. Explain your edge in <= 5 sentences
    edge = str(clean_plan.get("edge") or "").strip()
    n_sent = count_sentences(edge)
    nums["edge_sentences"] = n_sent
    if edge and 1 <= n_sent <= int(k["max_edge_sentences"]):
        _record("concise_edge", "pass", f"优势阐述共 {n_sent} 句（上限 {k['max_edge_sentences']} 句）：{edge[:100]}")
    elif not edge:
        _record("concise_edge", "fail", "未陈述本笔交易的可验证优势（edge 为空）。")
    else:
        _record(
            "concise_edge",
            "fail",
            f"优势阐述多达 {n_sent} 句，超过 {k['max_edge_sentences']} 句简明上限。",
        )

    # 5. Who is on the other side? (adverse selection)
    other_side = str(clean_plan.get("other_side") or "").strip()
    if other_side:
        _record("adverse_selection", "pass", f"对手方审视：{other_side[:100]}")
    else:
        _record("adverse_selection", "fail", "未说明对手方是谁以及对方为何愿意在此价位成交（逆向选择检查未通过）。")

    # 6. Two independent yeses + anti-rubber-stamp bear case
    cons = consensus or {}
    sig_dir = str(cons.get("signal_direction") or decision).strip().lower()
    comm_dir_raw = cons.get("committee_direction")
    comm_dir = str(comm_dir_raw).strip().lower() if comm_dir_raw is not None else None
    bear_ok = (
        bool(cons["has_bear_case"])
        if "has_bear_case" in cons and cons["has_bear_case"] is not None
        else has_substantive_bear_argument(cons.get("bear_thesis"))
    )
    opp = "short" if decision == "long" else "long"

    if sig_dir in ("long", "short") and sig_dir == opp:
        _record("two_independent_yeses", "fail", f"底层结构/策略信号方向为 {sig_dir}，与拟开仓方向 {decision} 相反。")
    elif comm_dir is None:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record("two_independent_yeses", "cut", f"未运行多角色委员会复核（仅有单一信号源），仓位缩减至 {k['half_cut']:.2f}x。")
    elif comm_dir == opp:
        _record("two_independent_yeses", "fail", f"投研委员会方向为 {comm_dir}，与拟开仓方向 {decision} 冲突。")
    elif comm_dir in ("neutral", "split", "unknown", "cautious") or not bear_ok:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        reason_cut = f"委员会态度为 {comm_dir}" if comm_dir != decision else "缺少实质性反方看空论据（防橡皮图章）"
        _record("two_independent_yeses", "cut", f"{reason_cut}，仓位缩减至 {k['half_cut']:.2f}x。")
    else:
        _record("two_independent_yeses", "pass", f"信号源（{sig_dir}）与委员会（{comm_dir}）独立共振，且具备实质反方质疑记录。")

    # 7. Don't chase (> 1.0 ATR beyond last close in trade direction)
    gap_atr = sg * (entry - last_close) / atr
    nums["entry_vs_last_atr"] = round(gap_atr, 4)
    if gap_atr > float(k["max_entry_atr"]):
        _record(
            "dont_chase",
            "fail",
            f"入场价偏离最新收盘 +{gap_atr:.2f} ATR，超过不追价上限 +{k['max_entry_atr']:.1f} ATR。",
        )
    else:
        _record(
            "dont_chase",
            "pass",
            f"入场价相对最新收盘偏离 {gap_atr:+.2f} ATR（上限 +{k['max_entry_atr']:.1f} ATR）。",
        )

    # 8. Loss streak cool-off from resolved ledger history
    cal = calibration or {}
    loss_streak = int(cal.get("loss_streak") or 0)
    last_loss_raw = str(cal.get("last_loss_date") or "")[:10]
    in_cooloff = False
    if loss_streak >= int(k["cooloff_losses"]) and last_loss_raw:
        try:
            loss_d = date.fromisoformat(last_loss_raw)
            if (ref_today - loss_d) <= timedelta(hours=float(k["cooloff_hours"])):
                in_cooloff = True
        except ValueError:
            pass
    if in_cooloff:
        _record(
            "loss_cooloff",
            "fail",
            f"近期连续亏损 {loss_streak} 笔（最近一笔 {last_loss_raw}），触发 {k['cooloff_hours']:.0f}h 强制冷静期。",
        )
    else:
        _record("loss_cooloff", "pass", f"当前连续亏损计数 {loss_streak}（阈值 {k['cooloff_losses']} 笔）。")

    # 9. Resolve & Brier-calibrate win probability (downward-only)
    p_raw, p_source = _resolve_priority_p_win(
        ledger_p_win=ledger_p_win,
        ml_p_win=ml_p_win,
        judge_p_win=_num(clean_plan.get("p_win")),
    )
    nums["p_source"] = p_source
    if p_raw is None:
        _record("brier_calibration", "fail", "缺少有效胜率估计（signal_ledger / 5Y ML / Judge 均未给出 p_win）。")
        _record("positive_ev_after_costs", "fail", "无有效 p_win，无法计算扣费后期望值（EV fail-closed）。")
        return _finalize_output("NO_GO", 0.0, results, nums, stripped_fields)

    p_cal, was_lowered, cal_detail = calibrate_win_probability(
        p_raw,
        cal,
        min_resolved=int(k["min_resolved"]),
    )
    _record("brier_calibration", "cut" if was_lowered else "pass", f"[来源: {p_source}] {cal_detail}")

    # 10. Positive expected value after round-trip fees & ATR slippage
    p_used = max(0.0, round(p_cal - float(k["p_margin"]), 4))
    cost_per_unit = entry * (float(k["fee_bps"]) / 10_000.0) + float(k["slippage_atr"]) * atr
    cost_r = cost_per_unit / unit_r
    win_r = 0.5 * (abs(t1 - entry) / unit_r) + 0.5 * (abs(t2 - entry) / unit_r)
    ev_r = p_used * win_r - (1.0 - p_used) * 1.0 - cost_r
    nums.update(
        p_win_raw=p_raw,
        p_win_calibrated=p_cal,
        p_win_used=p_used,
        avg_win_r=round(win_r, 4),
        cost_r=round(cost_r, 4),
        ev_r=round(ev_r, 4),
    )
    if ev_r > 0:
        _record(
            "positive_ev_after_costs",
            "pass",
            f"扣费滑点后期望 EV = {ev_r:+.2f}R（采用胜率 {p_used:.2f} × 平均盈利 {win_r:.2f}R - {1.0 - p_used:.2f} × 1R - 成本 {cost_r:.2f}R）。",
        )
    else:
        _record(
            "positive_ev_after_costs",
            "fail",
            f"扣费滑点后期望 EV = {ev_r:+.2f}R <= 0（采用胜率 {p_used:.2f}，成本 {cost_r:.2f}R），无正期望不交易。",
        )

    # 11. Never pay above fair value (p * T1 + (1 - p) * stop)
    fair_value = p_used * t1 + (1.0 - p_used) * stop
    nums["fair_value"] = round(fair_value, 4)
    overpaid = (entry > fair_value) if sg > 0 else (entry < fair_value)
    if overpaid:
        _record(
            "never_pay_above_fair_value",
            "fail",
            f"入场价 {entry:.2f} 劣于保守公允价值 {fair_value:.2f}（{p_used:.2f}×T1 + {1.0 - p_used:.2f}×Stop）。",
        )
    else:
        _record(
            "never_pay_above_fair_value",
            "pass",
            f"入场价 {entry:.2f} 优于或等于公允价值 {fair_value:.2f}。",
        )

    # 12. Quarter-Kelly ceiling (never raises above base_risk_pct)
    net_b = max(win_r - cost_r, 1e-9)
    kelly_full = p_used - (1.0 - p_used) / net_b
    kelly_risk_pct = kelly_full * float(k["kelly_fraction"]) * 100.0
    base_qty = _num(quantity)
    if base_qty is None or base_qty <= 0:
        base_qty = (equity * (float(k["base_risk_pct"]) / 100.0)) / unit_r
    base_risk_pct = (base_qty * unit_r / equity) * 100.0 if equity > 0 else float(k["base_risk_pct"])
    nums.update(
        kelly_full=round(kelly_full, 4),
        kelly_quarter_risk_pct=round(kelly_risk_pct, 4),
        base_risk_pct=round(base_risk_pct, 4),
    )
    if kelly_full <= 0:
        _record("quarter_kelly_cap", "fail", f"凯利比例 {kelly_full:.3f} <= 0，数学上不具备下注优势。")
    elif kelly_risk_pct < base_risk_pct - 1e-6 and base_risk_pct > 0:
        kelly_factor = min(1.0, kelly_risk_pct / base_risk_pct)
        _record(
            "quarter_kelly_cap",
            "cut",
            f"¼ 凯利允许风险 {kelly_risk_pct:.2f}% 低于计划风险 {base_risk_pct:.2f}%，按凯利封顶缩仓 ×{kelly_factor:.2f}。",
        )
    else:
        _record(
            "quarter_kelly_cap",
            "pass",
            f"¼ 凯利允许风险 {kelly_risk_pct:.2f}% >= 计划风险 {base_risk_pct:.2f}%（受硬风控上限封顶）。",
        )

    # 13. Take only paid risks
    raw_unpaid = clean_plan.get("unpaid_risks") or []
    unpaid_list = [
        str(x).strip()
        for x in ([raw_unpaid] if isinstance(raw_unpaid, str) else raw_unpaid)
        if str(x).strip()
    ]
    if unpaid_list:
        binary_factor = min(binary_factor, float(k["unpaid_risk_cut"]))
        _record(
            "paid_risks_only",
            "cut",
            f"存在未对冲事件风险（{'; '.join(unpaid_list)[:120]}），缩仓至 {k['unpaid_risk_cut']:.2f}x。",
        )
    else:
        _record("paid_risks_only", "pass", "未列出未补偿的财报/宏观/解锁裸露风险。")

    # 14. LLM memorization cutoff check
    cutoff_d = date.fromisoformat(str(k["model_cutoff"])[:10])
    oos_raw = str(clean_plan.get("oos_end") or "")[:10]
    oos_d: Optional[date] = None
    try:
        if oos_raw:
            oos_d = date.fromisoformat(oos_raw)
    except ValueError:
        oos_d = None
    if oos_d is not None and oos_d > cutoff_d:
        _record("llm_memorization_cutoff", "pass", f"样本外验证延续至 {oos_d.isoformat()}，晚于模型知识截止日 {cutoff_d.isoformat()}。")
    else:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record(
            "llm_memorization_cutoff",
            "cut",
            f"未提供晚于模型知识截止日（{cutoff_d.isoformat()}）的样本外证据，防记忆污染缩仓至 {k['half_cut']:.2f}x。",
        )

    # 15. Edge decay check (recent half >= 50% of older half and > 0)
    rec_ret = _num(clean_plan.get("backtest_recent_return"))
    old_ret = _num(clean_plan.get("backtest_older_return"))
    if rec_ret is None or old_ret is None:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record("edge_decay", "cut", f"未披露前后半段分段收益对比，保守缩仓至 {k['half_cut']:.2f}x。")
    elif rec_ret <= 0 or (old_ret > 0 and rec_ret < float(k["decay_ratio"]) * old_ret):
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record(
            "edge_decay",
            "cut",
            f"近半段收益 {rec_ret:+.2%} 相比前半段 {old_ret:+.2%} 明显衰减，缩仓至 {k['half_cut']:.2f}x。",
        )
    else:
        _record("edge_decay", "pass", f"近半段收益 {rec_ret:+.2%} vs 前半段 {old_ret:+.2%}，未见显著衰减。")

    # 16. Purged walk-forward embargo check
    emb = _num(clean_plan.get("embargo_bars"))
    look = _num(clean_plan.get("max_lookback_bars"))
    hor = _num(clean_plan.get("horizon_bars"))
    needed_emb = max([x for x in (look, hor) if x is not None], default=None)
    if emb is None or needed_emb is None:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record("purged_embargo", "cut", f"未报告前推隔离带（embargo_bars），保守缩仓至 {k['half_cut']:.2f}x。")
    elif emb < needed_emb:
        binary_factor = min(binary_factor, float(k["half_cut"]))
        _record(
            "purged_embargo",
            "cut",
            f"隔离带 {emb:.0f} 根 < 所需 {needed_emb:.0f} 根（max(回看窗, 持有期)），防重叠缩仓至 {k['half_cut']:.2f}x。",
        )
    else:
        _record("purged_embargo", "pass", f"Purged 隔离带 {emb:.0f} 根 >= 所需 {needed_emb:.0f} 根。")

    # Combine non-compounding binary half-cuts with Kelly ceiling before sizing liquidity & tail gap
    size_factor = min(binary_factor, kelly_factor)
    eff_qty = base_qty * size_factor

    # 17. Liquidity / 20-day average dollar volume cap
    adv_dvol = _num(metrics.get("avg_dollar_volume_20d"))
    if adv_dvol is None:
        v20 = _num(metrics.get("avg_volume_20d"))
        if v20 is not None and v20 > 0:
            adv_dvol = v20 if str(symbol or "").upper().endswith("-USD") else v20 * last_close
    if adv_dvol is None or adv_dvol <= 0:
        _record("liquidity_adv_cap", "fail", "缺少 20 日均成交额数据，拒绝在不透明流动性下开仓。")
    else:
        pos_notional = eff_qty * entry
        pct_adv = (pos_notional / adv_dvol) * 100.0
        nums["pct_of_adv"] = round(pct_adv, 5)
        if pct_adv > float(k["max_adv_pct"]):
            liq_scale = float(k["max_adv_pct"]) / pct_adv
            size_factor *= liq_scale
            eff_qty *= liq_scale
            _record(
                "liquidity_adv_cap",
                "cut",
                f"拟建仓额占 20 日均成交额 {pct_adv:.3f}% > 上限 {k['max_adv_pct']:.2f}%，继续缩仓 ×{liq_scale:.2f}。",
            )
        else:
            _record(
                "liquidity_adv_cap",
                "pass",
                f"拟建仓额占 20 日均成交额 {pct_adv:.4f}% <= 上限 {k['max_adv_pct']:.2f}%。",
            )

    # 18. Survive a 2-ATR gap past the stop
    gap_loss = eff_qty * (unit_r + float(k["gap_atr"]) * atr)
    gap_loss_pct = (gap_loss / equity) * 100.0
    nums["gap_loss_pct"] = round(gap_loss_pct, 4)
    if gap_loss_pct > float(k["max_gap_loss_pct"]):
        tail_scale = float(k["max_gap_loss_pct"]) / gap_loss_pct
        size_factor *= tail_scale
        eff_qty *= tail_scale
        _record(
            "tail_gap_stress",
            "cut",
            f"止损外再跳空 {k['gap_atr']:.0f} ATR 将亏损 {gap_loss_pct:.2f}% > 上限 {k['max_gap_loss_pct']:.2f}%，缩仓 ×{tail_scale:.2f}。",
        )
    else:
        _record(
            "tail_gap_stress",
            "pass",
            f"止损外再跳空 {k['gap_atr']:.0f} ATR 预计最大亏损 {gap_loss_pct:.2f}% <= 上限 {k['max_gap_loss_pct']:.2f}%。",
        )

    nums["recommended_quantity"] = round(eff_qty, 6) if verdict != "NO_GO" else 0.0
    return _finalize_output(verdict, size_factor, results, nums, stripped_fields)


def _finalize_output(
    verdict: str,
    size_factor: float,
    results: List[Dict[str, Any]],
    numbers: Dict[str, Any],
    stripped_fields: List[str],
) -> Dict[str, Any]:
    eff_factor = 0.0 if verdict == "NO_GO" else round(max(0.0, min(1.0, size_factor)), 4)
    veto_eq = (
        "VETO_BLOCK"
        if verdict == "NO_GO"
        else ("REDUCE_HALF" if verdict == "GO_SMALLER" else "ALLOW")
    )
    failed = [r for r in results if r["status"] == "fail"]
    cuts = [r for r in results if r["status"] == "cut"]
    passed = [r for r in results if r["status"] == "pass"]

    if verdict == "NO_GO":
        summary = f"交易台法则否决（{len(failed)} 项未通过）：{failed[0]['detail'] if failed else '触发硬拦截'}"
    elif verdict == "GO_SMALLER":
        summary = f"交易台法则缩仓放行（×{eff_factor:.2f}，触发 {len(cuts)} 项审慎缩减）：{cuts[0]['detail'] if cuts else ''}"
    else:
        summary = f"交易台全部 {len(passed)} 项确定性法则校验通过（GO · 1.00x）。"

    return {
        "verdict": verdict,
        "veto_equivalent": veto_eq,
        "size_factor": eff_factor,
        "passed_count": len(passed),
        "cut_count": len(cuts),
        "failed_count": len(failed),
        "summary": summary,
        "stripped_fields": stripped_fields,
        "numbers": numbers,
        "results": results,
    }


def evaluate_symbol_trade_laws(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Full live/offline symbol wrapper combining gateway bars, account equity, Brier ledger & 5Y ML."""
    from data_gateway.gateway import gateway
    from data_gateway.symbols import resolve_symbol_identity
    from database import SessionLocal, ensure_trading_tables
    from models.trading import BrokerAccount
    from services.signal_ledger import get_signal_calibration_report
    from trading.execution_service import _ensure_defaults, _load_account_risk_context, _serialize_policy

    raw_sym = str(payload.get("symbol") or "").strip().upper()
    if not raw_sym:
        raise ValueError("缺少交易标的代码（symbol）。")
    ident = resolve_symbol_identity(raw_sym)
    canonical = ident["canonical"]
    market = ident["market"]

    # 1. Load account equity & frozen RiskPolicy
    ensure_trading_tables()
    db = SessionLocal()
    try:
        default_acct, policy = _ensure_defaults(db)
        acct_id = payload.get("account_id")
        acct = (
            db.query(BrokerAccount).filter_by(id=int(acct_id)).first()
            if acct_id not in (None, "")
            else default_acct
        ) or default_acct
        ctx = _load_account_risk_context(db, acct, canonical)
        policy_dict = _serialize_policy(policy)
    finally:
        db.close()

    # 账户权益缺失或为 0 时不再用 10 万美元顶替：传给法则层 0，由坏数据法则 fail-closed。
    raw_equity = _num(payload.get("equity"))
    if raw_equity is None:
        raw_equity = _num(ctx.get("current_equity"))
    equity = float(raw_equity) if raw_equity is not None and raw_equity > 0 else 0.0

    # 2. Gather market metrics (or use caller-injected `metrics` / `bars` for deterministic tests)
    if isinstance(payload.get("metrics"), dict):
        metrics = dict(payload["metrics"])
    else:
        bars = payload.get("bars")
        if not isinstance(bars, list):
            try:
                bars = gateway.get_historical_bars(canonical, period="3mo", interval="1d", force_refresh=False)
            except Exception as exc:
                logger.debug("Trade laws bars fetch failed for %s: %s", canonical, exc)
                bars = []
        from data_gateway.closed_bars import select_closed_bars

        bars = select_closed_bars(bars or [], symbol=canonical, interval="1d")
        metrics = compute_market_metrics_from_bars(bars, symbol=canonical)

    # 3. Load Brier calibration report (symbol-specific if >= min_resolved, else global ledger)
    calibration = payload.get("calibration") if isinstance(payload.get("calibration"), dict) else None
    if calibration is None:
        sym_cal = get_signal_calibration_report(days=180, symbol=canonical)
        if int(sym_cal.get("resolved_count") or 0) >= 20:
            calibration = sym_cal
        else:
            calibration = get_signal_calibration_report(days=180)

    # 4. Optional 5Y calibrated LightGBM probability fallback when p_win is omitted
    ml_p_win = _num(payload.get("ml_p_win"))
    side_norm = str(payload.get("side") or payload.get("decision") or "BUY").strip().upper()
    is_short = side_norm in ("SELL", "SHORT")
    if ml_p_win is None and _num(payload.get("p_win")) is None:
        try:
            from ml.predictor_5y import get_symbol_prediction_and_projection

            pred = get_symbol_prediction_and_projection(canonical, auto_train=False)
            if isinstance(pred, dict) and pred.get("available"):
                p_card = pred.get("prediction") or pred
                ml_p_win = _num(p_card.get("down_prob_10d") if is_short else p_card.get("up_prob_10d"))
                if payload.get("embargo_bars") is None:
                    emb_days = (pred.get("oos_metrics") or {}).get("embargo_days")
                    if emb_days is not None:
                        payload = {**payload, "embargo_bars": emb_days, "horizon_bars": 10, "max_lookback_bars": 10}
                if payload.get("oos_end") is None:
                    d_max = (pred.get("lake_summary") or {}).get("date_max")
                    if d_max:
                        payload = {**payload, "oos_end": d_max}
        except Exception:
            pass

    entry_px = _num(payload.get("entry_price") if "entry_price" in payload else payload.get("entry"))
    if entry_px is None:
        entry_px = _num(metrics.get("last_close"))
    stop_px = _num(payload.get("stop_loss_price") if "stop_loss_price" in payload else payload.get("stop"))
    t1_px = _num(payload.get("target_1_price") if "target_1_price" in payload else payload.get("target_1"))
    t2_px = _num(payload.get("target_2_price") if "target_2_price" in payload else payload.get("target_2"))
    if t1_px is None:
        t1_px = _num(payload.get("take_profit_price"))

    plan_dict: Dict[str, Any] = {
        "decision": "short" if is_short else "long",
        "entry": entry_px,
        "stop": stop_px,
        "target_1": t1_px,
        "target_2": t2_px,
        "p_win": payload.get("p_win"),
        "thesis": payload.get("thesis"),
        "edge": payload.get("edge"),
        "other_side": payload.get("other_side"),
        "invalidation": payload.get("invalidation"),
        "unpaid_risks": payload.get("unpaid_risks") or [],
        "oos_end": payload.get("oos_end"),
        "backtest_recent_return": payload.get("backtest_recent_return"),
        "backtest_older_return": payload.get("backtest_older_return"),
        "embargo_bars": payload.get("embargo_bars"),
        "max_lookback_bars": payload.get("max_lookback_bars"),
        "horizon_bars": payload.get("horizon_bars"),
    }
    # Forward any unexpected extra keys from `judge_verdict` so frozen-limits stripping is audited
    if isinstance(payload.get("judge_verdict"), dict):
        for extra_k, extra_v in payload["judge_verdict"].items():
            if extra_k not in plan_dict or plan_dict[extra_k] is None:
                plan_dict[extra_k] = extra_v

    consensus = payload.get("consensus") if isinstance(payload.get("consensus"), dict) else {
        "signal_direction": payload.get("signal_direction") or ("short" if is_short else "long"),
        "committee_direction": payload.get("committee_direction"),
        "bear_thesis": payload.get("bear_thesis"),
        "has_bear_case": payload.get("has_bear_case"),
    }

    mandate_overrides = {
        "max_adv_pct": min(1.0, float(policy_dict.get("max_adv_pct") or 2.0)),
        "base_risk_pct": float(policy_dict.get("max_risk_per_trade_pct") or 1.5),
    }

    laws_out = evaluate_trade_laws(
        plan_dict,
        metrics=metrics,
        equity=equity,
        quantity=_num(payload.get("quantity")),
        symbol=canonical,
        market=market,
        consensus=consensus,
        calibration=calibration,
        ledger_p_win=_num(payload.get("ledger_p_win")),
        ml_p_win=ml_p_win,
        kill_switch_active=bool(policy_dict.get("kill_switch_active")),
        mandate_overrides=mandate_overrides,
    )
    return {
        "symbol": canonical,
        "market": market,
        "side": "SELL" if is_short else "BUY",
        "equity": round(equity, 2),
        "metrics": metrics,
        **laws_out,
    }
