# -*- coding: utf-8 -*-
"""复跑原第十四轮 Chrome 回归：断言原样复用，证据输出重定向至 R15 证据目录。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "scripts" / "round14"))

import verify_round14_browser as r14  # noqa: E402

r14.EV = APP / "docs" / "round15-evidence" / "r14-browser"

if __name__ == "__main__":
    raise SystemExit(asyncio.run(r14.main_async()))
