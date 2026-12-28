"""第十二轮回归：R12-07 晚托结算月份班籍资格、R12-08 退费差额与考勤并发确认。"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier

from app.classroom.db import SessionLocal
from app.classroom.models import AttendanceRecord, DayConfirmation, RefundAdjustment

MONTH = "2026-09"
D = "2026-09-25"


def _children_rows(c):
    return c.get("/api/children").json()["rows"]


def _edit(c, cid, **changes):
    row = next(x for x in _children_rows(c) if x["id"] == cid)
    r = c.put(f"/api/children/{cid}", json=row | changes)
    assert r.status_code == 200, r.text


def _verify_accounts(c):
    for cid in (3, 4):
        _edit(c, cid, refund_account_verified="verified")


def _assess(c, cid, month, n):
    return c.post("/api/afterschool/assess", json={
        "child_id": cid, "month": month, "count": n, "zero_confirmed": (n == 0),
    })


def _fees(c, month=MONTH):
    r = c.get(f"/api/refunds?month={month}")
    assert r.status_code == 200, r.text
    return r.json()


# ── R12-07 晚托核定未正确判断结算月份班籍 ──


def test_r12_07_unenrolled_next_month_child_excluded_from_september(fresh_client):
    c = fresh_client
    _verify_accounts(c)
    r_create = c.post("/api/children", json={
        "code": "K05", "name": "Test", "status": "active", "enroll_date": "2026-10-09",
        "afterschool_enrolled": True, "afterschool_paid": True, "refund_account_verified": "verified",
    })
    assert r_create.status_code == 200, r_create.text
    k05_id = r_create.json()["id"]

    before = _fees(c)
    assert before["afterschool"]["total_cents"] == 10526
    r = _assess(c, k05_id, "2026-09", 19)
    assert 400 <= r.status_code < 500, f"尚未入园的 9 月不得核定晚托，实际 {r.status_code}"

    after = _fees(c)
    assert after["afterschool"]["total_cents"] == before["afterschool"]["total_cents"] == 10526
    assert all(row["child_id"] != k05_id for row in after["afterschool"]["rows"])
    assert after["afterschool"]["finalizable"] is True
    # 09 号表与首页口径一致
    rep09 = c.get(f"/api/reports/09?month=2026-09").json()
    assert all(row["child_id"] != k05_id for row in rep09["rows"])
    assert rep09["total_cents"] == 10526 and rep09["finalizable"] is True
    ov = c.get("/api/overview?date=2026-09-25").json()
    month_item = next(x for x in ov["todos"]["month_end"] if x["label"] == "晚托已缴费未核定人数")
    assert month_item["value"] == 0, f"首页 9 月晚托待核人数不得计入未入园 K05：{month_item}"
    # 未写入核定记录到数据库
    from app.classroom.models import AfterschoolAssessment
    with SessionLocal() as s:
        assert s.query(AfterschoolAssessment).filter(
            AfterschoolAssessment.child_id == k05_id, AfterschoolAssessment.month == "2026-09"
        ).count() == 0


def test_r12_07_exit_october_not_assessable_in_november_and_future_exit_keeps_november(fresh_client):
    c = fresh_client
    _verify_accounts(c)
    # 复现二：K04 于 10/1 离园，11 月核定 21 次必须拒绝且不增 09 金额、不定案
    _edit(c, 4, status="left", exit_date="2026-10-01")
    assert _assess(c, 3, "2026-11", 0).status_code == 200
    nov_before = c.get("/api/reports/09?month=2026-11").json()
    r_late = _assess(c, 4, "2026-11", 21)
    assert 400 <= r_late.status_code < 500, f"已离园后的 11 月不得核定，实际 {r_late.status_code}"
    nov_after = c.get("/api/reports/09?month=2026-11").json()
    assert nov_after["total_cents"] == nov_before["total_cents"]
    assert all(row["child_id"] != 4 for row in nov_after["rows"])
    assert c.get("/api/refunds?month=2026-11").json()["afterschool"]["total_cents"] == nov_before["total_cents"]

    # 复现三：K04 离园日期 12/1，11 月仍应参与核定名单（未来离园不得提前影响历史/前月）
    c.post("/api/demo/reset")
    _verify_accounts(c)
    _edit(c, 4, status="left", exit_date="2026-12-01")
    codes_nov = [x["child_code"] for x in c.get("/api/reports/09?month=2026-11").json()["rows"]]
    assert "K04" in codes_nov and "K03" in codes_nov, codes_nov
    assert _assess(c, 4, "2026-11", 21).status_code == 200
    # 12 月已离园（12/1 起原班班籍无效）：12 月服务层参与名单同样不含 K04
    from app.classroom.services import refund_service
    with SessionLocal() as s:
        dec_codes = [x.code for x in refund_service.afterschool_participants(s, "2026-12")]
    assert "K04" not in dec_codes

    # 合法历史核定保留：K04 离园后 9 月（生效前月份）原核定与金额不删除
    c.post("/api/demo/reset")
    assert c.get("/api/reports/09?month=2026-09").json()["total_cents"] == 10526
    _edit(c, 4, status="left", exit_date="2026-10-15")
    sep09 = c.get("/api/reports/09?month=2026-09").json()
    assert "K04" in [x["child_code"] for x in sep09["rows"]] and sep09["total_cents"] == 10526


# ── R12-08 问题一/二：退费差额与流水核对 ──


def test_r12_08_late_fee_paid_toggle_preserves_baseline_and_logs_full_2105_diff(fresh_client):
    c = fresh_client
    _verify_accounts(c)
    before = _fees(c)
    assert before["afterschool"]["total_cents"] == 10526
    assert before["care"]["rows"] and next(r for r in before["care"]["rows"] if r["child_id"] == 4)["amount_cents"] == 28600

    _edit(c, 4, afterschool_paid=False)
    mid1 = _fees(c)
    assert mid1["afterschool"]["total_cents"] == 3158  # K04 暂不计入，K03 仍 3158
    assert c.put(f"/api/settings/month-config?month={MONTH}", json={"afterschool_fee_cents": 12000}).status_code == 200
    _edit(c, 4, afterschool_paid=True)
    after = _fees(c)

    assert after["afterschool"]["total_cents"] - before["afterschool"]["total_cents"] == 2105
    # 个人金额、合计金额与流水净额一致
    for code, expected_net in (("K03", 3789 - 3158), ("K04", 8842 - 7368)):
        rows = [a for a in after["adjustments"] if a["category"] == "afterschool" and a["child_code"] == code]
        assert sum(a["diff_cents"] for a in rows) == expected_net, f"{code} 流水净额错误：{rows}"
        assert all(a["before_cents"] != 0 for a in rows), f"不得把暂不可算当作 0 元：{rows}"
        person_row = next(r for r in after["afterschool"]["rows"] if r["child_code"] == code)
        before_row = next(r for r in before["afterschool"]["rows"] if r["child_code"] == code)
        assert person_row["amount_cents"] - before_row["amount_cents"] == expected_net

    as_rows = [a for a in after["adjustments"] if a["category"] == "afterschool"]
    assert sum(a["diff_cents"] for a in as_rows) == 2105, as_rows
    # 重复保存相同状态不新增差额流水
    n_adj = len(after["adjustments"])
    _edit(c, 4, afterschool_paid=True)
    assert c.put(f"/api/settings/month-config?month={MONTH}", json={"afterschool_fee_cents": 12000}).status_code == 200
    assert len(_fees(c)["adjustments"]) == n_adj
    # 保教费与晚托合计展示：核对三类金额均仍计算正确（伙食费未变）
    assert after["meal"]["total_cents"] == before["meal"]["total_cents"]
    assert after["care"]["total_cents"] == before["care"]["total_cents"]


def test_r12_08_attendance_confirm_care_diff_28600_to_45760_logged_once(fresh_client):
    c = fresh_client
    assert c.put("/api/settings/calendar-day", json={"date": "2026-09-12", "is_workday": True}).status_code == 200
    assert c.put("/api/settings/calendar-day", json={"date": D, "is_workday": False}).status_code == 200
    before = _fees(c)
    k04_before = next(x for x in before["care"]["rows"] if x["child_id"] == 4)
    assert k04_before["days"] == 14 and k04_before["amount_cents"] == 28600, k04_before

    r = c.post("/api/attendance/confirm", json={"date": "2026-09-12"})
    assert r.status_code == 200, r.text
    after = _fees(c)
    k04_after = next(x for x in after["care"]["rows"] if x["child_id"] == 4)
    assert k04_after["days"] == 15 and k04_after["amount_cents"] == 45760

    care_adj = [a for a in after["adjustments"] if a["category"] == "care" and a["child_code"] == "K04"]
    assert len(care_adj) == 1 and (care_adj[0]["before_cents"], care_adj[0]["after_cents"]) == (28600, 45760), care_adj
    # 保教费总流水净额等于全体个人保教费实际净变化
    care_total_delta = sum(
        (r["amount_cents"] or 0) - (b["amount_cents"] or 0)
        for r in after["care"]["rows"]
        for b in [next(x for x in before["care"]["rows"] if x["child_id"] == r["child_id"])]
    )
    all_care_adj_sum = sum(a["diff_cents"] for a in after["adjustments"] if a["category"] == "care")
    assert all_care_adj_sum == care_total_delta

    # 重复确认不产生重复流水，且确认休园日明确拒绝且不写流水
    assert c.post("/api/attendance/confirm", json={"date": "2026-09-12"}).status_code == 200
    assert c.post("/api/demo/confirm-rest").status_code == 400  # focus 9/25 已被改为休园日
    again = _fees(c)
    assert again["adjustments"] == after["adjustments"]


# ── R12-08 问题三：同日考勤并发确认（普通、演示、交叉）真实 HTTP 并发 ──


def test_r12_08_real_uvicorn_concurrent_confirm_same_day_all_entries(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    script = r'''
import json, os, sqlite3, subprocess, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

backend = Path.cwd()
db = Path(os.environ["YJM_DB_PATH"])
# 用 socket 找空闲端口
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
base = f"http://127.0.0.1:{port}"

proc = subprocess.Popen(
    [sys.executable, "-B", "-X", "utf8", "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
    cwd=str(backend), env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
)
def req(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")

try:
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            st, _ = req("GET", "/api/health")
            if st == 200:
                break
        except Exception:
            pass
        time.sleep(0.2)
    else:
        raise RuntimeError("uvicorn 未启动")

    pairs = [
        ("attendance/confirm", "attendance/confirm"),
        ("demo/confirm-rest", "demo/confirm-rest"),
        ("attendance/confirm", "demo/confirm-rest"),
    ]
    results = {}
    for p1, p2 in pairs:
        rounds = []
        for trial in range(4):
            st, _ = req("POST", "demo/reset" if False else "/api/demo/reset")
            assert st == 200, st
            gate = Barrier(2)
            def run(p):
                gate.wait(timeout=8)
                return req("POST", "/api/" + p, {"date": "2026-09-25"})
            with ThreadPoolExecutor(2) as pool:
                futs = [pool.submit(run, p1), pool.submit(run, p2)]
                out = [f.result(timeout=30) for f in futs]
            statuses = [x[0] for x in out]
            assert statuses == [200, 200], (p1, p2, trial, out)
            flags = [bool(x[1].get("already_confirmed")) for x in out]
            assert flags.count(False) == 1 and flags.count(True) == 1, (flags, out)
            with sqlite3.connect(db) as conn:
                dc = conn.execute("SELECT COUNT(*) FROM day_confirmations WHERE date='2026-09-25'").fetchone()[0]
                recs = conn.execute("SELECT COUNT(*), COUNT(DISTINCT child_id) FROM attendance_records WHERE date='2026-09-25'").fetchone()
                fus = conn.execute("SELECT COUNT(*), COUNT(DISTINCT child_id) FROM sickness_followups WHERE date='2026-09-25'").fetchone()
                adjs = conn.execute("SELECT COUNT(*) FROM refund_adjustments").fetchone()[0]
                assert dc == 1 and recs[0] == recs[1] and fus[0] == fus[1], (dc, recs, fus)
                integ = conn.execute("PRAGMA integrity_check").fetchone()[0]
                assert integ == "ok", integ
            rounds.append({"status": statuses, "already_confirmed": flags, "day_conf": dc,
                           "records": recs[0], "followups": fus[0], "adjustments": adjs})
        results[f"{p1}|{p2}"] = rounds
    print(json.dumps(results, ensure_ascii=False))
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
'''
    db_path = tmp_path / "conc.db"
    env = dict(os.environ, YJM_DB_PATH=str(db_path), YJM_VISITOR_DB_DIR=str(tmp_path / "vis"),
               YJM_VISITOR_MODE="0", PYTHONUTF8="1", PYTHONPATH=str(backend))
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script],
                       cwd=str(backend), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    import json as _json
    data = _json.loads(r.stdout.strip().splitlines()[-1])
    assert len(data) == 3 and all(len(v) == 4 for v in data.values())


def test_r12_08_confirm_failure_rolls_back_attendance_and_adjustments(fresh_client, monkeypatch):
    from app.classroom.services import refund_service

    c = fresh_client
    assert c.put("/api/settings/calendar-day", json={"date": "2026-09-12", "is_workday": True}).status_code == 200

    def boom(*a, **kw):
        raise RuntimeError("injected failure after attendance writes")

    monkeypatch.setattr(refund_service, "log_refund_diffs", boom)
    with SessionLocal() as s:
        before_adjs = s.query(RefundAdjustment).count()
    # TestClient(fresh_client) 默认 raise_server_exceptions=True，异常会抛出；用独立 raise False client 验证 500 回滚
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as raw_c:
        # raw_c 使用 app 默认 engine（conftest 临时库），同一临时库
        resp = raw_c.post("/api/attendance/confirm", json={"date": "2026-09-12"})
        assert resp.status_code == 500
    with SessionLocal() as s:
        assert s.query(DayConfirmation).filter(DayConfirmation.date == date(2026, 9, 12)).count() == 0
        assert s.query(AttendanceRecord).filter(AttendanceRecord.date == date(2026, 9, 12)).count() == 0
        assert s.query(RefundAdjustment).count() == before_adjs
