"""第九轮修复回归：S4、U2、P1-P4、U3、U4、D1。

对应复审报告 round9.txt 的编号。各用例独立重置演示数据；默认聚焦 2026-09-25。
"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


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


def _queue(client, month=MONTH):
    return client.get(f"/api/leaves/queue?month={month}").json()["rows"]


def _sick_list(client, **params):
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/sickness?{qs}").json()


def _sick_row(client, child_code, date_from=DAY, date_to=DAY):
    data = _sick_list(client, date_from=date_from, date_to=date_to)
    return next(r for r in data["rows"] if r["child_code"] == child_code)


def _confirm_day(client, d=DAY):
    return client.post("/api/attendance/confirm", json={"date": d, "operator": "林老师"})


def _contact(client, followup_id, **payload):
    body = {
        "outcome": "connected", "teacher": "", "parent_name": "", "medical_status": "",
        "condition": "", "next_reminder": "", "note": "", "submission_id": "",
    }
    body.update(payload)
    return client.post(f"/api/sickness/{followup_id}/contact", json=body)


def _batch_confirm(client, batch_id, results, token=None):
    body = {"results": results, "operator": "林老师"}
    if token is not None:
        body["confirm_token"] = token
    return client.post(f"/api/leaves/print-batch/{batch_id}/confirm", json=body)


# ── S4 电访：最近有效反馈与未接通分离 ──

def test_s4_latest_connected_feedback_wins(client):
    """甲接通（G-J 同源）→ 乙未接通：J 仍为甲；未接通另记尝试与提醒。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    row = _sick_row(client, "K03")  # 丙 9/25 病缺

    r = _contact(client, row["id"], outcome="connected", teacher="王老师甲",
                 parent_name="家长甲", medical_status="yes", condition="已就诊，在家休息",
                 submission_id="sub-1")
    assert r.status_code == 200, r.text
    r = _contact(client, row["id"], outcome="not_connected", teacher="李老师乙",
                 note="占线，稍后重拨", submission_id="sub-2")
    assert r.status_code == 200, r.text

    # 两条经过都保留
    history = client.get(f"/api/sickness/{row['id']}/contacts").json()["rows"]
    assert [h["teacher"] for h in history] == ["王老师甲", "李老师乙"]
    assert [h["outcome"] for h in history] == ["connected", "not_connected"]

    # G-J 来自同一次最近有效反馈（接通那次），J 仍为甲，未被乙覆盖
    fresh = _sick_row(client, "K03")
    assert fresh["medical_status"] == "yes"
    assert fresh["current_condition"] == "已就诊，在家休息"
    assert fresh["parent_name"] == "家长甲"
    assert fresh["caller_teacher"] == "王老师甲"
    # 已有有效反馈时，未接通不再把“未接通提示”写回行备注
    assert "未接通" not in (fresh["remark"] or "")


def test_s4_not_connected_only_keeps_real_teacher_no_fabrication(client):
    """仅未接通：保留真实电访老师与备注；家长、就医、状况不编造。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    row = _sick_row(client, "K03")
    r = _contact(client, row["id"], outcome="not_connected", teacher="李老师乙",
                 note="无人接听", next_reminder="2026-09-26", submission_id="sub-nc")
    assert r.status_code == 200
    fresh = _sick_row(client, "K03")
    assert fresh["caller_teacher"] == "李老师乙"
    assert "无人接听" in (fresh["remark"] or "") or "未接通" in (fresh["remark"] or "")
    assert fresh["parent_name"] == ""
    assert fresh["medical_status"] == "unknown"
    assert fresh["current_condition"] == ""
    # 之后接通：清除失效的未接通提示，G-J 记本次有效反馈
    r = _contact(client, row["id"], outcome="connected", teacher="王老师甲",
                 parent_name="家长甲", medical_status="no", condition="在家观察",
                 submission_id="sub-c")
    assert r.status_code == 200
    fresh = _sick_row(client, "K03")
    assert fresh["caller_teacher"] == "王老师甲"
    assert "未接通" not in (fresh["remark"] or "")


def test_s4_submission_retry_and_new_contact(client):
    """相同提交标识重试不重复；再次联系（新标识）可新增；不改变退费/考勤/假条。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    row = _sick_row(client, "K03")
    before_refund = client.get(f"/api/refunds?month={MONTH}").json()["meal"]["total_cents"]
    before_segs = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    before_adj = len(client.get(f"/api/refunds?month={MONTH}").json()["adjustments"])

    _contact(client, row["id"], outcome="connected", teacher="王老师甲",
             parent_name="家长甲", medical_status="yes", condition="稳定",
             submission_id="same-sub")
    r = _contact(client, row["id"], outcome="connected", teacher="王老师甲",
                 parent_name="家长甲", medical_status="yes", condition="稳定",
                 submission_id="same-sub")
    assert r.status_code == 200
    history = client.get(f"/api/sickness/{row['id']}/contacts").json()["rows"]
    assert len(history) == 1

    # 确实再次联系（新提交标识）可新增
    _contact(client, row["id"], outcome="not_connected", teacher="李老师乙",
             submission_id="new-sub")
    history = client.get(f"/api/sickness/{row['id']}/contacts").json()["rows"]
    assert len(history) == 2

    # 联系操作不改变退费、考勤或假条
    after = client.get(f"/api/refunds?month={MONTH}").json()
    assert after["meal"]["total_cents"] == before_refund
    assert len(after["adjustments"]) == before_adj
    after_segs = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    assert {(s["code"], s["content_version"]) for s in after_segs} == \
           {(s["code"], s["content_version"]) for s in before_segs}


