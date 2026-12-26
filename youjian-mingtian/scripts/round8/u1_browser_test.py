"""U1 班级设置切月乱序：真实 Chrome 点击 + CDP 响应延迟，验证 9 月不被 10 月迟到响应污染。

场景：依次选 9 月 → 10 月 → 9 月，故意让 10 月的 month-config 响应最后到达。
预期：表单仍为 9 月的 19 个工作日与 10、15 天门槛；保存提交的也是 9 月数据；
10 月配置保持 18 天与 9、14 天门槛不变。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request

import websockets.sync.client as ws_sync

BASE = "http://127.0.0.1:8317"
CDP_PORT = 9222
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round8-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
USER_DIR = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round8\chrome-profile"

_js_reset = urllib.request.Request(BASE + "/api/demo/reset", data=b"", method="POST")


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0
        self.events: list[dict] = []
        self.paused: dict[int, dict] = {}  # requestId -> paused event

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
            else:
                self.events.append(msg)

    def drain(self, seconds: float = 1.0) -> None:
        """收取 seconds 内到达的事件（响应延迟由 Fetch 拦截控制）。"""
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

    def eval_js(self, expr: str):
        r = self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": False,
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


def month_config_request_month(paused: dict) -> str | None:
    url = paused["request"]["url"]
    if "month=" not in url:
        return None
    return url.split("month=")[1].split("&")[0]


def main() -> int:
    urllib.request.urlopen(_js_reset).read()
    chrome = subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={USER_DIR}", "--no-first-run", "--disable-gpu",
        "--window-size=1440,900", f"{BASE}/#/settings",
    ])
    time.sleep(4)
    try:
        targets = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json").read().decode())
        page = next(t for t in targets if t["type"] == "page" and "settings" in t["url"])
        ws_url = page["webSocketDebuggerUrl"]
        with ws_sync.connect(ws_url, max_size=10 * 1024 * 1024) as ws:
            cdp = CDP(ws)
            cdp.send("Runtime.enable")
            cdp.send("Page.enable")
            cdp.send("Network.enable")
            # 只拦截月度配置接口：10 月响应延迟 5 秒，其余立即放行
            cdp.send("Fetch.enable", {"patterns": [
                {"urlPattern": "*month-config*", "requestStage": "Request"}]})

            time.sleep(2)  # 等初始 9 月配置加载
            cdp.drain(0.5)
            for rid, p in list(cdp.paused.items()):
                cdp.continue_paused(rid)

            def select_month(label: str) -> None:
                assert cdp.click_element(
                    "document.querySelector('.el-select__wrapper') || document.querySelector('.el-select')"), "打开月份下拉失败"
                time.sleep(0.6)
                ok = cdp.click_element(
                    f"Array.from(document.querySelectorAll('.el-select-dropdown__item'))"
                    f".filter(function(e){{return e.textContent.trim()==='{label}'}})[0]")
                assert ok, f"点击月份 {label} 失败"
                time.sleep(0.4)

            # 依次选 9 月（已在）→ 10 月 → 9 月；10 月响应被扣住 5 秒
            select_month("2026-10")
            select_month("2026-09")
            held_10 = None
            cdp.drain(0.8)
            for rid, p in list(cdp.paused.items()):
                m = month_config_request_month(p)
                if m == "2026-10":
                    held_10 = rid  # 10 月响应最后放行
                else:
                    cdp.continue_paused(rid)
            assert held_10, "未拦截到 10 月配置请求（测试前置失败）"
            time.sleep(2)  # 9 月响应先到达
            cdp.continue_paused(held_10)  # 10 月迟到响应最后到达
            time.sleep(1.5)
            cdp.drain(0.5)

            # 表单值仍应为 9 月：19 个工作日、10/15 天门槛
            values = cdp.eval_js(
                "Array.from(document.querySelectorAll('.el-input-number input')).map(function(e){return e.value})")
            print("表单值（meal/base/after/workdays/t50/t80）:", values)
            form_ok = values[3] == "19" and values[4] == "10" and values[5] == "15"

            # 点击保存（按钮可用）并捕获实际请求体
            saved_before = len(cdp.events)
            ok_click = cdp.click_element(
                "Array.from(document.querySelectorAll('button')).filter(function(e)"
                "{return e.textContent.indexOf('保存配置')>=0})[0]")
            time.sleep(1.0)
            put_body = None
            for rid, p in list(cdp.paused.items()):
                if p["request"]["method"] == "PUT":
                    put_body = p["request"].get("postData")
                cdp.continue_paused(rid)
            cdp.drain(1.0)
            # 保存成功后页面自动重新加载当前月配置：放行迟到的重载请求再检查按钮状态
            for _ in range(3):
                cdp.drain(0.6)
                for rid in list(cdp.paused.keys()):
                    cdp.continue_paused(rid)
            time.sleep(0.5)
            print("保存请求体:", put_body)
            body = json.loads(put_body) if put_body else {}
            body_ok = (body.get("workdays") == 19
                       and [t.get("min_days") for t in body.get("care_tiers", [])][:2] == [10, 15])

            shot = cdp.send("Page.captureScreenshot", {"format": "png"})
            import base64
            with open(f"{EV}\\u1-settings-race.png", "wb") as f:
                f.write(base64.b64decode(shot["result"]["data"]))

            # 保存后重新读取两个月数据
            m09 = json.loads(urllib.request.urlopen(
                f"{BASE}/api/settings/month-config?month=2026-09").read().decode())
            m10 = json.loads(urllib.request.urlopen(
                f"{BASE}/api/settings/month-config?month=2026-10").read().decode())
            print("9 月配置:", m09["workdays"], [t["min_days"] for t in m09["care_tiers"]])
            print("10 月配置:", m10["workdays"], [t["min_days"] for t in m10["care_tiers"]])
            reread_ok = (m09["workdays"] == 19
                         and [t["min_days"] for t in m09["care_tiers"]][:2] == [10, 15]
                         and m10["workdays"] == 18
                         and [t["min_days"] for t in m10["care_tiers"]][:2] == [9, 14])
            # 保存按钮是否在迟到响应后被误禁用/可用（可用=与所选月份匹配）
            disabled = cdp.eval_js(
                "Array.from(document.querySelectorAll('button')).filter(function(e)"
                "{return e.textContent.indexOf('保存配置')>=0})[0].disabled")
            print("保存按钮 disabled:", disabled)
            button_ok = disabled is False

            result = {
                "form_values": values, "form_ok_9month": form_ok,
                "put_body": body, "put_body_ok": body_ok,
                "month_09_after": m09, "month_10_after": m10, "reread_ok": reread_ok,
                "save_button_disabled": disabled, "button_ok": button_ok,
                "screenshot": "u1-settings-race.png",
            }
            with open(f"{EV}\\u1-settings-race.json", "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=1)
            all_ok = form_ok and body_ok and reread_ok and button_ok
            print("U1:", "ALL OK" if all_ok else "HAS FAILURES",
                  {"form_ok": form_ok, "body_ok": body_ok,
                   "reread_ok": reread_ok, "button_ok": button_ok})
            return 0 if all_ok else 1
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()


if __name__ == "__main__":
    sys.exit(main())
