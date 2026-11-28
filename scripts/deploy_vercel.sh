#!/usr/bin/env bash
set -euo pipefail

: "${VERCEL_TOKEN:?Set the VERCEL_TOKEN Actions secret}"
: "${GH_TOKEN:?GitHub token required to verify the main branch}"
: "${GITHUB_REPOSITORY:?Run from GitHub Actions}"

scope=justinchrisfreshmans-projects
web_host=quantpilot-ai-kappa.vercel.app
engine_host=quantpilot-ai-engine.vercel.app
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
rm -rf -- "$staging/backend/tests"
rm -f -- "$staging/backend/pyproject.toml" "$staging/backend/.env.example" "$staging/frontend/.env.example"

python3 - "$staging" <<'PY'
import json
import sys
from pathlib import Path

stage = Path(sys.argv[1])
web = json.loads((stage / "vercel.json").read_text())
for key in ("installCommand", "buildCommand", "devCommand", "outputDirectory"):
    web.pop(key, None)
engine = {"framework": "fastapi", "regions": ["sin1"]}
(stage / "frontend" / "vercel.json").write_text(json.dumps(web))
(stage / "backend" / "vercel.json").write_text(json.dumps(engine))
(stage / "backend" / ".python-version").write_text("3.12\n")

projects = {
    "frontend": ("quantpilot-ai", "prj_h1PZN4Cs5dMAGM8s8ED96SLHVVXS"),
    "backend": ("quantpilot-ai-engine", "prj_Q0ch1E7M7VKBeZ93QXQLOgi74XKq"),
}
for folder, (name, project) in projects.items():
    link = stage / folder / ".vercel" / "project.json"
    link.parent.mkdir(exist_ok=True)
    link.write_text(json.dumps({
        "orgId": "team_XHtnVdtkrPxi0ZWWTzJO3tAo",
        "projectId": project,
        "projectName": name,
    }))
PY

read_deployment() {
    python3 - "$1" <<'PY'
import json
import os
import re
import sys
from urllib.request import Request, urlopen

identifier = sys.argv[1].removeprefix("https://")
assert re.fullmatch(r"[a-z0-9-]+\.vercel\.app", identifier)
url = f"https://api.vercel.com/v13/deployments/{identifier}?teamId=team_XHtnVdtkrPxi0ZWWTzJO3tAo"
req = Request(url, headers={"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]})
with urlopen(req, timeout=20) as response:
    deployment = json.load(response)
assert deployment["readyState"] == "READY"
assert re.fullmatch(r"dpl_[a-zA-Z0-9]+", deployment["id"])
print(deployment["id"])
PY
}

stage_app() {
    local url
    url=$(vercel deploy --cwd "$staging/$1" --scope "$scope" --prod --skip-domain --yes --meta "quantpilotSourceCommit=$commit") || return
    if [[ ! "$url" =~ ^https://[a-z0-9-]+\.vercel\.app$ ]]; then
        echo 'Vercel did not return a deployment URL.' >&2
        return 1
    fi
    vercel inspect "$url" --scope "$scope" --wait --timeout 7m >&2 || return
    printf '%s\n' "$url"
}

engine_url=$(stage_app backend)
web_url=$(stage_app frontend)
staged_health=$(vercel curl "$engine_url/healthz" --scope "$scope" --cwd "$staging/backend" --yes -- --fail --silent --show-error --max-time 45)
python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "HEALTHY"' <<< "$staged_health"
staged_page=$(vercel curl "$web_url/login" --scope "$scope" --cwd "$staging/frontend" --yes -- --fail --silent --show-error --max-time 30)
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

if vercel promote "$new_engine" --scope "$scope" --yes &&
   vercel promote "$new_web" --scope "$scope" --yes &&
   verify_live; then
    echo "Released $commit to https://$web_host"
else
    echo '::error::Production verification failed. Restoring the previous deployments.'
    vercel promote "$previous_web" --scope "$scope" --yes || echo '::error::Could not restore the previous website.'
    vercel promote "$previous_engine" --scope "$scope" --yes || echo '::error::Could not restore the previous API.'
    exit 1
fi
