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

async def inspect_ui(cdp, base):
    from browser_common import http_api
    from verify_leave_sickness_print import row_button_by_code, select_radios_and_confirm
    pause = asyncio.sleep
    held = []
    urls = []
    guard = {"target": "/3/note"}
    async def intercept(p):
        url = p["url"].split("/api/")[-1]
        urls.append(url)
        if url.endswith(guard["target"]) and not held:
            held.append(p["request_id"])
            return True
        return False
    async def release():
        await cdp.cont(held.pop())
        await pause(0.8)
    async def click(label):
        if not await cdp.click_btn(label):
            raise ValueError(label)
        await pause(0.5)
    def post(path, body=None):
        st, _ = http_api(base, "POST", "/api/" + path, body)
        assert st == 200
    post("demo/reset")
    await cdp.goto(base+"/#/leave", 2)
    await cdp.enable_api_intercept("*api/*",intercept)
    assert await row_button_by_code(cdp, "LS-0003", "请假条")
    assert held
    assert await row_button_by_code(cdp, "LS-0004", "请假条")
    await pause(0.8)
    await release()
    out = {"single_title":await cdp.eval('document.querySelector(".el-drawer__title").innerText')}
    await click("确认打印成功")
    assert await cdp.click_btn("确认",exact=True)
    await pause(0.9)
    out["post_print"] = [x for x in urls if x.endswith("/print")]
    print(json.dumps(out,ensure_ascii=False),flush=True)
    await cdp.disable_fetch()
    post("demo/reset")
    await cdp.reload(2)
    guard['target']="/confirm"
    await cdp.enable_api_intercept("*api/*",intercept)
    await click("批量打印待打假条")
    await click("建立打印批次")
    summary = """(()=>({id:document.querySelector(".el-dialog .el-descriptions__content").innerText,
        pages:[...document.querySelectorAll(".el-dialog .el-table__body tr")].map(r=>r.innerText.match(/LS-\\d+/g))}))()"""
    state_a=await cdp.eval(summary)
    assert await select_radios_and_confirm(cdp, "成功", None)
    await pause(0.5)
    assert held
    await click("返回队列")
    if await cdp.eval("document.querySelectorAll('.el-dialog .el-table__body input:checked').length===0"):
        assert await cdp.click_js("document.querySelector('.el-dialog .el-table__header .el-checkbox')")
    assert await cdp.click_js("document.querySelector('.el-dialog .el-table__body tr .el-checkbox')")
    await click("建立打印批次")
    state_b=await cdp.eval(summary)
    await release()
    print(json.dumps({"batch_a":state_a,"batch_b":state_b,"batch_b_after_a":await cdp.eval(summary)},ensure_ascii=False),flush=True)
    await cdp.disable_fetch()
    post("demo/reset")
    post("attendance/confirm", {"date":"2026-09-25"})
    await cdp.goto(base+"/#/sickness",1)
    await cdp.reload(2)
    guard["target"]="/contacts"
    await cdp.enable_api_intercept("*api/*",intercept)
    await click("联系记录")
    assert held
    await cdp.eval("document.querySelector('.el-date-editor .el-range__close-icon').click()")
    await pause(0.5)
    await release()
    print(json.dumps(await cdp.eval("""(()=>({dates:[...document.querySelectorAll(".el-range-input")].map(x=>x.value),
        modal:[...document.querySelectorAll(".el-dialog__title")].filter(x=>x.getBoundingClientRect().width>0).map(x=>x.innerText)}))()"""),ensure_ascii=False))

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
    with tempfile.TemporaryDirectory(prefix="yj10-ui-",ignore_cleanup_errors=True) as home:
        asyncio.run(run(Path(home),Path(__file__).resolve().parents[2]/"youjian-mingtian"))
