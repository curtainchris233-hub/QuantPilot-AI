#!/usr/bin/env python3
"""S5-B professional-research independent audit evidence (t62) — read-only.

Covers:
- AI research brief fact/inference/falsification/role-conflict separation + adversarial refs;
- independent cross-sectional factor RankIC / quantile from raw bars vs engine;
- candidate strategy stored OOS metrics vs independent next-open simulation (current RSI rules);
- formal admission gate for the stale candidate;
- look-ahead / survivorship / cost / short-cost / parameter-stability observations.

Writes only s5b_audit_evidence.json; no repo files or DB rows modified.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
DB = BACKEND / "data" / "quantpilot.db"
sys.path.insert(0, str(BACKEND))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def db_rows(sql: str, params=()):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, params)]
    finally:
        con.close()


def independent_factor(bs):
    df = pd.DataFrame(bs)
    df["day"] = df["date"].astype(str).str[:10]
    df = df.drop_duplicates("day", keep="last").reset_index(drop=True)  # engine collapses 1h to daily-last
    close = pd.to_numeric(df["close"], errors="coerce").astype(float)
    op = pd.to_numeric(df["open"], errors="coerce").astype(float)
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype(float)
    ret = close.pct_change()
    logmom = np.log(close.clip(lower=1e-9)).diff(20)
    rv = ret.rolling(20, min_periods=15).std(ddof=1) * math.sqrt(20)
    idx = pd.Index(df["day"], name="date")
    tsmom = pd.Series(np.clip((logmom / rv.replace(0, np.nan)).to_numpy(), -4, 4), index=idx)
    tsmom.iloc[:20] = np.nan
    a012 = pd.Series((np.sign(vol.diff(1)) * (-ret)).clip(-0.25, 0.25).to_numpy(), index=idx)
    fwd = pd.Series(((op.shift(-(1 + 5)) / op.shift(-1)) - 1.0).to_numpy(), index=idx)
    return pd.DataFrame({"tsmom": tsmom, "a012": a012, "fwd": fwd}, index=idx)


def rsi(close: pd.Series, period: int, method: str) -> pd.Series:
    d = close.diff()
    gain = d.where(d > 0, 0).astype(float)
    loss = (-d).where(d < 0, 0).astype(float)
    if method == "sma":
        ag = gain.rolling(period, min_periods=period).mean()
        al = loss.rolling(period, min_periods=period).mean()
    else:
        ag = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
        al = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = ag / al.replace(0, np.nan)
    return 100.0 - 100.0 / (1.0 + rs)


def simulate_holdout(close, op, low, high, r, *, oversold, overbought, use_stops):
    buy = (r < oversold) & (r.shift(1) >= oversold)
    sell = (r > overbought) & (r.shift(1) <= overbought)
    n = len(close)
    split = int(n * 0.75)
    cash, shares, entry, trades = 100000.0, 0, 0.0, 0
    for i in range(split, n):
        sig = 1 if buy.iloc[i - 1] else (-1 if sell.iloc[i - 1] else 0)
        if shares > 0 and use_stops:
            if low.iloc[i] <= entry * 0.94:
                px = entry * 0.94 * (1 - 0.0005)
                cash += shares * px - 1.0
                shares, trades = 0, trades + 1
                continue
            if high.iloc[i] >= entry * 1.15:
                px = entry * 1.15 * (1 - 0.0005)
                cash += shares * px - 1.0
                shares, trades = 0, trades + 1
                continue
        if sig == 1 and shares == 0:
            px = float(op.iloc[i]) * (1 + 0.0005)
            qty = math.floor(cash / px)
            cost = qty * px + 1.0
            if qty > 0 and cost <= cash:
                cash -= cost
                shares = qty
                entry = px
                trades += 1
        elif sig == -1 and shares > 0:
            px = float(op.iloc[i]) * (1 - 0.0005)
            cash += shares * px - 1.0
            shares, trades = 0, trades + 1
    final = cash + shares * float(close.iloc[-1])
    return {
        "holdout_bars": n - split,
        "return_pct": round((final / 100000.0 - 1.0) * 100.0, 2),
        "trades": trades,
        "final_equity": round(final, 2),
        "stop_take": use_stops,
    }


def main() -> None:
    ev: dict = {
        "generated_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "db_sha256": sha(DB),
        "research": {},
        "factor": {},
        "candidate": {},
        "admission": {},
        "notes": {},
    }

    # 1) AI research brief
    from research.service import generate_research_brief
    from trading.ai_veto import run_thesis_stress_test

    brief = generate_research_brief("NVDA", force_refresh=True)
    facts = brief.get("facts") or []
    infs = brief.get("inferences") or []
    fals = brief.get("falsification_conditions") or []
    ev["research"] = {
        "generation_mode": brief.get("generation_mode"),
        "llm_status": brief.get("llm_status"),
        "facts_count": len(facts),
        "inferences_count": len(infs),
        "falsification_count": len(fals),
        "facts_with_refs": sum(1 for f in facts if f.get("evidence_refs")),
        "inferences_with_refs": sum(1 for f in infs if f.get("evidence_refs")),
        "fact_types": sorted({f.get("type") for f in facts}),
        "inference_types": sorted({f.get("type") for f in infs}),
        "roles": (brief.get("research_roles") or {}).get("roles", []),
        "conflicts": (brief.get("research_roles") or {}).get("conflicts") or [],
        "signal_consistency": brief.get("signal_consistency"),
        "falsification_sample": fals[:3],
        "ai_interpretation_null": brief.get("ai_interpretation") is None,
    }
    stress = run_thesis_stress_test("NVDA")
    dev = stress.get("devils_advocate") or []
    ev["research"]["stress_test"] = {
        "verdict": stress.get("verdict"),
        "vulnerability_score": stress.get("vulnerability_score"),
        "devils_count": len(dev),
        "devils_with_refs": sum(1 for d in dev if d.get("evidence_refs")),
        "pre_mortem_count": len(stress.get("pre_mortem_scenarios") or []),
        "llm_status": stress.get("llm_status"),
        "devils_sample": dev[:3],
    }

    # 2) independent cross-sectional factor IC / quantile
    from storage.local_market_store import LocalMarketStore
    from strategy_lab.factors import (
        audit_factor_causality,
        evaluate_cross_sectional_panel_factors,
    )

    store = LocalMarketStore(explicit_root=BACKEND / "data" / "r2_local" / "market_parquet")
    symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "SPY", "QQQ", "AVGO"]
    bars = {
        s: [dict(b) for b in store.query_snapshot(s, interval="1h", adjustment="raw")["bars"]]
        for s in symbols
    }
    panels = {s: independent_factor(b) for s, b in bars.items()}
    factor_out = {}
    for name, fid in (("tsmom", "alpha_tsmom_vol_scaled"), ("a012", "alpha_012_vol_sign_reversal")):
        F = pd.DataFrame({s: p[name] for s, p in panels.items()})
        R = pd.DataFrame({s: p["fwd"] for s, p in panels.items()})
        ics, tops, bots, spreads = [], [], [], []
        for d in F.index:
            x = pd.DataFrame({"f": F.loc[d], "r": R.loc[d]}).dropna()
            if len(x) < 3 or x["f"].std() <= 0 or x["r"].std() <= 0:
                continue
            ic = sps.spearmanr(x["f"], x["r"]).statistic
            if np.isfinite(ic):
                ics.append(float(ic))
            q = x["f"].rank(pct=True)
            top = x.loc[q >= 2 / 3, "r"].mean()
            bot = x.loc[q <= 1 / 3, "r"].mean()
            tops.append(top)
            bots.append(bot)
            spreads.append(top - bot)
        engine = evaluate_cross_sectional_panel_factors(
            bars, horizon=5, factor_ids=[fid], engine="pandas"
        )["factors"][0]
        factor_out[name] = {
            "factor_id": fid,
            "symbols": symbols,
            "daily_last_bars_per_symbol": [len(p) for p in panels.values()],
            "independent_cs_days": len(ics),
            "independent_mean_rank_ic": round(float(np.mean(ics)), 4),
            "independent_icir": round(float(np.mean(ics) / np.std(ics, ddof=1) * math.sqrt(252 / 5)), 3),
            "independent_positive_ic_pct": round(float(np.mean(np.array(ics) > 0) * 100), 1),
            "independent_top_mean_fwd_pct": round(float(np.mean(tops)) * 100, 3),
            "independent_bottom_mean_fwd_pct": round(float(np.mean(bots)) * 100, 3),
            "independent_spread_pct": round(float(np.mean(spreads)) * 100, 3),
            "engine": engine,
            "match": {
                "cs_days": len(ics) == engine.get("cs_days"),
                "rank_ic": abs(float(np.mean(ics)) - float(engine.get("mean_cs_rank_ic") or 0)) < 1e-4,
                "icir": abs(float(np.mean(ics) / np.std(ics, ddof=1) * math.sqrt(252 / 5)) - float(engine.get("cs_icir") or 0)) < 0.01,
            },
        }
    ca = audit_factor_causality(
        bars["AAPL"], factor_ids=["alpha_tsmom_vol_scaled", "alpha_012_vol_sign_reversal"], sample_points=3
    )
    ev["factor"] = {
        "symbols": symbols,
        "sample": "local 1h bars collapsed to daily-last (engine semantics), ~67 days",
        "factors": factor_out,
        "causality_audit": {k: ca.get(k) for k in ("passed", "reason_zh")},
        "survivorship_note": "panel symbols are current large caps, not PIT index constituents; IC is survivor-biased",
        "short_cost_note": "long-short quantile spread deducts turnover cost but no borrow/short financing",
        "multiple_testing_note": "12 factors evaluated without family-wise correction; RankIC/ICIR are raw",
    }

    # 3) candidate OOS: stored validation vs independent simulation
    val = db_rows("select * from strategy_validations where id=1")[0]
    ver = db_rows("select * from strategy_versions where id=14")[0]
    stages = json.loads(val["stages_json"])
    import yfinance as yf

    df = yf.download("SPY", period="5y", interval="1d", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.dropna(subset=["Open", "Close"]).tail(760).reset_index()
    close = df["Close"].astype(float)
    op = df["Open"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    cand = {}
    for method in ("wilder", "sma"):
        r = rsi(close, 8, method)
        cand[f"{method}_no_stops"] = simulate_holdout(
            close, op, low, high, r, oversold=34, overbought=66, use_stops=False
        )
        cand[f"{method}_stops"] = simulate_holdout(
            close, op, low, high, r, oversold=34, overbought=66, use_stops=True
        )
    ev["candidate"] = {
        "version_id": ver["id"],
        "version_tag": ver["version_tag"],
        "params": json.loads(ver["params_json"]),
        "lifecycle_state": ver["lifecycle_state"],
        "version_created_at": ver["created_at"],
        "validation_id": val["id"],
        "validation_created_at": val["created_at"],
        "validation_status": val["overall_status"],
        "stored_oos": next((s.get("metrics") for s in stages if s.get("stage_num") == 4), {}),
        "stored_stage6": next((s.get("metrics") for s in stages if s.get("stage_num") == 6), {}),
        "stored_stage8": next((s.get("metrics") for s in stages if s.get("stage_num") == 8), {}),
        "independent_data": "Yahoo SPY 5y 1d, last 760 bars; split 570/190; next-open; $1 + 5bps",
        "independent": cand,
    }

    # 4) formal admission gate for the candidate
    from database import SessionLocal
    from engine.strategy_verdict import evaluate_version_row
    from models.strategy_registry import StrategyVersion

    db = SessionLocal()
    try:
        row = db.query(StrategyVersion).filter_by(id=14).first()
        gate = evaluate_version_row(row)
    finally:
        db.close()
    ev["admission"] = {
        "verdict": gate.get("verdict"),
        "formal_eligible": gate.get("formal_eligible"),
        "evidence_complete": gate.get("evidence_complete"),
        "evidence_issue": (gate.get("checks") or {}).get("evidence_issue"),
        "summary_zh": gate.get("summary_zh"),
        "ui_label": "前10阶已验真",
        "copy_note": "研究候选/禁实盘文案存在于部分页面；VALIDATED 标签为“前10阶已验真”",
    }

    out = HERE / "s5b_audit_evidence.json"
    out.write_text(json.dumps(ev, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({
        "path": str(out),
        "research": {k: ev["research"][k] for k in ("generation_mode", "llm_status", "facts_count", "inferences_count", "falsification_count", "facts_with_refs", "inferences_with_refs", "stress_test")},
        "factor": {k: ev["factor"][k] for k in ("sample", "survivorship_note", "short_cost_note")},
        "factor_match": {k: v["match"] for k, v in factor_out.items()},
        "factor_ic": {k: {"independent": v["independent_mean_rank_ic"], "engine": v["engine"].get("mean_cs_rank_ic"), "spread_pct": v["independent_spread_pct"]} for k, v in factor_out.items()},
        "candidate": {k: ev["candidate"][k] for k in ("version_tag", "lifecycle_state", "stored_oos", "independent")},
        "admission": ev["admission"],
    }, ensure_ascii=False, indent=1)[:7000])


if __name__ == "__main__":
    main()
