"""第十轮修复回归：R10-15 多人访客空间防误操作主库、R10-16 首次并发初始化、R10-17 旧库启动迁移兼容。

所有测试均显式把 YJM_DB_PATH 指向临时目录，绝不触碰仓库默认 backend/data/classroom.db。
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

# 在 conftest 已设置临时 YJM_DB_PATH 后尽早绑定全局 engine，后续临时改环境变量不影响主 engine
from app.classroom.db import Base  # noqa: E402,F401
from app.classroom import models as _models  # noqa: E402,F401

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_REPO_DB = (BACKEND_DIR / "data" / "classroom.db").resolve()
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
MIGRATIONS_DIR = BACKEND_DIR / "migrations"

BIZ_TABLES_AT_0005 = [
    "classrooms", "children", "calendar_days", "day_confirmations",
    "attendance_records", "audit_logs", "leave_segments", "print_records",
    "sickness_followups", "contact_logs", "month_configs",
    "afterschool_assessments", "refund_adjustments", "print_batches",
]


@pytest.fixture(scope="module", autouse=True)
def _guard_default_db_untouched():
    before = None
    if DEFAULT_REPO_DB.exists():
        st = DEFAULT_REPO_DB.stat()
        before = (st.st_size, st.st_mtime_ns)
    yield
    after = None
    if DEFAULT_REPO_DB.exists():
        st = DEFAULT_REPO_DB.stat()
        after = (st.st_size, st.st_mtime_ns)
    assert after == before, "测试不得修改仓库默认 classroom.db"


def _url_for(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


def _alembic_cfg(target: Path) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    url = _url_for(target)
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["url"] = url
    return cfg


def _alembic_with_env(target: Path, fn) -> None:
    prev = os.environ.get("YJM_DB_PATH")
    os.environ["YJM_DB_PATH"] = str(target)
    try:
        fn()
    finally:
        if prev is None:
            os.environ.pop("YJM_DB_PATH", None)
        else:
            os.environ["YJM_DB_PATH"] = prev


def _upgrade_to(target: Path, revision: str, monkeypatch=None) -> None:
    _alembic_with_env(target, lambda: command.upgrade(_alembic_cfg(target), revision))


def _exec_many(conn: sqlite3.Connection, table: str, cols: list[str], rows: list[tuple]) -> None:
    col_sql = ", ".join(cols)
    marks = ", ".join("?" for _ in cols)
    conn.executemany(f'INSERT INTO "{table}" ({col_sql}) VALUES ({marks})', rows)


def _build_0005_db(target: Path, monkeypatch, revision: str = "0005") -> dict:
    """用 Alembic 升到指定历史版本，再按该版本 schema 用原生 SQL 写入合成历史数据。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    _upgrade_to(target, revision, monkeypatch)
    conn = sqlite3.connect(str(target))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert ver == revision, f"目标版本应为 {revision}，实际 {ver}"

        _exec_many(conn, "classrooms",
                   ["id", "name", "teacher_name", "semester", "school_year", "demo_focus_date"],
                   [(1, "中一班(历史旧库)", "林老师", "2026秋季", "2026-2027", "2026-09-25")])

        child_rows = []
        names = [("K01", "甲甲", "男"), ("K02", "乙乙", "女"), ("K03", "丙丙", "男"), ("K04", "丁丁", "男")]
        for idx, (code, name, gender) in enumerate(names, start=1):
            child_rows.append((
                idx, code, name, gender, f"2020-0{idx}-1{idx}", 1,
                "2026-09-01", "active", f"{name}妈妈", f"1380000000{idx}",
                f"{name}爸爸", "招行尾号", "paid", 1 if idx in (3, 4) else 0,
                1 if idx == 4 else 0, "enrolled", "verified" if idx != 2 else "pending",
                f"原备注-{code}", "2026-09-30" if idx == 1 else None,
            ))
        child_cols = [
            "id", "code", "name", "gender", "birth_date", "classroom_id", "enroll_date",
            "status", "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
            "payment_status", "afterschool_enrolled", "afterschool_paid", "insurance_status",
            "refund_account_verified", "note",
        ] + (["exit_date"] if revision >= "0005" else [])
        _exec_many(conn, "children", child_cols, child_rows)

        cal_rows, conf_rows, att_rows = [], [], []
        d = date(2026, 9, 1)
        cid = 0
        aid = 0
        while d <= date(2026, 9, 30):
            cid += 1
            is_work = 1 if d.weekday() < 5 else 0
            cal_rows.append((cid, d.isoformat(), is_work, f"J{cid:02d}" if is_work else "", ""))
            if is_work and d.isoformat() <= "2026-09-22":
                conf_rows.append((len(conf_rows) + 1, d.isoformat(), f"{d.isoformat()} 08:30:00", "林老师"))
            if d.isoformat() <= "2026-09-25" or is_work:
                for ch in (1, 2, 3, 4):
                    aid += 1
                    att_rows.append((aid, ch, d.isoformat(), "sick" if (ch == 3 and 18 <= d.day <= 21) else "present",
                                     "present" if ch != 2 or d.day != 10 else "personal"))
            d += timedelta(days=1)
        _exec_many(conn, "calendar_days", ["id", "date", "is_workday", "day_code", "note"], cal_rows)
        _exec_many(conn, "day_confirmations", ["id", "date", "confirmed_at", "confirmed_by"], conf_rows)
        _exec_many(conn, "attendance_records", ["id", "child_id", "date", "am_status", "pm_status"], att_rows)

        _exec_many(conn, "leave_segments",
                   ["id", "code", "child_id", "leave_type", "reason", "start_date", "end_date",
                    "scope", "receiver_teacher", "apply_status", "print_status", "content_version",
                    "active", "merged_into", "created_at", "updated_at"],
                   [
                       (1, "LS-0001", 1, "sick", "发热咳嗽", "2026-09-18", "2026-09-21", "full", "林老师",
                        "registered", "printed", 2, 1, "", "2026-09-18 07:00:00", "2026-09-18 08:00:00"),
                       (2, "LS-0002", 2, "personal", "家中事务", "2026-09-10", "2026-09-10", "am", "林老师",
                        "approved", "printed", 1, 1, "", "2026-09-09 17:00:00", "2026-09-09 17:00:00"),
                       (3, "LS-0003", 3, "sick", "流涕观察", "2026-09-22", "2026-09-25", "full", "林老师",
                        "registered", "reprint_needed", 2, 1, "", "2026-09-21 18:00:00", "2026-09-22 09:00:00"),
                   ])
        _exec_many(conn, "print_records",
                   ["id", "segment_id", "printed_at", "printed_by", "pages", "result",
                    "content_version", "content_json", "note"],
                   [
                       (1, 1, "2026-09-18 08:10:00", "林老师", 1, "success", 2, '{"code":"LS-0001","v":2}', "单张已印"),
                       (2, 2, "2026-09-09 17:20:00", "林老师", 1, "success", 1, '{"code":"LS-0002","v":1}', "原纸面快照"),
                   ])
        _exec_many(conn, "sickness_followups",
                   ["id", "child_id", "date", "event_id", "reason", "medical_status", "current_condition",
                    "parent_name", "caller_teacher", "remark", "status", "segment_code"],
                   [
                       (1, 1, "2026-09-18", 101, "发热咳嗽", "yes", "已退烧", "甲甲妈妈", "王老师",
                        "多喝水", "tracking", "LS-0001"),
                       (2, 3, "2026-09-22", 102, "流涕观察", "unknown", "待随访", "丙丙妈妈", "",
                        "", "tracking", "LS-0003"),
                   ])
        _exec_many(conn, "contact_logs",
                   ["id", "followup_id", "occurred_at", "teacher", "outcome", "parent_name",
                    "feedback", "medical_status", "next_reminder", "note", "submission_id"],
                   [
                       (1, 1, "2026-09-18 10:00:00", "王老师", "connected", "甲甲妈妈",
                        "已电话确认体温38度", "yes", "2026-09-19", "原电访备注", "sub-hist-001"),
                       (2, 2, "2026-09-22 10:30:00", "赵老师", "not_connected", "丙丙妈妈",
                        "无人接听", "unknown", None, "继续联系", "sub-hist-002"),
                   ])
        _exec_many(conn, "month_configs",
                   ["id", "month", "meal_rate_cents", "workdays", "care_base_cents",
                    "afterschool_fee_cents", "care_tiers", "rule_version"],
                   [(1, "2026-09", 1000, 21, 57200, 10000, json.dumps([{"ratio": 0.5, "min_days": 10}]), "v1"),
                    (2, "2026-10", 1000, 18, 57200, 10000, json.dumps([]), "v1")])
        _exec_many(conn, "afterschool_assessments",
                   ["id", "child_id", "month", "count", "zero_confirmed", "assessed_at", "assessed_by", "note"],
                   [(1, 3, "2026-09", 14, 0, "2026-09-24 15:00:00", "林老师", "原晚托核定"),
                    (2, 4, "2026-09", 15, 1, "2026-09-24 15:01:00", "林老师", "丁核定15次")])
        refund_rows = [
            (1, "meal", 1, "2026-09", 5000, 3000, "病假退费调整", "原退费明细一", "2026-09-22 12:00:00", "林老师"),
            (2, "afterschool", 4, "2026-09", 10000, 10526, "晚托核定差额", "原晚托明细", "2026-09-24 15:02:00", "林老师"),
        ]
        refund_cols = ["id", "category", "child_id", "month", "before_cents", "after_cents",
                       "reason", "detail", "created_at", "operator"]
        if revision >= "0006":
            refund_rows = [r + ("原规则依据:" + r[6],) for r in refund_rows]
            refund_cols.append("rule_basis")
        _exec_many(conn, "refund_adjustments", refund_cols, refund_rows)
        _exec_many(conn, "audit_logs",
                   ["id", "entity", "entity_id", "action", "before_json", "after_json", "operator", "created_at"],
                   [(i, "attendance", f"2026-09-0{i}", "confirm", "{}", '{"ok":true}', "林老师",
                     f"2026-09-0{i} 08:31:00") for i in range(1, 6)])
        _exec_many(conn, "print_batches",
                   ["id", "month", "created_at", "created_by", "pages_json", "status"],
                   [
                       (1, "2026-09", "2026-09-24 11:00:00", "林老师",
                        json.dumps([{"page": 1, "result": None, "notes": [
                            {"segment_id": 3, "code": "LS-0003", "content_version": 2, "payload": {"v": 2}}
                        ]}], ensure_ascii=False), "pending"),
                       (2, "2026-09", "2026-09-20 11:00:00", "林老师",
                        json.dumps([{"page": 1, "result": "success", "notes": [
                            {"segment_id": 1, "code": "LS-0001", "content_version": 2, "payload": {"v": 2}}
                        ]}], ensure_ascii=False), "done"),
                   ])
        conn.commit()
        fk_errs = conn.execute("PRAGMA foreign_key_check").fetchall()
        assert fk_errs == [], f"合成 0005 库外键应完整: {fk_errs}"
        return _snapshot_db(target)
    finally:
        conn.close()


