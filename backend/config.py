import logging
import os
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import AliasChoices, Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent
_DEFAULT_SQLITE_URL = f"sqlite:///{BASE_DIR}/data/quantpilot.db"
_DEFAULT_REPO_SQLITE_LITERALS = frozenset(
    {
        _DEFAULT_SQLITE_URL,
        "sqlite:///./data/quantpilot.db",
        "sqlite:///data/quantpilot.db",
        "sqlite:///./backend/data/quantpilot.db",
        "sqlite:///backend/data/quantpilot.db",
    }
)

VALID_RUNTIME_MODES = frozenset({"cloud", "local_research", "development"})


def normalize_runtime_mode(raw: Optional[str], environment: Optional[str] = None) -> str:
    """Normalize runtime mode into canonical 'cloud' | 'local_research' | 'development'."""
    cleaned = str(raw or "").strip()
    if cleaned:
        norm = cleaned.lower().replace("-", "_")
        if norm == "local_research":
            return "local_research"
        if norm in ("cloud", "production", "prod"):
            return "cloud"
        if norm in ("development", "dev", "local_dev"):
            return "development"
        raise ValueError(
            f"Unsupported RUNTIME_MODE: {raw!r}. Expected 'cloud', 'local_research', or 'development'."
        )
    env_norm = str(environment or "development").strip().lower()
    return "cloud" if env_norm == "production" else "development"


def sqlite_url_for_path(db_path: Path | str) -> str:
    """Construct a POSIX-normalized SQLite SQLAlchemy URL without percent-encoding CJK characters."""
    resolved = Path(db_path).expanduser().resolve()
    return f"sqlite:///{resolved.as_posix()}"


def _is_default_repo_sqlite_url(url: Optional[str]) -> bool:
    """Return True if url is empty or points to the default repo/template quantpilot.db file."""
    cleaned = str(url or "").strip()
    if not cleaned:
        return True
    if cleaned in _DEFAULT_REPO_SQLITE_LITERALS:
        return True
    if not cleaned.lower().startswith("sqlite:///"):
        return False
    raw_path = cleaned[len("sqlite:///") :].split("?", 1)[0].strip()
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file::memory:"):
        return False
    default_targets = {
        (BASE_DIR / "data" / "quantpilot.db").resolve(),
        (BASE_DIR.parent / "data" / "quantpilot.db").resolve(),
    }
    candidate = Path(raw_path).expanduser()
    if candidate.is_absolute():
        return candidate.resolve() in default_targets
    for anchor in (Path.cwd(), BASE_DIR, BASE_DIR.parent):
        if (anchor / candidate).resolve() in default_targets:
            return True
    return False


def _read_repo_version(default: str = "4.6.0") -> str:
    """Read the canonical semantic version from the repository root VERSION file."""
    for candidate in (BASE_DIR.parent / "VERSION", BASE_DIR / "VERSION"):
        try:
            if candidate.is_file():
                val = candidate.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            continue
    return default


_REPO_VERSION = _read_repo_version()


