import hmac
from typing import Dict, Optional
from fastapi import Header, HTTPException
from config import settings


def check_admin_credentials(
    service_secret: Optional[str],
    user_role: Optional[str],
) -> Dict[str, str]:
    """Validate internal BFF service secret and admin role.

    - When ``settings.INTERNAL_SERVICE_SECRET`` is configured, requires both
      constant-time match on ``X-QuantPilot-Service-Secret`` and
      ``X-QuantPilot-User-Role == "admin"``.
    - When ``INTERNAL_SERVICE_SECRET`` is unset and
      ``settings.ENVIRONMENT == "development"``, allows local zero-config testing.
    - Otherwise fails closed with HTTP 401.
    """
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
