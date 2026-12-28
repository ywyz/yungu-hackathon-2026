"""第十一轮后追加反例。输出实际观测值，非断言式验收。所有写入仅限临时副本。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch
import json
import os
import shutil
import sys
import tempfile

if __name__ != "__main__":
    raise SystemExit("请作为独立脚本运行")

src = Path(__file__).resolve().parents[2] / "youjian-mingtian"
work = tempfile.TemporaryDirectory(prefix="yj11-recheck-", ignore_cleanup_errors=True)
base = Path(work.name)
for d in ("backend/app", "backend/migrations"):
    shutil.copytree(src/d, base/d, ignore=shutil.ignore_patterns("*.db", "*.sqlite*", "__pycache__"))
for f in ("backend/alembic.ini", "fixtures/demo.json"):
    (base/f).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src/f, base/f)
os.environ.update(YJM_DB_PATH=str(base/"trial.db"), YJM_VISITOR_MODE="0", YJM_VISITOR_DB_DIR=str(base/"visitors"))
sys.path.insert(0,str(base/"backend"))
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.db import engine
from app.classroom.repositories import sickness, leaves

assert Path(engine.url.database).resolve() == base/"trial.db"
A, B, D = ("2026-09-"+str(i) for i in (23,24,25))
M = "?month=2026-09"

def get(path):
    r=c.get("/api/"+path)
    r.raise_for_status()
    return r.json()

def post(path, **data):
    return c.post("/api/"+path,json=data)

def ok(path, **data):
    r=post(path,**data)
    r.raise_for_status()
    return r.json()

def put(path, **data):
    r=c.put("/api/"+path,json=data)
    r.raise_for_status()

def edit(k, **changes):
    row=next(x for x in get("children")["rows"] if x["id"]==k)
    put(f"children/{k}", **(row | changes))

def reset(confirm=False):
    ok("demo/reset")
    if confirm:
        ok("attendance/confirm",date=D)

def calendar(active, date=D):
    put("settings/calendar-day",date=date,is_workday=active)

def leave(k, start=D, end=D, kind="sick", scope="full"):
    return ok("leaves",child_id=k,start=start,end=end,scope=scope,leave_type=kind,
              reason="TEST-OLD",receiver="Tester")["id"]

def change(i,kind):
    return post(f"leaves/{i}/correct",action="change_type",leave_type=kind,reason="test").status_code

def follow(k, date=D):
    return next(x for x in get("sickness"+M)["rows"] if x["child_id"]==k and x["date"]==date)

def contact(row):
    return post(f"sickness/{row['id']}/contact", outcome="connected", teacher="Tester",
                parent_name="Demo", condition=row["child_code"]+"-feedback",submission_id="test-one").status_code

def status(k):
    report=get("reports/11"+M)
    day=next(x for x in get("attendance/day?date="+D)["rows"] if x["child_id"]==k)
    keep=["date","child_code","segment_code","event_id","status","reason","current_condition"]
    return dict(attendance=[day["am"], day["pm"]],
                rows=[{f:x.get(f) for f in keep} for x in report["rows"] if x["child_id"]==k],
                pending=[x["child_code"] for x in report["stats"]["pending_contact_children"]])

def interleave(module, name, first, other, before=False):
    """仅改变两个请求的先后时序，不改变任何数据库查询值。"""
    hit, release = Event(), Event()
    fn=getattr(module,name)
    def pause(*a,**kw):
        if not before:
            result=fn(*a,**kw)
        if not hit.is_set():
            hit.set()
            release.wait(5)
        return fn(*a,**kw) if before else result
    with patch.object(module,name,pause), ThreadPoolExecutor(2) as pool:
        f=pool.submit(first)
        try:
            if not hit.wait(7):
                raise RuntimeError("未经过预定停顿点，请按新版源码调整测试")
            other_result=other()
        finally:
            release.set()
        return [f.result(timeout=25),other_result]

def illness(out):
    reset(True)
    ok("attendance/exception",child_id=1,date=D,scope="full",leave_type="sick",reason="K01")
    old=follow(1)
    reset(True)
    leave(4)
    new=follow(4)
    out["stale_target"]=dict(ids=[[x["child_code"],x["id"],x["event_id"]] for x in (old,new)],
        contact=contact(old),returned=post(f"sickness/event/{old['event_id']}/return").status_code,**status(4))
    for mode in ("duplicate","correction"):
        reset(True)
        row=follow(3)
        other=(lambda:contact(row)) if mode=="duplicate" else (lambda:change(5,"personal"))
        codes=interleave(sickness,"contact_by_submission",lambda:contact(row),other)
        if mode=="correction":
            change(5,"sick")
        out[mode]=dict(http=codes,logs=len(get(f"sickness/{row['id']}/contacts")["rows"]),**status(3))
    reset(True)
    leave(1,B)
    calendar(False)
    target=follow(1)
    out["closed_contact"]=dict(eligible=target["in_formal_report"],http=contact(target),**status(1))
    reset(True)
    calendar(False)
    result=change(5,"personal")
    calendar(True)
    out["reopen_personal"]=dict(http=result,**status(3))
    reset(True)
    i=leave(1,B)
    calendar(False)
    ok(f"leaves/{i}/correct",action="revoke",reason="test")
    calendar(True)
    out["reopen_revoked"]=status(1)
    reset(True)
    i=leave(2,kind="personal",scope="am")
    out["half"]=dict(http=[change(i,"sick"),change(i,"personal")],**status(2))
    reset(True)
    i=leave(1,A)
    contact(follow(1,A))
    ok(f"leaves/{i}/correct",action="restore_days",dates=[B],reason="test")
    leave(1,B,B)
    out["bridge"]=status(1)
    reset(True)
    i=leave(1)
    ok(f"leaves/{i}/correct",action="revoke",reason="test")
    ok("attendance/exception",child_id=1,date=D,scope="full",leave_type="sick",reason="")
    out["blank"]=status(1)

def printing(out):
    def note(i):
        return get(f"leaves/{i}/note")
    def single(i, n):
        return post(f"leaves/{i}/print",**{k:n[k] for k in ("content_version","demo_epoch","segment_uid")}).status_code
    def batch(i):
        return ok("leaves/print-batch",segment_ids=[i],month="2026-09")
    def apply(b):
        return post(f"leaves/print-batch/{b['id']}/confirm",confirm_token=b["confirm_token"],
                    results=[dict(page=1,result="success")]).status_code
    def compact(n):
        return [n["content_version"],n["range_text"],n["days_count"],n["print_status"]]
    for mode in ("single","batch","already_printed"):
        reset()
        ok("leaves/5/correct",action="revoke",reason="test")
        i=leave(3,B,D,"personal")
        n=note(i)
        if mode=="batch": b=batch(i)
        if mode=="already_printed": code=single(i,n)
        edit(3,status="left",exit_date=D)
        new=note(i)
        if mode=="batch": code=apply(b)
        if mode=="single": code=single(i,n)
        out[mode]=dict(before=compact(n),after_edit=compact(new),http=code,final=compact(note(i)))
    reset()
    original=get("children")["rows"][2]
    b=batch(5)
    edit(3,status="left",exit_date=D)
    old_http=apply(b)
    put("children/3",**original)
    out["restored"]=dict(old_http=old_http,queue=[r["code"] for r in get("leaves/queue"+M)["rows"]],
                         single_http=single(5,note(5)))
    reset()
    b=batch(3)
    out["reset_without_replacement"]=interleave(leaves,"claim_page_confirmation",lambda:apply(b),
        lambda:post("demo/reset").status_code,before=True)

def finance(out):
    def fees():
        data=get("refunds"+M)
        return dict(total=data["afterschool"]["total_cents"],
            care=next(x["amount_cents"] for x in data["care"]["rows"] if x["child_id"]==4),
            ledger=[[x["category"],x["child_code"],x["before_cents"],x["after_cents"]] for x in data["adjustments"]])
    def verify():
        for k in (3,4):edit(k,refund_account_verified="verified")
    def assess(i,m,n):
        return post("afterschool/assess",child_id=i,month=m,count=n,zero_confirmed=(n==0)).status_code
    reset()
    verify()
    ok("children",code="K05",name="Test",status="active",enroll_date="2026-10-09",afterschool_enrolled=True,
       afterschool_paid=True,refund_account_verified="verified")
    out["early"]=dict(before=fees()["total"],http=assess(5,"2026-09",19),after=fees()["total"],
                      finalizable=get("reports/09"+M)["finalizable"])
    reset()
    verify()
    edit(4,status="left",exit_date="2026-10-01")
    assess(3,"2026-11",0)
    nov="reports/09?month=2026-11"
    out["late"]=dict(before=get(nov)["total_cents"],http=assess(4,"2026-11",21),
                     after=get(nov)["total_cents"],finalizable=get(nov)["finalizable"])
    reset()
    out["november_before"]=[x["child_code"] for x in get(nov)["rows"]]
    edit(4,status="left",exit_date="2026-12-01")
    out["november_after"]=[x["child_code"] for x in get(nov)["rows"]]
    reset()
    verify()
    out["fee_before"]=fees()
    edit(4,afterschool_paid=False)
    put("settings/month-config"+M,afterschool_fee_cents=12000)
    edit(4,afterschool_paid=True)
    out["fee_after"]=fees()
    reset()
    calendar(True,"2026-09-12")
    calendar(False)
    out["care_before"]=fees()
    ok("attendance/confirm",date="2026-09-12")
    out["care_after"]=fees()
    for target in ("attendance/confirm","demo/confirm-rest"):
        outcomes=[]
        for _ in range(3):
            reset()
            gate=Barrier(2)
            def run(path):
                gate.wait(timeout=8)
                return post(path,date=D).status_code
            with ThreadPoolExecutor(2) as pool:
                outcomes.append(list(pool.map(run,["attendance/confirm",target])))
        out[target]=outcomes

with TestClient(app,raise_server_exceptions=False) as c:
    result={}
    for case in (illness,printing,finance):
        result[case.__name__]={}
        case(result[case.__name__])
    print(json.dumps(result,ensure_ascii=False,indent=2))
engine.dispose()
work.cleanup()
