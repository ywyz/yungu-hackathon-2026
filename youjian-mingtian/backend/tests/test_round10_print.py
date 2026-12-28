"""第十轮修复回归：单张身份绑定、纸面换版、批量分页一致与并发确认防重（R10-07~R10-10）。"""
from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from unittest.mock import patch

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from app.classroom import repositories as repo
from app.classroom.models import CalendarDay, PrintBatch, PrintRecord
from app.classroom.rules import calendar_rules as cal
from app.classroom.services import leave_service

DAY = "2026-09-25"
MONTH = "2026-09"


def _single_post(client, seg_id: int, body: dict):
    """schemas 补齐 segment_uid/demo_epoch 后走 HTTP 路由；主线程补齐前的并行窗口直接调用同一 service。"""
    from types import SimpleNamespace

    from app.classroom.schemas.requests import PrintConfirmIn
    if "segment_uid" in PrintConfirmIn.model_fields and "demo_epoch" in PrintConfirmIn.model_fields:
        return client.post(f"/api/leaves/{seg_id}/print", json=body)

    from app.classroom.db import SessionLocal
    from app.classroom.services.errors import BizError

    with SessionLocal() as db:
        try:
            res = leave_service.confirm_print(
                db, seg_id, body.get("pages", 1), body.get("result", "success"),
                body.get("operator") or "林老师", body.get("note", ""),
                content_version=body.get("content_version"),
                segment_uid=body.get("segment_uid"), demo_epoch=body.get("demo_epoch"),
            )
            db.commit()
            return SimpleNamespace(status_code=200, text=json.dumps(res, ensure_ascii=False),
                                   json=lambda: res)
        except BizError as e:
            db.rollback()
            payload = {"detail": e.message}
            return SimpleNamespace(status_code=400, text=json.dumps(payload, ensure_ascii=False),
                                   json=lambda: payload)


def _children(client) -> dict[str, int]:
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _seg(client, code: str, month: str = MONTH) -> dict:
    rows = client.get(f"/api/leaves?month={month}").json()["rows"]
    return next(s for s in rows if s["code"] == code)


def _note(client, seg_id: int) -> dict:
    return client.get(f"/api/leaves/{seg_id}/note").json()


def _queue(client, month: str = MONTH) -> list[dict]:
    return client.get(f"/api/leaves/queue?month={month}").json()["rows"]


def _single_body(note: dict, result: str = "success", **extra) -> dict:
    body = {
        "pages": 1,
        "result": result,
        "content_version": note["content_version"],
    }
    if "segment_uid" in note:
        body["segment_uid"] = note["segment_uid"]
    if "demo_epoch" in note:
        body["demo_epoch"] = note["demo_epoch"]
    body.update(extra)
    return body


def _batch_confirm(client, batch: dict, results: list[dict]):
    return client.post(
        f"/api/leaves/print-batch/{batch['id']}/confirm",
        json={"results": results, "confirm_token": batch["confirm_token"], "operator": "林老师"},
    )


def _add_leave(client, child_code: str = "K01", start: str = "2026-09-23",
               scope: str = "full", reason: str = "家中有事", receiver: str = "林老师",
               leave_type: str = "personal"):
    payload = {
        "child_id": _children(client)[child_code], "start": start, "end": start,
        "scope": scope, "leave_type": leave_type, "reason": reason, "receiver": receiver,
    }
    return client.post("/api/leaves", json=payload)


# ── R10-07 单张确认绑定可靠身份 / 轮次 / 有效假段 ──


