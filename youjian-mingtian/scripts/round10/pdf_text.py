# -*- coding: utf-8 -*-
"""无第三方依赖解析 Chrome 生成 PDF 的逐页文本（ToUnicode CMap 解码），并统计页数/页面尺寸。"""
from __future__ import annotations

import re
import zlib
from pathlib import Path


def _parse_objects(data: bytes):
    objs: dict[int, bytes] = {}
    streams: dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj\b", data):
        num = int(m.group(1))
        start = m.end()
        end = data.find(b"endobj", start)
        if end < 0:
            continue
        body = data[start:end]
        sm = re.search(rb"stream\r?\n", body)
        if sm and b"/FlateDecode" in body[:sm.start()]:
            raw = body[sm.end():]
            try:
                streams[num] = zlib.decompress(raw)
            except zlib.error:
                try:
                    streams[num] = zlib.decompressobj().decompress(raw)
                except Exception:
                    pass
        objs[num] = body
    return objs, streams


def _decode_utf16(hexs: bytes) -> str:
    raw = bytes.fromhex(hexs.decode("ascii"))
    try:
        return raw.decode("utf-16-be")
    except UnicodeDecodeError:
        return ""


def _parse_cmap(stream: bytes) -> dict[int, str]:
    mapping: dict[int, str] = {}
    # bfchar
    for block in re.finditer(rb"beginbfchar(.*?)endbfchar", stream, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block.group(1)):
            mapping[int(a, 16)] = _decode_utf16(b)
    # bfrange（<dst> 或 [<d1> <d2> ...]）
    for block in re.finditer(rb"beginbfrange(.*?)endbfrange", stream, re.S):
        for m in re.finditer(
                rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]+>)",
                block.group(1), re.S):
            lo, hi = int(m.group(1), 16), int(m.group(2), 16)
            dst = m.group(3)
            if dst.startswith(b"["):
                items = re.findall(rb"<([0-9A-Fa-f]+)>", dst)
                for i, h in enumerate(items[:hi - lo + 1]):
                    mapping[lo + i] = _decode_utf16(h)
            else:
                base_hex = dst[1:-1]
                base = int(base_hex, 16)
                width = len(base_hex)
                for i in range(hi - lo + 1):
                    mapping[lo + i] = _decode_utf16(f"{base + i:0{width}x}".encode("ascii"))
    return mapping


def _resolve_ref(body: bytes, key: bytes):
    m = re.search(rb"/" + key + rb"\s+(\d+)\s+0\s+R", body)
    return int(m.group(1)) if m else None


def extract_pages(path: str) -> list[str]:
    data = Path(path).read_bytes()
    objs, streams = _parse_objects(data)
    page_ids = []
    for num, body in objs.items():
        if re.search(rb"/Type\s*/Page\b", body):
            page_ids.append(num)
    # 按 Pages /Kids 顺序排列（找不到时按对象号）
    kids_match = None
    for body in objs.values():
        if re.search(rb"/Type\s*/Pages\b", body):
            kids_match = re.search(rb"/Kids\s*\[(.*?)\]", body, re.S)
            if kids_match:
                break
    if kids_match:
        ordered = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", kids_match.group(1))]
        page_ids = [p for p in ordered if p in page_ids] or sorted(page_ids)
    else:
        page_ids.sort()

    font_cmaps: dict[int, dict[int, str]] = {}
    for num, body in objs.items():
        if b"/ToUnicode" in body:
            tref = _resolve_ref(body, b"ToUnicode")
            if tref in streams:
                font_cmaps[num] = _parse_cmap(streams[tref])

    out: list[str] = []
    for pid in page_ids:
        pbody = objs[pid]
        res_ref = _resolve_ref(pbody, b"Resources")
        res = objs.get(res_ref, b"") if res_ref else pbody
        if not res and b"/Font" not in pbody:
            # Resources 内联但引用嵌套：直接在 page body 中找 Font 字典
            res = pbody
        font_map: dict[str, dict[int, str]] = {}
        fm = re.search(rb"/Font\s*<<(.*?)>>", res, re.S) or re.search(rb"/Font\s*<<(.*?)>>", pbody, re.S)
        if fm:
            for tag, fref in re.findall(rb"/([A-Za-z0-9_.+-]+)\s+(\d+)\s+0\s+R", fm.group(1)):
                font_map[tag.decode()] = font_cmaps.get(int(fref), {})
        # 内容流
        content = b""
        cm = re.search(rb"/Contents\s*(\[(?:\s*\d+\s+0\s+R\s*)+\]|\d+\s+0\s+R)", pbody)
        if cm:
            refs = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", cm.group(1))]
            content = b"\n".join(streams.get(r, b"") for r in refs)
        cur_font: dict[int, str] | None = None
        parts: list[str] = []
        token_re = re.compile(rb"/([A-Za-z0-9_.+-]+)\s+[\d.]+\s+Tf|<([0-9A-Fa-f]+)>")
        for m in token_re.finditer(content):
            if m.group(1):
                cur_font = font_map.get(m.group(1).decode(), {})
            else:
                h = m.group(2).decode()
                max_code = max(cur_font.keys(), default=255)
                step = 4 if max_code > 0xFF and len(h) % 4 == 0 else 2
                chars = []
                for i in range(0, len(h), step):
                    code = int(h[i:i + step], 16)
                    if cur_font and code in cur_font:
                        chars.append(cur_font[code])
                parts.append("".join(chars))
        out.append("".join(parts))
    return out


def count_pages(path: str) -> int:
    return len(extract_pages(path))


def media_boxes(path: str) -> list[list[float]]:
    data = Path(path).read_bytes()
    return [[float(x) for x in m.groups()] for m in re.finditer(
        rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)]


if __name__ == "__main__":
    import json
    import sys
    for p in sys.argv[1:]:
        pages = extract_pages(p)
        print(json.dumps({"file": p, "pages": len(pages), "page_texts": pages}, ensure_ascii=False, indent=2))
