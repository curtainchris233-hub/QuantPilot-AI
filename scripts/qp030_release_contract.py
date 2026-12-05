#!/usr/bin/env python3
"""QP-030 release data contract.

Capture the same read-only production snapshot before and after a release, then
fail the release when a contracted count decreases or a new subsystem fault
appears. Admin-only sources are recorded as unverified instead of being filled
with zeroes or sample data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qp034_evidence import (  # noqa: E402
    BINDING_SCHEMA_VERSION as QP034_BINDING_SCHEMA_VERSION,
    SOURCE_PATHS as QP034_SOURCE_PATHS,
    source_digest_from_git_commit,
    source_digest_from_worktree,
)


TASK = "QP-030"
SCHEMA_VERSION = 1
EXPECTED_SUBSYSTEMS = {
    "auth",
    "local_engine",
    "data_feeds",
    "cloud_api",
    "background_scan",
    "daily_report_scheduler",
    "notification_channels",
    "broker_execution",
    "database",
}
BAD_SUBSYSTEM_STATES = {
    "DEGRADED",
    "STALE",
    "OFFLINE",
    "UNHEALTHY",
    "FAILED",
    "ERROR",
    "UNAVAILABLE",
}
UNKNOWN_SUBSYSTEM_STATES = {"UNKNOWN", "UNVERIFIED", "NOT_MEASURED"}
VERIFIED_HEALTH_STATUSES = {"HEALTHY", "DEGRADED"}
UNVERIFIED_HEALTH_STATUSES = {"UNKNOWN", "STALE", "UNVERIFIED"}
VERIFIED_HEALTH_VERIFICATION_STATE = "VERIFIED"
VERIFIED_HEALTH_PROBE_MODE = "LIVE"
VERIFIED_HEALTH_SOURCE = "LIVE_PROBE"
PUBLIC_RESOURCES = (
    ("public_universe_sample", "/api/engine/universes", 45),
    ("coverage", "/api/securities/coverage?include_items=false", 60),
    ("daily_brief", "/api/engine/autopilot/daily-brief", 45),
    (
        "history",
        "/api/engine/formal-signals?classification=ALL&opportunity_status=ALL&limit=1",
        60,
    ),
    ("simulation_status", "/api/engine/autopilot/status", 45),
    ("deployments", "/api/engine/deployments", 60),
    ("health", "/api/settings/health", 45),
)
ADMIN_RESOURCES = (
    (
        "private_watchlist",
        "/api/workbench/watchlist",
        30,
        "总自选与自选明细",
    ),
    (
        "private_watchlist_groups",
        "/api/workbench/watchlist/groups",
        30,
        "自选分组明细",
    ),
    (
        "private_watchlist_import_history",
        "/api/workbench/watchlist/import/runs?limit=1",
        30,
        "自选导入历史",
    ),
    (
        "private_trading_portfolio",
        "/api/trading/portfolio/overview",
        30,
        "管理员模拟账本总览",
    ),
    (
        "private_daily_report_history",
        "/api/reports/daily?limit=1&offset=0",
        30,
        "管理员日报历史",
    ),
    (
        "private_research_daily_brief",
        "/api/signals/daily-brief",
        30,
        "管理员研究日报",
    ),
)
PRIVACY_RESET_ENV = "QP_PRIVACY_CATALOG_RESET_APPROVED"
ADMIN_SESSION_COOKIE_ENV = "QP030_ADMIN_SESSION_COOKIE"
PRIVACY_RESET_MIN_BEFORE = 721
PRIVACY_RESET_MIN_AFTER = 32
PRIVACY_RESET_EXPECTED_AFTER = 32
PRIVACY_RESET_MIN_LEVEL_COUNTS = {
    "A": 32,
    "B": 1,
    "C": 1,
    "D": 1,
}
QP034_EVIDENCE_PATH = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "qp38"
    / "证据"
    / "QP-034-行情成交量复权4H-20261205"
    / "audit-summary.json"
)
QP034_EVIDENCE_SCHEMA_VERSION = 2
QP034_MIN_AUTHORIZED_ROWS = 600
QP034_MIN_4H_BARS_PER_MARKET = 4
QP034_MIN_4H_INPUT_BARS_PER_AGGREGATED = 3
QP034_REQUIRED_MARKETS = {"a_share", "crypto", "hk_equity", "us_equity"}
QP034_SHA256SUMS_NAME = "SHA256SUMS"
QP034_APPROVAL_RECORD_NAMES = (
    "approval.json",
    "APPROVAL.json",
)
QP034_APPROVAL_SCOPE = {
    "daily_matrix",
    "volume_units",
    "adjustments",
    "four_hour",
    "backtest_rejections",
    "market_clocks",
}
DEPLOYMENT_ID_RE = re.compile(r"^dpl_[0-9A-Za-z]+$")
EQUAL_METRICS = {
    "coverage.items_included",
    "coverage.quote_requests_issued",
    "ledger.deployment_id",
}
def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _clean_component(value: Any) -> str:
    text = str(value or "").strip()
    cleaned = "".join(
        character if character.isalnum() or character in "_.-" else "_"
        for character in text
    ).strip("_")
    if cleaned:
        return cleaned
    return "item_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _nested(value: Any, *keys: str) -> Any:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _curl_config_value(value: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError("HTTP header values must not contain newlines")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _write_curl_headers(path: Path, request_headers: dict[str, str]) -> None:
    lines = ['header = "Accept: application/json"']
    for name, value in request_headers.items():
        if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
            raise ValueError(f"invalid HTTP header name: {name!r}")
        lines.append(
            f'header = "{name}: {_curl_config_value(str(value))}"'
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _fetch_json(
    base_url: str,
    path: str,
    timeout: int,
    request_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    authenticated = bool(request_headers)
    status: int | None = None
    headers: dict[str, str] = {}
    body: Any = None
    text_excerpt: str | None = None
    error: str | None = None
    raw = b""
    header_text = ""
    with tempfile.TemporaryDirectory(prefix="qp030-curl-") as temporary:
        headers_path = Path(temporary) / "headers.txt"
        body_path = Path(temporary) / "body.bin"
        request_config_path = Path(temporary) / "request.conf"
        _write_curl_headers(request_config_path, request_headers or {})
        result = subprocess.run(
            [
                "curl",
                "--silent",
                "--show-error",
                "--max-time",
                str(timeout),
                "--dump-header",
                str(headers_path),
                "--output",
                str(body_path),
                "--config",
                str(request_config_path),
                "--user-agent",
                "QuantPilot-QP030-Release-Contract/1.0",
                url,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if headers_path.exists():
            header_text = headers_path.read_text(encoding="utf-8", errors="replace")
        if body_path.exists():
            raw = body_path.read_bytes()
        if result.returncode != 0:
            error = (result.stderr or "").strip()[:1000] or (
                f"curl exited with status {result.returncode}"
            )

    for line in header_text.splitlines():
        if line.upper().startswith("HTTP/"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                status = int(parts[1])
        elif ":" in line:
            key, value = line.split(":", 1)
            normalized = key.strip().lower()
            if normalized in {"content-type", "date", "x-request-id", "x-vercel-id"}:
                headers[normalized] = value.strip()

    if raw:
        try:
            body = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            text_excerpt = raw.decode("utf-8", errors="replace")[:2000]
    return {
        "resource": "",
        "path": path,
        "url": url,
        "http_status": status,
        "headers": headers,
        "body": body,
        "text_excerpt": text_excerpt,
        "error": error,
        "body_sha256": hashlib.sha256(raw).hexdigest(),
        "byte_length": len(raw),
        "checked_at_utc": utc_now(),
        "authenticated": authenticated,
    }


def _response_code(response: dict[str, Any]) -> str | None:
    body = response.get("body")
    if not isinstance(body, dict):
        return None
    detail = body.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("code") or "").strip() or None
    return str(body.get("code") or "").strip() or None


def _admin_response_classification(
    entry: dict[str, Any],
    response: dict[str, Any],
) -> tuple[str | None, dict[str, Any] | None]:
    resource, path, _, fields = entry
    status = response.get("http_status")
    code = _response_code(response)
    authenticated = response.get("authenticated") is True
    if authenticated and status == 200:
        body = response.get("body")
        if body is not None:
            body_failure, body_metrics = _admin_body_audit(resource, body)
            response["body_schema_verified"] = body_failure is None
            response["admin_metric_names"] = (
                sorted(body_metrics) if body_failure is None else []
            )
            if body_failure:
                return (
                    f"{resource}: ADMIN_RESOURCE_BODY_INVALID "
                    f"({path}: {body_failure})",
                    None,
                )
        else:
            if response.get("body_schema_verified") is not True:
                return (
                    f"{resource}: ADMIN_RESOURCE_BODY_UNVERIFIED "
                    f"({path} was redacted without a recorded body-schema check)",
                    None,
                )
            metric_names = response.get("admin_metric_names")
            if not isinstance(metric_names, list) or not metric_names:
                return (
                    f"{resource}: ADMIN_RESOURCE_NO_VERIFIED_METRICS "
                    f"({path} did not emit any resource-specific metric)",
                    None,
                )
        return None, None
    if authenticated and status in (401, 403):
        return (
            f"{resource}: ADMIN_SESSION_REJECTED "
            f"({path} rejected the configured administrator session with "
            f"HTTP {status}{f' ({code})' if code else ''})",
            None,
        )
    if not authenticated and status in (401, 403):
        reason = (
            f"需要管理员权限，匿名读取返回 HTTP {status}"
            + (f"（{code}）" if code else "")
            + "；未读取、未以 0 或样例数据补齐。"
        )
        return None, {
            "resource": resource,
            "endpoint": path,
            "fields": fields,
            "http_status": status,
            "code": code,
            "reason": reason,
        }
    if not authenticated and status == 200:
        return (
            f"{resource}: ADMIN_RESOURCE_ANONYMOUSLY_READABLE "
            f"({path} returned HTTP 200 without an authenticated session)",
            None,
        )
    return (
        f"{resource}: ADMIN_RESOURCE_ACCESS_UNVERIFIED "
        f"({path} returned HTTP {status if status is not None else 'network-error'}); "
        "expected HTTP 200 for an authenticated administrator or HTTP 401/403 anonymously",
        None,
    )


def _health_observation(body: Any) -> dict[str, Any]:
    """Classify a health payload without promoting an unverified observation."""
    if not isinstance(body, dict):
        return {
            "status": "",
            "verification_state": "",
            "probe_mode": "",
            "health_source": "",
            "verified": False,
            "reason": "health response is not a JSON object",
        }
    status = str(body.get("status") or "").strip().upper()
    verification_state = str(body.get("verification_state") or "").strip().upper()
    probe_mode = str(body.get("probe_mode") or "").strip().upper()
    health_source = str(body.get("health_source") or "").strip().upper()
    verified = (
        status in VERIFIED_HEALTH_STATUSES
        and verification_state == VERIFIED_HEALTH_VERIFICATION_STATE
        and probe_mode == VERIFIED_HEALTH_PROBE_MODE
        and health_source == VERIFIED_HEALTH_SOURCE
    )
    if status not in VERIFIED_HEALTH_STATUSES | UNVERIFIED_HEALTH_STATUSES:
        verified = False
    if verified:
        reason = ""
    elif status in UNVERIFIED_HEALTH_STATUSES:
        reason = (
            f"health observation is {status or 'UNKNOWN'}"
            f" ({verification_state or 'UNVERIFIED'}); "
            "the public cold-cache state was preserved and is not treated as healthy"
        )
    else:
        reason = (
            "health observation is not a verified live administrator probe "
            f"(status={status or 'UNKNOWN'}, "
            f"verification_state={verification_state or 'UNVERIFIED'}, "
            f"probe_mode={probe_mode or 'UNKNOWN'}, "
            f"health_source={health_source or 'UNKNOWN'})"
        )
    return {
        "status": status,
        "verification_state": verification_state,
        "probe_mode": probe_mode,
        "health_source": health_source,
        "verified": verified,
        "reason": reason,
    }


def _add_integer(
    metrics: dict[str, int],
    failures: list[str],
    key: str,
    value: Any,
) -> None:
    parsed = _integer(value)
    if parsed is None:
        failures.append(f"{key}: expected an integer, got {value!r}")
        return
    metrics[key] = parsed


def _extract_public_universe_sample(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("public_universe_sample: response is not a JSON object")
        return
    _add_integer(
        metrics,
        failures,
        "public_sample.total",
        body.get("watchlist_total"),
    )
    groups = body.get("watchlist_groups")
    if not isinstance(groups, list):
        failures.append("public_universe_sample: watchlist_groups is not a list")
        return
    metrics["public_sample.group_count"] = len(groups)
    seen_group_keys: set[str] = set()
    member_total = 0
    for index, group in enumerate(groups):
        if not isinstance(group, dict):
            failures.append(
                f"public_sample: watchlist_groups[{index}] is not an object"
            )
            continue
        stable_id = str(
            group.get("group_id")
            or group.get("id")
            or group.get("label_zh")
            or ""
        ).strip()
        if not stable_id:
            failures.append(
                f"public_sample: watchlist_groups[{index}] has no stable group id"
            )
            continue
        group_component = _clean_component(stable_id)
        group_key = f"public_sample.group.{group_component}.count"
        if group_key in seen_group_keys:
            failures.append(
                f"public_sample: duplicate normalized group id {stable_id!r}"
            )
            continue
        seen_group_keys.add(group_key)
        count = _integer(group.get("count"))
        symbols = group.get("symbols")
        symbol_count = len(symbols) if isinstance(symbols, list) else None
        if count is None or count < 0:
            count = symbol_count
        if count is None or count < 0:
            failures.append(
                f"public_sample: group {stable_id!r} has no non-negative integer count"
            )
            continue
        if symbol_count is not None and count != symbol_count:
            failures.append(
                f"public_sample: group {stable_id!r} count {count} "
                f"does not equal symbols length {symbol_count}"
            )
        metrics[group_key] = count
        member_total += count
    metrics["public_sample.group_member_total"] = member_total
    watchlist_total = metrics.get("public_sample.total")
    if isinstance(watchlist_total, int) and member_total != watchlist_total:
        failures.append(
            "public_sample: group member total "
            f"{member_total} does not equal watchlist total {watchlist_total}"
        )


def _extract_levels(
    prefix: str,
    levels: Any,
    metrics: dict[str, int],
    failures: list[str],
) -> None:
    if not isinstance(levels, dict):
        failures.append(f"{prefix}: levels is not an object")
        return
    for level_name in ("A", "B", "C", "D"):
        level = levels.get(level_name)
        if not isinstance(level, dict):
            failures.append(f"{prefix}: missing level {level_name}")
            continue
        for field in (
            "numerator",
            "denominator",
            "eligible_numerator",
            "eligible_denominator",
            "source_numerator",
            "source_denominator",
        ):
            _add_integer(
                metrics,
                failures,
                f"{prefix}.{level_name}.{field}",
                level.get(field),
            )
        exclusions = level.get("exclusion_counts")
        if isinstance(exclusions, dict):
            for reason, count in exclusions.items():
                _add_integer(
                    metrics,
                    failures,
                    f"coverage.exclusions.{level_name}.{_clean_component(reason)}",
                    count,
                )


def _extract_coverage(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("coverage: response is not a JSON object")
        return
    for field in (
        "catalog_count",
        "source_identity_count",
        "additional_catalog_count",
    ):
        _add_integer(metrics, failures, f"coverage.{field}", body.get(field))
    if not isinstance(body.get("items_included"), bool):
        failures.append("coverage: items_included is not a boolean")
    else:
        metrics["coverage.items_included"] = int(body["items_included"])
        if body["items_included"] is not False:
            failures.append("coverage: items_included must be false")
    quote_requests_issued = body.get("quote_requests_issued")
    if isinstance(quote_requests_issued, bool) or not isinstance(
        quote_requests_issued, int
    ):
        failures.append(
            "coverage: quote_requests_issued must be an integer"
        )
    else:
        metrics["coverage.quote_requests_issued"] = quote_requests_issued
        if quote_requests_issued != 0:
            failures.append("coverage: quote_requests_issued must be 0")
    _extract_levels("coverage.levels", body.get("levels"), metrics, failures)
    by_market = body.get("by_market")
    if not isinstance(by_market, dict):
        failures.append("coverage: by_market is not an object")
        return
    for market, market_body in by_market.items():
        component = _clean_component(market)
        if not isinstance(market_body, dict):
            failures.append(f"coverage.by_market.{component}: not an object")
            continue
        for field in (
            "catalog_count",
            "source_identity_count",
            "additional_catalog_count",
        ):
            _add_integer(
                metrics,
                failures,
                f"coverage.by_market.{component}.{field}",
                market_body.get(field),
            )
        _extract_levels(
            f"coverage.by_market.{component}.levels",
            market_body.get("levels"),
            metrics,
            failures,
        )


def _private_id_component(value: str) -> str:
    return "g_" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _extract_private_watchlist(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("private_watchlist: response is not a JSON object")
        return
    _add_integer(metrics, failures, "admin.watchlist.count", body.get("count"))
    items = body.get("items")
    if not isinstance(items, list):
        failures.append("private_watchlist: items is not a list")
    else:
        metrics["admin.watchlist.items_count"] = len(items)
        if metrics.get("admin.watchlist.count") != len(items):
            failures.append(
                "private_watchlist: count does not equal items length"
            )
    persisted = body.get("persisted")
    if not isinstance(persisted, bool):
        failures.append("private_watchlist: persisted is not a boolean")
    else:
        metrics["admin.watchlist.persisted"] = int(persisted)


def _extract_private_watchlist_groups(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append(
            "private_watchlist_groups: response is not a JSON object"
        )
        return
    groups = body.get("groups")
    if not isinstance(groups, list):
        failures.append("private_watchlist_groups: groups is not a list")
        return
    declared_count = _integer(body.get("count"))
    if declared_count is None or declared_count < 0:
        failures.append(
            "private_watchlist_groups: count is not a non-negative integer"
        )
    elif declared_count != len(groups):
        failures.append(
            "private_watchlist_groups: count does not equal groups length"
        )
    metrics["admin.watchlist.group_count"] = len(groups)
    member_total = 0
    seen_ids: set[str] = set()
    seen_components: set[str] = set()
    for index, group in enumerate(groups):
        if not isinstance(group, dict):
            failures.append(
                f"private_watchlist_groups: groups[{index}] is not an object"
            )
            continue
        stable_id = str(
            group.get("id")
            or group.get("group_id")
            or group.get("source_group_id")
            or ""
        ).strip()
        if not stable_id:
            failures.append(
                f"private_watchlist_groups: groups[{index}] has no stable id"
            )
            continue
        if stable_id in seen_ids:
            failures.append(
                f"private_watchlist_groups: duplicate group id hash "
                f"{_private_id_component(stable_id)}"
            )
            continue
        seen_ids.add(stable_id)
        component = _private_id_component(stable_id)
        if component in seen_components:
            failures.append(
                "private_watchlist_groups: normalized group id collision"
            )
            continue
        seen_components.add(component)
        count = _integer(group.get("count"))
        symbols = group.get("symbols")
        symbol_count = len(symbols) if isinstance(symbols, list) else None
        if count is None or count < 0:
            count = symbol_count
        if count is None or count < 0:
            failures.append(
                f"private_watchlist_groups: group {component} has no "
                "non-negative integer count"
            )
            continue
        if symbol_count is not None and count != symbol_count:
            failures.append(
                f"private_watchlist_groups: group {component} count {count} "
                f"does not equal symbols length {symbol_count}"
            )
        metrics[f"admin.watchlist.group.{component}.count"] = count
        member_total += count
    metrics["admin.watchlist.group_member_total"] = member_total


def _extract_private_import_runs(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append(
            "private_watchlist_import_history: response is not a JSON object"
        )
        return
    runs = body.get("runs")
    if not isinstance(runs, list):
        failures.append(
            "private_watchlist_import_history: runs is not a list"
        )
    else:
        metrics["admin.watchlist_import.runs_count"] = len(runs)
    for field in ("count", "limit", "total_recorded", "max_recorded"):
        _add_integer(
            metrics,
            failures,
            f"admin.watchlist_import.{field}",
            body.get(field),
        )
    if (
        isinstance(runs, list)
        and metrics.get("admin.watchlist_import.count") != len(runs)
    ):
        failures.append(
            "private_watchlist_import_history: count does not equal runs length"
        )


def _extract_private_trading_portfolio(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append(
            "private_trading_portfolio: response is not a JSON object"
        )
        return
    for field in ("accounts_count", "pending_confirm_count"):
        _add_integer(
            metrics,
            failures,
            f"admin.trading_portfolio.{field}",
            body.get(field),
        )
    for field in ("positions", "accounts"):
        value = body.get(field)
        if not isinstance(value, list):
            failures.append(
                f"private_trading_portfolio: {field} is not a list"
            )
            continue
        metrics[f"admin.trading_portfolio.{field}_list_count"] = len(value)


def _extract_private_daily_reports(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append(
            "private_daily_report_history: response is not a JSON object"
        )
        return
    for field in ("total", "limit", "offset"):
        _add_integer(
            metrics,
            failures,
            f"admin.daily_reports.{field}",
            body.get(field),
        )
    items = body.get("items")
    if not isinstance(items, list):
        failures.append(
            "private_daily_report_history: items is not a list"
        )
        return
    metrics["admin.daily_reports.items_count"] = len(items)
    limit = metrics.get("admin.daily_reports.limit")
    if isinstance(limit, int) and len(items) > limit:
        failures.append(
            "private_daily_report_history: items exceed the declared limit"
        )


def _extract_private_research_brief(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append(
            "private_research_daily_brief: response is not a JSON object"
        )
        return
    status = str(body.get("status") or "").strip().upper()
    if status not in {"CACHED", "GENERATED", "NOT_GENERATED"}:
        failures.append(
            "private_research_daily_brief: unsupported status "
            f"{body.get('status')!r}"
        )
    metrics["admin.research_daily_brief.available"] = int(
        status in {"CACHED", "GENERATED"}
    )
    for field in ("l1_count", "l2_count", "l3_count"):
        value = body.get(field)
        if value is not None:
            _add_integer(
                metrics,
                failures,
                f"admin.research_daily_brief.{field}",
                value,
            )
    deliveries = body.get("deliveries")
    if deliveries is not None:
        if not isinstance(deliveries, list):
            failures.append(
                "private_research_daily_brief: deliveries is not a list"
            )
        else:
            metrics["admin.research_daily_brief.deliveries_count"] = len(
                deliveries
            )


def _admin_body_audit(
    resource: str,
    body: Any,
) -> tuple[str | None, dict[str, int]]:
    """Validate one authenticated admin payload and return its stable metrics."""
    if not isinstance(body, dict):
        return f"response body must be a JSON object, got {type(body).__name__}", {}
    extractors = {
        "private_watchlist": _extract_private_watchlist,
        "private_watchlist_groups": _extract_private_watchlist_groups,
        "private_watchlist_import_history": _extract_private_import_runs,
        "private_trading_portfolio": _extract_private_trading_portfolio,
        "private_daily_report_history": _extract_private_daily_reports,
        "private_research_daily_brief": _extract_private_research_brief,
    }
    extractor = extractors.get(resource)
    if extractor is None:
        return f"no administrator payload schema is registered for {resource!r}", {}
    metrics: dict[str, int] = {}
    failures: list[str] = []
    extractor(body, metrics, failures)
    if failures:
        return "; ".join(failures), metrics
    if not metrics:
        return "payload did not emit any resource-specific metric", metrics
    return None, metrics


def _extract_daily_brief(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("daily_brief: response is not a JSON object")
        return
    if not isinstance(body.get("available"), bool):
        failures.append("daily_brief: available is not a boolean")
    else:
        metrics["daily_brief.available"] = int(body["available"])
    if not isinstance(body.get("generated_at"), str) or not body["generated_at"].strip():
        failures.append("daily_brief: generated_at is missing")
    else:
        metrics["daily_brief.generated"] = 1
    picks = body.get("consensus_picks")
    if not isinstance(picks, list):
        failures.append("daily_brief: consensus_picks is not a list")
    else:
        metrics["daily_brief.consensus_pick_count"] = len(picks)
    fleet = body.get("fleet_summary")
    if not isinstance(fleet, dict):
        failures.append("daily_brief: fleet_summary is not an object")
        return
    for field in ("fleet_count", "running_count", "total_virtual_trades"):
        _add_integer(
            metrics,
            failures,
            f"daily_brief.fleet_summary.{field}",
            fleet.get(field),
        )


def _extract_history(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("history: response is not a JSON object")
        return
    _add_integer(
        metrics, failures, "history.scope_total_count", body.get("scope_total_count")
    )
    status_counts = body.get("status_counts")
    if not isinstance(status_counts, dict):
        failures.append("history: status_counts is not an object")
        return
    _add_integer(
        metrics,
        failures,
        "history.revoked_count",
        status_counts.get("REVOKED"),
    )


def _extract_simulation(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("simulation_status: response is not a JSON object")
        return
    for field in (
        "fleet_count",
        "running_count",
        "total_virtual_trades",
        "filled_orders_count",
        "guardian_alert_count",
    ):
        _add_integer(metrics, failures, f"simulation.{field}", body.get(field))


def _extract_deployments(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("deployments: response is not a JSON object")
        return
    for field in ("count", "running_count", "guardian_alert_count"):
        _add_integer(metrics, failures, f"deployments.{field}", body.get(field))
    items = body.get("items")
    if not isinstance(items, list):
        failures.append("deployments: items is not a list")
        return
    trade_total = 0
    for item in items:
        if not isinstance(item, dict):
            failures.append("deployments: items contains a non-object entry")
            continue
        trades = _integer(item.get("total_virtual_trades"))
        if trades is None:
            failures.append(
                f"deployments: item {item.get('id')!r} has no integer total_virtual_trades"
            )
            continue
        trade_total += trades
    metrics["deployments.total_virtual_trades"] = trade_total


def _extract_ledger(
    body: Any, metrics: dict[str, int], failures: list[str]
) -> None:
    if not isinstance(body, dict):
        failures.append("ledger: response is not a JSON object")
        return
    deployment = body.get("deployment")
    if not isinstance(deployment, dict):
        failures.append("ledger: deployment is not an object")
        return
    _add_integer(
        metrics, failures, "ledger.deployment_id", deployment.get("id")
    )
    _add_integer(
        metrics,
        failures,
        "ledger.total_virtual_trades",
        deployment.get("total_virtual_trades"),
    )
    for field in ("orders", "equity_curve", "signals"):
        value = body.get(field)
        if not isinstance(value, list):
            failures.append(f"ledger: {field} is not a list")
            continue
        metrics[f"ledger.{field}_count"] = len(value)
    orders = body.get("orders")
    if isinstance(orders, list):
        metrics["ledger.filled_orders_count"] = sum(
            1
            for order in orders
            if isinstance(order, dict)
            and str(order.get("status") or "").upper() == "FILLED"
        )


def _extract_health(
    body: Any,
    metrics: dict[str, int],
    failures: list[str],
    *,
    unverified: list[dict[str, Any]] | None = None,
) -> None:
    if not isinstance(body, dict):
        failures.append("health: response is not a JSON object")
        return
    observation = _health_observation(body)
    overall_status = str(observation["status"])
    if overall_status not in VERIFIED_HEALTH_STATUSES | UNVERIFIED_HEALTH_STATUSES:
        failures.append(f"health: unsupported overall status {body.get('status')!r}")
        return
    subsystems = body.get("subsystems_v2")
    if not isinstance(subsystems, dict):
        failures.append("health: subsystems_v2 is not an object")
        return
    missing = sorted(EXPECTED_SUBSYSTEMS - set(subsystems))
    if missing:
        failures.append(
            "health: missing required subsystems: " + ", ".join(missing)
        )
    metrics["health.subsystem_count"] = len(subsystems)
    if not observation["verified"]:
        if unverified is not None:
            unverified.append(
                {
                    "resource": "health",
                    "endpoint": "/api/settings/health",
                    "fields": "总体健康与九子系统观测",
                    "code": overall_status or "UNKNOWN",
                    "reason": (
                        f"{observation['reason']}；"
                        "未以 HEALTHY 或样例数据替代。"
                    ),
                }
            )
        return
    database_connected = body.get("database_connected")
    if not isinstance(database_connected, bool):
        failures.append("health: database_connected is not a boolean")
    else:
        metrics["health.database_connected"] = int(database_connected)
    bad_count = 0
    blocking_count = 0
    unknown_count = 0
    for key, item in subsystems.items():
        component = _clean_component(key)
        if not isinstance(item, dict):
            failures.append(f"health.subsystems_v2.{component}: not an object")
            continue
        status = str(item.get("status") or "").upper()
        if not status:
            failures.append(f"health.subsystems_v2.{component}: status is missing")
            continue
        bad = status in BAD_SUBSYSTEM_STATES
        unknown = status in UNKNOWN_SUBSYSTEM_STATES
        blocks = bool(item.get("blocks_operations"))
        metrics[f"subsystems.{component}.bad"] = int(bad or blocks)
        bad_count += int(bad or blocks)
        blocking_count += int(blocks)
        unknown_count += int(unknown)
    metrics["subsystems.bad_count"] = bad_count
    metrics["subsystems.blocking_count"] = blocking_count
    metrics["subsystems.unknown_count"] = unknown_count
    if unknown_count and unverified is not None:
        unverified.append(
            {
                "resource": "health",
                "endpoint": "/api/settings/health",
                "fields": "九子系统实时观测",
                "code": "UNKNOWN_SUBSYSTEM_STATE",
                "reason": (
                    f"{unknown_count} 个子系统仍为 UNKNOWN/UNVERIFIED；"
                    "未以 HEALTHY 替代。"
                ),
            }
        )
    if overall_status in {"HEALTHY", "DEGRADED"}:
        metrics["health.overall_matches_subsystems"] = int(
            (bad_count == 0 and overall_status == "HEALTHY")
            or (bad_count > 0 and overall_status == "DEGRADED")
        )


def health_pair_failures(before: Any, after: Any) -> list[str]:
    """Validate release health without converting an unverified observation into HEALTHY."""
    failures: list[str] = []
    parsed: list[tuple[str, dict[str, Any], dict[str, int], list[dict[str, Any]]]] = []
    for label, body in (("before", before), ("after", after)):
        metrics: dict[str, int] = {}
        local_failures: list[str] = []
        unverified: list[dict[str, Any]] = []
        _extract_health(body, metrics, local_failures, unverified=unverified)
        failures.extend(f"{label} {item}" for item in local_failures)
        parsed.append(
            (
                label,
                _health_observation(body),
                metrics,
                unverified,
            )
        )
    if failures:
        return failures

    before_observation = parsed[0][1]
    after_observation = parsed[1][1]
    if not before_observation["verified"] or not after_observation["verified"]:
        failures.append(
            "health: UNKNOWN/UNVERIFIED cold-cache observation cannot pass the "
            "release gate; a real administrator probe is required "
            f"(before={before_observation['status'] or 'UNKNOWN'}/"
            f"{before_observation['verification_state'] or 'UNVERIFIED'}, "
            f"after={after_observation['status'] or 'UNKNOWN'}/"
            f"{after_observation['verification_state'] or 'UNVERIFIED'})"
        )
        return failures

    before_bad = int(parsed[0][2].get("subsystems.bad_count") or 0)
    after_bad = int(parsed[1][2].get("subsystems.bad_count") or 0)
    before_unknown = int(parsed[0][2].get("subsystems.unknown_count") or 0)
    after_unknown = int(parsed[1][2].get("subsystems.unknown_count") or 0)
    if before_unknown or after_unknown:
        failures.append(
            "health: UNKNOWN/UNVERIFIED subsystem observations cannot pass "
            f"the release gate (before={before_unknown}, after={after_unknown})"
        )
        return failures
    if after_bad > before_bad:
        failures.append(
            "health: degraded/stale subsystems increased "
            f"{before_bad} -> {after_bad}"
        )
    expected_overall = "HEALTHY" if after_bad == 0 else "DEGRADED"
    actual_overall = str(after_observation["status"])
    if actual_overall != expected_overall:
        failures.append(
            "health: overall status does not match the verified subsystem state "
            f"(expected {expected_overall}, got {actual_overall})"
        )
    return failures


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_git_ancestor(
    repo_root: Path,
    ancestor: str,
    descendant: str,
) -> bool:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root.resolve()),
            "merge-base",
            "--is-ancestor",
            ancestor,
            descendant,
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    return result.returncode == 0


def _resolve_git_commit(repo_root: Path, revision: str) -> str | None:
    """Resolve a revision to a real commit object, or None when it does not exist."""
    candidate = str(revision or "").strip()
    if not candidate:
        return None
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root.resolve()),
            "rev-parse",
            "--verify",
            f"{candidate}^{{commit}}",
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        return None
    resolved = result.stdout.strip().lower()
    return resolved if re.fullmatch(r"[0-9a-f]{40,64}", resolved) else None


def _integer_count_sum(
    value: Any,
    *,
    label: str,
    failures: list[str],
    uppercase: bool = True,
) -> tuple[dict[str, int], int | None]:
    if not isinstance(value, dict):
        failures.append(f"QP-034: {label} must be an object")
        return {}, None
    normalized: dict[str, int] = {}
    for raw_key, raw_count in value.items():
        count = _integer(raw_count)
        key = str(raw_key).strip()
        if uppercase:
            key = key.upper()
        if not key or count is None or count < 0:
            failures.append(
                f"QP-034: {label}.{raw_key} must be a non-negative integer"
            )
            continue
        if key in normalized:
            failures.append(
                f"QP-034: {label}.{raw_key} duplicates normalized key {key!r}"
            )
            continue
        normalized[key] = count
    return normalized, sum(normalized.values())


def _section_integer(
    section: dict[str, Any],
    key: str,
    *,
    label: str,
    failures: list[str],
    minimum: int = 0,
) -> int:
    value = _integer(section.get(key))
    if value is None or value < minimum:
        failures.append(
            f"QP-034: {label}.{key} must be an integer >= {minimum}"
        )
        return 0
    return value


def _errors_empty(section: dict[str, Any]) -> bool:
    errors = section.get("errors")
    return isinstance(errors, list) and not errors


def _source_authorizations_complete(
    value: Any,
    *,
    expected_count: int,
    label: str,
    failures: list[str],
) -> bool:
    counts, total = _integer_count_sum(value, label=label, failures=failures)
    return bool(
        total == expected_count
        and expected_count > 0
        and set(counts) == {"AUTHORIZED"}
        and counts.get("AUTHORIZED") == expected_count
    )


def _qp034_approval_record_failures(
    approval_path: Path | None,
    *,
    evidence_path: Path | None,
    expected_commit: str,
    expected_source_digest: str,
) -> tuple[list[str], bool]:
    failures: list[str] = []
    if approval_path is None:
        return ["QP-034: structured approval record is missing"], False
    try:
        payload = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return [
            "QP-034: approval record is not valid JSON: "
            f"{type(exc).__name__}: {exc}"
        ], False
    if not isinstance(payload, dict):
        return ["QP-034: approval record must be a JSON object"], False
    required_text = ("approver", "release_commit", "source_digest")
    for field in required_text:
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip():
            failures.append(
                f"QP-034: approval.{field} must be a non-empty string"
            )
    if payload.get("task") != "QP-034" or payload.get("approved") is not True:
        failures.append(
            "QP-034: approval must declare task=QP-034 and approved=true"
        )
    if _parse_utc(payload.get("approved_at_utc")) is None:
        failures.append(
            "QP-034: approval.approved_at_utc must be a timezone-aware ISO timestamp"
        )
    approved_commit = str(payload.get("release_commit") or "").strip().lower()
    if approved_commit != expected_commit:
        failures.append(
            "QP-034: approval.release_commit does not match the audited commit"
        )
    approved_digest = str(payload.get("source_digest") or "").strip().lower()
    if approved_digest != expected_source_digest:
        failures.append(
            "QP-034: approval.source_digest does not match the audited source"
        )
    approved_evidence_sha256 = str(
        payload.get("evidence_sha256") or ""
    ).strip().lower()
    actual_evidence_sha256 = (
        _sha256_file(evidence_path)
        if evidence_path is not None and evidence_path.is_file()
        else ""
    )
    if (
        not re.fullmatch(r"[0-9a-f]{64}", approved_evidence_sha256)
        or approved_evidence_sha256 != actual_evidence_sha256
    ):
        failures.append(
            "QP-034: approval.evidence_sha256 does not match audit-summary.json"
        )
    scope = payload.get("scope")
    if (
        not isinstance(scope, list)
        or not all(isinstance(item, str) for item in scope)
        or set(scope) != QP034_APPROVAL_SCOPE
    ):
        failures.append(
            "QP-034: approval.scope must name every required QP-034 evidence section"
        )
    return failures, not failures


def _git_tracked_paths(repo_root: Path) -> set[str]:
    result = subprocess.run(
        ["git", "-C", str(repo_root.resolve()), "ls-files", "-z"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError(
            "git ls-files failed for the QP-034 evidence repository"
        )
    return {
        item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0")
        if item
    }


def _git_paths_dirty(repo_root: Path, paths: Iterable[str]) -> bool:
    path_list = [str(path) for path in paths]
    if not path_list:
        return True
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root.resolve()),
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            *path_list,
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    return result.returncode != 0 or bool(result.stdout.strip())


def _qp034_evidence_tree_failures(
    evidence_path: Path | None,
    repo_root: Path | None,
) -> tuple[list[str], Path | None, Path | None, dict[str, bool]]:
    """Validate Git tracking and the fixed SHA-256 manifest for all evidence files."""
    failures: list[str] = []
    checks = {
        "evidence_files_tracked": False,
        "evidence_tree_clean": False,
        "approval_record_present": False,
        "sha256_manifest_complete": False,
        "sha256_manifest_matches": False,
    }
    if evidence_path is None or repo_root is None:
        failures.append(
            "QP-034: evidence integrity requires both evidence_path and repo_root"
        )
        return failures, None, None, checks

    evidence_root = evidence_path.parent.resolve()
    root = repo_root.resolve()
    if not evidence_root.is_dir():
        failures.append(
            f"QP-034: evidence directory does not exist: {evidence_root}"
        )
        return failures, evidence_root, None, checks
    try:
        evidence_root.relative_to(root)
    except ValueError:
        failures.append("QP-034: evidence directory is outside the repository")
        return failures, evidence_root, None, checks

    actual_paths = sorted(
        path
        for path in evidence_root.rglob("*")
        if path.is_file()
    )
    actual_relative = {
        path.relative_to(root).as_posix() for path in actual_paths
    }
    actual_evidence_relative = {
        path.relative_to(evidence_root).as_posix() for path in actual_paths
    }
    try:
        tracked_paths = _git_tracked_paths(root)
    except ValueError as exc:
        failures.append(f"QP-034: {exc}")
        tracked_paths = set()
    untracked = sorted(actual_relative - tracked_paths)
    if untracked:
        failures.append(
            "QP-034: evidence files are not tracked by Git: "
            + ", ".join(untracked)
        )
    else:
        checks["evidence_files_tracked"] = True
    evidence_relative = evidence_root.relative_to(root).as_posix()
    if _git_paths_dirty(root, [evidence_relative]):
        failures.append(
            "QP-034: evidence tree has uncommitted tracked changes"
        )
    else:
        checks["evidence_tree_clean"] = True

    approval_record = next(
        (
            evidence_root / name
            for name in QP034_APPROVAL_RECORD_NAMES
            if (evidence_root / name).is_file()
        ),
        None,
    )
    if approval_record is not None:
        if approval_record.stat().st_size <= 0:
            failures.append("QP-034: fixed approval record is empty")
        else:
            checks["approval_record_present"] = True

    manifest_path = evidence_root / QP034_SHA256SUMS_NAME
    if not manifest_path.is_file():
        failures.append("QP-034: SHA256SUMS is missing")
        return failures, evidence_root, approval_record, checks
    try:
        manifest_lines = manifest_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        failures.append(f"QP-034: SHA256SUMS cannot be read: {exc}")
        return failures, evidence_root, approval_record, checks

    manifest: dict[str, str] = {}
    for line_number, raw_line in enumerate(manifest_lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+(.+)", line)
        if match is None:
            failures.append(
                f"QP-034: SHA256SUMS:{line_number}: malformed entry"
            )
            continue
        digest, relative = match.groups()
        if relative.startswith("/") or ".." in Path(relative).parts:
            failures.append(
                f"QP-034: SHA256SUMS:{line_number}: unsafe evidence path"
            )
            continue
        if relative in manifest:
            failures.append(
                f"QP-034: SHA256SUMS:{line_number}: duplicate path {relative}"
            )
            continue
        manifest[relative] = digest.lower()

    manifest_relative_name = QP034_SHA256SUMS_NAME
    covered_relative = {
        relative
        for relative in actual_evidence_relative
        if relative != manifest_relative_name
    }
    missing_entries = sorted(covered_relative - set(manifest))
    extra_entries = sorted(set(manifest) - covered_relative)
    if missing_entries:
        failures.append(
            "QP-034: SHA256SUMS does not cover: " + ", ".join(missing_entries)
        )
    if extra_entries:
        failures.append(
            "QP-034: SHA256SUMS contains stale or unknown entries: "
            + ", ".join(extra_entries)
        )
    if not missing_entries and not extra_entries:
        checks["sha256_manifest_complete"] = True
    digest_mismatches = 0
    for relative, expected_digest in sorted(manifest.items()):
        path = evidence_root / relative
        if not path.is_file():
            failures.append(
                f"QP-034: SHA256SUMS entry does not exist: {relative}"
            )
            continue
        try:
            path.resolve().relative_to(evidence_root.resolve())
        except ValueError:
            failures.append(
                f"QP-034: SHA256SUMS entry escapes the evidence directory: {relative}"
            )
            continue
        actual_digest = _sha256_file(path)
        if actual_digest != expected_digest:
            failures.append(f"QP-034: SHA256SUMS mismatch: {relative}")
            digest_mismatches += 1
    if not digest_mismatches and checks["sha256_manifest_complete"]:
        checks["sha256_manifest_matches"] = True
    return failures, evidence_root, approval_record, checks


def evaluate_qp034_evidence(
    payload: dict[str, Any],
    *,
    evidence_path: Path | None = None,
    repo_root: Path | None = None,
    release_commit: str | None = None,
    source_digest: str | None = None,
) -> dict[str, Any]:
    """Fail closed unless bound authorization, volume units and 4h acceptance pass."""
    failures: list[str] = []
    integrity_failures, evidence_root, approval_record, integrity_checks = (
        _qp034_evidence_tree_failures(evidence_path, repo_root)
    )
    failures.extend(integrity_failures)
    preliminary_fields_clear = all(
        payload.get(field) is None or payload.get(field) is False
        for field in (
            "preliminary",
            "preliminary_binding",
            "regeneration_required_after_commit",
        )
    )
    normalized_commit = str(release_commit or "").strip().lower()
    commit_format_valid = (
        len(normalized_commit) >= 7
        and len(normalized_commit) <= 64
        and all(character in "0123456789abcdef" for character in normalized_commit)
    )
    if not commit_format_valid:
        failures.append(
            "QP-034: release_commit must be a 7-64 character hexadecimal git commit"
        )
    resolved_commit = (
        _resolve_git_commit(repo_root, normalized_commit)
        if repo_root is not None and commit_format_valid
        else None
    )
    commit_valid = bool(commit_format_valid and resolved_commit)
    if commit_format_valid and resolved_commit is None:
        failures.append(
            "QP-034: release_commit does not resolve to a real Git commit object"
        )
    if resolved_commit is not None:
        normalized_commit = resolved_commit
    current_head = (
        _resolve_git_commit(repo_root, "HEAD")
        if repo_root is not None
        else None
    )
    release_commit_matches_head = bool(
        resolved_commit is not None
        and current_head is not None
        and resolved_commit == current_head
    )
    if repo_root is not None and not release_commit_matches_head:
        failures.append(
            "QP-034: release_commit must equal the checked-out Git HEAD"
        )
    normalized_source_digest = str(source_digest or "").strip().lower()
    source_digest_valid = bool(
        re.fullmatch(r"[0-9a-f]{64}", normalized_source_digest)
    )
    if not source_digest_valid:
        failures.append(
            "QP-034: source_digest must be a 64-character SHA-256 hex digest"
        )
    computed_source_digest: str | None = None
    if repo_root is None:
        failures.append(
            "QP-034: repository root is required to recompute the source digest"
        )
    elif resolved_commit is None:
        failures.append(
            "QP-034: cannot recompute the source digest without a real release commit"
        )
    else:
        try:
            computed_source_digest = source_digest_from_git_commit(
                repo_root,
                resolved_commit,
            )
        except (OSError, ValueError) as exc:
            failures.append(
                "QP-034: cannot recompute the source digest: "
                f"{type(exc).__name__}: {exc}"
            )
    source_digest_matches_worktree = bool(
        source_digest_valid
        and computed_source_digest is not None
        and computed_source_digest == normalized_source_digest
    )
    if computed_source_digest is not None and not source_digest_matches_worktree:
        failures.append(
            "QP-034: source_digest does not match the declared source files"
        )

    binding = payload.get("binding")
    if not isinstance(binding, dict):
        failures.append(
            "QP-034: evidence is missing its machine-readable commit binding"
        )
        binding = {}
    else:
        if binding.get("task") != "QP-034":
            failures.append("QP-034: evidence binding task is not QP-034")
        if binding.get("schema_version") != QP034_BINDING_SCHEMA_VERSION:
            failures.append(
                "QP-034: evidence binding has an unsupported schema version"
            )
        binding_commit = str(binding.get("release_commit") or "").strip().lower()
        binding_commit_valid = bool(
            re.fullmatch(r"[0-9a-f]{7,64}", binding_commit)
        )
        binding_commit_is_ancestor = bool(
            commit_valid
            and binding_commit_valid
            and repo_root is not None
            and _is_git_ancestor(
                repo_root,
                binding_commit,
                normalized_commit,
            )
        )
        if (
            not commit_valid
            or not binding_commit_valid
            or not (
                binding_commit == normalized_commit
                or binding_commit_is_ancestor
            )
        ):
            failures.append(
                "QP-034: evidence release_commit is neither the current "
                "release commit nor one of its ancestors"
            )
        binding_digest = str(binding.get("source_digest") or "").strip().lower()
        if (
            not source_digest_matches_worktree
            or binding_digest != normalized_source_digest
        ):
            failures.append(
                "QP-034: evidence source_digest does not match the current "
                "release source"
            )
        if binding.get("source_paths") != list(QP034_SOURCE_PATHS):
            failures.append(
                "QP-034: evidence source_paths do not match the audited source set"
            )
        if binding.get("source_files_clean") is not True:
            failures.append(
                "QP-034: evidence was generated from a dirty audit source tree"
            )
        if not all(
            binding.get(field) is None or binding.get(field) is False
            for field in ("preliminary", "regeneration_required_after_commit")
        ):
            failures.append(
                "QP-034: evidence binding is still preliminary or requires "
                "regeneration after the commit"
            )
        if _parse_utc(binding.get("generated_at_utc")) is None:
            failures.append(
                "QP-034: evidence binding generated_at_utc is not a "
                "timezone-aware ISO timestamp"
            )
    binding_preliminary_fields_clear = all(
        binding.get(field) is None or binding.get(field) is False
        for field in ("preliminary", "regeneration_required_after_commit")
    )
    approval_record_valid = False
    if approval_record is not None:
        approval_failures, approval_record_valid = (
            _qp034_approval_record_failures(
                approval_record,
                evidence_path=evidence_path,
                expected_commit=str(
                    binding.get("release_commit") or ""
                ).strip().lower(),
                expected_source_digest=normalized_source_digest,
            )
        )
        failures.extend(approval_failures)
    audited_source_tree_clean = bool(
        repo_root is not None
        and not _git_paths_dirty(repo_root, QP034_SOURCE_PATHS)
    )
    if not audited_source_tree_clean:
        failures.append(
            "QP-034: audited source files have uncommitted worktree changes"
        )

    generated_at = _parse_utc(payload.get("generated_at_utc"))
    if generated_at is None:
        failures.append(
            "QP-034: evidence generated_at_utc must be a timezone-aware ISO timestamp"
        )
    results = payload.get("results")
    if not isinstance(results, dict):
        failures.append("QP-034: evidence has no results object")
        results = {}
    daily = results.get("daily_matrix")
    if not isinstance(daily, dict):
        failures.append("QP-034: daily_matrix evidence is missing")
        daily = {}
    volume_units = results.get("volume_units")
    if not isinstance(volume_units, dict):
        failures.append("QP-034: volume_units evidence is missing")
        volume_units = {}
    adjustments = results.get("adjustments")
    if not isinstance(adjustments, dict):
        failures.append("QP-034: adjustments evidence is missing")
        adjustments = {}
    four_hour = results.get("four_hour")
    if not isinstance(four_hour, dict):
        failures.append("QP-034: four_hour evidence is missing")
        four_hour = {}
    backtest_rejections = results.get("backtest_rejections")
    if not isinstance(backtest_rejections, dict):
        failures.append("QP-034: backtest_rejections evidence is missing")
        backtest_rejections = {}
    market_clocks = results.get("market_clocks")
    if not isinstance(market_clocks, dict):
        failures.append("QP-034: market_clocks evidence is missing")
        market_clocks = {}
    acceptance_boundary = payload.get("acceptance_boundary")
    if not isinstance(acceptance_boundary, dict):
        failures.append("QP-034: acceptance_boundary evidence is missing")
        acceptance_boundary = {}
    required_sections = (
        daily,
        volume_units,
        adjustments,
        four_hour,
        backtest_rejections,
        market_clocks,
    )
    evidence_sections_present = all(isinstance(section, dict) and section for section in required_sections)

    target_days = _integer(daily.get("target_days"))
    selected_symbols = _integer(daily.get("selected_symbols"))
    if target_days is None or target_days < 0:
        failures.append(
            "QP-034: daily_matrix.target_days must be a non-negative integer"
        )
        target_days = 0
    if selected_symbols is None or selected_symbols < 0:
        failures.append(
            "QP-034: daily_matrix.selected_symbols must be a non-negative integer"
        )
        selected_symbols = 0
    authorization, total_authorization_rows = _integer_count_sum(
        daily.get("rows_by_source_authorization"),
        label="daily_matrix.rows_by_source_authorization",
        failures=failures,
    )
    authorized_rows = authorization.get("AUTHORIZED", 0)
    prohibited_rows = authorization.get("PROHIBITED", 0)
    unverified_rows = authorization.get("NOT_VERIFIED", 0)
    volume_verification, total_volume_verification = _integer_count_sum(
        daily.get("volume_unit_verification_counts"),
        label="daily_matrix.volume_unit_verification_counts",
        failures=failures,
    )
    volume_verified = _integer(daily.get("volume_unit_verified_rows"))
    volume_unverified = _integer(daily.get("volume_unit_unverified_rows"))
    volume_quarantined = _integer(daily.get("volume_unit_quarantined_rows"))
    shape_pass = _integer(daily.get("ohlcv_shape_pass_rows"))
    shape_fail = _integer(daily.get("ohlcv_shape_fail_rows"))
    strict_rejection_count = _section_integer(
        daily,
        "strict_validation_rejection_count",
        label="daily_matrix",
        failures=failures,
    )
    strict_rejection_codes = daily.get("strict_validation_rejection_codes")
    rows_by_market, total_market_rows = _integer_count_sum(
        daily.get("rows_by_market"),
        label="daily_matrix.rows_by_market",
        failures=failures,
        uppercase=False,
    )

    volume_case_count = _section_integer(
        volume_units,
        "case_count",
        label="volume_units",
        failures=failures,
        minimum=4,
    )
    volume_direct_verification_count = _section_integer(
        volume_units,
        "direct_verification_count",
        label="volume_units",
        failures=failures,
        minimum=volume_case_count,
    )
    volume_status_counts, volume_status_total = _integer_count_sum(
        volume_units.get("status_counts"),
        label="volume_units.status_counts",
        failures=failures,
    )
    volume_source_authorized = _source_authorizations_complete(
        volume_units.get("source_authorization_counts"),
        expected_count=volume_case_count,
        label="volume_units.source_authorization_counts",
        failures=failures,
    )
    volume_unit_classes = volume_units.get("unit_classes_observed")
    volume_unit_classes_valid = bool(
        isinstance(volume_unit_classes, list)
        and len(volume_unit_classes) >= 3
        and len(
            {
                str(item).strip()
                for item in volume_unit_classes
                if isinstance(item, str) and str(item).strip()
            }
        )
        == len(volume_unit_classes)
    )

    adjustment_case_count = _section_integer(
        adjustments,
        "case_count",
        label="adjustments",
        failures=failures,
        minimum=3,
    )
    adjustment_status_counts, adjustment_status_total = _integer_count_sum(
        adjustments.get("status_counts"),
        label="adjustments.status_counts",
        failures=failures,
    )
    adjustment_source_authorized = _source_authorizations_complete(
        adjustments.get("source_authorization_counts"),
        expected_count=adjustment_case_count,
        label="adjustments.source_authorization_counts",
        failures=failures,
    )
    adjustment_categories = adjustments.get("category_results")
    adjustment_categories_complete = bool(
        isinstance(adjustment_categories, dict)
        and set(adjustment_categories)
        == {"split", "dividend", "etf_share_conversion"}
        and all(adjustment_categories.get(key) is True for key in adjustment_categories)
    )

    market_clock_scenarios = _section_integer(
        market_clocks,
        "scenario_count",
        label="market_clocks",
        failures=failures,
        minimum=10,
    )
    market_clock_passed = _section_integer(
        market_clocks,
        "passed_count",
        label="market_clocks",
        failures=failures,
        minimum=market_clock_scenarios,
    )
    market_clock_failed = _section_integer(
        market_clocks,
        "failed_count",
        label="market_clocks",
        failures=failures,
    )

    rejection_case_count = _section_integer(
        backtest_rejections,
        "case_count",
        label="backtest_rejections",
        failures=failures,
        minimum=6,
    )
    rejection_rejected_count = _section_integer(
        backtest_rejections,
        "rejected_case_count",
        label="backtest_rejections",
        failures=failures,
        minimum=5,
    )
    rejection_cases = backtest_rejections.get("cases")
    rejection_case_passed = 0
    rejection_case_rejected = 0
    rejection_case_entries_valid = True
    if isinstance(rejection_cases, list):
        for case in rejection_cases:
            if not isinstance(case, dict):
                rejection_case_entries_valid = False
                continue
            passed = case.get("passed")
            codes = case.get("rejection_codes")
            name = case.get("case")
            if (
                not isinstance(passed, bool)
                or not isinstance(codes, list)
                or not all(isinstance(code, str) and code.strip() for code in codes)
                or not isinstance(name, str)
                or not name.strip()
            ):
                rejection_case_entries_valid = False
                continue
            if passed:
                rejection_case_passed += 1
                if codes:
                    rejection_case_entries_valid = False
            else:
                rejection_case_rejected += 1
                if not codes:
                    rejection_case_entries_valid = False
    rejection_cases_valid = bool(
        isinstance(rejection_cases, list)
        and len(rejection_cases) == rejection_case_count
        and rejection_case_entries_valid
        and rejection_case_passed >= 1
        and rejection_case_rejected == rejection_rejected_count
    )

    four_hour_technical = four_hour.get("technical_results")
    if not isinstance(four_hour_technical, dict):
        failures.append(
            "QP-034: four_hour.technical_results must be an object"
        )
        four_hour_technical = {}
    four_hour_market_keys = set(four_hour_technical)
    missing_four_hour_markets = sorted(
        QP034_REQUIRED_MARKETS - four_hour_market_keys
    )
    unexpected_four_hour_markets = sorted(
        four_hour_market_keys - QP034_REQUIRED_MARKETS
    )
    four_hour_bad_markets: list[str] = []
    four_hour_counts: dict[str, tuple[int, int]] = {}
    for market in sorted(QP034_REQUIRED_MARKETS):
        item = four_hour_technical.get(market)
        if not isinstance(item, dict):
            four_hour_bad_markets.append(market)
            continue
        aggregated = _integer(item.get("aggregated_bars"))
        input_bars = _integer(item.get("input_bars"))
        if (
            str(item.get("status") or "").upper() != "OK"
            or str(item.get("source_authorization") or "").upper()
            != "AUTHORIZED"
            or aggregated is None
            or aggregated < QP034_MIN_4H_BARS_PER_MARKET
            or input_bars is None
            or input_bars
            < aggregated * QP034_MIN_4H_INPUT_BARS_PER_AGGREGATED
        ):
            four_hour_bad_markets.append(market)
            continue
        four_hour_counts[market] = (aggregated, input_bars)

    four_hour_samples = four_hour.get("samples")
    four_hour_sample_markets: dict[str, dict[str, Any]] = {}
    four_hour_sample_market_counts: dict[str, int] = {}
    if isinstance(four_hour_samples, list):
        for sample in four_hour_samples:
            if not isinstance(sample, dict):
                continue
            market = str(sample.get("market") or "")
            if market in QP034_REQUIRED_MARKETS:
                four_hour_sample_market_counts[market] = (
                    four_hour_sample_market_counts.get(market, 0) + 1
                )
                four_hour_sample_markets[market] = sample
    four_hour_samples_complete = bool(
        isinstance(four_hour_samples, list)
        and len(four_hour_samples) == len(QP034_REQUIRED_MARKETS)
        and set(four_hour_sample_markets) == QP034_REQUIRED_MARKETS
        and all(
            count == 1 for count in four_hour_sample_market_counts.values()
        )
        and all(
            str(sample.get("status") or "").upper() == "OK"
            and str(sample.get("source_authorization") or "").upper()
            == "AUTHORIZED"
            and sample.get("acceptance_status")
            == "TECHNICAL_PASS_SOURCE_AUTHORIZED"
            and (_integer(sample.get("aggregated_bars")) or 0)
            >= QP034_MIN_4H_BARS_PER_MARKET
            and (_integer(sample.get("input_bars")) or 0)
            >= (
                (_integer(sample.get("aggregated_bars")) or 0)
                * QP034_MIN_4H_INPUT_BARS_PER_AGGREGATED
            )
            and four_hour_counts.get(market)
            == (
                _integer(sample.get("aggregated_bars")) or 0,
                _integer(sample.get("input_bars")) or 0,
            )
            for market, sample in four_hour_sample_markets.items()
        )
    )

    checks = {
        "evidence_schema": payload.get("schema_version")
        == QP034_EVIDENCE_SCHEMA_VERSION,
        "evidence_task": payload.get("task") == "QP-034",
        "evidence_sections_present": evidence_sections_present,
        "binding_task": binding.get("task") == "QP-034",
        "release_commit_binding": bool(
            commit_valid
            and release_commit_matches_head
            and isinstance(payload.get("binding"), dict)
            and bool(
                re.fullmatch(
                    r"[0-9a-f]{7,64}",
                    str(binding.get("release_commit") or "").strip().lower(),
                )
            )
            and (
                str(binding.get("release_commit") or "").strip().lower()
                == normalized_commit
                or (
                    repo_root is not None
                    and _is_git_ancestor(
                        repo_root,
                        str(binding.get("release_commit") or "")
                        .strip()
                        .lower(),
                        normalized_commit,
                    )
                )
            )
        ),
        "source_digest_binding": bool(
            source_digest_matches_worktree
            and isinstance(payload.get("binding"), dict)
            and str(binding.get("source_digest") or "").strip().lower()
            == normalized_source_digest
        ),
        "source_tree_clean": binding.get("source_files_clean") is True,
        "audited_source_tree_clean": audited_source_tree_clean,
        "preliminary_flags_clear": bool(
            preliminary_fields_clear and binding_preliminary_fields_clear
        ),
        "evidence_files_tracked": integrity_checks["evidence_files_tracked"],
        "evidence_tree_clean": integrity_checks["evidence_tree_clean"],
        "sha256_manifest": bool(
            integrity_checks["sha256_manifest_complete"]
            and integrity_checks["sha256_manifest_matches"]
        ),
        "approval_record_present": integrity_checks["approval_record_present"],
        "approval_record_valid": approval_record_valid,
        "selected_symbols_minimum": selected_symbols >= 30,
        "target_days_minimum": target_days >= QP034_MIN_AUTHORIZED_ROWS,
        "minimum_requirement_pass": daily.get("minimum_requirement_pass") is True,
        "authorized_rows_minimum": authorized_rows >= QP034_MIN_AUTHORIZED_ROWS,
        "no_prohibited_rows": prohibited_rows == 0,
        "no_not_verified_rows": unverified_rows == 0,
        "authorization_covers_rows": bool(
            total_authorization_rows == target_days
            and target_days >= QP034_MIN_AUTHORIZED_ROWS
            and authorized_rows == total_authorization_rows
        ),
        "four_market_rows_present": bool(
            QP034_REQUIRED_MARKETS.issubset(rows_by_market)
            and all(rows_by_market.get(market, 0) > 0 for market in QP034_REQUIRED_MARKETS)
            and total_market_rows == target_days
        ),
        "ohlcv_shape_matrix": bool(
            daily.get("ohlcv_matrix_pass") is True
            and strict_rejection_count == 0
            and isinstance(strict_rejection_codes, list)
            and not strict_rejection_codes
        ),
        "ohlcv_rows_complete": bool(
            shape_pass == target_days and shape_fail == 0
        ),
        "volume_unit_matrix": daily.get("volume_unit_matrix_pass") is True,
        "no_unverified_volume_rows": volume_unverified == 0,
        "no_quarantined_volume_rows": volume_quarantined == 0,
        "volume_rows_complete": volume_verified == target_days,
        "volume_verification_covers_rows": bool(
            total_volume_verification == target_days
            and volume_verification.get(
                "VERIFIED_BY_RAW_PROVIDER_VOLUME", 0
            )
            == target_days
        ),
        "daily_formal_acceptance": daily.get("formal_acceptance") == "PASS",
        "volume_units_status": volume_units.get("status") == "PASS",
        "volume_units_technical_pass": bool(
            volume_units.get("acceptance_status")
            == "TECHNICAL_PASS_SOURCE_AUTHORIZED"
            and volume_case_count >= 4
            and volume_direct_verification_count == volume_case_count
            and volume_status_counts.get("PASS") == volume_case_count
            and volume_status_total == volume_case_count
            and volume_unit_classes_valid
            and volume_source_authorized
            and _errors_empty(volume_units)
        ),
        "adjustments_status": adjustments.get("status") == "PASS",
        "adjustments_technical_pass": bool(
            adjustments.get("acceptance_status")
            == "TECHNICAL_PASS_SOURCE_AUTHORIZED"
            and adjustment_case_count >= 3
            and adjustment_status_counts.get("PASS") == adjustment_case_count
            and adjustment_status_total == adjustment_case_count
            and adjustment_source_authorized
            and adjustment_categories_complete
            and _errors_empty(adjustments)
        ),
        "market_clocks_complete": bool(
            market_clocks.get("status") == "PASS"
            and market_clock_scenarios >= 10
            and market_clock_passed == market_clock_scenarios
            and market_clock_failed == 0
        ),
        "backtest_rejections_complete": bool(
            backtest_rejections.get("status") == "PASS"
            and backtest_rejections.get("control_passed") is True
            and rejection_case_count >= 6
            and rejection_rejected_count >= 5
            and rejection_cases_valid
        ),
        "four_hour_status": four_hour.get("status") == "OK",
        "four_hour_four_market_rows_present": (
            four_hour.get("four_market_rows_present") is True
        ),
        "four_hour_markets_complete": bool(
            not missing_four_hour_markets
            and not unexpected_four_hour_markets
            and not four_hour_bad_markets
        ),
        "four_hour_samples_complete": four_hour_samples_complete,
        "four_hour_errors_empty": _errors_empty(four_hour),
        "four_hour_formal_acceptance": four_hour.get("formal_acceptance")
        == "PASS",
        "acceptance_boundary": acceptance_boundary.get(
            "formal_qp034_acceptance"
        )
        == "PASS",
    }
    check_messages = {
        "evidence_schema": (
            f"evidence schema_version={payload.get('schema_version')!r}, "
            f"expected {QP034_EVIDENCE_SCHEMA_VERSION}"
        ),
        "evidence_task": (
            f"evidence task={payload.get('task')!r}, expected 'QP-034'"
        ),
        "evidence_sections_present": (
            "daily_matrix, volume_units, adjustments, four_hour, "
            "backtest_rejections and market_clocks must all be present"
        ),
        "binding_task": (
            f"evidence binding task={binding.get('task')!r}, expected 'QP-034'"
        ),
        "release_commit_binding": (
            "evidence release_commit must equal the release commit or be one "
            "of its ancestors"
        ),
        "source_digest_binding": (
            "evidence source_digest must equal the release source digest"
        ),
        "source_tree_clean": "source_files_clean must be true",
        "audited_source_tree_clean": (
            "the audited source files must be clean in the current worktree"
        ),
        "preliminary_flags_clear": (
            "top-level/binding preliminary and "
            "regeneration_required_after_commit must be false or absent"
        ),
        "evidence_files_tracked": (
            "all files in the QP-034 evidence directory must be tracked by Git"
        ),
        "evidence_tree_clean": (
            "all tracked QP-034 evidence files must be clean in the worktree"
        ),
        "sha256_manifest": (
            "SHA256SUMS must cover every evidence file and match byte-for-byte"
        ),
        "approval_record_present": (
            "a fixed, non-empty QP-034 approval record must exist"
        ),
        "approval_record_valid": (
            "the approval record must identify the approver, audit commit, "
            "source digest and every QP-034 evidence section"
        ),
        "selected_symbols_minimum": (
            f"selected_symbols={selected_symbols} < 30"
        ),
        "target_days_minimum": (
            f"target_days={target_days} < {QP034_MIN_AUTHORIZED_ROWS}"
        ),
        "minimum_requirement_pass": "minimum_requirement_pass must be true",
        "authorized_rows_minimum": (
            f"authorized_rows={authorized_rows} < {QP034_MIN_AUTHORIZED_ROWS}"
        ),
        "no_prohibited_rows": f"prohibited_rows={prohibited_rows}, expected 0",
        "no_not_verified_rows": (
            f"not_verified_rows={unverified_rows}, expected 0"
        ),
        "authorization_covers_rows": (
            f"authorized_rows={authorized_rows}, "
            f"total_authorization_rows={total_authorization_rows}, "
            f"target_days={target_days}"
        ),
        "four_market_rows_present": (
            "four markets must each contain rows and sum to target_days "
            f"(rows_by_market={rows_by_market}, target_days={target_days})"
        ),
        "ohlcv_shape_matrix": (
            "ohlcv_matrix_pass must be true with an empty strict validation "
            "rejection list"
        ),
        "ohlcv_rows_complete": (
            f"ohlcv_shape_pass_rows={shape_pass}, "
            f"ohlcv_shape_fail_rows={shape_fail}, target_days={target_days}"
        ),
        "volume_unit_matrix": "volume_unit_matrix_pass must be true",
        "no_unverified_volume_rows": (
            f"volume_unit_unverified_rows={volume_unverified}, expected 0"
        ),
        "no_quarantined_volume_rows": (
            f"volume_unit_quarantined_rows={volume_quarantined}, expected 0"
        ),
        "volume_rows_complete": (
            f"volume_unit_verified_rows={volume_verified}, "
            f"target_days={target_days}"
        ),
        "volume_verification_covers_rows": (
            f"volume_unit_verification_counts={volume_verification}, "
            f"target_days={target_days}"
        ),
        "daily_formal_acceptance": (
            f"daily formal_acceptance={daily.get('formal_acceptance')!r}, "
            "expected 'PASS'"
        ),
        "volume_units_status": "volume_units.status must be 'PASS'",
        "volume_units_technical_pass": (
            "volume_units must contain at least four direct, authorized "
            "verification cases across at least three distinct unit classes, "
            "exact TECHNICAL_PASS_SOURCE_AUTHORIZED acceptance and no errors"
        ),
        "adjustments_status": "adjustments.status must be 'PASS'",
        "adjustments_technical_pass": (
            "adjustments must pass split, dividend and ETF share conversion "
            "cases from authorized sources with no errors"
        ),
        "market_clocks_complete": (
            "market_clocks must pass at least ten scenarios with zero failures"
        ),
        "backtest_rejections_complete": (
            "backtest_rejections must include a valid control and at least "
            "five rejected invalid cases"
        ),
        "four_hour_status": "four_hour.status must be 'OK'",
        "four_hour_four_market_rows_present": (
            "four_hour.four_market_rows_present must be true"
        ),
        "four_hour_markets_complete": (
            "four_hour technical_results must contain OK/AUTHORIZED results "
            f"with >= {QP034_MIN_4H_BARS_PER_MARKET} aggregated bars for all "
            f"markets and at least "
            f"{QP034_MIN_4H_INPUT_BARS_PER_AGGREGATED} input bars per "
            f"aggregated bar (missing={missing_four_hour_markets}, "
            f"unexpected={unexpected_four_hour_markets}, "
            f"bad={four_hour_bad_markets})"
        ),
        "four_hour_samples_complete": (
            "four_hour.samples must contain exactly one matching authorized "
            "sample per market with non-zero aggregated/input bars"
        ),
        "four_hour_errors_empty": "four_hour.errors must be an empty list",
        "four_hour_formal_acceptance": (
            "four_hour formal_acceptance="
            f"{four_hour.get('formal_acceptance')!r}, expected 'PASS'"
        ),
        "acceptance_boundary": (
            "acceptance_boundary.formal_qp034_acceptance must be 'PASS'"
        ),
    }
    approval_check_keys = {"approval_record_present", "approval_record_valid"}
    approval_required = all(
        passed
        for key, passed in checks.items()
        if key not in approval_check_keys
    )
    if approval_required and approval_record is None:
        failures.append(
            "QP-034: fixed approval record is missing "
            f"(expected one of: {', '.join(QP034_APPROVAL_RECORD_NAMES)})"
        )
    for key, passed in checks.items():
        if key in approval_check_keys and not (
            approval_required or approval_record is not None
        ):
            continue
        if key == "approval_record_present" and approval_record is None:
            continue
        if not passed:
            failures.append(f"QP-034: {key} failed ({check_messages[key]})")

    evidence_sha256 = (
        _sha256_file(evidence_path)
        if evidence_path and evidence_path.is_file()
        else None
    )
    return {
        "task": "QP-034",
        "evidence_path": str(evidence_path) if evidence_path else None,
        "evidence_root": str(evidence_root) if evidence_root else None,
        "evidence_sha256": evidence_sha256,
        "approval_record": str(approval_record) if approval_record else None,
        "evidence_generated_at_utc": payload.get("generated_at_utc"),
        "binding": binding,
        "release_commit": normalized_commit or None,
        "source_digest": normalized_source_digest or None,
        "computed_source_digest": computed_source_digest,
        "release_allowed": not failures,
        "status": "PASS" if not failures else "FAIL",
        "minimum_authorized_rows": QP034_MIN_AUTHORIZED_ROWS,
        "selected_symbols": selected_symbols,
        "target_days": target_days,
        "authorization_rows": authorization,
        "volume_unit_verification_counts": volume_verification,
        "volume_unit_unverified_rows": volume_unverified,
        "volume_unit_quarantined_rows": volume_quarantined,
        "daily_formal_acceptance": daily.get("formal_acceptance"),
        "volume_units_status": volume_units.get("status"),
        "adjustments_status": adjustments.get("status"),
        "market_clocks_status": market_clocks.get("status"),
        "backtest_rejections_status": backtest_rejections.get("status"),
        "four_hour_formal_acceptance": four_hour.get("formal_acceptance"),
        "four_hour_counts": four_hour_counts,
        "four_hour_bad_markets": four_hour_bad_markets,
        "checks": checks,
        "failures": failures,
        "residual_risks": [
            "QP-034 approval is an unsigned repository record; authenticity "
            "depends on Git review and branch protection. No signature is fabricated."
        ],
    }


def load_qp034_gate(
    evidence_path: Path,
    *,
    repo_root: Path | None = None,
    release_commit: str | None = None,
    source_digest: str | None = None,
) -> dict[str, Any]:
    try:
        payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "task": "QP-034",
            "evidence_path": str(evidence_path),
            "release_commit": release_commit,
            "source_digest": source_digest,
            "release_allowed": False,
            "status": "FAIL",
            "checks": {},
            "failures": [
                f"QP-034: cannot load evidence {evidence_path}: {type(exc).__name__}: {exc}"
            ],
        }
    if not isinstance(payload, dict):
        return {
            "task": "QP-034",
            "evidence_path": str(evidence_path),
            "release_commit": release_commit,
            "source_digest": source_digest,
            "release_allowed": False,
            "status": "FAIL",
            "checks": {},
            "failures": ["QP-034: evidence root is not a JSON object"],
        }
    return evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        repo_root=repo_root,
        release_commit=release_commit,
        source_digest=source_digest,
    )


def _privacy_reset_minimum_failures(
    metrics: dict[str, Any],
    *,
    after: bool,
) -> list[str]:
    if not after:
        return []
    failures: list[str] = []
    catalog_count = _integer(metrics.get("coverage.catalog_count"))
    if catalog_count is None or catalog_count < PRIVACY_RESET_MIN_AFTER:
        failures.append(
            "after privacy reset: coverage.catalog_count "
            f"({catalog_count!r}) must be >= {PRIVACY_RESET_MIN_AFTER}"
        )
    for level, minimum in PRIVACY_RESET_MIN_LEVEL_COUNTS.items():
        numerator = _integer(metrics.get(f"coverage.levels.{level}.numerator"))
        denominator = _integer(metrics.get(f"coverage.levels.{level}.denominator"))
        if (
            numerator is None
            or denominator is None
            or numerator < minimum
            or denominator < minimum
            or numerator > denominator
            or (catalog_count is not None and denominator != catalog_count)
        ):
            failures.append(
                f"after privacy reset: coverage level {level} must satisfy "
                f"{minimum} <= numerator <= denominator == catalog_count "
                f"(numerator={numerator!r}, denominator={denominator!r}, "
                f"catalog_count={catalog_count!r})"
            )
    return failures


def _parse_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


IDENTITY_REQUIRED_FIELDS = (
    "release_commit",
    "deployment_id",
    "engine_deployment_id",
    "previous_deployment_id",
    "previous_engine_deployment_id",
    "nonce",
    "source_digest",
    "capture_started_at_utc",
    "captured_at_utc",
)
IDENTITY_SHARED_FIELDS = (
    "release_commit",
    "deployment_id",
    "engine_deployment_id",
    "previous_deployment_id",
    "previous_engine_deployment_id",
    "nonce",
    "source_digest",
)
_DEPLOYMENT_FIELDS = (
    "deployment_id",
    "engine_deployment_id",
    "previous_deployment_id",
    "previous_engine_deployment_id",
)


def _response_times(snapshot: dict[str, Any]) -> list[datetime]:
    times: list[datetime] = []
    for response in snapshot.get("responses") or []:
        if not isinstance(response, dict):
            continue
        checked_at = _parse_utc(response.get("checked_at_utc"))
        if checked_at is not None:
            times.append(checked_at)
    return times


def _snapshot_identity_failures(
    snapshot: dict[str, Any],
    *,
    label: str,
) -> list[str]:
    failures: list[str] = []
    identity = snapshot.get("release_identity")
    if not isinstance(identity, dict):
        return [f"{label} snapshot has no release_identity"]
    for field in IDENTITY_REQUIRED_FIELDS:
        if not str(identity.get(field) or "").strip():
            failures.append(f"{label} release_identity.{field} is missing")
    commit = str(identity.get("release_commit") or "").strip().lower()
    if commit and not re.fullmatch(r"[0-9a-f]{7,64}", commit):
        failures.append(
            f"{label} release_identity.release_commit is not hexadecimal"
        )
    source_digest = str(identity.get("source_digest") or "").strip().lower()
    if source_digest and not re.fullmatch(r"[0-9a-f]{64}", source_digest):
        failures.append(
            f"{label} release_identity.source_digest must be a SHA-256 hex digest"
        )
    nonce = str(identity.get("nonce") or "").strip().lower()
    if nonce and not re.fullmatch(r"[0-9a-f]{16,128}", nonce):
        failures.append(
            f"{label} release_identity.nonce must be 16-128 hexadecimal characters"
        )
    for field in _DEPLOYMENT_FIELDS:
        value = str(identity.get(field) or "").strip()
        if value and not DEPLOYMENT_ID_RE.fullmatch(value):
            failures.append(
                f"{label} release_identity.{field} is not a Vercel deployment id"
            )
    for new_field, old_field in (
        ("deployment_id", "previous_deployment_id"),
        ("engine_deployment_id", "previous_engine_deployment_id"),
    ):
        if (
            str(identity.get(new_field) or "").strip()
            and str(identity.get(old_field) or "").strip()
            and str(identity.get(new_field)).strip()
            == str(identity.get(old_field)).strip()
        ):
            failures.append(
                f"{label} release_identity.{new_field} must differ from {old_field}"
            )
    started_at = _parse_utc(identity.get("capture_started_at_utc"))
    captured_at = _parse_utc(identity.get("captured_at_utc"))
    if started_at is None:
        failures.append(
            f"{label} release_identity.capture_started_at_utc is not a "
            "timezone-aware ISO timestamp"
        )
    if captured_at is None:
        failures.append(
            f"{label} release_identity.captured_at_utc is not a "
            "timezone-aware ISO timestamp"
        )
    if started_at is not None and captured_at is not None and captured_at < started_at:
        failures.append(
            f"{label} release_identity.captured_at_utc precedes capture start"
        )
    snapshot_captured_at = _parse_utc(snapshot.get("captured_at_utc"))
    if snapshot_captured_at is None:
        failures.append(
            f"{label} captured_at_utc is not a timezone-aware ISO timestamp"
        )
    elif captured_at is not None and captured_at != snapshot_captured_at:
        failures.append(
            f"{label} snapshot captured_at_utc differs from release_identity"
        )
    responses = snapshot.get("responses")
    if not isinstance(responses, list):
        failures.append(f"{label} snapshot has no response audit list")
        responses = []
    for index, response in enumerate(responses):
        if not isinstance(response, dict):
            failures.append(
                f"{label} response audit {index} is not an object"
            )
            continue
        if _parse_utc(response.get("checked_at_utc")) is None:
            failures.append(
                f"{label} response audit {index} has an invalid checked_at_utc"
            )
    if started_at is not None and captured_at is not None:
        for index, response_time in enumerate(_response_times(snapshot)):
            if response_time < started_at or response_time > captured_at:
                failures.append(
                    f"{label} response audit {index} falls outside the capture window"
                )
    return failures


def _identity_failures(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    required: bool,
) -> tuple[list[str], dict[str, Any]]:
    if not required:
        return [], {}
    failures: list[str] = []
    identities: dict[str, dict[str, Any]] = {}
    for label, snapshot in (("before", before), ("after", after)):
        failures.extend(
            _snapshot_identity_failures(snapshot, label=label)
        )
        identity = snapshot.get("release_identity")
        identities[label] = identity if isinstance(identity, dict) else {}
    before_identity = identities.get("before") or {}
    after_identity = identities.get("after") or {}
    for field in IDENTITY_SHARED_FIELDS:
        before_value = str(before_identity.get(field) or "").strip()
        after_value = str(after_identity.get(field) or "").strip()
        if before_value and after_value and before_value != after_value:
            failures.append(
                f"release_identity.{field} differs between snapshots"
            )
    before_started = _parse_utc(before_identity.get("capture_started_at_utc"))
    before_captured = _parse_utc(before_identity.get("captured_at_utc"))
    after_started = _parse_utc(after_identity.get("capture_started_at_utc"))
    after_captured = _parse_utc(after_identity.get("captured_at_utc"))
    if (
        before_captured is not None
        and after_started is not None
        and after_started < before_captured
    ):
        failures.append(
            "after snapshot must start after the before snapshot completed"
        )
    if (
        before_captured is not None
        and after_captured is not None
        and after_captured <= before_captured
    ):
        failures.append(
            "after snapshot captured_at_utc must be later than before snapshot"
        )
    before_times = _response_times(before)
    after_times = _response_times(after)
    if before_times and after_times and max(before_times) >= min(after_times):
        failures.append(
            "after response audit times must be later than every before response"
        )
    if str(before.get("base_url") or "").rstrip("/") != str(
        after.get("base_url") or ""
    ).rstrip("/"):
        failures.append("before/after snapshot base_url differs")
    return failures, identities


def _admin_boundary_failures(snapshot: dict[str, Any], *, label: str) -> list[str]:
    failures: list[str] = []
    resources = {entry[0]: entry for entry in ADMIN_RESOURCES}
    snapshot_metrics = snapshot.get("metrics")
    if not isinstance(snapshot_metrics, dict):
        return [f"{label} snapshot has no metrics object"]
    responses = snapshot.get("responses")
    if not isinstance(responses, list):
        return [f"{label} snapshot has no admin response audit list"]
    observed: set[str] = set()
    authenticated_session = snapshot.get("admin_session_used") is True
    for response in responses:
        if not isinstance(response, dict):
            continue
        resource = str(response.get("resource") or "")
        entry = resources.get(resource)
        if entry is None:
            continue
        if resource in observed:
            failures.append(
                f"{label} snapshot has duplicate admin response audit for {resource}"
            )
            continue
        observed.add(resource)
        authenticated = response.get("authenticated") is True
        if authenticated != authenticated_session:
            failures.append(
                f"{label} {resource}: authentication flag does not match "
                "the snapshot admin session state"
            )
        failure, _ = _admin_response_classification(entry, response)
        if failure:
            failures.append(f"{label} {failure}")
            continue
        if not (
            response.get("authenticated") is True
            and response.get("http_status") == 200
        ):
            continue
        metric_names = response.get("admin_metric_names")
        if not isinstance(metric_names, list) or not metric_names:
            failures.append(
                f"{label} {resource}: no verified administrator metric names were recorded"
            )
            continue
        missing_metrics = [
            str(name)
            for name in metric_names
            if not isinstance(name, str) or name not in snapshot_metrics
        ]
        if missing_metrics:
            failures.append(
                f"{label} {resource}: verified body metrics are missing from the snapshot: "
                + ", ".join(missing_metrics)
            )
            continue
        values = [snapshot_metrics.get(name) for name in metric_names]
        if not any(isinstance(value, int) and value > 0 for value in values):
            failures.append(
                f"{label} {resource}: all verified administrator metrics are zero; "
                "the resource did not prove a real private-data sample"
            )
    missing = sorted(set(resources) - observed)
    if missing:
        failures.append(
            f"{label} snapshot missing admin response audits: {', '.join(missing)}"
        )
    return failures


def snapshot_admission_failures(
    snapshot: dict[str, Any],
    *,
    expected_commit: str,
    expected_source_digest: str,
    expected_base_url: str,
) -> list[str]:
    """Return every reason a pre-release snapshot is not releasable."""
    failures: list[str] = []
    if snapshot.get("status") != "CAPTURED":
        failures.append("snapshot status is not CAPTURED")
    failures.extend(
        f"required source: {item}"
        for item in snapshot.get("required_failures") or []
    )
    unverified = snapshot.get("unverified") or []
    if unverified:
        health_unverified = any(
            isinstance(item, dict) and item.get("resource") == "health"
            for item in unverified
        )
        detail = (
            "including a cold-cache health observation"
            if health_unverified
            else "administrator-only fields"
        )
        failures.append(
            f"{len(unverified)} observation(s) remain unverified ({detail}); "
            "QP-030 is PARTIAL and cannot be released until a real "
            "administrator probe completes"
        )
    if snapshot.get("admin_session_used") is not True:
        failures.append(
            "snapshot was captured without an authenticated administrator "
            "session; public cold-cache data alone is not releaseable"
        )
    if snapshot.get("health_probe_authenticated") is not True:
        failures.append(
            "health snapshot was not captured through an authenticated "
            "administrator live probe"
        )
    if snapshot.get("verification_scope") != "ADMIN":
        failures.append(
            "snapshot verification_scope is not ADMIN; public cold-cache "
            "data alone is not releaseable"
        )
    failures.extend(_snapshot_identity_failures(snapshot, label="snapshot"))
    failures.extend(_admin_boundary_failures(snapshot, label="snapshot"))
    identity = snapshot.get("release_identity")
    if isinstance(identity, dict):
        actual_commit = str(identity.get("release_commit") or "").strip()
        actual_digest = str(identity.get("source_digest") or "").strip()
        if actual_commit != expected_commit:
            failures.append(
                "snapshot release_commit does not match the release commit"
            )
        if actual_digest != expected_source_digest:
            failures.append(
                "snapshot source_digest does not match the release source"
            )
    if str(snapshot.get("base_url") or "").rstrip("/") != expected_base_url.rstrip(
        "/"
    ):
        failures.append("snapshot base_url does not match the production URL")
    return failures


def _select_ledger_id(
    deployments_body: Any, requested_id: int | None
) -> tuple[int | None, str | None]:
    if requested_id is not None:
        return requested_id, None
    if not isinstance(deployments_body, dict):
        return None, "deployments response is not an object; cannot select a ledger"
    items = deployments_body.get("items")
    if not isinstance(items, list) or not items:
        return None, "deployments returned no items; cannot select a ledger"
    candidates: list[tuple[int, int]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        deployment_id = _integer(item.get("id"))
        if deployment_id is None or deployment_id <= 0:
            continue
        trades = _integer(item.get("total_virtual_trades")) or 0
        candidates.append((trades, deployment_id))
    if not candidates:
        return None, "deployments returned no valid deployment ids"
    return max(candidates)[1], None


def admin_headers_from_environment() -> dict[str, str]:
    cookie = str(os.environ.get(ADMIN_SESSION_COOKIE_ENV) or "").strip()
    if not cookie:
        return {}
    if "\n" in cookie or "\r" in cookie or "=" not in cookie:
        raise ValueError(
            f"{ADMIN_SESSION_COOKIE_ENV} must be a valid Cookie header value"
        )
    return {"Cookie": cookie}


def capture_snapshot(
    base_url: str,
    ledger_deployment_id: int | None,
    label: str,
    *,
    release_commit: str | None = None,
    deployment_id: str | None = None,
    engine_deployment_id: str | None = None,
    previous_deployment_id: str | None = None,
    previous_engine_deployment_id: str | None = None,
    nonce: str | None = None,
    source_digest: str | None = None,
    admin_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    global _RESPONSES
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base URL must be an absolute http(s) URL")
    if admin_headers is None:
        admin_headers = admin_headers_from_environment()
    capture_started_at_utc = utc_now()
    release_identity = {
        "release_commit": str(release_commit or "").strip() or None,
        "deployment_id": str(deployment_id or "").strip() or None,
        "engine_deployment_id": (
            str(engine_deployment_id or "").strip() or None
        ),
        "previous_deployment_id": (
            str(previous_deployment_id or "").strip() or None
        ),
        "previous_engine_deployment_id": (
            str(previous_engine_deployment_id or "").strip() or None
        ),
        "nonce": str(nonce or "").strip() or None,
        "source_digest": str(source_digest or "").strip() or None,
        "capture_started_at_utc": capture_started_at_utc,
        "captured_at_utc": None,
    }

    _RESPONSES = {}
    responses: list[dict[str, Any]] = []
    required_failures: list[str] = []
    unverified: list[dict[str, Any]] = []
    for resource, path, timeout in PUBLIC_RESOURCES:
        # Health is the one public-contract resource that can also be probed
        # through the existing administrator path. Without a cookie the public
        # cold-cache response is retained as UNKNOWN/UNVERIFIED; with a cookie we
        # keep the real live-probe path instead of silently testing the public view.
        response = _fetch_json(
            base_url,
            path,
            timeout,
            request_headers=admin_headers if resource == "health" else None,
        )
        response["resource"] = resource
        _RESPONSES[resource] = response
        responses.append(response)

    selected_ledger_id, selection_error = _select_ledger_id(
        _nested(_RESPONSES.get("deployments", {}), "body"), ledger_deployment_id
    )
    if selection_error:
        required_failures.append(f"ledger: {selection_error}")
    elif selected_ledger_id is not None:
        path = f"/api/engine/deployments/{selected_ledger_id}/virtual-account"
        response = _fetch_json(base_url, path, 60)
        response["resource"] = "ledger"
        _RESPONSES["ledger"] = response
        responses.append(response)

    admin_resources = {entry[0] for entry in ADMIN_RESOURCES}
    for resource, path, timeout, _ in ADMIN_RESOURCES:
        response = _fetch_json(
            base_url,
            path,
            timeout,
            request_headers=admin_headers or None,
        )
        response["resource"] = resource
        _RESPONSES[resource] = response
        responses.append(response)
        entry = next(item for item in ADMIN_RESOURCES if item[0] == resource)
        failure, unverified_item = _admin_response_classification(entry, response)
        if failure:
            required_failures.append(failure)
        if unverified_item is not None:
            unverified.append(unverified_item)

    for resource, response in _RESPONSES.items():
        status = response.get("http_status")
        if status != 200:
            if resource not in admin_resources:
                required_failures.append(
                    f"{resource}: HTTP {status if status is not None else 'network-error'}"
                    + (f" ({response.get('error')})" if response.get("error") else "")
                )
        elif not isinstance(response.get("body"), (dict, list)):
            if (
                resource not in admin_resources
                or response.get("authenticated") is True
            ):
                required_failures.append(
                    f"{resource}: response is not valid JSON"
                )

    metrics: dict[str, int] = {}
    extractors = {
        "public_universe_sample": _extract_public_universe_sample,
        "coverage": _extract_coverage,
        "daily_brief": _extract_daily_brief,
        "history": _extract_history,
        "simulation_status": _extract_simulation,
        "deployments": _extract_deployments,
        "ledger": _extract_ledger,
        "health": _extract_health,
    }
    for resource, extractor in extractors.items():
        response = _RESPONSES.get(resource)
        if (
            not response
            or response.get("http_status") != 200
            or not isinstance(response.get("body"), (dict, list))
        ):
            continue
        if resource == "health":
            extractor(
                response["body"],
                metrics,
                required_failures,
                unverified=unverified,
            )
        else:
            extractor(response["body"], metrics, required_failures)
    admin_extractors = {
        "private_watchlist": _extract_private_watchlist,
        "private_watchlist_groups": _extract_private_watchlist_groups,
        "private_watchlist_import_history": _extract_private_import_runs,
        "private_trading_portfolio": _extract_private_trading_portfolio,
        "private_daily_report_history": _extract_private_daily_reports,
        "private_research_daily_brief": _extract_private_research_brief,
    }
    for resource, extractor in admin_extractors.items():
        response = _RESPONSES.get(resource)
        if (
            not response
            or response.get("http_status") != 200
            or response.get("authenticated") is not True
            or not isinstance(response.get("body"), dict)
        ):
            continue
        extractor(response["body"], metrics, required_failures)

    captured_at_utc = utc_now()
    release_identity["captured_at_utc"] = captured_at_utc

    for response in responses:
        response["body"] = None
        response["text_excerpt"] = None
        response["redacted"] = True
        response["redaction_reason"] = (
            "发布快照只保留字段级聚合指标与响应哈希，不保存任何自选/分组明细或原始响应正文。"
        )

    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "task": TASK,
        "captured_at_utc": captured_at_utc,
        "base_url": base_url.rstrip("/"),
        "label": label,
        "release_identity": release_identity,
        "admin_session_used": bool(admin_headers),
        "health_probe_authenticated": bool(
            (_RESPONSES.get("health") or {}).get("authenticated")
        ),
        "verification_scope": "ADMIN" if admin_headers else "PUBLIC_ONLY",
        "status": "CAPTURED" if not required_failures else "BLOCKED",
        "selection": {"ledger_deployment_id": selected_ledger_id},
        "metrics": dict(sorted(metrics.items())),
        "unverified": unverified,
        "required_failures": required_failures,
        "responses": responses,
    }
    print(
        f"QP-030 {label} snapshot: {snapshot['status']}; "
        f"{len(metrics)} metrics; {len(unverified)} admin-only fields unverified; "
        f"ledger={selected_ledger_id}."
    )
    if required_failures:
        for failure in required_failures:
            print(f"  required source failure: {failure}", file=sys.stderr)
    return snapshot


def _privacy_reset_applies(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    approved = os.environ.get(PRIVACY_RESET_ENV) == "1"
    pre_catalog = _integer((before.get("metrics") or {}).get("coverage.catalog_count"))
    post_catalog = _integer((after.get("metrics") or {}).get("coverage.catalog_count"))
    eligible = (
        approved
        and pre_catalog is not None
        and post_catalog is not None
        and pre_catalog >= PRIVACY_RESET_MIN_BEFORE
        and post_catalog == PRIVACY_RESET_EXPECTED_AFTER
    )
    evidence = {
        "approved_env_set": approved,
        "pre_catalog": pre_catalog,
        "post_catalog": post_catalog,
        "min_pre_catalog": PRIVACY_RESET_MIN_BEFORE,
        "min_post_catalog": PRIVACY_RESET_MIN_AFTER,
        "expected_post_catalog": PRIVACY_RESET_EXPECTED_AFTER,
        "used": eligible,
        "message": (
            f"privacy reset exception used: {pre_catalog}→{post_catalog}"
            if eligible
            else "privacy reset exception not used"
        ),
        "allowed_metric_declines": [],
    }
    return eligible, evidence


def _privacy_reset_metric(key: str) -> bool:
    if key in {
        "coverage.catalog_count",
        "coverage.source_identity_count",
        "coverage.additional_catalog_count",
    }:
        return True
    if key in {"coverage.items_included", "coverage.quote_requests_issued"}:
        return False
    if key.startswith("coverage.levels.") or key.startswith("coverage.exclusions."):
        return True
    if key.startswith("coverage.by_market."):
        return ".levels." in key or key.endswith(
            (
                ".catalog_count",
                ".source_identity_count",
                ".additional_catalog_count",
            )
        )
    return False


def _privacy_reset_missing_allowed(key: str) -> bool:
    """Only coverage exclusion counters may disappear during a catalog reset.

    Catalog and public-sample totals, coverage levels, daily/history/ledger fields,
    and subsystem counters must remain present even during the one-time reset;
    a missing field means the source contract changed and cannot be treated as
    a legitimate count decline.
    """
    return key.startswith("coverage.exclusions.")


def _group_totals_failures(
    metrics: dict[str, Any],
    *,
    label: str,
) -> list[str]:
    failures: list[str] = []
    definitions = (
        (
            "public_sample.group.",
            "public_sample.group_count",
            "public_sample.group_member_total",
            "public_sample.total",
        ),
        (
            "admin.watchlist.group.",
            "admin.watchlist.group_count",
            "admin.watchlist.group_member_total",
            "admin.watchlist.count",
        ),
    )
    for prefix, count_key, member_total_key, source_total_key in definitions:
        group_keys = sorted(
            key
            for key in metrics
            if key.startswith(prefix) and key.endswith(".count")
        )
        declared_groups = _integer(metrics.get(count_key))
        declared_member_total = _integer(metrics.get(member_total_key))
        source_total = _integer(metrics.get(source_total_key))
        if declared_groups is None:
            if group_keys or declared_member_total is not None:
                failures.append(
                    f"{label} {count_key} is missing for grouped data"
                )
            continue
        if declared_groups < 0:
            failures.append(f"{label} {count_key} must be non-negative")
            continue
        if declared_groups != len(group_keys):
            failures.append(
                f"{label} {count_key}={declared_groups} does not equal "
                f"the number of group ids ({len(group_keys)})"
            )
        if declared_member_total is None:
            failures.append(f"{label} {member_total_key} is missing")
            continue
        parsed_counts: list[int] = []
        for key in group_keys:
            count = _integer(metrics.get(key))
            if count is None or count < 0:
                failures.append(
                    f"{label} {key} must be a non-negative integer"
                )
                continue
            parsed_counts.append(count)
        if len(parsed_counts) == len(group_keys):
            actual_total = sum(parsed_counts)
            if declared_member_total != actual_total:
                failures.append(
                    f"{label} {member_total_key}={declared_member_total} "
                    f"does not equal the sum of group counts ({actual_total})"
                )
        if (
            source_total is not None
            and declared_member_total != source_total
        ):
            failures.append(
                f"{label} {member_total_key}={declared_member_total} "
                f"does not equal {source_total_key}={source_total}"
            )
    return failures


def _rule_for(key: str) -> str:
    if key in EQUAL_METRICS:
        return "equal"
    if key.startswith("coverage.exclusions."):
        return "non_increasing"
    if key.startswith("subsystems.") and (
        key.endswith(".bad") or key in {"subsystems.bad_count", "subsystems.blocking_count"}
    ):
        return "non_increasing"
    if key in {
        "deployments.guardian_alert_count",
        "simulation.guardian_alert_count",
        "history.revoked_count",
    }:
        return "non_increasing"
    return "non_decreasing"


def _union_unverified(
    snapshots: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    output: dict[tuple[str, str], dict[str, Any]] = {}
    for snapshot in snapshots:
        for item in snapshot.get("unverified") or []:
            key = (str(item.get("resource") or ""), str(item.get("endpoint") or ""))
            output[key] = item
    return [output[key] for key in sorted(output)]


def compare_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    require_identity: bool = False,
    qp034_gate: dict[str, Any] | None = None,
    expected_commit: str | None = None,
    expected_source_digest: str | None = None,
    expected_base_url: str | None = None,
) -> tuple[dict[str, Any], int]:
    failures: list[str] = []
    if before.get("schema_version") != SCHEMA_VERSION:
        failures.append("before snapshot has an unsupported schema version")
    if after.get("schema_version") != SCHEMA_VERSION:
        failures.append("after snapshot has an unsupported schema version")
    if before.get("task") != TASK or after.get("task") != TASK:
        failures.append("snapshot task is not QP-030")
    if before.get("status") != "CAPTURED":
        failures.append("before snapshot is blocked; comparison is not valid")
    if after.get("status") != "CAPTURED":
        failures.append("after snapshot is blocked; comparison is not valid")
    failures.extend(
        f"before required source: {item}"
        for item in before.get("required_failures") or []
    )
    failures.extend(
        f"after required source: {item}"
        for item in after.get("required_failures") or []
    )
    identity_failures, release_identity = _identity_failures(
        before,
        after,
        required=require_identity,
    )
    failures.extend(identity_failures)
    if expected_commit:
        for label, identity in release_identity.items():
            actual = str(identity.get("release_commit") or "").strip()
            if actual != expected_commit:
                failures.append(
                    f"{label} release_identity.release_commit {actual!r} "
                    f"does not match expected commit {expected_commit!r}"
                )
    if expected_source_digest:
        for label, identity in release_identity.items():
            actual = str(identity.get("source_digest") or "").strip()
            if actual != expected_source_digest:
                failures.append(
                    f"{label} release_identity.source_digest does not match "
                    "the release source digest"
                )
    if expected_base_url:
        expected_url = expected_base_url.rstrip("/")
        for label, snapshot in (("before", before), ("after", after)):
            actual_url = str(snapshot.get("base_url") or "").rstrip("/")
            if actual_url != expected_url:
                failures.append(
                    f"{label} snapshot base_url {actual_url!r} does not match "
                    f"expected URL {expected_url!r}"
                )
    if require_identity:
        failures.extend(_admin_boundary_failures(before, label="before"))
        failures.extend(_admin_boundary_failures(after, label="after"))
    if qp034_gate is not None and qp034_gate.get("release_allowed") is not True:
        gate_failures = qp034_gate.get("failures")
        if isinstance(gate_failures, list) and gate_failures:
            failures.extend(str(item) for item in gate_failures)
        else:
            failures.append("QP-034: release gate is not satisfied")

    before_metrics = before.get("metrics") or {}
    after_metrics = after.get("metrics") or {}
    if not isinstance(before_metrics, dict):
        failures.append("before metrics is not an object")
        before_metrics = {}
    if not isinstance(after_metrics, dict):
        failures.append("after metrics is not an object")
        after_metrics = {}
    for label, snapshot_metrics in (
        ("before", before_metrics),
        ("after", after_metrics),
    ):
        if snapshot_metrics.get("coverage.items_included") != 0:
            failures.append(
                f"{label} coverage: items_included must be 0 (false)"
            )
        if snapshot_metrics.get("coverage.quote_requests_issued") != 0:
            failures.append(
                f"{label} coverage: quote_requests_issued must be 0"
            )
        group_total = _integer(
            snapshot_metrics.get("public_sample.group_member_total")
        )
        watchlist_total = _integer(snapshot_metrics.get("public_sample.total"))
        if (
            group_total is not None
            and watchlist_total is not None
            and group_total != watchlist_total
        ):
            failures.append(
                f"{label} public_sample: group member total {group_total} "
                f"does not equal watchlist total {watchlist_total}"
            )
        failures.extend(
            _group_totals_failures(snapshot_metrics, label=label)
        )

    health_unverified = any(
        str(item.get("resource") or "") == "health"
        for snapshot in (before, after)
        for item in (snapshot.get("unverified") or [])
        if isinstance(item, dict)
    )
    privacy_used, privacy_evidence = _privacy_reset_applies(before, after)
    if privacy_used:
        failures.extend(
            _privacy_reset_minimum_failures(after_metrics, after=True)
        )
    rows: list[dict[str, Any]] = []
    allowed_declines: list[str] = []
    for key in sorted(set(before_metrics) | set(after_metrics)):
        if health_unverified and (
            key.startswith("health.") or key.startswith("subsystems.")
        ):
            # UNKNOWN/UNVERIFIED is a missing observation, not a value that can
            # be compared or promoted to a healthy baseline.
            continue
        rule = _rule_for(key)
        before_value = _integer(before_metrics.get(key))
        after_value = _integer(after_metrics.get(key))
        if before_value is None and key in before_metrics:
            failures.append(f"{key}: before value is not an integer")
        if after_value is None and key in after_metrics:
            failures.append(f"{key}: after value is not an integer")

        row_failures: list[str] = []
        exception_used = False
        if key not in after_metrics and key in before_metrics:
            if privacy_used and _privacy_reset_missing_allowed(key):
                exception_used = True
            elif privacy_used and _privacy_reset_metric(key):
                row_failures.append(
                    f"{key}: disappeared after release (privacy reset only permits "
                    "approved catalog coverage exclusions to disappear)"
                )
            else:
                row_failures.append(f"{key}: disappeared after release")
        elif key not in before_metrics:
            before_value = 1 if rule == "equal" else 0
        if (
            not row_failures
            and before_value is not None
            and after_value is not None
        ):
            failed = False
            if rule == "equal":
                failed = after_value != before_value
            elif rule == "non_increasing":
                failed = after_value > before_value
            elif rule == "non_decreasing":
                failed = after_value < before_value
            else:
                failures.append(f"{key}: unknown comparison rule {rule}")
            if failed:
                if privacy_used and _privacy_reset_metric(key):
                    exception_used = True
                else:
                    symbol = ">" if rule == "non_increasing" else "<"
                    row_failures.append(
                        f"{key}: {before_value} -> {after_value} violates {rule} ({symbol} comparison)"
                    )

        if exception_used:
            allowed_declines.append(key)
        status = "FAIL" if row_failures else "PASS"
        failures.extend(row_failures)
        rows.append(
            {
                "key": key,
                "before": before_value,
                "after": after_value,
                "rule": rule,
                "status": status,
                "privacy_reset_exception": exception_used,
                "failures": row_failures,
            }
        )

    privacy_evidence["allowed_metric_declines"] = allowed_declines
    unverified = _union_unverified((before, after))
    if failures:
        verdict = "FAIL"
        exit_code = 1
    elif unverified:
        verdict = "PARTIAL"
        exit_code = 2
    else:
        verdict = "PASS"
        exit_code = 0
    report = {
        "schema_version": SCHEMA_VERSION,
        "task": TASK,
        "checked_at_utc": utc_now(),
        "before_captured_at_utc": before.get("captured_at_utc"),
        "after_captured_at_utc": after.get("captured_at_utc"),
        "base_url": after.get("base_url") or before.get("base_url"),
        "release_identity": release_identity,
        "qp034_gate": qp034_gate,
        "status": verdict,
        "qp030_complete": verdict == "PASS",
        "notice": (
            "QP-030 all contracted data fields verified without regression."
            if verdict == "PASS"
            else (
                "QP-030 NOT FULLY VERIFIED: no contracted regression was found, "
                "but admin-only fields remain unverified."
                if verdict == "PARTIAL"
                else "QP-030 release data contract FAILED; release must not proceed."
            )
        ),
        "privacy_reset_exception": privacy_evidence,
        "summary": {
            "metrics_total": len(rows),
            "metrics_passed": sum(row["status"] == "PASS" for row in rows),
            "metrics_failed": sum(row["status"] == "FAIL" for row in rows),
            "unverified_count": len(unverified),
            "privacy_exception_metric_count": len(allowed_declines),
        },
        "metrics": rows,
        "failures": failures,
        "unverified": unverified,
    }

    print(f"QP-030 release data contract: {verdict}")
    if privacy_used:
        print(privacy_evidence["message"])
        print(
            f"privacy reset exception scope: {len(allowed_declines)} catalog/coverage metric(s)"
        )
    for row in rows:
        before_display = row["before"] if row["before"] is not None else "(new)"
        after_display = row["after"] if row["after"] is not None else "(missing)"
        marker = "PRIVACY_RESET" if row["privacy_reset_exception"] else row["status"]
        print(
            f"  {row['key']}: {before_display} -> {after_display} "
            f"[{marker}; {row['rule']}]"
        )
    if unverified:
        print("QP-030 unverified fields (not counted as passed):")
        for item in unverified:
            resource = str(item.get("resource") or "unknown")
            endpoint = str(item.get("endpoint") or "(endpoint unavailable)")
            reason = str(item.get("reason") or "未验证")
            print(
                f"  - {resource} {endpoint}: {reason}"
            )
    if failures:
        print("QP-030 failures:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
    else:
        print(report["notice"])
    return report, exit_code


def _read_snapshot(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    capture_parser = subparsers.add_parser("capture", help="Capture a read-only snapshot")
    capture_parser.add_argument("--base-url", required=True)
    capture_parser.add_argument("--output", required=True, type=Path)
    capture_parser.add_argument("--label", default="snapshot")
    capture_parser.add_argument("--ledger-deployment-id", type=int)
    capture_parser.add_argument("--release-commit", required=True)
    capture_parser.add_argument("--deployment-id", required=True)
    capture_parser.add_argument("--engine-deployment-id", required=True)
    capture_parser.add_argument("--previous-deployment-id", required=True)
    capture_parser.add_argument("--previous-engine-deployment-id", required=True)
    capture_parser.add_argument("--nonce", required=True)
    capture_parser.add_argument("--source-digest", required=True)

    compare_parser = subparsers.add_parser(
        "compare", help="Compare two snapshots and emit the QP-030 verdict"
    )
    compare_parser.add_argument("--before", required=True, type=Path)
    compare_parser.add_argument("--after", required=True, type=Path)
    compare_parser.add_argument("--report", type=Path)
    compare_parser.add_argument(
        "--qp034-evidence",
        type=Path,
        default=QP034_EVIDENCE_PATH,
    )
    compare_parser.add_argument("--require-identity", action="store_true", required=True)
    compare_parser.add_argument("--expected-commit", required=True)
    compare_parser.add_argument("--expected-source-digest", required=True)
    compare_parser.add_argument("--expected-base-url", required=True)
    compare_parser.add_argument("--qp034-source-digest", required=True)

    qp034_parser = subparsers.add_parser(
        "qp034-gate",
        help="Evaluate QP-034 source authorization, volume units and 4h evidence",
    )
    qp034_parser.add_argument(
        "--evidence",
        type=Path,
        default=QP034_EVIDENCE_PATH,
    )
    qp034_parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
    )
    qp034_parser.add_argument("--release-commit", required=True)
    qp034_parser.add_argument("--source-digest", required=True)

    digest_parser = subparsers.add_parser(
        "qp034-source-digest",
        help="Compute the QP-034 source digest for a git commit",
    )
    digest_parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
    )
    digest_parser.add_argument("--commit", required=True)

    snapshot_parser = subparsers.add_parser(
        "snapshot-gate",
        help="Validate a public-safe pre-release QP-030 snapshot",
    )
    snapshot_parser.add_argument("--snapshot", required=True, type=Path)
    snapshot_parser.add_argument("--expected-commit", required=True)
    snapshot_parser.add_argument("--expected-source-digest", required=True)
    snapshot_parser.add_argument("--expected-base-url", required=True)
    snapshot_parser.add_argument("--report", type=Path)

    health_gate_parser = subparsers.add_parser(
        "health-gate",
        help="Compare before/after health without converting UNKNOWN to HEALTHY",
    )
    health_gate_parser.add_argument("--before", required=True, type=Path)
    health_gate_parser.add_argument("--after", required=True, type=Path)
    health_gate_parser.add_argument("--report", type=Path)

    args = parser.parse_args(argv)
    if args.command == "capture":
        try:
            snapshot = capture_snapshot(
                args.base_url,
                args.ledger_deployment_id,
                args.label,
                release_commit=args.release_commit,
                deployment_id=args.deployment_id,
                engine_deployment_id=args.engine_deployment_id,
                previous_deployment_id=args.previous_deployment_id,
                previous_engine_deployment_id=(
                    args.previous_engine_deployment_id
                ),
                nonce=args.nonce,
                source_digest=args.source_digest,
            )
        except (OSError, ValueError) as exc:
            print(f"QP-030 snapshot failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        write_json(args.output, snapshot)
        return 0 if snapshot["status"] == "CAPTURED" else 1

    if args.command == "qp034-source-digest":
        try:
            digest = source_digest_from_git_commit(
                args.repo_root,
                args.commit,
            )
        except (OSError, ValueError) as exc:
            print(
                f"QP-034 source digest failed: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1
        print(digest)
        return 0

    if args.command == "qp034-gate":
        gate = load_qp034_gate(
            args.evidence,
            repo_root=args.repo_root,
            release_commit=args.release_commit,
            source_digest=args.source_digest,
        )
        print(json.dumps(gate, ensure_ascii=False, indent=2, sort_keys=False))
        if gate.get("release_allowed") is True:
            print("QP-034 release gate: PASS")
            return 0
        print(
            "QP-034 release gate: FAIL; production release is blocked.",
            file=sys.stderr,
        )
        for failure in gate.get("failures") or []:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    if args.command == "snapshot-gate":
        try:
            snapshot = _read_snapshot(args.snapshot)
        except (OSError, ValueError) as exc:
            print(
                f"QP-030 snapshot gate failed: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1
        failures = snapshot_admission_failures(
            snapshot,
            expected_commit=args.expected_commit,
            expected_source_digest=args.expected_source_digest,
            expected_base_url=args.expected_base_url,
        )
        report = {
            "task": TASK,
            "checked_at_utc": utc_now(),
            "releasable": not failures,
            "status": "PASS" if not failures else "BLOCKED",
            "verification_scope": (
                "ADMIN" if snapshot.get("admin_session_used") is True else "PUBLIC_ONLY"
            ),
            "unverified_count": len(snapshot.get("unverified") or []),
            "failures": failures,
        }
        if args.report:
            write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if failures:
            print(
                "QP-030 snapshot gate: BLOCKED; production release is not allowed.",
                file=sys.stderr,
            )
            for failure in failures:
                print(f"  - {failure}", file=sys.stderr)
            return 1
        print("QP-030 snapshot gate: PASS")
        return 0

    if args.command == "health-gate":
        try:
            before = _read_snapshot(args.before)
            after = _read_snapshot(args.after)
        except (OSError, ValueError) as exc:
            print(
                f"QP-030 health gate failed: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1
        failures = health_pair_failures(before, after)
        report = {
            "task": TASK,
            "checked_at_utc": utc_now(),
            "before": _health_observation(before),
            "after": _health_observation(after),
            "status": "PASS" if not failures else "FAIL",
            "failures": failures,
        }
        if args.report:
            write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if failures:
            print("QP-030 health gate: FAIL", file=sys.stderr)
            for failure in failures:
                print(f"  - {failure}", file=sys.stderr)
            return 1
        print("QP-030 health gate: PASS")
        return 0

    try:
        before = _read_snapshot(args.before)
        after = _read_snapshot(args.after)
    except (OSError, ValueError) as exc:
        print(f"QP-030 comparison failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    qp034_gate = load_qp034_gate(
        args.qp034_evidence,
        repo_root=Path(__file__).resolve().parents[1],
        release_commit=args.expected_commit,
        source_digest=args.qp034_source_digest,
    )
    report, exit_code = compare_snapshots(
        before,
        after,
        require_identity=bool(args.require_identity),
        qp034_gate=qp034_gate,
        expected_commit=args.expected_commit,
        expected_source_digest=args.expected_source_digest,
        expected_base_url=args.expected_base_url,
    )
    if args.report:
        write_json(args.report, report)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
