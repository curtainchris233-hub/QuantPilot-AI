"""Optional 2c / 2.5 GB VPS remote worker coordinator, quota gate & FrozenWorkerBundle builder.

Architecture invariants (QuantPilot AI 2.0 `12_vps_and_local_collaboration.md`):
- 100% optional plugin; defaults strictly to ``UNCONFIGURED`` with zero UI noise and zero network I/O.
- Zero bidirectional SQLite sync: local and remote SQLite WAL databases are physically isolated.
- One-way deterministic SHA-256 content-addressed ``FrozenWorkerBundle`` push + idempotent ``REMOTE_VPS`` pull.
- Hard 2c / 2.5 GB admission gate rejecting oversized workloads with ``WORKLOAD_EXCEEDS_VPS_QUOTA`` (HTTP 422).
- Memory guard: ``available_ram_mb < 350`` forces ``DEGRADED_MEMORY_PRESSURE`` and pauses new dispatch.
- Live execution permanently locked off (``live_execution_locked_off = True``).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import hmac
import json
import math
import os
import re
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

VPS_BUNDLE_SCHEMA_VERSION = "qp.vps.bundle.v1"
VPS_QUOTA_ERROR_CODE = "WORKLOAD_EXCEEDS_VPS_QUOTA"
VPS_MAX_SYMBOLS = 100
VPS_MAX_TRIALS = 100
VPS_MAX_ESTIMATED_PEAK_RSS_MB = 1350.0
VPS_MIN_AVAILABLE_RAM_MB = 350.0
VPS_HEARTBEAT_STALE_SEC = 60.0
VPS_TOTAL_RAM_MB = 2560.0
VPS_API_MEMORY_MAX_MB = 320
VPS_WORKER_MEMORY_MAX_MB = 1400

VPS_DISALLOWED_JOB_TYPES = frozenset(
    {
        "ml_retrain",
        "large_evolution",
        "full_universe_factor_ml",
    }
)

_FORBIDDEN_SECRET_KEY_TOKENS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "bearer",
    "authorization",
    "private_key",
    "access_token",
    "refresh_token",
    "session_token",
    "vps_token",
    "auth_token",
    "vault_key",
    "byok",
    "database_url",
)

_FORBIDDEN_SQLITE_KEY_TOKENS = (
    "sqlite_path",
    "sqlite_file",
    "sqlite_db",
    "db_file",
    "db_bytes",
    "wal_file",
    "bidirectional_sync",
    "sqlite_sync",
)

_FORBIDDEN_PRIVATE_BOOK_KEYS = frozenset(
    {
        "manual_imported",
        "broker_readonly",
        "local_paper",
        "real_positions",
        "account_balance",
        "broker_credentials",
    }
)

_PROTECTED_LOCAL_BOOK_TYPES = frozenset(
    {
        "LOCAL_PAPER",
        "MANUAL_IMPORTED",
        "BROKER_READONLY",
    }
)

_SQLITE_VALUE_RE = re.compile(
    r"(?:sqlite:///|sqlite://|\.(?:db|db-wal|db-shm|sqlite|sqlite3)(?:$|\s|[\"']))",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_])xox[baprs]-[0-9A-Za-z-]{10,}"),
    re.compile(r"(?i)^\s*bearer\s+\S{8,}"),
)

_SHA256_HEX_RE = re.compile(r"^(?:sha256:)?([0-9a-fA-F]{64})$")


class VpsHeartbeatState(str, Enum):
    """7-state honest heartbeat state machine for the optional 2c / 2.5 GB VPS plugin."""

    UNCONFIGURED = "UNCONFIGURED"
    HEALTHY = "HEALTHY"
    STALE = "STALE"
    DEGRADED_MEMORY_PRESSURE = "DEGRADED_MEMORY_PRESSURE"
    SYNC_CONFLICT = "SYNC_CONFLICT"
    AUTH_FAILED = "AUTH_FAILED"
    OFFLINE = "OFFLINE"


class VpsQuotaExceededError(ValueError):
    """Raised when a workload exceeds the hard 2c / 2.5 GB VPS quota or memory guard."""

    code: str = VPS_QUOTA_ERROR_CODE

    def __init__(
        self,
        message: str,
        *,
        job_type: str,
        symbol_count: int,
        lookback_years: int,
        trial_count: int,
        estimated_peak_rss_mb: float,
        available_ram_mb: Optional[float] = None,
        reasons: Optional[List[str]] = None,
        vps_state: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.job_type = job_type
        self.symbol_count = int(symbol_count)
        self.lookback_years = int(lookback_years)
        self.trial_count = int(trial_count)
        self.estimated_peak_rss_mb = round(float(estimated_peak_rss_mb), 2)
        self.available_ram_mb = None if available_ram_mb is None else round(float(available_ram_mb), 2)
        self.reasons = list(reasons or [])
        self.vps_state = vps_state
        self.suggested_target = "LOCAL_DESKTOP_WORKSTATION"
        self.guidance = (
            "Run this workload on your local 16 GB+ desktop workstation. "
            "The optional 2c / 2.5 GB VPS plugin is strictly capped at <=100 symbols, "
            "<=100 trials, <=1350 MB estimated peak RSS, and >=350 MB available RAM."
        )

    def to_http_detail(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "suggested_target": self.suggested_target,
            "guidance": self.guidance,
            "job_type": self.job_type,
            "symbol_count": self.symbol_count,
            "lookback_years": self.lookback_years,
            "trial_count": self.trial_count,
            "estimated_peak_rss_mb": self.estimated_peak_rss_mb,
            "available_ram_mb": self.available_ram_mb,
            "vps_state": self.vps_state,
            "reasons": self.reasons,
            "limits": get_vps_quota_limits(),
        }


class VpsSyncConflictError(ValueError):
    """Raised when an incoming remote pull conflicts with an existing idempotency record."""

    code: str = VpsHeartbeatState.SYNC_CONFLICT.value


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc_iso(raw: str) -> Optional[datetime]:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _canonicalize_obj(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        rounded = round(obj, 8)
        return 0.0 if rounded == 0.0 else rounded
    if isinstance(obj, Mapping):
        return {str(k): _canonicalize_obj(obj[k]) for k in sorted(obj.keys(), key=str)}
    if isinstance(obj, (list, tuple)):
        return [_canonicalize_obj(v) for v in obj]
    return str(obj)


def _compute_canonical_sha256(obj: Any) -> str:
    canonical = _canonicalize_obj(obj)
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_sha256_hex(raw: str, *, field_name: str) -> str:
    m = _SHA256_HEX_RE.match(str(raw or "").strip())
    if not m:
        raise ValueError(f"INVALID_SHA256: {field_name} must be a 64-char hex SHA-256 digest.")
    return m.group(1).lower()


def _assert_no_secrets_or_sqlite(obj: Any, *, path: str = "root") -> None:
    """Recursively reject secrets, SQLite files, bidirectional sync flags, and private ledger data."""
    if isinstance(obj, Mapping):
        for raw_key, value in obj.items():
            key = str(raw_key)
            key_lower = key.strip().lower()
            child_path = f"{path}.{key}"
            if any(tok in key_lower for tok in _FORBIDDEN_SQLITE_KEY_TOKENS):
                raise ValueError(
                    f"FORBIDDEN_SQLITE_ARTIFACT: '{child_path}' violates zero bidirectional SQLite sync."
                )
            if key_lower in _FORBIDDEN_PRIVATE_BOOK_KEYS:
                raise ValueError(
                    f"FORBIDDEN_PRIVATE_BOOK_DATA: '{child_path}' must never leave the local workstation."
                )
            if any(tok in key_lower for tok in _FORBIDDEN_SECRET_KEY_TOKENS):
                raise ValueError(
                    f"FORBIDDEN_SECRET_IN_BUNDLE: '{child_path}' cannot be embedded in a VPS bundle or payload."
                )
            if key_lower == "book_type" and isinstance(value, str):
                if value.strip().upper() in _PROTECTED_LOCAL_BOOK_TYPES:
                    raise ValueError(
                        f"FORBIDDEN_PROTECTED_BOOK_WRITE: remote VPS payload may not target book_type={value!r}."
                    )
            _assert_no_secrets_or_sqlite(value, path=child_path)
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_no_secrets_or_sqlite(item, path=f"{path}[{idx}]")
    elif isinstance(obj, str):
        if _SQLITE_VALUE_RE.search(obj):
            raise ValueError(
                f"FORBIDDEN_SQLITE_ARTIFACT: '{path}' references a SQLite file or URI, which is forbidden on VPS bundles."
            )
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(obj):
                raise ValueError(
                    f"FORBIDDEN_SECRET_IN_BUNDLE: '{path}' contains a credential-like token."
                )


def get_vps_quota_limits() -> Dict[str, Any]:
    """Return canonical hard quota & systemd memory limits for the optional 2c / 2.5 GB VPS."""
    return {
        "max_symbols": VPS_MAX_SYMBOLS,
        "max_trials": VPS_MAX_TRIALS,
        "max_estimated_peak_rss_mb": VPS_MAX_ESTIMATED_PEAK_RSS_MB,
        "min_available_ram_mb": VPS_MIN_AVAILABLE_RAM_MB,
        "worker_memory_max_mb": VPS_WORKER_MEMORY_MAX_MB,
        "api_memory_max_mb": VPS_API_MEMORY_MAX_MB,
        "total_ram_mb": int(VPS_TOTAL_RAM_MB),
        "disallowed_job_types": sorted(VPS_DISALLOWED_JOB_TYPES),
    }


def evaluate_vps_heartbeat(
    *,
    configured: bool = False,
    reachable: Optional[bool] = None,
    auth_ok: Optional[bool] = None,
    sync_conflict: bool = False,
    available_ram_mb: Optional[float] = None,
    last_heartbeat_utc: Optional[str] = None,
    heartbeat_age_seconds: Optional[float] = None,
    now_utc: Optional[datetime] = None,
    rss_mb: Optional[float] = None,
    ram_total_mb: float = VPS_TOTAL_RAM_MB,
    active_job_id: Optional[str] = None,
    queue_depth: int = 0,
    consecutive_failures: int = 0,
) -> Dict[str, Any]:
    """Evaluate the 7-state honest heartbeat machine for the optional VPS worker.

    State priority (fail-closed, zero false green lights):
      1. ``UNCONFIGURED`` (default when unconfigured; zero UI noise)
      2. ``AUTH_FAILED``
      3. ``OFFLINE``
      4. ``SYNC_CONFLICT``
      5. ``STALE`` (heartbeat age > 60s)
      6. ``DEGRADED_MEMORY_PRESSURE`` (available_ram_mb < 350 -> pauses new workload dispatch)
      7. ``HEALTHY``
    """
    now_dt = now_utc or datetime.now(timezone.utc)
    checked_iso = now_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    age_sec: Optional[float] = None
    if heartbeat_age_seconds is not None:
        age_sec = max(0.0, float(heartbeat_age_seconds))
    elif last_heartbeat_utc:
        parsed = _parse_utc_iso(last_heartbeat_utc)
        if parsed is not None:
            age_sec = max(0.0, (now_dt.astimezone(timezone.utc) - parsed).total_seconds())

    avail_ram = None if available_ram_mb is None else round(float(available_ram_mb), 2)
    rss_val = None if rss_mb is None else round(float(rss_mb), 2)

    if not configured:
        state = VpsHeartbeatState.UNCONFIGURED
        can_dispatch = False
        dispatch_paused = True
        label_zh = "仅本机运行"
        message = "Optional 2c / 2.5 GB VPS plugin is not configured; all research runs locally."
        ui_noise_suppressed = True
    elif auth_ok is False:
        state = VpsHeartbeatState.AUTH_FAILED
        can_dispatch = False
        dispatch_paused = True
        label_zh = "远端凭据失效 · 需重新认证"
        message = "VPS bearer authentication failed (401/403). Dispatch paused; local workstation unaffected."
        ui_noise_suppressed = False
    elif reachable is False or int(consecutive_failures) >= 3:
        state = VpsHeartbeatState.OFFLINE
        can_dispatch = False
        dispatch_paused = True
        label_zh = "远端离线 · 本机正常"
        message = "Optional VPS endpoint is unreachable. Local desktop research continues unaffected."
        ui_noise_suppressed = False
    elif sync_conflict:
        state = VpsHeartbeatState.SYNC_CONFLICT
        can_dispatch = False
        dispatch_paused = True
        label_zh = "同步冲突 · 已暂停派发"
        message = "Detected conflicting idempotency/bundle digest. Bidirectional SQLite writes remain forbidden."
        ui_noise_suppressed = False
    elif age_sec is not None and age_sec > VPS_HEARTBEAT_STALE_SEC:
        state = VpsHeartbeatState.STALE
        can_dispatch = False
        dispatch_paused = True
        label_zh = "远端心跳超时"
        message = f"Last valid VPS heartbeat was {round(age_sec, 1)}s ago (> {int(VPS_HEARTBEAT_STALE_SEC)}s threshold)."
        ui_noise_suppressed = False
    elif avail_ram is not None and avail_ram < VPS_MIN_AVAILABLE_RAM_MB:
        state = VpsHeartbeatState.DEGRADED_MEMORY_PRESSURE
        can_dispatch = False
        dispatch_paused = True
        label_zh = "远端内存紧张 · 已暂缓派发"
        message = (
            f"VPS available RAM ({avail_ram} MB) is below the {int(VPS_MIN_AVAILABLE_RAM_MB)} MB guard; "
            "new workload dispatch is paused. Run heavy workloads on your local 16 GB+ workstation."
        )
        ui_noise_suppressed = False
    else:
        state = VpsHeartbeatState.HEALTHY
        can_dispatch = True
        dispatch_paused = False
        label_zh = "远端就绪"
        message = "Optional 2c / 2.5 GB VPS worker is healthy and within memory budget."
        ui_noise_suppressed = False

    return {
        "state": state.value,
        "configured": bool(configured),
        "can_dispatch": can_dispatch,
        "dispatch_paused": dispatch_paused,
        "label_zh": label_zh,
        "message": message,
        "ui_noise_suppressed": ui_noise_suppressed,
        "endpoint_configured": bool(configured),
        "available_ram_mb": avail_ram,
        "rss_mb": rss_val,
        "ram_total_mb": float(ram_total_mb),
        "heartbeat_age_seconds": None if age_sec is None else round(age_sec, 2),
        "last_heartbeat_utc": last_heartbeat_utc,
        "active_job_id": active_job_id,
        "queue_depth": max(0, int(queue_depth)),
        "live_execution_locked_off": True,
        "bidirectional_sqlite_sync_allowed": False,
        "checked_at_utc": checked_iso,
        "quota_limits": get_vps_quota_limits(),
    }


def get_vps_status(
    *,
    env: Optional[Mapping[str, str]] = None,
    heartbeat: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return honest current status of the optional 2c / 2.5 GB VPS plugin.

    When no VPS URL/config is set (the default), strictly returns ``UNCONFIGURED``
    with zero errors and zero outbound network requests.
    """
    source_env = os.environ if env is None else env
    raw_url = (
        str(source_env.get("QUANTPILOT_VPS_URL") or "")
        or str(source_env.get("QP_VPS_URL") or "")
    ).strip()
    configured = bool(raw_url)

    if not configured:
        return evaluate_vps_heartbeat(configured=False)

    hb = dict(heartbeat or {})
    if not hb:
        raw_avail = source_env.get("QUANTPILOT_VPS_AVAILABLE_RAM_MB")
        avail_ram: Optional[float] = None
        if raw_avail is not None and str(raw_avail).strip():
            try:
                avail_ram = float(raw_avail)
            except ValueError:
                avail_ram = None
        return evaluate_vps_heartbeat(
            configured=True,
            reachable=None,
            auth_ok=None,
            available_ram_mb=avail_ram,
        )

    return evaluate_vps_heartbeat(
        configured=True,
        reachable=hb.get("reachable"),
        auth_ok=hb.get("auth_ok"),
        sync_conflict=bool(hb.get("sync_conflict", False)),
        available_ram_mb=hb.get("available_ram_mb"),
        last_heartbeat_utc=hb.get("last_heartbeat_utc"),
        heartbeat_age_seconds=hb.get("heartbeat_age_seconds"),
        rss_mb=hb.get("rss_mb"),
        ram_total_mb=float(hb.get("ram_total_mb") or VPS_TOTAL_RAM_MB),
        active_job_id=hb.get("active_job_id"),
        queue_depth=int(hb.get("queue_depth") or 0),
        consecutive_failures=int(hb.get("consecutive_failures") or 0),
    )


