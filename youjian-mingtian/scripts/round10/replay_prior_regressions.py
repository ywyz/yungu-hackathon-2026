# -*- coding: utf-8 -*-
"""复放第七/八/九轮有效接口与浏览器脚本（证据重定向到 round10-evidence/prior-replays，不覆盖历史）。

- 旧脚本 Chrome 增加断外网参数（仅允许本机 127.0.0.1，无代理），阻止外部统计请求外发。
- 第九轮 D1 脚本「无访客头 GET /meta 走主库」旧断言按 R10-15 更新为 400，并用只读 SQLite 核对主库名册。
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import EV, ROOT, TMP_ROOT, start_uvicorn, stop_proc

PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
OUT = EV / "prior-replays"
OUT.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def adapt_and_run(src_path: Path, replacements: dict, out_name: str, extra_patch=None) -> dict:
    src = src_path.read_text(encoding="utf-8")
    src = re.sub(r'^BASE = ".*?"', lambda _: f'BASE = "{replacements["base"]}"', src, flags=re.M)
    if "ev_dir" in replacements:
        src = re.sub(r'^EV = .*$', lambda _: 'EV = ' + json.dumps(replacements["ev_dir"]), src, flags=re.M)
    if "cdp_port" in replacements:
        src = re.sub(r'^CDP_PORT = \d+', lambda _: f'CDP_PORT = {replacements["cdp_port"]}', src, flags=re.M)
    if "user_dir" in replacements:
        src = re.sub(r'^USER_DIR = .*$', lambda _: 'USER_DIR = ' + json.dumps(replacements["user_dir"]), src, flags=re.M)
    # Chrome 断外网 + 不走系统代理（避免外部统计脚本实际外发）
    src, n_sub = re.subn(
        r'\[CHROME,\s*"--headless=new",',
        '[CHROME, "--no-proxy-server", "--host-resolver-rules=MAP ai.yungu.org 127.0.0.1", "--headless=new",',
        src,
    )
    if extra_patch:
        src = extra_patch(src)
    tmp_dir = Path(tempfile.mkdtemp(prefix="yjm-r10-prior-src-"))
    script_file = tmp_dir / src_path.name
    script_file.write_text(src, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([str(PY), "-X", "utf8", str(script_file)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=300, env=env)
    (OUT / f"{out_name}.log").write_text(
        f"exit_code={p.returncode}\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}\n", encoding="utf-8")
    return {"script": str(src_path.relative_to(ROOT)), "returncode": p.returncode,
            "chrome_net_guard_injected": n_sub > 0,
            "ok_marker": ("ALL OK" in p.stdout and "HAS FAILURES" not in p.stdout) or p.returncode == 0,
            "tail": (p.stdout + p.stderr)[-700:]}


def main() -> int:
    summary: dict = {"runs": []}
    root = Path(tempfile.mkdtemp(prefix="yjm-r10-prior-"))
    db1 = root / "single" / "main.db"
    p1 = start_uvicorn(8371, db1, False, root / "single" / "visitors")
    try:
        base1 = "http://127.0.0.1:8371"
        ev_r8 = str(OUT / "r8-files")
        Path(ev_r8).mkdir(parents=True, exist_ok=True)
        summary["runs"].append(adapt_and_run(
            ROOT / "scripts/round8/a0_replay.py", {"base": base1, "ev_dir": ev_r8}, "r8-a0-replay"))
        def patch_u1(src: str) -> str:
            src = src.replace('"--window-size=1440,900"', '"--window-size=1440,1400"')
            marker = "            # 点击保存（按钮可用）并捕获实际请求体"
            assert marker in src
            src = src.replace(marker, marker + "\n            cdp.eval_js(\"Array.from(document.querySelectorAll('button')).find(function(e){return e.textContent.indexOf('保存配置')>=0}).scrollIntoView({block:'center'})\")\n            time.sleep(0.4)")
            assert "            put_body = None\n" in src
            return src.replace("            put_body = None\n", "            cdp.drain(0.8)\n            put_body = None\n")

        summary["runs"].append(adapt_and_run(
            ROOT / "scripts/round8/u1_browser_test.py",
            {"base": base1, "ev_dir": ev_r8, "cdp_port": 9271, "user_dir": str(root / "u1-chrome")},
            "r8-u1-browser", patch_u1))
        ev_r9 = str(OUT / "r9-u2-s4-files")
        Path(ev_r9).mkdir(parents=True, exist_ok=True)
        summary["runs"].append(adapt_and_run(
            ROOT / "scripts/round9/u2_s4_sickness_browser.py",
            {"base": base1, "ev_dir": ev_r9, "cdp_port": 9272, "user_dir": str(root / "u2-chrome")},
            "r9-u2-s4-browser"))
        ev_r9b = str(OUT / "r9-u3-u4-files")
        Path(ev_r9b).mkdir(parents=True, exist_ok=True)
        summary["runs"].append(adapt_and_run(
            ROOT / "scripts/round9/u3_u4_p_browser.py",
            {"base": base1, "ev_dir": ev_r9b, "cdp_port": 9273, "user_dir": str(root / "u3-chrome")},
            "r9-u3-u4-browser"))
    finally:
        stop_proc(p1)

    # D1 访客浏览器脚本在访客模式实例上运行
    db2 = root / "visitor-main" / "main.db"
    vis2 = root / "visitor-main" / "visitors"
    p2 = start_uvicorn(8372, db2, True, vis2)
    try:
        base2 = "http://127.0.0.1:8372"

        def patch_d1(src: str) -> str:
            old = '''    no_vid = api("GET", "/api/meta")
    result["main_visitor_mode"] = no_vid.get("visitor_mode") is True
    main_children = {c["code"]: c["name"] for c in api("GET", "/api/children")["rows"]}
    result["main_db_initial"] = main_children == a_children'''
            new = f'''    import urllib.error, sqlite3
    try:
        no_vid = api("GET", "/api/meta")
        result["no_header_http"] = 200
    except urllib.error.HTTPError as e:
        result["no_header_http"] = e.code
    result["main_visitor_mode"] = result["no_header_http"] == 400
    con = sqlite3.connect(r"{db2}")
    main_children = dict(con.execute("SELECT code, name FROM children").fetchall())
    con.close()
    result["main_db_initial"] = main_children == a_children'''
            assert old in src, "D1 old block not found"
            src = src.replace(old, new)
            src = src.replace("CDP_A, CDP_B = 9245, 9246", "CDP_A, CDP_B = 9281, 9282")
            src = re.sub(r'^USER_DIR_A = .*$', lambda _: 'USER_DIR_A = ' + json.dumps(str(root / "d1-a")), src, flags=re.M)
            src = re.sub(r'^USER_DIR_B = .*$', lambda _: 'USER_DIR_B = ' + json.dumps(str(root / "d1-b")), src, flags=re.M)
            return src

        ev_d1 = str(OUT / "r9-d1-files")
        Path(ev_d1).mkdir(parents=True, exist_ok=True)
        summary["runs"].append(adapt_and_run(
            ROOT / "scripts/round9/d1_visitor_browser.py",
            {"base": base2, "ev_dir": ev_d1}, "r9-d1-browser", patch_d1))
    finally:
        stop_proc(p2)

    # Codex 第九轮复审 replay.py 与 responses.cjs 原脚本复跑，记录修后输出
    py_replay = subprocess.run([str(PY), "-X", "utf8", "-B", str(ROOT.parent / "docs/reaudit-069e374/replay.py")],
                               capture_output=True, text=True, encoding="utf-8", timeout=180)
    (EV / "codex-replay-after-fix.json").write_text(py_replay.stdout, encoding="utf-8")
    node_resp = subprocess.run(["node", str(ROOT.parent / "docs/reaudit-069e374/responses.cjs")],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
    (EV / "codex-responses-after-fix.json").write_text(node_resp.stdout, encoding="utf-8")
    summary["codex_scripts"] = {"replay_exit": py_replay.returncode, "responses_exit": node_resp.returncode}
    summary["all_ok"] = all(r["returncode"] == 0 for r in summary["runs"]) and py_replay.returncode == 0 and node_resp.returncode == 0
    (EV / "prior-regressions-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": summary["all_ok"], "runs": [(r["script"], r["returncode"]) for r in summary["runs"]]}, ensure_ascii=False))
    return 0 if summary["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
