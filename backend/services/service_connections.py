"""Server-side encrypted service connection vault & free-tier quota guardrails (C02 / C03 / C06).

Security & Egress Rules:
- All secrets are encrypted at rest via AES-256-GCM (`CredentialVault.encrypt_aesgcm_dict`).
- Write-only browser contract: plaintext keys are NEVER returned in GET/PUT/POST responses.
- Custom URLs (e.g. LLM base_url) are validated against SSRF via `validate_outbound_url`.
- All outbound HTTP test probes delegate to approved provider/email/copilot modules so
  `scripts/check_data_egress.py` remains 100% green.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text

import database
from models.monitor import BackgroundJobRun
from models.service_connection import ProviderUsageCounter, ServiceConnection
from security.url_guard import validate_outbound_url
from trading.vault import CredentialVault, mask_credential_value

logger = logging.getLogger(__name__)

DEFAULT_OWNER_SCOPE = "cloud_owner"

PROVIDER_SPECS: Dict[str, Dict[str, Any]] = {
    "twelvedata": {
        "id": "twelvedata",
        "name": "Twelve Data",
        "subtitle": "行情数据",
        "category": "market",
        "requires_key": True,
        "daily_quota_limit": 800,
        "env_var": "TWELVEDATA_API_KEY",
        "placeholder": "填写 Twelve Data 免费 API Key",
        "description_zh": "美/港/A/加密 1h/4h/日线历史行情，免费层每日 800 次调用。",
    },
    "finnhub": {
        "id": "finnhub",
        "name": "Finnhub",
        "subtitle": "行情与财务",
        "category": "market",
        "requires_key": True,
        "daily_quota_limit": 3000,
        "env_var": "FINNHUB_API_KEY",
        "placeholder": "填写 Finnhub 免费 API Key",
        "description_zh": "美股报价、基本面与新闻补充，免费层每分钟 60 次调用。",
    },
    "crypto_public": {
        "id": "crypto_public",
        "name": "Binance / OKX",
        "subtitle": "加密行情",
        "category": "market",
        "requires_key": False,
        "daily_quota_limit": 10000,
        "env_var": "",
        "placeholder": "公共只读免密钥（可选填只读 Key）",
        "description_zh": "7×24 加密 1h/4h/日线闭合行情，默认免密钥直连公共端点。",
    },
    "llm": {
        "id": "llm",
        "name": "Gemini / OpenAI",
        "subtitle": "AI 分析",
        "category": "ai",
        "requires_key": True,
        "daily_quota_limit": 500,
        "env_var": "LLM_API_KEY",
        "placeholder": "填写 Gemini 或 OpenAI 兼容 API Key",
        "description_zh": "用于个股研报解读与策略辅助生成，未配置时自动保留规则引擎结论。",
    },
    "resend": {
        "id": "resend",
        "name": "Resend",
        "subtitle": "邮件推送",
        "category": "email",
        "requires_key": True,
        "daily_quota_limit": 100,
        "env_var": "RESEND_API_KEY",
        "placeholder": "填写 Resend API Key (re_...)",
        "description_zh": "每日 08:00 早报与正式信号提醒，免费层每日 100 封 / 每月 3000 封。",
    },
    "tradingview": {
        "id": "tradingview",
        "name": "TradingView",
        "subtitle": "信号接入",
        "category": "webhook",
        "requires_key": True,
        "daily_quota_limit": 1000,
        "env_var": "TRADINGVIEW_WEBHOOK_SECRET",
        "alt_env_vars": ("TV_WEBHOOK_SECRET",),
        "placeholder": "配置 Webhook 验签密钥",
        "description_zh": "接收 TradingView 外部告警 Webhook，经去重与规则校验后进入信号账本。",
    },
}

PROVIDER_ORDER: Tuple[str, ...] = (
    "twelvedata",
    "finnhub",
    "crypto_public",
    "llm",
    "resend",
    "tradingview",
)


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _compute_warn_level(used: int, limit: int) -> str:
    if limit <= 0:
        return "NORMAL"
    ratio = used / float(limit)
    if ratio >= 1.0:
        return "STOP_100"
    if ratio >= 0.95:
        return "CRITICAL_95"
    if ratio >= 0.85:
        return "THROTTLE_85"
    if ratio >= 0.70:
        return "WARN_70"
    return "NORMAL"


def _safe_parse_json(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _sanitize_public_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (cfg or {}).items():
        lk = str(k).lower()
        if any(s in lk for s in ("key", "secret", "token", "password", "passphrase")):
            continue
        out[str(k)] = v
    return out


_TABLES_ENSURED_ENGINE_ID: Optional[int] = None


def ensure_service_connection_tables() -> None:
    global _TABLES_ENSURED_ENGINE_ID
    eng = database.engine
    eid = id(eng)
    if _TABLES_ENSURED_ENGINE_ID == eid:
        return
    database.Base.metadata.create_all(
        bind=eng,
        tables=[ServiceConnection.__table__, ProviderUsageCounter.__table__],
        checkfirst=True,
    )
    _TABLES_ENSURED_ENGINE_ID = eid


def get_decrypted_provider_credentials(
    provider: str,
    owner_scope: str = DEFAULT_OWNER_SCOPE,
) -> Dict[str, str]:
    """Server-only helper returning decrypted credentials for cloud jobs/gateways."""
    prov = (provider or "").strip().lower()
    if prov not in PROVIDER_SPECS:
        return {}
    ensure_service_connection_tables()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == owner_scope, ServiceConnection.provider == prov)
            .first()
        )
        if row is not None and row.ciphertext:
            try:
                return CredentialVault().decrypt_dict(row.ciphertext)
            except Exception as exc:
                logger.warning("Failed to decrypt service_connection[%s]: %s", prov, exc)
    except Exception:
        pass
    finally:
        db.close()

    env_candidates = [PROVIDER_SPECS[prov].get("env_var") or "", *(PROVIDER_SPECS[prov].get("alt_env_vars") or ())]
    for env_var in env_candidates:
        if env_var:
            env_val = os.environ.get(env_var, "").strip()
            if env_val:
                return {"api_key": env_val}
    return {}


def get_provider_public_config(
    provider: str,
    owner_scope: str = DEFAULT_OWNER_SCOPE,
) -> Dict[str, Any]:
    """Return non-secret JSON configuration stored on a ServiceConnection row."""
    prov = (provider or "").strip().lower()
    if prov not in PROVIDER_SPECS:
        return {}
    ensure_service_connection_tables()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == owner_scope, ServiceConnection.provider == prov)
            .first()
        )
        return _sanitize_public_config(_safe_parse_json(row.config_json)) if row is not None else {}
    except Exception:
        return {}
    finally:
        db.close()


def record_provider_usage(provider: str, count: int = 1) -> Dict[str, Any]:
    """Increment daily quota counter and update circuit-breaker warn_level."""
    ensure_service_connection_tables()
    prov = (provider or "").strip().lower()
    spec = PROVIDER_SPECS.get(prov)
    limit = int(spec["daily_quota_limit"]) if spec else 1000
    wkey = _today_key()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ProviderUsageCounter)
            .filter(ProviderUsageCounter.provider == prov, ProviderUsageCounter.window_key == wkey)
            .first()
        )
        if row is None:
            row = ProviderUsageCounter(
                provider=prov,
                window_key=wkey,
                used_count=max(0, int(count)),
                quota_limit=limit,
            )
            db.add(row)
        else:
            row.used_count = max(0, int(row.used_count or 0) + int(count))
            row.quota_limit = limit
        row.warn_level = _compute_warn_level(int(row.used_count), limit)
        now_naive = _utc_now_naive()
        row.updated_at = now_naive
        conn_row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == DEFAULT_OWNER_SCOPE, ServiceConnection.provider == prov)
            .first()
        )
        if conn_row is not None:
            conn_row.last_used_at = now_naive
        db.commit()
        return {
            "provider": prov,
            "window_key": wkey,
            "used_count": int(row.used_count),
            "quota_limit": limit,
            "warn_level": row.warn_level,
        }
    except Exception as exc:
        db.rollback()
        logger.warning("record_provider_usage failed for %s: %s", prov, exc)
        # Q01: never report a fake zero usage. Accounting unavailable => caller must not spend.
        raise QuotaUnavailable(prov, "用量统计写入失败，无法确认是否超额") from exc
    finally:
        db.close()


class QuotaGuardError(RuntimeError):
    """Quota accounting could not prove a request is affordable.

    Callers MUST treat this as a hard block for billable / outbound calls (fail closed).
    """

    code = "QUOTA_GUARD_ERROR"

    def __init__(self, provider: str, reason_zh: str, *, level: str = "UNKNOWN"):
        super().__init__(f"{provider}: {reason_zh}")
        self.provider = provider
        self.reason_zh = reason_zh
        self.level = level


class QuotaExhausted(QuotaGuardError):
    """The requested amount would exceed the provider's daily quota or breaker level."""

    code = "QUOTA_EXHAUSTED"


