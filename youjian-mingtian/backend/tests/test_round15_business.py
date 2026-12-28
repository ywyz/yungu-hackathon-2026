"""第十五轮限定业务逻辑修复回归测试（仅两组问题）。

全部使用 conftest 临时库与虚构数据；核对真实考勤、有效假段、07/08/10、
流水净额与幂等版本，以及病缺事件归属、联系历史、11 号表和首页待办。
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.classroom.db import SessionLocal
from app.classroom.models import AuditLog, ContactLog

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


def _begin(c) -> None:
    c.post("/api/demo/reset")
    _confirm(c, 25)


def _leave(c, a: int, b: int, kind: str = "personal") -> dict:
    r = c.post("/api/leaves", json={
        "child_id": 1, "start": d(a), "end": d(b), "scope": "full",
        "leave_type": kind, "reason": "Test", "receiver": "Demo",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _meal_state(c) -> dict:
    rf = c.get(f"/api/refunds?month={M}").json()
    r07 = [r for r in c.get(f"/api/reports/07?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r08 = [r for r in c.get(f"/api/reports/08?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r10 = [n for n in c.get(f"/api/reports/10?month={M}").json()["notes"] if n["child_code"] == "K01"]
    segs = sorted(
        [s for s in c.get(f"/api/leaves?month={M}").json()["rows"]
         if s["child_code"] == "K01" and s["active"]],
        key=lambda s: s["start_date"],
    )
    net = sum(a["diff_cents"] for a in rf["adjustments"]
              if a["child_code"] == "K01" and a["category"] == "meal")
    day4 = c.get(f"/api/attendance/day?date={d(4)}").json()
    k4 = next(x for x in day4["rows"] if x["child_id"] == 1)
    return {
        "rf": rf, "07": r07, "08": r08, "10": r10, "segs": segs, "net": net,
        "day4_confirmed": day4["confirmed"], "day4_k": k4,
    }


def _assert_meal_common(c, st: dict, expected_dates: list[str], expected_cents: int) -> None:
    assert st["day4_confirmed"] is True
    assert (st["day4_k"]["am"], st["day4_k"]["pm"], st["day4_k"]["category"]) == (
        "present", "present", "full_present")
    assert st["rf"]["hold"] is False and st["rf"]["pending_dates"] == []
    assert len(st["08"]) == 1, st["08"]
    assert st["08"][0]["dates"] == expected_dates and st["08"][0]["amount_cents"] == expected_cents, st["08"]
    assert st["net"] == expected_cents, f"流水净额应 {expected_cents}，实际 {st['net']}"
    all07 = [dt for r in st["07"] for dt in r["dates"]]
    assert sorted(all07) == expected_dates and len(all07) == len(set(all07)), st["07"]


def _assert_idempotent_restore(c) -> None:
    st1 = _meal_state(c)
    n_adj = len(st1["rf"]["adjustments"])
    vers = sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in st1["segs"])
    _day(c, 4, True)
    _confirm(c, 4)
    st2 = _meal_state(c)
    n_adj2 = len(st2["rf"]["adjustments"])
    vers2 = sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in st2["segs"])
    assert n_adj2 == n_adj and vers2 == vers and st2["net"] == st1["net"]


def test_r15_1_scenario1_original_control_20yuan(fresh_client):
    c = fresh_client
    _begin(c)
    _leave(c, 2, 3)
    _leave(c, 7, 8)
    _day(c, 4, False)
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_meal_common(c, st, [d(3), d(8)], 2000)
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [(d(2), d(3)), (d(7), d(8))]
    assert len(st["10"]) == 2 and [n["days_text"] for n in st["10"]] == ["2", "2"]
    _assert_idempotent_restore(c)


def test_r15_1_scenario2_calendar_first_20yuan_two_notes(fresh_client):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    _leave(c, 2, 3)
    _leave(c, 7, 8)
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_meal_common(c, st, [d(3), d(8)], 2000)
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [(d(2), d(3)), (d(7), d(8))]
    assert len(st["10"]) == 2 and [n["days_text"] for n in st["10"]] == ["2", "2"]
    assert [n["range_text"] for n in st["10"]] == ["9月2日至9月3日", "9月7日至9月8日"]
    _assert_idempotent_restore(c)


def test_r15_1_scenario3_extend_merged_to_9th_30yuan(fresh_client):
    c = fresh_client
    _begin(c)
    first = _leave(c, 2, 3)
    _leave(c, 7, 8)
    _day(c, 4, False)
    ext = c.post(f"/api/leaves/{first['id']}/extend", json={"end_date": d(9)})
    assert ext.status_code == 200, ext.text
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_meal_common(c, st, [d(3), d(8), d(9)], 3000)
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [(d(2), d(3)), (d(7), d(9))]
    assert [(s["start_date"], s["end_date"]) for s in st["segs"] if s["end_date"] == d(9)]
    assert [n["range_text"] for n in st["10"]] == ["9月2日至9月3日", "9月7日至9月9日"]
    assert [n["days_text"] for n in st["10"]] == ["2", "3"]
    day9 = c.get(f"/api/attendance/day?date={d(9)}").json()
    k9 = next(x for x in day9["rows"] if x["child_id"] == 1)
    assert (k9["am"], k9["pm"]) == ("personal", "personal")
    _assert_idempotent_restore(c)


def test_r15_1_scenario4_restore_day_8_correction_kept_10yuan(fresh_client):
    c = fresh_client
    _begin(c)
    first = _leave(c, 2, 3)
    _leave(c, 7, 8)
    _day(c, 4, False)
    rc = c.post(f"/api/leaves/{first['id']}/correct", json={
        "action": "restore_days", "dates": [d(8)], "reason": "early",
    })
    assert rc.status_code == 200, rc.text
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_meal_common(c, st, [d(3)], 1000)
    day8 = c.get(f"/api/attendance/day?date={d(8)}").json()
    k8 = next(x for x in day8["rows"] if x["child_id"] == 1)
    assert (k8["am"], k8["pm"], k8["category"]) == ("present", "present", "full_present")
    ranges = [(s["start_date"], s["end_date"]) for s in st["segs"]]
    assert ranges == [(d(2), d(3)), (d(7), d(7))], ranges
    assert [r["dates"] for r in st["07"]] == [[d(3)]]
    _assert_idempotent_restore(c)


def test_r15_1_scenario5_change_type_to_sick_preserved_20yuan(fresh_client):
    c = fresh_client
    _begin(c)
    first = _leave(c, 2, 3)
    _leave(c, 7, 8)
    _day(c, 4, False)
    rc = c.post(f"/api/leaves/{first['id']}/correct", json={
        "action": "change_type", "leave_type": "sick", "reason": "correction",
    })
    assert rc.status_code == 200, rc.text
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_meal_common(c, st, [d(3), d(8)], 2000)
    assert [(s["start_date"], s["end_date"], s["leave_type"]) for s in st["segs"]] == [
        (d(2), d(3), "sick"), (d(7), d(8), "sick"),
    ]
    assert len(st["10"]) == 2 and all(n["days_text"] == "2" for n in st["10"])
    assert st["day4_k"]["am"] == "present" and st["day4_k"]["category"] == "full_present"
    _assert_idempotent_restore(c)


# ── 二、已返园后恢复中间工作日不得重开待办 ──


def _sick_view(c) -> dict:
    rep = c.get(f"/api/reports/11?month={M}").json()
    ov = c.get(f"/api/overview?date={d(25)}").json()
    rows = sorted(
        [[r[k] for k in ("date", "event_id", "status", "connected")] for r in rep["rows"] if r["child_id"] == 1],
        key=lambda x: x[0],
    )
    return {
        "rows": rows,
        "home_pending": [x["child_code"] for x in ov["todos"]["pending_contact_children"]],
        "home_count": ov["todos"]["pending_contact_count"],
        "report_pending": [x["child_code"] for x in rep["stats"]["pending_contact_children"]],
        "report_count": rep["stats"]["pending_contact_count"],
    }


def _manual_return_audit_n() -> int:
    with SessionLocal() as s:
        return len(s.scalars(select(AuditLog).where(AuditLog.entity == "sickness_manual_return")).all())


@pytest.mark.parametrize("connected", [True, False])
def test_r15_2_returned_middle_workday_restore_keeps_single_returned_event(fresh_client, connected: bool):
    c = fresh_client
    _begin(c)
    _leave(c, 23, 25, "sick")
    r23 = next(r for r in c.get(f"/api/sickness?month={M}").json()["rows"]
               if r["child_id"] == 1 and r["date"] == d(23))
    orig_event_id = r23["event_id"]
    if connected:
        rc = c.post(f"/api/sickness/{r23['id']}/contact", json={
            "teacher": "Demo", "parent_name": "Demo", "outcome": "connected", "condition": "test",
            "submission_id": f"r15-{connected}", "child_id": 1, "date": d(23),
            "event_id": r23["event_id"], "demo_epoch": r23["demo_epoch"],
        })
        assert rc.status_code == 200, rc.text

    _day(c, 24, False)
    r25 = next(r for r in c.get(f"/api/sickness?month={M}").json()["rows"]
               if r["child_id"] == 1 and r["date"] == d(25))
    ret = c.post(f"/api/sickness/event/{r25['event_id']}/return", json={
        "child_id": 1, "demo_epoch": r25["demo_epoch"], "followup_id": r25["id"], "date": r25["date"],
    })
    assert ret.status_code == 200, ret.text
    before = _sick_view(c)
    assert len(before["rows"]) == 2 and all(x[2] == "returned" for x in before["rows"])
    n_manual_audits = _manual_return_audit_n()

    _day(c, 24, True)
    restored = _sick_view(c)
    _confirm(c, 24)
    again = _sick_view(c)
    _day(c, 24, True)
    _confirm(c, 24)
    repeat = _sick_view(c)

    for snap in (restored, again, repeat):
        assert len(snap["rows"]) == 3, snap
        assert [x[0] for x in snap["rows"]] == [d(23), d(24), d(25)]
        assert len({x[1] for x in snap["rows"]}) == 1, f"应同事件，实际 {snap}"
        assert snap["rows"][0][1] == orig_event_id
        assert all(x[2] == "returned" for x in snap["rows"]), snap
        assert snap["home_pending"] == ["K02", "K03"] and snap["report_pending"] == ["K02", "K03"], snap
        assert snap["home_count"] == snap["report_count"] == 2

    contacts = c.get(f"/api/sickness/{r23['id']}/contacts").json()["rows"]
    assert len(contacts) == (1 if connected else 0)
    with SessionLocal() as s:
        assert s.query(ContactLog).filter(ContactLog.followup_id == r23["id"]).count() == (1 if connected else 0)
    # 重复保存园历/确认考勤不新增人工返园审计记录
    assert _manual_return_audit_n() == n_manual_audits
    # 病缺追踪模块页面对 24 行也为 returned，且保持同一事件
    mod_rows = [x for x in c.get(f"/api/sickness?month={M}").json()["rows"]
                if x["child_id"] == 1 and x["date"] in (d(23), d(24), d(25))]
    assert all(x["status"] == "returned" for x in mod_rows)
    assert len({x["event_id"] for x in mod_rows}) == 1


def test_r15_2_new_sickness_after_manual_return_still_starts_new_event(fresh_client):
    c = fresh_client
    _begin(c)
    _leave(c, 23, 25, "sick")
    r25 = next(r for r in c.get(f"/api/sickness?month={M}").json()["rows"]
               if r["child_id"] == 1 and r["date"] == d(25))
    assert c.post(f"/api/sickness/event/{r25['event_id']}/return", json={
        "child_id": 1, "demo_epoch": r25["demo_epoch"], "followup_id": r25["id"], "date": r25["date"],
    }).status_code == 200

    # 人工返园界限之后发生的新病缺仍必须另起新跟进事件（不并入旧已返园事件）
    _day(c, 28, True)
    _confirm(c, 28)
    _leave(c, 28, 28, "sick")
    new_row = next(r for r in c.get(f"/api/sickness?month={M}").json()["rows"]
                   if r["child_id"] == 1 and r["date"] == d(28))
    old_rows = [r for r in c.get(f"/api/sickness?month={M}").json()["rows"]
                if r["child_id"] == 1 and r["date"] in (d(23), d(24), d(25))]
    assert new_row["status"] == "tracking"
    assert all(r["status"] == "returned" and r["event_id"] != new_row["event_id"] for r in old_rows)
