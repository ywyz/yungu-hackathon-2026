"""在全新隔离临时库中复验第十三轮。仅采集虚构数据，不写入项目数据库。"""
from pathlib import Path
import json
import os
import shutil
import sys
import tempfile

def run(root):
    src = Path(__file__).resolve().parents[2] / "youjian-mingtian"
    for part in ["backend/app", "backend/migrations"]:
        shutil.copytree(src/part, root/part, ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
    for part in ["fixtures/demo.json", "backend/alembic.ini"]:
        (root/part).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src/part, root/part)
    os.environ.update(YJM_DB_PATH=str(root/"synthetic.db"), YJM_VISITOR_MODE="0",
                      YJM_VISITOR_DB_DIR=str(root/"visitors"))
    sys.path.insert(0, str(root/"backend"))
    from app.main import app
    from app.classroom.db import engine
    from fastapi.testclient import TestClient

    assert Path(engine.url.database).resolve() == root/"synthetic.db"
    m = "2026-09"
    def d(n):
        return f"{m}-{n:02d}"

    def api(method, path, **kw):
        r = c.request(method, "/api/"+path, json=kw if kw else None)
        r.raise_for_status()
        return r.json()

    def begin():
        api("POST", "demo/reset")
        for child in api("GET", "children")["rows"]:
            if child["id"] in (3,4):
                child["refund_account_verified"] = "verified"
                api("PUT", f"children/{child['id']}", **child)
        api("POST", "attendance/confirm", date=d(25))

    def leave(a,b,kind="personal"):
        return api("POST", "leaves", child_id=1, start=d(a), end=d(b), scope="full",
                   leave_type=kind, reason=kind, receiver="Demo")

    def calendar(n,active):
        api("PUT", "settings/calendar-day", date=d(n), is_workday=active)

    def snapshot():
        result = {}
        for n in (4,7):
            day = api("GET", "attendance/day?date="+d(n))
            k = next(x for x in day["rows"] if x["child_code"]=="K01")
            result[d(n)] = [day["confirmed"], k["am"], k["pm"], k["category"]]
        for code in ("07","08","10"):
            data = api("GET", "reports/"+code+"?month="+m)
            result[code]=[{k:v for k,v in x.items() if k in
                           ("segment_code","dates","amount_cents","days","days_text","range_text","leave_type")}
                          for x in data.get("rows", data.get("notes",[])) if x["child_code"]=="K01"]
        rf=api("GET", "refunds?month="+m)
        result.update(hold=rf["hold"], pending=rf["pending_dates"],
                      ledger=sum(x["diff_cents"] for x in rf["adjustments"]
                                 if x["child_code"]=="K01" and x["category"]=="meal"))
        return result

    def follow():
        r=api("GET","reports/11?month="+m)
        return {"rows":[[x[k] for k in ("date","event_id","status","connected")]
                        for x in r["rows"] if x["child_id"]==1],
                "pending":[x["child_code"] for x in r["stats"]["pending_contact_children"]]}

    results={}
    with TestClient(app) as c:
        for case in ("two_leaves", "explicit_return", "different_types"):
            begin()
            if case=="two_leaves":
                leave(2,3)
                leave(7,8)
            elif case=="explicit_return":
                seg = leave(2,8)
                api("POST", f"leaves/{seg['id']}/correct", action="restore_days",
                    dates=[d(4)], reason="returned")
            else:
                leave(2,3)
                leave(4,7,"sick")
                leave(8,9)
            history = {"before":snapshot()}
            days = [4,7] if case=="different_types" else [4]
            for n in days:
                calendar(n,False)
            history["closed"]=snapshot()
            for n in days:
                calendar(n,True)
                api("POST","attendance/confirm",date=d(n))
            history["restored"]=snapshot()
            results[case]=history
        for connected in (False,True):
            begin()
            leave(23,25,"sick")
            def row(n):
                return next(x for x in api("GET","sickness?month="+m)["rows"]
                            if x["child_id"]==1 and x["date"]==d(n))
            if connected:
                r=row(23)
                api("POST", f"sickness/{r['id']}/contact", teacher="Teacher", outcome="connected",
                    parent_name="Demo",condition="test",submission_id="probe",
                    child_id=1,date=r["date"],event_id=r["event_id"],demo_epoch=r["demo_epoch"])
            calendar(24,False)
            r=row(25)
            assert r["in_formal_report"]
            history={"before":follow()}
            response=c.post(f"/api/sickness/event/{r['event_id']}/return",
                            json=dict(child_id=1,demo_epoch=r["demo_epoch"]))
            history.update(status=response.status_code, response=response.json(), after=follow())
            results["contacted" if connected else "uncontacted"]=history
        for flag in ("afterschool_paid","afterschool_enrolled"):
            begin()
            for date in api("GET","refunds?month=2026-11")["pending_dates"]:
                api("POST","attendance/confirm",date=date)
            for cid in (3,4):
                api("POST","afterschool/assess",child_id=cid,month="2026-11",count=21,zero_confirmed=False)
            def charges():
                month="2026-11"
                report=api("GET","reports/09?month="+month)
                ledger=api("GET","refunds?month="+month)["adjustments"]
                return dict(total=report["total_cents"],finalizable=report["finalizable"],
                            attendance_pending=report["attendance_pending"],total_pending=report["total_pending"],
                            codes=[r["child_code"] for r in report["rows"]],
                            ledger=[[x["child_code"],x["diff_cents"]] for x in ledger if x["category"]=="afterschool"])
            child=next(x for x in api("GET","children")["rows"] if x["id"]==4)
            history={"before":charges()}
            for active in (False,True):
                response=c.put("/api/children/4",json=child|{flag:active})
                history[str(active)]={"http":response.status_code,**charges()}
            results[flag]=history
        for initial in ("FIRST",""):
            begin()
            def reasons():
                return [x["reason"] for x in api("GET","reports/11?month="+m)["rows"] if x["child_id"]==1]
            edits=[]
            for new_value in (initial,"REVISED"):
                response=c.post("/api/attendance/exception",json=dict(child_id=1,date=d(25),scope="full",
                                                                     leave_type="sick",reason=new_value))
                edits.append((new_value,response.status_code,reasons()))
            api("POST","attendance/confirm",date=d(25))
            results["reason_"+(initial or "empty")]=dict(saves=edits,reconfirmed=reasons())
        api("POST","demo/reset")
        seg=leave(24,24,"sick")
        r=next(x for x in api("GET","sickness?month="+m)["rows"] if x["child_id"]==1)
        history={"original":follow()}
        api("POST", f"leaves/{seg['id']}/extend",end_date=d(25))
        api("POST", f"leaves/{seg['id']}/correct",action="restore_days",dates=[d(24)],reason="returned")
        history["before"]=follow()
        resp=c.post(f"/api/sickness/event/{r['event_id']}/return",json=dict(child_id=1,demo_epoch=r["demo_epoch"]))
        history.update(status=resp.status_code,response=resp.json(),after=follow())
        results["corrected_target"]=history
    engine.dispose()
    return results

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="yj13-review-",ignore_cleanup_errors=True) as path:
        print(json.dumps(run(Path(path)),ensure_ascii=False,indent=2))
