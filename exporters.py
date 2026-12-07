#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
exporters.py —— 把日志导出成多种格式

支持：ugnote（绿联私有）/ markdown / html / txt / docx
单篇直接出文件，多篇自动打包成 zip。
"""

import io
import re
import html
import zipfile
from pathlib import Path

import ugnote_lib


# ---------------------------------------------------------------- 简易 md 解析

def parse_md(markdown: str):
    """返回 [(kind, payload)]，kind: h1-h6 / p / li / oli / task / code / hr"""
    lines = markdown.replace("\r\n", "\n").split("\n")
    out = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.strip().startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(("code", "\n".join(buf)))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            out.append(("h" + str(len(m.group(1))), m.group(2).strip()))
            i += 1
            continue
        if re.match(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", line):
            out.append(("hr", ""))
            i += 1
            continue
        m = re.match(r"^\s*[-*+]\s+\[([ xX])\]\s+(.*)$", line)
        if m:
            out.append(("task", ("x" if m.group(1).lower() == "x" else " ", m.group(2).strip())))
            i += 1
            continue
        m = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if m:
            out.append(("li", m.group(1).strip()))
            i += 1
            continue
        m = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line)
        if m:
            out.append(("oli", (m.group(1), m.group(2).strip())))
            i += 1
            continue
        if line.strip().startswith(">"):
            out.append(("p", line.strip().lstrip(">").strip()))
            i += 1
            continue
        buf = [line.strip()]
        i += 1
        while i < n:
            nx = lines[i]
            if (not nx.strip()) or re.match(r"^(#{1,6})\s+", nx) \
                    or nx.strip().startswith("```") \
                    or re.match(r"^\s*[-*+]\s+", nx) or re.match(r"^\s*\d+[.)]\s+", nx) \
                    or re.match(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", nx):
                break
            buf.append(nx.strip())
            i += 1
        out.append(("p", " ".join(buf)))
    return out


def inline_html(text: str) -> str:
    """行内渲染：先把图片挖出来占位，避免被 escape 出问题"""
    imgs = []

    def grab(m):
        imgs.append((m.group(1), m.group(2)))
        return "\x00%d\x00" % (len(imgs) - 1)

    t = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", grab, text)
    t = html.escape(t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", t)
    t = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
    for i, (alt, src) in enumerate(imgs):
        t = t.replace(
            "\x00%d\x00" % i,
            '<img src="%s" alt="%s" style="max-width:100%%;border-radius:8px;margin:8px 0">'
            % (html.escape(src, quote=True), html.escape(alt)),
        )
    return t


# ---------------------------------------------------------------- 图片辅助

IMG_INLINE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
MIME_BY_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}


def _resolve(src, base_dir):
    if not src or src.startswith(("data:", "http://", "https://")):
        return None
    if not base_dir:
        return None
    p = Path(src)
    p = p if p.is_absolute() else (Path(base_dir) / p)
    return p if p.exists() and p.is_file() else None


def _data_uri(path):
    import base64
    mime = MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
    return "data:%s;base64,%s" % (mime, base64.b64encode(path.read_bytes()).decode())


def _inline_images(md, base_dir):
    """把本地相对图片换成 data URI（HTML 用）"""
    def rep(m):
        alt, src = m.group(1), m.group(2)
        p = _resolve(src, base_dir)
        return "![%s](%s)" % (alt, _data_uri(p)) if p else m.group(0)
    return IMG_INLINE_RE.sub(rep, md)


def _strip_images(md):
    """纯文本/docx 里把图片降级成文字占位"""
    return IMG_INLINE_RE.sub(lambda m: "[图片]", md)


def collect_images(md):
    """收集 md 里引用的本地图片相对路径（去重）"""
    out = []
    for m in IMG_INLINE_RE.finditer(md):
        src = m.group(2)
        if src.startswith(("data:", "http://", "https://")):
            continue
        if src not in out:
            out.append(src)
    return out



# ---------------------------------------------------------------- 各格式

def to_html(title: str, markdown: str, whole=False, base_dir=None) -> str:
    markdown = _inline_images(markdown, base_dir)
    body = []
    list_open = None  # "ul" / "ol"
    for kind, payload in parse_md(markdown):
        if kind in ("li", "task", "oli"):
            want = "ol" if kind == "oli" else "ul"
            if list_open != want:
                if list_open:
                    body.append(f"</{list_open}>")
                body.append(f"<{want}>")
                list_open = want
            if kind == "li":
                body.append(f"<li>{inline_html(payload)}</li>")
            elif kind == "oli":
                body.append(f"<li>{inline_html(payload[1])}</li>")
            else:
                box = "☑" if payload[0] == "x" else "☐"
                body.append(f'<li class="task">{box} {inline_html(payload[1])}</li>')
            continue
        if list_open:
            body.append(f"</{list_open}>")
            list_open = None
        if kind in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lv = int(kind[1])
            body.append(f"<h{lv}>{inline_html(payload)}</h{lv}>")
        elif kind == "code":
            body.append("<pre><code>" + html.escape(payload) + "</code></pre>")
        elif kind == "hr":
            body.append("<hr>")
        else:
            body.append(f"<p>{inline_html(payload)}</p>")
    if list_open:
        body.append(f"</{list_open}>")

    inner = "\n".join(body)
    if not whole:
        return inner
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
body{{max-width:820px;margin:40px auto;padding:0 20px;
font:16px/1.8 -apple-system,"Microsoft YaHei",sans-serif;color:#222}}
h1,h2,h3{{line-height:1.4;margin:1.4em 0 .6em}}
pre{{background:#f5f6f8;padding:12px 14px;border-radius:8px;overflow:auto}}
code{{font-family:Consolas,monospace;font-size:.92em}}
p code{{background:#f0f1f3;padding:1px 4px;border-radius:4px}}
li.task{{list-style:none;margin-left:-18px}}
hr{{border:none;border-top:1px solid #e5e7eb;margin:2em 0}}
</style></head><body>
{inner}
</body></html>"""


