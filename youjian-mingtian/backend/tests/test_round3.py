"""第三轮修复回归：晚托核定校验、月结流水、待核状态、08/09 口径。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _refunds(client, month=MONTH):
    return client.get(f"/api/refunds?month={month}").json()


def _assess(client, child_id, count=None, zero=False, month=MONTH):
    return client.post("/api/afterschool/assess", json={
        "child_id": child_id, "month": month, "count": count, "zero_confirmed": zero,
    })


def test_assess_input_validation(client):
    """负数/超工作日/空值不核零/核零与正数冲突均拒绝且不留流水；19 次→100 元。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)

    cases = [
        {"count": -1},                       # 负数
        {"count": 20},                       # 超过当月 19 个工作日
        {"count": None, "zero": False},      # 空值不得变成核零
        {"count": 5, "zero": True},          # 核零与正数冲突
    ]
    for c in cases:
        r = _assess(client, ch["K04"], c.get("count"), c.get("zero", False))
        assert r.status_code == 400, c
    # 非整数由请求模型拒绝为 4xx
    r = client.post("/api/afterschool/assess", json={
        "child_id": ch["K04"], "month": MONTH, "count": 1.5,
    })
    assert r.status_code == 422
    # 拒绝后不留流水，原核定不变
    refunds = _refunds(client)
    assert refunds["adjustments"] == []
    assert next(row for row in refunds["afterschool"]["rows"]
                if row["child_code"] == "K04")["count"] == 14

    # 明确核零：空值 + 勾选核零 → 状态为已确认零次，金额为确定的 0
    r = _assess(client, ch["K04"], None, True)
    assert r.status_code == 200
    row = next(row for row in _refunds(client)["afterschool"]["rows"] if row["child_code"] == "K04")
    assert row["status"] == "zero_confirmed"
    assert row["count"] == 0
    assert row["amount_cents"] == 0

    # 19 次 → 100 元
    r = _assess(client, ch["K04"], 19)
    assert r.status_code == 200
    row = next(row for row in _refunds(client)["afterschool"]["rows"] if row["child_code"] == "K04")
    assert row["count"] == 19
    assert row["amount_cents"] == 10000  # 100 元
    # 100 元为个人月费上限，不超缴
    refunds = _refunds(client)
    assert refunds["afterschool"]["total_cents"] == 10000 + 3158


def test_assess_calendar_mismatch_and_zero_workdays(client):
    """园历与配置不符时核定先提示待核；工作日为 0 拒绝核定。"""
    client.post("/api/demo/reset")
    ch = _children(client)

    # 10 月：园历 17 天 vs 配置 18 天
    oct_data = _refunds(client, "2026-10")
    assert oct_data["calendar_mismatch"] is True
    assert oct_data["afterschool"]["total_pending"] is True
    assert oct_data["afterschool"]["calendar_conflict"] == {"calendar": 17, "config": 18}
    r = _assess(client, ch["K04"], 5, month="2026-10")
    assert r.status_code == 400
    assert "17" in r.json()["detail"] and "18" in r.json()["detail"]

    # 9 月工作日为 0：拒绝核定
    client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0})
    r = _assess(client, ch["K04"], 5)
    assert r.status_code == 400
    assert "工作日" in r.json()["detail"]


def test_assessment_not_overwritten_by_daytime_correction(client):
    """白天考勤更正（续假/提前返园）不覆盖晚托核定次数。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    client.post("/api/demo/extend-ding")
    row = next(row for row in _refunds(client)["afterschool"]["rows"] if row["child_code"] == "K04")
    assert row["count"] == 14  # 续假不覆盖核定

    # 提前返园也不动核定
    seg = next(s for s in client.get(f"/api/leaves?month={MONTH}").json()["rows"]
               if s["code"] == "LS-0003")
    client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "early_return", "date": "2026-09-21", "reason": "提前返园",
    })
    row = next(row for row in _refunds(client)["afterschool"]["rows"] if row["child_code"] == "K04")
    assert row["count"] == 14


def test_reduce_workdays_rechecks_stored_counts(client):
    """改小工作日数后复查已存核定次数，超出的列出冲突。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)
    r = _assess(client, ch["K04"], 18)
    assert r.status_code == 200

    r = client.put("/api/settings/month-config?month=2026-09", json={"workdays": 17})
    assert r.status_code == 200
    assert r.json()["assessment_conflicts"], "应复查出丁 18 次 > 17 天"
    assert any("K04" in c for c in r.json()["assessment_conflicts"])

    refunds = _refunds(client)
    assert refunds["afterschool"]["assessment_conflicts"]
    assert refunds["afterschool"]["assessment_conflicts"][0]["count"] == 18
    assert refunds["afterschool"]["assessment_conflicts"][0]["workdays"] == 17


