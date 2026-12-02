#!/usr/bin/env python3
"""Offline deterministic OpenAPI 3.1 exporter for QuantPilot AI (v4.5 E02 / HZ-09).

Exports canonical sorted OpenAPI JSON from FastAPI ``app.openapi()`` completely in-process
without starting an HTTP server, making external network calls, or failing when
``gateway_auth_enabled()`` / ``INTERNAL_SERVICE_SECRET`` disables the HTTP ``/openapi.json`` route.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


def build_canonical_openapi_spec() -> Dict[str, Any]:
    """Import FastAPI app in offline memory mode and return canonical OpenAPI 3.1 dict."""
    os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
    os.environ.setdefault("ENABLE_SCHEDULER", "false")

    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)

    import main  # noqa: WPS433

    main.app.openapi_schema = None
    raw_spec = copy.deepcopy(main.app.openapi())
    info = raw_spec.setdefault("info", {})
    version_file = REPO_ROOT / "VERSION"
    canonical_version = (
        version_file.read_text(encoding="utf-8").strip()
        if version_file.is_file()
        else str(getattr(main.settings, "APP_VERSION", "4.6.0"))
    )
    info["version"] = canonical_version or "4.6.0"
    return raw_spec


def render_canonical_openapi_json(spec: Dict[str, Any] | None = None) -> str:
    """Render deterministic, sorted-key OpenAPI JSON with trailing newline."""
    target = spec if spec is not None else build_canonical_openapi_spec()
    return json.dumps(target, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export_openapi_file(out_path: Path) -> Path:
    resolved = out_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    rendered = render_canonical_openapi_json()
    tmp_path = resolved.parent / f".{resolved.name}.tmp"
    tmp_path.write_text(rendered, encoding="utf-8")
    os.replace(tmp_path, resolved)
    return resolved


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Export deterministic QuantPilot OpenAPI 3.1 JSON.")
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "openapi" / "openapi.json"),
        help="Destination path for OpenAPI JSON (default: openapi/openapi.json)",
    )
    args = parser.parse_args()
    out_file = Path(args.out)
    if not out_file.is_absolute():
        out_file = (Path.cwd() / out_file).resolve()
    written = export_openapi_file(out_file)
    spec = json.loads(written.read_text(encoding="utf-8"))
    op_count = sum(
        len([m for m in p.keys() if m in {"get", "put", "post", "delete", "patch", "options", "head"}])
        for p in (spec.get("paths") or {}).values()
        if isinstance(p, dict)
    )
    schema_count = len((spec.get("components") or {}).get("schemas") or {})
    print(f"Exported OpenAPI {spec.get('openapi')} ({op_count} operations, {schema_count} schemas) -> {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
