"""Real email delivery providers for the daily research report (Resend HTTP API + SMTP).

Design rules:
- A send is only reported ``ok=True`` after the provider accepted the message
  (Resend returned an id / SMTP server accepted ``sendmail``).
- Missing credentials yield ``status="NOT_CONFIGURED"`` — never a fake success.
- Errors are sanitized (no URLs, tokens or passwords) before being returned/persisted.
- 4xx responses are not retryable (bad sender/recipient/key); 5xx / network errors are.
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from typing import Any, Dict, List, Optional

import httpx

from config import settings

logger = logging.getLogger(__name__)

RESEND_ENDPOINT = "https://api.resend.com/emails"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_SECRET_RE = re.compile(r"(re_[A-Za-z0-9_]{6,}|Bearer\s+\S+|password=\S+|token=\S+|key=\S+)", re.IGNORECASE)


def sanitize_provider_error(raw: Any, limit: int = 480) -> str:
    text = str(raw or "")
    text = _URL_RE.sub("[URL]", text)
    text = _SECRET_RE.sub("[REDACTED]", text)
    dyn_key = ""
    try:
        from engine.email_vault import resolve_effective_resend_credentials

        dyn_key = str(resolve_effective_resend_credentials().get("api_key") or "")
    except Exception:
        dyn_key = ""
    for secret in (settings.RESEND_API_KEY, settings.SMTP_PASSWORD, dyn_key):
        s = (secret or "").strip()
        if s and len(s) >= 6:
            text = text.replace(s, "[REDACTED]")
    return text.strip()[:limit]


def mask_email(addr: str) -> str:
    _name, email = parseaddr(addr or "")
    email = email or (addr or "")
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked = local[:1] + "***"
    else:
        masked = local[:2] + "***" + local[-1:]
    return f"{masked}@{domain}"


def parse_recipients(raw: Any) -> List[str]:
    if raw is None:
        return []
    items = raw if isinstance(raw, (list, tuple)) else str(raw).replace(";", ",").split(",")
    out: List[str] = []
    for it in items:
        addr = str(it or "").strip()
        if addr and _EMAIL_RE.match(parseaddr(addr)[1] or addr) and addr not in out:
            out.append(addr)
    return out


@dataclass
class OutgoingEmail:
    subject: str
    html: str
    text: str
    to: List[str]
    idempotency_key: Optional[str] = None
    tags: Dict[str, str] = field(default_factory=dict)


DELIVERY_STAGE_LABELS_ZH: Dict[str, str] = {
    "GENERATED_ONLY": "仅站内生成（未外发）",
    "PENDING": "投递处理中",
    "PROVIDER_ACCEPTED": "服务商已受理",
    "DELIVERED": "收件箱已送达",
    "BOUNCED": "退信 / 收件人被拒",
    "TIMEOUT": "连接超时",
    "FAILED": "发送失败",
    "NOT_CONFIGURED": "未配置通道",
}


def classify_delivery_stage(
    status: Optional[str],
    error_detail: Optional[str] = None,
    *,
    is_stale_pending: bool = False,
    provider_message_id: Optional[str] = None,
) -> Dict[str, str]:
    """Map coarse persisted delivery status into explicit stage + Chinese label (P0-11)."""
    st = str(status or "").strip().upper()
    err = str(error_detail or "")
    err_l = err.lower()
    mid = str(provider_message_id or "")

    if st in ("", "NOT_SENT", "GENERATED", "GENERATED_ONLY"):
        stage = "GENERATED_ONLY"
    elif st == "NOT_CONFIGURED":
        stage = "NOT_CONFIGURED"
    elif st == "PENDING":
        stage = "TIMEOUT" if is_stale_pending else "PENDING"
    elif st == "SENT":
        stage = "DELIVERED" if mid.startswith("delivered:") else "PROVIDER_ACCEPTED"
    elif st in ("BOUNCED", "TIMEOUT"):
        stage = st
    else:
        if any(
            tok in err_l
            for tok in (
                "timeout",
                "timed out",
                "readtimeout",
                "connecttimeout",
                "writetimeout",
                "超时",
            )
        ):
            stage = "TIMEOUT"
        elif any(
            tok in err_l
            for tok in (
                "bounce",
                "refused",
                "拒绝收件人",
                "收件人被拒",
                "suppressed",
                "invalid recipient",
                "not allowed to send",
                "仅能发送到",
                "smtp 550",
                "smtp 551",
                "smtp 553",
                "smtp 554",
            )
        ):
            stage = "BOUNCED"
        else:
            stage = "FAILED"
    return {
        "delivery_stage": stage,
        "delivery_stage_label_zh": DELIVERY_STAGE_LABELS_ZH.get(stage, "未知状态"),
    }


@dataclass
class EmailSendResult:
    ok: bool
    status: str  # SENT | FAILED | NOT_CONFIGURED (kept stable for DB/tests)
    provider: Optional[str]
    message_id: Optional[str] = None
    error: Optional[str] = None
    retryable: bool = False
    status_code: Optional[int] = None
    latency_ms: Optional[float] = None
    delivery_stage: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.delivery_stage:
            meta = classify_delivery_stage(
                self.status,
                self.error,
                provider_message_id=self.message_id,
            )
            self.delivery_stage = meta["delivery_stage"]

    def to_dict(self) -> Dict[str, Any]:
        stage = self.delivery_stage or classify_delivery_stage(self.status, self.error)["delivery_stage"]
        return {
            "ok": self.ok,
            "status": self.status,
            "delivery_stage": stage,
            "delivery_stage_label_zh": DELIVERY_STAGE_LABELS_ZH.get(stage, "未知状态"),
            "provider": self.provider,
            "message_id": self.message_id,
            "error": self.error,
            "retryable": self.retryable,
            "status_code": self.status_code,
            "latency_ms": self.latency_ms,
        }


DEFAULT_RESEND_FROM = "QuantPilot AI <onboarding@resend.dev>"


def _effective_resend_vault() -> Dict[str, Any]:
    try:
        from engine.email_vault import resolve_effective_resend_credentials

        return resolve_effective_resend_credentials()
    except Exception:
        return {
            "api_key": (settings.RESEND_API_KEY or "").strip(),
            "recipients": [],
            "sender_from": (settings.ALERT_EMAIL_FROM or "").strip(),
            "key_source": "ENV" if (settings.RESEND_API_KEY or "").strip() else "NONE",
            "env_key_locked": bool((settings.RESEND_API_KEY or "").strip()),
            "env_recipient_locked": False,
            "db_has_key": False,
            "db_recipients": [],
        }


def _resolve_resend_api_key() -> str:
    env_k = (settings.RESEND_API_KEY or "").strip()
    if env_k:
        return env_k
    return str(_effective_resend_vault().get("api_key") or "").strip()


def resolve_resend_from() -> str:
    """Resolve Resend sender address, falling back to DB vault then Resend's onboarding sender."""
    configured = (settings.ALERT_EMAIL_FROM or "").strip()
    if configured:
        return configured
    vault_from = str(_effective_resend_vault().get("sender_from") or "").strip()
    return vault_from or DEFAULT_RESEND_FROM