def _snapshot_db(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        tables = sorted(
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
            )
        )
        snap = {}
        for t in tables:
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
            rows = conn.execute(f'SELECT * FROM "{t}" ORDER BY id').fetchall()
            snap[t] = (cols, rows)
        return snap
    finally:
        conn.close()


def _assert_history_preserved(before: dict, after: dict) -> None:
    for table, (cols, rows) in before.items():
        assert table in after, f"原表 {table} 不得丢失"
        new_cols, new_rows = after[table]
        assert len(new_rows) == len(rows), f"{table} 行数应保持 {len(rows)}，实际 {len(new_rows)}"
        idx_map = [new_cols.index(c) for c in cols if c in new_cols]
        present_cols = [c for c in cols if c in new_cols]
        assert set(cols) == set(present_cols), f"{table} 原列不得缺失"
        old_norm = sorted(tuple(r) for r in rows)
        new_norm = sorted(tuple(r[i] for i in idx_map) for r in new_rows)
        assert new_norm == old_norm, f"{table} 原有列值发生变化"


def _assert_at_head(path: Path) -> None:
    from app.classroom.db import Base
    from app.classroom import models  # noqa: F401

    eng = create_engine(_url_for(path))
    try:
        with eng.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
            assert current, "迁移后 alembic_version 不得为空"
        script = ScriptDirectory(str(MIGRATIONS_DIR))
        heads = set(script.get_heads())
        assert current in heads, f"alembic_version={current} 不在当前 head={heads}"
        # metadata 中每张表和每个列都应存在
        with eng.connect() as conn:
            for table in Base.metadata.sorted_tables:
                db_cols = {r[1] for r in conn.exec_driver_sql(f'PRAGMA table_info("{table.name}")').fetchall()}
                expected_cols = {c.name for c in table.columns}
                assert expected_cols <= db_cols, f"{table.name} 缺少列: {expected_cols - db_cols}"
    finally:
        eng.dispose()


