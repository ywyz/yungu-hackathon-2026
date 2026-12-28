"""第十二轮回归：R12-09 无版本表旧库结构识别统一（应用启动/访客库/start.bat前置模块/CLI）。

全部在 pytest 独立 tmp_path 合成库中测试，绝不触碰仓库默认库。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_SRC = BACKEND_DIR / "app"

PROBE_APP = r"""
from fastapi.testclient import TestClient
from app.main import app
import json
with TestClient(app, raise_server_exceptions=False) as c:
    note = c.get("/api/leaves/3/note").json()
    fields = {k: note[k] for k in ("segment_uid", "content_version", "demo_epoch")}
    resp = c.post("/api/leaves/3/print", json=dict(**fields, pages=1, result="success"))
    print(json.dumps([c.get("/api/meta").status_code, resp.status_code]))
"""

PROBE_VISITOR = r"""
import json
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app, raise_server_exceptions=False) as c:
    r = c.get("/api/meta", headers={"X-YJM-Visitor": "BadSchemaV"})
    print(json.dumps(r.status_code))
"""

PROBE_FACTORY = r"""
from app.classroom.db import visitor_session_factory
visitor_session_factory("BadSchemaV")
print("SHOULD_NOT_REACH")
"""


@pytest.fixture(scope="module")
def r12_schema_sandbox(tmp_path_factory):
    """准备一份健康 0008 临时母本及代码副本，供各合成异常库复制。"""
    tmp = tmp_path_factory.mktemp("r12-schema-sandbox")
    for sub in ("app", "migrations"):
        shutil.copytree(BACKEND_DIR / sub, tmp / "backend" / sub,
                        ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
    for rel in ("fixtures/demo.json", "backend/alembic.ini"):
        src = BACKEND_DIR.parent / "fixtures" / "demo.json" if rel.startswith("fixtures") else BACKEND_DIR / "alembic.ini"
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    healthy = tmp / "healthy.db"
    r = _invoke(tmp, healthy, "-c", "from app.main import _ensure_schema_and_seed; _ensure_schema_and_seed()")
    assert r.returncode == 0, r.stderr
    return tmp


def _invoke(root: Path, db_path: Path, *args: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, YJM_DB_PATH=str(db_path), YJM_VISITOR_MODE="0",
               YJM_VISITOR_DB_DIR=str(root / "visitors"), PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH="")
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, "-B", "-X", "utf8", *args], env=env,
                          cwd=str(root / "backend"), capture_output=True, encoding="utf-8",
                          errors="replace", timeout=60)


def _state(db_path: Path) -> dict:
    with sqlite3.connect(db_path) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        v = [r[0] for r in con.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in tables else []
        uid_unique = any(
            x[2] and [a[2] for a in con.execute(f"PRAGMA index_info('{x[1]}')")] == ["segment_uid"]
            for x in con.execute("PRAGMA index_list(leave_segments)")
        )
        marker = con.execute("SELECT name FROM classrooms LIMIT 1").fetchone()
        return {"version": v, "uid_unique": uid_unique, "marker": marker}


CORRUPTIONS = {
    "extra_required": "ALTER TABLE print_records ADD COLUMN external_ref TEXT NOT NULL",
    "missing_unique": "DROP INDEX uq_leave_segments_segment_uid",
}


@pytest.mark.parametrize("case,sql", list(CORRUPTIONS.items()))
def test_r12_09_unstamped_incompatible_schema_rejected_by_all_entries(r12_schema_sandbox, case, sql):
    root = r12_schema_sandbox
    for entry, cmd in (
        ("cli", ["-m", "alembic", "upgrade", "head"]),
        ("prestart", ["-m", "app.classroom.db_migrate"]),
        ("app", ["-c", PROBE_APP]),
    ):
        dest = root / f"{case}-{entry}-bad.db"
        shutil.copyfile(root / "healthy.db", dest)
        with sqlite3.connect(dest) as con:
            con.execute("DROP TABLE alembic_version")
            con.execute(sql)
            con.execute("UPDATE classrooms SET name='KEEP_MARKER_12' WHERE id=1")
            con.commit()
        r = _invoke(root, dest, *cmd)
        st = _state(dest)
        assert r.returncode != 0, f"{case}/{entry} 不应识别成功：exit={r.returncode}, state={st}"
        assert st["version"] != ["0008"], f"{case}/{entry} 不得盲目写入 0008：{st}"
        assert st["uid_unique"] is False or case == "extra_required"  # 未擅自改表加回索引
        assert st["marker"] == ("KEEP_MARKER_12",), f"{case}/{entry} 业务数据被改动：{st}"


@pytest.mark.parametrize("case,sql", list(CORRUPTIONS.items()))
def test_r12_09_stamped_0008_incompatible_schema_also_rejected_consistently(r12_schema_sandbox, case, sql):
    root = r12_schema_sandbox
    for entry, cmd in (
        ("cli", ["-m", "alembic", "upgrade", "head"]),
        ("prestart", ["-m", "app.classroom.db_migrate"]),
        ("app", ["-c", PROBE_APP]),
    ):
        dest = root / f"stamped-{case}-{entry}.db"
        shutil.copyfile(root / "healthy.db", dest)
        with sqlite3.connect(dest) as con:
            assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
            con.execute(sql)
            con.execute("UPDATE classrooms SET name='STAMPED_KEEP_12' WHERE id=1")
            con.commit()
        r = _invoke(root, dest, *cmd)
        st = _state(dest)
        assert r.returncode != 0, f"已 stamp 但结构损坏的 {case}/{entry} 必须明确停止：state={st}"
        assert st["marker"] == ("STAMPED_KEEP_12",)


def test_r12_09_visitor_db_with_incompatible_schema_returns_503_and_keeps_file(r12_schema_sandbox):
    root = r12_schema_sandbox
    vdir = root / "visitors"
    vdir.mkdir(exist_ok=True)
    vpath = vdir / "visitor-BadSchemaV.db"
    shutil.copyfile(root / "healthy.db", vpath)
    with sqlite3.connect(vpath) as con:
        con.execute("DROP TABLE alembic_version")
        con.execute(CORRUPTIONS["missing_unique"])
        con.commit()

    env = {"YJM_VISITOR_MODE": "1", "YJM_VISITOR_DB_DIR": str(vdir), "YJM_DB_PATH": str(root / "main-unrelated.db")}
    r1 = _invoke(root, vpath, "-c", PROBE_VISITOR, extra_env=env)
    assert r1.returncode == 0, r1.stderr
    assert json.loads(r1.stdout.strip().splitlines()[-1]) == 503, r1.stdout
    r2 = _invoke(root, vpath, "-c", PROBE_FACTORY, extra_env=env)
    assert r2.returncode != 0 and "SHOULD_NOT_REACH" not in r2.stdout

    st = _state(vpath)
    assert st["version"] == [], f"访客异常结构库不得写入版本号：{st}"
    assert st["marker"] is not None and vpath.exists()


def test_r12_09_supported_unstamped_and_repeated_startup_and_create_all_shape(r12_schema_sandbox):
    root = r12_schema_sandbox
    # 1) 健康无版本表 0008 三入口识别 + 重复启动
    for entry, cmd in (
        ("cli", ["-m", "alembic", "upgrade", "head"]),
        ("prestart", ["-m", "app.classroom.db_migrate"]),
        ("app", ["-c", PROBE_APP]),
    ):
        dest = root / f"ok-unstamped-{entry}.db"
        shutil.copyfile(root / "healthy.db", dest)
        with sqlite3.connect(dest) as con:
            con.execute("DROP TABLE alembic_version")
            con.commit()
        r1 = _invoke(root, dest, *cmd)
        assert r1.returncode == 0, (entry, r1.stderr)
        assert _state(dest)["version"] == ["0008"] and _state(dest)["uid_unique"] is True
        r2 = _invoke(root, dest, *cmd)  # 重复执行幂等
        assert r2.returncode == 0 and _state(dest)["version"] == ["0008"]
        if entry == "app":
            assert json.loads(r1.stdout.strip().splitlines()[-1]) == [200, 200]

    # 2) metadata create_all 未 stamp 的健康 0008 库也可识别并升级
    dest_ca = root / "create-all-unstamped.db"
    r = _invoke(root, dest_ca, "-c",
                "from app.classroom.db import Base, engine; from app.classroom import models; Base.metadata.create_all(engine)")
    assert r.returncode == 0, r.stderr
    r_up = _invoke(root, dest_ca, "-m", "app.classroom.db_migrate")
    assert r_up.returncode == 0, r_up.stderr
    assert _state(dest_ca)["version"] == ["0008"] and _state(dest_ca)["uid_unique"] is True

    # 3) 健康 0005/0006/0007 无版本表库仍正常升级到 0008
    for rev in ("0005", "0006", "0007"):
        dest_h = root / f"healthy-{rev}-unstamped.db"
        r_rev = _invoke(root, dest_h, "-m", "alembic", "upgrade", rev)
        assert r_rev.returncode == 0, r_rev.stderr
        with sqlite3.connect(dest_h) as con:
            con.execute("INSERT INTO classrooms (name, teacher_name, semester, school_year, demo_focus_date) "
                        "VALUES ('OLD_HIST_12', '林老师', '2026', '2026', '2026-09-25')")
            con.execute("DROP TABLE alembic_version")
            con.commit()
        r_ok = _invoke(root, dest_h, "-m", "app.classroom.db_migrate")
        assert r_ok.returncode == 0, (rev, r_ok.stderr)
        st = _state(dest_h)
        assert st["version"] == ["0008"] and st["uid_unique"] is True