def _resend_configured() -> bool:
    """Resend is active as soon as RESEND_API_KEY (env or encrypted vault) is provided."""
    return bool(_resolve_resend_api_key())


def _smtp_configured() -> bool:
    return bool(
        (settings.SMTP_HOST or "").strip()
        and (settings.SMTP_USER or "").strip()
        and (settings.SMTP_PASSWORD or "").strip()
    )


def resolve_email_provider() -> Optional[str]:
    """Return the active provider name or ``None`` when nothing usable is configured.

    Resend API-Key always takes #1 priority in ``auto`` mode whenever ``RESEND_API_KEY`` is set.
    """
    choice = (settings.EMAIL_PROVIDER or "auto").strip().lower()
    if choice in ("none", "off", "disabled"):
        return None
    if choice == "resend":
        return "resend" if _resend_configured() else None
    if choice == "smtp":
        return "smtp" if _smtp_configured() else None
    if _resend_configured():
        return "resend"
    if _smtp_configured():
        return "smtp"
    return None


def default_recipients() -> List[str]:
    return (
        parse_recipients(settings.DAILY_REPORT_RECIPIENTS)
        or parse_recipients(settings.ALERT_EMAIL_TO)
        or list(_effective_resend_vault().get("recipients") or [])
    )


def resolve_alert_recipients(override: Any = None) -> List[str]:
    """Resolve outbound alert recipients from override -> env vars -> encrypted vault -> saved UI report config."""
    direct = parse_recipients(override)
    if direct:
        return direct
    env_recips = parse_recipients(settings.ALERT_EMAIL_TO) or parse_recipients(settings.DAILY_REPORT_RECIPIENTS)
    if env_recips:
        return env_recips
    vault_recips = list(_effective_resend_vault().get("recipients") or [])
    if vault_recips:
        return vault_recips
    try:
        import json as _json
        import database as _database
        from models.setting import AppSetting as _AppSetting

        db = _database.SessionLocal()
        try:
            row = db.query(_AppSetting).filter_by(key="daily_report_config").first()
            if row and row.value_json:
                saved = _json.loads(row.value_json)
                if isinstance(saved, dict):
                    parsed = parse_recipients(saved.get("recipients"))
                    if parsed:
                        return parsed
        finally:
            db.close()
    except Exception:
        pass
    return []


