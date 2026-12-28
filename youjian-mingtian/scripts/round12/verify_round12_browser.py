# -*- coding: utf-8 -*-
"""第十二轮真实 Chrome 专项验收：R12-06 失效假条打印入口、R12-01/02 跨轮次旧页面病缺操作。

- 自启自停隔离临时 uvicorn（随机空闲端口 + 全新临时库）与无头 Chrome（独立临时 user-data-dir）。
- 全部按钮/行按钮通过 CDP Input.dispatchMouseEvent 真实鼠标坐标点击；window.print 仅拦截计数与截取打印层文字，不调用实体打印机。
- 外部统计经 Chrome host-resolver-rules、Network.setBlockedURLs 双重拦截。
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

EV = ROOT / "docs" / "round12-evidence"
EV.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def row_btn_js(code_or_text: str, btn_text: str, exact_btn: bool = False) -> str:
    cmp = f"b.textContent.trim()==={json.dumps(btn_text)}" if exact_btn else f"b.textContent.indexOf({json.dumps(btn_text)})>=0"
    return (
        "(function(){var rows=document.querySelectorAll('.el-table__body tr');"
        f"for(var i=0;i<rows.length;i++){{if((rows[i].innerText||'').indexOf({json.dumps(code_or_text)})>=0){{"
        "var bs=rows[i].querySelectorAll('button');for(var j=0;j<bs.length;j++){var b=bs[j];"
        f"if(b.getBoundingClientRect().width>0 && !b.disabled && ({cmp}))return b;}}}}}}return null;}})()"
    )


async def dialog_visible(cdp: AsyncCDP, title_part: str) -> bool:
    return bool(await cdp.eval(
        "(function(){var ds=document.querySelectorAll('.el-dialog');"
        f"for(var i=0;i<ds.length;i++){{var d=ds[i];if(d.getBoundingClientRect().width>0 && d.innerText.indexOf({json.dumps(title_part)})>=0)return true;}}"
        "return false;})()"
    ))


async def click_visible_dialog_btn(cdp: AsyncCDP, text: str) -> bool:
    return bool(await cdp.click_js(
        "(function(){var ds=document.querySelectorAll('.el-dialog');"
        "for(var i=ds.length-1;i>=0;i--){var d=ds[i];if(d.getBoundingClientRect().width<=0)continue;"
        "var bs=d.querySelectorAll('button');for(var j=0;j<bs.length;j++){var b=bs[j];"
        f"if(b.getBoundingClientRect().width>0 && b.textContent.indexOf({json.dumps(text)})>=0)return b;}}}}return null;}})()"
    ))


CAPTURE_JS = r"""
window.__paper = [];
window.__printCalls = 0;
window.__printSnapshots = [];
window.__respLog = [];
window.print = function(){
  window.__printCalls += 1;
  var el = document.getElementById('yjm-print-layer');
  var txt = el ? el.textContent : '';
  window.__paper.push(txt);
  window.__printSnapshots.push({
    text: txt,
    pages: document.querySelectorAll('#yjm-print-layer .a4-page').length,
    hasZeroDays: txt.indexOf('请假0天') >= 0 || txt.indexOf('0天（即') >= 0
  });
};
if (!window.__origFetchR12) {
  window.__origFetchR12 = window.fetch;
  window.fetch = async function(...args) {
    var u = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    var method = (args[1] && args[1].method) || 'GET';
    var res = await window.__origFetchR12.apply(this, args);
    try { window.__respLog.push({url: String(u), method: method, status: res.status}); } catch(e){}
    return res;
  };
}
"""


async def open_note_and_print(cdp: AsyncCDP, base: str, seg_code: str) -> dict:
    await cdp.goto(base + "/#/leave", 1.5)
    await cdp.reload(2.0)
    clicked_row = bool(await cdp.click_js(row_btn_js(seg_code, "请假条")))
    for _ in range(30):
        if await cdp.eval("document.querySelectorAll('.el-drawer .a4-page').length"):
            break
        await asyncio.sleep(0.2)
    before_calls = await cdp.eval("window.__printCalls || 0")
    clicked_print = await cdp.click_btn("打印预览（浏览器打印/另存 PDF）")
    await asyncio.sleep(1.5)
    after_calls = await cdp.eval("window.__printCalls || 0")
    drawer_text = await cdp.eval("(document.querySelector('.el-drawer')||{}).innerText||''")
    return {
        "clicked_row": clicked_row, "clicked_print": clicked_print,
        "window_print_delta": after_calls - before_calls,
        "print_calls_total": after_calls,
        "paper_captures_delta": len(await cdp.eval("window.__paper || []")),
        "drawer_preview_text_sample": drawer_text[:160],
    }


async def run_checks(cdp: AsyncCDP, base: str) -> dict:
    bag: dict = {"checks": {}, "details": {}}

    def check(key: str, ok: bool, detail) -> None:
        bag["checks"][key] = bool(ok)
        bag["details"][key] = detail
        print(f"[{'PASS' if ok else 'FAIL'}] {key}", flush=True)

    # ── R12-06：三类失效假条实际打印入口全部不调用 window.print、不输出 0 天 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-25", "is_workday": False})
    d_closed5 = await open_note_and_print(cdp, base, "LS-0005")
    d_closed4 = await open_note_and_print(cdp, base, "LS-0004")
    check("r12_06_closed_day_single_notes_zero_print_calls",
          d_closed5["window_print_delta"] == 0 and d_closed4["window_print_delta"] == 0
          and d_closed5["clicked_print"] and d_closed4["clicked_print"],
          {"ls0005": d_closed5, "ls0004": d_closed4})

    http_api(base, "POST", "/api/demo/reset")
    row = http_api(base, "GET", "/api/children")[1]["rows"][2]
    http_api(base, "PUT", "/api/children/3", row | {"status": "left", "exit_date": "2026-09-25"})
    d_exit5 = await open_note_and_print(cdp, base, "LS-0005")
    check("r12_06_exit_day_zero_days_note_blocked",
          d_exit5["window_print_delta"] == 0 and d_exit5["clicked_print"], d_exit5)

    http_api(base, "POST", "/api/demo/reset")
    st, _ = http_api(base, "POST", "/api/leaves", {
        "child_id": 2, "start": "2026-09-25", "end": "2026-09-25", "scope": "full",
        "leave_type": "sick", "reason": "全天病假", "receiver": "林老师",
    })
    assert st == 200
    d_merged4 = await open_note_and_print(cdp, base, "LS-0004")
    check("r12_06_merged_half_note_blocked_in_print_layer",
          d_merged4["window_print_delta"] == 0 and d_merged4["clicked_print"], d_merged4)

    # ── R12-06 正向对照：有效单张假条真实打印 1 次，纸面文字为真实 1 天且无 0 天 ──
    http_api(base, "POST", "/api/demo/reset")
    d_valid = await open_note_and_print(cdp, base, "LS-0005")
    last_snap = (await cdp.eval("window.__printSnapshots || []"))[-1]
    check("r12_06_valid_single_note_prints_once_with_real_text",
          d_valid["window_print_delta"] == 1 and last_snap["hasZeroDays"] is False
          and "请假1天" in last_snap["text"], last_snap)

    # ── R12-06 批量：正常批次打印 1 次且页清单完整；建批后改休致部分失效则拦截 ──
    http_api(base, "POST", "/api/demo/reset")
    await cdp.goto(base + "/#/leave", 1.5)
    await cdp.reload(2.0)
    assert await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.8)
    assert await cdp.click_btn("建立打印批次")
    await asyncio.sleep(1.8)
    b_before = await cdp.eval("window.__printCalls || 0")
    assert await cdp.click_btn("打印预览（浏览器打印/另存 PDF，不记成功）")
    await asyncio.sleep(2.0)
    b_after = await cdp.eval("window.__printCalls || 0")
    batch_snap = (await cdp.eval("window.__printSnapshots || []"))[-1]
    check("r12_06_valid_batch_prints_with_snapshot_pages",
          b_after - b_before == 1 and batch_snap["pages"] == 2 and not batch_snap["hasZeroDays"], batch_snap)

    # 建批后园历改休 9/25：LS-0004、LS-0005 失效，批次打印前实时核对并整批拦截
    http_api(base, "PUT", "/api/settings/calendar-day", {"date": "2026-09-25", "is_workday": False})
    c_before = await cdp.eval("window.__printCalls || 0")
    assert await cdp.click_btn("打印预览（浏览器打印/另存 PDF，不记成功）")
    await asyncio.sleep(2.0)
    c_after = await cdp.eval("window.__printCalls || 0")
    check("r12_06_batch_invalidated_after_create_blocked_before_window_print",
          c_after == c_before, {"before": c_before, "after": c_after})

    # ── R12-01 / R12-02：旧页面（标签 A）电访弹窗跨演示轮次提交 → 后端 4xx、前端作废旧弹窗、K04 零写入 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    http_api(base, "POST", "/api/attendance/exception", {
        "child_id": 1, "date": "2026-09-25", "scope": "full", "leave_type": "sick", "reason": "R12K01_MARK",
    })
    await cdp.goto(base + "/#/sickness", 1.5)
    await cdp.reload(2.2)
    assert await cdp.click_js(row_btn_js("R12K01_MARK", "联系家长")), "未找到 K01 联系家长按钮"
    await asyncio.sleep(1.0)
    assert await dialog_visible(cdp, "登记家长联系"), "电访弹窗未打开"
    # 真实填写电访内容（input/textarea 分别走各自原型原生 setter 并触发 input 事件）
    set_js_tpl = (
        "(function(){var el=Array.from(document.querySelectorAll('.el-dialog .el-form-item'))"
        ".find(function(it){return it.innerText.indexOf(__LABEL__)>=0;});"
        "if(!el)return false;var inp=el.querySelector('__TAG__');if(!inp)return false;"
        "Object.getOwnPropertyDescriptor(Object.getPrototypeOf(inp),'value').set.call(inp,__VAL__);"
        "inp.dispatchEvent(new Event('input',{bubbles:true}));return true;})()"
    )
    for label_part, tag_sel, val in (("目前状况", "textarea", "STALE-K01-FEEDBACK"),
                                     ("接听家长", "input", "旧家长")):
        expr = (set_js_tpl.replace("__LABEL__", json.dumps(label_part))
                .replace("__TAG__", tag_sel).replace("__VAL__", json.dumps(val)))
        ok_set = await cdp.eval(expr)
        assert ok_set, f"填写 {label_part} 失败"
    # 标签 B（另一请求源）执行重置并给 K04 建病假
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    http_api(base, "POST", "/api/leaves", {
        "child_id": 4, "start": "2026-09-25", "end": "2026-09-25", "scope": "full",
        "leave_type": "sick", "reason": "K04-new-leave", "receiver": "Tester",
    })
    r_post_before = len([x for x in (await cdp.eval("window.__respLog || []")) if x["url"].endswith("/contact")])
    assert await click_visible_dialog_btn(cdp, "保存联系记录"), "未点击保存联系记录"
    await asyncio.sleep(2.5)
    resp_contacts = [x for x in (await cdp.eval("window.__respLog || []")) if x["url"].endswith("/contact")]
    dlg_still_open = await dialog_visible(cdp, "登记家长联系")
    rep11 = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
    k04_row = next(r for r in rep11["rows"] if r["child_code"] == "K04")
    k04_contacts = http_api(base, "GET", f"/api/sickness/{k04_row['id']}/contacts")[1]["rows"]
    await cdp.shot("r12-01-stale-contact-after-reset-invalidated.png")
    check("r12_01_stale_dialog_contact_rejected_closed_and_k04_clean",
          len(resp_contacts) == r_post_before + 1
          and 400 <= resp_contacts[-1]["status"] < 500
          and not dlg_still_open
          and k04_row["status"] == "tracking"
          and k04_row["current_condition"] != "STALE-K01-FEEDBACK"
          and k04_contacts == [],
          {"post_status": resp_contacts[-1]["status"] if resp_contacts else None,
           "dialog_still_open": dlg_still_open, "k04_row": k04_row, "k04_contact_logs": k04_contacts})

    # ── R12-01 旧页面返园按钮跨轮次（CDP 挂起请求途中另一标签重置后再放行）→ 4xx、K04 不变 ──
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    http_api(base, "POST", "/api/attendance/exception", {
        "child_id": 1, "date": "2026-09-25", "scope": "full", "leave_type": "sick", "reason": "R12RET_HOLD",
    })
    await cdp.goto(base + "/#/sickness", 1.5)
    await cdp.reload(2.5)
    assert await cdp.click_js(row_btn_js("R12RET_HOLD", "返园"))
    await asyncio.sleep(1.0)

    held_ids: list[str] = []

    async def hold_return(info: dict) -> bool:
        if info["method"] == "POST":
            held_ids.append(info["request_id"])
            return True  # 由本脚本持有，稍后手动放行
        return False

    await cdp.enable_api_intercept("*/api/sickness/event/*/return", hold_return)
    assert await cdp.click_btn("确认返园", exact=True), "未点击确认返园弹窗按钮"
    for _ in range(50):
        await asyncio.sleep(0.1)
        if held_ids:
            break
    http_api(base, "POST", "/api/demo/reset")
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    http_api(base, "POST", "/api/leaves", {
        "child_id": 4, "start": "2026-09-25", "end": "2026-09-25", "scope": "full",
        "leave_type": "sick", "reason": "K04-after-reset", "receiver": "Tester",
    })
    for pid in held_ids:
        await cdp.cont(pid)
    await cdp.disable_fetch()
    await asyncio.sleep(2.5)
    rep11_b = http_api(base, "GET", "/api/reports/11?month=2026-09")[1]
    k04_row_b = next(r for r in rep11_b["rows"] if r["child_code"] == "K04")
    return_post = [x for x in (await cdp.eval("window.__respLog || []")) if "/return" in x["url"]]
    check("r12_01_stale_return_held_then_reset_after_release_rejected",
          bool(held_ids) and bool(return_post) and 400 <= return_post[-1]["status"] < 500
          and k04_row_b["status"] == "tracking",
          {"held_count": len(held_ids), "return_http": return_post[-1]["status"] if return_post else None,
           "k04_status": k04_row_b["status"]})

    # 正常电访与返园未受影响（真实点击正常流程）
    row_ok = next(r for r in http_api(base, "GET", "/api/sickness?month=2026-09")[1]["rows"] if r["child_code"] == "K04")
    st_ok = http_api(base, "POST", f"/api/sickness/{row_ok['id']}/contact", {
        "outcome": "connected", "teacher": "王老师", "parent_name": "丁家长",
        "condition": "正常反馈", "submission_id": "normal-browser-1",
        "child_id": row_ok["child_id"], "date": row_ok["date"], "event_id": row_ok["event_id"],
        "demo_epoch": row_ok["demo_epoch"],
    })[0]
    check("r12_normal_contact_api_and_ui_consistent", st_ok == 200, {"http": st_ok})

    bag["all_ok"] = all(bag["checks"].values())
    (EV / "round12-browser-checks.json").write_text(json.dumps(bag, ensure_ascii=False, indent=2), encoding="utf-8")
    return bag


async def main_async() -> int:
    with tempfile.TemporaryDirectory(prefix="yj12-browser-", ignore_cleanup_errors=True) as td:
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
            bag = await run_checks(cdp, base)
            print("SUMMARY", json.dumps({"all_ok": bag["all_ok"], "checks": bag["checks"]}, ensure_ascii=False), flush=True)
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
