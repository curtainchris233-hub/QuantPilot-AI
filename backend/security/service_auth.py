import hmac
from typing import Dict, Optional
from fastapi import Header, HTTPException, Request
from config import get_effective_runtime_mode, settings
from security.local_auth import QuantPilotHttpError, enforce_local_research_access
from security.public_rate_limit import enforce_public_compute_rate_limit


# Routes not listed here require an administrator, including new routes.
PUBLIC_READ_ROUTES = {
    "/api/workbench/bootstrap",
    "/api/workbench/pulse",
    "/api/search",
    "/api/securities/search",
    "/api/securities/coverage",
    "/api/intelligence/news",
    "/api/intelligence/data-catalog",
    "/api/intelligence/themes",
    "/api/intelligence/rotation",
    "/api/intelligence/anomalies",
    "/api/intelligence/company-events/{symbol}",
    "/api/intelligence/industry-kpis",
    "/api/intelligence/short-otc/{symbol}",
    "/api/intelligence/candidate-factors",
    "/api/market/overview",
    "/api/market/quote/{symbol}",
    "/api/market/quotes",
    "/api/market/bars/{symbol}",
    "/api/market/snapshots/{symbol}",
    "/api/market/fundamentals/{symbol}",
    "/api/market/status",
    "/api/market/macro",
    "/api/market/providers/catalog",
    "/api/market/sectors",
    "/api/market/regime",
    "/api/market/temperature",
    "/api/market/sr-anchors/{symbol}",
    "/api/market/po3-levels/{symbol}",
    "/api/market/options/{symbol}",
    "/api/market/macro-calendar",
    "/api/market/guards/{symbol}",
    "/api/market/data-quality/{symbol}",
    "/api/market/fx-rates",
    "/api/market/stream",
    "/api/predictions/radar",
    "/api/predictions/ablation",
    "/api/predictions/{symbol}",
    "/api/scoring/evaluate/{symbol}",
    "/api/scoring/history/{symbol}",
    "/api/research/{symbol}",
    "/api/trend/analyze/{symbol}",
    "/api/trend/{symbol}/pine",
    "/api/orderflow/{symbol}",
    "/api/signals/calibration",
    "/api/signals/webhook/events",
    "/api/signals/weekly-digest",
    "/api/trading/portfolio/diagnostics",
    "/api/backtest/strategies",
    "/api/backtest/runtime-health",
    "/api/strategy-lab/overview",
    "/api/strategy-lab/versions",
    "/api/strategy-lab/validations",
    "/api/strategy-lab/validations/{report_id}",
    "/api/strategy-lab/experiments",
    "/api/strategy-lab/factors",
    "/api/strategy-lab/families",
    "/api/strategy-lab/rd/sandbox-spec",
    "/api/screener/universe",
    "/api/settings/health",
    "/api/settings/reachability",
    "/api/trading/onchain/assets",
    "/api/engine/library",
    "/api/engine/library/{kind}/{template_id}",
    "/api/engine/universes",
    "/api/engine/dsl/spec",
    "/api/engine/patterns",
    "/api/engine/signals/catalog",
    "/api/engine/factors/catalog",
    "/api/engine/factors/studies",
    "/api/engine/research/trials",
    "/api/engine/sources",
    "/api/engine/versions",
    "/api/engine/versions/{version_id}",
    "/api/engine/deployments",
    "/api/engine/deployments/{deployment_id}/virtual-account",
    "/api/engine/deployments/deviation-audit",
    "/api/engine/formal-signals",
    "/api/engine/subscriptions",
    "/api/engine/autopilot/status",
    "/api/engine/autopilot/arena",
    "/api/engine/autopilot/email-vault",
    "/api/engine/autopilot/daily-brief",
    "/api/engine/autopilot/monitor-feed",
    "/api/engine/portfolio/templates",
    "/api/engine/shadow-arena/audit-log",
    "/api/engine/copilot/presets",
    "/api/engine/quant-analysis/radar",
    "/api/engine/quant-analysis/{symbol}",
    "/api/trading/shadow/sessions",
    "/api/trading/shadow/sessions/{session_id}",
}
PUBLIC_COMPUTE_ROUTES = {
    "/api/intelligence/analyze-event",
    "/api/backtest/run",
    "/api/backtest/walk-forward",
    "/api/backtest/batch-validate",
    "/api/backtest/cash-parking",
    "/api/backtest/param-heatmap",
    "/api/backtest/monte-carlo",
    "/api/strategy-lab/factors/evaluate",
    "/api/trading/portfolio/diagnostics",
    "/api/trading/onchain/pretrade-check",
    "/api/screener/scan",
    "/api/scoring/custom-evaluate",
    "/api/engine/compile",
    "/api/engine/dsl/evaluate",
    "/api/engine/indicators/preview",
    "/api/engine/patterns/scan",
    "/api/engine/signals/scan",
    "/api/engine/signals/backtest",
    "/api/engine/signals/optimize",
    "/api/engine/backtest/portfolio",
    "/api/engine/portfolio/backtest",
    "/api/engine/portfolio/validate-matrix",
    "/api/engine/evolution/run",
    "/api/engine/factors/evaluate",
    "/api/engine/copilot/synthesize",
}
# Public shadow PATCH mutations are disabled in cloud mode (SEC-02); require admin or local_research.
PUBLIC_SHADOW_PATCH_ROUTES: set[str] = set()
# Dedicated least-privilege cron identity (`X-QuantPilot-User-Role: cron` + `X-QuantPilot-Service-Secret`).
CRON_ALLOWED_ROUTES = {
    "/api/engine/autopilot/cron-tick",
}
# External webhook routes that enforce their own mandatory constant-time HMAC secret verification.
WEBHOOK_HMAC_ROUTES = {
    "/api/signals/webhook/tradingview",
    "/api/webhooks/tradingview",
    "/api/webhooks/resend",
}


