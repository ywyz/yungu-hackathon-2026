# -*- coding: utf-8 -*-
"""第十五轮真实 Chrome 验证：五组伙食 08/10 打印预览 + 返园后恢复中间工作日的页面与待办一致性。

自启自停独立临时库 uvicorn 与无头 Chrome；真实鼠标坐标点击返园与确认弹窗；不调用实体打印机。
"""
from __future__ import annotations

import asyncio
import json
import socket
import sys
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "scripts" / "round10"))
sys.path.insert(0, str(APP / "scripts" / "round14"))

import browser_common as bc  # noqa: E402
from browser_common import AsyncCDP, http_api, start_uvicorn, stop_proc  # noqa: E402
from verify_round14_browser import _row_btn_expr, free_port  # noqa: E402

EV = APP / "docs" / "round15-evidence" / "r15-browser"

CAPTURE_JS = r"""
window.__paper = [];
window.__printCount = 0;
window.print = function(){
  window.__printCount += 1;
  var el = document.getElementById('yjm-print-layer');
  window.__paper.push(el ? el.textContent : '');
};
"""


async def run_checks(cdp: AsyncCDP, base: str) -> dict:
    bag: dict = {"checks": {}, "details": {}}

    def check(key: str, ok: bool, detail) -> None:
        bag["checks"][key] = bool(ok)
        bag["details"][key] = detail
        print(f"[{'PASS' if ok else 'FAIL'}] {key}", flush=True)

    def post(path: str, **body):
        st, r = http_api(base, "POST", "/api/" + path, body or None)
        assert st == 200, (path, st, r)
        return r

    def put(path: str, **body):
        st, r = http_api(base, "PUT", "/api/" + path, body or None)
        assert st == 200, (path, st, r)
        return r

    def begin():
        post("demo/reset")
        post("attendance/confirm", date="2026-09-25")

    def leave(a: int, b: int, kind: str = "personal"):
        return post("leaves", child_id=1, start=f"2026-09-{a:02d}", end=f"2026-09-{b:02d}",
                    scope="full", leave_type=kind, reason="Test", receiver="Demo")

    # 五组伙食：08 打印层金额与日期逐组核对，另核对有效段与 10 假条区间
    specs = [
        ("original", 20.0, ["2026-09-03", "2026-09-08"], ["9月2日至9月3日", "9月7日至9月8日"]),
        ("calendar_first", 20.0, ["2026-09-03", "2026-09-08"], ["9月2日至9月3日", "9月7日至9月8日"]),
        ("extend", 30.0, ["2026-09-03", "2026-09-08", "2026-09-09"], ["9月2日至9月3日", "9月7日至9月9日"]),
        ("restore_day", 10.0, ["2026-09-03"], ["9月2日至9月3日"]),
        ("change_type", 20.0, ["2026-09-03", "2026-09-08"], ["9月2日至9月3日", "9月7日至9月8日"]),
    ]
    for key, yuan, dates, ranges in specs:
        begin()
        if key == "calendar_first":
            put("settings/calendar-day", date="2026-09-04", is_workday=False)
        first = leave(2, 3)
        leave(7, 8)
        if key != "calendar_first":
            put("settings/calendar-day", date="2026-09-04", is_workday=False)
        if key == "extend":
            post(f"leaves/{first['id']}/extend", end_date="2026-09-09")
        elif key == "restore_day":
            post(f"leaves/{first['id']}/correct", action="restore_days", dates=["2026-09-08"], reason="early")
        elif key == "change_type":
            post(f"leaves/{first['id']}/correct", action="change_type", leave_type="sick", reason="correction")
        put("settings/calendar-day", date="2026-09-04", is_workday=True)
        post("attendance/confirm", date="2026-09-04")

        await cdp.goto(base + "/#/print/08?month=2026-09", 1.8)
        await cdp.reload(2.2)
        row08 = await cdp.eval(
            "Array.from(document.querySelectorAll('#yjm-print-layer tr')).map(function(tr){return tr.innerText;})"
            ".find(function(t){return t.indexOf('K01')>=0;})||''"
        )
        notes10 = [n["range_text"] for n in http_api(base, "GET", "/api/reports/10?month=2026-09")[1]["notes"] if n["child_code"] == "K01"]
        rf = http_api(base, "GET", "/api/refunds?month=2026-09")[1]
        net = sum(a["diff_cents"] for a in rf["adjustments"] if a["child_code"] == "K01" and a["category"] == "meal")
        segs = [s for s in http_api(base, "GET", "/api/leaves?month=2026-09")[1]["rows"] if s["child_code"] == "K01" and s["active"]]
        amount_ok = f"{yuan:.2f}" in row08 and all(dt in row08 for dt in dates) and net == int(yuan * 100)
        notes_ok = all(r in notes10 for r in ranges) and len(notes10) == 2
        check(f"r15_browser_meal_{key}", amount_ok and notes_ok and len(segs) == 2,
              {"row08": row08, "ranges10": notes10, "net": net, "active_segs": len(segs)})

    # 两组病缺：真实鼠标点击返园后恢复 9/24，核对页面待联系卡片、模块状态与 11 号表/首页
    for connected in (True, False):
        begin()
        leave(23, 25, "sick")
        rows0 = http_api(base, "GET", "/api/sickness?month=2026-09")[1]["rows"]
        r23 = next(r for r in rows0 if r["child_id"] == 1 and r["date"] == "2026-09-23")
        if connected:
            post(f"sickness/{r23['id']}/contact", teacher="林老师", parent_name="甲家长",
                 outcome="connected", condition="好转", submission_id=f"r15-b-{connected}")
        put("settings/calendar-day", date="2026-09-24", is_workday=False)
        await cdp.goto(base + "/#/sickness", 1.5)
        await cdp.reload(2.3)
        clicked = await cdp.click_js(_row_btn_expr("2026-09-25", "幼儿甲", "返园"))
        await asyncio.sleep(0.6)
        confirmed = await cdp.click_btn("确认返园", exact=True) if clicked else False
        await asyncio.sleep(1.6)
        put("settings/calendar-day", date="2026-09-24", is_workday=True)
        post("attendance/confirm", date="2026-09-24")
        await cdp.reload(2.3)
        page_text = await cdp.eval("document.querySelector('#app').innerText")
        k1_rows = await cdp.eval(
            "Array.from(document.querySelectorAll('.el-table__body tr')).map(function(tr){return tr.innerText;})"
            ".filter(function(t){return t.indexOf('幼儿甲')>=0 && (t.indexOf('2026-09-23')>=0||t.indexOf('2026-09-24')>=0||t.indexOf('2026-09-25')>=0);})"
        )
        rep11 = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
        r11_k1 = [r for r in rep11["rows"] if r["child_code"] == "K01"]
        home = http_api(base, "GET", "/api/overview?date=2026-09-25")[1]["todos"]
        contacts = http_api(base, "GET", f"/api/sickness/{r23['id']}/contacts")[1]["rows"]
        ok = (
            clicked and confirmed and len(r11_k1) == 3 and len({r["event_id"] for r in r11_k1}) == 1
            and all(r["status"] == "returned" for r in r11_k1)
            and len(k1_rows) == 3 and all("已返园" in t for t in k1_rows)
            and "幼儿甲、幼儿乙、幼儿丙" not in page_text
            and [p["child_code"] for p in home["pending_contact_children"]] == ["K02", "K03"]
            and len(contacts) == (1 if connected else 0)
        )
        check(f"r15_browser_return_restore_midday_{'contacted' if connected else 'uncontacted'}", ok, {
            "ui_k1_status_count": [sum("已返园" in t for t in k1_rows), len(k1_rows)],
            "r11_event_ids": sorted({r["event_id"] for r in r11_k1}),
            "home_pending": [p["child_code"] for p in home["pending_contact_children"]],
            "contacts": len(contacts),
        })
        if connected:
            await cdp.shot("r15-2-returned-middle-restored-ui.png")

    bag["all_ok"] = all(bag["checks"].values())
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "round15-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
    return bag


async def main_async() -> int:
    EV.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yj15-browser-", ignore_cleanup_errors=True) as td:
        work = Path(td)
        bc.EV = EV
        bc.TMP_ROOT = work / "logs"
        bc.TMP_ROOT.mkdir(parents=True, exist_ok=True)
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        proc = start_uvicorn(port, work / "main.db", False, work / "visitors")
        cdp = None
        try:
            cdp = await AsyncCDP.launch(
                free_port(), work / "chrome-profile",
                extra_flags=["--no-proxy-server", "--host-resolver-rules=MAP ai.yungu.org 127.0.0.1"],
            )
            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": CAPTURE_JS})
            try:
                bag = await run_checks(cdp, base)
            except Exception as exc:
                import traceback
                bag = {"all_ok": False, "checks": {}, "fatal": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()}
                (EV / "round15-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
            print("SUMMARY", json.dumps({"all_ok": bag["all_ok"], "checks": bag["checks"], "fatal": bag.get("fatal")}, ensure_ascii=False), flush=True)
            return 0 if bag["all_ok"] else 1
        finally:
            if cdp is not None:
                try:
                    await cdp.close()
                except Exception:
                    pass
            stop_proc(proc)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
