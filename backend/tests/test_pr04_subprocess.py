"""Production Python subprocesses must use the running interpreter, including frozen workers."""

import ast
from pathlib import Path
import re
import sys

import pytest


def _bare_interpreters(source: str):
    if "subprocess" not in source:
        return
    tree = ast.parse(source)
    aliases = {}
    commands = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases[item.asname or item.name] = item.name
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    commands[target.id] = node.value

    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        base, dot, attr = ast.unparse(call.func).partition(".")
        name = aliases.get(base, base) + dot + attr
        if name not in {"subprocess.run", "subprocess.Popen", "asyncio.create_subprocess_exec"}:
            continue
        command = call.args[0] if call.args else next(
            (k.value for k in call.keywords if k.arg in {"args", "program"}), None,
        )
        seen = set()
        while command is not None and command not in seen:
            seen.add(command)
            if isinstance(command, ast.Name):
                command = commands.get(command.id)
            elif isinstance(command, (ast.List, ast.Tuple)) and command.elts:
                command = command.elts[0]
            elif isinstance(command, ast.Starred):
                command = command.value
            else:
                break
        if isinstance(command, ast.Constant) and re.match(
            r"^\s*python3?(?:\.exe)?(?:\s|$)", str(command.value), re.I,
        ):
            yield call.lineno


@pytest.mark.parametrize("source", [
    'import subprocess as sp\nsp.run(["python", "worker.py"])',
    'from subprocess import Popen\ncmd = ("python3", "-m", "jobs")\nPopen(args=cmd)',
    'import asyncio\nasyncio.create_subprocess_exec("python.exe", "worker.py")',
])
def test_bare_interpreter_check_detects_literals_and_aliases(source):
    assert list(_bare_interpreters(source))
    assert not list(_bare_interpreters('"""python"""\nsubprocess.run([sys.executable, "python"])'))


def test_backend_and_scripts_use_running_interpreter():
    root = Path(__file__).resolve().parents[2]
    violations = []
    for folder in ("backend", "scripts"):
        for directory, subdirs, files in (root / folder).walk():
            subdirs[:] = [d for d in subdirs if not d.startswith(".") and d not in {"tests", "__pycache__", "node_modules"}]
            for filename in files:
                if filename.endswith(".py"):
                    path = directory / filename
                    for line in _bare_interpreters(path.read_text(encoding="utf-8-sig")):
                        violations.append(f"{path.relative_to(root)}:{line}")
    assert not violations, f"请用 sys.executable 启动 Python 子进程，检查 {violations}"


@pytest.mark.parametrize("frozen", [False, True])
def test_worker_commands_use_current_executable(frozen, monkeypatch, tmp_path):
    from backtest.runtime_health import _build_probe_command
    from engine.sandbox_runner import _build_sandbox_command
    from jobs.runner import _resolve_isolated_worker_command

    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    if frozen:
        monkeypatch.setattr(sys, "executable", str(tmp_path / "量化 工作台" / "sidecar.exe"))
    worker, _ = _resolve_isolated_worker_command()
    for command in (worker, _build_probe_command(), _build_sandbox_command("driver.py", "backend")):
        assert Path(command[0]).resolve() == Path(sys.executable).resolve()