def to_txt(markdown: str) -> str:
    markdown = _strip_images(markdown)
    out = []
    for kind, payload in parse_md(markdown):
        if kind in ("h1", "h2", "h3", "h4", "h5", "h6"):
            out.append("\n" + payload + "\n" + "=" * min(len(payload), 40))
        elif kind == "code":
            out.append("\n" + payload + "\n")
        elif kind == "hr":
            out.append("\n" + "-" * 40)
        elif kind == "li":
            out.append("  • " + payload)
        elif kind == "oli":
            out.append(f"  {payload[0]}. {payload[1]}")
        elif kind == "task":
            out.append(("  [x] " if payload[0] == "x" else "  [ ] ") + payload[1])
        else:
            out.append("\n" + payload)
    return "\n".join(out).strip() + "\n"


# ---------------------------------------------------------------- docx

DOCX_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOCX_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Calibri" w:eastAsia="等线" w:hAnsi="Calibri"/>
<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
</w:styles>"""


def _run(text, bold=False, italic=False, mono=False):
    rpr = []
    if bold:
        rpr.append("<w:b/>")
    if italic:
        rpr.append("<w:i/>")
    if mono:
        rpr.append('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>')
    rpr_xml = f"<w:rPr>{''.join(rpr)}</w:rPr>" if rpr else ""
    return f'<w:r>{rpr_xml}<w:t xml:space="preserve">{html.escape(text)}</w:t></w:r>'


def _para(runs, style=None, indent=None):
    ppr = []
    if style:
        ppr.append(f'<w:pStyle w:val="{style}"/>')
    if indent:
        ppr.append(f'<w:ind w:left="{indent}"/>')
    ppr_xml = f"<w:pPr>{''.join(ppr)}</w:pPr>" if ppr else ""
    return f"<w:p>{ppr_xml}{''.join(runs)}</w:p>"


def to_docx(title: str, markdown: str) -> bytes:
    markdown = _strip_images(markdown)
    paras = []
    for kind, payload in parse_md(markdown):
        if kind in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lv = int(kind[1])
            run = _run(payload, bold=True)
            sz = {1: 36, 2: 30, 3: 26}.get(lv, 24)
            paras.append(
                f'<w:p><w:pPr><w:pStyle w:val="Heading{lv}"/><w:spacing w:before="240" w:after="120"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:sz w:val="{sz}"/></w:rPr>'
                f'<w:t xml:space="preserve">{html.escape(payload)}</w:t></w:r></w:p>')
        elif kind == "code":
            for ln in payload.split("\n"):
                paras.append(_para([_run(ln, mono=True)], indent=360))
        elif kind == "hr":
            paras.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" '
                         'w:space="1" w:color="DDDDDD"/></w:pBdr></w:pPr></w:p>')
        elif kind == "li":
            paras.append(_para([_run("• " + payload)], indent=360))
        elif kind == "oli":
            paras.append(_para([_run(f"{payload[0]}. {payload[1]}")], indent=360))
        elif kind == "task":
            mark = "☑ " if payload[0] == "x" else "☐ "
            paras.append(_para([_run(mark + payload[1])], indent=360))
        else:
            # 拆出行内加粗
            parts = re.split(r"(\*\*[^*]+\*\*)", payload)
            runs = []
            for p in parts:
                if not p:
                    continue
                if p.startswith("**") and p.endswith("**"):
                    runs.append(_run(p[2:-2], bold=True))
                else:
                    runs.append(_run(p))
            paras.append(_para(runs))

    body = "".join(paras)
    doc_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>{body}
<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>
<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>
</w:body></w:document>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_CT)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/_rels/document.xml.rels", DOCX_DOC_RELS)
        z.writestr("word/document.xml", doc_xml)
        z.writestr("word/styles.xml", DOCX_STYLES)
    return buf.getvalue()


# ---------------------------------------------------------------- 打包出口

def safe(name: str, fallback="未命名") -> str:
    return "".join(c for c in (name or "") if c not in '\\/:*?"<>|\n\r\t').strip() or fallback


def _zip(files):
    """files: [(filename, bytes)] -> zip bytes"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def _asset_files(docs, base_dir):
    """把 docs 里引用的本地图片收集成 [(压缩包内路径, bytes)]"""
    files, seen = [], set()
    for _, md in docs:
        for src in collect_images(md):
            if src in seen:
                continue
            p = _resolve(src, base_dir)
            if not p:
                continue
            seen.add(src)
            files.append((src.replace("\\", "/").lstrip("/"), p.read_bytes()))
    return files


