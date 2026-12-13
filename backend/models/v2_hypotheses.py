"""QuantPilot AI 2.0 3-Table Immutable Investment Hypothesis Ledger (ADR-08 / QP2-ARCH-08 §6).

Tables:
  1. `investment_hypotheses` — immutable core thesis, objective invalidation rules DSL,
     cross-workspace linkage columns, and SHA-256 `frozen_judgment_hash`.
  2. `hypothesis_check_runs` — append-only periodic deterministic verification log.
  3. `hypothesis_postmortems` — editable post-trade reflection & attribution table
     physically decoupled from the immutable hypothesis thesis.

Immutability enforcement:
  `ensure_v2_hypothesis_tables(engine)` creates all 3 tables AND installs a SQLite
  `BEFORE UPDATE` trigger raising `IMMUTABLE_THESIS_ERROR` on any attempt to mutate
  `thesis_text`, `invalidation_rules_json`, or `frozen_judgment_hash`.

Objective rule governance:
  `SCORE_3D_BREACH` (and any subjective composite score trigger) is strictly rejected.
  Only the 7 canonical objective rule types are permitted:
    `PRICE_BELOW`, `PRICE_ABOVE`, `STRUCTURE_BREAK`, `EMA_LOSS`,
    `GROSS_MARGIN_BELOW`, `REGIME_SHIFT`, `EVENT_RISK`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence
import uuid

from sqlalchemy import Column, Float, ForeignKey, Integer, String, Text, text as sa_text

import database
from database import Base

IMMUTABLE_THESIS_ERROR_CODE = "IMMUTABLE_THESIS_ERROR"

VALID_HYPOTHESIS_DIRECTIONS = frozenset({"BULL", "BEAR", "WATCH"})
_DIRECTION_ALIASES: Dict[str, str] = {
    "BULL": "BULL",
    "LONG": "BULL",
    "BUY": "BULL",
    "BEAR": "BEAR",
    "SHORT": "BEAR",
    "SELL": "BEAR",
    "WATCH": "WATCH",
    "NEUTRAL": "WATCH",
}

VALID_HYPOTHESIS_STATUSES = frozenset(
    {
        "ACTIVE",
        "WARNING",
        "INVALIDATED",
        "REALIZED",
        "EXPIRED",
        "CLOSED_POSTMORTEM",
    }
)

VALID_HYPOTHESIS_BOOK_TYPES = frozenset(
    {
        "RESEARCH_ONLY",
        "LOCAL_PAPER",
        "SHADOW_VIRTUAL",
        "MANUAL_IMPORTED",
        "BROKER_READONLY",
    }
)

FORBIDDEN_INVALIDATION_RULE_TYPES = frozenset(
    {
        "SCORE_3D_BREACH",
        "SCORE_6D_BREACH",
        "COMPOSITE_SCORE_BREACH",
        "SUBJECTIVE_SCORE_BREACH",
    }
)

ALLOWED_INVALIDATION_RULE_TYPES = frozenset(
    {
        "PRICE_BELOW",
        "PRICE_ABOVE",
        "STRUCTURE_BREAK",
        "EMA_LOSS",
        "GROSS_MARGIN_BELOW",
        "REGIME_SHIFT",
        "EVENT_RISK",
    }
)

VALID_POSTMORTEM_ATTRIBUTIONS = frozenset(
    {
        "THESIS_RIGHT_TIMING_RIGHT",
        "THESIS_RIGHT_TIMING_WRONG",
        "THESIS_WRONG_FUNDAMENTAL",
        "VALUATION_COMPRESSION",
        "REGIME_SHIFT",
        "UNFORESEEN_BLACK_SWAN",
        "EXECUTION_DISCIPLINE",
        "UNATTRIBUTED",
    }
)

_NUMERIC_THRESHOLD_RULES = frozenset(
    {
        "PRICE_BELOW",
        "PRICE_ABOVE",
        "GROSS_MARGIN_BELOW",
    }
)

IMMUTABLE_HYPOTHESIS_FIELDS = frozenset(
    {
        "thesis_text",
        "invalidation_rules",
        "invalidation_rules_json",
        "frozen_judgment_hash",
        "anchor_price",
    }
)


class InvalidationRuleError(ValueError):
    """Raised when an invalidation rule violates QuantPilot 2.0 objective-evidence rules."""

    def __init__(self, message: str, *, code: str = "INVALID_INVALIDATION_RULE") -> None:
        super().__init__(message)
        self.code = code


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_hypothesis_direction(raw: Any) -> str:
    key = str(raw or "").strip().upper()
    mapped = _DIRECTION_ALIASES.get(key)
    if not mapped:
        raise ValueError(
            f"Unsupported hypothesis direction {raw!r}; expected one of {sorted(VALID_HYPOTHESIS_DIRECTIONS)}"
        )
    return mapped


def normalize_hypothesis_book_type(raw: Any) -> str:
    key = str(raw or "RESEARCH_ONLY").strip().upper()
    if key not in VALID_HYPOTHESIS_BOOK_TYPES:
        raise ValueError(
            f"Unsupported book_type {raw!r}; expected one of {sorted(VALID_HYPOTHESIS_BOOK_TYPES)}"
        )
    return key


def normalize_hypothesis_status(raw: Any) -> str:
    key = str(raw or "ACTIVE").strip().upper()
    if key not in VALID_HYPOTHESIS_STATUSES:
        raise ValueError(
            f"Unsupported hypothesis status {raw!r}; expected one of {sorted(VALID_HYPOTHESIS_STATUSES)}"
        )
    return key


def validate_invalidation_rules(rules: Any) -> List[Dict[str, Any]]:
    """Validate objective invalidation rules; strictly reject `SCORE_3D_BREACH`."""
    if not isinstance(rules, Sequence) or isinstance(rules, (str, bytes)) or len(rules) == 0:
        raise InvalidationRuleError(
            "At least one objective invalidation rule is required.",
            code="EMPTY_INVALIDATION_RULES",
        )

    cleaned: List[Dict[str, Any]] = []
    for idx, raw_rule in enumerate(rules):
        if not isinstance(raw_rule, Mapping):
            raise InvalidationRuleError(
                f"Invalidation rule at index {idx} must be a JSON object.",
                code="INVALID_INVALIDATION_RULE",
            )
        raw_type = str(raw_rule.get("type") or raw_rule.get("rule_type") or "").strip().upper()
        if not raw_type:
            raise InvalidationRuleError(
                f"Invalidation rule at index {idx} is missing required 'type'.",
                code="INVALID_INVALIDATION_RULE",
            )
        if raw_type in FORBIDDEN_INVALIDATION_RULE_TYPES or "SCORE_3D" in raw_type or "SCORE_6D" in raw_type:
            raise InvalidationRuleError(
                f"Forbidden subjective rule type '{raw_type}': SCORE_3D_BREACH is permanently "
                "removed in QuantPilot AI 2.0. Use objective evidence rules only.",
                code="FORBIDDEN_SUBJECTIVE_RULE",
            )
        if raw_type not in ALLOWED_INVALIDATION_RULE_TYPES:
            raise InvalidationRuleError(
                f"Unsupported invalidation rule type {raw_type!r}. "
                f"Allowed objective types: {sorted(ALLOWED_INVALIDATION_RULE_TYPES)}.",
                code="INVALID_INVALIDATION_RULE",
            )

        canonical_rule: Dict[str, Any] = {"type": raw_type}
        threshold_raw = raw_rule.get("threshold") if "threshold" in raw_rule else raw_rule.get("value")
        if raw_type in _NUMERIC_THRESHOLD_RULES:
            if threshold_raw is None or isinstance(threshold_raw, bool):
                raise InvalidationRuleError(
                    f"Rule '{raw_type}' at index {idx} requires a numeric 'threshold'.",
                    code="INVALID_INVALIDATION_RULE",
                )
            try:
                threshold_f = float(threshold_raw)
            except (TypeError, ValueError) as exc:
                raise InvalidationRuleError(
                    f"Rule '{raw_type}' at index {idx} has non-numeric threshold {threshold_raw!r}.",
                    code="INVALID_INVALIDATION_RULE",
                ) from exc
            if not math.isfinite(threshold_f):
                raise InvalidationRuleError(
                    f"Rule '{raw_type}' at index {idx} has non-finite threshold.",
                    code="INVALID_INVALIDATION_RULE",
                )
            canonical_rule["threshold"] = threshold_f
        elif threshold_raw is not None:
            canonical_rule["threshold"] = threshold_raw

        for extra_key in ("timeframe", "period", "regime", "description", "note", "drawing_id", "event"):
            if extra_key in raw_rule and raw_rule[extra_key] is not None:
                canonical_rule[extra_key] = raw_rule[extra_key]

        cleaned.append(canonical_rule)

    return cleaned


def canonical_rules_json(rules: Sequence[Mapping[str, Any]]) -> str:
    return json.dumps(list(rules), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_frozen_judgment_hash(
    thesis_text: str,
    invalidation_rules: Sequence[Mapping[str, Any]] | str,
    anchor_price: Optional[float] = None,
) -> str:
    """Compute deterministic SHA-256 digest over immutable thesis, invalidation rules, and anchor price."""
    rules_serialized = (
        invalidation_rules
        if isinstance(invalidation_rules, str)
        else canonical_rules_json(invalidation_rules)
    )
    price_norm: Optional[str] = None
    if anchor_price is not None:
        pf = float(anchor_price)
        if math.isfinite(pf):
            price_norm = f"{pf:.8f}"
    canonical_payload = json.dumps(
        {
            "thesis_text": str(thesis_text),
            "invalidation_rules_json": rules_serialized,
            "anchor_price": price_norm,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


def generate_hypothesis_id(symbol: str) -> str:
    clean_sym = "".join(ch for ch in str(symbol or "sym").lower() if ch.isalnum())[:12] or "sym"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"hyp_{stamp}_{clean_sym}_{uuid.uuid4().hex[:8]}"


class InvestmentHypothesis(Base):
    """Table 1: Immutable investment hypothesis snapshot with cross-workspace linkage."""

    __tablename__ = "investment_hypotheses"

    id = Column(String(64), primary_key=True)
    symbol = Column(String(32), index=True, nullable=False)
    direction = Column(String(16), nullable=False)
    thesis_text = Column(Text, nullable=False)
    invalidation_rules_json = Column(Text, nullable=False)
    horizon_days = Column(Integer, nullable=False, default=90)
    status = Column(String(32), index=True, nullable=False, default="ACTIVE")
    book_type = Column(String(32), index=True, nullable=False, default="RESEARCH_ONLY")
    linked_snapshot_id = Column(String(128), index=True, nullable=True)
    linked_opportunity_id = Column(String(128), index=True, nullable=True)
    linked_plan_id = Column(String(128), index=True, nullable=True)
    linked_trade_ids_json = Column(Text, nullable=False, default="[]")
    anchor_price = Column(Float, nullable=True)
    frozen_judgment_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(40), nullable=False, default=utc_now_iso)


class HypothesisCheckRun(Base):
    """Table 2: Append-only deterministic rule evaluation runs for a hypothesis."""

    __tablename__ = "hypothesis_check_runs"

    id = Column(String(64), primary_key=True)
    hypothesis_id = Column(
        String(64),
        ForeignKey("investment_hypotheses.id"),
        index=True,
        nullable=False,
    )
    checked_at_utc = Column(String(40), nullable=False, default=utc_now_iso)
    outcome = Column(String(32), nullable=False)
    details_json = Column(Text, nullable=False, default="{}")


class HypothesisPostmortem(Base):
    """Table 3: Decoupled, editable post-trade reflection & attribution record."""

    __tablename__ = "hypothesis_postmortems"

    id = Column(String(64), primary_key=True)
    hypothesis_id = Column(
        String(64),
        ForeignKey("investment_hypotheses.id"),
        unique=True,
        index=True,
        nullable=False,
    )
    note_text = Column(Text, nullable=False)
    attribution_tag = Column(String(64), nullable=False, default="UNATTRIBUTED")
    updated_at_utc = Column(String(40), nullable=False, default=utc_now_iso)


_SQLITE_IMMUTABILITY_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_investment_hypotheses_immutable
BEFORE UPDATE ON investment_hypotheses
FOR EACH ROW
WHEN (
    NEW.thesis_text IS NOT OLD.thesis_text
    OR NEW.invalidation_rules_json IS NOT OLD.invalidation_rules_json
    OR NEW.frozen_judgment_hash IS NOT OLD.frozen_judgment_hash
)
BEGIN
    SELECT RAISE(
        ABORT,
        'IMMUTABLE_THESIS_ERROR: thesis_text, invalidation_rules_json, and frozen_judgment_hash cannot be modified after creation'
    );
END;
"""


