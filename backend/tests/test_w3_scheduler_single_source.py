"""W3: every scheduled task must be registered, and only one may be the effective source.

Silent schedulers are how a project ends up with two systems refreshing the same data at
different times. Adding a cron without registering it here fails CI; marking two tasks as
the production source also fails, because that is exactly the ambiguity this rule removes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "scripts" / "scheduler_ledger.json"
WORKFLOWS = ROOT / ".github" / "workflows"
WRANGLER = ROOT / "frontend" / "wrangler.jsonc"

PRODUCTION_ROLES = {"EFFECTIVE_PRODUCTION", "INTENDED_PRIMARY"}


def _ledger() -> dict:
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def _workflow_crons() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        crons = re.findall(r"-\s*cron:\s*[\"']([^\"']+)[\"']", path.read_text(encoding="utf-8"))
        if crons:
            found[f".github/workflows/{path.name}"] = crons
    return found


def _wrangler_crons() -> list[str]:
    text = WRANGLER.read_text(encoding="utf-8")
    block = re.search(r'"crons"\s*:\s*\[(.*?)\]', text, re.S)
    return re.findall(r'"([^"]+)"', block.group(1)) if block else []


def test_every_scheduled_workflow_is_registered():
    data = _ledger()
    locations = {entry["location"] for entry in data["entries"]}
    unregistered = sorted(set(_workflow_crons()) - locations)
    assert not unregistered, "未登记的定时任务（会偷偷形成第二个调度源）：" + ", ".join(unregistered)


def test_cloudflare_crons_are_registered_and_match():
    data = _ledger()
    entry = next((e for e in data["entries"] if e["id"] == "cloudflare-cron"), None)
    assert entry is not None, "Cloudflare Cron 必须登记"
    assert sorted(entry["expressions"]) == sorted(_wrangler_crons()), "台账与 wrangler.jsonc 的 cron 不一致"


def test_only_one_effective_production_source():
    data = _ledger()
    production = [e["id"] for e in data["entries"] if e["role"] == "EFFECTIVE_PRODUCTION"]
    assert len(production) == 1, "生产调度源必须唯一，当前：" + ", ".join(production)
    assert production[0] == data["effective_source"]


def test_the_gap_is_documented_while_it_exists():
    """台账必须如实写明「声明的单一调度源尚未生效」，不能悄悄改成已解决。"""
    data = _ledger()
    if data["intended_single_source"] != data["effective_source"]:
        assert data.get("known_gap"), "声明源与实际源不一致时必须在台账写明原因"
