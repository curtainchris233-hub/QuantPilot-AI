"""On-Chain Asset Registry keyed uniquely by `(chain, contract_address)` (`v4.4.0` Milestone M4).

Enforces strict separation between CEX spot tickers (`BTC-USDT`) and decentralized on-chain
smart contract tokens (`(chain, contract_address)`), validating EVM (`0x` + 40 hex) and
Solana (Base58 32..44 chars) contract formats and seeding canonical multi-chain tokens
including same-ticker multi-chain `USDC` across Ethereum, Arbitrum, and Base.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from database import SessionLocal, ensure_onchain_tables
from models.onchain import OnchainAsset

EVM_CHAINS: Dict[str, int] = {
    "ethereum": 1,
    "arbitrum": 42161,
    "base": 8453,
    "optimism": 10,
    "polygon": 137,
    "bsc": 56,
}

SUPPORTED_ONCHAIN_NETWORKS: Tuple[str, ...] = (
    "ethereum",
    "arbitrum",
    "base",
    "optimism",
    "polygon",
    "bsc",
    "solana",
)

_EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_SOLANA_ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

DEFAULT_CHAIN_ROUTERS: Dict[str, List[str]] = {
    "ethereum": [
        "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",  # Uniswap SwapRouter02
        "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",  # Uniswap UniversalRouter
        "0x1111111254eeb25477b68fb85ed929f73a960582",  # 1inch AggregationRouterV5
    ],
    "arbitrum": [
        "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",
        "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",
        "0x1111111254eeb25477b68fb85ed929f73a960582",
    ],
    "base": [
        "0x2626664c2603336e57b271c5c0b26f421741e481",  # Uniswap SwapRouter02 (Base)
        "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",
        "0xcf77a3ba9a5ca399b7c97c74d54e5b1beb874e43",  # Aerodrome Router
    ],
    "optimism": [
        "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",
    ],
    "polygon": [
        "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",
    ],
    "bsc": [
        "0x13f4ea83d0bd40e75c8222255bc855a974568dd4",  # PancakeSwap v3 SmartRouter
    ],
    "solana": [
        "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",  # Jupiter v6 Aggregator
        "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc",  # Orca Whirlpools
    ],
}

CANONICAL_SEED_ONCHAIN_ASSETS: List[Dict[str, Any]] = [
    {
        "chain": "ethereum",
        "chain_id": 1,
        "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
        "symbol": "WETH",
        "name": "Wrapped Ether (Ethereum)",
        "decimals": 18,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": False,
        "is_whitelisted": True,
        "primary_dex": "uniswap_v3",
        "primary_pool_address": "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
        "pool_fee_bps": 5.0,
        "pool_tvl_usd": 185_000_000.0,
        "depth_2pct_usd": 42_000_000.0,
        "volume_24h_usd": 310_000_000.0,
        "price_usd": 3350.0,
        "risk_notes_zh": "以太坊主网原生封装资产，无增发/黑名单/转账税，Uniswap v3 5bps 核心池深度充足。",
    },
    {
        "chain": "ethereum",
        "chain_id": 1,
        "contract_address": "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
        "symbol": "USDC",
        "name": "USD Coin (Ethereum Mainnet)",
        "decimals": 6,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": True,
        "is_whitelisted": True,
        "primary_dex": "uniswap_v3",
        "primary_pool_address": "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
        "pool_fee_bps": 5.0,
        "pool_tvl_usd": 185_000_000.0,
        "depth_2pct_usd": 48_000_000.0,
        "volume_24h_usd": 310_000_000.0,
        "price_usd": 1.0,
        "risk_notes_zh": "Circle 官方以太坊主网原生 USDC（通过 (ethereum, 0xa0b8...) 唯一标识，与 Arbitrum/Base 同名 USDC 严格隔离）。",
    },
    {
        "chain": "arbitrum",
        "chain_id": 42161,
        "contract_address": "0xaf88d065e77c8cc2239327c5edb3a432268e5831",
        "symbol": "USDC",
        "name": "USD Coin (Arbitrum Native)",
        "decimals": 6,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": True,
        "is_whitelisted": True,
        "primary_dex": "uniswap_v3",
        "primary_pool_address": "0xc6962004f452be9203591991d15f6b388e09e8d0",
        "pool_fee_bps": 5.0,
        "pool_tvl_usd": 92_000_000.0,
        "depth_2pct_usd": 24_000_000.0,
        "volume_24h_usd": 175_000_000.0,
        "price_usd": 1.0,
        "risk_notes_zh": "Circle Arbitrum 原生 USDC（L2 低 Gas，与主网 USDC 独立记账）。",
    },
    {
        "chain": "base",
        "chain_id": 8453,
        "contract_address": "0x833589fcd6edb6e08f4c7c32d4f71b54bd029130"[:42],
        "symbol": "USDC",
        "name": "USD Coin (Base Native)",
        "decimals": 6,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": True,
        "is_whitelisted": True,
        "primary_dex": "uniswap_v3",
        "primary_pool_address": "0xd0b53d9277642d899df5c87a3966a349a798f224",
        "pool_fee_bps": 5.0,
        "pool_tvl_usd": 74_000_000.0,
        "depth_2pct_usd": 19_500_000.0,
        "volume_24h_usd": 140_000_000.0,
        "price_usd": 1.0,
        "risk_notes_zh": "Base 链原生 USDC（(base, 0x8335...) 复合主键隔离）。",
    },
    {
        "chain": "ethereum",
        "chain_id": 1,
        "contract_address": "0x1f9840a85d5af5bf1d1762f925bdaddc4201f984",
        "symbol": "UNI",
        "name": "Uniswap Governance Token",
        "decimals": 18,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": False,
        "is_whitelisted": True,
        "primary_dex": "uniswap_v3",
        "primary_pool_address": "0x1d42064fc4beb5f8aaf85f4617ae8b3b5b8bd801",
        "pool_fee_bps": 30.0,
        "pool_tvl_usd": 28_500_000.0,
        "depth_2pct_usd": 4_200_000.0,
        "volume_24h_usd": 36_000_000.0,
        "price_usd": 9.85,
        "risk_notes_zh": "已开源审计标准 ERC-20 代币，无转账税与冻结权限。",
    },
    {
        "chain": "solana",
        "chain_id": None,
        "contract_address": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
        "symbol": "JUP",
        "name": "Jupiter (Solana SPL)",
        "decimals": 6,
        "contract_verified": True,
        "audit_status": "AUDITED",
        "is_honeypot": False,
        "buy_tax_bps": 0.0,
        "sell_tax_bps": 0.0,
        "has_blacklist_or_freeze": False,
        "is_upgradeable_proxy": False,
        "is_whitelisted": True,
        "primary_dex": "jupiter_v6",
        "primary_pool_address": "orcawhirlpool_jup_usdc",
        "pool_fee_bps": 20.0,
        "pool_tvl_usd": 31_000_000.0,
        "depth_2pct_usd": 5_800_000.0,
        "volume_24h_usd": 54_000_000.0,
        "price_usd": 1.12,
        "risk_notes_zh": "Solana SPL 已放弃 Freeze Authority 的主流流动性协议代币。",
    },
    {
        "chain": "ethereum",
        "chain_id": 1,
        "contract_address": "0x000000000000000000000000000000000000dead",
        "symbol": "FAKE-TAX",
        "name": "Unverified High-Tax Thin-LP Sample Token",
        "decimals": 18,
        "contract_verified": False,
        "audit_status": "FLAGGED",
        "is_honeypot": True,
        "buy_tax_bps": 500.0,
        "sell_tax_bps": 2500.0,
        "has_blacklist_or_freeze": True,
        "is_upgradeable_proxy": True,
        "is_whitelisted": False,
        "primary_dex": "uniswap_v2",
        "primary_pool_address": "0x000000000000000000000000000000000000beef",
        "pool_fee_bps": 30.0,
        "pool_tvl_usd": 42_000.0,
        "depth_2pct_usd": 3_100.0,
        "volume_24h_usd": 12_000.0,
        "price_usd": 0.0042,
        "risk_notes_zh": "风控拦截演示样本：未开源合约 + 25% 卖出税（貔貅风险）+ 黑名单冻结权限 + 浅池子（TVL $42k < $250k）。",
    },
]
# Fix Base USDC exact canonical 42-char address (`0x833589fcd6edb6e08f4c7c32d4f71b54bda02913`)
CANONICAL_SEED_ONCHAIN_ASSETS[3]["contract_address"] = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"


def normalize_chain_and_contract(chain: str, contract_address: str) -> Tuple[str, str]:
    """Validate and canonicalize `(chain, contract_address)` (EVM hex lowercased, Solana Base58 preserved)."""
    ch = str(chain or "").strip().lower()
    if ch not in SUPPORTED_ONCHAIN_NETWORKS:
        raise ValueError(
            f"不支持的链标识 {chain!r}，支持：{', '.join(SUPPORTED_ONCHAIN_NETWORKS)}"
        )
    addr = str(contract_address or "").strip()
    if ch in EVM_CHAINS:
        if not _EVM_ADDR_RE.match(addr):
            raise ValueError(f"{ch} 合约地址格式非法（须为 0x + 40 位十六进制）：{contract_address!r}")
        return ch, addr.lower()
    if not _SOLANA_ADDR_RE.match(addr):
        raise ValueError(f"Solana SPL Mint 地址格式非法（须为 32–44 位 Base58）：{contract_address!r}")
    return ch, addr


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json_list(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return [str(x) for x in val] if isinstance(val, list) else []
    except Exception:
        return []


def serialize_onchain_asset(row: OnchainAsset) -> Dict[str, Any]:
    routers = _parse_json_list(row.allowed_routers_json)
    return {
        "id": row.id,
        "composite_key": f"{row.chain}:{row.contract_address}",
        "chain": row.chain,
        "chain_id": row.chain_id,
        "contract_address": row.contract_address,
        "symbol": row.symbol,
        "name": row.name,
        "decimals": int(row.decimals or 18),
        "asset_venue": row.asset_venue or "ONCHAIN_DEX",
        "contract_verified": bool(row.contract_verified),
        "audit_status": row.audit_status,
        "is_honeypot": bool(row.is_honeypot),
        "buy_tax_bps": float(row.buy_tax_bps or 0.0),
        "sell_tax_bps": float(row.sell_tax_bps or 0.0),
        "has_blacklist_or_freeze": bool(row.has_blacklist_or_freeze),
        "is_upgradeable_proxy": bool(row.is_upgradeable_proxy),
        "is_whitelisted": bool(row.is_whitelisted),
        "primary_dex": row.primary_dex,
        "primary_pool_address": row.primary_pool_address,
        "pool_fee_bps": float(row.pool_fee_bps or 30.0),
        "pool_tvl_usd": float(row.pool_tvl_usd or 0.0),
        "depth_2pct_usd": float(row.depth_2pct_usd or 0.0),
        "volume_24h_usd": float(row.volume_24h_usd or 0.0),
        "price_usd": float(row.price_usd or 0.0),
        "allowed_routers": routers,
        "risk_notes_zh": row.risk_notes_zh,
        "updated_at": _iso_utc(row.updated_at),
    }


def ensure_seeded_onchain_assets() -> None:
    """Idempotently seed canonical multi-chain audited tokens and risk test fixtures."""
    ensure_onchain_tables()
    db = SessionLocal()
    try:
        existing_pairs = {
            (r.chain, r.contract_address)
            for r in db.query(OnchainAsset.chain, OnchainAsset.contract_address).all()
        }
        added = 0
        for item in CANONICAL_SEED_ONCHAIN_ASSETS:
            ch, addr = normalize_chain_and_contract(item["chain"], item["contract_address"])
            if (ch, addr) in existing_pairs:
                continue
            routers = item.get("allowed_routers") or DEFAULT_CHAIN_ROUTERS.get(ch, [])
            norm_routers = [r.lower() if ch in EVM_CHAINS else r for r in routers]
            db.add(
                OnchainAsset(
                    chain=ch,
                    chain_id=item.get("chain_id", EVM_CHAINS.get(ch)),
                    contract_address=addr,
                    symbol=str(item["symbol"]).upper(),
                    name=str(item["name"]),
                    decimals=int(item.get("decimals", 18)),
                    asset_venue="ONCHAIN_DEX",
                    contract_verified=bool(item.get("contract_verified", False)),
                    audit_status=str(item.get("audit_status", "UNVERIFIED")),
                    is_honeypot=bool(item.get("is_honeypot", False)),
                    buy_tax_bps=float(item.get("buy_tax_bps", 0.0)),
                    sell_tax_bps=float(item.get("sell_tax_bps", 0.0)),
                    has_blacklist_or_freeze=bool(item.get("has_blacklist_or_freeze", False)),
                    is_upgradeable_proxy=bool(item.get("is_upgradeable_proxy", False)),
                    is_whitelisted=bool(item.get("is_whitelisted", False)),
                    primary_dex=str(item.get("primary_dex", "uniswap_v3")),
                    primary_pool_address=item.get("primary_pool_address"),
                    pool_fee_bps=float(item.get("pool_fee_bps", 30.0)),
                    pool_tvl_usd=float(item.get("pool_tvl_usd", 0.0)),
                    depth_2pct_usd=float(item.get("depth_2pct_usd", 0.0)),
                    volume_24h_usd=float(item.get("volume_24h_usd", 0.0)),
                    price_usd=float(item.get("price_usd", 0.0)),
                    allowed_routers_json=json.dumps(norm_routers, ensure_ascii=False),
                    risk_notes_zh=item.get("risk_notes_zh"),
                )
            )
            added += 1
        if added > 0:
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_onchain_assets(
    *,
    chain: Optional[str] = None,
    symbol: Optional[str] = None,
    whitelisted_only: bool = False,
) -> Dict[str, Any]:
    ensure_seeded_onchain_assets()
    db = SessionLocal()
    try:
        q = db.query(OnchainAsset)
        if chain and chain.strip():
            q = q.filter(OnchainAsset.chain == chain.strip().lower())
        if symbol and symbol.strip():
            q = q.filter(OnchainAsset.symbol == symbol.strip().upper())
        if whitelisted_only:
            q = q.filter(OnchainAsset.is_whitelisted.is_(True))
        rows = q.order_by(OnchainAsset.is_whitelisted.desc(), OnchainAsset.pool_tvl_usd.desc(), OnchainAsset.id.asc()).all()
        return {
            "count": len(rows),
            "supported_chains": list(SUPPORTED_ONCHAIN_NETWORKS),
            "identity_rule": "(chain, contract_address) 复合唯一主键（严禁仅凭 symbol 匹配链上合约）",
            "items": [serialize_onchain_asset(r) for r in rows],
        }
    finally:
        db.close()


def get_onchain_asset(chain: str, contract_address: str) -> Optional[Dict[str, Any]]:
    ensure_seeded_onchain_assets()
    ch, addr = normalize_chain_and_contract(chain, contract_address)
    db = SessionLocal()
    try:
        row = db.query(OnchainAsset).filter_by(chain=ch, contract_address=addr).first()
        return serialize_onchain_asset(row) if row is not None else None
    finally:
        db.close()


def register_or_update_onchain_asset(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Upsert an OnchainAsset by `(chain, contract_address)` (admin governance)."""
    ensure_seeded_onchain_assets()
    ch, addr = normalize_chain_and_contract(
        str(payload.get("chain") or ""),
        str(payload.get("contract_address") or ""),
    )
    sym = str(payload.get("symbol") or "").strip().upper()
    if not sym or "-" in sym:
        raise ValueError("链上代币 symbol 须为非空代号（请勿混用中心化交易所交易对如 BTC-USDT）。")
    name = str(payload.get("name") or sym).strip()[:120]

    routers_raw = payload.get("allowed_routers")
    if isinstance(routers_raw, list):
        routers = [str(r).strip().lower() if ch in EVM_CHAINS else str(r).strip() for r in routers_raw if str(r).strip()]
    else:
        routers = [r.lower() if ch in EVM_CHAINS else r for r in DEFAULT_CHAIN_ROUTERS.get(ch, [])]

    db = SessionLocal()
    try:
        row = db.query(OnchainAsset).filter_by(chain=ch, contract_address=addr).first()
        if row is None:
            row = OnchainAsset(
                chain=ch,
                chain_id=EVM_CHAINS.get(ch),
                contract_address=addr,
                symbol=sym,
                name=name,
                decimals=int(payload.get("decimals", 18)),
                asset_venue="ONCHAIN_DEX",
            )
            db.add(row)

        row.symbol = sym
        row.name = name
        if "decimals" in payload and payload["decimals"] is not None:
            row.decimals = int(payload["decimals"])
        if "contract_verified" in payload:
            row.contract_verified = bool(payload["contract_verified"])
        if "audit_status" in payload and payload["audit_status"]:
            row.audit_status = str(payload["audit_status"]).strip().upper()[:32]
        if "is_honeypot" in payload:
            row.is_honeypot = bool(payload["is_honeypot"])
        if "buy_tax_bps" in payload and payload["buy_tax_bps"] is not None:
            row.buy_tax_bps = max(0.0, float(payload["buy_tax_bps"]))
        if "sell_tax_bps" in payload and payload["sell_tax_bps"] is not None:
            row.sell_tax_bps = max(0.0, float(payload["sell_tax_bps"]))
        if "has_blacklist_or_freeze" in payload:
            row.has_blacklist_or_freeze = bool(payload["has_blacklist_or_freeze"])
        if "is_upgradeable_proxy" in payload:
            row.is_upgradeable_proxy = bool(payload["is_upgradeable_proxy"])
        if "is_whitelisted" in payload:
            row.is_whitelisted = bool(payload["is_whitelisted"])
        if "primary_dex" in payload and payload["primary_dex"]:
            row.primary_dex = str(payload["primary_dex"]).strip()[:64]
        if "primary_pool_address" in payload:
            row.primary_pool_address = str(payload["primary_pool_address"]).strip()[:128] or None
        if "pool_fee_bps" in payload and payload["pool_fee_bps"] is not None:
            row.pool_fee_bps = max(0.0, float(payload["pool_fee_bps"]))
        if "pool_tvl_usd" in payload and payload["pool_tvl_usd"] is not None:
            row.pool_tvl_usd = max(0.0, float(payload["pool_tvl_usd"]))
        if "depth_2pct_usd" in payload and payload["depth_2pct_usd"] is not None:
            row.depth_2pct_usd = max(0.0, float(payload["depth_2pct_usd"]))
        if "volume_24h_usd" in payload and payload["volume_24h_usd"] is not None:
            row.volume_24h_usd = max(0.0, float(payload["volume_24h_usd"]))
        if "price_usd" in payload and payload["price_usd"] is not None:
            row.price_usd = max(0.0, float(payload["price_usd"]))
        row.allowed_routers_json = json.dumps(routers, ensure_ascii=False)
        if "risk_notes_zh" in payload:
            row.risk_notes_zh = str(payload["risk_notes_zh"] or "")[:500] or None

        db.commit()
        db.refresh(row)
        return serialize_onchain_asset(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
