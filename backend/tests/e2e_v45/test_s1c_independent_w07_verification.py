"""S1-C 独立证伪测试：用原始 harness bars 复算 W07，并与同步/异步接口对账。

本文件不把被测引擎的结论当依据：
- 收益/现金/持仓/成交时点由 `scripts/verify_w07_independent.py` 独立实现重算；
- 接口（`/api/backtest/run`、`/api/jobs` backtest）只作为被验证对象读取输出；
- 反例用「固定时钟 + 未收盘末根」构造，证明新检查会把未收盘 K 线挡住，
  且强行纳入时数值必然变化（1.94pp）。

时钟无关性：
- 解释 22.50/24.45 与反例的用例全部固定 provider 末根 = 2026-12-10、固定 now_utc，
  任何日期运行结果一致；
- 接口 parity 用例从 harness 实际原始 bars 出发，并按「运行时刻最后一根是否已收盘」
  自行决定期望的 255/254 根集合，不假设运行时刻。
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "verify_w07_independent", _REPO_ROOT / "scripts" / "verify_w07_independent.py"
)
assert _SPEC and _SPEC.loader
indep = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = indep  # dataclass 需要能找到所属模块
_SPEC.loader.exec_module(indep)

W07_PAYLOAD = {
    "symbol": "NVDA",
    "strategy_id": "ma_trend_cross",
    "params": {"fast_period": 10, "slow_period": 30},
    "period": "1y",
}

# 固定 provider 序列末根与固定时钟（不依赖运行日期）
FIXED_END_DATE = date(2026, 12, 10)
DURING_SESSION_UTC = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)  # 美股盘中 10:00 EST
AFTER_CLOSE_UTC = datetime(2026, 12, 10, 21, 0, 1, tzinfo=timezone.utc)  # 收盘后 16:00:01 EST


def _fixed_window():
    return indep.bars_1y(end_date=FIXED_END_DATE)


def test_s1c_provider_bars_are_reproducible_from_harness_definition(provider_harness):
    """原始数据指纹：harness 里的 NVDA 序列必须能由公开定义独立重建（不经过业务模块）。"""
    raw = list(provider_harness.profiles["NVDA"].bars)
    rebuilt = indep.generate_harness_bars(end_date=indep._parse_day(raw[-1]["date"]))
    assert len(rebuilt) == len(raw) == 320
    for a, b in zip(rebuilt, raw):
        assert a["date"] == b["date"]
        for field in ("open", "high", "low", "close", "volume"):
            assert float(a[field]) == pytest.approx(float(b[field]), abs=1e-9)
    # 固定基准日重新生成：period=1y → 最后 255 根，首末日期稳定
    fixed = _fixed_window()
    assert len(fixed) == 255
    assert fixed[0]["date"] == "2025-12-19" and fixed[-1]["date"] == "2026-12-10"


def test_s1c_independent_recompute_explains_2250_and_2445():
    """独立复算：22.50 = 截至 2026-12-09（254 根）；24.45 = 含 2026-12-10（255 根）。"""
    window = _fixed_window()
    r255 = indep.run_independent_backtest(window, "all_255")
    r254 = indep.run_independent_backtest(window[:-1], "exclude_last")

    # 数值本身（不引用开发方结论，由本脚本逐根重算）
    assert round(r255.total_return_pct, 2) == 24.45
    assert round(r254.total_return_pct, 2) == 22.50
    assert r255.final_equity == pytest.approx(124_445.90, abs=0.01)
    assert r254.final_equity == pytest.approx(122_502.42, abs=0.01)

    # 差异来源：现金/股数/成交完全相同，只差期末盯市那一根
    assert r255.final_cash == r254.final_cash == pytest.approx(5_423.44, abs=0.01)
    assert r255.final_shares == r254.final_shares == pytest.approx(833.0, abs=1e-9)
    assert [(t.action, t.date, round(t.price, 4), t.shares) for t in r255.trades] == [
        (t.action, t.date, round(t.price, 4), t.shares) for t in r254.trades
    ]
    expected_delta = r255.final_shares * (float(window[-1]["close"]) - float(window[-2]["close"]))
    assert (r255.final_equity - r254.final_equity) == pytest.approx(expected_delta, abs=0.01)
    assert (r255.total_return_pct - r254.total_return_pct) == pytest.approx(1.9435, abs=1e-4)

    # 成交时点独立记录（次根开盘成交，严格因果）
    buys = [(t.date, round(t.price, 4), t.shares) for t in r255.trades if t.action == "BUY"]
    assert [x[0] for x in buys] == ["2026-03-05", "2026-05-22", "2026-06-09", "2026-09-21", "2026-11-30"]
    sells = [(t.date, round(t.price, 4), t.shares) for t in r255.trades if t.action.startswith("SELL")]
    assert [x[0] for x in sells] == ["2026-04-29", "2026-06-04", "2026-08-24", "2026-10-30"]
    assert all(t[0] < t_[0] for t, t_ in zip(sells, buys[1:]))  # 卖出先于下一次买入


def test_s1c_sync_and_async_parity_against_independent_recompute(local_research_client, provider_harness, v45_helpers):
    """同一 payload：同步 /api/backtest/run 与异步 /api/jobs backtest 必须都等于独立复算值。"""
    window = list(provider_harness.profiles["NVDA"].bars)[-indep.PERIOD_1Y_BARS:]
    rebuilt = indep.generate_harness_bars(end_date=indep._parse_day(window[-1]["date"]))[-indep.PERIOD_1Y_BARS:]
    assert [(b["date"], b["close"]) for b in window] == [(b["date"], b["close"]) for b in rebuilt]

    now_start = datetime.now(timezone.utc)
    last_closed_start = indep.is_closed(indep._parse_day(window[-1]["date"]), now_start)

    sync_resp = local_research_client.post("/api/backtest/run", json=W07_PAYLOAD)
    assert sync_resp.status_code == 200, sync_resp.text
    sync = sync_resp.json()

    job_resp = local_research_client.post("/api/jobs", json={"job_type": "backtest", "payload": dict(W07_PAYLOAD)})
    assert job_resp.status_code == 202, job_resp.text
    done = v45_helpers.poll_job_until_terminal(local_research_client, job_resp.json()["job_id"])
    assert done["status"] == "SUCCEEDED", done
    job_result = done.get("result") or {}
    job_metrics = job_result.get("metrics") or job_result

    sync_pct = float(sync["metrics"]["total_return_pct"])
    async_pct = float(job_metrics["total_return_pct"])

    # 验收 1：同步/异步差 ≤ 1e-5（同一 payload、同一原始 bars）
    assert sync_pct == pytest.approx(async_pct, abs=1e-5)

    # 验收 2：两者都等于「独立复算的同一批 K 线」结果。
    # 参与根数由接口数据契约给出；接口指标保留 2 位小数，因此按 2dp 对账。
    n = int(sync["period"]["bars"])
    assert n in (indep.PERIOD_1Y_BARS, indep.PERIOD_1Y_BARS - 1)
    assert sync["data_contract"]["bar_count"] == n
    expected = indep.run_independent_backtest(window[:n], f"bars_{n}")
    expected_pct = round(expected.total_return_pct, 2)
    assert sync_pct == pytest.approx(expected_pct, abs=1e-9)
    assert async_pct == pytest.approx(expected_pct, abs=1e-9)
    assert abs(sync_pct - expected.total_return_pct) <= 0.005 + 1e-12

    # 根数必须与「运行时刻最后一根是否已收盘」一致（收盘后 255 / 盘中 254）
    now_end = datetime.now(timezone.utc)
    last_closed_end = indep.is_closed(indep._parse_day(window[-1]["date"]), now_end)
    expected_n = indep.PERIOD_1Y_BARS if (last_closed_start and last_closed_end) else n
    if last_closed_start != last_closed_end:  # 恰在收盘边界，接受两种
        expected_n = n
    else:
        assert n == (indep.PERIOD_1Y_BARS if last_closed_end else indep.PERIOD_1Y_BARS - 1)
    assert n == expected_n

    # 数据契约：末根与实际参与序列一致；净值/现金对账
    assert sync["data_as_of"] == str(window[n - 1]["date"])[:10]
    assert sync["equity_curve"][-1]["date"] == sync["data_as_of"]
    assert float(sync["equity_curve"][-1]["equity"]) == pytest.approx(expected.final_equity, abs=0.01)
    assert float(sync["equity_curve"][-1]["cash"]) == pytest.approx(expected.final_cash, abs=0.01)

    # 成交时点/价格/数量与独立复算逐笔一致（同步响应）
    sync_trades = [
        (t["action"], str(t["date"])[:10], float(t["price"]), float(t["shares"])) for t in sync["trades"]
    ]
    indep_trades = [(t.action, t.date, round(t.price, 4), float(t.shares)) for t in expected.trades]
    assert sync_trades == indep_trades

    # 异步结果带完整净值曲线/成交，也要逐笔对账
    assert job_result.get("trades") and job_result.get("equity_curve")
    async_trades = [
        (t["action"], str(t["date"])[:10], float(t["price"]), float(t["shares"])) for t in job_result["trades"]
    ]
    assert async_trades == indep_trades
    assert float(job_result["equity_curve"][-1]["equity"]) == pytest.approx(expected.final_equity, abs=0.01)

    # 重复调用稳定：同一入口连续两次完全一致
    sync_again = local_research_client.post("/api/backtest/run", json=W07_PAYLOAD)
    assert sync_again.status_code == 200
    assert float(sync_again.json()["metrics"]["total_return_pct"]) == sync_pct
    assert sync_again.json()["trades"] == sync["trades"]

    print(
        "\nS1C_EVIDENCE="
        + repr(
            {
                "now_utc": now_start.isoformat(),
                "last_bar": window[-1]["date"],
                "last_bar_closed": last_closed_start,
                "independent_pct_unrounded": expected.total_return_pct,
                "independent_pct_2dp": expected_pct,
                "independent_final_equity": expected.final_equity,
                "independent_final_cash": expected.final_cash,
                "independent_final_shares": expected.final_shares,
                "sync_pct": sync_pct,
                "async_pct": async_pct,
                "sync_minus_async": sync_pct - async_pct,
                "sync_bars": n,
                "sync_bar_count_contract": sync["data_contract"]["bar_count"],
                "sync_data_as_of": sync["data_as_of"],
                "sync_equity_last": sync["equity_curve"][-1]["equity"],
                "sync_cash_last": sync["equity_curve"][-1]["cash"],
                "sync_trade_legs": sync_trades,
                "async_result_keys": sorted(job_result.keys()),
                "async_has_trades": bool(job_result.get("trades")),
                "async_has_equity_curve": bool(job_result.get("equity_curve")),
            }
        )
    )


def test_s1c_unclosed_last_bar_is_rejected_and_changes_numbers():
    """反例：把「未收盘的最后一根」当收盘纳入 → 数值必变；新检查必须把它剔除。"""
    window = _fixed_window()
    assert window[-1]["date"] == "2026-12-10"

    # 独立复算：盘中口径下，含/不含最后一根差 1.94pp（纳入未收盘 bar 一定改变结果）
    include_unclosed = indep.run_independent_backtest(window, "wrong_include_unclosed")
    exclude_unclosed = indep.run_independent_backtest(window[:-1], "correct_exclude_unclosed")
    delta_pp = include_unclosed.total_return_pct - exclude_unclosed.total_return_pct
    assert abs(delta_pp) == pytest.approx(1.9435, abs=1e-4)

    # 新检查（唯一实现）：盘中固定时钟必须剔除 2026-12-10；收盘后固定时钟必须保留
    from backtest.closed_bars import select_closed_bars

    during = select_closed_bars(window, symbol="NVDA", interval="1d", now_utc=DURING_SESSION_UTC)
    after = select_closed_bars(window, symbol="NVDA", interval="1d", now_utc=AFTER_CLOSE_UTC)
    assert len(during) == 254 and during[-1]["date"] == "2026-12-09"
    assert len(after) == 255 and after[-1]["date"] == "2026-12-10"
    assert after[-1]["closed"] is True

    # 引擎在盘中固定时钟下必须按 254 根计算（= 排除值），而不是把未收盘 bar 算进去
    from backtest.engine import BacktestEngine

    common = dict(
        symbol="NVDA",
        strategy_id="ma_trend_cross",
        strategy_params={"fast_period": 10, "slow_period": 30},
        initial_capital=indep.INITIAL_CAPITAL,
        commission_per_trade=indep.COMMISSION_PER_TRADE,
        slippage_pct=indep.SLIPPAGE_PCT,
        stop_loss_pct=None,
        take_profit_pct=None,
    )
    guarded = BacktestEngine.run_backtest(
        bars=window, closed_bars_only=True, closed_bars_now_utc=DURING_SESSION_UTC, **common
    )
    assert guarded["success"] is True
    assert guarded["period"]["bars"] == 254
    assert float(guarded["metrics"]["total_return_pct"]) == pytest.approx(
        round(exclude_unclosed.total_return_pct, 2), abs=1e-9
    )
    assert float(guarded["metrics"]["total_return_pct"]) != pytest.approx(
        round(include_unclosed.total_return_pct, 2), abs=1e-9
    )

    # 故意绕过检查（closed_bars_only=False）→ 数值确实变成「含未收盘 bar」的值
    unguarded = BacktestEngine.run_backtest(bars=window, closed_bars_only=False, **common)
    assert unguarded["period"]["bars"] == 255
    assert float(unguarded["metrics"]["total_return_pct"]) == pytest.approx(
        round(include_unclosed.total_return_pct, 2), abs=1e-9
    )

    # 同一批 255 根在「收盘后」固定时钟下必须全部保留，且等于含末根独立值（时钟口径正确）
    after_engine = BacktestEngine.run_backtest(
        bars=window, closed_bars_only=True, closed_bars_now_utc=AFTER_CLOSE_UTC, **common
    )
    assert after_engine["period"]["bars"] == 255
    assert float(after_engine["metrics"]["total_return_pct"]) == pytest.approx(
        round(include_unclosed.total_return_pct, 2), abs=1e-9
    )
    assert after_engine["equity_curve"][-1]["date"] == "2026-12-10"

    # 第三道 fail-closed：显式 closed=False 的 bar 直接进质量闸门必须报 UNCLOSED_BAR
    from quant_core.quality import validate_bars

    spoofed = [{**b, "closed": True} for b in window[:-1]] + [{**window[-1], "closed": False}]
    report = validate_bars(spoofed, interval="1d", require_closed=True)
    assert report.errors, "未收盘 bar 必须被质量闸门拒绝"
    codes = {getattr(issue, "code", "") for issue in report.errors}
    assert "UNCLOSED_BAR" in codes


def test_s1c_independent_script_is_deterministic_across_runs():
    """独立程序重复运行结果稳定（固定时钟下重复 N 次逐字段一致）。"""
    report_a = indep.build_report(now_utc=AFTER_CLOSE_UTC, end_date=FIXED_END_DATE, repeat=3)
    report_b = indep.build_report(now_utc=AFTER_CLOSE_UTC, end_date=FIXED_END_DATE, repeat=3)
    assert report_a == report_b
    assert report_a["repeatability"]["identical"] is True
    assert report_a["repeatability"]["runs"] == 3
    assert report_a["repeatability"]["fingerprints"][0] == report_b["repeatability"]["fingerprints"][0]
    assert report_a["scenario_all_255"] == report_b["scenario_all_255"]
    assert report_a["scenario_exclude_last"] == report_b["scenario_exclude_last"]
    assert report_a["counterexample_unclosed_last_bar"]["check_must_reject_inclusion"] is True
    assert report_a["reconciliation"]["final_cash_equal"] is True
    assert report_a["reconciliation"]["final_shares_equal"] is True
    assert report_a["reconciliation"]["trade_list_equal"] is True