def estimate_peak_rss_mb(
    job_type: str,
    symbol_count: int,
    lookback_years: int = 5,
    trial_count: int = 1,
) -> float:
    """Estimate single-concurrency worker peak RSS (MB) on a 2c / 2.5 GB Polars-only VPS."""
    jt = str(job_type or "").strip().lower()
    syms = max(1, int(symbol_count))
    years = max(1, int(lookback_years))
    trials = max(1, int(trial_count))

    if jt in VPS_DISALLOWED_JOB_TYPES:
        base_mb = 1450.0
        per_sym_year = 4.5
        per_trial = 12.0
    elif jt in {
        "watchlist_sync",
        "scheduled_signal_scan",
        "signal_scan",
        "shadow_daily_step",
        "ping_sleep",
    }:
        base_mb = 240.0
        per_sym_year = 0.35
        per_trial = 2.5
    elif jt in {"light_backtest", "backtest", "parameter_sweep", "factor_scan"}:
        base_mb = 320.0
        per_sym_year = 1.6
        per_trial = 5.0
    else:
        base_mb = 300.0
        per_sym_year = 1.5
        per_trial = 5.0

    est = base_mb + (syms * years * per_sym_year) + (trials * per_trial)
    return round(est, 2)


def admit_vps_workload(
    job_type: str,
    symbol_count: int,
    lookback_years: int = 5,
    trial_count: int = 1,
    available_ram_mb: Optional[float] = None,
) -> Dict[str, Any]:
    """Enforce hard 2c / 2.5 GB VPS workload admission quotas and memory pressure guard.

    Rejects with ``VpsQuotaExceededError`` (mapped to HTTP 422 ``WORKLOAD_EXCEEDS_VPS_QUOTA``) when:
    - ``job_type`` is in ``{"ml_retrain", "large_evolution", "full_universe_factor_ml"}``
    - ``symbol_count > 100``
    - ``trial_count > 100``
    - ``estimated_peak_rss_mb > 1350``
    - ``available_ram_mb < 350`` (forces ``DEGRADED_MEMORY_PRESSURE`` and pauses dispatch)
    """
    jt = str(job_type or "").strip().lower()
    if not jt:
        raise ValueError("job_type must be a non-empty string.")
    syms = int(symbol_count)
    years = int(lookback_years)
    trials = int(trial_count)
    if syms < 1:
        raise ValueError("symbol_count must be >= 1.")
    if years < 1:
        raise ValueError("lookback_years must be >= 1.")
    if trials < 1:
        raise ValueError("trial_count must be >= 1.")

    est_rss = estimate_peak_rss_mb(jt, syms, lookback_years=years, trial_count=trials)
    reasons: List[str] = []
    vps_state = VpsHeartbeatState.HEALTHY.value

    if jt in VPS_DISALLOWED_JOB_TYPES:
        reasons.append(
            f"job_type='{jt}' is forbidden on the optional 2c / 2.5 GB VPS; "
            "run on your local 16 GB+ desktop workstation."
        )
    if syms > VPS_MAX_SYMBOLS:
        reasons.append(
            f"symbol_count={syms} exceeds the hard VPS limit of {VPS_MAX_SYMBOLS} symbols."
        )
    if trials > VPS_MAX_TRIALS:
        reasons.append(
            f"trial_count={trials} exceeds the hard VPS limit of {VPS_MAX_TRIALS} trials."
        )
    if est_rss > VPS_MAX_ESTIMATED_PEAK_RSS_MB:
        reasons.append(
            f"estimated_peak_rss_mb={est_rss} exceeds the hard {int(VPS_MAX_ESTIMATED_PEAK_RSS_MB)} MB "
            "worker memory ceiling (systemd MemoryMax=1400M)."
        )
    if available_ram_mb is not None and float(available_ram_mb) < VPS_MIN_AVAILABLE_RAM_MB:
        vps_state = VpsHeartbeatState.DEGRADED_MEMORY_PRESSURE.value
        reasons.append(
            f"available_ram_mb={round(float(available_ram_mb), 2)} is below the "
            f"{int(VPS_MIN_AVAILABLE_RAM_MB)} MB guard (DEGRADED_MEMORY_PRESSURE: dispatch paused)."
        )

    if reasons:
        raise VpsQuotaExceededError(
            "Workload rejected by 2c / 2.5 GB VPS admission gate: "
            + " ".join(reasons)
            + " Please run this workload on your local 16 GB+ workstation.",
            job_type=jt,
            symbol_count=syms,
            lookback_years=years,
            trial_count=trials,
            estimated_peak_rss_mb=est_rss,
            available_ram_mb=available_ram_mb,
            reasons=reasons,
            vps_state=vps_state,
        )

    return {
        "admitted": True,
        "target": "OPTIONAL_VPS_2C_2_5GB",
        "job_type": jt,
        "symbol_count": syms,
        "lookback_years": years,
        "trial_count": trials,
        "estimated_peak_rss_mb": est_rss,
        "available_ram_mb": None if available_ram_mb is None else round(float(available_ram_mb), 2),
        "vps_state": vps_state,
        "dispatch_paused": False,
        "live_execution_locked_off": True,
        "quota_limits": get_vps_quota_limits(),
    }


