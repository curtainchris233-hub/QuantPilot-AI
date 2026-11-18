"""Centralized configuration for QuantPilot AI Backend.

Supports zero-config standalone startup (SQLite + in-memory TTL cache) and
production dual-mode upgrade (PostgreSQL/TimescaleDB + Redis) via environment
variables or `.env`.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
WORKSPACE_ROOT = REPO_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="QP_",
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Dual-mode database: default SQLite in backend/data/quantpilot.db
    database_url: str = Field(
        default_factory=lambda: f"sqlite:///{(BACKEND_ROOT / 'data' / 'quantpilot.db').as_posix()}"
    )

    # Dual-mode cache: empty -> in-memory TTL LRU; redis://... -> Redis with fallback
    redis_url: str = ""

    # Optional upstream adapters (auto-probed if sibling repos exist)
    vibe_research_path: Optional[str] = None
    vibe_trading_path: Optional[str] = None
    uzi_skill_path: Optional[str] = None

    # Configurable LLM endpoint (server-side only, never exposed raw to UI)
    llm_provider: str = "openai_compatible"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""

    # Optional data provider API keys
    finnhub_api_key: str = ""
    tiingo_api_key: str = ""
    fmp_api_key: str = ""
    alphavantage_api_key: str = ""
    tushare_token: str = ""

    # Scheduler settings
    scheduler_enabled: bool = True
    scheduler_interval_minutes: int = 30
    daily_brief_cron_hour_bjt: int = 8

    # Rate limit (requests per minute per client IP)
    rate_limit_per_minute: int = 180

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith(("postgresql://", "postgres://"))

    def resolve_upstream_path(self, configured: Optional[str], default_sibling: str) -> Optional[Path]:
        candidates: List[Path] = []
        if configured:
            p = Path(configured)
            candidates.append(p if p.is_absolute() else (REPO_ROOT / p).resolve())
        candidates.append((WORKSPACE_ROOT / default_sibling).resolve())
        for c in candidates:
            if c.exists() and c.is_dir():
                return c
        return None

    @property
    def resolved_vibe_research(self) -> Optional[Path]:
        return self.resolve_upstream_path(self.vibe_research_path, "Vibe-Research")

    @property
    def resolved_vibe_trading(self) -> Optional[Path]:
        return self.resolve_upstream_path(self.vibe_trading_path, "Vibe-Trading")

    @property
    def resolved_uzi_skill(self) -> Optional[Path]:
        return self.resolve_upstream_path(self.uzi_skill_path, "UZI-Skill")


settings = Settings()


def mask_secret(secret: Optional[str]) -> str:
    """Mask sensitive tokens so raw keys are never leaked to the frontend."""
    if not secret:
        return ""
    s = secret.strip()
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}{'*' * (len(s) - 8)}{s[-4:]}"
