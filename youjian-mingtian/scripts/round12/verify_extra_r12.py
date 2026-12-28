# -*- coding: utf-8 -*-
"""第十二轮真实 uvicorn HTTP 套接字并发补充验证（不使用 TestClient）。

覆盖：
1. 电访同 submission_id 并发 20 轮：每轮仅 1 条 ContactLog；不同 submission_id 真实再次联系保留；
2. 跨轮次/错幼儿目标在真实 HTTP 下 4xx 零写入、正常目标 200；
3. 打印批次同页并发、不同页并发（pages_json 不互相覆盖）、批次确认与 demo/reset 真实并发竞争（永不 500、无孤儿认领、FK 完整）。
"""
from __future__ import annotations

import json
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
PY = BACKEND / ".venv" / "Scripts" / "python.exe"
EV = ROOT / "docs" / "round12-evidence"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def req(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw}


def scalar_sql(db: Path, sql: str, args: tuple = ()):
    with sqlite3.connect(db) as conn:
        return conn.execute(sql, args).fetchall()


def main() -> int:
    EV.mkdir(parents=True, exist_ok=True)
    out: dict = {}
    with tempfile.TemporaryDirectory(prefix="yj12-live-http-", ignore_cleanup_errors=True) as td:
        work = Path(td)
        db = work / "main.db"
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        log_fh = open(work / "uvicorn.log", "wb")
        env = dict(__import__("os").environ, YJM_DB_PATH=str(db), YJM_VISITOR_MODE="0",
                   YJM_VISITOR_DB_DIR=str(work / "visitors"), PYTHONUTF8="1")
        proc = subprocess.Popen(
            [str(PY), "-B", "-X", "utf8", "-m", "uvicorn", "app.main:app", "--app-dir", str(BACKEND),
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(BACKEND), env=env, stdout=log_fh, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.time() + 40
            while time.time() < deadline:
                try:
                    if req(base, "GET", "/api/health")[0] == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("uvicorn 未在 40 秒内就绪")

            # 1. 同 submission_id 并发 20 轮
            dup_rounds = []
            for i in range(20):
                assert req(base, "POST", "/api/demo/reset", {})[0] == 200
                assert req(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})[0] == 200
                rows = req(base, "GET", "/api/sickness?month=2026-09")[1]["rows"]
                r3 = next(r for r in rows if r["child_code"] == "K03")
                body = {
                    "outcome": "connected", "teacher": "李老师", "parent_name": "丙家长",
                    "condition": "并发反馈一致", "submission_id": f"live-dup-{i}",
                }
                gate = Barrier(4)

                def send(_):
                    gate.wait(timeout=10)
                    return req(base, "POST", f"/api/sickness/{r3['id']}/contact", body)[0]

                with ThreadPoolExecutor(4) as pool:
                    codes = list(pool.map(send, range(4)))
                n_logs = scalar_sql(db, "SELECT COUNT(*) FROM contact_logs WHERE followup_id=? AND submission_id=?",
                                    (r3["id"], f"live-dup-{i}"))[0][0]
                total_logs = scalar_sql(db, "SELECT COUNT(*) FROM contact_logs WHERE followup_id=?", (r3["id"],))[0][0]
                dup_rounds.append({"round": i, "http": codes, "logs_same_sub": n_logs, "total_logs": total_logs})
            # 不同 submission_id 再次联系
            assert req(base, "POST", "/api/sickness/{}/contact".format(
                next(r for r in req(base, "GET", "/api/sickness?month=2026-09")[1]["rows"] if r["child_code"] == "K03")["id"]
            ), {**body, "submission_id": "live-dup-extra-real"})[0] == 200
            out["contact_same_submission_20_rounds"] = {
                "rounds": dup_rounds,
                "all_ok": all(r["http"] == [200] * 4 and r["logs_same_sub"] == 1 and r["total_logs"] == 1 for r in dup_rounds),
                "extra_submission_kept": scalar_sql(db, "SELECT COUNT(*) FROM contact_logs")[0][0] == 2,
            }

            # 2. 真实 HTTP 跨轮次与错幼儿身份核对
            req(base, "POST", "/api/demo/reset", {})
            req(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
            req(base, "POST", "/api/attendance/exception", {
                "child_id": 1, "date": "2026-09-25", "scope": "full", "leave_type": "sick", "reason": "K01",
            })
            old = next(r for r in req(base, "GET", "/api/sickness?month=2026-09")[1]["rows"] if r["child_id"] == 1)
            req(base, "POST", "/api/demo/reset", {})
            req(base, "POST", "/api/attendance/confirm", {"date": "2026-09-25"})
            req(base, "POST", "/api/leaves", {
                "child_id": 4, "start": "2026-09-25", "end": "2026-09-25", "scope": "full",
                "leave_type": "sick", "reason": "K04", "receiver": "Tester",
            })
            new = next(r for r in req(base, "GET", "/api/sickness?month=2026-09")[1]["rows"] if r["child_id"] == 4)
            stale_resps = [
                req(base, "POST", f"/api/sickness/{old['id']}/contact", {
                    "outcome": "connected", "teacher": "T", "condition": "X", "submission_id": "stale-live",
                }),
                req(base, "POST", f"/api/sickness/event/{old['event_id']}/return", {}),
                req(base, "POST", f"/api/sickness/{new['id']}/contact", {
                    "outcome": "connected", "teacher": "T", "condition": "X", "submission_id": "stale-live-2",
                    "child_id": 1, "demo_epoch": old["demo_epoch"],
                }),
                req(base, "POST", f"/api/sickness/event/{new['event_id']}/return", {"child_id": 1}),
            ]
            stale_codes = [s[0] for s in stale_resps]
            normal_code = req(base, "POST", f"/api/sickness/{new['id']}/contact", {
                "outcome": "connected", "teacher": "T", "parent_name": "P", "condition": "正常反馈", "submission_id": "live-normal",
                "child_id": 4, "demo_epoch": new["demo_epoch"], "date": "2026-09-25",
            })[0]
            out["http_target_identity_checks"] = {
                "old_id_event": [old["id"], old["event_id"]],
                "stale_codes": stale_codes, "stale_details": [s[1].get("detail") for s in stale_resps],
                "normal_code": normal_code,
                "ok": all(c in (400, 404, 409) for c in stale_codes) and normal_code == 200
                and scalar_sql(db, "SELECT COUNT(*) FROM contact_logs WHERE feedback='X'")[0][0] == 0,
            }

            # 3. 批次同页并发与不同页并发（核对 pages_json 与 PrintRecord）
            def make_batch():
                req(base, "POST", "/api/demo/reset", {})
                st, b = req(base, "POST", "/api/leaves/print-batch", {
                    "month": "2026-09", "segment_ids": [r["id"] for r in req(base, "GET", "/api/leaves?month=2026-09")[1]["rows"] if r["active"]][:5],
                })
                assert st == 200, (st, b)
                return b

            same_page_rounds = []
            for _ in range(5):
                b = make_batch()
                gate = Barrier(2)

                def one(_):
                    gate.wait(timeout=10)
                    return req(base, "POST", f"/api/leaves/print-batch/{b['id']}/confirm", {
                        "confirm_token": b["confirm_token"], "results": [{"page": 1, "result": "success"}],
                    })[0]

                with ThreadPoolExecutor(2) as pool:
                    codes = list(pool.map(one, range(2)))
                n_recs = scalar_sql(db, "SELECT COUNT(*) FROM print_records WHERE result='success'")[0][0]
                expected_notes = len(b["pages"][0]["notes"])
                same_page_rounds.append({"http": codes, "success_records": n_recs, "expected": expected_notes})

            diff_page_rounds = []
            for _ in range(5):
                b = make_batch()
                assert len(b["pages"]) >= 2, b
                gate = Barrier(2)

                def one_pg(pg):
                    gate.wait(timeout=10)
                    return req(base, "POST", f"/api/leaves/print-batch/{b['id']}/confirm", {
                        "confirm_token": b["confirm_token"], "results": [{"page": pg, "result": "success"}],
                    })[0]

                with ThreadPoolExecutor(2) as pool:
                    f1 = pool.submit(one_pg, 1)
                    f2 = pool.submit(one_pg, 2)
                    codes = [f1.result(), f2.result()]
                import json as _j
                # 通过 SQLite 库中 pages_json 核对两页结果均已合并保存
                pj = scalar_sql(db, "SELECT pages_json, status FROM print_batches WHERE id=?", (b["id"],))[0]
                pdata = _j.loads(pj[0])
                p_results = {p["page"]: p["result"] for p in pdata}
                n_recs = scalar_sql(db, "SELECT COUNT(*) FROM print_records WHERE result='success'")[0][0]
                expected_all = sum(len(p["notes"]) for p in b["pages"])
                diff_page_rounds.append({
                    "http": codes, "page_results": p_results, "batch_status": pj[1],
                    "success_records": n_recs, "expected_all_notes": expected_all,
                    "ok": codes == [200, 200] and p_results.get(1) == "success" and p_results.get(2) == "success"
                    and pj[1] == "done" and n_recs == expected_all,
                })

            # 批次确认与 demo/reset 并发竞争 10 轮：响应只允许 200 或 4xx，绝不 500；结束后无孤儿认领
            race_outcomes = []
            for _ in range(10):
                b = make_batch()
                gate = Barrier(2)

                def do_confirm():
                    gate.wait(timeout=10)
                    return req(base, "POST", f"/api/leaves/print-batch/{b['id']}/confirm", {
                        "confirm_token": b["confirm_token"], "results": [{"page": 1, "result": "success"}],
                    })[0]

                def do_reset():
                    gate.wait(timeout=10)
                    return req(base, "POST", "/api/demo/reset", {})[0]

                with ThreadPoolExecutor(2) as pool:
                    f1 = pool.submit(do_confirm)
                    f2 = pool.submit(do_reset)
                    cc, rc = f1.result(), f2.result()
                orphans = scalar_sql(db, "SELECT COUNT(*) FROM print_batch_page_confirmations c LEFT JOIN print_batches b ON c.batch_id=b.id WHERE b.id IS NULL")[0][0]
                fk_errs = scalar_sql(db, "PRAGMA foreign_key_check")
                race_outcomes.append({"confirm_http": cc, "reset_http": rc, "orphan_claims": orphans, "fk_errors": len(fk_errs)})

            out["batch_live_concurrency"] = {
                "same_page": same_page_rounds,
                "same_page_ok": all(r["http"] == [200, 200] and r["success_records"] == r["expected"] for r in same_page_rounds),
                "different_page": diff_page_rounds,
                "different_page_ok": all(r["ok"] for r in diff_page_rounds),
                "race_with_reset": race_outcomes,
                "race_ok": all(r["confirm_http"] in (200, 400, 404, 409) and r["reset_http"] == 200
                               and r["orphan_claims"] == 0 and r["fk_errors"] == 0 for r in race_outcomes),
            }
            integrity = scalar_sql(db, "PRAGMA integrity_check")[0][0]
            out["integrity_check"] = integrity
            out["all_ok"] = (
                out["contact_same_submission_20_rounds"]["all_ok"]
                and out["contact_same_submission_20_rounds"]["extra_submission_kept"]
                and out["http_target_identity_checks"]["ok"]
                and out["batch_live_concurrency"]["same_page_ok"]
                and out["batch_live_concurrency"]["different_page_ok"]
                and out["batch_live_concurrency"]["race_ok"]
                and integrity == "ok"
            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            log_fh.close()

    (EV / "live-http-r12-concurrency.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": out.get("all_ok")}, ensure_ascii=False), flush=True)
    return 0 if out.get("all_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
