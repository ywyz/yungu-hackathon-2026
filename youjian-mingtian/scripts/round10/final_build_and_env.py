# -*- coding: utf-8 -*-
"""最终 npm typecheck / build / 独立目录重建哈希一致性、版本与仓库 DB 未触碰证据。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_common import EV, ROOT

FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"
PY = BACKEND / ".venv" / "Scripts" / "python.exe"


def run_npm(args: list[str]):
    p = subprocess.run(["npm.cmd", *args], cwd=str(FRONTEND),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def hashes(p: Path):
    return {f.relative_to(p).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(p.rglob("*")) if f.is_file()}


def main() -> int:
    tc_code, tc_log = run_npm(["run", "typecheck"])
    b_code, b_log = run_npm(["run", "build"])
    tmp_dist = Path(tempfile.mkdtemp(prefix="yjm-r10-dist-check-")) / "dist"
    b2_code, b2_log = run_npm(["run", "build", "--", "--outDir", str(tmp_dist)])
    (EV / "npm-typecheck.log").write_text(tc_log, encoding="utf-8")
    (EV / "npm-build.log").write_text(b_log, encoding="utf-8")

    from alembic.script import ScriptDirectory
    heads = ScriptDirectory(str(BACKEND / "migrations")).get_heads()
    default_db = BACKEND / "data" / "classroom.db"
    st = default_db.stat()
    h1, h2 = hashes(FRONTEND / "dist"), hashes(tmp_dist)
    pkg = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    vue_ver = json.loads((FRONTEND / "node_modules/vue/package.json").read_text(encoding="utf-8"))["version"]
    vite_ver = json.loads((FRONTEND / "node_modules/vite/package.json").read_text(encoding="utf-8"))["version"]
    import importlib.metadata as imd
    deps = {k: imd.version(k) for k in ("fastapi", "SQLAlchemy", "alembic", "pydantic", "pytest", "uvicorn")}
    git_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    git_branch = subprocess.run(["git", "branch", "--show-current"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()

    res = {
        "git_branch": git_branch, "git_head": git_head,
        "python": sys.version, "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
        "vue": vue_ver, "vite": vite_ver, "fastapi": deps.get("fastapi"), "sqlalchemy": deps.get("SQLAlchemy"),
        "alembic": deps.get("alembic"), "pydantic": deps.get("pydantic"), "pytest": deps.get("pytest"),
        "alembic_script_heads": heads,
        "typecheck_exit": tc_code, "build_exit": b_code, "second_build_exit": b2_code,
        "dist_file_count": len(h1), "temp_dist_file_count": len(h2),
        "dist_filenames_equal": set(h1) == set(h2), "dist_hashes_equal": h1 == h2,
        "dist_sha256": h1,
        "default_classroom_db": {"size": st.st_size, "mtime": st.st_mtime},
        "package_deps": pkg.get("dependencies", {}),
    }
    res["all_ok"] = (tc_code == 0 and b_code == 0 and b2_code == 0 and h1 == h2 and h1 and heads == ["0008"])
    (EV / "build-env-and-dist-consistency.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": res["all_ok"], "typecheck": tc_code, "build": b_code, "files": len(h1), "heads": heads}, ensure_ascii=False))
    return 0 if res["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
