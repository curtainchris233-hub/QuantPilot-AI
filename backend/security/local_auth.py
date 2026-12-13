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
    """Return True iff Origin is absent (None), exact Electron app://quantpilot.local, or http://127.0.0.1(:port) / http://localhost(:port)."""
    if origin is None:
        return True
    if not isinstance(origin, str) or origin != origin.strip():
        return False
    if origin == "app://quantpilot.local":
        return True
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
# broker account mutations, risk-policy / unlock-live, formal live approvals, autonomous bots,
# and cloud worker outbound dispatch).
#
# Note (P2-B decision): local_paper simulation order intent / confirm / cancel and local_paper-scoped
# kill-switch are allowed in `local_research` ONLY after strict target-account/order validation in
# `LOCAL_PAPER_SCOPED_ROUTES` (`enforce_local_paper_*` helpers below). Any attempt to target a
# non-`local_paper` or `LIVE` account/order still returns 403 LOCAL_ADMIN_FORBIDDEN.
LOCAL_PAPER_SCOPED_ROUTES: FrozenSet[Tuple[str, str]] = frozenset(
    {
        ("POST", "/api/trading/orders/intent"),
        ("POST", "/api/trading/orders/{order_id}/confirm"),
        ("POST", "/api/trading/orders/{order_id}/cancel"),
        ("POST", "/api/trading/kill-switch"),
    }
)

# Manual / CSV research ledger routes allowed in `local_research` ONLY for `manual_imported`
# accounts (strictly isolated from live brokers okx/binance/longbridge/ibkr and cloud admin).
LOCAL_MANUAL_LEDGER_ROUTES: FrozenSet[Tuple[str, str]] = frozenset(
    {
        ("POST", "/api/trading/accounts/manual"),
        ("POST", "/api/trading/accounts/{account_id}/import-csv"),
        ("GET", "/api/trading/accounts/{account_id}/reconcile"),
        ("PATCH", "/api/trading/journal/notes/{order_id}"),
        ("POST", "/api/trading/journal/notes"),
    }
)

LOCAL_ADMIN_FORBIDDEN_ROUTES: FrozenSet[Tuple[str, str]] = frozenset(
    {
        # Broker accounts, vault mutations, live risk-policy & unlock-live
        ("POST", "/api/trading/accounts"),
        ("PATCH", "/api/trading/accounts/{account_id}"),
        ("DELETE", "/api/trading/accounts/{account_id}"),
        ("POST", "/api/trading/accounts/{account_id}/test"),
        ("POST", "/api/trading/accounts/{account_id}/sync"),
        ("POST", "/api/trading/risk-policy"),
        ("POST", "/api/trading/unlock-live"),
        # Live / OMS reconciliation & signal-direct order confirmation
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


def is_local_paper_account(account: Any) -> bool:
    """Return True iff `account` is strictly the built-in local_paper PAPER account."""
    if account is None:
        return False
    broker = str(getattr(account, "broker", "") or "").strip().lower()
    env = str(getattr(account, "environment", "") or "").strip().upper()
    return broker == "local_paper" and env == "PAPER"


def is_manual_imported_account(account: Any) -> bool:
    """Return True iff `account` is strictly a local manual/CSV imported ledger book."""
    if account is None:
        return False
    broker = str(getattr(account, "broker", "") or "").strip().lower()
    env = str(getattr(account, "environment", "") or "").strip().upper()
    access_mode = str(getattr(account, "access_mode", "") or "").strip().upper()
    return broker == "manual_imported" and env in ("MANUAL", "PAPER") and access_mode == "MANUAL_LEDGER"


def is_local_research_book_account(account: Any) -> bool:
    """Return True iff `account` is either local_paper or manual_imported (never an external/live broker)."""
    return is_local_paper_account(account) or is_manual_imported_account(account)


def enforce_manual_imported_account_scope(account: Any) -> None:
    """Block manual/CSV ledger writes targeting non-`manual_imported` / LIVE / external broker accounts."""
    if not is_manual_imported_account(account):
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )


def enforce_local_paper_account_scope(account: Any) -> None:
    """In `local_research` mode, block any trading write targeting non-`local_paper` / LIVE accounts."""
    if not is_local_research_mode():
        return
    if not is_local_paper_account(account):
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )


def enforce_local_paper_order_scope(
    order: Any,
    account: Any = None,
    *,
    require_account: bool = True,
) -> None:
    """In `local_research` mode, block order confirm/cancel unless both order and bound account are `local_paper / PAPER`."""
    if not is_local_research_mode():
        return
    if order is None:
        return
    ord_broker = str(getattr(order, "broker", "") or "").strip().lower()
    ord_env = str(getattr(order, "environment", "") or "").strip().upper()
    if ord_broker != "local_paper" or ord_env != "PAPER":
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )
    if require_account:
        if not is_local_paper_account(account):
            raise QuantPilotHttpError(
                status_code=403,
                code="LOCAL_ADMIN_FORBIDDEN",
                detail="LOCAL_ADMIN_FORBIDDEN",
            )
    elif account is not None and not is_local_paper_account(account):
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )


def enforce_local_paper_kill_switch_payload(payload: Optional[Dict[str, Any]], account: Any = None) -> None:
    """In `local_research` mode, reject kill-switch calls targeting live/non-local_paper scopes or accounts."""
    if not is_local_research_mode():
        return
    body = payload if isinstance(payload, dict) else {}
    raw_broker = str(body.get("broker") or "").strip().lower()
    if raw_broker and raw_broker != "local_paper":
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )
    raw_env = str(body.get("environment") or "").strip().upper()
    if raw_env and raw_env != "PAPER":
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )
    raw_scope = str(body.get("scope") or "").strip().lower()
    if raw_scope and raw_scope not in ("local_paper", "paper"):
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )
    if body.get("account_id") is not None and not is_local_paper_account(account):
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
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
