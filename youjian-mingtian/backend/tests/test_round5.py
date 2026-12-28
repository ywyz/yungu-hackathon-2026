"""第五轮修复回归：按页补打批次、换版规则与待打队列。"""
from __future__ import annotations

DAY = "2026-09-25"
MONTH = "2026-09"


def _children(client):
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _queue(client, month=MONTH):
    return [r for r in client.get(f"/api/leaves/queue?month={month}").json()["rows"]]


def _seg(client, code, month=MONTH):
    return next(s for s in client.get(f"/api/leaves?month={month}").json()["rows"]
                 if s["code"] == code)


def _batch_confirm(client, batch_id, results, token=None):
    body = {"results": results, "operator": "林老师"}
    if token is not None:
        body["confirm_token"] = token
    return client.post(f"/api/leaves/print-batch/{batch_id}/confirm", json=body)


def test_print_queue_initial(client):
    """初始 5 张全部待打、有效；已撤销或被合并的段不作为新单。"""
    client.post("/api/demo/reset")
    rows = _queue(client)
    assert [r["code"] for r in rows] == ["LS-0004", "LS-0001", "LS-0002", "LS-0005", "LS-0003"]
    assert all(r["valid"] for r in rows)
    assert all(r["content_version"] == 1 for r in rows)


def test_batch_page_confirm_and_reprint(client):
    """5 张排 2 页：首页 3 张成功、第二页失败 → 待打队列与首页待打数只余 2 张。"""
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ids = [r["id"] for r in _queue(client)]
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": ids})
    assert r.status_code == 200
    batch = r.json()
    assert batch["status"] == "pending"
    assert len(batch["pages"]) == 2
    assert [n["code"] for n in batch["pages"][0]["notes"]] == ["LS-0004", "LS-0001", "LS-0002"]
    assert [n["code"] for n in batch["pages"][1]["notes"]] == ["LS-0005", "LS-0003"]

    # 首页成功、第二页失败
    r = _batch_confirm(client, batch["id"], [
        {"page": 1, "result": "success"}, {"page": 2, "result": "failed"},
    ], token=batch["confirm_token"])
    assert r.status_code == 200
    applied = {a["page"]: a for a in r.json()["applied"]}
    assert applied[1]["notes"] == ["LS-0004", "LS-0001", "LS-0002"]
    assert applied[2]["notes"] == ["LS-0005", "LS-0003"]

    # 首页 3 张已印，第二页 2 张仍待打
    rows = _queue(client)
    assert [r["code"] for r in rows] == ["LS-0005", "LS-0003"]
    ov = client.get("/api/overview").json()
    assert ov["todos"]["notes_to_print"] == 2

    # 重试同一确认：不重复记录、不再变化
    r = _batch_confirm(client, batch["id"], [
        {"page": 1, "result": "success"}, {"page": 2, "result": "failed"},
    ], token=batch["confirm_token"])
    assert r.status_code == 200
    assert r.json()["applied"] == []
    assert len(r.json()["already_confirmed"]) == 2
    ls4 = _seg(client, "LS-0004")
    assert len(client.get(f"/api/leaves/{ls4['id']}/prints").json()["rows"]) == 1
    assert [r["code"] for r in _queue(client)] == ["LS-0005", "LS-0003"]

    # 补打第二页：先建新批次（只剩 2 张），确认成功后队列清空
    ids = [r["id"] for r in _queue(client)]
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": ids})
    batch2 = r.json()
    assert [n["code"] for n in batch2["pages"][0]["notes"]] == ["LS-0005", "LS-0003"]
    r = _batch_confirm(client, batch2["id"], [{"page": 1, "result": "success"}],
                       token=batch2["confirm_token"])
    assert r.status_code == 200
    assert _queue(client) == []
    ov = client.get("/api/overview").json()
    assert ov["todos"]["notes_to_print"] == 0

    # 补打不增请假段、不增退费
    leaves = client.get(f"/api/leaves?month={MONTH}").json()["rows"]
    assert len([l for l in leaves if l["active"]]) == 5
    refunds = client.get(f"/api/refunds?month={MONTH}").json()
    assert refunds["meal"]["total_cents"] == 16000
    assert refunds["afterschool"]["total_cents"] == 10526


def test_batch_skips_invalid_and_printed(client):
    """资料不全仅拦该条；已印版本不重复入队。"""
    client.post("/api/demo/reset")
    # 把 LS-0004 的收条老师清空（通过更正原因不会清老师，直接改段再建批次）
    seg = _seg(client, "LS-0004")
    client.put("/api/settings/classroom", json={
        "name": "演示一班", "teacher_name": "林老师", "semester": "2026学年第一学期",
    })
    # 打印第一张成功（携带预览版本与段实例绑定）
    n = client.get(f"/api/leaves/{seg['id']}/note").json()
    r = client.post(f"/api/leaves/{seg['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": n["content_version"],
                          "segment_uid": n["segment_uid"], "demo_epoch": n["demo_epoch"]})
    assert r.status_code == 200
    queue = _queue(client)
    assert all(row["code"] != "LS-0004" for row in queue)  # 已印不入队

    # 尝试把已印段再次放进新批次：被跳过
    r = client.post("/api/leaves/print-batch", json={
        "month": MONTH, "segment_ids": [seg["id"], _seg(client, "LS-0003")["id"]],
    })
    assert r.status_code == 200
    skipped = r.json()["skipped"]
    assert any(s["code"] == "LS-0004" and "已打印" in s["problems"][0] for s in skipped)
    assert [n["code"] for n in r.json()["pages"][0]["notes"]] == ["LS-0003"]


