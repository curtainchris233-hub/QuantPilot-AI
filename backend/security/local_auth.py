"""Loopback per-session authentication, Origin guard, and local_owner role isolation (v4.5 D02 / A04 / A05)."""

from __future__ import annotations

import hmac
import os
import re
import secrets
from typing import Any, Dict, FrozenSet, Optional, Tuple

from fastapi import HTTPException, Request

from config import get_effective_runtime_mode, settings

MIN_LOCAL_SESSION_TOKEN_LENGTH = 32
_LOOPBACK_ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(?::([1-9]\d{0,4}))?\Z")


class QuantPilotHttpError(HTTPException):
    """Structured HTTPException carrying both top-level `detail` and `code`."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            detail=detail or code,
            headers=headers,
        )
        self.code = code
        self.extra: Dict[str, Any] = dict(extra or {})


def generate_local_session_token(nbytes: int = 32) -> str:
    """Mint a cryptographically random per-launch loopback token (>=32 chars)."""
    raw_bytes = max(24, int(nbytes))
    token = secrets.token_urlsafe(raw_bytes)
    if len(token) < MIN_LOCAL_SESSION_TOKEN_LENGTH:
        token = secrets.token_hex(24)
    return token


mint_local_session_token = generate_local_session_token


def resolve_expected_local_token() -> str:
    """Resolve configured LOCAL_SESSION_TOKEN, prioritizing os.environ when present."""
    if "LOCAL_SESSION_TOKEN" in os.environ:
        return str(os.environ["LOCAL_SESSION_TOKEN"])
    attr_val = getattr(settings, "LOCAL_SESSION_TOKEN", "")
    return str(attr_val) if attr_val is not None else ""


def is_valid_loopback_origin(origin: Optional[str]) -> bool:
    """Return True iff Origin is absent (None) or strictly http://127.0.0.1(:port) / http://localhost(:port)."""
    if origin is None:
        return True
    if not isinstance(origin, str) or origin != origin.strip():
        return False
    m = _LOOPBACK_ORIGIN_RE.match(origin)
    if not m:
        return False
    port_str = m.group(2)
    if port_str is not None:
        port_num = int(port_str)
        if not (1 <= port_num <= 65535):
            return False
    return True


def is_request_loopback_origin_valid(request: Request) -> bool:
    """Validate raw ASGI and Starlette Origin headers strictly without whitespace stripping."""
    raw_headers = request.scope.get("headers") or []
    raw_origins = [
        bytes(v)
        for k, v in raw_headers
        if isinstance(k, (bytes, bytearray)) and bytes(k).lower() == b"origin"
    ]
    if len(raw_origins) > 1:
        return False
    if len(raw_origins) == 1:
        try:
            decoded_origin = raw_origins[0].decode("utf-8")
        except UnicodeDecodeError:
            return False
        return is_valid_loopback_origin(decoded_origin)
    if "origin" in request.headers:
        return is_valid_loopback_origin(request.headers.get("origin"))
    return True


def validate_loopback_origin(origin: Optional[str]) -> None:
    """Enforce loopback Origin allowlist, rejecting external/empty/whitespace/spoofed origins with 403."""
    if not is_valid_loopback_origin(origin):
        raise QuantPilotHttpError(
            status_code=403,
            code="ORIGIN_FORBIDDEN",
            detail="ORIGIN_FORBIDDEN",
        )


def verify_local_session_token(
    provided_token: Optional[str],
    expected_token: Optional[str] = None,
) -> None:
    """Verify X-QuantPilot-Local-Token (>=32 chars, zero padding) via constant-time hmac.compare_digest."""
    expected = expected_token if expected_token is not None else resolve_expected_local_token()
    if (
        not isinstance(expected, str)
        or expected != expected.strip()
        or len(expected) < MIN_LOCAL_SESSION_TOKEN_LENGTH
    ):
        raise QuantPilotHttpError(
            status_code=401,
            code="LOCAL_SESSION_UNAUTHORIZED",
            detail="LOCAL_SESSION_UNAUTHORIZED",
        )
    if (
        not isinstance(provided_token, str)
        or provided_token != provided_token.strip()
        or len(provided_token) < MIN_LOCAL_SESSION_TOKEN_LENGTH
    ):
        raise QuantPilotHttpError(
            status_code=401,
            code="LOCAL_SESSION_UNAUTHORIZED",
            detail="LOCAL_SESSION_UNAUTHORIZED",
        )
    if not hmac.compare_digest(provided_token.encode("utf-8"), expected.encode("utf-8")):
        raise QuantPilotHttpError(
            status_code=401,
            code="LOCAL_SESSION_UNAUTHORIZED",
            detail="LOCAL_SESSION_UNAUTHORIZED",
        )


