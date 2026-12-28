# -*- coding: utf-8 -*-
"""R10-06/09/10/11/12/14 浏览器点击、打印层 DOM、PDF 内容与病缺时序实测。"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import AsyncCDP, EV, TMP_ROOT, http_api
import pdf_text

BASE = os.environ.get("R10_BASE", "http://127.0.0.1:8341")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


async def leave_seg(code: str):
    _, d = http_api(BASE, "GET", "/api/leaves?month=2026-09")
    return next(x for x in d["rows"] if x["code"] == code)


async def note_by_code(code: str):
    s = await leave_seg(code)
    _, n = http_api(BASE, "GET", f"/api/leaves/{s['id']}/note")
    return n


async def queue_codes(month="2026-09"):
    _, d = http_api(BASE, "GET", f"/api/leaves/queue?month={month}")
    return [r["code"] for r in d["rows"] if r.get("valid", True)]


async def click_dialog_btn(cdp: AsyncCDP, title_part: str, btn_text: str) -> bool:
    return await cdp.click_js(
        "(function(){var ds=document.querySelectorAll('.el-dialog');"
        f"for(var i=ds.length-1;i>=0;i--){{var d=ds[i];if(d.offsetParent!==null&&d.textContent.indexOf({json.dumps(title_part)})>=0){{"
        "var bs=d.querySelectorAll('button');for(var j=0;j<bs.length;j++){"
        f"if(bs[j].textContent.trim()==={json.dumps(btn_text)})return bs[j];}}}}}}"
        "return null;})()")


async def row_button_by_code(cdp: AsyncCDP, code: str, btn_part: str) -> bool:
    return await cdp.click_js(
        "(function(){var rows=document.querySelectorAll('.el-table__body tr');"
        f"for(var i=0;i<rows.length;i++){{if((rows[i].innerText||'').indexOf({json.dumps(code)})>=0){{"
        "var bs=rows[i].querySelectorAll('button');for(var j=0;j<bs.length;j++){"
        f"if(bs[j].textContent.indexOf({json.dumps(btn_part)})>=0)return bs[j];}}}}}}"
        "return null;})()")


async def single_print_test(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    s = await leave_seg("LS-0003")
    await cdp.goto(f"{BASE}/#/leave", 2.2)
    assert await row_button_by_code(cdp, "LS-0003", "请假条")
    for _ in range(30):
        if await cdp.eval("document.querySelectorAll('.el-drawer .a4-page').length"):
            break
        await asyncio.sleep(0.2)
    out["open_drawer_v1"] = "v1" in str(await cdp.eval("(document.querySelector('.el-drawer')||{}).innerText||''"))
    # 打开确认弹窗（冻结 v1），保存旧确认按钮引用与坐标供稍后重复点击
    assert await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.8)
    await cdp.eval(r"""