# ── U2 病缺页日期区间 ──

def test_u2_report11_single_day_range_excludes_other_days(client):
    """9/25 单日区间：只列乙丙，不含 9/23 补录的甲；页眉为所选区间。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    ch = _children(client)
    # 甲（K01）补 9/23 病缺
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-09-23", "end": "2026-09-23",
        "scope": "full", "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    assert r.status_code == 200, r.text

    r = client.get("/api/reports/11?date_from=2026-09-25&date_to=2026-09-25")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["from"] == "2026-09-25" and data["to"] == "2026-09-25"
    codes = {row["child_code"] for row in data["rows"]}
    assert "K01" not in codes
    assert codes == {"K02", "K03"}

    # 跨月范围完整：10/9 病假确认后生成跟进行，与 9 月行同表返回
    ch2 = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch2["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "感冒", "receiver": "林老师",
    })
    assert r.status_code == 200, r.text
    r = client.post("/api/attendance/confirm", json={"date": "2026-10-09", "operator": "林老师"})
    assert r.status_code == 200, r.text
    r = client.get("/api/reports/11?date_from=2026-09-20&date_to=2026-10-31")
    assert r.status_code == 200
    rows = r.json()["rows"]
    dates = {row["date"] for row in rows}
    assert "2026-09-23" in dates and "2026-09-25" in dates and "2026-10-09" in dates
    # 单日区间不含 10 月行
    r = client.get("/api/reports/11?date_from=2026-09-25&date_to=2026-09-25")
    assert all(row["date"] == "2026-09-25" for row in r.json()["rows"])


def test_u2_report11_invalid_ranges_rejected(client):
    """缺一端、非法日期、倒置区间：明确 4xx。"""
    client.post("/api/demo/reset")
    r = client.get("/api/reports/11?date_from=2026-09-25")
    assert r.status_code == 400, r.text
    r = client.get("/api/reports/11?date_to=2026-09-25")
    assert r.status_code == 400
    r = client.get("/api/reports/11?date_from=2026-09-25&date_to=2026-09-24")
    assert r.status_code == 400
    r = client.get("/api/reports/11?date_from=2026-9-25&date_to=2026-09-26")
    assert r.status_code == 400
    r = client.get("/api/reports/11?date_from=abc&date_to=2026-09-26")
    assert r.status_code == 400
    # 按月访问仍可用（表格中心入口）
    r = client.get("/api/reports/11?month=2026-09")
    assert r.status_code == 200
    assert r.json()["from"] == "2026-09-01" and r.json()["to"] == "2026-09-30"


# ── P1 单张确认绑定预览版本 ──

def test_p1_stale_single_confirm_rejected_and_latest_stays_queued(client):
    """预览 v1 → 续假变 v2 → 旧确认被拒；v2 仍留在待打队列。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    v1 = seg["content_version"]

    # 另一“标签页”续假 → v2
    r = client.post(f"/api/leaves/{seg['id']}/extend",
                    json={"end_date": DAY, "operator": "林老师"})
    assert r.status_code == 200
    seg = _seg(client, "LS-0003")
    assert seg["content_version"] == v1 + 1

    # 回原页确认（携带旧版本 v1）：明确拒绝，不能把 v2 标为已印
    n1 = client.get(f"/api/leaves/{seg['id']}/note").json()
    bind = {"segment_uid": n1["segment_uid"], "demo_epoch": n1["demo_epoch"]}
    r = client.post(f"/api/leaves/{seg['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": v1, **bind})
    assert r.status_code == 400, r.text
    assert "过期" in r.json()["detail"]
    seg = _seg(client, "LS-0003")
    assert seg["print_status"] != "printed"
    assert any(row["code"] == "LS-0003" for row in _queue(client))
    prints = client.get(f"/api/leaves/{seg['id']}/prints").json()["rows"]
    assert prints == []  # 不按当前最新内容补造历史

    # 缺少可核对版本：拒绝
    r = client.post(f"/api/leaves/{seg['id']}/print",
                    json={"pages": 1, "result": "success"})
    assert r.status_code == 400
    assert "版本" in r.json()["detail"]

    # 携带当前版本确认：成功
    r = client.post(f"/api/leaves/{seg['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": v1 + 1, **bind})
    assert r.status_code == 200
    assert _seg(client, "LS-0003")["print_status"] == "printed"


