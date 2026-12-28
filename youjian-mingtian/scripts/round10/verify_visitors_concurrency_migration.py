# -*- coding: utf-8 -*-
"""R10-10/15/16/17：真实 HTTP 并发、多访客浏览器隔离与存储故障、重启持久化、旧库直接启动迁移。

全部使用系统临时目录合成库，显式指定端口/URL；自启自停全部服务与浏览器。
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import AsyncCDP, EV, ROOT, TMP_ROOT, http_api, start_uvicorn, stop_proc

BACKEND = ROOT / "backend"
PY = BACKEND / ".venv" / "Scripts" / "python.exe"


def main_sha_and_confirm_count(db: Path) -> tuple[str, int, int]:
    raw = db.read_bytes()
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cnt = con.execute("SELECT COUNT(*) FROM day_confirmations WHERE date='2026-09-25'").fetchone()[0]
    meal_rows = con.execute("SELECT COUNT(*) FROM attendance_records WHERE date='2026-09-25'").fetchone()[0]
    con.close()
    return hashlib.sha256(raw).hexdigest(), cnt, meal_rows


def print_concurrency_http(base: str, vis_dir: Path) -> dict:
    results: list[dict] = []
    # 1) 同页并发确认 5 轮真实 HTTP
    for i in range(5):
        vid = f"conc-page-{i}"
        h = {"X-YJM-Visitor": vid}
        # http_api 只支持 visitor 参数传头，直接用它
        _, q = http_api(base, "GET", "/api/leaves/queue?month=2026-09", visitor=vid)
        ids = [r["id"] for r in q["rows"] if r["valid"]][:5]
        _, batch = http_api(base, "POST", "/api/leaves/print-batch", {"month": "2026-09", "segment_ids": ids}, visitor=vid)
        barrier = Barrier(2)

        def confirm(_):
            barrier.wait(timeout=10)
            return http_api(base, "POST", f"/api/leaves/print-batch/{batch['id']}/confirm",
                            {"confirm_token": batch["confirm_token"], "results": [{"page": 1, "result": "success"}]},
                            visitor=vid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            out = list(pool.map(confirm, range(2)))
        statuses = [o[0] for o in out]
        applied_sum = sum(len(o[1].get("applied", [])) for o in out)
        first_code = batch["pages"][0]["notes"][0]["code"]
        _, leaves = http_api(base, "GET", "/api/leaves?month=2026-09", visitor=vid)
        sid = next(s["id"] for s in leaves["rows"] if s["code"] == first_code)
        _, note = http_api(base, "GET", f"/api/leaves/{sid}/note", visitor=vid)
        results.append({
            "round": i, "statuses": statuses, "applied_sum": applied_sum,
            "history_records_for_one_note": len(note["print_history"]),
            "print_status": note["print_status"],
        })

    # 2) 不同页并发同时确认：两页都保留、不互相覆盖
    vid = "conc-diff-pages"
    _, q = http_api(base, "GET", "/api/leaves/queue?month=2026-09", visitor=vid)
    ids = [r["id"] for r in q["rows"] if r["valid"]][:5]
    _, batch = http_api(base, "POST", "/api/leaves/print-batch", {"month": "2026-09", "segment_ids": ids}, visitor=vid)
    barrier = Barrier(2)

    def confirm_item(item):
        barrier.wait(timeout=10)
        return http_api(base, "POST", f"/api/leaves/print-batch/{batch['id']}/confirm",
                        {"confirm_token": batch["confirm_token"],
                         "results": [{"page": item["page"], "result": item["result"]}]},
                        visitor=vid)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outs = list(pool.map(confirm_item, [{"page": 1, "result": "success"}, {"page": 2, "result": "failed"}]))
    _, after_q = http_api(base, "GET", "/api/leaves/queue?month=2026-09", visitor=vid)
    after_valid_codes = [r["code"] for r in after_q["rows"] if r["valid"]]
    # 并发两请求先后返回时，单个响应快照可能尚未包含另一并发提交的页；直接核对最终落库 pages_json
    vdb = vis_dir / f"visitor-{vid}.db"
    con = sqlite3.connect(f"file:{vdb}?mode=ro", uri=True)
    pj = con.execute("SELECT pages_json FROM print_batches WHERE id=?", (batch["id"],)).fetchone()[0]
    con.close()
    pages_db = json.loads(pj)
    page_states = {str(p["page"]): p["result"] for p in pages_db}
    return {
        "same_page_rounds": results,
        "diff_pages": {
            "statuses": [o[0] for o in outs],
            "applied_counts": [len(o[1].get("applied", [])) for o in outs],
            "page_states": page_states,
            "queue_valid_remaining": after_valid_codes,
        },
    }


def visitor_concurrency_http(base: str) -> dict:
    out: dict = {}
    # A. 10 轮同新访客 meta + overview 栅栏并发
    pairs = []
    sample_sets = []
    for i in range(10):
        vid = f"freshmv{i:02d}abc"
        b = Barrier(2)

        def get_one(path):
            b.wait(timeout=15)
            return http_api(base, "GET", path, visitor=vid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            res = list(pool.map(get_one, ("/api/meta", "/api/overview")))
        pairs.append([r[0] for r in res])
        _, children = http_api(base, "GET", "/api/children", visitor=vid)
        sample_sets.append([c["code"] for c in children["rows"]])
    out["meta_overview_pairs"] = pairs
    out["all_samples_four_children"] = all(s == ["K01", "K02", "K03", "K04"] for s in sample_sets)

    # B. 同一新访客 10 路并发业务读取
    vid_multi = "freshmanyreads01"
    paths = ["/api/meta", "/api/overview", "/api/children", "/api/leaves?month=2026-09",
             "/api/refunds?month=2026-09", "/api/sickness?month=2026-09", "/api/meta", "/api/overview",
             "/api/children", "/api/reports/11?month=2026-09"]
    b2 = Barrier(len(paths))

    def multi_get(p):
        b2.wait(timeout=15)
        return http_api(base, "GET", p, visitor=vid_multi)

    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        mres = list(pool.map(multi_get, paths))
    out["many_reads_statuses"] = [r[0] for r in mres]
    child_lists = [r[1]["rows"] for r in mres if "children" in json.dumps(list(r[1].keys())) and "rows" in r[1] and r[1].get("rows") and isinstance(r[1]["rows"][0], dict) and r[1]["rows"][0].get("code", "").startswith("K0")]
    out["many_reads_consistent_children"] = all(len(cl) == 4 for cl in child_lists)

    # C. 8 个不同访客同时首次访问
    def vfirst(i):
        b3 = Barrier(2)
        vid = f"diffvisitor{i}xyz"
        def one(path):
            b3.wait(timeout=15)
            return http_api(base, "GET", path, visitor=vid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            return [r[0] for r in pool.map(one, ("/api/meta", "/api/overview"))]
    with ThreadPoolExecutor(max_workers=8) as pool:
        out["different_visitors_pairs"] = list(pool.map(vfirst, range(8)))

    # 并发结果汇总
    all_codes = pairs + out["different_visitors_pairs"] + [[x] for x in out["many_reads_statuses"]]
    out["all_200"] = all(c == 200 for pair in pairs for c in pair) and all(c == 200 for pair in out["different_visitors_pairs"] for c in pair) and all(x == 200 for x in out["many_reads_statuses"])
    return out


async def visitor_browser_async(base: str, main_db: Path, main_before: tuple, port: int, db_path: Path, visitor_dir: Path) -> dict:
    out: dict = {}
    ca = await AsyncCDP.launch(9245, TMP_ROOT / "vis-chrome-a")
    cb = await AsyncCDP.launch(9246, TMP_ROOT / "vis-chrome-b")
    cc = await AsyncCDP.launch(9247, TMP_ROOT / "vis-chrome-c", url="about:blank")
    try:
        await ca.goto(f"{base}/#/attendance", 3.0)
        await cb.goto(f"{base}/#/attendance", 3.0)
        vid_a = await ca.eval("localStorage.getItem('yjm-visitor-id')")
        vid_b = await cb.eval("localStorage.getItem('yjm-visitor-id')")
        out["visitor_ids"] = {"A": vid_a, "B": vid_b, "differ": bool(vid_a and vid_b and vid_a != vid_b)}
        _, qa_before = http_api(base, "GET", "/api/reports/07?month=2026-09", visitor=vid_a)
        _, qb_before = http_api(base, "GET", "/api/reports/07?month=2026-09", visitor=vid_b)
        out["initial_draft_A_B"] = [qa_before["attendance_pending"], qb_before["attendance_pending"]]

        # A 真实点击确认其余出勤 -> A 非草稿、B 仍草稿；A 刷新保留进度
        a_clicked = await ca.click_btn("确认其余")
        if not a_clicked:
            a_clicked = await ca.click_btn("确认今日考勤")
        await asyncio.sleep(2.5)
        _, qa_after = http_api(base, "GET", "/api/reports/07?month=2026-09", visitor=vid_a)
        _, qb_after = http_api(base, "GET", "/api/reports/07?month=2026-09", visitor=vid_b)
        await ca.reload(2.5)
        _, qa_reload = http_api(base, "GET", "/api/reports/07?month=2026-09", visitor=vid_a)
        out["a_confirm_progress"] = {
            "clicked": a_clicked, "a_pending_after": qa_after["attendance_pending"],
            "b_pending_unaffected": qb_after["attendance_pending"],
            "a_pending_after_reload": qa_reload["attendance_pending"],
            "a_meal_after_confirm": http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_a)[1]["meal"]["total_cents"],
        }
        await ca.shot("r10-d1-visitor-a-confirmed.png")
        await cb.shot("r10-d1-visitor-b-initial-draft.png")

        # C 禁用 localStorage：验证请求带内存访客头，重置只重置 C 的访客空间，主库完全不动
        await cc.send("Page.addScriptToEvaluateOnNewDocument", {"source": r"""