class Settings(BaseSettings):
    APP_NAME: str = "QuantPilot AI"
    APP_VERSION: str = _REPO_VERSION
    ENVIRONMENT: str = "development"
    RUNTIME_MODE: str = ""
    DEBUG: bool = False
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Local research & data toolkit routing (v8.0)
    QUANTPILOT_DATA_ENV: str = ""
    QUANTPILOT_DATA_PROFILE: str = ""
    ALLOW_TIER_D_PROVIDERS: bool = False

    # Desktop / Local Research OS UserData directory & per-launch loopback session token (v4.5 D02)
    QUANTPILOT_USER_DATA_DIR: str = Field(
        default="",
        validation_alias=AliasChoices("QUANTPILOT_USER_DATA_DIR", "QP_DATA_DIR"),
    )
    LOCAL_SESSION_TOKEN: str = ""

    # Database
    DATABASE_URL: str = _DEFAULT_SQLITE_URL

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
    UNIVERSE_SCAN_ENABLED: bool = True
    UNIVERSE_SCAN_INTERVAL_MINUTES: int = 240

    # Free-Tier Cloud Integrations (Optional — local fallbacks used when unset)
    UPSTASH_REDIS_REST_URL: str = ""
    UPSTASH_REDIS_REST_TOKEN: str = ""
    R2_ENDPOINT: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET: str = ""
    RESEND_API_KEY: str = ""
    RESEND_WEBHOOK_SECRET: str = ""  # Svix signing secret (whsec_...) for delivery receipts
    RESEND_WEBHOOK_TOLERANCE_SECONDS: int = 300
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
    POLYGON_API_KEY: str = ""
    FMP_API_KEY: str = ""
    ALPHA_VANTAGE_API_KEY: str = ""

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000"
    ]

    _runtime_mode_explicit: bool = PrivateAttr(default=False)
    _initial_default_runtime_mode: Optional[str] = PrivateAttr(default=None)
    _initial_user_data_dir: str = PrivateAttr(default="")

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @model_validator(mode="after")
    def _finalize_runtime_and_user_data_paths(self) -> "Settings":
        was_explicit = bool(self.RUNTIME_MODE.strip()) or (
            "RUNTIME_MODE" in self.model_fields_set and bool(str(self.RUNTIME_MODE or "").strip())
        )
        resolved_mode = normalize_runtime_mode(self.RUNTIME_MODE, self.ENVIRONMENT)
        self._runtime_mode_explicit = was_explicit
        self._initial_default_runtime_mode = None if was_explicit else resolved_mode
        self.RUNTIME_MODE = resolved_mode

        if self.RUNTIME_MODE == "local_research":
            # Desktop local research mode MUST NEVER run cloud cron/monitor schedulers (Manual §9.1)
            self.ENABLE_SCHEDULER = False

        raw_udir = str(self.QUANTPILOT_USER_DATA_DIR or "").strip()
        self._initial_user_data_dir = raw_udir
        if raw_udir:
            user_dir = Path(raw_udir).expanduser().resolve()
            for sub in ("state", "market_parquet", "logs", "backups"):
                (user_dir / sub).mkdir(parents=True, exist_ok=True)
            self.QUANTPILOT_USER_DATA_DIR = str(user_dir)
            env_db = os.environ.get("DATABASE_URL", "").strip()
            has_custom_env_db = bool(env_db) and not _is_default_repo_sqlite_url(env_db)
            has_custom_self_db = not _is_default_repo_sqlite_url(self.DATABASE_URL)
            if not has_custom_env_db and not has_custom_self_db:
                self.DATABASE_URL = sqlite_url_for_path(user_dir / "state" / "quantpilot_local.db")
        return self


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
        from database import SessionLocal, ensure_settings_tables
        from models.setting import AppSetting

        ensure_settings_tables()
        db = SessionLocal()
        try:
            row = db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
            if row and row.value_json:
                parsed = json.loads(row.value_json)
                if isinstance(parsed, dict):
                    enc = str(parsed.get("api_key_encrypted") or "").strip()
                    if enc:
                        try:
                            from trading.vault import CredentialVault

                            dec = CredentialVault().decrypt_dict(enc)
                            parsed["api_key"] = str(dec.get("api_key") or "").strip()
                        except Exception:
                            parsed["api_key"] = ""
                    return parsed
        finally:
            db.close()
    except Exception:
        return {}
    return {}


