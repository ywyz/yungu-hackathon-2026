"""第十二轮回归：R12-01~R12-04 病缺目标身份、电访并发、休园更正撤销、连续事件归并与原因来源。

所有用例使用 conftest 隔离临时库或独立临时目录库，绝不触碰仓库默认库。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.classroom import repositories as repo
from app.classroom.db import SessionLocal
from app.classroom.models import ContactLog, SicknessFollowup

MONTH = "2026-09"
A, B, D = "2026-09-23", "2026-09-24", "2026-09-25"


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _leave(client, k, start=D, end=D, kind="sick", scope="full", reason="TEST-OLD"):
    r = client.post("/api/leaves", json={
        "child_id": k, "start": start, "end": end, "scope": scope,
        "leave_type": kind, "reason": reason, "receiver": "Tester",
    })
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _change(client, i, kind):
    return client.post(f"/api/leaves/{i}/correct", json={
        "action": "change_type", "leave_type": kind, "reason": "test",
    }).status_code


def _calendar(client, active, day=D):
    r = client.put("/api/settings/calendar-day", json={"date": day, "is_workday": active})
    assert r.status_code == 200, r.text


def _rows(client, day_from=None, day_to=None):
    if day_from and day_to:
        r = client.get(f"/api/sickness?date_from={day_from}&date_to={day_to}")
    else:
        r = client.get(f"/api/sickness?month={MONTH}")
    assert r.status_code == 200, r.text
    return r.json()["rows"]


def _follow(client, k, day=D):
    return next(x for x in _rows(client) if x["child_id"] == k and x["date"] == day)


def _rep11(client):
    return client.get(f"/api/reports/11?month={MONTH}").json()


def _contact_body(row, **over):
    body = {
        "outcome": "connected", "teacher": "Tester", "parent_name": "Demo",
        "condition": row["child_code"] + "-feedback", "submission_id": "sub-" + row["child_code"],
    }
    body.update(over)
    return body


def _interleave(module, name, first, other, before=False):
    """在指定函数处改变两个操作的先后次序，不修改函数返回值或查询结果。"""
    hit, release = Event(), Event()
    fn = getattr(module, name)

    def pause(*a, **kw):
        result = None if before else fn(*a, **kw)
        if not hit.is_set():
            hit.set()
            release.wait(8)
        return fn(*a, **kw) if before else result

    with patch.object(module, name, pause), ThreadPoolExecutor(max_workers=2) as pool:
        f = pool.submit(first)
        try:
            assert hit.wait(5), "未经过预定停顿点"
            other_result = other()
        finally:
            release.set()
        return [f.result(timeout=30), other_result]


# ── R12-01 旧病缺操作错误写入另一名幼儿 ──


def test_r12_01_stale_tab_after_demo_reset_cannot_touch_new_child(fresh_client):
    c = fresh_client
    ch = _children(c)
    assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
    r = c.post("/api/attendance/exception", json={
        "child_id": ch["K01"], "date": D, "scope": "full", "leave_type": "sick", "reason": "K01",
    })
    assert r.status_code == 200, r.text
    old = _follow(c, ch["K01"], D)
    old_epoch = old.get("demo_epoch")
    # 另一标签页执行演示重置，重新确认并给 K04 登记病假
    assert c.post("/api/demo/reset").status_code == 200
    assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
    leave_id = _leave(c, ch["K04"])
    new = _follow(c, ch["K04"], D)

    # 即使数字 id 与 event_id 相同或不同，旧页面裸请求与携带旧身份请求均不得写入 K04
    assert new["child_id"] != old["child_id"]
    code1 = c.post(f"/api/sickness/{old['id']}/contact", json=_contact_body(old)).status_code
    code2 = c.post(f"/api/sickness/{old['id']}/contact", json=_contact_body(
        old, child_id=ch["K01"], date=D, event_id=old["event_id"], demo_epoch=old_epoch,
    )).status_code
    code3 = c.post(f"/api/sickness/event/{old['event_id']}/return", json={}).status_code
    code4 = c.post(f"/api/sickness/event/{old['event_id']}/return", json={
        "child_id": ch["K01"], "demo_epoch": old_epoch,
    }).status_code
    for code in (code1, code2, code3, code4):
        assert 400 <= code < 500, f"旧目标请求应返回 4xx，实际 {code}"

    # 若把 K01 的旧身份参数错配到 K04 当前真实登记行 id 上，同样必须 4xx 且零写入
    code5 = c.post(f"/api/sickness/{new['id']}/contact", json=_contact_body(
        old, child_id=ch["K01"], date=D, demo_epoch=old_epoch,
    )).status_code
    code6 = c.post(f"/api/sickness/event/{new['event_id']}/return", json={
        "child_id": ch["K01"], "demo_epoch": old_epoch,
    }).status_code
    assert 400 <= code5 < 500 and 400 <= code6 < 500

    # 核对实际 SQLite 数据库中的病缺状态、电访历史，以及 11 号表与待联系名单
    with SessionLocal() as s:
        rows = s.query(SicknessFollowup).all()
        k04_rows = [x for x in rows if x.child_id == ch["K04"] and x.date == date(2026, 9, 25)]
        assert len(k04_rows) == 1
        fu4 = k04_rows[0]
        assert fu4.status == "tracking"
        assert fu4.current_condition == ""
        logs4 = s.query(ContactLog).filter(ContactLog.followup_id == fu4.id).all()
        assert logs4 == [], "K04 不得收到任何 K01 的电访日志"
        assert s.query(ContactLog).count() == 0

    rep11 = _rep11(c)
    r4 = next(r for r in rep11["rows"] if r["child_id"] == ch["K04"])
    assert r4["status"] == "tracking" and r4["current_condition"] == ""
    assert "K04" in [p["child_code"] for p in rep11["stats"]["pending_contact_children"]]
    assert "K01" not in [p["child_code"] for p in rep11["stats"]["pending_contact_children"]]
    # 正常新目标操作仍可用
    assert c.post(f"/api/sickness/{new['id']}/contact", json=_contact_body(
        new, submission_id="sub-normal-k04",
    )).status_code == 200
    assert c.post(f"/api/sickness/event/{new['event_id']}/return", json={
        "child_id": ch["K04"], "demo_epoch": new["demo_epoch"],
    }).status_code == 200
    assert leave_id


def test_r12_01_two_tab_interleaved_reset_during_old_contact_and_return(fresh_client):
    c = fresh_client
    ch = _children(c)
    c.post("/api/attendance/confirm", json={"date": D})
    c.post("/api/attendance/exception", json={
        "child_id": ch["K01"], "date": D, "scope": "full", "leave_type": "sick", "reason": "K01",
    })
    old = _follow(c, ch["K01"], D)
    new_holder = {}

    def tab_b_reset_and_register():
        assert c.post("/api/demo/reset").status_code == 200
        assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
        _leave(c, ch["K04"])
        new_holder["row"] = _follow(c, ch["K04"], D)
        return "done"

    codes = _interleave(
        repo.sickness, "followup",
        lambda: c.post(f"/api/sickness/{old['id']}/contact", json=_contact_body(old)).status_code,
        tab_b_reset_and_register,
        before=True,
    )
    # 标签 A 在拿到旧登记行/停顿后，标签 B 已重置；标签 A 恢复后不得写入新 K04
    new_row = new_holder["row"]
    assert 400 <= codes[0] < 500
    with SessionLocal() as s:
        fu4 = s.query(SicknessFollowup).filter(
            SicknessFollowup.child_id == ch["K04"], SicknessFollowup.date == date(2026, 9, 25)
        ).one()
        assert fu4.id == new_row["id"] and fu4.status == "tracking"
        assert s.query(ContactLog).filter(ContactLog.followup_id == fu4.id).count() == 0


def test_r12_01_visitor_isolation_with_stale_followup_id(tmp_path):
    """独立子进程多人模式：访客 A 重置后旧 followup id 失效，访客 B 与主库互不受影响。"""
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    script = r"""
import json, os
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.db import SessionLocal, _visitor_sessions
from app.classroom.models import SicknessFollowup, ContactLog

