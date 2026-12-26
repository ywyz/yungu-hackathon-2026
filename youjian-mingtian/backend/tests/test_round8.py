"""第八轮修复回归：F1-F8 费用计算与流水、U1 前端切月（另见浏览器验证）、S1-S3 病缺更正同步。

对应复审报告 0f63359 的 F1-F8、S1-S3 组。各用例独立重置演示数据；默认聚焦 2026-09-25。
初始草稿基线：07 号 16 人次、08 号 160 元、10 号 5 张。
"""
from __future__ import annotations

import sqlite3
from datetime import date

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from app.classroom.db import SessionLocal
from app.classroom.models import Child

BACKEND_DIR = __import__("pathlib").Path(__file__).resolve().parents[1]
DAY = "2026-09-25"
MONTH = "2026-09"
BASE_07 = 16
BASE_MEAL = 16000
BASE_NOTES = 5


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _child_row(client, code):
    return next(c for c in client.get("/api/children").json()["rows"] if c["code"] == code)


def _update_child(client, code, **overrides):
    row = _child_row(client, code)
    payload = {k: row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid",
        "insurance_status", "refund_account_verified", "note",
    )}
    payload.update(overrides)
    return client.put(f"/api/children/{row['id']}", json=payload)


def _seg(client, code, month=MONTH):
    rows = client.get(f"/api/leaves?month={month}").json()["rows"]
    return next(s for s in rows if s["code"] == code)


def _segments(client, month=MONTH):
    return client.get(f"/api/leaves?month={month}").json()["rows"]


def _refunds(client, month=MONTH):
    return client.get(f"/api/refunds?month={month}").json()


def _adjustments(client, month=MONTH):
    return _refunds(client, month)["adjustments"]


def _report(client, code, month=MONTH):
    return client.get(f"/api/reports/{code}?month={month}").json()


def _sick_rows(client, month=MONTH):
    return client.get(f"/api/sickness?month={month}").json()


def _confirm_day(client, d=DAY):
    return client.post("/api/attendance/confirm", json={"date": d, "operator": "林老师"})


def _as_row(data, code):
    return next(r for r in data["afterschool"]["rows"] if r["child_code"] == code)


def _care_row(data, code):
    return next(r for r in data["care"]["rows"] if r["child_code"] == code)


def _meal_row(data, code):
    return next(r for r in data["meal"]["rows"] if r["child_code"] == code)


def _assess(client, child_id, month, count=None, zero=False, note=""):
    return client.post("/api/afterschool/assess", json={
        "child_id": child_id, "month": month, "count": count,
        "zero_confirmed": zero, "operator": "林老师", "note": note,
    })


def _set_exit_direct(code, exit_d, status="left"):
    """绕过 API 直接落库（模拟旧库/已核准的追溯生效日期），用于验证下游按发生日班籍核算。"""
    with SessionLocal() as db:
        c = db.query(Child).filter(Child.code == code).first()
        c.exit_date = exit_d
        c.status = status
        db.commit()


# ── F1 晚托超次与收款账户：金额未知，阻止定案 ──

