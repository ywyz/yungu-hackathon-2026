"""表格中心 06/09 预览抽屉实测：F1/F3 状态下用真实点击打开抽屉并截图。"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.request

import websockets.sync.client as ws_sync

BASE = "http://127.0.0.1:8317"
CDP_PORT = 9224
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round8-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round8\chrome-profile3"


def api(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


_next = [0]


def next_id() -> int:
    _next[0] += 1
    return _next[0]


def ws_recv(ws, msg: dict) -> dict:
    ws.send(json.dumps(msg))
    while True:
        got = json.loads(ws.recv(timeout=30))
        if got.get("id") == msg["id"]:
            return got


def shot(ws, name: str) -> None:
    r = ws_recv(ws, {"id": next_id(), "method": "Page.captureScreenshot",
                     "params": {"format": "png"}})
    with open(f"{EV}\\{name}", "wb") as f:
        f.write(base64.b64decode(r["result"]["data"]))


def navigate(ws, url: str, wait: float = 2.5) -> None:
    ws_recv(ws, {"id": next_id(), "method": "Page.navigate", "params": {"url": url}})
    time.sleep(wait)


def eval_js(ws, expr: str):
    r = ws_recv(ws, {"id": next_id(), "method": "Runtime.evaluate", "params": {
        "expression": expr, "returnByValue": True}})
    return r.get("result", {}).get("result", {}).get("value")


def click_preview(ws, code: str) -> None:
    # 真实点击指定卡片上的「预览」按钮
    rect = eval_js(ws, (
        "(function(){var cards=document.querySelectorAll('.el-card');"
        "for (var i=0;i<cards.length;i++){"
        " if(cards[i].textContent.indexOf('" + code + "')>=0){"
        "  var btns=cards[i].querySelectorAll('button');"
        "  for (var j=0;j<btns.length;j++){"
        "   if(btns[j].textContent.indexOf('预览')>=0){"
        "    var r=btns[j].getBoundingClientRect();"
        "    return {x:r.left+r.width/2,y:r.top+r.height/2};}}}}"
        "return null;})()"))
    assert rect, f"未找到 {code} 卡片的预览按钮"
    ws_recv(ws, {"id": next_id(), "method": "Input.dispatchMouseEvent", "params": {
        "type": "mousePressed", "x": rect["x"], "y": rect["y"], "button": "left", "clickCount": 1}})
    ws_recv(ws, {"id": next_id(), "method": "Input.dispatchMouseEvent", "params": {
        "type": "mouseReleased", "x": rect["x"], "y": rect["y"], "button": "left", "clickCount": 1}})
    time.sleep(2)


def main() -> int:
    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1000", f"{BASE}/#/tables",
    ])
    time.sleep(4)
    try:
        targets = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json").read().decode())
        page = next(t for t in targets if t["type"] == "page")
        with ws_sync.connect(page["webSocketDebuggerUrl"], max_size=10 * 1024 * 1024) as ws:
            ws_recv(ws, {"id": next_id(), "method": "Page.enable"})
            ws_recv(ws, {"id": next_id(), "method": "Runtime.enable"})
            time.sleep(1)

            # F1 状态
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
            ch = {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}
            api("POST", "/api/afterschool/assess",
                {"child_id": ch["K04"], "month": "2026-09", "count": 19,
                 "zero_confirmed": False, "operator": "林老师", "note": "全月晚托请假"})
            row = next(c for c in api("GET", "/api/children")["rows"] if c["code"] == "K03")
            api("PUT", f"/api/children/{row['id']}", {**row, "refund_account_verified": "verified"})
            api("PUT", "/api/settings/calendar-day", {"date": "2026-09-10", "is_workday": False})
            api("PUT", "/api/settings/month-config?month=2026-09", {"workdays": 18})
            navigate(ws, f"{BASE}/#/")
            navigate(ws, f"{BASE}/#/tables")
            click_preview(ws, "09")
            shot(ws, "f1-tables-09-preview.png")

            # F3 状态
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
            api("PUT", "/api/settings/month-config?month=2026-09", {
                "workdays": 14,
                "care_tiers": [
                    {"ratio": 0.5, "min_days": 7},
                    {"ratio": 0.8, "min_days": 11},
                    {"ratio": 1.0, "min_days": None},
                ],
            })
            navigate(ws, f"{BASE}/#/")
            navigate(ws, f"{BASE}/#/tables")
            click_preview(ws, "06")
            shot(ws, "f3-tables-06-preview.png")

            # 恢复基线
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
        print("tables previews done")
        return 0
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
