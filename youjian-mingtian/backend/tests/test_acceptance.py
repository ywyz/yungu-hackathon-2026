"""按需求第十三章验收标准逐步实测（通过 API，覆盖七步验收）。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _day_counts(client):
    r = client.get(f"/api/attendance/day?date={DAY}").json()
    return r["counts"]


def _refunds(client, month=MONTH):
    return client.get(f"/api/refunds?month={month}").json()


def _stat07(client, month=MONTH):
    return client.get(f"/api/reports/07?month={month}").json()


def _notes(client, month=MONTH):
    return client.get(f"/api/reports/10?month={month}").json()


def test_step1_initial_state(client):
    client.post("/api/demo/reset")
    counts = _day_counts(client)
    assert counts["expected"] == 4
    assert counts["full_present"] == 0
    assert counts["partial"] == 1
    assert counts["full_absent"] == 1
    assert counts["pending"] == 2
    assert counts["sick"] == 2

    refunds = _refunds(client)
    assert refunds["afterschool"]["total_cents"] == 10526  # 105.26 元
    assert refunds["attendance_pending"] is True  # 白天考勤相关费用等待确认
    # 晚托 31.58 + 73.68
    amounts = {r["child_code"]: r["amount_cents"] for r in refunds["afterschool"]["rows"]}
    assert amounts["K03"] == 3158
    assert amounts["K04"] == 7368


def test_step2_confirm_rest(client):
    client.post("/api/demo/reset")
    r = client.post("/api/attendance/confirm", json={"date": DAY})
    assert r.status_code == 200
    counts = _day_counts(client)
    assert counts["full_present"] == 2
    assert counts["partial"] == 1
    assert counts["full_absent"] == 1
    assert counts["pending"] == 0

    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    assert len([l for l in leaves if l["active"]]) == 5  # 请假条共 5 张

    stat = _stat07(client)
    assert len(stat["rows"]) == 3
    assert stat["total_count"] == 16  # 3 行 16 人次

    refunds = _refunds(client)
    assert refunds["meal"]["total_cents"] == 16000  # 伙食费 160 元
    care = {r["child_code"]: r for r in refunds["care"]["rows"]}
    assert care["K04"]["ratio"] == 0.5
    assert care["K04"]["amount_cents"] == 28600  # 50% → 286.00 元
    assert care["K04"]["days"] == 14
    assert refunds["afterschool"]["total_cents"] == 10526
    # 重复提交确认：不产生重复记录
    r2 = client.post("/api/attendance/confirm", json={"date": DAY})
    assert r2.json()["already_confirmed"] is True
    assert _day_counts(client) == counts


def test_step3_extend_ding(client):
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    r = client.post("/api/demo/extend-ding")
    assert r.status_code == 200

    counts = _day_counts(client)
    assert counts["full_present"] == 1
    assert counts["partial"] == 1
    assert counts["full_absent"] == 2
    assert counts["pending"] == 0

    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    active = [l for l in leaves if l["active"]]
    assert len(active) == 5  # 请假条仍然 5 张（续假更新原段）
    ding = next(l for l in active if l["child_code"] == "K04")
    assert ding["end_date"] == DAY
    assert ding["content_version"] == 2

    stat = _stat07(client)
    assert len(stat["rows"]) == 3
    assert stat["total_count"] == 17  # 17 人次

    refunds = _refunds(client)
    assert refunds["meal"]["total_cents"] == 17000  # 170 元
    care = {r2["child_code"]: r2 for r2 in refunds["care"]["rows"]}
    assert care["K04"]["ratio"] == 0.8
    assert care["K04"]["amount_cents"] == 45760  # 80% → 457.60 元
    assert refunds["afterschool"]["total_cents"] == 10526  # 晚托不变


def test_step4_afterschool_15(client):
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    client.post("/api/demo/extend-ding")

    children = {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}
    r = client.post("/api/afterschool/assess", json={
        "child_id": children["K04"], "month": MONTH, "count": 15,
    })
    assert r.status_code == 200

    refunds = _refunds(client)
    amounts = {row["child_code"]: row["amount_cents"] for row in refunds["afterschool"]["rows"]}
    assert amounts["K04"] == 7895  # 78.95 元
    assert refunds["afterschool"]["total_cents"] == 11053  # 110.53 元
    assert amounts["K03"] == 3158  # 其他幼儿不变

    # 其他业务结果均不改变
    assert refunds["meal"]["total_cents"] == 17000
    care = {row["child_code"]: row for row in refunds["care"]["rows"]}
    assert care["K04"]["amount_cents"] == 45760

    # 更正流水：差额 5.27 元
    ding_rows = [a for a in refunds["adjustments"]
                 if a["child_code"] == "K04" and a["category"] == "afterschool"]
    assert ding_rows[-1]["before_cents"] == 7368
    assert ding_rows[-1]["after_cents"] == 7895
    assert ding_rows[-1]["diff_cents"] == 527


def test_step5_sickness_tracking(client):
    client.post("/api/demo/reset")
    data = client.get(f"/api/sickness?month={MONTH}").json()
    assert data["stats"]["children"] == 2      # 乙、丙
    assert data["stats"]["person_days"] == 2   # 2 人日
    assert data["stats"]["half_sessions"] == 3  # 3 个半天时段
    assert data["stats"]["pending_contact_count"] == 2

    rows = {r["child_code"]: r for r in data["rows"]}
    assert rows["K02"]["reason"] == "身体不适（下午）"
    assert rows["K03"]["reason"] == "身体不适"

    # 未接通不能虚构信息
    k02 = rows["K02"]
    r = client.post(f"/api/sickness/{k02['id']}/contact", json={
        "outcome": "not_connected", "parent_name": "乙妈妈",
    })
    assert r.status_code == 400

    # 乙家长接通
    client.post(f"/api/sickness/{k02['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "乙家长（演示）",
        "medical_status": "no", "condition": "已无大碍，明日返园",
    })
    data = client.get(f"/api/sickness?month={MONTH}").json()
    assert data["stats"]["pending_contact_count"] == 1

    k03 = rows["K03"]
    # 丙未接通（不填信息）
    client.post(f"/api/sickness/{k03['id']}/contact", json={
        "outcome": "not_connected", "teacher": "林老师",
    })
    data = client.get(f"/api/sickness?month={MONTH}").json()
    assert data["stats"]["pending_contact_count"] == 1
    k03_row = next(r for r in data["rows"] if r["child_code"] == "K03")
    assert k03_row["parent_name"] == ""
    assert k03_row["medical_display"] == "待核"

    # 再次联系丙家长并接通
    client.post(f"/api/sickness/{k03['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已就医，在家休息",
    })
    data = client.get(f"/api/sickness?month={MONTH}").json()
    assert data["stats"]["pending_contact_count"] == 0
    # 丙保留两次联系经过，但登记表当天仍只有一行
    k03_row = next(r for r in data["rows"] if r["child_code"] == "K03")
    assert k03_row["contact_count"] == 2
    assert len(data["rows"]) == 2

    # 11 号表打印数据：是否就医待核不出现（丙已核）
    report = client.get(f"/api/reports/11?month={MONTH}").json()
    k03_print = next(r for r in report["rows"] if r["child_code"] == "K03")
    assert k03_print["medical_display"] == "是"
    assert k03_print["parent_name"] == "丙家长（演示）"


def test_step6_leave_notes(client):
    client.post("/api/demo/reset")
    data = _notes(client)
    assert len(data["notes"]) == 5  # 乙1 丙3 丁1
    assert len(data["pages"]) == 2
    order = [(n["child_code"], n["segment_code"]) for n in data["notes"]]
    assert order == [
        ("K02", "LS-0004"), ("K03", "LS-0001"), ("K03", "LS-0002"),
        ("K03", "LS-0005"), ("K04", "LS-0003"),
    ]
    ding = data["notes"][-1]
    assert ding["days_text"] == "14"
    assert ding["sign_date"] == "2026-09-06"

    # 丁续假后天数变为 15，落款日期不变
    client.post("/api/demo/extend-ding")
    data = _notes(client)
    ding = data["notes"][-1]
    assert ding["days_text"] == "15"
    assert ding["sign_date"] == "2026-09-06"


def test_step6b_print_flow(client):
    client.post("/api/demo/reset")
    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    ding = next(l for l in leaves if l["child_code"] == "K04")

    # 预览不标记为已打印
    preview = client.get(f"/api/leaves/{ding['id']}/note").json()
    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    assert next(l for l in leaves if l["id"] == ding["id"])["print_status"] == "unprinted"

    # 确认打印成功（携带预览时的内容版本、段实例标识与演示轮次）
    bind = {"segment_uid": preview["segment_uid"], "demo_epoch": preview["demo_epoch"]}
    r = client.post(f"/api/leaves/{ding['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": 1, **bind})
    assert r.status_code == 200
    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    ding = next(l for l in leaves if l["id"] == ding["id"])
    assert ding["print_status"] == "printed"

    # 重复确认同一版本 → 拒绝
    r = client.post(f"/api/leaves/{ding['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": 1, **bind})
    assert r.status_code == 400

    # 续假后提示重新打印，旧版本保留
    r = client.post(f"/api/leaves/{ding['id']}/extend", json={"end_date": DAY})
    assert r.status_code == 200
    assert r.json()["print_status"] == "reprint_needed"
    history = client.get(f"/api/leaves/{ding['id']}/note").json()["print_history"]
    assert len(history) == 1  # 旧版本保留


def test_step7_cross_month(client):
    client.post("/api/demo/reset")
    r = client.post("/api/demo/crossmonth")
    assert r.status_code == 200

    # 10 月退 1 天、11 月退 1 天
    oct_refunds = _refunds(client, "2026-10")
    nov_refunds = _refunds(client, "2026-11")
    assert oct_refunds["meal"]["total_days"] == 1
    assert oct_refunds["meal"]["total_cents"] == 1000
    assert nov_refunds["meal"]["total_days"] == 1
    assert nov_refunds["meal"]["total_cents"] == 1000

    # 只有一张连续请假条
    oct_notes = _notes(client, "2026-10")
    assert len(oct_notes["notes"]) == 1
    assert oct_notes["notes"][0]["days_text"] == "3"
    assert oct_notes["notes"][0]["sign_date"] == "2026-10-28"

    # 两个月的收条日期均为 10 月 28 日
    oct_stat = _stat07(client, "2026-10")
    nov_stat = _stat07(client, "2026-11")
    assert oct_stat["rows"][0]["receipt_date"] == "2026-10-28"
    assert nov_stat["rows"][0]["receipt_date"] == "2026-10-28"
    assert oct_stat["rows"][0]["count"] == 1
    assert nov_stat["rows"][0]["count"] == 1


def test_step7b_meal_rate_change(client):
    # 初始状态：160 元 → 费率 11 元 → 176 元
    client.post("/api/demo/reset")
    assert _refunds(client)["meal"]["total_cents"] == 16000
    client.put("/api/settings/month-config?month=2026-09",
               json={"meal_rate_cents": 1100})
    assert _refunds(client)["meal"]["total_cents"] == 17600

    # 续假后 170 元 → 费率 11 元 → 187 元；晚托与保教费不受影响
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    client.post("/api/demo/extend-ding")
    before = _refunds(client)
    assert before["meal"]["total_cents"] == 17000
    client.put("/api/settings/month-config?month=2026-09",
               json={"meal_rate_cents": 1100})
    after = _refunds(client)
    assert after["meal"]["total_cents"] == 18700
    assert after["care"]["total_cents"] == before["care"]["total_cents"]
    assert after["afterschool"]["total_cents"] == before["afterschool"]["total_cents"]
    # 配置调整留下追溯流水
    assert any(a["category"] == "meal" for a in after["adjustments"])


def test_edge_cases(client):
    client.post("/api/demo/reset")
    children = {c["code"]: c for c in client.get("/api/children").json()["rows"]}

    # 同名幼儿：编号唯一，新增同名幼儿必须使用不同编号
    r = client.post("/api/children", json={"code": "K04", "name": "幼儿丁"})
    assert r.status_code == 400
    r = client.post("/api/children", json={"code": "K05", "name": "幼儿丁"})
    assert r.status_code == 200
    assert r.json()["code"] == "K05"

    # 非工作日不能登记考勤
    r = client.post("/api/attendance/exception", json={
        "child_id": children["K01"]["id"], "date": "2026-09-19",
        "scope": "full", "leave_type": "personal", "reason": "测试",
    })
    assert r.status_code == 400

    # 重复登记同一天同一情况 → 合并同段，不产生重复记录
    r1 = client.post("/api/attendance/exception", json={
        "child_id": children["K01"]["id"], "date": "2026-09-25",
        "scope": "full", "leave_type": "personal", "reason": "家中急事",
    })
    assert r1.status_code == 200
    r2 = client.post("/api/attendance/exception", json={
        "child_id": children["K01"]["id"], "date": "2026-09-25",
        "scope": "full", "leave_type": "personal", "reason": "家中急事",
    })
    assert r2.status_code == 200
    leaves = [l for l in client.get("/api/leaves").json()["rows"]
              if l["child_code"] == "K01" and l["active"]]
    assert len(leaves) == 1

    # 工作日为零的月份不能计算晚托
    client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0})
    refunds = _refunds(client)
    assert refunds["afterschool"]["cannot_compute"] is True
    assert refunds["afterschool"]["total_cents"] == 0

    # 修改幼儿姓名后表格同步更新
    client.put(f"/api/children/{children['K02']['id']}",
               json={"name": "幼儿乙（转班前）", "gender": "女", "payment_status": "paid"})
    roster = client.get("/api/reports/01").json()["rows"]
    assert any(r["child_name"] == "幼儿乙（转班前）" for r in roster)
