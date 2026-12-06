import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from urllib.request import ProxyHandler, build_opener


REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND = REPO_ROOT / "frontend"
BACKEND = REPO_ROOT / "backend"
HOST = "127.0.0.1"
SYSTEM_ENV = frozenset("""
    PATH PATHEXT HOME USER USERNAME USERPROFILE HOMEDRIVE HOMEPATH
    SYSTEMROOT WINDIR COMSPEC SYSTEMDRIVE TEMP TMP TMPDIR APPDATA LOCALAPPDATA PROGRAMDATA
    XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_RUNTIME_DIR LANG LC_ALL LC_CTYPE TZ
    SSL_CERT_FILE SSL_CERT_DIR NODE_EXTRA_CA_CERTS
""".split())
RESEARCH_ENV = frozenset("""
    DEFAULT_LLM_PROVIDER LLM_API_KEY LLM_BASE_URL LLM_MODEL LLM_TIMEOUT_SECONDS
    DEEPSEEK_API_KEY OPENAI_API_KEY ANTHROPIC_API_KEY
    SEC_EDGAR_USER_AGENT FINNHUB_API_KEY FINNHUB_API_KEYS FRED_API_KEY POLYGON_API_KEY
    FMP_API_KEY ALPHA_VANTAGE_API_KEY QP_PRIVATE_WATCHLIST_CATALOG
    DAILY_REPORT_ENABLED DAILY_REPORT_TIME DAILY_REPORT_TIMEZONE DAILY_REPORT_MARKETS
    MONITOR_ENABLED MONITOR_INTERVAL_SECONDS UNIVERSE_SCAN_ENABLED UNIVERSE_SCAN_INTERVAL_MINUTES
    EMAIL_PROVIDER RESEND_API_KEY ALERT_EMAIL_TO ALERT_EMAIL_FROM DAILY_REPORT_RECIPIENTS
    SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASSWORD SMTP_FROM
    PUSHPLUS_TOKEN DISCORD_WEBHOOK_URL TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID BARK_DEVICE_KEY
""".split())
WEB_RESEARCH_ENV = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL")


def port_number(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须介于 1 和 65535。")
    return port


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="在本机启动 QuantPilot AI。")
    parser.add_argument("--data-dir", type=Path, help="仓库外的数据目录")
    parser.add_argument("--backend-port", type=port_number, default=8000)
    parser.add_argument("--web-port", type=port_number, default=3000)
    parser.add_argument("--production", action="store_true", help="使用已有的 Next.js 构建")
    parser.add_argument("--no-scheduler", action="store_true", help="关闭本地定时研究任务")
    return parser.parse_args(argv)


def default_data_dir():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "QuantPilot AI"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "QuantPilot AI"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "quantpilot-ai"


def data_dir(override):
    env_dir = os.environ.get("QUANTPILOT_USER_DATA_DIR", "").strip()
    directory = (override or (Path(env_dir) if env_dir else default_data_dir())).expanduser().resolve()
    if directory.is_relative_to(REPO_ROOT):
        raise ValueError("数据目录必须位于当前代码仓库之外。")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    return directory


@contextmanager
def lock_data_dir(directory):
    lock_path = directory / "local-runtime.lock"
    with lock_path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("此数据目录已被另一套本地 QuantPilot AI 使用。") from error
        yield


def ensure_available_port(port):
    try:
        probe = socket.create_server((HOST, port))
    except OSError as error:
        raise ValueError(f"本机端口 {port} 不可用。请选择另一个端口。") from error
    else:
        probe.close()


def validate_backend_runtime():
    missing = [
        module
        for module in ("fastapi", "uvicorn")
        if importlib.util.find_spec(module) is None
    ]
    if missing:
        raise ValueError(
            "当前 Python 缺少后端依赖。请使用 backend/.venv/bin/python 运行 start-all.sh，"
            "或按 README 安装后端依赖。"
        )


def deny_next_dotenv(folder):
    filenames = (".env", ".env.local", ".env.development", ".env.development.local",
                 ".env.production", ".env.production.local")
    for name in filenames:
        path = folder / name
        if path.exists() or path.is_symlink():
            display_path = path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path
            raise ValueError(f"本地启动不会加载 {display_path}。请先将它移出前端目录。")


