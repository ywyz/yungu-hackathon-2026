"""统计 Chrome 生成的 PDF 页数（无第三方依赖）。"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def count_pages(path: str) -> int:
    data = Path(path).read_bytes()
    # 方式一：/Count N（/Pages 字典）
    counts = [int(m.group(1)) for m in re.finditer(rb"/Type\s*/Pages[^>]*?/Count\s+(\d+)", data, re.S)]
    if counts:
        return max(counts)
    counts = [int(m.group(1)) for m in re.finditer(rb"/Count\s+(\d+)", data)]
    if counts:
        return max(counts)
    # 方式二：/Type /Page 对象个数
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
    return pages


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(f"{p}: {count_pages(p)} pages")
