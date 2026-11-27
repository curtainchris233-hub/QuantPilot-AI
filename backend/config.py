import os
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent

class Settings(BaseSettings):
    APP_NAME: str = "QuantPilot AI"
    APP_VERSION: str = "4.0.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Database
    DATABASE_URL: str = f"sqlite:///{BASE_DIR}/data/quantpilot.db"
    
    # Cache
    REDIS_URL: str = "redis://localhost:6379/0"
    USE_REDIS: bool = False
    DATA_CACHE_TTL_MINUTES: int = 15

    # Quant defaults
    DEFAULT_BENCHMARK: str = "SPY"
    DEFAULT_UNIVERSE: List[str] = [
        "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "SPY", "QQQ"
    ]
    DEFAULT_CN_UNIVERSE: List[str] = [
        "600519.SH", "000001.SZ", "300750.SZ", "510300.SH"
    ]

    # Scheduler & BFF Service Auth (disable in-process scheduler when running standalone worker)
    ENABLE_SCHEDULER: bool = True
    INTERNAL_SERVICE_SECRET: str = ""

    # Free-Tier Cloud Integrations (Optional — local fallbacks used when unset)
    UPSTASH_REDIS_REST_URL: str = ""
    UPSTASH_REDIS_REST_TOKEN: str = ""
    R2_ENDPOINT: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET: str = ""
    RESEND_API_KEY: str = ""
    ALERT_EMAIL_FROM: str = ""
    ALERT_EMAIL_TO: str = ""
    PUSHPLUS_TOKEN: str = ""
    DISCORD_WEBHOOK_URL: str = ""
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    BARK_DEVICE_KEY: str = ""
    BARK_SERVER_URL: str = "https://api.day.app"
    TRADINGVIEW_WEBHOOK_SECRET: str = ""

    # Daily research email delivery (v3.9). Credentials are env-only and never returned by any API.
    EMAIL_PROVIDER: str = "auto"  # auto | resend | smtp | none
    SMTP_HOST: str = ""
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_SSL: str = "auto"  # auto (465 => SSL, else STARTTLS) | true | false
    SMTP_FROM: str = ""
    DAILY_REPORT_ENABLED: bool = True
    DAILY_REPORT_TIME: str = "08:00"
    DAILY_REPORT_TIMEZONE: str = "Asia/Shanghai"
    DAILY_REPORT_MARKETS: str = "CN,HK,US,CRYPTO"
    DAILY_REPORT_RECIPIENTS: str = ""  # falls back to ALERT_EMAIL_TO
    DAILY_REPORT_MAX_ATTEMPTS: int = 3
    PUBLIC_BASE_URL: str = ""

    # Independent Real-Time Opportunity & Risk Monitor (v4.0 — decoupled from DATA_CACHE_TTL_MINUTES)
    MONITOR_ENABLED: bool = True
    MONITOR_INTERVAL_SECONDS: int = 60
    MONITOR_COOLDOWN_MINUTES: int = 120
    MONITOR_MAX_STALE_SECONDS: int = 900
    MONITOR_NOTIFY_CHANNELS: str = "email,pushplus,telegram,bark,discord,webhook"

    # Upstream Adapters
    ADAPTERS_VR_PATH: str = str(BASE_DIR.parent.parent / "Vibe-Research")
    ADAPTERS_VT_PATH: str = str(BASE_DIR.parent.parent / "Vibe-Trading")
    ADAPTERS_UZI_PATH: str = str(BASE_DIR.parent.parent / "UZI-Skill")

    # LLM Settings (Server-side only — never expose keys in API responses or logs)
    DEFAULT_LLM_PROVIDER: str = "deepseek"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = ""
    LLM_TIMEOUT_SECONDS: float = 15.0
    DEEPSEEK_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""

    # Institutional & Optional Market Data Providers (OpenBB / OpenStock inspired; zero-key works out of the box)
    SEC_EDGAR_USER_AGENT: str = "QuantPilot-AI/3.5 (quantpilot-research@users.noreply.github.com)"
    FINNHUB_API_KEY: str = ""
    FINNHUB_API_KEYS: str = ""
    FRED_API_KEY: str = ""

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000"
    ]

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )


def mask_secret(secret: str | None) -> str:
    """Return a non-reversible masked representation of an API secret."""
    if not secret:
        return ""
    s = str(secret).strip()
    if len(s) <= 8:
        return "***"
    return f"{s[:2]}***{s[-2:]}"


_LLM_PROVIDER_DEFAULTS = {
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "key_attr": "DEEPSEEK_API_KEY",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "key_attr": "OPENAI_API_KEY",
    },
    "openai_compatible": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "key_attr": "OPENAI_API_KEY",
    },
    "anthropic": {
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-3-5-sonnet-latest",
        "key_attr": "ANTHROPIC_API_KEY",
    },
}

LLM_SETTING_ROW_KEY = "llm_runtime_config"


def _load_saved_llm_row() -> dict:
    """Safely load persisted server-side LLM overrides from app_settings if available."""
    try:
        import json
        from database import Base, SessionLocal, engine
        from models.setting import AppSetting

        Base.metadata.create_all(bind=engine, tables=[AppSetting.__table__])
        db = SessionLocal()
        try:
            row = db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
            if row and row.value_json:
                parsed = json.loads(row.value_json)
                if isinstance(parsed, dict):
                    return parsed
        finally:
            db.close()
    except Exception:
        return {}
    return {}


