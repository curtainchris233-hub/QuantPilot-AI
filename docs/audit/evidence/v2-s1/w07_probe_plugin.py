"""S1-A 只读取证插件：记录每条回测路径交给 BacktestEngine 的 K 线集合与结果。

用法（在 backend 目录；插件文件不修改任何仓库代码）：
    W07_PROBE=1 W07_PROBE_OUT=/tmp/w07_probe.json PYTHONPATH=<本目录绝对路径> \
      .venv/bin/python -m pytest -q -p w07_probe_plugin \
      tests/e2e_v45/test_v45_tier4_workloads.py::test_t4_w07_async_local_compute_queue_cancel_crash_recovery_and_hotspot_parity_journey

记录内容：gateway.get_historical_bars 的入参/出参根数、是否带 closed 标记；jobs._load_bars_for_job；
engine._select_closed_bars 的入参/出参；engine.run_backtest 的根数与 total_return_pct；
gateway._is_bar_closed_for_market 的判定。这些数字就是本文档第 2、3 节的证据来源。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time

import pytest

RECORDS = []
OUT = os.environ.get("W07_PROBE_OUT") or os.path.join(tempfile.gettempdir(), "w07_probe.json")


def _rec(kind, **kw):
    RECORDS.append({"ts": time.time(), "thread": threading.current_thread().name, "kind": kind, **kw})


def _summ(bars):
    if not bars:
        return {"n": 0}
    flags = sum(1 for b in bars if b.get("closed") is not None or b.get("is_closed") is not None)
    return {
        "n": len(bars),
        "first": str(bars[0].get("date"))[:19],
        "last": str(bars[-1].get("date"))[:19],
        "tail3": [str(b.get("date"))[:19] for b in bars[-3:]],
        "flag_count": flags,
        "last_flags": {k: bars[-1].get(k) for k in ("closed", "is_closed")},
    }


@pytest.fixture(autouse=True)
def _w07_probe():
    if not os.environ.get("W07_PROBE"):
        yield
        return
    try:
        import backtest.engine as eng
        from backtest.engine import BacktestEngine
        from data_gateway.gateway import MarketDataGateway
        from jobs.runner import LocalJobManager

        gwmod = sys.modules[MarketDataGateway.__module__]
    except Exception as exc:  # pragma: no cover - import order depends on the app
        _rec("import_failed", error=str(exc))
        yield
        return

    orig_ghb = MarketDataGateway.get_historical_bars
    orig_rb = BacktestEngine.run_backtest.__func__
    orig_sel = eng._select_closed_bars
    orig_ibc = gwmod._is_bar_closed_for_market
    orig_load = LocalJobManager._load_bars_for_job

    def ghb(self, symbol, period="1y", interval="1d", force_refresh=False, closed_only=False):
        res = orig_ghb(
            self,
            symbol,
            period=period,
            interval=interval,
            force_refresh=force_refresh,
            closed_only=closed_only,
        )
        _rec(
            "gateway.get_historical_bars",
            symbol=symbol,
            period=period,
            interval=interval,
            closed_only=closed_only,
            bars=_summ(res),
        )
        return res

    def sel(bars, closed_bars_only):
        out = orig_sel(bars, closed_bars_only)
        _rec("engine._select_closed_bars", closed_bars_only=closed_bars_only, **{"in": _summ(bars), "out": _summ(out)})
        return out

    def ibc(bar_date_str, market, now_utc=None):
        res = orig_ibc(bar_date_str, market, now_utc)
        _rec("gateway._is_bar_closed_for_market", date=str(bar_date_str)[:19], market=market, closed=bool(res))
        return res

    def rb(cls, *a, **kw):
        bars = kw.get("bars")
        if bars is None and len(a) > 1:
            bars = a[1]
        res = orig_rb(cls, *a, **kw)
        metrics = (res or {}).get("metrics") or {}
        _rec(
            "engine.run_backtest",
            symbol=kw.get("symbol", a[0] if a else None),
            strategy_id=kw.get("strategy_id"),
            closed_bars_only=kw.get("closed_bars_only"),
            n_trials=kw.get("n_trials"),
            bars=_summ(bars or []),
            total_return_pct=metrics.get("total_return_pct"),
            sharpe=metrics.get("sharpe_ratio"),
            trade_count=metrics.get("trade_count"),
            success=(res or {}).get("success"),
        )
        return res

    def load(self, handle, **kw):
        res = orig_load(self, handle, **kw)
        _rec(
            "jobs._load_bars_for_job",
            symbol=kw.get("symbol"),
            period=kw.get("period"),
            closed_bars_only=kw.get("closed_bars_only"),
            bars=_summ(res),
        )
        return res

    MarketDataGateway.get_historical_bars = ghb
    BacktestEngine.run_backtest = classmethod(rb)
    eng._select_closed_bars = sel
    gwmod._is_bar_closed_for_market = ibc
    LocalJobManager._load_bars_for_job = load
    _rec("patched")
    try:
        yield
    finally:
        MarketDataGateway.get_historical_bars = orig_ghb
        BacktestEngine.run_backtest = classmethod(orig_rb)
        eng._select_closed_bars = orig_sel
        gwmod._is_bar_closed_for_market = orig_ibc
        LocalJobManager._load_bars_for_job = orig_load


def pytest_sessionfinish(session, exitstatus):
    if RECORDS:
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump({"exitstatus": int(exitstatus), "records": RECORDS}, fh, ensure_ascii=False, indent=1)
