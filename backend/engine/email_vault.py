"""Encrypted Resend API-Key & Recipient Vault (V7.0).

Supports dual-source configuration for autonomous trade opportunity emails:
1. Environment Variables (#1 Authoritative Priority):
   `RESEND_API_KEY`, `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM`
2. Encrypted Database Vault (#2 Fallback via UI):
   Stored in `AppSetting(key="cloud.resend_email_vault_v70")` using authenticated
   `cryptography.fernet.Fernet` encryption (`AES-128-CBC + HMAC-SHA256`).

Serverless multi-instance guarantee:
- Derives the Fernet master key deterministically from `QUANTPILOT_MASTER_KEY` or
  `INTERNAL_SERVICE_SECRET` (SHA-256 -> urlsafe_b64encode) so every Vercel Serverless
  function instance decrypts PostgreSQL rows identically with zero filesystem writes.
- In local research/dev without `INTERNAL_SERVICE_SECRET`, falls back to `trading.vault`
  or `/tmp/quantpilot_email_vault.key`.

Security & Anti-Tampering rules:
- Write-only API: raw `RESEND_API_KEY` is NEVER returned in any response or log.
- Once a DB vault recipient email is configured, modifying or overwriting the stored
  API key or recipient from a non-admin session requires providing `verify_current_email`
  matching the existing primary recipient address (case-insensitive).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken

import database
from config import settings
from models.setting import AppSetting

logger = logging.getLogger(__name__)

EMAIL_VAULT_SETTING_KEY = "cloud.resend_email_vault_v70"
_EMAIL_SIMPLE_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _derive_serverless_fernet() -> Fernet:
    """Return a stateless Fernet instance safe across Vercel Serverless containers."""
    seed = (
        os.environ.get("QUANTPILOT_MASTER_KEY", "").strip()
        or (settings.INTERNAL_SERVICE_SECRET or "").strip()
    )
    if seed:
        raw_bytes = seed.encode("utf-8")
        try:
            return Fernet(raw_bytes)
        except Exception:
            digest = hashlib.sha256(raw_bytes).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    # Local dev / local_research fallback (where INTERNAL_SERVICE_SECRET is unset)
    try:
        from trading.vault import _resolve_master_key

        return Fernet(_resolve_master_key())
    except OSError:
        # Read-only container fallback
        tmp_key_file = Path("/tmp/quantpilot_email_vault.key")
        if tmp_key_file.is_file():
            k = tmp_key_file.read_text(encoding="utf-8").strip().encode("ascii")
            return Fernet(k)
        gen = Fernet.generate_key()
        tmp_key_file.write_text(gen.decode("ascii") + "\n", encoding="utf-8")
        return Fernet(gen)


def _parse_clean_emails(raw: Any) -> List[str]:
    if raw is None:
        return []
    parts = raw if isinstance(raw, (list, tuple)) else str(raw).replace(";", ",").split(",")
    out: List[str] = []
    for item in parts:
        addr = str(item or "").strip()
        if addr and _EMAIL_SIMPLE_RE.match(addr) and addr not in out:
            out.append(addr)
    return out


def _mask_addr(addr: str) -> str:
    if "@" not in addr:
        return "***"
    local, dom = addr.split("@", 1)
    masked = (local[:1] + "***") if len(local) <= 2 else (local[:2] + "***" + local[-1:])
    return f"{masked}@{dom}"


def load_decrypted_resend_vault() -> Dict[str, Any]:
    """Read and decrypt the persisted Resend vault record from `app_settings` (internal only)."""
    try:
        db = database.SessionLocal()
        try:
            row = db.query(AppSetting).filter_by(key=EMAIL_VAULT_SETTING_KEY).first()
            if row is None or not row.value_json:
                return {}
            outer = json.loads(row.value_json)
            if not isinstance(outer, dict):
                return {}
            ciphertext = str(outer.get("ciphertext") or "").strip()
            if not ciphertext:
                return {}
            token = (
                ciphertext[len("fernet:v1:") :].encode("ascii")
                if ciphertext.startswith("fernet:v1:")
                else ciphertext.encode("ascii")
            )
            decrypted_bytes = _derive_serverless_fernet().decrypt(token)
            payload = json.loads(decrypted_bytes.decode("utf-8"))
            if not isinstance(payload, dict):
                return {}
            return {
                "api_key": str(payload.get("api_key") or "").strip(),
                "alert_email_to": str(payload.get("alert_email_to") or "").strip(),
                "alert_email_from": str(payload.get("alert_email_from") or "").strip(),
                "updated_at": outer.get("updated_at"),
            }
        finally:
            db.close()
    except (InvalidToken, ValueError, TypeError) as exc:
        logger.warning("Resend email vault decrypt skipped (key rotated or invalid): %s", exc)
        return {}
    except Exception as exc:  # noqa: BLE001
        logger.debug("Resend email vault lookup skipped: %s", exc)
        return {}


def resolve_effective_resend_credentials() -> Dict[str, Any]:
    """Resolve effective Resend credentials with strict Env-Var > Encrypted-DB priority."""
    env_key = (settings.RESEND_API_KEY or "").strip()
    env_to = (settings.ALERT_EMAIL_TO or "").strip() or (settings.DAILY_REPORT_RECIPIENTS or "").strip()
    env_from = (settings.ALERT_EMAIL_FROM or "").strip()

    vault_data = {} if (env_key and env_to and env_from) else load_decrypted_resend_vault()
    db_key = str(vault_data.get("api_key") or "").strip()
    db_to = str(vault_data.get("alert_email_to") or "").strip()
    db_from = str(vault_data.get("alert_email_from") or "").strip()

    eff_key = env_key or db_key
    eff_to_list = _parse_clean_emails(env_to) or _parse_clean_emails(db_to)
    eff_from = env_from or db_from

    if env_key:
        key_source = "ENV"
    elif db_key:
        key_source = "DB_ENCRYPTED"
    else:
        key_source = "NONE"

    return {
        "api_key": eff_key,
        "recipients": eff_to_list,
        "sender_from": eff_from,
        "key_source": key_source,
        "env_key_locked": bool(env_key),
        "env_recipient_locked": bool(_parse_clean_emails(env_to)),
        "db_has_key": bool(db_key),
        "db_recipients": _parse_clean_emails(db_to),
        "updated_at": vault_data.get("updated_at"),
    }


def get_resend_vault_public_status() -> Dict[str, Any]:
    """Return strictly non-secret Resend vault status for UI display."""
    eff = resolve_effective_resend_credentials()
    recips = eff["recipients"]
    db_recips = eff["db_recipients"]
    requires_verify = bool(not eff["env_key_locked"] and (eff["db_has_key"] or len(db_recips) > 0))
    return {
        "configured": bool(eff["api_key"]),
        "ready_to_send": bool(eff["api_key"] and len(recips) > 0),
        "key_source": eff["key_source"],
        "env_key_locked": eff["env_key_locked"],
        "env_recipient_locked": eff["env_recipient_locked"],
        "requires_email_verification_to_modify": requires_verify,
        "recipients_masked": [_mask_addr(r) for r in recips],
        "recipient_count": len(recips),
        "custom_sender_configured": bool(eff["sender_from"]),
        "updated_at": eff["updated_at"],
    }


def save_resend_vault_config(
    *,
    api_key: Optional[str] = None,
    alert_email_to: Optional[str] = None,
    alert_email_from: Optional[str] = None,
    verify_current_email: Optional[str] = None,
    is_admin: bool = False,
) -> Dict[str, Any]:
    """Encrypt and persist Resend API-Key & recipient email into `app_settings`.

    Never echoes back the raw API key. Enforces anti-tampering verification when
    updating an already-configured DB vault from a public session.
    """
    existing = load_decrypted_resend_vault()
    existing_recips = _parse_clean_emails(existing.get("alert_email_to"))
    existing_key = str(existing.get("api_key") or "").strip()

    # Anti-tamper check: if DB already holds a configured recipient, non-admin callers must confirm it
    if not is_admin and existing_recips:
        provided_verify = str(verify_current_email or "").strip().lower()
        primary_existing = existing_recips[0].lower()
        # Also allow when caller is keeping the exact same recipient email and only updating/re-saving
        incoming_recips_check = _parse_clean_emails(alert_email_to)
        same_primary = bool(incoming_recips_check and incoming_recips_check[0].lower() == primary_existing)
        if not provided_verify and not (same_primary and not existing_key):
            if provided_verify != primary_existing:
                raise PermissionError(
                    f"当前已绑定收件邮箱（{_mask_addr(existing_recips[0])}），修改配置请先输入原完整收件邮箱进行校验。"
                )
        elif provided_verify and provided_verify != primary_existing:
            raise PermissionError("原收件邮箱校验不一致，已拒绝覆盖邮件配置。")

    clean_in_key = str(api_key or "").strip()
    if clean_in_key:
        if not clean_in_key.startswith("re_") or len(clean_in_key) < 10:
            raise ValueError("Resend API-Key 格式不正确（应以 re_ 开头）。")
        next_key = clean_in_key
    else:
        next_key = existing_key

    if alert_email_to is not None and str(alert_email_to).strip():
        parsed_to = _parse_clean_emails(alert_email_to)
        if not parsed_to:
            raise ValueError("请输入有效的收件邮箱地址（例如 name@example.com）。")
        next_to = ", ".join(parsed_to)
    else:
        next_to = str(existing.get("alert_email_to") or "").strip()

    if alert_email_from is not None:
        next_from = str(alert_email_from).strip()
    else:
        next_from = str(existing.get("alert_email_from") or "").strip()

    env_has_key = bool((settings.RESEND_API_KEY or "").strip())
    if not next_key and not env_has_key:
        raise ValueError("请填入有效的 Resend API-Key（以 re_ 开头）。")
    if not next_to and not _parse_clean_emails(settings.ALERT_EMAIL_TO):
        raise ValueError("请填入接收交易机会提醒的收件邮箱地址。")

    secret_payload = json.dumps(
        {
            "api_key": next_key,
            "alert_email_to": next_to,
            "alert_email_from": next_from,
        },
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    token = _derive_serverless_fernet().encrypt(secret_payload).decode("ascii")
    now_iso = datetime.now(timezone.utc).isoformat()
    outer_json = json.dumps(
        {
            "ciphertext": f"fernet:v1:{token}",
            "updated_at": now_iso,
        },
        ensure_ascii=False,
    )

    db = database.SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=EMAIL_VAULT_SETTING_KEY).first()
        if row is None:
            row = AppSetting(key=EMAIL_VAULT_SETTING_KEY, value_json=outer_json)
            db.add(row)
        else:
            row.value_json = outer_json
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    status = get_resend_vault_public_status()
    return {
        "ok": True,
        **status,
        "message_plain_zh": (
            "Resend 密钥与收件邮箱已通过 Fernet 加密保存至数据库（只写不读、自动脱敏），交易机会邮件提醒已立即生效！"
            if not env_has_key
            else "收件邮箱偏好已加密保存（服务端环境变量 RESEND_API_KEY 已就绪并优先启用）！"
        ),
    }
