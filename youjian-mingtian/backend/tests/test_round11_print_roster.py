"""第十一轮回归：R11-06 单张/批次打印并发与严格页码；R11-08 班籍、园历、假条与病缺一致。"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

import pytest

from app.classroom import repositories as repo
from app.classroom.db import SessionLocal
from app.classroom.models import LeaveSegment, PrintBatch, PrintRecord
from app.classroom.models.leave import PrintBatchPageConfirmation

MONTH = "2026-09"
DAY = "2026-09-25"


def _seg(client, code: str) -> dict:
    return next(x for x in client.get(f"/api/leaves?month={MONTH}").json()["rows"] if x["code"] == code)


def _single_payload(client, seg_id: int) -> dict:
    n = client.get(f"/api/leaves/{seg_id}/note").json()
    return {"result": "success", "pages": 1, "segment_uid": n["segment_uid"],
            "content_version": n["content_version"], "demo_epoch": n["demo_epoch"]}


def _single_print(client, seg_id: int):
    return client.post(f"/api/leaves/{seg_id}/print", json=_single_payload(client, seg_id))


def _batch(client, ids: list[int]) -> dict:
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": ids})
    assert r.status_code == 200, r.text
    return r.json()


def _queue_codes(client) -> list[str]:
    return [x["code"] for x in client.get(f"/api/leaves/queue?month={MONTH}").json()["rows"]]


# ── R11-06 单张确认并发、批次重置代次、严格页码 ──

def test_r11_06_single_confirm_interleaved_extend_never_marks_v2_printed(fresh_client):
    client = fresh_client
    body = _single_payload(client, 3)
    entered = Event()
    release = Event()
    orig = repo.leaves.print_records_for
    called = {"n": 0}

    def pause_after_read(*args, **kwargs):
        res = orig(*args, **kwargs)
        called["n"] += 1
        if called["n"] == 1:
            entered.set()
            release.wait(timeout=6)
        return res

    def do_confirm():
        return client.post("/api/leaves/3/print", json={**body})

    with patch.object(repo.leaves, "print_records_for", pause_after_read), ThreadPoolExecutor(2) as pool:
        f1 = pool.submit(do_confirm)
        assert entered.wait(timeout=5), "未进入时序控制点（confirm 流程已改变，需更新测试停顿点）"
        # 另一请求尝试续假到 9/25；不阻塞主线程，短暂交错后放行
        f2 = pool.submit(lambda: client.post("/api/leaves/3/extend", json={"end_date": DAY}))
        release.wait(timeout=0.2)
        release.set()
        r1 = f1.result(timeout=20)
        r2 = f2.result(timeout=20)
        assert r2.status_code == 200, r2.text

    seg = _seg(client, "LS-0003")
    history = client.get("/api/leaves/3/prints").json()["rows"]
    assert not (seg["content_version"] == 2 and seg["print_status"] == "printed"
                and not any(h["content_version"] == 2 and h["result"] == "success" for h in history)), (
        "v2 被错误标为 printed 但历史只有 v1", seg, history
    )
    assert len(history) == 1
    if seg["content_version"] == 2:
        assert "LS-0003" in _queue_codes(client)


def test_r11_06_stale_v1_confirm_after_extend_rejected_and_v2_queued(fresh_client):
    client = fresh_client
    body = _single_payload(client, 3)
    r_ext = client.post("/api/leaves/3/extend", json={"end_date": DAY})
    assert r_ext.status_code == 200
    r = client.post("/api/leaves/3/print", json=body)
    assert r.status_code == 400
    seg = _seg(client, "LS-0003")
    assert seg["content_version"] == 2 and seg["print_status"] != "printed"
    assert "LS-0003" in _queue_codes(client)
    assert client.get("/api/leaves/3/prints").json()["rows"] == []


def test_r11_06_concurrent_duplicate_single_confirm_only_one_history(fresh_client):
    client = fresh_client
    body = _single_payload(client, 3)
    start = Barrier(2)

    def worker(_):
        start.wait(timeout=5)
        return client.post("/api/leaves/3/print", json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(worker, range(2)))
    assert codes.count(200) == 1 and codes.count(400) == 1, codes
    with SessionLocal() as db:
        n = db.query(PrintRecord).filter(PrintRecord.segment_id == 3, PrintRecord.result == "success").count()
    assert n == 1


def test_r11_06_batch_confirm_paused_before_claim_cannot_touch_reset_new_batch(fresh_client):
    client = fresh_client
    s3 = _seg(client, "LS-0003")
    old_batch = _batch(client, [s3["id"]])

    paused, resume = Event(), Event()
    orig = repo.leaves.claim_page_confirmation

    def controlled(*args, **kwargs):
        paused.set()
        resume.wait(timeout=10)
        return orig(*args, **kwargs)

    def old_confirm():
        return client.post(f"/api/leaves/print-batch/{old_batch['id']}/confirm", json={
            "confirm_token": old_batch["confirm_token"],
            "results": [{"page": 1, "result": "success"}],
        })

    with patch.object(repo.leaves, "claim_page_confirmation", controlled), ThreadPoolExecutor(1) as pool:
        fut = pool.submit(old_confirm)
        assert paused.wait(timeout=5), "未到达 claim_page_confirmation 控制点"
        assert client.post("/api/demo/reset").status_code == 200
        s4 = _seg(client, "LS-0004")
        new_batch = _batch(client, [s4["id"]])
        resume.set()
        old_res = fut.result(timeout=15)

    assert old_res.status_code == 400, (old_res.status_code, old_res.text)
    new_info = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    s4_now = next(x for x in new_info if x["code"] == "LS-0004")
    assert s4_now["print_status"] == "unprinted"
    assert "LS-0004" in _queue_codes(client)
    assert client.get(f"/api/leaves/{s4['id']}/prints").json()["rows"] == []
    with SessionLocal() as db:
        b = db.get(PrintBatch, new_batch["id"])
        pages = json.loads(b.pages_json)
        assert all(p["result"] is None for p in pages) and b.status == "pending"
        claims = db.query(PrintBatchPageConfirmation).filter(
            PrintBatchPageConfirmation.batch_id == new_batch["id"]
        ).count()
        assert claims == 0, "失败回滚不得在新批次下残留认领行"


@pytest.mark.parametrize("bad_page", [1.9, 1.0, True, False, "1", 0, -1, 999, None])
def test_r11_06_batch_page_strict_integer_and_bounds(fresh_client, bad_page):
    client = fresh_client
    b = _batch(client, [_seg(client, "LS-0003")["id"]])
    r = client.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"],
        "results": [{"page": bad_page, "result": "success"}],
    })
    assert 400 <= r.status_code < 500, (bad_page, r.status_code, r.text)
    with SessionLocal() as db:
        bdb = db.get(PrintBatch, b["id"])
        assert all(p["result"] is None for p in json.loads(bdb.pages_json))
        assert db.query(PrintRecord).count() == 0
        assert db.query(PrintBatchPageConfirmation).count() == 0


@pytest.mark.parametrize("items", [
    [{"page": 1, "result": "success"}, {"page": 1.9, "result": "success"}],
    [{"page": True, "result": "failed"}, {"page": 1, "result": "success"}],
    [{"page": 1, "result": "success"}, {"page": 99, "result": "success"}],
])
def test_r11_06_mixed_valid_invalid_pages_reject_entire_request(fresh_client, items):
    client = fresh_client
    b = _batch(client, [_seg(client, "LS-0003")["id"]])
    r = client.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"], "results": items,
    })
    assert 400 <= r.status_code < 500
    with SessionLocal() as db:
        bdb = db.get(PrintBatch, b["id"])
        assert all(p["result"] is None for p in json.loads(bdb.pages_json))
        assert db.query(PrintRecord).count() == 0
        assert db.query(PrintBatchPageConfirmation).count() == 0


def test_r11_06_legal_failed_reprint_and_old_version_snapshot_still_work(fresh_client):
    client = fresh_client
    b = _batch(client, [_seg(client, "LS-0003")["id"]])
    r1 = client.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"], "results": [{"page": 1, "result": "failed"}],
    })
    assert r1.status_code == 200 and len(r1.json()["applied"]) == 1
    r2 = client.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"], "results": [{"page": 1, "result": "success"}],
    })
    assert r2.status_code == 200 and len(r2.json()["applied"]) == 1
    hist = client.get(f"/api/leaves/{_seg(client, 'LS-0003')['id']}/prints").json()["rows"]
    assert [h["result"] for h in hist] == ["failed", "success"]


# ── R11-08 有效班籍 + 实际工作日统一口径 ──

def _child_put(client, code: str, **kw):
    row = next(x for x in client.get("/api/children").json()["rows"] if x["code"] == code)
    payload = {k: row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date", "exit_date", "status",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid", "insurance_status",
        "refund_account_verified", "note",
    )}
    payload.update(kw)
    return client.put(f"/api/children/{row['id']}", json=payload)


def test_r11_08_draft_exit_day_excluded_from_10_queue_single_batch_and_overview(fresh_client):
    client = fresh_client
    r = _child_put(client, "K03", status="left", exit_date=DAY)
    assert r.status_code == 200, r.text

    ten = client.get(f"/api/reports/10?month={MONTH}").json()
    ten_codes = [n["segment_code"] for n in ten["notes"]]
    assert "LS-0005" not in ten_codes, ten_codes
    assert "LS-0005" not in _queue_codes(client)
    seg5 = _seg(client, "LS-0005")
    assert seg5["active"] is True, "历史假条记录必须保留，不得删除或撤销"
    assert seg5["working_days_count"] == 0

    before_batch_count = len(client.get(f"/api/leaves?month={MONTH}").json()["rows"])
    rb = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [seg5["id"]]})
    assert rb.status_code == 400, rb.text
    rs = _single_print(client, seg5["id"])
    assert rs.status_code == 400, rs.text
    assert client.get(f"/api/leaves/{seg5['id']}/prints").json()["rows"] == []

    ov = client.get("/api/overview", params={"date": "2026-09-24"}).json()
    assert ov["todos"]["notes_to_print"] == len(_queue_codes(client)), "首页待打印数应与有效队列一致"
    assert before_batch_count > 0


def test_r11_08_cross_day_leave_keeps_only_effective_enrolled_workdays(fresh_client):
    client = fresh_client
    # K03 原 LS-0005 为 9/25 单日；新建 9/23-9/25 段会与 9/23-24 原段合并，因此直接用恢复原 LS-0005 所在段测试：
    # 把 LS-0001（K03 原段）延展场景另用独立新幼儿段不便，这里验证 LS-0005 跨日覆盖：新建 9/25-9/28 段在离园 9/26 下保留有效日
    # 离园生效日取 9/26 且未确认 9/25 以外无草稿冲突：先撤销原 LS-0005 再建 9/24-9/25 跨日段，设 9/25 离园
    assert client.post("/api/leaves/5/correct", json={"action": "revoke", "reason": "测试跨日"}).status_code == 200
    r = client.post("/api/leaves", json={
        "child_id": 3, "start": "2026-09-24", "end": "2026-09-25", "scope": "full",
        "leave_type": "personal", "reason": "跨日测试", "receiver": "林老师",
    })
    assert r.status_code == 200, r.text
    new_id = r.json()["id"]
    rp = _child_put(client, "K03", status="left", exit_date=DAY)
    assert rp.status_code == 200, rp.text

    seg = _seg(client, _seg_by_id(client, new_id)["code"])
    assert seg["working_days"] == ["2026-09-24"], seg["working_days"]
    ten = next(n for n in client.get(f"/api/reports/10?month={MONTH}").json()["notes"] if n["segment_code"] == seg["code"])
    assert ten["days_count"] == 1 and ten["days_text"] == "1", ten
    assert "2026-09-25" in seg["start_date"] + seg["end_date"]  # 原存储区间未改


def _seg_by_id(client, sid: int) -> dict:
    return next(x for x in client.get(f"/api/leaves?month={MONTH}").json()["rows"] if x["id"] == sid)


def test_r11_08_closed_day_after_confirm_consistent_and_restore_workday(fresh_client):
    client = fresh_client
    assert client.post("/api/attendance/confirm", json={"date": DAY}).status_code == 200
    assert client.put("/api/settings/calendar-day", json={"date": DAY, "is_workday": False}).status_code == 200

    day = client.get(f"/api/attendance/day?date={DAY}").json()
    assert day["counts"]["expected"] == 0 and day["counts"]["sick"] == 0
    r11_day = client.get(f"/api/reports/11?date_from={DAY}&date_to={DAY}").json()
    assert r11_day["rows"] == [], r11_day["rows"]
    assert r11_day["stats"]["children"] == 0 and r11_day["stats"]["half_sessions"] == 0
    assert r11_day["stats"]["pending_contact_count"] == 0
    sick_view = client.get(f"/api/sickness?date_from={DAY}&date_to={DAY}").json()
    assert all(not r["in_formal_report"] for r in sick_view["rows"])

    seg5 = _seg(client, "LS-0005")
    assert _single_print(client, seg5["id"]).status_code == 400
    rb = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [seg5["id"]]})
    assert rb.status_code == 400
    assert "LS-0005" not in _queue_codes(client)

    # 恢复工作日：统计与队列恢复一致，历史考勤确认/联系记录未删除
    assert client.put("/api/settings/calendar-day", json={"date": DAY, "is_workday": True}).status_code == 200
    assert client.get(f"/api/attendance/day?date={DAY}").json()["counts"]["sick"] > 0
    assert len(client.get(f"/api/reports/11?date_from={DAY}&date_to={DAY}").json()["rows"]) >= 2
    seg5_after = _seg(client, "LS-0005")
    assert seg5_after["content_version"] > seg5["content_version"]  # 闭园与恢复纸面均真实换版
    assert _single_print(client, seg5_after["id"]).status_code == 200


def test_r11_08_exit_on_later_nonworkday_keeps_prior_day_leave_and_transfer_rule(fresh_client):
    client = fresh_client
    # 第七轮规则：离园生效日 9/26 时 9/25 仍有效，LS-0005 保留在 10 与队列
    r = _child_put(client, "K03", status="left", exit_date="2026-09-26")
    assert r.status_code == 200
    assert "LS-0005" in _queue_codes(client)
    ten_codes = [n["segment_code"] for n in client.get(f"/api/reports/10?month={MONTH}").json()["notes"]]
    assert "LS-0005" in ten_codes