def save_llm_settings(payload: dict) -> dict:
    """Validate and persist server-side LLM configuration without ever returning raw keys."""
    import json
    from datetime import datetime, timezone
    from database import Base, SessionLocal, engine
    from models.setting import AppSetting

    existing = _load_saved_llm_row()
    provider = str(
        payload.get("provider")
        or existing.get("provider")
        or os.environ.get("DEFAULT_LLM_PROVIDER")
        or settings.DEFAULT_LLM_PROVIDER
        or "deepseek"
    ).strip().lower()
    if provider not in _LLM_PROVIDER_DEFAULTS:
        raise ValueError(f"Unsupported LLM provider: {provider!r}")

    meta = _LLM_PROVIDER_DEFAULTS[provider]
    base_url_in = payload.get("base_url")
    if base_url_in is not None:
        base_url = str(base_url_in).strip().rstrip("/")
        if base_url and not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
    else:
        base_url = str(existing.get("base_url") or "").strip().rstrip("/")

    model_in = payload.get("model")
    model = str(model_in).strip() if model_in is not None else str(existing.get("model") or "").strip()

    timeout_in = payload.get("timeout_seconds")
    if timeout_in is not None:
        try:
            timeout_val = float(timeout_in)
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds must be a number") from exc
        if not (1.0 <= timeout_val <= 60.0):
            raise ValueError("timeout_seconds must be between 1 and 60")
    else:
        timeout_val = float(existing.get("timeout_seconds") or settings.LLM_TIMEOUT_SECONDS or 15.0)

    clear_key = bool(payload.get("clear_api_key"))
    raw_key_in = payload.get("api_key")
    if clear_key:
        saved_key = ""
    elif isinstance(raw_key_in, str) and raw_key_in.strip():
        saved_key = raw_key_in.strip()
    else:
        saved_key = str(existing.get("api_key") or "").strip()

    now_iso = datetime.now(timezone.utc).isoformat()
    record = {
        "provider": provider,
        "base_url": base_url or meta["base_url"],
        "model": model or meta["model"],
        "timeout_seconds": timeout_val,
        "api_key": saved_key,
        "updated_at": now_iso,
    }

    Base.metadata.create_all(bind=engine, tables=[AppSetting.__table__])
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
        serialized = json.dumps(record, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=LLM_SETTING_ROW_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return get_llm_settings_public()


def resolve_llm_config() -> dict:
    """Resolve active server-side LLM configuration from persisted settings and environment."""
    saved = _load_saved_llm_row()

    provider = (
        str(saved.get("provider") or "").strip().lower()
        or (os.environ.get("DEFAULT_LLM_PROVIDER") or settings.DEFAULT_LLM_PROVIDER or "deepseek")
        .strip()
        .lower()
    )
    meta = _LLM_PROVIDER_DEFAULTS.get(provider, _LLM_PROVIDER_DEFAULTS["openai_compatible"])
    key_attr = meta["key_attr"]

    saved_key = str(saved.get("api_key") or "").strip()
    env_provider_key = (os.environ.get(key_attr) or getattr(settings, key_attr, "") or "").strip()
    env_generic_key = (os.environ.get("LLM_API_KEY") or settings.LLM_API_KEY or "").strip()

    if saved_key:
        api_key = saved_key
        key_source = "saved"
    elif env_provider_key or env_generic_key:
        api_key = env_provider_key or env_generic_key
        key_source = "env"
    else:
        api_key = ""
        key_source = "none"

    base_url = (
        str(saved.get("base_url") or "").strip()
        or (os.environ.get("LLM_BASE_URL") or settings.LLM_BASE_URL or meta["base_url"]).strip()
    ).rstrip("/")
    model = (
        str(saved.get("model") or "").strip()
        or (os.environ.get("LLM_MODEL") or settings.LLM_MODEL or meta["model"]).strip()
    )

    try:
        timeout_raw = saved.get("timeout_seconds")
        if timeout_raw is None:
            timeout_raw = os.environ.get("LLM_TIMEOUT_SECONDS") or settings.LLM_TIMEOUT_SECONDS
        timeout_val = float(timeout_raw)
    except (TypeError, ValueError):
        timeout_val = 15.0

    configured = bool(api_key)
    return {
        "configured": configured,
        "provider": provider if configured else None,
        "active_provider": provider,
        "model": model if configured else None,
        "active_model": model,
        "base_url": base_url,
        "api_key": api_key,
        "key_source": key_source,
        "timeout_seconds": max(1.0, min(60.0, timeout_val)),
        "updated_at": saved.get("updated_at"),
    }


def get_llm_settings_public() -> dict:
    """Return strictly non-secret LLM configuration metadata safe for API responses."""
    cfg = resolve_llm_config()
    return {
        "configured": bool(cfg["configured"]),
        "provider": cfg["active_provider"],
        "base_url": cfg["base_url"],
        "model": cfg["active_model"],
        "timeout_seconds": cfg["timeout_seconds"],
        "key_source": cfg["key_source"],
        "api_key_masked": mask_secret(cfg["api_key"]),
        "supported_providers": sorted(_LLM_PROVIDER_DEFAULTS.keys()),
        "provider_defaults": {
            k: {"base_url": v["base_url"], "model": v["model"]}
            for k, v in _LLM_PROVIDER_DEFAULTS.items()
        },
        "updated_at": cfg["updated_at"],
    }


settings = Settings()
if settings.DATABASE_URL.startswith("sqlite"):
    os.makedirs(BASE_DIR / "data", exist_ok=True)