def _subprocess_env(db_path: Path, extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.pop("YJM_VISITOR_MODE", None)
    env["YJM_DB_PATH"] = str(db_path)
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if extra:
        env.update(extra)
    return env


def _start_app_via_testclient(db_path: Path) -> subprocess.CompletedProcess:
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as c:\n"
        "    m = c.get('/api/meta'); assert m.status_code == 200, m.text\n"
        "    r = c.get('/api/refunds', params={'month': '2026-09'}); assert r.status_code == 200, r.text\n"
        "    h = c.get('/api/health'); assert h.status_code == 200, h.text\n"
        "print('STARTUP_OK')\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(BACKEND_DIR), env=_subprocess_env(db_path),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )


# ── R10-17 旧库启动迁移兼容 ──

def test_r10_17_0005_legacy_startup_preserves_history(monkeypatch, tmp_path):
    db_path = tmp_path / "legacy-0005.db"
    snap = _build_0005_db(db_path, monkeypatch, "0005")
    assert set(snap.keys()) == set(BIZ_TABLES_AT_0005)
    assert conn_count(db_path, "print_batches", "status='pending'") == 1

    res = _start_app_via_testclient(db_path)
    assert res.returncode == 0, f"0005 旧库直接启动失败：\n{res.stdout}\n{res.stderr}"

    after = _snapshot_db(db_path)
    _assert_history_preserved(snap, after)
    assert conn_count(db_path, "print_batches", "status='pending'") == 1
    _assert_at_head(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        name, epoch = conn.execute("SELECT name, demo_epoch FROM classrooms").fetchone()
        assert name == "中一班(历史旧库)" and epoch == 1, "旧库不得被重新 seed 或重置演示轮次"
        basis = [r[0] for r in conn.execute("SELECT rule_basis FROM refund_adjustments ORDER BY id")]
        assert basis == ["", ""]
        tokens = [r[0] for r in conn.execute("SELECT confirm_token FROM print_batches ORDER BY id")]
        assert tokens == ["", ""]
    finally:
        conn.close()

    # 再次重启幂等：不重新 seed、行数不变
    res2 = _start_app_via_testclient(db_path)
    assert res2.returncode == 0, res2.stderr
    _assert_history_preserved(snap, _snapshot_db(db_path))


def conn_count(db_path: Path, table: str, where: str = "1=1") -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]
    finally:
        conn.close()


def test_r10_17_0006_legacy_startup_and_0005_programmatic_helper(monkeypatch, tmp_path):
    # 0006 合成库通过 app 启动迁移
    db6 = tmp_path / "legacy-0006.db"
    snap6 = _build_0006_with_basis(db6, monkeypatch)
    res = _start_app_via_testclient(db6)
    assert res.returncode == 0, f"0006 旧库直接启动失败：\n{res.stdout}\n{res.stderr}"
    after6 = _snapshot_db(db6)
    _assert_history_preserved(snap6, after6)
    # rule_basis 非空旧值保留
    idx_basis = after6["refund_adjustments"][0].index("rule_basis")
    assert [r[idx_basis] for r in sorted(after6["refund_adjustments"][1], key=lambda r: r[0])] == [
        "原规则依据:病假退费调整", "原规则依据:晚托核定差额"
    ]
    _assert_at_head(db6)

    # 程序化辅助 upgrade_database_to_head 直接作用于 0005 库
    from app.classroom.db_migrate import upgrade_database_to_head

    db5 = tmp_path / "programmatic-0005.db"
    snap5 = _build_0005_db(db5, monkeypatch, "0005")
    upgrade_database_to_head(_url_for(db5))
    _assert_history_preserved(snap5, _snapshot_db(db5))
    _assert_at_head(db5)


def _build_0006_with_basis(db6: Path, monkeypatch) -> dict:
    return _build_0005_db(db6, monkeypatch, "0006")


def test_r10_17_0007_continue_and_uvicorn_startup(monkeypatch, tmp_path):
    db7 = tmp_path / "existing-0007.db"
    snap7 = _build_0007_db(db7, monkeypatch)
    res = _start_app_via_testclient(db7)
    assert res.returncode == 0, res.stderr
    after7 = _snapshot_db(db7)
    _assert_history_preserved(snap7, after7)
    _assert_at_head(db7)
    # demo_epoch 非默认值保留（未被 reset）
    conn = sqlite3.connect(str(db7))
    try:
        assert conn.execute("SELECT demo_epoch FROM classrooms").fetchone()[0] == 6
    finally:
        conn.close()

    # 真实 uvicorn 启动路径（app.config.json 方式）同样自动迁移并可服务
    db_uv = tmp_path / "uvicorn-0005.db"
    snap_uv = _build_0005_db(db_uv, monkeypatch, "0005")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(BACKEND_DIR),
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR), env=_subprocess_env(db_uv),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    )
    try:
        import urllib.request
        deadline = time.time() + 30
        ok_meta = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=2) as r:
                    body = json.loads(r.read().decode("utf-8"))
                    assert r.status == 200 and body["class_name"] == "中一班(历史旧库)"
                    ok_meta = True
                    break
            except Exception:
                time.sleep(0.3)
        out = proc.stdout.read() if proc.poll() is not None else ""
        assert ok_meta, f"uvicorn 未正常提供 0005 迁移后服务:\n{out}"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/refunds?month=2026-09", timeout=5) as r:
            assert r.status == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        if proc.stdout:
            proc.stdout.close()
    _assert_history_preserved(snap_uv, _snapshot_db(db_uv))
    _assert_at_head(db_uv)


