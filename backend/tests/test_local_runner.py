import importlib.util
import socket
from pathlib import Path

import pytest


RUNNER_PATH = Path(__file__).resolve().parents[2] / "scripts" / "run_local.py"
SPEC = importlib.util.spec_from_file_location("quantpilot_local_runner", RUNNER_PATH)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_data_directory_must_live_outside_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPO_ROOT", tmp_path / "repo")
    with pytest.raises(ValueError, match="仓库之外"):
        runner.data_dir(tmp_path / "repo" / "state")

    outside = tmp_path / "data"
    try:
        resolved = runner.data_dir(outside)
        assert resolved == outside.resolve()
        assert resolved.is_dir()
        assert resolved.stat().st_mode & 0o077 == 0
    finally:
        if outside.exists():
            outside.rmdir()


def test_existing_data_directory_is_tightened_to_owner_only(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPO_ROOT", tmp_path / "repo")
    outside = tmp_path / "data"
    outside.mkdir(mode=0o755)
    outside.chmod(0o755)

    resolved = runner.data_dir(outside)

    assert resolved == outside.resolve()
    assert resolved.stat().st_mode & 0o077 == 0


def test_port_probe_distinguishes_available_and_occupied_ports():
    with socket.create_server((runner.HOST, 0)) as occupied:
        port = occupied.getsockname()[1]
        with pytest.raises(ValueError, match="不可用"):
            runner.ensure_available_port(port)

    probe = socket.create_server((runner.HOST, 0))
    free_port = probe.getsockname()[1]
    probe.close()
    runner.ensure_available_port(free_port)


def test_frontend_dotenv_is_rejected(tmp_path):
    (tmp_path / ".env.local").write_text("NEXT_PUBLIC_API_URL=https://outside.example\n")
    with pytest.raises(ValueError, match="不会加载"):
        runner.deny_next_dotenv(tmp_path)


def test_runtime_environment_excludes_cloud_and_database_overrides(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPO_ROOT", tmp_path / "repo")
    monkeypatch.setenv("DATABASE_URL", "postgresql://cloud.example/qp")
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "cloud-secret")
    monkeypatch.setenv("NEXT_PUBLIC_API_URL", "https://cloud.example")
    monkeypatch.setenv("LLM_API_KEY", "local-optional-key")
    monkeypatch.setenv("RESEND_API_KEY", "local-optional-mail-key")
    monkeypatch.setenv("ALERT_EMAIL_TO", "owner@example.com")
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    monkeypatch.setattr(runner.secrets, "token_urlsafe", lambda _: "local-test-token-" + "x" * 32)
    args = runner.parse_args(["--web-port", "3100", "--backend-port", "8100"])
    directory = tmp_path / "data"
    directory.mkdir()

    backend, frontend = runner.runtime_env(args, directory)

    for env in (backend, frontend):
        assert env["RUNTIME_MODE"] == "local_research"
        assert env["QUANTPILOT_USER_DATA_DIR"] == str(directory)
        assert env["LOCAL_SESSION_TOKEN"] == "local-test-token-" + "x" * 32
        assert "DATABASE_URL" not in env
        assert "INTERNAL_SERVICE_SECRET" not in env
        assert "NEXT_PUBLIC_API_URL" not in env
    assert backend["QP_IGNORE_REPO_DOTENV"] == "1"
    assert backend["EMAIL_PROVIDER"] == "auto"
    assert backend["LOCAL_RESEARCH_SCHEDULER_ENABLED"] == "true"
    assert frontend["LLM_API_KEY"] == "local-optional-key"
    assert backend["RESEND_API_KEY"] == "local-optional-mail-key"
    assert backend["ALERT_EMAIL_TO"] == "owner@example.com"
    assert backend["EMAIL_PROVIDER"] == "auto"
    assert frontend["QP_LOCAL_WEB_PORT"] == "3100"
    assert frontend["BACKEND_URL"] == "http://127.0.0.1:8100"


def test_missing_backend_dependencies_are_reported(monkeypatch):
    monkeypatch.setattr(runner.importlib.util, "find_spec", lambda _module: None)
    with pytest.raises(ValueError, match="backend/.venv/bin/python"):
        runner.validate_backend_runtime()