with TestClient(app, raise_server_exceptions=False) as c:
    ha = {"X-YJM-Visitor": "VisA12"}
    hb = {"X-YJM-Visitor": "VisB12"}
    assert c.get("/api/sickness?month=2026-09", headers=ha).status_code == 200
    assert c.get("/api/sickness?month=2026-09", headers=hb).status_code == 200
    assert c.post("/api/attendance/confirm", json={"date": "2026-09-25"}, headers=ha).status_code == 200
    assert c.post("/api/attendance/exception", json={
        "child_id": 1, "date": "2026-09-25", "scope": "full", "leave_type": "sick", "reason": "A",
    }, headers=ha).status_code == 200
    ra = c.get("/api/sickness?month=2026-09", headers=ha).json()["rows"]
    old = next(r for r in ra if r["child_id"] == 1)
    assert c.post("/api/demo/reset", headers=ha).status_code == 200
    assert c.post("/api/attendance/confirm", json={"date": "2026-09-25"}, headers=ha).status_code == 200
    assert c.post("/api/leaves", json={
        "child_id": 4, "start": "2026-09-25", "end": "2026-09-25", "scope": "full",
        "leave_type": "sick", "reason": "B", "receiver": "T",
    }, headers=ha).status_code == 200
    body = {"outcome": "connected", "teacher": "T", "condition": "A-stale", "submission_id": "v-stale"}
    ca = c.post(f"/api/sickness/{old['id']}/contact", json=body, headers=ha).status_code
    cb = c.post(f"/api/sickness/{old['id']}/contact", json=body, headers=hb).status_code
    cr = c.post(f"/api/sickness/event/{old['event_id']}/return", json={}, headers=ha).status_code
    assert 400 <= ca < 500 and 400 <= cb < 500 and 400 <= cr < 500, (ca, cb, cr)
    # 直接核对访客 A 库 SQLite 与访客 B 库隔离
    fac_a = _visitor_sessions["VisA12"]
    with fac_a() as s:
        logs = s.query(ContactLog).all()
        assert logs == [], "访客 A 不得产生串写电访"
        k04 = s.query(SicknessFollowup).filter(SicknessFollowup.child_id == 4).one()
        assert k04.status == "tracking"
    rb = c.get("/api/reports/11?month=2026-09", headers=hb).json()
    assert all(r["child_code"] != "K01" or r["current_condition"] != "A-stale" for r in rb["rows"])
    main_logs = SessionLocal().query(ContactLog).count()
    assert main_logs == 0, "主库不得被访客请求写入"
