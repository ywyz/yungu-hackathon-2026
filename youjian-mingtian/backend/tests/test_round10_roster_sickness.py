"""第十轮回归：有效班籍一致性（R10-05 非 refund_service 侧）与病缺跟进/筛选（R10-11/12）。"""
from __future__ import annotations

from datetime import date

from app.classroom.db import SessionLocal
from app.classroom.models import AttendanceRecord, Child, SicknessFollowup
from app.classroom.repositories import basic as basic_repo

DAY = "2026-09-25"
MONTH = "2026-09"
FUTURE_DAY = "2026-10-09"


def _child_row(client, code):
    return next(c for c in client.get("/api/children").json()["rows"] if c["code"] == code)


def _update_child(client, code, **overrides):
    row = _child_row(client, code)
    payload = dict(row)
    payload.update(overrides)
    return client.put(f"/api/children/{row['id']}", json=payload)


def _confirm(client, d=DAY):
    r = client.post("/api/attendance/confirm", json={"date": d, "operator": "林老师"})
    assert r.status_code == 200, r.text
    return r.json()


def _exception(client, code, d, scope="full"):
    r = client.post("/api/attendance/exception", json={
        "child_id": _child_row(client, code)["id"], "date": d, "scope": scope,
        "leave_type": "sick", "reason": "家长电话告知病缺", "receiver": "林老师",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _sick(client, month=MONTH):
    return client.get(f"/api/sickness?month={month}").json()


def _rep(client, code, month=MONTH):
    return client.get(f"/api/reports/{code}?month={month}").json()


# ── R10-05 有效班籍与追溯冲突 ──

def test_enroll_change_conflicts_with_existing_history(client):
    client.post("/api/demo/reset")
    _confirm(client)
    before_06 = next(r for r in _rep(client, "06")["rows"] if r["child_code"] == "K04")
    before_08 = next(r for r in _rep(client, "08")["rows"] if r["child_code"] == "K04")
    before_adj = client.get(f"/api/refunds?month={MONTH}").json()["adjustments"]

    r = _update_child(client, "K04", enroll_date=DAY[:8] + "24")
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "入园" in detail and "冲突" in detail
    assert "2026-09-01" in detail and "2026-09-23" in detail
    assert _child_row(client, "K04")["enroll_date"] == "2024-09-01"

    after_06 = next(r for r in _rep(client, "06")["rows"] if r["child_code"] == "K04")
    after_08 = next(r for r in _rep(client, "08")["rows"] if r["child_code"] == "K04")
    assert after_06 == before_06 and after_08 == before_08
    assert client.get(f"/api/refunds?month={MONTH}").json()["adjustments"] == before_adj

    # 病缺与请假日期也不能被推迟的入园日期排除
    r2 = _update_child(client, "K03", enroll_date="2026-09-25")
    assert r2.status_code == 400
    assert "2026-09-02" in r2.json()["detail"] or "2026-09-25" in r2.json()["detail"]
    assert _child_row(client, "K03")["enroll_date"] == "2024-09-01"


def test_legal_enroll_change_allowed_and_effective_on_day(client):
    client.post("/api/demo/reset")
    # 丁提前入园日期：无新增排除区间冲突，合法生效
    r = _update_child(client, "K04", enroll_date="2024-08-15")
    assert r.status_code == 200, r.text
    assert _child_row(client, "K04")["enroll_date"] == "2024-08-15"

    # 新建 9/25 入园幼儿：当天有效、前一天无效；无冲突微调提前到 9/24 合法
    r = client.post("/api/children", json={
        "code": "K05", "name": "幼儿戊", "gender": "女", "enroll_date": DAY,
        "status": "active", "payment_status": "paid",
    })
    assert r.status_code == 200, r.text
    row = _child_row(client, "K05")
    with SessionLocal() as db:
        c = db.get(Child, row["id"])
        assert basic_repo.child_valid_on(db, c, date(2026, 9, 24)) is False
        assert basic_repo.child_valid_on(db, c, date(2026, 9, 25)) is True
    r = _update_child(client, "K05", enroll_date="2026-09-24")
    assert r.status_code == 200, r.text
    assert _child_row(client, "K05")["enroll_date"] == "2026-09-24"


def test_exit_conflict_includes_effective_day(client):
    client.post("/api/demo/reset")
    _confirm(client)
    r = _update_child(client, "K04", status="left", exit_date=DAY)
    assert r.status_code == 400, r.text
    assert "冲突" in r.json()["detail"] and DAY in r.json()["detail"]
    unchanged = _child_row(client, "K04")
    assert unchanged["status"] == "active" and unchanged["exit_date"] == ""

    # 无冲突的次日生效（次日非工作日且无历史记录）允许保存，且生效日当天之前历史保留
    r2 = _update_child(client, "K04", status="left", exit_date="2026-09-26")
    assert r2.status_code == 200, r2.text
    day25 = client.get(f"/api/attendance/day?date={DAY}").json()
    assert any(x["child_code"] == "K04" for x in day25["rows"])

    # 未确认草稿日设丙离园 9/25：允许保存（不静默删草稿历史），当天考勤与 11 号表一致排除丙
    client.post("/api/demo/reset")
    r3 = _update_child(client, "K03", status="left", exit_date=DAY)
    assert r3.status_code == 200, r3.text
    day_draft = client.get(f"/api/attendance/day?date={DAY}").json()
    assert all(x["child_code"] != "K03" for x in day_draft["rows"])
    assert all(x["child_code"] != "K03" for x in _rep(client, "11")["rows"])


def test_legacy_exit_conflict_filters_day_month_child_and_11(client):
    client.post("/api/demo/reset")
    _confirm(client)
    # 模拟旧库/已核准直接落库的班籍冲突（绕过 API 冲突拦截）
    with SessionLocal() as db:
        c = db.query(Child).filter(Child.code == "K03").first()
        c.status, c.exit_date = "left", date(2026, 9, 25)
        db.commit()
        c4 = db.query(Child).filter(Child.code == "K04").first()
        c4.status, c4.exit_date = "left", date(2026, 9, 10)
        db.commit()

    day25 = client.get(f"/api/attendance/day?date={DAY}").json()
    assert all(r["child_code"] not in ("K03", "K04") for r in day25["rows"])
    assert day25["counts"]["expected"] == 2

    month = client.get(f"/api/attendance/month?month={MONTH}").json()
    d25 = next(d for d in month["days"] if d["date"] == DAY)
    assert d25["counts"]["expected"] == 2 and d25["counts"]["sick"] == 1

    ch4 = _child_row(client, "K04")
    detail4 = client.get(f"/api/attendance/child/{ch4['id']}?month={MONTH}").json()
    assert detail4["absent_days"] == 3
    assert all(r["date"] < "2026-09-10" for r in detail4["rows"])

    care4 = next(r for r in _rep(client, "06")["rows"] if r["child_code"] == "K04")
    assert care4["days"] == 3
    r07_k04 = next(r for r in _rep(client, "07")["rows"] if r["child_code"] == "K04")
    assert r07_k04["dates"] == ["2026-09-08", "2026-09-09"]

    rep11 = _rep(client, "11")
    assert all(r["child_code"] not in ("K03", "K04") or r["date"] < "2026-09-10" for r in rep11["rows"])
    assert all(r["child_code"] != "K03" for r in rep11["rows"])
    sick = _sick(client)
    assert all(c["child_code"] != "K03" for c in sick["stats"]["pending_contact_children"])
    # 历史考勤与请假记录未被删除
    with SessionLocal() as db:
        c3 = db.query(Child).filter(Child.code == "K03").first()
        assert db.query(AttendanceRecord).filter(AttendanceRecord.child_id == c3.id).count() >= 19
    for code in ("06", "07", "08", "10", "11"):
        assert client.get(f"/api/reports/{code}?month={MONTH}").status_code == 200


# ── R10-11 问题一：已确认晚于聚焦日日期补登实际病缺 ──

def test_confirmed_future_day_exception_full_sick_creates_followup(client):
    client.post("/api/demo/reset")
    _confirm(client, FUTURE_DAY)
    notes_before = len(_rep(client, "10", "2026-10")["notes"])
    _exception(client, "K01", FUTURE_DAY, "full")

    day = client.get(f"/api/attendance/day?date={FUTURE_DAY}").json()
    assert day["confirmed"] is True and day["counts"]["sick"] == 1
    rows = _rep(client, "11", "2026-10")["rows"]
    assert len(rows) == 1 and rows[0]["child_code"] == "K01"
    assert rows[0]["am_sick"] and rows[0]["pm_sick"] and rows[0]["segment_code"] == ""
    rep11 = _rep(client, "11", "2026-10")
    assert (rep11["stats"]["children"], rep11["stats"]["person_days"], rep11["stats"]["half_sessions"]) == (1, 1, 2)
    sick = _sick(client, "2026-10")
    assert [r["child_code"] for r in sick["rows"] if r["status"] == "tracking"] == ["K01"]
    assert "K01" in [c["child_code"] for c in sick["stats"]["pending_contact_children"]]
    assert "K01" in [c["child_code"] for c in client.get("/api/overview?date=2026-10-09").json()["todos"]["pending_contact_children"]]
    # 不补请假条、不改晚托核定次数
    assert len(_rep(client, "10", "2026-10")["notes"]) == notes_before
    as_before = next(r for r in _rep(client, "09", "2026-09")["rows"] if r["child_code"] == "K03")
    assert as_before["count"] == 6

    # 重复确认幂等，且能补齐缺失跟进
    _confirm(client, FUTURE_DAY)
    assert len(_rep(client, "11", "2026-10")["rows"]) == 1
    with SessionLocal() as db:
        db.query(SicknessFollowup).filter(SicknessFollowup.child_id == _child_row(client, "K01")["id"]).delete()
        db.commit()
    r = _confirm(client, FUTURE_DAY)
    assert r.get("already_confirmed") is True
    assert len(_rep(client, "11", "2026-10")["rows"]) == 1


def test_confirmed_future_day_exception_half_sick_and_pre_register(client):
    for scope, expected_am, expected_pm in (("am", True, False), ("pm", False, True)):
        client.post("/api/demo/reset")
        _confirm(client, FUTURE_DAY)
        _exception(client, "K01", FUTURE_DAY, scope)
        rep11 = _rep(client, "11", "2026-10")
        assert len(rep11["rows"]) == 1
        row = rep11["rows"][0]
        assert (row["am_sick"], row["pm_sick"]) == (expected_am, expected_pm)
        assert rep11["stats"]["half_sessions"] == 1
        assert rep11["stats"]["person_days"] == 1

    # 先补登后确认：未确认未来日不提前派待办，确认后按实际病缺生成
    client.post("/api/demo/reset")
    _exception(client, "K01", FUTURE_DAY, "pm")
    assert _sick(client, "2026-10")["rows"] == []
    _confirm(client, FUTURE_DAY)
    rep11 = _rep(client, "11", "2026-10")
    assert len(rep11["rows"]) == 1 and rep11["rows"][0]["pm_sick"] and not rep11["rows"][0]["am_sick"]
    assert rep11["stats"]["half_sessions"] == 1


# ── R10-11 问题二：已更正记录不得经返园重新成为有效病缺 ──

def test_corrected_return_rejected_keeps_stats_and_contacts(client):
    client.post("/api/demo/reset")
    _confirm(client)
    k03_fu = next(r for r in _sick(client)["rows"] if r["child_code"] == "K03")
    client.post(f"/api/sickness/{k03_fu['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已就医", "submission_id": "r10-s2-contact",
    })
    seg = next(s for s in client.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["code"] == "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "更正为事假",
    })
    assert r.status_code == 200
    rep_before = _rep(client, "11")
    assert [r["child_code"] for r in rep_before["rows"]] == ["K02"]

    row = next(r for r in _sick(client)["rows"] if r["child_code"] == "K03")
    assert row["status"] == "corrected"
    rr = client.post(f"/api/sickness/event/{row['event_id']}/return")
    assert rr.status_code == 400 and rr.json()["detail"]
    after = _sick(client)
    k03_after = next(r for r in after["rows"] if r["child_code"] == "K03")
    assert k03_after["status"] == "corrected" and k03_after["contact_count"] == 1
    assert client.get(f"/api/sickness/{row['id']}/contacts").json()["rows"][0]["outcome"] == "connected"
    assert _rep(client, "11") == rep_before
    assert (after["stats"]["children"], after["stats"]["person_days"], after["stats"]["half_sessions"]) == (1, 1, 1)
    assert after["stats"]["tracking_children_count"] == 1


