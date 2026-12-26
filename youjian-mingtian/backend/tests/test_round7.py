"""第七轮修复回归：02 越界返园与改假别归并、04 发生日有效班籍、05 病缺事件重算。

对应复审报告 02、04、05 组。各用例独立重置演示数据；默认聚焦 2026-09-25，
除特别说明外先维持初始草稿状态（07 号 16 人次、08 号 160 元、10 号 5 张）。
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

BACKEND_DIR = Path(__file__).resolve().parents[1]
DAY = "2026-09-25"
MONTH = "2026-09"

# 基线数字（初始草稿）：07 人次 / 08 伙食费（分）/ 10 假条张数
BASE_07 = 16
BASE_MEAL = 16000
BASE_NOTES = 5


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _child_row(client, code):
    return next(c for c in client.get("/api/children").json()["rows"] if c["code"] == code)


def _segments(client, month=MONTH):
    return client.get(f"/api/leaves?month={month}").json()["rows"]


def _seg(client, code, month=MONTH):
    return next(s for s in _segments(client, month) if s["code"] == code)


def _stat07(client, month=MONTH):
    data = client.get(f"/api/reports/07?month={month}").json()
    return {"rows": len(data["rows"]), "total_count": data["total_count"]}


def _meal_cents(client, month=MONTH):
    return client.get(f"/api/refunds?month={month}").json()["meal"]["total_cents"]


def _adjustments(client, month=MONTH):
    return client.get(f"/api/refunds?month={month}").json()["adjustments"]


def _notes(client, month=MONTH):
    return client.get(f"/api/reports/10?month={month}").json()["notes"]


def _sick(client, month=MONTH):
    return client.get(f"/api/sickness?month={month}").json()


def _sick_rows_of(client, code, month=MONTH):
    return [r for r in _sick(client, month)["rows"] if r["child_code"] == code]


def _day_counts(client, d):
    return client.get(f"/api/attendance/day?date={d}").json()["counts"]


# ── 02 越界返园：日期必须在有效请假工作日内 ──

def test_early_return_out_of_range_rejected_and_data_unchanged(client):
    """丁 LS-0003（9/7-9/24）填 9/1、9/26、休园日 9/12、空值、非法格式均 400，全量不变。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    for bad, why in [("2026-09-01", "早于开始"), ("2026-09-26", "晚于结束"),
                     ("2026-09-12", "段内非工作日"), ("", "空值"), ("bad-date", "非法格式")]:
        r = client.post(f"/api/leaves/{seg['id']}/correct", json={
            "action": "early_return", "date": bad, "reason": "误填返园日期",
        })
        assert r.status_code == 400, (bad, why, r.status_code)

    seg2 = _seg(client, "LS-0003")
    assert (seg2["start_date"], seg2["end_date"], seg2["content_version"]) == ("2026-09-07", "2026-09-24", 1)
    assert _stat07(client) == {"rows": 3, "total_count": BASE_07}
    assert _meal_cents(client) == BASE_MEAL
    assert len(_notes(client)) == BASE_NOTES
    assert _adjustments(client) == []
    # 考勤不变：9/23、9/24 仍是丁的事假
    day = client.get("/api/attendance/day?date=2026-09-23").json()
    ding = next(r for r in day["rows"] if r["child_code"] == "K04")
    assert (ding["am"], ding["pm"]) == ("personal", "personal")


def test_legal_corrections_keep_history(client):
    """合法提前返园、恢复中间日出勤（拆段）、撤销各自保留历史与审计。"""
    # 提前返园 9/23：段收窄为 9/7-9/22，9/23 起出勤，版本 +1
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "early_return", "date": "2026-09-23", "reason": "家长提前返园",
    })
    assert r.status_code == 200
    after = _seg(client, "LS-0003")
    assert (after["start_date"], after["end_date"]) == ("2026-09-07", "2026-09-22")
    assert after["content_version"] == 2 and after["active"] is True
    day = client.get("/api/attendance/day?date=2026-09-23").json()
    ding = next(r2 for r2 in day["rows"] if r2["child_code"] == "K04")
    assert (ding["am"], ding["pm"]) == ("present", "present")

    # 恢复中间日 9/15：剩余拆为两段，9/15 出勤
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "restore_days", "dates": ["2026-09-15"], "reason": "当日实际到园",
    })
    assert r.status_code == 200
    assert r.json()["new_segments"] == ["LS-0006"]
    seg_a, seg_b = _seg(client, "LS-0003"), _seg(client, "LS-0006")
    assert (seg_a["start_date"], seg_a["end_date"]) == ("2026-09-07", "2026-09-14")
    assert (seg_b["start_date"], seg_b["end_date"]) == ("2026-09-16", "2026-09-24")
    day = client.get("/api/attendance/day?date=2026-09-15").json()
    ding = next(r2 for r2 in day["rows"] if r2["child_code"] == "K04")
    assert (ding["am"], ding["pm"]) == ("present", "present")

    # 撤销：段失效，出勤恢复，历史与审计保留
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "家长取消请假",
    })
    assert r.status_code == 200 and r.json()["active"] is False
    day = client.get("/api/attendance/day?date=2026-09-07").json()
    ding = next(r2 for r2 in day["rows"] if r2["child_code"] == "K04")
    assert (ding["am"], ding["pm"]) == ("present", "present")