(function(){
  var ds=document.querySelectorAll('.el-dialog');
  for(var i=0;i<ds.length;i++){
    if(ds[i].offsetParent!==null && ds[i].textContent.indexOf('确认打印')>=0){
      var b=Array.from(ds[i].querySelectorAll('button')).find(x=>x.textContent.trim()==='确认');
      if(b){window.__staleBtn=b; var r=b.getBoundingClientRect(); window.__staleRect={x:r.left+r.width/2,y:r.top+r.height/2}; return true;}
    }
  }
  return false;
})()
""")
    out["dialog_shows_v1"] = "v1" in str(await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog')).filter(d=>d.offsetParent!==null).map(d=>d.innerText).join(' ')"))

    # 另一路径续假至 9/25 -> v2
    st, ext = http_api(BASE, "POST", f"/api/leaves/{s['id']}/extend", {"end_date": "2026-09-25"})
    out["extend_http"] = st
    await cdp.clear_fetch_log()

    # 第一次点击确认 -> 400；第二次（不关闭弹窗的坐标原位置点击 + 旧按钮 JS click）也不得再发请求
    first_clicked = await click_dialog_btn(cdp, "确认打印", "确认")
    for _ in range(30):
        if await cdp.eval("window.__fetchLog.some(x=>x.url.indexOf('/print')>=0 && x.method==='POST' && x.status)"):
            break
        await asyncio.sleep(0.1)
    r0 = await cdp.eval("(window.__staleRect || null)")
    if r0:
        await cdp.click_rect(r0)  # 原坐标真实鼠标点击（原弹窗已关闭）
    await cdp.eval("if(window.__staleBtn) window.__staleBtn.click();")  # 隐藏/已卸载旧按钮程序化点击
    await asyncio.sleep(1.5)

    logs = [x for x in await cdp.fetch_log() if "/api/leaves/" in x["url"] and x["url"].endswith("/print") and x["method"] == "POST"]
    out["single_print_post_count_after_double_click"] = len(logs)
    out["single_print_requests"] = [{"body": json.loads(x["body"]), "status": x.get("status"), "resp": x.get("response")} for x in logs]
    n_after = await note_by_code("LS-0003")
    out["after_stale_fail_status_v2"] = {
        "version": n_after["content_version"], "print_status": n_after["print_status"],
        "history": len(n_after["print_history"]),
        "in_queue": "LS-0003" in await queue_codes(),
    }
    out["drawer_refreshed_to_v2"] = "v2" in str(await cdp.eval("(document.querySelector('.el-drawer')||{}).innerText||''"))
    await cdp.shot("r10-06-stale-single-confirm-rejected-v2-queued.png")

    # 教师重新基于已刷新 v2 预览打开确认 -> 成功且只记 v2
    await cdp.clear_fetch_log()
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.8)
    out["reopened_dialog_shows_v2"] = "v2" in str(await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog')).filter(d=>d.offsetParent!==null).map(d=>d.innerText).join(' ')"))
    await click_dialog_btn(cdp, "确认打印", "确认")
    await asyncio.sleep(2.0)
    logs2 = [x for x in await cdp.fetch_log() if x["url"].endswith("/print") and x["method"] == "POST"]
    n_final = await note_by_code("LS-0003")
    out["fresh_confirm_bodies"] = [json.loads(x["body"]) for x in logs2]
    out["fresh_confirm_status"] = [x.get("status") for x in logs2]
    out["final_status_v2_printed_history1"] = (
        n_final["print_status"] == "printed" and len(n_final["print_history"]) == 1
        and n_final["print_history"][0]["content_version"] == 2
    )
    out["checks"] = {
        "double_click_only_one_request_400": len(logs) == 1 and logs[0].get("status") == 400
            and logs[0]["body"] and json.loads(logs[0]["body"])["content_version"] == 1
            and bool(json.loads(logs[0]["body"]).get("segment_uid")),
        "v2_not_marked_stays_queued": n_after["content_version"] == 2 and n_after["print_status"] != "printed"
            and n_after["print_history"] == [] and out["after_stale_fail_status_v2"]["in_queue"],
        "fresh_v2_confirm_ok": out["reopened_dialog_shows_v2"] and len(logs2) == 1
            and logs2[0].get("status") == 200 and json.loads(logs2[0]["body"])["content_version"] == 2
            and out["final_status_v2_printed_history1"],
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def select_radios_and_confirm(cdp: AsyncCDP, page1: str, page2: str | None) -> bool:
    # 按批次页行选择 radio
    rows_js = "document.querySelectorAll('.el-dialog .el-table__body tr')"
    n = await cdp.eval(f"{rows_js}.length")
    for ri in range(n):
        label = page1 if ri == 0 else (page2 if ri == 1 else None)
        if not label:
            continue
        ok = await cdp.click_js(
            f"(function(){{var r={rows_js}[{ri}];if(!r)return null;"
            "var labs=r.querySelectorAll('.el-radio');"
            f"for(var i=0;i<labs.length;i++){{if(labs[i].textContent.trim().indexOf({json.dumps(label)})>=0)return labs[i];}}"
            "return null;})()")
        if not ok:
            return False
        await asyncio.sleep(0.2)
    return await cdp.click_btn("确认打印结果")


async def render_batch_and_pdf(cdp: AsyncCDP, pdf_name: str, dom_name: str) -> dict:
    await cdp.eval("if(!window.__origPrint) window.__origPrint=window.print; window.print=function(){throw new Error('CAPTURE_HOLD');}")
    ok = await cdp.click_btn("打印预览（浏览器打印/另存 PDF，不记成功）")
    for _ in range(40):
        if await cdp.eval("document.querySelectorAll('#yjm-print-layer .a4-page').length"):
            break
        await asyncio.sleep(0.2)
    await asyncio.sleep(0.8)
    dom_pages = await cdp.eval(
        "Array.from(document.querySelectorAll('#yjm-print-layer .a4-page')).map(p=>Array.from(p.querySelectorAll('.note-slot[data-segment-code]')).map(s=>s.getAttribute('data-segment-code')))")
    path = await cdp.pdf(pdf_name)
    (EV / dom_name).write_text(json.dumps(dom_pages, ensure_ascii=False), encoding="utf-8")
    await cdp.eval("if(window.__origPrint) window.print=window.__origPrint; window.dispatchEvent(new Event('afterprint'));")
    return {"clicked": ok, "dom_pages": dom_pages, "pdf": str(path), "pdf_pages": pdf_text.extract_pages(str(path))}


async def batch_print_tests(cdp: AsyncCDP) -> dict:
    out: dict = {}
    # ── A. 超长 60 字原因：默认队列与建批排除、DOM/PDF/确认页一致 ──
    http_api(BASE, "POST", "/api/demo/reset")
    _, ch = http_api(BASE, "GET", "/api/children")
    k01 = next(c["id"] for c in ch["rows"] if c["code"] == "K01")
    long_reason = "长" * 60
    st, new_s = http_api(BASE, "POST", "/api/leaves", {
        "child_id": k01, "start": "2026-09-23", "end": "2026-09-23",
        "scope": "full", "leave_type": "personal", "reason": long_reason, "receiver": "林老师"})
    out["overlong_created"] = {"http": st, "code": new_s.get("code")}
    await cdp.goto(f"{BASE}/#/leave", 2.0)
    await cdp.reload(2.5)
    assert await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(2.0)
    out["queue_long_row_tip"] = await cdp.eval(
        "(function(){var rows=document.querySelectorAll('.el-dialog .el-table__body tr');"
        "for(var i=0;i<rows.length;i++){if(rows[i].innerText.indexOf('LS-0006')>=0){var cb=rows[i].querySelector('.el-checkbox input');"
        "return {text:rows[i].innerText, disabled:cb?cb.disabled:null};}}return null;})()")
    out["batch_button_before_create"] = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog button')).map(b=>b.textContent.trim()).filter(t=>t.indexOf('建立打印批次')>=0)")
    assert await cdp.click_btn("建立打印批次")
    await asyncio.sleep(1.5)
    batch_pages_text = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog .el-table__body tr')).map(r=>r.innerText)")
    out["batch_pages_text"] = batch_pages_text
    await cdp.shot("r10-09-overlong-batch-excluded.png")
    res_batch = await render_batch_and_pdf(cdp, "r10-09-overlong-excluded-batch.pdf", "r10-09-overlong-dom-pages.json")
    out["overlong_render"] = {"dom_pages": res_batch["dom_pages"]}
    exp_p1, exp_p2 = ["LS-0004", "LS-0001", "LS-0002"], ["LS-0005", "LS-0003"]
    pdf_pages_norm = [norm(t) for t in res_batch["pdf_pages"]]
    long_reason_present = any("长长长长长长" in t for t in pdf_pages_norm)

    # 核对 PDF 每页内容确为对应假条（用唯一区间+姓名组合判定）
    notes_map = {c: await note_by_code(c) for c in ["LS-0004", "LS-0001", "LS-0002", "LS-0005", "LS-0003"]}
    def marker(n):
        return norm(f"{n['child_name']}小朋友因{n['reason']}")
    # child_name 在 5 张内可能不同（甲乙丙丁等），配合 reason 片段验证归属
    def on_page(code, page_idx):
        t = pdf_pages_norm[page_idx]
        n = notes_map[code]
        return norm(n["child_name"]) in t and norm(n["days_text"] + "天") in t
    out["overlong_pdf_checks"] = {
        "page_count_2": len(res_batch["pdf_pages"]) == 2,
        "page1_keys": [c for c in exp_p1 if on_page(c, 0)],
        "page2_keys": [c for c in exp_p2 if on_page(c, 1)],
        "long_reason_absent": not long_reason_present,
    }

    # 确认第 1 页成功 -> 只标记实际第 1 页三张
    await cdp.click_js("Array.from(document.querySelectorAll('.el-dialog .el-table__body tr'))[0].querySelector('.el-radio')")
    await cdp.click_btn("确认打印结果")
    await asyncio.sleep(2.0)
    st_map = {}
    for c in ["LS-0004", "LS-0001", "LS-0002", "LS-0005", "LS-0003", "LS-0006"]:
        n = await note_by_code(c)
        st_map[c] = n["print_status"]
    q_after = await queue_codes()
    out["after_confirm_page1_status"] = st_map
    out["queue_after_page1"] = q_after
    await cdp.shot("r10-09-after-page1-confirm.png")

    # ── B. 正常 5 张两页：第 1 页成功第 2 页部分失败 -> 补打 2 张一页 -> 队列为 0 ──
    http_api(BASE, "POST", "/api/demo/reset")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    seg_before = len(http_api(BASE, "GET", "/api/leaves?month=2026-09")[1]["rows"])
    adj_before = len(http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]["adjustments"])
    await cdp.goto(f"{BASE}/#/leave", 1.0)
    await cdp.reload(2.5)
    await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.8)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(1.5)
    res5 = await render_batch_and_pdf(cdp, "r10-10-normal-5notes-two-pages.pdf", "r10-10-normal-dom-pages.json")
    notes5 = {c: await note_by_code(c) for c in ["LS-0004", "LS-0001", "LS-0002", "LS-0005", "LS-0003"]}
    # 每张以 range_text 或 reason+days_text 在对应 PDF 页命中核对（5 张区间/原因组合互不相同）
    p5 = [norm(t) for t in res5["pdf_pages"]]
    def note_hit(n, txt):
        return norm(n["child_name"]) in txt and norm(n["range_text"]) in txt
    pdf5_ok = (len(p5) == 2 and all(note_hit(notes5[c], p5[0]) for c in res5["dom_pages"][0])
               and all(note_hit(notes5[c], p5[1]) for c in res5["dom_pages"][1])
               and not any(note_hit(notes5[c], p5[1]) for c in res5["dom_pages"][0]))
    out["normal_5_pdf_ok"] = pdf5_ok

    await select_radios_and_confirm(cdp, "成功", "部分失败")
    await asyncio.sleep(2.0)
    q_partial = await queue_codes()
    out["partial_fail_queue"] = q_partial

    # 补打批次：2 张一页
    await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.8)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(1.5)
    res_rep = await render_batch_and_pdf(cdp, "r10-10-reprint-2notes-one-page.pdf", "r10-10-reprint-dom-pages.json")
    pr = [norm(t) for t in res_rep["pdf_pages"]]
    rep_ok = (len(pr) == 1 and len(res_rep["dom_pages"]) == 1 and len(res_rep["dom_pages"][0]) == 2
              and all(note_hit(notes5[c], pr[0]) for c in res_rep["dom_pages"][0]))
    out["reprint_pdf_ok"] = rep_ok
    # 全部页确认成功（radio 成功）
    nrows = await cdp.eval("document.querySelectorAll('.el-dialog .el-table__body tr').length")
    for ri in range(nrows):
        await cdp.click_js(f"document.querySelectorAll('.el-dialog .el-table__body tr')[{ri}].querySelector('.el-radio')")
    await cdp.click_btn("确认打印结果")
    await asyncio.sleep(2.0)
    q_final = await queue_codes()
    seg_after = len(http_api(BASE, "GET", "/api/leaves?month=2026-09")[1]["rows"])
    ref_after = http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]
    out["final_queue_count"] = len(q_final)
    out["no_side_effects"] = (seg_before == seg_after and adj_before == len(ref_after["adjustments"])
                              and ref_after["meal"]["total_cents"] == 16000)

    out["checks"] = {
        "overlong_invalid_unselected_and_tip": bool(out["queue_long_row_tip"] and out["queue_long_row_tip"]["disabled"]),
        "batch_pages_fixed_5_valid": res_batch["dom_pages"] == [exp_p1, exp_p2],
        "pdf_pages_match_batch_and_no_long": (out["overlong_pdf_checks"]["page_count_2"]
            and out["overlong_pdf_checks"]["long_reason_absent"]
            and res_batch["dom_pages"] == [exp_p1, exp_p2]),
        "page1_confirm_marks_exact_page1": all(st_map[c] == "printed" for c in exp_p1)
            and all(st_map[c] != "printed" for c in exp_p2 + ["LS-0006"])
            and "LS-0005" in q_after and "LS-0003" in q_after and "LS-0002" not in q_after,
        "normal_5_two_pages_pdf_content": pdf5_ok and res5["dom_pages"] == [exp_p1, exp_p2],
        "partial_fail_queue_2": set(q_partial) == {"LS-0005", "LS-0003"} and len(q_partial) == 2,
        "reprint_2_one_page_pdf_and_empty_queue": rep_ok and len(q_final) == 0,
        "no_side_effects": out["no_side_effects"],
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def standalone_print_test(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    await cdp.goto(f"{BASE}/#/print/07?month=2026-09", 2.8)
    out["r07_draft_version_title"] = await cdp.eval("(document.querySelector('#yjm-print-layer .print-doc-title')||{}).textContent||''")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    await cdp.reload(2.5)
    out["r07_confirmed_version_title"] = await cdp.eval("(document.querySelector('#yjm-print-layer .print-doc-title')||{}).textContent||''")
    await cdp.goto(f"{BASE}/#/print/notes?month=2026-09", 3.5)
    out["initial_9_pages"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .a4-page').length")
    out["initial_9_notes"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .note-slot[data-segment-code]').length")
    out["body_standalone_on_9"] = await cdp.eval("document.body.classList.contains('yjm-print-standalone')")

    # 同页 hash 切到 10 月 0 张
    await cdp.hash_to("#/print/notes?month=2026-10", 2.0)
    out["after_10_msg"] = await cdp.eval("document.body.innerText")
    out["after_10_layer_pages"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .a4-page').length")
    out["after_10_standalone_class"] = await cdp.eval("document.body.classList.contains('yjm-print-standalone')")
    out["after_10_style_tag"] = await cdp.eval("!!document.getElementById('yjm-page-style')")
    out["after_10_msg_visible"] = await cdp.eval(
        "(function(){var p=document.querySelector('.standalone-status p');if(!p)return false;var r=p.getBoundingClientRect();return r.width>0&&r.height>0&&getComputedStyle(document.getElementById('app')).display!=='none';})()")
    await cdp.shot("r10-14-standalone-empty-october-no-stale-layer.png")

    # 迟到 9 月响应不得恢复旧打印层：先进入 10 空态 -> 挂起一次 9 请求 -> 切回 10 -> 放行 9
    held_sep: list[str] = []
    hold_flag = {"on": False}

    async def on_notes10(p):
        if hold_flag["on"] and "month=2026-09" in p["url"]:
            held_sep.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/reports/10*", on_notes10)
    hold_flag["on"] = True
    await cdp.hash_to("#/print/notes?month=2026-09", 0.5)
    for _ in range(20):
        if held_sep:
            break
        await asyncio.sleep(0.1)
    await cdp.hash_to("#/print/notes?month=2026-10", 1.2)
    for rid in held_sep:
        await cdp.cont(rid)
    await asyncio.sleep(1.5)
    out["late_sep_after_10_layer_pages"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .a4-page').length")
    out["late_sep_still_empty_msg"] = "2026-10 暂无请假条" in str(await cdp.eval("document.body.innerText"))
    await cdp.disable_fetch()

    # 请求失败也不沿用旧成功内容：07 正常 -> 拦截 07 失败后切到另一查询
    await cdp.goto(f"{BASE}/#/print/07?month=2026-09", 2.5)
    out["r07_good_pages"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .table-print-page').length")
    out["r07_draft_title"] = await cdp.eval("(document.querySelector('#yjm-print-layer .print-doc-title')||{}).textContent||''")

    fail07 = {"on": True}

    async def on_r07(p):
        if fail07["on"]:
            await cdp.fail(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/reports/07*", on_r07)
    await cdp.hash_to("#/print/07?month=2026-10", 2.0)
    out["r07_fail_error_text"] = await cdp.eval("document.body.innerText")
    out["r07_fail_layer_pages"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .table-print-page').length")
    await cdp.disable_fetch()

    # 其它独立路径复测：10 与 11；离开独立路由后工作台正常显示
    await cdp.goto(f"{BASE}/#/print/10?month=2026-09", 2.5)
    out["route_10_notes"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .note-slot[data-segment-code]').length")
    await cdp.goto(f"{BASE}/#/print/11?date_from=2026-09-25&date_to=2026-09-25", 2.5)
    out["route_11_rows"] = await cdp.eval("document.querySelectorAll('#yjm-print-layer .print-table tbody tr').length")
    await cdp.hash_to("#/leave", 2.0)
    out["after_leave_standalone_class"] = await cdp.eval("document.body.classList.contains('yjm-print-standalone')")
    out["after_leave_app_visible"] = await cdp.eval("document.getElementById('app').getBoundingClientRect().width > 0")

    out["checks"] = {
        "initial_sep_5notes_2pages": out["initial_9_pages"] == 2 and out["initial_9_notes"] == 5 and out["body_standalone_on_9"],
        "switch_to_empty_oct_cleans_all": out["after_10_layer_pages"] == 0 and not out["after_10_standalone_class"]
            and not out["after_10_style_tag"] and out["after_10_msg_visible"] and "2026-10 暂无请假条" in out["after_10_msg"],
        "late_sep_does_not_restore": out["late_sep_after_10_layer_pages"] == 0 and out["late_sep_still_empty_msg"],
        "r07_draft_and_confirmed_and_fail_no_stale": "草稿" in out["r07_draft_version_title"]
            and "草稿" not in out["r07_confirmed_version_title"]
            and out["r07_good_pages"] == 1
            and out["r07_fail_layer_pages"] == 0 and "加载失败" in out["r07_fail_error_text"],
        "other_routes_and_leave_clean": out["route_10_notes"] == 5 and out["route_11_rows"] >= 1
            and not out["after_leave_standalone_class"] and out["after_leave_app_visible"],
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def pick_range_day(cdp: AsyncCDP, day: int) -> bool:
    ok_open = await cdp.click_js("document.querySelector('.el-date-editor')")
    await asyncio.sleep(0.5)
    ok1 = await cdp.click_js(
        f"(function(){{var t=document.querySelectorAll('.el-date-table')[0];if(!t)return null;"
        "var ds=t.querySelectorAll('td');for(var i=0;i<ds.length;i++){var d=ds[i].querySelector('div');"
        f"if(d&&d.textContent.trim()==='{day}'&&!/prev-month|next-month/.test(ds[i].className)){{return ds[i];}}}}"
        "return null;})()")
    await asyncio.sleep(0.3)
    ok2 = await cdp.click_js(
        f"(function(){{var t=document.querySelectorAll('.el-date-table')[0];if(!t)return null;"
        "var ds=t.querySelectorAll('td');for(var i=0;i<ds.length;i++){var d=ds[i].querySelector('div');"
        f"if(d&&d.textContent.trim()==='{day}'&&!/prev-month|next-month/.test(ds[i].className)){{return ds[i];}}}}"
        "return null;})()")
    await asyncio.sleep(1.2)
    return bool(ok_open and ok1 and ok2)


async def sickness_tests(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    _, ls = http_api(BASE, "GET", "/api/leaves?month=2026-09")
    s5 = next(x for x in ls["rows"] if x["code"] == "LS-0005")
    http_api(BASE, "POST", f"/api/leaves/{s5['id']}/correct", {"action": "change_type", "leave_type": "personal", "reason": "更正为事假"})

    await cdp.goto(f"{BASE}/#/sickness", 2.8)
    # 找到丙的已更正行：返园按钮 disabled，真实点击/JS 点击都不发请求
    out["corrected_row"] = await cdp.eval(r"""
