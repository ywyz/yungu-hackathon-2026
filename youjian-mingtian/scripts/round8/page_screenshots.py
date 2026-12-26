"""第八轮页面实测截图：设置（另见 U1）、考勤、病缺、退费（含 F1/F3 待核状态页面）。"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.request

import websockets.sync.client as ws_sync

BASE = "http://127.0.0.1:8317"
CDP_PORT = 9223
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round8-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round8\chrome-profile2"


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


def navigate(ws, url: str, wait: float = 2.5, force: bool = False) -> None:
    if force:
        # 同页 hash 变化不会重挂 SPA：先跳到其他路由再进入目标页，确保 onMounted 重新执行
        ws_recv(ws, {"id": next_id(), "method": "Page.navigate",
                     "params": {"url": f"{BASE}/#/tables"}})
        time.sleep(0.8)
    ws_recv(ws, {"id": next_id(), "method": "Page.navigate", "params": {"url": url}})
    time.sleep(wait)


def children() -> dict:
    return {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}


def main() -> int:
    # 基线状态：初始草稿 + 确认 9/25 其余两人
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})

    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,1000", f"{BASE}/#/attendance",
    ])
    time.sleep(4)
    try:
        targets = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json").read().decode())
        page = next(t for t in targets if t["type"] == "page")
        with ws_sync.connect(page["webSocketDebuggerUrl"], max_size=10 * 1024 * 1024) as ws:
            ws_recv(ws, {"id": next_id(), "method": "Page.enable"})
            ws_recv(ws, {"id": next_id(), "method": "Runtime.enable"})
            time.sleep(2)

            # 考勤：9/25 已确认
            shot(ws, "attendance-confirmed.png")
            # 病缺追踪：乙、丙
            navigate(ws, f"{BASE}/#/sickness")
            shot(ws, "sickness-2children.png")
            # 退费：伙食费 / 保教费 / 晚托
            navigate(ws, f"{BASE}/#/refund")
            shot(ws, "refund-meal.png")
            navigate(ws, f"{BASE}/#/refund?tab=care", force=True)
            shot(ws, "refund-care.png")
            navigate(ws, f"{BASE}/#/refund?tab=afterschool", force=True)
            shot(ws, "refund-afterschool.png")

            # F1 页面状态：丁 19 次（19 天时核定）→ 账户已核 + 9/10 休园 + 配置 18 天
            ch = children()
            api("POST", "/api/afterschool/assess",
                {"child_id": ch["K04"], "month": "2026-09", "count": 19,
                 "zero_confirmed": False, "operator": "林老师", "note": "全月晚托请假"})
            row = next(c for c in api("GET", "/api/children")["rows"] if c["code"] == "K03")
            api("PUT", f"/api/children/{row['id']}", {**row, "refund_account_verified": "verified"})
            api("PUT", "/api/settings/calendar-day", {"date": "2026-09-10", "is_workday": False})
            api("PUT", "/api/settings/month-config?month=2026-09", {"workdays": 18})
            navigate(ws, f"{BASE}/#/refund?tab=afterschool", force=True)
            shot(ws, "f1-afterschool-overlimit-pending.png")
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})

            # F3 页面状态：配置 14 天、门槛 7/11（园历 19 天冲突，全月待核）
            api("PUT", "/api/settings/month-config?month=2026-09", {
                "workdays": 14,
                "care_tiers": [
                    {"ratio": 0.5, "min_days": 7},
                    {"ratio": 0.8, "min_days": 11},
                    {"ratio": 1.0, "min_days": None},
                ],
            })
            navigate(ws, f"{BASE}/#/refund?tab=care", force=True)
            shot(ws, "f3-care-conflict-hold.png")
            # 06 号表接口状态字段
            rep = api("GET", "/api/reports/06?month=2026-09")
            with open(f"{EV}\\f3-report06.json", "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=1)

            # 恢复基线
            api("POST", "/api/demo/reset")
            api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
        print("screenshots done")
        return 0
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