def test_change_type_same_scope_merges_first_time(client):
    """丁 9/25 病假改成与前段相同的全天事假：第一次更正即归并，5 张、17 人次、170 元。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": DAY, "end": DAY, "scope": "full",
        "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 200
    seg = _seg(client, "LS-0006")

    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "家长说明实为事假",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["changed"] is True
    assert data["code"] == "LS-0003"
    assert data["merged_into"] == ["LS-0006"]  # 9/25 段并入 LS-0003
    assert "归并" in data["merge_note"]

    main = _seg(client, "LS-0003")
    assert (main["start_date"], main["end_date"]) == ("2026-09-07", DAY)
    merged = _seg(client, "LS-0006")
    assert merged["active"] is False and merged["merged_into"] == "LS-0003"
    assert _stat07(client)["total_count"] == 17
    assert _meal_cents(client) == 17000
    assert len(_notes(client)) == BASE_NOTES

    # 重提相同内容不再变化（重复登记同日同事别：幂等归并，不换版本、不加流水）
    version_before = _seg(client, "LS-0003")["content_version"]
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": DAY, "end": DAY, "scope": "full",
        "leave_type": "personal", "reason": "回乡探亲", "receiver": "林老师",
    })
    assert r.status_code == 200
    assert _stat07(client)["total_count"] == 17
    assert _meal_cents(client) == 17000
    assert len(_notes(client)) == BASE_NOTES
    assert _seg(client, "LS-0003")["content_version"] == version_before


def test_change_type_scope_mismatch_not_merged_with_reason(client):
    """不归并的情况必须说明依据（时段不同/无相邻同假别段），且不重复核算。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    # 甲 9/23 上午事假 + 9/24 全天病假
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-09-23", "end": "2026-09-23", "scope": "am",
        "leave_type": "personal", "reason": "家中有事", "receiver": "林老师",
    })
    assert r.status_code == 200
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-09-24", "end": "2026-09-24", "scope": "full",
        "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    assert r.status_code == 200
    seg = _seg(client, "LS-0007")

    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "核实为事假",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["merged_into"] == []
    assert "时段" in data["merge_note"]  # 上午段与全天段时段不同，不能归并
    # 各自独立核算：07 仍 16、160 元（半天段不计入整天退费口径）
    assert _stat07(client)["total_count"] == BASE_07
    assert _meal_cents(client) == BASE_MEAL

    # 无相邻同假别段：丙 LS-0005 改事假（LS-0002 相隔较远）
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "核实为事假",
    })
    data = r.json()
    assert data["merged_into"] == []
    assert "相邻" in data["merge_note"]


# ── 04 发生日有效班籍 ──

