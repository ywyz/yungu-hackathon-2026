"""合成演示数据复核，打印只写临时库。Event 只控制先后顺序，不替换查询结果。"""
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / "youjian-mingtian"
work = tempfile.TemporaryDirectory(prefix="yj10-cases-", ignore_cleanup_errors=True)
root = Path(work.name)
for item in ("backend/app", "backend/migrations"):
    shutil.copytree(SOURCE / item, root / item, ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
for item in ("backend/alembic.ini", "fixtures/demo.json"):
    (root / item).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SOURCE / item, root / item)
os.environ.update(YJM_DB_PATH=str(root / "isolated.db"), YJM_VISITOR_DB_DIR=str(root / "visitors"), YJM_VISITOR_MODE="0")
sys.path.insert(0, str(root / "backend"))
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.db import SessionLocal, engine
from app.classroom.models import PrintRecord
from app.classroom.repositories import leaves

day = "2026-09-25"
month = "?month=2026-09"

def get(url):
    r = client.get("/api/" + url)
    r.raise_for_status()
    return r.json()

def post(url, **body):
    return client.post("/api/" + url, json=body)

def reset():
    post("demo/reset").raise_for_status()

def confirm_day():
    post("attendance/confirm", date=day).raise_for_status()

def single(i):
    n = get(f"leaves/{i}/note")
    body = {k:n[k] for k in ("segment_uid", "content_version", "demo_epoch")}
    return lambda: post(f"leaves/{i}/print", result="success", pages=1, **body)

def batch(i):
    return post("leaves/print-batch", segment_ids=[i], month="2026-09")

def apply(b, page=1):
    return post(f"leaves/print-batch/{b['id']}/confirm", confirm_token=b["confirm_token"],
                results=[{"page":page,"result":"success"}])

def print_state():
    with SessionLocal() as db:
        history = [(x.segment_id,x.content_version,x.result) for x in db.query(PrintRecord)]
    return {"history":history, "segments":[[x["code"],x["content_version"],x["print_status"]]
            for x in get("leaves"+month)["rows"] if x["id"] in (3,4)],
            "queue":[x["code"] for x in get("leaves/queue"+month)["rows"]]}

def interleave(name, first, other, before=False):
    paused, resume = Event(), Event()
    original = getattr(leaves, name)
    def controlled(*args, **kwargs):
        if not before:
            value = original(*args, **kwargs)
        if not paused.is_set():
            paused.set()
            resume.wait(timeout=12)
        return original(*args, **kwargs) if before else value
    with patch.object(leaves, name, controlled), ThreadPoolExecutor(2) as pool:
        future = pool.submit(first)
        try:
            if not paused.wait(5):
                raise RuntimeError("没有到达时序控制点，需按最新代码重新定位")
            secondary = other()
        finally:
            resume.set()
        r = future.result(timeout=20)
    return {"first_http":r.status_code, "second":secondary, "applied":r.json().get("applied"), **print_state()}

def roster_state():
    attendance = get("attendance/day?date="+day)
    report = get("reports/11"+month)
    ten = get("reports/10"+month)
    return {"counts":attendance["counts"], "k03_attends":any(x["child_code"]=="K03" for x in attendance["rows"]),
            "10":[[x["child_code"],x["segment_code"],x["days_text"]] for x in ten.get("rows",ten.get("notes",[]))],
            "11":[[x["child_code"],x["segment_code"],x["reason"],x.get("current_condition")] for x in report["rows"]],
            "11_stats":{k:report["stats"][k] for k in ("children","half_sessions","pending_contact_count")},
            "queue_valid":[x["code"] for x in get("leaves/queue"+month)["rows"] if x["valid"]]}

def checks():
    result = {}
    reset()
    result["extend"] = interleave("print_records_for",single(3),
        lambda:post("leaves/3/extend",end_date=day).status_code)
    reset()
    attempt = single(3)
    result["duplicate"] = interleave("print_records_for",attempt,lambda:attempt().status_code)
    reset()
    first = batch(3).json()
    def replace():
        reset()
        new = batch(4).json()
        return {"ids":[first["id"],new["id"]],"same_token":first["confirm_token"]==new["confirm_token"]}
    result["reset"] = interleave("claim_page_confirmation", lambda:apply(first), replace, before=True)
    for page in (1.9, True):
        reset()
        result[f"page_{page}"] = {"http":apply(batch(3).json(),page).status_code, **print_state()}
    reset()
    row = next(x for x in get("children")["rows"] if x["code"]=="K03")
    change = row | {"status":"left", "exit_date":day}
    client.put("/api/children/3",json=change).raise_for_status()
    result["leave_day"] = {**roster_state(),"batch_http":batch(5).status_code,"single_http":single(5)().status_code}
    reset()
    confirm_day()
    result["exit_after_confirm"] = client.put("/api/children/3",json=change).status_code
    client.put("/api/settings/calendar-day",json={"date":day,"is_workday":False}).raise_for_status()
    result["closed"] = {**roster_state(),"batch_http":batch(5).status_code,"single_http":single(5)().status_code}
    reset()
    confirm_day()
    def change_type(kind):
        post("leaves/5/correct",action="change_type",leave_type=kind,reason="typo").raise_for_status()
    change_type("personal")
    fu = next(x for x in get("sickness"+month)["rows"] if x["child_code"]=="K03")
    r = post(f"sickness/{fu['id']}/contact",outcome="connected",teacher="Test",parent_name="Demo",
             condition="OLDERR",submission_id="synthetic")
    change_type("sick")
    result["contact"] = {"status_at_submit":fu["status"],"http":r.status_code, **roster_state()}
    reset()
    confirm_day()
    post("leaves/5/correct",action="revoke",reason="test").raise_for_status()
    r = post("attendance/exception",child_id=3,date=day,scope="full",leave_type="sick",reason="NEWWITHOUT")
    result["reopened"] = {"response":r.json(), **roster_state()}
    return result

if __name__=="__main__":
    with TestClient(app,raise_server_exceptions=False) as client:
        print(json.dumps(checks(),ensure_ascii=False,indent=2))
    engine.dispose()
    work.cleanup()
