"""第二轮修复回归：考勤重复提交、重叠假段、更正入口、考勤确认、离园历史。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _active_segments(client, month=MONTH):
    return [l for l in client.get(f"/api/leaves?month={month}").json()["rows"] if l["active"]]


def _counts(client, day=DAY):
    return client.get(f"/api/attendance/day?date={day}").json()["counts"]


def _stat(client, url):
    return client.get(f"{url}?month={MONTH}").json()


def test_same_half_resubmit_is_idempotent(client):
    """同一时段相同内容再提交返回原结果，不升级为全天。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K02"], "date": DAY, "scope": "pm",
        "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 200
    assert r.json()["segment_code"] == "LS-0004"

    segs = [s for s in _active_segments(client) if s["child_code"] == "K02"]
    assert len(segs) == 1
    assert segs[0]["code"] == "LS-0004"
    assert segs[0]["scope"] == "pm"
    counts = _counts(client)
    assert (counts["full_present"], counts["partial"], counts["full_absent"], counts["pending"]) == (2, 1, 1, 0)

    assert _stat(client, "/api/reports/07")["total_count"] == 16
    assert _stat(client, "/api/reports/08")["total_cents"] == 16000
    assert len(_stat(client, "/api/reports/10")["notes"]) == 5
    # 不新增退费流水
    refunds = _stat(client, "/api/refunds")
    assert not [a for a in refunds["adjustments"] if a["child_code"] == "K02"]


def test_complementary_half_not_auto_upgraded(client):
    """同一天另一半天不得自动拼成全天，需教师核实整日事实。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K02"], "date": DAY, "scope": "am",
        "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 400
    assert "全天" in r.json()["detail"] or "核实" in r.json()["detail"]
    segs = [s for s in _active_segments(client) if s["child_code"] == "K02"]
    assert [s["code"] for s in segs] == ["LS-0004"]
    row = next(x for x in client.get(f"/api/attendance/day?date={DAY}").json()["rows"]
               if x["child_code"] == "K02")
    assert row["am"] == "present"

    # 教师核实整日事实后显式登记全天 → 允许，半天并入
    r = client.post("/api/leaves", json={
        "child_id": ch["K02"], "start": DAY, "end": DAY,
        "scope": "full", "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 200
    segs = [s for s in _active_segments(client) if s["child_code"] == "K02"]
    assert len(segs) == 1
    assert segs[0]["scope"] == "full"
    row = next(x for x in client.get(f"/api/attendance/day?date={DAY}").json()["rows"]
               if x["child_code"] == "K02")
    assert (row["am"], row["pm"]) == ("sick", "sick")


def test_overlapping_leave_rejected_with_dates(client):
    """异类重叠假段先阻止写入并提示具体日期，07/08/10 保持不变。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": "2026-09-23", "end": "2026-09-24",
        "scope": "full", "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "2026-09-23" in detail and "2026-09-24" in detail
    assert "LS-0003" in detail

    k04 = [s for s in _active_segments(client) if s["child_code"] == "K04"]
    assert [s["code"] for s in k04] == ["LS-0003"]
    assert _stat(client, "/api/reports/07")["total_count"] == 16
    assert _stat(client, "/api/reports/08")["total_cents"] == 16000
    assert len(_stat(client, "/api/reports/10")["notes"]) == 5


def test_same_scope_different_type_rejected(client):
    """同一天相同时段改假别必须走更正入口。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K02"], "date": DAY, "scope": "pm",
        "leave_type": "personal", "reason": "家中有事", "receiver": "林老师",
    })
    assert r.status_code == 400
    assert "更正" in r.json()["detail"]
    assert [s["code"] for s in _active_segments(client) if s["child_code"] == "K02"] == ["LS-0004"]


def test_extend_audit_records_before_after(client):
    """丁续假可查到结束日从 9/24 变成 9/25；重复续假不新增版本与流水。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    r = client.post("/api/demo/extend-ding")
    assert r.status_code == 200

    audit = client.get(f"/api/attendance/audit?month={MONTH}").json()["rows"]
    leave_logs = [a for a in audit if a["entity"] == "leave" and a["entity_id"] == "LS-0003"]
    assert leave_logs, "续假审计必须可查询"
    log = leave_logs[0]
    assert '"2026-09-24"' in log["before"]
    assert '"2026-09-25"' in log["after"]

    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0003")
    assert seg["content_version"] == 2
    adj_before = len(_stat(client, "/api/refunds")["adjustments"])

    # 重复提交相同结束日：不产生新版本和新流水
    r2 = client.post("/api/demo/extend-ding")
    assert r2.status_code == 200
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0003")
    assert seg["content_version"] == 2
    assert len(_stat(client, "/api/refunds")["adjustments"]) == adj_before