def test_calendar_day_change_flow_and_conflict(client):
    """把 9/10 改休园：伙食 160→140、留流水、提示园历 18 与配置 19 冲突。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    assert _refunds(client)["meal"]["total_cents"] == 16000

    r = client.put("/api/settings/calendar-day", json={"date": "2026-09-10", "is_workday": False})
    assert r.status_code == 200
    conflict = r.json()["calendar_conflict"]
    assert conflict["calendar"] == 18 and conflict["config"] == 19

    refunds = _refunds(client)
    assert refunds["meal"]["total_cents"] == 14000  # 160 → 140 元
    assert refunds["calendar_mismatch"] is True
    # 依据和差额可查：伙食费流水含园历调整原因
    meal_flows = [a for a in refunds["adjustments"] if a["category"] == "meal"]
    assert meal_flows
    assert all("园历" in a["reason"] for a in meal_flows)
    by_child = {a["child_code"]: a for a in meal_flows}
    # 丙 LS-0002 首日扣除从 9/10 移到 9/11：3 天 30 元 → 2 天 20 元
    assert by_child["K03"]["before_cents"] == 3000 and by_child["K03"]["after_cents"] == 2000
    assert by_child["K04"]["before_cents"] == 13000 and by_child["K04"]["after_cents"] == 12000


def test_crossmonth_extend_only_real_changes(client):
    """丁续到 10/8：10 月仅丁 0→10 元一笔变化；重复续假不增流水。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    seg = next(s for s in client.get(f"/api/leaves?month={MONTH}").json()["rows"]
               if s["code"] == "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/extend", json={"end_date": "2026-10-08"})
    assert r.status_code == 200

    oct_adj = _refunds(client, "2026-10")["adjustments"]
    assert len(oct_adj) == 1
    assert oct_adj[0]["child_code"] == "K04" and oct_adj[0]["category"] == "meal"
    assert oct_adj[0]["before_cents"] == 0 and oct_adj[0]["after_cents"] == 1000

    oct_refunds = _refunds(client, "2026-10")
    assert oct_refunds["meal"]["total_cents"] == 1000
    # 9 月为丁 130→140（9/25 纳入段）与丙不变
    sep_meal = {row["child_code"]: row for row in _refunds(client)["meal"]["rows"]}
    assert sep_meal["K04"]["amount_cents"] == 14000
    assert sep_meal["K03"]["amount_cents"] == 3000

    # 重复续假同一结束日：10 月流水不增
    r = client.post(f"/api/leaves/{seg['id']}/extend", json={"end_date": "2026-10-08"})
    assert r.status_code == 200
    assert len(_refunds(client, "2026-10")["adjustments"]) == 1


def test_reports_attendance_pending_flag(client):
    """草稿的 06/07/08 标出未确认；确认后消除。"""
    client.post("/api/demo/reset")
    for code in ("06", "07", "08"):
        data = client.get(f"/api/reports/{code}?month={MONTH}").json()
        assert data["attendance_pending"] is True, code
        assert data["pending_dates"], code

    client.post("/api/attendance/confirm", json={"date": DAY})
    for code in ("06", "07", "08"):
        data = client.get(f"/api/reports/{code}?month={MONTH}").json()
        assert data["attendance_pending"] is False, code


