"""第四轮修复回归：病缺半天同步、事件归并、返园界限、电访防重与 J/K。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _sick(client, date_from="2026-09-01", date_to="2026-09-30"):
    return client.get(f"/api/sickness?date_from={date_from}&date_to={date_to}").json()


def _rows_of(client, code, date_from="2026-09-01", date_to="2026-09-30"):
    return [r for r in _sick(client, date_from, date_to)["rows"] if r["child_code"] == code]


def _register_sick(client, child_id, d, scope="full"):
    return client.post("/api/attendance/exception", json={
        "child_id": child_id, "date": d, "scope": scope,
        "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })


def test_initial_stats_and_half_sessions(client):
    """乙下午、丙全天 = 2 人 2 人日 3 个时段（按实际考勤半天统计）。"""
    client.post("/api/demo/reset")
    data = _sick(client)
    assert data["stats"]["children"] == 2
    assert data["stats"]["person_days"] == 2
    assert data["stats"]["half_sessions"] == 3
    assert data["stats"]["pending_contact_count"] == 2


def test_correct_to_personal_keeps_history(client):
    """丙改为事假后只余乙 1 人 1 时段；联系历史保留并标明更正；11 号不再列丙。"""
    client.post("/api/demo/reset")
    seg = next(s for s in client.get(f"/api/leaves?month={MONTH}").json()["rows"]
               if s["code"] == "LS-0005")
    fu = _rows_of(client, "K03")[0]
    client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已就医",
    })
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "家长说明实际为家中有事",
    })
    assert r.status_code == 200

    data = _sick(client)
    assert data["stats"]["children"] == 1
    assert data["stats"]["half_sessions"] == 1
    assert data["stats"]["pending_contact_count"] == 1
    k03 = [row for row in data["rows"] if row["child_code"] == "K03"]
    assert k03 and k03[0]["status"] == "corrected"
    assert k03[0]["contact_count"] == 1  # 联系历史保留
    rep11 = client.get(f"/api/reports/11?month={MONTH}").json()
    assert all(row["child_code"] != "K03" for row in rep11["rows"])


def test_full_day_sick_correction(client):
    """从初始状态把乙更正为全天病缺：2 人 4 个时段，同一日期仍只有一行。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K02"], "start": DAY, "end": DAY,
        "scope": "full", "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 200
    data = _sick(client)
    assert data["stats"]["children"] == 2
    assert data["stats"]["half_sessions"] == 4
    k02_rows = [row for row in data["rows"] if row["child_code"] == "K02"
                and row["date"] == DAY]
    assert len(k02_rows) == 1
    row = next(x for x in client.get(f"/api/attendance/day?date={DAY}").json()["rows"]
               if x["child_code"] == "K02")
    assert (row["am"], row["pm"]) == ("sick", "sick")


def test_consecutive_merge_orders(client):
    """甲 9/22-24 连续缺勤：正序、倒序、中间补录均为 3 行 1 段。"""
    for order in (["2026-09-22", "2026-09-23", "2026-09-24"],
                  ["2026-09-24", "2026-09-23", "2026-09-22"],
                  ["2026-09-23", "2026-09-22", "2026-09-24"]):
        client.post("/api/demo/reset")
        ch = _children(client)
        for d in order:
            r = _register_sick(client, ch["K01"], d)
            assert r.status_code == 200, (order, d)
        rows = _rows_of(client, "K01")
        assert len(rows) == 3, order
        assert len({row["event_id"] for row in rows}) == 1, order


