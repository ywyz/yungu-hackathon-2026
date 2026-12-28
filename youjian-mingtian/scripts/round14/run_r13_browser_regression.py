# -*- coding: utf-8 -*-
"""复跑原第十三轮 Chrome 浏览器回归：脚本与断言原样复用，仅把证据输出重定向到 R14 证据目录。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "round13"))

import verify_round13_browser as r13  # noqa: E402

r13.EV = ROOT / "docs" / "round14-evidence" / "r13-browser"

if __name__ == "__main__":
    raise SystemExit(r13.main())
