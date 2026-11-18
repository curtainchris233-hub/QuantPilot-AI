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

    # LLM Settings
    DEFAULT_LLM_PROVIDER: str = "deepseek"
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

settings = Settings()
os.makedirs(BASE_DIR / "data", exist_ok=True)
