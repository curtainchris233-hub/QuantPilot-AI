"""Vibe-Research Engine Adapter (Standalone Core + Optional Upstream Mount).

Integrates:
1. Deterministic valuation & technical indicator contracts (`calc/formulas.py`, `calc/indicators.py`)
2. Three-question Backtest Gate market rules & style sample thresholds (`backtest/gate.py`)
"""
from __future__ import annotations

import importlib.util
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger(__name__)

STANDALONE_MARKET_RULES: Dict[str, Dict[str, Any]] = {
    "a_share": {
        "key": "a_share",
        "label": "A股 (SSE/SZSE)",
        "engine": "ChinaAEngine",
        "can_short": False,
        "same_day_roundtrip": False,
        "price_limit": "主板 ±10% / 创业板科创板 ±20% / 北交所 ±30%",
        "lot_size": 100,
        "lot_desc": "100 股整手（不足一手只能卖不能买）",
        "fees_desc": "佣金万2.5(最低5元) + 过户费万0.1双边 + 印花税万5卖出单边",
        "default_commission": 0.00025,
        "stamp_tax_sell": 0.0005,
        "currency": "CNY",
        "default_benchmark": "000300.SS",
    },
    "hk_equity": {
        "key": "hk_equity",
        "label": "港股 (HKEX)",
        "engine": "GlobalEquityEngine",
        "can_short": True,
        "same_day_roundtrip": True,
        "price_limit": None,
        "lot_size": 100,
        "lot_desc": "按 100 股整手简化",
        "fees_desc": "印花税 0.1% 双边 + 交易征费等",
        "default_commission": 0.0013,
        "stamp_tax_sell": 0.0,
        "currency": "HKD",
        "default_benchmark": "2800.HK",
    },
    "us_equity": {
        "key": "us_equity",
        "label": "美股 (NYSE/NASDAQ)",
        "engine": "GlobalEquityEngine",
        "can_short": True,
        "same_day_roundtrip": True,
        "price_limit": None,
        "lot_size": 1,
        "lot_desc": "支持碎股/单股交易",
        "fees_desc": "零售零佣金（默认计入点差/滑点）",
        "default_commission": 0.0002,
        "stamp_tax_sell": 0.0,
        "currency": "USD",
        "default_benchmark": "SPY",
    },
}

STANDALONE_STYLES: Dict[str, Dict[str, Any]] = {
    "long": {
        "key": "long",
        "label": "长线 (Long-Term)",
        "holding": "持仓以月 / 季度计",
        "interval": "1D",
        "min_bars": 480,
        "why_min": "持仓周期以月计时，至少两年（480 根日线）才够形成十余个完整进出样本；样本过少则胜率与夏普仅为偶然噪声。",
    },
    "swing": {
        "key": "swing",
        "label": "短线 / 波段 (Swing)",
        "holding": "持仓以天 / 周计",
        "interval": "1D",
        "min_bars": 120,
        "why_min": "波段交易至少需要半年以上（≥120 根日线）才能覆盖不同波动环境并形成有统计意义的交易笔数。",
    },
    "intraday": {
        "key": "intraday",
        "label": "做 T / 日内回转 (Intraday)",
        "holding": "当日进出",
        "interval": "1m",
        "min_bars": 390,
        "why_min": "日内回转必须使用分钟级 K 线，禁止使用日线数据伪造日内做 T 回测。",
    },
}


class VibeResearchAdapter:
    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path = root_path if root_path is not None else settings.resolved_vibe_research
        self.mounted = False
        self.version = "standalone-core"
        self._calc_indicators_fn = None
        self._probe()

    def _probe(self) -> None:
        if not self.root_path or not self.root_path.exists():
            return
        cfg_file = self.root_path / "vibe-research.config.json"
        if cfg_file.exists():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                self.version = str(cfg.get("version") or "2.2.x")
            except Exception:
                self.version = "2.2.x"

        formulas_py = self.root_path / "calc" / "formulas.py"
        indicators_py = self.root_path / "calc" / "indicators.py"
        if formulas_py.exists() and indicators_py.exists():
            try:
                root_str = str(self.root_path)
                added = False
                if root_str not in sys.path:
                    sys.path.insert(0, root_str)
                    added = True
                try:
                    spec = importlib.util.spec_from_file_location("_vr_calc_indicators", indicators_py)
                    if spec and spec.loader:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        self._calc_indicators_fn = getattr(mod, "technical_indicators", None)
                        self.mounted = self._calc_indicators_fn is not None
                finally:
                    if added and root_str in sys.path:
                        sys.path.remove(root_str)
            except Exception as exc:
                logger.warning("Vibe-Research optional mount degraded to standalone (%s)", exc)
                self.mounted = False

    def compute_vr_indicators(self, klines: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if self.mounted and self._calc_indicators_fn is not None:
            try:
                res = self._calc_indicators_fn(klines)
                if isinstance(res, dict) and res.get("status") == "ok":
                    return res
            except Exception as exc:
                logger.debug("Vibe-Research indicator call fallback: %s", exc)
        return None

    def get_market_rules(self, market_key: str) -> Dict[str, Any]:
        return dict(STANDALONE_MARKET_RULES.get(market_key, STANDALONE_MARKET_RULES["us_equity"]))

    def get_style_rules(self, style_key: str) -> Dict[str, Any]:
        return dict(STANDALONE_STYLES.get(style_key, STANDALONE_STYLES["swing"]))

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "vibe_research",
            "mounted": self.mounted,
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "path": str(self.root_path) if self.root_path else None,
            "capabilities": [
                "deterministic_calc_formulas",
                "technical_indicators_verification",
                "three_question_backtest_gate",
                "market_microstructure_rules",
            ],
        }


vibe_research_adapter = VibeResearchAdapter()