class QuotaUnavailable(QuotaGuardError):
    """Quota accounting itself failed (DB down, schema missing, lock timeout)."""

    code = "QUOTA_UNAVAILABLE"


@dataclass
class QuotaReservation:
    """A pre-reserved slice of today's provider quota (Q01 atomic reservation)."""

    provider: str
    window_key: str
    amount: int
    used_count: int
    quota_limit: int
    warn_level: str
    priority: str = "normal"
    settled: bool = False
    refunded: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "window_key": self.window_key,
            "amount": self.amount,
            "used_count": self.used_count,
            "quota_limit": self.quota_limit,
            "warn_level": self.warn_level,
            "settled": self.settled,
            "refunded": self.refunded,
        }


# Single-statement reserve: both PostgreSQL 17 and SQLite (>=3.35) support
# INSERT ... ON CONFLICT DO UPDATE ... WHERE ... RETURNING, so the check and the
# increment cannot interleave with a concurrent request.
_RESERVE_SQL = text(
    """
    INSERT INTO provider_usage_counters
        (provider, window_key, used_count, quota_limit, warn_level, updated_at)
    VALUES (:provider, :window_key, :amount, :quota_limit, :warn_level, :now)
    ON CONFLICT (provider, window_key) DO UPDATE
    SET used_count = provider_usage_counters.used_count + :amount,
        quota_limit = :quota_limit,
        updated_at = :now
    WHERE provider_usage_counters.used_count + :amount <= :quota_limit
    RETURNING used_count
    """
)

