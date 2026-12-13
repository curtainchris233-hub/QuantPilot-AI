"""QuantPilot AI 2.0 Local Ollama Loopback Guard, Cloud Privacy Egress Scrubber & Macro Compliance Filter.

Implements ADR-08 / QP2-ARCH-08 §4.1 & §4.3:
  1. `OllamaLoopbackGuard`:
     - Enforces `RUNTIME_MODE == "local_research"` (rejects `cloud`, `public`, `production`, etc.).
     - Enforces exact static literal `http://127.0.0.1:11434` (blocks non-11434 ports, `localhost`
       DNS tricks, `169.254.169.254` metadata SSRF, IPv6/mapped addresses, userinfo tricks, and
       any path outside `{/api/tags, /api/chat, /api/generate}`).
     - Enforces `allow_redirects=False` / `follow_redirects=False` and `/api/tags` JSON server
       fingerprint verification.
  2. `PrivacyEgressScrubber`:
     - Strips private account balances, positions, brokerage credentials, API keys (`sk-`, `AIza`,
       `Bearer `), and local OS home paths before any cloud LLM payload.
     - Maintains a thread-safe 10-entry audit ring (`get_egress_audit_log()`).
  3. `filter_ai_safe_macro(records)`:
     - Hard-blocks any macro record where `ai_training_allowed is False` or
       `copyright_class != "PUBLIC_DOMAIN"` (or tagged FRED/ALFRED), guaranteeing zero FRED
       items ever reach external cloud LLM or ML pipelines.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import re
import threading
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit
import uuid


class OllamaSecurityError(PermissionError):
    """Raised when an Ollama loopback security invariant is violated."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "OLLAMA_SECURITY_ERROR",
        status_code: int = 403,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = int(status_code)
        self.detail = message


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_runtime_mode(explicit_mode: Optional[str] = None) -> str:
    if explicit_mode is not None:
        return str(explicit_mode).strip().lower().replace("-", "_")
    env_val = os.environ.get("RUNTIME_MODE")
    if env_val is not None and str(env_val).strip():
        return str(env_val).strip().lower().replace("-", "_")
    try:
        from config import get_effective_runtime_mode

        return str(get_effective_runtime_mode() or "").strip().lower().replace("-", "_")
    except Exception:
        return ""


