"""S1-A/S1-B 复算：同一批 255 根 NVDA 日线，只改 closed 标记。

只读脚本：不写数据库、不改仓库文件、不调用网络。
输入 K 线由 e2e harness 的生成器按同一参数（NVDA profile: seed=200, breakout_tail=True）产出，
与 `tests/e2e_v45/test_v45_tier4_workloads.py::test_t4_w07...` 实际使用的序列一致。

运行（仓库根目录）：
    backend/.venv/bin/python docs/audit/evidence/v2-s1/w07_engine_parity_repro.py

预期输出（S1-B 修复后，三组必须一致）：
    A（无 closed 标记，同步 /api/backtest/run 形态）: 评估 255 根 → 24.45%
    B（gateway 打过 closed=True 标记，异步 /api/jobs backtest 形态）: 评估 255 根 → 24.45%
    C（closed_bars_only=False 对照）: 评估 255 根 → 24.45%
    delta_equity = 0.0、delta_pct_points = 0.0

历史对照（S1-A 复现的旧实现）：A 曾为 254 根 → 22.50%（引擎 `bars[:-1]` 误删已收盘的
2026-12-10），B 为 255 根 → 24.45%。修复后 A 不再丢最后一根，故本脚本的三组应全部为 24.45。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

from e2e_v45.conftest import generate_ohlcv_bars  # noqa: E402

from backtest.engine import BacktestEngine  # noqa: E402

# NVDA profile as registered by tests/e2e_v45/conftest.py (SCREENER_UNIVERSE_SYMBOLS[0]).
BARS_320 = generate_ohlcv_bars(
    count=320,
    start_price=110.0,
    daily_return=0.0016,
    volatility=0.011,
    breakout_tail=True,
    seed=200,
    end_date=date(2026, 12, 10),
)
# period="1y" slice returned by the gateway in the W07 run (255 bars, 2025-12-19 .. 2026-12-10).
BARS_1Y = BARS_320[-255:]

COMMON = dict(
    symbol="NVDA",
    strategy_id="ma_trend_cross",
    strategy_params={"fast_period": 10, "slow_period": 30},
    initial_capital=100000.0,
    commission_per_trade=1.0,
    slippage_pct=0.0005,
    stop_loss_pct=None,
    take_profit_pct=None,
    max_bar_volume_pct=0.05,
)


def _run(label: str, bars, closed_bars_only: bool):
    res = BacktestEngine.run_backtest(bars=bars, closed_bars_only=closed_bars_only, **COMMON)
    metrics = res.get("metrics") or {}
    period = res.get("period") or {}
    row = {
        "label": label,
        "input_bars": len(bars),
        "evaluated_bars": period.get("bars"),
        "total_return_pct": metrics.get("total_return_pct"),
        "sharpe": metrics.get("sharpe_ratio"),
        "trade_count": metrics.get("trade_count"),
        "closed_bars_only": closed_bars_only,
    }
    print(json.dumps(row, ensure_ascii=False))
    return res


def main() -> None:
    print("1y slice:", len(BARS_1Y), BARS_1Y[0]["date"], "->", BARS_1Y[-1]["date"])
    print("raw bars carry closed/is_closed:", any("closed" in b or "is_closed" in b for b in BARS_1Y))

    flagged = [{**b, "closed": True, "is_closed": True} for b in BARS_1Y]

    res_a = _run("A 同步路径形态：原始 provider 日线，无 closed 标记", BARS_1Y, True)
    res_b = _run("B 异步任务形态：gateway 按交易所日历打过 closed 标记", flagged, True)
    _run("C 对照：同一批 255 根，完全不过滤", BARS_1Y, False)

    eq_a, eq_b = res_a["equity_curve"][-1], res_b["equity_curve"][-1]
    print(
        json.dumps(
            {
                "A_last_equity_point": eq_a,
                "B_last_equity_point": eq_b,
                "delta_equity": round(eq_b["equity"] - eq_a["equity"], 4),
                "delta_pct_points": round(
                    res_b["metrics"]["total_return_pct"] - res_a["metrics"]["total_return_pct"], 4
                ),
                "boundary_2026_12_09": BARS_320[-2],
                "boundary_2026_12_10": BARS_320[-1],
                "boundary_bar_return_pct": round((BARS_320[-1]["close"] / BARS_320[-2]["close"] - 1) * 100, 4),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