# Routes strictly forbidden in RUNTIME_MODE == "local_research" (cloud admin, live OMS/brokers,
# formal live approvals, autonomous live bots, and cloud worker outbound dispatch).
LOCAL_ADMIN_FORBIDDEN_ROUTES: FrozenSet[Tuple[str, str]] = frozenset(
    {
        # Broker accounts, vault mutations, live risk-policy, unlock-live & kill-switch
        ("POST", "/api/trading/accounts"),
        ("PATCH", "/api/trading/accounts/{account_id}"),
        ("DELETE", "/api/trading/accounts/{account_id}"),
        ("POST", "/api/trading/accounts/{account_id}/test"),
        ("POST", "/api/trading/accounts/{account_id}/sync"),
        ("POST", "/api/trading/risk-policy"),
        ("POST", "/api/trading/unlock-live"),
        ("POST", "/api/trading/kill-switch"),
        # Live / OMS order execution & reconciliation
        ("POST", "/api/trading/orders/intent"),
        ("POST", "/api/trading/orders/{order_id}/confirm"),
        ("POST", "/api/trading/orders/{order_id}/cancel"),
        ("POST", "/api/trading/orders/reconcile"),
        ("POST", "/api/trading/accounts/{account_id}/reconcile"),
        ("POST", "/api/signals/confirm-order"),
        # Autonomous trading bots & formal live approvals
        ("POST", "/api/trading/bots"),
        ("PATCH", "/api/trading/bots/{bot_id}"),
        ("DELETE", "/api/trading/bots/{bot_id}"),
        ("POST", "/api/trading/bots/{bot_id}/run"),
        ("POST", "/api/trading/bots/run-all"),
        ("POST", "/api/trading/approvals"),
        ("POST", "/api/trading/approvals/{approval_id}/revoke"),
        ("POST", "/api/trading/onchain/assets"),
        # Formal cloud strategy lifecycle & production drift check
        ("POST", "/api/strategy-lab/versions/{version_id}/promote-shadow"),
        ("POST", "/api/strategy-lab/versions/{version_id}/approve-live"),
        ("POST", "/api/strategy-lab/versions/{version_id}/retire"),
        ("POST", "/api/strategy-lab/drift/check"),
        # Cloud worker, daily report delivery, real-time monitor scan & external webhooks
        ("POST", "/api/reports/daily/generate"),
        ("POST", "/api/reports/daily/{date_str}/send"),
        ("POST", "/api/reports/daily/test-send"),
        ("POST", "/api/monitor/scan"),
        ("POST", "/api/monitor/notify/test"),
        ("POST", "/api/signals/webhook/tradingview"),
        ("POST", "/api/signals/webhook/secret"),
        ("POST", "/api/signals/webhook/test"),
        ("POST", "/api/signals/weekly-digest/push"),
        ("POST", "/api/predictions/train"),
    }
)


def _extract_strict_local_token_from_request(request: Request) -> Optional[str]:
    """Extract X-QuantPilot-Local-Token from raw ASGI bytes, rejecting duplicates/non-UTF8/padding."""
    raw_headers = request.scope.get("headers") or []
    raw_tokens = [
        bytes(v)
        for k, v in raw_headers
        if isinstance(k, (bytes, bytearray)) and bytes(k).lower() == b"x-quantpilot-local-token"
    ]
    if len(raw_tokens) > 1:
        raise QuantPilotHttpError(
            status_code=401,
            code="LOCAL_SESSION_UNAUTHORIZED",
            detail="LOCAL_SESSION_UNAUTHORIZED",
        )
    if len(raw_tokens) == 1:
        try:
            decoded = raw_tokens[0].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise QuantPilotHttpError(
                status_code=401,
                code="LOCAL_SESSION_UNAUTHORIZED",
                detail="LOCAL_SESSION_UNAUTHORIZED",
            ) from exc
        if decoded != decoded.strip():
            raise QuantPilotHttpError(
                status_code=401,
                code="LOCAL_SESSION_UNAUTHORIZED",
                detail="LOCAL_SESSION_UNAUTHORIZED",
            )
        return decoded
    return request.headers.get("X-QuantPilot-Local-Token")


def enforce_local_research_access(request: Request, route_template: str) -> None:
    """Enforce Origin allowlist, X-QuantPilot-Local-Token, and local_owner boundary in local_research mode."""
    # 1. Origin check runs FIRST so untrusted cross-origin probes always get 403 ORIGIN_FORBIDDEN (A04).
    if not is_request_loopback_origin_valid(request):
        raise QuantPilotHttpError(
            status_code=403,
            code="ORIGIN_FORBIDDEN",
            detail="ORIGIN_FORBIDDEN",
        )

    # 2. Allow unauthenticated container/process liveness probe on /healthz only.
    if route_template == "/healthz":
        request.state.viewer_role = "local_owner"
        request.state.access_tier = "LOCAL_RESEARCH"
        request.state.runtime_mode = "local_research"
        request.state.can_access_private_data = True
        return

    # 3. Verify per-launch loopback token via constant-time hmac.compare_digest (zero padding allowed).
    verify_local_session_token(_extract_strict_local_token_from_request(request))

    # 4. Bind immutable local_owner identity (spoofed X-QuantPilot-User-Role: admin is ignored).
    request.state.viewer_role = "local_owner"
    request.state.access_tier = "LOCAL_RESEARCH"
    request.state.runtime_mode = "local_research"
    request.state.can_access_private_data = True

    # 5. Block cloud-admin / live-trading / worker-dispatch mutations (A05).
    method = request.method.upper()
    if (method, route_template) in LOCAL_ADMIN_FORBIDDEN_ROUTES:
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )

    # Also block cloud-owner query scope escalation (?scope=PRIVATE_OWNER or CLOUD_ADMIN) if attempted.
    for val in request.query_params.getlist("scope"):
        if val.strip().upper() in {"CLOUD_ADMIN", "ALL_USERS", "OTHER_USER"}:
            raise QuantPilotHttpError(
                status_code=403,
                code="LOCAL_ADMIN_FORBIDDEN",
                detail="LOCAL_ADMIN_FORBIDDEN",
            )


def is_local_research_mode() -> bool:
    return get_effective_runtime_mode() == "local_research"
