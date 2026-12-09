#!/usr/bin/env python3
"""W1 证据脚本：跨市场行情数据矩阵验收。

对代表标的逐个周期抓真实 K 线，按 `data_gateway.bar_contract` 的统一契约检查：
OHLC 关系、正价格、成交量、重复主键、时序、周期真实性、闭合标记、覆盖缺口。

用法：
    python3 scripts/verify_market_data_matrix.py [SYMBOL ...]
    python3 scripts/verify_market_data_matrix.py --json docs/audit/evidence/w1_data_matrix.json

退出码：0 = 全部通过（允许告警）；1 = 存在契约错误或取数失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from data_gateway.bar_contract import audit_bars, summarize_matrix  # noqa: E402
from data_gateway.gateway import gateway  # noqa: E402

DEFAULT_SYMBOLS = ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT", "LINK-USDT")
INTERVALS = ("1h", "4h", "1d")
PERIOD_FOR = {"1h": "1mo", "4h": "6mo", "1d": "1y"}


def fetch(symbol: str, interval: str) -> tuple[list[dict], str | None]:
    try:
        # 用页面实际走的取数路径（get_historical_bars），否则矩阵与用户看到的不是同一份数据
        bars = gateway.get_historical_bars(symbol, period=PERIOD_FOR[interval], interval=interval)
        return list(bars or []), None
    except Exception as exc:  # 取数失败要如实记录，不能当成空数据
        return [], f"{type(exc).__name__}: {exc}"[:200]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="跨市场行情数据矩阵验收（W1）")
    parser.add_argument("symbols", nargs="*", default=None)
    parser.add_argument("--json", dest="json_path", default=None)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    symbols = list(args.symbols or DEFAULT_SYMBOLS)
    rows = []
    print(f"{'标的':<12}{'周期':<6}{'根数':>6}{'首个':<20}{'最后':<20}{'结论'}")
    print("-" * 92)
    for symbol in symbols:
        for interval in INTERVALS:
            bars, error = fetch(symbol, interval)
            if error:
                # 明确返回「不可用」是符合口径的结果（不能以日线/少量 K 线冒充），
                # 与「数据坏了」要分开记录。
                # 4h 明确拒绝（午休无法对齐 / 契约不满足 / 无真实小时数据）是符合口径的结果；
                # 只有「本该有数据却坏了」才算 FAIL。
                unavailable = interval in ("4h", "1h") and (
                    any(code in error for code in ("INSUFFICIENT_4H_HISTORY", "UNSUPPORTED_4H_AGGREGATION", "INVALID_4H_SERIES"))
                    or "empty node" in error.lower()
                )
                result = {
                    "ok": unavailable,
                    "unavailable": unavailable,
                    "issues": [
                        {
                            "code": "INTERVAL_UNAVAILABLE" if unavailable else "FETCH_FAILED",
                            "severity": "warn" if unavailable else "error",
                            "detail": error,
                        }
                    ],
                    "stats": {"symbol": symbol, "interval": interval, "bars": 0},
                }
            else:
                result = audit_bars(bars, interval=interval, symbol=symbol)
            stats = result["stats"]
            verdict = "UNAVAILABLE" if result.get("unavailable") else ("PASS" if result["ok"] else "FAIL")
            if result["ok"] and any(i["severity"] == "warn" for i in result["issues"]):
                verdict = "PASS*"
            print(
                f"{symbol:<12}{interval:<6}{stats.get('bars', 0):>6}"
                f"{str(stats.get('first') or '-')[:19]:<20}{str(stats.get('last') or '-')[:19]:<20}{verdict}"
            )
            for issue in result["issues"]:
                mark = "!" if issue["severity"] == "error" else "-"
                print(f"   {mark} [{issue['code']}] {issue['detail']}")
            rows.append({"symbol": symbol, "interval": interval, **result})

    summary = summarize_matrix(rows)
    print("-" * 92)
    print(
        f"结论：{'PASS' if summary['failed'] == 0 else 'FAIL'} "
        f"（{summary['passed']}/{summary['series']} 条序列通过；"
        f"错误 {len(summary['errors'])} 项，告警 {len(summary['warnings'])} 项）"
    )
    print("PASS* = 通过但有告警（缺口/闭合标记缺失等需按契约披露）。")

    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "generated_by": "scripts/verify_market_data_matrix.py",
                    "symbols": symbols,
                    "intervals": list(INTERVALS),
                    "summary": summary,
                    "series": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"证据已写入：{out}")

    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