def test_event_return_only_ends_tracking_rows_in_mixed_event(client):
    client.post("/api/demo/reset")
    ch = _child_row(client, "K01")
    client.post("/api/leaves", json={
        "child_id": ch["id"], "start": "2026-09-23", "end": DAY, "scope": "full",
        "leave_type": "sick", "reason": "连续病缺", "receiver": "林老师",
    })
    rows = [r for r in _sick(client)["rows"] if r["child_code"] == "K01"]
    assert len(rows) == 3 and len({r["event_id"] for r in rows}) == 1
    event_id = rows[0]["event_id"]
    corrected_date = next(r["date"] for r in rows if r["date"] == "2026-09-24")
    with SessionLocal() as db:
        fu = db.query(SicknessFollowup).filter(SicknessFollowup.child_id == ch["id"], SicknessFollowup.date == date(2026, 9, 24)).first()
        fu.status = "corrected"
        db.commit()

    r = client.post(f"/api/sickness/event/{event_id}/return")
    assert r.status_code == 200, r.text
    by_date = {x["date"]: x["status"] for x in _sick(client)["rows"] if x["child_code"] == "K01"}
    assert by_date["2026-09-23"] == "returned" and by_date[DAY] == "returned"
    assert by_date[corrected_date] == "corrected"


def test_cross_month_sick_tracking_and_corrections_consistent(client):
    client.post("/api/demo/reset")
    ch = _child_row(client, "K01")
    r = client.post("/api/leaves", json={
        "child_id": ch["id"], "start": "2026-10-30", "end": "2026-11-02", "scope": "full",
        "leave_type": "sick", "reason": "跨月病假", "receiver": "林老师",
    })
    assert r.status_code == 200
    _confirm(client, "2026-10-30")
    _confirm(client, "2026-11-02")
    rep10 = _rep(client, "11", "2026-10")
    rep11m = _rep(client, "11", "2026-11")
    assert [x["date"] for x in rep10["rows"] if x["child_code"] == "K01"] == ["2026-10-30"]
    assert [x["date"] for x in rep11m["rows"] if x["child_code"] == "K01"] == ["2026-11-02"]
    all_rows = [x for x in client.get("/api/sickness?date_from=2026-10-30&date_to=2026-11-02").json()["rows"] if x["child_code"] == "K01"]
    assert len(all_rows) == 2 and len({x["event_id"] for x in all_rows}) == 1

    seg_id = next(s for s in client.get("/api/leaves?month=2026-10").json()["rows"] if s["code"] == r.json()["code"])["id"]
    client.post(f"/api/leaves/{seg_id}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "跨月改事假",
    })
    assert all(x["status"] == "corrected" for x in client.get("/api/sickness?date_from=2026-10-30&date_to=2026-11-02").json()["rows"] if x["child_code"] == "K01")
    assert all(x["child_code"] != "K01" for x in _rep(client, "11", "2026-10")["rows"])
    assert all(x["child_code"] != "K01" for x in _rep(client, "11", "2026-11")["rows"])