def save_llm_settings(payload: dict) -> dict:
    """Validate and persist server-side LLM configuration with Fernet-encrypted API key & SSRF check."""
    import json
    from datetime import datetime, timezone
    from database import SessionLocal, ensure_settings_tables
    from models.setting import AppSetting, LOCAL_AUTHORITATIVE
    from security.url_guard import validate_outbound_url
    from trading.vault import CredentialVault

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
        if base_url:
            base_url = validate_outbound_url(base_url, label="大模型接口地址").rstrip("/")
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

    encrypted_key = CredentialVault().encrypt_dict({"api_key": saved_key}) if saved_key else ""
    now_iso = datetime.now(timezone.utc).isoformat()
    record = {
        "provider": provider,
        "base_url": base_url or meta["base_url"],
        "model": model or meta["model"],
        "timeout_seconds": timeout_val,
        "api_key_encrypted": encrypted_key,
        "updated_at": now_iso,
    }

    ensure_settings_tables()
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
        serialized = json.dumps(record, ensure_ascii=False)
        if row is None:
            db.add(
                AppSetting(
                    key=LLM_SETTING_ROW_KEY,
                    value_json=serialized,
                    scope=LOCAL_AUTHORITATIVE,
                )
            )
        else:
            row.value_json = serialized
            row.scope = LOCAL_AUTHORITATIVE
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
    vault_llm_key = ""
    vault_llm_cfg: dict = {}
    if not saved_key:
        try:
            from services.service_connections import (
                get_decrypted_provider_credentials,
                get_provider_public_config,
            )

            vault_llm_key = str(get_decrypted_provider_credentials("llm").get("api_key") or "").strip()
            vault_llm_cfg = get_provider_public_config("llm") or {}
        except Exception:
            vault_llm_key = ""
            vault_llm_cfg = {}

    if not str(saved.get("provider") or "").strip() and vault_llm_cfg.get("provider"):
        provider = str(vault_llm_cfg.get("provider") or "").strip().lower() or provider
        meta = _LLM_PROVIDER_DEFAULTS.get(provider, _LLM_PROVIDER_DEFAULTS["openai_compatible"])
        key_attr = meta["key_attr"]

    env_provider_key = (os.environ.get(key_attr) or getattr(settings, key_attr, "") or "").strip()
    env_generic_key = (os.environ.get("LLM_API_KEY") or settings.LLM_API_KEY or "").strip()

    if saved_key:
        api_key = saved_key
        key_source = "saved"
    elif vault_llm_key:
        api_key = vault_llm_key
        key_source = "vault"
    elif env_provider_key or env_generic_key:
        api_key = env_provider_key or env_generic_key
        key_source = "env"
    else:
        api_key = ""
        key_source = "none"

    base_url = (
        str(saved.get("base_url") or "").strip()
        or str(vault_llm_cfg.get("base_url") or "").strip()
        or (os.environ.get("LLM_BASE_URL") or settings.LLM_BASE_URL or meta["base_url"]).strip()
    ).rstrip("/")
    model = (
        str(saved.get("model") or "").strip()
        or str(vault_llm_cfg.get("model") or "").strip()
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
        "scope": "LOCAL_AUTHORITATIVE",
    }


def get_effective_runtime_mode(cfg: Optional[Settings] = None) -> str:
    """Resolve active runtime mode dynamically, honoring both env overrides and monkeypatches."""
    s = cfg or settings
    if cfg is None:
        env_raw = os.environ.get("RUNTIME_MODE", "").strip()
        if env_raw:
            return normalize_runtime_mode(env_raw, s.ENVIRONMENT)
    raw_attr = str(getattr(s, "RUNTIME_MODE", "") or "").strip()
    init_default = getattr(s, "_initial_default_runtime_mode", None)
    if init_default is not None and raw_attr == init_default:
        return normalize_runtime_mode("", s.ENVIRONMENT)
    return normalize_runtime_mode(raw_attr, s.ENVIRONMENT)


def get_runtime_mode(cfg: Optional[Settings] = None) -> str:
    """Alias for get_effective_runtime_mode."""
    return get_effective_runtime_mode(cfg)


def is_scheduler_enabled(cfg: Optional[Settings] = None) -> bool:
    """Return False unconditionally in local_research mode; otherwise honor ENABLE_SCHEDULER."""
    if get_effective_runtime_mode(cfg) == "local_research":
        return False
    s = cfg or settings
    return bool(getattr(s, "ENABLE_SCHEDULER", True))


