#!/usr/bin/env python3
"""Build and optionally publish the QuantPilot AI Public Showcase Dataset.

Writes 5 sanitized JSON files into `frontend/public/snapshots/showcase/*.json`
so Cloudflare Workers Static Assets & KV can serve full interactive Screener,
K-Line Trend, Strategy Backtest, and Research experiences at $0 runtime cost.

Usage:
  backend/.venv/bin/python scripts/build_showcase_pack.py [--refresh] [--upload-kv]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
PUBLIC_DIR = REPO_ROOT / "frontend" / "public"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_local_env() -> dict[str, str]:
    env_file = Path.home() / ".quantpilot" / ".env"
    vals: dict[str, str] = {}
    if not env_file.exists():
        return vals
    for line in env_file.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def main() -> int:
    parser = argparse.ArgumentParser(description="Build QuantPilot AI Public Showcase Pack")
    parser.add_argument("--refresh", action="store_true", help="Force live quote refresh")
    parser.add_argument("--skip-briefs", action="store_true", help="Skip 10-dimension research briefs")
    parser.add_argument(
        "--fast-bars",
        action="store_true",
        help="Fast DB-first refresh of bars_1d_pack, bars_intraday_pack, and quotes_pack (preserves existing screener/research/catalog packs)",
    )
    args = parser.parse_args()

    local_env = _load_local_env()
    if not os.environ.get("DATABASE_URL") and local_env.get("NEON_DATABASE_URL"):
        os.environ["DATABASE_URL"] = local_env["NEON_DATABASE_URL"]
    os.environ.setdefault("QUANTPILOT_DATA_ENV", "local_research")
    os.environ.setdefault("QUANTPILOT_DATA_PROFILE", "toolkits_v2")
    os.environ.setdefault("ALLOW_TIER_D_PROVIDERS", "true")
    os.environ.setdefault("TRADING_LIVE_ENABLED", "false")

    from storage.showcase_pack import build_public_showcase_pack

    artifacts = build_public_showcase_pack(
        refresh=args.refresh,
        include_research_briefs=not args.skip_briefs and not args.fast_bars,
        fast_bars_only=args.fast_bars,
    )

    total_bytes = 0
    for key, payload in artifacts.items():
        out_path = PUBLIC_DIR / key
        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if "/Users/" in raw:
            raise SystemExit(f"ERROR: Personal filesystem path detected in {key}")
        out_path.write_text(raw, encoding="utf-8")
        size = len(raw.encode("utf-8"))
        total_bytes += size
        print(f"Wrote {out_path.relative_to(REPO_ROOT)} ({size / 1024:.1f} KiB)")

    print(f"Total showcase pack size: {total_bytes / 1024:.1f} KiB across {len(artifacts)} files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
