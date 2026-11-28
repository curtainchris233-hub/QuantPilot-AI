#!/usr/bin/env python3
"""CI & local zero-drift gate for OpenAPI 3.1 JSON + generated TypeScript client (v4.5 E02 / A39 / A47).

Exits 0 iff:
1. Committed ``openapi/openapi.json`` matches live offline ``app.openapi()`` byte-for-byte
   (regardless of ``INTERNAL_SERVICE_SECRET`` or ``ENVIRONMENT``).
2. 100% of JSON 200/201 operations in ``app.openapi()`` declare typed response schemas
   (zero empty ``{}`` or untyped ``additionalProperties`` envelopes).
3. Committed ``frontend/src/lib/generated/openapi.ts`` matches ``generate_ts_client.py`` byte-for-byte.
"""

from __future__ import annotations

import argparse
import difflib
from pathlib import Path
import sys
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from export_openapi import build_canonical_openapi_spec, render_canonical_openapi_json  # noqa: E402
from generate_ts_client import render_typescript_client  # noqa: E402

_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def audit_typed_response_coverage(spec: Dict[str, Any]) -> List[str]:
    """Return list of untyped JSON 200/201 operations (must be empty)."""
    violations: List[str] = []
    paths = spec.get("paths") or {}
    for path_key, path_item in sorted(paths.items()):
        if not isinstance(path_item, dict):
            continue
        for method in _HTTP_METHODS:
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue
            responses = op.get("responses") or {}
            for status_code in ("200", "201"):
                if status_code not in responses:
                    continue
                resp_obj = responses[status_code] or {}
                content = resp_obj.get("content") or {}
                if "application/json" not in content:
                    continue
                schema = (content["application/json"] or {}).get("schema")
                if not isinstance(schema, dict) or not schema:
                    violations.append(f"{method.upper()} {path_key} [{status_code}]: empty schema {{}}")
                    continue
                has_ref = "$ref" in schema
                is_typed_array = (
                    schema.get("type") == "array"
                    and isinstance(schema.get("items"), dict)
                    and bool(schema["items"].get("$ref") or schema["items"].get("properties"))
                )
                has_props = bool(schema.get("properties"))
                if not (has_ref or is_typed_array or has_props):
                    violations.append(
                        f"{method.upper()} {path_key} [{status_code}]: untyped schema {schema!r}"
                    )
    return violations


def _short_diff(expected: str, actual: str, label: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            actual.splitlines(),
            expected.splitlines(),
            fromfile=f"committed:{label}",
            tofile=f"expected:{label}",
            lineterm="",
        )
    )
    return "\n".join(diff_lines[:80])


def check_sync(openapi_path: Path, ts_path: Path) -> int:
    spec = build_canonical_openapi_spec()
    expected_json = render_canonical_openapi_json(spec)
    expected_ts = render_typescript_client(spec)

    errors: List[str] = []

    coverage_errors = audit_typed_response_coverage(spec)
    if coverage_errors:
        errors.append(
            f"Untyped OpenAPI JSON 200/201 responses ({len(coverage_errors)}):\n  "
            + "\n  ".join(coverage_errors[:25])
        )

    if not openapi_path.is_file():
        errors.append(f"Missing OpenAPI file: {openapi_path}")
    else:
        actual_json = openapi_path.read_text(encoding="utf-8")
        if actual_json != expected_json:
            errors.append(
                f"Drift detected in {openapi_path}:\n{_short_diff(expected_json, actual_json, 'openapi.json')}"
            )

    if not ts_path.is_file():
        errors.append(f"Missing generated TypeScript client: {ts_path}")
    else:
        actual_ts = ts_path.read_text(encoding="utf-8")
        if actual_ts != expected_ts:
            errors.append(
                f"Drift detected in {ts_path}:\n{_short_diff(expected_ts, actual_ts, 'openapi.ts')}"
            )

    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    op_count = sum(
        len([m for m in p.keys() if m in _HTTP_METHODS])
        for p in (spec.get("paths") or {}).values()
        if isinstance(p, dict)
    )
    schema_count = len((spec.get("components") or {}).get("schemas") or {})
    print(
        f"check_openapi_sync: OK (0 drift across {op_count} operations and {schema_count} schemas)."
    )
    return 0


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Verify zero drift between FastAPI OpenAPI and generated TS client.")
    parser.add_argument(
        "--openapi",
        default=str(REPO_ROOT / "openapi" / "openapi.json"),
        help="Committed OpenAPI JSON path",
    )
    parser.add_argument(
        "--ts",
        default=str(REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts"),
        help="Committed generated TypeScript client path",
    )
    args = parser.parse_args()
    openapi_file = Path(args.openapi)
    if not openapi_file.is_absolute():
        openapi_file = (Path.cwd() / openapi_file).resolve()
    ts_file = Path(args.ts)
    if not ts_file.is_absolute():
        ts_file = (Path.cwd() / ts_file).resolve()
    return check_sync(openapi_file, ts_file)


if __name__ == "__main__":
    raise SystemExit(main_cli())