def frontend_command(production, port):
    node = shutil.which("node")
    if not node:
        raise ValueError("找不到 Node.js。请按 README 安装 Node.js 22 和前端依赖。")
    deny_next_dotenv(FRONTEND)
    if production:
        standalone = FRONTEND / ".next" / "standalone"
        server = standalone / "server.js"
        static = FRONTEND / ".next" / "static"
        if not server.is_file() or not static.is_dir():
            raise ValueError("缺少前端构建。请先在 frontend 运行 npm run build。")
        deny_next_dotenv(standalone)
        shutil.copytree(static, standalone / ".next" / "static", dirs_exist_ok=True)
        public = FRONTEND / "public"
        if public.is_dir():
            shutil.copytree(public, standalone / "public", dirs_exist_ok=True)
        return [node, str(server)], standalone
    cli = FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next"
    if not cli.is_file():
        raise ValueError("缺少前端依赖。请先在 frontend 运行 npm ci。")
    return [node, str(cli), "dev", "--hostname", HOST, "--port", str(port)], FRONTEND


def runtime_env(args, directory):
    system = {key: value for key, value in os.environ.items() if key.upper() in SYSTEM_ENV}
    shared = {
        **system,
        "RUNTIME_MODE": "local_research",
        "LOCAL_SESSION_TOKEN": secrets.token_urlsafe(32),
        "QUANTPILOT_USER_DATA_DIR": str(directory),
    }
    options = {key: os.environ[key] for key in RESEARCH_ENV if key in os.environ}
    private_catalog = options.get("QP_PRIVATE_WATCHLIST_CATALOG", "").strip()
    if private_catalog:
        catalog = Path(private_catalog).expanduser().resolve()
        if catalog.is_relative_to(REPO_ROOT) or not catalog.is_file():
            raise ValueError("私有自选清单必须是仓库外可读取的文件。")
        options["QP_PRIVATE_WATCHLIST_CATALOG"] = str(catalog)
    backend = {
        **shared,
        **options,
        "QP_IGNORE_REPO_DOTENV": "1",
        "HOST": HOST,
        "PORT": str(args.backend_port),
        "ENABLE_SCHEDULER": "false",
        "LOCAL_RESEARCH_SCHEDULER_ENABLED": "false" if args.no_scheduler else "true",
        "EMAIL_PROVIDER": os.environ.get("EMAIL_PROVIDER", "auto"),
        "PYTHONUTF8": "1",
    }
    frontend = {
        **shared,
        **{key: options[key] for key in WEB_RESEARCH_ENV if key in options},
        "HOSTNAME": HOST,
        "PORT": str(args.web_port),
        "QP_LOCAL_WEB_PORT": str(args.web_port),
        "BACKEND_URL": f"http://{HOST}:{args.backend_port}",
        "NEXT_TELEMETRY_DISABLED": "1",
    }
    return backend, frontend


def launch(command, directory, env):
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(command, cwd=directory, env=env, **group)


def stop(process):
    if os.name == "nt":
        if process.poll() is not None:
            return
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
        except OSError:
            process.terminate()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False, stdout=subprocess.DEVNULL)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait(timeout=8)


def wait_ready(process, port, path, expected):
    url = f"http://{HOST}:{port}{path}"
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"本地服务启动失败（端口 {port}，退出码 {process.returncode}）。")
        try:
            with opener.open(url, timeout=2) as response:
                body = json.load(response)
                if isinstance(body, dict) and all(body.get(key) == value for key, value in expected.items()):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"本地服务未在 120 秒内就绪（端口 {port}）。")


def run(args, directory):
    if args.backend_port == args.web_port:
        raise ValueError("网页端口与计算服务端口必须不同。")
    validate_backend_runtime()
    ensure_available_port(args.backend_port)
    ensure_available_port(args.web_port)
    backend_env, web_env = runtime_env(args, directory)
    next_command, next_dir = frontend_command(args.production, args.web_port)
    processes = []
    try:
        uvicorn = [sys.executable, "-m", "uvicorn", "main:app",
                   "--host", HOST, "--port", str(args.backend_port)]
        backend = launch(uvicorn, BACKEND, backend_env)
        processes.append(backend)
        wait_ready(backend, args.backend_port, "/healthz", {"status": "HEALTHY"})
        web = launch(next_command, next_dir, web_env)
        processes.append(web)
        wait_ready(web, args.web_port, "/api/qp/session", {
            "role": "local_owner", "runtime_mode": "local_research", "authenticated": True,
        })
        print(f"本地工作台：http://{HOST}:{args.web_port}/（按 Ctrl+C 停止）", flush=True)
        print(f"数据目录：{directory}", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(0.4)
        failed = next(process for process in processes if process.returncode is not None)
        raise RuntimeError(f"本地服务已退出（退出码 {failed.returncode}）。")
    finally:
        for process in reversed(processes):
            stop(process)


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


def main():
    args = parse_args()
    if os.name != "nt":
        os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        directory = data_dir(args.data_dir)
        with lock_data_dir(directory):
            run(args, directory)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"QuantPilot AI：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