def test_tier_conflict_holds_finalization(client):
    """23 工作日/12·19 档、缺勤 18 天：列出 19 与 18 冲突，暂停定案。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    client.post("/api/demo/extend-ding")  # 丁 15 个整天缺勤
    ch = _children(client)
    # 丁另加 9/1-9/3 事假 → 整天缺勤 18 天
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": "2026-09-01", "end": "2026-09-03",
        "scope": "full", "leave_type": "personal", "reason": "家中有事", "receiver": "林老师",
    })
    assert r.status_code == 200

    client.put("/api/settings/month-config?month=2026-09", json={
        "workdays": 23,
        "care_tiers": [
            {"ratio": 0.5, "min_days": 12},
            {"ratio": 0.8, "min_days": 19},
            {"ratio": 1.0, "min_days": None},
        ],
    })
    data = client.get(f"/api/reports/06?month={MONTH}").json()
    assert data["tier_conflict"] is True
    assert data["hold"] is True  # 暂停定案
    conflicts = {c["ratio"]: c for c in data["tier_conflicts"]}
    assert conflicts[0.8]["finance_min_days"] == 19
    assert conflicts[0.8]["generic_min_days"] == 18
    # 财务表按 19 天门槛 → 丁 18 天落在 50% 档
    ding = next(row for row in data["rows"] if row["child_code"] == "K04")
    assert ding["days"] == 18
    assert ding["ratio"] == 0.5
    assert ding["amount_cents"] == 28600

    refunds = _refunds(client)
    assert refunds["tier_conflict"] is True
    # 待核试算不得输出为完整定案
    assert refunds["hold"] is True


def test_report08_aggregated_per_child(client):
    """08 按幼儿和月份汇总：丙 3 天 30 元一行可展开两段；合计天数=07 人次。"""
    client.post("/api/demo/reset")
    refunds = _refunds(client)
    rows = {row["child_code"]: row for row in refunds["meal"]["rows"]}
    assert set(rows) == {"K03", "K04"}
    bing = rows["K03"]
    assert bing["days"] == 3 and bing["amount_cents"] == 3000
    segs = {s["segment_code"]: s for s in bing["segments"]}
    assert segs["LS-0001"]["days"] == 1 and segs["LS-0002"]["days"] == 2
    assert sum(s["days"] for s in bing["segments"]) == bing["days"]
    assert rows["K04"]["days"] == 13 and rows["K04"]["amount_cents"] == 13000

    stat07 = client.get(f"/api/reports/07?month={MONTH}").json()
    assert refunds["meal"]["total_days"] == stat07["total_count"] == 16


def test_adjustments_keep_operator(client):
    """更正流水保留操作者、原因与前后值。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY, "operator": "王老师"})
    ch = _children(client)
    r = client.post("/api/afterschool/assess", json={
        "child_id": ch["K04"], "month": MONTH, "count": 15,
        "note": "演示：晚托核定改为15次", "operator": "王老师",
    })
    assert r.status_code == 200
    adj = _refunds(client)["adjustments"]
    assert adj
    assert all(a["operator"] for a in adj)
    ding = [a for a in adj if a["child_code"] == "K04" and a["category"] == "afterschool"][-1]
    assert ding["before_cents"] == 7368 and ding["after_cents"] == 7895
    assert ding["diff_cents"] == 527


def test_report09_eligible_and_independent_account_status(client):
    """09 仅列符合条件者，显示工作日、次数与独立中行核验状态；丙待核阻止完整出表。"""
    client.post("/api/demo/reset")
    data = client.get(f"/api/reports/09?month={MONTH}").json()
    codes = [row["child_code"] for row in data["rows"]]
    assert codes == ["K03", "K04"]  # 甲乙未参加晚托不列入清单
    by_code = {row["child_code"]: row for row in data["rows"]}
    assert by_code["K03"]["account_label"] == "待核"   # 中行核验独立状态
    assert by_code["K04"]["account_label"] == "已核验"
    assert by_code["K03"]["workdays"] == 19
    assert by_code["K03"]["count"] == 6
    # 丙收款资料待核：金额保留，但阻止完整出表
    assert data["account_pending"] is True
    assert data["finalizable"] is False
    assert by_code["K03"]["amount_cents"] == 3158
    assert by_code["K04"]["amount_cents"] == 7368
    assert data["total_cents"] == 10526
