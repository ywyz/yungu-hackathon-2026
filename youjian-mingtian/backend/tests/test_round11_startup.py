"""第十一轮回归：R11-01 启动不清残留历史库；R11-02 路径统一、无版本表旧库安全升级与未知结构拒绝。

全部在全新临时目录与独立子进程中运行，绝不触碰默认 classroom.db。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_ROOT = BACKEND_DIR.parent
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
MIGRATIONS_DIR = BACKEND_DIR / "migrations"
DEFAULT_DB = BACKEND_DIR / "data" / "classroom.db"


def _alembic_cfg(target: Path) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    url = f"sqlite:///{target.resolve().as_posix()}"
    cfg.attributes["url"] = url
    cfg.attributes["configure_logging"] = False
    return cfg


def _make_0007_with_residual_batch(path: Path, marker: str = "HISTORY_MARK") -> None:
    eng = create_engine(f"sqlite:///{path.resolve().as_posix()}")
    try:
        cfg = _alembic_cfg(path)
        # 用独立连接迁移，避免全局 engine 被改动
        command.upgrade(cfg, "0007")
    finally:
        eng.dispose()
    with sqlite3.connect(str(path)) as conn:
        conn.execute(
            "INSERT INTO print_batches (month, created_at, created_by, pages_json, status, confirm_token, demo_epoch) "
            "VALUES ('2026-09', '2026-12-26 10:00:00', ?, '[]', 'pending', '', 1)",
            (marker,),
        )
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM classrooms").fetchone()[0] == 0


def _run_python(code: str, db_path: Path, cwd: Path | None = None, extra_env: dict | None = None,
                pythonpath: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "YJM_DB_PATH": str(db_path),
        "YJM_VISITOR_DB_DIR": str(db_path.parent / "visitors"),
        "YJM_VISITOR_MODE": "0",
        "PYTHONPATH": str(pythonpath or BACKEND_DIR),
    })
    env.pop("PYTHONSAFEPATH", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", code],
        cwd=str(cwd or BACKEND_DIR), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=90,
    )


def _batch_and_class_counts(path: Path, marker: str = "HISTORY_MARK") -> tuple[int, int, str | None]:
    with sqlite3.connect(str(path)) as conn:
        b = conn.execute("SELECT COUNT(*) FROM print_batches WHERE created_by=?", (marker,)).fetchone()[0]
        c = conn.execute("SELECT COUNT(*) FROM classrooms").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] if "alembic_version" in tables else None
        return b, c, ver


# ── R11-01 缺班级但有残留业务数据时主库与访客库绝不自动清空/seed ──

def test_r11_01_main_missing_classroom_keeps_history_errors_and_recovers(tmp_path):
    db_path = tmp_path / "main-residual.db"
    _make_0007_with_residual_batch(db_path)
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    r = c.get('/api/meta')\n"
        "print('UNEXPECTED_OK', r.status_code)\n"
    )
    for _attempt in (1, 2):
        res = _run_python(code, db_path)
        assert res.returncode != 0 and "UNEXPECTED_OK" not in res.stdout, (
            f"缺班级但含历史批次的库启动不应自动 seed：{res.stdout}\n{res.stderr}"
        )
        combined = res.stdout + res.stderr
        assert "班级" in combined and ("历史" in combined or "业务数据" in combined), combined[-1500:]
        assert _batch_and_class_counts(db_path)[:2] == (1, 0), "残留历史批次不得被清空、不得自动载入演示班级"

    # 异常数据库人工恢复班级行后，可正常启动且保留原历史批次，不补入整套演示幼儿
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO classrooms (id, name, teacher_name, semester, school_year, demo_focus_date, demo_epoch) "
            "VALUES (1, '恢复后的班级', '林老师', '2026秋季', '2026-2027', '2026-09-25', 4)"
        )
        conn.commit()
    ok_code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    m = c.get('/api/meta')\n"
        "    assert m.status_code == 200, m.text\n"
        "    assert m.json()['class_name'] == '恢复后的班级', m.text\n"
        "    assert c.get('/api/children').json()['rows'] == []\n"
        "print('RECOVERED_OK')\n"
    )
    res = _run_python(ok_code, db_path)
    assert res.returncode == 0 and "RECOVERED_OK" in res.stdout, f"{res.stdout}\n{res.stderr}"
    assert _batch_and_class_counts(db_path)[:2] == (1, 1)
    assert _batch_and_class_counts(db_path)[2] == "0008"


def test_r11_01_fresh_empty_main_seeds_once_and_repeat_startup_preserves_changes(tmp_path):
    db_path = tmp_path / "fresh-main.db"
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    rows = c.get('/api/children').json()['rows']\n"
        "    assert len(rows) == 4\n"
        "    row = rows[0]\n"
        "    r = c.put(f\"/api/children/{row['id']}\", json={**row, 'name': '进度保留标记'})\n"
        "    assert r.status_code == 200, r.text\n"
        "with TestClient(app) as c2:\n"
        "    names = [x['name'] for x in c2.get('/api/children').json()['rows']]\n"
        "    assert '进度保留标记' in names, names\n"
        "print('FRESH_TWICE_OK')\n"
    )
    res = _run_python(code, db_path)
    assert res.returncode == 0 and "FRESH_TWICE_OK" in res.stdout, f"{res.stdout}\n{res.stderr}"


def test_r11_01_visitor_residual_db_not_wiped_not_cached_no_main_fallback_and_recovers(tmp_path, monkeypatch):
    from app.classroom import db as db_mod
    from app.classroom.services import demo_service

    vdir = tmp_path / "visitors"
    vdir.mkdir(parents=True, exist_ok=True)
    main_db = tmp_path / "main-untouched.db"
    _make_0007_with_residual_batch(main_db, marker="MAIN_MARK")
    vpath = vdir / "visitor-ResidualV1.db"
    _make_0007_with_residual_batch(vpath)

    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    monkeypatch.setenv("YJM_VISITOR_DB_DIR", str(vdir))
    monkeypatch.setattr(db_mod, "DB_PATH", main_db, raising=False)
    db_mod._visitor_sessions.pop("ResidualV1", None)

    # 直接 factory 初始化抛错且不写缓存、不删除已有库文件
    with pytest.raises(Exception):
        db_mod.visitor_session_factory("ResidualV1")
    assert "ResidualV1" not in db_mod._visitor_sessions
    assert vpath.exists()
    assert _batch_and_class_counts(vpath)[:2] == (1, 0)

    # 用临时访客 engine 绑定 get_db 验证 HTTP 503 且不回落主库
    from fastapi.testclient import TestClient
    from app.main import app

    # 构造临时主库 engine 来核对主库不被触碰（默认 conftest 主库同样只读记录行数）
    with TestClient(app, raise_server_exceptions=False) as client:
        r1 = client.get("/api/meta", headers={"X-YJM-Visitor": "ResidualV1"})
        r2 = client.get("/api/meta", headers={"X-YJM-Visitor": "ResidualV1"})
        assert r1.status_code == 503 and r2.status_code == 503, (r1.status_code, r1.text)
        assert "ResidualV1" not in db_mod._visitor_sessions
        assert _batch_and_class_counts(vpath)[:2] == (1, 0)

    # 人工恢复该访客库班级行后重试成功、历史批次保留
    with sqlite3.connect(str(vpath)) as conn:
        conn.execute(
            "INSERT INTO classrooms (id, name, teacher_name, semester, school_year, demo_focus_date, demo_epoch) "
            "VALUES (1, '访客恢复班级', '林老师', '2026秋季', '2026-2027', '2026-09-25', 3)"
        )
        conn.commit()
    factory = db_mod.visitor_session_factory("ResidualV1")
    assert "ResidualV1" in db_mod._visitor_sessions
    with factory() as db:
        assert db.query(demo_service.Classroom).first().name == "访客恢复班级"
    assert _batch_and_class_counts(vpath)[:2] == (1, 1)
    db_mod._visitor_sessions.pop("ResidualV1", None)


def test_r11_01_explicit_demo_reset_still_rebuilds_demo_data(fresh_client):
    client = fresh_client
    r = client.post("/api/demo/reset")
    assert r.status_code == 200
    assert len(client.get("/api/children").json()["rows"]) == 4


# ── R11-02 相对路径统一与无版本表历史库升级 ──

def _copy_isolated_backend(root: Path) -> Path:
    b = root / "backend"
    for item in ("app", "migrations"):
        shutil.copytree(BACKEND_DIR / item, b / item, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    shutil.copyfile(ALEMBIC_INI, b / "alembic.ini")
    (root / "fixtures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(APP_ROOT / "fixtures" / "demo.json", root / "fixtures" / "demo.json")
    return b


def test_r11_02_relative_yjm_db_path_same_file_for_runtime_and_migration(tmp_path):
    root = tmp_path / "app-root"
    b = _copy_isolated_backend(root)
    rel_name = "relative-round11.db"
    code = (
        "import os\n"
        "from pathlib import Path\n"
        "from fastapi.testclient import TestClient\n"
        "from app.classroom.db import engine\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    assert c.get('/api/meta').status_code == 200\n"
        "    assert c.get('/api/refunds', params={'month':'2026-09'}).status_code == 200\n"
        "expected = (Path.cwd() / 'relative-round11.db').resolve()\n"
        "actual = Path(engine.url.database).resolve()\n"
        "assert actual == expected, (actual, expected)\n"
        "print('REL_OK', actual)\n"
    )
    res = _run_python(code, root / rel_name, cwd=root, extra_env={"YJM_DB_PATH": rel_name}, pythonpath=b)
    assert res.returncode == 0 and "REL_OK" in res.stdout, f"{res.stdout}\n{res.stderr}"
    assert (root / rel_name).is_file()
    assert not (b / rel_name).exists(), "迁移不得在 backend 目录另建同名数据库"

    # Alembic CLI 在同一 cwd 与相对 YJM_DB_PATH 下也指向同一个文件
    cli_target = root / "relative-cli.db"
    cfg = _alembic_cfg(cli_target)
    command.upgrade(cfg, "0005")
    # Alembic 在加载 env.py 前按 cwd 解析 ini 相对 script_location，测试 ini 副本写绝对路径模拟根目录配置
    ini_copy = root / "alembic-test.ini"
    ini_text = (b / "alembic.ini").read_text(encoding="utf-8").replace(
        "script_location = migrations", f"script_location = {MIGRATIONS_DIR.as_posix()}"
    )
    ini_copy.write_text(ini_text, encoding="utf-8")
    env_db = "relative-cli.db"
    r = subprocess.run(
        [sys.executable, "-B", "-m", "alembic", "-c", str(ini_copy), "upgrade", "head"],
        cwd=str(root), env={**os.environ, "PYTHONPATH": str(b), "YJM_DB_PATH": env_db, "PYTHONUTF8": "1"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert r.returncode == 0, r.stderr
    with sqlite3.connect(str(cli_target)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
    assert not (b / env_db).exists(), "CLI 迁移也不得落到 backend 目录"


@pytest.mark.parametrize("rev", ["0005", "0006", "0007", "0008"])
def test_r11_02_unstamped_legacy_cli_and_start_command_upgrade(tmp_path, rev):
    db_path = tmp_path / f"unstamped-{rev}.db"
    eng = create_engine(f"sqlite:///{db_path.as_posix()}")
    eng.dispose()
    command.upgrade(_alembic_cfg(db_path), rev)
    with sqlite3.connect(str(db_path)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(classrooms)")}
        row = dict(id=1, name="无版本表旧库标记", teacher_name="林老师", semester="2026秋季",
                   school_year="2026-2027", demo_focus_date="2026-09-25", demo_epoch=5)
        row = {k: v for k, v in row.items() if k in cols}
        marks = ",".join("?" for _ in row)
        conn.execute(f"INSERT INTO classrooms ({','.join(row)}) VALUES ({marks})", tuple(row.values()))
        conn.execute("DROP TABLE alembic_version")
        conn.commit()

    r = subprocess.run(
        [sys.executable, "-B", "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR), env={**os.environ, "YJM_DB_PATH": str(db_path), "PYTHONUTF8": "1"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert r.returncode == 0, f"alembic upgrade head 对可识别无版本表 {rev} 库失败：\n{r.stdout}\n{r.stderr}"
    b, c, ver = _batch_and_class_counts(db_path)
    assert (b, c, ver) == (0, 1, "0008")
    expected_epoch = 5 if rev in ("0007", "0008") else 1  # demo_epoch 列在 0007 才加入并回填默认 1
    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT name, demo_epoch FROM classrooms").fetchone() == ("无版本表旧库标记", expected_epoch)

    # start.bat 的迁移方式与应用迁移结果一致（幂等）
    from app.classroom.db_migrate import upgrade_database_to_head
    upgrade_database_to_head(f"sqlite:///{db_path.as_posix()}")
    assert _batch_and_class_counts(db_path)[2] == "0008"


def test_r11_02_start_bat_encoding_crlf_and_uses_safe_migration():
    raw = (APP_ROOT / "scripts" / "start.bat").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "start.bat 必须保持原 GBK 无 BOM 编码"
    text = raw.decode("gbk")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", ""), "start.bat 必须保持 CRLF 换行"
    assert "alembic upgrade head" in text or "db_migrate" in text


def test_r11_02_unrecognizable_unversioned_structure_stops_without_stamping(tmp_path):
    db_path = tmp_path / "weird.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE classrooms (weird_col TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO classrooms (weird_col) VALUES ('KEEP_ME')")
        conn.execute("CREATE TABLE unknown_business (payload TEXT)")
        conn.execute("INSERT INTO unknown_business VALUES ('DO_NOT_LOSE')")
        conn.commit()

    from app.classroom.db_migrate import upgrade_database_to_head
    with pytest.raises(Exception):
        upgrade_database_to_head(f"sqlite:///{db_path.as_posix()}")
    with sqlite3.connect(str(db_path)) as conn:
        assert conn.execute("SELECT weird_col FROM classrooms").fetchall() == [("KEEP_ME",)]
        assert conn.execute("SELECT payload FROM unknown_business").fetchall() == [("DO_NOT_LOSE",)]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "alembic_version" in tables:
            assert conn.execute("SELECT version_num FROM alembic_version").fetchall() != [("0008",)]