def build_frozen_worker_bundle(
    strategy_snapshots: Sequence[Mapping[str, Any]],
    symbols: Sequence[str],
    timeframe: str = "1d",
    config: Optional[Mapping[str, Any]] = None,
    *,
    created_at_utc: Optional[str] = None,
    enforce_quota: bool = True,
) -> Dict[str, Any]:
    """Build a deterministic SHA-256 content-addressed one-way ``FrozenWorkerBundle``.

    Guarantees:
    - Zero SQLite files/URIs, zero secrets, zero private local book data.
    - Deterministic ``bundle_sha256`` over canonical JSON (independent of ``created_at_utc``).
    - Enforces 2c / 2.5 GB admission quota before emitting the bundle.
    """
    cfg = dict(config or {})
    snaps = [dict(s) for s in (strategy_snapshots or [])]
    _assert_no_secrets_or_sqlite(snaps, path="strategy_snapshots")
    _assert_no_secrets_or_sqlite(cfg, path="config")

    norm_symbols = sorted(
        {
            str(sym).strip().upper()
            for sym in (symbols or [])
            if str(sym).strip()
        }
    )
    if not norm_symbols:
        raise ValueError("FrozenWorkerBundle requires at least one valid symbol.")

    norm_tf = str(timeframe or "1d").strip().lower()
    if not norm_tf:
        raise ValueError("FrozenWorkerBundle requires a non-empty timeframe.")

    job_type = str(cfg.get("job_type") or "scheduled_signal_scan").strip().lower()
    lookback_years = int(cfg.get("lookback_years") or 5)
    trial_count = int(cfg.get("trial_count") or 1)
    available_ram_mb = cfg.get("available_ram_mb")

    if enforce_quota:
        admission = admit_vps_workload(
            job_type=job_type,
            symbol_count=len(norm_symbols),
            lookback_years=lookback_years,
            trial_count=trial_count,
            available_ram_mb=available_ram_mb,
        )
        est_rss = float(admission["estimated_peak_rss_mb"])
    else:
        est_rss = estimate_peak_rss_mb(
            job_type,
            len(norm_symbols),
            lookback_years=lookback_years,
            trial_count=trial_count,
        )

    explicit_idem = str(cfg.get("idempotency_key") or "").strip() or None
    sanitized_cfg = _canonicalize_obj(
        {
            k: v
            for k, v in cfg.items()
            if str(k) not in {"idempotency_key", "available_ram_mb"}
        }
    )
    sanitized_cfg["job_type"] = job_type
    sanitized_cfg["lookback_years"] = lookback_years
    sanitized_cfg["trial_count"] = trial_count

    canonical_snaps = sorted(
        [_canonicalize_obj(s) for s in snaps],
        key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
    )

    data_compliance = {
        "allow_fred_ml_llm": False,
        "closed_bars_only": True,
        "live_execution_locked_off": True,
        "one_way_push_only": True,
        "sqlite_sync_forbidden": True,
    }

    digest_payload = {
        "schema_version": VPS_BUNDLE_SCHEMA_VERSION,
        "job_type": job_type,
        "timeframe": norm_tf,
        "symbols": norm_symbols,
        "strategy_snapshots": canonical_snaps,
        "workload_config": sanitized_cfg,
        "data_compliance": data_compliance,
    }
    bundle_sha256 = _compute_canonical_sha256(digest_payload)
    bundle_id = f"bnd_{bundle_sha256[:16]}"
    idempotency_key = explicit_idem or f"idem_{bundle_sha256[:24]}"

    return {
        "schema_version": VPS_BUNDLE_SCHEMA_VERSION,
        "bundle_id": bundle_id,
        "bundle_sha256": bundle_sha256,
        "idempotency_key": idempotency_key,
        "job_type": job_type,
        "timeframe": norm_tf,
        "symbols": norm_symbols,
        "symbol_count": len(norm_symbols),
        "strategy_snapshots": canonical_snaps,
        "workload_config": sanitized_cfg,
        "data_compliance": data_compliance,
        "estimated_peak_rss_mb": round(est_rss, 2),
        "created_at_utc": created_at_utc or _utc_iso_now(),
        "push_mode": "ONE_WAY_FROZEN_BUNDLE",
        "contains_sqlite_files": False,
        "contains_secrets": False,
        "live_execution_locked_off": True,
    }


