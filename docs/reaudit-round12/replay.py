"""仅在合成临时库里复演。输出修前实测值，退出码不表示产品验收通过。"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __name__ != "__main__":
    raise SystemExit("请使用单独进程运行")

src = Path(__file__).resolve().parents[2]/"youjian-mingtian"
work = tempfile.TemporaryDirectory(prefix="yj12-api-",ignore_cleanup_errors=True)
root = Path(work.name)
for name in ("backend/app","backend/migrations"):
    shutil.copytree(src/name,root/name,ignore=shutil.ignore_patterns("__pycache__","*.db","*.sqlite*"))
for name in ("fixtures/demo.json","backend/alembic.ini"):
    (root/name).parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src/name,root/name)
os.environ.update(YJM_DB_PATH=str(root/"check.db"),YJM_VISITOR_MODE="0",YJM_VISITOR_DB_DIR=str(root/"visitors"))
sys.path.insert(0,str(root/"backend"))
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.db import engine

assert Path(engine.url.database).resolve()==root/"check.db"
A,B,D,F = "2026-09-23","2026-09-24","2026-09-25","2026-10-09"
M,N = "2026-09","2026-11"
out={}

def get(path):
    r=c.get("/api/"+path)
    r.raise_for_status()
    return r.json()

def post(path,**body):
    return c.post("/api/"+path,json=body)

def ok(path,**body):
    r=post(path,**body)
    r.raise_for_status()
    return r.json()

def edit(i,**data):
    row=next(x for x in get("children")["rows"] if x["id"]==i)
    return c.put(f"/api/children/{i}",json=row|data).status_code

def day(date,active):
    c.put("/api/settings/calendar-day",json=dict(date=date,is_workday=active)).raise_for_status()

def reset(finance=False):
    ok("demo/reset")
    if finance:
        for k in (3,4):
            assert edit(k,refund_account_verified="verified")==200
    else:
        ok("attendance/confirm",date=D)

def leave(start,end,kind="sick"):
    return ok("leaves",child_id=1,start=start,end=end,scope="full",leave_type=kind,reason="test",receiver="Tester")

def rows(k=1,month=M):
    return [x for x in get("sickness?month="+month)["rows"] if x["child_id"]==k]

def view(k=1,month=M):
    data=get("reports/11?month="+month)
    keys=("date","event_id","status","reason","connected")
    return dict(rows=[{f:x[f] for f in keys} for x in data["rows"] if x["child_id"]==k],
                pending=[x["child_code"] for x in data["stats"]["pending_contact_children"]])

def returned(r):
    return post(f"sickness/event/{r['event_id']}/return",child_id=r["child_id"],demo_epoch=r["demo_epoch"]).status_code

def contact(r):
    ok(f"sickness/{r['id']}/contact",teacher="Tester",outcome="connected",parent_name="Demo",condition="test",
       submission_id="case",child_id=r["child_id"],date=r["date"],event_id=r["event_id"],demo_epoch=r["demo_epoch"])

def sick_cases():
    reset()
    leave(A,A)
    leave(D,D)
    old=rows()[-1]
    leave(B,B)
    ok("attendance/confirm",date=F)
    ok("attendance/exception",child_id=1,date=F,scope="full",leave_type="sick",reason="NEW")
    out["reuse"]=dict(old=[old["date"],old["child_id"],old["event_id"],old["demo_epoch"]],
                      before=view(1,"2026-10"),http=returned(old),after=view(1,"2026-10"))
    reset()
    leave(A,A)
    leave(D,D)
    old=rows()[-1]
    leave(B,B)
    reset()
    out["reuse_after_reset"]=dict(old=[old["child_code"],old["event_id"]],before=view(2),
        http=post(f"sickness/event/{old['event_id']}/return").status_code,after=view(2))
    reset()
    day(D,False)
    hidden=rows(3)[0]
    http=returned(hidden)
    day(D,True)
    out["closed"]=dict(in_form=hidden["in_formal_report"],http=http,restored=view(3))
    reset()
    leave(A,D)
    contact(rows()[0])
    out["workday_before"]=view()
    day(B,False)
    out["workday_after"]=view()
    day(B,True)
    out["workday_restored"]=view()
    reset()
    leave(A,B)
    out["automatic"]=view()
    reset()
    leave(A,D)
    contact(rows()[0])
    assert returned(rows()[-1])==200
    out["manual_before"]=view()
    day(B,True)
    out["manual_after"]=view()
    reset()
    ok("attendance/exception",child_id=1,date=D,scope="full",leave_type="sick",reason="NEW")
    before=rows()[0]["reason"]
    ok("attendance/confirm",date=D)
    out["repeat_confirm"]=[before,rows()[0]["reason"]]

def assess(k,m,n):
    return post("afterschool/assess",child_id=k,month=m,count=n,zero_confirmed=(n==0)).status_code

def totals(m):
    report=get("reports/09?month="+m)
    return dict(total=report["total_cents"],finalizable=report["finalizable"],
                codes=[x["child_code"] for x in report["rows"]],
                ledger=[[x["child_code"],x["diff_cents"]] for x in get("refunds?month="+m)["adjustments"] if x["category"]=="afterschool"])

def finance_cases():
    for name,start,end in [("empty","2026-09-10","2026-09-10"),("unknown","2026-09-01","")]:
        reset(True)
        res=post("children",code="K05",name="Demo",afterschool_enrolled=True,afterschool_paid=True,
                 refund_account_verified="verified",status="left",enroll_date=start,exit_date=end)
        if res.status_code!=200:
            out[name]={"create_http":res.status_code}
            continue
        roster_days=sum(any(r["child_code"]=="K05" for r in get(f"attendance/day?date=2026-09-{d:02}")["rows"]) for d in range(1,26))
        out[name]=dict(roster_days=roster_days,before=totals(M),
                       table04=[r["assess_label"] for r in get("reports/04?month="+M)["rows"] if r["child_code"]=="K05"],
                       http=assess(5,M,19),after=totals(M))
    reset(True)
    for i in (3,4):
        assert assess(i,N,21)==200
    out["retroactive"]=dict(before=totals(N),http=edit(4,status="left",exit_date="2026-10-20"),after=totals(N))
    reset(True)
    assert edit(1,status="left",exit_date="2026-12-01")==200
    out["future_exit"]=dict(in_roster=any(r["child_id"]==1 for r in get("attendance/day?date="+D)["rows"]),
        exception_http=post("attendance/exception",child_id=1,date=D,scope="full",leave_type="sick",reason="test").status_code,
        leave_http=post("leaves",child_id=1,start=D,end=D,scope="full",leave_type="sick",reason="test",receiver="Tester").status_code)
    for first in (False,True):
        reset(True)
        def shift():
            day("2026-09-04",False)
            day("2026-09-26",True)
        if first:
            shift()
        for a,b in (("02","03"),("07","08")):
            leave(M+"-"+a,M+"-"+b,"personal")
        if not first:
            shift()
        for d in (D,"2026-09-26"):
            ok("attendance/confirm",date=d)
        data=get("refunds?month="+M)
        result=dict(hold=data["hold"],pending=data["pending_dates"],
                    ledger=sum(r["diff_cents"] for r in data["adjustments"] if r["child_code"]=="K01" and r["category"]=="meal"))
        for code in ("07","08","10"):
            r=get("reports/"+code+"?month="+M)
            result[code]=[{k:v for k,v in x.items() if k in ("segment_code","days","dates","amount_cents","range_text","days_text")}
                          for x in r.get("rows",r.get("notes",[])) if x["child_code"]=="K01"]
        out["calendar_first" if first else "leave_first"]=result

with TestClient(app,raise_server_exceptions=False) as c:
    sick_cases()
    finance_cases()
    print(json.dumps(out,ensure_ascii=False,indent=2))
engine.dispose()
work.cleanup()