def test_f1_overlimit_count_blocks_finalize(client):
    client.post("/api/demo/reset")
    _confirm_day(client)
    ch = _children(client)
    # 丁核 19 次（当时工作日 19 天）→ 100 元
    r = _assess(client, ch["K04"], MONTH, 19, note="全月晚托请假")
    assert r.status_code == 200
    data = _refunds(client)
    assert _as_row(data, "K04")["amount_cents"] == 10000
    # 丙的模拟收款账户设为已核
    _update_child(client, "K03", refund_account_verified="verified")
    # 9 月 10 日改休园，月配置同步改 18 个工作日
    client.put("/api/settings/calendar-day", json={"date": "2026-09-10", "is_workday": False})
    r = client.put("/api/settings/month-config?month=2026-09", json={"workdays": 18})
    assert r.status_code == 200, r.text

    data = _refunds(client)
    row = _as_row(data, "K04")
    # 保留原 19 次与核定备注，不得封顶或改次数
    assert row["count"] == 19
    # 超次者金额未知，不计入确定合计
    assert row["amount_cents"] is None
    assert any(c["child_code"] == "K04" and c["count"] == 19 and c["workdays"] == 18
               for c in data["afterschool"]["assessment_conflicts"])
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False
    # 丙账户已核且次数合法：金额保留可算（10000×6/18=3333）
    assert _as_row(data, "K03")["amount_cents"] == 3333
    assert data["afterschool"]["total_cents"] == 3333
    # 09 号表同样待核、不可定案
    rep = _report(client, "09")
    assert rep["total_pending"] is True and rep["finalizable"] is False
    assert rep["assessment_conflicts"]

    # 重新合法核定 18 次 → 解除冲突，可定案
    r = _assess(client, ch["K04"], MONTH, 18)
    assert r.status_code == 200
    data = _refunds(client)
    assert _as_row(data, "K04")["amount_cents"] == 10000
    assert data["afterschool"]["total_pending"] is False
    assert data["afterschool"]["finalizable"] is True
    assert data["afterschool"]["assessment_conflicts"] == []
    # 重复提交不重复记账
    n_after = len([a for a in _adjustments(client) if a["category"] == "afterschool"])
    _assess(client, ch["K04"], MONTH, 18)
    n_repeat = len([a for a in _adjustments(client) if a["category"] == "afterschool"])
    assert n_repeat == n_after


# ── F2 晚托未核状态语义：未核 ≠ 零元，不 allow 定案 ──

def test_f2_unassessed_states_not_zero_finalize(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    _update_child(client, "K03", refund_account_verified="verified")
    _update_child(client, "K04", refund_account_verified="verified")

    # 两人均未核：不得合计 0 元定案
    data = _refunds(client, "2026-11")
    for code in ("K03", "K04"):
        row = _as_row(data, code)
        assert row["status"] == "paid_unassessed"
        assert row["count"] is None and row["amount_cents"] is None
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False

    # 明确核零 → 确定的零元
    _assess(client, ch["K03"], "2026-11", zero=True, note="整月无晚托请假")
    data = _refunds(client, "2026-11")
    assert _as_row(data, "K03")["amount_cents"] == 0
    # 丁仍未核 → 金额未知，仍不能定案
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False

    # 已核正数 → 可算
    _assess(client, ch["K04"], "2026-11", 5)
    data = _refunds(client, "2026-11")
    assert _as_row(data, "K04")["amount_cents"] == 2381  # 10000×5/21
    assert data["afterschool"]["total_pending"] is False
    assert data["afterschool"]["finalizable"] is True

    # 输入超次直接拒绝
    r = _assess(client, ch["K04"], "2026-11", 25)
    assert r.status_code == 400 and "超过" in r.json()["detail"]


def test_f2_zero_workdays_and_calendar_mismatch(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    _update_child(client, "K03", refund_account_verified="verified")
    _update_child(client, "K04", refund_account_verified="verified")
    _assess(client, ch["K04"], "2026-11", 5)

    # 合法零工作日：明确不可计算，不做除法
    r = client.put("/api/settings/month-config?month=2026-11", json={"workdays": 0})
    assert r.status_code == 200
    data = _refunds(client, "2026-11")
    assert data["afterschool"]["cannot_compute"] is True
    assert all(row["amount_cents"] is None for row in data["afterschool"]["rows"])
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False
    # 保教费同样不可计算，不得按全月档出确定金额
    assert data["care"]["cannot_compute"] is True
    assert all(row["amount_cents"] is None for row in data["care"]["rows"])
    assert data["hold"] is True

    client.post("/api/demo/reset")
    _update_child(client, "K03", refund_account_verified="verified")
    _update_child(client, "K04", refund_account_verified="verified")
    _assess(client, ch["K03"], "2026-11", 2)
    # 园历（21 天）与配置（20 天）不符：合计待核
    r = client.put("/api/settings/month-config?month=2026-11", json={"workdays": 20})
    assert r.status_code == 200
    data = _refunds(client, "2026-11")
    assert data["afterschool"]["calendar_conflict"] == {"calendar": 21, "config": 20}
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False


def test_f2_day_leave_does_not_change_afterschool(client):
    client.post("/api/demo/reset")
    # 白天续假：丁 LS-0003 续到 9/25，晚托核定仍 14 次
    seg = _seg(client, "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/extend", json={"end_date": DAY, "operator": "林老师"})
    assert r.status_code == 200
    data = _refunds(client)
    assert _as_row(data, "K04")["count"] == 14
    assert _as_row(data, "K04")["amount_cents"] == 7368
    # 改假别也不动晚托
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "sick", "reason": "更正假别", "operator": "林老师"})
    assert r.status_code == 200
    data = _refunds(client)
    assert _as_row(data, "K04")["count"] == 14
    assert not [a for a in _adjustments(client) if a["category"] == "afterschool"]


