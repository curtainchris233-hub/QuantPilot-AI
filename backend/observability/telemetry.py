"""Structured JSON logging, OpenTelemetry correlation & 7-domain bounded metrics (v4.5 E07 / F21).

Design guarantees:
- Graceful OpenTelemetry SDK integration with zero-crash fallback when `opentelemetry-sdk`
  is not installed (works with `opentelemetry-api` alone or pure stdlib fallback).
- Correlates `request_id`, `trace_id`, `job_id`, and `event_id` via `contextvars` and
  attaches sanitized `X-Request-Id` & `X-Trace-Id` headers to every HTTP response.
- Strictly enforces bounded metric label cardinality (no raw request IDs, order IDs,
  emails, user IDs, or unbounded symbol lists in metric labels).
- Fail-closed redaction strips all secrets, tokens, cookies, credentials, and raw Python
  tracebacks from diagnostic export bundles.
"""

from __future__ import annotations

import collections
import contextvars
import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Deque, Dict, Generator, Iterable, List, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from config import get_effective_runtime_mode, settings

logger = logging.getLogger("QuantPilot.Telemetry")

# ---------------------------------------------------------------------------
# Optional OpenTelemetry API / SDK discovery (zero-crash fallback)
# ---------------------------------------------------------------------------
_OTEL_API_AVAILABLE = False
_OTEL_SDK_AVAILABLE = False
_otel_trace = None
_otel_metrics = None
_otel_tracer = None
_otel_meter = None

try:
    from opentelemetry import metrics as _otel_metrics_mod  # type: ignore[import-not-found]
    from opentelemetry import trace as _otel_trace_mod  # type: ignore[import-not-found]

    _otel_trace = _otel_trace_mod
    _otel_metrics = _otel_metrics_mod
    _OTEL_API_AVAILABLE = True
except Exception:  # noqa: BLE001
    _OTEL_API_AVAILABLE = False

if _OTEL_API_AVAILABLE:
    try:
        from opentelemetry.sdk.metrics import MeterProvider  # type: ignore[import-not-found]
        from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]
        from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]

        _resource = Resource.create(
            {
                "service.name": "quantpilot-ai",
                "service.version": str(getattr(settings, "APP_VERSION", "4.5.0")),
            }
        )
        # Only configure providers if no real SDK provider is installed yet
        cur_tp = _otel_trace.get_tracer_provider()
        if type(cur_tp).__name__ in ("ProxyTracerProvider", "NoOpTracerProvider"):
            _otel_trace.set_tracer_provider(TracerProvider(resource=_resource))
        cur_mp = _otel_metrics.get_meter_provider()
        if type(cur_mp).__name__ in ("ProxyMeterProvider", "NoOpMeterProvider", "_ProxyMeterProvider"):
            _otel_metrics.set_meter_provider(MeterProvider(resource=_resource))
        _OTEL_SDK_AVAILABLE = True
    except Exception:  # noqa: BLE001
        _OTEL_SDK_AVAILABLE = False

    try:
        _otel_tracer = _otel_trace.get_tracer("quantpilot.ai", str(getattr(settings, "APP_VERSION", "4.5.0")))
        _otel_meter = _otel_metrics.get_meter("quantpilot.ai", str(getattr(settings, "APP_VERSION", "4.5.0")))
    except Exception:  # noqa: BLE001
        _otel_tracer = None
        _otel_meter = None


# ---------------------------------------------------------------------------
# Correlation ContextVars
# ---------------------------------------------------------------------------
request_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qp_request_id", default=None)
trace_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qp_trace_id", default=None)
job_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qp_job_id", default=None)
event_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qp_event_id", default=None)

_SAFE_ID_EXACT_RE = re.compile(r"^[A-Za-z0-9._:-]{1,96}$")
_SAFE_ID_STRIP_RE = re.compile(r"[^A-Za-z0-9._:-]+")
_TRACEPARENT_RE = re.compile(r"^[0-9a-fA-F]{2}-([0-9a-fA-F]{32})-[0-9a-fA-F]{16}-[0-9a-fA-F]{2}$")
_SAFE_TRACE_EXACT_RE = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")

MAX_REQUEST_ID_LENGTH = 64