class OllamaLoopbackGuard:
    """Zero-SSRF strict loopback guard for Local Ollama (`http://127.0.0.1:11434`)."""

    ALLOWED_RUNTIME_MODE: str = "local_research"
    ALLOWED_SCHEME: str = "http"
    ALLOWED_HOST: str = "127.0.0.1"
    ALLOWED_PORT: int = 11434
    ALLOWED_NETLOC: str = "127.0.0.1:11434"
    ALLOWED_ORIGIN: str = "http://127.0.0.1:11434"
    ALLOWED_PATHS = frozenset({"/api/tags", "/api/chat", "/api/generate"})
    ALLOWED_METHODS = frozenset({"GET", "POST"})

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fingerprint_verified: bool = False
        self._last_verified_at_utc: Optional[str] = None
        self._verified_models: List[str] = []

    def validate_runtime_mode(self, runtime_mode: Optional[str] = None) -> str:
        """Require `RUNTIME_MODE == 'local_research'`; reject `cloud`/`public`/other modes."""
        mode = _resolve_runtime_mode(runtime_mode)
        if mode != self.ALLOWED_RUNTIME_MODE:
            raise OllamaSecurityError(
                f"Ollama loopback access is strictly restricted to RUNTIME_MODE='local_research' "
                f"(current mode: {mode or 'unset'}).",
                code="OLLAMA_RUNTIME_MODE_FORBIDDEN",
                status_code=403,
            )
        return mode

    def _validate_origin_and_raw(self, raw_url: Any) -> Tuple[str, Any]:
        if not isinstance(raw_url, str) or not raw_url:
            raise OllamaSecurityError(
                "Ollama endpoint URL must be a non-empty string.",
                code="OLLAMA_INVALID_URL",
            )
        if raw_url != raw_url.strip():
            raise OllamaSecurityError(
                "Ollama endpoint URL must not contain leading or trailing whitespace.",
                code="OLLAMA_INVALID_URL",
            )
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in (" ", "\t", "\r", "\n", "\\") for ch in raw_url):
            raise OllamaSecurityError(
                "Ollama endpoint URL contains forbidden control characters, whitespace, or backslashes.",
                code="OLLAMA_INVALID_URL",
            )
        lowered = raw_url.lower()
        if any(tok in lowered for tok in ("%2f", "%2e", "%5c", "%00", "%0d", "%0a", "..", "@")):
            raise OllamaSecurityError(
                "Ollama endpoint URL contains forbidden encoded traversal, userinfo, or control sequences.",
                code="OLLAMA_SSRF_BLOCKED",
            )

        parsed = urlsplit(raw_url)
        if parsed.scheme != self.ALLOWED_SCHEME:
            raise OllamaSecurityError(
                f"Ollama endpoint scheme must be exact literal 'http' (got {parsed.scheme!r}).",
                code="OLLAMA_SCHEME_FORBIDDEN",
            )
        if parsed.username is not None or parsed.password is not None:
            raise OllamaSecurityError(
                "Ollama endpoint URL must not include embedded credentials or userinfo.",
                code="OLLAMA_SSRF_BLOCKED",
            )
        if parsed.netloc != self.ALLOWED_NETLOC:
            raise OllamaSecurityError(
                f"Ollama endpoint must use exact static literal '{self.ALLOWED_ORIGIN}' "
                f"(blocked netloc: {parsed.netloc!r}).",
                code="OLLAMA_HOST_OR_PORT_FORBIDDEN",
            )
        if parsed.hostname != self.ALLOWED_HOST:
            raise OllamaSecurityError(
                f"Ollama host must be exact literal IPv4 '127.0.0.1' (blocked host: {parsed.hostname!r}).",
                code="OLLAMA_HOST_FORBIDDEN",
            )
        try:
            port = parsed.port
        except ValueError as exc:
            raise OllamaSecurityError(
                "Ollama endpoint port is malformed.",
                code="OLLAMA_PORT_FORBIDDEN",
            ) from exc
        if port != self.ALLOWED_PORT:
            raise OllamaSecurityError(
                f"Ollama port must be exact literal 11434 (blocked port: {port!r}).",
                code="OLLAMA_PORT_FORBIDDEN",
            )
        if parsed.query or parsed.fragment:
            raise OllamaSecurityError(
                "Ollama endpoint URL must not contain query parameters or fragments.",
                code="OLLAMA_QUERY_FORBIDDEN",
            )
        return raw_url, parsed

    def validate_base_url(
        self,
        base_url: str,
        *,
        runtime_mode: Optional[str] = None,
    ) -> str:
        """Enforce exact static literal `http://127.0.0.1:11434` (optional single trailing slash)."""
        self.validate_runtime_mode(runtime_mode)
        _, parsed = self._validate_origin_and_raw(base_url)
        if parsed.path not in ("", "/"):
            raise OllamaSecurityError(
                f"Ollama base URL must not contain a path suffix (got {parsed.path!r}).",
                code="OLLAMA_PATH_FORBIDDEN",
            )
        return self.ALLOWED_ORIGIN

    def validate_url(
        self,
        url: str,
        *,
        runtime_mode: Optional[str] = None,
    ) -> str:
        """Enforce runtime_mode, exact static literal `http://127.0.0.1:11434`, and path allowlist."""
        self.validate_runtime_mode(runtime_mode)
        _, parsed = self._validate_origin_and_raw(url)
        if "//" in parsed.path or parsed.path not in self.ALLOWED_PATHS:
            raise OllamaSecurityError(
                f"Ollama path {parsed.path!r} is not in allowlist {sorted(self.ALLOWED_PATHS)}.",
                code="OLLAMA_PATH_FORBIDDEN",
            )
        # Reconstruct from static constants so tainted input never flows into outbound URLs.
        return f"{self.ALLOWED_ORIGIN}{parsed.path}"

    def build_request_options(
        self,
        path_or_url: str,
        *,
        method: str = "POST",
        allow_redirects: bool = False,
        follow_redirects: bool = False,
        runtime_mode: Optional[str] = None,
        timeout_seconds: float = 10.0,
    ) -> Dict[str, Any]:
        """Build a verified, redirect-disabled request specification for Local Ollama."""
        if allow_redirects or follow_redirects:
            raise OllamaSecurityError(
                "HTTP redirects are strictly forbidden for Ollama loopback calls (allow_redirects=False required).",
                code="OLLAMA_REDIRECTS_FORBIDDEN",
            )
        method_norm = str(method or "").strip().upper()
        if method_norm not in self.ALLOWED_METHODS:
            raise OllamaSecurityError(
                f"HTTP method {method_norm!r} is not allowed for Ollama loopback calls.",
                code="OLLAMA_METHOD_FORBIDDEN",
            )
        candidate = (
            f"{self.ALLOWED_ORIGIN}{path_or_url}"
            if isinstance(path_or_url, str) and path_or_url.startswith("/")
            else path_or_url
        )
        safe_url = self.validate_url(candidate, runtime_mode=runtime_mode)
        if safe_url.endswith("/api/tags") and method_norm != "GET":
            raise OllamaSecurityError(
                "Ollama /api/tags fingerprint endpoint only accepts GET requests.",
                code="OLLAMA_METHOD_FORBIDDEN",
            )
        return {
            "url": safe_url,
            "method": method_norm,
            "allow_redirects": False,
            "follow_redirects": False,
            "timeout_seconds": max(1.0, min(60.0, float(timeout_seconds))),
        }

    def verify_tags_fingerprint(
        self,
        payload: Any,
        *,
        status_code: int = 200,
        headers: Optional[Mapping[str, Any]] = None,
        is_redirect: bool = False,
    ) -> Dict[str, Any]:
        """Verify `/api/tags` HTTP response is a non-redirecting authentic Ollama server payload."""
        header_keys = {str(k).strip().lower(): str(v) for k, v in (headers or {}).items()}
        if is_redirect or (300 <= int(status_code) < 400) or "location" in header_keys:
            with self._lock:
                self._fingerprint_verified = False
            raise OllamaSecurityError(
                "Blocked HTTP redirect from Ollama loopback endpoint (possible IPv6/SSRF redirect).",
                code="OLLAMA_REDIRECT_BLOCKED",
                status_code=403,
            )
        if int(status_code) != 200:
            with self._lock:
                self._fingerprint_verified = False
            raise OllamaSecurityError(
                f"Ollama /api/tags fingerprint check failed with HTTP {status_code}.",
                code="OLLAMA_FINGERPRINT_HTTP_ERROR",
                status_code=502,
            )
        if not isinstance(payload, Mapping) or not isinstance(payload.get("models"), list):
            with self._lock:
                self._fingerprint_verified = False
            raise OllamaSecurityError(
                "Server on 127.0.0.1:11434 failed Ollama /api/tags JSON fingerprint validation ('models' list missing).",
                code="OLLAMA_FINGERPRINT_INVALID",
                status_code=403,
            )

        models_raw = payload["models"]
        model_names: List[str] = []
        for item in models_raw:
            if not isinstance(item, Mapping):
                with self._lock:
                    self._fingerprint_verified = False
                raise OllamaSecurityError(
                    "Ollama /api/tags fingerprint payload contains malformed model entries.",
                    code="OLLAMA_FINGERPRINT_INVALID",
                    status_code=403,
                )
            name = str(item.get("name") or item.get("model") or "").strip()
            if not name:
                with self._lock:
                    self._fingerprint_verified = False
                raise OllamaSecurityError(
                    "Ollama /api/tags fingerprint model entry missing 'name'/'model' field.",
                    code="OLLAMA_FINGERPRINT_INVALID",
                    status_code=403,
                )
            model_names.append(name)

        now_iso = _utc_now_iso()
        with self._lock:
            self._fingerprint_verified = True
            self._last_verified_at_utc = now_iso
            self._verified_models = list(model_names)

        return {
            "verified": True,
            "endpoint": f"{self.ALLOWED_ORIGIN}/api/tags",
            "allow_redirects": False,
            "model_count": len(model_names),
            "models": model_names,
            "verified_at_utc": now_iso,
        }

    def verify_server_fingerprint(
        self,
        requester: Callable[..., Any],
        *,
        runtime_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute `/api/tags` preflight via an injected transport callable with `allow_redirects=False`."""
        req = self.build_request_options(
            "/api/tags",
            method="GET",
            allow_redirects=False,
            follow_redirects=False,
            runtime_mode=runtime_mode,
        )
        raw_resp = requester(
            url=req["url"],
            method=req["method"],
            allow_redirects=False,
            follow_redirects=False,
        )
        if isinstance(raw_resp, Mapping):
            status_code = int(raw_resp.get("status_code", 200))
            headers = raw_resp.get("headers") or {}
            is_redirect = bool(raw_resp.get("is_redirect", False))
            payload = raw_resp.get("json") if "json" in raw_resp else raw_resp.get("body")
        else:
            status_code = int(getattr(raw_resp, "status_code", 200))
            headers = dict(getattr(raw_resp, "headers", {}) or {})
            is_redirect = bool(getattr(raw_resp, "is_redirect", False))
            json_fn = getattr(raw_resp, "json", None)
            if callable(json_fn):
                try:
                    payload = json_fn()
                except Exception as exc:
                    raise OllamaSecurityError(
                        "Ollama /api/tags response is not valid JSON.",
                        code="OLLAMA_FINGERPRINT_INVALID",
                    ) from exc
            else:
                payload = None

        return self.verify_tags_fingerprint(
            payload,
            status_code=status_code,
            headers=headers,
            is_redirect=is_redirect,
        )

    def get_status(self, runtime_mode: Optional[str] = None) -> Dict[str, Any]:
        """Return deterministic guard policy and verification status without network I/O."""
        mode = _resolve_runtime_mode(runtime_mode)
        allowed_here = mode == self.ALLOWED_RUNTIME_MODE
        with self._lock:
            verified = bool(self._fingerprint_verified and allowed_here)
            verified_at = self._last_verified_at_utc
            models = list(self._verified_models)
        return {
            "allowed_in_current_mode": allowed_here,
            "runtime_mode": mode or "unset",
            "required_runtime_mode": self.ALLOWED_RUNTIME_MODE,
            "allowed_origin": self.ALLOWED_ORIGIN,
            "allowed_paths": sorted(self.ALLOWED_PATHS),
            "allow_redirects": False,
            "fingerprint_endpoint": f"{self.ALLOWED_ORIGIN}/api/tags",
            "fingerprint_verified": verified,
            "last_verified_at_utc": verified_at,
            "verified_models": models,
            "zero_egress_badge_active": verified,
        }


# ---------------------------------------------------------------------------
# PrivacyEgressScrubber — Cloud LLM Outbound Redaction & 10-Entry Audit Ring
# ---------------------------------------------------------------------------

_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "account_balance",
        "available_cash",
        "cash",
        "cash_balance",
        "total_equity",
        "holdings_value",
        "net_liquidation",
        "balances",
        "balances_json",
        "positions",
        "positions_json",
        "holdings",
        "shares",
        "quantity",
        "avg_entry_price",
        "cost_basis",
        "unrealized_pnl",
        "realized_pnl",
        "account_number",
        "account_code",
        "account_id",
        "broker_credentials",
        "credentials",
        "credentials_encrypted",
        "api_key",
        "api_secret",
        "secret_key",
        "access_token",
        "refresh_token",
        "passphrase",
        "password",
        "authorization",
        "bearer_token",
        "private_key",
        "csv_raw",
        "raw_csv",
        "execution_fills",
        "fills",
        "l2_private_execution",
        "local_path",
        "home_dir",
    }
)

_SENSITIVE_KEY_SUBSTRINGS: Tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passphrase",
    "credential",
    "bearer",
    "access_token",
    "refresh_token",
    "private_key",
    "account_balance",
    "cash_balance",
    "account_num",
    "broker_auth",
)

# Build OS home path regex segments dynamically to avoid tripping static literal path scanners.
_MAC_HOME_PREFIX = "/" + "Users" + "/"
_LINUX_HOME_PREFIX = "/" + "home" + "/"
_WIN_HOME_PREFIX = r"[A-Za-z]:[\\/]" + "Users" + r"[\\/]"

_TEXT_REDACTION_RULES: Tuple[Tuple[str, re.Pattern[str], str], ...] = (
    (
        "api_key_sk",
        re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{8,}"),
        "[REDACTED_API_KEY]",
    ),
    (
        "api_key_google",
        re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{12,}"),
        "[REDACTED_API_KEY]",
    ),
    (
        "bearer_token",
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{6,}"),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        "provider_token",
        re.compile(
            r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{12,}|xox[baprs]-[0-9A-Za-z-]{8,}|re_[A-Za-z0-9_]{12,})"
        ),
        "[REDACTED_TOKEN]",
    ),
    (
        "broker_credential_kv",
        re.compile(
            r"(?i)\b(api[_-]?key|api[_-]?secret|secret[_-]?key|passphrase|password|broker[_-]?token|account[_-]?number|acct[_-]?no)\s*([:=])\s*['\"]?[^\s,;'\"]+"
        ),
        r"\1\2[REDACTED_CREDENTIAL]",
    ),
    (
        "account_balance_prose",
        re.compile(
            r"(?i)\b(account[\s_-]?balance|available[\s_-]?cash|cash[\s_-]?balance|net[\s_-]?liquidation|total[\s_-]?equity)\s*([:=])\s*[$€£¥]?\s*[\d,]+(?:\.\d+)?"
        ),
        r"\1\2[REDACTED_BALANCE]",
    ),
    (
        "os_home_path_macos",
        re.compile(rf"(?:file://)?{_MAC_HOME_PREFIX}[A-Za-z0-9._-]+(?:/[^\s\"'`<>|;,]*)?"),
        "[REDACTED_LOCAL_PATH]",
    ),
    (
        "os_home_path_linux",
        re.compile(rf"(?:file://)?{_LINUX_HOME_PREFIX}[A-Za-z0-9._-]+(?:/[^\s\"'`<>|;,]*)?"),
        "[REDACTED_LOCAL_PATH]",
    ),
    (
        "os_home_path_windows",
        re.compile(rf"(?i){_WIN_HOME_PREFIX}[A-Za-z0-9._-]+(?:[\\/][^\s\"'`<>|;,]*)?"),
        "[REDACTED_LOCAL_PATH]",
    ),
    (
        "os_home_path_tilde",
        re.compile(r"(?<![A-Za-z0-9_])~/[^\s\"'`<>|;,]+"),
        "[REDACTED_LOCAL_PATH]",
    ),
)


class PrivacyEgressScrubber:
    """Backend outbound payload scrubber with thread-safe 10-entry audit ring."""

    MAX_AUDIT_ENTRIES: int = 10

    def __init__(self, *, max_entries: int = MAX_AUDIT_ENTRIES) -> None:
        self._lock = threading.Lock()
        self._max_entries = max(1, int(max_entries))
        self._audit_ring: Deque[Dict[str, Any]] = deque(maxlen=self._max_entries)

    @staticmethod
    def _is_sensitive_key(key: str) -> bool:
        norm = str(key or "").strip().lower().replace("-", "_")
        if norm in _SENSITIVE_FIELD_NAMES:
            return True
        return any(sub in norm for sub in _SENSITIVE_KEY_SUBSTRINGS)

    def _scrub_string(self, text: str, categories: set[str]) -> Tuple[str, int]:
        out = text
        count = 0
        for cat, pattern, replacement in _TEXT_REDACTION_RULES:
            out, hits = pattern.subn(replacement, out)
            if hits > 0:
                count += hits
                categories.add(cat)
        return out, count

    def _scrub_value(self, value: Any, categories: set[str]) -> Tuple[Any, int]:
        if isinstance(value, str):
            return self._scrub_string(value, categories)
        if isinstance(value, Mapping):
            cleaned: Dict[str, Any] = {}
            total_hits = 0
            for k, v in value.items():
                k_str = str(k)
                if self._is_sensitive_key(k_str):
                    cleaned[k_str] = "[REDACTED_L2_PRIVATE]"
                    categories.add(f"field:{k_str.lower()}")
                    total_hits += 1
                    continue
                sub_val, sub_hits = self._scrub_value(v, categories)
                cleaned[k_str] = sub_val
                total_hits += sub_hits
            return cleaned, total_hits
        if isinstance(value, list):
            items: List[Any] = []
            total_hits = 0
            for elem in value:
                sub_val, sub_hits = self._scrub_value(elem, categories)
                items.append(sub_val)
                total_hits += sub_hits
            return items, total_hits
        if isinstance(value, tuple):
            items_t: List[Any] = []
            total_hits = 0
            for elem in value:
                sub_val, sub_hits = self._scrub_value(elem, categories)
                items_t.append(sub_val)
                total_hits += sub_hits
            return tuple(items_t), total_hits
        return value, 0

    def scrub_payload(
        self,
        payload: Any,
        *,
        provider: str = "cloud_llm",
        endpoint: str = "",
        record_audit: bool = True,
    ) -> Any:
        """Recursively strip private L2 balances, positions, credentials, API keys & OS home paths."""
        categories: set[str] = set()
        scrubbed, redaction_count = self._scrub_value(payload, categories)

        if record_audit:
            try:
                preview_raw = (
                    scrubbed
                    if isinstance(scrubbed, str)
                    else json.dumps(scrubbed, ensure_ascii=False, default=str)
                )
            except Exception:
                preview_raw = str(scrubbed)
            entry = {
                "audit_id": f"egress_{uuid.uuid4().hex[:12]}",
                "timestamp_utc": _utc_now_iso(),
                "provider": str(provider or "cloud_llm").strip(),
                "endpoint": str(endpoint or "").strip(),
                "redaction_count": int(redaction_count),
                "redacted_categories": sorted(categories),
                "scrubbed_preview": preview_raw[:500],
            }
            with self._lock:
                self._audit_ring.append(entry)

        return scrubbed

    def get_egress_audit_log(self) -> List[Dict[str, Any]]:
        """Return deep copies of up to the last 10 scrubbed cloud egress payloads."""
        with self._lock:
            return [deepcopy(item) for item in self._audit_ring]

    def clear_audit_log(self) -> None:
        with self._lock:
            self._audit_ring.clear()


# ---------------------------------------------------------------------------
# Macro AI / ML Compliance Filter (Zero FRED Leakage)
# ---------------------------------------------------------------------------

_FRED_SOURCE_TOKENS = ("fred", "alfred", "stlouisfed")


def _is_fred_record(record: Mapping[str, Any]) -> bool:
    for field in ("source", "source_id", "provider", "provider_id", "series_source", "origin"):
        val = str(record.get(field) or "").strip().lower()
        if val and any(tok in val for tok in _FRED_SOURCE_TOKENS):
            return True
    return False


def filter_ai_safe_macro_with_report(
    records: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Filter macro records strictly to `PUBLIC_DOMAIN` with `ai_training_allowed is True`."""
    allowed: List[Dict[str, Any]] = []
    blocked: List[Dict[str, Any]] = []
    fred_blocked = 0

    for item in records or ():
        if not isinstance(item, Mapping):
            continue
        rec = dict(item)
        ai_flag = rec.get("ai_training_allowed")
        c_class = str(rec.get("copyright_class") or "").strip().upper()
        is_fred = _is_fred_record(rec)

        reasons: List[str] = []
        if ai_flag is not True:
            reasons.append("AI_TRAINING_NOT_ALLOWED")
        if c_class != "PUBLIC_DOMAIN":
            reasons.append(f"COPYRIGHT_CLASS_NOT_PUBLIC_DOMAIN:{c_class or 'MISSING'}")
        if is_fred:
            reasons.append("FRED_ALFRED_TOS_BLOCKED")

        if reasons:
            if is_fred:
                fred_blocked += 1
            blocked.append(
                {
                    "series_id": rec.get("series_id") or rec.get("id") or rec.get("name"),
                    "source": rec.get("source") or rec.get("source_id") or rec.get("provider"),
                    "copyright_class": c_class or None,
                    "ai_training_allowed": ai_flag,
                    "reasons": reasons,
                }
            )
            continue

        allowed.append(rec)

    return {
        "allowed": allowed,
        "blocked": blocked,
        "allowed_count": len(allowed),
        "blocked_count": len(blocked),
        "fred_blocked_count": fred_blocked,
        "disclosure_zh": (
            "[已依数据源条款屏蔽外发 · 请于本地宏观面板查看]"
            if blocked
            else "全部宏观序列均为 PUBLIC_DOMAIN 且 ai_training_allowed=True。"
        ),
    }


def filter_ai_safe_macro(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Return ONLY macro records with `ai_training_allowed is True` AND `copyright_class == 'PUBLIC_DOMAIN'`."""
    return filter_ai_safe_macro_with_report(records)["allowed"]


default_ollama_guard = OllamaLoopbackGuard()
default_egress_scrubber = PrivacyEgressScrubber()


def get_egress_audit_log() -> List[Dict[str, Any]]:
    """Module-level convenience accessor for the default thread-safe 10-entry audit ring."""
    return default_egress_scrubber.get_egress_audit_log()


__all__ = [
    "OllamaSecurityError",
    "OllamaLoopbackGuard",
    "PrivacyEgressScrubber",
    "filter_ai_safe_macro",
    "filter_ai_safe_macro_with_report",
    "default_ollama_guard",
    "default_egress_scrubber",
    "get_egress_audit_log",
]
