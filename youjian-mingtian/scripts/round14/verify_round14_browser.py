# -*- coding: utf-8 -*-
"""第十四轮四组业务修复的真实 Chrome 验证（真实鼠标坐标点击 + 独立临时库 + 独立端口）。

- 自启自停临时 uvicorn 与无头 Chrome（独立临时 user-data-dir）；不触碰在用服务或实体打印机。
- 覆盖：1) 园历恢复后 07/08/10 打印层与实际分段；2) 名册 UI 关闭/恢复晚托缴费的待核与定案状态；
  3) 病缺页真实点击返园（含休园历史行不否决、旧弹窗原行已更正拒绝、刷新后有效行返园成功）；
  4) 每日考勤 UI 登记例外 FIRST→REVISED、首次留空补填、重复确认保留与 11 号表一致。
"""
from __future__ import annotations

import asyncio
import json
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "round10"))

import browser_common as bc  # noqa: E402
from browser_common import AsyncCDP, http_api, start_uvicorn, stop_proc  # noqa: E402

EV = ROOT / "docs" / "round14-evidence" / "r14-browser"

CAPTURE_JS = r"""
window.__paper = [];
window.__printCount = 0;
window.print = function(){
  window.__printCount += 1;
  var el = document.getElementById('yjm-print-layer');
  window.__paper.push(el ? el.textContent : '');
};
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _row_btn_expr(date_s: str, child_name: str, btn_text: str) -> str:
    return (
        "(function(){var trs=Array.from(document.querySelectorAll('.el-table__body tr')).filter(function(tr){"
        f"return tr.innerText.indexOf({json.dumps(date_s)})>=0 && tr.innerText.indexOf({json.dumps(child_name)})>=0;"
        "});if(!trs.length)return null;var tr=trs[trs.length-1];"
        "var bs=Array.from(tr.querySelectorAll('button')).filter(function(x){return x.textContent.trim()==="
        f"{json.dumps(btn_text)} && !x.disabled;}});return bs.length?bs[bs.length-1]:null;}})()"
    )


def _dialog_reason_input_expr() -> str:
    return (
        "(function(){var ds=Array.from(document.querySelectorAll('.el-dialog')).filter(function(d){"
        "return d.getBoundingClientRect().width>0;});if(!ds.length)return null;var d=ds[ds.length-1];"
        "var fis=Array.from(d.querySelectorAll('.el-form-item')).filter(function(fi){"
        "var l=fi.querySelector('.el-form-item__label');return l&&l.textContent.trim()==='原因';});"
        "return fis.length?fis[0].querySelector('input'):null;})()"
    )


def _dialog_switch_expr(label: str) -> str:
    return (
        "(function(){var ds=Array.from(document.querySelectorAll('.el-dialog')).filter(function(d){"
        "return d.getBoundingClientRect().width>0;});if(!ds.length)return null;var d=ds[ds.length-1];"
        "var fis=Array.from(d.querySelectorAll('.el-form-item')).filter(function(fi){"
        f"var l=fi.querySelector('.el-form-item__label');return l&&l.textContent.trim()==={json.dumps(label)};}});"
        "return fis.length?fis[0].querySelector('.el-switch'):null;})()"
    )


async def _edit_exception_reason(cdp: AsyncCDP, reason: str) -> bool:
    # 考勤表首列是编号 K01，直接定位 K01 行的「登记例外」按钮
    ok_open = await cdp.click_js(
        "(function(){var trs=Array.from(document.querySelectorAll('.el-table__body tr')).filter(function(tr){"
        "return tr.innerText.split('\\t')[0].trim()==='K01';});if(!trs.length)return null;"
        "return Array.from(trs[0].querySelectorAll('button')).find(function(b){return b.textContent.trim()==='登记例外';});})()"
    )
    await asyncio.sleep(0.6)
    if not ok_open:
        return False
    ok_set = await cdp.set_input(_dialog_reason_input_expr(), reason)
    if not ok_set:
        return False
    ok_save = await cdp.click_btn("保存例外", exact=True)
    await asyncio.sleep(1.5)
    return ok_save


async def run_checks(cdp: AsyncCDP, base: str) -> dict:
    bag: dict = {"checks": {}, "details": {}}

    def check(key: str, ok: bool, detail) -> None:
        bag["checks"][key] = bool(ok)
        bag["details"][key] = detail
        print(f"[{'PASS' if ok else 'FAIL'}] {key}", flush=True)

    def sick_row(n: str, child_code: str = "K01"):
        _, lst = http_api(base, "GET", "/api/sickness?month=2026-09")
        return next(r for r in lst["rows"] if r["child_code"] == child_code and r["date"] == f"2026-09-{n}")

    # ── 1. 伙食：两段事假 close→restore 后，07/08/10 打印层 DOM 与分段、流水一致 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-04"})
    http_api(base, "POST", "/api/leaves", {
        "child_id": 1, "start": "2026-09-02", "end": "2026-09-03", "scope": "full",
        "leave_type": "personal", "reason": "家中事", "receiver": "林老师",
    })
    http_api(base, "POST", "/api/leaves", {
        "child_id": 1, "start": "2026-09-07", "end": "2026-09-08", "scope": "full",
        "leave_type": "personal", "reason": "家中事", "receiver": "林老师",
    })
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-04", "is_workday": False})
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-04", "is_workday": True})
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-04"})
    await cdp.goto(base + "/#/print/08?month=2026-09", 2.5)
    row08 = await cdp.eval(
        "Array.from(document.querySelectorAll('#yjm-print-layer tr')).map(function(tr){return tr.innerText;})"
        ".find(function(t){return t.indexOf('K01')>=0;})||''"
    )
    await cdp.goto(base + "/#/print/07?month=2026-09", 2.5)
    rows07 = await cdp.eval(
        "Array.from(document.querySelectorAll('#yjm-print-layer tbody tr')).map(function(tr){return tr.innerText;})"
        ".filter(function(t){return t.indexOf('幼儿甲')>=0;})"
    )
    await cdp.goto(base + "/#/print/10?month=2026-09", 2.5)
    text10 = await cdp.eval("document.getElementById('yjm-print-layer') ? document.getElementById('yjm-print-layer').innerText : ''")
    _, rf = http_api(base, "GET", "/api/refunds?month=2026-09")
    net_meal = sum(a["diff_cents"] for a in rf["adjustments"] if a["child_code"] == "K01" and a["category"] == "meal")
    check(
        "r14_1_ui_print_layers_07_08_10_restored_20yuan_two_notes",
        "20.00" in row08 and "40.00" not in row08 and ("2026-09-03" in row08) and ("2026-09-08" in row08)
        and "2026-09-04" not in row08 and len(rows07) == 2 and net_meal == 2000
        and "9月2日至9月3日" in text10 and "9月7日至9月8日" in text10 and "9月2日至9月8日" not in text10,
        {"row08": row08, "rows07": rows07, "net_meal": net_meal, "has_two_ranges_in_10": "9月7日至9月8日" in text10},
    )
    await cdp.shot("r14-1-08-print-layer-after-restore.png")

    # ── 2. 晚托：名册真实鼠标点击关闭/恢复 K04 晚托缴费开关，09 待核与定案同步 ──
    http_api(base, "POST", "/api/demo/reset")
    for date_str in http_api(base, "GET", "/api/refunds?month=2026-11")[1]["pending_dates"]:
        http_api(base, "POST", "/api/attendance/confirm", {"date": date_str})
    for cid in (3, 4):
        child = next(x for x in http_api(base, "GET", "/api/children")[1]["rows"] if x["id"] == cid)
        http_api(base, "PUT", f"/api/children/{cid}", child | {"refund_account_verified": "verified"})
        http_api(base, "POST", "/api/afterschool/assess", {"child_id": cid, "month": "2026-11", "count": 21, "zero_confirmed": False})

    async def toggle_paid_ui(want_off: bool):
        await cdp.goto(base + "/#/roster", 1.5)
        await cdp.reload(2.0)
        clicked_edit = await cdp.click_js(
            "(function(){var trs=Array.from(document.querySelectorAll('.el-table__body tr')).filter(function(tr){"
            "return tr.innerText.split('\\t')[0].trim()==='K04';});if(!trs.length)return null;"
            "return Array.from(trs[trs.length-1].querySelectorAll('button')).find(function(b){return b.textContent.trim()==='编辑';});})()"
        )
        await asyncio.sleep(0.6)
        clicked_switch = await cdp.click_js(_dialog_switch_expr("晚托缴费")) if clicked_edit else False
        await asyncio.sleep(0.3)
        clicked_save = await cdp.click_btn("保存", exact=True) if clicked_switch else False
        await asyncio.sleep(1.5)
        return clicked_edit and clicked_switch and clicked_save

    ok_off = await toggle_paid_ui(True)
    r09_off = http_api(base, "GET", "/api/reports/09?month=2026-11")[1]
    await cdp.goto(base + "/#/print/09?month=2026-11", 2.5)
    p09_off_text = await cdp.eval("document.getElementById('yjm-print-layer') ? document.getElementById('yjm-print-layer').innerText : ''")
    ok_on = await toggle_paid_ui(False)
    r09_on = http_api(base, "GET", "/api/reports/09?month=2026-11")[1]
    rf_on = http_api(base, "GET", "/api/refunds?month=2026-11")[1]
    as_led = [(a["child_code"], a["diff_cents"]) for a in rf_on["adjustments"] if a["category"] == "afterschool"]
    check(
        "r14_2_roster_ui_toggle_afterschool_pending_and_restore_no_dup_ledger",
        ok_off and ok_on and r09_off["total_cents"] == 10000 and r09_off["total_pending"] is True
        and r09_off["finalizable"] is False and r09_on["total_cents"] == 20000
        and r09_on["total_pending"] is False and r09_on["finalizable"] is True
        and sorted(as_led) == [("K03", 10000), ("K04", 10000)],
        {"ui_off_ok": ok_off, "ui_on_ok": ok_on,
         "off": {k: r09_off[k] for k in ("total_cents", "total_pending", "finalizable")},
         "on": {k: r09_on[k] for k in ("total_cents", "total_pending", "finalizable")},
         "ledger": as_led, "print09_off_snippet": p09_off_text[:300]},

    )

    # ── 3a. 病缺返园：9/24 改休有历史行，真实点击 9/25 返园成功（未接通与已接通各一遍） ──
    for connected in (False, True):
        http_api(base, "POST", "/api/demo/reset")
        http_api(base, "POST", "/api/leaves", {
            "child_id": 1, "start": "2026-09-23", "end": "2026-09-25", "scope": "full",
            "leave_type": "sick", "reason": "UI返园验证", "receiver": "林老师",
        })
        if connected:
            r23 = sick_row("23")
            http_api(base, "POST", f"/api/sickness/{r23['id']}/contact", {
                "teacher": "林老师", "outcome": "connected", "parent_name": "甲家长", "condition": "好转",
                "submission_id": f"r14-ui-{connected}",
            })
        http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-24", "is_workday": False})
        await cdp.goto(base + "/#/sickness", 1.5)
        await cdp.reload(2.5)
        clicked_ret = await cdp.click_js(_row_btn_expr("2026-09-25", "幼儿甲", "返园"))
        await asyncio.sleep(0.6)
        clicked_confirm = await cdp.click_btn("确认返园", exact=True) if clicked_ret else False
        await asyncio.sleep(1.8)
        rep11 = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
        k1_11 = [r for r in rep11["rows"] if r["child_code"] == "K01"]
        mod = http_api(base, "GET", "/api/sickness?month=2026-09")[1]["rows"]
        h24 = next(r for r in mod if r["child_code"] == "K01" and r["date"] == "2026-09-24")
        contacts_n = len(http_api(base, "GET", f"/api/sickness/{sick_row('23')['id']}/contacts")[1]["rows"])
        check(
            f"r14_3_ui_click_valid_row_return_with_closed_sibling_{'contacted' if connected else 'uncontacted'}",
            clicked_ret and clicked_confirm and len(k1_11) == 2 and all(r["status"] == "returned" for r in k1_11)
            and "K01" not in [p["child_code"] for p in rep11["stats"]["pending_contact_children"]]
            and h24["status"] == "tracking" and h24["in_formal_report"] is False
            and contacts_n == (1 if connected else 0),
            {"clicked_ret": clicked_ret, "clicked_confirm": clicked_confirm,
             "k1_11_status": [(r["date"], r["status"]) for r in k1_11],
             "row24_history": (h24["status"], h24["in_formal_report"]), "contacts": contacts_n},
        )
        if connected:
            await cdp.shot("r14-3-ui-valid-row-return-after.png")

    # ── 3b. 旧弹窗原行 9/24 已更正：旧窗口真实点击确认返园被拒绝，刷新后 9/25 有效行成功 ──
    http_api(base, "POST", "/api/demo/reset")
    seg24 = http_api(base, "POST", "/api/leaves", {
        "child_id": 1, "start": "2026-09-24", "end": "2026-09-24", "scope": "full",
        "leave_type": "sick", "reason": "旧弹窗验证", "receiver": "林老师",
    })[1]
    await cdp.goto(base + "/#/sickness", 1.5)
    await cdp.reload(2.5)
    opened_old_dialog = await cdp.click_js(_row_btn_expr("2026-09-24", "幼儿甲", "返园"))
    await asyncio.sleep(0.6)
    dialog_txt_before = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-message-box')).filter(function(d){return d.getBoundingClientRect().width>0;}).map(function(d){return d.innerText;}).join(' ')"
    )
    http_api(base, "POST", f"/api/leaves/{seg24['id']}/extend", {"end_date": "2026-09-25"})
    http_api(base, "POST", f"/api/leaves/{seg24['id']}/correct", {"action": "restore_days", "dates": ["2026-09-24"], "reason": "实际出勤"})
    clicked_old_confirm = await cdp.click_btn("确认返园", exact=True) if opened_old_dialog else False
    await asyncio.sleep(2.0)
    msgs_stale = await cdp.eval("Array.from(document.querySelectorAll('.el-message')).map(function(e){return e.textContent;})")
    rep11_stale = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
    k1_stale = [r for r in rep11_stale["rows"] if r["child_code"] == "K01"]
    await cdp.shot("r14-3-ui-stale-dialog-rejected.png")

    clicked_fresh = await cdp.click_js(_row_btn_expr("2026-09-25", "幼儿甲", "返园"))
    await asyncio.sleep(0.6)
    clicked_fresh_confirm = await cdp.click_btn("确认返园", exact=True) if clicked_fresh else False
    await asyncio.sleep(1.8)
    rep11_fresh = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
    k1_fresh = [r for r in rep11_fresh["rows"] if r["child_code"] == "K01"]
    check(
        "r14_3_ui_stale_dialog_rejected_then_fresh_row_return_ok",
        opened_old_dialog and "幼儿甲" in dialog_txt_before and clicked_old_confirm
        and any("零写入" in m for m in msgs_stale)
        and len(k1_stale) == 1 and k1_stale[0]["date"] == "2026-09-25" and k1_stale[0]["status"] == "tracking"
        and "K01" in [p["child_code"] for p in rep11_stale["stats"]["pending_contact_children"]]
        and clicked_fresh and clicked_fresh_confirm and len(k1_fresh) == 1 and k1_fresh[0]["status"] == "returned"
        and "K01" not in [p["child_code"] for p in rep11_fresh["stats"]["pending_contact_children"]],
        {"dialog_before": dialog_txt_before, "stale_messages": msgs_stale,
         "stale_k1_11": [(r["date"], r["status"]) for r in k1_stale],
         "fresh_k1_11": [(r["date"], r["status"]) for r in k1_fresh]},
    )

    # ── 4. 每日考勤 UI 登记例外：FIRST→REVISED、重确认保留、留空补填 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    await cdp.goto(base + "/#/attendance", 2.5)
    await cdp.reload(3.0)
    ui1 = await _edit_exception_reason(cdp, "FIRST")
    _, sick1 = http_api(base, "GET", "/api/sickness?month=2026-09")
    r_first = next(r["reason"] for r in sick1["rows"] if r["child_code"] == "K01" and r["date"] == "2026-09-25")
    ui2 = await _edit_exception_reason(cdp, "REVISED")
    _, rep11_rev = http_api(base, "GET", "/api/reports/11?month=2026-09")
    r11_rev = [r["reason"] for r in rep11_rev["rows"] if r["child_code"] == "K01" and r["date"] == "2026-09-25"]
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    _, sick_re = http_api(base, "GET", "/api/sickness?month=2026-09")
    r_re = [r["reason"] for r in sick_re["rows"] if r["child_code"] == "K01" and r["date"] == "2026-09-25"]

    # 查看病缺追踪页面 DOM 同步显示 REVISED
    await cdp.goto(base + "/#/sickness", 1.5)
    await cdp.reload(2.5)
    sick_ui_text = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-table__body tr')).map(function(tr){return tr.innerText;})"
        ".filter(function(t){return t.indexOf('2026-09-25')>=0 && t.indexOf('幼儿甲')>=0;}).join('\\n')"
    )

    # 另一幼儿 K02 首次留空 → UI 主动补填
    async def edit_k2(reason: str) -> bool:
        clicked = await cdp.click_js(
            "(function(){var trs=Array.from(document.querySelectorAll('.el-table__body tr')).filter(function(tr){"
            "return tr.innerText.split('\\t')[0].trim()==='K02';});if(!trs.length)return null;"
            "return Array.from(trs[0].querySelectorAll('button')).find(function(b){return b.textContent.trim()==='登记例外';});})()"
        )
        await asyncio.sleep(0.6)
        if not clicked:
            return False
        ok_s = await cdp.set_input(_dialog_reason_input_expr(), reason)
        ok_sv = await cdp.click_btn("保存例外", exact=True) if ok_s else False
        await asyncio.sleep(1.5)
        return bool(ok_sv)

    await cdp.goto(base + "/#/attendance", 1.5)
    await cdp.reload(2.5)
    k2_blank = await edit_k2("")
    k2_fill = await edit_k2("电话补填原因")
    _, rep11_all = http_api(base, "GET", "/api/reports/11?month=2026-09")
    k1_11_reason = [r["reason"] for r in rep11_all["rows"] if r["child_code"] == "K01"]
    k2_11_reason = [r["reason"] for r in rep11_all["rows"] if r["child_code"] == "K02"]
    check(
        "r14_4_ui_exception_reason_first_revised_reconfirm_and_blank_fill",
        ui1 and ui2 and r_first == "FIRST" and r11_rev == ["REVISED"] and r_re == ["REVISED"]
        and "REVISED" in sick_ui_text and k2_blank and k2_fill and k2_11_reason == ["电话补填原因"],
        {"k1_after_first_ui": r_first, "k1_11_after_revise_ui": r11_rev, "k1_after_reconfirm": r_re,
         "k1_in_sickness_ui": "REVISED" in sick_ui_text, "k2_after_blank_and_fill_11": k2_11_reason,
         "k1_11_rows_count": len(k1_11_reason)},
    )

    bag["all_ok"] = all(bag["checks"].values())
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "round14-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
    return bag


async def main_async() -> int:
    EV.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yj14-browser-", ignore_cleanup_errors=True) as td:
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
                (EV / "round14-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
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