def sanitize_request_id(raw: Optional[str]) -> str:
    """Validate and bound inbound X-Request-Id (prevents header injection & oversized payloads)."""
    if isinstance(raw, str):
        stripped = raw.strip()
        if _SAFE_ID_EXACT_RE.match(stripped):
            return stripped
        cleaned = _SAFE_ID_STRIP_RE.sub("", stripped)
        if cleaned:
            return cleaned[:MAX_REQUEST_ID_LENGTH]
    return f"req-{uuid.uuid4().hex[:16]}"


def resolve_trace_id(
    raw_trace_id: Optional[str] = None,
    raw_traceparent: Optional[str] = None,
) -> str:
    """Extract W3C traceparent / X-Trace-Id or generate a 32-hex correlation trace ID."""
    if isinstance(raw_traceparent, str):
        m = _TRACEPARENT_RE.match(raw_traceparent.strip())
        if m and int(m.group(1), 16) != 0:
            return m.group(1).lower()
    if isinstance(raw_trace_id, str):
        stripped = raw_trace_id.strip()
        if _SAFE_TRACE_EXACT_RE.match(stripped):
            return stripped
        cleaned = _SAFE_ID_STRIP_RE.sub("", stripped)
        if len(cleaned) >= 8:
            return cleaned[:64]
    if _otel_trace is not None:
        try:
            span = _otel_trace.get_current_span()
            ctx = span.get_span_context() if span is not None else None
            if ctx is not None and getattr(ctx, "trace_id", 0):
                return f"{ctx.trace_id:032x}"
        except Exception:  # noqa: BLE001
            pass
    return uuid.uuid4().hex


def get_correlation_context() -> Dict[str, Optional[str]]:
    """Return active correlation identifiers for structured logs, DB audits, and responses."""
    return {
        "request_id": request_id_var.get(),
        "trace_id": trace_id_var.get(),
        "job_id": job_id_var.get(),
        "event_id": event_id_var.get(),
    }


def get_or_init_request_correlation(request: Optional[Request] = None) -> Tuple[str, str]:
    """Resolve (request_id, trace_id) from request.state / headers or contextvars."""
    req_id: Optional[str] = None
    tr_id: Optional[str] = None
    if request is not None:
        req_id = getattr(request.state, "request_id", None)
        tr_id = getattr(request.state, "trace_id", None)
        if not req_id:
            req_id = sanitize_request_id(request.headers.get("x-request-id"))
            request.state.request_id = req_id
        if not tr_id:
            tr_id = resolve_trace_id(
                request.headers.get("x-trace-id"),
                request.headers.get("traceparent"),
            )
            request.state.trace_id = tr_id
    else:
        req_id = request_id_var.get() or sanitize_request_id(None)
        tr_id = trace_id_var.get() or resolve_trace_id(None)
    return req_id, tr_id


@contextmanager
def correlation_scope(
    *,
    request_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    job_id: Optional[str] = None,
    event_id: Optional[str] = None,
) -> Generator[Dict[str, Optional[str]], None, None]:
    """Temporarily bind correlation identifiers for worker jobs, monitor events, or OMS runs."""
    tokens = []
    if request_id is not None:
        tokens.append((request_id_var, request_id_var.set(sanitize_request_id(request_id))))
    if trace_id is not None:
        tokens.append((trace_id_var, trace_id_var.set(resolve_trace_id(trace_id))))
    elif trace_id_var.get() is None:
        tokens.append((trace_id_var, trace_id_var.set(resolve_trace_id(None))))
    if job_id is not None:
        tokens.append((job_id_var, job_id_var.set(str(job_id)[:64])))
    if event_id is not None:
        tokens.append((event_id_var, event_id_var.set(str(event_id)[:64])))
    try:
        yield get_correlation_context()
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


# ---------------------------------------------------------------------------
# Fail-Closed Secret, Token, Cookie & Traceback Redaction
# ---------------------------------------------------------------------------
_SECRET_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Traceback \(most recent call last\):[\s\S]*", re.MULTILINE), "[STACK_TRACE_REDACTED]"),
    (re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{8,}"), "[REDACTED_KEY]"),
    (re.compile(r"(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{8,}"), "[REDACTED_KEY]"),
    (re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{10,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?<![A-Za-z0-9_])xox[baprs]-[0-9A-Za-z-]{8,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"qp_local_[A-Za-z0-9_-]{6,}", re.IGNORECASE), "[REDACTED_LOCAL_TOKEN]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"better-auth\.session_token=[^;\s\"']+", re.IGNORECASE), "better-auth.session_token=[REDACTED]"),
    (re.compile(r"(?i)(cookie|set-cookie)\s*[:=]\s*[^\r\n]+"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)(password|passphrase|secret|api[_-]?key|token|auth)\s*[:=]\s*[^\s,;\"'&]+"), r"\1=[REDACTED]"),
    (re.compile(r"(postgres(?:ql)?|redis|rediss|mysql|amqp)://[^@\s\"']+@", re.IGNORECASE), r"\1://[REDACTED]@"),
)

