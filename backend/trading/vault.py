"""Encrypted Credential Vault for multi-broker / exchange API secrets (INV-07).

Uses `cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256 authenticated encryption).
Master key resolution order:
  1. `QUANTPILOT_MASTER_KEY` environment variable (recommended for production/Docker).
     May be a valid 32-byte urlsafe-base64 Fernet key or an arbitrary passphrase
     (derived deterministically via SHA-256 -> urlsafe_b64encode).
  2. Machine-local key file at `QUANTPILOT_VAULT_KEY_PATH` or `backend/data/vault.key`
     (auto-generated on first use with `0600` POSIX permissions; `*.key` is `.gitignore`d).

Raw secret values are NEVER returned in API responses or unredacted error messages.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from cryptography.fernet import Fernet, InvalidToken

_DEFAULT_KEY_PATH = Path(__file__).resolve().parent.parent / "data" / "vault.key"
_key_lock = threading.Lock()

SECRET_CREDENTIAL_FIELDS = frozenset(
    {
        "api_key",
        "api_secret",
        "passphrase",
        "access_token",
        "app_secret",
        "app_key",
        "secret",
        "password",
        "token",
    }
)


def _coerce_fernet_key(raw: str) -> bytes:
    cleaned = raw.strip()
    raw_bytes = cleaned.encode("utf-8")
    try:
        Fernet(raw_bytes)
        return raw_bytes
    except Exception:
        digest = hashlib.sha256(raw_bytes).digest()
        return base64.urlsafe_b64encode(digest)


def _resolve_master_key(key_path: Optional[Path] = None) -> bytes:
    env_key = os.environ.get("QUANTPILOT_MASTER_KEY", "").strip()
    if env_key:
        return _coerce_fernet_key(env_key)

    env_path = os.environ.get("QUANTPILOT_VAULT_KEY_PATH", "").strip()
    if key_path is not None:
        target = Path(key_path)
    elif env_path:
        target = Path(env_path)
    else:
        from config import get_vault_key_path, resolve_user_data_dir

        if resolve_user_data_dir() is not None:
            target = get_vault_key_path(ensure_dirs=True)
        else:
            target = _DEFAULT_KEY_PATH


    with _key_lock:
        if target.exists():
            stored = target.read_text(encoding="utf-8").strip()
            if stored:
                return _coerce_fernet_key(stored)

        target.parent.mkdir(parents=True, exist_ok=True)
        generated = Fernet.generate_key()
        # Write atomically with restrictive permissions when on POSIX
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, generated + b"\n")
        finally:
            os.close(fd)
        try:
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        return generated


class CredentialVault:
    """Stateless-friendly Fernet vault wrapper for broker/exchange credentials."""

    def __init__(self, master_key: Optional[str] = None, key_path: Optional[Path] = None):
        self._explicit_key = _coerce_fernet_key(master_key) if master_key else None
        self._key_path = key_path

    def _fernet(self) -> Fernet:
        key = self._explicit_key or _resolve_master_key(self._key_path)
        return Fernet(key)

    def encrypt_dict(self, data: Dict[str, Any]) -> str:
        """Encrypt a credentials mapping into a prefixed Fernet token string."""
        clean = {str(k): "" if v is None else str(v).strip() for k, v in (data or {}).items()}
        raw = json.dumps(clean, ensure_ascii=False, sort_keys=True).encode("utf-8")
        token = self._fernet().encrypt(raw).decode("ascii")
        return f"fernet:v1:{token}"

    def decrypt_dict(self, ciphertext: Optional[str]) -> Dict[str, str]:
        """Decrypt a stored Fernet token string back into a dict of strings."""
        if not ciphertext:
            return {}
        raw_str = str(ciphertext).strip()
        if not raw_str:
            return {}
        if raw_str.startswith("fernet:v1:"):
            token = raw_str[len("fernet:v1:") :].encode("ascii")
        else:
            token = raw_str.encode("ascii")
        try:
            plaintext = self._fernet().decrypt(token).decode("utf-8")
            parsed = json.loads(plaintext)
            if not isinstance(parsed, dict):
                return {}
            return {str(k): str(v) for k, v in parsed.items() if v is not None}
        except (InvalidToken, ValueError, TypeError) as exc:
            raise ValueError("凭证解密失败：主密钥不匹配或密文已损坏。") from exc


def mask_credential_value(value: Optional[str]) -> str:
    """Mask an API key/secret/token so raw material is never returned to clients."""
    if not value:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "***"
    return f"{s[:3]}***{s[-4:]}"


def mask_credentials_map(creds: Dict[str, Any]) -> Dict[str, str]:
    """Return masked preview for every non-empty credential field."""
    out: Dict[str, str] = {}
    for k, v in (creds or {}).items():
        if v is None:
            continue
        s = str(v).strip()
        if not s:
            continue
        if k.lower() in SECRET_CREDENTIAL_FIELDS or "key" in k.lower() or "secret" in k.lower() or "token" in k.lower():
            out[k] = mask_credential_value(s)
        else:
            out[k] = s
    return out


def sanitize_broker_error(message: str, secrets: Iterable[Optional[str]] = ()) -> str:
    """Scrub any secret value or auth header from error text before logging or returning."""
    text = str(message or "")
    for sec in secrets:
        if not sec:
            continue
        s = str(sec).strip()
        if len(s) >= 4 and s in text:
            text = text.replace(s, "[REDACTED]")
    return text[:300]


vault = CredentialVault()
