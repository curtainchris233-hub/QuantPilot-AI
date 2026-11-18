from sqlalchemy import Column, Integer, String, Float, DateTime, Text
from datetime import datetime
from database import Base

class ScoreRecord(Base):
    __tablename__ = "score_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), index=True, nullable=False)
    date = Column(String(32), index=True, nullable=False)  # YYYY-MM-DD
    investment_score = Column(Float, nullable=False)  # 0 - 100
    timing_score = Column(Float, nullable=False)      # 0 - 100
    risk_score = Column(Float, nullable=False)        # 0 - 100 (higher = more risk)
    composite_score = Column(Float, nullable=False)   # 0 - 100
    
    # JSON serialized fields
    breakdown_json = Column(Text, nullable=True)
    calculation_trace_json = Column(Text, nullable=True)
    weights_json = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