def _build_0007_db(db7: Path, monkeypatch) -> dict:
    _build_0005_db(db7, monkeypatch, "0005")
    _upgrade_to(db7, "0007")
    conn = sqlite3.connect(str(db7))
    try:
        conn.execute("UPDATE classrooms SET demo_epoch=6, name='0007已有班级'")
        conn.commit()
    finally:
        conn.close()
    return _snapshot_db(db7)


def test_r10_17_createall_unstamped_complete_db_startup(monkeypatch, tmp_path):
    """conftest 等通过 Base.metadata.create_all 建好且字段完整的未 stamp 库：启动不报错、不重置、并补齐 stamp。"""
    db_path = tmp_path / "createall-unstamped.db"
    code = (
        "from app.classroom.db import Base, SessionLocal, engine\n"
        "from app.classroom import models\n"
        "from app.classroom.services import demo_service\n"
        "Base.metadata.create_all(engine)\n"
        "with SessionLocal() as db:\n"
        "    demo_service.reset(db)\n"
        "    db.commit()\n"
        "    c = db.query(models.Classroom).first()\n"
        "    c.name = '自建未stamp标记'; c.demo_epoch = 9\n"
        "    db.commit()\n"
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as client:\n"
        "    m = client.get('/api/meta')\n"
        "    assert m.status_code == 200, m.text\n"
        "    assert m.json()['class_name'] == '自建未stamp标记', m.text\n"
        "with TestClient(app) as client2:\n"
        "    assert client2.get('/api/meta').json()['class_name'] == '自建未stamp标记'\n"
        "print('UNSTAMPED_OK')\n"
    )
    res = subprocess.run(
        [sys.executable, "-c", code], cwd=str(BACKEND_DIR), env=_subprocess_env(db_path),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert res.returncode == 0, f"create_all 未 stamp 库启动失败：\n{res.stdout}\n{res.stderr}"
    _assert_at_head(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute("SELECT COUNT(*) FROM alembic_version").fetchone()[0] == 1
        assert conn.execute("SELECT demo_epoch FROM classrooms").fetchone()[0] == 9
    finally:
        conn.close()


def test_r10_17_alembic_cli_prefers_yjm_db_path(monkeypatch, tmp_path):
    """命令行 alembic upgrade head：YJM_DB_PATH 覆盖 ini 的 sqlalchemy.url，不误迁 ini 指向库。"""
    target = tmp_path / "cli-target.db"
    decoy = tmp_path / "ini-decoy.db"
    _build_0005_db(target, monkeypatch, "0005")

    ini_copy = tmp_path / "alembic-cli.ini"
    text = ALEMBIC_INI.read_text(encoding="utf-8")
    text = text.replace("script_location = migrations", f"script_location = {MIGRATIONS_DIR.as_posix()}")
    text = text.replace("sqlalchemy.url = sqlite:///./data/classroom.db", f"sqlalchemy.url = {_url_for(decoy)}")
    ini_copy.write_text(text, encoding="utf-8")

    res = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ini_copy), "upgrade", "head"],
        cwd=str(tmp_path), env=_subprocess_env(target),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert res.returncode == 0, f"CLI alembic 迁移失败：\n{res.stdout}\n{res.stderr}"
    _assert_at_head(target)
    # decoy 不应被创建（或若 ini url 生效则会创建 decoy）
    assert not decoy.exists(), "YJM_DB_PATH 应覆盖 ini 中的 sqlalchemy.url，不得误迁 ini 指向库"