def test_correction_change_type(client):
    """更正入口支持改假别：考勤同步、版本递增、病缺待办撤下、审计留痕。"""
    client.post("/api/demo/reset")
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "家长说明实际为家中有事",
    })
    assert r.status_code == 200
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0005")
    assert seg["leave_type"] == "personal"
    assert seg["content_version"] == 2
    row = next(x for x in client.get(f"/api/attendance/day?date={DAY}").json()["rows"]
               if x["child_code"] == "K03")
    assert (row["am"], row["pm"]) == ("personal", "personal")
    # 病缺待办撤下（丙），乙仍在
    data = client.get(f"/api/sickness?month={MONTH}").json()
    assert data["stats"]["pending_contact_count"] == 1
    assert all(c["child_code"] != "K03" for c in data["stats"]["pending_contact_children"])
    # 审计：改假别保留前后值与原因
    audit = client.get(f"/api/attendance/audit?month={MONTH}").json()["rows"]
    corr = [a for a in audit if a["entity"] == "leave" and "改假别" in a["action"]
            and a["entity_id"] == "LS-0005"]
    assert corr and "sick" in corr[0]["before"] and "personal" in corr[0]["after"]

    # 重复提交相同假别：幂等，不产生新版本
    r2 = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "重复提交",
    })
    assert r2.status_code == 200
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0005")
    assert seg["content_version"] == 2


def test_correction_early_return(client):
    """提前返园：段重建、考勤恢复、07/08 相应减少。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "early_return", "date": "2026-09-21", "reason": "提前返园，21 日已到园",
    })
    assert r.status_code == 200
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0003")
    assert seg["end_date"] == "2026-09-18"
    for d in ("2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24"):
        row = next(x for x in client.get(f"/api/attendance/day?date={d}").json()["rows"]
                   if x["child_code"] == "K04")
        assert (row["am"], row["pm"]) == ("present", "present"), d
    # LS-0003 9/7-18 → 可计退 9 天；07 = 1 + 2 + 9 = 12，08 = 120 元
    assert _stat(client, "/api/reports/07")["total_count"] == 12
    assert _stat(client, "/api/reports/08")["total_cents"] == 12000
    audit = client.get(f"/api/attendance/audit?month={MONTH}").json()["rows"]
    corr = [a for a in audit if a["entity"] == "leave" and "提前返园" in a["action"]
            and a["entity_id"] == "LS-0003"]
    assert corr and '"2026-09-24"' in corr[0]["before"] and '"2026-09-18"' in corr[0]["after"]


def test_correction_revoke(client):
    """撤销假段：恢复出勤、保留记录可回看、金额回退。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    seg = next(s for s in _active_segments(client) if s["code"] == "LS-0002")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "误登记，实际未请假",
    })
    assert r.status_code == 200
    rows = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    ls2 = next(s for s in rows if s["code"] == "LS-0002")
    assert ls2["active"] is False
    for d in ("2026-09-10", "2026-09-11", "2026-09-14"):
        row = next(x for x in client.get(f"/api/attendance/day?date={d}").json()["rows"]
                   if x["child_code"] == "K03")
        assert (row["am"], row["pm"]) == ("present", "present"), d
    assert _stat(client, "/api/reports/07")["total_count"] == 14
    assert _stat(client, "/api/reports/08")["total_cents"] == 14000


