"""第十五轮追加验收。仅用临时副本、模拟库及临时 Chrome，不连接运行中的服务。"""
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
        for n in (2,3,4,7,8):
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
        folder=os.getenv("YJM_REVIEW15_CAPTURES")
        if folder:
            path=Path(folder)/name
            if not path.exists():
                shutil.copyfile(await cdp.shot(name),path)
    try:
        cdp=await ui.AsyncCDP.launch(ui.free_port(),tmp/"profile",
             extra_flags=["--no-proxy-server","--host-resolver-rules=MAP ai.yungu.org ~NOTFOUND"])
        await cdp.send("Page.addScriptToEvaluateOnNewDocument",{"source":ui.CAPTURE_JS})
        # 相同考勤、同一名幼儿、同一园历。独立改变输入方式和改休顺序。
        for mode in ("pairs","split_first","split_last","daily"):
            for early in (False,True):
                begin()
                if early:
                    calendar(4,False)
                for a in (2,7):
                    if mode=="daily" or mode==("split_first" if a==2 else "split_last"):
                        for n in (a,a+1):
                            post("attendance/exception",child_id=1,date=d(n),scope="full",
                                 leave_type="personal",reason="Test",receiver="Demo")
                    else:
                        leave(a,a+1)
                if not early:
                    calendar(4,False)
                closed=meal()
                calendar(4,True)
                post("attendance/confirm",date=d(4))
                r=meal()
                key=mode+("_calendar_first" if early else "_leave_first")
                ok=(r["ledger"]==2000 and len(r["08"])==1 and r["08"][0]["dates"]==[d(3),d(8)]
                    and r["08"][0]["amount_cents"]==2000 and not r["hold"] and not r["pending"]
                    and r[d(4)]==[True,"present","present","full_present"]
                    and sorted(x["dates"] for x in r["07"])==[[d(3)],[d(8)]]
                    and [x["days_text"] for x in r["10"]]==["2","2"]
                    and closed["ledger"]==3000)
                out[key]=dict(closed_cents=closed["ledger"],restored=r,ok=ok)
                if mode=="daily":
                    await cdp.goto(base+"/#/print/08?month=2026-09",1.8)
                    await cdp.reload(2.1)
                    out[key]["printed"]=await cdp.eval(
                        "Array.from(document.querySelectorAll('#yjm-print-layer tr')).map(t=>t.innerText).find(x=>x.includes('K01'))")
                    await shot(key+".png")

        # 确认实际返园，随后撤下原日期的全日病假，登记当天下午真实发生的新病缺。
        for connected in (False,True):
            begin()
            seg=leave(23,25,"sick")
            def last_row():
                return next(r for r in get("sickness?month=2026-09")["rows"]
                            if r["child_id"]==1 and r["date"]==d(25))
            r=last_row()
            if connected:
                post(f"sickness/{r['id']}/contact",teacher="Demo",parent_name="Demo",outcome="connected",
                     condition="test",submission_id="review15",child_id=1,date=d(25),event_id=r["event_id"],
                     demo_epoch=r["demo_epoch"])
            calendar(24,False)
            await cdp.goto(base+"/#/sickness",1.5)
            await cdp.reload(1.6)
            assert await cdp.click_js(ui._row_btn_expr(d(25),"幼儿甲","返园"))
            await asyncio.sleep(0.7)
            assert await cdp.click_btn("确认返园",exact=True)
            await asyncio.sleep(1.4)
            calendar(24,True)
            post("attendance/confirm",date=d(24))
            before=sick()
            assert len(before["rows"])==3 and all(x[2]=="returned" for x in before["rows"])
            post(f"leaves/{seg['id']}/correct",action="restore_days",dates=[d(25)],reason="上午返园")
            corrected=sick()
            await cdp.goto(base+"/#/attendance",1.6)
            await cdp.reload(1.8)
            assert await cdp.click_js(ui._row_btn_expr("K01","幼儿甲","登记例外"))
            await asyncio.sleep(0.6)
            assert await cdp.click_js("Array.from(document.querySelectorAll('.el-dialog label.el-radio')).find(x=>x.innerText.trim()==='下午')")
            assert await cdp.set_input(ui._dialog_reason_input_expr(),"PM NEW")
            assert await cdp.click_btn("保存例外",exact=True)
            await asyncio.sleep(1.4)
            day=next(x for x in get("attendance/day?date="+d(25))["rows"] if x["child_id"]==1)
            assert day["am"]=="present" and day["pm"]=="sick", day
            after=sick()
            post("attendance/confirm",date=d(25))
            again=sick()
            info=last_row()
            history=get(f"sickness/{r['id']}/contacts")["rows"]
            ok=all(len(v["rows"])==3 and all(x[2]=="returned" for x in v["rows"][:2])
                   and v["rows"][2][1]!=v["rows"][0][1] and v["rows"][2][2:]==["tracking",False]
                   and "K01" in v["home_pending"] and "K01" in v["report_pending"] for v in (after,again))
            key="prior_call" if connected else "no_call"
            out[key]=dict(original=before,corrected=corrected,day=day,new_reason=info["reason"],
                          row_before=r["id"],row_after=info["id"],history_count=len(history),
                          after=after,reconfirmed=again,ok=ok)
            await cdp.goto(base+"/#/sickness",1.7)
            await cdp.reload(1.6)
            out[key]["page"]=await cdp.eval("document.querySelector('#app').innerText.slice(0,770)")
            await shot(key+".png")
    finally:
        try:
            if cdp is not None:
                await cdp.close()
        finally:
            ui.stop_proc(proc)
    return out

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="yj15-recheck-",ignore_cleanup_errors=True) as tmp:
        data=asyncio.run(run(Path(tmp)))
    print(json.dumps(data,ensure_ascii=False,indent=2))
    raise SystemExit(0 if all(r["ok"] for r in data.values()) else 1)