def _update_child(client, code, **overrides):
    row = _child_row(client, code)
    payload = {k: row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date", "status",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid",
        "insurance_status", "refund_account_verified", "note",
    )}
    payload.update(overrides)
    r = client.put(f"/api/children/{row['id']}", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def test_left_child_with_exit_date_history_kept(client):
    """丙 9/26 起离园（带生效日期）：9/2 应到 4、全天缺 1，9 月应到 76 人日不变。"""
    client.post("/api/demo/reset")
    _update_child(client, "K03", status="left", exit_date="2026-09-26")

    counts = _day_counts(client, "2026-09-02")
    assert (counts["expected"], counts["full_absent"]) == (4, 1)

    month = client.get(f"/api/attendance/month?month={MONTH}").json()
    expected_sum = sum(d["counts"]["expected"] for d in month["days"] if d["is_workday"])
    assert expected_sum == 76

    # 06 至 10 号表仍可读取，且丙的历史假段保留
    for code in ("06", "07", "08", "09", "10"):
        r = client.get(f"/api/reports/{code}?month={MONTH}")
        assert r.status_code == 200, code
    assert {s["child_code"] for s in client.get(f"/api/reports/07?month={MONTH}").json()["rows"]} \
        >= {"K03", "K04"}

    # 丁续假到 10/8 仍能成功
    seg = _seg(client, "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/extend", json={"end_date": "2026-10-08"})
    assert r.status_code == 200


def test_left_without_exit_date_keeps_history_and_flags_pending(client):
    """旧库缺离园日期：历史按既有记录保留并提示待核；新请假被拒。"""
    client.post("/api/demo/reset")
    _update_child(client, "K03", status="left", exit_date="")

    counts = _day_counts(client, "2026-09-02")
    assert (counts["expected"], counts["full_absent"]) == (4, 1)
    month = client.get(f"/api/attendance/month?month={MONTH}").json()
    expected_sum = sum(d["counts"]["expected"] for d in month["days"] if d["is_workday"])
    assert expected_sum == 76
    # 待核提示
    day = client.get("/api/attendance/day?date=2026-09-02").json()
    pending_codes = [p["child_code"] for p in day.get("roster_pending_children", [])]
    assert "K03" in pending_codes
    month_pending = [p["child_code"] for p in month.get("roster_pending_children", [])]
    assert "K03" in month_pending

    # 班籍待核的离园幼儿不能继续登记请假
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K03"], "start": "2026-10-12", "end": "2026-10-13",
        "scope": "full", "leave_type": "personal", "reason": "离园后再记（应拒绝）",
    })
    assert r.status_code == 400
    assert "待核" in r.json()["detail"]


def test_new_child_not_retroactive_pre_enroll_leave_rejected(client):
    """戊 9/25 入园：不计此前已确认日；9/21-24 请假被拒，不产生 30 元退费。"""
    client.post("/api/demo/reset")
    r = client.post("/api/children", json={
        "code": "K05", "name": "幼儿戊", "gender": "男", "enroll_date": DAY,
        "status": "active", "payment_status": "paid", "guardian_name": "戊监护（演示）",
        "guardian_phone_alias": "alias-wu-05", "payer_name": "戊缴费人（演示）",
        "cardholder_alias": "戊持卡人（演示）", "afterschool_enrolled": False,
        "afterschool_paid": False, "insurance_status": "registered",
        "refund_account_verified": "verified",
    })
    assert r.status_code == 200
    ch = _children(client)
    assert "K05" in ch

    counts = _day_counts(client, "2026-09-02")
    assert counts["expected"] == 4  # 不把戊计入已确认日
    day_rows = client.get("/api/attendance/day?date=2026-09-02").json()["rows"]
    assert all(row["child_code"] != "K05" for row in day_rows)
    month = client.get(f"/api/attendance/month?month={MONTH}").json()
    expected_sum = sum(d["counts"]["expected"] for d in month["days"] if d["is_workday"])
    # 此前已确认日不变（76），戊入园当日 9/25 计 1 人日 → 77
    assert expected_sum == 77
    day25 = client.get(f"/api/attendance/day?date={DAY}").json()
    assert day25["counts"]["expected"] == 5

    r = client.post("/api/leaves", json={
        "child_id": ch["K05"], "start": "2026-09-21", "end": "2026-09-24",
        "scope": "full", "leave_type": "personal", "reason": "入园前请假（应拒绝）",
    })
    assert r.status_code == 400
    assert "入园" in r.json()["detail"]
    # 不产生 30 元退费：07/08/10 与流水均不变
    assert _stat07(client)["total_count"] == BASE_07
    assert _meal_cents(client) == BASE_MEAL
    assert len(_notes(client)) == BASE_NOTES
    assert _adjustments(client) == []


def test_transfer_child_after_exit_date_excluded(client):
    """丙转班（生效 9/25）：生效日起不计应到；此前历史保留。"""
    client.post("/api/demo/reset")
    _update_child(client, "K03", status="transferred", exit_date="2026-09-25")
    assert _day_counts(client, "2026-09-02")["expected"] == 4
    assert _day_counts(client, "2026-09-02")["full_absent"] == 1
    # 9/25 起丙不计入应到
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    assert all(row["child_code"] != "K03" for row in day["rows"])
    assert day["counts"]["expected"] == 3