_RELEASE_SQL = text(
    """
    UPDATE provider_usage_counters
    SET used_count = CASE WHEN used_count >= :amount THEN used_count - :amount ELSE 0 END,
        updated_at = :now
    WHERE provider = :provider AND window_key = :window_key
    RETURNING used_count
    """
)


def _quota_level_blocks(warn_level: str, priority: str) -> bool:
    """Breaker policy for THIS reservation.

    STOP_100 is enforced by the SQL hard cap itself: the reservation that consumes the
    last unit is allowed, the next one finds no affordable row and is rejected. So the
    usable daily quota stays exactly `daily_quota_limit` instead of silently losing one.
    """
    if warn_level == "CRITICAL_95" and priority not in ("critical", "core"):
        return True
    if warn_level == "THROTTLE_85" and priority == "background":
        return True
    return False


def reserve_provider_usage(provider: str, count: int = 1, priority: str = "normal") -> QuotaReservation:
    """Atomically reserve `count` units of today's provider quota BEFORE the billable call.

    Raises `QuotaExhausted` when the reservation would breach the limit or the breaker
    level for this priority, and `QuotaUnavailable` when accounting cannot be read or
    written. Both mean "do not call the provider".
    """
    ensure_service_connection_tables()
    prov = (provider or "").strip().lower()
    spec = PROVIDER_SPECS.get(prov)
    limit = int(spec["daily_quota_limit"]) if spec else 1000
    amount = max(1, int(count or 1))
    if amount > limit:
        # The INSERT branch has no WHERE clause, so an oversized single reservation must be
        # rejected before it runs (a caller passing count=limit+1 would otherwise bypass the cap).
        raise QuotaExhausted(prov, f"单次预留 {amount} 超过日额度 {limit}", level="STOP_100")
    wkey = _today_key()
    now = _utc_now_naive()
    db = database.SessionLocal()
    try:
        row = db.execute(
            _RESERVE_SQL,
            {
                "provider": prov,
                "window_key": wkey,
                "amount": amount,
                "quota_limit": limit,
                "warn_level": _compute_warn_level(amount, limit),
                "now": now,
            },
        ).first()
        if row is None:
            db.rollback()
            current = db.execute(
                text(
                    "SELECT used_count, quota_limit FROM provider_usage_counters "
                    "WHERE provider = :provider AND window_key = :window_key"
                ),
                {"provider": prov, "window_key": wkey},
            ).first()
            used_now = int(current[0]) if current is not None else limit
            raise QuotaExhausted(
                prov,
                f"今日额度不足（已用 {used_now}/{limit}，本次需要 {amount}）",
                level="STOP_100",
            )
        used = int(row[0])
        warn_level = _compute_warn_level(used, limit)
        db.execute(
            text(
                "UPDATE provider_usage_counters SET warn_level = :warn_level "
                "WHERE provider = :provider AND window_key = :window_key"
            ),
            {"warn_level": warn_level, "provider": prov, "window_key": wkey},
        )
        conn_row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == DEFAULT_OWNER_SCOPE, ServiceConnection.provider == prov)
            .first()
        )
        if conn_row is not None:
            conn_row.last_used_at = now
        db.commit()
        if _quota_level_blocks(warn_level, priority):
            # Reserved above the policy line: give the units back and refuse the call.
            release_provider_usage(
                QuotaReservation(prov, wkey, amount, used, limit, warn_level, priority)
            )
            raise QuotaExhausted(
                prov,
                f"额度熔断（{warn_level}）不允许 {priority} 级调用",
                level=warn_level,
            )
        return QuotaReservation(prov, wkey, amount, used, limit, warn_level, priority)
    except QuotaGuardError:
        try:
            db.rollback()
        except Exception:
            pass
        raise
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("reserve_provider_usage failed for %s: %s", prov, exc)
        raise QuotaUnavailable(prov, "用量统计不可用，已阻止本次计费调用") from exc
    finally:
        db.close()