def test_r10_07_single_confirm_rejects_reset_replay_and_missing_binding(fresh_client):
    client = fresh_client
    r = _add_leave(client, reason="旧单")
    assert r.status_code == 200
    old_id = r.json()["id"]
    assert (old_id, r.json()["code"]) == (6, "LS-0006")
    old_note = _note(client, old_id)
    assert old_note["segment_uid"] and old_note["demo_epoch"]

    client.post("/api/demo/reset")
    r = _add_leave(client, reason="新单")
    new_id = r.json()["id"]
    assert new_id == old_id
    new_note = _note(client, new_id)
    assert new_note["reason"] == "新单"
    assert new_note["segment_uid"] != old_note["segment_uid"]
    assert new_note["demo_epoch"] != old_note["demo_epoch"]

    # 重置前旧请求（完整旧绑定 / 旧 uid + 新轮次 / 新 uid + 旧轮次）一律 400
    for body in (
        _single_body(old_note),
        _single_body(new_note, segment_uid=old_note["segment_uid"]),
        _single_body(old_note, demo_epoch=new_note["demo_epoch"]),
        _single_body(new_note, segment_uid="non-existent-uid"),
    ):
        resp = _single_post(client, new_id, body)
        assert resp.status_code == 400, (body, resp.text)

    # 旧式缺 segment_uid / demo_epoch / content_version 的请求均拒绝
    for body in (
        {"pages": 1, "result": "success", "content_version": 1, "demo_epoch": new_note["demo_epoch"]},
        {"pages": 1, "result": "success", "content_version": 1, "segment_uid": new_note["segment_uid"]},
        {"pages": 1, "result": "success", "segment_uid": new_note["segment_uid"],
         "demo_epoch": new_note["demo_epoch"]},
    ):
        resp = _single_post(client, new_id, body)
        assert resp.status_code == 400, (body, resp.text)

    fresh = _note(client, new_id)
    assert fresh["print_status"] == "unprinted"
    assert fresh["print_history"] == []

    # 正确绑定的新请求正常成功；同版本重复成功确认仍拒绝
    ok = _single_post(client, new_id, _single_body(new_note))
    assert ok.status_code == 200, ok.text
    assert _note(client, new_id)["print_status"] == "printed"
    dup = _single_post(client, new_id, _single_body(new_note))
    assert dup.status_code == 400
    assert len(_note(client, new_id)["print_history"]) == 1


def test_r10_07_single_confirm_rejects_revoked_merged_and_unprintable(fresh_client):
    client = fresh_client
    # 撤销后旧确认不得成功
    s3 = _seg(client, "LS-0003")
    n3 = _note(client, s3["id"])
    client.post(f"/api/leaves/{s3['id']}/correct", json={"action": "revoke", "reason": "误登记"})
    resp = _single_post(client, s3["id"], _single_body(n3))
    assert resp.status_code == 400
    after3 = _seg(client, "LS-0003")
    assert after3["active"] is False and after3["print_status"] != "printed"
    assert _note(client, s3["id"])["print_history"] == []

    # 被合并失效段旧确认不得成功
    assert _add_leave(client, "K01", "2026-09-21", reason="请假A").status_code == 200
    assert _add_leave(client, "K01", "2026-09-24", reason="请假B").status_code == 200
    first, second = _seg(client, "LS-0006"), _seg(client, "LS-0007")
    assert first["code"] == "LS-0006" and second["code"] == "LS-0007"
    second_note = _note(client, second["id"])
    # 补登 9/21~9/24 区间把两段桥接合并，较早段保留、后段并入
    bridge = client.post("/api/leaves", json={
        "child_id": _children(client)["K01"], "start": "2026-09-21", "end": "2026-09-24",
        "scope": "full", "leave_type": "personal", "reason": "请假A", "receiver": "林老师",
    })
    assert bridge.status_code == 200, bridge.text
    merged = next(s for s in client.get("/api/leaves?month=2026-09").json()["rows"]
                  if s["id"] == second["id"])
    assert merged["active"] is False and merged["merged_into"]
    resp = _single_post(client, second["id"], _single_body(second_note))
    assert resp.status_code == 400
    assert _note(client, second["id"])["print_history"] == []

    # 超长原因（>50 字）当前版本也不可确认成功
    r = _add_leave(client, "K01", "2026-09-25", scope="am", reason="超" * 51)
    assert r.status_code == 200, r.text
    bad_id = r.json()["id"]
    bad_note = _note(client, bad_id)
    resp = _single_post(client, bad_id, _single_body(bad_note))
    assert resp.status_code == 400
    assert _note(client, bad_id)["print_history"] == []


def test_r10_07_single_confirm_preserves_failure_reprint_and_snapshot(fresh_client):
    client = fresh_client
    s4 = _seg(client, "LS-0004")
    n1 = _note(client, s4["id"])
    fail = _single_post(client, s4["id"], _single_body(n1, result="failed"))
    assert fail.status_code == 200, fail.text
    assert _note(client, s4["id"])["print_status"] != "printed"

    ok = _single_post(client, s4["id"], _single_body(n1, result="success"))
    assert ok.status_code == 200, ok.text
    assert _note(client, s4["id"])["print_status"] == "printed"
    assert [h["result"] for h in _note(client, s4["id"])["print_history"]] == ["failed", "success"]

    # 纸面字段变更升版后旧确认拒绝；重新预览新版本补打成功，旧历史保留
    _add_leave(client, "K02", s4["start_date"], scope="pm", reason=s4["reason"], receiver="周老师",
               leave_type="sick")
    n2 = _note(client, s4["id"])
    assert n2["content_version"] == n1["content_version"] + 1
    assert n2["teacher"] == "周老师"
    stale = _single_post(client, s4["id"], _single_body(n1))
    assert stale.status_code == 400
    ok2 = _single_post(client, s4["id"], _single_body(n2))
    assert ok2.status_code == 200
    history = _note(client, s4["id"])["print_history"]
    assert len(history) == 3 and history[-1]["content_version"] == n2["content_version"]


