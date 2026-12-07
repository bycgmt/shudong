#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ugnote_lib.py —— .ugnote 生成核心库（无第三方依赖）

被 md2ugnote.py（命令行工具）和 app.py（网页服务）共同调用。

实测格式：
    [0..5]   "UGNOTE"
    [6..7]   版本 uint16 大端 = 1
    [8..11]  头部长度 uint32 大端 = 16
    [12..15] 保留 = 0
    [16.. ]  ZIP(deflate)：manifest.json + document.json + assets/images/*
    checksum = sha256(document.json 原始字节)
"""

import os
import io
import re
import json
import time
import shutil
import zipfile
import hashlib
import mimetypes
from pathlib import Path

MAGIC = b"UGNOTE"
HEADER_LEN = 16


# ---------------------------------------------------------------- 工具

def now_ms() -> int:
    return int(time.time() * 1000)


def gen_id(prefix: str) -> str:
    return prefix + "_" + hashlib.sha256(os.urandom(16)).hexdigest()[:16]


def compact(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- 行内解析

INLINE_RE = re.compile(
    r"(`[^`]+`)"
    r"|(!\[[^\]]*\]\([^)]*\))"
    r"|(\[[^\]]+\]\([^)]+\))"
    r"|(\*\*[^*]+\*\*)"
    r"|(__[^_]+__)"
    r"|(\*[^*]+\*)"
    r"|(_[^_]+_)"
    r"|(~~[^~]+~~)"
)


def parse_inline(text: str):
    nodes = []
    pos = 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            nodes.append({"type": "text", "text": text[pos:m.start()]})
        tok = m.group(0)
        if tok.startswith("`") and tok.endswith("`"):
            nodes.append({"type": "text", "text": tok[1:-1], "marks": [{"type": "code"}]})
        elif tok.startswith("!["):
            mm = re.match(r"!\[([^\]]*)\]\(([^)]*)\)", tok)
            nodes.append({"type": "text", "text": mm.group(1)})
        elif tok.startswith("["):
            mm = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok)
            nodes.append({"type": "text", "text": mm.group(1),
                          "marks": [{"type": "link", "attrs": {"href": mm.group(2)}}]})
        elif tok.startswith("**") or tok.startswith("__"):
            nodes.append({"type": "text", "text": tok[2:-2], "marks": [{"type": "bold"}]})
        elif tok.startswith("~~"):
            nodes.append({"type": "text", "text": tok[2:-2], "marks": [{"type": "strike"}]})
        else:
            nodes.append({"type": "text", "text": tok[1:-1], "marks": [{"type": "italic"}]})
        pos = m.end()
    if pos < len(text):
        nodes.append({"type": "text", "text": text[pos:]})
    return nodes


def para(text: str):
    return {
        "attrs": {"backgroundColor": None, "blockTextColor": None, "textAlign": None},
        "content": parse_inline(text) if text else [],
        "type": "paragraph",
    }


def heading(text: str, level: int):
    tid = hashlib.sha256(os.urandom(8)).hexdigest()[:32]
    return {
        "attrs": {
            "backgroundColor": None, "blockTextColor": None,
            "data-toc-id": tid, "id": tid,
            "level": max(1, min(6, level)), "textAlign": None,
        },
        "content": parse_inline(text),
        "type": "heading",
    }


def code_block(code: str, lang: str):
    return {
        "attrs": {"backgroundColor": None, "blockTextColor": None, "language": lang or None},
        "content": [{"text": code, "type": "text"}],
        "type": "codeBlock",
    }


def image_block(asset_id: str, alt: str):
    return {
        "attrs": {
            "alt": alt, "height": None, "imageSize": None,
            "src": f"ugnote-asset://{asset_id}", "title": alt, "width": None,
        },
        "type": "image",
    }


# ---------------------------------------------------------------- 块解析

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
OL_RE = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
TASK_RE = re.compile(r"^(\s*)[-*+]\s+\[([ xX])\]\s+(.*)$")
FENCE_RE = re.compile(r"^```(\S*)\s*$")
IMG_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]*)\)$")
HR_RE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")


class AssetCollector:
    def __init__(self, base_dir: Path, tolerate_missing=True):
        self.base_dir = Path(base_dir)
        self.items = []
        self.by_path = {}
        self.tolerate_missing = tolerate_missing

    def add(self, src: str):
        p = Path(src)
        if not p.is_absolute():
            p = (self.base_dir / p).resolve()
        key = str(p)
        if key in self.by_path:
            return self.by_path[key]
        if not p.exists():
            if self.tolerate_missing:
                return None
            raise FileNotFoundError(f"图片不存在: {p}")
        aid = f"asset_{len(self.items) + 1:03d}"
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self.items.append({
            "id": aid, "path": p, "fileName": p.name,
            "mimeType": mime, "size": p.stat().st_size,
        })
        self.by_path[key] = aid
        return aid


def md_to_blocks(text: str, assets: AssetCollector) -> list:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i, n = 0, len(lines)

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        m = FENCE_RE.match(line)
        if m:
            lang = m.group(1)
            i += 1
            buf = []
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            blocks.append(code_block("\n".join(buf), lang))
            continue

        if HR_RE.match(line):
            blocks.append(para(""))
            i += 1
            continue

        m = HEADING_RE.match(line)
        if m:
            blocks.append(heading(m.group(2).strip(), len(m.group(1))))
            i += 1
            continue

        m = IMG_LINE_RE.match(line.strip())
        if m:
            aid = assets.add(m.group(2))
            if aid:
                blocks.append(image_block(aid, m.group(1)))
            elif m.group(1):
                blocks.append(para(m.group(1)))
            i += 1
            continue

        m = TASK_RE.match(line)
        if m:
            items = []
            while i < n:
                mm = TASK_RE.match(lines[i])
                if not mm:
                    break
                items.append({
                    "attrs": {"checked": mm.group(2).lower() == "x"},
                    "content": [para(mm.group(3).strip())],
                    "type": "taskItem",
                })
                i += 1
            blocks.append({
                "attrs": {"backgroundColor": None, "blockTextColor": None},
                "content": items, "type": "taskList",
            })
            continue

        m = UL_RE.match(line)
        if m and not TASK_RE.match(line):
            items = []
            while i < n:
                mm = UL_RE.match(lines[i])
                if not mm or TASK_RE.match(lines[i]):
                    break
                items.append({
                    "attrs": {"backgroundColor": None, "blockTextColor": None, "textAlign": None},
                    "content": [para(mm.group(2).strip())],
                    "type": "listItem",
                })
                i += 1
            blocks.append({
                "attrs": {"backgroundColor": None, "blockTextColor": None},
                "content": items, "type": "bulletList",
            })
            continue

        m = OL_RE.match(line)
        if m:
            start = int(m.group(2))
            items = []
            first = True
            while i < n:
                mm = OL_RE.match(lines[i])
                if not mm:
                    break
                attrs = {"backgroundColor": None, "blockTextColor": None, "textAlign": None}
                if first:
                    attrs.update({"start": start, "type": None})
                    first = False
                items.append({
                    "attrs": attrs,
                    "content": [para(mm.group(3).strip())],
                    "type": "listItem",
                })
                i += 1
            blocks.append({
                "attrs": {"backgroundColor": None, "blockTextColor": None,
                          "start": start, "type": None},
                "content": items, "type": "orderedList",
            })
            continue

        stripped = line.strip()
        if stripped.startswith(">"):
            blocks.append(para(stripped.lstrip(">").strip()))
            i += 1
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            if re.match(r"^\|[\s:|\-]+\|$", stripped):
                i += 1
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            blocks.append(para(" ｜ ".join(cells)))
            i += 1
            continue

        buf = [line.strip()]
        i += 1
        while i < n:
            nxt = lines[i]
            if (not nxt.strip()) or HEADING_RE.match(nxt) or FENCE_RE.match(nxt) \
                    or UL_RE.match(nxt) or OL_RE.match(nxt) or TASK_RE.match(nxt) \
                    or IMG_LINE_RE.match(nxt.strip()) or HR_RE.match(nxt):
                break
            buf.append(nxt.strip())
            i += 1
        blocks.append(para(" ".join(buf)))

    if not blocks:
        blocks = [para("")]
    return blocks


# ---------------------------------------------------------------- 打包

def _plan(pages, notebook_name: str, base_dir=None):
    """把 pages 整理成 document.json / manifest / 图片清单，build_bytes 和 build_file 共用"""
    ts = now_ms()
    nb_id = gen_id("nb")
    sections_map = {}

    for p in pages:
        sec_name = p.get("section") or "默认分区"
        sec = sections_map.get(sec_name)
        if sec is None:
            sec = {
                "originalId": gen_id("sec"),
                "name": sec_name,
                "color": "#2563eb",
                "sortOrder": 65536 * (len(sections_map) + 1),
                "createdAt": ts,
                "updatedAt": ts,
                "pages": [],
                "_assets": AssetCollector(p.get("base_dir") or base_dir or Path.cwd()),
            }
            sections_map[sec_name] = sec

        blocks = md_to_blocks(p.get("markdown") or "", sec["_assets"])
        doc = {"content": blocks, "type": "doc"}
        sec["pages"].append({
            "originalId": gen_id("pg"),
            "title": p.get("title") or "无标题",
            "content": compact(doc),
            "sortOrder": 65536 * (len(sec["pages"]) + 1),
            "createdAt": ts,
            "updatedAt": ts,
        })

    sections = []
    all_assets = []
    for sec in sections_map.values():
        assets = sec.pop("_assets")
        for a in assets.items:
            all_assets.append({
                "id": a["id"],
                "originalSrc": f"/ugreen/v1/note/uploads/{a['id']}/{a['fileName']}",
                "fileName": a["fileName"],
                "packagePath": f"assets/images/{a['id']}{a['path'].suffix.lower()}",
                "mimeType": a["mimeType"],
                "size": a["size"],
                "_src": str(a["path"]),
            })
        sections.append(sec)

    notebook = {
        "originalId": nb_id,
        "name": notebook_name,
        "sortOrder": 65536,
        "createdAt": ts,
        "updatedAt": ts,
        "sections": sections,
    }

    document_json = compact({"notebook": notebook})
    checksum = hashlib.sha256(document_json.encode("utf-8")).hexdigest()

    manifest = {
        "format": "ugnote",
        "formatVersion": 1,
        "minReaderVersion": 1,
        "source": {"type": "notebook", "originalId": nb_id, "name": notebook_name},
    }
    if all_assets:
        manifest["assets"] = [{k: v for k, v in a.items() if k != "_src"} for a in all_assets]
    manifest["checksum"] = "sha256:" + checksum
    return document_json, manifest, all_assets, checksum, notebook


def _header() -> bytes:
    return (MAGIC + (1).to_bytes(2, "big") + HEADER_LEN.to_bytes(4, "big")
            + (0).to_bytes(4, "big"))


def _info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0
    return info


def build_bytes(pages, notebook_name: str, base_dir=None):
    """
    pages: [{"section": 分区名, "title": 标题, "markdown": 正文, "base_dir": 图片基准目录}]
    返回 (ugnote 字节, notebook 字典, assets 列表, checksum 字符串)
    """
    document_json, manifest, all_assets, checksum, notebook = _plan(pages, notebook_name, base_dir)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(_info("manifest.json"), compact(manifest).encode("utf-8"))
        zf.writestr(_info("document.json"), document_json.encode("utf-8"))
        for a in all_assets:
            zf.writestr(_info(a["packagePath"]), Path(a["_src"]).read_bytes())

    return _header() + buf.getvalue(), notebook, all_assets, checksum


def build_file(pages, notebook_name: str, dest, base_dir=None):
    """直接写成 .ugnote 文件：图片一张张流式拷进包，几个 G 的库也不进内存"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    document_json, manifest, all_assets, checksum, notebook = _plan(pages, notebook_name, base_dir)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_info("manifest.json"), compact(manifest).encode("utf-8"))
            zf.writestr(_info("document.json"), document_json.encode("utf-8"))
            for a in all_assets:
                src = Path(a["_src"])
                if not src.exists():
                    continue
                with zf.open(_info(a["packagePath"]), "w") as out, open(src, "rb") as f:
                    shutil.copyfileobj(f, out, 1 << 20)
        with open(dest, "wb") as out:
            out.write(_header())
            with open(tmp, "rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
    return notebook, all_assets, checksum
