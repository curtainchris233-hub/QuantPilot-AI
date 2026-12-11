"""S1-C2 只读变异插件：证明防复发守卫对「错误实现」真的会失败。

不修改任何业务文件；只在 pytest 进程内 monkeypatch：

- ``S1C2_MUTATION=noop``：把唯一选择器 ``select_closed_bars`` 变成 no-op
  （模拟某个入口忘了过滤 / 又写成「全保留」）。
- ``S1C2_MUTATION=old_fallback``：把引擎 ``_select_closed_bars`` 还原成 ded3fe1 的旧兜底
  ``bars[:-1]``（逐行等价），模拟 S1-B 之前的引擎缺陷。
- ``S1C2_MUTATION=old_full``：在 ``old_fallback`` 基础上，再让同步 API 层不再预过滤
  （``api.backtest.select_closed_bars`` 置为 no-op），完整还原「同步 22.50 / 异步 24.45」
  的旧链路，用于验证 W07 parity 断言能否抓到回归。

用法（仓库根目录）：

    cd backend
    S1C2_MUTATION=noop PYTHONPATH=../scripts .venv/bin/python -m pytest \
        tests/test_s1_closed_bar_parity.py tests/test_s1c2_reverification.py \
        -p s1c2_mutation_plugin -q
    S1C2_MUTATION=old_fallback PYTHONPATH=../scripts .venv/bin/python -m pytest \
        tests/test_s1_closed_bar_parity.py tests/test_s1c2_reverification.py \
        -p s1c2_mutation_plugin -q
    S1C2_MUTATION=old_full PYTHONPATH=../scripts .venv/bin/python -m pytest \
        tests/e2e_v45/test_v45_tier4_workloads.py::test_t4_w07_async_local_compute_queue_cancel_crash_recovery_and_hotspot_parity_journey \
        -p s1c2_mutation_plugin -q
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

MUTATION = os.environ.get("S1C2_MUTATION", "").strip().lower()


def _identity(bars, *, symbol=None, market=None, interval="1d", now_utc=None):  # noqa: ANN001
    return [dict(b) for b in (bars or ()) if isinstance(b, dict)]


def _old_select(bars, closed_bars_only, *, symbol=None, interval="1d", now_utc=None):  # noqa: ANN001
    """与 ded3fe1 的 `_select_closed_bars` 逐行等价（无标记才丢最后一根）。"""
    if not closed_bars_only or len(bars) <= 1:
        return list(bars)
    if any(("closed" in b or "is_closed" in b) for b in bars):
        return [
            b
            for b in bars
            if bool(
                b.get("closed")
                if ("closed" in b and b["closed"] is not None)
                else b.get("is_closed", True)
            )
        ]
    return list(bars[:-1])


def pytest_configure(config) -> None:  # noqa: ANN001 - pytest hook signature
    if not MUTATION:
        return
    if MUTATION in ("noop", "old_fallback", "old_full"):
        import backtest.closed_bars as closed_bars
        import backtest.engine as engine

        if MUTATION == "noop":
            closed_bars.select_closed_bars = _identity  # type: ignore[assignment]
        else:
            engine._select_closed_bars = _old_select  # type: ignore[assignment]
        if MUTATION == "old_full":
            import api.backtest as api_backtest

            api_backtest.select_closed_bars = _identity  # type: ignore[assignment]
    else:
        raise SystemExit(f"未知 S1C2_MUTATION={MUTATION!r}（支持 noop / old_fallback / old_full）")