def test_migration_exit_date_empty_and_legacy_upgrade(tmp_path):
    """迁移 0005：空库可升级；含历史的旧虚构库升级后数据保留。"""
    ini = str(BACKEND_DIR / "alembic.ini")

    # 空库直接升到 head
    empty_db = tmp_path / "empty.db"
    cfg = AlembicConfig(ini)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{empty_db}")
    alembic_command.upgrade(cfg, "head")
    con = sqlite3.connect(empty_db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(children)")]
    con.close()
    assert "exit_date" in cols
    ver = AlembicConfig(ini)
    ver.set_main_option("sqlalchemy.url", f"sqlite:///{empty_db}")
    # head 即最新版本

    # 旧库：先升到 0004，写入历史数据，再升级 head
    legacy_db = tmp_path / "legacy.db"
    cfg2 = AlembicConfig(ini)
    cfg2.set_main_option("sqlalchemy.url", f"sqlite:///{legacy_db}")
    alembic_command.upgrade(cfg2, "0004")
    con = sqlite3.connect(legacy_db)
    con.execute(
        "INSERT INTO children (code, name, gender, classroom_id, enroll_date, status,"
        " guardian_name, guardian_phone_alias, payer_name, cardholder_alias,"
        " payment_status, afterschool_enrolled, afterschool_paid, insurance_status,"
        " refund_account_verified, note)"
        " VALUES ('K03', '幼儿丙', '男', 1, '2024-09-01', 'left', '监护', 'alias',"
        " '缴费人', '持卡人', 'paid', 0, 0, 'registered', 'verified', '')"
    )
    con.commit()
    con.close()
    alembic_command.upgrade(cfg2, "head")
    con = sqlite3.connect(legacy_db)
    cols = [r[1] for r in con.execute("PRAGMA table_info(children)")]
    row = con.execute("SELECT code, name, status, exit_date FROM children WHERE code='K03'").fetchone()
    con.close()
    assert "exit_date" in cols
    assert row == ("K03", "幼儿丙", "left", None)  # 旧数据不编造生效日期


# ── 05 病缺事件按实际缺勤与返园边界重算 ──

def test_restore_middle_day_splits_followup_event(client):
    """甲 9/23-25 病假、23 日已接通、恢复 24 日出勤：25 日指向新段新事件，待联系 3 人。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-09-23", "end": DAY, "scope": "full",
        "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    assert r.status_code == 200
    assert r.json()["code"] == "LS-0006"
    rows = _sick_rows_of(client, "K01")
    assert len(rows) == 3 and len({row["event_id"] for row in rows}) == 1

    # 23 日接通
    fu23 = next(row for row in rows if row["date"] == "2026-09-23")
    client.post(f"/api/sickness/{fu23['id']}/contact", json={
        "outcome": "connected", "teacher": "林老师", "parent_name": "甲家长（演示）",
        "medical_status": "yes", "condition": "已就医",
    })

    # 恢复 24 日出勤（拆段）
    seg = _seg(client, "LS-0006")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "restore_days", "dates": ["2026-09-24"], "reason": "24 日实际到园",
    })
    assert r.status_code == 200
    assert r.json()["new_segments"] == ["LS-0007"]

    rows = _sick_rows_of(client, "K01")
    by_date = {row["date"]: row for row in rows}
    # 9/24 更正为出勤：行保留为“已更正”，不删除历史
    assert set(by_date) == {"2026-09-23", "2026-09-24", DAY}
    assert by_date["2026-09-24"]["status"] == "corrected"
    # 23 日原联系保留
    assert by_date["2026-09-23"]["contact_count"] == 1
    # 25 日指向新段、新事件、未联系、跟进中
    assert by_date[DAY]["segment_code"] == "LS-0007"
    assert by_date[DAY]["event_id"] != by_date["2026-09-23"]["event_id"]
    assert by_date[DAY]["contact_count"] == 0
    assert by_date[DAY]["connected"] is False
    assert by_date[DAY]["status"] == "tracking"
    # 24 日考勤恢复出勤
    day = client.get("/api/attendance/day?date=2026-09-24").json()
    jia = next(row for row in day["rows"] if row["child_code"] == "K01")
    assert (jia["am"], jia["pm"]) == ("present", "present")
    # 待联系：甲 + 乙丙 = 3 人
    pending = [c["child_code"] for c in _sick(client)["stats"]["pending_contact_children"]]
    assert sorted(pending) == ["K01", "K02", "K03"]


def test_change_type_back_to_sick_reopens_followup(client):
    """丙 LS-0005 病改事再改回病：考勤与 11 号均为 2 人、3 时段。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "核实为事假",
    })
    assert r.status_code == 200
    assert _sick(client)["stats"]["children"] == 1  # 只余乙

    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "sick", "reason": "家长出示病假证明",
    })
    assert r.status_code == 200
    # 考勤：9/25 丙全天病缺
    day = client.get(f"/api/attendance/day?date={DAY}").json()
    bing = next(row for row in day["rows"] if row["child_code"] == "K03")
    assert (bing["am"], bing["pm"]) == ("sick", "sick")
    assert day["counts"]["sick"] == 2
    # 11 号表：2 人 3 时段
    data = _sick(client)
    assert data["stats"]["children"] == 2
    assert data["stats"]["half_sessions"] == 3
    assert data["stats"]["pending_contact_count"] == 2  # 丙重新待联系
    rep11 = client.get(f"/api/reports/11?month={MONTH}").json()
    assert len(rep11["rows"]) == 2 and rep11["stats"]["half_sessions"] == 3


