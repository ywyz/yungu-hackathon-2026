# -*- coding: utf-8 -*-
"""U3/U4/P1-P4 浏览器实测：表格中心 10 号两入口、07 草稿与冲突、批量打印队列与版本绑定。

前置：8319 隔离服务。真实点击 + 独立打印路由核验版式（无头 window.print 为空操作，
打印层 DOM 由 /#/print/* 持久渲染，PDF 另由 --print-to-pdf 输出）。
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
CDP_PORT = 9233
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\chrome-u3"


def api(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"API {method} {path} -> {e.code}: {detail[:300]}") from e


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0
        self.events: list[dict] = []
        self.requests: list[dict] = []

    def send(self, method: str, params: dict | None = None) -> dict:
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == mid:
                return msg
            if "method" in msg:
                if msg["method"] == "Network.requestWillBeSent":
                    req = {"url": msg["params"]["request"]["url"]}
                    if msg["params"]["request"].get("postData"):
                        req["body"] = msg["params"]["request"]["postData"]
                    self.requests.append(req)
                else:
                    self.events.append(msg)

    def drain(self, seconds: float = 1.0) -> None:
        end = time.time() + seconds
        while time.time() < end:
            try:
                msg = json.loads(self.ws.recv(timeout=max(0.05, end - time.time())))
                if "method" in msg:
                    if msg["method"] == "Network.requestWillBeSent":
                        rq = {"url": msg["params"]["request"]["url"]}
                        if msg["params"]["request"].get("postData"):
                            rq["body"] = msg["params"]["request"]["postData"]
                        self.requests.append(rq)
                    else:
                        self.events.append(msg)
            except TimeoutError:
                break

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
                            f"if(r.width<=0)return null;"
                            f"return {{x:r.left+r.width/2,y:r.top+r.height/2}};}})()")
        if not rect:
            return False
        self.click(rect["x"], rect["y"])
        return True

    def shot(self, name: str) -> None:
        shot = self.send("Page.captureScreenshot", {"format": "png"})
        with open(f"{EV}\\{name}", "wb") as f:
            f.write(base64.b64decode(shot["result"]["data"]))


def click_card_button(cdp: CDP, code: str, text: str) -> bool:
    return cdp.click_element(
        f"(function(){{var cards=document.querySelectorAll('.el-card');"
        f"for (var i=0;i<cards.length;i++){{"
        f" if(cards[i].textContent.indexOf('{code}')>=0){{"
        f"  var btns=cards[i].querySelectorAll('button');"
        f"  for (var j=0;j<btns.length;j++){{if(btns[j].textContent.indexOf('{text}')>=0){{"
        f"   return btns[j];}}}}}}}}"
        f"return null;}})()")


def select_month(cdp: CDP, label: str) -> bool:
    """点开月份下拉并选择；以表格中心显示的当前月份为准（CDP 点击失败时退回原生 click()）。"""
    for _ in range(5):
        cdp.click_element(
            "document.querySelector('.el-select__wrapper') || document.querySelector('.el-select')")
        for _ in range(6):
            js_item = (
                f"(function(){{var items=document.querySelectorAll('.el-select-dropdown__item');"
                f"for (var i=0;i<items.length;i++){{"
                f" if(items[i].textContent.trim()==='{label}'){{"
                f"  var pp=items[i].closest('.el-select-dropdown, .el-popper');"
                f"  var st=pp?getComputedStyle(pp):null;"
                f"  var r=items[i].getBoundingClientRect();"
                f"  if(st&&st.display!=='none'&&st.visibility!=='hidden'&&r.width>0){{"
                f"   return items[i];}}}}}}"
                f"return null;}})()")
            if cdp.click_element(js_item):
                time.sleep(1.0)
            # 核对表格中心当前显示月份
            shown = cdp.eval_js(
                "(document.querySelector('.el-select__selection')?"
                "document.querySelector('.el-select__selection').textContent:"
                "document.querySelector('.el-select input')?"
                "document.querySelector('.el-select input').value:'')")
            if shown and label in str(shown):
                return True
            # 退回原生 click()
            cdp.eval_js(
                f"(function(){{var items=document.querySelectorAll('.el-select-dropdown__item');"
                f"for (var i=0;i<items.length;i++){{"
                f" if(items[i].textContent.trim()==='{label}'){{items[i].click();return true;}}}}"
                f"return false;}})()")
            time.sleep(0.8)
            shown = cdp.eval_js(
                "(document.querySelector('.el-select__selection')?"
                "document.querySelector('.el-select__selection').textContent:"
                "document.querySelector('.el-select input')?"
                "document.querySelector('.el-select input').value:'')")
            if shown and label in str(shown):
                return True
            time.sleep(0.4)
    return False


def drawer_text(cdp: CDP) -> str:
    return (cdp.eval_js(
        "(document.querySelector('.el-drawer')?document.querySelector('.el-drawer')"
        ".innerText:'')") or "")


def click_btn(cdp: CDP, needle: str, exact: bool = False, scope: str = "button") -> bool:
    """真实点击文本匹配的按钮；CDP 坐标点击失败时退回元素原生 click()（仍是真实 DOM 点击）。"""
    matcher = (f"return b.textContent.trim()==='{needle}'" if exact
               else f"return b.textContent.indexOf('{needle}')>=0")
    for _ in range(6):
        if cdp.click_element(
                f"Array.from(document.querySelectorAll('{scope}')).filter(function(b)"
                f"{{{matcher}}})[0]"):
            time.sleep(0.8)
            return True
        clicked = cdp.eval_js(
            f"(function(){{var bs=Array.from(document.querySelectorAll('{scope}'))"
            f".filter(function(b){{{matcher}}});if(bs.length){{bs[0].click();return true;}}"
            f"return false;}})()")
        if clicked:
            time.sleep(1.0)
            return True
        time.sleep(0.8)
    print("DEBUG click_btn fail:", needle,
          cdp.eval_js("Array.from(document.querySelectorAll('button')).map(function(b)"
                      "{return b.textContent.trim()}).slice(-12)"))
    return False


def layer_text(cdp: CDP) -> str:
    return (cdp.eval_js(
        "(document.querySelector('#yjm-print-layer')?"
        "document.querySelector('#yjm-print-layer').innerText:'')") or "")


def select_radio(cdp: CDP, needle: str, index: int = 0) -> bool:
    """JS 点击匹配文本的第 index 个 el-radio 的内部 input（CDP 坐标点击对 el-radio 不稳定）。"""
    for _ in range(6):
        ok = cdp.eval_js(
            f"(function(){{var rs=Array.from(document.querySelectorAll('.el-radio'))"
            f".filter(function(e){{return e.textContent.indexOf('{needle}')>=0}});"
            f"var r=rs[{index}];if(!r)return false;var i=r.querySelector('input');"
            f"if(!i)return false;i.click();return true;}})()")
        if ok:
            time.sleep(0.8)
            checked = cdp.eval_js(
                f"(function(){{var rs=Array.from(document.querySelectorAll('.el-radio'))"
                f".filter(function(e){{return e.textContent.indexOf('{needle}')>=0}});"
                f"return rs[{index}]?rs[{index}].className.indexOf('is-checked')>=0:false;}})()")
            if checked:
                return True
        time.sleep(0.5)
    return False


def main() -> int:
    result: dict = {}
    # ── 独立样例：确认 + 丁续假（丁 15 天、落款 9/6；乙 0.5 天）──
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    api("POST", "/api/demo/extend-ding")

    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1100", f"{BASE}/#/tables",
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
            time.sleep(2.5)
            cdp.drain(0.6)

            # ════ U3：10 号卡片两入口 ════
            # ① 预览抽屉（修前为空）
            assert click_card_button(cdp, "10", "预览"), "点击 10 号预览失败"
            time.sleep(2.0)
            dt = drawer_text(cdp)
            result["u3_drawer_has_notes"] = (
                "共 5 张" in dt and "每页三张" in dt and "请假条" in dt)
            result["u3_drawer_ding_15"] = "需请假15天" in dt
            cdp.shot("u3-tables10-drawer-preview.png")
            # ② 抽屉底部打印（修前报“未知的表格编号 10”）
            n_before = len(cdp.requests)
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('.el-drawer button')).filter(function(e)"
                "{return e.textContent.indexOf('打印全部请假条')>=0})[0]"), "抽屉打印按钮失败"
            time.sleep(2.5)
            cdp.drain(0.8)
            req10 = [r["url"] for r in cdp.requests[n_before:] if "/api/reports/10" in r["url"]]
            result["u3_drawer_print_ok"] = bool(req10) and "未知的表格编号" not in (
                cdp.eval_js("document.body.innerText") or "")
            cdp.click_element(
                "Array.from(document.querySelectorAll('.el-drawer button')).filter(function(e)"
                "{return e.textContent.indexOf('关闭')>=0})[0]")
            time.sleep(0.8)
            # ③ 卡片「打印全部请假条」直接打印（两入口同一数据）
            n_before = len(cdp.requests)
            assert click_card_button(cdp, "10", "打印全部请假条"), "卡片直接打印失败"
            time.sleep(2.5)
            cdp.drain(0.8)
            req10b = [r["url"] for r in cdp.requests[n_before:] if "/api/reports/10" in r["url"]]
            result["u3_card_direct_print_ok"] = bool(req10b) and "未知的表格编号" not in (
                cdp.eval_js("document.body.innerText") or "")
            cdp.shot("u3-tables10-direct-print.png")

            # ④ 独立打印路由核验版式：5 张两页、每页 3 格、最后一格留白
            cdp.send("Page.navigate", {"url": f"{BASE}/#/print/10?month=2026-09"})
            time.sleep(3.5)
            cdp.drain(0.8)
            layout = json.loads(cdp.eval_js(
                "(function(){var out={pages:0};try{"
                "var ps=document.querySelectorAll('#yjm-print-layer .a4-page');"
                "out.pages=ps.length;"
                "out.p1=ps[0]?ps[0].querySelectorAll('.note-slot:not(.note-slot-blank)').length:-1;"
                "out.p2=ps[1]?ps[1].querySelectorAll('.note-slot:not(.note-slot-blank)').length:-1;"
                "out.blank=ps[1]?ps[1].querySelectorAll('.note-slot-blank').length:-1;"
                "}catch(e){out.err=String(e);}return JSON.stringify(out);})()") or "{}")
            result["u3_pdf_layout"] = layout
            result["u3_layout_5_notes_2_pages"] = (
                layout.get("pages") == 2 and layout.get("p1") == 3
                and layout.get("p2") == 2 and layout.get("blank") == 1)
            lt = layer_text(cdp)
            result["u3_notes_data"] = {
                "yi_half": "需请假0.5天" in lt,
                "ding_15": "需请假15天" in lt,
                "ding_sign": "2026年9月6日" in lt,
            }
            cdp.shot("u3-standalone-notes-layout.png")

            # ⑤ 0 张不启动打印（切到 2026-10：无请假条）
            cdp.send("Page.navigate", {"url": f"{BASE}/#/tables"})
            time.sleep(2.5)
            assert select_month(cdp, "2026-10"), "选 10 月失败"
            time.sleep(1.0)
            n_before = len(cdp.requests)
            assert click_card_button(cdp, "10", "打印全部请假条"), "10 月直接打印点击失败"
            result["u3_zero_notes_no_print"] = False
            for _ in range(10):
                cdp.drain(0.3)
                if "暂无请假条可打印" in (cdp.eval_js("document.body.innerText") or ""):
                    result["u3_zero_notes_no_print"] = True
                    break
                time.sleep(0.3)
            result["u3_zero_fetched_month"] = [
                r["url"] for r in cdp.requests[n_before:] if "/api/reports/10" in r["url"]]
            cdp.shot("u3-zero-notes.png")
            assert select_month(cdp, "2026-09"), "切回 9 月失败"
            time.sleep(1.0)

            # ⑥ 超长原因：单独提示该条，其他单据可继续
            ch = {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}
            api("POST", "/api/leaves", {
                "child_id": ch["K01"], "start": "2026-09-21", "end": "2026-09-22",
                "scope": "full", "leave_type": "personal", "receiver": "林老师",
                "reason": "超长原因测试" * 12,  # 60 字
            })
            click_card_button(cdp, "10", "打印全部请假条")
            time.sleep(2.5)
            cdp.drain(0.5)
            body_txt = cdp.eval_js("document.body.innerText") or ""
            result["u3_long_reason_prompted"] = (
                "请假原因过长" in body_txt and "暂不打印" in body_txt)
            # 独立路由过滤打印：超长条目被拦下，其余 5 张照常（版式数据不截字）
            cdp.send("Page.navigate", {"url": f"{BASE}/#/tables"})
            time.sleep(1.2)
            cdp.send("Page.navigate", {
                "url": f"{BASE}/#/print/10?month=2026-09&codes=LS-0004,LS-0001,LS-0002,LS-0005,LS-0003"})
            time.sleep(3.5)
            lt = layer_text(cdp)
            result["u3_long_layer_head"] = lt[:160]
            result["u3_long_reason_others_continue"] = (
                "需请假15天" in lt and "超长原因测试" not in lt)
            cdp.shot("u3-long-reason-blocked.png")

            # ════ U4：07 草稿标识与多冲突显示 ════
            api("POST", "/api/demo/reset")  # 回到未确认初始草稿
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/tables"})
            time.sleep(2.5)
            assert click_card_button(cdp, "07", "预览"), "点击 07 预览失败"
            time.sleep(2.0)
            dt = drawer_text(cdp)
            result["u4_draft_alert"] = "考勤未确认" in dt and "草稿" in dt
            cdp.shot("u4-07-preview-draft.png")
            # 独立打印路由：标题与页眉带草稿标识（页面与最终 PDF 同源）
            cdp.send("Page.navigate", {"url": f"{BASE}/#/print/07?month=2026-09"})
            time.sleep(3.0)
            lt = layer_text(cdp)
            result["u4_pdf_draft_flag"] = "考勤未确认" in lt and "草稿" in lt
            cdp.shot("u4-standalone-07-draft.png")
            # 确认后警示解除
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/tables"})
            time.sleep(2.5)
            assert click_card_button(cdp, "07", "预览"), "再点 07 预览失败"
            time.sleep(2.0)
            dt = drawer_text(cdp)
            result["u4_alert_cleared_after_confirm"] = "考勤未确认" not in dt
            cdp.shot("u4-07-preview-confirmed.png")

            # ════ U4：9 行 07 → 8+1 分页，合计与签字保留 ════
            # 六个互不相邻的两天段（K01），07 达到 9 行
            for s, e in (("2026-09-01", "2026-09-02"), ("2026-09-04", "2026-09-07"),
                         ("2026-09-09", "2026-09-10"), ("2026-09-15", "2026-09-16"),
                         ("2026-09-18", "2026-09-21"), ("2026-09-23", "2026-09-24")):
                api("POST", "/api/leaves", {
                    "child_id": ch["K01"], "start": s, "end": e, "scope": "full",
                    "leave_type": "personal", "reason": "补行演示", "receiver": "林老师",
                })
            r07 = api("GET", "/api/reports/07?month=2026-09")
            result["u4_nine_rows_data"] = len(r07["rows"]) == 9
            cdp.send("Page.navigate", {"url": f"{BASE}/#/print/07?month=2026-09"})
            time.sleep(3.5)
            pag = json.loads(cdp.eval_js(
                "(function(){var out={pages:0};try{"
                "var ps=document.querySelectorAll('#yjm-print-layer .table-print-page');"
                "out.pages=ps.length;"
                "out.p1=ps[0]?ps[0].querySelectorAll('tbody tr').length:-1;"
                "out.p2=ps[1]?ps[1].querySelectorAll('tbody tr').length:-1;"
                "out.total=ps[1]?ps[1].querySelectorAll('tr.print-table-total').length:-1;"
                "out.sign=ps[1]?ps[1].querySelectorAll('.print-sign-area').length:-1;"
                "}catch(e){out.err=String(e);}return JSON.stringify(out);})()") or "{}")
            result["u4_pagination_8plus1"] = pag
            result["u4_8plus1_ok"] = (
                pag.get("pages") == 2 and pag.get("p1") == 8 and pag.get("p2") == 2
                and pag.get("total") == 1 and pag.get("sign") == 1)
            cdp.shot("u4-standalone-07-9rows-p2.png")

            # ════ U4：09 多冲突不被截去（独立路由页眉全量渲染）════
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
            ch = {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}
            api("POST", "/api/afterschool/assess",
                {"child_id": ch["K04"], "month": "2026-09", "count": 19,
                 "zero_confirmed": False, "operator": "林老师", "note": "全月晚托请假"})
            api("PUT", "/api/settings/calendar-day", {"date": "2026-09-10", "is_workday": False})
            # 园历 18 天（9/10 休园后）与配置 17 天不符：日历冲突 + 超次 + 账户待核 + 金额未知
            api("PUT", "/api/settings/month-config?month=2026-09", {"workdays": 17})
            cdp.send("Page.navigate", {"url": f"{BASE}/#/print/09?month=2026-09"})
            time.sleep(3.5)
            lt = layer_text(cdp)
            result["u4_09_layer_head"] = lt[:200]
            result["u4_09_multi_conflicts"] = {
                "over_workdays": "超工作日" in lt or "需复核" in lt,
                "amount_unknown": "合计待核" in lt,
                "calendar": "园历" in lt and "不符" in lt,
            }
            result["u4_09_conflicts_kept"] = all(result["u4_09_multi_conflicts"].values())
            cdp.shot("u4-standalone-09-conflicts.png")

            # ════ P1：单张确认绑定预览版本（旧确认被拒）════
            api("POST", "/api/demo/reset")
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/leave"})
            for _ in range(15):
                if cdp.eval_js(
                        "Array.from(document.querySelectorAll('.el-table__row'))"
                        ".filter(function(r){return r.textContent.indexOf('LS-0003')>=0}).length"):
                    break
                time.sleep(0.5)
            # 打开丁 LS-0003 的「请假条」抽屉
            assert cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('LS-0003')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('请假条')>=0){"
                "   return b[j];}}}}"
                "return null;})()"), "打开请假条失败"
            time.sleep(1.5)
            dt = drawer_text(cdp)
            result["p1_drawer_shows_v1"] = "v1" in dt
            # 另一“标签页”续假 → v2
            seg = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                       if s["code"] == "LS-0003")
            api("POST", f"/api/leaves/{seg['id']}/extend",
                {"end_date": "2026-09-25", "operator": "林老师"})
            # 回原抽屉点击「确认打印成功」（仍显示 v1）→ 确认 → 明确拒绝
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('.el-drawer button')).filter(function(e)"
                "{return e.textContent.indexOf('确认打印成功')>=0})[0]"), "打开确认对话框失败"
            time.sleep(1.0)

            def open_print_confirm(cdp) -> bool:
                """点击「确认打印成功」并等待确认对话框打开（重试；必要时退回元素原生 click()）。"""
                for _ in range(3):
                    if cdp.eval_js(
                            "Array.from(document.querySelectorAll('.el-dialog button'))"
                            ".filter(function(b){return b.textContent.trim()==='确认'}).length"):
                        return True
                    cdp.click_element(
                        "Array.from(document.querySelectorAll('.el-drawer button')).filter(function(e)"
                        "{return e.textContent.indexOf('确认打印成功')>=0})[0]")
                    time.sleep(1.2)
                    if cdp.eval_js(
                            "Array.from(document.querySelectorAll('.el-dialog button'))"
                            ".filter(function(b){return b.textContent.trim()==='确认'}).length"):
                        return True
                    # 退回元素原生 click()（仍是真实 DOM 点击，Vue 事件链一致）
                    cdp.eval_js(
                        "(function(){var b=Array.from(document.querySelectorAll('.el-drawer button'))"
                        ".filter(function(e){return e.textContent.indexOf('确认打印成功')>=0})[0];"
                        "if(b)b.click();})()")
                    time.sleep(1.2)
                return bool(cdp.eval_js(
                    "Array.from(document.querySelectorAll('.el-dialog button'))"
                    ".filter(function(b){return b.textContent.trim()==='确认'}).length"))

            assert open_print_confirm(cdp), "打开确认对话框失败"
            assert click_btn(cdp, "确认", exact=True, scope=".el-dialog button"), "点击确认失败"
            time.sleep(2.0)
            cdp.drain(0.5)
            body_txt = cdp.eval_js("document.body.innerText") or ""
            result["p1_stale_rejected_ui"] = "过期" in body_txt or "重新预览" in body_txt
            seg_after = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                             if s["code"] == "LS-0003")
            queue_codes = [r["code"] for r in api("GET", "/api/leaves/queue?month=2026-09")["rows"]]
            result["p1_latest_still_queued"] = (
                seg_after["print_status"] != "printed" and "LS-0003" in queue_codes)
            result["p1_no_fabricated_history"] = api(
                "GET", f"/api/leaves/{seg['id']}/prints")["rows"] == []
            cdp.shot("p1-stale-confirm-rejected.png")

            # 重新预览后（v2）确认成功
            cdp.click_element(
                "Array.from(document.querySelectorAll('.el-drawer button')).filter(function(e)"
                "{return e.textContent.indexOf('关闭')>=0})[0]")
            time.sleep(0.8)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/leave"})
            time.sleep(3.0)
            assert cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('LS-0003')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('请假条')>=0){"
                "   return b[j];}}}}"
                "return null;})()"), "重开请假条失败"
            time.sleep(1.5)
            dt = drawer_text(cdp)
            result["p1_drawer_shows_v2"] = "v2" in dt
            assert open_print_confirm(cdp), "再开确认对话框失败"
            assert click_btn(cdp, "确认", exact=True, scope=".el-dialog button"), "再点确认失败"
            time.sleep(2.0)
            seg_after = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                             if s["code"] == "LS-0003")
            result["p1_current_version_success"] = seg_after["print_status"] == "printed"
            cdp.shot("p1-current-version-printed.png")

            # ════ P2/U3：批量队列默认选中 + 建批 + 按页确认 + 补打 ═══
            api("POST", "/api/demo/reset")
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/leave"})
            time.sleep(3.0)
            assert cdp.click_element(
                "Array.from(document.querySelectorAll('button')).filter(function(e)"
                "{return e.textContent.indexOf('批量打印待打假条')>=0})[0]"), "打开批量打印失败"
            time.sleep(2.5)
            selected = cdp.eval_js(
                "document.querySelectorAll('.el-table__body .el-checkbox.is-checked').length")
            result["u3_queue_default_selected"] = selected
            queue_total = cdp.eval_js(
                "document.querySelectorAll('.el-dialog .el-table__row').length")
            result["u3_queue_rows"] = queue_total
            # 建立打印批次（5 张两页）
            assert click_btn(cdp, "建立打印批次"), "建立批次失败"
            time.sleep(2.5)
            batch_text = (cdp.eval_js(
                "(document.querySelector('.el-dialog')?document.querySelector('.el-dialog')"
                ".innerText:'')") or "")
            result["p2_batch_created_2pages"] = "2 页 · 5 张" in batch_text
            cdp.shot("p2-batch-created.png")
            # 第 1 页成功、第 2 页部分失败（“部分失败”第 0 个在第 1 页行，第 2 页行取索引 1）
            assert select_radio(cdp, "成功", 0), "选首页成功失败"
            assert select_radio(cdp, "部分失败", 1), "选第二页失败失败"
            n_before = len(cdp.requests)
            assert click_btn(cdp, "确认打印结果"), "确认打印结果失败"
            time.sleep(2.5)
            cdp.drain(0.8)
            result["p2_confirm_requests"] = [
                r for r in cdp.requests[n_before:] if "print-batch" in r["url"]]
            result["p2_confirm_msg"] = "|".join(
                cdp.eval_js("Array.from(document.querySelectorAll('.el-message'))"
                            ".map(function(m){return m.textContent})") or [])[:160]
            queue_after = [r["code"] for r in api("GET", "/api/leaves/queue?month=2026-09")["rows"]]
            result["p2_page_confirm_queue"] = queue_after
            result["p2_queue_left_2"] = queue_after == ["LS-0005", "LS-0003"]
            cdp.shot("p2-page-confirm-queue-left.png")
            # 打印不新增假段/金额/流水
            refs = api("GET", "/api/refunds?month=2026-09")
            result["p2_print_no_side_effects"] = (
                refs["meal"]["total_cents"] == 16000 and len(refs["adjustments"]) == 0
                and len([s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                        if s["active"]]) == 5)
            # 补打剩余两张：重开批量 → 默认选中 2 张 → 建批 → 确认成功 → 队列 0
            # 坐标点击会被打开中的对话框遮罩吞掉：直接元素 click() 并等待队列视图出现
            for _ in range(8):
                has_queue_view = cdp.eval_js(
                    "Array.from(document.querySelectorAll('.el-dialog button'))"
                    ".filter(function(b)"
                    "{return b.textContent.indexOf('建立打印批次')>=0}).length")
                if has_queue_view:
                    break
                cdp.eval_js(
                    "(function(){var bs=Array.from(document.querySelectorAll('button'))"
                    ".filter(function(b)"
                    "{return b.textContent.indexOf('批量打印待打假条')>=0});"
                    "if(bs.length)bs[0].click();})()")
                time.sleep(0.8)
            assert cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-dialog button'))"
                ".filter(function(b)"
                "{return b.textContent.indexOf('建立打印批次')>=0}).length"), "重开批量打印失败"
            time.sleep(1.0)
            selected2 = 0
            for _ in range(10):
                selected2 = cdp.eval_js(
                    "document.querySelectorAll('.el-table__body .el-checkbox.is-checked').length")
                if selected2:
                    break
                time.sleep(0.5)
            result["p2_reprint_default_selected"] = selected2
            assert click_btn(cdp, "建立打印批次"), "补打建批失败"
            time.sleep(2.5)
            # 补打批次应为 1 页 2 张（默认勾选生效的证明：空选时建批按钮不可用）
            batch_txt = (cdp.eval_js(
                "(document.querySelector('.el-dialog')?document.querySelector('.el-dialog')"
                ".innerText:'')") or "")
            result["p2_reprint_batch_1page_2notes"] = ("1 页 · 2 张" in batch_txt)
            assert select_radio(cdp, "成功", 0), "补打选成功失败"
            assert click_btn(cdp, "确认打印结果"), "补打确认失败"
            time.sleep(2.5)
            queue_final = api("GET", "/api/leaves/queue?month=2026-09")["rows"]
            result["p2_reprint_queue_zero"] = len(queue_final) == 0
            cdp.shot("p2-reprint-queue-zero.png")

            # ════ P4：重置作废旧批次（重放旧确认被拒）════
            api("POST", "/api/demo/reset")
            seg_any = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"] if s["active"])
            old_batch = api("POST", "/api/leaves/print-batch", {
                "month": "2026-09", "segment_ids": [seg_any["id"]], "operator": "林老师"})
            old_token = old_batch["confirm_token"]
            old_id = old_batch["id"]
            api("POST", "/api/demo/reset")
            seg_new = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                           if s["code"] == "LS-0003")
            new_batch = api("POST", "/api/leaves/print-batch", {
                "month": "2026-09", "segment_ids": [seg_new["id"]], "operator": "林老师"})
            # 重放旧确认（旧令牌）→ 拒绝
            req = urllib.request.Request(
                BASE + f"/api/leaves/print-batch/{old_id}/confirm",
                data=json.dumps({"results": [{"page": 1, "result": "success"}],
                                 "confirm_token": old_token,
                                 "operator": "林老师"}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            status = 400
            try:
                urllib.request.urlopen(req)
                status = 200
            except urllib.error.HTTPError as e:
                status = e.code
            result["p4_replay_old_confirm_rejected"] = status == 400
            seg_check = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                             if s["code"] == "LS-0003")
            result["p4_new_segment_not_marked"] = (
                seg_check["print_status"] != "printed"
                and api("GET", f"/api/leaves/{seg_check['id']}/prints")["rows"] == [])
            # 新批次新令牌确认 → 正常
            nb = api("POST", f"/api/leaves/print-batch/{new_batch['id']}/confirm",
                     {"results": [{"page": 1, "result": "success"}],
                      "confirm_token": new_batch["confirm_token"], "operator": "林老师"})
            result["p4_new_batch_confirms"] = nb.get("ok") is True
            cdp.shot("p4-replay-rejected.png")

        with open(f"{EV}\\u3-u4-p-browser.json", "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        keys_ok = ["u3_drawer_has_notes", "u3_drawer_ding_15", "u3_drawer_print_ok",
                   "u3_card_direct_print_ok", "u3_layout_5_notes_2_pages",
                   "u3_zero_notes_no_print", "u3_long_reason_prompted",
                   "u3_long_reason_others_continue",
                   "u4_draft_alert", "u4_pdf_draft_flag", "u4_alert_cleared_after_confirm",
                   "u4_nine_rows_data", "u4_8plus1_ok", "u4_09_conflicts_kept",
                   "p1_drawer_shows_v1", "p1_stale_rejected_ui", "p1_latest_still_queued",
                   "p1_no_fabricated_history", "p1_drawer_shows_v2",
                   "p1_current_version_success",
                   "p2_batch_created_2pages",
                   "p2_queue_left_2", "p2_print_no_side_effects",
                   "p2_reprint_queue_zero",
                   "p4_replay_old_confirm_rejected", "p4_new_segment_not_marked",
                   "p4_new_batch_confirms"]
        failed = [k for k in keys_ok if not result.get(k)]
        sel_ok = result.get("u3_queue_default_selected") == 5 and \
            result.get("p2_reprint_batch_1page_2notes") is True
        print("U3/U4/P browser:", "ALL OK" if (not failed and sel_ok) else "HAS FAILURES")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if (not failed and sel_ok) else 1
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
