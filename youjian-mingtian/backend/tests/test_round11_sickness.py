"""第十一轮回归：R11-09 已更正病缺禁止新增电访、重开当前有效来源、不引用已撤销假条。"""
from __future__ import annotations

MONTH_Q = "month=2026-09"
DAY = "2026-09-25"


def _confirm(client):
    assert client.post("/api/attendance/confirm", json={"date": DAY}).status_code == 200


def _change_type(client, kind: str):
    r = client.post("/api/leaves/5/correct", json={
        "action": "change_type", "leave_type": kind, "reason": "第十一轮测试更正",
    })
    assert r.status_code == 200, r.text


def _k03_sick_row(client) -> dict:
    rows = client.get(f"/api/sickness?{MONTH_Q}").json()["rows"]
    return next(x for x in rows if x["child_code"] == "K03" and x["date"] == DAY)


def _contact(client, fu_id: int, outcome: str = "connected", cond: str = "OLDERR", sub: str = "r11-sub"):
    return client.post(f"/api/sickness/{fu_id}/contact", json={
        "outcome": outcome, "teacher": "测试老师", "parent_name": "测试家长" if outcome == "connected" else "",
        "condition": cond if outcome == "connected" else "", "submission_id": sub,
    })


def test_r11_09_corrected_row_rejects_new_contacts_and_reopen_has_no_stale_feedback(fresh_client):
    client = fresh_client
    _confirm(client)
    _change_type(client, "personal")
    row = _k03_sick_row(client)
    assert row["status"] == "corrected"
    fu_id = row["id"]
    before_hist = client.get(f"/api/sickness/{fu_id}/contacts").json()["rows"]
    before_count = row["contact_count"]

    r_conn = _contact(client, fu_id, "connected", "OLDERR", "r11-conn")
    r_not = _contact(client, fu_id, "not_connected", "", "r11-not")
    assert 400 <= r_conn.status_code < 500, (r_conn.status_code, r_conn.text)
    assert 400 <= r_not.status_code < 500, (r_not.status_code, r_not.text)
    after_hist = client.get(f"/api/sickness/{fu_id}/contacts").json()["rows"]
    assert after_hist == before_hist, "已更正期间不得新增 ContactLog，既有历史也不得删除"

    _change_type(client, "sick")
    row2 = _k03_sick_row(client)
    assert row2["status"] == "tracking"
    r11 = client.get(f"/api/reports/11?{MONTH_Q}").json()
    k03_11 = [x for x in r11["rows"] if x["child_code"] == "K03" and x["date"] == DAY]
    assert len(k03_11) == 1
    assert "OLDERR" not in (k03_11[0]["current_condition"] or "")
    assert "OLDERR" not in (k03_11[0]["remark"] or "")
    assert k03_11[0]["contact_count"] == before_count
    assert r11["stats"]["pending_contact_count"] == 2, "K02 与 K03 均未接通，待联系应为 2"
    sick_stats = client.get(f"/api/sickness?{MONTH_Q}").json()["stats"]
    assert sick_stats["pending_contact_count"] == 2


def test_r11_09_normal_pre_correction_contact_history_preserved(fresh_client):
    client = fresh_client
    _confirm(client)
    fu_id = _k03_sick_row(client)["id"]
    ok = _contact(client, fu_id, "connected", "正常历史反馈", "r11-normal-before")
    assert ok.status_code == 200, ok.text
    hist_before = client.get(f"/api/sickness/{fu_id}/contacts").json()["rows"]
    _change_type(client, "personal")
    # 已更正状态下即使 submission_id 与旧记录不同也拒绝；历史仍可查
    assert _contact(client, fu_id, "connected", "ILLEGAL_AFTER", "r11-after").status_code >= 400
    assert client.get(f"/api/sickness/{fu_id}/contacts").json()["rows"] == hist_before


def test_r11_09_revoke_then_no_application_reregister_uses_current_source_not_revoked_note(fresh_client):
    client = fresh_client
    _confirm(client)
    assert client.post("/api/leaves/5/correct", json={"action": "revoke", "reason": "撤销测试"}).status_code == 200
    r = client.post("/api/attendance/exception", json={
        "child_id": 3, "date": DAY, "scope": "full", "leave_type": "sick", "reason": "NEWWITHOUT",
    })
    assert r.status_code == 200, r.text
    assert r.json()["segment_code"] == ""

    row = _k03_sick_row(client)
    assert row["segment_code"] == "", row
    r11 = client.get(f"/api/reports/11?{MONTH_Q}").json()
    row11 = next(x for x in r11["rows"] if x["child_code"] == "K03" and x["date"] == DAY)
    assert row11["segment_code"] == "", row11
    assert "NEWWITHOUT" in row11["reason"] and "身体不适" not in row11["reason"], row11
    # 无申请病缺不补造假条：9/25 对 K03 无新的有效假条
    active_cover = [s for s in client.get(f"/api/leaves?{MONTH_Q}").json()["rows"]
                    if s["child_code"] == "K03" and s["active"] and s["start_date"] <= DAY <= s["end_date"]]
    assert active_cover == []


def test_r11_09_revoke_then_new_application_links_current_new_segment(fresh_client):
    client = fresh_client
    _confirm(client)
    assert client.post("/api/leaves/5/correct", json={"action": "revoke", "reason": "撤销测试"}).status_code == 200
    r = client.post("/api/leaves", json={
        "child_id": 3, "start": DAY, "end": DAY, "scope": "full",
        "leave_type": "sick", "reason": "重新登记病因", "receiver": "林老师",
    })
    assert r.status_code == 200, r.text
    new_code = r.json()["code"]
    row = _k03_sick_row(client)
    assert row["segment_code"] == new_code
    r11 = next(x for x in client.get(f"/api/reports/11?{MONTH_Q}").json()["rows"]
               if x["child_code"] == "K03" and x["date"] == DAY)
    assert r11["segment_code"] == new_code and "重新登记病因" in r11["reason"]
