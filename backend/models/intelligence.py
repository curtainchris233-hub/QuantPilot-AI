from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, String, Text
from database import Base


def _utc_now_naive() -> datetime:
    """Return naive UTC datetime matching existing SQLite/PostgreSQL DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MarketNewsItem(Base):
    """Persisted market news & fast-wire headlines for STALE fallback and event lookup."""

    __tablename__ = "market_news_items"

    news_id = Column(String(32), primary_key=True, index=True)
    title = Column(String(512), nullable=False)
    summary = Column(Text, nullable=True)
    url = Column(String(1024), nullable=True)
    source = Column(String(128), nullable=False, default="unknown")
    market = Column(String(32), nullable=False, default="macro", index=True)  # us_equity | hk_equity | a_share | macro
    category = Column(String(64), nullable=False, default="市场动态")
    symbols_json = Column(Text, nullable=False, default="[]")
    published_at = Column(DateTime, nullable=False, default=_utc_now_naive, index=True)
    fetched_at = Column(DateTime, nullable=False, default=_utc_now_naive)


class EventAnalysisCache(Base):
    """Cached evidence-grounded impact analysis per (news_id, mode)."""

    __tablename__ = "event_analysis_cache"

    cache_key = Column(String(64), primary_key=True, index=True)
    news_id = Column(String(32), nullable=False, index=True)
    generation_mode = Column(String(48), nullable=False)
    payload_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utc_now_naive)
