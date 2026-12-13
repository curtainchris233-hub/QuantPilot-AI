"""QuantPilot AI 2.0 — A09 Unified Signal Hub, Deterministic Proximity & Mortality Cascade.

Implements `docs/v2_architecture/06_unified_quant_engine_spec.md` §4.2–§4.3 and
`docs/v2_architecture/07_multi_strategy_and_factor_research.md` §8.3–§8.4:
  - Canonical 6-tuple SHA-256 idempotency key (`compute_a09_idempotency_key`).
  - Deterministic ATR/dimension-normalized proximity evaluator (`evaluate_near_proximity`)
    that never fabricates `0` on null/NaN/non-positive inputs.
  - SQLite-backed `A09SignalHub` (lazily provisioning `v2_unified_signal_events`,
    `v2_strategy_mortality_state`, and `v2_strategy_obituaries`) enforcing:
      1. `RESEARCH_DRAFT` -> `FORMAL` hard block (`A09PermissionError`, HTTP 403 `DRAFT_CANNOT_EMIT_FORMAL`).
      2. `RETIRED_OBITUARY` / `REVOKED_NON_REPRODUCIBLE` -> `FORMAL` hard block
         (`A09PermissionError`, HTTP 403 `RETIRED_STRATEGY_BLOCKED`), while preserving
         100% active `RISK_STOP` delivery even after retirement.
      3. Strict 6-tuple deduplication (`UNIQUE(idempotency_key)`): 100× replay persists
         exactly 1 row with 0 duplicate deliveries.
      4. Atomic mortality cascade (`apply_mortality_cascade`): marks `RETIRED_OBITUARY`,
         appends an immutable obituary, transitions unconfirmed `TRIGGERED`/`NEAR`/`WATCH`
         opportunities (`FORMAL`/`RESEARCH_OBSERVE` only, NEVER `RISK_STOP`) to `EXPIRED`,
         preserves historical scorecards read-only, and strictly preserves `n_trials_after == n_trials_before`.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy import text

import database

VALID_A09_CHANNELS = frozenset({"FORMAL", "RESEARCH_OBSERVE", "RISK_STOP"})
RETIRED_LIFECYCLE_STAGES = frozenset({"RETIRED_OBITUARY", "REVOKED_NON_REPRODUCIBLE"})
EXPIRABLE_UNCONFIRMED_STATUSES = ("TRIGGERED", "NEAR", "WATCH")


class A09PermissionError(PermissionError):
    """Raised when a signal emission violates A09 lifecycle/channel authority isolation."""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        http_status: int = 403,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = str(error_code)
        self.message = str(message)
        self.http_status = int(http_status)
        self.context: Dict[str, Any] = dict(context or {})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def compute_a09_idempotency_key(
    consumer_id: str,
    snapshot_id: str,
    symbol: str,
    timeframe: str,
    bar_close_utc: str,
    transition_type: str,
) -> str:
    """Return canonical SHA-256 hex digest of the A09 6-tuple idempotency key."""
    parts = [
        str(consumer_id or "").strip(),
        str(snapshot_id or "").strip(),
        str(symbol or "").strip(),
        str(timeframe or "").strip(),
        str(bar_close_utc or "").strip(),
        str(transition_type or "").strip(),
    ]
    if any(not p for p in parts):
        raise ValueError(
            "All 6 A09 idempotency tuple fields (consumer_id, snapshot_id, symbol, "
            "timeframe, bar_close_utc, transition_type) must be non-empty strings."
        )
    canonical = "|".join(parts)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def evaluate_near_proximity(
    value: Optional[float],
    threshold: Optional[float],
    atr: Optional[float],
    direction: str = "above",
    near_atr_band: float = 0.5,
    *,
    hard_gates_passed: bool = True,
    unit_basis: str = "ATR_14",
) -> Dict[str, Any]:
    """Deterministically classify condition proximity normalized by Wilder ATR.

    Never fabricates `0` when `value`, `threshold`, `atr`, or `near_atr_band` is
    null, non-finite, or non-positive (`atr <= 0`): returns `state="INSUFFICIENT_DATA"`
    with `signed_gap=None` and `atr_distance=None`.
    """
    dir_norm = str(direction or "above").strip().lower()
    if dir_norm not in ("above", "below"):
        raise ValueError(f"Unsupported proximity direction {direction!r}; expected 'above' or 'below'.")

    basis = str(unit_basis or "ATR_14").strip() or "ATR_14"
    band_valid = _is_finite_number(near_atr_band) and float(near_atr_band) >= 0.0
    if (
        not _is_finite_number(value)
        or not _is_finite_number(threshold)
        or not _is_finite_number(atr)
        or float(atr) <= 0.0
        or not band_valid
    ):
        return {
            "state": "INSUFFICIENT_DATA",
            "signed_gap": None,
            "atr_distance": None,
            "unit_basis": basis,
            "direction": dir_norm,
            "near_atr_band": round(float(near_atr_band), 6) if band_valid else None,
            "hard_gates_passed": bool(hard_gates_passed),
            "reason": "NON_FINITE_OR_NON_POSITIVE_INPUT",
        }

    val = float(value)
    thr = float(threshold)
    atr_val = float(atr)
    band = float(near_atr_band)

    signed_gap = val - thr
    if dir_norm == "above":
        is_triggered = val >= thr
        atr_distance = max(0.0, (thr - val) / atr_val)
    else:
        is_triggered = val <= thr
        atr_distance = max(0.0, (val - thr) / atr_val)

    if not hard_gates_passed:
        state = "WATCH"
        reason: Optional[str] = "HARD_GATE_NOT_PASSED"
    elif is_triggered:
        state = "TRIGGERED"
        reason = None
    elif 0.0 < atr_distance <= band:
        state = "NEAR"
        reason = None
    else:
        state = "WATCH"
        reason = None

    return {
        "state": state,
        "signed_gap": round(signed_gap, 8),
        "atr_distance": round(atr_distance, 8),
        "unit_basis": basis,
        "direction": dir_norm,
        "near_atr_band": round(band, 6),
        "hard_gates_passed": bool(hard_gates_passed),
        "reason": reason,
    }


class A09SignalHub:
    """SQLite/SQLAlchemy-backed A09 Unified Signal Hub and Strategy Mortality Cascade manager."""

    def __init__(self, engine: Optional[Any] = None) -> None:
        self._engine = engine
        self._lock = threading.Lock()
        self._initialized_engines: set[tuple[int, str]] = set()

    def _resolve_engine(self) -> Any:
        return self._engine if self._engine is not None else database.engine

    def _ensure_tables(self, eng: Any) -> None:
        key = (id(eng), str(getattr(eng, "url", "")))
        if key in self._initialized_engines:
            return
        with self._lock:
            if key in self._initialized_engines:
                return
            is_pg = getattr(getattr(eng, "dialect", None), "name", "") == "postgresql"
            id_col = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
            real_col = "DOUBLE PRECISION" if is_pg else "REAL"

            ddl_statements = (
                f"""
                CREATE TABLE IF NOT EXISTS v2_unified_signal_events (
                    id {id_col},
                    event_id TEXT NOT NULL UNIQUE,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    consumer_id TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    snapshot_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    bar_close_utc TEXT NOT NULL,
                    transition_type TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    lifecycle_stage TEXT NOT NULL,
                    opportunity_status TEXT NOT NULL,
                    proximity_state TEXT,
                    signed_gap {real_col},
                    atr_distance {real_col},
                    unit_basis TEXT,
                    expiry_reason TEXT,
                    payload_json TEXT NOT NULL DEFAULT '{{}}',
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS idx_v2_a09_snapshot_channel_status
                ON v2_unified_signal_events (snapshot_id, channel, opportunity_status)
                """,
                """
                CREATE INDEX IF NOT EXISTS idx_v2_a09_strategy_id
                ON v2_unified_signal_events (strategy_id)
                """,
                """
                CREATE TABLE IF NOT EXISTS v2_strategy_mortality_state (
                    snapshot_id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    lifecycle_stage TEXT NOT NULL,
                    retention_verdict TEXT NOT NULL,
                    reason_codes_json TEXT NOT NULL DEFAULT '[]',
                    n_trials_preserved INTEGER NOT NULL DEFAULT 0,
                    obituary_id TEXT,
                    formal_signals_blocked INTEGER NOT NULL DEFAULT 0,
                    risk_stop_remains_active INTEGER NOT NULL DEFAULT 1,
                    updated_at_utc TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS v2_strategy_obituaries (
                    obituary_id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    snapshot_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'RETIRED_OBITUARY',
                    reason_codes_json TEXT NOT NULL,
                    obituary_summary TEXT NOT NULL,
                    n_trials_before INTEGER NOT NULL,
                    n_trials_after INTEGER NOT NULL,
                    expired_opportunities_count INTEGER NOT NULL DEFAULT 0,
                    preserved_risk_stops_count INTEGER NOT NULL DEFAULT 0,
                    scorecard_preserved_readonly INTEGER NOT NULL DEFAULT 1,
                    formal_signals_blocked INTEGER NOT NULL DEFAULT 1,
                    risk_stop_remains_active INTEGER NOT NULL DEFAULT 1,
                    recorded_at_utc TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS idx_v2_obituaries_strategy_snapshot
                ON v2_strategy_obituaries (strategy_id, snapshot_id)
                """,
            )
            with eng.begin() as conn:
                for stmt in ddl_statements:
                    conn.execute(text(stmt))
            self._initialized_engines.add(key)

    def emit_signal(
        self,
        *,
        consumer_id: str,
        strategy_id: str,
        snapshot_id: str,
        symbol: str,
        timeframe: str,
        bar_close_utc: str,
        transition_type: str,
        channel: str = "RESEARCH_OBSERVE",
        lifecycle_stage: str = "RESEARCH_DRAFT",
        opportunity_status: str = "TRIGGERED",
        proximity: Optional[Mapping[str, Any]] = None,
        payload: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Emit an A09 signal event with strict permission isolation and 6-tuple idempotency."""
        chan = str(channel or "").strip().upper()
        if chan not in VALID_A09_CHANNELS:
            raise ValueError(f"Unsupported A09 channel {channel!r}; allowed: {sorted(VALID_A09_CHANNELS)}")

        strat_id = str(strategy_id or "").strip()
        snap_id = str(snapshot_id or "").strip()
        if not strat_id or not snap_id:
            raise ValueError("strategy_id and snapshot_id must be non-empty strings.")

        req_stage = str(lifecycle_stage or "RESEARCH_DRAFT").strip().upper()
        status_norm = str(opportunity_status or "TRIGGERED").strip().upper()
        idem_key = compute_a09_idempotency_key(
            consumer_id=consumer_id,
            snapshot_id=snap_id,
            symbol=symbol,
            timeframe=timeframe,
            bar_close_utc=bar_close_utc,
            transition_type=transition_type,
        )

        eng = self._resolve_engine()
        self._ensure_tables(eng)

        with eng.begin() as conn:
            mort_row = conn.execute(
                text(
                    """
                    SELECT lifecycle_stage, retention_verdict, obituary_id
                    FROM v2_strategy_mortality_state
                    WHERE snapshot_id = :snapshot_id
                    """
                ),
                {"snapshot_id": snap_id},
            ).mappings().first()

            effective_stage = req_stage
            if mort_row is not None:
                persisted_stage = str(mort_row["lifecycle_stage"] or "").strip().upper()
                if persisted_stage in RETIRED_LIFECYCLE_STAGES:
                    effective_stage = persisted_stage

            # Gate 1: RESEARCH_DRAFT may never emit FORMAL signals (HTTP 403).
            if effective_stage == "RESEARCH_DRAFT" and chan == "FORMAL":
                raise A09PermissionError(
                    "DRAFT_CANNOT_EMIT_FORMAL",
                    f"Strategy {strat_id} ({snap_id}) in RESEARCH_DRAFT cannot emit FORMAL signals.",
                    http_status=403,
                    context={
                        "strategy_id": strat_id,
                        "snapshot_id": snap_id,
                        "lifecycle_stage": effective_stage,
                        "channel": chan,
                    },
                )

            # Gate 2: RETIRED_OBITUARY / REVOKED_NON_REPRODUCIBLE permanently blocks FORMAL,
            # while 100% preserving active position RISK_STOP delivery.
            if effective_stage in RETIRED_LIFECYCLE_STAGES and chan == "FORMAL":
                raise A09PermissionError(
                    "RETIRED_STRATEGY_BLOCKED",
                    f"Strategy {strat_id} ({snap_id}) is {effective_stage}; FORMAL signals are permanently blocked "
                    "(active RISK_STOP signals remain permitted).",
                    http_status=403,
                    context={
                        "strategy_id": strat_id,
                        "snapshot_id": snap_id,
                        "lifecycle_stage": effective_stage,
                        "channel": chan,
                        "obituary_id": mort_row["obituary_id"] if mort_row is not None else None,
                    },
                )

            now_utc = _utc_now_iso()
            event_id = f"sig_{uuid.uuid4().hex[:16]}"
            prox_dict = dict(proximity) if isinstance(proximity, Mapping) else None
            prox_state = str(prox_dict.get("state")) if prox_dict and prox_dict.get("state") is not None else None
            signed_gap = (
                float(prox_dict["signed_gap"])
                if prox_dict and _is_finite_number(prox_dict.get("signed_gap"))
                else None
            )
            atr_distance = (
                float(prox_dict["atr_distance"])
                if prox_dict and _is_finite_number(prox_dict.get("atr_distance"))
                else None
            )
            unit_basis = str(prox_dict.get("unit_basis")) if prox_dict and prox_dict.get("unit_basis") else None
            payload_str = json.dumps(dict(payload or {}), ensure_ascii=False, sort_keys=True)

            insert_res = conn.execute(
                text(
                    """
                    INSERT INTO v2_unified_signal_events (
                        event_id,
                        idempotency_key,
                        consumer_id,
                        strategy_id,
                        snapshot_id,
                        symbol,
                        timeframe,
                        bar_close_utc,
                        transition_type,
                        channel,
                        lifecycle_stage,
                        opportunity_status,
                        proximity_state,
                        signed_gap,
                        atr_distance,
                        unit_basis,
                        expiry_reason,
                        payload_json,
                        created_at_utc,
                        updated_at_utc
                    ) VALUES (
                        :event_id,
                        :idempotency_key,
                        :consumer_id,
                        :strategy_id,
                        :snapshot_id,
                        :symbol,
                        :timeframe,
                        :bar_close_utc,
                        :transition_type,
                        :channel,
                        :lifecycle_stage,
                        :opportunity_status,
                        :proximity_state,
                        :signed_gap,
                        :atr_distance,
                        :unit_basis,
                        NULL,
                        :payload_json,
                        :created_at_utc,
                        :updated_at_utc
                    )
                    ON CONFLICT(idempotency_key) DO NOTHING
                    """
                ),
                {
                    "event_id": event_id,
                    "idempotency_key": idem_key,
                    "consumer_id": str(consumer_id).strip(),
                    "strategy_id": strat_id,
                    "snapshot_id": snap_id,
                    "symbol": str(symbol).strip(),
                    "timeframe": str(timeframe).strip(),
                    "bar_close_utc": str(bar_close_utc).strip(),
                    "transition_type": str(transition_type).strip(),
                    "channel": chan,
                    "lifecycle_stage": effective_stage,
                    "opportunity_status": status_norm,
                    "proximity_state": prox_state,
                    "signed_gap": signed_gap,
                    "atr_distance": atr_distance,
                    "unit_basis": unit_basis,
                    "payload_json": payload_str,
                    "created_at_utc": now_utc,
                    "updated_at_utc": now_utc,
                },
            )

            created_new = int(insert_res.rowcount or 0) == 1
            if created_new:
                return {
                    "event_id": event_id,
                    "idempotency_key": idem_key,
                    "deduplicated": False,
                    "delivered": True,
                    "consumer_id": str(consumer_id).strip(),
                    "strategy_id": strat_id,
                    "snapshot_id": snap_id,
                    "symbol": str(symbol).strip(),
                    "timeframe": str(timeframe).strip(),
                    "bar_close_utc": str(bar_close_utc).strip(),
                    "transition_type": str(transition_type).strip(),
                    "channel": chan,
                    "lifecycle_stage": effective_stage,
                    "opportunity_status": status_norm,
                    "proximity": prox_dict,
                    "created_at_utc": now_utc,
                }

            existing = conn.execute(
                text(
                    """
                    SELECT
                        event_id,
                        idempotency_key,
                        consumer_id,
                        strategy_id,
                        snapshot_id,
                        symbol,
                        timeframe,
                        bar_close_utc,
                        transition_type,
                        channel,
                        lifecycle_stage,
                        opportunity_status,
                        proximity_state,
                        signed_gap,
                        atr_distance,
                        unit_basis,
                        created_at_utc
                    FROM v2_unified_signal_events
                    WHERE idempotency_key = :idempotency_key
                    """
                ),
                {"idempotency_key": idem_key},
            ).mappings().one()

            existing_prox: Optional[Dict[str, Any]] = None
            if existing["proximity_state"] is not None:
                existing_prox = {
                    "state": existing["proximity_state"],
                    "signed_gap": existing["signed_gap"],
                    "atr_distance": existing["atr_distance"],
                    "unit_basis": existing["unit_basis"] or "ATR_14",
                }
            elif prox_dict is not None:
                existing_prox = prox_dict

            return {
                "event_id": str(existing["event_id"]),
                "idempotency_key": str(existing["idempotency_key"]),
                "deduplicated": True,
                "delivered": False,
                "consumer_id": str(existing["consumer_id"]),
                "strategy_id": str(existing["strategy_id"]),
                "snapshot_id": str(existing["snapshot_id"]),
                "symbol": str(existing["symbol"]),
                "timeframe": str(existing["timeframe"]),
                "bar_close_utc": str(existing["bar_close_utc"]),
                "transition_type": str(existing["transition_type"]),
                "channel": str(existing["channel"]),
                "lifecycle_stage": str(existing["lifecycle_stage"]),
                "opportunity_status": str(existing["opportunity_status"]),
                "proximity": existing_prox,
                "created_at_utc": str(existing["created_at_utc"]),
            }

    def apply_mortality_cascade(
        self,
        strategy_id: str,
        snapshot_id: str,
        reason_codes: Sequence[str],
        obituary_summary: str,
        n_trials_before: int,
    ) -> Dict[str, Any]:
        """Retire a strategy snapshot, append an immutable obituary, and cascade opportunity expiry.

        Invariants enforced atomically:
        1. Marks `snapshot_id` as `RETIRED_OBITUARY` (`retention_verdict="RETIRED"`).
        2. Appends an immutable record to `v2_strategy_obituaries`.
        3. Transitions all unconfirmed `TRIGGERED` (and `NEAR`/`WATCH`) opportunities for
           `snapshot_id` in `FORMAL` / `RESEARCH_OBSERVE` channels to `EXPIRED`, NEVER touching
           `RISK_STOP` or already confirmed plans.
        4. Preserves all historical scorecard records read-only and strictly preserves
           `n_trials_after == n_trials_before` (never decrements `N_trials`).
        """
        strat_id = str(strategy_id or "").strip()
        snap_id = str(snapshot_id or "").strip()
        if not strat_id or not snap_id:
            raise ValueError("strategy_id and snapshot_id must be non-empty strings.")
        clean_reasons = [str(code).strip() for code in (reason_codes or []) if str(code).strip()]
        if not clean_reasons:
            raise ValueError("reason_codes must contain at least one non-empty reason code.")
        summary_clean = str(obituary_summary or "").strip()
        if not summary_clean:
            raise ValueError("obituary_summary must be non-empty.")

        trials_before = int(n_trials_before)
        if trials_before < 0:
            raise ValueError("n_trials_before cannot be negative.")

        eng = self._resolve_engine()
        self._ensure_tables(eng)
        now_utc = _utc_now_iso()
        compact_ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        obituary_id = f"obit_{compact_ts}_{uuid.uuid4().hex[:8]}"

        with eng.begin() as conn:
            prev_mort = conn.execute(
                text(
                    """
                    SELECT n_trials_preserved
                    FROM v2_strategy_mortality_state
                    WHERE snapshot_id = :snapshot_id
                    """
                ),
                {"snapshot_id": snap_id},
            ).mappings().first()

            prev_preserved = int(prev_mort["n_trials_preserved"]) if prev_mort is not None else 0
            # Never decrement N_trials; on first retirement n_trials_after == n_trials_before strictly.
            trials_after = max(trials_before, prev_preserved)

            conn.execute(
                text(
                    """
                    INSERT INTO v2_strategy_mortality_state (
                        snapshot_id,
                        strategy_id,
                        lifecycle_stage,
                        retention_verdict,
                        reason_codes_json,
                        n_trials_preserved,
                        obituary_id,
                        formal_signals_blocked,
                        risk_stop_remains_active,
                        updated_at_utc
                    ) VALUES (
                        :snapshot_id,
                        :strategy_id,
                        'RETIRED_OBITUARY',
                        'RETIRED',
                        :reason_codes_json,
                        :n_trials_preserved,
                        :obituary_id,
                        1,
                        1,
                        :updated_at_utc
                    )
                    ON CONFLICT(snapshot_id) DO UPDATE SET
                        strategy_id = excluded.strategy_id,
                        lifecycle_stage = 'RETIRED_OBITUARY',
                        retention_verdict = 'RETIRED',
                        reason_codes_json = excluded.reason_codes_json,
                        n_trials_preserved = CASE
                            WHEN v2_strategy_mortality_state.n_trials_preserved > excluded.n_trials_preserved
                            THEN v2_strategy_mortality_state.n_trials_preserved
                            ELSE excluded.n_trials_preserved
                        END,
                        obituary_id = excluded.obituary_id,
                        formal_signals_blocked = 1,
                        risk_stop_remains_active = 1,
                        updated_at_utc = excluded.updated_at_utc
                    """
                ),
                {
                    "snapshot_id": snap_id,
                    "strategy_id": strat_id,
                    "reason_codes_json": json.dumps(clean_reasons, ensure_ascii=False),
                    "n_trials_preserved": trials_after,
                    "obituary_id": obituary_id,
                    "updated_at_utc": now_utc,
                },
            )

            # Identify unconfirmed FORMAL / RESEARCH_OBSERVE opportunities to expire (NEVER touching RISK_STOP).
            expirable_rows = conn.execute(
                text(
                    """
                    SELECT event_id
                    FROM v2_unified_signal_events
                    WHERE snapshot_id = :snapshot_id
                      AND channel IN ('FORMAL', 'RESEARCH_OBSERVE')
                      AND opportunity_status IN ('TRIGGERED', 'NEAR', 'WATCH')
                    ORDER BY id ASC
                    """
                ),
                {"snapshot_id": snap_id},
            ).fetchall()
            expired_event_ids = [str(r[0]) for r in expirable_rows]

            if expired_event_ids:
                conn.execute(
                    text(
                        """
                        UPDATE v2_unified_signal_events
                        SET opportunity_status = 'EXPIRED',
                            expiry_reason = 'STRATEGY_RETIRED',
                            updated_at_utc = :updated_at_utc
                        WHERE snapshot_id = :snapshot_id
                          AND channel IN ('FORMAL', 'RESEARCH_OBSERVE')
                          AND opportunity_status IN ('TRIGGERED', 'NEAR', 'WATCH')
                        """
                    ),
                    {"snapshot_id": snap_id, "updated_at_utc": now_utc},
                )

            risk_stop_count_row = conn.execute(
                text(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM v2_unified_signal_events
                    WHERE snapshot_id = :snapshot_id
                      AND channel = 'RISK_STOP'
                    """
                ),
                {"snapshot_id": snap_id},
            ).fetchone()
            preserved_risk_stops_count = int(risk_stop_count_row[0]) if risk_stop_count_row else 0

            # Append immutable obituary archive entry.
            conn.execute(
                text(
                    """
                    INSERT INTO v2_strategy_obituaries (
                        obituary_id,
                        strategy_id,
                        snapshot_id,
                        status,
                        reason_codes_json,
                        obituary_summary,
                        n_trials_before,
                        n_trials_after,
                        expired_opportunities_count,
                        preserved_risk_stops_count,
                        scorecard_preserved_readonly,
                        formal_signals_blocked,
                        risk_stop_remains_active,
                        recorded_at_utc
                    ) VALUES (
                        :obituary_id,
                        :strategy_id,
                        :snapshot_id,
                        'RETIRED_OBITUARY',
                        :reason_codes_json,
                        :obituary_summary,
                        :n_trials_before,
                        :n_trials_after,
                        :expired_opportunities_count,
                        :preserved_risk_stops_count,
                        1,
                        1,
                        1,
                        :recorded_at_utc
                    )
                    """
                ),
                {
                    "obituary_id": obituary_id,
                    "strategy_id": strat_id,
                    "snapshot_id": snap_id,
                    "reason_codes_json": json.dumps(clean_reasons, ensure_ascii=False),
                    "obituary_summary": summary_clean,
                    "n_trials_before": trials_before,
                    "n_trials_after": trials_after,
                    "expired_opportunities_count": len(expired_event_ids),
                    "preserved_risk_stops_count": preserved_risk_stops_count,
                    "recorded_at_utc": now_utc,
                },
            )

        return {
            "obituary_id": obituary_id,
            "strategy_id": strat_id,
            "snapshot_id": snap_id,
            "lifecycle_stage": "RETIRED_OBITUARY",
            "retention_verdict": "RETIRED",
            "reason_codes": clean_reasons,
            "obituary_summary": summary_clean,
            "n_trials_before": trials_before,
            "n_trials_after": trials_after,
            "n_trials_preserved": trials_after >= trials_before,
            "expired_opportunities_count": len(expired_event_ids),
            "expired_event_ids": expired_event_ids,
            "preserved_risk_stops_count": preserved_risk_stops_count,
            "formal_signals_blocked": True,
            "risk_stop_remains_active": True,
            "scorecard_preserved_readonly": True,
            "recorded_at_utc": now_utc,
        }

    def get_mortality_state(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        eng = self._resolve_engine()
        self._ensure_tables(eng)
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT
                        snapshot_id,
                        strategy_id,
                        lifecycle_stage,
                        retention_verdict,
                        reason_codes_json,
                        n_trials_preserved,
                        obituary_id,
                        formal_signals_blocked,
                        risk_stop_remains_active,
                        updated_at_utc
                    FROM v2_strategy_mortality_state
                    WHERE snapshot_id = :snapshot_id
                    """
                ),
                {"snapshot_id": str(snapshot_id).strip()},
            ).mappings().first()
        if row is None:
            return None
        return {
            "snapshot_id": str(row["snapshot_id"]),
            "strategy_id": str(row["strategy_id"]),
            "lifecycle_stage": str(row["lifecycle_stage"]),
            "retention_verdict": str(row["retention_verdict"]),
            "reason_codes": json.loads(row["reason_codes_json"] or "[]"),
            "n_trials_preserved": int(row["n_trials_preserved"] or 0),
            "obituary_id": row["obituary_id"],
            "formal_signals_blocked": bool(row["formal_signals_blocked"]),
            "risk_stop_remains_active": bool(row["risk_stop_remains_active"]),
            "updated_at_utc": str(row["updated_at_utc"]),
        }

    def list_obituaries(
        self,
        *,
        strategy_id: Optional[str] = None,
        snapshot_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        eng = self._resolve_engine()
        self._ensure_tables(eng)
        clauses: List[str] = []
        params: Dict[str, Any] = {}
        if strategy_id:
            clauses.append("strategy_id = :strategy_id")
            params["strategy_id"] = str(strategy_id).strip()
        if snapshot_id:
            clauses.append("snapshot_id = :snapshot_id")
            params["snapshot_id"] = str(snapshot_id).strip()
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT
                        obituary_id,
                        strategy_id,
                        snapshot_id,
                        status,
                        reason_codes_json,
                        obituary_summary,
                        n_trials_before,
                        n_trials_after,
                        expired_opportunities_count,
                        preserved_risk_stops_count,
                        scorecard_preserved_readonly,
                        formal_signals_blocked,
                        risk_stop_remains_active,
                        recorded_at_utc
                    FROM v2_strategy_obituaries
                    {where_sql}
                    ORDER BY recorded_at_utc DESC, obituary_id DESC
                    """
                ),
                params,
            ).mappings().all()
        return [
            {
                "obituary_id": str(r["obituary_id"]),
                "strategy_id": str(r["strategy_id"]),
                "snapshot_id": str(r["snapshot_id"]),
                "status": str(r["status"]),
                "reason_codes": json.loads(r["reason_codes_json"] or "[]"),
                "obituary_summary": str(r["obituary_summary"]),
                "n_trials_before": int(r["n_trials_before"]),
                "n_trials_after": int(r["n_trials_after"]),
                "expired_opportunities_count": int(r["expired_opportunities_count"] or 0),
                "preserved_risk_stops_count": int(r["preserved_risk_stops_count"] or 0),
                "scorecard_preserved_readonly": bool(r["scorecard_preserved_readonly"]),
                "formal_signals_blocked": bool(r["formal_signals_blocked"]),
                "risk_stop_remains_active": bool(r["risk_stop_remains_active"]),
                "recorded_at_utc": str(r["recorded_at_utc"]),
            }
            for r in rows
        ]

    def list_signal_events(
        self,
        *,
        snapshot_id: Optional[str] = None,
        channel: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        eng = self._resolve_engine()
        self._ensure_tables(eng)
        clauses: List[str] = []
        params: Dict[str, Any] = {}
        if snapshot_id:
            clauses.append("snapshot_id = :snapshot_id")
            params["snapshot_id"] = str(snapshot_id).strip()
        if channel:
            clauses.append("channel = :channel")
            params["channel"] = str(channel).strip().upper()
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT
                        event_id,
                        idempotency_key,
                        consumer_id,
                        strategy_id,
                        snapshot_id,
                        symbol,
                        timeframe,
                        bar_close_utc,
                        transition_type,
                        channel,
                        lifecycle_stage,
                        opportunity_status,
                        proximity_state,
                        signed_gap,
                        atr_distance,
                        unit_basis,
                        expiry_reason,
                        payload_json,
                        created_at_utc,
                        updated_at_utc
                    FROM v2_unified_signal_events
                    {where_sql}
                    ORDER BY id ASC
                    """
                ),
                params,
            ).mappings().all()
        return [
            {
                "event_id": str(r["event_id"]),
                "idempotency_key": str(r["idempotency_key"]),
                "consumer_id": str(r["consumer_id"]),
                "strategy_id": str(r["strategy_id"]),
                "snapshot_id": str(r["snapshot_id"]),
                "symbol": str(r["symbol"]),
                "timeframe": str(r["timeframe"]),
                "bar_close_utc": str(r["bar_close_utc"]),
                "transition_type": str(r["transition_type"]),
                "channel": str(r["channel"]),
                "lifecycle_stage": str(r["lifecycle_stage"]),
                "opportunity_status": str(r["opportunity_status"]),
                "proximity_state": r["proximity_state"],
                "signed_gap": r["signed_gap"],
                "atr_distance": r["atr_distance"],
                "unit_basis": r["unit_basis"],
                "expiry_reason": r["expiry_reason"],
                "payload": json.loads(r["payload_json"] or "{}"),
                "created_at_utc": str(r["created_at_utc"]),
                "updated_at_utc": str(r["updated_at_utc"]),
            }
            for r in rows
        ]
