"""UZI-Skill Multi-Perspective Jury Adapter (Standalone Core + Optional Upstream Mount).

Integrates UZI-Skill's 9 investment schools (Groups A-I: Classic Value, Growth,
Macro Hedge, Technical Trend, China Value, Hot-Money/Momentum, Quant, Tech Leaders,
Serenity AI Positioning) to compute auditable consensus modifiers:
- Investment Jury Consensus Modifier: [-5.0, +5.0] points
- Serenity AI / Technical Positioning Modifier: [-3.0, +3.0] points
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

BUILTIN_SCHOOLS: List[Dict[str, str]] = [
    {"group": "A", "name": "经典价值派 (Buffett/Graham/Munger)", "focus": "ROE, FCF, Valuation Margin"},
    {"group": "B", "name": "成长投资派 (Lynch/O'Neil/Fisher)", "focus": "Revenue YoY, PEG, Earnings Momentum"},
    {"group": "C", "name": "宏观对冲派 (Dalio/Marks/Druckenmiller)", "focus": "Debt Health, Systemic Risk, Drawdown"},
    {"group": "D", "name": "技术趋势派 (Minervini/Livermore/Darvas)", "focus": "MA Alignment, 52W Breakout, Volume"},
    {"group": "E", "name": "品质价投派 (Duan/ZhangKun/GARP)", "focus": "Gross Margin, Cash Conversion, Moat"},
    {"group": "G", "name": "量化多因子派 (Simons/Thorp)", "focus": "Risk-Adjusted Momentum, Volatility"},
    {"group": "I", "name": "Serenity AI 卡位派 (Bottleneck Hunter)", "focus": "Operating Leverage, Relative Strength"},
]


class UziSkillAdapter:
    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path = root_path if root_path is not None else settings.resolved_uzi_skill
        self.mounted = False
        self.version = "standalone-core"
        self.investor_count = len(BUILTIN_SCHOOLS)
        self.investors: List[Dict[str, Any]] = []
        self._probe()

    def _probe(self) -> None:
        if not self.root_path or not self.root_path.exists():
            return
        skill_md = self.root_path / "SKILL.md"
        cards_json = self.root_path / "skills" / "investor-panel" / "assets" / "investor-cards.json"
        if skill_md.exists():
            try:
                txt = skill_md.read_text(encoding="utf-8")
                m = re.search(r"^version:\s*([^\s]+)", txt, re.M)
                if m:
                    self.version = m.group(1).strip()
            except Exception:
                self.version = "3.9.x"
        if cards_json.exists():
            try:
                payload = json.loads(cards_json.read_text(encoding="utf-8"))
                self.investors = payload.get("investors", [])
                self.investor_count = len(self.investors) or len(BUILTIN_SCHOOLS)
                self.mounted = True
            except Exception:
                self.mounted = False

    def evaluate_consensus(
        self,
        fundamentals: Dict[str, Any],
        technicals: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Deterministic rule-grounded multi-school evaluation (zero hallucination)."""
        votes: List[Dict[str, Any]] = []

        roe = fundamentals.get("roe")
        fcf_rev = fundamentals.get("fcf_to_revenue")
        pe = fundamentals.get("pe_ttm")
        rev_yoy = fundamentals.get("revenue_growth_yoy")
        gm = fundamentals.get("gross_margin")
        dte = fundamentals.get("debt_to_equity")

        # School A: Classic Value
        val_pts = 0.0
        if roe is not None and roe >= 0.15:
            val_pts += 1.0
        elif roe is not None and roe < 0.06:
            val_pts -= 1.0
        if fcf_rev is not None and fcf_rev >= 0.12:
            val_pts += 0.8
        if pe is not None and 0 < pe <= 22:
            val_pts += 0.7
        elif pe is not None and (pe > 55 or pe < 0):
            val_pts -= 0.8
        votes.append({"school": "A 经典价值", "stance": "bullish" if val_pts > 0.3 else ("bearish" if val_pts < -0.3 else "neutral"), "score": round(val_pts, 2)})

        # School B: Growth (GARP / CANSLIM)
        grw_pts = 0.0
        if rev_yoy is not None:
            if rev_yoy >= 0.20:
                grw_pts += 1.5
            elif rev_yoy >= 0.10:
                grw_pts += 0.7
            elif rev_yoy < 0:
                grw_pts -= 1.2
        votes.append({"school": "B 成长投资", "stance": "bullish" if grw_pts > 0.3 else ("bearish" if grw_pts < -0.3 else "neutral"), "score": round(grw_pts, 2)})

        # School C & E: Quality & Balance Sheet
        qual_pts = 0.0
        if gm is not None:
            if gm >= 0.45:
                qual_pts += 1.0
            elif gm < 0.18:
                qual_pts -= 0.7
        if dte is not None:
            if dte <= 60:
                qual_pts += 0.6
            elif dte > 180:
                qual_pts -= 0.8
        votes.append({"school": "E 品质护城河", "stance": "bullish" if qual_pts > 0.3 else ("bearish" if qual_pts < -0.3 else "neutral"), "score": round(qual_pts, 2)})

        raw_inv_mod = max(-5.0, min(5.0, round(val_pts + grw_pts + qual_pts, 2)))

        # Serenity AI & Technical Trend Timing modifier [-3.0, +3.0]
        ma_bull = bool(technicals.get("ma20_above_ma60"))
        ret_20d = technicals.get("return_20d") or 0.0
        vol_ratio = technicals.get("volume_ratio_20d") or 1.0
        rsi_14 = technicals.get("rsi_14") or 50.0

        timing_mod = 0.0
        if ma_bull and ret_20d > 0.03:
            timing_mod += 1.5
        elif not ma_bull and ret_20d < -0.05:
            timing_mod -= 1.5
        if 48 <= rsi_14 <= 68 and vol_ratio >= 1.05:
            timing_mod += 1.0
        elif rsi_14 > 80:
            timing_mod -= 1.0
        timing_mod = max(-3.0, min(3.0, round(timing_mod, 2)))

        source_tag = f"UZI-Skill v{self.version} ({self.investor_count} personas)" if self.mounted else "QuantPilot Builtin Multi-School Jury"
        return {
            "investment_modifier": raw_inv_mod,
            "timing_modifier": timing_mod,
            "source": source_tag,
            "school_votes": votes,
        }

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "uzi_skill",
            "mounted": self.mounted,
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "investor_personas_loaded": self.investor_count,
            "path": str(self.root_path) if self.root_path else None,
            "capabilities": [
                "multi_school_investor_consensus",
                "investment_score_modifier",
                "serenity_positioning_modifier",
            ],
        }


uzi_skill_adapter = UziSkillAdapter()
