"""S1-B 防复发：闭合 K 线只有一个口径，同步/异步回测不再分叉。

背景（docs/audit/19_V2.1_S1_baseline.md）：
- `/api/backtest/run` 拿到无 `closed` 标记的日线时，旧引擎 `_select_closed_bars` 兜底
  `bars[:-1]`，把已收盘的最后一根也删掉 → 22.50；
- `/api/jobs` backtest 先经 gateway 日历判定打标 → 24.45。
同一批 255 根 K 线两条路径差 1.95pp。

这里的守卫全部**行为级**：固定 `now_utc` 覆盖「收盘后」与「盘中」两个时钟，
再用真实 `BacktestEngine.run_backtest` 复算；只要有人重新引入“丢最后一根”的兜底，
或者某个入口又各写一套过滤，本文件就会失败。
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

import pandas as pd
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backtest.closed_bars import select_closed_bars  # noqa: E402
from backtest.engine import BacktestEngine  # noqa: E402
from backtest.strategies import BaseStrategy  # noqa: E402

STRATEGY = {"fast_period": 10, "slow_period": 30}
AFTER_CLOSE = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)  # 美股 2026-12-10 已收盘
DURING_SESSION = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)  # 美股 2026-12-10 盘中


def _business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        if cur.weekday() == 0:
            cur = cur - timedelta(days=3)
        else:
            cur = cur - timedelta(days=1)
    return list(reversed(days))


def _daily_bars(days: List[date], start_price: float = 100.0, step_pct: float = 0.004) -> List[Dict[str, object]]:
    """Deterministic rising OHLCV series; no provider closure marks (like a real yfinance daily feed)."""
    bars: List[Dict[str, object]] = []
    price = start_price
    for idx, day in enumerate(days):
        prev = price
        price = round(prev * (1.0 + step_pct), 4)
        bars.append(
            {
                "date": day.isoformat(),
                "open": round(prev, 4),
                "high": round(max(prev, price) * 1.004, 4),
                "low": round(min(prev, price) * 0.996, 4),
                "close": price,
                "volume": 1_000_000.0 + idx,
            }
        )
    return bars


def _run(bars: List[Dict[str, object]], *, closed_bars_only: bool, now_utc: datetime | None = None):
    return BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_params=dict(STRATEGY),
        initial_capital=100000.0,
        commission_per_trade=1.0,
        slippage_pct=0.0005,
        stop_loss_pct=None,
        take_profit_pct=None,
        closed_bars_only=closed_bars_only,
        closed_bars_now_utc=now_utc,
    )


# ---------------------------------------------------------------------------
# 1) helper 语义：已收盘保留并补标记；未收盘剔除；显式标记优先
# ---------------------------------------------------------------------------
def test_helper_keeps_every_closed_daily_bar_and_stamps_flags():
    bars = _daily_bars(_business_days(date(2020, 1, 31), 30))  # 历史日期，任何时钟都已收盘
    kept = select_closed_bars(bars, symbol="NVDA", interval="1d")
    assert len(kept) == len(bars)
    assert all(b.get("closed") is True and b.get("is_closed") is True for b in kept)


def test_helper_excludes_bar_whose_session_has_not_closed():
    bars = _daily_bars([date(2026, 12, 9), date(2026, 12, 10)])
    kept = select_closed_bars(bars, symbol="NVDA", interval="1d", now_utc=DURING_SESSION)
    assert [b["date"] for b in kept] == ["2026-12-09"]

    kept_after_close = select_closed_bars(bars, symbol="NVDA", interval="1d", now_utc=AFTER_CLOSE)
    assert [b["date"] for b in kept_after_close] == ["2026-12-09", "2026-12-10"]


def test_helper_honours_explicit_provider_flags():
    bars = _daily_bars([date(2020, 1, 2), date(2020, 1, 3)])
    bars[0]["closed"] = True
    bars[1]["closed"] = False
    kept = select_closed_bars(bars, symbol="NVDA", interval="1d")
    assert [b["date"] for b in kept] == ["2020-01-02"]


# ---------------------------------------------------------------------------
# 2) 根因守卫：无标记的已收盘最后一根必须参与回测（旧实现会少算一根）
# ---------------------------------------------------------------------------
def test_engine_keeps_closed_last_bar_instead_of_dropping_it():
    bars = _daily_bars(_business_days(date(2020, 12, 31), 255))
    raw = _run(bars, closed_bars_only=True)
    flagged = _run([{**b, "closed": True, "is_closed": True} for b in bars], closed_bars_only=True)

    assert raw["success"] is True, raw.get("gate_error")
    assert raw["period"]["bars"] == len(bars) == 255  # 旧实现返回 254
    assert flagged["period"]["bars"] == 255
    assert raw["metrics"]["total_return_pct"] == pytest.approx(
        flagged["metrics"]["total_return_pct"], abs=1e-9
    )


# ---------------------------------------------------------------------------
# 3) 时钟矩阵：收盘后 255 根、盘中 254 根；两种时钟下“原始 bars”与“已打标 bars”必须同值
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("now_utc", "expected_bars", "expected_last_date"),
    [
        (AFTER_CLOSE, 255, "2026-12-10"),
        (DURING_SESSION, 254, "2026-12-09"),
    ],
    ids=["utc_after_close", "utc_during_session"],
)
def test_engine_closed_bar_result_is_clock_consistent(now_utc, expected_bars, expected_last_date):
    bars = _daily_bars(_business_days(date(2026, 12, 10), 255))

    raw = _run(bars, closed_bars_only=True, now_utc=now_utc)
    gateway_style = select_closed_bars(bars, symbol="NVDA", interval="1d", now_utc=now_utc)
    flagged = _run(gateway_style, closed_bars_only=True, now_utc=now_utc)

    assert raw["success"] is True, raw.get("gate_error")
    assert raw["period"]["bars"] == expected_bars
    assert str(raw["equity_curve"][-1]["date"])[:10] == expected_last_date
    assert raw["metrics"]["total_return_pct"] == pytest.approx(
        flagged["metrics"]["total_return_pct"], abs=1e-5
    )

    open_ended = _run(bars, closed_bars_only=False, now_utc=now_utc)
    assert open_ended["period"]["bars"] == 255  # 显式关闭过滤时未收盘 K 线仍在


# ---------------------------------------------------------------------------
# 4) 入口守卫：回测入口不得再各写一套“丢最后一根”的过滤
# ---------------------------------------------------------------------------
CLOSED_BAR_ENTRY_FILES = (
    "backtest/engine.py",
    "backtest/validator.py",
    "backtest/robustness.py",
    "backtest/cash_parking.py",
    "api/backtest.py",
    "jobs/runner.py",
    "engine/portfolio_runner.py",
    "engine/portfolio_backtester.py",
    "strategy_lab/verifier.py",
    "strategy_lab/rd_loop.py",
    "sync/service.py",
    "trading/shadow_engine.py",
    "trading/bot_runner.py",
)


def _drop_last_row_slices(src: str) -> List[str]:
    """Return ``X[:-1]`` / ``X[0:-1]`` / ``X[:len(X)-1]`` slice expressions in code."""
    import ast

    def _is_minus_one(node) -> bool:
        return (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and node.operand.value == 1
        )

    def _is_len_minus_one(node) -> bool:
        return (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Sub)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "len"
            and _is_minus_one(node.right)
        )

    # `eval_bars[:-1]` is the NEXT_OPEN decision/exec split, not a closed-bar filter,
    # so it is intentionally not in this name set.
    bar_collections = {
        "bars",
        "raw_list",
        "rows",
        "bar_list",
        "raw_bars",
        "closed_bars",
        "bars_override",
    }
    found: List[str] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Subscript) or not isinstance(node.value, ast.Name):
            continue
        name = node.value.id
        if name not in bar_collections:
            continue
        sl = node.slice
        if not isinstance(sl, ast.Slice) or sl.step is not None:
            continue
        lower_ok = sl.lower is None or (isinstance(sl.lower, ast.Constant) and sl.lower.value == 0)
        if not lower_ok:
            continue
        upper = sl.upper
        if upper is None:
            continue
        if _is_minus_one(upper) or _is_len_minus_one(upper):
            found.append(f"{name}[{ast.unparse(sl)}] at line {node.lineno}")
    return found


#: Files that own a closed-bar decision and therefore must call the single selector.
SELECTOR_OWNERS = (
    "backtest/engine.py",
    "api/backtest.py",
    "jobs/runner.py",
    "engine/portfolio_backtester.py",
    "strategy_lab/verifier.py",
    "strategy_lab/rd_loop.py",
    "sync/service.py",
    "trading/shadow_engine.py",
    "trading/bot_runner.py",
)


def test_backtest_entries_do_not_reimplement_closed_bar_filter():
    for rel in CLOSED_BAR_ENTRY_FILES:
        src = (BACKEND_DIR / rel).read_text(encoding="utf-8")
        hits = _drop_last_row_slices(src)
        assert not hits, f"{rel} 又出现“丢最后一根”的闭合 K 线兜底：{hits}"
        assert "select_closed_bars" in src or "closed_bars_only" in src, (
            f"{rel} 既没有使用唯一口径 backtest.closed_bars，也没有把 closed_bars_only 传给下游"
        )
    for rel in SELECTOR_OWNERS:
        src = (BACKEND_DIR / rel).read_text(encoding="utf-8")
        assert "select_closed_bars" in src, f"{rel} 未使用唯一口径 backtest.closed_bars"


# ---------------------------------------------------------------------------
# 5) 周期口径与已知风险：1wk / 1mo 按周期结束日判定，intraday 明确登记风险
# ---------------------------------------------------------------------------
def test_helper_judges_weekly_bar_by_period_end_not_bar_date():
    # 2026-12-04 is a Friday (week complete); 2026-12-10 is a Thursday (week still running)
    bars = _daily_bars([date(2026, 12, 4), date(2026, 12, 10)])
    during = select_closed_bars(
        bars, symbol="NVDA", interval="1wk", now_utc=datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in during] == ["2026-12-04"]

    after = select_closed_bars(
        bars, symbol="NVDA", interval="1wk", now_utc=datetime(2026, 12, 11, 22, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in after] == ["2026-12-04", "2026-12-10"]


def test_helper_judges_monthly_bar_by_period_end_not_bar_date():
    bars = _daily_bars([date(2026, 11, 30), date(2026, 12, 10)])
    during = select_closed_bars(
        bars, symbol="NVDA", interval="1mo", now_utc=datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in during] == ["2026-11-30"]

    after = select_closed_bars(
        bars, symbol="NVDA", interval="1mo", now_utc=datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
    )
    assert [b["date"] for b in after] == ["2026-11-30", "2026-12-10"]


def test_intraday_unmarked_bars_are_kept_and_risk_is_registered():
    from backtest.closed_bars import INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED

    assert INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED is False  # S1-E-F9 registered risk, not silent
    bars = [
        {"date": "2026-12-10 15:30", "open": 100.0, "high": 101.0, "low": 99.5, "close": 100.5, "volume": 10.0},
        {"date": "2026-12-10 16:30", "open": 100.5, "high": 101.5, "low": 100.0, "close": 101.0, "volume": 11.0},
    ]
    assert len(select_closed_bars(bars, symbol="NVDA", interval="60m", now_utc=DURING_SESSION)) == 2
    explicit = [dict(bars[0], closed=False), bars[1]]
    assert len(select_closed_bars(explicit, symbol="NVDA", interval="60m", now_utc=DURING_SESSION)) == 1


# ---------------------------------------------------------------------------
# 6) portfolio：4 条组合回测路由共用同一取数/过滤口径
# ---------------------------------------------------------------------------
SAMPLE_PORTFOLIO_DSL = json.dumps(
    {
        "name_zh": "S1-F 组合口径守卫",
        "rebalance": "weekly",
        "top_n": 2,
        "weight_scheme": "equal",
        "filter": "close > sma_20",
        "order_by": "rank(ret_20d)",
    },
    ensure_ascii=False,
)


def test_portfolio_prepare_uses_fixed_clock_for_unclosed_bars():
    from engine.portfolio_runner import _resolve_and_prepare_data

    bars = _daily_bars(_business_days(date(2026, 12, 10), 60))
    payload = {"bars_by_symbol": {"NVDA": bars}, "benchmark_bars": bars}

    during, *_ = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref="universe:research",
        benchmark_symbol="NVDA",
        closed_bars_now_utc=DURING_SESSION,
    )
    after, *_ = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref="universe:research",
        benchmark_symbol="NVDA",
        closed_bars_now_utc=AFTER_CLOSE,
    )
    assert during.all_dates[-1] == "2026-12-09"
    assert after.all_dates[-1] == "2026-12-10"


def test_portfolio_backtester_drops_explicit_unclosed_bars():
    from engine.portfolio_backtester import prepare_portfolio_data

    bars = _daily_bars(_business_days(date(2026, 12, 10), 60))
    bars[-1]["closed"] = False
    closed_only = prepare_portfolio_data({"NVDA": bars}, benchmark_symbol="NVDA", closed_bars_only=True)
    open_ended = prepare_portfolio_data({"NVDA": bars}, benchmark_symbol="NVDA", closed_bars_only=False)
    assert closed_only.all_dates[-1] == "2026-12-09"
    assert open_ended.all_dates[-1] == "2026-12-10"


def test_portfolio_backtest_request_honours_fixed_clock():
    from engine.portfolio_runner import execute_portfolio_backtest_request

    bars = _daily_bars(_business_days(date(2026, 12, 10), 80))
    payload = {
        "kind": "dsl_cross_section",
        "source_code": SAMPLE_PORTFOLIO_DSL,
        "bars_by_symbol": {"NVDA": bars},
        "benchmark_symbol": "NVDA",
        "benchmark_bars": bars,
        "warmup_bars": 10,
        "initial_capital": 100000.0,
    }
    during = execute_portfolio_backtest_request(payload, closed_bars_now_utc=DURING_SESSION)
    after = execute_portfolio_backtest_request(payload, closed_bars_now_utc=AFTER_CLOSE)
    assert during["data_as_of"] == "2026-12-09"
    assert after["data_as_of"] == "2026-12-10"


def test_portfolio_entry_points_forward_fixed_clock_to_shared_prepare():
    """4 portfolio routes funnel into these two entry functions; both must forward the clock."""
    import inspect

    from engine.portfolio_runner import execute_evolution_request, execute_portfolio_backtest_request

    for fn in (execute_portfolio_backtest_request, execute_evolution_request):
        assert "closed_bars_now_utc" in inspect.signature(fn).parameters, fn.__name__
        assert "closed_bars_now_utc=closed_bars_now_utc" in inspect.getsource(fn), fn.__name__


# ---------------------------------------------------------------------------
# 7) strategy_lab：12 阶段验证与 RD-Agent 研究循环
# ---------------------------------------------------------------------------
class _LeakyFutureStrategy(BaseStrategy):
    """Deliberately leaky strategy so 12-stage validation short-circuits at Stage 2."""

    description = "S1-F future-leak fixture for closed-bar tests"

    def __init__(self, **kwargs):
        super().__init__("Leaky Future Strategy", kwargs)

    def generate_signals(self, df):
        closes = df["close"].astype(float)
        future_ret = closes.shift(-3) / closes - 1.0
        sig = pd.Series(0, index=df.index, dtype=int)
        sig[future_ret > 0.02] = 1
        sig[future_ret < -0.02] = -1
        return sig


def test_strategy_validation_selects_bars_with_fixed_clock():
    from strategy_lab.verifier import run_12_stage_validation

    bars = _daily_bars(_business_days(date(2026, 12, 10), 240))
    during = run_12_stage_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="leaky_mock",
        strategy_cls_override=_LeakyFutureStrategy,
        closed_bars_now_utc=DURING_SESSION,
    )
    after = run_12_stage_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="leaky_mock",
        strategy_cls_override=_LeakyFutureStrategy,
        closed_bars_now_utc=AFTER_CLOSE,
    )
    assert during["stages"][0]["metrics"]["closed_bars"] == 239
    assert after["stages"][0]["metrics"]["closed_bars"] == 240


def test_rd_discovery_selects_bars_with_fixed_clock():
    from strategy_lab.rd_loop import run_controlled_rd_discovery

    bars = _daily_bars(_business_days(date(2026, 12, 10), 100))
    with pytest.raises(ValueError) as during:
        run_controlled_rd_discovery(symbol="NVDA", bars=bars, closed_bars_now_utc=DURING_SESSION)
    assert "99 < 220" in str(during.value)

    with pytest.raises(ValueError) as after:
        run_controlled_rd_discovery(symbol="NVDA", bars=bars, closed_bars_now_utc=AFTER_CLOSE)
    assert "100 < 220" in str(after.value)


# ---------------------------------------------------------------------------
# 8) 云端复算：默认只算已收盘 K 线
# ---------------------------------------------------------------------------
_MANIFEST_EXECUTION_MODEL_VERSION = None


def _manifest(experiment_id: str) -> Dict[str, object]:
    global _MANIFEST_EXECUTION_MODEL_VERSION
    if _MANIFEST_EXECUTION_MODEL_VERSION is None:
        from backtest.execution_model import EXECUTION_MODEL_VERSION

        _MANIFEST_EXECUTION_MODEL_VERSION = EXECUTION_MODEL_VERSION
    snapshot_id = "snap-s1f-nvda-1d"
    return {
        "schema_version": "1.1",
        "experiment_id": experiment_id,
        "strategy_version_id": "ma_trend_cross:v1",
        "engine_commit": "efb445d",
        "instrument_id": "US:NMS:NVDA",
        "timeframe": "1d",
        "snapshot_id": snapshot_id,
        "snapshot_sha256": hashlib.sha256(snapshot_id.encode("utf-8")).hexdigest(),
        "calendar_version": "exchange_calendars_2026.1",
        "execution_model_version": _MANIFEST_EXECUTION_MODEL_VERSION,
        "parameters_sha256": hashlib.sha256(b'{"fast_period":10,"slow_period":30}').hexdigest(),
        "trial_batch_id": f"batch-{experiment_id}",
        "result_sha256": hashlib.sha256(experiment_id.encode("utf-8")).hexdigest(),
        "status": "LOCAL_RESEARCH",
        "created_at_utc": "2026-11-28T07:00:00Z",
    }


def test_cloud_reverification_defaults_to_closed_bars(monkeypatch):
    import database
    from models.sync import ExperimentSyncSubmission
    from sync.service import submit_experiment_for_reverification

    from data_gateway.gateway import gateway as market_gateway

    bars = _daily_bars(_business_days(date(2026, 12, 10), 60))
    monkeypatch.setattr(market_gateway, "get_historical_bars", lambda *a, **k: [dict(b) for b in bars])
    spec = {
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "params": {"fast_period": 10, "slow_period": 30},
        "period": "2y",
        "interval": "1d",
    }
    try:
        during = submit_experiment_for_reverification(
            manifest=_manifest("exp-s1f-during"),
            strategy_spec=spec,
            closed_bars_now_utc=DURING_SESSION,
        )
        after = submit_experiment_for_reverification(
            manifest=_manifest("exp-s1f-after"),
            strategy_spec=spec,
            closed_bars_now_utc=AFTER_CLOSE,
        )
        assert during["parity_report"]["bar_count"] == 59
        assert after["parity_report"]["bar_count"] == 60
    finally:
        db = database.SessionLocal()
        try:
            db.query(ExperimentSyncSubmission).filter(
                ExperimentSyncSubmission.experiment_id.in_(["exp-s1f-during", "exp-s1f-after"])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 9) 影子盘与自动交易：同一闭合 K 线口径（NEXT_OPEN 语义不变）
# ---------------------------------------------------------------------------
def test_shadow_session_selects_bars_with_fixed_clock(monkeypatch):
    import backtest.closed_bars as closed_bars_mod
    from trading.shadow_engine import create_shadow_session, step_shadow_session

    bars = _daily_bars(_business_days(date(2026, 12, 10), 60))

    def _make_session() -> dict:
        return create_shadow_session(
            {
                "name": "S1-F 影子口径",
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "interval": "1d",
                "initial_capital": 100000.0,
                "closed_bars_only": True,
            }
        )

    seen: Dict[str, object] = {}
    real_select = closed_bars_mod.select_closed_bars

    def _spy(bars_arg, **kwargs):
        out = real_select(bars_arg, **kwargs)
        seen["in"] = len(list(bars_arg))
        seen["out"] = len(out)
        seen["now_utc"] = kwargs.get("now_utc")
        return out

    monkeypatch.setattr(closed_bars_mod, "select_closed_bars", _spy)
    for now_utc, expected in ((DURING_SESSION, 59), (AFTER_CLOSE, 60)):
        session = _make_session()
        step_shadow_session(session["id"], bars_override=bars, closed_bars_now_utc=now_utc)
        assert seen["in"] == 60
        assert seen["out"] == expected
        assert seen["now_utc"] == now_utc


def test_bot_runner_selects_bars_with_fixed_clock(monkeypatch):
    import trading.bot_runner as bot_runner

    bars = _daily_bars(_business_days(date(2026, 12, 10), 60))
    monkeypatch.setattr(bot_runner.gateway, "get_trend_bars", lambda *a, **k: ([dict(b) for b in bars], {}))
    during = bot_runner._fetch_closed_bars_df("NVDA", "1d", True, False, now_utc=DURING_SESSION)
    after = bot_runner._fetch_closed_bars_df("NVDA", "1d", True, False, now_utc=AFTER_CLOSE)
    opened = bot_runner._fetch_closed_bars_df("NVDA", "1d", False, False)
    assert len(during) == 59
    assert len(after) == 60
    assert len(opened) == 60


# ---------------------------------------------------------------------------
# 10) 异步 parameter_sweep：flag 必须透传到网格（同步/异步一致）
# ---------------------------------------------------------------------------
def test_parameter_sweep_job_forwards_closed_bars_flag(monkeypatch):
    import threading
    import types

    import backtest.robustness as robustness
    from jobs.runner import LocalJobManager

    captured: Dict[str, object] = {}

    def _fake_heatmap(**kwargs):
        captured.update(kwargs)
        return {"verdict": "RESEARCH_ONLY"}

    monkeypatch.setattr(robustness, "run_2d_param_heatmap", _fake_heatmap)
    manager = LocalJobManager(max_workers=1)
    monkeypatch.setattr(manager, "_update_running_progress", lambda *a, **k: True)
    bars = _daily_bars(_business_days(date(2020, 12, 31), 80))
    monkeypatch.setattr(manager, "_load_bars_for_job", lambda *a, **k: [dict(b) for b in bars])

    for flag in (True, False):
        handle = types.SimpleNamespace(
            payload={
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "param_grid": {"fast_period": [5, 10], "slow_period": [25, 35]},
                "closed_bars_only": flag,
            },
            cancel_event=threading.Event(),
            job_type="parameter_sweep",
            job_id="job-s1f",
            parquet_root=None,
        )
        manager._execute_parameter_sweep_job(handle)
        assert captured["closed_bars_only"] is flag


# ---------------------------------------------------------------------------
# 11) 入口守卫（扩展）：扫描全部回测入口，识别 X[:-1] / X[0:-1] / X[:len(X)-1]
# ---------------------------------------------------------------------------
