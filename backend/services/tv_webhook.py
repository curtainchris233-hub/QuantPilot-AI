"""TradingView Pine v6 Two-Way Webhook Receiver & 3-Gate Audit Service (`v3.8` PR-B).

Provides a zero-bypass reverse bridge from TradingView Alerts into QuantPilot AI:
1. Constant-time `hmac.compare_digest` verification on JSON body `webhook_secret`
   (backed by `settings.TRADINGVIEW_WEBHOOK_SECRET` or Fernet-encrypted `AppSetting`,
   because TradingView Webhook UI cannot send custom HTTP headers).
2. Cross-market TradingView ticker normalization (`NASDAQ:NVDA` -> `NVDA`,
   `HKEX:700` -> `0700.HK`, `SSE:600519` -> `600519.SH`, `BINANCE:BTCUSDT` -> `BTC-USDT`).
3. Idempotent deduplication on `<date>:<symbol>:<interval>:<signal_type>:<bar_bucket>`.
4. Deterministic 3-Gate cascade:
   `TradePlanGenerator` -> `RiskGuard` -> `ai_veto` -> `18-Law Gate (trade_laws.py)`.
5. Strict Human-Confirmation Red Line: external webhooks NEVER trigger blind live or
   paper market fills — qualifying (`GO` / `GO_SMALLER`) signals produce a reviewable
   `TradePlan`, a `PENDING_CONFIRM` order approval draft, and a `SignalLedger` entry.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from config import settings
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import Base, SessionLocal, _schema_lock, engine, ensure_trading_tables
from decision.plan_generator import TradePlanGenerator
from models.setting import AppSetting
from scoring.fusion import ScoreFusionEngine
from services.fx_rates import cross_rate, get_units_per_usd_snapshot, infer_native_currency
from services.signal_ledger import record_signal_event
from trading.ai_veto import evaluate_trade_veto
from trading.brokers.base import OrderRequest
from trading.quantizer import quantize_order_price, quantize_order_quantity
from trading.risk_guard import RiskGuard
from trading.trade_laws import combine_verdicts, evaluate_symbol_trade_laws
from trading.vault import mask_credential_value, vault

logger = logging.getLogger(__name__)

TV_WEBHOOK_SETTING_KEY = "tv_webhook_bridge_config"

_CRYPTO_VENUES = frozenset(
    {"BINANCE", "OKX", "BYBIT", "COINBASE", "KRAKEN", "BITSTAMP", "KUCOIN", "GATEIO", "HTX", "CRYPTO"}
)
_HK_VENUES = frozenset({"HKEX", "SEHK", "HKG", "HK"})
_SH_VENUES = frozenset({"SSE", "SHSE", "SH", "SS"})
_SZ_VENUES = frozenset({"SZSE", "SZ"})
_BJ_VENUES = frozenset({"BSE", "BJ"})
_US_VENUES = frozenset({"NASDAQ", "NYSE", "AMEX", "ARCA", "NYSEARCA", "BATS", "CBOE", "OTC", "US"})


class WebhookAuthError(Exception):
    """Raised when TradingView webhook authentication is unconfigured or invalid."""

    def __init__(self, *, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class TradingViewWebhookEvent(Base):
    """Persisted audit trail for incoming TradingView Pine v6 webhook alerts."""

    __tablename__ = "tv_webhook_events"

    id = Column(Integer, primary_key=True, index=True)
    dedupe_key = Column(String(160), unique=True, index=True, nullable=False)
    raw_symbol = Column(String(48), nullable=False)
    canonical_symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(24), nullable=False, default="us_equity")
    interval = Column(String(16), nullable=False, default="1d")
    signal_type = Column(String(48), nullable=False, default="PINE_ENTRY_BREAKOUT")
    direction = Column(String(16), nullable=False, default="LONG")

    trigger_price = Column(Float, nullable=False)
    stop_loss_price = Column(Float, nullable=True)
    target_1_price = Column(Float, nullable=True)
    target_2_price = Column(Float, nullable=True)

    verdict = Column(String(24), index=True, nullable=False)  # GO | GO_SMALLER | NO_GO
    status = Column(String(32), nullable=False)  # PENDING_CONFIRM | BLOCKED_BY_GATE
    execution_policy = Column(String(32), nullable=False, default="HUMAN_CONFIRM_REQUIRED")
    auto_executed = Column(Boolean, nullable=False, default=False)
    source_mode = Column(String(24), nullable=False, default="EXTERNAL_WEBHOOK")

    execution_order_id = Column(Integer, nullable=True)
    ledger_entry_id = Column(Integer, nullable=True)

    blocking_reasons_json = Column(Text, nullable=True)
    risk_guard_json = Column(Text, nullable=True)
    veto_json = Column(Text, nullable=True)
    laws_json = Column(Text, nullable=True)
    trade_plan_json = Column(Text, nullable=True)

    note = Column(String(255), nullable=True)
    # S3-C2: bounded raw payload + bar_time clock-skew audit + explicit order-ref status.
    raw_payload_json = Column(Text, nullable=True)
    raw_payload_sha256 = Column(String(64), nullable=True, index=True)
    bar_time_utc = Column(String(64), nullable=True)
    bar_time_skew_seconds = Column(Float, nullable=True)
    execution_order_ref_status = Column(String(32), nullable=True)
    received_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), index=True)


_tv_tables_ready_engine_id: Optional[int] = None


def ensure_tv_webhook_tables(target_engine=None) -> None:
    """Idempotently create `tv_webhook_events` and `app_settings` tables."""
    global _tv_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _tv_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _tv_tables_ready_engine_id == id(eng):
            return
        Base.metadata.create_all(
            bind=eng,
            tables=[TradingViewWebhookEvent.__table__, AppSetting.__table__],
        )
        try:
            from sqlalchemy import inspect as sa_inspect, text as sa_text

            insp = sa_inspect(eng)
            if "tv_webhook_events" in insp.get_table_names():
                cols = {c["name"] for c in insp.get_columns("tv_webhook_events")}
                additive = {
                    "raw_payload_json": "TEXT",
                    "raw_payload_sha256": "VARCHAR(64)",
                    "bar_time_utc": "VARCHAR(64)",
                    "bar_time_skew_seconds": "FLOAT",
                    "execution_order_ref_status": "VARCHAR(32)",
                }
                missing = {name: ddl for name, ddl in additive.items() if name not in cols}
                if missing:
                    with eng.begin() as conn:
                        for name, ddl in missing.items():
                            conn.execute(sa_text(f"ALTER TABLE tv_webhook_events ADD COLUMN {name} {ddl}"))
        except Exception:  # pragma: no cover - additive migration must not break ingest
            logger.warning("tv_webhook_events additive migration skipped", exc_info=True)
        if target_engine is None:
            _tv_tables_ready_engine_id = id(eng)


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _parse_json_safe(raw: Optional[str], fallback: Any = None) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


# ---------------------------------------------------------------------------
# Fernet-Encrypted Secret Resolution & Management
# ---------------------------------------------------------------------------


def _load_saved_secret_record() -> Dict[str, Any]:
    ensure_tv_webhook_tables()
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=TV_WEBHOOK_SETTING_KEY).first()
        if not row or not row.value_json:
            return {}
        parsed = json.loads(row.value_json)
        if not isinstance(parsed, dict):
            return {}
        cipher = str(parsed.get("ciphertext") or "").strip()
        secret_plain = ""
        if cipher:
            dec = vault.decrypt_dict(cipher)
            secret_plain = str(dec.get("webhook_secret") or "").strip()
        return {
            "secret": secret_plain,
            "updated_at": parsed.get("updated_at"),
        }
    except Exception as exc:
        logger.warning("Could not read saved TradingView webhook secret: %s", type(exc).__name__)
        return {}
    finally:
        db.close()


def resolve_webhook_secret() -> Tuple[str, str, Optional[str]]:
    """Return `(secret, source, updated_at)` where source is `'vault' | 'saved' | 'env' | 'none'`."""
    try:
        from services.service_connections import get_decrypted_provider_credentials

        vault_sec = str(get_decrypted_provider_credentials("tradingview").get("api_key") or "").strip()
        if vault_sec:
            return vault_sec, "vault", None
    except Exception:
        pass
    saved = _load_saved_secret_record()
    if saved.get("secret"):
        return str(saved["secret"]), "saved", saved.get("updated_at")
    env_sec = (
        os.environ.get("TRADINGVIEW_WEBHOOK_SECRET")
        or os.environ.get("TV_WEBHOOK_SECRET")
        or settings.TRADINGVIEW_WEBHOOK_SECRET
        or ""
    ).strip()
    if env_sec:
        return env_sec, "env", None
    return "", "none", saved.get("updated_at")


def get_webhook_bridge_status() -> Dict[str, Any]:
    """Return strictly non-secret bridge configuration metadata."""
    sec, source, updated_at = resolve_webhook_secret()
    return {
        "configured": bool(sec),
        "secret_source": source,
        "secret_masked": mask_credential_value(sec),
        "endpoint_path": "/api/qp/signals/webhook/tradingview",
        "direct_backend_path": "/api/signals/webhook/tradingview",
        "human_confirm_enforced": True,
        "updated_at": updated_at,
    }


def save_or_rotate_webhook_secret(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Save, rotate, or clear the Fernet-encrypted TradingView webhook secret.

    Raw stored secrets are NEVER returned on read endpoints. Only when `auto_generate=True`
    creates a brand-new random token does the creation response include `generated_secret_once`
    so the administrator can copy it into TradingView Alert settings a single time.
    """
    ensure_tv_webhook_tables()
    clear = bool(payload.get("clear"))
    auto_gen = bool(payload.get("auto_generate"))
    raw_in = str(payload.get("webhook_secret") or "").strip()

    generated_once: Optional[str] = None
    if clear:
        target_secret = ""
    elif auto_gen:
        target_secret = f"qp_tv_{secrets.token_urlsafe(24)}"
        generated_once = target_secret
    else:
        if len(raw_in) < 12:
            raise ValueError("Webhook 密钥长度至少需 12 位字符（或点击「一键生成高强度密钥」）。")
        if len(raw_in) > 128:
            raise ValueError("Webhook 密钥长度不可超过 128 位字符。")
        target_secret = raw_in

    now_iso = datetime.now(timezone.utc).isoformat()
    ciphertext = vault.encrypt_dict({"webhook_secret": target_secret}) if target_secret else ""
    record = {"ciphertext": ciphertext, "updated_at": now_iso}

    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=TV_WEBHOOK_SETTING_KEY).first()
        serialized = json.dumps(record, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=TV_WEBHOOK_SETTING_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    status = get_webhook_bridge_status()
    if generated_once:
        status["generated_secret_once"] = generated_once
    return status


# ---------------------------------------------------------------------------
# Cross-Market TradingView Ticker Normalization
# ---------------------------------------------------------------------------


def normalize_tradingview_symbol(raw_symbol: str) -> Dict[str, str]:
    """Normalize TradingView `EXCHANGE:TICKER` or compact crypto tickers into canonical QuantPilot symbols.

    Examples:
      - `NASDAQ:NVDA` -> `NVDA` (`us_equity`)
      - `NYSE:BRK.B`  -> `BRK.B` (`us_equity`)
      - `HKEX:700`    -> `0700.HK` (`hk_equity`)
      - `SSE:600519`  -> `600519.SH` (`a_share`)
      - `SZSE:300750` -> `300750.SZ` (`a_share`)
      - `BINANCE:BTCUSDT` -> `BTC-USDT` (`crypto`)
    """
    if not isinstance(raw_symbol, str):
        raise InvalidSymbolError("标的代码必须为字符串。")
    cleaned = raw_symbol.strip().upper()
    if not cleaned:
        raise InvalidSymbolError("缺少标的代码（symbol）。")
    if any(ord(ch) < 32 or (127 <= ord(ch) <= 160) for ch in cleaned):
        raise InvalidSymbolError("标的代码包含非法控制字符。")

    venue = ""
    ticker = cleaned
    if ":" in cleaned:
        parts = cleaned.split(":", 1)
        venue = parts[0].strip()
        ticker = parts[1].strip()

    # Strip TradingView perpetual/continuous suffixes if present (e.g. BTCUSDT.P -> BTCUSDT)
    if ticker.endswith(".P") and (venue in _CRYPTO_VENUES or ticker[:-2].endswith(("USDT", "USDC"))):
        ticker = ticker[:-2]
    ticker = ticker.replace("/", "-")

    # 1. Hong Kong Exchange prefix (`HKEX:700` -> `0700.HK`)
    if venue in _HK_VENUES:
        hk_base = ticker[:-3] if ticker.endswith(".HK") else ticker
        if hk_base.isdigit() and 1 <= len(hk_base) <= 5:
            return resolve_symbol_identity(f"{int(hk_base):04d}.HK")

    # 2. Mainland China A-Share prefixes (`SSE:600519`, `SZSE:300750`, `BSE:830799`)
    if venue in _SH_VENUES and re.fullmatch(r"\d{6}", ticker):
        return resolve_symbol_identity(f"{ticker}.SH")
    if venue in _SZ_VENUES and re.fullmatch(r"\d{6}", ticker):
        return resolve_symbol_identity(f"{ticker}.SZ")
    if venue in _BJ_VENUES and re.fullmatch(r"\d{6}", ticker):
        return resolve_symbol_identity(f"{ticker}.BJ")

    # 3. Crypto venues or compact USDT/USDC spot tickers (`BINANCE:BTCUSDT`, `BTCUSDT`, `COINBASE:BTCUSD`)
    if venue in _CRYPTO_VENUES or (
        "-" not in ticker and ticker.endswith(("USDT", "USDC")) and len(ticker) >= 6
    ):
        if "-" in ticker and ticker.endswith(("-USDT", "-USDC")):
            return resolve_symbol_identity(ticker)
        for quote_ccy in ("USDT", "USDC"):
            if ticker.endswith(quote_ccy) and len(ticker) > len(quote_ccy):
                base_ccy = ticker[: -len(quote_ccy)]
                return resolve_symbol_identity(f"{base_ccy}-{quote_ccy}")
        if venue in _CRYPTO_VENUES and ticker.endswith("USD") and len(ticker) > 3:
            base_ccy = ticker[:-3]
            return resolve_symbol_identity(f"{base_ccy}-USDT")

    # 4. US venues or standard canonical symbols (`NASDAQ:NVDA`, `NVDA`, `0700.HK`, `600519.SH`, `BTC-USDT`)
    if venue in _US_VENUES or not venue:
        return resolve_symbol_identity(ticker)

    # Fallback: try ticker without unknown exchange prefix (e.g. `BATS:AAPL` or `TVC:VIX`)
    if ticker == "VIX" and venue in ("CBOE", "TVC"):
        return resolve_symbol_identity("^VIX")
    return resolve_symbol_identity(ticker)


def _normalize_interval(raw_interval: Any) -> str:
    s = str(raw_interval or "1d").strip()
    if not s:
        return "1d"
    # TradingView `timeframe.period` uses "D", "1D", "W", "60", "240", "15"
    upper = s.upper()
    mapping = {
        "D": "1d",
        "1D": "1d",
        "W": "1wk",
        "1W": "1wk",
        "1WK": "1wk",
        "240": "4h",
        "4H": "4h",
        "60": "1h",
        "1H": "1h",
        "30": "30m",
        "15": "15m",
        "5": "5m",
    }
    return mapping.get(upper, s.lower()[:12])


# ---------------------------------------------------------------------------
# Event Serialization & Listing
# ---------------------------------------------------------------------------


def reconcile_webhook_order_refs(*, apply: bool = True) -> Dict[str, Any]:
    """S3-C2: clear dangling execution_order_id on historical events and record the reason.

    Never deletes an event; only nulls an unresolvable reference and stamps
    `execution_order_ref_status="ORDER_NOT_FOUND"`.
    """
    ensure_tv_webhook_tables()
    from models.trading import ExecutionOrder

    db = SessionLocal()
    try:
        rows = db.query(TradingViewWebhookEvent).all()
        cleared = 0
        valid = 0
        no_order = 0
        for row in rows:
            if row.execution_order_id is None:
                if not row.execution_order_ref_status:
                    row.execution_order_ref_status = "NO_ORDER"
                    no_order += 1
                continue
            exists = db.query(ExecutionOrder.id).filter(ExecutionOrder.id == int(row.execution_order_id)).first()
            if exists is None:
                row.execution_order_id = None
                row.execution_order_ref_status = "ORDER_NOT_FOUND"
                cleared += 1
            else:
                row.execution_order_ref_status = "LINKED"
                valid += 1
        if apply:
            db.commit()
        else:
            db.rollback()
        return {
            "scanned": len(rows),
            "linked": valid,
            "cleared_dangling": cleared,
            "no_order_stamped": no_order,
            "applied": bool(apply),
        }
    finally:
        db.close()


def _serialize_event(row: TradingViewWebhookEvent) -> Dict[str, Any]:
    return {
        "id": row.id,
        "dedupe_key": row.dedupe_key,
        "raw_symbol": row.raw_symbol,
        "symbol": row.canonical_symbol,
        "market": row.market,
        "interval": row.interval,
        "signal_type": row.signal_type,
        "direction": row.direction,
        "trigger_price": row.trigger_price,
        "stop_loss_price": row.stop_loss_price,
        "target_1_price": row.target_1_price,
        "target_2_price": row.target_2_price,
        "verdict": row.verdict,
        "status": row.status,
        "execution_policy": row.execution_policy,
        "auto_executed": bool(row.auto_executed),
        "source_mode": row.source_mode,
        "execution_order_id": row.execution_order_id,
        "ledger_entry_id": row.ledger_entry_id,
        "blocking_reasons": _parse_json_safe(row.blocking_reasons_json, []),
        "risk_guard": _parse_json_safe(row.risk_guard_json, None),
        "veto": _parse_json_safe(row.veto_json, None),
        "laws": _parse_json_safe(row.laws_json, None),
        "trade_plan": _parse_json_safe(row.trade_plan_json, None),
        "note": row.note,
        "raw_payload_sha256": row.raw_payload_sha256,
        "bar_time_utc": row.bar_time_utc,
        "bar_time_skew_seconds": row.bar_time_skew_seconds,
        "execution_order_ref_status": row.execution_order_ref_status,
        "raw_capture_status": (
            "COLLECTED" if (row.raw_payload_sha256 or row.raw_payload_json) else "NOT_COLLECTED_LEGACY"
        ),
        "raw_capture_note_zh": (
            None
            if (row.raw_payload_sha256 or row.raw_payload_json)
            else "该历史事件发生在原始报文落库之前（t45 前），未采集，不能用于原文复核。"
        ),
        "received_at": (
            row.received_at.replace(tzinfo=timezone.utc).isoformat() if row.received_at is not None else None
        ),
    }


def list_webhook_events(limit: int = 25, *, redact_private: bool = False) -> Dict[str, Any]:
    """Return bridge status and recent audited TradingView webhook events."""
    ensure_tv_webhook_tables()
    lim = max(1, min(100, int(limit or 25)))
    db = SessionLocal()
    try:
        rows = (
            db.query(TradingViewWebhookEvent)
            .order_by(TradingViewWebhookEvent.id.desc())
            .limit(lim)
            .all()
        )
        total = db.query(TradingViewWebhookEvent).count()
        go_cnt = db.query(TradingViewWebhookEvent).filter_by(verdict="GO").count()
        smaller_cnt = db.query(TradingViewWebhookEvent).filter_by(verdict="GO_SMALLER").count()
        nogo_cnt = db.query(TradingViewWebhookEvent).filter_by(verdict="NO_GO").count()

        items = [_serialize_event(r) for r in rows]
        not_collected = (
            db.query(TradingViewWebhookEvent)
            .filter(
                TradingViewWebhookEvent.raw_payload_sha256.is_(None),
                TradingViewWebhookEvent.raw_payload_json.is_(None),
            )
            .count()
        )
        if redact_private:
            for it in items:
                it["execution_order_id"] = None
                if isinstance(it.get("trade_plan"), dict):
                    tp = dict(it["trade_plan"])
                    tp.pop("account_equity", None)
                    tp.pop("cash_available", None)
                    it["trade_plan"] = tp

        return {
            "bridge": get_webhook_bridge_status(),
            "summary": {
                "total": total,
                "go_count": go_cnt,
                "go_smaller_count": smaller_cnt,
                "no_go_count": nogo_cnt,
                "raw_capture_status_counts": {
                    "COLLECTED": int(total) - int(not_collected),
                    "NOT_COLLECTED_LEGACY": int(not_collected),
                },
            },
            "items": items,
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Webhook Ingestion + 3-Gate Pipeline
# ---------------------------------------------------------------------------


def verify_webhook_secret(provided_secret: Optional[str]) -> None:
    """Verify incoming `webhook_secret` in constant time; fail closed when unconfigured."""
    expected, _src, _ts = resolve_webhook_secret()
    if not expected:
        raise WebhookAuthError(
            status_code=503,
            code="WEBHOOK_SECRET_UNCONFIGURED",
            message="服务端尚未配置 TradingView Webhook 密钥（请先在预警页生成密钥或设置 TRADINGVIEW_WEBHOOK_SECRET）。",
        )
    candidate = str(provided_secret or "").strip()
    if not candidate or not hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8")):
        raise WebhookAuthError(
            status_code=401,
            code="WEBHOOK_SECRET_INVALID",
            message="TradingView Webhook 密钥校验失败，请求已拒绝。",
        )


FORMAL_MIN_SETTLED_SAMPLES = 10
"""Formal signals need at least this many settled (WIN/LOSS) outcomes on the server.

10 is the display floor from the product red line, NOT proof that a strategy works.
"""

_TEST_INJECTION_ENV = "QUANTPILOT_ISOLATED_TEST_ENV"
_TEST_FIELDS = ("_test_fundamentals", "_test_news_items", "_test_market_regime", "_test_metrics")

_PRICE_MAX_AGE_MINUTES = {"1h": 90, "4h": 300, "1d": 1560, "1wk": 10080, "1mo": 43200}
_PRICE_MAX_DEVIATION = 0.05


class WebhookPayloadError(ValueError):
    """A payload that must be rejected before any database write or outbound action."""

    code = "INVALID_WEBHOOK_PAYLOAD"

    def __init__(self, message: str, *, code: str = "INVALID_WEBHOOK_PAYLOAD"):
        super().__init__(message)
        self.code = code
        self.message = message


def _test_injection_allowed() -> bool:
    return str(os.environ.get(_TEST_INJECTION_ENV) or "").strip() == "1"


def _reject_test_injection_fields(payload: Dict[str, Any], *, is_admin_simulation: bool) -> None:
    """Q04: `_test_*` fields exist only for isolated tests, never for external callers."""
    injected = sorted(k for k in payload.keys() if str(k).startswith("_test_"))
    if not injected:
        return
    if is_admin_simulation and _test_injection_allowed():
        return
    raise WebhookPayloadError(
        "外部请求不允许携带测试注入字段：" + ", ".join(injected) + "（仅隔离测试环境可用）",
        code="TEST_FIELDS_FORBIDDEN",
    )


def _bounded_raw_payload(payload: Dict[str, Any]) -> tuple[str, str]:
    """Sanitize + bound the original TradingView body, keeping a full-body hash for audit."""
    import hashlib as _hashlib

    redacted = {
        str(k): ("<redacted>" if str(k).lower() in {"webhook_secret", "secret", "token", "password"} else v)
        for k, v in (payload or {}).items()
    }
    raw_json = json.dumps(redacted, ensure_ascii=False, default=str)
    bounded = raw_json[:8000]
    digest = _hashlib.sha256(raw_json.encode("utf-8", errors="ignore")).hexdigest()
    return bounded, digest


def _parse_bar_time(raw: Any) -> Optional[datetime]:
    """Parse TradingView bar_time (epoch ms/s or ISO-8601) into UTC datetime."""
    if raw in (None, "", "{{timenow}}", "{{time}}", "null", "None"):
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        num = float(text)
        if num > 1e11:
            num /= 1000.0
        return datetime.fromtimestamp(num, tz=timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _validate_bar_time(
    raw: Any,
    *,
    interval: str,
    now_utc: datetime,
    is_admin_simulation: bool,
) -> tuple[Optional[str], Optional[float]]:
    """Reject external bar_time with future/too-old clock skew (admin simulations exempt)."""
    parsed = _parse_bar_time(raw)
    if parsed is None:
        return None, None
    skew_seconds = round((now_utc - parsed.astimezone(timezone.utc)).total_seconds(), 1)
    if not is_admin_simulation:
        if skew_seconds < -300:
            raise WebhookPayloadError(
                f"BAR_TIME_SKEW: bar_time 位于未来 {abs(int(skew_seconds))} 秒，拒绝该外部信号。",
                code="BAR_TIME_SKEW",
            )
        max_age_minutes = int(_PRICE_MAX_AGE_MINUTES.get(str(interval or "").lower(), 1560))
        if skew_seconds > max_age_minutes * 60:
            raise WebhookPayloadError(
                f"BAR_TIME_SKEW: bar_time 早于当前 {int(skew_seconds)} 秒，超过 {max_age_minutes} 分钟窗口，拒绝该外部信号。",
                code="BAR_TIME_SKEW",
            )
    return parsed.astimezone(timezone.utc).isoformat(), skew_seconds


def _validate_execution_order_ref(order_id: Optional[int]) -> tuple[Optional[int], str]:
    """Return a real order id or (None, ORDER_NOT_FOUND) — never persist a dangling reference."""
    if order_id is None:
        return None, "NO_ORDER"
    try:
        from models.trading import ExecutionOrder

        db = SessionLocal()
        try:
            exists = db.query(ExecutionOrder.id).filter(ExecutionOrder.id == int(order_id)).first()
            return (int(order_id), "LINKED") if exists is not None else (None, "ORDER_NOT_FOUND")
        finally:
            db.close()
    except Exception:
        return None, "ORDER_LOOKUP_FAILED"


def _parse_quote_ts(raw: Any) -> Optional[datetime]:
    if raw in (None, ""):
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except Exception:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _price_evidence_issues(
    trigger_price: float,
    quote: Dict[str, Any],
    interval: str,
    now_utc: datetime,
) -> List[str]:
    """Q03: the trigger price must be verifiable against real market data, and fresh."""
    issues: List[str] = []
    quote = quote or {}
    quote_px = _safe_float(quote.get("price"))
    if quote_px is None or quote_px <= 0:
        issues.append("PRICE_UNVERIFIED: 无法取得该标的行情报价，触发价不能与市场数据核对。")
        return issues
    deviation = abs(float(trigger_price) - float(quote_px)) / float(quote_px)
    if deviation > _PRICE_MAX_DEVIATION:
        issues.append(
            f"PRICE_INCONSISTENT: 触发价 {trigger_price} 与行情报价 {quote_px} 相差 "
            f"{deviation * 100:.2f}%，超过 {_PRICE_MAX_DEVIATION * 100:.0f}% 上限。"
        )
    ts = _parse_quote_ts(quote.get("updated_at"))
    if ts is None:
        issues.append("PRICE_TIMESTAMP_MISSING: 报价缺少更新时间，无法判断价格是否新鲜。")
        return issues
    age_minutes = (now_utc - ts).total_seconds() / 60.0
    max_age = int(_PRICE_MAX_AGE_MINUTES.get(str(interval or "").lower(), 1560))
    if age_minutes > max_age:
        issues.append(
            f"PRICE_STALE: 报价更新于 {int(age_minutes)} 分钟前，超过 {interval} 周期 {max_age} 分钟上限。"
        )
    return issues


def _settled_outcomes(signal_type: str, direction: str, symbol: Optional[str], limit: int = 400) -> List[str]:
    from models.signal_ledger import SignalLedgerEntry

    db = SessionLocal()
    try:
        query = db.query(SignalLedgerEntry).filter(
            SignalLedgerEntry.signal_type == signal_type,
            SignalLedgerEntry.direction == direction,
        )
        if symbol:
            query = query.filter(SignalLedgerEntry.symbol == symbol)
        rows = query.order_by(SignalLedgerEntry.id.desc()).limit(limit).all()
        return [str(getattr(row, "t1_stop_outcome", "") or "").upper() for row in rows]
    finally:
        db.close()


_SCORE_MAX_AGE_DAYS = 7

def _score_is_fresh(record: Any) -> bool:
    """Q03: a months-old cached score is not evidence about today's setup."""
    created = getattr(record, "created_at", None)
    if created is None:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).days <= _SCORE_MAX_AGE_DAYS


def _server_signal_sample(symbol: str, signal_type: str, direction: str) -> Dict[str, Any]:
    """Server-computed settled-sample evidence, never caller-supplied.

    Symbol-specific history is preferred. If this symbol does not have enough settled
    trades yet, the same rule's history on other symbols is used and labelled explicitly,
    so a brand-new ticker can still rely on the rule's own track record.
    """
    try:
        symbol_outcomes = _settled_outcomes(signal_type, direction, symbol)
    except Exception as exc:
        logger.warning("signal sample read failed for %s: %s", symbol, exc)
        return {"available": False, "settled": 0, "required": FORMAL_MIN_SETTLED_SAMPLES, "reason": "LEDGER_UNREADABLE"}

    symbol_settled = [o for o in symbol_outcomes if o in ("WIN", "LOSS")]
    if len(symbol_settled) >= FORMAL_MIN_SETTLED_SAMPLES:
        settled, scope = symbol_settled, "SYMBOL_HISTORY"
    else:
        try:
            family_outcomes = _settled_outcomes(signal_type, direction, None)
        except Exception:
            family_outcomes = []
        settled = [o for o in family_outcomes if o in ("WIN", "LOSS")]
        scope = "SIGNAL_FAMILY_HISTORY"

    count = len(settled)
    if count < FORMAL_MIN_SETTLED_SAMPLES:
        return {
            "available": False,
            "settled": count,
            "symbol_settled": len(symbol_settled),
            "required": FORMAL_MIN_SETTLED_SAMPLES,
            "reason": "SAMPLE_BELOW_FLOOR",
        }
    wins = sum(1 for o in settled if o == "WIN")
    # Laplace smoothing keeps the estimate strictly inside (0,1): the 18-law gate rejects
    # p_win of exactly 1.0/0.0, and a 10/10 sample must not imply certainty anyway.
    smoothed = (wins + 0.5) / (count + 1.0)
    return {
        "available": True,
        "settled": count,
        "symbol_settled": len(symbol_settled),
        "wins": wins,
        "hit_rate": round(smoothed, 4),
        "raw_hit_rate": round(wins / float(count), 4),
        "scope": scope,
        "source": "SERVER_SIGNAL_LEDGER",
    }


def _research_brackets(
    symbol: str,
    trigger_price: float,
    quote: Dict[str, Any],
    evidence_issues: List[str],
) -> Optional[Dict[str, float]]:
    """Only measure a research observation built on a verified market price.

    Otherwise an external caller could POST ten wrong-priced alerts, let them settle
    against real bars, and manufacture its own "win rate" (Q03 evidence poisoning).
    """
    if any(issue.startswith(("PRICE_UNVERIFIED", "PRICE_INCONSISTENT", "PRICE_STALE", "PRICE_TIMESTAMP_MISSING")) for issue in evidence_issues):
        return None
    reference = _safe_float((quote or {}).get("price")) or trigger_price
    return _provisional_brackets(symbol, float(reference))


def _provisional_brackets(symbol: str, price: float) -> Optional[Dict[str, float]]:
    """ATR-derived brackets used only to make a research observation measurable.

    They are NOT a trade plan: nothing is ordered, sized or notified from them. They exist
    so the observation later settles as WIN/LOSS and becomes real evidence.
    """
    try:
        import pandas as pd

        from quant_core.indicators import atr as _qp_atr

        bars = gateway.get_historical_bars(symbol, period="6mo", interval="1d", closed_only=True) or []
        if len(bars) < 20:
            return None
        df = pd.DataFrame(
            [
                {
                    "open": float(bar.get("open") or bar["close"]),
                    "high": float(bar.get("high") or bar["close"]),
                    "low": float(bar.get("low") or bar["close"]),
                    "close": float(bar["close"]),
                }
                for bar in bars
                if bar.get("close")
            ]
        )
        if len(df) < 20:
            return None
        atr_value = float(_qp_atr(df, 14).iloc[-1])
        if not math.isfinite(atr_value) or atr_value <= 0:
            return None
        stop = round(max(0.0001, price - 2.0 * atr_value), 4)
        target = round(price + 3.0 * atr_value, 4)
        if stop >= price or target <= price:
            return None
        return {"stop_loss": stop, "target_1": target, "atr_14": round(atr_value, 4)}
    except Exception:
        return None


def _record_research_observation(
    *,
    dedupe_key: str,
    raw_symbol: str,
    canonical: str,
    market: str,
    interval: str,
    signal_type: str,
    direction: str,
    trigger_price: float,
    received_at: datetime,
    is_admin_simulation: bool,
    note: str,
    evidence: Dict[str, Any],
    blocking_reasons: List[str],
    brackets: Optional[Dict[str, float]] = None,
    ledger_entry_price: Optional[float] = None,
    raw_payload_json: Optional[str] = None,
    raw_payload_sha256: Optional[str] = None,
    bar_time_utc: Optional[str] = None,
    bar_time_skew_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Persist an evidence-incomplete alert as a research observation only.

    Never writes the formal signal ledger, never drafts an order, never sends anything.
    """
    trade_plan: Dict[str, Any] = {
        "symbol": canonical,
        "status": "UNAVAILABLE",
        "method": "tradingview_pine_v6_bridge",
        "entry_price": round(float(trigger_price), 4),
        "missing_fields": [reason.split(":", 1)[0] for reason in blocking_reasons],
        "evidence": evidence,
        "note_zh": "证据不完整：仅记录为研究观察，不生成正式计划、不写入正式信号账本、不创建订单草案。",
    }
    ledger_id: Optional[int] = None
    if brackets:
        # Research observations must be measurable, otherwise evidence can never accumulate.
        # This is a research-tier ledger entry only: no order, no size, no notification.
        try:
            entry = record_signal_event(
                dedupe_key=f"RESEARCH:{dedupe_key}"[:155],
                source="TV_PINE_RESEARCH",
                signal_type=signal_type,
                direction=direction,
                symbol=canonical,
                market=market,
                title=f"[研究观察] {canonical} {signal_type} ({interval})",
                entry_price=round(float(ledger_entry_price or trigger_price), 4),
                reference_level=brackets.get("stop_loss"),
                stop_loss_price=brackets.get("stop_loss"),
                target_1_price=brackets.get("target_1"),
                triggered_at=received_at,
                signal_tier="RESEARCH_CANDIDATE",
                is_simulation=bool(is_admin_simulation),
            )
            if isinstance(entry, dict) and entry.get("id") is not None:
                ledger_id = int(entry["id"])
                evidence["research_ledger_entry_id"] = ledger_id
        except Exception as exc:
            logger.warning("research observation ledger write failed for %s: %s", canonical, exc)

    row = TradingViewWebhookEvent(
        dedupe_key=dedupe_key,
        raw_symbol=raw_symbol[:48],
        canonical_symbol=canonical[:32],
        market=market[:24],
        interval=interval[:16],
        signal_type=signal_type[:48],
        direction=direction[:16],
        trigger_price=round(float(trigger_price), 4),
        verdict="NO_GO",
        status="RESEARCH_ONLY",
        execution_policy="RESEARCH_ONLY",
        auto_executed=False,
        source_mode="LOCAL_SIMULATION" if is_admin_simulation else "EXTERNAL_WEBHOOK",
        ledger_entry_id=ledger_id,
        execution_order_ref_status="NO_ORDER",
        raw_payload_json=raw_payload_json,
        raw_payload_sha256=raw_payload_sha256,
        bar_time_utc=bar_time_utc,
        bar_time_skew_seconds=bar_time_skew_seconds,
        blocking_reasons_json=json.dumps(blocking_reasons, ensure_ascii=False),
        trade_plan_json=json.dumps(trade_plan, ensure_ascii=False),
        note=(note or "")[:240],
        received_at=received_at.replace(tzinfo=None),
    )
    db = SessionLocal()
    try:
        db.add(row)
        db.commit()
        db.refresh(row)
        serialized = _serialize_event(row)
    except Exception:
        db.rollback()
        race_existing = db.query(TradingViewWebhookEvent).filter_by(dedupe_key=dedupe_key).first()
        if race_existing is not None:
            return {
                "duplicate": True,
                "human_confirm_required": False,
                "auto_executed": False,
                "research_only": True,
                "blocking_reasons": blocking_reasons,
                "event": _serialize_event(race_existing),
            }
        raise
    finally:
        db.close()
    return {
        "duplicate": False,
        "human_confirm_required": False,
        "auto_executed": False,
        "research_only": True,
        "blocking_reasons": blocking_reasons,
        "event": serialized,
    }


def ingest_tradingview_webhook(
    payload: Dict[str, Any],
    *,
    is_admin_simulation: bool = False,
) -> Dict[str, Any]:
    """Authenticate, normalize, deduplicate, and evaluate a TradingView Pine webhook alert.

    Safety invariant: NEVER executes a live or simulated fill automatically.
    """
    if not isinstance(payload, dict):
        raise ValueError("Webhook 请求体必须为 JSON 对象。")

    if not is_admin_simulation:
        verify_webhook_secret(payload.get("webhook_secret"))
    # Q04: reject test-injection fields from every non-isolated caller, before any write.
    _reject_test_injection_fields(payload, is_admin_simulation=is_admin_simulation)

    ensure_tv_webhook_tables()
    ensure_trading_tables()

    raw_sym = str(payload.get("symbol") or payload.get("ticker") or "").strip()
    ident = normalize_tradingview_symbol(raw_sym)
    canonical = ident["canonical"]
    market = ident["market"]
    native_ccy = infer_native_currency(canonical, ident.get("currency"))
    interval = _normalize_interval(payload.get("interval") or payload.get("timeframe") or "1d")

    sig_type = (
        re.sub(r"[^A-Z0-9_]", "_", str(payload.get("signal_type") or "PINE_ENTRY_BREAKOUT").strip().upper())[:40]
        or "PINE_ENTRY_BREAKOUT"
    )
    raw_dir = str(payload.get("direction") or payload.get("side") or "LONG").strip().upper()
    is_defense = raw_dir in ("SHORT", "SELL", "BEAR_DEFENSE") or "STOP" in sig_type or "SELL" in sig_type
    direction = "BEAR_DEFENSE" if "STOP" in sig_type else ("SHORT" if raw_dir in ("SHORT", "SELL") else "LONG")
    order_side = "SELL" if is_defense else "BUY"

    # Resolve trigger price (explicit payload price first, fallback to live quote).
    # The quote is ALWAYS fetched so the trigger price can be verified against real data.
    quote: Dict[str, Any] = {}
    try:
        quote = gateway.get_quote(canonical) or {}
    except Exception as exc:
        logger.warning("quote fetch failed for %s: %s", canonical, exc)
        quote = {}
    px = _safe_float(payload.get("price") if "price" in payload else payload.get("entry_price"))
    if px is None or px <= 0:
        px = _safe_float(quote.get("price"))
    if px is None or px <= 0:
        raise WebhookPayloadError(
            f"无法获取 {canonical} 的有效价格，拒绝生成交易计划。",
            code="TRIGGER_PRICE_UNAVAILABLE",
        )

    px = quantize_order_price(px, market)
    now_utc = datetime.now(timezone.utc)
    trigger_day = now_utc.strftime("%Y-%m-%d")

    raw_bar_time = str(payload.get("bar_time") or payload.get("dedupe_id") or "").strip()
    if raw_bar_time and raw_bar_time not in ("{{timenow}}", "{{time}}", "null", "None"):
        bar_bucket = re.sub(r"[^A-Za-z0-9:._+-]", "_", raw_bar_time)[:48]
    elif is_admin_simulation:
        bar_bucket = f"sim-{uuid.uuid4().hex[:10]}"
    else:
        bar_bucket = f"{trigger_day}-{px:.4f}"

    raw_payload_json, raw_payload_sha256 = _bounded_raw_payload(payload)
    bar_time_utc, bar_time_skew_seconds = _validate_bar_time(
        raw_bar_time,
        interval=interval,
        now_utc=now_utc,
        is_admin_simulation=is_admin_simulation,
    )

    dedupe_key = f"tv:{trigger_day}:{canonical}:{interval}:{sig_type}:{bar_bucket}"[:155]

    # Idempotency check BEFORE running heavy evaluation or recording ledger entries
    db = SessionLocal()
    try:
        existing = db.query(TradingViewWebhookEvent).filter_by(dedupe_key=dedupe_key).first()
        if existing is not None:
            return {
                "duplicate": True,
                "human_confirm_required": True,
                "auto_executed": False,
                "event": _serialize_event(existing),
            }
    finally:
        db.close()

    # Load account risk context & equity
    from trading.execution_service import _ensure_defaults, _load_account_risk_context, _serialize_policy, submit_order_intent

    db = SessionLocal()
    try:
        default_acct, policy_row = _ensure_defaults(db)
        risk_ctx = _load_account_risk_context(db, default_acct, canonical)
        policy_dict = _serialize_policy(policy_row)
    finally:
        db.close()

    # Q03: equity comes from the account ledger or not at all. There is no "$100,000 default".
    equity_usd = _safe_float(risk_ctx.get("current_equity"))
    fx_snap = get_units_per_usd_snapshot()
    usd_to_native = cross_rate("USD", native_ccy, fx_snap["rates_per_usd"])

    # Scores come from persisted server-side evaluation only; no neutral constants.
    from models.score import ScoreRecord

    scores: Optional[Dict[str, Any]] = None
    if market != "crypto":
        db_s = SessionLocal()
        try:
            rec = (
                db_s.query(ScoreRecord)
                .filter(ScoreRecord.symbol == canonical)
                .order_by(ScoreRecord.created_at.desc())
                .first()
            )
            if rec is not None and rec.investment_score is not None and _score_is_fresh(rec):
                scores = {
                    "investment_score": float(rec.investment_score),
                    "timing_score": None if rec.timing_score is None else float(rec.timing_score),
                    "risk_score": None if rec.risk_score is None else float(rec.risk_score),
                    "composite_score": None if rec.composite_score is None else float(rec.composite_score),
                    "data_quality": {"quote_source": quote.get("source") or "db_cache", "quote_quality": "CACHED"},
                }
        finally:
            db_s.close()

        if scores is None:
            try:
                evaluated = ScoreFusionEngine.evaluate_symbol(canonical, save_to_db=False)
                if isinstance(evaluated, dict) and evaluated.get("investment_score") is not None:
                    scores = evaluated
            except Exception:
                scores = None

    # ---------------- Q03 evidence gate: no formal plan without proof ----------------
    evidence: Dict[str, Any] = {
        "equity_usd": None,
        "equity_source": "ACCOUNT_LEDGER",
        "trigger_price": round(float(px), 4),
        "quote_price": _safe_float((quote or {}).get("price")),
        "quote_source": (quote or {}).get("source"),
        "quote_as_of": (quote or {}).get("updated_at"),
        "quote_quality": (quote or {}).get("quality_status"),
        "score_available": scores is not None,
        "p_win": None,
        "settled_samples": 0,
        "required_samples": FORMAL_MIN_SETTLED_SAMPLES,
    }
    evidence_issues: List[str] = []

    if equity_usd is None or equity_usd <= 0:
        evidence_issues.append("ACCOUNT_EQUITY_UNAVAILABLE: 账户权益缺失或为 0，无法计算仓位与最大风险。")
    else:
        evidence["equity_usd"] = round(float(equity_usd), 2)

    if market != "crypto" and scores is None:
        evidence_issues.append("SCORE_EVIDENCE_MISSING: 服务端没有该标的的有效评分记录，实时评估也未成功。")
    elif market == "crypto":
        evidence["score_available"] = True
        evidence["score_note"] = "加密现货不适用股票多维评分，本条不构成正式信号证据。"

    # Price freshness/consistency and settled-sample evidence gate the EXTERNAL path only.
    # Admin simulations stay runnable (they are labelled LOCAL_SIMULATION and never formal).
    if not is_admin_simulation:
        evidence_issues.extend(_price_evidence_issues(px, quote, interval, now_utc))

    sample = _server_signal_sample(canonical, sig_type, direction)
    evidence["settled_samples"] = int(sample.get("settled") or 0)
    evidence["sample_source"] = sample.get("source") or sample.get("reason")
    if sample.get("available"):
        evidence["p_win"] = sample["hit_rate"]
        evidence["sample_scope"] = sample.get("scope")
        evidence["sample_min_hit_rate_note"] = "p_win 由服务端已结算样本计算，非调用方自报。"
    elif not is_admin_simulation:
        evidence_issues.append(
            f"SIGNAL_SAMPLE_INSUFFICIENT: 该信号已结算样本 {sample.get('settled', 0)} 笔，"
            f"少于正式信号门槛 {FORMAL_MIN_SETTLED_SAMPLES} 笔。"
        )

    if evidence_issues:
        logger.info(
            "TradingView alert for %s recorded as research observation only: %s",
            canonical,
            "; ".join(evidence_issues)[:300],
        )
        return _record_research_observation(
            dedupe_key=dedupe_key,
            raw_symbol=raw_sym,
            canonical=canonical,
            market=market,
            interval=interval,
            signal_type=sig_type,
            direction=direction,
            trigger_price=px,
            received_at=now_utc,
            is_admin_simulation=is_admin_simulation,
            note=str(payload.get("note") or f"TradingView {sig_type} ({interval})"),
            evidence=evidence,
            blocking_reasons=evidence_issues,
            brackets=_research_brackets(canonical, px, quote, evidence_issues),
            ledger_entry_price=_safe_float((quote or {}).get("price")) or px,
            raw_payload_json=raw_payload_json,
            raw_payload_sha256=raw_payload_sha256,
            bar_time_utc=bar_time_utc,
            bar_time_skew_seconds=bar_time_skew_seconds,
        )

    equity_native = float(equity_usd) * usd_to_native

    base_plan = TradePlanGenerator.generate_plan(
        canonical,
        px,
        scores,
        portfolio_equity=equity_native,
        risk_budget_pct=float(policy_dict.get("max_risk_per_trade_pct") or 1.5),
        price_as_of=quote.get("updated_at") or now_utc.isoformat(),
        price_source=quote.get("source") or "tradingview_webhook",
        price_quality=quote.get("quality_status") or "LIVE",
    )

    # Apply valid caller bracket overrides (`stop_loss`, `target_1`, `target_2`)
    sl_in = _safe_float(payload.get("stop_loss") if "stop_loss" in payload else payload.get("stop_loss_price"))
    t1_in = _safe_float(payload.get("target_1") if "target_1" in payload else payload.get("target_1_price"))
    t2_in = _safe_float(payload.get("target_2") if "target_2" in payload else payload.get("target_2_price"))

    if order_side == "BUY":
        plan_stop = _safe_float(base_plan.get("stop_loss"))
        if sl_in and 0 < sl_in < px:
            stop_px = quantize_order_price(sl_in, market)
        elif plan_stop is not None and 0 < plan_stop < px:
            stop_px = quantize_order_price(plan_stop, market)
        else:
            raise WebhookPayloadError(
                "缺少可验证的止损位：请求未提供有效止损，服务端计划也未给出，拒绝生成交易计划。",
                code="STOP_EVIDENCE_MISSING",
            )
        risk_per_unit = max(px - stop_px, px * 0.01)
        t1_px = quantize_order_price(t1_in, market) if (t1_in and t1_in > px) else quantize_order_price(
            px + 2.2 * risk_per_unit, market
        )
        t2_px = quantize_order_price(t2_in, market) if (t2_in and t2_in > t1_px) else quantize_order_price(
            px + 3.5 * risk_per_unit, market
        )
    else:
        plan_stop = _safe_float(base_plan.get("stop_loss"))
        if sl_in and sl_in > px:
            stop_px = quantize_order_price(sl_in, market)
        elif plan_stop is not None and plan_stop > px:
            stop_px = quantize_order_price(plan_stop, market)
        else:
            raise WebhookPayloadError(
                "缺少可验证的止损位：请求未提供有效止损，服务端计划也未给出，拒绝生成交易计划。",
                code="STOP_EVIDENCE_MISSING",
            )
        risk_per_unit = max(stop_px - px, px * 0.01)
        t1_px = quantize_order_price(t1_in, market) if (t1_in and 0 < t1_in < px) else quantize_order_price(
            max(0.01, px - 2.2 * risk_per_unit), market
        )
        t2_px = quantize_order_price(t2_in, market) if (t2_in and 0 < t2_in < t1_px) else quantize_order_price(
            max(0.01, px - 3.5 * risk_per_unit), market
        )

    risk_budget_pct = float(policy_dict.get("max_risk_per_trade_pct") or 1.5)
    max_pos_pct = min(0.15, float(policy_dict.get("max_position_pct") or 20.0) / 100.0)
    raw_risk_units = (equity_native * (risk_budget_pct / 100.0)) / max(risk_per_unit, 1e-6)
    raw_cap_units = (equity_native * max_pos_pct) / max(px, 1e-6)
    sized_qty = quantize_order_quantity(min(raw_risk_units, raw_cap_units), market, order_side)
    if sized_qty <= 0:
        # Ensure we still pass a minimal probe lot into RiskGuard so RiskGuard reports exact lot/risk failure
        sized_qty = 100.0 if (market == "a_share" and order_side == "BUY") else (0.001 if market == "crypto" else 1.0)

    # For RiskGuard equity comparisons, convert reference price into account equity currency (USD) if cross-FX
    px_for_risk_usd = round(px / max(usd_to_native, 1e-9), 4)
    sl_for_risk_usd = round(stop_px / max(usd_to_native, 1e-9), 4)
    t1_for_risk_usd = round(t1_px / max(usd_to_native, 1e-9), 4)

    # ---------------- Gate 1: RiskGuard ----------------
    probe_req = OrderRequest(
        client_order_id=f"TV-PROBE-{uuid.uuid4().hex[:10].upper()}",
        symbol=canonical,
        market=market,
        side=order_side,
        order_type="LIMIT",
        quantity=sized_qty,
        reference_price=px_for_risk_usd,
        limit_price=px_for_risk_usd,
        stop_loss_price=sl_for_risk_usd,
        take_profit_price=t1_for_risk_usd,
        currency="USD",
        note="TradingView Pine Webhook Probe",
    )
    from trading.execution_service import _estimate_20d_adv

    adv_20d = _estimate_20d_adv(canonical)
    risk_eval = RiskGuard.evaluate(
        order_req=probe_req,
        account_broker=default_acct.broker,
        account_environment=default_acct.environment,
        account_access_mode=default_acct.access_mode,
        policy=policy_dict,
        current_equity=equity_usd,
        existing_symbol_qty=float(risk_ctx["existing_qty"]),
        existing_symbol_value=float(risk_ctx["existing_val"]),
        total_holdings_value=float(risk_ctx["total_holdings_value"]),
        avg_daily_volume=adv_20d,
        require_liquidity_data=True,
        same_day_bought_qty=float(risk_ctx["same_day_bought_qty"]),
        day_start_equity=float(risk_ctx["day_start_equity"]),
        peak_equity=float(risk_ctx["peak_equity"]),
        today_order_count=int(risk_ctx["today_order_count"]),
        already_confirmed=False,
        held_symbols=list(risk_ctx["held_symbols"]),
    )
    risk_dict = risk_eval.to_dict()
    risk_verdict = (
        "NO_GO"
        if not risk_eval.allowed
        else ("GO_SMALLER" if float(risk_eval.size_multiplier) < 0.999 else "GO")
    )

    # ---------------- Gate 2: Deterministic AI Black-Swan Veto ----------------
    veto_dict = evaluate_trade_veto(
        symbol=canonical,
        side=order_side,
        entry_price=px,
        stop_loss_price=stop_px,
        take_profit_price=t1_px,
        enable_llm=False,  # Keep synchronous webhook deterministic & sub-second
        fundamentals=payload.get("_test_fundamentals"),
        news_items=payload.get("_test_news_items"),
        market_regime=payload.get("_test_market_regime"),
    )
    veto_dec = str(veto_dict.get("decision") or "ALLOW").upper()
    veto_verdict = (
        "NO_GO" if veto_dec == "VETO_BLOCK" else ("GO_SMALLER" if veto_dec == "REDUCE_HALF" else "GO")
    )

    # ---------------- Gate 3: 18-Law Pre-Trade Gate ----------------
    rr_actual = round(abs(t1_px - px) / max(abs(px - stop_px), 1e-9), 2)
    # Q03: p_win is computed from settled server-side samples. Caller-supplied or
    # score-mapped win rates are never used for a formal verdict.
    if evidence.get("p_win") is not None:
        p_win_in = float(evidence["p_win"])
    else:
        # Admin simulation only (never an external/formal signal): explicit assumption.
        p_win_in = 0.5
        evidence["p_win_assumption"] = "SIMULATION_ONLY_NEUTRAL_0.5"

    laws_payload: Dict[str, Any] = {
        "symbol": canonical,
        "side": order_side,
        "quantity": sized_qty,
        "equity": equity_native,
        "entry_price": px,
        "stop_loss_price": stop_px,
        "target_1_price": t1_px,
        "target_2_price": t2_px,
        "p_win": p_win_in,
        "thesis": str(
            payload.get("thesis")
            or f"TradingView Pine ({interval}) 触发 {sig_type}，结构参考价 {px}，止损 {stop_px}。"
        ),
        "edge": str(
            payload.get("edge")
            or f"结构止损距离明确，T1 风险收益比 {rr_actual}:1，扣除双边摩擦后具备正期望空间。"
        ),
        "other_side": str(
            payload.get("other_side")
            or "对手盘可能赌假突破回落或短线均值回归获利盘抛压。"
        ),
        "invalidation": str(
            payload.get("invalidation")
            or f"收盘价有效跌破/突破防守止损位 {stop_px} 时信号立即失效。"
        ),
        "has_bear_case": True,
    }
    if isinstance(payload.get("_test_metrics"), dict):
        laws_payload["metrics"] = payload["_test_metrics"]
    if "committee_direction" in payload:
        laws_payload["committee_direction"] = payload["committee_direction"]

    laws_dict = evaluate_symbol_trade_laws(laws_payload)
    laws_verdict = str(laws_dict.get("verdict") or "NO_GO").upper()
    if laws_verdict not in ("GO", "GO_SMALLER", "NO_GO"):
        laws_verdict = "NO_GO"

    laws_results = list(laws_dict.get("results") or [])
    laws_nums = dict(laws_dict.get("numbers") or {})
    laws_failed_details = [
        f"{r.get('label_zh') or r.get('law')}: {r.get('detail')}"
        for r in laws_results
        if r.get("status") == "fail"
    ]
    laws_cut_details = [
        f"{r.get('label_zh') or r.get('law')}: {r.get('detail')}"
        for r in laws_results
        if r.get("status") == "cut"
    ]

    # Combine strictest verdict across all 3 gates
    final_verdict = combine_verdicts(combine_verdicts(risk_verdict, veto_verdict), laws_verdict)

    blocking_reasons: List[str] = []
    if evidence.get("p_win_assumption") == "SIMULATION_ONLY_NEUTRAL_0.5":
        blocking_reasons.append(
            "SIMULATION_ONLY: 模拟推演未提供已结算样本，p_win 按 0.5 中性假设计算，仅用于闸门演示。"
        )
    if not risk_eval.allowed:
        for chk in risk_eval.checks:
            if not chk.passed:
                blocking_reasons.append(f"[RiskGuard · {chk.label}] {chk.detail}")
    if veto_dec == "VETO_BLOCK":
        blocking_reasons.append(f"[AI Veto] {veto_dict.get('reason') or '触发黑天鹅或财报黑窗硬拦截'}")
    if laws_verdict == "NO_GO":
        for br in (laws_failed_details or [str(laws_dict.get("summary") or "18条交易法则拦截")])[:4]:
            blocking_reasons.append(f"[18-Law Gate] {br}")

    # Apply size multiplier if GO_SMALLER
    size_mult = 1.0
    if final_verdict == "GO_SMALLER":
        laws_sf = _safe_float(laws_dict.get("size_factor")) or 1.0
        veto_sf = 0.5 if veto_dec == "REDUCE_HALF" else 1.0
        risk_sf = float(risk_eval.size_multiplier or 1.0)
        size_mult = max(0.1, min(laws_sf, veto_sf, risk_sf, 0.5 if (veto_sf < 1.0 or risk_sf < 1.0) else laws_sf))

    final_qty = quantize_order_quantity(sized_qty * size_mult, market, order_side)
    if final_qty <= 0 and final_verdict != "NO_GO":
        final_qty = quantize_order_quantity(sized_qty, market, order_side)

    # Assemble TradePlan compatible with TradePlanModal (integer shares for simulated equity ledger)
    modal_shares: Optional[int] = int(final_qty) if (market != "crypto" and final_qty >= 1.0) else (
        1 if (market == "crypto" and final_qty > 0) else None
    )
    trade_plan: Dict[str, Any] = {
        **base_plan,
        "symbol": canonical,
        "side": order_side,
        "horizon": "SWING",
        "status": "PENDING" if (final_verdict != "NO_GO" and modal_shares) else "UNAVAILABLE",
        "method": "tradingview_pine_v6_bridge",
        "entry_price": px,
        "stop_loss": stop_px,
        "target_1": t1_px,
        "target_2": t2_px,
        "risk_reward_ratio": rr_actual,
        "suggested_shares": modal_shares,
        "quantized_quantity": final_qty,
        "estimated_allocation": round((modal_shares or final_qty) * px, 2) if final_qty > 0 else None,
        "max_risk_dollars": round((modal_shares or final_qty) * abs(px - stop_px), 2) if final_qty > 0 else None,
        "account_equity": round(equity_native, 2),
        "thesis": (
            f"[TradingView Pine · {interval} · 裁决 {final_verdict}] {laws_payload['thesis']} "
            f"已通过 RiskGuard + AI Veto + 18 条交易法则三闸联审，需人工确认后方可执行。"
        ),
        "invalidation_condition": laws_payload["invalidation"],
        "missing_fields": [] if (final_verdict != "NO_GO" and modal_shares) else ["human_override_blocked"],
        "evidence": evidence,
    }

    status_str = "PENDING_CONFIRM" if final_verdict in ("GO", "GO_SMALLER") else "BLOCKED_BY_GATE"
    note_clean = str(payload.get("note") or f"TradingView {sig_type} ({interval})").strip()[:240]

    # Record into SignalLedger when signal passes 3-Gate check (`GO` / `GO_SMALLER`)
    ledger_id: Optional[int] = None
    execution_order_id: Optional[int] = None

    if final_verdict in ("GO", "GO_SMALLER"):
        ledger_entry = record_signal_event(
            dedupe_key=dedupe_key,
            source="TRADINGVIEW_PINE",
            signal_type=sig_type,
            direction="BEAR_DEFENSE" if is_defense else "LONG",
            symbol=canonical,
            market=market,
            title=f"[Pine {interval}] {canonical} {sig_type} ({final_verdict})",
            entry_price=px,
            reference_level=stop_px,
            p_pred=_safe_float(laws_nums.get("p_win_calibrated")) or p_win_in,
            stop_loss_price=stop_px,
            target_1_price=t1_px,
            triggered_at=now_utc,
            signal_tier="RESEARCH_CANDIDATE",
            is_simulation=bool(is_admin_simulation),
        )
        if isinstance(ledger_entry, dict) and ledger_entry.get("id") is not None:
            ledger_id = int(ledger_entry["id"])

        # Also stage a strictly non-executing `PENDING_CONFIRM` draft order when quantity > 0
        if final_qty > 0 and risk_eval.allowed:
            try:
                draft_res = submit_order_intent(
                    {
                        "client_order_id": f"TV-{uuid.uuid4().hex[:14].upper()}",
                        "source": "TRADINGVIEW_WEBHOOK",
                        "symbol": canonical,
                        "side": order_side,
                        "order_type": "LIMIT",
                        "quantity": final_qty,
                        "limit_price": px_for_risk_usd if default_acct.broker == "local_paper" and market != "us_equity" else px,
                        "reference_price": px_for_risk_usd if default_acct.broker == "local_paper" and market != "us_equity" else px,
                        "stop_loss_price": sl_for_risk_usd if default_acct.broker == "local_paper" and market != "us_equity" else stop_px,
                        "take_profit_price": t1_for_risk_usd if default_acct.broker == "local_paper" and market != "us_equity" else t1_px,
                        "veto_result": veto_dict,
                        "laws_result": laws_dict,
                        "force_human_confirm": True,
                        "force_human_confirm_all_sides": True,
                        "note": f"[Pine Webhook 待人工审批] {note_clean}",
                    }
                )
                ord_obj = draft_res.get("order") or {}
                if ord_obj.get("status") == "PENDING_CONFIRM" and ord_obj.get("id") is not None:
                    execution_order_id = int(ord_obj["id"])
            except Exception as exc:
                logger.debug("Optional PENDING_CONFIRM order draft skipped for %s: %s", canonical, exc)

    execution_order_id, execution_order_ref_status = _validate_execution_order_ref(execution_order_id)

    event_row = TradingViewWebhookEvent(
        dedupe_key=dedupe_key,
        raw_symbol=raw_sym[:48],
        canonical_symbol=canonical[:32],
        market=market[:24],
        interval=interval[:16],
        signal_type=sig_type[:48],
        direction=direction[:16],
        trigger_price=round(px, 4),
        stop_loss_price=round(stop_px, 4) if stop_px else None,
        target_1_price=round(t1_px, 4) if t1_px else None,
        target_2_price=round(t2_px, 4) if t2_px else None,
        verdict=final_verdict,
        status=status_str,
        execution_policy="HUMAN_CONFIRM_REQUIRED",
        auto_executed=False,
        source_mode="LOCAL_SIMULATION" if is_admin_simulation else "EXTERNAL_WEBHOOK",
        execution_order_id=execution_order_id,
        ledger_entry_id=ledger_id,
        execution_order_ref_status=execution_order_ref_status,
        raw_payload_json=raw_payload_json,
        raw_payload_sha256=raw_payload_sha256,
        bar_time_utc=bar_time_utc,
        bar_time_skew_seconds=bar_time_skew_seconds,
        blocking_reasons_json=json.dumps(blocking_reasons, ensure_ascii=False),
        risk_guard_json=json.dumps(
            {
                "allowed": risk_dict["allowed"],
                "verdict": risk_verdict,
                "size_multiplier": risk_dict["size_multiplier"],
                "summary": risk_dict["summary"],
            },
            ensure_ascii=False,
        ),
        veto_json=json.dumps(
            {
                "decision": veto_dec,
                "verdict": veto_verdict,
                "risk_score": veto_dict.get("risk_score"),
                "reason": veto_dict.get("reason"),
            },
            ensure_ascii=False,
        ),
        laws_json=json.dumps(
            {
                "verdict": laws_verdict,
                "size_factor": laws_dict.get("size_factor"),
                "ev_r": laws_nums.get("ev_r"),
                "calibrated_p_win": laws_nums.get("p_win_calibrated"),
                "summary": laws_dict.get("summary"),
                "blocking_reasons": laws_failed_details,
                "warnings": laws_cut_details,
            },
            ensure_ascii=False,
        ),
        trade_plan_json=json.dumps(trade_plan, ensure_ascii=False),
        note=note_clean,
        received_at=now_utc.replace(tzinfo=None),
    )

    db = SessionLocal()
    try:
        db.add(event_row)
        db.commit()
        db.refresh(event_row)
        serialized = _serialize_event(event_row)
    except Exception:
        db.rollback()
        # Race-safe idempotent fallback on unique dedupe_key
        race_existing = db.query(TradingViewWebhookEvent).filter_by(dedupe_key=dedupe_key).first()
        if race_existing is not None:
            return {
                "duplicate": True,
                "human_confirm_required": True,
                "auto_executed": False,
                "event": _serialize_event(race_existing),
            }
        raise
    finally:
        db.close()

    return {
        "duplicate": False,
        "human_confirm_required": True,
        "auto_executed": False,
        "event": serialized,
    }
