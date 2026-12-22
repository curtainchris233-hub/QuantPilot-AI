"""Encrypted Credential Vault for multi-broker / exchange API secrets (INV-07).

Uses `cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256 authenticated encryption).
Master key resolution order:
  1. `QUANTPILOT_MASTER_KEY` environment variable (recommended for production/Docker).
     May be a valid 32-byte urlsafe-base64 Fernet key or an arbitrary passphrase
     (derived deterministically via SHA-256 -> urlsafe_b64encode).
  2. Machine-local key file at `QUANTPILOT_VAULT_KEY_PATH` or `backend/data/vault.key`
     (created with owner-only read/write access on POSIX and Windows; `*.key` is `.gitignore`d).

Raw secret values are NEVER returned in API responses or unredacted error messages.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterable, Optional

if TYPE_CHECKING:
    from cryptography.fernet import Fernet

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
    from cryptography.fernet import Fernet

    cleaned = raw.strip()
    raw_bytes = cleaned.encode("utf-8")
    try:
        Fernet(raw_bytes)
        return raw_bytes
    except Exception:
        digest = hashlib.sha256(raw_bytes).digest()
        return base64.urlsafe_b64encode(digest)


def _derive_hkdf_32bytes(seed: str, info: bytes = b"quantpilot-vault-aes256gcm-v1") -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"quantpilot-vault-salt-v2",
        info=info,
    )
    return hkdf.derive(seed.encode("utf-8"))


def _create_private_key_file_windows(target: Path) -> int:
    """Create a new file with an owner-only DACL before writing any key bytes."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("descriptor", wintypes.LPVOID),
            ("inherit", wintypes.BOOL),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = ctypes.WinDLL("advapi32", use_last_error=True).ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID), wintypes.LPDWORD)
    create = kernel.CreateFileW
    create.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(SecurityAttributes),
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    create.restype = wintypes.HANDLE
    descriptor = wintypes.LPVOID()
    # Protected DACL, file read/write only for OWNER RIGHTS, no inherited grants.
    if not convert("D:P(A;;FRFW;;;OW)", 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        handle = create(str(target), 0x40000000, 0, ctypes.byref(attrs), 1, 0x80, None)  # CREATE_NEW
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        except OSError:
            kernel.CloseHandle(wintypes.HANDLE(handle))
            raise
    finally:
        kernel.LocalFree(descriptor)


def _resolve_master_key(key_path: Optional[Path] = None) -> bytes:
    env_key = os.environ.get("QUANTPILOT_MASTER_KEY", "").strip()
    if env_key:
        return _coerce_fernet_key(env_key)

    if key_path is None:
        from config import settings

        svc_secret = (os.environ.get("INTERNAL_SERVICE_SECRET") or settings.INTERNAL_SERVICE_SECRET or "").strip()
        runtime_mode = (os.environ.get("RUNTIME_MODE") or settings.RUNTIME_MODE or "").strip().lower()
        if svc_secret and (runtime_mode == "cloud" or os.environ.get("ENVIRONMENT", "").lower() == "production"):
            return base64.urlsafe_b64encode(_derive_hkdf_32bytes(svc_secret, b"quantpilot-fernet-v2"))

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
        from cryptography.fernet import Fernet

        generated = Fernet.generate_key()
        if os.name == "nt":
            fd = _create_private_key_file_windows(target)
        else:
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, generated + b"\n")
        finally:
            os.close(fd)
        if os.name != "nt":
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
        from cryptography.fernet import Fernet

        key = self._explicit_key or _resolve_master_key(self._key_path)
        return Fernet(key)

    def _aesgcm_key(self) -> bytes:
        raw_fernet_b64 = self._explicit_key or _resolve_master_key(self._key_path)
        return hashlib.sha256(b"aesgcm:v1:" + raw_fernet_b64).digest()

    def encrypt_aesgcm_dict(self, data: Dict[str, Any]) -> str:
        """Encrypt a credentials mapping using authenticated AES-256-GCM."""
        clean = {str(k): "" if v is None else str(v).strip() for k, v in (data or {}).items()}
        raw = json.dumps(clean, ensure_ascii=False, sort_keys=True).encode("utf-8")
        nonce = secrets.token_bytes(12)
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        ct = AESGCM(self._aesgcm_key()).encrypt(nonce, raw, b"quantpilot-service-connection-v1")
        nonce_b64 = base64.urlsafe_b64encode(nonce).decode("ascii")
        ct_b64 = base64.urlsafe_b64encode(ct).decode("ascii")
        return f"aesgcm:v1:{nonce_b64}:{ct_b64}"

    def encrypt_dict(self, data: Dict[str, Any]) -> str:
        """Encrypt a credentials mapping into a prefixed Fernet token string."""
        clean = {str(k): "" if v is None else str(v).strip() for k, v in (data or {}).items()}
        raw = json.dumps(clean, ensure_ascii=False, sort_keys=True).encode("utf-8")
        token = self._fernet().encrypt(raw).decode("ascii")
        return f"fernet:v1:{token}"

    def decrypt_dict(self, ciphertext: Optional[str]) -> Dict[str, str]:
        """Decrypt an AES-256-GCM (`aesgcm:v1:`) or legacy Fernet (`fernet:v1:`) token string."""
        if not ciphertext:
            return {}
        raw_str = str(ciphertext).strip()
        if not raw_str:
            return {}
        if raw_str.startswith("aesgcm:v1:"):
            parts = raw_str.split(":", 3)
            if len(parts) != 4:
                raise ValueError("Stored AES-GCM credential payload is malformed")
            try:
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                nonce = base64.urlsafe_b64decode(parts[2].encode("ascii"))
                ct = base64.urlsafe_b64decode(parts[3].encode("ascii"))
                plain = AESGCM(self._aesgcm_key()).decrypt(nonce, ct, b"quantpilot-service-connection-v1")
                parsed = json.loads(plain.decode("utf-8"))
                return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
            except Exception as exc:
                raise ValueError("Unable to decrypt stored AES-GCM credentials with current master key") from exc
        if raw_str.startswith("fernet:v1:"):
            token = raw_str[len("fernet:v1:") :].encode("ascii")
        else:
            token = raw_str.encode("ascii")
        from cryptography.fernet import InvalidToken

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
