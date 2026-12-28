"""第十轮跨模块集成补充：园历 API 换版钩子与旧库班籍冲突下 07/08 扣首日顺序一致。"""
from __future__ import annotations

from datetime import date

from app.classroom.db import SessionLocal
from app.classroom.models import LeaveSegment, PrintRecord
from app.classroom.models.core import Child
from app.classroom.services import refund_service
from sqlalchemy import select


def _seg(client, code: str) -> dict:
    return next(s for s in client.get("/api/leaves?month=2026-09").json()["rows"] if s["code"] == code)


def test_r10_05_meal_refund_filters_valid_roster_before_deducting_first_day(client):
    """先取整段有效在籍工作日，再扣第一个有效整天，最后分月（07 与 08 完全一致）。"""
    client.post("/api/demo/reset")
    with SessionLocal() as db:
        seg = db.scalar(select(LeaveSegment).where(LeaveSegment.code == "LS-0003"))
        child = db.get(Child, seg.child_id)
        seg.start_date = date(2026, 9, 7)
        seg.end_date = date(2026, 9, 16)
        child.enroll_date = date(2026, 9, 10)  # 模拟旧库已存在的入园晚于段首冲突
        db.commit()

    expected = ["2026-09-11", "2026-09-14", "2026-09-15", "2026-09-16"]
    r07 = client.get("/api/reports/07?month=2026-09").json()
    ref08 = client.get("/api/refunds?month=2026-09").json()
    # 07 的 dates 为字符串或列表，统一取出核对
    row07_candidates = [r for r in r07["rows"] if r.get("child_code") == "K04"]
    assert row07_candidates
    r07_dates = row07_candidates[0]["dates"]
    if isinstance(r07_dates, str):
        r07_dates = [x for x in r07_dates.split("、") if x]

    k04_meal = next(r for r in ref08["meal"]["rows"] if r["child_code"] == "K04")
    seg_meal = next(s for s in k04_meal["segments"] if s["segment_code"] == "LS-0003")
    assert seg_meal["dates"] == expected
    assert r07_dates == expected
    assert seg_meal["days"] == 4 and seg_meal["amount_cents"] == 4 * 1000
    client.post("/api/demo/reset")


def test_r10_08_calendar_api_hook_bumps_version_and_old_batch_keeps_snapshot(client):
    """经 HTTP 园历接口改休园 -> LS-0003 14天 v1 变 13天 v2；确认旧批次只记 v1 历史、不标新纸面已印。"""
    client.post("/api/demo/reset")
    s3 = _seg(client, "LS-0003")
    n1 = client.get(f"/api/leaves/{s3['id']}/note").json()
    assert n1["days_text"] == "14" and n1["content_version"] == 1
    b = client.post("/api/leaves/print-batch", json={"month": "2026-09", "segment_ids": [s3["id"]]}).json()

    r = client.put("/api/settings/calendar-day", json={"date": "2026-09-10", "is_workday": False})
    assert r.status_code == 200, r.text
    n2 = client.get(f"/api/leaves/{s3['id']}/note").json()
    assert n2["days_text"] == "13" and n2["content_version"] == 2

    # 无关重复设置同一休园日不再升版
    r_again = client.put("/api/settings/calendar-day", json={"date": "2026-09-10", "is_workday": False})
    assert r_again.status_code == 200
    assert client.get(f"/api/leaves/{s3['id']}/note").json()["content_version"] == 2

    c = client.post(f"/api/leaves/print-batch/{b['id']}/confirm", json={
        "confirm_token": b["confirm_token"], "results": [{"page": 1, "result": "success"}]})
    assert c.status_code == 200, c.text
    n_after = client.get(f"/api/leaves/{s3['id']}/note").json()
    assert n_after["content_version"] == 2
    assert n_after["print_status"] != "printed"
    assert any(row["code"] == "LS-0003" for row in client.get("/api/leaves/queue?month=2026-09").json()["rows"] if row["valid"])

    with SessionLocal() as db:
        recs = list(db.scalars(select(PrintRecord).where(PrintRecord.segment_id == s3["id"])))
        assert len(recs) == 1
        import json
        snap = recs[0].content_json
        if isinstance(snap, str):
            snap = json.loads(snap)
        assert recs[0].content_version == 1
        assert isinstance(snap, dict) and snap.get("days_text") == "14"
    client.post("/api/demo/reset")
