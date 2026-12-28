# -*- coding: utf-8 -*-
"""第十轮一键可重复验证编排（不提交、不推送、不触碰默认 classroom.db、不使用外部统计）。

用法（在仓库任意目录运行）：
  backend/.venv/Scripts/python.exe -X utf8 scripts/round10/run_all.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import EV, ROOT, start_uvicorn, stop_proc

PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
BACKEND = ROOT / "backend"
SCRIPTS = Path(__file__).resolve().parent


def run_script(name: str, extra_env: dict | None = None, timeout: int = 900) -> dict:
    import os
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    log = EV / f"run-{name}.log"
    p = subprocess.run([str(PY), "-X", "utf8", str(SCRIPTS / name)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, env=env)
    log.write_text(f"exit={p.returncode}\n{p.stdout}\n{p.stderr}", encoding="utf-8")
    return {"name": name, "exit": p.returncode, "tail": p.stdout[-400:]}


def main() -> int:
    results: list[dict] = []
    # 1. 全量 pytest（保留警告计数）
    pt = subprocess.run([str(PY), "-X", "utf8", "-m", "pytest", "-p", "no:cacheprovider", "--tb=short"],
                        cwd=str(BACKEND), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    (EV / "pytest-final.txt").write_text(pt.stdout + pt.stderr, encoding="utf-8")
    results.append({"name": "pytest", "exit": pt.returncode, "tail": pt.stdout[-300:]})

    # 2. typecheck/build 与 dist 一致性
    results.append(run_script("final_build_and_env.py"))

    # 3. 单人隔离服务上的两组浏览器实测（脚本内部自行 reset 数据）
    root = Path(tempfile.mkdtemp(prefix="yjm-r10-runall-"))
    p = start_uvicorn(8341, root / "single" / "main.db", False, root / "single" / "visitors")
    try:
        env_both = {"R10_BASE": "http://127.0.0.1:8341", "R10_DB": str(root / "single" / "main.db")}
        results.append(run_script("verify_refund_settings.py", env_both))
        results.append(run_script("verify_leave_sickness_print.py", env_both))
    finally:
        stop_proc(p)

    # 4. A0/跨月/重启/PDF（自带 8351）与多人/并发/迁移（自带 8352）
    results.append(run_script("verify_a0_and_pdfs.py"))
    results.append(run_script("verify_visitors_concurrency_migration.py"))

    # 5. 第七、八、九轮历史脚本与 Codex 脚本复放
    results.append(run_script("replay_prior_regressions.py"))

    summary = {"results": results, "all_ok": all(r["exit"] == 0 for r in results)}
    (EV / "run-all-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
