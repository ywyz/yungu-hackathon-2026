# -*- coding: utf-8 -*-
"""重启持久化验证：造一条更正流水 → 停止 8319 服务 → 重启 → 核对更正仍保留。"""
import json
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8319"
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
BAT = r"C:\Users\yw980\code\hackthon\youjian-mingtian\scripts\round9\start_service_8319.bat"


def api(method, path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_health(timeout=30):
    for _ in range(timeout * 2):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1).read()
            return True
        except Exception:
            time.sleep(0.5)
    return False


def main() -> int:
    assert wait_health(5)
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    seg = next(s for s in api("GET", "/api/leaves?month=2026-09")["rows"] if s["code"] == "LS-0003")
    api("POST", f"/api/leaves/{seg['id']}/extend",
        {"end_date": "2026-09-25", "operator": "林老师"})
    before = api("GET", "/api/refunds?month=2026-09")
    n_adj = len(before["adjustments"])
    assert n_adj > 0 and before["meal"]["total_cents"] == 17000

    # 停止本轮自启的 8319 服务（按启动时记录的 PID 结束进程树）
    pids = open(r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\service-pids.txt").read()
    pid1 = int(pids.split("PID1=")[1].split()[0])
    subprocess.run(["taskkill", "/PID", str(pid1), "/T", "/F"], capture_output=True)
    time.sleep(3)
    up = wait_health(3)
    stopped = not up
    assert stopped, "服务未能停止"

    # 用同一临时库重启
    subprocess.Popen(["cmd", "/c", BAT], creationflags=subprocess.CREATE_NEW_CONSOLE)
    assert wait_health(40), "服务重启失败"
    after = api("GET", "/api/refunds?month=2026-09")
    ok = (len(after["adjustments"]) == n_adj
          and after["meal"]["total_cents"] == 17000
          and next(r for r in after["care"]["rows"] if r["child_code"] == "K04")["amount_cents"] == 45760)
    result = {"stopped": stopped, "adjustments_before": n_adj,
              "adjustments_after": len(after["adjustments"]),
              "meal_after_restart": after["meal"]["total_cents"],
              "ding_care_after_restart": next(
                  r for r in after["care"]["rows"] if r["child_code"] == "K04")["amount_cents"],
              "ok": ok}
    with open(f"{EV}\\restart-persistence.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("restart persistence:", "OK" if ok else "FAIL", result)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
