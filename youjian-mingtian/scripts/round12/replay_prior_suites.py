# -*- coding: utf-8 -*-
"""第十二轮历史验收套件隔离复跑器。

复用第十、十一轮及 Codex 复审脚本原逻辑，在临时副本中把证据路径重定向到
docs/round12-evidence/，绝不覆盖 round10-evidence 或 round11-evidence 的既有证据。
子命令：
  r10-chrome   第十轮前四组 Chrome 验收（不含 prior 子脚本）
  r10-prior    历史回归脚本（A0、U1、S4、D1、U3/U4 与 Codex 第九轮脚本），并合并汇总 JSON
  r11-browser  第十一轮 12 组 Chrome 浏览器专项检查
  r11-extra    第十一轮补充实测（真实 HTTP 财务并发、start.bat 前置迁移模块、Codex browser.py）
  delivery     前端 dist 交付完整性（二次独立构建哈希一致 + 干净临时物理包 Chrome 全懒加载路由）
  codex-r10    Codex 第十轮四份观察脚本（startup/finance/operations/browser）
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT.parent
PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
EV = ROOT / "docs" / "round12-evidence"


def _run_patched_source(src: str, filename: str, extra_args: list[str] | None = None,
                        timeout: int = 580, log_name: str = "") -> subprocess.CompletedProcess:
    tmp = Path(tempfile.mkdtemp(prefix="yjm-r12-replay-runner-"))
    sp = tmp / filename
    sp.write_text(src, encoding="utf-8")
    p = subprocess.run(
        [str(PY), "-B", "-X", "utf8", str(sp), *(extra_args or [])],
        cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout,
    )
    out = f"exit={p.returncode}\nCMD={filename} {' '.join(extra_args or [])}\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}\n"
    (EV / (log_name or f"{filename}.run.log")).write_text(out, encoding="utf-8")
    print(out[-2500:], flush=True)
    return p


def _load_r11(name: str) -> str:
    import re
    src = (ROOT / "scripts" / "round11" / name).read_text(encoding="utf-8-sig")
    src = re.sub(
        r"^ROOT = Path\(__file__\)\.resolve\(\)\.parents\[2\]$",
        lambda _: f"ROOT = Path({ROOT.as_posix()!r})",
        src,
        flags=re.M,
    )
    return src


def step_r10_chrome() -> int:
    src = _load_r11("run_r10_browser_replays.py").replace('"round11-evidence"', '"round12-evidence"')
    # 拆分到 r10-prior 步骤执行并合并，避免单次子进程超时
    src = src.replace('run_file("replay_prior_regressions.py", timeout=1200)', "pass  # deferred to r10-prior")
    p = _run_patched_source(src, "run_r10_browser_replays_r12.py", timeout=580, log_name="r10-chrome-runner.log")
    return p.returncode


def step_r10_prior() -> int:
    src = _load_r11("run_r10_browser_replays.py").replace('"round11-evidence"', '"round12-evidence"')
    p = _run_patched_source(src, "run_r10_browser_replays_r12.py", extra_args=["--prior-only"],
                            timeout=580, log_name="r10-prior-runner.log")
    return p.returncode


def step_r11_browser() -> int:
    src = _load_r11("verify_round11_browser.py").replace('"round11-evidence"', '"round12-evidence"')
    # 放在 r11-browser 子目录，避免 PNG/PDF 与 r12 根目录混淆
    src = src.replace('EV = ROOT / "docs" / "round12-evidence"', 'EV = ROOT / "docs" / "round12-evidence" / "r11-browser"')
    p = _run_patched_source(src, "verify_round11_browser_r12.py", timeout=580, log_name="r11-browser-runner.log")
    summary = EV / "r11-browser" / "round11-browser-checks.json"
    if summary.exists():
        d = json.loads(summary.read_text(encoding="utf-8"))
        print("R11_BROWSER_SUMMARY", json.dumps({"all_ok": d.get("all_ok"), "count": len(d.get("checks", {}))}), flush=True)
    return p.returncode


def step_r11_extra() -> int:
    src = _load_r11("replay_extra_r11.py").replace('"round11-evidence"', '"round12-evidence"')
    src = src.replace("extra-r11-verifications.json", "extra-r12-verifications.json")
    src = src.replace('"browser-after.txt"', '"r10-browser-after-extra.txt"')
    p = _run_patched_source(src, "replay_extra_r11_r12.py", timeout=580, log_name="r11-extra-runner.log")
    return p.returncode


def step_delivery() -> int:
    src = _load_r11("check_delivery_integrity.py").replace('"round11-evidence"', '"round12-evidence"')
    src = src.replace("r11-10-clean-package-home.png", "r12-delivery-clean-package-home.png")
    src = src.replace("yjm-r11-buildcheck-", "yjm-r12-buildcheck-")
    p = _run_patched_source(src, "check_delivery_integrity_r12.py", timeout=580, log_name="delivery-runner.log")
    return p.returncode


def step_codex_r10() -> int:
    out_dir = EV / "codex-replays"
    out_dir.mkdir(parents=True, exist_ok=True)
    codes = []
    for name in ("startup.py", "finance.py", "operations.py", "browser.py"):
        sp = REPO / "docs" / "reaudit-round10" / name
        p = subprocess.run([str(PY), "-B", "-X", "utf8", str(sp)], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=400)
        (out_dir / f"r10-{name[:-3]}-after.txt").write_text(
            f"exit={p.returncode}\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}\n", encoding="utf-8")
        codes.append(p.returncode)
        print(f"codex r10 {name} exit={p.returncode}", flush=True)
    print("CODEX_R10_EXITS", codes, flush=True)
    return 0 if all(c == 0 for c in codes) else 1


def main() -> int:
    EV.mkdir(parents=True, exist_ok=True)
    steps = {
        "r10-chrome": step_r10_chrome,
        "r10-prior": step_r10_prior,
        "r11-browser": step_r11_browser,
        "r11-extra": step_r11_extra,
        "delivery": step_delivery,
        "codex-r10": step_codex_r10,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        print("usage: replay_prior_suites.py <" + "|".join(steps) + ">", file=sys.stderr)
        return 2
    return steps[sys.argv[1]]()


if __name__ == "__main__":
    raise SystemExit(main())