# ── R10-08 园历钩子与半天纸面字段换版 ──


def test_r10_08_calendar_hook_bumps_only_changed_paper_and_old_batch_snapshot(fresh_client):
    client = fresh_client
    from app.classroom.db import SessionLocal

    s3 = _seg(client, "LS-0003")
    assert _note(client, s3["id"])["days_text"] == "14"
    batch_resp = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [s3["id"]], "operator": "林老师",
    })
    assert batch_resp.status_code == 200
    batch = batch_resp.json()

    # 用 before/after 快照钩子包住园历变更（finance_service 由主线程按同一位置接入）
    with SessionLocal() as db:
        before = leave_service.capture_paper_fingerprints(db)
        cd = db.query(CalendarDay).filter(CalendarDay.date == cal.parse_date("2026-09-10")).one()
        cd.is_workday = False
        db.flush()
        bumped = leave_service.bump_changed_calendar_notes(db, before, "林老师", "园历调整")
        db.commit()
    assert bumped  # 返回受影响假条（列表或计数均可）

    n2 = _note(client, s3["id"])
    assert n2["content_version"] == 2
    assert n2["days_text"] == "13"
    assert n2["print_status"] != "printed"

    # 确认 14 天旧批次：历史保留 14 天 v1 快照，但 13 天 v2 不得标为已印
    resp = _batch_confirm(client, batch, [{"page": 1, "result": "success"}])
    assert resp.status_code == 200, resp.text
    n_after = _note(client, s3["id"])
    assert n_after["print_status"] != "printed"
    assert any(r["code"] == "LS-0003" and r["content_version"] == 2 for r in _queue(client))
    v1_prints = [h for h in n_after["print_history"] if h["content_version"] == 1]
    assert len(v1_prints) == 1

    # 无关园历变更（不在假段区间内的日期）不升版；重复设置相同园历值也不升版
    with SessionLocal() as db:
        before = leave_service.capture_paper_fingerprints(db)
        other = db.query(CalendarDay).filter(CalendarDay.date == cal.parse_date("2026-09-29")).one()
        other.is_workday = not other.is_workday
        db.flush()
        leave_service.bump_changed_calendar_notes(db, before, "林老师", "园历调整")
        db.commit()
    assert _note(client, s3["id"])["content_version"] == 2

    # 晚托/费率/账户核验等非纸面修改不升版
    ch = _children(client)
    client.post("/api/afterschool/assess", json={"child_id": ch["K04"], "month": MONTH, "count": 15})
    client.put("/api/settings/month-config?month=2026-09", json={"meal_rate_cents": 1100})
    row = next(c for c in client.get("/api/children").json()["rows"] if c["code"] == "K04")
    payload = {k: row[k] for k in row if k != "status"}
    payload["refund_account_verified"] = "verified"
    assert client.put(f"/api/children/{row['id']}", json=payload).status_code == 200
    assert _note(client, s3["id"])["content_version"] == 2


def test_r10_08_half_day_receiver_reason_and_repeat_rules(fresh_client):
    client = fresh_client
    s4 = _seg(client, "LS-0004")
    assert s4["scope"] == "pm" and s4["content_version"] == 1

    # 先打印成功再改收条老师：应保存 receiver、升版并转 reprint_needed
    n1 = _note(client, s4["id"])
    assert _single_post(client, s4["id"], _single_body(n1)).status_code == 200

    r = _add_leave(client, "K02", s4["start_date"], scope="pm", reason=s4["reason"],
                   receiver="新老师", leave_type=s4["leave_type"])
    assert r.status_code == 200
    after = _seg(client, "LS-0004")
    n2 = _note(client, s4["id"])
    assert after["receiver_teacher"] == "新老师"
    assert n2["teacher"] == "新老师"
    assert after["content_version"] == 2
    assert after["print_status"] == "reprint_needed"

    # 相同内容重复保存不升版
    _add_leave(client, "K02", s4["start_date"], scope="pm", reason=s4["reason"],
               receiver="新老师", leave_type=s4["leave_type"])
    assert _note(client, s4["id"])["content_version"] == 2

    # 只改原因同样升版并保存；再重复保存不升版
    _add_leave(client, "K02", s4["start_date"], scope="pm", reason="复诊复查",
               receiver="新老师", leave_type=s4["leave_type"])
    n3 = _note(client, s4["id"])
    assert n3["reason"] == "复诊复查" and n3["content_version"] == 3
    _add_leave(client, "K02", s4["start_date"], scope="pm", reason="复诊复查",
               receiver="新老师", leave_type=s4["leave_type"])
    assert _note(client, s4["id"])["content_version"] == 3