def ensure_v2_hypothesis_tables(target_engine: Any = None) -> None:
    """Create the 3-table hypothesis ledger and install the SQLite immutability trigger."""
    eng = target_engine or database.engine
    Base.metadata.create_all(
        bind=eng,
        tables=[
            InvestmentHypothesis.__table__,
            HypothesisCheckRun.__table__,
            HypothesisPostmortem.__table__,
        ],
    )
    if getattr(eng.dialect, "name", "") == "sqlite":
        with eng.begin() as conn:
            conn.execute(sa_text(_SQLITE_IMMUTABILITY_TRIGGER_SQL))


__all__ = [
    "IMMUTABLE_THESIS_ERROR_CODE",
    "VALID_HYPOTHESIS_DIRECTIONS",
    "VALID_HYPOTHESIS_STATUSES",
    "VALID_HYPOTHESIS_BOOK_TYPES",
    "FORBIDDEN_INVALIDATION_RULE_TYPES",
    "ALLOWED_INVALIDATION_RULE_TYPES",
    "VALID_POSTMORTEM_ATTRIBUTIONS",
    "IMMUTABLE_HYPOTHESIS_FIELDS",
    "InvalidationRuleError",
    "InvestmentHypothesis",
    "HypothesisCheckRun",
    "HypothesisPostmortem",
    "utc_now_iso",
    "normalize_hypothesis_direction",
    "normalize_hypothesis_book_type",
    "normalize_hypothesis_status",
    "validate_invalidation_rules",
    "canonical_rules_json",
    "compute_frozen_judgment_hash",
    "generate_hypothesis_id",
    "ensure_v2_hypothesis_tables",
]