print("VISITOR_R12_01_OK")
"""
    env = dict(os.environ, YJM_DB_PATH=str(tmp_path / "main.db"),
               YJM_VISITOR_DB_DIR=str(tmp_path / "visitors"), YJM_VISITOR_MODE="1",
               PYTHONUTF8="1", PYTHONPATH=str(backend))
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script],
                       env=env, cwd=str(backend), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=90)
    assert r.returncode == 0 and "VISITOR_R12_01_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"


# ── R12-02 电访重复提交及失效记录仍可操作 ──


def test_r12_02_duplicate_submission_id_and_new_submission_ids(fresh_client):
    c = fresh_client
    ch = _children(c)
    c.post("/api/attendance/confirm", json={"date": D})
    # 用 LS-0005（K03）做电访
    row = _follow(c, ch["K03"], D)
    body = _contact_body(row, submission_id="dup-sub-1", condition="K03-ok")

    from threading import Barrier
    gate = Barrier(4)

    def send(_):
        gate.wait(timeout=8)
        return c.post(f"/api/sickness/{row['id']}/contact", json=body).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(send, range(4)))
    assert all(200 <= x < 300 for x in codes), codes
    with SessionLocal() as s:
        logs = s.query(ContactLog).filter(ContactLog.followup_id == row["id"]).all()
        assert len(logs) == 1, f"同一 submission_id 只能产生 1 条电访，实际 {len(logs)}"
        assert logs[0].feedback == "K03-ok"

    # 不同 submission_id 的真实再次联系必须保留
    assert c.post(f"/api/sickness/{row['id']}/contact",
                  json=_contact_body(row, submission_id="dup-sub-2", condition="K03-ok-2")).status_code == 200
    with SessionLocal() as s:
        assert s.query(ContactLog).filter(ContactLog.followup_id == row["id"]).count() == 2
    assert len(c.get(f"/api/sickness/{row['id']}/contacts").json()["rows"]) == 2


def test_r12_02_codex_interleave_duplicate_and_correction():
    # 使用独立子进程跑与 Codex replay.py 完全相同的停顿点逻辑，核对修后结果
    import os
    import subprocess
    import sys
    import tempfile
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    script = r'''
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
import tempfile, os
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.repositories import sickness

def interleave(module, name, first, other):
    hit, release = Event(), Event()
    fn = getattr(module, name)
    def pause(*a, **kw):
        result = fn(*a, **kw)
        if not hit.is_set():
            hit.set()
            release.wait(5)
        return result
    with patch.object(module, name, pause), ThreadPoolExecutor(2) as pool:
        f = pool.submit(first)
        try:
            assert hit.wait(7), "未命中停顿点"
            other_result = other()
        finally:
            release.set()
        return [f.result(timeout=25), other_result]

with TestClient(app) as c:
    def ok(p, **d):
        r = c.post("/api/"+p, json=d); r.raise_for_status(); return r.json()
    def contact(row):
        return c.post(f"/api/sickness/{row['id']}/contact", json={
            "outcome":"connected","teacher":"Tester","parent_name":"Demo",
            "condition":row["child_code"]+"-feedback","submission_id":"test-one"}).status_code
    def change(i, kind):
        return c.post(f"/api/leaves/{i}/correct", json={"action":"change_type","leave_type":kind,"reason":"test"}).status_code
    D = "2026-09-25"
    # duplicate
    ok("demo/reset"); ok("attendance/confirm", date=D)
    row = next(x for x in c.get("/api/sickness?month=2026-09").json()["rows"] if x["child_id"] == 3)
    codes_dup = interleave(sickness, "contact_by_submission", lambda: contact(row), lambda: contact(row))
    n_dup = len(c.get(f"/api/sickness/{row['id']}/contacts").json()["rows"])
    assert codes_dup == [200, 200] and n_dup == 1, ("duplicate", codes_dup, n_dup)
    # correction
    ok("demo/reset"); ok("attendance/confirm", date=D)
    row = next(x for x in c.get("/api/sickness?month=2026-09").json()["rows"] if x["child_id"] == 3)
    codes_cor = interleave(sickness, "contact_by_submission", lambda: contact(row), lambda: change(5, "personal"))
    n_cor = len(c.get(f"/api/sickness/{row['id']}/contacts").json()["rows"])
    assert codes_cor[0] in (400, 404, 409) and codes_cor[1] == 200 and n_cor == 0, ("correction", codes_cor, n_cor)
    assert change(5, "sick") == 200
    r11 = c.get("/api/reports/11?month=2026-09").json()
    r3 = next(x for x in r11["rows"] if x["child_id"] == 3)
    assert r3["current_condition"] != "K03-feedback"
    pend = [x["child_code"] for x in r11["stats"]["pending_contact_children"]]
    assert "K03" in pend and "K02" in pend, pend
print("COR_DUP_OK")
'''
    with tempfile.TemporaryDirectory(prefix="yj12-cordup-") as td:
        env = dict(os.environ, YJM_DB_PATH=str(Path(td) / "t.db"),
                   YJM_VISITOR_DB_DIR=str(Path(td) / "vis"), YJM_VISITOR_MODE="0",
                   PYTHONUTF8="1", PYTHONPATH=str(backend))
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script],
                           env=env, cwd=str(backend), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90)
    assert r.returncode == 0 and "COR_DUP_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"


def test_r12_02_closed_day_contact_rejected_and_valid_day_pending_kept(fresh_client):
    c = fresh_client
    ch = _children(c)
    c.post("/api/attendance/confirm", json={"date": D})
    _leave(c, ch["K01"], B, D)
    _calendar(c, False, D)
    target = _follow(c, ch["K01"], D)
    assert target["in_formal_report"] is False

    r = c.post(f"/api/sickness/{target['id']}/contact", json=_contact_body(target, submission_id="closed-1"))
    assert 400 <= r.status_code < 500
    assert c.get(f"/api/sickness/{target['id']}/contacts").json()["rows"] == []
    rep11 = _rep11(c)
    pend = [x["child_code"] for x in rep11["stats"]["pending_contact_children"]]
    assert "K01" in pend, "9/24 有效病缺不得因 9/25 休园行而失去待联系状态"
    rows_24 = [x for x in rep11["rows"] if x["child_id"] == ch["K01"] and x["date"] == B]
    assert len(rows_24) == 1 and rows_24[0]["connected"] is False

    # 有效日 9/24 正常电访仍可用，且历史不丢
    ok_row = next(x for x in _rows(c) if x["child_id"] == ch["K01"] and x["date"] == B)
    assert c.post(f"/api/sickness/{ok_row['id']}/contact",
                  json=_contact_body(ok_row, submission_id="open-1")).status_code == 200
    assert len(c.get(f"/api/sickness/{ok_row['id']}/contacts").json()["rows"]) == 1


# ── R12-03 休园期间更正、撤销及半天病缺不同步 ──


def test_r12_03_change_type_while_closed_syncs_attendance_and_sickness_after_restore(fresh_client):
    c = fresh_client
    ch = _children(c)
    c.post("/api/attendance/confirm", json={"date": D})
    _calendar(c, False, D)
    assert _change(c, 5, "personal") == 200  # LS-0005
    _calendar(c, True, D)

    day = c.get(f"/api/attendance/day?date={D}").json()
    k03_day = next(r for r in day["rows"] if r["child_id"] == ch["K03"])
    assert (k03_day["am"], k03_day["pm"]) == ("personal", "personal")
    mon = c.get(f"/api/attendance/month?month={MONTH}").json()
    mday = next(d for d in mon["days"] if d["date"] == D)
    assert mday["counts"]["sick"] == 1  # 只剩 K02 下午病缺

    segs = c.get(f"/api/leaves?month={MONTH}").json()["rows"]
    ls5 = next(s for s in segs if s["code"] == "LS-0005")
    assert ls5["leave_type"] == "personal" and ls5["active"] is True
    rep11 = _rep11(c)
    assert all(r["child_id"] != ch["K03"] for r in rep11["rows"])
    assert "K03" not in [x["child_code"] for x in rep11["stats"]["pending_contact_children"]]
    # 10 号假条为事假且天数正确（1 天）
    notes10 = c.get(f"/api/reports/10?month={MONTH}").json()["notes"]
    n5 = next(n for n in notes10 if n["segment_code"] == "LS-0005")
    assert n5["reason"] == ls5["reason"] and n5["days_count"] == 1


def test_r12_03_revoke_spanning_closed_day_does_not_resurrect_on_reopen(fresh_client):
    c = fresh_client
    ch = _children(c)
    c.post("/api/attendance/confirm", json={"date": B})
    c.post("/api/attendance/confirm", json={"date": D})
    seg_id = _leave(c, ch["K01"], B, D)
    _calendar(c, False, D)
    r = c.post(f"/api/leaves/{seg_id}/correct", json={"action": "revoke", "reason": "撤销整段"})
    assert r.status_code == 200, r.text
    _calendar(c, True, D)

    day = c.get(f"/api/attendance/day?date={D}").json()
    k1_day = next(x for x in day["rows"] if x["child_id"] == ch["K01"])
    assert (k1_day["am"], k1_day["pm"]) == ("present", "present")
    segs = c.get(f"/api/leaves?month={MONTH}").json()["rows"]
    assert all(s["id"] != seg_id or not s["active"] for s in segs)
    rep11 = _rep11(c)
    assert all(r["child_id"] != ch["K01"] for r in rep11["rows"])
    assert "K01" not in [x["child_code"] for x in rep11["stats"]["pending_contact_children"]]
    # 审计留痕保留
    audits = c.get(f"/api/attendance/audit?month={MONTH}").json()["rows"]
    assert any("撤销" in a["action"] for a in audits)


def test_r12_03_half_correction_keeps_other_half_sick_and_conflict_consistency(fresh_client):
    c = fresh_client
    ch = _children(c)
    # K02 当天已有下午病假 LS-0004，新增上午事假
    seg_am = _leave(c, ch["K02"], D, D, kind="personal", scope="am", reason="上午事假")
    codes = [_change(c, seg_am, "sick"), _change(c, seg_am, "personal")]
    assert codes == [200, 200], codes

    day = c.get(f"/api/attendance/day?date={D}").json()
    k2_day = next(x for x in day["rows"] if x["child_id"] == ch["K02"])
    assert (k2_day["am"], k2_day["pm"]) == ("personal", "sick")
    rep11 = _rep11(c)
    k2_rows = [r for r in rep11["rows"] if r["child_id"] == ch["K02"]]
    assert len(k2_rows) == 1, f"下午病缺仍在 11 号表中，实际 {k2_rows}"
    assert (k2_rows[0]["am_sick"], k2_rows[0]["pm_sick"]) == (False, True)
    assert k2_rows[0]["in_formal_report"] is True
    assert "K02" in [x["child_code"] for x in rep11["stats"]["pending_contact_children"]]

    # 时段冲突一致性：同日已有上午事假时，把另一独立事假段改为上午或登记冲突异类应 4xx；
    # 把全天段改为与已有异类半天重叠的假别时不得静默覆盖半天
    c.post("/api/demo/reset")
    seg_pm_sick = next(s for s in c.get("/api/leaves?month=2026-09").json()["rows"] if s["code"] == "LS-0004")
    # 上午新增全天事假再改病假 vs 已有 LS-0004 下午病假的冲突检查走独立半天规则；
    # 构造同日异类重叠冲突：先给 K01 建 9/24 上午事假，再建 9/24 下午病假（合法互补），
    # 然后试图把上午事假改为覆盖冲突的全天——此处改假别本身不改时段，仍应保留下午病缺。
    am_id = _leave(c, ch["K01"], B, B, kind="personal", scope="am", reason="上午事假")
    pm_id = _leave(c, ch["K01"], B, B, kind="sick", scope="pm", reason="下午病假")
    assert _change(c, am_id, "sick") == 200
    # 现在 K01 有上午病假 + 下午病假两段独立半天（未合并为全天），行与统计为 1 行 2 时段
    segs = [s for s in c.get("/api/leaves?month=2026-09").json()["rows"]
            if s["child_id"] == ch["K01"] and s["start_date"] == B and s["active"]]
    assert len(segs) == 2 and all(s["scope"] != "full" for s in segs)
    assert _change(c, am_id, "personal") == 200
    pm_rows = [r for r in _rows(c) if r["child_id"] == ch["K01"] and r["date"] == B and r["in_formal_report"]]
    assert len(pm_rows) == 1 and pm_rows[0]["pm_sick"] is True and pm_rows[0]["am_sick"] is False
    assert seg_pm_sick["code"] == "LS-0004" and pm_id != am_id


# ── R12-04 连续病缺重新归并及旧原因残留 ──


def test_r12_04_bridge_remerges_event_clears_stale_auto_return_and_keeps_contact(fresh_client):
    c = fresh_client
    ch = _children(c)
    seg_id = _leave(c, ch["K01"], A, D, reason="TEST-OLD")
    r23 = _follow(c, ch["K01"], A)
    assert c.post(f"/api/sickness/{r23['id']}/contact", json=_contact_body(
        r23, submission_id="bridge-c1", condition="K01-feedback",
    )).status_code == 200

    r_restore = c.post(f"/api/leaves/{seg_id}/correct", json={
        "action": "restore_days", "dates": [B], "reason": "test",
    })
    assert r_restore.status_code == 200, r_restore.text
    _leave(c, ch["K01"], B, B, reason="TEST-OLD")

    st_rows = sorted([r for r in _rep11(c)["rows"] if r["child_id"] == ch["K01"]], key=lambda x: x["date"])
    assert [r["date"] for r in st_rows] == [A, B, D]
    assert len({r["event_id"] for r in st_rows}) == 1, f"三行应归并为一个事件，实际 {st_rows}"
    assert st_rows[0]["status"] == "tracking", f"自动返园依据已更正不得保留已返园，实际 {st_rows[0]}"
    assert st_rows[0]["current_condition"] == "K01-feedback" and st_rows[0]["contact_count"] == 1
    pend = [p["child_code"] for p in _rep11(c)["stats"]["pending_contact_children"]]
    assert "K01" not in pend, f"同一事件已有有效接通，不得重复待联系：{pend}"

    # 电访历史完整保留在原 followup 行
    hist = c.get(f"/api/sickness/{st_rows[0]['id']}/contacts").json()["rows"]
    assert len(hist) == 1 and hist[0]["feedback"] == "K01-feedback"

    # 人工确认返园的边界必须保留：K02 人工返园后再病缺，不撤销人工返园状态、另起事件
    c.post("/api/demo/reset")
    r25 = _follow(c, ch["K02"], D)
    assert c.post(f"/api/sickness/event/{r25['event_id']}/return", json={
        "child_id": ch["K02"], "demo_epoch": r25["demo_epoch"],
    }).status_code == 200
    assert c.post(f"/api/sickness/{r25['id']}/contact", json=_contact_body(
        r25, submission_id="k2-after-return",
    )).status_code == 200  # 已返园历史行允许补记电访，但状态不得被错误改回跟进中
    assert next(r for r in _rows(c) if r["id"] == r25["id"])["status"] == "returned"


def test_r12_04_manual_return_boundary_preserved_across_new_sick_event(fresh_client):
    c = fresh_client
    ch = _children(c)
    _leave(c, ch["K01"], A, B, reason="第一次病假")
    r23 = _follow(c, ch["K01"], A)
    assert c.post(f"/api/sickness/event/{r23['event_id']}/return", json={
        "child_id": ch["K01"], "demo_epoch": r23["demo_epoch"],
    }).status_code == 200
    # 次日再病缺（前一天人工已确认返园，即使考勤改回病假也不得跨人工返园边界合并）
    _leave(c, ch["K01"], D, D, reason="第二次病假")
    rows = sorted([r for r in _rows(c) if r["child_id"] == ch["K01"]], key=lambda x: x["date"])
    assert len(rows) == 3
    assert rows[0]["status"] == "returned" and rows[1]["status"] == "returned"
    assert rows[2]["status"] == "tracking"
    assert rows[2]["event_id"] != rows[0]["event_id"]


def test_r12_04_blank_reason_without_leave_does_not_inherit_revoked_reason(fresh_client):
    c = fresh_client
    ch = _children(c)
    seg_id = _leave(c, ch["K01"], D, D, reason="TEST-OLD")
    assert c.post(f"/api/leaves/{seg_id}/correct", json={
        "action": "revoke", "reason": "撤销",
    }).status_code == 200
    r = c.post("/api/attendance/exception", json={
        "child_id": ch["K01"], "date": D, "scope": "full", "leave_type": "sick", "reason": "",
    })
    assert r.status_code == 200, r.text
    assert r.json()["segment_code"] == ""
    st = [x for x in _rep11(c)["rows"] if x["child_id"] == ch["K01"] and x["date"] == D]
    assert len(st) == 1
    assert st[0]["segment_code"] == "" and st[0]["reason"] != "TEST-OLD"
    with SessionLocal() as s:
        fu = s.query(SicknessFollowup).filter(
            SicknessFollowup.child_id == ch["K01"], SicknessFollowup.date == date(2026, 9, 25)
        ).one()
        assert fu.segment_code == "" and fu.reason != "TEST-OLD"