# ── R10-09 建批前统一过滤与固化分页清单 ──


def test_r10_09_overlong_filtered_and_fixed_pages_shared(fresh_client):
    client = fresh_client
    r = _add_leave(client, "K01", "2026-09-23", reason="超" * 60)
    bad_id = r.json()["id"]
    queue = _queue(client)
    bad_row = next(row for row in queue if row["id"] == bad_id)
    assert bad_row["valid"] is False
    assert any("过长" in p or "50" in p for p in bad_row["problems"])

    # 即便前端乱序传 segment_ids，有效条目也按队列确定顺序排每页 3 张
    ids = [row["id"] for row in reversed(queue)]
    resp = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": ids})
    assert resp.status_code == 200, resp.text
    batch = resp.json()
    excluded = batch.get("excluded", batch["skipped"])
    assert any(e["code"] == "LS-0006" for e in excluded)
    assert any(s["code"] == "LS-0006" for s in batch["skipped"])
    codes_by_page = [[n["code"] for n in p["notes"]] for p in batch["pages"]]
    assert codes_by_page == [
        ["LS-0004", "LS-0001", "LS-0002"],
        ["LS-0005", "LS-0003"],
    ], codes_by_page
    for p in batch["pages"]:
        for n in p["notes"]:
            assert n["id"] == n["segment_id"]
            assert n["content_version"] == n["payload"]["content_version"]
            assert n.get("segment_uid")

    # 确认第 1 页成功只标记实际第 1 页的 3 张；LS-0002 出队、第 2 页两张仍留队、无效条不记成功
    c = _batch_confirm(client, batch, [{"page": 1, "result": "success"}])
    assert c.status_code == 200
    applied_codes = c.json()["applied"][0]["notes"]
    assert applied_codes == ["LS-0004", "LS-0001", "LS-0002"]
    remaining = [row["code"] for row in _queue(client)]
    assert set(remaining) == {"LS-0005", "LS-0003", "LS-0006"}
    assert _note(client, bad_id)["print_history"] == []


def test_r10_09_all_invalid_or_zero_creates_no_batch(fresh_client):
    client = fresh_client
    from app.classroom.db import SessionLocal

    bad_id = _add_leave(client, "K01", "2026-09-23", reason="长" * 51).json()["id"]
    with SessionLocal() as db:
        before_count = db.query(PrintBatch).count()
    r1 = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [bad_id]})
    r2 = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": []})
    assert r1.status_code == 400 and r2.status_code == 400
    with SessionLocal() as db:
        assert db.query(PrintBatch).count() == before_count


# ── R10-10 并发确认防重、跨页并发、跨批次迟到失败不倒退 ──


def test_r10_10_concurrent_same_page_only_one_applied(fresh_client):
    client = fresh_client
    sids = [r["id"] for r in _queue(client)[:3]]
    batch = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": sids,
    }).json()
    bid = batch["id"]

    barrier = Barrier(2)
    original = repo.leaves.get_batch

    def simultaneous_read(*args, **kwargs):
        obj = original(*args, **kwargs)
        barrier.wait(timeout=10)
        return obj

    def worker(_):
        r = client.post(f"/api/leaves/print-batch/{bid}/confirm", json={
            "results": [{"page": 1, "result": "success"}],
            "confirm_token": batch["confirm_token"],
        })
        assert r.status_code == 200, r.text
        return r.json()

    with patch.object(repo.leaves, "get_batch", simultaneous_read), ThreadPoolExecutor(2) as pool:
        results = list(pool.map(worker, range(2)))

    assert sum(len(r["applied"]) for r in results) == 1
    assert all(r["status"] == "done" for r in results)
    from app.classroom.db import SessionLocal
    with SessionLocal() as db:
        count = db.query(PrintRecord).filter(PrintRecord.result == "success").count()
    assert count == 3
    for sid in sids:
        assert len(client.get(f"/api/leaves/{sid}/prints").json()["rows"]) == 1


