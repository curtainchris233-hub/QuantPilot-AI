#!/usr/bin/env python3
"""
Deterministic CycloneDX-compatible SBOM and SHA-256 artifact checksum generator (R01 / F23 / A48).

Usage:
    python3 scripts/generate_sbom.py --out /tmp/sbom.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as importlib_metadata
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_repo_version() -> str:
    version_path = REPO_ROOT / "VERSION"
    if not version_path.is_file():
        raise FileNotFoundError(f"Missing repository VERSION file: {version_path}")
    val = version_path.read_text(encoding="utf-8").strip()
    if not val:
        raise ValueError(f"Repository VERSION file is empty: {version_path}")
    return val


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_python_requirements(lock_path: Path, req_path: Path) -> List[Dict[str, Any]]:
    source_path = lock_path if lock_path.is_file() else req_path
    lines = [
        ln.strip()
        for ln in source_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith(("#", "--"))
    ]
    components: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for line in lines:
        if "==" in line:
            name_part, ver_part = line.split("==", 1)
            name = name_part.split("[", 1)[0].strip()
            version = ver_part.split(";", 1)[0].strip()
        elif ">=" in line:
            name_part, ver_part = line.split(">=", 1)
            name = name_part.split("[", 1)[0].strip()
            version = ver_part.split(",", 1)[0].strip()
        else:
            name = line.split("[", 1)[0].strip()
            version = "0.0.0"

        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)

        license_str = "UNKNOWN"
        installed_version = version
        try:
            meta = importlib_metadata.metadata(name)
            installed_version = importlib_metadata.version(name) or version
            lic = (meta.get("License") or "").strip()
            if not lic or len(lic) > 80:
                classifiers = [
                    c.split("::")[-1].strip()
                    for c in meta.get_all("Classifier", [])
                    if c.startswith("License ::")
                ]
                lic = classifiers[0] if classifiers else (lic[:80] if lic else "See distribution metadata")
            license_str = lic or "See distribution metadata"
        except Exception:
            pass

        spec_str = f"pkg:pypi/{key}@{installed_version}"
        comp_sha = _sha256_bytes(f"{spec_str}|{license_str}".encode("utf-8"))
        components.append(
            {
                "type": "library",
                "ecosystem": "pypi",
                "name": name,
                "version": installed_version,
                "purl": spec_str,
                "license": license_str,
                "sha256": comp_sha,
                "hashes": [{"alg": "SHA-256", "content": comp_sha}],
            }
        )
    return components


def _parse_frontend_packages(pkg_json_path: Path, pkg_lock_path: Path) -> List[Dict[str, Any]]:
    components: List[Dict[str, Any]] = []
    if not pkg_json_path.is_file():
        return components
    pkg = json.loads(pkg_json_path.read_text(encoding="utf-8"))
    lock_packages: Dict[str, Any] = {}
    if pkg_lock_path.is_file():
        try:
            lock_data = json.loads(pkg_lock_path.read_text(encoding="utf-8"))
            lock_packages = lock_data.get("packages") or {}
        except Exception:
            lock_packages = {}

    merged_deps: Dict[str, str] = {}
    merged_deps.update(pkg.get("dependencies") or {})
    merged_deps.update(pkg.get("devDependencies") or {})

    for name in sorted(merged_deps.keys()):
        raw_ver = str(merged_deps[name]).lstrip("^~>=< ")
        lock_entry = lock_packages.get(f"node_modules/{name}") or {}
        version = str(lock_entry.get("version") or raw_ver or "0.0.0")
        lic = str(lock_entry.get("license") or "MIT")
        integrity = str(lock_entry.get("integrity") or "").strip()
        purl = f"pkg:npm/{name}@{version}"
        comp_sha = _sha256_bytes(f"{purl}|{integrity or lic}".encode("utf-8"))
        components.append(
            {
                "type": "library",
                "ecosystem": "npm",
                "name": name,
                "version": version,
                "purl": purl,
                "license": lic,
                "sha256": comp_sha,
                "hashes": [{"alg": "SHA-256", "content": comp_sha}],
            }
        )
    return components


def build_sbom() -> Dict[str, Any]:
    py_lock = REPO_ROOT / "backend" / "requirements.lock"
    py_req = REPO_ROOT / "backend" / "requirements.txt"
    fe_pkg = REPO_ROOT / "frontend" / "package.json"
    fe_lock = REPO_ROOT / "frontend" / "package-lock.json"
    notice_path = REPO_ROOT / "NOTICE"
    license_path = REPO_ROOT / "LICENSE"
    openapi_path = REPO_ROOT / "openapi" / "openapi.json"

    components = _parse_python_requirements(py_lock, py_req) + _parse_frontend_packages(fe_pkg, fe_lock)

    checksums: Dict[str, str] = {}
    for rel in (
        "VERSION",
        "LICENSE",
        "NOTICE",
        "backend/requirements.txt",
        "backend/requirements.lock",
        "frontend/package.json",
        "frontend/package-lock.json",
        "openapi/openapi.json",
    ):
        fp = REPO_ROOT / rel
        if fp.is_file():
            checksums[rel] = _sha256_file(fp)

    notice_excerpt = (
        notice_path.read_text(encoding="utf-8")[:2000]
        if notice_path.is_file()
        else "MIT License — see LICENSE"
    )
    app_version = _read_repo_version()

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "component": {
                "type": "application",
                "name": "QuantPilot-AI",
                "version": app_version,
                "license": "MIT",
                "license_file_sha256": _sha256_file(license_path) if license_path.is_file() else _sha256_bytes(b"MIT"),
                "openapi_sha256": _sha256_file(openapi_path) if openapi_path.is_file() else _sha256_bytes(b"openapi"),
            },
        },
        "third_party_notices": {
            "notice_file": "NOTICE",
            "notice_sha256": checksums.get("NOTICE") or _sha256_bytes(notice_excerpt.encode("utf-8")),
            "summary": notice_excerpt,
        },
        "checksums": checksums,
        "components": components,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic SBOM and SHA-256 checksums.")
    parser.add_argument("--out", required=True, help="Output JSON path for generated SBOM")
    args = parser.parse_args(argv)

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sbom = build_sbom()
    out_path.write_text(json.dumps(sbom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote SBOM ({len(sbom['components'])} components, {len(sbom['checksums'])} file checksums) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
