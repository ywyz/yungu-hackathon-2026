# -*- coding: utf-8 -*-
"""A0 四人标准流程（真实浏览器点击）+ 跨月 + 重启持久化 + 07/11/06/08/09 PDF 内容核验。

自启自停 8351 隔离服务与独立临时库；不调用 window.print 之外任何实体打印，不接触默认 classroom.db。
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import AsyncCDP, EV, TMP_ROOT, http_api, print_url_pdf, start_uvicorn, stop_proc
import pdf_text

PORT = 8351
BASE = f"http://127.0.0.1:{PORT}"
WORK = TMP_ROOT / "a0-pdf"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def row_k04(report: dict):
    return next(r for r in report["care"]["rows"] if r["child_code"] == "K04")


async def a0_browser(cdp: AsyncCDP) -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    await cdp.goto(f"{BASE}/#/attendance", 2.8)

    def snap(label: str):
        day = http_api(BASE, "GET", "/api/attendance/day?date=2026-09-25")[1]
        r07 = http_api(BASE, "GET", "/api/reports/07?month=2026-09")[1]
        r10 = http_api(BASE, "GET", "/api/reports/10?month=2026-09")[1]
        r11 = http_api(BASE, "GET", "/api/reports/11?month=2026-09")[1]
        refs = http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]
        k04_care = row_k04(refs)
        d = day["counts"]
        return {
            "label": label,
            "counts": [d["full_present"], d["partial"], d["full_absent"], d["pending"]],
            "attendance_pending": r07["attendance_pending"],
            "07_rows": len(r07["rows"]), "07_count": r07["total_count"],
            "08_cents": refs["meal"]["total_cents"],
            "care_k04_cents": k04_care["amount_cents"],
            "09_cents": refs["afterschool"]["total_cents"],
            "10_notes": len(r10["notes"]),
            "11_stats": [r11["stats"]["children"], r11["stats"]["person_days"], r11["stats"]["half_sessions"]],
            "11_codes": [r["child_code"] for r in r11["rows"]],
        }

    out["step1_draft"] = snap("初始草稿")
    await cdp.shot("r10-a0-1-draft-attendance.png")
    clicked_confirm = await cdp.click_btn("确认其余")
    if not clicked_confirm:
        clicked_confirm = await cdp.click_btn("确认今日考勤")
    await asyncio.sleep(2.5)
    out["confirm_button_clicked"] = clicked_confirm
    out["step2_confirmed"] = snap("确认其余两人出勤")
    await cdp.shot("r10-a0-2-confirmed-attendance.png")

    # 真实点击请假页 LS-0003 续假，日历面板点 25 日，再点确认续假
    await cdp.hash_to("#/leave", 2.0)
    await cdp.click_js(
        "(function(){var rows=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rows.length;i++){if(rows[i].innerText.indexOf('LS-0003')>=0){"
        "var bs=rows[i].querySelectorAll('button');for(var j=0;j<bs.length;j++){if(bs[j].textContent.indexOf('续假')>=0)return bs[j];}}}return null;})()")
    await asyncio.sleep(1.0)
    await cdp.click_js("document.querySelector('.el-dialog .el-date-editor')")
    await asyncio.sleep(0.6)
    picked_day = await cdp.click_js(
        "(function(){var ts=document.querySelectorAll('.el-date-table');"
        "for(var k=0;k<ts.length;k++){var r=ts[k].getBoundingClientRect();if(r.width<=0)continue;"
        "var ds=ts[k].querySelectorAll('td');for(var i=0;i<ds.length;i++){var d=ds[i].querySelector('div');"
        "if(d&&d.textContent.trim()==='25'&&!/prev-month|next-month/.test(ds[i].className))return ds[i];}}return null;})()")
    await asyncio.sleep(0.8)
    date_val = await cdp.eval("(document.querySelector('.el-dialog .el-date-editor input')||{}).value||''")
    out["extend_date_picked_via_calendar"] = picked_day
    out["extend_date_input_value"] = date_val
    clicked_ext = await cdp.click_btn("确认续假")
    await asyncio.sleep(2.5)
    seg3 = next(s for s in http_api(BASE, "GET", "/api/leaves?month=2026-09")[1]["rows"] if s["code"] == "LS-0003")
    out["extend_confirmed_clicked"] = clicked_ext
    out["extend_end_date_db"] = seg3["end_date"]
    await cdp.hash_to("#/attendance", 2.0)
    out["step3_extended"] = snap("丁续假至 9/25")
    _, n_ls3 = http_api(BASE, "GET", f"/api/leaves/{seg3['id']}/note")
    out["ls3_after_extend"] = {"days_text": n_ls3["days_text"], "sign_date": n_ls3["sign_date"]}
    await cdp.shot("r10-a0-3-extended-attendance.png")

    # 退费页真实点击核定 15 次
    await cdp.hash_to("#/refund?tab=afterschool", 2.0)
    # 若页签未自动切换则点击晚托页签
    if not await cdp.eval("(function(){var a=document.querySelector('.el-tabs__item.is-active');return a?a.textContent.indexOf('晚托')>=0:false;})()"):
        await cdp.click_js("Array.from(document.querySelectorAll('.el-tabs__item')).find(t=>t.textContent.indexOf('晚托')>=0)")
        await asyncio.sleep(0.8)
    await cdp.click_js(
        "(function(){var rows=document.querySelectorAll('.el-table__body tr');"
        "for(var i=0;i<rows.length;i++){if((rows[i].innerText||'').indexOf('K04')>=0){"
        "var bs=rows[i].querySelectorAll('button');for(var j=0;j<bs.length;j++){if(bs[j].textContent.indexOf('核定')>=0)return bs[j];}}}return null;})()")
    await asyncio.sleep(1.0)
    await cdp.set_input("document.querySelector('.el-dialog .el-input-number input')", "15")
    await asyncio.sleep(0.5)
    clicked_assess = await cdp.click_btn("保存核定")
    await asyncio.sleep(2.5)
    out["assess15_clicked"] = clicked_assess
    out["step4_assess15"] = snap("丁晚托核 15 次")
    refs4 = http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]
    after_adj = [a["diff_cents"] for a in refs4["adjustments"] if a["category"] == "afterschool"]
    out["afterschool_diff_cents_list"] = after_adj
    out["ding_afterschool_cents"] = next(r["amount_cents"] for r in refs4["afterschool"]["rows"] if r["child_code"] == "K04")
    await cdp.shot("r10-a0-4-assess15-refund.png")

    s1, s2, s3, s4 = out["step1_draft"], out["step2_confirmed"], out["step3_extended"], out["step4_assess15"]
    out["checks"] = {
        "confirm_real_click": clicked_confirm,
        "extend_real_click_and_calendar": bool(picked_day and date_val == "2026-09-25" and clicked_ext
            and out["extend_end_date_db"] == "2026-09-25"),
        "assess15_real_click": clicked_assess,
        "step1_exact": s1["counts"] == [0, 1, 1, 2] and s1["attendance_pending"] is True
            and s1["09_cents"] == 10526,
        "step2_exact": s2["counts"] == [2, 1, 1, 0] and not s2["attendance_pending"]
            and s2["07_rows"] == 3 and s2["07_count"] == 16 and s2["08_cents"] == 16000
            and s2["care_k04_cents"] == 28600 and s2["09_cents"] == 10526
            and s2["10_notes"] == 5 and s2["11_stats"] == [2, 2, 3] and set(s2["11_codes"]) == {"K02", "K03"},
        "step3_exact": s3["counts"] == [1, 1, 2, 0] and s3["07_count"] == 17 and s3["08_cents"] == 17000
            and s3["care_k04_cents"] == 45760 and s3["09_cents"] == 10526 and s3["10_notes"] == 5
            and s3["11_stats"] == [2, 2, 3]
            and out["ls3_after_extend"]["days_text"] == "15" and out["ls3_after_extend"]["sign_date"] == "2026-09-06",
        "step4_exact_diff_527": s4["09_cents"] == 11053 and out["ding_afterschool_cents"] == 7895
            and after_adj == [527] and s4["08_cents"] == 17000 and s4["07_count"] == 17 and s4["10_notes"] == 5,
    }
    out["all_ok"] = all(out["checks"].values())
    return out


def crossmonth_and_tier_checks() -> dict:
    out: dict = {}
    http_api(BASE, "POST", "/api/demo/reset")
    st, cm = http_api(BASE, "POST", "/api/demo/crossmonth")
    out["crossmonth_http"] = st
    oct_l = http_api(BASE, "GET", "/api/leaves?month=2026-10")[1]["rows"]
    nov_l = http_api(BASE, "GET", "/api/leaves?month=2026-11")[1]["rows"]
    oct_seg = next((s for s in oct_l if s["start_date"] <= "2026-10-29" and s["end_date"] >= "2026-11-02"), None)
    nov_same = next((s for s in nov_l if oct_seg and s["id"] == oct_seg["id"]), None)
    r10_oct = http_api(BASE, "GET", "/api/reports/10?month=2026-10")[1]
    r10_nov = http_api(BASE, "GET", "/api/reports/10?month=2026-11")[1]
    ref_oct = http_api(BASE, "GET", "/api/refunds?month=2026-10")[1]
    ref_nov = http_api(BASE, "GET", "/api/refunds?month=2026-11")[1]

    def seg_dates(ref, code):
        for r in ref["meal"]["rows"]:
            for sg in r["segments"]:
                if sg["segment_code"] == code:
                    return sg["dates"]
        return []

    oct_dates = seg_dates(ref_oct, oct_seg["code"]) if oct_seg else []
    nov_dates = seg_dates(ref_nov, oct_seg["code"]) if oct_seg else []
    out["crossmonth"] = {
        "oct_code": oct_seg["code"] if oct_seg else None,
        "nov_same_segment": bool(nov_same and oct_seg and nov_same["id"] == oct_seg["id"]),
        "same_id_in_oct_notes": sum(1 for n in r10_oct["notes"] if n["segment_code"] == (oct_seg["code"] if oct_seg else "")),
        "same_id_in_nov_notes": sum(1 for n in r10_nov["notes"] if n["segment_code"] == (oct_seg["code"] if oct_seg else "")),
        "sign_date": oct_seg["receipt_date"] if oct_seg else None,
        "oct_refund_dates": oct_dates, "nov_refund_dates": nov_dates,
    }
    # 23 工作日下 80% 财务 19 天 / 通用 18 天冲突
    st_cfg, _ = http_api(BASE, "PUT", "/api/settings/month-config?month=2026-09", {
        "workdays": 23, "care_tiers": [{"ratio": 0.8, "min_days": 19}, {"ratio": 1, "min_days": None}]})
    r_conflict = http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]
    out["tier_23_conflict"] = {"http": st_cfg, "tier_conflict": r_conflict["tier_conflict"], "hold": r_conflict["hold"]}
    out["checks"] = {
        "one_segment_two_months": bool(out["crossmonth"]["nov_same_segment"]),
        "one_note_and_sign_1028": out["crossmonth"]["same_id_in_oct_notes"] == 1
            and out["crossmonth"]["same_id_in_nov_notes"] == 1 and out["crossmonth"]["sign_date"] == "2026-10-28",
        "oct_1_nov_1_refund": len(oct_dates) == 1 and len(nov_dates) == 1 and oct_dates != nov_dates,
        "tier_conflict_kept": out["tier_23_conflict"]["tier_conflict"] is True and out["tier_23_conflict"]["hold"] is True,
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def pdf_evidence(cdp: AsyncCDP) -> dict:
    out: dict = {}
    # 07 草稿 / 确认版
    http_api(BASE, "POST", "/api/demo/reset")
    p_draft = await print_url_pdf(f"{BASE}/#/print/07?month=2026-09", "r10-pdf-07-draft.pdf")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    p_conf = await print_url_pdf(f"{BASE}/#/print/07?month=2026-09", "r10-pdf-07-confirmed.pdf")
    t_draft = [norm(x) for x in pdf_text.extract_pages(str(p_draft))]
    t_conf = [norm(x) for x in pdf_text.extract_pages(str(p_conf))]
    out["r07_draft_confirmed"] = {
        "draft_pages": len(t_draft), "draft_has_draft_word": "草稿" in "".join(t_draft),
        "confirmed_pages": len(t_conf), "confirmed_has_draft_word": "草稿" in "".join(t_conf),
        "has_total_and_sign": "合计" in "".join(t_conf) and "班主任签字" in "".join(t_conf),
    }

    # 07 九行 8+1 构造分页（沿用第九轮六个互不相邻两天段）
    ch = {c["code"]: c["id"] for c in http_api(BASE, "GET", "/api/children")[1]["rows"]}
    for s, e in (("2026-09-01", "2026-09-02"), ("2026-09-04", "2026-09-07"),
                 ("2026-09-09", "2026-09-10"), ("2026-09-15", "2026-09-16"),
                 ("2026-09-18", "2026-09-21"), ("2026-09-23", "2026-09-24")):
        http_api(BASE, "POST", "/api/leaves", {
            "child_id": ch["K01"], "start": s, "end": e, "scope": "full",
            "leave_type": "personal", "reason": "补行演示", "receiver": "林老师"})
    r07_9 = http_api(BASE, "GET", "/api/reports/07?month=2026-09")[1]
    # 独立路由 DOM 精确核对每页行数 + PDF 内容核对
    await cdp.goto(f"{BASE}/#/print/07?month=2026-09", 3.0)
    pag = await cdp.eval(r"""