def test_returned_then_change_type_no_residual_sick_row(client):
    """先确认返园再改事假：不残留错误病缺行（行标更正，统计只余乙）。"""
    client.post("/api/demo/reset")
    fu = _sick_rows_of(client, "K03")[0]
    r = client.post(f"/api/sickness/event/{fu['event_id']}/return", json={})
    assert r.status_code == 200
    assert _sick_rows_of(client, "K03")[0]["status"] == "returned"

    seg = _seg(client, "LS-0005")
    r = client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "核实为事假",
    })
    assert r.status_code == 200
    row = _sick_rows_of(client, "K03")[0]
    assert row["status"] == "corrected"  # 不残留 returned 病缺行
    assert _sick(client)["stats"]["children"] == 1
    assert _sick(client)["stats"]["half_sessions"] == 1
    rep11 = client.get(f"/api/reports/11?month={MONTH}").json()
    assert all(row2["child_code"] != "K03" for row2 in rep11["rows"])


def test_confirm_day_creates_followup_for_no_application_sick(client):
    """甲 10/9 无申请病缺登记并确认当天：进入跟进且不生成假条。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/attendance/exception", json={
        "child_id": ch["K01"], "date": "2026-10-09", "scope": "full",
        "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    assert r.status_code == 200
    assert r.json()["segment_code"] == ""  # 无申请依据，不建假段
    # 确认前不生成跟进（10/9 晚于聚焦日）
    assert _sick_rows_of(client, "K01", month="2026-10") == []

    r = client.post("/api/attendance/confirm", json={"date": "2026-10-09"})
    assert r.status_code == 200
    rows = _sick_rows_of(client, "K01", month="2026-10")
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-10-09"
    assert rows[0]["status"] == "tracking"
    assert rows[0]["segment_code"] == ""  # 无申请依据
    # 不生成假条：10 月 0 张、9 月 5 张不变
    assert _notes(client, month="2026-10") == []
    assert len(_notes(client, month=MONTH)) == BASE_NOTES
    assert _stat07(client)["total_count"] == BASE_07
    assert _meal_cents(client) == BASE_MEAL


def test_future_leave_only_no_pending_followup(client):
    """仅预登未来请假：不派病缺待办。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-10-12", "end": "2026-10-13",
        "scope": "full", "leave_type": "sick", "reason": "预约就诊（虚构）",
    })
    assert r.status_code == 200
    assert _sick_rows_of(client, "K01", month="2026-10") == []
    assert _sick(client)["stats"]["pending_contact_count"] == 2  # 仍为乙丙
    overview = client.get("/api/overview").json()
    assert overview["todos"]["pending_contact_count"] == 2


# ── 例 4（复审 05 组补充）：重复半天、重叠拒绝 ──

def test_duplicate_half_and_overlap_rejected(client):
    """乙重复下午仍为 LS-0004；丁重叠病事假被拒；07/08/10 不变。"""
    client.post("/api/demo/reset")
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K02"], "start": DAY, "end": DAY, "scope": "pm",
        "leave_type": "sick", "reason": "身体不适", "receiver": "林老师",
    })
    assert r.status_code == 200
    assert r.json()["code"] == "LS-0004"
    data = _sick(client)
    assert (data["stats"]["children"], data["stats"]["half_sessions"]) == (2, 3)

    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": "2026-09-23", "end": "2026-09-24",
        "scope": "full", "leave_type": "sick", "reason": "重叠病假（应拒绝）",
    })
    assert r.status_code == 400
    assert _stat07(client)["total_count"] == BASE_07
    assert _meal_cents(client) == BASE_MEAL
    assert len(_notes(client)) == BASE_NOTES