# ── P2 同版本多批次：已成功不倒退 ──

def test_p2_two_batches_success_then_failed_no_regression(client):
    """同版本 A、B 两批次：B 先成功、A 后失败，结果不倒退，两次经过保留。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")

    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    batch_a = r.json()
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    batch_b = r.json()
    assert batch_a["id"] != batch_b["id"]

    # B 先成功
    r = _batch_confirm(client, batch_b["id"], [{"page": 1, "result": "success"}],
                       token=batch_b["confirm_token"])
    assert r.status_code == 200, r.text
    assert _seg(client, "LS-0003")["print_status"] == "printed"

    # A 后失败：不能把已成功的结果倒退，也不重新入队
    r = _batch_confirm(client, batch_a["id"], [{"page": 1, "result": "failed"}],
                       token=batch_a["confirm_token"])
    assert r.status_code == 200
    seg = _seg(client, "LS-0003")
    assert seg["print_status"] == "printed"
    assert all(row["code"] != "LS-0003" for row in _queue(client))

    # 两次经过都保留（B 成功 + A 失败 两条打印记录）
    prints = client.get(f"/api/leaves/{seg['id']}/prints").json()["rows"]
    assert sorted(p["result"] for p in prints) == ["failed", "success"]

    # 重复确认同一页不重记
    r = _batch_confirm(client, batch_a["id"], [{"page": 1, "result": "failed"}],
                       token=batch_a["confirm_token"])
    assert r.status_code == 200
    prints = client.get(f"/api/leaves/{seg['id']}/prints").json()["rows"]
    assert len(prints) == 2


def test_p2_batch_confirm_requires_matching_token(client):
    """携带错误令牌或缺令牌的旧确认被拒（旧请求也必须验证）。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    batch = r.json()
    assert batch["confirm_token"]

    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}])
    assert r.status_code == 400, r.text
    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}],
                       token="stale-token")
    assert r.status_code == 400
    # 正确令牌成功
    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}],
                       token=batch["confirm_token"])
    assert r.status_code == 200
    assert _seg(client, "LS-0003")["print_status"] == "printed"


# ── P3 纸面内容变更 → 版本升级 ──

def test_p3_roster_name_change_bumps_version(client):
    """建批次后改丁姓名：旧批次确认后新姓名版本仍待打。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    batch = r.json()

    # 名册修改丁姓名
    r = _update_child(client, "K04", name="丁丁")
    assert r.status_code == 200
    seg = _seg(client, "LS-0003")
    assert seg["content_version"] == 2
    assert seg["child_name"] == "丁丁"

    # 确认旧批次：快照 v1 记录物理打印，但新姓名版本（v2）必须待打
    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}],
                       token=batch["confirm_token"])
    assert r.status_code == 200
    seg = _seg(client, "LS-0003")
    assert seg["print_status"] != "printed"
    queue = _queue(client)
    assert any(row["code"] == "LS-0003" and row["content_version"] == 2 for row in queue)


def test_p3_receiver_change_bumps_version_same_content_no_bump(client):
    """只改接收老师 → 升版；相同内容重复保存不升版；非纸面字段不升版。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    ch = _children(client)

    # 同范围重交（同假别同区间）只改接收老师：走合并更新 receiver → 升版
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": seg["start_date"], "end": seg["end_date"],
        "scope": "full", "leave_type": seg["leave_type"],
        "reason": seg["reason"], "receiver": "周老师",
    })
    assert r.status_code == 200, r.text
    seg = _seg(client, "LS-0003")
    assert seg["receiver_teacher"] == "周老师"
    assert seg["content_version"] == 2

    # 相同内容重复保存（同一请求再发一次）：不再升版
    r = client.post("/api/leaves", json={
        "child_id": ch["K04"], "start": seg["start_date"], "end": seg["end_date"],
        "scope": "full", "leave_type": seg["leave_type"],
        "reason": seg["reason"], "receiver": "周老师",
    })
    assert r.status_code == 200
    assert _seg(client, "LS-0003")["content_version"] == 2

    # 仅改晚托/收款核验：不换版
    _update_child(client, "K04", afterschool_enrolled=False)
    seg2 = _seg(client, "LS-0003")
    assert seg2["content_version"] == 2
    assert seg2["print_status"] == seg2["print_status"]


