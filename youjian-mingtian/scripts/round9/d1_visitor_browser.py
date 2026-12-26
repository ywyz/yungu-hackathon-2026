# -*- coding: utf-8 -*-
"""D1 多访客演示模式浏览器实测（8320 访客模式实例，两个相互独立的浏览器配置）。

访客 A：真实点击确认出勤 + 续假 → 伙食费 170 元。
访客 B：初次打开为初始草稿（160 试算），确认后 160 元；B 重置后回到草稿，A 仍 170。
另测：A 刷新后进度保持；双方名册/打印队列隔离。
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.request

import websockets.sync.client as ws_sync

BASE = "http://127.0.0.1:8320"
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR_A = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\chrome-d1-a"
USER_DIR_B = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\chrome-d1-b"
CDP_A, CDP_B = 9245, 9246


def api(method: str, path: str, body: dict | None = None, visitor: str = ""):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {}
    if data:
        headers["Content-Type"] = "application/json"
    if visitor:
        headers["X-YJM-Visitor"] = visitor
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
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

    def shot(self, name: str) -> None:
        shot = self.send("Page.captureScreenshot", {"format": "png"})
        with open(f"{EV}\\{name}", "wb") as f:
            f.write(base64.b64decode(shot["result"]["data"]))


def open_context(cdp_port: int, user_dir: str, url: str):
    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={user_dir}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1100", url,
    ])
    time.sleep(4)
    targets = json.loads(urllib.request.urlopen(
        f"http://127.0.0.1:{cdp_port}/json").read().decode())
    page = next(t for t in targets if t["type"] == "page")
    ws = ws_sync.connect(page["webSocketDebuggerUrl"], max_size=10 * 1024 * 1024)
    cdp = CDP(ws)
    cdp.send("Runtime.enable")
    cdp.send("Page.enable")
    return chrome, cdp


def main() -> int:
    result: dict = {}
    chrome_a, a = open_context(CDP_A, USER_DIR_A, f"{BASE}/#/attendance")
    time.sleep(2.5)
    # 访客 A：读取自己的访客标识（localStorage，独立浏览器上下文互不相同）
    vid_a = a.eval_js("localStorage.getItem('yjm-visitor-id')")
    result["visitor_a_id"] = vid_a
    # 幂等重跑：先重置 A 的演示空间（只影响 A），并重载 A 的页面
    api("POST", "/api/demo/reset", visitor=vid_a)
    time.sleep(1.0)
    a.send("Page.navigate", {"url": f"{BASE}/#/"})
    time.sleep(1.0)
    a.send("Page.navigate", {"url": f"{BASE}/#/attendance"})
    time.sleep(3.0)

    # A 真实点击「确认其余 N 人出勤」
    ok = a.click_element(
        "Array.from(document.querySelectorAll('button')).filter(function(e)"
        "{return e.textContent.indexOf('确认其余')>=0||"
        "e.textContent.indexOf('确认今日考勤')>=0})[0]")
    result["a_confirm_clicked"] = ok
    time.sleep(2.5)

    # A 续假（API 携带 A 的访客头；真实点击流已由 A0 脚本覆盖）
    seg = next(s for s in api("GET", "/api/leaves?month=2026-09", visitor=vid_a)["rows"]
               if s["code"] == "LS-0003")
    api("POST", f"/api/leaves/{seg['id']}/extend", {
        "end_date": "2026-09-25", "operator": "林老师"}, visitor=vid_a)
    refs_a = api("GET", "/api/refunds?month=2026-09", visitor=vid_a)
    result["a_meal_170"] = refs_a["meal"]["total_cents"] == 17000

    # 打开 B（独立浏览器配置）
    chrome_b, b = open_context(CDP_B, USER_DIR_B, f"{BASE}/#/refund?tab=meal")
    time.sleep(3.0)
    vid_b = b.eval_js("localStorage.getItem('yjm-visitor-id')")
    result["visitor_b_id"] = vid_b
    result["visitor_ids_differ"] = bool(vid_a and vid_b and vid_a != vid_b)
    # 幂等重跑：先重置 B 的演示空间（只影响 B），并重载 B 的页面
    api("POST", "/api/demo/reset", visitor=vid_b)
    time.sleep(1.0)
    b.send("Page.navigate", {"url": f"{BASE}/#/"})
    time.sleep(1.0)
    b.send("Page.navigate", {"url": f"{BASE}/#/refund?tab=meal"})
    time.sleep(3.0)

    # B 初次打开：初始草稿（160 试算，考勤未确认）
    refs_b = api("GET", "/api/refunds?month=2026-09", visitor=vid_b)
    result["b_initial_draft_160"] = refs_b["meal"]["total_cents"] == 16000
    b_body = ""
    for _ in range(10):
        b_body = (b.eval_js("document.body.innerText") or "")
        if "试算" in b_body or "未确认" in b_body:
            break
        time.sleep(0.6)
    result["b_page_shows_draft"] = ("试算" in b_body) or ("未确认" in b_body)
    b.shot("d1-b-initial-draft.png")

    # B 真实点击确认出勤 → 160 元确定
    b.send("Page.navigate", {"url": f"{BASE}/#/"})
    time.sleep(1.0)
    b.send("Page.navigate", {"url": f"{BASE}/#/attendance"})
    time.sleep(3.0)
    ok = b.click_element(
        "Array.from(document.querySelectorAll('button')).filter(function(e)"
        "{return e.textContent.indexOf('确认其余')>=0||"
        "e.textContent.indexOf('确认今日考勤')>=0})[0]")
    result["b_confirm_clicked"] = ok
    time.sleep(2.5)
    refs_b2 = api("GET", "/api/refunds?month=2026-09", visitor=vid_b)
    result["b_confirmed_160"] = refs_b2["meal"]["total_cents"] == 16000

    # B 重置（只重置 B 的演示空间）：A 仍为 170
    api("POST", "/api/demo/reset", visitor=vid_b)
    refs_b3 = api("GET", "/api/refunds?month=2026-09", visitor=vid_b)
    result["b_after_reset_draft"] = refs_b3["meal"]["total_cents"] == 16000
    refs_a2 = api("GET", "/api/refunds?month=2026-09", visitor=vid_a)
    result["a_still_170_after_b_reset"] = refs_a2["meal"]["total_cents"] == 17000

    # A 刷新后进度保持（同一访客刷新仍是自己）
    a.send("Page.navigate", {"url": f"{BASE}/#/"})
    time.sleep(1.0)
    a.send("Page.navigate", {"url": f"{BASE}/#/refund?tab=meal"})
    time.sleep(3.0)
    a_body = (a.eval_js("document.body.innerText") or "")
    result["a_page_shows_170"] = "170.00" in a_body or "170" in a_body
    a.shot("d1-a-refund-170.png")
    b.send("Page.navigate", {"url": f"{BASE}/#/"})
    time.sleep(1.0)
    b.send("Page.navigate", {"url": f"{BASE}/#/refund?tab=meal"})
    time.sleep(3.0)
    b_body2 = (b.eval_js("document.body.innerText") or "")
    result["b_page_back_to_draft"] = ("试算" in b_body2) or ("未确认" in b_body2)
    b.shot("d1-b-after-reset.png")

    # 双方名册 / 打印队列隔离（接口核对）
    a_children = {c["code"]: c["name"] for c in
                  api("GET", "/api/children", visitor=vid_a)["rows"]}
    b_children = {c["code"]: c["name"] for c in
                  api("GET", "/api/children", visitor=vid_b)["rows"]}
    result["roster_same_initial"] = a_children == b_children
    a_queue = [r["code"] for r in
               api("GET", "/api/leaves/queue?month=2026-09", visitor=vid_a)["rows"]]
    b_queue = [r["code"] for r in
               api("GET", "/api/leaves/queue?month=2026-09", visitor=vid_b)["rows"]]
    result["queue_isolated"] = a_queue == b_queue and a_queue
    # A 打一批并确认成功：A 队列减少，B 队列不变
    seg_a = next(s for s in api("GET", "/api/leaves?month=2026-09", visitor=vid_a)["rows"]
                 if s["code"] == "LS-0004")
    batch_a = api("POST", "/api/leaves/print-batch", {
        "month": "2026-09", "segment_ids": [seg_a["id"]], "operator": "林老师"},
        visitor=vid_a)
    api("POST", f"/api/leaves/print-batch/{batch_a['id']}/confirm", {
        "results": [{"page": 1, "result": "success"}],
        "confirm_token": batch_a["confirm_token"], "operator": "林老师"}, visitor=vid_a)
    a_queue2 = [r["code"] for r in
                api("GET", "/api/leaves/queue?month=2026-09", visitor=vid_a)["rows"]]
    b_queue2 = [r["code"] for r in
                api("GET", "/api/leaves/queue?month=2026-09", visitor=vid_b)["rows"]]
    result["a_queue_shrunk_b_untouched"] = (
        "LS-0004" not in a_queue2 and "LS-0004" in b_queue2)

    # 主库（单人模式主体）不受访客影响
    no_vid = api("GET", "/api/meta")
    result["main_visitor_mode"] = no_vid.get("visitor_mode") is True
    main_children = {c["code"]: c["name"] for c in api("GET", "/api/children")["rows"]}
    result["main_db_initial"] = main_children == a_children

    chrome_a.terminate()
    chrome_b.terminate()
    for c in (chrome_a, chrome_b):
        try:
            c.wait(timeout=5)
        except subprocess.TimeoutExpired:
            c.kill()

    with open(f"{EV}\\d1-visitor-browser.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    keys = ["visitor_ids_differ", "a_confirm_clicked", "a_meal_170",
            "b_initial_draft_160", "b_page_shows_draft", "b_confirm_clicked",
            "b_confirmed_160", "b_after_reset_draft", "a_still_170_after_b_reset",
            "a_page_shows_170", "b_page_back_to_draft",
            "queue_isolated", "a_queue_shrunk_b_untouched",
            "main_visitor_mode", "main_db_initial"]
    failed = [k for k in keys if not result.get(k)]
    print("D1 visitor browser:", "ALL OK" if not failed else f"HAS FAILURES {failed}")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
