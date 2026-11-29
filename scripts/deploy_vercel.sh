#!/usr/bin/env bash
set -euo pipefail

: "${VERCEL_TOKEN:?Set the VERCEL_TOKEN Actions secret}"
: "${GH_TOKEN:?GitHub token required to verify the main branch}"
: "${GITHUB_REPOSITORY:?Run from GitHub Actions}"

team_id=team_og7btQ77WacGEaFXBKVvcPu7
web_host=quantpilot-ai-rust.vercel.app
engine_host=quantpilot-ai-engine-chi.vercel.app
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
git archive "$commit" backend frontend vercel.json | tar -x -C "$staging"
mkdir -- "$staging/web"
mv -- "$staging/frontend" "$staging/web/frontend"
rm -rf -- "$staging/backend/tests"
rm -f -- "$staging/backend/pyproject.toml" "$staging/backend/.env.example" "$staging/web/frontend/.env.example"

python3 - "$staging" "$team_id" <<'PY'
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

stage = Path(sys.argv[1])
team_id = sys.argv[2]
web = json.loads((stage / "vercel.json").read_text())
for key in ("installCommand", "buildCommand", "devCommand", "outputDirectory"):
    web.pop(key, None)
engine = {"framework": "fastapi", "regions": ["sin1"]}
(stage / "web" / "frontend" / "vercel.json").write_text(json.dumps(web))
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
    "web": ("quantpilot-ai", "prj_YAyJF8dEdWACRNarKbANImrM8dt6"),
    "backend": ("quantpilot-ai-engine", "prj_L1t8VaztZbHIKv3MMmOqBNMda1x1"),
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
    python3 - "$1" "$team_id" <<'PY'
import json
import os
import re
import sys
from urllib.request import Request, urlopen

identifier = sys.argv[1].removeprefix("https://")
team_id = sys.argv[2]
assert re.fullmatch(r"[a-z0-9-]+\.vercel\.app", identifier)
url = f"https://api.vercel.com/v13/deployments/{identifier}?teamId={team_id}"
req = Request(url, headers={"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]})
with urlopen(req, timeout=20) as response:
    deployment = json.load(response)
assert deployment["readyState"] == "READY"
assert re.fullmatch(r"dpl_[a-zA-Z0-9]+", deployment["id"])
print(deployment["id"])
PY
}

stage_app() {
    local deployment url
    deployment=$(vercel deploy --cwd "$staging/$1" --scope "$team_id" --prod --skip-domain --yes --json --no-wait --meta "quantpilotSourceCommit=$commit") || return
    if ! url=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["deployment"]["url"])' <<< "$deployment") ||
       [[ ! "$url" =~ ^https://[a-z0-9-]+\.vercel\.app$ ]]; then
        echo 'Vercel did not return a deployment URL.' >&2
        return 1
    fi
    vercel inspect "$url" --scope "$team_id" --wait --timeout 7m >&2 || return
    printf '%s\n' "$url"
}

engine_url=$(stage_app backend)
web_url=$(stage_app web)
staged_health=$(cd "$staging/backend" && vercel curl /healthz --deployment "$engine_url" --yes -- --fail --silent --show-error --max-time 45)
python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "HEALTHY"' <<< "$staged_health"
staged_page=$(cd "$staging/web" && vercel curl /login --deployment "$web_url" --yes -- --fail --silent --show-error --max-time 30)
grep -Fq 'QuantPilot AI' <<< "$staged_page"

previous_engine=$(read_deployment "$engine_host")
previous_web=$(read_deployment "$web_host")
new_engine=$(read_deployment "$engine_url")
new_web=$(read_deployment "$web_url")
check_release_commit

verify_live() {
    local health strategies engine web
    for attempt in 1 2 3 4; do
        engine=$(read_deployment "$engine_host") || engine=""
        web=$(read_deployment "$web_host") || web=""
        if [[ "$engine" == "$new_engine" && "$web" == "$new_web" ]] &&
            health=$(curl -fsS --max-time 25 "https://$engine_host/healthz") &&
            strategies=$(curl -fsS --max-time 40 "https://$web_host/api/backtest/strategies") &&
            python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "HEALTHY"' <<< "$health" &&
            python3 -c 'import json, sys; rows = json.load(sys.stdin); assert isinstance(rows, list) and len(rows) > 0' <<< "$strategies"; then
            return 0
        fi
        sleep 5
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
    exit 1
fi