# ── R10-12 日期参数成对一致校验 ──

def test_sickness_and_report11_validate_ranges_consistently(client):
    client.post("/api/demo/reset")
    bad_queries = [
        "date_from=2026-09-25",
        "date_to=2026-09-25",
        "date_from=&date_to=2026-09-25",
        "date_from=2026-09-25&date_to=",
        "date_from=&date_to=",
        "date_from=2026-09-31&date_to=2026-10-01",
        "date_from=not-a-date&date_to=2026-10-01",
        "date_from=2026-09-25&date_to=bad",
        "date_from=2026-09-25&date_to=2026-09-24",
    ]
    for qs in bad_queries:
        r_s = client.get(f"/api/sickness?{qs}")
        r_11 = client.get(f"/api/reports/11?{qs}")
        assert r_s.status_code == 400, (qs, r_s.status_code)
        assert r_11.status_code == 400, (qs, r_11.status_code)
        assert r_s.json().get("detail") and r_11.json().get("detail")

    for qs in ("month=2026-09", "date_from=2026-09-23&date_to=2026-09-25", ""):
        r_s = client.get(f"/api/sickness?{qs}")
        r_11 = client.get(f"/api/reports/11?{qs}")
        assert r_s.status_code == 200 and r_11.status_code == 200, qs
        if qs in ("month=2026-09", ""):
            formal = [r for r in r_s.json()["rows"] if r["status"] != "corrected"]
            assert len(formal) == len(r_11.json()["rows"])
            assert r_s.json()["stats"]["half_sessions"] == r_11.json()["stats"]["half_sessions"]

    for qs in ("month=2026-13", "month=bad"):
        assert client.get(f"/api/sickness?{qs}").status_code == 400
        assert client.get(f"/api/reports/11?{qs}").status_code == 400