# ── F3 园历与配置冲突：hold、不按全月 100% ──

def test_f3_calendar_config_conflict_blocks_full_month(client):
    client.post("/api/demo/reset")
    _confirm_day(client)
    # 丁到园 5 天、整天缺勤 14 天（园历 19 天）
    r = client.put("/api/settings/month-config?month=2026-09", json={
        "workdays": 14,
        "care_tiers": [
            {"ratio": 0.5, "min_days": 7},
            {"ratio": 0.8, "min_days": 11},
            {"ratio": 1.0, "min_days": None},
        ],
    })
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert data["calendar_conflict"] == {"calendar": 19, "config": 14}
    assert data["hold"] is True
    row = _care_row(data, "K04")
    assert row["days"] == 14
    # 全额须核实整月实际不在园：14 天 ≠ 园历 19 天 → 不能按 100% 全月退
    assert row["full_month_pending"] is True
    assert row["amount_cents"] is None
    assert data["care"]["full_month_pending"] is True
    assert data["care"]["total_cents"] == 0
    # 06 号表暴露同样状态
    rep = _report(client, "06")
    assert rep["hold"] is True
    assert rep["calendar_conflict"] == {"calendar": 19, "config": 14}


def test_f3_finance_vs_generic_tier_conflict_23_workdays(client):
    client.post("/api/demo/reset")
    # 11 月补两个工作日 → 园历 23 天
    for d in ("2026-11-07", "2026-11-08"):
        client.put("/api/settings/calendar-day", json={"date": d, "is_workday": True})
    r = client.put("/api/settings/month-config?month=2026-11", json={
        "workdays": 23,
        "care_tiers": [
            {"ratio": 0.5, "min_days": 10},
            {"ratio": 0.8, "min_days": 19},
            {"ratio": 1.0, "min_days": None},
        ],
    })
    assert r.status_code == 200
    data = _refunds(client, "2026-11")
    conflict = next(c for c in data["tier_conflicts"] if c["ratio"] == 0.8)
    assert conflict["finance_min_days"] == 19 and conflict["generic_min_days"] == 18
    assert data["tier_conflict"] is True
    assert data["hold"] is True  # 差异提示保留并禁止自动定案


# ── F4 追溯离园：班籍与历史冲突拒绝；生效后按发生日核算 ──

def test_f4_retro_exit_conflict_rejected_with_dates(client):
    client.post("/api/demo/reset")
    _confirm_day(client)
    # 丁 9/10 生效离园，但 9/11-9/25 已有考勤记录
    r = _update_child(client, "K04", status="left", exit_date="2026-09-10")
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "冲突" in detail and "2026-09-11" in detail
    # 未保存：丁仍在园，无生效日期，07/08 不变
    row = _child_row(client, "K04")
    assert row["status"] == "active" and row["exit_date"] == ""
    stat07 = _report(client, "07")
    assert stat07["total_count"] == BASE_07
    assert _refunds(client)["meal"]["total_cents"] == BASE_MEAL


