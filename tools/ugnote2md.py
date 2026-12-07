#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ugnote2md.py — 把绿联云笔记导出的 .ugnote 文件解析并转成 Markdown

文件结构（实测）：
    偏移 0..3    "UGNOTE" 魔数
    偏移 4..15   16 字节头部（版本号等）
    偏移 16...   标准 ZIP，内含 manifest.json + document.json

    manifest.json  : 格式元信息、来源笔记本、sha256 校验
    document.json  : notebook -> sections -> pages，pages[].content 是
                     被二次编码的 Tiptap/ProseMirror 块 JSON 字符串

依赖：仅标准库
用法：
    python ugnote2md.py "xxx.ugnote" [-o 输出目录]
"""

import sys
import os
import io
import json
import zipfile
import argparse
from pathlib import Path

MAGIC = b"UGNOTE"
# 实测头部总长 16 字节，ZIP 从第 16 字节开始；若遇到别的版本，按 PK 签名自动定位
DEFAULT_SKIP = 16


def find_zip_start(raw: bytes) -> int:
    """返回 ZIP 本地文件头 PK\\x03\\x04 的起始偏移"""
    if raw[:4] != b"PK\x03\x04":
        idx = raw.find(b"PK\x03\x04")
        if idx < 0:
            raise ValueError("未找到 ZIP 签名，可能不是未加密的 ugnote 格式")
        return idx
    return 0


def load_ugnote(path: Path) -> dict:
    raw = path.read_bytes()
    if raw[:len(MAGIC)] == MAGIC:
        payload = raw[DEFAULT_SKIP:]
        if payload[:4] != b"PK\x03\x04":
            payload = raw[find_zip_start(raw):]
    else:
        payload = raw

    zf = zipfile.ZipFile(io.BytesIO(payload))
    names = zf.namelist()
    doc = json.loads(zf.read("document.json").decode("utf-8"))
    manifest = {}
    if "manifest.json" in names:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    return {"manifest": manifest, "document": doc, "entries": names, "zip": zf}


def extract_assets(zf: zipfile.ZipFile, manifest: dict, out_dir: Path) -> dict:
    """把 assets/images/* 解出来，返回 ugnote-asset://<id> -> Markdown 相对路径 映射"""
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    mapping = {}
    declared = manifest.get("assets") or []
    for a in declared:
        aid = a.get("id")
        pkg = a.get("packagePath")
        if not aid or not pkg:
            continue
        if pkg not in zf.namelist():
            continue
        fn = pkg.rsplit("/", 1)[-1]
        dest = assets_dir / fn
        dest.write_bytes(zf.read(pkg))
        mapping[f"ugnote-asset://{aid}"] = f"assets/{fn}"

    # 兜底：manifest 没声明的，按文件名 asset_XXX 规律也解出来
    for name in zf.namelist():
        if name.startswith("assets/") and name.lower().endswith(
            (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp")
        ):
            fn = name.rsplit("/", 1)[-1]
            dest = assets_dir / fn
            if not dest.exists():
                dest.write_bytes(zf.read(name))
            key = "ugnote-asset://" + Path(fn).stem
            mapping.setdefault(key, f"assets/{fn}")

    return mapping


# ---------- ProseMirror / Tiptap 块 JSON -> Markdown ----------

def fmt_text(node: dict) -> str:
    """处理 text 节点及其 marks（加粗、斜体、代码、链接等）"""
    txt = node.get("text", "")
    for mark in node.get("marks") or []:
        t = mark.get("type")
        attrs = mark.get("attrs") or {}
        if t == "bold":
            txt = f"**{txt}**"
        elif t == "italic":
            txt = f"*{txt}*"
        elif t == "strike":
            txt = f"~~{txt}~~"
        elif t == "code":
            txt = f"`{txt}`"
        elif t == "underline":
            txt = f"<u>{txt}</u>"
        elif t in ("link", "textLink"):
            href = attrs.get("href") or ""
            txt = f"[{txt}]({href})"
    return txt


def inline(children) -> str:
    out = []
    for ch in children or []:
        if ch.get("type") == "text":
            out.append(fmt_text(ch))
        elif ch.get("type") == "hardBreak":
            out.append("  \n")
        elif "content" in ch:
            out.append(inline(ch.get("content")))
    return "".join(out)


def render_blocks(blocks, depth=0, ctx=None) -> list[str]:
    """把块数组渲染成若干行 Markdown"""
    ctx = ctx or {}
    lines = []
    indent = "  " * ctx.get("list_depth", 0)

    for b in blocks or []:
        t = b.get("type")
        attrs = b.get("attrs") or {}
        cont = b.get("content") or []

        if t == "paragraph":
            s = inline(cont).strip()
            lines.append((indent + s) if s else "")

        elif t == "heading":
            level = attrs.get("level") or 1
            level = max(1, min(6, int(level)))
            s = inline(cont).strip()
            if s:
                lines.append("")
                lines.append("#" * level + " " + s)
                lines.append("")

        elif t in ("bulletList", "orderedList", "taskList"):
            lines.append("")
            sub_ctx = dict(ctx)
            sub_ctx["list_depth"] = ctx.get("list_depth", 0) + 1
            start = attrs.get("start") or 1
            n = 0
            for item in cont:
                n += 1
                if t == "orderedList":
                    marker = f"{start + n - 1}. "
                elif t == "taskList":
                    marker = "- [x] " if (item.get("attrs") or {}).get("checked") else "- [ ] "
                else:
                    marker = "- "
                item_ctx = dict(sub_ctx)
                item_ctx["list_depth"] = sub_ctx["list_depth"] - 1
                item_lines = render_blocks(item.get("content"), item_ctx, item_ctx)
                # 首行挂到 marker 上，其余缩进
                pad = " " * len(marker)
                first = True
                for ln in item_lines:
                    if ln == "":
                        continue
                    if first:
                        lines.append(indent + marker + ln.strip() if ln.strip() else indent + marker)
                        first = False
                    else:
                        lines.append(indent + pad + ln.strip())
                if first:
                    lines.append(indent + marker.rstrip())
            lines.append("")

        elif t == "codeBlock":
            lang = attrs.get("language") or ""
            code = "".join(ch.get("text", "") for ch in cont)
            lines.append("")
            lines.append(f"```{lang}")
            lines.append(code.rstrip("\n"))
            lines.append("```")
            lines.append("")

        elif t in ("blockquote", "quote"):
            inner = render_blocks(cont, depth + 1, ctx)
            lines.append("")
            for ln in inner:
                lines.append("> " + ln if ln else ">")
            lines.append("")

        elif t in ("table",):
            lines.append("")
            for row in cont:
                cells = []
                for cell in row.get("content") or []:
                    cell_md = " ".join(x.strip() for x in render_blocks(cell.get("content"), depth, ctx) if x.strip())
                    cells.append(cell_md.replace("|", "\\|"))
                lines.append("| " + " | ".join(cells) + " |")
            lines.append("")

        elif t == "image":
            src = attrs.get("src") or attrs.get("url") or ""
            assets = ctx.get("assets") or {}
            local = assets.get(src)
            if local:
                src = local
            alt = attrs.get("alt") or attrs.get("title") or attrs.get("filename") or "image"
            lines.append("")
            lines.append(f"![{alt}]({src})")
            lines.append("")

        elif t in ("divider", "horizontalRule"):
            lines.append("")
            lines.append("---")
            lines.append("")

        elif "content" in b:
            # callout / collapse / 其他容器块：递归渲染
            lines.extend(render_blocks(cont, depth + 1, ctx))

    return lines


def page_to_markdown(page: dict, assets=None) -> str:
    title = page.get("title") or "无标题"
    raw = page.get("content") or ""
    blocks = []
    if raw:
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
            blocks = data.get("content", data if isinstance(data, list) else [])
        except json.JSONDecodeError:
            # 不是 JSON，当作纯文本
            return f"# {title}\n\n{raw}\n"

    body = render_blocks(blocks, 0, {"assets": assets or {}})
    # 压缩多余空行
    text = "\n".join(body)
    while "\n\n\n\n" in text:
        text = text.replace("\n\n\n\n", "\n\n\n")
    text = text.replace("\n\n\n", "\n\n").strip()
    return f"# {title}\n\n{text}\n"


def convert(src: Path, out_dir: Path) -> list[Path]:
    data = load_ugnote(src)
    nb = data["document"].get("notebook") or {}
    nb_name = nb.get("name") or src.stem

    assets = extract_assets(data["zip"], data["manifest"], out_dir)

    made = []
    for sec in nb.get("sections") or []:
        sec_name = sec.get("name") or "默认分区"
        pages = sec.get("pages") or []
        for page in pages:
            md = page_to_markdown(page, assets)
            safe = lambda s: "".join(c for c in s if c not in '\\/:*?"<>|').strip() or "无标题"
            fn = f"{safe(sec_name)}-{safe(page.get('title') or '无标题')}.md"
            fp = out_dir / fn
            fp.write_text(md, encoding="utf-8")
            made.append(fp)

    # 汇总一本
    all_md = [f"# {nb_name}\n"]
    for sec in nb.get("sections") or []:
        all_md.append(f"## {sec.get('name') or '默认分区'}\n")
        for page in sec.get("pages") or []:
            all_md.append(page_to_markdown(page, assets).replace("\n# ", "\n### "))
    combined = out_dir / f"{nb_name}.md"
    combined.write_text("\n".join(all_md), encoding="utf-8")
    made.append(combined)

    print(f"笔记本: {nb_name}")
    print(f"分区数: {len(nb.get('sections') or [])}")
    print(f"笔记数: {sum(len(s.get('pages') or []) for s in (nb.get('sections') or []))}")
    print(f"图片数: {len(assets)}")
    print(f"ZIP 内部条目: {data['entries']}")
    if data["manifest"]:
        print(f"manifest: {json.dumps(data['manifest'], ensure_ascii=False)}")
    print("已生成:")
    for f in made:
        print("  " + str(f))
    data["zip"].close()
    return made


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help=".ugnote 文件路径")
    ap.add_argument("-o", "--out", default=None, help="输出目录，默认同目录下的 <名字>_md")
    a = ap.parse_args()
    s = Path(a.src)
    o = Path(a.out) if a.out else s.with_name(s.stem + "_md")
    o.mkdir(parents=True, exist_ok=True)
    convert(s, o)