def release_provider_usage(reservation: QuotaReservation) -> bool:
    """Refund a reservation whose billable call definitely did not happen."""
    if reservation is None or reservation.settled or reservation.refunded:
        return False
    db = database.SessionLocal()
    try:
        db.execute(
            _RELEASE_SQL,
            {
                "amount": reservation.amount,
                "now": _utc_now_naive(),
                "provider": reservation.provider,
                "window_key": reservation.window_key,
            },
        )
        row = db.execute(
            text(
                "SELECT used_count FROM provider_usage_counters "
                "WHERE provider = :provider AND window_key = :window_key"
            ),
            {"provider": reservation.provider, "window_key": reservation.window_key},
        ).first()
        if row is not None:
            db.execute(
                text(
                    "UPDATE provider_usage_counters SET warn_level = :warn_level "
                    "WHERE provider = :provider AND window_key = :window_key"
                ),
                {
                    "warn_level": _compute_warn_level(int(row[0]), reservation.quota_limit),
                    "provider": reservation.provider,
                    "window_key": reservation.window_key,
                },
            )
        db.commit()
        reservation.refunded = True
        return True
    except Exception as exc:
        db.rollback()
        logger.warning("release_provider_usage failed for %s: %s", reservation.provider, exc)
        return False
    finally:
        db.close()


def settle_provider_usage(reservation: QuotaReservation, *, refund: bool = False) -> Dict[str, Any]:
    """Finalize a reservation. `refund=True` only when the call provably never happened."""
    if reservation is None:
        raise QuotaUnavailable("unknown", "缺少额度预留凭据，拒绝结算")
    if refund:
        release_provider_usage(reservation)
    reservation.settled = True
    return reservation.to_dict()


