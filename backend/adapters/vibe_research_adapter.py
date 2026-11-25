"""Vibe-Research Engine Adapter (Standalone Core + Optional Upstream Mount).

Integrates:
1. Deterministic valuation digestion & PEG formulas with strict zero-sentinel discipline
2. Market microstructure rules (US / HK / A-Share) and backtest style thresholds
3. Optional lock-safe mount of upstream `Vibe-Research/calc/indicators.py`
"""

from __future__ import annotations

import importlib.util
import json
import logging
import math
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import settings

logger = logging.getLogger(__name__)

_PROBE_LOCK = threading.RLock()

STANDALONE_MARKET_RULES: Dict[str, Dict[str, Any]] = {
    "a_share": {
        "key": "a_share",
        "label": "A股 (SSE/SZSE/BSE)",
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
        "default_benchmark": "000300.SH",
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
        "interval": "1d",
        "min_bars": 480,
        "why_min": "持仓周期以月计时，至少两年（480 根日线）才够形成十余个完整进出样本；样本过少则胜率与夏普仅为偶然噪声。",
    },
    "swing": {
        "key": "swing",
        "label": "短线 / 波段 (Swing)",
        "holding": "持仓以天 / 周计",
        "interval": "1d",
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


def _finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


class VibeResearchAdapter:
    """Bridge to Vibe-Research deterministic calculation and market-rule layer."""

    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path: Path = (
            Path(root_path) if root_path is not None else Path(settings.ADAPTERS_VR_PATH)
        )
        self.mounted: bool = False
        self.version: str = "standalone-core"
        self.features: List[str] = []
        self._calc_indicators_fn = None
        self._probe()

    def _probe(self) -> None:
        with _PROBE_LOCK:
            self.mounted = False
            self.version = "standalone-core"
            self.features = []
            self._calc_indicators_fn = None

            if not self.root_path or not self.root_path.exists():
                return

            if (self.root_path / "calc").exists():
                self.features.append("deterministic_calc_library")
            if (self.root_path / "backtest").exists():
                self.features.append("strict_gate_backtesting")
            if (self.root_path / "datasources").exists():
                self.features.append("upstream_data_endpoints")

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
                        spec = importlib.util.spec_from_file_location(
                            "_vr_calc_indicators", indicators_py
                        )
                        if spec and spec.loader:
                            mod = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(mod)
                            fn = getattr(mod, "technical_indicators", None)
                            if callable(fn):
                                self._calc_indicators_fn = fn
                                self.mounted = True
                    finally:
                        if added and root_str in sys.path:
                            sys.path.remove(root_str)
                except Exception as exc:
                    logger.warning(
                        "Vibe-Research optional mount degraded to standalone (%s)", exc
                    )
                    self.mounted = False
            elif (self.root_path / "README.md").exists():
                # Upstream repo present without dynamic calc module
                self.mounted = True

    @classmethod
    def calculate_valuation_digestion(
        cls,
        pe_ttm: Optional[float],
        growth_rate: Optional[float],
        anchor_pe: float = 25.0,
    ) -> Dict[str, Any]:
        """Compute PEG and valuation digestion years with zero sentinel values.

        Rules (INV-02):
        - Missing or non-positive `pe_ttm` (or invalid `anchor_pe`) ->
          `digestion_years=None`, `peg=None`, `status="UNAVAILABLE"`.
        - `0 < pe_ttm <= anchor_pe` -> real `digestion_years=0.0` (no growth
          needed to reach the anchor PE).
        - `pe_ttm > anchor_pe`: requires `growth_rate > 0` to compute
          `log(pe_ttm / anchor_pe) / log(1 + growth_rate)`; otherwise returns
          `digestion_years=None`, `status="UNAVAILABLE"` (never `99.0` or
          fabricated `growth_rate=0.15`).
        - `peg` is computed only when `pe_ttm > 0` and `growth_rate > 0.01`;
          otherwise `None` (never `999.0`).
        """
        pe = _finite_float(pe_ttm)
        growth = _finite_float(growth_rate)
        anchor = _finite_float(anchor_pe)
        if anchor is None or anchor <= 0:
            anchor = 25.0

        if pe is None or pe <= 0:
            return {
                "pe_ttm": round(pe, 2) if pe is not None else None,
                "growth_rate": round(growth, 4) if growth is not None else None,
                "anchor_pe": round(anchor, 2),
                "peg": None,
                "digestion_years": None,
                "status": "UNAVAILABLE",
                "reason": "PE 缺失或非正数，无法计算估值消化年限与 PEG。",
            }

        peg: Optional[float] = None
        if growth is not None and growth > 0.01:
            peg = round(pe / (growth * 100.0), 2)

        if pe <= anchor:
            digestion_years: Optional[float] = 0.0
            if peg is not None and peg < 1.2:
                val_status = "ATTRACTIVE"
            else:
                val_status = "FAIR"
            return {
                "pe_ttm": round(pe, 2),
                "growth_rate": round(growth, 4) if growth is not None else None,
                "anchor_pe": round(anchor, 2),
                "peg": peg,
                "digestion_years": digestion_years,
                "status": val_status,
                "reason": None,
            }

        # pe > anchor
        if growth is None or growth <= 0:
            return {
                "pe_ttm": round(pe, 2),
                "growth_rate": round(growth, 4) if growth is not None else None,
                "anchor_pe": round(anchor, 2),
                "peg": None,
                "digestion_years": None,
                "status": "UNAVAILABLE",
                "reason": "当前 PE 高于锚定值且缺少正增速，无法测算估值消化年限。",
            }

        digestion_years = round(math.log(pe / anchor) / math.log(1.0 + growth), 2)
        if peg is not None and peg < 1.2:
            val_status = "ATTRACTIVE"
        elif peg is not None and peg <= 2.0:
            val_status = "FAIR"
        else:
            val_status = "PREMIUM"

        return {
            "pe_ttm": round(pe, 2),
            "growth_rate": round(growth, 4),
            "anchor_pe": round(anchor, 2),
            "peg": peg,
            "digestion_years": digestion_years,
            "status": val_status,
            "reason": None,
        }

    def compute_vr_indicators(
        self, klines: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        if self.mounted and callable(self._calc_indicators_fn):
            try:
                res = self._calc_indicators_fn(klines)
                if isinstance(res, dict) and res.get("status") == "ok":
                    return res
            except Exception as exc:
                logger.debug("Vibe-Research indicator call fallback: %s", exc)
        return None

    def get_market_rules(self, market_key: str) -> Dict[str, Any]:
        return dict(
            STANDALONE_MARKET_RULES.get(market_key, STANDALONE_MARKET_RULES["us_equity"])
        )

    def get_style_rules(self, style_key: str) -> Dict[str, Any]:
        return dict(STANDALONE_STYLES.get(style_key, STANDALONE_STYLES["swing"]))

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "vibe_research",
            "available": self.mounted,
            "mounted": self.mounted,
            "status": "MOUNTED" if self.mounted else "STANDALONE_FALLBACK",
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "path": str(self.root_path),
            "features": list(self.features),
            "capabilities": [
                "deterministic_valuation_digestion",
                "technical_indicators_verification",
                "three_question_backtest_gate",
                "market_microstructure_rules",
            ],
        }


vibe_research_adapter = VibeResearchAdapter()