(function(){
  var rows=document.querySelectorAll('.el-table__body tr');
  for(var i=0;i<rows.length;i++){
    if(rows[i].innerText.indexOf('已更正')>=0){
      var b=Array.from(rows[i].querySelectorAll('button')).find(x=>x.textContent.trim()==='返园');
      return {text:rows[i].innerText, disabled:b?b.disabled:null};
    }
  }
  return null;
})()
""")
    _, sick_list = http_api(BASE, "GET", "/api/sickness?month=2026-09")
    corr = next(r for r in sick_list["rows"] if r["status"] == "corrected")
    st_direct, direct_resp = http_api(BASE, "POST", f"/api/sickness/event/{corr['event_id']}/return")
    out["direct_return_http"] = st_direct
    out["direct_return_detail"] = direct_resp.get("detail")
    await cdp.clear_fetch_log()
    await cdp.eval(r"""
(function(){
  var rows=document.querySelectorAll('.el-table__body tr');
  for(var i=0;i<rows.length;i++){
    if(rows[i].innerText.indexOf('已更正')>=0){
      var b=Array.from(rows[i].querySelectorAll('button')).find(x=>x.textContent.trim()==='返园');
      if(b) b.click();
    }
  }
  return true;
})()
""")
    await asyncio.sleep(0.8)
    out["ui_corrected_return_posts"] = [x for x in await cdp.fetch_log() if "/return" in x["url"]]
    _, r11_before = http_api(BASE, "GET", "/api/reports/11?month=2026-09")
    out["report11_before_others_return"] = [r["child_code"] for r in r11_before["rows"]]

    # 正常跟进中的乙执行返园：真实点击行按钮 + 确认弹窗
    ok_ret = await cdp.eval(r"""
