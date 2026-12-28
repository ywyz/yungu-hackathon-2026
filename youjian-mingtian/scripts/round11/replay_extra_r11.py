# -*- coding: utf-8 -*-
"""R11 补充实测：
1. 真实 uvicorn HTTP 套接字并发（非 TestClient）晚托核定与伙食单价配置：核对最终流水条数、差额总和与基准链路；
2. start.bat 前置迁移模块入口 `python -B -m app.classroom.db_migrate` 在无版本表 0005/0006/0007、已 stamp、空库、相对路径与未知结构上的实际执行；
3. Codex docs/reaudit-round10/browser.py 修后复跑输出留存。

全部使用全新系统临时目录与虚构数据，结束后关闭自起服务，不触碰默认库。
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
PY = BACKEND / ".venv" / "Scripts" / "python.exe"
EV = ROOT / "docs" / "round11-evidence"
(EV / "codex-replays").mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def req(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")


def run_live_concurrency(work: Path) -> dict:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    db = work / "live-main.db"
    log_path = work / "live-uvicorn.log"
    fh = open(log_path, "wb")
    env = {**os.environ, "YJM_DB_PATH": str(db), "YJM_VISITOR_MODE": "0",
           "YJM_VISITOR_DB_DIR": str(work / "visitors"), "PYTHONUTF8": "1"}
    proc = subprocess.Popen([str(PY), "-B", "-m", "uvicorn", "app.main:app",
                             "--app-dir", str(BACKEND), "--host", "127.0.0.1", "--port", str(port)],
                            cwd=str(BACKEND), env=env, stdout=fh, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("live uvicorn 未就绪")

        kids = {x["code"]: x["id"] for x in req(base, "GET", "/api/children")[1]["rows"]}
        k4 = kids["K04"]
        assess_rounds = []
        for i in range(15):
            assert req(base, "POST", "/api/demo/reset", {})[0] == 200
            b = Barrier(2)

            def one(_):
                b.wait(timeout=5)
                return req(base, "POST", "/api/afterschool/assess",
                           {"child_id": k4, "month": "2026-09", "count": 15, "zero_confirmed": False})[0]

            with ThreadPoolExecutor(2) as pool:
                codes = list(pool.map(one, range(2)))
            adjs = [a for a in req(base, "GET", "/api/refunds?month=2026-09")[1]["adjustments"]
                    if a["category"] == "afterschool"]
            assess_rounds.append({"round": i, "http": codes, "adj_count": len(adjs),
                                  "diff_sum": sum(a["diff_cents"] for a in adjs)})

        cfg_rounds = []
        for i in range(15):
            assert req(base, "POST", "/api/demo/reset", {})[0] == 200
            b = Barrier(2)

            def one_cfg(_):
                b.wait(timeout=5)
                return req(base, "PUT", "/api/settings/month-config?month=2026-09",
                           {"meal_rate_cents": 1100})[0]

            with ThreadPoolExecutor(2) as pool:
                codes = list(pool.map(one_cfg, range(2)))
            adjs = [a for a in req(base, "GET", "/api/refunds?month=2026-09")[1]["adjustments"]
                    if a["category"] == "meal"]
            cfg_rounds.append({"round": i, "http": codes, "adj_count": len(adjs),
                               "diff_sum": sum(a["diff_cents"] for a in adjs)})

        # 不同值并发：K04 同时改 15 与 16 -> 结果必须形成连续链（before 衔接 after），净差额等于最终金额-初始金额
        chain_cases = []
        for i in range(8):
            assert req(base, "POST", "/api/demo/reset", {})[0] == 200
            b = Barrier(2)

            def one_diff(cnt):
                b.wait(timeout=5)
                return req(base, "POST", "/api/afterschool/assess",
                           {"child_id": k4, "month": "2026-09", "count": cnt, "zero_confirmed": False})[0]

            with ThreadPoolExecutor(2) as pool:
                futs = [pool.submit(one_diff, 15), pool.submit(one_diff, 16)]
                codes = [f.result() for f in futs]
            data = req(base, "GET", "/api/refunds?month=2026-09")[1]
            adjs = sorted([a for a in data["adjustments"] if a["category"] == "afterschool"],
                          key=lambda a: a["id"])
            k4row = next(r for r in data["afterschool"]["rows"] if r["child_code"] == "K04")
            chain_ok = (
                codes == [200, 200] and len(adjs) == 2
                and adjs[1]["before_cents"] == adjs[0]["after_cents"]
                and sum(a["diff_cents"] for a in adjs) == k4row["amount_cents"] - 7368
                and k4row["count"] in (15, 16)
            )
            chain_cases.append({"round": i, "http": codes, "final_count": k4row["count"],
                                "pairs": [(a["before_cents"], a["after_cents"]) for a in adjs],
                                "chain_ok": chain_ok})

        sqlite_ok = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            integrity = sqlite_ok.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            sqlite_ok.close()
        return {
            "assess_15_rounds": assess_rounds,
            "assess_all_single_entry_527": all(r["adj_count"] == 1 and r["diff_sum"] == 527 and r["http"] == [200, 200] for r in assess_rounds),
            "config_15_rounds": cfg_rounds,
            "config_all_two_entries_1600": all(r["adj_count"] == 2 and r["diff_sum"] == 1600 and r["http"] == [200, 200] for r in cfg_rounds),
            "different_values_chain": chain_cases,
            "different_values_chain_ok": all(c["chain_ok"] for c in chain_cases),
            "integrity_check": integrity,
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        fh.close()


def run_bat_migration_module(work: Path) -> dict:
    # 从 GBK start.bat 读取真实前置迁移行
    bat_text = (ROOT / "scripts" / "start.bat").read_bytes().decode("gbk")
    bat_lines = [l.strip() for l in bat_text.splitlines() if "db_migrate" in l]
    results: dict = {"bat_migration_lines": bat_lines, "cases": {}}

    from alembic import command
    from alembic.config import Config

    def mk_db(path: Path, rev: str | None, stamp_table: bool = True, weird: bool = False) -> None:
        if weird:
            with sqlite3.connect(str(path)) as conn:
                conn.execute("CREATE TABLE custom_only (v TEXT)")
                conn.execute("INSERT INTO custom_only VALUES ('KEEP')")
            return
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        url = f"sqlite:///{path.resolve().as_posix()}"
        cfg.set_main_option("sqlalchemy.url", url)
        cfg.attributes["url"] = url
        cfg.attributes["configure_logging"] = False
        command.upgrade(cfg, rev or "0007")
        with sqlite3.connect(str(path)) as conn:
            conn.execute("INSERT INTO classrooms (id, name, teacher_name, semester, school_year, demo_focus_date) VALUES (1, 'BAT测试班', '林老师', '秋', '2026', '2026-09-25')")
            conn.execute("INSERT INTO print_batches (month, created_at, created_by, pages_json, status) VALUES ('2026-09', '2026-12-01 09:00:00', 'BAT_MARK', '[]', 'pending')")
            if not stamp_table:
                conn.execute("DROP TABLE alembic_version")
            conn.commit()

    cases = [
        ("unstamped_0005", "0005", False, False),
        ("unstamped_0006", "0006", False, False),
        ("unstamped_0007", "0007", False, False),
        ("stamped_0007", "0007", True, False),
        ("fresh_empty", None, True, False),
        ("unknown_unversioned", None, False, True),
    ]
    for name, rev, stamped, weird in cases:
        cdir = work / name
        cdir.mkdir(parents=True, exist_ok=True)
        db_path = cdir / "data.db"
        if not (name == "fresh_empty"):
            mk_db(db_path, rev, stamped, weird)
        else:
            db_path.touch()  # 0 字节空文件由 Alembic 正常建表
        r = subprocess.run([str(PY), "-B", "-X", "utf8", "-m", "app.classroom.db_migrate"],
                           cwd=str(BACKEND), env={**os.environ, "PYTHONPATH": str(BACKEND),
                                                  "YJM_DB_PATH": str(db_path), "PYTHONUTF8": "1"},
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        with sqlite3.connect(str(db_path)) as conn:
            tables = {x[0] for x in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] if "alembic_version" in tables and conn.execute("SELECT COUNT(*) FROM alembic_version").fetchone()[0] else None
            if weird:
                kept = conn.execute("SELECT v FROM custom_only").fetchall() == [("KEEP",)]
                ok = r.returncode != 0 and kept and ver != "0008"
            else:
                cls = conn.execute("SELECT name FROM classrooms").fetchone()
                batches = conn.execute("SELECT COUNT(*) FROM print_batches WHERE created_by='BAT_MARK'").fetchone()[0]
                expected_cls = None if name == "fresh_empty" else "BAT测试班"
                # 模块只负责迁移不负责 seed；空库迁移后 classrooms 为空表，由应用启动 seed
                ok = (r.returncode == 0 and ver == "0008"
                      and ((name == "fresh_empty" and cls is None and batches == 0)
                           or (cls and cls[0] == expected_cls and batches == 1)))
            results["cases"][name] = {"returncode": r.returncode, "version": ver, "ok": bool(ok),
                                      "stderr_tail": r.stderr[-300:]}

    # 相对 YJM_DB_PATH 从前端/应用根目录等价 cwd 运行模块，确认不另建 backend 同名库
    rel_dir = work / "rel-cwd"
    rel_dir.mkdir()
    rel_name = "rel-bat-mod.db"
    r = subprocess.run([str(PY), "-B", "-X", "utf8", "-m", "app.classroom.db_migrate"],
                       cwd=str(rel_dir), env={**os.environ, "PYTHONPATH": str(BACKEND),
                                              "YJM_DB_PATH": rel_name, "PYTHONUTF8": "1"},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    with sqlite3.connect(str(rel_dir / rel_name)) as conn:
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    results["cases"]["relative_cwd"] = {
        "returncode": r.returncode, "version": ver,
        "in_cwd": (rel_dir / rel_name).is_file(),
        "stray_in_backend": (BACKEND / rel_name).exists(),
        "ok": r.returncode == 0 and ver == "0008" and not (BACKEND / rel_name).exists(),
    }
    results["all_ok"] = bool(bat_lines) and all(c["ok"] for c in results["cases"].values())
    return results


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="yjm-r11-extra-"))
    out = {}
    out["live_http_finance_concurrency"] = run_live_concurrency(work)
    out["bat_migration_module"] = run_bat_migration_module(work)

    # Codex browser.py 修后复跑并留存
    p = subprocess.run([str(PY), "-B", "-X", "utf8", str(ROOT.parent / "docs/reaudit-round10/browser.py")],
                       cwd=str(ROOT.parent), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180)
    (EV / "codex-replays" / "browser-after.txt").write_text(
        f"exit={p.returncode}\n{p.stdout}\nSTDERR:\n{p.stderr}", encoding="utf-8")
    out["codex_browser_py"] = {"returncode": p.returncode, "stdout_lines": p.stdout.strip().splitlines()}

    out["all_ok"] = (
        out["live_http_finance_concurrency"]["assess_all_single_entry_527"]
        and out["live_http_finance_concurrency"]["config_all_two_entries_1600"]
        and out["live_http_finance_concurrency"]["different_values_chain_ok"]
        and out["live_http_finance_concurrency"]["integrity_check"] == "ok"
        and out["bat_migration_module"]["all_ok"]
        and out["codex_browser_py"]["returncode"] == 0
    )
    (EV / "extra-r11-verifications.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": out["all_ok"],
                      "live_assess_ok": out["live_http_finance_concurrency"]["assess_all_single_entry_527"],
                      "live_cfg_ok": out["live_http_finance_concurrency"]["config_all_two_entries_1600"],
                      "live_chain_ok": out["live_http_finance_concurrency"]["different_values_chain_ok"],
                      "bat_ok": out["bat_migration_module"]["all_ok"],
                      "browser_py_code": p.returncode}, ensure_ascii=False), flush=True)
    return 0 if out["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
