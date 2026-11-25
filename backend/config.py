import os
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent

class Settings(BaseSettings):
    APP_NAME: str = "QuantPilot AI"
    APP_VERSION: str = "2.1.0"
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


def resolve_llm_config() -> dict:
    """Resolve active server-side LLM configuration from settings and environment."""
    provider = (
        (os.environ.get("DEFAULT_LLM_PROVIDER") or settings.DEFAULT_LLM_PROVIDER or "deepseek")
        .strip()
        .lower()
    )
    meta = _LLM_PROVIDER_DEFAULTS.get(provider, _LLM_PROVIDER_DEFAULTS["openai_compatible"])
    key_attr = meta["key_attr"]

    provider_key = (os.environ.get(key_attr) or getattr(settings, key_attr, "") or "").strip()
    generic_key = (os.environ.get("LLM_API_KEY") or settings.LLM_API_KEY or "").strip()
    api_key = provider_key or generic_key

    base_url = (
        (os.environ.get("LLM_BASE_URL") or settings.LLM_BASE_URL or meta["base_url"])
        .strip()
        .rstrip("/")
    )
    model = (os.environ.get("LLM_MODEL") or settings.LLM_MODEL or meta["model"]).strip()

    try:
        timeout_val = float(os.environ.get("LLM_TIMEOUT_SECONDS") or settings.LLM_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout_val = 15.0

    configured = bool(api_key)
    return {
        "configured": configured,
        "provider": provider if configured else None,
        "model": model if configured else None,
        "base_url": base_url,
        "api_key": api_key,
        "timeout_seconds": max(1.0, min(60.0, timeout_val)),
    }


settings = Settings()
os.makedirs(BASE_DIR / "data", exist_ok=True)