_SENSITIVE_KEY_TOKENS: Tuple[str, ...] = (
    "secret",
    "token",
    "password",
    "passwd",
    "passphrase",
    "api_key",
    "apikey",
    "cookie",
    "authorization",
    "private_key",
    "credentials",
    "traceback",
    "stack_trace",
    "stacktrace",
    "access_key",
    "webhook_url",
)

_SAFE_KEY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "has_credentials",
        "credentials_masked",
        "api_key_masked",
        "url_masked",
        "database_url_masked",
        "key_source",
        "local_auth_enabled",
        "gateway_auth_enabled",
        "token_configured",
        "is_redacted",
        "redaction_applied",
        "fencing_token",
    }
)

_SENSITIVE_ENV_SUBSTRINGS: Tuple[str, ...] = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASS",
    "API_KEY",
    "ACCESS_KEY",
    "PRIVATE_KEY",
    "COOKIE",
    "WEBHOOK_URL",
    "DEVICE_KEY",
    "MASTER_KEY",
)


def _collect_runtime_secrets() -> List[str]:
    """Gather configured runtime secret values so exact matches are always scrubbed."""
    vals: List[str] = []
    seen = set()

    def _add(v: Any) -> None:
        if not isinstance(v, str):
            return
        s = v.strip()
        if len(s) >= 6 and s not in seen:
            seen.add(s)
            vals.append(s)

    for attr in (
        "INTERNAL_SERVICE_SECRET",
        "LOCAL_SESSION_TOKEN",
        "LLM_API_KEY",
        "RESEND_API_KEY",
        "SMTP_PASSWORD",
        "PUSHPLUS_TOKEN",
        "TELEGRAM_BOT_TOKEN",
        "BARK_DEVICE_KEY",
        "DISCORD_WEBHOOK_URL",
        "FINNHUB_API_KEY",
        "UPSTASH_REDIS_REST_TOKEN",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
    ):
        _add(getattr(settings, attr, None))

    for k, v in os.environ.items():
        ku = k.upper()
        if any(tok in ku for tok in _SENSITIVE_ENV_SUBSTRINGS):
            _add(v)

    # Sort longest-first to avoid partial replacement leaving fragments
    vals.sort(key=len, reverse=True)
    return vals


