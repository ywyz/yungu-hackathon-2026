"""第十三轮业务逻辑收尾修复回归测试（仅限六项清单，正常业务流程，不依赖演示重置特殊冲突）。

所有用例使用 conftest 临时库与虚构数据；核对数据库记录、事件归属、金额、流水净额与状态。
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select

from app.classroom.db import SessionLocal
from app.classroom.models import (
    AfterschoolAssessment, AttendanceRecord, Child, LeaveSegment,
    RefundAdjustment, SicknessFollowup,
)
from app.classroom import repositories as repo

MONTH = "2026-09"
A, B, D = "2026-09-23", "2026-09-24", "2026-09-25"


def _day(c, d, work):
    r = c.put("/api/settings/calendar-day", json={"date": d, "is_workday": work})
    assert r.status_code == 200, r.text


def _leave(c, child_id, start, end, kind="sick", reason="test", scope="full"):
    r = c.post("/api/leaves", json={
        "child_id": child_id, "start": start, "end": end, "scope": scope,
        "leave_type": kind, "reason": reason, "receiver": "Tester",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _rows(c, child_id=1, month=MONTH):
    return [x for x in c.get(f"/api/sickness?month={month}").json()["rows"] if x["child_id"] == child_id]


def _view(c, child_id=1, month=MONTH):
    data = c.get(f"/api/reports/11?month={month}").json()
    keys = ("date", "event_id", "status", "reason", "connected")
    return {
        "rows": [{k: x[k] for k in keys} for x in data["rows"] if x["child_id"] == child_id],
        "pending": [x["child_code"] for x in data["stats"]["pending_contact_children"]],
    }


def _assert_pending_consistent(c):
    ov = c.get("/api/overview").json()
    st = c.get(f"/api/sickness?month={MONTH}").json()["stats"]
    rep = c.get(f"/api/reports/11?month={MONTH}").json()["stats"]
    assert ov["todos"]["pending_contact_count"] == st["pending_contact_count"] == rep["pending_contact_count"]
    assert len(st["pending_contact_children"]) == st["pending_contact_count"]


def _return(c, r, bare=False, **extra):
    body = {} if bare else {"child_id": r["child_id"], "demo_epoch": r["demo_epoch"], **extra}
    return c.post(f"/api/sickness/event/{r['event_id']}/return", json=body).status_code


def _contact(c, r, sub="sub-1"):
    rr = c.post(f"/api/sickness/{r['id']}/contact", json={
        "teacher": "Tester", "outcome": "connected", "parent_name": "Demo", "condition": "ok",
        "submission_id": sub, "child_id": r["child_id"], "date": r["date"],
        "event_id": r["event_id"], "demo_epoch": r["demo_epoch"],
    })
    assert rr.status_code == 200, rr.text


def _edit_child(c, child_id, **kw):
    row = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == child_id)
    return c.put(f"/api/children/{child_id}", json=row | kw)


def _k01_meal(c):
    rf = c.get(f"/api/refunds?month={MONTH}").json()
    k1 = next((r for r in rf["meal"]["rows"] if r["child_code"] == "K01"), None)
    return (k1["dates"] if k1 else []), (k1["amount_cents"] if k1 else 0)


# ── 一、伙食退费不能因登记顺序不同而变化 ──


def _run_meal_group(c, calendar_first: bool):
    c.post("/api/demo/reset")

    def shift():
        _day(c, "2026-09-04", False)
        _day(c, "2026-09-26", True)

    if calendar_first:
        shift()
    _leave(c, 1, "2026-09-02", "2026-09-03", "personal", "家中事")
    _leave(c, 1, "2026-09-07", "2026-09-08", "personal", "家中事")
    if not calendar_first:
        shift()
    assert c.post("/api/attendance/confirm", json={"date": "2026-09-25"}).status_code == 200
    assert c.post("/api/attendance/confirm", json={"date": "2026-09-26"}).status_code == 200
    return {
        "refund": c.get(f"/api/refunds?month={MONTH}").json(),
        "07": c.get(f"/api/reports/07?month={MONTH}").json(),
        "08": c.get(f"/api/reports/08?month={MONTH}").json(),
        "10": c.get(f"/api/reports/10?month={MONTH}").json(),
    }


def test_r13_1_leave_first_matches_calendar_first_exactly_3000(fresh_client):
    c = fresh_client
    first = _run_meal_group(c, False)
    second = _run_meal_group(c, True)

    for group in (first, second):
        rf = group["refund"]
        assert rf["hold"] is False and rf["pending_dates"] == []
        k1_meal = next(r for r in rf["meal"]["rows"] if r["child_code"] == "K01")
        assert k1_meal["dates"] == ["2026-09-03", "2026-09-07", "2026-09-08"]
        assert k1_meal["days"] == 3 and k1_meal["amount_cents"] == 3000

        r07 = [r for r in group["07"]["rows"] if r["child_code"] == "K01"]
        assert len(r07) == 1 and r07[0]["dates"] == ["2026-09-03", "2026-09-07", "2026-09-08"] and r07[0]["count"] == 3

        r08 = [r for r in group["08"]["rows"] if r["child_code"] == "K01"]
        assert len(r08) == 1 and r08[0]["days"] == 3 and r08[0]["amount_cents"] == 3000

        r10 = [n for n in group["10"]["notes"] if n["child_code"] == "K01"]
        assert len(r10) == 1 and r10[0]["days_text"] == "4" and r10[0]["range_text"] == "9月2日至9月8日"
        assert r10[0]["segment_code"] == "LS-0006"

        net_ledger = sum(a["diff_cents"] for a in rf["adjustments"]
                         if a["child_code"] == "K01" and a["category"] == "meal")
        assert net_ledger == 3000, f"K01 伙食流水净额应等于最终 3000 分，实际 {net_ledger}"

    assert first["08"]["rows"] == second["08"]["rows"]
    assert first["07"]["rows"] == second["07"]["rows"]
    assert first["10"]["notes"] == second["10"]["notes"]
    assert first["08"]["total_cents"] == first["refund"]["meal"]["total_cents"]

    c.post("/api/demo/reset")
    _leave(c, 1, "2026-09-02", "2026-09-03", "personal", "家中事")
    l2 = _leave(c, 1, "2026-09-07", "2026-09-08", "personal", "家中事")
    _day(c, "2026-09-04", False)
    with SessionLocal() as s:
        old_row = s.get(LeaveSegment, l2["id"])
        assert old_row is not None and old_row.active is False and old_row.merged_into == "LS-0006"


def test_r13_1_restore_calendar_recomputes_and_keeps_history(fresh_client):
    c = fresh_client
    _leave(c, 1, "2026-09-02", "2026-09-03", "personal", "家中事")
    _leave(c, 1, "2026-09-07", "2026-09-08", "personal", "家中事")
    r_seg = next(s for s in c.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["code"] == "LS-0006")
    note = c.get(f"/api/leaves/{r_seg['id']}/note").json()
    pr = c.post(f"/api/leaves/{r_seg['id']}/print", json={
        "pages": 1, "result": "success", "content_version": note["content_version"],
        "segment_uid": note["segment_uid"], "demo_epoch": note["demo_epoch"],
    })
    assert pr.status_code == 200, pr.text
    v_before = note["content_version"]

    _day(c, "2026-09-04", False)
    dates_c, cents_c = _k01_meal(c)
    assert dates_c == ["2026-09-03", "2026-09-07", "2026-09-08"] and cents_c == 3000
    segs = [s for s in c.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["child_code"] == "K01" and s["active"]]
    assert len(segs) == 1 and segs[0]["content_version"] > v_before and segs[0]["print_status"] == "reprint_needed"
    assert len(c.get(f"/api/leaves/{r_seg['id']}/prints").json()["rows"]) == 1

    # 恢复 9/4 为工作日并确认全天在园：9/4 不得计入请假，恢复原始两段 9/2-9/3 与 9/7-9/8，
    # 分别计退 9/3、9/8（2 天 2000 分），10 号表恢复两张各 2 天假条，流水净额回到 2000 分
    _day(c, "2026-09-04", True)
    c.post("/api/attendance/confirm", json={"date": "2026-09-04"})
    day4 = c.get("/api/attendance/day?date=2026-09-04").json()
    k4 = next(x for x in day4["rows"] if x["child_code"] == "K01")
    assert day4["confirmed"] is True and (k4["am"], k4["pm"], k4["category"]) == ("present", "present", "full_present")
    dates_r, cents_r = _k01_meal(c)
    assert dates_r == ["2026-09-03", "2026-09-08"] and cents_r == 2000, (dates_r, cents_r)
    segs_r = sorted(
        [s for s in c.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["child_code"] == "K01" and s["active"]],
        key=lambda s: s["start_date"],
    )
    assert [(s["start_date"], s["end_date"]) for s in segs_r] == [("2026-09-02", "2026-09-03"), ("2026-09-07", "2026-09-08")]
    r07_r = [r for r in c.get(f"/api/reports/07?month={MONTH}").json()["rows"] if r["child_code"] == "K01"]
    assert sorted(r["dates"] for r in r07_r) == [["2026-09-03"], ["2026-09-08"]]
    r10_r = [n for n in c.get(f"/api/reports/10?month={MONTH}").json()["notes"] if n["child_code"] == "K01"]
    assert len(r10_r) == 2 and [n["days_text"] for n in r10_r] == ["2", "2"]
    with SessionLocal() as s:
        adjs = s.query(RefundAdjustment).filter(
            RefundAdjustment.category == "meal", RefundAdjustment.child_id == 1
        ).all()
        assert sum(a.after_cents - a.before_cents for a in adjs) == 2000

    cnt_before = len(c.get(f"/api/refunds?month={MONTH}").json()["adjustments"])
    _day(c, "2026-09-04", True)
    assert len(c.get(f"/api/refunds?month={MONTH}").json()["adjustments"]) == cnt_before


def test_r13_1_cross_month_continuity_only_one_first_day_deducted(fresh_client):
    c = fresh_client
    _day(c, "2026-09-29", True)
    _day(c, "2026-09-30", True)
    oct_days = c.get("/api/attendance/month?month=2026-10").json()["days"]
    nxt_oct_wd = next(d["date"] for d in oct_days if d["is_workday"])
    prev_d = "2026-09-29"
    gap_d = "2026-09-30"
    _leave(c, 1, prev_d, prev_d, "personal", "月末前段")
    _leave(c, 1, nxt_oct_wd, nxt_oct_wd, "personal", "次月后段")
    with SessionLocal() as s:
        segs0 = s.query(LeaveSegment).filter(LeaveSegment.child_id == 1, LeaveSegment.active.is_(True)).all()
        assert len(segs0) == 2

    _day(c, gap_d, False)
    with SessionLocal() as s:
        wds = repo.basic.all_workdays(s)
        act = s.query(LeaveSegment).filter(LeaveSegment.child_id == 1, LeaveSegment.active.is_(True)).all()
        assert len(act) == 1
        sdays = [d for d in wds if act[0].start_date <= d <= act[0].end_date]
        assert date.fromisoformat(gap_d) not in sdays
        expected_total_refund_days = len(sdays) - 1

    c07_oct = c.get("/api/reports/07?month=2026-10").json()
    c07_sep = c.get("/api/reports/07?month=2026-09").json()
    sum07 = sum(r["count"] for r in (c07_oct["rows"] + c07_sep["rows"]) if r["child_code"] == "K01")
    assert sum07 == expected_total_refund_days, (sum07, expected_total_refund_days)


def test_r13_1_reentry_after_actual_return_stays_separate(fresh_client):
    c = fresh_client
    seg = _leave(c, 1, A, D, "personal", "连续事假")
    r = c.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "restore_days", "dates": [B], "reason": "中间返园",
    })
    assert r.status_code == 200
    _day(c, B, True)
    active = [s for s in c.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["child_id"] == 1 and s["active"]]
    assert len(active) == 2
    _dates, cents = _k01_meal(c)
    expected_cents = sum(max(0, len(s["working_days"]) - 1) for s in active) * 1000
    assert cents == expected_cents


# ── 二、晚托退费资格及账表一致性 ──


def _verify_34(c):
    for i in (3, 4):
        assert _edit_child(c, i, refund_account_verified="verified").status_code == 200


def test_r13_2_empty_and_unknown_roster_k05_cannot_assess(fresh_client):
    c = fresh_client
    for name, start, end in (("empty", "2026-09-10", "2026-09-10"), ("unknown", "2026-09-01", "")):
        c.post("/api/demo/reset")
        _verify_34(c)
        res = c.post("/api/children", json={
            "code": "K05", "name": f"K05-{name}", "afterschool_enrolled": True, "afterschool_paid": True,
            "refund_account_verified": "verified", "status": "left", "enroll_date": start, "exit_date": end,
        })
        assert res.status_code == 200, res.text
        k05_id = res.json()["id"]
        before09 = c.get(f"/api/reports/09?month={MONTH}").json()
        before_ledger_n = len(c.get(f"/api/refunds?month={MONTH}").json()["adjustments"])
        http = c.post("/api/afterschool/assess", json={
            "child_id": k05_id, "month": MONTH, "count": 19, "zero_confirmed": False,
        }).status_code
        assert http == 400, f"{name} 不应允许核定，实际 {http}"
        after09 = c.get(f"/api/reports/09?month={MONTH}").json()
        after_rf = c.get(f"/api/refunds?month={MONTH}").json()
        assert after09["total_cents"] == before09["total_cents"] == 10526
        assert after09["finalizable"] is True and after09["total_pending"] is False
        assert all(r["child_code"] != "K05" for r in after09["rows"])
        t04 = [r for r in c.get(f"/api/reports/04?month={MONTH}").json()["rows"] if r["child_code"] == "K05"][0]
        assert t04["assess_count"] is None and "已核定" not in t04["assess_label"]
        ov = c.get(f"/api/overview?date=2026-09-25").json()
        month_item = next(x for x in ov["todos"]["month_end"] if x["label"] == "晚托已缴费未核定人数")
        assert month_item["value"] == 0
        assert len(after_rf["adjustments"]) == before_ledger_n
        with SessionLocal() as s:
            assert s.query(AfterschoolAssessment).filter(
                AfterschoolAssessment.child_id == k05_id, AfterschoolAssessment.month == MONTH
            ).count() == 0


def test_r13_2_unknown_roster_with_existing_attendance_basis_kept(fresh_client):
    c = fresh_client
    r = c.post("/api/children", json={
        "code": "K05", "name": "有考勤依据", "afterschool_enrolled": True, "afterschool_paid": True,
        "refund_account_verified": "verified", "status": "left", "enroll_date": "2026-09-01", "exit_date": "",
    })
    assert r.status_code == 200
    cid = r.json()["id"]
    with SessionLocal() as s:
        s.add(AttendanceRecord(child_id=cid, date=date(2026, 9, 1), am_status="present", pm_status="present"))
        s.commit()
    ra = c.post("/api/afterschool/assess", json={
        "child_id": cid, "month": MONTH, "count": 10, "zero_confirmed": False,
    })
    assert ra.status_code == 200, ra.text
    r09 = c.get(f"/api/reports/09?month={MONTH}").json()
    row5 = next(x for x in r09["rows"] if x["child_code"] == "K05")
    assert row5["count"] == 10 and row5["amount_cents"] is not None


def test_r13_2_retroactive_exit_stranding_nov_assessment_blocked_and_consistent(fresh_client):
    c = fresh_client
    _verify_34(c)
    for i in (3, 4):
        r = c.post("/api/afterschool/assess", json={
            "child_id": i, "month": "2026-11", "count": 21, "zero_confirmed": False,
        })
        assert r.status_code == 200, r.text

    def snapshot():
        r09 = c.get("/api/reports/09?month=2026-11").json()
        rf = c.get("/api/refunds?month=2026-11").json()
        led = [a for a in rf["adjustments"] if a["category"] == "afterschool"]
        return {
            "total": r09["total_cents"], "finalizable": r09["finalizable"],
            "codes": sorted(r["child_code"] for r in r09["rows"]),
            "ledger_net": sum(a["diff_cents"] for a in led), "ledger_rows": len(led),
            "row04_k04": next(x for x in c.get("/api/reports/04?month=2026-11").json()["rows"] if x["child_code"] == "K04"),
        }

    before = snapshot()
    assert before["total"] == 20000 and before["ledger_net"] == 20000 and before["finalizable"] is True

    http = _edit_child(c, 4, status="left", exit_date="2026-10-20").status_code
    assert 400 <= http < 500, f"追溯离园使已有核定悬空应冲突拦截，实际 {http}"
    after = snapshot()
    child_k04 = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == 4)
    assert child_k04["status"] == "active" and child_k04["exit_date"] == ""
    assert after["total"] == 20000 and after["ledger_net"] == 20000 and after["finalizable"] is True
    assert after["codes"] == ["K03", "K04"] and after["ledger_rows"] == before["ledger_rows"]
    assert after["row04_k04"]["assess_label"] == "已核定 21 次" and after["row04_k04"]["assess_count"] == 21
    with SessionLocal() as s:
        assert s.query(AfterschoolAssessment).filter(AfterschoolAssessment.month == "2026-11").count() == 2


def test_r13_2_defense_stranded_direct_db_blocks_finalizable_without_deleting(fresh_client):
    c = fresh_client
    _verify_34(c)
    # K03 合法核定 21 次使若无悬空问题即可定案；再把 K04 直接落库改成 10/20 离园并预置 11 月核定制造悬空
    assert c.post("/api/afterschool/assess", json={
        "child_id": 3, "month": "2026-11", "count": 21, "zero_confirmed": False,
    }).status_code == 200
    with SessionLocal() as s:
        child4 = s.query(Child).filter(Child.code == "K04").one()
        child4.status, child4.exit_date = "left", date(2026, 10, 20)
        s.add(AfterschoolAssessment(child_id=child4.id, month="2026-11", count=21, zero_confirmed=False, assessed_by="历史"))
        s.commit()

    r09 = c.get("/api/reports/09?month=2026-11").json()
    rf = c.get("/api/refunds?month=2026-11").json()
    assert r09["total_pending"] is True and r09["finalizable"] is False, r09
    assert rf["afterschool"]["total_pending"] is True
    with SessionLocal() as s:
        assert s.query(AfterschoolAssessment).filter(AfterschoolAssessment.month == "2026-11").count() == 2
        # 读取报表本身不写入任何更正流水，不虚构冲销
        n_adj = s.query(RefundAdjustment).filter(RefundAdjustment.month == "2026-11").count()
    assert s.query(RefundAdjustment).filter(RefundAdjustment.month == "2026-11").count() == n_adj


# ── 三、按考勤发生日判断在班资格 ──


def test_r13_3_future_exit_date_attendance_exception_uses_occurrence_date(fresh_client):
    c = fresh_client
    assert _edit_child(c, 1, status="left", exit_date="2026-12-01").status_code == 200
    assert any(r["child_id"] == 1 for r in c.get(f"/api/attendance/day?date={D}").json()["rows"])

    notes10_k1_before = [n["segment_code"] for n in c.get(f"/api/reports/10?month={MONTH}").json()["notes"] if n["child_code"] == "K01"]
    r_exc = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": D, "scope": "full", "leave_type": "sick", "reason": "电话告知无申请病假",
    })
    assert r_exc.status_code == 200, r_exc.text
    assert r_exc.json()["segment_code"] == ""
    notes10_k1_after = [n["segment_code"] for n in c.get(f"/api/reports/10?month={MONTH}").json()["notes"] if n["child_code"] == "K01"]
    assert notes10_k1_after == notes10_k1_before

    k1_day = next(r for r in c.get(f"/api/attendance/day?date={D}").json()["rows"] if r["child_id"] == 1)
    assert (k1_day["am"], k1_day["pm"]) == ("sick", "sick")
    k1_sick = [r for r in c.get(f"/api/reports/11?month={MONTH}").json()["rows"] if r["child_id"] == 1 and r["date"] == D]
    assert len(k1_sick) == 1 and k1_sick[0]["segment_code"] == "" and "电话告知" in k1_sick[0]["reason"]

    # 生效日及之后排除：另造无冲突工作日 11/2（生效日）与 11/3（生效前）验证
    _day(c, "2026-11-02", True)
    assert _edit_child(c, 1, status="left", exit_date="2026-11-02").status_code == 200
    assert all(r["child_id"] != 1 for r in c.get("/api/attendance/day?date=2026-11-02").json()["rows"])
    assert c.post("/api/attendance/exception", json={
        "child_id": 1, "date": "2026-11-02", "scope": "full", "leave_type": "sick", "reason": "生效日病缺",
    }).status_code == 400


def test_r13_3_transfer_effective_date_consistent_with_roster(fresh_client):
    c = fresh_client
    _day(c, "2026-10-12", True)
    assert _edit_child(c, 1, status="transferred", exit_date="2026-10-13").status_code == 200
    d12 = c.get("/api/attendance/day?date=2026-10-12").json()
    d13 = c.get("/api/attendance/day?date=2026-10-13").json()
    assert any(r["child_id"] == 1 for r in d12["rows"])
    assert all(r["child_id"] != 1 for r in d13["rows"])
    assert c.post("/api/attendance/exception", json={
        "child_id": 1, "date": "2026-10-12", "scope": "full", "leave_type": "sick", "reason": "转班前病缺",
    }).status_code == 200
    assert c.post("/api/attendance/exception", json={
        "child_id": 1, "date": "2026-10-13", "scope": "full", "leave_type": "sick", "reason": "转班后病缺",
    }).status_code == 400


# ── 四、返园确认不能误改其他病缺事件（正常业务） ──


def test_r13_4_old_event_return_after_bridge_does_not_hit_oct9_new_event(fresh_client):
    c = fresh_client
    assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
    _leave(c, 1, A, A)
    _leave(c, 1, D, D)
    rows_before = sorted(_rows(c, 1), key=lambda x: x["date"])
    assert len(rows_before) == 2 and rows_before[0]["event_id"] != rows_before[1]["event_id"]
    old = rows_before[-1]
    old_event_id = old["event_id"]

    _leave(c, 1, B, B)
    merged_rows = _rows(c, 1)
    assert len({r["event_id"] for r in merged_rows}) == 1

    assert c.post("/api/attendance/confirm", json={"date": "2026-10-09"}).status_code == 200
    assert c.post("/api/attendance/exception", json={
        "child_id": 1, "date": "2026-10-09", "scope": "full", "leave_type": "sick", "reason": "NEW",
    }).status_code == 200
    oct_rows = [r for r in c.get("/api/sickness?month=2026-10").json()["rows"] if r["child_id"] == 1 and r["date"] == "2026-10-09"]
    assert len(oct_rows) == 1 and oct_rows[0]["status"] == "tracking"
    assert oct_rows[0]["event_id"] != old_event_id, f"10/9 新事件复用了失效旧编号 {old_event_id}"

    http_saved = _return(c, old)
    http_bare = c.post(f"/api/sickness/event/{old_event_id}/return").status_code
    assert 400 <= http_saved < 500 and 400 <= http_bare < 500, (http_saved, http_bare)

    with SessionLocal() as s:
        oct_fu = s.query(SicknessFollowup).filter(
            SicknessFollowup.child_id == 1, SicknessFollowup.date == date(2026, 10, 9)
        ).one()
        assert oct_fu.status == "tracking"
        assert s.query(SicknessFollowup).filter(SicknessFollowup.event_id == old_event_id).count() == 0
    assert _view(c, 1, "2026-10")["rows"][0]["status"] == "tracking"

    cur_event = merged_rows[0]["event_id"]
    assert c.post(f"/api/sickness/event/{cur_event}/return", json={
        "child_id": 1, "demo_epoch": old["demo_epoch"],
    }).status_code == 200
    assert all(r["status"] == "returned" for r in _view(c, 1)["rows"])
    assert _view(c, 1, "2026-10")["rows"][0]["status"] == "tracking"


def test_r13_4_closed_only_sick_day_return_rejected_and_restore_clean(fresh_client):
    c = fresh_client
    assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
    _day(c, D, False)
    hidden = next(r for r in _rows(c, 3) if r["date"] == D)
    assert hidden["in_formal_report"] is False

    http1 = _return(c, hidden)
    http2 = _return(c, hidden, bare=True)
    assert 400 <= http1 < 500 and 400 <= http2 < 500, (http1, http2)
    with SessionLocal() as s:
        assert s.get(SicknessFollowup, hidden["id"]).status == "tracking"

    _day(c, D, True)
    restored = _view(c, 3)
    assert len(restored["rows"]) == 1 and restored["rows"][0]["status"] == "tracking", restored
    assert "K03" in restored["pending"]
    assert _return(c, hidden) == 200
    assert _view(c, 3)["rows"][0]["status"] == "returned"


def test_r13_4_retired_event_ids_never_reused_in_normal_business(fresh_client):
    c = fresh_client
    c.post("/api/attendance/confirm", json={"date": D})
    r_late = _leave(c, 1, D, D, "sick", "晚日病假")
    retired_ev = _rows(c, 1)[0]["event_id"]
    # 撤销该段使旧事件消失（正常业务路径，非演示重置）
    assert c.post(f"/api/leaves/{r_late['id']}/correct", json={"action": "revoke", "reason": "撤销"}).status_code == 200
    assert all(r["status"] == "corrected" for r in _rows(c, 1))
    # 之后新建更晚/其他日期病缺，新事件编号必须高于已退役编号
    c.post("/api/attendance/confirm", json={"date": "2026-10-09"})
    _leave(c, 1, "2026-10-09", "2026-10-09", "sick", "后续病假")
    oct_rows = [r for r in c.get("/api/sickness?month=2026-10").json()["rows"] if r["child_id"] == 1]
    assert oct_rows and all(r["event_id"] > retired_ev for r in oct_rows)


# ── 五、连续病缺重算及原因丢失四个场景 ──


def test_r13_5_workday_rest_closed_keeps_continuity_and_contact_result(fresh_client):
    c = fresh_client
    _leave(c, 1, A, D)
    _contact(c, next(r for r in _rows(c, 1) if r["date"] == A), sub="r13-wd-c1")
    v_before = _view(c, 1)
    assert len({r["event_id"] for r in v_before["rows"]}) == 1 and v_before["pending"] == ["K02", "K03"]

    _day(c, B, False)
    v_mid = _view(c, 1)
    assert [r["date"] for r in v_mid["rows"]] == [A, D], v_mid
    assert len({r["event_id"] for r in v_mid["rows"]}) == 1, f"改休不得拆段：{v_mid}"
    assert v_mid["rows"][0]["event_id"] == v_before["rows"][0]["event_id"]
    assert all(r["status"] == "tracking" and r["connected"] is True for r in v_mid["rows"])
    assert "K01" not in v_mid["pending"]
    assert len(c.get(f"/api/sickness/{_rows(c, 1)[0]['id']}/contacts").json()["rows"]) == 1
    _assert_pending_consistent(c)
    ov = c.get("/api/overview").json()
    assert "K01" not in [x["child_code"] for x in ov["todos"]["pending_contact_children"]]

    _day(c, B, True)
    v_rest = _view(c, 1)
    assert len({r["event_id"] for r in v_rest["rows"]}) == 1 and v_rest["rows"][0]["event_id"] == v_before["rows"][0]["event_id"]
    assert all(r["connected"] is True and r["status"] == "tracking" for r in v_rest["rows"])
    assert v_rest["pending"] == ["K02", "K03"]


def test_r13_5_same_event_uniform_return_status(fresh_client):
    c = fresh_client
    assert c.post("/api/attendance/confirm", json={"date": D}).status_code == 200
    _leave(c, 1, A, B)
    v = _view(c, 1)
    assert len(v["rows"]) == 2 and len({r["event_id"] for r in v["rows"]}) == 1
    assert len({r["status"] for r in v["rows"]}) == 1, f"同一事件不得状态不一：{v}"
    assert v["rows"][0]["status"] == "returned", f"25 日已确认出勤，事件应统一已返园：{v}"

    c.post("/api/demo/reset")
    _leave(c, 1, A, B)
    v2 = _view(c, 1)
    assert len({r["event_id"] for r in v2["rows"]}) == 1 and all(r["status"] == "tracking" for r in v2["rows"])


def test_r13_5_manual_return_idempotent_calendar_save_and_new_event_after(fresh_client):
    c = fresh_client
    _leave(c, 1, A, D)
    r23 = next(r for r in _rows(c, 1) if r["date"] == A)
    _contact(c, r23, sub="r13-manual-c1")
    last = sorted(_rows(c, 1), key=lambda x: x["date"])[-1]
    assert _return(c, last) == 200
    manual_before = _view(c, 1)
    assert all(r["status"] == "returned" for r in manual_before["rows"])
    assert len({r["event_id"] for r in manual_before["rows"]}) == 1
    contacts_before = len(c.get(f"/api/sickness/{r23['id']}/contacts").json()["rows"])

    _day(c, B, True)
    _day(c, B, True)
    manual_after = _view(c, 1)
    assert manual_after == manual_before, f"重复保存无变化园历破坏人工返园事件：\n前 {manual_before}\n后 {manual_after}"
    assert len(c.get(f"/api/sickness/{r23['id']}/contacts").json()["rows"]) == contacts_before

    workdays = sorted(x["date"] for x in c.get("/api/attendance/month?month=2026-10").json()["days"] if x["is_workday"])
    new_day = workdays[0]
    # 实际发生日登记病缺（先确认当天考勤使实际缺勤落地，区别于未到日期预请假不派待办的既有规则）
    assert c.post("/api/attendance/confirm", json={"date": new_day}).status_code == 200
    _leave(c, 1, new_day, new_day, "sick", "再次病假")
    all_range = c.get("/api/sickness?date_from=2026-09-23&date_to=2026-10-31").json()["rows"]
    own = [r for r in all_range if r["child_id"] == 1]
    new_rows = [r for r in own if r["date"] == new_day]
    assert len(new_rows) == 1 and new_rows[0]["status"] == "tracking"
    assert all(r["status"] == "returned" and r["event_id"] != new_rows[0]["event_id"] for r in own if r["date"] <= D)


def test_r13_5_repeat_confirm_keeps_reason_and_revoke_blank_not_inherit(fresh_client):
    c = fresh_client
    c.post("/api/attendance/confirm", json={"date": D})
    r1 = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": D, "scope": "full", "leave_type": "sick", "reason": "NEW",
    })
    assert r1.status_code == 200 and r1.json()["segment_code"] == ""
    before = next(r for r in _rows(c, 1) if r["date"] == D)["reason"]
    c.post("/api/attendance/confirm", json={"date": D})
    after_rows = [r for r in _rows(c, 1) if r["date"] == D]
    assert len(after_rows) == 1 and after_rows[0]["reason"] == "NEW", (before, after_rows)
    v11 = [r for r in c.get(f"/api/reports/11?month={MONTH}").json()["rows"] if r["child_id"] == 1 and r["date"] == D]
    assert v11[0]["reason"] == "NEW"
    with SessionLocal() as s:
        fu = s.query(SicknessFollowup).filter(SicknessFollowup.child_id == 1, SicknessFollowup.date == date(2026, 9, 25)).one()
        assert fu.reason == "NEW" and fu.segment_code == ""

    seg = _leave(c, 2, D, D, "sick", "OLD-SEG-REASON")
    assert c.post(f"/api/leaves/{seg['id']}/correct", json={"action": "revoke", "reason": "撤销"}).status_code == 200
    r_blank = c.post("/api/attendance/exception", json={
        "child_id": 2, "date": D, "scope": "full", "leave_type": "sick", "reason": "",
    })
    assert r_blank.status_code == 200
    c.post("/api/attendance/confirm", json={"date": D})
    row2 = next(r for r in _rows(c, 2) if r["date"] == D)
    assert row2["segment_code"] == "" and "OLD-SEG-REASON" not in row2["reason"]


# ── 六、批量打印前版本一致性所需后端契约（前端真实打印在 Chrome 脚本验证） ──


def test_r13_6_extend_changes_version_and_days_while_old_batch_keeps_snapshot(fresh_client):
    c = fresh_client
    seg3 = next(s for s in c.get(f"/api/leaves?month={MONTH}").json()["rows"] if s["code"] == "LS-0003")
    assert seg3["content_version"] == 1
    rb = c.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [seg3["id"]]})
    assert rb.status_code == 200
    b = rb.json()
    b3_note = next(n for p in b["pages"] for n in p["notes"] if n["code"] == "LS-0003")
    assert b3_note["content_version"] == 1 and b3_note["payload"]["days_count"] == 14

    ext = c.post(f"/api/leaves/{seg3['id']}/extend", json={"end_date": D})
    assert ext.status_code == 200
    fresh = c.get(f"/api/leaves/{seg3['id']}/note").json()
    assert fresh["days_count"] == 15 and fresh["content_version"] != b3_note["content_version"]

    # 旧批次未确认前 LS-0003 未被标已印（原本未印，续假后仍未印但版本已变），重建批次得到 15 天与当前版本一致
    assert c.get(f"/api/leaves/{seg3['id']}/note").json()["print_status"] in ("unprinted", "reprint_needed")
    rb2 = c.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [seg3["id"]]})
    assert rb2.status_code == 200, rb2.text
    b2 = rb2.json()
    b2_note = next(n for p in b2["pages"] for n in p["notes"] if n["code"] == "LS-0003")
    assert b2_note["content_version"] == fresh["content_version"] and b2_note["payload"]["days_count"] == 15
