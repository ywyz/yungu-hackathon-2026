"""U2/S4 病缺页浏览器实测：真实点击（日期区间选择、打印按钮、联系登记）+ 乱序/失败响应模拟。

前置：8319 隔离服务已启动。步骤：
1. 数据准备（API）：重置 + 确认 9/25 + 甲补 9/23 病缺。
2. 真实点击日期区间 [9/25, 9/25]：列表只有乙、丙（无甲），页眉为所选区间。
3. 打印预览 → 点击「打印/另存为 PDF」→ 捕获实际请求 /api/reports/11?date_from=2026-09-25&date_to=2026-09-25。
4. 乱序：扣住 9/25 请求、让 10 月请求失败、再放行迟到的 9/25 响应 → 不得沿用旧名单。
5. 清空区间 → 列表清空且不发起请求。
6. S4：真实点击「联系家长」登记甲接通、乙未接通 → J 列仍为接通老师，两条经过保留。
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.request

import websockets.sync.client as ws_sync

BASE = "http://127.0.0.1:8319"
CDP_PORT = 9231
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\chrome-u2"


def api(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0
        self.events: list[dict] = []
        self.paused: dict[int, dict] = {}
        self.requests: list[dict] = []

    def send(self, method: str, params: dict | None = None) -> dict:
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == mid:
                return msg
            self._on_event(msg)

    def _on_event(self, msg: dict) -> None:
        if "method" in msg:
            m = msg["method"]
            if m == "Fetch.requestPaused":
                p = msg["params"]
                self.paused[p["requestId"]] = p
            elif m == "Network.requestWillBeSent":
                self.requests.append({"url": msg["params"]["request"]["url"],
                                       "method": msg["params"]["request"]["method"]})
            else:
                self.events.append(msg)

    def drain(self, seconds: float = 1.0) -> None:
        end = time.time() + seconds
        while time.time() < end:
            try:
                msg = json.loads(self.ws.recv(timeout=max(0.05, end - time.time())))
                self._on_event(msg)
            except TimeoutError:
                break

    def continue_paused(self, request_id: int) -> None:
        self.send("Fetch.continueRequest", {"requestId": request_id})
        self.paused.pop(request_id, None)

    def fail_paused(self, request_id: int) -> None:
        self.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "Failed"})
        self.paused.pop(request_id, None)

    def eval_js(self, expr: str, await_promise: bool = False):
        r = self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": await_promise,
        })
        return r.get("result", {}).get("result", {}).get("value")

    def click(self, x: float, y: float) -> None:
        for typ in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", {
                "type": typ, "x": x, "y": y, "button": "left", "clickCount": 1,
            })

    def click_element(self, js_selector: str) -> bool:
        rect = self.eval_js(f"(function(){{var e={js_selector};if(!e)return null;"
                            f"var r=e.getBoundingClientRect();"
                            f"return {{x:r.left+r.width/2,y:r.top+r.height/2}};}})()")
        if not rect:
            return False
        self.click(rect["x"], rect["y"])
        return True

    def set_input(self, js_selector: str, value: str) -> bool:
        return bool(self.eval_js(
            f"(function(){{var i={js_selector};if(!i)return false;"
            f"var s=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
            f"s.call(i,{json.dumps(value)});"
            f"i.dispatchEvent(new Event('input',{{bubbles:true}}));"
            f"i.dispatchEvent(new Event('change',{{bubbles:true}}));return true;}})()"))

    def shot(self, name: str) -> None:
        shot = self.send("Page.captureScreenshot", {"format": "png"})
        with open(f"{EV}\\{name}", "wb") as f:
            f.write(base64.b64decode(shot["result"]["data"]))


def panel_open(cdp: CDP) -> bool:
    """面板可见（预渲染的隐藏 popper 不算打开）。"""
    return bool(cdp.eval_js(
        "(function(){var p=document.querySelector('.el-picker-panel');"
        "if(!p)return false;var r=p.getBoundingClientRect();"
        "return r.width>0&&r.height>0;})()"))


def open_date_panel(cdp: CDP) -> None:
    if not panel_open(cdp):
        assert cdp.click_element("document.querySelector('.el-date-editor')"), "打开日期区间失败"
    for _ in range(10):
        if panel_open(cdp):
            return
        time.sleep(0.4)
    assert False, "日期面板未能打开"


def click_day(cdp: CDP, side: int, day: str) -> bool:
    """side: 0 左月面板 / 1 右月面板；点击指定日的单元格（返回 td 元素由外层算坐标）。"""
    ok = cdp.click_element(
        f"(function(){{var ts=document.querySelectorAll('.el-date-table');"
        f"var t=ts[{side}];"
        f"if(!t)return null;var tds=t.querySelectorAll('td');"
        f"for (var i=0;i<tds.length;i++){{"
        f" var d=tds[i].querySelector('div');"
        f" if(d&&d.textContent.trim()==='{day}'&&!tds[i].className.match(/prev-month|next-month/)){{"
        f"  var r=tds[i].getBoundingClientRect();"
        f"  if(r.width>0&&r.height>0){{return tds[i];}}}}}}"
        f"return null;}})()")
    return ok


def select_single_day(cdp: CDP, day: str) -> None:
    """选同日区间 [day, day]：左面板点两次（第二次作为结束）。"""
    open_date_panel(cdp)
    assert click_day(cdp, 0, day), f"点击开始日 {day} 失败"
    time.sleep(0.5)
    assert click_day(cdp, 0, day), f"点击结束日 {day} 失败"
    time.sleep(1.2)


def select_oct_range(cdp: CDP) -> None:
    """选 10 月区间：右面板点 1 与 31（面板左 9 月右 10 月）。"""
    open_date_panel(cdp)
    assert click_day(cdp, 1, "1"), "点击 10/1 失败"
    time.sleep(0.5)
    assert click_day(cdp, 1, "31"), "点击 10/31 失败"
    time.sleep(1.2)


def table_codes(cdp: CDP) -> list:
    return cdp.eval_js(
        "Array.from(document.querySelectorAll('.el-table__row')).map(function(r)"
        "{return r.textContent})")


def sick_row_texts(cdp: CDP) -> list:
    """病缺主列表各行的幼儿列。"""
    return cdp.eval_js(
        "Array.from(document.querySelectorAll('.el-table__row .cell'))"
        ".filter(function(c){return c.textContent.indexOf('幼儿')<0})"
        ".map(function(c){return c.textContent})")


def main() -> int:
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    ch = {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}
    api("POST", "/api/leaves", {
        "child_id": ch["K01"], "start": "2026-09-23", "end": "2026-09-23",
        "scope": "full", "leave_type": "sick", "reason": "发烧", "receiver": "林老师",
    })
    result: dict = {}

    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1000", f"{BASE}/#/sickness",
    ])
    time.sleep(4)
    try:
        targets = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json").read().decode())
        page = next(t for t in targets if t["type"] == "page")
        with ws_sync.connect(page["webSocketDebuggerUrl"], max_size=10 * 1024 * 1024) as ws:
            cdp = CDP(ws)
            cdp.send("Runtime.enable")
            cdp.send("Page.enable")
            cdp.send("Network.enable")
            time.sleep(2)
            cdp.drain(1.0)

            # ── 2. 真实点击选区间 [9/25, 9/25] ──
            select_single_day(cdp, "25")
            cdp.drain(1.5)
            rows_now = cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row'))"
                ".map(function(r){return r.textContent})")
            body_text = " ".join(rows_now)
            result["single_day_no_jia"] = "幼儿甲" not in body_text
            result["single_day_has_yi_bing"] = "幼儿乙" in body_text and "幼儿丙" in body_text
            result["single_day_rows"] = len(rows_now)
            cdp.shot("u2-sickness-single-day.png")

            # ── 3. 打印预览 + 打印按钮 → 捕获实际请求 URL ──
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('button')).filter(function(e)"
                "{return e.textContent.indexOf('打印预览')>=0})[0]"), "点击打印预览失败"
            time.sleep(1.2)
            # 预览抽屉内点击「打印 / 另存为 PDF」
            n_before = len(cdp.requests)
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('打印 / 另存为 PDF')>=0})[0]"), "点击打印按钮失败"
            time.sleep(2.5)
            cdp.drain(1.0)
            req11 = [r["url"] for r in cdp.requests[n_before:] if "/api/reports/11" in r["url"]]
            result["print_request"] = req11[-1] if req11 else None
            result["print_request_range_bound"] = (
                "date_from=2026-09-25" in (req11[-1] if req11 else "")
                and "date_to=2026-09-25" in (req11[-1] if req11 else ""))
            # 打印数据核对：同一 URL 的接口数据（打印层已随 window.print 清理，PDF 另以独立路由核验）
            cdp.drain(1.0)
            req_url = req11[-1] if req11 else ""
            pr_data = api("GET", req_url.replace(BASE, "")) if req_url else {}
            pr_rows = pr_data.get("rows", [])
            result["print_rows_only_selected"] = (
                "幼儿甲" not in "".join(r.get("child_name", "") for r in pr_rows)
                and pr_data.get("from") == "2026-09-25" and pr_data.get("to") == "2026-09-25"
                and len(pr_rows) == 2)
            cdp.shot("u2-sickness-print-dialog.png")
            # 关闭打印预览对话框（取消不记成功），避免遮罩挡住后续操作
            cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('取消')>=0})[0]")
            time.sleep(0.8)
            cdp.send("Input.dispatchKeyEvent", {
                "type": "keyDown", "key": "Escape", "code": "Escape",
                "windowsVirtualKeyCode": 27})
            cdp.send("Input.dispatchKeyEvent", {
                "type": "keyUp", "key": "Escape", "code": "Escape",
                "windowsVirtualKeyCode": 27})
            time.sleep(1.0)

            # ── 4. 乱序：先扣住 9/23 请求 → 发起 10 月查询并失败 → 迟到的 9/23 响应放行 ──
            cdp.send("Fetch.enable", {"patterns": [
                {"urlPattern": "*api/sickness*", "requestStage": "Request"}]})
            time.sleep(0.5)
            # 先选 9/23（与当前 9/25 不同才会触发查询）：该请求被扣住（响应悬置）
            select_single_day(cdp, "23")
            time.sleep(1.0)
            select_oct_range(cdp)  # 10 月查询随后发起（也扣住）
            cdp.drain(1.0)
            oct_req = next((rid for rid, p in cdp.paused.items()
                            if "date_from=2026-10-01" in p["request"]["url"]), None)
            sep_req = next((rid for rid, p in cdp.paused.items()
                            if "date_from=2026-09-23" in p["request"]["url"]), None)
            result["race_held_both"] = oct_req is not None and sep_req is not None
            if oct_req:
                cdp.fail_paused(oct_req)  # 10 月查询失败
            time.sleep(1.5)
            cdp.drain(1.0)
            if sep_req:
                cdp.continue_paused(sep_req)  # 迟到的 9/25 响应最后到达
            time.sleep(2.5)
            cdp.drain(1.0)
            rows_after = cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row'))"
                ".map(function(r){return r.textContent})")
            joined = " ".join(rows_after)
            # 10 月失败后清空旧名单；迟到的 9/23 响应（含甲行）被丢弃，不得沿用旧名单
            result["race_rows_cleared"] = len(rows_after) == 0 and "幼儿甲" not in joined
            result["race_rows_snapshot"] = len(rows_after)
            cdp.send("Fetch.disable")
            cdp.shot("u2-sickness-race-cleared.png")

            # ── 5. 清空区间 → 清空名单且不发起请求 ──
            cdp.send("Fetch.enable", {"patterns": [
                {"urlPattern": "*api/sickness*", "requestStage": "Request"}]})
            time.sleep(0.3)
            n_before = len(cdp.requests)
            ed_rect = cdp.eval_js(
                "(function(){var r=document.querySelector('.el-date-editor')"
                ".getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()")
            cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved",
                                                  "x": ed_rect["x"], "y": ed_rect["y"]})
            time.sleep(0.6)
            ok = cdp.click_element(
                "document.querySelector('.el-date-editor .el-range__close-icon')")
            time.sleep(1.2)
            cdp.drain(0.8)
            rows_cleared = cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row')).length")
            result["clear_icon_clicked"] = ok
            result["clear_rows_empty"] = rows_cleared == 0
            result["clear_no_new_request"] = all(
                "/api/sickness" not in r["url"] for r in cdp.requests[n_before:])
            cdp.send("Fetch.disable")
            cdp.shot("u2-sickness-cleared.png")

            # ── 6. S4：真实点击联系登记（甲接通 → 乙未接通 → J 不被覆盖）──
            # 换路由再回来重挂页面（清掉打印对话框），回到默认演示月
            cdp.send("Page.navigate", {"url": f"{BASE}/#/tables"})
            time.sleep(0.8)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/sickness"})
            time.sleep(3.0)
            cdp.drain(1.0)
            dbg_rows = cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row')).map(function(r){return r.textContent.slice(0,60)})")
            print("DEBUG rows before S4:", json.dumps(dbg_rows, ensure_ascii=False))
            # 打开丙（幼儿丙）的「联系家长」
            assert cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('幼儿丙')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('联系家长')>=0){"
                "   return b[j];}}}}"
                "return null;})()"), "点击联系家长失败"
            time.sleep(1.0)
            # 填写：老师甲 + 已接通 + 家长/就医/状况
            cdp.set_input(
                "document.querySelector('.el-dialog .el-input__inner')", "王老师甲")
            cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog .el-radio')).filter(function(e)"
                "{return e.textContent.indexOf('已接通')>=0})[0]")
            inputs = "Array.from(document.querySelectorAll('.el-dialog input'))"
            cdp.eval_js(f"(function(){{var is={inputs};var n=0;"
                        "for (var i=0;i<is.length;i++){"
                        " if(is[i].type==='text'&&!is[i].disabled){"
                        "  var s=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
                        "  if(n===0){s.call(is[i],'家长甲');is[i].dispatchEvent(new Event('input',{bubbles:true}));}"
                        "  n++;}}return n;}})()")
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('保存联系记录')>=0})[0]"), "保存联系失败"
            time.sleep(2.0)
            cdp.drain(1.0)
            # 再次联系：李老师乙未接通
            assert cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('幼儿丙')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('再次联系')>=0){"
                "   return b[j];}}}}"
                "return null;})()"), "点击再次联系失败"
            time.sleep(1.0)
            cdp.set_input(
                "document.querySelector('.el-dialog .el-input__inner')", "李老师乙")
            cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog .el-radio')).filter(function(e)"
                "{return e.textContent.indexOf('未接通')>=0})[0]")
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('保存联系记录')>=0})[0]"), "保存未接通失败"
            time.sleep(2.0)
            cdp.drain(1.0)
            rows_now = " ".join(cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row')).map(function(r){return r.textContent})"))
            result["s4_j_is_teacher_jia"] = "王老师甲" in rows_now
            # 接口核对：J 列电访老师与两条经过
            sick = api("GET", "/api/sickness?date_from=2026-09-25&date_to=2026-09-25")
            bing = next(r for r in sick["rows"] if r["child_code"] == "K03")
            result["s4_api_caller_teacher"] = bing["caller_teacher"]
            hist = api("GET", f"/api/sickness/{bing['id']}/contacts")["rows"]
            result["s4_api_history"] = [(h["teacher"], h["outcome"]) for h in hist]
            result["s4_j_not_teacher_yi"] = bing["caller_teacher"] == "王老师甲"
            cdp.shot("s4-contact-j-teacher.png")
            # 联系记录两条经过保留（真实点击「联系记录」查看）
            assert cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('幼儿丙')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('联系记录')>=0){"
                "   return b[j];}}}}"
                "return null;})()"), "点击联系记录失败"
            time.sleep(1.2)
            hist_text = " ".join(cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-dialog .el-table__row'))"
                ".map(function(r){return r.textContent})"))
            result["s4_history_two_records"] = "王老师甲" in hist_text and "李老师乙" in hist_text
            cdp.shot("s4-contact-history.png")

        with open(f"{EV}\\u2-s4-sickness-browser.json", "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        checks = [result.get("single_day_no_jia"), result.get("single_day_has_yi_bing"),
                  result.get("print_request_range_bound"), result.get("print_rows_only_selected"),
                  result.get("race_held_both"), result.get("race_rows_cleared"),
                  result.get("clear_rows_empty"), result.get("clear_no_new_request"),
                  result.get("s4_j_is_teacher_jia"), result.get("s4_j_not_teacher_yi"),
                  result.get("s4_history_two_records")]
        print("U2/S4 browser:", "ALL OK" if all(checks) else "HAS FAILURES", result)
        return 0 if all(checks) else 1
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