def test_r10_17_unstamped_legacy_visitor_db_upgraded_without_reseed(visitor_env, monkeypatch):
    """旧版 visitor_session_factory 用 create_all 建库（无 alembic_version）：重启后补迁移且不重置进度。"""
    client, db_mod, vdir = visitor_env
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    vid = "old-unstamped-visitor"
    vpath = vdir / f"visitor-{vid}.db"
    vpath.parent.mkdir(parents=True, exist_ok=True)
    # 先构造 0007 结构的库并写入进度，再删除版本表模拟旧版 create_all 未 stamp 的访客库
    prev = os.environ.get("YJM_DB_PATH")
    os.environ["YJM_DB_PATH"] = str(vpath)
    try:
        command.upgrade(_alembic_cfg(vpath), "0007")
    finally:
        if prev is None:
            os.environ.pop("YJM_DB_PATH", None)
        else:
            os.environ["YJM_DB_PATH"] = prev
    conn = sqlite3.connect(str(vpath))
    try:
        conn.execute(
            "INSERT INTO classrooms (id,name,teacher_name,semester,school_year,demo_focus_date,demo_epoch) "
            "VALUES (1,'旧访客未stamp进度','林老师','2026秋季','2026-2027','2026-09-25',7)"
        )
        conn.execute("DROP TABLE alembic_version")
        conn.commit()
    finally:
        conn.close()

    h = {"X-YJM-Visitor": vid}
    r = client.get("/api/meta", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["class_name"] == "旧访客未stamp进度"
    assert conn_epoch(vpath) == 7
    _assert_at_head(vpath)


# ── R10-15 多人模式访客身份与主库隔离 ──

@pytest.fixture()
def visitor_env(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main as main_mod
    from app.classroom import db as db_mod

    main_db = Path(db_mod.engine.url.database).resolve()
    assert main_db != DEFAULT_REPO_DB, "测试主库必须指向临时库而非仓库默认库"

    vdir = tmp_path / "visitors"
    monkeypatch.setenv("YJM_VISITOR_DB_DIR", str(vdir))
    db_mod._visitor_sessions.clear()
    with TestClient(main_mod.app) as c:
        yield c, db_mod, vdir
    db_mod._visitor_sessions.clear()


def test_r10_15_single_mode_behavior_unchanged(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.delenv("YJM_VISITOR_MODE", raising=False)
    r = client.get("/api/meta")
    assert r.status_code == 200 and r.json()["visitor_mode"] is False
    # 单人模式带访客头忽略，仍用主库
    r_h = client.get("/api/meta", headers={"X-YJM-Visitor": "ignored-header"})
    assert r_h.status_code == 200 and r_h.json()["visitor_mode"] is False
    assert not (vdir / "visitor-ignored-header.db").exists()

    # 单人主库持久化正常：确认休息/考勤写入主库，重置可恢复
    r1 = client.post("/api/demo/reset", headers={"X-YJM-Visitor": "ignored-header"})
    assert r1.status_code == 200
    c2 = client.post("/api/attendance/confirm", json={"date": "2026-09-25", "operator": "林老师"})
    assert c2.status_code == 200
    assert client.get("/api/attendance/day", params={"date": "2026-09-25"}).json()["confirmed"] is True
    client.post("/api/demo/reset")  # 恢复主库演示基线


def test_r10_15_multi_mode_rejects_headless_business_and_reset(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.delenv("YJM_VISITOR_MODE", raising=False)
    # 单人主库先确认考勤（复刻任务书 R10-15 场景）
    client.post("/api/demo/reset")
    r_conf = client.post("/api/attendance/confirm", json={"date": "2026-09-25", "operator": "林老师"})
    assert r_conf.status_code == 200
    assert client.get("/api/attendance/day", params={"date": "2026-09-25"}).json()["confirmed"] is True

    main_file = Path(db_mod.engine.url.database)
    main_hash_before = hashlib.sha256(main_file.read_bytes()).hexdigest()
    main_meta = client.get("/api/meta").json()

    child_row = client.get("/api/children").json()["rows"][0]
    put_payload = {k: child_row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid",
        "insurance_status", "refund_account_verified", "note",
    )}

    monkeypatch.setenv("YJM_VISITOR_MODE", "1")

    # 健康检查白名单无需访客头
    assert client.get("/api/health").status_code == 200

    # 无访客头的各类业务请求一律拒绝，绝不回落主库
    no_head_calls = [
        ("GET", "/api/meta", None),
        ("GET", "/api/overview", None),
        ("GET", "/api/refunds", {"month": "2026-09"}),
        ("GET", "/api/children", None),
        ("POST", "/api/demo/reset", {}),
        ("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"}),
        ("PUT", f"/api/children/{child_row['id']}", put_payload),
    ]
    for method, url, payload in no_head_calls:
        kw = {"params": payload} if method == "GET" and payload else ({"json": payload} if payload is not None else {})
        resp = client.request(method, url, **kw)
        assert resp.status_code == 400, f"{method} {url} 无访客头不应放行，实际 {resp.status_code}: {resp.text}"
        assert "演示空间初始化失败" in resp.json().get("detail", ""), resp.text

    # 空串/纯空格头也拒绝
    for bad in ("", "   "):
        resp = client.get("/api/meta", headers={"X-YJM-Visitor": bad})
        assert resp.status_code == 400 and "演示空间初始化失败" in resp.json()["detail"]

    # 非法格式访客头拒绝
    for bad in ("../hack", "a b", "a" * 65, "x;drop"):
        resp = client.post("/api/demo/reset", headers={"X-YJM-Visitor": bad})
        assert resp.status_code == 400

    # 直接单测 get_db 对 DELETE 等其他方法同样拒绝
    req = Request({"type": "http", "method": "DELETE", "path": "/api/children/1", "headers": []})
    with pytest.raises(HTTPException):
        next(db_mod.get_db(req))

    # 主库完全未被改动（字节哈希与确认状态、demo_epoch 均不变）
    main_hash_after = hashlib.sha256(main_file.read_bytes()).hexdigest()
    assert main_hash_after == main_hash_before, "多人模式下无头请求不得写入主库"
    assert client.get("/api/attendance/day", params={"date": "2026-09-25"}).status_code == 400

    # 切回单人模式后，原 07/考勤确认仍是已确认，未被访客或无头重置打回草稿
    monkeypatch.delenv("YJM_VISITOR_MODE", raising=False)
    assert client.get("/api/attendance/day", params={"date": "2026-09-25"}).json()["confirmed"] is True
    assert client.get("/api/meta").json()["class_name"] == main_meta["class_name"]
    client.post("/api/demo/reset")


def test_r10_15_visitor_reset_only_own_space_and_epoch(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.delenv("YJM_VISITOR_MODE", raising=False)
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": "2026-09-25", "operator": "林老师"})
    main_epoch_before = conn_epoch(db_mod.engine.url.database)

    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    ha = {"X-YJM-Visitor": "r10-owner-a"}
    hb = {"X-YJM-Visitor": "r10-owner-b"}

    assert client.get("/api/meta", headers=ha).status_code == 200
    assert client.get("/api/meta", headers=hb).status_code == 200
    assert client.post("/api/attendance/confirm", headers=ha,
                       json={"date": "2026-09-25", "operator": "林老师"}).status_code == 200
    a_file = vdir / "visitor-r10-owner-a.db"
    b_file = vdir / "visitor-r10-owner-b.db"
    epoch_a1 = conn_epoch(a_file)
    epoch_b1 = conn_epoch(b_file)

    # 刷新（重复请求）保留进度
    assert client.get("/api/attendance/day", headers=ha, params={"date": "2026-09-25"}).json()["confirmed"] is True
    assert client.get("/api/attendance/day", headers=hb, params={"date": "2026-09-25"}).json()["confirmed"] is False

    # A 重置只影响 A 并递增自己的 demo_epoch
    r = client.post("/api/demo/reset", headers=ha)
    assert r.status_code == 200
    assert conn_epoch(a_file) == epoch_a1 + 1
    assert conn_epoch(b_file) == epoch_b1
    assert conn_epoch(db_mod.engine.url.database) == main_epoch_before
    assert client.get("/api/attendance/day", headers=ha, params={"date": "2026-09-25"}).json()["confirmed"] is False

    monkeypatch.delenv("YJM_VISITOR_MODE", raising=False)
    assert client.get("/api/attendance/day", params={"date": "2026-09-25"}).json()["confirmed"] is True
    client.post("/api/demo/reset")


def conn_epoch(db_file) -> int:
    conn = sqlite3.connect(str(db_file))
    try:
        return conn.execute("SELECT demo_epoch FROM classrooms").fetchone()[0]
    finally:
        conn.close()


# ── R10-16 访客库首次并发初始化与失败恢复 ──

def test_r10_16_concurrent_first_meta_and_overview_many_rounds(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    for rnd in range(10):
        vid = f"cc-{rnd}-{uuid4().hex[:10]}"
        h = {"X-YJM-Visitor": vid}
        barrier = threading.Barrier(2)

        def call(path):
            barrier.wait(timeout=10)
            return client.get(path, headers=h)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(call, "/api/meta")
            f2 = pool.submit(call, "/api/overview")
            r1, r2 = f1.result(timeout=30), f2.result(timeout=30)
        assert r1.status_code == 200 and r2.status_code == 200, f"{r1.text} / {r2.text}"
        assert r1.json()["visitor_mode"] is True and r1.json()["visitor_id"] == vid
        children = client.get("/api/children", headers=h).json()["rows"]
        assert r1.json()["class_name"] and r1.json()["class_name"] == r2.json()["meta"]["class_name"]
        assert len(children) > 0
        assert conn_epoch(vdir / f"visitor-{vid}.db") == 2


def test_r10_16_concurrent_multi_reads_and_multi_visitors(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")

    # 同一新访客并发多个业务读取
    vid = f"multi-{uuid4().hex[:8]}"
    h = {"X-YJM-Visitor": vid}
    paths = [
        "/api/meta", "/api/overview", "/api/children",
        "/api/refunds?month=2026-09", "/api/leaves?month=2026-09",
        "/api/leaves/queue?month=2026-09", "/api/sickness?date_from=2026-09-21&date_to=2026-09-25",
        "/api/meta", "/api/overview", "/api/children",
    ]
    barrier = threading.Barrier(len(paths))

    def fetch(p):
        barrier.wait(timeout=15)
        r = client.get(p, headers=h)
        return p, r.status_code, r.json()

    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        results = list(pool.map(fetch, paths))
    assert all(code == 200 for _, code, _ in results), [(p, c, b) for p, c, b in results if c != 200]
    children_count = next(len(b["rows"]) for p, _, b in results if p == "/api/children")
    overview_meta = [b["meta"]["class_name"] for p, _, b in results if p == "/api/overview"]
    meta_name = [b["class_name"] for p, _, b in results if p == "/api/meta"]
    assert all(n == meta_name[0] for n in overview_meta)
    assert children_count > 0

    # 不同访客并发首次访问互不干扰
    vids = [f"vpar-{i}-{uuid4().hex[:6]}" for i in range(8)]
    vbarrier = threading.Barrier(len(vids))

    def first_visit(v):
        vbarrier.wait(timeout=15)
        return v, client.get("/api/meta", headers={"X-YJM-Visitor": v}).status_code

    with ThreadPoolExecutor(max_workers=len(vids)) as pool:
        out = list(pool.map(first_visit, vids))
    assert all(code == 200 for _, code in out)
    for v in vids:
        assert (vdir / f"visitor-{v}.db").exists()
        assert v in db_mod._visitor_sessions


def test_r10_16_init_failure_not_cached_retry_recovers(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    from app.classroom.services import demo_service

    orig_reset = demo_service.reset
    calls = {"n": 0}

    def flaky_reset(db):
        calls["n"] += 1
        if calls["n"] == 1:
            db.add(__import__("app.classroom.models", fromlist=["CalendarDay"]).CalendarDay(
                date=date(2030, 1, 1), is_workday=True, day_code="X", note="partial"))
            db.flush()
            raise RuntimeError("模拟样例写入中途失败")
        return orig_reset(db)

    monkeypatch.setattr(demo_service, "reset", flaky_reset)
    vid = "retry-fail-1"
    with pytest.raises(Exception):
        db_mod.visitor_session_factory(vid)
    assert vid not in db_mod._visitor_sessions, "初始化失败不得写入缓存"
    # 半成品新文件已清理或下次幂等恢复
    monkeypatch.setattr(demo_service, "reset", orig_reset)

    f1 = db_mod.visitor_session_factory(vid)
    assert vid in db_mod._visitor_sessions
    f2 = db_mod.visitor_session_factory(vid)
    assert f1 is f2, "成功后复用缓存 factory，不重建库"
    r = client.get("/api/meta", headers={"X-YJM-Visitor": vid})
    assert r.status_code == 200
    assert conn_count(vdir / f"visitor-{vid}.db", "calendar_days",
                      "date='2030-01-01'") == 0, "失败事务必须回滚，不得残留半成品数据"


def test_r10_16_simulated_restart_preserves_visitor_progress(visitor_env, monkeypatch):
    client, db_mod, vdir = visitor_env
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    vid = "persist-restart-1"
    h = {"X-YJM-Visitor": vid}
    assert client.get("/api/meta", headers=h).status_code == 200

    # 修改进度并记录 demo_epoch
    assert client.post("/api/attendance/confirm", headers=h,
                       json={"date": "2026-09-25", "operator": "林老师"}).status_code == 200
    epoch_before = conn_epoch(vdir / f"visitor-{vid}.db")
    factory_before = db_mod._visitor_sessions[vid]

    # 模拟服务重启：清空内存缓存
    db_mod._visitor_sessions.clear()
    assert client.get("/api/meta", headers=h).status_code == 200
    assert db_mod._visitor_sessions[vid] is not factory_before
    assert conn_epoch(vdir / f"visitor-{vid}.db") == epoch_before, "重启不得重 seed 清空进度"
    assert client.get("/api/attendance/day", headers=h, params={"date": "2026-09-25"}).json()["confirmed"] is True