def email_config_public() -> Dict[str, Any]:
    """Non-secret status for the settings UI (never returns keys or passwords)."""
    vault_info = _effective_resend_vault()
    resend_ok = bool((settings.RESEND_API_KEY or "").strip() or str(vault_info.get("api_key") or "").strip())
    smtp_ok = _smtp_configured()
    choice = (settings.EMAIL_PROVIDER or "auto").strip().lower()
    if choice in ("none", "off", "disabled"):
        provider: Optional[str] = None
    elif choice == "resend":
        provider = "resend" if resend_ok else None
    elif choice == "smtp":
        provider = "smtp" if smtp_ok else None
    elif resend_ok:
        provider = "resend"
    elif smtp_ok:
        provider = "smtp"
    else:
        provider = None

    sender = ""
    using_default_from = False
    if provider == "resend":
        sender = (settings.ALERT_EMAIL_FROM or "").strip() or str(vault_info.get("sender_from") or "").strip() or DEFAULT_RESEND_FROM
        using_default_from = sender == DEFAULT_RESEND_FROM
    elif provider == "smtp":
        sender = (settings.SMTP_FROM or settings.SMTP_USER).strip()
    sandbox = provider == "resend" and "resend.dev" in sender.lower()
    recips = resolve_alert_recipients()
    key_source = str(vault_info.get("key_source") or "NONE")
    if provider == "resend":
        priority_label = (
            "Resend API 优先已就绪（环境变量锁定）"
            if key_source == "ENV"
            else "Resend API 优先已就绪（网页端 Fernet 加密保存）"
        )
    elif provider == "smtp":
        priority_label = "SMTP 备用通道已就绪（建议配置 RESEND_API_KEY 获得更高送达率）"
    else:
        priority_label = "未配置邮件密钥（可直接粘贴 Resend API-Key 与收件邮箱一键启用）"
    requires_verify = bool(
        not vault_info.get("env_key_locked")
        and (vault_info.get("db_has_key") or len(vault_info.get("db_recipients") or []) > 0)
    )
    return {
        "provider": provider,
        "configured": provider is not None,
        "resend_priority": provider == "resend",
        "key_source": key_source,
        "env_key_locked": bool(vault_info.get("env_key_locked")),
        "requires_email_verification_to_modify": requires_verify,
        "priority_label_zh": priority_label,
        "requested_provider": choice,
        "resend_configured": resend_ok,
        "smtp_configured": smtp_ok,
        "sender_masked": mask_email(sender) if sender else None,
        "using_default_resend_from": using_default_from,
        "sandbox_sender": sandbox,
        "sandbox_note_zh": (
            "当前使用 Resend 默认发件人 onboarding@resend.dev，已可直接发信到你的 Resend 注册邮箱；"
            "如需发给其他收件人，在 Resend 绑定域名后补充发件人地址即可。"
            if sandbox
            else None
        ),
        "default_recipients_masked": [mask_email(a) for a in recips],
    }


