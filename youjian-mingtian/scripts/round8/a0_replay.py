"""A0 标准流程接口复跑（独立临时实例 127.0.0.1:8317），保存证据 JSON。"""
from __future__ import annotations

import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8317"
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round8-evidence"
MONTH = "2026-09"


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def save(name: str, data) -> None:
    with open(f"{EV}\\{name}", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def care_k04(refunds: dict):
    return next(r for r in refunds["care"]["rows"] if r["child_code"] == "K04")


def main() -> int:
    call("POST", "/api/demo/reset")
    draft = call("GET", f"/api/refunds?month={MONTH}")
    save("a0-1-draft.json", draft)
    ok = True

    def check(label, got, want):
        nonlocal ok
        flag = "OK " if got == want else "FAIL"
        if got != want:
            ok = False
        print(f"[{flag}] {label}: got={got} want={want}")

    check("草稿 09 合计", draft["afterschool"]["total_cents"], 10526)

    confirm = call("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    save("a0-2-confirm.json", confirm)
    r07 = call("GET", f"/api/reports/07?month={MONTH}")
    ref2 = call("GET", f"/api/refunds?month={MONTH}")
    n2 = call("GET", f"/api/reports/10?month={MONTH}")
    save("a0-2-07-confirmed.json", r07)
    save("a0-2-refunds-confirmed.json", ref2)
    save("a0-2-notes.json", n2)
    check("确认后 07 行数", len(r07["rows"]), 3)
    check("确认后 07 人次", r07["total_count"], 16)
    check("确认后 08 伙食费", ref2["meal"]["total_cents"], 16000)
    check("确认后 丁保教费", care_k04(ref2)["amount_cents"], 28600)
    check("确认后 09 合计", ref2["afterschool"]["total_cents"], 10526)
    check("确认后 假条张数", len(n2["notes"]), 5)

    seg3 = next(s for s in call("GET", f"/api/leaves?month={MONTH}")["rows"] if s["code"] == "LS-0003")
    ext = call("POST", f"/api/leaves/{seg3['id']}/extend",
               {"end_date": "2026-09-25", "operator": "林老师"})
    save("a0-3-extend.json", ext)
    r07x = call("GET", f"/api/reports/07?month={MONTH}")
    ref3 = call("GET", f"/api/refunds?month={MONTH}")
    save("a0-3-07.json", r07x)
    save("a0-3-refunds.json", ref3)
    check("续假后 07 行数", len(r07x["rows"]), 3)
    check("续假后 07 人次", r07x["total_count"], 17)
    check("续假后 08 伙食费", ref3["meal"]["total_cents"], 17000)
    check("续假后 丁保教费", care_k04(ref3)["amount_cents"], 45760)
    check("续假后 09 合计", ref3["afterschool"]["total_cents"], 10526)

    ding = next(c for c in call("GET", "/api/children")["rows"] if c["code"] == "K04")
    a15 = call("POST", "/api/afterschool/assess",
               {"child_id": ding["id"], "month": MONTH, "count": 15,
                "zero_confirmed": False, "operator": "林老师", "note": "演示：晚托核定改为15次"})
    save("a0-4-assess15.json", a15)
    ref4 = call("GET", f"/api/refunds?month={MONTH}")
    n4 = call("GET", f"/api/reports/10?month={MONTH}")
    save("a0-4-refunds.json", ref4)
    save("a0-4-notes.json", n4)
    k04 = next(r for r in ref4["afterschool"]["rows"] if r["child_code"] == "K04")
    k03 = next(r for r in ref4["afterschool"]["rows"] if r["child_code"] == "K03")
    check("丁核15后 丁金额", k04["amount_cents"], 7895)
    check("丁核15后 丙金额", k03["amount_cents"], 3158)
    check("丁核15后 09 合计", ref4["afterschool"]["total_cents"], 11053)
    check("晚托差额", ref4["afterschool"]["total_cents"] - ref3["afterschool"]["total_cents"], 527)
    check("全程 假条张数", len(n4["notes"]), 5)

    print("A0:", "ALL OK" if ok else "HAS FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