def gateway_auth_enabled() -> bool:
    mode = get_effective_runtime_mode()
    if mode == "local_research":
        return False
    return (
        mode == "cloud"
        or settings.ENVIRONMENT.strip().lower() != "development"
        or bool(settings.INTERNAL_SERVICE_SECRET.strip())
    )


def _require_gateway_secret(service_secret: Optional[str]) -> None:
    expected_secret = settings.INTERNAL_SERVICE_SECRET.strip()
    if not expected_secret:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "SERVICE_SECRET_NOT_CONFIGURED",
                "message": "服务端未配置内部认证密钥，已拒绝请求。",
            },
        )
    if not service_secret or not hmac.compare_digest(
        service_secret.strip().encode("utf-8"), expected_secret.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail={"code": "GATEWAY_REQUIRED", "message": "请通过 QuantPilot 网页访问。"},
        )


def require_gateway_access(request: Request) -> None:
    """Authenticate the gateway or local session first, then enforce the role on the matched route."""
    route = request.scope["route"].path
    runtime_mode = get_effective_runtime_mode()

    if runtime_mode == "local_research":
        enforce_local_research_access(request, route)
        return

    if not gateway_auth_enabled() or route == "/healthz":
        request.state.viewer_role = "admin"
        request.state.access_tier = "LOCAL_DEV"
        request.state.runtime_mode = runtime_mode
        request.state.can_access_private_data = True
        request.state.is_cron = False
        return

    _require_gateway_secret(request.headers.get("X-QuantPilot-Service-Secret"))
    raw_role = (request.headers.get("X-QuantPilot-User-Role") or "").strip().lower()
    is_admin = raw_role == "admin"
    is_cron = raw_role == "cron"
    request.state.viewer_role = "admin" if is_admin else ("cron" if is_cron else "public")
    request.state.access_tier = "ADMIN" if is_admin else ("CRON" if is_cron else "PUBLIC_READ_ONLY")
    request.state.runtime_mode = runtime_mode
    request.state.can_access_private_data = is_admin
    request.state.is_cron = is_cron
    if is_admin:
        return
    if is_cron:
        if request.method == "POST" and route in CRON_ALLOWED_ROUTES:
            return
        raise HTTPException(
            status_code=403,
            detail={"code": "CRON_SCOPE_FORBIDDEN", "message": "定时任务身份仅允许触发授权调度接口。"},
        )

    private_scope = any(
        value.strip().upper() == "PRIVATE_OWNER"
        for value in request.query_params.getlist("scope")
    )
    public_read = request.method in {"GET", "HEAD"} and route in PUBLIC_READ_ROUTES
    public_compute = request.method == "POST" and route in PUBLIC_COMPUTE_ROUTES
    public_shadow_patch = request.method == "PATCH" and route in PUBLIC_SHADOW_PATCH_ROUTES
    webhook_hmac = request.method == "POST" and route in WEBHOOK_HMAC_ROUTES
    if not private_scope and (public_read or public_compute or public_shadow_patch or webhook_hmac):
        if public_compute:
            enforce_public_compute_rate_limit(request, route, runtime_mode)
        return
    raise HTTPException(
        status_code=403,
        detail={"code": "ADMIN_ROLE_REQUIRED", "message": "该操作需要管理员登录。"},
    )