def test_r10_10_concurrent_different_pages_both_preserved(fresh_client):
    client = fresh_client
    rows = _queue(client)
    sids = [r["id"] for r in rows]
    page1_codes = {rows[i]["code"] for i in (0, 1, 2)}
    page2_codes = {rows[i]["code"] for i in (3, 4)}
    batch = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": sids,
    }).json()
    bid = batch["id"]

    barrier = Barrier(2)
    original = repo.leaves.get_batch

    def simultaneous_read(*args, **kwargs):
        obj = original(*args, **kwargs)
        barrier.wait(timeout=10)
        return obj

    def worker(page_result):
        page, result = page_result
        r = client.post(f"/api/leaves/print-batch/{bid}/confirm", json={
            "results": [{"page": page, "result": result}],
            "confirm_token": batch["confirm_token"],
        })
        assert r.status_code == 200, r.text
        return r.json()

    with patch.object(repo.leaves, "get_batch", simultaneous_read), ThreadPoolExecutor(2) as pool:
        results = list(pool.map(worker, [(1, "success"), (2, "failed")]))

    assert sum(len(r["applied"]) for r in results) == 2
    from app.classroom.db import SessionLocal
    with SessionLocal() as db:
        stored = db.get(PrintBatch, bid)
        pages = json.loads(stored.pages_json)
        assert stored.status == "done"
    assert pages[0]["result"] == "success" and pages[1]["result"] == "failed"
    assert {r["code"] for r in _queue(client)} == page2_codes
    assert page1_codes.isdisjoint({r["code"] for r in _queue(client)})


def test_r10_10_cross_batch_late_failed_no_regression_and_page_failed_then_success(fresh_client):
    client = fresh_client
    s3 = _seg(client, "LS-0003")
    ba = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [s3["id"]]}).json()
    bb = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [s3["id"]]}).json()

    barrier = Barrier(2)
    original = repo.leaves.get_batch

    def simultaneous_read(*args, **kwargs):
        obj = original(*args, **kwargs)
        barrier.wait(timeout=10)
        return obj

    def worker(item):
        batch, result = item
        r = client.post(f"/api/leaves/print-batch/{batch['id']}/confirm", json={
            "results": [{"page": 1, "result": result}],
            "confirm_token": batch["confirm_token"],
        })
        assert r.status_code == 200, r.text
        return r.json()

    with patch.object(repo.leaves, "get_batch", simultaneous_read), ThreadPoolExecutor(2) as pool:
        out = list(pool.map(worker, [(ba, "failed"), (bb, "success")]))
    assert all(r["applied"] for r in out)
    assert _seg(client, "LS-0003")["print_status"] == "printed"
    assert all(r["code"] != "LS-0003" for r in _queue(client))
    history = client.get(f"/api/leaves/{s3['id']}/prints").json()["rows"]
    assert sorted(h["result"] for h in history) == ["failed", "success"]

    # 同一页先失败后确认成功：失败可重试不重复记，成功后不再新增
    s4 = _seg(client, "LS-0004")
    b2 = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [s4["id"]]}).json()
    f1 = _batch_confirm(client, b2, [{"page": 1, "result": "failed"}]).json()
    assert len(f1["applied"]) == 1
    f2 = _batch_confirm(client, b2, [{"page": 1, "result": "failed"}]).json()
    assert f2["applied"] == [] and len(f2["already_confirmed"]) == 1
    ok = _batch_confirm(client, b2, [{"page": 1, "result": "success"}]).json()
    assert len(ok["applied"]) == 1
    ok2 = _batch_confirm(client, b2, [{"page": 1, "result": "success"}]).json()
    assert ok2["applied"] == []
    hist4 = client.get(f"/api/leaves/{s4['id']}/prints").json()["rows"]
    assert [h["result"] for h in hist4] == ["failed", "success"]
    assert _seg(client, "LS-0004")["print_status"] == "printed"


def test_legacy_batch_without_token_cannot_confirm(fresh_client):
    client = fresh_client
    from app.classroom.db import SessionLocal

    s3 = _seg(client, "LS-0003")
    batch = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [s3["id"]],
    }).json()
    with SessionLocal() as db:
        b = db.get(PrintBatch, batch["id"])
        b.confirm_token = ""
        db.commit()
    resp = client.post(f"/api/leaves/print-batch/{batch['id']}/confirm", json={
        "results": [{"page": 1, "result": "success"}], "confirm_token": "",
    })
    assert resp.status_code == 400


