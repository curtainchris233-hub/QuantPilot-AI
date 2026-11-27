"""DailyBriefGenerator facade backed by the v3.9 multi-market daily report engine.

Preserves backward compatibility with legacy callers (``/api/signals/daily-brief``,
``worker.py``, existing E2E suites) while producing the full 10-section structured
multi-market report, HTML email, and Asia/Shanghai report date.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from decision.daily_report import generate_daily_report


class DailyBriefGenerator:
    """Generates the multi-market Daily Research Report (default 08:00 Asia/Shanghai)."""

    @classmethod
    def generate(
        cls,
        universe: Optional[List[str]] = None,
        markets: Optional[Sequence[str]] = None,
        now_utc: Optional[datetime] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        return generate_daily_report(
            universe=universe,
            markets=markets,
            now_utc=now_utc,
            persist=persist,
        )
