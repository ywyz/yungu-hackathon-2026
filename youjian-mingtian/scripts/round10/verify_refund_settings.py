# -*- coding: utf-8 -*-
"""R10-01 退费切月/核定与 R10-04/R10-13 班级设置浏览器实测（可控 CDP Fetch 时序 + 真实点击）。

运行前：已启动单人模式隔离服务（默认 127.0.0.1:8341，可用环境变量 R10_BASE / R10_DB 覆盖）。
外部统计请求已被 Network.setBlockedURLs 拦截。PDF/实体打印不涉及。
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import AsyncCDP, EV, TMP_ROOT, http_api

BASE = os.environ.get("R10_BASE", "http://127.0.0.1:8341")
DB_PATH = Path(os.environ.get("R10_DB", str(TMP_ROOT / "single" / "main.db")))


def q_month(url: str) -> str:
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return (qs.get("month") or [""])[0]


async def ding_row(cdp: AsyncCDP) -> dict:
    return await cdp.eval(r"""
(function(){
  var panes = document.querySelectorAll('.el-tab-pane');
  for (var p=0;p<panes.length;p++) {
    if (getComputedStyle(panes[p]).display === 'none') continue;
    var rows = panes[p].querySelectorAll('.el-table__body tr');
    for (var i=0;i<rows.length;i++) {
      var t = rows[i].innerText || '';
      if (t.indexOf('K04') >= 0) {
        return {text: t, cells: Array.from(rows[i].querySelectorAll('td')).map(x=>x.innerText.trim()),
                has14: t.indexOf('14')>=0, has7368: t.indexOf('73.68')>=0,
                hasPending: t.indexOf('未核')>=0};
      }
    }
  }
  return null;
})()
""")


async def shown_month(cdp: AsyncCDP) -> str:
    return await cdp.eval(
        "(function(){var w=document.querySelector('.el-select__wrapper')||document.querySelector('.el-select');"
        "if(!w)return '';var p=w.querySelector('.el-select__placeholder');"
        "return p?(p.textContent||'').trim():'';})()")


async def select_month_js(cdp: AsyncCDP, m: str):
    """通过真实组件下拉 DOM click 触发切月（用于弹窗打开等遮罩下场景）。"""
    opened = await cdp.eval(
        "(function(){var s=document.querySelector('.el-select__wrapper')||document.querySelector('.el-select');"
        "if(s){s.click();return true;}return false;})()")
    await asyncio.sleep(0.35)
    ok = await cdp.eval(
        f"(function(){{var its=document.querySelectorAll('.el-select-dropdown__item');"
        f"for(var i=0;i<its.length;i++){{if(its[i].textContent.trim()==={json.dumps(m)}){{its[i].click();return true;}}}}"
        "return false;})()")
    assert ok and opened, f"切月失败 {m}"
    await asyncio.sleep(0.25)


def db_afterschool(month: str) -> dict:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT child_id, count, zero_confirmed FROM afterschool_assessments WHERE month=? ORDER BY child_id",
        (month,)).fetchall()
    adj = [(c, b, a, a - b, cat) for c, b, a, cat in con.execute(
        "SELECT child_id, before_cents, after_cents, category FROM refund_adjustments WHERE month=? ORDER BY id",
        (month,)).fetchall()]
    con.close()
    return {"assessments": rows, "adjustments": adj}


async def assess_k04_save(cdp: AsyncCDP) -> bool:
    ok = await cdp.eval(r"""
