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
    for secret in (settings.RESEND_API_KEY, settings.SMTP_PASSWORD):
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


@dataclass
class EmailSendResult:
    ok: bool
    status: str  # SENT | FAILED | NOT_CONFIGURED
    provider: Optional[str]
    message_id: Optional[str] = None
    error: Optional[str] = None
    retryable: bool = False
    status_code: Optional[int] = None
    latency_ms: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status,
            "provider": self.provider,
            "message_id": self.message_id,
            "error": self.error,
            "retryable": self.retryable,
            "status_code": self.status_code,
            "latency_ms": self.latency_ms,
        }


def _resend_configured() -> bool:
    return bool((settings.RESEND_API_KEY or "").strip() and (settings.ALERT_EMAIL_FROM or "").strip())


def _smtp_configured() -> bool:
    return bool(
        (settings.SMTP_HOST or "").strip()
        and (settings.SMTP_USER or "").strip()
        and (settings.SMTP_PASSWORD or "").strip()
    )


def resolve_email_provider() -> Optional[str]:
    """Return the active provider name or ``None`` when nothing usable is configured."""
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
    return parse_recipients(settings.DAILY_REPORT_RECIPIENTS) or parse_recipients(settings.ALERT_EMAIL_TO)


def email_config_public() -> Dict[str, Any]:
    """Non-secret status for the settings UI (never returns keys or passwords)."""
    provider = resolve_email_provider()
    sender = ""
    if provider == "resend":
        sender = settings.ALERT_EMAIL_FROM.strip()
    elif provider == "smtp":
        sender = (settings.SMTP_FROM or settings.SMTP_USER).strip()
    sandbox = provider == "resend" and "resend.dev" in sender.lower()
    return {
        "provider": provider,
        "configured": provider is not None,
        "requested_provider": (settings.EMAIL_PROVIDER or "auto").strip().lower(),
        "resend_configured": _resend_configured(),
        "smtp_configured": _smtp_configured(),
        "sender_masked": mask_email(sender) if sender else None,
        "sandbox_sender": sandbox,
        "sandbox_note_zh": (
            "当前使用 Resend 沙箱发件人 onboarding@resend.dev，仅能发送到 Resend 账户本人邮箱；"
            "如需发给其他收件人，请在 Resend 验证自有域名后修改 ALERT_EMAIL_FROM。"
            if sandbox
            else None
        ),
        "default_recipients_masked": [mask_email(a) for a in default_recipients()],
    }


class ResendProvider:
    name = "resend"

    def __init__(self, timeout: float = 15.0):
        self.timeout = timeout

    def send(self, msg: OutgoingEmail) -> EmailSendResult:
        headers = {
            "Authorization": f"Bearer {settings.RESEND_API_KEY.strip()}",
            "Content-Type": "application/json",
        }
        if msg.idempotency_key:
            headers["Idempotency-Key"] = msg.idempotency_key[:256]
        payload: Dict[str, Any] = {
            "from": settings.ALERT_EMAIL_FROM.strip(),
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
        except httpx.HTTPError as exc:
            return EmailSendResult(
                ok=False,
                status="FAILED",
                provider=self.name,
                error=sanitize_provider_error(f"网络错误 {type(exc).__name__}: {exc}"),
                retryable=True,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        body: Any
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001
            body = {"raw": resp.text[:300]}
        if resp.status_code < 300 and isinstance(body, dict) and body.get("id"):
            return EmailSendResult(
                ok=True,
                status="SENT",
                provider=self.name,
                message_id=str(body["id"])[:128],
                status_code=resp.status_code,
                latency_ms=latency,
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
        return EmailSendResult(
            ok=False,
            status="FAILED",
            provider=self.name,
            error=sanitize_provider_error(err),
            retryable=resp.status_code >= 500 or resp.status_code == 429,
            status_code=resp.status_code,
            latency_ms=latency,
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
                except Exception:  # noqa: BLE001
                    pass
        except smtplib.SMTPAuthenticationError as exc:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 认证失败 ({exc.smtp_code})，请检查账号与授权码"),
                retryable=False, status_code=int(exc.smtp_code or 0) or None,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        except smtplib.SMTPRecipientsRefused as exc:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 拒绝收件人: {', '.join(mask_email(a) for a in exc.recipients)}"),
                retryable=False, latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        except (smtplib.SMTPException, OSError) as exc:
            code = getattr(exc, "smtp_code", None)
            retryable = not (isinstance(code, int) and 500 <= code < 600)
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"SMTP 错误 {type(exc).__name__}: {exc}"),
                retryable=retryable, status_code=code if isinstance(code, int) else None,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        if refused:
            return EmailSendResult(
                ok=False, status="FAILED", provider=self.name,
                error=sanitize_provider_error(f"部分收件人被拒: {', '.join(mask_email(a) for a in refused)}"),
                retryable=False, latency_ms=latency,
            )
        return EmailSendResult(ok=True, status="SENT", provider=self.name, message_id=message_id, latency_ms=latency)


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
            error="未配置邮件服务（需 RESEND_API_KEY + ALERT_EMAIL_FROM，或 SMTP_HOST/SMTP_USER/SMTP_PASSWORD）",
        )
    try:
        return prov.send(msg)
    except Exception as exc:  # noqa: BLE001 - defensive: providers should not raise
        logger.warning("Email provider %s raised %s", prov.name, type(exc).__name__)
        return EmailSendResult(
            ok=False, status="FAILED", provider=prov.name,
            error=sanitize_provider_error(f"{type(exc).__name__}: {exc}"), retryable=True,
        )
