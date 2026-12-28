# -*- coding: utf-8 -*-
"""第十轮浏览器/隔离服务验证公共工具：异步 CDP、可控 Fetch 延迟、真实点击、PDF 输出。"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import websockets.asyncio.client as ws_async

ROOT = Path(__file__).resolve().parents[2]
EV = ROOT / "docs" / "round10-evidence"
TMP_ROOT = Path(os.environ.get("YJM_R10_TMP", r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round10"))
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EV.mkdir(parents=True, exist_ok=True)
TMP_ROOT.mkdir(parents=True, exist_ok=True)


def http_api(base: str, method: str, path: str, body: dict | None = None,
             visitor: str | None = None, timeout: float = 30):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if visitor:
        headers["X-YJM-Visitor"] = visitor
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw}


def wait_http(url: str, timeout: float = 40) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"服务未就绪：{url}")


def start_uvicorn(port: int, db_path: Path, visitor_mode: bool = False,
                  visitor_dir: Path | None = None) -> subprocess.Popen:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "YJM_DB_PATH": str(db_path),
        "YJM_VISITOR_MODE": "1" if visitor_mode else "0",
        "YJM_VISITOR_DB_DIR": str(visitor_dir or (db_path.parent / "visitors")),
        "PYTHONIOENCODING": "utf-8",
    })
    log_path = TMP_ROOT / f"uvicorn-{port}-{int(time.time()*1000)}.log"
    fh = open(log_path, "wb")
    proc = subprocess.Popen([
        str(ROOT / "backend" / ".venv" / "Scripts" / "python.exe"),
        "-m", "uvicorn", "app.main:app", "--app-dir", str(ROOT / "backend"),
        "--host", "127.0.0.1", "--port", str(port),
    ], cwd=str(ROOT / "backend"), env=env, stdout=fh, stderr=subprocess.STDOUT)
    proc._log_fh = fh  # type: ignore[attr-defined]
    try:
        wait_http(f"http://127.0.0.1:{port}/api/health")
    except Exception:
        stop_proc(proc)
        raise
    return proc


def stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    # 仅终止本脚本自行启动的进程树
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                   capture_output=True, timeout=20)
    try:
        proc.wait(timeout=10)
    except Exception:
        pass
    fh = getattr(proc, "_log_fh", None)
    if fh:
        try:
            fh.close()
        except Exception:
            pass


class AsyncCDP:
    def __init__(self, ws, page_url: str):
        self.ws = ws
        self._id = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.handlers: dict[str, list] = {}
        self._tasks: set[asyncio.Task] = set()
        self.paused: dict[str, dict] = {}
        self.external_blocked: list[str] = []
        self.net_requests: list[dict] = []
        self.page_url = page_url
        self._reader = asyncio.create_task(self._loop())

    @classmethod
    async def launch(cls, cdp_port: int, user_dir: Path, url: str = "about:blank",
                     extra_flags: list[str] | None = None):
        user_dir.mkdir(parents=True, exist_ok=True)
        flags = [
            CHROME, "--headless=new", f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={user_dir}", "--no-first-run", "--no-default-browser-check",
            "--disable-gpu", "--no-sandbox", "--window-size=1440,1100",
            *(extra_flags or []), url,
        ]
        proc = subprocess.Popen(flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 30
        targets = None
        while time.time() < end:
            try:
                targets = json.loads(urllib.request.urlopen(
                    f"http://127.0.0.1:{cdp_port}/json", timeout=2).read().decode())
                if any(t["type"] == "page" for t in targets):
                    break
            except Exception:
                time.sleep(0.2)
        if not targets:
            proc.terminate()
            raise RuntimeError("Chrome CDP 未启动")
        page = next(t for t in targets if t["type"] == "page")
        ws = await ws_async.connect(page["webSocketDebuggerUrl"], max_size=50 * 1024 * 1024)
        cdp = cls(ws, page["url"])
        cdp.chrome_proc = proc  # type: ignore[attr-defined]
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Network.enable")
        await cdp.send("Network.setBlockedURLs", {"urls": ["*ai.yungu.org*", "*tracker.js*"]})
        # 安装真实 fetch 记录器并默认拦截外部统计请求
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": r"""
window.__fetchLog = [];
(function(){
  if (window.__origFetch) return;
  const orig = window.fetch;
  window.__origFetch = orig;
  window.fetch = async function(...args){
    const u = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    const init = args[1] || {};
    const rec = {url: String(u), method: init.method || (args[0] && args[0].method) || 'GET',
                 body: init.body !== undefined ? String(init.body) : null, ts: Date.now()};
    window.__fetchLog.push(rec);
    try {
      const res = await orig.apply(this, args);
      rec.status = res.status;
      res.clone().text().then(t => { rec.response = t.slice(0, 4000); }).catch(()=>{});
      return res;
    } catch (e) { rec.error = String(e); throw e; }
  };
})();
"""})
        cdp.intercept_cb = None
        cdp.on("Fetch.requestPaused", cdp._dispatch_paused)
        return cdp

    def on(self, method: str, cb) -> None:
        self.handlers.setdefault(method, []).append(cb)

    async def _loop(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg and msg["id"] in self.pending:
                    fut = self.pending.pop(msg["id"])
                    if not fut.done():
                        fut.set_result(msg)
                elif "method" in msg:
                    if msg["method"] == "Network.requestWillBeSent":
                        rq = msg["params"]["request"]
                        self.net_requests.append({"requestId": msg["params"]["requestId"],
                                                  "type": msg["params"].get("type"),
                                                  "url": rq.get("url", ""), "headers": dict(rq.get("headers", {})),
                                                  "method": rq.get("method", "GET")})
                        if len(self.net_requests) > 1000:
                            self.net_requests = self.net_requests[-500:]
                    elif msg["method"] == "Network.requestWillBeSentExtraInfo":
                        rid = msg["params"]["requestId"]
                        extra = msg["params"].get("headers", {})
                        for item in reversed(self.net_requests):
                            if item.get("requestId") == rid:
                                item["headers"].update(extra)
                                break
                    for cb in self.handlers.get(msg["method"], []):
                        t = asyncio.create_task(cb(msg["params"]))
                        self._tasks.add(t)
                        t.add_done_callback(self._tasks.discard)
        except Exception:
            for fut in self.pending.values():
                if not fut.done():
                    fut.cancel()

    async def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self._id += 1
        mid = self._id
        fut = asyncio.get_event_loop().create_future()
        self.pending[mid] = fut
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        res = await asyncio.wait_for(fut, timeout=timeout)
        if "error" in res:
            raise RuntimeError(f"CDP {method} error: {res['error']}")
        return res.get("result", {})

    async def _dispatch_paused(self, p: dict):
        u = p["request"]["url"]
        info = {"request_id": p["requestId"], "url": u,
                "body": p["request"].get("postData"), "method": p["request"]["method"]}
        cb = self.intercept_cb
        handled = False
        if cb is not None:
            try:
                handled = bool(await cb(info))
            except Exception:
                handled = False
        if not handled:
            try:
                await self.cont(p["requestId"])
            except Exception:
                pass

    async def enable_api_intercept(self, url_pattern: str, on_request) -> None:
        """替换当前唯一的 API 拦截回调；on_request 返回 True 表示自行处理，False 立即放行。"""
        self.intercept_cb = on_request
        await self.send("Fetch.enable", {"patterns": [{"urlPattern": url_pattern, "requestStage": "Request"}]})

    async def cont(self, request_id: str):
        await self.send("Fetch.continueRequest", {"requestId": request_id})

    async def fail(self, request_id: str):
        await self.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "Failed"})

    async def fulfill(self, request_id: str, body_obj, status: int = 200):
        import base64 as b64
        raw = b64.b64encode(json.dumps(body_obj, ensure_ascii=False).encode("utf-8")).decode("ascii")
        await self.send("Fetch.fulfillRequest", {
            "requestId": request_id, "responseCode": status,
            "responseHeaders": [{"name": "Content-Type", "value": "application/json; charset=utf-8"}],
            "body": raw,
        })

    async def disable_fetch(self):
        # 放行所有仍挂起的请求后关闭 Fetch
        for rid in list(self.paused.keys()):
            try:
                await self.cont(rid)
            except Exception:
                pass
        self.paused.clear()
        try:
            await self.send("Fetch.disable")
        except Exception:
            pass
        self.intercept_cb = None

    async def goto(self, url: str, wait_s: float = 1.5):
        self.page_url = url
        await self.send("Page.navigate", {"url": url})
        await asyncio.sleep(wait_s)

    async def reload(self, wait_s: float = 2.5):
        await self.send("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(wait_s)

    async def hash_to(self, hash_path: str, wait_s: float = 0.8):
        await self.eval(f"window.location.hash = {json.dumps(hash_path)}")
        await asyncio.sleep(wait_s)

    async def eval(self, expr: str):
        r = await self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
        })
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS 异常: {r['exceptionDetails']}")
        return r.get("result", {}).get("value")

    async def fetch_log(self) -> list:
        return await self.eval("window.__fetchLog || []") or []

    async def clear_fetch_log(self):
        await self.eval("window.__fetchLog = []")

    async def click_rect(self, rect: dict) -> None:
        x, y = rect["x"], rect["y"]
        await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        for typ in ("mousePressed", "mouseReleased"):
            await self.send("Input.dispatchMouseEvent", {
                "type": typ, "x": x, "y": y, "button": "left", "clickCount": 1,
            })
        await asyncio.sleep(0.15)

    async def click_js(self, js_expr: str) -> bool:
        """真实鼠标坐标点击 JS 表达式定位的元素（滚动到可视区域后取中心点）。"""
        expr = (f"(function(){{var e={js_expr};if(!e)return null;"
                "e.scrollIntoView({block:'center',inline:'center'});"
                "var r=e.getBoundingClientRect();if(r.width<=0||r.height<=0)return null;"
                "return {x:r.left+r.width/2,y:r.top+r.height/2,w:r.width,h:r.height};})()")
        rect = await self.eval(expr)
        if not rect:
            return False
        await self.click_rect(rect)
        return True

    async def click_btn(self, text: str, scope: str = "document", exact: bool = False) -> bool:
        cmp_js = f"b.textContent.trim() === {json.dumps(text)}" if exact else f"b.textContent.indexOf({json.dumps(text)}) >= 0"
        js = (f"(function(){{var s={scope};var bs=s.querySelectorAll('button');"
              f"for(var i=0;i<bs.length;i++){{var b=bs[i];var pp=b.closest('.el-dialog,.el-drawer');"
              f"var st=getComputedStyle(b);if({cmp_js} && st.display!=='none' && b.getBoundingClientRect().width>0){{return b;}}}}"
              "return null;})()")
        return await self.click_js(js)

    async def js_click_btn(self, text: str) -> bool:
        return bool(await self.eval(
            f"(function(){{var bs=document.querySelectorAll('button');"
            f"for(var i=0;i<bs.length;i++){{if(bs[i].textContent.indexOf({json.dumps(text)})>=0){{bs[i].click();return true;}}}}"
            "return false;})()"))

    async def set_input(self, js_expr: str, value: str) -> bool:
        return bool(await self.eval(
            f"(function(){{var i={js_expr};if(!i)return false;"
            "var s=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
            f"s.call(i,{json.dumps(value)});"
            "i.dispatchEvent(new Event('input',{bubbles:true}));"
            "i.dispatchEvent(new Event('change',{bubbles:true}));"
            "return true;})()"))

    async def select_dropdown_option(self, label: str, select_index: int = 0) -> bool:
        opened = await self.click_js(f"document.querySelectorAll('.el-select__wrapper, .el-select')[{select_index}]")
        await asyncio.sleep(0.4)
        if not opened:
            opened = await self.eval(f"(function(){{var s=document.querySelectorAll('.el-select__wrapper, .el-select')[{select_index}];if(s){{s.click();return true;}}return false;}})()")
            await asyncio.sleep(0.4)
        for _ in range(8):
            ok = await self.click_js(
                f"(function(){{var its=document.querySelectorAll('.el-select-dropdown__item');"
                f"for(var i=0;i<its.length;i++){{if(its[i].textContent.trim()==={json.dumps(label)}){{"
                "var r=its[i].getBoundingClientRect();if(r.width>0&&getComputedStyle(its[i]).display!=='none')return its[i];}}"
                "return null;})()")
            if ok:
                await asyncio.sleep(0.6)
                shown = await self.eval(
                    "(function(){var w=document.querySelectorAll('.el-select__wrapper')[" + str(select_index) + "];var e=w?(w.querySelector('.el-select__placeholder')||w.querySelector('input')):null;return e?(e.textContent||e.value||'').trim():'';})()")
                if label in str(shown):
                    return True
            await self.eval(
                f"(function(){{var its=document.querySelectorAll('.el-select-dropdown__item');"
                f"for(var i=0;i<its.length;i++){{if(its[i].textContent.trim()==={json.dumps(label)}){{its[i].click();return true;}}}}"
                "return false;})()")
            await asyncio.sleep(0.4)
        return False

    async def shot(self, name: str) -> str:
        r = await self.send("Page.captureScreenshot", {"format": "png"})
        p = EV / name
        p.write_bytes(base64.b64decode(r["data"]))
        return str(p)

    async def pdf(self, name: str) -> Path:
        r = await self.send("Page.printToPDF", {
            "printBackground": True, "preferCSSPageSize": True,
            "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0,
        })
        p = EV / name
        p.write_bytes(base64.b64decode(r["data"]))
        return p

    async def close(self):
        try:
            await self.disable_fetch()
        except Exception:
            pass
        try:
            await self.ws.close()
        except Exception:
            pass
        proc = getattr(self, "chrome_proc", None)
        if proc is not None:
            stop_proc(proc)


async def print_url_pdf(url: str, name: str) -> Path:
    """独立 Chrome 进程输出独立打印路由 PDF（不调用 window.print，无实体打印）。"""
    out = EV / name
    prof = TMP_ROOT / f"pdf-prof-{name}-{int(time.time()*1000)}"
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
        f"--user-data-dir={prof}", "--window-size=1440,1100", "--no-pdf-header-footer",
        "--virtual-time-budget=15000", f"--print-to-pdf={out}", url,
    ], check=True, timeout=120, capture_output=True)
    return out