(function(){
  var rows=document.querySelectorAll('.el-table__body tr');
  for(var i=0;i<rows.length;i++){
    if((rows[i].innerText||'').indexOf('K04')>=0){
      var bs=rows[i].querySelectorAll('button');
      for(var j=0;j<bs.length;j++){
        if(!bs[j].disabled && bs[j].textContent.indexOf('核定')>=0){
          var r=bs[j].getBoundingClientRect(); return {found:true, x:r.left+r.width/2, y:r.top+r.height/2};
        }
      }
    }
  }
  return {found:false};
})()
""")
    if not ok or not ok.get("found"):
        return False
    await cdp.click_rect(ok)
    for _ in range(20):
        if await cdp.eval("document.querySelectorAll('.el-dialog .el-input-number input').length"):
            break
        await asyncio.sleep(0.2)
    return await cdp.click_btn("保存核定")


async def refund_tests(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    cdp.page_url = BASE
    await cdp.goto(f"{BASE}/#/refund?tab=afterschool", 2.5)

    # ── 场景 1：9 → 11（挂起）→ 9，11 最后返回；真实点击核定并保存 ──
    held_11: list[str] = []
    hold_11_flag = {"on": False}

    async def on_refund(p):
        m = q_month(p["url"])
        if hold_11_flag["on"] and m == "2026-11":
            held_11.append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/refunds*", on_refund)
    await cdp.clear_fetch_log()
    hold_11_flag["on"] = True
    out["s1_to_11_selected"] = await cdp.select_dropdown_option("2026-11", 0)
    for _ in range(20):
        if held_11:
            break
        await asyncio.sleep(0.1)
    out["s1_11_held"] = len(held_11) == 1
    # 11 请求未返回期间页面不得保留可操作的旧月份数据
    out["s1_while_loading_rows"] = await cdp.eval("document.querySelectorAll('.el-table__body tr').length")
    out["s1_to_9_selected"] = await cdp.select_dropdown_option("2026-09", 0)
    await asyncio.sleep(1.8)
    if held_11:
        await cdp.cont(held_11.pop())  # 故意让 11 最后返回
    await asyncio.sleep(1.2)
    out["s1_month_after_late11"] = await shown_month(cdp)
    out["s1_ding_after_late11"] = await ding_row(cdp)
    out["s1_workdays_label_19"] = "19" in str(await cdp.eval("document.body.innerText"))
    await cdp.shot("r10-01-after-late-nov-on-september.png")
    await cdp.clear_fetch_log()
    saved = await assess_k04_save(cdp)
    await asyncio.sleep(2.0)
    logs = await cdp.fetch_log()
    assess_posts = [x for x in logs if "/api/afterschool/assess" in x["url"] and x["method"] == "POST"]
    bodies = [json.loads(x["body"]) for x in assess_posts]
    out["s1_assess_save_clicked"] = saved
    out["s1_assess_request_bodies"] = bodies
    out["s1_assess_statuses"] = [x.get("status") for x in assess_posts]
    out["s1_ding_after_save"] = await ding_row(cdp)
    _, r9 = http_api(BASE, "GET", "/api/refunds?month=2026-09")
    _, r11 = http_api(BASE, "GET", "/api/refunds?month=2026-11")
    d9 = next(r for r in r9["afterschool"]["rows"] if r["child_code"] == "K04")
    d11 = next(r for r in r11["afterschool"]["rows"] if r["child_code"] == "K04")
    out["s1_api_sep_k04"] = {"count": d9["count"], "amount": d9["amount_cents"], "status": d9["status"]}
    out["s1_api_nov_k04"] = {"count": d11["count"], "amount": d11["amount_cents"], "status": d11["status"]}
    out["s1_db_sep_nov"] = {"sep": db_afterschool("2026-09"), "nov": db_afterschool("2026-11")}
    await cdp.disable_fetch()

    # ── 场景 2：9→10→11 多次乱序返回（10 最后返回） ──
    held: dict[str, list[str]] = {"2026-10": [], "2026-11": []}
    hold_set = {"on": True}

    async def on_multi(p):
        m = q_month(p["url"])
        if hold_set["on"] and m in held:
            held[m].append(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/refunds*", on_multi)
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-11", 0)
    await asyncio.sleep(0.5)
    # 先放行 11，再放行迟到的 10
    for rid in held["2026-11"]:
        await cdp.cont(rid)
    await asyncio.sleep(1.5)
    for rid in held["2026-10"]:
        await cdp.cont(rid)
    await asyncio.sleep(1.0)
    hold_set["on"] = False
    out["s2_final_month"] = await shown_month(cdp)
    out["s2_held_counts"] = {k: len(v) for k, v in held.items()}
    await cdp.disable_fetch()

    # ── 场景 3：首次 9 月请求晚于第二次 9 月请求返回（旧响应内容篡改校验被丢弃） ──
    first_9: list[str] = []
    seen_9 = {"n": 0}

    async def on_two_sep(p):
        if q_month(p["url"]) == "2026-09":
            seen_9["n"] += 1
            if seen_9["n"] == 1:
                first_9.append(p["request_id"])
                return True
        return False

    await cdp.enable_api_intercept("*api/refunds*", on_two_sep)
    await cdp.select_dropdown_option("2026-10", 0)   # 当前 11 -> 10
    await asyncio.sleep(1.0)
    await cdp.select_dropdown_option("2026-09", 0)   # 第一次 9（被扣住）
    for _ in range(20):
        if first_9:
            break
        await asyncio.sleep(0.1)
    await cdp.select_dropdown_option("2026-10", 0)   # 回 10
    await asyncio.sleep(1.0)
    await cdp.select_dropdown_option("2026-09", 0)   # 第二次 9（正常先返回）
    await asyncio.sleep(1.8)
    _, real_sep = http_api(BASE, "GET", "/api/refunds?month=2026-09")
    import copy
    fake_sep = copy.deepcopy(real_sep)
    for row in fake_sep["afterschool"]["rows"]:
        if row["child_code"] == "K04":
            row["count"] = 3
            row["amount_cents"] = 1579
            row["status"] = "assessed"
    fake_sep["config"]["workdays"] = 9
    for rid in first_9:
        await cdp.fulfill(rid, fake_sep)
    await asyncio.sleep(1.0)
    out["s3_two_sep_requests"] = seen_9["n"]
    out["s3_ding_after_first_sep_late"] = await ding_row(cdp)
    out["s3_ding_kept_14_not_3"] = bool(out["s3_ding_after_first_sep_late"]
                                       and out["s3_ding_after_first_sep_late"]["has14"]
                                       and not out["s3_ding_after_first_sep_late"]["hasPending"])
    await cdp.disable_fetch()

    # ── 场景 4：核定弹窗打开后切月 -> 弹窗作废，旧隐藏保存按钮再点击也不发请求 ──
    await cdp.select_dropdown_option("2026-09", 0)
    await asyncio.sleep(1.5)
    assert await assess_k04_save_open_only(cdp)
    await cdp.eval("window.__oldSave = Array.from(document.querySelectorAll('.el-dialog button')).find(b=>b.textContent.indexOf('保存核定')>=0)")
    await select_month_js(cdp, "2026-11")
    await asyncio.sleep(0.8)
    await cdp.clear_fetch_log()
    await cdp.eval("if(window.__oldSave) window.__oldSave.click();")
    await asyncio.sleep(0.8)
    logs4 = await cdp.fetch_log()
    out["s4_dialog_closed_after_month_change"] = not await cdp.eval(
        "Array.from(document.querySelectorAll('.el-dialog')).some(d=>d.offsetParent!==null && d.textContent.indexOf('晚托请假次数核定')>=0)")
    out["s4_old_save_after_month_change_posts"] = [
        x for x in logs4 if "/api/afterschool/assess" in x["url"]]

    # ── 场景 5：加载失败后恢复正常查询 ──
    fail_once = {"on": True}

    async def on_fail(p):
        if fail_once["on"] and q_month(p["url"]) == "2026-11":
            fail_once["on"] = False
            await cdp.fail(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/refunds*", on_fail)
    await cdp.select_dropdown_option("2026-09", 0)
    await asyncio.sleep(1.0)
    await select_month_js(cdp, "2026-11")  # 触发 11 月请求失败
    await asyncio.sleep(1.5)
    body_fail = await cdp.eval("document.body.innerText")
    out["s5_load_failure_shown"] = "退费数据加载失败" in body_fail
    out["s5_rows_on_failure"] = await cdp.eval("document.querySelectorAll('.el-table__body tr').length")
    await cdp.disable_fetch()
    await cdp.select_dropdown_option("2026-09", 0)
    await asyncio.sleep(1.8)
    out["s5_recovered_ding"] = await ding_row(cdp)
    out["s5_recovered_ok"] = bool(out["s5_recovered_ding"] and out["s5_recovered_ding"]["has7368"])
    return out


async def assess_k04_save_open_only(cdp: AsyncCDP) -> bool:
    rect = await cdp.eval(r"""
