"""第十四轮业务逻辑修复回归测试（仅限清单四组问题）。

全部使用 conftest 独立临时库与虚构演示数据；核对实际考勤、有效假段、
07/08/09/10/11 号表、流水净额、晚托待核/定案、病缺事件/返园与联系历史。
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select

from app.classroom.db import SessionLocal
from app.classroom.models import (
    AfterschoolAssessment, AuditLog, LeaveSegment, RefundAdjustment, SicknessFollowup,
)

M = "2026-09"


def d(n: int) -> str:
    return f"{M}-{n:02d}"


def _day(c, n: int, work: bool) -> None:
    r = c.put("/api/settings/calendar-day", json={"date": d(n), "is_workday": work})
    assert r.status_code == 200, r.text


def _confirm(c, n: int) -> dict:
    r = c.post("/api/attendance/confirm", json={"date": d(n)})
    assert r.status_code == 200, r.text
    return r.json()


def _leave(c, a: int, b: int, kind: str = "personal"):
    r = c.post("/api/leaves", json={
        "child_id": 1, "start": d(a), "end": d(b), "scope": "full",
        "leave_type": kind, "reason": kind, "receiver": "Tester",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _meal_state(c) -> dict:
    rf = c.get(f"/api/refunds?month={M}").json()
    k1_rows08 = [r for r in c.get(f"/api/reports/08?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r07 = [r for r in c.get(f"/api/reports/07?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r10 = [n for n in c.get(f"/api/reports/10?month={M}").json()["notes"] if n["child_code"] == "K01"]
    segs = sorted(
        [s for s in c.get(f"/api/leaves?month={M}").json()["rows"]
         if s["child_code"] == "K01" and s["active"]],
        key=lambda s: s["start_date"],
    )
    ledger = sum(
        a["diff_cents"] for a in rf["adjustments"]
        if a["child_code"] == "K01" and a["category"] == "meal"
    )
    return {"rf": rf, "08": k1_rows08, "07": r07, "10": r10, "segs": segs, "net": ledger}


def _assert_two_sept_meal_2000(c) -> None:
    st = _meal_state(c)
    day4 = c.get(f"/api/attendance/day?date={d(4)}").json()
    k4 = next(r for r in day4["rows"] if r["child_code"] == "K01")
    assert day4["confirmed"] is True and day4["is_workday"] is True
    assert (k4["am"], k4["pm"], k4["category"]) == ("present", "present", "full_present")

    ranges = [(s["start_date"], s["end_date"], s["leave_type"]) for s in st["segs"]]
    assert ranges == [(d(2), d(3), "personal"), (d(7), d(8), "personal")], ranges
    assert len(st["segs"][0]["working_days"]) == 2 and len(st["segs"][1]["working_days"]) == 2

    assert sorted(x["dates"] for x in st["07"]) == [[d(3)], [d(8)]], st["07"]
    assert sum(x["count"] for x in st["07"]) == 2
    assert len(st["08"]) == 1 and st["08"][0]["dates"] == [d(3), d(8)], st["08"]
    assert st["08"][0]["days"] == 2 and st["08"][0]["amount_cents"] == 2000
    assert len(st["10"]) == 2, st["10"]
    assert [n["days_text"] for n in st["10"]] == ["2", "2"]
    assert [n["range_text"] for n in st["10"]] == ["9月2日至9月3日", "9月7日至9月8日"]
    assert st["net"] == 2000, f"伙食流水净额应为 2000，实际 {st['net']}"

    n_adj = len(st["rf"]["adjustments"])
    vers = [s["content_version"] for s in st["segs"]]
    _day(c, 4, True)
    _confirm(c, 4)
    st2 = _meal_state(c)
    assert len(st2["rf"]["adjustments"]) == n_adj, "重复保存/确认不得重复记账"
    assert [s["content_version"] for s in st2["segs"]] == vers
    assert st2["net"] == 2000


# ── 一、园历恢复后的请假段及伙食退费 ──


def test_r14_1_two_leaves_restore_splits_by_present_fact(fresh_client):
    c = fresh_client
    _confirm(c, 4)
    l1 = _leave(c, 2, 3, "personal")
    _leave(c, 7, 8, "personal")
    note1 = c.get(f"/api/leaves/{l1['id']}/note").json()
    pr = c.post(f"/api/leaves/{l1['id']}/print", json={
        "pages": 1, "result": "success", "content_version": note1["content_version"],
        "segment_uid": note1["segment_uid"], "demo_epoch": note1["demo_epoch"],
    })
    assert pr.status_code == 200, pr.text
    before = _meal_state(c)
    assert before["net"] == 2000

    _day(c, 4, False)
    closed = _meal_state(c)
    assert closed["08"][0]["amount_cents"] == 3000 and closed["net"] == 3000
    assert len(closed["10"]) == 1 and closed["10"][0]["days_text"] == "4"

    _day(c, 4, True)
    _confirm(c, 4)
    _assert_two_sept_meal_2000(c)
    assert len(c.get(f"/api/leaves/{l1['id']}/prints").json()["rows"]) == 1


def test_r14_1_explicit_restore_days_then_calendar_roundtrip(fresh_client):
    c = fresh_client
    seg = _leave(c, 2, 8, "personal")
    rc = c.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "restore_days", "dates": [d(4)], "reason": "9/4 实际返园",
    })
    assert rc.status_code == 200, rc.text
    _confirm(c, 4)
    _assert_two_sept_meal_2000(c)

    _day(c, 4, False)
    assert _meal_state(c)["08"][0]["amount_cents"] == 3000
    _day(c, 4, True)
    _confirm(c, 4)
    _assert_two_sept_meal_2000(c)


def test_r14_1_different_types_no_swallow_or_duplicate_refund(fresh_client):
    c = fresh_client
    _leave(c, 2, 3, "personal")
    _leave(c, 4, 7, "sick")
    _leave(c, 8, 9, "personal")

    _day(c, 4, False)
    _day(c, 7, False)
    _day(c, 4, True)
    _confirm(c, 4)
    _day(c, 7, True)
    _confirm(c, 7)

    st = _meal_state(c)
    assert sorted((s["start_date"], s["end_date"], s["leave_type"]) for s in st["segs"]) == sorted([
        (d(2), d(3), "personal"), (d(4), d(7), "sick"), (d(8), d(9), "personal"),
    ])
    all07_dates = [dt for r in st["07"] for dt in r["dates"]]
    assert sorted(all07_dates) == [d(3), d(7), d(9)] and len(all07_dates) == len(set(all07_dates)), st["07"]
    assert len(st["08"]) == 1 and st["08"][0]["dates"] == [d(3), d(7), d(9)]
    assert st["08"][0]["days"] == 3 and st["08"][0]["amount_cents"] == 3000
    assert len(st["10"]) == 3 and [n["days_text"] for n in st["10"]] == ["2", "2", "2"]
    assert st["net"] == 3000, f"三段恢复后流水净额应为 3000，实际 {st['net']}"

    # 仅改休/恢复其中一个中间日，同样不得串改其它假别或重复计退
    _day(c, 4, False)
    _day(c, 4, True)
    _confirm(c, 4)
    st2 = _meal_state(c)
    assert st2["08"][0]["amount_cents"] == 3000 and st2["net"] == 3000
    assert sorted(dt for r in st2["07"] for dt in r["dates"]) == [d(3), d(7), d(9)]


# ── 二、晚托资格变化后的待核与定案 ──


def _setup_nov_afterschool(c) -> None:
    for date_str in c.get("/api/refunds?month=2026-11").json()["pending_dates"]:
        r = c.post("/api/attendance/confirm", json={"date": date_str})
        assert r.status_code == 200, r.text
    for cid in (3, 4):
        row = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == cid)
        assert c.put(f"/api/children/{cid}", json=row | {"refund_account_verified": "verified"}).status_code == 200
        r = c.post("/api/afterschool/assess", json={
            "child_id": cid, "month": "2026-11", "count": 21, "zero_confirmed": False,
        })
        assert r.status_code == 200, r.text


def _as_state(c) -> dict:
    r09 = c.get("/api/reports/09?month=2026-11").json()
    rf = c.get("/api/refunds?month=2026-11").json()
    led = [a for a in rf["adjustments"] if a["category"] == "afterschool"]
    return {
        "total": r09["total_cents"], "total_pending": r09["total_pending"],
        "finalizable": r09["finalizable"], "attendance_pending": r09["attendance_pending"],
        "codes": [r["child_code"] for r in r09["rows"]], "ledger": led,
    }


def _check_afterschool_toggle(fresh_client, flag: str) -> None:
    c = fresh_client
    _setup_nov_afterschool(c)
    before = _as_state(c)
    assert before["total"] == 20000 and before["finalizable"] is True and before["total_pending"] is False
    assert before["attendance_pending"] is False
    assert sorted((a["child_code"], a["diff_cents"]) for a in before["ledger"]) == [("K03", 10000), ("K04", 10000)]
    n_adj = len(before["ledger"])

    child4 = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == 4)
    r_off = c.put("/api/children/4", json=child4 | {flag: False})
    assert r_off.status_code == 200, r_off.text
    off1 = _as_state(c)
    assert off1["total"] == 10000 and off1["codes"] == ["K03"]
    assert off1["total_pending"] is True and off1["finalizable"] is False, off1
    assert len(off1["ledger"]) == n_adj, "关闭资格不得虚构冲销或改写流水"

    # 重复关闭不新增流水；正常定案接口也不得在待核状态绕过（如存在定案接口由 total/finalizable 阻断）
    assert c.put("/api/children/4", json=child4 | {flag: False}).status_code == 200
    assert len(_as_state(c)["ledger"]) == n_adj

    r_on = c.put("/api/children/4", json=child4 | {flag: True})
    assert r_on.status_code == 200, r_on.text
    back = _as_state(c)
    assert back["total"] == 20000 and back["codes"] == ["K03", "K04"]
    assert back["total_pending"] is False and back["finalizable"] is True, back
    assert len(back["ledger"]) == n_adj, f"恢复{flag}后不得重复产生流水"
    assert sorted((a["child_code"], a["diff_cents"]) for a in back["ledger"]) == [("K03", 10000), ("K04", 10000)]
    with SessionLocal() as s:
        assert s.query(AfterschoolAssessment).filter(AfterschoolAssessment.month == "2026-11").count() == 2


def test_r14_2_afterschool_paid_toggle_blocks_finalizable_and_restores_clean(fresh_client):
    _check_afterschool_toggle(fresh_client, "afterschool_paid")


def test_r14_2_afterschool_enrolled_toggle_blocks_finalizable_and_restores_clean(fresh_client):
    _check_afterschool_toggle(fresh_client, "afterschool_enrolled")


# ── 三、病缺返园确认的原登记行有效性 ──


def _sick_rows(c, child_id=1):
    return [x for x in c.get(f"/api/sickness?month={M}").json()["rows"] if x["child_id"] == child_id]


def _return_row(c, row, extra: dict | None = None):
    body = {
        "child_id": row["child_id"], "demo_epoch": row["demo_epoch"],
        "followup_id": row["id"], "date": row["date"],
    }
    if extra:
        body.update(extra)
    return c.post(f"/api/sickness/event/{row['event_id']}/return", json=body)


def _pending_codes(c) -> list[str]:
    return [x["child_code"] for x in c.get(f"/api/reports/11?month={M}").json()["stats"]["pending_contact_children"]]


def _manual_audit_count(c) -> int:
    with SessionLocal() as s:
        return len(s.scalars(select(AuditLog).where(AuditLog.entity == "sickness_manual_return")).all())


def test_r14_3_valid_row_return_ignores_closed_sibling_uncontacted(fresh_client):
    c = fresh_client
    _leave(c, 23, 25, "sick")
    r23 = next(r for r in _sick_rows(c) if r["date"] == d(23))
    _day(c, 24, False)
    all_r = {r["date"]: r for r in _sick_rows(c)}
    assert all_r[d(25)]["in_formal_report"] and not all_r[d(24)]["in_formal_report"]
    assert r23["event_id"] == all_r[d(25)]["event_id"]
    assert "K01" in _pending_codes(c)

    resp = _return_row(c, all_r[d(25)])
    assert resp.status_code == 200, resp.text
    v11 = [r for r in c.get(f"/api/reports/11?month={M}").json()["rows"] if r["child_id"] == 1]
    assert [r["date"] for r in v11] == [d(23), d(25)] and all(r["status"] == "returned" for r in v11)
    hist24 = next(r for r in _sick_rows(c) if r["date"] == d(24))
    assert hist24["status"] == "tracking" and hist24["in_formal_report"] is False
    assert "K01" not in _pending_codes(c)
    ov = c.get("/api/overview").json()
    assert ov["todos"]["pending_contact_count"] == c.get(f"/api/reports/11?month={M}").json()["stats"]["pending_contact_count"]

    # 重复提交保护：不新增人工返园审计、不重复改写
    n_audit = _manual_audit_count(c)
    rep = _return_row(c, all_r[d(25)])
    assert rep.status_code == 200 and _manual_audit_count(c) == n_audit


def test_r14_3_valid_row_return_contacted_keeps_contact_history(fresh_client):
    c = fresh_client
    _leave(c, 23, 25, "sick")
    r23 = next(r for r in _sick_rows(c) if r["date"] == d(23))
    cr = c.post(f"/api/sickness/{r23['id']}/contact", json={
        "teacher": "Tester", "outcome": "connected", "parent_name": "家长", "condition": "好转",
        "submission_id": "r14-ret-c1", "child_id": 1, "date": r23["date"],
        "event_id": r23["event_id"], "demo_epoch": r23["demo_epoch"],
    })
    assert cr.status_code == 200, cr.text
    _day(c, 24, False)
    rows25 = next(r for r in _sick_rows(c) if r["date"] == d(25))
    assert "K01" not in _pending_codes(c)
    assert _return_row(c, rows25).status_code == 200
    assert len(c.get(f"/api/sickness/{r23['id']}/contacts").json()["rows"]) == 1
    assert all(r["status"] == "returned" for r in c.get(f"/api/reports/11?month={M}").json()["rows"] if r["child_id"] == 1)

    # 整段不再存在有效病缺事实（全部改休）时仍拒绝返园且零写入
    c.post("/api/demo/reset")
    _leave(c, 23, 25, "sick")
    for n in (23, 24, 25):
        _day(c, n, False)
    row25_closed = next(r for r in _sick_rows(c) if r["date"] == d(25))
    before_count = _manual_audit_count(c)
    assert _return_row(c, row25_closed).status_code == 400
    assert _manual_audit_count(c) == before_count
    assert all(r["status"] == "tracking" for r in _sick_rows(c))


def test_r14_3_stale_dialog_for_corrected_row_rejected_then_fresh_row_ok(fresh_client):
    c = fresh_client
    seg = _leave(c, 24, 24, "sick")
    orig = next(r for r in _sick_rows(c) if r["date"] == d(24))
    assert c.post(f"/api/leaves/{seg['id']}/extend", json={"end_date": d(25)}).status_code == 200
    assert c.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "restore_days", "dates": [d(24)], "reason": "24 日实际出勤",
    }).status_code == 200

    rows_now = {r["date"]: r for r in _sick_rows(c)}
    assert rows_now[d(24)]["status"] == "corrected"
    assert rows_now[d(25)]["status"] == "tracking" and rows_now[d(25)]["in_formal_report"]
    assert rows_now[d(25)]["event_id"] == orig["event_id"]
    assert "K01" in _pending_codes(c)

    n_audit = _manual_audit_count(c)
    stale = _return_row(c, orig)
    assert stale.status_code == 400, stale.text
    assert _manual_audit_count(c) == n_audit
    after25 = next(r for r in _sick_rows(c) if r["date"] == d(25))
    assert after25["status"] == "tracking" and "K01" in _pending_codes(c)
    # 错配日期/他人行 id 同样拒绝
    assert _return_row(c, after25, {"date": d(24)}).status_code == 400

    fresh = _return_row(c, after25)
    assert fresh.status_code == 200, fresh.text
    assert next(r for r in _sick_rows(c) if r["date"] == d(25))["status"] == "returned"
    assert "K01" not in _pending_codes(c)


# ── 四、主动更正无申请病缺原因 ──


def test_r14_4_explicit_reason_update_and_reconfirm_keep(fresh_client):
    c = fresh_client
    assert _confirm(c, 25)["day"]["confirmed"] is True
    r1 = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "FIRST",
    })
    assert r1.status_code == 200 and r1.json()["segment_code"] == ""
    r_contact = c.post(
        f"/api/sickness/{next(r for r in _sick_rows(c) if r['date'] == d(25))['id']}/contact",
        json={"teacher": "Tester", "outcome": "connected", "parent_name": "家长", "condition": "稳定",
              "submission_id": "r14-reason-c1"},
    )
    assert r_contact.status_code == 200
    r10_before = [n for n in c.get(f"/api/reports/10?month={M}").json()["notes"] if n["child_code"] == "K01"]

    r2 = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "REVISED",
    })
    assert r2.status_code == 200
    assert [r for r in _sick_rows(c) if r["date"] == d(25)][0]["reason"] == "REVISED"
    assert [r for r in c.get(f"/api/reports/11?month={M}").json()["rows"] if r["child_id"] == 1 and r["date"] == d(25)][0]["reason"] == "REVISED"

    _confirm(c, 25)
    rows25 = [r for r in _sick_rows(c) if r["date"] == d(25)]
    assert len(rows25) == 1 and rows25[0]["reason"] == "REVISED"
    assert rows25[0]["contact_count"] == 1 and rows25[0]["segment_code"] == ""
    r10_after = [n for n in c.get(f"/api/reports/10?month={M}").json()["notes"] if n["child_code"] == "K01"]
    assert len(r10_after) == len(r10_before), "无申请病缺更正原因不得补造假条"
    with SessionLocal() as s:
        assert s.query(SicknessFollowup).filter(SicknessFollowup.child_id == 1, SicknessFollowup.date == date(2026, 9, 25)).count() == 1


def test_r14_4_blank_then_fill_and_no_revoked_inheritance(fresh_client):
    c = fresh_client
    _confirm(c, 25)
    r0 = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "",
    })
    assert r0.status_code == 200
    rf = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "家长电话补充",
    })
    assert rf.status_code == 200
    assert next(r for r in _sick_rows(c) if r["date"] == d(25))["reason"] == "家长电话补充"
    _confirm(c, 25)
    assert next(r for r in _sick_rows(c) if r["date"] == d(25))["reason"] == "家长电话补充"

    # 已撤销假条旧原因不继承，主动非空原因仍可保存
    seg = c.post("/api/leaves", json={
        "child_id": 2, "start": d(25), "end": d(25), "scope": "full",
        "leave_type": "sick", "reason": "OLD-REVOKED", "receiver": "Tester",
    }).json()
    assert c.post(f"/api/leaves/{seg['id']}/correct", json={"action": "revoke", "reason": "撤销"}).status_code == 200
    assert c.post("/api/attendance/exception", json={
        "child_id": 2, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "",
    }).status_code == 200
    r2 = next(r for r in _sick_rows(c, 2) if r["date"] == d(25))
    assert "OLD-REVOKED" not in r2["reason"]
    assert c.post("/api/attendance/exception", json={
        "child_id": 2, "date": d(25), "scope": "full", "leave_type": "sick", "reason": "K02-补填",
    }).status_code == 200
    assert next(r for r in _sick_rows(c, 2) if r["date"] == d(25))["reason"] == "K02-补填"
