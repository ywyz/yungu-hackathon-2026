"""在隔离的本地 Chrome、数据库和应用副本中重排响应。只调用合成数据 API，不连接任何打印设备。"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

async def inspect_ui(cdp,base):
    from browser_common import http_api
    from verify_leave_sickness_print import row_button_by_code
    capture="window.__paper=[];window.print=()=>window.__paper.push(document.getElementById('yjm-print-layer').textContent)"
    await cdp.send("Page.addScriptToEvaluateOnNewDocument",{"source":capture})
    async def click_note(n):
        await cdp.goto(base+"/#/leave",2)
        await cdp.reload(1.5)
        assert await row_button_by_code(cdp,"LS-000"+str(n),"请假条")
        await asyncio.sleep(0.7)
        assert await cdp.click_btn("打印预览（浏览器打印/另存 PDF）")
        await asyncio.sleep(0.7)
        print(n,await cdp.eval("window.__paper"),flush=True)
    def req(method,url,data=None):
        st,obj=http_api(base,method,"/api/"+url,data)
        assert st==200, [st,obj]
        return obj
    req('POST','demo/reset')
    req('PUT','settings/calendar-day',{'date':'2026-09-25','is_workday':False})
    print('Closed day')
    await click_note(5)
    await click_note(4)
    req('POST','demo/reset')
    row=req('GET','children')['rows'][2]
    req('PUT','children/3',row|{'status':'left','exit_date':'2026-09-25'})
    print('Exit on 9/25')
    await click_note(5)
    req('POST','demo/reset')
    req('POST','leaves',{'child_id':2,'start':'2026-09-25','end':'2026-09-25','scope':'full','leave_type':'sick','reason':'全天病假','receiver':'林老师'})
    print('Merged half into full')
    await click_note(4)

async def run(root,src):
    os.environ.update(YJM_R10_TMP=str(root/"browser"), YJM_DB_PATH=str(root/"main.db"),
                      YJM_VISITOR_MODE="0", YJM_VISITOR_DB_DIR=str(root/"visitors"))
    for item in ("backend/app","backend/migrations","frontend/dist","scripts/round10"):
        shutil.copytree(src/item,root/item,ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
    for item in ("backend/alembic.ini","fixtures/demo.json"):
        (root/item).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(src/item,root/item)
    tests=root/"scripts/round10"
    util=tests/"browser_common.py"
    original=util.read_text(encoding="utf-8-sig")
    original=original.replace('str(ROOT / "backend" / ".venv" / "Scripts" / "python.exe")',repr(sys.executable))
    original=original.replace('CHROME, "--headless=new",','CHROME, "--no-proxy-server","--host-resolver-rules=MAP ai.yungu.org ~NOTFOUND", "--headless=new",')
    util.write_text(original,encoding="utf-8")
    sys.path.insert(0,str(tests))
    from browser_common import start_uvicorn,stop_proc,AsyncCDP
    port=free_port()
    base=f'http://127.0.0.1:{port}'
    os.environ['R10_BASE']=base
    proc=start_uvicorn(port,root/"main.db",False,root/"visitors")
    try:
        cdp=await AsyncCDP.launch(free_port(),root/"profile")
        try:
            await inspect_ui(cdp,base)
        finally:
            await cdp.close()
    finally:
        stop_proc(proc)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix="yj11-ui-",ignore_cleanup_errors=True) as home:
        asyncio.run(run(Path(home),Path(__file__).resolve().parents[2] / "youjian-mingtian"))