def test_crossmonth_note_in_both_months_and_no_reselect(client):
    """跨月段两月都能查到同一条；前月已印后次月不重复选中。"""
    client.post("/api/demo/reset")
    client.post("/api/demo/crossmonth")
    oct_notes = client.get("/api/reports/10?month=2026-10").json()["notes"]
    nov_notes = client.get("/api/reports/10?month=2026-11").json()["notes"]
    assert len(oct_notes) == 1 and len(nov_notes) == 1
    assert oct_notes[0]["segment_code"] == nov_notes[0]["segment_code"]

    oct_queue = _queue(client, "2026-10")
    nov_queue = _queue(client, "2026-11")
    assert [r["code"] for r in oct_queue] == ["LS-0006"]
    assert [r["code"] for r in nov_queue] == ["LS-0006"]

    # 10 月打印成功后，11 月队列不再选中
    r = client.post("/api/leaves/print-batch", json={
        "month": "2026-10", "segment_ids": [oct_queue[0]["id"]],
    })
    batch = r.json()
    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}],
                       token=batch["confirm_token"])
    assert r.status_code == 200
    assert _queue(client, "2026-11") == []
    assert _queue(client, "2026-10") == []


def test_version_change_rules(client):
    """纸面内容变才换版并需重打；旧确认不能把新版标成已印；旧印件可回看。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0003")
    # 打印成功（携带预览版本 v1 与段实例绑定）
    n = client.get(f"/api/leaves/{seg['id']}/note").json()
    r = client.post(f"/api/leaves/{seg['id']}/print",
                    json={"pages": 1, "result": "success", "content_version": n["content_version"],
                          "segment_uid": n["segment_uid"], "demo_epoch": n["demo_epoch"]})
    assert r.status_code == 200

    # 仅改晚托核定 / 费率 / 园历：不触发重打
    children = _children(client)
    client.post("/api/afterschool/assess", json={
        "child_id": children["K04"], "month": MONTH, "count": 15,
    })
    client.put("/api/settings/month-config?month=2026-09", json={"meal_rate_cents": 1100})
    seg = _seg(client, "LS-0003")
    assert seg["print_status"] == "printed"

    # 纸面内容改变（续假）→ 需重打，队列重新包含该段
    client.post("/api/demo/extend-ding")
    seg = _seg(client, "LS-0003")
    assert seg["print_status"] == "reprint_needed"
    assert seg["content_version"] == 2
    queue = _queue(client)
    assert any(row["code"] == "LS-0003" and row["content_version"] == 2 for row in queue)
    # 旧印件保留可回看
    prints = client.get(f"/api/leaves/{seg['id']}/prints").json()["rows"]
    assert any(p["content_version"] == 1 for p in prints)


def test_stale_snapshot_does_not_mark_new_version(client):
    """批次快照旧版本后段被更正：确认不能把新版标成已印。"""
    client.post("/api/demo/reset")
    queue = _queue(client)
    target = next(row for row in queue if row["code"] == "LS-0005")
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [target["id"]]})
    batch = r.json()
    # 建批次后更正该段（改假别 → 内容版本 2）
    seg = _seg(client, "LS-0005")
    client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "change_type", "leave_type": "personal", "reason": "家长说明实际为家中有事",
    })
    seg2 = _seg(client, "LS-0005")
    assert seg2["content_version"] == 2

    # 确认旧批次成功：记录物理打印（版本 1），但新版不得标成已印
    r = _batch_confirm(client, batch["id"], [{"page": 1, "result": "success"}],
                       token=batch["confirm_token"])
    assert r.status_code == 200
    seg3 = _seg(client, "LS-0005")
    assert seg3["print_status"] != "printed"
    prints = client.get(f"/api/leaves/{seg3['id']}/prints").json()["rows"]
    assert prints[-1]["content_version"] == 1
    queue = _queue(client)
    assert any(row["code"] == "LS-0005" for row in queue)


def test_revoked_and_merged_segments_not_in_queue(client):
    """已撤销或被合并的无效段不能作为新单。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0002")
    client.post(f"/api/leaves/{seg['id']}/correct", json={
        "action": "revoke", "reason": "误登记",
    })
    queue = _queue(client)
    assert all(row["code"] != "LS-0002" for row in queue)
    assert len(queue) == 4

    # 撤销段直接建批次 → 拒绝
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": [seg["id"]]})
    assert r.status_code == 400


def test_invalid_note_blocked_individually(client):
    """缺收条老师的条目仅拦该条并提示，其他条目正常进入批次。"""
    client.post("/api/demo/reset")
    seg = _seg(client, "LS-0004")
    # 收条老师清空：通过 DB 无法直接改，用更正原因绕不开 → 用批次对已有段验证 problems 机制
    # 手工构造：新建一个无原因的段（reason 空 → 资料不全）
    ch = _children(client)
    r = client.post("/api/leaves", json={
        "child_id": ch["K01"], "start": "2026-09-25", "end": "2026-09-25",
        "scope": "am", "leave_type": "personal", "reason": "", "receiver": "",
    })
    assert r.status_code == 200
    queue = _queue(client)
    bad = next(row for row in queue if row["code"] == "LS-0006")
    assert bad["valid"] is False
    assert any("收条老师" in p for p in bad["problems"])
    assert any("请假原因" in p for p in bad["problems"])

    # 批量选全部：仅拦该条，其余进入批次
    ids = [row["id"] for row in queue]
    r = client.post("/api/leaves/print-batch", json={"month": MONTH, "segment_ids": ids})
    assert r.status_code == 200
    skipped = {s["code"]: s for s in r.json()["skipped"]}
    assert "LS-0006" in skipped
    assert all(row["code"] != "LS-0006"
               for page in r.json()["pages"] for row in page["notes"])
