"""第十四轮追加验收。仅用临时副本、模拟库及临时 Chrome，不连接运行中的服务。"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

async def run(tmp):
    src = Path(__file__).resolve().parents[2] / "youjian-mingtian"
    for name in ("backend/app", "backend/migrations", "frontend/dist"):
        shutil.copytree(src/name, tmp/name, ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
    for name in ("backend/alembic.ini", "fixtures/demo.json", "scripts/round14/verify_round14_browser.py",
                 "scripts/round10/browser_common.py"):
        (tmp/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src/name, tmp/name)
    common = tmp/"scripts/round10/browser_common.py"
    common.write_text(common.read_text(encoding="utf-8").replace(
        'str(ROOT / "backend" / ".venv" / "Scripts" / "python.exe")', repr(sys.executable)), encoding="utf-8")
    os.environ.update(YJM_DB_PATH=str(tmp/"isolated.db"),YJM_VISITOR_MODE="0",
                      YJM_VISITOR_DB_DIR=str(tmp/"visitors"), YJM_R10_TMP=str(tmp/"logs"))
    sys.path.insert(0,str(tmp/"scripts/round14"))
    import verify_round14_browser as ui
    ui.bc.EV = tmp
    port=ui.free_port()
    base=f"http://127.0.0.1:{port}"
    proc=ui.start_uvicorn(port,tmp/"isolated.db",False,tmp/"visitors")
    cdp=None
    out={}
    def call(method, path, **data):
        status,response=ui.http_api(base,method,"/api/"+path,data or None)
        assert status==200,(path,status,response)
        return response
    def get(path):
        return call("GET",path)
    def post(path,**data):
        return call("POST",path,**data)
    def d(n):
        return f"2026-09-{n:02d}"
    def begin():
        post("demo/reset")
        for child in get("children")["rows"]:
            if child["id"] in (3,4):
                call("PUT",f"children/{child['id']}",**(child|dict(refund_account_verified="verified")))
        post("attendance/confirm",date=d(25))
    def calendar(n,active):
        call("PUT","settings/calendar-day",date=d(n),is_workday=active)
    def leave(a,b,kind="personal"):
        return post("leaves",child_id=1,start=d(a),end=d(b),scope="full",
                    leave_type=kind,reason="Test",receiver="Demo")
    def meal():
        result={}
        for n in (4,8,9):
            day=get("attendance/day?date="+d(n))
            child=next(x for x in day["rows"] if x["child_id"]==1)
            result[d(n)]=[day["confirmed"],child["am"],child["pm"],child["category"]]
        for code in ("07","08","10"):
            data=get("reports/"+code+"?month=2026-09")
            result[code]=[{k:v for k,v in x.items() if k in
                           ("segment_code","dates","amount_cents","days","days_text","range_text","leave_type")}
                          for x in data.get("rows",data.get("notes",[])) if x["child_code"]=="K01"]
        rf=get("refunds?month=2026-09")
        result.update(hold=rf["hold"],pending=rf["pending_dates"],
                      ledger=sum(x["diff_cents"] for x in rf["adjustments"]
                                 if x["child_code"]=="K01" and x["category"]=="meal"))
        return result
    def sick():
        rep=get("reports/11?month=2026-09")
        todo=get("overview?date="+d(25))["todos"]
        return dict(rows=[[r[k] for k in ("date","event_id","status","connected")]
                         for r in rep["rows"] if r["child_id"]==1],
                    home_pending=[x["child_code"] for x in todo["pending_contact_children"]],
                    report_pending=[x["child_code"] for x in rep["stats"]["pending_contact_children"]])
    async def shot(name):
        folder=os.getenv("YJM_REVIEW14_CAPTURES")
        if folder:
            path=Path(folder)/name
            if not path.exists():
                shutil.copyfile(await cdp.shot(name),path)
    try:
        cdp=await ui.AsyncCDP.launch(ui.free_port(),tmp/"profile",
             extra_flags=["--no-proxy-server","--host-resolver-rules=MAP ai.yungu.org ~NOTFOUND"])
        await cdp.send("Page.addScriptToEvaluateOnNewDocument",{"source":ui.CAPTURE_JS})
        for key,expected in (("original", [3,8]),("calendar_first",[3,8]),("extend",[3,8,9]),
                             ("restore_day",[3]),("change_type",[3,8])):
            begin()
            if key=="calendar_first":
                calendar(4,False)
            first=leave(2,3)
            leave(7,8)
            if key!="calendar_first":
                calendar(4,False)
            path=f"leaves/{first['id']}/"
            if key=="extend":
                post(path+"extend",end_date=d(9))
            elif key=="restore_day":
                post(path+"correct",action="restore_days",dates=[d(8)],reason="early")
            elif key=="change_type":
                post(path+"correct",action="change_type",leave_type="sick",reason="correction")
            closed=meal()
            calendar(4,True)
            post("attendance/confirm",date=d(4))
            r=meal()
            dates=[d(i) for i in expected]
            ok=(r["ledger"]==1000*len(dates) and len(r["08"])==1 and r["08"][0]["dates"]==dates
                and r["08"][0]["amount_cents"]==1000*len(dates) and not r["hold"] and not r["pending"])
            out[key]=dict(closed=closed,restored=r,expected_dates=dates,ok=ok)
            if key=="calendar_first":
                await cdp.goto(base+"/#/print/08?month=2026-09",2.6)
                out[key]["printed"]=await cdp.eval(
                    "Array.from(document.querySelectorAll('#yjm-print-layer tr')).map(t=>t.innerText).find(x=>x.includes('K01'))")
                await shot("meal.png")
        for connected in (True,False):
            begin()
            leave(23,25,"sick")
            r=next(r for r in get("sickness?month=2026-09")["rows"] if r["child_id"]==1 and r["date"]==d(23))
            if connected:
                post(f"sickness/{r['id']}/contact",teacher="Demo",parent_name="Demo",outcome="connected",
                     condition="test",submission_id="review14",child_id=1,date=d(23),event_id=r["event_id"],
                     demo_epoch=r["demo_epoch"])
            calendar(24,False)
            await cdp.goto(base+"/#/sickness",1.6)
            await cdp.reload(2.1)
            assert await cdp.click_js(ui._row_btn_expr(d(25),"幼儿甲","返园"))
            await asyncio.sleep(0.7)
            assert await cdp.click_btn("确认返园",exact=True)
            await asyncio.sleep(1.6)
            before=sick()
            assert len(before["rows"])==2 and all(x[2]=="returned" for x in before["rows"])
            calendar(24,True)
            after=sick()
            post("attendance/confirm",date=d(24))
            again=sick()
            count=len(get(f"sickness/{r['id']}/contacts")["rows"])
            ok=all(len(data["rows"])==3 and len({x[1] for x in data["rows"]})==1
                   and all(x[2]=="returned" for x in data["rows"])
                   and "K01" not in data["home_pending"] and "K01" not in data["report_pending"]
                   for data in (after,again)) and count==int(connected)
            key="contacted" if connected else "uncontacted"
            out[key]=dict(returned=before,restored=after,reconfirmed=again,contacts=count,ok=ok)
            if connected:
                await cdp.reload(2.1)
                out[key]["page"]=await cdp.eval("document.querySelector('#app').innerText.slice(0,490)")
                await shot("sickness.png")
    finally:
        try:
            if cdp is not None:
                await cdp.close()
        finally:
            ui.stop_proc(proc)
    return out

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="yj14-recheck-",ignore_cleanup_errors=True) as tmp:
        data=asyncio.run(run(Path(tmp)))
    print(json.dumps(data,ensure_ascii=False,indent=2))
    raise SystemExit(0 if all(r["ok"] for r in data.values()) else 1)
