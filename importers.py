#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
importers.py —— 把导出的各种格式再读回日志库（纯标准库，无第三方依赖）

支持：.ugnote / .md / .txt / .html / .docx，以及导出多篇时打的 .zip（含图片）

统一返回结构：
    [{"title": str, "date": "YYYY-MM-DD" 或 "", "md": str, "images": [ {"filename", "bytes"} ]}]
正文里的图片位置先写成占位符 IMG_MARK(idx)，由调用方落盘后替换成真实相对路径。
"""

import io
import re
import json
import base64
import zipfile
import mimetypes
import posixpath
from html import unescape, escape
from html.parser import HTMLParser

IMG_MARK = "⟦IMG%d⟧"          # md 里的图片占位
IMG_RE = re.compile(r"⟦IMG(\d+)⟧")
UG_MAGIC = b"UGNOTE"
DATE_RE = re.compile(r"(20\d{2})[-./年]\s*(\d{1,2})[-./月]\s*(\d{1,2})")
# 绿联笔记里常见的页标题：「12.22」「1.2（华晨宇演唱会）」「4.24（我生日）」
MD_RE = re.compile(r"^(?:20\d{2}\s*[-./年]\s*)?(\d{1,2})\s*[.\-/月]\s*(\d{1,2})\s*日?\s*"
                   r"(?:[（(]\s*(.*?)\s*[）)])?\s*$")
PIC_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg")


# ------------------------------------------------------------------ 小工具

def _clean_title(s, limit=80):
    s = re.sub(r"\s+", " ", (s or "").strip())
    s = s.strip("#*>-•·[]()【】")
    s = s.replace("/", "-").replace("\\", "-")
    if len(s) > limit:
        s = s[:limit].rstrip()
    return s


def guess_date(*texts):
    """从标题/文件名/正文开头里找日期，返回 YYYY-MM-DD"""
    for t in texts:
        if not t:
            continue
        m = DATE_RE.search(str(t)[:400])
        if m:
            y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y}-{mo:02d}-{d:02d}"
    return ""


def guess_title(name, md, fallback="导入的日志"):
    """标题优先级：文件名（去掉扩展名和末尾日期） > 正文首个标题行 > 兜底"""
    stem = posixpath.basename(name or "")
    stem = re.sub(r"\.(ugnote|md|markdown|txt|text|html|htm|docx|zip)$", "", stem, flags=re.I).strip()
    stem = _clean_title(stem)
    if stem and stem not in ("合并版", "未命名", "日志", "空日志"):
        return stem
    for line in (md or "").split("\n")[:5]:
        line = line.strip()
        if line.startswith("# ") and len(line) > 2:
            t = _clean_title(line[2:])
            if t:
                return t
    return fallback


def _finish(title, md, imgs, date_hint=""):
    """统一收尾：补日期前缀、压空白"""
    md = (md or "").replace("\r\n", "\n").replace("\r", "\n")
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    if not md:
        return None
    date = guess_date(title, md) or date_hint
    # 标题按本系统的习惯写成「YYYY-MM-DD 短概括」
    head = re.sub(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}\s*", "", title).strip()
    if date and not re.match(r"^\d{4}-\d{2}-\d{2}", title):
        title = f"{date} {head}" if head else date
    title = _clean_title(title) or f"{date} 导入的日志"
    return {"title": title, "date": date, "md": md, "images": imgs}


# ------------------------------------------------------------------ .ugnote

def _inline_to_md(nodes):
    out = []
    for nd in nodes or []:
        if not isinstance(nd, dict):
            continue
        if nd.get("type") == "hardBreak":
            out.append("  \n")
            continue
        text = nd.get("text") or ""
        marks = nd.get("marks") or []
        kinds = {m.get("type") for m in marks if isinstance(m, dict)}
        if "bold" in kinds:
            text = f"**{text}**"
        if "italic" in kinds:
            text = f"*{text}*"
        if "strike" in kinds:
            text = f"~~{text}~~"
        if "code" in kinds:
            text = f"`{text}`"
        for m in marks:
            if isinstance(m, dict) and m.get("type") == "link":
                href = (m.get("attrs") or {}).get("href") or ""
                if href:
                    text = f"[{text}]({href})"
        out.append(text)
    return "".join(out)


def _blocks_to_md(blocks, imgs, asset_map):
    """把 ugnote 的 doc 块结构还原成 markdown"""
    lines = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        attrs = b.get("attrs") or {}
        content = b.get("content") or []
        if t == "heading":
            lv = max(1, min(6, int(attrs.get("level") or 1)))
            lines.append("#" * lv + " " + _inline_to_md(content))
        elif t == "paragraph":
            lines.append(_inline_to_md(content))
        elif t == "codeBlock":
            code = "".join(c.get("text") or "" for c in content if isinstance(c, dict))
            lines.append("```" + (attrs.get("language") or "") + "\n" + code + "\n```")
        elif t == "image":
            src = attrs.get("src") or ""
            alt = attrs.get("alt") or attrs.get("title") or ""
            aid = src.replace("ugnote-asset://", "") if src.startswith("ugnote-asset://") else ""
            if aid and aid in asset_map:
                idx = len(imgs)
                imgs.append(asset_map[aid])
                lines.append(f"![]({IMG_MARK % idx})")
            else:
                lines.append(f"![]({alt})" if alt else "")
        elif t in ("bulletList", "orderedList", "taskList"):
            ordered = t == "orderedList"
            n = int(attrs.get("start") or 1)
            for it in content:
                if not isinstance(it, dict):
                    continue
                inner = it.get("content") or []
                sub = []
                for c in inner:
                    if isinstance(c, dict) and c.get("type") == "image":
                        a = (c.get("attrs") or {}).get("src") or ""
                        aid = a.replace("ugnote-asset://", "")
                        if aid in asset_map:
                            idx = len(imgs)
                            imgs.append(asset_map[aid])
                            sub.append(f"![]({IMG_MARK % idx})")
                    elif isinstance(c, dict) and c.get("type") == "paragraph":
                        sub.append(_inline_to_md(c.get("content") or []))
                body = " ".join(x for x in sub if x)
                if t == "taskList":
                    box = "x" if (it.get("attrs") or {}).get("checked") else " "
                    lines.append(f"- [{box}] {body}")
                elif ordered:
                    lines.append(f"{n}. {body}")
                    n += 1
                else:
                    lines.append("- " + body)
        elif t == "blockquote":
            lines.append("> " + _inline_to_md(content))
        else:
            txt = _inline_to_md(content)
            if txt.strip():
                lines.append(txt)
    return "\n\n".join(lines)


def _zip_of(src):
    """src 既能是 bytes（内存文件），也能是磁盘路径"""
    if isinstance(src, (bytes, bytearray)):
        return zipfile.ZipFile(io.BytesIO(src))
    return zipfile.ZipFile(src)


def _ug_target(src):
    """跳掉 ugnote 的 16 字节头，返回可以交给 ZipFile 的对象；不是 ugnote 返回 None"""
    if isinstance(src, (bytes, bytearray)):
        if not src.startswith(UG_MAGIC):
            return None
        return io.BytesIO(src[16:])
    with open(src, "rb") as fh:
        if fh.read(6) != UG_MAGIC:
            return None
    # ZipFile 自己会跳过前置的 16 字节（从 EOCD 反推 central directory 偏移）
    return src


def _img(basename, member, src, z=None):
    """图片条：磁盘路径的包只记成员名，落盘时再按需读，避免几百 MB 全进内存"""
    if isinstance(src, str):
        return {"filename": basename, "zip": src, "member": member}
    return {"filename": basename, "bytes": z.read(member)}


def parse_ugnote(name, src):
    target = _ug_target(src)
    if target is None:
        return []
    try:
        with zipfile.ZipFile(target) as z:
            names = set(z.namelist())
            doc = json.loads(z.read("document.json").decode("utf-8"))
            man = {}
            if "manifest.json" in names:
                try:
                    man = json.loads(z.read("manifest.json").decode("utf-8"))
                except Exception:
                    man = {}
            # 图片：asset id -> 包内成员
            asset_map = {}
            for a in (man.get("assets") or []):
                path = a.get("packagePath") or ""
                if not path or path not in names:
                    continue
                filename = a.get("fileName") or posixpath.basename(path)
                asset_map[a.get("id") or ""] = _img(filename, path, src, z)
            if not asset_map:   # manifest 里没有就按 assets/images/* 兜底
                for p in names:
                    if p.startswith("assets/images/"):
                        aid = posixpath.basename(p).split(".")[0]
                        asset_map[aid] = _img(posixpath.basename(p), p, src, z)

            out = []
            for sec in ((doc.get("notebook") or {}).get("sections") or []):
                # 绿联笔记的分区名常常就是年份（2025 / 2026），页标题只写「12.22」
                # 拿分区名当年份，才能把这些页还原到正确的日子
                ym = re.match(r"^\s*(20\d{2})", (sec.get("name") or "").strip())
                year_hint = ym.group(1) if ym else ""
                for page in (sec.get("pages") or []):
                    imgs = []
                    raw_title = (page.get("title") or "").strip()
                    date_hint, title = "", raw_title
                    tm = MD_RE.match(raw_title)
                    if tm:
                        mo, da = int(tm.group(1)), int(tm.group(2))
                        if 1 <= mo <= 12 and 1 <= da <= 31:
                            if year_hint:
                                date_hint = f"{year_hint}-{mo:02d}-{da:02d}"
                            title = (tm.group(3) or "").strip()
                    try:
                        body = json.loads(page.get("content") or "{}")
                        md = _blocks_to_md(body.get("content") or [], imgs, asset_map)
                    except Exception:
                        md = ""
                    if not md.strip():
                        continue
                    res = _finish(title or raw_title if not date_hint else title,
                                  md, imgs, date_hint)
                    if res:
                        out.append(res)
            return out
    except Exception:
        return []


# ------------------------------------------------------------------ 纯文本

def parse_md(name, raw):
    text = raw.decode("utf-8", errors="replace")
    title = guess_title(name, text)
    # 正文第一行就是标题的，去掉，别在正文里重复一遍
    lines = text.split("\n")
    if lines and lines[0].strip().startswith("# "):
        rest = "\n".join(lines[1:])
        if rest.strip():
            text = rest
    return [d for d in [_finish(title, text, [])] if d]


def parse_txt(name, raw):
    text = raw.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 还原 to_txt 里「标题 + ====」的写法
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        cur = lines[i].rstrip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if cur.strip() and re.match(r"^[=]{4,}$", nxt):
            out.append("# " + cur.strip())
            i += 2
            continue
        if cur.strip() and re.match(r"^[-]{10,}$", nxt) and not cur.strip().startswith("•"):
            out.append("---")
            i += 2
            continue
        line = re.sub(r"^(\s*)•\s+", r"\1- ", cur)
        out.append(line)
        i += 1
    md = "\n".join(out)
    title = guess_title(name, md, fallback="导入的文本日志")
    first_h1 = next((l[2:].strip() for l in out if l.startswith("# ")), "")
    if first_h1 and first_h1 == title:
        md = "\n".join(x for x in out[1:] if x is not out[0])
    return [d for d in [_finish(title, md, [])] if d]


# ------------------------------------------------------------------ HTML

class _HtmlToMd(HTMLParser):
    BLOCK = {"p", "div", "section", "article", "body", "blockquote", "li", "tr"}
    SKIP = {"head", "style", "script", "title"}
    VOID = {"meta", "link", "br", "img", "hr", "input", "source", "area",
            "base", "col", "embed", "param", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.imgs = []          # [(filename, bytes)]
        self.skip = 0
        self.pre = 0
        self.li = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            if tag not in self.VOID:
                self.skip += 1
            return
        if tag in ("pre", "code") and self.pre == 0:
            self.pre += 1
            self.parts.append("\n```\n")
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.li = True
            self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n\n")
        elif tag == "br":
            self.parts.append("  \n")
        elif tag == "hr":
            self.parts.append("\n\n---\n\n")
        elif tag == "img":
            src = a.get("src") or ""
            alt = a.get("alt") or ""
            if src.startswith("data:image/"):
                m = re.match(r"data:image/([a-zA-Z0-9.+-]+);base64,(.*)", src, re.S)
                if m:
                    ext = "." + m.group(1).replace("jpeg", "jpg").lower()
                    try:
                        data = base64.b64decode(m.group(2))
                    except Exception:
                        data = b""
                    if data:
                        idx = len(self.imgs)
                        self.imgs.append({"filename": f"img_{idx + 1}{ext}", "bytes": data})
                        self.parts.append(f"\n\n![]({IMG_MARK % idx})\n\n")
                        return
            if src:
                self.parts.append(f"\n\n![]({src})\n\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            if tag not in self.VOID:
                self.skip = max(0, self.skip - 1)
            return
        if tag in ("pre", "code") and self.pre:
            self.pre = 0
            self.parts.append("\n```\n")
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        if self.pre:
            self.parts.append(data)
            return
        self.parts.append(data)


def parse_html(name, raw):
    raw_text = raw.decode("utf-8", errors="replace")
    p = _HtmlToMd()
    try:
        p.feed(raw_text)
        p.close()
    except Exception:
        pass
    md = "".join(p.parts)
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    if not md:
        return []
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", raw_text, re.I | re.S)
    if m:
        title = _clean_title(unescape(m.group(1)))
    if not title:
        title = guess_title(name, md)
    # 正文最前面那行 # 若跟标题一样，去掉
    first = md.split("\n")[0]
    if first.startswith("# ") and _clean_title(first[2:]) == title:
        md = "\n".join(md.split("\n")[1:]).strip()
    return [d for d in [_finish(title, md, p.imgs)] if d]


# ------------------------------------------------------------------ DOCX

def parse_docx(name, raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except Exception:
        return []
    out = []
    for pm in re.finditer(r"<w:p\b[^>]*>(.*?)</w:p>", xml, re.S):
        body = pm.group(1)
        style = ""
        sm = re.search(r'<w:pStyle\s+w:val="([^"]+)"', body)
        if sm:
            style = sm.group(1)
        texts = []
        for tm in re.finditer(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", body, re.S):
            texts.append(unescape(tm.group(1)))
        # 段落里的换行/制表符
        line = "".join(texts).strip()
        if re.search(r"<w:drawing", body) and not line:
            continue          # 纯图片段落（图片不还原，跳过）
        if not line:
            out.append("")
            continue
        lv = None
        m = re.match(r"(?:Heading|heading)\s*(\d)", style)
        if m:
            lv = int(m.group(1))
        elif style.lower() in ("title",):
            lv = 1
        if lv:
            out.append("#" * min(6, lv) + " " + line)
        else:
            out.append(line)
    md = "\n".join(out)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    if not md:
        return []
    title = guess_title(name, md)
    first = md.split("\n")[0]
    if first.startswith("# ") and _clean_title(first[2:]) == title:
        md = "\n".join(md.split("\n")[1:]).strip()
    return [d for d in [_finish(title, md, [])] if d]


# ------------------------------------------------------------------ ZIP 包

def parse_zip(name, src):
    """导出多篇打的 zip：里面可能有 .md/.txt/.html/.docx/.ugnote + 图片"""
    docs, pic_pool = [], {}
    try:
        with _zip_of(src) as z:
            members = [m for m in z.namelist()
                       if not m.endswith("/") and not m.startswith("__MACOSX/")]
            # 先收集图片，供 md 里的相对引用匹配
            for m in members:
                low = m.lower()
                if low.endswith(PIC_EXT):
                    try:
                        pic_pool[posixpath.basename(m)] = _img(
                            posixpath.basename(m), m, src, z)
                    except Exception:
                        pass
            for m in members:
                low = m.lower()
                if low.endswith(PIC_EXT):
                    continue
                if posixpath.basename(m).startswith("合并版"):
                    continue
                try:
                    data = z.read(m)
                except Exception:
                    continue
                for d in _dispatch(posixpath.basename(m), data, from_zip=True):
                    docs.append(d)
            # 图片引用替换：md 里的 ![](path) 命中包内同名图片 -> 占位
            for d in docs:
                d["md"] = _match_zip_images(d["md"], pic_pool, d["images"])
    except Exception:
        return []
    return docs


def _match_zip_images(md, pic_pool, imgs):
    if not pic_pool:
        return md

    def rep(m):
        src = m.group(2).strip()
        base = posixpath.basename(src.replace("\\", "/"))
        pic = pic_pool.get(base)
        if not pic:
            return m.group(0)
        # 已经放过的不重复塞
        for i, x in enumerate(imgs):
            if isinstance(x, dict) and x.get("filename") == base:
                return f"![]({IMG_MARK % i})"
        imgs.append(pic)
        return f"![]({IMG_MARK % (len(imgs) - 1)})"

    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", rep, md)


# ------------------------------------------------------------------ 分发

def _dispatch(name, raw, from_zip=False):
    low = name.lower()
    if low.endswith(".ugnote"):
        return parse_ugnote(name, raw)
    if low.endswith((".md", ".markdown")):
        return parse_md(name, raw)
    if low.endswith((".txt", ".text")):
        return parse_txt(name, raw)
    if low.endswith((".html", ".htm")):
        return parse_html(name, raw)
    if low.endswith(".docx"):
        return parse_docx(name, raw)
    if low.endswith(".zip"):
        return parse_zip(name, raw) if not from_zip else []
    # 没扩展名：按内容嗅探
    if raw.startswith(UG_MAGIC):
        return parse_ugnote(name, raw)
    if raw[:2] == b"PK":
        return parse_docx(name, raw) or parse_zip(name, raw)
    if b"<html" in raw[:400].lower() or b"<body" in raw[:2000].lower():
        return parse_html(name, raw)
    return parse_md(name, raw)


def parse_file(name, raw):
    """返回 (docs, error)。docs 为空且无 error 表示没解析出内容。"""
    if not raw:
        return [], "文件是空的"
    docs = _dispatch(name or "导入.md", raw)
    if not docs:
        return [], f"没能从 {name} 里认出可导入的日志（支持 .ugnote / .md / .txt / .html / .docx / .zip）"
    return docs, ""


def parse_path(name, path):
    """同上，但直接读磁盘上的文件：大包（几十上百 MB）不整体读进内存"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except Exception as e:
        return [], f"读不了这个文件（{type(e).__name__}）"
    low = (name or "").lower()
    docs = []
    try:
        if head[:6] == UG_MAGIC:
            docs = parse_ugnote(name, path)
            if not docs and head[16:18] != b"PK":
                docs = parse_zip(name, path)
        elif low.endswith(".docx"):
            with open(path, "rb") as f:
                docs = parse_docx(name, f.read())
        elif low.endswith(".zip") or head[:2] == b"PK":
            docs = parse_zip(name, path)
            if not docs:
                with open(path, "rb") as f:
                    docs = parse_docx(name, f.read())
        else:
            with open(path, "rb") as f:
                raw = f.read()
            docs = _dispatch(name or "导入.md", raw)
    except Exception:
        docs = []
    if not docs:
        return [], f"没能从 {name} 里认出可导入的日志（支持 .ugnote / .md / .txt / .html / .docx / .zip）"
    return docs, ""