def verify_frozen_worker_bundle(bundle: Mapping[str, Any]) -> bool:
    """Recompute and constant-time verify a FrozenWorkerBundle's SHA-256 content digest."""
    claimed = str(bundle.get("bundle_sha256") or "").strip().lower()
    if not claimed or not _SHA256_HEX_RE.match(claimed):
        return False
    digest_payload = {
        "schema_version": bundle.get("schema_version"),
        "job_type": bundle.get("job_type"),
        "timeframe": bundle.get("timeframe"),
        "symbols": bundle.get("symbols"),
        "strategy_snapshots": bundle.get("strategy_snapshots"),
        "workload_config": bundle.get("workload_config"),
        "data_compliance": bundle.get("data_compliance"),
    }
    expected = _compute_canonical_sha256(digest_payload)
    claimed_hex = _normalize_sha256_hex(claimed, field_name="bundle_sha256")
    return hmac.compare_digest(expected, claimed_hex)


class _RemoteResultRegistry:
    """Thread-safe in-memory idempotency ledger for one-way ``REMOTE_VPS`` result pulls."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_pair: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._bundle_by_idem: Dict[str, str] = {}

    def reset(self) -> None:
        with self._lock:
            self._by_pair.clear()
            self._bundle_by_idem.clear()

    def list_records(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._by_pair.values()]

    def ingest(
        self,
        *,
        idempotency_key: str,
        bundle_sha256: str,
        payload: Mapping[str, Any],
    ) -> Dict[str, Any]:
        clean_idem = str(idempotency_key or "").strip()
        if not clean_idem:
            raise ValueError("idempotency_key must be a non-empty string.")
        clean_bundle_sha = _normalize_sha256_hex(bundle_sha256, field_name="bundle_sha256")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping.")

        _assert_no_secrets_or_sqlite(payload, path="payload")
        norm_payload = _canonicalize_obj(dict(payload))

        if "result_sha256" in norm_payload and "result_json" in norm_payload:
            claimed_result_sha = _normalize_sha256_hex(
                str(norm_payload["result_sha256"]),
                field_name="result_sha256",
            )
            computed_inner_sha = _compute_canonical_sha256(norm_payload["result_json"])
            if not hmac.compare_digest(claimed_result_sha, computed_inner_sha):
                raise ValueError(
                    "REMOTE_RESULT_DIGEST_MISMATCH: result_json SHA-256 does not match result_sha256."
                )
            result_sha256 = computed_inner_sha
        else:
            result_sha256 = _compute_canonical_sha256(norm_payload)

        pair_key = (clean_idem, clean_bundle_sha)
        with self._lock:
            prior_bundle = self._bundle_by_idem.get(clean_idem)
            if prior_bundle is not None and prior_bundle != clean_bundle_sha:
                raise VpsSyncConflictError(
                    f"SYNC_CONFLICT: idempotency_key={clean_idem!r} already bound to a different bundle_sha256."
                )

            existing = self._by_pair.get(pair_key)
            if existing is not None:
                if existing["result_sha256"] != result_sha256:
                    raise VpsSyncConflictError(
                        f"SYNC_CONFLICT: conflicting payload digest for ({clean_idem!r}, {clean_bundle_sha[:12]})."
                    )
                existing["ingest_count"] = int(existing["ingest_count"]) + 1
                return {
                    **existing,
                    "deduplicated": True,
                }

            now_iso = _utc_iso_now()
            record: Dict[str, Any] = {
                "accepted": True,
                "deduplicated": False,
                "source": "REMOTE_VPS",
                "idempotency_key": clean_idem,
                "bundle_sha256": clean_bundle_sha,
                "result_sha256": result_sha256,
                "ingest_count": 1,
                "accepted_at_utc": now_iso,
                "read_only_archive": True,
                "bidirectional_sqlite_write": False,
                "protected_books_untouched": True,
                "live_execution_locked_off": True,
                "payload": norm_payload,
            }
            self._by_pair[pair_key] = record
            self._bundle_by_idem[clean_idem] = clean_bundle_sha
            return dict(record)


_REMOTE_RESULT_REGISTRY = _RemoteResultRegistry()


def ingest_remote_result_idempotent(
    idempotency_key: str,
    bundle_sha256: str,
    payload: Mapping[str, Any],
) -> Dict[str, Any]:
    """Idempotently ingest a ``REMOTE_VPS`` pull result keyed by ``(idempotency_key, bundle_sha256)``.

    Never writes to local SQLite bidirectionally and rejects any payload targeting
    protected local books (``LOCAL_PAPER``, ``MANUAL_IMPORTED``, ``BROKER_READONLY``).
    """
    return _REMOTE_RESULT_REGISTRY.ingest(
        idempotency_key=idempotency_key,
        bundle_sha256=bundle_sha256,
        payload=payload,
    )


def reset_remote_result_registry() -> None:
    """Clear the in-memory REMOTE_VPS idempotency registry (primarily for test isolation)."""
    _REMOTE_RESULT_REGISTRY.reset()


def list_ingested_remote_results() -> List[Dict[str, Any]]:
    """Return snapshots of accepted ``REMOTE_VPS`` pull records."""
    return _REMOTE_RESULT_REGISTRY.list_records()