def resolve_user_data_dir(cfg: Optional[Settings] = None) -> Optional[Path]:
    """Resolve optional OS user-data directory from QUANTPILOT_USER_DATA_DIR or QP_DATA_DIR."""
    if cfg is not None:
        raw = str(getattr(cfg, "QUANTPILOT_USER_DATA_DIR", "") or "").strip()
        return Path(raw).expanduser().resolve() if raw else None

    init_val = getattr(settings, "_initial_user_data_dir", "")
    attr_val = str(getattr(settings, "QUANTPILOT_USER_DATA_DIR", "") or "").strip()
    if attr_val and attr_val != init_val:
        return Path(attr_val).expanduser().resolve()

    env_val = (
        os.environ.get("QUANTPILOT_USER_DATA_DIR", "").strip()
        or os.environ.get("QP_DATA_DIR", "").strip()
    )
    if env_val:
        return Path(env_val).expanduser().resolve()

    if attr_val:
        return Path(attr_val).expanduser().resolve()
    return None


def get_user_data_paths(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Dict[str, Path]:
    """Resolve canonical local state/market_parquet/vault/logs/backups paths."""
    user_dir = resolve_user_data_dir(cfg)
    if user_dir is not None:
        state_dir = user_dir / "state"
        market_parquet_dir = user_dir / "market_parquet"
        logs_dir = user_dir / "logs"
        backups_dir = user_dir / "backups"
        if ensure_dirs:
            for d in (user_dir, state_dir, market_parquet_dir, logs_dir, backups_dir):
                d.mkdir(parents=True, exist_ok=True)
        return {
            "root": user_dir,
            "state_dir": state_dir,
            "sqlite_db": state_dir / "quantpilot_local.db",
            "market_parquet_dir": market_parquet_dir,
            "vault_key_path": state_dir / "vault.key",
            "logs_dir": logs_dir,
            "log_file": logs_dir / "quantpilot_local.log",
            "backups_dir": backups_dir,
        }

    legacy_root = (BASE_DIR / "data").resolve()
    if ensure_dirs:
        legacy_root.mkdir(parents=True, exist_ok=True)
    return {
        "root": legacy_root,
        "state_dir": legacy_root,
        "sqlite_db": legacy_root / "quantpilot.db",
        "market_parquet_dir": legacy_root / "r2_local",
        "vault_key_path": legacy_root / "vault.key",
        "logs_dir": legacy_root / "logs",
        "log_file": legacy_root / "logs" / "quantpilot.log",
        "backups_dir": legacy_root / "backups",
    }


def resolve_user_data_paths(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Dict[str, Path]:
    """Alias for get_user_data_paths."""
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)


def get_sqlite_db_path(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Path:
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)["sqlite_db"]


def get_local_parquet_dir(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Path:
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)["market_parquet_dir"]


def get_vault_key_path(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Path:
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)["vault_key_path"]


def get_logs_dir(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Path:
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)["logs_dir"]


def get_backups_dir(cfg: Optional[Settings] = None, *, ensure_dirs: bool = True) -> Path:
    return get_user_data_paths(cfg, ensure_dirs=ensure_dirs)["backups_dir"]


def configure_local_file_logging(cfg: Optional[Settings] = None) -> Optional[Path]:
    """Attach an idempotent UTF-8 FileHandler into <user_data_dir>/logs when configured."""
    if resolve_user_data_dir(cfg) is None:
        return None
    paths = get_user_data_paths(cfg, ensure_dirs=True)
    log_file = paths["log_file"]
    root_logger = logging.getLogger()

    for handler in list(root_logger.handlers):
        existing_target = getattr(handler, "_quantpilot_user_log_path", None)
        if existing_target is not None:
            if Path(existing_target) == log_file:
                return log_file
            root_logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass

    file_handler = logging.FileHandler(str(log_file), encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    setattr(file_handler, "_quantpilot_user_log_path", str(log_file))
    root_logger.addHandler(file_handler)
    logging.getLogger("QuantPilot").info(
        "Initialized local workstation file logging at userData logs directory."
    )
    file_handler.flush()
    return log_file


settings = Settings()
if settings.DATABASE_URL.startswith("sqlite") and not settings.QUANTPILOT_USER_DATA_DIR.strip():
    os.makedirs(BASE_DIR / "data", exist_ok=True)
