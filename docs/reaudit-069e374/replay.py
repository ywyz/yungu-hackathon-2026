"""独立合成库复查。仅从当前源码读入应用，无需在运行中的服务上操作。"""
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[2] / "youjian-mingtian" / "backend"

MONTH = "2026-09"
DAY = "2026-09-25"
output = {}


def api(path, method="GET", **data):
    r = client.request(method, "/api/" + path, json=data if data else None)
    r.raise_for_status()
    return r.json()


def post(path, **data):
    return api(path, "POST", **data)


def reset():
    post("demo/reset")


def row(data, code="K04"):
    return next(item for item in data["rows"] if item["child_code"] == code)


def child(code):
    return next(item for item in api("children")["rows"] if item["code"] == code)


def segment(code="LS-0003"):
    return next(item for item in api("leaves?month=" + MONTH)["rows"] if item["code"] == code)


def refunds():
    return api("refunds?month=" + MONTH)


def report(code, month=MONTH):
    return api("reports/" + code + "?month=" + month)


def snapshot():
    d = api("attendance/day?date=" + DAY)["counts"]
    r = report("07")
    return {
        "attendance": [d[k] for k in ("full_present", "partial", "full_absent", "pending")],
        "draft": r["attendance_pending"],
        "rows07": len(r["rows"]), "count07": r["total_count"],
        "meal_cents": report("08")["total_cents"],
        "care_K04_cents": row(report("06"))["amount_cents"],
        "afterschool_cents": report("09")["total_cents"],
        "notes": len(report("10")["notes"]),
        "sick_half_sessions": report("11")["stats"]["half_sessions"],
    }


def assess(n):
    return post("afterschool/assess", child_id=child("K04")["id"], month=MONTH, count=n)


def close_day():
    api("settings/calendar-day", "PUT", date="2026-09-10", is_workday=False)


def roster_change(code, **patch):
    item = child(code)
    return client.put(f"/api/children/{item['id']}", json=item | patch).status_code


def note_path(sid):
    return f"leaves/{sid}/note"


def add_note(reason):
    return post("leaves", child_id=child("K01")["id"], start="2026-09-23",
                end="2026-09-23", reason=reason, receiver="演示老师")["id"]


def single(sid, version):
    return client.post(f"/api/leaves/{sid}/print",
                       json={"result": "success", "content_version": version}).status_code


