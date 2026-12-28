"""第十二轮回归：R12-05 班籍变化假条换版、R12-06 批次重置确认与打印入口后端一致性。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

from sqlalchemy import select

from app.classroom.db import SessionLocal
from app.classroom.models import LeaveSegment, PrintRecord
from app.classroom.models.leave import PrintBatchPageConfirmation
from app.classroom import repositories as leaves_repo

MONTH = "2026-09"
B, D = "2026-09-24", "2026-09-25"


def _note(c, i):
    r = c.get(f"/api/leaves/{i}/note")
    assert r.status_code == 200, r.text
    return r.json()


def _single(c, i, n):
    return c.post(f"/api/leaves/{i}/print", json={
        k: n[k] for k in ("content_version", "demo_epoch", "segment_uid")
    }).status_code


def _batch(c, i):
    r = c.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [i]})
    assert r.status_code == 200, r.text
    return r.json()


def _apply_batch(c, b):
    return c.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"],
        "results": [{"page": p["page"], "result": "success"} for p in b["pages"]],
    }).status_code


def _compact(n):
    return [n["content_version"], n["range_text"], n["days_count"], n["print_status"]]


def _edit(c, k, **changes):
    row = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == k)
    r = c.put(f"/api/children/{k}", json=row | changes)
    assert r.status_code == 200, r.text


def _new_ks_leave(c):
    assert c.post(f"/api/leaves/5/correct", json={"action": "revoke", "reason": "test"}).status_code == 200
    r = c.post("/api/leaves", json={
        "child_id": 3, "start": B, "end": D, "scope": "full",
        "leave_type": "personal", "reason": "TEST-OLD", "receiver": "Tester",
    })
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ── R12-05 班籍变化后假条内容改变但未换版 ──


def test_r12_05_single_preview_before_exit_change_bumps_version_and_rejects_old(fresh_client):
    c = fresh_client
    i = _new_ks_leave(c)
    n = _note(c, i)
    assert n["days_count"] == 2 and n["print_status"] == "unprinted"
    _edit(c, 3, status="left", exit_date=D)
    new = _note(c, i)
    assert new["content_version"] > n["content_version"], f"有效纸面变化必须升版：{new}"
    assert new["days_count"] == 1
    # 日期范围与有效天数一致：只剩 9/24 有效，不得仍写 9/24 至 9/25 区间配 1 天
    assert new["range_text"] == "9月24日", new["range_text"]
    assert _single(c, i, n) == 400, "旧 V1 单张确认不得确认新纸面"
    final = _note(c, i)
    assert final["content_version"] == new["content_version"] and final["print_status"] != "printed"
    # 新 V2 正常确认成功
    assert _single(c, i, new) == 200
    assert _note(c, i)["print_status"] == "printed"


def test_r12_05_batch_created_before_exit_change_keeps_old_snapshot_not_new_status(fresh_client):
    c = fresh_client
    i = _new_ks_leave(c)
    n = _note(c, i)
    b = _batch(c, i)
    _edit(c, 3, status="left", exit_date=D)
    new = _note(c, i)
    assert new["content_version"] > n["content_version"] and new["days_count"] == 1
    code = _apply_batch(c, b)
    assert code in (200, 400), code
    after = _note(c, i)
    assert after["print_status"] != "printed", "旧批次不得把新 V2 标为已打印"
    # 批次若写入物理历史，只能保存旧纸面快照（content_version=1、旧 2 天快照）
    for p in c.get(f"/api/leaves/{i}/prints").json()["rows"]:
        assert p["content_version"] == 1
    with SessionLocal() as s:
        recs = s.query(PrintRecord).filter(PrintRecord.segment_id == i).all()
        for r in recs:
            assert '"days_count": 2' in r.content_json or '"days_count":2' in r.content_json
    # 新 V2 不在错误已印状态：因当前只剩 1 有效日且未印，队列或单张确认逻辑一致
    q_codes = [r["code"] for r in c.get(f"/api/leaves/queue?month={MONTH}").json()["rows"]]
    if new["print_status"] != "printed":
        assert after["print_status"] in ("unprinted", "reprint_needed")


def test_r12_05_already_printed_enters_reprint_and_old_single_confirm_rejected(fresh_client):
    c = fresh_client
    i = _new_ks_leave(c)
    n = _note(c, i)
    assert _single(c, i, n) == 200
    assert _note(c, i)["print_status"] == "printed"
    _edit(c, 3, status="left", exit_date=D)
    new = _note(c, i)
    assert new["content_version"] > n["content_version"]
    assert new["print_status"] == "reprint_needed", "已印假条内容变化后应进入补打状态"
    assert _single(c, i, n) == 400
    assert _note(c, i)["print_status"] == "reprint_needed"


def test_r12_05_invalidated_then_restored_can_print_normally(fresh_client):
    c = fresh_client
    original = c.get("/api/children").json()["rows"][2]
    assert original["code"] == "K03"
    b = _batch(c, 5)
    _edit(c, 3, status="left", exit_date=D)
    # 0 有效工作日时不得进入有效待打队列，也不输出可确认有效假条
    assert "LS-0005" not in [r["code"] for r in c.get(f"/api/leaves/queue?month={MONTH}").json()["rows"]]
    assert all(n["segment_code"] != "LS-0005" for n in c.get(f"/api/reports/10?month={MONTH}").json()["notes"])
    old_http = _apply_batch(c, b)
    assert old_http in (200, 400)
    _edit(c, 3, **{k: original[k] for k in original if k != "id"})
    # 恢复班籍后重新进入待打队列，单张确认可正常成功（不能误报“该版本已确认成功”）
    assert "LS-0005" in [r["code"] for r in c.get(f"/api/leaves/queue?month={MONTH}").json()["rows"]]
    assert _single(c, 5, _note(c, 5)) == 200
    assert _note(c, 5)["print_status"] == "printed"


def test_r12_05_unchanged_save_and_combined_name_roster_single_bump(fresh_client):
    c = fresh_client
    i = _new_ks_leave(c)
    v0 = _note(c, i)["content_version"]
    # 未变化内容重复保存两次均不升版
    row = next(x for x in c.get("/api/children").json()["rows"] if x["id"] == 3)
    assert c.put(f"/api/children/3", json=row).status_code == 200
    assert c.put(f"/api/children/3", json=row).status_code == 200
    assert _note(c, i)["content_version"] == v0
    # 同时修改姓名与班籍：同一次有效纸面变化只升版一次
    _edit(c, 3, name="丙新名", status="left", exit_date=D)
    n1 = _note(c, i)
    assert n1["content_version"] == v0 + 1, f"姓名+班籍同次变化只应升 1 版：{v0} -> {n1['content_version']}"
    assert n1["child_name"] == "丙新名"
    # 历史版本打印记录仍保留
    assert _single(c, i, n1) == 200
    _edit(c, 3, name="丙再改")
    assert len(_note(c, i)["print_history"]) == 1


# ── R12-06 批次重置异常与并发批次一致性 ──


def test_r12_06_reset_without_replacement_batch_confirm_4xx_zero_writes(fresh_client):
    c = fresh_client
    b = _batch(c, 3)
    from app.classroom import services
    # 按 Codex replay.py 的停顿点：在 claim_page_confirmation 执行前暂停，重置且不建新批次
    from app.classroom.repositories import leaves as leaves_repo_mod

    hit, release = Event(), Event()
    fn = leaves_repo_mod.claim_page_confirmation

    def pause(*a, **kw):
        if not hit.is_set():
            hit.set()
            release.wait(8)
        return fn(*a, **kw)

    with patch.object(leaves_repo_mod, "claim_page_confirmation", pause), ThreadPoolExecutor(2) as pool:
        f = pool.submit(lambda: _apply_batch(c, b))
        assert hit.wait(5), "未到达 claim 停顿点"
        reset_code = c.post("/api/demo/reset").status_code
        release.set()
        old_code = f.result(timeout=30)
    assert reset_code == 200
    assert 400 <= old_code < 500, f"重置无新批次时旧批次确认应 4xx 而非 {old_code}"

    with SessionLocal() as s:
        claims = s.execute(select(PrintBatchPageConfirmation)).scalars().all()
        assert claims == [], f"失败旧确认不得残留页认领记录：{claims}"
        assert s.query(PrintRecord).count() == 0


def test_r12_06_reset_with_same_id_new_batch_and_concurrent_page_confirms(fresh_client):
    c = fresh_client
    b_old = _batch(c, 3)
    assert c.post("/api/demo/reset").status_code == 200
    b_new = _batch(c, 4)
    # 旧令牌确认新批次（即便 batch id 复用）必须 4xx，新批次零写入
    old_code = c.post(f"/api/leaves/print-batch/{b_new['id']}/confirm", json={
        "confirm_token": b_old["confirm_token"], "results": [{"page": 1, "result": "success"}],
    }).status_code
    assert 400 <= old_code < 500
    assert c.get(f"/api/leaves/{b_new['pages'][0]['notes'][0]['segment_id']}/note").json()["print_status"] != "printed"

    # 同页并发确认：只有 1 次应用成功历史
    b1 = _batch(c, 1)
    gate = Barrier(2)

    def same_page(_):
        gate.wait(timeout=8)
        return c.post(f"/api/leaves/print-batch/{b1['id']}/confirm", json={
            "confirm_token": b1["confirm_token"], "results": [{"page": 1, "result": "success"}],
        }).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(same_page, range(2)))
    assert codes == [200, 200]
    for nref in b1["pages"][0]["notes"]:
        recs = [p for p in c.get(f"/api/leaves/{nref['segment_id']}/prints").json()["rows"]
                if p["result"] == "success" and p["content_version"] == nref["content_version"]]
        assert len(recs) == 1

    # 合法失败补打：先失败后成功可补打，且成功后不重复
    b2 = _batch(c, 2)
    r_fail = c.post(f"/api/leaves/print-batch/{b2['id']}/confirm", json={
        "confirm_token": b2["confirm_token"], "results": [{"page": 1, "result": "failed"}],
    })
    assert r_fail.status_code == 200
    r_succ = c.post(f"/api/leaves/print-batch/{b2['id']}/confirm", json={
        "confirm_token": b2["confirm_token"], "results": [{"page": 1, "result": "success"}],
    })
    assert r_succ.status_code == 200
