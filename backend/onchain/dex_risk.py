"""6-Pillar Spot DEX Pre-Trade Risk Guard & Unsigned Intent Builder (`v4.4.0` Milestone M4).

Enforces institutional decentralized spot execution safety inspired by Hummingbot Gateway &
TradingStrategy.ai `trade-executor`:
  1. `(chain, contract_address)` composite identity & audit verification + strict `leverage == 1.0` (`SPOT_ONLY`).
  2. Pool TVL (`>= $250,000`) & 2% orderbook/AMM depth concentration (`<= 50%` of 2% depth, `<= 1%` pool TVL).
  3. Deterministic constant-product AMM price impact (`<= 50 bps`) & slippage tolerance (`<= 100 bps`).
  4. Network Gas fee (`<= 2.0%` of notional) & total round-trip execution friction (`<= 250 bps`).
  5. Token Honeypot, transfer tax (`<= 100 bps`), blacklist/freeze authority, and unverified proxy guard.
  6. Exact-amount ERC-20/SPL allowance (`unlimited_allowance` / `MAX_UINT256` strictly forbidden!) &
     audited DEX router allowlist.

Outputs an unsigned transaction intent (`signing_mode="UNSIGNED_INTENT_ONLY"`, `auto_broadcast=False`)
and never accepts, stores, or signs with raw private keys.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from onchain.registry import (
    DEFAULT_CHAIN_ROUTERS,
    EVM_CHAINS,
    get_onchain_asset,
    normalize_chain_and_contract,
)

CHAIN_GAS_ESTIMATE_USD: Dict[str, float] = {
    "ethereum": 6.50,
    "arbitrum": 0.18,
    "base": 0.08,
    "optimism": 0.12,
    "polygon": 0.06,
    "bsc": 0.15,
    "solana": 0.02,
}

MIN_POOL_TVL_USD = 250_000.0
MAX_POOL_SHARE_PCT = 1.0
MAX_DEPTH_2PCT_SHARE = 0.50
MAX_PRICE_IMPACT_BPS = 50.0
MAX_SLIPPAGE_TOLERANCE_BPS = 100.0
MAX_GAS_NOTIONAL_PCT = 2.0
MAX_TOTAL_FRICTION_BPS = 250.0
MAX_TOKEN_TAX_BPS = 100.0


def evaluate_dex_spot_pretrade_risk(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run all 6 deterministic DEX spot pre-trade checks and return structured audit + unsigned intent."""
    # Reject raw ticker-only lookups — callers MUST supply both chain and contract_address!
    raw_chain = str(payload.get("chain") or "").strip()
    raw_contract = str(payload.get("contract_address") or "").strip()
    if not raw_chain or not raw_contract:
        raise ValueError("链上风控校验必须同时提供 chain 与 contract_address（禁止仅凭 symbol 代码匹配合约）。")

    chain, contract_address = normalize_chain_and_contract(raw_chain, raw_contract)
    asset = get_onchain_asset(chain, contract_address)

    side = str(payload.get("side") or "BUY").strip().upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("交易方向（side）仅支持现货 BUY 或 SELL。")

    trade_notional_usd = float(payload.get("trade_notional_usd") or 0.0)
    if trade_notional_usd <= 0:
        raise ValueError("拟成交金额（trade_notional_usd）必须大于 0。")

    leverage = float(payload.get("leverage") if payload.get("leverage") is not None else 1.0)
    is_margin_or_perp = bool(payload.get("is_margin") or payload.get("is_perpetual") or abs(leverage - 1.0) > 1e-6)

    max_slippage_bps = float(payload.get("max_slippage_bps") if payload.get("max_slippage_bps") is not None else 50.0)
    unlimited_allowance = bool(payload.get("unlimited_allowance", False))
    allowance_usd_raw = payload.get("allowance_notional_usd")
    allowance_usd = float(allowance_usd_raw) if allowance_usd_raw not in (None, "") else trade_notional_usd

    default_routers = DEFAULT_CHAIN_ROUTERS.get(chain, [])
    router_in = str(payload.get("router_address") or (default_routers[0] if default_routers else "")).strip()
    norm_router = router_in.lower() if chain in EVM_CHAINS else router_in

    checks: List[Dict[str, Any]] = []
    block_reasons: List[str] = []
    warnings: List[str] = []

    # ------------------------------------------------------------------
    # Pillar 1: Composite Identity, Whitelist Audit & Spot-Only Leverage=1.0
    # ------------------------------------------------------------------
    if is_margin_or_perp:
        p1_pass = False
        p1_msg = f"检测到杠杆/合约参数（leverage={leverage:.2f}x），M4 链上执行严格限定为无杠杆现货（1.0x Spot Only）。"
        block_reasons.append("LEVERAGE_FORBIDDEN_ON_DEX")
    elif asset is None:
        p1_pass = False
        p1_msg = f"合约 ({chain}, {contract_address}) 未在链上白名单资产库注册，默认拒绝未登记合约。"
        block_reasons.append("UNREGISTERED_CONTRACT")
    elif not asset["contract_verified"] or not asset["is_whitelisted"] or asset["audit_status"] in ("UNVERIFIED", "FLAGGED"):
        p1_pass = False
        p1_msg = (
            f"合约 ({chain}, {contract_address} · {asset['symbol']}) 未通过白名单准入："
            f"verified={asset['contract_verified']} · audit={asset['audit_status']} · whitelisted={asset['is_whitelisted']}。"
        )
        block_reasons.append("CONTRACT_NOT_WHITELISTED")
    else:
        p1_pass = True
        p1_msg = f"复合主键 ({chain}, {contract_address[:10]}…) 核验通过：{asset['name']}（{asset['audit_status']} · 1.0x 现货）。"
    checks.append(
        {
            "pillar": 1,
            "code": "IDENTITY_AND_SPOT_ONLY",
            "name_zh": "链+合约复合身份与无杠杆现货核验",
            "passed": p1_pass,
            "detail_zh": p1_msg,
        }
    )

    pool_tvl = float(payload.get("pool_tvl_usd") if payload.get("pool_tvl_usd") is not None else (asset["pool_tvl_usd"] if asset else 0.0))
    depth_2pct = float(payload.get("depth_2pct_usd") if payload.get("depth_2pct_usd") is not None else (asset["depth_2pct_usd"] if asset else 0.0))
    pool_fee_bps = float(asset["pool_fee_bps"] if asset else 30.0)
    buy_tax_bps = float(asset["buy_tax_bps"] if asset else 0.0)
    sell_tax_bps = float(asset["sell_tax_bps"] if asset else 0.0)
    is_honeypot = bool(asset["is_honeypot"]) if asset else False
    has_freeze = bool(asset["has_blacklist_or_freeze"]) if asset else False
    is_proxy = bool(asset["is_upgradeable_proxy"]) if asset else False
    allowed_routers = list(asset["allowed_routers"]) if asset else [r.lower() if chain in EVM_CHAINS else r for r in default_routers]

    # ------------------------------------------------------------------
    # Pillar 2: Pool TVL & 2% Depth Concentration Guard
    # ------------------------------------------------------------------
    pool_share_pct = (trade_notional_usd / max(pool_tvl, 1e-9)) * 100.0 if pool_tvl > 0 else 999.0
    depth_share = (trade_notional_usd / max(depth_2pct, 1e-9)) if depth_2pct > 0 else 999.0
    if pool_tvl < MIN_POOL_TVL_USD:
        p2_pass = False
        p2_msg = f"流动性池 TVL ${pool_tvl:,.0f} 低于最低安全门槛 ${MIN_POOL_TVL_USD:,.0f}，存在严重抽池/滑点风险。"
        block_reasons.append("POOL_TVL_TOO_LOW")
    elif pool_share_pct > MAX_POOL_SHARE_PCT or depth_share > MAX_DEPTH_2PCT_SHARE:
        p2_pass = False
        p2_msg = (
            f"单笔金额 ${trade_notional_usd:,.2f} 占池 TVL {pool_share_pct:.2f}%（上限 {MAX_POOL_SHARE_PCT:.1f}%）、"
            f"占 ±2% 深度 {depth_share * 100:.1f}%（上限 {MAX_DEPTH_2PCT_SHARE * 100:.0f}%），超出流动性容量。"
        )
        block_reasons.append("ORDER_EXCEEDS_POOL_DEPTH")
    else:
        p2_pass = True
        p2_msg = f"池 TVL ${pool_tvl:,.0f}，±2% 深度 ${depth_2pct:,.0f}，本笔占池 {pool_share_pct:.3f}%（容量健康）。"
    checks.append(
        {
            "pillar": 2,
            "code": "POOL_LIQUIDITY_DEPTH",
            "name_zh": "DEX 池 TVL 与 ±2% 盘口深度容量",
            "passed": p2_pass,
            "detail_zh": p2_msg,
        }
    )

    # ------------------------------------------------------------------
    # Pillar 3: AMM Price Impact & Slippage Tolerance Cap
    # ------------------------------------------------------------------
    # Constant-product reserve approximation: reserve_quote ~= 0.5 * pool_tvl
    reserve_quote = max(pool_tvl * 0.5, 1.0)
    price_impact_bps = round((trade_notional_usd / (reserve_quote + trade_notional_usd)) * 10_000.0, 2) if pool_tvl > 0 else 10_000.0
    if price_impact_bps > MAX_PRICE_IMPACT_BPS:
        p3_pass = False
        p3_msg = f"预估 AMM 价格冲击 {price_impact_bps:.1f} bps 超过上限 {MAX_PRICE_IMPACT_BPS:.0f} bps（0.50%）。"
        block_reasons.append("PRICE_IMPACT_TOO_HIGH")
    elif max_slippage_bps <= 0 or max_slippage_bps > MAX_SLIPPAGE_TOLERANCE_BPS:
        p3_pass = False
        p3_msg = f"滑点容忍度设置 {max_slippage_bps:.0f} bps 超出 MEV 防夹安全上限 {MAX_SLIPPAGE_TOLERANCE_BPS:.0f} bps（1.00%）。"
        block_reasons.append("SLIPPAGE_TOLERANCE_UNSAFE")
    elif max_slippage_bps < price_impact_bps:
        p3_pass = False
        p3_msg = f"滑点上限 {max_slippage_bps:.0f} bps 小于预估池冲击 {price_impact_bps:.1f} bps，链上交易必然 Revert 损失 Gas。"
        block_reasons.append("SLIPPAGE_BELOW_IMPACT")
    else:
        p3_pass = True
        p3_msg = f"预估 AMM 价格冲击 {price_impact_bps:.2f} bps，滑点保护上限 {max_slippage_bps:.0f} bps（防三明治攻击合规）。"
    checks.append(
        {
            "pillar": 3,
            "code": "PRICE_IMPACT_AND_SLIPPAGE",
            "name_zh": "AMM 价格冲击与防 MEV 滑点上限",
            "passed": p3_pass,
            "detail_zh": p3_msg,
        }
    )

    # ------------------------------------------------------------------
    # Pillar 4: Network Gas & Total Round-Trip Friction Budget
    # ------------------------------------------------------------------
    gas_usd = float(payload.get("gas_estimate_usd") if payload.get("gas_estimate_usd") is not None else CHAIN_GAS_ESTIMATE_USD.get(chain, 1.0))
    gas_pct = round((gas_usd / max(trade_notional_usd, 1e-9)) * 100.0, 3)
    active_tax_bps = buy_tax_bps if side == "BUY" else sell_tax_bps
    total_friction_bps = round(pool_fee_bps + price_impact_bps + active_tax_bps + (gas_pct * 100.0), 2)
    if gas_pct > MAX_GAS_NOTIONAL_PCT:
        p4_pass = False
        p4_msg = f"预估链上 Gas ${gas_usd:.2f} 占本金 {gas_pct:.2f}%（高于 {MAX_GAS_NOTIONAL_PCT:.1f}% 上限），小额损耗过高。"
        block_reasons.append("GAS_RATIO_TOO_HIGH")
    elif total_friction_bps > MAX_TOTAL_FRICTION_BPS:
        p4_pass = False
        p4_msg = f"单边综合摩擦成本 {total_friction_bps:.1f} bps（池费+冲击+税+Gas）超过上限 {MAX_TOTAL_FRICTION_BPS:.0f} bps。"
        block_reasons.append("TOTAL_FRICTION_TOO_HIGH")
    else:
        p4_pass = True
        p4_msg = f"预估 Gas ${gas_usd:.2f}（{gas_pct:.2f}%），单边综合摩擦 {total_friction_bps:.1f} bps（≤{MAX_TOTAL_FRICTION_BPS:.0f} bps）。"
    checks.append(
        {
            "pillar": 4,
            "code": "GAS_AND_FRICTION_BUDGET",
            "name_zh": "链上 Gas 占比与总交易摩擦预算",
            "passed": p4_pass,
            "detail_zh": p4_msg,
        }
    )

    # ------------------------------------------------------------------
    # Pillar 5: Honeypot, Transfer Tax, Freeze & Proxy Safety
    # ------------------------------------------------------------------
    if is_honeypot:
        p5_pass = False
        p5_msg = "检测到貔貅盘（Honeypot / 禁止卖出）特征，立即熔断拦截！"
        block_reasons.append("HONEYPOT_DETECTED")
    elif buy_tax_bps > MAX_TOKEN_TAX_BPS or sell_tax_bps > MAX_TOKEN_TAX_BPS:
        p5_pass = False
        p5_msg = f"代币买卖转账税过高（买 {buy_tax_bps:.0f} bps / 卖 {sell_tax_bps:.0f} bps > {MAX_TOKEN_TAX_BPS:.0f} bps 上限）。"
        block_reasons.append("EXCESSIVE_TRANSFER_TAX")
    elif has_freeze:
        p5_pass = False
        p5_msg = "合约保留任意地址拉黑/冻结权限（Blacklist / Freeze Authority），不满足去中心化自托管风控标准。"
        block_reasons.append("FREEZE_AUTHORITY_PRESENT")
    else:
        p5_pass = True
        if is_proxy and (not asset or asset["audit_status"] != "AUDITED"):
            p5_pass = False
            p5_msg = "未经权威审计的可升级代理合约（Upgradeable Proxy），存在逻辑替换风险。"
            block_reasons.append("UNAUDITED_UPGRADEABLE_PROXY")
        else:
            if is_proxy:
                warnings.append("该资产采用已审计代理合约架构（如官方原生稳定币），已记录治理披露。")
            p5_msg = f"非貔貅合约，买税 {buy_tax_bps:.0f} bps / 卖税 {sell_tax_bps:.0f} bps，无恶意冻结后门。"
    checks.append(
        {
            "pillar": 5,
            "code": "TOKEN_CONTRACT_SECURITY",
            "name_zh": "貔貅检测·买卖转账税·冻结权限扫描",
            "passed": p5_pass,
            "detail_zh": p5_msg,
        }
    )

    # ------------------------------------------------------------------
    # Pillar 6: Exact-Amount Allowance & Router Allowlist
    # ------------------------------------------------------------------
    if unlimited_allowance or allowance_usd > trade_notional_usd * 1.005:
        p6_pass = False
        p6_msg = "严禁无限额度授权（MAX_UINT256）或超额 Allowance！仅允许精确等于当笔交易金额的单次授权。"
        block_reasons.append("UNLIMITED_OR_EXCESS_ALLOWANCE_FORBIDDEN")
    elif not norm_router or norm_router not in allowed_routers:
        p6_pass = False
        p6_msg = f"目标路由合约 {router_in or 'EMPTY'} 不在已审计 DEX Router 白名单内，已拦截。"
        block_reasons.append("UNAPPROVED_DEX_ROUTER")
    else:
        p6_pass = True
        p6_msg = f"精确额度授权（${allowance_usd:,.2f}）+ 已审计路由 {norm_router[:10]}…，仅生成未签名交易意图。"
    checks.append(
        {
            "pillar": 6,
            "code": "EXACT_ALLOWANCE_AND_ROUTER",
            "name_zh": "精确额度授权与审计 Router 白名单",
            "passed": p6_pass,
            "detail_zh": p6_msg,
        }
    )

    allowed = len(block_reasons) == 0
    px = float(asset["price_usd"]) if (asset and float(asset.get("price_usd") or 0.0) > 0) else 1.0
    est_units = round(trade_notional_usd / px, 8)
    min_out_usd = round(trade_notional_usd * (1.0 - max_slippage_bps / 10_000.0), 4)

    return {
        "allowed": allowed,
        "verdict": "ALLOW_UNSIGNED_INTENT" if allowed else "BLOCKED_BY_ONCHAIN_RISK",
        "verdict_label_zh": "6 维链上风控通过 · 可导出未签名交易意图" if allowed else "链上风控硬拦截 · 禁止构造交易",
        "signing_mode": "UNSIGNED_INTENT_ONLY",
        "auto_broadcast": False,
        "private_key_touched": False,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "asset": asset,
        "composite_identity": {"chain": chain, "contract_address": contract_address},
        "metrics": {
            "side": side,
            "leverage": 1.0,
            "trade_notional_usd": round(trade_notional_usd, 2),
            "estimated_token_units": est_units,
            "pool_tvl_usd": round(pool_tvl, 2),
            "depth_2pct_usd": round(depth_2pct, 2),
            "pool_share_pct": round(pool_share_pct, 4),
            "price_impact_bps": price_impact_bps,
            "max_slippage_bps": max_slippage_bps,
            "gas_estimate_usd": round(gas_usd, 4),
            "gas_notional_pct": gas_pct,
            "total_friction_bps": total_friction_bps,
            "exact_allowance_usd": round(trade_notional_usd, 2),
            "min_amount_out_usd": min_out_usd,
        },
        "checks": checks,
        "block_reasons": block_reasons,
        "warnings": warnings,
        "unsigned_intent": (
            {
                "version": "qp-dex-intent-v1",
                "chain": chain,
                "chain_id": EVM_CHAINS.get(chain),
                "token_contract": contract_address,
                "router_contract": norm_router,
                "side": side,
                "leverage": 1.0,
                "exact_approval_notional_usd": round(trade_notional_usd, 2),
                "unlimited_approval": False,
                "max_slippage_bps": max_slippage_bps,
                "min_received_usd_equiv": min_out_usd,
                "execution_policy": "HUMAN_WALLET_SIGNATURE_REQUIRED",
            }
            if allowed
            else None
        ),
    }
