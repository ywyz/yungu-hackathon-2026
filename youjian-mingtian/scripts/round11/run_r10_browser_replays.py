# -*- coding: utf-8 -*-
"""在隔离临时脚本副本中复跑第十轮四组 Chrome 验收与历史回归脚本。

- 证据写入 docs/round11-evidence/r10-replay/，不覆盖 docs/round10-evidence/；
- 应用源码与 dist 直接来自当前工作区 ROOT；
- Chrome 注入断外网参数（no-proxy-server + host-resolver-rules）；
- --prior-only 只重跑历史回归汇总脚本并合并保留前四组已通过的 Chrome 验收结果。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
EV = ROOT / "docs" / "round11-evidence" / "r10-replay"
EV.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# 适配 r9 u3_u4 补打重开段：原脚本用隐藏弹窗内存在按钮判断“已重开”，弹窗关闭后仍对隐藏按钮 .click()
# （第十轮证据里 p2_reprint_default_selected 即为 0）。改为真实触发顶部按钮并等待可见弹窗可建批，
# 额外断言补打默认勾选恰为 2 张，其余业务断言完全不变。
PATCH_U3_HELPER = r'''
def _patch_u3_reprint(src: str) -> str:
    start_marker = "            # 补打剩余两张：重开批量"
    end_marker = '            queue_final = api("GET", "/api/leaves/queue?month=2026-09")["rows"]'
    i = src.index(start_marker)
    j = src.index(end_marker, i)
    lines = [
        '            # [R11 验证适配] 原脚本误用隐藏 DOM 判断重开并点击隐藏按钮；此处真实点击顶部按钮并重开可见弹窗',
        '            cdp.eval_js("(function(){var bs=Array.from(document.querySelectorAll(\'button\')).filter(function(b){return b.textContent.indexOf(\'批量打印待打假条\')>=0 && b.getBoundingClientRect().width>0;});if(bs.length)bs[0].click();})()")',
        '            for _ in range(20):',
        '                ready_reprint = cdp.eval_js("(function(){var ds=Array.from(document.querySelectorAll(\'.el-dialog\')).filter(function(d){return d.getBoundingClientRect().width>0;});if(!ds.length)return false;var b=Array.from(ds[0].querySelectorAll(\'button\')).find(function(x){return x.textContent.indexOf(\'建立打印批次\')>=0;});return !!(b && !b.disabled);})()")',
        '                if ready_reprint:',
        '                    break',
        '                time.sleep(0.3)',
        '            time.sleep(0.5)',
        '            selected2 = cdp.eval_js("Array.from(document.querySelectorAll(\'.el-dialog\')).filter(function(d){return d.getBoundingClientRect().width>0;}).reduce(function(n,d){return n+d.querySelectorAll(\'.el-table__body .el-checkbox.is-checked\').length;},0)")',
        '            result["p2_reprint_default_selected"] = selected2',
        '            assert selected2 == 2, f"补打默认勾选应为 2 张，实际 {selected2}"',
        '            cdp.eval_js("(function(){var ds=Array.from(document.querySelectorAll(\'.el-dialog\')).filter(function(d){return d.getBoundingClientRect().width>0;});var b=Array.from(ds[0].querySelectorAll(\'button\')).find(function(x){return x.textContent.indexOf(\'建立打印批次\')>=0;});b.click();})()")',
        '            time.sleep(2.0)',
        '            batch_txt = cdp.eval_js("Array.from(document.querySelectorAll(\'.el-dialog\')).filter(function(d){return d.getBoundingClientRect().width>0;}).map(function(d){return d.innerText;}).join(\' \')")',
        '            result["p2_reprint_batch_1page_2notes"] = ("1 页 · 2 张" in batch_txt)',
        '            assert select_radio(cdp, "成功", 0), "补打选成功失败"',
        '            assert click_btn(cdp, "确认打印结果"), "补打确认失败"',
        '            time.sleep(2.5)',
    ]
    return src[:i] + "\n".join(lines) + "\n" + src[j:]
'''


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="yjm-r11-r10replay-"))
    sdir = tmp / "scripts" / "round10"
    shutil.copytree(ROOT / "scripts" / "round10", sdir,
                    ignore=shutil.ignore_patterns("__pycache__"))

    bc_path = sdir / "browser_common.py"
    bc = bc_path.read_text(encoding="utf-8-sig")
    bc = bc.replace('ROOT = Path(__file__).resolve().parents[2]', f'ROOT = Path("{ROOT.as_posix()}")')
    bc = bc.replace('EV = ROOT / "docs" / "round10-evidence"', f'EV = Path("{EV.as_posix()}")')
    bc = re.sub(r'^TMP_ROOT = .*$', f'TMP_ROOT = Path("{Path(tmp / "tmp").as_posix()}")', bc, flags=re.M)
    bc = bc.replace('CHROME, "--headless=new",',
                    'CHROME, "--no-proxy-server", "--host-resolver-rules=MAP ai.yungu.org 127.0.0.1", "--headless=new",')
    bc_path.write_text(bc, encoding="utf-8")

    p_single, p_a0, p_vis = free_port(), free_port(), free_port()
    f = sdir / "verify_a0_and_pdfs.py"
    t = f.read_text(encoding="utf-8-sig").replace("PORT = 8351", f"PORT = {p_a0}")
    for cdp_old in ("9243", "9244"):
        t = re.sub(rf"AsyncCDP\.launch\({cdp_old}\b", f"AsyncCDP.launch({free_port()}", t)
    f.write_text(t, encoding="utf-8")

    f = sdir / "verify_visitors_concurrency_migration.py"
    t = f.read_text(encoding="utf-8-sig").replace("8352", str(p_vis))
    for cdp_old in ("9245", "9246", "9247"):
        t = re.sub(rf"AsyncCDP\.launch\({cdp_old}\b", f"AsyncCDP.launch({free_port()}", t)
    f.write_text(t, encoding="utf-8")

    for name, cdp_old in (("verify_refund_settings.py", "9241"), ("verify_leave_sickness_print.py", "9242")):
        f = sdir / name
        t = f.read_text(encoding="utf-8-sig")
        t = re.sub(rf"AsyncCDP\.launch\({cdp_old}\b", f"AsyncCDP.launch({free_port()}", t)
        f.write_text(t, encoding="utf-8")

    f = sdir / "replay_prior_regressions.py"
    t = f.read_text(encoding="utf-8-sig")
    t = t.replace("def main() -> int:", PATCH_U3_HELPER + "\ndef main() -> int:", 1)
    t = t.replace('"r9-u3-u4-browser"))', '"r9-u3-u4-browser", extra_patch=_patch_u3_reprint))', 1)
    for old in ("8371", "8372", "9271", "9272", "9273", "9281", "9282"):
        t = t.replace(old, str(free_port()))
    f.write_text(t, encoding="utf-8")

    sys.path.insert(0, str(sdir))
    from browser_common import start_uvicorn, stop_proc  # type: ignore

    env_base = {**os.environ, "PYTHONIOENCODING": "utf-8", "YJM_R10_TMP": str(tmp / "tmp")}
    results: list[dict] = []

    def run_file(name: str, extra_env: dict | None = None, timeout: int = 900) -> dict:
        env = dict(env_base)
        if extra_env:
            env.update(extra_env)
        started = time.time()
        p = subprocess.run([str(PY), "-X", "utf8", str(sdir / name)],
                           cwd=str(ROOT), env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        log = EV / f"run-{name}.log"
        log.write_text(f"exit={p.returncode}\n{p.stdout}\nSTDERR:\n{p.stderr}", encoding="utf-8")
        item = {"name": name, "exit": p.returncode, "seconds": round(time.time() - started, 1),
                "tail": (p.stdout + p.stderr)[-600:]}
        results.append(item)
        print(json.dumps({"done": name, "exit": p.returncode, "seconds": item["seconds"]}), flush=True)
        return item

    prior_only = "--prior-only" in sys.argv
    if not prior_only:
        p = start_uvicorn(p_single, tmp / "single" / "main.db", False, tmp / "single" / "visitors")
        try:
            env_both = {"R10_BASE": f"http://127.0.0.1:{p_single}", "R10_DB": str(tmp / "single" / "main.db")}
            run_file("verify_refund_settings.py", env_both)
            run_file("verify_leave_sickness_print.py", env_both)
        finally:
            stop_proc(p)
        run_file("verify_a0_and_pdfs.py")
        run_file("verify_visitors_concurrency_migration.py")

    run_file("replay_prior_regressions.py", timeout=1200)
    if prior_only:
        prev_path = EV / "r10-browser-replays-summary.json"
        prev = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.exists() else {"results": []}
        merged = [r for r in prev.get("results", []) if r["name"] != "replay_prior_regressions.py"] + results
        order = ["verify_refund_settings.py", "verify_leave_sickness_print.py",
                 "verify_a0_and_pdfs.py", "verify_visitors_concurrency_migration.py",
                 "replay_prior_regressions.py"]
        merged.sort(key=lambda r: order.index(r["name"]) if r["name"] in order else 99)
        results[:] = merged

    summary = {
        "evidence_dir": str(EV),
        "all_ok": all(r["exit"] == 0 for r in results),
        "results": results,
    }
    (EV / "r10-browser-replays-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps({"all_ok": summary["all_ok"], "exits": [r["exit"] for r in results]}), flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if summary["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