def check_admin_credentials(
    service_secret: Optional[str],
    user_role: Optional[str],
) -> Dict[str, str]:
    """Validate internal BFF service secret and admin role.

    - In ``local_research`` mode, NEVER elevates to ``admin``; raises 403 LOCAL_ADMIN_FORBIDDEN.
    - When ``settings.INTERNAL_SERVICE_SECRET`` is configured, requires both
      constant-time match on ``X-QuantPilot-Service-Secret`` and
      ``X-QuantPilot-User-Role == "admin"``.
    - When ``INTERNAL_SERVICE_SECRET`` is unset and
      ``settings.ENVIRONMENT == "development"``, allows local zero-config testing.
    - Otherwise fails closed with HTTP 401.
    """
    if get_effective_runtime_mode() == "local_research":
        raise QuantPilotHttpError(
            status_code=403,
            code="LOCAL_ADMIN_FORBIDDEN",
            detail="LOCAL_ADMIN_FORBIDDEN",
        )

    expected_secret = (settings.INTERNAL_SERVICE_SECRET or "").strip()
    env_name = (settings.ENVIRONMENT or "development").strip().lower()

    if not expected_secret:
        if env_name == "development":
            return {"role": "admin", "mode": "dev_unconfigured"}
        raise HTTPException(
            status_code=401,
            detail={
                "code": "SERVICE_SECRET_NOT_CONFIGURED",
                "message": "服务端未配置内部认证密钥，已拒绝管理请求。",
            },
        )

    provided_secret = (service_secret or "").strip()
    if not provided_secret:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "MISSING_SERVICE_SECRET",
                "message": "缺少内部服务认证头 X-QuantPilot-Service-Secret。",
            },
        )

    if not hmac.compare_digest(
        provided_secret.encode("utf-8"),
        expected_secret.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "INVALID_SERVICE_SECRET",
                "message": "内部服务认证密钥无效。",
            },
        )

    role_norm = (user_role or "").strip().lower()
    if role_norm != "admin":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ADMIN_ROLE_REQUIRED",
                "message": "该操作仅限管理员执行（需要 X-QuantPilot-User-Role: admin）。",
            },
        )

    return {"role": "admin", "mode": "service_secret"}


def require_admin_service(
    x_quantpilot_service_secret: Optional[str] = Header(
        default=None, alias="X-QuantPilot-Service-Secret"
    ),
    x_quantpilot_user_role: Optional[str] = Header(
        default=None, alias="X-QuantPilot-User-Role"
    ),
) -> Dict[str, str]:
    """FastAPI dependency protecting write and private-scope endpoints."""
    return check_admin_credentials(
        x_quantpilot_service_secret,
        x_quantpilot_user_role,
    )