def redact_sensitive_text(raw: Any, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub secrets, cookies, credentials, and Python tracebacks from text."""
    text = str(raw or "")
    if not text:
        return ""
    for sec in _collect_runtime_secrets():
        if sec in text:
            text = text.replace(sec, "[REDACTED]")
    for sec in extra_secrets:
        s = str(sec or "").strip()
        if len(s) >= 6 and s in text:
            text = text.replace(s, "[REDACTED]")
    for pat, repl in _SECRET_PATTERNS:
        text = pat.sub(repl, text)
    return text


def redact_sensitive_payload(obj: Any, extra_secrets: Iterable[str] = ()) -> Any:
    """Recursively redact sensitive keys and secret substrings across nested JSON-like data."""
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            ks = str(k)
            kl = ks.lower()
            if kl not in _SAFE_KEY_ALLOWLIST and any(tok in kl for tok in _SENSITIVE_KEY_TOKENS):
                out[ks] = "[REDACTED]"
            else:
                out[ks] = redact_sensitive_payload(v, extra_secrets=extra_secrets)
        return out
    if isinstance(obj, list):
        return [redact_sensitive_payload(item, extra_secrets=extra_secrets) for item in obj]
    if isinstance(obj, tuple):
        return [redact_sensitive_payload(item, extra_secrets=extra_secrets) for item in obj]
    if isinstance(obj, str):
        return redact_sensitive_text(obj, extra_secrets=extra_secrets)
    return obj


# ---------------------------------------------------------------------------
# Structured JSON Logging + Bounded Ring Buffer
# ---------------------------------------------------------------------------
_RECENT_EVENTS_LOCK = threading.Lock()
_RECENT_EVENTS: Deque[Dict[str, Any]] = collections.deque(maxlen=200)


class StructuredJsonFormatter(logging.Formatter):
    """JSON log formatter embedding correlation IDs and redacting sensitive text."""

    def format(self, record: logging.LogRecord) -> str:
        ctx = get_correlation_context()
        payload = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
            "runtime_mode": get_effective_runtime_mode(),
            "trace_id": ctx.get("trace_id"),
            "request_id": ctx.get("request_id"),
            "job_id": ctx.get("job_id"),
            "event_id": ctx.get("event_id"),
        }
        return json.dumps(payload, ensure_ascii=False)


def emit_structured_event(
    domain: str,
    event_name: str,
    *,
    level: str = "INFO",
    fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Emit a redacted structured observability event and append to the bounded ring buffer."""
    ctx = get_correlation_context()
    entry: Dict[str, Any] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "domain": str(domain or "system")[:32],
        "event": str(event_name or "event")[:64],
        "level": str(level or "INFO").upper()[:16],
        "runtime_mode": get_effective_runtime_mode(),
        "trace_id": ctx.get("trace_id"),
        "request_id": ctx.get("request_id"),
        "job_id": ctx.get("job_id"),
        "event_id": ctx.get("event_id"),
        "fields": redact_sensitive_payload(fields or {}),
    }
    with _RECENT_EVENTS_LOCK:
        _RECENT_EVENTS.append(entry)
    log_fn = getattr(logger, entry["level"].lower(), logger.info)
    try:
        log_fn(json.dumps(entry, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass
    return entry


def get_recent_structured_events(limit: int = 50) -> List[Dict[str, Any]]:
    cap = max(1, min(int(limit or 50), 200))
    with _RECENT_EVENTS_LOCK:
        return list(_RECENT_EVENTS)[-cap:]


# ---------------------------------------------------------------------------
# 7-Domain Bounded-Cardinality Metrics Registry (Manual v1.1 §9.5 / F21)
# ---------------------------------------------------------------------------
OTEL_METRIC_DOMAINS: Tuple[str, ...] = (
    "client_startup",
    "data_requests",
    "research_compute",
    "background_scan",
    "daily_report",
    "opportunity_alerts",
    "trading",
)

ALLOWED_METRIC_LABELS: frozenset[str] = frozenset(
    {
        "domain",
        "runtime_mode",
        "market",
        "status",
        "outcome",
        "channel",
        "broker",
        "environment",
        "route_group",
        "method",
        "tier",
        "cache_hit",
        "stage",
        "reason_code",
        "boot_type",
    }
)

_DISALLOWED_LABEL_VALUE_RE = re.compile(
    r"(@|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|^req-|sk-|re_|qp_local_|\d{6,})",
    re.IGNORECASE,
)
_MAX_SERIES_PER_METRIC = 64
_MAX_HISTOGRAM_SAMPLES = 256


def _normalize_route_group(path: str) -> str:
    """Collapse high-cardinality path segments (symbols, numeric IDs, dates) into bounded templates."""
    p = str(path or "/").split("?", 1)[0].strip()
    parts = [seg for seg in p.split("/") if seg]
    if len(parts) >= 3 and parts[0] == "api":
        # Keep `/api/<domain>/<action>` bounded to max 3 segments with placeholders
        dom = parts[1][:24]
        sub = parts[2][:24]
        if sub.isdigit() or re.match(r"^\d{4}-\d{2}-\d{2}$", sub):
            sub = ":id"
        if len(parts) >= 4:
            if sub in ("quote", "bars", "snapshots", "fundamentals", "evaluate", "analyze", "history"):
                return f"/api/{dom}/{sub}/:symbol"
            if sub in ("orders", "accounts", "jobs", "bots", "versions", "daily"):
                tail = parts[4][:24] if len(parts) >= 5 else parts[3][:24]
                if tail.isdigit() or re.match(r"^\d{4}-\d{2}-\d{2}$", tail):
                    return f"/api/{dom}/{sub}/:id"
                return f"/api/{dom}/{sub}/:id/{tail}"
        return f"/api/{dom}/{sub}"
    return p[:32] or "/"


def sanitize_metric_labels(labels: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Enforce strict bounded label allowlist — drops raw IDs, emails, tokens, and high-cardinality strings."""
    if not isinstance(labels, dict):
        return {}
    clean: Dict[str, str] = {}
    for k, v in labels.items():
        ks = str(k).strip().lower()
        if ks not in ALLOWED_METRIC_LABELS:
            continue
        vs = str(v).strip()
        if not vs or len(vs) > 40 or _DISALLOWED_LABEL_VALUE_RE.search(vs):
            vs = "__redacted__"
        clean[ks] = vs
    return clean


class BoundedMetricsRegistry:
    """Thread-safe 7-domain OTel-backed metrics registry with strict cardinality caps."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process_started_at = time.monotonic()
        self._counters: Dict[str, Dict[str, Dict[str, float]]] = {
            dom: {} for dom in OTEL_METRIC_DOMAINS
        }
        self._histograms: Dict[str, Dict[str, Dict[str, Deque[float]]]] = {
            dom: {} for dom in OTEL_METRIC_DOMAINS
        }
        self._otel_counters: Dict[str, Any] = {}
        self._otel_histograms: Dict[str, Any] = {}
        self._seed_canonical_metrics()

    def _seed_canonical_metrics(self) -> None:
        """Pre-register all 7 canonical metric domains so diagnostics always expose full schema."""
        seeds = {
            "client_startup": ("startup_boot_total",),
            "data_requests": ("market_data_requests_total", "cache_hits_total"),
            "research_compute": ("compute_jobs_total",),
            "background_scan": ("monitor_cycles_total",),
            "daily_report": ("daily_report_runs_total",),
            "opportunity_alerts": ("opportunity_alerts_total",),
            "trading": ("oms_orders_total", "oms_reconcile_runs_total"),
        }
        for dom, names in seeds.items():
            for name in names:
                self._counters[dom].setdefault(name, {})

    def _series_key(self, clean_labels: Dict[str, str]) -> str:
        if not clean_labels:
            return "default"
        return ",".join(f"{k}={clean_labels[k]}" for k in sorted(clean_labels))

    def increment(
        self,
        domain: str,
        metric_name: str,
        value: float = 1.0,
        labels: Optional[Dict[str, Any]] = None,
    ) -> None:
        dom = domain if domain in self._counters else "client_startup"
        name = str(metric_name or "events_total")[:64]
        clean = sanitize_metric_labels(labels)
        skey = self._series_key(clean)
        with self._lock:
            metric_map = self._counters[dom].setdefault(name, {})
            if skey not in metric_map and len(metric_map) >= _MAX_SERIES_PER_METRIC:
                skey = "__other__"
            metric_map[skey] = round(metric_map.get(skey, 0.0) + float(value), 6)

        if _otel_meter is not None:
            try:
                full_name = f"quantpilot.{dom}.{name}"
                ctr = self._otel_counters.get(full_name)
                if ctr is None:
                    ctr = _otel_meter.create_counter(full_name)
                    self._otel_counters[full_name] = ctr
                ctr.add(float(value), attributes=clean)
            except Exception:  # noqa: BLE001
                pass

    def observe(
        self,
        domain: str,
        metric_name: str,
        value: float,
        labels: Optional[Dict[str, Any]] = None,
    ) -> None:
        dom = domain if domain in self._histograms else "client_startup"
        name = str(metric_name or "duration_ms")[:64]
        clean = sanitize_metric_labels(labels)
        skey = self._series_key(clean)
        fval = float(value)
        with self._lock:
            metric_map = self._histograms[dom].setdefault(name, {})
            if skey not in metric_map and len(metric_map) >= _MAX_SERIES_PER_METRIC:
                skey = "__other__"
            buf = metric_map.setdefault(skey, collections.deque(maxlen=_MAX_HISTOGRAM_SAMPLES))
            buf.append(fval)

        if _otel_meter is not None:
            try:
                full_name = f"quantpilot.{dom}.{name}"
                hist = self._otel_histograms.get(full_name)
                if hist is None:
                    hist = _otel_meter.create_histogram(full_name)
                    self._otel_histograms[full_name] = hist
                hist.record(fval, attributes=clean)
            except Exception:  # noqa: BLE001
                pass

    def snapshot(self) -> Dict[str, Any]:
        """Return bounded, redacted snapshot across all 7 telemetry domains."""
        domains_out: Dict[str, Any] = {}
        with self._lock:
            for dom in OTEL_METRIC_DOMAINS:
                counters_out = {
                    m_name: dict(series)
                    for m_name, series in self._counters[dom].items()
                }
                hists_out: Dict[str, Any] = {}
                for m_name, series_map in self._histograms[dom].items():
                    hists_out[m_name] = {}
                    for skey, buf in series_map.items():
                        vals = sorted(buf)
                        if not vals:
                            continue
                        n = len(vals)
                        p50 = vals[min(n - 1, int(round(0.50 * (n - 1))))]
                        p95 = vals[min(n - 1, int(round(0.95 * (n - 1))))]
                        hists_out[m_name][skey] = {
                            "count": n,
                            "min": round(vals[0], 3),
                            "p50": round(p50, 3),
                            "p95": round(p95, 3),
                            "max": round(vals[-1], 3),
                        }
                domains_out[dom] = {
                    "counters": counters_out,
                    "histograms": hists_out,
                }
        return {
            "uptime_seconds": round(max(0.0, time.monotonic() - self._process_started_at), 2),
            "bounded_label_allowlist": sorted(ALLOWED_METRIC_LABELS),
            "max_series_per_metric": _MAX_SERIES_PER_METRIC,
            "domains": domains_out,
        }


metrics_registry = BoundedMetricsRegistry()
# Record process startup boot event once on module load
metrics_registry.increment(
    "client_startup",
    "startup_boot_total",
    1.0,
    labels={"boot_type": "cold", "runtime_mode": get_effective_runtime_mode()},
)


def _classify_request_domain(path: str) -> str:
    p = str(path or "").lower()
    if p.startswith("/api/market/"):
        return "data_requests"
    if p.startswith(("/api/backtest/", "/api/jobs", "/api/strategy-lab/", "/api/predictions/", "/api/screener/", "/api/scoring/")):
        return "research_compute"
    if p.startswith("/api/monitor/"):
        return "background_scan"
    if p.startswith("/api/reports/"):
        return "daily_report"
    if p.startswith(("/api/alerts", "/api/signals/")):
        return "opportunity_alerts"
    if p.startswith("/api/trading/"):
        return "trading"
    return "client_startup"


# ---------------------------------------------------------------------------
# FastAPI HTTP Correlation & Telemetry Middleware Helper
# ---------------------------------------------------------------------------
async def telemetry_http_middleware(request: Request, call_next):
    """Attach sanitized X-Request-Id & X-Trace-Id to every HTTP response and record bounded metrics."""
    req_id = sanitize_request_id(request.headers.get("x-request-id"))
    trace_id = resolve_trace_id(
        request.headers.get("x-trace-id"),
        request.headers.get("traceparent"),
    )
    request.state.request_id = req_id
    request.state.trace_id = trace_id

    tok_req = request_id_var.set(req_id)
    tok_tr = trace_id_var.set(trace_id)
    t0 = time.perf_counter()
    domain = _classify_request_domain(request.url.path)
    route_group = _normalize_route_group(request.url.path)
    method = str(request.method or "GET").upper()[:8]

    span_cm = None
    if _otel_tracer is not None:
        try:
            span_cm = _otel_tracer.start_as_current_span(f"{method} {route_group}")
        except Exception:  # noqa: BLE001
            span_cm = None

    status_code = 500
    try:
        if span_cm is not None:
            with span_cm as span:
                try:
                    span.set_attribute("http.method", method)
                    span.set_attribute("http.route", route_group)
                    span.set_attribute("quantpilot.domain", domain)
                except Exception:  # noqa: BLE001
                    pass
                response = await call_next(request)
                status_code = int(getattr(response, "status_code", 200))
                try:
                    span.set_attribute("http.status_code", status_code)
                except Exception:  # noqa: BLE001
                    pass
        else:
            response = await call_next(request)
            status_code = int(getattr(response, "status_code", 200))
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        metrics_registry.increment(
            domain,
            "http_errors_total",
            1.0,
            labels={"method": method, "route_group": route_group, "status": "500"},
        )
        emit_structured_event(
            domain,
            "http_unhandled_error",
            level="ERROR",
            fields={"method": method, "route_group": route_group, "error_type": type(exc).__name__, "latency_ms": elapsed_ms},
        )
        response = JSONResponse(
            status_code=500,
            content={
                "detail": "INTERNAL_SERVER_ERROR",
                "code": "INTERNAL_SERVER_ERROR",
                "request_id": req_id,
                "trace_id": trace_id,
            },
        )
        status_code = 500
    finally:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        status_bucket = f"{status_code // 100}xx"
        metrics_registry.increment(
            domain,
            "http_requests_total",
            1.0,
            labels={
                "method": method,
                "route_group": route_group,
                "status": status_bucket,
                "runtime_mode": get_effective_runtime_mode(),
            },
        )
        metrics_registry.observe(
            domain,
            "http_latency_ms",
            elapsed_ms,
            labels={"method": method, "route_group": route_group, "status": status_bucket},
        )
        request_id_var.reset(tok_req)
        trace_id_var.reset(tok_tr)

    response.headers["X-Request-Id"] = req_id
    response.headers["X-Trace-Id"] = trace_id
    return response


def install_telemetry_middleware(app: FastAPI) -> None:
    """Install the correlation & telemetry HTTP middleware on a FastAPI application."""
    app.middleware("http")(telemetry_http_middleware)


# ---------------------------------------------------------------------------
# Secret-Redacting Diagnostics Bundle Builder
# ---------------------------------------------------------------------------
def build_diagnostics_bundle(
    *,
    health_snapshot: Dict[str, Any],
    request: Optional[Request] = None,
    worker_summary: Optional[Dict[str, Any]] = None,
    oms_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble a secret-redacted, self-contained diagnostics export bundle (F21 / A46)."""
    req_id, trace_id = get_or_init_request_correlation(request)
    runtime_mode = str(health_snapshot.get("runtime_mode") or get_effective_runtime_mode())
    metrics_snap = metrics_registry.snapshot()

    bundle: Dict[str, Any] = {
        "schema_version": "1.0",
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "app_name": str(health_snapshot.get("app_name") or settings.APP_NAME),
        "version": str(health_snapshot.get("version") or settings.APP_VERSION),
        "app_version": str(health_snapshot.get("version") or settings.APP_VERSION),
        "environment": str(health_snapshot.get("environment") or settings.ENVIRONMENT),
        "runtime_mode": runtime_mode,
        "status": str(health_snapshot.get("status") or "HEALTHY"),
        "redaction_applied": True,
        "correlation": {
            "request_id": req_id,
            "trace_id": trace_id,
        },
        "otel": {
            "service_name": "quantpilot-ai",
            "api_available": _OTEL_API_AVAILABLE,
            "sdk_available": _OTEL_SDK_AVAILABLE,
            "domains": list(OTEL_METRIC_DOMAINS),
        },
        "auth_context": health_snapshot.get("auth_context") or {},
        "subsystems_v2": health_snapshot.get("subsystems_v2") or {},
        "subsystems": health_snapshot.get("subsystems") or {},
        "database": {
            "connected": bool(health_snapshot.get("database_connected")),
            "persistence_backend": health_snapshot.get("persistence_backend"),
            "database_url_masked": health_snapshot.get("database_url_masked"),
            "error": health_snapshot.get("database_error"),
        },
        "cache": {
            "cache_type": health_snapshot.get("cache_type"),
            "redis_configured": bool(health_snapshot.get("redis_configured")),
            "redis_connected": health_snapshot.get("redis_connected"),
            "cache_stats": health_snapshot.get("cache_stats") or {},
        },
        "metrics": metrics_snap,
        "telemetry": {
            "otel_api_available": _OTEL_API_AVAILABLE,
            "otel_sdk_available": _OTEL_SDK_AVAILABLE,
            "domains": metrics_snap["domains"],
            "bounded_label_allowlist": metrics_snap["bounded_label_allowlist"],
        },
        "worker_summary": worker_summary or {},
        "oms_summary": oms_summary or {},
        "recent_events": get_recent_structured_events(limit=50),
    }

    extra_secrets: List[str] = []
    if request is not None:
        for hdr_name in ("cookie", "authorization", "x-quantpilot-local-token", "x-quantpilot-service-secret"):
            hv = request.headers.get(hdr_name)
            if hv and len(hv.strip()) >= 6:
                extra_secrets.append(hv.strip())
                for part in hv.split(";"):
                    if "=" in part:
                        val = part.split("=", 1)[1].strip()
                        if len(val) >= 6:
                            extra_secrets.append(val)

    # Final fail-closed redaction pass across the entire payload
    return redact_sensitive_payload(bundle, extra_secrets=extra_secrets)