class ResendProvider:
    name = "resend"

    def __init__(self, timeout: float = 15.0):
        self.timeout = timeout

    def send(self, msg: OutgoingEmail) -> EmailSendResult:
        # Q01: reserve quota BEFORE the billable call. If accounting cannot prove the
        # request is affordable, the email is not sent at all.
        quota = None
        reservation = None

        def _refund_quota() -> None:
            """Refund only when the provider provably did not accept the message."""
            try:
                if quota is not None and reservation is not None:
                    quota.release_provider_usage(reservation)
            except Exception:
                pass

        try:
            from services import service_connections as _quota_module

            quota = _quota_module
            reservation = quota.reserve_provider_usage("resend", 1, priority="normal")
        except Exception as exc:
            if quota is not None and isinstance(exc, quota.QuotaExhausted):
                return EmailSendResult(
                    ok=False,
                    status="FAILED",
                    provider=self.name,
                    error=f"Resend 今日免费额度已达保护上限（{exc.level}），已自动熔断以防超额扣费。",
                    retryable=False,
                    delivery_stage="QUOTA_GUARD",
                )
            reason = getattr(exc, "reason_zh", None) or f"{type(exc).__name__}: {exc}"
            return EmailSendResult(
                ok=False,
                status="FAILED",
                provider=self.name,
                error=f"发信前无法确认 Resend 免费额度（{reason}），已阻止本次发信以防超额。",
                retryable=True,
                delivery_stage="QUOTA_UNAVAILABLE",
            )

        api_key = _resolve_resend_api_key()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if msg.idempotency_key:
            headers["Idempotency-Key"] = msg.idempotency_key[:256]
        payload: Dict[str, Any] = {
            "from": resolve_resend_from(),
            "to": msg.to,
            "subject": msg.subject,
            "html": msg.html,
            "text": msg.text,
        }
        if msg.tags:
            payload["tags"] = [
                {"name": re.sub(r"[^A-Za-z0-9_-]", "_", k)[:40], "value": re.sub(r"[^A-Za-z0-9_-]", "_", v)[:40]}
                for k, v in msg.tags.items()
            ]
        t0 = time.perf_counter()
        try:
            resp = httpx.post(RESEND_ENDPOINT, headers=headers, json=payload, timeout=self.timeout)
        except httpx.TimeoutException as exc:
            return EmailSendResult(
                ok=False,
                status="FAILED",
                provider=self.name,
                error=sanitize_provider_error(f"连接超时 {type(exc).__name__}: {exc}"),
                retryable=True,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="TIMEOUT",
            )
        except httpx.HTTPError as exc:
            return EmailSendResult(
                ok=False,
                status="FAILED",
                provider=self.name,
                error=sanitize_provider_error(f"网络错误 {type(exc).__name__}: {exc}"),
                retryable=True,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="FAILED",
            )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        body: Any
        try:
            body = resp.json()
        except Exception:
            body = {"raw": resp.text[:300]}
        if resp.status_code < 300 and isinstance(body, dict) and body.get("id"):
            try:
                if quota is not None and reservation is not None:
                    quota.settle_provider_usage(reservation)
            except Exception:
                pass
            return EmailSendResult(
                ok=True,
                status="SENT",
                provider=self.name,
                message_id=str(body["id"])[:128],
                status_code=resp.status_code,
                latency_ms=latency,
                delivery_stage="PROVIDER_ACCEPTED",
            )
        detail = body.get("message") if isinstance(body, dict) else None
        name = body.get("name") if isinstance(body, dict) else None
        err = f"Resend HTTP {resp.status_code}"
        if name:
            err += f" [{name}]"
        if detail:
            err += f": {detail}"
        elif resp.status_code < 300:
            err += ": 响应缺少消息 id，按失败处理"
        clean_err = sanitize_provider_error(err)
        bounced = resp.status_code == 422 or any(
            k in clean_err.lower()
            for k in ("bounce", "suppressed", "invalid `to`", "only send testing emails", "recipient")
        )
        # Provider answered with a non-2xx status: the message was definitely not accepted.
        _refund_quota()
        return EmailSendResult(
            ok=False,
            status="FAILED",
            provider=self.name,
            error=clean_err,
            retryable=resp.status_code >= 500 or resp.status_code == 429,
            status_code=resp.status_code,
            latency_ms=latency,
            delivery_stage="BOUNCED" if bounced else "FAILED",
        )