def test_f4_effective_exit_filters_all_refunds_by_roster(client):
    """生效路径（模拟已核准/旧库）：日、月、个人出勤与 06/07/08 按发生日班籍。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    _set_exit_direct("K04", date(2026, 9, 10))

    # 日视图：9/25 丁不在有效班籍
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    assert all(r["child_code"] != "K04" for r in day["rows"])
    assert day["counts"]["expected"] == 3
    # 个人出勤：缺勤 3 天（9/7-9/9）
    ch = _children(client)
    detail = client.get(f"/api/attendance/child/{ch['K04']}?month={MONTH}").json()
    assert detail["absent_days"] == 3
    # 06：丁 3 天不足最低档 → 0 元（不再 14 天 286 元）
    data = _refunds(client)
    care = _care_row(data, "K04")
    assert care["days"] == 3 and care["amount_cents"] == 0
    # 08：丁有效计退日 9/8、9/9 → 2 天 20 元（不再 13/14 天）
    meal = _meal_row(data, "K04")
    assert meal["days"] == 2 and meal["amount_cents"] == 2000
    assert meal["dates"] == ["2026-09-08", "2026-09-09"]
    # 07：丁该行只列 9/8、9/9
    r07 = _report(client, "07")
    k04_rows = [r for r in r07["rows"] if r["child_code"] == "K04"]
    assert len(k04_rows) == 1 and k04_rows[0]["dates"] == ["2026-09-08", "2026-09-09"]
    # 历史考勤记录不被删除
    with SessionLocal() as db:
        recs = db.query(Child).filter(Child.code == "K04").first()
        from app.classroom.models import AttendanceRecord
        n = db.query(AttendanceRecord).filter(AttendanceRecord.child_id == recs.id).count()
        assert n >= 19


# ── F5 改假别归并：补齐所有影响月份的差额流水 ──

def test_f5_change_type_merge_logs_november_meal(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    # 甲 10/30 全天病假、11/2 全天事假：均单日段，无计退
    r1 = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-10-30", "end": "2026-10-30",
        "scope": "full", "leave_type": "sick", "reason": "发烧", "receiver": "林老师"})
    r2 = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-11-02", "end": "2026-11-02",
        "scope": "full", "leave_type": "personal", "reason": "家中有事", "receiver": "林老师"})
    assert r1.status_code == 200 and r2.status_code == 200
    assert _refunds(client, "2026-10")["meal"]["total_cents"] == 0
    assert _refunds(client, "2026-11")["meal"]["total_cents"] == 0

    # 前段改为事假 → 与后段归并（10/30-11/2），整段仅扣一次首日
    seg = next(s for s in _segments(client, "2026-10") if s["child_id"] == ch["K01"])
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "实为事假", "operator": "林老师"})
    assert r.status_code == 200, r.text
    merged = next(s for s in _segments(client, "2026-10") if s["child_id"] == ch["K01"] and s["active"])
    assert (merged["start_date"], merged["end_date"]) == ("2026-10-30", "2026-11-02")
    # 整段仅扣一次首日：11 月视图下可计退日只有 11/2
    merged_11 = next(s for s in _segments(client, "2026-11") if s["child_id"] == ch["K01"] and s["active"])
    assert merged_11["refundable_days"] == ["2026-11-02"]

    # 11 月伙食费 0 → 10 元：必须有一笔 +10 元流水
    assert _refunds(client, "2026-11")["meal"]["total_cents"] == 1000
    assert _refunds(client, "2026-10")["meal"]["total_cents"] == 0
    adj11 = [a for a in _adjustments(client, "2026-11") if a["category"] == "meal"]
    assert len(adj11) == 1
    a = adj11[0]
    assert (a["child_code"], a["before_cents"], a["after_cents"], a["diff_cents"]) == ("K01", 0, 1000, 1000)
    assert a["operator"] == "林老师" and a["reason"] == "更正:改假别"
    assert a["rule_basis"], "流水须保存规则依据"


# ── F6 园历调整跨月段：两月都补冲减流水 ──

def test_f6_calendar_day_change_logs_both_months(client):
    client.post("/api/demo/reset")
    r = client.post("/api/demo/crossmonth")
    assert r.status_code == 200, r.text
    assert _refunds(client, "2026-10")["meal"]["total_cents"] == 1000
    assert _refunds(client, "2026-11")["meal"]["total_cents"] == 1000

    # 10/29、10/30 均改休园
    for d in ("2026-10-29", "2026-10-30"):
        r = client.put("/api/settings/calendar-day", json={"date": d, "is_workday": False})
        assert r.status_code == 200, r.text
    # 两月伙食费均为 0，各有一笔 −10 元冲减（载入段的 +10 元流水保留在前）
    assert _refunds(client, "2026-10")["meal"]["total_cents"] == 0
    assert _refunds(client, "2026-11")["meal"]["total_cents"] == 0
    for m in ("2026-10", "2026-11"):
        adj = [a for a in _adjustments(client, m) if a["category"] == "meal" and a["child_code"] == "K04"]
        assert any((a["before_cents"], a["after_cents"], a["diff_cents"]) == (1000, 0, -1000) for a in adj), (m, adj)
        a = next(a for a in adj if a["diff_cents"] == -1000)
        assert a["reason"] == "园历调整"
        assert a["rule_basis"]


# ── F7 考勤例外病缺：保教费流水、不补假条不联动晚托 ──

def test_f7_exception_sick_logs_care_adjustment(client):
    client.post("/api/demo/reset")
    _confirm_day(client)
    ch = _children(client)
    seg_count = len(_segments(client))
    assert _care_row(_refunds(client), "K04")["amount_cents"] == 28600

    # 给丁补当天无申请依据的全天病缺
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K04"], "date": DAY, "scope": "full", "leave_type": "sick",
        "reason": "家长电话告知当天病缺", "receiver": "林老师"})
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert _care_row(data, "K04")["amount_cents"] == 45760  # 286 → 457.60

    adj = [a for a in _adjustments(client) if a["category"] == "care" and a["child_code"] == "K04"]
    assert len(adj) == 1
    a = adj[0]
    assert (a["before_cents"], a["after_cents"], a["diff_cents"]) == (28600, 45760, 17160)
    assert a["operator"] and a["reason"] and a["rule_basis"]
    assert "病缺" in (a["detail"] or "") or "例外" in a["reason"]

    # 不补假条、不联动晚托
    assert len(_segments(client)) == seg_count
    assert _as_row(data, "K04")["count"] == 14
    assert _as_row(data, "K04")["amount_cents"] == 7368
    # 病缺跟进生成
    assert any(row["child_code"] == "K04" for row in _sick_rows(client)["rows"])

    # 重复提交不新增差额
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K04"], "date": DAY, "scope": "full", "leave_type": "sick",
        "reason": "家长电话告知当天病缺", "receiver": "林老师"})
    assert r.status_code == 200
    adj2 = [a for a in _adjustments(client) if a["category"] == "care" and a["child_code"] == "K04"]
    assert len(adj2) == 1


# ── F8 月配置负值与非法分档拒绝 ──

def test_f8_month_config_rejects_invalid_values(client):
    client.post("/api/demo/reset")
    bad_payloads = [
        {"meal_rate_cents": -1000},
        {"workdays": -3},
        {"care_base_cents": -1},
        {"afterschool_fee_cents": -5},
        {"care_tiers": [{"ratio": 1.5, "min_days": 5}]},
        {"care_tiers": [{"ratio": 0, "min_days": 5}]},
        {"care_tiers": [{"ratio": 0.5, "min_days": -2}]},
        {"care_tiers": [{"ratio": 0.5}], "workdays": 19},
        {"care_tiers": []},
        {"care_tiers": "x"},
        {"care_tiers": [{"ratio": "半", "min_days": 5}]},
    ]
    for payload in bad_payloads:
        r = client.put("/api/settings/month-config?month=2026-09", json=payload)
        assert r.status_code in (400, 422), (payload, r.status_code, r.text)
        detail = r.json().get("detail") or ""
        assert detail, payload  # 可读错误
    # 非法类型
    for payload in ({"meal_rate_cents": "abc"}, {"workdays": 1.5}):
        r = client.put("/api/settings/month-config?month=2026-09", json=payload)
        assert r.status_code == 422, payload
    # 原配置、金额和流水不变
    cfg = client.get("/api/settings/month-config?month=2026-09").json()
    assert (cfg["meal_rate_cents"], cfg["workdays"]) == (1000, 19)
    assert _refunds(client)["meal"]["total_cents"] == BASE_MEAL
    assert _adjustments(client) == []


def test_f8_valid_zero_workdays_allowed(client):
    client.post("/api/demo/reset")
    r = client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0})
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert data["config"]["workdays"] == 0
    assert data["afterschool"]["cannot_compute"] is True
    assert data["care"]["cannot_compute"] is True
    assert data["hold"] is True


def test_f8_migration_0006_rule_basis(tmp_path):
    """迁移 0006：空库可升级；含流水的 0005 合成库升级后数据与 rule_basis 默认值保留。"""
    ini = str(BACKEND_DIR / "alembic.ini")

    # 空库直接升到 head
    empty_db = tmp_path / "empty.db"
    cfg = AlembicConfig(ini)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{empty_db}")
    alembic_command.upgrade(cfg, "head")
    con = sqlite3.connect(empty_db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(refund_adjustments)")]
    ver = con.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    con.close()
    assert "rule_basis" in cols
    # 第九轮迁移链扩展：head 从 0006 推进到 0007（批次令牌/演示轮次）
    assert ver == "0007"

    # 含历史的 0005 合成库：写入一笔流水后升级
    legacy_db = tmp_path / "legacy0005.db"
    cfg2 = AlembicConfig(ini)
    cfg2.set_main_option("sqlalchemy.url", f"sqlite:///{legacy_db}")
    alembic_command.upgrade(cfg2, "0005")
    con = sqlite3.connect(legacy_db)
    con.execute(
        "INSERT INTO refund_adjustments (category, child_id, month, before_cents, after_cents,"
        " reason, detail, operator, created_at) VALUES ('meal', 1, '2026-09', 0, 1000,"
        " '请假登记/续假调整', '请假段 LS-0001', '林老师', '2026-12-26 10:00:00')"
    )
    con.commit()
    con.close()
    alembic_command.upgrade(cfg2, "head")
    con = sqlite3.connect(legacy_db)
    row = con.execute(
        "SELECT category, month, before_cents, after_cents, rule_basis FROM refund_adjustments"
    ).fetchone()
    con.close()
    assert row[:4] == ("meal", "2026-09", 0, 1000)  # 既有流水原值保留
    assert row[4] == ""  # 旧行规则依据为空（不编造）


# ── S1 撤销后重登病假：corrected 行不得跳过 ──

def test_s1_revoke_then_reregister_sick_reopens_row(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    seg = _seg(client, "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "误登，撤销", "operator": "林老师"})
    assert r.status_code == 200

    # 重新登记 9/25 全天病假，再确认当天
    r = client.post("/api/leaves", json={
        "child_id": ch["K03"], "start": DAY, "end": DAY,
        "scope": "full", "leave_type": "sick", "reason": "身体不适", "receiver": "林老师"})
    assert r.status_code == 200, r.text
    new_code = r.json()["code"]
    _confirm_day(client)

    day = client.get(f"/api/attendance/day?date={DAY}").json()
    bing = next(r2 for r2 in day["rows"] if r2["child_code"] == "K03")
    assert (bing["am"], bing["pm"]) == ("sick", "sick")

    sick = _sick_rows(client)
    rows_k03 = [r2 for r2 in sick["rows"] if r2["child_code"] == "K03"]
    # 保留原行（不重复生成），重新关联有效段并跟进
    assert len(rows_k03) == 1
    assert rows_k03[0]["status"] == "tracking"
    assert rows_k03[0]["segment_code"] == new_code
    # 11 号：乙、丙共 2 人 3 个半天时段，待联系含丙
    assert (sick["stats"]["children"], sick["stats"]["half_sessions"]) == (2, 3)
    pending = [c["child_code"] for c in sick["stats"]["pending_contact_children"]]
    assert "K03" in pending and "K02" in pending
    # 原历史（更正痕迹）保留：撤下后重开，联系人历史为空但行保留
    assert rows_k03[0]["id"] == next(
        r2["id"] for r2 in client.get("/api/sickness?month=2026-09").json()["rows"]
        if r2["child_code"] == "K03")


# ── S2 已返园行撤销时正确撤下 ──

def test_s2_returned_rows_also_removed_on_revoke(client):
    client.post("/api/demo/reset")
    sick = _sick_rows(client)
    fu = next(r2 for r2 in sick["rows"] if r2["child_code"] == "K03")
    # 先联系一次（保留历史）
    r = client.post(f"/api/sickness/{fu['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙家长（演示）",
        "medical_status": "yes", "condition": "已好转", "submission_id": "s2-1"})
    assert r.status_code == 200
    # 确认病缺事件已返园
    r = client.post(f"/api/sickness/event/{fu['event_id']}/return", json={})
    assert r.status_code == 200
    assert any(r2["status"] == "returned" for r2 in _sick_rows(client)["rows"] if r2["child_code"] == "K03")

    # 再撤销 LS-0005
    seg = _seg(client, "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "误登，撤销", "operator": "林老师"})
    assert r.status_code == 200
    # 丙两时段恢复出勤
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    bing = next(r2 for r2 in day["rows"] if r2["child_code"] == "K03")
    assert (bing["am"], bing["pm"]) == ("present", "present")
    # 已返园行也撤下：11 号只余乙 1 人 1 个时段
    sick = _sick_rows(client)
    assert [r2["child_code"] for r2 in sick["rows"] if r2["status"] != "corrected"] == ["K02"]
    assert (sick["stats"]["children"], sick["stats"]["half_sessions"]) == (1, 1)
    k03_rows = [r2 for r2 in sick["rows"] if r2["child_code"] == "K03"]
    assert k03_rows and k03_rows[0]["status"] == "corrected"
    # 历史联系仍可查
    contacts = client.get(f"/api/sickness/{k03_rows[0]['id']}/contacts").json()["rows"]
    assert contacts and contacts[0]["outcome"] == "connected"


# ── S3 已确认的未来日期病假：撤假/改假别全量重算 ──

def test_s3_future_sick_confirm_then_revoke(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    # 甲预登 10/9 全天病假：尚未确认不派待办
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "预病假", "receiver": "林老师"})
    assert r.status_code == 200
    assert client.get("/api/sickness?month=2026-10").json()["rows"] == []

    # 确认当天（晚于聚焦日 9/25，不得跳过）
    r = client.post("/api/attendance/confirm", json={"date": "2026-10-09", "operator": "林老师"})
    assert r.status_code == 200
    day = client.get("/api/attendance/day?date=2026-10-09").json()
    jia = next(r2 for r2 in day["rows"] if r2["child_code"] == "K01")
    assert (jia["am"], jia["pm"]) == ("sick", "sick")
    assert any(r2["child_code"] == "K01"
              for r2 in client.get("/api/sickness?month=2026-10").json()["rows"])

    # 撤假：考勤恢复全天出勤，11 号 10 月数据和待办均无该病缺
    seg = next(s for s in _segments(client, "2026-10") if s["child_id"] == ch["K01"])
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "误登，撤销", "operator": "林老师"})
    assert r.status_code == 200
    day = client.get("/api/attendance/day?date=2026-10-09").json()
    jia = next(r2 for r2 in day["rows"] if r2["child_code"] == "K01")
    assert (jia["am"], jia["pm"]) == ("present", "present")
    # 11 号表（reports/11 不列已更正行）10 月无该病缺
    assert client.get("/api/reports/11?month=2026-10").json()["rows"] == []
    # 病缺模块保留更正痕迹，但不再是跟进待办
    rows_k01 = [r2 for r2 in client.get("/api/sickness?month=2026-10").json()["rows"]
                if r2["child_code"] == "K01"]
    assert rows_k01 and rows_k01[0]["status"] == "corrected"
    stats = client.get("/api/sickness?month=2026-10").json()["stats"]
    assert all(c["child_code"] != "K01" for c in stats["pending_contact_children"])


def test_s3_future_sick_change_type_roundtrip(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "预病假", "receiver": "林老师"})
    client.post("/api/attendance/confirm", json={"date": "2026-10-09", "operator": "林老师"})
    seg = next(s for s in _segments(client, "2026-10") if s["child_id"] == ch["K01"])

    # 改事假：考勤同步、病缺撤下
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "实为事假", "operator": "林老师"})
    assert r.status_code == 200
    day = client.get("/api/attendance/day?date=2026-10-09").json()
    jia = next(r2 for r2 in day["rows"] if r2["child_code"] == "K01")
    assert (jia["am"], jia["pm"]) == ("personal", "personal")
    assert client.get("/api/reports/11?month=2026-10").json()["rows"] == []

    # 再改回病假：行重开，进入跟进
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "sick", "reason": "复核实为病假", "operator": "林老师"})
    assert r.status_code == 200
    rows = client.get("/api/reports/11?month=2026-10").json()["rows"]
    assert len(rows) == 1 and rows[0]["child_code"] == "K01" and rows[0]["status"] == "tracking"