def run():
    reset()
    after = {"initial": snapshot()}
    post("attendance/confirm", date=DAY)
    after["confirmed"] = snapshot()
    post(f"leaves/{segment()['id']}/extend", end_date=DAY)
    after["extend"] = snapshot()
    assess(15)
    after["assess15"] = snapshot()
    after["diff_cents"] = [a["diff_cents"] for a in refunds()["adjustments"]
                           if a["category"] == "afterschool"]
    output["A0"] = after

    reset()
    post("attendance/confirm", date=DAY)
    assess(19)
    roster_change("K03", refund_account_verified="verified")
    close_day()
    api("settings/month-config?month=" + MONTH, "PUT", workdays=18)
    pending = row(report("09"))["amount_cents"]
    assess(18)
    output["F1"] = {"over_limit_amount": pending,
                    "K04_after_school_ledger_cents": [[a["before_cents"], a["after_cents"]]
                        for a in refunds()["adjustments"]
                        if a["child_code"] == "K04" and a["category"] == "afterschool"]}

    reset()
    codes = ["K03", "K04"]
    for code in codes:
        roster_change(code, refund_account_verified="verified")
    statuses = [client.post("/api/afterschool/assess", json={
        "child_id": child(code)["id"], "month": "2026-11", "count": 0, "zero_confirmed": False
    }).status_code for code in codes]
    data = report("09", "2026-11")
    output["F2"] = {"http": statuses, "finalizable": data["finalizable"],
                    "pending": data["total_pending"], "total_cents": data["total_cents"]}

    reset()
    post("attendance/confirm", date=DAY)
    http = roster_change("K04", enroll_date="2026-09-24")
    output["F4"] = {"http": http, "K04_absence": row(report("06"))["days"],
                    "K04_refund_dates": [r["dates"] for r in report("07")["rows"]
                                         if r["child_code"] == "K04"],
                    "K04_meal_cents": next((r["amount_cents"] for r in report("08")["rows"]
                                           if r["child_code"] == "K04"), 0),
                    "ledger_rows": len(refunds()["adjustments"])}
    reset()
    status = roster_change("K04", status="left", exit_date=DAY)
    output["F4_exit"] = {"http": status, "K04_days": row(report("06"))["days"]}
    reset()
    status = roster_change("K03", status="left", exit_date=DAY)
    output["F4_exit_sick"] = {"http": status,
        "in_attendance": any(r["child_code"] == "K03"
                             for r in api("attendance/day?date=" + DAY)["rows"]),
        "in_report11": any(r["child_code"] == "K03" for r in report("11")["rows"])}

    reset()
    result = client.put("/api/settings/month-config?month=" + MONTH, json={"meal_rate_cents": True})
    output["F8"] = {"http": result.status_code, "meal_total_cents": report("08")["total_cents"]}

    reset()
    date = "2026-10-09"
    post("attendance/confirm", date=date)
    post("attendance/exception", child_id=child("K01")["id"], date=date, leave_type="sick")
    info = api("attendance/day?date=" + date)
    output["S3"] = {"day_confirmed": info["confirmed"], "sick": info["counts"]["sick"],
                    "rows11": len(report("11", "2026-10")["rows"])}

    reset()
    post("attendance/confirm", date=DAY)
    post(f"leaves/{segment('LS-0005')['id']}/correct", action="change_type",
         leave_type="personal", reason="更正")
    event_id = row(api("sickness"), "K03")["event_id"]
    before = len(report("11")["rows"])
    status = client.post(f"/api/sickness/event/{event_id}/return").status_code
    output["S2"] = {"http": status, "rows_before_return": before,
                    "rows_after_return": [[r["child_code"], r["am_sick"], r["pm_sick"]]
                                          for r in report("11")["rows"]]}
    output["U2"] = {p: client.get("/api/" + p + "?date_from=" + DAY).status_code
                    for p in ("sickness", "reports/11")}

    reset()
    sid = segment()["id"]
    batch = post("leaves/print-batch", month=MONTH, segment_ids=[sid])
    v1 = api(note_path(sid))
    close_day()
    result = client.post(f"/api/leaves/print-batch/{batch['id']}/confirm", json={
        "confirm_token": batch["confirm_token"], "results": [{"page": 1, "result": "success"}]})
    v2 = api(note_path(sid))
    output["P3_calendar"] = {"http": result.status_code,
                             "days": [v1["days_text"], v2["days_text"]],
                             "versions": [v1["content_version"], v2["content_version"]],
                             "status": v2["print_status"]}

    reset()
    s = segment("LS-0004")
    n = api(note_path(s["id"]))
    result = client.post("/api/leaves", json={"child_id": s["child_id"], "scope": "pm",
                         "start": DAY, "leave_type": "sick", "receiver": "新老师", "reason": n["reason"]})
    updated = api(note_path(s["id"]))
    output["P3_half"] = {"http": result.status_code,
                         "teacher_changed": n["teacher"] != updated["teacher"],
                         "versions": [n["content_version"], updated["content_version"]]}

    reset()
    sid = add_note("旧单")
    version = api(note_path(sid))["content_version"]
    reset()
    new_id = add_note("新单")
    status = single(sid, version)
    output["P4_single"] = {"same_id": sid == new_id, "http": status,
                           "new_status": api(note_path(new_id))["print_status"]}
    reset()
    sid = segment()["id"]
    version = api(note_path(sid))["content_version"]
    post(f"leaves/{sid}/correct", action="revoke", reason="撤销")
    output["P1_revoked"] = {"http": single(sid, version), "active": segment()["active"],
                            "status": segment()["print_status"]}

    # 仅控制两个请求读完同一批次的先后，不替换业务结果。
    reset()
    sid = segment()["id"]
    batch = post("leaves/print-batch", month=MONTH, segment_ids=[sid])
    barrier = Barrier(2)
    original = leaves.get_batch

    def simultaneous_read(*args, **kwargs):
        obj = original(*args, **kwargs)
        barrier.wait(timeout=6)
        return obj

    def confirm_page(_):
        result = client.post(f"/api/leaves/print-batch/{batch['id']}/confirm", json={
            "confirm_token": batch["confirm_token"], "results": [{"page": 1, "result": "success"}]})
        return [result.status_code, len(result.json()["applied"]) if result.is_success else None]

    with patch.object(leaves, "get_batch", simultaneous_read), ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(confirm_page, range(2)))
    output["P2_parallel"] = {"http_and_applied": statuses,
                             "print_records": len(api(note_path(sid))["print_history"])}

    reset()
    post("attendance/confirm", date=DAY)
    before = report("07")["attendance_pending"]
    os.environ["YJM_VISITOR_MODE"] = "1"
    status = client.post("/api/demo/reset").status_code
    os.environ["YJM_VISITOR_MODE"] = "0"
    output["D1_storage"] = {"http": status, "main_draft_before": before,
                            "main_draft_after": report("07")["attendance_pending"]}

    os.environ["YJM_VISITOR_MODE"] = "1"
    output["D1_initial"] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for index in range(4):
            barrier = Barrier(2)

            def first_visit(path):
                barrier.wait(timeout=10)
                return client.get("/api/" + path, headers={"X-YJM-Visitor": f"demo{index}"}).status_code

            output["D1_initial"].append(list(pool.map(first_visit, ("meta", "overview"))))


if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))
    root = Path(tempfile.mkdtemp(prefix="yj-069e374-"))
    os.environ.update(YJM_DB_PATH=str(root / "audit.db"), YJM_VISITOR_MODE="0",
                      YJM_VISITOR_DB_DIR=str(root / "visitors"))
    from app.main import app
    from app.classroom.db import DB_PATH
    from app.classroom.repositories import leaves

    if DB_PATH != root / "audit.db" or DB_PATH.exists():
        raise RuntimeError("仅可在新建临时库运行")
    with TestClient(app, raise_server_exceptions=False) as client:
        run()
    print(json.dumps(output, ensure_ascii=False, indent=2))
