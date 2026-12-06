#!/usr/bin/env python3
"""Fail closed when production Python code adds a new direct network egress site.

This is an ownership boundary, not a data-authorization grant.  The reviewed
market-data adapters may own raw provider calls; every other production module
is frozen to the legacy baseline below.  Tests and offline fixtures are ignored.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parent.parent

NETWORK_MODULES = (
    "aiohttp",
    "ftplib",
    "http",
    "httpx",
    "requests",
    "socket",
    "urllib",
    "urllib3",
    "websocket",
    "websockets",
    "yfinance",
)
NETWORK_CALLS = frozenset(
    {
        "AsyncClient",
        "Client",
        "ClientSession",
        "FTP",
        "FTP_TLS",
        "HTTPConnection",
        "HTTPConnectionPool",
        "HTTPSConnection",
        "HTTPSConnectionPool",
        "PoolManager",
        "ProxyManager",
        "Session",
        "Ticker",
        "connect",
        "create_connection",
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "head",
        "request",
        "download",
        "socket",
        "urlopen",
    }
)

# Frozen current call sites outside the reviewed provider modules.  The values
# are call counts, so adding another egress in an existing file still fails.
LEGACY_EGRESS_BASELINE: Dict[str, Dict[str, int]] = {
    "backend/api/settings.py": {"httpx.post": 2},
    "backend/engine/ai_strategy_copilot.py": {"httpx.post": 1},
    "backend/intelligence/company_events.py": {"requests.get": 1},
    "backend/intelligence/event_analyzer.py": {"httpx.post": 2},
    "backend/intelligence/news_service.py": {
        "httpx.get": 2,
        "yfinance.Ticker": 1,
    },
    "backend/orderflow/sources.py": {"requests.get": 1},
    "backend/research/service.py": {"httpx.post": 2},
    "backend/sentinel/dispatcher.py": {"httpx.post": 3},
    "backend/sentinel/email_providers.py": {"httpx.post": 1},
    "backend/sentinel/lease_lock.py": {"httpx.post": 2},
    "backend/sentinel/notify.py": {"httpx.post": 5},
    "backend/services/macro_calendar.py": {"requests.get": 1},
    "backend/services/market_regime.py": {"requests.get": 1},
    "backend/services/options_wall.py": {"yfinance.Ticker": 1},
    "backend/services/report_delivery.py": {"httpx.get": 1},
    "backend/strategy_lab/rd_loop.py": {"httpx.post": 1},
    "backend/trading/brokers/binance.py": {"httpx.Client": 1},
    "backend/trading/brokers/ibkr.py": {"httpx.Client": 1},
    "backend/trading/brokers/longbridge.py": {"httpx.Client": 1},
    "backend/trading/brokers/okx.py": {"httpx.Client": 1},
    "backend/trading/journal.py": {"httpx.post": 2},
    "backend/trend/monitor.py": {"httpx.post": 1},
}

SKIP_DIRECTORY_PARTS = frozenset(
    {
        ".git",
        ".hg",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "__pycache__",
        "env",
        "node_modules",
        "site-packages",
        "venv",
    }
)


def _project_root_for_import() -> Optional[Path]:
    backend = REPO_ROOT / "backend"
    if backend.is_dir():
        return backend
    return None


def _default_approved_modules() -> Tuple[str, ...]:
    return (
        "backend/data_gateway/providers.py",
        "backend/data_gateway/commercial_providers.py",
        "backend/data_gateway/openbb_providers.py",
        "backend/data_gateway/split_guard.py",
    )


def _default_approved_hosts() -> Tuple[str, ...]:
    return (
        "alphavantage.co",
        "api.binance.com",
        "api.nasdaq.com",
        "api.polygon.io",
        "api.stlouisfed.org",
        "cdn.cboe.com",
        "data.sec.gov",
        "financialmodelingprep.com",
        "finnhub.io",
        "fred.stlouisfed.org",
        "markets.newyorkfed.org",
        "query1.finance.yahoo.com",
        "qt.gtimg.cn",
        "stooq.com",
        "web.ifzq.gtimg.cn",
        "www.alphavantage.co",
        "www.cboe.com",
        "www.federalreserve.gov",
        "www.nasdaq.com",
        "www.okx.com",
        "www.sec.gov",
    )


def _extract_policy_tuples_via_ast(policy_path: Path) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
    try:
        tree = ast.parse(policy_path.read_text(encoding="utf-8"), filename=str(policy_path))
    except (OSError, SyntaxError):
        return None
    found: Dict[str, Tuple[str, ...]] = {}
    for node in tree.body:
        target_name: Optional[str] = None
        value_node: Optional[ast.AST] = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_name = node.targets[0].id
            value_node = node.value
        if target_name in ("APPROVED_PROVIDER_MODULES", "APPROVED_PROVIDER_HOSTS") and value_node is not None:
            try:
                val = ast.literal_eval(value_node)
                if isinstance(val, (tuple, list)):
                    found[target_name] = tuple(str(item) for item in val)
            except Exception:
                continue
    if "APPROVED_PROVIDER_MODULES" in found and "APPROVED_PROVIDER_HOSTS" in found:
        return found["APPROVED_PROVIDER_MODULES"], found["APPROVED_PROVIDER_HOSTS"]
    return None


def _load_policy_defaults() -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    backend = _project_root_for_import()
    if backend is None:
        return _default_approved_modules(), _default_approved_hosts()
    policy_path = backend / "data_gateway" / "access_policy.py"
    if policy_path.is_file():
        ast_pair = _extract_policy_tuples_via_ast(policy_path)
        if ast_pair is not None:
            return ast_pair
        try:
            spec = importlib.util.spec_from_file_location("_qp_access_policy_standalone", policy_path)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                mods = getattr(mod, "APPROVED_PROVIDER_MODULES", None)
                hosts = getattr(mod, "APPROVED_PROVIDER_HOSTS", None)
                if mods and hosts:
                    return tuple(mods), tuple(hosts)
        except Exception:
            pass
    backend_text = str(backend)
    inserted = backend_text not in sys.path
    if inserted:
        sys.path.insert(0, backend_text)
    try:
        from data_gateway.access_policy import (  # type: ignore
            APPROVED_PROVIDER_HOSTS,
            APPROVED_PROVIDER_MODULES,
        )

        return tuple(APPROVED_PROVIDER_MODULES), tuple(APPROVED_PROVIDER_HOSTS)
    except Exception:
        return _default_approved_modules(), _default_approved_hosts()
    finally:
        if inserted:
            try:
                sys.path.remove(backend_text)
            except ValueError:
                pass


def _is_test_fixture(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    name = Path(rel_path).name
    return (
        "tests" in parts
        or rel_path.endswith("_test.py")
        or "/test_" in f"/{rel_path}"
        or name.startswith("conftest")
    )


def _skip_path(path: Path) -> bool:
    """Skip virtual environments, VCS metadata, caches and hidden directories."""
    for part in path.parts:
        if part in SKIP_DIRECTORY_PARTS or part.startswith("."):
            return True
    return False


class _NetworkVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.aliases: Dict[str, str] = {}
        self.calls: List[str] = []
        self.hosts: List[str] = []

    def visit_Import(self, node: ast.Import) -> Any:
        for item in node.names:
            local = item.asname or item.name.split(".")[0]
            self.aliases[local] = item.name
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> Any:
        module = node.module or ""
        for item in node.names:
            if item.name == "*":
                continue
            local = item.asname or item.name
            self.aliases[local] = f"{module}.{item.name}" if module else item.name
        self.generic_visit(node)

    def _dotted(self, expr: ast.AST) -> str:
        if isinstance(expr, ast.Name):
            return self.aliases.get(expr.id, expr.id)
        if isinstance(expr, ast.Attribute):
            base = self._dotted(expr.value)
            return f"{base}.{expr.attr}" if base else expr.attr
        return ""

    def visit_Constant(self, node: ast.Constant) -> Any:
        if isinstance(node.value, str) and node.value.startswith(("http://", "https://")):
            parsed = urlparse(node.value)
            if parsed.hostname:
                self.hosts.append(parsed.hostname.lower())
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> Any:
        dotted = self._dotted(node.func)
        if dotted:
            parts = dotted.split(".")
            method = parts[-1]
            module_root = parts[0]
            if method in NETWORK_CALLS and (
                module_root in NETWORK_MODULES
                or dotted.startswith("urllib.request.")
                or "yfinance" in dotted
            ):
                self.calls.append(dotted)
        self.generic_visit(node)


def scan_file(path: Path, root: Path) -> Tuple[List[str], List[str]]:
    rel = path.relative_to(root).as_posix()
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(path))
    except (OSError, SyntaxError):
        return [], []
    visitor = _NetworkVisitor()
    visitor.visit(tree)
    return visitor.calls, visitor.hosts


def scan_tree(
    root: Path,
    *,
    approved_modules: Optional[Sequence[str]] = None,
    approved_hosts: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    approved_module_set = set(
        approved_modules
        if approved_modules is not None
        else _default_approved_modules()
    )
    approved_host_set = set(
        approved_hosts
        if approved_hosts is not None
        else _default_approved_hosts()
    )
    findings: List[Dict[str, Any]] = []
    counts: Dict[str, Counter[str]] = {}
    scanned = 0
    scan_roots = [candidate for candidate in (root / "backend", root / "scripts") if candidate.is_dir()]
    for scan_root in scan_roots:
        for path in sorted(scan_root.rglob("*.py")):
            if _skip_path(path.relative_to(root)):
                continue
            rel = path.relative_to(root).as_posix()
            if _is_test_fixture(rel):
                continue
            scanned += 1
            calls, hosts = scan_file(path, root)
            counts[rel] = Counter(calls)
            if rel in approved_module_set:
                for host in sorted(set(hosts)):
                    if not any(host == allowed or host.endswith(f".{allowed}") for allowed in approved_host_set):
                        findings.append(
                            {
                                "kind": "new_host",
                                "path": rel,
                                "call": host,
                                "detail": f"host {host!r} is not in the approved provider host list",
                            }
                        )
                continue
            for call, count in sorted(counts[rel].items()):
                allowed_count = int(
                    (LEGACY_EGRESS_BASELINE.get(rel) or {}).get(call, 0)
                )
                if count > allowed_count:
                    findings.append(
                        {
                            "kind": "new_egress",
                            "path": rel,
                            "call": call,
                            "detail": f"{call} count increased from {allowed_count} to {count}",
                        }
                    )

    return {
        "calls": {path: dict(counter) for path, counter in sorted(counts.items())},
        "findings": findings,
        "scanned_files": scanned,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--print-baseline", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    approved_modules, approved_hosts = _load_policy_defaults()
    result = scan_tree(
        root,
        approved_modules=approved_modules,
        approved_hosts=approved_hosts,
    )
    if args.print_baseline:
        legacy_calls = {
            path: calls
            for path, calls in result["calls"].items()
            if calls and path not in set(approved_modules)
        }
        print(json.dumps(legacy_calls, indent=2, sort_keys=True))
        return 0
    findings = result["findings"]
    if findings:
        print(
            f"Data egress check FAILED with {len(findings)} finding(s):",
            file=sys.stderr,
        )
        for finding in findings:
            print(
                f"{finding['path']}: [{finding['kind']}] "
                f"{finding['call']} - {finding['detail']}",
                file=sys.stderr,
            )
        return 1
    print(
        f"Data egress check passed: scanned {result['scanned_files']} production "
        "Python file(s), no unapproved new egress or host."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
