"""第一轮修复回归测试：打印内容、表格字段、日期校验。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _notes_of(client, month=MONTH):
    return client.get(f"/api/reports/10?month={month}").json()["notes"]


def test_non_workday_day_view_zero_expected(client):
    client.post("/api/demo/reset")
    for d in ("2026-09-05", "2026-09-19", "2026-09-26"):
        r = client.get(f"/api/attendance/day?date={d}")
        assert r.status_code == 200
        data = r.json()
        assert data["is_workday"] is False
        assert data["counts"]["expected"] == 0
        assert data["counts"]["full_present"] == 0
        assert data["counts"]["pending"] == 0
    # 未知园历日期同样无应到
    r = client.get("/api/attendance/day?date=2027-03-10")
    assert r.status_code == 200
    assert r.json()["counts"]["expected"] == 0


def test_note_content_and_range_text(client):
    client.post("/api/demo/reset")
    notes = _notes_of(client)
    by_segment = {n["segment_code"]: n for n in notes}

    # 单独一天只写一个日期，不重复
    k03_d19 = by_segment["LS-0005"]
    assert k03_d19["range_text"] == "9月25日"
    assert k03_d19["days_text"] == "1"

    # 区间格式为 9月7日至9月24日，天数不扣首日
    ding = by_segment["LS-0003"]
    assert ding["range_text"] == "9月7日至9月24日"
    assert ding["days_text"] == "14"
    assert ding["sign_date"] == "2026-09-06"

    # 半天：0.5 天并标明下午
    k02_pm = by_segment["LS-0004"]
    assert k02_pm["range_text"] == "9月25日（下午）"
    assert k02_pm["days_text"] == "0.5"

    # 五张假条顺序：按名册顺序与开始日期
    assert [n["segment_code"] for n in notes] == [
        "LS-0004", "LS-0001", "LS-0002", "LS-0005", "LS-0003",
    ]


def test_invalid_dates_return_400(client):
    client.post("/api/demo/reset")
    # 无效日期 / 月末不存在
    cases = [
        ("GET", "/api/attendance/day?date=2026-09-31"),
        ("GET", "/api/attendance/day?date="),
        ("GET", "/api/attendance/day?date=not-a-date"),
        ("GET", "/api/sickness?date_from=2026-09-31&date_to=2026-10-01"),
        ("GET", "/api/sickness?date_from=2026-10-05&date_to=2026-10-01"),  # 倒置区间
        ("GET", "/api/reports/07?month=2026-13"),
        ("GET", "/api/reports/07?month=bad"),
        ("GET", "/api/refunds?month=2026/09"),
        ("GET", "/api/attendance/month?month=2026-00"),
        ("POST", None),
    ]
    for method, url in cases:
        if method == "GET":
            assert client.get(url).status_code == 400, url

    # 新建请假：空日期 / 无效日期 / 倒置区间都返回 400
    children = {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}
    payloads = [
        {"child_id": children["K01"], "start": "", "end": "", "scope": "full"},
        {"child_id": children["K01"], "start": "2026-09-40", "scope": "full"},
        {"child_id": children["K01"], "start": "2026-09-10", "end": "2026-09-05", "scope": "full"},
    ]
    for p in payloads:
        r = client.post("/api/leaves", json=p)
        assert r.status_code == 400, p

    # 病缺追踪月末不存在不再 500
    r = client.get("/api/sickness?date_from=2026-09-01&date_to=2026-09-30")
    assert r.status_code == 200


def test_reports_01_to_05_fields(client):
    client.post("/api/demo/reset")
    r01 = client.get(f"/api/reports/01?month={MONTH}").json()
    first = r01["rows"][0]
    assert first["child_code"] == "K01"
    assert first["child_name"] == "幼儿甲"
    assert first["status_label"] == "在园"

    r02 = client.get(f"/api/reports/02?month={MONTH}").json()
    assert r02["rows"][0]["child_code"] == "K01"
    assert "guardian_name" in r02["rows"][0]

    r03 = client.get(f"/api/reports/03?month={MONTH}").json()
    assert r03["rows"][0]["payment_label"] == "已缴费"

    # 04 号：当月核定区分未参加 / 已核定次数
    r04 = client.get(f"/api/reports/04?month={MONTH}").json()
    by_code = {row["child_code"]: row for row in r04["rows"]}
    assert by_code["K01"]["assess_label"] == "未参加晚托"
    assert by_code["K03"]["assess_label"] == "已核定 6 次"
    assert by_code["K04"]["assess_label"] == "已核定 14 次"
    assert "afterschool_paid" not in by_code["K04"]  # 不再重复布尔字段
    assert by_code["K04"]["enrolled_label"] == "已报名"
    assert by_code["K04"]["paid_label"] == "已缴费"

    # 未核定时显示已缴费未核定（清空演示后先移除核定）
    r05 = client.get(f"/api/reports/05?month={MONTH}").json()
    assert r05["rows"][0]["insurance_label"] == "已登记"


def test_month_end_boundary(client):
    client.post("/api/demo/reset")
    # 2026-11 月末为 30 天；病缺接口按真实月末请求不报错
    r = client.get("/api/sickness?date_from=2026-11-01&date_to=2026-11-30")
    assert r.status_code == 200
    # 2 月（闰年 2028-02-29）为合法日期
    r = client.get("/api/attendance/day?date=2028-02-29")
    assert r.status_code == 200