(function(){
  var rows=document.querySelectorAll('.el-table__body tr');
  for(var i=0;i<rows.length;i++){
    if((rows[i].innerText||'').indexOf('K04')>=0){
      var bs=rows[i].querySelectorAll('button');
      for(var j=0;j<bs.length;j++){ if(!bs[j].disabled && bs[j].textContent.indexOf('核定')>=0) return bs[j]; }
    }
  }
  return null;
})()
""") and True
    # click_js 直接定位按钮
    return await cdp.click_js(
        "(function(){var rows=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rows.length;i++){if((rows[i].innerText||'').indexOf('K04')>=0){"
        "var bs=rows[i].querySelectorAll('button');for(var j=0;j<bs.length;j++){if(!bs[j].disabled&&bs[j].textContent.indexOf('核定')>=0)return bs[j];}}}return null;})()"
    ) and await wait_dialog(cdp)


async def wait_dialog(cdp: AsyncCDP) -> bool:
    for _ in range(20):
        if await cdp.eval("Array.from(document.querySelectorAll('.el-dialog')).some(d=>d.offsetParent!==null)"):
            return True
        await asyncio.sleep(0.2)
    return False


async def save_btn_disabled(cdp: AsyncCDP) -> bool:
    return bool(await cdp.eval(
        "(function(){var b=Array.from(document.querySelectorAll('button')).find(b=>b.textContent.indexOf('保存配置')>=0);return b?b.disabled:true;})()"))


async def settings_tests(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    await cdp.goto(f"{BASE}/#/settings", 2.5)

    held_first9: list[str] = []
    phase = {"mode": "idle", "seen9": 0}
    real_cfg_sep, _ = None, None
    _, real_cfg_sep = http_api(BASE, "GET", "/api/settings/month-config?month=2026-09")

    async def on_cfg(p):
        m = q_month(p["url"])
        if phase["mode"] in ("same_late_ok", "same_late_fail") and m == "2026-09":
            phase["seen9"] += 1
            if phase["seen9"] == 1:
                held_first9.append(p["request_id"])
                return True
            if phase["seen9"] == 2 and phase["mode"] == "same_late_ok":
                import copy
                cfg2 = copy.deepcopy(real_cfg_sep)
                cfg2["meal_rate_cents"] = 1100  # 第二次 9 月返回 11 元
                await cdp.fulfill(p["request_id"], cfg2)
                return True
        return False

    async def meal_input_value() -> str | None:
        return await cdp.eval(
            "(function(){var panels=document.querySelectorAll('.panel');var p=panels[1];if(!p)return null;"
            "var i=p.querySelector('.el-input-number input');return i?i.value:null;})()")

    # 1) 同月旧成功迟到
    phase.update(mode="same_late_ok", seen9=0)
    await cdp.enable_api_intercept("*api/settings/month-config*", on_cfg)
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-09", 0)  # first 9 held
    for _ in range(30):
        if held_first9:
            break
        await asyncio.sleep(0.1)
    await cdp.select_dropdown_option("2026-10", 0)  # switch 10
    await cdp.select_dropdown_option("2026-09", 0)  # second 9 -> fulfill 1100
    for _ in range(30):
        if await meal_input_value() == "11.00":
            break
        await asyncio.sleep(0.2)
    out["u1_second_sep_fee"] = await meal_input_value()
    out["u1_can_save_after_second"] = not await save_btn_disabled(cdp)
    import copy
    late_old = copy.deepcopy(real_cfg_sep)
    late_old["meal_rate_cents"] = 1000
    for rid in held_first9:
        await cdp.fulfill(rid, late_old)
    await asyncio.sleep(0.8)
    out["u1_after_late_first_fee"] = await meal_input_value()

    # 2) 同月旧失败迟到不得覆盖新成功
    phase.update(mode="same_late_fail", seen9=0)
    held_first9.clear()
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-09", 0)  # first 9 held
    for _ in range(30):
        if held_first9:
            break
        await asyncio.sleep(0.1)
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-09", 0)  # second 9 continues real (10 元)
    for _ in range(30):
        if await meal_input_value() == "10.00" and not await save_btn_disabled(cdp):
            break
        await asyncio.sleep(0.2)
    out["u1_before_late_failure_fee"] = await meal_input_value()
    for rid in held_first9:
        await cdp.fail(rid)
    await asyncio.sleep(0.8)
    out["u1_after_late_failure_fee"] = await meal_input_value()
    out["u1_no_error_after_late_failure"] = not await save_btn_disabled(cdp)
    await cdp.disable_fetch()

    # 3) 园历加载失败 -> canSave=false 且点击保存不发送 PUT；恢复后可保存
    cal_fail = {"on": False}

    async def on_cal(p):
        if cal_fail["on"] and q_month(p["url"]) == "2026-09":
            await cdp.fail(p["request_id"])
            return True
        return False

    await cdp.enable_api_intercept("*api/settings/calendar*", on_cal)
    cal_fail["on"] = True
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-09", 0)
    await asyncio.sleep(1.5)
    out["cal_fail_error_text"] = await cdp.eval(
        "(function(){var p=document.querySelectorAll('.panel')[1];return p?p.innerText:'';})()")
    out["cal_fail_save_disabled"] = await save_btn_disabled(cdp)
    await cdp.clear_fetch_log()
    save_js = "Array.from(document.querySelectorAll('button')).find(b=>b.textContent.indexOf('保存配置')>=0)"
    await cdp.click_js(save_js)
    await cdp.eval(f"var b={save_js};if(b)b.click();")
    await asyncio.sleep(0.8)
    out["cal_fail_put_requests"] = [x for x in await cdp.fetch_log()
                                    if x["method"] == "PUT" and "month-config" in x["url"]]
    await cdp.shot("r10-13-calendar-fail-save-disabled.png")
    cal_fail["on"] = False

    # 恢复重试：切 10 再切 9 -> 可保存；真实改为 10.5 元保存并核数据库与请求体
    await cdp.select_dropdown_option("2026-10", 0)
    await cdp.select_dropdown_option("2026-09", 0)
    for _ in range(30):
        if not await save_btn_disabled(cdp):
            break
        await asyncio.sleep(0.2)
    out["recover_can_save"] = not await save_btn_disabled(cdp)
    await cdp.set_input("document.querySelectorAll('.panel')[1].querySelector('.el-input-number input')", "10.5")
    await asyncio.sleep(0.4)
    await cdp.clear_fetch_log()
    clicked = await cdp.click_btn("保存配置")
    await asyncio.sleep(2.5)
    puts = [x for x in await cdp.fetch_log() if x["method"] == "PUT" and "month-config" in x["url"]]
    out["real_save_clicked"] = clicked
    out["real_save_bodies"] = [json.loads(x["body"]) for x in puts]
    out["real_save_urls"] = [x["url"] for x in puts]
    out["real_save_statuses"] = [x.get("status") for x in puts]
    _, cfg_now = http_api(BASE, "GET", "/api/settings/month-config?month=2026-09")
    out["db_sep_meal_rate_cents_after_save"] = cfg_now["meal_rate_cents"]
    # 恢复初始费率，避免影响后续业务测试
    http_api(BASE, "PUT", "/api/settings/month-config?month=2026-09", {"meal_rate_cents": 1000})
    await cdp.disable_fetch()
    return out


async def main() -> int:
    cdp = await AsyncCDP.launch(9241, TMP_ROOT / "chrome-refund-settings")
    result: dict = {}
    try:
        result["refund"] = await refund_tests(cdp)
        result["settings"] = await settings_tests(cdp)
        r, s = result["refund"], result["settings"]
        checks = {
            "r10_01_s1_11_held": r["s1_11_held"],
            "r10_01_s1_cleared_during_load": r["s1_while_loading_rows"] == 0,
            "r10_01_s1_late11_not_override": r["s1_month_after_late11"] == "2026-09"
                and bool(r["s1_ding_after_late11"] and r["s1_ding_after_late11"]["has7368"]
                         and not r["s1_ding_after_late11"]["hasPending"]),
            "r10_01_s1_body_correct": len(r["s1_assess_request_bodies"]) == 1
                and r["s1_assess_request_bodies"][0]["month"] == "2026-09"
                and r["s1_assess_request_bodies"][0]["count"] == 14
                and r["s1_assess_statuses"] == [200],
            "r10_01_s1_sep_kept_nov_unassessed": r["s1_api_sep_k04"]["count"] == 14
                and r["s1_api_sep_k04"]["amount"] == 7368 and r["s1_api_nov_k04"]["count"] is None,
            "r10_01_s2_out_of_order": r["s2_final_month"] == "2026-11",
            "r10_01_s3_first_sep_late_dropped": r["s3_ding_kept_14_not_3"],
            "r10_01_s4_dialog_invalidated_no_post": r["s4_dialog_closed_after_month_change"]
                and len(r["s4_old_save_after_month_change_posts"]) == 0,
            "r10_01_s5_fail_and_recover": r["s5_load_failure_shown"] and r["s5_rows_on_failure"] == 0
                and r["s5_recovered_ok"],
            "r10_13_same_month_old_success_dropped": s["u1_second_sep_fee"] == "11.00" and s["u1_after_late_first_fee"] == "11.00",
            "r10_13_same_month_old_fail_dropped": s["u1_before_late_failure_fee"] == "10.00"
                and s["u1_after_late_failure_fee"] == "10.00" and s["u1_no_error_after_late_failure"],
            "r10_13_calendar_fail_no_save": s["cal_fail_save_disabled"] is True
                and len(s["cal_fail_put_requests"]) == 0,
            "r10_13_recover_and_save_db": s["recover_can_save"] and len(s["real_save_bodies"]) == 1
                and s["real_save_bodies"][0]["meal_rate_cents"] == 1050
                and isinstance(s["real_save_bodies"][0]["meal_rate_cents"], int)
                and s["db_sep_meal_rate_cents_after_save"] == 1050,
        }
        result["checks"] = checks
        result["all_ok"] = all(checks.values())
        (EV / "refund-settings-browser.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"all_ok": result["all_ok"], "failed": [k for k, v in checks.items() if not v]},
                         ensure_ascii=False))
        return 0 if result["all_ok"] else 1
    finally:
        await cdp.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
