# -*- coding: utf-8 -*-
"""复跑原第十三轮 Chrome 回归：断言原样复用，证据输出重定向至 R15 证据目录。"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "scripts" / "round13"))

import verify_round13_browser as r13  # noqa: E402

r13.EV = APP / "docs" / "round15-evidence" / "r13-browser"

if __name__ == "__main__":
    raise SystemExit(r13.main())