def test_zero_remaining_still_confirmable(client):
    """余下 0 人也可确认今日考勤；休园日不可确认。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    for code in ("K01", "K04"):
        client.post("/api/attendance/exception", json={
            "child_id": ch[code], "date": DAY, "scope": "am",
            "leave_type": "personal", "reason": "家中有事", "receiver": "林老师",
        })
    ov = client.get("/api/overview").json()
    assert ov["attendance"]["pending"] == 0
    assert ov["confirm_rest_available"] is True
    r = client.post("/api/attendance/confirm", json={"date": DAY})
    assert r.status_code == 200
    assert r.json()["already_confirmed"] is False
    counts = _counts(client)
    assert counts["pending"] == 0
    assert counts["partial"] == 3
    # 已确认当天重试不重复写入
    r2 = client.post("/api/attendance/confirm", json={"date": DAY})
    assert r2.json()["already_confirmed"] is True
    assert _counts(client) == counts
    # 休园日不可确认
    r3 = client.post("/api/attendance/confirm", json={"date": "2026-09-26"})
    assert r3.status_code == 400


def test_left_child_history_no_500(client):
    """丙改为离园后：历史表、退费与续假都不 500，且保留历史记录。"""
    client.post("/api/demo/reset")
    ch = {c["code"]: c for c in client.get("/api/children").json()["rows"]}
    bing = ch["K03"]
    r = client.put(f"/api/children/{bing['id']}", json={
        "code": "K03", "name": "幼儿丙", "gender": "男", "status": "left",
    })
    assert r.status_code == 200
    for url in ("/api/refunds", "/api/reports/06", "/api/reports/07",
                "/api/reports/08", "/api/reports/09", "/api/reports/10"):
        assert client.get(f"{url}?month={MONTH}").status_code == 200, url
    assert client.get("/api/overview").status_code == 200
    # 9 月历史保留：伙食费仍含丙的假段（160 元）
    refunds = client.get(f"/api/refunds?month={MONTH}").json()
    assert refunds["meal"]["total_cents"] == 16000
    meal_children = {row["child_code"] for row in refunds["meal"]["rows"]}
    assert "K03" in meal_children
    # 07 仍包含丙的历史假段
    stat = client.get(f"/api/reports/07?month={MONTH}").json()
    assert {row["child_code"] for row in stat["rows"]} == {"K03", "K04"}
    # 丁续假不 500
    r = client.post("/api/demo/extend-ding")
    assert r.status_code == 200, r.text
    assert client.get("/api/refunds?month=2026-10").status_code == 200
    # 续假后丁的伙食费 160 → 170，丙的历史记录不受影响
    refunds = client.get(f"/api/refunds?month={MONTH}").json()
    assert refunds["meal"]["total_cents"] == 17000
    assert "K03" in {row["child_code"] for row in refunds["meal"]["rows"]}


def test_new_child_not_retroactive(client):
    """新增幼儿不追溯为已确认日的全勤，按入园日期参与应到。"""
    client.post("/api/demo/reset")
    r = client.post("/api/children", json={
        "code": "K05", "name": "幼儿戊", "gender": "女", "enroll_date": "2026-09-25",
    })
    assert r.status_code == 200
    day = client.get("/api/attendance/day?date=2026-09-24").json()
    assert day["counts"]["expected"] == 4
    assert all(row["child_code"] != "K05" for row in day["rows"])
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    assert day["counts"]["expected"] == 5
    row05 = next(row for row in day["rows"] if row["child_code"] == "K05")
    assert row05["category"] == "pending"
    # 确认当日：戊按出勤处理
    client.post("/api/attendance/confirm", json={"date": DAY})
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    row05 = next(row for row in day["rows"] if row["child_code"] == "K05")
    assert row05["am"] == "present" and row05["pm"] == "present"


def test_future_plan_not_counted_early(client):
    """未来请假只预填：不提前点名、统计病缺。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "预约检查", "receiver": "林老师",
    })
    assert r.status_code == 200
    day = client.get("/api/attendance/day?date=2026-10-09").json()
    row01 = next(row for row in day["rows"] if row["child_code"] == "K01")
    assert row01["category"] == "pending"  # 不提前记为全天缺
    assert row01["am"] is None
    data = client.get("/api/sickness?month=2026-10").json()
    assert data["stats"]["children"] == 0  # 不提前生成病缺待办
    # 该日确认考勤后按计划同步缺勤
    client.post("/api/attendance/confirm", json={"date": "2026-10-09"})
    day = client.get("/api/attendance/day?date=2026-10-09").json()
    row01 = next(row for row in day["rows"] if row["child_code"] == "K01")
    assert (row01["am"], row01["pm"]) == ("sick", "sick")
    data = client.get("/api/sickness?month=2026-10").json()
    assert data["stats"]["children"] == 1