def check_provider_quota(provider: str, priority: str = "normal") -> Tuple[bool, str]:
    """Read-only quota preview (UI & guidance). Accounting failure is reported as UNKNOWN, never NORMAL."""
    """Quota circuit breaker (70% warn, 85% pause non-core, 95% core-only, 100% stop)."""
    ensure_service_connection_tables()
    prov = (provider or "").strip().lower()
    wkey = _today_key()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ProviderUsageCounter)
            .filter(ProviderUsageCounter.provider == prov, ProviderUsageCounter.window_key == wkey)
            .first()
        )
        if row is None:
            return True, "NORMAL"
        lvl = row.warn_level or _compute_warn_level(int(row.used_count or 0), int(row.quota_limit or 1000))
        if lvl == "STOP_100":
            return False, "STOP_100"
        if lvl == "CRITICAL_95" and priority not in ("critical", "core"):
            return False, "CRITICAL_95"
        if lvl == "THROTTLE_85" and priority == "background":
            return False, "THROTTLE_85"
        return True, lvl
    except Exception as exc:
        # Q01: a quota read failure must never be reported as "free quota available".
        logger.warning("check_provider_quota failed for %s: %s", prov, exc)
        return False, "UNKNOWN"
    finally:
        db.close()


def list_service_connections(owner_scope: str = DEFAULT_OWNER_SCOPE) -> Dict[str, Any]:
    """Return desensitized connection states and quota meters (NEVER returns raw secrets)."""
    ensure_service_connection_tables()
    db = database.SessionLocal()
    wkey = _today_key()
    try:
        rows = {
            r.provider: r
            for r in db.query(ServiceConnection).filter(ServiceConnection.owner_scope == owner_scope).all()
        }
        usage_rows = {
            u.provider: u
            for u in db.query(ProviderUsageCounter).filter(ProviderUsageCounter.window_key == wkey).all()
        }
        today_jobs = (
            db.query(BackgroundJobRun)
            .filter(BackgroundJobRun.started_at >= datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None))
            .count()
        )
    except Exception as exc:
        logger.warning("list_service_connections DB query failed: %s", exc)
        rows = {}
        usage_rows = {}
        today_jobs = 0
    finally:
        db.close()

    items: List[Dict[str, Any]] = []
    market_used = 0
    market_limit = 0
    market_connected = False
    email_used = 0
    email_limit = 100
    email_connected = False

    for pid in PROVIDER_ORDER:
        spec = PROVIDER_SPECS[pid]
        row = rows.get(pid)
        u_row = usage_rows.get(pid)
        env_candidates = [spec.get("env_var") or "", *(spec.get("alt_env_vars") or ())]
        has_env = any(bool(ev and os.environ.get(ev, "").strip()) for ev in env_candidates)
        has_db_secret = bool(row and row.ciphertext)
        configured = has_db_secret or has_env or (not spec["requires_key"])

        if row is not None:
            st = row.status or ("CONFIGURED" if configured else "UNCONFIGURED")
            masked = row.masked_hint or ("环境变量已配置" if has_env else ("免密钥就绪" if not spec["requires_key"] else None))
            cfg = _sanitize_public_config(_safe_parse_json(row.config_json))
            last_verified = row.last_verified_at.isoformat() + "Z" if row.last_verified_at else None
            last_used = row.last_used_at.isoformat() + "Z" if row.last_used_at else None
            last_error = row.last_error
        else:
            st = "CONFIGURED" if has_env else ("READY" if not spec["requires_key"] else "UNCONFIGURED")
            masked = "环境变量已配置" if has_env else ("免密钥公共接口" if not spec["requires_key"] else None)
            cfg = {}
            last_verified = None
            last_used = None
            last_error = None

        used = int(u_row.used_count) if u_row else 0
        limit = int(u_row.quota_limit) if u_row else int(spec["daily_quota_limit"])
        warn_level = u_row.warn_level if u_row else _compute_warn_level(used, limit)

        if spec["category"] == "market" and configured:
            market_connected = True
            market_used += used
            market_limit += limit
        if pid == "resend" and configured:
            email_connected = True
            email_used = used
            email_limit = limit

        items.append(
            {
                "provider": pid,
                "name": spec["name"],
                "subtitle": spec["subtitle"],
                "category": spec["category"],
                "requires_key": spec["requires_key"],
                "configured": configured,
                "source": "vault" if has_db_secret else ("env" if has_env else ("public" if not spec["requires_key"] else "none")),
                "status": st,
                "masked_hint": masked,
                "config": cfg,
                "placeholder": spec["placeholder"],
                "description_zh": spec["description_zh"],
                "last_verified_at": last_verified,
                "last_used_at": last_used,
                "last_error": last_error,
                "usage": {
                    "window_key": wkey,
                    "used_count": used,
                    "quota_limit": limit,
                    "warn_level": warn_level,
                },
            }
        )

    return {
        "owner_scope": owner_scope,
        "encryption_active": True,
        "providers": items,
        "quota_summary": {
            "window_key": wkey,
            "market_requests": {
                "label": "行情请求",
                "connected": market_connected,
                "used": market_used,
                "limit": market_limit or 800,
                "warn_level": _compute_warn_level(market_used, market_limit or 800),
            },
            "email_deliveries": {
                "label": "邮件发送",
                "connected": email_connected,
                "used": email_used,
                "limit": email_limit,
                "warn_level": _compute_warn_level(email_used, email_limit),
            },
            "compute_jobs": {
                "label": "计算任务",
                "connected": True,
                "used": today_jobs,
                "limit": 200,
                "warn_level": _compute_warn_level(today_jobs, 200),
            },
        },
    }


