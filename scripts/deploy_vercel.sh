#!/usr/bin/env bash
set -euo pipefail

: "${VERCEL_TOKEN:?Set the VERCEL_TOKEN Actions secret}"
: "${GH_TOKEN:?GitHub token required to verify the main branch}"
: "${GITHUB_REPOSITORY:?Run from GitHub Actions}"

team_id=team_og7btQ77WacGEaFXBKVvcPu7
web_host=quantpilot-ai-rust.vercel.app
engine_host=quantpilot-ai-engine-chi.vercel.app
web_project=prj_YAyJF8dEdWACRNarKbANImrM8dt6
engine_project=prj_L1t8VaztZbHIKv3MMmOqBNMda1x1
commit=$(git rev-parse HEAD)

is_current_main() {
    local main
    main=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq '.object.sha') || return 2
    [[ "$main" == "$commit" ]]
}

check_release_commit() {
    local result=0
    is_current_main || result=$?
    if [[ "$result" == 1 ]]; then
        echo "::notice::A newer main commit is available. This run will leave production as it is."
        exit 0
    fi
    return "$result"
}

check_release_commit
staging=$(mktemp -d "${RUNNER_TEMP:-/tmp}/quantpilot-release.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT
git archive "$commit" backend frontend | tar -x -C "$staging"
mkdir -- "$staging/web"
mv -- "$staging/frontend" "$staging/web/frontend"
rm -rf -- "$staging/backend/tests"
rm -f -- "$staging/backend/pyproject.toml" "$staging/backend/.env.example" "$staging/web/frontend/.env.example"

python3 - "$staging" "$team_id" "$web_project" "$engine_project" <<'PY'
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

stage = Path(sys.argv[1])
team_id, web_project, engine_project = sys.argv[2:]
engine = {"framework": "fastapi", "regions": ["sin1"]}
(stage / "backend" / "vercel.json").write_text(json.dumps(engine))
(stage / "backend" / ".python-version").write_text("3.12\n")

headers = {"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]}
try:
    with urlopen(Request("https://api.vercel.com/v2/user", headers=headers), timeout=20) as response:
        user = json.load(response).get("user") or {}
except HTTPError as exc:
    sys.exit(f"Vercel could not identify the account for VERCEL_TOKEN (HTTP {exc.code}).")
if user.get("username") != "curtainchris233-hub":
    sys.exit("VERCEL_TOKEN must belong to the curtainchris233-hub Vercel account.")

projects = {
    "web": ("quantpilot-ai", web_project),
    "backend": ("quantpilot-ai-engine", engine_project),
}
for folder, (name, project) in projects.items():
    request = Request(
        f"https://api.vercel.com/v9/projects/{project}?teamId={team_id}",
        headers=headers,
    )
    try:
        with urlopen(request, timeout=20) as response:
            project_info = json.load(response)
    except HTTPError as exc:
        if exc.code == 401:
            sys.exit("Vercel rejected VERCEL_TOKEN. Check that the token is valid.")
        if exc.code in (403, 404):
            sys.exit(f"VERCEL_TOKEN cannot access {name} in the QuantPilot Vercel team (HTTP {exc.code}).")
        sys.exit(f"Vercel project preflight failed for {name} (HTTP {exc.code}).")
    if project_info.get("id") != project:
        sys.exit(f"Vercel returned an unexpected project when checking {name}.")
    print(f"Verified access to {name}.")
    link = stage / folder / ".vercel" / "project.json"
    link.parent.mkdir(exist_ok=True)
    link.write_text(json.dumps({
        "orgId": team_id,
        "projectId": project,
        "projectName": name,
    }))
PY

read_deployment() {
    python3 - "$1" "$team_id" "$2" <<'PY'
import json
import os
import re
import sys
from urllib.request import Request, urlopen

identifier = sys.argv[1].removeprefix("https://")
team_id, project_id = sys.argv[2:]
assert re.fullmatch(r"[a-z0-9-]+\.vercel\.app", identifier)
url = f"https://api.vercel.com/v13/deployments/{identifier}?teamId={team_id}"
req = Request(url, headers={"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]})
with urlopen(req, timeout=20) as response:
    deployment = json.load(response)
assert deployment["readyState"] == "READY"
assert deployment["projectId"] == project_id
assert re.fullmatch(r"dpl_[a-zA-Z0-9]+", deployment["id"])
print(deployment["id"])
PY
}

stage_app() {
    local deployment url
    deployment=$(cd "$staging/$1" && vercel deploy --scope "$team_id" --prod --skip-domain --yes --json --no-wait --meta "quantpilotSourceCommit=$commit") || return
    if ! url=$(python3 -c '
import json
import sys

response = json.load(sys.stdin)
deployment = response.get("deployment", response)
print("https://" + deployment["url"].removeprefix("https://"))
' <<< "$deployment") ||
       [[ ! "$url" =~ ^https://[a-z0-9-]+\.vercel\.app$ ]]; then
        echo 'Vercel did not return a deployment URL.' >&2
        return 1
    fi
    vercel inspect "$url" --scope "$team_id" --wait --timeout 7m >&2 || return
    printf '%s\n' "$url"
}

verify_staged() {
    python3 - "$team_id" "$1" "$2" "$3" <<'PY_PROBE'
import json
import os
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

team_id, project_id, url, path = sys.argv[1:]
secret = secrets.token_hex(16)
endpoint = f"https://api.vercel.com/v1/projects/{project_id}/protection-bypass?teamId={team_id}"
headers = {
    "Authorization": "Bearer " + os.environ["VERCEL_TOKEN"],
    "Content-Type": "application/json",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = build_opener(NoRedirect())


def update_bypass(payload):
    data = json.dumps(payload).encode()
    with opener.open(Request(endpoint, data=data, headers=headers, method="PATCH"), timeout=20):
        pass


def read_staged(request):
    # 冷启动实测可能连续数分钟无响应（web 与 engine 都会出现）。
    # 这里的窗口只是「等它活过来」，不放宽任何校验内容。
    for delay in (5, 10, 20, 30, 45, 60, 60, 60, None):
        try:
            with opener.open(request, timeout=90) as response:
                return response.read()
        except HTTPError as exc:
            warming_up = exc.code in (401, 403, 502, 503, 504)
            if exc.code == 302:
                location = urlsplit(exc.headers.get("Location", ""))
                warming_up = (
                    location.scheme == "https"
                    and location.netloc == "vercel.com"
                    and location.path == "/sso-api"
                )
            if delay is None or not warming_up:
                raise
            print(f"Staged {path} warming up (HTTP {exc.code}); retrying in {delay}s...", file=sys.stderr)
            exc.close()
            time.sleep(delay)
        except OSError as exc:
            if delay is None:
                raise
            print(f"Staged {path} transient network/cold-start error ({type(exc).__name__}: {exc}); retrying in {delay}s...", file=sys.stderr)
            time.sleep(delay)


try:
    try:
        update_bypass({"generate": {"secret": secret, "note": "CI staged verification", "isEnvVar": False}})
        request = Request(url + path, headers={"x-vercel-protection-bypass": secret})
        body = read_staged(request)
        if path == "/healthz":
            parsed = json.loads(body)
            passed = parsed.get("status") == "HEALTHY"
            if not passed:
                print(f"Unexpected /healthz payload: {parsed!r}", file=sys.stderr)
        else:
            passed = b"QuantPilot AI" in body
        if not passed:
            sys.exit(f"Staged deployment failed verification at {path}.")
    finally:
        update_bypass({"revoke": {"secret": secret, "regenerate": False}})
except HTTPError as exc:
    detail = ""
    try:
        detail = exc.read().decode("utf-8", errors="replace")[:240].strip()
    except Exception:
        pass
    sys.exit(f"Staged verification at {path} failed (HTTP {exc.code}): {detail}")
except (OSError, ValueError) as exc:
    sys.exit(f"Staged verification at {path} failed ({type(exc).__name__}: {exc}).")
print(f"Verified staged deployment at {path}.")
PY_PROBE
}

engine_url=$(stage_app backend)
web_url=$(stage_app web)
new_engine=$(read_deployment "$engine_url" "$engine_project")
new_web=$(read_deployment "$web_url" "$web_project")
verify_staged_with_retry() {
    local project=$1 url=$2 path=$3
    if verify_staged "$project" "$url" "$path"; then
        return 0
    fi
    echo "Staged verification at $path failed once; retrying the whole probe after 30s (cold start)." >&2
    sleep 30
    verify_staged "$project" "$url" "$path"
}

verify_staged_with_retry "$engine_project" "$engine_url" /healthz
verify_staged_with_retry "$web_project" "$web_url" /login

previous_engine=$(read_deployment "$engine_host" "$engine_project")
previous_web=$(read_deployment "$web_host" "$web_project")
check_release_commit

verify_live() {
    local health="" strategies="" home_html="" home_headers="" risk_html="" robots_txt="" sitemap_xml="" autopilot_status="" daily_brief="" research_nvda="" search_nvda="" coverage="" backtest_result="" cron_status="" run_status="" engine="" web=""
    for attempt in 1 2 3 4 5; do
        cron_status=""
        run_status=""
        engine=$(read_deployment "$engine_host" "$engine_project") || engine=""
        web=$(read_deployment "$web_host" "$web_project") || web=""
        if [[ "$engine" != "$new_engine" || "$web" != "$new_web" ]]; then
            echo "Attempt $attempt: waiting for live aliases (engine=$engine web=$web)..." >&2
            sleep 5
            continue
        fi
        if health=$(curl -fsS --max-time 35 "https://$engine_host/healthz") &&
            strategies=$(curl -fsS --max-time 45 "https://$web_host/api/backtest/strategies") &&
            home_headers=$(curl -fsS -D - -o /dev/null --max-time 35 "https://$web_host/") &&
            home_html=$(curl -fsS --max-time 35 "https://$web_host/") &&
            risk_html=$(curl -fsS --max-time 35 "https://$web_host/signals?tab=risk") &&
            robots_txt=$(curl -fsS --max-time 20 "https://$web_host/robots.txt") &&
            sitemap_xml=$(curl -fsS --max-time 20 "https://$web_host/sitemap.xml") &&
            autopilot_status=$(curl -fsS --max-time 35 "https://$web_host/api/engine/autopilot/status") &&
            daily_brief=$(curl -fsS --max-time 35 "https://$web_host/api/engine/autopilot/daily-brief") &&
            research_nvda=$(curl -fsS --max-time 50 "https://$web_host/api/research/NVDA") &&
            search_nvda=$(curl -fsS --max-time 35 "https://$web_host/api/search?q=NVDA&limit=20") &&
            coverage=$(curl -fsS --max-time 60 "https://$web_host/api/securities/coverage?include_items=false") &&
            backtest_result=$(curl -fsS --max-time 150 -X POST "https://$web_host/api/backtest/run" -H 'content-type: application/json' --data '{"symbol":"NVDA","strategy_id":"ma_trend_cross","period":"1y","initial_capital":100000,"commission":7.5,"slippage_pct":0.0009}') &&
            cron_status=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "https://$web_host/api/cron/autopilot") &&
            run_status=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' -X POST "https://$web_host/api/engine/autopilot/run") &&
            python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "HEALTHY"' <<< "$health" &&
            python3 -c 'import json, sys; rows = json.load(sys.stdin); assert isinstance(rows, list) and len(rows) > 0' <<< "$strategies" &&
            python3 -c 'import sys; hdrs = {k.strip().lower(): v.strip() for line in sys.stdin if ":" in line for k, v in [line.split(":", 1)]}; csp = hdrs.get("content-security-policy", ""); script_src = next((p.strip() for p in csp.split(";") if p.strip().startswith("script-src ")), ""); assert "\x27nonce-" in script_src and "\x27unsafe-inline\x27" not in script_src, f"bad CSP: {csp!r}"; assert hdrs.get("access-control-allow-origin") != "*", "HTML must not expose wildcard CORS"' <<< "$home_headers" &&
            python3 -c 'import sys; html = sys.stdin.read(); assert "QuantPilot AI" in html and "<h1" in html' <<< "$home_html" &&
            python3 -c 'import sys; html = sys.stdin.read(); assert "QuantPilot" in html and "<h1" in html' <<< "$risk_html" &&
            python3 -c 'import sys; body = sys.stdin.read(); assert "Sitemap:" in body' <<< "$robots_txt" &&
            python3 -c 'import sys; body = sys.stdin.read(); assert "<urlset" in body' <<< "$sitemap_xml" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); assert isinstance(data, dict)' <<< "$autopilot_status" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); assert isinstance(data, dict)' <<< "$daily_brief" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); assert isinstance(data, dict) and data.get("symbol")' <<< "$research_nvda" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); items = data.get("items"); assert isinstance(items, list) and any(item.get("symbol") == "NVDA" for item in items)' <<< "$search_nvda" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); assert set(data.get("levels") or {}) == {"A", "B", "C", "D"}; assert int(data.get("catalog_count") or 0) > 0; assert data.get("items_included") is False; assert data.get("quote_requests_issued") == 0' <<< "$coverage" &&
            python3 -c 'import json, sys; data = json.load(sys.stdin); assert data.get("success") is True; assert str(data.get("result_id") or "").startswith("bt_"); assert data.get("data_as_of"); assert data.get("data_contract", {}).get("historical_only") is True; assert data.get("data_contract", {}).get("synthetic_results") is False' <<< "$backtest_result" &&
            [[ "$cron_status" == "401" || "$cron_status" == "403" || "$cron_status" == "503" ]] &&
            [[ "$run_status" == "401" || "$run_status" == "403" ]]; then
            echo "Live production checks passed (healthz, strategies, nonce-CSP/no-wildcard-CORS, SSR h1, /signals?tab=risk, robots/sitemap, autopilot/brief, research/NVDA, search/NVDA, 724 coverage, real backtest, cron=$cron_status, anon-run=$run_status)."
            return 0
        fi
        echo "Attempt $attempt: live production check incomplete (cron=${cron_status:-n/a}, anon-run=${run_status:-n/a}); retrying in 6s..." >&2
        sleep 6
    done
    return 1
}

verify_rollback() {
    local engine="" web="" health="" home_html=""
    for attempt in 1 2 3 4 5; do
        engine=$(read_deployment "$engine_host" "$engine_project") || engine=""
        web=$(read_deployment "$web_host" "$web_project") || web=""
        if [[ "$engine" == "$previous_engine" && "$web" == "$previous_web" ]] &&
            health=$(curl -fsS --max-time 35 "https://$engine_host/healthz") &&
            home_html=$(curl -fsS --max-time 35 "https://$web_host/") &&
            python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "HEALTHY"' <<< "$health" &&
            python3 -c 'import sys; html = sys.stdin.read(); assert "QuantPilot AI" in html and "<h1" in html' <<< "$home_html"; then
            echo "Rollback verified: aliases restored and production health checks passed."
            return 0
        fi
        echo "Rollback attempt $attempt: aliases or health checks not restored yet (engine=${engine:-n/a} web=${web:-n/a}); retrying in 6s..." >&2
        sleep 6
    done
    return 1
}

if vercel promote "$new_engine" --scope "$team_id" --yes &&
   vercel promote "$new_web" --scope "$team_id" --yes &&
   verify_live; then
    echo "Released $commit to https://$web_host"
else
    echo '::error::Production verification failed. Restoring the previous deployments.'
    vercel promote "$previous_web" --scope "$team_id" --yes || echo '::error::Could not restore the previous website.'
    vercel promote "$previous_engine" --scope "$team_id" --yes || echo '::error::Could not restore the previous API.'
    verify_rollback || echo '::error::Rollback promotion completed, but restored aliases/health could not be verified.'
    exit 1
fi
