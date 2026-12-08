"""健康检查要如实报告评分预热进度（监控与首屏都依赖它）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

import database
from main import app


def test_health_exposes_score_warmup():
    database.init_db()
    response = TestClient(app).get("/api/settings/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["database_connected"] is True
    warm = body.get("score_warmup")
    assert isinstance(warm, dict), body
    assert {"running", "total", "done", "failed"} <= set(warm), warm
    assert isinstance(warm["done"], int)
    assert warm["total"] >= 0