(function(){
  var ps=document.querySelectorAll('#yjm-print-layer .table-print-page');
  return {pages:ps.length, p1:ps[0]?ps[0].querySelectorAll('tbody tr:not(.print-table-total)').length:-1,
          p2_detail:ps[1]?ps[1].querySelectorAll('tbody tr:not(.print-table-total)').length:-1,
          total:ps[1]?ps[1].querySelectorAll('tr.print-table-total').length:-1,
          sign:ps[1]?ps[1].querySelectorAll('.print-sign-area').length:-1};
})()
""")
    await cdp.shot("r10-pdf-07-9rows-page2.png")
    p9 = await print_url_pdf(f"{BASE}/#/print/07?month=2026-09", "r10-pdf-07-9rows-8plus1.pdf")
    t9 = [norm(x) for x in pdf_text.extract_pages(str(p9))]
    # 核对第 9 行（末行）日期在第二页且不在第一页（取末行 unique 日期区间片段）
    last_row = r07_9["rows"][-1]
    last_dates = [norm(x) for x in (last_row["dates"] if isinstance(last_row["dates"], list) else [last_row["dates"]])]
    last_marker = last_dates[0] if last_dates else ""
    out["r07_9rows"] = {
        "api_rows": len(r07_9["rows"]), "dom": pag, "pdf_pages": len(t9),
        "last_row_first_date": last_marker,
        "last_row_date_in_p2": bool(last_marker and last_marker in t9[1]) if len(t9) >= 2 else False,
        "last_row_date_not_in_p1": bool(last_marker and last_marker not in t9[0]) if len(t9) >= 2 else False,
        "p2_has_total_and_sign": len(t9) >= 2 and "合计" in t9[1] and "班主任签字" in t9[1],
    }

    # 11 单日与跨月区间（就医待核纸面留空核对）
    http_api(BASE, "POST", "/api/demo/reset")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    ch = {c["code"]: c["id"] for c in http_api(BASE, "GET", "/api/children")[1]["rows"]}
    http_api(BASE, "POST", "/api/leaves", {
        "child_id": ch["K01"], "start": "2026-10-09", "end": "2026-10-09",
        "scope": "full", "leave_type": "sick", "reason": "感冒", "receiver": "林老师"})
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-10-09", "operator": "林老师"})
    p11s = await print_url_pdf(f"{BASE}/#/print/11?date_from=2026-09-25&date_to=2026-09-25", "r10-pdf-11-single-day.pdf")
    p11c = await print_url_pdf(f"{BASE}/#/print/11?date_from=2026-09-20&date_to=2026-10-31", "r10-pdf-11-crossmonth.pdf")
    t11s = pdf_text.extract_pages(str(p11s))
    t11c = [norm(x) for x in pdf_text.extract_pages(str(p11c))]
    box11 = pdf_text.media_boxes(str(p11s))
    s_norm = norm("".join(t11s))
    out["r11"] = {
        "landscape": bool(box11 and box11[0][2] > box11[0][3]),
        "single_has_b_k_and_names": all(h in s_norm for h in ("B日期", "C班级", "D幼儿姓名", "K备注")) and "幼儿乙" in s_norm and "幼儿丙" in s_norm,
        "medical_unknown_blank_on_paper": "待核" not in s_norm,
        "crossmonth_has_sep_and_oct": any("2026-09-25" in t for t in t11c) and any("2026-10-09" in t for t in t11c),
        "crossmonth_pages": len(t11c),
    }

    # 受影响 06 / 08 / 09 报表与 09 多冲突页眉全量渲染
    http_api(BASE, "POST", "/api/demo/reset")
    http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
    ch = {c["code"]: c["id"] for c in http_api(BASE, "GET", "/api/children")[1]["rows"]}
    http_api(BASE, "POST", "/api/afterschool/assess", {"child_id": ch["K04"], "month": "2026-09", "count": 19, "zero_confirmed": False})
    http_api(BASE, "PUT", "/api/settings/calendar-day", {"date": "2026-09-10", "is_workday": False})
    http_api(BASE, "PUT", "/api/settings/month-config?month=2026-09", {"workdays": 17})
    p9c = await print_url_pdf(f"{BASE}/#/print/09?month=2026-09", "r10-pdf-09-multi-conflicts.pdf")
    t9c = norm("".join(pdf_text.extract_pages(str(p9c))))
    p6 = await print_url_pdf(f"{BASE}/#/print/06?month=2026-09", "r10-pdf-06-hold.pdf")
    p8 = await print_url_pdf(f"{BASE}/#/print/08?month=2026-09", "r10-pdf-08-conflict.pdf")
    out["other_reports"] = {
        "09_all_conflict_metas_present": all(k in t9c for k in ("园历", "合计待核", "收款资料待核", "超工作日")),
        "06_has_hold": "待核" in norm("".join(pdf_text.extract_pages(str(p6)))),
        "08_nonempty_text": len(norm("".join(pdf_text.extract_pages(str(p8))))) > 50,
    }

    out["checks"] = {
        "r07_draft_and_confirmed": out["r07_draft_confirmed"]["draft_has_draft_word"]
            and not out["r07_draft_confirmed"]["confirmed_has_draft_word"]
            and out["r07_draft_confirmed"]["has_total_and_sign"],
        "r07_8plus1_dom_and_pdf": out["r07_9rows"]["api_rows"] == 9
            and pag == {"pages": 2, "p1": 8, "p2_detail": 1, "total": 1, "sign": 1}
            and len(t9) == 2 and out["r07_9rows"]["p2_has_total_and_sign"],
        "r11_landscape_bk_blank_medical_crossmonth": all(out["r11"].values()),
        "other_reports_conflicts_kept": all(out["other_reports"].values()),
    }
    out["all_ok"] = all(out["checks"].values())
    return out


async def main() -> int:
    import shutil
    if WORK.exists():
        # 仅清理本脚本专用的临时测试目录（系统临时目录下）
        pass
    db = WORK / "main.db"
    p = start_uvicorn(PORT, db, False, WORK / "visitors")
    result: dict = {}
    try:
        cdp = await AsyncCDP.launch(9243, TMP_ROOT / "chrome-a0-pdf")
        try:
            result["a0"] = await a0_browser(cdp)
        finally:
            await cdp.close()
        result["crossmonth"] = crossmonth_and_tier_checks()

        # 重启持久化：对本脚本自启的 8351 进程执行停止再以同一库重启
        restart_persistence_test_inline = {}
        http_api(BASE, "POST", "/api/demo/reset")
        http_api(BASE, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
        seg3 = next(s for s in http_api(BASE, "GET", "/api/leaves?month=2026-09")[1]["rows"] if s["code"] == "LS-0003")
        http_api(BASE, "POST", f"/api/leaves/{seg3['id']}/extend", {"end_date": "2026-09-25"})
        ch = {c["code"]: c["id"] for c in http_api(BASE, "GET", "/api/children")[1]["rows"]}
        http_api(BASE, "POST", "/api/afterschool/assess", {"child_id": ch["K04"], "month": "2026-09", "count": 15})
        before_adj = [(a["before_cents"], a["after_cents"], a["diff_cents"]) for a in http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]["adjustments"]]
        stop_proc(p)
        p = start_uvicorn(PORT, db, False, WORK / "visitors")
        after_r = http_api(BASE, "GET", "/api/refunds?month=2026-09")[1]
        after_adj = [(a["before_cents"], a["after_cents"], a["diff_cents"]) for a in after_r["adjustments"]]
        result["restart_persistence"] = {
            "meal_after_restart": after_r["meal"]["total_cents"],
            "care_k04_after_restart": row_k04(after_r)["amount_cents"],
            "afterschool_after_restart": after_r["afterschool"]["total_cents"],
            "adjustments_identical": before_adj == after_adj and len(after_adj) > 0,
        }

        cdp2 = await AsyncCDP.launch(9244, TMP_ROOT / "chrome-a0-pdf2")
        try:
            result["pdf"] = await pdf_evidence(cdp2)
        finally:
            await cdp2.close()

        result["all_ok"] = (result["a0"]["all_ok"] and result["crossmonth"]["all_ok"]
                            and result["pdf"]["all_ok"] and result["restart_persistence"]["adjustments_identical"]
                            and result["restart_persistence"]["meal_after_restart"] == 17000
                            and result["restart_persistence"]["care_k04_after_restart"] == 45760
                            and result["restart_persistence"]["afterschool_after_restart"] == 11053)
        (EV / "a0-crossmonth-pdf-restart.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({
            "all_ok": result["all_ok"],
            "a0_failed": [k for k, v in result["a0"]["checks"].items() if not v],
            "cross_failed": [k for k, v in result["crossmonth"]["checks"].items() if not v],
            "pdf_failed": [k for k, v in result["pdf"]["checks"].items() if not v],
            "restart": result["restart_persistence"],
        }, ensure_ascii=False))
        return 0 if result["all_ok"] else 1
    finally:
        stop_proc(p)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