class SmtpProvider:
    name = "smtp"

    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout

    def _use_ssl(self) -> bool:
        flag = (settings.SMTP_USE_SSL or "auto").strip().lower()
        if flag in ("true", "1", "yes", "ssl"):
            return True
        if flag in ("false", "0", "no", "starttls"):
            return False
        return int(settings.SMTP_PORT or 465) == 465

    def build_message(self, msg: OutgoingEmail) -> EmailMessage:
        sender_raw = (settings.SMTP_FROM or settings.SMTP_USER).strip()
        name, addr = parseaddr(sender_raw)
        em = EmailMessage()
        em["Subject"] = msg.subject
        em["From"] = formataddr((name or "QuantPilot AI", addr or settings.SMTP_USER.strip()))
        em["To"] = ", ".join(msg.to)
        domain = (addr or settings.SMTP_USER).split("@")[-1] or "quantpilot.local"
        em["Message-ID"] = make_msgid(domain=domain)
        em.set_content(msg.text or "")
        em.add_alternative(msg.html or "", subtype="html")
        return em

    def send(self, msg: OutgoingEmail) -> EmailSendResult:
        em = self.build_message(msg)
        message_id = str(em["Message-ID"]).strip("<>")[:128]
        host = settings.SMTP_HOST.strip()
        port = int(settings.SMTP_PORT or 465)
        t0 = time.perf_counter()
        try:
            if self._use_ssl():
                server: smtplib.SMTP = smtplib.SMTP_SSL(
                    host, port, timeout=self.timeout, context=ssl.create_default_context()
                )
            else:
                server = smtplib.SMTP(host, port, timeout=self.timeout)
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            try:
                server.login(settings.SMTP_USER.strip(), settings.SMTP_PASSWORD.strip())
                refused = server.send_message(em)
            finally:
                try:
                    server.quit()
                except Exception:
                    pass
        except smtplib.SMTPAuthenticationError as exc:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 认证失败 ({exc.smtp_code})，请检查账号与授权码"),
                retryable=False, status_code=int(exc.smtp_code or 0) or None,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="FAILED",
            )
        except smtplib.SMTPRecipientsRefused as exc:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 拒绝收件人: {', '.join(mask_email(a) for a in exc.recipients)}"),
                retryable=False, latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="BOUNCED",
            )
        except TimeoutError as exc:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 连接超时 {type(exc).__name__}: {exc}"),
                retryable=True, latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="TIMEOUT",
            )
        except (smtplib.SMTPException, OSError) as exc:
            code = getattr(exc, "smtp_code", None)
            retryable = not (isinstance(code, int) and 500 <= code < 600)
            bounced = isinstance(code, int) and code in (550, 551, 552, 553, 554)
            is_to = "timed out" in str(exc).lower() or "timeout" in type(exc).__name__.lower()
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 错误 {type(exc).__name__}: {exc}"),
                retryable=True if is_to else retryable, status_code=code if isinstance(code, int) else None,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                delivery_stage="TIMEOUT" if is_to else ("BOUNCED" if bounced else "FAILED"),
            )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        if refused:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"部分收件人被拒: {', '.join(mask_email(a) for a in refused)}"),
                retryable=False, latency_ms=latency,
                delivery_stage="BOUNCED",
            )
        return EmailSendResult(
            ok=True,
            status="SENT",
            provider=self.name,
            message_id=message_id,
            latency_ms=latency,
            delivery_stage="PROVIDER_ACCEPTED",
        )


def get_provider(name: Optional[str] = None):
    prov = name or resolve_email_provider()
    if prov == "resend":
        return ResendProvider()
    if prov == "smtp":
        return SmtpProvider()
    return None


def send_email(msg: OutgoingEmail, provider: Optional[str] = None) -> EmailSendResult:
    """Send one email through the active provider. Never raises for provider errors."""
    if not msg.to:
        return EmailSendResult(ok=False, status="NOT_CONFIGURED", provider=None, error="未配置收件人邮箱")
    prov = get_provider(provider)
    if prov is None:
        return EmailSendResult(
            ok=False,
            status="NOT_CONFIGURED",
            provider=None,
            error="未配置邮件服务（优先配置 RESEND_API_KEY，发件人可留空自动用 onboarding@resend.dev；或配置 SMTP）",
        )
    try:
        return prov.send(msg)
    except Exception as exc:  # defensive: providers should not raise
        logger.warning("Email provider %s raised %s", prov.name, type(exc).__name__)
        return EmailSendResult(
            ok=False, status="FAILED", provider=prov.name,
            error=sanitize_provider_error(f"{type(exc).__name__}: {exc}"), retryable=True,
        )
