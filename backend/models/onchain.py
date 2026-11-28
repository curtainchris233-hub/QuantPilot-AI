"""On-Chain Asset Registry (`(chain, contract_address)` composite identity, `v4.4.0` Milestone M4).

Strictly isolates decentralized on-chain token contracts from CEX ticker symbols so
identical ticker strings across chains (e.g. `USDC` on Ethereum vs Arbitrum vs Base, or
spoofed copycat tickers) never collide, and stores contract audit, tax, honeypot,
liquidity depth, and router allowlist metadata for 6-pillar pre-trade spot DEX risk checks.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text, UniqueConstraint

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OnchainAsset(Base):
    """Canonical on-chain token contract metadata keyed uniquely by `(chain, contract_address)`."""

    __tablename__ = "onchain_assets"
    __table_args__ = (
        UniqueConstraint("chain", "contract_address", name="uq_onchain_chain_contract"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    chain = Column(String(32), index=True, nullable=False)  # ethereum | arbitrum | base | optimism | polygon | solana
    chain_id = Column(Integer, nullable=True)  # EVM chain_id (1, 42161, 8453, ...) or None for non-EVM
    contract_address = Column(String(128), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)  # Display ticker only — NEVER unique!
    name = Column(String(120), nullable=False)
    decimals = Column(Integer, default=18, nullable=False)
    asset_venue = Column(String(24), default="ONCHAIN_DEX", nullable=False)

    # Contract security & audit metadata
    contract_verified = Column(Boolean, default=False, nullable=False)
    audit_status = Column(String(32), default="UNVERIFIED", nullable=False)  # AUDITED | COMMUNITY_REVIEWED | UNVERIFIED | FLAGGED
    is_honeypot = Column(Boolean, default=False, nullable=False)
    buy_tax_bps = Column(Float, default=0.0, nullable=False)
    sell_tax_bps = Column(Float, default=0.0, nullable=False)
    has_blacklist_or_freeze = Column(Boolean, default=False, nullable=False)
    is_upgradeable_proxy = Column(Boolean, default=False, nullable=False)
    is_whitelisted = Column(Boolean, default=False, nullable=False)

    # Primary DEX pool liquidity snapshot
    primary_dex = Column(String(64), default="uniswap_v3", nullable=False)
    primary_pool_address = Column(String(128), nullable=True)
    pool_fee_bps = Column(Float, default=30.0, nullable=False)
    pool_tvl_usd = Column(Float, default=0.0, nullable=False)
    depth_2pct_usd = Column(Float, default=0.0, nullable=False)
    volume_24h_usd = Column(Float, default=0.0, nullable=False)
    price_usd = Column(Float, default=0.0, nullable=False)

    # Router allowlist (JSON array of audited router addresses on this chain)
    allowed_routers_json = Column(Text, default="[]", nullable=False)
    risk_notes_zh = Column(Text, nullable=True)

    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)