(function(){
  var rows=document.querySelectorAll('.el-table__body tr');
  for(var i=0;i<rows.length;i++){
    var b=Array.from(rows[i].querySelectorAll('button')).find(x=>x.textContent.trim()==='返园');
    if(b && !b.disabled){b.click();return true;}
  }
  return false;
})()
""")
    await asyncio.sleep(0.8)
    confirm_ret = await cdp.click_btn("确认返园")
    await asyncio.sleep(2.0)
    _, r11_after = http_api(BASE, "GET", "/api/reports/11?month=2026-09")
    out["other_tracking_return"] = {
        "btn_found": ok_ret, "confirm_clicked": confirm_ret,
        "report11_codes_after": [r["child_code"] for r in r11_after["rows"]],
        "report11_statuses": [r["status"] for r in r11_after["rows"]],
        "report11_stats": {k: r11_after["stats"][k] for k in ("children", "person_days", "half_sessions", "pending_contact_count")},
    }
    await cdp.shot("r10-11-corrected-excluded-tracking-returned.png")

    # ── R10-12 日期区间切换 + 未返回前清空 + 迟到响应不恢复 ──
    http_api(BASE, "POST", "/api/demo/reset")
    await cdp.goto(f"{BASE}/#/sickness", 1.5)
    await cdp.reload(2.8)
    # 先选 9/23 单日
    await pick_range_day(cdp, 23)
    rows_23 = await cdp.eval("Array.from(document.querySelectorAll('.el-table__body tr')).map(r=>r.innerText)")
    out["sep23_row_count"] = len(rows_23)

    held25: list[str] = []
    hold25 = {"on": False}

    async def on_sick(p):
        if hold25["on"] and "date_from=2026-09-25" in p["url"]:
            held25.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/sickness*", on_sick)
    hold25["on"] = True
    # 点击 9/25 两次（起止均为 25）；第一次点击后先挂起前一次区间请求
    await cdp.click_js("document.querySelector('.el-date-editor')")
    await asyncio.sleep(0.5)
    for _ in range(2):
        await cdp.click_js(
            "(function(){var t=document.querySelectorAll('.el-date-table')[0];if(!t)return null;"
            "var ds=t.querySelectorAll('td');for(var i=0;i<ds.length;i++){var d=ds[i].querySelector('div');"
            "if(d&&d.textContent.trim()==='25'&&!/prev-month|next-month/.test(ds[i].className))return ds[i];}"
            "return null;})()")
        await asyncio.sleep(0.4)
    for _ in range(20):
        if held25:
            break
        await asyncio.sleep(0.1)
    out["sep25_held"] = len(held25) >= 1
    out["rows_cleared_while_sep25_pending"] = await cdp.eval("document.querySelectorAll('.el-table__body tr').length") == 0
    out["stats_cleared_while_pending"] = await cdp.eval("!document.querySelector('.stat-row')")
    # 未返回前点击清空图标
    await cdp.eval("var e=document.querySelector('.el-date-editor .el-range__close-icon'); if(e) e.click();")
    await asyncio.sleep(0.5)
    for rid in held25:
        await cdp.cont(rid)
    await asyncio.sleep(1.8)
    out["after_clear_and_late_reply"] = {
        "rows": await cdp.eval("document.querySelectorAll('.el-table__body tr').length"),
        "stats_present": await cdp.eval("!!document.querySelector('.stat-row')"),
        "range_input_0": await cdp.eval("document.querySelectorAll('.el-range-input')[0].value"),
        "print_disabled": await cdp.eval("Array.from(document.querySelectorAll('button')).find(b=>b.textContent.indexOf('打印预览')>=0).disabled"),
    }
    await cdp.shot("r10-12-sickness-clear-then-late-response-stays-empty.png")
    await cdp.disable_fetch()

    st_s1, _ = http_api(BASE, "GET", "/api/sickness?date_from=2026-09-25")
    st_r1, _ = http_api(BASE, "GET", "/api/reports/11?date_from=2026-09-25")
    st_inv, _ = http_api(BASE, "GET", "/api/sickness?date_from=2026-09-26&date_to=2026-09-25")
    st_ok, _ = http_api(BASE, "GET", "/api/sickness?month=2026-09")
    out["pair_validation"] = {"sick_from_only": st_s1, "r11_from_only": st_r1, "inverted": st_inv, "month_ok": st_ok}

    out["checks"] = {
        "corrected_return_disabled_and_400": out["corrected_row"] and out["corrected_row"]["disabled"] is True
            and st_direct == 400 and len(out["ui_corrected_return_posts"]) == 0
            and out["report11_before_others_return"] == ["K02"],
        "valid_tracking_return_works": ok_ret and confirm_ret
            and [r["child_code"] for r in r11_after["rows"]] == ["K02"]
            and r11_after["rows"][0]["status"] == "returned"
            and r11_after["stats"]["pending_contact_count"] == 0
            and r11_after["stats"]["children"] == 1 and r11_after["stats"]["person_days"] == 1,
        "range_clear_drops_late_reply": out["sep25_held"] and out["rows_cleared_while_sep25_pending"]
            and out["stats_cleared_while_pending"] and out["after_clear_and_late_reply"]["rows"] == 0
            and not out["after_clear_and_late_reply"]["stats_present"]
            and out["after_clear_and_late_reply"]["range_input_0"] == ""
            and out["after_clear_and_late_reply"]["print_disabled"] is True,
        "pair_validation_400_and_month_200": st_s1 == 400 and st_r1 == 400 and st_inv == 400 and st_ok == 200,
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def main() -> int:
    cdp = await AsyncCDP.launch(9242, TMP_ROOT / "chrome-leave-sick-print")
    result: dict = {}
    try:
        result["single_print"] = await single_print_test(cdp)
        result["batch_print"] = await batch_print_tests(cdp)
        result["standalone_print"] = await standalone_print_test(cdp)
        result["sickness"] = await sickness_tests(cdp)
        result["all_ok"] = all(result[k]["all_ok"] for k in ("single_print", "batch_print", "standalone_print", "sickness"))
        (EV / "leave-sickness-print-browser.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        failed = {k: [ck for ck, cv in result[k]["checks"].items() if not cv]
                  for k in ("single_print", "batch_print", "standalone_print", "sickness") if not result[k]["all_ok"]}
        print(json.dumps({"all_ok": result["all_ok"], "failed": failed}, ensure_ascii=False))
        return 0 if result["all_ok"] else 1
    finally:
        await cdp.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