def _asset_paths(docs, base_dir):
    """docs 里引用的本地图片 -> [(包内路径, 磁盘路径)]，流式写包时用，不读进内存"""
    out, seen = [], set()
    for _, md in docs:
        for src in collect_images(md):
            if src in seen:
                continue
            p = _resolve(src, base_dir)
            if not p:
                continue
            seen.add(src)
            out.append((src.replace("\\", "/").lstrip("/"), p))
    return out


def export_file(fmt, docs, dest_dir, notebook="AI日志", section="日志", base_dir=None):
    """和 export() 产物一致，但直接写进 dest_dir：图片流式拷进包，几个 G 的库也不占内存。
    返回 (文件名, 字节数)"""
    fmt = (fmt or "ugnote").lower()
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not docs:
        docs = [("空日志", "# 空日志\n")]
    docs = [(t or "未命名", md or "") for t, md in docs]

    def done(name):
        return name, (dest_dir / name).stat().st_size

    if fmt == "ugnote":
        name = safe(f"{notebook}-{section}", "日志") + ".ugnote"
        pages = [{"section": section, "title": t, "markdown": md, "base_dir": base_dir}
                 for t, md in docs]
        ugnote_lib.build_file(pages, notebook, dest_dir / name, base_dir=base_dir)
        return done(name)

    if len(docs) == 1:
        title, md = docs[0]
        base = safe(title)
        if fmt == "md":
            pics = _asset_paths(docs, base_dir)
            if not pics:
                p = dest_dir / (base + ".md")
                p.write_text(md, encoding="utf-8")
                return done(base + ".md")
            name = base + ".zip"
            with zipfile.ZipFile(dest_dir / name, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(base + ".md", md.encode("utf-8"))
                for arc, src in pics:
                    z.write(src, arc)          # 流式
            return done(name)
        if fmt == "html":
            p = dest_dir / (base + ".html")
            p.write_text(to_html(title, md, whole=True, base_dir=base_dir), encoding="utf-8")
            return done(base + ".html")
        if fmt == "txt":
            p = dest_dir / (base + ".txt")
            p.write_text(to_txt(md), encoding="utf-8")
            return done(base + ".txt")
        if fmt == "docx":
            (dest_dir / (base + ".docx")).write_bytes(to_docx(title, md))
            return done(base + ".docx")
        raise ValueError("不支持的格式: " + fmt)

    # 多篇 -> 一个 zip，全部写成文件
    name = safe(f"{notebook}-{fmt}-{len(docs)}篇", "日志导出") + ".zip"
    merged_md = "# " + notebook + "\n\n" + "\n\n---\n\n".join(f"# {t}\n\n{md}" for t, md in docs)
    pics = [] if fmt in ("html", "docx") else _asset_paths(docs, base_dir)
    with zipfile.ZipFile(dest_dir / name, "w", zipfile.ZIP_DEFLATED) as z:
        for t, md in docs:
            if fmt == "md":
                z.writestr(safe(t) + ".md", md.encode("utf-8"))
            elif fmt == "txt":
                z.writestr(safe(t) + ".txt", to_txt(md).encode("utf-8"))
            elif fmt == "html":
                # 多篇 html 用相对路径引图，图片按原相对路径附在包里，解压后照样能显示
                z.writestr(safe(t) + ".html",
                           to_html(t, md, whole=False, base_dir=base_dir).encode("utf-8"))
            elif fmt == "docx":
                z.writestr(safe(t) + ".docx", to_docx(t, md))
            else:
                raise ValueError("不支持的格式: " + fmt)
        for arc, src in pics:
            z.write(src, arc)                  # 流式
        if fmt == "md":
            z.writestr("合并版.md", merged_md.encode("utf-8"))
        elif fmt == "txt":
            z.writestr("合并版.txt", to_txt(merged_md).encode("utf-8"))
        elif fmt == "docx":
            z.writestr("合并版.docx", to_docx(notebook, merged_md))
            for arc, src in _asset_paths(docs, base_dir):
                z.write(src, arc)
        elif fmt == "html":
            z.writestr("合并版.html", to_html(notebook, merged_md, whole=False,
                                              base_dir=base_dir).encode("utf-8"))
            for arc, src in _asset_paths(docs, base_dir):
                z.write(src, arc)
    return done(name)


def export(fmt, docs, notebook="AI日志", section="日志", base_dir=None):
    """
    docs: [(title, markdown)]
    base_dir: 图片相对路径的基准目录（一般是 日志/）
    返回 (filename, bytes)

    小批量导出用这个（结果在内存里）；整库导出走后端的 export_file，直接写盘。
    """
    fmt = (fmt or "ugnote").lower()
    if not docs:
        docs = [("空日志", "# 空日志\n")]

    if fmt == "ugnote":
        pages = [{"section": section, "title": t, "markdown": md, "base_dir": base_dir}
                 for t, md in docs]
        data, nb, assets, checksum = ugnote_lib.build_bytes(pages, notebook)
        return safe(f"{notebook}-{section}", "日志") + ".ugnote", data

    if len(docs) == 1:
        title, md = docs[0]
        base = safe(title)
        if fmt == "md":
            pics = _asset_files(docs, base_dir)
            if not pics:
                return base + ".md", md.encode("utf-8")
            # 有图就和图片一起打包，解压后相对路径照样有效
            return base + ".zip", _zip([(base + ".md", md.encode("utf-8"))] + pics)
        if fmt == "html":
            return base + ".html", to_html(title, md, whole=True, base_dir=base_dir).encode("utf-8")
        if fmt == "txt":
            return base + ".txt", to_txt(md).encode("utf-8")
        if fmt == "docx":
            return base + ".docx", to_docx(title, md)
        raise ValueError("不支持的格式: " + fmt)

    # 多篇 -> zip
    if fmt == "md":
        files = [(safe(t) + ".md", md.encode("utf-8")) for t, md in docs]
        files += _asset_files(docs, base_dir)
    elif fmt == "html":
        files = [(safe(t) + ".html",
                  to_html(t, md, whole=True, base_dir=base_dir).encode("utf-8")) for t, md in docs]
    elif fmt == "txt":
        files = [(safe(t) + ".txt", to_txt(md).encode("utf-8")) for t, md in docs]
    elif fmt == "docx":
        files = [(safe(t) + ".docx", to_docx(t, md)) for t, md in docs]
        files += _asset_files(docs, base_dir)  # 图片单独附上，Word 里是占位文字
    else:
        raise ValueError("不支持的格式: " + fmt)

    # 附一份合并版（跟随格式）
    merged_md = "# " + notebook + "\n\n" + "\n\n---\n\n".join(f"# {t}\n\n{md}" for t, md in docs)
    if fmt == "md":
        files.append(("合并版.md", merged_md.encode("utf-8")))
    elif fmt == "html":
        files.append(("合并版.html",
                      to_html(notebook, merged_md, whole=True, base_dir=base_dir).encode("utf-8")))
    elif fmt == "txt":
        files.append(("合并版.txt", to_txt(merged_md).encode("utf-8")))
    elif fmt == "docx":
        files.append(("合并版.docx", to_docx(notebook, merged_md)))
    return safe(f"{notebook}-{fmt}-{len(docs)}篇", "日志导出") + ".zip", _zip(files)