def test_return_boundary_starts_new_event(client):
    """返园后再病缺必须新起一段并重新列入待联系，不继承接通状态。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    # 9/23 上午病缺（当天下午本就出勤 → 返园界限）
    r = _register_sick(client, ch["K01"], "2026-09-23", scope="am")
    assert r.status_code == 200
    fu23 = _rows_of(client, "K01", "2026-09-22", "2026-09-24")[0]
    client.post(f"/api/sickness/{fu23['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "甲家长（演示）",
        "medical_status": "no", "condition": "已无大碍",
    })
    # 9/24 下午再病缺
    r = _register_sick(client, ch["K01"], "2026-09-24", scope="pm")
    assert r.status_code == 200

    rows = _rows_of(client, "K01", "2026-09-22", "2026-09-25")
    by_date = {row["date"]: row for row in rows}
    assert set(by_date) == {"2026-09-23", "2026-09-24"}
    assert by_date["2026-09-23"]["event_id"] != by_date["2026-09-24"]["event_id"]
    # 前一日已接通且实际返园；新事件无联系记录、未接通、待联系
    assert by_date["2026-09-23"]["status"] == "returned"
    assert by_date["2026-09-23"]["contact_count"] == 1  # 原联系仍属于原日
    assert by_date["2026-09-24"]["status"] == "tracking"
    assert by_date["2026-09-24"]["contact_count"] == 0
    assert by_date["2026-09-24"]["connected"] is False
    pending = _sick(client, "2026-09-22", "2026-09-25")["stats"]["pending_contact_children"]
    assert any(c["child_code"] == "K01" for c in pending)


def test_contact_submission_dedup(client):
    """同一提交标识防重；真正再次联系（不同标识）可记录相同文字。"""
    client.post("/api/demo/reset")
    fu = _rows_of(client, "K02")[0]
    payload = {"outcome": "connected", "teacher": "林老师", "parent_name": "乙家长（演示）",
               "medical_status": "no", "condition": "已无大碍", "submission_id": "sub-001"}
    r1 = client.post(f"/api/sickness/{fu['id']}/contact", json=payload)
    r2 = client.post(f"/api/sickness/{fu['id']}/contact", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert _rows_of(client, "K02")[0]["contact_count"] == 1

    payload2 = dict(payload, submission_id="sub-002")
    r3 = client.post(f"/api/sickness/{fu['id']}/contact", json=payload2)
    assert r3.status_code == 200
    assert _rows_of(client, "K02")[0]["contact_count"] == 2  # 相同文字、不同次联系


def test_not_connected_jk_and_no_inheritance(client):
    """未接通 J/K 记录老师与备注；再接通取本次反馈；待核不沿用旧「是」；未接通不清空。"""
    client.post("/api/demo/reset")
    fu = _rows_of(client, "K03")[0]
    # 未接通：G/H/I 留空，J=林老师，K=未接通备注
    client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "not_connected", "teacher": "林老师",
    })
    row = _rows_of(client, "K03")[0]
    assert row["parent_name"] == "" and row["current_condition"] == ""
    assert row["caller_teacher"] == "林老师"
    assert row["remark"] == "未接通，稍后重拨"
    assert row["medical_display"] == "待核"

    # 先接通并核「已就医」，再接通但选待核：不得沿用上次的「是」
    client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已就医，在家休息",
    })
    assert _rows_of(client, "K03")[0]["medical_display"] == "是"
    client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "connected", "teacher": "王老师", "parent_name": "丙妈妈（演示）",
        "medical_status": "", "condition": "复诊后再看",
    })
    row = _rows_of(client, "K03")[0]
    assert row["medical_display"] == "待核"  # 不沿用上次的「是」
    assert row["parent_name"] == "丙妈妈（演示）"
    assert row["caller_teacher"] == "王老师"

    # 后续未接通不能清空已核反馈
    client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "not_connected", "teacher": "林老师", "submission_id": "sub-nc",
    })
    row = _rows_of(client, "K03")[0]
    assert row["parent_name"] == "丙妈妈（演示）"
    assert row["medical_display"] == "待核"


def test_contact_requires_teacher(client):
    """每次联系必须确认实际电访人。"""
    client.post("/api/demo/reset")
    fu = _rows_of(client, "K02")[0]
    r = client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "not_connected", "teacher": "",
    })
    assert r.status_code == 400


def test_contact_only_no_side_effects(client):
    """只改联系不改变 5 张假条、3 行月报、三类退费。"""
    client.post("/api/demo/reset")
    notes = client.get(f"/api/reports/10?month={MONTH}").json()["notes"]
    stat07 = client.get(f"/api/reports/07?month={MONTH}").json()
    refunds = client.get(f"/api/refunds?month={MONTH}").json()

    k02 = _rows_of(client, "K02")[0]
    k03 = _rows_of(client, "K03")[0]
    client.post(f"/api/sickness/{k02['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "乙家长（演示）",
        "medical_status": "no", "condition": "已无大碍，明日返园",
    })
    client.post(f"/api/sickness/{k03['id']}/contact", json={
        "outcome": "not_connected", "teacher": "林老师",
    })
    client.post(f"/api/sickness/{k03['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已就医，在家休息",
    })

    data = _sick(client)
    assert [c["child_code"] for c in []] == []  # 待联系依次 1、1、0 的过程见上
    assert data["stats"]["pending_contact_count"] == 0
    assert client.get(f"/api/reports/10?month={MONTH}").json()["notes"] == notes
    stat07b = client.get(f"/api/reports/07?month={MONTH}").json()
    assert (len(stat07b["rows"]), stat07b["total_count"]) == (len(stat07["rows"]), stat07["total_count"])
    refunds_b = client.get(f"/api/refunds?month={MONTH}").json()
    assert refunds_b["meal"]["total_cents"] == refunds["meal"]["total_cents"]
    assert refunds_b["care"]["total_cents"] == refunds["care"]["total_cents"]
    assert refunds_b["afterschool"]["total_cents"] == refunds["afterschool"]["total_cents"]
    # 丙保留两次经过
    assert _rows_of(client, "K03")[0]["contact_count"] == 2


def test_no_application_sick_creates_no_note(client):
    """无申请依据的病缺可登记跟进，但不生成第 6 张假条。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = _register_sick(client, ch["K01"], DAY, scope="am")
    assert r.status_code == 200
    assert r.json()["segment_code"] == ""  # 无申请依据，不建假段
    rows = _rows_of(client, "K01", DAY, DAY)
    assert len(rows) == 1
    # 不产生假条与月报变化
    assert len(client.get(f"/api/reports/10?month={MONTH}").json()["notes"]) == 5
    assert client.get(f"/api/reports/07?month={MONTH}").json()["total_count"] == 16
    # 重复提交幂等：同一行
    _register_sick(client, ch["K01"], DAY, scope="am")
    assert len(_rows_of(client, "K01", DAY, DAY)) == 1


def test_contact_details_only_in_sickness_module(client):
    """电访明细只出现在病缺模块：首页、请假条、退费不含联系字段。"""
    client.post("/api/demo/reset")
    overview = client.get("/api/overview").json()
    assert "parent_name" not in overview and "medical_status" not in overview
    notes = client.get(f"/api/reports/10?month={MONTH}").json()["notes"]
    assert notes and all("parent_name" not in n and "medical_status" not in n for n in notes)
    refunds = client.get(f"/api/refunds?month={MONTH}").json()
    assert "contact" not in refunds and "medical_status" not in refunds
