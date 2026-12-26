"""测试环境：临时数据库 + 演示数据。必须在导入 app 之前设置 YJM_DB_PATH。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

_TMP = Path(tempfile.mkdtemp(prefix="yjm-test-"))
os.environ["YJM_DB_PATH"] = str(_TMP / "test.db")

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.classroom.db import Base, SessionLocal, engine
    from app.classroom import models  # noqa: F401 — 注册全部模型
    from app.classroom.services import demo_service
    from app.main import app

    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        demo_service.reset(db)
        db.commit()

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fresh_client(client):
    """每个用例独立重置演示数据。"""
    client.post("/api/demo/reset")
    yield client