def save_service_connection(
    provider: str,
    *,
    api_key: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    owner_scope: str = DEFAULT_OWNER_SCOPE,
) -> Dict[str, Any]:
    prov = (provider or "").strip().lower()
    if prov not in PROVIDER_SPECS:
        raise ValueError(f"Unsupported provider: {provider}")

    clean_cfg = _sanitize_public_config(config or {})
    if clean_cfg.get("base_url"):
        # Strict SSRF guard against localhost/private/link-local/Fake-IP metadata endpoints
        validate_outbound_url(str(clean_cfg["base_url"]), purpose=f"{prov}_base_url")

    clean_key = (api_key or "").strip()
    ensure_service_connection_tables()
    vault = CredentialVault()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == owner_scope, ServiceConnection.provider == prov)
            .first()
        )
        if row is None:
            row = ServiceConnection(owner_scope=owner_scope, provider=prov)
            db.add(row)

        existing_cfg = _safe_parse_json(row.config_json)
        merged_cfg = {**existing_cfg, **clean_cfg}
        row.config_json = json.dumps(merged_cfg, ensure_ascii=False)

        if clean_key:
            row.ciphertext = vault.encrypt_aesgcm_dict({"api_key": clean_key})
            row.masked_hint = mask_credential_value(clean_key)
            row.status = "CONFIGURED"
            row.last_error = None
        elif not PROVIDER_SPECS[prov]["requires_key"]:
            row.status = "READY"
            row.masked_hint = row.masked_hint or "免密钥公共接口"

        row.updated_at = _utc_now_naive()
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    if prov == "finnhub":
        try:
            from data_gateway.openbb_providers import reset_finnhub_pool

            reset_finnhub_pool()
        except Exception:
            pass

    return next(p for p in list_service_connections(owner_scope)["providers"] if p["provider"] == prov)


def delete_service_connection(
    provider: str,
    owner_scope: str = DEFAULT_OWNER_SCOPE,
) -> Dict[str, Any]:
    prov = (provider or "").strip().lower()
    if prov not in PROVIDER_SPECS:
        raise ValueError(f"Unsupported provider: {provider}")
    ensure_service_connection_tables()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == owner_scope, ServiceConnection.provider == prov)
            .first()
        )
        if row is not None:
            row.ciphertext = None
            row.masked_hint = None
            row.status = "UNCONFIGURED" if PROVIDER_SPECS[prov]["requires_key"] else "READY"
            row.last_error = None
            row.updated_at = _utc_now_naive()
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    if prov == "finnhub":
        try:
            from data_gateway.openbb_providers import reset_finnhub_pool

            reset_finnhub_pool()
        except Exception:
            pass
    return next(p for p in list_service_connections(owner_scope)["providers"] if p["provider"] == prov)


