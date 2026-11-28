"""On-Chain Asset Registry & 6-Pillar Spot DEX Pre-Trade Risk Guard (`v4.4.0` Milestone M4)."""

from onchain.dex_risk import evaluate_dex_spot_pretrade_risk
from onchain.registry import (
    SUPPORTED_ONCHAIN_NETWORKS,
    ensure_seeded_onchain_assets,
    get_onchain_asset,
    list_onchain_assets,
    normalize_chain_and_contract,
    register_or_update_onchain_asset,
)

__all__ = [
    "SUPPORTED_ONCHAIN_NETWORKS",
    "normalize_chain_and_contract",
    "ensure_seeded_onchain_assets",
    "list_onchain_assets",
    "get_onchain_asset",
    "register_or_update_onchain_asset",
    "evaluate_dex_spot_pretrade_risk",
]
