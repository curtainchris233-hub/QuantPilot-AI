"""Verify the actual production origin and gateway without administrator credentials."""
import argparse
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

HEALTH = "https://quantpilot-backend-production.up.railway.app/healthz?deep=true"
SITE = "https://quantpilot-web.curtainchris233.workers.dev"


class ProbeError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, payload=None, headers=None):
    request = Request(url, headers={"User-Agent": "QuantPilot-Release/1.0", "Cache-Control": "no-cache", **(headers or {})})
    if payload is not None:
        request.add_header("Content-Type", "application/json")
        request.data = json.dumps(payload).encode()
    try:
        response = build_opener(NoRedirect).open(request, timeout=35)
    except HTTPError as exc:
        response = exc
    with response:
        return response.code, response.headers, response.read()


def require(condition, message):
    if not condition:
        raise ProbeError(message)


def document(url, payload=None):
    code, headers, body = fetch(url, payload)
    require(code == 200, f"{url} HTTP {code}")
    data = json.loads(body)
    require(isinstance(data, dict), f"Invalid response from {url}")
    return headers, data


def backend(sha):
    _, data = document(HEALTH)
    actual = data.get("git_sha")
    require(actual == sha, f"Railway version {actual!r}, expected {sha}")
    require(data.get("status") == "HEALTHY" and data.get("db_dialect") == "postgresql"
            and (data.get("db_table_count") or 0) > 0, "Database health check failed")
    require(data.get("live_trading_enabled") is False, "Unexpected health trading flag")
    print(f"Railway + PostgreSQL OK {sha}", flush=True)


def current(sha):
    head = subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/ref/heads/main",
         "--jq", ".object.sha"], text=True).strip()
    require(head == sha, "Superseded by a newer main commit. Stopping this release.")


def website(sha, site):
    code, headers, html = fetch(site + "/")
    require(code == 200 and headers.get("X-QuantPilot-Build") == sha and b"QuantPilot" in html,
            f"Website version or HTML mismatch (HTTP {code})")
    for path, field in [("qp/workbench/bootstrap", "workbench_pulse"),
                        ("strategy-lab/overview", "counts")]:
        headers, data = document(f"{site}/api/{path}?live=1")
        require(headers.get("X-QuantPilot-Engine") == "python-backend" and field in data,
                f"{path} missing live backend response")
    code, _, _ = fetch(site + "/api/settings/connections",
                       headers={"X-QuantPilot-User-Role": "admin"})
    require(code in (401, 403), f"Private API returned {code}")
    code, headers, _ = fetch(site + "/admin")
    require(code in (302, 303, 307) and headers.get("Location", "").startswith(
        "https://quantpilot-curtainchris233.cloudflareaccess.com/cdn-cgi/access/login/"),
        "Missing Cloudflare Access login")
    headers, data = document(site + "/api/backtest/run", {
        "symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"})
    curve = data.get("equity_curve")
    require(headers.get("X-QuantPilot-Engine") == "python-backend"
            and headers.get("X-QuantPilot-Compute-Status") == "ok"
            and data.get("success") is True and isinstance(curve, list) and len(curve) > 1,
            "NVDA backtest did not return a usable equity curve")
    print(f"Website {sha}, live reads, Access, private API and NVDA ({len(curve)} points) OK")


def verify(args):
    deadline = time.monotonic() + args.wait
    delay = 5
    while True:
        if args.check_main:
            current(args.sha)
        try:
            backend(args.sha)
            if args.site:
                website(args.sha, args.site.rstrip("/"))
            return
        except (OSError, ValueError, ProbeError) as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            print(f"{exc} — retrying", flush=True)
            time.sleep(min(remaining, delay))
            delay = min(90 if not args.site else 15, delay * 2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha")
    parser.add_argument("--wait", type=int, default=0)
    parser.add_argument("--site", nargs="?", const=SITE)
    parser.add_argument("--check-main", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.sha):
        parser.error("Expected a complete Git commit SHA")
    verify(args)
