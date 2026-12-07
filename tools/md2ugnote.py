#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md2ugnote.py —— 把 Markdown 打包成绿联云笔记可导入的 .ugnote 文件

核心发现（实测逆向）：
    checksum = sha256(document.json 的原始字节)

文件结构：
    [0..5]   "UGNOTE"
    [6..7]   版本号 uint16 大端 = 1
    [8..11]  头部长度 uint32 大端 = 16
    [12..15] 保留 uint32 = 0
    [16.. ]  ZIP(deflate)：manifest.json + document.json + assets/images/*

用法示例：
    # 单个 md -> 一个笔记本内一篇笔记
    python md2ugnote.py "我的笔记.md"

    # 指定笔记本名 / 分区名 / 输出文件
    python md2ugnote.py "我的笔记.md" --notebook "工作" --section "周报" -o 工作周报.ugnote

    # 整个文件夹 -> 每个 md 一篇笔记（同一分区）
    python md2ugnote.py "D:\\笔记目录" --notebook "AI笔记"

    # 每个子文件夹 -> 一个分区，里面的 md -> 该分区的笔记
    python md2ugnote.py "D:\\笔记目录" --split-sections --notebook "AI笔记"
"""

import sys
import os
import re
import io
import json
import time
import zipfile
import hashlib
import argparse
import mimetypes
from pathlib import Path

# ---------------------------------------------------------------- 基础工具

def now_ms() -> int:
    return int(time.time() * 1000)


def gen_id(prefix: str) -> str:
    """originalId 形如 nb_b5e5e5489e19d781（prefix + 16位hex）"""
    return prefix + "_" + hashlib.md5(os.urandom(16)).hexdigest()[:16]


def compact(obj) -> str:
    """与绿联一致：无空格、不转义中文"""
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

def parse_inline(text: str, on_image=None):
    """把行内 Markdown 拆成 Tiptap 的 text 节点数组"""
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
            if on_image:
                src = on_image(mm.group(2), mm.group(1))
                nodes.append({"type": "text", "text": ""})  # 图片单独成块，行内忽略
            else:
                nodes.append({"type": "text", "text": mm.group(1)})
        elif tok.startswith("["):
            mm = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok)
            nodes.append({"type": "text", "text": mm.group(1),
                          "marks": [{"type": "link", "attrs": {"href": mm.group(2)}}]})
        elif tok.startswith("**") or tok.startswith("__"):
            nodes.append({"type": "text", "text": tok[2:-2], "marks": [{"type": "bold"}]})
        elif tok.startswith("~~"):
            nodes.append({"type": "text", "text": tok[2:-2], "marks": [{"type": "strike"}]})
        else:  # *斜体*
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
    tid = gen_id("h").replace("h_", "")
    return {
        "attrs": {
            "backgroundColor": None,
            "blockTextColor": None,
            "data-toc-id": tid,
            "id": tid,
            "level": max(1, min(6, level)),
            "textAlign": None,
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


def image_block(asset_id: str, alt: str, title: str):
    return {
        "attrs": {
            "alt": alt,
            "height": None,
            "imageSize": None,
            "src": f"ugnote-asset://{asset_id}",
            "title": title or alt,
            "width": None,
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
    """收集 md 里引用的本地图片，给每个分配 asset_00X"""

    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.items = []          # [{id, path, fileName, mimeType, size}]
        self.by_path = {}        # 绝对路径 -> asset_id

    def add(self, src: str) -> str:
        p = Path(src)
        if not p.is_absolute():
            p = (self.base_dir / p).resolve()
        key = str(p)
        if key in self.by_path:
            return self.by_path[key]
        if not p.exists():
            raise FileNotFoundError(f"md 里引用的图片不存在: {p}")
        aid = f"asset_{len(self.items) + 1:03d}"
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self.items.append({
            "id": aid,
            "path": p,
            "fileName": p.name,
            "mimeType": mime,
            "size": p.stat().st_size,
        })
        self.by_path[key] = aid
        return aid


def md_to_blocks(text: str, assets: AssetCollector) -> list:
    """把 Markdown 文本转成 Tiptap 块数组"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]

        # 空行
        if not line.strip():
            i += 1
            continue

        # 代码块
        m = FENCE_RE.match(line)
        if m:
            lang = m.group(1)
            i += 1
            buf = []
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1  # 跳过收尾 ```
            blocks.append(code_block("\n".join(buf), lang))
            continue

        # 分割线 -> 空段落（Tiptap 未验证 divider，保守处理）
        if HR_RE.match(line):
            blocks.append(para(""))
            i += 1
            continue

        # 标题
        m = HEADING_RE.match(line)
        if m:
            blocks.append(heading(m.group(2).strip(), len(m.group(1))))
            i += 1
            continue

        # 独占一行的图片
        m = IMG_LINE_RE.match(line.strip())
        if m:
            aid = assets.add(m.group(2))
            blocks.append(image_block(aid, m.group(1), m.group(1)))
            i += 1
            continue

        # 任务清单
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
                "content": items,
                "type": "taskList",
            })
            continue

        # 无序列表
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
                "content": items,
                "type": "bulletList",
            })
            continue

        # 有序列表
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
                "attrs": {"backgroundColor": None, "blockTextColor": None, "start": start, "type": None},
                "content": items,
                "type": "orderedList",
            })
            continue

        # 引用 / 表格 / 普通段落：保守降级成段落
        stripped = line.strip()
        if stripped.startswith(">"):
            blocks.append(para(stripped.lstrip(">").strip()))
            i += 1
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            # 表格降级：每行一个段落，用 ｜ 分隔
            if re.match(r"^\|[\s:|-]+\|$", stripped):
                i += 1
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            blocks.append(para(" ｜ ".join(cells)))
            i += 1
            continue

        # 连续普通行合并成段落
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

def build_ugnote(pages, notebook_name, out_path: Path):
    """
    pages: [(section_name, page_title, md_text, base_dir)]
    """
    ts = now_ms()
    nb_id = gen_id("nb")
    sections_map = {}

    for order, (sec_name, title, md_text, base_dir) in enumerate(pages):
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
                "_assets": AssetCollector(base_dir),
            }
            sections_map[sec_name] = sec
        assets = sec["_assets"]
        blocks = md_to_blocks(md_text, assets)
        doc = {"content": blocks, "type": "doc"}
        sec["pages"].append({
            "originalId": gen_id("pg"),
            "title": title,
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
        manifest["assets"] = [
            {k: v for k, v in a.items() if k != "_src"} for a in all_assets
        ]
    manifest["checksum"] = "sha256:" + checksum

    # 组装 ZIP（deflate，时间戳固定为 1980-01-01，与官方包风格一致）
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        def put(name, data: bytes):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0
            zf.writestr(info, data)

        put("manifest.json", compact(manifest).encode("utf-8"))
        put("document.json", document_json.encode("utf-8"))
        for a in all_assets:
            put(a["packagePath"], Path(a["_src"]).read_bytes())

    payload = buf.getvalue()

    header = b"UGNOTE" + (1).to_bytes(2, "big") + (16).to_bytes(4, "big") + (0).to_bytes(4, "big")
    out_path.write_bytes(header + payload)
    return out_path, notebook, all_assets, checksum


# ---------------------------------------------------------------- CLI

def collect_inputs(src: Path, split_sections: bool):
    """返回 [(section, title, md_text, base_dir)]"""
    out = []
    if src.is_file():
        text = src.read_text(encoding="utf-8")
        out.append(("默认分区", src.stem, text, src.parent))
    elif src.is_dir():
        mds = sorted([p for p in src.rglob("*.md") if p.is_file()])
        for p in mds:
            text = p.read_text(encoding="utf-8")
            sec = p.parent.name if split_sections else "默认分区"
            out.append((sec, p.stem, text, p.parent))
    else:
        raise FileNotFoundError(src)
    return out


def main():
    ap = argparse.ArgumentParser(description="Markdown -> 绿联笔记 .ugnote")
    ap.add_argument("src", help="md 文件或目录")
    ap.add_argument("-o", "--out", default=None, help="输出 .ugnote 路径")
    ap.add_argument("--notebook", default=None, help="笔记本名称")
    ap.add_argument("--section", default=None, help="单一分区名（单文件时生效）")
    ap.add_argument("--split-sections", action="store_true", help="目录模式下按子目录分分区")
    a = ap.parse_args()

    src = Path(a.src)
    pages = collect_inputs(src, a.split_sections)
    if a.section and len(pages) == 1:
        pages = [(a.section, pages[0][1], pages[0][2], pages[0][3])]

    nb_name = a.notebook or (src.stem if src.is_file() else src.name)
    out = Path(a.out) if a.out else src.with_suffix(".ugnote")

    path, notebook, assets, checksum = build_ugnote(pages, nb_name, out)

    total_pages = len(pages)
    print(f"✅ 已生成: {path}")
    print(f"   笔记本: {notebook['name']}  (ID {notebook['originalId']})")
    print(f"   分区数: {len(notebook['sections'])}  笔记数: {total_pages}  图片数: {len(assets)}")
    print(f"   文件大小: {path.stat().st_size} 字节")
    print(f"   checksum: sha256:{checksum}")
    for s in notebook["sections"]:
        print(f"   [{s['name']}]")
        for p_ in s["pages"]:
            print(f"     - {p_['title']}")


if __name__ == "__main__":
    main()
