"""同日复发的独立验收，核对原始审计、退回旧弹窗和实际新联系。"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.classroom.db import SessionLocal
from app.classroom.models import AuditLog

DAY = "2026-09-25"


def return_history(fid):
    with SessionLocal() as db:
        return [(a.id, json.loads(a.after_json)["event_id"], a.after_json)
                for a in db.scalars(select(AuditLog).where(
                    AuditLog.entity == "sickness_manual_return",
                    AuditLog.entity_id == str(fid)).order_by(AuditLog.id))]


@pytest.mark.parametrize("prior", [True, False])
def test_same_row_new_illness(fresh_client, prior):
    c = fresh_client

    def api(path, method="GET", **payload):
        res = c.request(method, "/api/" + path, json=payload or None)
        assert res.status_code == 200, res.text
        return res.json()

    def row():
        rows = [x for x in api("sickness?month=2026-09")["rows"]
                if x["child_code"] == "K01" and x["date"] == DAY]
        assert len(rows) == 1
        return rows[0]

    def check_pending(codes):
        home = api("overview?date=" + DAY)["todos"]
        rep = api("reports/11?month=2026-09")["stats"]
        for obj in (home, rep):
            assert [x["child_code"] for x in obj["pending_contact_children"]] == codes
            assert obj["pending_contact_count"] == len(codes)

    api("attendance/confirm", "POST", date=DAY)
    seg = api("leaves", "POST", child_id=1, start="2026-09-23", end=DAY, scope="full",
              leave_type="sick", reason="Original", receiver="Demo")
    old = row()
    fid = old["id"]
    base = f"sickness/{fid}"
    identity = dict(date=DAY, child_id=1, demo_epoch=old["demo_epoch"])
    ret = dict(**identity, followup_id=fid)
    old_ret = f"sickness/event/{old['event_id']}/return"
    if prior:
        api(base + "/contact", "POST", **identity, event_id=old["event_id"], outcome="connected",
            teacher="Old", condition="OLD-FEEDBACK", parent_name="Old family", medical_status="yes",
            note="OLD-NOTE", submission_id="first")
    calls = api(base + "/contacts")["rows"]
    assert len(calls) == int(prior)
    api("settings/calendar-day", "PUT", date="2026-09-24", is_workday=False)
    api(old_ret, "POST", **ret)
    original = return_history(fid)
    assert [a[1] for a in original] == [old["event_id"]]
    api("settings/calendar-day", "PUT", date="2026-09-24", is_workday=True)
    api("attendance/confirm", "POST", date="2026-09-24")
    assert row()["status"] == "returned"
    api(f"leaves/{seg['id']}/correct", "POST", action="restore_days", dates=[DAY], reason="AM return")
    api("attendance/exception", "POST", date=DAY, child_id=1, scope="pm", leave_type="sick",
        reason="PM NEW", receiver="Demo")
    new = row()
    assert new["id"] == fid and new["event_id"] != old["event_id"]
    assert new["status"] == "tracking" and not new["connected"]
    assert not new["segment_code"] and new["reason"] == "PM NEW"
    assert not any(new[k] for k in ("last_outcome", "current_condition", "caller_teacher",
                                    "remark", "parent_name", "contact_count"))
    assert new["medical_status"] == "unknown"
    api("attendance/confirm", "POST", date=DAY)
    assert row() == new
    assert c.post("/api/" + old_ret, json=ret).status_code in (400, 409)
    stale = dict(**identity, event_id=old["event_id"], teacher="Old", outcome="connected",
                 submission_id="stale")
    assert c.post("/api/" + base + "/contact", json=stale).status_code in (400, 409)
    assert return_history(fid) == original and api(base + "/contacts")["rows"] == calls
    check_pending(["K01", "K02", "K03"])
    active = dict(**identity, event_id=new["event_id"], teacher="New")
    api(base + "/contact", "POST", **active, outcome="not_connected", note="Retry", submission_id="miss")
    missed = row()
    assert not missed["connected"] and missed["remark"] == "Retry"
    assert missed["contact_count"] == 1 and missed["caller_teacher"] == "New"
    check_pending(["K01", "K02", "K03"])
    for _ in range(2):
        api(base + "/contact", "POST", **active, outcome="connected", condition="New info",
            parent_name="Family", submission_id="new-call")
    history = api(base + "/contacts")["rows"]
    assert len(history) == len(calls) + 2 and history[:len(calls)] == calls
    assert row()["connected"] and row()["current_condition"] == "New info"
    check_pending(["K02", "K03"])
    new_ret = f"sickness/event/{new['event_id']}/return"
    assert api(new_ret, "POST", **ret)["rows"] == 1
    assert api(new_ret, "POST", **ret)["rows"] == 0
    api("attendance/confirm", "POST", date=DAY)
    assert row()["status"] == "returned"
    audit = return_history(fid)
    assert audit[:-1] == original and audit[-1][1] == new["event_id"]
