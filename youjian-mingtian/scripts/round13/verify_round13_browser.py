# -*- coding: utf-8 -*-
"""第十三轮真实 Chrome 业务验证：过期批次停止打印与重建输出新纸面、报表/病缺页面一致性核对。

- 自启自停临时 uvicorn（独立临时库）与无头 Chrome（独立临时 user-data-dir）；外部统计双重拦截。
- 真实鼠标坐标点击按钮；window.print 仅计数并采集打印层文字，不调用实体打印机。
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
from verify_leave_sickness_print import row_button_by_code  # noqa: E402

EV = ROOT / "docs" / "round13-evidence"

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


async def run_checks(cdp: AsyncCDP, base: str) -> dict:
    bag: dict = {"checks": {}, "details": {}}

    def check(key: str, ok: bool, detail) -> None:
        bag["checks"][key] = bool(ok)
        bag["details"][key] = detail
        print(f"[{'PASS' if ok else 'FAIL'}] {key}", flush=True)

    # ── 1. 核心：批次含 LS-0003（14天），另一窗口续假至 9/25（15天）后旧窗口首次打印 ──
    http_api(base, "POST", "/api/demo/reset")
    await cdp.goto(base + "/#/leave", 1.8)
    await cdp.reload(2.2)
    assert await cdp.click_btn("批量打印待打假条"), "打开批量打印弹窗失败"
    await asyncio.sleep(1.8)
    assert await cdp.click_btn("建立打印批次"), "建批失败"
    await asyncio.sleep(2.0)
    batch_text_before = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog')).filter(d=>d.getBoundingClientRect().width>0).map(d=>d.innerText).join(' ')"
    )
    # 另一窗口续假 LS-0003 至 9/25（14→15 天，版本 v1→v2）
    seg3 = next(s for s in http_api(base, "GET", "/api/leaves?month=2026-09")[1]["rows"] if s["code"] == "LS-0003")
    note_before = http_api(base, "GET", f"/api/leaves/{seg3['id']}/note")[1]
    st_ext, ext = http_api(base, "POST", f"/api/leaves/{seg3['id']}/extend", {"end_date": "2026-09-25"})
    assert st_ext == 200 and ext["content_version"] != note_before["content_version"], (st_ext, ext)

    await cdp.eval("window.__paper=[]; window.__printCount=0;")
    clicked_old = await cdp.click_btn("打印预览（浏览器打印/另存 PDF，不记成功）")
    await asyncio.sleep(2.0)
    calls_after_old = await cdp.eval("window.__printCount")
    paper_after_old = await cdp.eval("window.__paper")
    note_after_old = http_api(base, "GET", f"/api/leaves/{seg3['id']}/note")[1]
    hist_after_old = http_api(base, "GET", f"/api/leaves/{seg3['id']}/prints")[1]["rows"]
    batch_text_after_old = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog')).filter(d=>d.getBoundingClientRect().width>0).map(d=>d.innerText).join(' ')"
    )
    check(
        "r13_6_stale_batch_stops_no_window_print_no_silent_replace",
        clicked_old and calls_after_old == 0 and paper_after_old == []
        and note_after_old["print_status"] != "printed" and len(hist_after_old) == 0
        and batch_text_after_old == batch_text_before,
        {
            "window_print_calls": calls_after_old, "paper": paper_after_old,
            "ls0003_print_status": note_after_old["print_status"], "history_len": len(hist_after_old),
            "dialog_unchanged": batch_text_after_old == batch_text_before,
            "tips": await cdp.eval("Array.from(document.querySelectorAll('.el-message')).map(e=>e.textContent).join('|')"),
        },
    )

    # 重新建立批次 → 正确输出最新 15 天假条（关闭原批次弹窗后重新打开待打弹窗默认全选）
    await cdp.click_js(
        "(function(){var ds=Array.from(document.querySelectorAll('.el-dialog')).filter(d=>d.getBoundingClientRect().width>0);"
        "if(!ds.length)return null;var d=ds[ds.length-1];return d.querySelector('.el-dialog__headerbtn');})()"
    )
    await asyncio.sleep(0.8)
    ok_reopen = await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(2.0)
    ok_create2 = await cdp.click_btn("建立打印批次") if ok_reopen else False
    await asyncio.sleep(2.0)
    await cdp.eval("window.__paper=[]; window.__printCount=0;")
    ok_print2 = await cdp.click_btn("打印预览（浏览器打印/另存 PDF，不记成功）") if ok_create2 else False
    await asyncio.sleep(2.2)
    paper_new = await cdp.eval("window.__paper")
    calls_new = await cdp.eval("window.__printCount")
    has_15 = bool(paper_new) and ("请假15天" in paper_new[-1] or "15天" in paper_new[-1])
    has_old_14 = bool(paper_new) and ("需请假14天" in paper_new[-1])
    check(
        "r13_6_rebuilt_batch_prints_latest_15_days",
        ok_print2 and calls_new == 1 and has_15 and not has_old_14 and ("9月7日至9月25日" in paper_new[-1]),
        {"ok_print2": ok_print2, "window_print_calls": calls_new, "paper_last": paper_new[-1] if paper_new else ""},
    )
    await cdp.shot("r13-06-batch-after-extend-stopped.png")

    # 合法打印与历史快照保留：新建批次确认对应版本后打印历史完整
    st_rb, rb = http_api(base, "POST", "/api/leaves/print-batch", {"month": "2026-09", "segment_ids": [seg3["id"]]})
    bcur = http_api(base, "GET", f"/api/leaves/{seg3['id']}/note")[1]
    st_conf, conf = http_api(base, "POST", f"/api/leaves/print-batch/{rb['id']}/confirm", {
        "confirm_token": rb["confirm_token"], "results": [{"page": p["page"], "result": "success"} for p in rb["pages"]],
    })
    note_done = http_api(base, "GET", f"/api/leaves/{seg3['id']}/note")[1]
    check("r13_6_legal_print_history_preserved_and_reprint_ok",
          note_done["print_status"] == "printed" and any(p["content_version"] == bcur["content_version"] for p in note_done["print_history"]),
          {"batch_status": conf.get("status"), "print_status": note_done["print_status"], "history": note_done["print_history"]})

    # ── 2. R13 第一项伙食退费：leave_first 结果在 07/08 表打印层 DOM 中也与 30 元一致 ──
    http_api(base, "POST", "/api/demo/reset")
    for a, b_ in (("02", "03"), ("07", "08")):
        http_api(base, "POST", "/api/leaves", {
            "child_id": 1, "start": f"2026-09-{a}", "end": f"2026-09-{b_}", "scope": "full",
            "leave_type": "personal", "reason": "家中事", "receiver": "林老师",
        })
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-04", "is_workday": False})
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-26", "is_workday": True})
    for d in ("2026-09-25", "2026-09-26"):
        http_api(base, "POST", "/api/attendance/confirm", {"date": d})
    await cdp.goto(base + "/#/print/08?month=2026-09", 2.5)
    k01_row08 = await cdp.eval(
        "Array.from(document.querySelectorAll('#yjm-print-layer tr')).map(tr=>tr.innerText).find(t=>t.indexOf('K01')>=0)||''"
    )
    check("r13_1_meal_08_print_layer_30yuan_dates",
          "30.00" in k01_row08 and ("3天" in k01_row08 or "\t3\t" in k01_row08 or "3" in k01_row08.split("\t")),
          {"k01_row_in_08_layer": k01_row08})

    # ── 3. R13 第五项场景一：24 改休后病缺跟进页只列 23、25 两行且待联系不含 K01 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    http_api(base, "POST", "/api/leaves", {
        "child_id": 1, "start": "2026-09-23", "end": "2026-09-25", "scope": "full",
        "leave_type": "sick", "reason": "连续病假验证", "receiver": "林老师",
    })
    rows_s = http_api(base, "GET", "/api/sickness?month=2026-09")[1]["rows"]
    r23 = next(r for r in rows_s if r["child_id"] == 1 and r["date"] == "2026-09-23")
    http_api(base, "POST", f"/api/sickness/{r23['id']}/contact", {
        "outcome": "connected", "teacher": "林老师", "parent_name": "甲家长", "condition": "稳定", "submission_id": "browser-r13-c1",
    })
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-24", "is_workday": False})
    await cdp.goto(base + "/#/sickness", 1.5)
    await cdp.reload(2.5)
    page_info = await cdp.eval(
        "(()=>{var trs=Array.from(document.querySelectorAll('.el-table__body tr')).filter(tr=>tr.innerText.indexOf('连续病假验证')>=0);"
        "return {list_dates:trs.map(t=>t.innerText.split('\\t')[0].trim()), statuses:trs.map(t=>Array.from(t.querySelectorAll('.el-tag')).pop().innerText.trim()),"
        "text:document.querySelector('#app').innerText.slice(0,500)};})()"
    )
    rep11 = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
    k1r = sorted([r for r in rep11["rows"] if r["child_code"] == "K01"], key=lambda r: r["date"])
    check("r13_5_closed_midday_ui_rows_and_pending_consistent",
          [r["date"] for r in k1r] == ["2026-09-23", "2026-09-25"]
          and len({r["event_id"] for r in k1r}) == 1 and all(r["connected"] and r["status"] == "tracking" for r in k1r)
          and rep11["stats"]["pending_contact_count"] == 2
          and all(p["child_code"] != "K01" for p in rep11["stats"]["pending_contact_children"])
          and "幼儿乙、幼儿丙" in page_info["text"]
          and page_info["statuses"] == ["跟进中"] * len(page_info["statuses"]),
          {"ui_module_list_dates_incl_history": page_info["list_dates"], "ui_statuses": page_info["statuses"],
           "rep11_k1_dates": [r["date"] for r in k1r], "rep11_event_ids": [r["event_id"] for r in k1r],
           "pending": [p["child_code"] for p in rep11["stats"]["pending_contact_children"]]})

    bag["all_ok"] = all(bag["checks"].values())
    (EV / "round13-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
    return bag


async def main_async() -> int:
    EV.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yj13-browser-", ignore_cleanup_errors=True) as td:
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
                (EV / "round13-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
            print("SUMMARY", json.dumps({"all_ok": bag["all_ok"], "checks": bag["checks"], "fatal": bag.get("fatal")}, ensure_ascii=False), flush=True)
            return 0 if bag["all_ok"] else 1
        finally:
            if cdp is not None:
                try:
                    await cdp.close()
                except Exception:
                    pass
            stop_proc(proc)


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
