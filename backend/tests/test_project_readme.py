"""Keep the repository introduction useful to developers choosing the project."""

import json
import re
from pathlib import Path

import pytest


def test_project_readme_names_the_frontend_and_backend_frameworks():
    root = Path(__file__).resolve().parents[2]
    frontend_manifest = root / "frontend" / "package.json"
    if not frontend_manifest.is_file():
        pytest.skip("此检查适用于包含网页端的完整仓库")

    readme = (root / "README.md").read_text(encoding="utf-8").casefold()
    packages = json.loads(frontend_manifest.read_text(encoding="utf-8"))["dependencies"]
    requirements = (root / "backend" / "requirements.txt").read_text(encoding="utf-8")

    if "next" in packages:
        assert re.search(r"\bnext\.?js\b", readme), "请在 README 中介绍网页框架 Next.js 的用途"
    if re.search(r"(?im)^fastapi(?:\W|$)", requirements):
        assert "fastapi" in readme, "请在 README 中介绍服务端框架 FastAPI 的用途"