Object.defineProperty(Storage.prototype, 'getItem', {value: function(){ throw new Error('storage disabled'); }});
Object.defineProperty(Storage.prototype, 'setItem', {value: function(){ throw new Error('storage disabled'); }});
Object.defineProperty(Storage.prototype, 'removeItem', {value: function(){ throw new Error('storage disabled'); }});
"""})
        await cc.goto(f"{base}/#/settings", 3.0)
        api_net = [r for r in cc.net_requests if r["url"].startswith(base + "/api/") and "/api/health" not in r["url"]
                   and r.get("type") in ("XHR", "Fetch")]
        visitor_headers = []
        for r in api_net:
            for k, v in r["headers"].items():
                if k.lower() == "x-yjm-visitor":
                    visitor_headers.append(v)
        out["storage_blocked_visitor_headers"] = {
            "api_request_count": len(api_net), "header_count": len(visitor_headers),
            "all_api_have_header": len(api_net) > 0 and len(visitor_headers) == len(api_net),
            "distinct_ids": sorted(set(visitor_headers)),
        }
        vid_c = visitor_headers[0] if visitor_headers else ""
        await cc.clear_fetch_log()
        clicked_reset_c = await cc.click_btn("恢复初始演示数据")
        await asyncio.sleep(0.8)
        confirmed_reset_c = await cc.click_js(
            "(function(){var bs=document.querySelectorAll('.el-message-box button');"
            "for(var i=0;i<bs.length;i++){if(bs[i].textContent.trim()==='恢复')return bs[i];}return null;})()")
        await asyncio.sleep(2.0)
        reset_logs_c = [x for x in await cc.fetch_log() if x["url"].endswith("/api/demo/reset")]
        main_after_c = main_sha_and_confirm_count(main_db)
        # 无头裸 fetch（不带访客头）也必须被 400 拒绝，绝不触碰主库
        raw_no_header_status = await cc.eval(
            "(fetch('/api/demo/reset',{method:'POST'}).then(async r=>({status:r.status, body:await r.json()})))")
        await asyncio.sleep(0.5)
        main_after_raw = main_sha_and_confirm_count(main_db)
        out["storage_blocked_reset"] = {
            "ui_reset_clicked": clicked_reset_c and confirmed_reset_c,
            "ui_reset_statuses": [x.get("status") for x in reset_logs_c],
            "raw_no_header_response": raw_no_header_status,
            "main_unchanged_after_c_reset": main_after_c == main_before,
            "main_unchanged_after_raw_no_header": main_after_raw == main_before,
        }
        await cc.shot("r10-d1-storage-blocked-visitor-reset-safe.png")

        # A 续假后重置只影响 A；再做服务重启持久化验证
        seg_a = next(s for s in http_api(base, "GET", "/api/leaves?month=2026-09", visitor=vid_a)[1]["rows"] if s["code"] == "LS-0003")
        http_api(base, "POST", f"/api/leaves/{seg_a['id']}/extend", {"end_date": "2026-09-25"}, visitor=vid_a)
        a_meal_170 = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_a)[1]["meal"]["total_cents"]
        b_meal_before_a_reset = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_b)[1]["meal"]["total_cents"]
        http_api(base, "POST", "/api/demo/reset", {}, visitor=vid_a)
        a_after_reset_meal = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_a)[1]["meal"]["total_cents"]
        b_after_a_reset_meal = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_b)[1]["meal"]["total_cents"]
        out["a_reset_isolation"] = {"a_extended_meal": a_meal_170, "a_after_reset_meal": a_after_reset_meal,
                                    "b_before": b_meal_before_a_reset, "b_after_a_reset": b_after_a_reset_meal}

        # 给 A 再留下独特进度（确认 + 续假）与 B 确认进度，准备重启 uvicorn
        http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"}, visitor=vid_a)
        # demo/reset 后重新按编号查当前 LS-0003 id
        seg_a_now = next(s for s in http_api(base, "GET", "/api/leaves?month=2026-09", visitor=vid_a)[1]["rows"] if s["code"] == "LS-0003")
        http_api(base, "POST", f"/api/leaves/{seg_a_now['id']}/extend", {"end_date": "2026-09-25"}, visitor=vid_a)
        b_child_ids = http_api(base, "GET", "/api/children", visitor=vid_b)[1]["rows"]
        http_api(base, "POST", "/api/afterschool/assess",
                 {"child_id": next(c["id"] for c in b_child_ids if c["code"] == "K04"), "month": "2026-09", "count": 10},
                 visitor=vid_b)
        out["_restart_before"] = {
            "vid_a": vid_a, "vid_b": vid_b,
            "a_meal": http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_a)[1]["meal"]["total_cents"],
            "b_after": http_api(base, "GET", "/api/refunds?month=2026-09", visitor=vid_b)[1]["afterschool"]["total_cents"],
        }
        return out
    finally:
        await ca.close()
        await cb.close()
        await cc.close()


def migration_checks() -> dict:
    # 导入既有测试模块中的合成库构造与快照比对函数（仅导入函数，不运行 pytest）
    os.environ["YJM_DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="yjm-r10-guard-")) / "guard.db")
    os.environ["YJM_VISITOR_MODE"] = "0"
    sys.path.insert(0, str(BACKEND))
    spec = importlib.util.spec_from_file_location(
        "r10_vm_helpers", str(BACKEND / "tests" / "test_round10_visitor_migration.py"))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    out: dict = {}
    root = Path(tempfile.mkdtemp(prefix="yjm-r10-migration-"))
    cases = [
        ("0005", lambda p: mod._build_0005_db(p, None, "0005"), 18361),
        ("0006", lambda p: mod._build_0006_with_basis(p, None), 18362),
        ("0007", lambda p: mod._build_0007_db(p, None), 18363),
    ]
    for label, builder, port in cases:
        db = root / f"legacy-{label}.db"
        snap_before = builder(db)
        proc = start_uvicorn(port, db, False, root / f"vis-{label}")
        try:
            st_meta, meta = http_api(f"http://127.0.0.1:{port}", "GET", "/api/meta")
            st_ref, ref = http_api(f"http://127.0.0.1:{port}", "GET", "/api/refunds?month=2026-09")
            after1 = mod._snapshot_db(db)
            mod._assert_history_preserved(snap_before, after1)
            mod._assert_at_head(db)
            con = sqlite3.connect(str(db))
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='alembic_version'").fetchall()]
            ver = con.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            con.close()
            # 重启一次验证持久保留不重复 seed 不丢行
            stop_proc(proc)
            proc = start_uvicorn(port, db, False, root / f"vis-{label}")
            st_meta2, _ = http_api(f"http://127.0.0.1:{port}", "GET", "/api/meta")
            after2 = mod._snapshot_db(db)
            mod._assert_history_preserved(snap_before, after2)
            out[label] = {
                "meta_http": st_meta, "refunds_http": st_ref, "meta_after_restart_http": st_meta2,
                "class_name": meta.get("class_name"), "refund_meal_total": ref.get("meal", {}).get("total_cents"),
                "original_table_count": len(snap_before), "tables_after_head": len(tables),
                "rows_before_total": sum(len(v[1]) for v in snap_before.values()),
                "rows_after_total": sum(len(after1[t][1]) for t in snap_before),
                "alembic_version": ver, "fk_check": fk, "integrity_check": integrity,
                "history_preserved_after_restart": True,
            }
        finally:
            stop_proc(proc)
    return out


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="yjm-r10-visitor-"))
    main_db = root / "main.db"
    vis_dir = root / "visitors"
    base = "http://127.0.0.1:8352"
    result: dict = {}

    # 先以单人模式建立主库并确认 9/25（正常用户 API 操作）
    p = start_uvicorn(8352, main_db, False, vis_dir)
    try:
        http_api(base, "POST", "/api/demo/reset")
        http_api(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25", "operator": "林老师"})
        main_before_r07 = http_api(base, "GET", "/api/reports/07?month=2026-09")[1]
    finally:
        stop_proc(p)
    result["main_before_visitor_mode"] = {"attendance_pending": main_before_r07["attendance_pending"]}
    main_before = main_sha_and_confirm_count(main_db)

    # 以多人演示模式启动同一主库
    pv = start_uvicorn(8352, main_db, True, vis_dir)
    try:
        result["visitor_http_concurrency"] = visitor_concurrency_http(base)
        result["print_live_concurrency"] = print_concurrency_http(base, vis_dir)
        result["browser"] = asyncio.run(
            visitor_browser_async(base, main_db, main_before, 8352, main_db, vis_dir))
    finally:
        # 重启访客服务验证重启后访客进度保留
        stop_proc(pv)
    pv = start_uvicorn(8352, main_db, True, vis_dir)
    try:
        br = result["browser"]["_restart_before"]
        a_meal_re = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=br["vid_a"])[1]["meal"]["total_cents"]
        b_after_re = http_api(base, "GET", "/api/refunds?month=2026-09", visitor=br["vid_b"])[1]["afterschool"]["total_cents"]
        result["visitor_restart_persistence"] = {
            "a_meal_before_restart": br["a_meal"], "a_meal_after_restart": a_meal_re,
            "b_after_before_restart": br["b_after"], "b_after_after_restart": b_after_re,
            "preserved": a_meal_re == br["a_meal"] and b_after_re == br["b_after"],
            "main_db_unchanged_during_visitor_phase": main_sha_and_confirm_count(main_db) == main_before,
        }
    finally:
        stop_proc(pv)

    # 切回单人模式核对主库原本已确认的 9/25 仍为已确认（未被访客重置退回草稿）
    ps = start_uvicorn(8352, main_db, False, vis_dir)
    try:
        main_after_r07 = http_api(base, "GET", "/api/reports/07?month=2026-09")[1]
        result["main_after_switch_back"] = {
            "attendance_pending": main_after_r07["attendance_pending"],
            "still_confirmed": main_after_r07["attendance_pending"] is False,
        }
    finally:
        stop_proc(ps)

    result["migration"] = migration_checks()

    conc_p = result["print_live_concurrency"]
    same_p_ok = all(r["statuses"] == [200, 200] and r["applied_sum"] == 1 and r["history_records_for_one_note"] == 1
                    for r in conc_p["same_page_rounds"])
    diff_ok = (conc_p["diff_pages"]["statuses"] == [200, 200]
               and page_results_ok(conc_p["diff_pages"]["page_states"])
               and len(conc_p["diff_pages"]["queue_valid_remaining"]) == 2)
    b = result["browser"]
    main_ok = main_before_r07["attendance_pending"] is False and result["main_after_switch_back"]["still_confirmed"]
    result["checks"] = {
        "visitor_first_concurrency_all_200_same_sample": result["visitor_http_concurrency"]["all_200"]
            and result["visitor_http_concurrency"]["all_samples_four_children"],
        "same_page_http_concurrency_once": same_p_ok,
        "different_pages_http_concurrency_both_kept": diff_ok,
        "browser_visitor_isolation_and_storage_fallback": b["visitor_ids"]["differ"]
            and b["initial_draft_A_B"] == [True, True]
            and b["a_confirm_progress"]["clicked"] and b["a_confirm_progress"]["a_pending_after"] is False
            and b["a_confirm_progress"]["b_pending_unaffected"] is True and b["a_confirm_progress"]["a_pending_after_reload"] is False
            and b["storage_blocked_visitor_headers"]["all_api_have_header"]
            and b["storage_blocked_reset"]["ui_reset_statuses"] == [200]
            and b["storage_blocked_reset"]["raw_no_header_response"]["status"] == 400
            and b["storage_blocked_reset"]["main_unchanged_after_c_reset"]
            and b["storage_blocked_reset"]["main_unchanged_after_raw_no_header"]
            and b["a_reset_isolation"]["a_extended_meal"] == 17000 and b["a_reset_isolation"]["a_after_reset_meal"] == 16000,
        "visitor_restart_persist_and_main_untouched": result["visitor_restart_persistence"]["preserved"] and main_ok,
        "migration_0005_0006_0007_live_uvicorn_preserved": all(
            result["migration"][k]["meta_http"] == 200 and result["migration"][k]["refunds_http"] == 200
            and result["migration"][k]["meta_after_restart_http"] == 200
            and result["migration"][k]["fk_check"] == []
            and result["migration"][k]["integrity_check"] == "ok"
            and result["migration"][k]["original_table_count"] == 14
            for k in ("0005", "0006", "0007")),
    }
    result["all_ok"] = all(result["checks"].values())
    (EV / "visitors-concurrency-migration.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": result["all_ok"], "failed": [k for k, v in result["checks"].items() if not v]}, ensure_ascii=False))
    return 0 if result["all_ok"] else 1


def page_results_ok(states: dict) -> bool:
    # 并发页 1 success / 页 2 failed 必须同时保留
    return (str(states.get("1")) == "success" and str(states.get("2")) == "failed") or (
        states.get(1) == "success" and states.get(2) == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
