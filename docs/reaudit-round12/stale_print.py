"""在隔离的 Chrome 中打开旧窗口，另发重置或续假请求。只调用合成数据 API，不连接任何打印设备。"""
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
    def req(method,url,data=None):
        st,obj=http_api(base,method,"/api/"+url,data)
        assert st==200, [st,obj]
        return obj
    async def setup(k):
        req("POST","demo/reset")
        r=req("POST","leaves",dict(child_id=k,start="2026-09-25",end="2026-09-25",scope="full",reason="K0"+str(k)+"-printed-test",leave_type="sick",receiver="林老师"))
        n=req("GET",f"leaves/{r['id']}/note")
        print("created",n["child_name"],n["segment_id"],n["segment_code"],n["demo_epoch"],n["content_version"],flush=True)
    async def load():
        await cdp.goto(base+"/#/leave",1)
        await cdp.reload(1.6)
    async def click(label, exact=False):
        assert await cdp.click_btn(label,exact=exact),label
        await asyncio.sleep(0.7)
    await setup(1)
    await load()
    assert await row_button_by_code(cdp,"LS-0006","更正")
    await asyncio.sleep(.6)
    print("before correction",await cdp.eval("document.querySelector('.el-dialog').innerText"),flush=True)
    await setup(4)
    await cdp.eval("""(()=>{const n=document.querySelector('.el-dialog textarea');const s=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;s.call(n,'correct-old');n.dispatchEvent(new Event('input',{bubbles:true}));})()""")
    await click("确认更正")
    print("after correction",[(x["child_code"],x["leave_type"],x["code"]) for x in req("GET","leaves?month=2026-09")["rows"] if x["id"]==6],flush=True)
    await setup(1)
    await load()
    assert await row_button_by_code(cdp,"LS-0006","请假条")
    await asyncio.sleep(0.7)
    print("before",await cdp.eval("document.querySelector('.el-drawer').innerText"),flush=True)
    await setup(4)
    await click("打印预览（浏览器打印/另存 PDF）")
    print("single print",await cdp.eval("window.__paper"),flush=True)
    await click("确认打印成功")
    await click("确认",True)
    print("after",req("GET","leaves/6/note")["print_status"],flush=True)
    await setup(1)
    await load()
    await click("批量打印待打假条")
    await click("建立打印批次")
    await setup(4)
    await click("打印预览（浏览器打印/另存 PDF，不记成功）")
    print("batch print",await cdp.eval("window.__paper"),flush=True)
    await setup(1)
    await load()
    await click("批量打印待打假条")
    await click("建立打印批次")
    req("POST","leaves/3/extend",dict(end_date="2026-09-25"))
    print("current after extend",req("GET","leaves/3/note")["days_count"],flush=True)
    await click("打印预览（浏览器打印/另存 PDF，不记成功）")
    print("batch old ver print",await cdp.eval("window.__paper"),flush=True)

    await setup(1)
    await load()
    await click("批量打印待打假条")
    print("selected old",await cdp.eval("document.querySelector('.el-dialog').innerText"),flush=True)
    await setup(4)
    await click("建立打印批次")
    print("batch dialog",await cdp.eval("document.querySelector('.el-dialog').innerText"),flush=True)
    await click("打印预览（浏览器打印/另存 PDF，不记成功）")
    print("batch old selection",await cdp.eval("window.__paper"),flush=True)
    await setup(1)
    old=req("GET","leaves/6/note")
    await setup(4)
    new=req("GET","leaves/6/note")
    print("old/new",old["child_name"],new["child_name"],flush=True)
    print("extended",req("POST","leaves/6/extend",dict(end_date="2026-10-09")),flush=True)
    print("affected",req("GET","leaves/6/note")["child_name"], req("GET","leaves/6/note")["range_text"],flush=True)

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
    with tempfile.TemporaryDirectory(prefix="yj12-ui-",ignore_cleanup_errors=True) as home:
        asyncio.run(run(Path(home),Path(__file__).resolve().parents[2] / "youjian-mingtian"))
