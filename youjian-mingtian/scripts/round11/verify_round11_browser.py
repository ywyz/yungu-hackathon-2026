# -*- coding: utf-8 -*-
"""第十一轮真实 Chrome 综合验收（R11-07 打印乱序全路径、R11-09 前端病缺/联系记录、R11-05 保存防重、R11-03 09/04 纸面）。

- 自启自停独立临时 uvicorn（随机空闲端口）与全新临时库；使用已构建 frontend/dist。
- 全部打印仅检查打印层 DOM 和临时 PDF（解析真实文字），不调用实体打印机。
- 外部统计域名通过 CDP Network.setBlockedURLs 与 Chrome host-resolver-rules 双重阻断。
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
R10_SCRIPTS = ROOT / "scripts" / "round10"
sys.path.insert(0, str(R10_SCRIPTS))

import browser_common as bc  # noqa: E402
from browser_common import AsyncCDP, http_api, start_uvicorn, stop_proc  # noqa: E402
from pdf_text import extract_pages  # noqa: E402
from verify_leave_sickness_print import row_button_by_code, select_radios_and_confirm  # noqa: E402

EV = ROOT / "docs" / "round11-evidence"
EV.mkdir(parents=True, exist_ok=True)
bc.EV = EV  # 截图/PDF 统一写入 round11-evidence，不写 round10-evidence


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def results_bag() -> dict:
    return {"checks": {}, "details": {}}


def check(bag: dict, key: str, ok: bool, detail=None) -> None:
    bag["checks"][key] = bool(ok)
    bag["details"][key] = detail
    print(f"[{'PASS' if ok else 'FAIL'}] {key}", flush=True)


async def click_dialog_btn(cdp: AsyncCDP, text: str, exact: bool = False, in_drawer: bool = False) -> bool:
    scope = ".el-drawer" if in_drawer else ".el-dialog"
    cmp_js = f"b.textContent.trim() === {json.dumps(text)}" if exact else f"b.textContent.indexOf({json.dumps(text)}) >= 0"
    return await cdp.click_js(
        f"(function(){{var bs=document.querySelectorAll('button');"
        f"for(var i=0;i<bs.length;i++){{var b=bs[i];if(!b.closest('{scope}'))continue;"
        f"if(b.getBoundingClientRect().width<=0)continue;if({cmp_js})return b;}}return null;}})()"
    )


async def dialog_open(cdp: AsyncCDP, title_part: str) -> bool:
    return bool(await cdp.eval(
        f"(function(){{var ds=document.querySelectorAll('.el-dialog');"
        f"for(var i=0;i<ds.length;i++){{var d=ds[i];if(d.getBoundingClientRect().width>0 && d.innerText.indexOf({json.dumps(title_part)})>=0)return true;}}"
        "return false;})()"
    ))


async def drawer_open(cdp: AsyncCDP) -> bool:
    return bool(await cdp.eval(
        "(function(){var d=document.querySelector('.el-drawer');"
        "return !!(d && d.getBoundingClientRect().width>0 && getComputedStyle(d).display!=='none');})()"
    ))


BATCH_STATE_JS = (
    "(()=>{var dlg=null;var ds=document.querySelectorAll('.el-dialog');"
    "for(var i=0;i<ds.length;i++){if(ds[i].getBoundingClientRect().width>0){dlg=ds[i];break;}}"
    "if(!dlg)return null;"
    "var desc=dlg.querySelector('.el-descriptions__content');"
    "return {visible:true,id:desc?desc.innerText.trim():'',"
    "pages:Array.from(dlg.querySelectorAll('.el-table__body tr')).map(r=>r.innerText.match(/LS-\\d+/g)||[])};})()"
)


async def open_row_note(cdp: AsyncCDP, code: str) -> None:
    ok = await row_button_by_code(cdp, code, "请假条")
    assert ok, f"未找到行按钮 {code} 请假条"


async def wait_drawer_code(cdp: AsyncCDP, code: str, timeout_s: float = 6.0) -> None:
    for _ in range(int(timeout_s * 5)):
        cnt = await cdp.eval(
            f"document.querySelectorAll('.el-drawer [data-segment-code=\"{code}\"]').length"
        )
        if cnt and await drawer_open(cdp):
            return
        await asyncio.sleep(0.2)
    raise RuntimeError(f"抽屉未在限定时间内显示 {code}")


async def scenario_single_out_of_order(bag: dict, cdp: AsyncCDP, base: str) -> None:
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.goto(base + "/#/leave", 2.0)
    held: list[str] = []

    async def intercept(p):
        u = p["url"].split("/api/")[-1]
        if u.endswith("/3/note") and not held:
            held.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept)
    await open_row_note(cdp, "LS-0003")
    assert held, "LS-0003 /note 请求未被扣住"
    await open_row_note(cdp, "LS-0004")
    await wait_drawer_code(cdp, "LS-0004")
    await asyncio.sleep(0.3)
    await cdp.cont(held.pop())
    await asyncio.sleep(0.8)
    title = await cdp.eval("(document.querySelector('.el-drawer__title')||{}).innerText || ''")
    paper_codes = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-drawer [data-segment-code]')).map(e=>e.getAttribute('data-segment-code'))"
    )
    await cdp.clear_fetch_log()
    # 点击确认成功 -> 弹窗确认（真实鼠标）
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.5)
    confirm_dialog_open = await dialog_open(cdp, "确认打印")
    await click_dialog_btn(cdp, "确认", exact=True)
    await asyncio.sleep(1.4)
    flog = await cdp.fetch_log()
    print_posts = [(x.get("url", ""), x.get("status")) for x in flog if x.get("method") == "POST" and x.get("url", "").endswith("/print")]
    _, pr4 = http_api(base, "GET", "/api/leaves/4/prints")
    _, pr3 = http_api(base, "GET", "/api/leaves/3/prints")
    await cdp.shot("r11-07-single-ls0004-after-late-ls0003.png")
    await cdp.disable_fetch()
    check(bag, "r11_07_single_title_and_paper_ls0004",
          title == "请假条 · LS-0004" and paper_codes == ["LS-0004"] and confirm_dialog_open,
          {"title": title, "paper_codes": paper_codes})
    check(bag, "r11_07_single_network_post_to_4_and_db_landed",
          len(print_posts) == 1 and print_posts[0][0].endswith("/api/leaves/4/print") and print_posts[0][1] == 200
          and len(pr4.get("rows", [])) == 1 and len(pr3.get("rows", [])) == 0,
          {"posts": print_posts, "pr4": len(pr4.get("rows", [])), "pr3": len(pr3.get("rows", []))})


async def scenario_stale_submit_dialog_protection(bag: dict, cdp: AsyncCDP, base: str) -> None:
    # 2a：A 确认挂起 -> 关闭 A 弹窗与抽屉 -> 打开 B 预览与确认 -> A 迟到成功响应不得关闭/覆盖 B
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.goto(base + "/#/leave", 1.5)
    await cdp.reload(1.8)
    await open_row_note(cdp, "LS-0003")
    await wait_drawer_code(cdp, "LS-0003")
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.4)
    held: list[str] = []
    used = {"done": False}

    async def intercept(p):
        u = p["url"].split("/api/")[-1]
        if u == "leaves/3/print" and p["method"] == "POST" and not used["done"]:
            used["done"] = True
            held.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept)
    await cdp.clear_fetch_log()
    await click_dialog_btn(cdp, "确认", exact=True)
    for _ in range(20):
        if held:
            break
        await asyncio.sleep(0.1)
    assert held, "A 的 POST /3/print 未被扣住"
    await click_dialog_btn(cdp, "取消", exact=True)  # 关 A 确认弹窗
    await asyncio.sleep(0.4)
    await cdp.click_js("document.querySelector('.el-drawer__close-btn')")
    await asyncio.sleep(0.5)
    await open_row_note(cdp, "LS-0004")
    await wait_drawer_code(cdp, "LS-0004")
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.4)
    b_dialog_before = await dialog_open(cdp, "确认打印")
    await cdp.cont(held.pop())
    await asyncio.sleep(1.2)
    b_dialog_after_a = await dialog_open(cdp, "确认打印")
    drawer_title = await cdp.eval("(document.querySelector('.el-drawer__title')||{}).innerText || ''")
    # 现在在 B 的弹窗点确认，应发给 /4/print
    await click_dialog_btn(cdp, "确认", exact=True)
    await asyncio.sleep(1.3)
    flog = await cdp.fetch_log()
    print_posts = [x["url"] for x in flog if x.get("method") == "POST" and x.get("url", "").endswith("/print")]
    _, pr3 = http_api(base, "GET", "/api/leaves/3/prints")
    _, pr4 = http_api(base, "GET", "/api/leaves/4/prints")
    await cdp.disable_fetch()
    check(bag, "r11_07_late_success_keeps_new_confirm_dialog_and_binds_b",
          b_dialog_before and b_dialog_after_a and drawer_title == "请假条 · LS-0004"
          and len(print_posts) == 2 and print_posts[0].endswith("/leaves/3/print")
          and print_posts[1].endswith("/api/leaves/4/print")
          and len(pr3.get("rows", [])) == 1 and len(pr4.get("rows", [])) == 1,
          {"b_before": b_dialog_before, "b_after_a": b_dialog_after_a, "title": drawer_title,
           "posts_after_clear": print_posts, "pr3": len(pr3.get("rows", [])), "pr4": len(pr4.get("rows", []))})

    # 2b：A 确认挂起 -> 切到 B -> 对 A 模拟网络失败迟到 -> B 弹窗不关闭、无旧错误提示，取消可正常关闭 B
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.reload(1.8)
    await open_row_note(cdp, "LS-0003")
    await wait_drawer_code(cdp, "LS-0003")
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.4)
    held2: list[str] = []
    used2 = {"done": False}

    async def intercept2(p):
        u = p["url"].split("/api/")[-1]
        if u == "leaves/3/print" and p["method"] == "POST" and not used2["done"]:
            used2["done"] = True
            held2.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept2)
    await click_dialog_btn(cdp, "确认", exact=True)
    for _ in range(20):
        if held2:
            break
        await asyncio.sleep(0.1)
    assert held2, "2b 的 POST /3/print 未被扣住"
    await click_dialog_btn(cdp, "取消", exact=True)
    await asyncio.sleep(0.3)
    await cdp.click_js("document.querySelector('.el-drawer__close-btn')")
    await asyncio.sleep(0.4)
    await open_row_note(cdp, "LS-0004")
    await wait_drawer_code(cdp, "LS-0004")
    await cdp.click_btn("确认打印成功")
    await asyncio.sleep(0.4)
    await cdp.fail(held2.pop())
    await asyncio.sleep(1.0)
    b_still_open = await dialog_open(cdp, "确认打印")
    err_toasts = await cdp.eval("Array.from(document.querySelectorAll('.el-message--error')).filter(e=>e.getBoundingClientRect().width>0).length")
    await click_dialog_btn(cdp, "取消", exact=True)
    await asyncio.sleep(0.5)
    b_closed_by_cancel = not (await dialog_open(cdp, "确认打印"))
    _, pr3b = http_api(base, "GET", "/api/leaves/3/prints")
    _, pr4b = http_api(base, "GET", "/api/leaves/4/prints")
    await cdp.disable_fetch()
    check(bag, "r11_07_late_failure_keeps_new_dialog_no_error_and_cancel_works",
          b_still_open and err_toasts == 0 and b_closed_by_cancel
          and len(pr3b.get("rows", [])) == 0 and len(pr4b.get("rows", [])) == 0,
          {"b_still_open": b_still_open, "err_toasts": err_toasts, "b_closed_by_cancel": b_closed_by_cancel})

    # 2c：打印预览重取纸面挂起时关闭抽屉 -> 迟到响应不得重开抽屉或写入新纸面
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.reload(1.8)
    await open_row_note(cdp, "LS-0004")
    await wait_drawer_code(cdp, "LS-0004")
    held3: list[str] = []
    used3 = {"done": False}

    async def intercept3(p):
        u = p["url"].split("/api/")[-1]
        if u == "leaves/4/note" and not used3["done"]:
            used3["done"] = True
            held3.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept3)
    await cdp.click_btn("打印预览（浏览器打印/另存 PDF）")
    for _ in range(20):
        if held3:
            break
        await asyncio.sleep(0.1)
    assert held3, "2c 的 GET /4/note 重取未被扣住"
    await cdp.click_js("document.querySelector('.el-drawer__close-btn')")
    await asyncio.sleep(0.5)
    await cdp.cont(held3.pop())
    await asyncio.sleep(1.0)
    still_closed = not (await drawer_open(cdp))
    await cdp.disable_fetch()
    check(bag, "r11_07_closed_drawer_not_reopened_by_late_reload", still_closed, {"drawer_open": not still_closed})


async def scenario_batch_late_and_close(bag: dict, cdp: AsyncCDP, base: str) -> None:
    # 3a：Codex 批次 A 第1页确认迟到不污染批次 B 页清单
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.goto(base + "/#/leave", 1.5)
    await cdp.reload(1.8)
    held: list[str] = []
    used = {"done": False}

    async def intercept(p):
        u = p["url"].split("/api/")[-1]
        if "/confirm" in u and p["method"] == "POST" and not used["done"]:
            used["done"] = True
            held.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept)
    await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.2)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(0.8)
    state_a = await cdp.eval(BATCH_STATE_JS)
    assert await select_radios_and_confirm(cdp, "成功", None)
    for _ in range(20):
        if held:
            break
        await asyncio.sleep(0.1)
    assert held, "A 确认请求未扣住"
    await cdp.click_btn("返回队列")
    await asyncio.sleep(0.5)
    if await cdp.eval("document.querySelectorAll('.el-dialog .el-table__body input:checked').length===0"):
        await cdp.click_js("document.querySelector('.el-dialog .el-table__header .el-checkbox')")
        await asyncio.sleep(0.2)
    await cdp.click_js("document.querySelector('.el-dialog .el-table__body tr .el-checkbox')")
    await asyncio.sleep(0.2)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(0.9)
    state_b = await cdp.eval(BATCH_STATE_JS)
    await cdp.cont(held.pop())
    await asyncio.sleep(1.0)
    state_b_after = await cdp.eval(BATCH_STATE_JS)
    await cdp.disable_fetch()
    check(bag, "r11_07_batch_b_pages_not_overwritten_by_a",
          state_b is not None and state_b_after is not None
          and state_b_after["id"] == state_b["id"] and state_b_after["pages"] == state_b["pages"],
          {"a": state_a, "b": state_b, "after_a": state_b_after})

    # 3b：只有 1 页的批次 A 确认返回 done 迟到 -> 不得关闭已建立的批次 B 弹窗
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.reload(1.8)
    # 只勾选第一张假条：先开队列默认全选，取消其余四张
    await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.2)
    await cdp.eval(
        "(function(){var cbs=document.querySelectorAll('.el-dialog .el-table__body input[type=checkbox]');"
        "for(var i=1;i<cbs.length;i++){if(cbs[i].checked)cbs[i].click();}})()"
    )
    await asyncio.sleep(0.3)
    held_b: list[str] = []
    used_b = {"done": False}

    async def intercept_b(p):
        u = p["url"].split("/api/")[-1]
        if "/confirm" in u and p["method"] == "POST" and not used_b["done"]:
            used_b["done"] = True
            held_b.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept_b)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(0.8)
    a1 = await cdp.eval(BATCH_STATE_JS)
    assert await select_radios_and_confirm(cdp, "成功", None)
    for _ in range(20):
        if held_b:
            break
        await asyncio.sleep(0.1)
    assert held_b, "单页批次 A 确认未扣住"
    await cdp.click_btn("返回队列")
    await asyncio.sleep(0.5)
    # 在队列弹窗重新勾两张建立 B（点表头全选即可，B 页数多少均可，关键是 B 正在展示）
    await cdp.click_js("document.querySelector('.el-dialog .el-table__header .el-checkbox')")
    await asyncio.sleep(0.3)
    await cdp.click_btn("建立打印批次")
    await asyncio.sleep(0.9)
    b1 = await cdp.eval(BATCH_STATE_JS)
    await cdp.cont(held_b.pop())
    await asyncio.sleep(1.0)
    b2 = await cdp.eval(BATCH_STATE_JS)
    a_info = http_api(base, "GET", f"/api/leaves?month=2026-09")[1]
    await cdp.disable_fetch()
    check(bag, "r11_07_batch_a_done_late_does_not_close_b_dialog",
          a1 is not None and b1 is not None and b2 is not None and b1["id"] == b2["id"]
          and b1["pages"] == b2["pages"] and b2.get("visible"),
          {"a1": a1, "b1": b1, "b2": b2, "queue": len(a_info.get("rows", []))})

    # 3c：建批请求挂起时取消关闭 -> 迟到建批响应不得把批次页撑开
    await cdp.click_btn("返回队列")
    await asyncio.sleep(0.3)
    await cdp.click_btn("取消（不记打印）")
    await asyncio.sleep(0.5)
    await cdp.click_btn("批量打印待打假条")
    await asyncio.sleep(1.0)
    held_c: list[str] = []
    used_c = {"done": False}

    async def intercept_c(p):
        u = p["url"].split("/api/")[-1]
        if u == "leaves/print-batch" and p["method"] == "POST" and not used_c["done"]:
            used_c["done"] = True
            held_c.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept_c)
    await cdp.click_btn("建立打印批次")
    for _ in range(20):
        if held_c:
            break
        await asyncio.sleep(0.1)
    assert held_c, "建批请求未扣住"
    await click_dialog_btn(cdp, "取消（不记打印）")
    await asyncio.sleep(0.5)
    await cdp.cont(held_c.pop())
    await asyncio.sleep(1.0)
    batch_dlg_closed = not (await dialog_open(cdp, "批量打印"))
    await cdp.disable_fetch()
    check(bag, "r11_07_create_batch_late_after_close_keeps_dialog_closed", batch_dlg_closed)


async def scenario_sickness_and_settings(bag: dict, cdp: AsyncCDP, base: str) -> None:
    # 4a：R11-09 前端已更正行按钮禁用且无法提交电访、正常历史可查；非更正行正常电访仍可用
    http_api(base, "POST", "/api/demo/reset", {})
    http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
    _, sick0 = http_api(base, "GET", "/api/sickness?month=2026-09")
    k03_fu = next(x for x in sick0["rows"] if x["child_code"] == "K03" and x["date"] == "2026-09-25")
    r_pre = http_api(base, "POST", f"/api/sickness/{k03_fu['id']}/contact", {
        "outcome": "connected", "teacher": "林老师", "parent_name": "丙丙家长",
        "condition": "BEFORE_OK正常反馈", "submission_id": "r11-browser-before",
    })
    assert r_pre[0] == 200
    http_api(base, "POST", "/api/leaves/5/correct", {"action": "change_type", "leave_type": "personal", "reason": "更正测试"})

    await cdp.goto(base + "/#/sickness", 2.5)
    if not await cdp.eval("document.querySelectorAll('.el-table__body tr').length"):
        await cdp.reload(2.5)
    disabled_info = await cdp.eval(
        "(function(){var rs=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rs.length;i++){if(rs[i].innerText.indexOf('已更正')>=0){"
        "var bs=rs[i].querySelectorAll('button');return {disabled:bs[0].disabled,text:bs[0].textContent.trim()};}}"
        "return null;})()"
    )
    await cdp.clear_fetch_log()
    # 对禁用按钮坐标真实点击 + JS click，不产生弹窗与 POST
    await cdp.click_js(
        "(function(){var rs=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rs.length;i++){if(rs[i].innerText.indexOf('已更正')>=0)return rs[i].querySelectorAll('button')[0];}"
        "return null;})()"
    )
    await cdp.eval(
        "(function(){var rs=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rs.length;i++){if(rs[i].innerText.indexOf('已更正')>=0){rs[i].querySelectorAll('button')[0].click();return;}}})()"
    )
    await asyncio.sleep(0.6)
    flog = await cdp.fetch_log()
    contact_posts = [x for x in flog if x.get("method") == "POST" and "/contact" in x.get("url", "")]
    contact_dlg = await dialog_open(cdp, "登记家长联系")
    # 历史按钮仍可点击打开历史弹窗
    await cdp.click_js(
        "(function(){var rs=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rs.length;i++){if(rs[i].innerText.indexOf('已更正')>=0){var bs=rs[i].querySelectorAll('button');"
        "for(var j=0;j<bs.length;j++){if(bs[j].textContent.indexOf('联系记录')>=0)return bs[j];}}}return null;})()"
    )
    await asyncio.sleep(1.0)
    hist_dlg_text = await cdp.eval(
        "(function(){var ds=document.querySelectorAll('.el-dialog');for(var i=0;i<ds.length;i++){"
        "if(ds[i].getBoundingClientRect().width>0 && ds[i].innerText.indexOf('联系记录')>=0)return ds[i].innerText;}return '';})()"
    )
    # 用 before-close 头部 X 关闭历史弹窗
    await cdp.click_js(
        "(function(){var ds=document.querySelectorAll('.el-dialog');for(var i=0;i<ds.length;i++){"
        "if(ds[i].getBoundingClientRect().width>0){return ds[i].querySelector('.el-dialog__headerbtn');}}return null;})()"
    )
    await asyncio.sleep(0.5)
    check(bag, "r11_09_frontend_corrected_contact_disabled_and_history_viewable",
          disabled_info is not None and disabled_info["disabled"] is True and not contact_posts
          and not contact_dlg and "BEFORE_OK正常反馈" in hist_dlg_text,
          {"disabled_info": disabled_info, "contact_posts": len(contact_posts), "hist_has_ok": "BEFORE_OK正常反馈" in hist_dlg_text})

    # 4b：日期切换（非清空）也使在途 /contacts 失效，旧响应不重开
    await cdp.goto(base + "/#/sickness", 1.5)
    held: list[str] = []
    used = {"done": False}

    async def intercept_h(p):
        u = p["url"].split("/api/")[-1]
        if u.endswith("/contacts") and not used["done"]:
            used["done"] = True
            held.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept_h)
    await cdp.click_btn("联系记录")
    for _ in range(20):
        if held:
            break
        await asyncio.sleep(0.1)
    assert held, "联系记录 /contacts 未扣住"
    # 点击日期区间清空图标触发 @change=load 路径（同时覆盖区间变化与清空两条 load 分支）
    await cdp.eval("document.querySelector('.el-date-editor .el-range__close-icon').click()")
    await asyncio.sleep(0.5)
    await cdp.cont(held.pop())
    await asyncio.sleep(0.8)
    modal_after_switch = await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog__title')).filter(x=>x.getBoundingClientRect().width>0).map(x=>x.innerText)"
    )
    dates_after = await cdp.eval("Array.from(document.querySelectorAll('.el-range-input')).map(x=>x.value)")
    await cdp.disable_fetch()
    check(bag, "r11_09_clear_range_invalidates_pending_contact_history",
          "联系记录（保留全部经过）" not in modal_after_switch and dates_after == ["", ""],
          {"visible_modals": modal_after_switch, "dates": dates_after})

    # 4c：R11-05 设置页保存中真实防连点（PUT 挂起期间第二次真实点击 + JS click 均不产生新 PUT）
    http_api(base, "POST", "/api/demo/reset", {})
    await cdp.goto(base + "/#/settings", 2.5)
    for _ in range(30):
        ready = await cdp.eval(
            "(function(){var bs=Array.from(document.querySelectorAll('button'));"
            "var b=bs.find(x=>x.textContent.indexOf('保存配置')>=0);return !!(b && !b.disabled);})()"
        )
        if ready:
            break
        await asyncio.sleep(0.2)
    # 伙食单价 10 -> 11 元
    set_ok = await cdp.eval(
        "(function(){var items=document.querySelectorAll('.el-form-item');"
        "for(var i=0;i<items.length;i++){if(items[i].innerText.indexOf('伙食费日单价')>=0){"
        "var inp=items[i].querySelector('input');var s=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
        "s.call(inp,'11');inp.dispatchEvent(new Event('input',{bubbles:true}));inp.dispatchEvent(new Event('change',{bubbles:true}));inp.blur();return true;}}"
        "return false;})()"
    )
    await asyncio.sleep(0.5)
    held_cfg: list[str] = []
    cfg_guard = {"armed": True}

    async def intercept_cfg(p):
        if p["method"] == "PUT" and "month-config" in p["url"] and cfg_guard["armed"]:
            held_cfg.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/*", intercept_cfg)
    await cdp.clear_fetch_log()
    await cdp.click_btn("保存配置")
    for _ in range(20):
        if held_cfg:
            break
        await asyncio.sleep(0.1)
    # 再真实点击按钮区域并执行 JS click 尝试连点
    rect = await cdp.eval(
        "(function(){var bs=Array.from(document.querySelectorAll('button'));"
        "var b=bs.find(x=>x.textContent.indexOf('保存配置')>=0);if(!b)return null;"
        "var r=b.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()"
    )
    if rect:
        await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": rect["x"], "y": rect["y"], "button": "left", "clickCount": 1})
        await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": rect["x"], "y": rect["y"], "button": "left", "clickCount": 1})
    await cdp.eval("(function(){var bs=Array.from(document.querySelectorAll('button'));var b=bs.find(x=>x.textContent.indexOf('保存配置')>=0);if(b)b.click();return true;})()")
    await asyncio.sleep(0.6)
    held_count_during = len(held_cfg)
    cfg_guard["armed"] = False
    for rid in held_cfg:
        await cdp.cont(rid)
    held_cfg.clear()
    await asyncio.sleep(2.0)
    flog = await cdp.fetch_log()
    put_count = len([x for x in flog if x.get("method") == "PUT" and "month-config" in x.get("url", "")])
    _, rf = http_api(base, "GET", "/api/refunds?month=2026-09")
    meal_adjs = [a for a in rf["adjustments"] if a["category"] == "meal"]
    await cdp.shot("r11-05-settings-save-single-put.png")
    await cdp.disable_fetch()
    check(bag, "r11_05_settings_double_click_only_one_put_and_two_meal_diffs",
          set_ok and held_count_during == 1 and put_count == 1 and len(meal_adjs) == 2
          and sum(a["diff_cents"] for a in meal_adjs) == 1600,
          {"set_ok": set_ok, "held_during": held_count_during, "put_count": put_count,
           "meal_adjs": [(a["child_code"], a["before_cents"], a["after_cents"]) for a in meal_adjs]})


async def scenario_legacy_zero_paper(bag: dict, cdp: AsyncCDP, base: str, db_path: Path) -> None:
    http_api(base, "POST", "/api/demo/reset", {})
    with sqlite3.connect(str(db_path), timeout=10) as conn:
        kids = dict(conn.execute("SELECT code, id FROM children").fetchall())
        for code in ("K03", "K04"):
            cid = kids[code]
            conn.execute("DELETE FROM afterschool_assessments WHERE child_id=? AND month='2026-11'", (cid,))
            conn.execute(
                "INSERT INTO afterschool_assessments (child_id, month, count, zero_confirmed, assessed_at, assessed_by, note) "
                "VALUES (?, '2026-11', 0, 0, '2026-11-20 10:00:00', '林老师', '旧版未确认零次')", (cid,)
            )
            conn.execute("UPDATE children SET refund_account_verified='verified' WHERE id=?", (cid,))
        conn.commit()

    await cdp.goto(base + "/#/refund", 2.0)
    ok_sel = await cdp.select_dropdown_option("2026-11", 0)
    await asyncio.sleep(1.0)
    # 切到晚托退费（09）页签（Element Plus 页签为 div.el-tabs__item，真实鼠标坐标点击）
    await cdp.click_js(
        "Array.from(document.querySelectorAll('.el-tabs__item')).find(x=>x.textContent.indexOf('晚托退费')>=0) || null"
    )
    await asyncio.sleep(0.8)
    refund_text = await cdp.eval("document.body.innerText")
    await cdp.shot("r11-03-refund-page-unconfirmed-zero.png")

    await cdp.goto(base + "/#/print/04?month=2026-11", 3.0)
    p04_text = await cdp.eval("(document.querySelector('#yjm-print-layer')||document.body).innerText")
    await cdp.goto(base + "/#/print/09?month=2026-11", 3.0)
    dom09 = await cdp.eval("Array.from(document.querySelectorAll('#yjm-print-layer .table-print-page')).map(p=>p.innerText)")
    await cdp.send("Emulation.setEmulatedMedia", {"media": "print"})
    await asyncio.sleep(0.3)
    shot = await cdp.shot("r11-03-09-print-page-pending.png")
    await cdp.send("Emulation.setEmulatedMedia", {"media": ""})
    pdf_path = await cdp.pdf("r11-09-legacy-unconfirmed-zero-pending.pdf")
    pdf_pages = extract_pages(str(pdf_path))
    pdf_text_all = "\n".join(pdf_pages)
    check(bag, "r11_03_browser_refund_04_09_paper_and_pdf_consistent",
          ok_sel and "已缴费未核定" in refund_text and "已核定 0 次" not in refund_text
          and "已缴费未核定" in p04_text and "已核定 0 次" not in p04_text
          and len(dom09) >= 1 and any("已缴费未核定" in p for p in dom09)
          and all("已核定 0 次" not in p for p in dom09)
          and "已缴费未核定" in pdf_text_all and "已核定 0 次" not in pdf_text_all,
          {"refund_has_unassessed": "已缴费未核定" in refund_text,
           "p04_has_unassessed": "已缴费未核定" in p04_text,
           "dom09_pages": len(dom09), "pdf_pages": len(pdf_pages),
           "pdf_has_unassessed": "已缴费未核定" in pdf_text_all,
           "pdf_has_old_label": "已核定 0 次" in pdf_text_all,
           "screenshot": Path(shot).name, "pdf": pdf_path.name})


async def main_async() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="yjm-r11-browser-"))
    db_path = tmp / "main.db"
    vis_dir = tmp / "visitors"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    proc = start_uvicorn(port, db_path, False, vis_dir)
    cdp = None
    out: dict = {"base": base, "scenarios": {}}
    try:
        cdp = await AsyncCDP.launch(
            free_port(), tmp / "profile",
            extra_flags=["--no-proxy-server", "--host-resolver-rules=MAP ai.yungu.org 127.0.0.1"],
        )
        scenarios = [
            ("single_out_of_order", lambda b: scenario_single_out_of_order(b, cdp, base)),
            ("stale_submit_dialog_protection", lambda b: scenario_stale_submit_dialog_protection(b, cdp, base)),
            ("batch_late_and_close", lambda b: scenario_batch_late_and_close(b, cdp, base)),
            ("sickness_and_settings", lambda b: scenario_sickness_and_settings(b, cdp, base)),
            ("legacy_zero_paper", lambda b: scenario_legacy_zero_paper(b, cdp, base, db_path)),
        ]
        for name, fn in scenarios:
            bag = results_bag()
            try:
                await fn(bag)
            except Exception as exc:  # 单场景异常不阻断后续场景，完整记录未验/失败项
                bag["exception"] = f"{type(exc).__name__}: {exc}"
            bag["all_ok"] = all(bag["checks"].values()) and len(bag["checks"]) > 0 and "exception" not in bag
            out["scenarios"][name] = bag
            await cdp.disable_fetch()
            http_api(base, "POST", "/api/demo/reset", {})
    finally:
        if cdp is not None:
            await cdp.close()
        stop_proc(proc)

    out["all_ok"] = bool(out["scenarios"]) and all(s["all_ok"] for s in out["scenarios"].values())
    (EV / "round11-browser-checks.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("R11_BROWSER_ALL_OK", out["all_ok"], flush=True)
    return 0 if out["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
