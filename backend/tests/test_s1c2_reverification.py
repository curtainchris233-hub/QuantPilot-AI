"""S1-C2：t7 修复后最终字节的第二次独立复核（独立于 t7 的测试断言）。

本文件是本轮独立验证员新写的复核，不 import `tests/test_s1_closed_bar_parity.py`：
- 闭合 K 线行为：自己造 bars、自己固定时钟，从外部可观察结果（bar 数/末根日期/
  stage 指标/parity_report 等）判断各入口是否剔除未收盘末根；
- 变异测试由 `scripts/s1c2_mutation_plugin.py` 单独完成（本文件不依赖它）；
- 数值复算由 `scripts/verify_w07_independent.py` 单独完成（不 import 被测引擎）。

时钟：`DURING` = 2026-12-10 美股盘中（15:00Z，收盘前）；`AFTER` = 2026-12-10 收盘后。
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

import pandas as pd
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DURING = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)  # 10:00 EST，美股盘中
AFTER = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)  # 2026-12-10 21:00Z 收盘后

STRATEGY_PARAMS = {"fast_period": 10, "slow_period": 30}

KEY_FILES = (
    "backend/backtest/closed_bars.py",
    "backend/backtest/engine.py",
    "backend/api/backtest.py",
    "backend/jobs/runner.py",
    "backend/engine/portfolio_backtester.py",
    "backend/engine/portfolio_runner.py",
    "backend/strategy_lab/verifier.py",
    "backend/strategy_lab/rd_loop.py",
    "backend/sync/service.py",
    "backend/trading/shadow_engine.py",
    "backend/trading/bot_runner.py",
    "backend/tests/test_s1_closed_bar_parity.py",
    "backend/tests/e2e_v45/conftest.py",
    "scripts/verify_w07_independent.py",
)

#: 拥有闭合 K 线判定权、必须调用唯一选择器的入口。
SELECTOR_OWNERS = (
    "backend/backtest/engine.py",
    "backend/api/backtest.py",
    "backend/jobs/runner.py",
    "backend/engine/portfolio_backtester.py",
    "backend/strategy_lab/verifier.py",
    "backend/strategy_lab/rd_loop.py",
    "backend/sync/service.py",
    "backend/trading/shadow_engine.py",
    "backend/trading/bot_runner.py",
)

#: 需要 AST 扫描「丢最后一根」兜底的 13 个回测入口文件。
CLOSED_BAR_ENTRY_FILES = (
    "backend/backtest/engine.py",
    "backend/backtest/validator.py",
    "backend/backtest/robustness.py",
    "backend/backtest/cash_parking.py",
    "backend/api/backtest.py",
    "backend/jobs/runner.py",
    "backend/engine/portfolio_runner.py",
    "backend/engine/portfolio_backtester.py",
    "backend/strategy_lab/verifier.py",
    "backend/strategy_lab/rd_loop.py",
    "backend/sync/service.py",
    "backend/trading/shadow_engine.py",
    "backend/trading/bot_runner.py",
)


# ---------------------------------------------------------------------------
# 测试数据：确定性的上涨日线，不带 provider 闭合标记（模拟真实日线源）
# ---------------------------------------------------------------------------
def _business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=3 if cur.weekday() == 0 else 1)
    return list(reversed(days))


def _daily_bars(count: int, end: date = date(2026, 12, 10), start: float = 90.0, step: float = 0.005) -> List[Dict[str, object]]:
    bars: List[Dict[str, object]] = []
    price = start
    for idx, day in enumerate(_business_days(end, count)):
        prev = price
        price = round(prev * (1.0 + step), 4)
        bars.append(
            {
                "date": day.isoformat(),
                "open": round(prev, 4),
                "high": round(max(prev, price) * 1.003, 4),
                "low": round(min(prev, price) * 0.997, 4),
                "close": price,
                "volume": 2_000_000.0 + idx,
            }
        )
    return bars


def _run_engine(bars, *, closed_bars_only=True, now_utc=None):
    from backtest.engine import BacktestEngine

    return BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_params=dict(STRATEGY_PARAMS),
        initial_capital=100000.0,
        commission_per_trade=1.0,
        slippage_pct=0.0005,
        stop_loss_pct=None,
        take_profit_pct=None,
        closed_bars_only=closed_bars_only,
        closed_bars_now_utc=now_utc,
    )


# ---------------------------------------------------------------------------
# 1) 当前字节指纹 + t7 语义标记（证明不是 t4 旧字节）
# ---------------------------------------------------------------------------
def test_s1c2_current_bytes_are_recorded():
    digests: Dict[str, str] = {}
    for rel in KEY_FILES:
        path = REPO_ROOT / rel
        assert path.is_file(), f"缺少关键文件：{rel}"
        digests[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert all(len(d) == 64 for d in digests.values())
    print("\nS1C2_SHA256=" + json.dumps(digests, ensure_ascii=False, sort_keys=True))

    # t7 之后才有的语义：1wk/1mo 按周期结束日判定；intraday 风险显式登记
    from backtest.closed_bars import INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED, period_end_weekday

    assert INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED is False
    assert period_end_weekday(date(2026, 12, 10), "1wk") == date(2026, 12, 11)  # 周四 → 周五
    assert period_end_weekday(date(2026, 12, 10), "1mo") == date(2026, 12, 31)  # 月末工作日


# ---------------------------------------------------------------------------
# 2) 独立数值复算（脚本不 import 被测引擎）对当前原始 bars 仍成立
# ---------------------------------------------------------------------------
def _load_independent():
    spec = importlib.util.spec_from_file_location(
        "verify_w07_independent_s1c2", REPO_ROOT / "scripts" / "verify_w07_independent.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_s1c2_independent_recompute_still_explains_2250_and_2445():
    indep = _load_independent()
    window = indep.bars_1y(end_date=date(2026, 12, 10))
    assert len(window) == 255 and window[-1]["date"] == "2026-12-10"
    assert window[-1]["close"] == pytest.approx(142.8841, abs=1e-9)

    r255 = indep.run_independent_backtest(window, "all_255")
    r254 = indep.run_independent_backtest(window[:-1], "exclude_last")
    assert round(r255.total_return_pct, 2) == 24.45
    assert round(r254.total_return_pct, 2) == 22.50
    assert r255.final_equity == pytest.approx(124_445.90, abs=0.01)
    assert r254.final_equity == pytest.approx(122_502.42, abs=0.01)
    assert r255.final_cash == r254.final_cash == pytest.approx(5_423.44, abs=0.01)
    assert r255.final_shares == r254.final_shares == pytest.approx(833.0, abs=1e-9)
    expected_delta = r255.final_shares * (float(window[-1]["close"]) - float(window[-2]["close"]))
    assert (r255.final_equity - r254.final_equity) == pytest.approx(expected_delta, abs=0.01)

    # 当前引擎/helper 字节在同一批 255 根原始 bars 上的可观察结果
    engine_after = _run_engine(window, closed_bars_only=True, now_utc=AFTER)
    assert engine_after["period"]["bars"] == 255
    assert engine_after["metrics"]["total_return_pct"] == pytest.approx(24.45, abs=1e-9)
    assert engine_after["equity_curve"][-1]["equity"] == pytest.approx(124_445.90, abs=0.01)
    engine_during = _run_engine(window, closed_bars_only=True, now_utc=DURING)
    assert engine_during["period"]["bars"] == 254
    assert engine_during["metrics"]["total_return_pct"] == pytest.approx(22.50, abs=1e-9)

    # 旧兜底（bars[:-1]）只可能在「盘中」巧合正确；收盘后必须 255 根（≠254）
    assert engine_after["period"]["bars"] != len(window) - 1
    assert engine_after["period"]["bars"] == len(window)


# ---------------------------------------------------------------------------
# 3) helper 未收盘反例 + 周线/月线周期结束日
# ---------------------------------------------------------------------------
def test_s1c2_helper_excludes_unclosed_last_bar_and_handles_periods():
    from backtest.closed_bars import INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED, select_closed_bars

    bars = _daily_bars(60)
    during = select_closed_bars(bars, symbol="NVDA", interval="1d", now_utc=DURING)
    after = select_closed_bars(bars, symbol="NVDA", interval="1d", now_utc=AFTER)
    assert len(during) == 59 and during[-1]["date"] == "2026-12-09"
    assert len(after) == 60 and after[-1]["date"] == "2026-12-10"
    assert after[-1]["closed"] is True and after[-1]["is_closed"] is True

    explicit = [dict(b, closed=True) for b in bars[:-1]] + [dict(bars[-1], closed=False)]
    kept = select_closed_bars(explicit, symbol="NVDA", interval="1d", now_utc=AFTER)
    assert len(kept) == 59 and kept[-1]["date"] == "2026-12-09"

    # 周线：2026-12-10 是周四，所在周未走完 → 盘中/周五收盘前都剔除；周五收盘后保留
    weekly = _daily_bars(2, end=date(2026, 12, 10), step=0.002)
    weekly[0]["date"] = "2026-12-04"  # 上周五（已走完）
    during_week = select_closed_bars(weekly, symbol="NVDA", interval="1wk", now_utc=DURING)
    after_week = select_closed_bars(
        weekly, symbol="NVDA", interval="1wk", now_utc=datetime(2026, 12, 11, 22, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in during_week] == ["2026-12-04"]
    assert [b["date"] for b in after_week] == ["2026-12-04", "2026-12-10"]

    # 月线：2026-12-10 当月未走完 → 剔除；12-31 收盘后保留
    monthly = _daily_bars(2, end=date(2026, 12, 10), step=0.002)
    monthly[0]["date"] = "2026-11-28"
    during_month = select_closed_bars(monthly, symbol="NVDA", interval="1mo", now_utc=DURING)
    after_month = select_closed_bars(
        monthly, symbol="NVDA", interval="1mo", now_utc=datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in during_month] == ["2026-11-28"]
    assert [b["date"] for b in after_month] == ["2026-11-28", "2026-12-10"]

    # intraday：无标记保留（风险已登记），显式 closed=False 剔除
    intraday = [
        {"date": "2026-12-10 15:30", "open": 100.0, "high": 101.0, "low": 99.5, "close": 100.5, "volume": 10.0},
        {"date": "2026-12-10 16:30", "open": 100.5, "high": 101.5, "low": 100.0, "close": 101.0, "volume": 11.0},
    ]
    assert len(select_closed_bars(intraday, symbol="NVDA", interval="60m", now_utc=DURING)) == 2
    with_flag = [dict(intraday[0], closed=False), intraday[1]]
    assert len(select_closed_bars(with_flag, symbol="NVDA", interval="60m", now_utc=DURING)) == 1

    print(
        "\nS1C2_HELPER="
        + repr(
            {
                "daily_during": (len(during), during[-1]["date"]),
                "daily_after": (len(after), after[-1]["date"], after[-1].get("closed")),
                "explicit_closed_false_after": (len(kept), kept[-1]["date"]),
                "weekly_during": [b["date"] for b in during_week],
                "weekly_after": [b["date"] for b in after_week],
                "monthly_during": [b["date"] for b in during_month],
                "monthly_after": [b["date"] for b in after_month],
                "intraday_unmarked": 2,
                "intraday_explicit_false": 1,
                "intraday_calendar_supported": INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED,
            }
        )
    )


# ---------------------------------------------------------------------------
# 4) 组合回测：4 路由共用的唯一取数入口 + 2 个真实入口
# ---------------------------------------------------------------------------
def _portfolio_payload(bars: List[Dict[str, object]]) -> Dict[str, object]:
    dsl = json.dumps(
        {
            "name_zh": "S1-C2 独立复核组合",
            "rebalance": "weekly",
            "top_n": 2,
            "weight_scheme": "equal",
            "filter": "close > sma_20",
            "order_by": "rank(ret_20d)",
        },
        ensure_ascii=False,
    )
    return {
        "kind": "dsl_cross_section",
        "source_code": dsl,
        "bars_by_symbol": {"NVDA": bars},
        "benchmark_symbol": "NVDA",
        "benchmark_bars": bars,
        "warmup_bars": 10,
        "initial_capital": 100000.0,
    }


def test_s1c2_portfolio_paths_drop_unclosed_last_bar():
    from engine.portfolio_backtester import prepare_portfolio_data
    from engine.portfolio_runner import (
        _resolve_and_prepare_data,
        execute_evolution_request,
        execute_portfolio_backtest_request,
    )

    bars = _daily_bars(80)
    explicit = [dict(b, closed=True) for b in bars[:-1]] + [dict(bars[-1], closed=False)]
    closed_only = prepare_portfolio_data({"NVDA": explicit}, benchmark_symbol="NVDA", closed_bars_only=True)
    open_ended = prepare_portfolio_data({"NVDA": explicit}, benchmark_symbol="NVDA", closed_bars_only=False)
    assert closed_only.all_dates[-1] == "2026-12-09"
    assert open_ended.all_dates[-1] == "2026-12-10"

    payload = {"bars_by_symbol": {"NVDA": bars}, "benchmark_bars": bars}
    during, *_ = _resolve_and_prepare_data(
        payload, resolved_universe_ref="universe:research", benchmark_symbol="NVDA", closed_bars_now_utc=DURING
    )
    after, *_ = _resolve_and_prepare_data(
        payload, resolved_universe_ref="universe:research", benchmark_symbol="NVDA", closed_bars_now_utc=AFTER
    )
    assert during.all_dates[-1] == "2026-12-09"
    assert after.all_dates[-1] == "2026-12-10"
    open_payload, *_ = _resolve_and_prepare_data(
        {**payload, "closed_bars_only": False},
        resolved_universe_ref="universe:research",
        benchmark_symbol="NVDA",
        closed_bars_now_utc=DURING,
    )
    assert open_payload.all_dates[-1] == "2026-12-10"

    req = _portfolio_payload(bars)
    during_res = execute_portfolio_backtest_request(req, closed_bars_now_utc=DURING)
    after_res = execute_portfolio_backtest_request(req, closed_bars_now_utc=AFTER)
    assert during_res["data_as_of"] == "2026-12-09"
    assert after_res["data_as_of"] == "2026-12-10"

    # strategy_evolution 与组合回测共用同一 prepare；入口必须能把固定时钟转发下去
    import inspect

    for fn in (execute_portfolio_backtest_request, execute_evolution_request):
        assert "closed_bars_now_utc" in inspect.signature(fn).parameters
        assert "closed_bars_now_utc=closed_bars_now_utc" in inspect.getsource(fn)

    print(
        "\nS1C2_PORTFOLIO="
        + repr(
            {
                "prepare_explicit_false_closed_only": closed_only.all_dates[-1],
                "prepare_explicit_false_open_ended": open_ended.all_dates[-1],
                "resolve_during": during.all_dates[-1],
                "resolve_after": after.all_dates[-1],
                "resolve_flag_false_during": open_payload.all_dates[-1],
                "execute_during_data_as_of": during_res["data_as_of"],
                "execute_after_data_as_of": after_res["data_as_of"],
            }
        )
    )


# ---------------------------------------------------------------------------
# 5) strategy_lab：12 阶段验证 + RD-Agent 研究循环
# ---------------------------------------------------------------------------
from backtest.strategies import BaseStrategy  # noqa: E402


class _LeakyStrategy(BaseStrategy):
    """故意前视的策略：让 12 阶段验证在第一阶段就用 closed_bars 计数暴露样本。"""

    description = "S1-C2 independent leaky fixture"

    def __init__(self, **kwargs):
        super().__init__("S1-C2 Leaky", kwargs)

    def generate_signals(self, df):
        closes = df["close"].astype(float)
        future = closes.shift(-3) / closes - 1.0
        sig = pd.Series(0, index=df.index, dtype=int)
        sig[future > 0.02] = 1
        sig[future < -0.02] = -1
        return sig


def test_s1c2_strategy_lab_drops_unclosed_last_bar():
    from strategy_lab.rd_loop import run_controlled_rd_discovery
    from strategy_lab.verifier import run_12_stage_validation

    bars = _daily_bars(240)
    during = run_12_stage_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="s1c2_leaky",
        strategy_cls_override=_LeakyStrategy,
        closed_bars_now_utc=DURING,
    )
    after = run_12_stage_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="s1c2_leaky",
        strategy_cls_override=_LeakyStrategy,
        closed_bars_now_utc=AFTER,
    )
    assert during["stages"][0]["metrics"]["closed_bars"] == 239
    assert after["stages"][0]["metrics"]["closed_bars"] == 240

    rd_bars = _daily_bars(100)
    with pytest.raises(ValueError) as during_err:
        run_controlled_rd_discovery(symbol="NVDA", bars=rd_bars, closed_bars_now_utc=DURING)
    assert "99 < 220" in str(during_err.value)
    with pytest.raises(ValueError) as after_err:
        run_controlled_rd_discovery(symbol="NVDA", bars=rd_bars, closed_bars_now_utc=AFTER)
    assert "100 < 220" in str(after_err.value)

    print(
        "\nS1C2_STRATEGY_LAB="
        + repr(
            {
                "stage0_closed_bars_during": during["stages"][0]["metrics"]["closed_bars"],
                "stage0_closed_bars_after": after["stages"][0]["metrics"]["closed_bars"],
                "rd_during_error": str(during_err.value),
                "rd_after_error": str(after_err.value),
            }
        )
    )


# ---------------------------------------------------------------------------
# 6) 云端复算：默认只用已收盘 K 线
# ---------------------------------------------------------------------------
def _manifest(experiment_id: str) -> Dict[str, object]:
    from backtest.execution_model import EXECUTION_MODEL_VERSION

    snapshot_id = "snap-s1c2-nvda-1d"
    return {
        "schema_version": "1.1",
        "experiment_id": experiment_id,
        "strategy_version_id": "ma_trend_cross:v1",
        "engine_commit": "ded3fe1",
        "instrument_id": "US:NMS:NVDA",
        "timeframe": "1d",
        "snapshot_id": snapshot_id,
        "snapshot_sha256": hashlib.sha256(snapshot_id.encode("utf-8")).hexdigest(),
        "calendar_version": "exchange_calendars_2026.1",
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "parameters_sha256": hashlib.sha256(b'{"fast_period":10,"slow_period":30}').hexdigest(),
        "trial_batch_id": f"batch-{experiment_id}",
        "result_sha256": hashlib.sha256(experiment_id.encode("utf-8")).hexdigest(),
        "status": "LOCAL_RESEARCH",
        "created_at_utc": "2026-12-01T07:00:00Z",
    }


def test_s1c2_cloud_reverification_drops_unclosed_last_bar(monkeypatch):
    import database
    from data_gateway.gateway import gateway as market_gateway
    from models.sync import ExperimentSyncSubmission
    from sync.service import submit_experiment_for_reverification

    bars = _daily_bars(60)
    monkeypatch.setattr(market_gateway, "get_historical_bars", lambda *a, **k: [dict(b) for b in bars])
    spec = {
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "params": {"fast_period": 10, "slow_period": 30},
        "period": "2y",
        "interval": "1d",
    }
    ids = ["exp-s1c2-during", "exp-s1c2-after"]
    try:
        during = submit_experiment_for_reverification(
            manifest=_manifest(ids[0]), strategy_spec=spec, closed_bars_now_utc=DURING
        )
        after = submit_experiment_for_reverification(
            manifest=_manifest(ids[1]), strategy_spec=spec, closed_bars_now_utc=AFTER
        )
        assert during["parity_report"]["bar_count"] == 59
        assert after["parity_report"]["bar_count"] == 60
        print(
            "\nS1C2_SYNC="
            + repr(
                {
                    "during_bar_count": during["parity_report"]["bar_count"],
                    "after_bar_count": after["parity_report"]["bar_count"],
                }
            )
        )
    finally:
        db = database.SessionLocal()
        try:
            db.query(ExperimentSyncSubmission).filter(
                ExperimentSyncSubmission.experiment_id.in_(ids)
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 7) 影子盘 / 自动交易：同一闭合 K 线口径
# ---------------------------------------------------------------------------
def test_s1c2_shadow_and_bot_drop_unclosed_last_bar(monkeypatch):
    from trading.shadow_engine import create_shadow_session, step_shadow_session

    bars = _daily_bars(60)
    sessions: List[int] = []
    try:
        def _step(now_utc):
            session = create_shadow_session(
                {
                    "name": f"S1-C2 复核 {now_utc.timestamp():.0f}",
                    "symbol": "NVDA",
                    "strategy_id": "ma_trend_cross",
                    "interval": "1d",
                    "initial_capital": 100000.0,
                    "closed_bars_only": True,
                }
            )
            sessions.append(int(session["id"]))
            return step_shadow_session(session["id"], bars_override=bars, closed_bars_now_utc=now_utc)

        during = _step(DURING)
        after = _step(AFTER)
        assert during["stepped"] is True
        assert after["stepped"] is True
        assert during["session"]["last_bar_label"] == "2026-12-09"
        assert after["session"]["last_bar_label"] == "2026-12-10"
    finally:
        import database
        from models.shadow import ShadowSession, ShadowTrade

        db = database.SessionLocal()
        try:
            for sid in sessions:
                db.query(ShadowTrade).filter(ShadowTrade.session_id == sid).delete(synchronize_session=False)
                db.query(ShadowSession).filter(ShadowSession.id == sid).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    import trading.bot_runner as bot_runner

    monkeypatch.setattr(bot_runner.gateway, "get_trend_bars", lambda *a, **k: ([dict(b) for b in bars], {}))
    during_df = bot_runner._fetch_closed_bars_df("NVDA", "1d", True, False, now_utc=DURING)
    after_df = bot_runner._fetch_closed_bars_df("NVDA", "1d", True, False, now_utc=AFTER)
    opened_df = bot_runner._fetch_closed_bars_df("NVDA", "1d", False, False)
    assert len(during_df) == 59
    assert str(during_df.iloc[-1]["date"])[:10] == "2026-12-09"
    assert len(after_df) == 60
    assert str(after_df.iloc[-1]["date"])[:10] == "2026-12-10"
    assert len(opened_df) == 60

    print(
        "\nS1C2_SHADOW_BOT="
        + repr(
            {
                "shadow_during_last_bar": during["session"]["last_bar_label"],
                "shadow_after_last_bar": after["session"]["last_bar_label"],
                "bot_during_rows": len(during_df),
                "bot_after_rows": len(after_df),
                "bot_open_ended_rows": len(opened_df),
            }
        )
    )


# ---------------------------------------------------------------------------
# 8) AST 独立扫描：13 个入口无「丢最后一根」，9 个 selector owner 用唯一 helper
# ---------------------------------------------------------------------------
def _drop_last_slices(src: str) -> List[str]:
    def _minus_one(node) -> bool:
        return (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and node.operand.value == 1
        )

    def _len_minus_one(node) -> bool:
        return (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Sub)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "len"
            and _minus_one(node.right)
        )

    collections = {"bars", "raw_list", "rows", "bar_list", "raw_bars", "closed_bars", "bars_override"}
    hits: List[str] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Subscript) or not isinstance(node.value, ast.Name):
            continue
        if node.value.id not in collections:
            continue
        sl = node.slice
        if not isinstance(sl, ast.Slice) or sl.step is not None or sl.upper is None:
            continue
        lower_ok = sl.lower is None or (isinstance(sl.lower, ast.Constant) and sl.lower.value == 0)
        if lower_ok and (_minus_one(sl.upper) or _len_minus_one(sl.upper)):
            hits.append(f"{node.value.id}[{ast.unparse(sl)}] line {node.lineno}")
    return hits


def test_s1c2_ast_guard_no_drop_last_and_selector_owners():
    for rel in CLOSED_BAR_ENTRY_FILES:
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert not _drop_last_slices(src), f"{rel} 仍存在丢最后一根兜底：{_drop_last_slices(src)}"
        assert "select_closed_bars" in src or "closed_bars_only" in src, f"{rel} 未接入唯一口径"
    for rel in SELECTOR_OWNERS:
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "select_closed_bars" in src, f"{rel} 未使用唯一选择器"
        assert "_is_bar_closed_for_market" not in src, f"{rel} 又自建日历判定"
