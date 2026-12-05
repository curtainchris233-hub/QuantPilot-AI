"""Provider volume-unit semantics and lossless normalization metadata.

Volume is not interchangeable across markets or providers.  Tencent returns
A-share main-board/fund volume in lots (100 shares per lot), STAR Market
volume in shares, and Hong Kong/US volume in shares.  Crypto exchanges return
the base asset quantity.  Callers must retain both the raw and normalized
units so price/volume reconciliation remains auditable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional


@dataclass(frozen=True)
class VolumeUnit:
    raw_unit: str
    normalized_unit: str
    multiplier: float
    semantics: str

    def normalize(self, raw_volume: Any) -> Optional[float]:
        try:
            value = float(raw_volume)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(value) or value < 0:
            return None
        normalized = value * self.multiplier
        return normalized if math.isfinite(normalized) and normalized >= 0 else None

    def metadata(
        self,
        *,
        raw_volume: Any = None,
        normalized_volume: Any = None,
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "raw_unit": self.raw_unit,
            "normalized_unit": self.normalized_unit,
            "multiplier": self.multiplier,
            "semantics": self.semantics,
        }
        if raw_volume is not None:
            out["raw_volume"] = float(raw_volume)
        if normalized_volume is not None:
            out["normalized_volume"] = float(normalized_volume)
        return out


def is_a_share_index(canonical: str) -> bool:
    code, _, suffix = canonical.strip().upper().partition(".")
    if suffix == "SH":
        return code.startswith("000")
    if suffix == "SZ":
        return code.startswith("399")
    if suffix == "BJ":
        return code.startswith("899")
    return False


def tencent_volume_unit(ident: Mapping[str, str]) -> VolumeUnit:
    market = str(ident.get("market") or "").strip().lower()
    canonical = str(ident.get("canonical") or "").strip().upper()
    asset_type = str(ident.get("asset_type") or "").strip().lower()

    if market == "a_share":
        code = canonical.partition(".")[0]
        # Tencent's A-share daily and minute feeds use board lots for ordinary
        # stocks, ETFs and exchange indices. STAR Market is the reviewed
        # exception: its feed reports shares directly.
        if not asset_type or asset_type in {"equity", "stock"}:
            if code.startswith(("688", "689")):
                return VolumeUnit(
                    raw_unit="share",
                    normalized_unit="share",
                    multiplier=1.0,
                    semantics="traded_shares",
                )
        return VolumeUnit(
            raw_unit="lot",
            normalized_unit="share",
            multiplier=100.0,
            semantics="traded_shares",
        )

    if market == "crypto":
        return VolumeUnit(
            raw_unit="base_unit",
            normalized_unit="base_unit",
            multiplier=1.0,
            semantics="base_asset_quantity",
        )

    return VolumeUnit(
        raw_unit="share",
        normalized_unit="share",
        multiplier=1.0,
        semantics="traded_shares",
    )


def provider_volume_unit(source: str, ident: Mapping[str, str]) -> VolumeUnit:
    provider = str(source or "").strip().lower()
    market = str(ident.get("market") or "").strip().lower()
    if provider == "tencent":
        return tencent_volume_unit(ident)
    if market == "crypto":
        return VolumeUnit(
            raw_unit="base_unit",
            normalized_unit="base_unit",
            multiplier=1.0,
            semantics="base_asset_quantity",
        )
    return VolumeUnit(
        raw_unit="share",
        normalized_unit="share",
        multiplier=1.0,
        semantics="traded_shares",
    )