def test_service_connection(
    provider: str,
    *,
    api_key_override: Optional[str] = None,
    owner_scope: str = DEFAULT_OWNER_SCOPE,
) -> Dict[str, Any]:
    """Run real provider connectivity test delegating HTTP calls to approved modules."""
    prov = (provider or "").strip().lower()
    if prov not in PROVIDER_SPECS:
        raise ValueError(f"Unsupported provider: {provider}")

    creds = get_decrypted_provider_credentials(prov, owner_scope=owner_scope)
    key = (api_key_override or creds.get("api_key") or "").strip()
    result: Dict[str, Any]

    # Q01: a connectivity test is a real billable HTTP call. Reserve first or refuse.
    metered = prov in ("twelvedata", "finnhub", "crypto_public")
    reservation: Optional[QuotaReservation] = None
    if metered:
        try:
            reservation = reserve_provider_usage(prov, 1, priority="core")
        except QuotaGuardError as exc:
            return {
                "ok": False,
                "status": "QUOTA_BLOCKED",
                "message": f"免费额度守卫拒绝本次连接测试：{exc.reason_zh}",
                "provider": prov,
            }

    try:
        if prov == "twelvedata":
            from data_gateway.commercial_providers import test_twelvedata_connection

            result = test_twelvedata_connection(key)
        elif prov == "finnhub":
            from data_gateway.commercial_providers import test_finnhub_connection

            result = test_finnhub_connection(key)
        elif prov == "crypto_public":
            from data_gateway.commercial_providers import test_crypto_public_connection

            result = test_crypto_public_connection()
        elif prov == "resend":
            if not key:
                result = {"ok": False, "status": "UNCONFIGURED", "message": "未配置 Resend API Key"}
            elif not key.startswith("re_"):
                result = {"ok": False, "status": "INVALID_KEY", "message": "Resend API Key 格式应以 re_ 开头"}
            else:
                result = {"ok": True, "status": "CONFIGURED", "message": "密钥格式已校验；实际发件将在您填写授权收件邮箱并触发测试发送时验证回执"}
        elif prov == "llm":
            if not key:
                result = {"ok": False, "status": "UNCONFIGURED", "message": "未配置 Gemini / OpenAI API Key"}
            else:
                result = {"ok": True, "status": "CONFIGURED", "message": "AI 密钥已加密保存在云端（可在研报/策略辅助中调用验证）"}
        elif prov == "tradingview":
            if not key or len(key) < 8:
                result = {"ok": False, "status": "UNCONFIGURED", "message": "请配置至少 8 位的 TradingView Webhook 验签密钥"}
            else:
                result = {"ok": True, "status": "VERIFIED", "message": "TradingView Webhook 验签密钥已就绪（接入端点 /api/webhooks/tradingview）"}
        else:
            result = {"ok": False, "status": "ERROR", "message": "未知服务商"}
    except Exception as exc:
        result = {"ok": False, "status": "ERROR", "message": str(exc)[:180]}

    if reservation is not None:
        try:
            # The HTTP call happened regardless of the verdict, so the unit stays consumed.
            settle_provider_usage(reservation)
        except Exception:
            pass

    db = database.SessionLocal()
    try:
        row = (
            db.query(ServiceConnection)
            .filter(ServiceConnection.owner_scope == owner_scope, ServiceConnection.provider == prov)
            .first()
        )
        if row is None:
            row = ServiceConnection(owner_scope=owner_scope, provider=prov)
            db.add(row)
        row.status = str(result.get("status") or ("VERIFIED" if result.get("ok") else "ERROR"))
        if result.get("ok"):
            row.last_verified_at = _utc_now_naive()
            row.last_error = None
        else:
            row.last_error = str(result.get("message") or "")[:250]
        row.updated_at = _utc_now_naive()
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()

    return {
        "provider": prov,
        "ok": bool(result.get("ok")),
        "status": result.get("status"),
        "message": result.get("message"),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
