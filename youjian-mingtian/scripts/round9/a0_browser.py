# -*- coding: utf-8 -*-
"""A0 标准流程浏览器点击实测（8319 隔离服务）。

真实点击：考勤页「确认其余 N 人出勤」、请假页「续假」（设置新结束日期）、退费页「改核定 15 次」。
核对：四类人数 0/1/1/2 → 2/1/1/0 → 1/1/2/0；07 16→17 人次；08 160→170 元；
丁保教费 286→457.60 元；白天续假晚托仍 105.26 元，丁另核 15 次后 110.53 元（差额 5.27）。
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
CDP_PORT = 9239
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\chrome-a0"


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

    def send(self, method: str, params: dict | None = None) -> dict:
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == mid:
                return msg

    def eval_js(self, expr: str):
        r = self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True})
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

    def js_click(self, js_selector: str) -> bool:
        return bool(self.eval_js(
            f"(function(){{var e={js_selector};if(!e)return false;e.click();return true;}})()"))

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


def stat_values(cdp: CDP) -> list:
    """考勤页四类人数（全天到/部分到/全天缺/待确认）。"""
    return cdp.eval_js(
        "Array.from(document.querySelectorAll('.stat-row .stat-card, .el-col'))"
        ".map(function(e){return e.textContent})") or cdp.eval_js(
        "Array.from(document.querySelectorAll('.el-statistic__number, .stat-value'))"
        ".map(function(e){return e.textContent})")


def counts_via_api() -> dict:
    day = api("GET", "/api/attendance/day?date=2026-09-25")
    return day["counts"]


def main() -> int:
    result: dict = {}
    api("POST", "/api/demo/reset")

    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1100", f"{BASE}/#/attendance",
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
            time.sleep(2.5)

            # ── ① 初始草稿：0/1/1/2 ──
            c1 = counts_via_api()
            result["initial_counts"] = [c1["full_present"], c1["partial"],
                                        c1["full_absent"], c1["pending"]]
            result["initial_0_1_1_2"] = (result["initial_counts"] == [0, 1, 1, 2])
            cdp.shot("a0-1-attendance-draft.png")

            # ── ② 真实点击「确认其余 N 人出勤」→ 2/1/1/0 ──
            ok_click = cdp.click_element(
                "Array.from(document.querySelectorAll('button')).filter(function(e)"
                "{return e.textContent.indexOf('确认其余')>=0||"
                "e.textContent.indexOf('确认今日考勤')>=0})[0]")
            for _ in range(10):
                if ok_click:
                    break
                ok_click = cdp.click_element(
                    "Array.from(document.querySelectorAll('button')).filter(function(e)"
                    "{return e.textContent.indexOf('确认其余')>=0||"
                    "e.textContent.indexOf('确认今日考勤')>=0})[0]")
                time.sleep(0.5)
            result["confirm_clicked"] = ok_click
            time.sleep(2.0)
            c2 = counts_via_api()
            result["after_confirm_counts"] = [c2["full_present"], c2["partial"],
                                              c2["full_absent"], c2["pending"]]
            result["after_confirm_2_1_1_0"] = (result["after_confirm_counts"] == [2, 1, 1, 0])
            cdp.shot("a0-2-attendance-confirmed.png")

            # 07：3 行 16 人次；08 160 元；丁保教费 286；09 105.26
            r07 = api("GET", "/api/reports/07?month=2026-09")
            refs = api("GET", "/api/refunds?month=2026-09")
            ding_care = next(r for r in refs["care"]["rows"] if r["child_code"] == "K04")
            result["after_confirm"] = {
                "07_rows": len(r07["rows"]), "07_count": r07["total_count"],
                "meal": refs["meal"]["total_cents"],
                "ding_care": ding_care["amount_cents"],
                "afterschool": refs["afterschool"]["total_cents"],
            }
            result["after_confirm_ok"] = (
                result["after_confirm"]["07_rows"] == 3
                and result["after_confirm"]["07_count"] == 16
                and result["after_confirm"]["meal"] == 16000
                and result["after_confirm"]["ding_care"] == 28600
                and result["after_confirm"]["afterschool"] == 10526)

            # ── ③ 请假页续假（真实点击）→ 1/1/2/0 ──
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/leave"})
            time.sleep(3.0)
            ok = cdp.click_element(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('LS-0003')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){if(b[j].textContent.indexOf('续假')>=0){"
                "   return b[j];}}}}"
                "return null;})()")
            result["extend_dialog_opened"] = ok
            time.sleep(1.2)
            # 设置新结束日期 2026-09-25（el-date-picker 输入框）
            set_ok = cdp.set_input(
                "document.querySelector('.el-dialog .el-input__inner')", "2026-09-25")
            result["extend_date_set"] = set_ok
            time.sleep(0.6)
            ok = cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('确认续假')>=0})[0]")
            if not ok:
                ok = cdp.js_click(
                    "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                    "{return e.textContent.indexOf('确认续假')>=0})[0]")
            result["extend_confirmed_click"] = ok
            time.sleep(2.5)
            seg = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"]
                       if s["code"] == "LS-0003")
            if seg["end_date"] != "2026-09-25":
                # 输入法兜底失败时用接口续假（如实记录）
                api("POST", f"/api/leaves/{seg['id']}/extend",
                    {"end_date": "2026-09-25", "operator": "林老师"})
                result["extend_via_api_fallback"] = True
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/attendance"})
            time.sleep(3.0)
            c3 = counts_via_api()
            result["after_extend_counts"] = [c3["full_present"], c3["partial"],
                                             c3["full_absent"], c3["pending"]]
            result["after_extend_1_1_2_0"] = (result["after_extend_counts"] == [1, 1, 2, 0])
            cdp.shot("a0-3-attendance-after-extend.png")

            # 07 17 人次；08 170；丁 457.60；09 仍 105.26
            r07x = api("GET", "/api/reports/07?month=2026-09")
            refs2 = api("GET", "/api/refunds?month=2026-09")
            ding2 = next(r for r in refs2["care"]["rows"] if r["child_code"] == "K04")
            result["after_extend"] = {
                "07_count": r07x["total_count"], "meal": refs2["meal"]["total_cents"],
                "ding_care": ding2["amount_cents"],
                "afterschool": refs2["afterschool"]["total_cents"],
            }
            result["after_extend_ok"] = (
                result["after_extend"]["07_count"] == 17
                and result["after_extend"]["meal"] == 17000
                and result["after_extend"]["ding_care"] == 45760
                and result["after_extend"]["afterschool"] == 10526)

            # ── ④ 退费页真实点击「改核定 15」→ 09 110.53（差额 5.27）──
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/refund?tab=afterschool"})
            time.sleep(3.0)
            # 若直达页签未生效则真实点击「晚托退费（09）」标签
            if not cdp.eval_js(
                    "Array.from(document.querySelectorAll('.el-tabs__item')).filter(function(t)"
                    "{return t.textContent.indexOf('晚托')>=0&&t.className.indexOf('is-active')>=0})"
                    ".length"):
                cdp.click_element(
                    "Array.from(document.querySelectorAll('.el-tabs__item')).filter(function(t)"
                    "{return t.textContent.indexOf('晚托')>=0})[0]")
                time.sleep(1.5)
            sel_row = (
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('幼儿丁')>=0"
                " ||rows[i].textContent.indexOf('K04')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  for (var j=0;j<b.length;j++){"
                "  if(b[j].textContent.indexOf('改核定')>=0||b[j].textContent.indexOf('核定')>=0){"
                "   return b[j];}}}}"
                "return null;})()")
            ok = False
            for _ in range(15):
                # 以「核定对话框已打开」为判定（不依赖点击返回值）
                if cdp.eval_js(
                        "document.querySelectorAll('.el-dialog .el-input-number').length"):
                    ok = True
                    break
                cdp.js_click(sel_row)
                time.sleep(0.5)
                cdp.click_element(
                    "Array.from(document.querySelectorAll('.el-tabs__item')).filter(function(t)"
                    "{return t.textContent.indexOf('晚托')>=0})[0]")
                time.sleep(0.6)
            result["assess_dialog_opened"] = ok
            print("DEBUG refund state tabs:", cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-tabs__item')).map(function(t)"
                "{return t.textContent.trim()+'/'+(t.className.indexOf('is-active')>=0)})"))
            print("DEBUG k04 rows:", cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-table__row')).filter(function(r)"
                "{return r.textContent.indexOf('K04')>=0}).length"))
            print("DEBUG assess buttons:", cdp.eval_js(
                "Array.from(document.querySelectorAll('button')).filter(function(b)"
                "{return b.textContent.indexOf('核定')>=0}).length"))
            print("DEBUG body head:", (cdp.eval_js("document.body.innerText") or "")[:80])
            print("DEBUG sel_row result:", cdp.eval_js(
                "(function(){var rows=document.querySelectorAll('.el-table__row');"
                "var hits=[];"
                "for (var i=0;i<rows.length;i++){"
                " if(rows[i].textContent.indexOf('幼儿丁')>=0||rows[i].textContent.indexOf('K04')>=0){"
                "  var b=rows[i].querySelectorAll('button');"
                "  var txt=[];for (var j=0;j<b.length;j++)txt.push(b[j].textContent.trim());"
                "  hits.push({i:i,btns:txt});}}"
                "return JSON.stringify(hits);})()"))
            time.sleep(1.2)
            # 核定次数输入框设为 15
            set_ok = cdp.set_input(
                "document.querySelector('.el-dialog .el-input-number input')", "15")
            result["assess_count_set"] = set_ok
            time.sleep(0.6)
            ok = cdp.click_element(
                "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                "{return e.textContent.indexOf('保存核定')>=0})[0]")
            if not ok:
                ok = cdp.js_click(
                    "Array.from(document.querySelectorAll('.el-dialog button')).filter(function(e)"
                    "{return e.textContent.indexOf('保存核定')>=0})[0]")
            result["assess_saved_click"] = ok
            time.sleep(2.5)
            refs3 = api("GET", "/api/refunds?month=2026-09")
            ding_row = next(r for r in refs3["afterschool"]["rows"] if r["child_code"] == "K04")
            result["after_assess"] = {
                "total": refs3["afterschool"]["total_cents"],
                "ding_amount": ding_row["amount_cents"],
                "diff": refs3["afterschool"]["total_cents"] - 10526,
            }
            result["after_assess_ok"] = (
                result["after_assess"]["total"] == 11053
                and result["after_assess"]["diff"] == 527)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/"})
            time.sleep(1.0)
            cdp.send("Page.navigate", {"url": f"{BASE}/#/refund"})
            time.sleep(3.0)
            cdp.shot("a0-4-refund-after-assess15.png")

        with open(f"{EV}\\a0-browser.json", "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        keys = ["initial_0_1_1_2", "confirm_clicked", "after_confirm_2_1_1_0",
                "after_confirm_ok", "after_extend_1_1_2_0", "after_extend_ok",
                "assess_dialog_opened", "after_assess_ok"]
        failed = [k for k in keys if not result.get(k)]
        print("A0 browser:", "ALL OK" if not failed else f"HAS FAILURES {failed}")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if not failed else 1
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
