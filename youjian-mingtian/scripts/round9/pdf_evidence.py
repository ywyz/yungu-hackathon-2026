# -*- coding: utf-8 -*-
"""PDF 证据生成（8319 隔离服务 + 无头 Chrome --print-to-pdf，仅输出到临时 PDF 文件）。

交付核对 #3：10 号五张两页 → 第 1 页成功、第 2 页失败 → 待补打 LS-0005/LS-0003 →
补打一页确认后队列为 0；保存两页与补打一页 PDF。
U2：11 号单日与跨月 PDF（A4 横向 B-K）。U4：07 草稿与确认版 PDF。
打印后核对不新增假段、金额与流水。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8319"
EV = r"C:\Users\yw980\code\hackthon\youjian-mingtian\docs\round9-evidence"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TMP = r"C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\pdfs"
PDF_PAGES = r"C:\Users\yw980\code\hackthon\youjian-mingtian\scripts\pdf_pages.py"


def api(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def print_pdf(url: str, name: str) -> str:
    out = f"{TMP}\\{name}"
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
        f"--user-data-dir={TMP}\\profile-{name}", "--window-size=1440,1100",
        "--no-pdf-header-footer", "--virtual-time-budget=15000",
        f"--print-to-pdf={out}", url,
    ], check=True, timeout=120, capture_output=True)
    return out


def count_pages(path: str) -> int:
    import io as _io
    ns = {}
    code = _io.open(PDF_PAGES, encoding="utf-8").read()
    exec(code, ns)
    return ns["count_pages"](path)


def media_box(path: str) -> list:
    data = open(path, "rb").read()
    m = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    return [float(x) for x in m.groups()] if m else []


def main() -> int:
    import pathlib
    pathlib.Path(TMP).mkdir(parents=True, exist_ok=True)
    result: dict = {}

    # ── 空间一：U2 的 11 号单日 / 跨月 ──
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    ch = {c["code"]: c["id"] for c in api("GET", "/api/children")["rows"]}
    api("POST", "/api/leaves", {
        "child_id": ch["K01"], "start": "2026-09-23", "end": "2026-09-23",
        "scope": "full", "leave_type": "sick", "reason": "发烧", "receiver": "林老师"})
    api("POST", "/api/leaves", {
        "child_id": ch["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "感冒", "receiver": "林老师"})
    api("POST", "/api/attendance/confirm", {"date": "2026-10-09", "operator": "林老师"})
    r11 = api("GET", "/api/reports/11?date_from=2026-09-25&date_to=2026-09-25")
    result["u2_single_day_rows"] = [r["child_code"] for r in r11["rows"]]

    p1 = print_pdf(f"{BASE}/#/print/11?date_from=2026-09-25&date_to=2026-09-25",
                   "u2-11-single-day.pdf")
    result["u2_single_day_pdf_pages"] = count_pages(p1)
    box = media_box(p1)
    result["u2_single_day_landscape"] = bool(box) and box[2] > box[3]
    r11c = api("GET", "/api/reports/11?date_from=2026-09-20&date_to=2026-10-31")
    result["u2_crossmonth_rows"] = sorted({r["date"] for r in r11c["rows"]})
    p2 = print_pdf(f"{BASE}/#/print/11?date_from=2026-09-20&date_to=2026-10-31",
                   "u2-11-crossmonth.pdf")
    result["u2_crossmonth_pdf_pages"] = count_pages(p2)

    # ── 空间二：U4 的 07 草稿与确认版 ──
    api("POST", "/api/demo/reset")
    p3 = print_pdf(f"{BASE}/#/print/07?month=2026-09", "u4-07-draft.pdf")
    result["u4_draft_pdf_pages"] = count_pages(p3)
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    p4 = print_pdf(f"{BASE}/#/print/07?month=2026-09", "u4-07-confirmed.pdf")
    result["u4_confirmed_pdf_pages"] = count_pages(p4)

    # ── 空间三：交付核对 #3 的 10 号五张两页 / 补打一页 ──
    api("POST", "/api/demo/reset")
    api("POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    before = {
        "segments": len([s for s in api("GET", "/api/leaves?month=2026-09")["rows"] if s["active"]]),
        "meal": api("GET", "/api/refunds?month=2026-09")["meal"]["total_cents"],
        "adjustments": len(api("GET", "/api/refunds?month=2026-09")["adjustments"]),
    }
    ids = [r["id"] for r in api("GET", "/api/leaves/queue?month=2026-09")["rows"]]
    batch = api("POST", "/api/leaves/print-batch", {
        "month": "2026-09", "segment_ids": ids, "operator": "林老师"})
    assert len(batch["pages"]) == 2
    p5 = print_pdf(f"{BASE}/#/print/10?month=2026-09", "u3-10-two-pages.pdf")
    result["u3_two_pages_pdf"] = count_pages(p5)
    # 第 1 页成功、第 2 页失败
    api("POST", f"/api/leaves/print-batch/{batch['id']}/confirm", {
        "results": [{"page": 1, "result": "success"}, {"page": 2, "result": "failed"}],
        "confirm_token": batch["confirm_token"], "operator": "林老师"})
    queue_left = [r["code"] for r in api("GET", "/api/leaves/queue?month=2026-09")["rows"]]
    result["u3_queue_left"] = queue_left
    result["u3_queue_left_ok"] = queue_left == ["LS-0005", "LS-0003"]
    # 补打一页：两段重建批次并确认成功 → 队列 0
    ids2 = [r["id"] for r in api("GET", "/api/leaves/queue?month=2026-09")["rows"]]
    batch2 = api("POST", "/api/leaves/print-batch", {
        "month": "2026-09", "segment_ids": ids2, "operator": "林老师"})
    assert len(batch2["pages"]) == 1 and len(batch2["pages"][0]["notes"]) == 2
    p6 = print_pdf(f"{BASE}/#/print/10?month=2026-09&codes=LS-0005,LS-0003",
                   "u3-10-reprint-one-page.pdf")
    result["u3_reprint_pdf_pages"] = count_pages(p6)
    api("POST", f"/api/leaves/print-batch/{batch2['id']}/confirm", {
        "results": [{"page": 1, "result": "success"}],
        "confirm_token": batch2["confirm_token"], "operator": "林老师"})
    queue_final = api("GET", "/api/leaves/queue?month=2026-09")["rows"]
    result["u3_queue_final_zero"] = len(queue_final) == 0
    # 打印不新增假段、金额或流水
    after = {
        "segments": len([s for s in api("GET", "/api/leaves?month=2026-09")["rows"] if s["active"]]),
        "meal": api("GET", "/api/refunds?month=2026-09")["meal"]["total_cents"],
        "adjustments": len(api("GET", "/api/refunds?month=2026-09")["adjustments"]),
    }
    result["u3_print_no_side_effects"] = before == after
    # 拷贝 PDF 到证据目录
    import shutil
    for name in ("u2-11-single-day.pdf", "u2-11-crossmonth.pdf", "u4-07-draft.pdf",
                 "u4-07-confirmed.pdf", "u3-10-two-pages.pdf", "u3-10-reprint-one-page.pdf"):
        shutil.copyfile(f"{TMP}\\{name}", f"{EV}\\{name}")

    with open(f"{EV}\\pdf-evidence.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    keys = ["u2_single_day_landscape", "u3_queue_left_ok",
            "u3_queue_final_zero", "u3_print_no_side_effects"]
    failed = [k for k in keys if not result.get(k)]
    ok_pdf = (result.get("u2_single_day_rows") == ["K02", "K03"]
              and result.get("u3_two_pages_pdf") == 2
              and result.get("u3_reprint_pdf_pages") == 1
              and "2026-09-23" in result.get("u2_crossmonth_rows", [])
              and "2026-10-09" in result.get("u2_crossmonth_rows", []))
    print("PDF evidence:", "ALL OK" if (not failed and ok_pdf) else "HAS FAILURES")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if (not failed and ok_pdf) else 1


if __name__ == "__main__":
    sys.exit(main())
