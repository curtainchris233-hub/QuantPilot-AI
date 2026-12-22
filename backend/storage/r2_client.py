import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import BASE_DIR, settings

logger = logging.getLogger(__name__)


def _default_writable_r2_root() -> Path:
    from config import get_local_parquet_dir, resolve_user_data_dir

    if resolve_user_data_dir() is not None:
        return get_local_parquet_dir(ensure_dirs=True)

    preferred = (BASE_DIR / "data" / "r2_local").resolve()
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        if os.access(preferred, os.W_OK):
            return preferred
    except OSError:
        pass
    fallback = (Path(tempfile.gettempdir()) / "quantpilot_r2_local").resolve()
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


class R2StorageClient:
    """S3-compatible Cloudflare R2 client with local filesystem fallback."""

    def __init__(
        self,
        endpoint: Optional[str] = None,
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        bucket: Optional[str] = None,
        local_root: Optional[Path] = None,
    ):
        self.endpoint = (settings.R2_ENDPOINT if endpoint is None else endpoint).strip()
        self.access_key_id = (
            settings.R2_ACCESS_KEY_ID if access_key_id is None else access_key_id
        ).strip()
        self.secret_access_key = (
            settings.R2_SECRET_ACCESS_KEY
            if secret_access_key is None
            else secret_access_key
        ).strip()
        self.bucket = (settings.R2_BUCKET if bucket is None else bucket).strip()
        self._explicit_local_root: Optional[Path] = (
            Path(local_root).resolve() if local_root else None
        )

    @property
    def local_root(self) -> Path:
        if self._explicit_local_root is not None:
            return self._explicit_local_root
        return _default_writable_r2_root()

    @local_root.setter
    def local_root(self, value: Optional[Path]) -> None:
        self._explicit_local_root = Path(value).resolve() if value is not None else None


    @property
    def is_configured(self) -> bool:
        if not (self.endpoint and self.access_key_id and self.secret_access_key and self.bucket):
            return False
        try:
            import boto3
        except ImportError:
            return False
        return bool(boto3)

    @property
    def backend_name(self) -> str:
        return "r2" if self.is_configured else "local"

    def _get_s3_client(self):
        import boto3

        return boto3.client(
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key_id,
            aws_secret_access_key=self.secret_access_key,
            region_name="auto",
        )

    def _safe_local_path(self, key: str) -> Path:
        clean = (key or "").lstrip("/\\")
        if not clean:
            raise ValueError("Object key must not be empty")
        target = (self.local_root / clean).resolve()
        if target != self.local_root and self.local_root not in target.parents:
            raise ValueError("Invalid object key: path traversal rejected")
        return target

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> Dict[str, Any]:
        clean_key = (key or "").lstrip("/")
        if not clean_key:
            raise ValueError("Object key must not be empty")

        if self.is_configured:
            client = self._get_s3_client()
            client.put_object(
                Bucket=self.bucket,
                Key=clean_key,
                Body=data,
                ContentType=content_type,
            )
            return {
                "storage": "r2",
                "bucket": self.bucket,
                "key": clean_key,
                "size": len(data),
            }

        target = self._safe_local_path(clean_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {
            "storage": "local",
            "path": str(target),
            "key": clean_key,
            "size": len(data),
        }

    def get_bytes(self, key: str) -> Optional[bytes]:
        clean_key = (key or "").lstrip("/")
        if not clean_key:
            return None

        if self.is_configured:
            client = self._get_s3_client()
            try:
                resp = client.get_object(Bucket=self.bucket, Key=clean_key)
                return resp["Body"].read()
            except Exception as e:
                if "NoSuchKey" in str(e) or "404" in str(e):
                    return None
                raise

        target = self._safe_local_path(clean_key)
        if not target.is_file():
            return None
        return target.read_bytes()

    def put_json(self, key: str, payload: Any) -> Dict[str, Any]:
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        return self.put_bytes(key, encoded, content_type="application/json")

    def get_json(self, key: str) -> Optional[Any]:
        raw = self.get_bytes(key)
        if raw is None:
            return None
        return json.loads(raw.decode("utf-8"))

    def exists(self, key: str) -> bool:
        clean_key = (key or "").lstrip("/")
        if not clean_key:
            return False

        if self.is_configured:
            client = self._get_s3_client()
            try:
                client.head_object(Bucket=self.bucket, Key=clean_key)
                return True
            except Exception:
                return False

        return self._safe_local_path(clean_key).is_file()

    def list_keys(self, prefix: str = "") -> List[str]:
        clean_prefix = (prefix or "").lstrip("/")
        if self.is_configured:
            client = self._get_s3_client()
            resp = client.list_objects_v2(Bucket=self.bucket, Prefix=clean_prefix)
            contents = resp.get("Contents") or []
            return sorted(item["Key"] for item in contents if "Key" in item)

        if not self.local_root.exists():
            return []
        keys: List[str] = []
        for path in self.local_root.rglob("*"):
            if path.is_file():
                rel = path.relative_to(self.local_root).as_posix()
                if rel.startswith(clean_prefix):
                    keys.append(rel)
        return sorted(keys)

    def delete(self, key: str) -> bool:
        clean_key = (key or "").lstrip("/")
        if not clean_key:
            return False

        if self.is_configured:
            client = self._get_s3_client()
            client.delete_object(Bucket=self.bucket, Key=clean_key)
            return True

        target = self._safe_local_path(clean_key)
        if target.is_file():
            target.unlink()
            return True
        return False


r2_client = R2StorageClient()