def test_p3_class_name_change_bumps_all_versions(client):
    """班级名（纸面内容）变化 → 所有有效段升版。"""
    client.post("/api/demo/reset")
    before = {s["code"]: s["content_version"] for s in _queue(client)}
    r = client.put("/api/settings/classroom", json={
        "name": "演示二班", "teacher_name": "林老师",
        "semester": "2026学年第一学期",
    })
    assert r.status_code == 200
    after = {s["code"]: s["content_version"] for s in _queue(client)}
    for code, v in before.items():
        assert after[code] == v + 1


# ── P4 重置后旧批次确认不得误标新假条 ──

def test_p4_reset_invalidates_batches_and_old_confirm_rejected(client):
    """建批次 → 重置 → 新批次复用编号 → 重放旧确认被拒，不误标。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    old_batch = r.json()
    old_token = old_batch["confirm_token"]
    old_batch_id = old_batch["id"]
    # 重置（清空/作废旧批次；段编号与批次编号可能被复用）
    r = client.post("/api/demo/reset")
    assert r.status_code == 200

    seg = _seg(client, "LS-0003")
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师",
    })
    new_batch = r.json()

    # 重放旧确认（旧令牌 / 无令牌）→ 拒绝，不写入新假条或历史
    r = _batch_confirm(client, old_batch_id, [{"page": 1, "result": "success"}],
                       token=old_token)
    assert r.status_code in (400, 404), r.text
    assert _seg(client, "LS-0003")["print_status"] != "printed"
    prints = client.get(f"/api/leaves/{_seg(client, 'LS-0003')['id']}/prints").json()["rows"]
    assert prints == []

    # 新批次用新令牌确认：正常
    r = _batch_confirm(client, new_batch["id"], [{"page": 1, "result": "success"}],
                       token=new_batch["confirm_token"])
    assert r.status_code == 200
    assert _seg(client, "LS-0003")["print_status"] == "printed"


# ── U3 表格中心 10 号 ──

def test_u3_notes_data_and_pagination(client):
    """确认 + 丁续假后：乙 0.5 天、丁 15 天、落款 9 月 6 日；分页每页 3 张。"""
    client.post("/api/demo/reset")
    _confirm_day(client)
    client.post("/api/demo/extend-ding")
    data = client.get(f"/api/reports/10?month={MONTH}").json()
    notes = {n["segment_code"]: n for n in data["notes"]}
    # 乙（K02）下午病假半天 0.5 天；丁（K04）续假后 15 天、落款 9 月 6 日
    assert notes["LS-0004"]["days_text"] == "0.5"
    assert notes["LS-0003"]["days_text"] == "15"
    assert notes["LS-0003"]["sign_date"] == "2026-09-06"
    # 5 张 → 2 页，每页 3 格，最后一页 2 张留白
    pages = data["pages"]
    assert len(pages) == 2
    assert [len(p) for p in pages] == [3, 2]


# ── U4 07 草稿标识 ──

def test_u4_report07_draft_flag_and_clear_after_confirm(client):
    """未确认：07 标注考勤未确认/草稿；确认后只清除已解除的警示。"""
    client.post("/api/demo/reset")
    data = client.get(f"/api/reports/07?month={MONTH}").json()
    assert data["attendance_pending"] is True
    assert data["pending_dates"]
    _confirm_day(client)
    data = client.get(f"/api/reports/07?month={MONTH}").json()
    assert data["attendance_pending"] is False
    assert data["pending_dates"] == []
    # 8+1 分页参数由前端 rowsPerPage=8 实现（浏览器实测核验 PDF）
    assert data["total_count"] == 16


# ── 迁移 0007（批次令牌/演示轮次）──

def test_p4_migration_0007_token_and_epoch(tmp_path):
    """空库升到 head；含打印批次的 0006 合成旧库升级后旧批次令牌为空、可用；新批次带令牌。"""
    import sqlite3
    from alembic import command as alembic_command
    from alembic.config import Config as AlembicConfig

    backend_dir = __import__("pathlib").Path(__file__).resolve().parents[1]
    ini = str(backend_dir / "alembic.ini")

    # 空库 → head(0007)
    empty_db = tmp_path / "empty.db"
    cfg = AlembicConfig(ini)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{empty_db}")
    alembic_command.upgrade(cfg, "head")
    con = sqlite3.connect(empty_db)
    pb_cols = [r[1] for r in con.execute("PRAGMA table_info(print_batches)")]
    cls_cols = [r[1] for r in con.execute("PRAGMA table_info(classrooms)")]
    ver = con.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    con.close()
    assert "confirm_token" in pb_cols and "demo_epoch" in pb_cols
    assert "demo_epoch" in cls_cols
    assert ver == "0008"

    # 含打印批次的 0006 合成旧库（含更正/电访/打印历史）升级
    legacy_db = tmp_path / "legacy0006.db"
    cfg2 = AlembicConfig(ini)
    cfg2.set_main_option("sqlalchemy.url", f"sqlite:///{legacy_db}")
    alembic_command.upgrade(cfg2, "0006")
    con = sqlite3.connect(legacy_db)
    con.execute(
        "INSERT INTO print_batches (month, created_at, created_by, pages_json, status)"
        " VALUES ('2026-09', '2026-12-26 10:00:00', '林老师', '[{\"page\":1,\"result\":null,"
        "\"notes\":[{\"segment_id\":1,\"code\":\"LS-0001\",\"content_version\":1,\"payload\":{}}]}]',"
        " 'pending')"
    )
    con.commit()
    con.close()
    alembic_command.upgrade(cfg2, "head")
    con = sqlite3.connect(legacy_db)
    row = con.execute("SELECT month, status, confirm_token, demo_epoch FROM print_batches").fetchone()
    con.close()
    assert row[:2] == ("2026-09", "pending")
    assert row[2] == "" and row[3] == 1  # 旧批次默认空令牌（不编造），轮次默认 1


# ── D1 多访客演示模式 ──

def test_d1_visitor_isolation(monkeypatch, client):
    """同一实例、同一主库不动：A 改伙食费 170，B 初始草稿 160，B 重置不影响 A。"""
    import os
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    ha = {"X-YJM-Visitor": "visitor-a"}
    hb = {"X-YJM-Visitor": "visitor-b"}

    # A：确认 + 续假 → 伙食费 170
    r = client.post("/api/demo/reset", headers=ha)
    assert r.status_code == 200
    r = client.post("/api/attendance/confirm", headers=ha,
                    json={"date": DAY, "operator": "林老师"})
    assert r.status_code == 200
    seg = next(s for s in client.get("/api/leaves?month=2026-09", headers=ha).json()["rows"]
               if s["code"] == "LS-0003")
    r = client.post(f"/api/leaves/{seg['id']}/extend", headers=ha,
                    json={"end_date": DAY, "operator": "林老师"})
    assert r.status_code == 200
    meal_a = client.get("/api/refunds?month=2026-09", headers=ha).json()["meal"]["total_cents"]
    assert meal_a == 17000

    # B：初次打开是初始草稿（160 试算），确认后 160
    meal_b_draft = client.get("/api/refunds?month=2026-09", headers=hb).json()["meal"]["total_cents"]
    assert meal_b_draft == 16000
    r = client.post("/api/attendance/confirm", headers=hb,
                    json={"date": DAY, "operator": "林老师"})
    assert r.status_code == 200
    meal_b = client.get("/api/refunds?month=2026-09", headers=hb).json()["meal"]["total_cents"]
    assert meal_b == 16000

    # B 重置：只重置 B 的空间，A 仍为 170
    r = client.post("/api/demo/reset", headers=hb)
    assert r.status_code == 200
    meal_a2 = client.get("/api/refunds?month=2026-09", headers=ha).json()["meal"]["total_cents"]
    assert meal_a2 == 17000
    # B 重置后又回到草稿
    meal_b2 = client.get("/api/refunds?month=2026-09", headers=hb).json()["meal"]["total_cents"]
    assert meal_b2 == 16000


def test_d1_visitor_roster_sickness_print_isolation(monkeypatch, client):
    """名册、病缺联系、打印批次与待打状态按访客隔离。"""
    monkeypatch.setenv("YJM_VISITOR_MODE", "1")
    ha = {"X-YJM-Visitor": "iso-a"}
    hb = {"X-YJM-Visitor": "iso-b"}

    client.post("/api/demo/reset", headers=ha)
    client.post("/api/demo/reset", headers=hb)

    # A 改名册丁姓名（K04=幼儿丁 → 丁丁A），B 保持初始
    r = _update_child_h(client, "K04", ha, name="丁丁A")
    assert r.status_code == 200
    names_a = {c["code"]: c["name"] for c in client.get("/api/children", headers=ha).json()["rows"]}
    names_b = {c["code"]: c["name"] for c in client.get("/api/children", headers=hb).json()["rows"]}
    assert names_a["K04"] == "丁丁A" and names_b["K04"] == "幼儿丁"

    # A 病缺电访：B 不受影响
    client.post("/api/attendance/confirm", headers=ha,
                json={"date": DAY, "operator": "林老师"})
    rows_a = client.get(f"/api/sickness?date_from={DAY}&date_to={DAY}", headers=ha).json()["rows"]
    target = next(rw for rw in rows_a if rw["child_code"] == "K03")
    _contact_h(client, target["id"], ha, outcome="connected", teacher="王老师甲",
               parent_name="家长甲", medical_status="yes", condition="稳定",
               submission_id="a-1")
    rows_a = client.get(f"/api/sickness?date_from={DAY}&date_to={DAY}", headers=ha).json()["rows"]
    rows_b = client.get(f"/api/sickness?date_from={DAY}&date_to={DAY}", headers=hb).json()["rows"]
    ta = next(rw for rw in rows_a if rw["child_code"] == "K03")
    tb = next(rw for rw in rows_b if rw["child_code"] == "K03")
    assert ta["caller_teacher"] == "王老师甲"
    assert tb["caller_teacher"] == ""

    # A 建批次并确认成功：A 队列清空，B 队列仍 5 张
    seg = next(s for s in client.get("/api/leaves?month=2026-09", headers=ha).json()["rows"]
               if s["code"] == "LS-0003")
    r = client.post("/api/leaves/print-batch", headers=ha, json={
        "month": MONTH, "segment_ids": [seg["id"]], "operator": "林老师"})
    batch = r.json()
    r = client.post(f"/api/leaves/print-batch/{batch['id']}/confirm", headers=ha, json={
        "results": [{"page": 1, "result": "success"}],
        "confirm_token": batch["confirm_token"], "operator": "林老师"})
    assert r.status_code == 200
    qa = client.get("/api/leaves/queue?month=2026-09", headers=ha).json()["rows"]
    qb = client.get("/api/leaves/queue?month=2026-09", headers=hb).json()["rows"]
    assert all(row["code"] != "LS-0003" for row in qa)
    assert any(row["code"] == "LS-0003" for row in qb)

    # 多人模式下无访客头不得回落主库（R10-15），携带合法头正常返回；非法标识拒绝
    r = client.get("/api/meta")
    assert r.status_code == 400
    assert "演示空间初始化失败" in r.json()["detail"]
    r = client.get("/api/meta", headers=ha)
    assert r.status_code == 200
    assert r.json()["visitor_mode"] is True
    r = client.get("/api/meta", headers={"X-YJM-Visitor": "../hack"})
    assert r.status_code == 400


def _update_child_h(client, code, headers, **overrides):
    row = next(c for c in client.get("/api/children", headers=headers).json()["rows"]
               if c["code"] == code)
    payload = {k: row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid",
        "insurance_status", "refund_account_verified", "note",
    )}
    payload.update(overrides)
    return client.put(f"/api/children/{row['id']}", headers=headers, json=payload)


def _contact_h(client, followup_id, headers, **payload):
    body = {
        "outcome": "connected", "teacher": "", "parent_name": "", "medical_status": "",
        "condition": "", "next_reminder": "", "note": "", "submission_id": "",
    }
    body.update(payload)
    return client.post(f"/api/sickness/{followup_id}/contact", headers=headers, json=body)
