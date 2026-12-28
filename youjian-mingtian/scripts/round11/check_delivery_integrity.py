# -*- coding: utf-8 -*-
"""R11-10 前端构建产物交付完整性检查（不 git add、不 commit、不 push、不改 .gitignore、不改部署架构）。

1. 按现有项目交付口径盘点：Git 已跟踪 + 未忽略新增且磁盘仍存在文件 vs dist 物理文件；
2. 验证两次独立构建逐字节一致（SHA-256）；
3. 把干净临时交付包（仅 backend 源码/迁移、fixtures、物理 dist 清单文件）放到全新临时目录，
   启动真实 uvicorn，用真实 Chrome 访问首页与全部懒加载路由，核对入口 JS、CSS、所有资产 200 与无 JS 异常。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT.parent
BACKEND = ROOT / "backend"
DIST = ROOT / "frontend" / "dist"
DEFAULT_DB = BACKEND / "data" / "classroom.db"
EV = ROOT / "docs" / "round11-evidence"
EV.mkdir(parents=True, exist_ok=True)
PY = BACKEND / ".venv" / "Scripts" / "python.exe"

sys.path.insert(0, str(ROOT / "scripts" / "round10"))
import browser_common as bc  # noqa: E402
from browser_common import AsyncCDP, stop_proc, wait_http  # noqa: E402

bc.EV = EV


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dist_manifest(root: Path) -> dict[str, dict]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = {"sha256": sha256(p), "size": p.stat().st_size}
    return out


def git_lines(args: list[str]) -> list[str]:
    p = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return [x for x in p.stdout.splitlines() if x]


def main() -> int:
    default_db_before = (DEFAULT_DB.stat().st_size, DEFAULT_DB.stat().st_mtime_ns) if DEFAULT_DB.exists() else None
    manifest = dist_manifest(DIST)
    gitignore_diff = git_lines(["diff", "--", ".gitignore"])
    gitignore_text = (REPO / ".gitignore").read_text(encoding="utf-8", errors="replace")

    tracked_dist = set(git_lines(["ls-files", "--", "youjian-mingtian/frontend/dist"]))
    untracked_nonignored_dist = set(git_lines(["ls-files", "--others", "--exclude-standard", "--", "youjian-mingtian/frontend/dist"]))
    # Codex 口径：已跟踪 + 未忽略新增，排除磁盘已删除文件，映射回 dist 相对路径
    prefix = "youjian-mingtian/frontend/dist/"
    git_visible = {
        rel[len(prefix):] for rel in (tracked_dist | untracked_nonignored_dist)
        if rel.startswith(prefix) and (REPO / rel).is_file()
    }
    missing_in_git_view = sorted(set(manifest) - git_visible)
    ignored_js = git_lines(["ls-files", "--others", "--ignored", "--exclude-standard", "--", "youjian-mingtian/frontend/dist"])
    ignored_js_rel = sorted(x[len(prefix):] for x in ignored_js if x.endswith(".js"))

    # 模块图可达性：从 index.html 的入口 script / CSS 出发，递归扫描文本中出现的其它 dist 文件名
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    entry_scripts = re.findall(r'<script[^>]+src="([^"]+)"', index_html)
    css_links = re.findall(r'<link[^>]+href="([^"]+\.css)"', index_html)
    by_basename = {Path(rel).name: rel for rel in manifest}
    queue = [x.removeprefix("/") for x in [*entry_scripts, *css_links]]
    queue = [q if q.startswith("assets/") else f"assets/{Path(q).name}" for q in queue]
    reachable: set[str] = {"index.html"}  # 入口 HTML 自身 + 从入口 script/CSS 出发可达的全部资产
    while queue:
        rel = queue.pop(0)
        if rel in reachable or rel not in manifest:
            continue
        reachable.add(rel)
        content = (DIST / rel).read_text(encoding="utf-8", errors="ignore")
        for base_name, target_rel in by_basename.items():
            if base_name in content and target_rel not in reachable:
                queue.append(target_rel)

    # 独立目录重新构建比对一致性
    build_tmp = Path(tempfile.mkdtemp(prefix="yjm-r11-buildcheck-"))
    alt_dist = build_tmp / "dist"
    npm_build = subprocess.run(
        ["npm.cmd", "run", "build", "--", "--outDir", str(alt_dist)],
        cwd=str(ROOT / "frontend"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    alt_manifest = dist_manifest(alt_dist) if alt_dist.exists() else {}
    build_identical = (npm_build.returncode == 0 and alt_manifest == manifest)

    # 干净临时目录物理交付包：不带默认库、不带旧删改残留，仅携带显式 dist 清单
    pkg = build_tmp / "package" / "youjian-mingtian"
    shutil.copytree(BACKEND / "app", pkg / "backend" / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(BACKEND / "migrations", pkg / "backend" / "migrations", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(BACKEND / "alembic.ini", pkg / "backend" / "alembic.ini")
    (pkg / "fixtures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "fixtures" / "demo.json", pkg / "fixtures" / "demo.json")
    for rel in manifest:
        dst = pkg / "frontend" / "dist" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DIST / rel, dst)

    port = free_port()
    db_file = build_tmp / "runtime" / "clean.db"
    env = {
        **dict(__import__("os").environ),
        "YJM_DB_PATH": str(db_file),
        "YJM_VISITOR_MODE": "0",
        "YJM_VISITOR_DB_DIR": str(build_tmp / "runtime" / "visitors"),
        "PYTHONUTF8": "1",
    }
    uvicorn_log = EV / "delivery-uvicorn.log"
    uv_log_fh = open(uvicorn_log, "wb")
    proc = subprocess.Popen(
        [str(PY), "-m", "uvicorn", "app.main:app", "--app-dir", str(pkg / "backend"),
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(pkg / "backend"), env=env, stdout=uv_log_fh, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    asset_checks: dict[str, dict] = {}
    routes_checked: list[dict] = []
    browser_evidence: dict = {}
    cdp = None
    try:
        wait_http(base + "/api/health", timeout=40)
        # 全部 16 个交付文件经 HTTP 拉取校验状态码与哈希一致
        for rel, meta in manifest.items():
            with urllib.request.urlopen(f"{base}/{rel}", timeout=10) as resp:
                body = resp.read()
            asset_checks[rel] = {
                "status": 200, "sha256_match": hashlib.sha256(body).hexdigest() == meta["sha256"],
                "size": len(body),
            }
        # index.html 直接访问
        with urllib.request.urlopen(base + "/", timeout=10) as resp:
            index_status, index_body = resp.status, resp.read().decode("utf-8")

        import asyncio

        async def browser_verify():
            nonlocal cdp
            cdp = await AsyncCDP.launch(
                free_port(), build_tmp / "chrome-profile",
                extra_flags=["--no-proxy-server", "--host-resolver-rules=MAP ai.yungu.org 127.0.0.1"],
            )
            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source":
                "window.__r11Errors=[];window.addEventListener('error',e=>window.__r11Errors.push(String(e.message||e)));"
                "window.addEventListener('unhandledrejection',e=>window.__r11Errors.push(String(e.reason)));"
            })
            bad_assets: list = []
            status_by_url: dict[str, int] = {}

            async def on_resp(params):
                u = params.get("response", {}).get("url", "")
                st = params.get("response", {}).get("status", 0)
                status_by_url[u] = st
                if "/assets/" in u and st >= 400:
                    bad_assets.append((u, st))

            cdp.on("Network.responseReceived", on_resp)
            await cdp.goto(base + "/#/home", 2.5)
            home_text = await cdp.eval("document.querySelector('#app')?.innerText || ''")
            home_shot = await cdp.shot("r11-10-clean-package-home.png")
            await cdp.eval("window.__r11Errors = []")
            for route in ("/home", "/roster", "/attendance", "/leave", "/sickness", "/refund", "/tables", "/settings",
                          "/print/notes?month=2026-09", "/print/11?date_from=2026-09-25&date_to=2026-09-25"):
                await cdp.hash_to("#" + route, 1.8)
                info = await cdp.eval(
                    "(()=>({text:(document.querySelector('#app')||document.body).innerText.length,"
                    "layer_text:(document.querySelector('#yjm-print-layer')||{innerText:''}).innerText.length,"
                    "standalone:document.body.classList.contains('yjm-print-standalone'),"
                    "pages:document.querySelectorAll('#yjm-print-layer .a4-page, #yjm-print-layer .table-print-page').length,"
                    "errors:window.__r11Errors.slice()}))()"
                )
                is_print = route.startswith("/print/")
                ok_route = (info["pages"] > 0 and info["layer_text"] > 20) if is_print else (info["text"] > 20)
                routes_checked.append({"route": route, **info, "ok": ok_route and len(info["errors"]) == 0})
            js_errors = await cdp.eval("window.__r11Errors")
            # 已加载过的 assets 请求状态统计
            asset_200s = [u for u, st in status_by_url.items() if "/assets/" in u and st == 200]
            res = {
                "index_status": index_status,
                "index_has_entry": entry_scripts[0] in index_body,
                "home_renders": "幼见明天" in home_text or "班务首页" in home_text or len(home_text) > 50,
                "home_shot": Path(home_shot).name,
                "bad_asset_status": bad_assets,
                "browser_asset_200_count": len(asset_200s),
                "js_errors": js_errors,
            }
            await cdp.close()
            cdp = None
            return res

        try:
            browser_evidence = asyncio.run(browser_verify())
        except Exception as exc:
            import traceback
            browser_evidence = {"exception": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1500:]}
    finally:
        if cdp is not None:
            import asyncio
            asyncio.run(cdp.close())
        stop_proc(proc)
        uv_log_fh.close()

    default_db_after = (DEFAULT_DB.stat().st_size, DEFAULT_DB.stat().st_mtime_ns) if DEFAULT_DB.exists() else None

    all_assets_ok = len(asset_checks) == len(manifest) and all(v["status"] == 200 and v["sha256_match"] for v in asset_checks.values())
    result = {
        "dist_file_count": len(manifest),
        "dist_js_count": sum(1 for k in manifest if k.endswith(".js")),
        "dist_css_count": sum(1 for k in manifest if k.endswith(".css")),
        "dist_html_count": sum(1 for k in manifest if k.endswith(".html")),
        "entry_scripts": entry_scripts,
        "css_links": css_links,
        "gitignore_diff_empty": not gitignore_diff,
        "gitignore_still_ignores_dist": "**/frontend/dist/" in gitignore_text,
        "git_visible_count": len(git_visible),
        "missing_in_git_file_list": missing_in_git_view,
        "ignored_new_js_on_disk": ignored_js_rel,
        "reachable_from_entry": sorted(reachable),
        "reachable_covers_all_dist": reachable == set(manifest),
        "independent_build_identical": build_identical,
        "npm_build_returncode": npm_build.returncode,
        "required_physical_package_files": manifest,
        "clean_temp_http_index_status": browser_evidence.get("index_status"),
        "clean_temp_all_assets_http200_and_sha_match": all_assets_ok,
        "asset_checks": asset_checks,
        "browser_clean_package": browser_evidence,
        "lazy_routes_checked": routes_checked,
        "all_lazy_routes_ok": bool(routes_checked) and all(r["ok"] for r in routes_checked),
        "default_db_untouched": default_db_before == default_db_after,
        "delivery_method": "按现有物理包交付方式，frontend/dist 目录下全部 16 个文件（index.html + CSS + 入口 JS + 全部懒加载/共享 JS chunk）必须随包一并提供；仅按 git ls-files 清单复制会漏掉被 .gitignore 忽略的新哈希 JS。",
    }
    result["all_ok"] = all([
        result["gitignore_diff_empty"], result["gitignore_still_ignores_dist"],
        result["independent_build_identical"], result["clean_temp_all_assets_http200_and_sha_match"],
        result["clean_temp_http_index_status"] == 200,
        result["browser_clean_package"].get("home_renders", False),
        not result["browser_clean_package"].get("bad_asset_status"),
        not result["browser_clean_package"].get("js_errors"),
        result["all_lazy_routes_ok"], result["default_db_untouched"],
    ])
    (EV / "delivery-integrity.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "all_ok": result["all_ok"], "dist_count": len(manifest),
        "git_visible": len(git_visible), "missing_in_git": len(missing_in_git_view),
        "build_identical": build_identical, "all_lazy_ok": result["all_lazy_routes_ok"],
        "assets_ok": all_assets_ok, "default_db_untouched": result["default_db_untouched"],
    }, ensure_ascii=False), flush=True)
    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