# ── 0008 迁移：空库升级、0007 升级保留数据、外键检查 ──


def _insert_0007_sample(con: sqlite3.Connection) -> None:
    con.execute(
        "INSERT INTO classrooms (id, name, teacher_name, semester, school_year, demo_focus_date, demo_epoch)"
        " VALUES (1, '演示一班', '林老师', '2026学年第一学期', '2026', '2026-09-25', 3)"
    )
    con.execute(
        "INSERT INTO children (id, code, name, gender, birth_date, classroom_id, enroll_date, status,"
        " guardian_name, guardian_phone_alias, payer_name, cardholder_alias, payment_status,"
        " afterschool_enrolled, afterschool_paid, insurance_status, refund_account_verified, note)"
        " VALUES (1, 'K01', '幼儿甲', '', NULL, 1, '2026-09-01', 'active', '家长', '', '', '', 'none',"
        " 0, 0, 'none', 'unverified', '')"
    )
    for i, code in ((1, "LS-0001"), (2, "LS-0002")):
        con.execute(
            "INSERT INTO leave_segments (id, code, child_id, leave_type, reason, start_date, end_date,"
            " scope, receiver_teacher, apply_status, print_status, content_version, active, merged_into,"
            " created_at, updated_at)"
            " VALUES (?, ?, 1, 'personal', ?, '2026-09-10', '2026-09-11', 'full', '林老师', 'registered',"
            " 'unprinted', 2, 1, '', '2026-12-26 10:00:00', '2026-12-26 10:00:00')",
            (i, code, f"原因{i}"),
        )
    pages_json = json.dumps([{
        "page": 1, "result": None,
        "notes": [{"segment_id": 1, "code": "LS-0001", "content_version": 2, "payload": {"reason": "原因1"}}],
    }], ensure_ascii=False)
    con.execute(
        "INSERT INTO print_batches (id, month, created_at, created_by, pages_json, status, confirm_token, demo_epoch)"
        " VALUES (5, '2026-09', '2026-12-26 10:00:00', '林老师', ?, 'pending', 'legacy-token-abc', 3)",
        (pages_json,),
    )
    con.commit()


def test_migration_0008_empty_and_0007_upgrade_preserves_data(tmp_path):
    ini = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "alembic.ini")

    empty_db = tmp_path / "empty.db"
    cfg = AlembicConfig(ini)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{empty_db}")
    cfg.attributes["url"] = f"sqlite:///{empty_db.as_posix()}"
    alembic_command.upgrade(cfg, "head")
    con = sqlite3.connect(empty_db)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
    cols = [r[1] for r in con.execute("PRAGMA table_info(leave_segments)")]
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    assert "segment_uid" in cols
    assert "print_batch_page_confirmations" in tables
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()

    legacy_db = tmp_path / "legacy0007.db"
    cfg2 = AlembicConfig(ini)
    cfg2.set_main_option("sqlalchemy.url", f"sqlite:///{legacy_db}")
    cfg2.attributes["url"] = f"sqlite:///{legacy_db.as_posix()}"
    alembic_command.upgrade(cfg2, "0007")
    con = sqlite3.connect(legacy_db)
    _insert_0007_sample(con)
    before_segments = con.execute(
        "SELECT id, code, child_id, leave_type, reason, start_date, end_date, scope, receiver_teacher,"
        " content_version, active FROM leave_segments ORDER BY id"
    ).fetchall()
    con.close()

    alembic_command.upgrade(cfg2, "head")
    # 再执行一次 upgrade head 验证幂等
    alembic_command.upgrade(cfg2, "head")

    con = sqlite3.connect(legacy_db)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
    after_segments = con.execute(
        "SELECT id, code, child_id, leave_type, reason, start_date, end_date, scope, receiver_teacher,"
        " content_version, active FROM leave_segments ORDER BY id"
    ).fetchall()
    assert after_segments == before_segments
    uids = [r[0] for r in con.execute("SELECT segment_uid FROM leave_segments ORDER BY id")]
    assert all(uids) and len(set(uids)) == 2
    batch_row = con.execute(
        "SELECT id, month, created_by, status, confirm_token, demo_epoch FROM print_batches"
    ).fetchone()
    assert batch_row == (5, "2026-09", "林老师", "pending", "legacy-token-abc", 3)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()
