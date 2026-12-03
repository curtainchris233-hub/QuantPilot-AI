"""Autonomous Shadow / Virtual-Paper Autopilot Engine (V5.5).

Makes QuantPilot AI default out-of-the-box to **zero-real-money Autonomous Shadow Testing**
(`VIRTUAL_PAPER`), with live real-money broker execution strictly locked/off by default:

1. Idempotently seeds a curated, orthogonal 3-strategy **Shadow Alpha Fleet** into
   `EngineStrategyVersion` + `EngineDeployment` (local DB only, <20ms, zero network I/O on boot).
2. Runs full closed-bar causal推演 (`step_deployment`) across all active virtual-paper deployments,
   queueing & filling realistic `NEXT_OPEN` virtual orders under four-market rules, updating the
   Strategy Health Guardian, and backfilling 1D/5D/20D posterior win rates.
3. Dispatches plain-Chinese **Trade Opportunity Alert Emails** via **Resend API-Key first**
   whenever new `ENTRY` / `INCREASE` / `REDUCE` / `EXIT` / `RISK_STOP` opportunities appear.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import database
from engine.deployments.deployment_runner import (
    list_formal_signals_ledger,
    serialize_deployment,
    serialize_formal_signal,
    step_deployment,
)
from engine.dsl_compiler import compile_strategy_dsl
from engine.opportunity_mailer import dispatch_opportunity_alert_emails, send_test_opportunity_email
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualValuation,
)
from sentinel.email_providers import email_config_public, resolve_alert_recipients

logger = logging.getLogger(__name__)


DEFAULT_SHADOW_FLEET: List[Dict[str, Any]] = [
    {
        "template_id": "autopilot_us_core_trend_v1",
        "version_tag": "v1.0-shadow",
        "name_zh": "美股龙头趋势回踩轮动（自动影子盘）",
        "summary_plain_zh": "在美股高流动性核心龙头中，筛选站稳 50 日均线且未过热的标的，配合大盘牛熊保护伞与单票 ATR 移动止盈止损每周自动调仓（配比 25%）。",
        "universe_ref": "pool:US",
        "benchmark_symbol": "QQQ",
        "initial_capital": 125000.0,
        "max_allowed_dd_pct": 15.0,
        "dsl": {
            "name_zh": "美股龙头趋势回踩轮动（自动影子盘）",
            "summary_plain_zh": "美股核心龙头趋势+低波风险平价周频轮动（Top 5）",
            "universe": "pool:US",
            "benchmark_symbol": "QQQ",
            "filter": "close > sma_50 and rsi_14 < 76 and volume_ratio_5_20 >= 0.7",
            "order_by": "0.50 * rank(ret_20d) + 0.30 * rank(ret_60d) - 0.20 * rank(volatility_20d)",
            "top_n": 5,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
        },
        "verdict_summary_zh": "美股主力影子策略（25% 仓位权重）：闭合日线次日开盘撮合 + 大盘弱势降仓 + 单票 ATR 止损止盈。",
    },
    {
        "template_id": "autopilot_ai_semi_vanguard_v1",
        "version_tag": "v1.0-shadow",
        "name_zh": "AI 算力与半导体强势先锋（自动影子盘）",
        "summary_plain_zh": "聚焦全球半导体与算力核心龙头，捕捉 20 日均线之上的主升动量核心，盈利拉开后自动启动移动止盈锁利（配比 25%）。",
        "universe_ref": "theme:semiconductor",
        "benchmark_symbol": "QQQ",
        "initial_capital": 125000.0,
        "max_allowed_dd_pct": 18.0,
        "dsl": {
            "name_zh": "AI 算力与半导体强势先锋（自动影子盘）",
            "summary_plain_zh": "半导体与晶圆设备强势动量周频先锋（Top 4）",
            "universe": "theme:semiconductor",
            "benchmark_symbol": "QQQ",
            "filter": "close > sma_20 and rsi_14 < 78",
            "order_by": "0.60 * rank(ret_20d) + 0.40 * rank(ret_60d)",
            "top_n": 4,
            "rebalance": "weekly",
            "weight_scheme": "score_weighted",
        },
        "verdict_summary_zh": "美股/全球算力进攻影子策略（25% 仓位权重）：主升浪精选 + 18% 回撤熔断红线 + 移动止盈。",
    },
    {
        "template_id": "autopilot_hk_tech_core_v1",
        "version_tag": "v1.0-shadow",
        "name_zh": "港股科技与核心龙头双核（自动影子盘）",
        "summary_plain_zh": "覆盖恒生科技与港股高流动性龙头（整手与印花税真实计费），在大盘企稳期捕捉港股主升修复波段（配比 15%）。",
        "universe_ref": "pool:HK",
        "benchmark_symbol": "2800.HK",
        "initial_capital": 585000.0,
        "max_allowed_dd_pct": 15.0,
        "dsl": {
            "name_zh": "港股科技与核心龙头双核（自动影子盘）",
            "summary_plain_zh": "港股重点龙头趋势与低波优选（Top 3）",
            "universe": "pool:HK",
            "benchmark_symbol": "2800.HK",
            "filter": "close > sma_20 and rsi_14 < 75",
            "order_by": "0.55 * rank(ret_20d) + 0.25 * rank(ret_60d) - 0.20 * rank(volatility_20d)",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
        },
        "verdict_summary_zh": "港股核心影子策略（HK$585k ≈ $75k，15% 权重）：真实港股整手与印花税计费 + 2800.HK 牛熊保护伞。",
    },
    {
        "template_id": "autopilot_cn_bluechip_shield_v1",
        "version_tag": "v1.0-shadow",
        "name_zh": "A 股核心蓝筹趋势稳健（自动影子盘）",
        "summary_plain_zh": "精选沪深高流动性行业龙头与宽基 ETF（严格遵循 T+1 与 100 股整手规则），趋势向上吃波段、弱势握现金（配比 15%）。",
        "universe_ref": "pool:CN",
        "benchmark_symbol": "510300.SH",
        "initial_capital": 540000.0,
        "max_allowed_dd_pct": 12.0,
        "dsl": {
            "name_zh": "A 股核心蓝筹趋势稳健（自动影子盘）",
            "summary_plain_zh": "沪深核心龙头趋势低波周频精选（Top 3）",
            "universe": "pool:CN",
            "benchmark_symbol": "510300.SH",
            "filter": "close > sma_20 and rsi_14 < 74",
            "order_by": "0.50 * rank(ret_20d) + 0.30 * rank(ret_60d) - 0.20 * rank(volatility_20d)",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
        },
        "verdict_summary_zh": "A 股稳健影子策略（¥540k ≈ $75k，15% 权重）：严格 A 股 T+1 / 涨跌停规则 + 510300.SH 牛熊保护伞。",
    },
    {
        "template_id": "autopilot_crypto_trend_7x24_v1",
        "version_tag": "v1.0-shadow",
        "name_zh": "主流加密现货趋势动量（自动影子盘）",
        "summary_plain_zh": "7×24 跟踪 BTC / ETH / SOL 等主流加密现货，站上均线捕捉右侧波段，跌破 BTC 长期趋势自动半仓避险（配比 20%）。",
        "universe_ref": "pool:CRYPTO",
        "benchmark_symbol": "BTC-USDT",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 20.0,
        "dsl": {
            "name_zh": "主流加密现货趋势动量（自动影子盘）",
            "summary_plain_zh": "主流加密现货右侧趋势轮动（Top 2）",
            "universe": "pool:CRYPTO",
            "benchmark_symbol": "BTC-USDT",
            "filter": "close > sma_20 and rsi_14 < 80",
            "order_by": "0.65 * rank(ret_20d) + 0.35 * rank(ret_60d)",
            "top_n": 2,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
        },
        "verdict_summary_zh": "加密现货影子策略（$100k，20% 权重）：7×24 现货无杠杆右侧趋势 + 单币 ATR 硬止损与移动止盈。",
    },
]


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


_FLEET_SEED_LOCK = threading.Lock()
_PG_FLEET_ADVISORY_LOCK_KEY = 705501


def _acquire_pg_fleet_advisory_lock(db: Any) -> None:
    try:
        bind = db.get_bind()
        if bind is not None and getattr(bind.dialect, "name", "") == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_FLEET_ADVISORY_LOCK_KEY})
    except Exception:
        pass


def dedupe_default_shadow_fleet(*, dry_run: bool = False) -> Dict[str, Any]:
    """Archive duplicate unarchived default-autopilot shadow strategy versions & deployments, keeping the earliest primary row."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    archived_versions: List[int] = []
    archived_deployments: List[int] = []
    try:
        _acquire_pg_fleet_advisory_lock(db)
        seen_tpl: Dict[str, int] = {}
        autopilot_version_ids: set[int] = set()
        active_versions = (
            db.query(EngineStrategyVersion)
            .filter(
                EngineStrategyVersion.is_archived.is_(False),
                EngineStrategyVersion.template_id.like("autopilot_%"),
            )
            .order_by(EngineStrategyVersion.id.asc())
            .all()
        )
        dup_version_ids: set[int] = set()
        for ver in active_versions:
            tpl = str(ver.template_id or "").strip()
            if not tpl:
                continue
            autopilot_version_ids.add(int(ver.id))
            if tpl in seen_tpl:
                archived_versions.append(int(ver.id))
                dup_version_ids.add(int(ver.id))
                if not dry_run:
                    ver.is_archived = True
            else:
                seen_tpl[tpl] = int(ver.id)

        seen_autopilot_dep: Dict[tuple[int, str], int] = {}
        seen_named_dep: Dict[tuple[int, str, str], int] = {}
        active_deps = (
            db.query(EngineDeployment)
            .filter(EngineDeployment.is_archived == False)  # noqa: E712
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        for dep in active_deps:
            vid = int(dep.version_id)
            mode = str(dep.mode or "VIRTUAL_PAPER")
            name_zh = str(dep.name_zh or "")
            is_dup = False
            if vid in dup_version_ids:
                is_dup = True
            elif vid in autopilot_version_ids:
                ap_key = (vid, mode)
                if ap_key in seen_autopilot_dep:
                    is_dup = True
                else:
                    seen_autopilot_dep[ap_key] = int(dep.id)
            else:
                named_key = (vid, mode, name_zh)
                if named_key in seen_named_dep:
                    is_dup = True
                else:
                    seen_named_dep[named_key] = int(dep.id)

            if is_dup:
                archived_deployments.append(int(dep.id))
                if not dry_run:
                    dep.is_archived = True
                    dep.status = "STOPPED"

        if not dry_run and (archived_versions or archived_deployments):
            db.commit()
        return {
            "dry_run": dry_run,
            "archived_version_ids": archived_versions,
            "archived_deployment_ids": archived_deployments,
            "archived_versions_count": len(archived_versions),
            "archived_deployments_count": len(archived_deployments),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_default_shadow_fleet() -> Dict[str, Any]:
    """Atomically & idempotently ensure the default Virtual-Paper shadow strategies & deployments exist.

    Uses a 1-query fast-path when all default templates already have active deployments, and falls back to
    process lock + PostgreSQL `pg_advisory_xact_lock` + DB partial unique indexes so concurrent serverless
    cold starts NEVER create duplicate strategy rows (DATA-01).
    """
    database.ensure_engine_tables()
    expected_templates = {spec["template_id"] for spec in DEFAULT_SHADOW_FLEET}
    with _FLEET_SEED_LOCK:
        db = database.SessionLocal()
        created_versions = 0
        created_deployments = 0
        deployment_ids: List[int] = []
        try:
            existing_rows = (
                db.query(EngineStrategyVersion.template_id, EngineDeployment.id)
                .join(EngineDeployment, EngineDeployment.version_id == EngineStrategyVersion.id)
                .filter(
                    EngineStrategyVersion.is_archived.is_(False),
                    EngineStrategyVersion.template_id.in_(expected_templates),
                    EngineDeployment.mode == "VIRTUAL_PAPER",
                    EngineDeployment.is_archived.is_(False),
                )
                .order_by(EngineDeployment.id.asc())
                .all()
            )
            seen_templates: dict[str, int] = {}
            for tpl_id, dep_id in existing_rows:
                key = str(tpl_id or "")
                if key and key not in seen_templates:
                    seen_templates[key] = int(dep_id)
            if expected_templates.issubset(seen_templates.keys()):
                return {
                    "created_versions": 0,
                    "created_deployments": 0,
                    "deployment_ids": [seen_templates[spec["template_id"]] for spec in DEFAULT_SHADOW_FLEET],
                    "fleet_size": len(DEFAULT_SHADOW_FLEET),
                }

            _acquire_pg_fleet_advisory_lock(db)
            for spec in DEFAULT_SHADOW_FLEET:
                tpl_id = spec["template_id"]
                dsl_json = json.dumps(spec["dsl"], ensure_ascii=False, sort_keys=True)
                compiled = compile_strategy_dsl(dsl_json)

                ver = (
                    db.query(EngineStrategyVersion)
                    .filter(
                        EngineStrategyVersion.template_id == tpl_id,
                        EngineStrategyVersion.is_archived.is_(False),
                    )
                    .order_by(EngineStrategyVersion.id.asc())
                    .first()
                )
                if ver is None:
                    try:
                        with db.begin_nested():
                            ver = EngineStrategyVersion(
                                template_id=tpl_id,
                                version_tag=spec["version_tag"],
                                name_zh=spec["name_zh"],
                                kind="dsl_cross_section",
                                universe_ref=spec["universe_ref"],
                                benchmark_symbol=spec["benchmark_symbol"],
                                code_hash=compiled.code_hash,
                                source_code_snapshot=dsl_json,
                                params_json=json.dumps(
                                    {
                                        "top_n": spec["dsl"]["top_n"],
                                        "rebalance": spec["dsl"]["rebalance"],
                                        "weight_scheme": spec["dsl"]["weight_scheme"],
                                    },
                                    ensure_ascii=False,
                                    sort_keys=True,
                                ),
                                verdict="PASS",
                                verdict_summary_zh=spec["verdict_summary_zh"],
                                lifecycle_status="PAPER",
                                note_zh=spec["summary_plain_zh"],
                                is_archived=False,
                            )
                            db.add(ver)
                            db.flush()
                            created_versions += 1
                    except IntegrityError:
                        ver = (
                            db.query(EngineStrategyVersion)
                            .filter(
                                EngineStrategyVersion.template_id == tpl_id,
                                EngineStrategyVersion.is_archived.is_(False),
                            )
                            .order_by(EngineStrategyVersion.id.asc())
                            .first()
                        )
                if ver is None:
                    continue

                dep = (
                    db.query(EngineDeployment)
                    .filter(
                        EngineDeployment.version_id == ver.id,
                        EngineDeployment.mode == "VIRTUAL_PAPER",
                        EngineDeployment.is_archived.is_(False),
                    )
                    .order_by(EngineDeployment.id.asc())
                    .first()
                )
                if dep is None:
                    init_cap = float(spec["initial_capital"])
                    try:
                        with db.begin_nested():
                            dep = EngineDeployment(
                                name_zh=spec["name_zh"],
                                version_id=ver.id,
                                mode="VIRTUAL_PAPER",
                                universe_ref=spec["universe_ref"],
                                benchmark_symbol=spec["benchmark_symbol"],
                                timeframe="1d",
                                initial_capital=init_cap,
                                cash=init_cap,
                                current_equity=init_cap,
                                peak_equity=init_cap,
                                max_drawdown_pct=0.0,
                                max_allowed_dd_pct=float(spec["max_allowed_dd_pct"]),
                                realistic_costs=True,
                                status="RUNNING",
                                guardian_state="HEALTHY",
                                guardian_reason_zh="自动影子盘默认已启动，等待最新闭合日线推演并自动记账模拟单。",
                                last_watermark_date=None,
                                last_summary_zh="默认自动影子虚拟盘已就绪，等待定时巡检或管理员触发更新。",
                                is_archived=False,
                            )
                            db.add(dep)
                            db.flush()
                            created_deployments += 1
                    except IntegrityError:
                        dep = (
                            db.query(EngineDeployment)
                            .filter(
                                EngineDeployment.version_id == ver.id,
                                EngineDeployment.mode == "VIRTUAL_PAPER",
                                EngineDeployment.is_archived.is_(False),
                            )
                            .order_by(EngineDeployment.id.asc())
                            .first()
                        )
                if dep is not None:
                    deployment_ids.append(int(dep.id))

            if created_versions or created_deployments:
                db.commit()
            return {
                "ensured": True,
                "created_versions": created_versions,
                "created_deployments": created_deployments,
                "default_deployment_ids": deployment_ids,
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def _infer_deployment_currency(universe_ref: Optional[str], benchmark_symbol: Optional[str]) -> str:
    u = str(universe_ref or "").strip().lower()
    b = str(benchmark_symbol or "").strip().upper()
    if u == "pool:cn" or b.endswith((".SH", ".SZ", ".BJ", ".SS")):
        return "CNY"
    if u == "pool:hk" or b.endswith(".HK"):
        return "HKD"
    return "USD"


def _fast_fx_rates_to_usd_and_cny() -> Dict[str, Any]:
    """Non-blocking FX rates with explicit source & timestamp provenance (DATA-02)."""
    usd_cny = 7.20
    hkd_usd = 0.128205  # 1 / 7.80 -> HK$585,000 == $75,000.00
    fx_source = "fallback_reference_anchor"
    fx_updated_at: Optional[str] = None
    try:
        from services import fx_rates as _fx_mod

        mem = getattr(_fx_mod, "_FX_CACHE", None)
        if isinstance(mem, dict) and isinstance(mem.get("rates_vs_usd"), dict):
            r_map = mem["rates_vs_usd"]
            if r_map.get("CNY") and float(r_map["CNY"]) > 1.0:
                usd_cny = float(r_map["CNY"])
                fx_source = str(mem.get("source") or "cached_live_fx")
                fx_updated_at = mem.get("fetched_at_utc") or _iso_utc(datetime.now(timezone.utc))
            if r_map.get("HKD") and float(r_map["HKD"]) > 1.0:
                hkd_usd = 1.0 / float(r_map["HKD"])
    except Exception:
        pass
    return {
        "USD_TO_USD": 1.0,
        "CNY_TO_USD": 1.0 / max(usd_cny, 1e-6),
        "HKD_TO_USD": hkd_usd,
        "USD_CNY": round(usd_cny, 4),
        "fx_source": fx_source,
        "fx_updated_at": fx_updated_at,
    }


def _compute_merged_portfolio_max_drawdown_pct(
    db: Any,
    deps: Sequence[EngineDeployment],
    fx: Mapping[str, Any],
) -> Optional[float]:
    """Compute true combined portfolio max drawdown across same-currency/same-timestamp merged equity curves (DATA-02).

    Returns `None` honestly when fewer than 2 valuation dates exist rather than fabricating or conflating
    with single-strategy `worst_drawdown_pct`.
    """
    if not deps:
        return None
    dep_ids = [int(d.id) for d in deps]
    to_usd_by_dep: Dict[int, float] = {}
    last_eq_usd: Dict[int, float] = {}
    for d in deps:
        ccy = _infer_deployment_currency(d.universe_ref, d.benchmark_symbol)
        rate = float(fx.get(f"{ccy}_TO_USD", 1.0))
        to_usd_by_dep[int(d.id)] = rate
        last_eq_usd[int(d.id)] = float(d.initial_capital or 0.0) * rate

    vals = (
        db.query(EngineVirtualValuation)
        .filter(EngineVirtualValuation.deployment_id.in_(dep_ids))
        .order_by(EngineVirtualValuation.bar_date.asc(), EngineVirtualValuation.id.asc())
        .all()
    )
    if not vals:
        return None

    by_date: Dict[str, Dict[int, float]] = {}
    for v in vals:
        dt = str(v.bar_date or "").strip()
        if not dt:
            continue
        by_date.setdefault(dt, {})[int(v.deployment_id)] = float(v.equity or 0.0) * to_usd_by_dep.get(
            int(v.deployment_id), 1.0
        )

    dates = sorted(by_date.keys())
    if len(dates) < 2:
        return None

    peak_total = sum(last_eq_usd.values())
    max_dd = 0.0
    for dt in dates:
        for dep_id, eq_usd in by_date[dt].items():
            last_eq_usd[dep_id] = eq_usd
        total_eq = sum(last_eq_usd.values())
        if total_eq > peak_total:
            peak_total = total_eq
        if peak_total > 0:
            dd_pct = max(0.0, ((peak_total - total_eq) / peak_total) * 100.0)
            if dd_pct > max_dd:
                max_dd = dd_pct
    return round(max_dd, 2)


def _build_email_status_summary() -> Dict[str, Any]:
    meta = email_config_public()
    recips = resolve_alert_recipients()
    has_recips = len(recips) > 0
    ready = bool(meta.get("configured") and has_recips)
    key_source = str(meta.get("key_source") or "NONE")
    if ready and meta.get("provider") == "resend":
        src_tag = "环境变量" if key_source == "ENV" else "安全密文库"
        status_zh = f"邮件外发已就绪（{src_tag} · 交易机会与风控提醒自动推送）"
        delivery_stage = "READY"
    elif ready:
        status_zh = "邮件外发已就绪（已配置收件邮箱与发信服务）"
        delivery_stage = "READY"
    elif meta.get("configured") and not has_recips:
        status_zh = "已检测到发信密钥，但尚未配置收件邮箱（当前仅站内生成）"
        delivery_stage = "NOT_CONFIGURED"
    else:
        status_zh = "当前为站内生成模式，未配置邮件外发（管理员登录后可配置）"
        delivery_stage = "NOT_CONFIGURED"
    return {
        "provider": meta.get("provider"),
        "configured": bool(meta.get("configured")),
        "ready_to_send": ready,
        "delivery_stage": delivery_stage,
        "resend_priority": bool(meta.get("resend_priority")),
        "key_source": key_source,
        "env_key_locked": bool(meta.get("env_key_locked")),
        "requires_email_verification_to_modify": bool(meta.get("requires_email_verification_to_modify")),
        "priority_label_zh": meta.get("priority_label_zh"),
        "sender_masked": meta.get("sender_masked"),
        "using_default_resend_from": bool(meta.get("using_default_resend_from")),
        "sandbox_sender": bool(meta.get("sandbox_sender")),
        "sandbox_note_zh": meta.get("sandbox_note_zh"),
        "recipients_masked": meta.get("default_recipients_masked") or [],
        "recipient_count": len(recips),
        "status_plain_zh": status_zh,
    }


def get_shadow_autopilot_status(*, ensure_fleet: bool = True) -> Dict[str, Any]:
    """Return complete plain-Chinese cockpit state for the Autonomous Shadow Autopilot."""
    if ensure_fleet:
        try:
            ensure_default_shadow_fleet()
        except Exception as exc:
            logger.warning("Default shadow fleet bootstrap skipped: %s", exc)

    fx = _fast_fx_rates_to_usd_and_cny()
    usd_cny = float(fx["USD_CNY"])

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        deps = (
            db.query(EngineDeployment)
            .filter(EngineDeployment.is_archived == False)  # noqa: E712
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        ver_ids = list({d.version_id for d in deps})
        vers = (
            {v.id: v for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
            if ver_ids
            else {}
        )
        dep_items: List[Dict[str, Any]] = []
        total_init_usd = 0.0
        total_eq_usd = 0.0

        for d in deps:
            ser = serialize_deployment(d, vers.get(d.version_id))
            ccy = _infer_deployment_currency(d.universe_ref, d.benchmark_symbol)
            to_usd = float(fx.get(f"{ccy}_TO_USD", 1.0))
            init_local = float(d.initial_capital or 0.0)
            eq_local = float(d.current_equity or 0.0)
            ser["account_currency"] = ccy
            ser["equity_usd"] = round(eq_local * to_usd, 2)
            ser["equity_cny"] = round(eq_local * to_usd * usd_cny, 2)
            dep_items.append(ser)
            total_init_usd += init_local * to_usd
            total_eq_usd += eq_local * to_usd

        total_pnl_usd = total_eq_usd - total_init_usd
        total_ret_pct = ((total_eq_usd / total_init_usd) - 1.0) * 100.0 if total_init_usd > 0 else 0.0
        total_init_cny = total_init_usd * usd_cny
        total_eq_cny = total_eq_usd * usd_cny
        total_pnl_cny = total_pnl_usd * usd_cny

        worst_dd = max((float(d.max_drawdown_pct or 0.0) for d in deps), default=0.0)
        portfolio_dd = _compute_merged_portfolio_max_drawdown_pct(db, deps, fx)
        total_trades = sum(int(d.total_virtual_trades or 0) for d in deps)
        running_cnt = sum(1 for d in deps if d.status == "RUNNING")
        paused_cnt = sum(1 for d in deps if d.status != "RUNNING")
        guardian_alerts = sum(1 for d in deps if d.guardian_state in ("WATCH", "PAUSED_BY_GUARDIAN"))
        latest_eval_dt = max((d.last_evaluated_at for d in deps if d.last_evaluated_at is not None), default=None)
        latest_watermark = max((d.last_watermark_date for d in deps if d.last_watermark_date), default=None)

        rejected_orders_count = (
            db.query(EngineFormalSignal)
            .filter(EngineFormalSignal.execution_status == "VIRTUAL_REJECTED")
            .count()
        )
        filled_orders_count = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.status == "FILLED")
            .count()
        )

        recent_orders_rows = (
            db.query(EngineVirtualOrder)
            .order_by(EngineVirtualOrder.id.desc())
            .limit(15)
            .all()
        )
        dep_name_map = {d.id: d.name_zh for d in deps}
        recent_orders = [
            {
                "id": o.id,
                "order_uid": o.order_uid,
                "deployment_id": o.deployment_id,
                "deployment_name_zh": dep_name_map.get(o.deployment_id, f"模拟策略 #{o.deployment_id}"),
                "symbol": o.symbol,
                "market": o.market,
                "side": o.side,
                "signal_bar_date": o.signal_bar_date,
                "filled_bar_date": o.filled_bar_date,
                "target_weight_pct": round(float(o.target_weight_pct or 0.0), 2),
                "filled_qty": round(float(o.filled_qty or 0.0), 4),
                "reference_close_price": round(float(o.reference_close_price or 0.0), 4),
                "fill_price": round(float(o.fill_price), 4) if o.fill_price is not None else None,
                "notional": round(float(o.notional or 0.0), 2),
                "realized_pnl": round(float(o.realized_pnl), 2) if o.realized_pnl is not None else None,
                "status": o.status,
                "reason_zh": o.reason_zh,
            }
            for o in recent_orders_rows
        ]
    finally:
        db.close()

    ledger = list_formal_signals_ledger(classification="ALL", opportunity_status="ALL", limit=20)
    formal_cnt = int(ledger.get("formal_active_count", 0))
    research_cnt = int(ledger.get("research_active_count", 0))
    active_cnt = formal_cnt + research_cnt
    email_status = _build_email_status_summary()

    dd_phrase = (
        f"组合最大回撤 -{portfolio_dd:.1f}%（单策略最深回撤 -{worst_dd:.1f}%）"
        if portfolio_dd is not None
        else f"单策略最深回撤 -{worst_dd:.1f}%"
    )
    if total_trades > 0:
        headline = (
            f"模拟交易（影子盘）已运行 {running_cnt}/{len(dep_items)} 套跨市场策略，"
            f"折合总资产 ${total_eq_usd:,.0f}（约 ¥{total_eq_cny:,.0f}，累计收益 {total_ret_pct:+.2f}%，{dd_phrase}），"
            f"累计模拟成交 {total_trades} 笔，正式策略信号 {formal_cnt} 条、研究观察 {research_cnt} 条、风控拦截 {rejected_orders_count} 条。实盘通道保持安全锁定。"
        )
    else:
        headline = (
            f"已就绪 {running_cnt} 套跨市场模拟策略（总折合 ${total_init_usd:,.0f} / ¥{total_init_cny:,.0f}），"
            "内置大盘弱势减仓保护与单票波动止损止盈；管理员可手动推演或由后台定时自动更新。"
        )

    return {
        "autopilot_enabled": True,
        "default_execution_mode": "VIRTUAL_PAPER",
        "live_trading_locked": True,
        "live_trading_note_zh": "当前系统默认运行虚拟模拟交易（影子盘，零真金风险），真实资金券商通道严格锁定；公开研究数据无需登录即可浏览。",
        "fleet_count": len(dep_items),
        "running_count": running_cnt,
        "paused_count": paused_cnt,
        "guardian_alert_count": guardian_alerts,
        "usd_cny_rate": usd_cny,
        "fx_source": fx["fx_source"],
        "fx_updated_at": fx["fx_updated_at"],
        "total_initial_capital": round(total_init_usd, 2),
        "total_equity": round(total_eq_usd, 2),
        "total_pnl": round(total_pnl_usd, 2),
        "total_initial_capital_cny": round(total_init_cny, 2),
        "total_equity_cny": round(total_eq_cny, 2),
        "total_pnl_cny": round(total_pnl_cny, 2),
        "total_return_pct": round(total_ret_pct, 2),
        "worst_drawdown_pct": round(worst_dd, 2),
        "portfolio_max_drawdown_pct": portfolio_dd,
        "total_virtual_trades": total_trades,
        "active_opportunities_count": active_cnt,
        "formal_active_count": formal_cnt,
        "research_active_count": research_cnt,
        "rejected_orders_count": rejected_orders_count,
        "filled_orders_count": filled_orders_count,
        "latest_watermark_date": latest_watermark,
        "last_evaluated_at": _iso_utc(latest_eval_dt),
        "posterior_stats": ledger.get("posterior_stats") or {},
        "email_status": email_status,
        "headline_plain_zh": headline,
        "deployments": dep_items,
        "recent_signals": (ledger.get("items") or [])[:12],
        "recent_orders": recent_orders,
    }


def run_shadow_autopilot_cycle(
    *,
    lookback_bars: int = 15,
    dispatch_email: bool = True,
    force_email_resend: bool = False,
    override_recipients: Any = None,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    include_legacy_shadow: bool = True,
) -> Dict[str, Any]:
    """Execute one full causal shadow autopilot cycle across all active virtual-paper deployments."""
    ensure_res = ensure_default_shadow_fleet()

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        deps = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.is_archived.is_(False),
                EngineDeployment.status.in_(("RUNNING", "DATA_BLOCKED")),
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        dep_ids = [int(d.id) for d in deps]
    finally:
        db.close()

    per_deployment: List[Dict[str, Any]] = []
    emitted_signal_dicts: List[Dict[str, Any]] = []
    total_processed_bars = 0
    total_new_signals = 0
    total_filled_orders = 0
    errors: List[Dict[str, Any]] = []

    for dep_id in dep_ids:
        try:
            res = step_deployment(
                dep_id,
                bars_by_symbol=bars_by_symbol_override,
                lookback_bars=max(1, min(int(lookback_bars or 15), 60)),
                enforce_freshness=False,
            )
            dep_obj = res.get("deployment") or {}
            per_deployment.append(
                {
                    "deployment_id": dep_id,
                    "name_zh": dep_obj.get("name_zh"),
                    "processed_bars": int(res.get("processed_bars") or 0),
                    "already_up_to_date": bool(res.get("already_up_to_date")),
                    "data_blocked": bool(res.get("data_blocked")),
                    "new_signals_count": int(res.get("new_signals_count") or 0),
                    "filled_virtual_orders": int(res.get("filled_virtual_orders") or 0),
                    "summary_plain_zh": res.get("summary_plain_zh"),
                }
            )
            total_processed_bars += int(res.get("processed_bars") or 0)
            total_new_signals += int(res.get("new_signals_count") or 0)
            total_filled_orders += int(res.get("filled_virtual_orders") or 0)
            for sig in res.get("new_signals") or []:
                if sig.get("id") is not None:
                    emitted_signal_dicts.append({**sig, "_dep_meta": dep_obj})
        except Exception as exc:
            logger.warning("Shadow autopilot step skipped for deployment %s: %s", dep_id, exc)
            errors.append({"deployment_id": dep_id, "error": str(exc)[:240]})

    legacy_shadow_result: Optional[Dict[str, Any]] = None
    if include_legacy_shadow and bars_by_symbol_override is None:
        try:
            from trading.shadow_engine import step_all_running_shadow_sessions

            legacy_shadow_result = step_all_running_shadow_sessions(force_refresh=False)
        except Exception as exc:
            logger.debug("Legacy shadow session step skipped: %s", exc)

    status_after = get_shadow_autopilot_status(ensure_fleet=False)

    # High-conviction instant email filter (V7.0 anti-spam rule):
    # Always send RISK_STOP / EXIT / REDUCE risk & profit-locking alerts;
    # for ENTRY / INCREASE, send if strategy guardian is healthy (dd < 85% of budget) or multi-strategy consensus!
    bull_sym_counts: Dict[str, int] = {}
    for s in emitted_signal_dicts:
        if str(s.get("action") or "").upper() in ("ENTRY", "INCREASE"):
            sym_u = str(s.get("symbol") or "").upper()
            bull_sym_counts[sym_u] = bull_sym_counts.get(sym_u, 0) + 1

    filtered_sig_ids: List[int] = []
    for s in emitted_signal_dicts:
        sid = int(s["id"])
        act = str(s.get("action") or "").upper()
        dep_m = s.get("_dep_meta") or {}
        g_state = str(dep_m.get("guardian_state") or "HEALTHY").upper()
        cur_dd = float(dep_m.get("max_drawdown_pct") or 0.0)
        lim_dd = max(1.0, float(dep_m.get("max_allowed_dd_pct") or 15.0))
        sym_u = str(s.get("symbol") or "").upper()
        if act in ("RISK_STOP", "EXIT", "REDUCE"):
            filtered_sig_ids.append(sid)
        elif g_state != "PAUSED_BY_GUARDIAN" and (cur_dd <= 0.85 * lim_dd or bull_sym_counts.get(sym_u, 0) >= 2):
            filtered_sig_ids.append(sid)

    email_delivery: Dict[str, Any]
    if dispatch_email:
        target_sig_ids = list(filtered_sig_ids)
        if not target_sig_ids and force_email_resend:
            target_sig_ids = [
                int(s["id"])
                for s in (status_after.get("recent_signals") or [])[:6]
                if s.get("id") is not None and s.get("opportunity_status") in ("NEW", "ACTIVE")
            ]
        email_delivery = dispatch_opportunity_alert_emails(
            target_sig_ids,
            fleet_summary=status_after,
            force_resend=force_email_resend,
            override_recipients=override_recipients,
        )
        if email_delivery.get("attempted"):
            status_after = get_shadow_autopilot_status(ensure_fleet=False)
    else:
        email_delivery = {
            "attempted": False,
            "status": "SKIPPED_BY_OPTION",
            "signals_count": len(filtered_sig_ids),
            "message_plain_zh": "本次推演已按参数关闭邮件外发。",
        }

    if total_new_signals > 0 or total_filled_orders > 0:
        summary_zh = (
            f"自动影子盘推演完成：扫描 {len(dep_ids)} 套策略，推进 {total_processed_bars} 个交易日，"
            f"新增交易机会 {total_new_signals} 条，完成模拟盘次日开盘成交 {total_filled_orders} 笔。"
            f"{email_delivery.get('message_plain_zh') or ''}"
        )
    elif errors and len(errors) == len(dep_ids):
        summary_zh = f"行情拉取受限，{len(errors)} 套影子盘本次未能获取最新闭合日线，请稍后重试。"
    else:
        summary_zh = (
            f"全部 {len(dep_ids)} 套自动影子盘已对齐至最新闭合行情（水位 {status_after.get('latest_watermark_date') or '等待中'}），"
            "无重复下单或重复告警。"
        )

    return {
        "ok": len(errors) < max(1, len(dep_ids)),
        "ensured_fleet": ensure_res,
        "deployments_scanned": len(dep_ids),
        "total_processed_bars": total_processed_bars,
        "total_new_signals": total_new_signals,
        "total_filled_orders": total_filled_orders,
        "per_deployment": per_deployment,
        "errors": errors,
        "legacy_shadow": legacy_shadow_result,
        "email_delivery": email_delivery,
        "summary_plain_zh": summary_zh,
        "status": status_after,
    }


def trigger_test_opportunity_email(
    *,
    to: Any = None,
    enforce_daily_limit: bool = True,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Send a plain-Chinese test trade opportunity alert email with live fleet stats (daily-limited & audited)."""
    fleet = get_shadow_autopilot_status(ensure_fleet=False)
    return send_test_opportunity_email(
        to=to,
        fleet_summary=fleet,
        enforce_daily_limit=enforce_daily_limit,
        actor=actor,
    )
