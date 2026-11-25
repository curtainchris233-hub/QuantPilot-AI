"""UZI-Skill Multi-Perspective Jury Adapter (Standalone Core + Optional Upstream Mount).

Computes auditable, deterministic multi-school consensus modifiers with strict
data honesty (SC-7):
- Investment Jury Consensus Modifier: bounded in [-5.0, +5.0]
- Technical Trend / Positioning Modifier: bounded in [-3.0, +3.0]
- Schools whose required inputs are all missing are explicitly marked
  `status: "unavailable"`, `stance: "unavailable"`, `score: 0.0`.
- `source` truthfully describes the 3-school deterministic engine instead of
  claiming 66 personas executed.
"""

from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import settings

_PROBE_LOCK = threading.RLock()

BUILTIN_SCHOOLS: List[Dict[str, str]] = [
    {"group": "A", "name": "A 经典价值", "focus": "ROE, FCF/Revenue, PE"},
    {"group": "B", "name": "B 成长投资", "focus": "Revenue YoY, Earnings YoY, PEG"},
    {"group": "E", "name": "E 品质护城河", "focus": "Gross Margin, Operating Margin, D/E, Liquidity"},
]


def _finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


class UziSkillAdapter:
    """Deterministic multi-school jury consensus adapter."""

    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path: Path = (
            Path(root_path) if root_path is not None else Path(settings.ADAPTERS_UZI_PATH)
        )
        self.mounted: bool = False
        self.version: str = "standalone-core"
        self.investor_count: int = len(BUILTIN_SCHOOLS)
        self.investors: List[Dict[str, Any]] = []
        self.features: List[str] = []
        self._probe()

    def _probe(self) -> None:
        with _PROBE_LOCK:
            self.mounted = False
            self.version = "standalone-core"
            self.investor_count = len(BUILTIN_SCHOOLS)
            self.investors = []
            self.features = []

            if not self.root_path or not self.root_path.exists():
                return

            skill_md = self.root_path / "SKILL.md"
            if not skill_md.exists():
                return

            if (self.root_path / "agents").exists():
                self.features.append("upstream_evaluator_panel")
            if (self.root_path / "commands").exists():
                self.features.append("institutional_methods")
            if (self.root_path / "rotate.py").exists():
                self.features.append("industry_capital_rotation")

            try:
                txt = skill_md.read_text(encoding="utf-8")
                m = re.search(r"^version:\s*([^\s]+)", txt, re.M)
                if m:
                    self.version = m.group(1).strip()
            except Exception:
                self.version = "3.9.x"

            cards_json = (
                self.root_path / "skills" / "investor-panel" / "assets" / "investor-cards.json"
            )
            if cards_json.exists():
                try:
                    payload = json.loads(cards_json.read_text(encoding="utf-8"))
                    investors = payload.get("investors", [])
                    if isinstance(investors, list) and investors:
                        self.investors = investors
                        self.investor_count = len(investors)
                except Exception:
                    pass

            self.mounted = True

    @staticmethod
    def _stance_from_score(score: float) -> str:
        if score > 0.3:
            return "bullish"
        if score < -0.3:
            return "bearish"
        return "neutral"

    def evaluate_consensus(
        self,
        fundamentals: Optional[Dict[str, Any]] = None,
        technicals: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Deterministic rule-grounded multi-school evaluation (zero hallucination)."""
        fund = fundamentals if isinstance(fundamentals, dict) else {}
        tech = technicals if isinstance(technicals, dict) else {}

        votes: List[Dict[str, Any]] = []

        roe = _finite_float(fund.get("roe"))
        fcf_rev = _finite_float(fund.get("fcf_to_revenue"))
        pe = _finite_float(fund.get("pe_ttm"))
        rev_yoy = _finite_float(fund.get("revenue_growth_yoy"))
        earn_yoy = _finite_float(fund.get("earnings_growth_yoy"))
        peg = _finite_float(fund.get("peg_ratio"))
        gm = _finite_float(fund.get("gross_margin"))
        om = _finite_float(fund.get("operating_margin"))
        dte = _finite_float(fund.get("debt_to_equity"))
        cr = _finite_float(fund.get("current_ratio"))

        # School A: Classic Value (ROE, FCF/Rev, PE)
        if roe is None and fcf_rev is None and pe is None:
            val_pts = 0.0
            votes.append(
                {
                    "group": "A",
                    "school": "A 经典价值",
                    "status": "unavailable",
                    "stance": "unavailable",
                    "score": 0.0,
                    "missing_inputs": ["roe", "fcf_to_revenue", "pe_ttm"],
                }
            )
        else:
            val_pts = 0.0
            missing_a: List[str] = []
            if roe is not None:
                if roe >= 0.15:
                    val_pts += 1.0
                elif roe < 0.06:
                    val_pts -= 1.0
            else:
                missing_a.append("roe")

            if fcf_rev is not None:
                if fcf_rev >= 0.12:
                    val_pts += 0.8
                elif fcf_rev < 0.0:
                    val_pts -= 0.7
            else:
                missing_a.append("fcf_to_revenue")

            if pe is not None:
                if 0.0 < pe <= 22.0:
                    val_pts += 0.7
                elif pe > 55.0 or pe < 0.0:
                    val_pts -= 0.8
            else:
                missing_a.append("pe_ttm")

            votes.append(
                {
                    "group": "A",
                    "school": "A 经典价值",
                    "status": "partial" if missing_a else "measured",
                    "stance": self._stance_from_score(val_pts),
                    "score": round(val_pts, 2),
                    "missing_inputs": missing_a,
                }
            )

        # School B: Growth (Revenue YoY, Earnings YoY, PEG)
        if rev_yoy is None and earn_yoy is None and peg is None:
            grw_pts = 0.0
            votes.append(
                {
                    "group": "B",
                    "school": "B 成长投资",
                    "status": "unavailable",
                    "stance": "unavailable",
                    "score": 0.0,
                    "missing_inputs": ["revenue_growth_yoy", "earnings_growth_yoy", "peg_ratio"],
                }
            )
        else:
            grw_pts = 0.0
            missing_b: List[str] = []
            if rev_yoy is not None:
                if rev_yoy >= 0.20:
                    grw_pts += 1.2
                elif rev_yoy >= 0.10:
                    grw_pts += 0.6
                elif rev_yoy < 0.0:
                    grw_pts -= 1.0
            else:
                missing_b.append("revenue_growth_yoy")

            if earn_yoy is not None:
                if earn_yoy >= 0.25:
                    grw_pts += 0.7
                elif earn_yoy < -0.05:
                    grw_pts -= 0.7
            else:
                missing_b.append("earnings_growth_yoy")

            if peg is not None:
                if 0.0 < peg <= 1.2:
                    grw_pts += 0.5
                elif peg > 3.0 or peg < 0.0:
                    grw_pts -= 0.5
            else:
                missing_b.append("peg_ratio")

            votes.append(
                {
                    "group": "B",
                    "school": "B 成长投资",
                    "status": "partial" if missing_b else "measured",
                    "stance": self._stance_from_score(grw_pts),
                    "score": round(grw_pts, 2),
                    "missing_inputs": missing_b,
                }
            )

        # School E: Quality & Balance Sheet (Gross Margin, Operating Margin, D/E, Current Ratio)
        if gm is None and om is None and dte is None and cr is None:
            qual_pts = 0.0
            votes.append(
                {
                    "group": "E",
                    "school": "E 品质护城河",
                    "status": "unavailable",
                    "stance": "unavailable",
                    "score": 0.0,
                    "missing_inputs": ["gross_margin", "operating_margin", "debt_to_equity", "current_ratio"],
                }
            )
        else:
            qual_pts = 0.0
            missing_e: List[str] = []
            if gm is not None:
                if gm >= 0.45:
                    qual_pts += 0.9
                elif gm < 0.18:
                    qual_pts -= 0.7
            else:
                missing_e.append("gross_margin")

            if om is not None:
                if om >= 0.20:
                    qual_pts += 0.5
                elif om < 0.0:
                    qual_pts -= 0.6
            else:
                missing_e.append("operating_margin")

            if dte is not None:
                if dte <= 60.0:
                    qual_pts += 0.5
                elif dte > 180.0:
                    qual_pts -= 0.7
            else:
                missing_e.append("debt_to_equity")

            if cr is not None:
                if cr >= 1.5:
                    qual_pts += 0.3
                elif cr < 0.8:
                    qual_pts -= 0.4
            else:
                missing_e.append("current_ratio")

            votes.append(
                {
                    "group": "E",
                    "school": "E 品质护城河",
                    "status": "partial" if missing_e else "measured",
                    "stance": self._stance_from_score(qual_pts),
                    "score": round(qual_pts, 2),
                    "missing_inputs": missing_e,
                }
            )

        inv_mod = max(-5.0, min(5.0, round(val_pts + grw_pts + qual_pts, 2)))

        # Technical Trend / Positioning modifier [-3.0, +3.0] — explicit is-not-None checks (SC-1)
        ma_bull_raw = tech.get("ma20_above_ma60")
        ma_bull: Optional[bool] = ma_bull_raw if isinstance(ma_bull_raw, bool) else None
        ret_20d = _finite_float(tech.get("return_20d"))
        vol_ratio = _finite_float(tech.get("volume_ratio_20d"))
        rsi_14 = _finite_float(tech.get("rsi_14"))
        macd_bull_raw = tech.get("macd_bullish")
        macd_bull: Optional[bool] = macd_bull_raw if isinstance(macd_bull_raw, bool) else None

        timing_mod = 0.0
        has_any_tech = any(
            x is not None for x in (ma_bull, ret_20d, vol_ratio, rsi_14, macd_bull)
        )
        if has_any_tech:
            if ma_bull is True and ret_20d is not None and ret_20d > 0.03:
                timing_mod += 1.5
            elif ma_bull is False and ret_20d is not None and ret_20d < -0.05:
                timing_mod -= 1.5

            if rsi_14 is not None and vol_ratio is not None and 48.0 <= rsi_14 <= 68.0 and vol_ratio >= 1.05:
                timing_mod += 1.0
            elif rsi_14 is not None and rsi_14 > 80.0:
                timing_mod -= 1.0

            if macd_bull is True:
                timing_mod += 0.5
            elif macd_bull is False and ret_20d is not None and ret_20d < 0.0:
                timing_mod -= 0.5

        timing_mod = max(-3.0, min(3.0, round(timing_mod, 2)))

        # Honest provenance label (SC-7): never claim 66 personas executed when 3 rules ran
        if self.mounted:
            source_tag = (
                f"UZI-Skill v{self.version} (deterministic 3-school rules; "
                f"{self.investor_count} upstream personas detected)"
            )
        else:
            source_tag = "QuantPilot Builtin Multi-School Jury (deterministic 3-school rules)"

        return {
            "investment_modifier": inv_mod,
            "timing_modifier": timing_mod,
            "source": source_tag,
            "school_votes": votes,
            "timing_status": "measured" if has_any_tech else "unavailable",
        }

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "uzi_skill",
            "available": self.mounted,
            "mounted": self.mounted,
            "status": "MOUNTED" if self.mounted else "STANDALONE_FALLBACK",
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "investor_personas_loaded": self.investor_count,
            "path": str(self.root_path),
            "features": list(self.features),
            "capabilities": [
                "multi_school_investor_consensus",
                "investment_score_modifier",
                "technical_positioning_modifier",
            ],
        }


uzi_skill_adapter = UziSkillAdapter()
